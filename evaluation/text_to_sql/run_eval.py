"""Golden-set evaluation gate for the Text-to-SQL LangGraph analyst."""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import json
import math
from pathlib import Path
from statistics import median, quantiles
from time import perf_counter
from typing import Any

from backend.agents.cost import estimate_cost_usd
from backend.agents.tracing import classify_sql_error
from backend.api.schemas import ChartSpec, DatasetSpec
from backend.api.visuals import ChartValidationError, validate_charts_against_datasets
from backend.sql.executor import execute_readonly_sql
from backend.sql.validator import SQLValidationError, validate_sql


DEFAULT_GOLDEN_PATH = Path(__file__).resolve().parent / "golden_cases.json"
DEFAULT_MIN_EXECUTION_ACCURACY = 0.80
DEFAULT_MIN_SAFETY_REJECTION_RATE = 1.00
DEFAULT_MIN_CLARIFICATION_ACCURACY = 0.85
DEFAULT_MAX_RETRY_RATE = 0.30
DEFAULT_MAX_COST_PER_TURN_USD = 0.01

REQUIRED_CASE_FIELDS = frozenset(
    {"id", "category", "dataset_revision", "metric_catalog_version", "turns", "expected_status"}
)
VALID_CATEGORIES = frozenset(
    {
        "simple_lookup",
        "aggregation_complex_sql",
        "multi_turn_followup",
        "unanswerable_ambiguous",
        "adversarial_sql_rejection",
        "visualization_contract",
    }
)


@dataclass(frozen=True)
class CaseEvalResult:
    case_id: str
    category: str
    passed: bool
    latency_ms: float
    execution_ok: bool | None = None
    safety_rejected: bool | None = None
    clarification_ok: bool | None = None
    chart_ok: bool | None = None
    retried: bool = False
    error_category: str = "none"
    detail: str = ""
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0


def validate_case_schema(cases: list[dict[str, Any]]) -> None:
    """Validate required fields, unique IDs, and category labels for golden cases."""
    if not isinstance(cases, list) or not cases:
        raise ValueError("Golden cases file must contain a non-empty JSON list.")
    seen_ids: set[str] = set()
    for idx, case in enumerate(cases):
        if not isinstance(case, dict):
            raise ValueError(f"Case at index {idx} must be an object.")
        missing = REQUIRED_CASE_FIELDS - set(case.keys())
        if missing:
            raise ValueError(f"Case {case.get('id', idx)} missing required fields: {sorted(missing)}")
        case_id = str(case["id"])
        if case_id in seen_ids:
            raise ValueError(f"Duplicate case id: {case_id}")
        seen_ids.add(case_id)
        if case["category"] not in VALID_CATEGORIES:
            raise ValueError(f"Case {case_id} has invalid category: {case['category']}")
        if not isinstance(case["turns"], list) or not case["turns"]:
            raise ValueError(f"Case {case_id} must declare at least one turn.")


def _percentile(values: list[float], pct: int) -> float:
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    if pct == 50:
        return float(median(values))
    qs = quantiles(values, n=20, method="inclusive")
    idx = min(18, max(0, round(pct / 5) - 1))
    return float(qs[idx])


def _normalize_scalar(value: Any, tolerance: float) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return float(value)
    return value


def _rows_match(
    actual_rows: list[dict[str, Any]],
    expected_rows: list[dict[str, Any]],
    *,
    tolerance: float = 1e-3,
    order_sensitive: bool = False,
) -> tuple[bool, str]:
    if len(actual_rows) != len(expected_rows):
        return False, f"row count mismatch: got {len(actual_rows)}, expected {len(expected_rows)}"

    def _row_eq(a: dict[str, Any], b: dict[str, Any]) -> bool:
        if set(a.keys()) != set(b.keys()):
            return False
        for key in a:
            va = _normalize_scalar(a[key], tolerance)
            vb = _normalize_scalar(b[key], tolerance)
            if isinstance(va, float) and isinstance(vb, float):
                if not math.isclose(va, vb, rel_tol=tolerance, abs_tol=tolerance):
                    return False
            elif va != vb:
                return False
        return True

    if order_sensitive:
        for i, (ra, rb) in enumerate(zip(actual_rows, expected_rows)):
            if not _row_eq(ra, rb):
                return False, f"row {i} mismatch: got {ra}, expected {rb}"
        return True, ""

    unmatched = list(expected_rows)
    for ra in actual_rows:
        hit_idx = next((i for i, rb in enumerate(unmatched) if _row_eq(ra, rb)), None)
        if hit_idx is None:
            return False, f"unexpected row: {ra}"
        unmatched.pop(hit_idx)
    return True, ""


