"""Lower expressions in Python evaluation order. No user code is imported or run."""

import ast

from ..ir import MAX_INT, ForgeError
from .builder import Ref, literal
from .model import BOOL, INT, Const, array, text, word
from .pylist import ListExpressions
from .pyparse import fail, here
from .types import valid_type
from .verify import MAX_ARGUMENTS

ARITHMETIC = {ast.Add: "add", ast.Sub: "sub", ast.Mult: "mul", ast.FloorDiv: "fdiv", ast.Mod: "mod"}
BITS = {ast.BitAnd: "band", ast.BitOr: "bor", ast.BitXor: "bxor"}
COMPARE = {ast.Lt: "lt", ast.LtE: "le", ast.Gt: "gt", ast.GtE: "ge", ast.Eq: "eq", ast.NotEq: "ne"}
WIDE = word(32)


def fixed(node):
    if isinstance(node, ast.Constant) and type(node.value) is int:
        if not -MAX_INT <= node.value <= MAX_INT:
            fail(node, "Literal integer is outside the supported Int domain.")
        return node.value
    if (
        isinstance(node, ast.UnaryOp)
        and isinstance(node.op, ast.USub)
        and isinstance(node.operand, ast.Constant)
        and type(node.operand.value) is int
    ):
        return -fixed(node.operand)
    fail(node, "Expected a literal integer.")


def range_args(node):
    if not (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "range"
        and not node.keywords
        and 1 <= len(node.args) <= 3
    ):
        fail(node, "Expected range(stop) or range(start, stop[, constant_step]).")
    return node.args


