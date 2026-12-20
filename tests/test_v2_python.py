"""Compare trusted fixtures with their compiled versions. No eval of input text."""

import hashlib
import random
import unittest
from textwrap import dedent

from examples.v2.balances import balances
from examples.v2.guarded import guarded
from examples.v2.histogram import histogram
from examples.v2.qr_v1 import qr_v1
from examples.v2.transpose import transpose
from sheetforge.ir import MAX_INT, ForgeError
from sheetforge.v2 import Machine, compile_python
from sheetforge.v2.codec import dumps, load, loads
from tests.support import EXAMPLES

SAMPLES = EXAMPLES / "v2"


def machine(source):
    return Machine(loads(dumps(compile_python(dedent(source)))))


def example(fn):
    return machine((SAMPLES / f"{fn.__name__}.py").read_text(encoding="utf-8"))


class PythonFrontEnd(unittest.TestCase):
    def test_shared_contract_with_handwritten_ir_and_cpython(self):
        rng = random.Random(8617)

        def scalar():
            return rng.randint(-99, 99)

        sources = {
            balances: lambda: dict(opening=scalar(), delta=[scalar() for _ in range(3)]),
            histogram: lambda: dict(items=[rng.randrange(3) for _ in range(4)]),
            transpose: lambda: dict(source=[[scalar() for _ in range(3)] for _ in range(2)]),
            guarded: lambda: dict(x=scalar(), d=rng.randint(-3, 3)),
        }
        for fn, make_inputs in sources.items():
            compiled = example(fn)
            written = Machine(load(SAMPLES / (fn.__name__ + ".sfir")))
            for _ in range(100):
                inputs = make_inputs()
                result = compiled.run(inputs)
                self.assertEqual(result.status, "RETURNED")
                self.assertEqual(result.outputs, written.run(inputs).outputs)
                expected = fn(**inputs)
                self.assertEqual(
                    tuple(result.outputs.values()),
                    expected if isinstance(expected, tuple) else (expected,),
                )

    def test_loops_continue_break_snapshot_and_parallel_assignment(self):
        program = machine("""
        def run(n: int):
            x, y = 0, 1
            for i in range(n):
                n = 0
                if i == 2:
                    continue
                if i > 8:
                    break
                x, y = y, x + y
                i = 42
            while y > 10:
                y -= 1
            return x, y
        """)
        self.assertEqual(program.run({"n": 15}).outputs, dict(x=21, y=10))
        self.assertEqual(program.run({"n": -1}).outputs, dict(x=0, y=1))
        self.assertEqual(program.run({"n": 15}, steps=4).status, "STEP_LIMIT")
        self.assertEqual(program.run({"n": 15}, work=3).status, "WORK_LIMIT")

    def test_range_both_directions_and_last_step_overflow(self):
        for step in [1, 3, -1, -4, MAX_INT, -MAX_INT]:
            program = machine(f"""
            def loop(start: int, end: int):
                count = 0
                for i in range(start, end, {step}):
                    count += 1
                return count
            """)
            for start, end in [(4, -3), (-9, 0), (MAX_INT - 4, MAX_INT), (-MAX_INT + 5, -MAX_INT)]:
                self.assertEqual(
                    program.run(dict(start=start, end=end)).outputs,
                    dict(count=len(range(start, end, step))),
                )

    def test_alias_groups_are_preserved_or_rejected(self):
        program = machine("""
        def edit(data: "Int[2]", k: int):
            other = data
            for i in range(2):
                other[k] += i + 1
            saved = data[-1]
            other = [9, 10]
            other[k] = 0
            return data, other, saved
        """)
        inputs = dict(data=[1, 2], k=-1)
        self.assertEqual(program.run(inputs).outputs, dict(data=[1, 5], other=[9, 0], saved=5))
        self.assertEqual(inputs["data"], [1, 2])
        self.assertEqual(program.run(dict(data=[1, 2], k=-3)).status, "INDEX_ERROR")
        with self.assertRaisesRegex(ForgeError, "aliases"):
            machine("""
            def edit(flag: bool):
                x = [1, 2]
                y = [3, 4]
                if flag:
                    y = x
                y[0] = 5
                return x
            """)

    def test_argument_order_short_circuit_and_early_return(self):
        program = machine("""
        def calc(x: int, d: int):
            if d == 0 or x // d < 0:
                return 0
            return 4 + (x if d == 1 else x // (d-1))
        """)
        for x, d, expected in [(5, 1, 9), (5, 0, 0), (-1, 3, 0), (5, 3, 6)]:
            self.assertEqual(program.run(dict(x=x, d=d)).outputs, dict(result=expected))
        normal = machine('def f(a: "Int[1]"):\n    a[2] = 1 // 0\n    return a')
        augmented = machine('def f(a: "Int[1]"):\n    a[2] += 1 // 0\n    return a')
        self.assertEqual(normal.run({"a": [0]}).status, "ZERO_DIVISION")
        self.assertEqual(augmented.run({"a": [0]}).status, "INDEX_ERROR")

    def test_helper_calls_and_deep_fault(self):
        program = machine("""
        def main(a: int, b: int):
            q, r = split(a, b)
            return q, r
        def split(a: int, b: int) -> tuple[int, int]:
            return a // b, a % b
        """)
        for x in range(-15, 16):
            for y in (-5, -1, 1, 6):
                self.assertEqual(tuple(program.run(dict(a=x, b=y)).outputs.values()), divmod(x, y))
        error = program.run(dict(a=2, b=0), trace=8)
        self.assertEqual((error.status, error.fault.function), ("ZERO_DIVISION", "split"))
        self.assertIn("Python 6:", error.fault.origin)
        self.assertEqual([e.status for e in error.events], ["CALL_FAILED", "ZERO_DIVISION"])

    def test_bits_text_and_integer_bounds(self):
        program = machine("""
        def bits(x: int, y: int):
            return (x ^ y) & 255, (x | 7) >> y, x << y
        """)
        for x in (0, 1, 31, 123, 255):
            for y in range(8):
                actual = program.run(dict(x=x, y=y))
                self.assertEqual(
                    tuple(actual.outputs.values()), ((x ^ y) & 255, (x | 7) >> y, x << y)
                )
        for x, y, status in (
            (-1, 0, "WORD_RANGE"),
            (1, 32, "SHIFT_RANGE"),
            (256, 24, "INTEGER_RANGE"),
        ):
            self.assertEqual(program.run(dict(x=x, y=y)).status, status)
        only_left = machine("def f(x: int, n: int):\n    return x << n")
        self.assertEqual(only_left.run(dict(x=0, n=31)).outputs, dict(result=0))
        self.assertEqual(only_left.run(dict(x=256, n=24)).status, "INTEGER_RANGE")
        point = machine('def f(s: "Text<4>"):\n    return ord(s[-1])')
        self.assertEqual(point.run(dict(s="A🙂")).outputs, dict(result=ord("🙂")))
        self.assertEqual(point.run(dict(s="")).status, "INDEX_ERROR")

    def test_invalid_or_effectful_programs_are_rejected(self):
        for source in [
            "import os",
            "@print\ndef f(): return 1",
            "def f(): return __import__('os')",
            "def f(a): return a",
            "def f(a: 'Int[0]'): return a",
            "def f(x: int=0): return x",
            "def f(): return f()",
            "def f(): return g()\ndef g(): return f()",
            "def f(): return 7 / 2",
            "def f(): return [1, True]",
            "def f(): return ()",
            "def f(): return [[0]*3]*2",
            "def f(): return [i for i in range(2) if i > 0]",
            "def f(): return [1] * -3",
            "def f(): return 4 ** 3",
            "def f(): return 1 or 2",
            "def f(): return 1 and True",
            "def f(): return 1 if True else False",
            "def f(): return 999999999999999",
            "def f(a: int):\n    if a:\n        v=2\n    return v",
            "def f(a: int):\n    for i in range(a):\n        v=i\n    return v",
            "def f(a: int):\n    while a:\n        a -= 1",
            "def f():\n    for i in range(0,10,0):\n        pass\n    return 1",
            "def f():\n    a = [3,4]\n    return g(a)\ndef g(x: 'Int[2]'):\n    x[0]=3\n    return 1",
            "def f(): return g([1])\ndef g(a: 'Int[1]'): return a",
            "def f():\n    return 1\n    print('side effect')",
            "def f():\n    x, y = 1\n    return x",
            "def f(x: int):\n    x = True\n    return x",
            "def f(x: int) -> bool: return x",
        ]:
            with self.subTest(source=source), self.assertRaises(ForgeError):
                compile_python(source)

    def test_full_byte_mode_example(self):
        qr = example(qr_v1)
        result = qr.run({"message": "SheetForge"})
        self.assertEqual(result.status, "RETURNED")
        self.assertEqual(tuple(result.outputs.values()), qr_v1("SheetForge"))
        self.assertEqual(result.outputs["scores"], [457, 342, 426, 342, 400, 442, 448, 381])
        self.assertEqual(result.outputs["chosen_mask"], 1)
        self.assertEqual(
            # Independent qrcodegen 1.8.0 byte-mode symbol, 1-L, forced mask 1.
            hashlib.sha256(bytes(sum(result.outputs["matrix"], []))).hexdigest(),
            "7ac05f462ff59bf37cdb5bff05b3c54e849b8f7e5bf0bb76cac1cc79bc234a78",
        )
        for msg in ("", "\n", "🙂", "red\t"):
            failure = qr.run({"message": msg})
            self.assertEqual(failure.status, "ASSERTION_FAILED")
            self.assertEqual(failure.fault.function, "codewords")
        self.assertEqual(qr.run({"message": "a" * 18}).status, "INPUT_ERROR")

    def test_trace_budget_never_exposes_orphaned_child_events(self):
        from unittest.mock import patch

        compiled = machine("""
        def caller(n: int):
            k = inc(n)
            return [k] * 10
        def inc(n: int):
            return n+1
        """)
        with patch("sheetforge.v2.runtime.MAX_TRACE_UNITS", 5):
            result = compiled.run(dict(n=1), trace=3)
        self.assertEqual(result.status, "RETURNED")
        self.assertTrue(result.trace_truncated)
        self.assertEqual(result.events, ())
