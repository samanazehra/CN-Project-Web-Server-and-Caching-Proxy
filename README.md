# Project 20 — HTTP/1.1 Web Server and Caching Proxy from Sockets

CS3001 Computer Networks · Fall 2026 · FAST-NUCES Karachi
**Syeda Samana Zehra Rizvi (24K-0710) · Fizza Batool (24K-0587)** · Section BCS-5D

An HTTP/1.1 origin server and a caching proxy written directly on Python TCP sockets (no
`http.server`, `http.client`, `urllib` or `requests`). Both run on a **routed topology of 2 routers and
4 subnets made from two Windows laptops, with no VMs**. We measure how persistent connections and web
caching change page load time under 20 / 100 / 200 ms of added RTT.

![topology](docs/topology.svg)

## Deliverables

| # | Deliverable | Where |
|---|---|---|
| 1 | Project proposal (PDF) | [`Project_Proposal.pdf`](Project_Proposal.pdf) |
| 2 | Architecture diagram + addressing plan | [`ARCHITECTURE.md`](ARCHITECTURE.md), [`docs/topology.svg`](docs/topology.svg) |
| 3 | Packet capture evidence (`.pcapng` + annotated screenshots) | [`captures/`](captures), [`screenshots/`](screenshots) |
| 4 | Experimental evaluation (3 conditions × 3 runs, mean ± SD, range) | [`results/summary.md`](results/summary.md), [`results/raw_results.csv`](results/raw_results.csv), report §5 |
| 5 | Technical report + README | [`Technical_Report.pdf`](Technical_Report.pdf), this file |
| 6 | AI-use disclosure | [`AI_DISCLOSURE.md`](AI_DISCLOSURE.md) |
| 7 | Working POC (live demo) | [`src/`](src); scripted live demo: [`scripts/demo_scenes.ps1`](scripts/demo_scenes.ps1) |
| + | Demo video (2:32, narrated recording of the two-laptop setup) | [`demo_video.mp4`](demo_video.mp4) — made with `scripts/record_demo.py` + `scripts/demo_scenes.ps1` |
| + | Routing evidence (`route print`, `ping`, `tracert`) | [`evidence/`](evidence) |

## Features

**Origin server** — [`src/server.py`](src/server.py)
* GET, HEAD and POST (`/submit`) over raw TCP sockets, parsed byte by byte
* 200, 301 (`/old`, `/home`, directory without a trailing slash), 304 and 404 (plus 400/405/411/431/501/505)
* `Content-Length` on every response, `Content-Type`, `Date`, `Last-Modified`, strong `ETag`, `Cache-Control: max-age`
* Conditional GET: `If-None-Match` (takes precedence) and `If-Modified-Since` → `304 Not Modified`
* Persistent connections: HTTP/1.1 keep-alive by default, HTTP/1.0 `Connection: keep-alive`,
  15 s idle timeout, `Keep-Alive: timeout, max` header, request buffering for back-to-back requests
* Thread pool: a fixed set of worker threads fed by the accept loop through a queue
* `GET /__stats` and `POST /__stats/reset` (connections, requests and bytes per status code)

**Caching proxy** — [`src/proxy.py`](src/proxy.py)
* Forward proxy (absolute-form `GET http://host:port/path`) and reverse proxy (origin-form → `--origin`)
* LRU cache bounded in bytes; freshness from `s-maxage`/`max-age` → `Expires` → heuristic (10 % of the `Last-Modified` age)
* Honours `no-store`, `private` and `no-cache`; unsafe methods (POST …) invalidate cached entries
* Stale entries are **revalidated** with `If-None-Match` + `If-Modified-Since`; a `304` refreshes the entry
* Answers the client's own conditional requests from the cache with a `304`
* `X-Cache: HIT | MISS | REVALIDATED`, `Age` and `Via` headers; removes hop-by-hop headers
* Pooled persistent upstream connections bound to the proxy-subnet source IP
* Admin: `/__proxy/stats` (hit ratio, bytes saved by hits and 304s, origin requests), `/__proxy/purge`, `/__proxy/expire`

