"""Structured diagnostics shared by the CLI and local studio."""

import re
from collections import defaultdict

from .layout import BudgetExceeded, Unsupported


def cost(grid):
    origins = defaultdict(lambda: [0, 0])
    for row in grid.rows:
        item = origins[row.origin or "generated"]
        item[0] += 1
        item[1] += bool(row.value) + bool(row.status)
    helpers = sum(v[1] for v in origins.values())
    bitmap = 1 + grid.bitmap.port.type.size + len(grid.readouts) if grid.bitmap else 0
    return {
        "formulas": grid.count,
        "helper_rows": len(grid.rows),
        "helper_formulas": helpers,
        "result_formulas": grid.count - helpers - bitmap,
        "bitmap_formulas": bitmap,
        "expanded_visits": grid.visits,
        "planning_work": grid.work,
        "budget": grid.steps,
        "hotspots": [
            {"origin": origin, "rows": counts[0], "formulas": counts[1]}
            for origin, counts in sorted(origins.items(), key=lambda p: (-p[1][0], p[0]))[:3]
        ],
    }


def diagnostic(exc):
    message = str(exc)
    location = re.search(r"Python (\d+):(\d+)", message)
    kind = (
        "LAYOUT_BUDGET"
        if isinstance(exc, BudgetExceeded)
        else ("UNSUPPORTED" if isinstance(exc, Unsupported) else "COMPILE_ERROR")
    )
    hint = "Check the highlighted source or input field against the supported typed subset."
    if "--steps" in message:
        hint = "Set an explicit block-visit budget in Advanced (1–4096); then try again."
    elif isinstance(exc, BudgetExceeded):
        hint = "Reduce array dimensions, loop expansion or the visit budget. Output is never truncated."
    return {
        "kind": kind,
        "message": message,
        "line": int(location[1]) if location else None,
        "column": int(location[2]) if location else None,
        "hint": hint,
    }
