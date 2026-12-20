# SPDX-License-Identifier: Apache-2.0
"""Recognize the unsigned 64-bit conversion that Arm can lower to UCVTF.

Write x = hi * 2**32 + lo. The two lane picks build the exact doubles
2**52 + lo and 2**84 + hi * 2**32. Subtracting 2**84 + 2**52 from the
second is exact by Sterbenz's lemma. Adding the first then rounds x once,
just like a uint64_t to double cast with the target's default nearest-even
rounding. Exact cancellation at x = 0 produces positive zero.
"""

if __package__:
    from . import ops
else:
    import ops


def _conversion(rows):
    if tuple(map(len, rows)) != (3, 3, 7, 7, 3, 6, 6):
        return None
    magic, copy, low, high, bias, sub, add = rows
    # Validate every register, including the original operand. No alias can
    # change the source or one of the intermediate values before its last use.
    ids = (copy[2][1:], magic[1], copy[1], low[4], high[4], bias[1], sub[3], add[3])
    try:
        src, m, x, lo, hi, b, diff, dst = map(ops.reg, ids)
    except ValueError:
        return None
    if len(set(ids)) != len(ids):
        return None
    if rows != [
        ['Move', magic[1], 'i4985484788626358272'],
        ['Move', copy[1], src],
        ['Pick', '32', '0', '2', low[4], x, m],
        ['Pick', '32', '1', '3', high[4], x, m],
        ['Move', bias[1], 'i4985484787500187648'],
        ['FloatBin', 'Sub', '64', sub[3], hi[1:], b[1:]],
        ['FloatBin', 'Add', '64', add[3], lo[1:], diff[1:]],
    ]:
        return None
    return f'{dst} = mid_bits64((double){src});'


def replacements(code):
    """Return overrides for final additions only. Keep all other uses intact."""
    changes = {}
    for i, row in enumerate(code):
        if i >= 6 and row[:3] == ['FloatBin', 'Add', '64']:
            # Exact adjacency excludes branch targets and intervening writes.
            change = _conversion(code[i-6:i+1])
            if change is not None:
                changes[i] = change
    return changes
