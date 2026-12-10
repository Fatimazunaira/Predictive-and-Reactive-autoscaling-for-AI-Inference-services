"""Step 8 analysis: fixed vs reactive vs predictive on four traffic patterns.

Run:  py -3.15 controller\\analyze.py
Reads results\\<setup>_<pattern>_run<n>_metrics.csv, _stats.csv and _stats_history.csv.
Writes results\\analysis\\runs.csv, by_setup.csv, summary.md and PNG plots (if matplotlib is installed).
Each run is trimmed to the 600 s of traffic (start = first Timestamp in _stats_history.csv),
so idle rows and the readiness requests before the run are excluded.
"""
import argparse
import csv
import math
import os

SETUPS = ["fixed", "reactive", "predictive"]
PATTERNS = ["daily", "spikes", "growth", "bursts"]
RUNS = [1, 2]
DAY_S = 600
PRICE = 0.05          # USD per container-hour (assumption from Assignment 1)
P95_LINE = 500        # ms, window p95 reference
LEAD_ROWS = 3         # forecast is 15 s ahead = 3 rows of 5 s


def num(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def mean(v):
    v = [x for x in v if x is not None]
    return sum(v) / len(v) if v else None


def fmt(vals, f):
    return " / ".join("n/a" if v is None else format(v, f) for v in vals)


def read_rows(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            rows.append({
                "epoch": num(r["epoch"]), "rps": num(r["rps"]) or 0.0,
                "requests": num(r["requests"]) or 0, "p95": num(r["p95_ms"]),
                "errors": num(r["errors"]) or 0, "slow": num(r["slow"]) or 0,
                "running": num(r["replicas_running"]),
                "forecast": num(r.get("forecast")), "trusted": num(r.get("trusted")),
                "action": (r.get("action") or "").strip(),
            })
    return rows


def locust_aggregate(res, name):
    path = os.path.join(res, f"{name}_stats.csv")
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                if r.get("Name") == "Aggregated":
                    return num(r.get("Request Count")), num(r.get("95%"))
    return None, None


def day_start(res, name, rows):
    path = os.path.join(res, f"{name}_stats_history.csv")
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                t = num(r.get("Timestamp"))
                if t:
                    return t - 1
    for r in rows:                                   # fallback: first window with traffic
        if r["requests"] > 0:
            return r["epoch"] - 5
    return None


def analyse(res, setup, pattern, run):
    name = f"{setup}_{pattern}_run{run}"
    path = os.path.join(res, f"{name}_metrics.csv")
    if not os.path.exists(path):
        print("missing:", path)
        return None
    rows = read_rows(path)
    start = day_start(res, name, rows)
    if start is None:
        print("no traffic found:", path)
        return None
    sel = [r for r in rows if start < r["epoch"] <= start + DAY_S + 5]
    core = [r for r in sel if r["epoch"] <= start + DAY_S + 2.5]

    req = sum(r["requests"] for r in sel)
    errors = sum(r["errors"] for r in sel)
    slow = sum(r["slow"] for r in sel)
    wins = [r for r in sel if r["requests"] > 0 and r["p95"] is not None]
    over = sum(1 for r in wins if r["p95"] > P95_LINE)
    avg_rep = mean([r["running"] for r in core])
    rep_hours = avg_rep * DAY_S / 3600
    loc_req, loc_p95 = locust_aggregate(res, name)

    d = {"setup": setup, "pattern": pattern, "run": run, "requests": req, "errors": errors,
         "p95_locust": loc_p95, "slow_pct": 100 * slow / req if req else None,
         "windows_over_pct": 100 * over / len(wins) if wins else None,
         "worst_window_p95": max((r["p95"] for r in wins), default=None),
         "avg_replicas": avg_rep, "replica_hours": rep_hours,
         "cost_per_1000": rep_hours * PRICE / (req / 1000) if req else None,
         "actions": sum(1 for r in core if r["action"] in ("up", "down")),
         "vs_locust_pct": 100 * (req - loc_req) / loc_req if loc_req else None,
         "fc_mae": None, "fc_rmse": None, "fc_mape": None, "untrusted_pct": None,
         "_rows": rows, "_start": start}

    if setup == "predictive":
        pairs = []
        for i, r in enumerate(rows):
            j = i + LEAD_ROWS
            if (r["forecast"] is not None and start < r["epoch"] <= start + DAY_S
                    and j < len(rows) and rows[j]["epoch"] <= start + DAY_S + 5):
                pairs.append((r["forecast"], rows[j]["rps"]))
        if pairs:
            d["fc_mae"] = mean([abs(f - a) for f, a in pairs])
            d["fc_rmse"] = math.sqrt(mean([(f - a) ** 2 for f, a in pairs]))
            d["fc_mape"] = 100 * mean([abs(f - a) / a for f, a in pairs if a >= 1])
        fc_rows = [r for r in core if r["forecast"] is not None]
        if fc_rows:
            d["untrusted_pct"] = 100 * sum(1 for r in fc_rows if r["trusted"] == 0) / len(fc_rows)
    if d["vs_locust_pct"] is not None and abs(d["vs_locust_pct"]) > 3:
        print(f"warning: {name}: collector {req:.0f} vs Locust {loc_req:.0f} requests")
    return d


def plots(out, data):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed, plots skipped (py -3.15 -m pip install matplotlib)")
        return
    col = {"fixed": "tab:gray", "reactive": "tab:orange", "predictive": "tab:blue"}

    for p in PATTERNS:
        run1 = {s: next((d for d in data.get((p, s), []) if d["run"] == 1), None) for s in SETUPS}
        if not all(run1.values()):
            continue
        fig, ax = plt.subplots(3, 1, figsize=(10, 8), sharex=True)
        for s, d in run1.items():
            rows = [r for r in d["_rows"] if 0 < r["epoch"] - d["_start"] <= DAY_S + 5]
            x = [r["epoch"] - d["_start"] for r in rows]
            if s == "fixed":
                ax[0].plot(x, [r["rps"] for r in rows], color="black", label="traffic (rps)")
            if s == "predictive":
                fx = [(r["epoch"] - d["_start"] + 15, r["forecast"]) for r in rows if r["forecast"] is not None]
                ax[0].plot([a for a, _ in fx], [b for _, b in fx], "--", color=col[s], label="forecast (when it applies)")
            ax[1].step(x, [r["running"] for r in rows], where="post", color=col[s], label=s)
            ax[2].plot(x, [r["p95"] for r in rows], color=col[s], label=s)
        ax[2].axhline(P95_LINE, color="red", linestyle=":", label="500 ms")
        ax[2].set_ylim(0, 3000)
        ax[0].set_ylabel("rps")
        ax[1].set_ylabel("replicas running")
        ax[2].set_ylabel("p95 per 5 s window (ms)")
        ax[2].set_xlabel("seconds into the day")
        for a in ax:
            a.legend(loc="upper left", fontsize=8)
        fig.suptitle(f"{p} (run 1)")
        fig.tight_layout()
        fig.savefig(os.path.join(out, f"timeline_{p}.png"), dpi=120)
        plt.close(fig)

    fig, ax = plt.subplots(2, 4, figsize=(14, 6))
    for k, p in enumerate(PATTERNS):
        for row, key, title in ((0, "p95_locust", "p95 (ms, Locust)"), (1, "cost_per_1000", "cost per 1,000 requests (USD)")):
            vals = [mean([d[key] for d in data.get((p, s), [])]) or 0 for s in SETUPS]
            ax[row][k].bar(SETUPS, vals, color=[col[s] for s in SETUPS])
            ax[row][k].set_title(f"{p}: {title}", fontsize=9)
    fig.tight_layout()
    fig.savefig(os.path.join(out, "summary_bars.png"), dpi=120)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="results")
    a = ap.parse_args()
    out = os.path.join(a.results, "analysis")
    os.makedirs(out, exist_ok=True)

    data = {}
    for p in PATTERNS:
        for s in SETUPS:
            for n in RUNS:
                d = analyse(a.results, s, p, n)
                if d:
                    data.setdefault((p, s), []).append(d)

    cols = ["setup", "pattern", "run", "requests", "errors", "p95_locust", "slow_pct", "windows_over_pct",
            "worst_window_p95", "avg_replicas", "replica_hours", "cost_per_1000", "actions",
            "vs_locust_pct", "fc_mae", "fc_rmse", "fc_mape", "untrusted_pct"]
    with open(os.path.join(out, "runs.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for ds in data.values():
            for d in ds:
                w.writerow({k: ("" if d[k] is None else round(d[k], 3) if isinstance(d[k], float) else d[k]) for k in cols})

    num_cols = ["requests", "errors", "p95_locust", "slow_pct", "windows_over_pct", "avg_replicas", "cost_per_1000", "actions"]
    with open(os.path.join(out, "by_setup.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pattern", "setup", "runs"] + num_cols + ["cost_vs_fixed_pct"])
        for p in PATTERNS:
            fixed_cost = mean([d["cost_per_1000"] for d in data.get((p, "fixed"), [])])
            for s in SETUPS:
                ds = data.get((p, s), [])
                if not ds:
                    continue
                m = [mean([d[c] for d in ds]) for c in num_cols]
                c = mean([d["cost_per_1000"] for d in ds])
                vs = (c / fixed_cost - 1) * 100 if fixed_cost and c and s != "fixed" else ""
                w.writerow([p, s, len(ds)] + ["" if x is None else round(x, 3) for x in m] + [vs if vs == "" else round(vs, 1)])

    md = ["# Step 8 summary", "",
          "Each cell: run 1 / run 2. Runs are trimmed to the 600 s of traffic. p95 is the whole-run value from Locust (client side). "
          "Cost = average replicas x 600 s x 0.05 USD per container-hour, per 1,000 requests served (compressed-time units, "
          "only for comparing setups). Windows = share of 5 s windows with p95 above 500 ms.", ""]
    for p in PATTERNS:
        md += [f"## {p}", "",
               "| Setup | p95 (ms) | Requests | Errors | Slow >300 ms (%) | Windows >500 ms (%) | Avg replicas | Cost per 1,000 req (USD) | Cost vs fixed | Actions |",
               "|---|---|---|---|---|---|---|---|---|---|"]
        fixed_cost = mean([d["cost_per_1000"] for d in data.get((p, "fixed"), [])])
        for s in SETUPS:
            ds = data.get((p, s), [])
            if not ds:
                continue
            c = mean([d["cost_per_1000"] for d in ds])
            vs = "-" if s == "fixed" or not c or not fixed_cost else f"{(c / fixed_cost - 1) * 100:+.0f}%"
            md.append("| " + " | ".join([
                s, fmt([d["p95_locust"] for d in ds], ".0f"), fmt([d["requests"] for d in ds], ".0f"),
                fmt([d["errors"] for d in ds], ".0f"), fmt([d["slow_pct"] for d in ds], ".1f"),
                fmt([d["windows_over_pct"] for d in ds], ".1f"), fmt([d["avg_replicas"] for d in ds], ".2f"),
                fmt([d["cost_per_1000"] for d in ds], ".4f"), vs, fmt([d["actions"] for d in ds], ".0f")]) + " |")
        md.append("")

    md += ["## Forecast error (predictive, 15 s ahead against the rps measured 3 rows later)", "",
           "| Pattern | MAE (rps) | RMSE (rps) | MAPE (%) | Forecast ignored by reality check (% of rows) |", "|---|---|---|---|---|"]
    for p in PATTERNS:
        ds = data.get((p, "predictive"), [])
        if ds:
            md.append("| " + " | ".join([p, fmt([d["fc_mae"] for d in ds], ".2f"), fmt([d["fc_rmse"] for d in ds], ".2f"),
                                         fmt([d["fc_mape"] for d in ds], ".0f"), fmt([d["untrusted_pct"] for d in ds], ".0f")]) + " |")
    with open(os.path.join(out, "summary.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")

    plots(out, data)
    print("\n".join(md))
    print(f"\nFiles in {out}: runs.csv, by_setup.csv, summary.md" + ", timeline_<pattern>.png, summary_bars.png" if os.path.exists(os.path.join(out, "summary_bars.png")) else "")


if __name__ == "__main__":
    main()