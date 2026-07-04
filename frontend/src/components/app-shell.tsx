"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import {
  LayoutDashboard, Search, PenLine, Share2, Video, Radar,
  Sparkles, LogOut, Circle, CheckCircle2,
} from "lucide-react";
import { useAuth } from "@/lib/auth";
import { api, type ProviderHealth } from "@/lib/api";
import { cn } from "@/lib/utils";
import { Spinner } from "@/components/ui/misc";

const NAV = [
  { href: "/dashboard", label: "Projects", icon: LayoutDashboard, live: true, inProject: false },
  { href: "/dashboard", label: "SEO", icon: Search, live: false, inProject: true },
  { href: "/dashboard", label: "Content", icon: PenLine, live: false, inProject: true },
  { href: "#social", label: "Social", icon: Share2, live: false, inProject: false },
  { href: "/dashboard", label: "Video Studio", icon: Video, live: false, inProject: true },
  { href: "#competitors", label: "Competitors", icon: Radar, live: false, inProject: false },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const { user, loading, logout } = useAuth();
  const router = useRouter();
  const pathname = usePathname();
  const [health, setHealth] = useState<ProviderHealth | null>(null);

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  useEffect(() => {
    if (user) api.providersHealth().then(setHealth).catch(() => {});
  }, [user]);

  if (loading || !user) {
    return (
      <div className="flex min-h-screen items-center justify-center">
        <Spinner className="h-6 w-6 text-accent" />
      </div>
    );
  }

  return (
    <div className="flex min-h-screen">
      {/* Sidebar */}
      <aside className="fixed inset-y-0 left-0 hidden w-60 flex-col border-r border-border bg-surface/60 backdrop-blur-sm lg:flex">
        <div className="flex h-14 items-center gap-2 border-b border-border px-5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-accent-soft">
            <Sparkles className="h-4 w-4 text-accent" />
          </div>
          <span className="text-sm font-semibold tracking-tight">AI Marketing OS</span>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV.map((item) => {
            const reachable = item.live || item.inProject;
            const isActive = item.href === "/dashboard" && item.label === "Projects" && pathname.startsWith("/dashboard");
            const Icon = item.icon;
            return (
              <Link
                key={item.label}
                href={reachable ? item.href : "#"}
                aria-disabled={!reachable}
                title={item.inProject ? "Open a project to use this" : undefined}
                className={cn(
                  "flex items-center justify-between rounded-md px-3 py-2 text-sm transition-colors",
                  isActive ? "bg-accent-soft text-accent" : "text-fg-muted hover:bg-surface-2 hover:text-fg",
                  !reachable && "cursor-not-allowed opacity-50 hover:bg-transparent hover:text-fg-muted",
                )}
              >
                <span className="flex items-center gap-3">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.inProject && <span className="text-[9px] uppercase tracking-wide text-fg-faint">project</span>}
                {!reachable && <span className="text-[10px] uppercase tracking-wide text-fg-faint">soon</span>}
              </Link>
            );
          })}
        </nav>

        {/* provider status */}
        <div className="border-t border-border p-3">
          <p className="mb-2 px-2 text-[10px] font-mono uppercase tracking-wider text-fg-faint">AI providers</p>
          <div className="space-y-1 px-2">
            {health?.providers.map((p) => (
              <div key={p.name} className="flex items-center gap-2 text-xs text-fg-muted">
                {p.available ? (
                  <CheckCircle2 className="h-3 w-3 text-good" />
                ) : (
                  <Circle className="h-3 w-3 text-fg-faint" />
                )}
                <span className="font-mono">{p.name}</span>
                {health.default === p.name && <span className="text-[9px] text-accent">default</span>}
              </div>
            )) ?? <p className="px-0 text-xs text-fg-faint">checking…</p>}
          </div>
        </div>

        <div className="border-t border-border p-3">
          <div className="flex items-center justify-between px-2">
            <div className="min-w-0">
              <p className="truncate text-xs font-medium text-fg">{user.full_name || user.email}</p>
              <p className="truncate text-[11px] text-fg-faint">{user.email}</p>
            </div>
            <button onClick={logout} className="rounded-md p-1.5 text-fg-muted hover:bg-surface-2 hover:text-bad" title="Sign out">
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main */}
      <div className="flex-1 lg:pl-60">
        <main className="mx-auto max-w-6xl px-5 py-8">{children}</main>
      </div>
    </div>
  );
}
