@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Budowanie Ksenia.exe ===
python --version >nul 2>&1 || (echo Brak Pythona. Zainstaluj go z python.org i zaznacz "Add to PATH". & pause & exit /b 1)
python -m pip install --upgrade pyinstaller || (pause & exit /b 1)
python -m PyInstaller --onefile --clean --noconfirm --name Ksenia --icon ikona.ico --add-data "www;www" ksenia_serwer.py || (pause & exit /b 1)
if not exist Ksenia mkdir Ksenia
copy /y dist\Ksenia.exe Ksenia\Ksenia.exe >nul
rmdir /s /q build 2>nul
del /q Ksenia.spec 2>nul
echo.
echo Gotowe: folder "Ksenia" z plikiem Ksenia.exe
echo Folder "dane" utworzy sie obok exe przy pierwszym uruchomieniu.
pause
