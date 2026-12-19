"""Parse Python as data, wire continuations and lower expressions left to right."""

import ast
import io
import tokenize

from .inputs import infer
from .ir import (
    BOOL,
    INT,
    MAX_BYTES,
    MAX_INT,
    MAX_NODES,
    MAX_OPERATIONS,
    MAX_SLOTS,
    Action,
    ForgeError,
    Node,
    Op,
    Program,
    Ref,
    Slot,
    Span,
    integer,
)
from .verify import name_ok, verify

BINOPS = {ast.Add: "ADD", ast.Sub: "SUB", ast.Mult: "MUL", ast.FloorDiv: "FDIV", ast.Mod: "MOD"}
COMPARE = {ast.Lt: "<", ast.LtE: "<=", ast.Eq: "==", ast.NotEq: "!=", ast.Gt: ">", ast.GtE: ">="}


def span(node):
    return Span(node.lineno, node.col_offset, node.end_lineno, node.end_col_offset)


def _parse(source):
    """Bound work before asking CPython for the tree. Never execute the source."""
    try:
        if len(source.encode("utf-8")) > MAX_BYTES:
            raise ForgeError(f"Reduce the source to {MAX_BYTES} bytes.")
        if any((ord(c) < 32 and c not in "\n\t") or c in "\ufffe\uffff" for c in source):
            raise ForgeError("Remove control characters from the source.")
        depth = 0
        for i, token in enumerate(tokenize.generate_tokens(io.StringIO(source).readline), 1):
            if token.type == tokenize.OP:
                depth += int(token.string in "([{") - int(token.string in ")]}")
            if depth > 48 or i > 2048:
                raise ForgeError("Use at most 2048 tokens and 48 levels of delimiters.")
        tree = ast.parse(source, mode="exec", feature_version=(3, 12))
    except SyntaxError as exc:
        raise ForgeError(f"{exc.lineno}:{exc.offset} Fix Python syntax. {exc.msg}") from exc
    except (tokenize.TokenError, RecursionError, UnicodeError, OverflowError) as exc:
        raise ForgeError(
            "Invalid or overly nested Python source. Simplify the expression."
        ) from exc
    if len(tree.body) != 1 or not isinstance(tree.body[0], ast.FunctionDef):
        raise ForgeError("Provide exactly one ordinary function and no top-level statements.")
    fn = tree.body[0]
    args = fn.args
    if (
        fn.decorator_list
        or fn.returns
        or getattr(fn, "type_params", ())
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or args.defaults
        or args.posonlyargs
        or any(a.annotation for a in args.args)
    ):
        raise ForgeError(
            "Use a plain function with named positional parameters and no annotations."
        )
    names = [a.arg for a in args.args]
    if len(set(names)) != len(names):
        raise ForgeError("Duplicate parameter. Use each name once.")
    if not all(name_ok(name) for name in [fn.name, *names]):
        raise ForgeError("Use ordinary identifiers. The names len and __debug__ are reserved.")
    return fn, names


def compile_source(source: str, values: dict) -> Program:
    """Return a value-independent graph for the declared input shapes."""
    if type(source) is not str:
        raise ForgeError("Expected UTF-8 source text.")
    source = source.replace("\r\n", "\n").replace("\r", "\n")
    fn, names = _parse(source)
    builder = _Builder(source, infer(names, values))
    builder.collect(fn.body)
    builder.wire(fn.body, None)
    program = Program(fn.name, builder.params, tuple(builder.slots), tuple(builder.nodes), source)
    verify(program)
    return program


