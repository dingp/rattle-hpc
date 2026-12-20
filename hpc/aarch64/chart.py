# SPDX-License-Identifier: Apache-2.0
"""Plot all the paired device-residency measurements on the second node pair."""
import csv
from pathlib import Path
from statistics import median
import sys


def draw(root):
    with (root / 'blocks.csv').open() as stream:
        records = list(csv.DictReader(stream))
    pieces = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 930 407" role="img">',
              '<title>Throughput gain from GPU residency by HPL block size</title>',
              '<desc>Four paired trials for each of two matrix sizes and three block sizes. '
              'Horizontal bars show the median gain in throughput.</desc>',
              '<rect width="930" height="407" rx="12" fill="#f8fafc"/>',
              '<g font-family="system-ui, sans-serif" fill="#132f41">']
    put = pieces.append

    def text(x, y, label, size=16, weight=400, align='start'):
        put(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" text-anchor="{align}">{label}</text>')

    def scale(value):
        return 222 + 7.35 * value

    text(26, 37, 'HPL speedup from retaining the trailing matrix on the GPUs', 23, 650)
    text(26, 65, 'Each dot compares two solves in the same trial. The labels show the median gain.', 16)
    for tick in range(0, 81, 20):
        x = scale(tick)
        put(f'<path d="M{x} 96V345" stroke="#a1b4c0" stroke-width="1"/>')
        text(x, 370, f'{tick}%', 15, align='middle')
    text(30, 100, 'N', 15, 600)
    text(133, 100, 'NB', 15, 600)
    text(903, 100, 'Median', 15, 600, 'end')
    for group, (n, color) in enumerate([('8192', '#126789'), ('16384', '#b84120')]):
        y0 = 125 + group * 128
        text(30, y0 + 45, f'{int(n):,}', 18, 650)
        for offset, block in enumerate(('64', '128', '256')):
            y = y0 + offset * 40
            text(165, y + 6, block, 16, 500, 'end')
            by_trial = {(r['trial'], r['device']): float(r['gflops']) for r in records
                        if r['n'] == n and r['nb'] == block}
            points = [100 * (by_trial[t, 'resident'] / by_trial[t, 'cuda'] - 1) for t in '1234']
            center = median(points)
            put(f'<path d="M{scale(0)} {y}H{scale(center):.2f}" stroke="{color}" stroke-opacity=".22" stroke-width="11"/>')
            for x, dy in zip(points, (-9, -3, 3, 9)):
                put(f'<circle cx="{scale(x):.2f}" cy="{y+dy}" r="4.5" fill="{color}" stroke="white"/>')
            text(903, y + 6, f'{center:+.1f}%', 17, 650, 'end')
    text(222, 394, 'Change in GFLOP/s relative to staging the full update', 15)
    put('</g></svg>')
    (root / 'residency.svg').write_text('\n'.join(pieces) + '\n')


if __name__ == '__main__':
    draw(Path(sys.argv[1]) if len(sys.argv) == 2 else Path(__file__).resolve().parent / 'results')
