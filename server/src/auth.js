// backend/api/auth.py: sign-in, sessions and roles, enforced on the server.
import { Router } from "express";
import * as db from "./db.js";
import { HttpError, requireStrings } from "./httpError.js";
import { checkPasswordPolicy, hashPassword, newToken, tokenId, verifyPassword } from "./security.js";
import { settings } from "./settings.js";

const failures = new Map();
const dummyHash = hashPassword("dummy-password-for-timing");

export const publicUser = (u) => ({ id: u.id, username: u.username, full_name: u.full_name, role: u.role, active: Boolean(u.active) });
export const resetLockouts = () => failures.clear();

function locked(key) {
  const cutoff = Date.now() - settings.lockoutMinutes * 60_000;
  const hits = (failures.get(key) ?? []).filter((t) => t > cutoff);
  failures.set(key, hits);
  return hits.length >= settings.maxLoginFailures;
}

function cookie(req) {
  const prefix = `${settings.cookieName}=`;
  return (req.headers.cookie ?? "").split(";").map((c) => c.trim()).find((c) => c.startsWith(prefix))?.slice(prefix.length);
}

function originOk(req) {
  const { origin, host } = req.headers;
  if (!origin) return false;
  if (settings.devOrigins.includes(origin)) return true;
  try { return new URL(origin).host === host; } catch { return false; }
}

export async function currentUser(req, _res, next) {
  const header = req.headers.authorization ?? "";
  const bearer = header.toLowerCase().startsWith("bearer ");
  const token = bearer ? header.slice(7).trim() : cookie(req);
  if (!token) throw new HttpError(401, "Not signed in.");
  if (!bearer && !["GET", "HEAD", "OPTIONS"].includes(req.method) && !originOk(req)) {
    throw new HttpError(403, "Cross-site request blocked.");
  }
  const sid = tokenId(token);
  const session = await db.getSession(sid);
  if (!session || session.revoked) throw new HttpError(401, "Session is not valid. Please sign in again.");
  const now = Date.now();
  if (now > Date.parse(session.expires_at) || now - Date.parse(session.last_seen) > settings.sessionIdleMinutes * 60_000) {
    await db.revokeSession(sid);
    throw new HttpError(401, "Session expired. Please sign in again.");
  }
  const user = await db.userById(session.user_id);
  if (!user?.active) {
    await db.revokeSession(sid);
    throw new HttpError(401, "This account is deactivated.");
  }
  await db.touchSession(sid);
  req.user = user;
  req.sid = sid;
  next();
}

export function requireAdmin(req, _res, next) {
  if (req.user.role !== "admin") throw new HttpError(403, "Administrator access required.");
  next();
}

const cookieOptions = () => ({ httpOnly: true, sameSite: "strict", secure: settings.cookieSecure, path: "/" });

export const authRouter = Router();

authRouter.post("/login", async (req, res) => {
  const { username, password } = requireStrings(req.body, "username", "password");
  const key = username.trim().toLowerCase();
  if (locked(key)) throw new HttpError(429, "Too many failed attempts. Try again in a few minutes.");
  const user = await db.userByName(username);
  // always verify a hash, so timing does not reveal whether the user exists
  const ok = await verifyPassword(password, user ? user.password_hash : await dummyHash);
  if (!user || !ok || !user.active) {
    failures.set(key, [...(failures.get(key) ?? []), Date.now()]);
    await db.audit(null, "login_failed", key);
    throw new HttpError(401, "Invalid username or password.");
  }
  const token = newToken();
  await db.createSession(tokenId(token), user.id);
  await db.updateUser(user.id, { last_login: db.iso() });
  await db.audit(user, "login");
  res.cookie(settings.cookieName, token, { ...cookieOptions(), maxAge: settings.sessionMaxHours * 3_600_000 });
  res.json({ user: publicUser(user), token });
});

authRouter.post("/logout", currentUser, async (req, res) => {
  await db.revokeSession(req.sid); // only THIS tab's session
  await db.audit(req.user, "logout");
  const value = cookie(req);
  if (!value || tokenId(value) === req.sid) res.clearCookie(settings.cookieName, cookieOptions());
  res.json({ ok: true });
});

/** Each browser tab gets its own session for the signed-in account. */
authRouter.post("/tab-session", currentUser, async (req, res) => {
  const token = newToken();
  await db.createSession(tokenId(token), req.user.id);
  res.json({ user: publicUser(req.user), token });
});

authRouter.get("/me", currentUser, (req, res) => res.json({ user: publicUser(req.user) }));

authRouter.post("/change-password", currentUser, async (req, res) => {
  const { current_password: current, new_password: next } = requireStrings(req.body, "current_password", "new_password");
  if (!(await verifyPassword(current, req.user.password_hash))) throw new HttpError(400, "Current password is incorrect.");
  const problem = checkPasswordPolicy(next);
  if (problem) throw new HttpError(400, problem);
  await db.updateUser(req.user.id, { password_hash: await hashPassword(next) });
  await db.revokeUserSessions(req.user.id, req.sid);
  await db.audit(req.user, "password_changed");
  res.json({ ok: true });
});
