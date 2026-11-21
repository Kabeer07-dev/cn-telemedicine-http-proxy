#!/usr/bin/env bash
# scripts/ns_exec.sh - Run a command inside a specific network namespace
set -euo pipefail

if [ $# -lt 2 ]; then
    echo "Usage: $0 <namespace> <command> [args...]" >&2
    exit 1
fi

NAMESPACE="$1"
shift

if ! ip netns list | grep -qw "$NAMESPACE"; then
    echo "Error: Network namespace '$NAMESPACE' does not exist." >&2
    exit 1
fi

if [ "$(id -u)" -eq 0 ]; then
    exec ip netns exec "$NAMESPACE" "$@"
else
    exec sudo -E ip netns exec "$NAMESPACE" "$@"
fi
