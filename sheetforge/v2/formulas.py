"""A1 locations and a small strict formula grammar. No workbook evaluation."""

import re
from dataclasses import dataclass

from ..ir import ForgeError

_ADDRESS = re.compile(r"\$?([A-Z]{1,3})\$?([1-9][0-9]{0,6})", re.ASCII)
_TOKEN = re.compile(r"\$?[A-Z]{1,3}\$?[0-9]+|[A-Z]+|[0-9]+|<=|<>|>=|[^ \t\r\n]")
_PRECEDENCE = {"=": 1, "<>": 1, "<": 1, ">": 1, "<=": 1, ">=": 1, "+": 2, "-": 2, "*": 3, "/": 3}
MAX_CELLS = 4096
MAX_TOKENS = 512
MAX_DEPTH = 48


def address(value):
    match = _ADDRESS.fullmatch(value.upper()) if type(value) is str and value.isascii() else None
    if not match:
        raise ForgeError(f"Expected a single A1 cell, got {value!r}.")
    letters, number = match.groups()
    col = 0
    for char in letters:
        col = col * 26 + ord(char) - ord("A") + 1
    row = int(number)
    if col > 16384 or row > 1048576:
        raise ForgeError(f"Cell {value} is outside the worksheet.")
    return row, col


def a1(row, col):
    tail = ""
    while col:
        col, remainder = divmod(col - 1, 26)
        tail = chr(65 + remainder) + tail
    return tail + str(row)


@dataclass(frozen=True)
class Area:
    height: int
    width: int
    cells: tuple[str, ...]


def area(spec):
    if type(spec) is not str or len(spec) > 40 or spec.count(":") > 1:
        raise ForgeError("Expected a cell or a rectangular range.")
    start, _, stop = spec.partition(":")
    r, c = address(start)
    last_r, last_c = address(stop if ":" in spec else start)
    height, width = last_r - r + 1, last_c - c + 1
    if min(height, width) < 1 or height * width > MAX_CELLS:
        raise ForgeError(f"Range {spec} must be ordered and fit in {MAX_CELLS} cells.")
    cells = tuple(a1(y, x) for y in range(r, last_r + 1) for x in range(c, last_c + 1))
    return Area(height, width, cells)


@dataclass(frozen=True, slots=True)
class Expr:
    op: str
    args: tuple = ()


def parse(formula):
    """Parse one invariant-English formula at its stored position, without copying it."""
    if (
        type(formula) is not str
        or not formula.startswith("=")
        or len(formula) > 8192
        or not formula.isascii()
    ):
        raise ForgeError("Expected an ASCII A1 formula starting with =.")
    tokens = _TOKEN.findall(formula[1:].upper())
    if len(tokens) > MAX_TOKENS:
        raise ForgeError(f"Formula exceeds {MAX_TOKENS} tokens.")
    tokens.append("")
    index = 0

    def take(expected=None):
        nonlocal index
        token = tokens[index]
        if not token or expected and token != expected:
            raise ForgeError(f"Expected {expected or 'an expression'} at token {index + 1}.")
        index += 1
        return token

    def expression(minimum=1, depth=0):
        if depth > MAX_DEPTH:
            raise ForgeError("The formula is nested too deeply.")
        token = take()
        if token == "(":
            left = expression(1, depth + 1)
            take(")")
        elif token in ("+", "-"):
            left = Expr("positive" if token == "+" else "neg", (expression(4, depth + 1),))
        elif token.isdigit():
            if len(token) > 8:
                raise ForgeError("Oversized integer literal.")
            left = Expr("value", (int(token),))
        elif _ADDRESS.fullmatch(token):
            if tokens[index] == ":":
                take(":")
                token += ":" + take()
            left = Expr("region", (area(token),))
        elif token in ("TRUE", "FALSE"):
            if tokens[index] == "(":
                take("(")
                take(")")
            left = Expr("value", (token == "TRUE",))
        elif token.isalpha():
            take("(")
            children = [expression(1, depth + 1)]
            while tokens[index] == ",":
                take(",")
                children.append(expression(1, depth + 1))
            take(")")
            left = Expr(token, tuple(children))
        else:
            raise ForgeError(f"Unsupported formula token {token!r}.")
        while _PRECEDENCE.get(tokens[index], 0) >= minimum:
            operator = take()
            left = Expr(operator, (left, expression(_PRECEDENCE[operator] + 1, depth + 1)))
        return left

    result = expression()
    if tokens[index]:
        raise ForgeError(f"Unexpected formula token {tokens[index]!r}.")
    return result
