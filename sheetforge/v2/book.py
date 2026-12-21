"""Render a preplanned, sample-independent v2 graph as native Excel formulas."""

from datetime import datetime
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from xlsxwriter import Workbook

from ..export import publish_new
from ..ir import ForgeError
from ..views import BLUE, GREEN, INK, LIGHT, MUTED, WHITE, base, formula, header, highlight, styles
from . import bitmap as pixels
from .layout import FIRST_CALC, Plan, TextValue, atom, elements
from .lowering import EMPTY
from .plan import plan
from .types import bind
from .xlsx import MAIN


def bind_initial(grid, values):
    return bind_ports(tuple(r.port for r in grid.inputs), values)


def bind_ports(ports, values):
    """Validate editable values against the signature without planning Excel cells."""
    if type(values) is not dict or values.keys() != {p.name for p in ports}:
        raise ForgeError("Supply the declared input names exactly once.")
    bound = {p.name: bind(p.type, values[p.name], p.name) for p in ports}
    for name, value in bound.items():
        if isinstance(value, str) and any(not 32 <= ord(c) <= 126 for c in value):
            raise ForgeError(f"Initial Excel text {name} must be printable ASCII.")
    return bound


def _formulas(grid):
    run = {}
    calc = {}
    state = grid.status
    run["C4"] = '"RETURNED"' if state == EMPTY else f'IF(Calc!{state}="","RETURNED",Calc!{state})'
    for region, value in zip(grid.outputs, grid.results, strict=True):
        for cell, v in zip(region.cells(), elements(value), strict=True):
            body = (
                (f"Calc!{v.value}" if v.reference else atom(v))
                if isinstance(v, TextValue)
                else f"Calc!{v}"
                if type(v) is str
                else atom(v)
            )
            if region.port.type.kind == "Bool":
                # Calc can inherit the helper cell's numeric format through a
                # bare reference. Return a logical value, even after XLSX resave.
                body = f"NOT(NOT({body}))"
            run[cell] = f'IF($C$4="RETURNED",{body},"")'
    for i, row in enumerate(grid.rows, FIRST_CALC):
        if row.value:
            calc[f"C{i}"] = row.value
        if row.status:
            calc[f"D{i}"] = row.status
    if grid.bitmap:
        run["C8"] = 'IF(ISBLANK(Run!C8),"",Run!C8)'
        return pixels.references(grid), run, calc
    return run, calc


