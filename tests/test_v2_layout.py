"""Re-evaluate the native workbook XML, independently of the reference machine."""

import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from zipfile import ZipFile

from sheetforge.ir import ForgeError
from sheetforge.v2 import Machine, compile_python
from sheetforge.v2.book import export
from sheetforge.v2.codec import load
from sheetforge.v2.layout import BudgetExceeded, Unsupported, elements
from sheetforge.v2.plan import plan
from sheetforge.v2.sheet import load_sheet
from sheetforge.v2.types import bind
from tests.formula_probe import Probe
from tests.support import EXAMPLES
from tests.test_v2_sheet import SAMPLES, sample_values


class FormulaCase(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="sheetforge-check-", dir=EXAMPLES.parent)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.n = 0

    def compare(self, module, batches, *, steps=None):
        self.n += 1
        path = self.root / f"test-{self.n}.xlsx"
        machine = Machine(module)
        grid = export(module, batches[0], path, steps=steps)
        probe = Probe(path)
        self.assertEqual(len(probe.formulas), grid.count)
        for values in batches:
            edits = {}
            for region in grid.inputs:
                p = region.port
                supplied = values[p.name]
                flat = elements(bind(p.type, supplied, p.name)) if p.type.shape else [supplied]
                edits.update(zip(region.cells(), flat, strict=True))
            result = machine.run(values) if steps is None else machine.run(values, steps=steps)
            probe.calculate(edits)
            self.assertEqual(probe.get("Run", "C4"), result.status, values)
            for region in grid.outputs:
                p = region.port
                expected = (
                    elements(bind(p.type, result.outputs[p.name], p.name))
                    if result.status == "RETURNED"
                    else ("",) * p.type.size
                )
                actual = tuple(probe.get("Run", cell) for cell in region.cells())
                self.assertEqual(actual, expected, values)
                self.assertEqual(tuple(map(type, actual)), tuple(map(type, expected)))


