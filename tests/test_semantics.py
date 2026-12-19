import bisect
import math
import random
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from examples.gcd import gcd
from examples.lower_bound import lower_bound
from sheetforge.display import disassemble
from sheetforge.frontend import compile_source
from sheetforge.inputs import parse_inputs, read_text
from sheetforge.ir import BOOL, MAX_BYTES, MAX_INT, Action, ForgeError, Ref
from sheetforge.runtime import run
from sheetforge.verify import verify
from tests.support import example


class Semantics(unittest.TestCase):
    def test_euclid_every_snapshot(self):
        program, values = example("gcd")
        events = run(program, values, 8)
        self.assertEqual([e.node for e in events], [None, 1, 2, 1, 2, 1, 2, 1, 3])
        self.assertEqual(
            [e.slots for e in events],
            [(252, 105)] * 2 + [(105, 42)] * 2 + [(42, 21)] * 2 + [(21, 0)] * 3,
        )
        self.assertEqual((events[-1].status, events[-1].result), ("RETURNED", 21))
        cut = run(program, values, 7)[-1]
        self.assertEqual(
            (cut.status, cut.node, cut.next_node, cut.result), ("STEP_LIMIT", 1, 3, None)
        )
        short = run(program, {"a": 252, "b": 0})
        self.assertEqual((len(short), short[-1].result), (3, 252))
        self.assertIn("WRITE a, b = b, %1   GOTO N1", disassemble(program))

    def test_binary_search_every_decision(self):
        program, initial = example("lower_bound")
        values = {**initial, "target": 8}
        self.assertEqual(program, compile_source(program.source, values))
        events = run(program, values, 15)
        self.assertEqual(
            [e.node for e in events[1:]], [1, 2, 3, 4, 5, 2, 3, 4, 6, 2, 3, 4, 5, 2, 7]
        )
        self.assertEqual([e.slots[3] for e in events if e.node == 4], [2, 4, 3])
        self.assertEqual(events[-1].result, 4)
        self.assertEqual(events[4].decision, True)
        self.assertEqual(events[5].slots[1:3], (3, 5))
        self.assertEqual(run(program, initial)[5].slots[1:3], (0, 2))
        self.assertEqual(run(program, values, 14)[-1].next_node, 7)
        for target, result, step in [(8, 3, 15), (5, 2, 11), (10, 5, 11)]:
            changed = {"values": [1, 3, 5, 8, 8], "target": target}
            last = run(program, changed)[-1]
            self.assertEqual((last.result, last.step), (result, step))
        self.assertIn("AT values, middle", disassemble(program))

    def test_broken_binary_search(self):
        program, initial = example("lower_bound")
        broken, changed = example("stalled")
        self.assertEqual(changed, {**initial, "target": 8})
        self.assertEqual(broken.source, program.source.replace("middle + 1", "middle"))
        good, bad = run(program, changed, 21), run(broken, changed, 21)
        self.assertEqual(
            next(i for i, (a, b) in enumerate(zip(good, bad, strict=False)) if a != b), 5
        )
        self.assertEqual(
            (bad[-1].status, bad[-1].node, bad[-1].next_node, bad[-1].result),
            ("STEP_LIMIT", 5, 2, None),
        )
        self.assertEqual(
            [bad[i].slots[1:] for i in range(5, 22, 4)],
            [(2, 5, 2), (3, 5, 3), (3, 4, 4), (3, 4, 3), (3, 4, 3)],
        )
        self.assertEqual(bad[17].next_node, bad[21].next_node)

    def test_published_trace_table(self):
        # The table is an independent, hand-written test vector. Keep it honest.
        graph, data = example("lower_bound")
        broken = compile_source(graph.source.replace("middle + 1", "middle"), data)
        guide = Path(__file__).resolve().parents[1] / "DEMO.md"
        table = guide.read_text(encoding="utf-8").split("| Step | A line |", 1)[1]
        rows = [
            line.strip("|").replace("**", "").split("|")
            for line in table.splitlines()[2:]
            if line.startswith("|")
        ]
        self.assertEqual(len(rows), 22)
        for program, column in ((graph, 1), (broken, 3)):
            trace = run(program, {**data, "target": 8}, 21)
            for i, row in enumerate(rows):
                self.assertEqual(int(row[0]), i)
                if i >= len(trace):
                    self.assertEqual((row[column].strip(), row[column + 1].strip()), ("", ""))
                    continue
                event = trace[i]
                line = "—" if not event.node else str(program.nodes[event.node - 1].span.line)
                state = str(event.slots[1:]).replace("None", "–")
                self.assertEqual((row[column].strip(), row[column + 1].strip()), (line, state))

    def test_seeded_independent_answers(self):
        rand = random.Random(1412)
        euclid, _ = example("gcd")
        for _ in range(240):
            a, b = rand.randrange(MAX_INT + 1), rand.randrange(MAX_INT + 1)
            answer = run(euclid, {"a": a, "b": b})[-1].result
            self.assertEqual(answer, gcd(a, b))
            self.assertEqual(answer, math.gcd(a, b))
        search, _ = example("lower_bound")
        for length in range(1, 33):
            graph = compile_source(search.source, {"values": [0] * length, "target": 0})
            for _ in range(24):
                data = sorted(rand.choices(range(-9, 10), k=length))
                target = rand.randint(-12, 12)
                answer = run(graph, {"values": data, "target": target})[-1].result
                self.assertEqual(answer, lower_bound(data, target))
                self.assertEqual(answer, bisect.bisect_left(data, target))

    def test_atomic_fault_order(self):
        values = {"a": 2, "b": 0, "v": [4]}
        for expr, reason, fragment, order in [
            ("v[a], a // b", "INDEX_ERROR", "v[a]", 1),
            ("a // b, v[a]", "ZERO_DIVISION", "a // b", 1),
            ("a + 2, v[a]", "INDEX_ERROR", "v[a]", 2),
        ]:
            program = compile_source(f"def f(a, b, v):\n    a, b = {expr}\n    return a", values)
            event = run(program, values, 1)[-1]
            self.assertEqual((event.slots, event.status, event.operation), ((2, 0), reason, order))
            self.assertEqual(event.fault.excerpt(program.source), fragment)
            self.assertIsNone(event.result)

    def test_signed_division_and_extremes(self):
        graph = compile_source("def f(a,b):\n q,r=a//b,a%b\n return q", {"a": 1, "b": 1})
        for a in (-MAX_INT, -7, -6, -1, 0, 1, 6, 7, MAX_INT):
            for b in (-MAX_INT, -3, -1, 1, 3, MAX_INT):
                out = run(graph, {"a": a, "b": b})[-1]
                self.assertEqual(out.slots[2:], divmod(a, b))

    def test_negative_indices_and_exact_limit(self):
        data = [3, 7, 100, -4, 5]
        graph = compile_source("def at(xs,i): return xs[i]", {"xs": data, "i": 0})
        for i in range(-7, 8):
            event = run(graph, {"xs": data, "i": i}, 1)[-1]
            if -5 <= i <= 4:
                self.assertEqual((event.status, event.result), ("RETURNED", data[i]))
            else:
                self.assertEqual(event.status, "INDEX_ERROR")
                self.assertEqual(event.fault.excerpt(graph.source), "xs[i]")

    def test_intermediate_overflow_before_cancellation(self):
        for expr in ("x + 1 - 1", "x * x - x * x", "-x - 1 + 1"):
            graph = compile_source("def f(x): return " + expr, {"x": MAX_INT})
            event = run(graph, {"x": MAX_INT}, 1)[-1]
            self.assertEqual(event.status, "INTEGER_RANGE")
            self.assertIsNone(event.result)
        graph = compile_source("def f(x): return +(-x)", {"x": MAX_INT})
        self.assertEqual(run(graph, {"x": MAX_INT}, 1)[-1].result, -MAX_INT)

    def test_guard_and_unbound_are_distinct_from_zero(self):
        source = "def f(x):\n if x:\n  return 1 // 0\n else:\n  y = 0\n return y"
        graph = compile_source(source, {"x": 0})
        ok = run(graph, {"x": 0})
        self.assertEqual(ok[1].slots, (0, None))
        self.assertEqual(ok[2].slots, (0, 0))
        self.assertEqual(ok[-1].result, 0)
        self.assertEqual(run(graph, {"x": 1}, 2)[-1].status, "ZERO_DIVISION")

    def test_boolean_and_nested_control(self):
        source = (
            "def f(x):\n active = not x\n if active:\n  y = 42\n"
            " elif x < 0:\n  y = -1\n else:\n  y = x\n"
            " while y > 1:\n  if y == 3:\n   return 3\n  y = y - 2\n return y"
        )
        graph = compile_source(source, {"x": 0})
        for x, result in [(0, 0), (-7, -1), (9, 3), (4, 0), (1, 1)]:
            self.assertEqual(run(graph, {"x": x})[-1].result, result)

    def test_unicode_source_map(self):
        source = "def 函数(参数):\r\n    return 参数 + (123 // 参数)\r\n"
        graph = compile_source(source, {"参数": 0})
        fault = run(graph, {"参数": 0})[-1].fault
        self.assertEqual(fault.excerpt(graph.source), "123 // 参数")
        self.assertEqual(fault.location(graph.source), "2:18")

    def test_bad_edit_is_step_zero(self):
        graph, data = example("lower_bound")
        for wrong in [None, False, 1.5, "3", MAX_INT + 1, [], [2], [2, 3, False, 4, 5]]:
            events = run(graph, {**data, "values": wrong})
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].status, "INPUT_ERROR")
            self.assertIsNone(events[0].result)
        self.assertEqual(events[0].field, "values[2]")
        self.assertEqual(run(graph, data)[-1].result, 0)

    def test_no_scalar_slots_required(self):
        graph = compile_source("def head(v): return v[0]", {"v": [0]})
        self.assertEqual(run(graph, {"v": [9]})[-1].result, 9)
        self.assertEqual(run(compile_source("def zero(): return 0", {}), {})[-1].result, 0)


