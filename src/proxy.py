"""
proxy.py - HTTP/1.1 caching proxy written directly on TCP sockets.

Modes
  * Forward proxy : client sends absolute-form  "GET http://192.168.30.10:8080/x HTTP/1.1"
                    (curl -x, the experiment client, browsers with a proxy set)
  * Reverse proxy : client sends origin-form    "GET /x HTTP/1.1"  -> forwarded to --origin
                    (lets you open http://192.168.20.10:3128/ in a normal browser)

Caching (RFC 9111, simplified)
  * Only GET 200 responses with a known length are stored; LRU by total bytes
  * Freshness from Cache-Control s-maxage / max-age, else Expires, else
    10 % of (Date - Last-Modified), else --default-ttl
  * no-store / private are never cached; no-cache is stored but always revalidated
  * Stale entries are revalidated with a conditional GET
    (If-None-Match: <etag>, If-Modified-Since: <last-modified>):
       304 -> entry refreshed, served from cache       X-Cache: REVALIDATED
       200 -> entry replaced                           X-Cache: MISS
  * Client conditional requests are answered from the cache with 304
  * Every response carries X-Cache (HIT / MISS / REVALIDATED), Age and Via

Upstream connections are pooled and reused (persistent HTTP/1.1 to origin).

Admin (origin-form only):  GET /__proxy/stats   GET|POST /__proxy/purge
                           GET|POST /__proxy/expire  (mark everything stale)

Run (Laptop A / proxy subnet):
    python src/proxy.py --host 192.168.20.10 --port 3128 --source-ip 192.168.20.10 \
                        --origin 192.168.30.10:8080
"""

import argparse
import collections
import json
import os
import socket
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from http_common import (  # noqa: E402
    HOP_BY_HOP, ConnectionClosed, Headers, HTTPError, SockReader,
    build_request, build_response, http_date, keep_alive_wanted,
    open_connection, parse_absolute_url, parse_http_date,
    parse_request_head, parse_response_head, read_request_body,
    read_response_body, split_hostport,
)
from server import ThreadPool, log  # noqa: E402  (same pool implementation)

VIA = "1.1 p20-proxy"


# ======================================================================= cache
class CacheEntry:
    __slots__ = ("status", "reason", "headers", "body", "stored_at", "fresh_for",
                 "etag", "last_modified", "must_revalidate")

    def __init__(self, status, reason, headers, body, fresh_for, must_revalidate):
        self.status = status
        self.reason = reason
        self.headers = headers
        self.body = body
        self.stored_at = time.time()
        self.fresh_for = fresh_for
        self.etag = headers.get("ETag")
        self.last_modified = headers.get("Last-Modified")
        self.must_revalidate = must_revalidate

    def age(self):
        return max(0, int(time.time() - self.stored_at))

    def is_fresh(self):
        return not self.must_revalidate and (time.time() - self.stored_at) < self.fresh_for

    def size(self):
        return len(self.body) + 512


def cache_directives(headers):
    out = {}
    for part in headers.get("Cache-Control", "").split(","):
        part = part.strip().lower()
        if not part:
            continue
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip().strip('"')
        else:
            out[part] = True
    return out


def freshness_lifetime(headers, default_ttl):
    cc = cache_directives(headers)
    for key in ("s-maxage", "max-age"):
        if key in cc:
            try:
                return max(0, int(cc[key]))
            except ValueError:
                pass
    date = parse_http_date(headers.get("Date")) or time.time()
    expires = parse_http_date(headers.get("Expires"))
    if expires is not None:
        return max(0, expires - date)
    lm = parse_http_date(headers.get("Last-Modified"))
    if lm is not None:
        return max(0, (date - lm) * 0.1)  # heuristic freshness
    return default_ttl


class Cache:
    def __init__(self, capacity_bytes):
        self.capacity = capacity_bytes
        self.used = 0
        self.entries = collections.OrderedDict()
        self.lock = threading.Lock()

    def get(self, key):
        with self.lock:
            entry = self.entries.get(key)
            if entry is not None:
                self.entries.move_to_end(key)
            return entry

    def put(self, key, entry):
        with self.lock:
            old = self.entries.pop(key, None)
            if old is not None:
                self.used -= old.size()
            if entry.size() > self.capacity:
                return
            self.entries[key] = entry
            self.used += entry.size()
            while self.used > self.capacity and self.entries:
                _, evicted = self.entries.popitem(last=False)
                self.used -= evicted.size()

    def drop(self, key):
        with self.lock:
            old = self.entries.pop(key, None)
            if old is not None:
                self.used -= old.size()

    def purge(self):
        with self.lock:
            n = len(self.entries)
            self.entries.clear()
            self.used = 0
            return n

    def expire_all(self):
        with self.lock:
            for e in self.entries.values():
                e.fresh_for = 0
            return len(self.entries)


