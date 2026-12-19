# SheetForge

This document describes the v1 trace architecture. See [IR v2](IR-V2.md) for the independent static Excel target and the two typed front ends.

**Compile a Python function into an Excel workbook you can step through.** Change an input, scroll back through the decisions, and inspect the formula that produced any state. The workbook runs offline with Excel's ordinary calculation engine.

Code Olympics Winter · Precision · M1 and M2

The tables define the intended behavior. [Validation](VALIDATION.md) records which cases and engines were actually exercised.

## Competition scope

One input function becomes one editable workbook. [IR.md](IR.md) is the semantic specification for both milestones. [DEMO.md](DEMO.md) shows a single-program walkthrough and two hand-derived traces for regression testing. Dual-program comparison, reverse compilation and general-purpose virtual machines are outside these milestones.

## Product boundary

The user supplies a UTF-8 Python source file containing exactly one function, a JSON object containing initial values keyed by parameter name, an output path and an optional step budget. That function is the entry point. Infer scalar or vector shape from the initial values. Reject missing, duplicate and extra keys. The compiler produces one macro-free `.xlsx`. The same workbook accepts **new values and new branches** without recompilation. A new program, array length or execution budget requires a new workbook.

Target desktop Microsoft 365 Excel in automatic calculation mode. No Python runtime, VBA, add-ins, cloud service, circular references or manual iteration in the workbook. LibreOffice Calc is a second calculation engine for portability tests. Claim compatibility only for builds actually tested.

| Milestone | Accepted source | Demonstration | Exit condition |
|---|---|---|---|
| M1 · vertical slice | One function, scalar integers, arithmetic, assignment, comparisons, conditional branches, while, return | Euclid's algorithm with simultaneous assignment and a separate division fixture | A real Excel input edit changes the answer, path and trace length. The separate fixture reports a division fault at the right line. |
| M2 · competition target | M1 plus fixed-length read-only integer vectors, indexing and len | Lower-bound search on five values | Change the target and the elements after compilation. A separate deliberately broken search must reach the budget with no stale result. |

Keep a single backend. Only the compiler knows the physical addresses. The interpreter and emitter must handle unfamiliar programs in the same subset, including branches that are never taken by the initial example. No special lowering for the demo algorithms.

## Compiler pipeline

1. **Parse and validate.** Use Python 3.12's syntax tree as data. Allow only documented nodes and names. Never import or execute the supplied module. Reject decorators, defaults, arbitrary annotations, top-level side effects, attribute access and calls outside the allowlist. Reserve intrinsic names. Track file, line, column and original source text.
2. **Lower to a typed control-flow graph.** One node represents one visible action. Assign stable node IDs in deterministic order, with explicit edges for branches and back edges. Reject unresolved names, incompatible types and reads that may precede assignment. Require an explicit value return on all reachable fall-through paths.
3. **Verify the IR.** Check unique IDs, valid targets, register ownership, widths, input shapes, types, reachability and a single entry. The graph can contain cycles. Each node's expression graph must be acyclic. Keep a source span for each expression that can fault.
4. **Plan a finite grid.** Allocate state columns and expression helpers, then check width, formula counts, lengths and nesting before creating a file. Reject oversized plans. For excess formula counts, suggest a smaller step budget.
5. **Emit the workbook.** Use XlsxWriter for packaging, formatting and explicit text/formula writes. Reserve compiler-owned coordinates for all references. Write to a temporary sibling and publish only after a structural check. Refuse accidental overwrite.
6. **Verify separately.** A small interpreter consumes the same IR for diagnostics. Excel receives formulas derived from every node and edge. The interpreter's execution history never determines which branches get emitted.

### Why a control-flow graph

An expression can usually be a direct formula. A loop with an input-dependent trip count needs a place to keep changing state. Use a small control-flow graph for the latter and direct expressions inside each action. This keeps the user-visible trace tied to source decisions. A stack machine would also expose each push and pop. A single giant recursive formula would make the intermediate states hard to inspect.

