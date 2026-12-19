"""Reject a bad layout before writing and audit the actual XML before publication.

The planner has just three kinds of dependencies. Inputs cannot depend on output.
One trace row may depend on its own DAG, immutable tables and the prior row.
Summary, visit counts and the inspector are downstream of the entire machine.
The template is uniform, so proving the row property once covers all steps.
"""

import re
from graphlib import CycleError, TopologicalSorter
from itertools import islice
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from xlsxwriter.utility import xl_cell_to_rowcol

from .grid import FIRST_INPUT, INITIAL, SOURCE_FIRST, SOURCE_WINDOW, Grid, col
from .ir import ForgeError

_SHEETS = ("Run", "Trace", "Source")
_PARTS = {
    "[Content_Types].xml",
    "_rels/.rels",
    "xl/_rels/workbook.xml.rels",
    "xl/workbook.xml",
    "xl/sharedStrings.xml",
    "xl/styles.xml",
    "xl/theme/theme1.xml",
    "docProps/core.xml",
    "docProps/app.xml",
    *(f"xl/worksheets/sheet{i}.xml" for i in range(1, 4)),
}
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REF = re.compile(r"(?:(Run|Trace|Source)!)?([A-Z]{1,3}[1-9]\d*)(?::([A-Z]{1,3}[1-9]\d*))?")
_FUNCTION = re.compile(
    r"(?:AND|OR|IF|INT|INDEX|ABS|MIN|MAX|COUNTIF|NOT|ISBLANK|ISNUMBER|LEN|LEFT)(?=\()"
)
_TEXT = re.compile(r'"[^"]*"')


def _references(formula):
    # The language emitted by this backend is deliberately tiny. This checker
    # is not an Excel parser and never accepts arbitrary user formulas.
    text = _TEXT.sub("", formula).replace("$", "")
    stripped = _REF.sub("", text)
    stripped = _FUNCTION.sub("", stripped).replace("TRUE", "")
    if re.search(r"[^0-9()+,*/=<>:&\-]", stripped) or ":" in stripped:
        raise ForgeError(f"Unapproved term in generated formula {formula[:80]!r}.")
    for match in _REF.finditer(text):
        sheet, start, finish = match.groups()
        r1, c1 = xl_cell_to_rowcol(start)
        r2, c2 = xl_cell_to_rowcol(finish) if finish else (r1, c1)
        if c1 != c2 or r2 < r1:
            raise ForgeError("Expected an ordered single-column range.")
        yield sheet, c1 + 1, r1 + 1, r2 + 1


def _acyclic(edges, region):
    try:
        tuple(TopologicalSorter(edges).static_order())
    except CycleError as exc:
        raise ForgeError(f"Circular reference in {region}.") from exc


