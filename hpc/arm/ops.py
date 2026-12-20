# SPDX-License-Identifier: Apache-2.0
"""Lower the scalar Rattle Mid dump to GNU C11.

Mid registers hold bits, including when their current value is a pointer or
float. Narrow results are zero-extended. Use the default nearest-even rounding
mode, -ffp-contract=off, no fast-math, and link libm. The caller supplies the
registers, 16-byte-aligned area, labels, symbols, call ABI and return handling.
See compiler/backend/codegen/optimizing/ir/mid/specs/{Meaning,Ops,Floats}.antt.
"""

HEADER = r"""
#include <stdint.h>
#include <stddef.h>
#include <limits.h>
#include <float.h>
#include <math.h>
#include <string.h>

#if __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__ || defined(__FAST_MATH__)
#error "Mid requires little-endian words and strict floating point"
#endif
_Static_assert(CHAR_BIT == 8 && sizeof(uintptr_t) == 8 && sizeof(size_t) == 8 &&
               sizeof(unsigned long long) == 8 && ((int64_t)-2 >> 1) == -1,
               "Expected a 64-bit target with arithmetic signed shifts");
_Static_assert(sizeof(float) == 4 && FLT_RADIX == 2 && FLT_MANT_DIG == 24 &&
               sizeof(double) == 8 && DBL_MANT_DIG == 53, "Expected binary32 and binary64");

static inline float mid_f32(uint64_t bits) {
    float x;
    __builtin_memcpy(&x, &bits, sizeof x);
    return x;
}
static inline double mid_f64(uint64_t bits) {
    double x;
    __builtin_memcpy(&x, &bits, sizeof x);
    return x;
}
static inline uint64_t mid_bits32(float x) {
    uint32_t bits;
    __builtin_memcpy(&bits, &x, sizeof x);
    return bits;
}
static inline uint64_t mid_bits64(double x) {
    uint64_t bits;
    __builtin_memcpy(&bits, &x, sizeof x);
    return bits;
}

// Zero-initializing the high bytes implements Mid's narrow loads. The
// addresses can be unaligned, and the caller may pass overlapping buffers.
static inline uint64_t mid_load(uint64_t addr, size_t bytes) {
    uint64_t value = 0;
    __builtin_memcpy(&value, (const void *)(uintptr_t)addr, bytes);
    return value;
}
static inline void mid_store(uint64_t addr, uint64_t value, size_t bytes) {
    __builtin_memcpy((void *)(uintptr_t)addr, &value, bytes);
}
static inline void mid_copy(uint64_t dst, uint64_t src, uint64_t bytes) {
    if (bytes) __builtin_memmove((void *)(uintptr_t)dst, (const void *)(uintptr_t)src, bytes);
}

// Avoid C's undefined float-to-integer casts outside the signed range.
// Choose the x86 indefinite integer for NaN and positive overflow, both
// implementation choices in Mid. Negative overflow gives the signed minimum.
static inline uint64_t mid_i32(double x) {
    return (uint32_t)(x >= -0x1p31 && x < 0x1p31 ? (int32_t)x : INT32_MIN);
}
static inline uint64_t mid_i64(double x) {
    return (uint64_t)(x >= -0x1p63 && x < 0x1p63 ? (int64_t)x : INT64_MIN);
}

static inline uint64_t mid_div(uint64_t x, uint64_t y, int width, int sign, int rem) {
    if (!y) __builtin_trap();
    if (!sign) return rem ? x % y : x / y;
    int64_t a = width == 32 ? (int32_t)x : (int64_t)x;
    int64_t b = width == 32 ? (int32_t)y : (int64_t)y;
    if (b == -1 && a == (width == 32 ? INT32_MIN : INT64_MIN)) __builtin_trap();
    return (uint64_t)(rem ? a % b : a / b);
}

static inline uint64_t mid_permute_bits(uint64_t x, uint64_t mask, int deposit) {
    uint64_t out = 0, next = 1;
    while (mask) {
        uint64_t bit = mask & -mask;
        if (x & (deposit ? next : bit)) out |= deposit ? bit : next;
        next <<= 1;
        mask &= mask - 1;
    }
    return out;
}
"""


