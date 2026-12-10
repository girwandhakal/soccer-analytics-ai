import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import * as echarts from "echarts";
import pdfMake from "pdfmake/build/pdfmake";
import pdfFonts from "pdfmake/build/vfs_fonts";
import type { Content, ContentImage, TDocumentDefinitions } from "pdfmake/interfaces";
import { buildChartOption, isHorizontalBarChart } from "@/components/charts/echarts-options";
import { getKpiContent } from "@/components/charts/kpi-card";
import { isPitchChart, PitchChart, SHOT_MAP_LEGEND } from "@/components/charts/pitch-charts";
import type { DashboardDetail, DashboardWidget } from "@/lib/api";

const BARS_PER_PAGE = 14;
const FIGURE_WIDTH = 488;
const FIGURE_HEIGHT = 456;
const INK = "#0f172a";
const MUTED = "#526075";

pdfMake.addVirtualFileSystem(pdfFonts);

function pdfFilename(title: string) {
  const stem = title.normalize("NFC")
    .replace(/[<>:"/\\|?*\p{Cc}\p{Cf}]/gu, "-")
    .trim()
    .replace(/^[.\s-]+|[.\s-]+$/g, "");
  const reserved = /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)/i.test(stem);
  return `${reserved ? `dashboard-${stem}` : stem || "dashboard"}.pdf`;
}

function renderChart(widget: DashboardWidget, barWindow?: { start: number; end: number }) {
  const chart = echarts.init(document.createElement("div"), undefined, {
    renderer: "canvas",
    width: FIGURE_WIDTH,
    height: FIGURE_HEIGHT,
    devicePixelRatio: 1,
  });
  try {
    chart.setOption({
      ...buildChartOption(widget.chart, widget.dataset, barWindow),
      animation: false,
      tooltip: { show: false },
    });
    return chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#fff" });
  } finally {
    chart.dispose();
  }
}

async function renderPitch(widget: DashboardWidget) {
  // A detached root renders the same pitch layers without onscreen CSS animations.
  const host = document.createElement("div");
  const root = createRoot(host);
  let svgUrl: string;
  try {
    flushSync(() => root.render(
      <PitchChart chart={widget.chart} dataset={widget.dataset} secondaryDataset={widget.secondary_dataset ?? undefined} />,
    ));
    const svg = host.querySelector("svg");
    if (!svg) throw new Error("Pitch diagram did not render");
    const { width, height } = svg.viewBox.baseVal;
    svg.setAttribute("width", String(Math.round(2 * FIGURE_HEIGHT * width / height)));
    svg.setAttribute("height", String(2 * FIGURE_HEIGHT));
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
    context.fillStyle = "#fff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(image, 0, 0);
    return canvas.toDataURL("image/png");
  } finally {
    URL.revokeObjectURL(svgUrl);
  }
}

function figure(image: string, maxHeight = 328): ContentImage {
  if (!image.startsWith("data:image/png;base64,")) throw new Error("Chart image did not render");
  return { image, fit: [348, maxHeight], alignment: "center" };
}

export async function downloadDashboardPdf(dashboard: DashboardDetail) {
  const widgets = [...dashboard.widgets].sort((a, b) =>
    a.y - b.y || a.x - b.x || a.position - b.position || a.widget_id.localeCompare(b.widget_id),
  );
  if (!widgets.length) throw new Error("Dashboard has no pinned charts");

  await document.fonts.ready;
  const panels: Content[] = [];
  function addPanel(title: string, subtitle: string | null | undefined, ...body: Content[]) {
    panels.push({
      stack: [
        { text: title, fontSize: 15, bold: true, margin: [0, 0, 0, 5] },
        { text: subtitle || "", color: MUTED, margin: [0, 0, 0, 8] },
        ...body,
      ],
    });
  }

  for (const widget of widgets) {
    const { chart, dataset } = widget;
    if (chart.type === "kpi_card") {
      const kpi = getKpiContent(chart, dataset);
      addPanel(chart.title, kpi.displayedSubtitle, {
        text: `${kpi.formattedValue}${kpi.unitSuffix ? ` ${kpi.unitSuffix}` : ""}`,
        fontSize: 56, bold: true, alignment: "center", margin: [0, 80, 0, 12],
      }, { text: kpi.contextValue ?? "", fontSize: 14, alignment: "center" });
    } else if (isPitchChart(chart.type)) {
      const image = await renderPitch(widget);
      const legend: Content[] = chart.type === "shot_map" ? [{
        alignment: "center",
        margin: [0, 8, 0, 0],
        text: SHOT_MAP_LEGEND.flatMap(({ label, color }) => [{ text: "● ", color }, `${label}     `]),
      }] : [];
      addPanel(chart.title, chart.subtitle, figure(image, 310), ...legend);
    } else {
      const split = isHorizontalBarChart(chart, dataset) && dataset.rows.length > BARS_PER_PAGE;
      const pages = split ? Math.ceil(dataset.rows.length / BARS_PER_PAGE) : 1;
      for (let page = 0; page < pages; page++) {
        // Horizontal categories render bottom-up, so begin with the last rows.
        const end = dataset.rows.length - page * BARS_PER_PAGE;
        const barWindow = split ? { start: Math.max(0, end - BARS_PER_PAGE), end } : undefined;
        const subtitle = split
          ? [chart.subtitle, `Part ${page + 1} of ${pages}`].filter(Boolean).join(" · ")
          : chart.subtitle;
        addPanel(chart.title, subtitle, figure(renderChart(widget, barWindow)));
      }
    }
  }

  const content: Content[] = [];
  for (let index = 0; index < panels.length; index += 2) {
    content.push({
      pageBreak: index ? "before" : undefined,
      stack: [
        { text: dashboard.title, fontSize: 20, bold: true, margin: [0, 0, 0, 22] },
        { columns: [panels[index], panels[index + 1] ?? { text: "" }], columnGap: 24 },
      ],
    });
  }

  const definition: TDocumentDefinitions = {
    pageSize: "LETTER",
    pageOrientation: "landscape",
    pageMargins: 36,
    info: { title: dashboard.title },
    defaultStyle: { fontSize: 11, color: INK },
    footer: (page, total) => total > 1
      ? { text: `${page} / ${total}`, alignment: "right", margin: [36, 8, 36, 0], color: MUTED, fontSize: 10 }
      : null,
    content,
  };

  await pdfMake.createPdf(definition).download(pdfFilename(dashboard.title));
}
