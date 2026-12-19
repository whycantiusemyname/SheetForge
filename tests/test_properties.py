import itertools
import operator
import unittest
from collections import Counter
from dataclasses import replace

from sheetforge.audit import validate_layout
from sheetforge.frontend import compile_source
from sheetforge.grid import plan
from sheetforge.ir import ForgeError, Ref
from sheetforge.runtime import run
from tests.generated import answer, expressions, inputs
from tests.support import example


class DifferentialTests(unittest.TestCase):
    def test_generated_expressions_against_independent_trees(self):
        seen = Counter()
        table = inputs()
        for i, tree in enumerate(expressions(200)):
            source = "def f(x,y,v): return " + tree.render()
            program = compile_source(source, table[0])
            validate_layout(plan(program, 1))
            for data in table:
                event = run(program, data, 1)[-1]
                expected = answer(tree, data)
                seen[expected[0]] += 1
                self.assertEqual(
                    (event.status, event.result), expected, f"tree {i}, {source!r}, input {data!r}"
                )
        self.assertEqual(set(seen), {"RETURNED", "INDEX_ERROR", "INTEGER_RANGE", "ZERO_DIVISION"})
        self.assertEqual(sum(seen.values()), 1200)

    def test_all_predicates_and_truth_conversion(self):
        for sign, op in (
            ("==", operator.eq),
            ("!=", operator.ne),
            ("<", operator.lt),
            (">", operator.gt),
            ("<=", operator.le),
            (">=", operator.ge),
        ):
            source = f"def f(a,b):\n ok = a {sign} b\n if not ok:\n  return -1\n return 1"
            graph = compile_source(source, {"a": 0, "b": 0})
            for a, b in itertools.product(range(-2, 3), repeat=2):
                event = run(graph, {"a": a, "b": b})[-1]
                self.assertEqual(event.result, 1 if op(a, b) else -1)

    def test_first_iteration_and_join(self):
        # A structural edge from outside the function always reaches node 1.
        graph, values = example("gcd")
        first, update, done = graph.nodes
        local = replace(graph.slots[0], name="future")
        read = Ref("slot", 3, first.span)
        bad_test = replace(first.ops[0], args=(read, first.ops[0].args[1]))
        late = replace(
            update.action,
            destinations=(*update.action.destinations, 3),
            values=(*update.action.values, update.action.values[0]),
        )
        bad = replace(
            graph,
            slots=(*graph.slots, local),
            nodes=(replace(first, ops=(bad_test,)), replace(update, action=late), done),
        )
        with self.assertRaisesRegex(ForgeError, "every incoming path"):
            run(bad, values)
        for branch in ("if x:\n  a=1\n else:\n  a=2", "if x:\n  return 9\n else:\n  a=2"):
            source = f"def f(x):\n {branch}\n return a"
            program = compile_source(source, {"x": 1})
            self.assertEqual(run(program, {"x": 0})[-1].result, 2)

    def test_one_line_actions_own_distinct_ids(self):
        graph = compile_source("def f(x): x=x+1; x=x*2; return x", {"x": 3})
        self.assertEqual([n.span.line for n in graph.nodes], [1, 1, 1])
        self.assertEqual([n.id for n in graph.nodes], [1, 2, 3])
        self.assertEqual(run(graph, {"x": 3})[-1].result, 8)

    def test_structural_limits(self):
        ok = "def f(x):\n" + " x=x+1\n" * 63 + " return x"
        program = compile_source(ok, {"x": 2})
        self.assertEqual(len(program.nodes), 64)
        self.assertEqual(run(program, {"x": 2}, 64)[-1].result, 65)
        broad = [f"x{i}" for i in range(17)]
        source = f"def f({','.join(broad)}): return x0"
        with self.assertRaisesRegex(ForgeError, "16 scalar"):
            compile_source(source, dict.fromkeys(broad, 1))
        source = "def f(a,b,c,d,e): return a[0]"
        with self.assertRaisesRegex(ForgeError, "vectors"):
            compile_source(source, dict.fromkeys("abcde", [0]))
        with self.assertRaisesRegex(ForgeError, "256 calculations"):
            compile_source("def f(x):\n" + " x=x+1+1+1+1+1\n" * 52 + " return x", {"x": 0})

    def test_nested_loop_reads_vector_live(self):
        source = (
            "def pairs(xs):\n i,n = 0,0\n while i < len(xs):\n  j = i+1\n"
            "  while j < len(xs):\n   if xs[i] > xs[j]:\n    n = n+1\n"
            "   j = j+1\n  i = i+1\n return n"
        )
        program = compile_source(source, {"xs": [0, 0, 0, 0]})
        for xs in itertools.product((-1, 0, 1), repeat=4):
            expected = sum(a > b for a, b in itertools.combinations(xs, 2))
            result = run(program, {"xs": list(xs)})[-1].result
            self.assertEqual(result, expected)
