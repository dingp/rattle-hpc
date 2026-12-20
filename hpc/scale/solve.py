# SPDX-License-Identifier: Apache-2.0
"""Run one HPL grid with a single depth-one lookahead across all variants.

Use --quick --tag pilot for a single, medium-size trial before a full run.
"""
import argparse
import csv
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time


VARIANTS = ('reference', 'grace', 'local', 'dialect')
FIELDS = ('trial position variant nodes ranks_per_node ranks n nb p q depth '
          'seconds gflops residual swaps').split()


def grid(ranks):
    p = int(math.sqrt(ranks))
    while ranks % p:
        p -= 1
    return p, ranks // p


def order(variants, trial):
    # Every variant occupies each position once over four trials. The
    # twelve ordered pairs of adjacent variants occur exactly once as well.
    positions = (0, 1, 3, 2) if len(variants) == 4 else range(len(variants))
    return [variants[(trial + pos) % len(variants)] for pos in positions]


def netlib(template, case):
    lines = template.read_text().splitlines()
    if [lines[i].split()[0] for i in (4, 6, 8, 9, 12, 23)] != ['1', '1', '0', '1', '16.0', '1']:
        raise ValueError('expected the single-case row-major HPL.dat template')
    lines[5], lines[7], lines[10], lines[11] = map(str, case)
    lines[24] = '1'
    return '\n'.join(lines) + '\n'


def run(work, executable, variant, case, nodes, ppn, deadline, panels):
    cmd = ['srun', f'-N{nodes}', f'-n{nodes * ppn}', f'--ntasks-per-node={ppn}',
           '-c2', '--cpu-bind=cores', '--distribution=block:block', '--kill-on-bad-exit=1',
           str(executable)]
    reference = variant == 'reference'
    if not reference:
        cmd.extend(map(str, case))
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('HPL measurement budget exhausted')
    job = subprocess.run(cmd, cwd=str(work), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         universal_newlines=True, timeout=remaining)
    try:
        job.check_returncode()
        values = panels.parse(job.stdout, case, 'netlib' if reference else 'blocked', depth=1)
        if not reference:
            line, = [s for s in job.stdout.splitlines() if s.startswith('HPL ')]
            fields = dict(item.split('=', 1) for item in line.split()[1:])
            if fields['solve'] != 'blas' or fields['lookahead'] != '1':
                raise ValueError('unexpected solve or lookahead setting')
    except Exception:
        (work / (variant + '.failure.log')).write_text(job.stdout)
        lines = [s for s in job.stdout.splitlines() if 'cuDeviceGetCount' not in s]
        print('\n'.join(lines[:35] + lines[-5:]), file=sys.stderr)
        raise
    return values


def main():
    deadline = time.monotonic() + 27 * 60
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ppn', type=int, choices=(8, 32, 64), default=32)
    parser.add_argument('--n', type=int)
    parser.add_argument('--nb', type=int, default=128)
    parser.add_argument('--trials', type=int)
    parser.add_argument('--first-trial', type=int, default=1)
    parser.add_argument('--variants', nargs='+', default=VARIANTS)
    parser.add_argument('--tag', required=True)
    parser.add_argument('--quick', action='store_true')
    args = parser.parse_args()
    n = args.n if args.n is not None else (16384 if args.quick else 65536)
    trials = args.trials if args.trials is not None else (1 if args.quick else 4)
    if not 1 <= args.nb <= n <= 65536 or trials < 1:
        parser.error('expected 1 <= nb <= n <= 65536 and positive trials')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', args.tag):
        parser.error('use a filename-safe tag')
    variants = tuple(v for group in args.variants for v in group.split(','))
    if len(set(variants)) != len(variants) or not set(variants).issubset(VARIANTS):
        parser.error('select distinct variants from ' + ', '.join(VARIANTS))
    nodes = int(os.environ.get('SLURM_JOB_NUM_NODES', '0'))
    if nodes < 1 or not os.environ.get('SLURM_JOB_ID'):
        parser.error('run in a Slurm allocation')
    ranks = nodes * args.ppn
    case = (n, args.nb, *grid(ranks))
    scale, data = Path(os.environ['SCALE']), Path(os.environ['DATA'])
    if not scale.is_absolute():
        parser.error('SCALE must be absolute')
    suite = Path(os.environ.get('BENCHMARK_ROOT', scale.parent / 'suite'))
    sys.path.insert(0, str(suite / 'tests'))
    import panels

    os.environ.setdefault('SLURM_MPI_TYPE', 'pmix')
    os.environ.update(RH_PANEL='blocked', RH_SOLVE='blas', RH_LOOKAHEAD='1',
                      OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', DARSHAN_DISABLE='1')
    for name in ('RH_PROFILE', 'RH_DUMP_SOLUTION', 'RH_NETLIB_FIXTURE'):
        os.environ.pop(name, None)
    programs = {}
    for v in variants:
        executable = scale / 'apps' / v / ('xhpl' if v == 'reference' else 'hpl')
        if not executable.is_file() or not os.access(str(executable), os.X_OK):
            raise FileNotFoundError(f'missing executable {v}/{executable.name}')
        programs[v] = executable
    work = scale / ('run-' + args.tag)
    work.mkdir()
    if 'reference' in programs:
        template = programs['reference'].with_name('HPL.dat')
        (work / 'HPL.dat').write_text(netlib(template, case))
    data.mkdir(parents=True, exist_ok=True)
    print('HPL', args.tag, 'nodes', nodes, 'ppn', args.ppn, 'N NB P Q', *case, flush=True)
    with (data / ('hpl-' + args.tag + '.csv')).open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(FIELDS)
        for trial in range(args.first_trial - 1, args.first_trial - 1 + trials):
            match = {}
            for position, variant in enumerate(order(variants, trial), 1):
                result = run(work, programs[variant], variant, case, nodes, args.ppn,
                             deadline, panels)
                writer.writerow([trial + 1, position, variant, nodes, args.ppn, ranks,
                                 *case, 1, *result])
                stream.flush()
                seconds, rate, residual, swaps = result
                print(f'Trial {trial+1} step {position} {variant} {seconds:.4f}s '
                      f'{rate:.3f} GFLOP/s residual={residual:.8g} swaps={swaps}', flush=True)
                match[variant] = (residual, swaps)
                if len({pair for name, pair in match.items() if name != 'reference'}) > 1:
                    raise ValueError(('residual or pivot count mismatch', trial + 1, match))
    print('HPL PASS', args.tag, trials * len(variants), 'solves')


if __name__ == '__main__':
    main()
