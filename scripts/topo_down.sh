#!/usr/bin/env bash
# scripts/topo_down.sh - Tear down network namespaces and virtual interfaces
set -euo pipefail

echo "Tearing down CS3001 network topology..."

# Kill any running python server/proxy processes inside namespaces
pkill -f "src.server.server" 2>/dev/null || true
pkill -f "src.proxy.proxy" 2>/dev/null || true

NAMESPACES=("client" "proxy" "r1" "r2" "server")

for ns in "${NAMESPACES[@]}"; do
    if ip netns list | grep -qw "$ns"; then
        echo "Deleting network namespace: $ns"
        ip netns del "$ns" 2>/dev/null || true
    fi
done

# Clean up any leftover veth or bridge interfaces in root namespace
LEFTOVER_DEVS=("br-a" "veth-c-r1" "veth-r1-c" "veth-p-r1" "veth-r1-p" "veth-r1-r2" "veth-r2-r1" "veth-r2-s" "veth-s-r2")
for dev in "${LEFTOVER_DEVS[@]}"; do
    if ip link show "$dev" >/dev/null 2>&1; then
        echo "Deleting leftover interface: $dev"
        ip link del "$dev" 2>/dev/null || true
    fi
done

echo "Topology teardown complete."
