# SPDX-License-Identifier: Apache-2.0
"""Render the two-node HPL paired measurements as a static GitHub figure."""
from html import escape
from statistics import median

def draw(root, groups, grids):
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 436" role="img" aria-labelledby="title desc">',
           '<title id="title">Neoverse-V2 throughput change from generic Arm</title>',
           '<desc id="desc">All 48 paired one-step-lookahead solves across two independent pairs of nodes. '
           'Each marker represents one trial. The final column gives the median change across twelve trials.</desc>',
           '<rect width="920" height="436" fill="#ffffff"/>',
           '<g font-family="DejaVu Sans, sans-serif" fill="#162637">']

    def label(x, y, text, size=14, weight=400, anchor='start'):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
                   f'text-anchor="{anchor}">{escape(text)}</text>')

    def dot(x, y, color):
        out.append(f'<circle cx="{x:.2f}" cy="{y}" r="3.8" fill="{color}" stroke="#fff" stroke-width="0.7"/>')

    span = max(abs(100*(r['grace']/r['generic']-1))
               for (name, case, metric, _, _), trials in groups.items()
               if name == 'pooled' and metric == 'gflops' for r in trials.values())
    # Keep the axis symmetric on reruns with larger outliers.
    step = max(1, int(span / 3.8) + 1)

    def px(value):
        return 500 + 74 * value / step

    colors = ('#12689a', '#bc521c')
    label(24, 35, 'HPL throughput change with Neoverse-V2 tuning', 21, 700)
    label(24, 62, 'Each point compares one tuned solve with its generic Arm partner.', 15)
    for i, text in enumerate(('Pair A', 'Pair B')):
        dot(685 + 105*i, 56, colors[i])
        label(696 + 105*i, 61, text)
    label(24, 98, 'N / NB / grid', 14, 700)
    label(892, 98, 'Median', 14, 700, 'end')
    for i in range(4):
        y = 109 + i * 70
        out.append(f'<rect x="15" y="{y}" width="890" height="69" fill="{("#f1f6fa", "#fafbfd")[i%2]}"/>')
    for k in range(-3, 4):
        tick = k*step
        x = px(tick)
        stroke = '#43576d' if tick == 0 else '#d4dfe8'
        out.append(f'<path d="M{x} 109 V388" stroke="{stroke}" stroke-width="{2 if tick == 0 else 1}"/>')
        label(x, 98, f'{tick:+}%' if tick else '0%', 14, 700 if tick == 0 else 400, 'middle')
    for i, grid in enumerate(grids):
        n, nb, p, q = grid
        y = 144 + i*70
        label(24, y+5, f'{n} / {nb} / {p}×{q}', 15, 600)
        gains = []
        for index, sample in enumerate(('study', 'replicate')):
            case = ('O3', *grid, 'blocked', 'blas', 1)
            data = groups[sample, case, 'gflops', 'generic', 'grace']
            values = sorted(100*(r['grace']/r['generic']-1) for r in data.values())
            gains.extend(values)
            lanes = [-1000.] * 3
            for value in values:
                x = px(value)
                lane = next((j for j, prev in enumerate(lanes) if x-prev >= 8), lanes.index(min(lanes)))
                lanes[lane] = x
                dot(x, y + (-1 if index == 0 else 1)*(7 + 8*lane), colors[index])
        label(892, y+5, f'{median(gains):+.2f}%', 15, 700, 'end')
    label(24, 419, 'Two nodes per pair   ·   O3   ·   BLAS solve   ·   Lookahead depth 1   ·   Positive values favor tuning', 14)
    out.append('</g></svg>')
    (root / 'hpl-pairs.svg').write_text('\n'.join(out) + '\n')
