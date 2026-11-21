#!/usr/bin/env bash
# scripts/test_server_live.sh - Live integration test of HTTP server from client namespace
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

# Ensure topology is active
if ! ip netns list | grep -qw server; then
    bash "${SCRIPT_DIR}/topo_up.sh"
fi

# Ensure fixtures exist
python3 "${SCRIPT_DIR}/gen_content.py"

mkdir -p "${ROOT_DIR}/logs"

# Kill any existing server
pkill -f "src.server.server" 2>/dev/null || true

# Start server in namespace 'server'
echo "Starting server in namespace 'server' on 10.0.3.2:8000..."
ip netns exec server python3 -m src.server.server --bind 10.0.3.2 --port 8000 > "${ROOT_DIR}/logs/server.stdout.log" 2>&1 &
SERVER_PID=$!

cleanup() {
    echo -e "\nStopping server process..."
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT

sleep 1

echo -e "\n========================================================"
echo "1. CURL GET /dashboard (200 OK)"
echo "========================================================"
ip netns exec client curl -v http://10.0.3.2:8000/dashboard

echo -e "\n========================================================"
echo "2. CURL HEAD /dashboard (200 OK, Headers Only)"
echo "========================================================"
ip netns exec client curl -v -I http://10.0.3.2:8000/dashboard

echo -e "\n========================================================"
echo "3. CURL GET /old-portal (301 Redirect to /dashboard)"
echo "========================================================"
ip netns exec client curl -v http://10.0.3.2:8000/old-portal

echo -e "\n========================================================"
echo "4. CURL GET /doctors/retired.jpg (404 Not Found)"
echo "========================================================"
ip netns exec client curl -v http://10.0.3.2:8000/doctors/retired.jpg || true

echo -e "\n========================================================"
echo "5. CURL GET /patient/report/123 (200 OK, Private No-Store)"
echo "========================================================"
ip netns exec client curl -v http://10.0.3.2:8000/patient/report/123

echo -e "\n========================================================"
echo "6. CURL POST /appointment (200 OK, JSON Confirmation)"
echo "========================================================"
ip netns exec client curl -v -X POST -H "Content-Type: application/json" \
    -d '{"patient_id": "123", "doctor_id": "dr1", "slot": "09:00 AM"}' \
    http://10.0.3.2:8000/appointment

# Extract current strong ETag from dashboard
ETAG=$(ip netns exec client curl -s -I http://10.0.3.2:8000/dashboard | grep -i '^etag:' | tr -d '\r' | awk '{print $2}')

echo -e "\n========================================================"
echo "7. CURL Conditional GET with If-None-Match: $ETAG (304 Not Modified)"
echo "========================================================"
ip netns exec client curl -v -H "If-None-Match: $ETAG" http://10.0.3.2:8000/dashboard

echo -e "\n========================================================"
echo "8. CURL GET /_stats (Server Telemetry)"
echo "========================================================"
ip netns exec client curl -v http://10.0.3.2:8000/_stats

echo -e "\n========================================================"
echo "9. Server JSONL Telemetry Log Sample (logs/server_access.jsonl)"
echo "========================================================"
tail -n 8 "${ROOT_DIR}/logs/server_access.jsonl"