class LayoutTests(FormulaCase):
    def test_comparison_boundaries_and_precise_failure_after_a_good_edit(self):
        source = """def edges(x: int, y: int):
    return min(x, y), x >= y, x // y
"""
        self.compare(
            compile_python(source),
            [dict(x=x, y=y) for x, y in [(2, 7), (3, 3), (2, 0), (-5, 3), (1, 1)]],
        )

    def test_readable_vector_loops_and_asserted_bounds(self):
        for guard in (
            "0 <= n <= len(a)",
            "len(a) >= n >= 0",
            "0 <= n and n < 5",
            "5 > n and n >= 0",
        ):
            source = f"""def prefix(a: "Int[4]", n: int):
    assert {guard}
    total = 0
    for i in range(n):
        total += a[i]
    return total
"""
            with self.subTest(guard=guard):
                self.compare(
                    compile_python(source),
                    [dict(a=[1, -3, 9, 8], n=n) for n in (4, 0, 2, 5, -1, 1, 9_999_999, 3)],
                )
        source = """def tally(a: "Int[4]"):
    weighted = 0
    for i, value in enumerate(a):
        weighted += i * value
    for value in a:
        weighted -= value
    return weighted, sum(a, 1), min(a), max(a)
"""
        self.compare(
            compile_python(source),
            [dict(a=a) for a in ([1, 2, 3, 4], [-2, 3, 0, -3], [9_999_999, 1, -2, 0], [0] * 4)],
        )

    def test_chained_comparison_keeps_short_circuiting_after_export(self):
        mod = compile_python("def f(x: int): return 0 < x <= 10 // x != 7")
        self.compare(mod, [dict(x=x) for x in (-5, 0, 1, 3, 4, 5, 9_999_999)])

    def test_three_routes_to_excel(self):
        batches = list(sample_values(seed=1024, count=30))
        for path in sorted(SAMPLES.glob("*.sheet.json")):
            name = path.name.split(".")[0]
            for mod in (
                load_sheet(path),
                load(SAMPLES / f"{name}.sfir"),
                compile_python((SAMPLES / f"{name}.py").read_text("utf-8")),
            ):
                with self.subTest(name=name, blocks=len(mod.functions[0].blocks)):
                    self.compare(mod, [data[name] for data in batches])

    def test_boundaries_failing_unused_path_and_recovery(self):
        source = """def f(x: int,y: int):
    if y == 0:
        return 0
    if x < 0:
        return 1 // 0
    if y < 0:
        z = x * y
    else:
        z = x + y
    return z // y + z % y
"""
        data = [
            dict(x=x, y=y)
            for x in (0, 7, 9999999, -4, True, None, 0.25, "x", 2)
            for y in (-3, 0, 1, 2)
        ]
        self.compare(compile_python(source), data)

    def test_bits_and_dynamic_reads(self):
        m = compile_python("""def bits(x: int, y: int):
    return x << y, x >> y, x & 255, x | 8, x ^ 19
""")
        xs = [0, 1, 7, 233, 4097, 9999999, -1]
        self.compare(m, [dict(x=x, y=y) for x in xs for y in (0, 1, 7, 22, 31, 32, -1)])
        m = compile_python("""def update(i: int,j: int,x: int):
    a = [[1,2],[3,4],[5,6]]
    a[i][j] = x
    return a, a[j][i]
""")
        self.compare(m, [dict(i=i, j=j, x=8) for i in (0, -1, -2, 1, 2, 3) for j in (0, 1, -1, 2)])

    def test_range_analysis_keeps_needed_overflow_checks(self):
        rand = random.Random(271)
        for expr in (
            "(x & 255) * y",
            "((x | 256) ^ 3) + y",
            "(x >> 8) * y",
            "((x - y) if x > y else (x + y)) * 106",
            "abs(x) * (y % 8)",
        ):
            m = compile_python(f"def arith(x: int, y: int):\n    return {expr}")
            data = [
                dict(x=rand.randint(0, 9999999), y=rand.randint(-9999999, 9999999))
                for _ in range(45)
            ]
            self.compare(m, data)

    def test_bounded_text_loop_and_case_sensitive_comparison(self):
        source = """def total(msg: "Text<8>"):
    n = 0
    for i in range(len(msg)):
        n += ord(msg[i])
    return n
"""
        self.compare(
            compile_python(source), [dict(msg=s) for s in ("a", "Aa1", "", "01234567", "=!?", " ")]
        )
        self.compare(
            compile_python('def f(x: "Text<4>",y: "Text<4>"): return x == y'),
            [dict(x="Aa", y=y) for y in ("aa", "Aa", "b")],
        )

    def test_budget_diagnostic_is_distinct_from_unsupported_or_invalid(self):
        with self.assertRaises(Unsupported):
            plan(compile_python("def f(x: int):\n    while x:\n        x -= 1\n    return x"))
        with self.assertRaisesRegex(BudgetExceeded, "dimensions"):
            plan(compile_python('def f(a: "Int[2,65]"): return a[0][0]'))
        with self.assertRaisesRegex(ForgeError, "Invalid type"):
            compile_python('def f(a: "Int[0]"): return a')
        with self.assertRaises(Unsupported):
            plan(load(SAMPLES / "balances.sfir"), bitmap="closing")

    def test_formula_graph_cannot_depend_on_initial_values(self):
        mod = load(SAMPLES / "balances.sfir")
        path = self.root / "a.xlsx"
        other = self.root / "b.xlsx"
        a = export(mod, dict(opening=3, delta=[1, 2, 3]), path)
        b = export(mod, dict(opening=-7, delta=[4, 5, 6]), other)
        self.assertEqual(a, b)
        self.assertEqual(Probe(path).formulas, Probe(other).formulas)
        with self.assertRaisesRegex(ForgeError, "already exists"):
            export(mod, dict(opening=4, delta=[3, 4, 5]), path)
        self.assertEqual(len(list(self.root.iterdir())), 2)

    def test_bitmap_is_generic_and_stored_as_formulas(self):
        mod = compile_python(
            dedent("""
        def checker(phase: int):
            out = [[0]*5 for _ in range(3)]
            for y in range(3):
                for x in range(5):
                    out[y][x] = (x+y+phase)%2
            return out
        """)
        )
        path = self.root / "pixels.xlsx"
        grid = export(mod, dict(phase=0), path, bitmap="out")
        probe = Probe(path)
        self.assertEqual(grid.count, len(probe.formulas))
        with ZipFile(path) as archive:
            self.assertNotIn("xl/vbaProject.bin", archive.namelist())
            self.assertFalse(any("media/" in n for n in archive.namelist()))
            self.assertIn(b"conditionalFormatting", archive.read("xl/worksheets/sheet1.xml"))
        for phase in (0, 1):
            probe.calculate({"C8": phase})
            self.assertEqual(probe.get("Run", "H6"), phase)
            self.assertEqual(probe.get("Run", "I6"), 1 - phase)

    def test_qr_demo_contains_a_live_grid_and_no_embedded_bitmap(self):
        from hashlib import sha256

        root = EXAMPLES.parent
        path = root / "outputs/winter26-precision/SheetForge-QR.xlsx"
        evidence = json.loads((root / "docs/qr-v3-verification.json").read_text("utf-8"))
        from sheetforge.v2.codec import dumps

        source = (SAMPLES / "qr_v3.py").read_text("utf-8")
        self.assertEqual(
            evidence["ir_sha256"], sha256(dumps(compile_python(source)).encode()).hexdigest()
        )
        with ZipFile(path) as archive:
            self.assertFalse(any("media/" in n or n.endswith(".bin") for n in archive.namelist()))
            raw = archive.read("xl/worksheets/sheet1.xml")
            self.assertEqual(raw.count(b"<f>"), 843)
            self.assertIn(b"H6:AJ34", raw)
            self.assertIn(
                b"https://codeolympics.com/winter-2026/", archive.read("xl/sharedStrings.xml")
            )
