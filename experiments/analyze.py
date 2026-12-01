"""
analyze.py - turns results/raw_results.csv into the experiment tables and charts.

Usage:  python experiments/analyze.py [raw_results.csv] [output_dir]

Outputs (in results/ by default):
  summary.csv        mean, sample std-dev, min, max and n for every metric
  summary.md         Markdown tables (pasted into the README / report)
  summary.json       machine-readable version used by report/build_report.py
  charts/*.png       page-load-time and throughput charts

Theoretical page-load models (Kurose & Ross, Ch. 2.2, ignoring transmission time),
with R = measured RTT and N = 20 embedded objects (+1 base page):
  non-persistent, serial      : 2R per object          -> 2R (N + 1)
  non-persistent, P parallel  : base 2R + ceil(N/P) * 2R
  persistent, no pipelining   : 1 handshake + 1R per object -> R + R (N + 1)
  proxy, cold / revalidate    : same RTT count as persistent on the proxy->origin leg
  proxy, warm (fresh hit)     : no WAN round trip at all -> ~0
"""

import csv
import json
import math
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "..", "results")
N_OBJECTS = 20
PARALLEL = 6

PAGE_MODES = ["nonpersistent", "parallel", "persistent",
              "proxy_cold", "proxy_warm", "proxy_revalidate"]
LG_MODES = ["lg_direct_close", "lg_direct_keepalive", "lg_proxy_hit"]
LABELS = {
    "nonpersistent": "HTTP/1.0 non-persistent",
    "parallel": "HTTP/1.0 non-persistent x6 parallel",
    "persistent": "HTTP/1.1 persistent",
    "proxy_cold": "Proxy, cold cache (MISS)",
    "proxy_warm": "Proxy, warm cache (HIT)",
    "proxy_revalidate": "Proxy, stale cache (304)",
    "lg_direct_close": "Direct, new connection per request",
    "lg_direct_keepalive": "Direct, keep-alive",
    "lg_proxy_hit": "Proxy cache hits, keep-alive",
}
METRICS = ["plt_ms", "tcp_connections", "origin_requests", "origin_bytes",
           "origin_tcp_connections", "hit_ratio", "bytes_saved", "req_per_s",
           "latency_mean_ms", "measured_rtt_ms"]


def theory_ms(mode, rtt):
    n = N_OBJECTS
    return {
        "nonpersistent": 2 * rtt * (n + 1),
        "parallel": 2 * rtt + math.ceil(n / PARALLEL) * 2 * rtt,
        "persistent": rtt + rtt * (n + 1),
        "proxy_cold": rtt + rtt * (n + 1),
        "proxy_revalidate": rtt * (n + 1),
        "proxy_warm": 0.0,
    }.get(mode)


def describe(values):
    vals = [float(v) for v in values if v not in ("", None)]
    if not vals:
        return None
    return {
        "mean": statistics.mean(vals),
        "std": statistics.stdev(vals) if len(vals) > 1 else 0.0,
        "min": min(vals), "max": max(vals), "n": len(vals),
    }


