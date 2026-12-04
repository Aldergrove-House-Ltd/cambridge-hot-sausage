import type { Page } from "@playwright/test";

import { expect, hydrated, test } from "./helpers/app";
import { fixture } from "./helpers/backend";
import { users } from "./helpers/users";
import { FRONTEND_URL } from "../scripts/env.mjs";

async function signIn(page: Page, username: string, password: string) {
  await page.goto("/admin/login");
  await (await hydrated(page.locator("#username"))).fill(username);
  await page.locator("#password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

const loginError = (page: Page) => page.getByRole("alert").filter({ hasText: /credentials|attempts/i });

test.describe("staff sign-in", () => {
  test("the admin area sends signed-out visitors to the login page", async ({ page }) => {
    await page.goto("/admin/orders");
    await expect(page).toHaveURL(/\/admin\/login$/);
    await expect(page.getByRole("heading", { name: "Orders" })).toHaveCount(0);
  });

  test("a wrong password, and a customer's right one, get the same answer", async ({ page }) => {
    await signIn(page, users.staffUi.username, "not-the-password");
    await expect(loginError(page)).toHaveText("Invalid credentials.");
    // A real, correct customer password must not reveal that the account exists.
    await signIn(page, users.customer.username, users.customer.password);
    await expect(loginError(page)).toHaveText("Invalid credentials.");
    expect((await page.request.get("/api/v1/auth/me")).status()).toBeGreaterThanOrEqual(401);
  });

  test("staff sign in, see the dashboard and sign out", async ({ page }) => {
    await signIn(page, users.staffUi.username, users.staffUi.password);
    await expect(page).toHaveURL(/\/admin\/?$/);
    await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
    await page.getByRole("button", { name: "Logout" }).click();
    await expect(page).toHaveURL(/\/admin\/login$/);
    await page.goto("/admin");
    await expect(page).toHaveURL(/\/admin\/login$/);
  });

  test("guessing passwords for one account is throttled", async ({ page }) => {
    const username = `e2e-guess-${Date.now().toString(36)}`; // fresh, so re-runs start clean
    for (let attempt = 1; attempt <= 5; attempt++) {
      await signIn(page, username, `guess-${attempt}`);
      await expect(loginError(page)).toHaveText("Invalid credentials.");
    }
    await signIn(page, username, "guess-6");
    await expect(loginError(page)).toContainText(/too many/i);
  });

  test("a signed-in customer (not staff) can't use the admin", async ({ page, context }) => {
    const { sessionid } = await fixture<{ sessionid: string }>("customer-session", { username: users.customer.username });
    await context.addCookies([{ name: "sessionid", value: sessionid, url: FRONTEND_URL }]);
    await page.goto("/admin");
    await expect(page).toHaveURL(/\/admin\/login$/);
    for (const endpoint of ["/api/v1/auth/me", "/api/v1/admin/orders", "/api/v1/admin/bookings", "/api/v1/admin/messages"]) {
      expect((await page.request.get(endpoint)).status(), endpoint).toBe(403);
    }
  });
});
