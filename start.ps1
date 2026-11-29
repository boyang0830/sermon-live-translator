$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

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

if (-not (Test-Path ".venv\Scripts\python.exe")) {
    $pyExe = Find-RealPython
    if (-not $pyExe) {
        Write-Host "ERROR: Python 3.11+ was not found." -ForegroundColor Red
        Write-Host "Please run the one-line Windows installer or install Python 3.12 from https://www.python.org/downloads/" -ForegroundColor Yellow
        exit 1
    }
    Write-Host "Creating Python virtual environment using $pyExe ..."
    & $pyExe -m venv .venv
    & .\.venv\Scripts\python.exe -m pip install --upgrade pip
    & .\.venv\Scripts\pip.exe install -r requirements.txt
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example. You can enter API keys directly in the web UI."
}

# Read HOST / PORT from .env if present
$envHost = "0.0.0.0"
$envPort = "8765"
if (Test-Path ".env") {
    Get-Content ".env" | ForEach-Object {
        if ($_ -match "^\s*HOST\s*=\s*(.+?)\s*$") { $envHost = $Matches[1] }
        if ($_ -match "^\s*PORT\s*=\s*(.+?)\s*$") { $envPort = $Matches[1] }
    }
}
if ($env:HOST) { $envHost = $env:HOST }
if ($env:PORT) { $envPort = $env:PORT }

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
Write-Host "  Press Ctrl+C in this window to stop the server."
Write-Host "================================================================" -ForegroundColor Cyan

# Auto-open Chrome or Edge after a short delay so soundbooth volunteers do not need to type URLs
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

& .\.venv\Scripts\uvicorn.exe server:app --host $envHost --port $envPort
