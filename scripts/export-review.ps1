param(
    [string]$Release = "R0.1.0-A.2",
    [string]$OutputDirectory = "",
    [switch]$RunChecks,
    [switch]$OpenFolder
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Erro: ambiente virtual nao encontrado em $VenvPython." -ForegroundColor Red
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
Push-Location $ProjectRoot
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
        if (Test-Path $Folder) {
            Start-Process explorer.exe $Folder
        }
    }
} finally {
    Pop-Location
}
