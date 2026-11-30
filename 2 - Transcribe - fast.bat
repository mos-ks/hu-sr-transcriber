@echo off
setlocal
cd /d "%~dp0"
fc /b requirements.txt tools\installed-requirements.txt >nul 2>&1
if errorlevel 1 call ".\1 - Setup - run once.bat" auto
if errorlevel 1 exit /b 1
title Transcriber - fast
rem The update may replace this file, so the rest runs as one block that cmd reads in full first.
rem Dropped file names go through a delayed variable so a ) in a name cannot break the block.
set "ARGS=%*"
setlocal enabledelayedexpansion
(
  .venv\Scripts\python.exe update.py
  fc /b requirements.txt tools\installed-requirements.txt >nul 2>&1 || call ".\1 - Setup - run once.bat" auto
  .venv\Scripts\python.exe transcribe.py --model large-v3-turbo !ARGS!
  echo.
  pause
  exit /b
)