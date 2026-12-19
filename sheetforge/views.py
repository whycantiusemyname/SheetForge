"""Render the compiler's three views. Only the grid planner supplies formulas."""

import math
from datetime import datetime

from xlsxwriter import Workbook
from xlsxwriter.utility import xl_cell_to_rowcol

from .display import describe
from .grid import FIRST_INPUT, INITIAL, SOURCE_FIRST, SOURCE_WINDOW, Grid, col
from .ir import MAX_INT, ForgeError

INK = "#192D47"
MUTED = "#54677D"
BLUE = "#1D53B5"
PALE = "#EAF2FF"
VIOLET = "#593BAF"
LIGHT = "#F3F6FA"
RULE = "#CBD7E6"
GREEN = "#11634C"
WHITE = "#FFFFFF"
RED = "#A72A31"


def styles(book):
    def fmt(**options):
        return book.add_format(
            {
                "font_name": "Arial",
                "font_size": 10,
                "font_color": INK,
                "valign": "vcenter",
                **options,
            }
        )

    return {
        "title": fmt(bold=True, font_size=16),
        "function": fmt(font_name="Consolas", bold=True, font_size=14, font_color=VIOLET),
        "rule": fmt(bottom=2, bottom_color=INK),
        "section": fmt(bold=True, font_size=12),
        "subtle": fmt(font_color=MUTED, italic=True),
        "note": fmt(font_color=MUTED),
        "header": fmt(
            bg_color=INK, font_color=WHITE, align="center", bold=True, right=1, right_color=WHITE
        ),
        "internal": fmt(bg_color=MUTED, font_color=WHITE, align="center"),
        "band": fmt(bg_color=INK, font_color=WHITE, align="center_across", bold=True),
        "expression": fmt(font_name="Consolas", font_size=10, text_wrap=True),
        "output": fmt(
            font_name="Consolas", font_size=10, bold=True, font_color=VIOLET, align="right"
        ),
        "label": fmt(font_color=MUTED, bold=True),
        "name": fmt(font_name="Consolas", font_size=11),
        "cell": fmt(),
        "number": fmt(num_format="0", align="right"),
        "bold_number": fmt(bold=True, num_format="0", align="right"),
        "center": fmt(align="center"),
        "input": fmt(
            bg_color=PALE,
            font_color=BLUE,
            bold=True,
            num_format="General",
            align="right",
            bottom=1,
            bottom_color=WHITE,
            locked=False,
        ),
        "input_label": fmt(font_color=BLUE, bold=True),
        "value": fmt(font_size=15, bold=True, num_format="0", align="left"),
        "result": fmt(font_size=16, bold=True, num_format="0", font_color=GREEN, align="left"),
        "state": fmt(font_size=11, bold=True, font_color=GREEN, align="left"),
        "code": fmt(font_name="Consolas", font_size=11),
        "wrapped": fmt(font_name="Consolas", font_size=10, text_wrap=True),
        "line": fmt(font_color=MUTED, align="center"),
        "ok": fmt(font_color=MUTED, align="center"),
        "detail": fmt(font_name="Consolas", font_color=RED),
        "stripe": book.add_format({"bg_color": LIGHT}),
        "highlight": book.add_format({"bg_color": "#ECE6FF", "font_color": VIOLET, "bold": True}),
        "changed": book.add_format({"bg_color": "#DBF2E9", "font_color": GREEN, "bold": True}),
        "invalid": book.add_format({"bg_color": "#FDE6E3", "font_color": RED, "bold": True}),
        "returned": book.add_format({"font_color": GREEN, "bold": True}),
    }


def string(ws, row, column, text, style):
    # Never let compiler input select a writer type, a formula or a hyperlink.
    if ws.write_string(row - 1, column - 1, text, style) != 0:
        raise ForgeError("A source display cell is too long. Shorten that line or expression.")


def formula(ws, address, body, style):
    # An empty cache requests recalculation even in readers that skip a default 0.
    if ws.write_formula(address, "=" + body, style, "") != 0:
        raise ForgeError(f"Unable to emit formula at {address}.")


def highlight(ws, region, criteria, style):
    ws.conditional_format(region, {"type": "formula", "criteria": criteria, "format": style})


def header(ws, row, start, labels, style):
    for c, label in enumerate(labels, start):
        string(ws, row, c, label, style)
    ws.set_row(row - 1, 22)