def load_rows(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def summarize(rows):
    conditions = sorted({int(r["condition_ms"]) for r in rows})
    summary = {}
    for cond in conditions:
        for mode in PAGE_MODES + LG_MODES:
            sel = [r for r in rows if int(r["condition_ms"]) == cond and r["mode"] == mode]
            if not sel:
                continue
            entry = {}
            for m in METRICS:
                d = describe([r.get(m) for r in sel])
                if d:
                    entry[m] = d
            if mode in PAGE_MODES and "measured_rtt_ms" in entry:
                entry["theory_plt_ms"] = theory_ms(mode, entry["measured_rtt_ms"]["mean"])
            summary["%d|%s" % (cond, mode)] = entry
    return conditions, summary


def fmt(d, digits=1):
    if not d:
        return "-"
    return "%.*f ± %.*f" % (digits, d["mean"], digits, d["std"])


def markdown(conditions, summary):
    out = ["## Page load time (N = 20 embedded objects + base page, %s runs per condition)" %
           "/".join(sorted({str(v["plt_ms"]["n"]) for k, v in summary.items() if "plt_ms" in v})), ""]
    out.append("| Added RTT | Measured RTT (ms) | Mode | PLT mean ± SD (ms) | PLT range (ms) | "
               "Textbook model (ms) | Client TCP conns | Origin requests | Origin bytes |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    for cond in conditions:
        for mode in PAGE_MODES:
            e = summary.get("%d|%s" % (cond, mode))
            if not e:
                continue
            out.append("| +%d ms | %s | %s | %s | %.1f – %.1f | %.0f | %.0f | %.0f | %.0f |" % (
                cond, fmt(e.get("measured_rtt_ms")), LABELS[mode], fmt(e["plt_ms"]),
                e["plt_ms"]["min"], e["plt_ms"]["max"], e.get("theory_plt_ms", 0),
                e["tcp_connections"]["mean"], e["origin_requests"]["mean"],
                e["origin_bytes"]["mean"]))
    out += ["", "## Caching proxy effectiveness", ""]
    out.append("| Added RTT | Scenario | Hit ratio | Origin requests | Bytes from origin | "
               "Bytes saved (hits + 304) |")
    out.append("|---|---|---|---|---|---|")
    for cond in conditions:
        for mode in ("proxy_cold", "proxy_warm", "proxy_revalidate"):
            e = summary.get("%d|%s" % (cond, mode))
            if not e:
                continue
            out.append("| +%d ms | %s | %s | %.0f | %.0f | %.0f |" % (
                cond, LABELS[mode], fmt(e.get("hit_ratio"), 2), e["origin_requests"]["mean"],
                e["origin_bytes"]["mean"], e.get("bytes_saved", {}).get("mean", 0)))
    out += ["", "## Throughput (closed-loop, 8 concurrent clients, 5 s)", ""]
    out.append("| Added RTT | Configuration | Requests/s mean ± SD | Range | Mean latency (ms) | TCP conns |")
    out.append("|---|---|---|---|---|---|")
    for cond in conditions:
        for mode in LG_MODES:
            e = summary.get("%d|%s" % (cond, mode))
            if not e:
                continue
            out.append("| +%d ms | %s | %s | %.1f – %.1f | %s | %.0f |" % (
                cond, LABELS[mode], fmt(e["req_per_s"]), e["req_per_s"]["min"],
                e["req_per_s"]["max"], fmt(e.get("latency_mean_ms")),
                e["tcp_connections"]["mean"]))
    return "\n".join(out) + "\n"


def charts(conditions, summary, outdir):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed - skipping charts (pip install matplotlib)")
        return []
    cdir = os.path.join(outdir, "charts")
    os.makedirs(cdir, exist_ok=True)
    colors = ["#cf222e", "#e16f24", "#1f6feb", "#8250df", "#1a7f37", "#bf8700"]
    made = []

    # 1. PLT by mode, grouped by condition, with SD error bars.
    fig, ax = plt.subplots(figsize=(7.2, 3.2), dpi=200)
    width = 0.13
    for i, mode in enumerate(PAGE_MODES):
        means, sds = [], []
        for cond in conditions:
            e = summary.get("%d|%s" % (cond, mode), {}).get("plt_ms")
            means.append(e["mean"] if e else 0)
            sds.append(e["std"] if e else 0)
        xs = [c + (i - 2.5) * width for c in range(len(conditions))]
        ax.bar(xs, means, width, yerr=sds, capsize=2, label=LABELS[mode], color=colors[i])
    ax.set_xticks(range(len(conditions)))
    ax.set_xticklabels(["+%d ms RTT" % c for c in conditions])
    ax.set_ylabel("Page load time (ms)")
    ax.set_title("Page load time by connection / caching mode (mean ± SD)", fontsize=10)
    ax.legend(fontsize=6.5, ncol=2)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    path = os.path.join(cdir, "plt_by_mode.png")
    fig.savefig(path)
    plt.close(fig)
    made.append(path)

    # 2. Measured vs textbook model.
    fig, ax = plt.subplots(figsize=(3.6, 3.0), dpi=200)
    for i, mode in enumerate(["nonpersistent", "parallel", "persistent", "proxy_revalidate"]):
        xs, ys = [], []
        for cond in conditions:
            e = summary.get("%d|%s" % (cond, mode))
            if e and e.get("theory_plt_ms"):
                xs.append(e["theory_plt_ms"])
                ys.append(e["plt_ms"]["mean"])
        ax.plot(xs, ys, "o-", color=colors[[0, 1, 2, 5][i]], label=LABELS[mode], ms=4)
    lim = max([1] + [v["plt_ms"]["mean"] for v in summary.values() if "plt_ms" in v]) * 1.08
    ax.plot([0, lim], [0, lim], "k--", lw=0.8, label="measured = model")
    ax.set_xlabel("Textbook model (ms)")
    ax.set_ylabel("Measured PLT (ms)")
    ax.set_title("Measured vs. RTT model", fontsize=10)
    ax.legend(fontsize=5.5)
    ax.grid(alpha=0.3)
    fig.tight_layout()
    path = os.path.join(cdir, "measured_vs_model.png")
    fig.savefig(path)
    plt.close(fig)
    made.append(path)

    # 3. Throughput.
    fig, ax = plt.subplots(figsize=(3.6, 3.0), dpi=200)
    width = 0.25
    for i, mode in enumerate(LG_MODES):
        means, sds = [], []
        for cond in conditions:
            e = summary.get("%d|%s" % (cond, mode), {}).get("req_per_s")
            means.append(e["mean"] if e else 0)
            sds.append(e["std"] if e else 0)
        xs = [c + (i - 1) * width for c in range(len(conditions))]
        ax.bar(xs, means, width, yerr=sds, capsize=2, label=LABELS[mode],
               color=["#cf222e", "#1f6feb", "#1a7f37"][i])
    ax.set_xticks(range(len(conditions)))
    ax.set_xticklabels(["+%d" % c for c in conditions])
    ax.set_xlabel("Added RTT (ms)")
    ax.set_ylabel("Requests / second")
    ax.set_yscale("log")
    ax.set_title("Throughput, 8 clients (log scale)", fontsize=10)
    ax.legend(fontsize=5.5)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    path = os.path.join(cdir, "throughput.png")
    fig.savefig(path)
    plt.close(fig)
    made.append(path)
    return made


def main():
    try:
        sys.stdout.reconfigure(errors="replace")  # old consoles cannot print the ± sign
    except AttributeError:
        pass
    raw = sys.argv[1] if len(sys.argv) > 1 else os.path.join(RESULTS, "raw_results.csv")
    outdir = sys.argv[2] if len(sys.argv) > 2 else RESULTS
    os.makedirs(outdir, exist_ok=True)
    rows = load_rows(raw)
    if not rows:
        print("no rows in", raw)
        sys.exit(1)
    conditions, summary = summarize(rows)

    with open(os.path.join(outdir, "summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["condition_ms", "mode", "metric", "mean", "std", "min", "max", "n"])
        for key, entry in summary.items():
            cond, mode = key.split("|")
            for metric, d in entry.items():
                if isinstance(d, dict):
                    w.writerow([cond, mode, metric, round(d["mean"], 3), round(d["std"], 3),
                                round(d["min"], 3), round(d["max"], 3), d["n"]])
                else:
                    w.writerow([cond, mode, metric, round(d, 3), "", "", "", ""])
    md = markdown(conditions, summary)
    with open(os.path.join(outdir, "summary.md"), "w", encoding="utf-8") as f:
        f.write(md)
    with open(os.path.join(outdir, "summary.json"), "w") as f:
        json.dump({"conditions": conditions, "summary": summary}, f, indent=1)
    made = charts(conditions, summary, outdir)
    print(md)
    print("Wrote results/summary.csv, summary.md, summary.json and %d charts." % len(made))


if __name__ == "__main__":
    main()
