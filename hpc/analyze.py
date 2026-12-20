# SPDX-License-Identifier: Apache-2.0
"""Validate archived trials and summarize them with the Python standard library."""
import csv
import hashlib
import math
from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

PAIRS = 'O0-base O1-dev O2-dev O2-o3 O3-o3 lto-whole O3-base O3-dev O3-whole'.split()
COMPILERS = ('upstream', 'zen3')
ALL = ('reference',) + COMPILERS
DATA = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent / 'results'


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def read(name):
    with (DATA / (name + '.csv')).open() as file:
        return list(csv.DictReader(file))


def verify():
    if (DATA / 'proof').is_dir():
        root = Path(__file__).resolve().parent
        for profile in ('generic', 'zen3'):
            proof = (DATA / 'proof' / (profile + '.log')).read_text().splitlines()
            require(proof[-1] == 'VECTOR THEOREM AND TYPING PASS', profile)
            for line in proof[2:6]:
                digest, name = line.split()
                path = root / 'check_vector.py' if name == '../check_vector.py' else root.parent / 'rattle' / name
                text = path.read_bytes()
                if profile == 'zen3' and name.endswith('gain.rt'):
                    text = text.replace(b'const ZEN3: bool = false;', b'const ZEN3: bool = true;')
                require(hashlib.sha256(text).hexdigest() == digest, name)
    compilers = {name: digest for digest, name in
                 (line.split() for line in (DATA / 'compilers.sha256').read_text().splitlines())}
    require(set(compilers) == {'seed', 'upstream', 'zen3'} and
            compilers['upstream'] != compilers['zen3'], 'compiler digests')
    hosted = [line.split()[0] for line in (DATA / 'selfhost.sha256').read_text().splitlines()]
    require(len(hosted) == 3 and hosted[0] == compilers['zen3'] and hosted[1] == hosted[2], 'self-host')
    checks = read('checks')
    expected = {(p, v, 'blocked', 'scalar', '0', 'hpl osu', 'PASS') for p in PAIRS for v in COMPILERS}
    expected |= {('O3-o3', v, p, s, d, 'hpl', 'PASS') for v in COMPILERS
                 for p, s, d in [('classic', 'scalar', '0'), ('blocked', 'blas', '1')]}
    require(len(checks) == 22 and {tuple(r.values()) for r in checks} == expected, 'regression cases')
    extras = {'ibcast', 'iallreduce', 'multi_lat', 'put_latency', 'get_latency'}
    payload = read('payload')
    require(len(payload) == 10 and all((r['irregular_limit'], r['corruption']) == ('PASS', 'REJECTED')
            for r in payload) and {(r['variant'], r['mode']) for r in payload} ==
            {(v, m) for v in COMPILERS for m in extras}, 'payload checks')
    binaries = read('binaries')
    programs = {(p, name) for p in PAIRS for name in ('hpl', 'osu', 'extra')} | {('O3-o3','probe')}
    hashes = {(r['pair'], r['program'], r['variant']): r['text_sha256'] for r in binaries}
    executables = {(r['pair'], r['program'], r['variant']): r['executable_sha256'] for r in binaries}
    require(len(hashes) == len(binaries) == 84, 'binary manifest')
    for p, name in sorted(programs):
        seed, stock, tuned = (hashes[p, name, v] for v in ('seed',) + COMPILERS)
        require(seed == stock, ('seed mismatch', p, name))
        if name in ('osu', 'extra'):
            require(len({executables[p, name, v] for v in ('seed',) + COMPILERS}) == 1,
                    ('MPI executable mismatch', p, name))
        if seed != tuned:
            print('Changed machine code', p, name)
    print('Build and application checks passed')


def rows(source):
    for row in read(source):
        if source == 'probe':
            yield (row['n'], row['offset']), row, 'ns/row', row['ns_call'], COMPILERS, 20
        elif source == 'panel':
            yield (row['n'], row['rows']), row, 'ns/row', row['ns_row'], COMPILERS, 20
        elif source == 'mpi':
            yield (row['mode'], row['ranks'], row['size']), row, row['unit'], row['value'], ALL, 3
        else:
            case = tuple(row[k] for k in 'pair n nb p q panel solve depth phase'.split())
            if row['phase']:
                require(not row['gflops'] and float(row['max_s']) >= float(row['mean_s']) >= 0, row)
                if row['phase'] == 'eliminate':
                    yield case, row, 's', row['mean_s'], COMPILERS, 6
            else:
                require(0 <= float(row['residual']) < 16 and float(row['seconds']) > 0, row)
                variants = ALL if row['panel'] == 'blocked' else COMPILERS
                yield case, row, 'GFLOP/s', row['gflops'], variants, (3 if source == 'levels' else 6)


