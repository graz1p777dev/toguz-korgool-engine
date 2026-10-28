param(
    [string]$Python = "python",
    [string]$Engine = "bin\toguz.exe",
    [int]$Games = 5000,
    [int]$Depth = 8,
    [int]$Epochs = 500,
    [int]$Workers = 16,
    [int]$Seed = 20261029,
    [string]$Device = "cuda"
)
$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    New-Item -ItemType Directory -Force training\data,models | Out-Null
    & $Engine dataset --games $Games --workers $Workers --depth $Depth --seed $Seed --sample-every 1 --output training\data\teacher-latest.jsonl
    if ($LASTEXITCODE -ne 0) { throw "Dataset generation failed" }
    & $Python training\train.py --data training\data\teacher-latest.jsonl --out models\candidate.json --epochs $Epochs --batch-size 8192 --device $Device
    if ($LASTEXITCODE -ne 0) { throw "Training failed" }
    Write-Host "Candidate saved to models/candidate.json. Run the separate paired-opening arena before replacing the selected model."
} finally { Pop-Location }
