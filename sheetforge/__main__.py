"""Command line interface. A trace is optional and cannot steer compilation."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .display import disassemble
from .inputs import read_text
from .ir import DEFAULT_STEPS, ForgeError, check_budget
from .runtime import run
from .worker import compile_text


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="sheetforge",
        description="Compile one Python function into an editable, macro-free Excel workbook.",
        epilog="Example: python -m sheetforge examples/lower_bound.py -o search.xlsx",
        allow_abbrev=False,
    )
    parser.add_argument("source", type=Path, help="UTF-8 Python file")
    parser.add_argument(
        "-i", "--inputs", type=Path, help="JSON object (defaults to the sibling .json)"
    )
    parser.add_argument(
        "-o", "--output", type=Path, help="New .xlsx path. Existing files are preserved."
    )
    parser.add_argument(
        "--steps",
        type=int,
        default=DEFAULT_STEPS,
        help=f"Maximum executed actions (default {DEFAULT_STEPS})",
    )
    parser.add_argument("--ir", action="store_true", help="Print the compiled nodes")
    parser.add_argument(
        "--inspect-step",
        type=int,
        metavar="N",
        help="Preselect a trace step on Run (blank follows the final step)",
    )
    parser.add_argument("--trace", action="store_true", help="Print reference events as JSON lines")
    args = parser.parse_args(argv)
    if not (args.output or args.ir or args.trace):
        parser.error("Choose -o FILE.xlsx, --ir, --trace or a combination.")
    if args.inspect_step is not None and not args.output:
        parser.error("--inspect-step requires an output workbook.")
    try:
        check_budget(args.steps)
        if not args.source.name:
            raise ForgeError("Choose a source file, not a directory.")
        inputs = args.inputs if args.inputs is not None else args.source.with_suffix(".json")
        program, values = compile_text(read_text(args.source), read_text(inputs))
        if args.output:
            try:
                from .export import export
            except ModuleNotFoundError as exc:
                if exc.name == "xlsxwriter":
                    raise ForgeError(
                        "Install the writer with python -m pip install -r requirements.txt."
                    ) from exc
                raise
            grid = export(program, values, args.output, args.steps, inspect_step=args.inspect_step)
            print(
                f"Wrote {args.output}  ({len(program.nodes)} nodes, {args.steps} steps, "
                f"{grid.count} formulas). Open Run and edit the blue inputs.",
                file=sys.stderr,
            )
        if args.ir:
            print(disassemble(program))
        if args.trace:
            for event in run(program, values, args.steps):
                record = asdict(event)
                record["slots"] = {
                    slot.name: value for slot, value in zip(program.slots, event.slots, strict=True)
                }
                record["line"] = (
                    None if event.node is None else program.nodes[event.node - 1].span.line
                )
                if event.fault is not None:
                    record["location"] = event.fault.location(program.source)
                    record["expression"] = event.fault.excerpt(program.source)
                print(json.dumps(record, ensure_ascii=True))
        return 0
    except (ForgeError, OSError, UnicodeError) as exc:
        print(f"sheetforge: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
