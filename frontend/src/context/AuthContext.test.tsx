import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { AuthProvider, useAuth } from "./AuthContext";
import { api } from "../lib/api";
import * as auth from "../lib/auth";

vi.mock("../lib/auth", () => ({
  getMe: vi.fn(),
  loginUser: vi.fn(),
  registerUser: vi.fn(),
  logoutUser: vi.fn(),
}));

const USER = { id: "u1", email: "ana@example.com", name: "Ana", role: "user" };
const OTHER_USER = { id: "u2", email: "bob@example.com", name: "Bob", role: "user" };

function Probe() {
  const { user, logout, login } = useAuth();
  return (
    <div>
      <p>{user ? `user:${user.email}` : "anonymous"}</p>
      <button onClick={() => void logout()}>logout</button>
      <button onClick={() => void login("bob@example.com", "secret")}>login</button>
    </div>
  );
}

function renderWithClient(queryClient: QueryClient) {
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <Probe />
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("AuthProvider session cache", () => {
  let queryClient: QueryClient;

  beforeEach(() => {
    queryClient = new QueryClient();
    queryClient.setQueryData(["my-profile"], { id: "cached" });
    vi.mocked(auth.getMe).mockResolvedValue(USER);
    vi.mocked(auth.logoutUser).mockResolvedValue(undefined);
    vi.mocked(auth.loginUser).mockResolvedValue({ access_token: "t", token_type: "bearer" } as never);
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.clearAllMocks();
  });

  it("clears cached queries on logout", async () => {
    renderWithClient(queryClient);
    await screen.findByText("user:ana@example.com");

    fireEvent.click(screen.getByText("logout"));

    await screen.findByText("anonymous");
    expect(queryClient.getQueryData(["my-profile"])).toBeUndefined();
  });

  it("clears cached queries when another user logs in", async () => {
    renderWithClient(queryClient);
    await screen.findByText("user:ana@example.com");
    vi.mocked(auth.getMe).mockResolvedValue(OTHER_USER);

    fireEvent.click(screen.getByText("login"));

    await screen.findByText("user:bob@example.com");
    expect(queryClient.getQueryData(["my-profile"])).toBeUndefined();
  });

  it("logs the user out of the UI when the session cannot be refreshed", async () => {
    renderWithClient(queryClient);
    await screen.findByText("user:ana@example.com");
    vi.stubGlobal(
      "fetch",
      vi.fn().mockImplementation(async () => new Response(JSON.stringify({ detail: "expired" }), { status: 401 })),
    );

    await act(async () => {
      await api("/notifications").catch(() => undefined);
    });

    await waitFor(() => expect(screen.getByText("anonymous")).toBeInTheDocument());
    expect(queryClient.getQueryData(["my-profile"])).toBeUndefined();
  });
});
