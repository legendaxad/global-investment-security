/** Content-Security-Policy for a page response. Image hosts are listed one by one. */
export const IMAGE_HOSTS = ["https://static.finnhub.io", "https://static2.finnhub.io"]; // company logos

export function buildCsp(nonce: string, { dev, secure }: { dev: boolean; secure: boolean }): string {
  const directives = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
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
  if (secure) directives.push("upgrade-insecure-requests");
  return directives.join("; ");
}
