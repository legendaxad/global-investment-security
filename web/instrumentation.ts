import type { Instrumentation } from "next";

export function register() {}

/** Server-side errors go to Sentry when SENTRY_DSN is set (see lib/server/sentry.ts). */
export const onRequestError: Instrumentation.onRequestError = async (error, request) => {
  if (process.env["NEXT_RUNTIME"] !== "nodejs") return;
  const { reportError } = await import("@/lib/server/sentry");
  await reportError(error, { path: request.path, method: request.method });
};
