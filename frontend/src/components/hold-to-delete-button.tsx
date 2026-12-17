"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Trash2 } from "lucide-react";
import { cn } from "@/lib/utils";

export const HOLD_DELETE_MS = 1500;

export function HoldToDeleteButton({
  title,
  disabled = false,
  holdMs = HOLD_DELETE_MS,
  onConfirm,
}: {
  title: string;
  disabled?: boolean;
  holdMs?: number;
  onConfirm: () => void;
}) {
  const [progress, setProgress] = useState(0);
  const [holding, setHolding] = useState(false);
  const rafRef = useRef<number | null>(null);
  const startRef = useRef<number>(0);
  const confirmedRef = useRef(false);

  const stopHold = useCallback(() => {
    if (rafRef.current !== null) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = null;
    }
    setHolding(false);
    setProgress(0);
  }, []);

  useEffect(() => stopHold, [stopHold]);

  const startHold = useCallback(() => {
    if (disabled || holding) return;
    confirmedRef.current = false;
    setHolding(true);
    startRef.current = performance.now();

    const tick = (now: number) => {
      const elapsed = now - startRef.current;
      const pct = Math.min(1, elapsed / holdMs);
      setProgress(pct);
      if (pct >= 1) {
        if (!confirmedRef.current) {
          confirmedRef.current = true;
          stopHold();
          onConfirm();
        }
        return;
      }
      rafRef.current = requestAnimationFrame(tick);
    };
    rafRef.current = requestAnimationFrame(tick);
  }, [disabled, holdMs, holding, onConfirm, stopHold]);

  const radius = 9;
  const circumference = 2 * Math.PI * radius;
  const dashOffset = circumference * (1 - progress);

  return (
    <button
      type="button"
      disabled={disabled}
      onPointerDown={(e) => {
        e.stopPropagation();
        if (e.button === 0) startHold();
      }}
      onPointerUp={(e) => {
        e.stopPropagation();
        stopHold();
      }}
      onPointerLeave={stopHold}
      onPointerCancel={stopHold}
      onKeyDown={(e) => {
        if ((e.key === "Enter" || e.key === " ") && !e.repeat) {
          e.preventDefault();
          e.stopPropagation();
          startHold();
        }
      }}
      onKeyUp={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.stopPropagation();
          stopHold();
        }
      }}
      onClick={(e) => e.stopPropagation()}
      aria-label={`Hold to delete ${title}`}
      title={holding ? "Keep holding to delete…" : `Hold to delete ${title}`}
      className={cn(
        "relative flex size-6 shrink-0 items-center justify-center rounded-md text-muted-foreground transition-all duration-150 disabled:pointer-events-none",
        holding
          ? "scale-105 bg-destructive/10 text-destructive opacity-100"
          : "opacity-100 sm:opacity-0 group-hover:opacity-100 group-focus-within:opacity-100 focus-visible:opacity-100 hover:text-destructive",
      )}
    >
      {holding && (
        <svg
          viewBox="0 0 22 22"
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 size-full -rotate-90"
        >
          <circle
            cx="11"
            cy="11"
            r={radius}
            fill="none"
            stroke="currentColor"
            strokeOpacity={0.2}
            strokeWidth={2}
          />
          <circle
            cx="11"
            cy="11"
            r={radius}
            fill="none"
            stroke="currentColor"
            strokeWidth={2}
            strokeLinecap="round"
            strokeDasharray={circumference}
            strokeDashoffset={dashOffset}
          />
        </svg>
      )}
      <Trash2 className="h-3.5 w-3.5" />
    </button>
  );
}
