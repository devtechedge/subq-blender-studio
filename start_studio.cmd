@echo off
setlocal
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Programs\Python\Python312-arm64\python.exe"
if not exist "%PY%" set "PY=python"
echo Starting SubQ Blender Studio...
echo.
"%PY%" -m studio serve --open
echo.
echo Studio stopped.
pause
