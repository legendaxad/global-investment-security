import { expect, test } from "@playwright/test";

import { PASSWORD, uniqueEmail } from "./helpers";

/**
 * The client-IP chain end to end: browser -> (Nginx) -> web BFF -> backend.
 *
 * Nginx sets X-Real-IP to the TCP peer; here we play Nginx by sending X-Real-IP straight to
 * the web container, so the stack must run with TRUST_PROXY_HEADERS=true and the web port
 * reachable (the dev compose: `TRUST_PROXY_HEADERS=true docker compose up -d`). Through the
 * real Nginx you can't do this, which is the point: it overwrites the header.
 */
const enabled = process.env.E2E_TRUSTED_PROXY === "1";
const base = process.env.E2E_BASE_URL ?? "http://localhost:3000";
const origin = new URL(base).origin;

test.skip(!enabled, "needs a stack with TRUST_PROXY_HEADERS=true (set E2E_TRUSTED_PROXY=1)");

test("two client IPs do not share the login limit", async ({ request }) => {
  const email = uniqueEmail("ip");
  const register = await request.post("/api/auth/register", {
    headers: { Origin: origin, "X-Real-IP": "198.51.100.200" },
    data: { email, password: PASSWORD, display_name: "E2E ip" },
  });
  expect(register.status()).toBe(201);

  const attacker = { Origin: origin, "X-Real-IP": "198.51.100.66", "X-Forwarded-For": "203.0.113.1" };
  const statuses: number[] = [];
  for (let i = 0; i < 6; i++) {
    const res = await request.post("/api/auth/login", { headers: attacker, data: { email, password: "wrong-password-123" } });
    statuses.push(res.status());
  }
  // 5 failures per (ip + email), then that client is blocked.
  expect(statuses).toEqual([401, 401, 401, 401, 401, 429]);

  // A spoofed X-Forwarded-For doesn't move the attacker to a fresh bucket: the BFF ignores it.
  const spoof = await request.post("/api/auth/login", {
    headers: { ...attacker, "X-Forwarded-For": "203.0.113.99" },
    data: { email, password: "wrong-password-123" },
  });
  expect(spoof.status()).toBe(429);

  // The real user, from another address, still gets in.
  const victim = await request.post("/api/auth/login", {
    headers: { Origin: origin, "X-Real-IP": "198.51.100.10" },
    data: { email, password: PASSWORD },
  });
  expect(victim.status()).toBe(200);
});
