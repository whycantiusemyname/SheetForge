"""Publish a fully audited workbook without clobbering an existing file."""

import os
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile

from .audit import audit_xlsx, validate_layout
from .grid import Grid, plan
from .inputs import bad_field
from .ir import DEFAULT_STEPS, ForgeError, Program
from .views import write_book


def export(
    program: Program,
    values: dict,
    destination: Path,
    steps: int = DEFAULT_STEPS,
    *,
    inspect_step: int | None = None,
) -> Grid:
    grid = plan(program, steps)
    if inspect_step is not None and (
        type(inspect_step) is not int or not 0 <= inspect_step <= steps
    ):
        raise ForgeError(f"Choose an inspection step between 0 and {steps}.")
    invalid = bad_field(program.params, values)
    if invalid is not None:
        raise ForgeError(f"Input {invalid} does not match the compiled schema.")
    validate_layout(grid)
    with publish_new(destination) as sibling:
        write_book(sibling, grid, values, inspect_step=inspect_step)
        audit_xlsx(sibling, grid)
    return grid


@contextmanager
def publish_new(destination: Path):
    """Publish only after the writer and audit both finish successfully."""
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
        yield sibling
        # Both operations fail if another process has won the race to this name.
        if os.name == "nt":
            os.rename(sibling, destination)
        else:
            os.link(sibling, destination)
    except FileExistsError as exc:
        raise ForgeError(f"{destination} already exists. Choose a new output name.") from exc
    finally:
        sibling.unlink(missing_ok=True)
