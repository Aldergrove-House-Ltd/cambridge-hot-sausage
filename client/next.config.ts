import type { NextConfig } from "next";
import createNextIntlPlugin from "next-intl/plugin";

const withNextIntl = createNextIntlPlugin("./i18n/request.ts");

const API_URL = process.env.INTERNAL_API_URL || "http://localhost:8000";
const isDev = process.env.NODE_ENV !== "production";

/**
 * Content-Security-Policy. Next.js inlines bootstrap scripts, so script-src
 * keeps 'unsafe-inline' (a nonce-based policy would make every page
 * dynamic). The rest still matters: no plugins, no <base> hijacking, no
 * framing, forms only post here, and images/connections only go to the
 * hosts the site actually uses (map tiles, Google review avatars, media
 * storage).
 */
const CSP = [
  "default-src 'self'",
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  [
    "img-src 'self' data: blob:",
    "https://*.tile.openstreetmap.fr",
    "https://*.googleusercontent.com",
    "https://res.cloudinary.com",
    "https://*.storageapi.dev",
    "https://www.hotsausagecompany.com",
    ...(isDev ? ["http://localhost:*"] : []),
  ].join(" "),
  "font-src 'self' data:",
  `connect-src 'self'${isDev ? " ws: wss:" : ""}`,
  "media-src 'self'",
  "worker-src 'self' blob:",
  "object-src 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "frame-ancestors 'none'",
].join("; ");

/** For uploaded files: images display, nothing in them can run. */
const MEDIA_CSP = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox";

const SECURITY_HEADERS = [
  { key: "Content-Security-Policy", value: CSP },
  { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
  { key: "Cross-Origin-Opener-Policy", value: "same-origin" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  {
    key: "Permissions-Policy",
    value: "camera=(), microphone=(), geolocation=(self), interest-cohort=()",
  },
  { key: "X-DNS-Prefetch-Control", value: "on" },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  skipTrailingSlashRedirect: true,
  output: "standalone",
  poweredByHeader: false,
  // Lets the end-to-end suite build into its own folder without touching
  // the dev server's .next (see e2e/README.md).
  distDir: process.env.NEXT_DIST_DIR || ".next",
  experimental: {
    // Requests proxied to Django through the rewrites below are buffered up
    // to this size and silently cut off beyond it (default 10 MB), which
    // broke gallery uploads between 10 and 20 MB.
    proxyClientMaxBodySize: "25mb",
  },
  images: {
    remotePatterns: [
      { protocol: "https", hostname: "res.cloudinary.com" },
      { protocol: "https", hostname: "**.storageapi.dev" },
      { protocol: "https", hostname: "www.hotsausagecompany.com" },
      // Only in development: in production the image optimiser must not be
      // usable to fetch arbitrary services on the server's own localhost.
      ...(isDev ? [{ protocol: "http" as const, hostname: "localhost" }] : []),
    ],
  },
  async headers() {
    return [
      { source: "/:path*", headers: SECURITY_HEADERS },
      // Uploaded files are proxied from Django, whose sandbox CSP would
      // otherwise be replaced by the page CSP above (which allows inline
      // script). Keep any non-image that ever lands in media inert. Later
      // entries win for the same header key.
      { source: "/media/:path*", headers: [{ key: "Content-Security-Policy", value: MEDIA_CSP }] },
    ];
  },
  async rewrites() {
    return [
      { source: "/api/:path*", destination: `${API_URL}/api/:path*` },
      { source: "/media/:path*", destination: `${API_URL}/media/:path*` },
      { source: "/static/:path*", destination: `${API_URL}/static/:path*` },
      // /admin/* belongs to the Next.js app (custom React admin).
      // Django's superuser admin was moved to /django-admin/.
      { source: "/django-admin/:path*", destination: `${API_URL}/django-admin/:path*` },
      { source: "/django-admin", destination: `${API_URL}/django-admin/` },
    ];
  },
};

export default withNextIntl(nextConfig);
