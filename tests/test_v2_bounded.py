"""Bounded control flow and large reads after discarding workbook caches."""

import io
import math
import random
from contextlib import redirect_stderr, redirect_stdout
from textwrap import dedent
from unittest.mock import patch

from examples.v2.routes import routes
from sheetforge.ir import ForgeError
from sheetforge.v2 import Machine, compile_python
from sheetforge.v2.__main__ import main
from sheetforge.v2.book import export
from sheetforge.v2.codec import dumps, loads
from sheetforge.v2.layout import MAX_EXCEL_STEPS, BudgetExceeded, Unsupported
from sheetforge.v2.plan import plan
from tests.bounded_samples import CALLS, EUCLID, GATHER, LOOP, SAMPLES, native_cases, routes_inputs
from tests.formula_probe import Probe
from tests.test_v2_layout import FormulaCase


def distances(edges, start):
    """Independent relaxation from the source. No queue, once per possible hop."""
    n = len(edges)
    costs = [n] * n
    costs[start] = 0
    for _ in range(n - 1):
        prev = costs.copy()
        for i, row in enumerate(edges):
            for j, weight in enumerate(row):
                if weight:
                    costs[j] = min(costs[j], prev[i] + 1)
    return [-1 if value == n else value for value in costs]


class BoundedTests(FormulaCase):
    def test_planning_counts_text_capacity_and_call_results(self):
        loop = compile_python(
            'def f(s:"Text<127>",n:int):\n t:"Text<128>"=""\n while n>0:\n'
            + '  t=s+"!"\n' * 6
            + "  n-=1\n return t,len(t)"
        )
        data = {"s": "x", "n": 9}
        result = Machine(loop).run(data, steps=24)
        self.assertEqual(result.status, "RETURNED")
        self.assertGreaterEqual(plan(loop, steps=24).work, result.work)
        with patch("sheetforge.v2.bounded.DEFAULT_WORK", result.work - 1):
            with self.assertRaisesRegex(BudgetExceeded, "planning work"):
                plan(loop, steps=24)
        helper = compile_python(
            'def f(s:"Text<127>"):\n return suffix(s)\ndef suffix(t:"Text<127>"):\n return t+"!"'
        )
        result = Machine(helper).run({"s": "x"})
        self.assertEqual(result.status, "RETURNED")
        self.assertGreaterEqual(plan(helper).work, result.work)

    def test_cases_agree_with_portable_xml_after_edits(self):
        for name, module, limit, edits in native_cases():
            with self.subTest(name=name):
                self.compare(loads(dumps(module)), edits, steps=limit)

    def test_euclid_exact_limit_no_answer_before_return_and_recovery(self):
        mod = compile_python(EUCLID)
        vm = Machine(mod)
        x = dict(a=252, b=105)
        good = vm.run(x)
        self.assertEqual(good.outputs, {"a": 21})
        self.assertEqual(good.steps, 9)
        for limit in (1, 2, 3, 8, 9, 10):
            result = vm.run(x, steps=limit)
            if limit < 9:
                self.assertEqual((result.status, result.outputs), ("STEP_LIMIT", {}))
            else:
                self.assertEqual(result.outputs, good.outputs)
            self.compare(mod, [x, dict(a=3, b=0), dict(a=5, b=8), x], steps=limit)
        rng = random.Random(185)
        pairs = [dict(a=rng.randrange(10_000_000), b=rng.randrange(10_000_000)) for _ in range(48)]
        pairs.append(dict(a=5_702_887, b=9_227_465))
        for data in pairs:
            self.assertEqual(vm.run(data, steps=80).outputs, {"a": math.gcd(data["a"], data["b"])})
        self.compare(mod, pairs, steps=80)

    def test_dead_faults_first_error_and_unfinished_paths(self):
        mod = compile_python(
            dedent("""
            def f(x: int, y: int):
                if x == 0:
                    return 7
                if x < 0:
                    return 1 // 0
                assert x < 9
                while x:
                    x -= 10 // y
                return x
        """)
        )
        for limit in (2, 4, 5, 12):
            self.compare(
                mod,
                [
                    dict(x=x, y=y)
                    for x, y in [
                        (0, 0),
                        (-4, 1),
                        (1, 0),
                        (12, 0),
                        (3, 11),
                        (1, 10),
                        (0, 0),
                        (2, None),
                        (1, 10),
                    ]
                ],
                steps=limit,
            )
        cycle = compile_python("def f(n: int):\n    while n:\n        pass\n    return 1")
        self.compare(cycle, [dict(n=n) for n in (0, 1, -1, 0)], steps=6)

    def test_dynamic_break_early_return_continue_and_nested_calls(self):
        mod = compile_python(LOOP)
        for n in (1, 7, 31):
            self.compare(mod, [dict(n=i, d=j) for i in range(12) for j in (0, 3)], steps=n)
        mod = compile_python(CALLS)
        rows = [
            dict(x=x, y=y, diverge=flag)
            for x, y in [(2, 3), (7, 2), (7, 0), (0, -2), (8, 1), (3, 0), (1, 1)]
            for flag in (True, False)
        ]
        for limit in (1, 2, 3, 7, 9, 14, 30):
            self.compare(mod, rows, steps=limit)

    def test_same_callee_at_two_sites_and_resume_with_live_caller_data(self):
        mod = compile_python(
            dedent("""
            def f(a: int, b: int):
                if a > 0:
                    result = calc(b) + 10 * a
                else:
                    result = calc(a) + 100 * b
                return result + calc(result % 4)
            def calc(v: int):
                return abs(v) + 1
        """)
        )
        data = [dict(a=a, b=b) for a in (-3, 0, 1, 4) for b in (-1, 0, 6)]
        for limit in (2, 3, 4, 5, 7):
            self.compare(mod, data, steps=limit)

    def test_joined_paths_do_not_expand_exponentially(self):
        count = 24
        body = "\n".join(
            "    if x > 0:\n        x -= 1\n    else:\n        x += 2" for _ in range(count)
        )
        mod = compile_python(f"def choose(x: int):\n{body}\n    return x")
        grid = plan(mod, steps=2 * count + 1)
        self.assertLessEqual(grid.visits, 3 * count + 1)
        self.compare(mod, [dict(x=x) for x in (-4, 0, 5, 26)], steps=2 * count + 1)

    def test_bfs_matches_relaxation_and_clears_timeout(self):
        program = compile_python((SAMPLES / "routes.py").read_text("utf-8"))
        vm = Machine(program)
        data = list(routes_inputs())
        for case in data:
            r = vm.run(case, steps=1100)
            if not 0 <= case["start"] < 12:
                self.assertEqual((r.status, r.outputs), ("ASSERTION_FAILED", {}))
                continue
            expected = distances(**case)
            self.assertEqual(routes(**case), expected)
            self.assertEqual(r.outputs, {"distance": expected})
        limit = vm.run(data[0]).steps
        self.assertEqual(limit, 1061)
        self.assertEqual(vm.run(data[0], steps=limit).outputs["distance"], distances(**data[0]))
        self.assertEqual(vm.run(data[0], steps=limit - 1).status, "STEP_LIMIT")
        self.compare(program, [data[0], data[1], data[2], data[1]], steps=limit - 1)

    def test_big_dynamic_reads_reuse_columns_and_preserve_value_versions(self):
        grid = plan(compile_python(GATHER))
        self.assertEqual(sum(r.op == "lookup" for r in grid.rows), 129)
        self.assertTrue(any("INDEX(C5:C133," in r.value for r in grid.rows))
        mod = compile_python(
            dedent("""
            def f(i: int):
                a = [0] * 257
                b = [False] * 257
                a[0] = 1
                b[0] = True
                return a[i], b[i], a[i], b[i]
        """)
        )
        self.assertEqual(sum(r.op == "lookup" for r in plan(mod).rows), 514)
        self.compare(mod, [dict(i=i) for i in (0, -1, 256, -257, -258, 257, 1)])
        mod = compile_python('def f(x: "Int[12,12]", i: int, j: int): return x[i][j]')
        matrix = [[12 * i + j for j in range(12)] for i in range(12)]
        self.compare(
            mod,
            [
                dict(x=matrix, i=i, j=j)
                for i, j in [
                    (0, 0),
                    (1, 2),
                    (-12, -1),
                    (11, 11),
                    (0, 12),
                    (-13, 11),
                    (3, -13),
                    (9, 7),
                ]
            ],
        )
        update = compile_python("def f(i: int):\n    a = [0]*129\n    a[i] = 1\n    return a")
        self.compare(update, [dict(i=i) for i in (0, 128, -1, -129, 129, -130, 1)], steps=3)

    def test_budget_limits_cost_of_dynamic_updates_and_callee_results(self):
        from unittest.mock import patch

        update = compile_python("def f(i: int):\n    a = [0]*129\n    a[i] = 1\n    return a")
        with self.assertRaises(BudgetExceeded):
            plan(update, steps=3, max_rows=100)
        wrapper = compile_python("def f(): return make()\ndef make(): return [0]*129")
        with patch("sheetforge.v2.bounded.DEFAULT_WORK", 200), self.assertRaises(BudgetExceeded):
            plan(wrapper, steps=2)
        echo = compile_python(
            'def f(s: "Text<32>"): return len(same(s))\ndef same(t: "Text<32>"): return t'
        )
        self.compare(echo, [dict(s=s) for s in ("A", "xyz", "")], steps=2)
        with patch("sheetforge.v2.bounded.DEFAULT_WORK", 32), self.assertRaises(BudgetExceeded):
            plan(echo, steps=2)

    def test_helper_row_limit_is_per_plan_and_never_truncates(self):
        mod = compile_python("def f(x:int): return x+1")
        grid = plan(mod)
        n = len(grid.rows)
        self.assertGreater(n, 1)
        for limit in (False, True, 0, -1, 1.5, 400001):
            with self.assertRaisesRegex(ForgeError, "helper row limit"):
                plan(mod, max_rows=limit)
        target = self.root / "limited.xlsx"
        with self.assertRaisesRegex(BudgetExceeded, "helper rows"):
            export(mod, {"x": 0}, target, max_rows=n - 1)
        self.assertFalse(target.exists())
        self.assertEqual(export(mod, {"x": 0}, target, max_rows=n), grid)
        self.assertEqual(plan(mod, max_rows=400000), grid)
        self.assertEqual(plan(mod), grid)

    def test_bound_is_explicit_and_formula_layout_is_independent_of_input(self):
        mod = compile_python(EUCLID)
        with self.assertRaisesRegex(Unsupported, "--steps"):
            plan(mod)
        for limit in (True, False, 0, -1, 1.5, MAX_EXCEL_STEPS + 1):
            with self.assertRaises(ForgeError):
                plan(mod, steps=limit)
        pa, pb = self.root / "a.xlsx", self.root / "b.xlsx"
        first = export(mod, dict(a=252, b=105), pa, steps=9)
        second = export(mod, dict(a=0, b=0), pb, steps=9)
        self.assertEqual(first, second)
        self.assertEqual(first.steps, 9)
        self.assertEqual(Probe(pa).formulas, Probe(pb).formulas)

    def test_cli_uses_the_same_budget_for_planning_export_and_execution(self):
        def invoke(*args):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                status = main(list(map(str, args)))
            return status, out.getvalue(), err.getvalue()

        src = self.root / "gcd.py"
        src.write_text(EUCLID, encoding="utf8")
        src.with_suffix(".json").write_text('{"a":252,"b":105}', encoding="utf8")
        self.assertEqual(invoke(src, "--plan")[0], 2)
        self.assertIn("bounded Excel (8 steps)", invoke(src, "--plan", "--steps", 8)[1])
        self.assertIn("STEP_LIMIT", invoke(src, "--steps", 8)[1])
        path = self.root / "budget.xlsx"
        self.assertEqual(invoke(src, "--steps", 8, "--plan", "--max-rows", 1)[0], 2)
        self.assertEqual(invoke(src, "--steps", 8, "-o", path, "--max-rows", 1)[0], 2)
        self.assertEqual(invoke(src, "--steps", 8, "--plan", "--max-rows", 320000)[0], 0)
        self.assertEqual(invoke(src, "--steps", 0, "-o", path)[0], 2)
        self.assertFalse(path.exists())
        self.assertEqual(invoke(src, "--steps", 8, "-o", path)[0], 0)
        probe = Probe(path)
        probe.calculate({})
        self.assertEqual(probe.get("Run", "C4"), "STEP_LIMIT")
