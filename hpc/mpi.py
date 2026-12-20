# SPDX-License-Identifier: Apache-2.0
"""Run three paired O3 trials of the 16 MPI modes on two Slurm nodes."""
import csv
import os
from pathlib import Path
import sys


VARIANTS = ('reference', 'upstream', 'zen3')
LIMIT = 65536


def directory(name):
    path = Path(os.environ.get(name, ''))
    if not path.is_absolute():
        raise ValueError(f'{name} must be an absolute directory')
    return path


def extra_args(mode, reference, extra):
    # Match tests/extra.py, including its default per-size NBC buffers.
    count, warmups = ('1000', '100') if mode == 'multi_lat' else ('100', '10')
    if not reference:
        return ['extra', mode, str(LIMIT), count, warmups]
    first = 8 if mode == 'iallreduce' else 1
    args = ['osu_' + mode, '-m', f'{first}:{LIMIT}', '-i', count, '-x', warmups]
    if mode == 'iallreduce':
        args += ['-T', 'MPI_DOUBLE']
    if mode in extra.rma:
        args += ['-w', 'create', '-s', 'flush']
    return args


def measure(mode, variant, folder, levels, extra, launch=None):
    reference = variant == 'reference'
    # The suite calls official OMB "upstream". Here "upstream" is stock Rattle.
    role = 'upstream' if reference else 'rattle'
    if mode in levels.MODES:
        ranks = 2
        args = levels.omb_args(mode, role)
    else:
        ranks = 2 if mode in extra.rma else 4
        args = extra_args(mode, reference, extra)
    text = (launch or levels.launch)(folder, ranks, './' + args[0], args[1:])
    lines = text.splitlines()
    if mode in levels.MODES:
        if not reference:
            window = args[5] if len(args) == 6 else '16'
            header = (f'# {mode} max_bytes={args[2]} iterations={args[3]} '
                      f'warmups={args[4]} window={window}')
            if lines.count(header) != 1:
                raise ValueError(f'{mode} disagrees with requested arguments')
        rows = levels.parse_osu(text, mode, role)
        return [(ranks, size, unit, value) for _, size, _, _, _, unit, value, _, _ in rows]
    if not reference:
        checks = [line for line in lines if line.startswith('EXTRA_CHECK ')]
        if checks != [f'EXTRA_CHECK ranks={ranks} code=0']:
            raise ValueError((mode, checks))
    readings = extra.read(mode, lines, reference, LIMIT)
    # Both NBC formats are normalized to [pure, overall, compute, overlap].
    return [(ranks, size, 'us', readings[size][0]) for size in sorted(readings)]


def main(*, variants=VARIANTS, pair=None, level_sweep=False, launch=None, payload_launch=None):
    if not os.environ.get('SLURM_JOB_ID') or os.environ.get('SLURM_JOB_NUM_NODES') != '2':
        raise SystemExit('Run inside a two-node Slurm allocation')
    suite = directory('BENCHMARK_ROOT')
    apps = directory('HPC_RUN') / 'apps'
    data = directory('DATA')
    if pair is not None:
        apps = apps / pair
    refs = suite / 'build' / 'levels' / ('ref-' + (pair or 'O3'))
    extras = refs if level_sweep else suite / 'build' / 'extra-reference'
    # tests/extra.py reads its build directories at import time.
    os.environ.update(BUILD_DIR=str(apps / variants[1]), EXTRA_REF=str(extras),
                      OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', DARSHAN_DISABLE='1')
    sys.path.insert(0, str(suite / 'tests'))
    import levels
    import extra

    modes = levels.MODES + extra.nbc + ('multi_lat',) + extra.rma
    n_modes, n_cases = 16, 255
    if len(modes) != n_modes or len(set(modes)) != n_modes:
        raise ValueError(modes)
    programs = [((refs if m in levels.MODES else extras) / ('osu_' + m)) for m in modes]
    names = ('osu', 'extra')
    programs += [apps / v / name for v in variants[1:] for name in names]
    for program in programs:
        if not program.is_file() or not os.access(str(program), os.X_OK):
            raise ValueError(f'Missing executable {program.parent.name}/{program.name}')

    data.mkdir(parents=True, exist_ok=True)
    filename = f'mpi-levels-{pair}.csv' if level_sweep else 'mpi.csv'
    with (data / filename).open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow('trial position variant mode ranks size unit value'.split())
        for offset in range(3):
            order = variants[offset:] + variants[:offset]
            counts = dict.fromkeys(variants, 0)
            for mode in modes:
                ref = refs if mode in levels.MODES else extras
                for position, variant in enumerate(order, 1):
                    print('MPI', offset + 1, position, variant, mode, flush=True)
                    folder = ref if variant == 'reference' else apps / variant
                    rows = measure(mode, variant, folder, levels, extra, launch)
                    for row in rows:
                        writer.writerow([offset + 1, position, variant, mode, *row])
                    counts[variant] += len(rows)
                stream.flush()
            if set(counts.values()) != {n_cases}:
                raise ValueError(counts)
    print(f'MPI PASS 3 trials, 3 variants, {n_cases} mode-size cases each')
    if level_sweep:
        return

    # Run adversarial payload checks only after all timed measurements.
    with (data / 'payload.csv').open('x') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['variant', 'mode', 'ranks', 'irregular_limit', 'corruption'])
        check = payload_launch or extra.launch
        for variant in variants[1:]:
            extra.folder = apps / variant
            for mode in modes[len(levels.MODES):]:
                ranks = 2 if mode in extra.rma else 4
                cmd = [extra.folder / 'extra', mode]
                extra.read(mode, check(ranks, cmd + [129, 5, 0]), False, 129)
                first = 8 if mode == 'iallreduce' else 1
                check(ranks, cmd + [first, 5, 2, '--corrupt'], 1)
                writer.writerow([variant, mode, ranks, 'PASS', 'REJECTED'])
    print('PAYLOAD PASS')


if __name__ == '__main__':
    if len(sys.argv) != 1:
        raise SystemExit('Usage: python3 -B -u hpc/mpi.py')
    main()
