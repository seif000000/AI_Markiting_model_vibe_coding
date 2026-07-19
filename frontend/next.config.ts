import type { NextConfig } from "next";

// Single-origin proxy so ONE public tunnel can serve the whole app.
//
// In production (behind a Cloudflare tunnel) the browser only ever talks to the
// Next.js server. Calls to `/api/*` and `/media/*` are transparently proxied to
// the FastAPI backend on localhost — so the backend never has to be exposed to
// the internet, there's no CORS, and only one HTTPS link needs sharing.
//
// The frontend calls the API with a RELATIVE base ("/api/v1") in production
// (see .env.production) which lands here and gets forwarded. In dev it talks to
// localhost:8000 directly, so these rewrites are harmless there.
const BACKEND = process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:8000";

const nextConfig: NextConfig = {
  // The proxy caps forwarded request bodies at 10MB by default, which kills
  // video uploads. Raise it so captioning real videos works through the tunnel.
  // (Note: free Cloudflare quick-tunnels still cap uploads at ~100MB on their
  // side — bigger videos only work on the local http://localhost:3000.)
  experimental: {
    proxyClientMaxBodySize: "1gb",
  },
  async rewrites() {
    // `beforeFiles` runs the proxy BEFORE Next's own routing. This matters for
    // `/api/*`: Next reserves that prefix for route handlers and would 404 it
    // before a plain (afterFiles) rewrite ever runs. beforeFiles wins first.
    return {
      beforeFiles: [
        { source: "/api/:path*", destination: `${BACKEND}/api/:path*` },
        { source: "/media/:path*", destination: `${BACKEND}/media/:path*` },
      ],
    };
  },
};

export default nextConfig;
