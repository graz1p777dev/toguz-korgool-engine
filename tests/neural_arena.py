"""Seeded paired-opening arena; independent rule oracle adjudicates every game.

This is a local development comparison, not a master-strength rating. Neural and
baseline use the same requested node/time budget. Truncations never score draws.
95% score intervals resample whole opening pairs, preserving paired dependence.
"""
from __future__ import annotations
import argparse, concurrent.futures, dataclasses, hashlib, json, math, random, subprocess, sys, time, tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'research'/'experiments'))
import reference as ref

class Engine:
    def __init__(self, exe, model=None, blend=.5):
        cmd=[str(Path(exe).resolve()),'serve']
        if model:cmd+=['--model',str(Path(model).resolve()),'--blend',str(blend)]
        self.p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)
    def request(self,data):
        self.p.stdin.write(json.dumps(data,separators=(',',':'))+'\n');self.p.stdin.flush()
        line=self.p.stdout.readline()
        if not line:raise RuntimeError('Engine exited: '+self.p.stderr.read())
        result=json.loads(line)
        if 'error' in result:raise RuntimeError(result['error'])
        return result
    def close(self):
        if self.p.poll() is None:
            self.p.stdin.close()
            try:self.p.wait(timeout=10)
            except subprocess.TimeoutExpired:self.p.kill();self.p.wait()
        if self.p.returncode:raise RuntimeError(f'Engine exit code {self.p.returncode}: {self.p.stderr.read()}')

class LegacyEngine:
    """Compatibility adapter for the archived v0.1 executable (no serve mode)."""
    def __init__(self,exe):
        self.exe=str(Path(exe).resolve());self.temp=tempfile.TemporaryDirectory();self.position=Path(self.temp.name)/'position.json'
    def request(self,data):
        self.position.write_text(json.dumps(data['state']),encoding='utf8')
        cmd=[self.exe,'analyze','--position',str(self.position),'--depth',str(data['depth'])]
        if data.get('nodes'):cmd+=['--nodes',str(data['nodes'])]
        if data.get('time_ms'):cmd+=['--time-ms',str(data['time_ms'])]
        return json.loads(subprocess.check_output(cmd,text=True))
    def close(self):self.temp.cleanup()

def opening(seed,pair_id,plies):
    rng=random.Random(seed+1000003*pair_id)
    while True:
        s=ref.initial();trace=[]
        for _ in range(plies):
            if ref.terminal(s) is not None:break
            m=rng.choice(ref.legal(s));trace.append(m);s=ref.move(s,m)
        if ref.terminal(s) is None:return s,trace

def play_pair(job):
    args,pair_id=job;s0,opening_moves=opening(args.seed,pair_id,args.opening_plies)
    clients=[Engine(args.engine,args.model,args.blend),LegacyEngine(args.baseline_engine) if args.baseline_legacy else Engine(args.baseline_engine or args.engine,args.baseline_model,args.baseline_blend)]
    games=[]
    try:
        for candidate_side in (0,1):
            s=s0;trace=[];metrics=[{'nodes':0,'engine_ms':0.0,'depth_sum':0,'moves':0} for _ in range(2)];started=time.perf_counter()
            while len(trace)<args.max_plies and ref.terminal(s) is None:
                which=0 if s.side==candidate_side else 1
                result=clients[which].request({'state':dataclasses.asdict(s),'depth':args.depth,'nodes':args.nodes,'time_ms':args.time_ms})
                m=result['global_move']
                if m not in ref.legal(s):raise AssertionError(f'Illegal engine move {m}: {s}')
                if result.get('status') not in ('estimate','proven'):raise AssertionError('Nonterminal labeled terminal')
                if args.nodes and result['nodes']>args.nodes:raise AssertionError('Node limit exceeded')
                stat=metrics[which];stat['nodes']+=result['nodes'];stat['engine_ms']+=result['time_ms'];stat['depth_sum']+=result['depth'];stat['moves']+=1
                trace.append(m);s=ref.move(s,m);ref.validate(s)
            outcome=ref.terminal(s)
            candidate_outcome=outcome*(1 if candidate_side==0 else -1) if outcome is not None else None
            games.append({'pair':pair_id,'candidate_side':candidate_side,'opening':dataclasses.asdict(s0),'opening_moves':opening_moves,'moves':trace,'plies_after_opening':len(trace),'status':'terminal' if outcome is not None else 'truncated','candidate_outcome':candidate_outcome,'final_state':dataclasses.asdict(s),'search_metrics':{'candidate':metrics[0],'baseline':metrics[1]},'wall_seconds':time.perf_counter()-started})
    finally:
        for c in clients:c.close()
    return games

