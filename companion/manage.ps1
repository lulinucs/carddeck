# CardDeck Companion — Permanent Windows Service Manager (User Session / Task Scheduler)
# Runs silently via pythonw.exe at user logon with automatic failure restart, single-instance
# protection, rotating logs, and config preservation during updates.
#
# Usage:
#   .\companion\manage.ps1 install [-NoBluetooth] [-NoCardputer] [-HttpPort 47321] [-VolStep 5]
#   .\companion\manage.ps1 start
#   .\companion\manage.ps1 stop
#   .\companion\manage.ps1 restart
#   .\companion\manage.ps1 status
#   .\companion\manage.ps1 update
#   .\companion\manage.ps1 logs [-Tail 50]
#   .\companion\manage.ps1 firewall
#   .\companion\manage.ps1 uninstall
param(
    [Parameter(Position = 0)]
    [ValidateSet("install", "start", "stop", "restart", "status", "update", "uninstall", "logs", "firewall")]
    [string]$Action = "status",
    [switch]$NoBluetooth,
    [switch]$NoCardputer,
    [switch]$EnableMouseBridge,
    [int]$HttpPort = 47321,
    [int]$VolStep = 5,
    [int]$Tail = 40
)

$ErrorActionPreference = "Stop"

$TaskName = "CardDeckCompanion"
$CompanionDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $CompanionDir
$VenvDir = Join-Path $CompanionDir ".venv"
$PythonExe = Join-Path $VenvDir "Scripts\python.exe"
$PythonWExe = Join-Path $VenvDir "Scripts\pythonw.exe"
$ReqFile = Join-Path $CompanionDir "requirements.txt"

$StateDir = Join-Path $env:LOCALAPPDATA "CardDeck"
$LogDir = Join-Path $StateDir "logs"
$LogFile = Join-Path $LogDir "companion.log"
$PidFile = Join-Path $LogDir "companion.pid"
$LauncherScript = Join-Path $StateDir "launch_companion.ps1"
$OptionsFile = Join-Path $StateDir "service_options.json"

function Ensure-Venv {
    if (-not (Test-Path $PythonExe)) {
        Write-Host "Creating Python virtual environment at $VenvDir..." -ForegroundColor Cyan
        python -m venv $VenvDir
    }
    Write-Host "Checking companion Python dependencies..." -ForegroundColor Cyan
    & $PythonExe -m pip install --quiet --upgrade pip
    & $PythonExe -m pip install --quiet -r $ReqFile
}

function Get-CompanionProcesses {
    Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -in @("python.exe", "pythonw.exe")) -and ($_.CommandLine -match "carddeck_companion")
    }
}

function Save-ServiceOptions {
    New-Item -ItemType Directory -Force -Path $StateDir, $LogDir | Out-Null
    $opts = @{
        no_bluetooth        = [bool]$NoBluetooth
        no_cardputer        = [bool]$NoCardputer
        enable_mouse_bridge = [bool]$EnableMouseBridge
        http_port           = $HttpPort
        vol_step            = $VolStep
    }
    $opts | ConvertTo-Json | Set-Content -Path $OptionsFile -Encoding UTF8
}

