"""Small v2-only XLSX matrix checked against LibreOffice Calc's recalculated caches."""
import argparse
from collections import Counter
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT=next(p for p in Path(__file__).resolve().parents if (p/"sheetforge"/"v2").is_dir())
sys.path.insert(0,str(ROOT))
from sheetforge.v2 import Machine,compile_python
from sheetforge.v2.book import export
from sheetforge.v2.layout import elements
from sheetforge.v2.types import bind

MAIN="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PCK="{http://schemas.openxmlformats.org/package/2006/relationships}"

def fixtures():
    yield "guards","def f(x:int,d:int):\n assert d!=0\n return x//d,x%d,x<d",[
        {"x":x,"d":d} for x,d in [(-7,3),(7,-3),(0,2),(5,0),(4,2)]],None
    yield "lazy","def f(flag:bool,x:int,d:int):\n if flag:\n  return x//d,x>0\n return 7,False",[
        {"flag":b,"x":9,"d":d} for b,d in [(False,0),(True,0),(True,4)]],None
    yield "defer",'def f(a:"Int[129]",i:int,j:int,v:int):\n a[i]=v\n return a[j],a[i]',[
        {"a":list(range(129)),"i":i,"j":j,"v":42} for i,j in [(7,7),(7,8),(-1,-1),(129,0),(0,129)]],None
    yield "tensor",'def f(a:"Bool[1,2,1,2]",flag:bool,i:int):\n if flag:\n  a[0][-1][0][i]=True\n return a,a[0][-1][0][i]',[
        {"a":[[[[True,False]],[[False,False]]]],"flag":f,"i":i} for f,i in [(True,0),(False,1),(True,-1),(True,2)]],None
    yield "bounded","def f(x:int,d:int):\n n=0\n while x>0:\n  n+=8//d\n  x-=1\n return n",[
        {"x":x,"d":d} for x,d in [(2,2),(7,2),(1,0),(0,0)]],10
    yield "literal",'def f(flag:bool):\n s="_x0041_" if flag else "FILTER("\n return s,len(s),s=="A"',[
        {"flag":b} for b in (True,False)],None
    yield "text",'def f(s:"Text<8>", n:int):\n return s+chr(n),len(s),s=="A"',[
        {"s":s,"n":n} for s,n in [("_x0041_",33),("=1+1",126),("",65),("A",31),("A",32)]],None
    yield "capacity",'def f(x:int):\n a=[x,2]\n out=[]\n for y in reversed(a):\n  out.append(y)\n return len(out),out[-1],out[0]\n\ndef reversed(a:"Int[2]"):\n return [a[0],20,30]',[
        {"x":x} for x in (8,-5)],None
    yield "scope",'def f(x:int):\n a=[x+1,x+2,x+3]\n b=[x for x in a]\n return b,x',[
        {"x":x} for x in (0,-5,9999999)],None

def unescape(s):
    return re.sub(r"_x([0-9a-fA-F]{4})_",lambda m:chr(int(m[1],16)),s)

def read_run(path):
    with ZipFile(path) as z:
        root=ET.fromstring(z.read("xl/workbook.xml"))
        tab=next(s for s in root.find(MAIN+"sheets") if s.get("name")=="Run")
        links=ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        target=next(a.attrib["Target"] for a in links.findall(PCK+"Relationship") if a.get("Id")==tab.attrib[REL+"id"])
        part=target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl",target))
        def rich(node):
            return unescape("".join(t.text or "" for t in node.iter(MAIN+"t")))
        strings=[rich(x) for x in ET.fromstring(z.read("xl/sharedStrings.xml"))] if "xl/sharedStrings.xml" in z.namelist() else []
        cells={}
        for c in ET.fromstring(z.read(part)).iter(MAIN+"c"):
            v,t=c.findtext(MAIN+"v"),c.get("t","n")
            if t=="e": result=("EXCEL_ERROR",v)
            elif t=="inlineStr":result=rich(c)
            elif not v:result=""
            elif t=="s":result=strings[int(v)]
            elif t=="b":result=v=="1"
            elif t=="n":result=float(v)
            else:result=unescape(v)
            cells[c.attrib["r"]]=result
        return cells

def run(root,soffice,prepare_only):
    jobs=[]
    for name,code,batch,steps in fixtures():
        m=compile_python(code);vm=Machine(m);opts={} if steps is None else {"steps":steps}
        for i,values in enumerate(batch):
            p=root/f"{name}_{i}.xlsx";g=export(m,values,p,**opts)
            r=vm.run(values,**opts);expect={"C4":r.status}
            for region in g.outputs:
                port=region.port
                v=elements(bind(port.type,r.outputs[port.name],port.name)) if r.status=="RETURNED" else ("",)*port.type.size
                expect.update(zip(region.cells(),v,strict=True))
            jobs.append((p,expect))
    print("Prepared",len(jobs),"pure-v2 XLSX variants:",dict(Counter(x["C4"] for _,x in jobs)),flush=True)
    if prepare_only:return
    out=root/"recalculated";out.mkdir()
    base=[soffice,"-env:UserInstallation="+(root/"profile").as_uri(),"--headless"]
    version=subprocess.check_output([*base,"--version"],text=True,errors="replace",timeout=30).strip()
    converted=subprocess.run([*base,"--convert-to","xlsx:Calc MS Excel 2007 XML","--outdir",str(out),*(str(p) for p,_ in jobs)],
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors="replace",check=True,timeout=120)
    failures=[]
    for p,wanted in jobs:
        dest=out/p.name
        if not dest.is_file():
            failures.append(f"{p.name}: missing recalculated file");continue
        got=read_run(dest)
        for cell,w in wanted.items():
            a=got.get(cell,"")
            if a!=w or (isinstance(a,bool) and not isinstance(w,bool)):
                failures.append(f"{p.name}!{cell}: expected {w!r}, got {a!r}")
    if failures:
        print("\n".join(failures[:30]),file=sys.stderr)
        print(converted.stdout[-1600:],file=sys.stderr)
        raise SystemExit(f"{version}: {len(failures)} Run-cell differences")
    print(f"{version}: all {len(jobs)} v2 workbook variants passed.")

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--soffice",default=shutil.which("soffice") or shutil.which("libreoffice"))
    parser.add_argument("--prepare-only",action="store_true")
    args=parser.parse_args()
    if not (args.soffice or args.prepare_only):parser.error("Install libreoffice-calc or pass --soffice.")
    with TemporaryDirectory(prefix="sheetforge-v2-calc-") as d:
        run(Path(d).resolve(),args.soffice,args.prepare_only)
if __name__=="__main__":main()


