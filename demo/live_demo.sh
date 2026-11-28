#!/usr/bin/env bash
# demo/live_demo.sh - Interactive ~5-minute live demonstration of CS3001 Project 20
# Usage:
#   bash demo/live_demo.sh            # Interactive (press Enter between steps)
#   bash demo/live_demo.sh --no-pause # Non-interactive run
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "$ROOT_DIR"

NO_PAUSE=0
if [ "${1:-}" = "--no-pause" ] || [ "${1:-}" = "-y" ]; then
    NO_PAUSE=1
fi

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
    SUDO="sudo"
fi

SRV_PID=""
PXY_PID=""
BACKUP_CSS=""

cleanup() {
    echo ""
    echo "[cleanup] Stopping background server/proxy and restoring WAN/content..."
    if [ -n "$PXY_PID" ]; then
        $SUDO kill "$PXY_PID" 2>/dev/null || true
    fi
    if [ -n "$SRV_PID" ]; then
        $SUDO kill "$SRV_PID" 2>/dev/null || true
    fi
    $SUDO pkill -f "src.proxy.proxy" 2>/dev/null || true
    $SUDO pkill -f "src.server.server" 2>/dev/null || true
    $SUDO bash scripts/set_wan.sh --clear >/dev/null 2>&1 || true
    if [ -n "$BACKUP_CSS" ] && [ -f "$BACKUP_CSS" ]; then
        cp "$BACKUP_CSS" src/server/data/static/css/style.css
        rm -f "$BACKUP_CSS"
    fi
    echo "[cleanup] Done."
}
trap cleanup EXIT INT TERM

pause_step() {
    local title="$1"
    echo ""
    echo "================================================================================"
    echo "  $title"
    echo "================================================================================"
    if [ "$NO_PAUSE" -eq 0 ]; then
        read -r -p "Press [Enter] to execute this step..." _
    fi
}

start_proxy_policy() {
    local policy="$1"
    if [ -n "$PXY_PID" ]; then
        $SUDO kill "$PXY_PID" 2>/dev/null || true
        PXY_PID=""
    fi
    $SUDO pkill -f "src.proxy.proxy" 2>/dev/null || true
    sleep 0.4
    $SUDO ip netns exec proxy python3 -m src.proxy.proxy \
        --listen 10.0.1.3:8080 --upstream 10.0.3.2:8000 \
        --policy "$policy" --upstream-mode persistent --keepalive-timeout 60 \
        >logs/demo_proxy.log 2>&1 &
    PXY_PID=$!
    sleep 1.2
}

# ------------------------------------------------------------------------------
# Step 1: Topology, Routing & Traceroute
# ------------------------------------------------------------------------------
pause_step "STEP 1/10: Network Namespaces, R1 Routing Table, and Client->Server Traceroute"
if ! $SUDO ip netns list | grep -qw "server"; then
    echo "Topology not up; bringing up via scripts/topo_up.sh..."
    $SUDO bash scripts/topo_up.sh
fi
echo "--- ip netns list ---"
$SUDO ip netns list
echo "--- ip route (r1) ---"
$SUDO ip netns exec r1 ip route
echo "--- traceroute (client -> 10.0.3.2) ---"
$SUDO ip netns exec client traceroute -n -w 2 -q 1 10.0.3.2

# ------------------------------------------------------------------------------
# Step 2: Configure 200 ms WAN & Start Server + Proxy (honor)
# ------------------------------------------------------------------------------
pause_step "STEP 2/10: Set WAN RTT to 200 ms and Start Server & Proxy (--keepalive-timeout 60)"
$SUDO bash scripts/set_wan.sh 200 0

$SUDO pkill -f "src.server.server" 2>/dev/null || true
$SUDO pkill -f "src.proxy.proxy" 2>/dev/null || true
sleep 0.3

$SUDO ip netns exec server python3 -m src.server.server \
    --bind 10.0.3.2 --port 8000 --keepalive-timeout 60 \
    >logs/demo_server.log 2>&1 &
SRV_PID=$!
sleep 1.2
echo "Origin server started (PID $SRV_PID) on 10.0.3.2:8000 (--keepalive-timeout 60)"

start_proxy_policy "honor"
echo "Caching proxy started (PID $PXY_PID) on 10.0.1.3:8080 (--policy honor, --keepalive-timeout 60)"

# ------------------------------------------------------------------------------
# Step 3: Direct Non-Persistent Load (21 TCP connections)
# ------------------------------------------------------------------------------
pause_step "STEP 3/10: Direct Non-Persistent Load (21 separate TCP connections)"
$SUDO ip netns exec client python3 -m src.client.client \
    --mode nonpersistent --target 10.0.3.2:8000 --timeout 45

