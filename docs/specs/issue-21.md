# Export custom dashboards as downloadable PDFs

| Field | Value |
|---|---|
| Tracking Issue | [#21](https://github.com/girwandhakal/soccer-analytics-ai/issues/21) |
| Status | `In Progress` |
| References | [ARCHITECTURE.md](../../ARCHITECTURE.md), [AGENTS.md](../../AGENTS.md), [issue-18.md](./issue-18.md), [PR #20](https://github.com/girwandhakal/soccer-analytics-ai/pull/20) |

## 1. Objective
- **Goal:** Add an icon-only **Export PDF** button to the dashboard title row that downloads a print-ready, self-contained PDF faithfully reproducing the user's arranged 12-column dashboard layout, card styling, and visualizations across one or more pages.
- **Why:** Let users save and share curated dashboard analyses offline without rerunning the analyst, adding backend PDF infrastructure, or losing the spatial layout they designed.

## 2. Scope & File Map
- **In scope:**
  - Icon-only **Export PDF** button in the dashboard title row (`44 × 44` CSS px touch target, accessible name, tooltip, loading spinner, live status announcements, and retry on failure).
  - Client-side PDF generation on demand via `pdfmake` (`LETTER` landscape, `36` pt margins, styled dashboard cards, repeating dashboard header, and multi-page footer `page / total`).
  - **12-column grid-faithful layout** using each widget's `x`, `y`, `w`, `h` coordinates, grouped into non-overlapping vertical bands and paginated against a page-height threshold.
  - Per-widget aspect-ratio rendering for all three widget families (`kpi_card`, ECharts charts, and SVG pitch charts including `secondary_dataset` and `shot_map` legend), plus continuation pages for dense horizontal bar charts whose rows exceed their card height.
  - Safe filename generation from the normalized dashboard title (`dashboard.pdf` fallback).
- **Out of scope:**
  - Backend PDF endpoints, database migrations, export storage, or third-party export services.
  - Custom page-size/orientation settings, batch multi-dashboard export, public sharing links, or export history.
  - Exporting workspace navigation, dashboard sidebar, widget drag/resize/delete controls, hover tooltips, or raw-data tables.

| Action | Path | Purpose |
|---|---|---|
| `Modify` | `frontend/package.json`, `frontend/package-lock.json` | Add `pdfmake` and `@types/pdfmake` for client-side PDF assembly. |
| `Modify` | `frontend/src/components/dashboard/dashboard-view.tsx` | Render `DashboardExportButton` in the title row for the loaded `active` dashboard and expose `id="dashboard-export-empty"` in the empty state. |
| `Create` | `frontend/src/components/dashboard/dashboard-export-button.tsx` | Manage export button state (`idle` / `working` / `failed`), duplicate-click guard, on-demand import of `dashboard-pdf.tsx`, and `role="status"` announcements. |
| `Create` | `frontend/src/components/dashboard/dashboard-pdf.tsx` | Group widgets into 12-column vertical bands, paginate bands by height threshold, render styled cards + aspect-matched ECharts/pitch PNGs + KPI/legend text, and trigger `pdfMake.createPdf(...).download(...)`. |
| `Modify` | `frontend/src/components/charts/echarts-options.ts` | Export `isHorizontalBarChart` and add optional `barWindow` slicing with shared full-dataset value-axis bounds for paginated horizontal bar exports. |
| `Modify` | `frontend/src/components/charts/kpi-card.tsx` | Export `getKpiContent` so on-screen KPI cards and PDF KPI panels share identical value, unit, context, and subtitle formatting. |
| `Modify` | `frontend/src/components/charts/pitch-charts.tsx` | Export `isPitchChart` and `SHOT_MAP_LEGEND` for pitch detection and selectable PDF legend rendering. |
| `Reference` | `frontend/src/components/charts/chart-renderer.tsx`, `frontend/src/components/tooltip-icon-button.tsx`, `frontend/src/components/ui/button.tsx` | Confirm chart dispatch rules and reuse existing tooltip/button primitives. |
| `Reference` | `frontend/src/lib/api.ts`, `frontend/src/app/dashboard/page.tsx`, `frontend/src/components/workspace-shell.tsx` | Confirm `DashboardDetail` / `DashboardWidget` contracts and workspace entry points. |

## 3. Verified Baseline & Invariants
- `frontend/src/app/dashboard/page.tsx` mounts `<WorkspaceShell initialView="dashboard" />`, which renders `DashboardView` (`frontend/src/components/dashboard/dashboard-view.tsx`).
- `DashboardView` configures `GridLayout` with `cols: 12`, `rowHeight: 40`, `margin: [16, 16]`, and enforces `widgetSizeLimits` (`kpi_card`: `w` `2–12`, `h` `3–8`; radial/pitch: `w` `4–12`, `h` `7–14`; other charts: `w` `4–12`, `h` `6–16`).
- `DashboardDetail` (`frontend/src/lib/api.ts`) holds `dashboard_id`, `title`, `is_current`, `created_at`, `updated_at`, and `widgets: DashboardWidget[]`.
- Each `DashboardWidget` carries `widget_id`, `position`, `col_span`, `x`, `y`, `w`, `h`, `chart: ChartSpec`, `dataset: DatasetSpec`, and optional `secondary_dataset?: DatasetSpec | null`.
- `DashboardView` keeps `titleDraft` separate from `active.title` until commit and applies local drag/resize updates to `active.widgets` immediately.
- `ChartRenderer` (`frontend/src/components/charts/chart-renderer.tsx`) dispatches `kpi_card` (`KpiCard`), `isPitchChart(chart.type)` (`PitchChart`), and all other chart types (`EChartsSurface`).

## 4. Constraints & Decisions

| Area | Requirement |
|---|---|
| **Placement** | Trailing side of the scrollable dashboard title row in `DashboardView`. Icon-only `TooltipIconButton` (`size-11`, `>= 44 × 44` CSS px) with `aria-label="Export PDF"` and tooltip **Export PDF** (or **Preparing PDF…** while working). |
| **Interaction & A11y** | Omit button while loading or when `active` is `null`. When `active.widgets.length === 0`, set `disabled` and `aria-describedby="dashboard-export-empty"`. On click/Enter/Space, guard against duplicate runs with a ref, show `LoaderCircle`, set `aria-busy` and `aria-disabled`, and announce **Preparing PDF…** in a `role="status"` region. On error, announce **Couldn’t export PDF. Try again.** visibly and restore the button for retry. |
| **Snapshot Isolation** | Pass the loaded `active` `DashboardDetail` snapshot at activation time. Exclude uncommitted `titleDraft` edits. Include locally applied `x`/`y`/`w`/`h` layout coordinates. Switching dashboards mid-export must not alter the in-flight PDF data, title, or filename. |
| **Page Geometry** | US Letter (`LETTER`, `792 × 612` pt) landscape, `36` pt (`0.5` in) left/right/top margins and `40` pt bottom margin (`CONTENT_WIDTH = 720` pt, printable height `536` pt). Reserve `36` pt per page for the dashboard header (`title` + subtle divider/metadata), leaving **`MAX_PAGE_HEIGHT = 500` pt** for the widget grid. Render `page / total` in the bottom margin when `total > 1`. |
| **12-Column Grid Math** | Match `DashboardView`'s 12-column grid with `GRID_GAP = 12` pt: `COL_UNIT = (720 - 11 × 12) / 12 = 49` pt, and `ROW_UNIT = 26` pt. For any widget `(x, y, w, h)`: `left = x × (49 + 12)`, `width = 49 × w + 12 × (w - 1)`, `height = 26 × h + 12 × (h - 1)`. |
| **Band Grouping & Page-Break Threshold** | Sort widgets by `y`, `x`, `position`, `widget_id` (`localeCompare`). Group vertically overlapping widgets (`widget.y < bandBottom`) into self-contained horizontal bands `[bandTop, bandBottom)` so side-by-side widgets of unequal height (e.g., a `w: 6, h: 8` chart beside two stacked `w: 6, h: 4` KPIs) are never split across pages. Compute `bandHeight = (bandBottom - bandTop) × 26 + (bandBottom - bandTop - 1) × 12`. Accumulate bands on the current page while `usedHeight + (pageBands.length > 0 ? 12 : 0) + bandHeight <= 500`; otherwise start a new page (`pageBreak: "before"`). If a single band's `bandHeight > 500`, scale its vertical unit proportionally (`500 / bandHeight`) so the band fits on one page without clipping. |
| **Dashboard Card Styling** | Render each widget inside a rounded card (`r: 8`, `#ffffff` fill, `0.75` pt `#e2e8f0` border, `12` pt internal padding) over a clean page (`#f8fafc` or `#ffffff` background) so the exported PDF reads as a cohesive dashboard rather than unframed figures. Keep card titles, subtitles, KPI values/units/context pills, `SHOT_MAP_LEGEND`, and page numbers as selectable text. |
| **Aspect-Matched Visuals** | Compute each widget's inner plot box (`innerWidth = cardWidth - 24`, `innerHeight = cardHeight - headerHeight - 24 - legendHeight`). Render ECharts via offscreen `canvas` at `(innerWidth, innerHeight)` with `pixelRatio: 2`, `animation: false`, `tooltip: { show: false }`. Render `PitchChart` via detached `createRoot` + `flushSync` + `XMLSerializer` -> `Image` -> `canvas` PNG sized to `2 ×` the pitch SVG aspect ratio, then fit into `[innerWidth, innerHeight]`. Wait for `document.fonts.ready` before building. |
| **Dense Horizontal Bars** | When `isHorizontalBarChart(chart, dataset)` has more rows than fit legibly in its card (`rowsPerCard = Math.max(6, Math.floor((innerHeight - 28) / 18))`), render the top `rowsPerCard` rows in the dashboard card (with a subtle `Showing top k of N · see continuation` subtitle) and append full-width continuation panels (`BARS_PER_PAGE = 14`, `Part k of M`) on trailing pages using `barWindow` and shared full-dataset `min`/`max` value-axis bounds. |
| **Cleanup & Errors** | Unmount detached React roots, dispose ECharts instances, and `URL.revokeObjectURL` SVG blob URLs in `finally` blocks. Treat any missing/invalid PNG data URL or empty widget list as a failed export so no partial file downloads. |
| **Filename** | Normalize `dashboard.title` (`NFC`), replace `[<>:"/\\|?*\p{Cc}\p{Cf}]` with `-`, trim leading/trailing `.`, whitespace, and `-`, prefix `dashboard-` for Windows reserved names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9`, `LPT1`–`LPT9`), fall back to `dashboard`, and append `.pdf`. |
| **Runtime** | Pure browser execution; dynamically `import("./dashboard-pdf")` only when export is triggered. Zero new backend endpoints, migrations, or external services. |

## 5. Implementation Tasks

### Task 1: Shared Chart Export Helpers
- **Target:** `frontend/src/components/charts/echarts-options.ts`, `frontend/src/components/charts/kpi-card.tsx`, `frontend/src/components/charts/pitch-charts.tsx`
- **Requirements:**
  - Export `isHorizontalBarChart(chart, dataset)` and support `barWindow?: { start: number; end: number }` in `buildChartOption` with full-dataset `min`/`max` value-axis bounds so continuation pages share one scale.
  - Export `getKpiContent(chart, dataset)` from `kpi-card.tsx` for shared KPI value, unit, context badge, and subtitle resolution.
  - Export `isPitchChart` and `SHOT_MAP_LEGEND` from `pitch-charts.tsx`.
- **Done check:** TypeScript compiles with no duplicate KPI/chart-option logic between on-screen and PDF renderers.

### Task 2: Grid-Faithful PDF Generator
- **Target:** `frontend/package.json`, `frontend/package-lock.json`, `frontend/src/components/dashboard/dashboard-pdf.tsx`
- **Requirements:**
  - Install `pdfmake` and `@types/pdfmake`, and register `vfs_fonts`.
  - Implement `downloadDashboardPdf(dashboard: DashboardDetail)` with:
    - Deterministic sorting (`y`, `x`, `position`, `widget_id`) and non-overlapping vertical band grouping.
    - Band pagination against `MAX_PAGE_HEIGHT = 500` pt (with proportional vertical scaling if a single band exceeds `500` pt).
    - Dashboard header on each page, `page / total` footer when `total > 1`, and rounded card frames (`r: 8`, `#e2e8f0` border, `12` pt padding) positioned at each widget's exact `(left, top, width, height)`.
    - Aspect-matched ECharts PNG capture (`innerWidth × innerHeight`, `pixelRatio: 2`), detached-root `PitchChart` SVG-to-PNG capture (with `secondary_dataset` and `SHOT_MAP_LEGEND`), KPI card layout (matching `KpiCard` value, unit, subtitle, and context pill), and trailing continuation pages for dense horizontal bar charts.
    - Resource cleanup in `finally` blocks and safe `.pdf` filename sanitization.
- **Done check:** Multi-widget dashboards with mixed widths/heights (e.g., 4 KPIs in a row, wide chart + side-by-side pitch/bar charts, stacked widgets beside a tall chart) preserve their exact grid arrangement across pages with no overlapping cards, clipped labels, blank figures, or extra blank pages.

### Task 3: Export Button & Dashboard Integration
- **Target:** `frontend/src/components/dashboard/dashboard-export-button.tsx`, `frontend/src/components/dashboard/dashboard-view.tsx`
- **Requirements:**
  - Implement `DashboardExportButton` with `size-11`, `aria-label="Export PDF"`, `disabled={!dashboard.widgets.length}`, `aria-describedby="dashboard-export-empty"` when empty, ref-based duplicate-activation lock, dynamic `import("./dashboard-pdf")`, spinner icon + **Preparing PDF…** status, and visible **Couldn’t export PDF. Try again.** error state.
  - Mount `DashboardExportButton` in `DashboardView`'s title row when `!loading && active`, and add `id="dashboard-export-empty"` to the empty-state message.
- **Done check:** Keyboard (`Enter` / `Space`) and pointer activation trigger a single download; switching dashboards mid-export preserves the original dashboard's snapshot/filename; simulated errors show the error message without downloading a file and allow retry.

### Task 4: Static Checks & Visual Inspection
- **Target:** `frontend/`
- **Requirements:**
  - Run `npm run lint`, `npx --no-install tsc --noEmit`, and `npm run build` from `frontend/`.
  - Verify in browser across desktop and mobile widths for current and historical dashboards, empty dashboards, mixed-layout multi-page dashboards, and dense horizontal bar charts; render exported PDF pages to images and inspect at 100% zoom.
- **Done check:** Lint, typecheck, and production build pass with zero errors, and all inspected PDF pages match the user's dashboard layout with no chrome or clipping.

## 6. Acceptance Criteria & Verification
- [ ] **Control & A11y:** Loaded dashboards show an icon-only `Export PDF` button (`>= 44 × 44` CSS px) with visible keyboard focus; `Enter` and `Space` trigger export; preparation spinner and `role="status"` announcements appear during export; empty dashboards disable the button and reference `#dashboard-export-empty`.
- [ ] **Single Download & Filename:** One activation starts one `application/pdf` download in Chromium, Firefox, and Safari, named from the sanitized dashboard title (or `dashboard.pdf` if empty).
- [ ] **Grid-Faithful Layout & Multi-Page Flow:** Widgets preserve their 12-column `(x, y, w, h)` arrangement inside styled dashboard cards; vertically overlapping widgets stay together in one band; bands break cleanly onto additional numbered `LETTER` landscape pages whenever adding a band would exceed `MAX_PAGE_HEIGHT = 500` pt.
- [ ] **Mixed & Dense Fixtures:** ECharts charts, pitch charts (with `secondary_dataset` and `SHOT_MAP_LEGEND`), and KPI cards render at their card's aspect ratio with all titles, axes, legends, and KPI values legible; dense horizontal bar charts that overflow their card height emit labeled `Part k of M` continuation pages with a shared metric scale.
- [ ] **Clean Output & Resilience:** Exported PDFs contain no app chrome, drag handles, scrollbars, blank figures, clipped labels, or trailing blank pages. Simulated export failures produce no file, announce **Couldn’t export PDF. Try again.**, and allow retry. Switching dashboards mid-export does not leak another dashboard's data.
- [ ] **Verification Commands:** From `frontend/`, `npm run lint`, `npx --no-install tsc --noEmit`, and `npm run build` pass cleanly, and all pages of mixed-layout and dense fixture PDFs are visually inspected.
