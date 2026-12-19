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


def sample_values(seed=120, count=64):
    rng = random.Random(seed)
    for i in range(count):

        def rand():
            return rng.randint(-300, 300)

        yield {
            "balances": {"opening": rand(), "delta": [rand() for _ in range(3)]},
            "guarded": {"x": rand(), "d": 0 if i % 5 == 0 else rng.randint(-6, 6)},
            "histogram": {"items": [rng.randrange(3) for _ in range(4)]},
            "transpose": {"source": [[rand() for _ in range(3)] for _ in range(2)]},
        }


class WorksheetFrontEnd(unittest.TestCase):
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