def summarize(games):
    complete=[g for g in games if g['status']=='terminal'];counts={str(k):sum(g['candidate_outcome']==k for g in complete) for k in (-1,0,1)}
    by_pair={}
    for g in games:by_pair.setdefault(g['pair'],[]).append(g)
    pairs=[[(g['candidate_outcome']+1)/2 for g in group] for group in by_pair.values() if len(group)==2 and all(g['status']=='terminal' for g in group)]
    interval=None
    if len(pairs)>1:
        rng=random.Random(60261028);means=[]
        for _ in range(5000):
            chosen=[pairs[rng.randrange(len(pairs))] for __ in pairs];means.append(sum(sum(p) for p in chosen)/(2*len(chosen)))
        means.sort();interval=[means[124],means[4874]]
    performance={}
    for name in ('candidate','baseline'):
        stats=[g['search_metrics'][name] for g in games];nodes=sum(x['nodes'] for x in stats);ms=sum(x['engine_ms'] for x in stats);moves=sum(x['moves'] for x in stats)
        performance[name]={'nodes':nodes,'engine_ms':ms,'moves':moves,'mean_completed_depth':sum(x['depth_sum'] for x in stats)/moves if moves else 0,'nps':nodes*1000/ms if ms else 0}
    return {'performance':performance,'candidate_wins':counts['1'],'draws':counts['0'],'candidate_losses':counts['-1'],'truncated':len(games)-len(complete),'completed_games':len(complete),'score_on_completed':sum((g['candidate_outcome']+1)/2 for g in complete)/len(complete) if complete else None,'complete_pairs':len(pairs),'paired_bootstrap_95_score_interval':interval,'interval_method':'5000 seeded resamples of complete opening pairs; development comparison, not population Elo or master rating'}

def main():
    p=argparse.ArgumentParser();p.add_argument('--engine',required=True);p.add_argument('--baseline-engine');p.add_argument('--baseline-model');p.add_argument('--baseline-blend',type=float,default=.5);p.add_argument('--baseline-legacy',action='store_true');p.add_argument('--model',required=True);p.add_argument('--blend',type=float,default=.5);p.add_argument('--pairs',type=int,default=24);p.add_argument('--workers',type=int,default=4);p.add_argument('--seed',type=int,default=90261028);p.add_argument('--opening-plies',type=int,default=10);p.add_argument('--depth',type=int,default=30);p.add_argument('--nodes',type=int,default=5000);p.add_argument('--time-ms',type=int,default=0);p.add_argument('--max-plies',type=int,default=500);p.add_argument('--out',required=True);args=p.parse_args()
    if args.baseline_legacy and not args.baseline_engine:raise ValueError('--baseline-legacy requires --baseline-engine')
    if args.pairs<1 or args.workers<1 or args.nodes<0 or args.time_ms<0:raise ValueError('Invalid arena limits')
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True);games=[];started=time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures=[pool.submit(play_pair,(args,i)) for i in range(args.pairs)]
        for future in concurrent.futures.as_completed(futures):
            games.extend(future.result());summary=summarize(games)
            print(json.dumps({'completed_pairs':len(games)//2,**summary}),flush=True)
            record={'settings':vars(args),'engine_sha256':hashlib.sha256(Path(args.engine).read_bytes()).hexdigest(),'baseline_engine_sha256':hashlib.sha256(Path(args.baseline_engine or args.engine).read_bytes()).hexdigest(),'model_sha256':hashlib.sha256(Path(args.model).read_bytes()).hexdigest(),'baseline_model_sha256':hashlib.sha256(Path(args.baseline_model).read_bytes()).hexdigest() if args.baseline_model else None,'wall_seconds':time.perf_counter()-started,'summary':summary,'games':sorted(games,key=lambda x:(x['pair'],x['candidate_side']))}
            out.write_text(json.dumps(record,indent=2),encoding='utf8')
    print(json.dumps({'saved':str(out),**summarize(games)},indent=2))
if __name__=='__main__':main()
