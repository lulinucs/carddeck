param(
    [string]$Port = "",
    [switch]$Background,
    [switch]$VerboseLog
)

$ErrorActionPreference = "Stop"
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $scriptDir ".venv\Scripts\python.exe"
$venvPythonW = Join-Path $scriptDir ".venv\Scripts\pythonw.exe"

if (-not (Test-Path $venvPython)) {
    Write-Error "Virtual environment not found at $venvPython. Run setup first."
}

$argsList = @("-m", "carddeck_companion")
if ($Port) {
    $argsList += @("--port", $Port)
}
if ($VerboseLog) {
    $argsList += "--verbose"
}

if ($Background) {
    $exe = if (Test-Path $venvPythonW) { $venvPythonW } else { $venvPython }
    Start-Process -FilePath $exe -ArgumentList $argsList -WorkingDirectory $scriptDir -WindowStyle Hidden
    Write-Host "CardDeck Companion started in background."
} else {
    Push-Location $scriptDir
    try {
        & $venvPython @argsList
    } finally {
        Pop-Location
    }
}
