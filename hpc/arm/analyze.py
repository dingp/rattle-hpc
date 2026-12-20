# SPDX-License-Identifier: Apache-2.0
"""Recheck the archived evidence with the Python standard library."""
import csv
from hashlib import sha256
import gzip
import math
from pathlib import Path
from statistics import median
import subprocess
import sys

from summarize_hpl import read, require, LEVELS

HERE = Path(__file__).resolve().parent


def artifacts(root):
    with (root / 'sources.sha256').open() as stream:
        manifest = dict(line.split()[::-1] for line in stream)
    programs = ('smoke', 'probe', 'panel', 'hpl', 'osu', 'extra')
    if (root / 'host.csv').exists():
        hosts = list(read(root, 'host'))
        require(len(hosts) == 7 and {r['output'] for r in hosts} ==
                {'arm-host', *(p + '.mid' for p in programs)}, 'host output coverage')
        for r in hosts:
            require(r['seed_build_sha256'] == r['self_build_sha256'] and r['identical'] == 'yes', r)
            if r['output'].endswith('.mid'):
                require(manifest['mid/' + r['output']] == r['self_build_sha256'], r)
    for name in programs:
        graph = gzip.decompress((HERE / 'graphs' / (name + '.mid.gz')).read_bytes())
        require(sha256(graph).hexdigest() == manifest['mid/' + name + '.mid'], name)
        a, b = (manifest[p + '/' + name + '.c'] for p in ('generated', 'converted'))
        require((a == b) == (name in ('probe', 'panel')), name)
    refs = list(read(root, 'reference'))
    require(len(refs) == 90, 'five sets of 17 reference programs plus HPL.dat')
    for pair in LEVELS:
        group = {r['program'] for r in refs if r['pair'] == pair}
        require(len(group) == 18 and {'xhpl', 'HPL.dat'} <= group, pair)
    pending = {(level, variant, program) for level in LEVELS for program in programs
               for variant in (('generic', 'grace', 'convert', 'nosve', 'novec') if level == 'O3'
                               else ('generic', 'grace'))}
    o3 = {}
    for row in read(root, 'assembly'):
        level, variant, program = (row[k] for k in ('pair', 'variant', 'program'))
        pending.remove((level, variant, program))
        require(int(row['instructions']) > 0 and row['scope'] == ('linked' if level == 'lto' else 'generated'), row)
        if variant in ('generic', 'nosve'):
            require(not int(row['sve_register']), row)
        if level == 'O3':
            o3[variant, program] = row
    require(not pending, pending)
    for program in programs:
        a, b = o3['grace', program], o3['convert', program]
        if program in ('probe', 'panel'):
            require(a['executable_sha256'] == b['executable_sha256'], program)
        else:
            require(int(b['ucvtf']) > int(a['ucvtf']), program)
    print('Verified six graph digests, 78 AArch64 code records and five reference sets')


def validation(root):
    expected = set()
    for level in LEVELS:
        for variant in (('generic', 'grace', 'nosve', 'novec', 'convert') if level == 'O3'
                        else ('generic', 'grace')):
            expected.add((level, variant, 'blocked', 'scalar', '0'))
            if level == 'O3':
                expected.add((level, variant, 'classic', 'scalar', '0'))
                expected.add((level, variant, 'blocked', 'blas', '1'))
    cols = 'pair variant panel solve lookahead'.split()
    tests = list(read(root, 'checks')) + list(read(root, 'checks-convert'))
    require(len(tests) == 23 and all(r['status'] == 'PASS' for r in tests), 'regression status')
    require({tuple(r[k] for k in cols) for r in tests} == expected, 'validation design')
    rows = list(read(root, 'validation'))
    for row in rows:
        expected.remove(tuple(row[k] for k in cols))
        require(0 <= float(row['largest_residual']) < 16 and
                0 <= float(row['largest_error']) < math.inf, row)
    require(not expected, expected)
    for key, count in zip('serial_solves singular_rejections invalid_rejections smoke_runs mpi_checks netlib_matrix_matches'.split(),
                          (552, 138, 108, 26, 156, 3)):
        require(sum(int(row[key]) for row in rows) == count, key)
    print('Verified 23 configurations and 552 independent solves')


def gpu(root):
    results = {}
    for r in read(root, 'gpu'):
        n, trial, device = int(r['n']), int(r['trial']), r['device']
        key = n, trial, device
        require(key not in results and 0 <= float(r['residual']) < 16 and
                (int(r['offloads']) > 0) == (device == 'cuda'), r)
        require(0 < float(r['gflops']) < math.inf and float(r['seconds']) > 0, r)
        results[key] = float(r['gflops'])
    require(len(results) == 12, 'GPU coverage')
    for n in (2048, 4096):
        cpu, cuda = (median(results[n, i, dev] for i in (1, 2, 3)) for dev in ('cpu', 'cuda'))
        print('GPU', n, 'CPU {:.2f}, cuBLAS {:.2f} GFLOP/s, {:.3f}x'.format(cpu, cuda, cuda/cpu))


def application(root):
    for name, count in (('panels', 45), ('depth', 100), ('dat', 48), ('nbc', 558)):
        rows = list(read(root, name + '-trials'))
        require(len(rows) == count, (name, len(rows)))
        for row in rows:
            if name == 'nbc':
                require(0 < float(row['pure_us']) < math.inf, row)
            else:
                residual = float(row.get('scaled_residual', row.get('residual')))
                require(0 <= residual < 16 and 0 < float(row['gflops']) < math.inf, row)
        print('Validated', len(rows), name, 'observations')


def main(root):
    artifacts(root)
    validation(root)
    gpu(root)
    application(root)
    for study in ('kernels', 'hpl', 'mpi'):
        subprocess.run([sys.executable, '-B', str(HERE / ('summarize_' + study + '.py')),
                        str(root)], check=True)


if __name__ == '__main__':
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'results')
