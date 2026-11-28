# CS3001 Computer Networks — Project No. 20
## HTTP/1.1 Server and Caching Proxy for Low-Bandwidth Telemedicine: Persistent Connections and Conditional GET

An end-to-end, reproducible Linux network-namespace testbed evaluating HTTP/1.1 persistent connections (`Keep-Alive`), conditional GET (`ETag` / `If-None-Match`, `Last-Modified` / `If-Modified-Since`, `304 Not Modified`), and forward proxy caching over emulated high-RTT / lossy WAN links connecting a rural clinic to a central hospital server. Built with **Python standard library raw sockets only** (no web frameworks).

---

## 1. Network Topology & Addressing

```text
+-------------------------------------------------------------------------------+
| CLINIC LAN (Subnet A: 10.0.1.0/24)                                            |
|                                                                               |
|  Client (10.0.1.2)                  Proxy (10.0.1.3:8080)                     |
|  dev: veth-c-r1                     dev: veth-p-r1                            |
|        |                                  |                                   |
|        +-----------------+  +-------------+                                   |
|                          |  |                                                 |
|                 +--------+--+--------+                                        |
|                 | Bridge: br-a       |                                        |
|                 | 10.0.1.1/24 (r1)   |                                        |
+-----------------+--------+-----------+----------------------------------------+
                           |
                           | Subnet B Transit (10.0.2.0/30)
                           | [tc netem RTT/2 egress delay + optional loss]
                           |
+-----------------+--------+-----------+----------------------------------------+
| HOSPITAL WAN    | 10.0.2.1/30 (r1)   |                                        |
|                 | veth-r1-r2         |                                        |
|                         |            |                                        |
|                 | veth-r2-r1         |                                        |
|                 | 10.0.2.2/30 (r2)   |                                        |
|                 +--------+-----------+                                        |
|                          |                                                    |
|                          | Subnet C (10.0.3.0/24)                             |
|                          |                                                    |
|                 +--------+-----------+                                        |
|                 | Server Namespace   |                                        |
|                 | 10.0.3.2:8000      |                                        |
|                 | dev: veth-s-r2     |                                        |
|                 +--------------------+                                        |
| HOSPITAL DATA CENTER                                                          |
+-------------------------------------------------------------------------------+
```

| Namespace | Interface(s) | IP Address / CIDR | Role |
| :--- | :--- | :--- | :--- |
| `client` | `veth-c-r1` | `10.0.1.2/24` | Telemedicine client & benchmark runner |
| `proxy` | `veth-p-r1` | `10.0.1.3/24` | Clinic caching HTTP/1.1 proxy (`:8080`) |
| `r1` | `br-a` (`veth-r1-c`, `veth-r1-p`), `veth-r1-r2` | `10.0.1.1/24`, `10.0.2.1/30` | Clinic gateway router (`RTT/2` egress netem) |
| `r2` | `veth-r2-r1`, `veth-r2-s` | `10.0.2.2/30`, `10.0.3.1/24` | Hospital gateway router (`RTT/2` egress netem) |
| `server` | `veth-s-r2` | `10.0.3.2/24` | Hospital origin HTTP/1.1 server (`:8000`) |

---

## 2. Transport & Experiment Notes

- **`TCP_NODELAY = 1` & Single `sendall()` Framing**: Both `src/server/server.py`, `src/proxy/proxy.py`, and `src/client/client.py` set `TCP_NODELAY = 1` on all sockets and serialize each HTTP response head + body into a single `sendall()` buffer. This eliminates Nagle + TCP Delayed-ACK **40 ms** stalls per object.
- **`--keepalive-timeout 60`**: While the server and proxy code default to `5.0 s` idle keep-alive timeout (and `benchmarks/run_matrix.py` uses `35.0 s`), `--keepalive-timeout 60` is used for interactive experiments, demos, and PCAP verification so persistent connections remain open across multi-second pauses.

---

## 3. Setup & Reproducibility (`Makefile`)

Run inside Ubuntu / WSL2 with passwordless `sudo`:

```bash
make setup       # Check tools (ip, tc, tshark, tcpdump, ab, python3) & create dirs
make topo-up     # Create 5 namespaces, veth pairs, br-a bridge, and static routes
make verify-topo # Verify routing tables, pings, and traceroutes
make test        # Run pytest unit & compliance test suite
make server      # Start origin server in 'server' namespace (10.0.3.2:8000)
make proxy       # Start caching proxy in 'proxy' namespace (10.0.1.3:8080)
make run-all     # Execute full 60-run matrix (4 conditions x 5 modes x 3 runs)
make analyze     # Generate results/analysis.md and results/plots/*.png
make demo        # Interactive 10-step live demonstration (demo/live_demo.sh)
make explain ARGS="--last 1"  # Explain proxy decisions from logs/proxy_decisions.jsonl
make topo-down   # Tear down namespaces and veth interfaces cleanly
```

### Expected Outputs
- **100 ms RTT page load (`/dashboard` + 20 objects = 21 requests)**:
  - Direct Non-Persistent: `6910.03 ± 209.28 ms` (`21` TCP connections)
  - Direct Persistent: `2665.47 ± 102.16 ms` (`1` TCP connection)
  - Proxy Warm (`honor`): `131.38 ± 5.20 ms` (`20 HIT`, `1 REVALIDATED-304`, `366 B` WAN bytes)
  - Proxy Warm (`revalidate-always`): `2263.56 ± 28.51 ms` (`21 REVALIDATED-304`, `7,650 B` WAN bytes)
- **Generated artifacts**: `results/summary.md`, `results/summary.csv`, `results/analysis.md`, `results/wan_bytes.md`, `results/plots/*.png`, `evidence/pcap/*.pcap`, `evidence/pcap_verification.md`, and `REPORT_DATA.md`.

---

## 4. Troubleshooting

- **`tc netem` missing (`RTNETLINK answers: No such file or directory` / `Error: Specified qdisc kind is unknown`)**: Ensure kernel module `sch_netem` is loaded (`sudo modprobe sch_netem`). On WSL2, verify your kernel includes `CONFIG_NET_SCH_NETEM` via `bash scripts/check_env.sh`.
- **Stale namespaces or interfaces (`File exists`)**: Run `make topo-down` before `make topo-up` to remove leftover namespaces and `veth-*` / `br-a` devices.
- **Address / port already in use (`Address already in use`)**: Stop lingering processes with `sudo pkill -f src.server.server; sudo pkill -f src.proxy.proxy`.
- **CRLF line endings on `.sh` scripts (edited from Windows)**: If bash prints `\r: command not found`, normalize line endings with `sed -i 's/\r$//' scripts/*.sh demo/*.sh`.
- **Restyled `/dashboard` UI vs. `scripts/gen_content.py`**: `scripts/gen_content.py` regenerates the original deterministic placeholder HTML/CSS/images and would overwrite the restyled healthcare portal UI in `src/server/data/`. Re-apply the restyled UI with `python3 scripts/restyle_dashboard.py` (or revert to the backed-up baseline with `python3 scripts/restyle_dashboard.py --restore`).
