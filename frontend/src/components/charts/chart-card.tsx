"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, LayoutDashboard, Maximize2, Plus, Trash2, X } from "lucide-react";
import { useIsomorphicLayoutEffect } from "@/components/useIsomorphicLayoutEffect";
import {
  addDashboardWidget,
  createDashboard,
  getCachedDashboards,
  listDashboards,
  subscribeDashboardsCache,
  type ChartSpec,
  type DashboardSummary,
  type DatasetSpec,
} from "@/lib/api";
import { cn } from "@/lib/utils";
import { DataTable } from "./data-table";

export function ChartSkeleton({
  label = "Preparing chart...",
  animate = true,
  className,
  plotClassName = "h-56",
}: {
  label?: string;
  animate?: boolean;
  className?: string;
  plotClassName?: string;
}) {
  const barWidths = ["84%", "68%", "56%", "42%", "28%"];
  return (
    <div
      className={cn(
        "rounded-xl border border-border bg-card p-5",
        animate && "chart-card-in",
        className ?? "my-2",
      )}
      role="status"
      aria-label={label}
    >
      <div className="mb-3 flex items-center justify-between gap-3">
        <div className="h-5 w-44 animate-pulse rounded-md bg-secondary" />
      </div>

      <div
        className={cn(
          "relative flex flex-col justify-between border-b border-l border-border py-3 pr-4 pl-3",
          plotClassName,
        )}
      >
        {barWidths.map((width, idx) => (
          <div key={idx} className="flex items-center gap-3">
            <div className="h-2.5 w-14 shrink-0 animate-pulse rounded-sm bg-secondary" />
            <div
              className="chart-skeleton-bar h-5 rounded-r-md bg-foreground/12"
              style={{ width, animationDelay: `${idx * 120}ms` }}
            />
          </div>
        ))}
      </div>
    </div>
  );
}

