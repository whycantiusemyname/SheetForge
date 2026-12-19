# One missed step

**A proposed 75-second walkthrough of SheetForge.** The tables are hand-derived storyboards. No workbook, video or timing result is implied.

## The question

Two versions of a binary search agree on the first example. Can a reviewer find the mistake before looking at the source?

Both functions take an ascending integer vector and a target. They return the first zero-based position whose value is at least the target, or the length when no such value exists. The only difference is how far the left bound moves after the midpoint has been ruled out.

## Opening frame

The preferred presentation is a single workbook with shared inputs and side-by-side results. For a single-program build, open the two workbooks side by side and edit the same input in each. Never show comparison features that have not shipped.

| **SheetForge** | **Lower bound** | **21 steps available** |
|---|---|---|
| Sorted values | 1 · 3 · 5 · 7 · 9 | Five editable cells |
| Target | **1** | One editable cell |
| | **A** | **B** |
| Result | **0** | **0** |
| Status | RETURNED | RETURNED |
| Steps used | 15 | 15 |
| First difference | None observed for this input | |

Use blue input cells, dark text, and a separate status label. Keep zero visible. Leave results empty after a fault or timeout. Include a legend for the zero-based interval and a note that the array must be sorted.

## Change one cell

| **SheetForge** | **Lower bound** | **21 steps available** |
|---|---|---|
| Sorted values | 1 · 3 · 5 · 7 · 9 | Unchanged |
| Target | **8** | Edited in Excel |
| | **A** | **B** |
| Result | **4** | |
| Status | RETURNED | STEP_LIMIT |
| Steps used | 15 | 21 |
| First difference | **Step 5 · line 6 · left bound** | **3 versus 2** |

The UI calls the versions A and B. Only the independent problem definition establishes which answer is right. On this input, 7 is too small and 9 is the first acceptable value, at position 4.

## Shot list

| Time | Screen action | Suggested narration |
|---|---|---|
| 0–8 s | Show two short functions and the generated workbook. Keep the one changed line out of focus. | “These two searches give the same answer. One of them can get stuck.” |
| 8–17 s | Show the compiler generating the workbook. Close the terminal. Open the file in Excel. | “The compiler turns each decision into cells. The only thing running now is Excel.” |
| 17–27 s | Show target 1 and both zeroes. Replace 1 with 8, then press Enter once. | “Let's change one number. The first search returns four. The other runs out of steps.” |
| 27–42 s | Focus on trace step 5. Keep the source line and both left bounds together. | “They first disagree here. Five is below eight. We already know index two cannot be the answer.” |
| 42–54 s | Reveal the changed line. Show steps 9, 13 and 17 in B, pointing out the interval and next action. | “One version keeps the midpoint it just ruled out. Eventually it checks exactly the same interval again.” |
| 54–64 s | Select a changed state cell and show the formula bar. Change the target back to 1. | “These are live formulas. The answer returns to zero and the old trace disappears.” |
| 64–75 s | Show the one-command test result and the exact engines that ran. End with the workbook open. | “The tests compare the trace against independent expectations. You can change the inputs and inspect every decision yourself.” |

Keep the input edit and resulting calculation in one uninterrupted shot. If using standalone files, identify both input edits and compare the rows manually. Remove the engine claim if no independent recalculation happened.

## The two programs, in words

The function declaration is line 1. It takes the vector and target. Use the following layout so source locations stay stable in the video. A different layout changes source line numbers, not these actions.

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

## Trace audit for target 8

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
| 11 | 4 | (3, 4, 3) | 4 | (3, 5, 3) | |
| 12 | 5 | (3, 4, 3) | 5 | (3, 5, 3) | Both see 7 |
| 13 | 6 | (4, 4, 3) | 6 | (3, 5, 3) | B repeats step 9 |
| 14 | 3 | (4, 4, 3) | 3 | (3, 5, 3) | A exits, B continues |
| 15 | 9 | (4, 4, 3) | 4 | (3, 5, 3) | A returns 4 |
| 16 | | | 5 | (3, 5, 3) | |
| 17 | | | 6 | (3, 5, 3) | B repeats step 9 again |
| 18 | | | 3 | (3, 5, 3) | |
| 19 | | | 4 | (3, 5, 3) | |
| 20 | | | 5 | (3, 5, 3) | |
| 21 | | | 6 | (3, 5, 3) | B reaches its budget |

For target 1, both versions always select the right-bound update. Their midpoint indices are 2, 1 and 0. After three iterations the interval is [0, 0). The final test and return bring both runs to step 15.

### What comparison means

Pair only source variants with a matching signature, vector shape, public register names and matching action layout. Map actions by structural position, independent of source text. Reject incompatible pairs with an explanation. A text change alone is not a trace difference.

At each step compare the active status, aligned successor, public values including whether a local was assigned, result and fault. Exclude source strings, physical addresses and private temporary values. Show the earliest different field in a fixed order. Ignore rows after both versions have stopped. A matching trace proves only that these observations match for these inputs and this budget.

### Recording checklist

- Regenerate from the version being demonstrated and open it in a new Excel session. Keep the formula bar visible.
- Confirm input cells are editable, the full first difference fits on screen and the comparison never requires a macro or external connection.
- Show target 1, then 8, then 1 in the same workbook. Check that the first-difference marker and old timeout clear on the last edit.
- Verify that the failing search still runs in the generated file when the compiler is closed. No cached animation, hard-coded output or edited-in result.
- Use a clean folder without personal paths, email addresses or account information. Show the reference test run and any unavailable engines accurately.
