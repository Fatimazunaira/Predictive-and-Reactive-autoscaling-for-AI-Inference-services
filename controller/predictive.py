"""Predictive autoscaler: typical-day profile + day clock -> replica count.

Trial:  $s = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds() + 20
        py -3.15 controller\\predictive.py --profile results\\history\\profile.csv --start $s --out results\\trial_predictive_metrics.csv --duration 310
        (start Locust at the same moment $s)
Without --start the day clock begins when the scaler starts.
Writes the reactive.py CSV plus 'forecast' (value LEAD_S ahead) and 'trusted'.
Uses only results\\history\\profile.csv (training days) and the clock, never the schedule file.
Decision = reactive decide() on max(observed rps, forecast max over the next LEAD_S).
Reality check: if observed rps stays below half of the matured forecasts for 6 ticks (30 s),
the forecast is ignored (reactive only) until a forecast matches again.
"""
import argparse
import csv
import math
import os
import time
from collections import deque

import numpy as np

from metrics import Collector, FIELDS, INTERVAL_S, LAG_S, SLOW_MS, percentile
from reactive import decide, set_replicas

LEAD_S = 15          # startup lead time (measured)
CHECK_TICKS = 6      # reality check window (6 x 5 s = 30 s)
CHECK_RATIO = 0.5    # observed below this share of the forecast = miss
CHECK_MIN_FC = 3.0   # ignore forecasts below this (rps) in the check


def load_profile(path, col):
    with open(path, newline="") as f:
        return np.array([float(r[col]) for r in csv.DictReader(f)])


def lookup(profile, t_day, headroom):
    """Profile at t_day+1 .. t_day+LEAD_S. Returns (max, value at +LEAD_S)."""
    f = profile[(np.arange(1, LEAD_S + 1) + int(t_day)) % len(profile)] * headroom
    return float(f.max()), float(f[-1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", required=True, help="results\\history\\profile.csv")
    ap.add_argument("--col", default="mean", choices=["mean", "p90"])
    ap.add_argument("--headroom", type=float, default=1.0, help="multiply the forecast")
    ap.add_argument("--start", type=float, default=0, help="unix time when the day starts; 0 = now")
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=INTERVAL_S)
    ap.add_argument("--duration", type=float, default=0, help="seconds; 0 = until Ctrl+C")
    a = ap.parse_args()

    if os.path.exists(a.out):
        raise SystemExit(f"{a.out} already exists. Choose a new name (no overwriting).")
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)

    profile = load_profile(a.profile, a.col)
    c = Collector()
    state = {"below_since": None, "last_change": -1e9}
    pending, pairs = deque(), []
    all_lat, errors, ticks, replica_s = [], 0, 0, 0.0
    t0 = time.time()
    day_start = a.start or t0
    tick = t0 + a.interval
    print(f"Predictive scaler every {a.interval:g}s into {a.out}. Profile '{a.col}': {len(profile)} s, "
          f"peak {profile.max():.1f} rps, headroom x{a.headroom:g}. Day starts in "
          f"{day_start - t0:.0f}s. Ctrl+C to stop.")

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS + ["forecast", "trusted", "target", "action"],
                           extrasaction="ignore")
        w.writeheader()
        try:
            while True:
                time.sleep(max(0, tick - time.time()))
                row = c.snapshot(end=tick - LAG_S, interval=a.interval)
                row["t_s"] = round(tick - t0, 1)
                running = row["replicas_running"]
                t_day = tick - day_start

                fc_max = fc_point = None
                if t_day >= 0:
                    fc_max, fc_point = lookup(profile, t_day, a.headroom)
                    pending.append((t_day + LEAD_S, fc_point))
                while pending and pending[0][0] <= t_day:       # forecast has come due: compare
                    _, fc = pending.popleft()
                    if fc >= CHECK_MIN_FC:
                        pairs.append((row["rps"], fc))
                trusted = not (len(pairs) >= CHECK_TICKS and
                               all(o < CHECK_RATIO * fc for o, fc in pairs[-CHECK_TICKS:]))

                use = fc_max is not None and trusted
                eff_rps = max(row["rps"], fc_max) if use else row["rps"]

                target, action = decide(eff_rps, row["p95_ms"], running, tick - t0, state)
                if target != running:
                    set_replicas(target, target > running)
                row["forecast"] = "" if fc_point is None else round(fc_point, 1)
                row["trusted"] = int(trusted)
                row["target"], row["action"] = target, action

                w.writerow(row)
                f.flush()
                all_lat += row["lat"]
                errors += row["errors"]
                ticks += 1
                replica_s += running * a.interval
                print(f"{row['t_s']:6.0f}s  day={t_day:6.0f}  rps={row['rps']:5.1f}  "
                      f"fc={row['forecast'] if row['forecast'] != '' else '-':>5}  trust={int(trusted)}  "
                      f"p95={row['p95_ms'] or '-':>5}ms  err={row['errors']}  running={running}  "
                      f"serving={row['replicas_serving']}  target={target}  {action}")
                tick += a.interval
                if a.duration and tick - t0 > a.duration:
                    break
        except KeyboardInterrupt:
            pass

    slow = sum(1 for x in all_lat if x > SLOW_MS)
    print(f"\nTotal requests: {len(all_lat)}  errors: {errors}  "
          f"overall p95: {round(percentile(all_lat, 95) or 0)} ms  slow(>{SLOW_MS}ms): {slow}")
    print(f"Replica-hours: {replica_s / 3600:.3f}  average replicas: {replica_s / max(1, ticks * a.interval):.2f}")


if __name__ == "__main__":
    main()