def _number(text, low=0, high=(1 << 64) - 1):
    value = int(text, 10)
    if text != str(value) or not low <= value <= high:
        raise ValueError('invalid Mid number ' + text)
    return value


def reg(text):
    return 'r' + str(_number(text, 0, (1 << 32) - 1))


def _label(text):
    return 'b' + str(_number(text, 0, (1 << 32) - 1))


def _literal(text):
    return 'UINT64_C({})'.format(_number(text))


def operand(text):
    if text.startswith('r'):
        return reg(text[1:])
    if text.startswith('i'):
        return _literal(text[1:])
    raise ValueError('invalid Mid operand ' + text)


def _width(text, narrow=False):
    if text not in (('8', '16', '32', '64') if narrow else ('32', '64')):
        raise ValueError('invalid Mid width ' + text)
    return int(text)


def _cast(width, value, signed=False):
    kind = 'int' if signed else 'uint'
    return f'(({kind}{width}_t)({value}))'


def _addr(fields):
    base, index, scale, disp = fields
    expr = '(uint64_t)(uintptr_t)area' if base == '-1' else reg(base)
    if scale not in ('1', '2', '4', '8'):
        raise ValueError('invalid address scale ' + scale)
    if index != '-1':
        expr += f' + {reg(index)} * {scale}'
    delta = _number(disp, -(1 << 31), (1 << 31) - 1)
    if delta:
        expr += ' {} UINT64_C({})'.format('+' if delta > 0 else '-', abs(delta))
    return '(' + expr + ')'


def _test(fields):
    kind, cond, width, lhs, rhs = fields
    if kind == 'Int':
        w = _width(width, narrow=True)
        sign = cond.startswith('S')
        a, b = (_cast(w, operand(v), sign) for v in (lhs, rhs))
        op = {'Eq': '==', 'Ne': '!=', 'Ult': '<', 'Ule': '<=', 'Ugt': '>', 'Uge': '>=',
              'Slt': '<', 'Sle': '<=', 'Sgt': '>', 'Sge': '>='}[cond]
    elif kind == 'Float':
        w = _width(width)
        a, b = (f'mid_f{w}({reg(v)})' for v in (lhs, rhs))
        op = {'Eq': '==', 'Ne': '!=', 'Lt': '<', 'Le': '<='}[cond]
    else:
        raise ValueError('unsupported Mid test ' + kind)
    return f'({a} {op} {b})'


def _binary(kind, fields):
    op, width, dst, lhs, rhs = fields
    w = _width(width)
    x, y = (_cast(w, operand(v)) for v in (lhs, rhs))
    simple = {'Add': '+', 'Sub': '-', 'Mul': '*', 'And': '&', 'Or': '|', 'Xor': '^'}
    if kind == 'Div':
        if op not in ('Div', 'Rem', 'SignedDiv', 'SignedRem'):
            raise ValueError(op)
        sign, rem = int(op.startswith('Signed')), int(op.endswith('Rem'))
        expr = f'mid_div({x}, {y}, {w}, {sign}, {rem})'
    elif op in simple:
        expr = f'{x} {simple[op]} {y}'
    elif op in ('MulHigh', 'MulHighSigned'):
        if op == 'MulHighSigned':
            x, y = _cast(w, x, True), _cast(w, y, True)
            expr = f'(__uint128_t)((__int128){x} * {y}) >> {w}'
        else:
            expr = f'(__uint128_t){x} * {y} >> {w}'
    elif op in ('Shl', 'Shr', 'Sar', 'Rol'):
        count = f'({y} & {w - 1})'
        if op == 'Rol':
            expr = f'({x} << {count}) | ({x} >> ((-{y}) & {w - 1}))'
        else:
            if op == 'Sar':
                x = _cast(w, x, True)
            expr = '{} {} {}'.format(x, '<<' if op == 'Shl' else '>>', count)
    elif op in ('Deposit', 'Extract'):
        expr = f'mid_permute_bits({x}, {y}, {int(op == "Deposit")})'
    else:
        raise ValueError(op)
    return f'{reg(dst)} = {_cast(w, expr)};'


