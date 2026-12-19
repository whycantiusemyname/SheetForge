"""Read formulas from one worksheet without opening Excel or trusting cached values."""

import posixpath
import zlib
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import BadZipFile, ZipFile

from ..ir import ForgeError
from .formulas import MAX_CELLS, a1, address

MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PACKAGE = "{http://schemas.openxmlformats.org/package/2006/relationships}"
MAX_PART = 4 * 1024 * 1024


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
    cells = {}
    seen = set()
    for cell in sheet.iter(MAIN + "c"):
        key = a1(*address(cell.get("r")))
        if key in seen or len(seen) >= MAX_CELLS:
            raise ForgeError("Duplicate cells or worksheet exceeds the import budget.")
        seen.add(key)
        f = cell.find(MAIN + "f")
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
        elif (
            kind == "n"
            and raw
            and len(raw) <= 9
            and raw.removeprefix("-").isascii()
            and raw.removeprefix("-").isdigit()
        ):
            cells[key] = int(raw)
        else:
            cells[key] = None
    return cells
