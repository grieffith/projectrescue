@echo off
setlocal
cd /d "%~dp0" || exit /b 1
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; import tkinter; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        py -3 "%~dp0projectrescue.py"
        goto :finished
    )
)
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys; import tkinter; sys.exit(0 if sys.version_info >= (3,10) else 1)" >nul 2>&1
    if not errorlevel 1 (
        python "%~dp0projectrescue.py"
        goto :finished
    )
)
echo Python 3.10 or newer with Tkinter is required.
echo Install Python from https://www.python.org/downloads/windows/
echo Make sure Tcl/Tk and the Python launcher are included.
pause
exit /b 1
:finished
if errorlevel 1 (
    echo.
    echo ProjectRescue could not start or stopped with an error.
    pause
    exit /b 1
)
exit /b 0
