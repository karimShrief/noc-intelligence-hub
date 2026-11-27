@echo off
setlocal
cd /d "%~dp0"
runtime\python.exe -I -S -B -u app.py serve
if errorlevel 1 pause
