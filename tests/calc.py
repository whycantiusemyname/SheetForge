"""Recalculate disposable workbooks in an isolated LibreOffice process."""

import os
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from sheetforge.export import export
from sheetforge.grid import INITIAL, col
from sheetforge.runtime import run

from .expect import check_details, check_run

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def locate_calc():
    explicit = os.environ.get("SHEETFORGE_SOFFICE")
    if explicit:
        if not Path(explicit).is_file():
            raise FileNotFoundError("SHEETFORGE_SOFFICE must point to a LibreOffice executable.")
        return explicit
    for name in ("soffice.com", "soffice", "libreoffice"):
        executable = shutil.which(name)
        if executable:
            return executable
    for path in (
        Path("/Applications/LibreOffice.app/Contents/MacOS/soffice"),
        Path(os.environ.get("ProgramFiles", "C:/Program Files"))
        / "LibreOffice/program/soffice.com",
        Path("D:/Program Files/LibreOffice/program/soffice.com"),
    ):
        if path.is_file():
            return str(path)
    return None


def _read_sheet(package, index, strings):
    root = ET.fromstring(package.read(f"xl/worksheets/sheet{index}.xml"))
    cells = {}
    for cell in root.iter(NS + "c"):
        name = cell.get("r")
        kind = cell.get("t", "n")
        value = cell.findtext(NS + "v")
        if kind == "e":
            raise AssertionError(f"Calc error in sheet {index}, cell {name}, {value}")
        if value is None or value == "":
            continue
        if kind == "s":
            value = strings[int(value)]
        elif kind == "n":
            value = float(value)
        elif kind == "b":
            value = value == "1"
        cells[name] = value
    return cells


def _read_output(path, grid, case, values):
    # These are the newly computed values written by Calc, never the original
    # export (its formula caches are empty). Compare all rows with the oracle.
    with ZipFile(path) as package:
        strings = [
            "".join(x.itertext()) for x in ET.fromstring(package.read("xl/sharedStrings.xml"))
        ]
        panel, trace, source = [_read_sheet(package, i, strings) for i in (1, 2, 3)]
    summary = [panel.get(f"{letter}6") for letter in "BCDEFGH"]
    rows = [
        [trace.get(f"{col(c)}{row}") for c in range(2, grid.visible + 1)]
        for row in range(INITIAL, INITIAL + grid.steps + 1)
    ]
    hits = [source.get(f"F{grid.graph_first + i}") for i in range(len(grid.program.nodes))]
    step = check_run(case, grid, values, summary, rows, hits, tag=f"Calc {path.stem}")
    details = [
        [panel.get(f"{letter}{row}") for letter in "FGHIJ"]
        for row in range(grid.detail_first, grid.detail_first + grid.detail_rows)
    ]
    check_details(
        grid, values, run(grid.program, values, grid.steps), step, details, f"Calc {path.stem}"
    )
    return step


def check_calc(root, programs, executable):
    from sheetforge.v2 import compile_python
    from sheetforge.v2.book import export as export_v2

    root = root.resolve()
    out = root / "recalculated"
    out.mkdir()
    command = [executable, "-env:UserInstallation=" + (root / "profile").as_uri(), "--headless"]

    def invoke(*args):
        return subprocess.run(
            [*command, *args],
            stderr=subprocess.STDOUT,
            stdout=subprocess.PIPE,
            text=True,
            errors="replace",
            check=True,
            timeout=180,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout

    version = invoke("--version").strip().splitlines()[0]
    print(version, flush=True)
    jobs = []
    # The native suite exercises every incremental edit. Calc runs a selection
    # of distinct workbooks, including the untaken branch becoming active.
    selected = {
        "lower_bound": [0, 1, 2, 3],
        "guard": [0, 1],
        "signed": [0, 3, 11, 50],
        "index_first": [0, 1, 9, 13],
        "division_first": [0, 9],
        "limits": [0, 2, 3],
        "stalled": [0, 1],
        "two_arrays": [0, 1],
        "sum_vector": [0, 1],
    }
    for case in programs:
        for i in selected.get(case.name, [0]):
            values = case.inputs[i]
            path = root / f"{case.name}-{i}.xlsx"
            grid = export(case.program, values, path, case.steps)
            jobs.append((path, grid, case, values))
    boolean_book = root / "v2-boolean.xlsx"
    boolean_grid = export_v2(
        compile_python("def flags(x:int): return x > 0, x < 0"), {"x": 7}, boolean_book
    )
    result = invoke(
        "--convert-to",
        "xlsx",
        "--outdir",
        str(out),
        str(boolean_book),
        *(str(job[0]) for job in jobs),
    )
    with ZipFile(out / boolean_book.name) as package:
        sheet = ET.fromstring(package.read("xl/worksheets/sheet1.xml"))
        cells = {c.attrib["r"]: c for c in sheet.iter(NS + "c")}
        for region, expected in zip(boolean_grid.outputs, ("1", "0"), strict=True):
            (address,) = region.cells()
            cell = cells[address]
            if cell.get("t") != "b" or cell.findtext(NS + "v") != expected:
                raise AssertionError(f"Calc lost Boolean type or value at Run!{address}")
    steps = 0
    for path, grid, case, values in jobs:
        converted = out / path.name
        if not converted.is_file():
            raise AssertionError(f"Calc produced no {path.name}. Converter output {result[-400:]}")
        steps += _read_output(converted, grid, case, values)
    return {
        "engine": version,
        "workbooks": len(jobs) + 1,
        "runs": len(jobs) + 1,
        "executed_steps": steps,
        "v2_boolean_outputs": 2,
    }
