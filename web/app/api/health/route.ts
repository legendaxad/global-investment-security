import { backendUrl } from "@/lib/server/config";

export const dynamic = "force-dynamic";

/**
 * Public health check for uptime monitors (through Nginx at /api/health). Reports only
 * "ok" or "degraded": no versions, hosts or error details.
 */
export async function GET() {
  let backendOk = false;
  try {
    const res = await fetch(`${backendUrl()}/health`, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    backendOk = res.ok;
  } catch {
    backendOk = false;
  }
  return Response.json(
    { status: backendOk ? "ok" : "degraded" },
    { status: backendOk ? 200 : 503, headers: { "Cache-Control": "no-store" } },
  );
}
