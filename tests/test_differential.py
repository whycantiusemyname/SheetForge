"""Seeded v2 differential checks. Run python -m tests.test_differential --full.

Only the compiler receives generated source. Independent answers use Python
list operations and the expression tree interpreter, never eval or exec.
"""

import argparse
import unittest
from collections import Counter
from random import Random

from sheetforge.v2 import Machine, compile_python
from tests.generated import answer, expressions
from tests.test_v2_layout import FormulaCase

SEED = 20261221
READS = {
    "len(a)": len,
    "a.pop()": list.pop,
    "a[-1]": lambda a: a[-1],
    "a[0]": lambda a: a[0],
    "len(a) + a.pop()": lambda a: len(a) + a.pop(),
    "a.pop() - len(a)": lambda a: a.pop() - len(a),
}


def programs(scale, rng):
    for tree in expressions(8 * scale):
        source = 'def f(x:int, y:int, v:"Int[4]"): return ' + tree.render()
        yield "math", source, lambda data, tree=tree: answer(tree, data)

    for _ in range(scale):
        reads = rng.choices(list(READS), k=rng.randint(2, 6))
        source = (
            'def f(v:"Int[4]"):\n a=[]\n for x in v:\n  a.append(x)\n'
            " return [" + ", ".join(reads) + "]"
        )

        def stack(data, reads=reads):
            a = data["v"].copy()
            try:
                return "RETURNED", [READS[op](a) for op in reads]
            except IndexError:
                return "INDEX_ERROR", None

        yield "stack", source, stack

    for _ in range(scale):
        bias = rng.randint(-50, 50)
        cutoff = rng.randint(-12, 12)
        source = f"""def f(x:int, y:int, v:"Int[4]"):
    alias = v
    if v[x] < {cutoff}:
        alias[y] += {bias}
    else:
        v[x] -= {bias}
    return alias[y] if x < y else v[x]
"""

        def writes(data, cutoff=cutoff, bias=bias):
            v = data["v"].copy()
            x, y = data["x"], data["y"]
            try:
                if v[x] < cutoff:
                    v[y] += bias
                else:
                    v[x] -= bias
                return "RETURNED", v[y] if x < y else v[x]
            except IndexError:
                return "INDEX_ERROR", None

        yield "writes", source, writes


def inputs(family, count, rng):
    for i in range(count):
        data = {"v": [rng.randint(-25, 25) for _ in range(4)]}
        if family != "stack":
            if family == "math" and i % 4 == 0:
                x, y = rng.choice((-9_999_999, 9_999_999)), rng.choice((-1, 0, 1))
            else:
                x, y = rng.randint(-5, 4), rng.randint(-5, 4)
            data.update(x=x, y=y)
        yield data


class DifferentialTests(FormulaCase):
    def test_generated_programs(self):
        self.check_programs(scale=4, edits=8, stride=4)

    def check_programs(self, scale, edits, stride):
        rng = Random(SEED)
        totals = Counter()
        sources = set()
        for i, (family, source, oracle) in enumerate(programs(scale, rng)):
            sources.add(source)
            module = compile_python(source)
            machine = Machine(module)
            batch = list(inputs(family, edits, rng))
            for data in batch:
                expected = oracle(data)
                run = machine.run(data)
                actual = run.status, next(iter(run.outputs.values()), None)
                self.assertEqual(actual, expected, (SEED, i, source, data))
                totals[family] += 1
                totals[run.status] += 1
            if i % stride == 0:
                try:
                    self.compare(module, batch)
                except Exception as exc:
                    raise AssertionError((SEED, i, source)) from exc
                totals["workbooks"] += 1
                totals["formula_edits"] += len(batch)
        totals["distinct_sources"] = len(sources)
        return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full", action="store_true", help="Run 5,120 programs with 32 inputs each."
    )
    if parser.parse_args().full:
        case = DifferentialTests("test_generated_programs")
        case.setUp()
        try:
            print("seed", SEED, dict(case.check_programs(scale=512, edits=32, stride=8)))
        finally:
            case.doCleanups()
    else:
        unittest.main()
