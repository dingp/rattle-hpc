# SPDX-License-Identifier: Apache-2.0
"""Check the modified vector crate from a staged, pinned rattle/ tree.

Mirror the interface, contracts, theorem and typing actions in bazel/{rules,proofs}.bzl.
This checks vector against its dependencies' contracts. It does not prove the
dependencies' implementations or issue a verdict for the whole compiler.
"""
import ast
import concurrent.futures as futures
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import time


VECTOR = '//compiler/backend/codegen/optimizing/passes/vector'
DEPS = Path('build/vector-deps')
CHECK = Path('build/checked')


def declaration(folder, kind, name):
    """Read the literal fields of one rule in the pinned sources without executing it."""
    tree = ast.parse((folder / 'BUILD.bazel').read_text(encoding='utf-8'))
    for stmt in tree.body:
        if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
            continue
        call = stmt.value
        if getattr(call.func, 'id', None) != kind:
            continue
        fields = {kw.arg: kw.value for kw in call.keywords}
        if ast.literal_eval(fields['name']) == name:
            return {key: ast.literal_eval(value) for key, value in fields.items()}
    raise ValueError('Missing {} in {}'.format(name, folder))


def graph():
    """Each crate follows all its dependencies, including the implicit core."""
    crates = {}

    def visit(label):
        package, _, target = label[2:].partition(':')
        folder = Path(package)
        name = target or folder.name
        if name in crates:
            if crates[name]['folder'] != folder:
                raise ValueError('Ambiguous crate ' + name)
            return name
        rule = declaration(folder, 'rattle_library', name)
        if not (folder / 'src/lib.rt').is_file():
            raise ValueError('Missing root in ' + package)
        labels = (['//library/core'] if rule.get('uses_core', True) else []) + rule.get('deps', [])
        direct = [visit(dep) for dep in labels]
        below = set(direct)
        for dep in direct:
            below.update(crates[dep]['below'])
        rule.update(folder=folder, direct=direct, below=below, library=folder.parent == Path('library'))
        crates[name] = rule
        return name

    visit(VECTOR)
    return crates


def modules(folder):
    return sorted((Path(base) / name).relative_to(folder).as_posix()
                  for base, _, names in os.walk(str(folder), followlinks=True)
                  for name in names if name.endswith('.antt'))


def logic_roots():
    # front_logic extends linux_logic, which includes the standard library logic.
    for rule in ('compiler_logic', 'stated_logic', 'logic', 'linux_logic', 'front_logic'):
        front = rule == 'front_logic'
        args = declaration(Path('compiler' if front else 'bazel'),
                           'rattle_logic' if front else 'logic', rule)
        for label, name in args['libraries'].items():
            if label.startswith('//antt:'):
                part = {'std': 'lib', 'native': 'lib/native', 'reals': 'lib/reals',
                        'text': 'lib/native-text'}.get(name, 'port/' + name)
                folder = Path('antt') / part
            elif label == '//logic/linux/table':
                folder = Path('build/call-table')
            else:
                folder = Path(label[2:])
            yield name, folder / 'src'


def logic_args(roots, key):
    """Match the ordered file list and NUL framing of bazel/hash_library.sh."""
    manifest = CHECK / (key + '.hashes')
    args = ['--logic-hashes', manifest]
    with manifest.open('w', encoding='utf-8') as output:
        for name, folder in roots:
            files = modules(folder)
            if not files:
                raise ValueError('No modules in ' + str(folder))
            data = b''.join((folder / file).read_bytes() + b'\0' for file in files)
            digest = hashlib.sha256(len(data).to_bytes(8, 'little') + data).hexdigest()
            print(name, digest, *files, file=output)
            args.extend(['--logic', '{}={}'.format(name, folder)])
    return args


def run(step, name, output, threads, args):
    start = time.monotonic()
    print('Checking', step, name, flush=True)
    command = ['../seed', step, '--crate-name', name, '--threads', str(threads), '--output', output]
    rc = subprocess.call([str(s) for s in command + args])
    if rc or not output.exists() or not output.stat().st_size:
        raise RuntimeError('{} {} failed, exit {}'.format(step, name, rc))
    print('PASS {} {} {:.1f}s'.format(step, name, time.monotonic() - start), flush=True)


def files_for(folder, proofs):
    if proofs:
        directories = [('proofs', '')]
    else:
        directories = [('specs', ''), ('lemmas', 'Lemmas/'), ('proofs', '../proofs/')]
    args = []
    for area, prefix in directories:
        for file in modules(folder / area):
            if prefix == '../proofs/' and file != 'Impls.antt' and not file.startswith('Impls/'):
                continue
            args.extend(['--antt', '{}{}={}'.format(prefix, file, folder / area / file)])
    return args


