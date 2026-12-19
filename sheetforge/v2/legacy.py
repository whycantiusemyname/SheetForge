"""Translate a verified v1 graph to v2 without observing a sample run.

Each v1 action becomes one block. Its parameters contain the old slots
followed by assignment flags for locals. Only successful edges carry new
values. Keeping flags preserves debugger history even when a local is not
definitely assigned at a join. V1 verification still forbids reading it.
"""

from ..ir import BOOL as V1_BOOL
from ..ir import Program
from ..verify import verify as verify_v1
from .model import (
    BOOL,
    INT,
    Block,
    Branch,
    Edge,
    Function,
    Module,
    Port,
    Return,
    array,
    let,
)
from .verify import verify

_PREDICATES = {"==": "eq", "!=": "ne", "<": "lt", "<=": "le", ">": "gt", ">=": "ge"}


def _dtype(name):
    return BOOL if name == V1_BOOL else INT


def lift(program: Program) -> Module:
    verify_v1(program)
    inputs = tuple(Port(p.name, array(INT, p.length) if p.length else INT) for p in program.params)
    # Generated names are disjoint from parameters, even for adversarial names.
    reserved = {p.name for p in inputs}

    def fresh(name):
        while name in reserved:
            name = "_" + name
        reserved.add(name)
        return name

    scalar_count = len(program.scalars)
    types = tuple(_dtype(s.dtype) for s in program.slots)
    names = tuple(fresh(f"s{i + 1}") for i in range(len(types)))
    flags = tuple(fresh(f"bound{i + 1}") for i in range(scalar_count, len(types)))
    state = tuple(Port(k, t) for k, t in zip(names, types, strict=True)) + tuple(
        Port(k, BOOL) for k in flags
    )
    initial = (
        tuple(p.name for p in program.scalars)
        + tuple(False if t == BOOL else 0 for t in types[scalar_count:])
        + (False,) * len(flags)
    )
    max_ops = max(len(n.ops) for n in program.nodes)
    temps = [fresh(f"t{i + 1}") for i in range(max_ops)]
    positions = [fresh(f"index{i + 1}") for i in range(max_ops)]

    def read(ref):
        if ref.kind == "literal":
            return ref.value
        table = names if ref.kind == "slot" else temps
        return table[ref.value - 1]

    blocks = []
    for node in program.nodes:
        body = []
        for i, op in enumerate(node.ops):
            args = tuple(map(read, op.args))
            origin = op.span.location(program.source)
            if op.code == "AT":
                vector = program.vectors[op.vector - 1]
                body.append(
                    let(positions[i], INT, "normalize", args[0], vector.length, origin=origin)
                )
                body.append(let(temps[i], INT, "get", vector.name, positions[i], origin=origin))
            else:
                code = _PREDICATES[op.predicate] if op.code == "CMP" else op.code.lower()
                body.append(let(temps[i], _dtype(op.dtype), code, *args, origin=origin))
        action = node.action
        values = tuple(map(read, action.values))
        if action.kind == "RETURN":
            end = Return(values)
        elif action.kind == "BRANCH":
            yes, no = action.targets
            end = Branch(values[0], Edge(f"n{yes}", names + flags), Edge(f"n{no}", names + flags))
        else:
            # All RHS references are to the incoming frame or earlier temps.
            after = list(names + flags)
            for dest, value in zip(action.destinations, values, strict=True):
                after[dest - 1] = value
                if dest > scalar_count:
                    after[len(names) + dest - scalar_count - 1] = True
            end = Edge(f"n{action.targets[0]}", tuple(after))
        blocks.append(
            Block(f"n{node.id}", state, tuple(body), end, node.span.location(program.source))
        )
    fn = Function(program.name, inputs, (Port("result", INT),), Edge("n1", initial), tuple(blocks))
    module = Module(fn.name, (fn,))
    verify(module)
    return module
