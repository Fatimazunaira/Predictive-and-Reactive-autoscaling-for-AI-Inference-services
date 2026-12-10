# Project Log: Predictive and Reactive Autoscaling for AI Inference Services

Cloud Computing (SE-315), Track A. This file records what we built, what we measured, and what we observed. It is updated after every step.

Last updated: 11 Dec 2026 (Step 8 analysis tables done; write-up, demo and Assignment 2 remaining)

---

## 1. Status Summary

| Step | Description | Status |
|------|-------------|--------|
| 1 | FastAPI model service, Docker, Nginx, Compose | Done |
| 1b | Push code to GitHub | Done (after fixing a rejected push) |
| 1c | Switch model service to DistilBERT sentiment | Done (`model-service-bert`, selected with `.env`; `score` field and 0.5 CPU limit confirmed) |
| 1d | Add inference lock to model service (`app.py`) | Done (one inference at a time per replica; fixed the throughput collapse) |
| 2a | Capacity of one replica | Done. Toy model and DistilBERT (unlocked) measured. After adding the lock: **9 rps per replica at p95 <= 300 ms**, saturation about 10.5 rps (2 runs) |
| 2b | Startup time of a new replica | Done. DistilBERT unlocked: median 9.8 s. With lock: 11.4, 11.0, 10.5 s (median 11.0 s). Lead time 15 s |
| 2c | Five-replica calibration | Done. 5 replicas on this laptop give about 25 rps, not 45. PEAK=25, BASE=4, per-replica planning value 5 rps, p95 target 500 ms |
| 3 | Three traffic patterns (Locust load shapes) | Done. Patterns validated on toy model; rerun with `PEAK=25`, `BASE=4` for DistilBERT |
| 4 | Metrics collector | Done (test run passed) |
| 5 | Fixed provisioning baseline (5 replicas) | Done. 6 runs (3 patterns x 2), 0 errors in all; slow = over 300 ms; p95 within 500 ms on `daily` and `growth`, above it on `spikes` |
| 6 | Reactive autoscaler | Done. 6 official runs (3 patterns x 2), 0 errors; about 30 percent fewer replicas than fixed; matches fixed p95 on `daily` and `growth`, much worse on `spikes` |
| 7 | Predictive autoscaler | Done. 6 official runs (3 patterns x 2); 0 errors except spikes run 2 (16 HTTP 502). No clear gain on `daily` or `spikes`; fewer slow requests on `growth` at about 18 percent more replicas (section 8d). Fourth pattern `bursts` added afterwards: predictive gives p95 of about 750 ms against about 2,000 for reactive (fixed 638) at similar replica-hours per request served |
| 8 | Analysis and write-up | Analysis script run on all 24 runs (section 8e). Plots and report text not done |

**Key numbers so far (DistilBERT with lock, current)**

| Quantity | Value |
|----------|-------|
| Capacity of one replica alone (p95 <= 300 ms) | **9 rps** (run 1: 10.1, run 2: 9.0; lower value used) |
| Saturation throughput of one replica | about 10.5 rps (about 95 ms per request) |
| Cluster ceiling, 5 replicas on this laptop | about **25 rps** at p95 about 500 ms; 40 rps gave p95 1600 ms |
| Planning value per replica for scalers | **5 rps** (`ceil(forecast_rps / 5)`) |
| Container CPU limit | 0.5 CPU |
| Replica range for autoscaler | 1 to 5 |
| Traffic settings | `PEAK=25`, `BASE=4` |
| Latency target for the comparison | p95 <= 500 ms (300 ms is met only by a single replica at 9 rps or less) |
| Slow-request threshold | **300 ms** (`SLOW_MS` in `controller/metrics.py`, the single-replica capacity limit). Do not change it, all setups must use the same value. The p95 target of 500 ms is a separate rule for a whole run |
| Startup time of a new replica | median 11.0 s (10.5 to 11.4 s, 3 runs); lead time **15 s** |

Toy-model values (35 rps per replica, 20 s lead time, `PEAK=150`) apply only to the pipeline-validation stage and are not used for the experiments.

---

## 2. Environment

- OS: Windows, PowerShell
- Docker Desktop with WSL2 and Docker Compose
- Python on the host (used for Locust and later for the autoscaler); the analysis was run with `py -3.15`
- Locust runs on the same laptop as the containers, so it competes with them for CPU
- Repository: GitHub, `Predictive-and-Reactive-autoscaling-for-AI-Inference-services`

### Project structure

```
autoscaler-project/
  docker-compose.yml
  nginx.conf
  .gitignore
  model-service/
    app.py
    train_model.py
    requirements.txt
    Dockerfile
  load-test/
    locustfile.py
    analyze_capacity.py
  controller/
    metrics.py
    reactive.py
  results/
```

---

## 3. Step 1: Model Service, Docker and Nginx

### What was built

- **Model service (replica):** FastAPI app with `/health` and `/predict`. The model is a TF-IDF plus logistic regression sentiment classifier trained on 12 sentences during the image build and saved to `model.pkl`. It is loaded once at startup. `/predict` returns the label and the container hostname (as `replica`).
- **Dockerfile:** `python:3.11-slim`, installs requirements, trains the model at build time, runs uvicorn on port 8000.
- **Nginx:** load balancer on host port 8080. It uses Docker's DNS (`127.0.0.11`, `valid=5s`) and a variable in `proxy_pass`, so it re-resolves container IPs every 5 seconds and notices replicas added later.
- **Compose:** `model` service with `cpus: 0.5`, `nginx` service, scaled with `--scale model=N`.

### Results

- First build was slow: `nginx:latest` pull 264.7 s, model image build 405.9 s (about 11 minutes total, one-time cost; later runs reuse the image).
- `docker compose up --build --scale model=3` started 3 model containers and 1 Nginx container, all `Up`.
- A single request through Nginx returned HTTP 200, handled by one replica.

### Load balancing check

15 requests sent through Nginx:

| Replica | Requests |
|---------|----------|
| 3beab30fc802 | 4 |
| 3c788ba66bad | 5 |
| 9ac9d1a99b99 | 6 |

### Observations

- Nginx spread the requests across all 3 replicas, so load balancing works.
- The split was uneven (4/5/6) because Nginx picks among the IPs that Docker DNS returns, which gives a roughly random choice rather than strict round robin. With few requests this looks uneven; with more requests it evens out.
- The prediction for "I really like this" was `negative`. The model has never seen the word "like" and was trained on only 12 sentences. Accuracy is irrelevant here because the project measures speed and scaling, not model quality.
- The 12 training sentences are unrelated to the 15 test requests. The 15 came from the test command (`1..15`).
- Containers are created by `--scale`, not by requests. The autoscaler will later start and stop containers.
- `docker compose down` removed all containers and the network but kept the image, so the next start is fast.

### Terminology fixed

- **Copy / replica / container** all mean one running instance of the model service.
- **Load balancing (Nginx):** shares requests across running replicas.
- **Autoscaling (our controller):** decides how many replicas run. This is the focus of the project.

---

## 4. GitHub

- First `git push -u origin main` was rejected (`non-fast-forward`): the remote repository already had a commit the local folder did not have.
- Fix: `git pull origin main --allow-unrelated-histories`, then push again. Force push was avoided so no teammate commits would be erased.
- `.gitignore` excludes `__pycache__/`, `*.pyc`, `*.pkl`, `.venv/`, `results/`, `.env`.

---

## 5. Step 2a: Capacity of One Replica

**Goal:** find the requests per second one replica can serve while p95 latency stays at or below **300 ms** with no failures.

**Method:** run one replica (`--scale model=1`), ramp up Locust users in steps, and read throughput and p95 latency per step.

### Run 1 (invalid)

Setup: 5 users added every 15 s up to 100 users, no stats reset between steps.

| users | rps | p95 ms | fail/s |
|------:|----:|-------:|-------:|
| 5 | 1.0 | 4100 | 1.0 |
| 10 | 2.5 | 4100 | 2.5 |
| 15 | 4.0 | 4100 | 4.0 |
| 20 | 5.0 | 4100 | 5.0 |
| 25 | 6.3 | 4100 | 6.3 |
| 30 | 7.5 | 4100 | 7.5 |
| 35 | 8.5 | 4100 | 8.5 |
| 40 | 9.5 | 4100 | 9.5 |
| 45 | 11.0 | 4100 | 11.0 |
| 50 | 31.4 | 4100 | 31.4 |
| 55 | 219.8 | 210 | 219.8 |
| 60 | 48.0 | 1400 | 0.0 |
| 65 | 43.5 | 2800 | 0.0 |
| 70 | 36.7 | 2200 | 0.0 |
| 75 | 39.7 | 2200 | 0.0 |
| 80 | 44.1 | 1900 | 0.0 |
| 85 | 44.3 | 2400 | 0.0 |
| 90 | 49.0 | 2300 | 0.0 |
| 95 | 39.8 | 3100 | 0.0 |
| 100 | 38.2 | 3500 | 0.0 |

Capacity reported: `None`.

**Why it was invalid**

1. The first rows were all failures (`fail/s` equals `rps`). The requests did not reach a working service, most likely because Locust started before the service was ready. The 219.8 rps row at 210 ms is a burst of instant errors, not real capacity.
2. Locust's `95%` column is cumulative over the whole run. The early failures at 4100 ms contaminated every later row, so p95 never recovered even when failures reached 0.
3. Steps of 5 users were too coarse: one replica saturates with a handful of users.

**What it still showed:** from 60 users onward, throughput stayed in the range of about 37 to 49 rps regardless of users. This indicated a saturation level near 45 rps.

### Fixes applied

- Stats are reset at the start of every step (`runner.stats.reset_all()`), so p95 covers only the current step.
- Steps are 1 user every 15 s, up to 20 users.
- Check that the service answers one request before starting Locust.

### Run 2 (valid)

| users | rps | p95 ms | fail/s |
|------:|----:|-------:|-------:|
| 1 | 15.6 | 74 | 0.0 |
| 2 | 27.9 | 100 | 0.0 |
| 3 | 26.3 | 410 | 0.0 |
| 4 | 28.6 | 230 | 0.0 |
| 5 | 38.2 | 190 | 0.0 |
| 6 | 39.4 | 200 | 0.0 |
| 7 | 35.9 | 270 | 0.0 |
| 8 | 35.0 | 280 | 0.0 |
| 9 | 36.6 | 300 | 0.0 |
| 10 | 39.7 | 310 | 0.0 |
| 11 | 40.2 | 380 | 0.0 |
| 12 | 35.4 | 390 | 0.0 |
| 13 | 39.2 | 430 | 0.0 |
| 14 | 46.1 | 380 | 0.0 |
| 15 | 46.1 | 430 | 0.0 |
| 16 | 43.4 | 490 | 0.0 |
| 17 | 43.7 | 460 | 0.0 |
| 18 | 46.1 | 490 | 0.0 |
| 19 | 44.2 | 550 | 0.0 |
| 20 | 0.0 | 0 | 0.0 |

Row 20 is the end of the test and is ignored.

### Observations

