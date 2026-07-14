"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft, Bot, Gauge, Globe, PenLine, Play, Radar, Search, Share2, Video } from "lucide-react";
import { api, ApiError, type CrawlRun, type KeywordCluster, type Project } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";
import { AnalysisReportView } from "@/components/analysis-report";
import { ContentTab } from "@/components/content-tab";
import { VideoTab } from "@/components/video-tab";
import { SocialTab } from "@/components/social-tab";
import { CompetitorTab } from "@/components/competitor-tab";
import { SeoEngineTab } from "@/components/seo-engine-tab";
import { cn } from "@/lib/utils";

type Tab = "analyze" | "seo" | "engine" | "content" | "social" | "video" | "competitors";

export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const [project, setProject] = useState<Project | null>(null);
  const [tab, setTab] = useState<Tab>("analyze");

  useEffect(() => {
    api.getProject(id).then(setProject).catch(() => router.replace("/dashboard"));
  }, [id, router]);

  if (!project) {
    return (
      <div className="flex justify-center py-20">
        <Spinner className="h-6 w-6 text-accent" />
      </div>
    );
  }

  return (
    <div className="animate-in space-y-6">
      <button onClick={() => router.push("/dashboard")} className="flex items-center gap-1.5 text-sm text-fg-muted hover:text-fg">
        <ArrowLeft className="h-4 w-4" /> Projects
      </button>

      <div className="flex items-start gap-4">
        <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-accent-soft">
          <Globe className="h-6 w-6 text-accent" />
        </div>
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{project.name}</h1>
          <p className="text-sm text-fg-muted">{project.website_url || "no website set"}</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {project.industry && <Badge>{project.industry}</Badge>}
            {project.country && <Badge>{project.country}</Badge>}
            {project.competitors.length > 0 && <Badge tone="accent">{project.competitors.length} competitors</Badge>}
          </div>
        </div>
      </div>

      {/* Tabs */}
      <div className="flex gap-1 overflow-x-auto border-b border-border">
        <TabButton icon={<Gauge className="h-4 w-4" />} label="Website Analysis" active={tab === "analyze"} onClick={() => setTab("analyze")} />
        <TabButton icon={<Search className="h-4 w-4" />} label="SEO" active={tab === "seo"} onClick={() => setTab("seo")} />
        <TabButton icon={<Bot className="h-4 w-4" />} label="Autopilot" active={tab === "engine"} onClick={() => setTab("engine")} />
        <TabButton icon={<PenLine className="h-4 w-4" />} label="Content" active={tab === "content"} onClick={() => setTab("content")} />
        <TabButton icon={<Share2 className="h-4 w-4" />} label="Social" active={tab === "social"} onClick={() => setTab("social")} />
        <TabButton icon={<Video className="h-4 w-4" />} label="Video Studio" active={tab === "video"} onClick={() => setTab("video")} />
        <TabButton icon={<Radar className="h-4 w-4" />} label="Competitors" active={tab === "competitors"} onClick={() => setTab("competitors")} />
      </div>

      {tab === "analyze" && <AnalyzeTab project={project} />}
      {tab === "seo" && <SeoTab project={project} />}
      {tab === "engine" && <SeoEngineTab project={project} />}
      {tab === "content" && <ContentTab project={project} />}
      {tab === "social" && <SocialTab project={project} />}
      {tab === "video" && <VideoTab project={project} />}
      {tab === "competitors" && <CompetitorTab project={project} />}
    </div>
  );
}

function TabButton({ icon, label, active, onClick }: { icon: React.ReactNode; label: string; active: boolean; onClick: () => void }) {
  return (
    <button
      onClick={onClick}
      className={cn(
        "flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors -mb-px",
        active ? "border-accent text-accent" : "border-transparent text-fg-muted hover:text-fg",
      )}
    >
      {icon}
      {label}
    </button>
  );
}

