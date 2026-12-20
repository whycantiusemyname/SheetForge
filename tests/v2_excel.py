"""Native v2 checks in the isolated Excel instance owned by the test runner."""

import json

from sheetforge.v2 import Machine, compile_python, compile_sheet
from sheetforge.v2.formulas import area

from .bounded_samples import native_cases
from .test_v2_sheet import SAMPLES, sample_values


def _matrix(value):
    if not isinstance(value, list):
        return value
    if isinstance(value[0], list):

        def rows(v):
            if not isinstance(v[0], list):
                return [tuple(v)]
            return [r for child in v for r in rows(child)]

        return tuple(rows(value))
    return tuple((v,) for v in value)


def _read(sheet, mapping):
    results = {}
    for key, (ref, _) in mapping.items():
        raw = sheet.Range(ref).Value2
        region = area(ref)
        if not isinstance(raw, tuple):
            results[key] = raw
        elif region.width == 1:
            results[key] = [row[0] for row in raw]
        else:
            results[key] = list(map(list, raw))
    return results


def check_import(app):
    """Read back actual formulas, then edit inputs without recompiling either program."""
    book = app.Workbooks.Add()
    details = {}
    try:
        for path in sorted(SAMPLES.glob("*.sheet.json")):
            spec = json.loads(path.read_text(encoding="utf-8"))
            name = spec["name"]
            page = book.Worksheets.Add()
            page.Name = spec["sheet"]
            for cell, formula in spec["cells"].items():
                page.Range(cell).Formula = formula
            captured = {cell: page.Range(cell).Formula for cell in spec["cells"]}
            imported = Machine(compile_sheet(spec, cells=captured))
            compiled = Machine(compile_python((SAMPLES / (name + ".py")).read_text("utf-8")))
            runs = 0
            for batch in sample_values(count=64):
                inputs = batch[name]
                for field, (ref, _) in spec["inputs"].items():
                    page.Range(ref).Value2 = _matrix(inputs[field])
                actual = _read(page, spec["outputs"])
                a = imported.run(inputs)
                b = compiled.run(inputs)
                if (
                    a.status != "RETURNED"
                    or b.status != "RETURNED"
                    or a.outputs != actual
                    or b.outputs != actual
                ):
                    raise AssertionError((name, inputs, a, b, actual))
                runs += 1
            details[name] = runs
    finally:
        book.Close(False)
    return {"runs": sum(details.values()), "by_program": details}


def _check_exported(app, root, name, module, edits, *, steps=None):
    from sheetforge.v2.book import export
    from sheetforge.v2.layout import elements
    from sheetforge.v2.types import bind

    from .excel import open_book

    path = root / ("v2_" + name + ".xlsx")
    machine = Machine(module)
    grid = export(module, edits[0], path, steps=steps)
    total_steps = failures = 0
    with open_book(app, path) as book:
        page = book.Worksheets("Run")
        for i, data in enumerate(edits):
            if i:
                for region in grid.inputs:
                    value = data[region.port.name]
                    if (
                        region.port.type.kind == "Text"
                        and isinstance(value, str)
                        and value.startswith("'")
                    ):
                        value = "'" + value
                    page.Range(region.span).Value2 = _matrix(value)
            result = machine.run(data) if steps is None else machine.run(data, steps=steps)
            total_steps += result.steps
            failures += result.status != "RETURNED"
            actual = page.Range("C4").Value2
            if actual != result.status:
                raise AssertionError((name, i, data, actual, result.status))
            for region in grid.outputs:
                p = region.port
                if result.status == "RETURNED":
                    expected = elements(bind(p.type, result.outputs[p.name], p.name))
                else:
                    expected = ("",) * p.type.size
                raw = page.Range(region.span).Value2
                row = tuple(v for line in raw for v in line) if isinstance(raw, tuple) else (raw,)
                if row != expected or any(
                    type(x) is bool and type(y) is not bool
                    for x, y in zip(expected, row, strict=True)
                ):
                    raise AssertionError((name, i, data, p.name, row, expected))
        for tab in ("Run", "Calc"):
            sheet = book.Worksheets(tab)
            area = sheet.UsedRange.Address
            if sheet.Evaluate(f"SUMPRODUCT(--ISERROR({area}))") != 0:
                raise AssertionError(f"Unexpected native Excel error on {name} {tab}.")
    return {
        "program": name,
        "runs": len(edits),
        "fault_cases": failures,
        "reference_steps": total_steps,
        "formulas": grid.count,
    }


