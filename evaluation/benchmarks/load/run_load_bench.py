"""Run k6 load tests with container/process CPU & RAM sampling and emit JSON + Markdown summaries."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import threading
import time
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_RESULTS_DIR = SCRIPT_DIR.parent / "results"
K6_DOCKER_IMAGE = "grafana/k6:0.57.0"


def _parse_size_mib(raw: str) -> float:
    text = raw.strip()
    if "/" in text:
        text = text.split("/", 1)[0].strip()
    units = [
        ("GiB", 1024.0),
        ("MiB", 1.0),
        ("KiB", 1.0 / 1024.0),
        ("GB", 953.674),
        ("MB", 0.953674),
        ("kB", 0.000953674),
        ("B", 1.0 / (1024.0 * 1024.0)),
    ]
    for suffix, factor in units:
        if text.endswith(suffix):
            return float(text[: -len(suffix)].strip()) * factor
    return 0.0


def _parse_pct(raw: str) -> float:
    return float(raw.strip().rstrip("%") or 0.0)


def sample_docker_stats(containers: list[str]) -> dict[str, dict[str, float]]:
    if not containers or not shutil.which("docker"):
        return {}
    cmd = [
        "docker",
        "stats",
        "--no-stream",
        "--format",
        "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}",
        *containers,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10, check=False)
    if proc.returncode != 0:
        return {}
    snapshot: dict[str, dict[str, float]] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        name, cpu_raw, mem_raw = parts
        try:
            snapshot[name] = {
                "cpu_pct": round(_parse_pct(cpu_raw), 2),
                "mem_mib": round(_parse_size_mib(mem_raw), 2),
            }
        except ValueError:
            continue
    return snapshot


class ResourceSampler:
    def __init__(self, containers: list[str], interval_s: float = 1.0):
        self.containers = containers
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.samples: list[dict[str, dict[str, float]]] = []

    def start(self) -> None:
        if not self.containers:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            snap = sample_docker_stats(self.containers)
            if snap:
                self.samples.append(snap)
            self._stop.wait(self.interval_s)

    def stop(self) -> dict[str, dict[str, float]]:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        if not self.samples:
            return {}
        summary: dict[str, dict[str, float]] = {}
        names = sorted({name for snap in self.samples for name in snap})
        for name in names:
            cpus = [snap[name]["cpu_pct"] for snap in self.samples if name in snap]
            mems = [snap[name]["mem_mib"] for snap in self.samples if name in snap]
            summary[name] = {
                "cpu_pct_mean": round(sum(cpus) / len(cpus), 2),
                "cpu_pct_peak": round(max(cpus), 2),
                "mem_mib_mean": round(sum(mems) / len(mems), 2),
                "mem_mib_peak": round(max(mems), 2),
                "samples": len(cpus),
            }
        return summary


def _extract_k6_metrics(summary: dict[str, Any]) -> dict[str, Any]:
    metrics = summary.get("metrics", {})

    def _vals(name: str) -> dict[str, Any]:
        entry = metrics.get(name, {})
        # k6 --summary-export emits flat dicts on 0.5x and nested "values" in handleSummary().
        return entry.get("values", entry) if isinstance(entry, dict) else {}

    dur = _vals("http_req_duration")
    reqs = _vals("http_reqs")
    failed = _vals("http_req_failed")
    checks = _vals("checks")
    error_rate = failed.get("rate", failed.get("value", 0.0))
    checks_rate = checks.get("rate", checks.get("value", 1.0))
    return {
        "p50_ms": round(float(dur.get("med", 0.0)), 3),
        "p95_ms": round(float(dur.get("p(95)", 0.0)), 3),
        "p99_ms": round(float(dur.get("p(99)", dur.get("max", 0.0))), 3),
        "avg_ms": round(float(dur.get("avg", 0.0)), 3),
        "max_ms": round(float(dur.get("max", 0.0)), 3),
        "rps": round(float(reqs.get("rate", 0.0)), 2),
        "total_requests": int(reqs.get("count", 0)),
        "error_rate": round(float(error_rate), 5),
        "checks_pass_rate": round(float(checks_rate), 5),
    }


def _rewrite_localhost_for_docker(url: str) -> str:
    return url.replace("http://127.0.0.1", "http://host.docker.internal").replace(
        "http://localhost", "http://host.docker.internal"
    )


def _run_k6(script: Path, env: dict[str, str], summary_path: Path, use_docker: bool) -> int:
    summary_path.parent.mkdir(parents=True, exist_ok=True)
    trend_stats = "avg,min,med,max,p(90),p(95),p(99)"
    if not use_docker and shutil.which("k6"):
        cmd = ["k6", "run", f"--summary-trend-stats={trend_stats}", "--summary-export", str(summary_path)]
        for key, value in env.items():
            cmd.extend(["-e", f"{key}={value}"])
        cmd.append(str(script))
    else:
        container_summary = f"/out/{summary_path.name}"
        cmd = [
            "docker",
            "run",
            "--rm",
            "--add-host=host.docker.internal:host-gateway",
            "-v",
            f"{script.parent.resolve()}:/scripts:ro",
            "-v",
            f"{summary_path.parent.resolve()}:/out",
        ]
        for key, value in env.items():
            val = _rewrite_localhost_for_docker(value) if key == "TARGET_URL" else value
            cmd.extend(["-e", f"{key}={val}"])
        cmd.extend([
            K6_DOCKER_IMAGE,
            "run",
            f"--summary-trend-stats={trend_stats}",
            "--summary-export",
            container_summary,
            f"/scripts/{script.name}",
        ])

    proc = subprocess.run(cmd, check=False)
    return proc.returncode


def format_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Load Test Summary — {report['label']}",
        "",
        f"- **Timestamp (UTC):** `{report['timestamp_utc']}`",
        f"- **Target URL:** `{report['target_url']}`",
        f"- **Runner:** `{report['runner']}`",
        f"- **Profile:** `{report['profile']}` (`vus={report['vus']}`, `duration={report['duration']}`, `cache_mode={report['cache_mode']}`)",
        f"- **Host:** `{report['environment']['platform']}` ({report['environment']['cpu_count']} CPUs)",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Total Requests | {report['metrics']['total_requests']} |",
        f"| RPS | {report['metrics']['rps']:.2f} |",
        f"| p50 (ms) | {report['metrics']['p50_ms']:.3f} |",
        f"| p95 (ms) | {report['metrics']['p95_ms']:.3f} |",
        f"| p99 (ms) | {report['metrics']['p99_ms']:.3f} |",
        f"| Avg (ms) | {report['metrics']['avg_ms']:.3f} |",
        f"| Error Rate | {report['metrics']['error_rate']:.5f} |",
        f"| Checks Pass Rate | {report['metrics']['checks_pass_rate']:.5f} |",
    ]
    if report["resources"]:
        lines.extend(
            [
                "",
                "## Container Resources",
                "",
                "| Container | CPU Mean (%) | CPU Peak (%) | RAM Mean (MiB) | RAM Peak (MiB) | Samples |",
                "|---|---:|---:|---:|---:|---:|",
            ]
        )
        for name, stats in report["resources"].items():
            lines.append(
                f"| `{name}` | {stats['cpu_pct_mean']:.2f} | {stats['cpu_pct_peak']:.2f} | "
                f"{stats['mem_mib_mean']:.2f} | {stats['mem_mib_peak']:.2f} | {stats['samples']} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("xpass", "encoder", "search"), required=True)
    parser.add_argument("--label", required=True, help="Short label used for output filenames and heading")
    parser.add_argument("--target-url", required=True)
    parser.add_argument("--model-alias", default="champion")
    parser.add_argument("--batch-size", type=int, default=1)
    parser.add_argument("--cache-mode", choices=("cold", "warm", "na"), default="na")
    parser.add_argument("--profile", choices=("steady", "ramp"), default="steady")
    parser.add_argument("--vus", type=int, default=10)
    parser.add_argument("--duration", default="30s")
    parser.add_argument("--warmup-duration", default="5s")
    parser.add_argument("--containers", nargs="*", default=[])
    parser.add_argument("--force-docker-k6", action="store_true")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    args = parser.parse_args(argv)

    script_map = {
        "xpass": SCRIPT_DIR / "xpass.js",
        "encoder": SCRIPT_DIR / "encoder.js",
        "search": SCRIPT_DIR / "search.js",
    }
    script = script_map[args.target]
    use_docker = args.force_docker_k6 or not shutil.which("k6")
    base_env = {
        "TARGET_URL": args.target_url,
        "MODEL_ALIAS": args.model_alias,
        "BATCH_SIZE": str(args.batch_size),
        "CACHE_MODE": args.cache_mode if args.cache_mode != "na" else "warm",
        "PROFILE": args.profile,
        "VUS": str(args.vus),
        "DURATION": args.duration,
    }

    if args.warmup_duration and args.warmup_duration != "0s":
        warm_env = {**base_env, "PROFILE": "steady", "VUS": "1", "DURATION": args.warmup_duration}
        warm_tmp = args.output_dir / f".warmup-{args.label}.json"
        _run_k6(script, warm_env, warm_tmp, use_docker)
        warm_tmp.unlink(missing_ok=True)

    raw_summary_path = args.output_dir / f".raw-{args.label}.json"
    sampler = ResourceSampler(args.containers)
    sampler.start()
    try:
        rc = _run_k6(script, base_env, raw_summary_path, use_docker)
    finally:
        resources = sampler.stop()

    raw_summary = json.loads(raw_summary_path.read_text(encoding="utf-8")) if raw_summary_path.is_file() else {}
    raw_summary_path.unlink(missing_ok=True)

    report = {
        "label": args.label,
        "target": args.target,
        "target_url": args.target_url,
        "cache_mode": args.cache_mode,
        "profile": args.profile,
        "vus": args.vus,
        "duration": args.duration,
        "runner": f"docker:{K6_DOCKER_IMAGE}" if use_docker else "k6-local",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "environment": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
        },
        "exit_code": rc,
        "metrics": _extract_k6_metrics(raw_summary),
        "resources": resources,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    json_path = args.output_dir / f"{args.label}.json"
    md_path = args.output_dir / f"{args.label}.md"
    json_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(format_markdown(report), encoding="utf-8")
    print(json.dumps(report, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
