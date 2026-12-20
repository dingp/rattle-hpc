# SPDX-License-Identifier: Apache-2.0
"""Validate regression logs and export counts without site-specific paths."""
import csv
import os
from pathlib import Path
import re


def main():
    scale = Path(os.environ['SCALE'])
    output = Path(os.environ['DATA']) / 'checks.csv'
    with output.open('w') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow('variant solves singular invalid smoke mpi max_error max_residual'.split())
        for v in ('grace', 'local', 'dialect'):
            lines = (scale / f"check-{os.environ['SLURM_JOB_ID']}-{v}.log").read_text()
            records = re.findall(r'^Independent solve passed, max \|dx\|=(\S+), scaled residual=(\S+)$', lines, re.M)
            passed = len(re.findall(r'^CHECK ranks=\d+ status=PASS code=0$', lines, re.M))
            mpi = len(re.findall(r'^\+ srun .+/osu ', lines, re.M)) - 3
            counts = (len(records), lines.count('Rejected singular system'),
                      lines.count('Rejected invalid arguments'), passed - mpi - len(records), mpi)
            if counts != (24, 6, 6, 2, 12) or lines.splitlines()[-1] != 'REGRESSION PASS hpl osu':
                raise ValueError((v, counts))
            writer.writerow([v, *counts, *(max(map(float, col)) for col in zip(*records))])
            print(v, counts, 'PASS')


if __name__ == '__main__':
    main()
