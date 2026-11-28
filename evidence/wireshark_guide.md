# Wireshark Analysis Guide: CS3001 Project 20 PCAP Captures

Location: `evidence/pcap/` (all recorded at **100 ms RTT**).

---

## 1. Exact Wireshark Setup: Decode Port 8000 as HTTP

The origin server listens on **TCP port 8000** (not port 80). To ensure Wireshark dissects every request and `304 Not Modified` response cleanly:

1. Open the `.pcap` file in Wireshark (`File -> Open`).
2. Select any TCP packet involving port `8000`.
3. Right-click the packet and choose **Decode As...** (or menu **Analyze -> Decode As...**).
4. Click **+** (if no entry exists), set:
   - **Field**: `TCP port`
   - **Value**: `8000`
   - **Current**: `HTTP`
5. Click **OK**.

Command-line equivalent using `tshark`:
```bash
tshark -r evidence/pcap/proxy_warm_revalidate_100ms.pcap -d tcp.port==8000,http
```

---

## 2. Capture Artifacts Overview

| File | Capture Point | Policy / Mode | Verified `tshark` Counts |
| :--- | :--- | :--- | :--- |
| `nonpersistent_100ms.pcap` | `client:veth-c-r1` | Direct Non-Persistent | 21 SYNs, 21 `GET`, 21 `200 OK` |
| `persistent_100ms.pcap` | `client:veth-c-r1` | Direct Persistent | 1 SYN, 18 `GET`, 17 `200 OK` (tail truncated in matrix run) |
| `proxy_cold_100ms.pcap` | `r1:veth-r1-r2` (WAN) | Proxy Cold (`honor`) | 1 SYN, 21 `GET`, 21 `200 OK` |
| `proxy_warm_honor_100ms.pcap` | `r1:veth-r1-r2` (WAN) | Proxy Warm (`honor`) | 0 SYNs (reused), 1 `GET` (`/api/slots.json`), 1 `304 Not Modified` |
| `proxy_warm_revalidate_100ms.pcap` | `r1:veth-r1-r2` (WAN) | Proxy Warm (`revalidate-always`) | 0 SYNs (reused), 21 `GET`, 21 `304 Not Modified` |

---

## 3. Display Filters & Screenshot Checklist

### A. Non-Persistent Mode (21 TCP Handshakes)
- **File**: `evidence/pcap/nonpersistent_100ms.pcap`
- **Display Filter**:
  ```text
  tcp.flags.syn==1 && tcp.flags.ack==0
  ```
- **What to Screenshot**:
  - The packet list showing **21 `SYN` packets** from `10.0.1.2` to `10.0.3.2:8000` with 21 distinct client ephemeral source ports (one full TCP 3-way handshake per object).

### B. Persistent Mode (1 TCP Handshake, Reused Stream)
- **File**: `evidence/pcap/persistent_100ms.pcap`
- **Display Filter (Handshakes)**:
  ```text
  tcp.flags.syn==1 && tcp.flags.ack==0
  ```
- **Display Filter (Single Stream)**:
  ```text
  tcp.stream eq 0
  ```
- **What to Screenshot**:
  - First apply `tcp.flags.syn==1 && tcp.flags.ack==0` to show **exactly 1 `SYN` packet**.
  - Then apply `tcp.stream eq 0` (or `tcp.stream eq 0 && http`) to show sequential `GET` and `HTTP/1.1 200 OK` exchanges all sharing the same TCP stream and port pair.

### C. Proxy Warm — Honor Policy (1 WAN Revalidation Only)
- **File**: `evidence/pcap/proxy_warm_honor_100ms.pcap`
- **Display Filter**:
  ```text
  http.response.code==304
  ```
  (Or clear filter to show all 4 packets across the entire page load.)
- **What to Screenshot**:
  - Clear the filter (or use `tcp.stream eq 0`) to show all **4 packets** crossing Subnet B: `GET /api/slots.json` (with `If-None-Match`), `HTTP/1.1 304 Not Modified`, and TCP ACKs — proving the 20 cached static assets generated **zero WAN traffic** and **0 new SYNs**.

### D. Proxy Warm — Revalidate-Always Policy (21 Conditional GETs -> 304)
- **File**: `evidence/pcap/proxy_warm_revalidate_100ms.pcap`
- **Display Filter**:
  ```text
  http.response.code==304
  ```
- **What to Screenshot**:
  - The packet list showing **21 `HTTP/1.1 304 Not Modified` responses** from `10.0.3.2:8000` to `10.0.1.3` (status bar showing `Displayed: 21`), confirming headers-only conditional validation over the reused upstream TCP stream (`tcp.stream eq 0`).
