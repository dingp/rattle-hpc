# SPDX-License-Identifier: Apache-2.0
"""Run python3 -B hpc/arm/test_convert.py on the target with CC set to GCC."""

import itertools
import os
from pathlib import Path
import random
import shlex
import struct
import subprocess
import tempfile
import unittest

if __package__:
    from . import convert, ops
else:
    import convert
    import ops


# The first conversion in smoke::rh_smoke.
ROWS = [row.split() for row in """\
Move 113 i4985484788626358272
Move 114 r9
Pick 32 0 2 115 r114 r113
Pick 32 1 3 116 r114 r113
Move 117 i4985484787500187648
FloatBin Sub 64 118 116 117
FloatBin Add 64 119 115 118
""".splitlines()]
CAST = 'r119 = mid_bits64((double)r9);'


def rename(mapping):
    def replace(token):
        if token.startswith('r') and token[1:] in mapping:
            return 'r' + mapping[token[1:]]
        return mapping.get(token, token)
    return [[replace(t) for t in row] for row in ROWS]


class MatchTests(unittest.TestCase):
    def test_positions(self):
        other = rename({'9': '42', '113': '4', '114': '0', '119': '1'})
        rows = [['block', '0']] + ROWS + [['Move', '121', 'r115']] + other
        before = [row[:] for row in rows]
        self.assertEqual(convert.replacements(rows), {
            7: CAST, 15: 'r1 = mid_bits64((double)r42);',
        })
        self.assertEqual(rows, before)

    def test_fields(self):
        # Change each operand, literal, operation and width in isolation.
        for i, row in enumerate(ROWS):
            for j, token in enumerate(row):
                if (i, j) == (1, 2):
                    wrong = 'i9'
                elif (i, j) == (6, 3):
                    wrong = 'r119'
                elif token in ('32', '64'):
                    wrong = '32' if token == '64' else '64'
                elif token.startswith(('r', 'i')):
                    wrong = token[0] + str(int(token[1:]) + 1)
                elif token.isdigit():
                    wrong = str(int(token) + 1)
                else:
                    wrong = 'Sub' if token == 'Add' else 'Add'
                with self.subTest(row=i, field=j):
                    rows = [r[:] for r in ROWS]
                    rows[i][j] = wrong
                    self.assertEqual(convert.replacements(rows), {})
            for malformed in ([], row[:-1], row + ['0']):
                self.assertEqual(convert.replacements(ROWS[:i] + [malformed] + ROWS[i+1:]), {})
        for src in ('i9', 'r09', 'r-1', 'r4294967296', ''):
            rows = [r[:] for r in ROWS]
            rows[1][2] = src
            self.assertEqual(convert.replacements(rows), {})

    def test_aliases_and_boundaries(self):
        # Rename all uses together so each broken example still has matching
        # def-use links. A pairwise alias alone must be enough to reject it.
        ids = ['9'] + [str(i) for i in range(113, 120)]
        for a, b in itertools.combinations(ids, 2):
            with self.subTest(a=a, b=b):
                self.assertEqual(convert.replacements(rename({a: b})), {})
        for i in range(1, len(ROWS)):
            for row in (['block', '1'], ['Nop'], ['Move', '9', 'i0']):
                self.assertEqual(convert.replacements(ROWS[:i] + [row] + ROWS[i:]), {})


def expected_bits(x):
    """Round unsigned integers to binary64 by counting bits, including ties."""
    if not x:
        return 0
    exponent = x.bit_length() - 1
    shift = exponent - 52
    if shift <= 0:
        significand = x << -shift
    else:
        significand, tail = divmod(x, 1 << shift)
        halfway = 1 << (shift - 1)
        if tail > halfway or (tail == halfway and significand & 1):
            significand += 1
    # The leading one adds one to the exponent field. Carry from rounding
    # can add one more, including for UINT64_MAX rounding to 2**64.
    return ((exponent + 1022) << 52) + significand


def inputs():
    for e in range(65):
        for delta in (-1, 0, 1):
            value = (1 << e) + delta
            if value < 1 << 64:
                yield value
    for e in range(53, 64):
        step = 1 << (e - 52)
        for base in (1 << e, (1 << e) + step, (2 << e) - step):
            for delta in (-1, 0, 1):
                yield base + step // 2 + delta
    rng = random.Random(0xA64)
    for _ in range(100000):
        yield rng.getrandbits(64)


def harness():
    def function(name, changes):
        statements = [changes[i] if i in changes else ops.emit(r) for i, r in enumerate(ROWS)]
        return (f'static __attribute__((noinline)) uint64_t {name}(uint64_t r9) {{\n'
                '    uint64_t r113, r114, r115, r116, r117, r118, r119;\n    '
                + '\n    '.join(statements) + '\n    return r119;\n}\n')

    return ops.HEADER + function('bias', {}) + function('direct', convert.replacements(ROWS)) + r"""
#include <stdio.h>
int main(void) {
    uint64_t x;
    while (fread(&x, sizeof x, 1, stdin) == 1) {
        uint64_t values[2] = {bias(x), direct(x)};
        if (fwrite(values, sizeof values, 1, stdout) != 1) return 1;
    }
    return ferror(stdin) || fflush(stdout);
}
"""


class NativeTests(unittest.TestCase):
    def test_bits(self):
        self.assertEqual(convert.replacements(ROWS), {6: CAST})
        cases = list(inputs())
        data = struct.pack(f'<{len(cases)}Q', *cases)
        cc = shlex.split(os.environ.get('CC', 'gcc'))
        with tempfile.TemporaryDirectory() as folder:
            src, exe = Path(folder) / 'unit.c', str(Path(folder) / 'unit')
            src.write_text(harness())
            for opt in ('-O0', '-O3'):
                subprocess.run(cc + ['-std=gnu11', opt, '-fno-fast-math', '-ffp-contract=off',
                                     str(src), '-lm', '-o', exe], check=True, timeout=120)
                out = subprocess.check_output([exe], input=data, timeout=30)
                self.assertEqual(len(out), len(cases) * 16)
                for x, pair in zip(cases, struct.iter_unpack('<QQ', out)):
                    expected = expected_bits(x)
                    self.assertEqual(pair, (expected, expected), f'{opt} input {x}')
                print(f'Checked {len(cases)} unsigned conversions at {opt}')


if __name__ == '__main__':
    unittest.main()
