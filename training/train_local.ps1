param(
  [int]$Games=5000,
  [int]$Depth=8,
  [int]$Workers=16,
  [int]$Epochs=1500,
  [int]$Seed=20261101
)
$ErrorActionPreference='Stop'
$project=Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $project
$python=Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Cannot create Python environment' }
    & $python -m pip install torch==2.11.0 numpy --index-url https://download.pytorch.org/whl/cu128
    if ($LASTEXITCODE -ne 0) { throw 'PyTorch installation failed' }
}
$run=Join-Path $project "training\runs\seed-$Seed"
if (Test-Path -LiteralPath $run) { throw 'Run already exists. Choose another Seed to preserve previous data.' }
New-Item -ItemType Directory -Path $run | Out-Null
$engine=Join-Path $project 'bin\toguz.exe'
$champion=Join-Path $project 'models\value-v1.json'
$data=Join-Path $run 'positions.jsonl'
$candidate=Join-Path $run 'candidate.json'
& $engine dataset --games $Games --workers $Workers --depth $Depth --seed $Seed --sample-every 1 --model $champion --blend 1.0 --output $data
if ($LASTEXITCODE -ne 0) { throw 'Dataset generation failed' }
& $python training\train.py --data $data --out $candidate --epochs $Epochs --device cuda --threads 8
if ($LASTEXITCODE -ne 0) { throw 'Training failed' }
& $python tests\neural_checks.py $engine --model $candidate
if ($LASTEXITCODE -ne 0) { throw 'Model correctness checks failed' }
& $python tests\neural_arena.py --engine $engine --model $candidate --blend 1.0 --baseline-model $champion --baseline-blend 0.5 --nodes 0 --time-ms 100 --depth 30 --pairs 32 --workers 4 --seed ($Seed+10000000) --out (Join-Path $run 'arena.json')
if ($LASTEXITCODE -ne 0) { throw 'Arena failed' }
Write-Host "Training complete. Review $run\arena.json before replacing the current model."

