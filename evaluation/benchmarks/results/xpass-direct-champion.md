# Load Test Summary — xpass-direct-champion

- **Timestamp (UTC):** `2026-12-31T05:45:11.366623+00:00`
- **Target URL:** `http://127.0.0.1:3003/v1/predict`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=10`, `duration=15s`, `cache_mode=na`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 4015 |
| RPS | 267.18 |
| p50 (ms) | 33.450 |
| p95 (ms) | 63.277 |
| p99 (ms) | 108.431 |
| Avg (ms) | 37.124 |
| Error Rate | 0.00000 |
| Checks Pass Rate | 1.00000 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-xpass-scorer-1` | 90.48 | 107.68 | 232.00 | 232.10 | 8 |
