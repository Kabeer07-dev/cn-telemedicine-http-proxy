#!/usr/bin/env python3
"""Analyse results/raw/*.json -> results/plots/*.png and results/analysis.md.
All statements are computed from the data. Sample std dev (n-1) is used."""
import glob, json, os, statistics as st
from collections import defaultdict
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

OUT = "results"
os.makedirs(f"{OUT}/plots", exist_ok=True)
MODES = ["nonpersistent", "persistent", "proxy_cold",
         "proxy_warm_honor", "proxy_warm_revalidate"]
LABEL = {"nonpersistent": "Non-persistent", "persistent": "Persistent",
         "proxy_cold": "Proxy cold", "proxy_warm_honor": "Proxy warm (honor)",
         "proxy_warm_revalidate": "Proxy warm (revalidate)"}
# Theory in RTTs for 21 sequential requests, transmission time ignored.
THEORY = {"nonpersistent": 42, "persistent": 22, "proxy_cold": 22,
          "proxy_warm_honor": 1, "proxy_warm_revalidate": 21}
CLEAN = ["20ms", "100ms", "200ms"]
ORDER = {"20ms": 0, "100ms": 1, "200ms": 2, "200ms_loss2": 3}

runs = defaultdict(list)
for f in sorted(glob.glob("results/raw/*.json")):
    d = json.load(open(f))
    if "mode_id" in d and "page_load_time_ms" in d:
        runs[(d["condition_id"], d["mode_id"])].append(d)
if not runs:
    raise SystemExit("No raw runs found in results/raw/")

conds = sorted({c for c, _ in runs}, key=lambda c: ORDER.get(c, 9))

def sd(xs):
    return st.stdev(xs) if len(xs) > 1 else 0.0

def xc_avg(rs):
    keys = {k for r in rs for k in r.get("x_cache_distribution", {})}
    return {k: st.mean(r.get("x_cache_distribution", {}).get(k, 0) for r in rs)
            for k in keys}

def saved_per_load(c, m, rs):
    """proxy bytes_saved is cumulative; divide by the number of warm loads,
    using the revalidate mode (one 304 load) as the one-load reference."""
    ref = runs.get((c, "proxy_warm_revalidate"))
    if m not in ("proxy_warm_honor", "proxy_warm_revalidate") or not ref:
        return None
    ref_val = st.median(r["bytes_saved"] for r in ref)
    return st.mean(r["bytes_saved"] / max(1, round(r["bytes_saved"] / ref_val))
                   for r in rs)

S = {}
for (c, m), rs in runs.items():
    p = [r["page_load_time_ms"] for r in rs]
    rtt = st.mean(r["rtt_measured_ms"] for r in rs)
    th = THEORY[m] * rtt
    S[(c, m)] = dict(n=len(rs), mean=st.mean(p), sd=sd(p), mn=min(p), mx=max(p),
                     rtt=rtt, th=th, over=(st.mean(p) - th) / th * 100,
                     conns=st.mean(r["connections_opened"] for r in rs),
                     xc=xc_avg(rs), saved=saved_per_load(c, m, rs),
                     name=rs[0]["condition_name"])

# ---------- plots ----------
fig, ax = plt.subplots(figsize=(8, 5))
for m in MODES:
    cs = [c for c in CLEAN if (c, m) in S]
    xs = [S[(c, m)]["rtt"] for c in cs]
    eb = ax.errorbar(xs, [S[(c, m)]["mean"] for c in cs],
                     yerr=[S[(c, m)]["sd"] for c in cs],
                     marker="o", capsize=3, label=LABEL[m])
    ax.plot(xs, [THEORY[m] * x for x in xs], "--", alpha=0.5,
            color=eb[0].get_color())
ax.set_yscale("log")
ax.set_xlabel("RTT (ms, measured)")
ax.set_ylabel("Page load time (ms, log scale)")
ax.set_title("PLT vs RTT (solid = measured +/- 1 sd, dashed = RTT model)")
ax.legend(fontsize=8)
ax.grid(True, which="both", alpha=0.3)
fig.tight_layout()
fig.savefig(f"{OUT}/plots/plt_vs_rtt.png", dpi=150)
plt.close(fig)

