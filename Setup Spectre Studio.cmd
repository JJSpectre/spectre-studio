@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto wrong_folder
if not exist ".venv\Scripts\pythonw.exe" goto wrong_folder
if not exist "study_chat.py" goto wrong_folder
if not exist "study_chat.html" goto wrong_folder
if not exist "study_app.pyw" goto wrong_folder
if not exist "spectre-studio.ico" goto wrong_folder
if not exist "SpectreStudio.cs" goto wrong_folder
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" goto no_compiler
echo Installing pywebview in the existing rag-study environment...
".venv\Scripts\python.exe" -m pip install pywebview
if errorlevel 1 goto failed
echo Building SpectreStudio.exe...
"%CSC%" /nologo /target:winexe /win32icon:spectre-studio.ico /out:SpectreStudio.exe SpectreStudio.cs
if errorlevel 1 goto failed
echo Making the Desktop and Start Menu shortcuts...
start "" /wait SpectreStudio.exe --make-shortcuts
if errorlevel 1 goto failed
echo.
echo Setup complete. Open Spectre Studio from your desktop or the Start Menu.
echo To pin it, right-click its taskbar button while it is open
echo and choose Pin to taskbar.
pause
exit /b 0

:wrong_folder
echo Copy the desktop files into your existing rag-study folder
echo next to study_chat.py and study_chat.html, then try again.
pause
exit /b 1

:no_compiler
echo The C# compiler that comes with Windows (.NET Framework 4) was not found.
pause
exit /b 1

:failed
echo.
echo Setup did not finish. Check the error above.
pause
exit /b 1
