// The user-management and audit routes of backend/api/admin.py.
import { Router } from "express";
import { currentUser, publicUser, requireAdmin } from "./auth.js";
import * as db from "./db.js";
import { HttpError, requireStrings } from "./httpError.js";
import { checkPasswordPolicy, hashPassword } from "./security.js";

const ROLE_MESSAGE = "Role must be 'admin' or 'user'.";

export const adminRouter = Router();
adminRouter.use(currentUser, requireAdmin);

adminRouter.get("/users", async (_req, res) => {
  res.json({ items: (await db.listUsers()).map((u) => ({ ...u, active: Boolean(u.active) })) });
});

adminRouter.post("/users", async (req, res) => {
  const body = requireStrings(req.body, "username", "password");
  const role = body.role ?? "user";
  if (role !== "admin" && role !== "user") throw new HttpError(422, ROLE_MESSAGE);
  const name = body.username.trim();
  if (!/^[A-Za-z0-9._-]{3,40}$/.test(name)) throw new HttpError(422, "Username: 3-40 characters (letters, digits, . _ -).");
  const problem = checkPasswordPolicy(body.password);
  if (problem) throw new HttpError(422, problem);
  if (await db.userByName(name)) throw new HttpError(409, "That username already exists.");
  const id = await db.createUser(name, String(body.full_name ?? ""), role, await hashPassword(body.password));
  await db.audit(req.user, "user_created", `${name} (${role})`);
  res.status(201).json(publicUser(await db.userById(id)));
});

adminRouter.patch("/users/:id", async (req, res) => {
  if (!/^\d+$/.test(req.params.id)) throw new HttpError(422, "uid: Input should be a valid integer", "Invalid request");
  const id = Number(req.params.id);
  const user = await db.userById(id);
  if (!user) throw new HttpError(404, "User not found.");
  const body = req.body ?? {};
  const fields = {};
  if (body.role != null) {
    if (body.role !== "admin" && body.role !== "user") throw new HttpError(422, ROLE_MESSAGE);
    fields.role = body.role;
  }
  if (body.active != null) {
    if (typeof body.active !== "boolean") throw new HttpError(422, "active: Input should be a valid boolean", "Invalid request");
    fields.active = body.active ? 1 : 0;
  }
  if (body.full_name != null) fields.full_name = String(body.full_name).trim();
  if (body.password != null) {
    const problem = checkPasswordPolicy(String(body.password));
    if (problem) throw new HttpError(422, problem);
    fields.password_hash = await hashPassword(String(body.password));
  }
  const losingAdmin = user.role === "admin" && user.active && (fields.role === "user" || fields.active === 0);
  if (losingAdmin && (await db.activeAdminCount()) <= 1) throw new HttpError(409, "There must be at least one active administrator.");
  if (id === req.user.id && fields.active === 0) throw new HttpError(409, "You cannot deactivate your own account.");
  await db.updateUser(id, fields);
  if (fields.active === 0 || "password_hash" in fields || "role" in fields) await db.revokeUserSessions(id);
  const changed = Object.keys(fields).filter((k) => k !== "password_hash").join(", ");
  await db.audit(req.user, "user_updated", `${user.username}: ${changed}${"password_hash" in fields ? " password reset" : ""}`);
  res.json(publicUser(await db.userById(id)));
});

adminRouter.get("/audit", async (req, res) => {
  const limit = Number.parseInt(req.query.limit ?? "200", 10) || 200;
  res.json({ items: await db.recentAudit(Math.max(1, Math.min(limit, 1000))) });
});
