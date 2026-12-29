// backend/api/settings.py: same environment variables, same .env file in the project folder.
import { randomBytes } from "node:crypto";
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export const PROJECT_DIR = fileURLToPath(new URL("../../", import.meta.url));

/** KEY=VALUE lines; real environment variables win, blank values never override a default. */
function loadDotenv() {
  const file = join(PROJECT_DIR, ".env");
  if (!existsSync(file)) return;
  for (const raw of readFileSync(file, "utf8").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const at = line.indexOf("=");
    const key = line.slice(0, at).trim();
    const value = line.slice(at + 1).trim().replace(/^["']+|["']+$/g, "");
    if (value && process.env[key] === undefined) process.env[key] = value;
  }
}
loadDotenv();

const env = (name, fallback = "") => (process.env[name] ?? "").trim() || fallback;

export const settings = {
  sessionIdleMinutes: Number(env("APP_SESSION_IDLE_MINUTES", "30")),
  sessionMaxHours: Number(env("APP_SESSION_MAX_HOURS", "12")),
  cookieName: "aia_session",
  cookieSecure: env("APP_COOKIE_SECURE") === "1",
  devOrigins: env("APP_DEV_ORIGINS").split(",").filter(Boolean),
  minPasswordLength: 10,
  maxLoginFailures: 5,
  lockoutMinutes: 10,
  dbPoolMax: Number(env("APP_DB_POOL_MAX", "10")),
  databaseUrl: () => env("APP_DATABASE_URL"),
  databaseSchema: () => env("APP_DATABASE_SCHEMA", "public"),
  secretKey() {
    if (process.env.APP_SECRET_KEY) return process.env.APP_SECRET_KEY;
    const dir = env("APP_INSTANCE_DIR", join(PROJECT_DIR, "instance"));
    mkdirSync(dir, { recursive: true });
    const file = join(dir, "auth_secret.key");
    if (!existsSync(file)) {
      writeFileSync(file, randomBytes(48).toString("base64url"), "utf8");
      try { chmodSync(file, 0o600); } catch { /* not supported on this system */ }
    }
    return readFileSync(file, "utf8").trim();
  },
};
