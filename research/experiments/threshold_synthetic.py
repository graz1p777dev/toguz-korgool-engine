import random,json
from collections import defaultdict

def solve_expanded(nodes,N):
    states=[(v,x) for v,(R,owner,term,edges) in enumerate(nodes) for x in range(N-R+1)]
    terminal={}; succ={}
    for v,x in states:
        R,owner,term,edges=nodes[v]; S=N-R
        if 2*x>N: terminal[v,x]=1
        elif 2*(S-x)>N: terminal[v,x]=-1
        elif term is not None:
            if term=='draw': terminal[v,x]=0
            else: terminal[v,x]=(2*(x+term)>N)-(2*(x+term)<N)
        else: succ[v,x]=[(w,x+c0) for w,c0,c1 in edges]
    wins={s for s,val in terminal.items() if val==1}; loses={s for s,val in terminal.items() if val==-1}
    while True:
        ow,ol=len(wins),len(loses)
        for s,ss in succ.items():
            p=nodes[s[0]][1]
            if (any(c in wins for c in ss) if p==0 else all(c in wins for c in ss)): wins.add(s)
            if (all(c in loses for c in ss) if p==0 else any(c in loses for c in ss)): loses.add(s)
        if (ow,ol)==(len(wins),len(loses)): break
    assert not wins&loses
    return {s:1 if s in wins else -1 if s in loses else 0 for s in states}

def solve_threshold(nodes,N):
    h=N//2; aa=[]; bb=[]; active=[]
    for v,(R,owner,term,edges) in enumerate(nodes):
        S=N-R; A=max(0,S-h); B=min(h+1,S+1)
        if term is None or term=='draw': a,b=A,B
        else: a,b=max(0,min(S+1,h-term)),max(0,min(S+1,h+1-term))
        aa.append(a);bb.append(b)
        if term is None: active.append(v)
    iterations=0
    while True:
        changed=False; iterations+=1
        for v in active:
            R,p,term,edges=nodes[v];S=N-R;A=max(0,S-h);B=min(h+1,S+1)
            op=min if p==0 else max
            a=max(A,min(B,op(aa[w]-c0 for w,c0,c1 in edges)))
            b=max(A,min(B,op(bb[w]-c0 for w,c0,c1 in edges)))
            assert aa[v]<=a<=b<=bb[v], (v,aa[v],a,b,bb[v])
            changed|=(a,b)!=(aa[v],bb[v]);aa[v]=a;bb[v]=b
        if not changed: break
    return aa,bb,iterations

rng=random.Random(20261028)
trials=10000;states_count=0;max_iterations=0;edge_count=0;nontrivial_cycle_graphs=0
for trial in range(trials):
    N=rng.choice([2,4,6,8,10,12]); V=rng.randrange(4,35)
    residual=[rng.randrange(N+1) for _ in range(V)]
    nodes=[]
    for v,R in enumerate(residual):
        p=rng.randrange(2)
        term=rng.randrange(R+1) if rng.random()<.2 else ('draw' if rng.random()<.03 else None)
        edges=[]
        if term is None:
            candidates=[w for w,r in enumerate(residual) if r<=R]
            for _ in range(rng.randrange(1,5)):
                w=rng.choice(candidates);capt=R-residual[w];c0=rng.randrange(capt+1)
                edges.append((w,c0,capt-c0))
        nodes.append((R,p,term,edges));edge_count+=len(edges)
    ev=solve_expanded(nodes,N);aa,bb,it=solve_threshold(nodes,N)
    max_iterations=max(max_iterations,it);states_count+=len(ev)
    for (v,x),value in ev.items():
        pred=-1 if x<aa[v] else 1 if x>=bb[v] else 0
        assert value==pred,(trial,N,nodes,v,x,value,aa[v],bb[v])
print(json.dumps({'seed':20261028,'random_graphs':trials,'expanded_states_checked':states_count,'board_edges_generated':edge_count,'mismatches':0,'max_threshold_sweeps':max_iterations,'model':'generic finite capture-monotone games; early majority; sweep terminals; explicit draws; infinite play draw; not Toguz benchmark'},indent=2))
