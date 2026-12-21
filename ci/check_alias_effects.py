"""Short deterministic alias and side-effect differential review, never production code."""
import json,random,sys,time,copy
from pathlib import Path
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from sheetforge.v2 import compile_python,Machine
from sheetforge.ir import ForgeError
from sheetforge.v2.book import export
from sheetforge.v2.types import bind
from sheetforge.v2.layout import elements
from tests.formula_probe import Probe
R=random.Random(22122026);started=time.perf_counter()
stats={"sources":0,"compiled":0,"rejected":0,"runs":0,"probe_books":0,"probe_runs":0};failures=[]
def normalized(v):
 return [normalized(x) for x in v] if isinstance(v,(tuple,list)) else v
def trial(code,inputs,probe=False):
 stats["sources"]+=1
 try:m=compile_python(code);vm=Machine(m)
 except ForgeError:stats["rejected"]+=1;return
 stats["compiled"]+=1
 ns={};exec(code,ns)
 tests=[]
 for inp in inputs:
  try:
   p=ns["f"](**copy.deepcopy(inp));expected={"status":"RETURNED","value":normalized(p)}
  except (IndexError,ZeroDivisionError,AssertionError) as e:expected={"status":{IndexError:"INDEX_ERROR",ZeroDivisionError:"ZERO_DIVISION",AssertionError:"ASSERTION_FAILED"}[type(e)]}
  try:r=vm.run(inp,steps=1000,work=200000)
  except Exception as e:failures.append({"kind":"uncontrolled_runtime","code":code,"inputs":inp,"error":repr(e)});continue
  got=normalized(tuple(r.outputs.values())) if len(r.outputs)!=1 else normalized(next(iter(r.outputs.values())))
  stats["runs"]+=1
  if r.status!=expected["status"] or r.status=="RETURNED" and got!=expected["value"]:
   failures.append({"kind":"cpython_ir","code":code,"inputs":inp,"expected":expected,"got":{"status":r.status,"value":got}})
  tests.append((inp,r))
 if probe and not failures:
  with TemporaryDirectory(prefix="sf-review-alias-") as td:
   try:grid=export(m,inputs[0],Path(td)/"p.xlsx",steps=200)
   except ForgeError:return
   q=Probe(Path(td)/"p.xlsx");stats["probe_books"]+=1
   for inp,ref in tests:
    edits={}
    for region in grid.inputs:
     edits.update(zip(region.cells(),elements(bind(region.port.type,inp[region.port.name],region.port.name))))
    q.calculate(edits);status=q.get("Run","C4");stats["probe_runs"]+=1
    if status!=ref.status:failures.append({"kind":"probe_status","code":code,"inputs":inp,"expected":ref.status,"got":status});continue
    for region in grid.outputs:
     exp=elements(bind(region.port.type,ref.outputs[region.port.name],region.port.name)) if status=="RETURNED" else ("",)*region.port.type.size
     got=tuple(q.get("Run",cell) for cell in region.cells())
     if got!=tuple(exp):failures.append({"kind":"probe_value","code":code,"inputs":inp,"expected":list(exp),"got":got})
ops=[
 "a[0]=b[1]+x","b[-1]+=a[0]","c[1]=b[2]-x","a,b=b,a","a,b=b,c","a,c=c,a",
 "a=a[:]","b=b[:]","c=a[:]","b[0]=c[0]","a[2]+=b[0]","x=a[0]+c[1]",
 "if flag:\n  a[0]=7\n else:\n  b[1]=8",
 "for i in range(2):\n  a[i]=b[-1]-i",
 "for v in a:\n  b[1]=v+x",
 "for i,v in enumerate(c):\n  a[i]=v-b[i]",
 "a[0],x=x,a[0]",
 "a,b,c=c,a,b",
]
for n in range(1200):
 code="def f(x:int,flag:bool):\n a=[x,2,3]\n b=a\n c=a[:]\n "+"\n ".join(R.choices(ops,k=3))+"\n return a,b,c,x"
 trial(code,[{"x":x,"flag":flag} for x in (-4,0,5) for flag in (False,True)],probe=n%25==0)
 if failures:break
atoms=["a.pop()","len(a)","a[0]","a[-1]","x","2"]
exprs=["%s+%s","%s-%s","%s*%s","%s//%s","%s%%%s","min(%s,%s)","max(%s,%s)","%s<%s","%s==%s"]
for n in range(1000):
 expr=R.choice(exprs)%tuple(R.choices(atoms,k=2))
 if n%3==0:expr=f"({expr}) if flag else a.pop()"
 if n%3==1:expr=f"[{expr} for i in range(3)]"
 code="def f(x:int,flag:bool):\n a=[]\n for i in range(4):\n  a.append(x+i)\n y="+expr+"\n return y,len(a),a[-1]"
 trial(code,[{"x":x,"flag":flag} for x in (-2,1,3) for flag in (False,True)],probe=n%25==0)
 if failures:break
out={"base":"27fbc28","stats":stats,"elapsed_s":round(time.perf_counter()-started,3),"failures":failures}
p=ROOT/"alias-effects-result.json";p.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding="utf-8")
print(json.dumps(out,ensure_ascii=False,indent=2))


assert not failures
