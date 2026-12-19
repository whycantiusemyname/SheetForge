from pathlib import Path

from sheetforge.frontend import compile_source
from sheetforge.inputs import parse_inputs

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
DEMO = EXAMPLES.parent / "outputs" / "winter26-precision" / "SheetForge.xlsx"


def example(name):
    source = (EXAMPLES / f"{name}.py").read_text(encoding="utf-8")
    values = parse_inputs((EXAMPLES / f"{name}.json").read_text(encoding="utf-8"))
    return compile_source(source, values), values
