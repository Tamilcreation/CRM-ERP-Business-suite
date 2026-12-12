import type { NextConfig } from "next";
import { clientEnv } from "./lib/env";

export function buildScriptSrc(isDev: boolean): string {
  return isDev ? "'self' 'unsafe-inline' 'unsafe-eval'" : "'self' 'unsafe-inline'";
}

export function buildCspHeader(isDev: boolean, apiBaseUrl = clientEnv.apiBaseUrl): string {
  const api = new URL(apiBaseUrl);
  if (api.protocol !== "http:" && api.protocol !== "https:") {
    throw new Error("NEXT_PUBLIC_API_BASE_URL must use HTTP or HTTPS.");
  }
  return `default-src 'self'; script-src ${buildScriptSrc(isDev)}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self' ${api.origin}; frame-ancestors 'none'; base-uri 'self'; form-action 'self';`;
}

const isDev = process.env.NODE_ENV === "development";

const SECURITY_HEADERS = [
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=()",
  },
  {
    key: "Content-Security-Policy",
    value: buildCspHeader(isDev),
  },
];

const nextConfig: NextConfig = {
  output: "standalone",
  poweredByHeader: false,
  reactStrictMode: true,
  pageExtensions: isDev ? ["dev.tsx", "tsx", "ts", "jsx", "js"] : ["tsx", "ts", "jsx", "js"],
  async headers() {
    return [
      {
        source: "/(.*)",
        headers: SECURITY_HEADERS,
      },
    ];
  },
};

export default nextConfig;
