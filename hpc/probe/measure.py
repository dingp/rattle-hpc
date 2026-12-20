# SPDX-License-Identifier: Apache-2.0
"""Paired runs in a single pinned Slurm step, alternating which compiler goes first."""
import csv
import math
import os
from pathlib import Path
import subprocess
import sys

apps = Path(os.environ['HPC_RUN']) / 'apps'
expected = [(n, off) for n in list(range(10)) + [15,16,17,63,64,65,127,128,129,1024]
            for off in (0, 1)]
name, group, metric = 'probe', 'offset', 'ns_call'
if sys.argv[1:] == ['panel']:
    name, group, metric = 'panel', 'rows', 'ns_row'
    expected = [(n, rows) for rows in (64, 4096) for n in list(range(9)) + [14, 62]]
elif sys.argv[1:]:
    raise ValueError(sys.argv[1:])


def measure(variant):
    output = subprocess.check_output([str(apps / variant / name)], universal_newlines=True)
    rows = list(csv.DictReader(output.splitlines()))
    if [(int(r['n']), int(r[group])) for r in rows] != expected:
        raise ValueError(variant)
    for r in rows:
        reps = (1 << 19) // int(r[group]) if name == 'panel' else 1 + (1 << 23) // (int(r['n']) + 8)
        if not (0 < float(r[metric]) < math.inf and int(r['reps']) == reps):
            raise ValueError(r)
    return rows


with (Path(os.environ['DATA']) / (name + '.csv')).open('x') as f:
    writer = csv.writer(f, lineterminator='\n')
    writer.writerow(['trial', 'position', 'variant', 'n', group, 'reps', metric])
    order = ['upstream', 'zen3']
    for variant in order:
        measure(variant)
    for trial in range(1, 21):
        for position, variant in enumerate(order, 1):
            for row in measure(variant):
                writer.writerow([trial, position, variant, row['n'], row[group],
                                 row['reps'], row[metric]])
        order.reverse()
        f.flush()
print('PROBE PASS')
