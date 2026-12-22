$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "common.ps1")

$ProjectRoot = Get-IsekaiProjectRoot
$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$FingerprintFile = Join-Path $VenvDir ".deps_fingerprint"

$health = Test-VenvHealth -ProjectRoot $ProjectRoot
$expectedFingerprint = Get-DependencyFingerprint -ProjectRoot $ProjectRoot
$currentFingerprint = ""
if (Test-Path -LiteralPath $FingerprintFile) {
    $currentFingerprint = (Get-Content -LiteralPath $FingerprintFile -Raw -ErrorAction SilentlyContinue).Trim()
}

$needsSetup = $false
if (-not $health.Exists) {
    Write-Host "Primeira execucao detectada: preparando ambiente virtual e dependencias..." -ForegroundColor Cyan
    $needsSetup = $true
} elseif (-not $health.Healthy) {
    Write-Host "Ambiente virtual incompleto: $($health.Reason)" -ForegroundColor Yellow
    Write-Host "Reparando ambiente automaticamente..." -ForegroundColor Cyan
    $needsSetup = $true
} elseif ($currentFingerprint -ne $expectedFingerprint) {
    Write-Host "Alteracao nas dependencias detectada (pyproject.toml / requirements.lock). Atualizando ambiente..." -ForegroundColor Cyan
    $needsSetup = $true
}

if ($needsSetup) {
    $setupExit = Invoke-EnvironmentSetup -ProjectRoot $ProjectRoot
    if ($setupExit -ne 0) {
        Write-Host "Nao foi possivel inicializar o bot devido a falhas na preparacao do ambiente." -ForegroundColor Red
        exit $setupExit
    }
}

Push-Location -LiteralPath $ProjectRoot
$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
try {
    & $VenvPython -m isekai_bot @args
    exit $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevEap
    Pop-Location
}
