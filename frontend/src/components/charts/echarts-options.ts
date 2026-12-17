import type * as echarts from "echarts";
import type { ChartSpec, DatasetSpec, JsonScalar } from "@/lib/api";
import { buildComparisonProfileOption } from "./comparison-profile-options";

const SERIES_COLORS = ["#0f766e", "#e11d48", "#1e293b", "#0284c7", "#d97706"];

function colLabel(dataset: DatasetSpec, key: string): string {
  return dataset.columns.find((c) => c.key === key)?.label ?? key;
}

function num(val: JsonScalar | undefined, fallback = 0): number {
  const n = Number(val);
  return Number.isFinite(n) ? n : fallback;
}

function formatStat(v: number): string {
  if (v === 0 || Number.isInteger(v) || Math.abs(v) >= 2) {
    return String(Math.round(v));
  }
  return v.toFixed(2);
}

function mapReferenceLines(chart: ChartSpec) {
  return (chart.reference_lines ?? []).map((ref) =>
    ref.axis === "x"
      ? { xAxis: ref.value, name: ref.label ?? String(ref.value) }
      : { yAxis: ref.value, name: ref.label ?? String(ref.value) },
  );
}

function buildReferenceMarkLine(
  chart: ChartSpec,
  extraData: Array<{ xAxis?: number | string; yAxis?: number | string; name: string }> = [],
) {
  const data = [...mapReferenceLines(chart), ...extraData];
  if (!data.length) return undefined;
  return {
    silent: true,
    symbol: "none",
    lineStyle: { color: "rgba(15, 23, 42, 0.35)", type: "dashed" as const, width: 1 },
    label: {
      color: "#526075",
      fontSize: 10,
      fontFamily: "'Plus Jakarta Sans', system-ui, sans-serif",
      formatter: "{b}",
      position: chart.cohort_label ? "insideEndTop" as const : undefined,
    },
    data,
  };
}

function resolveBarAxes(chart: ChartSpec, dataset: DatasetSpec) {
  const colTypeMap = new Map(dataset.columns.map((c) => [c.key, c.type]));
  const rawX = chart.x_key ?? dataset.columns[0]?.key ?? "";
  const rawY = chart.y_key ?? "";
  const rawXIsNumeric = colTypeMap.get(rawX) === "number" || colTypeMap.get(rawX) === "integer";
  const rawYIsCategory = colTypeMap.get(rawY) === "string" || colTypeMap.get(rawY) === "date";

  // Handle LLM planners that put the numeric axis on x_key for horizontal bars.
  const swappedAxes = Boolean(rawY && rawXIsNumeric && rawYIsCategory);
  const xKey = swappedAxes ? rawY : rawX;
  const effectiveYKey = swappedAxes ? rawX : chart.y_key;

  const isHorizontal =
    swappedAxes ||
    chart.orientation === "horizontal" ||
    (chart.orientation !== "vertical" &&
      (dataset.rows.length > 5 ||
        dataset.rows.some((r) => String(r[xKey] ?? "").length > 10)));

  return { xKey, effectiveYKey, isHorizontal };
}

function firstInitialLast(fullName: string): string {
  const parts = fullName.trim().split(/\s+/);
  if (parts.length <= 1) return fullName.trim();
  return `${parts[0][0]}. ${parts[parts.length - 1]}`;
}

export function isHorizontalBarChart(chart: ChartSpec, dataset: DatasetSpec): boolean {
  if (chart.type !== "bar_chart") return false;
  return resolveBarAxes(chart, dataset).isHorizontal;
}

