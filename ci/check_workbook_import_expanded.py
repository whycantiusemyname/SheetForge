"""Portable SheetForge workbook-import regressions. Run from the repository root."""
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile

NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
DOCREL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006"

def sheet(cells, before="", after=""):
    return f'<worksheet xmlns="{NS}">{before}<sheetData>{cells}</sheetData>{after}</worksheet>'

def row(index, cells):
    return f'<row r="{index}">{cells}</row>'

def c(addr, value, formula=None, attrs=""):
    f = "" if formula is None else f"<f{attrs}>{formula}</f>"
    return f'<c r="{addr}">{f}<v>{value}</v></c>'

class WorkbookImport(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def workbook(self, sheets, full_precision=None, strict=False):
        ns = "http://purl.oclc.org/ooxml/spreadsheetml/main" if strict else NS
        rel = "http://purl.oclc.org/ooxml/officeDocument/relationships" if strict else DOCREL
        path = self.root / "book.xlsx"
        attr = "" if full_precision is None else f'<calcPr fullPrecision="{full_precision}"/>'
        tabs, links, types = [], [], []
        with ZipFile(path, "w") as z:
            for i, (name, xml) in enumerate(sheets.items(), 1):
                tabs.append(f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>')
                links.append(f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="worksheets/sheet{i}.xml"/>')
                types.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
                z.writestr(f"xl/worksheets/sheet{i}.xml", xml.replace(f'xmlns="{NS}"', f'xmlns="{ns}"', 1))
            z.writestr("xl/workbook.xml", f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>{"".join(tabs)}</sheets>{attr}</workbook>')
            z.writestr("xl/_rels/workbook.xml.rels", f'<Relationships xmlns="{PKG}/relationships">{"".join(links)}</Relationships>')
            z.writestr("_rels/.rels", f'<Relationships xmlns="{PKG}/relationships"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>')
            z.writestr("[Content_Types].xml", f'<Types xmlns="{PKG}/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>{"".join(types)}</Types>')
        return path

    def check(self, book, dest, answer=None, source="A1", tab="Data", value=9, diagnostic=None):
        spec = self.root / "probe.sheet.json"
        spec.write_text(json.dumps({"name": "probe", "sheet": tab, "inputs": {"x": [source, "Int"]},
                                    "outputs": {"answer": [dest, "Int"]}}), encoding="utf-8")
        (self.root / "probe.json").write_text(json.dumps({"x": value}), encoding="utf-8")
        p = subprocess.run([sys.executable, "-m", "sheetforge.v2", str(spec), "--workbook", str(book)],
                           capture_output=True, text=True, timeout=20)
        if answer is None:
            self.assertEqual(p.returncode, 2, (p.stdout, p.stderr))
            self.assertNotIn("Traceback", p.stderr)
            if diagnostic:
                self.assertIn(diagnostic, p.stderr.lower())
        else:
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["outputs"], {"answer": answer})

    def test_multicell_cached_outputs_are_not_constants(self):
        for kind, formula in (("array", "A1*{1;2;3}"), ("array", "_xlfn.SEQUENCE(3)*A1"),
                              ("dataTable", "")):
            with self.subTest(kind=kind, formula=formula):
                table = ' dt2D="1" r1="G1" r2="A1"' if kind == "dataTable" else ""
                xml = row(1, c("A1", 4)+c("C1", 4, formula, f' t="{kind}" ref="C1:C3"{table}')
                          +c("D1", 9, "C2+1")+c("E1", 5, "A1+1"))
                xml += row(2, c("C2",8))+row(3,c("C3",12))
                book = self.workbook({"Data": sheet(xml)})
                for dest in ("C1", "$c$2", "C3", "D1"):
                    self.check(book, dest)
                self.check(book, "D1", source="$c$2")
                self.check(book, "E1", 10)

    def test_shared_ref_can_contain_an_independent_editable_cell(self):
        xml = row(1,c("A1",4)+c("D1",5,"A1+1",' t="shared" ref="D1:D3" si="0"')+c("E1",59,"D2+A1"))
        xml += row(2,c("D2",55))+row(3,c("A3",5)+c("D3",6,"",' t="shared" si="0"'))
        book=self.workbook({"Data":sheet(xml)})
        self.check(book,"D1")
        self.check(book,"D3")
        self.check(book,"D3",source="D3")
        self.check(book,"D2",55)
        self.check(book,"E1",64)
        self.check(book,"E1",13,source="$d$2")

    def test_formats_of_integers_are_exact(self):
        for token, expected in (("42",42),("42.0",42),("4.2E1",42),("42E0",42),
                                ("0000000042",42),("-42.0",-42),("-0.0",0),
                                ("-9.999999E6",-9999999),("42.5",None),("1E-2",None),
                                ("9999999.0000000001",None),("10000000",None)):
            with self.subTest(token=token):
                self.check(self.workbook({"Data":sheet(row(1,c("A1",4)+c("B1",token)))}),"B1",expected)

    def test_display_precision_is_a_workbook_setting(self):
        for attr in (None, "1", "true", "0", "false"):
            with self.subTest(attr=attr):
                book = self.workbook({"Data":sheet(row(1,c("A1",4)+c("B1",5,"A1+1")))},attr)
                if attr in ("0", "false"):
                    self.check(book,"B1",diagnostic="precision")
                else:
                    self.check(book,"B1",10)

    def test_merged_input_requires_its_editable_anchor(self):
        xml=row(1,c("A1",4)+c("B1",5,"A1+1")+c("C1",43,"D1+1")+c("D1",42))
        book=self.workbook({"Data":sheet(xml,after='<mergeCells count="1"><mergeCell ref="D1:E1"/></mergeCells>')})
        self.check(book,"B1",10)
        self.check(book,"C1",10,source="$d$1")
        self.check(book,"C1",source="$e$1",diagnostic="merged")

    def test_transition_evaluation_is_checked_only_on_the_selected_sheet(self):
        xml=row(1,c("A1",7)+c("B1",3)+c("C1",-1,"MOD(-A1,B1)"))
        tabs={"Data":sheet(xml),"LegacyOne":sheet(xml,'<sheetPr transitionEvaluation="1"/>'),
              "LegacyTrue":sheet(xml,'<sheetPr transitionEvaluation="true"/>'),
              "ExplicitDefault":sheet(xml,'<sheetPr transitionEvaluation="0"/>')}
        book=self.workbook(tabs)
        self.check(book,"C1",2,value=7)
        self.check(book,"C1",2,value=7,tab="ExplicitDefault")
        for name in ("LegacyOne","LegacyTrue"):
            self.check(book,"C1",value=7,tab=name,diagnostic="transition")

    def test_visible_escaped_tab_names_not_internal_aliases(self):
        tabs = {}
        for i, wire_name in enumerate(("DataA", "Data_x005f_x0041_",
                                       "Data_x005f_x005f_x005f_x0041_", "Data _xD83E__xDDEA_"), 1):
            tabs[wire_name] = sheet(row(1, c("A1", 4) + c("B1", i+4, f"A1+{i}")))
        book = self.workbook(tabs)
        self.check(book, "B1", 10, tab="DataA")
        self.check(book, "B1", 11, tab="Data_x0041_")
        self.check(book, "B1", 12, tab="Data_x005f_x0041_")
        self.check(book, "B1", 13, tab="Data " + chr(0x1F9EA))
        self.check(book, "B1", tab="Data_x005f_x005f_x005f_x0041_")

    def test_strict_workbook_and_strict_precision_guard(self):
        tabs = {"Data": sheet(row(1, c("A1", 4) + c("B1", 5, "A1+1")))}
        self.check(self.workbook(tabs, strict=True), "B1", 10)
        self.check(self.workbook(tabs, full_precision="0", strict=True), "B1", diagnostic="precision")

    def test_redirected_ir_is_lossless_utf8(self):
        typed = self.root / "typed.py"
        source = "def " + chr(0x6210) + chr(0x679C) + "(x: int) -> int:\n    return x + 1\n"
        typed.write_text(source, encoding="utf-8")
        env = dict(os.environ, PYTHONIOENCODING="gbk")
        emit = subprocess.run([sys.executable, "-m", "sheetforge.v2", str(typed), "--ir"],
                              env=env, capture_output=True, timeout=20)
        self.assertEqual(emit.returncode, 0, emit.stderr)
        self.assertIn(source.split()[1].split("(")[0], emit.stdout.decode("utf-8"))
        redirect = self.root / "redirect.sfir"
        redirect.write_bytes(emit.stdout)
        read = subprocess.run([sys.executable, "-m", "sheetforge.v2", str(redirect), "--check"],
                              capture_output=True, timeout=20)
        self.assertEqual(read.returncode, 0, read.stderr)

    def formatted_blanks(self, n):
        cols = [chr(65+i) for i in range(2, 26)] + ["A"+chr(65+i) for i in range(8)]
        xml = row(1, c("A1", 4) + c("B1", 5, "A1+1"))
        for i in range(2, n+2):
            xml += row(i, "".join(f'<c r="{column}{i}" s="0"/>' for column in cols))
        return self.workbook({"Data": sheet(xml)})

    def test_unrelated_format_records_below_limit(self):
        self.check(self.formatted_blanks(127), "B1", 10)

    def test_unrelated_format_records_are_not_populated_cells(self):
        self.check(self.formatted_blanks(128), "B1", 10)

    def test_true_population_limit_and_duplicate_blank_addresses_still_apply(self):
        cols = [chr(65+i) for i in range(2, 26)] + ["A"+chr(65+i) for i in range(8)]
        xml = row(1, c("A1", 4) + c("B1", 5, "A1+1"))
        for i in range(2, 130):
            xml += row(i, "".join(c(f"{col}{i}", 1) for col in cols))
        self.check(self.workbook({"Data": sheet(xml)}), "B1", diagnostic="populated cells")
        blank = '<c r="D2" s="0"/>'
        xml = row(1, c("A1", 4) + c("B1", 5, "A1+1")) + row(2, blank + blank)
        self.check(self.workbook({"Data": sheet(xml)}), "B1", diagnostic="duplicate")

    def test_styled_blank_inputs_are_editable_outside_formula_ranges(self):
        blank = '<c r="D2" s="0"/>'
        xml = row(1, c("A1", 4) + c("B1", 1, "D2+1")) + row(2, blank)
        book = self.workbook({"Data": sheet(xml)})
        self.check(book, "B1", 10, source="D2")
        self.check(book, "B1", diagnostic="blank")
        xml = row(1, c("A1", 4) + c("B1", 1, "D2+1") +
                  c("D1", 4, "A1*{1;2;3}", ' t="array" ref="D1:D3"')) + row(2, blank)
        self.check(self.workbook({"Data": sheet(xml)}), "B1", source="D2", diagnostic="formula range")

if __name__ == "__main__":
    unittest.main()