"""Small expression trees with a separate integer oracle.

These are data, never strings passed to eval or exec. We render fully
parenthesized Python for the compiler and evaluate the original tree directly.
"""

from dataclasses import dataclass
from random import Random

SEED = 20261219


@dataclass(frozen=True)
class Tree:
    symbol: str
    left: "Tree | None" = None
    right: "Tree | None" = None

    def render(self):
        if not self.left:
            return self.symbol
        if self.symbol == "read":
            return f"v[{self.left.render()}]"
        if self.symbol == "neg":
            return f"(-{self.left.render()})"
        return f"({self.left.render()} {self.symbol} {self.right.render()})"

    def expected(self, data):
        if not self.left:
            return data[self.symbol] if self.symbol in data else int(self.symbol)
        a = self.left.expected(data)
        if self.symbol == "read":
            return data["v"][a]
        if self.symbol == "neg":
            return -a

        b = self.right.expected(data)
        if self.symbol == "+":
            result = a + b
        elif self.symbol == "-":
            result = a - b
        elif self.symbol == "*":
            result = a * b
        elif self.symbol == "//":
            result = divmod(a, b)[0]
        elif self.symbol == "%":
            result = divmod(a, b)[1]
        else:
            raise ValueError("Invalid test input")
        if abs(result) >= 10_000_000:
            raise OverflowError
        return result


def expressions(count):
    rng = Random(SEED)

    def tree(depth):
        if depth == 0 or rng.random() < 0.18:
            return Tree(rng.choice(("x", "y", "x", "y", "-3", "0", "1", "7", "9999999")))
        op = rng.choice(("+", "-", "*", "//", "%", "neg", "read", "read"))
        left = tree(depth - 1)
        return Tree(op, left, None if op in ("neg", "read") else tree(depth - 1))

    for i in range(count):
        yield tree(2 + i % 3)


def inputs():
    return [
        {"x": x, "y": y, "v": [2, -3, 5, 1]}
        for x, y in [(-1, -3), (0, 0), (3, -1), (4, 3), (9999999, 1), (-9999999, -1)]
    ]


def answer(tree, data):
    try:
        return "RETURNED", tree.expected(data)
    except ZeroDivisionError:
        return "ZERO_DIVISION", None
    except IndexError:
        return "INDEX_ERROR", None
    except OverflowError:
        return "INTEGER_RANGE", None
