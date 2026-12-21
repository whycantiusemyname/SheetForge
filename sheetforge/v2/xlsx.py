"""Read formulas from one worksheet without opening Excel or trusting cached values."""

import posixpath
import re
import zlib
from datetime import date
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from ..ir import MAX_INT, ForgeError
from .formulas import MAX_CELLS, a1, address

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
STRICT_MAIN = "{http://purl.oclc.org/ooxml/spreadsheetml/main}"
STRICT_REL = "{http://purl.oclc.org/ooxml/officeDocument/relationships}"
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


def _day_number(raw, use_1904):
    """Only whole ISO dates have an unambiguous integer value here."""
    if not raw or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
        return None
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        return None
    if use_1904:
        return (day - date(1904, 1, 1)).days if day >= date(1904, 1, 1) else None
    if day < date(1900, 1, 1):
        return None
    # Excel reserves serial 60 for the fictitious 1900 leap day.
    return (day - date(1899, 12, 31)).days + (day >= date(1900, 3, 1))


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
    if b"\0" in data or re.search(rb"<!(?!--)", data):
        raise ForgeError("Use plain UTF-8 worksheet XML without document declarations.")
    return ET.fromstring(data.decode("utf-8-sig"))


def _visible_name(raw):
    # Excel escapes a literal _x0041_ as _x005f_x0041_. Decode exactly once.
    text = re.sub(r"_x([0-9a-fA-F]{4})_", lambda m: chr(int(m[1], 16)), raw)
    # Two escaped UTF-16 code units may encode one supplementary character.
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le")


def _sheet_path(archive, name):
    root = _xml(archive, "xl/workbook.xml")
    if root.tag == MAIN + "workbook":
        ns, rel = MAIN, REL
    elif root.tag == STRICT_MAIN + "workbook":
        ns, rel = STRICT_MAIN, STRICT_REL
    else:
        raise ForgeError("Unsupported workbook namespace.")
    for settings in root.findall(ns + "calcPr"):
        if settings.get("fullPrecision", "1").strip() not in ("1", "true"):
            raise ForgeError(
                "This workbook uses precision as displayed. Import requires full precision."
            )
    matches = [
        s for s in root.findall(f"{ns}sheets/{ns}sheet") if _visible_name(s.attrib["name"]) == name
    ]
    if len(matches) != 1:
        raise ForgeError(f"Expected exactly one worksheet named {name!r}.")
    key = matches[0].attrib[rel + "id"]
    rels = _xml(archive, "xl/_rels/workbook.xml.rels")
    links = [r for r in rels.findall(PACKAGE + "Relationship") if r.get("Id") == key]
    if len(links) != 1 or links[0].get("TargetMode", "Internal") != "Internal":
        raise ForgeError("Expected a single internal worksheet relationship.")
    link = links[0]
    if link.get("Type") != rel[1:-1] + "/worksheet":
        raise ForgeError("Expected an ordinary worksheet.")
    target = link.attrib["Target"]
    path = posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
    if not path.startswith("xl/worksheets/") or not path.endswith(".xml"):
        raise ForgeError("Unsupported worksheet part location.")
    props = root.find(ns + "workbookPr")
    epoch = props.get("date1904", "0").strip() if props is not None else "0"
    if epoch not in ("0", "false", "1", "true"):
        raise ForgeError("Unsupported workbook date system.")
    return path, ns, epoch in ("1", "true")


def _records(sheet, ns):
    for row in sheet.iter(ns + "row"):
        col = 0
        for cell in row.findall(ns + "c"):
            ref = cell.get("r")
            if ref is None:
                number = row.get("r", "")
                if not re.fullmatch(r"[1-9][0-9]{0,6}", number):
                    raise ForgeError("An implicit cell address needs an explicit row number.")
                ref = a1(int(number), col + 1)
            y, col = address(ref)
            yield a1(y, col), cell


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
            part, ns, use_1904 = _sheet_path(archive, name)
            sheet = _xml(archive, part)
            if sheet.tag != ns + "worksheet":
                raise ForgeError("Worksheet namespace does not match the workbook.")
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
    for settings in sheet.findall(ns + "sheetPr"):
        if settings.get("transitionEvaluation", "0").strip() not in ("0", "false"):
            raise ForgeError(
                "This sheet uses transition formula evaluation, which changes MOD. "
                "Choose a worksheet with standard Excel evaluation."
            )
    merges = sheet.findall(f"{ns}mergeCells/{ns}mergeCell")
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
    populated = 0
    ranges = []
    for key, cell in _records(sheet, ns):
        if key in seen:
            raise ForgeError(f"Duplicate worksheet cell {key}.")
        seen.add(key)
        f = cell.find(ns + "f")
        raw = cell.findtext(ns + "v")
        # Excel writes records for styled blanks. Check their addresses but
        # count only actual content, including any stored values at input cells.
        if f is None and raw is None and cell.find(ns + "is") is None:
            continue
        populated += 1
        if populated > MAX_CELLS:
            raise ForgeError(f"Worksheet exceeds {MAX_CELLS} populated cells.")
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
        if f is not None:
            # Never use <v> for a formula, including shared, spilled or array forms.
            cells[key] = "=" + f.text if f.get("t", "normal") == "normal" and f.text else None
        elif kind == "b" and raw in ("0", "1"):
            cells[key] = raw == "1"
        elif kind == "n":
            cells[key] = _integer(raw)
        elif kind == "d":
            cells[key] = _day_number(raw, use_1904)
        else:
            cells[key] = None
    if ranges:
        # Do this after scanning every anchor. XML order is not a dependency
        # order, and a declared input can be absent from the saved XML.
        for key in cells.keys() | inputs:
            row, col = address(key)
            if any(y <= row <= end_y and x <= col <= end_x for y, x, end_y, end_x in ranges):
                if key in inputs:
                    raise ForgeError(
                        f"Input {key} belongs to a formula range. Map an editable cell."
                    )
                cells[key] = None
    return cells
