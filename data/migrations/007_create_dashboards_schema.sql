CREATE TABLE IF NOT EXISTS ai.dashboards (
    dashboard_id uuid PRIMARY KEY,
    title text NOT NULL DEFAULT 'My Dashboard',
    is_current boolean NOT NULL DEFAULT true,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_ai_dashboards_single_current
    ON ai.dashboards (is_current)
    WHERE is_current;

CREATE TABLE IF NOT EXISTS ai.dashboard_widgets (
    widget_id uuid PRIMARY KEY,
    dashboard_id uuid NOT NULL REFERENCES ai.dashboards (dashboard_id) ON DELETE CASCADE,
    position integer NOT NULL CHECK (position >= 0),
    col_span smallint NOT NULL DEFAULT 1 CHECK (col_span IN (1, 2)),
    layout_x integer NOT NULL DEFAULT 0 CHECK (layout_x >= 0),
    layout_y integer NOT NULL DEFAULT 0 CHECK (layout_y >= 0),
    layout_w integer NOT NULL DEFAULT 6 CHECK (layout_w >= 1 AND layout_w <= 12),
    layout_h integer NOT NULL DEFAULT 8 CHECK (layout_h >= 1 AND layout_h <= 24),
    chart_spec jsonb NOT NULL,
    dataset_spec jsonb NOT NULL,
    secondary_dataset_spec jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_ai_dashboard_widgets_order
    ON ai.dashboard_widgets (dashboard_id, position, created_at);

REVOKE ALL ON ai.dashboards, ai.dashboard_widgets FROM analyst_readonly;
