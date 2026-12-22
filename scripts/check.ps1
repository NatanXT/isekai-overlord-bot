$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "common.ps1")

$ProjectRoot = Get-IsekaiProjectRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Host "Erro: ambiente virtual nao encontrado em $VenvPython." -ForegroundColor Red
    Write-Host "Execute .\scripts\setup.ps1 ou .\scripts\run.ps1 para preparar o ambiente." -ForegroundColor Yellow
    exit 1
}

$Failed = $false

Push-Location -LiteralPath $ProjectRoot
try {
    Write-Host "=== 1/4: Ruff check ===" -ForegroundColor Cyan
    & $VenvPython -m ruff check .
    if ($LASTEXITCODE -ne 0) { $Failed = $true }

    Write-Host "`n=== 2/4: Ruff format --check ===" -ForegroundColor Cyan
    & $VenvPython -m ruff format --check .
    if ($LASTEXITCODE -ne 0) { $Failed = $true }

    Write-Host "`n=== 3/4: Pytest + Coverage ===" -ForegroundColor Cyan
    & $VenvPython -m pytest --cov=isekai_bot
    if ($LASTEXITCODE -ne 0) { $Failed = $true }

    Write-Host "`n=== 4/4: pip check ===" -ForegroundColor Cyan
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { $Failed = $true }
} finally {
    Pop-Location
}

if ($Failed) {
    Write-Host "`nVerificacao falhou." -ForegroundColor Red
    exit 1
}

Write-Host "`nTodas as verificacoes foram aprovadas." -ForegroundColor Green
exit 0
