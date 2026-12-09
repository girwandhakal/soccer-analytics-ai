"use client";

import { useEffect, useMemo, useRef } from "react";
import * as echarts from "echarts";
import type { ChartSpec, DatasetSpec } from "@/lib/api";
import { ChartCard } from "./chart-card";
import { buildChartOption, isHorizontalBarChart } from "./echarts-options";
import { PitchChart } from "./pitch-charts";

const PITCH_TYPES = new Set([
  "shot_map",
  "pass_network",
  "pitch_heatmap",
  "pass_sonar",
]);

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
  const option = useMemo(() => buildChartOption(chart, dataset), [chart, dataset]);

  useEffect(() => {
    if (!containerRef.current) return;
    const instance = echarts.init(containerRef.current, undefined, {
      renderer: "svg",
    });
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    instance.setOption({
      animation: !prefersReducedMotion,
      animationDuration: 540,
      animationDurationUpdate: 0,
      animationEasing: "cubicOut",
      animationDelay: (idx: number) => Math.min(idx * 20, 260),
      ...option,
    });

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
    };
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
  onRename,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
  secondaryDataset?: DatasetSpec;
  fillContainer?: boolean;
  onRename?: (title: string) => void;
}) {
  return (
    <ChartCard
      chart={chart}
      dataset={dataset}
      secondaryDataset={secondaryDataset}
      isDashboard={fillContainer}
      onRename={onRename}
    >
      {(expanded) =>
        PITCH_TYPES.has(chart.type) ? (
          <PitchChart
            chart={chart}
            dataset={dataset}
            secondaryDataset={secondaryDataset}
            expanded={expanded}
            fillContainer={fillContainer}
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