# ------------------------------------------------------------------------------
# Step 4: Direct Persistent Load (1 TCP connection)
# ------------------------------------------------------------------------------
pause_step "STEP 4/10: Direct Persistent Load (1 reused TCP connection, faster)"
$SUDO ip netns exec client python3 -m src.client.client \
    --mode persistent --target 10.0.3.2:8000 --timeout 45

# ------------------------------------------------------------------------------
# Step 5: Proxy Cold then Warm (honor)
# ------------------------------------------------------------------------------
pause_step "STEP 5/10: Proxy Cold vs. Warm (policy=honor -> 20 HITs + 1 REVALIDATED-304)"
$SUDO ip netns exec client curl -s -X POST http://10.0.1.3:8080/_proxy/reset >/dev/null
echo "--- [5a] Proxy Cold Load ---"
$SUDO ip netns exec client python3 -m src.client.client \
    --mode proxy --target 10.0.1.3:8080 --timeout 45
echo ""
echo "--- [5b] Proxy Warm Load (honor) ---"
$SUDO ip netns exec client python3 -m src.client.client \
    --mode proxy --target 10.0.1.3:8080 --timeout 45

# ------------------------------------------------------------------------------
# Step 6: Switch Proxy to revalidate-always (304s)
# ------------------------------------------------------------------------------
pause_step "STEP 6/10: Switch Proxy to --policy revalidate-always (Conditional GET -> 304s)"
start_proxy_policy "revalidate-always"
echo "Warming cache under revalidate-always..."
$SUDO ip netns exec client python3 -m src.client.client \
    --mode proxy --target 10.0.1.3:8080 --timeout 45 >/dev/null
echo "--- Proxy Warm Load (revalidate-always: expect 21x REVALIDATED-304) ---"
$SUDO ip netns exec client python3 -m src.client.client \
    --mode proxy --target 10.0.1.3:8080 --timeout 45

# ------------------------------------------------------------------------------
# Step 7: Mutate One Static File -> 1 REVALIDATED-200 + 20 REVALIDATED-304
# ------------------------------------------------------------------------------
pause_step "STEP 7/10: Mutate static/css/style.css -> Reload (1 REVALIDATED-200 + 20x 304)"
BACKUP_CSS="$(mktemp)"
cp src/server/data/static/css/style.css "$BACKUP_CSS"
python3 scripts/mutate_content.py static/css/style.css
$SUDO ip netns exec client python3 -m src.client.client \
    --mode proxy --target 10.0.1.3:8080 --timeout 45

# ------------------------------------------------------------------------------
# Step 8: Private Patient Report Never Cached (PRIVATE-NOBYPASS twice)
# ------------------------------------------------------------------------------
pause_step "STEP 8/10: Request /patient/report/123 Twice (PRIVATE-NOBYPASS both times)"
for attempt in 1 2; do
    echo "--- Request #$attempt to /patient/report/123 ---"
    $SUDO ip netns exec client curl -s -i http://10.0.1.3:8080/patient/report/123 | grep -iE "^(HTTP/|X-Cache:|Cache-Control:|Content-Length:)" || true
done

# ------------------------------------------------------------------------------
# Step 9: Offline AI Explainer (HIT, REVALIDATED-304, PRIVATE-NOBYPASS)
# ------------------------------------------------------------------------------
pause_step "STEP 9/10: Offline Explainer (HIT, REVALIDATED-304, and /patient/report/123)"
echo "--- Explaining a Cache HIT ---"
python3 explainer/explain.py --decision HIT --last 1
echo ""
echo "--- Explaining a Conditional Revalidation (REVALIDATED-304) ---"
python3 explainer/explain.py --decision REVALIDATED-304 --last 1
echo ""
echo "--- Explaining Private Patient Report (/patient/report/123) ---"
python3 explainer/explain.py --url /patient/report/123 --last 1

# ------------------------------------------------------------------------------
# Step 10: tcpdump / Wireshark Filter Hints
# ------------------------------------------------------------------------------
pause_step "STEP 10/10: tcpdump & Wireshark Inspection Hints"
cat <<'EOF'
Capture on transit link (r1:veth-r1-r2) or client (client:veth-c-r1):
  sudo ip netns exec r1 tcpdump -U -i veth-r1-r2 -s 0 -w capture.pcap tcp port 8000

Wireshark Setup:
  Right-click any port-8000 packet -> Decode As... -> TCP port 8000 -> HTTP
  (tshark equivalent: tshark -r evidence/pcap/proxy_warm_revalidate_100ms.pcap -d tcp.port==8000,http)

Key Display Filters:
  1) New TCP connections (21 in non-persistent, 1 in persistent):
       tcp.flags.syn==1 && tcp.flags.ack==0
  2) Conditional GET 304 Not Modified responses across WAN:
       http.response.code==304
  3) Single persistent TCP stream:
       tcp.stream eq 0

See evidence/wireshark_guide.md for exact screenshot targets.
EOF
