import type { ComparisonDeltaMetric } from "@/lib/api";

function MetricCard({ metric }: { metric: ComparisonDeltaMetric }) {
  const magnitude = metric.delta === null ? null : Math.abs(metric.delta).toFixed(2);
  const direction = magnitude === null || Number(magnitude) === 0 || metric.delta === null
    ? 0 : Math.sign(metric.delta);
  const difference = magnitude === null ? "—" : `${direction > 0 ? "+" : direction < 0 ? "−" : ""}${magnitude}`;
  const differenceColor = direction > 0 ? "text-teal-700 dark:text-teal-300"
    : direction < 0 ? "text-rose-700 dark:text-rose-300" : "text-muted-foreground";
  const total = (metric.value_a ?? 0) + (metric.value_b ?? 0);
  const share = metric.value_a !== null && metric.value_b !== null && total > 0
    ? Math.max(0, Math.min(100, 100 * metric.value_a / total)) : null;

  return (
    <article className="rounded-xl border border-border bg-card px-4 py-3.5">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold leading-6 text-foreground">{metric.label}</h3>
        <span className={`shrink-0 text-xl font-semibold leading-6 tabular-nums ${differenceColor}`}>
          <span className="sr-only">Difference, A minus B </span>{difference}
        </span>
      </div>
      <div className="mt-3 flex items-center justify-between gap-2 text-sm tabular-nums">
        <span className="text-teal-700 dark:text-teal-300"><span className="mr-1.5 text-xs font-semibold">A</span>{metric.value_a?.toFixed(2) ?? "—"}</span>
        <span className="text-rose-700 dark:text-rose-300"><span className="mr-1.5 text-xs font-semibold">B</span>{metric.value_b?.toFixed(2) ?? "—"}</span>
      </div>
      <div aria-hidden="true" className="mt-2 flex h-1 overflow-hidden rounded-full bg-muted">
        {share !== null && <>
          <div className="bg-teal-600" style={{ width: `${share}%` }} />
          <div className="flex-1 bg-rose-500" />
        </>}
      </div>
    </article>
  );
}

export function DeltaKpiGrid({ metrics }: { metrics: ComparisonDeltaMetric[] }) {
  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      {metrics.map((metric) => <MetricCard key={metric.key} metric={metric} />)}
    </div>
  );
}
