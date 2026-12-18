"""PostgreSQL persistence and layout operations for custom user dashboards."""

import json
from typing import Any
from uuid import uuid4

import psycopg
from psycopg.rows import dict_row

from backend.api.schemas import (
    AddDashboardWidgetRequest,
    ChartSpec,
    DashboardDetailResponse,
    DashboardSummaryResponse,
    DashboardWidgetResponse,
    DatasetSpec,
    UpdateDashboardLayoutRequest,
    UpdateDashboardWidgetRequest,
)
from data.ingestion.db import resolve_dsn

def _lock_dashboard_catalog(conn: psycopg.Connection[Any]) -> None:
    # Serialize current-dashboard changes and title selection, even when the catalog is empty.
    conn.execute("SELECT pg_advisory_xact_lock(730018);")


def _iso(val: Any) -> str:
    return val.isoformat() if hasattr(val, "isoformat") else str(val)


def _row_to_widget(row: dict[str, Any]) -> DashboardWidgetResponse:
    secondary = row.get("secondary_dataset_spec")
    return DashboardWidgetResponse(
        widget_id=str(row["widget_id"]),
        dashboard_id=str(row["dashboard_id"]),
        position=int(row["position"]),
        col_span=2 if int(row["col_span"]) == 2 else 1,
        x=int(row.get("layout_x") or 0),
        y=int(row.get("layout_y") or 0),
        w=int(row.get("layout_w") or 6),
        h=int(row.get("layout_h") or 8),
        chart=ChartSpec.model_validate(row["chart_spec"]),
        dataset=DatasetSpec.model_validate(row["dataset_spec"]),
        secondary_dataset=DatasetSpec.model_validate(secondary) if secondary else None,
        created_at=_iso(row["created_at"]),
    )


def _row_to_summary(row: dict[str, Any]) -> DashboardSummaryResponse:
    return DashboardSummaryResponse(
        dashboard_id=str(row["dashboard_id"]),
        title=str(row["title"]),
        is_current=bool(row["is_current"]),
        widget_count=int(row.get("widget_count") or 0),
        created_at=_iso(row["created_at"]),
        updated_at=_iso(row["updated_at"]),
    )