def base(ws, title, end, fmt, color):
    ws.hide_gridlines(2)
    ws.set_tab_color(color)
    ws.set_column("A:A", 2.5)
    ws.set_default_row(19)
    ws.set_row(0, 9)
    ws.set_row(1, 29)
    ws.set_row(2, 5)
    ws.set_row(3, 8)
    ws.set_landscape()
    ws.fit_to_pages(1, 0)
    ws.set_margins(0.35, 0.35, 0.45, 0.45)
    string(ws, 2, 2, title, fmt["title"])
    for i in range(1, end):
        ws.write_blank(2, i, None, fmt["rule"])


def _run(ws, g, values, fmt, inspect_step):
    base(ws, "SheetForge", 10, fmt, INK)
    widths = [24, 15, 17, 3, 12, 28, 12, 12, 18]
    for i, width in enumerate(widths, 1):
        ws.set_column(i, i, width)
    ws.set_column("K:U", 18, None, {"hidden": True, "level": 1})
    ws.set_column("V:V", 2, None, {"collapsed": True})
    ws.set_zoom(95)
    string(ws, 2, 4, g.program.name, fmt["function"])
    for column, label in (
        (2, "Return value"),
        (3, "Steps used"),
        (4, "Step limit"),
        (6, "Last line"),
        (7, "Status"),
        (8, "Diagnostic"),
    ):
        string(ws, 5, column, label, fmt["label"])
    ws.set_row(5, 28)
    ws.write_number("D6", g.steps, fmt["value"])
    ws.set_row(6, 9)
    highlight(ws, "G6", '=G6<>"RETURNED"', fmt["invalid"])
    string(ws, 8, 2, "Inputs", fmt["section"])
    string(ws, 8, 3, "Edit the blue cells.", fmt["input_label"])
    header(ws, 9, 2, ("Parameter", "Value", "Check"), fmt["header"])
    for f in g.fields:
        value = values[f.name]
        if f.index is not None:
            value = value[f.index]
        string(ws, f.row, 2, f.label, fmt["name"])
        ws.write_number(f.row - 1, 2, value, fmt["input"])
    if g.fields:
        r = g.fields[-1].row
        area = f"C{FIRST_INPUT}:C{r}"
        ws.data_validation(
            area,
            {
                "validate": "integer",
                "criteria": "between",
                "minimum": -MAX_INT,
                "maximum": MAX_INT,
                "show_error": False,
                "input_title": "Integer input",
                "input_message": f"Use a whole number from {-MAX_INT} to {MAX_INT}.",
            },
        )
        highlight(ws, f"C{FIRST_INPUT}:D{r}", f'=$D{FIRST_INPUT}<>"OK"', fmt["invalid"])
    else:
        string(ws, 10, 2, "No parameters", fmt["note"])

    # A compact source view accompanies the step selector. The full program and
    # IR are kept together on Source, including longer lines and all comments.
    string(ws, 8, 6, "Source", fmt["section"])
    string(ws, 8, 7, "The selected step highlights its line.", fmt["subtle"])
    header(ws, 9, 6, ("Line",), fmt["header"])
    string(ws, 9, 7, "Python", fmt["band"])
    for c in range(7, 10):
        ws.write_blank(8, c, None, fmt["band"])
    if len(g.source_lines) <= SOURCE_WINDOW:
        for i, line in enumerate(g.source_lines, 1):
            ws.write_number(8 + i, 5, i, fmt["line"])
            text = line.expandtabs(8)
            string(ws, 9 + i, 7, text if len(text) <= 54 else text[:50] + " ...", fmt["code"])
    end = 9 + min(SOURCE_WINDOW, len(g.source_lines))
    highlight(ws, f"F10:J{end}", "=AND($M$10>0,$F10=$M$11)", fmt["highlight"])

    sel = g.inspector
    string(ws, sel - 1, 2, "Inspect a step", fmt["section"])
    string(ws, sel - 1, 3, "Select", fmt["input_label"])
    string(ws, sel - 1, 4, "Showing", fmt["label"])
    string(ws, sel, 2, "Blank follows last", fmt["subtle"])
    if inspect_step is None:
        ws.write_blank(f"C{sel}", None, fmt["input"])
    else:
        ws.write_number(f"C{sel}", inspect_step, fmt["input"])
    ws.data_validation(
        f"C{sel}",
        {
            "validate": "integer",
            "criteria": "between",
            "minimum": 0,
            "maximum": "=$C$6",
            "show_error": False,
            "input_title": "Inspect a step",
            "input_message": "Enter a step number, or clear to follow the last step.",
        },
    )
    highlight(ws, f"C{sel}:D{sel}", f"=NOT(ISNUMBER($D{sel}))", fmt["invalid"])
    if g.program.slots:
        header(ws, sel + 3, 2, ("Variable", "Before", "After"), fmt["header"])
        for i, slot in enumerate(g.program.slots):
            string(ws, sel + 4 + i, 2, slot.name, fmt["name"])
        start, last = sel + 4, sel + 3 + len(g.program.slots)
        highlight(
            ws,
            f"D{start}:D{last}",
            f'=AND(D{start}<>"",OR(C{start}="",D{start}<>C{start}))',
            fmt["changed"],
        )
    detail = g.detail_first
    header(
        ws,
        detail - 1,
        6,
        ("Operation", "Expression", "Input 1", "Input 2", "Output"),
        fmt["header"],
    )
    for row in range(detail, detail + g.detail_rows):
        ws.set_row(row - 1, 24)
    highlight(
        ws,
        f"J{detail}:J{detail + g.detail_rows - 1}",
        f"=AND($M$16>0,J{detail}=$G$6)",
        fmt["invalid"],
    )
    for addr, value in g.run_constants.items():
        if type(value) is int:
            ws.write_number(addr, value)
        elif ws.write_string(addr, value) != 0:
            raise ForgeError("Shorten the expression in the step inspector.")
    for column, text in enumerate(
        (
            "Validated",
            "First issue",
            "Selection",
            "Offset",
            "Count",
            "Op",
            "Expression",
            "Argument 1",
            "Argument 2",
            "Output",
            "Fault ordinal",
        ),
        11,
    ):
        string(ws, 9, column, text, fmt["internal"])
    note = detail + g.detail_rows + 1
    string(ws, note, 6, "Trace", fmt["label"])
    string(ws, note, 7, "Follow every step and inspect the formulas.", fmt["note"])
    string(ws, note + 1, 6, "Source", fmt["label"])
    string(ws, note + 1, 7, "See the full program, compiled nodes and visit counts.", fmt["note"])

    special = {
        "B6": "result",
        "C6": "value",
        "F6": "value",
        "G6": "state",
        "H6": "detail",
        f"F{detail - 2}": "section",
        f"D{sel}": "bold_number",
        f"B{sel + 1}": "name",
        f"C{sel + 1}": "center",
        f"D{sel + 1}": "center",
    }
    for addr, body in g.run_formulas.items():
        row, column = xl_cell_to_rowcol(addr)
        style = special.get(addr, "ok" if column == 3 and row < sel - 1 else "number")
        if FIRST_INPUT <= row + 1 <= end and column in (5, 6):
            style = "line" if column == 5 else "code"
        if detail <= row + 1 < detail + g.detail_rows and 5 <= column <= 9:
            style = ("center", "expression", "number", "number", "output")[column - 5]
        formula(ws, addr, body, fmt[style])
    ws.print_area(0, 0, max(sel + 4 + len(g.program.slots), note + 2), 9)
    ws.set_selection("B2")


