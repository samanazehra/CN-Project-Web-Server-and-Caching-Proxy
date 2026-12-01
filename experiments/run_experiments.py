"""
run_experiments.py - the full measurement matrix (run on Laptop A).

For each network condition (added RTT, default 20 / 100 / 200 ms) and each
run (default 3) it measures:

  Page load (21 HTTP objects: base page + 20 embedded)
    nonpersistent     HTTP/1.0, new TCP connection per object, serial
    parallel          HTTP/1.0, non-persistent, 6 parallel connections
    persistent        HTTP/1.1 keep-alive, one TCP connection
    proxy_cold        via proxy, cache purged      -> every object a MISS
    proxy_warm        via proxy, cache fresh       -> every object a HIT
    proxy_revalidate  via proxy, cache stale       -> conditional GET, 304s
  Throughput (closed-loop load generator, 8 workers, 5 s)
    lg_direct_close       new TCP connection per request
    lg_direct_keepalive   persistent connections
    lg_proxy_hit          persistent connections to the proxy, cache hits

The delay is added with Clumsy on Laptop A; the script tells you exactly what
to set before each condition and verifies the RTT it measures.

Usage:
  python experiments/run_experiments.py
  python experiments/run_experiments.py --conditions 20,100,200 --runs 3
"""

import argparse
import csv
import datetime
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "src"))
from client import load_page  # noqa: E402
from http_common import (  # noqa: E402
    Headers, SockReader, build_request, open_connection, parse_response_head,
    read_response_body, split_hostport, tcp_rtt_ms,
)
from loadgen import run as loadgen_run  # noqa: E402

FIELDS = [
    "timestamp", "condition_ms", "run", "measured_rtt_ms", "mode",
    "plt_ms", "requests", "tcp_connections", "body_bytes",
    "origin_requests", "origin_bytes", "origin_tcp_connections",
    "hits", "misses", "revalidated", "hit_ratio", "bytes_saved",
    "req_per_s", "latency_mean_ms", "latency_p95_ms", "errors",
]


def http_call(host, port, method, path, bind=None):
    """Tiny raw-socket request used to talk to the admin endpoints."""
    sock = open_connection(host, port, bind, timeout=15)
    try:
        h = Headers()
        h.add("Host", "%s:%d" % (host, port))
        h.add("Connection", "close")
        h.add("Content-Length", "0")
        sock.sendall(build_request(method, path, h))
        reader = SockReader(sock)
        _, status, _, rh = parse_response_head(reader.read_head())
        body = read_response_body(reader, method, status, rh)
        return json.loads(body.decode() or "{}")
    finally:
        sock.close()


def retry(fn, *args, **kwargs):
    """Run one measurement, repeating it (up to 3 tries) if the Wi-Fi drops a connection."""
    for attempt in (1, 2, 3):
        try:
            return fn(*args, **kwargs)
        except (OSError, Exception) as exc:
            if attempt == 3:
                raise
            print("   (network error: %s - repeating this measurement)" % exc)
            time.sleep(3)


def clumsy_instructions(cond, server_ip):
    lag = cond / 2.0
    print("\n" + "=" * 72)
    print(" CONDITION: +%d ms RTT" % cond)
    print("=" * 72)
    print(" In Clumsy (run as Administrator) set:")
    print("   Filter : ip.DstAddr == %s or ip.SrcAddr == %s" % (server_ip, server_ip))
    print("   [x] Lag   Inbound [x]  Outbound [x]   Delay(ms) = %g" % lag)
    print("   (every other function unticked)  ->  click Start")
    print("   Each direction is delayed %g ms, so the round trip grows by %d ms." % (lag, cond))


def proxy_stats(proxy, bind):
    return http_call(proxy[0], proxy[1], "GET", "/__proxy/stats", bind)


def page_row(res, stats=None):
    row = {
        "plt_ms": res["plt_ms"], "requests": res["requests"],
        "tcp_connections": res["tcp_connections"], "body_bytes": res["body_bytes"],
    }
    if stats is None:  # direct to origin
        row.update(origin_requests=res["requests"], origin_bytes=res["body_bytes"],
                   origin_tcp_connections=res["tcp_connections"])
    else:
        row.update(
            origin_requests=stats["upstream_requests"],
            origin_bytes=stats["upstream_bytes"],
            origin_tcp_connections=stats["upstream_tcp_connections_opened"],
            hits=stats["hits"], misses=stats["misses"], revalidated=stats["revalidated"],
            hit_ratio=stats["hit_ratio"],
            bytes_saved=stats["bytes_saved_hits"] + stats["bytes_saved_304"],
        )
    return row


