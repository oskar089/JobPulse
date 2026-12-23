import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import PortalsPage from "./Portals";
import * as portalsApi from "../lib/portals";
import type { DryRunResult, Portal } from "../types";

vi.mock("../lib/portals", () => ({
  listPortals: vi.fn(),
  createPortal: vi.fn(),
  updatePortal: vi.fn(),
  deletePortal: vi.fn(),
  togglePortal: vi.fn(),
  dryRunPortal: vi.fn(),
}));

function makePortal(id: string, name: string): Portal {
  return {
    id,
    name,
    base_url: `https://${id}.example.com`,
    job_listing_url: `https://${id}.example.com/jobs`,
    selectors: {} as Portal["selectors"],
    is_builtin: false,
    is_enabled: true,
    is_verified: true,
    scrape_interval_min: 60,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function dryRunWith(title: string): DryRunResult {
  return {
    status: "ok",
    jobs: [
      {
        title,
        company: "Acme",
        location: null,
        description: "",
        url: "https://example.com/job",
        salary_range: null,
        posted_at: null,
      },
    ],
  };
}

describe("Portals dry run", () => {
  it("ignores a late response from a previously selected portal", async () => {
    vi.mocked(portalsApi.listPortals).mockResolvedValue([makePortal("a", "Alpha"), makePortal("b", "Beta")]);
    let resolveAlpha: (value: DryRunResult) => void = () => undefined;
    vi.mocked(portalsApi.dryRunPortal).mockImplementation((id: string) =>
      id === "a"
        ? new Promise<DryRunResult>((resolve) => {
            resolveAlpha = resolve;
          })
        : Promise.resolve(dryRunWith("Beta job")),
    );

    render(
      <QueryClientProvider client={new QueryClient()}>
        <PortalsPage />
      </QueryClientProvider>,
    );

    fireEvent.click(await screen.findByLabelText("Test scrape Alpha"));
    fireEvent.click(screen.getByLabelText("Test scrape Beta"));
    await screen.findByText("Beta job");

    await act(async () => {
      resolveAlpha(dryRunWith("Alpha job"));
    });

    expect(screen.getByText("Beta job")).toBeInTheDocument();
    expect(screen.queryByText("Alpha job")).not.toBeInTheDocument();
  });
});
