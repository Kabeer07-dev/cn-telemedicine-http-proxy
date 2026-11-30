# Complete User & Operator Guide: Low-Bandwidth Telemedicine HTTP/1.1 System

This guide covers everything you need to run, test, and evaluate the CS3001 Computer Networks Project: **HTTP/1.1 Server and Caching Proxy for Low-Bandwidth Telemedicine (Persistent Connections & Conditional GET)**.

---

## 1. System Overview & Architecture

This project is an end-to-end network testbed designed to simulate a rural clinic communicating with a central hospital datacenter across high-latency, lossy WAN links. It is implemented purely using **Python standard library raw sockets** (no web frameworks like Flask, FastAPI, or Django).

### Topology Diagram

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
                           | [Linux tc netem RTT/2 egress delay + optional loss]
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

---

## 2. How to Run

### Method A: Quick Local Host Run (No `sudo` / No Virtual Namespaces)
This is the easiest way to inspect and interact with the full web GUI directly in your host browser.

#### 1. Start the Origin Hospital Server
```bash
python3 -m src.server.server --bind 127.0.0.1 --port 8001
```
*(If port 8001 is in use, supply any available port with `--port <PORT>`)*

#### 2. Start the Clinic Caching Proxy
```bash
python3 -m src.proxy.proxy --listen 127.0.0.1:8080 --upstream 127.0.0.1:8001 --policy honor
```

