# Build CardDeckPocket.apk (minSdk=21, targetSdk=34, zero external dependencies)
# Reuses shared LAN discovery code (ServerDiscovery.java) directly from tablet/android-kiosk.
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$repoRoot = Split-Path -Parent (Split-Path -Parent $root)
$sharedDiscovery = Join-Path $repoRoot "tablet\android-kiosk\src\com\carddeck\display\ServerDiscovery.java"

$sdkRoot = Join-Path $env:LOCALAPPDATA "Android\Sdk"
$androidJar = Join-Path $sdkRoot "platforms\android-34\android.jar"
$buildTools = Join-Path $sdkRoot "build-tools\34.0.0"

if (-not (Test-Path $androidJar)) { throw "android.jar not found at $androidJar" }
if (-not (Test-Path $buildTools)) { throw "Android build-tools not found at $buildTools" }
if (-not (Test-Path $sharedDiscovery)) { throw "Shared ServerDiscovery.java not found at $sharedDiscovery" }

function Resolve-JdkBin {
    $cmd = Get-Command javac -ErrorAction SilentlyContinue
    if ($cmd) { return (Split-Path -Parent $cmd.Source) }
    $candidates = @(
        "C:\Program Files\Eclipse Adoptium\jdk-17*\bin",
        "C:\Program Files\Eclipse Adoptium\jdk-*\bin",
        "C:\Program Files\Java\jdk*\bin",
        "C:\Program Files\Microsoft\jdk*\bin"
    )
    foreach ($pat in $candidates) {
        $dirs = Get-Item $pat -ErrorAction SilentlyContinue | Sort-Object FullName -Descending
        foreach ($d in $dirs) {
            if (Test-Path (Join-Path $d.FullName "javac.exe")) {
                return $d.FullName
            }
        }
    }
    throw "JDK (javac.exe) not found. Install OpenJDK 17 first."
}

$jdkBin = Resolve-JdkBin
$javac = Join-Path $jdkBin "javac.exe"
$keytool = Join-Path $jdkBin "keytool.exe"
$aapt2 = Join-Path $buildTools "aapt2.exe"
$d8 = Join-Path $buildTools "d8.bat"
$zipalign = Join-Path $buildTools "zipalign.exe"
$apksigner = Join-Path $buildTools "apksigner.bat"

$env:JAVA_HOME = Split-Path -Parent $jdkBin
$env:PATH = "$jdkBin;$env:PATH"

$buildDir = Join-Path $root "build"
$resFlat = Join-Path $buildDir "res_flat"
$genDir = Join-Path $buildDir "gen"
$classesDir = Join-Path $buildDir "classes"
$dexDir = Join-Path $buildDir "dex"
$keystore = if ($env:CARDDECK_KEYSTORE) { $env:CARDDECK_KEYSTORE } else { Join-Path $buildDir "carddeck-pocket-local.keystore" }
$ksAlias  = if ($env:CARDDECK_KEY_ALIAS) { $env:CARDDECK_KEY_ALIAS } else { "carddeckpocket" }
$ksPass   = if ($env:CARDDECK_KEYSTORE_PASS) { $env:CARDDECK_KEYSTORE_PASS } else { "carddeck" }

if (Test-Path $buildDir) {
    Remove-Item -Recurse -Force (Join-Path $buildDir "res_flat"), (Join-Path $buildDir "gen"), (Join-Path $buildDir "classes"), (Join-Path $buildDir "dex") -ErrorAction SilentlyContinue
}
New-Item -ItemType Directory -Force -Path $buildDir, $resFlat, $genDir, $classesDir, $dexDir | Out-Null

Write-Host "[1/6] Compiling Pocket resources with aapt2..." -ForegroundColor Cyan
& $aapt2 compile --dir (Join-Path $root "res") -o (Join-Path $resFlat "resources.zip")

$unalignedApk = Join-Path $buildDir "app-unaligned.apk"
Write-Host "[2/6] Linking AndroidManifest + resources (minSdk=21, targetSdk=34)..." -ForegroundColor Cyan
& $aapt2 link `
    -o $unalignedApk `
    -I $androidJar `
    --manifest (Join-Path $root "AndroidManifest.xml") `
    --java $genDir `
    --min-sdk-version 21 `
    --target-sdk-version 34 `
    --auto-add-overlay `
    (Join-Path $resFlat "resources.zip")

Write-Host "[3/6] Compiling Java sources (--release 8, sharing ServerDiscovery.java)..." -ForegroundColor Cyan
$javaFiles = @(
    $sharedDiscovery,
    (Get-ChildItem -Path (Join-Path $root "src") -Filter "*.java" -Recurse | ForEach-Object { $_.FullName }),
    (Get-ChildItem -Path $genDir -Filter "*.java" -Recurse | ForEach-Object { $_.FullName })
) | ForEach-Object { $_ } | Where-Object { $_ }

& $javac --release 8 -encoding UTF-8 -classpath $androidJar -d $classesDir $javaFiles

Write-Host "[4/6] Converting .class -> DEX (min-api 21) with d8..." -ForegroundColor Cyan
$classFiles = Get-ChildItem -Path $classesDir -Filter "*.class" -Recurse | ForEach-Object { $_.FullName }
& $d8 --min-api 21 --lib $androidJar --output $dexDir $classFiles

Write-Host "[5/6] Packaging classes.dex into APK + zipalign..." -ForegroundColor Cyan
Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$zip = [System.IO.Compression.ZipFile]::Open($unalignedApk, [System.IO.Compression.ZipArchiveMode]::Update)
try {
    $existing = $zip.GetEntry("classes.dex")
    if ($existing) { $existing.Delete() }
    [System.IO.Compression.ZipFileExtensions]::CreateEntryFromFile($zip, (Join-Path $dexDir "classes.dex"), "classes.dex", [System.IO.Compression.CompressionLevel]::Optimal) | Out-Null
} finally {
    $zip.Dispose()
}

$alignedApk = Join-Path $buildDir "app-aligned.apk"
& $zipalign -f -p 4 $unalignedApk $alignedApk

if (-not (Test-Path $keystore)) {
    Write-Host "Generating local signing keystore ($keystore)..." -ForegroundColor Yellow
    & $keytool -genkeypair -v -keystore $keystore -alias $ksAlias -keyalg RSA -keysize 2048 -validity 10000 `
        -storepass $ksPass -keypass $ksPass -dname "CN=CardDeck Pocket Local, O=CardDeck, C=BR"
}

$finalApk = Join-Path $buildDir "CardDeckPocket.apk"
Write-Host "[6/6] Signing APK (v1+v2+v3, min-sdk-version 21)..." -ForegroundColor Cyan
& $apksigner sign `
    --ks $keystore `
    --ks-key-alias $ksAlias `
    --ks-pass "pass:$ksPass" `
    --key-pass "pass:$ksPass" `
    --min-sdk-version 21 `
    --v1-signing-enabled true `
    --v2-signing-enabled true `
    --v3-signing-enabled true `
    --out $finalApk `
    $alignedApk

& $apksigner verify --min-sdk-version 21 --verbose $finalApk | Select-Object -First 8
$sizeKb = [Math]::Round((Get-Item $finalApk).Length / 1024.0, 1)
Write-Host "`nSUCCESS: Built $finalApk ($sizeKb KB)" -ForegroundColor Green
