# SPDX-License-Identifier: Apache-2.0
"""Count instructions in generated objects. LTO is only meaningful after linking."""
import csv
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess

ROOTS = ('hpl', 'osu', 'extra', 'smoke', 'probe', 'panel')
LEVELS = ('O0', 'O1', 'O2', 'O3', 'lto')
INSN = re.compile(r'^\s*[\da-f]+:\s+([0-9a-f]{8})\s+([a-z0-9.]+)\s*(.*)$', re.M)


def inspect(path, lto):
    # Static counts, not dynamic execution counts. The link-time pass can
    # inline across the driver boundary, so use the complete executable there.
    text = subprocess.check_output(['objdump', '-d', str(path)], text=True)
    if 'elf64-littleaarch64' not in text:
        raise ValueError(path)
    insns = INSN.findall(text)
    if not insns:
        raise ValueError(path)
    sve = re.compile(r'\b(?:z\d+|p\d+)\b')
    neon = re.compile(r'\bv\d+\.[24]\d*[sd]\b')
    arithmetic = {'fadd', 'fsub', 'fmul', 'fdiv', 'fmla', 'fmls', 'fmadd', 'fmsub'}
    counts = [len(insns), sum(bool(sve.search(a)) for _, _, a in insns),
              sum(m in arithmetic and bool(sve.search(a)) for _, m, a in insns),
              sum(m in arithmetic and bool(neon.search(a)) for _, m, a in insns),
              sum(m == 'ucvtf' for _, m, _ in insns)]
    vector = path.with_suffix('.vec').read_text()
    loops = len(re.findall(r'optimized: loop vectorized', vector))
    return ['linked' if lto else 'generated', *counts, loops]


def main():
    data = Path(os.environ['DATA'])
    with (data / 'assembly.csv').open('w') as output, (data / 'reference.csv').open('w') as ref:
        asm = csv.writer(output, lineterminator='\n')
        hashes = csv.writer(ref, lineterminator='\n')
        hashes.writerow(['pair', 'program', 'sha256'])
        asm.writerow('pair variant program scope instructions sve_register sve_fp neon_fp ucvtf loop_reports executable_sha256'.split())
        for pair in LEVELS:
            manifest = Path('suite/build/levels/ref-' + pair) / 'binaries.sha256'
            for line in manifest.read_text().splitlines():
                digest, name = line.split()
                hashes.writerow([pair, name, digest])
            variants = ['generic', 'grace']
            if pair == 'O3':
                variants.extend(['nosve', 'novec', 'convert'])
            for v in variants:
                for root in ROOTS:
                    exe = Path('apps') / pair / v / root
                    code = exe if pair == 'lto' else exe.with_suffix('.o')
                    stats = inspect(code, pair == 'lto')
                    if v in ('generic', 'nosve') and stats[2]:
                        raise ValueError(('unexpected SVE', code))
                    asm.writerow([pair, v, root, *stats, sha256(exe.read_bytes()).hexdigest()])
    with (data / 'sources.sha256').open('w') as out:
        for pat in ('mid/*.mid', 'generated/*.c', 'converted/*.c', 'suite/src/*.rt', 'suite/src/*.c',
                    'hpc/probe/*.rt', 'hpc/probe/*.c'):
            for path in sorted(Path('.').glob(pat)):
                print(sha256(path.read_bytes()).hexdigest(), ' ' + str(path), file=out)


if __name__ == '__main__':
    main()
