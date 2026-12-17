import type { ComparisonDeltaMetric, ComparisonEntity } from "@/lib/api";
import { cn } from "@/lib/utils";

// Match SERIES_COLORS[0..1] in echarts-options.ts so KPI cards and charts share one identity per player.
const PLAYER_COLORS = {
  A: {
    dot: "bg-[#0f766e]",
    barLead: "bg-[#0f766e]",
    barTrail: "bg-[#0f766e]/30",
    badge: "bg-[#0f766e] text-white",
  },
  B: {
    dot: "bg-[#e11d48]",
    barLead: "bg-[#e11d48]",
    barTrail: "bg-[#e11d48]/30",
    badge: "bg-[#e11d48] text-white",
  },
} as const;

const SCORING_METRICS = ["xg", "npxg", "goals", "shots"];
const SCORING_GRID = "grid gap-3 sm:grid-cols-2 xl:grid-cols-4";
const OTHER_METRICS_GRID = "grid gap-3 sm:grid-cols-2 lg:grid-cols-3";
const METRIC_DECIMALS = 2;

const SHORT_NAMES = new Map([
  ["Lionel Andrés Messi Cuccittini", "Messi"],
  ["Kylian Mbappé Lottin", "Mbappé"],
]);

function compactName(entity: ComparisonEntity): string {
  return SHORT_NAMES.get(entity.entity_name) ?? (entity.nickname?.trim() || entity.entity_name);
}

function formatMetricValue(value: number | null, unit: string): string {
  if (value === null || !Number.isFinite(value)) return "—";
  const formatted = value.toFixed(METRIC_DECIMALS);
  return unit === "%" ? `${formatted}%` : formatted;
}

