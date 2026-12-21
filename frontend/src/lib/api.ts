import { useSession } from "@/store/session";

const BASE = "/api/v1";

export type FieldError = { field: string; message: string };

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly code: string,
    message: string,
    readonly details: unknown = null,
  ) {
    super(message);
  }

  /** Per-field messages, whether from validation or a uniqueness conflict. */
  get fieldErrors(): FieldError[] {
    if (Array.isArray(this.details)) return this.details as FieldError[];
    const field = (this.details as { field?: string } | null)?.field;
    return field ? [{ field, message: this.message }] : [];
  }
}

type Options = { method?: string; body?: unknown; query?: Record<string, unknown> };

async function send(path: string, { method = "GET", body, query }: Options): Promise<Response> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const token = useSession.getState().accessToken;
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  if (body !== undefined) headers["Content-Type"] = "application/json";
  try {
    return await fetch(`${BASE}${path}${params.size ? `?${params}` : ""}`, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "unreachable", "Cannot reach the IntelliGuard server.");
  }
}

async function parse<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (response.ok) return data as T;
  // The proxy answers without our error format when the backend is down.
  if (!data?.error) throw new ApiError(0, "unreachable", "Cannot reach the IntelliGuard server.");
  const { code, message, details } = data.error;
  throw new ApiError(response.status, code, message, details);
}

/** A request that neither needs nor renews a session. */
export async function publicApi<T>(path: string, options: Options = {}): Promise<T> {
  return parse<T>(await send(path, options));
}

let refreshing: Promise<void> | null = null;

/** Concurrent callers share a single refresh request. */
function refreshAccess(): Promise<void> {
  refreshing ??= publicApi<{ access_token: string }>("/auth/refresh", { method: "POST" })
    .then(({ access_token }) => useSession.getState().setAccessToken(access_token))
    .catch((error) => {
      useSession.getState().setAccessToken(null);
      throw error;
    })
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  const token = useSession.getState().accessToken;
  if (!token) await refreshAccess();
  let response = await send(path, options);
  if (response.status === 401 && token) {
    // Skip the refresh if another request already obtained a newer token.
    if (useSession.getState().accessToken === token) await refreshAccess();
    response = await send(path, options);
  }
  return parse<T>(response);
}

export async function signIn(identifier: string, password: string): Promise<void> {
  const { access_token } = await publicApi<{ access_token: string }>("/auth/login", {
    method: "POST",
    body: { identifier, password },
  });
  useSession.getState().setAccessToken(access_token);
}

export async function signOut(): Promise<void> {
  await publicApi("/auth/logout", { method: "POST" });
  useSession.getState().setAccessToken(null);
}
