"use client";

import { useCallback, useRef, useState } from "react";
import { ArrowLeftRight, LayoutDashboard, MessageSquare } from "lucide-react";
import { useIsomorphicLayoutEffect } from "@/components/useIsomorphicLayoutEffect";
import { cn } from "@/lib/utils";

export type WorkspaceView = "chat" | "compare" | "dashboard";

const NAV_ITEMS: { view: WorkspaceView; label: string; icon: typeof MessageSquare }[] = [
  { view: "chat", label: "Chat", icon: MessageSquare },
  { view: "compare", label: "Compare", icon: ArrowLeftRight },
  { view: "dashboard", label: "Dashboard", icon: LayoutDashboard },
];

type PillRect = {
  left: number;
  width: number;
};

export function NavPills({
  activeView,
  onSelect,
}: {
  activeView: WorkspaceView;
  onSelect: (view: WorkspaceView) => void;
}) {
  const navRef = useRef<HTMLElement>(null);
  const buttonRefs = useRef<Record<WorkspaceView, HTMLButtonElement | null>>({
    chat: null,
    compare: null,
    dashboard: null,
  });
  const prevViewRef = useRef<WorkspaceView>(activeView);

  const [pillRect, setPillRect] = useState<PillRect | null>(null);
  const [canSlide, setCanSlide] = useState(false);
  const [squashCycle, setSquashCycle] = useState(0);

  const measureActivePill = useCallback(() => {
    const activeButton = buttonRefs.current[activeView];
    if (!activeButton) return;

    const nextLeft = activeButton.offsetLeft;
    const nextWidth = activeButton.offsetWidth;
    setPillRect((prev) =>
      prev && prev.left === nextLeft && prev.width === nextWidth
        ? prev
        : { left: nextLeft, width: nextWidth },
    );
  }, [activeView]);

  useIsomorphicLayoutEffect(() => {
    measureActivePill();

    if (prevViewRef.current !== activeView) {
      prevViewRef.current = activeView;
      setSquashCycle((cycle) => cycle + 1);
    }

    if (!canSlide) {
      // Enable slide transitions only after the initial pill position is committed.
      const frame = requestAnimationFrame(() => setCanSlide(true));
      return () => cancelAnimationFrame(frame);
    }
  }, [activeView, measureActivePill]);

  useIsomorphicLayoutEffect(() => {
    const navEl = navRef.current;
    if (!navEl || typeof ResizeObserver === "undefined") return;

    const observer = new ResizeObserver(() => measureActivePill());
    observer.observe(navEl);
    for (const item of NAV_ITEMS) {
      const btn = buttonRefs.current[item.view];
      if (btn) observer.observe(btn);
    }

    return () => observer.disconnect();
  }, [measureActivePill]);

  return (
    <nav
      ref={navRef}
      className="relative flex min-w-0 items-center gap-0.5 rounded-full border border-border/80 bg-card p-1 shadow-2xs sm:gap-1"
      aria-label="Primary"
    >
      {pillRect && (
        <span
          aria-hidden="true"
          style={{
            width: `${pillRect.width}px`,
            transform: `translateX(${pillRect.left}px)`,
          }}
          className={cn(
            "pointer-events-none absolute top-1 bottom-1 left-0 z-0",
            canSlide &&
              "motion-safe:transition-[transform,width] motion-safe:duration-300 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          )}
        >
          <span
            key={squashCycle}
            className={cn(
              "block h-full w-full rounded-full bg-secondary",
              squashCycle > 0 && "nav-pill-squash",
            )}
          />
        </span>
      )}

      {NAV_ITEMS.map((item) => {
        const active = activeView === item.view;
        return (
          <button
            key={item.view}
            ref={(el) => {
              buttonRefs.current[item.view] = el;
            }}
            type="button"
            onClick={() => onSelect(item.view)}
            aria-current={active ? "page" : undefined}
            className={cn(
              "relative z-10 flex min-h-8 items-center gap-1.5 rounded-full px-2.5 text-xs motion-safe:transition-[color,transform] motion-safe:duration-150 active:scale-[0.97] sm:px-3.5 sm:text-sm",
              active
                ? cn("text-foreground", !pillRect && "bg-secondary")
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
