# SheetForge

**Compile a small Python function to an Excel workbook you can step through.** Change an input, follow the branch it took and inspect the operands that produced the answer. Once compiled, the workbook runs offline using ordinary formulas. It needs no Python installation, macros, add-ins or iterative calculation.

Code Olympics Winter Championship 2026 · **Precision**

[Open the demo workbook](outputs/winter26-precision/SheetForge.xlsx) · [Read the source function](examples/lower_bound.py) · [See the intermediate representation](IR.md)

## Try one cell

Download the workbook and open it in desktop Excel with automatic calculation enabled. A static file preview may leave formulas blank. On **Run**, the sorted array is in **C10:C14**. The function finds the first zero-based position whose value is at least the target. It returns the length when every value is smaller.

1. **Change C15 from 1 to 8.** The answer changes from 0 to 4. At step 4 the midpoint still reads 5, but the comparison switches from false to true. The next node changes from N6 to N5.
2. **Set C18 to 5.** The left bound advances from 0 to 3. Select step 8 and the midpoint now reads 9. Clear C18 to follow the last step automatically.
3. **Set C13 and C14 to 8.** The result is 3, the first of the two equal elements. Clear C15. The previous answer disappears and the run stops at step 0 with `INPUT_ERROR`. Enter 5 and the answer becomes 2 in 11 steps.

![Excel showing the target set to 8. The fourth step reads index 2, compares 5 with 8 and selects N5.](docs/step-four.png)

**Trace** records the state after every source action. Expand the grouped columns to see the actual formula helpers. **Source** shows the code, the compiled instructions and the number of visits to each node. The selector on Run only reads the trace. If an edit shortens the run beyond the selected step, clear C18 to follow the new final step.

## Run the tests from a clean checkout

