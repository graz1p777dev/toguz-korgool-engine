@echo off
setlocal
pushd "%~dp0"
echo Overnight local training: 16 CPU generation workers, CUDA training.
echo New run: training\continuous\night-v03 . No paid services.
echo Stop after the active phase: run STOP_NIGHT_TRAINING.cmd . Ctrl+C interrupts now.
if exist "training\continuous\night-v03\STOP" (
  echo Training is paused. Delete training\continuous\night-v03\STOP to resume.
)
call START_TRAINING.cmd --run-dir training\continuous\night-v03 --initial-model models\night-start-v03.json --engine bin\toguz.exe --rounds 0 --games 5000 --depth 8 --workers 16 --epochs 300 --patience 30 --batch-size 8192 --lr .0002 --device cuda --threads 8 --arena-pairs 64 --arena-ms 100 --arena-workers 4 --arena-depth 30 --keep-archives 0 %*
set "TRAIN_RESULT=%ERRORLEVEL%"
popd
exit /b %TRAIN_RESULT%
