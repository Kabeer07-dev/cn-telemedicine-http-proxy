#!/usr/bin/env bash
# scripts/verify_topo.sh - Verify topology connectivity, routing, and traceroutes
# Saves evidence to evidence/routing/
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
EVIDENCE_DIR="${ROOT_DIR}/evidence/routing"

mkdir -p "${EVIDENCE_DIR}"

echo "============================================================"
echo "           CS3001 TOPOLOGY ROUTING & REACHABILITY           "
echo "============================================================"

NAMESPACES=("client" "proxy" "r1" "r2" "server")

echo -e "\n--- 1. IP Addresses and Interfaces per Namespace ---"
for ns in "${NAMESPACES[@]}"; do
    echo "[Namespace: $ns]"
    ip netns exec "$ns" ip -br addr show | tee "${EVIDENCE_DIR}/ip_addr_${ns}.txt"
done

echo -e "\n--- 2. Routing Tables per Namespace ---"
SUMMARY_ROUTE_FILE="${EVIDENCE_DIR}/routing_summary.txt"
rm -f "${SUMMARY_ROUTE_FILE}"

for ns in "${NAMESPACES[@]}"; do
    echo "==================== Routing: $ns ====================" | tee -a "${SUMMARY_ROUTE_FILE}"
    ip netns exec "$ns" ip route show | tee "${EVIDENCE_DIR}/routes_${ns}.txt" | tee -a "${SUMMARY_ROUTE_FILE}"
done

echo -e "\n--- 3. Local Subnet A Ping (Client -> Proxy: 10.0.1.3) ---"
ip netns exec client ping -c 3 -W 2 10.0.1.3 | tee "${EVIDENCE_DIR}/ping_client_proxy.txt"

echo -e "\n--- 4. End-to-End Ping across Transit Link (Client -> Server: 10.0.3.2) ---"
ip netns exec client ping -c 3 -W 3 10.0.3.2 | tee "${EVIDENCE_DIR}/ping_client_server.txt"

echo -e "\n--- 5. Proxy-to-Server Ping across Transit Link (Proxy -> Server: 10.0.3.2) ---"
ip netns exec proxy ping -c 3 -W 3 10.0.3.2 | tee "${EVIDENCE_DIR}/ping_proxy_server.txt"

echo -e "\n--- 6. Traceroute: Client -> Server (10.0.3.2) ---"
ip netns exec client traceroute -n -m 5 -q 1 10.0.3.2 | tee "${EVIDENCE_DIR}/traceroute_client_server.txt"

echo -e "\n--- 7. Traceroute: Proxy -> Server (10.0.3.2) ---"
ip netns exec proxy traceroute -n -m 5 -q 1 10.0.3.2 | tee "${EVIDENCE_DIR}/traceroute_proxy_server.txt"

echo -e "\n============================================================"
echo "Topology verification complete. Evidence saved in ${EVIDENCE_DIR}"
echo "============================================================"
