# SPDX-License-Identifier: Apache-2.0
"""Validate the HPL trial design and regenerate throughput and phase summaries."""
from collections import defaultdict
import csv
import itertools
import math
from pathlib import Path
from statistics import median
import sys

LEVELS = ('O0', 'O1', 'O2', 'O3', 'lto')
GRIDS = [(4096, 64, 2, 2), (4096, 64, 2, 4), (8192, 64, 2, 4), (8192, 128, 4, 2)]
PHASES = ('select', 'swap', 'pivot_bcast', 'eliminate', 'pack', 'pivots',
          'lower_bcast', 'trsm', 'upper_bcast', 'gemm', 'solve')
KEY = 'pair n nb p q panel solve depth trial position variant phase'.split()


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def read(root, name):
    with (root / (name + '.csv')).open() as stream:
        yield from csv.DictReader(stream)


def design(name):
    if name == 'levels':
        for level in LEVELS:
            yield level, GRIDS[1], 'blocked', 0, False
    else:
        for grid in GRIDS:
            yield 'O3', grid, 'blocked', 1, False
        for panel in ('blocked', 'classic'):
            for profile in (False, True):
                yield 'O3', GRIDS[1], panel, 0, profile


def examine(root, name, grouped):
    source = {}
    worst = 0.0
    for row in read(root, name):
        key = tuple(row[f] for f in KEY)
        require(key not in source, key)
        source[key] = row
    base, candidate = ('grace', 'convert') if name == 'convert' else ('generic', 'grace')
    trio = ('reference', base, candidate)
    lookahead = []
    timed = 0
    for pair, grid, panel, depth, profile in design(name):
        case = (pair, *grid, panel, 'blas' if depth else 'scalar', depth)
        if name == 'levels':
            orders = [trio[i:] + trio[:i] for i in range(3)]
        elif panel == 'classic' or profile:
            orders = [(base, candidate), (candidate, base)] * 3
        else:
            orders = list(itertools.permutations(trio))
        if name == 'replicate':
            orders.reverse()
        for trial, order in enumerate(orders, 1):
            reference_check = set()
            rates = {}
            for pos, variant in enumerate(order, 1):
                key = tuple(map(str, (*case, trial, pos, variant)))
                if profile:
                    phases = {}
                    for phase in PHASES:
                        row = source.pop(key + (phase,))
                        avg, peak = float(row['mean_s']), float(row['max_s'])
                        require(not row['gflops'] and not row['seconds'] and 0 <= avg <= peak < math.inf, row)
                        phases[phase] = avg
                    require(phases['eliminate'] > 0, key)
                    for phase, value in phases.items():
                        grouped[name, case, phase, base, candidate][trial][variant] = value
                    # Fractions refer to the sum of recorded mean phase times.
                    share = 100 * phases['eliminate'] / sum(phases.values())
                    grouped[name, case, 'eliminate_pct', base, candidate][trial][variant] = share
                else:
                    row = source.pop(key + ('',))
                    n = grid[0]
                    rate = float(row['gflops'])
                    residual = float(row['residual'])
                    seconds = float(row['seconds'])
                    require(0 < rate < math.inf and 0 <= residual < 16 and 0 < seconds < math.inf, row)
                    expected = n*n*(2*n/3+1.5) / (rate * 1e9)
                    tol = 0.005 + expected*0.000051 if variant == 'reference' else expected*1e-7
                    require(abs(seconds - expected) <= tol and not row['mean_s'], row)
                    if variant != 'reference':
                        require(0 <= int(row['swaps']) < n, row)
                        reference_check.add((residual, row['swaps']))
                    rates[variant] = rate
                    worst = max(worst, residual)
                    timed += 1
            if not profile:
                require(len(reference_check) == 1, (case, trial, reference_check))
                grouped[name, case, 'gflops', base, candidate][trial] = rates
                if depth:
                    lookahead.append(100 * (rates[candidate] / rates[base] - 1))
                    if name in ('study', 'replicate'):
                        grouped['pooled', case, 'gflops', base, candidate][(name, trial)] = rates
    require(not source, list(source)[:3])
    print(name, timed, 'valid timed solves, max residual', worst)
    if lookahead:
        describe(name, lookahead)
    return lookahead


def describe(name, gains):
    print(name, 'lookahead {:+.3f}% ({} of {} wins), range {:+.2f}% to {:+.2f}%'.format(
        median(gains), sum(g > 0 for g in gains), len(gains), min(gains), max(gains)))


def main(root):
    groups = defaultdict(lambda: defaultdict(dict))
    gains = []
    for name in ('study', 'replicate', 'levels', 'convert'):
        changes = examine(root, name, groups)
        if name in ('study', 'replicate'):
            gains.extend(changes)
    describe('pooled', gains)
    from figure import draw
    draw(root, groups, GRIDS)
    with (root / 'hpl-summary.csv').open('w') as file:
        writer = csv.writer(file, lineterminator='\n')
        writer.writerow('study pair n nb p q panel solve depth metric trials reference generic grace convert baseline candidate median_gain_pct min_gain_pct max_gain_pct wins'.split())
        for (name, case, metric, a, b), trials in groups.items():
            records = list(trials.values())
            typical = [median(r[v] for r in records) if v in records[0] else ''
                       for v in ('reference', 'generic', 'grace', 'convert')]
            # A phase can have no work for a given algorithm.
            fast, slow = (b, a) if metric == 'gflops' else (a, b)
            stats = ['', '', '', '']
            if metric != 'eliminate_pct' and all(r[fast] > 0 and r[slow] > 0 for r in records):
                changes = [100*(r[fast]/r[slow]-1) for r in records]
                stats = [median(changes), min(changes), max(changes), sum(x > 0 for x in changes)]
            writer.writerow([name, *case, metric, len(records), *typical, a, b, *stats])


if __name__ == '__main__':
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / 'results')
