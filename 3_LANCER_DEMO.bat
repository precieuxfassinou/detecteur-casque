@echo off
REM ============================================================
REM  ETAPE 3 : Lancer la demonstration
REM  Double-clique le jour de la soutenance.
REM ============================================================
cd /d "%~dp0"
title Demonstration - Detecteur de motocycliste sans casque
call .venv\Scripts\activate.bat
python detection.py --source videos/demo.mp4
echo.
pause