- No failures in any step.
- Throughput rises to about 40 rps by 5 to 10 users, then flattens at about 40 to 46 rps. That plateau is the real limit of one replica at 0.5 CPU.
- After the plateau, more users add no throughput; they only add queueing, so p95 grows steadily (300 ms at 9 users, 430 ms at 13, 550 ms at 19).
- The 410 ms at 3 users is a one-off spike (noise on a laptop). This is why each experiment should be run 2 or 3 times.
- Locust users send requests nonstop (no think time), so each user keeps one request in flight. Latency therefore reflects queueing at a saturated replica.

### Run 3 (valid repeat)

Same setup as run 2.

| users | rps | p95 ms | fail/s |
|------:|----:|-------:|-------:|
| 1 | 16.8 | 65 | 0.0 |
| 2 | 31.5 | 69 | 0.0 |
| 3 | 42.6 | 100 | 0.0 |
| 4 | 42.8 | 110 | 0.0 |
| 5 | 44.2 | 170 | 0.0 |
| 6 | 41.7 | 190 | 0.0 |
| 7 | 41.9 | 210 | 0.0 |
| 8 | 43.7 | 230 | 0.0 |
| 9 | 44.2 | 280 | 0.0 |
| 10 | 45.6 | 290 | 0.0 |
| 11 | 46.7 | 300 | 0.0 |
| 12 | 43.4 | 360 | 0.0 |
| 13 | 44.2 | 370 | 0.0 |
| 14 | 45.9 | 380 | 0.0 |
| 15 | 47.0 | 410 | 0.0 |
| 16 | 45.6 | 420 | 0.0 |
| 17 | 45.7 | 490 | 0.0 |
| 18 | 45.3 | 490 | 0.0 |
| 19 | 47.9 | 500 | 0.0 |
| 20 | 49.8 | 500 | 0.0 |

Script result: capacity 46.7 rps (11 users, p95 300 ms).

### Comparison of runs 2 and 3

| Measure | Run 2 | Run 3 |
|---------|------:|------:|
| Last step with p95 <= 300 ms | 9 users | 11 users |
| Throughput at that step | 36.6 rps | 46.7 rps |
| Plateau throughput | about 35 to 46 rps | about 42 to 50 rps |
| p95 at 19 users | 550 ms | 500 ms |
| Noise spikes | 410 ms at 3 users | none |

Observations:

- The shape matches: throughput plateaus, then p95 climbs steadily with users, with no failures in either run.
- Run 3 was smoother and slightly faster. Run 2 was noisier (spike at 3 users, lower throughput).
- The two passing points (36.6 and 46.7 rps) differ by about 10 rps, which is the run-to-run variation on this laptop. Saturation is consistently in the low to high 40s.
- Because one step is only 15 s long, the p95 crossing can move by a user or two between runs.

### Decision

**Capacity per replica = 35 rps** at p95 <= 300 ms. This is the lower of the two measured passing points (36.6 rps in run 2, 46.7 rps in run 3), so it holds even in the noisier run. Saturation is about 45 rps. In the report, state it as "about 35 rps per replica at p95 <= 300 ms (saturation near 45 rps), from two runs".

Consequences:

- 5 replicas give about 175 rps. The planned traffic peak is about 150 rps, leaving headroom.
- The predictive scaler will compute replicas as `ceil(forecast_rps / 35)`, limited to 1 to 5.
- At 150+ rps Locust and the containers compete for the same CPU. If 5-replica results look odd, check this first and close other heavy programs during tests.

### Pending

- None. Capacity is confirmed by two valid runs.

---

## 6. Step 2b: Startup Time of a New Replica

**Method:** with 1 replica running, scale to 2 with `docker compose up -d --no-recreate --scale model=2` and time how long until the second replica answers a request through Nginx. The timer includes container start, app start (Python imports and model load), and Nginx noticing the new container (up to 5 s DNS refresh). The polling loop sends a request every 100 ms and stops once both replica IDs have been seen. Errors during polling are ignored. Between runs the extra replica was removed with `docker compose up -d --scale model=1`.

| Run | Docker reported "Started" after | Time until 2nd replica answered | Valid |
|----:|--------------------------------:|--------------------------------:|:-----:|
| 1 | 1.5 s | 18.5 s | yes |
| 2 | 0.8 s | 27.5 s | yes |
| 3 | 0.9 s | 10.7 s | yes |
| 4 | 0.9 s | 10.3 s | yes |
| 5 | 0.9 s | 23.2 s | **no** |
| 6 | 0.9 s | 11.8 s | yes |
| 7 | 0.8 s | 8.9 s | yes |
| 8 | 0.9 s | 9.7 s | yes |

**Run 5 is excluded.** The line `$seen = @{}` was not run before its polling loop, so `$seen` still held two replica IDs from run 4 and the loop never executed. The 23.2 s is just the time until the result line was typed. Always reset `$seen` before each run.

### Statistics (7 valid runs)

| Statistic | Value |
|-----------|------:|
| Minimum | 8.9 s |
| Median | 10.7 s |
| Mean | 13.9 s |
| Maximum | 27.5 s |
| Mean of runs 3 to 8 (excluding run 5) | 10.3 s |

### Observations

- The container itself starts in about 1 second. Almost all of the delay (9 to 28 s) comes after that: the app loading its libraries and model under the 0.5 CPU limit, plus up to 5 s for Nginx to notice the new container.
- The first two runs (18.5 s and 27.5 s) were much slower than the five that followed (8.9 to 11.8 s). They came right after the heavy capacity tests, so a likely cause is the machine still being busy or caches being cold, but this was not isolated.
- Typical startup in this setup is therefore about 10 s, with occasional slow starts up to about 28 s.
- A tiny model still takes about 10 s or more to become usable. This delay is what makes predictive scaling worthwhile, and it would be longer for real AI models.

### Decision

- Use **20 s as the startup lead time** for the predictive scaler. It covers 6 of the 7 valid runs and is about double the typical 10 s. Keep it in `config.yaml` so it can be changed.
- The reactive safety net covers the rare slow starts.
- In the 10-minute compressed "day", 20 s is about 3 percent of the cycle, so a reactive scaler is late by at least the startup time on every rise in traffic.
- For the report: median measured startup about 11 s, mean 14 s, worst 27.5 s over 7 runs; larger models would take longer.

### Re-measurement on 25 Nov 2026 (still the toy model)

The DistilBERT switch did **not** take effect. The build output shows the toy image (`autoscaler-model-toy`, scikit-learn installed, `train_model.py` run) and the test reply had no `score` field, so the `.env` file was not applied. These runs are therefore toy-model runs, rebuilt with newer library versions (scikit-learn 1.9.1, numpy 2.4.6) and the varied text list.

**Capacity (2 runs).** Both runs were saved under the name `bert_capacity_run1`, so the first CSV was overwritten; its table is only in the console. Script output: 194.2 rps (run A) and 182.0 rps (run B). Throughput rose almost linearly to about 9 users (about 177 rps), then flattened at about 190 to 210 rps. p95 stayed at or below 180 ms even at 20 users, so p95 never crossed 300 ms. The script's "capacity" is therefore just the last step, not a real limit.

**Startup (6 runs).** 3.9, 3.6, 3.7, 3.6, 4.0, 3.6 s.

**Observations**

- Both results differ greatly from 12 Nov (plateau about 45 rps, startup median 10.7 s). The cause was not isolated. Candidates: machine state (power mode, background load), the newer library builds, the 0.5 CPU limit not being applied, or Locust itself limiting throughput near 200 rps on the same laptop.
- Check to run: `docker inspect autoscaler-project-model-1 --format "{{.HostConfig.NanoCpus}}"` should print 500000000 (0.5 CPU).
- If these numbers were right, one replica would carry the whole 150 rps peak and autoscaling would have nothing to do. The planning values (35 rps, 20 s lead time) are kept until the cause is known and DistilBERT is measured.

### DistilBERT measurements (27 Nov 2026)

The switch worked: replies contain a `score` field, the image is `autoscaler-model-bert` (build 263.6 s), and `NanoCpus` is 500000000 (0.5 CPU applied). Model: `distilbert-base-uncased-finetuned-sst-2-english`, 1 PyTorch thread, warm-up call at startup, request text chosen at random from 4 sentences of different length.

**Capacity, closed-loop test (users send requests nonstop), 1 replica**

| users | run 1 rps / p95 ms | run 2 rps / p95 ms |
|------:|-------------------:|-------------------:|
| 1 | 10.7 / 150 | 10.4 / 160 |
| 2 | 7.3 / 390 | 8.1 / 310 |
| 3 | 6.4 / 690 | 6.2 / 610 |
| 5 | 4.7 / 1600 | 4.8 / 1500 |
| 10 | 3.7 / 3200 | 3.6 / 3200 |
| 17 | 3.8 / 5300 | 3.7 / 5400 |

- No failures in either run. The script's "capacity" (10.7 and 10.4 rps) is simply the 1-user row, the only step with p95 at or below 300 ms.
- Throughput does **not** plateau: it is highest with one request in flight (about 10.5 rps, about 95 ms per request) and falls to about 4 rps once several requests run at once, while latency grows roughly with the number of users. Likely cause: concurrent requests inside one container hit the 0.5 CPU quota and are throttled together. Not isolated.
- Consequence: an overloaded replica serves fewer requests per second than a busy but not overloaded one, so scaling late is costly.
- Run 1 was disturbed: the console shows a gap of about 16 minutes (18:56 to 19:12) and 4 requests with a response time of about 984 s, so the machine was paused or asleep during the run. Steps 1 to 17 were recorded before the pause and match run 2; steps 18 to 20 are missing. Run 2 was clean (5 minutes, no gap).
- The closed-loop test is not the right measure for this service, because capacity falls as soon as requests overlap. A paced test followed (below).

**Startup, 6 runs (idle machine, model-1 running, no load)**

10.6, 9.9, 9.7, 10.3, 9.6, 9.7 s. Min 9.6, median 9.8, mean 10.0, max 10.6 s.

- Very consistent, unlike the toy model on 12 Nov (8.9 to 27.5 s). Container start is about 0.4 s; the rest is model load, warm-up and Nginx noticing the new container (up to 5 s).
- Lead time for the predictive scaler: **15 s** (about 1.5 times the typical value). This was measured with no load; during a scale-up under traffic the new replica competes for CPU, so it may be slower. The reactive safety net covers this.

**Capacity, paced test (each user sends 1 request per second, so users = offered rps), 1 replica, 30 s per step**

| users (rps) | run 1 rps / p95 ms | run 2 rps / p95 ms |
|------:|-------------------:|-------------------:|
| 3 | 0.0 (artifact) / 470 | 3.0 / 490 |
| 4 | 4.0 / 370 | 4.0 / 500 |
| 5 | 5.0 / 370 | 5.0 / 490 |
| 6 | 6.0 / 460 | 4.1 / 2100 |
| 7 | 3.9 / 2400 | 3.8 / 2400 |
| 8 | 3.6 / 3000 | 3.5 / 2800 |
| 10 | 3.8 / 3300 | 3.7 / 3300 |
| 14 | 4.0 / 4500 | 3.6 / 4200 |

