# Network & Software Architecture Documentation
CS3001 Computer Networks — Project No. 20: Telemedicine HTTP/1.1 Server & Caching Proxy

## 1. Topological Layout

The testbed models a low-bandwidth, high-latency telemedicine link connecting a remote rural clinic to a central hospital data center. It consists of five isolated Linux network namespaces interconnected via virtual Ethernet (`veth`) pairs, a software bridge, and static routing.

```text
+-------------------------------------------------------------------------------+
| CLINIC (Subnet A: 10.0.1.0/24)                                                |
|                                                                               |
|  +-------------------+              +-------------------+                     |
|  | Client Namespace  |              |  Proxy Namespace  |                     |
|  | 10.0.1.2/24       |              |  10.0.1.3/24      |                     |
|  | dev: veth-c-r1    |              |  dev: veth-p-r1   |                     |
|  +---------+---------+              +---------+---------+                     |
|            |                                  |                               |
|            +-----------------+  +-------------+                               |
|                              |  |                                             |
|                     +--------+--+--------+                                    |
|                     | Bridge: br-a       |                                    |
|                     | 10.0.1.1/24        |                                    |
|                     | Router 1 (r1)      |                                    |
+---------------------+--------+-----------+------------------------------------+
                               |
                               | Subnet B (Transit: 10.0.2.0/30)
                               | [tc netem delay RTT/2, optional loss/rate]
                               |
+---------------------+--------+-----------+------------------------------------+
| HOSPITAL WAN        | 10.0.2.1/30 (r1)   |                                    |
|                     | veth-r1-r2         |                                    |
|                             |            |                                    |
|                             |            |                                    |
|                     | veth-r2-r1         |                                    |
|                     | 10.0.2.2/30 (r2)   |                                    |
|                     | Router 2 (r2)      |                                    |
|                     +--------+-----------+                                    |
|                              |                                                |
|                              | Subnet C (10.0.3.0/24)                         |
|                              | (r2: 10.0.3.1/24, dev: veth-r2-s)              |
|                              |                                                |
|                     +--------+-----------+                                    |
|                     | Server Namespace   |                                    |
|                     | 10.0.3.2:8000      |                                    |
|                     | dev: veth-s-r2     |                                    |
|                     +--------------------+                                    |
| HOSPITAL DATA CENTER                                                          |
+-------------------------------------------------------------------------------+
```

---

## 2. Subnet Allocation & IP Plan

| Subnet | CIDR | Purpose | Nodes & Addresses |
| :--- | :--- | :--- | :--- |
| **Subnet A** | `10.0.1.0/24` | Clinic Local Area Network | `r1` (`br-a`): `10.0.1.1`<br>`client`: `10.0.1.2`<br>`proxy`: `10.0.1.3` |
| **Subnet B** | `10.0.2.0/30` | Rural WAN Transit Link | `r1` (`veth-r1-r2`): `10.0.2.1`<br>`r2` (`veth-r2-r1`): `10.0.2.2` |
| **Subnet C** | `10.0.3.0/24` | Central Hospital Data Center | `r2` (`veth-r2-s`): `10.0.3.1`<br>`server`: `10.0.3.2` |

---

## 3. Routing Tables & Traffic Control

* **`client` / `proxy`**: default route `via 10.0.1.1`
* **`r1`**: `10.0.1.0/24 dev br-a`, `10.0.2.0/30 dev veth-r1-r2`, static `10.0.3.0/24 via 10.0.2.2 dev veth-r1-r2`, `ip_forward=1`
* **`r2`**: `10.0.2.0/30 dev veth-r2-r1`, `10.0.3.0/24 dev veth-r2-s`, static `10.0.1.0/24 via 10.0.2.1 dev veth-r2-r1`, `ip_forward=1`
* **`server`**: default route `via 10.0.3.1`
* **`tc netem`**: applied symmetrically on `r1:veth-r1-r2` and `r2:veth-r2-r1` egress (`RTT/2` delay + optional per-direction loss). Clinic LAN (`Subnet A`) has zero netem delay.

---

## 4. File-to-Objective Mapping

