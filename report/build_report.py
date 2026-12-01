"""
build_report.py - builds the 5-page Technical Report (HTML -> PDF with Microsoft Edge).

    python report/build_report.py              (after experiments/analyze.py)
    python report/build_report.py --results <dir> --out <file.pdf>

Inputs : results/summary.json, results/charts/*.png, docs/topology.svg,
         screenshots/*.png (optional, the first two are embedded as figures)
Output : Technical_Report.pdf in the repository root (+ report/Technical_Report.html)
"""

import argparse
import base64
import glob
import html
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]
MODES = ["nonpersistent", "parallel", "persistent", "proxy_cold", "proxy_warm", "proxy_revalidate"]
LABELS = {
    "nonpersistent": "HTTP/1.0 non-persistent (serial)",
    "parallel": "HTTP/1.0 non-persistent, 6 parallel",
    "persistent": "HTTP/1.1 persistent",
    "proxy_cold": "Proxy, cold cache (MISS)",
    "proxy_warm": "Proxy, warm cache (HIT)",
    "proxy_revalidate": "Proxy, stale cache (304)",
    "lg_direct_close": "Direct, new TCP conn. per request",
    "lg_direct_keepalive": "Direct, keep-alive",
    "lg_proxy_hit": "Proxy cache hit, keep-alive",
}
MODEL = {
    "nonpersistent": "2R(N+1) = 42R", "parallel": "2R + &lceil;N/6&rceil;&middot;2R = 10R",
    "persistent": "R + R(N+1) = 22R", "proxy_cold": "&asymp; 22R (upstream)",
    "proxy_warm": "&asymp; 0 (no WAN RTT)", "proxy_revalidate": "&asymp; 21R, no bodies",
}


def data_uri(path, mime):
    with open(path, "rb") as f:
        return "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode())


def get(summary, cond, mode, metric, field="mean"):
    e = summary.get("%d|%s" % (cond, mode), {}).get(metric)
    if e is None:
        return None
    return e[field] if isinstance(e, dict) else e


def pm(summary, cond, mode, metric, digits=0):
    m = get(summary, cond, mode, metric)
    if m is None:
        return "-"
    s = get(summary, cond, mode, metric, "std")
    return "%.*f&plusmn;%.*f" % (digits, m, digits, s)


def rng(summary, cond, mode, metric, digits=0):
    lo = get(summary, cond, mode, metric, "min")
    hi = get(summary, cond, mode, metric, "max")
    return "-" if lo is None else "%.*f&ndash;%.*f" % (digits, lo, digits, hi)


def findings(conds, s):
    out = []
    lo, hi = conds[0], conds[-1]
    red = []
    for c in conds:
        np_, p_ = get(s, c, "nonpersistent", "plt_ms"), get(s, c, "persistent", "plt_ms")
        if np_ and p_:
            red.append((c, 100 * (np_ - p_) / np_))
    if red:
        out.append("Persistent HTTP/1.1 reduced page load time by %s compared with serial "
                   "non-persistent HTTP/1.0, while opening 1 instead of 21 TCP connections. "
                   "The saving is one handshake RTT per object, so it grows with RTT." %
                   ", ".join("%.0f%% at +%d ms" % (r, c) for c, r in red))
    np_hi, model_hi = get(s, hi, "nonpersistent", "plt_ms"), get(s, hi, "nonpersistent", "theory_plt_ms")
    p_hi, pmodel_hi = get(s, hi, "persistent", "plt_ms"), get(s, hi, "persistent", "theory_plt_ms")
    if np_hi and model_hi and p_hi and pmodel_hi:
        out.append("At +%d ms the measurements are %.2f&times; (non-persistent) and %.2f&times; "
                   "(persistent) the RTT-only textbook model; the remainder is transmission, "
                   "server processing and Wi-Fi jitter, which matter relatively more at low RTT." %
                   (hi, np_hi / model_hi, p_hi / pmodel_hi))
    par, per = get(s, hi, "parallel", "plt_ms"), get(s, hi, "persistent", "plt_ms")
    if par and per:
        out.append("Six parallel non-persistent connections (%.0f ms) %s a single persistent "
                   "connection without pipelining (%.0f ms) at +%d ms, matching the 10R vs 22R models: "
                   "parallelism hides handshakes but costs 21 connections of server state." %
                   (par, "beat" if par < per else "did not beat", per, hi))
    w, d = get(s, hi, "proxy_warm", "plt_ms"), get(s, hi, "persistent", "plt_ms")
    if w and d:
        out.append("A warm proxy cache served the whole page in %.0f ms at +%d ms versus %.0f ms "
                   "direct (%.0f&times; faster) with zero requests reaching the origin (hit ratio "
                   "%.2f), because the proxy sits on the client side of the impaired WAN link." %
                   (w, hi, d, d / w, get(s, hi, "proxy_warm", "hit_ratio") or 0))
    rv, rb = get(s, hi, "proxy_revalidate", "plt_ms"), get(s, hi, "proxy_revalidate", "bytes_saved")
    cb = get(s, hi, "proxy_cold", "origin_bytes")
    if rv and rb is not None and cb:
        out.append("Revalidating a stale cache with conditional GETs still costs one RTT per object "
                   "(%.0f ms), but every reply was a body-less 304, saving %.0f KB (%.0f%%) of origin "
                   "transfer per page; its benefit is bandwidth, not latency." %
                   (rv, rb / 1024, 100 * rb / cb))
    ka, cl = get(s, hi, "lg_direct_keepalive", "req_per_s"), get(s, hi, "lg_direct_close", "req_per_s")
    ph = get(s, hi, "lg_proxy_hit", "req_per_s")
    if ka and cl:
        out.append("With 8 closed-loop clients, keep-alive sustained %.1f req/s versus %.1f req/s "
                   "with a new connection per request at +%d ms (%.1f&times;)%s." %
                   (ka, cl, hi, ka / cl,
                    "; proxy hits reached %.0f req/s with no origin load" % ph if ph else ""))
    return out


