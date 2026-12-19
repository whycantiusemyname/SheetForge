"""Verify every definition, arm, back edge and signature before execution."""

from graphlib import CycleError, TopologicalSorter
from keyword import iskeyword

from ..ir import ForgeError, integer
from .model import (
    BOOL,
    INT,
    VERSION,
    Block,
    Branch,
    Const,
    Edge,
    Function,
    Instruction,
    Module,
    Port,
    Return,
)
from .rules import check_rule
from .types import valid_scalar, valid_type

MAX_FUNCTIONS = 64
MAX_BLOCKS = 2048
MAX_INSTRUCTIONS = 16384
MAX_ARGUMENTS = 256
MAX_PORTS = 128
MAX_CALL_DEPTH = 32
MAX_NAME = 128
MAX_ORIGIN = 512
MAX_OPERANDS = 131072


def _require(test, reason):
    if not test:
        raise ForgeError(reason)


def _name(s):
    return type(s) is str and len(s) <= MAX_NAME and s.isidentifier() and not iskeyword(s)


def _origin(s):
    _require(
        type(s) is str and len(s) <= MAX_ORIGIN and (not s or s.isprintable()),
        "Expected a short, printable source location.",
    )


def _sequence(items, limit, what):
    _require(
        type(items) is tuple and len(items) <= limit,
        f"Expected an immutable list of at most {limit} {what}.",
    )


def _table(items, kind):
    table = {}
    for item in items:
        _require(type(item) is kind and _name(item.name), f"Invalid {kind.__name__} declaration.")
        _require(item.name not in table, f"Duplicate {kind.__name__} name {item.name}.")
        table[item.name] = item
    return table


def _ports(items):
    _sequence(items, MAX_PORTS, "ports")
    ports = _table(items, Port)
    for port in items:
        _require(valid_type(port.type), f"Invalid type for {port.name}.")
    return {name: port.type for name, port in ports.items()}


def _resolve(ref, env):
    if type(ref) is str:
        _require(_name(ref), "Invalid value name.")
        _require(
            ref in env, f"Unknown or forward reference {ref}. Pass values explicitly on edges."
        )
        return env[ref]
    if type(ref) is bool:
        return BOOL
    if integer(ref):
        return INT
    if type(ref) is Const and valid_type(ref.type) and not ref.type.shape:
        _require(valid_scalar(ref.type, ref.value), "Constant is outside its declared type.")
        return ref.type
    raise ForgeError("Expected a local name or a typed scalar literal.")


def verify(module: Module) -> None:
    _require(
        type(module) is Module and type(module.version) is int and module.version == VERSION,
        "Expected a SheetForge v2 module.",
    )
    _sequence(module.functions, MAX_FUNCTIONS, "functions")
    functions = _table(module.functions, Function)
    _require(_name(module.entry) and module.entry in functions, "Unknown entry function.")
    for fn in functions.values():
        _ports(fn.inputs)
        _ports(fn.outputs)
        _require(fn.outputs, f"{fn.name} must declare at least one result.")
    checker = _Checker(functions)
    for fn in functions.values():
        try:
            checker.function(fn)
        except ForgeError as exc:
            raise ForgeError(f"Invalid IR in {fn.name}. {exc}") from exc
    # Edges are caller -> dependencies. A cycle would need unbounded call state.
    try:
        order = tuple(TopologicalSorter(checker.calls).static_order())
    except CycleError as exc:
        raise ForgeError(
            "Recursive calls are unsupported. Use a loop with explicit state."
        ) from exc
    depth = {}
    for name in order:
        depth[name] = 1 + max((depth[c] for c in checker.calls[name]), default=0)
        _require(depth[name] <= MAX_CALL_DEPTH, "Call chain exceeds the reference execution limit.")


class _Checker:
    def __init__(self, functions):
        self.functions = functions
        self.calls = {name: set() for name in functions}
        self.blocks = self.instructions = self.operands = 0

    def args(self, items, env):
        _sequence(items, MAX_ARGUMENTS, "operands")
        self.operands += len(items)
        _require(self.operands <= MAX_OPERANDS, "Too many operands in the module.")
        return tuple(_resolve(ref, env) for ref in items)

    def function(self, fn):
        _sequence(fn.blocks, MAX_BLOCKS, "blocks")
        self.blocks += len(fn.blocks)
        _require(self.blocks <= MAX_BLOCKS, "Too many blocks in the module.")
        blocks = _table(fn.blocks, Block)
        inputs = _ports(fn.inputs)
        params = {}
        for b in blocks.values():
            _origin(b.origin)
            params[b.name] = _ports(b.params)
            _require(
                inputs.keys().isdisjoint(params[b.name]), f"{b.name} shadows a function input."
            )

        def edge(target, env):
            _require(
                type(target) is Edge and _name(target.target) and target.target in blocks,
                "Edge targets an unknown block.",
            )
            actual = self.args(target.args, env)
            _require(
                actual == tuple(params[target.target].values()),
                f"Edge to {target.target} has the wrong arity, type or shape.",
            )
            return target.target

        first = edge(fn.entry, inputs)
        successors = {}
        for block in blocks.values():
            env = {**inputs, **params[block.name]}
            _sequence(block.body, MAX_INSTRUCTIONS, "instructions")
            self.instructions += len(block.body)
            _require(self.instructions <= MAX_INSTRUCTIONS, "Too many instructions in the module.")
            for pos, inst in enumerate(block.body, 1):
                try:
                    self.instruction(inst, env, fn)
                except ForgeError as exc:
                    raise ForgeError(f"{block.name} instruction {pos}. {exc}") from exc
            end = block.end
            try:
                if type(end) is Edge:
                    successors[block.name] = (edge(end, env),)
                elif type(end) is Branch:
                    _require(_resolve(end.condition, env) == BOOL, "Branch condition must be Bool.")
                    successors[block.name] = (edge(end.yes, env), edge(end.no, env))
                elif type(end) is Return:
                    _require(
                        self.args(end.args, env) == tuple(p.type for p in fn.outputs),
                        "Return signature does not match the function outputs.",
                    )
                    successors[block.name] = ()
                else:
                    raise ForgeError("Missing or invalid block terminator.")
            except ForgeError as exc:
                raise ForgeError(f"{block.name} terminator. {exc}") from exc
        seen = set()
        stack = [first]
        while stack:
            name = stack.pop()
            if name not in seen:
                seen.add(name)
                stack.extend(successors[name])
        for name in blocks:
            _require(name in seen, f"Unreachable block {name}.")

    def instruction(self, inst, env, fn):
        _require(
            type(inst) is Instruction
            and type(inst.op) is str
            and len(inst.op) <= 32
            and type(inst.callee) is str,
            "Malformed instruction.",
        )
        _origin(inst.origin)
        results = _ports(inst.results)
        _require(
            env.keys().isdisjoint(results), "An SSA definition would overwrite a visible name."
        )
        args = self.args(inst.args, env)
        if inst.op == "call":
            _require(_name(inst.callee) and inst.callee in self.functions, "Unknown callee.")
            callee = self.functions[inst.callee]
            _require(
                args == tuple(p.type for p in callee.inputs), "Call argument signature mismatch."
            )
            _require(
                tuple(results.values()) == tuple(p.type for p in callee.outputs),
                "Call result signature mismatch.",
            )
            self.calls[fn.name].add(callee.name)
        else:
            _require(not inst.callee, "Only a call can specify a callee.")
            check_rule(inst, args)
        env.update(results)
