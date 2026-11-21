# Empirical Benchmark & Experimental Data Log
CS3001 Computer Networks — Project No. 20

## 1. Network Baseline Verification (Phase 1)

### Transit Subnet B RTT Verification (Client to Server: 10.0.1.2 -> 10.0.3.2)
* Local Subnet A (Client -> Proxy `10.0.1.3`):
  * **Measured Average RTT**: `0.210 ms` (No netem traversal)
* WAN Default (Unshaped):
  * **Measured Average RTT**: `0.381 ms`
* Scenario 1 (City Clinic / Low WAN latency):
  * **Target RTT**: `20.0 ms` ($\text{delay } 10\text{ ms on } R_1 \text{ and } R_2$)
  * **Measured Average RTT**: `20.464 ms` ($0\%$ loss)
* Scenario 2 (Regional Town / Medium WAN latency):
  * **Target RTT**: `100.0 ms` ($\text{delay } 50\text{ ms on } R_1 \text{ and } R_2$)
  * **Measured Average RTT**: `100.470 ms` ($0\%$ loss)
* Scenario 3 (Remote Village / High WAN latency):
  * **Target RTT**: `200.0 ms` ($\text{delay } 100\text{ ms on } R_1 \text{ and } R_2$)
  * **Measured Average RTT**: `200.790 ms` ($0\%$ loss)
* Bonus Scenario (High Latency + Loss):
  * **Target RTT**: `200.0 ms` with `2%` packet loss per direction
  * **Measured Average RTT**: `200.735 ms`

---

## 2. Experimental Benchmark Matrix (To be filled in Phase 4)

| Scenario / RTT | Mode | Run 1 PLT (s) | Run 2 PLT (s) | Run 3 PLT (s) | Mean PLT (s) | Std Dev | Conn Count | Bytes Saved | Hit Ratio |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **20 ms** | Non-Persistent | TBD | TBD | TBD | TBD | TBD | 21 | 0 B | 0% |
| **20 ms** | Persistent (Keep-Alive) | TBD | TBD | TBD | TBD | TBD | 1 | 0 B | 0% |
| **20 ms** | Proxy Cold | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **20 ms** | Proxy Warm-Fresh | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **20 ms** | Proxy Warm-304 | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **100 ms** | Non-Persistent | TBD | TBD | TBD | TBD | TBD | 21 | 0 B | 0% |
| **100 ms** | Persistent (Keep-Alive) | TBD | TBD | TBD | TBD | TBD | 1 | 0 B | 0% |
| **100 ms** | Proxy Cold | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **100 ms** | Proxy Warm-Fresh | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **100 ms** | Proxy Warm-304 | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **200 ms** | Non-Persistent | TBD | TBD | TBD | TBD | TBD | 21 | 0 B | 0% |
| **200 ms** | Persistent (Keep-Alive) | TBD | TBD | TBD | TBD | TBD | 1 | 0 B | 0% |
| **200 ms** | Proxy Cold | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **200 ms** | Proxy Warm-Fresh | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **200 ms** | Proxy Warm-304 | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
| **200 ms (2% loss)** | Non-Persistent | TBD | TBD | TBD | TBD | TBD | 21 | 0 B | 0% |
| **200 ms (2% loss)** | Persistent (Keep-Alive) | TBD | TBD | TBD | TBD | TBD | 1 | 0 B | 0% |
| **200 ms (2% loss)** | Proxy Warm-Fresh | TBD | TBD | TBD | TBD | TBD | TBD | TBD | TBD |
