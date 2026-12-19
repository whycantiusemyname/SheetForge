"""Native v2 checks in the isolated Excel instance owned by the test runner."""

import json

from sheetforge.v2 import Machine, compile_python, compile_sheet
from sheetforge.v2.formulas import area

from .test_v2_sheet import SAMPLES, sample_values


def _matrix(value):
    if not isinstance(value, list):
        return value
    if isinstance(value[0], list):
        return tuple(map(tuple, value))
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
