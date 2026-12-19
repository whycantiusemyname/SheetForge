"""Independent line-and-locals oracle for the three trusted, terminating fixtures.

A Python line event fires *before* executing the line. Pair it with the next
snapshot (or the return event) to see the state *after* the workbook action.
These particular source files have exactly one action per executable line.
The callback never runs user text or the deliberately stalled search.
"""

import sys

from examples.divide import divide
from examples.gcd import gcd
from examples.lower_bound import lower_bound

_EUCLID = gcd, ("a", "b")
_SEARCH = lower_bound, ("target", "left", "right", "middle")
_TRUSTED = {
    "gcd": _EUCLID,
    "gcd_exact": _EUCLID,
    "gcd_limit": _EUCLID,
    "lower_bound": _SEARCH,
    "search_exact": _SEARCH,
    "search_limit": _SEARCH,
    "guard": (divide, ("x", "y", "enabled")),
}


def observations(name, inputs, budget):
    """Return (line, values after the action) rows and the terminal outcome."""
    if name not in _TRUSTED:
        return None
    # Invalid spreadsheet edits have no corresponding typed Python invocation.
    for value in inputs.values():
        items = value if isinstance(value, list) else [value]
        if any(type(x) is not int or abs(x) > 9_999_999 for x in items):
            return None

    function, slots = _TRUSTED[name]
    lines = [None]
    states = []

    def trace(frame, event, arg):
        if frame.f_code is not function.__code__:
            return None
        if event in ("line", "return"):
            local = frame.f_locals
            states.append(tuple(local.get(slot) for slot in slots))
            if event == "line":
                lines.append(frame.f_lineno)
        return trace

    previous = sys.gettrace()
    try:
        sys.settrace(trace)
        result, status = function(**inputs), "RETURNED"
    except ZeroDivisionError:
        result, status = None, "ZERO_DIVISION"
    finally:
        sys.settrace(previous)
    rows = list(zip(lines, states, strict=True))
    if len(rows) > budget + 1:
        return rows[: budget + 1], "STEP_LIMIT", None
    return rows, status, result
