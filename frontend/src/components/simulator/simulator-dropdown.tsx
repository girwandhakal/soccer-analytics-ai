"use client";

import { useEffect, useId, useRef, useState } from "react";
import { Check, ChevronDown } from "lucide-react";
import { CollapsibleContent, CollapsibleRoot } from "@/components/collapsible-root";
import { cn } from "@/lib/utils";

export function SimulatorDropdown<T extends string>({
  label,
  value,
  items,
  onChange,
  align = "start",
}: {
  label: string;
  value: T | null;
  items: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
  align?: "start" | "end";
}) {
  const [open, setOpen] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const panelId = useId();
  const selected = items.find((item) => item.value === value);

  useEffect(() => {
    if (!open) return;
    function dismissOutside(event: PointerEvent) {
      if (event.target instanceof Node && !container.current?.contains(event.target)) setOpen(false);
    }
    document.addEventListener("pointerdown", dismissOutside);
    return () => document.removeEventListener("pointerdown", dismissOutside);
  }, [open]);

  function closeAndReturnFocus() {
    setOpen(false);
    trigger.current?.focus();
  }

  return (
    <div ref={container} className={cn("relative h-10 shrink-0", selected ? "w-32" : "ml-auto w-40")}>
      <CollapsibleRoot
        open={open}
        onBlur={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape" && open) {
            event.stopPropagation();
            closeAndReturnFocus();
          }
        }}
        className={cn(
          // The outer slot stays fixed while the trigger's own surface grows into the options panel.
          "absolute top-0 max-w-[calc(100vw-2rem)] overflow-hidden border bg-card motion-safe:transition-[width,border-radius,border-color,box-shadow] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)]",
          align === "end" ? "right-0" : "left-0",
          open
            ? "z-30 w-60 rounded-xl border-foreground ring-1 ring-foreground shadow-[0_10px_24px_-6px_rgba(10,10,10,0.14)]"
            : "z-10 w-full rounded-lg border-border shadow-xs hover:border-foreground/40",
        )}
      >
        <button
          ref={trigger}
          type="button"
          aria-controls={panelId}
          aria-expanded={open}
          aria-label={selected ? label + ": " + selected.label : label}
          onClick={() => setOpen(!open)}
          className="flex h-[38px] w-full cursor-pointer items-center justify-between gap-2 px-2.5 text-left text-sm font-medium outline-offset-[-3px]"
        >
          <span className="min-w-0 truncate">{selected?.label ?? label}</span>
          <ChevronDown
            aria-hidden="true"
            className={cn("size-3.5 shrink-0 text-muted-foreground motion-safe:transition-transform", open && "rotate-180")}
          />
        </button>
        <CollapsibleContent
          id={panelId}
          className="h-(--collapsible-panel-height) w-60 max-w-[calc(100vw-2rem)] overflow-hidden motion-safe:transition-[height,opacity] motion-safe:duration-200 motion-safe:ease-[cubic-bezier(0.22,1,0.36,1)] data-starting-style:h-0 data-ending-style:h-0 data-starting-style:opacity-0 data-ending-style:opacity-0"
        >
          <div className="space-y-0.5 border-t border-border p-1.5">
            {items.map((item) => (
              <button
                key={item.value}
                type="button"
                onClick={() => {
                  onChange(item.value);
                  closeAndReturnFocus();
                }}
                className={cn(
                  "flex min-h-9 w-full cursor-pointer items-center justify-between gap-2 rounded-md px-2 text-left text-sm hover:bg-secondary focus-visible:bg-secondary",
                  item.value === value && "bg-secondary font-semibold",
                )}
                aria-pressed={value === null ? undefined : item.value === value}
              >
                {item.label}
                {item.value === value && <Check aria-hidden="true" className="size-3.5 shrink-0" />}
              </button>
            ))}
          </div>
        </CollapsibleContent>
      </CollapsibleRoot>
    </div>
  );
}
