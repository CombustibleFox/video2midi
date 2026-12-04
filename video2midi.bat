@echo off
rem Double-click to open video2midi. Drop video files on this file to open them in it.
rem The first run installs what video2midi needs (numpy, opencv) if it is missing.
setlocal
cd /d "%~dp0"

set "PY="
set "PYW="
py -3 -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && (set "PY=py -3" & set "PYW=pyw -3")
if not defined PY python -c "import sys; sys.exit(sys.version_info < (3, 9))" >nul 2>nul && (set "PY=python" & set "PYW=pythonw")
if not defined PY goto :nopython

%PY% -c "import tkinter" >nul 2>nul || goto :notk
%PY% -c "import numpy, cv2" >nul 2>nul && goto :run

echo video2midi needs a couple of Python packages (numpy, opencv).
echo Installing them now - this only happens once...
echo.
%PY% -m pip install -r requirements.txt || goto :pipfailed
echo.

:run
start "" %PYW% video2midi.pyw %*
exit /b 0

:nopython
echo video2midi needs Python 3.9 or newer.
echo Get it from https://www.python.org/downloads/ and tick
echo "Add python.exe to PATH" while installing, then run this again.
echo.
pause
exit /b 1

:notk
echo This Python was installed without tkinter, which video2midi's window needs.
echo Reinstall Python from https://www.python.org/downloads/ with "tcl/tk and IDLE" ticked.
echo.
pause
exit /b 1

:pipfailed
echo.
echo Installing the packages failed. Check your internet connection, or run
echo     %PY% -m pip install -r requirements.txt
echo yourself to see what went wrong.
echo.
pause
exit /b 1
