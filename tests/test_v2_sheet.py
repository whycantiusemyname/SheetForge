import json
import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import xlsxwriter

from sheetforge.ir import ForgeError
from sheetforge.v2 import Machine, compile_python, compile_sheet, run
from sheetforge.v2.codec import dumps, loads
from sheetforge.v2.sheet import load_sheet
from tests.support import EXAMPLES

SAMPLES = EXAMPLES / "v2"


def formula(text, kind="Int", **extra):
    return compile_sheet(
        {
            "name": "calc",
            "sheet": "Data",
            "inputs": {"x": ["B1", "Int"]},
            "outputs": {"result": ["C1", kind]},
            "cells": {"C1": text, **extra},
        }
    )


def weighted_values():
    return [
        dict(scores=[92, 85, 73, 96], weights=[30, 30, 20, 20]),
        dict(scores=[0, 0, 0, 0], weights=[0, 100, 0, 0]),
        dict(scores=[100, 100, 100, 100], weights=[100, 100, 100, 100]),
        dict(scores=[100, 0, 0, 0], weights=[0, 0, 0, 0]),
        dict(scores=[0, -1, 10, 55], weights=[1, 1, 1, 0]),
        dict(scores=[10, 20, 30, 40], weights=[1, 0, 101, 0]),
        dict(scores=[9_999_999] * 4, weights=[9_999_999] * 4),
        dict(scores=[1, 2, 3, 4], weights=[-1, 1, 2, 1]),
    ]


def sample_values(seed=120, count=64):
    rng = random.Random(seed)
    # Preserve the established sequence for the other four programs.
    fixed = weighted_values()
    marks = random.Random(seed + 1)
    for i in range(count):

        def rand():
            return rng.randint(-300, 300)

        yield {
            "balances": {"opening": rand(), "delta": [rand() for _ in range(3)]},
            "guarded": {"x": rand(), "d": 0 if i % 5 == 0 else rng.randint(-6, 6)},
            "histogram": {"items": [rng.randrange(3) for _ in range(4)]},
            "transpose": {"source": [[rand() for _ in range(3)] for _ in range(2)]},
            "weighted": fixed[i]
            if i < len(fixed)
            else {
                "scores": [marks.randrange(101) for _ in range(4)],
                "weights": [marks.randrange(101) for _ in range(4)],
            },
        }


