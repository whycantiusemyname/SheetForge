"""Small deterministic programs for full-engine differential checks."""

from dataclasses import dataclass
from random import Random

from sheetforge.frontend import compile_source
from sheetforge.ir import MAX_INT, Program
from tests.generated import SEED, expressions, inputs
from tests.support import example


@dataclass
class Case:
    name: str
    program: Program
    inputs: list[dict]
    steps: int


def cases(extended=False):
    rng = Random(SEED)
    gcd, initial = example("gcd")
    pairs = [(252, 105), (252, 0), (0, 0), (MAX_INT, 1), (1, 1), (0, -7), (-45, 12)]
    if extended:
        pairs.extend((rng.randint(0, MAX_INT), rng.randint(0, MAX_INT)) for _ in range(80))
    yield Case("gcd", gcd, [{"a": a, "b": b} for a, b in pairs], 128)
    yield Case("gcd_limit", gcd, [initial], 7)
    yield Case("gcd_exact", gcd, [initial], 8)

    search, data = example("lower_bound")
    changed = {**data, "target": 8}
    duplicate = {"values": [1, 3, 5, 8, 8], "target": 8}
    edits = [
        data,
        changed,
        duplicate,
        {**duplicate, "target": 5},
        {**duplicate, "target": 10},
        {**data, "target": -4},
        {"values": [-5, -5, 0, 5, 8], "target": 0},
    ]
    if extended:
        edits.extend(
            {"values": sorted(rng.choices(range(-9, 10), k=5)), "target": rng.randint(-10, 10)}
            for _ in range(80)
        )
    yield Case("lower_bound", search, edits, 128)
    yield Case("search_exact", search, [changed], 15)
    yield Case("search_limit", search, [changed], 14)
    broken = compile_source(search.source.replace("middle + 1", "middle"), changed)
    yield Case("stalled", broken, [changed, data, changed], 21)

    divide, initial = example("divide")
    yield Case(
        "guard",
        divide,
        [initial, {**initial, "enabled": 1}, {**initial, "enabled": 1, "y": 3}, initial],
        2,
    )

    def fixture(name, source, values, steps=8):
        return Case(name, compile_source(source, values[0]), values, steps)

    divs = [
        (a, b)
        for a in (-MAX_INT, -7, -6, -1, 0, 1, 6, 7, MAX_INT)
        for b in (-MAX_INT, -3, -1, 0, 1, 3, MAX_INT)
    ]
    if extended:
        divs.extend(
            (rng.randint(-MAX_INT, MAX_INT), rng.randint(-MAX_INT, MAX_INT)) for _ in range(150)
        )
    yield fixture(
        "signed",
        "def divide(x,y):\n q,r=x//y,x%y\n return r",
        [{"x": a, "y": b} for a, b in divs],
        2,
    )
    yield fixture(
        "limits",
        "def f(x):\n x=x+1-1\n return x*x",
        [{"x": x} for x in (MAX_INT, 0, 3162, 3163, -MAX_INT, -2)],
        2,
    )

    indices = [-6, -5, -1, 0, 4, 5, -MAX_INT, MAX_INT]
    reads = [{"a": 7, "b": y, "v": [2, 3, 5, 7, 11], "i": i} for y in (0, 3) for i in indices]
    yield fixture("index_first", "def f(a,b,v,i):\n a,b=v[i],a//b\n return a", reads, 2)
    yield fixture("division_first", "def f(a,b,v,i):\n a,b=a//b,v[i]\n return b", reads, 2)
    yield fixture(
        "predicate",
        "def f(x):\n flag=not x\n if flag:\n  return 2\n if x>=5:\n  return -x\n return x",
        [{"x": x} for x in (0, -1, 5, 8, 2)],
    )
    yield fixture(
        "two_arrays",
        "def f(a,b,i): return a[i] - b[-1]",
        [{"a": [-3], "b": [2, 3, 4], "i": i} for i in (1, -1, 0, -2)],
        1,
    )
    yield fixture("constant", "def zero(): return 0", [{}], 1)
    yield fixture("last_fault", "def f(x): return 9//x", [{"x": 0}, {"x": 9}], 1)
    yield fixture(
        "sum_vector",
        "def total(xs):\n i,t=0,0\n while i<len(xs):\n  t,i=t+xs[i],i+1\n return t",
        [{"xs": list(range(32))}, {"xs": [MAX_INT] * 32}, {"xs": [0] * 32}],
        67,
    )
    yield fixture(
        "inversions",
        "def pairs(xs):\n i,n = 0,0\n while i < len(xs):\n  j = i+1\n"
        "  while j < len(xs):\n   if xs[i] > xs[j]:\n    n = n+1\n"
        "   j = j+1\n  i = i+1\n return n",
        [{"xs": xs} for xs in ([4, 3, 2, 1], [0, 0, 0, 0], [2, -1, 2, -1])],
        64,
    )
    yield fixture(
        "rotate",
        "def rotate(x,y,z):\n x,y,z=y,z,x\n return x+y-z",
        [{"x": 1, "y": 0, "z": -8}, {"x": 0, "y": 1, "z": 2}],
        2,
    )
    if extended:
        # Choose cases by behavior as well as by size. These expressions include
        # nested faults, a stale value after an edit and mixed-sign arithmetic.
        ids = {4, 15, 32, 40, 49, 62, 66, 79, 89, 95, 113, 184}
        for i, tree in enumerate(expressions(200)):
            if i in ids:
                yield fixture(f"tree_{i}", "def f(x,y,v): return " + tree.render(), inputs(), 1)
        yield fixture(
            "four_vectors",
            "def f(a,b,c,d,i): return a[i]+b[-1]-c[0]*d[i]",
            [
                {"a": [-1] * 32, "b": list(range(32)), "c": [1] * 32, "d": [7] * 32, "i": i}
                for i in (0, -32, -33, 31, 32)
            ],
            1,
        )
        yield fixture(
            "single_line",
            "def f(x): x=x+1; x=x*2; return x",
            [{"x": 3}, {"x": MAX_INT}],
            3,
        )
        yield fixture(
            "nested_guard",
            "def f(a,b):\n if a:\n  if b!=0:\n   return a%b\n  return a\n"
            " elif b<0:\n  return b\n else:\n  return 1//0",
            [{"a": a, "b": b} for a, b in ((0, -1), (1, 0), (1, 2), (0, 2))],
            5,
        )
        yield fixture(
            "all_writers",
            "def f(x):\n" + " x=x+1\n" * 63 + " return x",
            [{"x": 1}, {"x": MAX_INT - 61}],
            64,
        )
        yield fixture(
            "unicode",
            "def 函数(参数):\n return 参数 + (123 // 参数)",
            [{"参数": 0}, {"参数": -4}],
            1,
        )
        yield fixture(
            "long_loop",
            "def count(n):\n while n>0:\n  n=n-1\n return n",
            [{"n": 511}, {"n": 512}, {"n": 0}],
            1024,
        )
