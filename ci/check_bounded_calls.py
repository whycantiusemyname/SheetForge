"""Bounded nested helper / alias / first-fault regression matrix."""
import sys,json,random,time,copy
from pathlib import Path
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from sheetforge.v2 import compile_python,Machine
from sheetforge.v2.book import export
from sheetforge.v2.layout import elements
from sheetforge.v2.types import bind
from tests.formula_probe import Probe
started=time.perf_counter();stats={"sources":0,"books":0,"runs":0,"cpython":0};bad=[];statuses={}
R=random.Random(281221)
with TemporaryDirectory(prefix="sf-deep-calls-") as td:
 for variant in range(8):
  expr=["10//d","d+k","(k+1)//d","(d if k==0 else 7//d)"][variant%4]
  check="assert k!=1" if variant>=4 else "assert k<3"
  code=f'''def f(x:int,n:int,d:int,flag:bool):
 a=[x,2,3]
 old=a[:]
 t=0
 for k in range(3):
  if k==n:
   continue
  a=h(a,d,flag,k)
  t+=a[k]
  if flag and t>9:
   break
 return a,old,t
def h(a:"Int[3]",d:int,flag:bool,k:int):
 b=a[:]
 if flag:
  b[k]+=c(d,k)
 else:
  b[2-k]+=c(d,k)
 return b
def c(d:int,k:int):
 {check}
 if k==0:
  return d
 return {expr}
'''
  m=compile_python(code);vm=Machine(m);ns={};exec(code,ns);stats["sources"]+=1
  inputs=[dict(x=x,n=n,d=d,flag=f) for x,n,d,f in [(R.randrange(-5,6),R.randrange(-1,4),R.randrange(0,4),bool(R.randrange(2))) for _ in range(48)]]
  oracles=[]
  for inp in inputs:
   try:oracles.append(("RETURNED",ns["f"](**copy.deepcopy(inp))))
   except (AssertionError,ZeroDivisionError) as e:oracles.append(({AssertionError:"ASSERTION_FAILED",ZeroDivisionError:"ZERO_DIVISION"}[type(e)],None))
  for limit in (1,2,3,5,9,17,33,65):
   p=Path(td)/f"v{variant}-s{limit}.xlsx";g=export(m,inputs[0],p,steps=limit);q=Probe(p);stats["books"]+=1
   for inp,(cpst,cp) in zip(inputs,oracles):
    r=vm.run(inp,steps=limit);statuses[r.status]=statuses.get(r.status,0)+1
    if r.status!="STEP_LIMIT":
     stats["cpython"]+=1
     if r.status!=cpst or r.status=="RETURNED" and list(r.outputs.values())!=list(cp):
      bad.append({"kind":"cp","variant":variant,"input":inp,"status":r.status,"cpstatus":cpst,"got":r.outputs,"expected":cp})
    edits={}
    for reg in g.inputs:edits.update(zip(reg.cells(),elements(bind(reg.port.type,inp[reg.port.name],reg.port.name))))
    q.calculate(edits);stats["runs"]+=1
    gst=q.get("Run","C4")
    if gst!=r.status:bad.append({"kind":"status","variant":variant,"steps":limit,"input":inp,"expected":r.status,"got":gst})
    for reg in g.outputs:
     exp=tuple(elements(bind(reg.port.type,r.outputs[reg.port.name],reg.port.name))) if r.status=="RETURNED" else ("",)*reg.port.type.size
     got=tuple(q.get("Run",c) for c in reg.cells())
     if got!=exp:bad.append({"kind":"value","variant":variant,"steps":limit,"input":inp,"expected":exp,"got":got})
out={"base":"e5f4058","stats":stats,"statuses":statuses,"elapsed_s":round(time.perf_counter()-started,3),"failures":bad}
(ROOT/"bounded-calls-result.json").write_text(json.dumps(out,indent=2),encoding="utf-8");print(json.dumps(out,indent=2))
assert not bad, bad[:5]
