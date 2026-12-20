# SPDX-License-Identifier: Apache-2.0
"""Stage the existing Rattle selector as Rust and build a native Mid reader.

From the fork root, set BENCHMARK_ROOT to the pinned suite checkout or
stage the suite in ./suite. Run python3 -B hpc/native/selector.py BUILD,
then BUILD/rattle-mid hpl mid/hpl.mid local > hpl.s. Set RUSTC to select a
compiler. With --stage-only, transfer BUILD to the Arm host and run
rustc --edition=2021 -O BUILD/selector.rs -o BUILD/rattle-mid there.

Only code selection runs natively. The input must be one of the six Mid
graphs captured by the x86-64 Rattle frontend. No assembly is read here.
"""
import argparse
import contextlib
import gzip
from hashlib import sha256
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
AARCH64 = HERE.parent / 'aarch64'
ARM = HERE.parent / 'arm'
sys.path.insert(0, str(AARCH64))
import abi


def schemas():
    """Use upstream graph declarations directly, omitting contracts and large workspaces."""
    backend = ROOT / 'rattle/compiler/backend'

    def section(crate, first, end=None):
        text = (backend / crate / 'src/lib.rt').read_text()
        start = text.rindex('#[derive(', 0, text.index(first))
        stop = text.index(end, start) if end else len(text)
        return text[start:stop]

    ir = 'codegen/optimizing/ir/'
    yield '// Copyright 2026 Anthropic PBC\n// SPDX-License-Identifier: Apache-2.0\n'
    yield section('x86/machine', 'pub enum Width')
    yield section(ir + 'ids', 'pub struct FnId', '/// Where the words of a call')
    yield section(ir + 'ids', 'pub struct Case')
    yield section(ir + 'mid', 'pub struct Reg', 'pub const INSTS:')
    # Vec drops automatically in Rust.
    graph = section('codegen/common/graph', 'pub enum Target', 'impl Graph')
    yield graph.replace('#[derive(Drop)]', '')


def manifest():
    """Bind graph digests and reachable entry IDs to the build, with no inputs embedded."""
    hashes = dict(line.split()[::-1] for line in (ARM / 'inputs.sha256').read_text().splitlines()
                  if '  mid/' in line)
    yield "fn input(name: &str) -> Option<(&'static str, &'static [u64])> { match name {"
    with tempfile.TemporaryDirectory() as tmp:
        for name in abi.emit.ROOTS:
            path = Path(tmp) / (name + '.mid')
            data = gzip.decompress((ARM / 'graphs' / (path.name + '.gz')).read_bytes())
            digest = hashes['mid/' + path.name]
            if sha256(data).hexdigest() != digest:
                raise ValueError('unreviewed Mid for ' + name)
            path.write_bytes(data)
            _, _, reachable, _ = abi.describe(name, path)
            ids = ', '.join(fid[1:] for fid in sorted(reachable))
            yield f'    "{name}" => Some(("{digest}", &[{ids}])),'
    yield '    _ => None,\n} }\n'


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('build', type=Path)
    args.add_argument('--stage-only', action='store_true')
    options = args.parse_args()
    directory = options.build.resolve()
    os.environ.setdefault('BENCHMARK_ROOT', str(ROOT / 'suite'))
    (directory / 'a64').mkdir(parents=True, exist_ok=True)
    shutil.copyfile(HERE / 'selector.rs', directory / 'selector.rs')
    for name in ('a64', 'select', 'branch'):
        dest = directory if name == 'a64' else directory / 'a64'
        shutil.copyfile(AARCH64 / (name + '.rt'), dest / (name + '.rs'))
    (directory / 'schemas.rs').write_text('\n'.join(schemas()))
    (directory / 'manifest.rs').write_text('\n'.join(manifest()))
    with (directory / 'a64/abi.rs').open('w') as stream, contextlib.redirect_stdout(stream):
        abi.bindings()
    if not options.stage_only:
        subprocess.run([os.environ.get('RUSTC', 'rustc'), '--edition=2021', '-O',
                        'selector.rs', '-o', 'rattle-mid'], cwd=directory, check=True)


if __name__ == '__main__':
    main()
