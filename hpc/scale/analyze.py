# SPDX-License-Identifier: Apache-2.0
"""Check the native builds and paired measurements. Recompute report statistics."""
import argparse
import csv
import gzip
from hashlib import sha256
import math
from pathlib import Path
import re
from statistics import median

import mpi
import solve


HERE = Path(__file__).resolve().parent
VARIANTS = mpi.VARIANTS
PROGRAMS = ('smoke', 'probe', 'panel', 'hpl', 'osu', 'extra')
ALLOCATIONS = ('stack', 'pinned', 'local')
TRIALS = range(1, 5)
GROUPS = {'basic': ('barrier', 'bcast', 'allreduce', 'reduce'), 'stability': ('barrier',),
          'exchange': ('gather', 'scatter', 'allgather', 'alltoall'), 'point': mpi.POINT}


def require(ok, detail):
    if not ok:
        raise ValueError(detail)


def rows(folder, tag):
    with (folder / (tag + '.csv')).open(newline='') as stream:
        return list(csv.DictReader(stream))


def digest(value):
    return bool(re.fullmatch('[0-9a-f]{64}', value))


def builds(folder):
    coverage = rows(folder, 'grammar')
    require(len(coverage) == len({r['component'] for r in coverage}) == 24, 'compiler components')
    counts = ['accepted', 'rejected', 'bytes', 'items', 'bodies', 'nodes']
    totals = {key: sum(int(r[key]) for r in coverage) for key in counts}
    require(totals['rejected'] == 0 and all(totals[key] > 0 for key in
            ('accepted', 'bytes', 'items', 'bodies', 'nodes')), totals)
    print('Compiler file parsing', totals)
    assembly = {}
    for variant in ALLOCATIONS:
        for program in PROGRAMS:
            path = HERE.parent / 'aarch64/assembly' / variant / (program + '.s.gz')
            data = gzip.decompress(path.read_bytes())
            assembly[variant, program] = (len(data), sha256(data).hexdigest())
    for tag in ('native-assembly', 'bootstrap', 'second-selector'):
        pending = assembly.copy()
        for row in rows(folder, tag):
            key = row.get('allocation', row.get('variant')), row['program']
            size, expected = pending.pop(key)
            require(row['assembly_sha256'] == expected and (
                row['identical'] == 'yes' if tag == 'native-assembly' else
                row['match'] == 'PASS' and int(row['bytes']) == size), (tag, row))
        require(not pending, (tag, pending))
    expected = {'rattle-arm', 'driver.rs'} | {p + '.rs' for p in PROGRAMS} | {
        'lib' + p + '.a' for p in PROGRAMS}
    for row in rows(folder, 'selfbuild'):
        expected.remove(row['artifact'])
        require(digest(row['first_sha256']) and row['first_sha256'] == row['second_sha256']
                and row['match'] == 'PASS', row)
    require(not expected, expected)
    names = {'compiler/rattle-arm', 'compiler/rattle-parse', 'mid-compiler/rattle-mid',
             'rebuilt/rattle-mid', 'apps/reference/xhpl'}
    names.update('apps/reference/osu_' + name for name in mpi.POINT + mpi.COLLECTIVES)
    names.update(f'apps/{v}/{p}' for v in VARIANTS[1:] for p in PROGRAMS)
    for row in rows(folder, 'builds'):
        names.remove(row['program'])
        require(digest(row['sha256']), row)
    require(not names, names)
    variants = set(VARIANTS[1:])
    for row in rows(folder, 'checks'):
        variants.remove(row['variant'])
        require(tuple(int(row[k]) for k in ('solves', 'singular', 'invalid', 'smoke', 'mpi'))
                == (24, 6, 6, 2, 12), row)
        require(0 <= float(row['max_error']) < 1e-6 and 0 <= float(row['max_residual']) < 16, row)
    require(not variants, variants)
    print('Verified 34 build records, 14 rebuild pairs, 3 x 18 assembly matches and 3 regressions.')