- No failures. The script reported capacity `None` in both runs because p95 was already above 300 ms at the lowest step.
- Stable region: up to 5 rps per replica in both runs (6 rps in run 1), with p95 about 370 to 500 ms.
- Collapse: from 7 rps (run 1) or 6 rps (run 2) the replica serves only about 3.5 to 4 rps, with p95 of 2 to 5 s and rising. Even though offered load is below the 10 rps a single request stream reached, the replica does not recover while the load stays high.
- The 300 ms p95 target is not met at any tested rate. p95 of 370 to 500 ms at 3 to 5 rps is consistent with the closed-loop result for 2 users (310 to 390 ms): whenever two requests overlap, both slow down a lot.
- The row for 3 users in run 1 shows 0.0 rps because of a stats reset at the start; ignore it.

**Interpretation (hypothesis, not tested):** the service runs several requests at once inside one 0.5 CPU container, and overlapping requests throttle each other. Limiting each replica to one inference at a time (a lock in `app.py`) should keep throughput near 10 rps under overload and make latency grow smoothly instead of collapsing.

**Options**

- A: keep the service as is. Use about 4 rps per replica as the planning value and relax the latency target to about p95 <= 1000 ms (the stable region stays below 500 ms). `PEAK` about 20 rps for 5 replicas.
- B: add the lock, rebuild, repeat the paced test twice, then set the planning value and keep the 300 ms target if it is met.

**Provisional planning values (DistilBERT):** none fixed yet; the earlier figure of about 8 rps per replica is withdrawn because the paced test shows collapse above 5 to 6 rps. The toy-model values (35 rps, 20 s) do not apply. Lead time 15 s stands.

### Lock added to the model service (2 Dec 2026)

**Change.** Option B was chosen. Only `app.py` changed (build layer `[7/7] COPY app.py`; torch, requirements and the DistilBERT download were cached). A lock lets each replica run one inference at a time. Model, 1 PyTorch thread, 0.5 CPU limit, Nginx and image name are unchanged.

**Capacity, paced test with lock (1 replica, 30 s per step)**

| users (rps) | run 1 rps / p95 ms | run 2 rps / p95 ms |
|------:|-------------------:|-------------------:|
| 3 | 3.0 / 230 | 3.0 / 200 |
| 4 | 4.0 / 220 | 4.0 / 270 |
| 5 | 5.0 / 210 | 4.9 / 250 |
| 6 | 6.0 / 200 | 6.0 / 280 |
| 7 | 7.0 / 230 | 7.0 / 290 |
| 8 | 8.0 / 220 | 8.2 / 290 |
| 9 | 9.0 / 260 | 9.0 / 280 |
| 10 | 10.1 / 300 | 10.0 / 350 |
| 11 | 11.0 / 1100 | 10.1 / 1200 |
| 12 | 10.6 / 1200 | 10.6 / 1200 |
| 13 | 10.6 / 1400 | 10.5 / 1300 |
| 14 | 10.8 / 1500 | 10.7 / 1400 |

Script capacity: 10.1 rps (run 1), 9.0 rps (run 2). No failures in either run.

**Comparison with the unlocked service**

| Measure | Unlocked | With lock |
|---------|----------|-----------|
| Stable up to | 5 rps (6 in one run) | 9 to 10 rps |
| p95 at 5 rps | 370 to 500 ms | 210 / 250 ms |
| p95 at 8 rps | 2.8 to 3.0 s (collapsed) | 220 / 290 ms |
| Throughput when overloaded | falls to 3.5 to 4 rps | holds at about 10.5 rps |
| p95 when overloaded | 2 to 5 s and rising | 1.1 to 1.5 s |

**Observations**

- The hypothesis held: overlapping requests were throttling each other under the 0.5 CPU quota. Serialising them removed the collapse.
- Saturation is about 10.5 rps, which matches 1 / 0.095 s. The replica now behaves like a single-server queue.
- Under overload p95 is roughly users / 10.5 s (1.1 to 1.5 s at 11 to 14 users), because each user keeps one request in flight.
- Both runs agree: 9 to 10 rps is fine, 11 rps always tips over. At 10 rps p95 sits on the 300 ms line (300 and 350 ms).
- For the report: with the lock, a late scale-up no longer makes a replica serve fewer requests than at saturation. Latency still grows, but throughput holds.

**Decision: capacity of one replica alone = 9 rps** (lower of the two runs).

### Startup re-check with lock (3 Dec 2026)

Runs: 11.4, 11.0, 10.5 s. Median 11.0 s, mean 11.0 s. The no-lock median was 9.8 s, so the lock changes startup little (difference within noise). **Lead time stays at 15 s.** Measured with no load on the machine, so a scale-up under traffic may be slower; the reactive safety net covers this.

### Five-replica calibration (3 Dec 2026)

**Fix before running:** `load-test\locustfile.py` line 48 (`@task`) had 8 spaces instead of 4, so Locust failed with `IndentationError`. Fixed with a regex replace and checked with `py -3.15 -m py_compile`.

**Method:** 5 replicas, daily pattern compressed to 120 s, `SEED=42`, 60 s wait after the first successful request.

| Measure | PEAK=40, BASE=5 | PEAK=25, BASE=4 |
|---------|----------------:|----------------:|
| Total requests | 2,503 | 1,764 |
| Failures | 0 | 0 |
| Peak rate reached | about 32 rps (target 40) | about 25 rps (target 25) |
| Average / median latency | 524 / 310 ms | 208 / 170 ms |
| p95 | 1600 ms | 500 ms |
| p99 / max | 2300 / 2513 ms | 630 / 896 ms |
| Locust CPU warning | none | none |

**Observations**

- At PEAK=40 throughput stopped at about 32 rps while 38 to 40 users were active, so users could not hold 1 request per second each. Average latency rose from about 130 ms at the start to about 600 ms at the peak. This is saturation.
- At PEAK=25 the load generator followed the schedule and the rate held at 24 to 25 rps. p95 was 500 ms over the whole run (cumulative, not peak only). Average latency was about 120 ms at 4 to 5 rps and about 230 ms at 24 to 25 rps.
- Five replicas gave about 25 to 30 rps, which is 5 to 6 rps per replica, against 9 to 10 rps for one replica alone. Likely cause: five 0.5-CPU containers, Nginx and Locust share one laptop CPU. Not isolated (Docker Desktop CPU allocation and Nginx overhead are other candidates).
- No Locust CPU warning, so Locust was probably not the bottleneck, but this was not measured directly.
- For the report: scaling out on a single host gives less than linear capacity.

**Decisions**

- `PEAK=25`, `BASE=4` for all three traffic patterns.
- Cluster capacity on this machine: about 25 rps with 5 replicas.
- Planning value for the scalers: **5 rps per replica**. Use `ceil(forecast_rps / 5)`, limited to 1 to 5. Using 9 would under-provision.
- Latency target for the comparison: **p95 <= 500 ms**. The 300 ms figure is kept as the single-replica result.
- Lead time 15 s.
- No further calibration needed. Replace the "Provisional planning values (DistilBERT)" paragraph above with these values.

---

## 7. Step 3: Traffic Patterns

**Design.** One `locustfile.py`, pattern chosen with the `PATTERN` environment variable (`daily`, `spikes`, `growth`). Settings: `DURATION` (default 600 s), `PEAK` (150 rps), `BASE` (20 rps), `SEED` (42). Each Locust user is limited to 1 request per second (`constant_throughput(1)`), so the number of users equals the target rps. The schedule is built in advance with a fixed seed and +-5% noise, so every setup (fixed, reactive, predictive) gets identical traffic. Running the file directly prints the schedule and saves `results/schedule_<pattern>.csv`.

**Preview results (600 s day, no Docker needed)**

| Pattern | What the schedule shows |
|---------|-------------------------|
| daily | Starts at about 20 rps, rises smoothly to 150 rps at about 270 to 330 s, falls back to about 24 rps by 570 s |
| spikes | Base of about 20 rps with 5 jumps: about 95 rps (60 s), 105 (150 s), 129 (300 s), 129 (420 s), 100 (510 s) |
| growth | Steady climb from about 20 rps to about 146 rps over 600 s |

All three match the intended shapes and stay at or below the 150 rps peak (5 replicas at 35 rps give 175 rps).

**Sanity run (2-minute daily pattern, 5 replicas): invalid.** Docker Desktop was not running (`failed to connect to the docker API ... dockerDesktopLinuxEngine`), so `docker compose up` never started anything. All 2401 requests failed with `ConnectionRefusedError (10061)`, each after about 4.1 s, which is why the reported rps stayed near 35 even at 150 users (150 users / 4.1 s per request). The test did confirm that the load shape works: users followed the schedule from 20 up to 150 and back down to 19 over 120 s. Capacity at the peak is still unverified.

**Sanity run, rerun (valid).** Docker Desktop running, 5 replicas, daily pattern compressed to 120 s. A first request right after `docker compose up` returned `502 Bad Gateway` because no model container was ready yet (consistent with the 10 to 28 s startup time); a wait loop until the first successful request fixed it.

| Measure | Result |
|---------|-------:|
| Total requests | 10,318 |
| Failures | 0 (0.00%) |
| Average rate over the run | 85.7 rps (expected about 85 for a 20 to 150 rps daily curve) |
| Peak rate reached | about 149 rps (target 150) |
| Latency: average / median | 58 ms / 57 ms |
| Latency: p95 / p99 | 74 ms / 86 ms |
| Latency: maximum | 141 ms |
| Locust CPU warning | none |

Observations:

- 5 replicas carry the 150 rps peak with no failures and p95 of 74 ms, far below the 300 ms target. A fixed 5-replica setup is therefore the best-case latency baseline; the comparison against it will be mostly about cost (replica-hours) and about whether scaling lags.
- The load generator reproduced the schedule closely (measured rate followed the target, average matched the expected mean), so the pattern code is trustworthy.
- Latency here (p95 74 ms at about 30 rps per replica) is much lower than in the capacity test (p95 300 ms at 35 to 46 rps per replica). The capacity test used nonstop users (closed loop), which builds queues; this test uses paced users (1 request per second each), so queues stay short. The 35 rps planning value is therefore conservative for paced traffic. It stays as the planning number; if time allows, a paced single-replica test at about 35 rps would show the real latency at that load.
- Files `results/test_daily_*.csv` were produced by this test run and are not part of the final results.

**Update for DistilBERT (3 Dec 2026).** The 150 rps peak applies to the toy model only. For DistilBERT use `PEAK=25`, `BASE=4` (see five-replica calibration in section 6). Run command: `$env:PATTERN="daily"; $env:DURATION="120"; $env:PEAK="25"; $env:BASE="4"; $env:SEED="42"`; for the full experiments use `DURATION=600`.

---

## 8. Step 4: Metrics Collector

**What was built.** `controller/metrics.py` writes one CSV row every 5 s with: requests and rps, p50 / p95 / mean latency, errors (HTTP 5xx), slow requests (over 300 ms, `SLOW_MS` in the file), `replicas_running` (containers Docker reports as running) and `replicas_serving` (distinct containers that actually answered requests in that window). The scalers will import the same `Collector` class. It refuses to overwrite an existing output file.

**Data sources.** Nginx access log (new `log_format metrics '$status $request_time $upstream_addr'`, written to stdout and read through the Docker API) for requests, latency, errors and serving containers; Docker for the running-container count. Latency is therefore measured at Nginx (server side).

