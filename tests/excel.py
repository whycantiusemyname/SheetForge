"""Optional integration suite. Never attach to an existing Excel session."""

from contextlib import contextmanager
from statistics import median
from time import perf_counter

from sheetforge.export import export
from sheetforge.grid import FIRST_INPUT, INITIAL, SOURCE_WINDOW, col
from sheetforge.ir import MAX_INT
from sheetforge.runtime import run

from .expect import check, check_details, check_run, display


@contextmanager
def isolated_excel():
    from win32com.client import DispatchEx

    app = DispatchEx("Excel.Application")
    try:
        app.Visible = False
        app.DisplayAlerts = False
        app.EnableEvents = False
        app.AutomationSecurity = 3  # msoAutomationSecurityForceDisable
        yield app
    finally:
        app.Quit()


@contextmanager
def open_book(app, path):
    book = app.Workbooks.Open(str(path.resolve()), UpdateLinks=0, ReadOnly=True, AddToMru=False)
    try:
        if app.Calculation != -4105:
            raise AssertionError("Excel is not in automatic calculation mode.")
        yield book
    finally:
        book.Close(False)


def _read_and_check(book, case, grid, values, tag):
    panel = book.Worksheets("Run")
    summary = panel.Range("B6:H6").Value2[0]
    trace = book.Worksheets("Trace")
    rows = trace.Range(f"B{INITIAL}:{col(grid.visible)}{INITIAL + case.steps}").Value2
    start = grid.graph_first
    hits = (
        book.Worksheets("Source").Range(f"F{start}:F{start + len(case.program.nodes) - 1}").Value2
    )
    counts = [hits] if len(case.program.nodes) == 1 else [x[0] for x in hits]
    step = check_run(case, grid, values, summary, rows, counts, tag=tag)
    events = run(grid.program, values, grid.steps)
    check_details(grid, values, events, step, _detail_values(panel, grid), tag)
    return step


def _detail_values(sheet, grid):
    first = grid.detail_first
    return sheet.Range(f"F{first}:J{first + grid.detail_rows - 1}").Value2


def _error_scan(book, tag, allowed_input_errors=0):
    for name in ("Run", "Trace", "Source"):
        sheet = book.Worksheets(name)
        area = sheet.UsedRange.Address
        errors = sheet.Evaluate(f"SUMPRODUCT(--ISERROR({area}))")
        check(errors, allowed_input_errors if name == "Run" else 0, f"{tag} errors on {name}")


def _edit_inputs(sheet, grid, values):
    if grid.fields:
        sheet.Range(f"C{FIRST_INPUT}:C{grid.fields[-1].row}").Value2 = tuple(
            (values[f.name] if f.index is None else values[f.name][f.index],) for f in grid.fields
        )


def _inspector(sheet, grid, values):
    events = run(grid.program, values, grid.steps)
    sel = grid.inspector
    control = sheet.Range(f"C{sel}")
    for i in (0, 1, 4, 5, 8, len(events) - 1):
        control.Value2 = i
        check_details(grid, values, events, i, _detail_values(sheet, grid), "User selection")
        check(sheet.Range(f"D{sel}").Value2, i, "Inspector step")
        check(
            sheet.Range("M11").Value2,
            grid.program.nodes[events[i].node - 1].span.line if i else "",
            "Inspector line",
        )
        check(sheet.Range(f"C{sel + 1}").Value2, display(events[i].decision), "Inspector decision")
        area = sheet.Range(f"C{sel + 4}:D{sel + 3 + len(grid.program.slots)}").Value2
        for k, (before, after) in enumerate(area):
            check(
                before, display(events[i - 1].slots[k]) if i else "", f"Inspector slot {k} before"
            )
            check(after, display(events[i].slots[k]), f"Inspector slot {k} after")
    for bad in (-1, len(events), "x", False, 1.5):
        control.Value2 = bad
        check(sheet.Range(f"D{sel}").Value2, "Invalid step", "Inspector guard")
        check(sheet.Range("B6").Value2, events[-1].result, "Inspector must not affect calculation")
    control.ClearContents()
    check(sheet.Range(f"D{sel}").Value2, len(events) - 1, "Inspector follows last")


