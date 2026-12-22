import { useSession } from "@/store/session";
import type { Video } from "@/types/api";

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

type Options = { method?: string; body?: unknown; query?: Record<string, unknown>; signal?: AbortSignal };

async function send(path: string, { method = "GET", body, query, signal }: Options): Promise<Response> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const token = useSession.getState().accessToken;
  const headers: Record<string, string> = {};
  if (token) headers.Authorization = `Bearer ${token}`;
  const raw = body instanceof Blob;
  if (body !== undefined) headers["Content-Type"] = raw ? "application/octet-stream" : "application/json";
  try {
    return await fetch(`${BASE}${path}${params.size ? `?${params}` : ""}`, {
      method,
      headers,
      signal,
      body: body === undefined || raw ? body : JSON.stringify(body),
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

async function authorized(path: string, options: Options): Promise<Response> {
  const token = useSession.getState().accessToken;
  if (!token) await refreshAccess();
  const response = await send(path, options);
  if (response.status !== 401 || !token) return response;
  // Skip the refresh if another request already obtained a newer token.
  if (useSession.getState().accessToken === token) await refreshAccess();
  return send(path, options);
}

export async function api<T>(path: string, options: Options = {}): Promise<T> {
  return parse<T>(await authorized(path, options));
}

/** The body of an endless response, such as live video. */
export async function openStream(path: string, options: Options): Promise<ReadableStream<Uint8Array>> {
  const response = await authorized(path, options);
  if (!response.ok || !response.body) return parse(response);
  return response.body;
}

/** A protected file. A plain link would not carry the access token. */
export async function fetchFile(path: string): Promise<{ blob: Blob; name: string }> {
  const response = await authorized(path, {});
  if (!response.ok) return parse(response);
  const name = /filename="([^"]+)"/.exec(response.headers.get("content-disposition") ?? "")?.[1] ?? "file";
  return { blob: await response.blob(), name };
}

/** Hands a fetched file to the browser as a download. */
export function saveFile({ blob, name }: { blob: Blob; name: string }) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
}

/** A token that has just been accepted by the server, for connections that cannot retry. */
export async function freshToken(): Promise<string> {
  await api("/auth/me");
  return useSession.getState().accessToken ?? "";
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

/** Below the limit of 10 MB at which the Next.js proxy silently cuts requests off. */
const PIECE = 4 * 1024 * 1024;

export async function uploadVideo(file: File, onProgress: (percent: number) => void, signal: AbortSignal): Promise<Video> {
  const { upload_id } = await api<{ upload_id: string }>("/videos/uploads", { method: "POST", signal });
  for (let offset = 0; offset < file.size; offset += PIECE) {
    const piece = file.slice(offset, offset + PIECE);
    await api(`/videos/uploads/${upload_id}`, { method: "PUT", query: { offset }, body: piece, signal });
    onProgress(Math.round(((offset + piece.size) / file.size) * 100));
  }
  return api("/videos", { method: "POST", body: { upload_id, filename: file.name }, signal });
}
