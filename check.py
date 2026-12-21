# /// script
# requires-python = ">=3.12,<3.15"
# dependencies = [
#   "XlsxWriter==3.2.9",
#   "pywin32==311; sys_platform == 'win32'",
# ]
# ///
"""One command for portable verification plus any installed native engines."""

import argparse
import hashlib
import json
import platform
import sys
import traceback
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from tests.cases import cases
from tests.generated import SEED

ROOT = Path(__file__).resolve().parent


def source_fingerprint():
    """Match a report to tested files across archives and line-ending settings."""
    digest = hashlib.sha256()
    files = [
        ROOT / "check.py",
        ROOT / "verify_qr.py",
        ROOT / "verify_qr_excel.py",
        ROOT / "verify_handoff.py",
        ROOT / "requirements.txt",
    ]
    for folder in ("sheetforge", "tests", "examples"):
        files.extend((ROOT / folder).rglob("*.py"))
    files.extend((ROOT / "examples").rglob("*.json"))
    files.extend((ROOT / "examples").rglob("*.sfir"))
    for ext in ("html", "css", "js", "woff2"):
        files.extend((ROOT / "sheetforge").rglob("*." + ext))
    for path in sorted(files):
        name = path.relative_to(ROOT).as_posix().encode("utf-8")
        content = path.read_bytes().replace(b"\r\n", b"\n")
        digest.update(name + b"\0" + content + b"\0")
    return digest.hexdigest()


def excel_unavailable():
    if sys.platform != "win32":
        return "requires Windows with desktop Excel"
    try:
        import winreg
        from importlib.util import find_spec

        if find_spec("win32com") is None:
            return "install pywin32==311 to enable Excel"
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Excel.Application\CLSID"):
            return None
    except FileNotFoundError:
        return "Excel COM is not registered"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--portable", action="store_true", help="do not start desktop engines")
    parser.add_argument("--require-excel", action="store_true", help="fail if Excel cannot run")
    parser.add_argument(
        "--require-calc", action="store_true", help="fail if LibreOffice cannot run"
    )
    parser.add_argument(
        "--extended", action="store_true", help="extra seeded edits and maximum sizes"
    )
    parser.add_argument(
        "--report", type=Path, help="save the verification summary to a new JSON file"
    )
    args = parser.parse_args(argv)
    if args.portable and (args.require_excel or args.require_calc):
        parser.error("--portable conflicts with required engines")
    if args.report and args.report.exists():
        parser.error("--report requires a new file name")
    if args.report and (not args.report.parent.is_dir() or args.report.suffix.lower() != ".json"):
        parser.error("--report expects a .json file inside an existing folder")
    try:
        import xlsxwriter
    except ImportError:
        parser.error("Use uv run check.py or install requirements.txt first.")

    from tests.calc import check_calc, locate_calc
    from tests.excel import check_excel

    start = perf_counter()
    report = {
        "source_sha256": source_fingerprint(),
        "python": platform.python_version(),
        "xlsxwriter": xlsxwriter.__version__,
        "seed": SEED,
        "extended": args.extended,
    }
    print("SheetForge checks", flush=True)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), top_level_dir=str(ROOT))
    tests = unittest.TextTestRunner(verbosity=1).run(suite)
    ok = tests.wasSuccessful()
    report["portable"] = {"tests": tests.testsRun, "passed": ok, "skipped": len(tests.skipped)}
    programs = list(cases(args.extended))
    for name, required in (("Excel", args.require_excel), ("Calc", args.require_calc)):
        reason = "disabled by --portable" if args.portable else None
        try:
            if not reason:
                if name == "Excel":
                    reason = excel_unavailable()
                else:
                    executable = locate_calc()
                    if not executable:
                        reason = "LibreOffice executable missing"
            if reason:
                print(f"{name} {'REQUIRED BUT UNAVAILABLE' if required else 'SKIP'} ({reason})")
                report[name] = {"skipped": reason, "required": required}
                ok = ok and not required
                continue
            with TemporaryDirectory(prefix="sheetforge-check-", dir=ROOT) as folder:
                if name == "Excel":
                    metrics = check_excel(Path(folder), programs)
                else:
                    metrics = check_calc(Path(folder), programs, executable)
            report[name] = metrics
            print(
                f"{name} PASS  {metrics['runs']} runs, {metrics['executed_steps']} executed steps, "
                f"{metrics['workbooks']} workbooks",
                flush=True,
            )
        except Exception as exc:
            traceback.print_exc()
            report[name] = {"failed": type(exc).__name__}
            ok = False
    report["passed"] = ok
    report["elapsed_s"] = round(perf_counter() - start, 2)
    if args.report:
        try:
            with args.report.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2, ensure_ascii=False)
                output.write("\n")
        except OSError as exc:
            parser.error(f"Could not save the report. {exc}")
    print(f"{'PASS' if ok else 'FAIL'} in {report['elapsed_s']} seconds", flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
