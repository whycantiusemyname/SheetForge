"""A small independent oracle. The formula generator never consumes its trace."""

import operator
from dataclasses import dataclass

from .inputs import bad_field
from .ir import DEFAULT_STEPS, INT, Op, Program, Span, check_budget, integer
from .verify import verify

_COMPARISONS = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}
_MATH = {
    "NEG": operator.neg,
    "ADD": operator.add,
    "SUB": operator.sub,
    "MUL": operator.mul,
    "FDIV": operator.floordiv,
    "MOD": operator.mod,
    "NOT": operator.not_,
}


@dataclass(frozen=True, slots=True)
class Event:
    step: int
    node: int | None
    next_node: int | None
    slots: tuple[int | bool | None, ...]
    status: str
    result: int | None = None
    decision: bool | None = None
    operation: int | None = None
    fault: Span | None = None
    field: str | None = None


def calculate(op: Op, args, vectors):
    if op.code == "AT":
        # Python indexing is the reference even for negative subscripts.
        return vectors[op.vector - 1][args[0]]
    if op.code == "CMP":
        return _COMPARISONS[op.predicate](*args)
    return _MATH[op.code](*args)


def run(program: Program, values: dict, steps: int = DEFAULT_STEPS) -> list[Event]:
    verify(program)
    check_budget(steps)
    slots = [None] * len(program.slots)
    bad = bad_field(program.params, values)
    if bad is not None:
        return [Event(0, None, None, tuple(slots), "INPUT_ERROR", field=bad)]

    vectors = [tuple(values[p.name]) for p in program.vectors]
    for i, param in enumerate(program.scalars):
        slots[i] = values[param.name]
    pc = program.entry
    events = [Event(0, None, pc, tuple(slots), "RUNNING")]
    for step in range(1, steps + 1):
        node = program.nodes[pc - 1]
        old = tuple(slots)
        temps = []

        def resolve(ref, old=old, temps=temps):
            if ref.kind == "literal":
                return ref.value
            table = old if ref.kind == "slot" else temps
            return table[ref.value - 1]

        for ordinal, op in enumerate(node.ops, 1):
            try:
                value = calculate(op, tuple(map(resolve, op.args)), vectors)
                if op.dtype == INT and not integer(value):
                    raise OverflowError
                temps.append(value)
            except (ZeroDivisionError, IndexError, OverflowError) as exc:
                reason = {
                    ZeroDivisionError: "ZERO_DIVISION",
                    IndexError: "INDEX_ERROR",
                    OverflowError: "INTEGER_RANGE",
                }[type(exc)]
                events.append(Event(step, pc, None, old, reason, operation=ordinal, fault=op.span))
                return events

        action = node.action
        outputs = tuple(map(resolve, action.values))
        decision = None
        if action.kind == "RETURN":
            events.append(Event(step, pc, None, old, "RETURNED", result=outputs[0]))
            break
        if action.kind == "BRANCH":
            decision = outputs[0]
            target = action.targets[0 if decision else 1]
        else:
            for destination, output in zip(action.destinations, outputs, strict=True):
                slots[destination - 1] = output
            target = action.targets[0]
        status = "STEP_LIMIT" if step == steps else "RUNNING"
        events.append(Event(step, pc, target, tuple(slots), status, decision=decision))
        pc = target
    return events
