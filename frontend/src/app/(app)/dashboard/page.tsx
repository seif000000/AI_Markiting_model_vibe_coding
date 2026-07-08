"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Globe, Plus, Radar, X } from "lucide-react";
import { api, ApiError, type Project } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, Textarea } from "@/components/ui/input";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";

export default function DashboardPage() {
  const router = useRouter();
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [showForm, setShowForm] = useState(false);

  async function load() {
    try {
      setProjects(await api.listProjects());
    } catch {
      setProjects([]);
    }
  }
  useEffect(() => {
    load();
  }, []);

  return (
    <div className="animate-in space-y-6">
      <div className="flex items-end justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Projects</h1>
          <p className="mt-1 text-sm text-fg-muted">
            Each project is one business. Add its details and let the agents go to work.
          </p>
        </div>
        <Button onClick={() => setShowForm(true)}>
          <Plus className="h-4 w-4" /> New project
        </Button>
      </div>

      {projects === null ? (
        <div className="flex justify-center py-20">
          <Spinner className="h-6 w-6 text-accent" />
        </div>
      ) : projects.length === 0 ? (
        <EmptyState
          icon={<Radar className="h-8 w-8" />}
          title="No projects yet"
          hint="Create your first project — a website URL and a few details are all the agents need to start."
        />
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {projects.map((p) => (
            <Card
              key={p.id}
              onClick={() => router.push(`/projects/${p.id}`)}
              className="cursor-pointer p-5 transition-all hover:border-accent/40 hover:shadow-[0_0_30px_-12px_var(--accent)]"
            >
              <div className="flex items-start justify-between">
                <div className="flex h-10 w-10 items-center justify-center rounded-lg bg-accent-soft">
                  <Globe className="h-5 w-5 text-accent" />
                </div>
                {p.industry && <Badge>{p.industry}</Badge>}
              </div>
              <h3 className="mt-4 font-semibold">{p.name}</h3>
              <p className="mt-1 truncate text-xs text-fg-faint">{p.website_url || "no website set"}</p>
              <p className="mt-2 line-clamp-2 text-sm text-fg-muted">{p.description || "—"}</p>
            </Card>
          ))}
        </div>
      )}

      {showForm && (
        <NewProjectModal
          onClose={() => setShowForm(false)}
          onCreated={(proj) => {
            setShowForm(false);
            router.push(`/projects/${proj.id}`);
          }}
        />
      )}
    </div>
  );
}

function NewProjectModal({ onClose, onCreated }: { onClose: () => void; onCreated: (p: Project) => void }) {
  const [form, setForm] = useState({
    name: "",
    website_url: "",
    description: "",
    industry: "",
    country: "",
    target_audience: "",
    competitors: "",
  });
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
    setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const proj = await api.createProject({
        ...form,
        competitors: form.competitors.split(",").map((s) => s.trim()).filter(Boolean),
      });
      onCreated(proj);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to create project");
      setLoading(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/60 p-4 py-8 backdrop-blur-sm" onClick={onClose}>
      <Card className="my-auto flex max-h-[90vh] w-full max-w-lg flex-col animate-in" onClick={(e) => e.stopPropagation()}>
        <div className="flex shrink-0 items-center justify-between border-b border-border p-5">
          <h2 className="font-semibold">New project</h2>
          <button type="button" onClick={onClose} className="rounded-md p-1 text-fg-muted hover:bg-surface-2 hover:text-fg">
            <X className="h-4 w-4" />
          </button>
        </div>
        <form onSubmit={submit} className="space-y-4 overflow-y-auto p-5">
          <Field label="Business name *">
            <Input required value={form.name} onChange={set("name")} placeholder="Aroma Studios" />
          </Field>
          <Field label="Website URL">
            <Input value={form.website_url} onChange={set("website_url")} placeholder="https://aromastudios.com" />
          </Field>
          <Field label="Description">
            <Textarea value={form.description} onChange={set("description")} placeholder="What does the business do?" />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="Industry">
              <Input value={form.industry} onChange={set("industry")} placeholder="Design" />
            </Field>
            <Field label="Country">
              <Input value={form.country} onChange={set("country")} placeholder="Egypt" />
            </Field>
          </div>
          <Field label="Target audience">
            <Input value={form.target_audience} onChange={set("target_audience")} placeholder="Small businesses, founders" />
          </Field>
          <Field label="Competitors (comma-separated)">
            <Input value={form.competitors} onChange={set("competitors")} placeholder="competitor1.com, competitor2.com" />
          </Field>

          {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-xs text-bad">{error}</p>}

          <div className="flex justify-end gap-2 pt-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={loading}>
              Create project
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1.5">
      <Label>{label}</Label>
      {children}
    </div>
  );
}