**Test run.** 2 replicas, daily pattern with peak 60 rps over 90 s, scaled to 4 replicas by hand about 20 s after Locust started.

| Observation | Result |
|-------------|--------|
| rps | Followed the daily curve: about 21 rps at 20 s, peak about 60 rps at 55 to 70 s, back to about 16 rps at 105 s |
| Errors | 0 in every window |
| p95 latency | 55 to 83 ms in steady state; 216 ms in the first window (cold start of the first requests) |
| Scale-up visible | Row at 35 s: running = 4, serving = 2. Row at 40 s: serving = 4 |
| Total requests | Collector 3,678, Locust 3,654 (collector 0.7% higher) |
| Overall p95 | Collector (Nginx) 68 ms, Locust 79 ms |

Observations:

- The collector works end to end: rate, latency, errors and replica counts all appear and match the traffic that was sent.
- The gap between `running` and `serving` shows the startup delay in the data. After the manual scale-up, the new containers were running in the 35 s row but served requests only from the 40 s row, so they began serving within roughly 5 to 8 s of the command. This is faster than the earlier median of 10.7 s, but the scale command was typed by hand, so its exact time is only approximate. The `running` count is sampled when the row is written, while `serving` covers the 5 s window before it.
- Collector and Locust totals agree within 1%. The collector counted 24 more requests than Locust; the cause was not isolated (possibly requests still in flight when Locust stopped, or the readiness check before the test).
- Locust's p95 (79 ms) is higher than Nginx's (68 ms) because Locust measures from the client and includes the network and client-side time. Report which one is used; the autoscalers and the cost analysis use the Nginx value.
- The first rows (5 s, 10 s) and the last rows (110 s onward) show 0 rps because the collector was started before Locust and stopped after it. These idle rows should be trimmed, or the run bounded with `--duration`.
- The first window after the start showed p95 216 ms and Locust's maximum was 248 ms: the very first requests are slower (cold start).
- The `Remove-Item Env:...` errors after the test were harmless: the variables had been set in a different PowerShell window than the one used for cleanup.

---

## 8b. Step 5: Fixed Provisioning Baseline

**Method.** 5 replicas running the whole time (no autoscaling), `PEAK=25`, `BASE=4`, `DURATION=600`, `SEED=42`, collector running with `--duration 610`. One script, `run_fixed.ps1`, ran all six runs in order (run 1 of each pattern, then run 2), restarting the containers and waiting 60 s after the first successful request before each run. Total about 70 minutes, started 21:16, finished 22:26 on 3 Dec 2026.

