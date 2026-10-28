# Independent review: permanent-tuz ranking theorem

Profile: `KG-core-infinite-draw-v1`. Review date: 2026-10-28.

## Statement and proof conditions

For any locally valid state with at least one permanent tuz, let `Z(s)` be its nonempty set of absorbing pit indices, `R=sum(p)`, and

`Phi_z(s)=sum_i p_i*((z-i) mod18)`,

`Phi(s)=min_{z in Z(s)} Phi_z(s)`,

`Xi(s)=17*R*(R-1)/2+R+Phi(s)`.

Every legal move strictly decreases nonnegative integer `Xi`.

If no stone is captured, no deposit crosses any existing sink and no new sink is created. For source count `n>1`, deposition offsets are `0,...,n-1`; their forward distances to each sink decrease by precisely those offsets. Thus **each** `Phi_z` decreases by `n(n-1)/2`, and so does the minimum. If `n=1`, each decreases by1. The potential drop is positive for every legal no-capture move.

If at least one stone is captured, `R'<=R-1`. Regardless of tuz creation or of the sink attaining the minimum, `0<=Phi'<=17*R'`. The base `B(R)=17R(R-1)/2+R` satisfies `B(R)-B(R-1)=17(R-1)+1`, which dominates the maximum possible potential of the next state. Therefore `Xi'<Xi`.

This proof requires the actual absorbing-pit mechanic: tuzes stay in the18-slot cycle, intercept every deposit, never move/disappear, and kazans never return stones. It does not rely on early82 stopping or optimal choices. Terminal adjudication can only shorten a play.

## Consequences and limits

- Every continuation after any tuz exists is finite; local state graph in that region is acyclic under the rank.
- It does **not** prove every game creates a tuz. No-tuz positions can have legal cycles.
- It does **not** identify the official Chylymov position or resolve current tournament repetition wording.
- It applies even to locally valid states whose initial-position reachability is unknown.
- For a state reachable after its first tuz creation, at least3 stones have already left the board, so `R<=159`. The simple bound `Xi<=17R(R-1)/2+18R` gives at most216399 further individual turns. This is a loose proof bound, not a practical game-length estimate.
- The theorem can justify topological dynamic programming and potential/rank-based termination arguments. It does not by itself prove a polynomial-size solution or a competitive speedup.
- A priority/novelty claim still needs a literature search; independent derivation and proof are not evidence of historical originality.

## Experimental corroboration

`crosscheck_results.json` records10000 C++ transitions compared with literal Python, zero differences, and perft agreement at depths1..6. It also records98181 canonical-min ranking checks,155229 fixed-anchor checks,101625 exact no-capture potential-drop checks, and53604 capture-ranking checks. Counts include repeated positions and anchors; they are check counts, not numbers of distinct states. Experimental tests supplement the proof; they do not replace it.

The C++ rules implementation was inspected and no rule mismatch found. Its complete WDL graph was not independently solved by this Python checker.
