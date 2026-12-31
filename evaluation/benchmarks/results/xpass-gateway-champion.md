# Load Test Summary — xpass-gateway-champion

- **Timestamp (UTC):** `2026-12-31T05:45:53.830167+00:00`
- **Target URL:** `http://127.0.0.1:8000/api/v1/xpass/predict`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=10`, `duration=15s`, `cache_mode=na`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 2255 |
| RPS | 149.98 |
| p50 (ms) | 54.607 |
| p95 (ms) | 125.354 |
| p99 (ms) | 200.336 |
| Avg (ms) | 66.227 |
| Error Rate | 0.00000 |
| Checks Pass Rate | 1.00000 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-xpass-scorer-1` | 86.09 | 123.98 | 248.53 | 252.90 | 8 |
