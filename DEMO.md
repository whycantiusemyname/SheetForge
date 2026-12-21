# Change a cell, follow the search

**Historical trace regression fixture.** [Open the sample workbook](tests/fixtures/trace.xlsx) or run `python -m sheetforge examples/lower_bound.py --inspect-step 4 -o search.xlsx`. The [validation notes](VALIDATION.md) distinguish the hands-on Excel checks from the hand-derived trace below.

## What to show

The [lower-bound search](examples/lower_bound.py) takes a sorted vector and a target. It returns the first zero-based position holding at least the target, or the vector length if all elements are smaller. The [worked graph](IR.md#6-worked-lowering-records) explains each instruction.

Start with **[1, 3, 5, 7, 9]** and target **1**. Close the terminal and keep the Excel formula bar in frame. Make the following edits in order, leaving Excel open.

| Action | Expected result | Check on the Trace sheet |
|---|---|---|
| Open the workbook | 0 at step 15 | Midpoints 2, 1 and 0. The lower-bound update never runs. |
| Change target to 8 | 4 at step 15 | The previously unused update runs at step 5. Midpoints are now 2, 4 and 3. |
| Change the last two values to 8 and 8 | 3 at step 15 | The first equal element wins. The lookup reads the live vector. |
| Clear the target | INPUT_ERROR at step 0 | Blank result and no old active trace rows. |
| Enter target 5 | 2 at step 11 | Midpoints 2 and 1. The previous longer tail disappears. |

On **Run**, edit the target in **C15**. The sample opens with **C18** set to step 4. Point out the index, actual element and comparison in **F22:J24**. Enter 5 in **C18** for the write, then clear C18 to follow the final step. The last two vector elements are **C13:C14**.

## Shot list

| Time | Screen action | Suggested narration |
|---|---|---|
| 0–10 s | Show the source and compile the workbook. Close the terminal. | “This is a Python search. Now all we need to run it is the spreadsheet.” |
| 10–22 s | Open the file and change the target from 1 to 8. | “The answer changes from zero to four. We just took a branch that the original input never visited.” |
| 22–36 s | Show step 5, its source line and the left bound in the formula bar. | “Five is too small, so index two is out. The next search starts at three.” |
| 36–48 s | Change the two vector elements. | “Now there are two eights. We found the first one.” |
| 48–60 s | Clear the target and then type 5. | “A blank is different from zero. The old answer disappears, and a new input gives a shorter trace.” |
| 60–75 s | Show the real test run with engine names, then return to the workbook. | “We check the result and the decisions along the way. Try an input of your own.” |

Keep each edit and its recalculation in one continuous shot. Show verified engine names only. Record from a clean folder with no personal paths or account details. Keep the independent failing example below as a test or a backup shot.

## Regression fixtures

The [deliberately broken variant](examples/stalled.py) exercises the step limit. Use the [bounded compilation command](README.md#find-a-missing-increment) and avoid calling the faulty Python function directly. The table below is a manual audit of two independent runs. A [regression test](tests/test_semantics.py) checks every row against the interpreter.

### The two programs, in words

The function declaration is line 1. It takes the vector and target. This table follows the source layout in both examples.

| Line | Action | Next line |
|---:|---|---|
| 2 | Initialize both bounds in a single parallel assignment to zero and vector length | 3 |
| 3 | Test whether the left bound is strictly below the right bound | 4 if true, 9 otherwise |
| 4 | Take the floor of the average of the two bounds | 5 |
| 5 | Compare the value at the midpoint with the target | 6 if smaller, 8 otherwise |
| 6 | A advances one past the midpoint. B moves to the midpoint itself. | 3 |
| 7 | Else label, no operation | No trace row |
| 8 | Move the right bound to the midpoint | 3 |
| 9 | Return the left bound | Halt |

### Trace audit for target 8

Each tuple below is **(left, right, midpoint)** after the action. A dash represents an unassigned local. Empty rows after a return are intentional. The following source line is determined by the action table above.

| Step | A line | A state | B line | B state | Observation |
|---:|---:|---|---:|---|---|
| 0 | — | (–, –, –) | — | (–, –, –) | Inputs validated |
| 1 | 2 | (0, 5, –) | 2 | (0, 5, –) | Five items |
| 2 | 3 | (0, 5, –) | 3 | (0, 5, –) | Enter loop |
| 3 | 4 | (0, 5, 2) | 4 | (0, 5, 2) | Inspect index 2 |
| 4 | 5 | (0, 5, 2) | 5 | (0, 5, 2) | 5 is less than 8 |
| **5** | **6** | **(3, 5, 2)** | **6** | **(2, 5, 2)** | **First difference** |
| 6 | 3 | (3, 5, 2) | 3 | (2, 5, 2) | Both continue |
| 7 | 4 | (3, 5, 4) | 4 | (2, 5, 3) | Different midpoints |
| 8 | 5 | (3, 5, 4) | 5 | (2, 5, 3) | A sees 9, B sees 7 |
| 9 | 8 | (3, 4, 4) | 6 | (3, 5, 3) | B next tests line 3 |
| 10 | 3 | (3, 4, 4) | 3 | (3, 5, 3) | |
| 11 | 4 | (3, 4, 3) | 4 | (3, 5, 4) | B checks index 4 |
| 12 | 5 | (3, 4, 3) | 5 | (3, 5, 4) | A sees 7, B sees 9 |
| 13 | 6 | (4, 4, 3) | 8 | (3, 4, 4) | B narrows the upper bound |
| 14 | 3 | (4, 4, 3) | 3 | (3, 4, 4) | A exits, B continues |
| 15 | 9 | (4, 4, 3) | 4 | (3, 4, 3) | A returns 4 |
| 16 | | | 5 | (3, 4, 3) | B sees 7 |
| 17 | | | 6 | (3, 4, 3) | B fails to advance left |
| 18 | | | 3 | (3, 4, 3) | |
| 19 | | | 4 | (3, 4, 3) | B repeats step 15 |
| 20 | | | 5 | (3, 4, 3) | |
| 21 | | | 6 | (3, 4, 3) | B repeats step 17 and reaches its budget |

For target 1, both versions always select the right-bound update. Their midpoint indices are 2, 1 and 0. After three iterations the interval is [0, 0). The final test and return bring both runs to step 15.
