# SPDX-License-Identifier: Apache-2.0
"""Run the paired HPL and OSU studies on two Grace nodes without SMT."""
from pathlib import Path
import os
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hpl
import mpi

PAIRS = ('O0', 'O1', 'O2', 'O3', 'lto')
VARIANTS = ('reference', 'generic', 'grace')


def launch(folder, ranks, program, args, expected=0):
    """Keep each MPI rank on one physical core, evenly split across nodes."""
    cmd = ['srun', '-N2', '-n', str(ranks), '--ntasks-per-node=' + str(ranks // 2),
           '-c1', '--cpu-bind=cores', '--distribution=block:block']
    if not expected:
        cmd.append('--kill-on-bad-exit=1')
    cmd += [program, *map(str, args)]
    print('+', *cmd, flush=True)
    result = subprocess.run(cmd, cwd=str(folder), stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, universal_newlines=True)
    print(result.stdout, flush=True)
    if (result.returncode == 0) != (expected == 0):
        raise RuntimeError((program, args, result.returncode))
    return result.stdout


def payload(ranks, cmd, code=0):
    program, *args = cmd
    lines = launch(program.parent, ranks, './' + program.name, args, code).splitlines()
    checks = [line for line in lines if line.startswith('EXTRA_CHECK ')]
    if checks != [f'EXTRA_CHECK ranks={ranks} code={code}']:
        raise ValueError((args, checks))
    return lines


def main(args):
    if args in (['convert'], ['mpi-convert']):
        output = Path(os.environ['DATA'])
        files = ['convert.csv'] if args == ['convert'] else ['mpi-convert.csv', 'payload-convert.csv']
        for name in files:
            if (output / name).exists():
                raise FileExistsError(output / name)
        work = output / 'native'
        work.mkdir(exist_ok=True)
        variants = ('reference', 'grace', 'convert')
        if args == ['convert']:
            hpl.data = work
            hpl.main('study', variants=variants, pairs=PAIRS, release='O3', threads_per_core=1)
            (work / 'study.csv').rename(output / 'convert.csv')
        else:
            os.environ['DATA'] = str(work)
            mpi.main(variants=variants, pair='O3', launch=launch, payload_launch=payload)
            for name in ('mpi', 'payload'):
                (work / (name + '.csv')).rename(output / (name + '-convert.csv'))
    elif len(args) == 1 and args[0] in ('levels', 'study', 'replicate'):
        hpl.main(args[0], variants=VARIANTS, pairs=PAIRS, release='O3', threads_per_core=1)
    elif args == ['mpi']:
        mpi.main(variants=VARIANTS, pair='O3', launch=launch, payload_launch=payload)
    elif len(args) == 2 and args[0] == 'mpi-levels' and args[1] in PAIRS:
        print('MPI LEVEL', args[1], flush=True)
        mpi.main(variants=VARIANTS, pair=args[1], level_sweep=True, launch=launch)
    else:
        raise SystemExit('Expected levels, study, replicate, mpi, convert, mpi-convert or mpi-levels LEVEL')


if __name__ == '__main__':
    main(sys.argv[1:])
