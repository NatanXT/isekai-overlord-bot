$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Erro: ambiente virtual nao encontrado em $VenvPython." -ForegroundColor Red
    Write-Host "Execute primeiro: .\scripts\setup.ps1" -ForegroundColor Yellow
    exit 1
}

& $VenvPython -c "import isekai_bot, customtkinter, mss, cv2, win32gui, PIL" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Erro: dependencias ausentes ou corrompidas no ambiente virtual." -ForegroundColor Red
    Write-Host "Execute .\scripts\setup.ps1 para reparar o ambiente." -ForegroundColor Yellow
    exit 1
}

Push-Location $ProjectRoot
try {
    & $VenvPython -m isekai_bot
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
