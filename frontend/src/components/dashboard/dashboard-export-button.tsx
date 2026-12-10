"use client";

import { useRef, useState } from "react";
import { Download, LoaderCircle } from "lucide-react";
import { TooltipIconButton } from "@/components/tooltip-icon-button";
import type { DashboardDetail } from "@/lib/api";

export function DashboardExportButton({ dashboard }: { dashboard: DashboardDetail }) {
  const exporting = useRef(false);
  const [status, setStatus] = useState<"idle" | "working" | "failed">("idle");

  async function handleExport() {
    if (exporting.current || dashboard.widgets.length === 0) return;
    exporting.current = true;
    setStatus("working");
    try {
      const { downloadDashboardPdf } = await import("./dashboard-pdf");
      await downloadDashboardPdf(dashboard);
      setStatus("idle");
    } catch (error) {
      console.error("Dashboard PDF export failed:", error);
      setStatus("failed");
    } finally {
      exporting.current = false;
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-2">
      <TooltipIconButton
        type="button"
        tooltip={status === "working" ? "Preparing PDF…" : "Export PDF"}
        aria-label="Export PDF"
        aria-busy={status === "working" || undefined}
        className="size-11 text-muted-foreground hover:text-foreground"
        disabled={!dashboard.widgets.length}
        aria-describedby={!dashboard.widgets.length ? "dashboard-export-empty" : undefined}
        aria-disabled={status === "working" || undefined}
        onClick={handleExport}
      >
        {status === "working"
          ? <LoaderCircle aria-hidden="true" className="motion-safe:animate-spin" />
          : <Download aria-hidden="true" />}
      </TooltipIconButton>
      <span role="status" className={status === "failed" ? "text-sm text-destructive" : "sr-only"}>
        {status === "working" && "Preparing PDF…"}
        {status === "failed" && "Couldn’t export PDF. Try again."}
      </span>
    </div>
  );
}
