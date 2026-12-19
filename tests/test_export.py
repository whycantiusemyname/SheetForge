import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from sheetforge.__main__ import main
from sheetforge.audit import audit_xlsx, validate_layout
from sheetforge.export import export
from sheetforge.frontend import compile_source
from sheetforge.grid import INITIAL, MAX_FORMULAS, MAX_WIDTH, plan
from sheetforge.ir import ForgeError
from sheetforge.worker import compile_text
from tests.support import DEMO, EXAMPLES, example

N = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def formulas(path):
    with ZipFile(path) as package:
        return {
            (sheet, cell.get("r")): cell.find(N + "f").text
            for sheet in range(1, 4)
            for cell in ET.fromstring(package.read(f"xl/worksheets/sheet{sheet}.xml")).iter(N + "c")
            if cell.find(N + "f") is not None
        }


class WorkbookTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="sheetforge-check-", dir=EXAMPLES.parent)
        self.addCleanup(work.cleanup)
        self.folder = Path(work.name)
        self.target = self.folder / "run.xlsx"
        self.program, self.values = example("gcd")

    def test_real_package_has_only_planned_formulas(self):
        g = export(self.program, self.values, self.target, 9)
        full = formulas(self.target)
        self.assertEqual(len(full), g.count)
        with ZipFile(self.target) as package:
            self.assertIsNone(package.testzip())
            self.assertFalse(any(name.endswith(".bin") for name in package.namelist()))
            self.assertNotIn("externalLinks", "".join(package.namelist()))
            source = ET.fromstring(package.read("xl/worksheets/sheet3.xml"))
            self.assertIsNotNone(source.find(".//" + N + "pane"))
            panel = ET.fromstring(package.read("xl/worksheets/sheet1.xml"))
            self.assertEqual(len(list(panel.iter(N + "dataValidation"))), 2)
            self.assertIsNotNone(panel.find(".//" + N + "conditionalFormatting"))
        self.assertIn("Trace!", full[1, "C6"])
        self.assertIn("INDEX(Trace!", full[1, "B6"])
        self.assertTrue(any("INT(" in value for (i, _), value in full.items() if i == 2))
        self.assertEqual(len(g.headers), len(g.template) + 1)
        self.assertEqual(set(g.template), set(range(2, len(g.headers) + 1)))

    def test_never_specializes_to_a_sample_run(self):
        program, initial = example("lower_bound")
        alternate = {"values": [-12, -7, -7, -7, 0], "target": 7}
        other = self.folder / "other.xlsx"
        with patch("sheetforge.runtime.run", side_effect=AssertionError("unexpected evaluation")):
            a = export(program, initial, self.target, 15)
            b = export(compile_source(program.source, alternate), alternate, other, 15)
        self.assertEqual(a.program, b.program)
        self.assertEqual(formulas(self.target), formulas(other))
        self.assertNotEqual(self.target.read_bytes(), other.read_bytes())

    def test_comments_and_formula_like_source_are_plain_text(self):
        source = (
            "# https://example.invalid/\n"
            'def f(x):\n    # =HYPERLINK("example.invalid")\n'
            "    return (x\n            + 7)\n"
        )
        graph = compile_source(source, {"x": 1})
        export(graph, {"x": 1}, self.target, 1)
        with ZipFile(self.target) as archive:
            self.assertIn(b"HYPERLINK", archive.read("xl/sharedStrings.xml"))
            self.assertNotIn("xl/worksheets/_rels/sheet3.xml.rels", archive.namelist())
        for body in formulas(self.target).values():
            self.assertNotIn("HYPERLINK", body)
            self.assertNotIn("example.invalid", body)
            self.assertNotIn(str(self.folder), body)

    def test_preflight_budget_rejections(self):
        for steps in (0, -1, 1025, True, 2.5):
            with self.assertRaises(ForgeError):
                export(self.program, self.values, self.target, steps)
        for repetitions, dimension in [(60, "columns"), (40, "formulas")]:
            source = "def f(x):\n" + " x = x + 1 + 1\n" * repetitions + " return x"
            graph = compile_source(source, {"x": 0})
            with self.assertRaisesRegex(ForgeError, dimension):
                export(graph, {"x": 0}, self.target, 1024)
        self.assertFalse(self.target.exists())
        graph = compile_source("def f(x):\n" + " x = x + 1 + 1\n" * 35 + " return x", {"x": 0})
        grid = plan(graph, 21)
        self.assertLess(grid.count, MAX_FORMULAS)
        self.assertLess(len(grid.headers), MAX_WIDTH)
        validate_layout(grid)

    def test_no_overwrite_or_temporary_leaks(self):
        self.target.write_bytes(b"original")
        with self.assertRaisesRegex(ForgeError, "already exists"):
            export(self.program, self.values, self.target, 1)
        self.assertEqual(self.target.read_bytes(), b"original")
        other = self.folder / "failed.xlsx"
        with patch("sheetforge.export.audit_xlsx", side_effect=ForgeError("audit failed")):
            with self.assertRaisesRegex(ForgeError, "audit failed"):
                export(self.program, self.values, other, 8)
        self.assertEqual(list(self.folder.iterdir()), [self.target])

    def test_malformed_ir_is_not_exported(self):
        bad = replace(self.program, version=0)
        with self.assertRaises(ForgeError):
            export(bad, self.values, self.target)
        with self.assertRaises(ForgeError):
            export(self.program, {"a": True, "b": 3}, self.target)
        with self.assertRaises(ForgeError):
            export(self.program, self.values, self.folder / "out.xlsm")
        self.assertFalse(list(self.folder.iterdir()))

    def test_reject_cycles_and_unsafe_dependencies(self):
        for bad in (
            "B@",
            "Run!$B$6",
            "Source!$F$1",
            "XFD@",
            "Q9999",
            "Run!K10:K999",
            "SUM(B1:B9)",
            'INDIRECT("A1")',
            "[book]Other!A1",
        ):
            grid = plan(self.program, 10)
            grid.template[2] = bad
            with self.subTest(body=bad), self.assertRaises(ForgeError):
                validate_layout(grid)
        for address, body in (("B6", "H6"), ("H6", "B6")):
            grid.run_formulas[address] = body
        grid.template[2] = "1"
        with self.assertRaisesRegex(ForgeError, "Circular"):
            validate_layout(grid)
        grid = plan(self.program, 10)
        grid.run_formulas["D10"] = "B6"
        with self.assertRaisesRegex(ForgeError, "cannot depend"):
            validate_layout(grid)

    def test_corrupted_output_fails_audit(self):
        grid = export(self.program, self.values, self.target, 8)
        with ZipFile(self.target) as archive:
            parts = {name: archive.read(name) for name in archive.namelist()}
        sheet = "xl/worksheets/sheet2.xml"
        book = "xl/workbook.xml"
        rels = "xl/_rels/workbook.xml.rels"
        for key, value in [
            (sheet, parts[sheet].replace(b"<f>0</f>", b"<f>1</f>", 1)),
            (book, parts[book].replace(b'fullCalcOnLoad="1"', b'iterate="1"')),
            (rels, parts[rels].replace(b'Target="', b'TargetMode="External" Target="', 1)),
            ("xl/vbaProject.bin", b"test marker"),
            (sheet, b"not XML"),
        ]:
            tampered = self.folder / "tampered.xlsx"
            with ZipFile(tampered, "w") as archive:
                for name, data in {**parts, key: value}.items():
                    archive.writestr(name, data)
            with self.subTest(key=key), self.assertRaises(ForgeError):
                audit_xlsx(tampered, grid)

    def test_zero_parameters_and_one_step(self):
        graph = compile_source("def f(): return 0", {})
        grid = export(graph, {}, self.target, 1)
        self.assertEqual(grid.fields, [])
        self.assertEqual(len(list(grid.rows())), 2)
        self.assertIn((2, f"B{INITIAL + 1}"), formulas(self.target))

    def test_source_window_reads_only_the_source_table(self):
        source = "def f(x):\n" + " x = x + 1\n" * 22 + " return x"
        graph = compile_source(source, {"x": 0})
        grid = export(graph, {"x": 0}, self.target, 24)
        self.assertIn("INDEX(Source!", grid.run_formulas["G10"])
        grid.run_formulas["G10"] = "Source!F100"
        with self.assertRaises(ForgeError):
            validate_layout(grid)

    def test_step_selection_cannot_specialize_the_machine(self):
        program, values = example("lower_bound")
        for bad in (-1, 17, 0.5, True):
            with self.assertRaises(ForgeError):
                export(program, values, self.target, 16, inspect_step=bad)
        grid = export(program, values, self.target, 16, inspect_step=4)
        other = self.folder / "automatic.xlsx"
        export(program, values, other, 16)
        self.assertEqual(formulas(self.target), formulas(other))
        with ZipFile(self.target) as saved:
            root = ET.fromstring(saved.read("xl/worksheets/sheet1.xml"))
            value = root.find(f".//{N}c[@r='C{grid.inspector}']/{N}v")
            self.assertEqual(value.text, "4")

    def test_bundled_demo_is_a_fresh_build(self):
        graph, inputs = example("lower_bound")
        grid = export(graph, inputs, self.target, inspect_step=4)
        audit_xlsx(DEMO, grid)
        # Compare uncompressed content to avoid depending on the zlib version.
        with ZipFile(DEMO) as demo, ZipFile(self.target) as fresh:
            self.assertEqual(set(demo.namelist()), set(fresh.namelist()))
            for name in fresh.namelist():
                self.assertEqual(demo.read(name), fresh.read(name), name)

    def test_cli_sidecar_and_machine_readable_trace(self):
        stdout, stderr = io.StringIO(), io.StringIO()
        args = [str(EXAMPLES / "gcd.py"), "-o", str(self.target), "--trace", "--steps", "8"]
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(args)
        self.assertEqual(code, 0, stderr.getvalue())
        records = [json.loads(line) for line in stdout.getvalue().splitlines()]
        self.assertEqual(records[2]["slots"], {"a": 105, "b": 42})
        self.assertEqual(records[-1]["result"], 21)
        self.assertTrue(self.target.is_file())
        self.assertIn("3 nodes", stderr.getvalue())
        with redirect_stderr(stderr):
            self.assertEqual(main(args), 2)
        self.assertIn("already exists", stderr.getvalue())

    def test_cli_failure_is_readable(self):
        for args in (["--steps", "0"], ["-i", str(self.folder / "missing.json")]):
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = main([str(EXAMPLES / "gcd.py"), "--ir", *args])
            self.assertEqual(code, 2)
            self.assertNotIn("Traceback", stderr.getvalue())

    def test_cli_never_imports_source(self):
        marker = self.folder / "file-that-must-not-exist"
        source = self.folder / "untrusted.py"
        source.write_text(
            f"open({str(marker)!r}, 'w').close()\ndef f(x): return 0\n", encoding="utf-8"
        )
        source.with_suffix(".json").write_text('{"x": 0}', encoding="utf-8")
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = main([str(source), "-o", str(self.target)])
        self.assertEqual(code, 2)
        self.assertFalse(marker.exists())
        self.assertFalse(self.target.exists())
        self.assertIn("exactly one ordinary function", stderr.getvalue())

    def test_worker_errors_cross_the_process_boundary(self):
        with self.assertRaisesRegex(ForgeError, "Duplicate input"):
            compile_text("def f(x): return x", '{"x":1,"x":2}')
        with self.assertRaisesRegex(ForgeError, "2:12"):
            compile_text("def f(x):\n    return sum(x)", '{"x":[3]}')

    def test_cli_fails_before_writing_a_malformed_file(self):
        source = self.folder / "deep.py"
        source.write_text("def f(): return " + "(" * 500 + "0" + ")" * 500, encoding="utf-8")
        source.with_suffix(".json").write_text("{}", encoding="utf-8")
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            self.assertEqual(main([str(source), "-o", str(self.target)]), 2)
        self.assertIn("levels of delimiters", stderr.getvalue())
        self.assertFalse(self.target.exists())
        self.assertNotIn("Traceback", stderr.getvalue())
