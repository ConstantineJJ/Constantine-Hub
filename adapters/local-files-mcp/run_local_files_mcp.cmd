@echo off
setlocal DisableDelayedExpansion
set "HERE=%~dp0"
set "PYTHON=%HERE%.venv\Scripts\python.exe"

if not exist "%PYTHON%" (
  >&2 echo Local Files MCP virtual environment is missing.
  >&2 echo Run setup.ps1 first.
  exit /b 2
)

"%PYTHON%" -B -I -c "import runpy,sys;sys.path.insert(0,sys.argv[1]);runpy.run_module(sys.argv[2],run_name='__main__')" "%~dp0src" local_files_mcp.server
exit /b %ERRORLEVEL%