def _unary(fields):
    op, width, dst, src = fields
    w = _width(width)
    x = _cast(w, reg(src))
    expr = {
        'Not': f'~{x}',
        'LeadingZeros': f'{x} ? __builtin_clzll({x}) - {64 - w} : {w}',
        'TrailingZeros': f'{x} ? __builtin_ctzll({x}) : {w}',
        'CountOnes': f'__builtin_popcountll({x})',
        'Reciprocal': f'UINT{w}_MAX / ({x} ? {x} : 1)',
        'SwapBytes': f'__builtin_bswap{w}({x})',
        'Prefetch': x,  # Mid defines this as the identity with a performance hint.
    }[op]
    return f'{reg(dst)} = {_cast(w, expr)};'


def _fits(width, source):
    if width == 64:
        return ''
    return f'if ({source} > UINT{width}_MAX) {{ __builtin_trap(); }} '


def _floating(fields):
    op, width, dst, lhs, rhs = fields
    w = _width(width)
    x, y = (f'mid_f{w}({reg(r)})' for r in (lhs, rhs))
    binary = {'Add': '+', 'Sub': '-', 'Mul': '*', 'Div': '/'}
    if op in binary:
        expr = f'{x} {binary[op]} {y}'
    else:
        name = {'Sqrt': 'sqrt', 'Trunc': 'trunc', 'Floor': 'floor', 'Ceil': 'ceil',
                'Round': 'round', 'RoundEven': 'nearbyint'}[op]
        expr = name + ('f' if w == 32 else '') + f'({y})'
    # FloatBin requires the first register to fit, and truncates the second.
    return _fits(w, reg(lhs)) + f'{reg(dst)} = mid_bits{w}({expr});'


def _three(fields):
    op, parameter, dst, a, b, c = fields
    d, x, y, z = map(reg, (dst, a, b, c))
    if op == 'Fma':
        w = _width(parameter)
        args = ', '.join(f'mid_f{w}({s})' for s in (x, y, z))
        name = 'fmaf' if w == 32 else 'fma'
        return _fits(w, z) + f'{d} = mid_bits{w}({name}({args}));'
    flag = _number(parameter, 0, 1)
    if op == 'Divide':
        symbol = '%' if flag else '/'
        return (f'if ({x} >= {z}) {{ __builtin_trap(); }} '
                f'{d} = (uint64_t)((((__uint128_t){x} << 64) | {y}) {symbol} {z});')
    if op not in ('Sum', 'Carry'):
        raise ValueError(op)
    second = f'((__uint128_t){y} + ({z} & 1))'
    if op == 'Carry':
        expr = f'{x} < {second}' if flag else f'({x} + {second}) >> 64'
    else:
        expr = '{} {} {}'.format(x, '-' if flag else '+', second)
    return f'{d} = (uint64_t)({expr});'


