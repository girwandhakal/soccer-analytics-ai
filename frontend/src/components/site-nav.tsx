"use client";

import { LayoutDashboard, MessageSquare } from "lucide-react";
import { cn } from "@/lib/utils";

export type WorkspaceView = "chat" | "dashboard";

const NAV_ITEMS: { view: WorkspaceView; label: string; icon: typeof MessageSquare }[] = [
  { view: "chat", label: "Chat", icon: MessageSquare },
  { view: "dashboard", label: "Dashboard", icon: LayoutDashboard },
];

export function NavPills({
  activeView,
  onSelect,
}: {
  activeView: WorkspaceView;
  onSelect: (view: WorkspaceView) => void;
}) {
  return (
    <nav
      className="flex min-w-0 items-center gap-0.5 rounded-full border border-border/80 bg-card p-1 shadow-2xs sm:gap-1"
      aria-label="Primary"
    >
      {NAV_ITEMS.map((item) => {
        const active = activeView === item.view;
        return (
          <button
            key={item.view}
            type="button"
            onClick={() => onSelect(item.view)}
            aria-current={active ? "page" : undefined}
            className={cn(
              "flex min-h-8 items-center gap-1.5 rounded-full px-2.5 text-xs motion-safe:transition-all motion-safe:duration-150 sm:px-3.5 sm:text-sm",
              active
                ? "bg-secondary text-foreground"
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            <item.icon aria-hidden="true" className="hidden size-3.5 md:block" />
            <span className="inline-grid items-center justify-items-center">
              <span aria-hidden="true" className="invisible col-start-1 row-start-1 font-semibold">
                {item.label}
              </span>
              <span className={cn("col-start-1 row-start-1", active && "font-semibold")}>
                {item.label}
              </span>
            </span>
          </button>
        );
      })}
    </nav>
  );
}
