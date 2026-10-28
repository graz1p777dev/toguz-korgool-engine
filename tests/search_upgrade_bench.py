"""Alternating-order fixed-depth comparison on disjoint seeded positions."""
import argparse, dataclasses, json, statistics, time
from pathlib import Path
from search_upgrade_checks import Client, positions

def main():
    p=argparse.ArgumentParser();p.add_argument('--engine',required=True);p.add_argument('--baseline',required=True);p.add_argument('--model',required=True);p.add_argument('--out',required=True);p.add_argument('--depth',type=int,default=10);p.add_argument('--repeats',type=int,default=3);a=p.parse_args()
    cs={'before':Client(a.baseline,a.model),'after':Client(a.engine,a.model)};rows=[]
    try:
        # Warm TT allocation and instruction/data caches, generation prevents
        # cached search answers from being reused across requests.
        for c in cs.values():c.request({'state':dataclasses.asdict(positions()[0][1]),'depth':5})
        for i,(name,s,_) in enumerate(positions()[:12]):
            samples={'before':[],'after':[]}
            for repeat in range(a.repeats):
                for label in (('before','after') if (i+repeat)%2==0 else ('after','before')):
                    r=cs[label].request({'state':dataclasses.asdict(s),'depth':a.depth});assert r['depth']==a.depth
                    samples[label].append(r)
            assert len({r['score'] for values in samples.values() for r in values})==1,(name,samples)
            rows.append({'name':name,'state':dataclasses.asdict(s),'samples':samples,'median_ms':{k:statistics.median(r['time_ms'] for r in v) for k,v in samples.items()},'nodes':{k:v[0]['nodes'] for k,v in samples.items()}})
    finally:
        for c in cs.values():c.close()
    totals={k:{'nodes':sum(r['nodes'][k] for r in rows),'median_ms_sum':sum(r['median_ms'][k] for r in rows)} for k in cs}
    totals['node_ratio_after_before']=totals['after']['nodes']/totals['before']['nodes'];totals['time_ratio_after_before']=totals['after']['median_ms_sum']/totals['before']['median_ms_sum']
    out={'settings':vars(a),'summary':totals,'positions':rows};Path(a.out).write_text(json.dumps(out,indent=2),encoding='utf8');print(json.dumps(totals,indent=2))
if __name__=='__main__':main()
