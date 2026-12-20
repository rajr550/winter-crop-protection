# Local build only. Run from a trusted checkout. Never reads AWS credentials.
param([string]$Python = "$PSScriptRoot\.venv-pwa\Scripts\python.exe", [string]$Uv = "uv")
$ErrorActionPreference = "Stop"
Push-Location $PSScriptRoot
try {
    & $Python -B -c "import sys;sys.exit(sys.version_info[:2] != (3,12))"
    if ($LASTEXITCODE) { throw "Use Python 3.12" }
    & $Uv pip check --python $Python
    if ($LASTEXITCODE) { throw "Dependency check failed" }
    npm.cmd ci --prefix frontend/design --ignore-scripts --no-audit --no-fund
    if ($LASTEXITCODE) { throw "Frontend dependency installation failed" }
    npm.cmd run build --prefix frontend/design
    if ($LASTEXITCODE) { throw "Frontend build failed" }
    $target = Join-Path ".localdeps" ("build-" + [guid]::NewGuid().ToString("N"))
    & $Uv pip install --target $target --python-platform x86_64-manylinux2014 --python-version 3.12 --only-binary :all: -r infra/requirements-mumbai-linux.txt
    if ($LASTEXITCODE) { throw "Lambda dependency installation failed" }
    & $Python -B -X utf8 infra/package_pilot.py --deps $target
    if ($LASTEXITCODE) { throw "Package validation failed" }
    & $Python -B mumbai_release.py release
    if ($LASTEXITCODE) { throw "Release preview failed" }
} finally {
    Pop-Location
}
