# SPDX-License-Identifier: Apache-2.0
"""Validate two-node MPI trials and compare each mode and message size.

Each input is a distinct experiment, including the two O3 runs. Positive
paired gains mean higher bandwidth or lower latency. Agreement uses absolute
differences of the measured medians, relative to the named comparator.
"""
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median
import sys


LEVELS = ('O0', 'O1', 'O2', 'O3', 'lto')
EXTRA = ('ibcast', 'iallreduce', 'multi_lat', 'put_latency', 'get_latency')
MODES = ('latency', 'bw', 'bibw', 'barrier', 'bcast', 'allreduce', 'gather',
         'allgather', 'scatter', 'alltoall', 'reduce') + EXTRA
TRIALS = ('1', '2', '3')
FIELDS = 'trial position variant mode ranks size unit value'.split()
SUMMARY = (
    'source level mode ranks size unit trials baseline candidate reference_median '
    'baseline_median candidate_median median_paired_gain_pct min_gain_pct max_gain_pct '
    'candidate_wins abs_diff_pct within_5_pct baseline_vs_reference_abs_pct '
    'baseline_within_5_pct candidate_vs_reference_abs_pct candidate_within_5_pct'
).split()


def ranks(mode):
    return '4' if mode in ('ibcast', 'iallreduce', 'multi_lat') else '2'


def cases():
    for mode in MODES:
        if mode == 'barrier':
            yield mode, ranks(mode), '0', 'us'
            continue
        bandwidth = mode in ('bw', 'bibw')
        low = 3 if mode in ('reduce', 'allreduce', 'iallreduce') else 0
        for power in range(low, 21 if bandwidth else 17):
            yield mode, ranks(mode), str(1 << power), 'MB/s' if bandwidth else 'us'


def read(path, header):
    with path.open(newline='') as stream:
        reader = csv.reader(stream)
        if next(reader, None) != header:
            raise ValueError(f'{path.name} has an unexpected header')
        for line, row in enumerate(reader, 2):
            if len(row) != len(header):
                raise ValueError(f'{path.name} line {line} has the wrong number of fields')
            yield line, row


def validate_payload(path, variants):
    header = 'variant mode ranks irregular_limit corruption'.split()
    pending = {(variant, mode, ranks(mode), 'PASS', 'REJECTED')
               for variant in variants for mode in EXTRA}
    for line, row in read(path, header):
        if tuple(row) not in pending:
            raise ValueError(f'{path.name} line {line} has an unexpected payload result {row}')
        pending.remove(tuple(row))
    if pending:
        raise ValueError(f'{path.name} missing checks for {sorted(pending)}')


def measurements(path, variants):
    # The launcher rotates left by one position after each trial.
    order = {(t, p, variants[(int(t) + int(p) - 2) % 3]) for t in TRIALS for p in TRIALS}
    readings = {key: {} for key in cases()}
    for line, row in read(path, FIELDS):
        trial, position, variant = row[:3]
        key = tuple(row[3:7])
        if (trial, position, variant) not in order or key not in readings:
            raise ValueError(f'{path.name} line {line} has an unexpected case or order {row}')
        if (variant, trial) in readings[key]:
            raise ValueError(f'{path.name} line {line} repeats a measurement {row}')
        try:
            value = Decimal(row[7])
        except InvalidOperation:
            raise ValueError(f'{path.name} line {line} has a nonnumeric value') from None
        if not value.is_finite() or value <= 0:
            raise ValueError(f'{path.name} line {line} has an invalid value {value}')
        readings[key][variant, trial] = value
    for key, values in readings.items():
        if len(values) != 9:
            raise ValueError(f'{path.name} has {len(values)} of 9 observations for {key}')
    return readings


def difference(comparator, value):
    return 100 * abs(value - comparator) / comparator


def summarize(path, level, baseline='generic', candidate='grace'):
    variants = ('reference', baseline, candidate)
    samples = measurements(path, variants)
    rows = []
    for key in cases():
        values = samples[key]
        reference, base, test = [median(values[v, t] for t in TRIALS) for v in variants]
        # NBC values in the input are pure communication times in microseconds.
        num, den = (candidate, baseline) if key[3] == 'MB/s' else (baseline, candidate)
        gains = [100 * (values[num, t] / values[den, t] - 1) for t in TRIALS]
        delta = difference(base, test)
        base_ref, test_ref = difference(reference, base), difference(reference, test)
        rows.append(dict(zip(SUMMARY, [
            path.name, level, *key, len(TRIALS), baseline, candidate, reference, base, test,
            median(gains), min(gains), max(gains), sum(g > 0 for g in gains),
            delta, int(delta <= 5), base_ref, int(base_ref <= 5), test_ref, int(test_ref <= 5),
        ])))
    return rows


def report(rows):
    def middle(field):
        return median(r[field] for r in rows)

    def count(field):
        return sum(r[field] for r in rows)

    first = rows[0]
    print(f"{first['source']:<20} {first['baseline']:>8} {first['candidate']:>9} "
          f"{middle('median_paired_gain_pct'):+8.3f} {middle('abs_diff_pct'):8.3f} "
          f"{count('within_5_pct'):8} {count('baseline_within_5_pct'):10} "
          f"{count('candidate_within_5_pct'):10}")


def main(directory):
    validate_payload(directory / 'payload.csv', ('generic', 'grace'))
    payload_checks = 10
    studies = [summarize(directory / 'mpi.csv', 'O3')]
    for level in LEVELS:
        studies.append(summarize(directory / f'mpi-levels-{level}.csv', level))
    studies.append(summarize(directory / 'mpi-convert.csv', 'O3', 'grace', 'convert'))
    validate_payload(directory / 'payload-convert.csv', ('grace', 'convert'))
    payload_checks += 10

    # Validate every input before replacing the single output file.
    with (directory / 'mpi-summary.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=SUMMARY, lineterminator='\n')
        writer.writeheader()
        for rows in studies:
            for row in rows:
                # Round only for display, after classifying the inclusive 5% boundary.
                writer.writerow({k: format(v, '.10g') if isinstance(v, Decimal) else v
                                 for k, v in row.items()})
    print(f'Verified {payload_checks} payload checks and 2,295 observations per file.')
    print('Gain and absolute difference are medians over 255 cases. '
          'The last three columns count cases within 5%.')
    print('File                     Base Candidate    Gain%    Abs.%     Pair   Base/OMB   Test/OMB')
    for rows in studies:
        report(rows)


if __name__ == '__main__':
    if len(sys.argv) > 2:
        raise SystemExit('Usage: python3 hpc/arm/summarize_mpi.py [DIRECTORY]')
    main(Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).parent / 'results')