function AnalyzeTab({ project }: { project: Project }) {
  const [run, setRun] = useState<CrawlRun | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  const stopPolling = () => {
    if (pollRef.current) clearInterval(pollRef.current);
    pollRef.current = null;
  };

  // load the latest run on mount
  useEffect(() => {
    api.listAnalyses(project.id).then((runs) => {
      if (runs[0]) setRun(runs[0]);
    });
    return stopPolling;
  }, [project.id]);

  const poll = useCallback(
    (crawlId: string) => {
      stopPolling();
      pollRef.current = setInterval(async () => {
        try {
          const updated = await api.getAnalysis(project.id, crawlId);
          setRun(updated);
          if (updated.status === "completed" || updated.status === "failed") {
            stopPolling();
            setBusy(false);
          }
        } catch {
          stopPolling();
          setBusy(false);
        }
      }, 1500);
    },
    [project.id],
  );

  async function start() {
    if (!project.website_url) {
      setError("Add a website URL to this project first.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      const started = await api.startAnalysis(project.id, { max_pages: 15 });
      setRun(started);
      poll(started.id);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to start analysis");
      setBusy(false);
    }
  }

  const running = run?.status === "pending" || run?.status === "running" || busy;

  return (
    <div className="space-y-5">
      <Card className="flex flex-col items-center justify-between gap-4 p-5 sm:flex-row">
        <div>
          <h3 className="font-semibold">Full website audit</h3>
          <p className="text-sm text-fg-muted">
            Crawl the site and score SEO, performance, accessibility & best practices — with a prioritized fix list.
          </p>
        </div>
        <Button onClick={start} loading={running} className="shrink-0">
          {!running && <Play className="h-4 w-4" />}
          {running ? "Analyzing…" : run?.report ? "Re-run analysis" : "Run analysis"}
        </Button>
      </Card>

      {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">{error}</p>}

      {running && (
        <Card className="flex items-center gap-3 p-5">
          <Spinner className="h-5 w-5 text-accent" />
          <div>
            <p className="text-sm font-medium">Crawling {run?.root_url || project.website_url}…</p>
            <p className="text-xs text-fg-muted">
              {run?.status === "running" ? `${run.pages_crawled} pages so far` : "Starting crawler"} — this can take a moment.
            </p>
          </div>
        </Card>
      )}

      {run?.status === "failed" && (
        <p className="rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">Analysis failed: {run.error}</p>
      )}

      {run?.status === "completed" && run.report && (
        <AnalysisReportView report={run.report} exportBase={(f) => api.exportUrl(project.id, run.id, f)} />
      )}

      {!run && !running && (
        <EmptyState icon={<Gauge className="h-8 w-8" />} title="No analysis yet" hint="Run your first audit to see the full report." />
      )}
    </div>
  );
}

function SeoTab({ project }: { project: Project }) {
  const [clusters, setClusters] = useState<KeywordCluster[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listKeywords(project.id).then(setClusters).catch(() => setClusters([]));
  }, [project.id]);

  async function research() {
    setError(null);
    setBusy(true);
    try {
      setClusters(await api.researchKeywords(project.id, { count: 8 }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Keyword research failed");
    } finally {
      setBusy(false);
    }
  }

  const intentTone = (i: string) =>
    ({ transactional: "good", commercial: "accent", informational: "default", navigational: "warn" }[i] ?? "default") as
      | "good"
      | "accent"
      | "default"
      | "warn";

  return (
    <div className="space-y-5">
      <Card className="flex flex-col items-center justify-between gap-4 p-5 sm:flex-row">
        <div>
          <h3 className="font-semibold">Keyword research & clustering</h3>
          <p className="text-sm text-fg-muted">
            AI generates topic clusters by search intent, using your latest crawl as context.
          </p>
        </div>
        <Button onClick={research} loading={busy} className="shrink-0">
          <Search className="h-4 w-4" /> {clusters && clusters.length > 0 ? "Regenerate" : "Research keywords"}
        </Button>
      </Card>

      {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-sm text-bad">{error}</p>}

      {clusters === null ? (
        <div className="flex justify-center py-10">
          <Spinner className="h-6 w-6 text-accent" />
        </div>
      ) : clusters.length === 0 ? (
        <EmptyState icon={<Search className="h-8 w-8" />} title="No keyword clusters yet" hint="Run keyword research to build your topic map." />
      ) : (
        <div className="grid gap-3 sm:grid-cols-2">
          {clusters.map((c) => (
            <Card key={c.id} className="p-4">
              <div className="flex items-start justify-between gap-2">
                <h4 className="font-medium">{c.topic}</h4>
                <Badge tone={intentTone(c.intent)}>{c.intent}</Badge>
              </div>
              {c.suggested_title && <p className="mt-1 text-xs text-fg-muted">💡 {c.suggested_title}</p>}
              <div className="mt-3 flex flex-wrap gap-1.5">
                {c.keywords.slice(0, 8).map((kw, i) => (
                  <span key={i} className="rounded-md bg-surface-2/60 px-2 py-0.5 text-[11px] text-fg-muted">
                    {kw}
                  </span>
                ))}
              </div>
            </Card>
          ))}
        </div>
      )}
    </div>
  );
}
