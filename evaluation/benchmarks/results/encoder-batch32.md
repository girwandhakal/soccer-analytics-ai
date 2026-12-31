# Load Test Summary — encoder-batch32

- **Timestamp (UTC):** `2026-12-31T05:46:58.656956+00:00`
- **Target URL:** `http://127.0.0.1:3001/v1/embed`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=1`, `duration=15s`, `cache_mode=na`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 56 |
| RPS | 3.70 |
| p50 (ms) | 252.893 |
| p95 (ms) | 332.989 |
| p99 (ms) | 378.016 |
| Avg (ms) | 264.085 |
| Error Rate | 0.00000 |
| Checks Pass Rate | 1.00000 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-tactical-encoder-1` | 343.02 | 420.38 | 678.26 | 686.50 | 8 |
