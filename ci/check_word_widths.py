
"""Independent word-width / shift / truncation compiler checks."""
import json,sys,random,time
from pathlib import Path
from tempfile import TemporaryDirectory
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from sheetforge.v2 import *
from sheetforge.v2.book import export
from tests.formula_probe import Probe
R=random.Random(220132);started=time.perf_counter(); failures=[];stats={"widths":0,"vm":0,"probe":0,"native":0}
native_jobs=[]
with TemporaryDirectory(prefix="sf-word-review-") as td:
 for width in range(1,33):
  t=word(width);mask=(1<<width)-1
  ops=[("xor","bxor","x","y"),("and_result","band","x","y"),("or_result","bor","x","y"),("flip","bnot","x"),("left","shl","x","n"),("right","shr","y","n"),("trunc","truncate","v")]
  body=tuple(let(name,t,op,*args) for name,op,*args in ops)
  outs=tuple(Port(name,t) for name,*_ in ops)
  ins=(Port("x",t),Port("y",t),Port("n",INT),Port("v",INT))
  m=Module("f",(Function("f",ins,outs,Edge("start"),(Block("start",(),body,Return(tuple(p.name for p in outs))),)),))
  vm=Machine(m);batches=[]
  for k in range(80):
   x=R.randrange(mask+1);y=R.randrange(mask+1);n=R.choice([-1,0,width-1,width,width+1,R.randrange(width)])
   v=R.choice([-9999999,-1,0,1,9999999]);batches.append(dict(x=x,y=y,n=n,v=v))
  batches += [dict(x=mask,y=mask-1,n=n,v=-1) for n in (0,width-1)]
  path=Path(td)/f"w{width}.xlsx";grid=export(m,batches[0],path);q=Probe(path);stats["widths"]+=1
  for inp in batches:
   x,y,n,v=map(inp.get,("x","y","n","v"));status="RETURNED" if 0<=n<width else "SHIFT_RANGE"
   wanted=[x^y,x&y,x|y,mask^x,(x<<n)&mask,y>>n,v&mask] if status=="RETURNED" else []
   r=vm.run(inp);stats["vm"]+=1
   if r.status!=status or status=="RETURNED" and list(r.outputs.values())!=wanted:
    failures.append({"kind":"oracle_ir","width":width,"input":inp,"expected":wanted,"got":r.outputs,"status":r.status})
   edits={next(iter(region.cells())):inp[region.port.name] for region in grid.inputs};q.calculate(edits);stats["probe"]+=1
   got_status=q.get("Run","C4");got=[q.get("Run",next(iter(r.cells()))) for r in grid.outputs]
   exp=wanted if status=="RETURNED" else [""]*7
   if got_status!=status or got!=exp:failures.append({"kind":"oracle_formula","width":width,"input":inp,"expected":exp,"got":got,"status":got_status})
  native_jobs.append((path,grid,mask,width,[batches[-2],batches[-1],dict(x=mask,y=1,n=width,v=-1),dict(x=mask,y=mask,n=0,v=9999999)]))

out={"base":"27fbc28","stats":stats,"elapsed_s":round(time.perf_counter()-started,2),"failures":failures}
print(json.dumps(out,indent=2))
assert not failures
