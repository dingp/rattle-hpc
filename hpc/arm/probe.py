# SPDX-License-Identifier: Apache-2.0
"""Time the original row and panel harnesses on one pinned Grace CPU.

After sourcing hpc/arm/target.sh, run once per allocation with
srun -N1 -n1 -c1 --cpu-bind=cores python3 -B -u hpc/arm/probe.py
"""
import csv
import math
import os
from pathlib import Path
import subprocess
import time


PAIRS = ('O3', 'O2', 'lto', 'O1', 'O0')
VARIANTS = ('generic', 'grace', 'nosve', 'novec')
FIELDS = {'probe': ('n', 'offset', 'reps', 'ns_call'),
          'panel': ('n', 'rows', 'reps', 'ns_row')}

# Match both C drivers exactly, including the zero-length control.
EXPECTED = {
    'probe': [(n, off, 1 + (1 << 23) // (n + 8))
              for n in list(range(10)) + [15, 16, 17, 63, 64, 65, 127, 128, 129, 1024]
              for off in (0, 1)],
    'panel': [(n, rows, (1 << 19) // rows)
              for rows in (64, 4096) for n in list(range(9)) + [14, 62]],
}


def orders(pair):
    # Each four-trial block at O3 puts every version in every position and
    # includes each ordered pair of adjacent versions exactly once.
    if pair == 'O3':
        for trial in range(20):
            yield tuple(VARIANTS[(i + trial) % 4] for i in (0, 1, 3, 2))
    else:
        for _ in range(2):
            yield VARIANTS[:2]
            yield VARIANTS[1::-1]


def parse(name, output):
    reader = csv.reader(output.splitlines())
    if tuple(next(reader, ())) != FIELDS[name]:
        raise ValueError('unexpected ' + name + ' CSV header')
    rows = list(reader)
    if len(rows) != len(EXPECTED[name]):
        raise ValueError((name, 'wrong row count', len(rows)))
    for row, expected in zip(rows, EXPECTED[name]):
        # A compiled zero-length update can return within one timer tick.
        # Retain its correctness control but never use it as a denominator.
        if (len(row) != 4 or tuple(map(int, row[:3])) != expected
                or not 0 <= float(row[3]) < math.inf
                or (float(row[3]) == 0 and (name != 'probe' or expected[0]))):
            raise ValueError((name, expected, row))
    return rows


def measure(folder, name, deadline):
    left = deadline - time.monotonic()
    if left <= 0:
        raise TimeoutError('measurement budget exhausted')
    output = subprocess.check_output(['./' + name], cwd=str(folder), timeout=left,
                                     universal_newlines=True)
    return parse(name, output)


def run(apps, streams, deadline):
    writers = {}
    for name, stream in streams.items():
        writers[name] = csv.writer(stream, lineterminator='\n')
        writers[name].writerow(('pair', 'trial', 'position', 'variant') + FIELDS[name])
    for pair in PAIRS:
        for name in ('probe', 'panel'):
            print('Timing', pair, name, flush=True)
            # Validate one full warm-up per version before collecting trials.
            for variant in next(orders(pair)):
                measure(apps / pair / variant, name, deadline)
            for trial, order in enumerate(orders(pair), 1):
                for position, variant in enumerate(order, 1):
                    rows = measure(apps / pair / variant, name, deadline)
                    for row in rows:
                        writers[name].writerow([pair, trial, position, variant] + row)
                streams[name].flush()


def main():
    deadline = time.monotonic() + 24 * 60
    if os.environ.get('SLURM_JOB_NUM_NODES') != '1' or os.uname().machine != 'aarch64':
        raise SystemExit('Expected a one-node AArch64 allocation')
    cpu = min(os.sched_getaffinity(0))
    os.sched_setaffinity(0, {cpu})
    if os.sched_getaffinity(0) != {cpu}:
        raise RuntimeError('could not pin the measurement process')
    print('Pinned to CPU', cpu, flush=True)
    apps = Path(os.environ['W']) / 'apps'
    data = Path(os.environ['DATA'])
    with (data / 'probe.csv').open('x', newline='') as probe, \
            (data / 'panel.csv').open('x', newline='') as panel:
        run(apps, {'probe': probe, 'panel': panel}, deadline)
    print('PROBE AND PANEL PASS')


if __name__ == '__main__':
    main()