def hpl(folder):
    for tag, ppn, n, count in [('pilot', 32, 16384, 4), ('primary', 64, 65536, 16)]:
        records = rows(folder, 'hpl-' + tag)
        require(len(records) == count, tag)
        nodes = int(records[0]['nodes'])
        p, q = solve.grid(nodes * ppn)
        layout = (nodes, ppn, nodes * ppn, n, 128, p, q, 1)
        require(nodes >= 2, layout)
        solves = {}
        for j, row in enumerate(records):
            t, pos = divmod(j, 4)
            v = solve.order(VARIANTS, t)[pos]
            require((row['variant'], int(row['trial']), int(row['position'])) == (v, t + 1, pos + 1), row)
            require(tuple(int(row[k]) for k in 'nodes ranks_per_node ranks n nb p q depth'.split())
                    == layout, row)
            residual = float(row['residual'])
            seconds, rate = float(row['seconds']), float(row['gflops'])
            require(0 <= residual < 16 and 0 < seconds < 1800 and 0 < rate < math.inf, row)
            ops = (2 / 3 * n + 1.5) * n * n / 1e9
            require(abs(ops / rate - seconds) < 0.006 + 0.0001 * seconds, row)
            if v != 'reference':
                swaps = int(row['swaps'])
                require(0 <= swaps < n, row)
                require(solves.setdefault(t, (residual, swaps)) == (residual, swaps), row)
        print(f'HPL {tag}: {nodes} nodes, {nodes * ppn} ranks, {p} x {q}, {count} solves')
    rates = {v: [float(r['gflops']) / 1000 for r in records if r['variant'] == v] for v in VARIANTS}
    times = {v: [float(r['seconds']) for r in records if r['variant'] == v] for v in VARIANTS}
    print('Median seconds, TFLOP/s [min, max], percent of Netlib (ratio of medians)')
    for v, x in rates.items():
        print(f'{v:10} {median(times[v]):.4f} {median(x):.4f} [{min(x):.4f}, {max(x):.4f}] '
              f'{100 * median(x) / median(rates["reference"]):.2f}%')
    for v in VARIANTS[:-1]:
        diffs = [100 * (a / b - 1) for a, b in zip(rates['dialect'], rates[v])]
        print(f'dialect vs {v}, paired %: {median(diffs):+.2f} [{min(diffs):+.2f}, {max(diffs):+.2f}]')
    return nodes


def collect(folder, group, nodes):
    ppn = 1 if group == 'point' else 64
    records = rows(folder, f'mpi-{group}-{ppn}')
    modes = GROUPS[group]
    data = {}
    for row in records:
        mode, size = row['mode'], int(row['size'])
        config = mpi.settings(mode, ppn, False, group)
        trial, position = int(row['trial']), int(row['position'])
        v, value = row['variant'], float(row['value'])
        require(trial in TRIALS and position in TRIALS and mode in modes, row)
        order = solve.order(VARIANTS, trial - 1 + modes.index(mode))
        require(v == order[position - 1] and 0 < value < math.inf, row)
        window = mpi.WINDOW if mode in mpi.STREAMS else 0
        require(row['unit'] == ('MB/s' if window else 'us'), row)
        require(tuple(int(row[k]) for k in 'nodes ranks_per_node ranks iterations warmups window'.split())
                == (nodes, ppn, nodes * ppn, config[1], config[2], window), row)
        key = (mode, size, trial, v)
        require(key not in data, key)
        data[key] = value
    summary = []
    for mode in modes:
        sizes = mpi.sizes(mode, mpi.settings(mode, ppn, False, group)[0])
        for size in sizes:
            x = {v: [data.pop((mode, size, t, v)) for t in TRIALS] for v in VARIANTS}
            med = {v: median(a) for v, a in x.items()}
            summary.append((mode, size, med, max(max(a) / min(a) for a in x.values())))
        print(f'{mode:10} {sizes[-1]:7d} ' + ' '.join(f'{med[v]:10.3f}' for v in VARIANTS))
    require(not data, list(data)[:3])
    return summary


def report(cases, label):
    print(f'{label}: {len(cases)} cases, {len(cases)*16} samples, '
          f'{sum(spread > 2 for *_, spread in cases)} cases with >2x spread for any build')
    # Within each (mode, bytes) compare four-trial medians. Use raw unit ratios.
    for v in VARIANTS[1:]:
        ratios = [r[v] / r['reference'] for _, _, r, _ in cases]
        print(f'{v:10} median ratio {median(ratios):.4f}, within 5% '
              f'{sum(0.95 <= y <= 1.05 for y in ratios)}/{len(cases)}, '
              f'within 10% {sum(0.9 <= y <= 1.1 for y in ratios)}/{len(cases)}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('data', type=Path, default=HERE / 'results', nargs='?')
    folder = parser.parse_args().data
    builds(folder)
    nodes = hpl(folder)
    pending = set(GROUPS['exchange'])
    for row in rows(folder, 'payload'):
        pending.remove(row['mode'])
        require(tuple(int(row[k]) for k in ('nodes', 'ranks', 'max_bytes', 'checks'))
                == (nodes, nodes * 64, 1024, 15) and row['status'] == 'PASS', row)
    require(not pending, pending)
    print('Verified 60 independent exchange payload checks.')
    print('Largest message medians in microseconds (bw and bibw in MB/s)')
    print('mode         bytes      ' + ' '.join(f'{v:>10}' for v in VARIANTS))
    basic = collect(folder, 'basic', nodes)
    exchange = collect(folder, 'exchange', nodes)
    point = collect(folder, 'point', 2)
    report(basic + exchange, 'Collective latency')
    report([x for x in point if x[0] == 'latency'], 'Two-rank latency')
    report([x for x in point if x[0] in mpi.STREAMS], 'Two-rank bandwidth')
    print('Separate 2,000-iteration barrier repeat')
    long_barrier = collect(folder, 'stability', nodes)
    print(f'Max spread across trials within a build {long_barrier[0][3]:.2f}x')
    print('PASS')


if __name__ == '__main__':
    main()