function AddToDashboardPicker({
  chart,
  dataset,
  secondaryDataset,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
}) {
  const [open, setOpen] = useState(false);
  const [dashboards, setDashboards] = useState<DashboardSummary[]>(() => getCachedDashboards() ?? []);
  const [loadingList, setLoadingList] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [savedDashboard, setSavedDashboard] = useState<{ id: string; title: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [collapsedWidth, setCollapsedWidth] = useState<number | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const sizerRef = useRef<HTMLSpanElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const panelId = useId();

  useEffect(() => {
    const unsubscribe = subscribeDashboardsCache(setDashboards);
    if (getCachedDashboards() === null) {
      // Start fetching before the picker opens.
      listDashboards().catch(() => {});
    }
    return unsubscribe;
  }, []);

  useIsomorphicLayoutEffect(() => {
    const el = sizerRef.current;
    if (!el) return;
    const measure = () => setCollapsedWidth(Math.ceil(el.getBoundingClientRect().width));
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [savedDashboard]);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };
    document.addEventListener("mousedown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("mousedown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open]);

  const handleToggle = () => {
    const next = !open;
    setOpen(next);
    if (next) {
      setError(null);
      const cached = getCachedDashboards();
      if (cached !== null) {
        setDashboards(cached);
        setLoadingList(false);
        // Revalidate silently in the background without swapping the list to "Loading..." mid-animation.
        listDashboards({ force: true }).catch(() => {});
      } else {
        setLoadingList(true);
        listDashboards()
          .then(setDashboards)
          .catch((err) => setError(err instanceof Error ? err.message : "Failed to load dashboards"))
          .finally(() => setLoadingList(false));
      }
    }
  };

  const handlePinTo = async (dashboardId: string, title: string) => {
    setSavingId(dashboardId);
    setError(null);
    try {
      await addDashboardWidget(dashboardId, {
        chart,
        dataset,
        secondary_dataset: secondaryDataset ?? null,
      });
      setSavedDashboard({ id: dashboardId, title });
      setOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to add widget");
    } finally {
      setSavingId(null);
    }
  };

  const handleCreateAndPin = async () => {
    setSavingId("__new__");
    setError(null);
    try {
      const created = await createDashboard("Untitled Dashboard");
      await addDashboardWidget(created.dashboard_id, {
        chart,
        dataset,
        secondary_dataset: secondaryDataset ?? null,
      });
      setSavedDashboard({ id: created.dashboard_id, title: created.title });
      setOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create dashboard");
    } finally {
      setSavingId(null);
    }
  };

  const triggerLabel = savedDashboard ? "Added" : "Add to Dashboard";

  return (
    <div ref={containerRef} className="relative h-7 shrink-0">
      {/* Reserve exact collapsed pill dimensions so expanding never shifts the card header. */}
      <span
        ref={sizerRef}
        aria-hidden="true"
        className={cn(
          "invisible inline-flex h-7 items-center gap-1.5 rounded-lg border px-2.5 text-xs whitespace-nowrap",
          savedDashboard ? "font-bold" : "font-medium",
        )}
      >
        <LayoutDashboard className="size-3.5 shrink-0" />
        <span className="hidden sm:inline">{triggerLabel}</span>
      </span>

      <div
        style={{
          width: open ? "15rem" : collapsedWidth ? `${collapsedWidth}px` : undefined,
        }}
        className={cn(
          "absolute top-0 right-0 z-30 flex flex-col items-end overflow-hidden border motion-safe:transition-[width,border-radius,border-color,background-color,box-shadow] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          open
            ? "rounded-xl border-foreground bg-card text-foreground ring-1 ring-foreground shadow-[0_10px_24px_-6px_rgba(10,10,10,0.14)]"
            : savedDashboard
              ? "rounded-lg border-foreground bg-foreground text-background ring-1 ring-foreground"
              : "rounded-lg border-border bg-card text-muted-foreground hover:border-foreground hover:text-foreground hover:ring-1 hover:ring-foreground",
        )}
      >
        <div
          className={cn(
            "flex w-full items-center justify-between gap-2",
            open ? "h-9 pr-2 pl-3" : "h-[26px] px-2.5",
          )}
        >
          <button
            ref={triggerRef}
            type="button"
            onClick={handleToggle}
            title={savedDashboard ? `Added to ${savedDashboard.title}` : "Add to Dashboard"}
            aria-expanded={open}
            aria-controls={panelId}
            className={cn(
              "flex h-full min-w-0 flex-1 items-center gap-1.5 text-xs whitespace-nowrap outline-none",
              open
                ? "font-medium text-foreground"
                : savedDashboard
                  ? "font-bold text-background"
                  : "font-medium",
            )}
          >
            {savedDashboard && !open ? (
              <>
                <Check className="size-3.5 shrink-0 text-background" />
                <span className="hidden truncate sm:inline">Added</span>
              </>
            ) : (
              <>
                <LayoutDashboard className="size-3.5 shrink-0" />
                <span className={cn("truncate", !open && "hidden sm:inline")}>
                  Add to Dashboard
                </span>
              </>
            )}
          </button>

          {open && (
            <button
              type="button"
              onClick={() => {
                setOpen(false);
                triggerRef.current?.focus();
              }}
              aria-label="Close dashboard picker"
              className="flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground hover:bg-secondary hover:text-foreground"
            >
              <X className="size-3.5" />
            </button>
          )}
        </div>

        {/* Keep the panel at full expanded width so items never reflow or re-truncate while width animates. */}
        <div
          id={panelId}
          aria-hidden={!open}
          className={cn(
            "grid w-60 motion-safe:transition-[grid-template-rows,opacity] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
            open ? "grid-rows-[1fr] opacity-100" : "pointer-events-none grid-rows-[0fr] opacity-0",
          )}
        >
          <div className="min-h-0 overflow-hidden">
            <div className="border-t border-border">
              {/* Keep the footer in place while the first dashboard list loads. */}
              <div className="h-28 space-y-0.5 overflow-y-auto overscroll-contain p-1.5">
                {error && <p role="alert" className="px-1.5 py-1.5 text-xs text-destructive">{error}</p>}
                {loadingList ? (
                  <p className="px-1.5 py-1.5 text-xs text-muted-foreground">Loading...</p>
                ) : (
                  dashboards.map((d) => {
                    const isPinned = savedDashboard?.id === d.dashboard_id;
                    return (
                      <button
                        key={d.dashboard_id}
                        type="button"
                        tabIndex={open ? 0 : -1}
                        disabled={savingId !== null}
                        onClick={() => handlePinTo(d.dashboard_id, d.title)}
                        className={cn(
                          "flex w-full items-center justify-between gap-2 rounded-[calc(var(--radius-xl)-7px)] px-1.5 py-1.5 text-left text-xs text-foreground hover:bg-secondary disabled:opacity-50",
                          isPinned && "bg-secondary font-semibold",
                        )}
                      >
                        <span className="truncate">{d.title}</span>
                        {savingId === d.dashboard_id ? (
                          <span className="shrink-0 text-[11px] text-muted-foreground">...</span>
                        ) : isPinned ? (
                          <Check className="size-3.5 shrink-0 text-foreground" />
                        ) : null}
                      </button>
                    );
                  })
                )}
              </div>
              <div className="border-t border-border p-1.5">
                <button
                  type="button"
                  tabIndex={open ? 0 : -1}
                  disabled={savingId !== null}
                  onClick={handleCreateAndPin}
                  className="flex w-full items-center gap-1.5 rounded-[calc(var(--radius-xl)-7px)] px-1.5 py-1.5 text-left text-xs font-semibold text-foreground hover:bg-secondary disabled:opacity-50"
                >
                  <Plus className="size-3.5 shrink-0" />
                  <span>{savingId === "__new__" ? "Creating..." : "New Dashboard"}</span>
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

export function ChartCard({
  chart,
  dataset,
  secondaryDataset,
  isDashboard = false,
  headerAction,
  onRename,
  onDelete,
  children,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
  isDashboard?: boolean;
  headerAction?: ReactNode;
  onRename?: (title: string) => void;
  onDelete?: () => void;
  children: (expanded: boolean) => ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const [closing, setClosing] = useState(false);
  const closeTimerRef = useRef<number | null>(null);
  const [editingTitle, setEditingTitle] = useState(false);
  const [titleDraft, setTitleDraft] = useState(chart.title);

  useEffect(() => {
    return () => {
      if (closeTimerRef.current !== null) {
        window.clearTimeout(closeTimerRef.current);
      }
    };
  }, []);

  const openModal = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
    setClosing(false);
    setExpanded(true);
  };

  const closeModal = () => {
    if (closing) return;
    setClosing(true);
    closeTimerRef.current = window.setTimeout(() => {
      closeTimerRef.current = null;
      setExpanded(false);
      setClosing(false);
    }, 100);
  };

  const commitTitle = () => {
    setEditingTitle(false);
    const trimmed = titleDraft.trim();
    if (!trimmed || trimmed === chart.title) {
      setTitleDraft(chart.title);
      return;
    }
    onRename?.(trimmed);
  };

  const header = (
    <div
      className={
        chart.type === "kpi_card"
          ? "mb-1 flex items-center justify-between gap-2"
          : "mb-3 flex items-center justify-between gap-2"
      }
    >
      {isDashboard && onRename ? (
        <div
          className={
            editingTitle
              ? "min-w-0 flex-1"
              : "dashboard-drag-handle min-w-0 flex-1 cursor-grab select-none active:cursor-grabbing"
          }
        >
          {editingTitle ? (
            <div className="inline-grid max-w-full items-center">
              <span
                aria-hidden="true"
                className="invisible col-start-1 row-start-1 text-[15px] font-semibold leading-snug whitespace-pre"
              >
                {titleDraft || "Widget title"}
              </span>
              <input
                type="text"
                value={titleDraft}
                onChange={(e) => setTitleDraft(e.target.value)}
                onMouseDown={(e) => e.stopPropagation()}
                onBlur={commitTitle}
                onKeyDown={(e) => {
                  if (e.key === "Enter") e.currentTarget.blur();
                  if (e.key === "Escape") {
                    setTitleDraft(chart.title);
                    setEditingTitle(false);
                  }
                }}
                autoFocus
                aria-label="Widget title"
                className="col-start-1 row-start-1 w-full min-w-[8ch] select-text border-0 bg-transparent p-0 text-[15px] font-semibold leading-snug text-foreground outline-none focus:outline-none focus-visible:outline-none"
              />
            </div>
          ) : (
            <h3
              onClick={() => {
                setTitleDraft(chart.title);
                setEditingTitle(true);
              }}
              title="Click to rename"
              className="inline-block max-w-full cursor-text truncate text-[15px] font-semibold leading-snug text-foreground"
            >
              {chart.title}
            </h3>
          )}
        </div>
      ) : (
        <div className="min-w-0 flex-1">
          <h3 className="truncate text-[15px] font-semibold leading-snug text-foreground">
            {chart.title}
          </h3>
        </div>
      )}
      <div className="flex shrink-0 items-center gap-1.5">
        {headerAction}
        {!isDashboard && (
          <AddToDashboardPicker
            chart={chart}
            dataset={dataset}
            secondaryDataset={secondaryDataset}
          />
        )}
        {chart.type !== "table" && chart.type !== "kpi_card" && !expanded && (
          <button
            type="button"
            onClick={openModal}
            aria-label="Expand visualization"
            className="rounded-lg border border-border bg-card p-1.5 text-muted-foreground opacity-0 group-hover/chart-card:opacity-100 focus-visible:opacity-100 hover:border-foreground hover:text-foreground hover:ring-1 hover:ring-foreground motion-safe:transition-all motion-safe:duration-150"
          >
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
        )}
        {isDashboard && onDelete && !expanded && (
          <button
            type="button"
            onClick={(e) => {
              e.stopPropagation();
              onDelete();
            }}
            onMouseDown={(e) => e.stopPropagation()}
            aria-label="Delete widget"
            title="Delete widget"
            className="rounded-lg border border-border bg-card p-1.5 text-muted-foreground opacity-0 group-hover/chart-card:opacity-100 focus-visible:opacity-100 hover:border-destructive/40 hover:text-destructive motion-safe:transition-all motion-safe:duration-150"
          >
            <Trash2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );

  const body =
    chart.type === "table" ? (
      <DataTable dataset={dataset} />
    ) : (
      children(false)
    );

  return (
    <>
      <div
        className={
          isDashboard
            ? cn(
                "group/chart-card flex h-full flex-col rounded-xl border border-border bg-card shadow-[0_2px_8px_rgba(10,10,10,0.05),0_1px_2px_rgba(10,10,10,0.04)]",
                chart.type === "kpi_card" ? "px-3.5 py-3" : "p-4",
              )
            : cn(
                "group/chart-card chart-card-in my-2 rounded-xl border border-border bg-card shadow-[0_2px_8px_rgba(10,10,10,0.05),0_1px_2px_rgba(10,10,10,0.04)]",
                chart.type === "kpi_card" ? "px-4 py-3" : "p-5",
              )
        }
      >
        {header}
        <div
          className={
            isDashboard
              ? chart.type === "table" || chart.type === "sequence_map" || chart.type === "shot_map"
                ? "min-h-0 flex-1 overflow-auto"
                : "min-h-0 flex-1 overflow-hidden"
              : undefined
          }
        >
          {body}
        </div>
      </div>

      {expanded &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            className={cn(
              "fixed inset-0 z-50 flex items-center justify-center bg-foreground/35 p-4 backdrop-blur-xs",
              closing ? "chart-backdrop-out pointer-events-none" : "chart-backdrop-in",
            )}
            role="dialog"
            aria-modal="true"
            aria-label={chart.title}
            onClick={closeModal}
          >
            <div
              className={cn(
                "flex max-h-[90vh] w-full max-w-5xl flex-col rounded-2xl border border-border bg-card p-6 shadow-xl",
                closing ? "chart-modal-out" : "chart-modal-in",
              )}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="mb-3 flex items-start justify-between gap-4">
                <div>
                  <h3 className="text-lg font-semibold text-foreground">{chart.title}</h3>
                </div>
                <button
                  type="button"
                  onClick={closeModal}
                  aria-label="Close expanded visualization"
                  className="rounded-lg border border-border bg-secondary p-1.5 text-foreground hover:border-foreground hover:ring-1 hover:ring-foreground transition-all"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
              <div className="min-h-[420px] flex-1 overflow-auto">
                {chart.type === "table" ? <DataTable dataset={dataset} /> : children(true)}
              </div>
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
