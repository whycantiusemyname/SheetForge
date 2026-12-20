"""Primitive evaluation. Every array result has value semantics."""

import operator
from math import prod

from .model import Instruction
from .types import Array, valid_scalar

BINARY = {
    "add": operator.add,
    "sub": operator.sub,
    "mul": operator.mul,
    "fdiv": operator.floordiv,
    "mod": operator.mod,
    "min": min,
    "max": max,
    "eq": operator.eq,
    "ne": operator.ne,
    "lt": operator.lt,
    "le": operator.le,
    "gt": operator.gt,
    "ge": operator.ge,
    "and": operator.and_,
    "or": operator.or_,
    "band": operator.and_,
    "bor": operator.or_,
    "bxor": operator.xor,
}
UNARY = {"neg": operator.neg, "abs": abs, "not": operator.not_, "length": len}


class Trap(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def _slice(value, axis, start, dest):
    source = value.shape
    n = dest[axis]
    if start < 0 or start + n > source[axis]:
        raise IndexError(f"Slice [{start}, {start + n}) exceeds axis {axis}.")
    unit = prod(source[axis + 1 :])
    width = unit * source[axis]
    data = []
    for offset in range(start * unit, len(value.data), width):
        data.extend(value.data[offset : offset + n * unit])
    return Array(dest, tuple(data))


def _concat(left, axis, right, dest):
    outer = prod(dest[:axis])
    a, b = len(left.data) // outer, len(right.data) // outer
    data = []
    for i in range(outer):
        data.extend(left.data[i * a : (i + 1) * a])
        data.extend(right.data[i * b : (i + 1) * b])
    return Array(dest, tuple(data))


def compute(inst: Instruction, args: tuple):
    """Return a tuple for both single and multiple results. Inputs are verified."""
    op = inst.op
    t = inst.results[0].type
    a = args[0]
    if op in BINARY:
        if op in ("fdiv", "mod") and args[1] == 0:
            raise Trap("ZERO_DIVISION", "The divisor is zero.")
        result = BINARY[op](*args)
    elif op in UNARY:
        result = UNARY[op](a)
    elif op == "text_concat":
        result = a + args[1]
    elif op == "character":
        if not 32 <= a <= 126:
            raise Trap("ENCODING_ERROR", "chr requires a printable ASCII code in [32, 126].")
        result = chr(a)
    elif op == "select":
        result = args[1] if a else args[2]
    elif op == "require":
        if not a:
            raise Trap("ASSERTION_FAILED", "A program precondition failed.")
        result = a
    elif op in ("cast", "text_capacity"):
        result = a
    elif op == "truncate":
        result = a & ((1 << t.width) - 1)
    elif op == "bnot":
        result = a ^ ((1 << t.width) - 1)
    elif op in ("shl", "shr"):
        n = args[1]
        if not 0 <= n < t.width:
            raise Trap("SHIFT_RANGE", f"Shift {n} outside [0, {t.width}).")
        result = (a << n) & ((1 << t.width) - 1) if op == "shl" else a >> n
    elif op == "fill":
        result = Array(t.shape, (a,) * t.size)
    elif op == "pack":
        result = Array(t.shape, args)
    elif op == "get":
        result = a.data[a.offset(args[1:])]
    elif op == "set":
        result = a.updated(args[1:-1], args[-1])
    elif op == "extent":
        result = a.shape[args[1]]
    elif op == "normalize":
        index, extent = args
        if not -extent <= index < extent:
            raise IndexError(f"Index {index} is invalid for extent {extent}.")
        result = index + extent if index < 0 else index
    elif op == "reshape":
        result = Array(t.shape, a.data)
    elif op == "transpose":
        rows, cols = a.shape
        result = Array(
            t.shape, tuple(a.data[r * cols + c] for c in range(cols) for r in range(rows))
        )
    elif op == "slice":
        result = _slice(*args, t.shape)
    elif op == "concat":
        result = _concat(*args, t.shape)
    elif op == "codepoint":
        if not 0 <= args[1] < len(a):
            raise IndexError(f"Text index {args[1]} outside [0, {len(a)}).")
        result = ord(a[args[1]])
    elif op == "encode_ascii":
        if not a.isascii():
            raise Trap("ENCODING_ERROR", "Text contains a non-ASCII character.")
        return Array(t.shape, tuple(a.encode("ascii")) + (0,) * (t.size - len(a))), len(a)
    elif op == "decode_ascii":
        n = args[1]
        if not 0 <= n <= len(a.data):
            raise IndexError("The requested length exceeds the byte vector.")
        if any(x > 127 for x in a.data[:n]):
            raise Trap("ENCODING_ERROR", "Invalid ASCII byte.")
        result = bytes(a.data[:n]).decode("ascii")
    else:
        raise AssertionError(f"Verified instruction has no implementation: {op}")
    if not t.shape and not valid_scalar(t, result):
        code = "WORD_RANGE" if t.kind == "Word" else "INTEGER_RANGE"
        raise Trap(code, f"Value {result} does not fit {t}.")
    return (result,)
