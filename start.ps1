<#
.SYNOPSIS
    Starts ReferHub (PostgreSQL 16 + FastAPI Backend + Vite React Frontend) in one command.
.USAGE
    .\start.ps1
    .\start.ps1 -NoBrowser
#>
param(
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"

$PgBase = Join-Path $env:LOCALAPPDATA "presio-postgres16"
$PgCtl = Join-Path $PgBase "pgsql\bin\pg_ctl.exe"
$PgExe = Join-Path $PgBase "pgsql\bin\postgres.exe"
$PgIsReady = Join-Path $PgBase "pgsql\bin\pg_isready.exe"
$PgData = Join-Path $PgBase "pgdata"
$PgLog = Join-Path $env:TEMP "referhub-postgres.log"

$VenvPython = Join-Path $BackendDir ".venv\Scripts\python.exe"
$AlembicExe = Join-Path $BackendDir ".venv\Scripts\alembic.exe"
$BackendLog = Join-Path $env:TEMP "referhub-backend.log"
$BackendErrLog = Join-Path $env:TEMP "referhub-backend.err.log"
$FrontendLog = Join-Path $env:TEMP "referhub-frontend.log"
$FrontendErrLog = Join-Path $env:TEMP "referhub-frontend.err.log"

function Test-PortOpen {
    param([string]$HostName = "127.0.0.1", [int]$Port)
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($HostName, $Port, $null, $null)
        if ($iar.AsyncWaitHandle.WaitOne(400, $false)) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Stop-PortListener {
    param([int]$Port, [string]$Label)
    $pids = @()
    try {
        $conns = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
        $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
    } catch {
        $lines = netstat -ano | Select-String ":$Port\s+.*LISTENING\s+(\d+)"
        foreach ($ln in $lines) {
            if ($ln.Matches.Count -gt 0) {
                $pids += [int]$ln.Matches[0].Groups[1].Value
            }
        }
        $pids = $pids | Select-Object -Unique
    }

    $stoppedAny = $false
    foreach ($procId in $pids) {
        if ($procId -gt 0 -and $procId -ne $PID) {
            Write-Host "      Stopping existing $Label process (PID $procId) on port $Port..." -ForegroundColor Yellow
            & taskkill /PID $procId /T /F 2>$null | Out-Null
            $stoppedAny = $true
        }
    }

    if ($stoppedAny) {
        for ($i = 0; $i -lt 20; $i++) {
            if (-not (Test-PortOpen -Port $Port)) { break }
            Start-Sleep -Milliseconds 250
        }
    }
}

$StartedPgHere = $false
$BackendProc = $null
$FrontendProc = $null

try {
    Write-Host ""
    Write-Host "=== Starting ReferHub ===" -ForegroundColor Cyan

    # 1. PostgreSQL 16
    if (Test-PortOpen -Port 5432) {
        Write-Host "[1/4] PostgreSQL already listening on 127.0.0.1:5432" -ForegroundColor Green
    } elseif ((Test-Path $PgExe) -and (Test-Path $PgData)) {
        Write-Host "[1/4] Starting local PostgreSQL 16..." -ForegroundColor Yellow
        $PgPidFile = Join-Path $PgData "postmaster.pid"
        if (Test-Path $PgPidFile) { Remove-Item $PgPidFile -Force -ErrorAction SilentlyContinue }
        Start-Process -FilePath $PgExe `
            -ArgumentList "-D", $PgData, "-h", "127.0.0.1", "-p", "5432" `
            -WindowStyle Hidden `
            -RedirectStandardOutput $PgLog `
            -RedirectStandardError (Join-Path $env:TEMP "referhub-postgres.err.log") | Out-Null
        $StartedPgHere = $true
        $pgReady = $false
        for ($i = 0; $i -lt 40; $i++) {
            if (Test-PortOpen -Port 5432) {
                if (Test-Path $PgIsReady) {
                    & $PgIsReady -h 127.0.0.1 -p 5432 -q 2>$null
                    if ($LASTEXITCODE -eq 0) {
                        $pgReady = $true
                        break
                    }
                } else {
                    $pgReady = $true
                    break
                }
            }
            Start-Sleep -Milliseconds 500
        }
        if (-not $pgReady) {
            throw "PostgreSQL failed to accept connections on port 5432. Check log: $PgLog"
        }
        Write-Host "      PostgreSQL ready on 127.0.0.1:5432" -ForegroundColor Green
    } elseif (Get-Command docker -ErrorAction SilentlyContinue) {
        Write-Host "[1/4] Starting PostgreSQL via Docker Compose..." -ForegroundColor Yellow
        Push-Location $RootDir
        try {
            docker compose up -d --wait
        } finally {
            Pop-Location
        }
    } else {
        throw "PostgreSQL is not running on port 5432 and neither local Postgres nor Docker was found."
    }

    # 2. Database Migrations
    if (-not (Test-Path $VenvPython)) {
        throw "Python venv not found at $VenvPython"
    }
    Write-Host "[2/4] Checking database migrations..." -ForegroundColor Yellow
    Push-Location $BackendDir
    try {
        & $AlembicExe upgrade head
        if ($LASTEXITCODE -ne 0) {
            throw "Alembic migration failed with exit code $LASTEXITCODE"
        }
    } finally {
        Pop-Location
    }
    Write-Host "      Database schema is up to date" -ForegroundColor Green

    # 3. FastAPI Backend (always kill stale listener and start fresh)
    if (Test-PortOpen -Port 8000) {
        Stop-PortListener -Port 8000 -Label "Backend"
    }
    Write-Host "[3/4] Starting FastAPI backend on http://127.0.0.1:8000..." -ForegroundColor Yellow
    $BackendProc = Start-Process -FilePath $VenvPython `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000" `
        -WorkingDirectory $BackendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $BackendLog `
        -RedirectStandardError $BackendErrLog `
        -PassThru

    $backendReady = $false
    for ($i = 0; $i -lt 40; $i++) {
        if ($BackendProc.HasExited) {
            $errTail = if (Test-Path $BackendErrLog) { (Get-Content $BackendErrLog -Tail 25) -join "`n" } else { "" }
            throw "FastAPI backend exited unexpectedly.`n$errTail"
        }
        if (Test-PortOpen -Port 8000) {
            $backendReady = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }
    if (-not $backendReady) {
        throw "FastAPI backend timed out starting on port 8000. Check: $BackendErrLog"
    }
    Write-Host "      Backend API ready at http://127.0.0.1:8000" -ForegroundColor Green

    # 4. Vite Frontend (always kill stale listener and start fresh)
    if (Test-PortOpen -Port 5173) {
        Stop-PortListener -Port 5173 -Label "Frontend"
    }
    Write-Host "[4/4] Starting Vite React frontend on http://127.0.0.1:5173..." -ForegroundColor Yellow
    $FrontendProc = Start-Process -FilePath "cmd.exe" `
        -ArgumentList "/c", "npm run dev -- --host 127.0.0.1 --port 5173" `
        -WorkingDirectory $FrontendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput $FrontendLog `
        -RedirectStandardError $FrontendErrLog `
        -PassThru

    $frontendReady = $false
    for ($i = 0; $i -lt 40; $i++) {
        if ($FrontendProc.HasExited) {
            $errTail = if (Test-Path $FrontendErrLog) { (Get-Content $FrontendErrLog -Tail 25) -join "`n" } else { "" }
            throw "Vite frontend exited unexpectedly.`n$errTail"
        }
        if (Test-PortOpen -Port 5173) {
            $frontendReady = $true
            break
        }
        Start-Sleep -Milliseconds 500
    }
    if (-not $frontendReady) {
        throw "Vite frontend timed out starting on port 5173. Check: $FrontendErrLog"
    }
    Write-Host "      Frontend ready at http://127.0.0.1:5173" -ForegroundColor Green

    Write-Host ""
    Write-Host "ReferHub is running!" -ForegroundColor Cyan
    Write-Host "  App UI  : http://127.0.0.1:5173" -ForegroundColor White
    Write-Host "  API Docs: http://127.0.0.1:8000/docs" -ForegroundColor White
    Write-Host "  Logs    : $env:TEMP\referhub-*.log" -ForegroundColor DarkGray
    Write-Host ""
    Write-Host "Press Ctrl+C to stop ReferHub." -ForegroundColor Yellow

    if (-not $NoBrowser) {
        Start-Process "http://127.0.0.1:5173" | Out-Null
    }

    while ($true) {
        if ($BackendProc -and $BackendProc.HasExited) {
            Write-Host "Backend process stopped unexpectedly. Check $BackendErrLog" -ForegroundColor Red
            break
        }
        if ($FrontendProc -and $FrontendProc.HasExited) {
            Write-Host "Frontend process stopped unexpectedly. Check $FrontendErrLog" -ForegroundColor Red
            break
        }
        Start-Sleep -Seconds 1
    }
} finally {
    Write-Host ""
    Write-Host "Shutting down ReferHub..." -ForegroundColor Yellow
    if ($FrontendProc -and -not $FrontendProc.HasExited) {
        & taskkill /PID $FrontendProc.Id /T /F 2>$null | Out-Null
    }
    if ($BackendProc -and -not $BackendProc.HasExited) {
        & taskkill /PID $BackendProc.Id /T /F 2>$null | Out-Null
    }
    if ($StartedPgHere -and (Test-Path $PgCtl)) {
        & $PgCtl -D $PgData stop -m fast | Out-Null
    }
    Write-Host "Stopped." -ForegroundColor Green
}
