"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Check, LayoutDashboard, Maximize2, Plus, Trash2, X } from "lucide-react";
import {
  addDashboardWidget,
  createDashboard,
  listDashboards,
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
}: {
  label?: string;
  animate?: boolean;
  className?: string;
}) {
  const barWidths = ["84%", "68%", "56%", "42%", "28%"];
  return (
    <div
      className={cn(
        "rounded-xl border border-border bg-card p-5 shadow-xs",
        animate && "chart-card-in",
        className ?? "my-2",
      )}
      role="status"
      aria-label={label}
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="h-4 w-44 animate-pulse rounded-md bg-secondary" />
      </div>

      <div className="relative flex h-56 flex-col justify-between border-b border-l border-border/80 py-3 pr-4 pl-3">
        {barWidths.map((width, idx) => (
          <div key={idx} className="flex items-center gap-3">
            <div className="h-2.5 w-14 shrink-0 animate-pulse rounded-sm bg-secondary/80" />
            <div
              className="chart-skeleton-bar h-5 rounded-r-md bg-primary/15"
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
  const [dashboards, setDashboards] = useState<DashboardSummary[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [savedTitle, setSavedTitle] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onPointerDown = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpen(false);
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
      setLoadingList(true);
      listDashboards()
        .then(setDashboards)
        .catch((err) => setError(err instanceof Error ? err.message : "Failed to load dashboards"))
        .finally(() => setLoadingList(false));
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
      setSavedTitle(title);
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
      setSavedTitle(created.title);
      setOpen(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create dashboard");
    } finally {
      setSavingId(null);
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={handleToggle}
        title={savedTitle ? `Added to ${savedTitle}` : "Add to Dashboard"}
        aria-expanded={open}
        className="inline-flex items-center gap-1 rounded-lg border border-border bg-card px-2 py-1 text-xs font-medium text-muted-foreground hover:border-primary/50 hover:text-primary motion-safe:transition-all motion-safe:duration-150"
      >
        {savedTitle ? (
          <>
            <Check className="size-3.5 text-primary" />
            <span className="hidden text-primary sm:inline">Added</span>
          </>
        ) : (
          <>
            <LayoutDashboard className="size-3.5" />
            <span className="hidden sm:inline">Add to Dashboard</span>
          </>
        )}
      </button>

      {open && (
        <div
          role="menu"
          className="chart-modal-in absolute right-0 z-30 mt-1.5 w-60 rounded-xl border border-border bg-card p-1.5 shadow-lg"
        >
          <div className="px-2 py-1 text-xs font-medium text-muted-foreground">
            Choose dashboard
          </div>
          {error && (
            <p className="px-2 py-1 text-xs text-destructive">{error}</p>
          )}
          {loadingList ? (
            <div className="px-2 py-2 text-xs text-muted-foreground">Loading...</div>
          ) : (
            <div className="max-h-48 space-y-0.5 overflow-y-auto">
              {dashboards.map((d) => (
                <button
                  key={d.dashboard_id}
                  type="button"
                  disabled={savingId !== null}
                  onClick={() => handlePinTo(d.dashboard_id, d.title)}
                  className="flex w-full items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-left text-xs text-foreground hover:bg-accent hover:text-primary disabled:opacity-50"
                >
                  <span className="truncate font-medium">{d.title}</span>
                  {savingId === d.dashboard_id && (
                    <span className="shrink-0 text-[11px] text-muted-foreground">...</span>
                  )}
                </button>
              ))}
            </div>
          )}
          <div className="mt-1 border-t border-border/70 pt-1">
            <button
              type="button"
              disabled={savingId !== null}
              onClick={handleCreateAndPin}
              className="flex w-full items-center gap-1.5 rounded-lg px-2 py-1.5 text-left text-xs font-medium text-primary hover:bg-accent disabled:opacity-50"
            >
              <Plus className="size-3.5" />
              <span>{savingId === "__new__" ? "Creating..." : "New Dashboard"}</span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function ChartCard({
  chart,
  dataset,
  secondaryDataset,
  isDashboard = false,
  onRename,
  onDelete,
  children,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
  isDashboard?: boolean;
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
          ? "mb-0.5 grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-1"
          : "mb-2.5 grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-center gap-2"
      }
    >
      <div
        aria-hidden="true"
        className={
          isDashboard && !editingTitle
            ? "dashboard-drag-handle h-full cursor-grab select-none active:cursor-grabbing"
            : undefined
        }
      />
      {isDashboard && onRename ? (
        <div
          className={
            editingTitle
              ? "min-w-0 max-w-full text-center"
              : "dashboard-drag-handle min-w-0 max-w-full cursor-grab select-none text-center active:cursor-grabbing"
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
                className="col-start-1 row-start-1 w-full min-w-[8ch] select-text border-0 bg-transparent p-0 text-center text-[15px] font-semibold leading-snug text-foreground outline-none focus:outline-none focus-visible:outline-none"
              />
            </div>
          ) : (
            <h3
              onClick={() => {
                setTitleDraft(chart.title);
                setEditingTitle(true);
              }}
              title="Click to rename"
              className="inline-block max-w-full cursor-text truncate text-center text-[15px] font-semibold leading-snug text-foreground"
            >
              {chart.title}
            </h3>
          )}
        </div>
      ) : (
        <div className="min-w-0 max-w-full text-center">
          <h3 className="truncate text-[15px] font-semibold leading-snug text-foreground">
            {chart.title}
          </h3>
        </div>
      )}
      <div className="flex shrink-0 items-center justify-self-end gap-1.5">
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
            className="rounded-lg border border-border bg-card p-1.5 text-muted-foreground opacity-0 group-hover/chart-card:opacity-100 focus-visible:opacity-100 hover:border-primary/50 hover:text-primary motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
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
            className="rounded-lg border border-border bg-card p-1.5 text-muted-foreground opacity-0 group-hover/chart-card:opacity-100 focus-visible:opacity-100 hover:border-destructive/40 hover:text-destructive motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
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
                "group/chart-card flex h-full flex-col rounded-xl border border-border bg-card shadow-xs",
                chart.type === "kpi_card" ? "px-3 py-2.5" : "p-3.5",
              )
            : cn(
                "group/chart-card chart-card-in my-2 rounded-xl border border-border bg-card shadow-xs",
                chart.type === "kpi_card" ? "px-3.5 py-2.5" : "p-4",
              )
        }
      >
        {header}
        {chart.cohort_label && (
          <p className="mb-2 text-center text-xs text-muted-foreground">
            Cohort: {chart.cohort_label} · n = {chart.cohort_size}
          </p>
        )}
        <div
          className={
            isDashboard
              ? chart.type === "table"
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
                  {chart.cohort_label && <p className="text-xs text-muted-foreground">
                    Cohort: {chart.cohort_label} · n = {chart.cohort_size}
                  </p>}
                </div>
                <button
                  type="button"
                  onClick={closeModal}
                  aria-label="Close expanded visualization"
                  className="rounded-lg border border-border bg-secondary/50 p-1.5 text-muted-foreground hover:border-primary/50 hover:text-primary transition-colors"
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
