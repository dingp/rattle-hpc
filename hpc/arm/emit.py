# SPDX-License-Identifier: Apache-2.0
"""Translate the reachable scalar Rattle Mid graphs for the six pinned roots.

Instructions and control flow come from the compiler. The small signature
reader below handles only the C interfaces of the benchmark and two probes.
Input is trusted compiler output. This tool is outside Rattle's proof chain.
"""
from pathlib import Path
import os
import re

import ops

ROOTS = dict(smoke='rh_smoke', probe='rh_update', panel='rh_scan',
             hpl='rh_hpl', osu='rh_osu', extra='rh_extra')
TRAPS = {'core::panicking::abort', 'core::panicking::failed_operator_at',
         'core::slice::out_of_bounds', 'core::process::abort'}
TYPES = {'usize': 'size_t', 'f64': 'double', 'f32': 'float', 'i32': 'int32_t', 'u8': 'uint8_t', '': 'void'}


def item(*parts):
    """compiler/base/src/item.rt, ItemId::root and ItemId::child."""
    value = 0xcbf29ce484222325
    for part in parts:
        for byte in part.encode() + b'\xff':
            value = ((value ^ byte) * 0x100000001b3) & ((1 << 64) - 1)
    return 'f' + str(value)


def ctype(t):
    if t.startswith('*'):
        qual, ty = t.split()
        return {'*mut': '', '*const': 'const '}[qual] + TYPES[ty] + ' *'
    return TYPES[t]


def extract(root, stem, exported=False):
    src = (root / (stem + '.rt')).read_text()
    prefix = r'pub extern "C" ' if exported else ''
    if not exported:
        src = '\n'.join(re.findall(r'unsafe extern "C" \{([^}]*)}', src))
    for m in re.finditer(prefix + r'fn (\w+)\(([^)]*)\)\s*(?:->\s*([^;{]+))?[;{]', src):
        name, args, ret = m.groups()
        params = [a.split(':')[1].strip() for a in args.split(',') if a.strip()]
        yield name, params, (ret or '').strip()


def sig(name, args, ret):
    inputs = ', '.join(f'{ctype(t)} a{i}' for i, t in enumerate(args)) or 'void'
    return f'{ctype(ret)} {name}({inputs})'


def decode(t, value):
    if t == 'f32':
        raise ValueError('unsupported scalar f32 ABI')
    if t == 'f64':
        return f'mid_f64({value})'
    return f'({ctype(t)}){value}'


def encode(t, value):
    if t == 'f32':
        raise ValueError('unsupported scalar f32 ABI')
    if t == 'f64':
        return f'mid_bits64({value})'
    return f'(uint64_t){value}'


class Graph:
    def __init__(self, head):
        fid, nregs, area, *args = head
        self.id = 'f' + str(int(fid))
        self.regs, self.area = int(nregs), int(area)
        self.args = list(map(ops.reg, args))
        self.callees = {}
        self.symbols = {}
        self.code = []

    def add(self, row):
        if row[0] == 'callee':
            _, idx, target, nargs, nret = row
            self.callees[idx] = (target, int(nargs), int(nret))
        elif row[0] == 'symbol':
            _, idx, target = row
            self.symbols[idx] = target
        else:
            self.code.append(row)

    def signature(self):
        target, argc, retc = self.callees['0']
        if target != self.id or argc != len(self.args) or retc not in (0, 1, 2):
            raise ValueError(('unsupported signature', self.id, self.callees['0']))
        ret = ('void', 'uint64_t', 'mid_pair')[retc]
        return 'static {} {}({})'.format(ret, target, ', '.join('uint64_t ' + a for a in self.args) or 'void')


def parse(path):
    names, graphs = {}, {}
    graph = None
    for line in path.read_text().splitlines():
        row = line.split()
        if row[0] == 'name':
            names['f' + row[1]] = row[2]
        elif row[0] == 'func' and graph is None:
            graph = Graph(row[1:])
        elif row == ['end'] and graph:
            if graph.id in graphs:
                raise ValueError('duplicate graph ' + graph.id)
            graphs[graph.id] = graph
            graph = None
        elif graph:
            graph.add(row)
        else:
            raise ValueError(line)
    if graph:
        raise ValueError('unfinished graph')
    return names, graphs


def checked_call(g, row, ffi, graphs, names, queue):
    target, nargs, nret = g.callees[row[1]]
    args = list(map(ops.operand, row[3:3+nargs]))
    dst = list(map(ops.reg, row[4+nargs:]))
    if int(row[2]) != nargs or int(row[3+nargs]) != nret or len(dst) != nret or nret > 2:
        raise ValueError(row)
    if names.get(target) in TRAPS and not nret:
        return '__builtin_trap();'
    if target in ffi:
        name, params, ret = ffi[target]
        if nargs != len(params) or nret != int(bool(ret)):
            raise ValueError((row, name, params, ret))
        call = name + '(' + ', '.join(decode(t, v) for t, v in zip(params, args)) + ')'
        if ret:
            call = encode(ret, call)
    elif target in graphs and graphs[target].callees['0'] == (target, nargs, nret):
        queue.add(target)
        call = target + '(' + ', '.join(args) + ')'
    else:
        raise ValueError(('unresolved call', names.get(g.id), target, names.get(target), row))
    if nret == 2:
        return f'{{ mid_pair v = {call}; {dst[0]} = v.x; {dst[1]} = v.y; }}'
    return (dst[0] + ' = ' if dst else '') + call + ';'


