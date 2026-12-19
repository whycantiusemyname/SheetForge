"""Conservative integer bounds. They justify removing checks, never adding assumptions."""

from ..ir import MAX_INT

INT_RANGE = (-MAX_INT, MAX_INT)


def union(a, b):
    return min(a[0], b[0]), max(a[1], b[1])


def limits(t):
    if t.kind == "Bool":
        return (0, 1)
    if t.kind == "Word":
        return (0, (1 << t.width) - 1)
    return INT_RANGE


def infer(op, dtype, operands):
    """Include every value possible on a non-faulting path."""
    lo, hi = operands[0]
    if len(operands) > 1:
        a, b = operands[1]
    if op == "add":
        return lo + a, hi + b
    if op == "sub":
        return lo - b, hi - a
    if op == "mul":
        values = (lo * a, lo * b, hi * a, hi * b)
        return min(values), max(values)
    if op == "min":
        return min(lo, a), min(hi, b)
    if op == "max":
        return max(lo, a), max(hi, b)
    if op == "abs":
        return 0, max(abs(lo), abs(hi))
    if op == "neg":
        return -hi, -lo
    if op == "cast":
        return max(lo, limits(dtype)[0]), min(hi, limits(dtype)[1])
    if op == "band":
        return 0, min(hi, b)
    if op in ("bor", "bxor"):
        return 0, (1 << max(hi, b).bit_length()) - 1
    if op == "shr" and a >= 0 and a < dtype.width:
        return 0, hi >> a
    if op == "shl" and 0 <= b < dtype.width:
        return 0, min(hi << b, (1 << dtype.width) - 1)
    if op == "mod" and a > 0:
        return 0, b - 1
    if op == "fdiv" and a > 0:
        return min(lo // a, lo // b), max(hi // a, hi // b)
    if op == "normalize":
        return 0, max(0, b - 1)
    return limits(dtype)
