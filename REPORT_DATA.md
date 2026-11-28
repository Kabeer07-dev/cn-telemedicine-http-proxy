# CS3001 Project 20 — Verified Report Data (`REPORT_DATA.md`)

All figures below are copied verbatim from empirical outputs in `results/summary.md`, `results/analysis.md`, `results/wan_bytes.md`, and `evidence/pcap_verification.md`.

---

## 1. Experimental Conditions & Methodological Caveats

- **Workload**: Telemedicine `/dashboard` (1 HTML document + 20 embedded static/API objects = **21 sequential HTTP/1.1 requests**, ~1.2 MB total payload).
- **Sample Size**: **`n = 3` runs per `(condition x mode)` cell** (60 total runs, interleaved across rounds 1–3). Sample standard deviations (`n - 1`) are therefore rough variability estimates.
- **2% Per-Direction Loss Caveat**: `tc netem` applies `2%` loss independently on **each** egress interface of the transit link (`r1:veth-r1-r2` and `r2:veth-r2-r1`), producing roughly **~4% round-trip packet loss** (`1 - 0.98^2 = 3.96%`). Under this condition, Direct Non-Persistent (`20,194–27,299 ms`) and Direct Persistent (`21,342–27,449 ms`) page-load ranges overlap heavily due to TCP timeout/retransmission variance.
- **Warm-Honor RTT Model (`~1 RTT`, not `0 RTT`)**: Although 20 static assets are served locally from proxy memory on Subnet A (`< 1 ms`), `/api/slots.json` carries `Cache-Control: no-cache`, forcing 1 conditional GET (`REVALIDATED-304`) over the WAN. Theoretical lower bound for Proxy Warm (Honor) is therefore **1 RTT** (e.g., `131.38 ms` at 100 ms RTT, `253.08 ms` at 200 ms RTT), not `0 RTT`.

---

## 2. Page Load Time, Theory Comparison & Speedups (`results/summary.md` & `results/analysis.md`)

| Condition (Measured RTT) | Mode | Runs | PLT Mean ± SD (ms) | Min–Max (ms) | Theory (ms) | Over Theory | Conns | `X-Cache` per Load | Speedup vs. Non-Persistent | Speedup vs. Persistent |
| :--- | :--- | :---: | :--- | :--- | ---: | ---: | :---: | :--- | ---: | ---: |
| **City Clinic (20ms RTT)** | Direct Non-Persistent | 3 | `1451.68 ± 66.21` | `1396–1525` | 867 | +67% | 21 | `-` | 1.00x | - |
| **City Clinic (20ms RTT)** | Direct Persistent | 3 | `624.90 ± 12.23` | `616–639` | 454 | +38% | 1 | `-` | 2.32x (57% less) | 1.00x |
| **City Clinic (20ms RTT)** | Proxy Cold | 3 | `655.25 ± 35.47` | `619–689` | 454 | +44% | 1 | `MISS: 21` | 2.22x (55% less) | - |
| **City Clinic (20ms RTT)** | Proxy Warm (Honor) | 3 | `56.67 ± 1.17` | `56–58` | 21 | +174% | 1 | `HIT: 20, REVALIDATED-304: 1` | **25.62x** (96% less) | **11.0x** |
| **City Clinic (20ms RTT)** | Proxy Warm (Revalidate) | 3 | `542.45 ± 33.41` | `504–565` | 434 | +25% | 1 | `REVALIDATED-304: 21` | 2.68x (63% less) | - |
| **Regional Town (100ms RTT)** | Direct Non-Persistent | 3 | `6910.03 ± 209.28` | `6676–7078` | 4233 | +63% | 21 | `-` | 1.00x | - |
| **Regional Town (100ms RTT)** | Direct Persistent | 3 | `2665.47 ± 102.16` | `2602–2783` | 2217 | +20% | 1 | `-` | 2.59x (61% less) | 1.00x |
| **Regional Town (100ms RTT)** | Proxy Cold | 3 | `2747.21 ± 31.89` | `2711–2770` | 2217 | +24% | 1 | `MISS: 21` | 2.52x (60% less) | - |
| **Regional Town (100ms RTT)** | Proxy Warm (Honor) | 3 | `131.38 ± 5.20` | `126–135` | 101 | +30% | 1 | `HIT: 20, REVALIDATED-304: 1` | **52.59x** (98% less) | **20.3x** |
| **Regional Town (100ms RTT)** | Proxy Warm (Revalidate) | 3 | `2263.56 ± 28.51` | `2243–2296` | 2116 | +7% | 1 | `REVALIDATED-304: 21` | 3.05x (67% less) | - |
| **Remote Village (200ms RTT)** | Direct Non-Persistent | 3 | `13295.81 ± 119.53` | `13158–13373` | 8430 | +58% | 21 | `-` | 1.00x | - |
| **Remote Village (200ms RTT)** | Direct Persistent | 3 | `5310.06 ± 5.19` | `5306–5316` | 4415 | +20% | 1 | `-` | 2.50x (60% less) | 1.00x |
| **Remote Village (200ms RTT)** | Proxy Cold | 3 | `5300.64 ± 118.83` | `5163–5372` | 4415 | +20% | 1 | `MISS: 21` | 2.51x (60% less) | - |
| **Remote Village (200ms RTT)** | Proxy Warm (Honor) | 3 | `253.08 ± 40.00` | `222–298` | 201 | +26% | 1 | `HIT: 20, REVALIDATED-304: 1` | **52.54x** (98% less) | **21.0x** |
| **Remote Village (200ms RTT)** | Proxy Warm (Revalidate) | 3 | `4340.90 ± 9.61` | `4333–4352` | 4215 | +3% | 1 | `REVALIDATED-304: 21` | 3.06x (67% less) | - |
| **Remote Village + Loss (200ms, 2% Loss)** | Direct Non-Persistent | 3 | `23642.26 ± 3557.30` | `20194–27299` | 8433 | +180% | 21 | `-` | 1.00x (CV 15%) | - |
| **Remote Village + Loss (200ms, 2% Loss)** | Direct Persistent | 3 | `23978.46 ± 3137.73` | `21342–27449` | 4417 | +443% | 1 | `-` | 0.99x (-1%, CV 13%) | 1.00x |
| **Remote Village + Loss (200ms, 2% Loss)** | Proxy Cold | 3 | `21761.88 ± 1807.38` | `19761–23275` | 4417 | +393% | 1 | `MISS: 21` | 1.09x (8% less, CV 8%) | - |
| **Remote Village + Loss (200ms, 2% Loss)** | Proxy Warm (Honor) | 3 | `242.50 ± 7.63` | `236–251` | 201 | +21% | 1 | `HIT: 20, REVALIDATED-304: 1` | **97.50x** (99% less, CV 3%) | **98.9x** |
| **Remote Village + Loss (200ms, 2% Loss)** | Proxy Warm (Revalidate) | 3 | `4362.50 ± 29.05` | `4343–4396` | 4216 | +3% | 1 | `REVALIDATED-304: 21` | 5.42x (82% less, CV 1%) | - |

