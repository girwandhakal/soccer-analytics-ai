import type * as echarts from "echarts";
import type { ChartSpec, DatasetSpec } from "@/lib/api";

export function buildComparisonProfileOption(
  chart: ChartSpec, dataset: DatasetSpec, colors: string[],
  styles: Pick<echarts.EChartsOption, "textStyle" | "tooltip">,
): echarts.EChartsOption {
  const keys = chart.value_keys ?? [];
  const labels = keys.map((key) => dataset.columns.find((column) => column.key === key)?.label ?? key);
  const profiles = dataset.rows.map((row, index) => ({
    name: String(row[chart.category_key ?? ""] ?? ""),
    values: keys.map((key) => Number(row[key] ?? 0)),
    color: colors[index],
  }));
  const benchmark = chart.benchmark_values ?? [];
  const common = { ...styles, legend: { bottom: 0 } };

  if (chart.type === "radar_chart") {
    return {
      ...common,
      radar: { indicator: labels.map((name) => ({ name, min: 0, max: 100 })),
        radius: "45%", center: ["50%", "45%"] },
      series: [{ type: "radar", data: [
        ...(benchmark.length ? [{
          name: "Cohort 50th percentile", value: benchmark,
          lineStyle: { color: "#64748b", type: "dashed" as const, width: 1.5 },
          itemStyle: { color: "#64748b" }, symbol: "none",
        }] : []),
        ...profiles.map(({ name, values, color }) => ({
          name, value: values, lineStyle: { color, width: 2 }, itemStyle: { color },
          areaStyle: { color, opacity: 0.12 },
        })),
      ] }],
    };
  }

  const series: echarts.SeriesOption[] = profiles.map(({ name, values, color }) => ({
    type: "bar", coordinateSystem: "polar", name, data: values,
    itemStyle: { color, opacity: 0.85 },
  }));
  if (benchmark.length && labels.length) {
    // Repeat the first point to close the benchmark ring on the polar axes.
    const points = labels.map((label, index) => [benchmark[index], label]);
    series.push({
      type: "line", coordinateSystem: "polar", name: "Cohort 50th percentile",
      data: [...points, points[0]], encode: { radius: 0, angle: 1 },
      lineStyle: { color: "#64748b", type: "dashed" }, itemStyle: { color: "#64748b" },
      symbol: "none", silent: true,
    });
  }
  return {
    ...common,
    polar: { radius: ["10%", "52%"], center: ["50%", "45%"] },
    angleAxis: { type: "category", data: labels, startAngle: 90,
      axisLabel: { fontSize: 10, width: 80, overflow: "break", lineHeight: 12 } },
    radiusAxis: { min: 0, max: 100, splitNumber: 4, axisLine: { show: false },
      splitLine: { lineStyle: { color: "rgba(15,23,42,0.1)" } } },
    series,
  };
}
