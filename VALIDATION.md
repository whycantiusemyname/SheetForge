# What was verified

The [recorded run](docs/verification.json) passed on 19 December 2026 UTC. It used a fresh Git archive of `177db17`, a pinned Python environment and both installed spreadsheet engines. The rebuild reproduced the QR, binary search and weighted score workbooks byte for byte. The [routes workbook](outputs/winter26-precision/SheetForge-Routes.xlsx) was generated from that archive with 8,513 formulas. The code, examples and tests have the fingerprint below. Documentation edits do not affect it.

| Check | Coverage | Observed outcome |
|---|---|---|
| Portable suite on Python 3.12.10 and XlsxWriter 3.2.9 | 121 test methods, including generated cases and deliberate mutations | 121 passed, zero skipped |
| Excel 16.0 build 20625, v2 input | Five regions with 64 edits each | 320 comparisons agreed across native formulas, imported IR and compiled Python |
| Excel 16.0 build 20625, v2 output | 29 generated workbooks and 650 observations, including 66 fault cases | All statuses, scalar and array outputs agreed with the reference machine |
| Excel 16.0 build 20625, v1 trace | 37 workbooks, 594 runs, 8,153 executed steps | All checked rows, outcomes and selected operations agreed |
| LibreOffice 26.2.3.2, v1 trace | 53 workbooks, 53 runs, 1,400 executed steps | All checked rows, outcomes and selected operations agreed |

These are overlapping checks. An Excel run means one verified observation of a workbook, including its initial open, a rebuild or a subsequent edit. A step is an attempted action, excluding the initialization row and the unused tail. The figures count neither unique algorithms nor independent random trials.

## Repeat it

