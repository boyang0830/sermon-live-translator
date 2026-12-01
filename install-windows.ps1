<#
.SYNOPSIS
  Zero-dependency one-line Windows 10/11 installer for Sermon Live Translator.
  Usage (paste into Windows PowerShell):
    irm https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-windows.ps1 | iex

  Optional env vars:
    $env:INSTALL_VIRTUAL_AUDIO = "1" | "0"   (default: prompt [Y/n] to auto-install VB-Cable)
    $env:AUTO_LAUNCH = "1" | "0"             (default: prompt [Y/n] to launch immediately)
#>

$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/boyang0830/sermon-live-translator.git"
$ZipUrl  = "https://github.com/boyang0830/sermon-live-translator/archive/refs/heads/main.zip"
$InstallDir = Join-Path $HOME "sermon-live-translator"
$CloudflaredUrl = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
$FirewallRuleName = "Sermon Live Translator (Port 8765)"

function Refresh-SessionPath {
    $machinePath = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $userPath    = [Environment]::GetEnvironmentVariable("Path", "User")
    $extra = @(
        (Join-Path $env:USERPROFILE ".local\bin"),
        (Join-Path $env:USERPROFILE ".cargo\bin")
    ) -join ";"
    $env:Path = "$extra;$machinePath;$userPath"
}

function Find-Uv {
    $candidates = @(
        (Join-Path $env:USERPROFILE ".local\bin\uv.exe"),
        (Join-Path $env:USERPROFILE ".cargo\bin\uv.exe")
    )
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source) {
        $candidates = @($cmd.Source) + $candidates
    }
    foreach ($p in ($candidates | Select-Object -Unique)) {
        if ($p -and (Test-Path $p)) {
            return $p
        }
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
                # Ignore Windows Store stub or incompatible version
            }
        }
    }
    return $null
}

function Test-VbCableInstalled {
    try {
        $devs = Get-CimInstance Win32_SoundDevice -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match "VB-Audio|CABLE" }
        if ($devs) { return $true }
    } catch {}
    try {
        $pnp = Get-PnpDevice -Class MEDIA -ErrorAction SilentlyContinue |
            Where-Object { $_.FriendlyName -match "VB-Audio|CABLE" }
        if ($pnp) { return $true }
    } catch {}
    return $false
}

function Resolve-VbCableZipUrl {
    $fallbacks = @(
        "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack45.zip",
        "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack43.zip"
    )
    try {
        $resp = Invoke-WebRequest -Uri "https://vb-audio.com/Cable/" -UseBasicParsing -TimeoutSec 12
        $m = [regex]::Match($resp.Content, "https?://download\.vb-audio\.com/Download_CABLE/VBCABLE_Driver_Pack[0-9]+\.zip")
        if ($m.Success) {
            return @($m.Value) + $fallbacks | Select-Object -Unique
        }
    } catch {
        # Fall back to known direct URLs
    }
    return $fallbacks
}

function Prompt-YesNo {
    param(
        [string]$Question,
        [bool]$DefaultYes = $true
    )
    try {
        $ans = Read-Host $Question
    } catch {
        return $DefaultYes
    }
    if ([string]::IsNullOrWhiteSpace($ans)) { return $DefaultYes }
    return ($ans.Trim().ToLower() -in @("y", "yes"))
}

Write-Host ""
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "  Sermon Live Translator - Windows Zero-Config Installer" -ForegroundColor Cyan
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host ""

# 1. Install standalone uv (automatically fetches portable Python 3.12 with zero manual setup)
Write-Host "[1/6] Setting up uv portable Python runtime manager..." -ForegroundColor Yellow
Refresh-SessionPath
$uvExe = Find-Uv
if (-not $uvExe) {
    Write-Host "  Downloading standalone uv..."
    try {
        $uvScript = Invoke-RestMethod -Uri "https://astral.sh/uv/install.ps1" -TimeoutSec 30
        Invoke-Expression $uvScript | Out-Null
        Refresh-SessionPath
        $uvExe = Find-Uv
    } catch {
        Write-Host "  uv auto-install failed ($($_.Exception.Message)); falling back to Python check." -ForegroundColor DarkYellow
    }
}

$pyExe = $null
if ($uvExe) {
    Write-Host "  Ready: $uvExe" -ForegroundColor Green
} else {
    $pyExe = Find-RealPython
    if (-not $pyExe -and (Get-Command winget -ErrorAction SilentlyContinue)) {
        Write-Host "  Installing Python 3.12 via winget..."
        winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
        Refresh-SessionPath
        $pyExe = Find-RealPython
    }
    if (-not $pyExe) {
        Write-Host "ERROR: Could not set up uv or Python 3.11+." -ForegroundColor Red
        Write-Host "Please install Python 3.12 from https://www.python.org/downloads/ (check 'Add Python to PATH') and re-run." -ForegroundColor Yellow
        return
    }
    Write-Host "  Fallback Python: $pyExe" -ForegroundColor Green
}

