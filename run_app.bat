@echo off
setlocal ENABLEDELAYEDEXPANSION

REM Create venv if not exists
if not exist .venv (
  py -3 -m venv .venv
)

call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt

REM Run the app
set HOST=%HOST%
if "%HOST%"=="" set HOST=127.0.0.1
set PORT=%PORT%
if "%PORT%"=="" set PORT=8000

uvicorn app.main:app --host %HOST% --port %PORT% --reload
