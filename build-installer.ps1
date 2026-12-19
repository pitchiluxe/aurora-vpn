param([string]$InnoCompiler, [switch]$Clean)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$env:PYINSTALLER_CONFIG_DIR = Join-Path $PSScriptRoot 'build\cache'
if (-not (Test-Path -LiteralPath $python)) { throw 'Create the project .venv and install requirements.txt first.' }
if (-not $InnoCompiler) {
    $candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
    )
    $InnoCompiler = $candidates | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
}
if (-not $InnoCompiler) { throw 'Install Inno Setup 6 or pass -InnoCompiler with the full ISCC.exe path.' }
& $python -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
$originalBuildPath = $env:PATH
try {
    # Native tools in the agent/host PATH can contain incompatible copies of
    # Windows ICU and CRT libraries. Never let dependency analysis search them.
    $basePython = & $python -c 'import sys; print(sys.base_prefix)'
    $env:PATH = @(
        (Split-Path $python), $basePython,
        (Join-Path $PSScriptRoot '.venv\Lib\site-packages\PyQt6\Qt6\bin'),
        (Join-Path $env:SystemRoot 'System32'), $env:SystemRoot
    ) -join ';'
    $packArguments = @('-m','PyInstaller','--noconfirm','--windowed','--name','AuroraVPN','--icon','aurora/assets/aurora.ico','--version-file','installer/version-info.txt','--add-data','aurora/assets;aurora/assets')
    if ($Clean) { $packArguments += '--clean' }
    & $python @packArguments launcher.py
    if ($LASTEXITCODE -ne 0) { throw 'Application packaging failed.' }
    & $python tools/verify_bundle.py
    if ($LASTEXITCODE -ne 0) { throw 'Packaged Windows library verification failed.' }
} finally {
    $env:PATH = $originalBuildPath
}
& $InnoCompiler installer/aurora.iss
if ($LASTEXITCODE -ne 0) { throw 'Installer compilation failed.' }
$version = & $python -c 'import aurora; print(aurora.__version__)'
$setup = "AuroraVPN-Setup-$version-x64.exe"
$hash = (Get-FileHash -LiteralPath "release/$setup" -Algorithm SHA256).Hash
Set-Content -LiteralPath release/SHA256SUMS.txt -Value "$hash  $setup" -Encoding ascii
Write-Output "$hash  $setup"
