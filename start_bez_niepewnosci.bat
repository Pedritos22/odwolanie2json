@echo off
REM Jak start.bat, ale bez oznaczania niepewnosci typu dokumentu (README 13).
REM   start_bez_niepewnosci.bat            input\ do output\, slady w traces\
REM   start_bez_niepewnosci.bat --no-api   bez modeli przez API
call "%~dp0start.bat" --no-uncertainty %*
