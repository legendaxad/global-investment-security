import type { NextRequest } from "next/server";

import { forgotPassword } from "@/lib/server/auth-handlers";

export const dynamic = "force-dynamic";

export function POST(request: NextRequest) {
  return forgotPassword(request);
}