def plt_table(conds, s):
    head = "".join("<th colspan='2'>+%d ms (RTT %s ms)</th>" % (
        c, pm(s, c, "persistent", "measured_rtt_ms", 1)) for c in conds)
    sub = "".join("<th>mean&plusmn;SD</th><th>range</th>" for _ in conds)
    rows = []
    for m in MODES:
        cells = "".join("<td>%s</td><td>%s</td>" % (pm(s, c, m, "plt_ms"), rng(s, c, m, "plt_ms"))
                        for c in conds)
        conns = get(s, conds[0], m, "tcp_connections")
        org = get(s, conds[0], m, "origin_requests")
        rows.append("<tr><td class='l'>%s</td><td>%s</td>%s<td>%s</td><td>%s</td></tr>" % (
            LABELS[m], MODEL[m], cells, "-" if conns is None else "%.0f" % conns,
            "-" if org is None else "%.0f" % org))
    return ("<table><tr><th rowspan='2' class='l'>Mode</th><th rowspan='2'>Model</th>%s"
            "<th rowspan='2'>TCP conns</th><th rowspan='2'>Origin reqs</th></tr><tr>%s</tr>%s</table>"
            % (head, sub, "".join(rows)))


def model_table(conds, s):
    rows = []
    for m in ("nonpersistent", "parallel", "persistent", "proxy_revalidate"):
        cells = []
        for c in conds:
            meas, mod = get(s, c, m, "plt_ms"), get(s, c, m, "theory_plt_ms")
            cells.append("<td>%s</td><td>%s</td>" % (
                "-" if mod is None else "%.0f" % mod,
                "-" if not (meas and mod) else "%.2f" % (meas / mod)))
        rows.append("<tr><td class='l'>%s</td>%s</tr>" % (LABELS[m], "".join(cells)))
    head = "".join("<th colspan='2'>+%d ms</th>" % c for c in conds)
    sub = "".join("<th>model (ms)</th><th>meas./model</th>" for _ in conds)
    return "<table><tr><th rowspan='2' class='l'>Mode</th>%s</tr><tr>%s</tr>%s</table>" % (
        head, sub, "".join(rows))


def proxy_table(conds, s):
    rows = []
    for c in conds:
        for m in ("proxy_cold", "proxy_warm", "proxy_revalidate"):
            rows.append("<tr><td>+%d ms</td><td class='l'>%s</td><td>%s</td><td>%.0f</td>"
                        "<td>%.1f</td><td>%.1f</td></tr>" % (
                            c, LABELS[m], pm(s, c, m, "hit_ratio", 2),
                            get(s, c, m, "origin_requests") or 0,
                            (get(s, c, m, "origin_bytes") or 0) / 1024,
                            (get(s, c, m, "bytes_saved") or 0) / 1024))
    return ("<table><tr><th>Cond.</th><th class='l'>Scenario</th><th>Hit ratio</th>"
            "<th>Origin reqs</th><th>KB from origin</th><th>KB saved</th></tr>%s</table>"
            % "".join(rows))


