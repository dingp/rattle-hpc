# SPDX-License-Identifier: Apache-2.0
"""Stage the pinned Rattle syntax crate for a native Rust host.

Run python3 -B hpc/native/syntax.py OUT, then OUT/rattle-parse FILE.rt.
Use --stage-only to transfer the generated sources before building on Arm.
This eraser is specific to compiler/syntax and its small base dependencies.
It never rewrites the files passed to rattle-parse.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess

HERE = Path(__file__).resolve().parent
COMPILER = HERE.parents[1] / 'rattle/compiler'
CLAUSE = re.compile(r'(?m)^[ \t]*(ghost|requires|ensures)\b[^\n{]*\{')
ATTRIBUTE = re.compile(r'(?m)^[ \t]*#!?\[(?:partial|keyed_by|total|never_panics|targets)\b.*\]$')


def erase(text):
    # Clauses begin on fresh lines in this pinned crate. Count nested
    # record literals inside contracts. Leave the semicolon of a bodyless
    # method after its final postcondition.
    parts = []
    cursor = 0
    while True:
        match = CLAUSE.search(text, cursor)
        if not match:
            break
        parts.append(text[cursor:match.start()])
        i, depth = match.end(), 1
        while depth and i < len(text):
            depth += (text[i] == '{') - (text[i] == '}')
            i += 1
        if depth:
            raise ValueError('unterminated contract')
        if match[1] == 'ghost' and text[i:i + 1] in (';', ','):
            i += 1
        parts.append('\n' * text.count('\n', match.start(), i))
        cursor = i
    parts.append(text[cursor:])
    text = ATTRIBUTE.sub('', ''.join(parts))
    text = re.sub(r'(?m)^(\s*)///', r'\1//', text)
    text = text.replace('use std::marker::Model;', 'use crate::Model;')
    text = text.replace('#[derive(Drop)]', '').replace('derive(Drop, ', 'derive(')
    text = text.replace(', Drop)]', ')]')
    text = re.sub(r'(?m)^impl<[^>\n]+> Drop for [^{]+\{\s*fn drop\(&mut self\);\s*}', '', text)
    text = text.replace(': Drop>', '>')
    text = text.replace(', level l>', '>').replace('where\n    l >= 1,\n    logic l\n', '')
    return text.replace('use std::simd::prelude::*;', 'use crate::lanes::*;')


def stage(compiler, out):
    out.mkdir(exist_ok=True, parents=True)
    source = compiler / 'syntax/src'
    modules = sorted(source.rglob('*.rt'))
    for path in modules:
        target = out / path.relative_to(source).with_suffix('.rs')
        target.parent.mkdir(exist_ok=True, parents=True)
        code = erase(path.read_text(encoding='utf8'))
        if path.name == 'form.rt':
            code = code.replace('pub enum Form {', '#[derive(Debug)]\npub enum Form {')
        target.write_text(code, encoding='utf8')
    # Three real base modules and the ItemId type. The parser carries the
    # identity through macro tokens but never constructs it from paths.
    for name in ('span', 'source', 'name'):
        path = compiler / 'base/src' / (name + '.rt')
        (out / ('base_' + name + '.rs')).write_text(erase(path.read_text(encoding='utf8')), encoding='utf8')
    item = (compiler / 'base/src/item.rt').read_text(encoding='utf8')
    item = re.search(r'(?m)^#\[derive\([^\n]+\)\]\npub struct ItemId \{[^}]*}', item).group()
    limits = (compiler / 'limits/src/lib.rt').read_text(encoding='utf8')
    constants = [re.search(r'(?m)^pub const ' + name + r': .*;$', limits).group() for name in
                 ('MAX_FILE_BYTES', 'USUAL_TASKS', 'BYTES_PER_TOKEN', 'SHORT_NAME_BYTES')]
    driver = (HERE / 'syntax.rs').read_text(encoding='utf8')
    with (out / 'lib.rs').open('a', encoding='utf8') as f:
        f.write('\n' + item + '\n' + '\n'.join(constants) + '\n' + driver)
    print('Staged', len(modules), 'Rattle syntax modules', flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('out', type=Path)
    p.add_argument('--compiler', type=Path, default=COMPILER)
    p.add_argument('--stage-only', action='store_true')
    args = p.parse_args()
    stage(args.compiler, args.out)
    if not args.stage_only:
        subprocess.run([os.environ.get('RUSTC', 'rustc'), '--edition=2024', '--crate-name',
                        'rattle_parse', 'lib.rs', '-o', 'rattle-parse'], cwd=str(args.out), check=True)


if __name__ == '__main__':
    main()
