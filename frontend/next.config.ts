import path from "node:path";
import type { NextConfig } from "next";

const apiUrl = process.env.IG_API_URL ?? "http://127.0.0.1:8000";

const config: NextConfig = {
  poweredByHeader: false,
  distDir: process.env.IG_DIST_DIR ?? ".next",
  // For the container: a folder with only what is needed to run.
  output: process.env.IG_STANDALONE === "1" ? "standalone" : undefined,
  // Connection tests and checks on large uploads can outlast the default of 30 seconds.
  experimental: { proxyTimeout: 120_000 },
  turbopack: { root: path.resolve(__dirname) },
  // One origin for pages and API keeps the refresh cookie first-party and avoids CORS.
  rewrites: async () => [{ source: "/api/:path*", destination: `${apiUrl}/api/:path*` }],
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Referrer-Policy", value: "no-referrer" },
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'" },
      ],
    },
  ],
};

export default config;
