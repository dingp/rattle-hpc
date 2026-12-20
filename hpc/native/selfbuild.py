# SPDX-License-Identifier: Apache-2.0
"""Rebuild the native dialect driver twice through its own .rt path.

Run python3 -B hpc/native/selfbuild.py DRIVER OUT from the staged tree.
OUT holds the staged dialect source, both drivers, and selfbuild.csv.
Rustc still performs type checking and code generation in each generation.
"""
import argparse
import csv
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import tempfile

import syntax

HERE = Path(__file__).resolve().parent
PROGRAMS = ('smoke', 'probe', 'panel', 'hpl', 'osu', 'extra')
CHAINS = {'glance.rs', 'input.rs', 'view/blocks.rs', 'scan.rs'}


def nested(name, text):
    """Express four Rust 2024 let chains using the driver's 2021 target."""
    if name not in CHAINS:
        return text
    match, = re.finditer(r'(?m)^ +&& let (.+)\n( +)\{\n', text)
    condition, indent = match.groups()
    if name == 'scan.rs':
        # This one has an else branch. A slash that is not a closed block
        # comment must return len, just as the original false branch does.
        if condition != 'Some(skipped) = closed_block_len(&text[len..])':
            raise ValueError('unexpected comment scanner')
        guard = '    let ' + condition + ' else { return len; };\n'
        return text[:match.start()] + indent + '{\n' + indent + guard + text[match.end():]
    stop = text.index('\n' + indent + '}', match.end())
    body = '\n'.join('    ' + s for s in text[match.end():stop].splitlines())
    return (text[:match.start()] + indent + '{\n' + indent + '    if let ' + condition
            + ' {\n' + body + '\n' + indent + '    }' + text[stop:])


def prepare(source, stage):
    syntax.stage(syntax.COMPILER, stage)
    modules = sorted(stage.rglob('*.rs'))
    if len(modules) != 54:
        raise ValueError('expected 51 grammar files and three base modules')
    for path in modules:
        rel = path.relative_to(stage)
        text = nested(rel.as_posix(), path.read_text(encoding='utf8'))
        if rel.name == 'lib.rs':
            # Match build.sh, replacing the standalone parser's CLI.
            prefix, _ = text.split('\nfn main() {\n')
            text = '#![dialect(Rust)]\n' + prefix + '\n' + (HERE / 'driver.rs').read_text()
        dest = source / rel.with_suffix('.rt')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding='utf8')
    return source / 'lib.rt'


def compile_with(driver, kind, source, dest):
    subprocess.run([str(driver), kind, str(source), str(dest)], check=True)
    return sha256(dest.read_bytes()).hexdigest()


def compare(rows, name, first, second):
    if first != second:
        raise ValueError('different compiler outputs for ' + name)
    rows.append((name, first, second, 'PASS'))
    print('MATCH', name, first, flush=True)


def check(seed, out, work, suite):
    root = prepare(out / 'sources', work / 'stage')
    one, two = out / 'rattle-arm-1', out / 'rattle-arm-2'
    rows = []
    first = compile_with(seed, 'exe', root, one)
    second = compile_with(one, 'exe', root, two)
    compare(rows, 'rattle-arm', first, second)
    # Generation two must run successfully too. Compare the emitted Rust
    # and all six benchmark static libraries with the original seed driver.
    # Rustc derives archive member names from the output basename.
    for directory in ('seed', 'next'):
        (work / directory).mkdir()
    for name in ('driver', *PROGRAMS):
        src = root
        if name != 'driver':
            folder = HERE.parent / 'probe' if name in ('probe', 'panel') else suite / 'src'
            src = folder / (name + '.rt')
        for kind in (('lower',) if name == 'driver' else ('lower', 'staticlib')):
            dest = name + '.rs' if kind == 'lower' else 'lib' + name + '.a'
            first = compile_with(seed, kind, src, work / 'seed' / dest)
            second = compile_with(two, kind, src, work / 'next' / dest)
            compare(rows, dest, first, second)
    with (out / 'selfbuild.csv').open('w', newline='') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow(('artifact', 'first_sha256', 'second_sha256', 'match'))
        writer.writerows(rows)
    print('DRIVER SELF-BUILD PASS', len(rows), 'comparisons')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('driver', type=Path)
    p.add_argument('out', type=Path)
    args = p.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='rattle-selfbuild-') as tmp:
        check(args.driver.resolve(), out, Path(tmp), Path(os.environ.get('BENCHMARK_ROOT', 'suite')))


if __name__ == '__main__':
    main()
