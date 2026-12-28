import { api, ApiError, tabSession } from "@/lib/api";
import type { User } from "@/types/api";

export const authService = {
  /** Who is signed in in THIS tab. A new tab (no token yet) borrows the browser's last sign-in once and gets its
   * own session for that account; a tab where the person signed out stays signed out. */
  me: async (): Promise<User> => {
    if (tabSession.token()) return (await api<{ user: User }>("/auth/me", { skipAuthRedirect: true })).user;
    if (tabSession.signedOut()) throw new ApiError(401, "Not signed in.");
    const u = (await api<{ user: User }>("/auth/me", { skipAuthRedirect: true })).user;   // browser cookie
    try {
      const r = await api<{ user: User; token: string }>("/auth/tab-session", { method: "POST", skipAuthRedirect: true });
      if (!r?.token || !r.user) return u;          // unexpected reply: keep the cookie session
      tabSession.setToken(r.token);
      return r.user;
    } catch {
      return u;                                   // older server: keep using the shared cookie session
    }
  },
  login: async (username: string, password: string): Promise<User> => {
    const r = await api<{ user: User; token?: string }>("/auth/login", { method: "POST", json: { username, password }, skipAuthRedirect: true });
    tabSession.setToken(r.token ?? null);
    tabSession.setSignedOut(false);
    return r.user;
  },
  logout: async () => {
    try {
      return await api<{ ok: boolean }>("/auth/logout", { method: "POST", skipAuthRedirect: true });
    } finally {
      tabSession.setToken(null);
      tabSession.setSignedOut(true);
    }
  },
};
