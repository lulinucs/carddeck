# CardDeck Device Manager (loopback-only local administration)
# Usage:
#   .\companion\devices.ps1 list
#   .\companion\devices.ps1 pair [-AllowRemote] [-Name "Galaxy M20"]
#   .\companion\devices.ps1 allow-remote -DeviceId <id>
#   .\companion\devices.ps1 deny-remote -DeviceId <id>
#   .\companion\devices.ps1 revoke -DeviceId <id>
param(
    [Parameter(Position = 0)]
    [ValidateSet("list", "pair", "allow-remote", "deny-remote", "revoke")]
    [string]$Action = "list",
    [string]$DeviceId = "",
    [string]$Name = "",
    [ValidateSet("pocket", "studio")]
    [string]$Profile = "pocket",
    [switch]$AllowRemote,
    [int]$HttpPort = 47321
)

$ErrorActionPreference = "Stop"
$baseUrl = "http://127.0.0.1:$HttpPort"

function Invoke-LocalApi {
    param([string]$Method, [string]$Path, [hashtable]$Body = $null)
    $uri = "$baseUrl$Path"
    try {
        if ($Method -eq "GET") {
            return Invoke-RestMethod -Method Get -Uri $uri -TimeoutSec 5
        }
        $json = ($Body | ConvertTo-Json -Compress)
        return Invoke-RestMethod -Method Post -Uri $uri -ContentType "application/json" -Body $json -TimeoutSec 5
    } catch {
        throw "Failed calling $uri (is CardDeck Companion running?): $_"
    }
}

switch ($Action) {
    "list" {
        $resp = Invoke-LocalApi -Method GET -Path "/api/devices"
        $devs = $resp.devices
        if (-not $devs -or $devs.Count -eq 0) {
            Write-Host "No paired devices yet." -ForegroundColor Yellow
            exit 0
        }
        $devs | ForEach-Object {
            [PSCustomObject]@{
                DeviceId    = $_.device_id
                Name        = $_.name
                Profile     = $_.profile
                Online      = $_.online
                Control     = $_.permissions.control
                RemoteInput = $_.permissions.remote_input
                Revoked     = $_.revoked
                LastIP      = $_.last_ip
            }
        } | Format-Table -AutoSize
    }
    "pair" {
        $resp = Invoke-LocalApi -Method POST -Path "/api/admin/pair" -Body @{
            allow_remote = [bool]$AllowRemote
            profile      = $Profile
            name         = $Name
            ttl_s        = 180
        }
        Write-Host "`n=========================================" -ForegroundColor Cyan
        Write-Host "  CARDDECK PAIRING PIN:  $($resp.pin)" -ForegroundColor Green
        Write-Host "=========================================" -ForegroundColor Cyan
        Write-Host "  Profile:      $($resp.profile)"
        Write-Host "  Remote Input: $($resp.allow_remote)"
        Write-Host "  Expires in:   $($resp.expires_in_s)s (single use)" -ForegroundColor Yellow
        Write-Host ""
    }
    "allow-remote" {
        if (-not $DeviceId) { throw "Specify -DeviceId <id>" }
        $resp = Invoke-LocalApi -Method POST -Path "/api/admin/devices/permissions" -Body @{
            device_id    = $DeviceId
            remote_input = $true
        }
        Write-Host "Remote input ENABLED for $($resp.device.name) ($($resp.device.device_id))." -ForegroundColor Green
    }
    "deny-remote" {
        if (-not $DeviceId) { throw "Specify -DeviceId <id>" }
        $resp = Invoke-LocalApi -Method POST -Path "/api/admin/devices/permissions" -Body @{
            device_id    = $DeviceId
            remote_input = $false
        }
        Write-Host "Remote input DISABLED for $($resp.device.name) ($($resp.device.device_id))." -ForegroundColor Yellow
    }
    "revoke" {
        if (-not $DeviceId) { throw "Specify -DeviceId <id>" }
        $resp = Invoke-LocalApi -Method POST -Path "/api/admin/devices/revoke" -Body @{
            device_id = $DeviceId
        }
        Write-Host "Device $($resp.revoked) REVOKED immediately (HTTP + Pocket Remote invalidated)." -ForegroundColor Red
    }
}
