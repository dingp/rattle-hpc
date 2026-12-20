# SPDX-License-Identifier: Apache-2.0
"""Rebuild the A64 selector through the native Rattle dialect driver.

From the staged directory run python3 -B hpc/native/bootstrap.py DRIVER OUT.
The driver parses and lowers the selector plus its Mid reader, and invokes
rustc for type checking and machine code. Only the six audited Mid inputs
are supported. This does not rebuild the upstream Rattle compiler.
"""
import argparse
import csv
import gzip
from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
AARCH64 = HERE.parent / 'aarch64'
PROGRAMS = ('smoke', 'probe', 'panel', 'hpl', 'osu', 'extra')
VARIANTS = ('stack', 'pinned', 'local')


def rebuild(driver, work):
    stage = work / 'stage'
    subprocess.run([sys.executable, '-B', str(HERE / 'selector.py'), str(stage),
                    '--stage-only'], check=True)
    # Parse the generated definitions too, avoiding include! expansion by rustc.
    source = '#![dialect(Rust)]\n' + (stage / 'selector.rs').read_text()
    for name in ('schemas.rs', 'manifest.rs'):
        marker = f'include!("{name}");'
        if source.count(marker) != 1:
            raise ValueError('unexpected reader layout for ' + name)
        source = source.replace(marker, (stage / name).read_text())
    (work / 'root.rt').write_text(source)
    # Resolve the original .rt modules independently of the staged Rust copies.
    (work / 'a64').mkdir()
    shutil.copyfile(AARCH64 / 'a64.rt', work / 'a64.rt')
    for name in ('branch.rt', 'select.rt'):
        shutil.copyfile(AARCH64 / name, work / 'a64' / name)
    shutil.copyfile(stage / 'a64/abi.rs', work / 'a64/abi.rt')
    subprocess.run([str(driver), 'exe', 'root.rt', 'rattle-mid'], cwd=work, check=True)


def verify(work):
    with (work / 'bootstrap.csv').open('w', newline='') as stream:
        rows = csv.writer(stream, lineterminator='\n')
        rows.writerow(['variant', 'program', 'bytes', 'assembly_sha256', 'match'])
        for name in PROGRAMS:
            for variant in VARIANTS:
                actual = subprocess.check_output([str(work / 'rattle-mid'), name,
                                                  f'mid/{name}.mid', variant])
                archive = AARCH64 / 'assembly' / variant / (name + '.s.gz')
                if not actual or actual != gzip.decompress(archive.read_bytes()):
                    raise ValueError(f'assembly mismatch for {variant}/{name}')
                rows.writerow([variant, name, len(actual), sha256(actual).hexdigest(), 'PASS'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('driver', type=Path)
    parser.add_argument('out', type=Path)
    args = parser.parse_args()
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        rebuild(args.driver.resolve(), work)
        verify(work)
        for name in ('rattle-mid', 'bootstrap.csv'):
            (work / name).replace(out / name)
    print('SELECTOR BOOTSTRAP PASS', len(PROGRAMS) * len(VARIANTS), 'assembly files')


if __name__ == '__main__':
    main()
