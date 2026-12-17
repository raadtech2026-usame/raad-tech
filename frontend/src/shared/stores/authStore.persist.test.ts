import { beforeEach, describe, expect, it, vi } from "vitest";

const refresh = vi.fn();
vi.mock("../api/authApi", () => ({
  login: vi.fn(),
  logout: vi.fn(async () => undefined),
  refresh: (...a: unknown[]) => refresh(...a),
}));

const KEY = "raad.refresh_token";
const pair = (token: string) => ({
  principal: { userId: "u", role: "org_admin", organizationId: "o", isPasswordChangeRequired: false },
  accessToken: "a",
  refreshToken: token,
});

async function freshStore() {
  vi.resetModules();
  return (await import("./authStore")).useAuthStore;
}

describe("a signed-in person stays signed in (ADR-0069)", () => {
  beforeEach(() => {
    window.localStorage.clear();
    refresh.mockReset();
  });

  it("restores the session from the stored refresh token and keeps the newer one", async () => {
    window.localStorage.setItem(KEY, "old");
    refresh.mockResolvedValue(pair("new"));
    const store = await freshStore();
    await vi.waitFor(() => expect(store.getState().status).toBe("authenticated"));
    expect(refresh).toHaveBeenCalledWith("old");
    expect(store.getState().status).toBe("authenticated");
    expect(window.localStorage.getItem(KEY)).toBe("new");
  });

  it("signs out and forgets the token when the server refuses it", async () => {
    window.localStorage.setItem(KEY, "bad");
    vi.resetModules();
    const { ApiError } = await import("../api/types");
    refresh.mockRejectedValue(new ApiError(401, { code: "UNAUTHENTICATED", message: "no", correlationId: "c" }));
    const store = (await import("./authStore")).useAuthStore;
    await vi.waitFor(() => expect(refresh).toHaveBeenCalled());
    await vi.waitFor(() => expect(window.localStorage.getItem(KEY)).toBeNull());
    expect(store.getState().status).toBe("signed_out");
  });

  it("keeps the token when the server is merely unreachable", async () => {
    window.localStorage.setItem(KEY, "keep");
    refresh.mockRejectedValue(new TypeError("network"));
    const store = await freshStore();
    await vi.waitFor(() => expect(store.getState().status).toBe("signed_out"));
    expect(window.localStorage.getItem(KEY)).toBe("keep");
  });

  it("signing out removes it", async () => {
    window.localStorage.setItem(KEY, "x");
    refresh.mockResolvedValue(pair("y"));
    const store = await freshStore();
    await vi.waitFor(() => expect(store.getState().status).toBe("authenticated"));
    await store.getState().logout();
    expect(window.localStorage.getItem(KEY)).toBeNull();
  });
});
