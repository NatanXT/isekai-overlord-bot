Set-StrictMode -Version Latest

function Get-IsekaiProjectRoot {
    return (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
}

function Get-IsekaiBootstrapLogPath {
    $candidates = @()
    if ($env:LOCALAPPDATA -and $env:LOCALAPPDATA.Trim() -ne "") {
        $candidates += (Join-Path $env:LOCALAPPDATA "IsekaiOverlordBot\logs\bootstrap.log")
    }
    $candidates += (Join-Path ([System.IO.Path]::GetTempPath()) "IsekaiOverlordBot_bootstrap.log")

    foreach ($candidate in $candidates) {
        try {
            $dir = Split-Path -Parent $candidate
            if (-not (Test-Path -LiteralPath $dir)) {
                New-Item -ItemType Directory -Path $dir -Force | Out-Null
            }
            return $candidate
        } catch {
            continue
        }
    }
    return $null
}

function Write-BootstrapLog {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Message,
        [ValidateSet("INFO", "WARN", "ERROR")]
        [string]$Level = "INFO"
    )

    $logPath = Get-IsekaiBootstrapLogPath
    if (-not $logPath) {
        return $null
    }
    try {
        $timestamp = (Get-Date).ToString("yyyy-MM-dd HH:mm:ss")
        $line = "[$timestamp] [$Level] $Message"
        Add-Content -LiteralPath $logPath -Value $line -Encoding UTF8
        return $logPath
    } catch {
        return $null
    }
}

function Test-Python312x64 {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Executable,
        [string[]]$PrefixArgs = @()
    )

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $probe = "import sys, platform; ok = (sys.version_info[:2] == (3, 12) and platform.architecture()[0] == '64bit'); print('OK' if ok else 'NO')"
        $allArgs = @()
        if ($PrefixArgs.Count -gt 0) {
            $allArgs += $PrefixArgs
        }
        $allArgs += @("-c", $probe)
        $out = & $Executable @allArgs 2>$null
        return ($LASTEXITCODE -eq 0 -and ($out -join "").Trim() -eq "OK")
    } catch {
        return $false
    } finally {
        $ErrorActionPreference = $prevEap
    }
}

function Resolve-BasePython {
    $candidates = @()

    if (Get-Command py -ErrorAction SilentlyContinue) {
        $candidates += @{ Exe = "py"; Args = @("-3.12") }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $candidates += @{ Exe = "python"; Args = @() }
    }
    if (Get-Command python3.12 -ErrorAction SilentlyContinue) {
        $candidates += @{ Exe = "python3.12"; Args = @() }
    }

    foreach ($cand in $candidates) {
        if (Test-Python312x64 -Executable $cand.Exe -PrefixArgs $cand.Args) {
            return $cand
        }
    }

    return $null
}

function Show-MissingPythonMessage {
    $msg = "Python 3.12 (64 bits) compativel nao encontrado neste computador."
    Write-BootstrapLog -Message $msg -Level "ERROR" | Out-Null
    Write-Host ""
    Write-Host "Erro: $msg" -ForegroundColor Red
    Write-Host "Versao exigida pelo projeto: Python 3.12 (64 bits) (>=3.12,<3.13)." -ForegroundColor Yellow
    Write-Host "Como instalar:" -ForegroundColor Cyan
    Write-Host "  1. Baixe o instalador oficial (Windows installer 64-bit) em:" -ForegroundColor White
    Write-Host "     https://www.python.org/downloads/release/python-31210/" -ForegroundColor White
    Write-Host "  2. Durante a instalacao, marque 'Add python.exe to PATH' e o Python Launcher ('py')." -ForegroundColor White
    Write-Host "  3. Apos instalar, execute novamente: .\scripts\run.ps1" -ForegroundColor White
    Write-Host ""
}

function Get-DependencyFingerprint {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot
    )

    $files = @(
        (Join-Path $ProjectRoot "pyproject.toml"),
        (Join-Path $ProjectRoot "requirements.lock")
    )

    $sb = New-Object System.Text.StringBuilder
    foreach ($file in $files) {
        if (Test-Path -LiteralPath $file) {
            $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash
            [void]$sb.AppendLine("$(Split-Path -Leaf $file):$hash")
        } else {
            [void]$sb.AppendLine("$(Split-Path -Leaf $file):MISSING")
        }
    }

    $bytes = [System.Text.Encoding]::UTF8.GetBytes($sb.ToString())
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $digest = $sha.ComputeHash($bytes)
        return ([System.BitConverter]::ToString($digest)).Replace("-", "").ToLowerInvariant()
    } finally {
        $sha.Dispose()
    }
}

