#!/usr/bin/env python3
"""Independent literal-sowing oracle for KG-core-infinite-draw-v1.

This is a rules/perft/property oracle, not a game-strength implementation.
No hashing identifies states, no pruning or tablebase is used.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass, asdict
import json
from pathlib import Path
import random
import time


@dataclass(frozen=True)
class State:
    pits: tuple[int, ...]
    scores: tuple[int, int]
    tuzes: tuple[int, int]
    side: int


def initial() -> State:
    return State((9,) * 18, (0, 0), (-1, -1), 0)


def tuz_owner(s: State, pit: int) -> int | None:
    for owner in (0, 1):
        if s.tuzes[owner] >= 0 and pit == (1 - owner) * 9 + s.tuzes[owner]:
            return owner
    return None


def validate(s: State) -> None:
    assert len(s.pits) == 18
    assert s.side in (0, 1)
    assert all(isinstance(n, int) and n >= 0 for n in s.pits + s.scores)
    assert sum(s.pits) + sum(s.scores) == 162
    assert all(t in range(-1, 8) for t in s.tuzes)
    assert s.tuzes[0] == -1 or s.tuzes[1] == -1 or s.tuzes[0] != s.tuzes[1]
    for pit in range(18):
        if tuz_owner(s, pit) is not None:
            assert s.pits[pit] == 0


def legal(s: State) -> tuple[int, ...]:
    return tuple(i for i in range(s.side * 9, s.side * 9 + 9)
                 if s.pits[i] > 0 and tuz_owner(s, i) is None)


def terminal(s: State) -> int | None:
    """Outcome from player0's perspective: +1 win, -1 loss,0 draw,None ongoing."""
    if s.scores[0] >= 82:
        return 1
    if s.scores[1] >= 82:
        return -1
    if not legal(s):
        a = s.scores[0] + sum(s.pits[:9])
        b = s.scores[1] + sum(s.pits[9:])
        return (a > b) - (a < b)
    return None


def move(s: State, pit: int, check: bool = True) -> State:
    if check:
        assert terminal(s) is None, "cannot move after a terminal"
        assert pit in legal(s), "illegal pit"
    p = list(s.pits)
    q = list(s.scores)
    t = list(s.tuzes)
    number = p[pit]
    p[pit] = 0
    cursor = (pit + 1) % 18 if number == 1 else pit
    last_owner = None
    for _ in range(number):
        last = cursor
        last_owner = tuz_owner(s, cursor)
        if last_owner is None:
            p[cursor] += 1
        else:
            q[last_owner] += 1
        cursor = (cursor + 1) % 18
    mover = s.side
    if last_owner is None and last // 9 != mover:
        if p[last] % 2 == 0:
            q[mover] += p[last]
            p[last] = 0
        elif p[last] == 3 and t[mover] == -1 and last % 9 != 8 and t[1 - mover] != last % 9:
            t[mover] = last % 9
            q[mover] += 3
            p[last] = 0
    return State(tuple(p), tuple(q), tuple(t), 1 - mover)


def rotate(s: State) -> State:
    """Rotate physical board180 degrees AND swap player identities."""
    return State(s.pits[9:] + s.pits[:9], s.scores[::-1], s.tuzes[::-1], 1 - s.side)


def perft(s: State, depth: int) -> int:
    """Count paths exactly depth plies long; branches ending earlier contribute0."""
    if depth == 0:
        return 1
    if terminal(s) is not None:
        return 0
    return sum(perft(move(s, m, check=False), depth - 1) for m in legal(s))


