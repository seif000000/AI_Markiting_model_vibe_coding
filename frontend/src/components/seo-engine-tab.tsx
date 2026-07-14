"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bot,
  ChevronDown,
  ChevronUp,
  Gauge,
  Play,
  Power,
  Save,
  Sparkles,
  TrendingDown,
  TrendingUp,
} from "lucide-react";
import {
  api,
  ApiError,
  type Project,
  type SeoEngineConfig,
  type SeoEngineRun,
  type SeoEngineRunSummary,
} from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";
import { cn } from "@/lib/utils";

const ACTIVE = (s?: string | null) => s === "pending" || s === "running";
const lines = (s: string) =>
  s
    .split(/[\n,]+/)
    .map((x) => x.trim())
    .filter(Boolean);

export function SeoEngineTab({ project }: { project: Project }) {
  const [config, setConfig] = useState<SeoEngineConfig | null>(null);
  const [runs, setRuns] = useState<SeoEngineRunSummary[]>([]);
  const [latest, setLatest] = useState<SeoEngineRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showSettings, setShowSettings] = useState(false);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPolling = () => {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = null;
  };

  const poll = useCallback(
    (runId: string) => {
      stopPolling();
      pollRef.current = setInterval(async () => {
        try {
          const updated = await api.getSeoEngineRun(project.id, runId);
          setLatest(updated);
          if (updated.status === "completed" || updated.status === "failed") {
            stopPolling();
            setBusy(false);
            api.listSeoEngineRuns(project.id).then(setRuns).catch(() => {});
            api.getSeoEngineConfig(project.id).then(setConfig).catch(() => {});
          }
        } catch {
          stopPolling();
          setBusy(false);
        }
      }, 2000);
    },
    [project.id],
  );

  useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const [cfg, list] = await Promise.all([
          api.getSeoEngineConfig(project.id),
          api.listSeoEngineRuns(project.id),
        ]);
        if (!alive) return;
        setConfig(cfg);
        setRuns(list);
        if (list[0]) {
          const full = await api.getSeoEngineRun(project.id, list[0].id);
          if (!alive) return;
          setLatest(full);
          if (ACTIVE(full.status)) poll(full.id);
        }
      } catch {
        if (alive) setConfig(null);
      }
    })();
    return () => {
      alive = false;
      stopPolling();
    };
  }, [project.id, poll]);

  async function runNow() {
    setError(null);
    setBusy(true);
    try {
      const run = await api.runSeoEngine(project.id);
      setLatest(run);
      poll(run.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to start a cycle");
      setBusy(false);
    }
  }

  async function patchConfig(patch: Partial<SeoEngineConfig>) {
    if (!config) return;
    setError(null);
    try {
      setConfig(await api.updateSeoEngineConfig(project.id, patch));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save settings");
    }
  }

  if (!config) {
    return (
      <div className="flex justify-center py-20">
        <Spinner className="h-6 w-6 text-accent" />
      </div>
    );
  }

  const running = ACTIVE(latest?.status) || busy;
  const report = latest?.status === "completed" ? latest.report : null;

  return (
    <div className="space-y-5">
      {/* Control panel */}
      <Card className="p-5">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex gap-3">
            <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-accent-soft">
              <Bot className="h-6 w-6 text-accent" />
            </div>
            <div>
              <h3 className="font-semibold">SEO / GEO Autopilot</h3>
              <p className="mt-0.5 max-w-xl text-sm text-fg-muted">
                A continuous agent — not a one-shot. Every cycle it re-crawls the site, audits it,
                tracks how well each keyword is optimized, drafts content refreshes, and measures
                whether AI assistants mention your brand (GEO). Turn it on and it keeps working on a
                schedule.
              </p>
            </div>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Button variant={config.enabled ? "ghost" : "primary"} onClick={() => patchConfig({ enabled: !config.enabled })}>
              <Power className="h-4 w-4" />
              {config.enabled ? "Pause" : "Enable"}
            </Button>
            <Button onClick={runNow} loading={running}>
              {!running && <Play className="h-4 w-4" />}
              {running ? "Running…" : "Run now"}
            </Button>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-3 border-t border-border pt-4 text-xs text-fg-muted">
          <Badge tone={config.enabled ? "good" : "default"}>
            {config.enabled ? "● Autopilot ON" : "○ Paused"}
          </Badge>
          <span>Every {config.interval_hours}h</span>
          {config.enabled && config.next_run_at && (
            <span>· Next run {new Date(config.next_run_at).toLocaleString()}</span>
          )}
          {config.last_run_at && <span>· Last run {new Date(config.last_run_at).toLocaleString()}</span>}
          <button
            onClick={() => setShowSettings((s) => !s)}
            className="ml-auto flex items-center gap-1 text-accent hover:underline"
          >
            Settings {showSettings ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        </div>

        {showSettings && <SettingsPanel config={config} onSave={patchConfig} />}
      </Card>

      {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">{error}</p>}

      {/* Live cycle */}
      {running && (
        <Card className="p-5">
          <div className="flex items-center gap-3">
            <Spinner className="h-5 w-5 text-accent" />
            <div className="flex-1">
              <p className="text-sm font-medium">{latest?.stage || "Starting…"}</p>
              <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
                <div
                  className="h-full rounded-full bg-accent transition-all"
                  style={{ width: `${latest?.progress ?? 5}%` }}
                />
              </div>
            </div>
            <span className="text-xs text-fg-muted">{latest?.progress ?? 0}%</span>
          </div>
        </Card>
      )}

      {latest?.status === "failed" && (
        <p className="rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">Last cycle failed: {latest.error}</p>
      )}

      {/* Results */}
      {report ? (
        <ResultsView report={report} runs={runs} />
      ) : (
        !running && (
          <EmptyState
            icon={<Sparkles className="h-8 w-8" />}
            title="No cycle has run yet"
            hint="Hit “Run now” for the first pass, or enable the autopilot and it runs on schedule."
          />
        )
      )}
    </div>
  );
}

// ---------- Settings ----------
function SettingsPanel({
  config,
  onSave,
}: {
  config: SeoEngineConfig;
  onSave: (patch: Partial<SeoEngineConfig>) => Promise<void>;
}) {
  const [interval, setIntervalH] = useState(String(config.interval_hours));
  const [maxPages, setMaxPages] = useState(String(config.max_pages));
  const [target, setTarget] = useState(config.target_url || "");
  const [keywords, setKeywords] = useState((config.keywords || []).join("\n"));
  const [geo, setGeo] = useState((config.geo_queries || []).join("\n"));
  const [autoContent, setAutoContent] = useState(config.auto_content);
  const [saving, setSaving] = useState(false);

  async function save() {
    setSaving(true);
    await onSave({
      interval_hours: Math.max(1, parseInt(interval) || 24),
      max_pages: Math.max(1, Math.min(50, parseInt(maxPages) || 15)),
      target_url: target.trim() || null,
      keywords: lines(keywords),
      geo_queries: lines(geo),
      auto_content: autoContent,
    });
    setSaving(false);
  }

  return (
    <div className="mt-4 grid gap-4 border-t border-border pt-4 sm:grid-cols-2">
      <div className="space-y-1.5">
        <Label>Run every (hours)</Label>
        <Input type="number" min={1} value={interval} onChange={(e) => setIntervalH(e.target.value)} />
      </div>
      <div className="space-y-1.5">
        <Label>Pages to crawl each cycle</Label>
        <Input type="number" min={1} max={50} value={maxPages} onChange={(e) => setMaxPages(e.target.value)} />
      </div>
      <div className="space-y-1.5 sm:col-span-2">
        <Label>Target URL (defaults to the project website)</Label>
        <Input value={target} onChange={(e) => setTarget(e.target.value)} placeholder={config.target_url || "https://…"} />
      </div>
      <div className="space-y-1.5">
        <Label>Target keywords (one per line)</Label>
        <Textarea
          rows={5}
          value={keywords}
          onChange={(e) => setKeywords(e.target.value)}
          placeholder={"cheap books online\nscience fiction books"}
        />
        <p className="text-[11px] text-fg-faint">
          We track how well your best page is optimized for each, over time.
        </p>
      </div>
      <div className="space-y-1.5">
        <Label>GEO questions (one per line — leave empty to auto-generate)</Label>
        <Textarea
          rows={5}
          value={geo}
          onChange={(e) => setGeo(e.target.value)}
          placeholder={"best online bookstore for cheap books\nwho ships books fast in Egypt"}
        />
        <p className="text-[11px] text-fg-faint">
          We ask an AI engine these and check if it mentions your brand.
        </p>
      </div>
      <label className="flex items-center gap-2 text-sm sm:col-span-2">
        <input
          type="checkbox"
          checked={autoContent}
          onChange={(e) => setAutoContent(e.target.checked)}
          className="h-4 w-4 accent-[var(--accent)]"
        />
        Draft content-refresh tasks for weak pages each cycle
      </label>
      <div className="flex justify-end sm:col-span-2">
        <Button onClick={save} loading={saving}>
          <Save className="h-4 w-4" /> Save settings
        </Button>
      </div>
    </div>
  );
}

// ---------- Results ----------
function Delta({ value, unit = "" }: { value?: number | null; unit?: string }) {
  if (value === null || value === undefined || value === 0) return null;
  const up = value > 0;
  return (
    <span className={cn("inline-flex items-center gap-0.5 text-xs font-medium", up ? "text-good" : "text-bad")}>
      {up ? <TrendingUp className="h-3.5 w-3.5" /> : <TrendingDown className="h-3.5 w-3.5" />}
      {up ? "+" : ""}
      {value}
      {unit}
    </span>
  );
}

function ScoreTile({
  label,
  value,
  suffix,
  delta,
  hint,
}: {
  label: string;
  value: string | number | null;
  suffix?: string;
  delta?: number | null;
  hint?: string;
}) {
  return (
    <Card className="p-4">
      <p className="text-xs text-fg-muted">{label}</p>
      <div className="mt-1 flex items-baseline gap-2">
        <span className="text-2xl font-bold tracking-tight">
          {value === null || value === undefined ? "—" : value}
          {value !== null && value !== undefined && suffix ? <span className="text-base text-fg-muted">{suffix}</span> : null}
        </span>
        <Delta value={delta} />
      </div>
      {hint && <p className="mt-1 text-[11px] text-fg-faint">{hint}</p>}
    </Card>
  );
}

function ResultsView({ report, runs }: { report: NonNullable<SeoEngineRun["report"]>; runs: SeoEngineRunSummary[] }) {
  const d = report.deltas || { first_run: true };
  const geo = report.geo || { geo_score: null, mentioned: 0, total: 0, results: [], competitor_hits: {}, engine: "" };
  const scoreColor = (s: number) => (s >= 90 ? "good" : s >= 70 ? "accent" : s >= 55 ? "warn" : "bad");

  return (
    <div className="space-y-5">
      {/* Scorecards */}
      <div className="grid gap-3 sm:grid-cols-3">
        <ScoreTile
          label="Site health"
          value={report.audit.overall_score}
          suffix={report.audit.grade ? ` · ${report.audit.grade}` : ""}
          delta={d.overall_delta}
          hint="SEO + performance + a11y + best-practices"
        />
        <ScoreTile
          label="AI presence (GEO)"
          value={geo.geo_score}
          suffix="%"
          delta={d.geo_delta}
          hint={geo.total ? `Mentioned in ${geo.mentioned}/${geo.total} AI answers` : "Couldn’t measure (LLM unavailable)"}
        />
        <ScoreTile
          label="Keywords tracked"
          value={report.keyword_ranks.length || "—"}
          hint="On-page optimization score each"
        />
      </div>

      {/* Trend */}
      {runs.filter((r) => r.status === "completed").length > 1 && <TrendStrip runs={runs} />}

      {/* Keyword optimization */}
      {report.keyword_ranks.length > 0 && (
        <Card className="p-5">
          <h4 className="font-semibold">Keyword optimization</h4>
          <p className="mt-0.5 text-xs text-fg-muted">
            Free & honest: this is on-page optimization coverage (0–100), not a live Google position
            (that needs a paid rank API). It climbs as you apply the fixes.
          </p>
          <div className="mt-3 space-y-2">
            {report.keyword_ranks.map((k) => (
              <div key={k.keyword} className="rounded-lg border border-border p-3">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-medium">{k.keyword}</span>
                  <Badge tone={scoreColor(k.score)}>{k.score}/100</Badge>
                </div>
                <div className="mt-2 h-1.5 w-full overflow-hidden rounded-full bg-surface-2">
                  <div className="h-full rounded-full bg-accent" style={{ width: `${k.score}%` }} />
                </div>
                <p className="mt-1.5 text-[11px] text-fg-muted">{k.reason}</p>
                {k.page && <p className="truncate text-[11px] text-fg-faint">→ {k.page}</p>}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Content refresh tasks */}
      {report.content_tasks.length > 0 && (
        <Card className="p-5">
          <h4 className="font-semibold">Content refresh tasks</h4>
          <p className="mt-0.5 text-xs text-fg-muted">AI-drafted fixes for the weakest pages this cycle.</p>
          <div className="mt-3 space-y-3">
            {report.content_tasks.map((t, i) => (
              <div key={i} className="rounded-lg border border-border p-3">
                <div className="flex items-start justify-between gap-2">
                  <p className="truncate text-sm font-medium">{t.url}</p>
                  {t.priority != null && <Badge tone={t.priority <= 2 ? "bad" : "warn"}>P{t.priority}</Badge>}
                </div>
                <p className="mt-1 text-xs text-fg-muted">
                  <span className="text-bad">⚠ {t.issue}</span> — {t.action}
                </p>
                {t.new_title && (
                  <p className="mt-2 text-xs">
                    <span className="text-fg-faint">New title: </span>
                    {t.new_title}
                  </p>
                )}
                {t.new_meta && (
                  <p className="text-xs">
                    <span className="text-fg-faint">New meta: </span>
                    {t.new_meta}
                  </p>
                )}
                {t.additions && t.additions.length > 0 && (
                  <ul className="mt-1.5 list-inside list-disc text-[11px] text-fg-muted">
                    {t.additions.map((a, j) => (
                      <li key={j}>{a}</li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* GEO answers */}
      {geo.results && geo.results.length > 0 && (
        <Card className="p-5">
          <h4 className="font-semibold">GEO — do AI assistants mention you?</h4>
          <p className="mt-0.5 text-xs text-fg-muted">
            We asked an AI answer engine buyer-intent questions and checked for your brand.
          </p>
          {Object.keys(geo.competitor_hits || {}).length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1.5">
              <span className="text-[11px] text-fg-faint">Competitors surfacing:</span>
              {Object.entries(geo.competitor_hits).map(([name, n]) => (
                <span key={name} className="rounded-md bg-surface-2/60 px-2 py-0.5 text-[11px] text-fg-muted">
                  {name} ×{n}
                </span>
              ))}
            </div>
          )}
          <div className="mt-3 space-y-2">
            {geo.results.map((r, i) => (
              <div key={i} className="rounded-lg border border-border p-3">
                <div className="flex items-start justify-between gap-2">
                  <span className="text-sm">{r.query}</span>
                  {r.answered ? (
                    <Badge tone={r.mentioned ? "good" : "bad"}>{r.mentioned ? "Mentioned" : "Not mentioned"}</Badge>
                  ) : (
                    <Badge tone="default">No answer</Badge>
                  )}
                </div>
                {r.competitors && r.competitors.length > 0 && (
                  <p className="mt-1 text-[11px] text-fg-faint">They named: {r.competitors.join(", ")}</p>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}

      {/* Top issues from the audit */}
      {report.audit.issues && report.audit.issues.length > 0 && (
        <Card className="p-5">
          <h4 className="font-semibold">Top technical issues</h4>
          <div className="mt-3 space-y-1.5">
            {report.audit.issues.slice(0, 8).map((iss, i) => (
              <div key={i} className="flex items-center gap-2 text-sm">
                <Badge tone={iss.severity === "critical" || iss.severity === "high" ? "bad" : "warn"}>{iss.severity}</Badge>
                <span className="font-medium">{iss.title}</span>
                <span className="text-xs text-fg-muted">×{iss.count}</span>
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  );
}

// A compact bar strip of overall-score across recent completed cycles.
function TrendStrip({ runs }: { runs: SeoEngineRunSummary[] }) {
  const done = runs
    .filter((r) => r.status === "completed")
    .slice(0, 12)
    .reverse();
  const max = Math.max(100, ...done.map((r) => r.overall_score || 0));
  return (
    <Card className="p-5">
      <div className="flex items-center gap-2">
        <Gauge className="h-4 w-4 text-accent" />
        <h4 className="font-semibold">Progress over time</h4>
      </div>
      <div className="mt-3 flex h-24 items-end gap-1.5">
        {done.map((r) => (
          <div key={r.id} className="flex flex-1 flex-col items-center gap-1" title={new Date(r.created_at).toLocaleString()}>
            <div className="flex w-full items-end justify-center" style={{ height: "100%" }}>
              <div
                className="w-full max-w-[28px] rounded-t bg-accent/70"
                style={{ height: `${((r.overall_score || 0) / max) * 100}%` }}
              />
            </div>
            <span className="text-[10px] text-fg-faint">{Math.round(r.overall_score || 0)}</span>
          </div>
        ))}
      </div>
    </Card>
  );
}
