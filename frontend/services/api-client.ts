import { clientEnv } from "@/lib/env";
import type { ApiErrorEnvelope, HealthResponse } from "@/types/api";

const CSRF_COOKIE_NAME = "bs_csrf_token";
const CSRF_HEADER_NAME = "X-CSRF-Token";
const MUTATING_METHODS = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const REFRESH_EXEMPT_PATHS = new Set([
  "/auth/login",
  "/auth/register",
  "/auth/refresh",
  "/auth/logout",
]);

let activeRefreshPromise: Promise<boolean> | null = null;

async function runSingleFlightRefresh(): Promise<boolean> {
  if (activeRefreshPromise) {
    return activeRefreshPromise;
  }

  activeRefreshPromise = (async () => {
    try {
      const headers = new Headers();
      const csrfToken = readCookieValue(CSRF_COOKIE_NAME);
      if (csrfToken) {
        headers.set(CSRF_HEADER_NAME, csrfToken);
      }
      const refreshUrl = `${clientEnv.apiBaseUrl}${clientEnv.apiPrefix}/auth/refresh`;
      const res = await fetch(refreshUrl, {
        method: "POST",
        headers,
        credentials: "include",
      });
      return res.ok;
    } catch {
      return false;
    } finally {
      activeRefreshPromise = null;
    }
  })();

  return activeRefreshPromise;
}

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string | null;
  readonly details?: unknown;

  constructor(
    message: string,
    options: { status: number; code: string; requestId?: string | null; details?: unknown }
  ) {
    super(message);
    this.name = "ApiClientError";
    this.status = options.status;
    this.code = options.code;
    this.requestId = options.requestId;
    this.details = options.details;
  }
}

export function readCookieValue(name: string, cookieString?: string): string | null {
  const source =
    cookieString ?? (typeof document !== "undefined" ? document.cookie : "");
  if (!source) {
    return null;
  }
  const cookies = source.split(";");
  for (const rawCookie of cookies) {
    const trimmed = rawCookie.trim();
    if (trimmed.startsWith(`${name}=`)) {
      return decodeURIComponent(trimmed.slice(name.length + 1));
    }
  }
  return null;
}

export interface ApiRequestOptions extends Omit<RequestInit, "body"> {
  body?: unknown;
  tenantId?: string | null;
  responseType?: "json" | "text";
}

/**
 * Typed HTTP client configured for HttpOnly cookie auth and CSRF double-submit protection.
 */
export async function apiRequest<T>(
  path: string,
  options: ApiRequestOptions = {}
): Promise<T> {
  return executeApiRequest<T>(path, options, false);
}

async function executeApiRequest<T>(
  path: string,
  options: ApiRequestOptions,
  isRetry: boolean
): Promise<T> {
  const { body, headers: customHeaders, method = "GET", tenantId, ...rest } = options;
  const normalizedMethod = method.toUpperCase();
  const headers = new Headers(customHeaders);

  if (body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (tenantId) {
    headers.set("X-Tenant-ID", tenantId);
  }
  if (MUTATING_METHODS.has(normalizedMethod)) {
    const csrfToken = readCookieValue(CSRF_COOKIE_NAME);
    if (csrfToken) {
      headers.set(CSRF_HEADER_NAME, csrfToken);
    }
  }

  const url = `${clientEnv.apiBaseUrl}${clientEnv.apiPrefix}${path}`;
  const response = await fetch(url, {
    ...rest,
    method: normalizedMethod,
    headers,
    credentials: "include",
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  if (
    response.status === 401 &&
    !isRetry &&
    !REFRESH_EXEMPT_PATHS.has(path)
  ) {
    const refreshed = await runSingleFlightRefresh();
    if (refreshed) {
      return executeApiRequest<T>(path, options, true);
    }
  }

  if (!response.ok) {
    let errorEnvelope: ApiErrorEnvelope | null = null;
    try {
      errorEnvelope = (await response.json()) as ApiErrorEnvelope;
    } catch {
      errorEnvelope = null;
    }

    throw new ApiClientError(
      errorEnvelope?.error?.message ?? `Request failed with status ${response.status}`,
      {
        status: response.status,
        code: errorEnvelope?.error?.code ?? "http_error",
        requestId: errorEnvelope?.error?.request_id,
        details: errorEnvelope?.error?.details,
      }
    );
  }

  if (response.status === 204) {
    return undefined as T;
  }

  if (options.responseType === "text") {
    return (await response.text()) as T;
  }

  return (await response.json()) as T;
}

export async function fetchBackendReadiness(): Promise<HealthResponse> {
  return apiRequest<HealthResponse>("/health/ready", { cache: "no-store" });
}
