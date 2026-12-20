"""Construct block arguments from ordinary assignments, independently of syntax.

A front end writes typed registers and control flow. Backward liveness determines
which registers each edge must supply. Parallel moves disappear during renaming,
leaving only the verified core language. No sample input participates.
"""

from collections import deque
from dataclasses import dataclass, field

from ..ir import ForgeError
from .model import (
    BOOL,
    INT,
    Arg,
    Block,
    Branch,
    Const,
    Edge,
    Function,
    Instruction,
    Port,
    Return,
    Type,
    text,
)
from .rules import check_rule
from .types import valid_scalar, valid_type
from .verify import MAX_BLOCKS, MAX_INSTRUCTIONS, MAX_PORTS


@dataclass(frozen=True, slots=True)
class Ref:
    arg: Arg
    type: Type


def literal(value):
    dtype = BOOL if type(value) is bool else INT
    if not valid_scalar(dtype, value):
        raise ForgeError("Expected a Boolean or an in-range integer literal.")
    return Ref(value, dtype)


@dataclass(slots=True)
class _Move:
    names: tuple[str, ...]
    args: tuple[Arg, ...]


@dataclass(slots=True)
class _Draft:
    name: str
    origin: str
    body: list[Instruction | _Move] = field(default_factory=list)
    end: Branch | Edge | Return | None = None

    def successors(self):
        if isinstance(self.end, Branch):
            return self.end.yes.target, self.end.no.target
        if isinstance(self.end, Edge):
            return (self.end.target,)
        if isinstance(self.end, Return):
            return ()
        raise ForgeError(f"Missing return or jump at {self.origin}.")


def _live(blocks, inputs):
    """Solve live-in = uses before definition U (live-out - definitions)."""
    parents = {name: [] for name in blocks}
    live = {}
    definitions = {}
    for block in blocks.values():
        defined = set(inputs)
        needed = set()
        for inst in block.body:
            needed.update(a for a in inst.args if type(a) is str and a not in defined)
            if isinstance(inst, _Move):
                defined.update(inst.names)
            else:
                defined.update(p.name for p in inst.results)
        end = block.end
        args = (end.condition,) if isinstance(end, Branch) else end.args
        needed.update(a for a in args if type(a) is str and a not in defined)
        live[block.name] = needed
        definitions[block.name] = defined
        for target in block.successors():
            parents[target].append(block.name)
    queue = deque(reversed(blocks))
    while queue:
        name = queue.popleft()
        if len(live[name]) > MAX_PORTS:
            raise ForgeError(f"Too many live values at {blocks[name].origin}.")
        for source in parents[name]:
            extra = live[name] - definitions[source] - live[source]
            if extra:
                live[source].update(extra)
                queue.append(source)
    return {name: tuple(sorted(names)) for name, names in live.items()}