def lg_table(conds, s):
    rows = []
    for m in ("lg_direct_close", "lg_direct_keepalive", "lg_proxy_hit"):
        cells = "".join("<td>%s</td><td>%s</td>" % (pm(s, c, m, "req_per_s", 1),
                                                    rng(s, c, m, "req_per_s", 1)) for c in conds)
        rows.append("<tr><td class='l'>%s</td>%s</tr>" % (LABELS[m], cells))
    head = "".join("<th colspan='2'>+%d ms</th>" % c for c in conds)
    sub = "".join("<th>req/s mean&plusmn;SD</th><th>range</th>" for _ in conds)
    return "<table><tr><th rowspan='2' class='l'>Configuration</th>%s</tr><tr>%s</tr>%s</table>" % (
        head, sub, "".join(rows))


CSS = """
@page { size: A4; margin: 15mm 15mm 14mm 15mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 9.6pt; line-height: 1.36; color: #111; }
h1 { font-size: 15pt; margin: 0 0 2px; text-align: center; }
.sub { text-align: center; font-size: 9.5pt; margin-bottom: 6px; }
h2 { font-size: 11pt; margin: 9px 0 3px; border-bottom: 1px solid #999; padding-bottom: 1px; }
h3 { font-size: 10pt; margin: 6px 0 2px; }
p { margin: 3px 0 5px; text-align: justify; }
ul { margin: 2px 0 5px 0; padding-left: 16px; } li { margin: 1px 0; }
table { border-collapse: collapse; width: 100%; font-size: 8pt; margin: 4px 0 6px; }
th, td { border: 1px solid #aaa; padding: 2px 4px; text-align: center; }
th { background: #eef1f5; } td.l, th.l { text-align: left; }
figure { margin: 4px 0 6px; text-align: center; } figure img { max-width: 100%; }
figcaption { font-size: 8.3pt; color: #333; margin-top: 2px; }
.two { display: flex; gap: 8px; } .two figure { flex: 1; }
.abstract { background: #f5f7fa; border: 1px solid #d0d7de; padding: 5px 8px; font-size: 9.2pt; }
.small { font-size: 8.4pt; } code { font-family: Consolas, monospace; font-size: 8.4pt; }
.pb { page-break-before: always; }
"""


