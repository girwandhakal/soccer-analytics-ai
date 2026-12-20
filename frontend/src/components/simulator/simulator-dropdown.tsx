"use client";

import { Select } from "@base-ui/react/select";
import { Check, ChevronDown } from "lucide-react";
import { cn } from "@/lib/utils";

export function SimulatorDropdown<T extends string>({
  label,
  value,
  items,
  onChange,
}: {
  label: string;
  value: T | null;
  items: readonly { value: T; label: string }[];
  onChange: (value: T) => void;
}) {
  const selected = items.find((item) => item.value === value);

  return (
    <Select.Root<T> items={items} value={value} onValueChange={(next) => next !== null && onChange(next)}>
      <Select.Trigger
        aria-label={selected ? label + ": " + selected.label : label}
        className={cn(
          "group relative flex min-w-0 cursor-pointer items-center justify-between gap-1 bg-card px-2 text-left text-sm font-medium text-foreground hover:bg-secondary/70 data-popup-open:bg-secondary focus-visible:z-10 sm:px-3",
          selected ? "min-h-12" : "min-h-10 rounded-lg border border-border shadow-xs",
        )}
      >
        <span className="min-w-0">
          {selected && <span className="block truncate text-[11px] leading-4 text-muted-foreground">{label}</span>}
          <Select.Value placeholder={label} className="block truncate" />
        </span>
        <Select.Icon className="shrink-0 text-muted-foreground motion-safe:transition-transform group-data-popup-open:rotate-180">
          <ChevronDown aria-hidden="true" className="size-3.5" />
        </Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Positioner
          align="start"
          sideOffset={4}
          alignItemWithTrigger={false}
          className="z-50"
        >
          <Select.Popup
            className="w-max min-w-[var(--anchor-width)] max-w-[var(--available-width)] origin-(--transform-origin) rounded-lg border border-border bg-popover p-1 text-popover-foreground shadow-md motion-safe:transition-[transform,opacity] motion-safe:duration-150 motion-safe:data-starting-style:scale-y-90 motion-safe:data-ending-style:scale-y-90 motion-safe:data-starting-style:opacity-0 motion-safe:data-ending-style:opacity-0"
          >
            <Select.List className="max-h-[min(16rem,var(--available-height))] overflow-y-auto">
              {items.map((item) => (
                <Select.Item
                  key={item.value}
                  value={item.value}
                  className="flex min-h-9 cursor-pointer items-center justify-between gap-3 rounded-md px-2.5 py-1.5 text-sm outline-none data-highlighted:bg-accent data-selected:font-semibold"
                >
                  <Select.ItemText>{item.label}</Select.ItemText>
                  <Select.ItemIndicator className="shrink-0">
                    <Check aria-hidden="true" className="size-3.5" />
                  </Select.ItemIndicator>
                </Select.Item>
              ))}
            </Select.List>
          </Select.Popup>
        </Select.Positioner>
      </Select.Portal>
    </Select.Root>
  );
}
