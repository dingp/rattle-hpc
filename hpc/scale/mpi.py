# SPDX-License-Identifier: Apache-2.0
"""Compare OMB 7.5.3 and three Rattle paths for suite d91cb87.

Run once inside each allocation with --ppn 1, 8, 32 or 64. Collectives use
every allocated node. Only --ppn 1 includes two-node point-to-point runs.
--quick exercises the collective protocols once with smaller messages.
"""
import argparse
import csv
import math
import os
from pathlib import Path
import re
import subprocess
import time


VARIANTS = ('reference', 'grace', 'local', 'dialect')
POINT = ('latency', 'bw', 'bibw')
COLLECTIVES = ('barrier', 'bcast', 'allreduce', 'gather', 'allgather', 'scatter',
               'alltoall', 'reduce')
STREAMS = ('bw', 'bibw')
REDUCTIONS = ('allreduce', 'reduce')
WINDOW = 16
HEADER = ('trial position variant mode ranks size unit value nodes ranks_per_node '
          'iterations warmups window').split()


def settings(mode, ppn, quick, group='all'):
    """Return max bytes, iterations and warmups shared by all implementations."""
    if group == 'stability':
        return 1, 2000, 100
    if mode == 'latency':
        return 65536, 1000, 100
    if mode in STREAMS:
        return 1 << 20, 100, 10
    # The root of a gather/scatter and every allgather/alltoall participant
    # can hold ranks times this many bytes.
    limit = 8192 if mode in ('bcast', 'allreduce', 'reduce') else 1024
    if mode == 'barrier':
        limit = 1  # Nonzero allocation for Rattle. The measured size is zero.
    if quick:
        return min(limit, 64), 5, 2
    iterations, warmups = {1: (100, 10), 8: (50, 5), 32: (20, 4), 64: (20, 4)}[ppn]
    return limit, iterations, warmups


def sizes(mode, limit):
    if mode == 'barrier':
        return [0]
    first = 3 if mode in REDUCTIONS else 0
    return [1 << i for i in range(first, limit.bit_length())]


def arguments(variant, mode, config):
    limit, iterations, warmups = config
    if variant != 'reference':
        return ['./osu', mode, str(limit), str(iterations), str(warmups), str(WINDOW)]
    args = ['./osu_' + mode, '-i', str(iterations), '-x', str(warmups)]
    if mode != 'barrier':
        args += ['-m', f'{sizes(mode, limit)[0]}:{limit}']
    if mode in REDUCTIONS:
        args += ['-T', 'MPI_DOUBLE']
    if mode in STREAMS:
        args += ['-W', str(WINDOW), '-b', 'multiple']
    return args


def parse(text, variant, mode, ranks, config):
    """Follow suite/tests/levels.py with variable rank counts and size limits."""
    limit, iterations, warmups = config
    lines = text.splitlines()
    unit = 'MB/s' if mode in STREAMS else 'us'
    rows = []
    if variant == 'reference':
        titles = [s for s in lines if s.startswith('# OSU MPI ')]
        if len(titles) != 1 or 'v7.5.3' not in titles[0]:
            raise ValueError(('expected one OMB 7.5.3 result', titles))
        if mode != 'barrier':
            dtype = 'MPI_DOUBLE' if mode in REDUCTIONS else 'MPI_CHAR'
            if lines.count(f'# Datatype: {dtype}.') != 1:
                raise ValueError(('unexpected OMB datatype', mode, dtype))
        for line in lines:
            if re.match(r'^\s*\d', line):
                fields = line.split()
                if mode == 'barrier':
                    fields.insert(0, '0')
                size, value = fields
                rows.append((int(size), unit, float(value)))
    else:
        header = (f'# {mode} max_bytes={limit} iterations={iterations} '
                  f'warmups={warmups} window={WINDOW}')
        checks = [s for s in lines if s.startswith('CHECK ')]
        if lines.count(header) != 1 or checks != [f'CHECK ranks={ranks} status=PASS code=0']:
            raise ValueError(('arguments or message validation failed', header, checks))
        for line in lines:
            if line.startswith('OSU '):
                fields = dict(token.split('=', 1) for token in line.split()[1:])
                if (fields['name'], fields['ranks'], fields['unit']) != (mode, str(ranks), unit):
                    raise ValueError(line)
                rows.append((int(fields['bytes']), unit, float(fields['value'])))
    if ([row[0] for row in rows] != sizes(mode, limit)
            or any(not 0 < value < math.inf for _, _, value in rows)):
        raise ValueError(('invalid size series or metric', variant, mode, ranks, rows))
    return rows


