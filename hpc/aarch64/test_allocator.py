# SPDX-License-Identifier: Apache-2.0
"""Check the captured A64 register and branch rewrites against stack assembly.

Run with python3 -B hpc/aarch64/test_allocator.py. This checks the differences
between these streams. It assumes the stack selector and its frame layout
are correct. It needs neither an Arm CPU nor a Rattle compiler.
"""
from collections import Counter
import gzip
from itertools import product
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parent / 'assembly'
PROGRAMS = ('smoke', 'probe', 'panel', 'hpl', 'osu', 'extra')
LOCAL = {3, 4, 5, 6, 7, 8, 13, 14}
PINNED = set(range(21, 29))


def check(ok, *details):
    if not ok:
        raise ValueError(details)


def decode(line):
    if not line.startswith('.inst'):
        # The selector only uses allocated registers in encoded instructions
        # and in the save/restore sequences checked separately below.
        check(not re.search(r'\b[wx]([3-8]|1[34]|2[1-8])\b', line), line)
        return line
    bits = int(line.split(' ', 1)[1])
    check(0 <= bits < 2**32, line)
    d = bits & 31
    if bits & 0xffe0ffe0 == 0xaa0003e0:
        return 'mov', d, (bits >> 16) & 31
    if bits >> 23 in (0x1a5, 0x1e5):
        op = 'movz' if bits >> 23 == 0x1a5 else 'movk'
        return op, d, ((bits >> 5) & 65535) << (16 * ((bits >> 21) & 3))
    if bits >> 22 in (0x3e4, 0x3e5) and (bits >> 5) & 31 == 19:
        return ('ldr' if bits >> 22 == 0x3e5 else 'str'), d, (bits >> 10) & 4095
    raise ValueError(line)


