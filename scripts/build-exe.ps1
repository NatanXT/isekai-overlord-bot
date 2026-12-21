param(
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$PythonExe = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$SpecFile = Join-Path $RepoRoot "packaging\isekai_bot.spec"

if (-not (Test-Path $PythonExe)) {
    throw "Interpretador .venv nao encontrado em $PythonExe"
}

& $PythonExe -m PyInstaller --version 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller nao esta instalado no .venv. Instale manualmente quando desejar empacotar: .venv\Scripts\python.exe -m pip install pyinstaller"
}

if ($Clean) {
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $RepoRoot "build")
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue (Join-Path $RepoRoot "dist")
}

Push-Location $RepoRoot
try {
    & $PythonExe -m PyInstaller --noconfirm $SpecFile
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao empacotar via PyInstaller."
    }
    $ExePath = Join-Path $RepoRoot "dist\IsekaiOverlordBot\IsekaiOverlordBot.exe"
    if (Test-Path $ExePath) {
        $Hash = (Get-FileHash -Path $ExePath -Algorithm SHA256).Hash
        Write-Host "BUILD_OK=$ExePath"
        Write-Host "EXE_SHA256=$Hash"
    }
} finally {
    Pop-Location
}