def interfaces(crate, compile_interface):
    args = []
    for name in crate['direct']:
        args.extend(['--interface', DEPS / (name + '.rti')])
        if compile_interface or crate.get('const_eval'):
            args.extend(['--codegen-interface', DEPS / (name + '.rtc')])
    return args


def contracts(names):
    return [word for name in names for word in ('--contracts', DEPS / (name + '.contracts'))]


def check_contracts(crates, name, logic):
    crate = crates[name]
    library = [n for n in crates if n in crate['below'] and crates[n]['library']]
    below = list(dict.fromkeys(library + crate['direct']))
    args = list(logic[crate['library']])
    if crate['library']:
        library.append(name)
    if library:
        args += ['--library-crates', ','.join(library)]
    if 'needs_type_depth' in crate:
        args += ['--max-type-depth', str(crate['needs_type_depth'])]
    args += interfaces(crate, False) + contracts(below) + files_for(crate['folder'], False)
    output = (CHECK if name == 'vector' else DEPS) / (name + '.contracts')
    run('contracts', name, output, 12, args + [crate['folder'] / 'src/lib.rt'])
    return contracts(below)


def prepare(crates, logic, cache):
    # This archive is private to HPC_RUN. Its key includes the upstream revision
    # and this runner's digest. The seed digest is checked by proof.sbatch.
    if cache.is_file():
        print('Restoring the pinned dependencies')
        subprocess.check_call(['tar', '-xf', str(cache)])
        return
    DEPS.mkdir()
    pending = set(crates) - {'vector'}
    # Check the base logic while emitting the dependency interfaces. The compiler
    # accepts the checked front_logic for its standard-logic prefix as well.
    with futures.ThreadPoolExecutor(max_workers=1) as worker:
        checked = worker.submit(run, 'logic', 'front_logic', DEPS / 'logic', 48, logic[False][2:])
        for name, crate in crates.items():
            if name == 'vector':
                continue
            args = ['--library-crates', name] if crate['library'] else []
            args += interfaces(crate, True)
            args += ['--codegen-output', DEPS / (name + '.rtc'), crate['folder'] / 'src/lib.rt']
            run('interface', name, DEPS / (name + '.rti'), 8, args)
        checked.result()
    # At most six twelve-thread checks can be in flight together.
    with futures.ThreadPoolExecutor(max_workers=6) as workers:
        running = {}
        while pending:
            for name in sorted(pending):
                if name not in running and not pending.intersection(crates[name]['direct']):
                    running[name] = workers.submit(check_contracts, crates, name, logic)
            if not running:
                raise ValueError('Dependency cycle')
            done, _ = futures.wait(running.values(), return_when=futures.FIRST_COMPLETED)
            for name, job in list(running.items()):
                if job in done:
                    job.result()
                    pending.remove(name)
                    del running[name]
    temporary = str(cache) + '.tmp-' + os.environ['SLURM_JOB_ID']
    subprocess.check_call(['tar', '--exclude=*.contracts.cache', '-cf', temporary, str(DEPS)])
    os.replace(temporary, str(cache))
    print('Saved the pinned dependencies')


def main(cache):
    CHECK.mkdir()
    crates = graph()
    roots = list(logic_roots())
    host = next(i for i, (name, _) in enumerate(roots) if name == 'RattleLinuxHost')
    print('Checking vector with {} dependencies and {} logic libraries'.format(len(crates)-1, len(roots)))
    checked = ['--checked-logic', DEPS / 'logic']
    logic = {True: checked + logic_args(roots[:host], 'std'),
             False: checked + logic_args(roots, 'front')}
    prepare(crates, logic, cache)

    # Always rebuild the modified crate from source. The theorem consumes the
    # crate's contracts as its last input. Typing needs all transitive layouts.
    vector = crates['vector']
    direct = check_contracts(crates, 'vector', logic)
    theorem = CHECK / 'vector.theorem'
    typing = CHECK / 'vector.typing'
    args = logic[False] + interfaces(vector, False) + direct + ['--contracts', CHECK / 'vector.contracts']
    args += files_for(vector['folder'], True) + [vector['folder'] / 'src/lib.rt']
    run('theorem', 'vector', theorem, 48, args)
    below = contracts(name for name in crates if name in vector['below'])
    run('typing', 'vector', typing, 24, logic[False] + below + [theorem])
    for path in (theorem, typing):
        print(hashlib.sha256(path.read_bytes()).hexdigest(), path)
    print('VECTOR THEOREM AND TYPING PASS')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
