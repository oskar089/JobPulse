import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { downloadCv, uploadCv } from "./profiles";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("CV endpoints", () => {
  let fetchMock: ReturnType<typeof vi.fn>;

  beforeEach(() => {
    fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("refreshes the session before retrying a CV upload", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new" }))
      .mockResolvedValueOnce(jsonResponse(200, { cv_id: "cv-1" }));

    const result = await uploadCv(new File(["pdf"], "cv.pdf", { type: "application/pdf" }));

    expect(result).toEqual({ cv_id: "cv-1" });
    expect(fetchMock.mock.calls.map(([url]) => String(url))).toEqual([
      "/api/profiles/cv/upload",
      "/api/auth/refresh",
      "/api/profiles/cv/upload",
    ]);
  });

  it("refreshes the session before retrying a CV download", async () => {
    fetchMock
      .mockResolvedValueOnce(jsonResponse(401, { detail: "Invalid or expired token" }))
      .mockResolvedValueOnce(jsonResponse(200, { access_token: "new" }))
      .mockResolvedValueOnce(new Response("pdf-bytes", { status: 200 }));

    const blob = await downloadCv("cv 1");

    expect(blob.size).toBe("pdf-bytes".length);
    expect(String(fetchMock.mock.calls[2][0])).toBe("/api/profiles/cv/download/cv%201");
  });

  it("surfaces the server detail when an upload is rejected", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse(413, { detail: "File too large" }));

    await expect(uploadCv(new File(["pdf"], "cv.pdf"))).rejects.toMatchObject({
      status: 413,
      message: "File too large",
    });
  });
});
