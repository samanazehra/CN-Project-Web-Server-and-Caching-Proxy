# Laptop B (R2): start the origin web server on the server subnet.
#   powershell -ExecutionPolicy Bypass -File scripts\start_server.ps1
$root = Split-Path -Parent $PSScriptRoot
python (Join-Path $root "src\server.py") --host 192.168.30.10 --port 8080 --root (Join-Path $root "www") @args
