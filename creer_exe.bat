@echo off
cd /d "%~dp0"
where python >nul 2>nul
if %ERRORLEVEL%==0 (
  set PY=python
) else (
  set PY=py
)
%PY% -m pip install pyinstaller
%PY% -m PyInstaller --noconfirm --clean --onefile --name BotPL --add-data "Ligues_5ans;Ligues_5ans" --add-data "PL_matchs_2023_2026.csv;." bot.py
echo Fichier cree : dist\BotPL.exe
pause
