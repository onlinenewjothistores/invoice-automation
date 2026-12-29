// backend/api/security.py. Hashes are interchangeable with the Python app, so existing accounts keep working.
import { createHmac, randomBytes, scrypt, timingSafeEqual } from "node:crypto";
import { promisify } from "node:util";
import { settings } from "./settings.js";

const derive = promisify(scrypt);
const N = 2 ** 15, R = 8, P = 1;
const options = (n, r, p) => ({ N: n, r, p, maxmem: 128 * 1024 * 1024 });

export async function hashPassword(password) {
  const salt = randomBytes(16);
  const key = await derive(password, salt, 32, options(N, R, P));
  return `scrypt$${N}$${R}$${P}$${salt.toString("base64")}$${key.toString("base64")}`;
}

export async function verifyPassword(password, stored) {
  try {
    const [, n, r, p, salt, expected] = stored.split("$");
    const key = await derive(password, Buffer.from(salt, "base64"), 32, options(Number(n), Number(r), Number(p)));
    return timingSafeEqual(key, Buffer.from(expected, "base64"));
  } catch {
    return false;
  }
}

export function checkPasswordPolicy(password) {
  if ([...password].length < settings.minPasswordLength) return `Password must be at least ${settings.minPasswordLength} characters.`;
  if (password.toLowerCase() === password || password.toUpperCase() === password || !/\p{Nd}/u.test(password)) {
    return "Password needs upper-case and lower-case letters and a digit.";
  }
  return null;
}

export const newToken = () => randomBytes(32).toString("base64url");
/** What the database stores: HMAC of the token with the server secret. */
export const tokenId = (token) => createHmac("sha256", settings.secretKey()).update(token).digest("hex");
