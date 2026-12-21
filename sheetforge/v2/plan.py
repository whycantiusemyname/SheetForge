"""Partial evaluation of verified IR. Only declared shapes and literals are static."""

from ..ir import ForgeError
from .bounded import expand
from .joins import joins
from .layout import (
    FIRST_INPUT,
    MAX_BLOCK_VISITS,
    MAX_EXCEL_STEPS,
    MAX_HELPER_ROWS,
    MAX_ROWS,
    BudgetExceeded,
    Plan,
    Unsupported,
    regions,
)
from .lowering import Lowering, read
from .model import Branch, Module, Return
from .runtime import instruction_work
from .verify import verify


class _Planner(Lowering):
    def __init__(self, module):
        super().__init__()
        self.functions = {fn.name: fn for fn in module.functions}
        self.blocks = {fn.name: {b.name: b for b in fn.blocks} for fn in module.functions}
        self.joins = {}
        self.visits = 0
        # Defer a write only when every use is a scalar read in this same block.
        # Whole-array results, transfers, helper calls and complex control flow
        # retain the original eager layout and its established sharing behavior.
        for fn in module.functions:
            for block in fn.blocks:
                end = block.end
                escaped = (
                    end.yes.args + end.no.args + (end.condition,)
                    if isinstance(end, Branch)
                    else end.args
                )
                for index, inst in enumerate(block.body):
                    if inst.op != "set":
                        continue
                    name = inst.results[0].name
                    if name in escaped:
                        continue
                    uses = [
                        (consumer, axis)
                        for consumer in block.body[index + 1 :]
                        for axis, arg in enumerate(consumer.args)
                        if arg == name
                    ]
                    if all(consumer.op == "get" and axis == 0 for consumer, axis in uses):
                        self.defer_writes.add(id(inst))

    def invoke(self, name, args):
        fn = self.functions[name]
        inputs = {p.name: v for p, v in zip(fn.inputs, args, strict=True)}
        initial = tuple(read(a, inputs) for a in fn.entry.args)
        return self.walk(name, inputs, fn.entry.target, initial, None, ())

    def visit(self, name, label):
        self.visits += 1
        if self.visits > MAX_BLOCK_VISITS:
            raise BudgetExceeded(
                f"Static expansion exceeds {MAX_BLOCK_VISITS} block visits at {name}.{label}."
            )
        block = self.blocks[name][label]
        self.charge(1 + len(block.params))
        return block

    def walk(self, name, inputs, label, incoming, stop, active):
        while label != stop:
            block = self.visit(name, label)
            env = inputs.copy()
            env.update((p.name, v) for p, v in zip(block.params, incoming, strict=True))
            location = block.origin or f"{name}.{label}"
            for inst in block.body:
                self.origin = inst.origin or location
                args = tuple(read(a, env) for a in inst.args)
                self.charge(instruction_work(inst))
                if inst.op == "call":
                    results = self.invoke(inst.callee, args)
                else:
                    results = (self.operation(inst, args),)
                env.update((p.name, v) for p, v in zip(inst.results, results, strict=True))
            end = block.end
            if isinstance(end, Return):
                if stop is not None:
                    raise Unsupported(f"Unable to join control paths at {location}.")
                return tuple(read(a, env) for a in end.args)
            if isinstance(end, Branch):
                condition = read(end.condition, env)
                if type(condition) is not bool:
                    if label in active and condition not in self.bounded_tests:
                        raise Unsupported(
                            f"Input-dependent loop at {location}. Use --steps N for bounded Excel."
                        )
                    if len(active) >= 32:
                        raise BudgetExceeded(
                            f"Too many nested formula selections at {location}. "
                            "Use --steps N for bounded Excel."
                        )
                    if name not in self.joins:
                        self.joins[name] = joins(self.functions[name])
                    join = self.joins[name][label]
                    # Compile the two arms using independent fault chains. Their
                    # first common continuation is emitted exactly once.
                    prior = self.state
                    values = []
                    states = []
                    for edge in (end.yes, end.no):
                        self.state = prior
                        params = tuple(read(a, env) for a in edge.args)
                        values.append(
                            self.walk(name, inputs, edge.target, params, join, (*active, label))
                        )
                        states.append(self.state)
                    self.origin = location
                    self.merge_status(condition, *states)
                    incoming = tuple(
                        self.select(condition, a, b) for a, b in zip(*values, strict=True)
                    )
                    if join is None:
                        return incoming
                    label = join
                    continue
                end = end.yes if condition else end.no
            label = end.target
            incoming = tuple(read(a, env) for a in end.args)
        return incoming


def plan(
    module: Module,
    *,
    bitmap: str | None = None,
    steps: int | None = None,
    max_rows: int | None = None,
) -> Plan:
    """The API deliberately accepts no input values. Never specialize to a sample."""
    verify(module)
    if steps is not None and (type(steps) is not int or not 1 <= steps <= MAX_EXCEL_STEPS):
        raise ForgeError(f"Choose an integer Excel step budget in [1, {MAX_EXCEL_STEPS}].")
    planner = _Planner(module)
    if max_rows is not None:
        if type(max_rows) is not int or not 1 <= max_rows <= MAX_HELPER_ROWS:
            raise ForgeError(f"Choose an integer helper row limit in [1, {MAX_HELPER_ROWS}].")
        planner.row_limit = max_rows
    fn = planner.functions[module.entry]
    inputs, first = regions(fn.inputs, FIRST_INPUT)
    outputs, _ = regions(fn.outputs, first + 2)
    image = None
    if bitmap is not None:
        image = next((r for r in outputs if r.port.name == bitmap), None)
        if not image or len(image.port.type.shape) != 2:
            raise Unsupported("Select a named two-dimensional result for the bitmap.")
        if len(inputs) != 1 or inputs[0].port.type.shape:
            raise Unsupported("The bitmap view currently needs one scalar input.")
        if max(image.width, image.height) > 64:
            raise BudgetExceeded("The bitmap view fits up to 64 by 64 cells.")
    if sum(r.port.type.size for r in (*inputs, *outputs)) > MAX_ROWS:
        raise BudgetExceeded("Too many visible input and result cells.")
    refs = tuple(planner.input(r) for r in inputs)
    results = (
        planner.invoke(module.entry, refs) if steps is None else expand(planner, fn, refs, steps)
    )
    results = tuple(planner.materialize(value) for value in results)
    return Plan(
        module.entry,
        inputs,
        outputs,
        tuple(planner.rows),
        results,
        planner.state,
        planner.visits,
        planner.work,
        image,
        steps,
    )
