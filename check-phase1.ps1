param([switch]$All, [switch]$Tcp)
$ErrorActionPreference = "Stop"
$flags = @()
if ($All) { $flags += "--all" }
if ($Tcp) { $flags += "--tcp" }
& (Join-Path $PSScriptRoot ".venv/Scripts/python.exe") -X utf8 (Join-Path $PSScriptRoot "verify_phase1.py") @flags
if ($LASTEXITCODE) { throw "Phase 1 check failed. See the report printed above." }
