# SPDX-License-Identifier: Apache-2.0
"""Reuse the pinned O3 Netlib and OMB launchers with direct AArch64 objects."""
import csv
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'arm'))
import runner

root = Path(os.environ['HPC_RUN'])
data = Path(os.environ['DATA'])


def hpl():
    work = root / ('solve-' + os.environ['SLURM_JOB_ID'])
    work.mkdir()
    variants = ['reference', 'stack', 'grace', 'pinned', 'local']
    with (data / 'hpl.csv').open('x') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow('n nb p q solve depth trial position variant seconds gflops residual swaps'.split())
        for case, solver, depth in [((4096, 64, 2, 4), 'scalar', 0),
                                    ((4096, 64, 2, 4), 'blas', 1),
                                    ((8192, 128, 4, 2), 'blas', 1)]:
            check = None
            for i in range(len(variants)):
                order = variants[i:] + variants[:i]
                for pos, variant in enumerate(order, 1):
                    fields = [*case, solver, depth, i + 1, pos, variant]
                    print('BEGIN', *fields, flush=True)
                    row = runner.hpl.run(work, 'O3', case, variant, 'blocked', solver, depth,
                                         False, threads_per_core=1)
                    if variant != 'reference':
                        if check is None:
                            check = row[2:]
                        if check != row[2:]:
                            raise ValueError((fields, check, row))
                    writer.writerow(fields + list(row))
                    out.flush()
    print('HPL PASS')


def profile():
    # No overlap. Interpret each phase as work plus waiting by the MPI ranks.
    work = root / ('diagnostic-' + os.environ['SLURM_JOB_ID'])
    work.mkdir()
    variants = ('grace', 'stack', 'pinned', 'local')
    case = (4096, 64, 2, 4)
    with (data / 'phases.csv').open('x') as out:
        writer = csv.writer(out, lineterminator='\n')
        writer.writerow('n nb p q solve depth trial position variant phase mean_s max_s'.split())
        for i in range(4):
            for pos, delta in enumerate((0, 1, 3, 2), 1):
                variant = variants[(i + delta) % 4]
                times = runner.hpl.run(work, 'O3', case, variant, 'blocked', 'scalar', 0,
                                       True, threads_per_core=1)
                for phase in runner.hpl.phases:
                    writer.writerow([*case, 'scalar', 0, i + 1, pos, variant, phase, *times[phase]])
                out.flush()
    print('PHASE PASS')


def mpi(early):
    # Each job rotates its three implementations over the same 255 cases.
    if early:
        os.environ['DATA'] = str(data / 'first')
        variants = ('reference', 'stack', 'pinned')
    else:
        variants = ('reference', 'grace', 'local')
    runner.mpi.main(variants=variants, pair='O3', launch=runner.launch, payload_launch=runner.payload)


if __name__ == '__main__':
    if sys.argv[1:] == ['hpl']:
        hpl()
    elif sys.argv[1:] == ['profile']:
        profile()
    elif sys.argv[1:] in (['mpi'], ['mpi-first']):
        mpi(sys.argv[1] == 'mpi-first')
    else:
        raise SystemExit('Expected hpl, profile, mpi or mpi-first')
