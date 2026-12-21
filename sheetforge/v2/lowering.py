"""Symbolic values for static Excel. Every potentially partial operation carries a fault."""

from dataclasses import dataclass
from math import prod

from ..ir import MAX_INT
from .bounds import INT_RANGE, infer, limits, union
from .compute import Trap, compute
from .layout import (
    CHOOSE_LIMIT,
    FIRST_CALC,
    MAX_FORMULA,
    MAX_ROWS,
    MAX_WORK,
    BudgetExceeded,
    Row,
    TextValue,
    Unsupported,
    atom,
    symbolic,
)
from .model import BOOL, INT, Const
from .types import Array

INFIX = {
    "add": "+",
    "sub": "-",
    "mul": "*",
    "lt": "<",
    "gt": ">",
    "le": "<=",
    "ge": ">=",
    "eq": "=",
    "ne": "<>",
}
FUNCTIONS = {
    "min": "MIN",
    "max": "MAX",
    "abs": "ABS",
    "and": "AND",
    "or": "OR",
    "not": "NOT",
    "band": "_xlfn.BITAND",
    "bor": "_xlfn.BITOR",
    "bxor": "_xlfn.BITXOR",
}
EMPTY = '""'


def read(arg, env):
    if isinstance(arg, Const):
        if arg.type.kind == "Text":
            if any(not 32 <= ord(c) <= 126 for c in arg.value):
                raise Unsupported("Excel text constants must be printable ASCII.")
            return TextValue(arg.value, arg.type.width)
        return arg.value
    return env[arg] if type(arg) is str else arg


def error_if(test, code):
    return f'IF({test},"{code}","")'


def zeros(t):
    initial = TextValue("", t.width) if t.kind == "Text" else False if t.element == BOOL else 0
    return Array(t.shape, (initial,) * t.size) if t.shape else initial


@dataclass(slots=True)
class PendingArray:
    """A persistent write; materialize only at aggregate use or a control-flow join."""

    base: object
    index: object
    value: object
    depth: int

    @property
    def shape(self):
        return self.base.shape

    def offset(self, indices):
        return self.base.offset(indices)


