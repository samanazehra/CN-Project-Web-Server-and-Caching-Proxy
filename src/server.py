"""
server.py - HTTP/1.1 origin web server written directly on TCP sockets.

Features
  * GET, HEAD and POST
  * Status codes 200, 301, 304, 404 (+ 400/405/411/431/501/505 for errors)
  * Content-Length on every response, Content-Type from the file extension
  * Validators: ETag + Last-Modified, conditional GET with
    If-None-Match / If-Modified-Since -> 304 Not Modified
  * Persistent connections (HTTP/1.1 keep-alive, HTTP/1.0 "Connection:
    keep-alive"), idle timeout and max-requests-per-connection
  * Fixed-size worker thread pool fed by the accept loop
  * /__stats (GET) and /__stats/reset (POST) for the experiments

Run (Laptop B / origin subnet):
    python src/server.py --host 192.168.30.10 --port 8080
"""

import argparse
import html
import json
import mimetypes
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from http_common import (  # noqa: E402
    ConnectionClosed, Headers, HTTPError, SockReader, build_response,
    http_date, keep_alive_wanted, parse_http_date, parse_request_head,
    read_request_body,
)

SERVER_NAME = "P20-SocketServer/1.0"

# Permanent redirects demonstrated in the POC (old URL -> new URL).
REDIRECTS = {
    "/old": "/index.html",
    "/old-index.html": "/index.html",
    "/home": "/",
}

mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/javascript", ".js")
mimetypes.add_type("image/svg+xml", ".svg")


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with getattr(self, "lock", threading.Lock()):
            self.started = time.time()
            self.connections = 0
            self.requests = 0
            self.bytes_sent = 0
            self.by_status = {}
            self.by_method = {}

    def conn(self):
        with self.lock:
            self.connections += 1
            return self.connections

    def record(self, method, status, nbytes):
        with self.lock:
            self.requests += 1
            self.bytes_sent += nbytes
            self.by_status[str(status)] = self.by_status.get(str(status), 0) + 1
            self.by_method[method] = self.by_method.get(method, 0) + 1

    def snapshot(self):
        with self.lock:
            return {
                "uptime_s": round(time.time() - self.started, 3),
                "tcp_connections": self.connections,
                "requests": self.requests,
                "bytes_sent": self.bytes_sent,
                "by_status": dict(self.by_status),
                "by_method": dict(self.by_method),
            }


class ThreadPool:
    """A fixed set of worker threads pulling jobs from a FIFO queue.

    The accept loop never blocks on slow clients: it only enqueues the new
    socket, and one of the N workers serves that connection until it closes.
    """

    def __init__(self, workers, handler):
        self.jobs = queue.Queue()
        self.handler = handler
        self.threads = []
        for i in range(workers):
            t = threading.Thread(target=self._run, name="worker-%d" % i, daemon=True)
            t.start()
            self.threads.append(t)

    def submit(self, *args):
        self.jobs.put(args)

    def _run(self):
        while True:
            args = self.jobs.get()
            try:
                self.handler(*args)
            except Exception as exc:  # never let one client kill a worker
                log("worker error: %r" % (exc,))
            finally:
                self.jobs.task_done()


_log_queue = queue.Queue()


def _log_writer():
    while True:
        line = _log_queue.get()
        try:
            print(line, flush=True)
        except Exception:
            pass


threading.Thread(target=_log_writer, name="log-writer", daemon=True).start()


def log(msg):
    """Queue a log line for a background thread to print.

    Request-handling threads never write to the console themselves: if the
    Windows console is paused (e.g. someone clicked in it and it is in
    "Select" mode), printing blocks, and a worker stuck there would stop
    serving its keep-alive connection.
    """
    _log_queue.put("%s %s" % (time.strftime("%H:%M:%S"), msg))


