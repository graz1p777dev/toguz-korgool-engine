@echo off
setlocal
pushd "%~dp0"
if defined TOGUZ_TRAIN_PYTHON (
  set "TRAIN_PYTHON=%TOGUZ_TRAIN_PYTHON%"
) else (
  if exist "%~dp0.venv\Scripts\python.exe" (
    set "TRAIN_PYTHON=%~dp0.venv\Scripts\python.exe"
  ) else (
    set "TRAIN_PYTHON=%~dp0.venv\Scripts\python.exe"
  )
)
if not exist "%TRAIN_PYTHON%" (
  echo Python environment with PyTorch CUDA is required.
  echo Set TOGUZ_TRAIN_PYTHON to its python.exe path, or create .venv.
  popd
  exit /b 1
)
set "DEEPSEEK_ARGS="
if defined TOGUZ_DEEPSEEK_KEY_FILE (
  set DEEPSEEK_ARGS=--deepseek-key-file "%TOGUZ_DEEPSEEK_KEY_FILE%"
)
echo Max training: 16 generation workers, CUDA training, 16 equal-node arena workers.
echo Run: training\continuous\night-max-v03. See training\MAX_RU.md.
echo Stop at phase boundary: STOP_MAX_TRAINING.cmd. Ctrl+C interrupts now.
if exist "training\continuous\night-max-v03\STOP" echo Training is paused. Remove the run STOP file to resume.
if exist "training\continuous\night-max-v03\deepseek\STOP" echo DeepSeek is paused. Remove its STOP file to resume cloud matches.
"%TRAIN_PYTHON%" training\continuous_max.py --run-dir training\continuous\night-max-v03 --initial-model models\night-start-v03.json --engine bin\toguz.exe --rounds 0 --games 5000 --depth 8 --workers 16 --epochs 300 --patience 30 --batch-size 8192 --lr .0002 --device cuda --threads 8 --arena-pairs 64 --arena-ms 0 --arena-nodes 400000 --arena-workers 16 --arena-depth 30 --keep-archives 0 %DEEPSEEK_ARGS% %*
set "TRAIN_RESULT=%ERRORLEVEL%"
popd
exit /b %TRAIN_RESULT%
