"""Exact integer counting of explicitly defined syntactic supersets.

Not a reachable-state counter. Stores, stopping conditions, and turn
normalization are described in the report. All storage numbers are payload
only, before optional compression, indexing, ranks, witnesses, and scratch.
"""
from math import comb
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
raw = 2 * sum(c * comb(181-t, 19-t) for t, c in [(0,1),(1,16),(2,56)])
filtered = 0
for n in range(163):
    for t,c in [(0,1),(1,16),(2,56)]:
        ways = 0
        for a in range(82):
            b = 162-n-a
            if not 0 <= b <= 81:
                continue
            if t == 0 and (a % 2 or b % 2):
                continue
            if t == 1 and (a < 3 or b % 2):
                continue
            if t == 2 and (a < 3 or b < 3):
                continue
            ways += 1
        filtered += 2*c*comb(n+17-t,17-t)*ways
rows = []
for k in [3,4,6,8,10,12,16,20]:
    b0 = 2*comb(k+18,18)
    bt = 2*(16*comb(k+17,17)+56*comb(k+16,16))
    expanded = 2*sum(c*sum((n+1)*comb(n+17-t,17-t)
                         for n in range(k+1))
                     for t,c in [(0,1),(1,16),(2,56)])
    hybrid = (2*b0+bt)//2
    rows.append(dict(K=k,board_tuples_with_turn=b0+bt,
                     expanded_score_tuples=expanded,
                     expanded_2bit_bytes=expanded/4,
                     expanded_canonical_2bit_bytes=expanded/8,
                     hybrid_canonical_value_bytes=hybrid,
                     hybrid_GB=hybrid/1e9))
(OUT/'state_bounds.json').write_text(json.dumps(rows,indent=2)+'\n')
(OUT/'global_state_bounds.json').write_text(json.dumps({
    'raw_syntactic_upper':raw,
    'pre_sweep_score_filtered_upper':filtered,
    'filtered_canonical_upper':filtered//2,
    'not_reachable_counts':True},indent=2)+'\n')
print(json.dumps({'raw_upper':raw,'filtered_upper':filtered,'rows':rows},indent=2))
