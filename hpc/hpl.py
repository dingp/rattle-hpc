# SPDX-License-Identifier: Apache-2.0
"""Rotate the paired compilers and Netlib. Phase diagnostics run separately."""
import csv
import itertools
import math
import os
from pathlib import Path
import subprocess
import sys

suite = Path(os.environ['BENCHMARK_ROOT'])
data = Path(os.environ['DATA'])
apps = Path(os.environ['HPC_RUN']) / 'apps'
sys.path.insert(0, str(suite / 'tests'))
import levels
import methods
import panels

VARIANTS = ('reference', 'upstream', 'zen3')
phases = ('select', 'swap', 'pivot_bcast', 'eliminate', 'pack', 'pivots',
          'lower_bcast', 'trsm', 'upper_bcast', 'gemm', 'solve')


def run(work, pair, case, variant, panel, solve, depth, profiling, threads_per_core=2):
    n, nb, p, q = case
    cpus = threads_per_core * (2 if depth else 1)
    command = ['srun', '-N2', '-n', str(p*q), '--ntasks-per-node=' + str(p*q//2),
               '-c' + str(cpus), '--cpu-bind=cores', '--distribution=block:block',
               '--kill-on-bad-exit=1']
    env = os.environ.copy()
    if variant == 'reference':
        if profiling:
            raise ValueError('Netlib does not write phase diagnostics')
        ref = suite / 'build/levels' / ('ref-' + pair.split('-')[0])
        lines = (ref / 'HPL.dat').read_text().splitlines()
        lines[5], lines[7], lines[10], lines[11] = map(str, case)
        lines[24] = str(depth)
        (work / 'HPL.dat').write_text('\n'.join(lines) + '\n')
        command.append(str(ref / 'xhpl'))
        panel = 'netlib'
    else:
        env.update(RH_PANEL=panel, RH_SOLVE=solve, RH_LOOKAHEAD=str(depth))
        if profiling:
            env['RH_PROFILE'] = '1'
        command += [str(apps / pair / variant / 'hpl'), *map(str, case)]
    result = subprocess.run(command, cwd=str(work), env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, universal_newlines=True)
    print(result.stdout, flush=True)
    result.check_returncode()
    lines = result.stdout.splitlines()
    if variant != 'reference' and 'solve={} lookahead={}'.format(solve, depth) not in result.stdout:
        raise ValueError('unexpected solver')
    if not profiling:
        return panels.parse(result.stdout, case, panel, depth=depth)
    # Validate the normal result too. Never mix its elapsed time into the timing data.
    panels.parse('\n'.join(l for l in lines if not l.startswith('PROFILE ')), case, panel, depth=depth)
    totals = {}
    for line in lines:
        if line.startswith('PROFILE phase='):
            d = dict(x.split('=') for x in line.split()[1:])
            mean, peak = float(d['mean_s']), float(d['max_s'])
            if d['phase'] in totals or not 0 <= mean <= peak < math.inf:
                raise ValueError(line)
            totals[d['phase']] = (mean, peak)
    if set(totals) != set(phases) or totals['eliminate'][0] <= 0:
        raise ValueError(totals)
    return totals


def cases(study, pairs=levels.PAIRS, release='O3-o3'):
    if study == 'levels':
        for pair in pairs:
            yield pair, (4096, 64, 2, 4), 'blocked', 'scalar', 0, False, 3
    else:
        for case in methods.CASES:
            yield release, case, 'blocked', 'blas', 1, False, 6
        for panel in ('blocked', 'classic'):
            for profile in (False, True):
                yield release, (4096, 64, 2, 4), panel, 'scalar', 0, profile, 6


def orders(three, trials, variants=VARIANTS):
    if not three:
        return [variants[1:], variants[:0:-1]] * (trials // 2)
    if trials == 3:
        return [variants[i:] + variants[:i] for i in range(3)]
    return list(itertools.permutations(variants))


def main(study, *, variants=VARIANTS, pairs=levels.PAIRS, release='O3-o3', threads_per_core=2):
    if study not in ('levels', 'study', 'replicate') or os.environ.get('SLURM_JOB_NUM_NODES') != '2':
        raise ValueError('expected a two-node study or levels allocation')
    work = apps.parent / ('runs-' + os.environ['SLURM_JOB_ID'])
    work.mkdir()
    output = data / (study + '.csv')
    with output.open('x') as f:
        writer = csv.writer(f, lineterminator='\n')
        writer.writerow('pair n nb p q panel solve depth trial position variant seconds gflops residual swaps phase mean_s max_s'.split())
        for pair, case, panel, solver, depth, profile, trials in cases(study, pairs, release):
            # Netlib shares the same baseline for both depth-zero runs.
            three = not profile and panel != 'classic'
            sequence = orders(three, trials, variants)
            if study == 'replicate':
                sequence.reverse()
            for trial, order in enumerate(sequence, 1):
                match = []
                for position, variant in enumerate(order, 1):
                    args = [pair, *case, panel, solver, depth, trial, position, variant]
                    print('BEGIN', *args, profile)
                    values = run(work, pair, case, variant, panel, solver, depth, profile,
                                 threads_per_core)
                    if profile:
                        for phase in phases:
                            writer.writerow(args + ['', '', '', '', phase, *values[phase]])
                    else:
                        writer.writerow(args + [*values, '', '', ''])
                        if variant != 'reference':
                            match.append(values[2:])
                    f.flush()
                if not profile and (len(match) != 2 or match[0] != match[1]):
                    raise ValueError(('different residual or pivot count', args, match))
    print('HPL PASS', study)


if __name__ == '__main__':
    main(sys.argv[1])
