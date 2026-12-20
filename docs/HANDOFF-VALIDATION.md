# Studio and typed-language handoff validation

2026-12-20 · Windows · baseline `ea94592`

This record covers the local Studio and A–J typed-language handoff. The implementation and all recorded acceptance checks are complete within the explicit subsets below.

## Delivered scope

| Task | Implemented behavior | Deliberate boundary |
|---|---|---|
| A | `any`/`all` on fixed Int/Bool vectors, reverse vector loops, constant slices, single-generator comprehensions | Nonempty slices with step 1. Comprehensions have no filter or nesting and expand to at most 256 elements. Existing nested rectangular fill remains supported. |
| B | Scalar text input/output through capacity 128; literal/reference distinction; quoted strings; concatenation; case-sensitive equality; printable `chr`; `ord(s[i])`; capacity widening for branches and annotated locals/returns | Target text is ASCII, with printable `chr` values 32–126. Unicode IR support does not imply Unicode Excel-target support. A capacity is a static maximum, not truncation. |
| C | Defer a dynamic array write when its value is used only by same-block element reads; preserve bounds checks and first error | Whole-array return, calls, transfers and complex alias/control-flow cases keep baseline eager lowering. No sample-dependent optimization. |
| D | Source line/UTF-8 column diagnostics, top-three origins, separate helper/result/bitmap formula counts, expanded visits versus actual input visits | Existing budgets and CLI exit codes remain. A single input's observed visits are not a proof of termination. |
| E | Loopback-only local web server; editable source; generated input fields; preview/export/download; source-error selection; visible diagnostics | Source is parsed, never executed/imported. No cloud service or third-party frontend runtime. Not a multi-user hosted service. |
| F | Typed scalar/vector/matrix/rank-3/4 views and bitmap canvas; runtime status and fault | Tables preview at most 256 rows with an explicit notice. XLSX keeps the complete result. |
| G | Weighted, routes, QR and new 21×21 diamond examples; independent v1 workbook link | No filename/function-name-specific compiler behavior. |
| H | Clean-index archive, launch checks, portable/native regressions, browser downloads, offline Excel edits, independent QR checks, English documentation | Desktop builds below are verified. Other engines/platforms remain unverified. No remote publication or contest submission. |
| I | Local Int list buffer plus live length, statically inferred capacity, `append`, `pop()`, `len`, positive/negative reads | Create once outside loops. Capacity at most 65,536, subject to normal budgets. Scalar observations/returns only; no list escape, aliases, objects, nested lists, indexed `pop`, or unknown-capacity append in `while`. |
| J | Numeric/Bool rank 3/4, row-major leading-axis flattening, last axis in columns, coordinate/shape labels | Last axis at most 64 columns. Bitmap remains rank 2. Existing rank 1/2 layout preserved. |

`text_concat`, `character`, and `text_capacity` have matching type rules, interpreter semantics, codec round trips and formula generation. Text references are typed objects rather than ambiguous strings. List operations lower to ordinary existing buffer operations and live-length checks.

## Start and reproduce

From the repository root:

```sh
uv run --python 3.12 --with XlsxWriter==3.2.9 python -m sheetforge.studio
uv run --python 3.12 --script check.py --portable
uv run --python 3.12 --script check.py --extended --require-excel --require-calc --report checks-new.json
uv run --python 3.12 --script verify_qr.py --per-length 15
uv run --python 3.12 --script verify_qr_excel.py --per-length 15
```

Open the printed `http://127.0.0.1:<port>` address. The default chooses a free port. `--port 11502` requests a fixed port. A Windows-reserved port can fail; retry `--port 0` rather than changing firewall policy. Export paths and report paths must be new filenames.

For the recorded UI artifacts, stop Studio first, then run:

```sh
uv run --python 3.12 --script verify_handoff.py --ui-dir outputs/handoff-20261220 --output outputs/handoff-20261220/native-ui-new --studio-port 11502
```

The verifier confirms that the port is closed, then uses an independent hidden Excel instance. It does not attach to an existing user workbook. Optional verification dependencies are pinned in each script and are absent from compiler runtime dependencies.

