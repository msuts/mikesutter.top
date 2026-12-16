@echo off
rem Double-click this file to open the form for writing and publishing pages.
rem It runs _form.py; closing the browser tab (or this window) stops it.
setlocal
cd /d "%~dp0"
title New Post - mikesutter.top

where python >nul 2>nul
if errorlevel 1 goto nopython

rem Are the packages in requirements.txt installed, in exactly those versions?
python -c "import importlib.metadata as m, re, sys; want = re.findall(r'(?m)^([A-Za-z0-9_.-]+)==(\S+)', open('requirements.txt').read()); sys.exit(0 if all(m.version(n) == v for n, v in want) else 1)" >nul 2>nul
if not errorlevel 1 goto run

echo The form needs the packages listed in requirements.txt: the same
echo Markdown version that the live site is built with.
echo.
choice /c YN /m "Install them now for your Windows user"
if errorlevel 2 goto end
python -m pip install --user -r requirements.txt
if errorlevel 1 goto failed

:run
python _form.py
if errorlevel 1 goto failed
goto end

:nopython
echo Python is not installed, or not on the PATH.
echo Install it from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH", then double-click this file again.
pause
goto end

:failed
echo.
echo Something went wrong: see the messages above.
pause

:end
endlocal
