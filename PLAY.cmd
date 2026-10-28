@echo off
cd /d "%~dp0"
python app\play.py
if errorlevel 1 pause
