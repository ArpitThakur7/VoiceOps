$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) { throw 'Run .\setup.ps1 first.' }
& .\.venv\Scripts\python.exe scripts\run.py
if ($LASTEXITCODE -ne 0) { throw 'VoiceOps stopped with an error. Check runtime/logs and the message above.' }
