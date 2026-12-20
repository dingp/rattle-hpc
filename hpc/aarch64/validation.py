# SPDX-License-Identifier: Apache-2.0
"""Summarize the regression reports without publishing machine-specific logs."""
import csv
from pathlib import Path
import re
import sys


def main(root):
    data = root / 'data'
    results = {}
    for mode in ('direct', 'local', 'panel'):
        with (data / f'check-{mode}.csv').open() as stream:
            for row in csv.DictReader(stream):
                if row['status'] != 'PASS':
                    raise ValueError(row)
                key = '-'.join(row[k] or '0' for k in ('variant', 'panel', 'solve', 'depth', 'strip', 'rows'))
                logs = list(root.glob('check-*/' + key))
                if len(logs) != 1:
                    raise ValueError((key, logs))
                text = logs[0].read_text()
                lines = text.splitlines()
                full = row['targets'] == 'smoke hpl osu'
                matches = re.findall(r'^Independent solve passed, max \|dx\|=(\S+), scaled residual=(\S+)$', text, re.M)
                singular = lines.count('Rejected singular system')
                invalid = lines.count('Rejected invalid arguments')
                passed = len(re.findall(r'^CHECK ranks=\d+ status=PASS code=0$', text, re.M))
                mpi = len(re.findall(r'^\+ srun .+/osu ', text, re.M)) - (3 if full else 0)
                smoke = passed - mpi - len(matches)
                counts = (len(matches), singular, invalid, smoke, mpi)
                if counts != (24, 6, 6 if full else 3, 2 if full else 0, 12 if full else 0):
                    raise ValueError((key, counts))
                results[key] = [*counts, *(max(map(float, col)) for col in zip(*matches))]
    if len(results) != 15:
        raise ValueError('incomplete regression set')
    with (data / 'validation.csv').open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow('configuration serial_solves singular_rejections invalid_rejections smoke_runs mpi_checks largest_error largest_residual'.split())
        for key in sorted(results):
            writer.writerow([key, *results[key]])
    print('VALIDATION PASS')


if __name__ == '__main__':
    main(Path(sys.argv[1]))
