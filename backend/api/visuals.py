"""Closed visual response validation and deterministic dataset/chart builder."""

from datetime import date, datetime
from math import isfinite
import re
from typing import Any

from backend.api.schemas import (
    ChartSpec,
    ColumnType,
    DatasetColumn,
    DatasetProvenance,
    DatasetSpec,
)


ID_COLUMN_PATTERN = re.compile(r"(^id$|_id$)")
DATE_STRING_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ChartValidationError(ValueError):
    """Raised when a chart spec references invalid datasets, types, or columns."""


def _humanize_column(col: str) -> str:
    replacements = {
        "xg": "xG",
        "npxg": "npxG",
        "xa": "xA",
        "pct": "%",
        "per90": "/ 90",
        "pct_rank": "Percentile",
    }
    parts = [replacements.get(p, p.capitalize()) for p in col.split("_")]
    return " ".join(parts)


def _infer_unit(col_name: str) -> str | None:
    lower = col_name.lower()
    if lower.endswith("_pct") or lower.endswith("_share") or lower.endswith("_pct_rank"):
        return "%"
    if lower == "minutes_played":
        return "min"
    if "xg" in lower:
        return "xG"
    if "xa" in lower:
        return "xA"
    return None


def _infer_column_type(values: list[Any], col_name: str) -> ColumnType:
    non_null = [v for v in values if v is not None]
    if not non_null:
        return "string"
    if all(isinstance(v, bool) for v in non_null):
        return "boolean"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in non_null):
        return "integer"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null):
        return "number"
    if all(isinstance(v, (date, datetime)) for v in non_null) or (
        ("date" in col_name.lower())
        and all(isinstance(v, str) and DATE_STRING_PATTERN.match(v) for v in non_null)
    ):
        return "date"
    return "string"


def validate_charts_against_datasets(
    charts: list[ChartSpec],
    datasets: list[DatasetSpec],
) -> list[ChartSpec]:
    """Verify every chart binds to an existing dataset and valid column keys."""
    dataset_map = {ds.id: ds for ds in datasets}
    validated: list[ChartSpec] = []

    for chart in charts:
        ds = dataset_map.get(chart.data_source)
        if ds is None:
            raise ChartValidationError(
                f"Chart '{chart.id}' references unknown dataset '{chart.data_source}'."
            )
        col_keys = {col.key for col in ds.columns}

        def _require_key(key: str | None, field_name: str) -> str:
            if not key or key not in col_keys:
                raise ChartValidationError(
                    f"Chart '{chart.id}' field '{field_name}'={key!r} is missing from dataset '{ds.id}'."
                )
            return key

        def _check_keys(keys: list[str], field_name: str, require_non_empty: bool = False) -> None:
            if require_non_empty and not keys:
                raise ChartValidationError(
                    f"Chart '{chart.id}' requires non-empty '{field_name}'."
                )
            for k in keys:
                if k not in col_keys:
                    raise ChartValidationError(
                        f"Chart '{chart.id}' field '{field_name}' contains unknown key {k!r}."
                    )

        if chart.type == "table":
            _check_keys(chart.series_keys, "series_keys")
        elif chart.type == "pie_chart":
            _require_key(chart.category_key, "category_key")
            _require_key(chart.y_key, "y_key")
        elif chart.type in {"bar_chart", "timeline"}:
            _require_key(chart.x_key, "x_key")
            if chart.y_key:
                _require_key(chart.y_key, "y_key")
            elif not chart.series_keys:
                raise ChartValidationError(
                    f"Chart '{chart.id}' ({chart.type}) requires 'y_key' or 'series_keys'."
                )
            _check_keys(chart.series_keys, "series_keys")
        elif chart.type == "scatter_plot":
            _require_key(chart.x_key, "x_key")
            _require_key(chart.y_key, "y_key")
            if chart.label_key:
                _require_key(chart.label_key, "label_key")
        elif chart.type == "radar_chart":
            _require_key(chart.category_key, "category_key")
            _check_keys(chart.value_keys, "value_keys", require_non_empty=True)

        validated.append(chart)
    return validated


