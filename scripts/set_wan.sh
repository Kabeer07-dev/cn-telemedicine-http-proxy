#!/usr/bin/env bash
# scripts/set_wan.sh - Configure WAN RTT, loss, and rate on Subnet B transit link
# Usage:
#   set_wan.sh <rtt_ms> [loss_pct] [rate_mbit]
#   set_wan.sh --clear
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Error: set_wan.sh must be run as root (or via sudo)." >&2
    exit 1
fi

if [ "${1:-}" = "--clear" ]; then
    echo "Clearing tc netem rules on transit link (Subnet B)..."
    ip netns exec r1 tc qdisc del dev veth-r1-r2 root 2>/dev/null || true
    ip netns exec r2 tc qdisc del dev veth-r2-r1 root 2>/dev/null || true
    echo "Transit link traffic control cleared to default."
    exit 0
fi

if [ -z "${1:-}" ]; then
    echo "Usage: $0 <rtt_ms> [loss_pct] [rate_mbit]"
    echo "       $0 --clear"
    exit 1
fi

RTT_MS="$1"
LOSS_PCT="${2:-0}"
RATE_MBIT="${3:-0}"

# Split RTT evenly across both egress interfaces: RTT / 2
HALF_RTT_MS=$(python3 -c "print(f'{float(\"$RTT_MS\")/2:.2f}'.rstrip('0').rstrip('.'))")

echo "Configuring Transit Link (Subnet B):"
echo "  Target RTT:   ${RTT_MS}ms (Egress delay: ${HALF_RTT_MS}ms on R1 and R2)"
if [ "$LOSS_PCT" != "0" ]; then
    echo "  Packet Loss:  ${LOSS_PCT}% per direction"
fi
if [ "$RATE_MBIT" != "0" ]; then
    echo "  Rate Limit:   ${RATE_MBIT} Mbit"
fi

NETEM_ARGS="delay ${HALF_RTT_MS}ms"
if [ "$LOSS_PCT" != "0" ]; then
    # Strip any trailing % if provided
    CLEAN_LOSS="${LOSS_PCT%%%}"
    NETEM_ARGS="${NETEM_ARGS} loss ${CLEAN_LOSS}%"
fi
if [ "$RATE_MBIT" != "0" ]; then
    CLEAN_RATE="${RATE_MBIT%mbit}"
    NETEM_ARGS="${NETEM_ARGS} rate ${CLEAN_RATE}mbit"
fi

# Apply to R1 egress towards R2
ip netns exec r1 tc qdisc replace dev veth-r1-r2 root netem $NETEM_ARGS

# Apply to R2 egress towards R1
ip netns exec r2 tc qdisc replace dev veth-r2-r1 root netem $NETEM_ARGS

echo "Verifying WAN link with ping from client (10.0.1.2) to server (10.0.3.2)..."
set +e
PING_OUT=$(ip netns exec client ping -c 5 -W 3 10.0.3.2 2>&1)
PING_STATUS=$?
set -e

echo "$PING_OUT"

if [ $PING_STATUS -ne 0 ]; then
    echo "Warning: Ping verification failed or had packet drops." >&2
else
    AVG_RTT=$(echo "$PING_OUT" | grep -oP 'rtt min/avg/max/mdev = [\d.]+/(\K[\d.]+)' || true)
    if [ -n "$AVG_RTT" ]; then
        echo "Measured Average RTT: ${AVG_RTT} ms"
    fi
fi
