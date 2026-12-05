# CardDeck Tablet Provisioning Script via ADB (non-destructive, no root)
# Configures Android 4.2+ tablet as a dedicated touchless CardDeck Remote Display.
param(
    [int]$Brightness = 165,
    [string]$ServerUrl = "",
    [switch]$SkipApkInstall
)

$ErrorActionPreference = "Continue"

function Resolve-AdbPath {
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $sdk = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
    if (Test-Path $sdk) { return $sdk }
    throw "adb.exe not found in PATH or Android SDK platform-tools."
}

$adb = Resolve-AdbPath
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$apkPath = Join-Path $root "android-kiosk\build\CardDeckDisplay.apk"

Write-Host "Using ADB: $adb" -ForegroundColor Cyan
& $adb start-server | Out-Null
$state = (& $adb get-state)
if ($LASTEXITCODE -ne 0) {
    throw "No authorized Android device found. Connect tablet via USB and authorize ADB."
}

Write-Host "`n[1/4] Applying safe kiosk system settings via ADB..." -ForegroundColor Green
# Keep screen awake while charging (AC=1 | USB=2 | Wireless=4 => 7)
& $adb shell settings put global stay_on_while_plugged_in 7
# Lock horizontal landscape orientation (natural rotation 0 on GT-1440)
& $adb shell settings put system accelerometer_rotation 0
& $adb shell settings put system user_rotation 0
# Set manual desk-comfortable brightness (0..255)
& $adb shell settings put system screen_brightness_mode 0
& $adb shell settings put system screen_brightness $Brightness
# Reduce audio/notification distractions (silent notification volume, keep media untouched)
& $adb shell settings put system volume_notification 0
& $adb shell settings put system sound_effects_enabled 0
& $adb shell settings put system haptic_feedback_enabled 0
# Keep Wi-Fi always on during sleep (2 = WIFI_SLEEP_POLICY_NEVER)
& $adb shell settings put global wifi_sleep_policy 2

if (-not $SkipApkInstall) {
    if (-not (Test-Path $apkPath)) {
        Write-Host "`n[2/4] Building CardDeckDisplay.apk..." -ForegroundColor Green
        & powershell -ExecutionPolicy Bypass -File (Join-Path $root "android-kiosk\build.ps1")
    } else {
        Write-Host "`n[2/4] Installing CardDeckDisplay.apk..." -ForegroundColor Green
    }
    & $adb install -r $apkPath
} else {
    Write-Host "`n[2/4] Skipping APK install (-SkipApkInstall)." -ForegroundColor Yellow
}

Write-Host "`n[3/4] Checking current Home Launcher activities..." -ForegroundColor Green
& $adb shell "pm query-activities -a android.intent.action.MAIN -c android.intent.category.HOME 2>/dev/null || dumpsys package com.carddeck.display | grep -E 'versionName|HOME'"

Write-Host "`n[4/4] Launching CardDeck Remote Display..." -ForegroundColor Green
if ($ServerUrl) {
    & $adb shell am start -n com.carddeck.display/.MainActivity --es server_url "$ServerUrl"
} else {
    & $adb shell am start -n com.carddeck.display/.MainActivity
}

Write-Host "`nProvisioning complete! (No root, no bootloader unlock, no destructive changes.)" -ForegroundColor Cyan
Write-Host "NOTE: To set CardDeck Display as permanent Home Launcher on Android 4.2.2, press Home once (or select 'CardDeck Display -> Always' on the one-time chooser)." -ForegroundColor Yellow
