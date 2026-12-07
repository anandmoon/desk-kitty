@echo off
REM Builds the Windows installer:  dist\Desk-Kitty-Setup-1.1.0.exe
REM Needs: Python 3.11+ (python.org, "Add to PATH" ticked) and Inno Setup 6 (https://jrsoftware.org/isdl.php)
setlocal
cd /d "%~dp0"

if not exist .venv-win (
    python -m venv .venv-win || goto :fail
)
call .venv-win\Scripts\activate.bat || goto :fail
python -m pip install --upgrade pip >nul
pip install -r requirements.txt || goto :fail

pyinstaller desk_kitty.spec --noconfirm || goto :fail

set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%LocalAppData%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
    echo.
    echo Inno Setup 6 not found. Install it from https://jrsoftware.org/isdl.php and run this again.
    echo The app itself is ready in "dist\Desk Kitty\Desk Kitty.exe".
    exit /b 1
)
"%ISCC%" packaging\windows\DeskKitty.iss || goto :fail

echo.
echo Done:  dist\Desk-Kitty-Setup-1.1.0.exe
exit /b 0

:fail
echo.
echo Build failed - see the messages above.
exit /b 1
