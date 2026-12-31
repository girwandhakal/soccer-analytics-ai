# Load Test Summary — encoder-batch1

- **Timestamp (UTC):** `2026-12-31T05:46:14.778654+00:00`
- **Target URL:** `http://127.0.0.1:3001/v1/embed`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=4`, `duration=15s`, `cache_mode=na`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 1066 |
| RPS | 70.61 |
| p50 (ms) | 49.477 |
| p95 (ms) | 101.066 |
| p99 (ms) | 166.116 |
| Avg (ms) | 55.917 |
| Error Rate | 0.49531 |
| Checks Pass Rate | 0.50469 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-tactical-encoder-1` | 422.82 | 505.07 | 676.69 | 677.10 | 8 |
