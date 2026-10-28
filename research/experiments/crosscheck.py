#!/usr/bin/env python3
"""Differential C++/Python transition check and persistent-tuz ranking tests."""
from __future__ import annotations
import argparse
from dataclasses import asdict
import json
from pathlib import Path
import random
from reference import State, initial, legal, move, terminal, validate


def from_cpp(x):
    return State(tuple(x["p"]), tuple(x["q"]),
                 tuple(-1 if t == 9 else t for t in x["t"]), x["side"])


def phi(s: State, sink: int) -> int:
    return sum(count * ((sink - pit) % 18) for pit, count in enumerate(s.pits))


def xi(s: State, sink: int) -> int:
    remaining = sum(s.pits)
    return 17 * remaining * (remaining - 1) // 2 + remaining + phi(s, sink)


def check_rank(s: State, child: State, action: int, counts: dict):
    before_sinks = [(1 - owner) * 9 + local for owner, local in enumerate(s.tuzes) if local >= 0]
    if before_sinks:
        after_sinks = [(1 - owner) * 9 + local for owner, local in enumerate(child.tuzes) if local >= 0]
        before_min_phi = min(phi(s, z) for z in before_sinks)
        after_min_phi = min(phi(child, z) for z in after_sinks)
        r0, r1 = sum(s.pits), sum(child.pits)
        before_min_xi = 17 * r0 * (r0 - 1) // 2 + r0 + before_min_phi
        after_min_xi = 17 * r1 * (r1 - 1) // 2 + r1 + after_min_phi
        assert after_min_xi < before_min_xi
        counts["canonical_min_potential_rank_checks"] += 1
        if r0 == r1:
            n = s.pits[action]
            assert before_min_phi - after_min_phi == (1 if n == 1 else n * (n - 1) // 2)
    for owner, local in enumerate(s.tuzes):
        if local < 0:
            continue
        sink = (1 - owner) * 9 + local
        assert child.tuzes[owner] == local
        assert xi(child, sink) < xi(s, sink), (s, child, action, sink)
        counts["rank_checks_per_persistent_anchor"] += 1
        if sum(child.pits) == sum(s.pits):
            n = s.pits[action]
            expected_drop = 1 if n == 1 else n * (n - 1) // 2
            assert phi(s, sink) - phi(child, sink) == expected_drop, (s, child, action, sink)
            counts["no_capture_exact_potential_drop_checks"] += 1
        else:
            counts["capture_rank_checks"] += 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cpp", default=str(Path(__file__).with_name("micro_results.json")))
    parser.add_argument("--out", default=str(Path(__file__).with_name("crosscheck_results.json")))
    args = parser.parse_args()
    counts = {"rank_checks_per_persistent_anchor": 0,
              "no_capture_exact_potential_drop_checks": 0,
              "capture_rank_checks": 0,
              "canonical_min_potential_rank_checks": 0}
    cpp_path = Path(args.cpp)
    cpp = json.loads(cpp_path.read_text())
    ref = json.loads(Path(__file__).with_name("reference_results.json").read_text())
    oracle_perft = [x["leaf_paths_exact_depth"] for x in ref["perft"]]
    assert cpp["perft"][:len(oracle_perft)] == oracle_perft
    transitions = 0
    with Path(str(cpp_path) + ".transitions.jsonl").open() as file:
        for line in file:
            row = json.loads(line)
            before = from_cpp(row["before"])
            expected = from_cpp(row["after"])
            validate(before)
            validate(expected)
            actual = move(before, row["move"])
            assert actual == expected, {"row": transitions, "cpp": row, "python": asdict(actual)}
            check_rank(before, actual, row["move"], counts)
            transitions += 1
    assert transitions == cpp["transition_samples"]

    rng = random.Random(20261028)
    checked_edges = position_visits = 0
    walks = 128
    for _ in range(walks):
        s = initial()
        for _ply in range(1000):
            position_visits += 1
            if terminal(s) is not None:
                break
            actions = legal(s)
            for a in actions:
                c = move(s, a)
                check_rank(s, c, a, counts)
                checked_edges += 1
            s = move(s, rng.choice(actions))
        else:
            raise AssertionError("walk reached cap")

    result = {"model": "KG-core-infinite-draw-v1",
              "cpp_vs_literal_python_transitions": transitions,
              "transition_mismatches": 0,
              "perft_equal_depths": len(oracle_perft), "perft": oracle_perft,
              "walk_seed": 20261028, "walks": walks,
              "position_visits": position_visits, "all_legal_children_checked": checked_edges,
              "ranking": counts,
              "ranking_failures": 0,
              "potential_definition": "Phi(s,z)=sum_i p[i]*((z-i) mod18)",
              "ranking_definition": "Xi=17*R*(R-1)/2+R+Phi",
              "canonical_ranking_definition": "Same Xi with Phi=min_z Phi(s,z) over existing tuzes",
              "anchor_policy": "Each parent tuz checked separately; same sink for parent and child.",
              "scope": "Experimental checks supplement the symbolic proof; not proof of every possible state.",
              "cpp_code_review": [
                  "Quotient/remainder sowing matches literal stone loop, including n=1 and full laps.",
                  "Legal generation omits explicit tuz test but valid invariant makes all tuz pits empty.",
                  "Terminal scores are side-to-move in C++; absolute player0 perspective in Python.",
                  "No identified mismatch in rules transition, tuz restrictions, or terminal adjudication.",
                  "No independent re-solve of the complete C++ WDL graph was performed in this crosscheck."
              ]}
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
