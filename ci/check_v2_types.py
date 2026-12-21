"""LibreOffice logical semantics: add native TYPE/ISLOGICAL observers to test-only XLSX copies."""
import argparse
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile
try:
    from .check_v2_calc import MAIN,fixtures,read_run,Machine,compile_python,export,elements,bind
except ImportError:
    from check_v2_calc import MAIN,fixtures,read_run,Machine,compile_python,export,elements,bind

ET.register_namespace("", MAIN[1:-1])
RUN="xl/worksheets/sheet1.xml"

def append_witnesses(source,destination,targets):
    """Instrument a throwaway workbook, preserving all original Run formula/input cells."""
    with ZipFile(source) as first,ZipFile(destination,"w") as second:
        tree=ET.fromstring(first.read(RUN)); rows=tree.find(MAIN+"sheetData")
        checks={}
        def formula(row,addr,body,cache=999):
            c=ET.SubElement(row,MAIN+"c",{"r":addr})
            ET.SubElement(c,MAIN+"f").text=body
            # Cache absent: native Calc must evaluate the observer.
        def witness(n,ref,kind):
            row=ET.SubElement(rows,MAIN+"row",{"r":str(n)})
            if kind.startswith("control"):
                formula(row,f"P{n}",ref)
                ref=f"P{n}"
            formula(row,f"Q{n}",f"ISLOGICAL({ref})")
            formula(row,f"R{n}",f"TYPE({ref})")
            checks[ref]=(kind,f"Q{n}",f"R{n}")
        for n,target in enumerate(targets,300):
            witness(n,target,"v2")
        for n,(source_formula,kind) in enumerate((("TRUE()","control_logical"),("FALSE()","control_logical"),("1","control_numeric"),("0","control_numeric")),400):
            witness(n,source_formula,kind)
        tree.find(MAIN+"dimension").set("ref","A1:R403")
        for entry in first.infolist():
            second.writestr(entry,ET.tostring(tree,encoding="utf-8",xml_declaration=True) if entry.filename==RUN else first.read(entry.filename))
    return checks

def run(root,exe,prepare):
    jobs=[]
    for name,code,data,steps in fixtures():
        module=compile_python(code);vm=Machine(module); opts={} if steps is None else {"steps":steps}
        for i,input_ in enumerate(data):
            result=vm.run(input_,**opts)
            if result.status!="RETURNED" or not any(p.type.element.kind=="Bool" for p in vm.main.outputs):
                continue
            original=root/"original.xlsx"
            grid=export(module,input_,original,**opts)
            refs=[c for region in grid.outputs if region.port.type.element.kind=="Bool" for c in region.cells()]
            instrument=root/f"{name}_{i}.xlsx"
            targets=append_witnesses(original,instrument,refs)
            original.unlink()
            jobs.append((instrument,targets))
    print(f"Prepared {sum(len(q)-4 for _,q in jobs)} typed v2 Bool witnesses in {len(jobs)} XLSX variants.",flush=True)
    if prepare:return
    recalc=root/"recalculated";recalc.mkdir()
    base=[exe,"-env:UserInstallation="+(root/"profile").as_uri(),"--headless"]
    ver=subprocess.check_output([*base,"--version"],text=True,errors="replace",timeout=30).strip()
    out=subprocess.run([*base,"--convert-to","xlsx:Calc MS Excel 2007 XML","--outdir",str(recalc),*(str(p) for p,_ in jobs)],
        check=True,text=True,errors="replace",stderr=subprocess.STDOUT,stdout=subprocess.PIPE,timeout=120)
    counts=Counter();fail=[]
    for job,targets in jobs:
        path=recalc/job.name
        if not path.is_file():
            fail.append(f"{job.name}: output missing");continue
        cells=read_run(path)
        for ref,(kind,logic,typ) in targets.items():
            actual=(cells.get(logic),cells.get(typ))
            expected=(False,8) if kind=="control_numeric" else (True,8)
            # Calc TYPE(cell) reports 8 for a formula; ISLOGICAL checks its result.
            counts[(kind,type(cells.get(ref)).__name__,repr(actual))]+=1
            if actual!=expected:
                fail.append(f"{job.name}!{ref} {kind}: ISLOGICAL/TYPE got {actual!r}, expected {expected!r}")
    print(ver,"native TYPE/ISLOGICAL and serialized cache observations:")
    for key,n in sorted(counts.items()):print(n,*key)
    if fail:
        print("\n".join(fail[:40]),file=sys.stderr)
        print(out.stdout[-900:],file=sys.stderr)
        raise SystemExit(f"{len(fail)} native logical-type differences.")
if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--soffice",default=shutil.which("soffice") or shutil.which("libreoffice"))
    p.add_argument("--prepare-only",action="store_true")
    a=p.parse_args()
    if not (a.soffice or a.prepare_only):p.error("LibreOffice Calc is required.")
    with TemporaryDirectory(prefix="sheetforge-v2-native-type-") as d:run(Path(d).resolve(),a.soffice,a.prepare_only)


