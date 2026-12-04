import { test as base, expect, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";

import { waitForStripe } from "./stripe";

// A 1×1 transparent PNG for map tiles: the booking map works the same, and
// the run never calls the OpenStreetMap tile servers.
const TILE = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

export async function stubThirdParties(context: BrowserContext): Promise<void> {
  await context.route(/tile\.openstreetmap\.(fr|org)/, (route) =>
    route.fulfill({ status: 200, contentType: "image/png", body: TILE }),
  );
}

/** Uncaught page errors, collected per page so a test can assert there were none. */
export function collectPageErrors(page: Page): string[] {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  return errors;
}

export const test = base.extend<{ pageErrors: string[] }>({
  context: async ({ context }, use) => {
    await stubThirdParties(context);
    await use(context);
  },
  pageErrors: async ({ page }, use) => {
    await use(collectPageErrors(page));
  },
});
export { expect };

/**
 * Another visitor: a separate browser context (own cookies and storage).
 * Signed out unless a storage state is given; contexts made in a test would
 * otherwise inherit the file's `test.use({ storageState })` (an admin's).
 */
export async function newVisitor(browser: Browser, options: { storageState?: string } = {}) {
  const context = await browser.newContext({
    locale: "en-GB",
    timezoneId: "Europe/London",
    storageState: options.storageState ?? { cookies: [], origins: [] },
  });
  await stubThirdParties(context);
  const page = await context.newPage();
  return { context, page };
}

export function uniqueEmail(tag: string): string {
  return `e2e-${tag}-${Date.now()}-${Math.random().toString(36).slice(2, 7)}@example.com`;
}

/**
 * Server-rendered buttons are visible before React attaches handlers; a
 * click in that gap is lost. Wait until the element is hydrated.
 */
export async function hydrated(locator: Locator): Promise<Locator> {
  await locator.waitFor();
  await expect
    .poll(() => locator.evaluate((el) => Object.keys(el).some((key) => key.startsWith("__reactProps"))), {
      message: "element never hydrated",
    })
    .toBe(true);
  return locator;
}

// ── Shop ───────────────────────────────────────────────────────────────────

export async function addToCart(
  page: Page,
  slug: string,
  options: { variant?: string; quantity?: number } = {},
): Promise<void> {
  await page.goto(`/shop/${slug}`);
  if (options.variant) {
    await (await hydrated(page.getByRole("button", { name: options.variant, exact: true }))).click();
  }
  if (options.quantity && options.quantity > 1) {
    await (await hydrated(page.locator('input[type="number"]'))).fill(String(options.quantity));
  }
  await (await hydrated(page.getByRole("button", { name: /add to cart/i }))).click();
  await expect(page.getByTestId("drawer-checkout")).toBeVisible();
}

/** From the cart page to Stripe Checkout; returns the Stripe session id. */
export async function checkoutFromCart(page: Page): Promise<string> {
  await page.goto("/cart");
  await (await hydrated(page.getByTestId("cart-checkout"))).click();
  return waitForStripe(page);
}

export const cartItems = (page: Page) =>
  page.evaluate(() => JSON.parse(localStorage.getItem("chs-cart") || "[]") as { variantId: number; quantity: number }[]);

// ── Events ─────────────────────────────────────────────────────────────────

function monthsBetween(fromIso: string, toIso: string): number {
  const [fy, fm] = fromIso.split("-").map(Number);
  const [ty, tm] = toIso.split("-").map(Number);
  return (ty - fy) * 12 + (tm - fm);
}

/** Open /events and page the calendar forward to the month of `iso`. */
export async function showCalendarMonth(page: Page, iso: string, path = "/events"): Promise<Locator> {
  await page.goto(path);
  const firstDay = page.locator("[data-date]").first();
  await firstDay.waitFor();
  const shownMonth = (await firstDay.getAttribute("data-date"))!;
  const steps = monthsBetween(shownMonth, iso);
  const next = page.getByRole("button", { name: "Next month" });
  for (let i = 1; i <= steps; i++) {
    const [y, m] = shownMonth.split("-").map(Number);
    const target = new Date(Date.UTC(y, m - 1 + i, 1)).toISOString().slice(0, 7);
    await (await hydrated(next)).click();
    await page.locator(`[data-date^="${target}-"]`).first().waitFor();
  }
  return page.locator(`[data-date="${iso}"]`);
}

/** Pick a date and a time slot; the site then holds it for this visitor. */
export async function holdSlot(page: Page, iso: string, slot = "Lunch", path = "/events"): Promise<void> {
  const day = await showCalendarMonth(page, iso, path);
  await (await hydrated(day)).click();
  await page.locator("[data-slot-id]").filter({ hasText: slot }).click();
  await expect(page.getByTestId("hold-summary")).toBeVisible();
}

/** Click the booking map: near Cambridge (land) or far east (sea, per the Nominatim stub). */
export async function pickLocation(page: Page, where: "cambridge" | "sea" = "cambridge"): Promise<void> {
  const map = page.locator(".leaflet-container");
  await map.waitFor();
  await expect(page.locator(".leaflet-tile-loaded").first()).toBeAttached();
  const box = (await map.boundingBox())!;
  const x = box.width / 2 + (where === "sea" ? Math.min(260, box.width / 2 - 20) : 0);
  await map.click({ position: { x, y: box.height / 2 } });
}

export async function fillBookingForm(page: Page, details: { name: string; email: string; guests?: number }): Promise<void> {
  await page.locator("#num_guests").fill(String(details.guests ?? 40));
  await page.locator("#customer_name").fill(details.name);
  await page.locator("#customer_email").fill(details.email);
  await page.locator("#customer_phone").fill("07400 123456");
}

/** Hold a slot, place the event, fill the form and go to Stripe. */
export async function bookToStripe(
  page: Page,
  iso: string,
  details: { name: string; email: string; guests?: number; slot?: string },
): Promise<string> {
  await holdSlot(page, iso, details.slot);
  await pickLocation(page);
  await expect(page.locator("#customer_name")).toBeVisible();
  await fillBookingForm(page, details);
  await page.getByRole("button", { name: /proceed to payment/i }).click();
  return waitForStripe(page);
}
