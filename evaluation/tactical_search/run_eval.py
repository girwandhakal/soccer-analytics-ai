"""Golden-set retrieval evaluation gate for tactical sequence search."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
from statistics import quantiles
from time import perf_counter
from typing import Any

from backend.api.schemas import SequenceFilters
from backend.services.inference_gateway import get_inference_gateway
from backend.tools.search_sequences import find_similar_sequences, search_tactical_sequences
from data.ingestion.db import resolve_dsn


DEFAULT_GOLDEN_PATH = Path(__file__).resolve().parent / "golden_queries.json"
MIN_RECALL_AT_5 = 0.80
MIN_MRR_AT_10 = 0.65
MIN_FILTER_COMPLIANCE = 1.0


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    category: str
    recall_at_5: float
    mrr_at_10: float
    filter_compliant: bool
    cold_ms: float
    warm_ms: float
    returned_uids: list[str]
    expected_uids: list[str]


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    return quantiles(values, n=20, method="inclusive")[18]


def _check_filters(case: dict[str, Any], rows: list[dict[str, Any]]) -> bool:
    filters = case.get("filters") or {}
    expected_team = case.get("expected_team_name")
    stage = (filters.get("stage_name") or "").casefold()
    ended_in_goal = filters.get("ended_in_goal")
    ended_in_shot = filters.get("ended_in_shot")
    play_pattern = filters.get("play_pattern")

    for row in rows:
        if expected_team and row.get("team_name") != expected_team:
            return False
        if stage == "knockout" and row.get("stage_name") == "Group Stage":
            return False
        if stage in {"group", "group stage"} and row.get("stage_name") != "Group Stage":
            return False
        if stage and stage not in {"all", "knockout", "group", "group stage"}:
            if (row.get("stage_name") or "").casefold() != stage:
                return False
        if ended_in_goal is True and row.get("shot_outcome") != "Goal":
            return False
        if ended_in_shot is True and not row.get("shot_outcome"):
            return False
        if play_pattern and row.get("play_pattern") != play_pattern:
            return False
    return True


def _run_case(case: dict[str, Any], dsn: str, gateway: Any, top_k: int) -> tuple[list[dict[str, Any]], float]:
    filters = SequenceFilters(**(case.get("filters") or {}))
    started = perf_counter()
    if case.get("kind") == "similar":
        response = find_similar_sequences(
            case["reference_possession_uid"],
            filters=filters,
            top_k=top_k,
            dsn=dsn,
            gateway=gateway,
        )
    else:
        response = search_tactical_sequences(
            query=case.get("query"),
            filters=filters,
            reference_possession_uid=case.get("reference_possession_uid"),
            top_k=top_k,
            dsn=dsn,
            gateway=gateway,
        )
    elapsed_ms = (perf_counter() - started) * 1000.0
    if response.search_mode == "fts_fallback":
        raise RuntimeError(f"Case {case['id']} fell back to FTS; live BentoML encoder is required.")
    return response.datasets[0].rows, elapsed_ms


def evaluate(
    golden_path: Path = DEFAULT_GOLDEN_PATH,
    dsn: str | None = None,
    top_k: int = 10,
    *,
    min_recall_at_5: float = MIN_RECALL_AT_5,
    min_mrr_at_10: float = MIN_MRR_AT_10,
    min_filter_compliance: float = MIN_FILTER_COMPLIANCE,
) -> dict[str, Any]:
    cases = json.loads(golden_path.read_text(encoding="utf-8"))
    resolved_dsn = resolve_dsn(dsn)
    gateway = get_inference_gateway()
    if gateway.cache is not None:
        # Clear tactical search/embed cache so the cold pass exercises live BentoML + pgvector.
        gateway.cache.flushdb()

    results: list[CaseResult] = []
    for case in cases:
        cold_rows, cold_ms = _run_case(case, resolved_dsn, gateway, top_k)
        warm_rows, warm_ms = _run_case(case, resolved_dsn, gateway, top_k)

        uids = [row["possession_uid"] for row in cold_rows]
        expected = set(case["expected_possession_uids"])
        recall_at_5 = 1.0 if any(uid in expected for uid in uids[:5]) else 0.0

        rr = 0.0
        for rank, uid in enumerate(uids[:10], start=1):
            if uid in expected:
                rr = 1.0 / rank
                break

        compliant = _check_filters(case, cold_rows) and _check_filters(case, warm_rows)
        results.append(
            CaseResult(
                case_id=case["id"],
                category=case["category"],
                recall_at_5=recall_at_5,
                mrr_at_10=rr,
                filter_compliant=compliant,
                cold_ms=cold_ms,
                warm_ms=warm_ms,
                returned_uids=uids[:5],
                expected_uids=case["expected_possession_uids"],
            )
        )

    n = len(results)
    recall_5 = sum(r.recall_at_5 for r in results) / n
    mrr_10 = sum(r.mrr_at_10 for r in results) / n
    filter_compliance = sum(1 for r in results if r.filter_compliant) / n
    cold_p95 = _p95([r.cold_ms for r in results])
    warm_p95 = _p95([r.warm_ms for r in results])

    return {
        "total_cases": n,
        "recall_at_5": round(recall_5, 4),
        "mrr_at_10": round(mrr_10, 4),
        "filter_compliance": round(filter_compliance, 4),
        "cold_p95_ms": round(cold_p95, 2),
        "warm_p95_ms": round(warm_p95, 2),
        "thresholds": {
            "min_recall_at_5": min_recall_at_5,
            "min_mrr_at_10": min_mrr_at_10,
            "min_filter_compliance": min_filter_compliance,
        },
        "passed": (
            recall_5 >= min_recall_at_5
            and mrr_10 >= min_mrr_at_10
            and filter_compliance >= min_filter_compliance
        ),
        "failures": [
            {
                "id": r.case_id,
                "category": r.category,
                "recall_at_5": r.recall_at_5,
                "mrr_at_10": r.mrr_at_10,
                "filter_compliant": r.filter_compliant,
                "returned_top5": r.returned_uids,
                "expected": r.expected_uids,
            }
            for r in results
            if r.recall_at_5 == 0.0 or not r.filter_compliant
        ],
    }


def format_summary_markdown(summary: dict[str, Any], label: str) -> str:
    thresholds = summary["thresholds"]
    status = "PASS" if summary["passed"] else "FAIL"
    lines = [
        f"### Tactical Retrieval Eval Gate — {label} ({status})",
        "",
        "| Metric | Value | Threshold |",
        "|---|---|---|",
        f"| Cases | {summary['total_cases']} | — |",
        f"| Recall@5 | {summary['recall_at_5']:.4f} | >= {thresholds['min_recall_at_5']:.2f} |",
        f"| MRR@10 | {summary['mrr_at_10']:.4f} | >= {thresholds['min_mrr_at_10']:.2f} |",
        f"| Filter Compliance | {summary['filter_compliance']:.4f} | >= {thresholds['min_filter_compliance']:.2f} |",
        f"| Cold p95 (ms) | {summary['cold_p95_ms']:.2f} | — |",
        f"| Warm p95 (ms) | {summary['warm_p95_ms']:.2f} | — |",
    ]
    if summary["failures"]:
        lines.extend(["", "#### Failures"])
        for item in summary["failures"]:
            lines.append(
                f"- `{item['id']}` ({item['category']}): returned `{item['returned_top5']}`, expected `{item['expected']}`"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    parser.add_argument("--dsn", help="Defaults to DATABASE_URL")
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--output-json", type=Path, help="Optional path to write the JSON summary report")
    parser.add_argument("--summary-md", type=Path, help="Optional path to append a Markdown summary table")
    parser.add_argument("--summary-label", default="World Cup", help="Heading label for --summary-md")
    parser.add_argument("--min-recall-at-5", type=float, default=MIN_RECALL_AT_5)
    parser.add_argument("--min-mrr-at-10", type=float, default=MIN_MRR_AT_10)
    parser.add_argument("--min-filter-compliance", type=float, default=MIN_FILTER_COMPLIANCE)
    args = parser.parse_args(argv)

    summary = evaluate(
        args.golden,
        args.dsn,
        args.top_k,
        min_recall_at_5=args.min_recall_at_5,
        min_mrr_at_10=args.min_mrr_at_10,
        min_filter_compliance=args.min_filter_compliance,
    )
    rendered = json.dumps(summary, indent=2)
    if args.output_json is not None:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(rendered + "\n", encoding="utf-8")
    if args.summary_md is not None:
        args.summary_md.parent.mkdir(parents=True, exist_ok=True)
        with args.summary_md.open("a", encoding="utf-8") as handle:
            handle.write(format_summary_markdown(summary, args.summary_label))
    print(rendered)
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
