@echo off
REM ============================================================
REM  ETAPE 2 : Diagnostic complet avant la soutenance
REM ============================================================
cd /d "%~dp0"
title Verification - Detecteur de casque
call .venv\Scripts\activate.bat
python verifier_installation.py
echo.
pause