# 2. Download or update project files (preserving local .env, .venv, and logs)
Write-Host "[2/6] Downloading Sermon Live Translator to $InstallDir ..." -ForegroundColor Yellow
$gitCmd = Get-Command git -ErrorAction SilentlyContinue
$usedGit = $false
if ($gitCmd -and (Test-Path (Join-Path $InstallDir ".git"))) {
    try {
        Write-Host "  Existing git repo detected, pulling latest updates..."
        & $gitCmd.Source -C $InstallDir pull --ff-only
        $usedGit = $true
    } catch {
        Write-Host "  git pull failed; falling back to clean ZIP update..." -ForegroundColor DarkYellow
    }
} elseif ($gitCmd -and -not (Test-Path $InstallDir)) {
    try {
        & $gitCmd.Source clone $RepoUrl $InstallDir
        $usedGit = $true
    } catch {
        Write-Host "  git clone failed; falling back to ZIP download..." -ForegroundColor DarkYellow
    }
}

if (-not $usedGit) {
    $tmpZip = Join-Path $env:TEMP "sermon-live-translator.zip"
    $tmpExtract = Join-Path $env:TEMP "sermon-live-translator-extract"
    Invoke-WebRequest -Uri $ZipUrl -OutFile $tmpZip -UseBasicParsing
    if (Test-Path $tmpExtract) { Remove-Item -Recurse -Force $tmpExtract }
    Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force
    $extractedFolder = Join-Path $tmpExtract "sermon-live-translator-main"
    if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir | Out-Null }
    $preserve = @(".env", ".venv", "logs", ".git")
    Get-ChildItem -Path $extractedFolder -Force | Where-Object { $_.Name -notin $preserve } | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination $InstallDir -Recurse -Force
    }
    Remove-Item -Force $tmpZip -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $tmpExtract -ErrorAction SilentlyContinue
}
Write-Host "  Project files ready." -ForegroundColor Green

# 3. Provision Python 3.12 virtual environment and install dependencies
Write-Host "[3/6] Provisioning Python 3.12 environment and installing dependencies..." -ForegroundColor Yellow
Set-Location $InstallDir
if ($uvExe) {
    if (-not (Test-Path ".venv\Scripts\python.exe")) {
        & $uvExe venv --python 3.12 .venv
    }
    & $uvExe pip install --python .venv\Scripts\python.exe -r requirements.txt
} else {
    if (-not (Test-Path ".venv\Scripts\python.exe")) {
        & $pyExe -m venv .venv
    }
    & .\.venv\Scripts\python.exe -m pip install --upgrade pip
    & .\.venv\Scripts\pip.exe install -r requirements.txt
}

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
}
Write-Host "  Python environment ready." -ForegroundColor Green

# 4. Install cloudflared.exe into .venv\Scripts for one-click 5G public tunnel
Write-Host "[4/6] Installing Cloudflare 5G Tunnel binary (cloudflared.exe)..." -ForegroundColor Yellow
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

# 5. Windows LAN Firewall rule (Port 8765) + VB-Cable Virtual Audio auto-detect & install
Write-Host "[5/6] Checking LAN Firewall (Port 8765) & virtual audio driver (VB-Cable)..." -ForegroundColor Yellow
$needsFirewall = $true
try {
    $existingRule = Get-NetFirewallRule -DisplayName $FirewallRuleName -ErrorAction SilentlyContinue
    if ($existingRule) { $needsFirewall = $false }
} catch {
    $needsFirewall = $true
}

$hasVbCable = Test-VbCableInstalled
$wantVbCable = $false
if ($hasVbCable) {
    Write-Host "  VB-Cable virtual audio driver is already installed." -ForegroundColor Green
} else {
    if ($env:INSTALL_VIRTUAL_AUDIO -eq "1") {
        $wantVbCable = $true
    } elseif ($env:INSTALL_VIRTUAL_AUDIO -eq "0") {
        $wantVbCable = $false
    } else {
        Write-Host "  VB-Cable virtual audio driver not detected (needed only if looping YouTube/Zoom audio on this PC;"
        Write-Host "  USB mixer/microphone direct input works even without it)."
        $wantVbCable = Prompt-YesNo "  Auto-install VB-Cable virtual audio driver now? [Y/n]" $true
    }
}