def check_export(app, root):
    from sheetforge.v2.codec import load
    from sheetforge.v2.sheet import load_sheet

    batches = list(sample_values(seed=11003, count=32))
    details = []
    for name in ("balances", "guarded", "transpose", "histogram", "weighted"):
        values = [b[name] for b in batches]
        if name == "balances":
            values.extend(
                [dict(opening=x, delta=[1, 0, -1]) for x in (9999999, 2.25, None, True, "x", 5)]
            )
        if name == "guarded":
            values.extend([dict(x=-7, d=0), dict(x=7, d=-3), dict(x=9, d=2)])
        for kind, module in (
            ("python", compile_python((SAMPLES / f"{name}.py").read_text("utf-8"))),
            ("sheet", load_sheet(SAMPLES / f"{name}.sheet.json")),
            ("ir", load(SAMPLES / f"{name}.sfir")),
        ):
            edits = list(values)
            if name == "histogram" and kind != "sheet":
                edits.extend([dict(items=[0, x, 1, 2]) for x in (-1, 3, -4, 1)])
            details.append(_check_exported(app, root, name + "_" + kind, module, edits))
    for name, source, edits in [
        (
            "comparison_edges",
            """def f(x: int, y: int):
    return min(x, y), x >= y, x // y
""",
            [dict(x=x, y=y) for x, y in [(2, 7), (3, 3), (2, 0), (-5, 3), (1, 1)]],
        ),
        (
            "prefix",
            """def prefix(a: "Int[4]", n: int):
    assert 0 <= n <= len(a)
    s = 0
    for i in range(n):
        s += a[i]
    return s
""",
            [dict(a=[4, -3, 6, 8], n=n) for n in (4, 0, -1, 2, 5, 1, 9_999_999, 3)],
        ),
        (
            "enumerate",
            """def tally(a: "Int[4]"):
    result = 0
    for i, value in enumerate(a):
        result += i * value
    return result, sum(a, 1), min(a), max(a)
""",
            [dict(a=a) for a in ([1, 2, 3, 4], [-2, 3, 0, -3], [9_999_999, 1, -2, 0], [0] * 4)],
        ),
        (
            "matrix",
            """def f(x: int, y: int, v: int):
    a = [[1,2,3],[4,5,6]]
    a[y][x] += v
    return a, a[y][x]
""",
            [dict(x=x, y=y, v=80) for x in (0, 2, -1, 3) for y in (0, -1, 2)],
        ),
        (
            "bits",
            """def bits(x: int, n: int):
    return x << n, x >> n, x ^ 172, x & 15, x | 7
""",
            [dict(x=x, n=n) for x in (0, 7, 251, -1) for n in (0, 4, 22, 32)],
        ),
        (
            "guards",
            """def guards(x: int, y: int):
    if y == 0:
        return 7
    assert x >= 0
    return x // y + x % y
""",
            [dict(x=x, y=y) for x in (7, -5, 0, 9999999) for y in (0, 1, -5, 3)],
        ),
        (
            "literal_fault",
            """def branch(flag: bool):
    return 123 if flag else 1 // 0
""",
            [dict(flag=x) for x in (True, False, True)],
        ),
    ]:
        details.append(_check_exported(app, root, name, compile_python(source), edits))
    from .handoff_native import cases as handoff_cases

    for name, source, edits in handoff_cases():
        details.append(_check_exported(app, root, "handoff_" + name, compile_python(source), edits))
    for name, module, limit, edits in native_cases():
        details.append(_check_exported(app, root, name, module, edits, steps=limit))
    return {
        "workbooks": len(details),
        "runs": sum(x["runs"] for x in details),
        "fault_cases": sum(x["fault_cases"] for x in details),
        "reference_steps": sum(x["reference_steps"] for x in details),
        "files": details,
    }
