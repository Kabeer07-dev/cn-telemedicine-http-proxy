#!/usr/bin/env bash
# scripts/check_env.sh - Verify environment capabilities for CS3001 Project
set -euo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

ERRORS=0
WARNINGS=0

echo -e "${BLUE}=== CS3001 Environment Verification ===${NC}"
echo -e "Hostname: $(hostname)"
echo -e "Kernel:   $(uname -r)"
echo -e "Platform: $(uname -s -m)"

# 1. Check WSL2 environment
if grep -qi microsoft /proc/version; then
    echo -e "${GREEN}[OK]${NC} Running inside WSL2 Linux."
else
    echo -e "${YELLOW}[WARN]${NC} Not running in WSL2 (standard Linux detected). Proceeding."
fi

# 2. Check sudo / root
if [ "$(id -u)" -eq 0 ]; then
    echo -e "${GREEN}[OK]${NC} Running as root."
elif sudo -n true 2>/dev/null; then
    echo -e "${GREEN}[OK]${NC} Passwordless sudo is available."
else
    echo -e "${RED}[FAIL]${NC} Root privileges or passwordless sudo required for netns operations."
    ERRORS=$((ERRORS + 1))
fi

# 3. Required CLI utilities
REQUIRED_TOOLS=("ip" "tc" "bridge" "ping" "traceroute" "tcpdump" "ethtool" "iptables" "make" "python3")
MISSING_TOOLS=()

for tool in "${REQUIRED_TOOLS[@]}"; do
    if command -v "$tool" >/dev/null 2>&1; then
        echo -e "${GREEN}[OK]${NC} Tool '$tool' is installed: $(command -v "$tool")"
    else
        echo -e "${RED}[FAIL]${NC} Tool '$tool' is MISSING."
        MISSING_TOOLS+=("$tool")
        ERRORS=$((ERRORS + 1))
    fi
done

if [ ${#MISSING_TOOLS[@]} -gt 0 ]; then
    echo -e "${YELLOW}--> To install missing tools, run:${NC}"
    echo -e "    sudo apt-get update && sudo apt-get install -y ${MISSING_TOOLS[*]}"
fi

# 4. Check Python version >= 3.10
if command -v python3 >/dev/null 2>&1; then
    PY_VER=$(python3 -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')
    PY_MAJOR=$(echo "$PY_VER" | cut -d. -f1)
    PY_MINOR=$(echo "$PY_VER" | cut -d. -f2)
    if [ "$PY_MAJOR" -ge 3 ] && [ "$PY_MINOR" -ge 10 ]; then
        echo -e "${GREEN}[OK]${NC} Python version is $PY_VER (>= 3.10 required)."
    else
        echo -e "${RED}[FAIL]${NC} Python version is $PY_VER. Requires >= 3.10."
        ERRORS=$((ERRORS + 1))
    fi
fi

# 5. Check Python libraries
PY_LIBS=("pytest" "matplotlib" "pandas" "numpy")
MISSING_LIBS=()
for lib in "${PY_LIBS[@]}"; do
    if python3 -c "import $lib" >/dev/null 2>&1; then
        echo -e "${GREEN}[OK]${NC} Python package '$lib' is installed."
    else
        echo -e "${RED}[FAIL]${NC} Python package '$lib' is MISSING."
        MISSING_LIBS+=("$lib")
        ERRORS=$((ERRORS + 1))
    fi
done

if [ ${#MISSING_LIBS[@]} -gt 0 ]; then
    echo -e "${YELLOW}--> To install missing Python packages, run:${NC}"
    echo -e "    sudo apt-get install -y python3-pytest python3-matplotlib python3-pandas python3-numpy"
fi

# 6. Test Kernel Networking Features (netns, veth, bridge, tc netem, tc tbf)
echo -e "${BLUE}--- Testing Kernel Capabilities ---${NC}"

# Test netns
if sudo ip netns add _test_cs3001 2>/dev/null; then
    sudo ip netns del _test_cs3001 2>/dev/null || true
    echo -e "${GREEN}[OK]${NC} Linux network namespaces (ip netns) functional."
else
    echo -e "${RED}[FAIL]${NC} Linux network namespaces failed."
    ERRORS=$((ERRORS + 1))
fi

# Test veth pair creation
if sudo ip link add _test_v1 type veth peer name _test_v2 2>/dev/null; then
    # Test tc netem
    if sudo tc qdisc add dev _test_v1 root netem delay 10ms 2>/dev/null; then
        echo -e "${GREEN}[OK]${NC} Traffic Control netem (delay/loss) functional."
        sudo tc qdisc del dev _test_v1 root 2>/dev/null || true
    else
        echo -e "${RED}[FAIL]${NC} tc netem failed. Kernel module sch_netem may be missing."
        ERRORS=$((ERRORS + 1))
    fi

    # Test tc tbf
    if sudo tc qdisc add dev _test_v1 root tbf rate 10mbit burst 32kbit latency 400ms 2>/dev/null; then
        echo -e "${GREEN}[OK]${NC} Traffic Control TBF (rate limiter) functional."
        sudo tc qdisc del dev _test_v1 root 2>/dev/null || true
    else
        echo -e "${YELLOW}[WARN]${NC} tc tbf rate limiting not supported or failed."
        WARNINGS=$((WARNINGS + 1))
    fi

    sudo ip link del _test_v1 2>/dev/null || true
    echo -e "${GREEN}[OK]${NC} Virtual Ethernet (veth) pairs functional."
else
    echo -e "${RED}[FAIL]${NC} Virtual Ethernet (veth) pair creation failed."
    ERRORS=$((ERRORS + 1))
fi

# Test bridge creation
if sudo ip link add _test_br type bridge 2>/dev/null; then
    sudo ip link del _test_br 2>/dev/null || true
    echo -e "${GREEN}[OK]${NC} Linux software bridge functional."
else
    echo -e "${RED}[FAIL]${NC} Linux software bridge creation failed."
    ERRORS=$((ERRORS + 1))
fi

# Summary
echo -e "${BLUE}=== Summary ===${NC}"
if [ "$ERRORS" -eq 0 ]; then
    echo -e "${GREEN}All checks passed successfully! (Warnings: $WARNINGS)${NC}"
    exit 0
else
    echo -e "${RED}Environment check failed with $ERRORS error(s). Please fix before proceeding.${NC}"
    exit 1
fi
