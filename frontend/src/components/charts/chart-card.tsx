"use client";

import { useState, type ReactNode } from "react";
import { Maximize2, X } from "lucide-react";
import type { ChartSpec, DatasetSpec } from "@/lib/api";
import { DataTable } from "./data-table";

export function ChartSkeleton({ label = "Preparing chart..." }: { label?: string }) {
  const barWidths = ["84%", "68%", "56%", "42%", "28%"];
  return (
    <div
      className="chart-card-in my-2 rounded-xl border border-border bg-card p-5 shadow-xs"
      role="status"
      aria-label={label}
    >
      <div className="mb-4 flex items-center justify-between gap-3">
        <div className="h-4 w-44 rounded-md bg-secondary" />
        <div className="flex items-center gap-1.5">
          <div className="h-7 w-24 rounded-lg border border-border bg-secondary/50" />
          <div className="size-7 rounded-lg border border-border bg-secondary/40" />
        </div>
      </div>

      <div className="relative flex h-56 flex-col justify-between border-b border-l border-border/80 py-3 pr-4 pl-3">
        {barWidths.map((width, idx) => (
          <div key={idx} className="flex items-center gap-3">
            <div className="h-2.5 w-14 shrink-0 rounded-sm bg-secondary/80" />
            <div
              className="chart-skeleton-bar h-5 rounded-r-md bg-primary/15"
              style={{ width, animationDelay: `${idx * 120}ms` }}
            />
          </div>
        ))}
      </div>

      <div className="mt-3 flex items-center justify-between border-t border-border/60 pt-2.5 text-xs text-muted-foreground">
        <span>{label}</span>
      </div>
    </div>
  );
}

export function ChartCard({
  chart,
  dataset,
  children,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  children: (expanded: boolean) => ReactNode;
}) {
  const [showTable, setShowTable] = useState(chart.type === "table");
  const [expanded, setExpanded] = useState(false);

  const header = (
    <div className="mb-3 flex items-start justify-between gap-3">
      <div className="min-w-0">
        <h3 className="text-[15px] font-semibold leading-snug text-foreground">
          {chart.title}
        </h3>
      </div>
      <div className="flex shrink-0 items-center gap-1.5">
        {chart.type !== "table" && (
          <div className="inline-flex rounded-lg border border-border bg-secondary/70 p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setShowTable(false)}
              className={`rounded-md px-2.5 py-1 transition-colors ${
                !showTable
                  ? "bg-card text-foreground font-medium shadow-2xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Chart
            </button>
            <button
              type="button"
              onClick={() => setShowTable(true)}
              className={`rounded-md px-2.5 py-1 transition-colors ${
                showTable
                  ? "bg-card text-foreground font-medium shadow-2xs"
                  : "text-muted-foreground hover:text-foreground"
              }`}
            >
              Table
            </button>
          </div>
        )}
        {chart.type !== "table" && !expanded && (
          <button
            type="button"
            onClick={() => setExpanded(true)}
            aria-label="Expand visualization"
            className="rounded-lg border border-border bg-card p-1.5 text-muted-foreground hover:border-primary/50 hover:text-primary motion-safe:transition-all motion-safe:duration-150 motion-safe:hover:scale-105 motion-safe:active:scale-95"
          >
            <Maximize2 className="h-3.5 w-3.5" />
          </button>
        )}
      </div>
    </div>
  );

  const body =
    showTable || chart.type === "table" ? (
      <DataTable dataset={dataset} />
    ) : (
      children(false)
    );

  return (
    <>
      <div className="chart-card-in my-2 rounded-xl border border-border bg-card p-5 shadow-xs">
        {header}
        {body}
      </div>

      {expanded && (
        <div
          className="chart-backdrop-in fixed inset-0 z-50 flex items-center justify-center bg-foreground/35 p-4 backdrop-blur-xs"
          role="dialog"
          aria-modal="true"
          aria-label={chart.title}
        >
          <div className="chart-modal-in flex max-h-[90vh] w-full max-w-5xl flex-col rounded-2xl border border-border bg-card p-6 shadow-xl">
            <div className="mb-3 flex items-start justify-between gap-4">
              <div>
                <h3 className="text-lg font-semibold text-foreground">{chart.title}</h3>
              </div>
              <button
                type="button"
                onClick={() => setExpanded(false)}
                aria-label="Close expanded visualization"
                className="rounded-lg border border-border bg-secondary/50 p-1.5 text-muted-foreground hover:border-primary/50 hover:text-primary transition-colors"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="min-h-[420px] flex-1 overflow-auto">
              {showTable ? <DataTable dataset={dataset} /> : children(true)}
            </div>
          </div>
        </div>
      )}
    </>
  );
}
