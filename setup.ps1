$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    py -3.13 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 is required for this Windows setup.' }
}
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (Test-Path -LiteralPath 'requirements.lock') {
    & $pythonPath -m pip install -r requirements.lock
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    & $pythonPath -m pip install -e '.[dev]' --no-deps
} else {
    & $pythonPath -m pip install -e '.[dev]'
}
if ($LASTEXITCODE -ne 0) { throw 'Python package installation failed.' }
& $pythonPath scripts\setup_database.py
if ($LASTEXITCODE -ne 0) { throw 'Database setup failed. See docs/phase3.md for PostgreSQL installation.' }
& $pythonPath scripts\setup_models.py
if ($LASTEXITCODE -ne 0) { throw 'Model setup failed. Run setup again to retry.' }
Push-Location apps\web
try {
    npm.cmd ci
    if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
} finally { Pop-Location }
Write-Output 'Setup complete. Run .\start.ps1 to open VoiceOps.'