class _Builder:
    def __init__(self, source, params):
        self.source = source
        self.params = params
        self.slots = [Slot(p.name, INT) for p in params if not p.length]
        self.ids = {s.name: i for i, s in enumerate(self.slots, 1)}
        self.vectors = {
            p.name: (i, p.length) for i, p in enumerate((p for p in params if p.length), 1)
        }
        self.statements = {}
        self.nodes = []
        self.ops = []
        self.op_count = 0

    def fail(self, node, message):
        raise ForgeError(f"{span(node).location(self.source)} {message}")

    def collect(self, block):
        for stmt in block:
            if not isinstance(stmt, (ast.Assign, ast.If, ast.While, ast.Return)):
                self.fail(
                    stmt, f"Unsupported {type(stmt).__name__}. Use assignment, if, while or return."
                )
            if len(self.statements) >= MAX_NODES:
                self.fail(stmt, f"Reduce the program to {MAX_NODES} actions.")
            self.statements[stmt] = len(self.statements) + 1
            if isinstance(stmt, (ast.If, ast.While)):
                if isinstance(stmt, ast.While) and stmt.orelse:
                    self.fail(stmt, "Loop else is unsupported. Return after the loop instead.")
                self.collect(stmt.body)
                self.collect(stmt.orelse)

    def wire(self, block, continuation):
        for i, stmt in enumerate(block):
            next_id = self.statements[block[i + 1]] if i + 1 < len(block) else continuation
            current = self.statements[stmt]
            self.ops = []
            if isinstance(stmt, ast.Return):
                if stmt.value is None:
                    self.fail(stmt, "Return an integer.")
                value = self.require_int(stmt.value)
                action = Action("RETURN", (value,))
            elif isinstance(stmt, ast.Assign):
                action = self.assignment(stmt, next_id)
            else:
                condition = self.condition(stmt.test)
                yes = self.statements[stmt.body[0]]
                no = self.statements[stmt.orelse[0]] if stmt.orelse else next_id
                action = Action("BRANCH", (condition,), (yes, no))
            if None in action.targets:
                self.fail(stmt, "A path falls off the function. Add an explicit integer return.")
            self.nodes.append(Node(current, span(stmt), tuple(self.ops), action))
            if isinstance(stmt, (ast.If, ast.While)):
                self.wire(stmt.body, current if isinstance(stmt, ast.While) else next_id)
                self.wire(stmt.orelse, next_id)

    def assignment(self, stmt, next_id):
        if len(stmt.targets) != 1:
            self.fail(stmt, "Chained assignment is unsupported. Use distinct names in a tuple.")
        target = stmt.targets[0]
        if isinstance(target, ast.Tuple) and isinstance(stmt.value, ast.Tuple):
            left, right = target.elts, stmt.value.elts
        else:
            left, right = [target], [stmt.value]
        if not left or len(left) != len(right) or not all(isinstance(t, ast.Name) for t in left):
            self.fail(stmt, "Use a single name or a flat tuple with a value for every name.")
        if len({t.id for t in left}) != len(left):
            self.fail(stmt, "Each destination must be distinct in a parallel assignment.")
        # Resolve all reads before binding even the first destination.
        results = [self.expression(rhs) for rhs in right]
        destinations = []
        for name, (_, dtype) in zip(left, results, strict=True):
            if name.id in self.vectors or not name_ok(name.id):
                self.fail(name, "Choose a new scalar name. Vectors and intrinsics are read-only.")
            if name.id not in self.ids:
                if len(self.slots) >= MAX_SLOTS:
                    self.fail(name, f"Use at most {MAX_SLOTS} scalar variables.")
                self.slots.append(Slot(name.id, dtype))
                self.ids[name.id] = len(self.slots)
            idx = self.ids[name.id]
            if self.slots[idx - 1].dtype != dtype:
                self.fail(name, f"Keep a single type for {name.id!r}.")
            destinations.append(idx)
        return Action(
            "WRITE", tuple(value for value, _ in results), (next_id,), tuple(destinations)
        )

    def emit(self, node, code, args, dtype=INT, *, predicate="", vector=0):
        self.op_count += 1
        if self.op_count > MAX_OPERATIONS:
            self.fail(node, f"Use at most {MAX_OPERATIONS} calculations.")
        location = span(node)
        self.ops.append(Op(code, args, dtype, location, predicate, vector))
        return Ref("temp", len(self.ops), location), dtype

    def require_int(self, node, depth=0):
        ref, dtype = self.expression(node, depth)
        if dtype != INT:
            self.fail(node, "An integer is required here. Booleans are for conditions.")
        return ref

    def condition(self, node, depth=0):
        ref, dtype = self.expression(node, depth)
        if dtype == INT:
            zero = Ref("literal", 0, span(node))
            ref, _ = self.emit(node, "CMP", (ref, zero), BOOL, predicate="!=")
        return ref

    def vector(self, node):
        if not isinstance(node, ast.Name) or node.id not in self.vectors:
            self.fail(node, "Use a named, read-only vector parameter here.")
        return self.vectors[node.id]

    def expression(self, node, depth=0):
        if depth >= 48:
            self.fail(node, "Reduce expression depth below 48 by introducing a local.")
        depth += 1
        if isinstance(node, ast.Constant):
            if type(node.value) is bool:
                return Ref("literal", node.value, span(node)), BOOL
            if not integer(node.value):
                self.fail(node, f"Use integers between {-MAX_INT} and {MAX_INT}.")
            return Ref("literal", node.value, span(node)), INT
        if isinstance(node, ast.Name):
            if node.id not in self.ids:
                self.fail(node, f"Unknown scalar {node.id!r}. Assign before use or index a vector.")
            idx = self.ids[node.id]
            return Ref("slot", idx, span(node)), self.slots[idx - 1].dtype
        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                return self.emit(node, "NOT", (self.condition(node.operand, depth),), BOOL)
            if isinstance(node.op, (ast.UAdd, ast.USub)):
                value = self.require_int(node.operand, depth)
                if isinstance(node.op, ast.UAdd):
                    return value, INT
                return self.emit(node, "NEG", (value,))
        if isinstance(node, ast.BinOp) and type(node.op) in BINOPS:
            a = self.require_int(node.left, depth)
            b = self.require_int(node.right, depth)
            return self.emit(node, BINOPS[type(node.op)], (a, b))
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and type(node.ops[0]) in COMPARE:
            a = self.require_int(node.left, depth)
            b = self.require_int(node.comparators[0], depth)
            return self.emit(node, "CMP", (a, b), BOOL, predicate=COMPARE[type(node.ops[0])])
        if isinstance(node, ast.Subscript) and not isinstance(node.slice, ast.Slice):
            idx, _ = self.vector(node.value)
            return self.emit(node, "AT", (self.require_int(node.slice, depth),), vector=idx)
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "len"
            and len(node.args) == 1
            and not node.keywords
        ):
            _, length = self.vector(node.args[0])
            return Ref("literal", length, span(node)), INT
        self.fail(
            node,
            f"Unsupported {type(node).__name__}. Use integer operations, "
            "a single comparison, len(vector) or vector[index].",
        )
