"""Frozen IR records. Scalar names have block scope, inputs have function scope.

Operands are names, Int literals, Bool literals or explicitly typed constants.
All edges, including the external entry, pass arguments simultaneously.
There are deliberately no cell addresses, step budgets or rendering hints here.
"""

from dataclasses import dataclass
from math import prod

VERSION = 2


@dataclass(frozen=True, slots=True)
class Type:
    kind: str
    width: int = 0
    shape: tuple[int, ...] = ()

    @property
    def size(self) -> int:
        return prod(self.shape)

    @property
    def element(self) -> "Type":
        return Type(self.kind, self.width)

    def __str__(self):
        base = self.kind if not self.width else f"{self.kind}<{self.width}>"
        return base if not self.shape else f"{base}[{','.join(map(str, self.shape))}]"


INT = Type("Int")
BOOL = Type("Bool")


def word(bits: int) -> Type:
    return Type("Word", bits)


def text(capacity: int) -> Type:
    return Type("Text", capacity)


def array(element: Type, *shape: int) -> Type:
    """Prefix dimensions. An array of three vectors of four is a 3 by 4 matrix."""
    return Type(element.kind, element.width, (*shape, *element.shape))


@dataclass(frozen=True, slots=True)
class Port:
    name: str
    type: Type


@dataclass(frozen=True, slots=True)
class Const:
    """Use for Word and Text literals. Array construction is an explicit operation."""

    type: Type
    value: int | bool | str


type Arg = str | bool | int | Const


@dataclass(frozen=True, slots=True)
class Instruction:
    op: str
    results: tuple[Port, ...]
    args: tuple[Arg, ...]
    callee: str = ""
    origin: str = ""


def let(name: str, dtype: Type, op: str, *args: Arg, origin: str = "") -> Instruction:
    return Instruction(op, (Port(name, dtype),), args, origin=origin)


def call(name: str, results: tuple[Port, ...], *args: Arg, origin: str = "") -> Instruction:
    return Instruction("call", results, args, name, origin)


@dataclass(frozen=True, slots=True)
class Edge:
    target: str
    args: tuple[Arg, ...] = ()


@dataclass(frozen=True, slots=True)
class Branch:
    condition: Arg
    yes: Edge
    no: Edge


@dataclass(frozen=True, slots=True)
class Return:
    args: tuple[Arg, ...]


@dataclass(frozen=True, slots=True)
class Block:
    name: str
    params: tuple[Port, ...]
    body: tuple[Instruction, ...]
    end: Edge | Branch | Return
    origin: str = ""


@dataclass(frozen=True, slots=True)
class Function:
    name: str
    inputs: tuple[Port, ...]
    outputs: tuple[Port, ...]
    entry: Edge
    blocks: tuple[Block, ...]


@dataclass(frozen=True, slots=True)
class Module:
    entry: str
    functions: tuple[Function, ...]
    version: int = VERSION