def build_visual_payload(
    columns: list[str],
    rows: list[dict[str, Any]],
    *,
    title: str = "Query Result",
    generated_sql: str | None = None,
    truncated: bool = False,
    competition_id: int = 43,
    season_id: int = 106,
    prefer_pie: bool = False,
) -> tuple[list[DatasetSpec], list[ChartSpec]]:
    """Build a typed DatasetSpec and validated ChartSpec(s) from SQL query rows."""
    if not columns or not rows:
        return [], []

    dataset_columns: list[DatasetColumn] = []
    for col in columns:
        col_values = [row.get(col) for row in rows]
        dataset_columns.append(
            DatasetColumn(
                key=col,
                label=_humanize_column(col),
                type=_infer_column_type(col_values, col),
                unit=_infer_unit(col),
            )
        )

    dataset = DatasetSpec(
        id="query_result_001",
        title=title,
        columns=dataset_columns,
        rows=rows,
        provenance=DatasetProvenance(
            competition_id=competition_id,
            season_id=season_id,
            metric_catalog_version="v1.0.0",
            generated_sql=generated_sql,
            truncated=truncated,
        ),
    )

    numeric_cols = [
        c.key
        for c in dataset_columns
        if c.type in {"number", "integer"} and not ID_COLUMN_PATTERN.search(c.key.lower())
    ]
    date_cols = [c.key for c in dataset_columns if c.type == "date"]
    string_cols = [c.key for c in dataset_columns if c.type == "string"]

    preferred_label = next(
        (
            c
            for c in ("player_name", "team_name", "stage_name", "role_bucket")
            if c in string_cols
        ),
        string_cols[0] if string_cols else None,
    )

    charts: list[ChartSpec] = []
    if prefer_pie and preferred_label and numeric_cols and not truncated:
        value_key = numeric_cols[0]
        values = [row.get(value_key) for row in rows]
        labels = [row.get(preferred_label) for row in rows]
        # Slices must be mutually exclusive categories with a nonzero, nonnegative total.
        if (
            all(isinstance(label, str) and label.strip() for label in labels)
            and len(set(labels)) == len(labels)
            and all(type(value) in (int, float) and isfinite(value) and value >= 0 for value in values)
            and any(value > 0 for value in values)
        ):
            charts.append(
                ChartSpec(
                    id="chart_001",
                    type="pie_chart",
                    title=f"{_humanize_column(value_key)} by {_humanize_column(preferred_label).lower()}",
                    data_source=dataset.id,
                    category_key=preferred_label,
                    y_key=value_key,
                )
            )
            return [dataset], validate_charts_against_datasets(charts, [dataset])

    if len(rows) >= 2 and date_cols and numeric_cols:
        charts.append(
            ChartSpec(
                id="chart_001",
                type="timeline",
                title=_humanize_column(numeric_cols[0]),
                data_source=dataset.id,
                x_key=date_cols[0],
                y_key=numeric_cols[0],
                series_keys=numeric_cols[:3],
            )
        )
    elif 2 <= len(rows) <= 5 and preferred_label and len(numeric_cols) >= 3 and all(
        c.endswith("_pct_rank") or c.endswith("_per90") for c in numeric_cols[:5]
    ):
        charts.append(
            ChartSpec(
                id="chart_001",
                type="radar_chart",
                title=f"Comparison ({preferred_label.replace('_', ' ').title()})",
                data_source=dataset.id,
                category_key=preferred_label,
                value_keys=numeric_cols[:5],
            )
        )
    elif 2 <= len(rows) <= 25 and preferred_label and numeric_cols:
        charts.append(
            ChartSpec(
                id="chart_001",
                type="bar_chart",
                title=_humanize_column(numeric_cols[0]),
                data_source=dataset.id,
                x_key=preferred_label,
                y_key=numeric_cols[0],
                series_keys=numeric_cols[:3],
            )
        )
    elif len(rows) >= 2:
        charts.append(
            ChartSpec(
                id="chart_001",
                type="table",
                title=title,
                data_source=dataset.id,
            )
        )

    validated = validate_charts_against_datasets(charts, [dataset])
    return [dataset], validated
