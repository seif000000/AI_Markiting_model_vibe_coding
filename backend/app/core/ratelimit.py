"""In-process per-IP rate limiting — abuse protection for public exposure.

When the app is shared with untrusted people over a tunnel, we don't want one
visitor to be able to brute-force logins, spam account registration, or fire off
a hundred GPU-eating video renders. This is a tiny, dependency-free fixed-window
limiter (no Redis) that's plenty for a single-process deployment.

Three buckets, each a separate 60-second window per client IP:
  • auth       — /auth/* (login/register/refresh): tight, stops brute force.
  • expensive  — POSTs that kick off video/SEO jobs: moderate, protects CPU/GPU.
  • global     — everything else under the API: generous (the UI polls a lot).

Client IP comes from the Cloudflare/proxy header when trust_proxy_headers is on
(so we bucket per real visitor, not per proxy), else the socket peer.
"""
from __future__ import annotations

import time
from typing import Dict, Tuple

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from app.core.config import settings
from app.core.logging import get_logger

logger = get_logger(__name__)

_WINDOW_SECONDS = 60.0
# (ip, bucket) -> (count, window_start_monotonic)
_windows: Dict[Tuple[str, str], Tuple[int, float]] = {}
# Cap memory: prune stale entries when the table grows past this.
_PRUNE_AT = 10_000


def _client_ip(request: Request) -> str:
    """Best real visitor IP. Behind Cloudflare tunnel, cf-connecting-ip is the
    trustworthy source; x-forwarded-for is the fallback (take the left-most hop)."""
    if settings.trust_proxy_headers:
        cf = request.headers.get("cf-connecting-ip")
        if cf:
            return cf.strip()
        xff = request.headers.get("x-forwarded-for")
        if xff:
            return xff.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _bucket_and_limit(request: Request, path: str) -> Tuple[str, int]:
    prefix = settings.api_v1_prefix
    if path.startswith(f"{prefix}/auth"):
        return "auth", settings.rate_limit_auth_per_min
    if request.method == "POST" and ("/video/" in path or "/seo-engine/" in path):
        return "expensive", settings.rate_limit_expensive_per_min
    return "global", settings.rate_limit_global_per_min


def _hit(ip: str, bucket: str, limit: int) -> Tuple[bool, int]:
    """Register one request. Returns (allowed, retry_after_seconds)."""
    now = time.monotonic()
    key = (ip, bucket)
    count, start = _windows.get(key, (0, now))
    if now - start >= _WINDOW_SECONDS:
        count, start = 0, now
    count += 1
    _windows[key] = (count, start)

    if len(_windows) > _PRUNE_AT:
        _prune(now)

    if count > limit:
        retry = max(1, int(_WINDOW_SECONDS - (now - start)))
        return False, retry
    return True, 0


def _prune(now: float) -> None:
    """Drop windows that have fully expired — keeps the table bounded."""
    stale = [k for k, (_, start) in _windows.items() if now - start >= _WINDOW_SECONDS]
    for k in stale:
        _windows.pop(k, None)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if not settings.rate_limit_enabled or request.method == "OPTIONS":
            return await call_next(request)
        path = request.url.path
        # Only limit the JSON API. Static /media, the docs, and the root are free.
        if not path.startswith(settings.api_v1_prefix):
            return await call_next(request)

        bucket, limit = _bucket_and_limit(request, path)
        ip = _client_ip(request)
        allowed, retry = _hit(ip, bucket, limit)
        if not allowed:
            logger.warning("Rate limit hit: ip=%s bucket=%s path=%s", ip, bucket, path)
            return JSONResponse(
                status_code=429,
                content={
                    "error": {
                        "code": "rate_limited",
                        "message": "طلبات كتير في وقت قصير. استنى شوية وحاول تاني.",
                    }
                },
                headers={"Retry-After": str(retry)},
            )
        return await call_next(request)