def _write(path, grid, initial, formulas):
    with Workbook(
        path, {"in_memory": True, "strings_to_formulas": False, "strings_to_urls": False}
    ) as book:
        book.set_properties(
            {
                "title": "SheetForge / " + grid.name,
                "author": "SheetForge",
                "created": datetime(2026, 12, 20),
            }
        )
        front = book.add_worksheet("Run") if grid.bitmap else None
        run = book.add_worksheet("Details" if front else "Run")
        calc = book.add_worksheet("Calc")
        fmt = styles(book)
        if front:
            pixels.render(book, front, grid, initial, formulas[0], fmt)
        run_forms, calc_forms = formulas[-2:]
        text_input = book.add_format(
            {"num_format": "@", "font_color": BLUE, "bg_color": "#DEEDFF", "bold": True}
        )
        output = book.add_format(
            {
                "font_name": "Arial",
                "font_size": 11,
                "bold": True,
                "font_color": GREEN,
                "bg_color": "#E4F4EC",
                "align": "right",
                "valign": "vcenter",
                "bottom": 1,
                "bottom_color": WHITE,
            }
        )
        soft = book.add_format(
            {
                "font_name": "Consolas",
                "font_size": 10,
                "font_color": MUTED,
                "bg_color": LIGHT,
                "valign": "vcenter",
            }
        )
        base(run, "SheetForge", grid.width, fmt, INK)
        run.set_column("B:B", 26)
        wide = not front and grid.width >= 11
        run.set_column(2, grid.width - 1, 12 if wide else 15)
        if wide:
            run.set_zoom(85)
        run.set_row(3, 29)
        run.set_row(4, 20)
        run.set_row(5, 8)
        run.freeze_panes(5, 2)
        run.merge_range(1, 2, 1, grid.width - 1, grid.name, fmt["function"])
        run.write_string("B4", "Run status", fmt["label"])
        run.merge_range(3, 2, 3, grid.width - 1, "", fmt["state"])
        formula(run, "C4", run_forms["C4"], fmt["state"])
        highlight(run, "C4", '=C4<>"RETURNED"', fmt["invalid"])
        note = "Edit blue cells. Results recalculate in Excel. Open Calc to inspect each formula."
        if front:
            note = "Edit C8 on Run. This sheet mirrors the input and all numeric outputs."
        if grid.steps is not None:
            note = f"Edit blue cells on Run. Limit of {grid.steps} block visits. STEP_LIMIT clears results."
        run.merge_range(
            4,
            1,
            4,
            grid.width - 1,
            note,
            fmt["note"],
        )
        for items, role, label in (
            (grid.inputs, "Inputs", fmt["input_label"]),
            (grid.outputs, "Results", fmt["label"]),
        ):
            if not items:
                continue
            top = items[0].first - 2
            if front or items[0].width == 1:
                run.merge_range(top, 1, top, grid.width - 1, role, fmt["band"])
            run.set_row(top, 22)
            for r in items:
                p = r.port
                if not front and r.width > 1:
                    # Use the existing empty separator above each matrix. All
                    # source coordinates stay fixed when a legend is added.
                    legend = r.first - 2
                    run.write_string(legend, 1, role + "  /  column", fmt["header"])
                    for col in range(r.width):
                        run.write_number(legend, col + 2, col, fmt["header"])
                    run.set_row(legend, 22)
                for offset in range(r.height):
                    row = r.first - 1 + offset
                    coords = [offset]
                    if len(p.type.shape) > 2:
                        value, coords = offset, []
                        for extent in reversed(p.type.shape[:-1]):
                            value, index = divmod(value, extent)
                            coords.insert(0, index)
                    name = (
                        p.name if not p.type.shape else f"{p.name}  [{','.join(map(str, coords))}]"
                    )
                    if offset == 0 and len(p.type.shape) > 2:
                        name += "  " + str(p.type)
                    run.write_string(row, 1, name, label)
                    run.set_row(row, 22)
                if r.width + 4 < grid.width:
                    run.merge_range(
                        r.first - 1,
                        r.width + 3,
                        r.first - 1,
                        grid.width - 1,
                        str(p.type),
                        fmt["note"],
                    )
                if role == "Inputs":
                    for addr, value in zip(r.cells(), elements(initial[p.name]), strict=True):
                        if front:
                            formula(run, addr, run_forms[addr], fmt["name"])
                        elif p.type.kind == "Text":
                            run.write_string(addr, value, text_input)
                        else:
                            run.write(addr, value, fmt["input"])
                else:
                    for addr in r.cells():
                        formula(run, addr, run_forms[addr], output)
        last = grid.outputs[-1].first + grid.outputs[-1].height
        run.merge_range(
            last,
            1,
            last,
            grid.width - 1,
            f"{grid.count} formulas   /   {len(grid.rows)} calculation rows   /   Zero-based array indices",
            fmt["subtle"],
        )
        run.print_area(0, 0, last, grid.width - 1)
        if wide and last <= 42:
            run.fit_to_pages(1, 1)
        calc.hide_gridlines(2)
        calc.set_tab_color(BLUE)
        calc.freeze_panes(4, 2)
        calc.set_default_row(19)
        for i, w in enumerate((9, 19, 19, 25, 56)):
            calc.set_column(i, i, w)
        calc.set_row(0, 29)
        calc.merge_range("A1:E1", "Calculation graph", fmt["title"])
        calc.merge_range(
            "A2:E2",
            "Column D carries the first error on a path. A branch selects only its active path.",
            fmt["note"],
        )
        header(calc, 4, 1, ("Row", "Operation", "Value", "Path error", "Source"), fmt["header"])
        for i, row in enumerate(grid.rows, FIRST_CALC):
            calc.write_number(i - 1, 0, i, fmt["line"])
            calc.write_string(i - 1, 1, row.op, fmt["name"])
            calc.write_string(i - 1, 4, row.origin, soft)
            for column, style in [("C", fmt["bold_number"]), ("D", fmt["detail"])]:
                addr = f"{column}{i}"
                if addr in calc_forms:
                    formula(calc, addr, calc_forms[addr], style)
        if grid.rows:
            calc.autofilter(3, 0, len(grid.rows) + 3, 4)


def _audit(path, grid, formulas):
    with ZipFile(path) as archive:
        if any(n.endswith(".bin") or "externalLinks/" in n for n in archive.namelist()):
            raise ForgeError("Unexpected active or linked workbook content.")
        if sum(map(len, formulas)) != grid.count:
            raise ForgeError("Unexpected formula count in the worksheet plan.")
        for index, expected in enumerate(formulas, 1):
            sheet = ET.fromstring(archive.read(f"xl/worksheets/sheet{index}.xml"))
            actual = {
                c.attrib["r"]: c.findtext(MAIN + "f")
                for c in sheet.iter(MAIN + "c")
                if c.find(MAIN + "f") is not None
            }
            if actual != expected:
                raise ForgeError(f"Stored worksheet formulas differ from plan on sheet {index}.")


def export(
    module,
    values,
    destination: Path,
    *,
    bitmap: str | None = None,
    steps: int | None = None,
    max_rows: int | None = None,
) -> Plan:
    """Keep initial values out of planning and validate the serialized formulas."""
    grid = plan(module, bitmap=bitmap, steps=steps, max_rows=max_rows)
    initial = bind_initial(grid, values)
    formulas = _formulas(grid)
    with publish_new(destination) as tmp:
        _write(tmp, grid, initial, formulas)
        _audit(tmp, grid, formulas)
    return grid
