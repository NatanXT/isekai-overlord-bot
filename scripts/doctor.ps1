$ErrorActionPreference = "Continue"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvPython = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

Write-Host "=== Isekai Overlord Bot - Doctor ===" -ForegroundColor Cyan
Write-Host "Raiz do projeto: $ProjectRoot"
Write-Host "SO: $([System.Environment]::OSVersion.VersionString) | 64-bit: $([System.Environment]::Is64BitOperatingSystem)"
Write-Host "PowerShell: $($PSVersionTable.PSVersion)"

if (Get-Command git -ErrorAction SilentlyContinue) {
    Write-Host "Git: $(git --version)" -ForegroundColor Green
} else {
    Write-Host "Git: NAO ENCONTRADO" -ForegroundColor Red
}

if (Test-Path $VenvPython) {
    Write-Host "Venv Python: $VenvPython" -ForegroundColor Green
    $PyVenvCfg = Join-Path $ProjectRoot ".venv\pyvenv.cfg"
    Write-Host "pyvenv.cfg presente: $(Test-Path $PyVenvCfg)"
    & $VenvPython -c "import sys, platform; print(f'Python {sys.version.split()[0]} ({platform.architecture()[0]})')"
    & $VenvPython -c "import isekai_bot; print(f'Pacote editavel: {isekai_bot.__file__}')"
    & $VenvPython -c "import tkinter; print(f'Tkinter: {tkinter.TkVersion}')"

    $Modules = @("win32gui", "mss", "cv2", "numpy", "PIL", "customtkinter", "platformdirs", "pytest", "ruff")
    foreach ($mod in $Modules) {
        & $VenvPython -c "import $mod" 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "  [OK] $mod" -ForegroundColor Green
        } else {
            Write-Host "  [FALHA] $mod" -ForegroundColor Red
        }
    }

    & $VenvPython -m pip check
} else {
    Write-Host "Venv Python: NAO ENCONTRADO em $VenvPython" -ForegroundColor Red
}

$DataDir = Join-Path $env:LOCALAPPDATA "IsekaiOverlordBot"
Write-Host "Diretorio de dados local: $DataDir (Existe: $(Test-Path $DataDir))"
