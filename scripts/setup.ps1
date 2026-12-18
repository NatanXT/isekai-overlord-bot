$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$VenvDir = Join-Path $ProjectRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

Write-Host "=== Isekai Overlord Bot — Setup ===" -ForegroundColor Cyan
Write-Host "Raiz do projeto: $ProjectRoot"

function Resolve-BasePython {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        try {
            $ver = & py -3.12 -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver -eq "3.12") {
                return @("py", "-3.12")
            }
        } catch {}
    }

    if (Get-Command python -ErrorAction SilentlyContinue) {
        $ver = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -eq 0 -and $ver -eq "3.12") {
            return @("python")
        }
    }

    throw "Python 3.12 (64 bits) nao encontrado. Instale ou disponibilize Python 3.12 antes de continuar."
}

if (-not (Test-Path $VenvPython)) {
    $BaseCmd = Resolve-BasePython
    Write-Host "Criando ambiente virtual em $VenvDir..." -ForegroundColor Yellow
    if ($BaseCmd.Count -gt 1) {
        & $BaseCmd[0] $BaseCmd[1] -m venv $VenvDir
    } else {
        & $BaseCmd[0] -m venv $VenvDir
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Falha ao criar o ambiente virtual."
    }
} else {
    Write-Host "Ambiente virtual existente preservado em $VenvDir." -ForegroundColor Green
}

Write-Host "Atualizando pip..." -ForegroundColor Yellow
& $VenvPython -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "Falha ao atualizar o pip." }

Write-Host "Instalando projeto em modo editavel com dependencias de desenvolvimento..." -ForegroundColor Yellow
$LockFile = Join-Path $ProjectRoot "requirements.lock"
Push-Location $ProjectRoot
try {
    if (Test-Path $LockFile) {
        Write-Host "Instalando com constraints de $LockFile..." -ForegroundColor Yellow
        & $VenvPython -m pip install -c $LockFile -e ".[dev]"
    } else {
        & $VenvPython -m pip install -e ".[dev]"
    }
    if ($LASTEXITCODE -ne 0) { throw "Falha ao instalar dependencias." }

    Write-Host "Verificando integridade das dependencias (pip check)..." -ForegroundColor Yellow
    & $VenvPython -m pip check
    if ($LASTEXITCODE -ne 0) { throw "pip check encontrou inconsistencias." }
} finally {
    Pop-Location
}

Write-Host "`nSetup concluido com sucesso." -ForegroundColor Green
Write-Host "Interpretador: $VenvPython"
