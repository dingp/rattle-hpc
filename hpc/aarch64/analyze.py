# SPDX-License-Identifier: Apache-2.0
"""Validate the Arm measurements and report medians. No third-party packages."""
from collections import defaultdict
import csv
import gzip
from hashlib import sha256
import math
from pathlib import Path
from statistics import median
import sys

import audit
import gpu
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / 'arm'))
import probe
import summarize_mpi as mpi

direct = ('stack', 'pinned', 'local')
methods = ('grace', *direct)


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def rows(root, name, count):
    with (root / (name + '.csv')).open() as stream:
        records = list(csv.DictReader(stream))
    require(len(records) == count, (name, count, len(records)))
    return records


def group(records, *fields):
    result = defaultdict(list)
    for row in records:
        result[tuple(row[k] for k in fields)].append(row)
    return result


def checks(root):
    if (root / 'host.csv').exists():
        host = {r['output']: r for r in rows(root, 'host', 25)}
        expected = {'arm-host'} | {k + '.mid' for k in audit.names}
        expected.update(v + '/' + k + '.s' for v in direct for k in audit.names)
        require(set(host) == expected, 'self build coverage')
        for k, r in host.items():
            require(r['seed_build_sha256'] == r['self_build_sha256'], k)
            if k.endswith('.s'):
                stream = gzip.decompress((here / 'assembly' / (k + '.gz')).read_bytes())
                require(sha256(stream).hexdigest() == r['seed_build_sha256'], k)
    if (root / 'jobs.csv').exists():
        for job in rows(root, 'jobs', 20):
            require(job['state'] == 'COMPLETED' and job['exit_code'] == '0:0' and
                    0 < int(job['nodes']) <= 2 and job['elapsed'] <= job['limit'] <= '00:28:00', job)
    configurations = set()
    for name, count in [('direct', 6), ('local', 3), ('panel', 6)]:
        for row in rows(root, 'check-' + name, count):
            require(row['status'] == 'PASS', row)
            configurations.add('-'.join(row[k] or '0' for k in
                                        ('variant', 'panel', 'solve', 'depth', 'strip', 'rows')))
    require(len(configurations) == 15, configurations)
    for row in rows(root, 'validation', 15):
        configurations.remove(row['configuration'])
        full = 'blocked-scalar' in row['configuration']
        counts = tuple(int(row[k]) for k in ('serial_solves', 'singular_rejections',
                                             'invalid_rejections', 'smoke_runs', 'mpi_checks'))
        require(counts == ((24, 6, 6, 2, 12) if full else (24, 6, 3, 0, 0)), row)
        require(0 <= float(row['largest_residual']) < 16, row)
    codes = {(r['variant'], r['program']): r for r in rows(root, 'code', 24)}
    require(set(codes) == {(v, k) for v in methods for k in audit.names}, 'code coverage')
    for key, row in codes.items():
        require(int(row['text']) == 4 * int(row['words']) > 0, row)
    todo = {(v, k) for v in direct for k in audit.names}
    total = words = 0
    for row in rows(root, 'encoding', 18):
        v, k = row['variant'], row['program']
        todo.remove((v, k))
        source = gzip.decompress((here / 'assembly' / v / (k + '.s.gz')).read_bytes())
        require(sha256(source).hexdigest() == row['assembly_sha256'] and row['match'] == 'PASS', row)
        counts, _ = audit.expand(source.decode())
        require(all(counts[op] == int(row[op]) for op in audit.kinds), row)
        total += sum(counts.values())
        words += int(codes[v, k]['words'])
    print('Raw instructions', total, 'of', words, 'disassembled words')
    for v in methods:
        row = codes[v, 'hpl']
        print('HPL', v, row['words'], 'words', int(row['loads']) + int(row['stores']), 'loads and stores')


def timings(root, name, count):
    result = rows(root, name, count)
    for r in result:
        n = int(r['n'])
        time, rate = float(r['seconds']), float(r['gflops'])
        require(0 < time < math.inf and 0 < rate < math.inf and 0 <= float(r['residual']) < 16, r)
        expected = n * n * (2 * n / 3 + 1.5) / (rate * 1e9)
        if r.get('variant') == 'reference':
            require(abs(expected - time) <= 0.005 + 0.000051 * expected, r)
        else:
            require(0 <= int(r['swaps']) < n and abs(expected - time) <= 1e-7 * expected, r)
    return result


def paired(records, key, value, variants, count, balance=True):
    samples = {v: [] for v in variants}
    positions = defaultdict(list)
    for trial in range(1, count + 1):
        trial_rows = [r for r in records if int(r['trial']) == trial]
        order = {key(r): int(r['position']) for r in trial_rows}
        require(set(order) == set(variants) and sorted(order.values()) == list(range(1, len(variants) + 1)), order)
        for r in trial_rows:
            samples[key(r)].append(float(r[value]))
            positions[key(r)].append(int(r['position']))
    require(len(records) == len(variants) * count, 'trial count')
    if balance:
        for v in variants:
            require(sum(positions[v]) * 2 == count * (1 + len(variants)), (v, positions[v]))
    return samples


def ratio(samples, a, b):
    return median(x / y for x, y in zip(samples[a], samples[b]))


