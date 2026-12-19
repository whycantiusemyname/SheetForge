"""Separate shapes fixed by compilation from the values editable in a run."""

import json
from pathlib import Path

from .ir import MAX_BYTES, MAX_INT, MAX_VECTOR, ForgeError, Parameter, integer


def read_text(path: Path) -> str:
    if not path.is_file():
        raise ForgeError(f"Expected a regular input file at {path}.")
    with path.open("rb") as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ForgeError(f"{path.name} exceeds {MAX_BYTES} bytes. Reduce the input.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ForgeError(f"{path.name} must use UTF-8. Invalid byte at {exc.start}.") from exc


def parse_inputs(text: str) -> dict:
    def unique(pairs):
        result = {}
        for name, value in pairs:
            if name in result:
                raise ForgeError(f"Duplicate input {name!r}. Provide each parameter once.")
            result[name] = value
        return result

    def invalid(token):
        raise ForgeError(f"Expected an integer, got {token[:32]!r}.")

    if len(text.encode("utf-8")) > MAX_BYTES:
        raise ForgeError(f"JSON exceeds {MAX_BYTES} bytes.")
    try:
        values = json.loads(
            text, object_pairs_hook=unique, parse_float=invalid, parse_constant=invalid
        )
    except ForgeError:
        raise
    except (ValueError, RecursionError) as exc:
        raise ForgeError(
            "Malformed JSON. Use one flat object of integers or integer arrays."
        ) from exc
    if type(values) is not dict:
        raise ForgeError("Supply a JSON object keyed by parameter name.")
    return values


def bad_field(params: tuple[Parameter, ...], values: dict) -> str | None:
    """Find the first bad field in declaration order, including a vector index."""
    if type(values) is not dict:
        return "inputs"
    for param in params:
        name = param.name
        value = values.get(name)
        if param.length:
            if type(value) is not list or len(value) != param.length:
                return name
            for i, item in enumerate(value):
                if not integer(item):
                    return f"{name}[{i}]"
        elif not integer(value):
            return name
    extra = values.keys() - {p.name for p in params}
    if extra:
        return f"unexpected key {min(map(ascii, extra))}"
    return None


def infer(names: list[str], values: dict) -> tuple[Parameter, ...]:
    if type(values) is not dict:
        raise ForgeError("Expected one JSON object keyed by parameter name.")
    params = []
    for name in names:
        if name not in values:
            raise ForgeError(f"Missing input {name!r}. Supply a value for each parameter.")
        item = values[name]
        length = 0
        if type(item) is list:
            length = len(item)
            if not 1 <= length <= MAX_VECTOR:
                raise ForgeError(f"{name} needs between 1 and {MAX_VECTOR} elements.")
        params.append(Parameter(name, length))
    result = tuple(params)
    bad = bad_field(result, values)
    if bad is not None:
        raise ForgeError(
            f"Invalid input {bad}. Supply only declared fields with integers "
            f"between {-MAX_INT} and {MAX_INT}."
        )
    return result
