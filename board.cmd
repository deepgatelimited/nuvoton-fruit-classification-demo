@echo off
rem One entry point for the demo on Windows. Run board without arguments for the list of commands.
rem This starter only finds a Python. The commands are in tools\board.py.
rem
rem Each candidate must really run: the "python" of a fresh Windows only points to the Microsoft Store.
rem There are no labels and no brackets in here, so nothing in the arguments can break it.
setlocal
set "PY="
"%~dp0.venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && set "PY=venv"
if not defined PY py -3 -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && set "PY=py"
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 8))" >nul 2>&1 && set "PY=python"
if not defined PY echo No Python found. Install Python 3.13, for example with: winget install Python.Python.3.13
if not defined PY exit /b 1
if "%PY%"=="venv" "%~dp0.venv\Scripts\python.exe" "%~dp0tools\board.py" %*
if "%PY%"=="py" py -3 "%~dp0tools\board.py" %*
if "%PY%"=="python" python "%~dp0tools\board.py" %*
exit /b %ERRORLEVEL%
