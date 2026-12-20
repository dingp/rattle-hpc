# SPDX-License-Identifier: Apache-2.0
"""Recreate one modified HPL from its archived compiler export."""
from hashlib import sha256
import gzip
from pathlib import Path
import shutil
import subprocess
import sys

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / 'arm'))
import emit


def main(variant, dest):
    if variant not in ('gpu', 'panel'):
        raise ValueError(variant)
    dest.mkdir(parents=True)
    src = dest / 'src'
    shutil.copytree('suite/src', src)
    with (here / (variant + '.patch')).open() as file:
        subprocess.run(['patch', '-p1'], cwd=src, stdin=file, check=True)
    graph = dest / 'hpl.mid'
    graph.write_bytes(gzip.decompress((here / 'graphs' / (variant + '.mid.gz')).read_bytes()))
    output = dest / 'hpl.c'
    output.write_text('\n'.join(emit.translate(graph, src)) + '\n')
    for path in (src / 'panel.rt', graph, output):
        print(sha256(path.read_bytes()).hexdigest(), path.name)


if __name__ == '__main__':
    main(sys.argv[1], Path(sys.argv[2]))