class WorksheetFrontEnd(unittest.TestCase):
    def test_numbered_rows_with_implicit_addresses_and_iso_dates(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "date.xlsx"
            spec = Path(tmp) / "calc.sheet.json"
            mapping = {
                "name": "calc",
                "sheet": "Data",
                "inputs": {"x": ["C1", "Int"]},
                "outputs": {"answer": ["B1", "Int"]},
            }
            spec.write_text(json.dumps(mapping), encoding="utf-8")
            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Data")
                page.write_number("A1", 46000)
                page.write_formula("B1", "=A1+C1")
            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}

            for epoch, day, expected in (
                (0, "2025-12-09", 46000),
                (1, "2029-12-10", 46000),
                (0, "1900-02-28", 59),
                (0, "1900-03-01", 61),
                (1, "1904-01-01", 0),
                (0, "2025-12-09T12:00:00", None),
            ):
                with ZipFile(path, "w") as archive:
                    for name, part in parts.items():
                        if name == "xl/workbook.xml":
                            part = part.replace(
                                b"<workbookPr ", f'<workbookPr date1904="{epoch}" '.encode()
                            )
                        if name == "xl/worksheets/sheet1.xml":
                            part = part.replace(
                                b'<c r="A1"><v>46000</v>',
                                f'<!-- note --><c t="d"><v>{day}</v>'.encode(),
                            )
                            part = part.replace(b'<c r="B1">', b"<c>")
                        archive.writestr(name, part)
                if expected is None:
                    with self.assertRaises(ForgeError):
                        load_sheet(spec, path)
                else:
                    result = run(load_sheet(spec, path), {"x": 9})
                    self.assertEqual(result.outputs, {"answer": expected + 9})

    def test_format_only_records_do_not_consume_the_populated_cell_budget(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "styled.xlsx"
            spec = Path(tmp) / "styled.sheet.json"

            def read(editable="A1", output="B1"):
                mapping = {
                    "name": "calc",
                    "sheet": "Data",
                    "inputs": {"x": [editable, "Int"]},
                    "outputs": {"answer": [output, "Int"]},
                }
                spec.write_text(json.dumps(mapping), encoding="utf-8")
                return run(load_sheet(spec, path), {"x": 9}).outputs["answer"]

            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Data")
                page.write_number("A1", 4)
                page.write_formula("B1", "=A1+1")
                page.write_formula("C1", "=D2+1")
                fill = book.add_format({"bg_color": "#EEFFEE"})
                for row in range(1, 67):
                    for col in range(3, 66):
                        page.write_blank(row, col, None, fill)
                for row in range(4096 - 3):
                    page.write_number(row, 70, 0)
            self.assertEqual(read(), 10)
            self.assertEqual(read("D2", "C1"), 10)
            with self.assertRaisesRegex(ForgeError, "Data!D2"):
                read(output="C1")

            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}
            for extra, reason in (
                (b'<c r="D2" s="1"/>', "Duplicate"),
                (b'<c r="F1"><v>0</v></c>', "4096"),
                (b'<c r="F1"><f>1</f></c>', "4096"),
                (b'<c r="F1" t="inlineStr"><is><t>abc</t></is></c>', "4096"),
            ):
                with ZipFile(path, "w") as archive:
                    for name, part in parts.items():
                        if name == "xl/worksheets/sheet1.xml":
                            part = part.replace(b"</row>", extra + b"</row>", 1)
                        archive.writestr(name, part)
                with self.assertRaisesRegex(ForgeError, reason):
                    read()

    def test_visible_names_decode_once_in_standard_and_strict_workbooks(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "source.xlsx"
            spec = Path(tmp) / "calc.sheet.json"
            with xlsxwriter.Workbook(path) as book:
                for add in (2, 3):
                    page = book.add_worksheet(f"Sheet{add}")
                    page.write_formula("B1", f"=A1+{add}")
            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}

            def read(name):
                mapping = {
                    "name": "calc",
                    "sheet": name,
                    "inputs": {"x": ["A1", "Int"]},
                    "outputs": {"answer": ["B1", "Int"]},
                }
                spec.write_text(json.dumps(mapping), encoding="utf-8")
                return run(load_sheet(spec, path), {"x": 9}).outputs["answer"]

            def save(strict, *, duplicate=False, mixed=False):
                with ZipFile(path, "w") as archive:
                    for name, part in parts.items():
                        if name == "xl/workbook.xml":
                            part = part.replace(b'"Sheet2"', b'"Data_x005f_x0041_"').replace(
                                b'"Sheet3"',
                                b'"Data_x005F_x0041_"'
                                if duplicate
                                else b'"Data_x005f_x005f_x005f_x0041_"',
                            )
                        if strict and not (mixed and name == "xl/worksheets/sheet1.xml"):
                            part = part.replace(
                                b"http://schemas.openxmlformats.org/spreadsheetml/2006/main",
                                b"http://purl.oclc.org/ooxml/spreadsheetml/main",
                            ).replace(
                                b"http://schemas.openxmlformats.org/officeDocument/2006/relationships",
                                b"http://purl.oclc.org/ooxml/officeDocument/relationships",
                            )
                        archive.writestr(name, part)

            for strict in (False, True):
                save(strict)
                self.assertEqual(read("Data_x0041_"), 11)
                self.assertEqual(read("Data_x005f_x0041_"), 12)
                with self.assertRaisesRegex(ForgeError, "exactly one"):
                    read("DataA")
                save(strict, duplicate=True)
                with self.assertRaisesRegex(ForgeError, "exactly one"):
                    read("Data_x0041_")
            save(True, mixed=True)
            with self.assertRaisesRegex(ForgeError, "namespace"):
                read("Data_x0041_")

    def test_transition_evaluation_is_checked_only_on_the_selected_sheet(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "source.xlsx"
            spec = Path(tmp) / "calc.sheet.json"
            with xlsxwriter.Workbook(path) as book:
                for name in ("Data", "Other"):
                    page = book.add_worksheet(name)
                    page.write_formula("C1", "=MOD(-A1,3)")
                    page.write_formula("D1", "=MOD(A1,-3)")

            def read(name):
                mapping = {
                    "name": "calc",
                    "sheet": name,
                    "inputs": {"x": ["A1", "Int"]},
                    "outputs": {"a": ["C1", "Int"], "b": ["D1", "Int"]},
                }
                spec.write_text(json.dumps(mapping), encoding="utf-8")
                return run(load_sheet(spec, path), {"x": 7}).outputs

            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}
            for mode in ("0", "false", "1", "true"):
                with ZipFile(path, "w") as archive:
                    for name, part in parts.items():
                        if name == "xl/worksheets/sheet1.xml":
                            prop = f'<sheetPr transitionEvaluation="{mode}"/>'.encode()
                            part = part.replace(b"<dimension ", prop + b"<dimension ", 1)
                        archive.writestr(name, part)
                self.assertEqual(read("Other"), {"a": 2, "b": -2})
                if mode in ("1", "true"):
                    with self.assertRaisesRegex(ForgeError, "transition"):
                        read("Data")
                else:
                    self.assertEqual(read("Data"), {"a": 2, "b": -2})

    def test_display_precision_and_noneditable_merged_inputs(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "source.xlsx"
            spec = Path(tmp) / "calc.sheet.json"

            def read(editable):
                spec.write_text(
                    json.dumps(
                        {
                            "sheet": "Data",
                            "name": "calc",
                            "inputs": {"x": [editable, "Int"]},
                            "outputs": {"answer": ["C1", "Int"]},
                        }
                    ),
                    encoding="utf-8",
                )
                return load_sheet(spec, path)

            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Data")
                page.merge_range("A1:B1", 42)
                page.merge_range("E5:G7", "An unrelated title")
                page.write_formula("C1", "=A1+1")
            with self.assertRaisesRegex(ForgeError, "B1.*merged"):
                read("$b$1")
            with self.assertRaisesRegex(ForgeError, "G7.*merged"):
                read("G7")
            self.assertEqual(run(read("A1"), {"x": 17}).outputs, {"answer": 18})

            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}
            for precision in ("0", "false", "1", "true"):
                with ZipFile(path, "w") as archive:
                    for name, part in parts.items():
                        if name == "xl/workbook.xml":
                            part = part.replace(
                                b"<calcPr ", f'<calcPr fullPrecision="{precision}" '.encode()
                            )
                        archive.writestr(name, part)
                if precision in ("0", "false"):
                    with self.assertRaisesRegex(ForgeError, "precision"):
                        read("A1")
                else:
                    self.assertEqual(run(read("A1"), {"x": 1248}).outputs, {"answer": 1249})

    def test_what_if_table_members_include_indirect_and_missing_cells(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "table.xlsx"
            spec = Path(tmp) / "table.sheet.json"
            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Data")
                page.write_array_formula("C2:D4", "=1")
                page.write_number("C3", 8)
                page.write_formula("H1", "=C3+1")
            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}
            with ZipFile(path, "w") as archive:
                for n, part in parts.items():
                    if n == "xl/worksheets/sheet1.xml":
                        part = part.replace(
                            b'<f t="array" ref="C2:D4">1</f>',
                            b'<f t="dataTable" ref="C2:D1048576"/>',
                        )
                    archive.writestr(n, part)
            for inp, out in (("E1", "$c$3"), ("E1", "H1"), ("D1048576", "H1")):
                spec.write_text(
                    json.dumps(
                        {
                            "sheet": "Data",
                            "name": "tab",
                            "inputs": {"x": [inp, "Int"]},
                            "outputs": {"answer": [out, "Int"]},
                        }
                    ),
                    encoding="utf-8",
                )
                with self.assertRaisesRegex(ForgeError, "formula range"):
                    load_sheet(spec, path)

    def test_shared_formula_rectangle_allows_independent_cells_between_members(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "source.xlsx"
            spec = Path(tmp) / "calc.sheet.json"
            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Data")
                page.write_formula("D1", "=A1+1")
                page.write_number("D2", 55)
                page.write_formula("D3", "=A3+1")
                page.write_formula("E1", "=D2+A1")
            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}
            with ZipFile(path, "w") as archive:
                for name, part in parts.items():
                    if name == "xl/worksheets/sheet1.xml":
                        part = part.replace(
                            b"<f>A1+1</f>", b'<f t="shared" ref="D1:D3" si="0">A1+1</f>'
                        ).replace(b"<f>A3+1</f>", b'<f t="shared" si="0"/>')
                    archive.writestr(name, part)

            def read(cell, editable="A1"):
                mapping = {
                    "name": "calc",
                    "sheet": "Data",
                    "inputs": {"x": [editable, "Int"]},
                    "outputs": {"answer": [cell, "Int"]},
                }
                spec.write_text(json.dumps(mapping), encoding="utf-8")
                return run(load_sheet(spec, path), {"x": 9}).outputs["answer"]

            self.assertEqual(read("D2"), 55)
            self.assertEqual(read("E1"), 64)
            self.assertEqual(read("D2", "D2"), 9)
            for cell in ("D1", "D3"):
                with self.assertRaisesRegex(ForgeError, cell):
                    read(cell)

    def test_array_members_are_never_imported_as_cached_constants(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path, spec = Path(tmp) / "source.xlsx", Path(tmp) / "data.sheet.json"

            def read(output, editable="A1"):
                spec.write_text(
                    json.dumps(
                        {
                            "sheet": "Data",
                            "name": "calc",
                            "inputs": {"x": [editable, "Int"]},
                            "outputs": {"answer": [output, "Int"]},
                        }
                    ),
                    encoding="utf-8",
                )
                return load_sheet(spec, path)

            for dynamic in (False, True):
                with xlsxwriter.Workbook(path) as book:
                    page = book.add_worksheet("Data")
                    page.write_number("A1", 4)
                    if dynamic:
                        page.write_dynamic_array_formula("C1:C3", "=$A$1*SEQUENCE(3)")
                    else:
                        page.write_array_formula("C1:C3", "=$A$1*{1;2;3}")
                    page.write_number("C2", 8)
                    page.write_number("C3", 12)
                    page.write_formula("D1", "=C2+1", None, 9)
                    page.write_formula("E1", "=A1*2", None, 8)
                for key in ("C1", "C2", "C3", "D1"):
                    with (
                        self.subTest(dynamic=dynamic, key=key),
                        self.assertRaisesRegex(ForgeError, "Data!C"),
                    ):
                        read(key)
                with self.assertRaisesRegex(ForgeError, "C2"):
                    read("D1", "C2")
                self.assertEqual(run(read("E1"), {"x": 11}).outputs, {"answer": 22})

    def test_import_numeric_spellings_without_rounding(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            path = Path(tmp) / "source.xlsx"
            spec = Path(tmp) / "calc.sheet.json"
            spec.write_text(
                json.dumps(
                    {
                        "sheet": "Data",
                        "name": "calc",
                        "inputs": {"x": ["A1", "Int"]},
                        "outputs": {"answer": ["C1", "Int"]},
                    }
                ),
                encoding="utf-8",
            )
            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Data")
                page.write_number("B1", 42)
                page.write_formula("C1", "=B1+A1")
            with ZipFile(path) as archive:
                parts = {n: archive.read(n) for n in archive.namelist()}

            def replace(value):
                with ZipFile(path, "w") as archive:
                    for n, part in parts.items():
                        if n == "xl/worksheets/sheet1.xml":
                            part = part.replace(b"<v>42</v>", f"<v>{value}</v>".encode())
                        archive.writestr(n, part)
                return load_sheet(spec, path)

            for value in ("42", "42.0", "4.2E1", "42E0", "0000000042", "-42.0", "420e-1"):
                expected = -33 if value.startswith("-") else 51
                self.assertEqual(run(replace(value), {"x": 9}).outputs, {"answer": expected})
            for value in (
                "42.5",
                "1E-2",
                "42.00000000000000001",
                "1e7",
                "1e999999999",
                "NaN",
                "4_2",
            ):
                with self.subTest(value=value), self.assertRaises(ForgeError):
                    replace(value)

    def test_both_frontends_same_values_and_types(self):
        for path in SAMPLES.glob("*.sheet.json"):
            name = path.name.split(".")[0]
            source = (SAMPLES / (name + ".py")).read_text(encoding="utf-8")
            python = Machine(compile_python(source))
            graph = load_sheet(path)
            sheet = Machine(loads(dumps(graph)))
            self.assertEqual(python.main.inputs, sheet.main.inputs)
            self.assertEqual(python.main.outputs, sheet.main.outputs)
            for data in sample_values(count=100):
                expected = python.run(data[name])
                self.assertEqual(expected.status, "RETURNED")
                self.assertEqual(sheet.run(data[name]).outputs, expected.outputs)

    def test_static_formula_rules_and_precedence(self):
        for text, answer in [
            ("=-2+3*4-1", 9),
            ("=INT(-7/3)", -3),
            ("=MOD(7,-3)", -2),
            ("=IF($b$1<>0,ABS(B1),9)", 7),
            ("=sum(a1:A3,MAX(A1:A3),-1)", 8),
            ("=MIN(A1:A3)+(+B1)", -6),
            ("=IF(FALSE(),INT(1/0),99)", 99),
        ]:
            mod = formula(text, A1=1, A2=2, A3=3)
            self.assertEqual(run(mod, dict(x=-7)).outputs, dict(result=answer), text)
        self.assertEqual(run(formula("=B1<=42", "Bool"), dict(x=1)).outputs, dict(result=True))

    def test_branch_cache_does_not_leak_or_speculate(self):
        mod = formula("=IF(B1=0,10,D1)+IF(B1=0,20,D1)", D1="=INT(20/B1)")
        self.assertEqual(run(mod, dict(x=0)).outputs, dict(result=30))
        self.assertEqual(run(mod, dict(x=-3)).outputs, dict(result=-14))
        fail = run(formula("=IF(B1<>0,22,D1)", D1="=INT(1/B1)"), dict(x=0))
        self.assertEqual((fail.status, fail.fault.origin), ("ZERO_DIVISION", "Data!D1"))

    def test_index_is_one_based_and_scalar(self):
        spec = {
            "name": "choose",
            "sheet": "Data",
            "inputs": {"a": ["A1:A3", "Int[3]"], "i": ["B1", "Int"]},
            "outputs": {"v": ["C1", "Int"]},
            "cells": {"C1": "=INDEX(A1:A3,B1,1)"},
        }
        machine = Machine(compile_sheet(spec))
        for i in (-1, 0, 1, 2, 3, 4):
            result = machine.run(dict(a=[14, 20, 19], i=i))
            if 1 <= i <= 3:
                self.assertEqual(result.outputs, dict(v=[14, 20, 19][i - 1]))
            else:
                self.assertEqual(result.status, "INDEX_ERROR")

    def test_index_checks_both_coordinates_of_row_and_column_vectors(self):
        for region, axes in (("A1:A3", "D1,E1"), ("A1:C1", "E1,D1")):
            for singleton in ("E1", "1+0"):
                spec = {
                    "name": "pick",
                    "sheet": "Data",
                    "inputs": {"v": [region, "Int[3]"], "i": ["D1", "Int"], "j": ["E1", "Int"]},
                    "outputs": {"result": ["F1", "Int"]},
                    "cells": {"F1": f"=INDEX({region},{axes.replace('E1', singleton)})"},
                }
                machine = Machine(compile_sheet(spec))
                for i, j in ((2, 1), (1, 0), (3, 2), (3, -1), (4, 1)):
                    result = machine.run({"v": [9, 7, 8], "i": i, "j": j})
                    if i > 3 or (singleton == "E1" and j != 1):
                        self.assertEqual(result.status, "INDEX_ERROR")
                    else:
                        self.assertEqual(result.outputs, {"result": [9, 7, 8][i - 1]})

    def test_memoized_cells_do_not_shorten_dependency_paths(self):
        spec = {
            "name": "chain",
            "sheet": "Data",
            "inputs": {"x": ["A1", "Int"]},
            "cells": {f"A{i}": f"=A{i - 1}+1" for i in range(2, 69)},
        }
        for last in (64, 65, 66, 68):
            outputs = [("mid", ["A33", "Int"]), ("far", [f"A{last}", "Int"])]
            for order in (outputs, outputs[::-1]):
                spec["outputs"] = dict(order)
                if last <= 64:
                    result = run(compile_sheet(spec), {"x": 9})
                    self.assertEqual(result.outputs, {"mid": 41, "far": 72})
                    self.assertEqual(list(result.outputs), list(spec["outputs"]))
                else:
                    with self.assertRaisesRegex(ForgeError, "dependency depth"):
                        compile_sheet(spec)

    def test_logical_functions_are_strict_and_eager(self):
        expr = "=AND(B1>=0,NOT(OR(B1=1,B1>3)),D1:D2)"
        mod = formula(expr, "Bool", D1=True, D2=True)
        for x in range(-2, 6):
            got = run(mod, dict(x=x))
            self.assertEqual(got.outputs, {"result": x in {0, 2, 3}})
        for text in ["=OR(TRUE,INT(1/0)=0)", "=AND(FALSE,INT(1/0)=0)"]:
            self.assertEqual(run(formula(text, "Bool"), {"x": 1}).status, "ZERO_DIVISION")
        for text in ["=NOT(1)", "=AND(TRUE,B1)", "=OR(FALSE,0)", "=NOT(FALSE,TRUE)"]:
            with self.subTest(text=text), self.assertRaises(ForgeError):
                formula(text, "Bool")

    def test_sumproduct_resolves_each_argument_before_the_next(self):
        spec = {
            "name": "dot",
            "sheet": "Data",
            "inputs": {"a": ["A1:A3", "Int[3]"], "i": ["B1", "Int"], "d": ["C1", "Int"]},
            "outputs": {"total": ["J1", "Int"]},
        }
        for first, second in (
            ("=INT(1/C1)", "=INDEX(A1:A3,B1,1)"),
            ("=INDEX(A1:A3,B1,1)", "=INT(1/C1)"),
        ):
            for order in ("F1:F2,G1:G2", "G1:G2,F1:F2"):
                spec["cells"] = {
                    "F1": "=A1+1",
                    "F2": first,
                    "G1": second,
                    "G2": "=A2+1",
                    "J1": f"=SUMPRODUCT({order})",
                }
                machine = Machine(compile_sheet(spec))
                priority = first if order.startswith("F") else second
                both = "ZERO_DIVISION" if priority.startswith("=INT") else "INDEX_ERROR"
                for i, d, expected in (
                    (5, 0, both),
                    (5, 1, "INDEX_ERROR"),
                    (2, 0, "ZERO_DIVISION"),
                    (2, 1, "RETURNED"),
                ):
                    result = machine.run({"a": [12, 7, 8], "i": i, "d": d})
                    self.assertEqual(result.status, expected)
                    if expected == "RETURNED":
                        self.assertEqual(
                            result.outputs["total"], 99 if first.startswith("=INT") else 69
                        )

    def test_sumproduct_shape_type_and_overflow(self):
        args = dict(D1=2, D2=-3, E1=4, E2=5, F1=7, F2=8, G1=-2, G2=10)
        matrix = formula("=SUMPRODUCT(D1:E2,F1:G2)", **args)
        result = run(matrix, {"x": 0})
        self.assertEqual(result.outputs, dict(result=2 * 7 + 4 * (-2) - 3 * 8 + 5 * 10))
        big = formula("=SUMPRODUCT(B1:B2,D1:D2)", B2=1, D1=2, D2=0)
        self.assertEqual(run(big, {"x": 5_000_000}).status, "INTEGER_RANGE")
        for text in [
            "=SUMPRODUCT(D1:D2,F1:G1)",  # equal element count, different shape
            "=SUMPRODUCT(D1:D2,F1:F2,G1:G2)",
            "=SUMPRODUCT(D1:D2,7)",
            "=SUMPRODUCT(D1:D2)",
        ]:
            with self.subTest(text=text), self.assertRaises(ForgeError):
                formula(text, **args)
        with self.assertRaises(ForgeError):
            formula("=SUMPRODUCT(D1:D2,F1:F2)", **{**args, "D1": True})

    def test_forbidden_references_cycles_and_bad_shapes(self):
        for body in [
            "=A1",
            "=C1+1",
            "=IF(TRUE,0,C1)",
            "=B1/2",
            "=1.75",
            "=IF(B1,1,0)",
            "=INT(1/)",
            "=INDEX(B1,0)",
            "=A1:B2",
            "=2^3",
            "=SUM(A1:A999999)",
            "=XFE1",
            "=A1048577",
            "=Other!A1",
            "=[file.xls]A1",
            "=INDIRECT(B1)",
            "=NOW()",
            "=1 +",
            "=",
            "=0<>1",
            "=IF(B1=0,1,FALSE)",
            "=TRUE()+1",
            "=1 2",
            "=SUM(C1:A1)",
            "=A$0",
            "=" + "-" * 600 + "1",
        ]:
            with self.subTest(body=body), self.assertRaises(ForgeError):
                formula(body)
        spec = json.loads((SAMPLES / "balances.sheet.json").read_text())
        for name, field in [
            ("opening", ["C2", "Int"]),
            ("delta", ["C2:C4", "Int[4]"]),
            ("delta", ["C2:C4", "Int[1,3]"]),
            ("delta", ["C2:C4", "Text<3>[3]"]),
        ]:
            with self.assertRaises(ForgeError):
                compile_sheet({**spec, "inputs": {**spec["inputs"], name: field}})

    def test_xlsx_uses_formula_even_if_cached_result_is_false(self):
        with TemporaryDirectory(prefix="sheetforge-check-", dir=EXAMPLES.parent) as root:
            path = Path(root) / "ledger.xlsx"
            spec = SAMPLES / "balances.sheet.json"
            with xlsxwriter.Workbook(path) as book:
                page = book.add_worksheet("Ledger")
                page.write_string("A1", "not a dependency")
                page.write("D1", 999)
                for row in range(2, 5):
                    page.write(f"C{row}", -15)
                    page.write_formula(f"D{row}", f"=D{row - 1}-C{row}", None, 999999)
            imported = load_sheet(spec, path)
            self.assertEqual(
                run(imported, dict(opening=20, delta=[-7, 5, -6])).outputs,
                dict(balances=[27, 22, 28], closing=28),
            )
            with self.assertRaises(ForgeError):
                load_sheet(SAMPLES / "guarded.sheet.json", path)
            with ZipFile(path, "w") as archive:
                archive.writestr("xl/workbook.xml", "<!DOCTYPE a><a/>")
            with self.assertRaises(ForgeError):
                load_sheet(spec, path)
            path.write_bytes(b"<not a package>")
            with self.assertRaises(ForgeError):
                load_sheet(spec, path)
