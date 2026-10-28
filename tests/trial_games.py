import json,random,subprocess,sys,time
from pathlib import Path
from dataclasses import asdict
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'research'/'experiments'))
import reference as ref
engine=Path(sys.argv[1]).resolve(); rng=random.Random(20261028);out=[]
tmp=Path(__file__).resolve().parents[1]/'results'/'position_tmp.json'
for opponent in ('random','greedy'):
 for side in (0,1):
  s=ref.initial();seq=[];start=time.perf_counter()
  for ply in range(500):
   if ref.terminal(s) is not None:break
   moves=ref.legal(s)
   if s.side==side:
    tmp.write_text(json.dumps(asdict(s)),encoding='utf8')
    r=json.loads(subprocess.check_output([str(engine),'analyze','--depth','2','--position',str(tmp)],text=True))
    m=r['global_move'];assert m in moves
   elif opponent=='random':m=rng.choice(moves)
   else:
    scored=[(ref.move(s,x).scores[s.side]-s.scores[s.side],x) for x in moves]
    best=max(a for a,b in scored);m=next(b for a,b in scored if a==best)
   seq.append(m);s=ref.move(s,m)
  outcome=ref.terminal(s)
  out.append({'opponent':opponent,'engine_side':side,'plies':len(seq),'result_player0':outcome,'status':'truncated' if outcome is None else 'terminal','scores':s.scores,'moves_global_zero_based':seq,'seconds':round(time.perf_counter()-start,3)})
  print(out[-1]['opponent'],side,out[-1]['status'],outcome,'plies',len(seq),flush=True)
tmp.unlink(missing_ok=True)
(Path(__file__).resolve().parents[1]/'results'/'games.json').write_text(json.dumps({'seed':20261028,'engine_depth':2,'cap_plies':500,'games':out},indent=2),encoding='utf8')
