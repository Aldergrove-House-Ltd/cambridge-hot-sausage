/**
 * Shared fetch utility. Used by both server and client callers.
 *
 * Server-side (SSR): must use absolute URL → INTERNAL_API_URL
 * Client-side (browser): uses relative URL → Next.js rewrite proxy
 */

const INTERNAL_API_URL = process.env.INTERNAL_API_URL || "http://localhost:8000";

/**
 * Headers for server-side requests to the backend. INTERNAL_API_TOKEN tells
 * Django this GET comes from page rendering, so all visitors' renders
 * aren't rate-limited as one client (they share the server's address).
 * Server-only: the variable has no NEXT_PUBLIC_ prefix, so it never
 * reaches the browser bundle.
 */
export function internalApiHeaders(): Record<string, string> {
  if (typeof window !== "undefined") return {};
  const token = process.env.INTERNAL_API_TOKEN;
  return token ? { "X-Internal-Token": token } : {};
}

function getBase(): string {
  const isServer = typeof window === "undefined";
  return isServer ? `${INTERNAL_API_URL}/api/v1/shop` : "/api/v1/shop";
}

export async function fetchAPI<T>(path: string, init?: RequestInit): Promise<T> {
  const url = `${getBase()}${path}`;

  const res = await fetch(url, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...internalApiHeaders(),
      ...init?.headers,
    },
  });

  if (!res.ok) {
    const body = await res.text();
    throw new Error(`API ${res.status}: ${body}`);
  }

  return res.json() as Promise<T>;
}
