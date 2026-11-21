#!/usr/bin/env bash
# scripts/topo_up.sh - Construct 5-namespace routed telemedicine topology
set -euo pipefail

# Require root
if [ "$(id -u)" -ne 0 ]; then
    echo "Error: topo_up.sh must be run as root (or via sudo)." >&2
    exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Ensure clean slate first
bash "${SCRIPT_DIR}/topo_down.sh"

echo "Creating namespaces: client, proxy, r1, r2, server..."
for ns in client proxy r1 r2 server; do
    ip netns add "$ns"
    ip netns exec "$ns" ip link set lo up
done

# -------------------------------------------------------------
# Subnet A: 10.0.1.0/24 (Client: 10.0.1.2, Proxy: 10.0.1.3, R1: 10.0.1.1 on br-a)
# -------------------------------------------------------------
echo "Configuring Subnet A (10.0.1.0/24)..."

# Create bridge inside r1
ip netns exec r1 ip link add name br-a type bridge
ip netns exec r1 ip addr add 10.0.1.1/24 dev br-a
ip netns exec r1 ip link set br-a up

# Veth pair: client <-> r1
ip link add veth-c-r1 type veth peer name veth-r1-c
ip link set veth-c-r1 netns client
ip link set veth-r1-c netns r1

ip netns exec client ip addr add 10.0.1.2/24 dev veth-c-r1
ip netns exec client ip link set veth-c-r1 up
ip netns exec client ip route add default via 10.0.1.1 dev veth-c-r1

ip netns exec r1 ip link set veth-r1-c master br-a
ip netns exec r1 ip link set veth-r1-c up

# Veth pair: proxy <-> r1
ip link add veth-p-r1 type veth peer name veth-r1-p
ip link set veth-p-r1 netns proxy
ip link set veth-r1-p netns r1

ip netns exec proxy ip addr add 10.0.1.3/24 dev veth-p-r1
ip netns exec proxy ip link set veth-p-r1 up
ip netns exec proxy ip route add default via 10.0.1.1 dev veth-p-r1

ip netns exec r1 ip link set veth-r1-p master br-a
ip netns exec r1 ip link set veth-r1-p up

# -------------------------------------------------------------
# Subnet B: 10.0.2.0/30 Transit Link (R1: 10.0.2.1, R2: 10.0.2.2)
# -------------------------------------------------------------
echo "Configuring Subnet B Transit (10.0.2.0/30)..."
ip link add veth-r1-r2 type veth peer name veth-r2-r1
ip link set veth-r1-r2 netns r1
ip link set veth-r2-r1 netns r2

ip netns exec r1 ip addr add 10.0.2.1/30 dev veth-r1-r2
ip netns exec r1 ip link set veth-r1-r2 up

ip netns exec r2 ip addr add 10.0.2.2/30 dev veth-r2-r1
ip netns exec r2 ip link set veth-r2-r1 up

# -------------------------------------------------------------
# Subnet C: 10.0.3.0/24 (R2: 10.0.3.1, Server: 10.0.3.2)
# -------------------------------------------------------------
echo "Configuring Subnet C (10.0.3.0/24)..."
ip link add veth-r2-s type veth peer name veth-s-r2
ip link set veth-r2-s netns r2
ip link set veth-s-r2 netns server

ip netns exec r2 ip addr add 10.0.3.1/24 dev veth-r2-s
ip netns exec r2 ip link set veth-r2-s up

ip netns exec server ip addr add 10.0.3.2/24 dev veth-s-r2
ip netns exec server ip link set veth-s-r2 up
ip netns exec server ip route add default via 10.0.3.1 dev veth-s-r2

# -------------------------------------------------------------
# Routing, Sysctl & Firewall configuration on Routers
# -------------------------------------------------------------
echo "Enabling IP forwarding and static routes on R1 and R2..."

# Router 1
ip netns exec r1 sysctl -q -w net.ipv4.ip_forward=1
ip netns exec r1 sysctl -q -w net.ipv4.conf.all.rp_filter=0
ip netns exec r1 sysctl -q -w net.ipv4.conf.default.rp_filter=0
ip netns exec r1 sysctl -q -w net.ipv4.conf.br-a.rp_filter=0
ip netns exec r1 sysctl -q -w net.ipv4.conf.veth-r1-r2.rp_filter=0
ip netns exec r1 ip route add 10.0.3.0/24 via 10.0.2.2 dev veth-r1-r2
ip netns exec r1 iptables -P FORWARD ACCEPT 2>/dev/null || true

# Router 2
ip netns exec r2 sysctl -q -w net.ipv4.ip_forward=1
ip netns exec r2 sysctl -q -w net.ipv4.conf.all.rp_filter=0
ip netns exec r2 sysctl -q -w net.ipv4.conf.default.rp_filter=0
ip netns exec r2 sysctl -q -w net.ipv4.conf.veth-r2-r1.rp_filter=0
ip netns exec r2 sysctl -q -w net.ipv4.conf.veth-r2-s.rp_filter=0
ip netns exec r2 ip route add 10.0.1.0/24 via 10.0.2.1 dev veth-r2-r1
ip netns exec r2 iptables -P FORWARD ACCEPT 2>/dev/null || true

# Disable checksum offload on virtual interfaces to avoid bad packet drops
for item in "client:veth-c-r1" "proxy:veth-p-r1" "r1:veth-r1-c" "r1:veth-r1-p" "r1:veth-r1-r2" "r2:veth-r2-r1" "r2:veth-r2-s" "server:veth-s-r2"; do
    ns="${item%%:*}"
    dev="${item##*:}"
    ip netns exec "$ns" ethtool -K "$dev" rx off tx off 2>/dev/null || true
done

echo "Topology setup successfully."
