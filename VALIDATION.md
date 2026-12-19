# What was verified

The [recorded run](docs/verification.json) passed on 19 December 2026 UTC. It used a fresh Git archive of `af410f8`, a pinned Python environment and both installed spreadsheet engines. The code, examples and tests in that archive have the fingerprint below. Documentation edits do not affect it.

| Check | Coverage | Observed outcome |
|---|---|---|
| Portable suite on Python 3.12.10 and XlsxWriter 3.2.9 | 50 test methods, including generated cases and deliberate mutations | 50 passed, zero skipped |
| Microsoft Excel 16.0 build 20625 | 37 workbooks, 594 runs, 8,153 executed steps | All checked rows, outcomes and selected operations agreed |
| LibreOffice 26.2.3.2 | 53 workbooks, 53 runs, 1,400 executed steps | All checked rows, outcomes and selected operations agreed |

These are overlapping checks. An Excel run means one verified observation of a workbook, including its initial open, a rebuild or a subsequent edit. A step is an attempted action, excluding the initialization row and the unused tail. The figures count neither unique algorithms nor independent random trials.

## Repeat it

From the repository root with [uv](https://docs.astral.sh/uv/) installed, use a new file name for the report.

```sh
uv run --python 3.12 --script check.py --extended --require-excel --require-calc --report checks.json
```

The strict command fails if either engine cannot run. It needs Windows desktop Excel registered for COM, automatic calculation and LibreOffice. The native tests create a separate hidden Excel instance and a private Calc profile. A machine without these engines can still run `uv run --python 3.12 --script check.py --portable`. The [default one-command test](README.md#run-the-tests-from-a-clean-checkout) runs any available engines and prints the rest as skips.

- **Source fingerprint** — `bd23464ea8f04f0d7c96b1799c1f6e260dafa07df6207f9e04e3655491c16a06`. [check.py](check.py) hashes relative paths and LF-normalized contents of the runner, dependency file, Python modules, tests and example inputs. Compare the report's `source_sha256` field before comparing counts.
- **Seed** — `20261219` for the expression generator and extended engine cases. The separate standard-library answer checks use `1412`.
- **Timing** — the recorded suite took 84.44 seconds. Within an already running Excel instance, the median workbook open took 111 ms. The median across 509 timed input changes was 18.21 ms from writing the input range through reading back the terminal status, including COM overhead. The engine suite checks the trace after this timing window. These local samples do not predict performance on other machines.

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

Only the versions above were tested. Static previews can show empty formulas. The workbook expects automatic calculation and edits confined to the blue cells. The tests do not establish compatibility with browser viewers or every desktop release. The [language and size limits](README.md#boundaries) apply to every example.