function Test-VenvHealth {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot
    )

    $venvDir = Join-Path $ProjectRoot ".venv"
    $venvPython = Join-Path $venvDir "Scripts\python.exe"
    $pyVenvCfg = Join-Path $venvDir "pyvenv.cfg"

    if (-not (Test-Path -LiteralPath $venvDir)) {
        return @{ Exists = $false; Healthy = $false; Reason = "Ambiente virtual ausente." }
    }
    if (-not (Test-Path -LiteralPath $venvPython) -or -not (Test-Path -LiteralPath $pyVenvCfg)) {
        return @{ Exists = $true; Healthy = $false; Reason = "Estrutura do ambiente virtual incompleta (python.exe ou pyvenv.cfg ausente)." }
    }
    if (-not (Test-Python312x64 -Executable $venvPython)) {
        return @{ Exists = $true; Healthy = $false; Reason = "Interpretador do ambiente virtual incompativel (esperado Python 3.12 64 bits)." }
    }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $venvPython -m pip --version 1>$null 2>$null
        if ($LASTEXITCODE -ne 0) {
            return @{ Exists = $true; Healthy = $false; Reason = "Modulo pip ausente ou corrompido no ambiente virtual." }
        }

        & $venvPython -c "import isekai_bot, isekai_bot.app, customtkinter, mss, cv2, win32gui, PIL, platformdirs, tkinter" 1>$null 2>$null
        if ($LASTEXITCODE -ne 0) {
            return @{ Exists = $true; Healthy = $false; Reason = "Dependencias ausentes ou corrompidas no ambiente virtual." }
        }
    } finally {
        $ErrorActionPreference = $prevEap
    }

    return @{ Exists = $true; Healthy = $true; Reason = "OK" }
}

function Invoke-LoggedCommand {
    param(
        [Parameter(Mandatory = $true)]
        [string]$Executable,
        [string[]]$Arguments = @(),
        [Parameter(Mandatory = $true)]
        [string]$StepLabel
    )

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $outputLines = & $Executable @Arguments 2>&1 | ForEach-Object { $_.ToString() }
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($outputLines) {
        $outputLines | ForEach-Object { Write-Host $_ }
    }
    if ($exitCode -ne 0) {
        $joined = ($outputLines | Select-Object -Last 30) -join [Environment]::NewLine
        $logPath = Write-BootstrapLog -Message "Falha em '$StepLabel' (exit=$exitCode):`n$joined" -Level "ERROR"
        return @{ Success = $false; ExitCode = $exitCode; Output = $joined; LogPath = $logPath }
    }
    return @{ Success = $true; ExitCode = 0; Output = ""; LogPath = $null }
}

