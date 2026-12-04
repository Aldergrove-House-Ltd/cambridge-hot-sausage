import { expect, test } from "@playwright/test";

import { ADMIN_STATE, users } from "../helpers/users";

// Sign in to the admin once through the login form; admin tests reuse the
// saved session (signing in each time would trip the per-username limit).
test("admin signs in", async ({ page }) => {
  await page.goto("/admin/login");
  await page.locator("#username").fill(users.admin.username);
  await page.locator("#password").fill(users.admin.password);
  await page.getByRole("button", { name: /sign in|log in/i }).click();
  await page.waitForURL(/\/admin\/?$/);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.context().storageState({ path: ADMIN_STATE });
});