| Project Objective | Implementing File(s) | Key Responsibilities |
| :--- | :--- | :--- |
| Raw-socket HTTP/1.1 framing & parser | `src/common/http_parser.py`, `src/common/socket_utils.py` | Request/response parsing, `Content-Length` / `304` / `HEAD` body rules, `TCP_NODELAY=1`, contiguous `sendall()` |
| Structured JSONL telemetry | `src/common/logger.py` | Thread-safe logging to `logs/server_access.jsonl` and `logs/proxy_decisions.jsonl` |
| Multi-threaded HTTP/1.1 origin server | `src/server/server.py` | Fixed thread pool, bounded queue, persistent `Keep-Alive`, `--keepalive-timeout`, `/_stats` |
| Telemedicine routes & Conditional GET | `src/server/routing.py` | `/dashboard` + 20 assets, SHA-256 `ETag`, `Last-Modified`, `If-None-Match` > `If-Modified-Since` -> `304`, `/patient/report/123` (`private, no-store`), `POST /appointment`, `301`/`404` |
| Caching forward proxy & policies | `src/proxy/proxy.py`, `src/proxy/cache_store.py`, `src/proxy/upstream_pool.py` | `honor` / `revalidate-always` / `no-cache`, LRU cache store, hop-by-hop stripping, `Via` & `X-Cache` headers, pooled persistent upstream sockets, `/_proxy/stats` & `/_proxy/reset` |
| Page-load benchmark client | `src/client/client.py`, `src/client/metrics.py` | HTML asset extraction (21 total requests), `nonpersistent` / `persistent` / `proxy` modes, per-object & PLT metrics |
| Linux namespace & WAN emulation | `scripts/topo_up.sh`, `scripts/topo_down.sh`, `scripts/set_wan.sh`, `scripts/verify_topo.sh`, `scripts/check_env.sh` | 5-namespace topology, bridge, static routes, symmetric `tc netem` shaping |
| Benchmark matrix & statistical analysis | `benchmarks/run_matrix.py`, `analysis/analyze.py` | 60-run interleaved matrix + `ab` throughput, sample std dev, RTT theory comparison, Matplotlib plots |
| Content mutation & live demo | `scripts/mutate_content.py`, `demo/live_demo.sh` | Origin file mutation for `REVALIDATED-200` invalidation test; 10-step interactive demonstration |
| Offline AI decision explainer | `explainer/explain.py` | Deterministic fact extraction + local Ollama (`phi3:mini`, `localhost:11434`) with `[template mode]` fallback |
| Compliance & unit test suites | `tests/test_http_parser.py`, `tests/test_server_compliance.py`, `tests/test_proxy_caching.py`, `tests/test_client.py`, `tests/test_explainer.py` | End-to-end verification of HTTP/1.1 compliance, caching policies, client metrics, and explainer |

---

## 5. Request Flows

1. **Direct Non-Persistent (`--mode nonpersistent`)**: Client opens a new TCP connection (`SYN -> SYN-ACK -> ACK`) to `10.0.3.2:8000` across `r1 -> r2` for each of the 21 objects (`Connection: close`), incurring `2 RTT` per object + TCP slow-start resets (`42 RTT` lower bound).
2. **Direct Persistent (`--mode persistent`)**: Client opens 1 TCP connection (`1 RTT`) to `10.0.3.2:8000` and fetches all 21 objects sequentially (`Connection: keep-alive`), totaling `22 RTT` lower bound.
3. **Proxy Cold (`--policy honor`, empty cache)**: Client connects over Subnet A (`<1 ms`) to `10.0.1.3:8080`; proxy opens 1 pooled persistent connection to `10.0.3.2:8000` across Subnet B, caches cacheable `200 OK` assets, and returns `X-Cache: MISS`.
4. **Proxy Warm Honor (`--policy honor`, warm cache)**: 20 static assets (`max-age=30..300`) are served from proxy memory on Subnet A (`X-Cache: HIT`, `0` WAN bytes). Only `/api/slots.json` (`Cache-Control: no-cache`) triggers a conditional GET over the reused upstream socket (`X-Cache: REVALIDATED-304`, `366 B` WAN, `~1 RTT`).
5. **Proxy Warm Revalidate (`--policy revalidate-always`)**: All 21 cached objects send `If-None-Match` / `If-Modified-Since` across the reused upstream socket (`X-Cache: REVALIDATED-304`, `7,650 B` headers only, `~21 RTT`); any mutated file receives `200 OK` (`X-Cache: REVALIDATED-200`).
6. **Private & Uncacheable Requests**: `GET /patient/report/123` (`Cache-Control: private, no-store`) always forwards to origin (`X-Cache: PRIVATE-NOBYPASS`) and is never stored. `POST /appointment` always forwards (`X-Cache: BYPASS`).

---

## 6. Proxy Cache-Decision Flowchart

```mermaid
flowchart TD
    A["Incoming Client Request"] --> B{"Method is GET or HEAD?"}
    B -- No --> C["Forward Upstream -> X-Cache: BYPASS"]
    B -- Yes --> D{"Policy == no-cache?"}
    D -- Yes --> C
    D -- No --> E["Lookup URL in CacheStore"]
    E --> F{"Entry in Cache?"}
    F -- No --> G["Fetch from Origin via UpstreamPool"]
    G --> H{"Status == 200?"}
    H -- No --> C
    H -- Yes --> I{"Cache-Control has private or no-store?"}
    I -- Yes --> J["Return Response -> X-Cache: PRIVATE-NOBYPASS"]
    I -- No --> K["Store in LRU Cache -> X-Cache: MISS"]
    F -- Yes --> L{"Policy == honor AND entry.is_fresh?"}
    L -- Yes --> M["Serve from Memory (0 WAN bytes) -> X-Cache: HIT"]
    L -- No --> N["Send Conditional GET (If-None-Match / If-Modified-Since)"]
    N --> O{"Origin Status?"}
    O -- "304 Not Modified" --> P["Refresh Metadata & Serve Cached Body -> X-Cache: REVALIDATED-304"]
    O -- "200 OK" --> Q["Update CacheStore & Serve New Body -> X-Cache: REVALIDATED-200"]
    O -- "Other" --> C
```