function Invoke-EnvironmentSetup {
    param(
        [Parameter(Mandatory = $true)]
        [string]$ProjectRoot,
        [switch]$ForceUpgradePip
    )

    $venvDir = Join-Path $ProjectRoot ".venv"
    $venvPython = Join-Path $venvDir "Scripts\python.exe"
    $pyVenvCfg = Join-Path $venvDir "pyvenv.cfg"
    $fingerprintFile = Join-Path $venvDir ".deps_fingerprint"

    $needsCreateVenv = $false
    if (-not (Test-Path -LiteralPath $venvPython) -or -not (Test-Path -LiteralPath $pyVenvCfg)) {
        $needsCreateVenv = $true
    } elseif (-not (Test-Python312x64 -Executable $venvPython)) {
        Write-Host "Ambiente virtual existente usa versao incompativel do Python. Recriando..." -ForegroundColor Yellow
        $needsCreateVenv = $true
    }

    if ($needsCreateVenv) {
        $basePython = Resolve-BasePython
        if (-not $basePython) {
            Show-MissingPythonMessage
            return 1
        }

        if (Test-Path -LiteralPath $venvDir) {
            Write-Host "Removendo ambiente virtual incompleto em $venvDir..." -ForegroundColor Yellow
            Remove-Item -LiteralPath $venvDir -Recurse -Force -ErrorAction Stop
        }

        Write-Host "Criando ambiente virtual Python 3.12 (64 bits) em $venvDir..." -ForegroundColor Yellow
        $venvArgs = @()
        if ($basePython.Args.Count -gt 0) {
            $venvArgs += $basePython.Args
        }
        $venvArgs += @("-m", "venv", $venvDir)

        $res = Invoke-LoggedCommand -Executable $basePython.Exe -Arguments $venvArgs -StepLabel "Criar ambiente virtual (.venv)"
        if (-not $res.Success) {
            Write-Host "`nErro ao criar o ambiente virtual." -ForegroundColor Red
            if ($res.LogPath) { Write-Host "Log de diagnostico: $($res.LogPath)" -ForegroundColor Yellow }
            return 1
        }
    }

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $venvPython -m pip --version 1>$null 2>$null
        $pipExit = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevEap
    }
    if ($pipExit -ne 0) {
        Write-Host "Preparando pip no ambiente virtual (ensurepip)..." -ForegroundColor Yellow
        $res = Invoke-LoggedCommand -Executable $venvPython -Arguments @("-m", "ensurepip", "--upgrade") -StepLabel "Preparar pip (ensurepip)"
        if (-not $res.Success) {
            Write-Host "`nErro ao preparar o pip no ambiente virtual." -ForegroundColor Red
            if ($res.LogPath) { Write-Host "Log de diagnostico: $($res.LogPath)" -ForegroundColor Yellow }
            return 1
        }
    }

    if ($ForceUpgradePip) {
        Write-Host "Atualizando pip..." -ForegroundColor Yellow
        $res = Invoke-LoggedCommand -Executable $venvPython -Arguments @("-m", "pip", "install", "--upgrade", "pip") -StepLabel "Atualizar pip"
        if (-not $res.Success) {
            Write-Host "`nAviso: nao foi possivel atualizar o pip; prosseguindo com a versao atual." -ForegroundColor Yellow
        }
    }

    $lockFile = Join-Path $ProjectRoot "requirements.lock"
    $installArgs = @("-m", "pip", "install")
    if (Test-Path -LiteralPath $lockFile) {
        Write-Host "Instalando dependencias com constraints de requirements.lock..." -ForegroundColor Yellow
        $installArgs += @("-c", $lockFile)
    } else {
        Write-Host "Instalando dependencias declaradas em pyproject.toml..." -ForegroundColor Yellow
    }
    $installArgs += @("-e", ".[dev]")

    Push-Location -LiteralPath $ProjectRoot
    try {
        $res = Invoke-LoggedCommand -Executable $venvPython -Arguments $installArgs -StepLabel "Instalar dependencias do projeto"
        if (-not $res.Success) {
            Write-Host "`nErro: falha ao instalar dependencias do projeto." -ForegroundColor Red
            Write-Host "Verifique a conexao de rede, o acesso ao PyPI ou restricoes do ambiente e tente novamente." -ForegroundColor Yellow
            if ($res.LogPath) { Write-Host "Log de diagnostico: $($res.LogPath)" -ForegroundColor Yellow }
            return 1
        }

        Write-Host "Validando integridade das dependencias (pip check)..." -ForegroundColor Yellow
        $checkRes = Invoke-LoggedCommand -Executable $venvPython -Arguments @("-m", "pip", "check") -StepLabel "Validar pip check"
        if (-not $checkRes.Success) {
            Write-Host "`nErro: pip check encontrou inconsistencias nas dependencias." -ForegroundColor Red
            if ($checkRes.LogPath) { Write-Host "Log de diagnostico: $($checkRes.LogPath)" -ForegroundColor Yellow }
            return 1
        }

        $importRes = Invoke-LoggedCommand -Executable $venvPython -Arguments @("-c", "import isekai_bot, isekai_bot.app, customtkinter, mss, cv2, win32gui, PIL, platformdirs, tkinter") -StepLabel "Validar importacao de modulos"
        if (-not $importRes.Success) {
            Write-Host "`nErro: falha ao importar os modulos obrigatorios da aplicacao." -ForegroundColor Red
            if ($importRes.LogPath) { Write-Host "Log de diagnostico: $($importRes.LogPath)" -ForegroundColor Yellow }
            return 1
        }

        $fp = Get-DependencyFingerprint -ProjectRoot $ProjectRoot
        Set-Content -LiteralPath $fingerprintFile -Value $fp -Encoding ASCII -NoNewline
        Write-BootstrapLog -Message "Ambiente preparado/validado com sucesso (fingerprint=$fp)." -Level "INFO" | Out-Null
        return 0
    } finally {
        Pop-Location
    }
}
