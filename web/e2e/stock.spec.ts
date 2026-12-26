import { expect, test } from "@playwright/test";

import { registerAndLogin } from "./helpers";

test("search apple → AAPL → chart → add to watchlist → listed on /watchlists", async ({ page }) => {
  await registerAndLogin(page, "stock");
  await page.getByRole("link", { name: "Search" }).first().click();
  await page.getByLabel("Company name or ticker").fill("apple");
  const result = page.getByRole("link", { name: /AAPL.*Apple/i });
  await expect(result).toBeVisible();
  await result.click();
  await expect(page).toHaveURL(/\/stocks\/AAPL$/);

  await expect(page.getByRole("heading", { level: 1 })).toContainText(/Apple/i);
  await expect(page.locator('[title="Prices are delayed by up to 15 minutes"]').first()).toBeVisible();
  // The chart draws on canvases inside its container.
  const chart = page.getByTestId("stock-chart");
  await expect(chart.locator("canvas").first()).toBeVisible();
  const box = await chart.boundingBox();
  expect(box!.width).toBeGreaterThan(300);
  await page.getByRole("radio", { name: "3M" }).click();
  await expect(page.getByRole("radio", { name: "3M" })).toHaveAttribute("aria-checked", "true");
  await expect(chart.locator("canvas").first()).toBeVisible();
  await expect(page.getByText("Market cap")).toBeVisible();
  // No real trading: only the paper ticket's "Get estimate" (virtual money), never buy/sell/order buttons.
  await expect(page.getByRole("button", { name: /\b(buy|sell|order|trade)\b/i })).toHaveCount(0);
  await page.screenshot({ path: "screenshots/stock.png", fullPage: true });

  // New accounts get a default "My Watchlist" from the backend.
  const card = page.getByRole("region", { name: "Add to watchlist" });
  await expect(card.getByLabel("Watchlist")).toHaveValue(/.+/);
  await card.getByRole("button", { name: "Add" }).click();
  await expect(card.getByText("Added to My Watchlist.")).toBeVisible();
  await card.getByRole("button", { name: "Add" }).click(); // twice -> translated conflict error
  await expect(card.getByText("This stock is already in that watchlist.")).toBeVisible();

  await page.getByRole("button", { name: "My portfolio" }).click();
  await page.getByRole("link", { name: "Watchlists" }).first().click();
  const list = page.getByTestId("watchlists");
  await expect(list).toContainText("My Watchlist");
  await expect(list).toContainText("1 stock");
  await page.getByRole("link", { name: "Open My Watchlist" }).click();
  await expect(page.getByRole("link", { name: /AAPL/ })).toBeVisible();
});

test("phone width (375 px): stock and watchlist pages don't scroll sideways", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 800 });
  await registerAndLogin(page, "phone");
  for (const path of ["/stocks/MSFT", "/watchlists", "/dashboard", "/alerts", "/settings"]) {
    await page.goto(path);
    await page.waitForLoadState("networkidle");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, path).toBeLessThanOrEqual(0);
  }
  await page.goto("/stocks/MSFT");
  await expect(page.getByTestId("stock-chart").locator("canvas").first()).toBeVisible();
  await page.getByRole("button", { name: "Open menu" }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Alerts" })).toBeVisible();
  await page.screenshot({ path: "screenshots/stock-phone.png", fullPage: true });
});