def measure(apps, variant, mode, nodes, ppn, config, deadline):
    ranks = nodes * ppn
    command = ['srun', f'-N{nodes}', f'-n{ranks}', f'--ntasks-per-node={ppn}', '-c1',
               '--cpu-bind=cores', '--distribution=block:block', '--kill-on-bad-exit=1']
    command.extend(arguments(variant, mode, config))
    print('+', variant, *command, flush=True)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('MPI measurement budget exhausted')
    job = subprocess.run(command, cwd=str(apps / variant), timeout=remaining,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    try:
        job.check_returncode()
        rows = parse(job.stdout, variant, mode, ranks, config)
    except Exception:
        path = Path(os.environ['DATA']) / f'{variant}-{mode}.failure.log'
        path.write_text(job.stdout)
        print('\n'.join(s for s in job.stdout.splitlines() if 'cuDeviceGetCount' not in s)[:3000])
        raise
    print('PASS', variant, mode, ranks, len(rows), 'observations', flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ppn', type=int, choices=(1, 8, 32, 64))
    parser.add_argument('--group', choices=('all', 'basic', 'exchange', 'point', 'stability'), default='all')
    parser.add_argument('--trials', type=int)
    parser.add_argument('--first-trial', type=int, default=1)
    parser.add_argument('--modes', nargs='+', choices=COLLECTIVES)
    parser.add_argument('--quick', action='store_true')
    parser.add_argument('--variants', nargs='+', default=VARIANTS)
    args = parser.parse_args()
    if args.ppn is None and not args.quick:
        parser.error('select a rank count per node')
    ppn = args.ppn or 1
    variants = tuple(v for group in args.variants for v in group.split(','))
    if len(set(variants)) != len(variants) or not set(variants).issubset(VARIANTS):
        parser.error('choose distinct implementations')
    nodes = int(os.environ.get('SLURM_JOB_NUM_NODES', '0'))
    if nodes < 2 or not os.environ.get('SLURM_JOB_ID'):
        parser.error('run inside a multi-node Slurm allocation')
    if args.group == 'point' and (nodes != 2 or ppn != 1 or args.quick or args.modes):
        parser.error('point uses two nodes with --ppn 1 and fixed modes')
    if args.group == 'stability' and (ppn != 64 or args.quick or args.modes):
        parser.error('stability uses --ppn 64 and barrier alone')
    scale, data = Path(os.environ['SCALE']), Path(os.environ['DATA'])
    if not scale.is_absolute():
        parser.error('SCALE must be absolute')
    apps = scale / 'apps'
    os.environ.setdefault('SLURM_MPI_TYPE', 'pmix')
    os.environ.update(OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', DARSHAN_DISABLE='1')
    modes = {'basic': ('barrier', 'bcast', 'allreduce', 'reduce'),
             'exchange': ('gather', 'scatter', 'allgather', 'alltoall'),
             'point': POINT,
             'stability': ('barrier',),
             'all': (POINT if ppn == 1 and not args.quick else ()) + COLLECTIVES}[args.group]
    if args.modes:
        modes = tuple(args.modes)
    if len(set(modes)) != len(modes) or args.first_trial < 1:
        parser.error('select distinct modes and a positive starting trial')
    cases = [(mode, 2 if mode in POINT else nodes, settings(mode, ppn, args.quick, args.group))
             for mode in modes]
    for variant in variants:
        for mode, _, config in cases:
            path = apps / variant / arguments(variant, mode, config)[0]
            if not path.is_file() or not os.access(str(path), os.X_OK):
                raise FileNotFoundError(f'missing executable {variant}/{path.name}')

    trials = args.trials if args.trials is not None else (1 if args.quick else len(variants))
    if trials < 1:
        parser.error('positive trial count required')
    per_trial = sum(len(sizes(mode, config[0])) for mode, _, config in cases)
    deadline = time.monotonic() + 26 * 60
    data.mkdir(parents=True, exist_ok=True)
    output = data / ('mpi-quick.csv' if args.quick else f'mpi-{args.group}-{ppn}.csv')
    with output.open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(HEADER)
        for trial in range(args.first_trial - 1, args.first_trial - 1 + trials):
            counts = dict.fromkeys(variants, 0)
            for i, (mode, nn, config) in enumerate(cases):
                # Balance positions and immediate predecessors for the four builds.
                start = (trial + i) % len(variants)
                offsets = (0, 1, 3, 2) if len(variants) == 4 else range(len(variants))
                order = [variants[(start + j) % len(variants)] for j in offsets]
                print('TRIAL', trial + 1, mode, flush=True)
                for pos, variant in enumerate(order, 1):
                    rows = measure(apps, variant, mode, nn, ppn, config, deadline)
                    for size, unit, value in rows:
                        writer.writerow([trial + 1, pos, variant, mode, nn * ppn, size, unit,
                                         value, nn, ppn, config[1], config[2],
                                         WINDOW if mode in STREAMS else 0])
                    counts[variant] += len(rows)
                    stream.flush()
            if set(counts.values()) != {per_trial}:
                raise ValueError(('incomplete paired trial', counts))
    print('MPI PASS', output.name, trials, 'trials', len(variants), 'variants',
          per_trial, 'mode-size cases each')


if __name__ == '__main__':
    main()
