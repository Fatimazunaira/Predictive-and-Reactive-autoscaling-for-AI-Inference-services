# Step 8 summary

Each cell: run 1 / run 2. Runs are trimmed to the 600 s of traffic. p95 is the whole-run value from Locust (client side). Cost = average replicas x 600 s x 0.05 USD per container-hour, per 1,000 requests served (compressed-time units, only for comparing setups). Windows = share of 5 s windows with p95 above 500 ms.

## daily

| Setup | p95 (ms) | Requests | Errors | Slow >300 ms (%) | Windows >500 ms (%) | Avg replicas | Cost per 1,000 req (USD) | Cost vs fixed | Actions |
|---|---|---|---|---|---|---|---|---|---|
| fixed | 400 / 350 | 8803 / 8798 | 0 / 0 | 9.9 / 7.1 | 12.4 / 5.0 | 5.00 / 5.00 | 0.0047 / 0.0047 | - | 0 / 0 |
| reactive | 350 / 370 | 8804 / 8802 | 0 / 0 | 7.1 / 8.4 | 10.7 / 9.1 | 3.49 / 3.50 | 0.0033 / 0.0033 | -30% | 8 / 8 |
| predictive | 400 / 340 | 8797 / 8796 | 0 / 0 | 9.6 / 6.7 | 13.3 / 9.9 | 3.60 / 3.67 | 0.0034 / 0.0035 | -27% | 7 / 9 |

## spikes

| Setup | p95 (ms) | Requests | Errors | Slow >300 ms (%) | Windows >500 ms (%) | Avg replicas | Cost per 1,000 req (USD) | Cost vs fixed | Actions |
|---|---|---|---|---|---|---|---|---|---|
| fixed | 540 / 590 | 4417 / 4432 | 0 / 0 | 19.8 / 23.4 | 15.7 / 19.8 | 5.00 / 5.00 | 0.0094 / 0.0094 | - | 0 / 0 |
| reactive | 1700 / 1500 | 4042 / 4146 | 0 / 0 | 31.0 / 30.6 | 29.8 / 31.4 | 3.57 / 3.59 | 0.0074 / 0.0072 | -23% | 26 / 24 |
| predictive | 1900 / 840 | 4089 / 4308 | 0 / 16 | 26.8 / 25.3 | 25.0 / 23.1 | 3.54 / 4.02 | 0.0072 / 0.0078 | -20% | 20 / 17 |

## growth

| Setup | p95 (ms) | Requests | Errors | Slow >300 ms (%) | Windows >500 ms (%) | Avg replicas | Cost per 1,000 req (USD) | Cost vs fixed | Actions |
|---|---|---|---|---|---|---|---|---|---|
| fixed | 370 / 280 | 8822 / 8816 | 0 / 0 | 8.2 / 3.8 | 6.6 / 3.3 | 5.00 / 5.00 | 0.0047 / 0.0047 | - | 0 / 0 |
| reactive | 410 / 360 | 8823 / 8759 | 0 / 0 | 10.6 / 7.8 | 10.7 / 8.3 | 3.43 / 3.44 | 0.0032 / 0.0033 | -31% | 6 / 6 |
| predictive | 290 / 280 | 8778 / 8785 | 0 / 0 | 4.3 / 3.7 | 5.8 / 0.8 | 4.10 / 4.12 | 0.0039 / 0.0039 | -17% | 6 / 6 |

## bursts

| Setup | p95 (ms) | Requests | Errors | Slow >300 ms (%) | Windows >500 ms (%) | Avg replicas | Cost per 1,000 req (USD) | Cost vs fixed | Actions |
|---|---|---|---|---|---|---|---|---|---|
| fixed | 650 / 650 | 5668 / 5627 | 0 / 0 | 31.3 / 32.1 | 29.8 / 29.8 | 5.00 / 5.00 | 0.0074 / 0.0074 | - | 0 / 0 |
| reactive | 1900 / 2100 | 5159 / 4945 | 27 / 0 | 23.6 / 29.5 | 24.2 / 30.8 | 3.36 / 3.27 | 0.0054 / 0.0055 | -26% | 15 / 17 |
| predictive | 750 / 760 | 5589 / 5606 | 0 / 4 | 26.1 / 20.5 | 30.8 / 21.5 | 3.79 / 3.76 | 0.0057 / 0.0056 | -24% | 15 / 16 |

## Forecast error (predictive, 15 s ahead against the rps measured 3 rows later)

| Pattern | MAE (rps) | RMSE (rps) | MAPE (%) | Forecast ignored by reality check (% of rows) |
|---|---|---|---|---|
| daily | 0.92 / 0.99 | 1.17 / 1.24 | 6 / 8 | 0 / 0 |
| spikes | 9.15 / 8.89 | 11.24 / 11.02 | 200 / 197 | 37 / 33 |
| growth | 6.97 / 6.97 | 8.99 / 8.99 | 42 / 42 | 0 / 0 |
| bursts | 1.63 / 1.80 | 3.07 / 3.47 | 19 / 23 | 0 / 0 |
