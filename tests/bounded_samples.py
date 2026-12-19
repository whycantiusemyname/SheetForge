"""Deterministic sample programs for both XML evaluation and desktop Excel."""

import json
import random

from sheetforge.v2 import compile_python
from tests.support import EXAMPLES

SAMPLES = EXAMPLES / "v2"

EUCLID = """def euclid(a: int, b: int):
    while b != 0:
        a, b = b, a % b
    return a
"""

CALLS = """def entry(x: int, y: int, diverge: bool):
    old = 2 * x
    a, b = pair(x, y)
    if diverge:
        return a, b
    return old + value(a, y), value(b, x)

def pair(x: int, y: int):
    first = value(x, y)
    return first + 1, value(y, x)

def value(a: int, b: int):
    while a > 5:
        a -= 3
    if b < 0:
        return a
    return a // b
"""

LOOP = """def run(n: int, d: int):
    total = 0
    while n > 0:
        n -= 1
        if n == 7:
            return total
        if n == 5:
            break
        if n % 2 == 0:
            continue
        total += 10 // d
    return total - n
"""

GATHER = """def gather(a: "Int[129]", i: int):
    original = a[i]
    a[0] = 41
    return original, a[i], a[-1]
"""


def routes_inputs():
    yield json.loads((SAMPLES / "routes.json").read_text(encoding="utf-8"))
    empty = [[0] * 12 for _ in range(12)]
    ring = [[int((i + 1) % 12 == j) for j in range(12)] for i in range(12)]
    for g, start in [
        (empty, 0),
        (ring, 11),
        ([[1] * 12 for _ in range(12)], 7),
        (ring, -1),
        (empty, 12),
        (ring, 0),
    ]:
        yield dict(edges=g, start=start)
    rng = random.Random(8192)
    for i in range(12):
        choices = [0] * (i + 2) + [1, -1]
        yield dict(edges=[rng.choices(choices, k=12) for _ in range(12)], start=i)


def native_cases():
    yield (
        "euclid",
        compile_python(EUCLID),
        9,
        [
            dict(a=a, b=b)
            for a, b in [(252, 105), (105, 252), (0, 0), (1, 0), (5, 8), (8, 5), (1, 1)]
        ],
    )
    yield (
        "early",
        compile_python(LOOP),
        30,
        [
            dict(n=n, d=d)
            for n, d in [(1, 0), (2, 0), (4, 3), (5, 2), (6, 0), (8, 0), (12, 1), (-1, 0), (1, 2)]
        ],
    )
    yield (
        "nested_calls",
        compile_python(CALLS),
        20,
        [
            dict(x=x, y=y, diverge=flag)
            for flag in (False, True)
            for x, y in [(4, 2), (0, 1), (1, 0), (-1, 2), (6, 4), (30, 5), (9_999_999, 1), (1, 1)]
        ],
    )
    yield (
        "gather",
        compile_python(GATHER),
        None,
        [dict(a=list(range(129)), i=i) for i in (0, 1, -1, -129, 128, 129, -130, 64)],
    )
    routes = compile_python((SAMPLES / "routes.py").read_text(encoding="utf-8"))
    inputs = list(routes_inputs())
    yield "routes", routes, 1100, inputs
    # A run that visits all vertices takes 1061 block entries. With one fewer,
    # editing back to a disconnected graph must recover in the same workbook.
    yield "routes_limit", routes, 1060, [inputs[i] for i in (1, 0, 1, 2, 1)]
    yield (
        "scatter",
        compile_python("""def scatter(a: "Int[12,12]", i: int, j: int):
    old = a[i][j]
    a[i][j] += 10
    return old, a[i][j], a[0][0], a[11][11]
"""),
        None,
        [
            dict(a=[[i * 12 + j for j in range(12)] for i in range(12)], i=i, j=j)
            for i, j in [(0, 0), (-1, -1), (-12, 3), (12, 0), (0, 12), (0, -13), (2, 4)]
        ],
    )
