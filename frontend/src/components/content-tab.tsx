"use client";

import { useState } from "react";
import { Copy, PenLine, Check } from "lucide-react";
import { api, ApiError, CONTENT_TYPES, TONES, type ContentResult, type Project } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, Select, Textarea } from "@/components/ui/input";
import { Badge, EmptyState } from "@/components/ui/misc";

export function ContentTab({ project }: { project: Project }) {
  const [form, setForm] = useState({
    content_type: "social_post",
    topic: "",
    tone: "egyptian_arabic",
    extra_instructions: "",
  });
  const [result, setResult] = useState<ContentResult | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  async function generate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    setResult(null);
    try {
      setResult(await api.generateContent(project.id, { ...form, language: "auto" }));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Generation failed");
    } finally {
      setBusy(false);
    }
  }

  function copy() {
    if (!result) return;
    navigator.clipboard.writeText(result.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[360px_1fr]">
      <Card className="h-fit p-5">
        <form onSubmit={generate} className="space-y-4">
          <div className="space-y-1.5">
            <Label>Content type</Label>
            <Select
              options={CONTENT_TYPES}
              value={form.content_type}
              onChange={(e) => setForm({ ...form, content_type: e.target.value })}
            />
          </div>
          <div className="space-y-1.5">
            <Label>Topic / brief *</Label>
            <Input
              required
              value={form.topic}
              onChange={(e) => setForm({ ...form, topic: e.target.value })}
              placeholder="e.g. our launch-week offer"
            />
          </div>
          <div className="space-y-1.5">
            <Label>Tone</Label>
            <Select options={TONES} value={form.tone} onChange={(e) => setForm({ ...form, tone: e.target.value })} />
          </div>
          <div className="space-y-1.5">
            <Label>Extra instructions</Label>
            <Textarea
              value={form.extra_instructions}
              onChange={(e) => setForm({ ...form, extra_instructions: e.target.value })}
              placeholder="Optional — anything specific to include"
            />
          </div>
          <Button type="submit" className="w-full" loading={busy}>
            <PenLine className="h-4 w-4" /> Generate
          </Button>
          {error && <p className="rounded-md bg-bad/10 px-3 py-2 text-xs text-bad">{error}</p>}
        </form>
      </Card>

      <div>
        {result ? (
          <Card className="animate-in p-5">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Badge tone="accent">{result.provider}</Badge>
                <span className="text-xs text-fg-faint">{result.model}</span>
                {result.total_tokens != null && (
                  <span className="text-xs text-fg-faint">· {result.total_tokens} tokens</span>
                )}
              </div>
              <Button size="sm" variant="secondary" onClick={copy}>
                {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
                {copied ? "Copied" : "Copy"}
              </Button>
            </div>
            <div className="whitespace-pre-wrap rounded-md bg-surface-2/40 p-4 text-sm leading-relaxed text-fg">
              {result.content}
            </div>
          </Card>
        ) : (
          <EmptyState
            icon={<PenLine className="h-8 w-8" />}
            title="Your content will appear here"
            hint="Pick a type and tone, add a brief, and the Content agent writes it — brand-aware, in any language."
          />
        )}
      </div>
    </div>
  );
}
