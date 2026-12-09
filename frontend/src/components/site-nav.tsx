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
    <header className="h-14 bg-primary text-primary-foreground">
      <div className="mx-auto flex h-full max-w-7xl items-center justify-between gap-2 px-2 sm:px-8">
        <Link
          href="/"
          className="flex shrink-0 items-center gap-2 px-1 text-xs font-semibold leading-tight sm:text-sm"
        >
          <CircleDot aria-hidden="true" className="hidden size-5 sm:block" />
          <span>World Cup <span className="block sm:inline">2022</span></span>
        </Link>

        <nav className="flex min-w-0 items-center gap-0.5 sm:gap-1" aria-label="Primary">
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
                  "flex min-h-10 items-center gap-2 rounded-md px-1.5 text-xs motion-safe:transition-colors sm:px-3 sm:text-sm",
                  active
                    ? "bg-primary-foreground font-semibold text-primary"
                    : "hover:bg-primary-foreground/15",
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
