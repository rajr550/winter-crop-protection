param([switch]$Models, [switch]$Smoke, [switch]$SetupOnly)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
foreach ($tool in @('uv','npm.cmd','node')) {
    if (!(Get-Command $tool -ErrorAction SilentlyContinue)) {
        throw "Install $tool first. See TEAM-START.md."
    }
}
$python = Join-Path $PSScriptRoot '.venv-pwa\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    uv venv .venv-pwa --python 3.12
    if ($LASTEXITCODE) {throw 'Python setup failed'}
}
$stamp = '.venv-pwa\team-build.txt'
$fingerprint = (Get-FileHash -LiteralPath @('requirements-phase2.txt','frontend/design/package-lock.json','frontend/design/farm.js','frontend/design/build.cjs')).Hash -join '-'
if (!(Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $fingerprint -or !(Test-Path 'frontend/design/farm.bundle.js')) {
    uv pip install --python $python -r requirements-phase2.txt
    if ($LASTEXITCODE) {throw 'Python dependencies failed'}
    npm.cmd ci --prefix frontend/design --no-audit --no-fund
    if ($LASTEXITCODE) {throw 'Frontend dependencies failed'}
    npm.cmd run build --prefix frontend/design
    if ($LASTEXITCODE) {throw 'Frontend build failed'}
    Set-Content -LiteralPath $stamp -Value $fingerprint
}
$flags = @('--preview')
if ($Models) {
    & .\prepare-phase2.ps1
    $flags += '--models'
}
if ($SetupOnly) {return}
if ($Smoke) {$flags += '--smoke'}
Write-Host 'Starting the private sample farm. Wait for the URL or PASS.'
& $python -X utf8 frontend/local.py @flags
if ($LASTEXITCODE) {throw 'FarmSaathi stopped with an error. See TEAM-START.md.'}
