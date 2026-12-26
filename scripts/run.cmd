@echo off
rem Knowledge Ark launcher for Windows (no execution-policy change required).
setlocal
set "ARK_SCRIPT=%~dp0run.ps1"
where pwsh >nul 2>nul
if %errorlevel%==0 (
  pwsh -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%ARK_SCRIPT%" %*
) else (
  powershell -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%ARK_SCRIPT%" %*
)
exit /b %errorlevel%