The same graph drives two evaluators with separate implementations. The reference interpreter uses Python integers with explicit domain checks. The spreadsheet backend generates candidates for each action at each step. Even with loops the number of action candidates grows linearly with the step budget for a fixed program. Both evaluators agree on the meaning of a step. Independent, trusted examples check the front end they share.

### IR contract

One visit to a node consumes one step. An ordered group of temporary calculations ends in WRITE, BRANCH or RETURN. The predecessor's snapshot supplies every source variable. All destinations of a parallel assignment change together. A successful action can jump straight back to a loop header without spending a separate step on the edge. The [record definitions and worked graphs](IR.md) specify the types, evaluation order, errors and source mapping.

## Excel as an execution trace

**Time goes down the sheet.** A step reads only the preceding state, immutable inputs and earlier helpers on its own row. A back edge in the program becomes a forward dependency on the next row. The workbook dependency graph stays acyclic.

| Sheet | Reader sees | Responsibility |
|---|---|---|
| Run | Editable inputs, result, status, steps, source and an operation inspector | Validate input cells. Read terminal values from the last active state. Publish a result only for RETURNED. |
| Trace | Step, executed node, source line, action, changed variables, next node and status | Freeze headers. Show before/after by adjacent rows. Highlight changed cells and faults with text as well as color. Keep scratch columns grouped. |
| Source | Line numbers, Python source, corresponding node IDs and expressions | Explicit string cells, no formula or hyperlink inference. No local machine paths. |

**Row 0** is the initialized state. Invalid inputs stop here with INPUT_ERROR and a field location. **Rows 1 through N** each dispatch the previous state's next node. An action that returns or faults on row N wins over the budget limit. Otherwise, after the Nth active action, status becomes STEP_LIMIT. The next unexecuted node is available for diagnosis. After a terminal state, carry the summary forward unchanged, do not increment the counter, and leave the visible tail blank. Every guard reads the current run's inputs or earlier cells. Recalculation never depends on a previous run's outputs.

Generate fixed formula fragments for each node. Enable only the node selected by the incoming program counter. Split complex expressions into bounded helpers. Risky operations get safe denominators or safe indices plus separate fault flags. Route each variable only through the nodes that write it, with the incoming value as the default. Use scalar IF, INT, INDEX, simple comparisons and arithmetic. Avoid volatile references, dynamically interpreted text and long nested dispatch chains. A missing or invalid node must fail visibly.

### Following one action

The selector on Run is downstream of the calculation. A blank selection follows the last active step. A value outside the current history shows **Invalid step** and leaves the answer intact. The selected node identifies the corresponding source line and a contiguous list of operations. For each operation, the inspector reads input variables from the previous snapshot, earlier temporaries from the same step and the output from the actual helper column. The first failing operation shows its status and suppresses the rest. The inspector never re-executes the program.

For example, at step 4 of the [search](examples/lower_bound.py) with target 8, the inspector shows AT reading index 2 and yielding 5. The comparison reads 5 and 8, produces TRUE and sends control to node 5. Both bounds stay unchanged until the next step. The [sample workbook](outputs/winter26-precision/SheetForge.xlsx) opens at this exact decision with a different target, so one edit reveals both paths.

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

## Backend requirements