# ============================================================ upstream pool
class UpstreamPool:
    """Keeps idle persistent connections to each origin for reuse."""

    def __init__(self, source_ip, timeout):
        self.source_ip = source_ip
        self.timeout = timeout
        self.idle = collections.defaultdict(list)
        self.lock = threading.Lock()
        self.opened = 0

    def acquire(self, host, port):
        with self.lock:
            while self.idle[(host, port)]:
                sock, reader = self.idle[(host, port)].pop()
                return sock, reader, True
        sock = open_connection(host, port, self.source_ip, self.timeout)
        with self.lock:
            self.opened += 1
        return sock, SockReader(sock), False

    def release(self, host, port, sock, reader, reusable):
        if reusable and not reader.buf:
            with self.lock:
                self.idle[(host, port)].append((sock, reader))
        else:
            sock.close()

    def close_all(self):
        with self.lock:
            n = sum(len(v) for v in self.idle.values())
            for conns in self.idle.values():
                for sock, _ in conns:
                    sock.close()
            self.idle.clear()
            return n


# =================================================================== proxy
class Stats:
    FIELDS = ("client_connections", "requests", "hits", "misses", "revalidated",
              "not_cacheable", "client_304", "upstream_requests",
              "upstream_bytes", "bytes_to_clients", "bytes_saved_hits",
              "bytes_saved_304", "errors")

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        self.values = dict.fromkeys(self.FIELDS, 0)
        self.started = time.time()

    def inc(self, field, n=1):
        with self.lock:
            self.values[field] += n

    def snapshot(self, cache, pool):
        with self.lock:
            v = dict(self.values)
        lookups = v["hits"] + v["misses"] + v["revalidated"]
        v["hit_ratio"] = round(v["hits"] / lookups, 4) if lookups else 0.0
        v["hit_or_validated_ratio"] = round(
            (v["hits"] + v["revalidated"]) / lookups, 4) if lookups else 0.0
        v["cache_entries"] = len(cache.entries)
        v["cache_bytes"] = cache.used
        v["upstream_tcp_connections_opened"] = pool.opened
        v["uptime_s"] = round(time.time() - self.started, 3)
        return v


