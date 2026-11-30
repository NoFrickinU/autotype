@echo off
title Natural Docs Typer Launcher
pushd "%~dp0"

if exist "natural_typer.py" goto :check_size
if exist "natural_typer.py.txt" ren "natural_typer.py.txt" "natural_typer.py"
if exist "natural_typer.py" goto :check_size

echo [ERROR] "natural_typer.py" was not found in "%CD%".
goto :done

:check_size
for %%I in ("natural_typer.py") do if %%~zI==0 (
    echo [ERROR] "natural_typer.py" is empty. Paste the Python code into it and save.
    goto :done
)

set "SYS_PYTHON="
py -3 -c "import tkinter" >nul 2>nul
if %errorlevel%==0 set "SYS_PYTHON=py -3"
if defined SYS_PYTHON goto :run_app

python -c "import tkinter" >nul 2>nul
if %errorlevel%==0 set "SYS_PYTHON=python"
if defined SYS_PYTHON goto :run_app

echo [ERROR] Python 3 with Tkinter was not found.
goto :done

:run_app
echo Launching Natural Docs Typer...
%SYS_PYTHON% -X faulthandler natural_typer.py

:done
echo.
popd
pause