$vbSetupExe = $null
$vbExtractDir = Join-Path $env:TEMP "vbcable-setup-pack"
if ($wantVbCable) {
    $vbZip = Join-Path $env:TEMP "vbcable-driver-pack.zip"
    $downloaded = $false
    foreach ($url in (Resolve-VbCableZipUrl)) {
        try {
            Write-Host "  Downloading VB-Cable from $url ..."
            Invoke-WebRequest -Uri $url -OutFile $vbZip -UseBasicParsing -TimeoutSec 30
            $downloaded = $true
            break
        } catch {
            continue
        }
    }
    if ($downloaded) {
        if (Test-Path $vbExtractDir) { Remove-Item -Recurse -Force $vbExtractDir }
        Expand-Archive -Path $vbZip -DestinationPath $vbExtractDir -Force
        Remove-Item -Force $vbZip -ErrorAction SilentlyContinue
        $exeName = if ([Environment]::Is64BitOperatingSystem) { "VBCABLE_Setup_x64.exe" } else { "VBCABLE_Setup.exe" }
        $foundExe = Get-ChildItem -Path $vbExtractDir -Filter $exeName -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($foundExe) {
            $vbSetupExe = $foundExe.FullName
        } else {
            Write-Host "  Could not locate $exeName inside VB-Cable package." -ForegroundColor DarkYellow
        }
    } else {
        Write-Host "  Could not download VB-Cable automatically. You can install it manually from https://vb-audio.com/Cable/" -ForegroundColor DarkYellow
    }
}

if ($needsFirewall -or $vbSetupExe) {
    $adminSteps = @()
    if ($needsFirewall) {
        $adminSteps += "netsh advfirewall firewall add rule name=`"$FirewallRuleName`" dir=in action=allow protocol=TCP localport=8765 profile=private,domain | Out-Null"
    }
    if ($vbSetupExe) {
        $escapedExe = $vbSetupExe.Replace("'", "''")
        $adminSteps += "Start-Process -FilePath '$escapedExe' -ArgumentList '-i','-h' -Wait"
    }
    $adminScript = Join-Path $env:TEMP "sermon-live-admin-setup.ps1"
    Set-Content -Path $adminScript -Value ($adminSteps -join "`r`n") -Encoding UTF8

    $taskDesc = @()
    if ($needsFirewall) { $taskDesc += "allow LAN port 8765 in Windows Firewall" }
    if ($vbSetupExe) { $taskDesc += "install VB-Cable virtual audio driver" }
    Write-Host "  Requesting one-time Administrator permission to $($taskDesc -join ' and ')..." -ForegroundColor Cyan

    try {
        Start-Process powershell -Verb RunAs -Wait -ArgumentList @(
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", "`"$adminScript`""
        )
        if ($needsFirewall) {
            Write-Host "  Windows Firewall rule added for LAN port 8765." -ForegroundColor Green
        }
        if ($vbSetupExe) {
            Write-Host "  VB-Cable driver installer completed." -ForegroundColor Green
            Write-Host "  [IMPORTANT] VB-Cable may switch Windows default output to 'CABLE Input'." -ForegroundColor Yellow
            Write-Host "    -> Click the speaker icon in the taskbar to switch back to your normal speakers/headphones." -ForegroundColor Yellow
            Write-Host "    -> If Chrome does not list 'CABLE Output' immediately, reboot Windows once." -ForegroundColor Yellow
        }
    } catch {
        Write-Host "  Administrator setup was skipped/canceled (LAN firewall prompt may appear on first launch)." -ForegroundColor DarkYellow
    } finally {
        Remove-Item -Force $adminScript -ErrorAction SilentlyContinue
        if (Test-Path $vbExtractDir) { Remove-Item -Recurse -Force $vbExtractDir -ErrorAction SilentlyContinue }
    }
} else {
    Write-Host "  LAN Firewall rule already configured." -ForegroundColor Green
}

# 6. Create Desktop Shortcut
Write-Host "[6/6] Creating Desktop shortcut..." -ForegroundColor Yellow
$shortcutPath = $null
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
Write-Host "    2. Enter your DASHSCOPE_API_KEY / GEMINI_API_KEY in the web UI" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Green
Write-Host ""

$shouldLaunch = $false
if ($env:AUTO_LAUNCH -eq "1") {
    $shouldLaunch = $true
} elseif ($env:AUTO_LAUNCH -eq "0") {
    $shouldLaunch = $false
} else {
    $shouldLaunch = Prompt-YesNo "Launch Sermon Live Translator now and open the console in your browser? [Y/n]" $true
}

if ($shouldLaunch) {
    Write-Host "Launching Sermon Live Translator..." -ForegroundColor Cyan
    Start-Process (Join-Path $InstallDir "start.bat") -WorkingDirectory $InstallDir
}
