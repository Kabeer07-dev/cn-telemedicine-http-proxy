# CS3001 Computer Networks — Project No. 20
## HTTP/1.1 Server and Caching Proxy for Low-Bandwidth Telemedicine: Persistent Connections and Conditional GET

An end-to-end, reproducible network engineering testbed evaluating HTTP/1.1 transport efficiency, persistent connections (keep-alive), and forward proxy caching over emulated slow WAN links connecting rural clinics to hospital data centers.

---

## 1. Network Topology & Emulation Architecture

The system uses 5 isolated Linux network namespaces interconnected with virtual Ethernet (`veth`) pairs, a software bridge, and kernel static routing:

```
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
                           | [tc netem RTT / 2 egress delay on each side]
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

## 2. Nagle's Algorithm & Delayed-ACK 40 ms Mitigation

### The Problem
When a server sends HTTP headers and body in separate `send()` syscalls over TCP, the interaction between Nagle's algorithm (`RFC 896`) and TCP Delayed-ACK (`RFC 1122`) causes severe latency spikes:
1. The client kernel delays sending an ACK for a solitary packet for up to **40 ms** (the delayed-ACK timer), hoping to piggyback the ACK on client data.
2. The sender's Nagle algorithm refuses to send the second partial packet until the outstanding unacknowledged byte has been ACKed.
3. This creates an artificial **40 ms dead-time stall** on every HTTP object fetched.

### The Mitigation in this Implementation
1. **`TCP_NODELAY` on All Sockets**:
   * Client sockets, origin server listening/worker sockets, and caching proxy listener and upstream pool sockets explicitly set:
     ```python
     sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
     ```
     This completely disables Nagle's algorithm, forcing packets to be dispatched immediately.
2. **Single Contiguous `sendall()`**:
   * Both `src.server.server` and `src.proxy.proxy` serialize response status line, headers, and body into a single contiguous byte buffer before invoking `sock.sendall(raw_bytes)`. This ensures atomic transmission at the TCP layer.

---

## 3. Quick Start & Reproducibility

```bash
# 1. Verify environment prerequisites (WSL2 / Linux kernel, tools)
make setup

# 2. Build network namespaces, veth interfaces, and static routing
make topo-up

# 3. Verify routing tables and traceroutes
make verify-topo

# 4. Run test suites
make test

# 5. Start server in 'server' namespace (Terminal 1)
make server

# 6. Start caching proxy in 'proxy' namespace (Terminal 2)
make proxy

# 7. Run page-load benchmark client in 'client' namespace (Terminal 3)
make client ARGS="--mode persistent --target 10.0.3.2:8000"

# 8. Teardown topology cleanly
make topo-down
```