def _trace(ws, g, fmt):
    base(ws, "Execution trace", g.visible, fmt, BLUE)
    end = INITIAL + g.steps
    ws.set_zoom(90)
    ws.freeze_panes(INITIAL - 1, 4)
    ws.repeat_rows(0, INITIAL - 2)
    widths = [8, 8, 8, 13, 10] + [max(12, min(len(s.name) + 4, 24)) for s in g.program.slots]
    widths += [9, 21, 13, 36]
    for c, width in enumerate(widths, 1):
        ws.set_column(c, c, width)
    ws.set_column(g.visible, len(g.headers) - 1, 22, None, {"hidden": True, "level": 1})
    ws.set_column(len(g.headers), len(g.headers), 2, None, {"collapsed": True})
    string(
        ws,
        5,
        2,
        "Each row shows the state after one action. Shading marks changed values.",
        fmt["note"],
    )
    header(ws, INITIAL - 1, 2, g.headers[1 : g.visible], fmt["header"])
    header(ws, INITIAL - 1, g.visible + 1, g.headers[g.visible :], fmt["internal"])
    for row, cells in g.rows():
        for c, body in cells.items():
            style = "number"
            if c in (2, 3, 4, 5, 6, g.visible - 3):
                style = "center"
            elif c == g.visible - 2:
                style = "cell"
            elif c == g.visible:
                style = "detail"
            elif c == g.visible - 1:
                style = "bold_number"
            formula(ws, f"{col(c)}{row}", body, fmt[style] if c <= g.visible else None)

    status = col(g.visible - 2)
    region = f"{status}{INITIAL}:{status}{end}"
    highlight(
        ws,
        region,
        f'=AND({status}{INITIAL}<>"",{status}{INITIAL}<>"RUNNING",{status}{INITIAL}<>"RETURNED")',
        fmt["invalid"],
    )
    highlight(ws, region, f'={status}{INITIAL}="RETURNED"', fmt["returned"])
    if g.program.slots:
        row = INITIAL + 1
        highlight(
            ws,
            f"G{row}:{col(g.visible - 4)}{end}",
            f'=AND(G{row}<>"",OR(G{row - 1}="",G{row}<>G{row - 1}))',
            fmt["changed"],
        )
    highlight(
        ws,
        f"B{INITIAL}:{col(g.visible)}{end}",
        f"=AND(ISNUMBER($B{INITIAL}),MOD($B{INITIAL},2)=0)",
        fmt["stripe"],
    )
    ws.print_area(0, 0, end - 1, g.visible - 1)