def _emit(kind, args):
    if kind == 'Nop' and not args:
        return ';'
    if kind == 'Havoc':
        dst, = args
        return f'{reg(dst)} = 0;'  # Mid permits any value.
    if kind == 'Move':
        dst, src = args
        return f'{reg(dst)} = {operand(src)};'
    if kind == 'Pick':
        width, low, high, dst, lhs, rhs = args
        if width != '32':
            raise ValueError('only 32-bit lane picks are supported')
        a, b = operand(lhs), operand(rhs)
        lanes = [a, f'({a} >> 32)', b, f'({b} >> 32)']
        lo, hi = (lanes[_number(index, 0, 3)] for index in (low, high))
        return f'{reg(dst)} = (uint32_t){lo} | ({hi} << 32);'
    if kind in ('Bin', 'Div'):
        return _binary(kind, args)
    if kind == 'Un':
        return _unary(args)
    if kind in ('Zext', 'AssumeFits'):
        width, dst, src = args
        w = _width(width, narrow=True)
        x = reg(src)
        check = _fits(w, x) if kind == 'AssumeFits' else ''
        return f'{check}{reg(dst)} = {_cast(w, x)};'
    if kind == 'AssumeIs':
        dst, src, bits = args
        return (f'if ({reg(src)} != {_literal(bits)}) {{ __builtin_trap(); }} '
                f'{reg(dst)} = {reg(src)};')
    if kind == 'Sext':
        source, target, dst, src = args
        a, b = _width(source, narrow=True), _width(target)
        if a > b:
            raise ValueError('narrowing sign extension')
        return f'{reg(dst)} = {_cast(b, _cast(a, reg(src), True))};'
    if kind == 'Set':
        dst, *test = args
        return f'{reg(dst)} = {_test(test)};'
    if kind == 'Select':
        dst, yes, no, *test = args
        return f'{reg(dst)} = {_test(test)} ? {operand(yes)} : {operand(no)};'
    if kind == 'Lea':
        dst, *addr = args
        return f'{reg(dst)} = {_addr(addr)};'
    if kind == 'Load':
        width, dst, *addr = args
        return f'{reg(dst)} = mid_load({_addr(addr)}, {_width(width, True) // 8});'
    if kind == 'Store':
        width, *addr, src = args
        return f'mid_store({_addr(addr)}, {operand(src)}, {_width(width, True) // 8});'
    if kind == 'Copy':
        *addresses, length = args
        return f'mid_copy({_addr(addresses[:4])}, {_addr(addresses[4:])}, {_literal(length)});'
    if kind == 'Bulk':
        dst, src, length = map(reg, args)
        return f'mid_copy({dst}, {src}, {length});'
    if kind == 'FloatBin':
        return _floating(args)
    if kind == 'FloatNeg':
        width, dst, src = args
        w = _width(width)
        return _fits(w, reg(src)) + f'{reg(dst)} = {reg(src)} ^ (UINT64_C(1) << {w - 1});'
    if kind in ('IntToFloat', 'FloatToInt'):
        fw, sw, dst, src = args
        f, s = _width(fw), _width(sw)
        if kind == 'IntToFloat':
            return f'{reg(dst)} = mid_bits{f}({_cast(s, reg(src), True)});'
        return f'{reg(dst)} = mid_i{s}(mid_f{f}({reg(src)}));'
    if kind == 'FloatToFloat':
        target, dst, src = args
        w = _width(target)
        source = 32 if w == 64 else 64
        return f'{reg(dst)} = mid_bits{w}(mid_f{source}({reg(src)}));'
    if kind == 'Three':
        return _three(args)
    if kind == 'Jump':
        label, = args
        return f'goto {_label(label)};'
    if kind == 'Branch':
        yes, no, *test = args
        return f'if {_test(test)} goto {_label(yes)}; else goto {_label(no)};'
    if kind == 'Switch':
        on, default, *cases = args
        if len(cases) % 2:
            raise ValueError('incomplete switch case')
        lines = [f'switch ({reg(on)}) {{']
        seen = set()
        for key, label in zip(cases[::2], cases[1::2]):
            value, target = _literal(key), _label(label)
            if value not in seen:  # Mid dispatches the first matching key.
                lines.append(f'case {value}: goto {target};')
                seen.add(value)
        fallback = '__builtin_trap()' if default == '-1' else 'goto ' + _label(default)
        lines.append('default: ' + fallback + '; }')
        return ' '.join(lines)
    if kind == 'Stuck' and not args:
        return '__builtin_trap();'
    raise ValueError('unsupported instruction ' + kind)


def emit(tokens):
    """Emit one complete C statement or raise ValueError on an unsupported record."""
    try:
        kind, *args = tokens
        return _emit(kind, args)
    except (KeyError, ValueError) as exc:
        raise ValueError('invalid or unsupported Mid instruction: ' + ' '.join(tokens)) from exc
