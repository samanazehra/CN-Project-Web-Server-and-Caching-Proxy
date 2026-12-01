# Step-by-step guide (for both laptops)

This guide assumes **no networking background**. Follow it top to bottom. Every command
is typed into **PowerShell**. Where it says *"as Administrator"*, open the Start menu, type
`PowerShell`, right-click **Windows PowerShell → Run as administrator**.

Two laptops, two roles:

| | **Laptop A** (this project folder is already on it) | **Laptop B** (partner) |
|---|---|---|
| Acts as router | **R1** | **R2** |
| Runs | client, load generator, **caching proxy**, Wireshark, Clumsy | **origin web server** |
| Virtual LANs | LAN-CLIENT `192.168.10.0/24`, LAN-PROXY `192.168.20.0/24` | LAN-SERVER `192.168.30.0/24` |
| Needs | Python, Wireshark (with Npcap), Clumsy, `pip install matplotlib pypdf` | Python only |

Time needed: about 1 hour the first time, ~25 minutes on demo day.

---

## Part 0 – Install software (once)

**Both laptops**
1. Python 3.9 or newer. Check with `python --version`. If missing, install from
   <https://www.python.org/downloads/> and **tick "Add python.exe to PATH"** on the first screen.
2. Get the project folder onto Laptop B: on GitHub press **Code → Download ZIP**, extract it
   (e.g. to `D:\cn-project`), or copy the folder with a USB drive.

**Laptop A only**
3. Wireshark is already installed (with Npcap). If you ever reinstall it, keep the Npcap option
   *"Support loopback traffic"* ticked.
4. Clumsy (Windows network delay tool): download the 64-bit zip from
   <https://jagt.github.io/clumsy/download.html>, extract it anywhere (e.g. `C:\Tools\clumsy`).
   It runs without installing.
5. `pip install matplotlib pypdf` (charts and page counting for the report).

## Part 1 – Put both laptops on the same Wi-Fi

* Use a **home Wi-Fi router** or a **phone hotspot**. University Wi-Fi usually blocks
  laptop-to-laptop traffic ("client isolation"), so don't use it.
* On each laptop run `ipconfig` and write down the **IPv4 Address** under *Wireless LAN adapter Wi-Fi*:

  | | Wi-Fi IP (write it here) |
  |---|---|
  | Laptop A | `________________` |
  | Laptop B | `________________` |

* If the Wi-Fi address starts with `192.168.10.`, `192.168.20.` or `192.168.30.` it clashes with our
  subnets: use a different hotspot.

## Part 2 – Create the virtual LAN cards (once)

These are Microsoft's built-in "loopback" network cards: virtual, nothing is downloaded.
**Laptop A needs 2, Laptop B needs 1.**

1. Press `Win + R`, type `hdwwiz`, press Enter → **Next**.
2. Choose **Install the hardware that I manually select from a list (Advanced)** → Next.
3. Choose **Network adapters** → Next.
4. Left list: **Microsoft**. Right list: **Microsoft KM-TEST Loopback Adapter** → Next → Next → Finish.
5. Laptop A: repeat steps 1–4 once more (two adapters in total).

## Part 3 – Turn each laptop into a router

Open PowerShell **as Administrator**, go to the project folder, and run the script for that laptop.
Replace the IP with **the other laptop's** Wi-Fi IP from Part 1.

Laptop A:
```powershell
cd "D:\Samana Fizza CN Project"
powershell -ExecutionPolicy Bypass -File scripts\setup_router.ps1 -Role A -PeerIP <Laptop-B-WiFi-IP>
```
Laptop B:
```powershell
cd D:\cn-project
powershell -ExecutionPolicy Bypass -File scripts\setup_router.ps1 -Role B -PeerIP <Laptop-A-WiFi-IP>
```

The script names the virtual LANs, assigns their IP addresses, switches on IPv4 forwarding
(router mode), adds the static routes and opens the firewall. At the end it should say
*"Peer … answers ping"*. If it doesn't, run it again on the first laptop once the second one is done.

> The routes are temporary: **after a reboot, or if a Wi-Fi IP changes, run Part 3 again.**
> To undo everything later: `powershell -ExecutionPolicy Bypass -File scripts\teardown_router.ps1` (as Administrator).

## Part 4 – Prove the routing works (evidence)

On **each** laptop (admin PowerShell, in the project folder):
```powershell
powershell -ExecutionPolicy Bypass -File scripts\show_routing.ps1 -Role A
```
(use `-Role B` on Laptop B). It prints the routing table, the forwarding state, `ping` from the LAN
address and `tracert`, and saves them to `evidence\routing_laptopA.txt` / `routing_laptopB.txt`.
**Take a screenshot of each window** (`Win + Shift + S`) and save it as
`screenshots\00_routing_laptopA.png` / `00_routing_laptopB.png`.
Copy Laptop B's `evidence\routing_laptopB.txt` and screenshot to Laptop A (WhatsApp, email or USB).

## Part 5 – Start the server and the proxy (the POC)

**Laptop B** (normal PowerShell, project folder), leave the window open:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_server.ps1
```
If Windows asks about the firewall, tick both boxes and click **Allow**.

**Laptop A** (normal PowerShell, project folder), leave the window open:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_proxy.ps1
```

