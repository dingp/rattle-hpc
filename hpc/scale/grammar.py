# SPDX-License-Identifier: Apache-2.0
"""Parse the original, unmodified compiler sources as individual files."""
from collections import Counter, defaultdict
import csv
from pathlib import Path
import re
import subprocess
import sys


def scan(dest):
    files = sorted(str(p) for p in Path('rattle/compiler').rglob('*.rt')
                   if not p.is_symlink() and p.is_file() and 'src' in p.parts
                   and 'tests' not in p.parts)
    if len(files) != 3361:
        raise ValueError(('unexpected regular file count', len(files)))
    stats = defaultdict(Counter)
    for start in range(0, len(files), 100):
        batch = files[start:start + 100]
        result = subprocess.run(['rattle-parse', *batch], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, universal_newlines=True)
        seen = set()
        for line in result.stdout.splitlines():
            match = re.fullmatch(r'PARSE (.+) items=(\d+) bodies=(\d+) nodes=(\d+) bytes=(\d+)', line)
            if not match:
                raise ValueError(line)
            path = match[1]
            items, bodies, nodes, size = map(int, match.groups()[1:])
            if size != Path(path).stat().st_size or path in seen:
                raise ValueError(line)
            stats[path.split('/')[2]].update(accepted=1, items=items, bodies=bodies, nodes=nodes, bytes=size)
            seen.add(path)
        for line in result.stderr.splitlines():
            match = re.fullmatch(r'(.+): byte \d+: .+', line)
            if not match or match[1] in seen:
                raise ValueError(line)
            path = match[1]
            print(line, file=sys.stderr)
            stats[path.split('/')[2]].update(rejected=1, bytes=Path(path).stat().st_size)
            seen.add(path)
        if seen != set(batch) or result.returncode != int(bool(result.stderr)):
            raise RuntimeError(('unfinished parse', result.returncode, set(batch) - seen))
    fields = ('accepted', 'rejected', 'bytes', 'items', 'bodies', 'nodes')
    with dest.open('x', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['component', *fields])
        for name, group in sorted(stats.items()):
            writer.writerow([name, *(group[k] for k in fields)])
    print('Compiler grammar coverage', sum(stats.values(), Counter()))


if __name__ == '__main__':
    scan(Path(sys.argv[1]))
