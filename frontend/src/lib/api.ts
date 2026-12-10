export const API_BASE = import.meta.env.VITE_API_URL || "/api";

const REFRESH_PATH = "/auth/refresh";
const HTTP_UNAUTHORIZED = 401;
const HTTP_NO_CONTENT = 204;
const GENERIC_ERROR_MESSAGE = "Request failed";
// A 401 from these endpoints means bad credentials, not an expired session.
const NO_REFRESH_PATHS = new Set(["/auth/login", "/auth/register", REFRESH_PATH]);

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

interface ValidationIssue {
  loc?: unknown;
  msg?: unknown;
}

function formatValidationIssue(issue: ValidationIssue): string | null {
  if (typeof issue?.msg !== "string") return null;
  // FastAPI prefixes the location with "body"/"query"/"path"; only the field name helps the user.
  const field = Array.isArray(issue.loc) ? issue.loc.slice(1).join(".") : "";
  return field ? `${field}: ${issue.msg}` : issue.msg;
}

/** Turn a FastAPI `detail` (string or validation error list) into readable text. */
export function formatErrorDetail(detail: unknown): string {
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((issue: ValidationIssue) => formatValidationIssue(issue))
      .filter((message): message is string => !!message);
    if (messages.length > 0) return messages.join("; ");
  }
  return GENERIC_ERROR_MESSAGE;
}

let unauthorizedHandler: (() => void) | null = null;

/** Register the callback run when a request fails with a 401 the refresh cannot recover. */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

let pendingRefresh: Promise<boolean> | null = null;

/** Renew the session cookies, sharing one request between concurrent callers. */
function refreshSession(): Promise<boolean> {
  pendingRefresh ??= fetch(`${API_BASE}${REFRESH_PATH}`, { method: "POST", credentials: "include" })
    .then((res) => res.ok)
    .catch(() => false)
    .finally(() => {
      pendingRefresh = null;
    });
  return pendingRefresh;
}

/**
 * Send a request with session refresh and error normalization, returning the raw
 * Response so callers can read JSON, blobs, or other bodies.
 */
export async function apiFetch(path: string, options?: RequestInit): Promise<Response> {
  const headers = new Headers(options?.headers);
  const isJsonBody = options?.body && !(options.body instanceof FormData) && !(options.body instanceof Blob);
  if (isJsonBody && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const send = () => fetch(`${API_BASE}${path}`, { ...options, headers, credentials: "include" });
  const canRefresh = !NO_REFRESH_PATHS.has(path);

  let res = await send();
  if (res.status === HTTP_UNAUTHORIZED && canRefresh && (await refreshSession())) {
    res = await send();
  }

  if (!res.ok) {
    if (res.status === HTTP_UNAUTHORIZED && canRefresh) unauthorizedHandler?.();
    const error = await res.json().catch(() => ({ detail: res.statusText }));
    throw new ApiError(formatErrorDetail(error?.detail), res.status);
  }

  return res;
}

export async function api<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await apiFetch(path, options);
  if (res.status === HTTP_NO_CONTENT) return undefined as unknown as T;
  return res.json();
}