class Expressions(ListExpressions):
    def __init__(self, graph, functions):
        self.g = graph
        self.functions = functions
        self.locals = {}
        self.bounded = {}

    def op(self, node, op, dtype, *args):
        return self.g.emit(here(node), op, dtype, *args)

    def lookup(self, node):
        if not isinstance(node, ast.Name) or node.id not in self.locals:
            fail(node, "Expected a previously assigned local or argument.")
        return self.locals[node.id]

    def truth(self, node, value):
        if value.type == BOOL:
            return value
        if value.type == INT:
            return self.op(node, "ne", BOOL, value, literal(0))
        fail(node, "Use a Bool or an Int as a condition.")

    def index(self, node):
        """Resolve nested subscripts one axis at a time, including negative indices."""
        indices = []
        while isinstance(node, ast.Subscript):
            indices.append(node.slice)
            node = node.value
        owner = self.lookup(node)
        if node.id in self.bounded:
            if len(indices) != 1 or isinstance(indices[0], ast.Slice):
                fail(node, "Access a bounded list by one live index.")
            # Evaluate the index expression once. Its physical position depends
            # on the live length at each read or write, even within one +=.
            return node.id, owner, (self.expr(indices[0]),)
        if len(indices) != len(owner.type.shape):
            fail(node, "Index all array dimensions. Partial row aliases are unsupported.")
        offsets = []
        for ix, n in zip(reversed(indices), owner.type.shape, strict=True):
            value = self.expr(ix)
            offsets.append(self.op(ix, "normalize", INT, value, literal(n)))
        return node.id, owner, tuple(offsets)

    def coordinates(self, node, access):
        name, _, indices = access
        if name in self.bounded:
            return (self.op(node, "normalize", INT, indices[0], self.bounded[name]),)
        return indices

    def read_element(self, node, access):
        owner = access[1]
        return self.op(node, "get", owner.type.element, owner, *self.coordinates(node, access))

    def scalar_list(self, node):
        """Flatten rectangular literal rows only. Never duplicate a mutable row."""
        if not isinstance(node, ast.List):
            ref = self.expr(node)
            if ref.type.shape:
                fail(node, "A list of existing mutable rows would create aliases.")
            return (), [ref]
        if not node.elts:
            fail(node, "An array dimension must be positive.")
        rows = [self.scalar_list(e) for e in node.elts]
        inner = rows[0][0]
        if any(shape != inner for shape, _ in rows):
            fail(node, "Use a rectangular list literal.")
        return (len(rows), *inner), [v for _, items in rows for v in items]

    def fill(self, node):
        shape = []
        inner = node
        while isinstance(inner, ast.ListComp):
            if len(inner.generators) != 1:
                fail(inner, "Use one range per comprehension level.")
            gen = inner.generators[0]
            args = range_args(gen.iter)
            if (
                gen.ifs
                or gen.is_async
                or not isinstance(gen.target, ast.Name)
                or len(args) != 1
                or any(
                    isinstance(n, ast.Name) and n.id == gen.target.id for n in ast.walk(inner.elt)
                )
            ):
                fail(inner, "Use independent equal rows with a fixed range and unused iterator.")
            shape.append(fixed(args[0]))
            inner = inner.elt
        repeats = 1
        if (
            isinstance(inner, ast.BinOp)
            and isinstance(inner.op, ast.Mult)
            and isinstance(inner.left, ast.List)
            and len(inner.left.elts) == 1
        ):
            repeats = fixed(inner.right)
            shape.append(repeats)
            inner = inner.left.elts[0]
        if isinstance(inner, (ast.List, ast.ListComp)):
            fail(
                inner, "Repeated mutable rows alias. Use [[value] * width for _ in range(height)]."
            )
        first = self.expr(inner)
        dtype = array(first.type, *shape)
        if first.type.shape or not valid_type(dtype):
            fail(node, "Use a scalar initializer and valid positive array dimensions.")
        # A repeated scalar is evaluated once, a comprehension once per iteration.
        # pop() is the only supported expression that mutates a local list.
        if dtype.size > repeats and any(
            isinstance(n, ast.Attribute) and n.attr == "pop" for n in ast.walk(inner)
        ):
            if dtype.size > MAX_ARGUMENTS:
                fail(node, f"Use at most {MAX_ARGUMENTS} elements in a fill with pop().")
            values = [first] * repeats
            for _ in range(1, dtype.size // repeats):
                values.extend([self.expr(inner)] * repeats)
            return self.op(node, "pack", dtype, *values)
        return self.op(node, "fill", dtype, first)

    def comprehension(self, node):
        if len(node.generators) != 1:
            fail(node, "Use one generator per comprehension level.")
        gen = node.generators[0]
        if gen.ifs or gen.is_async or not isinstance(gen.target, ast.Name):
            fail(node, "Use a single named iterator without filtering or async.")
        if isinstance(node.elt, (ast.List, ast.ListComp)) or (
            isinstance(node.elt, ast.BinOp) and isinstance(node.elt.left, ast.List)
        ):
            return self.fill(node)
        if (
            isinstance(gen.iter, ast.Call)
            and isinstance(gen.iter.func, ast.Name)
            and gen.iter.func.id == "range"
        ):
            args = range_args(gen.iter)
            bounds = [fixed(a) for a in args]
            if len(bounds) == 3 and bounds[2] == 0:
                fail(gen.iter, "A range step must be nonzero.")
            indices = range(*bounds)
            count = len(indices)

            def fetch(i):
                return literal(indices[i])
        else:
            vector = self.expr(gen.iter)
            if len(vector.type.shape) != 1:
                fail(gen.iter, "Comprehensions accept a fixed vector or constant range.")
            count = vector.type.size

            def fetch(i):
                return self.op(gen.iter, "get", vector.type.element, vector, literal(i))

        if not 1 <= count <= MAX_ARGUMENTS:
            fail(
                node,
                f"A comprehension requires 1–{MAX_ARGUMENTS} elements; use a fixed buffer and loop for larger output.",
            )
        saved = self.locals.copy()
        # The iterable was evaluated in the outer scope. Within the body the
        # target is a scalar, even when an outer stack has the same name.
        outer_list = self.bounded.pop(gen.target.id, None)
        values = []
        try:
            for i in range(count):
                self.locals[gen.target.id] = fetch(i)
                value = self.expr(node.elt)
                if value.type.shape:
                    fail(
                        node.elt,
                        "Use scalar elements; nested rows must use the independent fill form.",
                    )
                values.append(value)
        finally:
            self.locals = saved
            if outer_list is not None:
                self.bounded[gen.target.id] = outer_list
        return self.op(node, "pack", array(values[0].type, count), *values)

    def sliced(self, node):
        value = self.expr(node.value)
        if len(value.type.shape) != 1:
            fail(node, "Slice one fixed-dimensional vector at a time.")
        part = node.slice
        step = 1 if part.step is None else fixed(part.step)
        if step != 1:
            fail(node, "Slices currently require a constant step of 1.")
        start = None if part.lower is None else fixed(part.lower)
        stop = None if part.upper is None else fixed(part.upper)
        start, stop, _ = slice(start, stop, step).indices(value.type.size)
        if stop <= start:
            fail(node, "Empty fixed-array slices are unsupported; array extents must be positive.")
        return self.op(
            node,
            "slice",
            array(value.type.element, stop - start),
            value,
            literal(0),
            literal(start),
        )

    def binary(self, node, operation, left, right):
        op = type(operation)
        if (
            op is ast.Add
            and left.type.kind == right.type.kind == "Text"
            and not left.type.shape
            and not right.type.shape
        ):
            dtype = text(left.type.width + right.type.width)
            if not valid_type(dtype):
                fail(node, "Concatenation exceeds the maximum declared text capacity.")
            return self.op(node, "text_concat", dtype, left, right)
        if op in ARITHMETIC:
            return self.op(node, ARITHMETIC[op], INT, left, right)
        if op in BITS or op is ast.RShift:
            # Nonnegative operands only. Checked casts forbid silent sign changes.
            a = self.op(node, "cast", WIDE, left)
            if op is ast.RShift:
                out = self.op(node, "shr", WIDE, a, right)
            else:
                b = self.op(node, "cast", WIDE, right)
                out = self.op(node, BITS[op], WIDE, a, b)
            return self.op(node, "cast", INT, out)
        if op is ast.LShift:
            # Int left shift must signal an overflow, never drop high bits.
            one = Ref(Const(WIDE, 1), WIDE)
            zero = Ref(Const(WIDE, 0), WIDE)
            power = self.op(node, "shl", WIDE, one, right)
            empty = self.op(node, "eq", BOOL, left, literal(0))
            factor = self.op(node, "select", WIDE, empty, zero, power)
            return self.op(node, "mul", INT, left, self.op(node, "cast", INT, factor))
        fail(node, "Use integer arithmetic, //, %, bitwise operations or shifts.")

    def helper(self, node):
        fn = self.functions[node.func.id]
        args = tuple(map(self.expr, node.args))
        if tuple(v.type for v in args) != tuple(p.type for p in fn.inputs) or node.keywords:
            fail(node, f"Call arguments do not match {fn.name}.")
        return self.g.emit_many(here(node), "call", (p.type for p in fn.outputs), args, fn.name)

    def fold(self, node, name):
        """Reduce a vector in source order, with constant IR size and checked arithmetic."""
        vector = self.expr(node.args[0])
        logical = name in ("any", "all")
        allowed = (INT, BOOL) if logical else (INT,)
        if len(vector.type.shape) != 1 or vector.type.element not in allowed:
            fail(node, f"{name} expects a fixed one-dimensional Int array.")
        if logical:
            initial, first, op = literal(name == "all"), 0, "or" if name == "any" else "and"
        elif name == "sum":
            initial = self.expr(node.args[1]) if len(node.args) == 2 else literal(0)
            first, op = 0, "add"
        else:
            # All array extents are positive. No sentinel is needed for min/max.
            initial = self.op(node, "get", INT, vector, literal(0))
            first, op = 1, name
        pos = here(node)
        index = self.g.slot(INT, "index")
        dtype = BOOL if logical else INT
        acc = self.g.slot(dtype, "acc")
        self.g.move((index, acc), (literal(first), initial), pos)
        head = self.g.new("fold", pos)
        body = self.g.new("element", pos)
        done = self.g.new("reduced", pos)
        self.g.jump(head)
        self.g.current = head
        more = self.op(node, "lt", BOOL, index, literal(vector.type.shape[0]))
        self.g.branch(more, body, done)
        self.g.current = body
        item = self.op(node, "get", vector.type.element, vector, index)
        if logical:
            item = self.truth(node, item)
        value = self.op(node, op, dtype, acc, item)
        successor = self.op(node, "add", INT, index, literal(1))
        self.g.move((index, acc), (successor, value), pos)
        self.g.jump(head)
        self.g.current = done
        return acc

    def call(self, node):
        if isinstance(node.func, ast.Attribute):
            value = self.list_call(node)
            if value is None:
                fail(node, "append is a statement, not a value.")
            return value
        if not isinstance(node.func, ast.Name) or node.keywords:
            fail(node, "Use direct positional calls to supported functions.")
        name = node.func.id
        if name in self.functions:
            results = self.helper(node)
            if len(results) != 1:
                fail(node, "Unpack the helper results into separate names.")
            return results[0]
        if name == "chr" and len(node.args) == 1:
            return self.op(node, "character", text(1), self.expr(node.args[0]))
        if name == "ord" and len(node.args) == 1 and isinstance(node.args[0], ast.Subscript):
            access = node.args[0]
            string = self.expr(access.value)
            length = self.op(node, "length", INT, string)
            ix = self.op(access, "normalize", INT, self.expr(access.slice), length)
            return self.op(node, "codepoint", INT, string, ix)
        if name == "len" and len(node.args) == 1:
            argument = node.args[0]
            if isinstance(argument, ast.Name) and argument.id in self.bounded:
                # A later pop in this same expression can change the length slot.
                snapshot = self.g.slot(INT, "length")
                self.g.move((snapshot,), (self.bounded[argument.id],), here(node))
                return snapshot
            a = self.expr(argument)
            if a.type.shape:
                return self.op(node, "extent", INT, a, literal(0))
            return self.op(node, "length", INT, a)
        if name in ("any", "all") and len(node.args) == 1:
            return self.fold(node, name)
        if name == "sum" and len(node.args) in (1, 2):
            return self.fold(node, name)
        if name in ("min", "max") and node.args:
            if len(node.args) == 1:
                return self.fold(node, name)
            result = self.expr(node.args[0])
            for arg in node.args[1:]:
                result = self.op(node, name, INT, result, self.expr(arg))
            return result
        if name == "abs" and len(node.args) == 1:
            return self.op(node, name, INT, self.expr(node.args[0]))
        fail(node, "Unknown call or wrong argument count.")

    def comparison(self, node, left, i=0):
        """Evaluate the middle operand once. A false link skips the remaining ones."""
        op = COMPARE.get(type(node.ops[i]))
        if not op:
            fail(node, "Use numeric comparisons or equality.")
        right = self.expr(node.comparators[i])
        test = self.op(node, op, BOOL, left, right)
        if i + 1 == len(node.ops):
            return test
        return self.g.choose(
            here(node), test, lambda: self.comparison(node, right, i + 1), lambda: literal(False)
        )

    def boolean(self, node, index=0):
        value = self.expr(node.values[index])
        if value.type != BOOL:
            fail(node, "Use Boolean operands with and/or to preserve Python result types.")
        if index == len(node.values) - 1:
            return value
        is_or = isinstance(node.op, ast.Or)

        def tail():
            return self.boolean(node, index + 1)

        def known():
            return literal(is_or)

        return self.g.choose(here(node), value, known if is_or else tail, tail if is_or else known)

    def expr(self, node):
        if isinstance(node, ast.Name):
            if node.id in self.bounded:
                fail(
                    node,
                    "A bounded list cannot escape or alias. Return a scalar, len(list), or an indexed element.",
                )
            return self.lookup(node)
        if isinstance(node, ast.Constant):
            if type(node.value) is str:
                dtype = text(max(1, len(node.value)))
                if not valid_type(dtype):
                    fail(node, "Text constant exceeds the IR text capacity.")
                return Ref(Const(dtype, node.value), dtype)
            try:
                return literal(node.value)
            except ForgeError as exc:
                fail(node, str(exc))
        if isinstance(node, ast.List):
            shape, values = self.scalar_list(node)
            if len(values) > MAX_ARGUMENTS:
                fail(node, "Use fill and updates for long arrays.")
            return self.op(node, "pack", array(values[0].type, *shape), *values)
        if isinstance(node, ast.ListComp):
            return self.comprehension(node)
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Mult)
            and isinstance(node.left, ast.List)
        ):
            if isinstance(node, ast.BinOp) and len(node.left.elts) != 1:
                fail(node, "Only a single scalar may be repeated.")
            return self.fill(node)
        if isinstance(node, ast.Subscript):
            if isinstance(node.slice, ast.Slice):
                return self.sliced(node)
            return self.read_element(node, self.index(node))
        if isinstance(node, ast.Call):
            return self.call(node)
        if isinstance(node, ast.BinOp):
            return self.binary(node, node.op, self.expr(node.left), self.expr(node.right))
        if isinstance(node, ast.UnaryOp):
            a = self.expr(node.operand)
            if isinstance(node.op, ast.USub):
                return self.op(node, "neg", INT, a)
            if isinstance(node.op, ast.Not):
                return self.op(node, "not", BOOL, self.truth(node, a))
        if isinstance(node, ast.Compare):
            if len(node.ops) > 64:
                fail(node, "Split chains with more than 64 comparisons.")
            return self.comparison(node, self.expr(node.left))
        if isinstance(node, ast.IfExp):
            condition = self.truth(node.test, self.expr(node.test))
            if all(isinstance(arm, (ast.Name, ast.Constant)) for arm in (node.body, node.orelse)):
                left, right = self.expr(node.body), self.expr(node.orelse)
                if left.type.shape:
                    fail(node, "Array selection may change aliases. Select individual elements.")
                dtype = (
                    text(max(left.type.width, right.type.width))
                    if left.type.kind == right.type.kind == "Text"
                    else left.type
                )
                return self.op(node, "select", dtype, condition, left, right)
            result = self.g.choose(
                here(node), condition, lambda: self.expr(node.body), lambda: self.expr(node.orelse)
            )
            if result.type.shape:
                fail(node, "Array selection may change aliases. Select individual elements.")
            return result
        if isinstance(node, ast.BoolOp):
            if len(node.values) > 64:
                fail(node, "Split expressions with more than 64 Boolean operands.")
            return self.boolean(node)
        fail(node, f"Unsupported expression {type(node).__name__}.")
