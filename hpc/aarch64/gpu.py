# SPDX-License-Identifier: Apache-2.0
"""Compare host, staged and resident updates on a two-node, 2x1 HPL grid."""
import csv
import math
import os
from pathlib import Path
import random
import re
from statistics import median
import subprocess
import sys
import time


DEVICES = ('cpu', 'cuda', 'resident')
SEED = 27041
LAUNCH = ['srun', '-N2', '-n2', '-c2', '--ntasks-per-node=1', '--gpus-per-task=1',
          '--gpu-bind=single:1', '--cpu-bind=cores', '--kill-on-bad-exit=1']


def schedule(rng):
    """Randomize a Latin square so each mode occupies each position once."""
    modes = list(DEVICES)
    rng.shuffle(modes)
    orders = [modes[i:] + modes[:i] for i in range(3)]
    rng.shuffle(orders)
    return orders


def expected(n, nb, device, pivots=None):
    """Return DGEMM count and bounds on the aggregate transfer byte count."""
    if device == 'cpu':
        return 0, 0, 0
    calls = lower = upper = 0
    for start in range(0, n, nb):
        end = min(n, start + nb)
        width, rows, tail = end - start, n - end, n + 1 - end
        # Each active rank sends its local L strip and a full copy of U12.
        active = min(2, (rows + nb - 1) // nb)
        calls += active
        fixed = 8 * (rows * width + active * width * tail)
        if device == 'cuda':
            fixed += 16 * rows * tail
        else:
            # First upload of C, subsequent diagonal tails, next panel pulls.
            fixed += 8 * ((rows if start == 0 else width) * tail + rows * min(nb, rows))
            if start:
                # Each distinct external pivot slot moves twice, with one
                # unsigned row index. The serial fixtures supply exact counts.
                unit = 16 * tail + 4
                if pivots is None:
                    upper += unit * min(width, rows)
                else:
                    fixed += unit * len({p for p in pivots[start:end] if p >= end})
        lower += fixed
        upper += fixed
    return calls, lower, upper


def validate(text, case, device, panels, reference=None):
    lines = text.splitlines()
    devices = [line for line in lines if line.startswith('DEVICE ')]
    ranks = sorted(re.findall(r'^DEVICE rank=([01]) visible=1 name=.+ device_mpi=PASS$', text, re.M))
    if len(devices) != 2 or ranks != ['0', '1']:
        raise ValueError(('device visibility or MPI check', devices))
    update, = [line for line in lines if line.startswith('UPDATE ')]
    counters = re.fullmatch(r'UPDATE device=(\w+) calls=(\d+) bytes=(\d+)', update)
    if not counters or counters[1] != device:
        raise ValueError(update)
    calls, moved = int(counters[2]), int(counters[3])
    n, nb, _, _ = case
    count, low, high = expected(n, nb, device, reference[1] if reference else None)
    if calls != count or not low <= moved <= high or moved % 4:
        raise ValueError((update, 'expected', count, low, high))
    result = panels.parse(text, case, 'blocked')
    hpl, = [line for line in lines if line.startswith('HPL ')]
    options = dict(part.split('=', 1) for part in hpl.split()[1:])
    if options['solve'] != 'blas' or options['lookahead'] != '0':
        raise ValueError(hpl)
    solutions = [line for line in lines if line.startswith('SOLUTION ')]
    if reference:
        want, pivots = reference
        solution, = solutions
        got = list(map(float, solution.split()[1:]))
        tolerance = 1e-10 * max(1.0, max(map(abs, want)))
        if (len(got) != n or not all(map(math.isfinite, got))
                or max(abs(a - b) for a, b in zip(got, want)) > tolerance
                or result[3] != sum(i != p for i, p in enumerate(pivots))):
            raise ValueError(('serial solution or pivot mismatch', case, device))
    elif solutions:
        raise ValueError('solution dump in timing run')
    return (*result, calls, moved)


def run(binary, case, device, deadline, panels, reference=None):
    env = dict(os.environ, RH_DEVICE=device, RH_PANEL='blocked', RH_SOLVE='blas',
               RH_LOOKAHEAD='0', OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1')
    env.pop('RH_PROFILE', None)
    env.pop('RH_DUMP_SOLUTION', None)
    if reference:
        env['RH_DUMP_SOLUTION'] = '1'
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('GPU comparison exhausted its time budget')
    print('Running', device, *case, flush=True)
    job = subprocess.run(LAUNCH + [str(binary), *map(str, case)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         universal_newlines=True, timeout=remaining)
    print(job.stdout, flush=True)
    job.check_returncode()
    return validate(job.stdout, case, device, panels, reference)


def main():
    deadline = time.monotonic() + 23 * 60 + 30
    if os.environ.get('SLURM_JOB_NUM_NODES') != '2':
        raise SystemExit('Expected exactly two nodes')
    root, data = Path(os.environ['W']), Path(os.environ['DATA'])
    binary = root / 'next/gpu/hpl'
    sys.path.insert(0, str(root / 'suite/tests'))
    import check
    import panels

    data.mkdir(parents=True, exist_ok=True)
    fields = 'n nb p q trial position device seconds gflops residual swaps calls bytes'.split()
    rng = random.Random(SEED)
    print('GPU schedule seed', SEED, flush=True)
    with (data / 'gpu-checks.csv').open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(fields)
        for n, nb in ((73, 16), (137, 33)):
            case = (n, nb, 2, 1)
            reference = check.reference(check.matrix(n))
            for position, device in enumerate(DEVICES, 1):
                result = run(binary, case, device, deadline, panels, reference)
                writer.writerow([*case, 0, position, device, *result])
                stream.flush()
    with (data / 'gpu.csv').open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(fields)
        for n in (2048, 4096, 8192):
            case = (n, 64, 2, 1)
            rates = {v: [] for v in DEVICES}
            for trial, order in enumerate(schedule(rng), 1):
                for position, device in enumerate(order, 1):
                    result = run(binary, case, device, deadline, panels)
                    writer.writerow([*case, trial, position, device, *result])
                    rates[device].append(result[1])
                    stream.flush()
            print('Median GFLOP/s', n, {v: median(rates[v]) for v in DEVICES}, flush=True)
    print('GPU COMPARISON PASS')


if __name__ == '__main__':
    main()
