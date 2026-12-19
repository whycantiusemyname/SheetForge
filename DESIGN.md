# SheetForge

**Compile a Python function into an Excel workbook you can step through.** Change an input, scroll back through the decisions, and inspect the formula that produced any state. The workbook runs offline with Excel's ordinary calculation engine.

Design proposal · 19 December 2026 · Code Olympics Winter · Precision

This is a specification. All examples below are acceptance targets, not measured results.

## The first minute

Compare two versions of the same binary search, one with a one-line mistake. Both search a sorted vector for the first position where a value could be inserted. Positions start at zero. The search interval includes the left end and excludes the right end.

1. Start with **[1, 3, 5, 7, 9]** and target **1**. Both versions return position 0.
2. Change the target to **8**. The working version returns position **4**. The other reaches its step limit. The sheet shows the last source line and keeps the result empty.
3. Scroll up. After comparing 7 with 8, the broken version sets the lower bound to the midpoint it has just ruled out. The same interval keeps coming back. Click either bound to inspect its formula and precedents.

| Observed at the comparison | Interval before | Midpoint | Value | Next interval |
|---|---|---|---|---|
| Correct, 1 | [0, 5) | 2 | 5 | [3, 5) |
| Correct, 2 | [3, 5) | 4 | 9 | [3, 4) |
| Correct, 3 | [3, 4) | 3 | 7 | [4, 4) |
| Broken, 1 | [0, 5) | 2 | 5 | [2, 5) |
| Broken, 2 | [2, 5) | 3 | 7 | [3, 5) |
| Broken, 3 and later | [3, 5) | 3 | 7 | [3, 5) |

This table selects comparison steps from a longer trace. A timeout establishes only that execution exceeded the configured budget. Here the unchanged bounds and deterministic comparisons explain the loop. No general loop detector is required.

The standard output is a single-program workbook. The proposed presentation mode puts two independently compiled traces behind the same input cells in one workbook. It reuses the compiler twice. Two standalone workbooks with the same input values are sufficient for the first walkthrough. See the [demo storyboard](DEMO.md) for the exact expected observations.

## Product boundary

The user supplies a UTF-8 Python source file, an entry function, a JSON object containing initial values keyed by parameter name, an output path and an optional step budget. Infer scalar or vector shape from the initial values. Reject missing, duplicate and extra keys. The compiler produces one macro-free `.xlsx`. The same workbook accepts **new values and new branches** without recompilation. A new program, array length or larger execution budget requires a new workbook.

Target desktop Microsoft 365 Excel in automatic calculation mode. No Python runtime, VBA, add-ins, cloud service, circular references or manual iteration in the workbook. LibreOffice Calc is a second calculation engine for portability tests. Claim compatibility only for builds actually tested.

| Milestone | Accepted source | Demonstration | Exit condition |
|---|---|---|---|
| M1 · vertical slice | One function, scalar integers, arithmetic, assignment, comparisons, conditional branches, while, return | Euclid's algorithm with simultaneous assignment and a separate division fixture | A real Excel input edit changes the answer, path and trace length. The separate fixture reports a division fault at the right line. |
| M2 · competition target | M1 plus read-only fixed-length integer vectors, indexing and len | The two binary searches above | Different inputs take previously unused paths. The bad program reaches its limit with no stale result. |
| M2 extension · comparison | Two compatible M2 functions share inputs and a budget | First differing step and variable | A change from 1 to 8 first separates the lower bounds at step 5. Changing back clears all difference markers. |
| M3 · only after M2 passes | Loops over range, loop exits, bounded local arrays and indexed writes | Minimum coins for 6 with denominations 1, 3 and 4 | Demonstrate the optimal answer 2 and verify every intermediate table entry. |

M1 and M2 must share a backend. Do not build separate handwritten spreadsheet demos. Defer unbounded integers, general floats, strings, imports, arbitrary calls, classes, exceptions, generators, recursion, file operations and dynamic allocation. Report unsupported syntax at compile time. Keep any feature missing its tests out of the advertised subset.

## Compiler pipeline

