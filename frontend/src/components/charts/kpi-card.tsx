"use client";

import { useState } from "react";
import type { ChartSpec, DatasetSpec, JsonScalar } from "@/lib/api";

function formatKpiValue(raw: JsonScalar | undefined, unit?: string | null): string {
  if (raw === null || raw === undefined) return "—";
  if (typeof raw === "number") {
    const formatted = Number.isInteger(raw)
      ? raw.toLocaleString()
      : raw.toLocaleString(undefined, { maximumFractionDigits: 2 });
    if (unit === "%") return `${formatted}%`;
    return formatted;
  }
  const parsed = Number(raw);
  if (Number.isFinite(parsed) && String(raw).trim() !== "") {
    const formatted = Number.isInteger(parsed)
      ? parsed.toLocaleString()
      : parsed.toLocaleString(undefined, { maximumFractionDigits: 2 });
    if (unit === "%") return `${formatted}%`;
    return formatted;
  }
  return String(raw);
}

export function getKpiContent(chart: ChartSpec, dataset: DatasetSpec) {
  const row = dataset.rows[0] ?? {};
  const valueKey =
    chart.y_key ??
    chart.value_keys?.[0] ??
    dataset.columns.find((c) => c.type === "number" || c.type === "integer")?.key ??
    dataset.columns[0]?.key ??
    "";

  const valueCol = dataset.columns.find((c) => c.key === valueKey);
  const rawValue = valueKey ? row[valueKey] : undefined;
  const formattedValue = formatKpiValue(rawValue, valueCol?.unit);

  const labelKey = chart.label_key ?? chart.category_key ?? "";
  const contextValue = labelKey && row[labelKey] != null ? String(row[labelKey]) : null;
  const unitSuffix = valueCol?.unit && valueCol.unit !== "%" ? valueCol.unit : null;

  const displayedSubtitle = chart.subtitle?.trim() || valueCol?.label || "";
  return { formattedValue, unitSuffix, contextValue, displayedSubtitle };
}

export function KpiCard({
  chart,
  dataset,
  fillContainer = false,
  onUpdateSubtitle,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  fillContainer?: boolean;
  onUpdateSubtitle?: (subtitle: string) => void;
}) {
  const { formattedValue, unitSuffix, contextValue, displayedSubtitle } = getKpiContent(chart, dataset);
  const [editingSubtitle, setEditingSubtitle] = useState(false);
  const [subtitleDraft, setSubtitleDraft] = useState(displayedSubtitle);

  const commitSubtitle = () => {
    setEditingSubtitle(false);
    const trimmed = subtitleDraft.trim();
    if (trimmed === displayedSubtitle) return;
    onUpdateSubtitle?.(trimmed);
  };

  return (
    <div
      className={
        fillContainer
          ? "flex h-full flex-col items-center justify-center gap-0.5 text-center"
          : "flex flex-col items-center justify-center gap-0.5 py-0.5 text-center"
      }
    >
      <div className="flex items-baseline justify-center gap-1.5">
        <span className="font-sans text-4xl font-semibold tracking-tight text-foreground tabular-nums sm:text-5xl">
          {formattedValue}
        </span>
        {unitSuffix && (
          <span className="text-sm font-medium text-muted-foreground">{unitSuffix}</span>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-center gap-1.5">
        {onUpdateSubtitle && editingSubtitle ? (
          <div className="inline-grid max-w-full items-center">
            <span
              aria-hidden="true"
              className="invisible col-start-1 row-start-1 text-xs font-medium whitespace-pre"
            >
              {subtitleDraft || "Add subtitle"}
            </span>
            <input
              type="text"
              value={subtitleDraft}
              onChange={(e) => setSubtitleDraft(e.target.value)}
              onMouseDown={(e) => e.stopPropagation()}
              onBlur={commitSubtitle}
              onKeyDown={(e) => {
                if (e.key === "Enter") e.currentTarget.blur();
                if (e.key === "Escape") {
                  setSubtitleDraft(displayedSubtitle);
                  setEditingSubtitle(false);
                }
              }}
              autoFocus
              aria-label="KPI subtitle"
              placeholder="Add subtitle"
              className="col-start-1 row-start-1 w-full min-w-[6ch] select-text border-0 bg-transparent p-0 text-center text-xs font-medium text-muted-foreground outline-none focus:outline-none focus-visible:outline-none"
            />
          </div>
        ) : onUpdateSubtitle ? (
          <span
            data-no-drag="true"
            onMouseDown={(e) => e.stopPropagation()}
            onClick={(e) => {
              e.stopPropagation();
              setSubtitleDraft(displayedSubtitle);
              setEditingSubtitle(true);
            }}
            title="Click to edit subtitle"
            className="cursor-text text-xs font-medium text-muted-foreground"
          >
            {displayedSubtitle || "Add subtitle"}
          </span>
        ) : (
          displayedSubtitle && (
            <span className="text-xs font-medium text-muted-foreground">{displayedSubtitle}</span>
          )
        )}

        {contextValue && (
          <span className="inline-flex items-center rounded-full bg-accent px-2 py-0.5 text-xs font-medium text-primary">
            {contextValue}
          </span>
        )}
      </div>
    </div>
  );
}
