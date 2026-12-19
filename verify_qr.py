# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = ["qrcodegen==1.8.0", "zxing-cpp==3.1.1"]
# ///
"""Optional independent QR acceptance test. Dependencies never enter the compiler."""

import argparse
import hashlib
import json
import random
from collections import Counter
from importlib.metadata import version
from itertools import groupby
from pathlib import Path

import zxingcpp

from examples.v2.qr_v1 import qr_v1
from sheetforge.v2 import Machine, compile_python
from sheetforge.v2.codec import dumps, loads

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / "examples/v2/qr_v1.py"
SEED = 20261220


def decode(matrix):
    # Four white modules on each side. Use a raw grayscale buffer, no image file.
    scale = 5
    width = 29 * scale
    image = bytearray(b"\xff" * (width * width))
    for y, row in enumerate(matrix, 4):
        for x, value in enumerate(row, 4):
            if value:
                for k in range(scale):
                    start = (y * scale + k) * width + x * scale
                    image[start : start + scale] = b"\0" * scale
    hit = zxingcpp.read_barcode(memoryview(image).cast("B", (width, width)))
    return None if hit is None else hit.bytes


def score(matrix):
    """An independent implementation of the example's four scoring rules."""
    lines = [*matrix, *zip(*matrix, strict=True)]
    # A run of three or four carries no penalty. Only runs of five and up count.
    runs = sum(
        n - 2 for line in lines for _, group in groupby(line) if (n := len(list(group))) >= 5
    )
    patterns = sum(
        40
        for line in lines
        for i in range(11)
        if "".join(map(str, line[i : i + 11])) in ("10111010000", "00001011101")
    )
    squares = sum(
        3
        for top, bottom in zip(matrix, matrix[1:], strict=False)
        for x in range(20)
        if top[x] == bottom[x] == top[x + 1] == bottom[x + 1]
    )
    dark = sum(map(sum, matrix))
    ratio = 10 * (abs(100 * dark - 50 * 441) // (5 * 441))
    return runs + patterns + squares + ratio


def sample_set(count):
    rng = random.Random(SEED)
    for size in range(1, 18):
        for trial in range(count):
            if trial == 0:
                yield ("SheetForge" if size == 10 else "A" * size)
            elif trial == 1:
                yield (" ~" * size)[:size]
            else:
                yield "".join(chr(rng.randrange(32, 127)) for _ in range(size))


def reference(payload, mask):
    from qrcodegen import QrCode, QrSegment

    code = QrCode.encode_segments(
        [QrSegment.make_bytes(payload)],
        QrCode.Ecc.LOW,
        minversion=1,
        maxversion=1,
        mask=mask,
        boostecl=False,
    )
    return [[int(code.get_module(x, y)) for x in range(21)] for y in range(21)]


def check(count):
    source = SOURCE.read_text(encoding="utf-8")
    ir = dumps(compile_python(source))
    machine = Machine(loads(ir))
    chosen = Counter()
    total = peak_steps = peak_work = 0
    digest = hashlib.sha256()
    for msg in sample_set(count):
        payload = msg.encode("ascii")
        result = machine.run({"message": msg}, steps=300_000, work=15_000_000)
        if result.status != "RETURNED":
            raise AssertionError((msg, result.status, result.fault))
        matrix, mask, scores, words = (
            result.outputs[k] for k in ("matrix", "chosen_mask", "scores", "words")
        )
        if (matrix, mask, scores, words) != qr_v1(msg):
            raise AssertionError(f"CPython mismatch on {msg!r}")
        candidates = [reference(payload, i) for i in range(8)]
        penalties = list(map(score, candidates))
        if penalties != scores or mask != penalties.index(min(penalties)):
            raise AssertionError(f"Mask scoring mismatch on {msg!r}")
        if matrix != candidates[mask]:
            raise AssertionError(f"Module mismatch on {msg!r}")
        if decode(matrix) != payload:
            raise AssertionError(f"ZXing byte mismatch on {msg!r}")
        digest.update(payload + b"\0" + bytes([mask]) + bytes(sum(matrix, [])))
        total += 1
        chosen[mask] += 1
        peak_steps = max(peak_steps, result.steps)
        peak_work = max(peak_work, result.work)
    return {
        "path": "annotated Python -> v2 text -> parsed IR -> reference machine",
        "qrcodegen": version("qrcodegen"),
        "zxing-cpp": version("zxing-cpp"),
        "seed": SEED,
        "samples_per_length": count,
        "lengths": [1, 17],
        "cpython_matches": total,
        "same_mask_matrices": total,
        "modules_compared": 441 * total,
        "independently_scored_candidates": total * 8,
        "decoded_byte_matches": total,
        "mask_counts": dict(sorted(chosen.items())),
        "peak_steps": peak_steps,
        "peak_work": peak_work,
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "ir_sha256": hashlib.sha256(ir.encode()).hexdigest(),
        "results_sha256": digest.hexdigest(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--per-length",
        type=int,
        default=1,
        choices=range(1, 101),
        metavar="N",
        help="1 to 100 samples for each byte length",
    )
    print(json.dumps(check(parser.parse_args().per_length), indent=2))
