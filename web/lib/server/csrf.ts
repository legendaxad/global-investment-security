import { siteOrigin } from "./config";

const SAFE_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/**
 * CSRF defence for state-changing requests: the Origin header must be our own site.
 * Browsers always send Origin on POST/PUT/PATCH/DELETE, so a missing one is rejected too.
 */
export function originAllowed(method: string, origin: string | null): boolean {
  if (SAFE_METHODS.has(method.toUpperCase())) return true;
  if (!origin) return false;
  try {
    return new URL(origin).origin === siteOrigin();
  } catch {
    return false;
  }
}
