"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  GridLayout,
  useContainerWidth,
  verticalCompactor,
  type Layout,
  type LayoutItem,
} from "react-grid-layout";
import {
  CircleDot,
  LayoutDashboard,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
} from "lucide-react";
import { HoldToDeleteButton } from "@/components/hold-to-delete-button";
import { ChartSkeleton } from "@/components/charts/chart-card";
import { ChartRenderer } from "@/components/charts/chart-renderer";
import { isPitchChart } from "@/components/charts/pitch-charts";
import {
  createDashboard,
  deleteDashboard,
  deleteDashboardWidget,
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
import { DashboardExportButton } from "./dashboard-export-button";
import { getPdfPageBreaks } from "./dashboard-pdf-layout";

const RADIAL_TYPES = new Set<ChartType>([
  "pie_chart",
  "pizza_chart",
  "radar_chart",
]);

function widgetSizeLimits(type: ChartType) {
  if (type === "kpi_card") {
    return { minW: 2, maxW: 12, minH: 3, maxH: 8 };
  }
  if (type === "sequence_map") {
    return { minW: 5, maxW: 5, minH: 11, maxH: 11, isResizable: false };
  }
  if (isPitchChart(type) || RADIAL_TYPES.has(type)) {
    return { minW: 4, maxW: 12, minH: 7, maxH: 14 };
  }
  return { minW: 4, maxW: 12, minH: 6, maxH: 16 };
}

export function DashboardView({
  isVisible,
  onNavigateChat,
}: {
  isVisible: boolean;
  onNavigateChat: () => void;
}) {
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [active, setActive] = useState<DashboardDetail | null>(null);
  const [titleDraft, setTitleDraft] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [loading, setLoading] = useState(true);
  const [switchingSkeletonCount, setSwitchingSkeletonCount] = useState<number | null>(null);
  const [skeletonCount, setSkeletonCount] = useState(2);
  const [skeletonVisible, setSkeletonVisible] = useState(true);
  const [skeletonFading, setSkeletonFading] = useState(false);
  const handoffTimerRef = useRef<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [movableWidgetId, setMovableWidgetId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { containerRef, width, mounted } = useContainerWidth();
  const hasLoadedRef = useRef(false);

  const refreshDashboards = useCallback(async (targetId?: string) => {
    try {
      const [list, detail] = await Promise.all([
        listDashboards(),
        targetId ? getDashboard(targetId) : getCurrentDashboard(),
      ]);
      setDashboards(list);
      if (detail) {
        setActive((prev) =>
          prev &&
          prev.dashboard_id === detail.dashboard_id &&
          prev.updated_at === detail.updated_at &&
          prev.widgets.length === detail.widgets.length
            ? prev
            : detail,
        );
        setTitleDraft((prev) => (prev === detail.title ? prev : detail.title));
      } else {
        const current = await getCurrentDashboard();
        setActive(current);
        setTitleDraft(current.title);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load dashboards");
    }
  }, []);

  const beginSkeletonHandoff = useCallback(() => {
    if (handoffTimerRef.current !== null) {
      window.clearTimeout(handoffTimerRef.current);
    }
    // Wait two animation frames so GridLayout and ECharts finish their first
    // measured paint underneath before crossfading the skeleton away.
    requestAnimationFrame(() => {
      requestAnimationFrame(() => {
        setSkeletonFading(true);
      });
    });
    handoffTimerRef.current = window.setTimeout(() => {
      setSkeletonVisible(false);
      setSkeletonFading(false);
      handoffTimerRef.current = null;
    }, 280);
  }, []);

  useEffect(() => {
    let cancelled = false;
    Promise.all([listDashboards(), getCurrentDashboard()])
      .then(([list, current]) => {
        if (cancelled) return;
        setDashboards(list);
        setActive(current);
        setTitleDraft(current.title);
        hasLoadedRef.current = true;
      })
      .catch((err) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Failed to load dashboards");
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
          beginSkeletonHandoff();
        }
      });
    return () => {
      cancelled = true;
      if (handoffTimerRef.current !== null) {
        window.clearTimeout(handoffTimerRef.current);
      }
    };
  }, []);

  // Silently sync widgets pinned from Chat whenever the user switches to Dashboard.
  useEffect(() => {
    if (!isVisible || !hasLoadedRef.current) return;
    void refreshDashboards(active?.dashboard_id);
  }, [isVisible, active?.dashboard_id, refreshDashboards]);

  useEffect(() => {
    if (!movableWidgetId) return;
    const onPointerDown = (e: MouseEvent) => {
      const target = e.target as HTMLElement | null;
      const widgetEl = target?.closest<HTMLElement>("[data-widget-id]");
      if (widgetEl?.dataset.widgetId !== movableWidgetId) {
        setMovableWidgetId(null);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setMovableWidgetId(null);
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [movableWidgetId]);

  const selectDashboard = async (dashboardId: string) => {
    if (active?.dashboard_id === dashboardId) return;
    if (handoffTimerRef.current !== null) {
      window.clearTimeout(handoffTimerRef.current);
      handoffTimerRef.current = null;
    }
    const targetCount = Math.min(
      Math.max(dashboards.find((d) => d.dashboard_id === dashboardId)?.widget_count ?? 2, 2),
      4,
    );
    setSkeletonCount(targetCount);
    setSkeletonVisible(true);
    setSkeletonFading(false);
    setSwitchingSkeletonCount(targetCount);
    setBusy(true);
    setError(null);
    try {
      const detail = await getDashboard(dashboardId);
      setActive(detail);
      setTitleDraft(detail.title);
      beginSkeletonHandoff();
    } catch (err) {
      setSkeletonVisible(false);
      setError(err instanceof Error ? err.message : "Failed to load dashboard");
    } finally {
      setSwitchingSkeletonCount(null);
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

  const pageBreaks = useMemo(
    () => (active ? getPdfPageBreaks(active.widgets) : []),
    [active],
  );

  const persistLayout = useCallback(
    (nextLayout: Layout) => {
      setMovableWidgetId(null);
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

  const handleUpdateWidgetSubtitle = useCallback(
    (widgetId: string, newSubtitle: string) => {
      if (!active) return;
      setActive((prev) =>
        prev
          ? {
              ...prev,
              widgets: prev.widgets.map((w) =>
                w.widget_id === widgetId
                  ? { ...w, chart: { ...w.chart, subtitle: newSubtitle } }
                  : w,
              ),
            }
          : prev,
      );
      updateDashboardWidget(active.dashboard_id, widgetId, { subtitle: newSubtitle }).catch(
        (err) => {
          setError(err instanceof Error ? err.message : "Failed to update subtitle");
        },
      );
    },
    [active],
  );

  const handleDeleteWidget = useCallback(
    (widgetId: string) => {
      if (!active) return;
      if (movableWidgetId === widgetId) setMovableWidgetId(null);
      setActive((prev) =>
        prev
          ? {
              ...prev,
              widgets: prev.widgets.filter((w) => w.widget_id !== widgetId),
            }
          : prev,
      );
      deleteDashboardWidget(active.dashboard_id, widgetId)
        .then((updated) => {
          setActive(updated);
        })
        .catch((err) => {
          setError(err instanceof Error ? err.message : "Failed to delete widget");
          void refreshDashboards(active.dashboard_id);
        });
    },
    [active, movableWidgetId, refreshDashboards],
  );

  return (
    <div className="relative flex h-full overflow-hidden">
      <aside
        aria-label="Dashboards"
        className={cn(
          "flex shrink-0 flex-col motion-safe:transition-[width,background-color,border-color] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          sidebarOpen
            ? "w-64 border-r border-border bg-card/85"
            : "pointer-events-none absolute top-0 left-0 z-20 w-12 bg-transparent",
        )}
      >
        <div className="pointer-events-auto flex h-14 items-center justify-between gap-2 px-3">
          <button
            type="button"
            onClick={onNavigateChat}
            className="group flex shrink-0 items-center gap-2.5 text-xs font-semibold tracking-tight text-foreground sm:text-sm"
          >
            <span className="flex size-7 shrink-0 items-center justify-center rounded-lg bg-primary text-primary-foreground motion-safe:transition-transform motion-safe:duration-200 group-hover:motion-safe:scale-105">
              <CircleDot
                aria-hidden="true"
                className="size-4 motion-safe:transition-transform motion-safe:duration-300 group-hover:motion-safe:rotate-45"
              />
            </span>
            <span className={cn("whitespace-nowrap", !sidebarOpen && "sr-only")}>
              World Cup <span className="font-normal text-muted-foreground">2022</span>
            </span>
          </button>
          {sidebarOpen && (
            <button
              type="button"
              onClick={() => setSidebarOpen(false)}
              aria-label="Collapse sidebar"
              className="shrink-0 rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <PanelLeftClose className="size-4" />
            </button>
          )}
        </div>

        {sidebarOpen ? (
          <nav className="w-64 flex-1 space-y-1 overflow-y-auto px-2 pb-2" aria-label="Saved dashboards">
              <button
                type="button"
                disabled={busy}
                onClick={handleNewDashboard}
                aria-label="New Dashboard"
                className="group/new flex w-full items-center gap-2 rounded-lg border border-dashed border-input px-3 py-2 text-left text-xs font-medium text-foreground hover:border-foreground hover:bg-card disabled:opacity-50 motion-safe:transition-all motion-safe:duration-150 motion-safe:active:scale-[0.98]"
              >
                <Plus className="size-3.5 shrink-0 motion-safe:transition-transform motion-safe:duration-200 group-hover/new:motion-safe:rotate-90" />
                <span>New Dashboard</span>
              </button>
              {loading ? (
                <div className="space-y-1.5 pt-1" aria-hidden="true">
                  {["w-4/5", "w-3/5", "w-11/12", "w-2/3"].map((w, idx) => (
                    <div
                      key={idx}
                      className="flex h-8 items-center rounded-lg px-3"
                    >
                      <div className={cn("h-3 animate-pulse rounded bg-secondary", w)} />
                    </div>
                  ))}
                </div>
              ) : (
                dashboards.map((d) => {
                  const selected = active?.dashboard_id === d.dashboard_id;
                  const isDeleting = deletingId === d.dashboard_id;
                  return (
                    <div
                      key={d.dashboard_id}
                      className={cn(
                        "dashboard-item-in group flex items-center gap-1 rounded-lg border pr-1 motion-safe:transition-[opacity,transform,border-color,background-color] motion-safe:duration-150",
                        isDeleting && "pointer-events-none scale-95 opacity-0",
                        selected
                          ? "border-2 border-foreground bg-card text-foreground"
                          : "border-transparent text-muted-foreground hover:bg-secondary hover:text-foreground",
                      )}
                    >
                      <button
                        type="button"
                        onClick={() => selectDashboard(d.dashboard_id)}
                        className={cn(
                          "min-w-0 flex-1 truncate px-3 py-2 text-left text-xs motion-safe:transition-transform motion-safe:duration-100 motion-safe:active:scale-[0.98]",
                          selected && "font-bold",
                        )}
                      >
                        {d.title}
                      </button>
                      <HoldToDeleteButton
                        title={d.title}
                        disabled={busy}
                        onConfirm={() => handleDeleteDashboard(d.dashboard_id)}
                      />
                    </div>
                  );
                })
              )}
          </nav>
        ) : (
          <div className="pointer-events-auto flex w-12 flex-col items-center gap-1.5">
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
              className="group/new rounded-lg p-1.5 text-muted-foreground hover:bg-secondary hover:text-foreground disabled:opacity-50 motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
            >
              <Plus className="size-4 motion-safe:transition-transform motion-safe:duration-200 group-hover/new:motion-safe:rotate-90" />
            </button>
          </div>
        )}
      </aside>

      <div
        className={cn(
          "dashboard-bg page-top-gradient flex min-w-0 flex-1 flex-col overflow-x-hidden",
          loading ? "overflow-y-hidden" : "overflow-y-auto",
        )}
      >
        <div className="h-14 shrink-0" aria-hidden="true" />

        <div className="py-3">
          <div className="mx-auto flex w-full max-w-7xl flex-wrap items-center justify-between gap-2 px-4 sm:px-8">
            {loading ? (
              <div className="h-7 w-44 animate-pulse rounded-lg bg-secondary" aria-hidden="true" />
            ) : (
              <div className="inline-grid max-w-full items-center">
                <span
                  aria-hidden="true"
                  className="invisible col-start-1 row-start-1 py-1 text-lg font-semibold tracking-tight whitespace-pre sm:text-xl"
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
                  className="col-start-1 row-start-1 w-full min-w-[8ch] border-0 bg-transparent px-0 py-1 text-lg font-semibold tracking-tight text-foreground outline-none focus:outline-none focus-visible:outline-none sm:text-xl"
                />
              </div>
            )}
            {!loading && active && <DashboardExportButton dashboard={active} />}
          </div>
        </div>

        <div className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-8">
          {error && (
            <p className="mb-4 rounded-lg border border-destructive/40 bg-destructive/5 px-3 py-2 text-sm text-destructive">
              {error}
            </p>
          )}

          <div ref={containerRef} className="relative min-h-[380px] w-full">
            {!loading && switchingSkeletonCount === null && (!active || active.widgets.length === 0) ? (
              <div
                key={active?.dashboard_id ?? "empty"}
                className="dashboard-canvas-in mx-auto mt-12 flex max-w-md flex-col items-center rounded-2xl border border-dashed border-foreground/25 bg-card px-6 py-12 text-center"
              >
                <div className="mb-3 flex size-10 items-center justify-center rounded-xl border-2 border-foreground bg-card text-foreground">
                  <LayoutDashboard className="size-5" />
                </div>
                <h2 className="text-base font-semibold text-foreground">No charts pinned yet</h2>
                <p id="dashboard-export-empty" className="mt-1.5 text-sm text-muted-foreground">
                  Ask the Data Analyst for a chart to pin before exporting.
                </p>
                <button
                  type="button"
                  onClick={onNavigateChat}
                  className="mt-4 rounded-lg bg-primary px-4 py-2 text-xs font-semibold text-primary-foreground hover:bg-primary/85 motion-safe:transition-transform motion-safe:duration-150 motion-safe:hover:scale-[1.02] motion-safe:active:scale-95"
                >
                  Go to Chat
                </button>
              </div>
            ) : (
              !loading &&
              switchingSkeletonCount === null &&
              active &&
              mounted && (
                <div
                  key={active.dashboard_id}
                  className={cn(
                    "relative transition-opacity duration-200 ease-out",
                    skeletonVisible && !skeletonFading ? "opacity-0" : "opacity-100",
                  )}
                >
                  {pageBreaks.map(({ pageNumber, y }) => (
                    <div
                      key={pageNumber}
                      aria-hidden="true"
                      style={{ top: `${y * 56 - 8}px` }}
                      className="pointer-events-none absolute -inset-x-4 z-10 flex items-center select-none sm:-inset-x-8"
                    >
                      <div className="flex-1 border-t border-dashed border-muted-foreground/25" />
                      <span className="pl-2 text-[10px] font-medium text-muted-foreground/60">
                        Page {pageNumber}
                      </span>
                    </div>
                  ))}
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
                      bounded: true,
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
                    {active.widgets.map((widget) => {
                      const isMovable = movableWidgetId === widget.widget_id;
                      return (
                        <div
                          key={widget.widget_id}
                          data-widget-id={widget.widget_id}
                          onClick={(e) => {
                            const target = e.target as HTMLElement;
                            if (target.closest("input, textarea, button, select, h3, [data-no-drag]")) {
                              return;
                            }
                            setMovableWidgetId(widget.widget_id);
                          }}
                          className={cn(
                            "min-w-0 rounded-xl motion-safe:transition-shadow motion-safe:duration-150",
                            isMovable &&
                              "dashboard-drag-handle cursor-grab ring-2 ring-foreground active:cursor-grabbing",
                          )}
                        >
                          <ChartRenderer
                            chart={widget.chart}
                            dataset={widget.dataset}
                            secondaryDataset={widget.secondary_dataset ?? undefined}
                            fillContainer
                            onRename={(newTitle) => handleRenameWidget(widget.widget_id, newTitle)}
                            onUpdateSubtitle={(newSubtitle) =>
                              handleUpdateWidgetSubtitle(widget.widget_id, newSubtitle)
                            }
                            onDelete={() => handleDeleteWidget(widget.widget_id)}
                          />
                        </div>
                      );
                    })}
                  </GridLayout>
                </div>
              )
            )}
            {skeletonVisible && (
              <div
                aria-label={loading || switchingSkeletonCount !== null ? "Loading dashboard" : undefined}
                aria-hidden={!(loading || switchingSkeletonCount !== null)}
                className={cn(
                  "pointer-events-none absolute inset-0 z-20 grid grid-cols-1 content-start gap-4 bg-background transition-opacity duration-280 ease-out lg:grid-cols-2",
                  skeletonFading ? "opacity-0" : "opacity-100",
                )}
              >
                {Array.from({ length: skeletonCount }).map((_, idx) => (
                  <ChartSkeleton
                    key={idx}
                    animate={false}
                    className="my-0 h-[360px]"
                    label="Loading chart..."
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
