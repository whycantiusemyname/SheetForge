"""Handoff acceptance cases: new syntax must run through the same general pipeline."""

import random
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sheetforge.ir import ForgeError
from sheetforge.v2 import Machine, compile_python
from sheetforge.v2.book import export
from sheetforge.v2.codec import dumps, loads
from sheetforge.v2.diagnostics import cost, diagnostic
from sheetforge.v2.layout import Unsupported, elements
from sheetforge.v2.plan import plan
from sheetforge.v2.types import bind
from tests.formula_probe import Probe

STACK_ORDER = """def stack_order(x: int, y: int):
    a = []
    a.append(x)
    a.append(y)
    return len(a), a.pop(), len(a), a.pop(), len(a)
"""
STACK = """def stack(a: "Int[4]"):
    out = []
    for x in a:
        if x > 0:
            out.append(x)
    if len(out) > 0:
        last = out.pop()
        return last, len(out)
    return 0, len(out)
"""
UPDATE = """def update(a: "Int[129]", i: int, j: int, v: int):
    a[i] = v
    return a[j]
"""
STACK_WRITE = """def f(i: int, x: int, y: int):
    a = []
    a.append(x)
    a.append(y)
    a[i] += a.pop()
    return a[0], len(a)
"""
TOTAL = """def total(prices: "Int[4]", threshold: int):
    amount = 0
    for price in prices:
        if price >= threshold:
            amount += price
    return amount
"""


ESCAPES = """def f(flag: bool):
    s = "_x0041_" if flag else "!"
    return s, len(s), s == "A", "_x000D_", "_x56DB_", "FILTER(", "$A$1", "_xlfn.A"
"""


