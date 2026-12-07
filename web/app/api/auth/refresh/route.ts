import type { NextRequest } from "next/server";

import { refreshAndRedirect } from "@/lib/server/auth-handlers";

export const dynamic = "force-dynamic";

export function GET(request: NextRequest) {
  return refreshAndRedirect(request);
}
