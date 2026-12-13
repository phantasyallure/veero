@echo off
rem Builds the Veero desktop app.
rem Work files and the result go to a plain folder in your user profile (%LOCALAPPDATA%\VeeroBuild), NOT inside Music, Documents,
rem OneDrive or another project: protection features on those folders can stop PyInstaller from creating its "dist" folder.
cd /d "%~dp0"
set "OUT=%LOCALAPPDATA%\VeeroBuild"
echo.
echo  Source folder : %CD%
echo  Build folder  : %OUT%

where python >nul 2>nul
if errorlevel 1 goto nopython
if not exist "yolo11n.pt" goto nomodel
if not exist "Veero.spec" goto nospec

echo.
echo  [1/3] Installing requirements...
python -m pip install -r requirements-desktop.txt
if errorlevel 1 goto fail

echo.
echo  [2/3] Building Veero.exe - this takes several minutes, do not close this window...
if exist "%OUT%" rmdir /s /q "%OUT%"
mkdir "%OUT%\dist"
if errorlevel 1 goto nofolder
python -m PyInstaller --noconfirm --clean --distpath "%OUT%\dist" --workpath "%OUT%\work" Veero.spec
if errorlevel 1 goto fail

echo.
echo  [3/3] Copying the result next to the program (optional)...
if exist "dist" rmdir /s /q "dist" >nul 2>nul
xcopy "%OUT%\dist\Veero" "dist\Veero\" /e /i /y /q >nul 2>nul
if errorlevel 1 goto nocopy
echo  Copied to %CD%\dist\Veero
goto done
:nocopy
echo  Could not copy into %CD%\dist - use the build folder instead.
:done
echo.
echo  Done.  Veero.exe is here:
echo     %OUT%\dist\Veero\Veero.exe
echo  To give it to a client: send the whole Veero folder, or compile installer.iss with Inno Setup.
start "" explorer "%OUT%\dist\Veero"
pause
exit /b 0

:nopython
echo.
echo  Python was not found. Install Python 3.10 to 3.12 from python.org, tick "Add python.exe to PATH", then run this file again.
goto fail
:nomodel
echo.
echo  yolo11n.pt is missing next to build.bat. Copy the whole veero-software folder, not just build.bat.
goto fail
:nospec
echo.
echo  Veero.spec is missing next to build.bat. Copy the whole veero-software folder, not just build.bat.
goto fail
:nofolder
echo.
echo  Windows would not let this script create:  %OUT%
echo  Check your antivirus / "Controlled folder access", then run again.
goto fail
:fail
echo.
echo  Build failed - read the lines above (copy the FIRST error line if you ask for help).
pause
exit /b 1
