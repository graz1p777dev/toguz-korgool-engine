"""Independent fixed-depth and interruption regression checks, seed 20261228.

Uses the literal-sowing Python oracle and independent neural minimax. Search
ordering may choose a different equally-valued move; scores must remain equal.
"""
from __future__ import annotations
import argparse, dataclasses, hashlib, json, random, subprocess, time
from pathlib import Path
from functools import lru_cache
from neural_arena import Engine, ref
from neural_checks import neural_minimax

class Client(Engine):
    def __init__(self,exe,model,tt=True):
        cmd=[str(Path(exe).resolve()),'serve','--model',str(Path(model).resolve()),'--blend','1']
        if not tt:cmd+=['--no-tt']
        self.p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,bufsize=1)

def positions():
    rng=random.Random(20261228);out=[]
    for i,plies in enumerate((0,1,14,15,40,41,80,81,120,121,160,161)):
        while True:
            s=ref.initial()
            for _ in range(plies):
                if ref.terminal(s) is not None:break
                s=ref.move(s,rng.choice(ref.legal(s)))
            if ref.terminal(s) is None:break
        out.append((f'random-{i}-{plies}ply',s,5))
    for side in (0,1):
        p=(0,)*8+(1,)+(0,)*8+(1,)
        out.append((f'lowstone-cycle-side{side}',ref.State(p,(80,80),(-1,-1),side),12))
        p=(0,1,0,0,1,0,0,0,0)+(0,0,1,0,0,0,1,0,0)
        out.append((f'lowstone-four-side{side}',ref.State(p,(79,79),(-1,-1),side),8))
    return out

def main():
    p=argparse.ArgumentParser();p.add_argument('--engine',required=True);p.add_argument('--baseline',required=True);p.add_argument('--model',required=True);p.add_argument('--out',required=True);a=p.parse_args()
    model=json.loads(Path(a.model).read_text(encoding='utf-8-sig'));clients={(label,tt):Client(exe,a.model,tt) for label,exe in (('before',a.baseline),('after',a.engine)) for tt in (False,True)}
    rows=[];interruptions=[];research_interruptions=[];minimax=[];aspiration={'fail_high':[],'fail_low':[]};started=time.perf_counter()
    try:
        for name,s,depth in positions():
            ref.validate(s);state=dataclasses.asdict(s);results={}
            for (label,tt),client in clients.items():
                r=client.request({'state':state,'depth':depth});results[f'{label}-tt{int(tt)}']=r
                assert r['depth']==depth and r['global_move'] in ref.legal(s),(name,label,tt,r)
            assert len({r['score'] for r in results.values()})==1,(name,results)
            rows.append({'name':name,'state':state,'depth':depth,'results':results})
            # Independent exhaustive minimax at depth3 on four broad trees and
            # depth4 on all low-stone fixtures (both sides, cycles included).
            if len(minimax)<4 or name.startswith('lowstone'):
                d=4 if name.startswith('lowstone') else 3
                expected=neural_minimax(model,s,d,1)
                got=clients['after',True].request({'state':state,'depth':d})
                assert abs(got['score']-expected)<=1,(name,d,expected,got)
                minimax.append({'name':name,'depth':d,'independent_score':expected,'engine_score':got['score']})
            completed={d:clients['after',True].request({'state':state,'depth':d}) for d in range(1,min(depth,5)+1)}
            for d in range(2,len(completed)+1):
                change=completed[d]['score']-completed[d-1]['score']
                if abs(change)>=100:aspiration['fail_high' if change>=100 else 'fail_low'].append({'name':name,'depth':d,'score_change':change})
            # Budgets immediately before/after completed iterations and across
            # the next iteration exercise scouts and aspiration re-searches.
            budgets={1,2,10}
            for r in completed.values():budgets.update((max(1,r['nodes']-1),r['nodes'],r['nodes']+1))
            top=completed[max(completed)]['nodes'];budgets.update(max(1,int(top*x)) for x in (.2,.4,.6,.8))
            for budget in sorted(budgets):
                r=clients['after',True].request({'state':state,'depth':30,'nodes':budget})
                assert r['nodes']<=budget and r['global_move'] in ref.legal(s),(name,budget,r)
                if r['depth']:
                    full=completed.get(r['depth']) or clients['after',True].request({'state':state,'depth':r['depth']})
                    assert r['score']==full['score'],(name,budget,r,full)
                interruptions.append({'name':name,'nodes_limit':budget,'depth':r['depth'],'score':r['score'],'nodes':r['nodes']})
                for d in range(2,len(completed)+1):
                    if budget==completed[d]['nodes']-1 and abs(completed[d]['score']-completed[d-1]['score'])>=100:
                        # A depth score outside the initial +/-100 aspiration
                        # window necessarily needs a re-search. Deterministic
                        # total_nodes-1 stops on its final successful pass.
                        assert r['depth']==d-1 and r['score']==completed[d-1]['score'],(name,d,budget,r)
                        research_interruptions.append({'name':name,'interrupted_depth':d,'last_completed_depth':r['depth'],'nodes_limit':budget})
            for ms in (1,3):
                r=clients['after',True].request({'state':state,'depth':30,'time_ms':ms})
                assert r['global_move'] in ref.legal(s),(name,ms,r)
                if r['depth']:
                    full=completed.get(r['depth']) or clients['after',True].request({'state':state,'depth':r['depth']})
                    assert r['score']==full['score'],(name,ms,r,full)
        assert aspiration['fail_high'] and aspiration['fail_low'],aspiration
    finally:
        for client in clients.values():client.close()
    summary={'positions':len(rows),'both_sides':sorted({x['state']['side'] for x in rows}),'fixed_depth_score_equality':'passed before/after TT on/off','independent_minimax':len(minimax),'node_interruption_checks':len(interruptions),'aspiration_research_interruption_checks':len(research_interruptions),'short_time_checks':2*len(rows),'aspiration_fail_high_cases':len(aspiration['fail_high']),'aspiration_fail_low_cases':len(aspiration['fail_low'])}
    for label in ('before','after'):
        selected=[x['results'][label+'-tt1'] for x in rows];summary[label]={'nodes':sum(x['nodes'] for x in selected),'engine_ms':sum(x['time_ms'] for x in selected)}
    record={'summary':summary,'seed':20261228,'settings':vars(a),'sha256':{k:hashlib.sha256(Path(v).read_bytes()).hexdigest() for k,v in [('engine',a.engine),('baseline',a.baseline),('model',a.model)]},'wall_seconds':time.perf_counter()-started,'positions':rows,'minimax':minimax,'aspiration':aspiration,'interruptions':interruptions,'research_interruptions':research_interruptions}
    Path(a.out).write_text(json.dumps(record,indent=2),encoding='utf8');print(json.dumps(summary,indent=2))
if __name__=='__main__':main()
