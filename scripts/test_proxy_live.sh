#!/usr/bin/env bash
# scripts/test_proxy_live.sh - Live integration test of Caching Proxy from client namespace
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

# Ensure topology is active
if ! ip netns list | grep -qw proxy; then
    bash "${SCRIPT_DIR}/topo_up.sh"
fi

# Ensure static content fixtures are generated
python3 "${SCRIPT_DIR}/gen_content.py"

mkdir -p "${ROOT_DIR}/logs"

# Kill any existing server or proxy processes
pkill -f "src.server.server" 2>/dev/null || true
pkill -f "src.proxy.proxy" 2>/dev/null || true

# Set WAN RTT to 100 ms on transit link
echo "Setting WAN Transit Link RTT to 100ms..."
bash "${SCRIPT_DIR}/set_wan.sh" 100

# Start server in namespace 'server'
echo "Starting Origin Server in namespace 'server' on 10.0.3.2:8000..."
ip netns exec server python3 -m src.server.server --bind 10.0.3.2 --port 8000 > "${ROOT_DIR}/logs/server.stdout.log" 2>&1 &
SERVER_PID=$!

# Start proxy in namespace 'proxy'
echo "Starting Caching Proxy in namespace 'proxy' on 10.0.1.3:8080..."
ip netns exec proxy python3 -m src.proxy.proxy --listen 10.0.1.3:8080 --upstream 10.0.3.2:8000 --policy honor --upstream-mode persistent > "${ROOT_DIR}/logs/proxy.stdout.log" 2>&1 &
PROXY_PID=$!

cleanup() {
    echo -e "\nStopping server and proxy processes..."
    kill "$PROXY_PID" 2>/dev/null || true
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$PROXY_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT

sleep 1.5

echo -e "\n========================================================"
echo "1. CURL GET /dashboard (1st Request: Cache MISS across WAN)"
echo "========================================================"
ip netns exec client curl -sv http://10.0.1.3:8080/dashboard

echo -e "\n========================================================"
echo "2. CURL GET /dashboard (2nd Request: Cache HIT Local Subnet A)"
echo "========================================================"
ip netns exec client curl -sv http://10.0.1.3:8080/dashboard

echo -e "\n========================================================"
echo "3. CURL GET /static/images/doctors/dr1.jpg (Doctor Photo)"
echo "========================================================"
ip netns exec client curl -sv -o /dev/null http://10.0.1.3:8080/static/images/doctors/dr1.jpg

echo -e "\n========================================================"
echo "4. CURL GET /patient/report/123 (Private Uncacheable Report)"
echo "========================================================"
ip netns exec client curl -sv http://10.0.1.3:8080/patient/report/123

echo -e "\n========================================================"
echo "5. CURL GET /_proxy/stats (Proxy Telemetry)"
echo "========================================================"
ip netns exec client curl -sv http://10.0.1.3:8080/_proxy/stats

echo -e "\n========================================================"
echo "6. Proxy JSONL Decision Log Sample (logs/proxy_decisions.jsonl)"
echo "========================================================"
tail -n 6 "${ROOT_DIR}/logs/proxy_decisions.jsonl"
