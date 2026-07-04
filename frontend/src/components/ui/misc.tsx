import * as React from "react";
import { cn } from "@/lib/utils";

export function Badge({
  className,
  tone = "default",
  ...props
}: React.HTMLAttributes<HTMLSpanElement> & { tone?: "default" | "accent" | "good" | "warn" | "bad" }) {
  const tones = {
    default: "bg-surface-2 text-fg-muted border-border",
    accent: "bg-accent-soft text-accent border-accent/30",
    good: "bg-good/10 text-good border-good/30",
    warn: "bg-warnc/10 text-warnc border-warnc/30",
    bad: "bg-bad/10 text-bad border-bad/30",
  }[tone];
  return (
    <span
      className={cn("inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-xs font-medium", tones, className)}
      {...props}
    />
  );
}

export function Spinner({ className }: { className?: string }) {
  return <span className={cn("spin inline-block rounded-full border-2 border-current border-t-transparent", className)} />;
}

export function EmptyState({ icon, title, hint }: { icon?: React.ReactNode; title: string; hint?: string }) {
  return (
    <div className="flex flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-border py-16 text-center">
      {icon && <div className="text-fg-faint">{icon}</div>}
      <p className="text-sm font-medium text-fg">{title}</p>
      {hint && <p className="max-w-sm text-xs text-fg-muted">{hint}</p>}
    </div>
  );
}