1. **Parse and validate.** Use Python 3.12's syntax tree as data. Allow only documented nodes and names. Never import or execute the supplied module. Reject decorators, defaults, arbitrary annotations, top-level side effects, attribute access and calls outside the allowlist. Reserve intrinsic names. Track file, line, column and original source text.
2. **Lower to a typed control-flow graph.** One node represents one visible action. Assign stable node IDs in deterministic order, with explicit edges for branches and back edges. Reject unresolved names, incompatible types and reads that may precede assignment. Require an explicit value return on all reachable fall-through paths.
3. **Verify the IR.** Check unique IDs, valid targets, register ownership, widths, input shapes, types, reachability and a single entry. The graph can contain cycles. Each node's expression graph must be acyclic. Keep a source span for each expression that can fault.
4. **Plan a finite grid.** Allocate state columns and expression helpers, then estimate row count, columns, formula lengths and total cells before creating a file. Reject oversized plans with the offending source span and a smaller suggested budget.
5. **Emit the workbook.** Use XlsxWriter for packaging, formatting and explicit text/formula writes. Reserve compiler-owned coordinates for all references. Write to a temporary sibling and publish only after a structural check. Refuse accidental overwrite.
6. **Verify separately.** A small interpreter consumes the same IR for diagnostics. Excel receives formulas derived from every node and edge. The interpreter's execution history never determines which branches get emitted.

### Why a control-flow graph

An expression can usually be a direct formula. A loop with an input-dependent trip count needs a place to keep changing state. Use a small control-flow graph for the latter and direct expressions inside each action. This keeps the user-visible trace tied to source decisions. A stack machine would also expose each push and pop. A single giant recursive formula would make the intermediate states hard to inspect.

The same graph drives two evaluators with separate implementations. The reference interpreter uses Python integers with explicit domain checks. The spreadsheet backend generates candidates for each action at each step. Even with loops the number of action candidates grows linearly with the step budget for a fixed program. Both evaluators agree on the meaning of a step. Independent, trusted examples check the front end they share.

### IR contract

An IR program stores a typed input schema, scalar register table, fixed arrays, entry ID, numbered nodes and a map back to source. There is no dependency on Excel addresses in this representation. Definitions may use local single-assignment temporaries within a node. Cross-node variables live in the state carried from row to row.

| Node | Reads from the incoming state | Commits on success |
|---|---|---|
| Assign | Ordered list of expressions | All destinations simultaneously, then the successor ID |
| Branch | One condition | Either the true or false successor ID |
| Jump | No data | Target ID, including break and continue destinations |
| Return | One integer expression | Result and halted status |
| Store, M3 | Right side, then index | One element of an owned array and successor ID |

Every expression yields a value and an optional fault with a source span. Evaluate in Python order. The first active fault wins. On failure preserve incoming user variables, record the offending action and terminate. Restrict parallel assignment to distinct simple variables with equal arity. This makes swaps and Euclid's update atomic.

**Lowering loops.** A while header becomes a branch. The last action of the body points directly to the header without an extra step. An else label, indentation and implicit fall-through cost zero steps. A source assignment with several targets costs one step. Each evaluated condition and each return costs one. Step zero is reserved for initialization.

For the M3 extension, evaluate range start, stop and step once, in order, into private registers. A zero step faults before the first comparison. Use an independent cursor, write the visible loop variable only upon entry to the body, and route continue through the increment. The stop is exclusive in both directions. Reject loop-else initially. A synthetic cursor must not overflow the user integer domain after a valid last iteration. Use a wider internal bound or detect completion before advancing. Label synthetic loop actions in the trace and document their step cost before enabling this extension.

**Control flow inside expressions.** Initially accept arithmetic, single comparisons, integer or boolean conditions and unary not. Keep booleans distinct from integers in arithmetic. Reject chained comparisons and operand-returning and/or initially. If conditional expressions are added, guard the selected arm before evaluating any operation that could fault. Never turn an unused division by zero into an active error.

### Numeric and vector semantics

