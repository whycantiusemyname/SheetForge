# SheetForge IR · version 1

This is the original step-by-step trace contract. The [v2 guide](IR-V2.md) covers the shared typed representation, Python and Excel inputs, and static workbook generation.

**One source action advances time by one row.** Arithmetic stays inside the action. The complete old state remains available until every proposed update succeeds.

This contract covers M1 and M2. The [records](sheetforge/ir.py), [verifier](sheetforge/verify.py), [reference interpreter](sheetforge/runtime.py) and [Excel formula planner](sheetforge/grid.py) implement it. The tables below use logical IDs. The implementation uses one-based positions in ordered tuples for parameter, vector, slot and temporary IDs. A slot's assignment bit is represented by a separate column in Excel and by the absence of a value in the interpreter.

## 1. What the representation buys us

The Python front end has to describe *which action happens next*. Excel has to compute *the next snapshot from the previous one*. A small directed graph connects the two. Each node contains an ordered list of pure calculations and exactly one final decision about state. Each edge names a possible next node.

The workbook and the reference interpreter both consume the same verified graph. The interpreter follows one edge at a time. The workbook lays out every candidate for a row, then selects the active one. Changing input values can therefore reach actions that the compiler's sample never visited.

Fixed slots carry source variables across nodes. Temporary values have a single definition and die at the end of the node. A join reads the actual predecessor's snapshot. This removes the need for global SSA renaming, block arguments, explicit merge instructions and a separate stack. No cell addresses, host-language snippets, spreadsheet functions or precomputed example paths belong in this IR.

## 2. Records and ownership

| Record | Required fields | Invariant |
|---|---|---|
| Program | Version, function name, ordered parameter schema, scalar slots, entry ID, nodes, source map | One entry. All IDs are local to the program. The public result type is integer. |
| Parameter | Name, position, kind, scalar slot or vector ID, vector length if applicable | Bound by name. Only the type and shape enter the program. Initial values are supplied separately. |
| Slot | ID, source name, static type, parameter or local | Scalar parameters initialize slots once. Locals start unassigned. Reassigning a parameter never edits its input cell. |
| Vector | ID, parameter name, fixed length | Elements are read-only integers. All accesses identify the vector statically. |
| Node | ID, statement span, ordered operations, one end action | One visit costs one step, including a visit that faults. All successful nonterminal paths specify a successor. |
| Operation | Local ordinal, operator, ordered operands, result type, expression span | Defines one temporary. Only earlier temporaries in this node may be read. |
| Operand | A typed literal, incoming scalar slot or earlier temporary | A vector ID is allowed only as the dedicated vector field of a read. No indirect code or computed destination. |
| End action | WRITE, BRANCH or RETURN and the payload in §3 | Executed only after all required calculations succeed. |
| Run configuration | Parameter values matching the schema, step budget | At fixed shapes, neither the values nor the budget change the graph. The budget determines how many step rows to emit. |

**Input boundary.** Initial JSON must contain each parameter exactly once and no other key. Admit integer tokens in range and flat arrays of such integers only. Reject nulls, booleans, fractional or exponent notation, strings, nested arrays and empty arrays. A bad initial object prevents compilation. Subsequent edits are checked against the stored schema using Excel's actual cell values. A bad edit yields INPUT_ERROR at step 0. The same file becomes usable again when the input is fixed.

**Stable identities.** Number nodes from 1 in source traversal order, visiting a condition before its true body, then its alternative. Number scalar slots from 1, first parameters in signature order, then locals by first assignment target, left to right. Number vectors separately from 1 by parameter position. Number temporaries from 1 within each node. Each operand carries its kind so that a literal, slot and temporary with the same number are distinct. Reference a potential fault by the pair of node ID and operation ordinal. Keep IDs distinct from source line numbers. Multiple actions may share a line.

