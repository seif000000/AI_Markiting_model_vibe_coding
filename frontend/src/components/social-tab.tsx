"use client";

import { useEffect, useState } from "react";
import { Check, Copy, Hash, Share2, Sparkles } from "lucide-react";
import { api, ApiError, PLATFORMS, TONES, type SocialPost, type Project } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Label, Select } from "@/components/ui/input";
import { Badge, EmptyState, Spinner } from "@/components/ui/misc";

export function SocialTab({ project }: { project: Project }) {
  const [platform, setPlatform] = useState("instagram");
  const [topic, setTopic] = useState("");
  const [tone, setTone] = useState("friendly");
  const [posts, setPosts] = useState<SocialPost[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listSocialPosts(project.id).then(setPosts).catch(() => setPosts([]));
  }, [project.id]);

  async function generate(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      const fresh = await api.generateSocial(project.id, { platform, topic, tone, count: 3, language: "auto" });
      setPosts((cur) => [...fresh, ...(cur ?? [])]);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Generation failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <Card className="p-5">
        <form onSubmit={generate} className="grid gap-4 sm:grid-cols-[1fr_1fr_2fr_auto] sm:items-end">
          <div className="space-y-1.5">
            <Label>Platform</Label>
            <Select options={PLATFORMS} value={platform} onChange={(e) => setPlatform(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label>Tone</Label>
            <Select options={TONES} value={tone} onChange={(e) => setTone(e.target.value)} />
          </div>
          <div className="space-y-1.5">
            <Label>Topic *</Label>
            <Input required value={topic} onChange={(e) => setTopic(e.target.value)} placeholder="e.g. our new collection" />
          </div>
          <Button type="submit" loading={busy}>
            <Sparkles className="h-4 w-4" /> Generate
          </Button>
        </form>
        {error && <p className="mt-3 rounded-md bg-bad/10 px-3 py-2 text-xs text-bad">{error}</p>}
      </Card>

      {posts === null ? (
        <div className="flex justify-center py-10">
          <Spinner className="h-6 w-6 text-accent" />
        </div>
      ) : posts.length === 0 ? (
        <EmptyState
          icon={<Share2 className="h-8 w-8" />}
          title="No posts yet"
          hint="Pick a platform and topic — the Social agent writes native posts with hooks, captions, hashtags, CTAs and image prompts."
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {posts.map((p) => (
            <PostCard key={p.id} post={p} />
          ))}
        </div>
      )}
    </div>
  );
}

function PostCard({ post }: { post: SocialPost }) {
  const [copied, setCopied] = useState(false);
  const fullText = [post.hook, post.caption, (post.hashtags ?? []).map((h) => (h.startsWith("#") ? h : `#${h}`)).join(" "), post.cta]
    .filter(Boolean)
    .join("\n\n");

  return (
    <Card className="flex flex-col p-4">
      <div className="mb-2 flex items-center justify-between">
        <Badge tone="accent">{post.platform}</Badge>
        <button
          onClick={() => {
            navigator.clipboard.writeText(fullText);
            setCopied(true);
            setTimeout(() => setCopied(false), 1500);
          }}
          className="inline-flex items-center gap-1 text-xs text-fg-muted hover:text-accent"
        >
          {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      {post.hook && <p className="text-sm font-semibold">{post.hook}</p>}
      <p className="mt-2 whitespace-pre-wrap text-sm text-fg-muted">{post.caption}</p>
      {post.hashtags?.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1">
          {post.hashtags.map((h, i) => (
            <span key={i} className="inline-flex items-center gap-0.5 rounded bg-surface-2/60 px-1.5 py-0.5 text-[11px] text-accent">
              <Hash className="h-2.5 w-2.5" />
              {h.replace(/^#/, "")}
            </span>
          ))}
        </div>
      )}
      {post.cta && <p className="mt-3 text-xs font-medium text-fg">👉 {post.cta}</p>}
      {post.image_prompt && (
        <p className="mt-3 border-t border-border pt-2 text-[11px] italic text-fg-faint">🎨 {post.image_prompt}</p>
      )}
    </Card>
  );
}
