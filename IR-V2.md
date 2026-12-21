# SheetForge v2 · One typed program, two inputs, two ways to run it

Change the blue cell in the [matrix demo](outputs/winter26-precision/SheetForge-QR.xlsx). Excel recalculates the data, check bytes, placement, eight candidate scores and winning matrix using the formulas in the file. The [source](examples/v2/qr_v3.py) is ordinary annotated Python with four functions. The compiler has no instruction for that algorithm. A second [matrix test](tests/test_v2_layout.py) uses the same view for a rectangular checkerboard.

## Run the same calculation three ways

From the project root, use Python 3.12 or later. Reading, checking and interpreting v2 use the standard library. Writing an Excel workbook also needs the pinned XlsxWriter in [requirements.txt](requirements.txt).

```sh
python -m sheetforge.v2 examples/v2/balances.py --trace 4
python -m sheetforge.v2 examples/v2/balances.sheet.json --ir
python -m sheetforge.v2 examples/v2/balances.sfir
```

All three commands describe the same contract. With opening balance 20 and changes −7, +5, −6, the results are the vector [13, 18, 12] and scalar 12. The [Python loop](examples/v2/balances.py) carries the current balance and a new version of the history across iterations. The [worksheet map](examples/v2/balances.sheet.json) simply adds each change to the result above it. The [handwritten IR](examples/v2/balances.sfir) is a third, independently specified implementation. The three produce the same 19-formula layout cost. Their block counts differ.

```sh
python -m sheetforge.v2 examples/v2/qr_v3.py --plan --bitmap matrix
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge.v2 examples/v2/qr_v3.py --bitmap matrix -o live.xlsx
```

Choose a fresh file name. The writer audits the saved formulas against the plan before publishing the file. A pre-existing destination is preserved. The workbook needs automatic calculation in desktop Excel. File previews that do not recalculate may show blank cells.

| Option | Meaning |
|---|---|
| `-i data.json` | Bind inputs by name. The default is a sibling file such as `balances.json`. |
| `--check` / `--ir` | Verify, or print canonical UTF-8 text. Typed front ends need no sample values here. |
| `--trace N` | Record a bounded prefix of block events, including call depth, selected branch and passed values. |
| `--steps N` | Limit reference execution to N block visits (default 1,000,000). With `--plan` or `-o`, explicitly choose bounded Excel execution (1–4,096). |
| `--work N` | Limit work in the reference interpreter only. The default is 10,000,000 units. |
| `--max-rows N` | Set a per-plan limit on Calc helper rows for `--plan` or `-o`. Try `--plan` first. This does not relax formula length, work or block limits. |
| `--plan` | Check support and estimate formula count before writing an Excel file. |
| `--workbook file.xlsx` | With a `.sheet.json` map, obtain formulas from the indicated sheet instead of inline cells. Input values still come from JSON. |

A normal return exits with code 0, a reference execution fault with code 1 and a rejected request with code 2. `UNSUPPORTED` identifies a missing Excel translation. `LAYOUT_BUDGET` means expansion exceeded a resource limit. Neither implies an invalid IR module.

## Core contract

A [module](sheetforge/v2/model.py) declares a version, a named entry and statically known functions. Each function has named inputs, named outputs, an entry edge and basic blocks. The operands of one instruction can read function inputs, parameters of the current block and previous definitions in that block. A definition cannot overwrite a visible name. Only block arguments carry local values across an edge. All arguments refer to the same pre-transfer state, which makes swaps unambiguous.

```text
module 2 guarded
func guarded(x: Int, d: Int) -> (result: Int)
  entry test()
  block test()
    let zero: Bool = eq(d, 0)
    branch zero, skip(), divide()
  block skip()
    return (0)
  block divide()
    let q: Int = fdiv(x, d)
    return (q)
end
```

The [verifier](sheetforge/v2/verify.py) checks both arms, operand and result types, shapes, entry and back edges, return signatures, reachability and the entire call graph. Recursion is rejected. `branch` evaluates only its selected path. `select` chooses between two values that have already been computed. A guard that protects a division needs a branch. Source positions are diagnostic metadata, independent of execution.

