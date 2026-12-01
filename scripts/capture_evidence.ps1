<#
  capture_evidence.ps1 - records one .pcapng per key protocol exchange (run on Laptop A)

  Prerequisites: both laptops set up as routers, origin server running on Laptop B,
  caching proxy running on Laptop A (scripts\start_proxy.ps1), Clumsy turned OFF.

    powershell -ExecutionPolicy Bypass -File scripts\capture_evidence.ps1

  Captures on BOTH the Wi-Fi interface (traffic that crosses R1 -> R2) and the
  Npcap loopback interface (client -> proxy traffic, which stays inside Laptop A).
  For every capture a *_summary.txt is written listing the packets to screenshot.
#>
param(
    [string]$Server = "192.168.30.10",
    [int]$ServerPort = 8080,
    [string]$Proxy = "192.168.20.10",
    [int]$ProxyPort = 3128,
    [string]$Client = "192.168.10.10",
    [int]$Seconds = 20
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$capDir = Join-Path $root "captures"
New-Item -ItemType Directory -Force -Path $capDir | Out-Null
$ws = "C:\Program Files\Wireshark"
$dumpcap = Join-Path $ws "dumpcap.exe"
$tshark = Join-Path $ws "tshark.exe"
if (-not (Test-Path $dumpcap)) { Write-Host "Wireshark not found in $ws" -ForegroundColor Red; exit 1 }

$clientPy = Join-Path $root "src\client.py"
# From here on, a failing helper command (e.g. tshark on an empty file) must not abort the run.
$ErrorActionPreference = "Continue"
$base = "http://${Server}:${ServerPort}"
$proxyAddr = "${Proxy}:${ProxyPort}"

# ------------------------------------------------------------- interfaces
$ifList = & $dumpcap -D
$wifiIf = ($ifList | Where-Object { $_ -match "\(Wi-?Fi" } | Select-Object -First 1)
$loopIf = ($ifList | Where-Object { $_ -match "NPF_Loopback" } | Select-Object -First 1)
if (-not $wifiIf -or -not $loopIf) {
    Write-Host "Could not find Wi-Fi and loopback capture interfaces:" -ForegroundColor Red
    $ifList; exit 1
}
$wifiDev = ($wifiIf -split " ")[1]
$loopDev = ($loopIf -split " ")[1]
Write-Host "Capturing on: $wifiIf"
Write-Host "              $loopIf"
$bpf = "host $Server or host $Proxy or host $Client"

function Invoke-Capture([string]$name, [scriptblock]$scenario, [string]$guide) {
    $file = Join-Path $capDir "$name.pcapng"
    if (Test-Path $file) { Remove-Item $file }
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    # Start-Process does not quote arguments itself, so values with spaces are quoted here.
    $dcArgs = "-i $wifiDev -f `"$bpf`" -i $loopDev -f `"$bpf`" -a duration:$Seconds -w `"$file`""
    $proc = Start-Process -FilePath $dumpcap -ArgumentList $dcArgs -PassThru -NoNewWindow
    Start-Sleep -Seconds 3
    & $scenario
    Write-Host "waiting for capture to finish ($Seconds s window)..."
    $proc.WaitForExit()

    $summary = Join-Path $capDir "${name}_summary.txt"
    $lines = @("# $name", "", "WHAT TO SCREENSHOT:", $guide, "")
    $lines += "---- TCP connections (SYN without ACK) ----"
    $lines += (& $tshark -r $file -Y "tcp.flags.syn==1 && tcp.flags.ack==0" -T fields -e frame.number -e ip.src -e tcp.srcport -e ip.dst -e tcp.dstport 2>$null)
    $lines += "", "---- HTTP messages ----"
    $lines += "frame`tsrc`tsport`tdst`tdport`tstream`tmethod`turi`tversion`tstatus"
    $lines += (& $tshark -r $file -Y "http" -T fields -e frame.number -e ip.src -e tcp.srcport -e ip.dst -e tcp.dstport -e tcp.stream -e http.request.method -e http.request.uri -e http.request.version -e http.response.code 2>$null)
    $lines += "", "---- TCP conversations ----"
    $lines += (& $tshark -r $file -q -z conv,tcp 2>$null)
    $lines | Out-File -Encoding utf8 $summary
    Write-Host "saved $file and $summary" -ForegroundColor Green
}

# ------------------------------------------------------------- scenarios
Invoke-Capture "01_http10_nonpersistent" {
    python $clientPy --url "$base/" --mode nonpersistent --bind $Client
} "Filter 'tcp.flags.syn==1 && tcp.flags.ack==0' -> 21 separate TCP handshakes (one per object). Then filter 'http' and mark: request line 'GET /img/img01.png HTTP/1.0', 'Connection: close' header, and the FIN after each response. Annotate src 192.168.10.10 -> dst 192.168.30.10:8080 (crosses R1 and R2)."

Invoke-Capture "02_http11_persistent" {
    python $clientPy --url "$base/" --mode persistent --bind $Client
} "Filter 'tcp.stream==0 && http' -> all 21 requests on ONE TCP connection (same source port). Mark 'HTTP/1.1', 'Connection: keep-alive', 'Keep-Alive: timeout=15' and Content-Length in a response. Statistics -> Conversations -> TCP shows a single conversation."

Invoke-Capture "03_proxy_miss_then_hit" {
    Invoke-RestMethod -Uri "http://${proxyAddr}/__proxy/purge" | Out-Null
    python $clientPy --url "$base/" --mode persistent --proxy $proxyAddr --bind $Client
    Start-Sleep -Seconds 1
    python $clientPy --url "$base/" --mode persistent --proxy $proxyAddr --bind $Client
} "Filter 'tcp.port==3128 && http.request' -> 42 requests from client 192.168.10.10 to proxy 192.168.20.10 (absolute-form 'GET http://192.168.30.10:8080/... HTTP/1.1'). Filter 'ip.dst==192.168.30.10 && http.request' -> only 21 requests reach the origin (first visit = MISS). Mark 'X-Cache: MISS' in a first-visit response and 'X-Cache: HIT' + 'Age' in a second-visit response."

Invoke-Capture "04_conditional_get_304" {
    Invoke-RestMethod -Uri "http://${proxyAddr}/__proxy/expire" | Out-Null
    python $clientPy --url "$base/" --mode persistent --proxy $proxyAddr --bind $Client
    $etag = (curl.exe -s -I --interface $Client "$base/img/img01.png" | Select-String -Pattern "^ETag:").ToString().Split(" ", 2)[1].Trim()
    curl.exe -s -o NUL -D - --interface $Client -H ("If-None-Match: " + ($etag -replace '"', '\"')) "$base/img/img01.png"
    curl.exe -s -o NUL -D - --interface $Client -H "If-Modified-Since: Fri, 01 Jan 2100 00:00:00 GMT" "$base/img/img02.png"
} "Filter 'http.response.code==304' -> the proxy's revalidation (proxy 192.168.20.10 -> origin) with 'If-None-Match' + 'If-Modified-Since' request headers and '304 Not Modified' replies with NO body. Mark the ETag value matching between request and response, and 'X-Cache: REVALIDATED' in the response the client got from the proxy."

Invoke-Capture "05_methods_and_status_codes" {
    curl.exe -s -o NUL -D - --interface $Client "$base/index.html"
    curl.exe -s -I --interface $Client "$base/index.html"
    curl.exe -s -o NUL -D - --interface $Client "$base/old"
    curl.exe -s -o NUL -D - --interface $Client "$base/about"
    curl.exe -s -o NUL -D - --interface $Client "$base/does-not-exist.html"
    curl.exe -s -D - --interface $Client -d "name=Samana&message=hello" "$base/submit"
} "Filter 'http' -> mark: 200 OK with Content-Length; HEAD response (headers only, no body); 301 with 'Location: /index.html'; 301 /about -> /about/; 404 Not Found; POST /submit with Content-Type application/x-www-form-urlencoded and its request body (Expand 'HTML Form URL Encoded')."

Invoke-Capture "06_icmp_ping_traceroute" {
    ping -n 4 -S $Client $Server
    tracert -d -w 1000 -h 5 $Server
} "Filter 'icmp' -> Echo request/reply between 192.168.10.10 and 192.168.30.10 (routed between subnets via R1/R2), and the traceroute probes with increasing TTL (expand IPv4 header -> Time to Live)."

Write-Host "`nAll captures are in $capDir. Open each .pcapng in Wireshark and follow the *_summary.txt hints for screenshots." -ForegroundColor Green
