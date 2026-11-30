@echo off
setlocal
cd /d "%~dp0"
title Transcriber - setup
rem "auto" = started by a Transcribe file: no ALL DONE message, carry on afterwards.
set "AUTO=%~1"

echo "%~dp0" | find /i "\Temp\" >nul
if not errorlevel 1 goto inzip
echo "%~dp0" | find /i "OneDrive" >nul
if not errorlevel 1 goto onedrive
:start

set "TOOLS=%~dp0tools"
set "UV=%~dp0tools\uv\uv.exe"
set "UV_PYTHON_INSTALL_DIR=%~dp0tools\python"
set "UV_CACHE_DIR=%~dp0tools\cache"

echo.
if "%AUTO%"=="auto" goto intro_auto
echo  Setting up the transcriber. This needs internet and takes 5-20 minutes.
echo  Leave this window open until it says ALL DONE.
goto intro_done
:intro_auto
echo  The transcriber first has to set itself up. This happens only once,
echo  needs internet and takes 5-20 minutes. Leave this window open.
:intro_done
echo.

echo  [1/3] Downloading the installer...
if exist "%UV%" goto have_uv
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; $ErrorActionPreference='Stop'; $z=Join-Path $env:TEMP 'uv-windows.zip'; Invoke-WebRequest -UseBasicParsing -Uri 'https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip' -OutFile $z; Expand-Archive -Force -Path $z -DestinationPath (Join-Path $env:TOOLS 'uv'); Remove-Item $z"
if not exist "%UV%" goto failed
:have_uv

echo.
echo  [2/3] Installing Python and the speech recognition software...
"%UV%" venv --allow-existing --python 3.12 .venv
if errorlevel 1 goto failed
"%UV%" pip install --python .venv\Scripts\python.exe -r requirements.txt
if errorlevel 1 goto failed

echo.
echo  [3/3] Downloading the speech and speaker models (about 1.7 GB)...
.venv\Scripts\python.exe transcribe.py --download-only
if errorlevel 1 goto failed

rem The Transcribe files compare this copy with requirements.txt to see whether
rem setup has to run (again, after an update).
copy /y requirements.txt "%TOOLS%\installed-requirements.txt" >nul
if "%AUTO%"=="auto" exit /b 0

echo.
echo  ============================================================
echo   ALL DONE. You can close this window.
echo   To transcribe, double-click "2 - Transcribe - fast.bat"
echo  ============================================================
echo.
pause
exit /b 0

:failed
echo.
echo  Setup did not finish. Check the internet connection and try again.
echo  If it keeps failing, take a screenshot of this window.
echo.
pause
exit /b 1

:inzip
echo.
echo  It looks like this is running from inside the ZIP file.
echo  First right-click the ZIP, choose "Extract All...", then open the
echo  extracted folder and start the file from there.
echo.
pause
exit /b 1

:onedrive
echo.
echo  This folder is inside OneDrive, which would try to upload several GB
echo  of speech model files. It is better to move the whole folder to
echo  C:\Transcriber first, then start the file again from there.
echo.
echo  Close this window to stop, or press a key to continue anyway.
pause >nul
goto start
