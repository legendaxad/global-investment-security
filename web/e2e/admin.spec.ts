import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { PASSWORD, freshTotp, login, registerAndLogin, totp, uniqueEmail } from "./helpers";

// The superadmin is set on the server only (no API): the test runs the same CLI as
// scripts/admin.sh, inside the backend container of the stack under test.
// NOTE: `promote --replace` hands the role to the test's account on that stack.
// By default the dev stack's backend (`docker compose exec` from the repo root, as in CI);
// E2E_BACKEND_CONTAINER names a container directly for any other stack.
const BACKEND_CONTAINER = process.env.E2E_BACKEND_CONTAINER;
const REPO_ROOT = resolve(process.cwd(), "..");
const ADMIN_PASSWORD = "e2e-separate-admin-password";

function adminCli(args: string[], input?: string): string {
  const cli = ["python", "-m", "app.scripts.admin", ...args];
  const command = BACKEND_CONTAINER ? ["exec", "-i", BACKEND_CONTAINER, ...cli] : ["compose", "exec", "-T", "backend", ...cli];
  return execFileSync("docker", command, { input, cwd: REPO_ROOT, encoding: "utf8", stdio: ["pipe", "pipe", "pipe"] });
}

async function enable2fa(page: Page): Promise<{ secret: string; used: string }> {
  await page.goto("/settings");
  await page.getByRole("button", { name: "Enable 2FA" }).click();
  const secret = (await page.getByTestId("totp-secret").textContent())!.trim();
  const used = totp(secret);
  await page.getByLabel("2. Enter the 6-digit code it shows").fill(used);
  await page.getByRole("button", { name: "Turn on 2FA" }).click();
  await page.getByLabel("I saved my recovery codes").check();
  await page.getByRole("button", { name: "Done" }).click();
  await expect(page.getByTestId("twofa-status")).toHaveText("On");
  return { secret, used };
}

async function expectPlain404(page: Page, path: string): Promise<void> {
  const response = await page.goto(path);
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Page not found" })).toBeVisible();
  expect(new URL(page.url()).pathname).toBe(path); // no redirect, nothing that hints at a login
}

