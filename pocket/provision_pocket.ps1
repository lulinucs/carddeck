# Non-intrusive installer & optional local USB provisioner for CardDeck Pocket (Android 5.0+ / API 21+)
# Strictly selects the target smartphone by explicit -Serial and NEVER modifies global Android settings.
#
# Usage:
#   .\pocket\provision_pocket.ps1 -Serial ZF5258M27T [-Rebuild] [-AllowRemote] [-DeviceName "Motorola Edge 60 Fusion"]
param(
    [Parameter(Mandatory = $true)]
    [string]$Serial,
    [switch]$Rebuild,
    [switch]$AllowRemote,
    [switch]$SkipProvision,
    [string]$DeviceName = "",
    [int]$HttpPort = 47321
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$apkPath = Join-Path $scriptDir "android-pocket\build\CardDeckPocket.apk"
$buildScript = Join-Path $scriptDir "android-pocket\build.ps1"
$adb = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"

if (-not (Test-Path $adb)) { throw "adb.exe not found at $adb" }

if ($Rebuild -or -not (Test-Path $apkPath)) {
    & $buildScript
}

Write-Host "`nChecking connected ADB devices..." -ForegroundColor Cyan
$devLines = & $adb devices -l
$devLines | ForEach-Object { Write-Host "  $_" }

$matched = $devLines | Where-Object { $_ -match "^$([regex]::Escape($Serial))\s+device\b" }
if (-not $matched) {
    throw "Device '$Serial' is not connected/authorized via ADB. Verify serial and USB debugging prompt."
}

& $adb -s $Serial wait-for-device
Start-Sleep -Milliseconds 400
$propsRaw = (& $adb -s $Serial shell "getprop ro.product.model; getprop ro.build.version.release; getprop ro.build.version.sdk") | Where-Object { $_ -ne $null }
$props = @($propsRaw | ForEach-Object { "$_".Trim() } | Where-Object { $_ -ne "" })
if ($props.Count -lt 3) {
    throw "Could not read Android device properties from $Serial (got: $($props -join ', ')). Re-check USB connection."
}
$model = $props[0]
$rel = $props[1]
$sdk = $props[2]
if ([int]$sdk -lt 21) {
    throw "Target device $Serial ($model) is API $sdk (< 21). Use tablet/provision_tablet.ps1 for legacy Android 4.2.2 devices!"
}

Write-Host "`nInstalling CardDeckPocket.apk on $model (Android $rel / API $sdk, serial=$Serial)..." -ForegroundColor Cyan
Write-Host "  (Non-intrusive: no launcher changes, no global settings, no boot hooks)" -ForegroundColor DarkGray
& $adb -s $Serial install -r $apkPath

$launchArgs = @("-s", $Serial, "shell", "am", "start", "-n", "com.carddeck.pocket/.PocketActivity")

if (-not $SkipProvision) {
    $friendlyName = if ($DeviceName) { $DeviceName } else { $model }
    $cleanId = "pocket_" + (($Serial -replace "[^a-zA-Z0-9]", "").ToLower())
    if ($cleanId.Length -gt 24) { $cleanId = $cleanId.Substring(0, 24) }

    $health = $null
    try {
        $health = Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:$HttpPort/api/health" -TimeoutSec 3
    } catch {
        Write-Host "Companion not reachable on 127.0.0.1:$HttpPort — launching app without USB token (you can pair via PIN)." -ForegroundColor Yellow
    }

    if ($health -and $health.ok) {
        $provBody = @{
            name         = $friendlyName
            device_type  = "smartphone"
            profile      = "pocket"
            allow_remote = [bool]$AllowRemote
            device_id    = $cleanId
        } | ConvertTo-Json -Compress

        $prov = Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$HttpPort/api/admin/devices/provision" -ContentType "application/json" -Body $provBody -TimeoutSec 5
        $lanIp = ""
        try {
            $stat = Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:$HttpPort/api/static" -TimeoutSec 3
            if ($stat.server.ips -and $stat.server.ips.Count -gt 0) {
                $lanIp = $stat.server.ips[0]
            }
        } catch {}

        $launchArgs += @("--es", "auth_token", $prov.token, "--es", "device_id", $prov.device.device_id)
        if ($lanIp) {
            $launchArgs += @("--es", "server_url", "http://${lanIp}:${HttpPort}")
        }
        Write-Host "Provisioned individual device '$($prov.device.name)' (id=$($prov.device.device_id), remote_input=$($prov.device.permissions.remote_input))" -ForegroundColor Green
    }
}

Write-Host "Launching CardDeck Pocket on $model..." -ForegroundColor Cyan
& $adb @launchArgs
Write-Host "`nDone! CardDeck Pocket installed and launched cleanly on $model ($Serial)." -ForegroundColor Green