| Family | Semantics |
|---|---|
| `Int`, `Bool` | Distinct types. Every integer operation is checked against ±9,999,999. Floor division rounds down. A nonzero remainder has the divisor's sign. |
| `Word<w>` | Unsigned words of 1–32 bits. AND, OR, XOR, complement and shifts preserve width. Shift counts must be in [0, w). A checked cast fails on overflow. Explicit truncation keeps low bits. |
| `Text<n>` | Up to n Unicode code points, capacity 1–4,096. Length, code point lookup, capacity widening, concatenation and explicit ASCII encoding/decoding are available to the interpreter. `character` accepts printable ASCII integer codes. The Excel adapter has a narrower domain below. |
| `T[d1,d2,...]` | Immutable rectangular arrays with 1–4 axes, at most 65,536 elements, row-major order. Text arrays also have a total character bound. |
| Array operations | Fill, pack, shape lookup, read, functional update, slice, reshape, concatenate and matrix transpose. Core indices are zero-based and nonnegative. The Python adapter normalizes negative indices explicitly. |
| Calls and failures | Functions may return several typed values. Calls share step and work budgets. A failure reports the responsible function, block, instruction and origin. Failed runs publish no partial outputs. |

The [text codec](sheetforge/v2/codec.py) never executes source text. It preserves typed constants, origins and argument order. Both the text IR and v2 JSON inputs are capped at 4 MiB. The Python source cap is 32 KiB. The reference interpreter bounds trace storage separately from execution and reports any truncation.

## How the adapters meet

The [builder](sheetforge/v2/builder.py) accepts ordinary assignments and control flow. Starting at each use, it propagates the need for a value backward until a definition supplies it. This determines the arguments on each edge. Parallel moves are resolved before renaming. A value still needed on entry indicates a possible read before assignment.