export function buildChartOption(
  chart: ChartSpec,
  dataset: DatasetSpec,
  barWindow?: { start: number; end: number },
): echarts.EChartsOption {
  const baseTextStyle = {
    fontFamily: "'Plus Jakarta Sans', system-ui, sans-serif",
    color: "#0f172a",
  };
  const tooltipBase = {
    confine: true,
    backgroundColor: "#ffffff",
    borderColor: "rgba(15, 23, 42, 0.18)",
    textStyle: { color: "#0f172a", fontFamily: "'Plus Jakarta Sans', system-ui, sans-serif", fontSize: 12 },
  };
  const highlights = new Set((chart.highlight_values ?? []).map((v) => v.toLowerCase()));

  if (chart.cohort_label && (chart.type === "radar_chart" || chart.type === "pizza_chart")) {
    return buildComparisonProfileOption(chart, dataset, SERIES_COLORS, {
      textStyle: baseTextStyle, tooltip: tooltipBase,
    });
  }

  if (chart.type === "bar_chart") {
    const { xKey, effectiveYKey, isHorizontal } = resolveBarAxes(chart, dataset);

    const seriesKeys =
      chart.series_keys && chart.series_keys.length > 0
        ? chart.series_keys
        : effectiveYKey
          ? [effectiveYKey]
          : [];

    const rankedRows =
      seriesKeys.length === 1
        ? [...dataset.rows].sort((a, b) =>
            isHorizontal
              ? num(a[seriesKeys[0]]) - num(b[seriesKeys[0]])
              : num(b[seriesKeys[0]]) - num(a[seriesKeys[0]]),
          )
        : dataset.rows;
    const rows = barWindow ? rankedRows.slice(barWindow.start, barWindow.end) : rankedRows;

    const labels = rows.map((r) => String(r[xKey] ?? ""));
    const isLollipop = chart.variant === "lollipop";
    const hasHighlights = highlights.size > 0 && seriesKeys.length === 1;

    const categoryAxis = {
      type: "category" as const,
      data: labels,
      axisLine: { lineStyle: { color: "rgba(15,23,42,0.18)" } },
      axisTick: { show: false },
      axisLabel: {
        color: "#0f172a",
        fontSize: 11,
        rotate: !isHorizontal && labels.length > 6 ? 25 : 0,
        ...(isHorizontal
          ? {
              interval: 0,
              width: barWindow ? 155 : 120,
              overflow: "truncate" as const,
              ...(/player/i.test(xKey) ? { formatter: (val: string) => firstInitialLast(val) } : {}),
            }
          : {}),
      },
    };
    const valueAxis = {
      type: "value" as const,
      splitLine: { lineStyle: { color: "rgba(15,23,42,0.08)" } },
      axisLabel: { color: "#526075", fontSize: 11 },
    };
    let valueBounds: { min?: number; max?: number } = {};
    if (barWindow) {
      let min = 0;
      let max = 0;
      for (const row of rankedRows) {
        let negative = 0;
        let positive = 0;
        for (const key of seriesKeys) {
          const value = num(row[key]);
          if (chart.variant === "stacked") {
            negative += Math.min(value, 0);
            positive += Math.max(value, 0);
          } else {
            negative = Math.min(negative, value);
            positive = Math.max(positive, value);
          }
        }
        min = Math.min(min, negative);
        max = Math.max(max, positive);
      }
      for (const line of chart.reference_lines ?? []) {
        if (line.axis === "x") {
          min = Math.min(min, num(line.value));
          max = Math.max(max, num(line.value));
        }
      }
      // Keep the metric scale fixed across every page of a split chart.
      const padding = (max - min) * 0.1;
      valueBounds = { min: min < 0 ? min - padding : 0, max: max > 0 ? max + padding : max === min ? 1 : 0 };
    }

    const barSeries: echarts.SeriesOption[] = [];
    seriesKeys.forEach((key, idx) => {
      const baseColor = SERIES_COLORS[idx % SERIES_COLORS.length];
      const data = rows.map((r) => {
        const val = num(r[key]);
        const name = String(r[xKey] ?? "").toLowerCase();
        const color = hasHighlights
          ? highlights.has(name)
            ? "#0f766e"
            : "#d5cfc0"
          : baseColor;
        return { value: val, itemStyle: { color } };
      });

      barSeries.push({
        name: colLabel(dataset, key),
        type: "bar",
        stack: chart.variant === "stacked" ? "total" : undefined,
        barMaxWidth: isLollipop ? 3 : 28,
        data,
        itemStyle: {
          borderRadius: isHorizontal ? [0, 3, 3, 0] : [3, 3, 0, 0],
        },
        label:
          seriesKeys.length === 1 && !isLollipop
            ? {
                show: true,
                position: isHorizontal ? "right" : "top",
                color: "#526075",
                fontSize: 11,
                formatter: (p: unknown) =>
                  formatStat(Number((p as { value?: number }).value ?? 0)),
              }
            : undefined,
        markLine: idx === 0 ? buildReferenceMarkLine(chart) : undefined,
      });

      if (isLollipop && idx === 0) {
        barSeries.push({
          name: colLabel(dataset, key),
          type: "scatter",
          symbolSize: 10,
          silent: true,
          tooltip: { show: false },
          data,
          label: {
            show: true,
            position: isHorizontal ? "right" : "top",
            distance: 8,
            color: "#0f172a",
            fontSize: 11,
            formatter: (p: unknown) =>
              formatStat(Number((p as { value?: number }).value ?? 0)),
          },
        });
      }
    });

    return {
      textStyle: baseTextStyle,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        valueFormatter: (val) => formatStat(Number(val ?? 0)),
        ...tooltipBase,
      },
      legend: seriesKeys.length > 1 ? { top: 0, textStyle: baseTextStyle } : undefined,
      grid: {
        left: isHorizontal ? 16 : 48,
        right: isHorizontal ? 44 : 24,
        top: seriesKeys.length > 1 ? 34 : 14,
        bottom: isHorizontal ? 28 : 48,
        containLabel: true,
      },
      xAxis: isHorizontal ? { ...valueAxis, ...valueBounds } : categoryAxis,
      yAxis: isHorizontal ? categoryAxis : valueAxis,
      series: barSeries,
    };
  }

  if (
    chart.type === "timeline" ||
    chart.type === "line_chart" ||
    chart.type === "xg_timeline"
  ) {
    const xKey = chart.x_key ?? dataset.columns[0]?.key ?? "";
    const yKey = chart.y_key ?? chart.series_keys?.[0] ?? "";
    const isXg = chart.type === "xg_timeline";
    const categoryKey = chart.category_key;

    if (categoryKey) {
      const groups = new Map<string, typeof dataset.rows>();
      for (const r of dataset.rows) {
        const g = String(r[categoryKey] ?? "Series");
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g)!.push(r);
      }

      const series: echarts.SeriesOption[] = Array.from(groups.entries()).map(
        ([name, rows], idx) => {
          const color = SERIES_COLORS[idx % SERIES_COLORS.length];
          const points = rows.map((r) => [num(r[xKey]), num(r[yKey])]);
          const goalPins = isXg
            ? rows
                .filter((r) => r.is_goal === true)
                .map((r) => ({
                  name: String(r[chart.label_key ?? "player_name"] ?? "Goal"),
                  coord: [num(r[xKey]), num(r[yKey])],
                  value: `${r[xKey]}'`,
                }))
            : [];

          return {
            name,
            type: "line",
            step: isXg ? "end" : false,
            smooth: !isXg,
            showSymbol: isXg,
            symbolSize: 5,
            data: points,
            lineStyle: { color, width: 2.2 },
            itemStyle: { color },
            areaStyle: { color, opacity: 0.08 },
            markPoint: goalPins.length
              ? {
                  symbol: "pin",
                  symbolSize: 24,
                  itemStyle: { color },
                  label: { fontSize: 9, color: "#ffffff" },
                  data: goalPins,
                }
              : undefined,
            markLine: idx === 0 ? buildReferenceMarkLine(chart) : undefined,
          };
        },
      );

      return {
        textStyle: baseTextStyle,
        tooltip: {
          trigger: "axis",
          valueFormatter: (val) => formatStat(Number(val ?? 0)),
          ...tooltipBase,
        },
        legend: { top: 0, textStyle: baseTextStyle },
        grid: { left: 52, right: 20, top: 44, bottom: 40 },
        xAxis: {
          type: "value",
          name: isXg ? "Minute" : colLabel(dataset, xKey),
          nameLocation: "middle",
          nameGap: 24,
          min: 0,
          splitLine: { show: false },
          axisLabel: { color: "#526075", fontSize: 11 },
        },
        yAxis: {
          type: "value",
          name: isXg ? "Cumulative xG" : colLabel(dataset, yKey),
          nameLocation: "middle",
          nameGap: 34,
          splitLine: { lineStyle: { color: "rgba(15,23,42,0.08)" } },
          axisLabel: { color: "#526075", fontSize: 11 },
        },
        series,
      };
    }

    const seriesKeys =
      chart.series_keys && chart.series_keys.length > 0
        ? chart.series_keys
        : yKey
          ? [yKey]
          : [];
    const labels = dataset.rows.map((r) => String(r[xKey] ?? ""));

    return {
      textStyle: baseTextStyle,
      tooltip: { trigger: "axis", ...tooltipBase },
      legend: seriesKeys.length > 1 ? { top: 0, textStyle: baseTextStyle } : undefined,
      grid: { left: 48, right: 24, top: seriesKeys.length > 1 ? 36 : 16, bottom: 36 },
      xAxis: {
        type: "category",
        data: labels,
        axisLine: { lineStyle: { color: "rgba(15,23,42,0.2)" } },
        axisLabel: { color: "#0f172a", fontSize: 11 },
      },
      yAxis: {
        type: "value",
        splitLine: { lineStyle: { color: "rgba(15,23,42,0.08)" } },
        axisLabel: { color: "#526075", fontSize: 11 },
      },
      series: seriesKeys.map((key, idx) => {
        const color = SERIES_COLORS[idx % SERIES_COLORS.length];
        return {
          name: colLabel(dataset, key),
          type: "line" as const,
          smooth: true,
          data: dataset.rows.map((r) => num(r[key])),
          lineStyle: { color, width: 2.2 },
          itemStyle: { color },
          areaStyle: seriesKeys.length === 1 ? { color, opacity: 0.08 } : undefined,
          markLine: idx === 0 ? buildReferenceMarkLine(chart) : undefined,
        };
      }),
    };
  }

  if (chart.type === "scatter_plot" || chart.type === "quadrant_scatter") {
    const xKey = chart.x_key ?? "";
    const yKey = chart.y_key ?? "";
    const labelKey = chart.label_key;
    const sizeKey = chart.size_key;
    const isQuadrant = chart.type === "quadrant_scatter";

    const xs = dataset.rows.map((r) => num(r[xKey]));
    const ys = dataset.rows.map((r) => num(r[yKey]));
    const meanX = xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : 0;
    const meanY = ys.length ? ys.reduce((a, b) => a + b, 0) / ys.length : 0;

    const quadrantDefaults =
      isQuadrant && !(chart.reference_lines?.length)
        ? [
            { xAxis: Number(meanX.toFixed(2)), name: "Avg" },
            { yAxis: Number(meanY.toFixed(2)), name: "Avg" },
          ]
        : [];

    return {
      textStyle: baseTextStyle,
      tooltip: {
        trigger: "item",
        ...tooltipBase,
        formatter: (params: unknown) => {
          const item = params as { data?: { value: [number, number, string, number] } };
          const d = item.data?.value;
          if (!d) return "";
          return `${d[2] ? `<b>${d[2]}</b><br/>` : ""}${colLabel(dataset, xKey)}: ${d[0].toFixed(2)}<br/>${colLabel(dataset, yKey)}: ${d[1].toFixed(2)}`;
        },
      },
      grid: { left: 62, right: 28, top: 24, bottom: 48 },
      xAxis: {
        type: "value",
        name: colLabel(dataset, xKey),
        nameLocation: "middle",
        nameGap: 30,
        splitLine: { lineStyle: { color: "rgba(15,23,42,0.08)" } },
      },
      yAxis: {
        type: "value",
        name: colLabel(dataset, yKey),
        nameLocation: "middle",
        nameGap: 40,
        nameRotate: 90,
        splitLine: { lineStyle: { color: "rgba(15,23,42,0.08)" } },
      },
      series: [
        {
          type: "scatter",
          symbolSize: (val: number[]) =>
            sizeKey ? Math.max(8, Math.min(26, Math.sqrt(val[3] || 1) * 1.4)) : 10,
          label: labelKey
            ? {
                show: dataset.rows.length <= 25,
                position: "top",
                fontSize: 10,
                color: "#0f172a",
                formatter: (p: unknown) => {
                  const d = (p as { data?: { value: [number, number, string] } }).data?.value;
                  return d?.[2] ?? "";
                },
              }
            : undefined,
          labelLayout: { hideOverlap: true },
          markLine: buildReferenceMarkLine(chart, quadrantDefaults),
          data: [...dataset.rows].sort((a, b) => {
            if (!chart.cohort_label || !labelKey) return 0;
            return Number(highlights.has(String(a[labelKey]).toLowerCase())) -
              Number(highlights.has(String(b[labelKey]).toLowerCase()));
          }).map((r) => {
            const label = labelKey ? String(r[labelKey] ?? "") : "";
            const highlighted = highlights.has(label.toLowerCase());
            const highlightIndex = [...highlights].indexOf(label.toLowerCase());
            return {
              value: [num(r[xKey]), num(r[yKey]), label, sizeKey ? num(r[sizeKey], 1) : 1],
              symbolSize: chart.cohort_label && highlighted ? 15 : undefined,
              label: chart.cohort_label && highlighted ? { show: true, position: "top", formatter: "{@[2]}" } : undefined,
              itemStyle: {
                color: chart.cohort_label
                  ? highlighted ? SERIES_COLORS[highlightIndex] : "#94a3b8"
                  : highlighted ? "#e11d48" : "#0f766e",
                opacity: highlighted || highlights.size === 0 ? 0.85 : 0.45,
                borderColor: "#ffffff",
                borderWidth: 1,
              },
            };
          }),
        },
      ],
    };
  }

  if (chart.type === "pizza_chart") {
    const categoryKey = chart.category_key ?? dataset.columns[0]?.key ?? "";
    const valueKeys =
      chart.value_keys && chart.value_keys.length > 0
        ? chart.value_keys
        : chart.y_key
          ? [chart.y_key]
          : [];

    // Support both long-format rows (one metric per row) and wide-format single-row profiles.
    const isLongFormat = dataset.rows.length > 1 && valueKeys.length <= 1;
    const singleValueKey = valueKeys[0] ?? dataset.columns[1]?.key ?? "";

    const labels = isLongFormat
      ? dataset.rows.map((r) => String(r[categoryKey] ?? ""))
      : valueKeys.map((k) => colLabel(dataset, k));

    const row = dataset.rows[0] ?? {};
    const rawValues = isLongFormat
      ? dataset.rows.map((r) => num(r[singleValueKey]))
      : valueKeys.map((k) => num(row[k]));

    const looksLikeUnitPercentiles =
      !isLongFormat &&
      valueKeys.some((k) => /pct|percentile|rank/i.test(k)) &&
      rawValues.every((v) => v >= 0 && v <= 1);
    const values = looksLikeUnitPercentiles
      ? rawValues.map((v) => Number((v * 100).toFixed(1)))
      : rawValues;

    const maxDataVal = Math.max(0, ...values);
    const isPercentileScale =
      looksLikeUnitPercentiles ||
      (!isLongFormat && valueKeys.some((k) => /pct|percentile|rank/i.test(k)) && maxDataVal <= 100);
    const radiusMax = isPercentileScale
      ? 100
      : maxDataVal <= 1
        ? 1
        : Number((maxDataVal * 1.15).toFixed(1));

    return {
      textStyle: baseTextStyle,
      tooltip: {
        trigger: "item",
        valueFormatter: (val) => formatStat(Number(val ?? 0)),
        ...tooltipBase,
      },
      polar: { radius: ["10%", "56%"] },
      angleAxis: {
        type: "category",
        data: labels,
        startAngle: 90,
        axisLine: { lineStyle: { color: "rgba(15,23,42,0.2)" } },
        axisLabel: { color: "#0f172a", fontSize: 10, width: 80, overflow: "break" as const, lineHeight: 12 },
      },
      radiusAxis: {
        min: 0,
        max: radiusMax,
        splitNumber: 4,
        axisLine: { show: false },
        axisLabel: { color: "#526075", fontSize: 9 },
        splitLine: { lineStyle: { color: "rgba(15,23,42,0.1)" } },
      },
      series: [
        {
          type: "bar",
          coordinateSystem: "polar",
          name: isLongFormat ? chart.title : String(row[categoryKey] ?? chart.title),
          data: values.map((v, idx) => ({
            value: v,
            itemStyle: {
              color: SERIES_COLORS[idx % SERIES_COLORS.length],
              opacity: 0.85,
              borderColor: "#ffffff",
              borderWidth: 1.5,
            },
          })),
        },
      ],
    };
  }

  if (chart.type === "radar_chart") {
    const categoryKey = chart.category_key ?? "";
    const valueKeys = chart.value_keys ?? [];
    const indicators = valueKeys.map((key) => {
      const maxVal = Math.max(1, ...dataset.rows.map((r) => num(r[key])));
      return { name: colLabel(dataset, key), max: Number((maxVal * 1.15).toFixed(2)) };
    });

    return {
      textStyle: baseTextStyle,
      tooltip: tooltipBase,
      legend: { bottom: 0, textStyle: baseTextStyle },
      radar: { indicator: indicators, radius: "54%" },
      series: [
        {
          type: "radar",
          data: dataset.rows.map((r, idx) => ({
            name: String(r[categoryKey] ?? `Item ${idx + 1}`),
            value: valueKeys.map((k) => num(r[k])),
            lineStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length], width: 2 },
            itemStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length] },
            areaStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length], opacity: 0.12 },
          })),
        },
      ],
    };
  }

  if (chart.type === "pie_chart") {
    const categoryKey = chart.category_key ?? "";
    const yKey = chart.y_key ?? "";
    return {
      textStyle: baseTextStyle,
      tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)", ...tooltipBase },
      legend: { bottom: 0, textStyle: baseTextStyle },
      series: [
        {
          type: "pie",
          radius: ["30%", "50%"],
          center: ["50%", "44%"],
          label: { width: 64, overflow: "break" as const, lineHeight: 12, fontSize: 11 },
          itemStyle: { borderColor: "#ffffff", borderWidth: 2 },
          data: dataset.rows.map((r, idx) => ({
            name: String(r[categoryKey] ?? `Item ${idx + 1}`),
            value: num(r[yKey]),
            itemStyle: { color: SERIES_COLORS[idx % SERIES_COLORS.length] },
          })),
        },
      ],
    };
  }

  if (chart.type === "heatmap_matrix") {
    const xKey = chart.x_key ?? "";
    const yKey = chart.y_key ?? "";
    const valKey = chart.color_key ?? chart.weight_key ?? "";
    const xCats = Array.from(new Set(dataset.rows.map((r) => String(r[xKey] ?? ""))));
    const yCats = Array.from(new Set(dataset.rows.map((r) => String(r[yKey] ?? ""))));
    const maxVal = Math.max(1, ...dataset.rows.map((r) => num(r[valKey])));

    return {
      textStyle: baseTextStyle,
      tooltip: { position: "top", ...tooltipBase },
      grid: { left: 96, right: 24, top: 16, bottom: 48 },
      xAxis: { type: "category", data: xCats, splitArea: { show: true } },
      yAxis: { type: "category", data: yCats, splitArea: { show: true } },
      visualMap: {
        min: 0,
        max: maxVal,
        show: false,
        inRange: { color: ["#eef5f2", "#0f766e"] },
      },
      series: [
        {
          type: "heatmap",
          data: dataset.rows.map((r) => [
            xCats.indexOf(String(r[xKey] ?? "")),
            yCats.indexOf(String(r[yKey] ?? "")),
            num(r[valKey]),
          ]),
          label: { show: true, fontSize: 10 },
        },
      ],
    };
  }

  return {};
}
