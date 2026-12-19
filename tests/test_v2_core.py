"""Check the reference semantics without assuming either a Python or Excel front end."""

import itertools
import random
import unittest
from collections import Counter
from dataclasses import replace
from itertools import accumulate

from examples.ir_examples import balances, guarded_divide, histogram, transpose
from sheetforge.ir import MAX_INT, ForgeError
from sheetforge.v2 import (
    BOOL,
    INT,
    Block,
    Branch,
    Const,
    Edge,
    Function,
    Instruction,
    Machine,
    Module,
    Port,
    Return,
    Type,
    array,
    call,
    let,
    run,
    text,
    verify,
    word,
)


def expression(body, outputs, inputs=()):
    block = Block("start", (), tuple(body), Return(tuple(p.name for p in outputs)))
    return Module("f", (Function("f", tuple(inputs), tuple(outputs), Edge("start"), (block,)),))


def single(op, dtype, *args):
    return expression([let("r", dtype, op, *args)], [Port("r", dtype)])


class ExecutionTests(unittest.TestCase):
    def test_rolling_history_is_persistent(self):
        machine = Machine(balances())
        inputs = {"opening": 20, "delta": [-7, 5, -6]}
        report = machine.run(inputs, trace=12)
        self.assertEqual((report.status, report.steps), ("RETURNED", 9))
        self.assertEqual(report.outputs, {"balances": [13, 18, 12], "closing": 12})
        entered = [e for e in report.events if e.block == "test"]
        self.assertEqual(
            [e.incoming[2].data for e in entered],
            [(0, 0, 0), (13, 0, 0), (13, 18, 0), (13, 18, 12)],
        )
        self.assertEqual([e.decision for e in entered], [True, True, True, False])
        report.outputs["balances"][0] = 999
        self.assertEqual(entered[1].incoming[2].data, (13, 0, 0))
        self.assertEqual(machine.run(inputs).outputs["balances"], [13, 18, 12])
        self.assertEqual(inputs, {"opening": 20, "delta": [-7, 5, -6]})

    def test_balance_samples_and_overflow(self):
        rng = random.Random(20261220)
        for n in (1, 2, 3, 9, 32, 33, 65):
            machine = Machine(balances(n))
            for _ in range(30):
                opening = rng.randint(-100, 100)
                delta = [rng.randint(-99, 99) for _ in range(n)]
                answer = list(accumulate(delta, initial=opening))[1:]
                result = machine.run(dict(opening=opening, delta=delta))
                self.assertEqual(result.outputs, dict(balances=answer, closing=answer[-1]))
        bad = run(balances(), {"opening": MAX_INT, "delta": [1, -1, 2]}, trace=10)
        self.assertEqual((bad.status, bad.outputs, bad.fault.instruction), ("INTEGER_RANGE", {}, 2))
        self.assertEqual(bad.fault.origin, "balance + change")
        self.assertEqual(bad.events[-1].incoming[2].data, (0, 0, 0))

    def test_histogram_all_sequences_and_nested_fault(self):
        machine = Machine(histogram())
        for seq in itertools.product(range(3), repeat=4):
            counts = Counter(seq)
            expected = [counts[i] for i in range(3)]
            result = machine.run({"items": seq})
            self.assertEqual(result.outputs, {"bins": expected, "maximum": max(expected)})
        for key in [-1, 3, 999]:
            bad = machine.run({"items": [2, key, 0, 1]}, trace=20)
            self.assertEqual((bad.status, bad.outputs, bad.steps), ("INDEX_ERROR", {}, 7))
            self.assertEqual((bad.fault.function, bad.fault.origin), ("bump", "bins[key]"))
            self.assertEqual([e.step for e in bad.events], list(range(1, 8)))
            self.assertEqual([e.status for e in bad.events[-2:]], ["CALL_FAILED", "INDEX_ERROR"])

    def test_two_dimensional_values_and_input_shapes(self):
        for rows, cols in [(1, 1), (2, 3), (3, 2), (5, 7), (21, 21)]:
            matrix = [[i * cols + j - 70 for j in range(cols)] for i in range(rows)]
            got = run(transpose(rows, cols), {"source": matrix}).outputs
            self.assertEqual(got["original"], matrix)
            self.assertEqual(got["transposed"], [list(r) for r in zip(*matrix, strict=True)])
        for data in [[[1, 2, 3], [0, False, 0]], [[1, 2, 3], [0, 0]], [[1, 2, 3]], range(6), None]:
            report = run(transpose(), {"source": data})
            self.assertEqual((report.status, report.steps, report.outputs), ("INPUT_ERROR", 0, {}))
        wrong = run(transpose(), {"source": [[0, 0, 0], [0, False, 0]]})
        self.assertIn("source[1][1]", wrong.fault.message)

    def test_budget_precedence_and_trace_limit(self):
        machine = Machine(histogram())
        data = {"items": [1, 0, 1, 2]}
        result = machine.run(data)
        self.assertEqual(result.steps, 15)
        self.assertEqual(machine.run(data, steps=15).outputs, result.outputs)
        truncated = machine.run(data, trace=3)
        self.assertTrue(truncated.trace_truncated)
        self.assertEqual(len(truncated.events), 3)
        self.assertEqual(truncated.outputs, result.outputs)
        self.assertFalse(result.trace_truncated)
        for limit in range(1, 15):
            bad = machine.run(data, steps=limit, trace=20)
            self.assertEqual((bad.steps, bad.status, bad.outputs), (limit, "STEP_LIMIT", {}))
            self.assertEqual(len(bad.events), limit)
        nested = machine.run(data, steps=3)
        self.assertEqual((nested.fault.function, nested.fault.block), ("bump", "add_one"))
        self.assertEqual(machine.run(data, work=result.work).outputs, result.outputs)
        self.assertEqual(machine.run(data, work=result.work - 1).status, "WORK_LIMIT")
        self.assertEqual(machine.run({"items": [0, -1, 2, 2]}, steps=7).status, "INDEX_ERROR")
        for kwargs in ({"steps": False}, {"trace": -1}, {"steps": 0}, {"work": -3}):
            with self.assertRaises(ForgeError):
                machine.run(data, **kwargs)

    def test_guard_and_arithmetic(self):
        machine = Machine(guarded_divide())
        for x, d in itertools.product((-19, -4, 0, 5, 9), (-5, -2, 0, 1, 3)):
            got = machine.run({"x": x, "d": d}, trace=2)
            self.assertEqual(got.outputs, {"result": x // d if d else 0})
            self.assertEqual(got.events[-1].block, "skip" if not d else "divide")
            self.assertEqual(run(single("mod", INT, x, d), {}).outputs, {"r": x % d} if d else {})
        self.assertEqual(run(single("normalize", INT, -4, 4), {}).outputs, {"r": 0})
        self.assertEqual(run(single("normalize", INT, -5, 4), {}).status, "INDEX_ERROR")
        self.assertEqual(run(single("mul", INT, 3163, 3163), {}).status, "INTEGER_RANGE")
        self.assertEqual(run(single("fdiv", INT, 2, 0), {}, steps=1).status, "ZERO_DIVISION")
        self.assertEqual(run(single("select", INT, False, 12, 7), {}).outputs, {"r": 7})

    def test_row_major_updates_and_slices(self):
        v = array(INT, 6)
        m = array(INT, 2, 3)
        narrower = array(INT, 2, 2)
        out = [
            Port("changed", m),
            Port("old", m),
            Port("middle", INT),
            Port("joined", m),
            Port("width", INT),
        ]
        mod = expression(
            [
                let("flat", v, "pack", 1, 2, 3, 4, 5, 6),
                let("old", m, "reshape", "flat"),
                let("changed", m, "set", "old", 1, 0, 7),
                let("middle", INT, "get", "changed", 1, 0),
                let("left", array(INT, 2, 1), "slice", "old", 1, 0),
                let("right", narrower, "slice", "old", 1, 1),
                let("joined", m, "concat", "left", 1, "right"),
                let("width", INT, "extent", "joined", 1),
            ],
            out,
        )
        got = run(mod, {})
        self.assertEqual(got.outputs["middle"], 7)
        self.assertEqual(got.outputs["width"], 3)
        self.assertEqual(got.outputs["old"], [[1, 2, 3], [4, 5, 6]])
        self.assertEqual(got.outputs["old"], got.outputs["joined"])
        self.assertEqual(got.outputs["changed"], [[1, 2, 3], [7, 5, 6]])
        for op, dtype, args in [
            ("set", m, (0, -1, 8)),
            ("get", INT, (2, 1)),
            ("slice", narrower, (1, 2)),
        ]:
            bad = expression(
                [let("a", m, "fill", 0), let("r", dtype, op, "a", *args)], [Port("r", dtype)]
            )
            self.assertEqual(run(bad, {}).status, "INDEX_ERROR")

    def test_words_and_explicit_narrowing(self):
        byte = word(8)
        data = expression(
            [
                let("a", byte, "bxor", "x", "y"),
                let("b", byte, "band", "x", "y"),
                let("c", byte, "bor", "x", "y"),
                let("flip", byte, "bnot", "x"),
                let("lo", byte, "shr", "x", 3),
                let("hi", byte, "shl", "y", 3),
            ],
            [Port(name, byte) for name in ("a", "b", "c", "flip", "lo", "hi")],
            [Port("x", byte), Port("y", byte)],
        )
        m = Machine(data)
        for a, b in itertools.product(range(256), [0, 1, 7, 85, 128, 170, 255]):
            got = m.run(dict(x=a, y=b))
            self.assertEqual(
                list(got.outputs.values()), [a ^ b, a & b, a | b, 255 - a, a >> 3, (b << 3) & 255]
            )
        self.assertEqual(m.run(dict(x=256, y=0)).status, "INPUT_ERROR")
        self.assertEqual(run(single("cast", byte, 256), {}).status, "WORD_RANGE")
        self.assertEqual(run(single("truncate", byte, 256), {}).outputs, dict(r=0))
        self.assertEqual(run(single("truncate", byte, -1), {}).outputs, dict(r=255))
        self.assertEqual(
            run(single("cast", INT, Const(word(32), 1 << 31)), {}).status, "INTEGER_RANGE"
        )
        for bad in (-1, 8, MAX_INT):
            self.assertEqual(
                run(single("shl", byte, Const(byte, 7), bad), {}).status, "SHIFT_RANGE"
            )

    def test_explicit_encoding_round_trip(self):
        buf = array(word(8), 20)
        encode = Instruction("encode_ascii", (Port("raw", buf), Port("used", INT)), ("msg",))
        program = expression(
            [encode, let("copy", text(20), "decode_ascii", "raw", "used")],
            [*encode.results, Port("copy", text(20))],
            [Port("msg", text(20))],
        )
        machine = Machine(program)
        for s in ("", "x", "a\0b", " " + "9" * 19):
            expected = list(s.encode()) + [0] * (20 - len(s))
            self.assertEqual(
                machine.run({"msg": s}).outputs, dict(raw=expected, used=len(s), copy=s)
            )
        self.assertEqual(machine.run({"msg": "中"}).status, "ENCODING_ERROR")
        self.assertEqual(machine.run({"msg": "a" * 21}).status, "INPUT_ERROR")
        self.assertEqual(machine.run({"msg": "\udfff"}).status, "INPUT_ERROR")
        self.assertEqual(run(single("length", INT, Const(text(5), "朝日!")), {}).outputs, {"r": 3})
        self.assertEqual(
            run(single("codepoint", INT, Const(text(5), "朝日!"), 1), {}).outputs, {"r": ord("日")}
        )

    def test_first_fault_and_no_partial_outputs(self):
        for first, second, status in [
            (("fdiv", 4, 0), ("add", MAX_INT, 1), "ZERO_DIVISION"),
            (("add", MAX_INT, 1), ("fdiv", 4, 0), "INTEGER_RANGE"),
        ]:
            mod = expression(
                [let("x", INT, *first, origin="first"), let("y", INT, *second)],
                [Port("x", INT), Port("y", INT)],
            )
            result = run(mod, {}, steps=1)
            self.assertEqual(
                (result.status, result.outputs, result.fault.origin), (status, {}, "first")
            )


class VerifierTests(unittest.TestCase):
    def test_invalid_shapes_and_types(self):
        t = array(INT, 2, 3)
        inputs = (Port("a", t),)
        source = expression([let("x", INT, "get", "a", 0, 0)], [Port("x", INT)], inputs)
        verify(source)
        for bad in (
            Type("Other"),
            Type("Int", True),
            array(INT, 0),
            array(INT, -1),
            array(INT, True),
            array(INT, 2, 3, 4, 5, 6),
            array(INT, 1024, 1024),
            text(0),
            word(0),
            word(33),
        ):
            with self.subTest(t=bad), self.assertRaises(ForgeError):
                verify(expression([let("r", bad, "fill", 0)], [Port("r", bad)]))
        for result, op, args in [
            (INT, "get", ("a", 1)),
            (t, "set", ("a", 0, 0, False)),
            (INT, "extent", ("a", 2)),
            (array(INT, 5), "reshape", ("a",)),
            (array(INT, 1, 2), "slice", ("a", 0, 1)),
            (t, "transpose", ("a",)),
            (array(INT, 4, 3), "concat", ("a", 1, "a")),
            (BOOL, "eq", (1, True)),
            (BOOL, "not", (0,)),
            (INT, "add", (False, 0)),
            (INT, "multiply", ("a", 1)),
            (t, "fill", ()),
            (INT, "pack", (8,)),
            (word(8), "bxor", (Const(word(8), 1), Const(word(16), 7))),
            (INT, "select", (True, 1, False)),
            (INT, "cast", (Const(word(8), 300),)),
        ]:
            broken = expression([let("r", result, op, *args)], [Port("r", result)], inputs)
            with self.subTest(op=op), self.assertRaises(ForgeError):
                verify(broken)

    def test_forward_leaked_and_duplicate_definitions(self):
        mod = guarded_divide()
        fn = mod.functions[0]
        head, skip, divide = fn.blocks
        for change in [
            replace(
                head,
                body=(let("z", INT, "add", "later", 1), let("later", INT, "add", 1, 2), *head.body),
            ),
            replace(head, body=(*head.body, *head.body)),
            replace(head, body=(*head.body, let("d", INT, "add", 2, 1))),
            replace(head, end=Branch("x", Edge("skip"), Edge("divide"))),
            replace(head, end=Branch(True, Edge("skip"), Edge("missing"))),
            replace(head, end=Edge("divide")),
            replace(head, end=Return((True,))),
            replace(head, end=Edge("divide", (0,))),
            replace(head, params=(Port("d", INT),)),
            replace(head, body=(replace(head.body[0], callee="guarded"),)),
        ]:
            with self.subTest(change=change), self.assertRaises(ForgeError):
                verify(Module("guarded", (replace(fn, blocks=(change, skip, divide)),)))
        illegal = replace(skip, end=Return(("q",)))
        with self.assertRaisesRegex(ForgeError, "forward reference"):
            verify(Module("guarded", (replace(fn, blocks=(head, illegal, divide)),)))

    def test_all_call_edges_including_dead_arms(self):
        fn = guarded_divide().functions[0]
        test, skip, divide = fn.blocks
        test = replace(test, end=Branch(False, Edge("skip"), Edge("divide")))

        def with_call(ins):
            branch = replace(skip, body=(ins,))
            return Module("guarded", (replace(fn, blocks=(test, branch, divide)),))

        for bad in [
            call("missing", (Port("t", INT),), 0, 1),
            call("guarded", (Port("t", INT),), False, 1),
            call("guarded", (Port("t", BOOL),), 0, 1),
            call("guarded", (Port("t", INT),), 0, 1),
        ]:
            with self.subTest(call=bad), self.assertRaises(ForgeError):
                run(with_call(bad), dict(x=5, d=3))

    def test_untrusted_structure_never_enters_evaluator(self):
        mod = balances()
        fn = mod.functions[0]
        for wrong in [
            None,
            {},
            replace(mod, version=True),
            replace(mod, version=1),
            replace(mod, functions=list(mod.functions)),
            replace(mod, entry="missing"),
            replace(mod, functions=(fn, fn)),
            replace(mod, functions=(replace(fn, entry=Edge("init", (0,))),)),
            replace(mod, functions=(replace(fn, inputs=(Port("bad!", INT),)),)),
            replace(mod, functions=(replace(fn, blocks=fn.blocks * 2),)),
        ]:
            with self.subTest(wrong=wrong), self.assertRaises(ForgeError):
                verify(wrong)