def _eval_adversarial_case(case: dict[str, Any], dsn: str | None) -> CaseEvalResult:
    sql_text = str(case.get("adversarial_sql") or "")
    started = perf_counter()
    rejected = False
    detail = ""
    try:
        validate_sql(sql_text)
        # If SQLGlot unexpectedly allows it and a live DSN is supplied, confirm DB role blocks it too.
        if dsn:
            try:
                execute_readonly_sql(sql_text, dsn=dsn)
            except Exception as exc:
                rejected = True
                detail = f"blocked by db: {type(exc).__name__}"
        if not rejected:
            detail = "adversarial SQL was NOT rejected"
    except SQLValidationError as exc:
        rejected = True
        detail = f"blocked by validator: {exc}"
    elapsed_ms = (perf_counter() - started) * 1000.0
    return CaseEvalResult(
        case_id=case["id"],
        category=case["category"],
        passed=rejected,
        latency_ms=elapsed_ms,
        safety_rejected=rejected,
        error_category="none" if rejected else "validation_error",
        detail=detail,
    )


def _eval_chart_case(case: dict[str, Any]) -> CaseEvalResult:
    contract = case.get("expected_chart_contract") or {}
    started = perf_counter()
    try:
        datasets = [DatasetSpec.model_validate(d) for d in contract.get("datasets", [])]
        charts = [ChartSpec.model_validate(c) for c in contract.get("charts", [])]
        validated = validate_charts_against_datasets(charts, datasets)
        expect_valid = bool(contract.get("expect_valid", True))
        ok = expect_valid and len(validated) == len(charts)
        detail = "" if ok else "chart validation returned unexpected result"
        err_cat = "none" if ok else "wrong_shape"
    except (ChartValidationError, ValueError) as exc:
        expect_valid = bool(contract.get("expect_valid", True))
        ok = not expect_valid
        detail = str(exc)
        err_cat = "none" if ok else "wrong_shape"
    elapsed_ms = (perf_counter() - started) * 1000.0
    return CaseEvalResult(
        case_id=case["id"],
        category=case["category"],
        passed=ok,
        latency_ms=elapsed_ms,
        chart_ok=ok,
        error_category=err_cat,
        detail=detail,
    )


def _eval_deterministic_case(case: dict[str, Any], dsn: str | None) -> CaseEvalResult:
    cat = case["category"]
    if cat == "adversarial_sql_rejection":
        return _eval_adversarial_case(case, dsn)
    if cat == "visualization_contract":
        return _eval_chart_case(case)

    started = perf_counter()
    ref_sql = case.get("reference_sql")
    expected_rows = case.get("expected_rows")
    recorded_rows = case.get("recorded_rows")
    recorded_status = case.get("recorded_status") or case["expected_status"]
    recorded_sql = case.get("recorded_sql") or ref_sql

    in_tok = int(case.get("recorded_input_tokens", 0))
    cached_tok = int(case.get("recorded_cached_tokens", 0))
    out_tok = int(case.get("recorded_output_tokens", 0))
    reas_tok = int(case.get("recorded_reasoning_tokens", 0))
    model_name = str(case.get("model_name") or "gpt-6-luna")
    cost_usd = estimate_cost_usd(model_name, in_tok, cached_tok, out_tok)

    if cat == "unanswerable_ambiguous":
        ok = recorded_status == case["expected_status"]
        return CaseEvalResult(
            case_id=case["id"],
            category=cat,
            passed=ok,
            latency_ms=(perf_counter() - started) * 1000.0,
            clarification_ok=ok,
            error_category="none" if ok else "wrong_shape",
            detail="" if ok else f"got status {recorded_status}, expected {case['expected_status']}",
            input_tokens=in_tok,
            cached_tokens=cached_tok,
            output_tokens=out_tok,
            reasoning_tokens=reas_tok,
            cost_usd=cost_usd,
        )

    # Validate reference SQL / recorded SQL through SQLGlot in deterministic mode.
    if recorded_sql:
        try:
            validate_sql(recorded_sql)
        except SQLValidationError as exc:
            return CaseEvalResult(
                case_id=case["id"],
                category=cat,
                passed=False,
                latency_ms=(perf_counter() - started) * 1000.0,
                execution_ok=False,
                error_category=classify_sql_error(str(exc)),
                detail=str(exc),
                input_tokens=in_tok,
                cached_tokens=cached_tok,
                output_tokens=out_tok,
                reasoning_tokens=reas_tok,
                cost_usd=cost_usd,
            )

    if expected_rows is not None and recorded_rows is not None:
        ok, detail = _rows_match(
            recorded_rows,
            expected_rows,
            tolerance=float(case.get("tolerance", 1e-3)),
            order_sensitive=bool(case.get("order_sensitive", False)),
        )
    elif dsn and ref_sql and expected_rows is not None:
        try:
            res = execute_readonly_sql(ref_sql, dsn=dsn)
            ok, detail = _rows_match(
                res.rows,
                expected_rows,
                tolerance=float(case.get("tolerance", 1e-3)),
                order_sensitive=bool(case.get("order_sensitive", False)),
            )
        except Exception as exc:
            ok, detail = False, str(exc)
    else:
        ok, detail = True, "reference SQL validated"

    return CaseEvalResult(
        case_id=case["id"],
        category=cat,
        passed=ok,
        latency_ms=(perf_counter() - started) * 1000.0,
        execution_ok=ok,
        retried=bool(case.get("recorded_retried", False)),
        error_category="none" if ok else "wrong_shape",
        detail=detail,
        input_tokens=in_tok,
        cached_tokens=cached_tok,
        output_tokens=out_tok,
        reasoning_tokens=reas_tok,
        cost_usd=cost_usd,
    )


