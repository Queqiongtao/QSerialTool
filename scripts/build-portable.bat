@echo off
rem Build the portable folder distribution: fast startup without PyInstaller onefile extraction.
setlocal

set "SCRIPT=%~dp0build-portable.ps1"
if not exist "%SCRIPT%" (
  echo [build-portable] Missing script: %SCRIPT%
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%SCRIPT%" %*
set "CODE=%ERRORLEVEL%"

if "%CODE%"=="0" (
  echo [build-portable] OK. Artifacts are in dist\QSerialTool-portable and dist\QSerialTool-portable.zip.
) else (
  echo [build-portable] FAILED with exit code %CODE%.
)

rem Double-clicked batch files close their console instantly, so pause only for that case.
echo %cmdcmdline% | find /i "%~f0" >nul
if not errorlevel 1 if not defined QST_NO_PAUSE pause

endlocal & exit /b %CODE%
