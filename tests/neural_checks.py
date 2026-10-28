"""Native MLP correctness/resource checks independent of torch and trained weights."""
from __future__ import annotations
import argparse, copy, dataclasses, json, math, random, subprocess, tempfile
from pathlib import Path
from neural_arena import Engine, ref

def features(s):
    p=s.pits[9*s.side:9*s.side+9]+s.pits[9*(1-s.side):9*(1-s.side)+9]
    f=[]
    for x in p:f.extend((x/162,math.sqrt(x/162)))
    f.extend((s.scores[s.side]/162,s.scores[1-s.side]/162))
    for side in (s.side,1-s.side):f.extend(float(i==s.tuzes[side]+1) for i in range(9))
    return f

def infer(model,f):
    for i,layer in enumerate(model['layers']):
        f=[sum(w*x for w,x in zip(row,f))+b for row,b in zip(layer['weights'],layer['bias'])]
        if i<2:f=[max(0,x) for x in f]
    return f[0]*model['output_scale']

def neural_minimax(model,s,depth,blend=.5):
    terminal=ref.terminal(s)
    if terminal is not None:return terminal*(1 if s.side==0 else -1)*1000000
    if depth==0:
        a=s.side;b=1-a
        heuristic=100*(s.scores[a]-s.scores[b])+2*(sum(s.pits[a*9:a*9+9])-sum(s.pits[b*9:b*9+9]))+40*((s.tuzes[a]>=0)-(s.tuzes[b]>=0))
        value=max(-30000,min(30000,(1-blend)*heuristic+blend*infer(model,features(s))))
        return math.floor(value+.5) if value>=0 else math.ceil(value-.5)
    return max(-neural_minimax(model,ref.move(s,m),depth-1,blend) for m in ref.legal(s))

def synthetic():
    rng=random.Random(88071);layers=[]
    for n,m in ((56,64),(64,32),(32,1)):
        layers.append({'in':n,'out':m,'weights':[[rng.uniform(-.18,.18) for _ in range(n)] for __ in range(m)],'bias':[rng.uniform(-.08,.08) for _ in range(m)]})
    return {'format':'toguz-mlp-v1','features':'canonical-56-v1','output_scale':1000,'layers':layers}

def check(exe,model_file=None):
    rng=random.Random(76021)
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp);model=synthetic() if model_file is None else json.loads(Path(model_file).read_text(encoding='utf-8-sig'));path=tmp/'model.json';path.write_text(json.dumps(model),encoding='utf8')
        eng=Engine(exe,path,.5);base=Engine(exe);s=ref.initial();max_error=0
        try:
            for i in range(128):
                if ref.terminal(s) is not None:s=ref.initial()
                got=eng.request({'op':'evaluate','state':dataclasses.asdict(s)})
                expected=features(s)
                if len(got['features'])!=56 or max(abs(a-b) for a,b in zip(expected,got['features']))>1e-6:raise AssertionError('Feature mismatch')
                err=abs(infer(model,expected)-got['neural']);max_error=max(max_error,err)
                if err>.05:raise AssertionError(('MLP mismatch',err,got))
                if i<12:
                    state=dataclasses.asdict(s)
                    neural_off=eng.request({'state':state,'depth':3,'blend':0})
                    heuristic=base.request({'state':state,'depth':3})
                    if neural_off['score']!=heuristic['score']:raise AssertionError('blend0 differs from heuristic')
                    if i<6:
                        searched=eng.request({'state':state,'depth':2,'blend':.5})
                        expected_search=neural_minimax(model,s,2)
                        if abs(searched['score']-expected_search)>1:raise AssertionError(('Neural search disagrees with independent minimax',searched,expected_search))
                    for limits in ({'depth':30,'nodes':1},{'depth':30,'time_ms':1}):
                        limited=eng.request({'state':state,**limits})
                        if limited['global_move'] not in ref.legal(s):raise AssertionError('Resource-limit move illegal')
                        if limits.get('nodes') and limited['nodes']>limits['nodes']:raise AssertionError('Node cap exceeded')
                s=ref.move(s,rng.choice(ref.legal(s)))
            terminal=ref.State((0,)*18,(82,80),(-1,-1),0)
            got=eng.request({'state':dataclasses.asdict(terminal),'depth':5})
            if got['status']!='terminal' or got['score']!=1000000 or got['global_move']!=-1:raise AssertionError('Neural overrode terminal')
        finally:eng.close();base.close()
        invalid=[]
        m=copy.deepcopy(model);m['format']='wrong';invalid.append(m)
        m=copy.deepcopy(model);m['features']='wrong';invalid.append(m)
        m=copy.deepcopy(model);m['output_scale']=0;invalid.append(m)
        m=copy.deepcopy(model);m['layers'][0]['weights'][0].pop();invalid.append(m)
        m=copy.deepcopy(model);m['layers'][0]['weights'][0][0]=1e100;invalid.append(m)
        for i,m in enumerate(invalid):
            bad=tmp/f'bad{i}.json';bad.write_text(json.dumps(m),encoding='utf8');proc=subprocess.run([str(Path(exe).resolve()),'analyze','--model',str(bad)],capture_output=True,text=True)
            if proc.returncode==0:raise AssertionError(f'Malformed model {i} was accepted')
        print(json.dumps({'model':str(model_file) if model_file else 'deterministic synthetic','positions':128,'max_neural_score_abs_error':max_error,'malformed_models_rejected':len(invalid),'terminal_and_resource_checks':'passed'}))

def main():
    p=argparse.ArgumentParser();p.add_argument('engine');p.add_argument('--model');a=p.parse_args();check(a.engine,a.model)
if __name__=='__main__':main()
