"""Exercise serialized workbook formulas even on a host without Excel or Calc."""

import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from sheetforge.export import export
from sheetforge.grid import INITIAL, col
from sheetforge.runtime import run
from tests.cases import cases
from tests.expect import check_details, check_run
from tests.formula_probe import Probe, parse
from tests.support import DEMO, EXAMPLES


def compare(probe, case, grid, data, selected=None):
    edits = {
        f"C{f.row}": data[f.name] if f.index is None else data[f.name][f.index] for f in grid.fields
    }
    if selected is not None:
        edits[f"C{grid.inspector}"] = selected
    probe.calculate(edits)
    summary = [probe.get("Run", f"{c}6") for c in "BCDEFGH"]
    rows = [
        [probe.get("Trace", f"{col(c)}{r}") for c in range(2, grid.visible + 1)]
        for r in range(INITIAL, INITIAL + grid.steps + 1)
    ]
    hits = [probe.get("Source", f"F{grid.graph_first + i}") for i in range(len(grid.program.nodes))]
    tag = f"Portable {case.name} {data!r}"
    step = check_run(case, grid, data, summary, rows, hits, tag=tag)
    details = [
        [probe.get("Run", f"{c}{r}") for c in "FGHIJ"]
        for r in range(grid.detail_first, grid.detail_first + grid.detail_rows)
    ]
    check_details(
        grid,
        data,
        run(grid.program, data, grid.steps),
        step if selected is None else selected,
        details,
        tag,
    )


class PortableFormulaTests(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="sheetforge-check-", dir=EXAMPLES.parent)
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def load(self, case):
        path = self.root / f"{case.name}.xlsx"
        grid = export(case.program, case.inputs[0], path, case.steps)
        return grid, Probe(path)

    def test_exported_formulas_against_trace(self):
        for case in cases():
            with self.subTest(program=case.name):
                grid, probe = self.load(case)
                for data in case.inputs:
                    compare(probe, case, grid, data)

    def test_editing_and_following_a_different_path(self):
        case = next(c for c in cases() if c.name == "lower_bound")
        grid, probe = self.load(case)
        for data in case.inputs[:2]:
            for step in (4, 5):
                compare(probe, case, grid, data, step)
        for invalid in (None, 1.5, "3", True, -10000000):
            compare(probe, case, grid, {**case.inputs[0], "target": invalid})
        compare(probe, case, grid, case.inputs[3])

    def test_demo_opens_at_the_branch_and_can_change_direction(self):
        probe = Probe(DEMO)
        probe.calculate({})
        self.assertEqual(probe.get("Run", "C18"), 4)
        self.assertEqual(probe.get("Run", "B6"), 0)
        self.assertEqual(probe.get("Run", "J23"), "FALSE")
        self.assertEqual(probe.get("Run", "J24"), "Next N6")
        probe.calculate({"C15": 8})
        self.assertEqual(probe.get("Run", "B6"), 4)
        self.assertEqual(probe.get("Run", "J23"), "TRUE")
        self.assertEqual(probe.get("Run", "J24"), "Next N5")

    def test_detect_changed_formula_and_cycle(self):
        case = next(c for c in cases() if c.name == "gcd_exact")
        grid, probe = self.load(case)
        compare(probe, case, grid, case.inputs[0])
        # Introduce defects in the test model's copy of the exported formula.
        # A stale final value and a backwards dependency must both be caught.
        probe.formulas["Run", "B6"] = parse("42")
        with self.assertRaisesRegex(AssertionError, "Run!B6"):
            compare(probe, case, grid, case.inputs[0])
        probe.formulas["Run", "B6"] = parse("B6")
        with self.assertRaisesRegex(AssertionError, "Cycle"):
            compare(probe, case, grid, case.inputs[0])

    def test_mutations_cannot_hide_behind_correct_returns(self):
        # A trace-only defect has no effect on the actual calculation, so a
        # return-value-only assertion would miss it.
        case = next(c for c in cases() if c.name == "gcd_exact")
        grid, probe = self.load(case)
        row = INITIAL + 2
        probe.formulas["Trace", f"G{row}"] = parse("0")
        with self.assertRaisesRegex(AssertionError, f"Trace!G{row}"):
            compare(probe, case, grid, case.inputs[0])
        self.assertEqual(probe.get("Run", "B6"), 21)

    def test_python_detects_a_shared_incorrect_source_map(self):
        case = next(c for c in cases() if c.name == "gcd_exact")
        test, update, done = case.program.nodes
        # Wrong line, identical math. The IR interpreter and the spreadsheet
        # agree on every row and the answer. Only the Python trace disagrees.
        nodes = (test, replace(update, span=done.span), done)
        case.program = replace(case.program, nodes=nodes)
        grid, probe = self.load(case)
        with self.assertRaisesRegex(AssertionError, "CPython step 2 source line"):
            compare(probe, case, grid, case.inputs[0])
        self.assertEqual(probe.get("Run", "B6"), 21)

    def test_python_detects_a_shared_wrong_predicate(self):
        case = next(c for c in cases() if c.name == "lower_bound")
        nodes = list(case.program.nodes)
        read, less = nodes[3].ops
        nodes[3] = replace(nodes[3], ops=(read, replace(less, predicate="<=")))
        case.program = replace(case.program, nodes=tuple(nodes))
        grid, probe = self.load(case)
        with self.assertRaisesRegex(AssertionError, "CPython step 13 source line"):
            compare(probe, case, grid, case.inputs[0])
        self.assertEqual(probe.get("Run", "B6"), 1)

    def test_mutated_dispatch_remainder_and_budget(self):
        mutations = [
            ("gcd_exact", "N1.1 CMP", 1, "0", 0),
            ("signed", "N1.2 MOD", 1, "1", 0),
            ("gcd_limit", "State", 7, '"RUNNING"', 0),
            ("gcd_exact", "Value b", 2, "0", 0),
        ]
        for n, (name, header, step, body, sample) in enumerate(mutations):
            case = next(c for c in cases() if c.name == name)
            path = self.root / f"mutant-{n}.xlsx"
            grid = export(case.program, case.inputs[sample], path, case.steps)
            probe = Probe(path)
            compare(probe, case, grid, case.inputs[sample])
            key = ("Trace", f"{col(grid.headers.index(header) + 1)}{INITIAL + step}")
            self.assertIn(key, probe.formulas)
            probe.formulas[key] = parse(body)
            with self.subTest(mutation=header), self.assertRaisesRegex(AssertionError, "expected"):
                compare(probe, case, grid, case.inputs[sample])
