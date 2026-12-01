$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot
try { $Host.UI.RawUI.WindowTitle = "Sermon Live Translator" } catch {}

function Find-Uv {
    $candidates = @(
        (Join-Path $env:USERPROFILE ".local\bin\uv.exe"),
        (Join-Path $env:USERPROFILE ".cargo\bin\uv.exe")
    )
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) { $candidates = @($cmd.Source) + $candidates }
    foreach ($p in ($candidates | Select-Object -Unique)) {
        if ($p -and (Test-Path $p)) { return $p }
    }
    return $null
}

function Find-RealPython {
    $candidates = @()
    foreach ($cmdName in @("python", "python3")) {
        $cmd = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmd -and $cmd.Source -and ($cmd.Source -notlike "*\WindowsApps\*")) {
            $candidates += $cmd.Source
        }
    }
    foreach ($ver in @("313", "312", "311")) {
        $candidates += Join-Path $env:LOCALAPPDATA "Programs\Python\Python$ver\python.exe"
        $candidates += "C:\Program Files\Python$ver\python.exe"
    }
    foreach ($path in ($candidates | Select-Object -Unique)) {
        if ($path -and (Test-Path $path)) {
            try {
                $verText = & $path -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
                if ($verText -match "^3\.(1[1-9]|[2-9]\d)$") {
                    return $path
                }
            } catch {
                # Ignore broken shims
            }
        }
    }
    return $null
}

try {
    if (-not (Test-Path ".venv\Scripts\python.exe")) {
        $uvExe = Find-Uv
        if ($uvExe) {
            Write-Host "Creating Python 3.12 virtual environment using uv..."
            & $uvExe venv --python 3.12 .venv
            if ($LASTEXITCODE -ne 0) { throw "uv venv failed (exit code $LASTEXITCODE)" }
            & $uvExe pip install --python .venv\Scripts\python.exe -r requirements.txt
            if ($LASTEXITCODE -ne 0) { throw "uv pip install failed (exit code $LASTEXITCODE)" }
        } else {
            $pyExe = Find-RealPython
            if (-not $pyExe) {
                Write-Host "ERROR: Python 3.11+ was not found." -ForegroundColor Red
                Write-Host "Please run the one-line Windows installer or install Python 3.12 from https://www.python.org/downloads/" -ForegroundColor Yellow
                exit 1
            }
            Write-Host "Creating Python virtual environment using $pyExe ..."
            & $pyExe -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw "venv creation failed (exit code $LASTEXITCODE)" }
            & .\.venv\Scripts\python.exe -m pip install --upgrade pip
            & .\.venv\Scripts\pip.exe install -r requirements.txt
            if ($LASTEXITCODE -ne 0) { throw "pip install failed (exit code $LASTEXITCODE)" }
        }
    }

    if (-not (Test-Path ".env")) {
        Copy-Item ".env.example" ".env"
        Write-Host "Created .env from .env.example. You can enter API keys directly in the web UI."
    }

    function Get-HostPort {
        $h = "0.0.0.0"
        $p = "8765"
        if (Test-Path ".env") {
            Get-Content ".env" | ForEach-Object {
                if ($_ -match "^\s*HOST\s*=\s*(.+?)\s*$") { $h = $Matches[1] }
                if ($_ -match "^\s*PORT\s*=\s*(.+?)\s*$") { $p = $Matches[1] }
            }
        }
        if ($env:HOST) { $h = $env:HOST }
        if ($env:PORT) { $p = $env:PORT }
        return @($h, $p)
    }

    $hp = Get-HostPort
    $envHost = $hp[0]
    $envPort = $hp[1]

    $lanIp = "127.0.0.1"
    try {
        $lanIp = & .\.venv\Scripts\python.exe -c "import socket; s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); print(s.getsockname()[0]); s.close()" 2>$null
        if (-not $lanIp) { $lanIp = "127.0.0.1" }
    } catch {
        $lanIp = "127.0.0.1"
    }

    $consoleUrl = "http://127.0.0.1:$envPort"
    Write-Host "================================================================" -ForegroundColor Cyan
    Write-Host "  Sermon Live Translator (Mode 1 Soundbooth + Mode 2 Broadcast)" -ForegroundColor Cyan
    Write-Host "  Soundbooth Console (Local):  $consoleUrl" -ForegroundColor Green
    Write-Host "  Congregation Listener (LAN): http://${lanIp}:${envPort}/listen" -ForegroundColor Yellow
    Write-Host "  (Use Chrome or Edge for full audio output routing support)"
    Write-Host "  Press Ctrl+C or close this window to stop the server."
    Write-Host "================================================================" -ForegroundColor Cyan

    # Auto-open Chrome or Edge on initial launch only
    Start-Job -ScriptBlock {
        param($url)
        Start-Sleep -Seconds 2
        $chromePaths = @(
            "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
            "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
            "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
            "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
        )
        foreach ($browser in $chromePaths) {
            if ($browser -and (Test-Path $browser)) {
                Start-Process $browser $url
                return
            }
        }
        Start-Process $url
    } -ArgumentList $consoleUrl | Out-Null

    $env:SERMON_SUPERVISED = "1"

    while ($true) {
        $hp = Get-HostPort
        $envHost = $hp[0]
        $envPort = $hp[1]
        & .\.venv\Scripts\uvicorn.exe server:app --host $envHost --port $envPort
        $rc = $LASTEXITCODE
        if ($rc -eq 42) {
            Write-Host ""
            Write-Host "[Sermon Live Translator] Update applied - restarting server automatically..." -ForegroundColor Green
            Write-Host ""
            Start-Sleep -Seconds 1
            continue
        }
        exit $rc
    }
} catch {
    Write-Host ""
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    try { Read-Host "Press Enter to close" } catch {}
    exit 1
}
