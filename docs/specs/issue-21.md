# Export custom dashboards as downloadable PDFs

| Field | Value |
|---|---|
| Tracking Issue | [#21](https://github.com/girwandhakal/soccer-analytics-ai/issues/21) |
| Status | `In Progress` |
| References | [Architecture](../../ARCHITECTURE.md), [Custom dashboards](https://github.com/girwandhakal/soccer-analytics-ai/issues/18), [Workspace and KPI changes](https://github.com/girwandhakal/soccer-analytics-ai/pull/20) |

## 1. Objective

Add an icon-only **Export PDF** button that downloads a readable, self-contained copy of the current or past dashboard the user is viewing. Make the document suitable for sharing and printing.

## 2. Scope & File Map

Export the dashboard title and all pinned visuals with their titles, subtitles where present, labels, legends, and KPI values. Exclude workspace navigation, dashboard history, widget controls, hover state, and separate raw-data tables. Custom page settings, batch export, public sharing, and export history are outside this feature.

| Action | Path | Purpose |
|---|---|---|
| Modify | `frontend/src/components/dashboard/dashboard-view.tsx` | Add the export control to the dashboard title row and capture the selected dashboard state. |
| Create | `frontend/src/components/dashboard/` | Keep document generation, pagination, and the export-only rendering surface together. Name the new files during implementation. |
| Reference | `frontend/src/components/charts/chart-renderer.tsx`, `frontend/src/components/charts/pitch-charts.tsx`, `frontend/src/components/charts/kpi-card.tsx` | Reuse chart rendering rules and KPI content across the dashboard and PDF. Touch shared renderers only where required for export. |
| Reference | `frontend/src/components/ui/button.tsx`, `frontend/src/components/tooltip-icon-button.tsx` | Reuse existing interaction and focus styles. |
| Reference | `frontend/src/lib/api.ts`, `frontend/src/app/dashboard/page.tsx`, `frontend/src/components/workspace-shell.tsx` | Confirm the data contract and both dashboard entry points. |
| Modify if needed | `frontend/package.json`, `frontend/package-lock.json` | Record the selected PDF writer. |

## 3. Verified Baseline & Invariants

- The direct Dashboard page loads `WorkspaceShell`. The shell renders `DashboardView`, which owns the editable dashboard title and drag/resize grid.
- `DashboardDetail` contains the title and widgets. Each `DashboardWidget` has coordinates, a position, a chart spec, a primary dataset, and an optional secondary dataset. Layout changes update the active state before persistence completes.
- The chart dispatcher supports KPI cards, SVG-rendered ECharts charts, and SVG pitch charts. The export must cover all three families without rerunning the analyst or SQL.

## 4. Constraints & Decisions

| Decision | Requirement |
|---|---|
| Placement | Put an icon-only download button at the trailing side of the dashboard title row. The row scrolls with the dashboard. Provide the accessible name and tooltip **Export PDF**, with a touch target of at least 44 × 44 CSS pixels. |
| Interaction | Use a native button with visible keyboard focus. When no dashboard has loaded, omit the action. For a loaded dashboard with no widgets, disable it and show the reason in the empty state. On activation, replace the download icon with a preparation spinner in the button, announce **Preparing PDF…**, and prevent duplicate activation. On failure, announce **Couldn’t export PDF. Try again.** and restore the button. |
| Snapshot | Capture the loaded dashboard ID, title, widgets, and coordinates once on activation. Exclude uncommitted text input drafts. Use the latest layout applied to the view, including a drag or resize that has finished locally. If the user switches dashboards during export, the file still belongs to the originally selected dashboard. |
| PDF layout | Use US Letter landscape, a white background, 0.5-inch margins, and two side-by-side visualization panels per page, flowing to additional pages as needed. Read widgets top to bottom, then left to right by `y` and `x`, with `position` and `widget_id` as tie-breakers. Use the dashboard title on each page and page numbers for multi-page files. Keep a figure and its caption together. |
| Fidelity | Preserve chart data, aspect ratio, series colors, KPI formatting, and content in the optional secondary dataset. Fit every chart to the printable box. For scrollable charts, render the full plot and test dense labels in the proof of concept. Keep headings and page numbers as selectable text. Prefer vector visuals when the writer preserves them, with high-resolution raster capture as a fallback. |
| Download | Produce one `application/pdf` file named from the normalized dashboard title with a `.pdf` extension. Strip path separators and invalid filename characters, and use `dashboard.pdf` if the result is empty. |
| Runtime | Generate in the browser using the existing dashboard snapshot. Load export-only code on demand. Keep the feature independent of new backend endpoints, migrations, export storage, and third-party services. |

## 5. Implementation Tasks

1. **Prove chart fidelity.** Export a dense horizontal bar chart, an SVG pitch chart using a secondary dataset, and a KPI with a long title and Unicode characters. Check labels at 100% zoom and confirm the full figure fits on the page. Use pdfmake to assemble the document. Use high-resolution PNG capture for ECharts and pitch figures so their appearance matches browser rendering, and keep document headings, captions, and KPI values as selectable text. If full-page scaling makes a dense figure unreadable, paginate that chart into labeled continuations with the same metric scale and a deterministic row order. Check the installed framework documentation before implementation.
2. **Build snapshot and page assembly.** Create an export-only presentation driven by the captured widget data. Render figures at controlled printable dimensions, suppress animations and interactions, and wait for fonts and figure rendering to finish. Treat a failed figure as a failed export. Release temporary render nodes and object URLs on success and failure. Verify a fixed fixture generates every widget exactly once, except explicitly continued figures.
3. **Wire the button and download flow.** Use the existing UI primitives in the dashboard title row. Keep each job scoped to its captured dashboard, including the filename and status announcement. Verify keyboard activation, narrow-screen layout, a single download, dashboard switching during export, and retry after a simulated failure.
4. **Add regression checks and inspect output.** Cover deterministic sorting, safe filenames, empty dashboards, and repeat activation during an export. Exercise both dashboard entry paths, current and past dashboards, long titles, dense charts, pitch visuals, and KPI cards. Render each fixture PDF page to an image and inspect it at normal reading size.

## 6. Acceptance Criteria & Verification

- [ ] The selected dashboard exposes an icon-only action with an accessible label and keyboard focus at desktop and mobile widths. Enter and Space start the export. The button itself indicates preparation, and status changes are announced.
- [ ] One activation begins one download in Chromium, Firefox, and Safari, with a valid PDF and a filename based on the selected dashboard. A browser-configured download prompt is acceptable.
- [ ] A mixed fixture with an ECharts chart, a pitch chart, and a KPI yields two numbered pages in grid reading order, with the first two charts on the same page. All titles, axes, legends, and KPI values are visible. A supported dense-chart continuation may add pages while preserving order.
- [ ] The document has no app chrome, drag handles, scrollbars, blank figures, clipped labels, or extra blank pages.
- [ ] An empty dashboard offers an explanation. A simulated generation failure produces no partial file and allows a successful retry.
- [ ] Export performs no dashboard writes or fresh analyst calls. Switching views cannot substitute another dashboard's data.
- [ ] From `frontend`, run `npm run lint`, `npx --no-install tsc --noEmit`, and `npm run build`. Record browser coverage and visually inspect all pages of the mixed and dense fixtures.
