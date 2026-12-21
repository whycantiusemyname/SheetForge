import io
import json
import os
import random
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from examples.ir_examples import balances, guarded_divide, histogram, transpose
from sheetforge.ir import ForgeError
from sheetforge.v2 import (
    BOOL,
    INT,
    Block,
    Const,
    Edge,
    Function,
    Module,
    Port,
    Return,
    run,
    text,
    word,
)
from sheetforge.v2.__main__ import main
from sheetforge.v2.codec import dumps, load, loads
from sheetforge.v2.legacy import lift
from tests.cases import cases
from tests.support import EXAMPLES

SAMPLES = EXAMPLES / "v2"


class TextForm(unittest.TestCase):
    def test_source_nul_is_a_controlled_cli_error(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            source = Path(tmp) / "bad.py"
            for raw in (b"\0", b"def f(): return 1\0", b"# x\0y\ndef f(): return 1"):
                source.write_bytes(raw)
                errors = io.StringIO()
                with redirect_stderr(errors):
                    self.assertEqual(main([str(source), "--check"]), 2)
                self.assertIn("NUL", errors.getvalue())

    def test_redirected_cli_keeps_unicode_ir_and_reports_published_workbook(self):
        with TemporaryDirectory(dir=EXAMPLES.parent) as tmp:
            source = Path(tmp) / "calc.py"
            source.write_text("def 𐐀(x: int): return x + 1", encoding="utf-8")
            source.with_suffix(".json").write_text('{"x":9}', encoding="utf-8")

            def invoke(*flags):
                result = subprocess.run(
                    [sys.executable, "-m", "sheetforge.v2", str(source), *flags],
                    cwd=EXAMPLES.parent,
                    env={**os.environ, "PYTHONIOENCODING": "ascii:strict"},
                    capture_output=True,
                    timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            self.assertEqual(loads(invoke("--ir").decode("utf-8")).entry, "𐐀")
            self.assertIn(b"Valid v2 module", invoke("--check"))
            target = Path(tmp) / "sample-🧪.xlsx"
            self.assertIn(b"Created", invoke("-o", str(target)))
            with ZipFile(target) as archive:
                self.assertIsNone(archive.testzip())

    def test_canonical_samples_and_every_converted_program(self):
        for mod in [balances(), histogram(), transpose(), guarded_divide()]:
            path = SAMPLES / (mod.entry + ".sfir")
            self.assertEqual(mod, load(path))
            self.assertEqual(dumps(mod), path.read_text(encoding="utf-8"))
        for case in cases(True):
            graph = lift(case.program)
            source = dumps(graph)
            restored = loads(source.replace("\n", "\r\n"))
            self.assertEqual(restored, graph)
            self.assertEqual(dumps(restored), source)

    def test_literals_comments_symbols_and_origins(self):
        string = ' # () \n\t"\\,@,🙂 中文 \0'
        target = text(60)
        values = (Const(target, string), Const(INT, -9), Const(BOOL, False), Const(word(8), 222))
        ports = tuple(Port(name, v.type) for name, v in zip("甲乙丙丁", values, strict=True))
        b = Block("入口", (), (), Return(values), origin='财务!A7 # "Δ"')
        m = Module("组合", (Function("组合", (), ports, Edge("入口"), (b,)),))
        code = "\n# sheet\n" + dumps(m).replace("module 2 组合", "module 2 组合 # entry")
        self.assertEqual(loads(code), m)
        self.assertEqual(run(loads(code), {}).outputs["甲"], string)

    def test_invalid_documents(self):
        src = dumps(balances())
        for data in [
            "",
            None,
            src + "EOF\n",
            src + "func x",
            src + "end",
            src.replace("module 2", "module 7"),
            src.replace("Int[3]", "Int[]"),
            src.replace("Int[3]", "Int[-1]"),
            src.replace("let empty", "let ##"),
            src.replace("opening: Int", "opening: Int<0>"),
            src.replace("branch more,", "branch more "),
            src.split("entry")[0],
            src.replace('"balance + change"', '"unclosed'),
            src.replace("jump test(", "jump does_not_exist("),
            src.replace("next_index: Int", "next_index: Bool"),
            "module 2 test\nfunc x() -> ()\nentry x()\n",
            src.replace("fill(0)", "fill(-)"),
            src.replace("fill(0)", "fill(9999999999999999999999999)"),
            src.replace("fill(0)", "fill(1.0)"),
            src.replace("let next_", "let !"),
        ]:
            with self.subTest(fragment=repr(data)[:40]), self.assertRaises(ForgeError):
                loads(data)
        with TemporaryDirectory(dir=EXAMPLES.parent, prefix="sheetforge-check-") as tmp:
            path = Path(tmp) / "invalid.sfir"
            path.write_bytes(b"\x88\x80")
            with self.assertRaises(ForgeError):
                load(path)

    def test_seeded_malformed_text_has_only_controlled_failures(self):
        r = random.Random(512)
        src = dumps(histogram())
        for _ in range(400):
            n = r.randrange(len(src))
            tail = r.choice(["", "=", ",", ":", "True", "[1]", "#", "->", "\x00", '"', "🧊"])
            raw = src[:n] + tail + src[n + r.randrange(4) :]
            try:
                restored = loads(raw)
            except ForgeError:
                continue
            self.assertEqual(loads(dumps(restored)), restored)

    def test_cli(self):
        def invoke(*args):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main(list(map(str, args)))
            return code, out.getvalue(), err.getvalue()

        path = SAMPLES / "balances.sfir"
        code, out, err = invoke(path, "--trace", 3)
        self.assertEqual((code, err), (0, ""))
        record = json.loads(out)
        self.assertEqual(record["outputs"], {"balances": [13, 18, 12], "closing": 12})
        self.assertEqual(len(record["events"]), 3)
        self.assertTrue(record["trace_truncated"])
        code, out, err = invoke(path, "--steps", 8)
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["status"], "STEP_LIMIT")
        self.assertIn("Valid v2", invoke(path, "--check")[1])
        self.assertEqual(loads(invoke(path, "--ir")[1]), balances())
        self.assertEqual(invoke(path, "--trace", -1)[0], 2)
        self.assertEqual(invoke(SAMPLES / "missing.sfir")[0], 2)
        code, out, err = invoke(EXAMPLES / "gcd.py", "--legacy")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["outputs"], {"result": 21})

    def test_larger_v2_json_roundtrip_and_legacy_limit(self):
        from sheetforge.inputs import read_text
        from sheetforge.v2.codec import load_json

        with TemporaryDirectory(dir=EXAMPLES.parent, prefix="sheetforge-check-") as tmp:
            path = Path(tmp) / "long.json"
            payload = {"items": [9_999_999] * 65_536}
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaises(ForgeError):
                read_text(path)
            self.assertEqual(load_json(path), payload)
            path.write_text('{"x":1,"x":2}', encoding="utf-8")
            with self.assertRaises(ForgeError):
                load_json(path)
