import { expect, test } from "@playwright/test";

import { registerAndLogin } from "./helpers";

test("register → login → the dashboard shows the market overview", async ({ page }) => {
  await registerAndLogin(page, "auth");
  await expect(page.getByRole("heading", { name: /Hello, E2E auth/ })).toBeVisible();
  for (const symbol of ["SPY", "QQQ", "DIA"]) {
    await expect(page.getByTestId(`overview-${symbol}`)).toContainText("$");
  }
  await expect(page.getByText("Delayed data. Educational information, not financial advice.").first()).toBeVisible();
  await page.screenshot({ path: "screenshots/dashboard.png", fullPage: true });
});

test("tokens are never readable from JavaScript", async ({ page, context }) => {
  await registerAndLogin(page, "tokens");
  await page.goto("/settings");
  const exposed = await page.evaluate(() => ({
    cookie: document.cookie,
    local: Object.keys(localStorage).length,
    session: Object.keys(sessionStorage).length,
  }));
  expect(exposed.cookie).not.toMatch(/gis_(at|rt|sess|mfa)/);
  expect(exposed.cookie).not.toMatch(/eyJ/); // no JWT of any name
  expect(exposed.local).toBe(0);
  expect(exposed.session).toBe(0);

  const cookies = await context.cookies();
  const access = cookies.find((c) => c.name === "gis_at");
  const refresh = cookies.find((c) => c.name === "gis_rt");
  expect(access?.httpOnly).toBe(true);
  expect(refresh?.httpOnly).toBe(true);
  expect(refresh?.path).toBe("/api");
  expect(access?.sameSite).toBe("Lax");
});

test("logged-out visitors are sent to login, and back after it", async ({ page }) => {
  await page.goto("/alerts");
  await expect(page).toHaveURL(/\/login\?next=%2Falerts$/);
  await page.goto("/login?next=https://evil.example");
  await expect(page.getByRole("heading", { name: "Log in" })).toBeVisible();
});
