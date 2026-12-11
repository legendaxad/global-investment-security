import { expect, test } from "@playwright/test";

import { registerAndLogin } from "./helpers";

test("no CSP violations or console errors on any page", async ({ page }) => {
  const problems: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error") problems.push(m.text());
  });
  page.on("pageerror", (e) => problems.push(e.message));
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => {
      console.error(`CSP violation: ${e.violatedDirective} ${e.blockedURI} ${e.sourceFile}:${e.lineNumber}:${e.columnNumber} ${e.sample}`);
    });
  });
  await registerAndLogin(page, "csp");
  for (const path of ["/dashboard", "/search", "/stocks/AAPL", "/watchlists", "/alerts", "/notifications", "/settings", "/paper", "/paper/orders", "/request-access", "/forgot-password", "/"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
  }
  await page.goto("/settings");
  await page.getByRole("button", { name: "Link Telegram" }).click(); // data: QR image
  await expect(page.getByRole("img", { name: "QR code that opens the bot in Telegram" })).toBeVisible();
  await page.goto("/stocks/AAPL");
  await expect(page.getByRole("img", { name: "Apple Inc. logo" })).toBeVisible(); // logo host allowed
  await expect(page.getByTestId("stock-chart").locator("canvas").first()).toBeVisible();
  expect(problems).toEqual([]);
});
