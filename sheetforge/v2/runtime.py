"""A deterministic interpreter for verified modules, with optional bounded tracing."""

from dataclasses import dataclass

from ..ir import ForgeError
from .compute import Trap, compute
from .model import Branch, Const, Module, Return
from .types import Array, Value, bind, external
from .verify import verify

DEFAULT_STEPS = 1_000_000
DEFAULT_WORK = 10_000_000
MAX_TRACE_UNITS = 131_072
MAX_INTERFACE = 1_048_576


@dataclass(frozen=True, slots=True)
class Fault:
    function: str
    block: str
    instruction: int | None
    origin: str
    message: str


@dataclass(frozen=True, slots=True)
class Event:
    step: int
    function: str
    block: str
    depth: int
    origin: str
    incoming: tuple[Value, ...]
    status: str
    next_block: str | None
    passed: tuple[Value, ...]
    decision: bool | None


@dataclass(frozen=True, slots=True)
class Run:
    status: str
    outputs: dict
    steps: int
    work: int
    events: tuple[Event, ...]
    trace_truncated: bool
    fault: Fault | None


def _read(ref, env):
    if type(ref) is str:
        return env[ref]
    if type(ref) is Const:
        return ref.value
    return ref


def _units(value):
    if isinstance(value, Array):
        if value.data and isinstance(value.data[0], str):
            return sum(len(v) + 1 for v in value.data)
        return len(value.data)
    return 1 + len(value) if type(value) is str else 1


def value_width(dtype):
    """Work units for one value, including capacity for each text element."""
    return dtype.size * (1 + dtype.width if dtype.kind == "Text" else 1)


def instruction_work(inst):
    """Charge the same declared widths in the interpreter and both Excel planners."""
    return len(inst.args) + sum(value_width(p.type) for p in inst.results)


class Machine:
    """Check a module once. Each run owns its budget, stack and values."""

    def __init__(self, module: Module):
        verify(module)
        self.module = module
        self.functions = {f.name: f for f in module.functions}
        self.blocks = {f.name: {b.name: b for b in f.blocks} for f in module.functions}
        self.main = self.functions[module.entry]
        if (
            sum(value_width(p.type) for p in (*self.main.inputs, *self.main.outputs))
            > MAX_INTERFACE
        ):
            raise ForgeError("Input and output shapes exceed the reference machine capacity.")

    def run(self, values: dict, *, steps=DEFAULT_STEPS, work=DEFAULT_WORK, trace=0) -> Run:
        for name, n, minimum in (("steps", steps, 1), ("work", work, 1), ("trace", trace, 0)):
            if type(n) is not int or not minimum <= n <= 100_000_000:
                raise ForgeError(f"Choose an integer {name} budget in [{minimum}, 100000000].")
        try:
            if (
                type(values) is not dict
                or len(values) != len(self.main.inputs)
                or any(p.name not in values for p in self.main.inputs)
            ):
                raise ForgeError("Supply each input exactly once, with no extra fields.")
            inputs = tuple(bind(p.type, values[p.name], p.name) for p in self.main.inputs)
        except ForgeError as exc:
            return Run(
                "INPUT_ERROR", {}, 0, 0, (), False, Fault(self.main.name, "", None, "", str(exc))
            )
        state = _Execution(self, steps, work, trace)
        try:
            returned = state.invoke(self.main, inputs, 0)
            outputs = {
                p.name: external(v) for p, v in zip(self.main.outputs, returned, strict=True)
            }
            status = "RETURNED"
        except Trap as exc:
            outputs = {}
            status = exc.code
        history = tuple(sorted(state.history, key=lambda event: event.step))
        # Calls finish after their children. If a large caller would exceed the
        # trace budget, do not publish later events without their parent.
        for count, event in enumerate(history):
            if event.step != count + 1:
                history = history[:count]
                break
        return Run(
            status,
            outputs,
            state.steps,
            state.work,
            history,
            trace > 0 and len(history) < state.steps,
            state.fault,
        )


class _Execution:
    def __init__(self, machine, steps, work, trace):
        self.machine = machine
        self.step_limit = steps
        self.work_limit = work
        self.trace_limit = trace
        self.steps = self.work = self.trace_units = 0
        self.fault = None
        self.history = []

    def charge(self, amount):
        if self.work + amount > self.work_limit:
            raise Trap(
                "WORK_LIMIT",
                f"Evaluating this operation would exceed {self.work_limit} work units.",
            )
        self.work += amount

    def record(
        self, step, fn, block, depth, incoming, status, next_block=None, passed=(), decision=None
    ):
        if step > self.trace_limit:
            return
        units = 1 + sum(_units(v) for v in (*incoming, *passed))
        if self.trace_units + units > MAX_TRACE_UNITS:
            self.trace_limit = 0
            return
        self.trace_units += units
        self.history.append(
            Event(
                step,
                fn.name,
                block.name,
                depth,
                block.origin,
                incoming,
                status,
                next_block,
                passed,
                decision,
            )
        )

    def invoke(self, fn, values, depth):
        inputs = {p.name: v for p, v in zip(fn.inputs, values, strict=True)}
        name = fn.entry.target
        incoming = tuple(_read(ref, inputs) for ref in fn.entry.args)
        while True:
            block = self.machine.blocks[fn.name][name]
            if self.steps >= self.step_limit:
                reason = f"Pending {fn.name}.{name} after {self.steps} block visits."
                self.fault = Fault(fn.name, name, None, block.origin, reason)
                raise Trap("STEP_LIMIT", reason)
            self.steps += 1
            step = self.steps
            env = inputs.copy()
            env.update((p.name, v) for p, v in zip(block.params, incoming, strict=True))
            position = None
            origin = block.origin
            try:
                self.charge(1 + len(incoming))
                for ordinal, inst in enumerate(block.body, 1):
                    position = ordinal
                    origin = inst.origin or block.origin
                    args = tuple(_read(ref, env) for ref in inst.args)
                    self.charge(instruction_work(inst))
                    if inst.op == "call":
                        target = self.machine.functions[inst.callee]
                        outputs = self.invoke(target, args, depth + 1)
                    else:
                        try:
                            outputs = compute(inst, args)
                        except IndexError as exc:
                            raise Trap("INDEX_ERROR", str(exc)) from exc
                    # Commit all outputs of one instruction together.
                    env.update((p.name, v) for p, v in zip(inst.results, outputs, strict=True))
            except Trap as exc:
                status = "CALL_FAILED" if self.fault else exc.code
                if self.fault is None:
                    self.fault = Fault(fn.name, name, position, origin, str(exc))
                self.record(step, fn, block, depth, incoming, status)
                raise
            end = block.end
            if type(end) is Return:
                outputs = tuple(_read(ref, env) for ref in end.args)
                self.record(step, fn, block, depth, incoming, "RETURNED", passed=outputs)
                return outputs
            decision = None
            if type(end) is Branch:
                decision = _read(end.condition, env)
                end = end.yes if decision else end.no
            # All edge arguments come from the same frame, even on a self-loop.
            forwarded = tuple(_read(ref, env) for ref in end.args)
            self.record(step, fn, block, depth, incoming, "JUMP", end.target, forwarded, decision)
            name, incoming = end.target, forwarded


def run(module: Module, values: dict, **limits) -> Run:
    return Machine(module).run(values, **limits)
