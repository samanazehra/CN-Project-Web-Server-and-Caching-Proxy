# Laptop A (R1): start the caching proxy on the proxy subnet.
#   powershell -ExecutionPolicy Bypass -File scripts\start_proxy.ps1
# Upstream connections leave from 192.168.20.10, so they are routed R1 -> R2 to the origin.
$root = Split-Path -Parent $PSScriptRoot
python (Join-Path $root "src\proxy.py") --host 192.168.20.10 --port 3128 --source-ip 192.168.20.10 --origin 192.168.30.10:8080 @args
