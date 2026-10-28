@echo off
setlocal
pushd "%~dp0"
if not exist "training\continuous\night-max-v03\deepseek" mkdir "training\continuous\night-max-v03\deepseek"
type nul > "training\continuous\night-max-v03\STOP"
type nul > "training\continuous\night-max-v03\deepseek\STOP"
echo Stop requested. Local training finishes the active phase.
echo DeepSeek finishes its current request and saves its move checkpoint.
echo To resume, remove both STOP files, then run MAX_TRAINING.cmd.
popd
