import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import * as echarts from "echarts";
import pdfMake from "pdfmake/build/pdfmake";
import pdfFonts from "pdfmake/build/vfs_fonts";
import type { CanvasRect, Content, ContentImage, TDocumentDefinitions } from "pdfmake/interfaces";
import { formatCell } from "@/components/charts/data-table";
import { buildChartOption, isHorizontalBarChart } from "@/components/charts/echarts-options";
import { getKpiContent } from "@/components/charts/kpi-card";
import { isPitchChart, PitchChart, SHOT_MAP_LEGEND } from "@/components/charts/pitch-charts";
import type { DashboardDetail, DashboardWidget, DatasetSpec } from "@/lib/api";
import {
  COL_UNIT,
  CONTENT_WIDTH,
  GRID_COLS,
  GRID_GAP,
  GRID_TOP,
  MARGIN_BOTTOM,
  MARGIN_TOP,
  MARGIN_X,
  paginateWidgets,
  SAFE_PAGE_HEIGHT,
  sortWidgets,
} from "./dashboard-pdf-layout";

const CARD_PAD = 12;
const BARS_PER_PAGE = 14;

const INK = "#0f172a";
const MUTED = "#526075";
const CARD_BORDER = "#e2e8f0";

pdfMake.addVirtualFileSystem(pdfFonts);

type OverflowChart = {
  widget: DashboardWidget;
  barWindow: { start: number; end: number };
  part: number;
  totalParts: number;
};

type CardSpec = {
  left: number;
  top: number;
  width: number;
  height: number;
  title: string;
  subtitle?: string | null;
  body: Content[];
};

