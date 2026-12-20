# SPDX-License-Identifier: Apache-2.0
"""Check Rattle's raw A64 encodings independently with GNU as on Arm."""
from collections import Counter
import csv
import gzip
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import tempfile

here = Path(__file__).resolve().parent
names = ('smoke', 'probe', 'panel', 'hpl', 'osu', 'extra')
variants = ('stack', 'pinned', 'local')
kinds = ('movz', 'movk', 'mov', 'ldr', 'str')


def decode(bits):
    d = bits & 31
    if bits >> 23 in (0x1a5, 0x1e5):
        op = 'movz' if bits >> 23 == 0x1a5 else 'movk'
        return f'{op} x{d}, #{(bits >> 5) & 65535}, lsl #{16 * ((bits >> 21) & 3)}'
    if bits & 0xffe0ffe0 == 0xaa0003e0:
        return f'mov x{d}, x{(bits >> 16) & 31}'
    if bits >> 22 in (0x3e4, 0x3e5) and (bits >> 5) & 31 == 19:
        op = 'ldr' if bits >> 22 == 0x3e5 else 'str'
        return f'{op} x{d}, [x19, #{8 * ((bits >> 10) & 4095)}]'
    raise ValueError(hex(bits))


def expand(text):
    counts = Counter()
    def mnemonic(match):
        insn = decode(int(match[1]))
        counts[insn.split()[0]] += 1
        return insn
    after = re.sub(r'^\.inst (\d+)$', mnemonic, text, flags=re.M)
    if '.inst ' in after or '.error' in after or not counts:
        raise ValueError('bad assembly stream')
    return counts, after


def main():
    base = Path(os.environ['HPC_RUN']) / 'apps/O3'
    data = Path(os.environ['DATA'])
    with tempfile.TemporaryDirectory() as tmp, (data / 'encoding.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['variant', 'program', *kinds, 'assembly_sha256', 'object_sha256', 'match'])
        for variant in variants:
            for name in names:
                source = gzip.decompress((here / 'assembly' / variant / (name + '.s.gz')).read_bytes())
                if source != (base / variant / (name + '.s')).read_bytes():
                    raise ValueError('different assembly')
                counts, text = expand(source.decode())
                obj = Path(tmp) / 'check.o'
                subprocess.run(['as', '--fatal-warnings', '-o', obj, '-'], input=text.encode(), check=True)
                original = (base / variant / (name + '.o')).read_bytes()
                if original[18:20] != b'\xb7\x00' or original != obj.read_bytes():
                    raise ValueError(('AArch64 object mismatch', variant, name))
                writer.writerow([variant, name, *(counts[k] for k in kinds),
                                 sha256(source).hexdigest(), sha256(original).hexdigest(), 'PASS'])
    print('ENCODING PASS')


if __name__ == '__main__':
    main()
