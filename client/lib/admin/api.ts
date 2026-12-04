/**
 * Admin API client with session cookie auth and CSRF token handling.
 * All requests include credentials (cookies) and the CSRF token header.
 */

const BASE = "/api/v1";

/** A failed admin API call, carrying the backend's own explanation. */
export class AdminApiError extends Error {
  readonly status: number;
  readonly data: unknown;
  /** The backend's message ("error", "detail" or the first field error). */
  readonly serverMessage: string | null;

  constructor(status: number, data: unknown, fallback: string) {
    const serverMessage = messageFrom(data);
    super(serverMessage ?? fallback);
    this.name = "AdminApiError";
    this.status = status;
    this.data = data;
    this.serverMessage = serverMessage;
  }
}

function messageFrom(data: unknown, field?: string): string | null {
  if (typeof data === "string") {
    if (!data.trim() || data.trimStart().startsWith("<")) return null; // an HTML error page
    const label = field && field !== "non_field_errors" && field !== "detail" && field !== "error"
      ? `${field.replace(/_/g, " ")}: `
      : "";
    return label + data;
  }
  if (Array.isArray(data)) {
    for (const item of data) {
      const found = messageFrom(item, field);
      if (found) return found;
    }
    return null;
  }
  if (data && typeof data === "object") {
    const record = data as Record<string, unknown>;
    for (const key of ["error", "detail"]) {
      if (typeof record[key] === "string") return record[key] as string;
    }
    for (const [key, value] of Object.entries(record)) {
      const found = messageFrom(value, key);
      if (found) return found;
    }
  }
  return null;
}

async function readBody(res: Response): Promise<unknown> {
  const text = await res.text();
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
}

/** For toasts: "Failed to save product — price: Ensure this value is…". */
export function apiErrorMessage(error: unknown, fallback: string): string {
  if (error instanceof AdminApiError && error.serverMessage) return `${fallback} — ${error.serverMessage}`;
  return fallback;
}

function getCsrfToken(): string {
  if (typeof document === "undefined") return "";
  const match = document.cookie.match(/csrftoken=([^;]+)/);
  return match ? match[1] : "";
}

export async function adminFetch<T>(
  path: string,
  init?: RequestInit,
): Promise<T> {
  const isFormData = init?.body instanceof FormData;
  const csrfToken = getCsrfToken();

  const headers: Record<string, string> = {
    ...(csrfToken ? { "X-CSRFToken": csrfToken } : {}),
    ...(!isFormData ? { "Content-Type": "application/json" } : {}),
    ...(init?.headers as Record<string, string> | undefined),
  };

  const res = await fetch(`${BASE}${path}`, {
    ...init,
    credentials: "include",
    headers,
  });

  if (res.status === 401) {
    const data = await readBody(res);
    if (typeof window !== "undefined" && !window.location.pathname.includes("/admin/login")) {
      window.location.href = "/admin/login";
    }
    throw new AdminApiError(401, data, "Unauthorized");
  }

  if (res.status === 403) {
    // Could be a CSRF failure or permission denied.
    const data = await readBody(res);
    if (JSON.stringify(data).includes("CSRF")) {
      throw new AdminApiError(403, null, "CSRF token expired. Please refresh the page.");
    }
    // Actual permission denied → redirect to login
    if (typeof window !== "undefined" && !window.location.pathname.includes("/admin/login")) {
      window.location.href = "/admin/login";
    }
    throw new AdminApiError(403, data, "Forbidden");
  }

  if (!res.ok) {
    throw new AdminApiError(res.status, await readBody(res), `Request failed (${res.status})`);
  }

  if (res.status === 204) return null as T;
  return res.json() as Promise<T>;
}
