@echo off
setlocal
cd /d "%~dp0"
runtime\python.exe -I -S -B app.py setup
if errorlevel 1 pause
