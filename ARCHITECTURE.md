# Architecture diagram and addressing plan — Project 20

**HTTP/1.1 Web Server and Caching Proxy from Sockets** · CS3001 Computer Networks, Fall 2026
Syeda Samana Zehra Rizvi (24K-0710) · Fizza Batool (24K-0587) · BCS-5D

![Routed topology](docs/topology.svg)

## 1. Topology

The topology has **2 routers and 4 subnets** (the requirement is at least 2 routers and 3 subnets). It is built
natively on Windows from two physical laptops, with no VMs:

* Each laptop is an **IPv4 router**: Windows IP forwarding is enabled on its interfaces
  (`Set-NetIPInterface -Forwarding Enabled`), and it has static routes to the far subnets.
* The end subnets are **virtual LANs** on *Microsoft KM-TEST Loopback* adapters. Each LAN has the
  router's interface address (`.1`) and the host/service address (`.10`). Applications bind their
  sockets to the `.10` address, so their packets carry that subnet's source address across the routers.
* The two routers are joined by the **transit subnet**, which is the shared Wi-Fi LAN (the access point acts as a
  layer-2 switch).
* Network impairment (delay) is applied on R1's transit interface with **Clumsy** (WinDivert),
  the Windows counterpart of `tc netem`.

```mermaid
flowchart LR
  subgraph A["Laptop A = Router R1"]
    C["Client host<br/>192.168.10.10<br/>client.py / loadgen.py / curl"]
    P["Caching proxy<br/>192.168.20.10:3128<br/>proxy.py"]
    R1(("R1"))
    C ---|"LAN-CLIENT 192.168.10.0/24<br/>R1 = .1"| R1
    P ---|"LAN-PROXY 192.168.20.0/24<br/>R1 = .1"| R1
  end
  AP["Wi-Fi AP<br/>(layer 2)"]
  subgraph B["Laptop B = Router R2"]
    R2(("R2"))
    S["Origin web server<br/>192.168.30.10:8080<br/>server.py"]
    R2 ---|"LAN-SERVER 192.168.30.0/24<br/>R2 = .1"| S
  end
  R1 ---|"TRANSIT = Wi-Fi LAN (DHCP)<br/>Clumsy delay on R1"| AP --- R2
```

## 2. Subnets and addresses

| Subnet | Prefix | Where | Router interface | Host address | Purpose |
|---|---|---|---|---|---|
| LAN-CLIENT | `192.168.10.0/24` | Laptop A, loopback adapter #1 | R1 `192.168.10.1` | `192.168.10.10` | Client, load generator, curl |
| LAN-PROXY | `192.168.20.0/24` | Laptop A, loopback adapter #2 | R1 `192.168.20.1` | `192.168.20.10` | Caching proxy |
| TRANSIT | `10.212.250.0/24` (Wi-Fi LAN, DHCP) | Wi-Fi | R1 `10.212.250.194`, R2 `10.212.250.8` | — | Router-to-router link |
| LAN-SERVER | `192.168.30.0/24` | Laptop B, loopback adapter | R2 `192.168.30.1` | `192.168.30.10` | Origin web server |

The transit addresses come from the Wi-Fi network's DHCP server (values above are from our measurement
runs; the Wi-Fi gateway was 10.212.250.137). The setup script reads them at run time and refuses to
continue if the Wi-Fi network overlaps 192.168.10/20/30.0/24.

## 3. Devices and nodes

| Node | Physical device | Software | Role |
|---|---|---|---|
| R1 | Laptop A | Windows 11 TCP/IP stack, forwarding enabled | Router for LAN-CLIENT, LAN-PROXY and TRANSIT |
| R2 | Laptop B | Windows TCP/IP stack, forwarding enabled | Router for LAN-SERVER and TRANSIT |
| Client host | Laptop A (`192.168.10.10`) | `src/client.py`, `src/loadgen.py`, `curl.exe`, browser | Generates page loads and load |
| Caching proxy | Laptop A (`192.168.20.10`) | `src/proxy.py` | Forward/reverse caching proxy |
| Origin server | Laptop B (`192.168.30.10`) | `src/server.py` | HTTP/1.1 web server, 20-object test page |
| Switch | Wi-Fi access point / phone hotspot | — | Layer-2 transit |
| Impairment | Laptop A | Clumsy 0.3 (WinDivert) | +20 / +100 / +200 ms RTT |
| Capture | Laptop A | Wireshark / dumpcap + Npcap (Wi-Fi and loopback) | `.pcapng` evidence |

## 4. Routing tables (static routes)

