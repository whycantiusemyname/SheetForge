"""Scalar domains and row-major immutable array values for the reference machine."""

from dataclasses import dataclass

from ..ir import ForgeError, integer
from .model import Type

MAX_RANK = 4
MAX_DIMENSION = 65_536
MAX_ELEMENTS = 65_536
MAX_TEXT = 4_096
MAX_WORD_BITS = 32


def valid_type(t: Type) -> bool:
    if (
        type(t) is not Type
        or type(t.kind) is not str
        or type(t.width) is not int
        or type(t.shape) is not tuple
        or len(t.shape) > MAX_RANK
    ):
        return False
    if (
        not all(type(n) is int and 1 <= n <= MAX_DIMENSION for n in t.shape)
        or t.size > MAX_ELEMENTS
    ):
        return False
    if t.kind in ("Int", "Bool"):
        return t.width == 0
    if t.kind == "Word":
        return 1 <= t.width <= MAX_WORD_BITS
    # Bound the total storage for arrays of text, even at maximum capacity.
    return t.kind == "Text" and 1 <= t.width <= MAX_TEXT and t.size * t.width <= MAX_ELEMENTS


def valid_scalar(t: Type, value: object) -> bool:
    if t.kind == "Int":
        return integer(value)
    if t.kind == "Bool":
        return type(value) is bool
    if t.kind == "Word":
        return type(value) is int and 0 <= value < (1 << t.width)
    return (
        t.kind == "Text"
        and type(value) is str
        and len(value) <= t.width
        and all(not 0xD800 <= ord(c) <= 0xDFFF for c in value)
    )


type Scalar = int | bool | str


@dataclass(frozen=True, slots=True)
class Array:
    """A persistent array. Mutations cannot alter inputs or earlier snapshots."""

    shape: tuple[int, ...]
    data: tuple[Scalar, ...]

    def offset(self, indices: tuple[int, ...]) -> int:
        flat = 0
        for index, extent in zip(indices, self.shape, strict=True):
            if not 0 <= index < extent:
                raise IndexError(f"Index {index} outside [0, {extent}).")
            flat = flat * extent + index
        return flat

    def updated(self, indices: tuple[int, ...], value: Scalar) -> "Array":
        i = self.offset(indices)
        return Array(self.shape, self.data[:i] + (value,) + self.data[i + 1 :])

    def nested(self):
        """Return a fresh JSON-compatible value with the declared shape."""
        items = list(self.data)
        for n in reversed(self.shape[1:]):
            items = [items[i : i + n] for i in range(0, len(items), n)]
        return items


type Value = Scalar | Array


def bind(t: Type, value: object, path: str) -> Value:
    """Validate every coordinate before exposing any input to execution."""
    if not t.shape:
        if not valid_scalar(t, value):
            raise ForgeError(f"{path} requires {t}.")
        return value
    flat = []
    element = t.element

    def visit(item, depth, place):
        if depth == len(t.shape):
            if not valid_scalar(element, item):
                raise ForgeError(f"{place} requires {element}.")
            flat.append(item)
            return
        n = t.shape[depth]
        if type(item) not in (list, tuple) or len(item) != n:
            raise ForgeError(f"{place} requires {n} elements.")
        for i, child in enumerate(item):
            visit(child, depth + 1, f"{place}[{i}]")

    visit(value, 0, path)
    return Array(t.shape, tuple(flat))


def external(value: Value):
    return value.nested() if isinstance(value, Array) else value
