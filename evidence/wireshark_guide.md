# Wireshark Analysis Guide: CS3001 Project 20 PCAP Captures
Location: `evidence/pcap/`

This guide explains how to inspect the generated `.pcap` packet captures recorded during the benchmark runs at **100 ms RTT**.

---

## 1. Capture Artifacts Overview

All captures are recorded on the routed virtual interfaces inside the testbed (`veth-c-r1` in `client` or `veth-r1-r2` on transit `r1`):

| File Name | Interface / Subnet | Target Scenario | Key Behavioral Observation |
| :--- | :--- | :--- | :--- |
| `nonpersistent_100ms.pcap` | Client (`veth-c-r1`) | Direct Server Access | 21 distinct TCP 3-way handshakes (`SYN`, `SYN-ACK`, `ACK`), one per object. |
| `persistent_100ms.pcap` | Client (`veth-c-r1`) | Direct Server Access | Exactly 1 TCP handshake, followed by 21 sequential HTTP request/response exchanges on a single TCP stream. |
| `proxy_cold_100ms.pcap` | Transit (`veth-r1-r2`) | Proxy Upstream Fill | Proxy establishing persistent upstream connection to fetch assets on cold cache. |
| `proxy_warm_honor_100ms.pcap` | Transit (`veth-r1-r2`) | Cache Policy: Honor | **Zero WAN traffic** for cached static assets; only `/api/slots.json` revalidates. |
| `proxy_warm_revalidate_100ms.pcap` | Transit (`veth-r1-r2`) | Policy: Revalidate | Origin server returns `304 Not Modified` across transit link for all valid cache entries. |

---

## 2. Wireshark Display Filters & Screenshots

### A. Non-Persistent HTTP/1.0 Connection Overhead
* **File**: `evidence/pcap/nonpersistent_100ms.pcap`
* **Goal**: Prove that 21 separate TCP connections are opened to fetch 21 objects.
* **Wireshark Display Filter**:
  ```text
  tcp.flags.syn == 1 && tcp.flags.ack == 0
  ```
* **What to Screenshot**:
  * Packet list showing **21 SYN packets** with incrementing client source ports connecting to destination port 8000.
* **Follow-up Filter (HTTP Teardown)**:
  ```text
  http.request.line matches "Connection: close" || http.response.line matches "Connection: close"
  ```
  Demonstrates that each connection closes immediately upon completing a single transaction.

---

### B. Persistent HTTP/1.1 Sequential Keep-Alive
* **File**: `evidence/pcap/persistent_100ms.pcap`
* **Goal**: Prove that all 21 objects are retrieved sequentially over a single TCP connection.
* **Wireshark Display Filter**:
  ```text
  tcp.stream eq 0
  ```
* **What to Screenshot**:
  * Sequence view: Initial 3-way handshake (`SYN` $\rightarrow$ `SYN-ACK` $\rightarrow$ `ACK`), followed by alternating `GET /dashboard`, `HTTP 200`, `GET /static/css/style.css`, `HTTP 200`, etc., all sharing the same source/destination port pair.
* **Flow Graph / TCP Time-Sequence**:
  * Go to **Statistics $\rightarrow$ Flow Graph $\rightarrow$ TCP Flows**.
  * Shows single persistent pipeline with $1\text{ RTT}$ per sequential object.

---

### C. Proxy Cache Hit Isolation (Subnet B Transit Link)
* **File**: `evidence/pcap/proxy_warm_honor_100ms.pcap`
* **Goal**: Prove bandwidth conservation across the low-bandwidth WAN.
* **Wireshark Display Filter**:
  ```text
  ip.addr == 10.0.2.2 && http
  ```
* **What to Screenshot**:
  * The absence of packet traffic across the transit link for the 20 static objects.
  * Only `/api/slots.json` appears with an `If-None-Match` header.

---

### D. Upstream Conditional GET & 304 Not Modified
* **File**: `evidence/pcap/proxy_warm_revalidate_100ms.pcap`
* **Goal**: Prove proxy revalidation semantics.
* **Wireshark Display Filter**:
  ```text
  http.response.code == 304
  ```
* **What to Screenshot**:
  * The stream of `HTTP/1.1 304 Not Modified` responses received from `10.0.3.2:8000` with 0 body bytes transferred.