**Measurement tools**
* [`src/client.py`](src/client.py): a browser-like page loader. It fetches `index.html`, extracts the 20 embedded
  objects and fetches them in `nonpersistent` (HTTP/1.0), `parallel` (6 non-persistent connections) or
  `persistent` (HTTP/1.1) mode, directly or via the proxy. It reports PLT, TCP connections and bytes.
* [`src/loadgen.py`](src/loadgen.py): an ApacheBench-style closed-loop load generator (`-c`, `-d`, `--keepalive`) reporting req/s and latency.
* [`experiments/run_experiments.py`](experiments/run_experiments.py) → [`experiments/analyze.py`](experiments/analyze.py) → [`report/build_report.py`](report/build_report.py)

## Repository layout

```
src/            server.py, proxy.py, client.py, loadgen.py, http_common.py, make_site.py
www/            test site: index.html + 20 objects (1 CSS, 1 JS, 18 PNG, 182 KB), form.html, about/
scripts/        setup_router.ps1, teardown_router.ps1, show_routing.ps1,
                start_server.ps1, start_proxy.ps1, capture_evidence.ps1
experiments/    run_experiments.py, analyze.py
results/        raw_results.csv, summary.csv/.md/.json, charts/
captures/       *.pcapng (+ *_summary.txt with the packets to look at)
screenshots/    annotated Wireshark, routing and Clumsy screenshots
evidence/       routing tables, ping and tracert output from both routers
report/         build_report.py (generates Technical_Report.pdf)
docs/           topology.svg, STEP_BY_STEP.md
```

## Reproducing the setup

> **New to networking?** Follow [`docs/STEP_BY_STEP.md`](docs/STEP_BY_STEP.md). It has every click and command.

