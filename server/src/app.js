// backend/api/main.py: the JSON API under /api and the built screens from web/.
import { existsSync } from "node:fs";
import { join } from "node:path";
import express from "express";
import { adminRouter } from "./adminUsers.js";
import { authRouter } from "./auth.js";
import { HttpError } from "./httpError.js";
import { PROJECT_DIR } from "./settings.js";

export const APP_VERSION = "0.6.0 (POC)";

export function createApp() {
  const app = express();
  app.disable("x-powered-by");
  app.use((req, res, next) => {
    res.set({ "X-Content-Type-Options": "nosniff", "X-Frame-Options": "SAMEORIGIN", "Referrer-Policy": "same-origin" });
    if (req.path.startsWith("/api/")) res.set("Cache-Control", "no-store");
    next();
  });
  app.use("/api", express.json({ limit: "1mb" }));
  app.get("/api/health", (_req, res) => res.json({ status: "ok", version: APP_VERSION }));
  app.use("/api/auth", authRouter);
  app.use("/api/admin", adminRouter);
  app.use("/api", () => { throw new HttpError(404, "Not found."); });

  const web = join(PROJECT_DIR, "web");
  if (existsSync(web)) {
    app.use(express.static(web, { index: false }));
    app.get("/{*path}", (_req, res) => res.sendFile("index.html", { root: web }));
  }

  app.use((err, _req, res, _next) => {
    const status = err.status ?? 500;
    if (status >= 500) console.error(err);
    const message = status >= 500 ? "Something went wrong on the server." : err.message;
    res.status(status).json({ error: { ...(err.kind && { kind: err.kind }), message } });
  });
  return app;
}