- Domain for input, literals and every user arithmetic result is **−9,999,999 through +9,999,999**. This is a deliberate subset. Multiplying two maximum magnitudes produces 99,999,980,000,001, below 10¹⁴. Check the product before any further arithmetic. Reject out-of-range intermediates even if the final expression would fit.
- Support unary signs, addition, subtraction, multiplication, floor division and remainder. Reject true division and exponentiation initially. For nonzero divisors compute floor division by rounding the quotient down toward negative infinity, then derive the remainder from dividend minus quotient times divisor. Accept the pair only if the remainder is zero or has the divisor's sign, and its magnitude is strictly smaller than the divisor's. This uniquely determines the quotient for these integers. A violated invariant is a backend error. Examples include −7 divided by 3 giving quotient −3 and remainder 2, and 7 divided by −3 giving quotient −3 and remainder −2. Test both near multiples and exact multiples at the limits.
- Cells accept integer-valued numbers only. Check blanks, text, logical values, errors, fractions and range before numeric conversion. The contract concerns the value Excel stored. It cannot reconstruct what Excel already rounded or reformatted. Use General display, integer validation and formula guards even after paste.
- Vector length is fixed by the input schema, initially 1–32 elements. A negative index in range counts from the end. Validate bounds before mapping to Excel's one-based index. Treat index zero in Excel's INDEX function with care, since it can return an entire row or column. An empty vector is a rejected shape in this release.
- M3 local arrays have a fixed compile-time size. A store replaces exactly one element in the outgoing state. No aliasing, resizing or sharing between arguments. Only consider statically inlined helper functions after the array milestone passes.

## Excel as an execution trace

**Time goes down the sheet.** A step reads only the preceding state, immutable inputs and earlier helpers on its own row. A back edge in the program becomes a forward dependency on the next row. The workbook dependency graph stays acyclic.

| Sheet | Reader sees | Responsibility |
|---|---|---|
| Run | Blue editable inputs, result, terminal status, steps used and last line | Validate input cells. Read terminal values from the last state row. No result unless status is RETURNED. |
| Trace | Step, executed node, source line, action, changed variables, next node and status | Freeze headers. Show before/after by adjacent rows. Highlight changed cells and faults with text as well as color. Keep scratch columns grouped. |
| Source | Line numbers, Python source, corresponding node IDs and expressions | Explicit string cells, no formula or hyperlink inference. No local machine paths. |
| Compare, optional | Shared inputs, two terminal summaries and the first differing step | Read the two trace projections. Display the first observed difference and the corresponding source lines without declaring a winner. |

**Row 0** is the initialized state. Invalid inputs stop here with INPUT_ERROR and a field location. **Rows 1 through N** each dispatch the previous state's next node. An action that returns or faults on row N wins over the budget limit. Otherwise, after the Nth active action, status becomes STEP_LIMIT. The next unexecuted node is available for diagnosis. After a terminal state, carry the summary forward unchanged, do not increment the counter, and leave the visible tail blank. Every guard reads the current run's inputs or earlier cells. Recalculation never depends on a previous run's outputs.

Generate fixed formula fragments for each node. Enable only the node selected by the incoming program counter. Split complex expressions into bounded helpers. Risky operations get safe denominators or safe indices plus separate fault flags. Route each variable only through the nodes that write it, with the incoming value as the default. Use scalar IF, INT, INDEX, simple comparisons and arithmetic. Avoid volatile references, dynamically interpreted text and long nested dispatch chains. A missing or invalid node must fail visibly.

### Reference trace for M1

Euclid's algorithm tests the second argument for nonzero, updates both registers together, then returns the first argument on exit. The following IDs identify source actions, independent of physical row numbers.

| Step | Executed | a | b | Next | Status | Result |
|---:|---|---:|---:|---|---|---:|
| 0 | Initialize | 252 | 105 | Test | RUNNING | |
| 1 | Test | 252 | 105 | Update | RUNNING | |
| 2 | Update | 105 | 42 | Test | RUNNING | |
| 3 | Test | 105 | 42 | Update | RUNNING | |
| 4 | Update | 42 | 21 | Test | RUNNING | |
| 5 | Test | 42 | 21 | Update | RUNNING | |
| 6 | Update | 21 | 0 | Test | RUNNING | |
| 7 | Test | 21 | 0 | Return | RUNNING | |
| 8 | Return | 21 | 0 | — | RETURNED | 21 |

With a budget of seven the test completes but the return does not. With the second input changed to zero the same workbook returns the first input in two steps. These are release checks for simultaneous assignment, lazy branch execution, terminal precedence and stale trace removal.

## State transitions and failure handling

Each row has an incoming snapshot, a workspace for guarded expressions and an outgoing snapshot. Its displayed values are the state **after** the source action. Keep the executed node and next node in different fields.