## Verified user workflows

The real Edge UI generated and downloaded `studio-qr-A.xlsx`, `studio-total-ge.xlsx`, and `studio-total-gt.xlsx`. Their bytes were preserved under `outputs/handoff-20261220/`; [offline native receipts](handoff-ui-native.json) identify their SHA-256 values.

- QR began with `A`, mask 0. With Studio stopped, editing Excel to `SheetForge` produced mask 1. Complete printed Excel pages decoded through ZXing to both exact messages. Eighteen characters cleared the old bitmap and a valid value recovered it.
- The unfamiliar `total` function gave 32 for threshold 10, 20 for 20, and 0 for 21. Blank threshold produced `INPUT_ERROR` and a blank answer; restoring 10 gave 32. Changing source `>=` to `>` created a separate downloaded workbook whose threshold-20 result is 0.
- Invalid UI JSON hid the prior download and recovered after correction. Repeated exports produced distinct download URLs. QR → unfamiliar signature automatically removed the obsolete bitmap-result option.
- Unknown calls highlighted line 2 with its UTF-8 column. Selecting another example cleared the old position/error marker. Route preview showed 1,061 actual visits, separate from 1,412 expanded visits. Diamond was visually checked and downloaded as a fourth workbook.
- Routes at budget 1,100 changed distance 6 → 1 after the specified edge edit. Budget 1,060 produced `STEP_LIMIT`, and changing the start to 11 recovered. Old outputs were cleared on failure.
- Real Excel text edits covered lengths 0, 1, 40, 41, 128 and 129, leading equals, both quote characters, leading zeros, Chinese rejection and recovery. Text input cells remained values, not formulas.

The portable suite and the actual UI-downloaded diamond workbook in desktop Excel both produce pixel totals 1/4/40 at radii 0/1/10, clear the image on assertion failure at 11, and recover at radius 0. [Native artifact receipts](handoff-artifact-relations.json). New text branches, lists, dynamic updates and high-rank arrays also receive native Excel comparisons in `tests/handoff_native.py`.

## Evidence and compatibility

- Baseline: 121 portable tests passed before editing.
- Final clean source archive: **142 portable tests passed**, zero skipped tests. [Report](handoff-clean-portable.json).
- Formal module startup from that clean archive: HTML, CSS, JS, four-example config and v1 download all returned HTTP 200. [Report](handoff-clean-startup.json).
- Final strict run: **713 v2 Excel export comparisons across 43 workbooks (77 fault cases)**, **320 worksheet-import comparisons**, **594 v1 Excel observations across 37 workbooks**, and **53 v1 Calc observations across 53 workbooks** all passed in 224.33 seconds. [Final report](handoff-native-final.json). The fingerprint exactly matches the clean archive and current code: `810a597bf666d1ac3b6f5b6aa526bb170dbf0b00b48c12a44c6c282e5a60bec0`.
- Native versions: Microsoft Excel 16.0 build 20625; LibreOffice 26.2.3.2 `70e089b17412e4cb7773e41413306b17a2328c34`; Python 3.12.10; XlsxWriter 3.2.9.
- Independent QR run: **255/255 CPython, IR, reference-matrix and decoded-byte matches**, all eight masks, 2,040 independently scored candidates. Source, canonical IR and output corpus digests exactly match the preserved historical evidence. [Report](handoff-qr-independent.json).
- Native QR run: **255/255 complete Excel PDF pages decoded correctly**, 112,455 modules compared, three invalid-edit guards and recovery passed. [Report](handoff-qr-excel.json).
- Static checks: Ruff 0.17.8, `git diff --check`, and Python compilation passed. Static frontend assets are included in the source fingerprint.

Historical `docs/verification.json`, QR source, golden IR and published workbooks were preserved. The newly downloaded QR workbook has a different initial input and therefore a distinct XLSX hash. The existing 255-page native verifier targets the preserved published QR workbook; the browser-generated file has the separate two-message native/decoder evidence above. These are recorded as different checks, not conflated. A separate XML comparison confirms that every formula address and expression in the current UI QR workbook matches the preserved published workbook: **94,719 formulas**. The differing XLSX hash reflects the initial data/cached results, not a changed formula graph. [Artifact comparison](handoff-artifact-relations.json).

