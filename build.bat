@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Budowanie Ksenia.exe ===
python --version >nul 2>&1 || (echo Brak Pythona. Zainstaluj go z python.org i zaznacz "Add to PATH". & pause & exit /b 1)
python -m pip install --upgrade pyinstaller -r wymagania.txt || (pause & exit /b 1)
echo.
echo === Testy serwera (podstawione usługi, bez kluczy) ===
python -m unittest discover -s testy || (echo Testy nie przeszły – exe nie zostanie zbudowany. & pause & exit /b 1)
echo.
python -m PyInstaller --onefile --clean --noconfirm --name Ksenia --icon ikona.ico --noconsole --add-data "www;www" --add-data "ikona.ico;." --hidden-import zasobnik --hidden-import pystray._win32 --collect-submodules anthropic ksenia_serwer.py || (pause & exit /b 1)
if not exist Ksenia mkdir Ksenia
copy /y dist\Ksenia.exe Ksenia\Ksenia.exe >nul
rmdir /s /q build 2>nul
del /q Ksenia.spec 2>nul
echo.
echo Gotowe: folder "Ksenia" z plikiem Ksenia.exe
echo Folder "dane" utworzy sie obok exe przy pierwszym uruchomieniu.
if not "%1"=="/cicho" pause
