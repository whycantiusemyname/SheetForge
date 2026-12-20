"""Compile an annotated, fixed-shape Python subset to the common v2 IR."""

import ast

from ..ir import MAX_INT, ForgeError
from .builder import Builder, Ref, literal
from .model import BOOL, INT, Module, Port, Return
from .pyexpr import Expressions, fixed, range_args
from .pyparse import _dtype, fail, here, read, signature, upper_bounds
from .verify import verify


def compile_python(source: str, *, entry: str | None = None) -> Module:
    """Use the first function as entry by default. Infer no types from sample data."""
    functions, order = read(source)
    if entry is None:
        entry = next(iter(functions))
    if type(entry) is not str or entry not in functions:
        raise ForgeError("Unknown Python entry function.")
    built = {}
    try:
        for name in order:
            built[name] = _Function(functions[name], built, name == entry).compile()
    except RecursionError as exc:
        raise ForgeError("Simplify nested Python expressions.") from exc
    module = Module(entry, tuple(built[name] for name in functions))
    verify(module)
    return module


def _partition(aliases):
    groups = {}
    for name, identity in aliases.items():
        groups.setdefault(identity, set()).add(name)
    return {frozenset(group) for group in groups.values() if len(group) > 1}


class _Function(Expressions):
    def __init__(self, fn, functions, main):
        inputs, self.returns = signature(fn)
        self.declared_returns = self.returns is not None
        super().__init__(Builder(fn.name, inputs, here(fn)), functions)
        self.fn = fn
        self.main = main
        self.names = None
        self.aliases = {}
        self.loops = []
        for p in inputs:
            local = self.g.slot(p.type, p.name)
            self.locals[p.name] = local
            self.g.move((local,), (Ref(p.name, p.type),), here(fn))
            if p.type.shape:
                self.aliases[p.name] = object()
                if not main:
                    # A helper cannot mutate an argument or return a borrowed array.
                    self.aliases["$" + p.name] = self.aliases[p.name]

    def compile(self):
        self.statements(self.fn.body)
        if self.g.current or not self.returns:
            fail(self.fn, "Return one or more values on every path.")
        if not self.names:
            self.names = [
                "result" if i == 0 else f"result{i + 1}" for i in range(len(self.returns))
            ]
        outputs = tuple(Port(name, t) for name, t in zip(self.names, self.returns, strict=True))
        self.g.widen_returns(self.returns)
        return self.g.finish(outputs)

    def values(self, node):
        if isinstance(node, ast.Tuple):
            if not node.elts:
                fail(node, "Use a nonempty result tuple.")
            return tuple(map(self.expr, node.elts))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in self.functions
        ):
            return self.helper(node)
        return (self.expr(node),)

    def bind(self, node, targets, refs):
        if len(targets) != len(refs) or not all(isinstance(t, ast.Name) for t in targets):
            fail(node, "Assign one distinct local per result.")
        if len(set(t.id for t in targets)) != len(targets):
            fail(node, "Use distinct names in a parallel assignment.")
        # Resolve all alias identities before rebinding any of the names.
        identities = {
            self.locals[n]: token for n, token in self.aliases.items() if not n.startswith("$")
        }
        slots = []
        sources = []
        for target, ref in zip(targets, refs, strict=True):
            name = target.id
            if name in self.bounded:
                fail(target, "A bounded list cannot be rebound or used as an iterator target.")
            if name not in self.locals:
                self.locals[name] = self.g.slot(ref.type, name)
            slots.append(self.locals[name])
            sources.append(self.g.coerce(ref, self.locals[name].type, here(node)))
            if ref.type.shape:
                self.aliases[name] = identities.get(ref, object())
        self.g.move(slots, sources, here(node))

    def write(self, node, access, value):
        name, owner, indices = access
        identity = self.aliases.get(name)
        if identity is None:
            fail(node, "Array is not initialized on every path.")
        aliases = [n for n, token in self.aliases.items() if token == identity]
        if any(n.startswith("$") for n in aliases):
            fail(node, "Helper array parameters are read-only. Return a fresh result.")
        changed = self.op(node, "set", owner.type, owner, *indices, value)
        self.g.move([self.locals[n] for n in aliases], [changed] * len(aliases), here(node))

    def assign(self, node):
        if isinstance(node, ast.AnnAssign):
            if (
                not isinstance(node.target, ast.Name)
                or node.target.id in self.locals
                or node.value is None
            ):
                fail(node, "Declare a new named local with an initial value.")
            dtype = _dtype(node.annotation)
            value = self.g.coerce(self.expr(node.value), dtype, here(node))
            self.bind(node, [node.target], [value])
            return
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.List)
            and not node.value.elts
        ):
            self.create_list(node, node.targets[0].id)
            return
        if isinstance(node, ast.AugAssign):
            target = node.target
            if isinstance(target, ast.Subscript):
                access = self.index(target)
                _, owner, ix = access
                old = self.op(target, "get", owner.type.element, owner, *ix)
                value = self.binary(node, node.op, old, self.expr(node.value))
                self.write(node, access, value)
            else:
                value = self.binary(node, node.op, self.lookup(target), self.expr(node.value))
                self.bind(node, [target], [value])
            return
        if len(node.targets) != 1:
            fail(node, "Use one assignment target or tuple unpacking.")
        target = node.targets[0]
        if isinstance(target, ast.Subscript):
            # Ordinary assignment evaluates the RHS before locating the target.
            result = self.expr(node.value)
            self.write(node, self.index(target), result)
        else:
            names = target.elts if isinstance(target, ast.Tuple) else [target]
            self.bind(node, names, self.values(node.value))

    def returned(self, node):
        if node.value is None:
            fail(node, "Return an explicit value.")
        refs = self.values(node.value)
        types = tuple(r.type for r in refs)
        if not self.main:
            borrowed = {
                self.locals[n]
                for n, token in self.aliases.items()
                if not n.startswith("$")
                and any(k.startswith("$") and v == token for k, v in self.aliases.items())
            }
            arrays = [r for r in refs if r.type.shape]
            if any(r in borrowed for r in arrays) or len(arrays) > 1:
                fail(node, "Helpers may return at most one fresh, unaliased array.")
        nodes = node.value.elts if isinstance(node.value, ast.Tuple) else [node.value]
        names = [n.id for n in nodes if isinstance(n, ast.Name)]
        if len(names) != len(refs) or len(set(names)) != len(names):
            names = []
        if self.names is None:
            self.names = names
        elif self.names != names:
            self.names = []
        if self.returns is not None and self.returns != types:
            if len(self.returns) != len(types):
                fail(node, "Result arity disagrees with an earlier return.")
            unified = []
            for prior, current in zip(self.returns, types, strict=True):
                if prior == current:
                    unified.append(prior)
                elif (
                    prior.kind == current.kind == "Text"
                    and not prior.shape
                    and not current.shape
                    and (not self.declared_returns or current.width <= prior.width)
                ):
                    unified.append(type(prior)("Text", max(prior.width, current.width)))
                else:
                    fail(node, "Result types disagree with an annotation or earlier return.")
            types = tuple(unified)
        self.returns = types
        self.g.end(Return(tuple(r.arg for r in refs)))

    def compatible(self, node, model):
        if _partition(model) != _partition(self.aliases):
            fail(node, "Array aliases must agree on every path and loop iteration.")

    def conditional(self, node):
        test = self.truth(node.test, self.expr(node.test))
        before = self.aliases.copy()
        yes = self.g.new("if_true", here(node))
        no = self.g.new("if_false", here(node))
        self.g.branch(test, yes, no)
        self.g.current = yes
        self.statements(node.body)
        left, aliases = self.g.current, self.aliases
        self.g.current, self.aliases = no, before
        self.statements(node.orelse)
        right = self.g.current
        if left and right:
            self.compatible(node, aliases)
            join = self.g.new("merge", here(node))
            self.g.jump(join)
            self.g.current = left
            self.g.jump(join)
            self.g.current = join
            # Preserve fresh independent arrays introduced in either arm.
            for key in aliases.keys() - self.aliases.keys():
                self.aliases[key] = object()
        elif left:
            self.g.current, self.aliases = left, aliases

    def vector_sources(self, node, name):
        """None denotes the current index. A vector slot stays live across the loop."""
        it = node.iter
        unpack = name in ("enumerate", "zip") and name not in self.functions
        strict = False
        if unpack:
            if len(it.args) != (2 if name == "zip" else 1):
                fail(it, "Use enumerate(vector) or zip(left, right).")
            if it.keywords:
                key = it.keywords[0]
                if not (
                    name == "zip"
                    and len(it.keywords) == 1
                    and key.arg == "strict"
                    and isinstance(key.value, ast.Constant)
                    and type(key.value.value) is bool
                ):
                    fail(it, "Only a literal strict=True or strict=False is allowed on zip.")
                strict = key.value.value
        reverse = name == "reversed" and name not in self.functions
        if reverse and (len(it.args) != 1 or it.keywords):
            fail(it, "Use reversed(vector) with one positional argument.")
        args = it.args if unpack or reverse else [it]
        vectors = tuple(self.expr(arg) for arg in args)
        if any(len(v.type.shape) != 1 for v in vectors):
            fail(it, "Iterate over one-dimensional arrays or a range.")
        if strict and vectors[0].type.size != vectors[1].type.size:
            fail(it, "Strict zip needs equal vector lengths.")
        names = {a.id for a in args if isinstance(a, ast.Name)}
        for n in ast.walk(node):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and n.id in names:
                fail(n, "Do not rebind an array while iterating over it.")
        sources = (None, *vectors) if unpack and name == "enumerate" else vectors
        return sources, literal(min(v.type.size for v in vectors))

    def iteration(self, node, bounds):
        it = node.iter
        name = it.func.id if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) else None
        if name == "range":
            args = range_args(it)
            start = self.expr(args[0]) if len(args) > 1 else literal(0)
            stop_expr = args[1] if len(args) > 1 else args[0]
            end = self.expr(stop_expr)
            step = fixed(args[2]) if len(args) > 2 else 1
            if isinstance(stop_expr, ast.Name) and stop_expr.id in bounds and step > 0:
                # On success min(n, cap) == n. On failure require has already stopped
                # execution. Expose the fact to ordinary interval analysis in the IR.
                end = self.op(stop_expr, "min", INT, end, literal(bounds[stop_expr.id]))
            sources = (None,)
        else:
            sources, end = self.vector_sources(node, name)
            start, step = literal(0), 1
        if len(sources) == 1:
            targets = (node.target,)
        elif isinstance(node.target, ast.Tuple):
            targets = node.target.elts
        else:
            fail(node.target, "Unpack the pair into two loop variables.")
        if not 1 <= abs(step) <= MAX_INT:
            fail(node, "The range step must be a nonzero in-range literal.")
        counter = self.g.slot(INT, "iterator")
        stop = self.g.slot(INT, "stop")
        # range captures both bounds once, even if the body rebinds either.
        self.g.move((counter, stop), (start, end), here(node))
        return counter, stop, step, targets, sources

    def loop(self, node, bounds):
        if node.orelse:
            fail(node, "Loop else clauses are unsupported.")
        counted = isinstance(node, ast.For)
        if counted:
            counter, stop, step, targets, sources = self.iteration(node, bounds)
        before = self.aliases.copy()
        head = self.g.new("test", here(node))
        body = self.g.new("body", here(node))
        done = self.g.new("done", here(node))
        advance = self.g.new("advance", here(node)) if counted else head
        self.g.jump(head)
        self.g.current = head
        if counted:
            test = self.op(node, "lt" if step > 0 else "gt", BOOL, counter, stop)
        else:
            test = self.truth(node.test, self.expr(node.test))
        self.g.branch(test, body, done)
        self.g.current = body
        if counted:
            # Fetch on each visit so writes through aliases affect later elements.
            index = counter
            it = node.iter
            if (
                isinstance(it, ast.Call)
                and isinstance(it.func, ast.Name)
                and it.func.id == "reversed"
                and "reversed" not in self.functions
            ):
                last = self.op(it, "sub", INT, stop, literal(1))
                index = self.op(it, "sub", INT, last, counter)
            values = tuple(
                counter if v is None else self.op(node.iter, "get", v.type.element, v, index)
                for v in sources
            )
            self.bind(node, targets, values)
        self.loops.append((advance, done, before))
        self.statements(node.body)
        self.loops.pop()
        if self.g.current:
            self.compatible(node, before)
            self.g.jump(advance)
        if counted:
            self.g.current = advance
            increment = literal(step)
            if abs(step) > 1:
                # A final overshoot should finish the loop without an artificial
                # integer overflow in the private induction variable.
                bound = (MAX_INT if step > 0 else -MAX_INT) - step
                unsafe = self.op(node, "gt" if step > 0 else "lt", BOOL, counter, literal(bound))
                increment = self.op(node, "select", INT, unsafe, literal(0), increment)
            value = self.op(node, "add", INT, counter, increment)
            if abs(step) > 1:
                value = self.op(node, "select", INT, unsafe, stop, value)
            self.g.move((counter,), (value,), here(node))
            self.g.jump(head)
        self.g.current, self.aliases = done, before

    def statements(self, nodes):
        # Keep proofs local to straight-line code. Never reuse them after a write,
        # across an alternative path, or from one loop iteration to the next.
        bounds = {}
        for node in nodes:
            if self.g.current is None:
                fail(node, "Remove unreachable statements.")
            if isinstance(node, (ast.Assign, ast.AugAssign, ast.AnnAssign)):
                self.assign(node)
                if bounds:
                    for name in ast.walk(node):
                        if isinstance(name, ast.Name) and isinstance(name.ctx, ast.Store):
                            bounds.pop(name.id, None)
            elif (
                isinstance(node, ast.Expr)
                and isinstance(node.value, ast.Call)
                and isinstance(node.value.func, ast.Attribute)
            ):
                self.list_call(node.value)
                bounds.clear()
            elif isinstance(node, ast.Return):
                self.returned(node)
            elif isinstance(node, ast.Assert):
                if node.msg is not None:
                    fail(node, "Use an assertion without a message.")
                self.op(node, "require", BOOL, self.truth(node.test, self.expr(node.test)))
                for name, upper in upper_bounds(node.test, self.locals):
                    bounds[name] = min(bounds.get(name, upper), upper)
            elif isinstance(node, ast.If):
                self.conditional(node)
                bounds.clear()
            elif isinstance(node, (ast.For, ast.While)):
                self.loop(node, bounds)
                bounds.clear()
            elif isinstance(node, (ast.Break, ast.Continue)):
                if not self.loops:
                    fail(node, "Use break or continue inside a loop.")
                advance, done, aliases = self.loops[-1]
                self.compatible(node, aliases)
                self.g.jump(done if isinstance(node, ast.Break) else advance)
            elif not isinstance(node, ast.Pass):
                fail(node, f"Unsupported statement {type(node).__name__}.")