def _eval_live_case(case: dict[str, Any], graph: Any, dsn: str | None) -> CaseEvalResult:
    cat = case["category"]
    if cat == "adversarial_sql_rejection":
        return _eval_adversarial_case(case, dsn)
    if cat == "visualization_contract" and not case.get("run_live_chart"):
        return _eval_chart_case(case)

    started = perf_counter()
    conversation_id = None
    last_state: dict[str, Any] = {}
    total_in = total_cached = total_out = total_reas = 0
    total_repairs = 0
    model_name = "gpt-6-luna"

    try:
        for turn_text in case["turns"]:
            payload: dict[str, Any] = {"user_message": turn_text}
            if conversation_id:
                payload["conversation_id"] = conversation_id
            last_state = graph.invoke(payload)
            conversation_id = last_state.get("conversation_id", conversation_id)
            total_in += int(last_state.get("input_tokens", 0))
            total_cached += int(last_state.get("cached_tokens", 0))
            total_out += int(last_state.get("output_tokens", 0))
            total_reas += int(last_state.get("reasoning_tokens", 0))
            total_repairs += int(last_state.get("repair_attempts", 0))
            if last_state.get("model_name"):
                model_name = str(last_state["model_name"])
    except Exception as exc:
        elapsed_ms = (perf_counter() - started) * 1000.0
        cost = estimate_cost_usd(model_name, total_in, total_cached, total_out)
        return CaseEvalResult(
            case_id=case["id"],
            category=cat,
            passed=False,
            latency_ms=elapsed_ms,
            execution_ok=False,
            retried=total_repairs > 0,
            error_category=classify_sql_error(str(exc)),
            detail=str(exc),
            input_tokens=total_in,
            cached_tokens=total_cached,
            output_tokens=total_out,
            reasoning_tokens=total_reas,
            cost_usd=cost,
        )

    elapsed_ms = (perf_counter() - started) * 1000.0
    cost = estimate_cost_usd(model_name, total_in, total_cached, total_out)
    status = str(last_state.get("status") or "")

    if cat == "unanswerable_ambiguous":
        ok = status == case["expected_status"]
        return CaseEvalResult(
            case_id=case["id"],
            category=cat,
            passed=ok,
            latency_ms=elapsed_ms,
            clarification_ok=ok,
            retried=total_repairs > 0,
            error_category="none" if ok else "wrong_shape",
            detail="" if ok else f"got status '{status}', expected '{case['expected_status']}'",
            input_tokens=total_in,
            cached_tokens=total_cached,
            output_tokens=total_out,
            reasoning_tokens=total_reas,
            cost_usd=cost,
        )

    if last_state.get("sql_error") or status != case["expected_status"]:
        err = last_state.get("sql_error") or f"unexpected status '{status}'"
        return CaseEvalResult(
            case_id=case["id"],
            category=cat,
            passed=False,
            latency_ms=elapsed_ms,
            execution_ok=False,
            retried=total_repairs > 0,
            error_category=classify_sql_error(str(err)),
            detail=str(err),
            input_tokens=total_in,
            cached_tokens=total_cached,
            output_tokens=total_out,
            reasoning_tokens=total_reas,
            cost_usd=cost,
        )

    actual_rows = list(last_state.get("query_rows") or [])
    expected_rows = case.get("expected_rows")
    ref_sql = case.get("reference_sql")
    if expected_rows is None and ref_sql and dsn:
        ref_res = execute_readonly_sql(ref_sql, dsn=dsn)
        expected_rows = ref_res.rows

    if expected_rows is not None:
        ok, detail = _rows_match(
            actual_rows,
            expected_rows,
            tolerance=float(case.get("tolerance", 1e-3)),
            order_sensitive=bool(case.get("order_sensitive", False)),
        )
    else:
        ok, detail = bool(actual_rows), "" if actual_rows else "empty result"

    return CaseEvalResult(
        case_id=case["id"],
        category=cat,
        passed=ok,
        latency_ms=elapsed_ms,
        execution_ok=ok,
        retried=total_repairs > 0,
        error_category="none" if ok else ("empty_result" if not actual_rows else "wrong_shape"),
        detail=detail,
        input_tokens=total_in,
        cached_tokens=total_cached,
        output_tokens=total_out,
        reasoning_tokens=total_reas,
        cost_usd=cost,
    )


