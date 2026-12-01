<#
  demo_scenes.ps1 - the scripted live demo shown in the demo video (run on Laptop A,
  both routers set up, server running on Laptop B, proxy running on Laptop A).

  Started by scripts\record_demo.py, which also adds the voiceover and captions.
  Each scene lasts at least as long as its narration (video_build\durations.json).
  It can also be run by hand during the live demo:
    powershell -ExecutionPolicy Bypass -File scripts\demo_scenes.ps1
#>
param([string]$SceneLog = "")
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$Host.UI.RawUI.WindowTitle = "CS3001 Project 20 - live demo"
$srv = "http://192.168.30.10:8080"
$prx = "192.168.20.10:3128"
$cli = "192.168.10.10"
$edge = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
$wireshark = "C:\Program Files\Wireshark\Wireshark.exe"
$edgeProfile = Join-Path $env:TEMP "p20_demo_edge"
$fileUrl = "file:///" + ($root -replace "\\", "/" -replace " ", "%20")

$durations = @{}
$durFile = Join-Path $root "video_build\durations.json"
if (Test-Path $durFile) {
    (Get-Content $durFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $durations[$_.Name] = [double]$_.Value }
}
$script:sceneStart = Get-Date
$script:sceneId = ""

function Start-Scene([string]$id, [string]$title, [string[]]$lines) {
    $script:sceneId = $id
    $script:sceneStart = Get-Date
    if ($SceneLog) {
        $epoch = ([DateTimeOffset]$script:sceneStart).ToUnixTimeMilliseconds() / 1000.0
        Add-Content -Path $SceneLog -Value ("{0},{1}" -f $id, $epoch)
    }
    Clear-Host
    Write-Host ""
    Write-Host ("  " + "=" * 96) -ForegroundColor DarkCyan
    Write-Host ("   [$id/11]  $title") -ForegroundColor Yellow
    Write-Host ("  " + "=" * 96) -ForegroundColor DarkCyan
    foreach ($l in $lines) { Write-Host "   $l" -ForegroundColor Cyan }
    Write-Host ""
}
function Complete-Scene([double]$minimum = 6) {
    # Stay on the scene until its narration has finished (plus a short gap).
    $need = [Math]::Max($minimum, $(if ($durations.ContainsKey($script:sceneId)) { $durations[$script:sceneId] + 0.8 } else { $minimum }))
    $left = $need - ((Get-Date) - $script:sceneStart).TotalSeconds
    if ($left -gt 0) { Start-Sleep -Milliseconds ([int]($left * 1000)) }
}
function Show-Cmd([string]$text) { Write-Host "  PS> $text" -ForegroundColor Green }
function Open-Page([string]$url, [double]$seconds) {
    Start-Process $edge -ArgumentList "--user-data-dir=`"$edgeProfile`" --no-first-run --new-window --start-maximized --app=$url" | Out-Null
    Start-Sleep -Milliseconds ([int]($seconds * 1000))
    Get-CimInstance Win32_Process -Filter "Name='msedge.exe'" | Where-Object { $_.CommandLine -like "*p20_demo_edge*" } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
function Open-Capture([string]$file, [string]$filter, [double]$seconds) {
    $p = Start-Process $wireshark -ArgumentList "-r `"$root\captures\$file`" -Y `"$filter`"" -WindowStyle Maximized -PassThru
    Start-Sleep -Milliseconds ([int]($seconds * 1000))
    Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
}

# 1 ------------------------------------------------------------------ title
Start-Scene "01" "HTTP/1.1 Web Server and Caching Proxy from Sockets" @(
    "CS3001 Computer Networks - Project 20 - FAST-NUCES Karachi",
    "Syeda Samana Zehra Rizvi (24K-0710)  &  Fizza Batool (24K-0587)",
    "",
    "Origin server + caching proxy written directly on TCP sockets in Python (no HTTP libraries).",
    "Routed topology: 2 routers, 4 subnets, built from two Windows laptops (no VMs).",
    "Goal: measure how persistent connections and caching change page load time.")
Complete-Scene

