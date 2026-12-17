import type { ComparisonDeltaMetric } from "@/lib/api";
import { cn } from "@/lib/utils";

function formatMetricValue(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return "—";
  const formatted = value.toFixed(2);
  return unit === "%" ? `${formatted}%` : formatted;
}

function PlayerMetricRow({
  name,
  value,
  unit,
  barWidth,
  isLeader,
  variant,
}: {
  name: string;
  value: number | null;
  unit: string;
  barWidth: number;
  isLeader: boolean;
  variant: "A" | "B";
}) {
  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <span
            aria-hidden="true"
            className={cn(
              "size-2 shrink-0 rounded-full",
              variant === "A"
                ? "bg-foreground"
                : "border-2 border-foreground bg-card",
            )}
          />
          <span
            title={name}
            className={cn(
              "truncate text-xs",
              isLeader
                ? "font-bold text-foreground"
                : "font-normal text-muted-foreground",
            )}
          >
            {name}
          </span>
        </div>

        <span
          className={cn(
            "shrink-0 text-sm tracking-tight tabular-nums",
            isLeader
              ? "font-bold text-foreground"
              : "font-normal text-muted-foreground",
          )}
        >
          {formatMetricValue(value, unit)}
        </span>
      </div>

      <div
        aria-hidden="true"
        className="h-1.5 w-full overflow-hidden rounded-full bg-secondary"
      >
        {barWidth > 0 && (
          <div
            className={cn(
              "h-full rounded-full transition-[width] duration-300 ease-out",
              variant === "A"
                ? isLeader
                  ? "bg-foreground"
                  : "bg-neutral-400"
                : isLeader
                  ? "bg-neutral-600 ring-1 ring-foreground ring-inset"
                  : "bg-neutral-300",
            )}
            style={{ width: `${barWidth}%` }}
          />
        )}
      </div>
    </div>
  );
}

function MetricCard({
  metric,
  nameA,
  nameB,
}: {
  metric: ComparisonDeltaMetric;
  nameA: string;
  nameB: string;
}) {
  const magnitude =
    metric.delta === null ? null : Math.abs(metric.delta).toFixed(2);
  const direction =
    magnitude === null || Number(magnitude) === 0 || metric.delta === null
      ? 0
      : Math.sign(metric.delta);

  const deltaLabel =
    magnitude === null
      ? "—"
      : direction === 0
        ? "0.00"
        : `${direction > 0 ? "+" : "−"}${magnitude}${metric.unit === "%" ? "%" : ""}`;

  const deltaBadgeClass =
    direction > 0
      ? "bg-foreground text-background font-bold"
      : direction < 0
        ? "border-[1.5px] border-foreground bg-card text-foreground font-bold"
        : "bg-secondary text-muted-foreground font-medium";

  const valA = metric.value_a ?? 0;
  const valB = metric.value_b ?? 0;
  const maxVal = Math.max(valA, valB, 0);
  const widthA =
    metric.value_a !== null && maxVal > 0
      ? Math.max(4, Math.min(100, (100 * valA) / maxVal))
      : 0;
  const widthB =
    metric.value_b !== null && maxVal > 0
      ? Math.max(4, Math.min(100, (100 * valB) / maxVal))
      : 0;

  return (
    <article className="flex flex-col justify-between gap-3.5 rounded-xl border border-border bg-card p-4">
      <div className="flex items-start justify-between gap-2">
        <h3 className="text-[13px] font-semibold leading-snug text-foreground">
          {metric.label}
        </h3>

        <span
          className={cn(
            "inline-flex shrink-0 items-center rounded-md px-1.5 py-0.5 text-[11px] font-semibold tabular-nums",
            deltaBadgeClass,
          )}
        >
          <span className="sr-only">Difference, A minus B </span>
          {deltaLabel}
        </span>
      </div>

      <div className="space-y-2.5">
        <PlayerMetricRow
          name={nameA}
          value={metric.value_a}
          unit={metric.unit}
          barWidth={widthA}
          isLeader={direction > 0}
          variant="A"
        />
        <PlayerMetricRow
          name={nameB}
          value={metric.value_b}
          unit={metric.unit}
          barWidth={widthB}
          isLeader={direction < 0}
          variant="B"
        />
      </div>
    </article>
  );
}

export function DeltaKpiGrid({
  metrics,
  nameA,
  nameB,
}: {
  metrics: ComparisonDeltaMetric[];
  nameA: string;
  nameB: string;
}) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {metrics.map((metric) => (
        <MetricCard
          key={metric.key}
          metric={metric}
          nameA={nameA}
          nameB={nameB}
        />
      ))}
    </div>
  );
}

export function DeltaKpiGridSkeleton({ count = 8 }: { count?: number }) {
  return (
    <div
      className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4"
      role="status"
      aria-label="Loading comparison metrics"
    >
      {Array.from({ length: count }).map((_, idx) => (
        <div
          key={idx}
          className="space-y-3.5 rounded-xl border border-border bg-card p-4"
        >
          <div className="flex items-center justify-between gap-2">
            <div className="h-4 w-28 animate-pulse rounded bg-secondary" />
            <div className="h-5 w-12 animate-pulse rounded-md bg-secondary" />
          </div>
          <div className="space-y-2.5">
            <div className="space-y-1">
              <div className="h-3.5 w-full animate-pulse rounded bg-secondary/70" />
              <div className="h-1 w-full animate-pulse rounded-full bg-secondary" />
            </div>
            <div className="space-y-1">
              <div className="h-3.5 w-full animate-pulse rounded bg-secondary/70" />
              <div className="h-1 w-3/4 animate-pulse rounded-full bg-secondary" />
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