def summarize(source, fields, count):
    groups = defaultdict(dict)
    meta = {}
    for key, r, unit, value, variants, trials in rows(source):
        v, t, pos = r['variant'], int(r['trial']), int(r['position'])
        require(1 <= t <= trials and v in variants and 1 <= pos <= len(variants), r)
        require(0 < float(value) < math.inf and (v,t) not in groups[key], r)
        require(meta.setdefault(key, (unit, variants, trials)) == (unit, variants, trials), key)
        groups[key][v,t] = float(value), pos
    require(len(groups) == count, (source, len(groups)))
    if source == 'levels':
        require({k[0] for k in groups} == set(PAIRS), 'level coverage')
    if source == 'mpi':
        require(len({k[0] for k in groups}) == 16, 'mode coverage')
    if source in ('study', 'replicate'):
        raw = read(source)
        require(len(raw) == 366 and sum(bool(r['phase']) for r in raw) == 264, 'phase coverage')
        require(len({(r['panel'], r['trial'], r['variant'], r['phase'])
                     for r in raw if r['phase']}) == 264, 'duplicated phase')
    if source in ('study', 'replicate', 'levels'):
        checks = defaultdict(list)
        for r in read(source):
            if not r['phase'] and r['variant'] in COMPILERS:
                case = tuple(r[k] for k in 'pair n nb p q panel solve depth trial'.split())
                checks[case].append((r['residual'], r['swaps']))
        for case, outcomes in checks.items():
            require(len(outcomes) == 2 and outcomes[0] == outcomes[1], ('solve mismatch', case))
    output = DATA / (source + '-summary.csv')
    with output.open('w') as f:
        out = csv.writer(f, lineterminator='\n')
        out.writerow(fields.split() + ['unit', 'trials', 'reference', 'upstream', 'zen3',
                      'median_paired_gain_pct', 'min_gain_pct', 'max_gain_pct', 'zen3_wins'])
        for key, data in sorted(groups.items(), key=lambda item: [
                int(x) if x.isdigit() else x for x in item[0]]):
            unit, variants, trials = meta[key]
            runs = range(1, trials+1)
            require(len(data) == len(variants)*trials, key)
            for trial in runs:
                require(len({data[v,trial][1] for v in variants}) == len(variants), key)
            for variant in variants:
                require(sorted(data[variant,t][1] for t in runs) ==
                        sorted(list(range(1,len(variants)+1)) * (trials//len(variants))), key)
            med = [median(data[v,t][0] for t in runs) if v in variants else '' for v in ALL]
            fast, slow = ('zen3','upstream') if unit in ('GFLOP/s','MB/s') else COMPILERS
            gain = [100*(data[fast,t][0]/data[slow,t][0]-1) for t in runs]
            out.writerow([*key, unit, trials, *med, median(gain), min(gain), max(gain),
                          sum(g > 0 for g in gain)])
    print('Validated', len(groups), 'comparisons for', source)


def report():
    # Keep job and trial together. Each allocation contributes six paired trials per case.
    pooled = defaultdict(list)
    for source in ('study', 'replicate'):
        rates = defaultdict(dict)
        for r in read(source):
            if r['depth'] == '1' and not r['phase']:
                key = tuple(r[k] for k in ('n', 'nb', 'p', 'q'))
                rates[key, r['trial']][r['variant']] = float(r['gflops'])
        require(len(rates) == 24, 'lookahead trial count')
        for (case, trial), group in rates.items():
            pooled[case].append(100 * (group['zen3'] / group['upstream'] - 1))
    require(len(pooled) == 4 and all(len(values) == 12 for values in pooled.values()), 'lookahead grids')
    for case in sorted(pooled):
        print('Lookahead', *case, 'paired gain {:+.3f}%'.format(median(pooled[case])))
    gains = [x for samples in pooled.values() for x in samples]
    print('Lookahead across 48 pairs {:+.3f}% ({} wins)'.format(median(gains), sum(g > 0 for g in gains)))
    messages = read('mpi-summary')
    for left, right in [('upstream', 'zen3'), ('reference', 'upstream'), ('reference', 'zen3')]:
        delta = [100 * abs(float(r[right]) / float(r[left]) - 1) for r in messages]
        print('MPI', left, right, 'median absolute difference {:.3f}% ({} within 5%)'.format(
              median(delta), sum(x <= 5 for x in delta)))


if __name__ == '__main__':
    verify()
    summarize('levels', 'pair n nb p q panel solve depth phase', 9)
    summarize('study', 'pair n nb p q panel solve depth phase', 8)
    summarize('replicate', 'pair n nb p q panel solve depth phase', 8)
    summarize('probe', 'n offset', 40)
    summarize('panel', 'n rows', 22)
    summarize('mpi', 'mode ranks size', 255)
    report()
