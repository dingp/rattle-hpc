# SPDX-License-Identifier: Apache-2.0
"""Run the Grace panel sweep or confirm one setting on each grid.

Use no arguments for the three-trial sweep. For six alternating pairs per
grid, pass --confirm STRIP ROWS once for both grids or twice in case order.
"""
import argparse
import csv
import importlib.util
import os
from pathlib import Path
import subprocess


CASES = ((4096, 64, 2, 4), (8192, 128, 4, 2))
BASELINE = ('grace', 8, 4)
SWEEP = (('panel', 4, 0), ('panel', 8, 4), ('panel', 16, 0),
         ('panel', 32, 4), BASELINE, ('panel', 4, 4),
         ('panel', 8, 0), ('panel', 16, 4), ('panel', 32, 0))


def orders(grid, confirm, trials):
    if confirm:
        pair = (BASELINE, ('panel', *confirm[grid % len(confirm)]))
        for i in range(trials):
            yield pair if (i + grid) % 2 == 0 else pair[::-1]
    else:
        # Shift both axes of a 3x3 layout. Each setting appears once in
        # each third and has mean position five on each grid.
        for i in range(3):
            order = [SWEEP[3 * ((r + i) % 3) + (c + i) % 3]
                     for r in range(3) for c in range(3)]
            yield order if grid == 0 else order[::-1]


def run(binary, case, setting, parse):
    variant, strip, rows = setting
    env = {key: value for key, value in os.environ.items() if not key.startswith('RH_')}
    env.update(RH_PANEL='blocked', RH_SOLVE='blas', RH_LOOKAHEAD='1',
               OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1')
    if variant == 'panel':
        env.update(RH_PANEL_STRIP=str(strip), RH_PANEL_ROWS=str(rows), RH_PANEL_WIDTH='128')
    command = ['srun', '-N2', '-n8', '--ntasks-per-node=4', '-c2', '--cpu-bind=cores',
               '--kill-on-bad-exit=1', str(binary), *map(str, case)]
    proc = subprocess.run(command, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, universal_newlines=True)
    print(proc.stdout, flush=True)
    proc.check_returncode()
    if 'solve=blas lookahead=1' not in proc.stdout:
        raise ValueError('unexpected solver or lookahead depth')
    return parse(proc.stdout, case, 'blocked', depth=1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirm', nargs=2, action='append', type=int, metavar=('STRIP', 'ROWS'))
    parser.add_argument('--trials', type=int, help='even number of confirmation pairs per case')
    args = parser.parse_args()
    if args.confirm:
        if len(args.confirm) > 2 or any(not (1 <= s <= 32 and 0 <= r <= 8)
                                       for s, r in args.confirm):
            parser.error('specify one or two settings within strip 1..32 and rows 0..8')
        if args.trials is not None and (args.trials < 2 or args.trials % 2):
            parser.error('confirmation requires an even number of trials >= 2')
    elif args.trials is not None:
        parser.error('--trials requires --confirm')
    if os.environ.get('SLURM_JOB_NUM_NODES') != '2':
        parser.error('expected a two-node allocation')

    root = Path(os.environ['W'])
    data = Path(os.environ['DATA'])
    data.mkdir(parents=True, exist_ok=True)
    # Load the suite validator by path because this runner shares its filename.
    spec = importlib.util.spec_from_file_location('suite_panels', str(root / 'suite/tests/panels.py'))
    suite = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(suite)
    binaries = {'grace': root / 'apps/O3/grace/hpl', 'panel': root / 'next/panel/hpl'}
    output = data / ('panel-confirm.csv' if args.confirm else 'panel.csv')
    with output.open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow('n nb p q trial position variant strip rows width seconds gflops residual swaps'.split())
        for grid, case in enumerate(CASES):
            residuals = {}
            swaps = None
            for trial, order in enumerate(orders(grid, args.confirm, args.trials or 6), 1):
                for pos, setting in enumerate(order, 1):
                    variant, strip, rows = setting
                    fields = [*case, trial, pos, variant, strip, rows, 128]
                    print('BEGIN', *fields, flush=True)
                    result = run(binaries[variant], case, setting, suite.parse)
                    residual, count = result[2:]
                    if swaps is None:
                        swaps = count
                    # Strip width changes the arithmetic grouping. Communication
                    # alone must reproduce the same residual at a fixed width.
                    if count != swaps or residual != residuals.setdefault(strip, residual):
                        raise ValueError(('inconsistent swaps or residual', fields, result, swaps, residuals))
                    writer.writerow(fields + list(result))
                    stream.flush()
    print('PANEL PASS', output.name, flush=True)


if __name__ == '__main__':
    main()
