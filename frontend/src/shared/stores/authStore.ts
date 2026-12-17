import { create } from "zustand";
import { configureAuthTokenGetter, configureUnauthorizedHandler } from "../api/client";
import { login as loginApi, logout as logoutApi, refresh as refreshApi } from "../api/authApi";
import { ApiError, type Principal } from "../api/types";

/** Session state. The **access** token lives only in memory. The **refresh** token is also kept in
 * `localStorage` (ADR-0069, 2026-12-18, at the owner's explicit direction: a person who signed in
 * stays signed in across reloads, closed tabs and updates until they press Sign out). That
 * reverses this file's earlier "never persisted" rule; the cost is that a script injected into the
 * page could read the refresh token, which the strict CSP and the absence of user-supplied HTML
 * are what protect. Sign out revokes it server-side and removes it here.
 */
const REFRESH_KEY = "raad.refresh_token";

function storedRefreshToken(): string | null {
  try {
    return window.localStorage.getItem(REFRESH_KEY);
  } catch {
    return null;
  }
}

function storeRefreshToken(token: string | null): void {
  try {
    if (token) {
      window.localStorage.setItem(REFRESH_KEY, token);
    } else {
      window.localStorage.removeItem(REFRESH_KEY);
    }
  } catch {
    // Storage blocked: the session simply lasts until the tab closes.
  }
}

interface AuthState {
  principal: Principal | null;
  accessToken: string | null;
  refreshToken: string | null;
  status: "restoring" | "signed_out" | "authenticating" | "authenticated";
  error: string | null;
  login: (identifier: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  /** Attempts to exchange the current refresh token for a new pair. Returns whether it
   * succeeded — `shared/api/client.ts`'s 401-retry hook calls this, never the reverse. */
  refreshSession: () => Promise<boolean>;
  /** Called by `ChangePasswordRequiredPage` immediately after `POST /auth/change-password`
   * succeeds — reflects the server-side clear of `is_password_change_required` locally so
   * `RouteGuard` stops redirecting there, without needing a fresh login/refresh round trip. */
  clearPasswordChangeRequired: () => void;
  /** Called once at startup: trades the stored refresh token for a live session. */
  restoreSession: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set, get) => ({
  principal: null,
  accessToken: null,
  refreshToken: null,
  status: storedRefreshToken() ? "restoring" : "signed_out",
  error: null,

  async restoreSession() {
    if (!storedRefreshToken()) {
      set({ status: "signed_out" });
      return;
    }
    const ok = await get().refreshSession();
    if (!ok && get().status === "restoring") {
      set({ status: "signed_out" });
    }
  },

  async login(identifier, password) {
    set({ status: "authenticating", error: null });
    try {
      const pair = await loginApi(identifier, password);
      set({
        principal: pair.principal,
        accessToken: pair.accessToken,
        refreshToken: pair.refreshToken,
        status: "authenticated",
        error: null,
      });
      storeRefreshToken(pair.refreshToken);
    } catch (error) {
      const message = error instanceof ApiError ? error.message : "Login failed.";
      set({ status: "signed_out", error: message });
      throw error;
    }
  },

  async logout() {
    const { refreshToken } = get();
    if (refreshToken) {
      try {
        await logoutApi(refreshToken);
      } catch {
        // Best-effort - the server-side refresh token revocation failing must not block the
        // client from clearing its own session state below.
      }
    }
    storeRefreshToken(null);
    set({ principal: null, accessToken: null, refreshToken: null, status: "signed_out" });
  },

  async refreshSession() {
    // Another tab may have rotated the token since this one last looked: use the newest.
    const used = storedRefreshToken() ?? get().refreshToken;
    if (!used) {
      return false;
    }
    try {
      const pair = await refreshApi(used);
      storeRefreshToken(pair.refreshToken);
      set({
        principal: pair.principal,
        accessToken: pair.accessToken,
        refreshToken: pair.refreshToken,
        status: "authenticated",
      });
      return true;
    } catch (error) {
      const rejected = error instanceof ApiError && (error.status === 401 || error.status === 403);
      if (rejected) {
        // Only forget it when the server refused it AND no other tab has stored a newer one.
        if (storedRefreshToken() === used) {
          storeRefreshToken(null);
        }
        set({ principal: null, accessToken: null, refreshToken: null, status: "signed_out" });
      }
      // A network or server error is not a sign-out: keep the token and try again later.
      return false;
    }
  },

  clearPasswordChangeRequired() {
    const { principal } = get();
    if (!principal) {
      return;
    }
    set({ principal: { ...principal, isPasswordChangeRequired: false } });
  },
}));

configureAuthTokenGetter(() => useAuthStore.getState().accessToken);
configureUnauthorizedHandler(() => useAuthStore.getState().refreshSession());

void useAuthStore.getState().restoreSession();