class Builder:
    """Share control-flow construction between source adapters."""

    def __init__(self, name, inputs, origin):
        self.name = name
        self.inputs = tuple(inputs)
        self.types = {p.name: p.type for p in self.inputs}
        self.labels = {}
        self.temps = 0
        self.writes = 0
        self.start = self.new("entry", origin)
        self.current = self.start

    def new(self, stem, origin):
        if len(self.labels) >= MAX_BLOCKS:
            raise ForgeError(f"Too many blocks at {origin}.")
        label = f"{stem}_{len(self.labels)}"
        block = _Draft(label, origin)
        self.labels[label] = block
        return block

    def end(self, terminator):
        self.current.end = terminator
        self.current = None

    def jump(self, target):
        self.end(Edge(target.name))

    def branch(self, condition, yes, no):
        if condition.type != BOOL:
            raise ForgeError("A branch needs Bool.")
        self.end(Branch(condition.arg, Edge(yes.name), Edge(no.name)))

    def slot(self, dtype, hint=""):
        if not valid_type(dtype):
            raise ForgeError(f"Invalid value type {dtype}.")
        while True:
            self.temps += 1
            name = f"r{self.temps}" + (f"_{hint[:80]}" if hint else "")
            if name not in self.types:
                self.types[name] = dtype
                return Ref(name, dtype)

    def _write(self, inst, origin):
        self.writes += 1
        if self.writes > MAX_INSTRUCTIONS:
            raise ForgeError(f"Too many instructions at {origin}.")
        self.current.body.append(inst)

    def move(self, targets, sources, origin):
        """Read all sources first, including for a swap or a cyclic permutation."""
        if tuple(t.type for t in targets) != tuple(s.type for s in sources):
            raise ForgeError(f"{origin} Assignment changes a type, shape or arity.")
        self._write(_Move(tuple(t.arg for t in targets), tuple(s.arg for s in sources)), origin)

    def emit_many(self, origin, op, types, args, callee=""):
        results = tuple(self.slot(t) for t in types)
        inst = Instruction(
            op,
            tuple(Port(r.arg, r.type) for r in results),
            tuple(a.arg for a in args),
            callee,
            origin,
        )
        if op != "call":
            try:
                check_rule(inst, tuple(a.type for a in args))
            except ForgeError as exc:
                raise ForgeError(f"{origin} {exc}") from exc
        self._write(inst, origin)
        return results

    def emit(self, origin, op, dtype, *args):
        return self.emit_many(origin, op, (dtype,), args)[0]

    def coerce(self, ref, dtype, origin):
        if ref.type == dtype:
            return ref
        if (
            ref.type.kind == dtype.kind == "Text"
            and not ref.type.shape
            and not dtype.shape
            and ref.type.width <= dtype.width
        ):
            return self.emit(origin, "text_capacity", dtype, ref)
        raise ForgeError(
            f"{origin} Assignment changes a type, shape or capacity. Declare a large enough fixed text capacity."
        )

    def choose(self, origin, test, when_true, when_false):
        """Lower a lazy choice; widen text capacity without evaluating inactive arms."""
        yes = self.new("yes", origin)
        no = self.new("no", origin)
        join = self.new("join", origin)
        self.branch(test, yes, no)
        self.current = yes
        left = when_true()
        if left.type.kind != "Text":
            # Preserve the established numeric IR and register allocation order.
            result = self.slot(left.type)
            self.move((result,), (left,), origin)
            self.jump(join)
            self.current = no
            self.move((result,), (when_false(),), origin)
            self.jump(join)
            self.current = join
            return result
        left_end = self.current
        self.current = no
        right = when_false()
        right_end = self.current
        dtype = left.type
        if (
            left.type.kind == right.type.kind == "Text"
            and not left.type.shape
            and not right.type.shape
        ):
            dtype = text(max(left.type.width, right.type.width))
        result = self.slot(dtype)
        for block, ref in ((left_end, left), (right_end, right)):
            self.current = block
            self.move((result,), (self.coerce(ref, dtype, origin),), origin)
            self.jump(join)
        self.current = join
        return result

    def widen_returns(self, types):
        for block in list(self.labels.values()):
            if not isinstance(block.end, Return):
                continue
            self.current = block
            refs = []
            for arg, dtype in zip(block.end.args, types, strict=True):
                actual = (
                    self.types[arg]
                    if type(arg) is str
                    else arg.type
                    if isinstance(arg, Const)
                    else BOOL
                    if type(arg) is bool
                    else INT
                )
                refs.append(self.coerce(Ref(arg, actual), dtype, block.origin).arg)
            block.end = Return(tuple(refs))
        self.current = None

    def finish(self, outputs):
        # A loop with an unconditional return can leave an unused increment block.
        seen = set()
        pending = [self.start.name]
        while pending:
            name = pending.pop()
            if name not in seen:
                seen.add(name)
                pending.extend(self.labels[name].successors())
        blocks = {k: b for k, b in self.labels.items() if k in seen}
        inputs = {p.name: p.name for p in self.inputs}
        live = _live(blocks, inputs)
        if live[self.start.name]:
            missing = ", ".join(live[self.start.name])
            raise ForgeError(f"{self.name} may read unassigned values on some path: {missing}.")
        built = []
        for name, block in blocks.items():
            params = tuple(Port(k, self.types[k]) for k in live[name])
            env = {**inputs, **{p.name: p.name for p in params}}

            def resolve(a, env=env):
                return env[a] if type(a) is str else a

            def edge(target, env=env):
                return Edge(target.target, tuple(env[a] for a in live[target.target]))

            body = []
            for inst in block.body:
                args = tuple(map(resolve, inst.args))
                if isinstance(inst, _Move):
                    env.update(zip(inst.names, args, strict=True))
                else:
                    body.append(Instruction(inst.op, inst.results, args, inst.callee, inst.origin))
                    env.update((p.name, p.name) for p in inst.results)
            stop = block.end
            if isinstance(stop, Branch):
                end = Branch(resolve(stop.condition), edge(stop.yes), edge(stop.no))
            elif isinstance(stop, Edge):
                end = edge(stop)
            else:
                end = Return(tuple(map(resolve, stop.args)))
            built.append(Block(name, params, tuple(body), end, block.origin))
        return Function(self.name, self.inputs, tuple(outputs), Edge(self.start.name), tuple(built))
