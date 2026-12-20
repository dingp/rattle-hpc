# SPDX-License-Identifier: Apache-2.0
"""Retain checked summaries of the per-suite validation logs without machine names."""
import csv
from pathlib import Path
import re

data = Path('data')
logs = Path('check-logs')


def main():
    checks = []
    for name in ('checks', 'checks-convert'):
        with (data / (name + '.csv')).open() as f:
            checks.extend(csv.DictReader(f))
    if len(checks) != 23:
        raise ValueError('expected 20 target tests and 3 conversion tests')
    used = set()
    with (data / 'validation.csv').open('w') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow('pair variant panel solve lookahead serial_solves singular_rejections invalid_rejections smoke_runs mpi_checks netlib_matrix_matches largest_error largest_residual'.split())
        for r in checks:
            key = [r[k] for k in ('pair', 'variant', 'panel', 'solve', 'lookahead')]
            path = logs / ('-'.join(key) + '.log')
            if path in used or r['status'] != 'PASS':
                raise ValueError(key)
            used.add(path)
            full = r['targets'] == 'smoke hpl osu'
            text = path.read_text()
            lines = text.splitlines()
            matches = re.findall(r'^Independent solve passed, max \|dx\|=(\S+), scaled residual=(\S+)$', text, re.M)
            singular = lines.count('Rejected singular system')
            invalid = lines.count('Rejected invalid arguments')
            netlib = lines.count('Netlib generator matched all 73 x 74 entries')
            passed = len(re.findall(r'^CHECK ranks=\d+ status=PASS code=0$', text, re.M))
            mpi = len(re.findall(r'^\+ srun .+/osu ', text, re.M)) - (3 if full else 0)
            smoke = passed - mpi - len(matches)
            counts = (len(matches), singular, invalid, smoke, mpi, netlib)
            if counts != (24, 6, 6 if full else 3, 2 if full else 0, 12 if full else 0, int(key[1] == 'convert')):
                raise ValueError((key, counts))
            writer.writerow([*key, *counts, *(max(map(float, column)) for column in zip(*matches))])
    print('Validated', len(used), 'configurations')


if __name__ == '__main__':
    main()
