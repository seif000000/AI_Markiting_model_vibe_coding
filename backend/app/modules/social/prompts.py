"""Pure prompt builders for the Social agent — platform-aware, side-effect-free."""
from __future__ import annotations

from app.infrastructure.models.project import Project

SOCIAL_SYSTEM = (
    "You are a world-class social media strategist and copywriter. You return ONLY "
    "valid JSON in the exact shape requested — no markdown, no commentary. Posts must "
    "be scroll-stopping and native to the platform."
)

# Per-platform voice + constraints.
PLATFORM_GUIDE = {
    "instagram": "Instagram: visual-first, warm and aspirational. 1-3 short paragraphs, 8-15 niche hashtags, emojis welcome.",
    "facebook": "Facebook: conversational, community-driven. Slightly longer is fine, 2-4 hashtags, a clear question or CTA.",
    "tiktok": "TikTok: punchy spoken-style hook in the first line, trend-aware, casual, 3-6 hashtags, strong CTA to watch/follow.",
    "threads": "Threads: witty, text-first, concise and conversational, minimal hashtags (0-3).",
    "x": "X (Twitter): tight and punchy, under ~260 chars, 1-2 hashtags, a hook that earns the click.",
    "linkedin": "LinkedIn: professional, insight-driven, first-person story or lesson, 3-5 hashtags, credible CTA.",
}

SUPPORTED_PLATFORMS = list(PLATFORM_GUIDE)


def _business_block(p: Project) -> str:
    return (
        f"Business: {p.name}\n"
        f"Website: {p.website_url or 'n/a'}\n"
        f"Description: {p.description or 'n/a'}\n"
        f"Industry: {p.industry or 'n/a'}\n"
        f"Country/market: {p.country or 'n/a'}\n"
        f"Target audience: {p.target_audience or 'n/a'}"
    )


def social_posts(p: Project, platform: str, topic: str, tone: str, count: int, language: str) -> str:
    guide = PLATFORM_GUIDE.get(platform, "Native to the platform.")
    return (
        f"{_business_block(p)}\n\n"
        f"PLATFORM: {platform}\n{guide}\n\n"
        f"TOPIC: {topic}\n"
        f"TONE: {tone}\n"
        f"OUTPUT LANGUAGE: {language} (if 'egyptian_arabic', write in Egyptian colloquial Arabic)\n\n"
        f"Write {count} distinct post option(s). For each: a scroll-stopping hook, the full "
        f"caption body, a list of relevant hashtags, a clear CTA, and an image_prompt describing "
        f"the ideal accompanying visual (for an AI image generator).\n\n"
        'Return JSON: {"posts":[{"hook":str,"caption":str,"hashtags":[str],"cta":str,"image_prompt":str}]}'
    )
