"""Differential checks for *every* visible v1 action after conversion."""

import unittest

from sheetforge.frontend import compile_source
from sheetforge.ir import MAX_INT
from sheetforge.runtime import run as run_v1
from sheetforge.v2 import Machine
from sheetforge.v2.legacy import lift
from tests.cases import cases
from tests.support import example


def visible(program, state):
    n = len(program.slots)
    flags = (True,) * len(program.scalars) + state[n:]
    return tuple(v if present else None for v, present in zip(state[:n], flags, strict=True))


class LegacyEquivalence(unittest.TestCase):
    def compare(self, program, machine, values, budget):
        original = run_v1(program, values, budget)
        result = machine.run(values, steps=budget, trace=budget)
        last = original[-1]
        self.assertEqual(result.status, last.status)
        self.assertEqual(result.steps, last.step)
        self.assertEqual(
            result.outputs, {"result": last.result} if last.status == "RETURNED" else {}
        )
        self.assertFalse(result.trace_truncated)
        if last.fault:
            self.assertEqual(result.fault.origin, last.fault.location(program.source))
        if last.status == "STEP_LIMIT":
            self.assertEqual(result.fault.block, f"n{last.next_node}")
        for before, after, event in zip(original[:-1], original[1:], result.events, strict=True):
            self.assertEqual(event.step, after.step)
            self.assertEqual(event.block, f"n{after.node}")
            self.assertEqual(
                event.origin, program.nodes[after.node - 1].span.location(program.source)
            )
            self.assertEqual(event.next_block, f"n{after.next_node}" if after.next_node else None)
            self.assertIs(event.decision, after.decision)
            self.assertEqual(visible(program, event.incoming), before.slots)
            actual = event.passed if event.next_block else event.incoming
            self.assertEqual(visible(program, actual), after.slots)
            self.assertEqual(
                tuple(map(type, visible(program, actual))), tuple(map(type, after.slots))
            )
        return last.step

    def test_every_extended_program(self):
        runs = steps = 0
        for case in cases(extended=True):
            machine = Machine(lift(case.program))
            for data in case.inputs:
                with self.subTest(program=case.name, values=data):
                    steps += self.compare(case.program, machine, data, case.steps)
                    runs += 1
        self.assertGreaterEqual(runs, 500)
        self.assertGreaterEqual(steps, 6000)

    def test_every_cutoff_and_new_values(self):
        for name in ("lower_bound", "gcd", "divide"):
            graph, values = example(name)
            machine = Machine(lift(graph))
            for budget in range(1, 19):
                self.compare(graph, machine, values, budget)
            for bad in ({}, {**values, "wrong": 5}, {next(iter(values)): None}):
                self.compare(graph, machine, bad, 3)

    def test_collisions_bool_locals_and_negative_indices(self):
        source = (
            "def f(s1,_s1,t1,index1,bound6,v):\n"
            "    valid=not t1\n    if valid:\n        return v[s1]\n"
            "    return v[_s1]+index1+bound6"
        )
        values = dict(s1=-2, _s1=-1, t1=0, index1=0, bound6=1, v=[4, 5])
        graph = compile_source(source, values)
        machine = Machine(lift(graph))
        for index in (-3, -2, -1, 0, 1, 2):
            for t in (0, 1):
                for extra in (0, MAX_INT):
                    self.compare(
                        graph, machine, {**values, "s1": index, "t1": t, "index1": extra}, 4
                    )
