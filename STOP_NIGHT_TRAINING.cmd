@echo off
setlocal
pushd "%~dp0"
if not exist "training\continuous\night-v03" mkdir "training\continuous\night-v03"
type nul > "training\continuous\night-v03\STOP"
if exist "training\continuous\night-max-v03\state.json" call STOP_MAX_TRAINING.cmd
echo Stop requested. The active phase will finish; the next phase will not start.
echo To resume, remove training\continuous\night-v03\STOP then run NIGHT_TRAINING.cmd.
popd
