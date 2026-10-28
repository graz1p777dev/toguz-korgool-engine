# Neuro model results (28 October 2026)

## Model

The shipped checkpoint is `models/value-v1.json` (5,761 parameters; 118,995 bytes). It is the promoted copy of `value-depth8-long`; its SHA-256 is `7877b8c6b746b393d954983125f48526ac47e67c274c0dda0a2900d514630ee0`. The bundled native engine uses it with `--blend 1.0` by default. The corresponding PyTorch checkpoint, training metadata, and parity fixtures are retained as `value-v1.pt`, `value-v1.training.json`, and `value-v1.parity.json`.

Training used 5,000 depth-8 teacher games generated with 16 CPU workers, with zero truncated games. The filtered dataset had 454,750 training and 46,960 validation positions. A 56→64→32→1 network was trained for 1,500 epochs; the best validation epoch was 1,493. Training took 94.23 seconds on an NVIDIA RTX 5060 Ti 16 GB using CUDA. On the held-out validation split, network-only MSE was 0.08620 compared with 0.15675 for the hand-coded heuristic. These are errors against finite-depth search scores, not playing-strength measurements.

## Frozen paired-opening comparison

The final model and blend were fixed before this fresh-seed comparison. The candidate used the native C++ engine, neural blend 1.0, a 50 ms per-move budget, and depth limit 30. The heuristic baseline used the same engine and time budget with neural evaluation disabled. The arena used 32 paired openings, with each side played once for each player (64 games total), and no games were truncated.

| Opponent | Candidate W-D-L | Score | Paired bootstrap 95% score interval |
|---|---:|---:|---:|
| Same engine, hand-coded heuristic | 42-0-22 | 65.6% | 57.8–73.4% |
| Preserved v0.1 executable | 46-1-17 | 72.7% | 64.1–81.3% |

These are evidence of an advantage over these particular baselines on these paired-opening samples. The v0.1 comparison also includes search and implementation changes; it does not isolate the neural network's contribution. These are not Elo estimates, a claim of master strength, or evidence of general tournament performance. Each interval resamples 32 opening pairs and describes sampling uncertainty for its experiment only. Full game records and engine metrics are in `holdout-neural-vs-heuristic.json` and `holdout-neural-vs-v01.json`.

The neural engine averaged completed search depth 12.50 (4.32 million nodes/s); the heuristic averaged depth 13.00 (6.07 million nodes/s) under the same nominal budget. The CPU inference path is native C++; the GPU was used for training only.

## Limits and reproducibility

The evaluation is a small development arena with 10-ply opening prefixes, a 50 ms move clock, and the engine's simplified draw and tournament rules. It does not model a broad pool of human or master opponents, tournament time controls, or all repetition conventions. No master-level, Elo, or universal strength claim is made.

`models/value-v1.training.json` records the dataset digest, split, training settings, hardware, and validation metrics. The large generated teacher dataset is intentionally not included in the compact release archive; it can be regenerated with `training/train_local.ps1`. That script saves each run under `training/runs/` and does not overwrite the shipped model automatically. The older v0.1 executable remains available as `bin/toguz-v01.exe` for comparison.
