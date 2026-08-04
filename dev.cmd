@echo off
setlocal

set "ROOT=%~dp0"
set "VENV_PY=%ROOT%.venv\Scripts\python.exe"
set "WHEEL_OUT=%ROOT%outputs\wheels"

if /I "%~1"=="bootstrap" goto bootstrap
if /I "%~1"=="test" goto test
if /I "%~1"=="build" goto build
if /I "%~1"=="check" goto check
if /I "%~1"=="serve-mcp" goto serve_mcp

echo Usage: dev.cmd bootstrap^|test^|build^|check^|serve-mcp
exit /b 2

:bootstrap
if not exist "%VENV_PY%" python -m venv "%ROOT%.venv" || exit /b 1
"%VENV_PY%" -m pip install --force-reinstall --no-cache-dir --no-index --no-deps --no-build-isolation ^
  "%ROOT%cordis-core" "%ROOT%cordis-memory" "%ROOT%cordis-runtime" "%ROOT%cordis-planner" "%ROOT%cordis-socrates" "%ROOT%cordis-bridge" "%ROOT%cordis" || exit /b 1
echo CORDIS development environment is ready.
exit /b 0

:test
if not exist "%VENV_PY%" call "%~f0" bootstrap || exit /b 1
"%VENV_PY%" "%ROOT%scripts\check.py" || exit /b 1
exit /b 0

:build
if not exist "%VENV_PY%" call "%~f0" bootstrap || exit /b 1
if not exist "%WHEEL_OUT%" mkdir "%WHEEL_OUT%" || exit /b 1
del /q "%WHEEL_OUT%\cordis_*.whl" 2>nul
"%VENV_PY%" -m pip wheel --no-cache-dir --no-deps --no-build-isolation ^
  -w "%WHEEL_OUT%" ^
  "%ROOT%cordis-core" "%ROOT%cordis-memory" "%ROOT%cordis-runtime" "%ROOT%cordis-planner" "%ROOT%cordis-socrates" "%ROOT%cordis-bridge" "%ROOT%cordis" || exit /b 1
exit /b 0

:check
call "%~f0" test || exit /b 1
call "%~f0" build || exit /b 1
"%VENV_PY%" "%ROOT%scripts\release_check.py" || exit /b 1
echo All CORDIS checks passed.
exit /b 0

:serve_mcp
if not exist "%VENV_PY%" call "%~f0" bootstrap || exit /b 1
"%VENV_PY%" -m cordis_bridge.mcp_server --data-dir "%ROOT%.cordis"
exit /b %ERRORLEVEL%
