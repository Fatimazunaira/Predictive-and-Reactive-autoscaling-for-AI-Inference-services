"""Generate training days and the typical-day profile for the predictive scaler.

Run:  py -3.15 controller\\make_history.py                    (daily  -> results\\history)
      py -3.15 controller\\make_history.py --pattern bursts   (bursts -> results\\history_bursts)
Writes day_<seed>.csv (t,rps) per training day and profile.csv (t,mean,p90).
No Docker, no Locust. SEED=42 (the test day) is never used for training.
"""
import argparse
import csv
import math
import os
import random

import numpy as np

TEST_SEED = 42


def daily_day(seed, duration, base, peak, scale, shift):
    rng = random.Random(seed)
    top = base + (peak - base) * scale
    return [max(1.0, (base + (top - base) * (0.5 - 0.5 * math.cos(2 * math.pi * (t - shift) / duration)))
                * (1 + rng.uniform(-0.05, 0.05)))
            for t in range(duration)]


def bursts_day(seed, duration, base, peak, scale=1.0, shift=0.0):
    """Mirrors the 'bursts' branch of locustfile.py (same rng order), plus scale/shift for odd days."""
    rng = random.Random(seed)
    sched = [base] * duration
    for c in (0.2, 0.5, 0.8):
        start = int(c * duration + shift + rng.uniform(-5, 5))
        height = base + (rng.uniform(0.8, 1.0) * peak - base) * scale
        for t in range(max(0, start), min(start + int(0.1 * duration), duration)):
            sched[t] = height
    return [min(peak, max(1.0, v * (1 + rng.uniform(-0.05, 0.05)))) for v in sched]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pattern", default="daily", choices=["daily", "bursts"])
    ap.add_argument("--days", type=int, default=8)
    ap.add_argument("--duration", type=int, default=600)
    ap.add_argument("--base", type=float, default=4)
    ap.add_argument("--peak", type=float, default=25)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    out = a.out or os.path.join("results", "history" if a.pattern == "daily" else "history_bursts")

    if os.path.isdir(out) and os.listdir(out):
        raise SystemExit(f"{out} is not empty. Choose a new folder (no overwriting).")
    os.makedirs(out, exist_ok=True)

    meta = random.Random(2026)
    days, seeds = [], [s for s in range(1, 100) if s != TEST_SEED][:a.days]
    for i, seed in enumerate(seeds):
        if a.pattern == "daily":
            scale = meta.uniform(0.8, 1.2)       # peak height +-20%
            shift = meta.uniform(-25, 25)        # peak timing +-25 s
            if i == a.days - 2:
                scale, shift = 0.55, 0.0         # odd day: quiet
            if i == a.days - 1:
                scale, shift = 1.1, 60.0         # odd day: late peak
            d = daily_day(seed, a.duration, a.base, a.peak, scale, shift)
        else:
            scale, shift = 1.0, 0.0
            if i == a.days - 2:
                scale = 0.6                      # odd day: small bursts
            if i == a.days - 1:
                shift = 30.0                     # odd day: bursts 30 s late
            d = bursts_day(seed, a.duration, a.base, a.peak, scale, shift)
        days.append(d)
        with open(os.path.join(out, f"day_{seed}.csv"), "w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["t", "rps"])
            w.writerows((t, round(v, 1)) for t, v in enumerate(d))
        print(f"day seed={seed:>2}  scale {scale:.2f}  shift {shift:+5.1f}s  max {max(d):5.1f} rps")

    arr = np.array(days)
    mean, p90 = arr.mean(axis=0), np.percentile(arr, 90, axis=0)
    with open(os.path.join(out, "profile.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["t", "mean", "p90"])
        w.writerows((t, round(mean[t], 2), round(p90[t], 2)) for t in range(a.duration))

    if a.pattern == "daily":
        test = np.array(daily_day(TEST_SEED, a.duration, a.base, a.peak, 1.0, 0.0))
    else:
        test = np.array(bursts_day(TEST_SEED, a.duration, a.base, a.peak))
    print(f"\nProfile: {a.duration} points, mean peak {mean.max():.1f} rps at {int(mean.argmax())} s")
    print(f"Held-out test day (seed {TEST_SEED}) vs profile: MAE {np.abs(test - mean).mean():.2f} rps, "
          f"RMSE {math.sqrt(((test - mean) ** 2).mean()):.2f} rps")


if __name__ == "__main__":
    main()