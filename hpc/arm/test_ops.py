# SPDX-License-Identifier: Apache-2.0
"""Run with python3 -B hpc/arm/test_ops.py on the target CPU.

Exercise ops.emit independently of the call translator, MPI and BLAS. Use CC
to choose a GNU C11 compiler. Inputs cross stdin so the optimizing compiler
cannot precompute the test results. All generated files are temporary.
"""
import os
from pathlib import Path
import re
import shlex
import struct
import subprocess
import tempfile
import unittest

if __package__:
    from . import ops
else:
    import ops


MASK = (1 << 64) - 1


def bits(number, width=64):
    return int.from_bytes(struct.pack('<d' if width == 64 else '<f', number), 'little')


# Short paths through the benchmark records. Move inputs from r0..r2 and
# observe r3. Keep the actual operation numbers to expose operand order bugs.
UNSIGNED_DOUBLE = """
Move 113 i4985484788626358272
Move 114 r0
Pick 32 0 2 115 r114 r113
Pick 32 1 3 116 r114 r113
Move 117 i4985484787500187648
FloatBin Sub 64 118 116 117
FloatBin Add 64 119 115 118
Move 3 r119
"""

PANEL = """
Move 29 r0
Move 30 r1
FloatBin Div 64 209 29 30
Move 31 r209
Move 32 r31
Move 39 r2
Move 40 r32
Move 41 r39
FloatBin Mul 64 214 40 41
Move 42 r214
Move 43 r42
Lea 0 -1 -1 1 0
Move 46 i1
Store 64 0 46 8 0 i4607182418800017408
Load 64 220 0 46 8 0
Move 50 r220
Move 51 r50
Move 52 r43
FloatBin Sub 64 221 51 52
Move 53 r221
Move 54 r53
Store 64 0 46 8 0 r54
Load 64 3 0 46 8 0
"""

OSU_PATTERN = """
Bin Mul 64 61 r0 i71
Move 42 r1
Move 55 r2
Bin Mul 64 872 r42 i31
Bin MulHigh 64 873 r42 i31
Set 874 Int Ne 64 r873 i0
Branch 91 92 Int Ne 8 r874 i0
block 91
Stuck
block 92
Move 65 r872
Bin Add 64 879 r61 r65
Set 880 Int Uge 64 r879 r61
AssumeIs 881 880 1
Move 69 r879
Bin Add 64 884 r69 r55
Set 885 Int Uge 64 r884 r69
AssumeIs 886 885 1
Move 73 r884
Div Rem 64 887 r73 i251
Move 74 r887
Bin Add 64 890 i1 r74
Move 78 r890
Zext 8 891 78
Move 3 r891
"""


