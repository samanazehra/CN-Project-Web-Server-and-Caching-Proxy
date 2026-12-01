<#
  teardown_router.ps1 - undoes setup_router.ps1 (run as Administrator)

    powershell -ExecutionPolicy Bypass -File scripts\teardown_router.ps1

  Removes the static routes, firewall rules and LAN IP addresses, and turns
  router mode (forwarding / weak-host) off again. The loopback adapters
  themselves stay installed (harmless); to remove them: Device Manager ->
  Network adapters -> right-click "Microsoft KM-TEST Loopback Adapter" -> Uninstall device.
#>
$ErrorActionPreference = "Continue"

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    Write-Host "Run PowerShell as Administrator." -ForegroundColor Red; exit 1
}

foreach ($prefix in "192.168.10.0/24", "192.168.20.0/24", "192.168.30.0/24") {
    Get-NetRoute -DestinationPrefix $prefix -ErrorAction SilentlyContinue |
        Where-Object { $_.NextHop -ne "0.0.0.0" } |
        Remove-NetRoute -Confirm:$false -ErrorAction SilentlyContinue
}
Write-Host "Static routes removed."

Get-NetFirewallRule -Group "CN-P20" -ErrorAction SilentlyContinue | Remove-NetFirewallRule
Write-Host "Firewall rules removed."

foreach ($name in "LAN-CLIENT", "LAN-PROXY", "LAN-SERVER") {
    if (Get-NetAdapter -Name $name -IncludeHidden -ErrorAction SilentlyContinue) {
        Get-NetIPAddress -InterfaceAlias $name -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue
        Set-NetIPInterface -InterfaceAlias $name -AddressFamily IPv4 -Forwarding Disabled -WeakHostSend Disabled -WeakHostReceive Disabled -ErrorAction SilentlyContinue
        Write-Host "$name cleared."
    }
}

Get-NetAdapter | Where-Object { $_.PhysicalMediaType -match "802.11" } | ForEach-Object {
    Set-NetIPInterface -InterfaceAlias $_.Name -AddressFamily IPv4 -Forwarding Disabled -WeakHostSend Disabled -WeakHostReceive Disabled -ErrorAction SilentlyContinue
    Write-Host "Router mode disabled on $($_.Name)."
}
Write-Host "`nDone. This laptop is back to normal." -ForegroundColor Green