function Build-CompanionArgString {
    $argsList = @("-m", "carddeck_companion", "--log-file", "`"$LogFile`"")
    $opts = $null
    if (Test-Path $OptionsFile) {
        try { $opts = Get-Content $OptionsFile -Raw | ConvertFrom-Json } catch {}
    }
    $port = if ($opts -and $opts.http_port) { [int]$opts.http_port } else { $HttpPort }
    $step = if ($opts -and $opts.vol_step) { [int]$opts.vol_step } else { $VolStep }
    $argsList += @("--http-port", "$port", "--vol-step", "$step")
    if ($opts -and $opts.no_bluetooth) { $argsList += "--no-ble" }
    if ($opts -and $opts.no_cardputer) { $argsList += "--no-cardputer" }
    if ($opts -and $opts.enable_mouse_bridge) { $argsList += "--enable-mouse-bridge" }
    return ($argsList -join " ")
}

function Stop-Companion {
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task -and $task.State -eq "Running") {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    }
    $procs = Get-CompanionProcesses
    foreach ($p in $procs) {
        Write-Host "Stopping CardDeck Companion (PID $($p.ProcessId))..." -ForegroundColor Yellow
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Milliseconds 600
    if (Test-Path $PidFile) {
        Remove-Item -Force $PidFile -ErrorAction SilentlyContinue
    }
}

function Start-Companion {
    if (-not (Test-Path $PythonWExe)) {
        throw "Companion virtualenv not installed. Run: .\companion\manage.ps1 install"
    }
    $existing = Get-CompanionProcesses
    if ($existing) {
        Write-Host "CardDeck Companion is already running (PID $($existing[0].ProcessId))." -ForegroundColor Green
        return
    }
    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Start-ScheduledTask -TaskName $TaskName
    } else {
        $argStr = Build-CompanionArgString
        Start-Process -FilePath $PythonWExe -ArgumentList $argStr -WorkingDirectory $CompanionDir -WindowStyle Hidden
    }
    Start-Sleep -Seconds 2
    $running = Get-CompanionProcesses
    if ($running) {
        Write-Host "CardDeck Companion started silently (PID $($running[0].ProcessId))." -ForegroundColor Green
    } else {
        Write-Host "Warning: Companion did not stay running. Check logs: .\companion\manage.ps1 logs" -ForegroundColor Yellow
    }
}

function Register-CompanionTask {
    $argStr = Build-CompanionArgString
    $action = New-ScheduledTaskAction -Execute $PythonWExe -Argument $argStr -WorkingDirectory $CompanionDir
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -MultipleInstances IgnoreNew `
        -RestartCount 999 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -ExecutionTimeLimit ([TimeSpan]::Zero)
    $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

    Register-ScheduledTask `
        -TaskName $TaskName `
        -Action $action `
        -Trigger $trigger `
        -Settings $settings `
        -Principal $principal `
        -Description "CardDeck Companion Service (LAN Remote Display + optional Cardputer)" `
        -Force | Out-Null

    Write-Host "Scheduled Task '$TaskName' registered (AtLogOn, silent user session, auto-restart on failure)." -ForegroundColor Green
}

function Configure-LanFirewall {
    $isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator
    )
    if (-not $isAdmin) {
        Write-Host "Firewall rules require an elevated PowerShell prompt. Run this command as Administrator:" -ForegroundColor Yellow
        Write-Host "  powershell -ExecutionPolicy Bypass -File `"$($MyInvocation.MyCommand.Path)`" firewall" -ForegroundColor Cyan
        Write-Host "Note: If your home Wi-Fi profile is already set to Private and python.exe is allowed on Private, LAN access already works without extra rules." -ForegroundColor DarkGray
        return
    }

    $tcpRule = "CardDeck Remote Display HTTP (LAN)"
    $udpRule = "CardDeck Remote Display UDP Discovery (LAN)"
    $mbRule  = "CardDeck Mouse Bridge TCP (LAN)"
    $prRule  = "CardDeck Pocket Remote TCP (LAN)"
    Remove-NetFirewallRule -DisplayName $tcpRule -ErrorAction SilentlyContinue
    Remove-NetFirewallRule -DisplayName $udpRule -ErrorAction SilentlyContinue
    Remove-NetFirewallRule -DisplayName $mbRule  -ErrorAction SilentlyContinue
    Remove-NetFirewallRule -DisplayName $prRule  -ErrorAction SilentlyContinue

    New-NetFirewallRule `
        -DisplayName $tcpRule `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort $HttpPort `
        -RemoteAddress LocalSubnet `
        -Profile Private `
        -Program $PythonWExe | Out-Null

    New-NetFirewallRule `
        -DisplayName $udpRule `
        -Direction Inbound `
        -Action Allow `
        -Protocol UDP `
        -LocalPort 47322 `
        -RemoteAddress LocalSubnet `
        -Profile Private `
        -Program $PythonWExe | Out-Null

    New-NetFirewallRule `
        -DisplayName $mbRule `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort 47323 `
        -RemoteAddress LocalSubnet `
        -Profile Private `
        -Program $PythonWExe | Out-Null

    New-NetFirewallRule `
        -DisplayName $prRule `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort 47324 `
        -RemoteAddress LocalSubnet `
        -Profile Private `
        -Program $PythonWExe | Out-Null

    Write-Host "Scoped LAN-only (LocalSubnet, Private profile) firewall rules installed for TCP $HttpPort, UDP 47322, TCP 47323, and TCP 47324." -ForegroundColor Green
}

switch ($Action) {
    "install" {
        Ensure-Venv
        Save-ServiceOptions
        Stop-Companion
        Register-CompanionTask
        Start-Companion
        Write-Host "`nInstalled! Logs: $LogFile" -ForegroundColor Cyan
        Write-Host "Config preserved at: $(Join-Path $RepoRoot 'config')" -ForegroundColor Cyan
    }
    "start" {
        Start-Companion
    }
    "stop" {
        Stop-Companion
        Write-Host "CardDeck Companion stopped." -ForegroundColor Green
    }
    "restart" {
        Stop-Companion
        Start-Companion
    }
    "update" {
        Write-Host "Updating CardDeck Companion (preserving config/ files)..." -ForegroundColor Cyan
        Stop-Companion
        Ensure-Venv
        if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
            Register-CompanionTask
        }
        Start-Companion
        Write-Host "Update complete. All local configs in config/ were preserved." -ForegroundColor Green
    }
    "uninstall" {
        Stop-Companion
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
        Remove-Item -Force $OptionsFile, $LauncherScript -ErrorAction SilentlyContinue
        Write-Host "CardDeck Companion task uninstalled. Local config/ and logs were preserved." -ForegroundColor Green
    }
    "logs" {
        if (Test-Path $LogFile) {
            Get-Content -Path $LogFile -Tail $Tail
        } else {
            Write-Host "No log file yet at $LogFile" -ForegroundColor Yellow
        }
    }
    "firewall" {
        Configure-LanFirewall
    }
    "status" {
        $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        $procs = Get-CompanionProcesses
        Write-Host "=== CardDeck Companion Status ===" -ForegroundColor Cyan
        Write-Host ("Scheduled Task : {0}" -f ($(if ($task) { "$($task.TaskName) ($($task.State))" } else { "Not installed" })))
        if ($procs) {
            foreach ($p in $procs) {
                Write-Host ("Process        : RUNNING (PID={0}, EXE={1})" -f $p.ProcessId, $p.Name) -ForegroundColor Green
            }
        } else {
            Write-Host "Process        : STOPPED" -ForegroundColor Yellow
        }
        Write-Host ("Log File       : {0}" -f $LogFile)
        try {
            $resp = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:$HttpPort/api/health" -TimeoutSec 2
            Write-Host ("HTTP Health    : OK ({0})" -f $resp.Content) -ForegroundColor Green
        } catch {
            Write-Host "HTTP Health    : UNREACHABLE" -ForegroundColor Yellow
        }
    }
}
