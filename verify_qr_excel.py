# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["XlsxWriter==3.2.9","pywin32==311","pymupdf==1.27.2.2","zxing-cpp==3.1.1"]
# ///
"""Optional Windows test. Decode the entire page printed by Excel, without cropping."""

import argparse
import hashlib
import json
import sys
from collections import Counter
from importlib.metadata import version
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import pymupdf
import zxingcpp

from examples.v2.qr_v3 import qr_v3
from tests.excel import isolated_excel, open_book
from verify_qr import ROOT, SEED, WEBSITE, sample_set

BOOK = ROOT / "outputs/winter26-precision/SheetForge-QR.xlsx"


def require(ok, msg):
    if not ok:
        raise AssertionError(msg)


def decode_page(page, pdf):
    page.ExportAsFixedFormat(0, str(pdf))
    with pymupdf.open(pdf) as document:
        require(len(document) == 1, "Unexpected print area.")
        gray = document[0].get_pixmap(dpi=144, colorspace=pymupdf.csGRAY)
        raster = memoryview(gray.samples).cast("B", (gray.height, gray.width))
        hit = zxingcpp.read_barcode(raster)
        require(hit is not None, "No QR code found on the full Excel page.")
    pdf.unlink()
    return hit.bytes


def check(count):
    digest = hashlib.sha256()
    masks = Counter()
    edit_ms = []
    with (
        TemporaryDirectory(prefix="sheetforge-check-", dir=ROOT) as folder,
        isolated_excel() as app,
        open_book(app, BOOK) as book,
    ):
        page, details = book.Worksheets("Run"), book.Worksheets("Details")
        engine = f"{app.Name} {app.Version} build {int(app.Build)}"
        require(page.Range("C4").Value2 == "RETURNED", "The default workbook did not calculate.")
        app.CalculateFullRebuild()
        # Scan the untouched demo before replacing the input with the seeded corpus.
        links = [WEBSITE, WEBSITE + "brief/"]
        for i, link in enumerate(links):
            if i:
                page.Range("C8").Value2 = link
            require(page.Range("C8").Value2 == link, "Unexpected website in C8.")
            decoded = decode_page(page, Path(folder) / f"site-{i}.pdf")
            require(decoded == link.encode("ascii"), "Website did not survive page decoding.")
        for index, message in enumerate(sample_set(count), 1):
            start = perf_counter()
            # Excel consumes a leading apostrophe as its text-entry prefix.
            # Escape that prefix only, then compare the actual stored string.
            page.Range("C8").Value2 = "'" + message if message.startswith("'") else message
            status = page.Range("C4").Value2
            edit_ms.append((perf_counter() - start) * 1000)
            require(page.Range("C8").Value2 == message, f"Input changed at {index}")
            require(status == "RETURNED", (index, status))
            matrix = [list(map(int, row)) for row in page.Range("H6:AJ34").Value2]
            mask = int(page.Range("C14").Value2)
            scores = [row[0] for row in details.Range("C44:C51").Value2]
            words = [row[0] for row in details.Range("C53:C122").Value2]
            require(
                (matrix, mask, scores, words) == qr_v3(message), f"Calculation mismatch at {index}"
            )
            payload = message.encode("ascii")
            pdf = Path(folder) / f"page-{index}.pdf"
            require(decode_page(page, pdf) == payload, f"Decode mismatch at {index}")
            masks[mask] += 1
            digest.update(payload + b"\0" + bytes([mask]) + bytes(sum(matrix, [])))
            if index % 50 == 0:
                print(f"Checked {index} full Excel pages", file=sys.stderr, flush=True)
        for invalid, expected in [
            ("A" * 54, "INPUT_ERROR"),
            ("汉字", "INPUT_ERROR"),
            ("", "ASSERTION_FAILED"),
        ]:
            page.Range("C8").Value2 = invalid
            require(page.Range("C4").Value2 == expected, f"Missing input guard for {invalid!r}")
            require(
                all(c == "" for row in page.Range("H6:AJ34").Value2 for c in row),
                "The previous image remained after an error.",
            )
        page.Range("C8").Value2 = WEBSITE
        require(
            page.Range("C4").Value2 == "RETURNED" and page.Range("C14").Value2 == 2,
            "The worksheet did not recover.",
        )
        require(
            decode_page(page, Path(folder) / "recovered.pdf") == WEBSITE.encode("ascii"),
            "Recovered page did not decode to the event.",
        )
    results = digest.hexdigest()
    if count == 1:
        reference = json.loads((ROOT / "docs/qr-v3-verification.json").read_text("utf-8"))
        require(results == reference["results_sha256"], "Mismatch with independent IR test corpus")
    return {
        "engine": engine,
        "xlsx_sha256": hashlib.sha256(BOOK.read_bytes()).hexdigest(),
        "pymupdf": version("pymupdf"),
        "zxing-cpp": version("zxing-cpp"),
        "input": "Run!C8",
        "website_decodes_before_corpus": links,
        "method": "Excel PDF, complete first page at 144 dpi, grayscale",
        "seed": SEED,
        "samples_per_length": count,
        "lengths": [1, 53],
        "calculation_matches": len(edit_ms),
        "decoded_byte_matches": len(edit_ms),
        "modules_compared": 841 * len(edit_ms),
        "mask_counts": dict(sorted(masks.items())),
        "invalid_edits": 3,
        "recovered": True,
        "median_edit_to_status_ms": round(median(edit_ms), 2),
        "results_sha256": results,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--per-length", type=int, choices=range(1, 101), metavar="N", default=1)
    print(json.dumps(check(cli.parse_args().per_length), indent=2))
