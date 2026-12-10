"use client";

import { useCallback, useEffect, useState } from "react";
import { CircleDot } from "lucide-react";
import { AnalystChat } from "@/components/chat/analyst-chat";
import { DashboardView } from "@/components/dashboard/dashboard-view";
import { NavPills, type WorkspaceView } from "@/components/site-nav";
import { cn } from "@/lib/utils";

export function WorkspaceShell({ initialView }: { initialView: WorkspaceView }) {
  const [view, setView] = useState<WorkspaceView>(initialView);

  useEffect(() => {
    const onPopState = () => {
      setView(window.location.pathname.startsWith("/dashboard") ? "dashboard" : "chat");
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const switchView = useCallback((next: WorkspaceView) => {
    setView(next);
    const targetPath = next === "dashboard" ? "/dashboard" : "/";
    if (window.location.pathname !== targetPath) {
      window.history.pushState(null, "", targetPath);
    }
  }, []);

  return (
    <div className="relative h-full w-full overflow-hidden">
      <div className="pointer-events-none fixed top-0 right-0 z-40 flex h-14 items-center pr-3 sm:pr-5">
        <div className="pointer-events-auto">
          <NavPills activeView={view} onSelect={switchView} />
        </div>
      </div>

      <div
        aria-hidden={view !== "chat"}
        className={cn(
          "absolute inset-0 flex flex-col motion-safe:transition-opacity motion-safe:duration-200",
          view === "chat" ? "z-10 opacity-100" : "pointer-events-none z-0 opacity-0",
        )}
      >
        <header className="flex h-14 shrink-0 items-center pl-3 pr-3 sm:pr-5">
          <button
            type="button"
            onClick={() => switchView("chat")}
            className="group flex shrink-0 items-center gap-2.5 text-xs font-semibold tracking-tight text-foreground sm:text-sm"
          >
            <span className="flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-2xs motion-safe:transition-transform motion-safe:duration-200 group-hover:motion-safe:scale-105">
              <CircleDot
                aria-hidden="true"
                className="size-4 motion-safe:transition-transform motion-safe:duration-300 group-hover:motion-safe:rotate-45"
              />
            </span>
            <span>
              World Cup <span className="font-medium text-muted-foreground">2022</span>
            </span>
          </button>
        </header>
        <div className="min-h-0 flex-1">
          <AnalystChat />
        </div>
      </div>

      <div
        aria-hidden={view !== "dashboard"}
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
    </div>
  );
}
