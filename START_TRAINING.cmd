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
  echo See training\CONTINUOUS_RU.md.
  popd
  exit /b 1
)
"%TRAIN_PYTHON%" training\continuous.py %*
set "TRAIN_RESULT=%ERRORLEVEL%"
popd
exit /b %TRAIN_RESULT%
