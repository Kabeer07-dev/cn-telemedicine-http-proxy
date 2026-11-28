# Per-Load WAN Bytes & Bandwidth Savings (`results/wan_bytes.md`)

Computed directly from `logs/proxy_decisions.jsonl` (summing `upstream_bytes` and `bytes_saved` across isolated 21-request timed loads) and `results/raw/*.json` (`bytes_received` for direct client-to-server modes).

## 1. Per-Load WAN Traffic Table (`/dashboard` + 20 Embedded Objects = 21 Requests)

| Mode | Policy / Connection | WAN Bytes Transferred (1 Load) | Client Bytes Received (Subnet A) | Bytes Saved per Load | WAN Reduction vs. Direct Persistent | `X-Cache` Breakdown (per Load) |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| **Direct Non-Persistent** | 21 TCP connections | 1,225,535 B | 1,225,535 B | 0 B | 0.06% less (no `Keep-Alive` header) | N/A (direct) |
| **Direct Persistent** | 1 TCP connection | 1,226,275 B | 1,226,275 B | 0 B | Baseline (1.00x) | N/A (direct) |
| **Proxy Cold** | `honor` (cold cache) | 1,226,312 B | 1,226,601 B | 0 B | -0.003% (+37 B upstream headers) | `MISS`: 21 |
| **Proxy Warm (Honor)** | `honor` (warm cache) | **366 B** | 1,226,592 B* | **1,218,872 B** | **99.97%** (**3,350x** less WAN traffic) | `HIT`: 20, `REVALIDATED-304`: 1 |
| **Proxy Warm (Revalidate)** | `revalidate-always` | **7,650 B** | 1,226,832 B | **1,218,872 B** | **99.38%** (**160.3x** less WAN traffic) | `REVALIDATED-304`: 21 |

*\*Note: Client bytes received in `200ms_loss2` Proxy Warm (Honor) averaged `1,226,606 B` due to extra digit(s) in `Age` headers.*

## 2. Important Measurement Notes

1. **Cumulative vs. Per-Load Counters in `results/raw/*.json`**:
   - In `benchmarks/run_matrix.py`, `bytes_saved` and `cache_hit_ratio` in `results/raw/*.json` (and `results/summary.md` / `results/summary.csv`) were read from `GET /_proxy/stats`, which reports **cumulative** counters since the last `POST /_proxy/reset` (e.g., `2,437,744 B` saved and `66.7%` hit ratio for `proxy_warm_honor`, and `50.0%` hit ratio for `proxy_warm_revalidate` due to the preceding warm-up load).
   - By contrast, `x_cache_distribution` in `results/raw/*.json` and the per-request `upstream_bytes` and `bytes_saved` fields in `logs/proxy_decisions.jsonl` are strictly **per load** (one 21-request page load).
2. **Why `bytes_saved` is `1,218,872 B` for both Warm Honor and Warm Revalidate**:
   - `src/proxy/proxy.py` records `bytes_saved = len(cached.body)` on both `HIT` and `REVALIDATED-304` (because the full object body is spared from crossing the WAN in both cases).
   - The `upstream_bytes` column in `logs/proxy_decisions.jsonl` captures the actual HTTP response bytes sent by the origin server over Subnet B: **366 B** (a single `304 Not Modified` header block for `/api/slots.json`) in Warm Honor, versus **7,650 B** (21 `304 Not Modified` header blocks) in Warm Revalidate.
