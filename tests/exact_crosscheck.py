import json, random, subprocess, sys, tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1];exe=Path(sys.argv[1]).resolve(); rng=random.Random(20261028)
src=(root/'research/experiments/micro_solver.cpp').read_text(encoding='utf8')
needle='  for(auto [first,last]:groups){\n    int prev=-2;'
injected='''  if(argc>3){std::ifstream query(argv[3]);std::ofstream answer(argv[4]);int count;query>>count;for(int k=0;k<count;k++){State x;int v;for(int i=0;i<18;i++){query>>v;x.p[i]=v;}for(int a=0;a<2;a++){query>>v;x.q[a]=v;}for(int a=0;a<2;a++){query>>v;x.t[a]=v<0?9:v;}query>>v;x.side=v;int t=terminal(x);if(t!=2)answer<<t<<"\\n";else answer<<int(value[index.at(x)])<<"\\n";}return 0;}\n'''
assert needle in src
with tempfile.TemporaryDirectory() as d:
 d=Path(d); cpp=d/'micro_check.cpp';cpp.write_text(src.replace(needle,injected+needle),encoding='utf8');micro=d/'micro_check.exe';subprocess.run(['g++','-std=c++23','-O3',str(cpp),'-o',str(micro)],check=True)
 positions=[]
 for _ in range(150):
  n=rng.randrange(1,4);p=[0]*18
  for _ in range(n):p[rng.randrange(18)]+=1
  q0=rng.randrange(81-n,82);q1=162-n-q0
  choices=[(a,b) for a in range(-1,8) for b in range(-1,8) if (a<0 or b<0 or a!=b) and (a<0 or p[9+a]==0) and (b<0 or p[b]==0)]
  positions.append({'pits':p,'scores':[q0,q1],'tuzes':list(rng.choice(choices)),'side':rng.randrange(2)})
 positions.append({'pits':[0]*8+[1]+[0]*8+[1],'scores':[80,80],'tuzes':[-1,-1],'side':0})
 query=d/'query.txt';query.write_text(str(len(positions))+'\n'+'\n'.join(' '.join(map(str,x['pits']+x['scores']+x['tuzes']+[x['side']])) for x in positions),encoding='ascii')
 ans=d/'answers.txt';subprocess.run([str(micro),'3',str(d/'unused.json'),str(query),str(ans)],check=True)
 expected=list(map(int,ans.read_text().split()));assert len(expected)==len(positions)
 for i,(p,want) in enumerate(zip(positions,expected)):
  f=d/'position.json';f.write_text(json.dumps(p),encoding='ascii')
  got=json.loads(subprocess.check_output([str(exe),'analyze','--exact','--position',str(f)],text=True))
  outcome=got.get('outcome',got['score']//1000000 if 'score' in got else None)
  if outcome!=want:raise AssertionError((i,p,want,got))
 print(f'{len(positions)} exact results match independent complete micro-solver, seed 20261028, including cycle')