class RejectInvalid(unittest.TestCase):
    def test_python_subset(self):
        cases = [
            "def f(x): return x / 2",
            "def f(x): return abs(x)",
            "import os\ndef f(x): return 0",
            "def f(x): return max(x,3)",
            "def f(x):\n if False:\n  import os\n return x",
            "def f(x): return x.__class__",
            "def f(x): return f(x)",
            "def f(x): return True",
            "def f(x): return True + 1",
            "def f(x): return x or 3",
            "def f(x): return 3 if x else 1",
            "def f(x): return 0 < x < 9",
            "def f(x): return x ** 3",
            "def f(x): return 99999999",
            "def f(x): return y",
            "def f(x):\n if x:\n  y=2\n return y",
            "def f(x):\n while x:\n  y=3\n return y",
            "def f(x):\n while x:\n  x=x-1\n else:\n  return x",
            "def f(x):\n if x:\n  return 1",
            "def f(x):\n return 2\n return 3",
            "def f(x):\n x,x=2,3\n return x",
            "def f(x):\n x,y=2,x\n y=False\n return y",
            "def f(x):\n a,b=2,a\n return b",
            "def f(x):\n x+=1\n return x",
            "def f(x=4): return x",
            "def f(x,x): return x",
            "@dec\ndef f(x): return x",
            "def f(x: int): return x",
            "def f(x):\n len = 2\n return len",
            "def f(x):\n for x in range(10):\n  return 1\n return 0",
            "async def f(x): return x",
            "def f(x): return x[0]",
            "def f(x): return len(x)",
            "def f(x): return 1\x00",
            "def f(x): return " + "+" * 60 + "x",
            "def f(x): return " + "(" * 50 + "x" + ")" * 50,
            "def f(x):\n" + " x=x+1\n" * 65 + " return x",
        ]
        for source in cases:
            with self.subTest(source=source[:80]), self.assertRaises(ForgeError):
                compile_source(source, {"x": 1})

    def test_vector_is_read_only(self):
        for body in ["x[0] = 2\n return 0", "x = 4\n return 1", "return x[0:1]", "return x"]:
            with self.assertRaises(ForgeError):
                compile_source("def f(x):\n " + body, {"x": [1]})

    def test_json(self):
        for text in (
            "{}",
            '{"x": false}',
            '{"x": 3.0}',
            '{"x": 3e1}',
            '{"x": NaN}',
            '{"x": 1, "x": 4}',
            '{"x":null}',
            '{"x": "3"}',
            '{"x": []}',
            '{"x": [[1]]}',
            '{"x":1, "extra":1}',
            "[]",
            '{"x":',
            '{"x":12345678}',
        ):
            with self.subTest(text=text), self.assertRaises(ForgeError):
                compile_source("def f(x): return 0", parse_inputs(text))
        for values in ({"x": [2] * 33}, {"x": [1, False]}, {"x": -MAX_INT - 1}):
            with self.assertRaises(ForgeError):
                compile_source("def f(x): return 0", values)

    def test_byte_limits_and_encoding(self):
        with TemporaryDirectory(
            prefix="sheetforge-check-", dir=Path(__file__).resolve().parents[1]
        ) as folder:
            file = Path(folder) / "input"
            for bad in (b"\xfa\xff", b"A" * (MAX_BYTES + 1)):
                file.write_bytes(bad)
                with self.assertRaises(ForgeError):
                    read_text(file)

    def test_malformed_graphs(self):
        graph, values = example("gcd")
        a, b, c = graph.nodes
        op = a.ops[0]
        fwd = Ref("temp", 1, op.span)
        for broken in [
            replace(graph, version=-1),
            replace(graph, entry=2),
            replace(graph, nodes=(a, b, b)),
            replace(graph, nodes=(a, c)),
            replace(graph, nodes=(replace(a, action=replace(a.action, targets=(2, 4))), b, c)),
            replace(graph, nodes=(replace(a, ops=(replace(op, args=(fwd, fwd)),)), b, c)),
            replace(graph, nodes=(replace(a, ops=(replace(op, dtype="Int"),)), b, c)),
            replace(graph, nodes=(replace(a, ops=(replace(op, predicate="??"),)), b, c)),
            replace(graph, nodes=(a, replace(b, action=replace(b.action, destinations=(1, 1))), c)),
            replace(
                graph, nodes=(a, b, replace(c, action=Action("RETURN", (Ref("slot", 99, c.span),))))
            ),
            replace(graph, slots=(replace(graph.slots[0], dtype=BOOL), graph.slots[1])),
        ]:
            with self.assertRaises(ForgeError):
                verify(broken)
            with self.assertRaises(ForgeError):
                run(broken, values)