| Phase | Required behavior |
|---|---|
| Select | Take the incoming next node only when the incoming status is RUNNING. Exactly one action may be active. |
| Evaluate | Calculate candidate expressions against the same old state. Propagate the earliest active error in source evaluation order. Disable all other candidates. |
| Commit | Write all successful destinations together. Carry other registers forward. Keep an unassigned local visually distinct from a numeric zero. |
| Terminate | A fault takes priority over a return, which takes priority over STEP_LIMIT. Leave the result blank for every status except RETURNED. |
| Present | Copy the terminal summary through the remaining hidden state cells. Suppress the corresponding unused display rows. Read summary facts from that state only. |

**Inactive calculations.** A disabled node produces neutral helper values with its fault flag switched off. The divisor supplied to the division primitive is always nonzero, even when an input is invalid. The address supplied to INDEX is always within the allocated region. Separately record the real operand error only when that operation is active. Bound each intermediate before passing it to a later operation. A catch-all replacement of spreadsheet errors with zero would make the trace untrustworthy.

**Dependency direction.** Validated input cells feed the initial state. Every transition depends on previous state and current helpers in a fixed order. Comparisons and dashboard summaries consume finished state. Inputs never depend on any generated result. Reject references outside the compiler's planned ranges and fail the structural check if any circular dependency, external link, macro, connection or embedded object appears.

### Optional paired layout

Replace Run with Compare and allocate separate Trace A, Source A, Trace B and Source B sheets. Input validation and the step budget are shared. Only the comparison layer reads from both traces. Deleting a comparison indicator must have no effect on either program's execution.

The first version accepts only aligned functions with corresponding register names, action kinds and control-flow edges. Compare the status first, then the fault category, next action, named variables in declaration order and finally the return value. Give each variable an assignment flag so that an unassigned local cannot equal zero by accident. Keep the first differing field and its step through the remaining comparison rows. The summary reads that final record. A fresh input recalculates this record from the initial state. Do not use string concatenation or a numeric fingerprint to compare state. A source-only change with identical behavior for this input produces no marker.

If the budget expires for both runs, matching prefixes establish no claim about later results. If both inputs are invalid, surface the input error before comparing the traces. In the demo, version A and version B have the same next action at step 5. The left-bound value is the first observable difference.

### Error contract

| Stage | Examples | User-visible evidence |
|---|---|---|
| Source or schema | Syntax, unsupported node, missing key, duplicate key, an unbound read, bad literal, incompatible type | Stable category, source position or parameter name, one suggested correction. No new output file. |
| Layout | Too many actions, helpers, rows or formulas | Requested size, applicable cap and the limiting dimension. Preserve any previous file. |
| Initial state | Blank, boolean, text, error, fraction or out-of-range cell | INPUT_ERROR at step 0, identify the first bad field in parameter and element order. |
| Running | ZERO_DIVISION, INDEX_ERROR, INTEGER_RANGE | Count the attempted step. Preserve registers, identify the source line and operator. |
| Budget | STEP_LIMIT | Steps consumed, last executed line, next scheduled line and a blank result. |
| Internal | Invalid dispatch, failed arithmetic invariant or native formula error | Fail visibly and preserve diagnostic detail. No successful result or user-blaming diagnosis. |

### Resource envelope

These are proposed product limits for a first release. Adjust downward if engine tests show slow recalculation. They are intentionally below the host application's ceilings.

| Dimension | Initial target |
|---|---|
| Source and initial JSON | 32 KiB each, reject oversized input before parsing. Reject invalid UTF-8 and disallowed control characters. |
| Parser | Bound token count, delimiter nesting and expression depth. Use a bounded worker for hostile source. Handle parse and recursion failures explicitly. |
| Program | 64 actions, 16 user scalar registers, 4 vectors of up to 32 elements. Reject unsupported constructs even in dead branches. |
| Steps | 128 by default, 1–1,024 on request, subject to workbook size. |
| Layout | 384 columns per trace, 250,000 formula cells per workbook including all traces, 4,096 characters and 32 nested levels per generated formula. |
| Output | Only static workbook parts and compiler-owned formulas. Explicit string writes for identifiers, comments and source. No formula inference, external hyperlinks or machine-specific paths. |

Calculate the combined size before writing. For example, two traces of 200 formula cells per step and 1,024 steps already require 409,600 formula cells before initialization or summaries. Reject that request even if each trace would fit separately. Never silently reduce the requested budget.

## Verification plan

