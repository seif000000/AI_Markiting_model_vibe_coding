"use client";

import { useState } from "react";
import { CheckCircle2, Radar, Target, XCircle, Zap } from "lucide-react";
import { api, ApiError, type CompetitorResult, type Project } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";

export function CompetitorTab({ project }: { project: Project }) {
  const [result, setResult] = useState<CompetitorResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function analyze() {
    setError(null);
    setBusy(true);
    try {
      setResult(await api.analyzeCompetitors(project.id, { fetch_sites: true }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Analysis failed");
    } finally {
      setBusy(false);
    }
  }

  const a = result?.analysis;

  return (
    <div className="space-y-5">
      <Card className="flex flex-col items-center justify-between gap-4 p-5 sm:flex-row">
        <div>
          <h3 className="font-semibold">Competitor intelligence</h3>
          <p className="text-sm text-fg-muted">
            Fetches each competitor&apos;s homepage for real signals, then finds gaps and opportunities for you.
            {project.competitors.length === 0 && (
              <span className="text-warm"> Add competitors to this project first.</span>
            )}
          </p>
        </div>
        <Button onClick={analyze} loading={busy} disabled={project.competitors.length === 0} className="shrink-0">
          <Radar className="h-4 w-4" /> Analyze competitors
        </Button>
      </Card>

      {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">{error}</p>}

      {busy && (
        <Card className="flex items-center gap-3 p-5">
          <Spinner className="h-5 w-5 text-accent" />
          <p className="text-sm text-fg-muted">Fetching competitor sites and analyzing…</p>
        </Card>
      )}

      {!result && !busy && (
        <EmptyState
          icon={<Radar className="h-8 w-8" />}
          title="No analysis yet"
          hint="Run an analysis to see how you stack up and where the openings are."
        />
      )}

      {result && a && (
        <div className="space-y-5 animate-in">
          {/* fetched signals */}
          <div className="grid gap-3 sm:grid-cols-2">
            {result.fetched.map((f, i) => (
              <Card key={i} className="p-4">
                <div className="flex items-center gap-2">
                  {f.reachable ? (
                    <CheckCircle2 className="h-4 w-4 text-good" />
                  ) : (
                    <XCircle className="h-4 w-4 text-bad" />
                  )}
                  <span className="truncate text-sm font-medium">{f.competitor}</span>
                </div>
                {f.reachable ? (
                  <div className="mt-2 space-y-1 text-xs text-fg-muted">
                    <p className="truncate">
                      <span className="text-fg-faint">Title:</span> {f.title || "—"}
                    </p>
                    <p className="line-clamp-2">
                      <span className="text-fg-faint">Meta:</span> {f.meta_description || "—"}
                    </p>
                    <p>
                      <span className="text-fg-faint">Words:</span> {f.word_count ?? 0}
                      {f.schema_types && f.schema_types.length > 0 && (
                        <span className="ml-2 text-fg-faint">Schema: {f.schema_types.join(", ")}</span>
                      )}
                    </p>
                  </div>
                ) : (
                  <p className="mt-2 text-xs text-fg-faint">Could not reach this site.</p>
                )}
              </Card>
            ))}
          </div>

          {a.summary && (
            <Card className="p-5">
              <p className="text-sm text-fg">{a.summary}</p>
            </Card>
          )}

          {/* competitor positioning */}
          {a.competitors && a.competitors.length > 0 && (
            <div className="grid gap-3 sm:grid-cols-2">
              {a.competitors.map((c, i) => (
                <Card key={i} className="p-4">
                  <h4 className="font-medium">{c.name}</h4>
                  <p className="mt-1 text-xs text-fg-muted">
                    <span className="text-fg-faint">Positioning:</span> {c.positioning}
                  </p>
                  <p className="mt-1 text-xs text-fg-muted">
                    <span className="text-fg-faint">Focus:</span> {c.content_focus}
                  </p>
                  <Badge tone="good" className="mt-2">
                    💪 {c.strength}
                  </Badge>
                </Card>
              ))}
            </div>
          )}

          {/* opportunities */}
          {a.opportunities && a.opportunities.length > 0 && (
            <Card className="p-5">
              <div className="mb-3 flex items-center gap-2">
                <Target className="h-4 w-4 text-accent" />
                <h3 className="font-semibold">Opportunities for you</h3>
              </div>
              <ul className="space-y-2">
                {a.opportunities.map((o, i) => (
                  <li key={i} className="flex gap-2 text-sm text-fg-muted">
                    <span className="text-accent">▸</span> {o}
                  </li>
                ))}
              </ul>
            </Card>
          )}

          {/* recommended actions */}
          {a.recommended_actions && a.recommended_actions.length > 0 && (
            <Card className="p-5">
              <div className="mb-3 flex items-center gap-2">
                <Zap className="h-4 w-4 text-warm" />
                <h3 className="font-semibold">Recommended actions</h3>
              </div>
              <div className="space-y-2">
                {a.recommended_actions
                  .slice()
                  .sort((x, y) => (x.priority ?? 9) - (y.priority ?? 9))
                  .map((r, i) => (
                    <div key={i} className="flex items-start gap-3 rounded-md border border-border bg-surface-2/40 p-3">
                      <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded bg-accent-soft font-mono text-[11px] text-accent">
                        {r.priority ?? "•"}
                      </span>
                      <div>
                        <p className="text-sm font-medium">{r.action}</p>
                        <p className="text-xs text-fg-muted">{r.why}</p>
                      </div>
                    </div>
                  ))}
              </div>
            </Card>
          )}
        </div>
      )}
    </div>
  );
}
