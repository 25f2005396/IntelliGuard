import { beforeEach, expect, test, vi } from "vitest";
import { api, ApiError, publicApi } from "./api";
import { useSession } from "@/store/session";

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status });
const failure = (status: number, code: string, details: unknown = null) =>
  json(status, { error: { code, message: code, details } });

beforeEach(() => useSession.setState({ accessToken: null }));

/** A server that accepts only the "new" token, which /auth/refresh hands out. */
function server(refreshStatus = 200) {
  const mock = vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith("/auth/refresh"))
      return refreshStatus === 200 ? json(200, { access_token: "new" }) : failure(401, "session_ended");
    const auth = (init.headers as Record<string, string>).Authorization;
    return auth === "Bearer new" ? json(200, { url }) : failure(401, "session_ended");
  });
  vi.stubGlobal("fetch", mock);
  return { refreshes: () => mock.mock.calls.filter(([u]) => u.endsWith("/auth/refresh")).length };
}

test("an expired token is refreshed once for parallel requests, which are retried", async () => {
  useSession.setState({ accessToken: "old" });
  const { refreshes } = server();
  const results = await Promise.all([api("/a"), api("/b"), api("/c")]);
  expect(results).toHaveLength(3);
  expect(refreshes()).toBe(1);
});

test("a failed refresh clears the token and reports 401", async () => {
  useSession.setState({ accessToken: "old" });
  server(401);
  await expect(api("/a")).rejects.toMatchObject({ status: 401 });
  expect(useSession.getState().accessToken).toBeNull();
});

test("empty query values are left out", async () => {
  useSession.setState({ accessToken: "new" });
  server();
  expect(await api("/a", { query: { x: "", y: undefined, z: 0, on: false } })).toEqual({
    url: "/api/v1/a?z=0&on=false",
  });
});

test("a non-API error page is reported as unreachable", async () => {
  vi.stubGlobal("fetch", async () => new Response("Internal Server Error", { status: 500 }));
  await expect(publicApi("/a")).rejects.toMatchObject({ code: "unreachable" });
});

test("field errors come from validation lists and conflicts", () => {
  const list = [{ field: "email", message: "bad" }];
  expect(new ApiError(422, "c", "m", list).fieldErrors).toEqual(list);
  expect(new ApiError(409, "c", "taken", { field: "email" }).fieldErrors).toEqual([
    { field: "email", message: "taken" },
  ]);
  expect(new ApiError(403, "c", "m").fieldErrors).toEqual([]);
});
