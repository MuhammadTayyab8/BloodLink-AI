import { createHmac, timingSafeEqual } from "node:crypto";

export const SESSION_COOKIE_NAME = "bloodlink_session";

export interface SessionPayload {
  email: string;
  backendToken: string;
  exp: number;
}

function getSecret(): string {
  return process.env.SESSION_SECRET || process.env.AUTH_SECRET || "bloodlink-local-session-secret";
}

function b64UrlEncode(buf: Buffer | string): string {
  return Buffer.from(buf).toString("base64url");
}

function b64UrlDecode(str: string): Buffer {
  return Buffer.from(str, "base64url");
}

export function signSession(payload: SessionPayload): string {
  const body = b64UrlEncode(JSON.stringify(payload));
  const sig = createHmac("sha256", getSecret()).update(body).digest("base64url");
  return `${body}.${sig}`;
}

export function verifySession(cookieValue?: string): SessionPayload | null {
  if (!cookieValue || !cookieValue.includes(".")) return null;
  const [body, sig] = cookieValue.split(".", 2);
  if (!body || !sig) return null;

  try {
    const expectedSig = createHmac("sha256", getSecret()).update(body).digest();
    const actualSig = b64UrlDecode(sig);
    if (expectedSig.length !== actualSig.length || !timingSafeEqual(expectedSig, actualSig)) {
      return null;
    }
    const parsed = JSON.parse(b64UrlDecode(body).toString("utf-8")) as SessionPayload;
    if (!parsed?.email || !parsed?.backendToken || typeof parsed.exp !== "number") {
      return null;
    }
    if (parsed.exp < Math.floor(Date.now() / 1000)) {
      return null;
    }
    return parsed;
  } catch {
    return null;
  }
}

export function isSafeRedirectPath(path: string | null | undefined): path is string {
  return Boolean(path && path.startsWith("/") && !path.startsWith("//"));
}
