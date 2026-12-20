# SPDX-License-Identifier: Apache-2.0
"""Bind the pinned Mid call graph to declarations, without selecting instructions."""
from pathlib import Path
import gzip
import os
import sys
import tempfile

here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parent / 'arm'))
import emit


def mask(args, kind):
    return sum(1 << i for i, arg in enumerate(args) if arg == kind)


def describe(crate, path):
    source = here.parent / 'probe' if crate in ('probe', 'panel') else Path(os.environ['BENCHMARK_ROOT']) / 'src'
    names, graphs = emit.parse(path)
    foreign = {}
    for stem in [crate] + (['panel'] if crate == 'hpl' else []):
        for name, args, result in emit.extract(source, stem):
            route = [crate] + ([stem] if stem != crate else []) + [name, 'adapter']
            key = emit.item('extern', '::'.join(route))
            foreign[key] = name, args, result
    [(entry, args, result)] = emit.extract(source, crate, True)
    root = emit.item(crate, entry)
    if entry != emit.ROOTS[crate] or graphs[root].callees['0'] != (root, len(args), int(bool(result))):
        raise ValueError(entry)
    todo, used = [root], set()
    while todo:
        fid = todo.pop()
        if fid in used:
            continue
        used.add(fid)
        g = graphs[fid]
        if g.callees['0'][0] != fid:
            raise ValueError(fid)
        for row in g.code:
            if row[0] == 'Call':
                key, count, returns = g.callees[row[1]]
                if names.get(key) in emit.TRAPS and returns == 0:
                    foreign[key] = ('trap', [], '')
                elif key in foreign:
                    _, params, ret = foreign[key]
                    if (count, returns) != (len(params), int(bool(ret))):
                        raise ValueError(key)
                elif key in graphs and graphs[key].callees['0'] == (key, count, returns):
                    todo.append(key)
                else:
                    raise ValueError(('unsupported target', key))
    return root, (entry, args, result), used, foreign


def bindings():
    main, direct, imports = {}, set(), {}
    with tempfile.TemporaryDirectory() as tmp:
        for crate in emit.ROOTS:
            graph = Path(tmp) / (crate + '.mid')
            graph.write_bytes(gzip.decompress((here.parent / 'arm/graphs' / (crate + '.mid.gz')).read_bytes()))
            root, signature, used, foreign = describe(crate, graph)
            main[root] = signature
            direct.update(used)
            for key, value in foreign.items():
                if imports.setdefault(key, value) != value:
                    raise ValueError(('foreign declaration collision', key))
    print('// SPDX-License-Identifier: Apache-2.0')
    print('// Auto-generated interface metadata for these closed benchmark programs.')
    print('pub(super) fn included(id: u64) -> bool { match id {')
    for key in sorted(direct):
        print(f'    {key[1:]} => true,')
    print('    _ => false,\n} }')
    print("pub(super) fn entry(id: u64) -> (&'static str, u32, u32) { match id {")
    for key, (name, args, _) in main.items():
        print(f'    {key[1:]} => ("{name}", {mask(args, "f64")}, {mask(args, "i32")}),')
    print('    _ => ("", 0, 0),\n} }')
    print("pub(super) fn foreign(id: u64) -> (&'static str, u32, bool) { match id {")
    for key, (name, args, result) in sorted(imports.items()):
        print(f'    {key[1:]} => ("{name}", {mask(args, "f64")}, {str(result == "f64").lower()}),')
    print('    _ => ("", 0, false),\n} }')


if __name__ == '__main__':
    bindings()
