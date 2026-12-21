# SheetForge

**Compile a typed subset of Python to native Excel formulas.** Open a workbook, edit an input and inspect how Excel computes the result. The compiled files run offline without Python, macros, add-ins or iterative calculation.

Code Olympics Winter Championship 2026 · **Precision**

**30-second check** · [Download the QR workbook](https://raw.githubusercontent.com/whycantiusemyname/SheetForge/main/outputs/winter26-precision/SheetForge-QR.xlsx) and open it in desktop Excel with automatic calculation. Scan the grid to open the Winter Championship site. Change **Run!C8** to `A` and watch the mask change from 2 to 5. Clear the cell to remove the grid, then restore the URL.

[Change a route](outputs/winter26-precision/SheetForge-Routes.xlsx) · [Compare three inputs](examples/v2/weighted.py) · [Explore the typed IR](IR-V2.md) · [Step through binary search](outputs/winter26-precision/SheetForge.xlsx)

## Open the local Studio

```sh
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge.studio
```

Open the printed `http://127.0.0.1:<port>` address. The default selects a free port; use `--port 11502` to request a fixed one. The service binds only to loopback and serves its own local HTML, CSS and JavaScript. It needs no frontend build, cloud account or model API.

1. Choose **Weighted score**, **Shortest routes**, **QR code** or **Diamond outline**, or paste your own typed function.
2. Click **Read signature** after changing the function signature. Fill scalar fields directly; vectors and higher-rank arrays use JSON. Text fields preserve literal text.
3. **Preview** shows the **IR computation result**, run status, actual visits for these inputs and the input-independent Excel plan. **Compile XLSX** creates a fresh audited workbook and a download link.
4. Close the service and open the downloaded file in desktop Excel. Edit the blue inputs to recalculate. A compiler error clears the previous preview and download link; a program assertion can still export a workbook whose inputs can be repaired in Excel.

Advanced options set the block-visit budget, helper row limit and bitmap output. The row limit defaults to 240,000 and can be set to 1–400,000. Larger workbooks require more memory. Source locations use one-based lines and UTF-8 byte columns. Overlapping requests never replace a newer edit with an old result. Downloads expire after 30 minutes or when the service closes; at most eight temporary exports are retained. Keep the files you download.

### Extended typed Python subset

| Feature | Implemented scope |
|---|---|
| Vector expressions | `any` / `all` on nonempty fixed Int or Bool vectors; `reversed(vector)` loops; one-dimensional constant-bound slices with step 1; single-layer unfiltered comprehensions over a fixed vector or constant range (1–256 elements). Comprehension variables have their own scope. |
| Text | Scalar ASCII inputs and outputs up to declared capacity 128; literals, case-sensitive equality, branch selection, concatenation, `chr` for printable ASCII and `ord(text[index])`. Use an annotated local such as `label: "Text<20>" = ""` when later assignments need more capacity. Concatenation adds the declared capacities; capacity changes are explicit in IR. |
| Bounded lists | A local `out = []` integer stack, initialized once outside loops. `append`, `pop()`, `len` and live positive/negative indexing use a fixed buffer plus a live length. Capacity comes from statically bounded append sites, up to 65,536 elements and the usual planning limits. Unknown-capacity append loops, aliasing, escaping lists, nested/object elements and indexed `pop(i)` are rejected. Return scalars or indexed values; variable-length list returns are outside this first version. |
| Rank 3–4 | Numeric and Boolean arrays flatten in row-major order: the last axis becomes columns and leading axes become rows. Row labels retain the leading coordinates and shape. The last axis still has a 64-column limit; bitmaps remain rank 2. |
| Excel optimization | A dynamic write whose uses are only scalar reads in the same block stays deferred. The read compares coordinates and chooses the new or original value. Original index checks and first-error precedence remain active. Whole-array results and complex transfers keep the existing eager layout. |

The generic 129-element update/read example uses **276 formulas instead of 404**, with **138 helper rows instead of 266**. The championship QR, routes and weighted examples use **220,258**, **8,513** and **66** formulas respectively. These counts describe formulas, not timing guarantees. See [the earlier validation report](docs/HANDOFF-VALIDATION.md) for tested versions, evidence and explicit limits.

## Change a message and scan the result

Open the [QR demo](outputs/winter26-precision/SheetForge-QR.xlsx) in desktop Excel with automatic calculation. Edit **Run!C8** and press Enter. Try `https://codeolympics.com/winter-2026/` and `https://codeolympics.com/winter-2026/brief/`. Include the scheme so a scanner can offer to open the link. Scan the grid after each edit. Each symbol contains exactly the text in the cell.

![The Excel print view shows the editable message, the chosen mask and the calculated grid.](docs/qr-excel.png)

The example accepts **1–53 printable ASCII characters** in Version 3-L byte mode. Enter a leading apostrophe twice to store one literal apostrophe. An empty or invalid input clears the old grid. Restore a valid message to recalculate. On **Details**, compare the eight penalties in C44:C51 and inspect the 70 codewords in C53:C122. On **Calc**, select a formula and follow its source position.

SheetForge reads [typed Python](examples/v2/balances.py), [mapped worksheet formulas](examples/v2/balances.sheet.json) and [handwritten IR](examples/v2/balances.sfir). All three use the same verifier, reference interpreter and Excel planner. A fixed loop can expand into direct references. A dynamic write can update an array through checked choices. The [v2 guide](IR-V2.md) explains the supported subset and how the 220,258-formula QR workbook is built.

```sh
python -m sheetforge.v2 examples/v2/balances.py --ir
python -m sheetforge.v2 examples/v2/balances.sheet.json --trace 2
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge.v2 examples/v2/qr_v3.py --bitmap matrix -o live.xlsx
```

## Change the shortest path

Open [Routes](outputs/winter26-precision/SheetForge-Routes.xlsx). On **Run**, rows and columns of **C8:N19** represent the 12 vertices of a directed graph. A nonzero value gives an edge from the row to the column. **C21** holds the starting vertex. The green cells **C25:C36** show the minimum number of hops to each destination. An unreachable destination has distance −1.

1. **Set N8 to 1.** Vertex 0 now reaches vertex 11 directly. C36 changes from 6 to 1.
2. **Set C21 to 11.** This vertex has no outgoing edges. C25:C35 change to −1 and C36 becomes 0.
3. **Set C21 to −1.** The assertion fails and all distances disappear. Restore C21 and N8 to 0 to recover the original result.

The [Python source](examples/v2/routes.py) uses a queue and `while head < tail`. Excel evaluates 8,513 formulas with no circular references. The export command sets a maximum of 1,100 IR block visits, including calls. The initial run takes 1,061. Try the reference command with 1,060 to see `STEP_LIMIT`. A workbook with that same budget also blanks the distances when time runs out.

```sh
python -m sheetforge.v2 examples/v2/routes.py --steps 1100
python -m sheetforge.v2 examples/v2/routes.py --steps 1100 --plan
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge.v2 examples/v2/routes.py --steps 1100 -o routes.xlsx
```

## Compare three sources for a weighted score

In the [weighted score workbook](outputs/winter26-precision/SheetForge-Weighted.xlsx), four scores in **C8:C11** and four weights in **C13:C16** start at **86** in C20 and **TRUE** in C22. Set all scores to 0. The result is a valid zero. Set all weights to 0 and the validity flag turns false. Restore one weight to 1 to recover. An out-of-range integer also returns the pair `(0, FALSE)`. A blank or non-integer instead fails input validation and clears both results.

Compare the [Python loop](examples/v2/weighted.py), [worksheet formulas](examples/v2/weighted.sheet.json) and [handwritten IR](examples/v2/weighted.sfir). The first pairs inputs with `zip`. The second uses `SUMPRODUCT`. The third checks each pair before multiplying. Each returns a floor-rounded score and a flag. All eight inputs must be integers between 0 and 100, and at least one weight must be positive.

```sh
python -m sheetforge.v2 examples/v2/weighted.py
python -m sheetforge.v2 examples/v2/weighted.sheet.json
python -m sheetforge.v2 examples/v2/weighted.sfir
```

### Where v2 stops

The Python front end takes annotated functions and fixed-shape arrays. It does not implement floats, imports, unbounded list growth, recursion, arbitrary classes or Python exceptions. Local integer lists with statically inferred capacity are supported as described above. Every `Int` operation is checked against ±9,999,999. The worksheet reader needs explicit typed ranges on a single sheet. Unsupported formulas, coercions and external references are rejected.

The Excel target handles numeric and Boolean scalars and arrays through rank 4, plus scalar ASCII text inputs and outputs of capacity at most 128. Larger dynamic reads use `INDEX`. A dynamic write can still cost one formula per element when an aggregate or control-flow transfer needs the full array. Input-dependent loops can use an explicit budget of 1–4,096 block visits. Workbook size and planning limits still apply. General Unicode output and unbounded execution are outside this Excel target. See [the Excel limits](IR-V2.md#excel-target-limits) and [the control-flow tests](tests/test_v2_bounded.py).

## Trace a dynamic loop in v1

The original v1 workbook shows one action at a time. Its command, language limits and trace layout are specific to v1.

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

### Optional stress test

```sh
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m tests.test_differential --full
```

The [seeded generator](tests/test_differential.py) compares 163,840 input cases with Python reference operations across arithmetic, stack mutations and array writes. It also recalculates 640 exported workbooks across 20,480 edits with the portable formula evaluator. For native QR results, see the [Excel page decodes](docs/qr-v3-excel.json) and [independent matrix comparisons](docs/qr-v3-verification.json).

## Compile a function

The following commands target the original v1 trace layout. Use `python -m sheetforge.v2` for the typed examples above.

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

This section and the following limits describe the v1 trace compiler. See [the v2 contract](IR-V2.md) for arrays, words, text, helpers and worksheet import.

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

This table describes v1 only. See [the v2 contract](IR-V2.md#core-contract) for the weighted and QR programs.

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
| [Two source adapters](tests/test_v2_sheet.py) and [Excel edits](tests/v2_excel.py) | Compare compiled Python, typed worksheet imports, handwritten IR and real Excel results. Check invalid edits and recovery. |
| [Bounded execution](tests/test_v2_bounded.py) | Compare graph search with independent distance relaxation. Check exact limits, branch faults, helper calls, early exits, large indices and recovery. |
| [Independent QR tests](verify_qr.py) and [native page decoding](verify_qr_excel.py) | Compare complete matrices, all eight candidate scores and the bytes decoded from Excel's printed page. These optional checks use separate pinned tools. |
| [Hand traces and trusted Python answers](tests/test_semantics.py) | Off-by-one budgets, bad swaps, unassigned locals and disagreement with `math.gcd` or `bisect_left`. The example functions are trusted repository fixtures. |
| [Python line events](tests/python_trace.py) | Compare worksheet rows directly to line numbers and local variables from the three trusted terminating examples. Two deliberately damaged graphs check that a shared compiler bug is still detectable when the interpreter agrees with Excel. |
| [Generated programs](tests/test_properties.py) | 200 independently evaluated expression trees across six inputs each, including nested faults. Predicate combinations, nested loops and back edges are checked separately. |
| [Package checks](tests/test_export.py) | Bad targets, cyclic or out-of-bounds references, altered formulas, unexpected archive parts, source text interpreted as a formula, malformed input, output collisions and a stale demo build. |
| [Portable formula tests](tests/test_portable_excel.py) | Read the actual exported XML, ignore all formula caches and evaluate the small generated language using exact rational division. Deliberate changes to comparisons, remainders, writes, limits, trace cells and results must be detected. |
| [Excel](tests/excel.py) and [Calc](tests/calc.py) | Compare a real calculation engine with every visible trace row, unused tail, node visit counts and selected intermediate values. Excel also receives live edits, invalid inputs and a full dependency rebuild. |

The portable evaluator is deliberately limited to formulas emitted here. It cannot reproduce Excel's rounding or establish native compatibility. Desktop versions outside the tested builds, browser viewers and manual calculation mode are unverified. [Reproduction notes](VALIDATION.md) explain the recorded run.

## AI disclosure

The entrant proposed compiling Python through a common intermediate representation into native Excel formulas, requested a second input from worksheet formulas, and selected QR encoding as a minimum expressiveness test. OpenAI Codex helped design the IR, implemented the compiler, fixtures, tests and documentation, ran local checks and fixed discrepancies. The local Studio, typed text/vector/list extensions, high-rank layout and subsequent acceptance checks were developed with an OpenAI GPT-6 Astra assistant at Ultra reasoning effort, using local Windows development and test sessions. No AI model runs in the compiler or workbook. Codex also helped expand the QR example to Version 3-L, test edge cases and revise Studio. The entrant is responsible for reviewing and explaining the submitted code.
