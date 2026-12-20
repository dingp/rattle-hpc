# SPDX-License-Identifier: Apache-2.0
"""Draw the HPL medians and all barrier measurements from the raw trial data."""
import csv
from math import log10
from pathlib import Path
from statistics import median
import sys

HERE = Path(__file__).resolve().parent
NAMES = [('reference', 'Official baseline'), ('dialect', 'Arm source + LLVM'),
         ('grace', 'Mid + GCC'), ('local', 'Direct assembly')]


def read(folder, name, metric):
    with (folder / name).open() as source:
        rows = list(csv.DictReader(source))
    values = {v: [float(r[metric]) for r in rows
                  if r['variant'] == v and r.get('mode', 'barrier') == 'barrier']
              for v, _ in NAMES}
    if any(len(group) != 4 for group in values.values()):
        raise ValueError('expected four trials')
    return values, int(rows[0]['ranks'])


def draw(folder):
    hpl, ranks = read(folder, 'hpl-primary.csv', 'gflops')
    short, a = read(folder, 'mpi-basic-64.csv', 'value')
    long, b = read(folder, 'mpi-stability-64.csv', 'value')
    if ranks != a or ranks != b:
        raise ValueError('rank counts differ')
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 940 604" role="img">',
           '<title>Grace HPL throughput and MPI barrier variability</title>',
           '<desc>Bars show median HPL throughput. Each dot in the lower chart shows '
           'a separate barrier trial on a logarithmic latency axis.</desc>',
           '<rect width="940" height="604" fill="#f7f9fb" rx="12"/>',
           '<g font-family="DejaVu Sans, sans-serif" fill="#163449">']
    add = svg.append

    def text(x, y, value, size=16, bold=400, align='start', color='#163449'):
        add(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{bold}" '
            f'text-anchor="{align}" fill="{color}">{value}</text>')

    def line(x, y, end, bottom, color='#d7e1e8', width=1):
        add(f'<line x1="{x}" x2="{end}" y1="{y}" y2="{bottom}" stroke="{color}" '
            f'stroke-width="{width}"/>')

    ink, teal, coral = '#204c68', '#006f69', '#bf521d'
    text(30, 39, 'HPL throughput', 24, 700)
    text(910, 38, f'{ranks:,} MPI ranks on Grace', 17, 400, 'end')
    text(30, 66, 'TFLOP/s at N = 65,536    ·    Median of four trials    ·    Higher is faster', 15)
    rates = {v: median(x) / 1000 for v, x in hpl.items()}
    for i, (v, label) in enumerate(NAMES):
        y = 100 + 45 * i
        text(30, y + 6, label)
        w = 585 * rates[v] / max(rates.values())
        color = teal if v == 'dialect' else (ink if v == 'reference' else '#53768a')
        add(f'<rect x="235" y="{y - 12}" width="{w:.2f}" height="24" rx="3" fill="{color}"/>')
        text(247 + round(w), y + 6, f'{rates[v]:.2f}', 17, 700)
    line(30, 274, 910, 274)
    text(30, 312, 'MPI barrier latency', 24, 700)
    text(30, 340, 'Microseconds per call    ·    Four separate trials per setting    ·    Lower is faster', 15)
    for x, color, label in [(576, coral, '20 calls'), (725, teal, '2,000 calls')]:
        add(f'<circle cx="{x}" cy="306" r="6" fill="{color}"/>')
        text(x + 14, 312, label, 16, 700)
    points = [x for sample in (short, long) for group in sample.values() for x in group]
    marks = [base * 10 ** power for power in range(-2, 7) for base in (1, 2, 5)]
    lo = max(x for x in marks if x < min(points))
    hi = min(x for x in marks if x > max(points))

    def axis(value):
        return round(235 + 646 * log10(value / lo) / log10(hi / lo), 2)

    for tick in marks:
        if lo <= tick <= hi:
            x = axis(tick)
            line(x, 364, x, 557)
            text(x, 583, f'{tick:,g}', 14, 400, 'middle')
    for i, (v, label) in enumerate(NAMES):
        y = 385 + 50 * i
        text(30, y + 5, label)
        for group, offset, color in [(short, -9, coral), (long, 9, teal)]:
            values = group[v]
            line(axis(min(values)), y + offset, axis(max(values)), y + offset, color, 1.5)
            for t, value in enumerate(values):
                x, cy = axis(value), y + offset + 2 * t - 3
                add(f'<circle cx="{x}" cy="{cy}" r="5.4" fill="{color}" '
                    f'stroke="#f7f9fb" stroke-width="1.1"><title>Trial {t+1}, '
                    f'{value:.2f} microseconds</title></circle>')
    svg.append('</g></svg>')
    return '\n'.join(svg) + '\n'


if __name__ == '__main__':
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'results'
    (source / 'comparison.svg').write_text(draw(source), encoding='utf8')