- [Python](sheetforge/v2/python.py) uses the first function as entry. Annotate parameters with `int`, `bool` or quoted IR types such as `"Int[2,3]"` and `"Text<17>"`. Output types can be inferred. Return distinct local names for stable output labels. Supported constructs include tuples, assignments, augmented writes, static helper calls, assertions, Boolean short circuiting, guarded expressions, `while`, range and vector loops, early return, break and continue. See [iteration and reduction rules](#bounded-iteration). Repeated scalar initialization and independent rectangular rows are supported. Repeated mutable rows, partial-row references and control paths that disagree on aliasing are rejected. Helpers read their array arguments and can return one fresh array alongside scalars. Read each input as a separate value. Imports, arbitrary method calls, floats and unbounded growth are outside the subset. Local bounded integer lists support append/pop/live indexing with statically inferred capacity; see the [Studio subset](README.md#extended-typed-python-subset).
- [Worksheet formulas](sheetforge/v2/sheet.py) use a map of parameter names to [A1 range, type] pairs. The reader follows dependencies from the requested outputs. Supported expressions include local A1 references with optional dollar signs, integer arithmetic and comparisons, `IF`, `INT(a/b)`, `MOD`, `ABS`, `MIN`, `MAX`, `SUM`, `SUMPRODUCT`, `AND`, `OR`, `NOT` and scalar `INDEX` on a declared input region. INDEX uses one-based, positive coordinates. Blanks, coercions, cycles, unsupported calls, shared formula records and external references on a required path are rejected. The [package reader](sheetforge/v2/xlsx.py) ignores formula caches and never launches Excel. It reads a small, normal worksheet with up to 4,096 populated cells. The region importer does not reconstruct formatting or infer loops.
- The [reference machine](sheetforge/v2/runtime.py) is the common executable specification. The [Excel planner](sheetforge/v2/plan.py) receives the verified module alone. Input cells are symbolic references. Literal arithmetic and fixed array positions can be resolved while compiling. Input-dependent reads and writes emit checked choices. A static loop may be unrolled. Bounded text lengths can also terminate expansion. At a dynamic branch, the planner compiles two separate error paths and uses the nearest shared continuation to merge them. The selected path determines the first observable fault.

The same instructions and both adapters also support [running balances](examples/v2/balances.py), [repeated histogram updates](examples/v2/histogram.py), [rectangular transpose](examples/v2/transpose.py) and [guarded division](examples/v2/guarded.py). Each has its own Python, worksheet and handwritten representations. The histogram comparison domain is 0–2. Python also permits negative indices, while a direct core read rejects them and a counting formula ignores values outside its bins.

## Bounded iteration

The [weighted score example](examples/v2/weighted.py) uses the same core operations as its [SUMPRODUCT counterpart](examples/v2/weighted.sheet.json) and its [handwritten alternative](examples/v2/weighted.sfir). No scoring or QR instructions are needed. Both source adapters use ordinary loads, checked arithmetic and control flow.

| Source spelling | Translation and limits |
|---|---|
| `sum(a)`, `sum(a, start)`, `min(a)`, `max(a)` | For one nonempty fixed `Int` vector, keep an index and accumulator in a loop. The IR size is independent of vector length. Each intermediate sum must fit. The start, if supplied, is a positional integer. Scalar min/max also take two or more integers. |
| `for value in a`, `for i, value in enumerate(a)` | Read an element at each iteration, including changes to later elements through an alias. Enumerate starts at zero. Do not rebind an iterated array within its loop. |
| `for x, y in zip(a, b)` | Iterate to the shorter vector's length. Literal `strict=True` requires equal lengths at compile time. The target must be two distinct names. |
| `lo <= x < hi` | Evaluate x once. Skip hi if the first comparison is false. Up to 64 comparisons per chain. |
| `SUMPRODUCT(A1:A4,B1:B4)` | Multiply two equal-shaped integer ranges element by element, accumulating in row-major order. No implicit conversion or broadcasting. |
| `AND`, `OR`, `NOT` | Boolean operands only. AND and OR take scalars or ranges and evaluate all inputs, including any errors. Python `and` and `or` short-circuit. |

```python
def prefix(values: "Int[4]", n: int):
    assert 0 <= n <= len(values)
    total = 0
    for i in range(n):
        total += values[i]
    return total
```

Here the check remains executable. Inputs −1 and 5 stop at the assertion, 0 sums no terms and 4 sums the entire vector. On the successful path `min(n, 4)` equals n. Emitting that fact for the positive-step range gives the planner a finite upper bound without using any sample input. Explicit comparisons with integer literals or fixed array lengths can also appear in an `and` chain. The front end discards the proof after reassignment or intervening control flow. An `or` alternative supplies no such guarantee. This conservative rule does not solve arbitrary loop termination. Nested symbolic choices are still limited to 32 levels.

## Input-dependent loops

Without a step budget the planner tries to finish expansion from the program and its declared shapes. For a loop whose exit depends on the data, specify a budget at export. The same [routes program](examples/v2/routes.py) runs unchanged through both paths below.

```sh
python -m sheetforge.v2 examples/v2/routes.py --steps 1100
python -m sheetforge.v2 examples/v2/routes.py --steps 1100 --plan
python -m sheetforge.v2 examples/v2/routes.py --steps 1100 -o routes.xlsx
```

One step enters one IR block. Entering a helper counts. Returning to the rest of its caller's current block costs no extra visit. A return on visit N succeeds. If a further block is needed, the workbook shows `STEP_LIMIT` and clears every output. An earlier fault on the selected path takes priority. Editing the inputs can bring the program back within budget.

The work budget is separate from the step limit. The interpreter and the Excel planner count argument slots and declared result widths, including text capacity and helper returns. The planner also pays for alternative paths and spreadsheet operations. An over-budget plan fails before export. Raising the interpreter's `--work` limit does not raise the workbook planning limit.

The [bounded planner](sheetforge/v2/bounded.py) builds an acyclic layer of formulas per visit. It tracks which paths are reachable and merges values only at the same block with the same stack of return addresses. Suspended callers keep their local variables. Inactive paths cannot publish their errors. The plan counts visits expanded across all paths. An individual run follows one path. In [Routes](outputs/winter26-precision/SheetForge-Routes.xlsx), 1,100 allowed visits expand to 1,412 possible block entries, 7,316 helper rows and 8,513 formulas. The default graph uses 1,061 visits.

## Excel target limits

Both modes accept numeric and Boolean scalars and arrays of rank 1–4. Rank 3–4 maps the last axis to columns and flattens the earlier axes into rows, with coordinates shown in labels. Scalar printable ASCII text inputs and outputs support declared capacities up to 128, length, code points, literals, case-sensitive equality, selection, concatenation and printable `chr`. General Unicode handling and unbounded execution remain outside this target. Use the reference machine for the full v2 contract.

Each dynamic index is checked per axis. Reads use `CHOOSE` for up to 128 elements. Larger reads use `INDEX` on a contiguous column of validated cells or an immutable copy of the current array. A dynamic write normally selects a new value for each element. A write consumed only by scalar reads within the same block instead retains an immutable pending update and compares the read/write coordinates. Its index validation still executes immediately, even if a later read selects another position. Whole-array outputs, calls and control-flow transfers use the original expansion. Neither optimization consults sample inputs.

The [layout limits](sheetforge/v2/layout.py) include 64 columns per matrix, 240,000 helper rows by default (adjustable up to 400,000), 4,096 characters per helper formula and 400,000 expanded block visits. Symbolic work is capped at 30 million units by default and 10 million in bounded mode. A small visit budget alone cannot guarantee a workbook fits. [Bounds propagation](sheetforge/v2/bounds.py) removes checks only when the entire interval fits. Changing initial input values does not change the generated formulas. The [portable tests](tests/test_v2_bounded.py) discard caches and exercise the formulas after edits.

Use `--bitmap NAME` for one scalar input and a named matrix of up to 64 by 64. A value of 1 or Boolean true displays black. All other values display white. The numeric values remain on Details. The view uses conditional formatting with a white border and prints on one page.

### Workbook import boundaries

Use the visible Excel tab name in the map. Both standard and Strict Open XML workbooks are supported for the same formula subset. SheetForge decodes escaped tab names once and rejects ambiguous matches.

An ISO date stored as `YYYY-MM-DD` becomes an integer day number using the workbook's 1900 or 1904 date system. Date-time strings and fractional days are unsupported. A cell without an explicit address follows the previous column in a numbered row, starting at column A.

The 4,096-cell limit counts formulas, stored values and inline strings. Formatting alone does not count. A formatted blank can be mapped as an input, but a formula cannot read an unmapped blank as zero. The 4 MiB limit per XML part still applies.

Each dependency path can contain up to 64 cells, including the output and the input or constant at its end. Computing a shared cell earlier does not shorten that path. For a vector, `INDEX(range, position)` follows the vector. With both row and column supplied, SheetForge checks both coordinates against the worksheet rectangle, including the axis of length one.

PivotTable results are static snapshots. The importer reads saved values and cannot refresh a PivotTable when its source inputs change. Avoid using PivotTable results as dependencies for live outputs.

The importer uses exact integer values. Numeric cells storing `42`, `42.0` and `4.2E1` have the same meaning. Fractions and values outside the integer domain are rejected without rounding.

Map the top-left cell of a merged region for editing. Other members cannot hold independent inputs. Array formulas, dynamic spills and what-if data tables can store stale results in cells that contain no formula of their own. Referencing a member of such a region, including through another formula, stops import. Unrelated regions can remain on the sheet. Workbooks that calculate using precision as displayed are rejected because cell formatting changes their arithmetic.

The selected sheet must use standard Excel evaluation. Legacy transition formula evaluation changes the sign of some `MOD` results. The importer rejects sheets using that mode, but you can still select a standard sheet in the same file.

## QR acceptance test

The default input opens the championship site. To run the example in the interpreter alone, use `python -m sheetforge.v2 examples/v2/qr_v3.py --work 30000000`. Studio gives its reference run 30 million work units. The standalone default of 10 million is sufficient for the [smaller Version 1-L example](examples/v2/qr_v1.py).

[The example](examples/v2/qr_v3.py) encodes 1–53 printable ASCII characters in byte mode, Version 3-L. It produces 55 data bytes and 15 check bytes, computes placement and format information, applies eight masks and chooses the first minimum penalty. Rule 3 uses the two explicit eleven-module patterns within the symbol. Other encoders can treat boundaries or ties differently. The tests compare symbols at the same mask and check all scores separately.

```sh
uv run --python 3.12 --script verify_qr.py --per-length 1
uv run --python 3.12 --script verify_qr_excel.py --per-length 1
```

The first optional test compares CPython, serialized IR, an independent encoder, a separate scoring implementation and ZXing-C++. The second requires Windows desktop Excel. It edits the saved workbook, reads the full matrix, scores, mask and codewords, then decodes the full PDF page printed by Excel at 144 dpi. It also checks invalid inputs and recovery. Each accepts a smaller sample count for a quicker check. These extra libraries are verification tools only. No encoder, barcode reader or PDF library runs in the compiler or the workbook.


## Studio extensions and IR operations

- `text_concat(Text<a>, Text<b>) -> Text<a+b>` concatenates without changing either operand. Declared capacity must fit the ordinary IR limits; the Excel target separately caps scalar capacity at 128.
- `text_capacity(Text<a>) -> Text<b>` requires `b >= a` and preserves every code point. The Python adapter uses this explicit operation to join text branches, honor return annotations and assign a shorter value into a fixed-capacity local.
- `character(Int) -> Text<1>` accepts 32–126 inclusive and reports `ENCODING_ERROR` otherwise. `codepoint` and `normalize` preserve existing index errors.
- Literal text and calculation references have separate typed records in the Excel lowering. Quotes are escaped only at formula serialization; a literal like `C9` never becomes a cell reference. Long ASCII input checks are split into bounded helper formulas.
- `any` and `all` lower to Boolean reductions; reversed iteration changes the read order; fixed slices use the existing IR slice operation; comprehensions use existing checked arithmetic and pack operations. No example-specific IR operation was added.
- Bounded local lists lower to a fixed `Int[n]` buffer and a live Int length. Append validates capacity; pop and indexing normalize against the live length. An empty pop reports `INDEX_ERROR`. A popped value remains inaccessible after the length decreases. These are standard IR operations, not a second runtime.

`--plan` and the Studio report total formulas, helper formulas/rows, result formulas, bitmap formulas, expanded visits and the three largest source origins. The IR preview separately reports visits for that one input. UTF-8 source locations and explicit resource failures remain part of the diagnostic contract.
