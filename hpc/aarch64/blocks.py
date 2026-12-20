# SPDX-License-Identifier: Apache-2.0
"""Measure how transfer savings change with problem size and panel width."""
import csv
import os
from pathlib import Path
import sys
import time

import gpu


def main():
    if os.environ.get('SLURM_JOB_NUM_NODES') != '2':
        raise ValueError('Expected a two-node run')
    root = Path(os.environ['W'])
    sys.path.insert(0, str(root / 'suite/tests'))
    import panels
    binary = root / 'next/gpu/hpl'
    output = Path(os.environ['DATA']) / 'blocks.csv'
    deadline = time.monotonic() + 23 * 60 + 30
    with output.open('x') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow('n nb p q trial position device seconds gflops residual swaps calls bytes'.split())
        for n in (8192, 16384):
            checks = {}
            for trial, blocks in enumerate(((64, 128, 256), (128, 256, 64),
                                            (256, 64, 128), (256, 128, 64)), 1):
                for nb in blocks:
                    case = (n, nb, 2, 1)
                    modes = ('cuda', 'resident')
                    if trial % 2 == 0:
                        modes = modes[::-1]
                    for position, mode in enumerate(modes, 1):
                        row = gpu.run(binary, case, mode, deadline, panels)
                        if checks.setdefault(nb, row[2:5]) != row[2:5]:
                            raise ValueError(('residual, swaps or call count changed', case, row))
                        writer.writerow([*case, trial, position, mode, *row])
                        stream.flush()
    print('GPU BLOCKS PASS')


if __name__ == '__main__':
    main()