class OriginServer:
    def __init__(self, args):
        self.args = args
        self.root = os.path.abspath(args.root)
        self.stats = Stats()
        self.quiet = args.quiet

    # ------------------------------------------------------------ helpers
    def base_headers(self, keep_alive, served):
        h = Headers()
        h.add("Date", http_date())
        h.add("Server", SERVER_NAME)
        if keep_alive:
            h.add("Connection", "keep-alive")
            h.add("Keep-Alive", "timeout=%d, max=%d" % (
                self.args.keepalive_timeout, self.args.max_requests - served))
        else:
            h.add("Connection", "close")
        return h

    def page(self, title, body_html):
        return ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>{0}</title>"
                "</head><body><h1>{0}</h1>{1}<hr><small>{2}</small></body></html>"
                ).format(html.escape(title), body_html, SERVER_NAME).encode("utf-8")

    def resolve(self, path):
        """Map a URL path to a file under root, refusing '..' escapes."""
        rel = urllib.parse.unquote(path).lstrip("/")
        full = os.path.abspath(os.path.join(self.root, rel))
        if full != self.root and not full.startswith(self.root + os.sep):
            return None
        return full

    @staticmethod
    def etag_for(st):
        return '"%x-%x"' % (st.st_size, int(st.st_mtime_ns // 1000))

    # ------------------------------------------------------------ routing
    def respond(self, method, target, version, headers, body):
        """Return (status, Headers, body_bytes)."""
        path = target.split("?", 1)[0]
        h = Headers()

        if not path.startswith("/"):
            return 400, h, self.page("400 Bad Request", "<p>Bad request target.</p>")

        if path == "/__stats" and method in ("GET", "HEAD"):
            h.add("Content-Type", "application/json")
            h.add("Cache-Control", "no-store")
            return 200, h, json.dumps(self.stats.snapshot(), indent=1).encode()
        if path == "/__stats/reset" and method == "POST":
            self.stats.reset()
            h.add("Content-Type", "application/json")
            h.add("Cache-Control", "no-store")
            return 200, h, b'{"reset": true}'

        if method == "POST":
            if path not in ("/submit", "/echo"):
                h.add("Allow", "GET, HEAD")
                return 405, h, self.page("405 Method Not Allowed",
                                         "<p>POST is accepted only at /submit.</p>")
            if headers.get("Content-Length") is None and \
                    headers.get("Transfer-Encoding") is None:
                return 411, h, self.page("411 Length Required", "")
            fields = urllib.parse.parse_qs(body.decode("utf-8", "replace"))
            rows = "".join("<li><b>%s</b> = %s</li>" % (
                html.escape(k), html.escape(", ".join(v))) for k, v in fields.items())
            h.add("Content-Type", "text/html; charset=utf-8")
            h.add("Cache-Control", "no-store")
            return 200, h, self.page(
                "POST received",
                "<p>Received %d body bytes (Content-Type: %s).</p><ul>%s</ul>" % (
                    len(body), html.escape(headers.get("Content-Type", "-")), rows))

        if method not in ("GET", "HEAD"):
            h.add("Allow", "GET, HEAD, POST")
            return 501, h, self.page("501 Not Implemented",
                                     "<p>Method %s is not supported.</p>" % html.escape(method))

        if path in REDIRECTS:
            h.add("Location", REDIRECTS[path])
            h.add("Content-Type", "text/html; charset=utf-8")
            return 301, h, self.page("301 Moved Permanently",
                                     "<p>Moved to <a href='%s'>%s</a>.</p>" % (
                                         REDIRECTS[path], REDIRECTS[path]))

        full = self.resolve(path)
        if full and os.path.isdir(full):
            if not path.endswith("/"):
                h.add("Location", path + "/")
                h.add("Content-Type", "text/html; charset=utf-8")
                return 301, h, self.page("301 Moved Permanently",
                                         "<p>Moved to %s/</p>" % html.escape(path))
            full = os.path.join(full, "index.html")
        if not full or not os.path.isfile(full):
            h.add("Content-Type", "text/html; charset=utf-8")
            return 404, h, self.page("404 Not Found",
                                     "<p>%s was not found on this server.</p>" % html.escape(path))

        st = os.stat(full)
        etag = self.etag_for(st)
        mtime = int(st.st_mtime)
        h.add("ETag", etag)
        h.add("Last-Modified", http_date(mtime))
        h.add("Cache-Control", "max-age=%d" % self.args.max_age)

        # Conditional GET. If-None-Match wins over If-Modified-Since (RFC 9110 13.2.2).
        inm = headers.get("If-None-Match")
        if inm is not None:
            tags = [t.strip() for t in inm.split(",")]
            if "*" in tags or etag in tags or ("W/" + etag) in tags:
                return 304, h, b""
        else:
            ims = parse_http_date(headers.get("If-Modified-Since"))
            if ims is not None and mtime <= ims:
                return 304, h, b""

        ctype = mimetypes.guess_type(full)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        h.add("Content-Type", ctype)
        with open(full, "rb") as f:
            data = f.read()
        return 200, h, data

    # ------------------------------------------------------------ per connection
    def handle_connection(self, conn, addr):
        conn_id = self.stats.conn()
        conn.settimeout(self.args.keepalive_timeout)
        reader = SockReader(conn)
        served = 0
        try:
            while True:
                try:
                    head = reader.read_head()
                except (ConnectionClosed, socket.timeout, ConnectionError, OSError):
                    break
                method = "-"
                try:
                    method, target, version, headers = parse_request_head(head)
                    if version == "HTTP/1.1" and headers.get("Host") is None:
                        raise HTTPError(400, "HTTP/1.1 requires Host")
                    body = read_request_body(reader, headers)
                    keep = keep_alive_wanted(version, headers)
                    status, h, payload = self.respond(method, target, version, headers, body)
                except HTTPError as err:
                    version, target, keep = "HTTP/1.1", "-", False
                    status, h = err.status, Headers()
                    h.add("Content-Type", "text/html; charset=utf-8")
                    payload = self.page("%d Error" % err.status, "<p>%s</p>" % html.escape(str(err)))

                served += 1
                if served >= self.args.max_requests:
                    keep = False
                full_len = len(payload)
                if status != 304:
                    h.set("Content-Length", full_len)
                if method == "HEAD" or status == 304:
                    payload = b""
                out = Headers(self.base_headers(keep, served).items + h.items)
                resp_version = "HTTP/1.1" if version == "HTTP/1.1" else "HTTP/1.0"
                conn.sendall(build_response(status, out, payload, version=resp_version))
                self.stats.record(method, status, len(payload))
                if not self.quiet:
                    log("conn#%d req#%d %s:%d \"%s %s %s\" %d %dB %s" % (
                        conn_id, served, addr[0], addr[1], method, target, version,
                        status, len(payload), "keep-alive" if keep else "close"))
                if not keep:
                    break
        finally:
            try:
                conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            conn.close()

    def serve_forever(self):
        lsock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if os.name != "nt":  # on Windows SO_REUSEADDR would allow port hijacking
            lsock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        lsock.bind((self.args.host, self.args.port))
        lsock.listen(256)
        lsock.settimeout(1.0)  # so Ctrl+C works on Windows
        pool = ThreadPool(self.args.workers, self.handle_connection)
        log("Origin server listening on http://%s:%d/  root=%s  workers=%d  max-age=%ds" % (
            self.args.host, self.args.port, self.root, self.args.workers, self.args.max_age))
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
    here = os.path.dirname(os.path.abspath(__file__))
    p = argparse.ArgumentParser(description="HTTP/1.1 origin server from raw sockets")
    p.add_argument("--host", default="0.0.0.0", help="IP to listen on (Laptop B: 192.168.30.10)")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--root", default=os.path.join(here, "..", "www"))
    p.add_argument("--workers", type=int, default=32, help="thread-pool size")
    p.add_argument("--keepalive-timeout", type=int, default=15)
    p.add_argument("--max-requests", type=int, default=1000,
                   help="requests allowed per persistent connection")
    p.add_argument("--max-age", type=int, default=60,
                   help="Cache-Control max-age (seconds) sent with files")
    p.add_argument("--quiet", action="store_true", help="no per-request log lines")
    OriginServer(p.parse_args()).serve_forever()


if __name__ == "__main__":
    main()
