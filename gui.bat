@echo off
REM GUI (opcjonalne, README 13): wgranie pliku i widok obok siebie dokument i JSON.
REM   gui.bat                 http://localhost:8765/, otwiera przegladarke
REM   gui.bat --no-api        bez modeli przez API
REM   gui.bat --port 9000 --no-browser
REM Pierwsze uruchomienie tworzy .venv i instaluje zaleznosci z requirements.txt.
cd /d "%~dp0"
if not exist .venv (
  py -3.13 -m venv .venv || python -m venv .venv
  .venv\Scripts\python -m pip install --upgrade pip
  .venv\Scripts\python -m pip install -r requirements.txt
)
.venv\Scripts\python -m odwolania2json.gui %*