def read(variant, program):
    text = gzip.decompress((ROOT / variant / (program + '.s.gz')).read_bytes()).decode()
    check('.error' not in text and text.startswith('.text\n'), program)
    if variant != 'stack':
        # Each pinned pair must be saved and restored in its own frame slots.
        for op in ('stp', 'ldp'):
            first = f'{op} x19, x20, [sp, #16]\n'
            extra = ''.join(f'{op} x{21+2*i}, x{22+2*i}, [sp, #{32+16*i}]\n' for i in range(4))
            sequence = first + extra if op == 'stp' else extra + first
            check(text.count(sequence) == text.count(first) > 0, variant, op)
            text = text.replace(sequence, first)
    blocks = {}
    fid, key = '', 'header'
    for line in text.splitlines():
        start = re.fullmatch(r'f(\d+):', line)
        label = re.fullmatch(r'\.L(\d+)_(\d+|return):', line)
        if start or label:
            if start:
                fid, key = start[1], 'entry'
            else:
                check(label[1] == fid, line)
                key = label[2]
            check((fid, key) not in blocks, line)
            blocks[fid, key] = []
            continue
        rows = blocks.setdefault((fid, key), [])
        # Large slots use a byte offset in x15 instead of a scaled immediate.
        indirect = re.fullmatch(r'(ldr|str) x(\d+), \[x19, x15\]', line)
        if indirect:
            prefix = rows.pop()
            check(prefix[:2] == ('movz', 15) and prefix[2] % 8 == 0, line, prefix)
            rows.append((indirect[1], int(indirect[2]), prefix[2] // 8))
        else:
            rows.append(decode(line))
    return blocks


def holds(code, n, z, c, v):
    return {'eq': z, 'ne': not z, 'lo': not c, 'hs': c, 'ls': not c or z,
            'hi': c and not z, 'lt': n != v, 'le': n != v or z, 'ge': n == v,
            'gt': n == v and not z, 'mi': n, 'pl': not n}[code]


def branches(fid, key, old, new, counts):
    """Remove verified branch suffixes, leaving only register substitutions."""
    if not key.isdigit():
        return
    counts['blocks'] += 1
    fall = str(int(key) + 1)
    jump = rf'b \.L{fid}_(\d+)'
    cond = rf'b\.(\w+) \.L{fid}_(\d+)'
    no = re.fullmatch(jump, str(old[-1]))
    if not no:
        return
    yes = re.fullmatch(cond, str(old[-2])) if len(old) >= 2 else None
    if not yes:
        if no[1] == fall:
            old.pop()
            counts['jumps_removed'] += 1
        return
    del old[-2:]
    fallback = re.fullmatch(jump, str(new[-1]))
    if fallback:
        new.pop()
    taken = re.fullmatch(cond, str(new.pop()))
    check(taken, fid, key)
    truth = yes[1]
    if len(old) != len(new):
        # Only drop an exact CSET -> slot D -> slot E -> (E:u8 != 0)
        # suffix. The three transfers after CSET must still occur in new.
        cset, put, get, copy = old[-9:-5]
        check(truth == 'ne' and cset.startswith('cset x9, '), fid, key, cset)
        check(put[:2] == copy[:2] == ('str', 9) and get == ('ldr', 9, put[2]), fid, key)
        check(old[-5:] == [('ldr', 16, copy[2]), ('movz', 17, 0),
                           'uxtb w16, w16', 'uxtb w17, w17', 'cmp x16, x17'], fid, key)
        truth = cset.split()[-1]
        del old[-5:]
        counts['flags_reused'] += 1
    for flags in product((False, True), repeat=4):
        wanted = yes[2] if holds(truth, *flags) else no[1]
        actual = taken[2] if holds(taken[1], *flags) else (fallback[1] if fallback else fall)
        check(actual == wanted, fid, key, flags)
        counts['branch_outcomes'] += 1


def compare(program, variant, stack, counts):
    actual = read(variant, program)
    check(list(stack) == list(actual), program, variant, 'block order')
    for (fid, key), rows in stack.items():
        if key == 'entry':
            locations, owners, regions = {}, {}, {}
            counts['functions'] += 1
        old, new = rows[:], actual[fid, key]
        if variant == 'local':
            branches(fid, key, old, new, counts)
        check(len(old) == len(new), fid, key, 'instruction count')
        live = {}
        calls = 0
        for i, (a, b) in enumerate(zip(old, new)):
            where = (variant, fid, key, i)
            if isinstance(a, str) or a[0] not in ('ldr', 'str'):
                check(a == b, where, a, b)
                if isinstance(a, tuple):
                    check(a[1] not in PINNED, where, a)
                    live.pop(a[1], None)  # e.g. an outgoing immediate argument
                elif a.startswith('bl '):
                    live.clear()
                    calls += 1
                    counts['calls'] += 1
                continue
            op, tmp, slot = a
            reg = 0
            if a != b:
                reg = b[2] if op == 'ldr' else b[1]
                move = ('mov', tmp, reg) if op == 'ldr' else ('mov', reg, tmp)
                check(b == move and reg in LOCAL | PINNED, where, a, b)
            check(locations.setdefault(slot, reg) == reg, where, 'inconsistent slot', slot)
            if reg in PINNED:
                check(owners.setdefault(reg, slot) == slot, where, 'shared pinned register')
                counts['pinned_accesses'] += 1
            elif reg in LOCAL:
                check(variant == 'local' and key.isdigit(), where, reg)
                region = (key, calls)
                check(regions.setdefault(slot, region) == region, where, 'cross-region slot')
                if op == 'str':
                    live[reg] = slot
                else:
                    check(live.get(reg) == slot, where, 'invalid local read', reg, slot)
                counts['local_accesses'] += 1
            if op == 'ldr':
                live.pop(tmp, None)


def main():
    expected = {name + '.s.gz' for name in PROGRAMS}
    for variant in ('pinned', 'local'):
        counts = Counter()
        for kind in ('stack', variant):
            check({p.name for p in (ROOT / kind).glob('*.s.gz')} == expected, kind)
        for name in PROGRAMS:
            compare(name, variant, read('stack', name), counts)
        required = dict(functions=14, calls=186, pinned_accesses=2331)
        if variant == 'local':
            required.update(blocks=3847, local_accesses=17386, jumps_removed=235,
                            flags_reused=1340, branch_outcomes=25328)
        check(dict(counts) == required, variant, counts, required)
        print(variant, 'PASS', *(f'{k}={v}' for k, v in sorted(counts.items())))


if __name__ == '__main__':
    main()
