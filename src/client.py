"""
client.py - page-load measurement client (raw sockets, no http libraries).

Downloads a base HTML page and every embedded object it references, the way a
browser would, and reports the page load time (PLT) and how many TCP
connections were needed.

Modes
  nonpersistent : HTTP/1.0, one new TCP connection per object, serial
                  (textbook: ~2 RTT per object)
  parallel      : HTTP/1.0, non-persistent, N connections in parallel
  persistent    : HTTP/1.1 keep-alive, ONE TCP connection, requests sent
                  back-to-back without pipelining (textbook: ~1 RTT per object)

Examples (Laptop A):
  python src/client.py --url http://192.168.30.10:8080/ --mode persistent --bind 192.168.10.10
  python src/client.py --url http://192.168.30.10:8080/ --mode nonpersistent --bind 192.168.10.10
  python src/client.py --url http://192.168.30.10:8080/ --mode persistent \
         --proxy 192.168.20.10:3128 --bind 192.168.10.10
"""

import argparse
import json
import os
import queue
import re
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from http_common import (  # noqa: E402
    Headers, SockReader, build_request, keep_alive_wanted, open_connection,
    parse_absolute_url, parse_response_head, read_response_body, split_hostport,
)

# Embedded objects only: <img src>, <script src>, <link href> (not <a href> links).
OBJ_RE = re.compile(r'<(?:img|script|link)\b[^>]*?\b(?:src|href)\s*=\s*"([^"#]+)"', re.I)
SKIP_EXT = (".html", ".htm", "/")


def extract_objects(html_bytes):
    seen, out = set(), []
    for ref in OBJ_RE.findall(html_bytes.decode("utf-8", "replace")):
        if ref.startswith(("http:", "https:", "mailto:", "//")) or ref.endswith(SKIP_EXT):
            continue
        path = ref if ref.startswith("/") else "/" + ref
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


class Fetcher:
    """Opens connections (directly or via the proxy) and does GETs."""

    def __init__(self, url, proxy=None, bind=None, timeout=60.0):
        self.host, self.port, self.base_path = parse_absolute_url(url)
        self.proxy = split_hostport(proxy, 3128) if proxy else None
        self.bind = bind
        self.timeout = timeout
        self.lock = threading.Lock()
        self.connections = 0
        self.requests = 0
        self.body_bytes = 0
        self.connect_ms = []
        self.status_counts = {}
        self.xcache = {}

    def connect(self):
        host, port = self.proxy if self.proxy else (self.host, self.port)
        t0 = time.perf_counter()
        sock = open_connection(host, port, self.bind, self.timeout)
        with self.lock:
            self.connect_ms.append((time.perf_counter() - t0) * 1000)
            self.connections += 1
        return sock, SockReader(sock)

    def target(self, path):
        if self.proxy:  # absolute-form request-target for a forward proxy
            return "http://%s:%d%s" % (self.host, self.port, path)
        return path

    def get(self, sock, reader, path, version):
        h = Headers()
        h.add("Host", "%s:%d" % (self.host, self.port))
        h.add("User-Agent", "P20-client/1.0")
        h.add("Accept", "*/*")
        h.add("Connection", "keep-alive" if version == "HTTP/1.1" else "close")
        sock.sendall(build_request("GET", self.target(path), h, version=version))
        rversion, status, _, rh = parse_response_head(reader.read_head())
        body = read_response_body(reader, "GET", status, rh)
        with self.lock:
            self.requests += 1
            self.body_bytes += len(body)
            self.status_counts[status] = self.status_counts.get(status, 0) + 1
            xc = rh.get("X-Cache")
            if xc:
                self.xcache[xc] = self.xcache.get(xc, 0) + 1
        return status, body, keep_alive_wanted(rversion, rh)

    def get_once(self, path):
        """Non-persistent fetch: new connection, HTTP/1.0, close."""
        sock, reader = self.connect()
        try:
            return self.get(sock, reader, path, "HTTP/1.0")
        finally:
            sock.close()


def load_page(url, mode, proxy=None, bind=None, parallel=6):
    f = Fetcher(url, proxy, bind)
    t0 = time.perf_counter()

    if mode == "persistent":
        sock, reader = f.connect()
        status, base, alive = f.get(sock, reader, f.base_path, "HTTP/1.1")
        objects = extract_objects(base) if status == 200 else []
        for path in objects:
            if not alive:  # server closed: open a new connection
                sock.close()
                sock, reader = f.connect()
            _, _, alive = f.get(sock, reader, path, "HTTP/1.1")
        sock.close()

    elif mode == "nonpersistent":
        status, base, _ = f.get_once(f.base_path)
        objects = extract_objects(base) if status == 200 else []
        for path in objects:
            f.get_once(path)

    elif mode == "parallel":
        status, base, _ = f.get_once(f.base_path)
        objects = extract_objects(base) if status == 200 else []
        jobs = queue.Queue()
        for path in objects:
            jobs.put(path)
        errors = []

        def worker():
            while True:
                try:
                    path = jobs.get_nowait()
                except queue.Empty:
                    return
                try:
                    f.get_once(path)
                except Exception as exc:
                    errors.append(exc)
        threads = [threading.Thread(target=worker) for _ in range(parallel)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors:
            raise errors[0]
    else:
        raise ValueError("unknown mode " + mode)

    plt_ms = (time.perf_counter() - t0) * 1000
    cm = sorted(f.connect_ms)
    return {
        "mode": mode,
        "via_proxy": bool(proxy),
        "plt_ms": round(plt_ms, 2),
        "objects": len(objects),
        "requests": f.requests,
        "tcp_connections": f.connections,
        "body_bytes": f.body_bytes,
        "connect_ms_median": round(cm[len(cm) // 2], 3) if cm else None,
        "status_counts": f.status_counts,
        "x_cache": f.xcache,
    }


def main():
    p = argparse.ArgumentParser(description="Page-load-time client from raw sockets")
    p.add_argument("--url", required=True, help="e.g. http://192.168.30.10:8080/")
    p.add_argument("--mode", choices=["nonpersistent", "persistent", "parallel"],
                   default="persistent")
    p.add_argument("--proxy", default=None, help="host:port of the caching proxy")
    p.add_argument("--bind", default=None, help="source IP (client subnet 192.168.10.10)")
    p.add_argument("--parallel", type=int, default=6)
    p.add_argument("--json", action="store_true", help="print JSON only")
    a = p.parse_args()
    r = load_page(a.url, a.mode, a.proxy, a.bind, a.parallel)
    if a.json:
        print(json.dumps(r))
        return
    print("mode            : %s%s" % (r["mode"], " (via proxy %s)" % a.proxy if a.proxy else ""))
    print("page load time  : %.1f ms" % r["plt_ms"])
    print("objects         : %d embedded + 1 base page" % r["objects"])
    print("HTTP requests   : %d" % r["requests"])
    print("TCP connections : %d" % r["tcp_connections"])
    print("body bytes      : %d" % r["body_bytes"])
    print("connect (1 RTT) : %s ms (median)" % r["connect_ms_median"])
    print("status codes    : %s" % r["status_counts"])
    if r["x_cache"]:
        print("X-Cache         : %s" % r["x_cache"])


if __name__ == "__main__":
    main()