if "100ms" in conds:
    fig, ax = plt.subplots(figsize=(7, 4))
    ms_ = [m for m in MODES if ("100ms", m) in S]
    ax.bar([LABEL[m] for m in ms_], [S[("100ms", m)]["conns"] for m in ms_])
    ax.set_ylabel("Client TCP connections per page load")
    ax.set_title("TCP connections per page (100 ms RTT)")
    plt.xticks(rotation=20, ha="right")
    fig.tight_layout()
    fig.savefig(f"{OUT}/plots/connections.png", dpi=150)
    plt.close(fig)

if "200ms_loss2" in conds:
    fig, ax = plt.subplots(figsize=(9, 5))
    w = 0.38
    for i, m in enumerate(MODES):
        for j, c in enumerate(["200ms", "200ms_loss2"]):
            if (c, m) in S:
                ax.bar(i + (j - 0.5) * w, S[(c, m)]["mean"], w,
                       yerr=S[(c, m)]["sd"], capsize=3,
                       label=("200 ms, no loss" if j == 0 else "200 ms, 2% loss")
                       if i == 0 else None,
                       color="tab:blue" if j == 0 else "tab:red")
    ax.set_xticks(range(len(MODES)))
    ax.set_xticklabels([LABEL[m] for m in MODES], rotation=20, ha="right")
    ax.set_yscale("log")
    ax.set_ylabel("Page load time (ms, log scale)")
    ax.set_title("Effect of 2% per-direction loss at 200 ms RTT")
    ax.legend()
    fig.tight_layout()
    fig.savefig(f"{OUT}/plots/loss_comparison.png", dpi=150)
    plt.close(fig)

# ---------- analysis.md ----------
L = ["# Analysis (generated from results/raw)\n",
     "Std dev is the sample std dev (n-1) over the runs. Theory = RTT model "
     "x measured RTT, with no transmission time or slow start.\n",
     "| Condition | Mode | Runs | PLT mean +/- sd (ms) | Min-max (ms) | Theory (ms) "
     "| Over theory | Conns | X-Cache per load | Bytes saved per load |",
     "|---|---|---|---|---|---|---|---|---|---|"]
for c in conds:
    for m in MODES:
        s = S.get((c, m))
        if not s:
            continue
        xc = ", ".join(f"{k}:{v:.0f}" for k, v in sorted(s["xc"].items())) or "-"
        sv = f"{s['saved']:,.0f}" if s["saved"] else "-"
        L.append(f"| {s['name']} | {LABEL[m]} | {s['n']} | {s['mean']:.0f} +/- "
                 f"{s['sd']:.0f} | {s['mn']:.0f}-{s['mx']:.0f} | {s['th']:.0f} | "
                 f"{s['over']:+.0f}% | {s['conns']:.0f} | {xc} | {sv} |")
L.append("\n## Improvement over non-persistent (computed)\n")
for c in conds:
    base = S.get((c, "nonpersistent"))
    if not base:
        continue
    L.append(f"**{base['name']}**")
    for m in MODES[1:]:
        s = S.get((c, m))
        if s:
            L.append(f"- {LABEL[m]}: {base['mean'] / s['mean']:.2f}x faster "
                     f"({(1 - s['mean'] / base['mean']) * 100:.0f}% less time)")
    p, h = S.get((c, "persistent")), S.get((c, "proxy_warm_honor"))
    if p and h:
        L.append(f"- Warm honor vs persistent: {p['mean'] / h['mean']:.1f}x faster")
    L.append("")
L.append("## Variability under loss (computed)\n")
for c in conds:
    if c.endswith("loss2"):
        for m in MODES:
            s = S.get((c, m))
            if s:
                L.append(f"- {LABEL[m]}: mean {s['mean']:.0f} ms, range "
                         f"{s['mn']:.0f}-{s['mx']:.0f} ms, CV {s['sd'] / s['mean'] * 100:.0f}%")
L.append("\n## Candidate explanations for deviation from theory (hypotheses)\n"
         "- TCP slow start on large objects (PDFs, photos), most visible with "
         "new connections.\n- Transmission time of about 1.2 MB per page.\n"
         "- Python thread scheduling and per-request overhead.\n"
         "- netem loss is applied per direction, so the round-trip loss is "
         "about twice the configured rate.\n"
         "- Only 3 runs per cell, so std devs are rough estimates.\n")
open(f"{OUT}/analysis.md", "w").write("\n".join(L))
print("Wrote results/analysis.md and results/plots/*.png")