---

## 3. ApacheBench Keep-Alive Throughput (`ab -n 200 -c 1` on `/static/css/style.css`)

| Latency Tier | Non-KeepAlive (req/s) | Non-KeepAlive Rate | KeepAlive (req/s) | KeepAlive Rate | KeepAlive Speedup |
| :--- | ---: | ---: | ---: | ---: | ---: |
| **City Clinic (20ms RTT)** | 22.45 req/s | 18.72 KB/s | 43.94 req/s | 38.22 KB/s | **1.96x** |
| **Regional Town (100ms RTT)** | 4.89 req/s | 4.08 KB/s | 9.64 req/s | 8.38 KB/s | **1.97x** |
| **Remote Village (200ms RTT)** | 2.47 req/s | 2.06 KB/s | 4.88 req/s | 4.24 KB/s | **1.98x** |
| **Remote Village + Loss (200ms RTT, 2% Loss)** | 2.04 req/s | 1.70 KB/s | 4.42 req/s | 3.84 KB/s | **2.17x** |

---

## 4. Per-Load WAN Bytes & Savings (`results/wan_bytes.md`)

| Mode | WAN Bytes Transferred (1 Load) | Client Bytes Received (Subnet A) | Bytes Saved per Load | WAN Reduction vs. Direct Persistent |
| :--- | ---: | ---: | ---: | ---: |
| **Direct Non-Persistent** | 1,225,535 B | 1,225,535 B | 0 B | 0.06% less |
| **Direct Persistent** | 1,226,275 B | 1,226,275 B | 0 B | Baseline |
| **Proxy Cold** | 1,226,312 B | 1,226,601 B | 0 B | -0.003% |
| **Proxy Warm (Honor)** | **366 B** | 1,226,592 B | **1,218,872 B** | **99.97%** (`3,350x` less) |
| **Proxy Warm (Revalidate)** | **7,650 B** | 1,226,832 B | **1,218,872 B** | **99.38%** (`160.3x` less) |

*Note: Proxy `hit_ratio` and `bytes_saved` inside `results/raw/*.json` and `results/summary.md` reflect cumulative `/_proxy/stats` counters across runs (`2,437,744 B` and `66.7%` for Warm Honor; `50.0%` for Warm Revalidate), whereas `x_cache_distribution` and the table above are strictly per 21-request load.*

---

## 5. PCAP Verification Summary (`evidence/pcap_verification.md`, 100 ms RTT)

| PCAP File | Interface | Packets | TCP SYNs | `GET` | `200 OK` | `304 Not Modified` |
| :--- | :--- | ---: | ---: | ---: | ---: | ---: |
| `evidence/pcap/nonpersistent_100ms.pcap` | `client:veth-c-r1` | 1,350 | 21 | 21 | 21 | 0 |
| `evidence/pcap/persistent_100ms.pcap` | `r1:veth-r1-r2` | 1,028 | 1 | 21 | 21 | 0 |
| `evidence/pcap/proxy_cold_100ms.pcap` | `r1:veth-r1-r2` | 1,031 | 1 | 21 | 21 | 0 |
| `evidence/pcap/proxy_warm_honor_100ms.pcap` | `r1:veth-r1-r2` | 4 | 0 | 1 | 0 | 1 |
| `evidence/pcap/proxy_warm_revalidate_100ms.pcap` | `r1:veth-r1-r2` | 45 | 0 | 21 | 0 | 21 |

Note: nonpersistent_100ms.pcap was captured on the client-side link by the benchmark harness; all other captures were taken on the transit link. SYN and request counts are identical on either link.

---

## 6. Plots & Evidence Paths

- **Plots (`results/plots/`)**:
  - `results/plots/plt_vs_rtt.png` — Page Load Time vs. Measured RTT (log scale, ±1 SD vs. RTT theory)
  - `results/plots/connections.png` — Client TCP connections per page load at 100 ms RTT (`21` vs. `1`)
  - `results/plots/loss_comparison.png` — Effect of 2% per-direction packet loss at 200 ms RTT
- **Evidence (`evidence/`)**:
  - `evidence/pcap/*.pcap` — All 5 packet captures at 100 ms RTT
  - `evidence/pcap_verification.md` — `tshark` counts & recapture root-cause explanation
  - `evidence/wireshark_guide.md` — Decode-As & Wireshark display filter screenshot guide
  - `evidence/routing/` — `ip addr`, `ip route`, `ping`, and `traceroute` snapshots across all 5 namespaces
