"use client";

import { useCallback, useRef, useState, type ComponentType } from "react";
import { ArrowLeftRight, Crosshair, LayoutDashboard, MessageSquare } from "lucide-react";
import { useIsomorphicLayoutEffect } from "@/components/useIsomorphicLayoutEffect";
import { cn } from "@/lib/utils";

export type WorkspaceView = "chat" | "compare" | "dashboard" | "simulator";

export type SquashToggleOption<T extends string> = {
  value: T;
  label: string;
  icon?: ComponentType<{ className?: string }>;
};

const NAV_ITEMS: SquashToggleOption<WorkspaceView>[] = [
  { value: "chat", label: "Chat", icon: MessageSquare },
  { value: "compare", label: "Compare", icon: ArrowLeftRight },
  { value: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { value: "simulator", label: "Simulator", icon: Crosshair },
];

type PillRect = {
  left: number;
  width: number;
};

export function SquashPillToggle<T extends string>({
  items,
  value,
  onChange,
  ariaLabel,
  size = "md",
  isPageNav = false,
}: {
  items: readonly SquashToggleOption<T>[];
  value: T;
  onChange: (value: T) => void;
  ariaLabel: string;
  size?: "sm" | "md";
  isPageNav?: boolean;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const buttonRefs = useRef<Partial<Record<T, HTMLButtonElement | null>>>({});
  const prevValueRef = useRef<T>(value);

  const [pillRect, setPillRect] = useState<PillRect | null>(null);
  const [canSlide, setCanSlide] = useState(false);
  const [squashCycle, setSquashCycle] = useState(0);

  const measureActivePill = useCallback(() => {
    const activeButton = buttonRefs.current[value];
    if (!activeButton) return;

    const nextLeft = activeButton.offsetLeft;
    const nextWidth = activeButton.offsetWidth;
    setPillRect((prev) =>
      prev && prev.left === nextLeft && prev.width === nextWidth
        ? prev
        : { left: nextLeft, width: nextWidth },
    );
  }, [value]);

  useIsomorphicLayoutEffect(() => {
    measureActivePill();

    if (prevValueRef.current !== value) {
      prevValueRef.current = value;
      setSquashCycle((cycle) => cycle + 1);
    }

    if (!canSlide) {
      // Enable slide transitions only after the initial pill position is committed.
      const frame = requestAnimationFrame(() => setCanSlide(true));
      return () => cancelAnimationFrame(frame);
    }
  }, [value, measureActivePill]);

  useIsomorphicLayoutEffect(() => {
    const containerEl = containerRef.current;
    if (!containerEl || typeof ResizeObserver === "undefined") return;

    const observer = new ResizeObserver(() => measureActivePill());
    observer.observe(containerEl);
    for (const item of items) {
      const btn = buttonRefs.current[item.value];
      if (btn) observer.observe(btn);
    }

    return () => observer.disconnect();
  }, [items, measureActivePill]);

  const isSmall = size === "sm";

  return (
    <div
      ref={containerRef}
      role={isPageNav ? undefined : "group"}
      aria-label={isPageNav ? undefined : ariaLabel}
      className={cn(
        "relative flex min-w-0 items-center rounded-full border border-input bg-secondary",
        isSmall ? "gap-0.5 p-0.5" : "gap-0.5 p-1 sm:gap-1",
      )}
    >
      {pillRect && (
        <span
          aria-hidden="true"
          style={{
            width: `${pillRect.width}px`,
            transform: `translateX(${pillRect.left}px)`,
          }}
          className={cn(
            "pointer-events-none absolute left-0 z-0",
            isSmall ? "top-0.5 bottom-0.5" : "top-1 bottom-1",
            canSlide &&
              "motion-safe:transition-[transform,width] motion-safe:duration-300 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          )}
        >
          <span
            key={squashCycle}
            className={cn(
              "block h-full w-full rounded-full border-foreground bg-card",
              isSmall ? "border-[1.5px]" : "border-2",
              squashCycle > 0 && "nav-pill-squash",
            )}
          />
        </span>
      )}

      {items.map((item) => {
        const active = value === item.value;
        const Icon = item.icon;
        return (
          <button
            key={item.value}
            ref={(el) => {
              buttonRefs.current[item.value] = el;
            }}
            type="button"
            onClick={() => onChange(item.value)}
            aria-current={isPageNav && active ? "page" : undefined}
            aria-pressed={!isPageNav ? active : undefined}
            className={cn(
              "relative z-10 flex items-center rounded-full motion-safe:transition-[color,transform] motion-safe:duration-150 active:scale-[0.97]",
              isSmall
                ? "min-h-6 gap-1 px-2.5 text-xs"
                : "min-h-8 gap-1.5 px-2.5 text-xs sm:px-3.5 sm:text-sm",
              active
                ? cn(
                    "text-foreground",
                    !pillRect && (isSmall ? "border-[1.5px] border-foreground bg-card" : "border-2 border-foreground bg-card"),
                  )
                : "text-muted-foreground hover:text-foreground",
            )}
          >
            {Icon && (
              <Icon
                aria-hidden="true"
                className={cn("hidden size-3.5 md:block", active && "stroke-[2.25]")}
              />
            )}
            <span className="inline-grid items-center justify-items-center">
              <span aria-hidden="true" className="invisible col-start-1 row-start-1 font-bold">
                {item.label}
              </span>
              <span className={cn("col-start-1 row-start-1", active && "font-bold")}>
                {item.label}
              </span>
            </span>
          </button>
        );
      })}
    </div>
  );
}

export function NavPills({
  activeView,
  onSelect,
}: {
  activeView: WorkspaceView;
  onSelect: (view: WorkspaceView) => void;
}) {
  return (
    <nav aria-label="Primary">
      <SquashPillToggle
        items={NAV_ITEMS}
        value={activeView}
        onChange={onSelect}
        ariaLabel="Primary"
        isPageNav
      />
    </nav>
  );
}