def _invalid_edits(book, case, grid):
    sheet = book.Worksheets("Run")
    target = sheet.Range("C15")
    data = case.inputs[1]
    _edit_inputs(sheet, grid, data)
    _inspector(sheet, grid, data)
    count = steps = 0
    for bad in (None, 2.125, True, "abc", MAX_INT + 1, -MAX_INT - 1, "error"):
        if bad is None:
            target.ClearContents()
        elif bad == "error":
            target.Formula = "=1/0"
        else:
            target.Value2 = bad
        steps += _read_and_check(book, case, grid, {**data, "target": bad}, f"invalid {bad!r}")
        _error_scan(book, "bad input", int(bad == "error"))
        count += 1
    # The first incorrect element wins even if the target is still invalid.
    sheet.Range("C12").ClearContents()
    steps += _read_and_check(
        book, case, grid, {"values": [1, 3, None, 7, 9], "target": None}, "two bad fields"
    )
    count += 1
    for values in (case.inputs[3], case.inputs[0]):
        _edit_inputs(sheet, grid, values)
        steps += _read_and_check(book, case, grid, values, "recovered")
        count += 1
    _error_scan(book, "recovered")
    return count, steps


def _source_window(sheet, grid, values):
    events = run(grid.program, values, grid.steps)
    control = sheet.Range(f"C{grid.inspector}")
    for step in (1, 32, 64):
        control.Value2 = step
        executed = grid.program.nodes[events[step].node - 1].span.line
        shown = sheet.Range(f"F{FIRST_INPUT}:G{FIRST_INPUT + SOURCE_WINDOW - 1}").Value2
        indices = [int(row[0]) for row in shown]
        if executed not in indices:
            raise AssertionError(f"Source line {executed} outside window {indices}")
        for number, text in shown:
            check(text, grid.source_lines[int(number) - 1], f"Source window at step {step}")
    control.ClearContents()


def check_excel(root, programs):
    from .v2_excel import check_export, check_import

    opened = []
    latencies = []
    runs = steps = 0
    details = []
    with isolated_excel() as app:
        version = f"{app.Name} {app.Version} build {int(app.Build)}"
        print(version, flush=True)
        imported = check_import(app)
        exported = check_export(app, root)
        print(f"  v2 Excel exports  {exported['runs']} reference comparisons", flush=True)
        print(f"  v2 worksheet imports  {imported['runs']} three-way comparisons", flush=True)
        for case in programs:
            path = root / (case.name + ".xlsx")
            grid = export(case.program, case.inputs[0], path, case.steps)
            start = perf_counter()
            with open_book(app, path) as book:
                opened.append((perf_counter() - start) * 1000)
                sheet = book.Worksheets("Run")
                # Check automatic open, full rebuild and subsequent incremental edits.
                steps += _read_and_check(book, case, grid, case.inputs[0], case.name + " open")
                runs += 1
                app.CalculateFullRebuild()
                for i, values in enumerate(case.inputs):
                    if i:
                        start = perf_counter()
                        _edit_inputs(sheet, grid, values)
                        # Include the round trip until the terminal value is readable.
                        _ = sheet.Range("G6").Value2
                        latencies.append((perf_counter() - start) * 1000)
                    tag = f"{case.name} case {i} {values!r}"
                    steps += _read_and_check(book, case, grid, values, tag)
                    runs += 1
                _error_scan(book, case.name)
                if case.name == "lower_bound":
                    extra, used = _invalid_edits(book, case, grid)
                    runs += extra
                    steps += used
                if case.name == "all_writers":
                    _edit_inputs(sheet, grid, case.inputs[0])
                    _source_window(sheet, grid, case.inputs[0])
                    steps += _read_and_check(book, case, grid, case.inputs[0], "long source")
                    runs += 1
                details.append(
                    {
                        "program": case.name,
                        "formulas": grid.count,
                        "bytes": path.stat().st_size,
                        "open_ms": round(opened[-1], 2),
                    }
                )
            print(
                f"  {case.name:<18} {len(case.inputs):>3} input sets   {grid.count:>6} formulas",
                flush=True,
            )
    return {
        "engine": version,
        "v2_imports": imported,
        "v2_exports": exported,
        "runs": runs,
        "executed_steps": steps,
        "workbooks": len(programs),
        "edit_count_timed": len(latencies),
        "median_open_ms": round(median(opened), 2),
        "median_edit_ms": round(median(latencies), 2) if latencies else None,
        "files": details,
    }