class CachingProxy:
    def __init__(self, args):
        self.args = args
        self.origin = split_hostport(args.origin, 80) if args.origin else None
        self.cache = Cache(args.cache_mb * 1024 * 1024)
        self.pool = UpstreamPool(args.source_ip, args.upstream_timeout)
        self.stats = Stats()
        self.conn_counter = 0
        self.conn_lock = threading.Lock()

    # ------------------------------------------------------------ upstream
    def forward(self, method, host, port, path, headers, body):
        """Send one request upstream over a pooled persistent connection.

        Returns (status, reason, resp_headers, resp_body).
        """
        out = Headers([(k, v) for k, v in headers if k.lower() not in HOP_BY_HOP])
        out.set("Host", host if port == 80 else "%s:%d" % (host, port))
        out.set("Connection", "keep-alive")
        out.remove("Via")
        out.add("Via", VIA)
        if body:
            out.set("Content-Length", len(body))
        raw = build_request(method, path, out, body)

        for attempt in (1, 2):
            sock, reader, reused = self.pool.acquire(host, port)
            try:
                sock.sendall(raw)
                head = reader.read_head()
                version, status, reason, rh = parse_response_head(head)
                rbody = read_response_body(reader, method, status, rh)
            except (ConnectionClosed, ConnectionError, HTTPError, OSError) as exc:
                sock.close()
                # A pooled connection may have been closed by the origin's
                # idle timeout; retry once on a fresh connection.
                if reused and attempt == 1:
                    continue
                if isinstance(exc, socket.timeout):
                    raise HTTPError(504, "origin timed out")
                raise HTTPError(502, "origin error: %s" % exc)
            self.stats.inc("upstream_requests")
            self.stats.inc("upstream_bytes", len(rbody))
            reusable = keep_alive_wanted(version, rh) and \
                (rh.get("Content-Length") is not None or
                 rh.get("Transfer-Encoding", "").lower() == "chunked" or
                 method == "HEAD" or status in (204, 304))
            self.pool.release(host, port, sock, reader, reusable)
            return status, reason, rh, rbody
        raise HTTPError(502, "origin unreachable")

    # ------------------------------------------------------------ caching logic
    @staticmethod
    def client_validator_matches(req_headers, entry):
        inm = req_headers.get("If-None-Match")
        if inm is not None:
            tags = [t.strip() for t in inm.split(",")]
            return "*" in tags or (entry.etag is not None and entry.etag in tags)
        ims = parse_http_date(req_headers.get("If-Modified-Since"))
        lm = parse_http_date(entry.last_modified)
        return ims is not None and lm is not None and lm <= ims

    def store(self, key, status, reason, rh, rbody):
        cc = cache_directives(rh)
        if status != 200 or "no-store" in cc or "private" in cc:
            self.stats.inc("not_cacheable")
            return None
        if rh.get("Content-Length") is None and rh.get("Transfer-Encoding") is None:
            self.stats.inc("not_cacheable")
            return None
        stored = Headers([(k, v) for k, v in rh if k.lower() not in HOP_BY_HOP])
        entry = CacheEntry(status, reason, stored, rbody,
                           freshness_lifetime(rh, self.args.default_ttl),
                           must_revalidate="no-cache" in cc)
        self.cache.put(key, entry)
        return entry

    def from_entry(self, entry, req_method, req_headers, label):
        h = entry.headers.copy()
        h.set("Age", entry.age())
        h.set("X-Cache", label)
        if self.client_validator_matches(req_headers, entry):
            self.stats.inc("client_304")
            for name in ("Content-Length", "Content-Type"):
                h.remove(name)
            return 304, "Not Modified", h, b""
        h.set("Content-Length", len(entry.body))
        return 200, entry.reason or "OK", h, (b"" if req_method == "HEAD" else entry.body)

    def handle_get_head(self, method, host, port, path, headers):
        key = "http://%s:%d%s" % (host, port, path)
        entry = self.cache.get(key)

        if entry is not None and entry.is_fresh():
            self.stats.inc("hits")
            self.stats.inc("bytes_saved_hits", len(entry.body))
            return self.from_entry(entry, method, headers, "HIT")

        # Strip client validators: the proxy validates with its own copy.
        upstream_headers = headers.copy()
        for name in ("If-None-Match", "If-Modified-Since", "If-Match",
                     "If-Unmodified-Since", "If-Range"):
            upstream_headers.remove(name)

        if entry is not None:
            if entry.etag:
                upstream_headers.set("If-None-Match", entry.etag)
            if entry.last_modified:
                upstream_headers.set("If-Modified-Since", entry.last_modified)
            status, reason, rh, rbody = self.forward("GET", host, port, path,
                                                     upstream_headers, b"")
            if status == 304:
                # Merge updated validators / freshness and keep the stored body.
                for name, value in rh:
                    if name.lower() in ("cache-control", "expires", "date",
                                        "etag", "last-modified"):
                        entry.headers.set(name, value)
                entry.stored_at = time.time()
                entry.fresh_for = freshness_lifetime(entry.headers, self.args.default_ttl)
                entry.etag = entry.headers.get("ETag")
                entry.last_modified = entry.headers.get("Last-Modified")
                self.stats.inc("revalidated")
                self.stats.inc("bytes_saved_304", len(entry.body))
                return self.from_entry(entry, method, headers, "REVALIDATED")
            self.stats.inc("misses")
            new_entry = self.store(key, status, reason, rh, rbody)
            if new_entry is None:
                self.cache.drop(key)
                return self.passthrough(status, reason, rh, rbody, method, "MISS")
            return self.from_entry(new_entry, method, headers, "MISS")

        # Plain miss: fetch the full object with GET (even for HEAD) to fill the cache.
        status, reason, rh, rbody = self.forward("GET", host, port, path,
                                                 upstream_headers, b"")
        self.stats.inc("misses")
        new_entry = self.store(key, status, reason, rh, rbody)
        if new_entry is None:
            return self.passthrough(status, reason, rh, rbody, method, "MISS")
        return self.from_entry(new_entry, method, headers, "MISS")

    @staticmethod
    def passthrough(status, reason, rh, rbody, method, label):
        h = Headers([(k, v) for k, v in rh if k.lower() not in HOP_BY_HOP])
        h.set("X-Cache", label)
        if status not in (304,) and not (100 <= status < 200) and status != 204:
            h.set("Content-Length", len(rbody))
        return status, reason, h, (b"" if method == "HEAD" else rbody)

    # ------------------------------------------------------------ admin
    def admin(self, path):
        h = Headers()
        h.add("Content-Type", "application/json")
        h.add("Cache-Control", "no-store")
        if path == "/__proxy/stats":
            data = self.stats.snapshot(self.cache, self.pool)
        elif path == "/__proxy/purge":
            data = {"purged_entries": self.cache.purge(),
                    "closed_idle_upstream": self.pool.close_all()}
            self.stats.reset()
            self.pool.opened = 0
        elif path == "/__proxy/expire":
            data = {"expired_entries": self.cache.expire_all()}
        elif path == "/__proxy/reset-stats":
            self.stats.reset()
            self.pool.opened = 0
            data = {"reset": True}
        else:
            return 404, "Not Found", h, b'{"error": "unknown admin path"}'
        body = json.dumps(data, indent=1).encode()
        h.add("Content-Length", len(body))
        return 200, "OK", h, body

    # ------------------------------------------------------------ dispatch
    def dispatch(self, method, target, headers, body):
        if target.startswith("/__proxy/"):
            return self.admin(target.split("?", 1)[0])
        if target.lower().startswith("http://"):
            host, port, path = parse_absolute_url(target)
        elif target.startswith("/") and self.origin:
            (host, port), path = self.origin, target
        elif method == "CONNECT":
            raise HTTPError(501, "CONNECT (HTTPS tunnelling) is not supported")
        else:
            raise HTTPError(400, "unsupported request target")

        if method in ("GET", "HEAD"):
            return self.handle_get_head(method, host, port, path, headers)

        # Unsafe methods are forwarded and invalidate any cached copy.
        self.cache.drop("http://%s:%d%s" % (host, port, path))
        self.stats.inc("not_cacheable")
        status, reason, rh, rbody = self.forward(method, host, port, path, headers, body)
        return self.passthrough(status, reason, rh, rbody, method, "MISS")

    def handle_connection(self, conn, addr):
        with self.conn_lock:
            self.conn_counter += 1
            conn_id = self.conn_counter
        self.stats.inc("client_connections")
        conn.settimeout(self.args.keepalive_timeout)
        reader = SockReader(conn)
        try:
            while True:
                try:
                    head = reader.read_head()
                except (ConnectionClosed, socket.timeout, ConnectionError, OSError):
                    break
                t0 = time.perf_counter()
                method, target, version = "-", "-", "HTTP/1.1"
                try:
                    method, target, version, headers = parse_request_head(head)
                    body = read_request_body(reader, headers)
                    keep = keep_alive_wanted(version, headers) and \
                        not headers.has_token("Proxy-Connection", "close")
                    self.stats.inc("requests")
                    status, reason, h, payload = self.dispatch(method, target, headers, body)
                except HTTPError as err:
                    self.stats.inc("errors")
                    keep = err.status < 500 and method != "-"
                    status, reason, h = err.status, None, Headers()
                    payload = ("<h1>%d</h1><p>%s</p>" % (err.status, err)).encode()
                    h.add("Content-Type", "text/html")
                    h.add("Content-Length", len(payload))
                    h.add("X-Cache", "ERROR")
                h.remove("Date")
                h.items.insert(0, ("Date", http_date()))
                h.add("Via", VIA)
                h.set("Connection", "keep-alive" if keep else "close")
                resp_version = "HTTP/1.1" if version == "HTTP/1.1" else "HTTP/1.0"
                conn.sendall(build_response(status, h, payload, version=resp_version,
                                            reason=reason))
                self.stats.inc("bytes_to_clients", len(payload))
                if not self.args.quiet:
                    log("c#%d %s \"%s %s\" %d %s %dB %.1fms" % (
                        conn_id, addr[0], method, target, status,
                        h.get("X-Cache", "-"), len(payload),
                        (time.perf_counter() - t0) * 1000))
                if not keep:
                    break
        finally:
            conn.close()

    def serve_forever(self):
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":  # on Windows SO_REUSEADDR would allow port hijacking
            lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind((self.args.host, self.args.port))
        lsock.listen(256)
        lsock.settimeout(1.0)
        pool = ThreadPool(self.args.workers, self.handle_connection)
        log("Caching proxy on %s:%d  origin=%s  upstream-source-ip=%s  cache=%dMB" % (
            self.args.host, self.args.port, self.args.origin or "(forward only)",
            self.args.source_ip or "auto", self.args.cache_mb))
        try:
            while True:
                try:
                    conn, addr = lsock.accept()
                except socket.timeout:
                    continue
                conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                pool.submit(conn, addr)
        except KeyboardInterrupt:
            log("shutting down")
        finally:
            lsock.close()


def main():
    p = argparse.ArgumentParser(description="HTTP/1.1 caching proxy from raw sockets")
    p.add_argument("--host", default="0.0.0.0", help="listen IP (Laptop A: 192.168.20.10)")
    p.add_argument("--port", type=int, default=3128)
    p.add_argument("--origin", default=None,
                   help="host:port used for origin-form (reverse proxy) requests, "
                        "e.g. 192.168.30.10:8080")
    p.add_argument("--source-ip", default=None,
                   help="local IP to use for upstream connections (192.168.20.10)")
    p.add_argument("--workers", type=int, default=32)
    p.add_argument("--cache-mb", type=int, default=64)
    p.add_argument("--default-ttl", type=int, default=60)
    p.add_argument("--keepalive-timeout", type=int, default=15)
    p.add_argument("--upstream-timeout", type=float, default=30.0)
    p.add_argument("--quiet", action="store_true")
    CachingProxy(p.parse_args()).serve_forever()


if __name__ == "__main__":
    main()
