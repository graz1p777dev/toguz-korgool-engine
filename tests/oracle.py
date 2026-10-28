import json, random, subprocess, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'research'/'experiments'))
import reference as ref
from dataclasses import asdict
p=subprocess.Popen([sys.argv[1],'transition'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
def step(s,m):
    p.stdin.write(json.dumps({'state':asdict(s),'move':m})+'\n');p.stdin.flush()
    out=json.loads(p.stdout.readline())
    if 'error' in out: raise RuntimeError(out['error'])
    d=out['state'];return ref.State(tuple(d['pits']),tuple(d['scores']),tuple(d['tuzes']),d['side']),out['hash']
fixtures=ref.unit_fixtures()
for f in fixtures:
    d=f['before'];s=ref.State(tuple(d['pits']),tuple(d['scores']),tuple(d['tuzes']),d['side'])
    got,h=step(s,f['move']);assert got==ref.move(s,f['move']),f['name']
rng=random.Random(20261028);s=ref.initial();seen={};n=0
while n<10000:
    if ref.terminal(s) is not None:s=ref.initial()
    m=rng.choice(ref.legal(s)); got,h=step(s,m);expected=ref.move(s,m)
    assert got==expected,(n,got,expected)
    ref.validate(got)
    if got in seen: assert seen[got]==h
    seen[got]=h;s=got;n+=1
p.stdin.close();assert p.wait()==0
print(f'12 fixtures and {n} seeded transitions match independent Python oracle; invariant and deterministic hash checks passed')
