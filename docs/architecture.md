# Network Architecture Documentation
CS3001 Computer Networks — Project No. 20: Telemedicine HTTP/1.1 Server & Caching Proxy

## 1. Topological Layout

The testbed models a low-bandwidth, high-latency telemedicine link connecting a remote rural clinic to a central hospital data center. It consists of five isolated Linux network namespaces interconnected via virtual Ethernet (`veth`) pairs, a software bridge, and static routing.

```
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
|                     | 10.0.3.2/24        |                                    |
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

## 3. Routing Tables

* **`client`**:
  * Default route: `default via 10.0.1.1 dev veth-c-r1`
* **`proxy`**:
  * Default route: `default via 10.0.1.1 dev veth-p-r1`
* **`r1`**:
  * Directly connected: `10.0.1.0/24 dev br-a`
  * Directly connected: `10.0.2.0/30 dev veth-r1-r2`
  * Static route: `10.0.3.0/24 via 10.0.2.2 dev veth-r1-r2`
  * `net.ipv4.ip_forward = 1`
* **`r2`**:
  * Directly connected: `10.0.2.0/30 dev veth-r2-r1`
  * Directly connected: `10.0.3.0/24 dev veth-r2-s`
  * Static route: `10.0.1.0/24 via 10.0.2.1 dev veth-r2-r1`
  * `net.ipv4.ip_forward = 1`
* **`server`**:
  * Default route: `default via 10.0.3.1 dev veth-s-r2`

---

## 4. Traffic Control & Delay Injection

* Network emulator rules (`tc netem`) are **strictly isolated** to the transit link (Subnet B).
* Egress delay is split symmetrically: $\frac{\text{RTT}}{2}$ on `veth-r1-r2` in `r1` and $\frac{\text{RTT}}{2}$ on `veth-r2-r1` in `r2`.
* Client-to-proxy communication occurs locally over Subnet A via `br-a` and **does not** cross the transit link or incur netem delay ($\text{RTT} \approx 0.1\text{ ms}$).
