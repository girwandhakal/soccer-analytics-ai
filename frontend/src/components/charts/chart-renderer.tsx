"use client";

import { useEffect, useMemo, useRef, type ReactNode } from "react";
import * as echarts from "echarts";
import type { ChartSpec, DatasetSpec } from "@/lib/api";
import { ChartCard } from "./chart-card";
import { buildChartOption, isHorizontalBarChart } from "./echarts-options";
import { KpiCard } from "./kpi-card";
import { isPitchChart, PitchChart } from "./pitch-charts";

function EChartsSurface({
  chart,
  dataset,
  expanded,
  fillContainer = false,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  expanded: boolean;
  fillContainer?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<echarts.ECharts | null>(null);
  const option = useMemo(() => buildChartOption(chart, dataset), [chart, dataset]);

  useEffect(() => {
    if (!containerRef.current) return;
    const instance = echarts.init(containerRef.current, undefined, {
      renderer: "svg",
    });
    instanceRef.current = instance;

    let rafId = 0;
    const observer = new ResizeObserver(() => {
      cancelAnimationFrame(rafId);
      rafId = requestAnimationFrame(() => {
        instance.resize({ animation: { duration: 0 } });
      });
    });
    observer.observe(containerRef.current);

    return () => {
      cancelAnimationFrame(rafId);
      observer.disconnect();
      instance.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    const instance = instanceRef.current;
    if (!instance) return;
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    instance.setOption(
      {
        animation: !prefersReducedMotion,
        animationDuration: 540,
        animationDurationUpdate: 0,
        animationEasing: "cubicOut",
        animationDelay: (idx: number) => Math.min(idx * 20, 260),
        ...option,
      },
      true,
    );
  }, [option]);

  if (fillContainer && !expanded) {
    return <div ref={containerRef} className="h-full w-full overflow-hidden" />;
  }

  const isHorizontalBar = isHorizontalBarChart(chart, dataset);
  const dynamicHeight = isHorizontalBar
    ? Math.max(expanded ? 480 : 288, dataset.rows.length * 26 + 56)
    : null;

  if (dynamicHeight !== null) {
    const chartEl = (
      <div
        ref={containerRef}
        style={{ height: `${dynamicHeight}px` }}
        className="w-full"
      />
    );
    return expanded ? (
      chartEl
    ) : (
      <div className="max-h-[440px] w-full overflow-y-auto overflow-x-hidden">{chartEl}</div>
    );
  }

  return (
    <div
      ref={containerRef}
      className={expanded ? "h-[480px] w-full" : "h-72 w-full"}
    />
  );
}

export function ChartRenderer({
  chart,
  dataset,
  secondaryDataset,
  fillContainer = false,
  headerAction,
  onRename,
  onUpdateSubtitle,
  onDelete,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
  fillContainer?: boolean;
  headerAction?: ReactNode;
  onRename?: (title: string) => void;
  onUpdateSubtitle?: (subtitle: string) => void;
  onDelete?: () => void;
}) {
  return (
    <ChartCard
      chart={chart}
      dataset={dataset}
      secondaryDataset={secondaryDataset}
      isDashboard={fillContainer}
      headerAction={headerAction}
      onRename={onRename}
      onDelete={onDelete}
    >
      {(expanded) =>
        chart.type === "kpi_card" ? (
          <KpiCard
            chart={chart}
            dataset={dataset}
            fillContainer={fillContainer}
            onUpdateSubtitle={onUpdateSubtitle}
          />
        ) : isPitchChart(chart.type) ? (
          <PitchChart
            chart={chart}
            dataset={dataset}
            secondaryDataset={secondaryDataset}
            expanded={expanded}
            fillContainer={fillContainer && chart.type !== "sequence_map"}
          />
        ) : (
          <EChartsSurface
            chart={chart}
            dataset={dataset}
            expanded={expanded}
            fillContainer={fillContainer}
          />
        )
      }
    </ChartCard>
  );
}
