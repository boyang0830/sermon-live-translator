<#
.SYNOPSIS
  One-line Windows 10/11 uninstaller for Sermon Live Translator.
  Usage (paste into Windows PowerShell):
    irm https://raw.githubusercontent.com/boyang0830/sermon-live-translator/main/uninstall-windows.ps1 | iex

  Optional env vars:
    $env:CONFIRM_UNINSTALL = "1"         (skip initial confirmation prompt)
    $env:REMOVE_VIRTUAL_AUDIO = "1"|"0"  (default: prompt [y/N] to uninstall VB-Cable)
#>

$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor 3072
} catch {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
}

$InstallDir = Join-Path $HOME "sermon-live-translator"
$FirewallRuleName = "Sermon Live Translator (Port 8765)"

function Get-CandidateDesktopDirs {
    $dirs = @()
    try {
        $wsh = New-Object -ComObject WScript.Shell
        $sf = $wsh.SpecialFolders.Item("Desktop")
        if ($sf) { $dirs += $sf }
    } catch {}
    try {
        $d = [Environment]::GetFolderPath("Desktop")
        if ($d) { $dirs += $d }
    } catch {}
    try {
        $cd = [Environment]::GetFolderPath("CommonDesktopDirectory")
        if ($cd) { $dirs += $cd }
    } catch {}
    foreach ($root in @($HOME, $env:USERPROFILE, $env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial)) {
        if ($root) {
            $dirs += (Join-Path $root "Desktop")
            $zhDesktop = ([string][char]0x684C) + ([string][char]0x9762)
            $dirs += (Join-Path $root $zhDesktop)
        }
    }
    return ($dirs | Where-Object { $_ -and (Test-Path -LiteralPath $_) } | Select-Object -Unique)
}

function Find-DesktopShortcuts {
    $found = @()
    foreach ($dir in (Get-CandidateDesktopDirs)) {
        try {
            $matches = Get-ChildItem -LiteralPath $dir -Filter "Sermon Live Translator*.lnk" -Force -ErrorAction SilentlyContinue
            foreach ($m in $matches) {
                $found += $m.FullName
            }
        } catch {}
        $exact = Join-Path $dir "Sermon Live Translator.lnk"
        if (Test-Path -LiteralPath $exact) {
            $found += $exact
        }
    }
    return ($found | Select-Object -Unique)
}

function Prompt-YesNo {
    param(
        [string]$Question,
        [bool]$DefaultYes = $false
    )
    try {
        $ans = Read-Host $Question
    } catch {
        return $DefaultYes
    }
    if ([string]::IsNullOrWhiteSpace($ans)) { return $DefaultYes }
    return ($ans.Trim().ToLower() -in @("y", "yes"))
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
    } catch {}
    return $fallbacks
}

