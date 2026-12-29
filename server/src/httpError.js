export class HttpError extends Error {
  constructor(status, message, kind) {
    super(message);
    this.status = status;
    this.kind = kind;
  }
}

/** The named body fields must be text (the FastAPI request models). */
export function requireStrings(body, ...names) {
  const bad = names.filter((n) => typeof body?.[n] !== "string");
  if (bad.length) throw new HttpError(422, bad.map((n) => `${n}: Field required`).join("; "), "Invalid request");
  return body;
}
