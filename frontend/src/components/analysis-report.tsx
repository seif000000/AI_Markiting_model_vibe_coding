"use client";

import { AlertTriangle, Download, Link2Off } from "lucide-react";
import { type AnalysisReport } from "@/lib/api";
import { cn, gradeColor, scoreColor } from "@/lib/utils";
import { Card } from "@/components/ui/card";
import { Badge } from "@/components/ui/misc";

const SEV_TONE: Record<string, "bad" | "warn" | "accent" | "default"> = {
  critical: "bad",
  high: "bad",
  medium: "warn",
  low: "default",
};

export function AnalysisReportView({
  report,
  exportBase,
}: {
  report: AnalysisReport;
  exportBase: (format: string) => string;
}) {
  return (
    <div className="space-y-5 animate-in">
      {/* Score hero */}
      <Card className="flex flex-col items-center gap-6 p-6 sm:flex-row">
        <div className="flex items-center gap-5">
          <div className={cn("font-mono text-6xl font-extrabold leading-none", gradeColor(report.grade))}>
            {report.grade}
          </div>
          <div>
            <div className="text-3xl font-bold">
              {report.overall_score}
              <span className="text-lg text-fg-faint">/100</span>
            </div>
            <p className="text-xs text-fg-muted">Overall health · {report.pages_crawled} pages</p>
          </div>
        </div>
        <div className="grid flex-1 grid-cols-2 gap-3 sm:grid-cols-4">
          {Object.entries(report.scores).map(([k, v]) => (
            <div key={k} className="rounded-md border border-border bg-surface-2/50 p-3 text-center">
              <div className={cn("text-xl font-bold", scoreColor(v))}>{v}</div>
              <div className="mt-0.5 text-[10px] uppercase tracking-wide text-fg-faint">{k.replace("_", " ")}</div>
            </div>
          ))}
        </div>
      </Card>

      {/* Export */}
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-xs text-fg-muted">Export report:</span>
        {["html", "md", "json"].map((f) => (
          <a
            key={f}
            href={exportBase(f)}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 rounded-md border border-border bg-surface-2/50 px-2.5 py-1 text-xs text-fg-muted transition-colors hover:border-accent/40 hover:text-fg"
          >
            <Download className="h-3 w-3" /> {f.toUpperCase()}
          </a>
        ))}
      </div>

      {/* Key stats */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <Stat label="Avg load" value={`${report.stats.avg_load_ms ?? 0} ms`} />
        <Stat label="Avg weight" value={`${report.stats.avg_page_kb ?? 0} KB`} />
        <Stat label="Alt missing" value={`${report.stats.images_missing_alt ?? 0}/${report.stats.total_images ?? 0}`} />
        <Stat label="Broken links" value={`${report.stats.broken_links ?? 0}`} />
      </div>

      {/* Issues */}
      <Card className="p-5">
        <div className="mb-4 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 text-warm" />
          <h3 className="font-semibold">Issues found ({report.issues.length})</h3>
        </div>
        {report.issues.length === 0 ? (
          <p className="text-sm text-fg-muted">No issues detected — nice.</p>
        ) : (
          <div className="space-y-2">
            {report.issues.map((issue, i) => (
              <div key={i} className="flex items-start gap-3 rounded-md border border-border bg-surface-2/40 p-3">
                <Badge tone={SEV_TONE[issue.severity] ?? "default"} className="mt-0.5 shrink-0">
                  {issue.severity}
                </Badge>
                <div className="min-w-0">
                  <p className="text-sm font-medium">
                    {issue.title}
                    {issue.count > 1 && <span className="ml-1.5 text-xs text-fg-faint">×{issue.count}</span>}
                  </p>
                  <p className="text-xs text-fg-muted">{issue.detail}</p>
                </div>
                <span className="ml-auto shrink-0 font-mono text-[10px] uppercase text-fg-faint">{issue.category}</span>
              </div>
            ))}
          </div>
        )}
      </Card>

      {/* Broken links */}
      {report.broken_links.length > 0 && (
        <Card className="p-5">
          <div className="mb-3 flex items-center gap-2">
            <Link2Off className="h-4 w-4 text-bad" />
            <h3 className="font-semibold">Broken links ({report.broken_links.length})</h3>
          </div>
          <div className="space-y-1 font-mono text-xs">
            {report.broken_links.slice(0, 15).map((l, i) => (
              <div key={i} className="flex items-center gap-2 text-fg-muted">
                <span className="text-bad">{l.status || "ERR"}</span>
                <span className="truncate">{l.url}</span>
              </div>
            ))}
          </div>
        </Card>
      )}

      <p className="text-center text-[11px] text-fg-faint">
        {String(report.stats.performance_note ?? "")}
      </p>
    </div>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <Card className="p-4">
      <div className="text-lg font-bold tabular-nums">{value}</div>
      <div className="mt-0.5 text-[11px] uppercase tracking-wide text-fg-faint">{label}</div>
    </Card>
  );
}
