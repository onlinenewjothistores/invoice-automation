// Accounts and sessions work across both apps.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { checkPasswordPolicy, hashPassword, tokenId, verifyPassword } from "../src/security.js";

const root = (p) => fileURLToPath(new URL(`../../${p}`, import.meta.url));
const python = [root(".venv/Scripts/python.exe"), root(".venv/bin/python")].find(existsSync) ?? "python";
process.env.APP_SECRET_KEY = "test-only-secret";

test("password hashes and session ids are the same as the Python app's", async () => {
  const password = "Str0ng-Passw0rd-€";
  const r = JSON.parse(execFileSync(python, ["-X", "utf8", fileURLToPath(new URL("auth.py", import.meta.url))],
    { input: JSON.stringify({ password, nodeHash: await hashPassword(password), token: "abc123" }) }));
  assert.equal(r.verified, true, "Python accepts a Node hash");
  assert.equal(await verifyPassword(password, r.hash), true, "Node accepts a Python hash");
  assert.equal(await verifyPassword("wrong", r.hash), false);
  assert.equal(tokenId("abc123"), r.tokenId);
  assert.ok(checkPasswordPolicy("alllowercase1"));
  assert.equal(checkPasswordPolicy("Str0ng-Passw0rd"), null);
});