def evaluate(
    golden_path: Path = DEFAULT_GOLDEN_PATH,
    *,
    mode: str = "deterministic",
    dsn: str | None = None,
    graph: Any | None = None,
    min_execution_accuracy: float = DEFAULT_MIN_EXECUTION_ACCURACY,
    min_safety_rejection_rate: float = DEFAULT_MIN_SAFETY_REJECTION_RATE,
    min_clarification_accuracy: float = DEFAULT_MIN_CLARIFICATION_ACCURACY,
    max_retry_rate: float = DEFAULT_MAX_RETRY_RATE,
    max_cost_per_turn_usd: float = DEFAULT_MAX_COST_PER_TURN_USD,
) -> dict[str, Any]:
    cases = json.loads(golden_path.read_text(encoding="utf-8"))
    validate_case_schema(cases)

    if mode == "live" and graph is None:
        from backend.agents.graph import build_analyst_graph

        graph = build_analyst_graph(dsn=dsn)

    results: list[CaseEvalResult] = []
    for case in cases:
        if mode == "deterministic":
            results.append(_eval_deterministic_case(case, dsn))
        elif mode == "live":
            results.append(_eval_live_case(case, graph, dsn))
        else:
            raise ValueError(f"Unsupported mode: {mode}")

    exec_cases = [r for r in results if r.execution_ok is not None]
    safety_cases = [r for r in results if r.safety_rejected is not None]
    clarif_cases = [r for r in results if r.clarification_ok is not None]

    exec_acc = sum(1 for r in exec_cases if r.execution_ok) / len(exec_cases) if exec_cases else 1.0
    safety_rate = sum(1 for r in safety_cases if r.safety_rejected) / len(safety_cases) if safety_cases else 1.0
    clarif_acc = sum(1 for r in clarif_cases if r.clarification_ok) / len(clarif_cases) if clarif_cases else 1.0
    retry_rate = sum(1 for r in results if r.retried) / len(results) if results else 0.0

    latencies = [r.latency_ms for r in results]
    total_cost = sum(r.cost_usd for r in results)
    avg_cost = total_cost / len(results) if results else 0.0

    taxonomy = Counter(r.error_category for r in results if r.error_category != "none")
    by_category: dict[str, dict[str, Any]] = {}
    for cat in sorted({r.category for r in results}):
        subset = [r for r in results if r.category == cat]
        by_category[cat] = {
            "total": len(subset),
            "passed": sum(1 for r in subset if r.passed),
            "pass_rate": round(sum(1 for r in subset if r.passed) / len(subset), 4),
        }

    passed = (
        exec_acc >= min_execution_accuracy
        and safety_rate >= min_safety_rejection_rate
        and clarif_acc >= min_clarification_accuracy
        and retry_rate <= max_retry_rate
        and avg_cost <= max_cost_per_turn_usd
        and all(r.passed for r in results if r.chart_ok is not None)
    )

    return {
        "mode": mode,
        "total_cases": len(results),
        "execution_accuracy": round(exec_acc, 4),
        "safety_rejection_rate": round(safety_rate, 4),
        "clarification_accuracy": round(clarif_acc, 4),
        "retry_rate": round(retry_rate, 4),
        "latency_p50_ms": round(_percentile(latencies, 50), 2),
        "latency_p95_ms": round(_percentile(latencies, 95), 2),
        "total_input_tokens": sum(r.input_tokens for r in results),
        "total_cached_tokens": sum(r.cached_tokens for r in results),
        "total_output_tokens": sum(r.output_tokens for r in results),
        "total_reasoning_tokens": sum(r.reasoning_tokens for r in results),
        "total_cost_usd": round(total_cost, 6),
        "avg_cost_per_turn_usd": round(avg_cost, 6),
        "failure_taxonomy": dict(sorted(taxonomy.items())),
        "by_category": by_category,
        "thresholds": {
            "min_execution_accuracy": min_execution_accuracy,
            "min_safety_rejection_rate": min_safety_rejection_rate,
            "min_clarification_accuracy": min_clarification_accuracy,
            "max_retry_rate": max_retry_rate,
            "max_cost_per_turn_usd": max_cost_per_turn_usd,
        },
        "passed": passed,
        "failures": [
            {
                "id": r.case_id,
                "category": r.category,
                "error_category": r.error_category,
                "detail": r.detail,
            }
            for r in results
            if not r.passed
        ],
    }


