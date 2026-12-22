$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
$SetupScript = Join-Path $PSScriptRoot "setup.ps1"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Ambiente virtual nao encontrado em $VenvPython. Executando bootstrap automatico..." -ForegroundColor Yellow
    & $SetupScript
}

& $VenvPython -c "import isekai_bot, customtkinter, mss, cv2, win32gui, PIL" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Dependencias ausentes ou corrompidas. Reparando via setup.ps1..." -ForegroundColor Yellow
    & $SetupScript
    & $VenvPython -c "import isekai_bot, customtkinter, mss, cv2, win32gui, PIL" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Erro: falha ao restaurar dependencias." -ForegroundColor Red
        exit 1
    }
}

Push-Location $ProjectRoot
try {
    & $VenvPython -m isekai_bot
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