def body(g, ffi, graphs, names, queue, native=False):
    """Allow dead panic locations and the empty permutation in hpl::factor."""
    lines = [g.signature() + ' {']
    if g.area:
        lines.append(f'    _Alignas(16) unsigned char area[{g.area}];')
    for i in range(0, g.regs, 12):
        chunk = [f'r{k}' for k in range(i, min(g.regs, i+12)) if f'r{k}' not in g.args]
        if chunk:
            lines.append('    uint64_t ' + ', '.join(chunk) + ';')
    # Overapproximate the copies of source-location pointers in the entire CFG.
    dead = set()
    for row in g.code:
        if row[0] == 'Address':
            if not g.symbols[row[2]].startswith('s'):
                raise ValueError(row)
            dead.add(ops.reg(row[1]))
    while True:
        old = len(dead)
        dead.update(ops.reg(r[1]) for r in g.code if r[0] == 'Move' and r[2] in dead)
        if old == len(dead):
            break
    changes = {}
    if native:
        from convert import replacements
        changes = replacements(g.code)
        if changes:
            print('ucvtf candidates', names[g.id], len(changes))
    for index, row in enumerate(g.code):
        op = row[0]
        if op == 'block':
            lines.append(f'b{int(row[1])}:')
            continue
        if op == 'Address' or (op == 'Move' and row[2] in dead):
            lines.append('    ;')
            continue
        if op == 'Return':
            if len(row)-1 != g.callees['0'][2]:
                raise ValueError(row)
            code = 'return ' + ops.operand(row[1]) + ';' if len(row) == 2 else 'return;'
            if len(row) == 3:
                code = 'return (mid_pair){' + ', '.join(map(ops.operand, row[1:])) + '};'
        elif op == 'Call':
            code = checked_call(g, row, ffi, graphs, names, queue)
        elif index in changes:
            code = changes[index]
        else:
            code = ops.emit(row)
        live = dead.intersection(re.findall(r'\br\d+\b', code))
        if live:
            # The classic solver passes &[] for perm. Supply a valid, aligned
            # sentinel and verify that this slice has zero elements.
            if (op != 'Call' or names.get(g.callees[row[1]][0]) != 'hpl::update'
                    or live != {row[8]} or row[3:].count(row[8]) != 1):
                raise ValueError(('live static data', names.get(g.id), row))
            lines.append('    if (' + ops.operand(row[9]) + ') __builtin_trap();')
            code = re.sub(r'\b' + row[8] + r'\b', '(uintptr_t)&mid_empty', code)
        lines.append('    ' + code)
    return '\n'.join(lines + ['}'])


def translate(path, root, native=False):
    crate = path.stem
    names, graphs = parse(path)
    entry = item(crate, ROOTS[crate])
    [(fn, params, ret)] = extract(root, crate, True)
    if fn != ROOTS[crate] or graphs[entry].callees['0'] != (entry, len(params), int(bool(ret))):
        raise ValueError(('entry mismatch', crate))
    ffi = {}
    for stem in [crate] + (['panel'] if crate == 'hpl' else []):
        for decl in extract(root, stem):
            qualified = '::'.join(([crate] if stem == crate else [crate, stem]) + [decl[0], 'adapter'])
            ffi[item('extern', qualified)] = decl
    queue, functions = {entry}, {}
    while queue:
        target = min(queue)
        queue.remove(target)
        if target not in functions:
            functions[target] = body(graphs[target], ffi, graphs, names, queue, native)
    print(crate, len(functions), 'reachable graphs,', len(ffi), 'foreign declarations')
    yield ops.HEADER
    yield 'typedef struct { uint64_t x, y; } mid_pair;'
    yield 'static const size_t mid_empty = 0;'
    for decl in ffi.values():
        yield 'extern ' + sig(*decl) + ';'
    for fid in functions:
        yield graphs[fid].signature() + ';'
    for fid, text in functions.items():
        yield '/* ' + names[fid].replace('*/', '') + ' */\n' + text
    args = ', '.join(encode(t, f'a{i}') for i, t in enumerate(params))
    call = f'{entry}({args})'
    yield sig(fn, params, ret) + ' {'
    yield '    ' + ('return ' + decode(ret, call) if ret else call) + ';'
    yield '}'


def main(source, output, native=False):
    output.mkdir(exist_ok=True)
    for crate in ROOTS:
        root = (Path(__file__).resolve().parents[1] / 'probe' if crate in ('probe', 'panel')
                else Path(os.environ['BENCHMARK_ROOT']) / 'src')
        result = '\n'.join(translate(source / (crate + '.mid'), root, native))
        (output / (crate + '.c')).write_text(result + '\n')


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--ucvtf', action='store_true')
    options = parser.parse_args()
    main(options.source, options.output, options.ucvtf)
