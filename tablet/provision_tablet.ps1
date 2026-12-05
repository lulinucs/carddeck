# CardDeck Tablet Provisioning Script via ADB (non-destructive, no root)
# Configures Android 4.2+ tablet as a dedicated interactive CardDeck Remote Control kiosk,
# installs CardDeckDisplay.apk, and securely provisions the local LAN control token over USB ADB.
param(
    [int]$Brightness = 165,
    [string]$ServerUrl = "",
    [switch]$Rebuild,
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
$repoRoot = Split-Path -Parent $root
$apkPath = Join-Path $root "android-kiosk\build\CardDeckDisplay.apk"
$tokenPath = Join-Path $repoRoot "config\remote_token.local.json"

Write-Host "Using ADB: $adb" -ForegroundColor Cyan
& $adb start-server | Out-Null
$state = (& $adb get-state)
if ($LASTEXITCODE -ne 0) {
    throw "No authorized Android device found. Connect tablet via USB and authorize ADB."
}

# Ensure provisioned local LAN token exists (created by companion or generated here identically)
$authToken = ""
if (Test-Path $tokenPath) {
    try {
        $tokObj = Get-Content $tokenPath -Raw | ConvertFrom-Json
        $authToken = [string]$tokObj.token
    } catch {}
}
if (-not $authToken -or $authToken.Length -lt 16) {
    $rng = New-Object System.Security.Cryptography.RNGCryptoServiceProvider
    $bytes = New-Object byte[] 16
    $rng.GetBytes($bytes)
    $authToken = ($bytes | ForEach-Object { $_.ToString("x2") }) -join ""
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $tokenPath) | Out-Null
    @{ token = $authToken } | ConvertTo-Json | Set-Content -Path $tokenPath -Encoding UTF8
    Write-Host "Generated local LAN auth token at config/remote_token.local.json" -ForegroundColor Yellow
}

Write-Host "`n[1/4] Applying safe kiosk system settings via ADB..." -ForegroundColor Green
& $adb shell settings put global stay_on_while_plugged_in 7
& $adb shell settings put system accelerometer_rotation 0
& $adb shell settings put system user_rotation 0
& $adb shell settings put system screen_brightness_mode 0
& $adb shell settings put system screen_brightness $Brightness
& $adb shell settings put system volume_notification 0
& $adb shell settings put system sound_effects_enabled 0
& $adb shell settings put system haptic_feedback_enabled 0
& $adb shell settings put global wifi_sleep_policy 2

if (-not $SkipApkInstall) {
    if ($Rebuild -or -not (Test-Path $apkPath)) {
        Write-Host "`n[2/4] Building CardDeckDisplay.apk..." -ForegroundColor Green
        & powershell -ExecutionPolicy Bypass -File (Join-Path $root "android-kiosk\build.ps1")
        if ($LASTEXITCODE -ne 0) { throw "APK build failed." }
    } else {
        Write-Host "`n[2/4] Installing CardDeckDisplay.apk..." -ForegroundColor Green
    }
    & $adb install -r $apkPath
    if ($LASTEXITCODE -ne 0) { throw "ADB install failed." }
} else {
    Write-Host "`n[2/4] Skipping APK install (-SkipApkInstall)." -ForegroundColor Yellow
}

Write-Host "`n[3/4] Checking Home Launcher registration..." -ForegroundColor Green
& $adb shell "dumpsys package com.carddeck.display" | Select-String -Pattern "versionName|HOME" | Select-Object -First 4

Write-Host "`n[4/4] Launching CardDeck Remote Control & provisioning local token over USB..." -ForegroundColor Green
& $adb shell am force-stop com.carddeck.display
Start-Sleep -Milliseconds 500
$amArgs = @("shell", "am", "start", "-n", "com.carddeck.display/.MainActivity", "--es", "auth_token", $authToken)
if ($ServerUrl) {
    $amArgs += @("--es", "server_url", $ServerUrl)
}
& $adb @amArgs

Write-Host "`nProvisioning complete! (No root, no bootloader unlock, no destructive changes.)" -ForegroundColor Cyan
Write-Host "NOTE: To set CardDeck Display as permanent Home Launcher on Android 4.2.2, press Home once and choose 'CardDeck Display -> Always'." -ForegroundColor Yellow
