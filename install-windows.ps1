<#
.SYNOPSIS
  Zero-dependency one-line Windows 10/11 installer for Sermon Live Translator.
  Usage (paste into Windows PowerShell):
    irm https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-windows.ps1 | iex

  Or from Win+R / CMD (stays open even if an error occurs):
    powershell -NoExit -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/install-windows.ps1 | iex"

  Optional env vars:
    $env:INSTALL_VIRTUAL_AUDIO = "1" | "0"   (default: prompt [Y/n] to auto-install VB-Cable)
    $env:AUTO_LAUNCH = "1" | "0"             (default: prompt [Y/n] to launch immediately)
#>

# Use Continue so native tools (uv.exe, git.exe, pip.exe) writing normal progress to stderr
# NEVER trigger PowerShell 5.1 terminating NativeCommandError crashes.
$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"

# Ensure TLS 1.2+ on brand-new Windows 10 / PowerShell 5.1
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor 3072
} catch {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
}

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

function Invoke-NativeChecked {
    param(
        [string]$FilePath,
        [string[]]$Arguments,
        [string]$Description = "Command"
    )
    $global:LASTEXITCODE = 0
    & $FilePath @Arguments
    $rc = $LASTEXITCODE
    if ($null -ne $rc -and $rc -ne 0) {
        throw "$Description failed with exit code $rc."
    }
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

function Install-UvDirect {
    # Download official uv release ZIP directly instead of invoking third-party install.ps1 via iex
    # (prevents any inner `exit` statement from killing the caller's PowerShell window).
    $arch = ($env:PROCESSOR_ARCHITECTURE | ForEach-Object { $_.ToUpper() })
    $asset = if ($arch -eq "ARM64") {
        "uv-aarch64-pc-windows-msvc.zip"
    } else {
        "uv-x86_64-pc-windows-msvc.zip"
    }
    $uvUrl = "https://github.com/astral-sh/uv/releases/latest/download/$asset"
    $uvBinDir = Join-Path $env:USERPROFILE ".local\bin"
    $uvZip = Join-Path $env:TEMP "uv-windows-portable.zip"
    $uvExtract = Join-Path $env:TEMP "uv-windows-extract"

    Write-Host "  Downloading standalone uv ($asset)..."
    Invoke-WebRequest -Uri $uvUrl -OutFile $uvZip -UseBasicParsing -TimeoutSec 60 -ErrorAction Stop
    if (Test-Path $uvExtract) { Remove-Item -Recurse -Force $uvExtract -ErrorAction SilentlyContinue }
    Expand-Archive -Path $uvZip -DestinationPath $uvExtract -Force -ErrorAction Stop

    $foundUv = Get-ChildItem -Path $uvExtract -Filter "uv.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $foundUv) {
        throw "uv.exe not found inside downloaded archive."
    }
    if (-not (Test-Path $uvBinDir)) {
        New-Item -ItemType Directory -Path $uvBinDir -Force | Out-Null
    }
    $destUv = Join-Path $uvBinDir "uv.exe"
    Copy-Item -Path $foundUv.FullName -Destination $destUv -Force
    $foundUvx = Get-ChildItem -Path $uvExtract -Filter "uvx.exe" -Recurse -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($foundUvx) {
        Copy-Item -Path $foundUvx.FullName -Destination (Join-Path $uvBinDir "uvx.exe") -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -Force $uvZip -ErrorAction SilentlyContinue
    Remove-Item -Recurse -Force $uvExtract -ErrorAction SilentlyContinue

    # Add ~/.local/bin to User PATH permanently if missing
    try {
        $curUserPath = [Environment]::GetEnvironmentVariable("Path", "User")
        if (-not $curUserPath) { $curUserPath = "" }
        if ($curUserPath -notlike "*$uvBinDir*") {
            $newUserPath = if ($curUserPath) { "$uvBinDir;$curUserPath" } else { $uvBinDir }
            [Environment]::SetEnvironmentVariable("Path", $newUserPath, "User")
        }
    } catch {}
    Refresh-SessionPath
    return $destUv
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
        $resp = Invoke-WebRequest -Uri "https://vb-audio.com/Cable/" -UseBasicParsing -TimeoutSec 12 -ErrorAction Stop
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

try {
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
        try {
            $uvExe = Install-UvDirect
        } catch {
            Write-Host "  Direct uv download failed ($($_.Exception.Message)); falling back to Python check." -ForegroundColor DarkYellow
            $uvExe = $null
        }
    }

    $pyExe = $null
    if ($uvExe) {
        Write-Host "  Ready: $uvExe" -ForegroundColor Green
    } else {
        $pyExe = Find-RealPython
        if (-not $pyExe -and (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host "  Installing Python 3.12 via winget..."
            & winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
            Refresh-SessionPath
            $pyExe = Find-RealPython
        }
        if (-not $pyExe) {
            throw "Could not set up uv or Python 3.11+. Please check your internet connection or install Python 3.12 from https://www.python.org/downloads/ (check 'Add Python to PATH') and re-run."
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
            Invoke-NativeChecked -FilePath $gitCmd.Source -Arguments @("-C", $InstallDir, "pull", "--ff-only") -Description "git pull"
            $usedGit = $true
        } catch {
            Write-Host "  git pull failed; falling back to clean ZIP update..." -ForegroundColor DarkYellow
        }
    } elseif ($gitCmd -and -not (Test-Path $InstallDir)) {
        try {
            Invoke-NativeChecked -FilePath $gitCmd.Source -Arguments @("clone", $RepoUrl, $InstallDir) -Description "git clone"
            $usedGit = $true
        } catch {
            Write-Host "  git clone failed; falling back to ZIP download..." -ForegroundColor DarkYellow
        }
    }

    if (-not $usedGit) {
        $tmpZip = Join-Path $env:TEMP "sermon-live-translator.zip"
        $tmpExtract = Join-Path $env:TEMP "sermon-live-translator-extract"
        Invoke-WebRequest -Uri $ZipUrl -OutFile $tmpZip -UseBasicParsing -TimeoutSec 60 -ErrorAction Stop
        if (Test-Path $tmpExtract) { Remove-Item -Recurse -Force $tmpExtract -ErrorAction SilentlyContinue }
        Expand-Archive -Path $tmpZip -DestinationPath $tmpExtract -Force -ErrorAction Stop
        $extractedFolder = Join-Path $tmpExtract "sermon-live-translator-main"
        if (-not (Test-Path $InstallDir)) { New-Item -ItemType Directory -Path $InstallDir -Force | Out-Null }
        $preserve = @(".env", ".venv", "logs", ".git")
        Get-ChildItem -Path $extractedFolder -Force | Where-Object { $_.Name -notin $preserve } | ForEach-Object {
            Copy-Item -Path $_.FullName -Destination $InstallDir -Recurse -Force -ErrorAction Stop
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
            Invoke-NativeChecked -FilePath $uvExe -Arguments @("venv", "--python", "3.12", ".venv") -Description "uv venv"
        }
        Invoke-NativeChecked -FilePath $uvExe -Arguments @("pip", "install", "--python", ".venv\Scripts\python.exe", "-r", "requirements.txt") -Description "uv pip install"
    } else {
        if (-not (Test-Path ".venv\Scripts\python.exe")) {
            Invoke-NativeChecked -FilePath $pyExe -Arguments @("-m", "venv", ".venv") -Description "python -m venv"
        }
        Invoke-NativeChecked -FilePath ".\.venv\Scripts\python.exe" -Arguments @("-m", "pip", "install", "--upgrade", "pip") -Description "pip upgrade"
        Invoke-NativeChecked -FilePath ".\.venv\Scripts\pip.exe" -Arguments @("install", "-r", "requirements.txt") -Description "pip install"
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
            Invoke-WebRequest -Uri $CloudflaredUrl -OutFile $cfDest -UseBasicParsing -TimeoutSec 60 -ErrorAction Stop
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
                Invoke-WebRequest -Uri $url -OutFile $vbZip -UseBasicParsing -TimeoutSec 30 -ErrorAction Stop
                $downloaded = $true
                break
            } catch {
                continue
            }
        }
        if ($downloaded) {
            if (Test-Path $vbExtractDir) { Remove-Item -Recurse -Force $vbExtractDir -ErrorAction SilentlyContinue }
            Expand-Archive -Path $vbZip -DestinationPath $vbExtractDir -Force -ErrorAction Stop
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
            ) -ErrorAction Stop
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
        $wsh = New-Object -ComObject WScript.Shell
        $desktop = $wsh.SpecialFolders.Item("Desktop")
        if (-not $desktop -or -not (Test-Path -LiteralPath $desktop)) {
            $desktop = [Environment]::GetFolderPath("Desktop")
        }
        $shortcutPath = Join-Path $desktop "Sermon Live Translator.lnk"
        $shortcut = $wsh.CreateShortcut($shortcutPath)
        $psExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        $startPs1 = Join-Path $InstallDir "start.ps1"
        $shortcut.TargetPath = $psExe
        $shortcut.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$startPs1`""
        $shortcut.WorkingDirectory = $InstallDir
        $shortcut.Description = "Start Sermon Live Translator (Soundbooth + Congregation Broadcast)"
        $iconPath = Join-Path $InstallDir "static\app-icon.ico"
        if (Test-Path $iconPath) {
            $shortcut.IconLocation = "$iconPath,0"
        }
        $shortcut.Save()
        try {
            Add-Type -Namespace Win32 -Name ShellRefresh -MemberDefinition '[System.Runtime.InteropServices.DllImport("shell32.dll")] public static extern void SHChangeNotify(int wEventId, int uFlags, System.IntPtr dwItem1, System.IntPtr dwItem2);' -ErrorAction SilentlyContinue
            [Win32.ShellRefresh]::SHChangeNotify(0x08000000, 0x0000, [System.IntPtr]::Zero, [System.IntPtr]::Zero)
        } catch {}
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
        $psExe = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        $startPs1 = Join-Path $InstallDir "start.ps1"
        Start-Process $psExe -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$startPs1`"") -WorkingDirectory $InstallDir
    }
} catch {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host "  Installation encountered an error:" -ForegroundColor Red
    Write-Host "  $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "============================================================" -ForegroundColor Red
    Write-Host ""
    try { Read-Host "Press Enter to close" } catch {}
}
