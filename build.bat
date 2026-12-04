@echo off
rem Buduje Ksenia\Ksenia.exe. Wystarczy dwukrotnie kliknac ten plik.
rem Wymaga programu uv (https://docs.astral.sh/uv/) - skrypt sprawdzi, czy jest, i podpowie jak zainstalowac.
cd /d "%~dp0"

where uv >nul 2>&1
if errorlevel 1 goto brak_uv

echo Budowanie Ksenia.exe. Za pierwszym razem uv pobiera Pythona i biblioteki
echo (kilkaset MB), wiec to moze potrwac kilka minut. Poczekaj.
echo.
uv run build.py --quiet
if errorlevel 1 goto blad

echo.
echo === GOTOWE. Plik Ksenia.exe jest w folderze "Ksenia". ===
goto koniec

:brak_uv
echo Nie znaleziono programu "uv", ktory jest potrzebny do zbudowania Ksenii.
echo uv jest darmowy i bezpieczny (https://docs.astral.sh/uv/). Instaluje sie raz.
echo.
choice /c TN /m "Zainstalowac uv teraz? (T = tak, N = nie)"
if errorlevel 2 goto bez_instalacji

where winget >nul 2>&1
if errorlevel 1 goto instaluj_powershell
echo.
echo Instalowanie uv przez winget...
winget install --id=astral-sh.uv -e --accept-package-agreements --accept-source-agreements
if errorlevel 1 goto blad_instalacji
goto po_instalacji

:instaluj_powershell
echo.
echo Instalowanie uv przez PowerShell...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if errorlevel 1 goto blad_instalacji

:po_instalacji
echo.
echo === uv zainstalowany. ===
echo ZAMKNIJ to okno i kliknij build.bat jeszcze raz (nowo zainstalowany program
echo jest widoczny dopiero w nowym oknie).
goto koniec

:bez_instalacji
echo.
echo Dobrze, nic nie instaluje. Zainstaluj uv sam wedlug instrukcji:
echo   https://docs.astral.sh/uv/getting-started/installation/
echo (w skrocie, w oknie PowerShell: winget install --id=astral-sh.uv -e)
echo Potem zamknij to okno i kliknij build.bat jeszcze raz.
goto koniec

:blad_instalacji
echo.
echo Instalacja uv sie nie udala. Sprobuj recznie:
echo   https://docs.astral.sh/uv/getting-started/installation/
goto koniec

:blad
echo.
echo === BLAD: budowanie sie nie udalo. Przeczytaj komunikaty powyzej. ===

:koniec
echo.
pause
