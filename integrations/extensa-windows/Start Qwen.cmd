@echo off
setlocal
if not defined EXTENSA_HOME set "EXTENSA_HOME=D:\LocalAI\Extensa"
if exist "%EXTENSA_HOME%\desktop-runtime\Scripts\pythonw.exe" (
  start "" "%EXTENSA_HOME%\desktop-runtime\Scripts\pythonw.exe" "%~dp0Start Qwen.pyw"
  exit /b
)
where.exe pyw.exe >nul 2>&1
if not errorlevel 1 (
  start "" pyw.exe -3 "%~dp0Start Qwen.pyw"
  exit /b
)
where.exe pythonw.exe >nul 2>&1
if not errorlevel 1 (
  start "" pythonw.exe "%~dp0Start Qwen.pyw"
  exit /b
)
echo Python 3 with Tk is required. Install it for Windows, then open Start Qwen.cmd again.
pause
exit /b 1