The [observable execution contract](IR.md#5-observable-execution) determines terminal precedence and visible errors. The layout must expose the true error site, including which expression failed within a multi-target assignment.

Input cells accept integer-valued numbers in the chosen domain. Check blanks, text, logical values, errors, fractions and range before conversion. The numerical contract starts with the value stored by Excel. It cannot recover a user's original text after Excel rounded or reformatted it. Use integer validation plus formula guards so pasting an invalid value does not preserve the previous result.

Every compiler-created dependency must stay within the planned ranges. Fail the structural check on a cycle, external link, macro, connection or embedded object. Reject malformed input or a layout that cannot be produced before touching a destination file.

### Resource envelope

The CLI enforces these limits before publishing a workbook. The caps bound the size of generated formulas and the amount of work each edit can trigger.

| Dimension | Limit |
|---|---|
| Source and initial JSON | 32 KiB each, reject oversized input before parsing. Reject invalid UTF-8 and disallowed control characters. |
| Parser | Bound token count, delimiter nesting and expression depth. Use a bounded worker for hostile source. Handle parse and recursion failures explicitly. |
| Program | 64 actions, 256 calculations, 16 scalar slots and 4 vectors of up to 32 elements. Reject unsupported constructs even in dead branches. |
| Steps | 128 by default, 1–1,024 on request, subject to workbook size. |
| Layout | 384 columns per trace, 250,000 formula cells per workbook including all traces, 4,096 characters and 32 nested levels per generated formula. |
| Output | Only static workbook parts and compiler-owned formulas. Explicit string writes for identifiers, comments and source. No formula inference, external hyperlinks or machine-specific paths. |

Calculate the entire file size in formula cells before writing. For example, 256 formula cells per step and 1,024 steps already require 262,144 formula cells before initialization and summaries. Reject that request with a smaller feasible budget. Never silently shorten a run.

## Verification

The [one-command suite](README.md#run-the-tests-from-a-clean-checkout) pins the compiler dependency. The default run exercises parsing, semantics, generated formulas and workbook structure on a CPU. It reports available engine versions and explicitly lists skips. A strict run fails when a required engine is unavailable.

| Layer | Independent question | Evidence to retain |
|---|---|---|
| Specification | What should happen at each step? | Hand-derived traces for Euclid and both searches, including the final step and inactive branches. |
| Front end | Does lowering preserve Python behavior? | Trusted fixtures only, checked against CPython and independent answers such as the standard lower-bound search. Never execute submitted or arbitrary source. |
| IR | Does each transition obey the chosen domain and step budget? | Short state histories, exact error locations, register preservation and first-fault order. |
| Workbook | Did the compiler actually emit a recalculating program? | Inspect workbook parts, formula references, dependency order, size, text cells and calculation settings. Change inputs in the same open file. |
| Engines | Do the real cells agree with the expected history? | Excel full rebuild, then ordinary input edits. Compare step, status, source line, public registers and result. Repeat eligible cases in an isolated Calc profile. Record differences. |
| Adversarial | Can the suite detect a subtly wrong implementation? | Mutate a branch, use a newly written value during a swap, reverse a negative remainder or shift the step cutoff. Require a named failing case for each defect. |

The [acceptance cases](IR.md#8-what-would-falsify-this-design) define required outcomes. Also check invalid UTF-8, oversized or deeply nested input, unexpected syntax, wrong vector shapes, dangerous-looking text in comments and failure to write a destination. Every diagnostic should show the field or span and one actionable correction.

**Release evidence.** Record the source revision, fixed seeds, engine versions, workbook open time within a running instance, warm input-edit latency, file size, formula count and any skipped tests. For failures retain the smallest reproducer available, original seed and first actual mismatch. Never present a stored formula cache or an interpreter result as Excel evidence.

## Constraints and prior work

- The [Precision brief](https://codeolympics.com/winter-2026/brief/#precision) requires a documented one-command suite. Keep each README claim tied to a test. The [submission checklist](https://codeolympics.com/winter-2026/brief/#what-to-submit) also calls for run instructions, design decisions, AI disclosure and a build, live link or short video.
- [CellLVM](https://belkadan.com/blog/2023/12/CellLVM/) explores mapping LLVM into cells. [Ever to Excel](https://github.com/ziman/ever-to-excel) compiles a restricted Scheme-like language to a spreadsheet stack machine. [Excel Virtual Machine](https://github.com/mrthefakeperson/Excel-Virtual-Machine) demonstrates iterative execution. The specific goal here is an editable Python-subset workbook with a source-level, bounded trace and reproducible checks against independent answers.
- [Python assignment semantics](https://docs.python.org/3.12/reference/simple_stmts.html#assignment-statements) and [expression order](https://docs.python.org/3.12/reference/expressions.html#evaluation-order) inform the state transition. [Excel's numeric and formula limits](https://support.microsoft.com/en-us/excel/excel-specifications-and-limits) and [INDEX behavior](https://support.microsoft.com/en-us/excel/functions/index-function) constrain lowering. [XlsxWriter's formula cache documentation](https://xlsxwriter.readthedocs.io/working_with_formulas.html#formula-results) explains why opening and editing in an actual engine matters.