**Files** (in `results\`; `.gitignore` now excludes only `__pycache__`, `*.pyc`, `*.pkl` and `.venv`): `fixed_<pattern>_run<n>_metrics.csv` (collector), `fixed_<pattern>_run<n>_stats.csv`, `_stats_history.csv`, `_failures.csv` and `_locust.log` (Locust).

**Results**

| Run | Requests (Locust) | Errors | p95 Locust | p95 collector (Nginx) | Average rps | Peak rps (5 s window) |
|-----|------------------:|-------:|-----------:|----------------------:|------------:|----------------------:|
| daily run 1 | 8,709 | 0 | 400 ms | 395 ms | 14.7 | 25.6 |
| daily run 2 | 8,717 | 0 | 350 ms | 348 ms | 14.7 | 25.6 |
| spikes run 1 | 4,332 | 0 | 540 ms | 524 ms | 7.4 | 22.6 |
| spikes run 2 | 4,349 | 0 | 590 ms | 577 ms | 7.4 | 22.4 |
| growth run 1 | 8,710 | 0 | 370 ms | 367 ms | 14.7 | 26.8 |
| growth run 2 | 8,708 | 0 | 280 ms | 271 ms | 14.7 | 25.8 |

All p95 values are cumulative over the whole 600 s run. Average rps is collector total divided by 600 s.

**Cost of the fixed setup.** 5 replicas x 600 s = 0.83 container-hours per run, about 0.042 USD at the assumed 0.05 USD per container-hour (assumption from Assignment 1, to be replaced in Assignment 2). That is about 0.0048 USD per 1,000 requests on `daily` and `growth` and about 0.0096 on `spikes`, because `spikes` carries half the traffic for the same replica-hours. Compressed-time units, useful for comparing setups, not as real prices.

**Observations**

- No errors in any run. The fixed setup always has capacity; it only gets slower under load.
- Fixed provisioning is the best case for capacity, so the scalers can at best match its latency. Their possible gain is cost (fewer replica-hours).
- Utilisation against the 25 rps ceiling is about 59 percent on `daily` and `growth` and about 30 percent on `spikes`. `spikes` is where fixed provisioning wastes the most.
- `daily` and `growth` pass the p95 <= 500 ms target in both runs. `spikes` does not (524 and 577 ms) even with all 5 replicas ready. The slow part is the bursts: 5 s p95 reached 700 to 840 ms at about 22 rps, while the `daily` run held 300 to 500 ms at 24 to 25 rps. Same replicas, so startup lag is not the cause. Hypothesis (not tested): users jump from 4 to 22 at once, so requests arrive in a bunch and queue before Nginx spreads them evenly.
- Consequence for the comparison: the 500 ms target cannot be met on `spikes` by any setup. Report p95 relative to the fixed baseline as well as against 500 ms.
- Run-to-run spread in p95 is 50 to 100 ms (`growth` 367 vs 271 ms, `spikes` 524 vs 577 ms). Isolated spikes of 1.1 to 1.4 s appear in single 5 s windows (for example `daily` run 1 at 350 s, `growth` run 1 at 570 to 580 s). Not isolated; likely laptop noise. Differences between setups smaller than this spread should not be called real.
- `serving` sometimes shows 4 while `running` is 5 at about 4 rps. With about 20 requests per 5 s window spread randomly over 5 replicas, one can get none. This is not a failure. Scalers must not use `serving` as a replica count.
- Collector request totals are about 90 higher than Locust totals (for example 8,803 vs 8,709). Earlier test showed a gap of 24. Cause not isolated; likely requests from the readiness loop that reach the Nginx log. Use Locust totals for requests and the collector for time series.
- The last collector rows (605 s partial, 610 s zero) are end-of-run and should be trimmed in analysis.

**Slow-request threshold (decided 3 Dec 2026).** `SLOW_MS = 300` in `controller/metrics.py`, so the `slow` column counts requests over 300 ms. This was checked after the six runs because the Assignment 2 draft said 500 ms. Decision: keep 300 ms (the single-replica capacity limit, already used for the capacity tests) and change the assignment instead. No rerun needed; all six runs are valid. "Slow" (a request over 300 ms, counted per 5 s) and the p95 target (500 ms, judged per run) are separate rules. `SLOW_MS` must not change for the reactive and predictive runs.

**Decision.** Fixed baseline accepted: 6 valid runs. No reruns needed.

---

## 8c. Step 6: Reactive Autoscaler (development)

**What it does.** `controller/reactive.py` reads the collector every 5 s. Replicas needed = `ceil(rps / 5)`. If p95 is above 500 ms (and no scaling action happened in the last 15 s) it adds one more. Range 1 to 5. Scale-up is immediate; scale-down is one replica at a time, only after the lower target has held for 30 s. It starts and stops containers with `docker compose up -d --scale model=N` (`--no-recreate` when scaling up) and writes the collector CSV plus `target` and `action` columns. It starts from 1 replica.

**Fixed settings for all official runs (do not change):** `PER_REPLICA_RPS=5`, `P95_LIMIT_MS=500`, `COOLDOWN_S=30`, `WARMUP_S=15`, `MIN_R=1`, `MAX_R=5`, `SLOW_MS=300`. The predictive scaler must use the same cooldown, warm-up and limits.

**Trial 1 (600 s daily, first version).** Scaling followed the load (1 to 5 at 5.2, 10.6, 15.4, 20.8 rps) and the 30 s scale-down cooldown worked, 0 errors. But requests hung for 20 to 57 s (5 s p95 values of 20,343, 35,698 and 54,562 ms; Locust maximum 57,000 ms), right after scale-downs at 430 s and 540 s. Locust sent only 8,077 requests against about 8,709 for the same pattern, because stuck users stop sending. The stalls made p95 jump, so the scaler added replicas twice at low load. Results discarded.

**Fix 1 (`nginx.conf`).** Added `proxy_connect_timeout 1s; proxy_next_upstream error timeout; proxy_next_upstream_tries 3;` inside the `location /` block. Nginx had no timeouts set, so it used its 60 s default for a replica that no longer answers.

**Trial 2 (300 s).** Slowest request 1,500 ms, no 5 s window above 2 s, 4,357 requests (the expected pattern volume), 0 errors. Nginx error log: 188 "connection refused" and 5 "timed out" lines. The refusals come from new replicas that Docker counts as running before the model has loaded (about 11 s); Nginx now retries another replica. The scaler flapped: scale-ups at 250 s (10 rps) and 290 s (4.8 rps), each right after a scale-down, which `ceil(rps/5)` would not ask for.

**Fix 2.** The "ignore the p95 rule for 15 s" warm-up now applies after any scaling action (`last_change`), not only after scale-up. Reason (hypothesis, consistent with the data): stopping a replica leaves one or two slow requests, and in a quiet 5 s window two slow requests push p95 over 500 ms.

**Trial 3 (300 s, final version).** Scale-ups at 30, 60, 85 and 100 s; scale-downs at 240, 270 and 300 s; no scale-up after a scale-down. 4,358 requests, 0 errors, overall p95 401 ms, 487 requests over 300 ms, slowest request 1,200 ms. Replica-hours 0.321 over the 300 s window (not comparable with the 600 s fixed runs).

**Observations**

- Reactive scaling lags the ramp: 5 s p95 was 627, 963, 648 and 812 ms at 95, 100, 115 and 120 s, while the replica count was one or two behind the load (16 to 24 rps). The fixed 5-replica baseline had about 130 to 250 ms at the same rates. This is the delay the predictive scaler should remove.
- Starting a replica under load slows the others: p95 stayed high for about 20 s after the scale-ups at 85 and 100 s, because the new container loads its model on the same laptop CPU.
- Scale-down is deliberately slow (one step per 30 s). At 270 s the scaler still ran 4 replicas at 7 rps (2 needed). This costs replica-hours and is a trade-off, not a bug.
- One 5 s window at 280 s showed p95 1,043 ms at 5.4 rps after the 270 s scale-down; the 15 s warm-up rule stopped it from triggering a scale-up.
- The fixed baseline was run with the old `nginx.conf` (no timeouts). The change only matters when a connection fails, and the baseline showed 0 errors and `serving` equal to 5, but this was not tested. The baseline can be rerun with the new config if exact equality is needed.

**Official runs (8 Dec 2026).** `run_reactive.ps1`, 600 s, `PEAK=25`, `BASE=4`, `SEED=42`, start at 1 replica, settings as listed above. The script was started twice (the first start was stopped after about a minute); the results below are from the complete second start, and the `daily` run 1 scaling table matches run 2 closely.

| Run | Requests (Locust) | Errors | p95 collector | Slow (>300 ms) | Average replicas | Replica-hours | Scaling actions |
|-----|------------------:|-------:|--------------:|---------------:|-----------------:|--------------:|----------------:|
| daily run 1 | 8,709 | 0 | 347 ms | 622 (7.1%) | 3.45 | 0.585 | 8 |
| daily run 2 | 8,707 | 0 | 368 ms | 741 (8.4%) | 3.46 | 0.586 | 8 |
| spikes run 1 | 3,976 | 0 | 1,704 ms | 1,254 (31.0%) | 3.56 | 0.603 | 26 |
| spikes run 2 | 4,094 | 0 | 1,490 ms | 1,267 (30.6%) | 3.58 | 0.607 | 24 |
| growth run 1 | 8,715 | 0 | 402 ms | 939 (10.6%) | 3.46 | 0.586 | 6 |
| growth run 2 | 8,723 | 0 | 359 ms | 691 (7.8%) | 3.47 | 0.588 | 6 |

Slow percentages use the collector's request totals (8,804, 8,802, 4,042, 4,146, 8,823, 8,830). Replica-hours cover the 610 s collection window; compare with fixed through average replicas (5.0 for fixed), not replica-hours.

**Observations**

- **Cost.** Average replicas were 3.45 to 3.58 against 5.0 for the fixed setup, which is about 31 percent fewer replica-hours on `daily` and `growth` and about 29 percent on `spikes`.
- **`daily` and `growth`.** p95 was 347 and 368 ms (`daily`) and 402 and 359 ms (`growth`), against 395 and 348 ms and 367 and 271 ms for the fixed baseline. The differences are within the 50 to 100 ms run-to-run spread seen in the baseline, so the two setups are not distinguishable on p95. The reactive lag shows only in a few 5 s windows during ramps (for example 615 ms at 205 s in `daily` run 1, 842 ms at 335 s in `growth` run 1).
- **`spikes` is where reactive fails.** p95 was 1,704 and 1,490 ms (fixed: 524 and 577 ms), and about 31 percent of requests were slow. Between spikes the scaler drops to 1 or 2 replicas (one step per 30 s at 4 rps), and each spike (4 to 16 to 22 rps) arrives while 1 to 3 replicas are running. 5 s p95 during spikes was 1.0 to 2.5 s. The scaler sees a window that is only partly into the jump (for example 8.0 rps, then 10.4, then 16.4), so it adds replicas in steps, and every new replica needs about 11 s plus up to 5 s to be noticed.
- **Cost against the slow responses.** Replica-hours per 1,000 requests on `spikes` were about 21 percent lower than fixed, bought with p95 about three times higher. The cheaper setup is not better here.
- **Traffic was not identical on `spikes`.** Locust sent 3,976 and 4,094 requests against 4,332 and 4,349 for the fixed baseline (5 to 8 percent fewer). Each simulated user sends at most one request per second and waits for the reply, so with 1 to 2.5 s latencies users send less. Report requests served per run next to every latency figure.
- **Scaling activity.** `daily` and `growth` used 8 and 6 scaling actions per run; `spikes` used 24 to 26 (the scaler follows every spike). No scale-up within 15 s of a scale-down appeared in any run.
- **No errors** in any run, and no stalls above 3.4 s (the Nginx fix works).

**Decision.** Reactive runs accepted: 6 valid runs. The predictive scaler (Step 7) is compared against these and against the fixed baseline. It must use only past traffic seen by the collector, never the schedule file, otherwise the forecast is an oracle and the comparison is unfair.

---

## 8d. Step 7: Predictive Autoscaler (design, code and trials, 10 Dec 2026)

This section records what was decided and why, then the code and the trial results, so the report follows it.

**Environment check (10 Dec).** `py -3.15` imports statsmodels 0.15.0 and numpy 2.5.5 without error. The final design below needs only numpy (a typical-day lookup), so statsmodels is optional.

### How the design changed

1. **Online Holt damped-trend forecast (rejected).** Fits the last 120 s of rps every 5 s, no training data. Rejected because a 120 s window cannot see a 600 s daily cycle; it only extrapolates the current trend. Wanted: a model that learns the daily cycle from past days.
2. **Profile matching (drafted, superseded).** Average rps profile from past daily CSVs; the scaler slides its last 2 min of observed rps along the profile to find the phase, then reads 15 s ahead. Superseded by the clock-based version.
3. **Clock-based seasonal lookup (chosen direction).** The scaler knows the time within the day and reads the typical-day curve at "now + 15 s", like AWS predictive scaling and Netflix Scryer. Terminology for the report: *training* = building the typical-day curve from past days; *prediction* = looking it up at the current time plus the lead time.
4. **Wall clock.** Decided to use a clock rather than guessing the day start from the first window with rps above 0 (that guess is only accurate to about 5 s and is noisy at `BASE=4`). Two ways to anchor the compressed day: (a) fixed boundary, wall-clock seconds modulo 600, Locust started on a boundary; (b) shared start timestamp passed by the run script to both Locust and the scaler. Option (b) is recommended (simpler, works with existing CSVs). **To confirm which one is used.**

### Decision rule (unchanged from reactive.py)

`eff_rps = max(observed rps, forecast max over the next 15 s)`, then the reactive `decide()` is applied: `ceil(eff_rps / 5)`, range 1 to 5, p95 > 500 ms rule with 15 s warm-up, 30 s scale-down cooldown, one replica down at a time. `PER_REPLICA_RPS=5`, `P95_LIMIT_MS=500`, `COOLDOWN_S=30`, `WARMUP_S=15`, `SLOW_MS=300` must not change. The forecast uses only past traffic or the clock, never `schedule_<pattern>.csv`.

### Training data

- The four existing `daily` runs (`fixed_daily_run1/2`, `reactive` daily run 1/2) all use `SEED=42`. They are one traffic schedule measured four times, not four different days. Averaging them only smooths measurement noise.
- Their CSVs also contain idle rows at the start and end (collector starts before Locust and stops after it), with different offsets per run.
- **Decision (user):** more days of data are needed, "the real thing, not a toy". Train on 7 to 10 different days and test on a different day.
- Planned training days: generated with different seeds; each day varies in peak height (about +-20%), peak timing (+-20 to 30 s) and noise; include 1 or 2 odd days.
- Training days need no Docker: the profile only needs rps over time, so the schedule generator can produce them in seconds. Rerunning fixed provisioning 10 times would cost about 100 minutes for no extra information.
- `SEED=42` stays as the held-out test day, so existing fixed and reactive runs remain valid for the comparison. The four existing `daily` runs must **not** go into training (otherwise the forecast is trained on the test day).
- If extra test days with new seeds are added, fixed and reactive must be rerun on those days.
- Optional realism: scale a public trace to the 25 rps peak and cut each real day into a 600 s day. Candidates (from memory, not verified, check before citing): Azure Functions trace (per-minute invocation counts, 14 days) and NASA HTTP logs (two months).

### The three traffic patterns and the predictive scaler

- `daily`: smooth cycle from about 4 rps up to 25 and back. The only pattern the profile matches.
- `spikes`: base about 4 rps with 5 sudden jumps to about 22 rps at random times. The profile has no information about them.
- `growth`: steady climb from about 4 to 25 rps with no fall. The clock forecast says about 25 rps at 300 s while real traffic is about 14, so it over-provisions.
- The same daily profile is used on all three patterns. Mismatch on `spikes` and `growth` is expected behaviour, a result for the research question, not a bug. The reactive rule is the only correction there.

### Edge cases to handle and demonstrate (proposals, not implemented)

- **No-show** (forecast says high, traffic stays at base): the max rule keeps replicas up until the clock moves on, then scale-down takes 30 s per replica, so up to about 2 minutes of wasted replica time. Planned fix: compare each forecast with what arrived 15 s later; if observed stays below about half of the forecast for about 30 s, stop trusting the forecast and use reactive only, with faster scale-down.
- **Surge** (forecast says low, much more traffic arrives): behaviour equals reactive, late by about 11 s startup plus up to 5 s for Nginx; p95 rises meanwhile. Above 25 rps nothing helps (5 replica cap). Possible trade-off: headroom (forecast x 1.2) or a high percentile of the training days instead of the mean.
- Report both as measured behaviour at the edges: the floor is reactive-level performance, the price of a wrong forecast is idle replica-hours.

### Demo plan

- 3-minute scenarios with a live plot of rps, forecast, replica count and p95, not a 10-minute run.
- Scenarios: normal day (replicas start before the ramp, recorded fixed and reactive plots beside it); no-show; surge.
- Needs two new `PATTERN` values in `locustfile.py` (no-show, surge).
- Only one member has Docker, so the demo runs on that laptop. Keep recorded runs as a backup because startup time varies.
- Label compressed demo days clearly: in 180 s the 11 s startup is a bigger share of the day than in 600 s.

### Statements for the report

- The profile is trained on earlier days; the test day is a different day.
- The day clock is given to the scaler (shared start time), which stands in for a real wall-clock reading. A real day is 24 h and cannot be tested, so the day is compressed.
- Gains are expected on `daily` only; no benefit on `spikes` and `growth` is a valid result.
- Forecast error (MAPE or RMSE) is computed as the `forecast` column (value 15 s ahead) against `rps` three rows later.

### Code and trials (10 Dec 2026)

**Training data (`make_history.py`).** 8 training days, seeds 1 to 8 (never 42), same raised-cosine daily shape as `locustfile.py`, `BASE=4`, `PEAK=25`. Variation: peak height 0.85, 1.00, 0.84, 1.04, 1.11, 1.09 (x peak range), timing shifts of -14 to +18 s, plus two odd days: seed 7 quiet (x0.55, max 16.3 rps) and seed 8 late peak (x1.10, shifted +60 s). Profile: 600 points, mean peak 24.2 rps at 304 s. Held-out test day (seed 42) against the mean profile: MAE 1.07 rps, RMSE 1.30 rps (the forecast-error floor for `daily`, computed without Docker). Files in `results/history/`.

**Scaler (`controller/predictive.py`).** Reads the profile (`mean` column, headroom 1.0) and the day clock (`--start` unix time, shared with Locust). Every 5 s: forecast = max of the profile over the next 15 s. `eff_rps = max(observed rps, forecast)`, then the reactive `decide()` (same limits, p95 rule, warm-up and cooldown). Reality check: each forecast is compared with the rps observed 15 s later (forecasts of 3 rps or more only); if observed rps is below half of the forecast for 6 ticks (30 s), `trusted` = 0 and the forecast is ignored until a forecast matches again. Scale-down stays one replica per 30 s (must match the reactive runs). Not used in official runs: `--col p90`, `--headroom`. **Settings are fixed from here on; do not tune on the `SEED=42` test day.**

**Run script (`run_predictive.ps1`).** Built from the reactive script: containers restart at 1 replica, 60 s wait after the first successful request, then a shared start timestamp (now + 10 s) is passed to the scaler (`--start`, `--duration 620`) and Locust waits for it. Files: `results\predictive_<pattern>_run<n>_*` (same names as fixed and reactive).

**Trial 1 (manual two-window start): invalid.** The scaler's day clock started about 75 s before Locust (first traffic at 115 s, day 78). The forecast therefore ran about 75 s ahead of the traffic, the scaler over-provisioned on the ramp (4 replicas at 9.6 rps), and the 650 s window ended before the ramp-down finished. Totals: 8,470 requests, 0 errors, p95 675 ms, 1,381 slow, average replicas 3.70. Not comparable, discarded. Useful side result: during the idle period the reality check tripped at 80 s (`trusted` = 0), the forecast was ignored, and replicas fell from 2 to 1 at 110 s; it recovered when traffic arrived at 120 s. This is the no-show behaviour (evidence for the demo). It also shows the cost: the scaler had already gone up to 2 at 75 s because the check needs about 30 s to trip. Unexplained: 5 s p95 of 0.6 to 1.9 s at 375 to 495 s with 5 replicas at 22 to 26 rps, where the fixed baseline held about 300 to 500 ms. Did not repeat in trial run 0.

**Smoke test (alignment).** A 90 s run with `DURATION=90` played the whole daily cycle in 90 s, so the replicas rose and the latency figures mean nothing (mistake in the test, not in the scaler). It still showed the alignment: forecast filled from `t_s` 10 (day 0), first traffic at 15 s. Script runs to the end without errors.

**Trial run 0 (`daily`, `SEED=42`, 600 s, 12:10 to 12:22).**

| Measure | Predictive run 0 | Reactive daily run 1 / 2 | Fixed daily run 1 / 2 |
|---------|-----------------:|-------------------------:|----------------------:|
| Requests (Locust) | 8,693 | 8,709 / 8,707 | 8,709 / 8,717 |
| Errors | 0 | 0 / 0 | 0 / 0 |
| p95 collector | 376 ms | 347 / 368 ms | 395 / 348 ms |
| Slow (>300 ms) | 742 (8.4% of 8,788) | 622 (7.1%) / 741 (8.4%) | not counted |
| Average replicas | 3.56 | 3.45 / 3.46 | 5.0 |
| Scaling actions | 8 | 8 / 8 | 0 |

Scale-ups at 45, 115, 170 and 185 s; scale-downs at 445, 500, 540 and 615 s. The Locust total is 0.2% below the reactive run, the collector total is 95 above Locust (same readiness-request gap as before).

Observations:
- p95 and the slow share are not distinguishable from reactive or fixed (differences within the 50 to 100 ms run-to-run spread). One run only.
- The first scale-up at 45 s (5.0 rps, forecast 5.1) is forecast-driven.
- The forecast leads observed rps by only about 1 to 2 rps on the ramp (15.4 against 14.8 rps at 170 s). The compressed daily curve rises about 0.1 rps per second, so 15 s ahead is about 1.5 rps, roughly 0.3 replica. Hypothesis: this is why the gain on `daily` is small; the cycle is slow compared with the 15 s lead time.
- At 185 s the scale-up to 5 came from the p95 rule (1,141 ms), not from the forecast (16.6 rps asks for 4).
- 5 s p95 reached 1,473 and 1,141 ms at 170 and 185 s, during scale-ups at 3 to 4 replicas. Hypothesis (consistent with reactive trial 3): a new replica loading its model slows the running ones on the shared CPU, so predictive moves this cost earlier but does not remove it. Not tested.
- Average replicas are not yet comparable: the predictive window is 620 s with about 10 s idle before day 0 at 1 replica, the reactive window 610 s. The analysis must use day 0 to 600 only.
- To check: that `trusted` is 1 on every row (the printed table showed only the action rows) and that the first non-zero rps appears at about day 0.
- This trial ran on the test day, so nothing was tuned from it. The official runs use the same code and settings.

### Official predictive runs (10 Dec 2026, 16:52 to 18:04)

`run_predictive.ps1`, 600 s, `PEAK=25`, `BASE=4`, `SEED=42`, start at 1 replica, profile `mean`, headroom 1.0, laptop plugged in and idle. Order: daily, spikes, growth for run 1, then run 2.

| Run | Requests (Locust) | Errors | p95 collector | Slow (>300 ms) | Average replicas | Scaling actions |
|-----|------------------:|-------:|--------------:|---------------:|-----------------:|----------------:|
| daily run 1 | 8,707 | 0 | 397 ms | 848 (9.6%) | 3.55 | 8 |
| daily run 2 | 8,701 | 0 | 339 ms | 587 (6.7%) | 3.60 | 10 |
| spikes run 1 | 4,015 | 0 | 1,794 ms | 1,095 (26.7%) | 3.49 | 21 |
| spikes run 2 | 4,227 | **16** | 837 ms | 1,090 (25.3%) | 3.95 | 18 |
| growth run 1 | 8,711 | 0 | 286 ms | 377 (4.3%) | 4.09 | 6 |
| growth run 2 | 8,712 | 0 | 278 ms | 322 (3.7%) | 4.11 | 6 |

Slow percentages use the collector request totals (8,804, 8,796, 4,093, 4,308, 8,816, 8,816). Scaling actions are counted from the printed up/down rows and include the final scale-down after traffic ended (t_s 615 or 620); Step 8 recomputes everything from the CSVs over day 0 to 600 only. The predictive window is 620 s with about 10 s idle before day 0, the reactive window 610 s, so average replicas are only roughly comparable until trimmed.

**Comparison (2 runs each)**

| Pattern | Setup | p95 (ms) | Slow share | Average replicas |
|---------|-------|---------:|-----------:|-----------------:|
| daily | fixed | 395 / 348 | not counted | 5.0 |
| daily | reactive | 347 / 368 | 7.1% / 8.4% | 3.45 / 3.46 |
| daily | predictive | 397 / 339 | 9.6% / 6.7% | 3.55 / 3.60 |
| spikes | fixed | 524 / 577 | not counted | 5.0 |
| spikes | reactive | 1,704 / 1,490 | 31.0% / 30.6% | 3.56 / 3.58 |
| spikes | predictive | 1,794 / 837 | 26.7% / 25.3% | 3.49 / 3.95 |
| growth | fixed | 367 / 271 | not counted | 5.0 |
| growth | reactive | 402 / 359 | 10.6% / 7.8% | 3.46 / 3.47 |
| growth | predictive | 286 / 278 | 4.3% / 3.7% | 4.09 / 4.11 |

**Observations**

- **`daily`: no measurable gain.** p95 and slow share are inside the 50 to 100 ms run-to-run spread (the two predictive runs differ by 58 ms from each other, as much as any difference to reactive). Average replicas are about 3 to 4 percent higher than reactive. The reactive scaler was already at the fixed baseline's p95 on this pattern, so there was little latency left to gain; the only possible gain was cost, and it did not appear. Hypothesis: the compressed cycle rises about 0.1 rps per second, so 15 s of warning is about 0.3 replica (trial run 0), and starting a replica under load slows the others, so starting early moves the cost rather than removing it. Not tested.
- **`spikes`: no clear gain, large run-to-run spread.** p95 1,794 and 837 ms (reactive 1,704 and 1,490; fixed 524 and 577), slow share 25 to 27 percent against 31 percent for reactive. The two predictive runs differ by a factor of two, so the difference to reactive should not be called real. The forecast is wrong by design here: replicas were held at 4 to 5 while traffic was 4 rps (215 s in run 1 with forecast 19.6; 150 to 230 s in run 2), which is the over-provisioning failure mode.
- **Reality check works on `spikes`.** `trusted` fell to 0 at about 245 s (run 1) and about 150 s (run 2), the forecast was ignored and replicas stepped down to 1 to 3. Trade-off seen in run 1: at 315 s a spike arrived with 1 replica and p95 reached 2,165 to 2,405 ms; with the forecast still trusted, replicas would have been up but the idle cost higher.
- **`spikes` run 2 had 16 HTTP 502 errors** (about 0.4 percent of requests). All fixed and reactive runs had 0 errors. Cause not isolated. Hypothesis: the scale-up from 2 to 5 replicas at 315 s (also 2 to 4 at 70 s) left several new containers listed in Docker DNS but still loading the model, and Nginx's 3 tries all hit containers that refuse connections. To check: which rows of `predictive_spikes_run2_metrics.csv` have `errors` above 0. Report the run as found; it is a failure mode of large simultaneous scale-ups, not of the forecast.
- **`growth`: fewer slow requests, but more replicas, by over-provisioning.** Slow share 4.3 and 3.7 percent against 10.6 and 7.8 percent for reactive, and p95 286 and 278 ms against 402 and 359, at 4.09 and 4.11 average replicas against 3.46 and 3.47 (about 18 percent more; saving against fixed falls from about 31 to about 18 percent). The forecast (the daily profile) is ahead of the real traffic for most of the run (forecast 15.4 rps against 9.4 observed at 170 s, 20.1 against 11.0 at 220 s), so it works as extra headroom. This is not better prediction.
- **The reality check did not trip on `growth`.** Observed rps stayed above half of the forecast (9.4 against 15.4 is 0.61), so the 50 percent rule never fired. The rule was fixed before the runs and is not changed.
- **Cost against fixed.** Average replicas 3.5 to 4.1 against 5.0 on every pattern, so predictive still saves about 18 to 30 percent of replica-hours against fixed.
- **Traffic not identical on `spikes`.** Locust sent 4,015 and 4,227 requests against 4,332 and 4,349 for fixed (users send less when latency is high). Report requests served next to every latency figure.
- **Answer to the research question (n = 2 per cell, one laptop):** on `daily` forecasting did not improve latency or cost over reactive; on `spikes` it did not help and showed the same lag as reactive; on `growth` it cut slow requests only by running more replicas. Report as found.

### Fourth pattern: bursts (added 10 Dec 2026, after the first official predictive runs)

**Why.** None of `daily`, `spikes` and `growth` is a sharp change on a repeatable schedule: `daily` is too gentle for a 15 s lead time, `spikes` are random, `growth` never repeats. The first results therefore show no gain from forecasting. `bursts` tests the case where forecasting should help (like a scheduled campaign): 3 bursts near 120, 300 and 480 s, each about 60 s at 80 to 100 percent of `PEAK`, `BASE` (4 rps) in between, start jitter of +-5 s, the same every day. State in the report that this pattern was added after seeing the results on the other three. The scaler is not tuned: `predictive.py` and its settings are unchanged.

**Files changed.** `locustfile.py` (new `bursts` branch), `make_history.py` (`--pattern bursts`, writes `results/history_bursts/`), `run_predictive.ps1` (uses `results\history_bursts\profile.csv` when the pattern is `bursts`).

**Training data.** 8 days (seeds 1 to 8, never 42); odd days: seed 7 with bursts at 0.6 of normal height, seed 8 with bursts 30 s late. Profile mean peak 22.9 rps at 153 s. Held-out test day (seed 42) against the mean profile: MAE 1.35 rps, RMSE 2.49 rps (`daily`: 1.07 and 1.30). Step changes cannot be forecast as precisely as a smooth curve.

**Preview of the test day (`SEED=42`, `PEAK=25`, `BASE=4`).** About 4 rps between bursts; bursts of about 20, 21 and 23 to 25 rps, each about 60 s, near 120, 300 and 480 s.

**Expectation.** Lead time is 15 s, but a new replica needs about 11 s plus up to 5 s for Nginx to notice it, so the margin is small and a gain is not guaranteed. Whatever happens is reported as found.

**Runs (10 Dec 2026, 18:28 to 19:44).** `bursts`, `SEED=42`, 600 s, same conditions as before. Fixed run 1 was started twice (the first start was stopped after about 70 s); the results are from the complete second start. Check: `results\fixed_bursts_run1_metrics.csv` should have about 122 rows.

| Setup | Run | Requests (Locust) | Errors | p95 collector | Slow (>300 ms) | Average replicas |
|-------|----:|------------------:|-------:|--------------:|---------------:|-----------------:|
| fixed | 1 | 5,586 | 0 | 638 ms | not printed | 5.0 |
| fixed | 2 | 5,545 | 0 | 637 ms | not printed | 5.0 |
| reactive | 1 | 5,107 | **27** (HTTP 502) | 1,904 ms | 1,218 (23.5% of 5,174) | 3.37 |
| reactive | 2 | 4,893 | 0 | 2,090 ms | 1,459 (29.4% of 4,956) | 3.29 |

**Observations (fixed and reactive on `bursts`)**

- Fixed is the latency floor but still misses the 500 ms target: overall p95 637 to 638 ms, and 5 s p95 of 500 to 940 ms during each burst (20 to 24 rps on 5 replicas), the same bunching effect seen on `spikes`. Between bursts p95 is about 100 ms. 0 errors.
- Reactive saves about 33 to 34 percent of replicas (3.37 and 3.29 against 5.0) but p95 is 3 times the fixed value and 23 to 29 percent of requests are slow. The scaler drops to 1 or 2 replicas between bursts (one step per 30 s at 4 rps) and each burst arrives at 1 to 2 replicas; 5 s p95 was 1.5 to 3.0 s at the burst starts (130, 305 and 490 s).
- Reactive run 1 had 27 HTTP 502 errors (0.5 percent). Scale-ups of 2 to 3 replicas at once (for example 1 to 3 at 130 s, 1 to 4 at 490 s) are the likely cause: new containers count as running before the model has loaded and Nginx's 3 tries can all hit them. Not isolated. Reactive run 2 had the same jumps and 0 errors.
- Locust sent fewer requests under reactive (4,893 and 5,107 against 5,545 and 5,586 for fixed): users send less when latency is high. Report requests served next to every latency figure.

**Predictive on `bursts`, first attempt: wrong profile, not a valid test.** The `forecast` column matches the `daily` runs (5.1 at t_s 45, 10.0 at 115, 22.7 to 23.4 at 255 to 310 s, where the bursts profile has nothing), so the scaler used `results\history\profile.csv` instead of `results\history_bursts\profile.csv`: the `$prof` edit in `run_predictive.ps1` was not applied (confirmed: line 24 still had `--profile $profile`; fixed on 11 Dec). The runs are a valid "forecast for the wrong pattern" case and are kept in `results\bursts_daily_profile\`, but they are not the `bursts` predictive result.

| Setup | Run | Requests (Locust) | Errors | p95 collector | Slow (>300 ms) | Average replicas |
|-------|----:|------------------:|-------:|--------------:|---------------:|-----------------:|
| predictive (daily profile) | 1 | 5,350 | 0 | 1,261 ms | 1,020 (18.8% of 5,412) | 3.88 |
| predictive (daily profile) | 2 | 5,302 | **21** (HTTP 502) | 1,299 ms | 1,174 (21.9% of 5,360) | 3.71 |

Seen in these runs: the daily forecast ramps up before the first burst, so 3 replicas were running when it started (reactive: 1); the reality check then tripped (`trusted` = 0 at about 255 to 285 s and 430 to 490 s) because the daily profile forecasts 22 to 23 rps at 4 rps, replicas fell to 2 to 3, and the second and third bursts arrived at 2 to 3 replicas (p95 1.2 to 2.6 s). Part of the lower p95 against reactive is luck of the daily ramp and about 13 percent more replicas.

**Predictive on `bursts`, rerun with the bursts profile (11 Dec 2026, 00:14 to 00:38).** `run_predictive.ps1` fixed (`--profile $prof`), invalid runs moved to `results\bursts_daily_profile\`. The forecast now reads about 4.0 rps between bursts and 6.5, 14.3 and 19.5 rps at t_s 110, 115 and 120, before the first burst (traffic starts rising at about t_s 130).

| Setup | Run | Requests (Locust) | Errors | p95 collector | Slow (>300 ms) | Average replicas |
|-------|----:|------------------:|-------:|--------------:|---------------:|-----------------:|
| predictive (bursts profile) | 1 | 5,526 | 0 | 751 ms | 1,457 (26.0% of 5,594) | 3.77 |
| predictive (bursts profile) | 2 | 5,541 | 4 (HTTP 502) | 756 ms | 1,150 (20.5% of 5,606) | 3.72 |

**Observations**

- **Tail latency improves a lot against reactive.** p95 751 and 756 ms against 1,904 and 2,090 ms (reactive) and 638 and 637 ms (fixed). Requests served are close to fixed (5,526 and 5,541 against 5,586 and 5,545) and well above reactive (5,107 and 4,893), because users are not slowed as much.
- **Why.** The forecast ramps replicas up before each burst: 4 replicas were running when each burst began (reactive: 1 to 2) and 5 within about 5 s. The reality check never tripped (`trusted` = 1 on every printed row).
- **Cost.** Average replicas 3.77 and 3.72 against 3.37 and 3.29 (reactive, about 13 percent more) and 5.0 (fixed, about 25 percent fewer). Replica-hours per 1,000 requests served, from the printed totals (windows not trimmed): about 0.116 and 0.114 (predictive), 0.110 and 0.112 (reactive), 0.149 and 0.150 (fixed). So per request served predictive costs about the same as reactive and about 23 percent less than fixed. Step 8 recomputes this over day 0 to 600.
- **The 300 ms slow share does not separate the setups on this pattern.** Predictive 26.0 and 20.5 percent, reactive 23.5 and 29.4 percent. The Locust percentile table of fixed shows 66% at 290 ms and 75% at 360 ms, so roughly a third of fixed requests are over 300 ms: 5 replicas at 20 to 24 rps are already above that line. Use p95 and requests served for `bursts`; Step 8 counts the fixed slow share from the CSV.
- **Errors.** 0 and 4 HTTP 502 (reactive 27 and 0; predictive with the daily profile 0 and 21). The one jump of 2 replicas at once (1 to 3 at 115 s in run 2) coincides with the 4 errors; consistent with the earlier hypothesis, not tested.
- **Cost of starting early.** Starting a replica still disturbs a quiet system: 5 s p95 of 1,048 ms at t_s 295 (4 rps, run 1), 566 ms at 450 and 1,117 ms at 475 (run 2), each while a replica was starting. In run 1 the 450 s scale-up (forecast 4.0) was triggered by the p95 rule, not the forecast.
- **Caveats for the report.** The pattern was added after the first three showed no gain. The bursts repeat at nearly fixed times by construction (+-5 s jitter in training and test), which favours a time-based forecast; real campaigns drift more. 2 runs per cell, one laptop. The test day is seed 42, not used in training, and nothing was tuned on it.
- **Answer to the research question (four patterns, n = 2 each).** Forecasting helped when load jumps sharply at predictable times (`bursts`: p95 about 60 percent lower than reactive at similar cost per request served). It did not help when load changes gradually (`daily`), randomly (`spikes`) or without repeating (`growth`, where fewer slow requests came only from running more replicas).

### Step 7 plan

| Sub-step | Task | Status |
|----------|------|--------|
| 7a | Generate 7 to 10 training days (different seeds) from the locustfile schedule generator, save as CSV | Done (`controller/make_history.py`, 8 days) |
| 7b | Build the typical-day profile from the training CSVs (numpy, trimmed, smoothed) | Done (`results/history/profile.csv`, columns `mean` and `p90`) |
| 7c | `controller/predictive.py`: clock lookup, 15 s lead time, reactive `decide()` as safety net, `forecast` column | Done, trial run 0 passed |
| 7d | Shared start time in the run script (Locust and scaler begin the day together) | Done (`run_predictive.ps1`) |
| 7e | Reality check for no-show and surge (and headroom if used) | No-show check coded (`trusted` column); seen once by accident in invalid trial 1; surge and headroom not tested |
| 7f | Trial runs (300 s), then 6 official runs on `SEED=42` (3 patterns x 2) | Done: trial run 0, then 6 official runs on 10 Dec (16:52 to 18:04) |
| 7g | No-show and surge patterns in `locustfile.py`, 3-minute demo scenarios, live plot | Not started |

---

## 8e. Step 8: Analysis (11 Dec 2026)

**Script.** `controller/analyze.py` reads every `<setup>_<pattern>_run<n>_metrics.csv`, `_stats.csv` and `_stats_history.csv` (4 patterns x 3 setups x 2 runs = 24 runs), trims each run to the 600 s of traffic (start = first timestamp in `_stats_history.csv`) and writes `results/analysis/`: `summary.md`, `runs.csv`, `by_setup.csv` (and PNG plots if matplotlib is installed; not confirmed). Cost = average replicas x 600 s x 0.05 USD per container-hour per 1,000 requests served (compressed-time units, for comparing setups only). Average replicas are now trimmed to the traffic window and **replace** the untrimmed figures in sections 8b to 8d (for example reactive `daily` 3.49 and 3.50, not 3.45 and 3.46). Requests are collector counts. p95 is the whole-run Locust value (rounded by Locust).

**Results (run 1 / run 2)**

| Pattern | Setup | p95 (ms) | Requests | Errors | Slow >300 ms (%) | Windows >500 ms (%) | Avg replicas | Cost per 1,000 req vs fixed |
|---------|-------|---------:|---------:|-------:|-----------------:|--------------------:|-------------:|----------------------------:|
| daily | fixed | 400 / 350 | 8803 / 8798 | 0 / 0 | 9.9 / 7.1 | 12.4 / 5.0 | 5.00 | - |
| daily | reactive | 350 / 370 | 8804 / 8802 | 0 / 0 | 7.1 / 8.4 | 10.7 / 9.1 | 3.49 / 3.50 | -30% |
| daily | predictive | 400 / 340 | 8797 / 8796 | 0 / 0 | 9.6 / 6.7 | 13.3 / 9.9 | 3.60 / 3.67 | -27% |
| spikes | fixed | 540 / 590 | 4417 / 4432 | 0 / 0 | 19.8 / 23.4 | 15.7 / 19.8 | 5.00 | - |
| spikes | reactive | 1700 / 1500 | 4042 / 4146 | 0 / 0 | 31.0 / 30.6 | 29.8 / 31.4 | 3.57 / 3.59 | -23% |
| spikes | predictive | 1900 / 840 | 4089 / 4308 | 0 / 16 | 26.8 / 25.3 | 25.0 / 23.1 | 3.54 / 4.02 | -20% |
| growth | fixed | 370 / 280 | 8822 / 8816 | 0 / 0 | 8.2 / 3.8 | 6.6 / 3.3 | 5.00 | - |
| growth | reactive | 410 / 360 | 8823 / 8759 | 0 / 0 | 10.6 / 7.8 | 10.7 / 8.3 | 3.43 / 3.44 | -31% |
| growth | predictive | 290 / 280 | 8778 / 8785 | 0 / 0 | 4.3 / 3.7 | 5.8 / 0.8 | 4.10 / 4.12 | -17% |
| bursts | fixed | 650 / 650 | 5668 / 5627 | 0 / 0 | 31.3 / 32.1 | 29.8 / 29.8 | 5.00 | - |
| bursts | reactive | 1900 / 2100 | 5159 / 4945 | 27 / 0 | 23.6 / 29.5 | 24.2 / 30.8 | 3.36 / 3.27 | -26% |
| bursts | predictive | 750 / 760 | 5589 / 5606 | 0 / 4 | 26.1 / 20.5 | 30.8 / 21.5 | 3.79 / 3.76 | -24% |

Scaling actions (trimmed): daily 8 / 8 reactive and 7 / 9 predictive; spikes 26 / 24 and 20 / 17; growth 6 / 6 and 6 / 6; bursts 15 / 17 and 15 / 16.

**Forecast error (15 s ahead against the rps measured 3 rows later)**

| Pattern | MAE (rps) | RMSE (rps) | MAPE (%) | Forecast ignored by reality check (% of rows) |
|---------|----------:|-----------:|---------:|----------------------------------------------:|
| daily | 0.92 / 0.99 | 1.17 / 1.24 | 6 / 8 | 0 / 0 |
| spikes | 9.15 / 8.89 | 11.24 / 11.02 | 200 / 197 | 37 / 33 |
| growth | 6.97 / 6.97 | 8.99 / 8.99 | 42 / 42 | 0 / 0 |
| bursts | 1.63 / 1.80 | 3.07 / 3.47 | 19 / 23 | 0 / 0 |

The pre-run floor from `make_history.py` (training days against the seed 42 day) was RMSE 1.30 for `daily` (measured 1.17 and 1.24) and 2.49 for `bursts` (measured 3.07 and 3.47; cause of the extra error not isolated).

**Findings**

- **`daily`: no gain, although the forecast is accurate** (MAPE 6 to 8 percent). p95, slow share and windows over 500 ms are within the run-to-run spread; predictive uses about 3 to 5 percent more replicas than reactive (3.60 and 3.67 against 3.49 and 3.50). A good forecast does not help when load rises slowly: about 0.1 rps per second, so a 15 s lead is about 1.5 rps.
- **`spikes`: small, unexplained difference, large spread.** Slow share 26.8 and 25.3 percent against 31.0 and 30.6 (reactive), windows over 500 ms 25.0 and 23.1 against 29.8 and 31.4: the ranges do not overlap, but whole-run p95 is 1900 and 840 ms against 1700 and 1500, predictive run 2 used 4.02 replicas and had 16 HTTP 502 errors, and the forecast itself is useless here (MAPE about 200 percent, ignored by the reality check in about a third of the rows). Earlier wording "no clear gain" stands for p95 and cost; do not present the slow-share difference as forecasting skill. Mechanism not tested (possible: forecast held extra replicas at moments that happened to coincide with spikes). Fixed is far better than both (p95 540 and 590 ms).
- **`growth`: fixed-level latency at about 4.1 replicas, by over-forecasting.** p95 290 and 280 ms (fixed 370 and 280, reactive 410 and 360), but 20 percent more replicas than reactive (4.10 and 4.12 against 3.43 and 3.44); saving against fixed -17 percent instead of -31. The forecast is ahead of real traffic (MAE about 7 rps, MAPE 42 percent) and acts as headroom, not as prediction.
- **`bursts`: lower extreme tail, similar cost per request served.** p95 750 and 760 ms against 1900 and 2100 (reactive) and 650 (fixed); 5,589 and 5,606 requests served against 5,159 and 4,945 (reactive) and 5,668 and 5,627 (fixed); cost per 1,000 requests -24 percent against fixed (reactive -26). **But the slow share and the share of windows over 500 ms are mixed**: predictive run 1 is worse than reactive run 1 (26.1 against 23.6 percent slow, 30.8 against 24.2 percent windows), run 2 is better (20.5 against 29.5, 21.5 against 30.8). Windows over 500 ms is about 30 percent for every setup because the bursts occupy 180 s of 600 (30 percent of the windows) and even 5 replicas have p95 above 500 ms at 20 to 24 rps (fixed 29.8 percent). The gain is in how bad the worst requests are (p95 over all requests), not in how often latency exceeds 300 or 500 ms. Reactive also served 8 to 13 percent fewer requests (users send less when latency is high), so its request mix is lighter.
- **Forecast accuracy alone does not predict benefit.** `daily` has the most accurate forecast and no gain; `bursts` has a rougher forecast (MAPE 19 to 23 percent) and the only clear gain, because load changes sharply within the lead time and on schedule.
- **Cost against fixed.** Predictive saves 17 to 27 percent of replica cost per request served (growth -17, spikes -20, bursts -24, daily -27); reactive saves 23 to 31 percent.
- **Errors.** HTTP 502 only in reactive `bursts` run 1 (27), predictive `spikes` run 2 (16) and predictive `bursts` run 2 (4); fixed had none. All follow large simultaneous scale-ups (hypothesis, not tested).
- **Answer to the research question (4 patterns, 2 runs each, one laptop).** Forecasting improved the worst-case latency only on `bursts` (sharp, repeating load) and did not help on `daily`, `spikes` or `growth`, where its apparent gains came from extra replicas or are not explained. `bursts` was added after the first three patterns showed no gain, and it repeats at nearly fixed times by construction.

**Remaining.** Plots (`timeline_<pattern>.png`, `summary_bars.png`) if matplotlib is installed; copy `summary.md` tables into the report; demo (no-show and surge scenarios, section 8d); Assignment 1 numbers update (DistilBERT, 5 rps per replica); Assignment 2 and the final report; viva preparation.

---

## 9. Issues and Fixes Log

| Issue | Cause | Fix |
|-------|-------|-----|
| `git push` rejected (non-fast-forward) | Remote repo had a commit the local repo lacked | `git pull origin main --allow-unrelated-histories`, then push |
| Capacity run 1 showed `None` | Early failures plus cumulative p95 plus coarse steps | Stats reset per step, 1-user steps, health check before Locust |
| Startup run 5 gave 23.2 s | `$seen` not reset, loop never ran | Run excluded; reset `$seen = @{}` before every run |
| Sanity run: 2401 failed requests, `ConnectionRefusedError` | Docker Desktop not running, so no containers existed | Start Docker Desktop, check with `docker ps`, rerun |
| `502 Bad Gateway` right after `up --scale model=5` | Nginx up, but no model container ready yet (startup 10 to 28 s) | Wait loop until the first request succeeds, then about 10 s more |
| Uneven load split (4/5/6) | Nginx picks randomly among DNS results | Expected behaviour; evens out with more requests |
| DistilBERT throughput collapsed above 5 to 6 rps per replica | Overlapping requests throttled each other under 0.5 CPU | Added a lock so each replica runs one inference at a time |
| Locust `IndentationError` at `locustfile.py` line 48 | `@task` indented 8 spaces instead of 4 | Regex replace to 4 spaces, checked with `py -3.15 -m py_compile` |
| 5 replicas gave about 32 rps at PEAK=40 instead of 45 | Replicas, Nginx and Locust share one laptop CPU | `PEAK=25`, planning value 5 rps per replica, p95 target 500 ms |
| Assignment 2 draft said slow = over 500 ms, collector uses 300 ms | `SLOW_MS = 300` in `metrics.py`; the draft was written before Step 5 | Kept 300 ms, assignment changed to 300 ms; no rerun |
| Reactive trial: requests hung 20 to 57 s after scale-down | Nginx default 60 s connect timeout on a removed replica | `proxy_connect_timeout 1s`, `proxy_next_upstream error timeout`, `proxy_next_upstream_tries 3` |
| Reactive trial: scaler removed a replica and added it back 10 s later | Slow requests after a scale-down pushed p95 over 500 ms in a quiet window | Ignore the p95 rule for 15 s after any scaling action |
| Predictive spikes run 2: 16 HTTP 502 errors | Not isolated; probably several new replicas not yet loaded when Nginx tried them after a large scale-up (2 to 5) | Reported as found; check `errors` rows in the CSV |
| Predictive bursts runs used the daily profile (forecast 22 to 23 rps at 4 rps) | `$prof` edit missing in `run_predictive.ps1`, so `--profile` still pointed to `results\history\profile.csv` | Runs moved to `results\bursts_daily_profile\`; script fixed and printed profile path; rerun |
| Reactive bursts run 1 and predictive bursts run 2: 27 and 21 HTTP 502 | Not isolated; probably scale-ups of 2 to 3 replicas at once while new containers still load the model | Reported as found |
| Predictive trial 1: forecast ran about 75 s ahead of the traffic | Two windows started by hand; Locust began 75 s after the scaler's day clock | `run_predictive.ps1` passes one shared start timestamp to both |
| Predictive smoke test: replicas rose to 5 and p95 was 2.2 s | `DURATION=90` played the whole daily cycle in 90 s | Test was only for alignment; numbers ignored |

---

## 10. Open Items and Risks

- Locust and containers share one machine, which may distort results at high load.
- Single-run results are noisy; run each experiment 2 or 3 times.
- Startup time varies (8.9 to 27.5 s), so the predictive lead time is set to 20 s and the reactive safety net covers slow starts.
- Reference details and prices in Assignment 1 still need to be checked against current sources before submission.
- Assignment 1 text still describes the toy-model numbers (35 rps per replica, 150 rps peak, 5 replicas as 175 rps capacity). Update before final submission if the report is reused.
- The 5-replica p95 of 500 ms is cumulative over the run. The collector's per-5-second p95 will show where the tail sits.
- Five replicas share one host CPU; capacity is sub-linear (about 5 rps each instead of 9). Cause not isolated.
- The 15 s lead time was measured with no load; startup under traffic may be slower.

---

## 11. Next Steps

**Decision (22 Nov 2026):** replace the toy TF-IDF model with DistilBERT sentiment (Hugging Face, CPU only, named in the proposal). Only the model service changes. The toy-model measurements stay in this log as the pipeline-validation stage. After the switch: redo capacity (2 runs) and startup (several runs), then rescale the traffic peak to the new capacity (`PEAK`). The planning values above (35 rps, 20 s lead time) apply only to the toy model.

**Team note:** only one member has Docker. All official experiments run on that one machine so conditions stay identical. Other members work on pure-Python parts (scaler decision logic, forecaster, cost model, analysis and plots) using schedule files and shared result CSVs.


1. Back up `results\fixed_*` outside the repo (results are no longer ignored by git).
2. Step 7: predictive autoscaler, see section 8d for the design and sub-steps 7a to 7g (forecast from past days and the day clock only, never the schedule file; `ceil(forecast_rps / 5)`, 15 s lead time, reactive safety net, same cooldown, warm-up and limits as Step 6), trials then 6 official runs.
3. Step 8: analysis (p95, share of requests over 300 ms (`slow` column), share of 5 s windows with p95 over 500 ms, replica-hours, cost per 1,000 requests, forecast error; compare against the fixed baseline in section 8b).
