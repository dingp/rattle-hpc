# SPDX-License-Identifier: Apache-2.0
"""Separate Rattle-generated assembly streams. Only accept audited graphs."""
import gzip
from hashlib import sha256
from pathlib import Path
import re
import sys

import abi

here = Path(__file__).resolve().parent
VARIANTS = ('stack', 'pinned', 'local')
MARKER = re.compile(r'^asm (stack|pinned|local) (\d+)\n(.*?)^endasm\n', re.S | re.M)


def package(folder):
    for variant in VARIANTS:
        (folder / variant).mkdir(exist_ok=True)
    for crate in abi.emit.ROOTS:
        raw = (folder / (crate + '.mid')).read_text()
        streams = {v: {} for v in VARIANTS}

        def extract(m):
            kind, number, text = m.groups()
            fid = 'f' + number
            if fid in streams[kind] or '.error' in text:
                raise ValueError((crate, kind, fid, [s for s in text.splitlines() if '.error' in s]))
            streams[kind][fid] = text
            return ''

        original = MARKER.sub(extract, raw).encode()
        reference = gzip.decompress((here.parent / 'arm/graphs' / (crate + '.mid.gz')).read_bytes())
        if original != reference:
            raise ValueError('Mid differs from the reviewed graph for ' + crate)
        path = folder / (crate + '.input')
        path.write_bytes(original)
        _, _, used, _ = abi.describe(crate, path)
        for kind, functions in streams.items():
            if functions.keys() != used:
                raise ValueError((crate, kind, used ^ functions.keys()))
            source = '.text\n' + ''.join(functions.values()) + '.section .note.GNU-stack,"",@progbits\n'
            path = folder / kind / (crate + '.s')
            path.write_text(source)
            print(crate, kind, len(used), 'functions', source.count('.inst '), 'words', sha256(source.encode()).hexdigest())


if __name__ == '__main__':
    package(Path(sys.argv[1]))
