## Page load time (N = 20 embedded objects + base page, 3 runs per condition)

| Added RTT | Measured RTT (ms) | Mode | PLT mean ± SD (ms) | PLT range (ms) | Textbook model (ms) | Client TCP conns | Origin requests | Origin bytes |
|---|---|---|---|---|---|---|---|---|
| +20 ms | 89.6 ± 3.5 | HTTP/1.0 non-persistent | 4232.9 ± 115.1 | 4102.9 – 4321.8 | 3762 | 21 | 21 | 186930 |
| +20 ms | 89.6 ± 3.5 | HTTP/1.0 non-persistent x6 parallel | 960.4 ± 67.2 | 889.1 – 1022.4 | 896 | 21 | 21 | 186930 |
| +20 ms | 89.6 ± 3.5 | HTTP/1.1 persistent | 2261.7 ± 203.4 | 2105.8 – 2491.8 | 1971 | 1 | 21 | 186930 |
| +20 ms | 89.6 ± 3.5 | Proxy, cold cache (MISS) | 2411.9 ± 428.6 | 2124.4 – 2904.5 | 1971 | 1 | 21 | 186930 |
| +20 ms | 89.6 ± 3.5 | Proxy, warm cache (HIT) | 26.3 ± 6.3 | 21.5 – 33.4 | 0 | 1 | 0 | 0 |
| +20 ms | 89.6 ± 3.5 | Proxy, stale cache (304) | 2334.0 ± 473.8 | 1982.6 – 2872.8 | 1881 | 1 | 21 | 0 |
| +100 ms | 172.4 ± 17.0 | HTTP/1.0 non-persistent | 8479.3 ± 302.9 | 8289.1 – 8828.6 | 7239 | 21 | 21 | 186930 |
| +100 ms | 172.4 ± 17.0 | HTTP/1.0 non-persistent x6 parallel | 2001.5 ± 242.3 | 1791.8 – 2266.7 | 1724 | 21 | 21 | 186930 |
| +100 ms | 172.4 ± 17.0 | HTTP/1.1 persistent | 4580.6 ± 182.5 | 4458.1 – 4790.4 | 3792 | 1 | 21 | 186930 |
| +100 ms | 172.4 ± 17.0 | Proxy, cold cache (MISS) | 4878.3 ± 520.8 | 4520.3 – 5475.7 | 3792 | 1 | 21 | 186930 |
| +100 ms | 172.4 ± 17.0 | Proxy, warm cache (HIT) | 17.8 ± 3.1 | 15.8 – 21.4 | 0 | 1 | 0 | 0 |
| +100 ms | 172.4 ± 17.0 | Proxy, stale cache (304) | 4064.4 ± 217.1 | 3829.4 – 4257.6 | 3619 | 1 | 21 | 0 |
| +200 ms | 281.3 ± 9.9 | HTTP/1.0 non-persistent | 13363.9 ± 959.6 | 12265.2 – 14037.7 | 11814 | 21 | 21 | 186930 |
| +200 ms | 281.3 ± 9.9 | HTTP/1.0 non-persistent x6 parallel | 2853.1 ± 166.3 | 2708.4 – 3034.7 | 2813 | 21 | 21 | 186930 |
| +200 ms | 281.3 ± 9.9 | HTTP/1.1 persistent | 7171.6 ± 651.1 | 6430.3 – 7651.0 | 6188 | 1 | 21 | 186930 |
| +200 ms | 281.3 ± 9.9 | Proxy, cold cache (MISS) | 7093.0 ± 385.6 | 6825.7 – 7535.1 | 6188 | 1 | 21 | 186930 |
| +200 ms | 281.3 ± 9.9 | Proxy, warm cache (HIT) | 17.3 ± 0.4 | 16.9 – 17.7 | 0 | 1 | 0 | 0 |
| +200 ms | 281.3 ± 9.9 | Proxy, stale cache (304) | 6271.4 ± 179.0 | 6079.1 – 6433.3 | 5907 | 1 | 21 | 0 |

## Caching proxy effectiveness

| Added RTT | Scenario | Hit ratio | Origin requests | Bytes from origin | Bytes saved (hits + 304) |
|---|---|---|---|---|---|
| +20 ms | Proxy, cold cache (MISS) | 0.00 ± 0.00 | 21 | 186930 | 0 |
| +20 ms | Proxy, warm cache (HIT) | 1.00 ± 0.00 | 0 | 0 | 186930 |
| +20 ms | Proxy, stale cache (304) | 0.00 ± 0.00 | 21 | 0 | 186930 |
| +100 ms | Proxy, cold cache (MISS) | 0.00 ± 0.00 | 21 | 186930 | 0 |
| +100 ms | Proxy, warm cache (HIT) | 1.00 ± 0.00 | 0 | 0 | 186930 |
| +100 ms | Proxy, stale cache (304) | 0.00 ± 0.00 | 21 | 0 | 186930 |
| +200 ms | Proxy, cold cache (MISS) | 0.00 ± 0.00 | 21 | 186930 | 0 |
| +200 ms | Proxy, warm cache (HIT) | 1.00 ± 0.00 | 0 | 0 | 186930 |
| +200 ms | Proxy, stale cache (304) | 0.00 ± 0.00 | 21 | 0 | 186930 |

## Throughput (closed-loop, 8 concurrent clients, 5 s)

| Added RTT | Configuration | Requests/s mean ± SD | Range | Mean latency (ms) | TCP conns |
|---|---|---|---|---|---|
| +20 ms | Direct, new connection per request | 51.4 ± 2.8 | 49.0 – 54.4 | 154.6 ± 8.2 | 262 |
| +20 ms | Direct, keep-alive | 78.9 ± 6.1 | 74.2 – 85.8 | 101.2 ± 7.9 | 8 |
| +20 ms | Proxy cache hits, keep-alive | 2753.4 ± 627.5 | 2379.5 – 3477.8 | 3.0 ± 0.6 | 8 |
| +100 ms | Direct, new connection per request | 21.8 ± 1.3 | 20.4 – 23.1 | 363.1 ± 21.1 | 116 |
| +100 ms | Direct, keep-alive | 34.1 ± 3.9 | 29.8 – 37.0 | 235.3 ± 27.8 | 8 |
| +100 ms | Proxy cache hits, keep-alive | 2739.5 ± 416.3 | 2496.6 – 3220.2 | 3.0 ± 0.4 | 8 |
| +200 ms | Direct, new connection per request | 12.9 ± 1.1 | 11.7 – 13.7 | 610.8 ± 63.4 | 71 |
| +200 ms | Direct, keep-alive | 22.8 ± 1.2 | 21.5 – 23.8 | 343.3 ± 14.7 | 8 |
| +200 ms | Proxy cache hits, keep-alive | 3398.1 ± 21.5 | 3381.7 – 3422.4 | 2.3 ± 0.0 | 8 |