try {
    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  Sermon Live Translator - Windows One-Click Uninstaller" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host ""
    $foundShortcuts = @(Find-DesktopShortcuts)
    Write-Host "This will remove:"
    Write-Host "  - App folder:       $InstallDir (including .venv, .env, logs)"
    if ($foundShortcuts.Count -gt 0) {
        foreach ($sc in $foundShortcuts) {
            Write-Host "  - Desktop shortcut: $sc"
        }
    } else {
        Write-Host "  - Desktop shortcut: Sermon Live Translator.lnk (if present)"
    }
    Write-Host "  - Firewall rule:    $FirewallRuleName (if present)"
    Write-Host ""

    if ($env:CONFIRM_UNINSTALL -ne "1") {
        if (-not (Prompt-YesNo "Continue uninstalling Sermon Live Translator? [y/N]" $false)) {
            Write-Host "Uninstall canceled." -ForegroundColor Yellow
            return
        }
    }

    # 1. Stop running processes launched from InstallDir
    Write-Host "[1/4] Stopping running Sermon Live Translator processes (if any)..." -ForegroundColor Yellow
    try {
        $normDir = $InstallDir.ToLower()
        Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine.ToLower().Contains($normDir) -and $_.ProcessId -ne $PID
        } | ForEach-Object {
            Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
        }
    } catch {}
    Start-Sleep -Milliseconds 600
    Write-Host "  Done." -ForegroundColor Green

    # 2. Remove Desktop shortcut(s) across local Desktop, OneDrive Desktop, and Public Desktop
    Write-Host "[2/4] Removing Desktop shortcut..." -ForegroundColor Yellow
    $shortcutsToRemove = @(Find-DesktopShortcuts)
    if ($shortcutsToRemove.Count -gt 0) {
        foreach ($scPath in $shortcutsToRemove) {
            try {
                Remove-Item -LiteralPath $scPath -Force -ErrorAction Stop
            } catch {
                try { [System.IO.File]::Delete($scPath) } catch {}
            }
            if (-not (Test-Path -LiteralPath $scPath)) {
                Write-Host "  Removed: $scPath" -ForegroundColor Green
            } else {
                Write-Host "  Could not delete $scPath (may require Admin or OneDrive sync); please delete manually." -ForegroundColor DarkYellow
            }
        }
        # Notify Windows Explorer to refresh Desktop icons immediately so no ghost icon lingers
        try {
            Add-Type -Namespace Win32 -Name ShellRefresh -MemberDefinition '[System.Runtime.InteropServices.DllImport("shell32.dll")] public static extern void SHChangeNotify(int wEventId, int uFlags, System.IntPtr dwItem1, System.IntPtr dwItem2);' -ErrorAction SilentlyContinue
            [Win32.ShellRefresh]::SHChangeNotify(0x08000000, 0x0000, [System.IntPtr]::Zero, [System.IntPtr]::Zero)
        } catch {}
    } else {
        Write-Host "  Not found (already removed)."
    }

    # 3. Remove installation directory
    Write-Host "[3/4] Removing installation directory..." -ForegroundColor Yellow
    if (Test-Path $InstallDir) {
        Remove-Item -Recurse -Force $InstallDir
        Write-Host "  Removed: $InstallDir" -ForegroundColor Green
    } else {
        Write-Host "  Not found (already removed)."
    }

    # 4. Remove LAN Firewall rule & optionally uninstall VB-Cable in a single UAC prompt
    Write-Host "[4/4] Checking LAN Firewall rule & virtual audio driver (VB-Cable)..." -ForegroundColor Yellow
    $hasFirewallRule = $false
    try {
        if (Get-NetFirewallRule -DisplayName $FirewallRuleName -ErrorAction SilentlyContinue) {
            $hasFirewallRule = $true
        }
    } catch {}

    $wantRemoveVb = $false
    if (Test-VbCableInstalled) {
        if ($env:REMOVE_VIRTUAL_AUDIO -eq "1") {
            $wantRemoveVb = $true
        } elseif ($env:REMOVE_VIRTUAL_AUDIO -eq "0") {
            $wantRemoveVb = $false
        } else {
            $wantRemoveVb = Prompt-YesNo "  Also uninstall VB-Cable virtual audio driver? [y/N]" $false
        }
    }

    $vbSetupExe = $null
    $vbExtractDir = Join-Path $env:TEMP "vbcable-uninstall-pack"
    if ($wantRemoveVb) {
        $vbZip = Join-Path $env:TEMP "vbcable-uninstall-pack.zip"
        $downloaded = $false
        foreach ($url in (Resolve-VbCableZipUrl)) {
            try {
                Write-Host "  Fetching VB-Cable uninstaller from $url ..."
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
            if ($foundExe) { $vbSetupExe = $foundExe.FullName }
        }
    }

    if ($hasFirewallRule -or $vbSetupExe) {
        $adminSteps = @()
        if ($hasFirewallRule) {
            $adminSteps += "netsh advfirewall firewall delete rule name=`"$FirewallRuleName`" | Out-Null"
        }
        if ($vbSetupExe) {
            $escapedExe = $vbSetupExe.Replace("'", "''")
            $adminSteps += "Start-Process -FilePath '$escapedExe' -ArgumentList '-u','-h' -Wait"
        }
        $adminScript = Join-Path $env:TEMP "sermon-live-admin-uninstall.ps1"
        Set-Content -Path $adminScript -Value ($adminSteps -join "`r`n") -Encoding UTF8

        Write-Host "  Requesting one-time Administrator permission to clean up system rules/drivers..." -ForegroundColor Cyan
        try {
            Start-Process powershell -Verb RunAs -Wait -ArgumentList @(
                "-NoProfile",
                "-ExecutionPolicy", "Bypass",
                "-File", "`"$adminScript`""
            ) -ErrorAction Stop
            if ($hasFirewallRule) { Write-Host "  Removed Windows Firewall rule." -ForegroundColor Green }
            if ($vbSetupExe) { Write-Host "  VB-Cable driver uninstalled (reboot Windows once to finish cleanup)." -ForegroundColor Green }
        } catch {
            Write-Host "  Administrator cleanup was skipped/canceled." -ForegroundColor DarkYellow
        } finally {
            Remove-Item -Force $adminScript -ErrorAction SilentlyContinue
            if (Test-Path $vbExtractDir) { Remove-Item -Recurse -Force $vbExtractDir -ErrorAction SilentlyContinue }
        }
    } else {
        Write-Host "  No extra system rules or drivers to remove." -ForegroundColor Green
    }

    Write-Host ""
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host "  Uninstall Complete!" -ForegroundColor Green
    Write-Host "============================================================" -ForegroundColor Green
    Write-Host ""
} catch {
    Write-Host ""
    Write-Host "Uninstall encountered an error: $($_.Exception.Message)" -ForegroundColor Red
    try { Read-Host "Press Enter to close" } catch {}
}
