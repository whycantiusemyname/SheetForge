"""Publish a fully audited workbook without clobbering an existing file."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .audit import audit_xlsx, validate_layout
from .grid import Grid, plan
from .inputs import bad_field
from .ir import DEFAULT_STEPS, ForgeError, Program
from .views import write_book


def export(program: Program, values: dict, destination: Path, steps: int = DEFAULT_STEPS) -> Grid:
    grid = plan(program, steps)
    invalid = bad_field(program.params, values)
    if invalid is not None:
        raise ForgeError(f"Input {invalid} does not match the compiled schema.")
    validate_layout(grid)
    destination = Path(destination)
    if destination.suffix.lower() != ".xlsx":
        raise ForgeError("Choose an output path ending in .xlsx.")
    if destination.exists() or destination.is_symlink():
        raise ForgeError(f"{destination} already exists. Choose a new output name.")
    if not destination.parent.is_dir():
        raise ForgeError(f"Create the output directory {destination.parent} first.")

    with NamedTemporaryFile(
        prefix=".sheetforge-", suffix=".tmp", dir=destination.parent, delete=False
    ) as temp:
        sibling = Path(temp.name)
    try:
        write_book(sibling, grid, values)
        audit_xlsx(sibling, grid)
        # Both operations fail if another process has won the race to this name.
        if os.name == "nt":
            os.rename(sibling, destination)
        else:
            os.link(sibling, destination)
    except FileExistsError as exc:
        raise ForgeError(f"{destination} already exists. Choose a new output name.") from exc
    finally:
        sibling.unlink(missing_ok=True)
    return grid