class HandoffFeatures(unittest.TestCase):
    def test_list_capacity_follows_the_helper_return_type(self):
        for name in ("reversed", "enumerate", "zip"):
            args = "a, a" if name == "zip" else "a"
            params = 'a: "Int[2]", b: "Int[2]"' if name == "zip" else 'a: "Int[2]"'
            source = f"""def f():
    a = [1, 2]
    out = []
    for x in {name}({args}):
        out.append(x)
    return len(out), out[-1]

def {name}({params}):
    return [10, 20, 30]
"""
            with self.subTest(name=name):
                module, _ = self.compare(source, [{}])
                self.assertEqual(list(Machine(module).run({}).outputs.values()), [3, 30])

    def compare(self, source, batches, *, steps=None):
        module = compile_python(source)
        self.assertEqual(module, loads(dumps(module)))
        with TemporaryDirectory(prefix="sheetforge-check-", dir=Path(__file__).parents[1]) as root:
            destination = Path(root) / "test.xlsx"
            grid = export(module, batches[0], destination, steps=steps)
            probe = Probe(destination)
            for values in batches:
                edits = {}
                for region in grid.inputs:
                    port = region.port
                    flat = elements(bind(port.type, values[port.name], port.name))
                    edits.update(zip(region.cells(), flat, strict=True))
                result = Machine(module).run(values, **({"steps": steps} if steps else {}))
                probe.calculate(edits)
                self.assertEqual(probe.get("Run", "C4"), result.status, values)
                for region in grid.outputs:
                    p = region.port
                    expected = (
                        elements(bind(p.type, result.outputs[p.name], p.name))
                        if result.status == "RETURNED"
                        else ("",) * p.type.size
                    )
                    actual = tuple(probe.get("Run", cell) for cell in region.cells())
                    self.assertEqual(actual, expected, values)
                    for a, b in zip(actual, expected, strict=True):
                        if type(b) is bool:
                            self.assertIs(type(a), bool)
            self.assertEqual(len(probe.formulas), grid.count)
            return module, grid

    def test_any_all_bool_and_integer(self):
        for kind, vectors in [
            ("Int", [[0, -1, 0], [1, 2, 3], [0, 0, 0]]),
            ("Bool", [[True, False, True], [True] * 3, [False] * 3]),
        ]:
            m, _ = self.compare(
                f'def f(a: "{kind}[3]"):\n return any(a), all(a)', [{"a": a} for a in vectors]
            )
            for a in vectors:
                self.assertEqual(list(Machine(m).run({"a": a}).outputs.values()), [any(a), all(a)])

    def test_reversed_and_live_alias_updates(self):
        src = 'def f(a: "Int[3]"):\n n=0\n for x in reversed(a):\n  n=n*10+x\n return n'
        m, _ = self.compare(src, [{"a": [1, 2, 3]}, {"a": [3, 0, 1]}])
        self.assertEqual(Machine(m).run({"a": [1, 2, 3]}).outputs, {"n": 321})
        self.compare(
            'def f(a:"Int[3]"):\n b=a\n n=0\n for x in reversed(a):\n  b[0]=7\n  n=n*10+x\n return n,a',
            [{"a": [1, 2, 3]}],
        )

    def test_slice_clipping_copy_and_bounds(self):
        self.compare(
            'def f(a:"Int[4]"):\n b=a[-3:-1]\n b[0]=9\n return a,b',
            [{"a": [1, 2, 3, 4]}, {"a": [0] * 4}],
        )
        self.compare('def f(a:"Int[4]"):\n return a[-99:99]', [{"a": [1, 2, 3, 4]}])
        for expression in ("a[0:0]", "a[::2]", "a[1:n]"):
            with self.assertRaises(ForgeError):
                compile_python(f'def f(a:"Int[4]",n:int):\n return {expression}')

    def test_comprehension_shadows_list_metadata_only_inside_its_body(self):
        program = """def f():
    a = []
    a.append(7)
    b = [EXPR for a in ITEMS]
    return b, len(a), a.pop()
"""
        text = program.replace("EXPR", "len(a)").replace("ITEMS", '["xx", "zz"]')
        self.assertEqual(
            list(Machine(compile_python(text)).run({}).outputs.values()), [[2, 2], 1, 7]
        )
        numbers = program.replace("ITEMS", "[2,3]")
        mod, _ = self.compare(numbers.replace("EXPR", "a+1"), [{}])
        self.assertEqual(list(Machine(mod).run({}).outputs.values()), [[3, 4], 1, 7])
        for bad in ("len(a)", "a.pop()"):
            with self.assertRaises(ForgeError):
                compile_python(numbers.replace("EXPR", bad))

    def test_comprehensions_scope_and_overflow(self):
        m, _ = self.compare(
            'def f(a:"Int[3]"):\n x=9\n b=[x*x for x in a]\n return b,x',
            [{"a": [-2, 0, 3]}, {"a": [9999999, 0, 0]}],
        )
        self.assertEqual(Machine(m).run({"a": [-2, 0, 3]}).outputs, {"b": [4, 0, 9], "x": 9})
        self.compare("def f(x:int):\n return [i+x for i in range(4,-1,-2)]", [{"x": 3}])
        for expr in ("[x for x in a if x>0]", "[x for x in range(0)]", "[x for x in range(n)]"):
            with self.assertRaises(ForgeError):
                compile_python(f'def f(a:"Int[3]",n:int):\n return {expr}')

    def test_shadowed_helpers_keep_existing_resolution(self):
        self.compare(
            'def f(a:"Int[3]"):\n return any(a)\ndef any(a:"Int[3]"):\n return a[0]',
            [{"a": [7, 0, 0]}],
        )

    def test_text_identity_boundaries_quotes_and_empty(self):
        strings = [
            "",
            "A",
            "x" * 40,
            "x" * 41,
            "x" * 128,
            "=1+1",
            '"quoted"',
            "'",
            "001",
            " a ",
            "A",
            "a",
        ]
        self.compare('def f(s:"Text<128>"):\n return s,len(s)', [{"s": s} for s in strings])
        with self.assertRaises(Unsupported):
            plan(compile_python('def f(s:"Text<129>"):\n return s'))

    def test_text_concat_select_chr_and_ord(self):
        source = 'def f(s:"Text<40>",n:int):\n t=s+chr(n)\n return t,len(t),t=="Ab"'
        self.compare(
            source, [{"s": s, "n": n} for s in ("A", "a", '"') for n in (32, 98, 126, 31, 127)]
        )
        self.compare(
            'def f(flag:bool):\n return "yes" if flag else "no"', [{"flag": True}, {"flag": False}]
        )
        self.compare(
            'def f(s:"Text<8>",flag:bool):\n t=s if flag else ""\n return t,len(t)',
            [{"s": '"1"', "flag": True}, {"s": "a", "flag": False}],
        )
        self.compare(
            'def f(s:"Text<8>",i:int):\n return chr(ord(s[i]))',
            [{"s": "Ab", "i": i} for i in (0, 1, -1, 2, -3)],
        )

    def test_text_branch_capacity_and_annotated_locals(self):
        self.compare(
            'def f(flag:bool):\n if flag:\n  return "yes"\n return "no"',
            [{"flag": True}, {"flag": False}],
        )
        self.compare(
            'def f(s:"Text<8>",flag:bool):\n t: "Text<10>" = ""\n if flag:\n  t=s+"!"\n else:\n  t="C9"\n return t',
            [{"s": "ab", "flag": True}, {"s": "abc", "flag": False}],
        )
        self.compare(
            'def f(s:"Text<8>",flag:bool) -> "Text<12>":\n return s+"!" if flag else ""',
            [{"s": "ab", "flag": True}, {"s": "abc", "flag": False}],
        )
        with self.assertRaises(ForgeError):
            compile_python('def f(s:"Text<8>") -> "Text<2>":\n return s')

    def test_text_literal_survives_excel_and_writer_escapes(self):
        self.compare(ESCAPES, [{"flag": x} for x in (True, False, True)])
        for value in ('x"FILTER("_x0041_', "SORT(MAP(SEQUENCE(XLOOKUP(", "_x005F_x0041_", "$"):
            self.compare(f"def f(): return {value!r}", [{}])
        with TemporaryDirectory(dir=".") as root:
            path = Path(root) / "escaped.xlsx"
            export(compile_python('def f(s:"Text<32>"): return s'), {"s": "_x0041_"}, path)
            probe = Probe(path)
            probe.calculate({})
            self.assertEqual(probe.get("Run", "C12"), "_x0041_")

    def test_text_invalid_edit_and_recovery(self):
        with TemporaryDirectory(dir=".") as root:
            g = export(
                compile_python('def f(s:"Text<128>"):\n return s'),
                {"s": "a"},
                Path(root) / "text.xlsx",
            )
            p = Probe(Path(root) / "text.xlsx")
            for value, status in [
                ("x" * 129, "INPUT_ERROR"),
                ("中文", "INPUT_ERROR"),
                ("\t", "INPUT_ERROR"),
                ("a\nb", "INPUT_ERROR"),
                ("\x7f", "INPUT_ERROR"),
                (" ~", "RETURNED"),
                (1, "INPUT_ERROR"),
                ("=1+1", "RETURNED"),
                ("", "RETURNED"),
                (None, "RETURNED"),
            ]:
                p.calculate({"C8": value})
                self.assertEqual(p.get("Run", "C4"), status)
                self.assertEqual(
                    p.get("Run", g.outputs[0].cells()[0]),
                    "" if status != "RETURNED" or value is None else value,
                )
            self.assertLessEqual(max(len(r.value) for r in g.rows), 4096)

    def test_write_read_optimization_and_first_error(self):
        arrays = list(range(129))
        batches = [
            {"a": arrays, "i": i, "j": j, "v": 40}
            for i, j in ((1, 1), (1, 2), (-1, 128), (129, 2), (1, 129), (-130, 2))
        ]
        _, g = self.compare(UPDATE, batches)
        self.assertLess(g.count, 404)
        self.assertLess(g.count, 300)
        # Different samples produce the same formula graph and result layout.
        with TemporaryDirectory(dir=".") as root:
            a = export(compile_python(UPDATE), batches[0], Path(root) / "a.xlsx")
            b = export(compile_python(UPDATE), batches[1], Path(root) / "b.xlsx")
            self.assertEqual(a, b)
        self.compare(
            'def f(a:"Int[129]",i:int,j:int,v:int):\n b=a\n a[i]=v\n a[j]=v+1\n return b[i],a[j],a',
            batches,
        )

    def test_bounded_lists_filter_empty_and_recovery(self):
        r = random.Random(20261220)
        batches = [{"a": a} for a in ([-2, 4, 0, 7], [-1] * 4, [1, 2, 3, 4])]
        batches += [{"a": [r.randrange(-3, 4) for _ in range(4)]} for _ in range(20)]
        m, _ = self.compare(STACK, batches)
        for v in batches:
            positives = [x for x in v["a"] if x > 0]
            expected = [positives[-1], len(positives) - 1] if positives else [0, 0]
            self.assertEqual(list(Machine(m).run(v).outputs.values()), expected)
        self.compare(
            "def f(a:int):\n out=[]\n out.append(a)\n x=out.pop()\n out.append(7)\n return out[-1],len(out),x",
            [{"a": 3}, {"a": 0}],
        )
        self.compare(
            "def f(i:int):\n out=[]\n out.append(8)\n out.pop()\n return out[i]",
            [{"i": 0}, {"i": -1}],
        )
        self.compare("def f():\n out=[]\n return out.pop()", [{}])

    def test_list_length_is_a_value_at_the_point_of_evaluation(self):
        rows = [dict(x=x, y=y) for x, y in [(8, 2), (-3, 0), (5, 5)]]
        for steps in (None, 1):
            module, _ = self.compare(STACK_ORDER, rows, steps=steps)
            for row in rows:
                a = [row["x"], row["y"]]
                expected = [len(a), a.pop(), len(a), a.pop(), len(a)]
                self.assertEqual(list(Machine(module).run(row).outputs.values()), expected)
        prefix = STACK_ORDER.split("    return")[0]
        for expression, expected in [
            ("len(a) + a.pop()", 4),
            ("[len(a), a.pop(), len(a)]", [2, 2, 1]),
            ("[a.pop() for i in range(2)]", [2, 8]),
            ("[a.pop()] * 2", [2, 2]),
        ]:
            module, _ = self.compare(prefix + "    return " + expression, rows)
            self.assertEqual(list(Machine(module).run(rows[0]).outputs.values()), [expected])

    def test_comprehension_pops_once_per_row_then_repeats_the_scalar(self):
        prefix = STACK_ORDER.split("    return")[0]
        rows = [dict(x=8, y=2), dict(x=-3, y=0)]
        module, _ = self.compare(
            prefix + "    return [[a.pop()] * 3 for i in range(2)], len(a)", rows
        )
        for row in rows:
            a = [row["x"], row["y"]]
            expected = [[[a.pop()] * 3 for _ in range(2)], len(a)]
            self.assertEqual(list(Machine(module).run(row).outputs.values()), expected)
        self.compare(prefix + "    return [[a.pop()] * 2 for i in range(3)]", rows)
        with self.assertRaisesRegex(ForgeError, "pop"):
            compile_python(prefix + "    return [[a.pop()] * 129 for i in range(2)]")

    def test_augmented_store_rechecks_live_length_after_pop(self):
        rows = [dict(i=i, x=7, y=9) for i in (-1, 1, -2, 0, 2, -3, -1)]
        module, _ = self.compare(STACK_WRITE, rows)
        for row in rows:
            a = [row["x"], row["y"]]
            result = Machine(module).run(row)
            try:
                a[row["i"]] += a.pop()
            except IndexError:
                self.assertEqual((result.status, result.outputs), ("INDEX_ERROR", {}))
            else:
                self.assertEqual(list(result.outputs.values()), [a[0], len(a)])

    def test_augmented_store_evaluates_index_only_once(self):
        source = STACK_WRITE.replace("a[i]", "a[a.pop()]").replace(
            "a.append(y)", "a.append(y)\n    a.append(i)"
        )
        module, _ = self.compare(source, [dict(i=i, x=7, y=9) for i in (-1, 1, 0)])
        result = Machine(module).run(dict(i=-1, x=7, y=9))
        self.assertEqual(list(result.outputs.values()), [18, 1])

    def test_bounded_list_rejections_and_unknown_capacity(self):
        for body in (
            "out=[]\n while n>0:\n  out.append(n)\n  n-=1\n return len(out)",
            "out=[]\n out.append(True)\n return len(out)",
            "out=[]\n b=out\n return 0",
            "out=[]\n return out",
            "out=[]\n out.append(3)\n return out.pop(0)",
        ):
            with self.assertRaises(ForgeError):
                compile_python("def f(n:int):\n " + "\n ".join(body.splitlines()))

    def test_rank_three_four_layout_indices_and_writes(self):
        a = [[[0, 1], [2, 3]], [[4, 5], [6, 7]]]
        m, g = self.compare(
            'def f(a:"Int[2,2,2]",i:int):\n a[1][0][1]=i\n return a,a[-1][0][1]',
            [{"a": a, "i": 9}, {"a": a, "i": -3}],
        )
        self.assertEqual((g.inputs[0].height, g.inputs[0].width), (4, 2))
        self.compare(
            'def f(a:"Int[2,2,2]",i:int,j:int,k:int):\n return a[i][j][k]',
            [
                {"a": a, "i": i, "j": j, "k": k}
                for i, j, k in ((1, 0, 1), (-1, -1, -1), (2, 0, 0), (0, 2, 0), (0, 0, 2))
            ],
        )
        self.compare(
            'def f(a:"Bool[1,2,1,2]"):\n return a', [{"a": [[[[True, False]], [[False, True]]]]}]
        )
        with self.assertRaises(ForgeError):
            plan(compile_python('def f(a:"Int[1,1,65]"):\n return a'))

    def test_diagnostics_and_unfamiliar_program(self):
        _, g = self.compare(
            TOTAL, [{"prices": [8, 12, 20, 5], "threshold": n} for n in (10, 20, 21)]
        )
        info = cost(g)
        self.assertEqual(
            info["helper_formulas"] + info["result_formulas"] + info["bitmap_formulas"], g.count
        )
        self.assertEqual(g.count, 30)
        try:
            compile_python("def f(a:int):\n return import_os(a)")
        except ForgeError as exc:
            self.assertEqual(diagnostic(exc)["line"], 2)
        else:
            self.fail("Expected a source-positioned rejection")

    def test_generic_diamond(self):
        root = Path(__file__).parents[1]
        m = compile_python((root / "examples/v2/diamond.py").read_text())
        for n, count in ((0, 1), (1, 4), (10, 40)):
            self.assertEqual(sum(map(sum, Machine(m).run({"radius": n}).outputs["matrix"])), count)
        self.assertEqual(Machine(m).run({"radius": 11}).status, "ASSERTION_FAILED")
