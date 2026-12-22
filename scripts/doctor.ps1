$ErrorActionPreference = "Continue"

. (Join-Path $PSScriptRoot "common.ps1")

$ProjectRoot = Get-IsekaiProjectRoot
$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$HasFailure = $false

Write-Host "=== Isekai Overlord Bot - Doctor ===" -ForegroundColor Cyan
Write-Host "Raiz do projeto: $ProjectRoot"
Write-Host "SO: $([System.Environment]::OSVersion.VersionString) | 64-bit: $([System.Environment]::Is64BitOperatingSystem)"
Write-Host "PowerShell: $($PSVersionTable.PSVersion)"

if (Get-Command git -ErrorAction SilentlyContinue) {
    Write-Host "Git: $(git --version)" -ForegroundColor Green
} else {
    Write-Host "Git: NAO ENCONTRADO" -ForegroundColor Yellow
}

$basePython = Resolve-BasePython
if ($basePython) {
    $verArgs = @()
    if ($basePython.Args.Count -gt 0) { $verArgs += $basePython.Args }
    $verArgs += @("--version")
    $baseVer = & $basePython.Exe @verArgs 2>$null
    Write-Host "Python base 3.12 (64-bit): $baseVer" -ForegroundColor Green
} else {
    Write-Host "Python base 3.12 (64-bit): NAO ENCONTRADO" -ForegroundColor Red
    $HasFailure = $true
}

if (Test-Path -LiteralPath $VenvPython) {
    Write-Host "Venv Python: $VenvPython" -ForegroundColor Green
    $PyVenvCfg = Join-Path $VenvDir "pyvenv.cfg"
    Write-Host "pyvenv.cfg presente: $(Test-Path -LiteralPath $PyVenvCfg)"
    & $VenvPython -c "import sys, platform; print(f'Python {sys.version.split()[0]} ({platform.architecture()[0]})')"
    & $VenvPython -c "import isekai_bot; print(f'Pacote editavel: {isekai_bot.__file__}')"
    if ($LASTEXITCODE -ne 0) { $HasFailure = $true }
    & $VenvPython -c "import tkinter; print(f'Tkinter: {tkinter.TkVersion}')"
    if ($LASTEXITCODE -ne 0) { $HasFailure = $true }

    $Modules = @("win32gui", "mss", "cv2", "numpy", "PIL", "customtkinter", "platformdirs", "pytest", "ruff")
    foreach ($mod in $Modules) {
        & $VenvPython -c "import $mod" 2>$null
        if ($LASTEXITCODE -eq 0) {
            Write-Host "  [OK] $mod" -ForegroundColor Green
        } else {
            Write-Host "  [FALHA] $mod" -ForegroundColor Red
            $HasFailure = $true
        }
    }

    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { $HasFailure = $true }
} else {
    Write-Host "Venv Python: NAO ENCONTRADO em $VenvPython" -ForegroundColor Red
    $HasFailure = $true
}

if ($env:LOCALAPPDATA) {
    $DataDir = Join-Path $env:LOCALAPPDATA "IsekaiOverlordBot"
    Write-Host "Diretorio de dados local: $DataDir (Existe: $(Test-Path -LiteralPath $DataDir))"
}

if ($HasFailure) {
    exit 1
}
exit 0
