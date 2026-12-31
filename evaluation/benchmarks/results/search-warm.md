# Load Test Summary — search-warm

- **Timestamp (UTC):** `2026-12-31T05:47:44.724692+00:00`
- **Target URL:** `http://127.0.0.1:8000/api/v1/sequences/search`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=4`, `duration=15s`, `cache_mode=warm`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 1111 |
| RPS | 73.83 |
| p50 (ms) | 51.432 |
| p95 (ms) | 64.898 |
| p99 (ms) | 74.386 |
| Avg (ms) | 52.436 |
| Error Rate | 0.00000 |
| Checks Pass Rate | 1.00000 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-postgres-1` | 48.14 | 72.48 | 89.23 | 93.59 | 6 |
| `aisoccer-tactical-encoder-1` | 5.25 | 17.51 | 676.88 | 677.30 | 6 |
| `aisoccer-valkey-1` | 3.54 | 8.76 | 59.88 | 60.21 | 6 |