## Formula-cost comparison

Same source, options and initial samples, baseline versus final implementation. [Machine-readable observations](handoff-costs.json).

| Program | Formulas before → after | Helper rows before → after | Export seconds before → after | XLSX bytes before → after |
|---|---:|---:|---:|---:|
| Weighted | 66 → 66 | 44 → 44 | 0.0100 → 0.0156 | 9,826 → 9,826 |
| Routes, 1,100 visits | 8,513 → 8,513 | 7,316 → 7,316 | 0.4039 → 0.3606 | 238,473 → 238,473 |
| QR bitmap | 94,719 → 94,719 | 92,063 → 92,063 | 18.8021 → 19.0722 | 2,435,054 → 2,435,054 |
| Dynamic update/read, Int[129] | 404 → 276 | 266 → 138 | 0.1097 → 0.0898 | 20,520 → 17,015 |

The update workload removes 128 formulas (31.7%) and 128 helper rows (48.1%). Same-position, different-position, negative-index and first-invalid-access cases agree with the IR and real Excel. Different initial samples produce an identical formula/result layout. Timing values are single local observations under concurrent verification load, not a stable speedup claim. In particular, QR timing was slightly higher in this pair despite identical formula counts.

## Scope, reproducible rejections and security

These failures are deliberate compile/export boundaries, not silent truncation:

```python
# A filtered comprehension is outside the current subset.
def filtered(a: "Int[3]"):
    return [x for x in a if x > 0]

# Capacity cannot be inferred for input-dependent append loops.
def unbounded(n: int):
    out = []
    while n > 0:
        out.append(n)
        n -= 1
    return len(out)

# IR can represent this, but the Excel text target stops at 128.
def too_wide(s: "Text<129>"):
    return s
```

The CLI reports rejection with exit code 2 and a reason. Other deliberate boundaries include empty or strided slices, `Int[1,1,65]` worksheet layout, list escape, floating-point values, arbitrary imports/calls and recursion.

Studio validates exact Host, Origin, a per-process request token, fixed-length JSON and a 1 MiB body cap. It accepts one compilation at a time; revision IDs prevent stale asynchronous responses from replacing newer edits. Downloads use unguessable fixed-format IDs and at most eight temporary files, expiring after 30 minutes. Closing the service clears its temporary exports. User-downloaded copies persist. These safeguards do not turn the local compiler into an operating-system sandbox. Exported source/input data are present in workbooks, so sharing still requires review.

## Code size and effort accounting

[Size report](handoff-size.json) uses the handoff's baseline of 10,072 nonblank, non-comment code lines. The delivered code has **12,348**, a net increase of **2,276** (1.226× baseline). Across Python/HTML/CSS/JS, Git records **2,471 inserted and 78 deleted lines**, including whitespace/comments. Documentation and generated reports are excluded from those code counts.

One agent performed the work on the original Windows computer, with no additional coding task or subagent. Development began at 12:15:59 China time on 2026-12-20. A–J shared files and verification were interleaved, so exact additive task-by-task Agent hours were not separately measured. The observed checkpoints are:

| Interval (China time) | Work observed |
|---|---|
| 12:16–12:21 | E/D/F/G initial Studio, diagnostics, examples |
| 12:21–12:35 | A/B/C/I/J implementation and targeted checks |
| 12:35 onward | H integration, real browser/native engine acceptance; B/C fixes and final UI recovery checks |

These intervals are wall-clock checkpoints, not invented per-task timers. Final acceptance completed at approximately 13:13 China time, about **57 minutes (0.95 Agent wall-clock hours)** after authorized development began. This includes verification waits; local commit/bundle packaging followed. Earlier failed intermediate reports remain outside the deliverable source tree; final reports retain their own tested source fingerprints.
