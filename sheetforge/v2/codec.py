"""Canonical, versioned IR text. One statement per line, without executable syntax."""

import json
from pathlib import Path

from ..inputs import parse_inputs, read_text
from ..ir import ForgeError
from .model import Block, Branch, Const, Edge, Function, Instruction, Module, Port, Return, Type
from .verify import MAX_ARGUMENTS, MAX_BLOCKS, MAX_FUNCTIONS, MAX_INSTRUCTIONS, verify

MAX_IR_BYTES = 4 * 1024 * 1024
_DELIMITERS = frozenset('()[],:<>@=#"')
_DECODER = json.JSONDecoder()


def load_json(path: Path) -> dict:
    """Allow a full v2 array while leaving Python source and legacy limits alone."""
    return parse_inputs(read_text(path, limit=MAX_IR_BYTES), limit=MAX_IR_BYTES)


def _format_arg(ref):
    if isinstance(ref, Const):
        raw = json.dumps(ref.value, ensure_ascii=True) if type(ref.value) is str else str(ref.value)
        return f"{ref.type}({raw})"
    return str(ref)


def _ports(ports):
    return ", ".join(f"{p.name}: {p.type}" for p in ports)


def _args(args):
    return "(" + ", ".join(map(_format_arg, args)) + ")"


def _edge(edge):
    return edge.target + _args(edge.args)


def _origin(location):
    return " @ " + json.dumps(location, ensure_ascii=True) if location else ""


def _lines(module):
    yield f"module {module.version} {module.entry}"
    for fn in module.functions:
        yield ""
        yield f"func {fn.name}({_ports(fn.inputs)}) -> ({_ports(fn.outputs)})"
        yield "  entry " + _edge(fn.entry)
        for b in fn.blocks:
            yield f"  block {b.name}({_ports(b.params)})" + _origin(b.origin)
            for op in b.body:
                name = "call " + op.callee if op.op == "call" else op.op
                yield f"    let {_ports(op.results)} = {name}{_args(op.args)}" + _origin(op.origin)
            end = b.end
            if isinstance(end, Edge):
                yield "    jump " + _edge(end)
            elif isinstance(end, Branch):
                yield f"    branch {_format_arg(end.condition)}, {_edge(end.yes)}, {_edge(end.no)}"
            else:
                yield "    return " + _args(end.args)
        yield "end"


def dumps(module: Module) -> str:
    verify(module)
    lines = []
    size = 0
    for line in _lines(module):
        size += len(line.encode("utf-8")) + 1
        if size > MAX_IR_BYTES:
            raise ForgeError("Serialized IR exceeds the text format budget.")
        lines.append(line)
    return "\n".join(lines) + "\n"


class _Line:
    """Read only the current line. Every successful parse consumes input."""

    def __init__(self, number, line):
        self.line_number = number
        self.line = line
        self.i = 0
        self.skip()

    def fail(self, message):
        raise ForgeError(f"IR text {self.line_number}:{self.i + 1} {message}")

    def skip(self):
        while self.i < len(self.line) and self.line[self.i] in " \t":
            self.i += 1

    def take(self, token):
        if not self.line.startswith(token, self.i):
            return False
        self.i += len(token)
        self.skip()
        return True

    def expect(self, token):
        if not self.take(token):
            self.fail(f"Expected {token!r}.")

    def finish(self):
        if self.i != len(self.line) and self.line[self.i] != "#":
            self.fail("Unexpected trailing content.")

    def atom(self):
        start = self.i
        while self.i < len(self.line):
            c = self.line[self.i]
            if c in _DELIMITERS or c in " \t":
                break
            self.i += 1
        if self.i == start:
            self.fail("Expected a name or literal.")
        value = self.line[start : self.i]
        self.skip()
        return value

    def string(self):
        if not self.line.startswith('"', self.i):
            self.fail("Expected a quoted string.")
        try:
            value, self.i = _DECODER.raw_decode(self.line, self.i)
        except ValueError:
            self.fail("Invalid string escape or unterminated string.")
        self.skip()
        return value

    def number(self, token=None):
        if token is None:
            token = self.atom()
        digits = token[1:] if token.startswith("-") else token
        if len(token) > 12 or not digits.isascii() or not digits.isdecimal():
            self.fail("Expected a small decimal integer.")
        return int(token)

    def comma_list(self, parse, stop, limit=MAX_ARGUMENTS):
        items = []
        if not self.take(stop):
            while True:
                if len(items) >= limit:
                    self.fail("Too many items.")
                items.append(parse())
                if self.take(stop):
                    break
                self.expect(",")
        return tuple(items)

    def dtype(self, kind=None):
        kind = kind or self.atom()
        width = 0
        if self.take("<"):
            if kind not in ("Word", "Text"):
                self.fail("Only Word and Text specify a width.")
            width = self.number()
            self.expect(">")
        shape = ()
        if self.take("["):
            shape = self.comma_list(self.number, "]", 4)
            if not shape:
                self.fail("An array requires at least one dimension.")
        return Type(kind, width, shape)

    def port(self):
        name = self.atom()
        self.expect(":")
        return Port(name, self.dtype())

    def ports(self):
        self.expect("(")
        return self.comma_list(self.port, ")")

    def arg(self):
        first = self.atom()
        if first in ("True", "False"):
            return first == "True"
        if first[0] == "-" or first[0].isdecimal():
            return self.number(first)
        if first in ("Word", "Text", "Int", "Bool") and self.line.startswith(("<", "("), self.i):
            dtype = self.dtype(first)
            self.expect("(")
            if first == "Text":
                data = self.string()
            elif first == "Bool":
                value = self.atom()
                if value not in ("True", "False"):
                    self.fail("Expected True or False.")
                data = value == "True"
            else:
                data = self.number()
            self.expect(")")
            return Const(dtype, data)
        return first

    def args(self):
        self.expect("(")
        return self.comma_list(self.arg, ")")

    def edge(self):
        return Edge(self.atom(), self.args())

    def origin(self):
        return self.string() if self.take("@") else ""

    def instruction(self):
        results = self.comma_list(self.port, "=")
        op = self.atom()
        target = self.atom() if op == "call" else ""
        return Instruction(op, results, self.args(), target, self.origin())