def build_html(conds, s, args):
    topo = data_uri(os.path.join(ROOT, "docs", "topology.svg"), "image/svg+xml")
    rdir = args.results
    chart = lambda n: data_uri(os.path.join(rdir, "charts", n), "image/png")  # noqa: E731
    # Prefer the persistent-connection (02_) and proxy MISS/HIT (03_) screenshots.
    all_shots = sorted(glob.glob(os.path.join(ROOT, "screenshots", "*.png")))
    preferred = [p for p in all_shots if os.path.basename(p)[:3] in ("02_", "03_")]
    shots = (preferred + [p for p in all_shots if p not in preferred])[:2]
    shot_html = ""
    if shots:
        captions = {
            "02_": "Annotated capture 02: HTTP/1.1 persistent connection - all 21 requests on one TCP "
                   "stream (port 50308) with Connection: keep-alive.",
            "03_": "Annotated capture 03: caching proxy - 42 client requests but only 21 reach the origin; "
                   "the second visit is served entirely from the cache.",
        }
        shot_html = "".join(
            "<figure><img src='%s' style='width:100%%; max-height:118mm; object-fit:contain'>"
            "<figcaption>Fig. %d: %s</figcaption></figure>"
            % (data_uri(p, "image/png"), 5 + i,
               html.escape(captions.get(os.path.basename(p)[:3],
                                        os.path.splitext(os.path.basename(p))[0].replace("_", " "))))
            for i, p in enumerate(shots))
    finds = "".join("<li>%s</li>" % f for f in findings(conds, s))
    cond_txt = ", ".join("+%d ms" % c for c in conds)
    runs = int(get(s, conds[0], "persistent", "plt_ms", "n") or 0)

    return """<!DOCTYPE html><html><head><meta charset="utf-8"><title>P20 Technical Report</title>
<style>%(css)s</style></head><body>
<h1>HTTP/1.1 Web Server and Caching Proxy from Sockets</h1>
<div class="sub">CS3001 Computer Networks &middot; Fall 2026 &middot; Project 20 &middot; FAST-NUCES Karachi<br>
Syeda Samana Zehra Rizvi (24K-0710) &middot; Fizza Batool (24K-0587) &middot; Section BCS-5D</div>

<div class="abstract"><b>Abstract.</b> We implemented an HTTP/1.1 origin server and a caching proxy
directly on TCP sockets in Python (no HTTP libraries) and deployed them on a routed topology of two
routers and four subnets built from two Windows laptops. A page with 20 embedded objects was loaded
with non-persistent, parallel, persistent and proxied connections under %(cond_txt)s of added RTT
(%(runs)d runs each). Persistent connections and, above all, a client-side cache cut page load time in
line with the textbook RTT models, while 304 revalidation removes almost all origin bytes.</div>

<h2>1. Problem statement and objectives</h2>
<p>Every HTTP object fetched over a new TCP connection pays a handshake RTT before its request RTT.
The objectives were to (i) implement HTTP message handling from scratch &mdash; request parsing,
GET/HEAD/POST, status codes 200/301/304/404, <code>Content-Length</code> framing, keep-alive and a
thread pool; (ii) implement a caching proxy with conditional GET (<code>If-Modified-Since</code>,
<code>ETag</code>/<code>If-None-Match</code>); and (iii) measure how connection reuse and caching change
page load time (PLT), TCP connection count, throughput and origin load as RTT grows, comparing the
results with the RTT models of Kurose &amp; Ross.</p>

<h2>2. Network architecture and addressing</h2>
<figure><img src="%(topo)s" style="width:100%%"><figcaption>Fig. 1: Routed topology. Each laptop is a
Windows router (IPv4 forwarding on) with virtual LANs on Microsoft KM-TEST loopback adapters; the
shared Wi-Fi LAN is the transit subnet.</figcaption></figure>
<table class="small"><tr><th>Subnet</th><th>Prefix</th><th>Router interface</th><th>Host / service</th><th>Port</th></tr>
<tr><td class="l">LAN-CLIENT</td><td>192.168.10.0/24</td><td>R1 192.168.10.1</td><td class="l">Client (client.py, loadgen.py, curl) 192.168.10.10</td><td>ephemeral</td></tr>
<tr><td class="l">LAN-PROXY</td><td>192.168.20.0/24</td><td>R1 192.168.20.1</td><td class="l">Caching proxy 192.168.20.10</td><td>TCP 3128</td></tr>
<tr><td class="l">TRANSIT (Wi-Fi)</td><td>10.212.250.0/24 (DHCP)</td><td>R1 .194 / R2 .8</td><td class="l">Wi-Fi access point (layer 2)</td><td>&ndash;</td></tr>
<tr><td class="l">LAN-SERVER</td><td>192.168.30.0/24</td><td>R2 192.168.30.1</td><td class="l">Origin server 192.168.30.10</td><td>TCP 8080</td></tr></table>
<p>R1 holds a static route <code>192.168.30.0/24 &rarr; R2</code> and R2 holds
<code>192.168.10.0/24, 192.168.20.0/24 &rarr; R1</code>; <code>route print</code>, <code>ping -S</code> and
<code>tracert</code> outputs are in <code>evidence/</code>. Applications bind their sockets to the LAN
addresses so packets carry subnet source addresses across the transit link. WAN impairment is
applied with Clumsy (WinDivert) on R1, delaying every packet to or from 192.168.30.10 by half the
target RTT in each direction &mdash; the Windows equivalent of <code>tc netem delay</code>.</p>

<h2>3. Implementation</h2>
<p><b>Origin server</b> (<code>server.py</code>): an accept loop hands each connection to a fixed pool of
32 worker threads. A buffered reader splits the byte stream at <code>CRLF CRLF</code>, keeps leftover
bytes for the next request on the same connection, and reads bodies by <code>Content-Length</code> (or
chunked). Requests are routed to static files (200 with <code>Content-Type</code>,
<code>Content-Length</code>, <code>ETag</code>, <code>Last-Modified</code>,
<code>Cache-Control: max-age=60</code>), permanent redirects (301 with <code>Location</code>),
404, <code>POST /submit</code> form handling, and HEAD (headers only). Conditional requests return
304 without a body, with <code>If-None-Match</code> taking precedence over <code>If-Modified-Since</code>.
HTTP/1.1 connections stay open unless <code>Connection: close</code>; HTTP/1.0 closes unless
<code>keep-alive</code> is requested; idle connections time out after 15 s.</p>
<p><b>Caching proxy</b> (<code>proxy.py</code>): accepts absolute-form requests (forward proxy) and
origin-form requests (reverse proxy). GET 200 responses are stored in a byte-bounded LRU cache with a
freshness lifetime from <code>max-age</code>/<code>Expires</code>/heuristic. A fresh entry is a HIT; a
stale entry is revalidated with the stored validators, and a 304 refreshes it (REVALIDATED) instead of
re-downloading. Client validators are answered from the cache, unsafe methods invalidate entries, and
hop-by-hop headers are removed. Upstream connections are pooled and reused. Responses carry
<code>X-Cache</code>, <code>Age</code> and <code>Via</code>; admin endpoints expose hit/miss statistics.</p>
<p><b>Measurement tools</b>: <code>client.py</code> behaves like a browser (fetches the base page, extracts
the 20 <code>img/script/link</code> objects, fetches them) in three connection modes; <code>loadgen.py</code>
is an ApacheBench-style closed-loop load generator with and without keep-alive.</p>

<h2>4. Experimental methodology</h2>
<ul>
<li><b>Conditions:</b> %(cond_txt)s added RTT (Clumsy lag, both directions) on top of the Wi-Fi base RTT;
<b>%(runs)d runs</b> per condition; RTT re-measured before each run as the median TCP handshake time.</li>
<li><b>Workload:</b> <code>index.html</code> + 20 objects (1 CSS, 1 JS, 18 PNG; 182 KB in total).</li>
<li><b>Metrics:</b> PLT (first SYN to last byte), client TCP connections, origin requests and bytes,
cache hit ratio, bytes saved by hits and by 304s, requests/s and latency (8 clients, 5 s).</li>
<li><b>Models</b> (R = RTT, N = 20): non-persistent 2R(N+1); 6 parallel 2R + &lceil;N/6&rceil;2R;
persistent without pipelining R + R(N+1); warm proxy &asymp; 0 WAN RTTs.</li>
<li>Reported: mean &plusmn; sample standard deviation and range (min&ndash;max) per condition.</li>
</ul>

<h2>5. Results</h2>
<h3>5.1 Page load time (ms)</h3>
%(plt_table)s
<figure><img src="%(c1)s" style="width:92%%"><figcaption>Fig. 2: Page load time per mode and condition
(error bars = 1 SD).</figcaption></figure>
<h3>5.2 Measured vs. textbook model</h3>
%(model_table)s
<h3>5.3 Caching proxy effectiveness (per page load, mean)</h3>
%(proxy_table)s
<h3>5.4 Throughput (8 concurrent clients, 5 s)</h3>
%(lg_table)s
<div class="two"><figure><img src="%(c2)s"><figcaption>Fig. 3: Measured PLT vs. RTT model.</figcaption></figure>
<figure><img src="%(c3)s"><figcaption>Fig. 4: Requests per second (log scale).</figcaption></figure></div>

<h2>6. Discussion</h2>
<ul>%(finds)s</ul>

<h2>7. Packet capture evidence</h2>
<p>Wireshark traces captured on R1's Wi-Fi and loopback interfaces are in <code>captures/</code>, each with
annotated screenshots in <code>screenshots/</code>: (1) HTTP/1.0 non-persistent &mdash; 21 SYN/FIN pairs;
(2) HTTP/1.1 persistent &mdash; 21 requests on one TCP stream with <code>Connection: keep-alive</code>;
(3) proxy MISS then HIT &mdash; the second visit sends no packets to 192.168.30.10; (4) conditional GET
&mdash; <code>If-None-Match</code>/<code>If-Modified-Since</code> answered by body-less 304s; (5) HEAD,
301, 404 and POST exchanges; (6) ICMP ping and traceroute between subnets.</p>
%(shots)s

<h2>8. Limitations and deviations from the proposal</h2>
<ul>
<li>The proposal planned GNS3 routers. GNS3 on Windows without a VM needs proprietary Cisco IOS images,
and its bridges do not work over Wi-Fi, so the two laptops
themselves act as routers. <code>tracert</code> from R1 shows R2's transit address and then the
server subnet (192.168.30.10).</li>
<li>Client&rarr;proxy traffic stays inside Laptop A, i.e. the proxy is a client-side (institutional)
cache; only the proxy&rarr;origin leg crosses the impaired link.</li>
<li>Wi-Fi adds a few ms of base RTT and jitter; it is measured and reported for every run.
Our client does not pipeline requests and loadgen is a custom tool rather than ApacheBench.</li>
</ul>

<h2>9. Reproducibility, AI-use disclosure and references</h2>
<p class="small"><b>Reproducibility:</b> the repository README gives step-by-step setup
(<code>scripts/setup_router.ps1</code>), the commands to run the POC and the experiment matrix
(<code>experiments/run_experiments.py</code> &rarr; <code>analyze.py</code> &rarr; this report), and
<code>scripts/teardown_router.ps1</code> to undo all changes. Raw results are in
<code>results/raw_results.csv</code>.</p>
<p class="small"><b>AI-use disclosure:</b> The project design is the students' own: the problem,
objectives, routed topology, addressing plan, experimental methodology and metrics were set out in our
proposal. Anthropic's Claude (an AI coding assistant) was used as a tool to help implement it: writing and
debugging the Python and PowerShell code and setup scripts, annotating the screenshots, scripting the
narrated demo video, and drafting and formatting the documentation and this report. The students ran all
experiments, packet captures and the demo recording themselves on their own laptops, and checked the
results, annotations and code. Details are in
<code>AI_DISCLOSURE.md</code>.</p>
<p class="small"><b>References:</b> [1] J. F. Kurose, K. W. Ross, <i>Computer Networking: A Top-Down
Approach</i>, 9th ed., Ch. 2.2. [2] RFC 9110, <i>HTTP Semantics</i>. [3] RFC 9111, <i>HTTP Caching</i>.
[4] RFC 9112, <i>HTTP/1.1</i>. [5] Clumsy network emulator, jagt.github.io/clumsy. [6] Wireshark/Npcap documentation.</p>
</body></html>""" % {
        "css": CSS, "cond_txt": cond_txt, "runs": runs, "topo": topo,
        "plt_table": plt_table(conds, s), "model_table": model_table(conds, s),
        "proxy_table": proxy_table(conds, s), "lg_table": lg_table(conds, s),
        "c1": chart("plt_by_mode.png"), "c2": chart("measured_vs_model.png"),
        "c3": chart("throughput.png"), "finds": finds, "shots": shot_html,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--results", default=os.path.join(ROOT, "results"))
    p.add_argument("--out", default=os.path.join(ROOT, "Technical_Report.pdf"))
    p.add_argument("--html", default=os.path.join(HERE, "Technical_Report.html"))
    a = p.parse_args()
    with open(os.path.join(a.results, "summary.json")) as f:
        data = json.load(f)
    conds, summary = data["conditions"], data["summary"]
    page = build_html(conds, summary, a)
    with open(a.html, "w", encoding="utf-8") as f:
        f.write(page)
    print("HTML written:", a.html)

    edge = next((e for e in EDGE_PATHS if os.path.exists(e)), None)
    if not edge:
        print("Microsoft Edge not found - open the HTML in a browser and Print -> Save as PDF.")
        return
    url = "file:///" + os.path.abspath(a.html).replace("\\", "/").replace(" ", "%20")
    # A separate profile lets headless Edge print even while normal Edge windows are open.
    profile = os.path.join(tempfile.gettempdir(), "p20_edge_print_profile")
    subprocess.run([edge, "--headless", "--disable-gpu", "--no-pdf-header-footer",
                    "--user-data-dir=" + profile, "--no-first-run",
                    "--print-to-pdf=" + os.path.abspath(a.out), url],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    if not os.path.exists(a.out):
        print("PDF was not produced; open the HTML and print to PDF manually.")
        sys.exit(1)
    try:
        from pypdf import PdfReader
        pages = len(PdfReader(a.out).pages)
        print("PDF written: %s (%d pages)%s" % (a.out, pages,
              "" if pages <= 5 else "  <-- more than 5 pages, shorten text or figures"))
    except ImportError:
        print("PDF written:", a.out)


if __name__ == "__main__":
    main()
