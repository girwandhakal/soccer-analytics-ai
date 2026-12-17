import type { DashboardWidget } from "@/lib/api";

// US Letter landscape (792 x 612 pt): 36 pt side margins, 72 pt top (header), 40 pt bottom (footer).
export const MARGIN_X = 36;
export const MARGIN_TOP = 30;
export const MARGIN_BOTTOM = 40;
export const CONTENT_WIDTH = 792 - MARGIN_X * 2; // 720 pt
export const GRID_TOP = 72;
export const MAX_PAGE_HEIGHT = 612 - GRID_TOP - MARGIN_BOTTOM; // 500 pt
export const SAFE_PAGE_HEIGHT = MAX_PAGE_HEIGHT - 4; // 496 pt

// 12-column grid matching DashboardView (cols: 12, gap scaled to PDF).
export const GRID_COLS = 12;
export const GRID_GAP = 12;
export const COL_UNIT = (CONTENT_WIDTH - (GRID_COLS - 1) * GRID_GAP) / GRID_COLS; // 49 pt
export const BASE_ROW_UNIT = 26;

export type PlacedWidget = {
  widget: DashboardWidget;
  top: number;
  height: number;
};

export function sortWidgets(widgets: DashboardWidget[]): DashboardWidget[] {
  return [...widgets].sort(
    (a, b) =>
      a.y - b.y ||
      a.x - b.x ||
      a.position - b.position ||
      a.widget_id.localeCompare(b.widget_id),
  );
}

function rowsHeight(rows: number): number {
  return rows * BASE_ROW_UNIT + Math.max(0, rows - 1) * GRID_GAP;
}

/**
 * Place widgets at full scale (BASE_ROW_UNIT) and start a new page whenever
 * a widget's bottom would exceed SAFE_PAGE_HEIGHT.
 */
export function paginateWidgets(widgets: DashboardWidget[]): PlacedWidget[][] {
  const pages: PlacedWidget[][] = [];
  let remaining = sortWidgets(widgets);

  while (remaining.length > 0) {
    const pageTop = remaining[0].y;
    const page: PlacedWidget[] = [];
    const nextRemaining: DashboardWidget[] = [];

    for (let i = 0; i < remaining.length; i++) {
      const widget = remaining[i];
      const h = Math.max(1, widget.h);
      const relTop = widget.y - pageTop;
      const top = relTop * (BASE_ROW_UNIT + GRID_GAP);
      const height = Math.min(SAFE_PAGE_HEIGHT, rowsHeight(h));

      if (page.length === 0 || top + height <= SAFE_PAGE_HEIGHT) {
        page.push({ widget, top, height });
      } else {
        // Stop packing this page on the first overflow so later widgets
        // don't jump ahead of earlier-row widgets onto the previous page.
        nextRemaining.push(...remaining.slice(i));
        break;
      }
    }

    pages.push(page);
    remaining = nextRemaining;
  }

  return pages;
}

export type PdfPageBreak = {
  pageNumber: number;
  y: number;
};

/**
 * Return the grid row `y` where each PDF page ends (for every page that
 * overflows onto a following page), or `[]` if all widgets fit on Page 1.
 */
export function getPdfPageBreaks(widgets: DashboardWidget[]): PdfPageBreak[] {
  if (widgets.length === 0) return [];
  const pages = paginateWidgets(widgets);
  if (pages.length < 2) return [];

  const breaks: PdfPageBreak[] = [];
  for (let i = 0; i < pages.length - 1; i++) {
    const page = pages[i];
    if (page.length === 0) continue;
    breaks.push({
      pageNumber: i + 1,
      y: Math.max(...page.map((p) => p.widget.y + Math.max(1, p.widget.h))),
    });
  }
  return breaks;
}
