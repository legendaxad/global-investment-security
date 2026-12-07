import type { NextRequest } from "next/server";

import { register } from "@/lib/server/auth-handlers";

export const dynamic = "force-dynamic";

export function POST(request: NextRequest) {
  return register(request);
}
