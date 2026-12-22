$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "common.ps1")

$ProjectRoot = Get-IsekaiProjectRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

Write-Host "=== Isekai Overlord Bot — Setup ===" -ForegroundColor Cyan
Write-Host "Raiz do projeto: $ProjectRoot"

$exitCode = Invoke-EnvironmentSetup -ProjectRoot $ProjectRoot -ForceUpgradePip
if ($exitCode -ne 0) {
    exit $exitCode
}

Write-Host "`nSetup concluido com sucesso." -ForegroundColor Green
Write-Host "Interpretador: $VenvPython"
exit 0