**Laptop A**, a third PowerShell window: quick tests
```powershell
python src\client.py --url http://192.168.30.10:8080/ --mode nonpersistent --bind 192.168.10.10
python src\client.py --url http://192.168.30.10:8080/ --mode persistent --bind 192.168.10.10
python src\client.py --url http://192.168.30.10:8080/ --mode persistent --proxy 192.168.20.10:3128 --bind 192.168.10.10
python src\client.py --url http://192.168.30.10:8080/ --mode persistent --proxy 192.168.20.10:3128 --bind 192.168.10.10
curl.exe -I --interface 192.168.10.10 http://192.168.30.10:8080/old
curl.exe -s http://192.168.20.10:3128/__proxy/stats
```
Expected: non-persistent uses **21** TCP connections and persistent uses **1**. The first proxy load
shows `X-Cache: {'MISS': 21}` and the second shows `{'HIT': 21}`. `/old` returns `301`.
In a browser on Laptop A, open `http://192.168.30.10:8080/` (directly) and `http://192.168.20.10:3128/`
(through the proxy): you'll see the test page with 18 images.

## Part 6 – Packet captures (.pcapng) and annotated screenshots

Clumsy must be **off**. Server and proxy are running (Part 5). Laptop A, PowerShell in the project folder:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\capture_evidence.ps1
```
It takes about 2 minutes and creates `captures\01_…pcapng` to `06_…pcapng`, plus a
`*_summary.txt` beside each one saying **which packets to screenshot and what to point out**.

For each capture:
1. Double-click the `.pcapng` (opens Wireshark). Type the display filter from the summary file in the
   filter bar and press Enter.
2. Click the interesting packet; expand the *Hypertext Transfer Protocol* / *TCP* sections in the
   middle pane so the field (e.g. `Connection: keep-alive`, `If-None-Match`, `304 Not Modified`,
   SYN flag, source/destination IP and port) is visible.
3. `Win + Shift + S` → select the Wireshark window → click the notification to open **Snipping Tool**
   → use the pen/highlighter to circle the fields and write a short label (e.g. "1 TCP connection
   reused for 21 requests") → **Save as** PNG into the `screenshots` folder with the same number,
   e.g. `screenshots\02_http11_persistent.png`.
4. Useful extra view: *Statistics → Conversations → TCP* (shows 21 vs 1 connections).

The report automatically embeds `screenshots\02_….png` (persistent connection) and
`screenshots\03_….png` (proxy MISS/HIT), so make those two especially clear.

## Part 7 – Experiments (3 conditions × 3 runs)

1. Start **Clumsy as Administrator** on Laptop A (right-click `clumsy.exe` → Run as administrator).
2. Laptop A, PowerShell in the project folder:
   ```powershell
   python experiments\run_experiments.py
   ```
3. For each condition the script tells you exactly what to type into Clumsy, for example:
   * **Filter:** `ip.DstAddr == 192.168.30.10 or ip.SrcAddr == 192.168.30.10`
   * tick **Lag**, tick **Inbound** and **Outbound**, **Delay(ms) = 10** (then 50, then 100)
   * click **Start** (to change the delay: Stop → edit → Start), then press **Enter** in PowerShell.
4. The script measures the RTT and warns if it doesn't match. The whole matrix takes about 10 minutes.
5. When it finishes: in Clumsy click **Stop**, then
   ```powershell
   python experiments\analyze.py
   python report\build_report.py
   ```
   You get `results\summary.md` (tables with mean ± SD and range), `results\charts\*.png`, and
   **`Technical_Report.pdf`**. The script prints the page count, which must be 5 or fewer.

> Tip: take a screenshot of Clumsy running (`screenshots\09_clumsy_20ms.png`): it proves how
> the impairment was applied.

## Part 8 – Upload to GitHub

Claude has already prepared the repository. After Parts 4–7, add the new files
(captures, screenshots, evidence, results, report) and push. See the README section *"Updating the
repository"*, or ask Claude to do it.

## Part 9 – Demo video and GCR submission

* The demo video is `demo_video.mp4` (made with `python scripts/record_demo.py` while both laptops
  are connected). Upload it to Google Drive and set sharing to **Anyone with the link**.
* Fill in `GCR_SUBMISSION.txt` (repo link + video link) and upload it with `Technical_Report.pdf`
  to Google Classroom.

## Part 10 – Live demo day checklist

1. Same Wi-Fi/hotspot for both laptops → `ipconfig` → Part 3 on both (IPs may have changed).
2. Laptop B: `start_server.ps1`. Laptop A: `start_proxy.ps1`.
3. Show: routing (`show_routing.ps1`), browser page directly and through the proxy, the client
   comparisons (21 vs 1 connections, MISS → HIT), a live Wireshark capture, Clumsy adding 100 ms,
   and how the page load time changes.
4. Afterwards: `teardown_router.ps1` on both laptops (as Administrator).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `ping` to the other laptop fails | Same Wi-Fi? Router has client isolation → use a phone hotspot. Re-run Part 3 on both. |
| `The requested address is not valid in its context` / `getaddrinfo failed` | Part 3 was not run (or the laptop rebooted): run it again. |
| Server says port 8080 is in use | Run `netstat -ano \| findstr :8080`, then close that program, or start the server with `--port 8090` and use `:8090` everywhere. |
| Proxy returns `502 Bad Gateway` | Server not running on Laptop B, or routes missing: re-run Part 3. |
| RTT warning in the experiment | Clumsy not started, wrong filter, or Inbound/Outbound not both ticked. |
| Wi-Fi IP changed | Re-run Part 3 on **both** laptops with the new IPs. |
