import { expect, test } from "@playwright/test";

import { PASSWORD, freshTotp, login, registerAndLogin, totp } from "./helpers";

test("2FA: enable in settings → logout → login requires the code → succeeds", async ({ page }) => {
  const email = await registerAndLogin(page, "twofa");
  await page.goto("/settings");
  await expect(page.getByTestId("twofa-status")).toHaveText("Off");
  await page.getByRole("button", { name: "Enable 2FA" }).click();
  await expect(page.getByRole("img", { name: "QR code for your authenticator app" })).toBeVisible();
  const secret = (await page.getByTestId("totp-secret").textContent())!.trim();
  const first = totp(secret);
  await page.getByLabel("2. Enter the 6-digit code it shows").fill(first);
  await page.getByRole("button", { name: "Turn on 2FA" }).click();

  const codes = page.getByTestId("recovery-codes").locator("li");
  await expect(codes).toHaveCount(10);
  const done = page.getByRole("button", { name: "Done" });
  await expect(done).toBeDisabled();
  await page.getByLabel("I saved my recovery codes").check();
  await page.screenshot({ path: "screenshots/settings.png", fullPage: true });
  await done.click();
  await expect(page.getByTestId("twofa-status")).toHaveText("On");
  await expect(codes).toHaveCount(0); // shown once only

  await page.getByRole("button", { name: "Account menu" }).click();
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page).toHaveURL(/\/login$/);
  await login(page, email);
  await expect(page).toHaveURL(/\/login\/2fa/);
  // The mfa token lives in an httpOnly cookie, not in JS.
  expect(await page.evaluate(() => document.cookie)).not.toContain("gis_mfa");

  await page.getByLabel("Code").fill("000000");
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page.getByText("That code is not valid.")).toBeVisible();

  await page.getByLabel("Code").fill(await freshTotp(page, secret, first));
  await page.getByRole("button", { name: "Verify" }).click();
  await expect(page).toHaveURL(/\/dashboard$/);
});

test("Telegram: settings shows a code, a deep link and a countdown", async ({ page }) => {
  await registerAndLogin(page, "telegram");
  await page.goto("/settings");
  await expect(page.getByTestId("telegram-status")).toContainText("Telegram is not linked.");
  await page.getByRole("button", { name: "Link Telegram" }).click();
  const code = page.getByTestId("telegram-code");
  await expect(code).toHaveText(/^\/link [23456789A-HJ-NP-Z]{8}$/);
  const value = (await code.textContent())!.replace("/link ", "");
  await expect(page.getByTestId("telegram-deep-link")).toHaveAttribute("href", new RegExp(`^https://t\\.me/\\w+\\?start=${value}$`));
  await expect(page.getByTestId("telegram-deep-link")).toHaveAttribute("rel", "noopener noreferrer");
  await expect(page.getByRole("img", { name: "QR code that opens the bot in Telegram" })).toBeVisible();
  await expect(page.getByText(/Code expires in (10:00|9:\d\d)/)).toBeVisible();
});

test("language: the switcher saves to the profile and the UI follows", async ({ page }) => {
  await registerAndLogin(page, "lang");
  await page.getByRole("button", { name: "Account menu" }).click(); // the switcher is in this menu
  await page.getByRole("combobox", { name: "Language" }).first().selectOption("uz");
  await expect(page.getByRole("heading", { name: /Salom, E2E lang/ })).toBeVisible();
  await page.goto("/settings");
  await expect(page.getByLabel("Til")).toHaveValue("uz");
  await expect(page.locator("html")).toHaveAttribute("lang", "uz");
  await expect(page.getByText("Kechiktirilgan ma’lumotlar. Ta’limiy ma’lumot, moliyaviy maslahat emas.").first()).toBeVisible();
});

test("delete my account: password + confirmation → logged out → the login no longer works", async ({ page }) => {
  const email = await registerAndLogin(page, "delete");
  await page.goto("/settings");
  await page.getByRole("button", { name: "Delete my account" }).click();
  await page.getByRole("button", { name: "Delete forever" }).click();
  await expect(page.getByText("Tick the box to confirm.")).toBeVisible(); // nothing sent yet
  await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
  await page.getByLabel("I understand this cannot be undone.").check();
  await page.getByRole("button", { name: "Delete forever" }).click();
  await expect(page).toHaveURL(/\/$/);
  await page.goto("/dashboard");
  await expect(page).toHaveURL(/\/login\?next=%2Fdashboard/);
  await login(page, email);
  await expect(page.getByRole("alert").filter({ hasText: "Wrong email or password." })).toBeVisible();
});