**Requirements:** two Windows 10/11 laptops on the same Wi-Fi network (one without client isolation,
e.g. a home router or a phone hotspot), and Python ≥ 3.9 on both. On Laptop A you also need
Wireshark + Npcap, [Clumsy](https://jagt.github.io/clumsy/), and `pip install matplotlib pypdf`.
The programs use only the Python standard library.

1. **Virtual LANs:** install the *Microsoft KM-TEST Loopback Adapter* (`hdwwiz` → Network adapters → Microsoft):
   2 on Laptop A, 1 on Laptop B.
2. **Routers** (PowerShell as Administrator, `<peer>` = the other laptop's Wi-Fi IP):
   ```powershell
   # Laptop A (R1)
   powershell -ExecutionPolicy Bypass -File scripts\setup_router.ps1 -Role A -PeerIP <peer>
   # Laptop B (R2)
   powershell -ExecutionPolicy Bypass -File scripts\setup_router.ps1 -Role B -PeerIP <peer>
   ```
   This assigns the addresses in [`ARCHITECTURE.md`](ARCHITECTURE.md), enables forwarding and
   weak-host send/receive, adds the static routes (non-persistent) and opens ICMP + TCP 8080/3128.
3. **Verify routing:** `scripts\show_routing.ps1 -Role A|B` saves `evidence\routing_laptop*.txt`.
4. **Run the POC:**
   ```powershell
   # Laptop B
   powershell -ExecutionPolicy Bypass -File scripts\start_server.ps1      # 192.168.30.10:8080
   # Laptop A
   powershell -ExecutionPolicy Bypass -File scripts\start_proxy.ps1       # 192.168.20.10:3128
   python src\client.py --url http://192.168.30.10:8080/ --mode persistent --bind 192.168.10.10
   python src\client.py --url http://192.168.30.10:8080/ --mode persistent --proxy 192.168.20.10:3128 --bind 192.168.10.10
   ```
   Browser: `http://192.168.30.10:8080/` (direct) or `http://192.168.20.10:3128/` (through the proxy).
5. **Undo everything:** `scripts\teardown_router.ps1` (as Administrator) on both laptops.

### Quick single-machine test (no routing needed)

```powershell
python src\server.py --host 127.0.0.1 --port 8090
python src\proxy.py --host 127.0.0.1 --port 3128 --origin 127.0.0.1:8090
python src\client.py --url http://127.0.0.1:8090/ --mode persistent --proxy 127.0.0.1:3128
```

## Repeating the experiments

```powershell
python experiments\run_experiments.py      # prompts for each Clumsy setting, ~15-20 min
python experiments\analyze.py              # results\summary.md/.csv/.json + charts
python report\build_report.py              # Technical_Report.pdf (5 pages)
```

| Parameter | Value |
|---|---|
| Conditions | +20, +100, +200 ms RTT (Clumsy lag 10 / 50 / 100 ms on inbound **and** outbound, filter `ip.DstAddr == 192.168.30.10 or ip.SrcAddr == 192.168.30.10`) |
| Runs | 3 per condition (RTT re-measured before each run) |
| Page-load modes | HTTP/1.0 non-persistent, 6× parallel non-persistent, HTTP/1.1 persistent, proxy cold / warm / stale-revalidate |
| Load modes | 8 clients × 5 s: new connection per request, keep-alive, proxy cache hits |
| Metrics | PLT, client TCP connections, origin requests and bytes, hit ratio, bytes saved by hits and 304s, req/s, latency |
| Statistics | mean, sample standard deviation, min–max range |
| Model (R = RTT, N = 20) | non-persistent 2R(N+1) · parallel 2R + ⌈N/6⌉·2R · persistent R + R(N+1) · warm cache ≈ 0 |

The results tables are in [`results/summary.md`](results/summary.md) and section 5 of the report.

## Packet captures

`scripts\capture_evidence.ps1` (on Laptop A, Clumsy off) records one trace per key exchange on
the Wi-Fi interface and the Npcap loopback interface together:

| File | Shows |
|---|---|
| `01_http10_nonpersistent.pcapng` | 21 TCP handshakes / FINs, `HTTP/1.0`, `Connection: close` |
| `02_http11_persistent.pcapng` | 21 requests on one TCP stream, `Connection: keep-alive` |
| `03_proxy_miss_then_hit.pcapng` | first visit goes to the origin (MISS); second visit sends nothing to 192.168.30.10 (HIT) |
| `04_conditional_get_304.pcapng` | `If-None-Match` / `If-Modified-Since` → `304 Not Modified` (no body), `X-Cache: REVALIDATED` |
| `05_methods_and_status_codes.pcapng` | HEAD, 200, 301 + `Location`, 404, POST with a form body |
| `06_icmp_ping_traceroute.pcapng` | ICMP echo between subnets, traceroute TTL probes |

Each capture has a `*_summary.txt` listing the SYNs, the HTTP messages and the TCP conversations, and
says what is annotated in the matching screenshot in `screenshots/`.

## Design notes and limitations

* **Why not GNS3?** GNS3 on Windows without the GNS3 VM can only run Dynamips routers, which need
  proprietary Cisco IOS images, and its cloud bridges don't work over Wi-Fi. Windows itself is a
  capable IPv4 router (forwarding, static routes, ICMP time-exceeded), so the laptops are the routers.
* `tracert` from Laptop A shows R2's transit (Wi-Fi) address as hop 1 and the server subnet
  (192.168.30.10) as hop 2.
* The proxy is a client-side (institutional) cache: client→proxy traffic stays inside R1 and only
  proxy→origin traffic crosses the impaired link, which is why cache hits avoid the added RTT.
* Clumsy replaces `tc netem`; base Wi-Fi RTT and jitter are measured and reported for every run.

## AI-use disclosure

See [`AI_DISCLOSURE.md`](AI_DISCLOSURE.md).