From the repository root with [uv](https://docs.astral.sh/uv/) installed, use a new file name for the report.

```sh
uv run --python 3.12 --script check.py --extended --require-excel --require-calc --report checks.json
```

The strict command fails if either engine cannot run. It needs Windows desktop Excel registered for COM, automatic calculation and LibreOffice. The native tests create a separate hidden Excel instance and a private Calc profile. A machine without these engines can still run `uv run --python 3.12 --script check.py --portable`. The [default one-command test](README.md#run-the-tests-from-a-clean-checkout) runs any available engines and prints the rest as skips.

- **Source fingerprint** — `3c717fd0a516f565888323103076dfa248e1293d12f2dda8a2e2ccd9631bc58b`. [check.py](check.py) hashes relative paths and LF-normalized contents of the runners, dependency file, Python modules, tests, text IR and example inputs. Compare the report's `source_sha256` field before comparing counts.
- **Seed** — `20261219` for the expression generator and extended engine cases. The separate standard-library answer checks use `1412`.
- **Timing** — the recorded suite took 113.98 seconds. For the v1 cases, median workbook open took 100.69 ms. The median across 509 input changes was 17.19 ms from writing the input range through reading back the terminal status, including COM overhead. The engine suite checks the trace after this timing window. These local samples do not predict performance on other machines.

## Additional v2 checks

The [bounded control-flow tests](tests/test_v2_bounded.py) compare the queue algorithm with independent distance relaxation. Desktop Excel ran seven additional workbooks for 71 observations, including 22 expected failures, all included in the v2 totals above. The 1,060-visit graph test alternates complete and incomplete runs in one workbook. Other cases exercise early returns, nested helpers, negative indices and dynamic writes to a 12 by 12 matrix.

The [adapter tests](tests/test_v2_idioms.py) check ordered addition, overflow before cancellation, a middle operand evaluated once, a skipped division, and a vector updated through another name. Rebinding an asserted bound, swapping it, or introducing it inside only one branch cannot justify truncating a loop. The [portable formula tests](tests/test_v2_layout.py) and [native edits](tests/v2_excel.py) include a comparison at equality, a minimum with two different operands and division by zero between valid edits. The weighted score program compares a valid zero with zero total weight and tests invalid values large enough to overflow if an inactive multiplication runs.

## QR acceptance

The [current workbook](outputs/winter26-precision/SheetForge-QR.xlsx) uses Version 3-L and 220,258 formulas. The [independent run](docs/qr-v3-verification.json) tested one message per length from 1 to 53 bytes and all eight masks. The [Excel run](docs/qr-v3-excel.json) decoded the full page for the default championship link, the brief link, all 53 samples and the recovered link after three invalid edits. Both runs agree on all 44,573 modules in the corpus. These are software decodes of printed pages. Camera behavior depends on the scanning app.

### Historical Version 1-L run

The 255-message reports below describe the earlier 21×21 example.

The [earlier QR workbook](https://github.com/whycantiusemyname/SheetForge/blob/c5f108c131c86c9a2366360e97544d8afdb308b5/outputs/winter26-precision/SheetForge-QR.xlsx) contains 94,719 formula cells and occupies 2,435,054 bytes. Its SHA-256 is `af3c073b7de8c6f5f108a4b712c1fe3a3b5afe4ef7b2f9dd723076aa7c767592`. The optional [acceptance commands](IR-V2.md#qr-acceptance-test) are separate from the regular suite.

The [reference report](docs/qr-verification.json) covers 15 messages per byte length from 1 through 17. All 255 IR executions agreed with CPython. A separate scoring implementation checked 2,040 candidates. All eight masks were selected. Comparing each selected matrix to qrcodegen 1.8.0 with the same mask yielded 112,455 matching modules. ZXing-C++ decoded every raster back to its input bytes.

The [native Excel report](docs/qr-excel-verification.json) records the same 255 messages. The test checked the text actually stored in Run!C8 before reading the numeric matrix, mask, eight scores and codewords. A leading apostrophe must be entered twice to preserve one literal apostrophe. All 255 printed pages decoded to the original bytes without cropping. The digest of input bytes, selected masks and matrices matches the reference run. Three invalid edits cleared the previous grid, and a valid edit restored it. This measures Excel's PDF output and software decoding. A phone camera and a physical printout were not tested.

## How the checks can fail

1. [Independent answers](tests/test_semantics.py) compare trusted examples with Python's standard library. [Generated expression trees](tests/test_properties.py) give 1,200 additional inputs with independently computed outcomes. The deliberately stalled function is only compiled and run under a finite budget.
2. [The formula probe](tests/formula_probe.py) reads the emitted XML and discards cached answers. It interprets just the emitted formula subset. Its rational division makes it useful for semantic checks. Excel's own arithmetic and behavior still require native testing.
3. [Excel](tests/excel.py) checks automatic calculation on open, a full rebuild and live edits, including blanks and invalid values. [Calc](tests/calc.py) independently opens and saves selected cases headlessly. The test reads the newly calculated cells. Both paths compare the visible trace, blank tail, final summary, visit counts and selected operation details.
4. [The Python trace](tests/python_trace.py) records line events and local variables for the trusted GCD, binary search and guarded division functions. For these single-action lines, the following line or return event supplies the outgoing state. Only typed inputs are compared. This catches errors shared by both IR consumers. [Mutation tests](tests/test_portable_excel.py) deliberately move an action to the wrong source line and change a comparison. The former still returns the right number.

## Check the shipped workbook

The [sample](outputs/winter26-precision/SheetForge.xlsx) contains 6,137 formula cells and occupies 79,370 bytes. The [documented compile command](README.md#compile-a-function) reproduced it byte for byte on the test machine. Its SHA-256 is `946ff5ff4d4271c25ce04cf8d8a2ee3e3e2e787c9afed9d7e9767b35445771eb`. The portable regression compares decompressed package parts, since ZIP compression can vary between environments.

Separately from the totals above, the following walkthrough used the shipped file in a read-only Excel instance. Each edit occurred in memory. Closing without saving preserved the original file hash.

| Run sheet action, in order | Observed |
|---|---|
| Open at C15 = 1, C18 = 4 | Answer 0 after 15 steps. Index 2 reads 5. FALSE selects N6. |
| Set C15 to 8 | Answer 4 after 15 steps. The same read yields 5. TRUE selects N5. |
| Set C18 to 5, then 8, then clear it | Left changes 0 → 3 at step 5. Step 8 reads 9. Clearing follows step 15. |
| Set C13 and C14 to 8 | Answer 3, the first matching position. |
| Clear C15 | INPUT_ERROR at step 0, diagnostic target, blank result and no stale steps. |
| Enter 5, then 0, then 100 in C15 | Answer 2 in 11 steps, then a valid 0, then the insertion position 5. |

Only the versions above were tested. Static previews can show empty formulas. The workbooks expect automatic calculation and edits confined to the blue cells. The tests do not establish compatibility with browser viewers or every desktop release. See the [v1 trace limits](README.md#boundaries) and the [v2 static layout limits](IR-V2.md#excel-target-limits).
