import { expect, test } from "@playwright/test";

import { registerAndLogin } from "./helpers";

test("create an alert on the stock page → on /alerts → pause → delete", async ({ page }) => {
  await registerAndLogin(page, "alerts");
  await page.goto("/stocks/AAPL");
  const form = page.getByRole("region", { name: "Create alert" });
  await form.getByLabel("Condition").selectOption("price_above");
  await form.getByLabel("Price (USD)").fill("999999");
  await form.getByLabel("Cooldown (minutes)").fill("30");
  await form.getByRole("button", { name: "Create alert" }).click();
  await expect(page.getByText("Alert created.")).toBeVisible();

  await page.goto("/alerts");
  const active = page.getByTestId("alerts-active");
  await expect(active).toContainText("AAPL at or above $999,999.00");
  await expect(active).toContainText("Now $");

  await active.getByRole("button", { name: "Pause" }).click();
  const paused = page.getByTestId("alerts-paused");
  await expect(paused).toContainText("AAPL at or above $999,999.00");
  await expect(page.getByText("No active alerts.")).toBeVisible();

  page.once("dialog", (d) => void d.accept());
  await paused.getByRole("button", { name: /Delete alert AAPL/ }).click();
  await expect(page.getByText("No paused alerts.")).toBeVisible();
  await expect(page.getByTestId("alert-row")).toHaveCount(0);
});

test("form validation shows translated errors before calling the backend", async ({ page }) => {
  await registerAndLogin(page, "alertval");
  await page.goto("/alerts");
  const form = page.getByRole("region", { name: "New alert" });
  await form.getByLabel("Symbol").fill("AA PL");
  await form.getByLabel("Price (USD)").fill("0");
  await form.getByRole("button", { name: "Create alert" }).click();
  await expect(form.getByText("Enter a ticker such as AAPL.")).toBeVisible();
  await expect(form.getByText("Price: 0.01 to 1,000,000. Percentage: 0.1 to 50.")).toBeVisible();
});