| Router | Destination | Next hop | Interface |
|---|---|---|---|
| R1 | 192.168.10.0/24 | connected | LAN-CLIENT |
| R1 | 192.168.20.0/24 | connected | LAN-PROXY |
| R1 | 10.212.250.0/24 | connected | Wi-Fi (10.212.250.194) |
| R1 | **192.168.30.0/24** | **10.212.250.8 (R2)** | Wi-Fi |
| R2 | 192.168.30.0/24 | connected | LAN-SERVER |
| R2 | 10.212.250.0/24 | connected | Wi-Fi (10.212.250.8) |
| R2 | **192.168.10.0/24** | **10.212.250.194 (R1)** | Wi-Fi |
| R2 | **192.168.20.0/24** | **10.212.250.194 (R1)** | Wi-Fi |

The live tables (`route print -4`), forwarding state, `ping -S` and `tracert` output are saved in
`evidence/routing_laptopA.txt` and `evidence/routing_laptopB.txt`. From R1, `tracert 192.168.30.10`
shows R2's Wi-Fi address 10.212.250.8 as hop 1 and the server as hop 2; from R2, `tracert 192.168.10.10`
shows R1's 10.212.250.194 as hop 1. Pings between the LANs arrive with TTL=126 (128 minus two router hops).

## 5. Ports and protocols

| Service | Address:port | Transport | Application protocol |
|---|---|---|---|
| Origin web server | `192.168.30.10:8080` | TCP | HTTP/1.0 and HTTP/1.1 (GET, HEAD, POST; 200/301/304/404) |
| Server statistics | `192.168.30.10:8080/__stats` | TCP | HTTP (JSON) |
| Caching proxy | `192.168.20.10:3128` | TCP | HTTP/1.1 forward proxy (absolute-form) and reverse proxy (origin-form) |
| Proxy admin | `192.168.20.10:3128/__proxy/{stats,purge,expire,reset-stats}` | TCP | HTTP (JSON) |
| Client / proxy upstream | ephemeral ports (49152–65535) | TCP | — |
| Reachability | — | ICMP echo (type 8/0), time exceeded (11) | ping, tracert |

Port 3128 (the standard proxy port) and 8080 are both decoded as HTTP by Wireshark automatically.

## 6. Communication flows

**(1) Direct page load:** client `192.168.10.10` → R1 → transit → R2 → origin `192.168.30.10:8080`.
* HTTP/1.0 non-persistent: 21 TCP connections (SYN … FIN) per page, about 2 RTT per object.
* HTTP/1.1 persistent: 1 TCP connection carries all 21 requests, about 1 RTT per object.

```mermaid
sequenceDiagram
  participant C as Client 192.168.10.10
  participant S as Origin 192.168.30.10:8080
  Note over C,S: HTTP/1.1 persistent (one TCP connection)
  C->>S: SYN
  S->>C: SYN/ACK
  C->>S: ACK + GET / HTTP/1.1 (Connection: keep-alive)
  S->>C: 200 OK (Content-Length, ETag, Keep-Alive)
  loop 20 embedded objects
    C->>S: GET /img/imgNN.png HTTP/1.1
    S->>C: 200 OK
  end
  C->>S: FIN
```

**(2) Client → proxy:** `192.168.10.10` → `192.168.20.10:3128` with absolute-form request targets
(`GET http://192.168.30.10:8080/img/img01.png HTTP/1.1`). Both subnets are attached to R1, so this
traffic stays inside Laptop A (captured on the Npcap loopback interface).

**(3) Proxy → origin:** `192.168.20.10` → R1 → transit → R2 → `192.168.30.10:8080` over pooled
persistent connections.

```mermaid
sequenceDiagram
  participant C as Client
  participant P as Proxy 192.168.20.10:3128
  participant S as Origin 192.168.30.10:8080
  Note over C,S: 1st visit: MISS
  C->>P: GET http://192.168.30.10:8080/x
  P->>S: GET /x
  S->>P: 200 OK (ETag, Last-Modified, max-age=60)
  P->>C: 200 OK (X-Cache: MISS)
  Note over C,P: 2nd visit, entry fresh: HIT, no WAN traffic
  C->>P: GET http://192.168.30.10:8080/x
  P->>C: 200 OK (X-Cache: HIT, Age: n)
  Note over C,S: entry stale: conditional GET
  C->>P: GET http://192.168.30.10:8080/x
  P->>S: GET /x (If-None-Match, If-Modified-Since)
  S->>P: 304 Not Modified (no body)
  P->>C: 200 OK from cache (X-Cache: REVALIDATED)
```

## 7. Impairment configuration (Clumsy on R1)

| Condition | Clumsy filter | Lag inbound + outbound | Added RTT |
|---|---|---|---|
| 1 | `ip.DstAddr == 192.168.30.10 or ip.SrcAddr == 192.168.30.10` | 10 ms | +20 ms |
| 2 | same | 50 ms | +100 ms |
| 3 | same | 100 ms | +200 ms |

Only traffic that crosses the transit link (to or from the origin) is delayed. Client↔proxy traffic is not.
