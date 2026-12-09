"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import type { ChartSpec, DatasetSpec } from "@/lib/api";
import { DataTable } from "./data-table";

const SERIES_COLORS = ["#29339b", "#252422", "#6b70a8", "#8b867d"];

function buildChartOption(
  chart: ChartSpec,
  dataset: DatasetSpec,
): echarts.EChartsOption {
  const baseTextStyle = {
    fontFamily: "Lora, Georgia, serif",
    color: "#252422",
  };

  if (chart.type === "pie_chart" && chart.category_key && chart.y_key) {
    const { category_key, y_key } = chart;
    return {
      textStyle: baseTextStyle,
      color: SERIES_COLORS,
      tooltip: { trigger: "item", renderMode: "richText", formatter: "{b}: {c} ({d}%)" },
      legend: { type: "scroll", bottom: 0, selectedMode: false },
      series: [{
        type: "pie",
        radius: "64%",
        center: ["50%", "45%"],
        stillShowZeroSum: false,
        label: { position: "outside", formatter: "{d}%", color: baseTextStyle.color },
        data: dataset.rows.map((row) => ({
          name: String(row[category_key]),
          value: Number(row[y_key]),
        })),
      }],
    };
  }

  if (chart.type === "bar_chart" || chart.type === "timeline") {
    const isLine = chart.type === "timeline";
    const xKey = chart.x_key ?? dataset.columns[0]?.key ?? "";
    const seriesKeys =
      chart.series_keys && chart.series_keys.length > 0
        ? chart.series_keys
        : chart.y_key
          ? [chart.y_key]
          : [];
    const labels = dataset.rows.map((r) => String(r[xKey] ?? ""));
    const colLabel = (key: string) =>
      dataset.columns.find((c) => c.key === key)?.label ?? key;

    return {
      textStyle: baseTextStyle,
      tooltip: { trigger: "axis", backgroundColor: "#fffcf2", borderColor: "#25242224" },
      legend: seriesKeys.length > 1 ? { top: 0, textStyle: baseTextStyle } : undefined,
      grid: {
        left: 48,
        right: 20,
        top: seriesKeys.length > 1 ? 36 : 16,
        bottom: isLine ? 40 : 56,
      },
      xAxis: {
        type: "category",
        data: labels,
        axisLabel: {
          rotate: !isLine && labels.length > 6 ? 25 : 0,
          color: "#252422",
          fontSize: 11,
        },
        axisLine: { lineStyle: { color: "rgba(37,36,34,0.2)" } },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "rgba(37,36,34,0.08)" } },
        axisLabel: { color: "#5e5b55", fontSize: 11 },
      },
      series: seriesKeys.map((key, idx) => {
        const color = SERIES_COLORS[idx % SERIES_COLORS.length];
        const data = dataset.rows.map((r) => Number(r[key] ?? 0));
        return isLine
          ? {
              name: colLabel(key),
              type: "line" as const,
              smooth: true,
              data,
              lineStyle: { color, width: 2 },
              itemStyle: { color },
            }
          : {
              name: colLabel(key),
              type: "bar" as const,
              data,
              itemStyle: { color, borderRadius: [3, 3, 0, 0] },
              barMaxWidth: 36,
            };
      }),
    };
  }

  if (chart.type === "scatter_plot") {
    const xKey = chart.x_key ?? "";
    const yKey = chart.y_key ?? "";
    const labelKey = chart.label_key;
    return {
      textStyle: baseTextStyle,
      tooltip: {
        trigger: "item",
        backgroundColor: "#fffcf2",
        formatter: (params: unknown) => {
          const item = params as { data?: [number, number, string] };
          const d = item.data;
          if (!d) return "";
          return `${d[2] ? `${d[2]}<br/>` : ""}${xKey}: ${d[0]}<br/>${yKey}: ${d[1]}`;
        },
      },
      grid: { left: 48, right: 24, top: 20, bottom: 44 },
      xAxis: { type: "value", name: xKey, splitLine: { lineStyle: { color: "rgba(37,36,34,0.08)" } } },
      yAxis: { type: "value", name: yKey, splitLine: { lineStyle: { color: "rgba(37,36,34,0.08)" } } },
      series: [
        {
          type: "scatter",
          symbolSize: 10,
          itemStyle: { color: "#29339b" },
          data: dataset.rows.map((r) => [
            Number(r[xKey] ?? 0),
            Number(r[yKey] ?? 0),
            labelKey ? String(r[labelKey] ?? "") : "",
          ]),
        },
      ],
    };
  }

  if (chart.type === "radar_chart") {
    const categoryKey = chart.category_key ?? "";
    const valueKeys = chart.value_keys ?? [];
    const indicators = valueKeys.map((key) => {
      const maxVal = Math.max(
        1,
        ...dataset.rows.map((r) => Number(r[key] ?? 0)),
      );
      const label = dataset.columns.find((c) => c.key === key)?.label ?? key;
      return { name: label, max: Number((maxVal * 1.15).toFixed(2)) };
    });

    return {
      textStyle: baseTextStyle,
      tooltip: { backgroundColor: "#fffcf2" },
      legend: { bottom: 0, textStyle: baseTextStyle },
      radar: { indicator: indicators, radius: "62%" },
      series: [
        {
          type: "radar",
          data: dataset.rows.map((r, idx) => ({
            name: String(r[categoryKey] ?? `Item ${idx + 1}`),
            value: valueKeys.map((k) => Number(r[k] ?? 0)),
            lineStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length], width: 2 },
            itemStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length] },
            areaStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length], opacity: 0.12 },
          })),
        },
      ],
    };
  }

  return {};
}

export function ChartRenderer({
  chart,
  dataset,
}: {
  chart: ChartSpec;
  dataset: DatasetSpec;
}) {
  const [showTable, setShowTable] = useState(chart.type === "table");
  const containerRef = useRef<HTMLDivElement | null>(null);
  const option = useMemo(() => buildChartOption(chart, dataset), [chart, dataset]);

  useEffect(() => {
    if (showTable || chart.type === "table" || !containerRef.current) return;
    const instance = echarts.init(containerRef.current);
    instance.setOption(option);

    const observer = new ResizeObserver(() => instance.resize());
    observer.observe(containerRef.current);

    return () => {
      observer.disconnect();
      instance.dispose();
    };
  }, [chart.type, option, showTable]);

  return (
    <div className="my-3 rounded-md border border-border bg-card/50 p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="text-sm font-medium text-foreground">{chart.title}</div>
        {chart.type !== "table" && (
          <button
            type="button"
            onClick={() => setShowTable((prev) => !prev)}
            className="border border-border bg-background px-2.5 py-1 text-xs text-muted-foreground hover:border-primary hover:text-primary rounded-sm transition-colors"
          >
            {showTable ? "Chart" : "Table"}
          </button>
        )}
      </div>

      {showTable || chart.type === "table" ? (
        <DataTable dataset={dataset} />
      ) : (
        <div ref={containerRef} className="h-64 w-full" />
      )}
    </div>
  );
}
