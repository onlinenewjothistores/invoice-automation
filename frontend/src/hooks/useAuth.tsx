import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, onUnauthorized } from "@/lib/api";
import { authService } from "@/services/auth";
import type { User } from "@/types/api";

interface AuthState {
  user: User | null;
  loading: boolean;
  expired: boolean;
  /** Set when another tab of this browser changed who is signed in (shown once, then cleared). */
  notice: string | null;
  clearNotice: () => void;
  login: (username: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
}

const Ctx = createContext<AuthState | null>(null);

// All tabs of one browser share ONE sign-in (the session cookie). When it changes in one tab, the other tabs
// must follow immediately, so a tab can never keep showing the admin screens while acting as a user (or the
// other way round). The tab that signs in / out writes this key; other tabs receive a "storage" event.
const SYNC_KEY = "aia-auth-changed";
const announce = () => {
  try { localStorage.setItem(SYNC_KEY, `${Date.now()}-${Math.random()}`); } catch { /* storage blocked: focus re-check still works */ }
};
const label = (u: User) => u.full_name || u.username;

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [expired, setExpired] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const current = useRef<User | null>(null);
  const signedOutElsewhere = useRef(false);      // sign-out then sign-in on another tab = one account switch
  const navigate = useNavigate();

  const apply = useCallback((u: User | null) => { current.current = u; setUser(u); }, []);

  useEffect(() => {
    let alive = true;
    authService.me().then((u) => alive && apply(u)).catch(() => undefined).finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [apply]);

  // any API call answered with 401 while signed in = the session expired or was revoked
  useEffect(() => onUnauthorized(() => {
    if (current.current) setExpired(true);
    apply(null);
  }), [apply]);

  // follow sign-in changes made in another tab, and re-check whenever this tab becomes visible again
  useEffect(() => {
    const recheck = async () => {
      let now: User | null;
      try { now = await authService.me(); } catch (e) {
        if (!(e instanceof ApiError) || e.status !== 401) return;      // network hiccup: keep the current state
        now = null;
      }
      const before = current.current;
      if (before?.id === now?.id) {
        if (now && before && (now.role !== before.role || now.full_name !== before.full_name)) apply(now);
        return;
      }
      apply(now);
      setExpired(false);
      const switched = (before && now) || (!before && now && signedOutElsewhere.current);
      signedOutElsewhere.current = false;
      if (switched && now) {
        setNotice(`${label(now)} signed in on another tab of this browser, so this tab now shows ${label(now)}'s account. ` +
          `To use two accounts at the same time, use a separate browser window (another profile or Incognito).`);
        navigate(now.role === "admin" ? "/admin" : "/app", { replace: true });
      } else if (before && !now) {
        signedOutElsewhere.current = true;
        setNotice("You were signed out on another tab of this browser.");
      } else if (!before && now) {
        navigate(now.role === "admin" ? "/admin" : "/app", { replace: true });
      }
    };
    const onStorage = (e: StorageEvent) => { if (e.key === SYNC_KEY) void recheck(); };
    const onVisible = () => { if (document.visibilityState === "visible") void recheck(); };
    window.addEventListener("storage", onStorage);
    window.addEventListener("focus", onVisible);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("focus", onVisible);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [apply, navigate]);

  const login = useCallback(async (username: string, password: string) => {
    const u = await authService.login(username, password);
    signedOutElsewhere.current = false;
    setExpired(false);
    setNotice(null);
    apply(u);
    announce();
    return u;
  }, [apply]);

  const logout = useCallback(async () => {
    try { await authService.logout(); } catch { /* session may already be gone */ }
    setExpired(false);
    apply(null);
    announce();
  }, [apply]);

  const clearNotice = useCallback(() => setNotice(null), []);
  const value = useMemo(() => ({ user, loading, expired, notice, clearNotice, login, logout }),
    [user, loading, expired, notice, clearNotice, login, logout]);
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useAuth must be used inside AuthProvider");
  return v;
}

export const homeFor = (role: User["role"]) => (role === "admin" ? "/admin" : "/app");