def fixture(entries: dict[int, int], scores=None, tuzes=(-1, -1), side=0) -> State:
    p = tuple(entries.get(i, 0) for i in range(18))
    if scores is None:
        remaining = 162 - sum(p)
        scores = (remaining // 2, remaining - remaining // 2)
    s = State(p, tuple(scores), tuple(tuzes), side)
    validate(s)
    return s


def unit_fixtures() -> list[dict]:
    tested = []
    def record(name, s, m, predicates):
        child = move(s, m)
        validate(child)
        for condition in predicates(child):
            assert condition, name
        assert move(rotate(s), (m + 9) % 18) == rotate(child), name + " rotation"
        tested.append({"name": name, "before": asdict(s), "move": m,
                       "after": asdict(child), "terminal_after": terminal(child)})

    record("twenty stones revisit source", fixture({0: 20, 17: 2}, (70, 70)), 0,
           lambda c: [c.pits[0] == 2, c.pits[1] == 2, c.pits[17] == 3, c.scores == (70, 70)])
    record("thirtyseven stones revisit source twice", fixture({2: 37, 17: 1}, (62, 62)), 2,
           lambda c: [c.pits[2] == 3, c.pits[17] == 3, c.scores == (62, 62)])
    record("forty stones with two absorbing tuzes", fixture({0: 40, 17: 2}, (60, 60), (0, 2)), 0,
           lambda c: [c.pits[2] == c.pits[9] == 0, c.pits[0] == c.pits[1] == c.pits[3] == 3,
                      c.scores == (62, 63), c.tuzes == (0, 2)])
    record("final landing existing own tuz", fixture({8: 2, 17: 2}, (79, 79), (0, -1)), 8,
           lambda c: [c.pits[8] == 1, c.pits[9] == 0, c.scores == (80, 79)])
    record("final landing opponents tuz on own row", fixture({8: 11, 17: 2}, (74, 75), (-1, 0)), 8,
           lambda c: [c.pits[0] == 0, c.scores == (74, 76), c.tuzes == (-1, 0)])
    record("singleton parity capture", fixture({8: 1, 9: 1, 17: 3}, (78, 79)), 8,
           lambda c: [c.pits[8] == c.pits[9] == 0, c.scores == (80, 79)])
    record("mandatory tuz creation", fixture({0: 1, 8: 1, 9: 2, 17: 2}, (78, 78)), 8,
           lambda c: [c.pits[9] == 0, c.scores == (81, 78), c.tuzes == (0, -1)])
    record("ninth pit tuz prohibited", fixture({8: 10, 17: 2}, (75, 75)), 8,
           lambda c: [c.pits[17] == 3, c.scores == (75, 75), c.tuzes == (-1, -1)])
    record("second own tuz prohibited", fixture({0: 1, 8: 1, 9: 2, 17: 2}, (78, 78), (3, -1)), 8,
           lambda c: [c.pits[9] == 3, c.scores == (78, 78), c.tuzes == (3, -1)])
    record("same local tuz index prohibited", fixture({8: 1, 9: 2, 17: 3}, (78, 78), (-1, 0)), 8,
           lambda c: [c.pits[9] == 3, c.scores == (78, 78), c.tuzes == (-1, 0)])
    record("even own pit not captured", fixture({0: 2, 1: 1, 17: 3}, (78, 78)), 0,
           lambda c: [c.pits[1] == 2, c.scores == (78, 78)])
    record("intermediate even enemy pit not captured", fixture({8: 3, 9: 1, 17: 2}, (78, 78)), 8,
           lambda c: [c.pits[9] == 2, c.pits[10] == 1, c.scores == (78, 78)])

    # Terminal adjudication, tested independently from transitions.
    assert terminal(fixture({0: 2}, (80, 80), side=1)) == 1
    assert terminal(fixture({9: 2}, (80, 80), side=0)) == -1
    assert terminal(fixture({9: 1}, (81, 80), side=0)) == 0
    assert terminal(fixture({0: 1, 9: 1}, (82, 78), side=0)) == 1
    assert terminal(fixture({0: 1, 9: 1}, (78, 82), side=1)) == -1
    assert terminal(fixture({}, (81, 81), side=0)) == 0
    return tested


def cycle_example() -> dict:
    s0 = fixture({8: 1, 17: 1}, (80, 80))
    s = s0
    moves = [8, 17]
    for local in range(8):
        moves.extend((local, local + 9))
    trace = [{"ply": 0, "state": asdict(s)}]
    for ply, action in enumerate(moves, 1):
        assert terminal(s) is None
        s = move(s, action)
        validate(s)
        trace.append({"ply": ply, "action": action, "state": asdict(s)})
    assert s == s0
    after_a = move(s0, 8)
    b_win = move(after_a, 9)
    assert terminal(b_win) == -1
    return {"period_plies": 18, "all18_transitions_legal": True,
            "state_and_turn_repeat": s == s0,
            "reachability_from_initial": "not established",
            "cycle_does_not_prove_draw": True,
            "b_alternative_global_pit": 9, "b_alternative_local_pit1based": 1,
            "b_alternative_result_player0": terminal(b_win),
            "b_alternative_state": asdict(b_win), "trace": trace}


def rotation_walks(games=128, seed=20261028) -> dict:
    rng = random.Random(seed)
    nodes = edges = 0
    max_length = 0
    outcomes = {"player0_win": 0, "player1_win": 0, "draw": 0, "capped": 0}
    for _ in range(games):
        s = initial()
        for ply in range(1000):
            validate(s)
            assert rotate(rotate(s)) == s
            value = terminal(s)
            mirrored_value = terminal(rotate(s))
            assert (value is None and mirrored_value is None) or mirrored_value == -value
            nodes += 1
            if value is not None:
                outcomes[{1: "player0_win", -1: "player1_win", 0: "draw"}[value]] += 1
                max_length = max(max_length, ply)
                break
            moves = legal(s)
            assert set(legal(rotate(s))) == {(m + 9) % 18 for m in moves}
            for m in moves:
                child = move(s, m)
                validate(child)
                assert move(rotate(s), (m + 9) % 18) == rotate(child)
                assert child.scores[0] >= s.scores[0] and child.scores[1] >= s.scores[1]
                assert sum(child.pits) <= sum(s.pits)
                assert all(old == -1 or old == new for old, new in zip(s.tuzes, child.tuzes))
                edges += 1
            s = move(s, rng.choice(moves))
        else:
            outcomes["capped"] += 1
    return {"seed": seed, "games": games, "position_visits": nodes,
            "tested_transitions": edges, "max_observed_plies": max_length,
            "outcomes": outcomes, "policy": "uniform random legal move",
            "note": "These observations do not estimate expert play or prove general termination."}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default=str(Path(__file__).with_name("reference_results.json")))
    parser.add_argument("--perft-depth", type=int, default=6)
    parser.add_argument("--random-games", type=int, default=128)
    args = parser.parse_args()
    t0 = time.perf_counter()
    fixtures = unit_fixtures()
    cycle = cycle_example()
    properties = rotation_walks(args.random_games)
    depths = []
    for d in range(1, args.perft_depth + 1):
        before = time.perf_counter()
        count = perft(initial(), d)
        depths.append({"depth_plies": d, "leaf_paths_exact_depth": count,
                       "elapsed_seconds": time.perf_counter() - before})
        print(f"perft {d}: {count}", flush=True)
    result = {"model": "KG-core-infinite-draw-v1", "language": "Python3",
              "literal_stone_by_stone": True, "fixtures": fixtures,
              "terminal_fixture_count": 6, "cycle": cycle,
              "rotation_and_invariant_tests": properties, "perft": depths,
              "perft_semantics": "exact-depth legal paths; earlier terminal branches count zero",
              "total_elapsed_seconds": time.perf_counter() - t0,
              "no_claim": "No optimality proof, reachability census, or competitive benchmark."}
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"saved": args.out, "fixture_count": len(fixtures),
                      "property_checks": properties, "elapsed_seconds": result["total_elapsed_seconds"]},
                     ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
