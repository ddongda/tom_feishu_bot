$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

$pythonExe = Join-Path $PSScriptRoot "venv\Scripts\python.exe"
if (-not (Test-Path $pythonExe)) {
    Write-Error "Virtual environment not found at $pythonExe"
    exit 1
}

Write-Host "Starting Antigravity Feishu Bot..." -ForegroundColor Cyan
& $pythonExe main.py
