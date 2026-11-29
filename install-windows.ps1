<#
.SYNOPSIS
  One-line Windows 10/11 installer for Sermon Live Translator.
  Usage (paste into Windows PowerShell):
    irm https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-windows.ps1 | iex
#>

$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/boyang0830/sermon-live-translator.git"
$ZipUrl  = "https://github.com/boyang0830/sermon-live-translator/archive/refs/heads/main.zip"
$InstallDir = Join-Path $HOME "sermon-live-translator"
$CloudflaredUrl = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath    = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path    = "$machinePath;$userPath"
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
                # Ignore Windows Store stub or incompatible version
            }
        }
    }
    return $null
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Sermon Live Translator - Windows One-Click Installer" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

$hasWinget = [bool](Get-Command winget -ErrorAction SilentlyContinue)

# 1. Ensure Python 3.11+ is installed
Write-Host "[1/5] Checking Python 3.11+ ..." -ForegroundColor Yellow
$pyExe = Find-RealPython
if (-not $pyExe) {
    if ($hasWinget) {
        Write-Host "  Installing Python 3.12 via winget (please accept any Windows prompt)..."
        winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
        Refresh-SessionPath
        $pyExe = Find-RealPython
    }
    if (-not $pyExe) {
        Write-Host "ERROR: Could not find or install Python 3.11+ automatically." -ForegroundColor Red
        Write-Host "Please install Python 3.12 from https://www.python.org/downloads/ (check 'Add Python to PATH'), then re-run this command." -ForegroundColor Yellow
        return
    }
}
Write-Host "  Found Python: $pyExe" -ForegroundColor Green

# 2. Download or update project repository
Write-Host "[2/5] Downloading Sermon Live Translator to $InstallDir ..." -ForegroundColor Yellow
$gitCmd = Get-Command git -ErrorAction SilentlyContinue
if (-not $gitCmd -and $hasWinget) {
    Write-Host "  Installing Git via winget..."
    try {
        winget install --id Git.Git -e --source winget --accept-package-agreements --accept-source-agreements | Out-Null
        Refresh-SessionPath
        $gitCmd = Get-Command git -ErrorAction SilentlyContinue
    } catch {
        Write-Host "  winget Git install skipped; falling back to ZIP download." -ForegroundColor DarkYellow
    }
}

if ($gitCmd) {
    if (Test-Path (Join-Path $InstallDir ".git")) {
        Write-Host "  Existing repo detected, pulling latest updates..."
        & $gitCmd.Source -C $InstallDir pull --ff-only
    } elseif (-not (Test-Path $InstallDir)) {
        & $gitCmd.Source clone $RepoUrl $InstallDir
    } else {
        Write-Host "  Directory $InstallDir already exists (non-git), keeping existing files."
    }
} else {
    $tmpZip = Join-Path $env:TEMP "sermon-live-translator.zip"
    $tmpExtract = Join-Path $env:TEMP "sermon-live-translator-extract"
    Invoke-WebRequest -Uri $ZipUrl -OutFile $tmpZip -UseBasicParsing
    if (Test-Path $tmpExtract) { Remove-Item -Recurse -Force $tmpExtract }
    Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
    $extractedFolder = Join-Path $tmpExtract "sermon-live-translator-main"
    if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir | Out-Null }
    Copy-Item -Path (Join-Path $extractedFolder "*") -Destination $InstallDir -Recurse -Force
    Remove-Item -Force $tmpZip -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmpExtract -ErrorAction SilentlyContinue
}
Write-Host "  Project files ready." -ForegroundColor Green

# 3. Create .venv and install Python dependencies
Write-Host "[3/5] Creating virtual environment and installing Python dependencies..." -ForegroundColor Yellow
Set-Location $InstallDir
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    & $pyExe -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\pip.exe install -r requirements.txt

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
}
Write-Host "  Python dependencies installed." -ForegroundColor Green

# 4. Install cloudflared.exe into .venv\Scripts for one-click 5G public tunnel
Write-Host "[4/5] Installing Cloudflare 5G Tunnel binary (cloudflared.exe)..." -ForegroundColor Yellow
$cfDest = Join-Path $InstallDir ".venv\Scripts\cloudflared.exe"
if (-not (Test-Path $cfDest)) {
    try {
        Invoke-WebRequest -Uri $CloudflaredUrl -OutFile $cfDest -UseBasicParsing
        Write-Host "  Installed cloudflared.exe -> $cfDest" -ForegroundColor Green
    } catch {
        Write-Host "  Optional cloudflared download failed (LAN Wi-Fi still works; you can retry later)." -ForegroundColor DarkYellow
    }
} else {
    Write-Host "  cloudflared.exe already installed." -ForegroundColor Green
}

# 5. Create Desktop Shortcut
Write-Host "[5/5] Creating Desktop shortcut..." -ForegroundColor Yellow
try {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shortcutPath = Join-Path $desktop "Sermon Live Translator.lnk"
    $wsh = New-Object -ComObject WScript.Shell
    $shortcut = $wsh.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = Join-Path $InstallDir "start.bat"
    $shortcut.WorkingDirectory = $InstallDir
    $shortcut.Description = "Start Sermon Live Translator (Soundbooth + Congregation Broadcast)"
    $shortcut.Save()
    Write-Host "  Desktop shortcut created: $shortcutPath" -ForegroundColor Green
} catch {
    Write-Host "  Skipped Desktop shortcut; you can double-click $InstallDir\start.bat directly." -ForegroundColor DarkYellow
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Green
Write-Host "  Installation Complete!" -ForegroundColor Green
Write-Host "  Install folder: $InstallDir" -ForegroundColor White
Write-Host "  Next steps:" -ForegroundColor White
Write-Host "    1. Double-click 'Sermon Live Translator' on your Desktop (or start.bat)" -ForegroundColor White
Write-Host "    2. Allow Python in the Windows Firewall popup if asked (for LAN phones)" -ForegroundColor White
Write-Host "    3. Enter your DASHSCOPE_API_KEY / GEMINI_API_KEY in the web UI" -ForegroundColor White
Write-Host "    4. For YouTube/Zoom audio loopback, install VB-Cable: https://vb-audio.com/Cable/" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Green
Write-Host ""
