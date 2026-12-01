# Annotated screenshots

Each image has numbered boxes on the relevant packets/fields and a legend underneath explaining them.

| File | Shows |
|---|---|
| `00_routing_laptopA_interfaces.png` | R1: LAN addresses (.1 router / .10 host), IPv4 forwarding enabled |
| `00_routing_laptopA_route_table.png` | R1: connected routes, static route 192.168.30.0/24 via R2, ping across both routers (TTL=126) |
| `00_routing_laptopB_interfaces.png` | R2: LAN-SERVER addresses, IPv4 forwarding enabled |
| `00_routing_laptopB_route_table.png` | R2: static routes to 192.168.10.0/24 and 192.168.20.0/24 via R1 |
| `00_routing_laptopB_ping_tracert.png` | R2: 2-hop traceroute and ping back to the client and proxy subnets |
| `01_http10_nonpersistent.png` | Handshake, HTTP/1.0 GET, 200 OK, FIN, then a new connection for the next object |
| `01b_http10_21_tcp_connections.png` | 21 SYNs = 21 TCP connections for one page |
| `02_http11_persistent.png` | 21 requests on one TCP connection (port 50308), Connection: keep-alive |
| `02b_http11_one_tcp_conversation.png` | Conversations > TCP: exactly one TCP conversation |
| `03_proxy_miss_then_hit.png` | Absolute-form requests to the proxy; only 21 of 42 requests reach the origin |
| `04_conditional_get_304.png` | 304 Not Modified, ETag / If-None-Match, headers only |
| `05_methods_and_status_codes.png` | GET 200, HEAD, 301 + Location, 404, POST form body |
| `06_icmp_ping_traceroute.png` | ICMP between subnets, TTL decremented by each router, traceroute probes |
| `09_clumsy_20ms.png` | Clumsy filter and lag settings used for the delay conditions |
