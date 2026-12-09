"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import {
  GridLayout,
  useContainerWidth,
  verticalCompactor,
  type Layout,
  type LayoutItem,
} from "react-grid-layout";
import {
  LayoutDashboard,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  Trash2,
} from "lucide-react";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import {
  createDashboard,
  deleteDashboard,
  getCurrentDashboard,
  getDashboard,
  listDashboards,
  updateDashboardLayout,
  updateDashboardTitle,
  updateDashboardWidget,
  type ChartType,
  type DashboardDetail,
  type DashboardSummary,
} from "@/lib/api";
import { cn } from "@/lib/utils";

const PITCH_TYPES = new Set<ChartType>([
  "shot_map",
  "pass_network",
  "pitch_heatmap",
  "pass_sonar",
]);

const RADIAL_TYPES = new Set<ChartType>([
  "pie_chart",
  "pizza_chart",
  "radar_chart",
]);

function widgetSizeLimits(type: ChartType) {
  if (PITCH_TYPES.has(type) || RADIAL_TYPES.has(type)) {
    return { minW: 4, maxW: 12, minH: 7, maxH: 14 };
  }
  return { minW: 4, maxW: 12, minH: 6, maxH: 16 };
}

export default function DashboardPage() {
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [active, setActive] = useState<DashboardDetail | null>(null);
  const [titleDraft, setTitleDraft] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { containerRef, width, mounted } = useContainerWidth();

  useEffect(() => {
    let cancelled = false;
    Promise.all([listDashboards(), getCurrentDashboard()])
      .then(([list, current]) => {
        if (cancelled) return;
        setDashboards(list);
        setActive(current);
        setTitleDraft(current.title);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load dashboards");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const selectDashboard = async (dashboardId: string) => {
    setBusy(true);
    setError(null);
    try {
      const detail = await getDashboard(dashboardId);
      setActive(detail);
      setTitleDraft(detail.title);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboard");
    } finally {
      setBusy(false);
    }
  };

  const handleNewDashboard = async () => {
    setBusy(true);
    setError(null);
    try {
      const created = await createDashboard("Untitled Dashboard");
      setActive(created);
      setTitleDraft(created.title);
      setDashboards((prev) => [
        {
          dashboard_id: created.dashboard_id,
          title: created.title,
          is_current: created.is_current,
          widget_count: 0,
          created_at: created.created_at,
          updated_at: created.updated_at,
        },
        ...prev.map((d) => ({ ...d, is_current: false })),
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create dashboard");
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteDashboard = async (dashboardId: string) => {
    if (busy) return;
    setBusy(true);
    setDeletingId(dashboardId);
    setError(null);
    try {
      await Promise.all([
        deleteDashboard(dashboardId),
        new Promise((resolve) => setTimeout(resolve, 160)),
      ]);
      const list = await listDashboards();
      setDashboards(list);
      if (active?.dashboard_id === dashboardId) {
        const next = await getCurrentDashboard();
        setActive(next);
        setTitleDraft(next.title);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete dashboard");
    } finally {
      setDeletingId(null);
      setBusy(false);
    }
  };

  const handleTitleCommit = async () => {
    if (!active) return;
    const trimmed = titleDraft.trim();
    if (!trimmed || trimmed === active.title) {
      setTitleDraft(active.title);
      return;
    }
    try {
      const updated = await updateDashboardTitle(active.dashboard_id, trimmed);
      setTitleDraft(updated.title);
      setActive((prev) => (prev ? { ...prev, title: updated.title } : prev));
      setDashboards((prev) =>
        prev.map((d) => (d.dashboard_id === updated.dashboard_id ? updated : d)),
      );
    } catch (err) {
      setTitleDraft(active.title);
      setError(err instanceof Error ? err.message : "Failed to rename dashboard");
    }
  };

  const layout = useMemo<LayoutItem[]>(() => {
    if (!active) return [];
    return active.widgets.map((widget) => {
      const limits = widgetSizeLimits(widget.chart.type);
      return {
        i: widget.widget_id,
        x: Math.min(widget.x, 12 - limits.minW),
        y: widget.y,
        w: Math.max(limits.minW, Math.min(limits.maxW, widget.w)),
        h: Math.max(limits.minH, Math.min(limits.maxH, widget.h)),
        ...limits,
      };
    });
  }, [active]);

  const persistLayout = useCallback(
    (nextLayout: Layout) => {
      if (!active) return;
      const byId = new Map(nextLayout.map((item) => [item.i, item]));
      setActive((prev) =>
        prev
          ? {
              ...prev,
              widgets: prev.widgets.map((w) => {
                const l = byId.get(w.widget_id);
                return l ? { ...w, x: l.x, y: l.y, w: l.w, h: l.h } : w;
              }),
            }
          : prev,
      );
      updateDashboardLayout(
        active.dashboard_id,
        nextLayout.map((item) => ({
          widget_id: item.i,
          x: item.x,
          y: item.y,
          w: item.w,
          h: item.h,
        })),
      ).catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to save layout");
      });
    },
    [active],
  );

  const handleRenameWidget = useCallback(
    (widgetId: string, newTitle: string) => {
      if (!active) return;
      setActive((prev) =>
        prev
          ? {
              ...prev,
              widgets: prev.widgets.map((w) =>
                w.widget_id === widgetId ? { ...w, chart: { ...w.chart, title: newTitle } } : w,
              ),
            }
          : prev,
      );
      updateDashboardWidget(active.dashboard_id, widgetId, { title: newTitle }).catch((err) => {
        setError(err instanceof Error ? err.message : "Failed to rename widget");
      });
    },
    [active],
  );

  return (
    <div className="flex h-[calc(100dvh-3.5rem)] overflow-hidden bg-background">
      <aside
        aria-label="Dashboards"
        className={cn(
          "flex shrink-0 flex-col overflow-hidden border-r border-border bg-card/80 motion-safe:transition-[width] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          sidebarOpen ? "w-64" : "w-11",
        )}
      >
        {sidebarOpen ? (
          <>
            <div className="flex w-64 items-center justify-end px-2 pt-2.5 pb-1">
              <button
                type="button"
                onClick={() => setSidebarOpen(false)}
                aria-label="Collapse sidebar"
                className="rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
              >
                <PanelLeftClose className="size-4" />
              </button>
            </div>

            <nav className="w-64 flex-1 space-y-1 overflow-y-auto px-2 pb-2" aria-label="Saved dashboards">
              <button
                type="button"
                disabled={busy}
                onClick={handleNewDashboard}
                aria-label="New Dashboard"
                className="group/new flex w-full items-center gap-2 rounded-lg border border-dashed border-border/80 px-3 py-2 text-left text-xs font-medium text-muted-foreground hover:border-primary/40 hover:bg-accent/50 hover:text-primary disabled:opacity-50 motion-safe:transition-all motion-safe:duration-150 motion-safe:active:scale-[0.98]"
              >
                <Plus className="size-3.5 shrink-0 motion-safe:transition-transform motion-safe:duration-200 group-hover/new:motion-safe:rotate-90" />
                <span>New Dashboard</span>
              </button>
              {dashboards.map((d) => {
                const selected = active?.dashboard_id === d.dashboard_id;
                const isDeleting = deletingId === d.dashboard_id;
                return (
                  <div
                    key={d.dashboard_id}
                    className={cn(
                      "dashboard-item-in group flex items-center gap-1 rounded-lg pr-1 motion-safe:transition-[opacity,transform] motion-safe:duration-150",
                      isDeleting && "pointer-events-none scale-95 opacity-0",
                      selected
                        ? "bg-accent text-primary"
                        : "text-foreground hover:bg-secondary/80",
                    )}
                  >
                    <button
                      type="button"
                      onClick={() => selectDashboard(d.dashboard_id)}
                      className={cn(
                        "min-w-0 flex-1 truncate px-3 py-2 text-left text-xs motion-safe:transition-transform motion-safe:duration-100 motion-safe:active:scale-[0.98]",
                        selected && "font-semibold",
                      )}
                    >
                      {d.title}
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteDashboard(d.dashboard_id);
                      }}
                      aria-label={`Delete ${d.title}`}
                      title={`Delete ${d.title}`}
                      className="shrink-0 rounded-md p-1.5 text-muted-foreground opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100 hover:text-destructive disabled:pointer-events-none motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-110 motion-safe:active:scale-90"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>
                );
              })}
            </nav>
          </>
        ) : (
          <div className="flex w-11 flex-col items-center gap-1.5 pt-2.5">
            <button
              type="button"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open sidebar"
              title="Open sidebar"
              className="rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <PanelLeftOpen className="size-4" />
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={handleNewDashboard}
              aria-label="New Dashboard"
              title="New Dashboard"
              className="group/new rounded-lg p-1.5 text-muted-foreground hover:bg-accent/60 hover:text-primary disabled:opacity-50 motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <Plus className="size-4 motion-safe:transition-transform motion-safe:duration-200 group-hover/new:motion-safe:rotate-90" />
            </button>
          </div>
        )}
      </aside>

      <div className="flex min-w-0 flex-1 flex-col overflow-x-hidden overflow-y-auto">
        <div className="sticky top-0 z-20 flex items-center bg-background/85 px-4 py-3 backdrop-blur-md sm:px-8">
          <div className="inline-grid max-w-full items-center">
            <span
              aria-hidden="true"
              className="invisible col-start-1 row-start-1 px-1 py-1 text-lg font-semibold tracking-tight whitespace-pre sm:text-xl"
            >
              {titleDraft || "Dashboard title"}
            </span>
            <input
              type="text"
              value={titleDraft}
              onChange={(e) => setTitleDraft(e.target.value)}
              onBlur={handleTitleCommit}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
              }}
              aria-label="Dashboard title"
              placeholder="Dashboard title"
              disabled={!active}
              className="col-start-1 row-start-1 w-full min-w-[8ch] border-0 bg-transparent px-1 py-1 text-lg font-semibold tracking-tight text-foreground outline-none focus:outline-none focus-visible:outline-none sm:text-xl"
            />
          </div>
        </div>

        <div className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-8">
          {error && (
            <p className="mb-4 rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          )}

          <div ref={containerRef} className="w-full">
            {loading ? (
              <p className="py-12 text-center text-sm text-muted-foreground">Loading dashboard...</p>
            ) : !active || active.widgets.length === 0 ? (
              <div
                key={active?.dashboard_id ?? "empty"}
                className="dashboard-canvas-in mx-auto mt-12 flex max-w-md flex-col items-center rounded-2xl border border-dashed border-border bg-card/70 px-6 py-12 text-center"
              >
                <div className="mb-3 flex size-10 items-center justify-center rounded-xl bg-accent text-primary">
                  <LayoutDashboard className="size-5" />
                </div>
                <h2 className="text-base font-semibold text-foreground">No charts pinned yet</h2>
                <p className="mt-1.5 text-sm text-muted-foreground">
                  Add one by asking the Data Analyst.
                </p>
                <Link
                  href="/"
                  className="mt-4 rounded-lg bg-primary px-4 py-2 text-xs font-medium text-primary-foreground hover:bg-primary/90 motion-safe:transition-transform motion-safe:duration-150 motion-safe:hover:scale-[1.02] motion-safe:active:scale-95"
                >
                  Go to Chat
                </Link>
              </div>
            ) : (
              mounted && (
                <div key={active.dashboard_id} className="dashboard-canvas-in">
                  <GridLayout
                  width={width}
                  layout={layout}
                  compactor={verticalCompactor}
                  gridConfig={{
                    cols: 12,
                    rowHeight: 40,
                    margin: [16, 16],
                    containerPadding: [0, 0],
                  }}
                  dragConfig={{
                    enabled: true,
                    handle: ".dashboard-drag-handle",
                    cancel: "input, textarea, button, select",
                  }}
                  resizeConfig={{
                    enabled: true,
                    handles: ["se", "sw", "ne", "nw"],
                  }}
                  onDragStop={(nextLayout) => persistLayout(nextLayout)}
                  onResizeStop={(nextLayout) => persistLayout(nextLayout)}
                >
                  {active.widgets.map((widget) => (
                    <div key={widget.widget_id} className="min-w-0">
                      <ChartRenderer
                        chart={widget.chart}
                        dataset={widget.dataset}
                        secondaryDataset={widget.secondary_dataset ?? undefined}
                        fillContainer
                        onRename={(newTitle) => handleRenameWidget(widget.widget_id, newTitle)}
                      />
                    </div>
                  ))}
                  </GridLayout>
                </div>
              )
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