def _source(ws, g, fmt):
    base(ws, "Source and IR", 6, fmt, VIOLET)
    ws.set_zoom(95)
    for i, width in enumerate((10, 12, 23, 70, 11), 1):
        ws.set_column(i, i, width)
    ws.freeze_panes(3, 0)
    string(ws, 5, 2, g.program.name, fmt["section"])
    header(ws, SOURCE_FIRST - 1, 2, ("Line", "Nodes"), fmt["header"])
    string(ws, SOURCE_FIRST - 1, 4, "Python", fmt["band"])
    for c in (4, 5):
        ws.write_blank(SOURCE_FIRST - 2, c, None, fmt["band"])
    for i, text in enumerate(g.source_lines, 1):
        row = SOURCE_FIRST + i - 1
        ids = [str(n.id) for n in g.program.nodes if n.span.line == i]
        ws.write_number(row - 1, 1, i, fmt["line"])
        if ids:
            string(ws, row, 3, ", ".join(ids), fmt["line"])
        string(ws, row, 4, text.expandtabs(8), fmt["code"])

    string(ws, g.graph_first - 2, 2, "Compiled nodes", fmt["section"])
    header(
        ws,
        g.graph_first - 1,
        2,
        ("Node", "Line", "Action", "Calculations and control flow", "Visits"),
        fmt["header"],
    )
    for node in g.program.nodes:
        row = g.graph_first + node.id - 1
        ws.write_number(row - 1, 1, node.id, fmt["center"])
        ws.write_number(row - 1, 2, node.span.line, fmt["center"])
        string(ws, row, 4, node.action.kind, fmt["center"])
        calculations, action = describe(g.program, node)
        text = "\n".join([*calculations, action])
        string(ws, row, 5, text, fmt["wrapped"])
        lines = sum(max(1, math.ceil(len(s) / 61)) for s in text.splitlines())
        ws.set_row(row - 1, min(405, 9 + 16 * lines))
    for addr, body in g.source_formulas.items():
        formula(ws, addr, body, fmt["center"])
    highlight(
        ws,
        f"F{g.graph_first}:F{g.graph_first + len(g.program.nodes) - 1}",
        f"=F{g.graph_first}>0",
        fmt["changed"],
    )

    if g.faults:
        string(ws, g.fault_first - 2, 2, "Possible faults", fmt["section"])
        header(
            ws,
            g.fault_first - 1,
            2,
            ("ID", "Node.op", "Status", "Source location and expression"),
            fmt["header"],
        )
        for i, fault in enumerate(g.faults):
            row = g.fault_first + i
            ws.write_number(row - 1, 1, i + 1, fmt["center"])
            string(ws, row, 3, f"N{fault.node}.{fault.operation}", fmt["center"])
            string(ws, row, 4, fault.status, fmt["cell"])
            string(ws, row, 5, fault.detail, fmt["wrapped"])
    ws.print_area(0, 0, g.fault_first + len(g.faults) - 1, 5)


def write_book(file, g: Grid, values, *, inspect_step=None):
    with Workbook(
        file, {"in_memory": True, "strings_to_urls": False, "strings_to_formulas": False}
    ) as book:
        book.set_properties(
            {"title": "SheetForge", "author": "SheetForge", "created": datetime(2026, 12, 19)}
        )
        run, trace, source = (book.add_worksheet(name) for name in ("Run", "Trace", "Source"))
        fmt = styles(book)
        _run(run, g, values, fmt, inspect_step)
        _trace(trace, g, fmt)
        _source(source, g, fmt)
