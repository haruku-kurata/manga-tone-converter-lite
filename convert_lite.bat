@echo off
chcp 65001 >nul
rem Drag ONE image file onto this file (Lite version).
rem Output goes to manga_out folder next to this file.
cd /d %~dp0
if "%~1"=="" (
  echo Drag one image file onto convert_lite.bat.
  pause
  exit /b 1
)
py manga_convert_lite.py "%~1" -o manga_out
if errorlevel 1 python manga_convert_lite.py "%~1" -o manga_out
echo Done. See manga_out folder.
pause