def _parse_lines(source):
    for number, raw in enumerate(source.replace("\r\n", "\n").replace("\r", "\n").split("\n"), 1):
        line = _Line(number, raw)
        if line.i < len(raw) and raw[line.i] != "#":
            yield line.atom(), line
    yield "EOF", _Line(source.count("\n") + 2, "")


def loads(source: str) -> Module:
    try:
        if type(source) is not str or len(source.encode("utf-8")) > MAX_IR_BYTES:
            raise ForgeError("Expected a bounded UTF-8 IR document.")
    except UnicodeError as exc:
        raise ForgeError("Invalid UTF-8 IR document.") from exc
    lines = _parse_lines(source)
    keyword, line = next(lines)
    if keyword != "module":
        line.fail("Expected a module header.")
    version = line.number()
    entry = line.atom()
    line.finish()
    functions = []
    block_count = op_count = 0
    keyword, line = next(lines)
    while keyword == "func":
        if len(functions) >= MAX_FUNCTIONS:
            line.fail("Too many functions.")
        name = line.atom()
        inputs = line.ports()
        line.expect("->")
        outputs = line.ports()
        line.finish()
        keyword, line = next(lines)
        if keyword != "entry":
            line.fail("Expected an entry edge.")
        first = line.edge()
        line.finish()
        blocks = []
        keyword, line = next(lines)
        while keyword == "block":
            block_count += 1
            if block_count > MAX_BLOCKS:
                line.fail("Too many blocks.")
            label = line.atom()
            params = line.ports()
            origin = line.origin()
            line.finish()
            body = []
            keyword, line = next(lines)
            while keyword == "let":
                op_count += 1
                if op_count > MAX_INSTRUCTIONS:
                    line.fail("Too many instructions.")
                body.append(line.instruction())
                line.finish()
                keyword, line = next(lines)
            if keyword == "branch":
                test = line.arg()
                line.expect(",")
                yes = line.edge()
                line.expect(",")
                end = Branch(test, yes, line.edge())
            elif keyword == "jump":
                end = line.edge()
            elif keyword == "return":
                end = Return(line.args())
            else:
                line.fail("Expected jump, branch or return.")
            line.finish()
            blocks.append(Block(label, params, tuple(body), end, origin))
            keyword, line = next(lines)
        if keyword != "end":
            line.fail("Expected a block or end of function.")
        line.finish()
        functions.append(Function(name, inputs, outputs, first, tuple(blocks)))
        keyword, line = next(lines)
    if keyword != "EOF" or line.line:
        line.fail("Expected a function declaration.")
    module = Module(entry, tuple(functions), version)
    verify(module)
    return module


def parse_type(spec: str) -> Type:
    """Use exactly the IR's type syntax in source signatures and region maps."""
    from .types import valid_type

    if type(spec) is not str or len(spec) > 128:
        raise ForgeError("Expected a short type declaration.")
    line = _Line(1, spec)
    dtype = line.dtype()
    if line.i != len(spec) or not valid_type(dtype):
        raise ForgeError(f"Invalid type declaration {spec!r}.")
    return dtype


def load(path: Path) -> Module:
    if not path.is_file():
        raise ForgeError("Expected a regular IR file.")
    with path.open("rb") as stream:
        data = stream.read(MAX_IR_BYTES + 1)
    if len(data) > MAX_IR_BYTES:
        raise ForgeError("IR file exceeds the text format budget.")
    try:
        return loads(data.decode("utf-8-sig"))
    except UnicodeError as exc:
        raise ForgeError("IR files must use UTF-8.") from exc
