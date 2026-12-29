// backend/api/db.py: users, sessions and the audit trail in the same Supabase tables.
import { readFileSync } from "node:fs";
import { join } from "node:path";
import pg from "pg";
import { PROJECT_DIR, settings } from "./settings.js";

pg.types.setTypeParser(pg.types.builtins.INT8, Number); // ids and COUNT(*) as numbers, as Python returns them

let pool = null;

export const iso = (date = new Date()) => date.toISOString().replace(/\.\d{3}Z$/, "+00:00");

export function getPool() {
  if (pool) return pool;
  const connectionString = settings.databaseUrl();
  if (!connectionString) throw new Error("No database is configured. Set APP_DATABASE_URL to your Supabase connection string.");
  const schema = settings.databaseSchema();
  if (!/^[a-z_][a-z0-9_]*$/i.test(schema)) throw new Error("APP_DATABASE_SCHEMA may contain only letters, digits and _.");
  const local = /@(localhost|127\.0\.0\.1)[:/]/.test(connectionString);
  pool = new pg.Pool({
    connectionString, max: settings.dbPoolMax, connectionTimeoutMillis: 15_000,
    // Encrypted like the Python app's default ("prefer"), which also does not check the server certificate.
    ...(!local && !/sslmode=/.test(connectionString) && { ssl: { rejectUnauthorized: false } }),
    ...(schema !== "public" && { onConnect: (client) => client.query(`SET search_path TO "${schema}"`) }),
  });
  pool.on("error", () => {}); // an idle connection dropped by the server is replaced on the next query
  return pool;
}

export async function closePool() {
  const old = pool;
  pool = null;
  await old?.end();
}

async function transaction(work) {
  const client = await getPool().connect();
  try {
    await client.query("BEGIN");
    const result = await work(client);
    await client.query("COMMIT");
    return result;
  } catch (err) {
    await client.query("ROLLBACK").catch(() => {});
    throw err;
  } finally {
    client.release();
  }
}

/** Create any missing table from supabase/schema.sql (safe to repeat). */
export async function init() {
  const script = readFileSync(join(PROJECT_DIR, "supabase", "schema.sql"), "utf8");
  const schema = settings.databaseSchema();
  await transaction(async (client) => {
    if (schema !== "public") {
      await client.query(`CREATE SCHEMA IF NOT EXISTS "${schema}"`);
      await client.query(`SET search_path TO "${schema}"`);
    }
    await client.query("SELECT pg_advisory_xact_lock(7002)");
    await client.query(script);
  });
}

const rows = async (sql, params = []) => (await getPool().query(sql, params)).rows;
const one = async (sql, params) => (await rows(sql, params))[0] ?? null;

export const userByName = (name) => one("SELECT * FROM users WHERE lower(username)=lower($1)", [name.trim()]);
export const userById = (id) => one("SELECT * FROM users WHERE id=$1", [id]);
export const listUsers = () => rows("SELECT id,username,full_name,role,active,created_at,last_login FROM users ORDER BY id");
export const createUser = async (username, fullName, role, passwordHash) =>
  (await one("INSERT INTO users(username,full_name,role,password_hash,created_at) VALUES($1,$2,$3,$4,$5) RETURNING id",
    [username.trim(), fullName.trim(), role, passwordHash, iso()])).id;

export async function updateUser(id, fields) {
  const names = ["full_name", "role", "active", "password_hash", "last_login"].filter((k) => k in fields);
  if (!names.length) return;
  await rows(`UPDATE users SET ${names.map((k, i) => `${k}=$${i + 1}`).join(", ")} WHERE id=$${names.length + 1}`,
    [...names.map((k) => fields[k]), id]);
}

export const activeAdminCount = async () => (await one("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND active=1")).n;
export const createSession = (sid, userId) => {
  const now = new Date();
  return rows("INSERT INTO sessions VALUES($1,$2,$3,$3,$4,0)",
    [sid, userId, iso(now), iso(new Date(now.getTime() + settings.sessionMaxHours * 3_600_000))]);
};
export const getSession = (sid) => one("SELECT * FROM sessions WHERE id=$1", [sid]);
export const touchSession = (sid) => rows("UPDATE sessions SET last_seen=$1 WHERE id=$2", [iso(), sid]);
export const revokeSession = (sid) => rows("UPDATE sessions SET revoked=1 WHERE id=$1", [sid]);
export const revokeUserSessions = (userId, exceptSid = "") =>
  rows("UPDATE sessions SET revoked=1 WHERE user_id=$1 AND id<>$2", [userId, exceptSid]);

export const audit = (user, action, detail = "") =>
  rows("INSERT INTO audit(at,user_id,username,action,detail) VALUES($1,$2,$3,$4,$5)",
    [iso(), user?.id ?? null, user?.username ?? null, action, detail]);
export const recentAudit = (limit) => rows("SELECT at,username,action,detail FROM audit ORDER BY id DESC LIMIT $1", [limit]);