test("superadmin: CLI promote → 2FA → /admin unlock → invite → used by a new account; others get 404", async ({ page, browser }) => {
  test.setTimeout(150_000);

  // Before anything: logged out, /admin is just an unknown page.
  await expectPlain404(page, "/admin");
  await expectPlain404(page, "/admin/invites");

  const adminEmail = await registerAndLogin(page, "superadmin");
  await expectPlain404(page, "/admin"); // a normal account, even logged in
  await expect(page.getByRole("link", { name: "Admin" })).toHaveCount(0);
  const { secret, used } = await enable2fa(page);

  expect(adminCli(["promote", "--email", adminEmail, "--replace"])).toContain(adminEmail);
  adminCli(["set-password", "--stdin"], `${ADMIN_PASSWORD}\n`);

  // Now /admin exists for this account, behind the admin password + a fresh code.
  await page.goto("/dashboard");
  await page.reload(); // the nav reads the role again
  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("link", { name: "Admin" }).first().click();
  await expect(page).toHaveURL(/\/admin$/);
  await page.getByLabel("Admin password").fill(PASSWORD); // the login password is not the admin password
  await page.getByLabel("Code").fill(await freshTotp(page, secret, used));
  await page.getByRole("button", { name: "Unlock" }).click();
  await expect(page.getByText("The admin password or code is wrong.")).toBeVisible();

  const second = await freshTotp(page, secret, totp(secret)); // the last code was spent on the failed try
  await page.getByLabel("Admin password").fill(ADMIN_PASSWORD);
  await page.getByLabel("Code").fill(second);
  await page.getByRole("button", { name: "Unlock" }).click();
  await expect(page.getByRole("heading", { name: "System status" })).toBeVisible();
  await expect(page.getByTestId("status-database")).toBeVisible();
  await expect(page.getByTestId("admin-time-left")).toHaveText(/^(30:00|29:\d\d) left$/);

  // Create an invite and copy its code (shown once). With REGISTRATION_MODE=open (the dev
  // stack's default) the Invites tab is hidden, but the page and the invites still work.
  await page.goto("/admin/invites");
  await expect(page.getByRole("link", { name: "Invites" })).toHaveAttribute("aria-current", "page");
  const note = `e2e friend ${Date.now()}`;
  await page.getByLabel("Note").fill(note);
  await page.getByRole("button", { name: "Create" }).click();
  const code = (await page.getByTestId("invite-code").first().textContent())!.trim();
  expect(code).toMatch(/^[A-Z0-9]{4}(-[A-Z0-9]{4}){3}$/);
  await expect(page.getByTestId("invite-link").first()).toContainText(`/register?invite=${code}`);
  await expect(page.getByTestId("invite-row").filter({ hasText: note })).toHaveAttribute("data-status", "unused");

  // A new person signs up with it in a separate browser context, then can't see /admin.
  const other = await browser.newContext();
  const guest = await other.newPage();
  await other.addCookies([{ name: "NEXT_LOCALE", value: "en", url: process.env.E2E_BASE_URL ?? "http://localhost:3000" }]);
  const guestEmail = uniqueEmail("invited");
  await guest.goto(`/register?invite=${code}`);
  await guest.getByLabel("Email").fill(guestEmail);
  await guest.getByLabel("Display name").fill("Invited");
  await guest.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await guest.getByLabel("Confirm password").fill(PASSWORD);
  await guest.getByRole("button", { name: "Create account" }).click();
  await expect(guest).toHaveURL(/\/login\?registered=1/);
  await login(guest, guestEmail);
  await expect(guest).toHaveURL(/\/dashboard$/);
  await expectPlain404(guest, "/admin");
  await expectPlain404(guest, "/admin/users");
  const api = await guest.request.get("/api/bff/admin/status");
  expect(api.status()).toBe(404);
  expect(await api.json()).toEqual({ detail: "Not Found" });
  await other.close();

  // The admin sees the invite as used, by whom.
  await page.reload();
  const row = page.getByTestId("invite-row").filter({ hasText: note });
  await expect(row).toHaveAttribute("data-status", "used");
  await expect(row.getByTestId("invite-used-by")).toContainText(guestEmail);

  // A visitor asks for access on the public form; the admin approves and gets a link.
  const visitorContext = await browser.newContext();
  const visitor = await visitorContext.newPage();
  await visitorContext.addCookies([{ name: "NEXT_LOCALE", value: "en", url: process.env.E2E_BASE_URL ?? "http://localhost:3000" }]);
  // (The home page links to the form only when sign-up isn't open; the form works either way.)
  await visitor.goto("/request-access");
  const requester = uniqueEmail("requester");
  await visitor.getByLabel("Your name").fill("Request Tester");
  await visitor.getByLabel("Email").fill(requester);
  await visitor.getByLabel("Why would you like to join?").fill("I want to follow a few stocks.");
  await visitor.getByRole("button", { name: "Send request" }).click();
  await expect(visitor.getByRole("heading", { name: "Thank you" })).toBeVisible();
  await visitorContext.close();

  await page.getByRole("link", { name: "Requests" }).click();
  const card = page.getByTestId("request-card").filter({ hasText: requester });
  await expect(card).toContainText("I want to follow a few stocks.");
  await card.getByRole("button", { name: "Approve" }).click();
  await expect(card.getByTestId("invite-link")).toContainText("/register?invite=");

  // Phone width: the admin pages don't scroll sideways.
  await page.setViewportSize({ width: 375, height: 800 });
  for (const path of ["/admin", "/admin/invites", "/admin/requests", "/admin/users", "/admin/audit"]) {
    await page.goto(path);
    await expect(page.getByTestId("admin-time-left")).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
  }
  await page.setViewportSize({ width: 1280, height: 800 });

  // Every step is in the audit log.
  await page.getByRole("link", { name: "Audit log" }).click();
  await expect(page.getByTestId("audit-list")).toContainText("admin_invite_created");
  await expect(page.getByTestId("audit-list")).toContainText("admin_login_success");
  await expect(page.getByTestId("audit-list")).toContainText("admin_login_failed");
  await expect(page.getByTestId("audit-list")).toContainText("admin_request_approved");

  // Lock: back to the password form.
  await page.getByRole("button", { name: "Lock" }).click();
  await expect(page.getByLabel("Admin password")).toBeVisible();

  adminCli(["demote"]);
  await expectPlain404(page, "/admin");
});
