"""Read, inspect, and run v2 IR. Never execute supplied Python text."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from ..inputs import read_text
from ..ir import ForgeError
from ..worker import compile_text
from .codec import dumps, load, load_json
from .diagnostics import cost
from .layout import MAX_EXCEL_STEPS, MAX_HELPER_ROWS, MAX_ROWS, BudgetExceeded, Unsupported
from .legacy import lift
from .plan import plan
from .python import compile_python
from .runtime import DEFAULT_STEPS, DEFAULT_WORK, Machine
from .sheet import load_sheet
from .types import external


def report(result):
    history = []
    for e in result.events:
        history.append(
            {
                "step": e.step,
                "function": e.function,
                "block": e.block,
                "depth": e.depth,
                "origin": e.origin,
                "incoming": list(map(external, e.incoming)),
                "status": e.status,
                "next": e.next_block,
                "passed": list(map(external, e.passed)),
                "decision": e.decision,
            }
        )
    return {
        "status": result.status,
        "outputs": result.outputs,
        "steps": result.steps,
        "work": result.work,
        "fault": asdict(result.fault) if result.fault else None,
        "events": history,
        "trace_truncated": result.trace_truncated,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="sheetforge.v2",
        allow_abbrev=False,
        description="Inspect a .sfir program or run it against typed JSON values.",
    )
    parser.add_argument(
        "source",
        type=Path,
        help="A .sfir module, typed .py file, .sheet.json map, or v1 source with --legacy",
    )
    parser.add_argument(
        "-i", "--inputs", type=Path, help="JSON data, default is the sibling .json file"
    )
    parser.add_argument(
        "--legacy", action="store_true", help="Lower through the v1 Python front end"
    )
    parser.add_argument(
        "--workbook",
        type=Path,
        help="Read formulas for a .sheet.json map from this .xlsx instead of inline cells",
    )
    mode = parser.add_mutually_exclusive_group()
    parser.add_argument(
        "--bitmap", metavar="RESULT", help="Display a matrix as black and white cells"
    )
    mode.add_argument(
        "--plan", action="store_true", help="Check the static Excel layout and print its cost"
    )
    mode.add_argument("-o", "--output", type=Path, help="Write a new native .xlsx workbook")
    mode.add_argument("--ir", action="store_true", help="Print canonical v2 text without running")
    mode.add_argument("--check", action="store_true", help="Verify the program without running")
    parser.add_argument(
        "--steps",
        type=int,
        help=f"Total block visits including calls. For Excel, opt into bounded execution (1–{MAX_EXCEL_STEPS}).",
    )
    parser.add_argument(
        "--work", type=int, help="Separate work budget for reference execution only"
    )
    parser.add_argument("--trace", type=int, default=0, help="Maximum recorded block visits")
    parser.add_argument(
        "--max-rows",
        type=int,
        help=f"Excel helper row limit (1–{MAX_HELPER_ROWS}, default {MAX_ROWS})",
    )
    args = parser.parse_args(argv)
    if args.trace and (args.ir or args.check or args.plan or args.output):
        parser.error("--trace needs execution")
    if args.bitmap is not None and not (args.output or args.plan):
        parser.error("--bitmap requires --plan or --output")
    if args.max_rows is not None and not (args.output or args.plan):
        parser.error("--max-rows requires --plan or --output")
    if args.work is not None and (args.output or args.plan or args.check or args.ir):
        parser.error("--work needs reference execution")
    if args.steps is not None and (args.check or args.ir):
        parser.error("--steps requires execution, --plan or --output")
    is_sheet = args.source.name.lower().endswith(".sheet.json")
    if args.workbook and (not is_sheet or args.legacy):
        parser.error("--workbook requires a .sheet.json region map")
    try:
        if not args.source.is_file():
            raise ForgeError("Choose a regular source file.")
        default = args.source.with_suffix("") if is_sheet else args.source
        path = args.inputs or default.with_suffix(".json")
        values = None
        if args.legacy:
            graph, values = compile_text(read_text(args.source), read_text(path))
            mod = lift(graph)
        elif args.source.suffix.lower() == ".py":
            mod = compile_python(read_text(args.source))
        elif is_sheet:
            mod = load_sheet(args.source, args.workbook)
        else:
            mod = load(args.source)
        if args.ir:
            print(dumps(mod), end="")
            return 0
        if args.check:
            print(
                f"Valid v2 module {mod.entry} with {len(mod.functions)} function(s), "
                f"{sum(len(f.blocks) for f in mod.functions)} block(s)."
            )
            return 0
        if args.plan:
            grid = plan(mod, bitmap=args.bitmap, steps=args.steps, max_rows=args.max_rows)
            target = "static Excel" if grid.steps is None else f"bounded Excel ({grid.steps} steps)"
            print(
                f"{grid.name} fits {target} with {grid.count} formulas, "
                f"{len(grid.rows)} calculation rows, {grid.visits} expanded block visits."
            )
            for item in cost(grid)["hotspots"]:
                print(f"  {item['origin']}: {item['rows']} rows, {item['formulas']} formulas")
            return 0
        if values is None:
            values = load_json(path)
        if args.output:
            try:
                from .book import export
            except ModuleNotFoundError as exc:
                if exc.name != "xlsxwriter":
                    raise
                raise ForgeError("Install the pinned XlsxWriter package for .xlsx output.") from exc
            grid = export(
                mod,
                values,
                args.output,
                bitmap=args.bitmap,
                steps=args.steps,
                max_rows=args.max_rows,
            )
            print(f"Created {args.output} with {grid.count} formulas.")
            return 0
        result = Machine(mod).run(
            values,
            steps=DEFAULT_STEPS if args.steps is None else args.steps,
            work=DEFAULT_WORK if args.work is None else args.work,
            trace=args.trace,
        )
        print(json.dumps(report(result), ensure_ascii=True, indent=2))
        return 0 if result.status == "RETURNED" else 1
    except (Unsupported, BudgetExceeded) as exc:
        reason = "UNSUPPORTED" if isinstance(exc, Unsupported) else "LAYOUT_BUDGET"
        print(f"sheetforge.v2: {reason} {exc}", file=sys.stderr)
        return 2
    except (ForgeError, OSError, UnicodeError) as exc:
        print(f"sheetforge.v2: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    # A redirected legacy console may not encode the path of an already
    # published workbook. Keep diagnostics printable and canonical IR lossless.
    sys.stdout.reconfigure(
        encoding="utf-8" if "--ir" in sys.argv else None, errors="backslashreplace"
    )
    raise SystemExit(main())
