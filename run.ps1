$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    py -3 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.11 or newer first.' }
}
# Install only when something is missing, so Aurora also starts quickly and offline.
& ./.venv/Scripts/python.exe -c 'import PyQt6.QtWidgets, requests' 2>$null
if ($LASTEXITCODE -ne 0) {
    & ./.venv/Scripts/python.exe -m pip install -r requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
& ./.venv/Scripts/python.exe -m aurora