def validate_layout(g: Grid):
    """The first repeated row is also checked against the smaller initial row."""
    g.check_size()
    run_inputs = {f"{c}{f.row}" for c in "BCDKL" for f in g.fields}
    graph_end = g.graph_first + len(g.program.nodes) - 1
    fault_end = g.fault_first + len(g.faults) - 1
    for row, cells in islice(g.rows(), 2):
        edges = {}
        for column, body in cells.items():
            deps = set()
            for sheet, c, lo, hi in _references(body):
                if sheet == "Source":
                    static = (
                        g.graph_first <= lo <= hi <= graph_end
                        and c in (3, 4)
                        or g.fault_first <= lo <= hi <= fault_end
                        and c in (4, 5)
                    )
                    if not static:
                        raise ForgeError("Trace reads outside the immutable source tables.")
                elif sheet == "Run":
                    if c not in (11, 12) or lo < FIRST_INPUT or hi >= FIRST_INPUT + len(g.fields):
                        raise ForgeError("Trace may only read validated inputs from Run.")
                elif sheet is None and lo == hi == row and c in cells:
                    deps.add(c)
                elif (
                    sheet is None
                    and lo == hi == row - 1
                    and row > INITIAL
                    and c in g.initial
                    and c in g.template
                ):
                    continue
                else:
                    raise ForgeError(f"Invalid trace dependency in {col(column)}{row}.")
            edges[column] = deps
        _acyclic(edges, f"trace row {row}")

    run_graph = {}
    allowed = run_inputs | set(g.run_formulas) | set(g.run_constants) | {f"C{g.inspector}"}
    for address, body in g.run_formulas.items():
        deps = set()
        for sheet, c, lo, hi in _references(body):
            if sheet == "Trace" and address not in run_inputs:
                if 2 <= c <= len(g.headers) and INITIAL <= lo <= hi <= INITIAL + g.steps:
                    continue
            if (
                sheet == "Source"
                and c == 4
                and lo == SOURCE_FIRST
                and hi == SOURCE_FIRST + len(g.source_lines) - 1
                and address in {f"G{r}" for r in range(FIRST_INPUT, FIRST_INPUT + SOURCE_WINDOW)}
            ):
                continue
            if sheet is None and hi - lo < len(allowed):
                refs = {f"{col(c)}{row}" for row in range(lo, hi + 1)}
                if not refs <= allowed:
                    raise ForgeError(f"Unknown Run reference in {address}.")
                if address in run_inputs and not refs <= run_inputs:
                    raise ForgeError("Input validation cannot depend on a result.")
                deps.update(refs)
            else:
                raise ForgeError(f"Invalid Run dependency in {address}.")
        run_graph[address] = deps
    _acyclic(run_graph, "Run")
    for address, body in g.source_formulas.items():
        for sheet, c, lo, hi in _references(body):
            if sheet == "Trace" and c == 3 and INITIAL <= lo <= hi <= INITIAL + g.steps:
                continue
            if sheet is None and c == 2 and g.graph_first <= lo == hi <= graph_end:
                continue
            raise ForgeError(f"Invalid Source dependency in {address}.")


def _expected(g, name):
    if name == "Trace":
        for row, cells in g.rows():
            for c, body in sorted(cells.items()):
                yield f"{col(c)}{row}", body
    else:
        formulas = g.run_formulas if name == "Run" else g.source_formulas
        for address in sorted(formulas, key=xl_cell_to_rowcol):
            yield address, formulas[address]


def _check_sheet(stream, name, g):
    expected = iter(_expected(g, name))
    for _, element in ET.iterparse(stream):
        if element.tag == _NS + "c":
            formula = element.find(_NS + "f")
            if formula is not None:
                cell = element.get("r")
                if (cell, formula.text) != next(expected, None) or formula.attrib:
                    raise ForgeError(f"Unexpected or changed formula at {name}!{cell}.")
            if element.get("t") == "e":
                raise ForgeError(f"Cached spreadsheet error in {name}.")
            element.clear()
        elif element.tag == _NS + "row":
            element.clear()
    if next(expected, None) is not None:
        raise ForgeError(f"Missing generated formulas in {name}.")


def audit_xlsx(path, g: Grid):
    """Only for compiler-created files. Check formulas and actual package parts."""
    try:
        with ZipFile(path) as archive:
            names = archive.namelist()
            if len(names) != len(_PARTS) or set(names) != _PARTS:
                raise ForgeError("Unexpected or missing workbook part.")
            for part in ("_rels/.rels", "xl/_rels/workbook.xml.rels"):
                for rel in ET.fromstring(archive.read(part)):
                    if rel.get("TargetMode") == "External" or ":" in rel.get("Target", ""):
                        raise ForgeError("External workbook relationship.")
            root = ET.fromstring(archive.read("xl/workbook.xml"))
            sheets = tuple(s.get("name") for s in root.find(_NS + "sheets"))
            calc = root.find(_NS + "calcPr")
            if (
                sheets != _SHEETS
                or calc is None
                or calc.get("fullCalcOnLoad") != "1"
                or calc.get("iterate", "0") != "0"
                or calc.get("calcMode", "auto") != "auto"
            ):
                raise ForgeError("Invalid sheet order or calculation mode.")
            for i, sheet in enumerate(_SHEETS, 1):
                with archive.open(f"xl/worksheets/sheet{i}.xml") as stream:
                    _check_sheet(stream, sheet, g)
    except (BadZipFile, ET.ParseError, KeyError) as exc:
        raise ForgeError("The generated workbook package is malformed.") from exc
