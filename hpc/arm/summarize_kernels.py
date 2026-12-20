# SPDX-License-Identifier: Apache-2.0
"""Validate probe.csv and panel.csv and write per-case timing summaries.

Usage: python3 -B hpc/arm/summarize_kernels.py [DIRECTORY]

At fixed work, the throughput change from a baseline to Grace is
100 * (baseline_ns / grace_ns - 1). Compute it within each trial, then
take the median. Length zero is a correctness control in both harnesses.
"""
import argparse
import csv
import math
from pathlib import Path
from statistics import median

from probe import EXPECTED, FIELDS, VARIANTS, orders


LEVELS = ('O0', 'O1', 'O2', 'O3', 'lto')
COUNTS = {'probe': 4480, 'panel': 2464}
BASELINES = ('generic', 'nosve', 'novec')


def validate(name, stream):
    """Require exactly one measurement per scheduled trial, variant and case."""
    header = ('pair', 'trial', 'position', 'variant') + FIELDS[name]
    records = csv.reader(stream, strict=True)
    if tuple(next(records, ())) != header:
        raise ValueError(f'{name}.csv expected columns {header}')
    expected = {
        (pair, str(t), str(pos), variant, str(n), str(group), str(reps))
        for pair in LEVELS
        for t, order in enumerate(orders(pair), 1)
        for pos, variant in enumerate(order, 1)
        for n, group, reps in EXPECTED[name]
    }
    if len(expected) != COUNTS[name]:
        raise ValueError(f'{name} measurement schedule changed')

    samples = {}
    for line, row in enumerate(records, 2):
        key = tuple(row[:-1])
        if key not in expected:
            raise ValueError(f'{name}.csv line {line} unexpected or duplicate case {key}')
        expected.remove(key)
        pair, trial, _, variant, n, group, _ = key
        value = float(row[-1])
        if not 0 <= value < math.inf or (value == 0 and (name != 'probe' or n != '0')):
            raise ValueError(f'{name}.csv line {line} invalid timing {row[-1]}')
        samples[pair, int(n), int(group), variant, int(trial)] = value
    if expected:
        raise ValueError(f'{name}.csv missing {len(expected)} cases including {min(expected)}')
    return samples


def summarize(name, samples, stream):
    _, group_field, _, unit = FIELDS[name]
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow(['pair', 'n', group_field, 'reps', 'trials'] +
                    [f'{v}_median_{unit}' for v in VARIANTS] +
                    [f'grace_over_{v}_median_paired_pct' for v in BASELINES])
    print(f'{name} validated {COUNTS[name]} measurements including zero-length controls')
    for pair in LEVELS:
        variants = VARIANTS if pair == 'O3' else VARIANTS[:2]
        trials = 20 if pair == 'O3' else 4
        comparisons = {v: [] for v in BASELINES if v in variants}
        for n, group, reps in sorted(EXPECTED[name]):
            if n == 0:
                continue
            times = {v: [samples[pair, n, group, v, t] for t in range(1, trials + 1)]
                     for v in variants}
            changes = {}
            for baseline in comparisons:
                changes[baseline] = median(100 * (b / g - 1)
                                           for b, g in zip(times[baseline], times['grace']))
                comparisons[baseline].append(changes[baseline])
            writer.writerow([pair, n, group, reps, trials] +
                            [median(times[v]) if v in times else '' for v in VARIANTS] +
                            [changes.get(v, '') for v in BASELINES])
        for baseline, values in comparisons.items():
            wins = sum(x > 0 for x in values)
            print(f'{name} {pair} Grace vs {baseline} median across cases '
                  f'{median(values):+.2f}% ({wins}/{len(values)} faster)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, nargs='?',
                        default=Path(__file__).resolve().parent / 'results')
    directory = parser.parse_args().directory
    # Check both complete inputs before replacing either existing summary.
    samples = {}
    for name in COUNTS:
        with (directory / (name + '.csv')).open(newline='') as stream:
            samples[name] = validate(name, stream)
    for name in COUNTS:
        with (directory / (name + '-summary.csv')).open('w', newline='') as stream:
            summarize(name, samples[name], stream)


if __name__ == '__main__':
    main()
