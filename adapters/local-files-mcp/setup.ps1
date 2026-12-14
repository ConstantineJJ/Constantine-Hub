param(
    [string]$ConfigPath = $env:CONSTANTINE_FILES_CONFIG,
    [string]$PythonExe,
    [switch]$PrepareOnly
)
$ErrorActionPreference = 'Stop'
$Venv = Join-Path $PSScriptRoot '.venv'
$Python = Join-Path $Venv 'Scripts\python.exe'

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    if ($PythonExe) {
        & $PythonExe -I -m venv $Venv
    } elseif (Get-Command py.exe -ErrorAction SilentlyContinue) {
        & py.exe -3 -I -m venv $Venv
    } else {
        & python.exe -I -m venv $Venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the virtual environment.' }
}

& $Python -I -c "import struct,sys; sys.exit(0 if sys.version_info >= (3,10) and struct.calcsize('P') == 8 else 1)"
if ($LASTEXITCODE -ne 0) { throw 'Install 64-bit Python 3.10 or later.' }
& $Python -I -m pip install -e "$PSScriptRoot[inspection]"
if ($LASTEXITCODE -ne 0) { throw 'Could not install the inspection dependencies.' }

& $Python -B -I (Join-Path $PSScriptRoot 'verify_install.py')
if ($LASTEXITCODE -ne 0) { throw 'Local Files verification failed. Keep the previous launcher.' }
if ($PrepareOnly) { return }

if (-not $ConfigPath) {
    $ConfigPath = Join-Path $env:APPDATA 'ConstantineHub\local-files-mcp.json'
}
$ConfigPath = [IO.Path]::GetFullPath([Environment]::ExpandEnvironmentVariables($ConfigPath))
if (-not (Test-Path -LiteralPath $ConfigPath)) {
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($ConfigPath)) | Out-Null
    [IO.File]::Copy((Join-Path $PSScriptRoot 'config.example.json'), $ConfigPath, $false)
    Write-Warning 'Choose an existing, dedicated test folder before starting the server.'
}
Write-Host "Config: $ConfigPath"
Write-Host "Launcher: $PSScriptRoot\run_local_files_mcp.cmd"
Write-Host 'No tunnel profile was modified. See INSPECTION.md for migration and rollback.'