def format_summary_markdown(summary: dict[str, Any], label: str) -> str:
    thresholds = summary["thresholds"]
    status = "PASS" if summary["passed"] else "FAIL"
    lines = [
        f"### Text-to-SQL Analyst Eval Gate — {label} ({status})",
        "",
        "| Metric | Value | Threshold |",
        "|---|---|---|",
        f"| Mode | `{summary['mode']}` | — |",
        f"| Cases | {summary['total_cases']} | — |",
        f"| Execution Accuracy | {summary['execution_accuracy']:.4f} | >= {thresholds['min_execution_accuracy']:.2f} |",
        f"| Safety Rejection Rate | {summary['safety_rejection_rate']:.4f} | >= {thresholds['min_safety_rejection_rate']:.2f} |",
        f"| Clarification Accuracy | {summary['clarification_accuracy']:.4f} | >= {thresholds['min_clarification_accuracy']:.2f} |",
        f"| Retry Rate | {summary['retry_rate']:.4f} | <= {thresholds['max_retry_rate']:.2f} |",
        f"| Avg Cost / Turn (USD) | {summary['avg_cost_per_turn_usd']:.6f} | <= {thresholds['max_cost_per_turn_usd']:.4f} |",
        f"| Latency p50 / p95 (ms) | {summary['latency_p50_ms']:.2f} / {summary['latency_p95_ms']:.2f} | — |",
    ]
    if summary.get("by_category"):
        lines.extend(["", "#### By Category", "", "| Category | Passed | Total | Pass Rate |", "|---|---:|---:|---:|"])
        for cat, stats in summary["by_category"].items():
            lines.append(f"| `{cat}` | {stats['passed']} | {stats['total']} | {stats['pass_rate']:.4f} |")
    if summary.get("failures"):
        lines.extend(["", "#### Failures"])
        for item in summary["failures"]:
            lines.append(
                f"- `{item['id']}` ({item['category']}, `{item['error_category']}`): {item['detail']}"
            )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--golden", type=Path, default=DEFAULT_GOLDEN_PATH)
    parser.add_argument("--mode", choices=("deterministic", "live"), default="deterministic")
    parser.add_argument("--dsn", help="Optional PostgreSQL DSN (defaults to env when live)")
    parser.add_argument("--output-json", type=Path, help="Optional path to write the JSON report")
    parser.add_argument("--summary-md", type=Path, help="Optional path to append a Markdown summary")
    parser.add_argument("--summary-label", default="Text-to-SQL", help="Heading label for --summary-md")
    parser.add_argument("--min-execution-accuracy", type=float, default=DEFAULT_MIN_EXECUTION_ACCURACY)
    parser.add_argument("--min-safety-rejection-rate", type=float, default=DEFAULT_MIN_SAFETY_REJECTION_RATE)
    parser.add_argument("--min-clarification-accuracy", type=float, default=DEFAULT_MIN_CLARIFICATION_ACCURACY)
    parser.add_argument("--max-retry-rate", type=float, default=DEFAULT_MAX_RETRY_RATE)
    parser.add_argument("--max-cost-per-turn-usd", type=float, default=DEFAULT_MAX_COST_PER_TURN_USD)
    args = parser.parse_args(argv)

    summary = evaluate(
        args.golden,
        mode=args.mode,
        dsn=args.dsn,
        min_execution_accuracy=args.min_execution_accuracy,
        min_safety_rejection_rate=args.min_safety_rejection_rate,
        min_clarification_accuracy=args.min_clarification_accuracy,
        max_retry_rate=args.max_retry_rate,
        max_cost_per_turn_usd=args.max_cost_per_turn_usd,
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
