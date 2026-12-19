"""Compile an explicit block-visit budget to an acyclic Excel calculation.

At a given visit only one path can be live for an input. Merge paths reaching
the same block with the same return addresses before expanding the next visit.
The formulas for the other paths must neither publish values nor raise faults.
"""

from .layout import atom
from .lowering import error_if, read, zeros
from .model import Branch, Return
from .runtime import DEFAULT_WORK, value_width


def _bound(ports, values):
    return {p.name: v for p, v in zip(ports, values, strict=True)}


def _schedule(p, pending, gate, stack, scopes, name, edge, env):
    """Save an edge's *simultaneous* arguments and all suspended callers."""
    fn = p.functions[name]
    block = p.blocks[name][edge.target]
    inputs = {q.name: env[q.name] for q in fn.inputs}
    inputs.update(_bound(block.params, (read(a, env) for a in edge.args)))
    frames = (*scopes, inputs)
    key = (*stack, (name, edge.target, 0))
    p.charge(1 + sum(map(len, frames)))
    if key in pending:
        other, saved = pending[key]
        # A call site determines exactly which locals exist before that call.
        frames = tuple(
            a if a is b else {k: p.select(gate, a[k], b[k]) for k in a}
            for a, b in zip(frames, saved, strict=True)
        )
        gate = p.cell("reach", f"OR({atom(gate)},{atom(other)})")
    pending[key] = gate, frames


def _advance(p, pending, stack, gate, frames, returned):
    """Enter one block, resuming callers without charging a second entry."""
    name, label, start = stack[-1]
    block = p.visit(name, label)
    previous = p.state
    while True:
        stack, frames, env = stack[:-1], frames[:-1], frames[-1].copy()
        location = block.origin or f"{name}.{label}"
        for index in range(start, len(block.body)):
            inst = block.body[index]
            p.origin = inst.origin or location
            args = tuple(read(a, env) for a in inst.args)
            if inst.op == "call":
                fn = p.functions[inst.callee]
                p.charge(len(args) + sum(value_width(q.type) for q in fn.outputs))
                # The next visit belongs to the callee. Keep the partial caller
                # frame so its suffix can resume in the callee's returning visit.
                if gate is not True:
                    p.merge_status(gate, p.state, previous)
                resume = (*stack, (name, label, index + 1))
                _schedule(
                    p,
                    pending,
                    gate,
                    resume,
                    (*frames, env),
                    fn.name,
                    fn.entry,
                    _bound(fn.inputs, args),
                )
                return returned
            env[inst.results[0].name] = p.operation(inst, args)
        p.origin = location
        end = block.end
        if not isinstance(end, Return) or not stack:
            break
        args = tuple(read(a, env) for a in end.args)
        name, label, start = stack[-1]
        block = p.blocks[name][label]
        caller = frames[-1].copy()
        caller.update(_bound(block.body[start - 1].results, args))
        frames = (*frames[:-1], caller)

    if gate is not True:
        p.merge_status(gate, p.state, previous)
    if isinstance(end, Return):
        values = tuple(read(a, env) for a in end.args)
        if returned is None:
            return values
        return tuple(p.select(gate, a, b) for a, b in zip(values, returned, strict=True))
    if isinstance(end, Branch):
        condition = read(end.condition, env)
        if type(condition) is not bool:
            yes = condition if gate is True else p.cell("reach", f"AND({gate},{condition})")
            no = p.cell("reach", f"IF({condition},FALSE(),{atom(gate)})")
            _schedule(p, pending, yes, stack, frames, name, end.yes, env)
            _schedule(p, pending, no, stack, frames, name, end.no, env)
            return returned
        end = end.yes if condition else end.no
    _schedule(p, pending, gate, stack, frames, name, end, env)
    return returned


def expand(planner, fn, inputs, steps):
    # Charge all possible visits together, including call results. The planning
    # budget then upper-bounds the interpreter's work on any one active path.
    planner.work_limit = min(planner.work_limit, DEFAULT_WORK)
    pending = {}
    _schedule(planner, pending, True, (), (), fn.name, fn.entry, _bound(fn.inputs, inputs))
    result = None
    for _ in range(steps):
        if not pending:
            break
        active, pending = pending, {}
        for stack, (gate, frames) in active.items():
            result = _advance(planner, pending, stack, gate, frames, result)
    # A limit is a fault only if the selected execution still has work. Earlier
    # input or arithmetic failures take precedence and every failed output blanks.
    for stack, (gate, _) in pending.items():
        name, label, _ = stack[-1]
        planner.origin = f"{name}.{label}"
        planner.cell("step limit", "0", error_if(atom(gate), "STEP_LIMIT"))
    return result if result is not None else tuple(zeros(port.type) for port in fn.outputs)