#### 3. Open the Web GUI in your Browser
- **Via Caching Proxy (Full Experience):** [http://localhost:8080/dashboard](http://localhost:8080/dashboard) or [http://localhost:8080/](http://localhost:8080/)
- **Direct Origin Server (Bypassing Proxy):** [http://localhost:8001/dashboard](http://localhost:8001/dashboard)

---

### Method B: Full Linux Network Namespaces (Course Project Testbed)
Simulates realistic clinic and hospital networks separated by a router WAN with configurable latency and packet loss.

#### 1. Create the Virtual Topology
```bash
sudo make topo-up
```
This script creates 5 network namespaces (`client`, `proxy`, `r1`, `r2`, `server`), sets up veth pairs, creates bridge `br-a`, assigns CIDRs, and adds static routes.

#### 2. Configure WAN Latency & Loss (e.g. 100 ms RTT)
```bash
sudo bash scripts/set_wan.sh 100 0
```
*(Syntax: `set_wan.sh <RTT_ms> <loss_percentage>`, e.g., `set_wan.sh 200 2` for 200 ms RTT and 2% loss)*

#### 3. Start Server & Proxy inside their Namespaces
```bash
# Terminal 1: Hospital Origin Server
sudo ip netns exec server python3 -m src.server.server --bind 10.0.3.2 --port 8000

# Terminal 2: Clinic Caching Proxy
sudo ip netns exec proxy python3 -m src.proxy.proxy --listen 10.0.1.3:8080 --upstream 10.0.3.2:8000 --policy honor
```

#### 4. Open the Browser
- **Option 1 (Browser inside client namespace):**
  ```bash
  sudo -E ip netns exec client google-chrome http://10.0.1.3:8080/dashboard
  # or firefox
  sudo -E ip netns exec client firefox http://10.0.1.3:8080/dashboard
  ```
- **Option 2 (Host browser access):**
  Route Subnet A traffic to the bridge:
  ```bash
  sudo ip route add 10.0.1.0/24 dev br-a
  ```
  Then open [http://10.0.1.3:8080/dashboard](http://10.0.1.3:8080/dashboard) in your browser.

#### 5. Teardown Topology
```bash
sudo make topo-down
```

---

### Method C: Automated 10-Step Interactive Live Demonstration
Runs a step-by-step benchmark and verification sequence:
```bash
bash demo/live_demo.sh
```
*(Use `bash demo/live_demo.sh --no-pause` for automated non-interactive execution).*

---

## 3. Comprehensive Feature Catalog

### 🏥 1. Telemedicine Web Portal GUI
- **Location:** `src/server/data/dashboard.html`
- **Responsive Healthcare Interface:** Designed for rural clinic workstations. Features clinic status badges, doctor profiles, clinical service cards, patient guides, appointment booking forms, and medical report panels.
- **Dynamic Slot Feeds:** Loads real-time clinic doctor schedules from `/api/slots.json`.
- **Live Cache Indicators:** Displays dynamic `X-Cache` badge indicators directly on the webpage (e.g., `HIT`, `MISS`, `REVALIDATED-304`).

### 📅 2. Specialist Consultation Booking (`POST /appointment`)
- Users select a doctor, select an available time slot, and submit the form.
- The browser dispatches a raw HTTP `POST` with JSON payload.
- **Cache Invalidation & Bypass:** The proxy detects non-idempotent methods (`POST`), immediately forwards the request upstream with `X-Cache: BYPASS`, and prevents stale or incorrect booking states.
- Returns a confirmation ID (`APT-<patient_id>-<hash>`) with timestamped confirmation.

### 🔒 3. Confidential Medical Records (`GET /patient/report/123`)
- Queries patient vital signs (blood pressure, heart rate, SpO2) and clinical diagnosis.
- **Strict Privacy Enforcement:** The origin server emits `Cache-Control: private, no-store`.
- The caching proxy marks the response `X-Cache: PRIVATE-NOBYPASS` and never saves medical records to the cache store, ensuring HIPAA/GDPR compliance.

### ⚡ 4. Persistent Connections (`Keep-Alive`) & TCP Optimizations
- **Single Connection Reuse:** Eliminates repeated 3-way TCP handshakes and slow-start overheads on multi-object page loads.
- **`TCP_NODELAY = 1`:** Explicitly set on server, proxy, and client sockets to disable Nagle's algorithm.
- **Single `sendall()` Framing:** Response headers and body bytes are serialized into a single memory buffer before transmission, avoiding 40 ms TCP Delayed-ACK stalls.

### 🔄 5. Conditional GET & Cache Revalidation
- **ETag & Last-Modified:** Origin server automatically generates strong SHA-256 ETags and RFC-compliant HTTP timestamps.
- **Conditional Validation (`If-None-Match` / `If-Modified-Since`):** Returns `304 Not Modified` across the WAN transit link when an asset has not changed, transferring zero body bytes and saving critical bandwidth.
- **Upstream Connection Pooling:** `src/proxy/upstream_pool.py` manages persistent pools of idle sockets to the origin server.

### 🛡️ 6. Multiple Caching Policies
The proxy supports three configurable operational modes via `--policy`:
1. `honor` *(Default)*: Respects origin `max-age` directives. Serves cached objects immediately if fresh without contacting upstream. Revalidates stale assets with conditional GET.
2. `revalidate-always`: Always performs a conditional GET (`If-None-Match`) upstream to ensure absolute freshness before serving.
3. `no-cache`: Pure transparent proxy pass-through baseline.

### 🤖 7. Offline AI Proxy Decision Explainer
- **Location:** `explainer/explain.py`
- Explains proxy decisions (`HIT`, `MISS`, `REVALIDATED-304`, `PRIVATE-NOBYPASS`) in receptionist-friendly plain English.
- Connects to local Ollama (`phi3:mini`) if running, or seamlessly falls back to a deterministic template-based explainer.
- **Example Usage:**
  ```bash
  python3 explainer/explain.py --decision HIT --last 1
  python3 explainer/explain.py --url /patient/report/123 --last 1
  ```

### 📊 8. Automated Benchmarking & Plotting
- **Matrix Runner:** `python3 -m benchmarks.run_matrix` runs 60 test combinations across direct non-persistent, direct persistent, proxy cold, proxy warm (`honor`), and proxy warm (`revalidate-always`) over multiple latency/loss tiers (0ms, 50ms, 100ms, 200ms, 2% loss).
- **Visualization:** `python3 -m benchmarks.plot_results` generates latency comparisons and WAN byte savings plots saved into `results/plots/`.

---

## 4. Key Endpoints & Telemetry URLs

| URL Path | Method | Description | Cache Behavior |
| :--- | :--- | :--- | :--- |
| `/dashboard` or `/` | `GET`, `HEAD` | Main Telemedicine Web Portal | `public, max-age=300` |
| `/appointment` | `POST` | Patient doctor booking | `no-store, no-cache` (BYPASS) |
| `/patient/report/123` | `GET` | Patient vital records | `private, no-store` (PRIVATE-NOBYPASS) |
| `/api/slots.json` | `GET` | Doctor consultation slots | `public, max-age=10` (Frequent revalidation) |
| `/api/clinic.json` | `GET` | Clinic network metadata | `public, max-age=300` |
| `/api/announcements.json` | `GET` | Clinic bulletins | `public, max-age=300` |
| `/static/css/*`, `/static/js/*` | `GET` | Portal stylesheets & scripts | `public, max-age=300` |
| `/static/images/*` | `GET` | Doctor portraits & service icons | `public, max-age=3600` |
| `/_stats` | `GET` | Origin server runtime stats | `no-cache, no-store` |
| `/_proxy/stats` | `GET` | Proxy cache hit-rate & byte telemetry | Proxy internal endpoint |
| `/_proxy/reset` | `POST` | Clears proxy cache store & counters | Proxy internal endpoint |

---

## 5. Troubleshooting & Tips

- **Port in use (`Address already in use`):**  
  Terminate old processes:
  ```bash
  sudo pkill -f src.server.server
  sudo pkill -f src.proxy.proxy
  ```
- **Namespaces already exist (`File exists`):**  
  Run `sudo make topo-down` before running `sudo make topo-up`.
- **Viewing Proxy Logs in Real Time:**  
  ```bash
  tail -f logs/proxy_decisions.jsonl
  ```
- **Inspecting Headers in Terminal:**  
  ```bash
  curl -i http://localhost:8080/dashboard
  ```
