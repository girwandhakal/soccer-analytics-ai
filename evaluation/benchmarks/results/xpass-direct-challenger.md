# Load Test Summary — xpass-direct-challenger

- **Timestamp (UTC):** `2026-12-31T05:45:32.625189+00:00`
- **Target URL:** `http://127.0.0.1:3003/v1/predict`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=10`, `duration=15s`, `cache_mode=na`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 3961 |
| RPS | 263.63 |
| p50 (ms) | 33.689 |
| p95 (ms) | 59.366 |
| p99 (ms) | 132.642 |
| Avg (ms) | 37.606 |
| Error Rate | 0.00000 |
| Checks Pass Rate | 1.00000 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-xpass-scorer-1` | 90.68 | 109.17 | 235.32 | 242.40 | 8 |
