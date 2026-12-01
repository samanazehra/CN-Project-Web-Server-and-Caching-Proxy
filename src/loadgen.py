"""
loadgen.py - closed-loop HTTP load generator (an ApacheBench-style tool on raw sockets).

C worker threads each send requests back-to-back for D seconds and we report
requests per second and latency. With --keepalive every worker reuses one
persistent HTTP/1.1 connection; without it every request opens a new TCP
connection (HTTP/1.0), which is what `ab` does without -k.

Example (Laptop A):
  python src/loadgen.py --url http://192.168.30.10:8080/img/img01.png -c 8 -d 5 --keepalive --bind 192.168.10.10
"""

import argparse
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from http_common import (  # noqa: E402
    Headers, SockReader, build_request, keep_alive_wanted, open_connection,
    parse_absolute_url, parse_response_head, read_response_body, split_hostport,
)


def run(url, concurrency, duration, keepalive, proxy=None, bind=None):
    host, port, path = parse_absolute_url(url)
    dest = split_hostport(proxy, 3128) if proxy else (host, port)
    target = url if proxy else path
    version = "HTTP/1.1" if keepalive else "HTTP/1.0"
    h = Headers()
    h.add("Host", "%s:%d" % (host, port))
    h.add("User-Agent", "P20-loadgen/1.0")
    h.add("Connection", "keep-alive" if keepalive else "close")
    raw = build_request("GET", target, h, version=version)

    lock = threading.Lock()
    latencies, counters = [], {"ok": 0, "errors": 0, "connections": 0, "bytes": 0}
    deadline = time.perf_counter() + duration

    def worker():
        sock = reader = None
        local_lat, ok, err, conns, nbytes = [], 0, 0, 0, 0
        while time.perf_counter() < deadline:
            t0 = time.perf_counter()
            try:
                if sock is None:
                    sock = open_connection(dest[0], dest[1], bind, timeout=30)
                    reader = SockReader(sock)
                    conns += 1
                sock.sendall(raw)
                rv, status, _, rh = parse_response_head(reader.read_head())
                body = read_response_body(reader, "GET", status, rh)
                local_lat.append((time.perf_counter() - t0) * 1000)
                ok += 1
                nbytes += len(body)
                if not (keepalive and keep_alive_wanted(rv, rh)):
                    sock.close()
                    sock = None
            except Exception:
                err += 1
                if sock is not None:
                    sock.close()
                sock = None
        if sock is not None:
            sock.close()
        with lock:
            latencies.extend(local_lat)
            counters["ok"] += ok
            counters["errors"] += err
            counters["connections"] += conns
            counters["bytes"] += nbytes

    start = time.perf_counter()
    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - start
    latencies.sort()

    def pct(p):
        if not latencies:
            return None
        return round(latencies[min(len(latencies) - 1, int(p / 100.0 * len(latencies)))], 2)

    return {
        "keepalive": keepalive,
        "via_proxy": bool(proxy),
        "concurrency": concurrency,
        "duration_s": round(elapsed, 3),
        "requests_ok": counters["ok"],
        "errors": counters["errors"],
        "tcp_connections": counters["connections"],
        "req_per_s": round(counters["ok"] / elapsed, 2),
        "throughput_kBps": round(counters["bytes"] / elapsed / 1024, 1),
        "latency_mean_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "latency_p50_ms": pct(50),
        "latency_p95_ms": pct(95),
    }


def main():
    p = argparse.ArgumentParser(description="HTTP load generator (raw sockets)")
    p.add_argument("--url", required=True)
    p.add_argument("-c", "--concurrency", type=int, default=8)
    p.add_argument("-d", "--duration", type=float, default=5.0)
    p.add_argument("--keepalive", action="store_true")
    p.add_argument("--proxy", default=None)
    p.add_argument("--bind", default=None)
    p.add_argument("--json", action="store_true")
    a = p.parse_args()
    r = run(a.url, a.concurrency, a.duration, a.keepalive, a.proxy, a.bind)
    if a.json:
        print(json.dumps(r))
    else:
        for k, v in r.items():
            print("%-18s %s" % (k, v))


if __name__ == "__main__":
    main()
