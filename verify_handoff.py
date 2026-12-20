# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["XlsxWriter==3.2.9","pywin32==311","pymupdf==1.27.2.2","zxing-cpp==3.1.1"]
# ///
"""Verify browser-downloaded workbooks in a separate hidden Excel, with Studio stopped."""

import argparse
import hashlib
import json
import socket
from pathlib import Path
from time import perf_counter

import pymupdf
import zxingcpp

from sheetforge.v2 import compile_python
from sheetforge.v2.book import export
from tests.excel import isolated_excel, open_book

ROOT = Path(__file__).resolve().parent


def require(condition, detail):
    if not condition:
        raise AssertionError(detail)


def verify(ui_dir, output, studio_port=None):
    output.mkdir(parents=True, exist_ok=False)
    if studio_port:
        with socket.socket() as sock:
            sock.settimeout(1)
            require(
                sock.connect_ex(("127.0.0.1", studio_port)) != 0,
                "Stop Studio before the offline test.",
            )
    started = perf_counter()
    report = {"studio_stopped": bool(studio_port), "workbooks": {}}
    with isolated_excel() as app:
        report["engine"] = f"{app.Name} {app.Version} build {int(app.Build)}"
        for name, strict in [("studio-total-ge.xlsx", False), ("studio-total-gt.xlsx", True)]:
            path = ui_dir / name
            with open_book(app, path) as book:
                page = book.Worksheets("Run")
                observations = []
                for threshold, expected in [
                    (10, 32),
                    (20, 0 if strict else 20),
                    (21, 0),
                    (None, ""),
                    (10, 32),
                ]:
                    if threshold is None:
                        page.Range("C13").ClearContents()
                    else:
                        page.Range("C13").Value2 = threshold
                    status = page.Range("C4").Value2
                    actual = page.Range("C17").Value2
                    require(
                        status == ("INPUT_ERROR" if threshold is None else "RETURNED"),
                        (name, threshold, status),
                    )
                    require(actual == expected, (name, threshold, actual, expected))
                    observations.append(
                        {"threshold": threshold, "status": status, "amount": actual}
                    )
            report["workbooks"][name] = {
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "edits": observations,
            }
        path = ui_dir / "studio-qr-A.xlsx"
        with open_book(app, path) as book:
            page = book.Worksheets("Run")
            require(page.Range("C8").Value2 == "A", "The downloaded QR must contain UI input A.")
            observations = []
            for i, (message, expected_mask) in enumerate([("A", 0), ("SheetForge", 1)]):
                page.Range("C8").Value2 = message
                require(page.Range("C4").Value2 == "RETURNED", message)
                require(page.Range("C14").Value2 == expected_mask, message)
                pdf = output / f"ui-qr-{i}.pdf"
                page.ExportAsFixedFormat(0, str(pdf.resolve()))
                with pymupdf.open(pdf) as document:
                    gray = document[0].get_pixmap(dpi=144, colorspace=pymupdf.csGRAY)
                    hit = zxingcpp.read_barcode(
                        memoryview(gray.samples).cast("B", (gray.height, gray.width))
                    )
                    require(
                        hit is not None and hit.bytes == message.encode(),
                        "Independent QR decoding failed.",
                    )
                observations.append(
                    {"message": message, "mask": expected_mask, "decoded": hit.bytes.decode()}
                )
            page.Range("C8").Value2 = "A" * 18
            require(page.Range("C4").Value2 == "INPUT_ERROR", "QR length guard")
            require(
                all(v == "" for row in page.Range("H6:AB26").Value2 for v in row), "QR stale grid"
            )
            page.Range("C8").Value2 = "SheetForge"
            require(
                page.Range("C4").Value2 == "RETURNED" and page.Range("C14").Value2 == 1,
                "QR recovery",
            )
        report["workbooks"][path.name] = {
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "decoded": observations,
            "invalid_and_recovery": True,
        }
        for steps in (1100, 1060):
            base = ROOT / "examples/v2/routes"
            module = compile_python(base.with_suffix(".py").read_text("utf-8"))
            path = output / f"routes-{steps}.xlsx"
            export(module, json.loads(base.with_suffix(".json").read_text()), path, steps=steps)
            with open_book(app, path) as book:
                page = book.Worksheets("Run")
                if steps == 1100:
                    require(page.Range("C36").Value2 == 6, "Default route")
                    page.Range("N8").Value2 = 1
                    require(page.Range("C36").Value2 == 1, "Edited route")
                else:
                    require(page.Range("C4").Value2 == "STEP_LIMIT", "Route budget")
                    require(
                        all(v[0] == "" for v in page.Range("C25:C36").Value2), "Route stale output"
                    )
                    page.Range("C21").Value2 = 11
                    require(
                        page.Range("C4").Value2 == "RETURNED" and page.Range("C36").Value2 == 0,
                        "Route budget recovery",
                    )
            report["workbooks"][path.name] = {"passed": True}
        module = compile_python('def identity(s:"Text<128>"):\n return s')
        path = output / "text-128.xlsx"
        grid = export(module, {"s": "a"}, path)
        observations = []
        with open_book(app, path) as book:
            page = book.Worksheets("Run")
            for value, expected in [
                ("", "RETURNED"),
                ("A", "RETURNED"),
                ("x" * 40, "RETURNED"),
                ("x" * 41, "RETURNED"),
                ("x" * 128, "RETURNED"),
                ("x" * 129, "INPUT_ERROR"),
                ("=1+1", "RETURNED"),
                ('"', "RETURNED"),
                ("'", "RETURNED"),
                ("001", "RETURNED"),
                ("中文", "INPUT_ERROR"),
                ("a", "RETURNED"),
            ]:
                page.Range("C8").Value2 = "'" + value if value.startswith("'") else value
                status = page.Range("C4").Value2
                actual = page.Range(grid.outputs[0].cells()[0]).Value2
                require(status == expected, (value, status))
                require(actual == (value if expected == "RETURNED" else ""), (value, actual))
                require(not page.Range("C8").HasFormula, "Literal input became a formula")
                observations.append({"length": len(value), "status": status})
        report["workbooks"][path.name] = {"edits": observations}
    report["elapsed_s"] = round(perf_counter() - started, 2)
    (output / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return report


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ui-dir", type=Path, required=True)
    cli.add_argument("--output", type=Path, required=True, help="A new local report directory")
    cli.add_argument("--studio-port", type=int)
    args = cli.parse_args()
    print(
        json.dumps(verify(args.ui_dir, args.output, args.studio_port), indent=2, ensure_ascii=False)
    )