def main():
    p = argparse.ArgumentParser(description="P20 experiment matrix")
    p.add_argument("--server", default="192.168.30.10:8080")
    p.add_argument("--proxy", default="192.168.20.10:3128")
    p.add_argument("--bind", default="192.168.10.10", help="client source IP")
    p.add_argument("--conditions", default="20,100,200", help="added RTT in ms")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--loadgen-seconds", type=float, default=5.0)
    p.add_argument("--concurrency", type=int, default=8)
    p.add_argument("--out", default=os.path.join(HERE, "..", "results", "raw_results.csv"))
    p.add_argument("--append", action="store_true",
                   help="add rows to an existing results file instead of overwriting it "
                        "(e.g. to redo only --conditions 200)")
    p.add_argument("--no-prompt", action="store_true",
                   help="do not wait for Clumsy (testing only)")
    a = p.parse_args()

    server = split_hostport(a.server, 8080)
    proxy = split_hostport(a.proxy, 3128)
    bind = a.bind or None
    base_url = "http://%s:%d/" % server
    lg_url = "http://%s:%d/img/img10.png" % server
    conditions = [int(c) for c in a.conditions.split(",")]
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)

    print("Checking that the origin server and proxy are reachable ...")
    try:
        http_call(server[0], server[1], "GET", "/__stats", bind)
        proxy_stats(proxy, bind)
    except Exception as exc:
        print("ERROR: cannot reach server %s or proxy %s from %s: %s" % (
            a.server, a.proxy, bind, exc))
        print("Is server.py running on Laptop B, proxy.py on Laptop A, and are both routers set up?")
        sys.exit(1)
    base_rtt = tcp_rtt_ms(server[0], server[1], bind)
    print("OK. Baseline RTT to origin (Clumsy off) = %.1f ms" % base_rtt)

    if a.append and os.path.exists(a.out):
        # Drop partial rows of the conditions being re-measured, keep the rest.
        with open(a.out, newline="") as f:
            kept = [r for r in csv.DictReader(f) if int(r["condition_ms"]) not in conditions]
        print("Appending: keeping %d existing rows for other conditions." % len(kept))
    else:
        kept = []
    with open(a.out, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(kept)

        for cond in conditions:
            while True:
                if not a.no_prompt:
                    clumsy_instructions(cond, server[0])
                    input("\n Press Enter when Clumsy is running with %g ms ... " % (cond / 2.0))
                rtt = tcp_rtt_ms(server[0], server[1], bind)
                expected = base_rtt + cond
                print(" measured RTT = %.1f ms (expected about %.0f ms)" % (rtt, expected))
                if a.no_prompt or abs(rtt - expected) <= max(8.0, 0.25 * expected):
                    break
                ans = input(" RTT is far from expected - Clumsy settings wrong? [r]etry / [c]ontinue: ")
                if ans.strip().lower().startswith("c"):
                    break

            for run in range(1, a.runs + 1):
                print("\n -- condition +%d ms, run %d/%d --" % (cond, run, a.runs))
                rtt = tcp_rtt_ms(server[0], server[1], bind, samples=5)

                def emit(mode, data):
                    row = {k: "" for k in FIELDS}
                    row.update(timestamp=datetime.datetime.now().isoformat(timespec="seconds"),
                               condition_ms=cond, run=run, measured_rtt_ms=round(rtt, 2),
                               mode=mode)
                    row.update(data)
                    writer.writerow(row)
                    f.flush()
                    shown = data.get("plt_ms", data.get("req_per_s"))
                    unit = "ms PLT" if "plt_ms" in data else "req/s"
                    print("   %-20s %9.1f %s  conns=%s origin_reqs=%s" % (
                        mode, shown, unit, data.get("tcp_connections"),
                        data.get("origin_requests", "-")))

                for mode in ("nonpersistent", "parallel", "persistent"):
                    emit(mode, page_row(retry(load_page, base_url, mode, bind=bind)))
                    time.sleep(0.5)

                proxy_addr = "%s:%d" % proxy
                http_call(proxy[0], proxy[1], "POST", "/__proxy/purge", bind)
                res = retry(load_page, base_url, "persistent", proxy=proxy_addr, bind=bind)
                emit("proxy_cold", page_row(res, proxy_stats(proxy, bind)))
                time.sleep(0.5)

                http_call(proxy[0], proxy[1], "POST", "/__proxy/reset-stats", bind)
                res = retry(load_page, base_url, "persistent", proxy=proxy_addr, bind=bind)
                emit("proxy_warm", page_row(res, proxy_stats(proxy, bind)))
                time.sleep(0.5)

                http_call(proxy[0], proxy[1], "POST", "/__proxy/expire", bind)
                http_call(proxy[0], proxy[1], "POST", "/__proxy/reset-stats", bind)
                res = retry(load_page, base_url, "persistent", proxy=proxy_addr, bind=bind)
                emit("proxy_revalidate", page_row(res, proxy_stats(proxy, bind)))

                for mode, keep, via in (("lg_proxy_hit", True, proxy_addr),
                                        ("lg_direct_keepalive", True, None),
                                        ("lg_direct_close", False, None)):
                    r = loadgen_run(lg_url, a.concurrency, a.loadgen_seconds, keep, via, bind)
                    emit(mode, {
                        "req_per_s": r["req_per_s"], "requests": r["requests_ok"],
                        "tcp_connections": r["tcp_connections"],
                        "latency_mean_ms": r["latency_mean_ms"],
                        "latency_p95_ms": r["latency_p95_ms"], "errors": r["errors"],
                    })
                    time.sleep(1.0)

    print("\nDone. Raw results: %s" % os.path.abspath(a.out))
    print("Turn Clumsy OFF, then run:  python experiments/analyze.py")


if __name__ == "__main__":
    main()