def examples():
    # Each row has the program, the expected word (None means a trap), then
    # up to three register inputs. Python integers serve as a wider reference.
    for width in (32, 64):
        mask = (1 << width) - 1
        sign = (1 << (width - 1))
        for a, b in ((0, 0), (mask, 1), (mask - 1, mask), (sign + 3, width + 1)):
            signed_a = a - (mask + 1) if a & sign else a
            signed_b = b - (mask + 1) if b & sign else b
            n = b % width
            for op, result in (
                    ('Add', a + b), ('Sub', a - b), ('Mul', a * b),
                    ('MulHigh', (a * b) >> width),
                    ('MulHighSigned', (signed_a * signed_b) >> width),
                    ('And', a & b), ('Or', a | b), ('Xor', a ^ b),
                    ('Shl', a << n), ('Shr', a >> n), ('Sar', signed_a >> n),
                    ('Rol', (a << n) | (a >> (width - n)))):
                yield f'Bin {op} {width} 3 r0 r1', result & mask, a, b
        yield f'Div SignedDiv {width} 3 r0 r1', (-3) & mask, MASK - 9, 3
        yield f'Div SignedRem {width} 3 r0 r1', mask, MASK - 9, 3
        yield f'Div SignedDiv {width} 3 r0 r1', None, sign, MASK
        yield f'Div Div {width} 3 r0 r1', mask // 7, MASK, 7
        yield f'Div Rem {width} 3 r0 r1', None, 42, 0
        yield f'Un LeadingZeros {width} 3 0', width, 0
        yield f'Un TrailingZeros {width} 3 0', width, 0
        yield f'Un LeadingZeros {width} 3 0', width - 5, 24
        yield f'Un TrailingZeros {width} 3 0', 3, 24
        yield f'Un CountOnes {width} 3 0', width, MASK
        yield f'Un Reciprocal {width} 3 0', mask, 0
        yield f'Un SwapBytes {width} 3 0', 0x3412 << (width - 16), 0x1234
        yield f'Un Not {width} 3 0', mask - 42, 42
        yield f'Bin Deposit {width} 3 r0 i85', 0x45, 11
        yield f'Bin Extract {width} 3 r0 i85', 11, 0x45
        for op, x, want in (('Sqrt', 9, 3), ('Round', -2.5, -3), ('RoundEven', 2.5, 2),
                            ('Ceil', -1.5, -1), ('Floor', -1.5, -2), ('Trunc', 1.75, 1)):
            yield f'FloatBin {op} {width} 3 0 1', bits(want, width), 0, bits(x, width)
        yield f'FloatNeg {width} 3 0', bits(-0.0, width), 0
        yield f'IntToFloat {width} 32 3 0', bits(-7, width), 0xfffffff9
        yield f'FloatToInt {width} 32 3 0', 0xfffffff9, bits(-7.75, width)
        for x in (float('nan'), float('inf'), -1e23):
            yield f'FloatToInt {width} 64 3 0', 1 << 63, bits(x, width)
    yield 'Three Sum 0 3 0 1 2', 0, MASK, 0, 3
    yield 'Three Carry 0 3 0 1 2', 1, MASK, 0, 3
    yield 'Three Sum 1 3 0 1 2', MASK, 0, 0, 1
    yield 'Three Carry 1 3 0 1 2', 1, MASK, MASK, 1
    yield 'Three Divide 0 3 0 1 2', ((1 << 64) + 11) // 3, 1, 11, 3
    yield 'Three Divide 1 3 0 1 2', ((1 << 64) + 11) % 3, 1, 11, 3
    yield 'Three Divide 0 3 0 1 2', None, 3, 11, 3
    yield 'Set 3 Int Slt 8 r0 i0', 1, 0x180
    yield 'Set 3 Int Ult 8 r0 i0', 0, 0x180
    yield 'Select 3 r1 i17 Int Eq 16 r0 i1', MASK, 0x10001, MASK
    yield 'Sext 8 32 3 0', 0xffffff80, 0x180
    yield 'AssumeFits 16 3 0', 65535, 65535
    yield 'AssumeFits 16 3 0', None, 65536
    yield 'AssumeIs 3 0 1', None, 0
    yield 'FloatToFloat 32 3 0', bits(1.25, 32), bits(1.25)
    # RattleLemmas.Floats.convert_nan preserves sign and top payload bits.
    yield 'FloatToFloat 64 3 0', 0xfff8000000000000 | (0x12345 << 29), 0xff812345
    yield 'FloatToFloat 32 3 0', 0xffc12345, 0xfff0000000000000 | (0x12345 << 29) | 7
    yield 'Set 3 Float Ne 64 0 1', 1, bits(float('nan')), bits(float('nan'))
    yield 'Set 3 Float Eq 64 0 1', 1, bits(-0.0), bits(0.0)
    yield 'Set 3 Float Le 64 0 1', 0, bits(float('nan')), bits(2.0)
    yield 'Move 9 r0\nBin And 64 9 r9 i9223372036854775807\nSet 3 Float Lt 64 9 1', 1, bits(-5), bits(float('inf'))
    yield 'Store 64 -1 -1 1 3 r0\nLea 4 -1 -1 1 5\nLoad 32 3 4 1 2 -3', 0x05040302, 0x0807060504030201, 1
    yield 'Store 64 -1 -1 1 0 r0\nCopy -1 -1 1 1 -1 -1 1 0 7\nLoad 64 3 -1 -1 1 0', 0x0706050403020101, 0x0807060504030201
    yield 'Store 64 -1 -1 1 0 r0\nLea 4 -1 -1 1 0\nLea 5 4 -1 1 1\nBulk 4 5 1\nLoad 64 3 4 -1 1 0', 0x0808070605040302, 0x0807060504030201, 7
    dispatch = ('Switch 0 10 1 9 1 10\nblock 9\nMove 3 i42\nJump 11\n'
                'block 10\nMove 3 i43\nblock 11\nNop')
    yield dispatch, 42, 1
    yield dispatch, 43, MASK
    yield 'Switch 0 -1 0 4\nblock 4\nMove 3 i42', None, 7
    for i in (0, 1, (1 << 32) + 3, (1 << 53) + 1, (1 << 53) + 3, 1 << 63, MASK):
        yield UNSIGNED_DOUBLE, bits(float(i)), i
    # Separate multiplication rounds to one. Contraction changes this result.
    a, b = bits(1 + 2**-27), bits(1 - 2**-27)
    yield PANEL, bits(0), a, bits(1), b
    yield PANEL, bits(-0.5), bits(3), bits(4), bits(2)
    yield 'Three Fma 64 3 0 1 2', bits(-2**-54), a, b, bits(-1)
    for rank, slot, offset in ((0, 0, 0), (7, 63, 65535), (2, 11, 812)):
        yield OSU_PATTERN, 1 + (rank * 71 + slot * 31 + offset) % 251, rank, slot, offset
    yield OSU_PATTERN, None, 0, MASK, 0


