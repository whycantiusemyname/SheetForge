"""Read formulas from one worksheet without opening Excel or trusting cached values."""

import posixpath
import re
import zlib
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from ..ir import MAX_INT, ForgeError
from .formulas import MAX_CELLS, a1, address

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAX_PART = 4 * 1024 * 1024
_NUMBER = re.compile(r"-?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[Ee][+-]?[0-9]{1,4})?")


def _integer(raw):
    # Check the exact decimal value before conversion. Float would round near
    # integers and int() alone would silently truncate fractions.
    if not raw or len(raw) > 64 or not _NUMBER.fullmatch(raw):
        return None
    value = Decimal(raw)
    if -MAX_INT <= value <= MAX_INT and value == value.to_integral_value():
        return int(value)
    return None


def _rectangle(ref):
    """Read bounds without allocating cells for potentially full-column ranges."""
    first, sep, last = ref.partition(":")
    y, x = address(first)
    end_y, end_x = address(last if sep else first)
    if end_y < y or end_x < x:
        raise ForgeError("Expected an ordered worksheet range.")
    return y, x, end_y, end_x


def _xml(archive, name):
    item = archive.getinfo(name)
    if item.file_size > MAX_PART or item.flag_bits & 1:
        raise ForgeError("Worksheet XML is encrypted or exceeds the import budget.")
    data = archive.read(item)
    if b"\0" in data or b"<!" in data:
        raise ForgeError("Use plain UTF-8 worksheet XML without document declarations.")
    return ET.fromstring(data.decode("utf-8-sig"))


def _sheet_path(archive, name):
    root = _xml(archive, "xl/workbook.xml")
    for settings in root.findall(MAIN + "calcPr"):
        if settings.get("fullPrecision", "1").strip() not in ("1", "true"):
            raise ForgeError(
                "This workbook uses precision as displayed. Import requires full precision."
            )
    matches = [s for s in root.findall(f"{MAIN}sheets/{MAIN}sheet") if s.get("name") == name]
    if len(matches) != 1:
        raise ForgeError(f"Expected exactly one worksheet named {name!r}.")
    key = matches[0].attrib[REL + "id"]
    rels = _xml(archive, "xl/_rels/workbook.xml.rels")
    links = [r for r in rels.findall(PACKAGE + "Relationship") if r.get("Id") == key]
    if len(links) != 1 or links[0].get("TargetMode", "Internal") != "Internal":
        raise ForgeError("Expected a single internal worksheet relationship.")
    link = links[0]
    if not link.get("Type", "").endswith("/worksheet"):
        raise ForgeError("Expected an ordinary worksheet.")
    target = link.attrib["Target"]
    path = posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
    if not path.startswith("xl/worksheets/") or not path.endswith(".xml"):
        raise ForgeError("Unsupported worksheet part location.")
    return path


def read_cells(path: Path, name: str, inputs: set[str]):
    """Collect a small worksheet. Unsupported cells are rejected only if referenced."""
    if (
        not path.is_file()
        or path.suffix.lower() != ".xlsx"
        or path.stat().st_size > 32 * 1024 * 1024
    ):
        raise ForgeError("Choose a regular .xlsx file no larger than 32 MiB.")
    try:
        with ZipFile(path) as archive:
            parts = archive.namelist()
            if len(parts) > 1024 or len(set(parts)) != len(parts):
                raise ForgeError("Too many archive parts or duplicate part names.")
            sheet = _xml(archive, _sheet_path(archive, name))
    except (
        BadZipFile,
        zlib.error,
        KeyError,
        ET.ParseError,
        UnicodeError,
        NotImplementedError,
        RuntimeError,
        LookupError,
        EOFError,
    ) as exc:
        raise ForgeError("Invalid or unsupported worksheet XML package.") from exc
    for settings in sheet.findall(MAIN + "sheetPr"):
        if settings.get("transitionEvaluation", "0").strip() not in ("0", "false"):
            raise ForgeError(
                "This sheet uses transition formula evaluation, which changes MOD. "
                "Choose a worksheet with standard Excel evaluation."
            )
    merges = sheet.findall(f"{MAIN}mergeCells/{MAIN}mergeCell")
    if len(merges) > MAX_CELLS:
        raise ForgeError("Too many merged ranges for the worksheet import budget.")
    if merges:
        bounds = [_rectangle(m.get("ref", "")) for m in merges]
        for key in inputs:
            row, col = address(key)
            for y, x, end_y, end_x in bounds:
                if y <= row <= end_y and x <= col <= end_x and (row, col) != (y, x):
                    raise ForgeError(f"Input {key} is merged. Map its top-left cell {a1(y, x)}.")
    cells = {}
    seen = set()
    ranges = []
    for cell in sheet.iter(MAIN + "c"):
        key = a1(*address(cell.get("r")))
        if key in seen or len(seen) >= MAX_CELLS:
            raise ForgeError("Duplicate cells or worksheet exceeds the import budget.")
        seen.add(key)
        f = cell.find(MAIN + "f")
        if f is not None and f.get("t") in ("array", "dataTable") and "ref" in f.attrib:
            # Array/spill and data table members may have no formula of their own.
            # Shared formulas have explicit followers and can skip independent cells.
            # Keep rectangles compact even when a ref spans a complete column.
            ranges.append(_rectangle(f.attrib["ref"]))
        if key in inputs:
            if f is not None:
                raise ForgeError(f"Input {key} contains a formula. Map an editable cell.")
            continue
        kind = cell.get("t", "n")
        raw = cell.findtext(MAIN + "v")
        if f is not None:
            # Never use <v> for a formula, including shared, spilled or array forms.
            cells[key] = "=" + f.text if f.get("t", "normal") == "normal" and f.text else None
        elif kind == "b" and raw in ("0", "1"):
            cells[key] = raw == "1"
        elif kind == "n":
            cells[key] = _integer(raw)
        else:
            cells[key] = None
    if ranges:
        # Do this after scanning every anchor. XML order is not a dependency
        # order, and a declared input can be absent from the saved XML.
        for key in seen | inputs:
            row, col = address(key)
            if any(y <= row <= end_y and x <= col <= end_x for y, x, end_y, end_x in ranges):
                if key in inputs:
                    raise ForgeError(
                        f"Input {key} belongs to a formula range. Map an editable cell."
                    )
                cells[key] = None
    return cells
