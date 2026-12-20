# SPDX-License-Identifier: Apache-2.0
"""Run upstream bootstrap's per-crate release steps on the dependency DAG."""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
import os
import subprocess
import sys

stage = Path('build/stage2')
roots, deps = {}, {}
for line in Path('build/graph').read_text().splitlines():
    name, root, *direct = line.split()
    if name in roots or not Path(root).is_file() or any(d not in deps for d in direct):
        raise ValueError(line)
    roots[name], deps[name] = root, direct


def below(name):
    """Match the postorder of bootstrap/steps.sh, including shared dependencies once."""
    seen, result = set(), []

    def visit(crate):
        if crate not in seen:
            seen.add(crate)
            for child in deps[crate]:
                visit(child)
            result.append(crate)
    visit(name)
    return result[:-1]


def file(crate, suffix):
    return str(stage / (crate + '.' + suffix))


def compile_one(kind, crate):
    args = [os.environ['SEED'], kind, '--crate-name', crate,
            '--library-crates', 'core,os,access,heap,global,alloc,std',
            '--output', file(crate, kind), '--threads', '4']
    if kind == 'object':
        args += ['-O3', '--profile', 'compiler/cli/rattle/profile.txt']
        args += [file(d, 'bodies') for d in [crate] + below(crate)]
    else:
        if kind == 'interface':
            args += ['--codegen-output', file(crate, 'rtc')]
        for d in deps[crate]:
            args += ['--interface', file(d, 'interface'),
                     '--codegen-interface', file(d, 'codegen-interface')]
        args.append(roots[crate])
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        print(result.stdout.decode(errors='replace')[-3000:], flush=True)
        raise RuntimeError((kind, crate, result.returncode))
    if kind == 'interface':
        os.replace(file(crate, 'rtc'), file(crate, 'codegen-interface'))


def build(changed):
    if not changed.issubset(roots):
        raise ValueError(changed)
    tasks = {}
    for crate in below('rattle') + ['rattle']:
        lower = below(crate)
        if changed and not changed.intersection([crate] + lower):
            continue
        needs = {('interface', d) for d in deps[crate]}
        tasks['interface', crate] = needs
        tasks['bodies', crate] = needs
        tasks['object', crate] = {('bodies', d) for d in [crate] + lower}
    print('Rebuilding', len(tasks) // 3, 'of', len(roots), 'crates', flush=True)
    done = set()
    targets = set(tasks)
    running = {}
    with ThreadPoolExecutor(max_workers=24) as pool:
        while running or tasks:
            ready = [k for k, req in tasks.items() if req.intersection(targets) <= done]
            for key in sorted(ready, key=lambda k: k[0] == 'object')[:24 - len(running)]:
                running[pool.submit(compile_one, *key)] = key
                del tasks[key]
            if not running:
                raise ValueError('unsatisfied dependencies')
            for job in wait(running, return_when=FIRST_COMPLETED).done:
                job.result()
                key = running.pop(job)
                done.add(key)
                if key[0] == 'object':
                    print('built', key[1], len(done), '/', len(targets), flush=True)


if __name__ == '__main__':
    build(set(sys.argv[1:]))
