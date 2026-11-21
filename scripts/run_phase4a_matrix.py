#!/usr/bin/env python3
"""
scripts/run_phase4a_matrix.py - Execute Phase 4A benchmark matrix across the 5 required conditions.
Runs inside WSL2 with topology up and set_wan.sh 100.
"""

import subprocess
import json
import time
import sys
import os

MODES = [
    {
        "id": "nonpersistent",
        "name": "Direct Non-Persistent (Server)",
        "target": "10.0.3.2:8000",
        "client_args": ["--mode", "nonpersistent", "--target", "10.0.3.2:8000"],
        "proxy_policy": None,
        "warmup": False,
        "theory_rtt": 42
    },
    {
        "id": "persistent",
        "name": "Direct Persistent (Server)",
        "target": "10.0.3.2:8000",
        "client_args": ["--mode", "persistent", "--target", "10.0.3.2:8000"],
        "proxy_policy": None,
        "warmup": False,
        "theory_rtt": 22
    },
    {
        "id": "proxy_cold",
        "name": "Proxy Cold (Policy: Honor)",
        "target": "10.0.1.3:8080",
        "client_args": ["--mode", "proxy", "--target", "10.0.1.3:8080"],
        "proxy_policy": "honor",
        "warmup": False,
        "theory_rtt": 22
    },
    {
        "id": "proxy_warm_honor",
        "name": "Proxy Warm (Policy: Honor)",
        "target": "10.0.1.3:8080",
        "client_args": ["--mode", "proxy", "--target", "10.0.1.3:8080"],
        "proxy_policy": "honor",
        "warmup": True,
        "theory_rtt": 1  # 20 objects local hit (0 RTT) + 1 revalidation for no-cache slots.json (1 RTT)
    },
    {
        "id": "proxy_warm_revalidate",
        "name": "Proxy Warm (Policy: Revalidate-Always)",
        "target": "10.0.1.3:8080",
        "client_args": ["--mode", "proxy", "--target", "10.0.1.3:8080"],
        "proxy_policy": "revalidate-always",
        "warmup": True,
        "theory_rtt": 21  # 21 conditional GETs returning 304 over persistent connection
    }
]

def run_ns_cmd(ns: str, cmd_list: list) -> str:
    full_cmd = ["ip", "netns", "exec", ns] + cmd_list
    res = subprocess.run(full_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=True)
    return res.stdout

def main():
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.chdir(root_dir)

    # 1. Set WAN to 100 ms
    print("[1/3] Setting WAN Transit Link RTT to 100 ms...")
    subprocess.run(["bash", "scripts/set_wan.sh", "100"], check=True)

    # 2. Kill old processes
    subprocess.run(["pkill", "-f", "src.server.server"], stderr=subprocess.DEVNULL)
    subprocess.run(["pkill", "-f", "src.proxy.proxy"], stderr=subprocess.DEVNULL)
    time.sleep(1)

    # 3. Start origin server in server namespace
    print("[2/3] Starting Origin Server on 10.0.3.2:8000...")
    srv_proc = subprocess.Popen(
        ["ip", "netns", "exec", "server", "python3", "-m", "src.server.server", "--bind", "10.0.3.2", "--port", "8000"],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    time.sleep(1.5)

    results = []

    try:
        current_proxy_proc = None
        current_policy = None

        print("[3/3] Executing Benchmark Conditions...")

        for m in MODES:
            policy = m["proxy_policy"]

            # Manage proxy lifecycle
            if policy:
                if current_proxy_proc is None or current_policy != policy or not m["warmup"]:
                    if current_proxy_proc:
                        current_proxy_proc.terminate()
                        current_proxy_proc.wait()
                        time.sleep(0.5)

                    print(f"  --> Starting Proxy (policy={policy})...")
                    current_proxy_proc = subprocess.Popen(
                        ["ip", "netns", "exec", "proxy", "python3", "-m", "src.proxy.proxy",
                         "--listen", "10.0.1.3:8080", "--upstream", "10.0.3.2:8000",
                         "--policy", policy, "--upstream-mode", "persistent"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                    )
                    current_policy = policy
                    time.sleep(1.0)
            else:
                if current_proxy_proc:
                    current_proxy_proc.terminate()
                    current_proxy_proc.wait()
                    current_proxy_proc = None
                    current_policy = None
                    time.sleep(0.5)

            # Warm-up if requested
            if m["warmup"]:
                print(f"  [Warmup] Populating proxy cache for {m['name']}...")
                run_ns_cmd("client", ["python3", "-m", "src.client.client", "--mode", "proxy", "--target", "10.0.1.3:8080", "--json"])
                time.sleep(0.5)

            # Timed Benchmark Run
            print(f"  [Run] Benchmarking: {m['name']}...")
            client_cmd = ["python3", "-m", "src.client.client"] + m["client_args"] + ["--json"]
            raw_json = run_ns_cmd("client", client_cmd)
            data = json.loads(raw_json.strip())

            data["condition_id"] = m["id"]
            data["condition_name"] = m["name"]
            data["theory_rtt"] = m["theory_rtt"]
            data["theory_plt_ms"] = m["theory_rtt"] * 100.0  # 100ms RTT
            results.append(data)
            time.sleep(0.5)

        if current_proxy_proc:
            current_proxy_proc.terminate()
            current_proxy_proc.wait()

    finally:
        srv_proc.terminate()
        srv_proc.wait()

    # Save results to results/phase4a_benchmark.json
    os.makedirs("results", exist_ok=True)
    with open("results/phase4a_benchmark.json", "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    # Print JSON Objects
    print("\n" + "=" * 70)
    print("                    REAL BENCHMARK JSON DATA")
    print("=" * 70)
    print(json.dumps(results, indent=2))

    # Print Comparison Table
    print("\n" + "=" * 100)
    print("             PHASE 4A COMPARISON MATRIX: OBSERVED VS THEORETICAL")
    print("=" * 100)
    header = f"{'Condition':<36} | {'Conns':<5} | {'Reqs':<4} | {'Bytes':<8} | {'Observed PLT':<14} | {'Theory (RTT)':<12} | {'Theory PLT':<10} | {'Status Codes'}"
    print(header)
    print("-" * 100)
    for r in results:
        obs_plt = f"{r['page_load_time_ms']:.2f} ms"
        th_rtt = f"{r['theory_rtt']} RTT"
        th_plt = f"{r['theory_plt_ms']:.0f} ms"
        status_str = ", ".join(f"{k}:{v}" for k, v in r["status_code_distribution"].items())
        line = f"{r['condition_name']:<36} | {r['connections_opened']:<5} | {r['total_requests']:<4} | {r['bytes_received']:<8} | {obs_plt:<14} | {th_rtt:<12} | {th_plt:<10} | {status_str}"
        print(line)
    print("=" * 100)

if __name__ == "__main__":
    main()
