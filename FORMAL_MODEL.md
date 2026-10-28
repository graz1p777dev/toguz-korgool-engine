# Frozen experimental model: KG-core-infinite-draw-v1

Frozen on 2026-10-28, before experimental engine implementation.

This is an explicitly specified mathematical research profile. The move rules
follow the Kyrgyz federation-approved shortened Code published by Kabar. The
starvation timing is specified as no legal move for the side to move, consistent
with the detailed at-syroo convention and PlayStrategy. Infinite play is a draw
in this research profile. The shortened official Code explicitly recognizes
Chylymov's repeating position, but does not completely specify arbitrary
repetition adjudication. Therefore experiments here are NOT a proof about an
unspecified current tournament repetition rule.

## State

`p[0..17]`, `q[0..1]`, `t[0..1]`, `side`.

- Ring order: player 0 holes 1..9, then player 1 holes 1..9.
- `t[a]` is -1 or local index 0..7 of the hole on the opponent's side owned as
  a tuz by player a. If both t are present their local indices differ.
- All counts nonnegative; sum(p)+q[0]+q[1]=162; tuz pits contain zero.
- Initial p[i]=9, q=(0,0), t=(-1,-1), side=0.

## Terminal adjudication

First, q[a]>=82 means player a wins. If the side to move has no nonempty ordinary
pit, remaining stones are swept to the kazans of their respective sides and
the final score is compared (81:81 is a draw). If neither player can force a
finite win and optimal play can continue forever, its result is draw. Resignation,
draw agreements, clocks, penalties, and tournament tie-breaks are outside this
board-game model.

## Transition

Choose any nonempty ordinary pit on the mover's side. Let n be its count and
empty it. If n=1, deposit the stone in the next ring slot; otherwise deposit
n stones starting at the source. Each deposit in an existing tuz goes directly
to its owner's kazan; the slot is counted, not skipped. Full laps include the
source again. When the final deposit is in an ordinary opponent pit: capture
all stones if its count is even; otherwise if count is exactly3 and the mover
has no tuz, the pit is not local index8, and the opponent's tuz does not have
the same local index, creation of a tuz and capture of the3 stones is mandatory.
If creation is forbidden, the3 stones remain. Final landing on an ordinary
own pit does not capture. Switch side and adjudicate the resulting state.

## Exact solver semantics

Build the finite graph, label finite terminals, propagate forced wins/losses
by reachability attractors. Unlabelled states are draws only AFTER the complete
closed graph has been processed. A DFS back edge alone is not a draw proof.
Full state equality, not hash equality, identifies states.

## Sources

- https://ru.archive.kabar.kg/news/vsemirnye-igry-kochevnikov-pravila-igry-toguz-korgool/
- https://playstrategy.org/variant/togyzkumalak
- https://worldnomadgames.com/media/images/2018/04/05/27-toguz-korgool-rules-en.pdf

The mathematical profile above, rather than any omitted or ambiguous wording,
is the normative specification for the accompanying experiments.
