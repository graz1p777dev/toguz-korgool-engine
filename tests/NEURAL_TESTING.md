# Neural engine verification

Run from the project directory after a Release build:

```powershell
python tests/neural_checks.py build-neuro-final/toguz.exe --model models/value-depth8-long.json
```

The check computes all 56 inputs and the three-layer network independently in Python, compares native outputs on 128 seeded positions, compares neural search to a plain independent minimax on six shallow trees, verifies terminal priority, legal fallback and node limits, and rejects malformed model files. Synthetic weights also run through CTest, so normal regression tests do not require PyTorch or trained weights.

Arena examples:

```powershell
python tests/neural_arena.py --engine build-neuro-final/toguz.exe --model models/value-depth8-long.json --blend 1 --pairs 32 --workers 4 --nodes 0 --time-ms 50 --seed 90261028 --out results/holdout.json
python tests/neural_arena.py --engine build-neuro-final/toguz.exe --baseline-engine bin/toguz-v01.exe --baseline-legacy --model models/value-depth8-long.json --blend 1 --pairs 32 --workers 4 --nodes 0 --time-ms 50 --seed 91261028 --out results/holdout-v01.json
```

`--baseline-model` and `--baseline-blend` allow candidate-versus-champion comparisons with the same executable. The historical executable requires `--baseline-legacy`; its process startup is outside the engine's reported search time, as with the native server. The native search limits include any initial table allocation.

Each seed produces distinct 10-ply random openings, each played twice with colors swapped. The unchanged Python reference validates every move and adjudicates terminals. A 500-ply technical stop is `truncated`, never a draw. The saved JSON includes exact openings, move sequences, model hashes, outcomes and per-side time/depth/node totals. A descriptive 95% score interval resamples complete opening pairs, not independent game halves. These local comparisons do not establish Elo or master-level strength.

Use tuning seed 80261028 for choosing model/blend. Freeze the choice before running holdout seeds 90261028 and 91261028. Repeated tuning runs on the same openings are not independent evidence. Timing runs can vary with OS scheduling and other workloads; fixed-node runs are deterministic but do not measure inference-speed cost fairly.
