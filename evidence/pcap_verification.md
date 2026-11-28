# PCAP Verification Report (100 ms RTT)

Verified using `tshark` on `evidence/pcap/*_100ms.pcap` with both plain HTTP dissection and forced decoding (`-d tcp.port==8000,http`).

## 1. Summary Verification Table

| PCAP File | Capture Interface | Total Packets | TCP SYNs (`syn==1 && ack==0`) | HTTP `GET` (`-d tcp.port==8000,http`) | `200 OK` | `304 Not Modified` | Timed Run JSON (`100ms_*_run1.json`) | Status |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: | :--- | :--- |
| `nonpersistent_100ms.pcap` | `client:veth-c-r1` | 1,350 | 21 | 21 | 21 | 0 | 21 conns, 21x `200` | Verified |
| `persistent_100ms.pcap` | `r1:veth-r1-r2` | 1028 | 1 | 21 | 21 | 0 | 1 conn, 21x `200` | Recaptured & Verified |
| `proxy_cold_100ms.pcap` | `r1:veth-r1-r2` | 1,031 | 1 | 21 | 21 | 0 | 1 conn, 21x `MISS` (`200`) | Verified |
| `proxy_warm_honor_100ms.pcap` | `r1:veth-r1-r2` | 4 | 0 | 1 | 0 | 1 | 1 conn, 20x `HIT`, 1x `REVALIDATED-304` | Recaptured & Verified |
| `proxy_warm_revalidate_100ms.pcap` | `r1:veth-r1-r2` | 45 | 0 | 21 | 0 | 21 | 1 conn, 21x `REVALIDATED-304` | Recaptured & Verified |

Note: nonpersistent_100ms.pcap was captured on the client-side link by the benchmark harness; all other captures were taken on the transit link. SYN and request counts are identical on either link.

## 2. Root Cause of Earlier `proxy_warm_*` Discrepancy (0 and 20 vs. 1 and 21)

When inspected before recapture, forced decoding (`-d tcp.port==8000,http`) returned the exact same counts as plain `tshark` (0 x `304` in `proxy_warm_honor_100ms.pcap` and 20 x `304` in `proxy_warm_revalidate_100ms.pcap`), ruling out port decoding as the cause.

Packet-by-packet inspection (`tshark -r ... -d tcp.port==8000,http` and `capinfos`) showed the cause was **capture-window / stdio buffer truncation**:
- `benchmarks/run_matrix.py` launched `tcpdump` without `-U` (packet-buffered output), waited only `0.5 s` after the client exited, and sent `SIGTERM`.
- In the original `proxy_warm_honor_100ms.pcap`, only **1 packet** was flushed (`capture duration: 0.000000 s`: `GET /api/slots.json`), missing the `304 Not Modified` reply arriving ~100 ms later.
- In the original `proxy_warm_revalidate_100ms.pcap`, **42 packets** were flushed (`capture duration: 2.191051 s`), ending on the 21st `GET /static/js/telemed.js` and missing its final `304 Not Modified` reply.
- Similarly, the original `persistent_100ms.pcap` ended on frame 1062 (`GET /api/clinic.json`) before the final few packets flushed.

## 3. Recapture Verification (`persistent`, `proxy_warm_honor` and `proxy_warm_revalidate`)

Both `proxy_warm_honor_100ms.pcap` and `proxy_warm_revalidate_100ms.pcap` were recaptured at 100 ms RTT (`--keepalive-timeout 60`, warm-up load before `tcpdump -U` on `r1:veth-r1-r2`, timed load, `2 s` wait, `SIGINT`):
- `proxy_warm_honor_100ms.pcap`: **4 packets**, **0 SYNs** (pooled upstream connection reused), **1 `GET`** (`/api/slots.json`), **1 `304 Not Modified`**, **0 `200 OK`** — matching the 20 local `HIT` + 1 WAN `REVALIDATED-304` behavior.
- `proxy_warm_revalidate_100ms.pcap`: **45 packets**, **0 SYNs** (pooled upstream connection reused), **21 `GET`**, **21 `304 Not Modified`**, **0 `200 OK`** — matching the 21 WAN `REVALIDATED-304` behavior.
- `persistent_100ms.pcap`: **1028** packets, **1 SYN**, **21 `GET`**, **21 `200 OK`**, **0 `304`** (recaptured at 100 ms RTT with `tcpdump -U` on `r1:veth-r1-r2`, 2 s wait before stopping), matching 1 TCP connection carrying all 21 requests.