def kernels(root):
    for name, field, time in [('probe', 'offset', 'ns_call'), ('panel', 'rows', 'ns_row')]:
        records = rows(root, 'kernel-' + name, 32 * len(probe.EXPECTED[name]))
        grouped = group(records, 'n', field, 'reps')
        require(set(grouped) == {tuple(map(str, case)) for case in probe.EXPECTED[name]}, name)
        pairs = []
        for (n, _, _), cases in grouped.items():
            times = paired(cases, lambda r: r['variant'], time, methods, 8)
            if name == 'probe' and n == '0':
                continue
            require(all(0 < float(r[time]) < math.inf for r in cases), cases[0])
            pairs.append(times)
        print(name, len(pairs), 'cases. Median local speed relative to each method',
              {v: round(median(ratio(x, v, 'local') for x in pairs), 5) for v in methods})


def solvers(root):
    cases = group(timings(root, 'hpl', 75), 'n', 'nb', 'p', 'q', 'solve', 'depth')
    require(len(cases) == 3, 'solver cases')
    for case, records in cases.items():
        rates = paired(records, lambda r: r['variant'], 'gflops', ('reference', *methods), 5)
        require(len({(r['residual'], r['swaps']) for r in records if r['variant'] != 'reference'}) == 1, case)
        print('HPL', *case, {k: round(median(v), 3) for k, v in rates.items()},
              'local vs stack, GCC', round(ratio(rates, 'local', 'stack'), 4),
              round(ratio(rates, 'local', 'grace'), 4))
    phases = group(rows(root, 'phases', 176), 'phase')
    require(len(phases) == 11, 'diagnostic phases')
    for (phase,), records in phases.items():
        require(all(0 <= float(r['mean_s']) <= float(r['max_s']) < math.inf for r in records), phase)
        times = paired(records, lambda r: r['variant'], 'mean_s', methods, 4)
        print(phase, 'ms', {k: round(1000 * median(v), 3) for k, v in times.items()})


def communication(root):
    print('MPI file, baseline, candidate, paired gain %, absolute difference %,',
          'within 5% of baseline, baseline and candidate within 5% of OMB')
    for folder, a, b in [(root / 'first', 'stack', 'pinned'), (root, 'grace', 'local')]:
        mpi.validate_payload(folder / 'payload.csv', (a, b))
        summary = mpi.summarize(folder / 'mpi.csv', 'O3', a, b)
        require(len(summary) == 255, folder)
        mpi.report(summary)
        row = summary[0]
        print('Latency 1 B', *(row[k + '_median'] for k in ('reference', 'baseline', 'candidate')))
        largest = max(summary, key=lambda r: r['abs_diff_pct'])
        print('Largest difference', largest['mode'], largest['size'], float(largest['abs_diff_pct']))


def accelerators(root):
    fixtures = timings(root, 'gpu-checks', 6)
    require({(r['n'], r['nb'], r['device']) for r in fixtures} ==
            {(n, nb, d) for n, nb in [('73', '16'), ('137', '33')] for d in gpu.DEVICES}, 'GPU fixtures')
    for name, devices, trials, sizes, widths in [('gpu', gpu.DEVICES, 3, (2048, 4096, 8192), (64,)),
                                                 ('blocks', ('cuda', 'resident'), 4, (8192, 16384), (64, 128, 256))]:
        count = trials * len(devices) * len(sizes) * len(widths)
        cases = group(timings(root, name, count), 'n', 'nb')
        require(set(cases) == {(str(n), str(nb)) for n in sizes for nb in widths}, name)
        for (n, nb), records in cases.items():
            rates = paired(records, lambda r: r['device'], 'gflops', devices, trials)
            byte_counts = {}
            for row in records:
                mode, moved = row['device'], int(row['bytes'])
                calls, lo, hi = gpu.expected(int(n), int(nb), mode)
                require((row['p'], row['q']) == ('2', '1') and calls == int(row['calls'])
                        and lo <= moved <= hi and moved == byte_counts.setdefault(mode, moved), row)
            require(len({(r['swaps'], r['residual']) for r in records if r['device'] != 'cpu'}) == 1, n)
            ratios = [x / y for x, y in zip(rates['resident'], rates['cuda'])]
            print(name, n, nb, {v: round(median(x), 3) for v, x in rates.items()}, byte_counts,
                  'resident/staged', [round(x, 4) for x in (min(ratios), median(ratios), max(ratios))])


def tuning(root):
    def key(row):
        return row['variant'] + '-' + row['strip'] + '-' + row['rows']
    base = 'grace-8-4'
    sweep = [f'panel-{s}-{r}' for s in (4, 8, 16, 32) for r in (0, 4)]
    for name, count, trials in [('panel', 54, 3), ('panel-confirm', 24, 6)]:
        cases = group(timings(root, name, count), 'n')
        require(set(cases) == {('4096',), ('8192',)}, name)
        for (n,), records in cases.items():
            require(len({r['swaps'] for r in records}) == 1, n)
            for subset in group(records, 'strip').values():
                require(len({r['residual'] for r in subset}) == 1, n)
            candidates = sweep if name == 'panel' else ['panel-16-4' if n == '4096' else 'panel-4-4']
            rates = paired(records, key, 'gflops', [base] + candidates, trials)
            print(name, n, {v: round(median(x), 3) for v, x in rates.items()})
            if name == 'panel':
                print('Gather vs reduction, %',
                      [round(100 * (ratio(rates, f'panel-{s}-4', f'panel-{s}-0') - 1), 2) for s in (4, 8, 16, 32)])
            else:
                print('Confirmation paired gains, %',
                      [round(100 * (a / b - 1), 3) for a, b in zip(rates[candidates[0]], rates[base])])


if __name__ == '__main__':
    data = Path(sys.argv[1]) if len(sys.argv) == 2 else here / 'results'
    for study in (checks, kernels, communication, solvers, tuning, accelerators):
        study(data)
    print('AARCH64 ANALYSIS PASS')
