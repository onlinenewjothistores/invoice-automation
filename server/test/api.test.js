// Sign-in and user management over HTTP. Uses a throw-away schema of the Supabase TEST project when
// APP_TEST_DATABASE_URL is set, otherwise a PostgreSQL held in memory. The live database is never used.
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
import { after, before, test } from "node:test";
import { settings } from "../src/settings.js";

let url = (process.env.APP_TEST_DATABASE_URL ?? "").trim();
const skip = url && url === settings.databaseUrl() ? "APP_TEST_DATABASE_URL is the live database – refusing to use it" : false;
let memory, socket;
const schema = `t_node_${randomBytes(6).toString("hex")}`;
const PASSWORD = "Str0ng-Passw0rd";
let db, server, base;

before(async () => {
  if (skip) return;
  if (!url) {
    const { PGlite } = await import("@electric-sql/pglite");
    const { PGLiteSocketServer } = await import("@electric-sql/pglite-socket");
    memory = await PGlite.create();
    socket = new PGLiteSocketServer({ db: memory, host: "127.0.0.1", port: 0 });
    await socket.start();
    url = `postgresql://postgres:postgres@${socket.getServerConn()}/postgres?sslmode=disable`;
    settings.dbPoolMax = 1; // the in-memory database serves one connection at a time
  }
  Object.assign(process.env, { APP_DATABASE_URL: url, APP_DATABASE_SCHEMA: schema, APP_SECRET_KEY: "test-only-secret" });
  db = await import("../src/db.js");
  const { createApp } = await import("../src/app.js");
  const { hashPassword } = await import("../src/security.js");
  await db.init();
  await db.createUser("admin1", "Admin One", "admin", await hashPassword(PASSWORD));
  server = createApp().listen(0, "127.0.0.1");
  await new Promise((r) => server.once("listening", r));
  base = `http://127.0.0.1:${server.address().port}`;
});

after(async () => {
  if (skip) return;
  server?.close();
  await db.getPool().query(`DROP SCHEMA IF EXISTS "${schema}" CASCADE`);
  await db.closePool();
  await socket?.stop();
  await memory?.close();
});

async function call(method, path, { body, token, cookie, origin = base } = {}) {
  const res = await fetch(base + path, {
    method,
    headers: {
      ...(body && { "Content-Type": "application/json" }), ...(token && { Authorization: `Bearer ${token}` }),
      ...(cookie && { Cookie: cookie }), ...(origin && { Origin: origin }),
    },
    body: body && JSON.stringify(body),
  });
  return { status: res.status, data: await res.json(), cookie: res.headers.get("set-cookie") };
}
const login = (username, password = PASSWORD) => call("POST", "/api/auth/login", { body: { username, password } });

test("sign-in, cookie, cross-site protection and sign-out", { skip }, async () => {
  assert.equal((await call("GET", "/api/auth/me")).status, 401);
  assert.equal((await login("admin1", "wrong")).data.error.message, "Invalid username or password.");
  const signed = await login("ADMIN1");
  assert.equal(signed.status, 200);
  assert.equal(signed.data.user.role, "admin");
  assert.match(signed.cookie, /aia_session=.*HttpOnly.*SameSite=Strict/i);
  const cookie = signed.cookie.split(";")[0];
  assert.equal((await call("GET", "/api/auth/me", { cookie })).status, 200);
  assert.equal((await call("POST", "/api/auth/tab-session", { cookie, origin: "http://evil.example" })).status, 403);
  const { token } = (await call("POST", "/api/auth/tab-session", { cookie })).data;
  assert.equal((await call("POST", "/api/auth/logout", { token })).status, 200);
  assert.equal((await call("GET", "/api/auth/me", { token })).status, 401);
});

test("user management and roles", { skip }, async () => {
  const admin = (await login("admin1")).data.token;
  const create = (body) => call("POST", "/api/admin/users", { token: admin, body });
  assert.equal((await create({ username: "carol", password: "weak" })).status, 422);
  const made = await create({ username: "carol", full_name: "Carol", password: PASSWORD });
  assert.equal(made.status, 201);
  assert.equal((await create({ username: "CAROL", password: PASSWORD })).status, 409);
  const user = (await login("carol")).data.token;
  assert.equal((await call("GET", "/api/admin/users", { token: user })).status, 403);
  const patch = (id, body) => call("PATCH", `/api/admin/users/${id}`, { token: admin, body });
  assert.equal((await patch(made.data.id, { active: false })).status, 200);
  assert.equal((await call("GET", "/api/auth/me", { token: user })).status, 401);
  assert.equal((await patch(1, { role: "user" })).data.error.message, "There must be at least one active administrator.");
  const list = (await call("GET", "/api/admin/users", { token: admin })).data.items;
  assert.deepEqual(list.map((u) => [u.username, u.active]), [["admin1", true], ["carol", false]]);
  assert.ok(!("password_hash" in list[0]));
});

test("five failures lock the name", { skip }, async () => {
  for (let i = 0; i < 5; i++) assert.equal((await login("nobody", "x")).status, 401);
  assert.equal((await login("nobody", "x")).status, 429);
});