With [uv](https://docs.astral.sh/uv/) installed, run this one command from the repository root.

```sh
uv run --python 3.12 --script check.py
```

The script declares pinned dependencies. First use may download Python and packages. It runs the portable suite and the native suites it can find. A missing native engine prints `SKIP`. An attempted engine check that fails makes the command fail. No account or paid API is needed for the portable suite.

| Command option | What it changes |
|---|---|
| `--portable` | Exercise the compiler, the reference interpreter and the exported formulas without starting an office application. |
| `--extended` | Add generated expressions, seeded edits, four vectors, 64 actions and a 1,024-step run to the engine checks. |
| `--require-excel` | Fail if Windows desktop Excel cannot be tested. The suite starts and closes a separate hidden instance and uses disposable read-only workbooks. |
| `--require-calc` | Fail if LibreOffice is missing. Put `soffice` on PATH or set `SHEETFORGE_SOFFICE` to its executable. Tests run headlessly with a private profile. |
| `--report checks.json` | Save versions, the source fingerprint, counts, timings and skips to a new JSON file. |

For an existing Python 3.12 environment, install `requirements.txt` and run `python check.py`. Native Excel checks additionally need `pywin32==311` on Windows. The uv command handles that dependency on Windows.

## Compile a function

```sh
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge examples/lower_bound.py --inspect-step 4 -o search.xlsx
```

For a local Python environment, these commands show the entire workflow.

```sh
python -m pip install -r requirements.txt
python -m sheetforge examples/gcd.py --ir
python -m sheetforge examples/gcd.py --trace
python -m sheetforge examples/gcd.py -o gcd.xlsx
python -m sheetforge examples/divide.py --steps 2 -o guard.xlsx
```

Each source file has a sibling JSON file with one initial value per parameter. For example, [gcd.json](examples/gcd.json) supplies `{"a": 252, "b": 105}`. Use `-i path/to/inputs.json` to select another file. `--ir` prints the graph. `--trace` prints one JSON record per event from the reference interpreter. Existing output files are preserved. Choose a new file name to rebuild.

In the division example, the divisor starts at zero. With the switch off, the workbook returns −7. Change the third input to 1 and the result clears. The diagnostic points to the exact division on line 3. This tests a subtle property of a spreadsheet backend. Even a formula on an inactive path must be safe to recalculate.

### Find a missing increment

The [stalled search](examples/stalled.py) drops the increment in `left = middle + 1`. Compile this deliberately faulty fixture with a finite budget. Calling its Python function directly can loop forever.

```sh
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge examples/stalled.py --steps 21 -o stalled.xlsx
```

With target 8, steps 17 and 21 both leave the interval at [3, 4) and the next node at N2. The result stays blank. Change **C15 to 1** and the very same workbook returns zero in 15 steps. A passing sample can hide a bad branch. [Compare the two traces](DEMO.md#trace-audit-for-target-8).

## Why it works

Consider [Euclid's algorithm](examples/gcd.py). The loop visits three source actions, each with its own node ID.

```text
N1   %1 = CMP != b, 0       BRANCH %1   YES N2   NO N3
N2   %1 = MOD a, b          WRITE a, b = b, %1   GOTO N1
N3                          RETURN a
```

- **One row per action.** A loop back edge selects the next node on the following row. The workbook never needs a circular reference. A temporary such as `%1` lives inside one node.
- **Simultaneous writes.** All operands come from the previous snapshot. The first update of (252, 105) produces (105, 42). A failed calculation commits none of the writes.
- **Safe primitives, explicit failures.** A candidate division or array read always gets a valid physical operand. A separate flag preserves the first failing expression on the active path. The final allowed step may still return or fault.
- **Input independence.** Initial integers and array elements stay outside the graph. Only vector lengths are fixed. The compiler emits every branch and never consults an execution trace to decide which code to include.

Read [the design](DESIGN.md) for the stages and [the IR contract](IR.md) for the exact semantics.

## Boundaries

| Area | Accepted behavior |
|---|---|
| Source | One plain Python function with named positional parameters. Scalar assignments, simultaneous tuple writes to distinct names, `if`, `elif`, `else`, `while` and explicit integer returns. |
| Expressions | Integers, local Booleans, comparisons, `not`, unary signs, `+`, `-`, `*`, `//`, `%`, `len(vector)` and direct indexing. Negative indices are valid down to −N. Integer conditions compare against zero. |
| Numbers | Every integer input, literal and intermediate lies in [−9,999,999, 9,999,999]. Division floors toward negative infinity. A nonzero remainder has the divisor's sign. Overflow is reported at the operation, even if later arithmetic would cancel it. |
| Data | Up to 16 scalar slots and 4 read-only integer vectors with 1–32 elements each. JSON accepts integer tokens and flat arrays. Missing, duplicate and extra keys are errors. In Excel, validation uses the value actually stored in the cell. |
| Size | Up to 32 KiB each for source and JSON, 64 actions and 256 calculations. The default budget is 128 steps, configurable from 1 to 1,024 subject to the [layout limits](DESIGN.md#resource-envelope). |
| Outside the subset | Floats, strings as program values, imports, arbitrary calls, recursion, mutable lists, slices, comprehensions, chained comparisons, `and`, `or`, `for`, `break`, `continue`, loop-else and augmented assignments. Use a statement-level branch to guard a risky expression. |

The verifier conservatively checks both sides of a branch. It may reject a program that is safe only because of a relationship between its inputs. Array lengths, the program and the budget are fixed at export. The binary-search example assumes sorted data. SheetForge does not infer or enforce an algorithm's preconditions.

A rejected program exits the CLI with code 2. For a valid program, `RETURNED` publishes an integer, including zero. `INPUT_ERROR`, `INDEX_ERROR`, `ZERO_DIVISION`, `INTEGER_RANGE` and `STEP_LIMIT` leave the answer blank. A step limit only says that more actions were pending. `INTERNAL_ERROR` indicates a dispatch or arithmetic invariant failed.

The CLI bounds parsing time in a separate process and never imports the source file. Run it locally. The worker does not provide an OS sandbox. Source text, comments and input values travel with the workbook. Keep private data out of files you share. Edit only the blue cells. Formula or structure changes are outside the execution contract.

## What the tests check

| Evidence | What it can catch |
|---|---|
| [Hand traces and trusted Python answers](tests/test_semantics.py) | Off-by-one budgets, bad swaps, unassigned locals and disagreement with `math.gcd` or `bisect_left`. The example functions are trusted repository fixtures. |
| [Python line events](tests/python_trace.py) | Compare worksheet rows directly to line numbers and local variables from the three trusted terminating examples. Two deliberately damaged graphs check that a shared compiler bug is still detectable when the interpreter agrees with Excel. |
| [Generated programs](tests/test_properties.py) | 200 independently evaluated expression trees across six inputs each, including nested faults. Predicate combinations, nested loops and back edges are checked separately. |
| [Package checks](tests/test_export.py) | Bad targets, cyclic or out-of-bounds references, altered formulas, unexpected archive parts, source text interpreted as a formula, malformed input, output collisions and a stale demo build. |
| [Portable formula tests](tests/test_portable_excel.py) | Read the actual exported XML, ignore all formula caches and evaluate the small generated language using exact rational division. Deliberate changes to comparisons, remainders, writes, limits, trace cells and results must be detected. |
| [Excel](tests/excel.py) and [Calc](tests/calc.py) | Compare a real calculation engine with every visible trace row, unused tail, node visit counts and selected intermediate values. Excel also receives live edits, invalid inputs and a full dependency rebuild. |

The portable evaluator is deliberately limited to formulas emitted here. It cannot reproduce Excel's rounding or establish native compatibility. Desktop versions outside the tested builds, browser viewers and manual calculation mode are unverified. [Reproduction notes](VALIDATION.md) explain the recorded run.

## AI disclosure

The entrant proposed compiling Python through an intermediate representation into native Excel formulas and approved the competition scope and two milestones. OpenAI Codex helped design the IR, wrote the implementation, fixtures, tests and documentation, ran the local checks and corrected a hand-derived trace after a failing test. No AI model runs in the compiler or workbook. The entrant is responsible for reviewing and explaining the submitted code.
