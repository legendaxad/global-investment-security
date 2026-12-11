/**
 * REGISTRATION_MODE as the backend reports it (GET /auth/registration). Server-only.
 * If it can't be read the answer is "invite": the backend decides anyway, and asking for a
 * code is the safe guess for production.
 */
import { callBackend } from "./backend";

export type Mode = "open" | "invite" | "closed";
const MODES: readonly Mode[] = ["open", "invite", "closed"];

export async function registrationMode(): Promise<Mode> {
  try {
    const response = await callBackend({ method: "GET", path: "auth/registration" });
    if (response.ok) {
      const { mode } = (await response.json()) as { mode?: unknown };
      const known = MODES.find((m) => m === mode);
      if (known) return known;
    }
  } catch {
    // fall through
  }
  return "invite";
}
