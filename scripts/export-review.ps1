param(
    [string]$Release = "R0.1.0-Z.9",
    [string]$OutputDirectory = "",
    [switch]$RunChecks,
    [switch]$OpenFolder
)

$ErrorActionPreference = "Stop"

. (Join-Path $PSScriptRoot "common.ps1")

$ProjectRoot = Get-IsekaiProjectRoot
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $VenvPython)) {
    Write-Host "Erro: ambiente virtual nao encontrado em $VenvPython." -ForegroundColor Red
    Write-Host "Execute .\scripts\setup.ps1 ou .\scripts\run.ps1 para preparar o ambiente." -ForegroundColor Yellow
    exit 1
}

$CmdArgs = @("-m", "isekai_bot.review.exporter", "--release", $Release)
if ($OutputDirectory -and $OutputDirectory.Trim() -ne "") {
    $CmdArgs += @("--output-dir", $OutputDirectory)
}
if ($RunChecks) {
    $CmdArgs += "--run-checks"
}

Write-Host "=== Exportador de Auditoria ($Release) ===" -ForegroundColor Cyan
Push-Location -LiteralPath $ProjectRoot
try {
    $Output = & $VenvPython @CmdArgs
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Falha na exportacao do pacote de auditoria." -ForegroundColor Red
        exit $LASTEXITCODE
    }
    $Output | ForEach-Object { Write-Host $_ }

    $ZipLine = $Output | Where-Object { $_ -like "ZIP_PATH=*" } | Select-Object -First 1
    if ($OpenFolder -and $ZipLine) {
        $ZipPath = $ZipLine.Substring("ZIP_PATH=".Length)
        $Folder = Split-Path -Parent $ZipPath
        if (Test-Path -LiteralPath $Folder) {
            Start-Process explorer.exe $Folder
        }
    }
} finally {
    Pop-Location
}
