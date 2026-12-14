@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0" || exit /b 1
if exist "%SystemDrive%\Python314\python.exe" (
  "%SystemDrive%\Python314\python.exe" -I -B prepare_local_files.py --rollback
) else (
  where py.exe >nul 2>nul
  if errorlevel 1 (
    python.exe -I -B prepare_local_files.py --rollback
  ) else (
    py.exe -3 -I -B prepare_local_files.py --rollback
  )
)
set "result=%errorlevel%"
if not "%result%"=="0" echo Switch failed. Check the message above before restarting Local Files.
pause
exit /b %result%
