"""Source idioms, including the cases where a seemingly safe shortcut is wrong."""

import random
import unittest
from textwrap import dedent

from examples.v2.weighted import weighted
from sheetforge.ir import MAX_INT, ForgeError
from sheetforge.v2 import Machine, compile_python
from sheetforge.v2.codec import dumps, load, loads
from sheetforge.v2.layout import Unsupported
from sheetforge.v2.plan import plan
from sheetforge.v2.sheet import load_sheet
from tests.test_v2_python import SAMPLES, machine
from tests.test_v2_sheet import sample_values


class PythonIdioms(unittest.TestCase):
    def test_reductions_are_ordered_bounded_and_small(self):
        reducer = machine("""
        def reduce(v: "Int[5]", start: int):
            return sum(v), sum(v, start), min(v), max(v), min(start, v[0], v[-1])
        """)
        rng = random.Random(2684)
        for _ in range(80):
            a = [rng.randrange(-20, 21) for _ in range(5)]
            start = rng.randrange(-100, 100)
            result = reducer.run(dict(v=a, start=start))
            expected = sum(a), sum(a, start), min(a), max(a), min(start, a[0], a[-1])
            self.assertEqual(tuple(result.outputs.values()), expected)
        one = machine("def f(): return sum([4], -1), min([5]), max([-1])")
        self.assertEqual(tuple(one.run({}).outputs.values()), (3, 5, -1))
        # A later negative term cannot cancel an earlier checked overflow.
        bad = reducer.run(dict(v=[MAX_INT, 1, -1, 0, 0], start=0))
        self.assertEqual((bad.status, bad.outputs), ("INTEGER_RANGE", {}))
        bad_start = reducer.run(dict(v=[1, -1, 0, 0, 0], start=MAX_INT))
        self.assertEqual(bad_start.status, "INTEGER_RANGE")
        small, large = [compile_python(f'def f(a: "Int[{n}]"): return sum(a)') for n in (2, 65_536)]
        self.assertEqual(len(small.functions[0].blocks), len(large.functions[0].blocks))
        self.assertLess(len(dumps(large)), 1000)
        self.assertEqual(Machine(large).run(dict(a=[1] * 65_536), steps=3).status, "STEP_LIMIT")

    def test_chained_comparisons_skip_faults_and_do_not_repeat_calls(self):
        src = """
        def f(x: int):
            return 0 < middle(x) <= 10 // x != 7
        def middle(x: int):
            return x
        """
        mod = loads(dumps(compile_python(dedent(src))))
        calls = [i for b in mod.functions[0].blocks for i in b.body if i.op == "call"]
        self.assertEqual(len(calls), 1)
        for x in range(-2, 12):
            actual = Machine(mod).run(dict(x=x))
            self.assertEqual(actual.outputs, dict(result=0 < x <= 10 // x != 7))
        with self.assertRaises(ForgeError):
            compile_python("def f(x: int): return 0 < x in [2,3]")
        with self.assertRaises(ForgeError):
            compile_python("def f(x: int): return x" + "< x" * 65)

    def test_live_vector_iteration_zip_and_enumerate(self):
        program = machine("""
        def f(a: "Int[4]", b: "Int[2]"):
            alias = a
            total = 0
            for i, value in enumerate(a):
                if i == 0:
                    alias[2] = 9
                    continue
                total += i * value
                i = 99
            product = 0
            for x, y in zip(a, b):
                product += x * y
            for x in a:
                total += x
            return total, product, a
        """)
        inputs = dict(a=[1, 2, 3, 4], b=[-3, 5])
        result = program.run(inputs)
        self.assertEqual(result.outputs, dict(total=48, product=7, a=[1, 2, 9, 4]))
        self.assertEqual(inputs["a"], [1, 2, 3, 4])
        flag = machine("""
        def f(flags: "Bool[3]"):
            n = 0
            for bit in flags:
                if bit:
                    n += 1
            return n
        """)
        self.assertEqual(flag.run(dict(flags=[True, False, True])).outputs, dict(n=2))

    def test_do_not_treat_a_helper_as_a_builtin(self):
        mod = machine("""
        def f(a: int):
            return sum(a)
        def sum(n: int):
            return n - 1
        """)
        self.assertEqual(mod.run({"a": 2}).outputs, {"result": 1})

    def test_reject_shape_or_alias_changes_and_unimplemented_modes(self):
        for body in [
            "return sum([True, False])",
            "return sum(a, True)",
            "return sum(a, start=1)",
            "return min(2)",
            "return max(a, 1)",
            "return sum([[1, 2]])",
            "for x in a:\n    a = [1, 2]",
            "for x in [[1,2]]:\n    pass",
            "for i, v in enumerate(a, 1):\n    pass",
            "for i, v in zip(a, [1], strict=True):\n    pass",
            "for i, v in zip(a, a, strict=1):\n    pass",
            "for i, v in zip(a, a, extra=True):\n    pass",
            "for x in zip(a, a):\n    pass",
            "for x, x in zip(a, a):\n    pass",
            "for x, y in a:\n    pass",
            "for x in enumerate(a):\n    pass",
        ]:
            if body.startswith("for "):
                body += "\nreturn 1"
            src = 'def f(a: "Int[2]"):\n    ' + body.replace("\n", "\n    ")
            with self.subTest(body=body), self.assertRaises(ForgeError):
                compile_python(src)

    def test_a_bound_cannot_survive_reassignment_or_escape_a_branch(self):
        for prior in [
            "assert n <= 2\nn = k",
            "assert n <= 2\nn += k",
            "assert n <= 2\nn, k = k, n",
            "assert n <= 2 or k == 5",
            "if k < 0:\n    assert n <= 2",
            "assert n <= 2\nif k > 0:\n    n = k",
            "assert n <= 2\nfor j in range(1):\n    n = k",
        ]:
            src = (
                "def f(n: int, k: int):\n    "
                + prior.replace("\n", "\n    ")
                + "\n    total = 0\n    for i in range(n):\n        total += 1\n    return total"
            )
            with self.subTest(prior=prior):
                mod = compile_python(src)
                # None of these paths justifies silently clamping range(n) to 2.
                with self.assertRaises(Unsupported):
                    plan(mod)
                n = 5 if prior.startswith(("if ", "assert n <= 2 or")) else 0
                self.assertEqual(Machine(mod).run(dict(n=n, k=5)).outputs, {"total": 5})

    def test_weighted_against_an_independent_integer_definition(self):
        modules = [
            compile_python((SAMPLES / "weighted.py").read_text("utf-8")),
            load(SAMPLES / "weighted.sfir"),
            load_sheet(SAMPLES / "weighted.sheet.json"),
        ]
        runners = [Machine(loads(dumps(m))) for m in modules]
        for batch in sample_values(count=120):
            data = batch["weighted"]
            s, w = data["scores"], data["weights"]
            good = all(i in range(101) for i in s + w) and sum(w) > 0
            expected = sum(s[i] * w[i] for i in range(4)) // sum(w) if good else 0
            self.assertEqual(weighted(s, w), (expected, good))
            for vm in runners:
                self.assertEqual(vm.run(data).outputs, dict(score=expected, valid=good))
