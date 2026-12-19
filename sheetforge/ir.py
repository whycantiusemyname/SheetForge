"""Typed, address-free records shared by the interpreter and spreadsheet backend."""

from dataclasses import dataclass

MAX_INT = 9_999_999
MAX_VECTOR = 32
MAX_SLOTS = 16
MAX_VECTORS = 4
MAX_NODES = 64
MAX_BYTES = 32 * 1024
MAX_STEPS = 1024
MAX_OPERATIONS = 256
DEFAULT_STEPS = 128
VERSION = 1

INT, BOOL = "Int", "Bool"
PREDICATES = ("==", "!=", "<", "<=", ">", ">=")
BINARY = ("ADD", "SUB", "MUL", "FDIV", "MOD")


class ForgeError(ValueError):
    """An actionable error safe to show to the caller without a traceback."""


@dataclass(frozen=True, slots=True)
class Span:
    line: int
    start: int
    end_line: int
    end: int

    def location(self, source: str) -> str:
        prefix = source.split("\n")[self.line - 1].encode("utf-8")[: self.start]
        return f"{self.line}:{1 + len(prefix.decode('utf-8'))}"

    def excerpt(self, source: str) -> str:
        lines = source.split("\n")[self.line - 1 : self.end_line]
        parts = [s.encode("utf-8") for s in lines]
        parts[-1] = parts[-1][: self.end]
        parts[0] = parts[0][self.start :]
        return b"\n".join(parts).decode("utf-8")


@dataclass(frozen=True, slots=True)
class Parameter:
    name: str
    length: int = 0  # Zero denotes a scalar. Vectors are always nonempty.


@dataclass(frozen=True, slots=True)
class Slot:
    name: str
    dtype: str


@dataclass(frozen=True, slots=True)
class Ref:
    kind: str  # literal, slot or temp
    value: int | bool  # One-based ID for a slot or temporary
    span: Span


@dataclass(frozen=True, slots=True)
class Op:
    code: str
    args: tuple[Ref, ...]
    dtype: str
    span: Span
    predicate: str = ""
    vector: int = 0  # One-based index into Program.vectors for AT only


@dataclass(frozen=True, slots=True)
class Action:
    kind: str
    values: tuple[Ref, ...]
    targets: tuple[int, ...] = ()
    destinations: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class Node:
    id: int
    span: Span
    ops: tuple[Op, ...]
    action: Action


@dataclass(frozen=True, slots=True)
class Program:
    name: str
    params: tuple[Parameter, ...]
    slots: tuple[Slot, ...]
    nodes: tuple[Node, ...]
    source: str
    entry: int = 1
    version: int = VERSION

    @property
    def vectors(self) -> tuple[Parameter, ...]:
        return tuple(p for p in self.params if p.length)

    @property
    def scalars(self) -> tuple[Parameter, ...]:
        return tuple(p for p in self.params if not p.length)


def integer(value: object) -> bool:
    return type(value) is int and -MAX_INT <= value <= MAX_INT


def check_budget(steps: int) -> None:
    if type(steps) is not int or not 1 <= steps <= MAX_STEPS:
        raise ForgeError(f"Choose a step budget between 1 and {MAX_STEPS}.")
