import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, apiFetch, ApiError, setUnauthorizedHandler } from "./api";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function requestedPaths(fetchMock: ReturnType<typeof vi.fn>): string[] {
  return fetchMock.mock.calls.map(([url]) => String(url));
}

describe("api session refresh", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("refreshes the session and retries once after a 401", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new" }))
      .mockResolvedValueOnce(jsonResponse(200, { id: "1" }));

    await expect(api<{ id: string }>("/auth/me")).resolves.toEqual({ id: "1" });

    expect(requestedPaths(fetchMock)).toEqual(["/api/auth/me", "/api/auth/refresh", "/api/auth/me"]);
    expect(fetchMock.mock.calls[1][1]).toMatchObject({ method: "POST", credentials: "include" });
  });

  it("surfaces the 401 when the session cannot be refreshed", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired refresh token" }));

    const error = await api("/jobs").catch((caught: unknown) => caught);

    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(401);
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("does not retry more than once", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new" }))
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }));

    await expect(api("/jobs")).rejects.toMatchObject({ status: 401 });
    expect(fetchMock).toHaveBeenCalledTimes(3);
  });

  it("shares one refresh between concurrent requests", async () => {
    let refreshed = false;
    fetchMock.mockImplementation(async (url: string) => {
      if (url === "/api/auth/refresh") {
        refreshed = true;
        return jsonResponse(200, { access_token: "new" });
      }
      return refreshed
        ? jsonResponse(200, { ok: true })
        : jsonResponse(401, { detail: "Invalid or expired token" });
    });

    await Promise.all([api("/jobs"), api("/applications")]);

    const refreshCalls = requestedPaths(fetchMock).filter((path) => path === "/api/auth/refresh");
    expect(refreshCalls).toHaveLength(1);
  });

  it("does not refresh when credentials are rejected at login", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid email or password" }));

    await expect(api("/auth/login", { method: "POST", body: "{}" })).rejects.toMatchObject({
      message: "Invalid email or password",
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe("api error details", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("joins FastAPI validation errors into readable text", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValueOnce(
        jsonResponse(422, {
          detail: [
            { loc: ["body", "email"], msg: "field required", type: "missing" },
            { loc: ["body", "name"], msg: "String should have at least 1 character", type: "too_short" },
          ],
        }),
      ),
    );

    await expect(api("/profiles", { method: "PATCH", body: "{}" })).rejects.toMatchObject({
      status: 422,
      message: "email: field required; name: String should have at least 1 character",
    });
  });

  it("uses a generic message when the detail has an unknown shape", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(jsonResponse(400, { detail: { code: 7 } })));

    await expect(api("/profiles")).rejects.toMatchObject({ status: 400, message: "Request failed" });
  });
});

describe("unauthorized handler", () => {
  let fetchMock: ReturnType<typeof vi.fn>;
  let onUnauthorized: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn();
    onUnauthorized = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    setUnauthorizedHandler(onUnauthorized);
  });

  afterEach(() => {
    setUnauthorizedHandler(null);
    vi.unstubAllGlobals();
  });

  it("is notified when the session cannot be refreshed", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired refresh token" }));

    await expect(api("/notifications")).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("is not notified when the refresh recovers the session", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new" }))
      .mockResolvedValueOnce(jsonResponse(200, []));

    await api("/notifications");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("is not notified when credentials are rejected at login", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid email or password" }));

    await expect(api("/auth/login", { method: "POST", body: "{}" })).rejects.toMatchObject({ status: 401 });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});

describe("apiFetch", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("sends FormData without forcing a JSON content type and refreshes on 401", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new" }))
      .mockResolvedValueOnce(jsonResponse(200, { ok: true }));
    const body = new FormData();
    body.append("file", new Blob(["pdf"]), "cv.pdf");

    const res = await apiFetch("/profiles/cv/upload", { method: "POST", body });

    expect(res.status).toBe(200);
    expect(requestedPaths(fetchMock)).toEqual([
      "/api/profiles/cv/upload",
      "/api/auth/refresh",
      "/api/profiles/cv/upload",
    ]);
    const headers = fetchMock.mock.calls[2][1].headers as Headers;
    expect(headers.has("Content-Type")).toBe(false);
    expect(fetchMock.mock.calls[2][1].body).toBe(body);
  });
});