The clean-checkout path will document one command for the complete test suite. Use an explicitly pinned compiler dependency. The default run must exercise parsing, semantics, formula generation and workbook structure on a CPU. Report the engine name and version for recalculation tests and identify unavailable engines separately. A strict release run must fail if the required Excel checks cannot execute.

| Layer | Independent question | Evidence to retain |
|---|---|---|
| Specification | What should happen at each step? | Hand-derived traces for Euclid and both searches, including the final step and inactive branches. |
| Front end | Does lowering preserve Python behavior? | Trusted fixtures only, checked against CPython and independent answers such as the standard lower-bound search. Never execute submitted or arbitrary source. |
| IR | Does each transition obey the chosen domain and step budget? | Short state histories, exact error locations, register preservation and first-fault order. |
| Workbook | Did the compiler actually emit a recalculating program? | Inspect workbook parts, formula references, dependency order, size, text cells and calculation settings. Change inputs in the same open file. |
| Engines | Do the real cells agree with the expected history? | Excel full rebuild, then ordinary input edits. Compare step, status, source line, public registers and result. Repeat eligible cases in an isolated Calc profile. Record differences. |
| Adversarial | Can the suite detect a subtly wrong implementation? | Mutate a branch, use a newly written value during a swap, reverse a negative remainder or shift the step cutoff. Require a named failing case for each defect. |

### Minimum acceptance set

| Case | Expected observation |
|---|---|
| Euclid on 252 and 105 with budgets 7 and 8 | Limit at 7. Return 21 on step 8. Swap must use the old dividend. |
| Second argument changed to zero | Return 252 on step 2. No fault from the skipped remainder operation. |
| A return expression dividing by zero on the last allowed step | ZERO_DIVISION wins over the step limit. No result. |
| Two simultaneous destinations, second expression faults | Neither destination changes. |
| Negative dividends and divisors, exact multiples, endpoints | Quotient and remainder agree with Python and satisfy the remainder invariant. |
| Maximum integer plus one, followed by subtracting one | INTEGER_RANGE at the addition. The later subtraction cannot rescue it. |
| Five-element vector at indices −5, −1, 0, 4, −6 and 5 | First, last, first and last elements, then two index faults. |
| Binary search, duplicate values and targets outside the vector | First valid insertion position, including zero and vector length. Sorted input is an algorithm precondition. |
| Good input, bad paste, different good input in one workbook | Old answer disappears on the bad paste. The shorter new trace has no stale tail. |
| Unbound local after a possibly empty loop, unsupported import, unexpected call, malformed source and deep nesting | Bounded diagnostic without execution or partial output. |
| Source text resembling a link or formula, including comments | Stored as plain text with no automatic action. |
| Input changes that reverse a condition relative to the initial example | The previously unused path works without invoking the compiler again. |

**Release evidence.** Record the source revision, fixed seeds, engine versions, cold-open time, warm input-edit latency, file size, formula count and any skipped tests. For failures retain the smallest reproducer available, original seed and first actual mismatch. Never present a stored formula cache or an interpreter result as Excel evidence.

## Constraints and prior work

- The [Precision brief](https://codeolympics.com/winter-2026/brief/#precision) requires a documented one-command suite. Keep each README claim tied to a test. The [submission checklist](https://codeolympics.com/winter-2026/brief/#what-to-submit) also calls for run instructions, design decisions, AI disclosure and a build, live link or short video.
- [CellLVM](https://belkadan.com/blog/2023/12/CellLVM/) explores mapping LLVM into cells. [Ever to Excel](https://github.com/ziman/ever-to-excel) compiles a restricted Scheme-like language to a spreadsheet stack machine. [Excel Virtual Machine](https://github.com/mrthefakeperson/Excel-Virtual-Machine) demonstrates iterative execution. The specific goal here is an editable Python-subset workbook with a source-level, bounded trace and a reproducible way to locate a disagreement.
- [Python assignment semantics](https://docs.python.org/3.12/reference/simple_stmts.html#assignment-statements) and [expression order](https://docs.python.org/3.12/reference/expressions.html#evaluation-order) inform the state transition. [Excel's numeric and formula limits](https://support.microsoft.com/en-us/excel/excel-specifications-and-limits) and [INDEX behavior](https://support.microsoft.com/en-us/excel/functions/index-function) constrain lowering. [XlsxWriter's formula cache documentation](https://xlsxwriter.readthedocs.io/working_with_formulas.html#formula-results) explains why opening and editing in an actual engine matters.
