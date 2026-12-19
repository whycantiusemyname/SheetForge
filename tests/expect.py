"""Compare public observations, including the entire inactive tail."""

from collections import Counter

from sheetforge.grid import INITIAL, col
from sheetforge.runtime import calculate, run
from tests.python_trace import observations


def display(value):
    if type(value) is bool:
        return "TRUE" if value else "FALSE"
    return "" if value is None else value


def check(actual, expected, label):
    actual = "" if actual is None else actual
    if actual != expected or (type(actual) is bool) != (type(expected) is bool):
        raise AssertionError(f"{label} expected {expected!r}, received {actual!r}")


def check_details(grid, values, events, step, cells, label):
    """Check intermediate values, not only public variables after an action."""
    expected = []
    if step:
        event = events[step]
        program = grid.program
        node = program.nodes[event.node - 1]
        vectors = [values[p.name] for p in program.vectors]
        before = events[step - 1].slots
        temps = []

        def resolve(ref):
            if ref.kind == "literal":
                return ref.value
            values = before if ref.kind == "slot" else temps
            return values[ref.value - 1]

        for index, op in enumerate(node.ops, 1):
            args = tuple(map(resolve, op.args))
            fault = event.operation == index
            value = event.status if fault else calculate(op, args, vectors)
            operation = (op.code + " " + op.predicate).strip()
            expression = " ".join(op.span.excerpt(program.source).split())
            expected.append(
                (
                    operation,
                    expression,
                    display(args[0]),
                    display(args[1]) if len(args) > 1 else "",
                    display(value),
                )
            )
            if fault:
                break
            temps.append(value)
        else:
            action = node.action
            args = list(map(resolve, action.values)) if len(action.values) <= 2 else []
            args.extend(["", ""])
            value = event.result if action.kind == "RETURN" else f"Next N{event.next_node}"
            expected.append((action.kind, None, display(args[0]), display(args[1]), value))

    expected.extend([("",) * 5] * (grid.detail_rows - len(expected)))
    for i, (row, targets) in enumerate(zip(cells, expected, strict=True)):
        for column, (value, want) in enumerate(zip(row, targets, strict=True), 6):
            if want is not None:
                check(value, want, f"{label} step {step} Run!{col(column)}{grid.detail_first + i}")


def check_run(case, grid, values, summary, rows, hits, *, tag):
    events = run(case.program, values, case.steps)
    final = events[-1]
    counts = Counter(event.node for event in events)
    last_line = "" if not final.node else case.program.nodes[final.node - 1].span.line
    detail = final.field or ""
    if final.fault:
        fragment = " ".join(final.fault.excerpt(case.program.source).split())
        detail = f"L{final.fault.location(case.program.source)}  {fragment}"
    elif final.status == "STEP_LIMIT":
        detail = f"Pending N{final.next_node}"
    expected = [display(final.result), final.step, case.steps, "", last_line, final.status, detail]
    for c, (cell, target) in enumerate(zip(summary, expected, strict=True), 2):
        check(cell, target, f"{tag} Run!{col(c)}6")
    if len(rows) != case.steps + 1:
        raise AssertionError(f"{tag} missing rows, expected {case.steps + 1}, received {len(rows)}")
    for i, row in enumerate(rows):
        if i < len(events):
            event = events[i]
            node = case.program.nodes[event.node - 1] if event.node else None
            want = [
                i,
                display(event.node),
                node.span.line if node else "",
                node.action.kind if node else "INPUT",
                display(event.decision),
                *map(display, event.slots),
                display(event.next_node),
                event.status,
                display(event.result),
                detail if i == final.step else "",
            ]
        else:
            want = [""] * (grid.visible - 1)
        for c, (cell, target) in enumerate(zip(row, want, strict=True), 2):
            check(cell, target, f"{tag} Trace!{col(c)}{INITIAL + i} ({grid.headers[c - 1]})")
    for node, count in zip(case.program.nodes, hits, strict=True):
        check(count, counts[node.id], f"{tag} Source visits for N{node.id}")
    # Both consumers share the front end. Compare the cells directly to Python
    # as well, so a consistently wrong graph cannot pass by agreeing with itself.
    observed = observations(case.name, values, case.steps)
    if observed is not None:
        trace, status, result = observed
        for i, (line, slots) in enumerate(trace):
            label = f"{tag} CPython step {i}"
            check(rows[i][2], display(line), f"{label} source line")
            for k, value in enumerate(slots):
                check(rows[i][5 + k], display(value), f"{label} Trace!{col(7 + k)}{INITIAL + i}")
        check(summary[1], len(trace) - 1, f"{tag} CPython steps")
        check(summary[5], status, f"{tag} CPython status")
        check(summary[0], display(result), f"{tag} CPython answer")
    return final.step
