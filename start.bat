@echo off
REM Uruchomienie: wszystkie pliki z input\ do JSON-ow w output\ (README 13).
REM   start.bat            domyslnie input\ do output\, slady w traces\
REM   start.bat --no-api   bez modeli przez API
REM   Domyslnie z oznaczaniem niepewnosci typu; bez niego: start_bez_niepewnosci.bat
REM Pierwsze uruchomienie tworzy .venv i instaluje zaleznosci z requirements.txt.
cd /d "%~dp0"
if not exist .venv (
  py -3.13 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -m odwolania2json --input input --output output --trace traces %*