**Source positions.** Store a one-based start and end line with zero-based UTF-8 byte offsets and an exclusive end, as provided by the [Python syntax tree](https://docs.python.org/3.12/library/ast.html#ast.AST). Convert offsets to one-based Unicode code-point columns for display. Highlight the failed expression inside its enclosing action. The source map is diagnostic data and does not participate in the calculation.

## 3. Three end actions

| Action | Payload | Transition on success |
|---|---|---|
| **WRITE** | One or more ordered pairs of distinct destination slots and typed values, plus a target ID | Read all values from the old state or local temporaries. Commit together, mark those slots assigned and take the target edge. |
| **BRANCH** | One Boolean value and two target IDs, true first | Choose exactly one successor. Leave every slot unchanged. |
| **RETURN** | One integer value | Publish the value and stop. There is no successor. |

There is no implicit fall-through, even when a target happens to be the following ID. The final action in a loop body can point directly to its test. Entering a function, passing an else label, completing a block and following an edge cost no additional steps. An error is an outcome of the attempted action, so it never consumes a separate trap step.

### Values inside a node

The source subset has three types. **Int** is an integer from −9,999,999 through 9,999,999 inclusive. **Bool** has exactly two logical values and is distinct from Int. **Vec[N]** is an immutable parameter with 1–32 integer elements. Slots hold Int or Bool. Top-level inputs are Int or Vec[N]. Only integer results are accepted for this release.

| Family | Inputs | Output | Semantic requirement |
|---|---|---|---|
| NEG | Int | Int | Negate once. Unary plus is a type-checked identity. |
| ADD, SUB, MUL | Two Ints | Int | Check each individual result against the integer domain. |
| FDIV, MOD | Two Ints | Int | Zero divisor faults. Use floor division and a remainder with the divisor's sign or zero. |
| CMP | Predicate and two Ints | Bool | Six predicates cover equal, unequal, less, less or equal, greater and greater or equal. |
| NOT | Bool | Bool | Logical negation. |
| AT · M2 | Vector ID and Int index | Int | Check the Python index before reading. Normalize a negative index once. |

This gives eight operation families in M1 and one more in M2, counting the six comparison predicates as one family. **Length is part of the shape.** A length query on a known vector becomes a literal carrying the query's source span. A vector element remains a live input even if the index is constant. No sample scalar or element may be folded into the IR.

An integer used as a condition becomes a comparison with zero. A Boolean condition is used directly. Apply the same conversion before logical negation. Arithmetic on Bool, implicit type changes, chained comparisons, conditional expressions and operand-returning logical operators are outside the subset. Guard a risky expression with a statement-level branch.

### Order and exceptions

Walk operands left to right, completing each subtree before the parent operation. For a parallel assignment, complete the right-hand expressions in source order, then commit all destinations. The first operation that fails determines the fault and source span. No value from a failed action reaches a destination. A literal or incoming value can be used directly, so a node may have zero operations.

Preserve this ordering even when two expressions are independent. Do not reorder, factor, cancel or move checked arithmetic across a guard. A multiplication can overflow before a later subtraction cancels it. An invalid constant subexpression on an unvisited path cannot fail an otherwise successful run. Literal range and language-subset checks still apply throughout the source.

## 4. Building and checking the graph

**Accepted source.** A module contains one ordinary function with fixed positional parameters. Match initial values to parameter names. M1 supports integer literals, Boolean literals for local values and conditions, names, the arithmetic and comparison operations above, simple name assignment, flat equal-length tuple assignment to distinct names, if with optional else or elif, while without loop-else, and integer return. M2 adds direct subscripting and length of an immutable vector parameter. Parentheses do not add actions.

For this first pass, reject defaults, decorators, annotations, variable argument lists, assignment expressions, augmented or chained assignments, read-write arrays, slices, imports, arbitrary calls, explicit break or continue, for loops and recursion. Reserve the length intrinsic. Validate every source node even when its condition appears constant. No user function is imported or executed by the compiler.

**Wiring.** Give each statement a continuation, the action that would follow it. An assignment points to the continuation. A return has none. A conditional points to the first action of either arm. A missing arm points to the continuation. Both arms use the same continuation unless they return. A while test points to the first action of its body on true and the enclosing continuation on false. The body's continuation is the test. Nested constructs follow the same rules. A reachable implicit exit without a result is rejected. Do not assume a loop executes even once.

**Verifier, before either consumer.** Check records in this order so malformed programs have deterministic diagnostics.

1. Check version, bounded sizes, unique IDs, parameter shapes, legal spans and one entry. Check destinations against slot ownership.
2. Check operator arity, predicate, local temporary order, slot types, end-action payload, distinct writes and valid targets. A slot has a single type across all its writes. Reject unresolved or conflicting types.
3. Walk reachable edges from entry. Reject unreachable actions, missing successors and implicit exits. Keep both edges of a constant condition in this pass. Cycles are allowed. Successful termination for every input is never assumed.
4. Compute definite assignment. Add a virtual incoming edge to the entry carrying exactly the scalar parameter slots. Begin all other incoming sets at the full set of slots. A node's incoming set is the **intersection** of its predecessors' outgoing sets. Its successful outgoing set adds only its WRITE destinations. Repeat until unchanged. Check every read against the incoming set, including the right side of the same WRITE.
5. Check the layout budget separately. Over-budget layouts must never be silently shortened. Report the planned count, cap and offending dimension.

A local set on only one branch cannot be consumed at a join unless it was already defined on entry or the other branch returns. A definition on a back edge cannot initialize the first iteration. The virtual edge is important when the first source action itself is a loop header.

## 5. Observable execution

Each live snapshot records the number of attempted steps, next node, typed slot values and assignment bits. A trace event records the executed node, its source location, any branch decision, the outgoing snapshot, status, optional result and optional fault site. Immutable vectors stay in the input area.

| Event | Step count and state | Published outcome |
|---|---|---|
| Initial input invalid | Step 0. No node executed. Check fields in signature order, then ascending element index. | INPUT_ERROR with field or index. Blank result. |
| Initial input valid | Step 0. Scalar arguments assigned, remaining slots unassigned, entry selected. | RUNNING |
| Active operation faults | Count this step. Preserve incoming slots and assignment bits. Do not dispatch another node. | ZERO_DIVISION, INTEGER_RANGE or INDEX_ERROR with a fault site. Blank result. |
| Successful return | Count this step. No next node. | RETURNED with an integer, including zero. |
| Successful write or branch with budget left | Count this step, commit its effect and select the next node. | RUNNING |
| Successful write or branch exhausting the budget | Commit as above. Retain the pending node only as a diagnostic. | STEP_LIMIT with last and pending locations. Blank result. |
| Remaining physical rows | Freeze the terminal summary and counter. Produce no further trace events. | Display rows stay blank. |

On the last allowed step, a fault in the return expression wins over a return. A successful return wins over STEP_LIMIT. Never label a budget exhaustion as proof of an infinite loop. A malformed internal dispatch or a failed backend arithmetic invariant is an internal error, distinct from a fault in the user's program.

## 6. Worked lowering records

The tables describe complete graphs in human-readable form. Names in the tables stand for slot or vector IDs. Each numbered temporary belongs to its own row. All names read their **incoming** values.

### M1 · Euclid, nonnegative example inputs

Two Int parameters initialize slots a and b. Entry is node 1. No local slot or hidden stack is needed.

| Node | Source line | Ordered calculations | End action |
|---:|---:|---|---|
| 1 | 2 | 1. CMP unequal, b and zero | BRANCH on temporary 1 to node 2 when true, node 3 otherwise |
| 2 | 3 | 1. MOD of a by b | WRITE old b to a and temporary 1 to b, then node 1 |
| 3 | 4 | None | RETURN a |

For inputs 252 and 105, the visited node IDs are **1, 2, 1, 2, 1, 2, 1, 3**. Step 2 must publish (105, 42). The mistaken use of the new a would give (105, 0). The output is 21 at step 8. With a budget of 7, the last action was node 1 and the pending action is node 3. With inputs 252 and 0, only nodes 1 and 3 execute. A disabled MOD cannot produce a fault. For signed inputs, compare against the stated loop semantics. This particular function has no absolute-value normalization.

### M2 · lower bound

A five-element Vec parameter named values and an Int parameter named target. Scalar slots in order are target, left, right and middle. Entry is node 1. Length 5 below comes from the schema, independently of all five elements.

| Node | Source line | Ordered calculations | End action |
|---:|---:|---|---|
| 1 | 2 | None | WRITE zero to left and length 5 to right, then node 2 |
| 2 | 3 | 1. CMP less, left and right | BRANCH on temporary 1 to 3 or 7 |
| 3 | 4 | 1. ADD left and right. 2. FDIV temporary 1 by two | WRITE temporary 2 to middle, then node 4 |
| 4 | 5 | 1. AT values by middle. 2. CMP less, temporary 1 and target | BRANCH on temporary 2 to 5 or 6 |
| 5 | 6 | 1. ADD middle and one | WRITE temporary 1 to left, then node 2 |
| 6 | 8 | None | WRITE middle to right, then node 2 |
| 7 | 9 | None | RETURN left |

At node 7 the verifier cannot assume that middle was assigned. The structural analysis includes the edge from the first test directly to the return, even though this particular vector is nonempty. The only read at node 7 is left, which node 1 definitely initialized. Node 4 can only follow node 3, so middle must be available.

With **[1, 3, 5, 7, 9]** and target **8**, the node IDs are **1, 2, 3, 4, 5, 2, 3, 4, 6, 2, 3, 4, 5, 2, 7**. The comparison visits indices 2, 4 and 3 in that order. The answer is 4. On the same file changing the last two elements to 8 and 8 must change the answer to 3. Changing the target to 10 must then yield 5, a legal insertion position that must never be used to read the vector.

The [negative control](examples/stalled.py) replaces the calculation and write at node 5 with a direct write of middle to left. The first different outgoing value appears at step 5. At a budget of 21 the faulty variant has executed node 5 and scheduled node 2. [The trace audit](DEMO.md#trace-audit-for-target-8) records both histories.

### One record from source to spreadsheet

The test on source line 5 asks whether the element at the midpoint is smaller than the target. Its entire executable record is node 4. The source map separately identifies the spans of the lookup and the comparison.

| Part | Typed operands | Output |
|---|---|---|
| Operation 1 · AT | Vector 1 of length 5, incoming Int slot 4 (middle) | Int temporary 1, or INDEX_ERROR at site (4, 1) |
| Operation 2 · CMP less | Int temporary 1, incoming Int slot 1 (target) | Bool temporary 2 |
| End · BRANCH | Bool temporary 2 | True selects node 5, false selects node 6. No slot writes. |

Here are four visits to that same record on the original vector. Only the first three belong to one run. Position is the physical one-based index within the input range. The last column describes the **following** row, since the branch itself never changes either bound.

| Target | Step | Incoming middle | Position | Temporary 1 | Temporary 2 | Next node and effect on the next step |
|---:|---:|---:|---:|---:|---|---|
| 8 | 4 | 2 | 3 | 5 | True | 5 advances left to 3 |
| 8 | 8 | 4 | 5 | 9 | False | 6 lowers right to 4 |
| 8 | 12 | 3 | 4 | 7 | True | 5 advances left to 4 |
| 1 | 4 | 2 | 3 | 5 | False | 6 lowers right to 2 |

The first and last visits read the same element at the same step. The edited target alone changes the branch and the writer selected on step 5. This is the smallest live demonstration that a fresh path runs inside the workbook.

## 7. Spreadsheet lowering contract

**Layout once, repeat downward.** Each row is a complete transition. Read incoming scalar values, assignment bits, status and program counter from the preceding row. Read immutable elements from validated input ranges. The only other dependencies are earlier calculations in the same row in topological order. The source line number is display metadata and never serves as a jump target.

| Logical region | Responsibility |
|---|---|
| Input staging | Reject a bad field before use. Supply inert numeric storage for a rejected input. Read blanks, errors, booleans and text as invalid even when Excel might coerce them to a number. |
| Action selection | Mark exactly one active node when running and none after termination. A missing active node while running is an internal failure. |
| Expression helpers | For each node follow the operations in order. Retain a bounded temporary value and a cumulative first-fault site. Store zero under an unassigned slot's false assignment bit. Encode Boolean flags as 0 or 1. |
| Transition selection | Select the active node's final fault and successor, including any branch choice. Update a slot only if the selected write succeeds. Select the writer separately from its value so zero is a valid write. |
| Terminal summary | Apply the priority in §5. Carry forward the last real event after termination. Never infer status from the presence or truth of a result. |
| Trace projection | Present the executed node, source location, state after the action, branch choice and optional result or error. Suppress unassigned values and inactive tail rows. |
| Step inspector | Read the preceding row for slot operands and the selected row for operation outputs. Stop at the first failing expression. A bad selection never changes the run. |

**Two protections for every partial operation.** First make the primitive safe on every physically computed cell. Then report the real error only if the node is active and no earlier operation failed. Excel is free to evaluate helpers belonging to a path the example input never takes.

- For FDIV and MOD substitute a safe nonzero denominator when necessary. For valid operands, floor the quotient toward negative infinity and derive the remainder by subtraction. Check that the remainder is zero or shares the divisor's sign and that its magnitude is strictly smaller. Treat a failed invariant as an engine mismatch. The corresponding [Python rule](https://docs.python.org/3.12/reference/expressions.html#binary-arithmetic-operations) applies to both signs.
- For AT the legal index interval is **−N through N−1**. Add N once for a legal negative index. Convert to one-based position only after that check. Route invalid or inactive accesses to a safe first element, and keep the fault flag separate. No INDEX call may receive zero, since [Excel can return an entire row or column](https://support.microsoft.com/en-us/excel/functions/index-function) in that case.
- For checked arithmetic never feed an over-range intermediate into another operation. Keep its error site and supply an inert zero. The largest single product of in-domain operands is 99,999,980,000,001. Guard the intermediate *before* any subsequent arithmetic. Boundary cases still require engine tests given [Excel's numeric limits](https://support.microsoft.com/en-us/excel/excel-specifications-and-limits).

**Error order example.** Consider an action that writes two values together. The first right-hand side reads element 5 of a length-5 vector. The second divides by zero. The action must report INDEX_ERROR at its first operation. Reverse the expressions and it must report ZERO_DIVISION. Neither action may update even the first destination. Put the entire action in the untaken arm of a condition and neither fault may escape.

**Budgeting.** With a fixed program, the cost per row is bounded by the number of nodes, operations and writes plus the slot and summary widths. Use only the action IDs that can write each slot. Split long selections into bounded helpers. The layout pass counts actual generated formula cells, columns, expression lengths and nesting before export. Limits apply to the entire file. Changing sample values at fixed shapes and budget must leave the plan and formula bodies unchanged.

## 8. What would falsify this design?

| Property | Deliberate challenge | Expected evidence |
|---|---|---|
| Input independence | Compile the same source and budget at equal shapes with different values, including one input that skips the entire loop | Identical graph, layout and formula bodies. Compare these directly, ignoring package timestamps and cached values. |
| Old-state reads | Swap two slots, then force a fault in a later parallel expression | Exact swap on success. Both previous values survive the failing action. |
| Definite assignment | A local assigned only in the body of a possibly empty loop is read after it | Compile-time rejection at that read, even if the sample runs the body. |
| Branch isolation | A constant zero divisor in the other arm | The safe input returns. An edit in the same file exposes the fault at that operator. |
| Signed division | Dividend and divisor pairs (−7, 3), (7, −3), (−7, −3), (6, −3) | Quotient and remainder pairs (−3, 2), (−3, −2), (2, −1), (−2, 0). |
| Range check order | Add one to the upper limit, then subtract one | INTEGER_RANGE at the addition. The final expression cannot hide the overflow. |
| Index mapping | Use −5, −1, 0, 4, −6 and 5 on a vector of length 5 | Positions 1, 5, 1, 5 in Excel, then two INDEX_ERROR outcomes. |
| Step accounting | Run the exact Euclid and lower-bound traces above with the exact budget and with one less | Return at 8 and 15 respectively. STEP_LIMIT at 7 and 14, immediately before RETURN. |
| Terminal precedence | A return expression fails on the last available step | Fault at that operator. No result and no timeout. |
| Stale state | In one file alternate a long run, a blank input, a short run and a legitimate zero result | Fresh status, trace length and visible result on every edit. |
| Bad IR | Unknown slot, forward temporary, duplicate write, bad target, wrong predicate type, stale version | Both consumers refuse the graph before calculation or output. |

The relation to check is per step. Starting with equal validated inputs, the one active node sees the same old slots. Ordered safe operations must produce the same typed values or the same first fault. The end action must then yield the same state and next node. This induction argument relies on the arithmetic and spreadsheet assumptions above. [Independent Python line traces](tests/python_trace.py) also check the front end shared by both evaluators. See the [measured results](VALIDATION.md) for coverage and limits.
