"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { CircleDot, LayoutList, MessageSquare, Shirt, Users } from "lucide-react";
import { cn } from "@/lib/utils";

const NAV_ITEMS = [
  { href: "/", label: "Chat", icon: MessageSquare },
  { href: "/players", label: "Players", icon: Users },
  { href: "/teams", label: "Teams", icon: Shirt },
  { href: "/matches", label: "Matches", icon: LayoutList },
];

export function SiteNav() {
  const pathname = usePathname();

  return (
    <header className="sticky top-0 z-40 h-14 border-b border-border/80 bg-background/85 text-foreground backdrop-blur-md">
      <div className="mx-auto flex h-full max-w-7xl items-center justify-between gap-2 px-3 sm:px-8">
        <Link
          href="/"
          className="group flex shrink-0 items-center gap-2.5 px-1 text-xs font-semibold tracking-tight text-foreground sm:text-sm"
        >
          <span className="flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground shadow-2xs motion-safe:transition-transform motion-safe:duration-200 group-hover:motion-safe:scale-105">
            <CircleDot aria-hidden="true" className="size-4 motion-safe:transition-transform motion-safe:duration-300 group-hover:motion-safe:rotate-45" />
          </span>
          <span>
            World Cup <span className="text-muted-foreground font-medium">2022</span>
          </span>
        </Link>

        <nav
          className="flex min-w-0 items-center gap-0.5 rounded-full border border-border/80 bg-secondary/70 p-1 sm:gap-1"
          aria-label="Primary"
        >
          {NAV_ITEMS.map((item) => {
            const active =
              item.href === "/"
                ? pathname === "/"
                : pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={cn(
                  "flex min-h-8 items-center gap-1.5 rounded-full px-2.5 text-xs motion-safe:transition-all sm:px-3.5 sm:text-sm",
                  active
                    ? "bg-card font-semibold text-foreground shadow-2xs"
                    : "text-muted-foreground hover:text-foreground",
                )}
              >
                <item.icon aria-hidden="true" className="hidden size-3.5 md:block" />
                {item.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
