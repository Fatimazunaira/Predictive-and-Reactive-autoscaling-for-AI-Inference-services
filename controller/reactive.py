"""Reactive autoscaler: rps + p95 from the collector -> replica count.

Run:  py -3.15 controller\\reactive.py --out results\\trial_reactive_metrics.csv --duration 610
Writes the same CSV as metrics.py plus 'target' and 'action' columns.
"""
import argparse
import csv
import math
import os
import subprocess
import time

from metrics import Collector, FIELDS, INTERVAL_S, LAG_S, SLOW_MS, percentile

PER_REPLICA_RPS = 5   # planning value from the 5-replica calibration
P95_LIMIT_MS = 500    # latency target
COOLDOWN_S = 30       # lower target must hold this long before ONE replica is stopped
WARMUP_S = 15         # ignore the latency rule this long after a scale-up (startup lead time)
MIN_R, MAX_R = 1, 5


def decide(rps, p95, running, now, state):
    """Return (new_replica_count, action)."""
    target = max(MIN_R, math.ceil(rps / PER_REPLICA_RPS))
    settled = now - state["last_change"] >= WARMUP_S
    if p95 is not None and p95 > P95_LIMIT_MS and settled:
        target = max(target, running + 1)
    target = min(MAX_R, target)

    if target > running:                       # scale up immediately
        state["below_since"] = None
        state["last_change"] = now
        return target, "up"
    if target < running:                       # scale down slowly, one at a time
        if state["below_since"] is None:
            state["below_since"] = now
        if now - state["below_since"] >= COOLDOWN_S:
            state["below_since"] = now
            state["last_change"] = now; return running - 1, "down"
        return running, "hold"
    state["below_since"] = None
    return running, "-"


def set_replicas(n, scale_up):
    cmd = ["docker", "compose", "up", "-d"]
    if scale_up:
        cmd.append("--no-recreate")
    cmd += ["--scale", f"model={n}"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print("docker compose failed:", r.stderr.strip()[-300:])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--interval", type=float, default=INTERVAL_S)
    ap.add_argument("--duration", type=float, default=0, help="seconds; 0 = until Ctrl+C")
    a = ap.parse_args()

    if os.path.exists(a.out):
        raise SystemExit(f"{a.out} already exists. Choose a new name (no overwriting).")
    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)

    c = Collector()
    state = {"below_since": None, "last_change": -1e9}
    all_lat, errors, ticks, replica_s = [], 0, 0, 0.0
    t0 = time.time()
    tick = t0 + a.interval
    print(f"Reactive scaler every {a.interval:g}s into {a.out}. Ctrl+C to stop.")

    with open(a.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS + ["target", "action"], extrasaction="ignore")
        w.writeheader()
        try:
            while True:
                time.sleep(max(0, tick - time.time()))
                row = c.snapshot(end=tick - LAG_S, interval=a.interval)
                row["t_s"] = round(tick - t0, 1)
                running = row["replicas_running"]

                target, action = decide(row["rps"], row["p95_ms"], running, tick - t0, state)
                if target != running:
                    set_replicas(target, target > running)
                row["target"], row["action"] = target, action

                w.writerow(row)
                f.flush()
                all_lat += row["lat"]
                errors += row["errors"]
                ticks += 1
                replica_s += running * a.interval
                print(f"{row['t_s']:6.0f}s  rps={row['rps']:5.1f}  p95={row['p95_ms'] or '-':>5}ms  "
                      f"err={row['errors']}  running={running}  serving={row['replicas_serving']}  "
                      f"target={target}  {action}")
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