# 2 ------------------------------------------------------------------ topology
Start-Scene "02" "Topology and addressing plan" @(
    "Laptop A = R1: client 192.168.10.10 (LAN-CLIENT), proxy 192.168.20.10:3128 (LAN-PROXY)",
    "Laptop B = R2: origin web server 192.168.30.10:8080 (LAN-SERVER)",
    "Transit subnet = shared Wi-Fi LAN.")
Start-Sleep -Seconds 1
Open-Page "$fileUrl/docs/topology.svg" ([Math]::Max(8, $durations["02"] - 1))
Complete-Scene

# 3 ------------------------------------------------------------------ routing
Start-Scene "03" "PowerShell on R1: static routes, forwarding, traceroute" @()
Show-Cmd "Get-NetRoute  (project subnets)"
Get-NetRoute -AddressFamily IPv4 | Where-Object { $_.DestinationPrefix -match "^192\.168\.(10|20|30)\.0/24" } |
    Format-Table DestinationPrefix, NextHop, InterfaceAlias -AutoSize | Out-Host
Show-Cmd "Get-NetIPInterface  (Forwarding = router mode)"
Get-NetIPInterface -AddressFamily IPv4 | Where-Object { $_.InterfaceAlias -like "LAN-*" -or $_.InterfaceAlias -like "Wi-Fi*" } |
    Format-Table InterfaceAlias, Forwarding -AutoSize | Out-Host
Show-Cmd "tracert -d -h 5 192.168.30.10"
tracert -d -w 1000 -h 5 192.168.30.10
Show-Cmd "ping -n 2 -S 192.168.10.10 192.168.30.10   (client subnet -> server subnet)"
ping -n 2 -S $cli 192.168.30.10
Complete-Scene

# 4 ------------------------------------------------------------------ server features
Start-Scene "04" "Origin server: methods and status codes (raw sockets)" @()
Show-Cmd "curl.exe -I $srv/index.html"
curl.exe -s -I --interface $cli "$srv/index.html"
Show-Cmd "curl.exe -I $srv/old"
curl.exe -s -I --interface $cli "$srv/old" | Select-String "^HTTP|^Location"
Show-Cmd "curl.exe -I $srv/does-not-exist.html"
curl.exe -s -I --interface $cli "$srv/does-not-exist.html" | Select-Object -First 1
Show-Cmd "curl.exe -d `"name=Samana&message=hello`" $srv/submit   (POST)"
(curl.exe -s --interface $cli -d "name=Samana&message=hello" "$srv/submit") -replace "<[^>]+>", " " -replace "\s+", " "
Complete-Scene

# 5 ------------------------------------------------------------------ persistent vs non
Start-Scene "05" "Non-persistent HTTP/1.0 vs persistent HTTP/1.1 (page with 20 objects)" @()
Show-Cmd "python src\client.py --mode nonpersistent"
python src\client.py --url "$srv/" --mode nonpersistent --bind $cli | Select-String "mode|page load|requests|TCP"
Show-Cmd "python src\client.py --mode persistent"
python src\client.py --url "$srv/" --mode persistent --bind $cli | Select-String "mode|page load|requests|TCP"
Write-Host "`n   -> same 21 requests: 21 TCP connections vs 1" -ForegroundColor Yellow
Complete-Scene

# 6 ------------------------------------------------------------------ proxy
Start-Scene "06" "Caching proxy: MISS, then HIT (no traffic to the origin)" @()
Invoke-RestMethod "http://$prx/__proxy/purge" | Out-Null
Show-Cmd "client.py --proxy $prx   (1st visit, empty cache)"
python src\client.py --url "$srv/" --mode persistent --proxy $prx --bind $cli | Select-String "page load|X-Cache"
Show-Cmd "client.py --proxy $prx   (2nd visit)"
python src\client.py --url "$srv/" --mode persistent --proxy $prx --bind $cli | Select-String "page load|X-Cache"
Show-Cmd "curl.exe http://$prx/__proxy/stats"
$st = Invoke-RestMethod "http://$prx/__proxy/stats"
"   hits={0}  misses={1}  origin_requests={2}  bytes_saved_by_hits={3}" -f $st.hits, $st.misses, $st.upstream_requests, $st.bytes_saved_hits
Complete-Scene