function roundMetricValue(value: number | null): number | null {
  if (value === null || !Number.isFinite(value)) return null;
  return Number(value.toFixed(METRIC_DECIMALS));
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
  const palette = PLAYER_COLORS[variant];

  return (
    <div className="space-y-1">
      <div className="flex items-baseline justify-between gap-2">
        <div className="flex min-w-0 items-center gap-1.5">
          <span
            aria-hidden="true"
            className={cn("size-2 shrink-0 rounded-full", palette.dot)}
          />
          <span
            title={name}
            className={cn(
              "truncate text-xs",
              isLeader ? "text-foreground" : "text-muted-foreground",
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
        className="h-1.5 w-full overflow-hidden rounded-full bg-neutral-200"
      >
        {barWidth > 0 && (
          <div
            className={cn(
              "h-full rounded-full transition-[width] duration-300 ease-out",
              isLeader ? palette.barLead : palette.barTrail,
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
  // Use the same precision for the rows, badge, and bars so visible ties look equal.
  const valueA = roundMetricValue(metric.value_a);
  const valueB = roundMetricValue(metric.value_b);
  const delta = valueA === null || valueB === null ? null : valueA - valueB;
  const leader = delta === null || delta === 0 ? null : delta > 0 ? "A" : "B";
  const maxValue = Math.max(valueA ?? 0, valueB ?? 0);

  return (
    <article className="flex flex-col justify-between gap-3.5 rounded-xl border border-border bg-card p-4 shadow-[0_2px_8px_rgba(10,10,10,0.05),0_1px_2px_rgba(10,10,10,0.04)]">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <h3 className="text-[13px] font-semibold leading-snug text-foreground">
          {metric.label}
        </h3>

        <span
          className={cn(
            "inline-flex max-w-full flex-wrap items-center gap-x-1 rounded-md px-1.5 py-0.5 text-[11px] font-bold tabular-nums",
            leader ? PLAYER_COLORS[leader].badge : "bg-secondary text-muted-foreground",
          )}
        >
          {leader && delta !== null ? (
            <>
              <span className="min-w-0 wrap-anywhere">{leader === "A" ? nameA : nameB}</span>
              <span>
                <span className="sr-only"> leads by </span>
                <span aria-hidden="true">+</span>
                {formatMetricValue(Math.abs(delta), metric.unit)}
              </span>
            </>
          ) : (
            delta === null ? <span aria-label="Difference unavailable">—</span> : "Tied"
          )}
        </span>
      </div>

      <div className="space-y-2.5">
        <PlayerMetricRow
          name={nameA}
          value={valueA}
          unit={metric.unit}
          barWidth={maxValue > 0 ? (100 * (valueA ?? 0)) / maxValue : 0}
          isLeader={leader === "A"}
          variant="A"
        />
        <PlayerMetricRow
          name={nameB}
          value={valueB}
          unit={metric.unit}
          barWidth={maxValue > 0 ? (100 * (valueB ?? 0)) / maxValue : 0}
          isLeader={leader === "B"}
          variant="B"
        />
      </div>
    </article>
  );
}

export function DeltaKpiLegend({
  nameA,
  nameB,
}: {
  nameA: string;
  nameB: string;
}) {
  const entries = [
    { key: "A", name: nameA, dot: PLAYER_COLORS.A.dot },
    { key: "B", name: nameB, dot: PLAYER_COLORS.B.dot },
  ] as const;

  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-muted-foreground">
      {entries.map((entry) => (
        <span
          key={entry.key}
          className="inline-flex items-center gap-1.5 font-medium text-foreground"
        >
          <span
            aria-hidden="true"
            className={cn("size-2.5 rounded-full", entry.dot)}
          />
          {entry.name}
        </span>
      ))}
    </div>
  );
}

export function DeltaKpiGrid({
  metrics,
  entityA,
  entityB,
}: {
  metrics: ComparisonDeltaMetric[];
  entityA: ComparisonEntity;
  entityB: ComparisonEntity;
}) {
  const shortA = compactName(entityA);
  const shortB = compactName(entityB);
  const sameName = shortA === shortB;
  const renderCard = (metric: ComparisonDeltaMetric) => (
    <MetricCard
      key={metric.key}
      metric={metric}
      nameA={sameName ? entityA.entity_name : shortA}
      nameB={sameName ? entityB.entity_name : shortB}
    />
  );

  return (
    <div className="space-y-3">
      <div className={SCORING_GRID}>
        {metrics.filter((metric) => SCORING_METRICS.includes(metric.key)).map(renderCard)}
      </div>
      <div className={OTHER_METRICS_GRID}>
        {metrics.filter((metric) => !SCORING_METRICS.includes(metric.key)).map(renderCard)}
      </div>
    </div>
  );
}

function MetricCardSkeleton() {
  return (
    <div className="space-y-3.5 rounded-xl border border-border bg-card p-4">
      <div className="flex items-center justify-between gap-2">
        <div className="h-4 w-28 animate-pulse rounded bg-secondary" />
        <div className="h-5 w-20 animate-pulse rounded-md bg-secondary" />
      </div>
      <div className="space-y-2.5">
        <div className="space-y-1">
          <div className="h-3.5 w-full animate-pulse rounded bg-secondary/70" />
          <div className="h-1.5 w-full animate-pulse rounded-full bg-secondary" />
        </div>
        <div className="space-y-1">
          <div className="h-3.5 w-full animate-pulse rounded bg-secondary/70" />
          <div className="h-1.5 w-3/4 animate-pulse rounded-full bg-secondary" />
        </div>
      </div>
    </div>
  );
}

export function DeltaKpiGridSkeleton() {
  return (
    <div className="space-y-3" role="status" aria-label="Loading comparison metrics">
      <div className={SCORING_GRID}>
        {SCORING_METRICS.map((key) => <MetricCardSkeleton key={key} />)}
      </div>
      <div className={OTHER_METRICS_GRID}>
        {[0, 1, 2].map((key) => <MetricCardSkeleton key={key} />)}
      </div>
    </div>
  );
}