def program(records):
    statements = []
    for row in records.strip().splitlines():
        fields = row.split()
        statements.append('b' + fields[1] + ': ;' if fields[0] == 'block' else ops.emit(fields))
    body = '\n'.join(statements)
    registers = set(re.findall(r'\br[0-9]+\b', body)) | {'r3'}
    local = sorted(registers - {'r0', 'r1', 'r2'})
    return 'uint64_t ' + ', '.join(r + ' = 0' for r in local) + ';\n' + body + '\nreturn r3;'


def harness(programs):
    cases = '\n'.join('case %d: {\n%s\n}' % (i, program(lines)) for lines, i in programs.items())
    code = r"""
#include <setjmp.h>
static jmp_buf caught;
""" + ops.HEADER + r"""
#include <inttypes.h>
#include <stdio.h>
static uint64_t evaluate(unsigned id, uint64_t r0, uint64_t r1, uint64_t r2) {
    _Alignas(16) unsigned char area[64] = {0};
    switch (id) {
""" + cases + r"""
    default: __builtin_trap();
    }
}
int main(void) {
    unsigned id;
    uint64_t a, b, c;
    while (scanf("%u %" SCNu64 " %" SCNu64 " %" SCNu64, &id, &a, &b, &c) == 4) {
        if (setjmp(caught)) puts("trap");
        else printf("%" PRIu64 "\n", evaluate(id, a, b, c));
    }
    return 0;
}
"""
    # Recover from intentional traps without crashing the job or writing cores.
    return code.replace('__builtin_trap()', 'longjmp(caught, 1)')


class ScalarMidTests(unittest.TestCase):
    def test_invalid_records(self):
        for row in ('Unsupported Lanes', 'Bin Add 16 3 r0 r1', 'Move 3 i18446744073709551616',
                    'Move 3 r-1', 'Lea 3 -1 0 3 0', 'Pick 32 0 4 3 r1 r2',
                    'Switch 0 -1 1', 'Three Divide 2 3 0 1 2'):
            with self.subTest(record=row), self.assertRaises(ValueError):
                ops.emit(row.split())

    def test_words(self):
        rows = list(examples())
        programs = {}
        inputs = []
        for lines, _, *values in rows:
            index = programs.setdefault(lines, len(programs))
            inputs.append('{} {} {} {}\n'.format(index, *(values + [0] * (3 - len(values)))))
        with tempfile.TemporaryDirectory() as folder:
            src = Path(folder) / 'unit.c'
            exe = str(Path(folder) / 'unit')
            src.write_text(harness(programs))
            for level in ('-O0', '-O3'):
                cc = shlex.split(os.environ.get('CC', 'cc'))
                subprocess.run(cc + ['-std=gnu11', level, '-fno-fast-math', '-ffp-contract=off',
                                     str(src), '-lm', '-o', exe], check=True, timeout=120)
                output = subprocess.check_output([exe], input=''.join(inputs).encode(), timeout=30)
                words = output.decode().splitlines()
                self.assertEqual(len(rows), len(words))
                for (record, expected, *values), actual in zip(rows, words):
                    with self.subTest(level=level, record=record, inputs=values):
                        self.assertEqual(actual, 'trap' if expected is None else str(expected))
                print('Checked {} scalar cases at {}'.format(len(rows), level))


if __name__ == '__main__':
    unittest.main()