def _dedupe_title(
    conn: psycopg.Connection[Any],
    desired_title: str,
    *,
    exclude_dashboard_id: str | None = None,
) -> str:
    if exclude_dashboard_id is not None:
        rows = conn.execute(
            "SELECT title FROM ai.dashboards WHERE dashboard_id <> %s;",
            (exclude_dashboard_id,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT title FROM ai.dashboards;").fetchall()

    existing_lower = {str(r["title"]).strip().lower() for r in rows}
    if desired_title.lower() not in existing_lower:
        return desired_title

    suffix = 1
    while f"{desired_title} ({suffix})".lower() in existing_lower:
        suffix += 1
    return f"{desired_title} ({suffix})"


def _ensure_current_dashboard(conn: psycopg.Connection[Any]) -> dict[str, Any]:
    existing = conn.execute(
        """
        SELECT dashboard_id, title, is_current, created_at, updated_at
        FROM ai.dashboards
        ORDER BY is_current DESC, updated_at DESC
        LIMIT 1;
        """
    ).fetchone()
    if existing is not None:
        return dict(existing)

    dash_id = str(uuid4())
    row = conn.execute(
        """
        INSERT INTO ai.dashboards (dashboard_id, title, is_current)
        VALUES (%s, 'My Dashboard', true)
        RETURNING dashboard_id, title, is_current, created_at, updated_at;
        """,
        (dash_id,),
    ).fetchone()
    return dict(row)


def _fetch_dashboard_detail(conn: psycopg.Connection[Any], dashboard_id: str) -> DashboardDetailResponse | None:
    dash = conn.execute(
        """
        SELECT dashboard_id, title, is_current, created_at, updated_at
        FROM ai.dashboards
        WHERE dashboard_id = %s;
        """,
        (dashboard_id,),
    ).fetchone()
    if dash is None:
        return None

    widgets = conn.execute(
        """
        SELECT widget_id, dashboard_id, position, col_span,
               layout_x, layout_y, layout_w, layout_h,
               chart_spec, dataset_spec, secondary_dataset_spec, created_at
        FROM ai.dashboard_widgets
        WHERE dashboard_id = %s
        ORDER BY layout_y ASC, layout_x ASC, position ASC, created_at ASC;
        """,
        (dashboard_id,),
    ).fetchall()

    return DashboardDetailResponse(
        dashboard_id=str(dash["dashboard_id"]),
        title=str(dash["title"]),
        is_current=bool(dash["is_current"]),
        created_at=_iso(dash["created_at"]),
        updated_at=_iso(dash["updated_at"]),
        widgets=[_row_to_widget(dict(w)) for w in widgets],
    )


def list_dashboards(*, dsn: str | None = None) -> list[DashboardSummaryResponse]:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        _lock_dashboard_catalog(conn)
        _ensure_current_dashboard(conn)
        rows = conn.execute(
            """
            SELECT
                d.dashboard_id,
                d.title,
                d.is_current,
                d.created_at,
                d.updated_at,
                COUNT(w.widget_id)::int AS widget_count
            FROM ai.dashboards d
            LEFT JOIN ai.dashboard_widgets w ON w.dashboard_id = d.dashboard_id
            GROUP BY d.dashboard_id
            ORDER BY d.is_current DESC, d.updated_at DESC, d.created_at DESC;
            """
        ).fetchall()
        conn.commit()
    return [_row_to_summary(dict(r)) for r in rows]


def create_dashboard(title: str = "Untitled Dashboard", *, dsn: str | None = None) -> DashboardDetailResponse:
    dash_id = str(uuid4())
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        _lock_dashboard_catalog(conn)
        unique_title = _dedupe_title(conn, title.strip() or "Untitled Dashboard")
        conn.execute("UPDATE ai.dashboards SET is_current = false WHERE is_current;")
        conn.execute(
            """
            INSERT INTO ai.dashboards (dashboard_id, title, is_current)
            VALUES (%s, %s, true);
            """,
            (dash_id, unique_title),
        )
        detail = _fetch_dashboard_detail(conn, dash_id)
        conn.commit()
    assert detail is not None
    return detail


def get_current_dashboard(*, dsn: str | None = None) -> DashboardDetailResponse:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        _lock_dashboard_catalog(conn)
        dash = _ensure_current_dashboard(conn)
        detail = _fetch_dashboard_detail(conn, str(dash["dashboard_id"]))
        conn.commit()
    assert detail is not None
    return detail


def get_dashboard(dashboard_id: str, *, dsn: str | None = None) -> DashboardDetailResponse | None:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        detail = _fetch_dashboard_detail(conn, dashboard_id)
        conn.commit()
    return detail


def update_dashboard_title(
    dashboard_id: str,
    title: str,
    *,
    dsn: str | None = None,
) -> DashboardSummaryResponse | None:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        _lock_dashboard_catalog(conn)
        unique_title = _dedupe_title(conn, title.strip(), exclude_dashboard_id=dashboard_id)
        row = conn.execute(
            """
            UPDATE ai.dashboards
            SET title = %s, updated_at = now()
            WHERE dashboard_id = %s
            RETURNING dashboard_id, title, is_current, created_at, updated_at,
                      (SELECT COUNT(*)::int FROM ai.dashboard_widgets w WHERE w.dashboard_id = ai.dashboards.dashboard_id) AS widget_count;
            """,
            (unique_title, dashboard_id),
        ).fetchone()
        conn.commit()
    return _row_to_summary(dict(row)) if row else None


def delete_dashboard(dashboard_id: str, *, dsn: str | None = None) -> bool:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        _lock_dashboard_catalog(conn)
        deleted = conn.execute(
            """
            DELETE FROM ai.dashboards
            WHERE dashboard_id = %s
            RETURNING is_current;
            """,
            (dashboard_id,),
        ).fetchone()
        if deleted is None:
            return False

        if bool(deleted["is_current"]):
            next_dash = conn.execute(
                """
                SELECT dashboard_id
                FROM ai.dashboards
                ORDER BY updated_at DESC, created_at DESC
                LIMIT 1;
                """
            ).fetchone()
            if next_dash is not None:
                conn.execute(
                    "UPDATE ai.dashboards SET is_current = true WHERE dashboard_id = %s;",
                    (str(next_dash["dashboard_id"]),),
                )
        conn.commit()
    return True


def add_widget(
    dashboard_id: str,
    req: AddDashboardWidgetRequest,
    *,
    dsn: str | None = None,
) -> DashboardWidgetResponse | None:
    widget_id = str(uuid4())
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        dash = conn.execute(
            "SELECT dashboard_id FROM ai.dashboards WHERE dashboard_id = %s FOR UPDATE;",
            (dashboard_id,),
        ).fetchone()
        if dash is None:
            return None

        pos_row = conn.execute(
            """
            SELECT
                COALESCE(MAX(position), -1) + 1 AS next_pos,
                COALESCE(MAX(layout_y + layout_h), 0) AS next_y
            FROM ai.dashboard_widgets
            WHERE dashboard_id = %s;
            """,
            (dashboard_id,),
        ).fetchone()
        next_pos = int(pos_row["next_pos"]) if pos_row else 0
        next_y = int(pos_row["next_y"]) if pos_row else 0
        is_kpi = req.chart.type == "kpi_card"
        is_sequence = req.chart.type == "sequence_map"
        default_w = 5 if is_sequence else (12 if req.col_span == 2 else (3 if is_kpi else 6))
        default_h = 11 if is_sequence else (3 if is_kpi else 8)

        row = conn.execute(
            """
            INSERT INTO ai.dashboard_widgets (
                widget_id, dashboard_id, position, col_span,
                layout_x, layout_y, layout_w, layout_h,
                chart_spec, dataset_spec, secondary_dataset_spec
            )
            VALUES (%s, %s, %s, %s, 0, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb)
            RETURNING widget_id, dashboard_id, position, col_span,
                      layout_x, layout_y, layout_w, layout_h,
                      chart_spec, dataset_spec, secondary_dataset_spec, created_at;
            """,
            (
                widget_id,
                dashboard_id,
                next_pos,
                req.col_span,
                next_y,
                default_w,
                default_h,
                json.dumps(req.chart.model_dump(mode="json")),
                json.dumps(req.dataset.model_dump(mode="json")),
                json.dumps(req.secondary_dataset.model_dump(mode="json"))
                if req.secondary_dataset
                else None,
            ),
        ).fetchone()
        conn.execute("UPDATE ai.dashboards SET updated_at = now() WHERE dashboard_id = %s;", (dashboard_id,))
        conn.commit()
    return _row_to_widget(dict(row))


def update_widget(
    dashboard_id: str,
    widget_id: str,
    req: UpdateDashboardWidgetRequest,
    *,
    dsn: str | None = None,
) -> DashboardDetailResponse | None:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        dash = conn.execute(
            "SELECT dashboard_id FROM ai.dashboards WHERE dashboard_id = %s FOR UPDATE;",
            (dashboard_id,),
        ).fetchone()
        if dash is None:
            return None

        existing = conn.execute(
            "SELECT widget_id FROM ai.dashboard_widgets WHERE dashboard_id = %s AND widget_id = %s;",
            (dashboard_id, widget_id),
        ).fetchone()
        if existing is None:
            return None

        if req.col_span is not None:
            conn.execute(
                "UPDATE ai.dashboard_widgets SET col_span = %s WHERE widget_id = %s;",
                (req.col_span, widget_id),
            )

        if req.title is not None:
            conn.execute(
                """
                UPDATE ai.dashboard_widgets
                SET chart_spec = jsonb_set(chart_spec, '{title}', to_jsonb(%s::text))
                WHERE widget_id = %s;
                """,
                (req.title, widget_id),
            )

        if req.subtitle is not None:
            conn.execute(
                """
                UPDATE ai.dashboard_widgets
                SET chart_spec = jsonb_set(chart_spec, '{subtitle}', to_jsonb(%s::text), true)
                WHERE widget_id = %s;
                """,
                (req.subtitle, widget_id),
            )

        if req.position is not None:
            ordered = [
                str(r["widget_id"])
                for r in conn.execute(
                    """
                    SELECT widget_id
                    FROM ai.dashboard_widgets
                    WHERE dashboard_id = %s
                    ORDER BY position ASC, created_at ASC;
                    """,
                    (dashboard_id,),
                ).fetchall()
            ]
            if widget_id in ordered:
                ordered.remove(widget_id)
                target_idx = max(0, min(req.position, len(ordered)))
                ordered.insert(target_idx, widget_id)
                for idx, wid in enumerate(ordered):
                    conn.execute(
                        "UPDATE ai.dashboard_widgets SET position = %s WHERE widget_id = %s;",
                        (idx, wid),
                    )

        conn.execute("UPDATE ai.dashboards SET updated_at = now() WHERE dashboard_id = %s;", (dashboard_id,))
        detail = _fetch_dashboard_detail(conn, dashboard_id)
        conn.commit()
    return detail


def update_dashboard_layout(
    dashboard_id: str,
    req: UpdateDashboardLayoutRequest,
    *,
    dsn: str | None = None,
) -> DashboardDetailResponse | None:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        dash = conn.execute(
            "SELECT dashboard_id FROM ai.dashboards WHERE dashboard_id = %s FOR UPDATE;",
            (dashboard_id,),
        ).fetchone()
        if dash is None:
            return None

        sorted_items = sorted(req.items, key=lambda item: (item.y, item.x))
        for idx, item in enumerate(sorted_items):
            conn.execute(
                """
                UPDATE ai.dashboard_widgets
                SET layout_x = %s,
                    layout_y = %s,
                    layout_w = %s,
                    layout_h = %s,
                    position = %s
                WHERE dashboard_id = %s AND widget_id = %s;
                """,
                (item.x, item.y, item.w, item.h, idx, dashboard_id, str(item.widget_id)),
            )

        conn.execute("UPDATE ai.dashboards SET updated_at = now() WHERE dashboard_id = %s;", (dashboard_id,))
        detail = _fetch_dashboard_detail(conn, dashboard_id)
        conn.commit()
    return detail


def delete_widget(
    dashboard_id: str,
    widget_id: str,
    *,
    dsn: str | None = None,
) -> DashboardDetailResponse | None:
    with psycopg.connect(resolve_dsn(dsn), row_factory=dict_row) as conn:
        dash = conn.execute(
            "SELECT dashboard_id FROM ai.dashboards WHERE dashboard_id = %s FOR UPDATE;",
            (dashboard_id,),
        ).fetchone()
        if dash is None:
            return None

        deleted = conn.execute(
            """
            DELETE FROM ai.dashboard_widgets
            WHERE dashboard_id = %s AND widget_id = %s
            RETURNING widget_id;
            """,
            (dashboard_id, widget_id),
        ).fetchone()
        if deleted is None:
            return None

        conn.execute("UPDATE ai.dashboards SET updated_at = now() WHERE dashboard_id = %s;", (dashboard_id,))
        detail = _fetch_dashboard_detail(conn, dashboard_id)
        conn.commit()
    return detail
