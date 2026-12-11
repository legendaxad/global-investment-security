/** Content-Security-Policy for a page response. Image hosts are listed one by one. */
export const IMAGE_HOSTS = ["https://static.finnhub.io", "https://static2.finnhub.io"]; // company logos
/** Cloudflare Turnstile (the sign-up and request-access CAPTCHA): its script and its iframe. */
export const TURNSTILE_ORIGIN = "https://challenges.cloudflare.com";

export interface CspOptions {
  dev: boolean;
  secure: boolean;
  /** TURNSTILE_SITE_KEY is set: allow Cloudflare's script and frame, nothing else. */
  turnstile?: boolean;
}

export function buildCsp(nonce: string, { dev, secure, turnstile = false }: CspOptions): string {
  // With 'strict-dynamic', browsers ignore host sources in script-src: the Turnstile script is
  // added by our own (nonce'd) code, which 'strict-dynamic' trusts. The host is listed for
  // browsers without 'strict-dynamic' (CSP level 2).
  const scriptHosts = turnstile ? ` ${TURNSTILE_ORIGIN}` : "";
  const directives = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${scriptHosts}${dev ? " 'unsafe-eval'" : ""}`,
    // React/Next and the chart library set inline style attributes; no inline <script> is allowed.
    "style-src 'self' 'unsafe-inline'",
    `img-src 'self' data: blob: ${IMAGE_HOSTS.join(" ")}`,
    "font-src 'self'",
    `connect-src 'self'${dev ? " ws: wss:" : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
    "manifest-src 'self'",
    "worker-src 'self' blob:",
  ];
  // The Turnstile widget is an iframe from Cloudflare; without it frames fall back to default-src.
  if (turnstile) directives.push(`frame-src 'self' ${TURNSTILE_ORIGIN}`);
  if (secure) directives.push("upgrade-insecure-requests");
  return directives.join("; ");
}
