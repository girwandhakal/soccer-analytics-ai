"""Run the same comparison service used by the workbench from Chat."""

from typing import Any

from backend.agents.state import AnalystState
from backend.api.comparisons import ComparisonNotFound, run_comparison
from backend.api.schemas import ComparisonRequest


def run_comparison_tool(state: AnalystState, dsn: str | None) -> dict[str, Any]:
    entities = state.get("resolved_entities") or {}
    players = entities.get("players", [])
    mode = "player" if players else "team"
    subjects = players or entities.get("teams", [])
    key = f"{mode}_id"
    role = subjects[0].get("role_bucket") if players else None
    if players and role != subjects[1].get("role_bucket"):
        role = None
    request = ComparisonRequest(
        mode=mode, entity_a_id=subjects[0][key], entity_b_id=subjects[1][key],
        stage_scope=(state.get("effective_filters") or {}).get("stage", "all"), role_bucket=role,
        min_minutes=180 if players else 0,
    )
    try:
        result = run_comparison(request, dsn=dsn)
    except ComparisonNotFound as exc:
        return {"status": "unanswerable", "answer_markdown": str(exc)}
    rows = [metric.model_dump() for metric in result.deltas]
    steps = list(state.get("reasoning_steps", []))
    steps.append({"step": "run_comparison", "label": "Compare subjects", "detail": result.cohort_label})
    return {
        "tool_datasets": [ds.model_dump() for ds in result.datasets],
        "tool_charts": [chart.model_dump() for chart in result.charts],
        "query_columns": list(rows[0]) if rows else [], "query_rows": rows,
        "reasoning_steps": steps,
    }
