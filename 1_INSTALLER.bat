@echo off
REM ============================================================
REM  ETAPE 1 : Installation automatique (a lancer UNE SEULE FOIS)
REM  Double-clique sur ce fichier.
REM ============================================================
cd /d "%~dp0"
title Installation - Detecteur de casque

echo.
echo ============================================================
echo   INSTALLATION DU PROJET
echo ============================================================
echo.

REM --- Garde-fou : refuse de s'installer dans un conteneur Windows Store ---
echo %CD% | findstr /I "AppData\\Local\\Packages" >nul
if not errorlevel 1 (
    echo.
    echo  ARRET : le projet se trouve dans un dossier sandboxe Windows Store
    echo  ^(AppData\Local\Packages\...^). Python ne peut pas y creer d'environnement
    echo  virtuel, et le contenu peut etre efface sans prevenir.
    echo.
    echo  Deplace le dossier vers un chemin court, par exemple :
    echo     C:\Projets\detecteur-casque
    echo.
    echo  Puis relance ce script depuis le nouvel emplacement.
    echo.
    pause
    exit /b 1
)

echo [1/4] Verification de Python...
python --version
if errorlevel 1 (
    echo.
    echo  ERREUR : Python n'est pas installe ou pas dans le PATH.
    echo  Telecharge-le sur https://www.python.org/downloads/
    echo  IMPORTANT : coche "Add Python to PATH" pendant l'installation.
    echo.
    pause
    exit /b 1
)

echo.
echo [2/4] Creation de l'environnement virtuel...
if not exist ".venv" python -m venv .venv

echo.
echo [3/4] Installation de PyTorch avec support GPU (CUDA 12.1)...
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install torch torchvision --index-url https://download.pytorch.org/whl/cu121

echo.
echo [4/4] Installation des autres dependances...
pip install -r requirements.txt

echo.
echo ============================================================
echo   INSTALLATION TERMINEE
echo   Etape suivante : lance 2_VERIFIER.bat
echo ============================================================
echo.
pause
