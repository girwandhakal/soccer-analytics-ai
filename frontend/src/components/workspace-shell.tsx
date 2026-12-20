"use client";

import { useCallback, useEffect, useState } from "react";
import { AnalystChat } from "@/components/chat/analyst-chat";
import { DashboardView } from "@/components/dashboard/dashboard-view";
import { CompareView } from "@/components/compare/compare-view";
import { XPassSimulator } from "@/components/simulator/xpass-simulator";
import { NavPills, type WorkspaceView } from "@/components/site-nav";
import { cn } from "@/lib/utils";

export function WorkspaceShell({ initialView }: { initialView: WorkspaceView }) {
  const [view, setView] = useState<WorkspaceView>(initialView);
  const [hasVisitedCompare, setHasVisitedCompare] = useState(initialView === "compare");
  const [hasVisitedSimulator, setHasVisitedSimulator] = useState(initialView === "simulator");

  useEffect(() => {
    const onPopState = () => {
      const next: WorkspaceView = window.location.pathname.startsWith("/dashboard")
        ? "dashboard"
        : window.location.pathname.startsWith("/compare")
          ? "compare"
          : window.location.pathname.startsWith("/simulator")
            ? "simulator"
            : "chat";
      setView(next);
      if (next === "compare") setHasVisitedCompare(true);
      if (next === "simulator") setHasVisitedSimulator(true);
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const switchView = useCallback((next: WorkspaceView) => {
    setView(next);
    if (next === "compare") setHasVisitedCompare(true);
    if (next === "simulator") setHasVisitedSimulator(true);
    const targetPath = next === "chat" ? "/" : "/" + next;
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  }, []);

  return (
    <div className="page-top-gradient relative h-full w-full overflow-hidden bg-background">
      <div className="pointer-events-none fixed top-0 right-0 z-40 flex h-14 items-center pr-3 sm:pr-5">
        <div className="pointer-events-auto">
          <NavPills activeView={view} onSelect={switchView} />
        </div>
      </div>

      <div
        aria-hidden={view !== "chat"}
        inert={view !== "chat"}
        className={cn(
          "absolute inset-0 motion-safe:transition-opacity motion-safe:duration-200",
          view === "chat" ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0",
        )}
      >
        <AnalystChat />
      </div>

      <div
        aria-hidden={view !== "compare"}
        inert={view !== "compare"}
        className={cn(
          "absolute inset-0 motion-safe:transition-opacity motion-safe:duration-200",
          view === "compare" ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0",
        )}
      >
        {hasVisitedCompare && <CompareView />}
      </div>

      <div
        aria-hidden={view !== "dashboard"}
        inert={view !== "dashboard"}
        className={cn(
          "absolute inset-0 motion-safe:transition-opacity motion-safe:duration-200",
          view === "dashboard" ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0",
        )}
      >
        <DashboardView
          isVisible={view === "dashboard"}
          onNavigateChat={() => switchView("chat")}
        />
      </div>

      <div
        aria-hidden={view !== "simulator"}
        inert={view !== "simulator"}
        className={cn(
          "absolute inset-0 motion-safe:transition-opacity motion-safe:duration-200",
          view === "simulator" ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0",
        )}
      >
        {hasVisitedSimulator && <XPassSimulator />}
      </div>
    </div>
  );
}
