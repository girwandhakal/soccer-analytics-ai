# Load Test Summary — encoder-batch8

- **Timestamp (UTC):** `2026-12-31T05:46:36.363388+00:00`
- **Target URL:** `http://127.0.0.1:3001/v1/embed`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=2`, `duration=15s`, `cache_mode=na`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 190 |
| RPS | 12.49 |
| p50 (ms) | 140.247 |
| p95 (ms) | 251.933 |
| p99 (ms) | 274.928 |
| Avg (ms) | 156.796 |
| Error Rate | 0.01053 |
| Checks Pass Rate | 0.98947 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-tactical-encoder-1` | 353.31 | 445.60 | 677.86 | 684.60 | 8 |
