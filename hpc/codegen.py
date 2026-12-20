# SPDX-License-Identifier: Apache-2.0
"""Check complete executables and their .rattle.text sections against the seed."""
import csv
import hashlib
import os
from pathlib import Path
import re
import subprocess

apps, data = Path(os.environ['HPC_RUN']) / 'apps', Path(os.environ['DATA'])


def get_text(blob):
    line = next(s for s in subprocess.check_output(
        ['readelf', '-SW', str(blob)], universal_newlines=True).splitlines()
                if '.rattle.text ' in s)
    offset, size = [int(x, 16) for x in line.split('.rattle.text')[1].split()[2:4]]
    section = blob.read_bytes()[offset:offset + size]
    if len(section) != size or not section:
        raise ValueError(line)
    return section


def assembly(blob):
    code = subprocess.check_output(['objdump', '-d', '-j', '.rattle.text',
                                    '--no-show-raw-insn', str(blob)], universal_newlines=True)
    instructions = {}
    function = ''
    for line in code.splitlines():
        label = re.match(r'^[0-9a-f]+ <(.*)>:$', line)
        insn = re.match(r'^\s*([0-9a-f]+):\s+(.+)', line)
        if label:
            function = label[1]
        if insn:
            instructions[insn[1]] = (function, ' '.join(insn[2].split()))
    return instructions


def digest(content):
    return hashlib.sha256(content).hexdigest()


suite = Path(os.environ['BENCHMARK_ROOT'])
paths = [suite / 'build.sh'] + sorted((suite / 'src').glob('*'))
paths += [suite / 'tests' / (name + '.py') for name in ('check', 'extra', 'levels', 'methods', 'panels')]
for level in ('O0', 'O1', 'O2', 'O3', 'lto'):
    ref = suite / 'build/levels' / ('ref-' + level)
    paths += [ref / 'xhpl', ref / 'HPL.dat']
    if level == 'O3':
        paths += sorted(ref.glob('osu_*'))
paths += sorted((suite / 'build/extra-reference').glob('osu_*'))
with (data / 'inputs.sha256').open('x') as inputs:
    for entry in paths:
        if entry.is_file():
            print(digest(entry.read_bytes()), entry.relative_to(suite), sep='  ', file=inputs)
with (data / 'compilers.sha256').open('x') as inputs:
    for v in ('seed', 'upstream', 'zen3'):
        entry = Path(os.environ['SEED']) if v == 'seed' else apps.parent / 'bin' / v
        print(digest(entry.read_bytes()), v, sep='  ', file=inputs)


with (data / 'binaries.csv').open('x') as f, (data / 'assembly.csv').open('x') as g:
    out = csv.writer(f, lineterminator='\n')
    diff = csv.writer(g, lineterminator='\n')
    out.writerow('pair program variant executable_sha256 text_sha256 text_bytes'.split())
    diff.writerow('pair program function address upstream zen3'.split())
    for pair in sorted(p for p in apps.iterdir() if p.is_dir() and not p.is_symlink()):
        for program in ['hpl', 'osu', 'extra'] + (['probe'] if pair.name == 'O3-o3' else []):
            blobs = {v: pair / v / program for v in ('seed', 'upstream', 'zen3')}
            sections = {v: get_text(file) for v, file in blobs.items()}
            for v in ('seed', 'upstream', 'zen3'):
                out.writerow([pair.name, program, v, digest(blobs[v].read_bytes()),
                              digest(sections[v]), len(sections[v])])
            if sections['seed'] != sections['upstream']:
                raise ValueError(('seed mismatch', pair, program))
            if sections['upstream'] == sections['zen3']:
                continue
            a, b = assembly(blobs['upstream']), assembly(blobs['zen3'])
            for addr in sorted(set(a) | set(b)):
                if a.get(addr) != b.get(addr):
                    fn, before = a.get(addr, ('', ''))
                    other, after = b.get(addr, ('', ''))
                    diff.writerow([pair.name, program, fn or other, addr, before, after])
            print(pair.name, program, 'changed')
