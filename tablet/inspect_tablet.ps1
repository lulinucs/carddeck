# CardDeck Tablet Diagnostic Script via ADB (read-only inspection)
# Compatible with legacy Android 4.2+ (API 17+) and modern Android.
$ErrorActionPreference = "Continue"

function Resolve-AdbPath {
    $cmd = Get-Command adb -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $sdk = Join-Path $env:LOCALAPPDATA "Android\Sdk\platform-tools\adb.exe"
    if (Test-Path $sdk) { return $sdk }
    throw "adb.exe not found in PATH or Android SDK platform-tools."
}

function Get-AdbProp([string]$adb, [string]$prop) {
    $out = & $adb shell getprop $prop 2>$null
    if ($null -eq $out) { return "" }
    $lines = @($out) | ForEach-Object { $_.ToString().Trim() } | Where-Object { $_ -and $_ -notmatch "^\* daemon" }
    return ($lines -join " ").Trim()
}

$adb = Resolve-AdbPath
Write-Host "Using ADB: $adb" -ForegroundColor Cyan

Write-Host "`n=== adb devices -l ===" -ForegroundColor Green
& $adb devices -l

$state = (& $adb get-state 2>&1)
if ($LASTEXITCODE -ne 0) {
    Write-Host "`nNo authorized Android device detected yet. Connect tablet via USB, enable USB Debugging, and authorize this PC." -ForegroundColor Yellow
    exit 1
}

Write-Host "`n=== Device Identity ===" -ForegroundColor Green
$props = @(
    "ro.product.manufacturer",
    "ro.product.brand",
    "ro.product.model",
    "ro.product.device",
    "ro.build.version.release",
    "ro.build.version.sdk",
    "ro.product.cpu.abi",
    "ro.product.cpu.abi2",
    "ro.product.cpu.abilist"
)
foreach ($p in $props) {
    $val = Get-AdbProp $adb $p
    Write-Host ("{0,-28}: {1}" -f $p, $val)
}

Write-Host "`n=== Display ===" -ForegroundColor Green
$wm = & $adb shell "wm size 2>/dev/null"
if ($wm -and ($wm -notmatch "not found")) {
    Write-Output $wm
    & $adb shell "wm density 2>/dev/null"
} else {
    & $adb shell "dumpsys display" | Select-String -Pattern "DisplayDeviceInfo|mDefaultViewport|PhysicalDisplayInfo" | Select-Object -First 6
}

Write-Host "`n=== Memory & Storage ===" -ForegroundColor Green
& $adb shell "cat /proc/meminfo" | Select-Object -First 5
& $adb shell "df /data /sdcard"

Write-Host "`n=== Network (Wi-Fi) ===" -ForegroundColor Green
& $adb shell "ip addr show wlan0" | Select-String -Pattern "inet |link/ether"
Write-Host ("DHCP IP      : {0}" -f (Get-AdbProp $adb "dhcp.wlan0.ipaddress"))
Write-Host ("DHCP Gateway : {0}" -f (Get-AdbProp $adb "dhcp.wlan0.gateway"))

Write-Host "`n=== Battery ===" -ForegroundColor Green
& $adb shell "dumpsys battery"

Write-Host "`n=== Installed Browsers & WebView ===" -ForegroundColor Green
$pkgs = (& $adb shell pm list packages 2>&1) -match "firefox|fennec|chrome|webview|browser|opera|kiosk|fully|carddeck"
foreach ($line in $pkgs) {
    $pkg = ($line -replace "^package:", "").Trim()
    if ($pkg) {
        $ver = ((& $adb shell dumpsys package $pkg 2>&1) | Select-String "versionName=" | Select-Object -First 1)
        Write-Host ("{0,-40} {1}" -f $pkg, ($ver.ToString().Trim()))
    }
}
