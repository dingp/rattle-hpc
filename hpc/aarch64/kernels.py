# SPDX-License-Identifier: Apache-2.0
"""Pin the same validation and timing drivers to a single Grace core."""
import csv
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'arm'))
import probe

variants = ('grace', 'stack', 'pinned', 'local')
cpu = min(os.sched_getaffinity(0))
os.sched_setaffinity(0, {cpu})
if os.sched_getaffinity(0) != {cpu}:
    raise RuntimeError('affinity mismatch')
apps = Path(os.environ['HPC_RUN']) / 'apps/O3'
data = Path(os.environ['DATA'])
deadline = time.monotonic() + 24 * 60
for name in ('probe', 'panel'):
    for variant in variants:
        probe.measure(apps / variant, name, deadline)
    with (data / ('kernel-' + name + '.csv')).open('x') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(('trial', 'position', 'variant') + probe.FIELDS[name])
        for i in range(8):
            for position, delta in enumerate((0, 1, 3, 2), 1):
                variant = variants[(i + delta) % 4]
                print(name, i + 1, position, variant, flush=True)
                for row in probe.measure(apps / variant, name, deadline):
                    writer.writerow([i + 1, position, variant] + row)
                stream.flush()
print('KERNEL PASS')