class Lowering:
    def __init__(self):
        self.rows = []
        self.row_limit = MAX_ROWS
        self.state = EMPTY
        self.origin = ""
        self.work = 0
        self.work_limit = MAX_WORK
        self.intervals = {}
        self.text_sizes = {}
        self.bounded_tests = set()
        self.common = {}
        self.lookup_ranges = {}
        self.defer_writes = set()

    def bounds(self, value):
        if type(value) is str:
            return self.intervals.get(value, INT_RANGE)
        return int(value), int(value)

    def mark(self, ref, bounds):
        if type(ref) is str:
            self.intervals[ref] = bounds
        return ref

    def charge(self, n):
        self.work += n
        if self.work > self.work_limit:
            raise BudgetExceeded(f"Excel planning work exceeds {self.work_limit} at {self.origin}.")

    def append(self, op, value="", status=""):
        if len(self.rows) >= self.row_limit:
            raise BudgetExceeded(f"More than {self.row_limit} helper rows at {self.origin}.")
        if max(len(value), len(status)) > MAX_FORMULA:
            raise BudgetExceeded(f"Formula longer than {MAX_FORMULA} characters at {self.origin}.")
        self.rows.append(Row(op, value, status, self.origin))
        return FIRST_CALC + len(self.rows) - 1

    def cell(self, op, value, error="", *, integer=False):
        n = FIRST_CALC + len(self.rows)
        if integer:
            error = error_if(f"ABS(C{n})>{MAX_INT}", "INTEGER_RANGE")
        # Previous failures must not turn into native formula errors downstream.
        if self.state != EMPTY:
            value = f'IF({self.state}="",{value},0)'
            if error:
                error = f'IF({self.state}="",{error},{self.state})'
        if not error and value in self.common:
            return self.common[value]
        self.append(op, value, error)
        if error:
            self.state = f"D{n}"
        else:
            self.common[value] = f"C{n}"
        return f"C{n}"

    def input(self, region):
        t = region.port.type
        self.origin = region.port.name
        data = []
        for name in region.cells():
            a = f"Run!{name}"
            if t.kind == "Text":
                # Printable ASCII is the closed interval [79 - 47, 79 + 47].
                checks = [
                    f"IF(LEN({a})>={i},ABS(_xlfn.UNICODE(MID({a},{i},1))-79)<=47,TRUE())"
                    for i in range(1, t.width + 1)
                ]
                if t.width > 40:
                    checks = [
                        self.cell(
                            "ASCII check",
                            "IFERROR(AND(" + ",".join(checks[i : i + 16]) + "),FALSE())",
                        )
                        for i in range(0, len(checks), 16)
                    ]
                valid = (
                    f"IFERROR(AND(OR(ISTEXT({a}),ISBLANK({a})),LEN({a})<={t.width},"
                    + ",".join(checks)
                    + "),FALSE())"
                )
                val = f'IF(ISBLANK({a}),"",{a})'
                ref = self.cell(
                    "input", f'IF({valid},{val},"")', error_if(f"NOT({valid})", "INPUT_ERROR")
                )
                self.text_sizes[ref] = t.width
                return TextValue(ref, t.width, True)
            if t.kind == "Bool":
                valid = f"ISLOGICAL({a})"
            else:
                bounds = f"ABS({a})<={MAX_INT}" if t.kind == "Int" else f"{a}>=0,{a}<{1 << t.width}"
                valid = f"IFERROR(AND(ISNUMBER({a}),INT({a})={a},{bounds}),FALSE())"
            value = f"IF({valid},{a},0)"
            ref = self.cell("input", value, error_if(f"NOT({valid})", "INPUT_ERROR"))
            data.append(self.mark(ref, limits(t)))
        return Array(t.shape, tuple(data)) if t.shape else data[0]

    def merge_status(self, cond, left, right):
        if left == right:
            self.state = left
        else:
            row = self.append("join status", status=f"IF({cond},{left},{right})")
            self.state = f"D{row}"

    def materialize(self, value):
        if not isinstance(value, PendingArray):
            return value
        base = self.materialize(value.base)
        self.charge(len(base.data))
        data = tuple(
            self.cell("set", f"IF({atom(value.index)}={i},{atom(value.value)},{atom(old)})")
            for i, old in enumerate(base.data)
        )
        return Array(base.shape, data)

    def select(self, cond, yes, no):
        if type(cond) is bool:
            return yes if cond else no
        if yes is no:
            return yes
        yes, no = self.materialize(yes), self.materialize(no)
        if isinstance(yes, Array):
            self.charge(len(yes.data))
            data = tuple(self.select(cond, x, y) for x, y in zip(yes.data, no.data, strict=True))
            return Array(yes.shape, data)
        if type(yes) is type(no) and yes == no:
            return yes
        result = self.cell("select", f"IF({cond},{atom(yes)},{atom(no)})")
        if isinstance(yes, TextValue) and isinstance(no, TextValue):
            return TextValue(result, max(yes.capacity, no.capacity), True)
        return self.mark(result, union(self.bounds(yes), self.bounds(no)))

    def offset(self, arr, indices):
        if all(type(i) is int for i in indices):
            return arr.offset(indices)
        shape = arr.shape
        tests = []
        terms = []
        for axis, (i, n) in enumerate(zip(indices, shape, strict=True)):
            ix = atom(i)
            tests.extend((f"{ix}<0", f"{ix}>={n}"))
            terms.append(f"{ix}*{prod(shape[axis + 1 :])}")
        invalid = f"OR({','.join(tests)})"
        return self.cell(
            "offset", f"IF({invalid},0,{'+'.join(terms)})", error_if(invalid, "INDEX_ERROR")
        )

    def lookup_range(self, arr):
        """Reuse a validated input column, or materialize one immutable snapshot."""
        cached = self.lookup_ranges.get(id(arr))
        if cached is not None:
            return cached[1]
        self.charge(len(arr.data))
        first = arr.data[0]
        start = int(first[1:]) if isinstance(first, str) else 0
        if not start or not all(v == f"C{start + i}" for i, v in enumerate(arr.data)):
            start = FIRST_CALC + len(self.rows)
            # Do not deduplicate these rows. INDEX requires a contiguous range.
            for v in arr.data:
                self.append("lookup", value=atom(v))
        area = f"C{start}:C{start + len(arr.data) - 1}"
        # Retain the snapshot as well as its identity. Numeric and Boolean
        # snapshots can compare equal in Python but differ in Excel.
        self.lookup_ranges[id(arr)] = (arr, area)
        return area

    def get_flat(self, arr, ix, dtype):
        if isinstance(arr, PendingArray):
            if type(ix) is int and type(arr.index) is int:
                return arr.value if ix == arr.index else self.get_flat(arr.base, ix, dtype)
            old = self.get_flat(arr.base, ix, dtype)
            return self.mark(
                self.cell(
                    "read after write",
                    f"IF({atom(ix)}={atom(arr.index)},{atom(arr.value)},{atom(old)})",
                ),
                limits(dtype),
            )
        if type(ix) is int:
            return arr.data[ix]
        if len(arr.data) > CHOOSE_LIMIT:
            formula = f"INDEX({self.lookup_range(arr)},{ix}+1)"
        else:
            formula = f"CHOOSE({ix}+1,{','.join(map(atom, arr.data))})"
        return self.mark(self.cell("get", formula), limits(dtype))

    def array_op(self, op, args, dtype, *, defer=False):
        arr = args[0]
        write = op == "set"
        ix = self.offset(arr, args[1:-1] if write else args[1:])
        if not write:
            return self.get_flat(arr, ix, dtype)
        if isinstance(arr, PendingArray) and arr.depth >= 8:
            arr = self.materialize(arr)
        if type(ix) is int and isinstance(arr, Array):
            return Array(arr.shape, arr.data[:ix] + (args[-1],) + arr.data[ix + 1 :])
        if defer:
            return PendingArray(
                arr, ix, args[-1], arr.depth + 1 if isinstance(arr, PendingArray) else 1
            )
        arr = self.materialize(arr)
        data = tuple(
            self.mark(self.cell("set", f"IF({ix}={k},{atom(args[-1])},{atom(old)})"), limits(dtype))
            for k, old in enumerate(arr.data)
        )
        return Array(arr.shape, data)

    def scalar(self, inst, args):
        op, t = inst.op, inst.results[0].type
        if op in ("eq", "ne") and isinstance(args[0], TextValue):
            test = f"EXACT({atom(args[0])},{atom(args[1])})"
            return self.mark(self.cell(op, test if op == "eq" else f"NOT({test})"), (0, 1))
        if op == "length":
            value = args[0]
            if not isinstance(value, TextValue):
                raise Unsupported("Expected a typed scalar text value.")
            return self.mark(self.cell(op, f"LEN({atom(value)})"), (0, value.capacity))
        if op == "codepoint":
            value, index = args
            if not isinstance(value, TextValue):
                raise Unsupported("Expected a typed scalar text value.")
            ref, ix = atom(value), atom(index)
            bad = f"OR({ix}<0,{ix}>=LEN({ref}))"
            val = f"IF({bad},0,_xlfn.UNICODE(MID({ref},{ix}+1,1)))"
            return self.mark(self.cell(op, val, error_if(bad, "INDEX_ERROR")), (0, 127))
        ranges = [self.bounds(a) for a in args]
        lower, upper = infer(op, t, ranges)
        if op == "lt" and type(args[0]) is int and ranges[1][1] <= 256:
            if args[0] >= ranges[1][1]:
                return False
            if args[0] < ranges[1][0]:
                return True
            result = self.cell(op, f"{atom(args[0])}<{atom(args[1])}")
            self.bounded_tests.add(result)
            return self.mark(result, (0, 1))
        if op == "cast" and limits(t)[0] <= ranges[0][0] and ranges[0][1] <= limits(t)[1]:
            return args[0]
        if op == "normalize" and 0 <= ranges[0][0] and ranges[0][1] < ranges[1][0]:
            return args[0]
        safe = lower >= limits(t)[0] and upper <= limits(t)[1]
        if not safe or lower > upper:
            lower, upper = limits(t)
        ref = self.formula(inst, args, safe)
        return self.mark(ref, (lower, upper))

    def formula(self, inst, args, safe):
        op, t = inst.op, inst.results[0].type
        terms = [atom(a) for a in args]
        a = terms[0]
        b = terms[1] if len(terms) > 1 else None
        if op in INFIX:
            return self.cell(op, f"{a}{INFIX[op]}{b}", integer=t == INT and not safe)
        if op in FUNCTIONS:
            return self.cell(op, f"{FUNCTIONS[op]}({','.join(terms)})")
        if op == "neg":
            return self.cell(op, f"-({a})")
        if op in ("mod", "fdiv"):
            div = f"INT({a}/{b})"
            value = div if op == "fdiv" else f"{a}-{div}*{b}"
            if type(args[1]) is int and args[1] != 0:
                return self.cell(op, value)
            return self.cell(op, f"IF({b}=0,0,{value})", error_if(f"{b}=0", "ZERO_DIVISION"))
        if op == "require":
            return self.cell(op, a, error_if(f"NOT({a})", "ASSERTION_FAILED"))
        if op == "normalize":
            return self.cell(
                op, f"IF({a}<0,{a}+{b},{a})", error_if(f"OR({a}<-({b}),{a}>={b})", "INDEX_ERROR")
            )
        if op == "cast":
            if t == INT:
                return self.cell(op, a, integer=True)
            return self.cell(op, a, error_if(f"OR({a}<0,{a}>={1 << t.width})", "WORD_RANGE"))
        if op == "truncate":
            return self.cell(op, f"MOD({a},{1 << t.width})")
        if op == "bnot":
            return self.cell(op, f"{(1 << t.width) - 1}-{a}")
        if op in ("shl", "shr"):
            bad = f"OR({b}<0,{b}>={t.width})"
            formula = f"MOD({a},2^({t.width}-{b}))*2^{b}" if op == "shl" else f"INT({a}/(2^{b}))"
            return self.cell(op, f"IF({bad},0,{formula})", error_if(bad, "SHIFT_RANGE"))
        raise Unsupported(f"Static Excel cannot lower {op} at {self.origin}.")

    def operation(self, inst, args):
        op = inst.op
        t = inst.results[0].type
        self.charge(t.size + len(args))
        if (t.kind == "Text" and (t.shape or t.width > 128)) or op in (
            "encode_ascii",
            "decode_ascii",
        ):
            raise Unsupported(
                f"Excel supports scalar text capacity up to 128; {op} is outside this text target at {self.origin}."
            )
        try:
            if op in ("get", "set"):
                return self.array_op(op, args, t, defer=id(inst) in self.defer_writes)
            if op == "select":
                return self.select(*args)
            if op == "text_capacity":
                return TextValue(args[0].value, t.width, args[0].reference)
            if op == "text_concat":
                return TextValue(self.cell(op, f"{atom(args[0])}&{atom(args[1])}"), t.width, True)
            if op == "character":
                value = atom(args[0])
                bad = f"OR({value}<32,{value}>126)"
                ref = self.cell(
                    op, f'IF({bad},"",_xlfn.UNICHAR({value}))', error_if(bad, "ENCODING_ERROR")
                )
                return TextValue(ref, 1, True)
            if op == "slice" and symbolic(args[-1]):
                raise Unsupported(f"Static Excel needs a fixed slice start at {self.origin}.")
            # These operations only rearrange references or read declared extents.
            if op in ("fill", "pack", "extent", "slice", "concat", "transpose", "reshape"):
                return compute(inst, tuple(self.materialize(a) for a in args))[0]
            if not any(symbolic(a) for a in args):
                values = tuple(a.value if isinstance(a, TextValue) else a for a in args)
                value = compute(inst, values)[0]
                return TextValue(value, t.width) if t.kind == "Text" else value
            return self.scalar(inst, args)
        except (Trap, IndexError) as exc:
            code = exc.code if isinstance(exc, Trap) else "INDEX_ERROR"
            self.cell(op, "0", f'"{code}"')
            return zeros(t)
