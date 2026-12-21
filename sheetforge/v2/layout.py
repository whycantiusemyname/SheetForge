"""Resource limits and worksheet coordinates for the static Excel target."""

from dataclasses import dataclass
from math import prod

from ..ir import ForgeError
from .formulas import a1
from .model import Port
from .types import Array

MAX_ROWS = 240_000
MAX_HELPER_ROWS = 400_000
MAX_BLOCK_VISITS = 400_000
MAX_FORMULA = 4096
CHOOSE_LIMIT = 128
MAX_EXCEL_STEPS = 4096
MAX_WORK = 30_000_000
FIRST_CALC = 5
FIRST_INPUT = 8


class Unsupported(ForgeError):
    """The module is valid but the static Excel target lacks this feature."""


class BudgetExceeded(ForgeError):
    """A supported lowering would exceed the selected resource envelope."""


@dataclass(frozen=True, slots=True)
class Region:
    port: Port
    first: int
    height: int
    width: int

    def cells(self):
        return tuple(
            a1(y, x)
            for y in range(self.first, self.first + self.height)
            for x in range(3, 3 + self.width)
        )

    @property
    def span(self):
        return f"{a1(self.first, 3)}:{a1(self.first + self.height - 1, self.width + 2)}"


def regions(ports, first):
    result = []
    for p in ports:
        t = p.type
        if t.kind == "Text" and (t.shape or t.width > 128):
            raise Unsupported(
                f"Static Excel supports numeric or Boolean arrays through rank 4 and "
                f"scalar ASCII text up to 128 characters. {p.name} is {t}."
            )
        height = prod(t.shape[:-1]) if len(t.shape) >= 2 else t.shape[0] if t.shape else 1
        width = t.shape[-1] if len(t.shape) >= 2 else 1
        if width > 64 or first + height > MAX_ROWS:
            raise BudgetExceeded(f"Region {p.name} exceeds the static worksheet dimensions.")
        result.append(Region(p, first, height, width))
        first += height + 1
    return tuple(result), first


@dataclass(frozen=True, slots=True)
class Row:
    op: str
    value: str
    status: str
    origin: str


@dataclass(frozen=True, slots=True)
class Plan:
    name: str
    inputs: tuple[Region, ...]
    outputs: tuple[Region, ...]
    rows: tuple[Row, ...]
    results: tuple
    status: str
    visits: int
    work: int
    bitmap: Region | None = None
    steps: int | None = None

    @property
    def readouts(self):
        return tuple(r for r in self.outputs if not r.port.type.shape)[:5]

    @property
    def count(self):
        helpers = sum(bool(r.value) + bool(r.status) for r in self.rows)
        extra = 2 + self.bitmap.port.type.size + len(self.readouts) if self.bitmap else 0
        return helpers + 1 + sum(r.port.type.size for r in self.outputs) + extra

    @property
    def width(self):
        return max(7, *(r.width + 2 for r in (*self.inputs, *self.outputs)))


@dataclass(frozen=True, slots=True)
class TextValue:
    """A text literal or a typed calculation-cell reference, never an ambiguous string."""

    value: str
    capacity: int
    reference: bool = False


def atom(arg):
    if isinstance(arg, TextValue):
        if arg.reference:
            return arg.value
        # Excel decodes OOXML _xHHHH_ sequences even inside quoted formulas.
        # XlsxWriter also expands names like FILTER( inside those quotes.
        # Split the tokens so only Excel's concatenated result contains them.
        literal = arg.value.replace('"', '""')
        safe = literal.replace("_x", '_"&"x').replace("(", '"&"(')
        return f'("{safe}")' if safe != literal else f'"{literal}"'

    if type(arg) is bool:
        return "TRUE()" if arg else "FALSE()"
    if type(arg) is int:
        return str(arg) if arg >= 0 else f"({arg})"
    return arg


def elements(value):
    return value.data if isinstance(value, Array) else (value,)


def symbolic(value):
    return any(type(x) is str or isinstance(x, TextValue) and x.reference for x in elements(value))
