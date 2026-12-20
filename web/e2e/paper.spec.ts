import { execFileSync } from "node:child_process";
import { resolve } from "node:path";

import { expect, test } from "@playwright/test";

import { login, registerAndLogin, uniqueEmail } from "./helpers";

// Needs PAPER_TRADING_ENABLED=on (as in .env.example) and market data for AAPL (a quote for
// the estimate). The fill is "mocked" with the development-only script app.scripts.paper_fill,
// which runs the real fill code with a made-up quote at the order's fill time, so the test
// doesn't depend on NYSE hours or wait 15 minutes. Same container rules as admin.spec.ts.
const BACKEND_CONTAINER = process.env.E2E_BACKEND_CONTAINER;
const REPO_ROOT = resolve(process.cwd(), "..");

function fillNow(email: string, price: string): string {
  const cli = ["python", "-m", "app.scripts.paper_fill", "--email", email, "--price", price];
  const command = BACKEND_CONTAINER ? ["exec", BACKEND_CONTAINER, ...cli] : ["compose", "exec", "-T", "backend", ...cli];
  return execFileSync("docker", command, { cwd: REPO_ROOT, encoding: "utf8", stdio: ["pipe", "pipe", "pipe"] });
}

test("paper trading: order ticket → pending → (mocked) fill → position, all marked as a simulation", async ({ page }) => {
  test.setTimeout(120_000);
  const email = await registerAndLogin(page, "paper");

  // The nav shows the simulator; the portfolio starts with $100,000 of virtual money.
  await page.getByRole("button", { name: "My portfolio" }).click();
  await page.getByRole("link", { name: "Paper trading" }).first().click();
  await expect(page).toHaveURL(/\/paper$/);
  await expect(page.getByTestId("simulation-banner")).toContainText("Simulation · virtual money");
  await expect(page.getByTestId("paper-cash")).toHaveText("$100,000.00");
  await expect(page.getByText("No positions yet.", { exact: false })).toBeVisible();

  // Ticket on the stock page: estimate, then the simulation confirmation, then place.
  await page.goto("/stocks/AAPL");
  const ticket = page.getByTestId("paper-ticket");
  await expect(ticket.getByTestId("simulation-banner")).toBeVisible();
  await ticket.getByLabel("Shares").fill("2");
  await ticket.getByRole("button", { name: "Get estimate" }).click();
  await expect(ticket.getByTestId("paper-estimate")).toContainText("Fee");
  const confirm = ticket.getByRole("group", { name: "Simulation · virtual money" });
  await expect(confirm).toContainText("Place a simulated Buy order for 2 AAPL? No real money is used");
  await confirm.getByRole("button", { name: "Place simulated order" }).click();
  await expect(ticket.getByText(/Simulated order placed/)).toBeVisible();

  // Pending on /paper, with its cash reserved.
  await page.goto("/paper");
  const pending = page.locator('tr[data-status="pending"]');
  await expect(pending).toHaveCount(1);
  await expect(pending).toContainText("2 AAPL");
  await expect(page.getByTestId("paper-cash")).toHaveText("$100,000.00"); // reserved, not spent yet

  // The fill job runs (mocked quote $200): 2 × 200.10 (5 bps slippage) = 400.20, fee $1 (the minimum).
  expect(fillNow(email, "200")).toContain("filled=1");
  await page.reload();
  const position = page.getByTestId("paper-position-AAPL");
  await expect(position).toBeVisible();
  await expect(position).toContainText("× 2");
  await expect(page.getByTestId("paper-cash")).toHaveText("$99,598.80");
  await expect(page.locator('tr[data-status="pending"]')).toHaveCount(0);

  await page.getByRole("link", { name: "All orders" }).click();
  await expect(page.locator('tr[data-status="filled"]')).toContainText("Filled");
  await expect(page.getByTestId("simulation-banner")).toBeVisible();

  // The fill notification says it was virtual.
  await page.goto("/notifications");
  await expect(page.getByText(/Bought 2 AAPL at \$200\.10 \(virtual\)/)).toBeVisible();
  await expect(page.getByText(/No real trade was made/).first()).toBeVisible();
});

test("forgot password: same answer for a known and an unknown email; the link goes only to Telegram", async ({ page }) => {
  const email = await registerAndLogin(page, "forgot");
  await page.context().clearCookies();
  await page.context().addCookies([{ name: "NEXT_LOCALE", value: "en", url: process.env.E2E_BASE_URL ?? "http://localhost:3000" }]);

  const answers: string[] = [];
  for (const address of [email, uniqueEmail("nobody")]) {
    await page.goto("/login");
    await page.getByRole("link", { name: "Forgot password?" }).click();
    await expect(page).toHaveURL(/\/forgot-password$/);
    await page.getByLabel("Email").fill(address);
    const response = page.waitForResponse((r) => r.url().endsWith("/api/auth/forgot-password"));
    await page.getByRole("button", { name: "Send reset link" }).click();
    const res = await response;
    expect(res.status()).toBe(202);
    answers.push(await res.text());
    await expect(page.getByText(/a reset link is on its way to your Telegram chat/)).toBeVisible();
  }
  expect(answers[0]).toBe(answers[1]); // no account enumeration

  // The account (no Telegram linked) still logs in with its old password: nothing changed.
  await page.getByRole("link", { name: "Back to log in" }).click();
  await login(page, email);
  await expect(page).toHaveURL(/\/dashboard$/);
});