function pdfFilename(title: string) {
  const stem = title
    .normalize("NFC")
    .replace(/[<>:"/\\|?*\p{Cc}\p{Cf}]/gu, "-")
    .trim()
    .replace(/^[.\s-]+|[.\s-]+$/g, "");
  const reserved = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(stem);
  return `${reserved ? `dashboard-${stem}` : stem || "dashboard"}.pdf`;
}

function estimateHeaderHeight(title: string, subtitle: string | null | undefined, innerWidth: number): number {
  const titleCharsPerLine = Math.max(12, Math.floor(innerWidth / 6.8));
  const titleLines = Math.min(3, Math.max(1, Math.ceil((title || "Untitled").length / titleCharsPerLine)));
  const height = titleLines * 14 + 4;
  if (!subtitle) return height + 4;
  const subCharsPerLine = Math.max(18, Math.floor(innerWidth / 5));
  const subLines = Math.min(2, Math.max(1, Math.ceil(subtitle.length / subCharsPerLine)));
  return height + subLines * 11.5 + 6;
}

function renderEChartPng(
  widget: DashboardWidget,
  targetWidth: number,
  targetHeight: number,
  barWindow?: { start: number; end: number },
): string {
  // Render at >= 320px logical width while preserving the exact card box aspect ratio.
  const scale = Math.max(1.25, 320 / Math.max(120, targetWidth));
  const chart = echarts.init(document.createElement("div"), undefined, {
    renderer: "canvas",
    width: Math.round(targetWidth * scale),
    height: Math.round(targetHeight * scale),
    devicePixelRatio: 1,
  });
  try {
    chart.setOption({
      ...buildChartOption(widget.chart, widget.dataset, barWindow),
      animation: false,
      tooltip: { show: false },
    });
    return chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#ffffff" });
  } finally {
    chart.dispose();
  }
}

async function renderPitchPng(
  widget: DashboardWidget,
  targetHeight: number,
): Promise<{ dataUrl: string; aspectRatio: number }> {
  // Detached root renders the same pitch layers without onscreen CSS animations.
  const host = document.createElement("div");
  const root = createRoot(host);
  let svgUrl: string;
  let aspectRatio = 126 / 86;
  try {
    flushSync(() =>
      root.render(
        <PitchChart
          staticFrame
          chart={widget.chart}
          dataset={widget.dataset}
          secondaryDataset={widget.secondary_dataset ?? undefined}
        />,
      ),
    );
    const svg = host.querySelector("svg");
    if (!svg) throw new Error("Pitch diagram did not render");
    const { width, height } = svg.viewBox.baseVal;
    aspectRatio = width / height;
    const pixelHeight = Math.max(360, Math.round(2.5 * targetHeight));
    svg.setAttribute("width", String(Math.round(pixelHeight * aspectRatio)));
    svg.setAttribute("height", String(pixelHeight));
    svg.setAttribute("font-family", "'Plus Jakarta Sans', system-ui, -apple-system, sans-serif");
    const markup = new XMLSerializer().serializeToString(svg);
    svgUrl = URL.createObjectURL(new Blob([markup], { type: "image/svg+xml;charset=utf-8" }));
  } finally {
    root.unmount();
  }

  try {
    const image = new Image();
    image.src = svgUrl;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("Pitch image canvas is unavailable");
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0);
    return { dataUrl: canvas.toDataURL("image/png"), aspectRatio };
  } finally {
    URL.revokeObjectURL(svgUrl);
  }
}

function pngFigure(image: string, width: number, height: number): ContentImage {
  if (!image.startsWith("data:image/png;base64,")) {
    throw new Error("Chart image did not render");
  }
  return { image, fit: [width, height], alignment: "center" };
}

function buildKpiBody(widget: DashboardWidget, innerWidth: number, availHeight: number): Content[] {
  const kpi = getKpiContent(widget.chart, widget.dataset);
  const subCharsPerLine = Math.max(16, Math.floor(innerWidth / 5.2));
  const subLines = kpi.displayedSubtitle
    ? Math.min(2, Math.max(1, Math.ceil(kpi.displayedSubtitle.length / subCharsPerLine)))
    : 0;
  const subtitleH = subLines > 0 ? Math.min(subLines * 12, availHeight * 0.34) : 0;
  const maxValueFont = Math.floor((availHeight - subtitleH) / 1.22);
  const valueFontSize = Math.max(12, Math.min(44, maxValueFont));
  const blockHeight = valueFontSize * 1.15 + subtitleH;
  const topPad = Math.max(0, Math.floor((availHeight - blockHeight) / 2));

  const body: Content[] = [
    {
      text: [
        { text: kpi.formattedValue, fontSize: valueFontSize, bold: true, color: INK },
        ...(kpi.unitSuffix
          ? [
              {
                text: ` ${kpi.unitSuffix}`,
                fontSize: Math.max(8.5, Math.min(12, Math.round(valueFontSize * 0.32))),
                bold: false,
                color: MUTED,
              },
            ]
          : []),
      ],
      alignment: "center",
      margin: [0, topPad, 0, kpi.displayedSubtitle ? 3 : 0],
    },
  ];
  if (kpi.displayedSubtitle) {
    body.push({
      text: kpi.displayedSubtitle,
      fontSize: Math.max(8, Math.min(10.5, (subtitleH / subLines) * 0.78)),
      color: MUTED,
      alignment: "center",
    });
  }
  return body;
}

const TABLE_LAYOUT = {
  hLineWidth: (i: number) => (i === 1 ? 0.75 : 0.5),
  vLineWidth: () => 0,
  hLineColor: () => CARD_BORDER,
  paddingLeft: () => 5,
  paddingRight: () => 5,
  paddingTop: () => 3.5,
  paddingBottom: () => 3.5,
};

function buildTableBody(dataset: DatasetSpec, availHeight: number): Content[] {
  const cols = dataset.columns;
  if (!cols.length) {
    return [{ text: "No columns", fontSize: 9, color: MUTED, alignment: "center" }];
  }

  // Reserve space for header row (~18pt) and optional overflow note (~14pt).
  const rowHeight = 16;
  const maxRows = Math.max(1, Math.floor((availHeight - 32) / rowHeight));
  const visibleRows = dataset.rows.slice(0, maxRows);
  const hiddenCount = dataset.rows.length - visibleRows.length;

  const colAlign = (type: string): "right" | "left" =>
    type === "number" || type === "integer" ? "right" : "left";

  const headerRow = cols.map((col) => ({
    text: `${col.label}${col.unit ? ` (${col.unit})` : ""}`,
    fontSize: 8,
    bold: true,
    color: INK,
    fillColor: "#f1f5f9",
    alignment: colAlign(col.type),
  }));

  const dataRows = visibleRows.map((row) =>
    cols.map((col) => ({
      text: formatCell(row[col.key], col.type),
      fontSize: 8,
      color: INK,
      alignment: colAlign(col.type),
    })),
  );

  const body: Content[] = [
    {
      layout: TABLE_LAYOUT,
      table: {
        headerRows: 1,
        widths: cols.map(() => "*"),
        body: [headerRow, ...dataRows],
      },
    },
  ];

  if (hiddenCount > 0) {
    body.push({
      text: `… ${hiddenCount} more row${hiddenCount === 1 ? "" : "s"}`,
      fontSize: 8,
      color: MUTED,
      alignment: "right",
      margin: [0, 4, 0, 0],
    });
  }

  return body;
}

async function renderWidgetContent(
  widget: DashboardWidget,
  innerWidth: number,
  innerHeight: number,
  overflowCharts: OverflowChart[],
): Promise<{ subtitle: string | null | undefined; body: Content[] }> {
  const { chart, dataset } = widget;

  if (chart.type === "kpi_card") {
    const headerH = estimateHeaderHeight(chart.title, null, innerWidth);
    return {
      subtitle: undefined,
      body: buildKpiBody(widget, innerWidth, Math.max(16, innerHeight - headerH)),
    };
  }

  if (chart.type === "table") {
    const headerH = estimateHeaderHeight(chart.title, null, innerWidth);
    return {
      subtitle: undefined,
      body: buildTableBody(dataset, Math.max(36, innerHeight - headerH)),
    };
  }

  if (isPitchChart(chart.type)) {
    const legendH = chart.type === "shot_map" ? 18 : 0;
    const headerH = estimateHeaderHeight(chart.title, null, innerWidth);
    const plotH = Math.max(48, innerHeight - headerH - legendH);
    const { dataUrl, aspectRatio } = await renderPitchPng(widget, plotH);
    const drawnH = Math.min(plotH, innerWidth / aspectRatio);
    const vPad = Math.max(0, Math.floor((plotH - drawnH) / 2));
    const fig = pngFigure(dataUrl, innerWidth, plotH);
    if (vPad > 0) fig.margin = [0, vPad, 0, 0];
    const body: Content[] = [fig];
    if (chart.type === "shot_map") {
      body.push({
        alignment: "center",
        fontSize: 8.5,
        margin: [0, 4, 0, 0],
        text: SHOT_MAP_LEGEND.flatMap(({ label, color }) => [{ text: "● ", color }, `${label}    `]),
      });
    }
    return { subtitle: undefined, body };
  }

  let subtitle: string | undefined;
  let barWindow: { start: number; end: number } | undefined;

  if (isHorizontalBarChart(chart, dataset) && dataset.rows.length > BARS_PER_PAGE) {
    const total = dataset.rows.length;
    barWindow = { start: Math.max(0, total - BARS_PER_PAGE), end: total };
    subtitle = `Top ${BARS_PER_PAGE} of ${total} · full list follows`;

    const totalParts = Math.ceil(total / BARS_PER_PAGE);
    for (let part = 0; part < totalParts; part++) {
      const end = total - part * BARS_PER_PAGE;
      overflowCharts.push({
        widget,
        barWindow: { start: Math.max(0, end - BARS_PER_PAGE), end },
        part: part + 1,
        totalParts,
      });
    }
  }

  const headerH = estimateHeaderHeight(chart.title, subtitle, innerWidth);
  const plotH = Math.max(48, innerHeight - headerH);
  return { subtitle, body: [pngFigure(renderEChartPng(widget, innerWidth, plotH, barWindow), innerWidth, plotH)] };
}

const ZERO_PADDING_LAYOUT = {
  hLineWidth: () => 0,
  vLineWidth: () => 0,
  paddingLeft: () => 0,
  paddingRight: () => 0,
  paddingTop: () => 0,
  paddingBottom: () => 0,
};

function buildCardPage(cards: CardSpec[], pageBreak: boolean): Content {
  const rects: CanvasRect[] = [];
  const blocks: Content[] = [];

  for (const card of cards) {
    const innerWidth = Math.max(40, card.width - CARD_PAD * 2);
    rects.push({
      type: "rect",
      x: card.left,
      y: card.top,
      w: card.width,
      h: card.height,
      r: 8,
      color: "#ffffff",
      lineColor: CARD_BORDER,
      lineWidth: 0.75,
    });

    const header: Content[] = [
      { text: card.title, fontSize: 11.5, bold: true, color: INK, margin: [0, 0, 0, card.subtitle ? 2 : 6] },
    ];
    if (card.subtitle) {
      header.push({ text: card.subtitle, fontSize: 9, color: MUTED, margin: [0, 0, 0, 6] });
    }

    // Fixed-width zero-padding table constrains text wrapping inside innerWidth at exact card coordinates.
    blocks.push({
      absolutePosition: { x: MARGIN_X + card.left + CARD_PAD, y: GRID_TOP + card.top + CARD_PAD },
      layout: ZERO_PADDING_LAYOUT,
      table: {
        widths: [innerWidth],
        body: [[{ stack: [...header, ...card.body] }]],
      },
    });
  }

  return {
    pageBreak: pageBreak ? "before" : undefined,
    stack: [{ canvas: rects }, ...blocks],
  };
}

function pageHeader(title: string, page: number, total: number): Content {
  return {
    margin: [MARGIN_X, MARGIN_TOP, MARGIN_X, 0],
    columns: [
      { text: title, fontSize: 16, bold: true, color: INK, width: "*" },
      total > 1
        ? {
            text: `${page} / ${total}`,
            fontSize: 9.5,
            color: MUTED,
            alignment: "right",
            width: "auto",
            margin: [12, 5, 0, 0],
          }
        : { text: "", width: "auto" },
    ],
  };
}

export async function downloadDashboardPdf(dashboard: DashboardDetail) {
  const widgets = sortWidgets(dashboard.widgets);
  if (!widgets.length) throw new Error("Dashboard has no pinned charts");

  await document.fonts.ready;

  const pageLayouts = paginateWidgets(widgets);
  const overflowCharts: OverflowChart[] = [];
  const content: Content[] = [];

  for (let pageIdx = 0; pageIdx < pageLayouts.length; pageIdx++) {
    const cards: CardSpec[] = [];
    for (const { widget, top, height } of pageLayouts[pageIdx]) {
      const x = Math.max(0, Math.min(GRID_COLS - 1, widget.x));
      const w = Math.max(1, Math.min(GRID_COLS - x, widget.w));
      const width = w * COL_UNIT + (w - 1) * GRID_GAP;
      const innerWidth = Math.max(40, width - CARD_PAD * 2);
      const innerHeight = Math.max(36, height - CARD_PAD * 2);

      const { subtitle, body } = await renderWidgetContent(widget, innerWidth, innerHeight, overflowCharts);
      cards.push({
        left: x * (COL_UNIT + GRID_GAP),
        top,
        width,
        height,
        title: widget.chart.title,
        subtitle,
        body,
      });
    }
    content.push(buildCardPage(cards, pageIdx > 0));
  }

  const contCardW = (CONTENT_WIDTH - GRID_GAP) / 2;
  const contInnerW = contCardW - CARD_PAD * 2;
  const contInnerH = SAFE_PAGE_HEIGHT - CARD_PAD * 2;

  for (let i = 0; i < overflowCharts.length; i += 2) {
    const pair = [overflowCharts[i], overflowCharts[i + 1]].filter(Boolean);
    const cards: CardSpec[] = pair.map((item, colIdx) => {
      const subtitle = `Part ${item.part} of ${item.totalParts}`;
      const headerH = estimateHeaderHeight(item.widget.chart.title, subtitle, contInnerW);
      const plotH = Math.max(120, contInnerH - headerH);
      return {
        left: colIdx * (contCardW + GRID_GAP),
        top: 0,
        width: contCardW,
        height: SAFE_PAGE_HEIGHT,
        title: item.widget.chart.title,
        subtitle,
        body: [pngFigure(renderEChartPng(item.widget, contInnerW, plotH, item.barWindow), contInnerW, plotH)],
      };
    });
    content.push(buildCardPage(cards, true));
  }

  const definition: TDocumentDefinitions = {
    pageSize: "LETTER",
    pageOrientation: "landscape",
    pageMargins: [MARGIN_X, GRID_TOP, MARGIN_X, MARGIN_BOTTOM],
    info: { title: dashboard.title },
    defaultStyle: { fontSize: 10, color: INK },
    header: (page, total) => pageHeader(dashboard.title, page, total),
    content,
  };

  await pdfMake.createPdf(definition).download(pdfFilename(dashboard.title));
}