# 7 ------------------------------------------------------------------ conditional GET
Start-Scene "07" "Conditional GET: stale entries revalidated with 304 Not Modified" @()
Invoke-RestMethod "http://$prx/__proxy/expire" | Out-Null
Invoke-RestMethod "http://$prx/__proxy/reset-stats" | Out-Null
Show-Cmd "client.py --proxy $prx   (cache marked stale)"
python src\client.py --url "$srv/" --mode persistent --proxy $prx --bind $cli | Select-String "page load|X-Cache"
$st = Invoke-RestMethod "http://$prx/__proxy/stats"
"   revalidated={0}  bytes_from_origin={1}  bytes_saved_by_304={2}" -f $st.revalidated, $st.upstream_bytes, $st.bytes_saved_304
$etag = ((curl.exe -s -I --interface $cli "$srv/img/img01.png") | Select-String "^ETag:").ToString().Split(" ", 2)[1].Trim()
Show-Cmd "curl.exe -I -H 'If-None-Match: $etag' $srv/img/img01.png"
# PowerShell 5.1 drops embedded quotes when calling native programs, so escape them for curl.
curl.exe -s -I --interface $cli -H ("If-None-Match: " + ($etag -replace '"', '\"')) "$srv/img/img01.png" | Select-String "^HTTP|^ETag"
Complete-Scene

# 8 ------------------------------------------------------------------ live capture
Start-Scene "08" "Live packet capture with tshark on R1's Wi-Fi interface" @(
    "Persistent page load: every request uses the SAME TCP source port = one connection.")
$cap = Join-Path $env:TEMP "p20_demo_live.pcapng"
$dc = Start-Process "C:\Program Files\Wireshark\dumpcap.exe" -ArgumentList "-q -i Wi-Fi -f `"host 192.168.30.10`" -a duration:6 -w `"$cap`"" -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 2
python src\client.py --url "$srv/" --mode persistent --bind $cli | Out-Null
$dc.WaitForExit()
& "C:\Program Files\Wireshark\tshark.exe" -r $cap -Y "tcp.flags.syn==1 || http.request" -T fields -e frame.number -e ip.src -e tcp.srcport -e ip.dst -e tcp.dstport -e http.request.method -e http.request.uri 2>$null | Select-Object -First 14
Complete-Scene

# 9 ------------------------------------------------------------------ Wireshark GUI
Start-Scene "09" "Wireshark: saved captures" @("02_http11_persistent.pcapng  and  04_conditional_get_304.pcapng")
$half = [Math]::Max(6, ($durations["09"] - 1) / 2)
Open-Capture "02_http11_persistent.pcapng" "http" $half
Open-Capture "04_conditional_get_304.pcapng" "http.response.code==304 || http.request" $half
Complete-Scene

# 10 ----------------------------------------------------------------- Clumsy
Start-Scene "10" "Network impairment with Clumsy (Windows counterpart of tc netem)" @(
    "Filter: ip.DstAddr == 192.168.30.10 or ip.SrcAddr == 192.168.30.10",
    "Lag inbound + outbound: 10 / 50 / 100 ms  ->  +20 / +100 / +200 ms RTT, 3 runs each")
Start-Sleep -Seconds 1
Open-Page "$fileUrl/screenshots/09_clumsy_20ms.png" ([Math]::Max(7, $durations["10"] - 1.5))
Complete-Scene

# 11 ----------------------------------------------------------------- results
Start-Scene "11" "Results: 3 conditions x 3 runs" @(
    "Persistent ~1.9x faster than non-persistent; warm cache ~17 ms vs ~7 s direct at +200 ms.",
    "Full tables, captures and report: GitHub repository + Technical_Report.pdf")
$third = [Math]::Max(5, ($durations["11"] - 1) / 2)
Open-Page "$fileUrl/results/charts/plt_by_mode.png" $third
Open-Page "http://192.168.20.10:3128/" $third
Complete-Scene
Clear-Host
Write-Host "`n`n   Thank you!  -  CS3001 Project 20" -ForegroundColor Yellow
Start-Sleep -Seconds 2
