# Load Test Summary — search-cold

- **Timestamp (UTC):** `2026-12-31T05:47:22.073282+00:00`
- **Target URL:** `http://127.0.0.1:8000/api/v1/sequences/search`
- **Runner:** `docker:grafana/k6:0.57.0`
- **Profile:** `steady` (`vus=4`, `duration=15s`, `cache_mode=cold`)
- **Host:** `Windows-11-10.0.26300-SP0` (16 CPUs)

| Metric | Value |
|---|---|
| Total Requests | 313 |
| RPS | 20.67 |
| p50 (ms) | 178.735 |
| p95 (ms) | 271.776 |
| p99 (ms) | 367.636 |
| Avg (ms) | 190.468 |
| Error Rate | 0.00000 |
| Checks Pass Rate | 1.00000 |

## Container Resources

| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |
|---|---:|---:|---:|---:|---:|
| `aisoccer-postgres-1` | 56.56 | 93.18 | 91.24 | 93.56 | 6 |
| `aisoccer-tactical-encoder-1` | 353.65 | 429.48 | 676.97 | 677.10 | 6 |
| `aisoccer-valkey-1` | 3.19 | 3.98 | 52.37 | 60.20 | 6 |
