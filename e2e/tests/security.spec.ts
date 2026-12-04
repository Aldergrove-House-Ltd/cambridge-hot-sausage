import fs from "node:fs";
import path from "node:path";

import {
  addToCart, bookToStripe, cartItems, checkoutFromCart, expect, hydrated, newVisitor, test, uniqueEmail,
} from "./helpers/app";
import { createProduct, fixture, ordersFor, readRunSecrets, variantState } from "./helpers/backend";
import { claimDate } from "./helpers/dates";
import { CARDS, STRIPE_ROUND_TRIP, payAndReturn, waitForStripe } from "./helpers/stripe";
import { ADMIN_STATE } from "./helpers/users";
import { checkoutEvent, deliver, sign } from "./helpers/webhook";
import { CLIENT_DIR, FRONTEND_URL, NEXT_DIST_DIR, STUBS_URL } from "../scripts/env.mjs";

type Pwned = { __pwned?: number };
type Page = import("@playwright/test").Page;
/** Edit the first line of the cart the site keeps in localStorage, as a visitor could in devtools. */
const editFirstLine = (page: Page, changes: Record<string, unknown>) =>
  page.evaluate((changes) => {
    const cart = JSON.parse(localStorage.getItem("chs-cart") || "[]");
    Object.assign(cart[0], changes);
    localStorage.setItem("chs-cart", JSON.stringify(cart));
  }, changes);
const storeRawCart = (page: Page, raw: string) => page.evaluate((raw) => localStorage.setItem("chs-cart", raw), raw);

test.describe("someone else's order or booking", () => {
  test("a paid order's success link shows a stranger nothing", async ({ page, browser }) => {
    const product = await createProduct({ price: "4.00", stock: 3 });
    const email = uniqueEmail("idor-order");
    await addToCart(page, product.slug);
    await checkoutFromCart(page);
    await payAndReturn(page, { card: CARDS.visa, email, name: "Victoria Victim", shipping: true }, /\/checkout\/success$/);
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    const successUrl = page.url();

    const stranger = await newVisitor(browser);
    await stranger.page.goto(successUrl);
    await expect(stranger.page.getByTestId("checkout-status")).toContainText("Order details unavailable here");
    await expect(stranger.page.getByTestId("order-confirmed")).toHaveCount(0);
    const html = await stranger.page.content();
    expect(html).not.toContain(email);
    expect(html).not.toContain("Victoria Victim");
    const sessionId = new URL(successUrl).searchParams.get("session_id")!;
    const api = await stranger.page.request.get(`/api/v1/orders/session?session_id=${sessionId}`);
    expect(api.status()).toBe(403);
    expect(await api.text()).not.toContain(email);
    await stranger.context.close();
  });

  test("a paid booking's success link shows a stranger nothing", async ({ page, browser }) => {
    const date = claimDate();
    const email = uniqueEmail("idor-booking");
    await bookToStripe(page, date, { name: "Barbara Booker", email });
    await payAndReturn(page, { card: CARDS.visa, email }, /\/events\/success$/);
    await expect(page.getByTestId("booking-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    const successUrl = page.url();

    const stranger = await newVisitor(browser);
    await stranger.page.goto(successUrl);
    await expect(stranger.page.getByTestId("checkout-status")).toContainText("Booking details unavailable here");
    await expect(stranger.page.getByTestId("booking-confirmed")).toHaveCount(0);
    const html = await stranger.page.content();
    expect(html).not.toContain(email);
    expect(html).not.toContain("Barbara Booker");
    await stranger.context.close();
  });
});

test.describe("a customer editing their cart in the browser", () => {
  test("a cheaper price typed into the stored cart doesn't change what Stripe charges", async ({ page }) => {
    const product = await createProduct({ name: `Honest Price Sauce ${Date.now().toString(36)}`, price: "8.00", stock: 5 });
    await addToCart(page, product.slug);
    await editFirstLine(page, { price: "0.01", productName: "Free Sauce" });
    await page.goto("/cart");
    // Only the visitor's own display changes (the closed cart drawer holds a hidden copy).
    await expect(page.getByText("Free Sauce").filter({ visible: true }).first()).toBeVisible();
    await (await hydrated(page.getByTestId("cart-checkout"))).click();
    await waitForStripe(page);
    await expect(page.getByTestId("product-summary-total-amount")).toHaveText("£11.50"); // £8.00 + £3.50 post
    await expect(page.getByText(product.name).first()).toBeVisible();
    await expect(page.getByText("Free Sauce")).toHaveCount(0);
  });

  test("quantities beyond the stock, or out of range, never reach Stripe", async ({ page, pageErrors }) => {
    const product = await createProduct({ price: "2.00", stock: 3 });
    await addToCart(page, product.slug);

    await editFirstLine(page, { quantity: 50 });
    await page.goto("/cart");
    await (await hydrated(page.getByTestId("cart-checkout"))).click();
    await expect(page.getByTestId("checkout-error")).toContainText("Only 3 of");
    expect((await cartItems(page))[0].quantity).toBe(3);

    await editFirstLine(page, { quantity: 100 }); // over the per-item limit of 99
    await page.goto("/cart");
    await (await hydrated(page.getByTestId("cart-checkout"))).click();
    await expect(page.getByTestId("checkout-error")).toHaveText("We couldn't start checkout. Please try again.");
    expect(new URL(page.url()).host).toBe(new URL(FRONTEND_URL).host);

    // Nonsense the site drops when it reads the cart, without breaking the page.
    for (const changes of [{ quantity: -5 }, { quantity: 1.5 }, { price: "free" }]) {
      await editFirstLine(page, changes);
      await page.goto("/cart");
      await expect(page.getByRole("heading", { name: "Your cart" })).toBeVisible();
      expect(await cartItems(page)).toEqual([]);
      await addToCart(page, product.slug); // start again from a good cart
    }
    for (const raw of ["[42]", '{"not":"a list"}', "not json"]) {
      await storeRawCart(page, raw);
      await page.goto("/shop");
      await expect(page.getByText("Fitzroy Classic Kit").first()).toBeVisible();
    }
    expect(pageErrors).toEqual([]);
    expect((await variantState(product.variant_id)).checkouts_started).toBe(0);
  });
});

test.describe("webhooks that didn't come from Stripe", () => {
  test("forged, unsigned, replayed and unpaid 'completed' events make no order", async ({ page, request }) => {
    const product = await createProduct({ price: "4.00", stock: 3 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page); // a real session, never paid
    const event = checkoutEvent("checkout.session.completed", { id: sessionId, metadata: { type: "shop_order" } });

    expect((await deliver(request, event, sign(event, { secret: "whsec_attacker_guess" }))).status()).toBe(400);
    expect((await deliver(request, event, "")).status()).toBe(400);
    const tenMinutesAgo = Math.floor(Date.now() / 1000) - 600;
    expect((await deliver(request, event, sign(event, { timestamp: tenMinutesAgo }))).status()).toBe(400);
    // Properly signed (as if the secret leaked): the site still asks Stripe, which says unpaid.
    expect((await deliver(request, event, sign(event))).status()).toBe(200);

    expect(await ordersFor({ session_id: sessionId })).toEqual([]);
    expect((await variantState(product.variant_id)).stock).toBe(3);
  });
});

test.describe("hostile text in content", () => {
  test("a product description can't break out of the page's structured data or run script", async ({ page, pageErrors }) => {
    const product = await createProduct({
      description: '</script><script>window.__pwned=1</script><img src=x onerror="window.__pwned=2"> A **bold** claim.',
    });
    await page.goto(`/shop/${product.slug}`);
    await expect(page.locator("strong").filter({ hasText: "bold" }).first()).toBeVisible();
    expect(await page.evaluate(() => (window as unknown as Pwned).__pwned)).toBeUndefined();
    const blocks = await page.locator('script[type="application/ld+json"]').allTextContents();
    expect(blocks.length).toBeGreaterThan(0);
    for (const block of blocks) {
      expect(block).not.toMatch(/<\/script/i);
      expect(() => JSON.parse(block)).not.toThrow();
    }
    expect(pageErrors).toEqual([]);
  });

  test("staff previewing a hostile description don't run its script", async ({ browser }) => {
    const product = await createProduct({
      description: 'Hello <img src=x onerror="window.__pwned=1"> <a href="javascript:window.__pwned=2">click me</a>',
    });
    const admin = await newVisitor(browser, { storageState: ADMIN_STATE });
    await admin.page.goto(`/admin/products/${product.id}`);
    const preview = admin.page.locator(".wmde-markdown");
    await expect(preview.getByText("Hello")).toBeVisible();
    const link = preview.getByText("click me");
    await expect(link).toBeVisible();
    expect((await link.getAttribute("href")) ?? "").not.toMatch(/^javascript:/i);
    await link.click();
    expect(await admin.page.evaluate(() => (window as unknown as Pwned).__pwned)).toBeUndefined();
    await admin.context.close();
  });
});

test.describe("other sites acting on a signed-in admin", () => {
  test.use({ storageState: ADMIN_STATE });

  test("a cross-site form can't block a date (CSRF)", async ({ page }) => {
    const reply = page.waitForResponse((r) => r.url().endsWith("/api/v1/admin/blocked-dates"));
    await page.goto(`${STUBS_URL}/attacker/csrf`);
    expect((await reply).status()).toBeGreaterThanOrEqual(400);
    expect((await fixture<{ date: string }[]>("blocked-dates")).map((d) => d.date)).not.toContain("2099-01-01");
  });

  test("a cross-site script can't read admin data (CORS)", async ({ page, request }) => {
    await page.goto(`${STUBS_URL}/attacker/cors`);
    await expect(page.locator("#out")).toHaveText(/^blocked:/);
    const preflight = await request.fetch("/api/v1/admin/orders", {
      method: "OPTIONS",
      headers: { Origin: "https://evil.example", "Access-Control-Request-Method": "GET" },
    });
    expect(preflight.headers()["access-control-allow-origin"]).toBeUndefined();
  });
});

test.describe("hardening", () => {
  test("the admin API refuses anyone not signed in as staff", async ({ request }) => {
    const someId = "00000000-0000-4000-8000-000000000000";
    const calls: [string, string][] = [
      ["GET", "/api/v1/admin/orders"], ["GET", "/api/v1/admin/bookings"], ["GET", "/api/v1/admin/messages"],
      ["GET", `/api/v1/admin/bookings/${someId}/receipt`], ["POST", `/api/v1/admin/orders/${someId}/refund`],
      ["POST", "/api/v1/admin/blocked-dates"], ["POST", "/api/v1/admin/products"], ["GET", "/api/v1/auth/me"],
    ];
    for (const [method, url] of calls) {
      const response = await request.fetch(url, { method, data: method === "POST" ? {} : undefined });
      expect([401, 403], `${method} ${url}`).toContain(response.status());
    }
  });

  test("pages carry security headers and don't name the framework", async ({ request }) => {
    for (const url of ["/", "/shop", "/admin/login"]) {
      const headers = (await request.get(url)).headers();
      expect(headers["content-security-policy"], url).toContain("frame-ancestors 'none'");
      expect(headers["x-frame-options"], url).toBe("DENY");
      expect(headers["x-content-type-options"], url).toBe("nosniff");
      expect(headers["referrer-policy"], url).toBe("strict-origin-when-cross-origin");
      expect(headers["strict-transport-security"], url).toContain("max-age=");
      expect(headers["cross-origin-opener-policy"], url).toBe("same-origin");
      expect(headers["x-powered-by"], url).toBeUndefined();
    }
  });

  test("nothing secret reaches the browser", async ({ request }) => {
    const { internalToken, secretKey, webhookSecret } = readRunSecrets();
    const needles = [internalToken, secretKey, webhookSecret, "e2e-stub-key"];
    const patterns = [/\bsk_(test|live)_[0-9A-Za-z]{8,}/, /\brk_(test|live)_[0-9A-Za-z]{8,}/, /\bwhsec_[0-9A-Za-z]{8,}/];
    const leaks = (name: string, text: string) =>
      needles.some((needle) => text.includes(needle)) || patterns.some((pattern) => pattern.test(text)) ? [name] : [];

    const staticDir = path.join(CLIENT_DIR, NEXT_DIST_DIR, "static");
    const files = fs.readdirSync(staticDir, { recursive: true, withFileTypes: true })
      .filter((entry) => entry.isFile())
      .map((entry) => path.join(entry.parentPath, entry.name));
    expect(files.length).toBeGreaterThan(10);
    const found = files.flatMap((file) => leaks(path.relative(staticDir, file), fs.readFileSync(file, "utf8")));
    for (const url of ["/", "/shop", "/events", "/reviews", "/admin/login"]) {
      found.push(...leaks(url, await (await request.get(url)).text()));
    }
    // Names only: the values themselves are never printed.
    expect(found, "files or pages containing a secret").toEqual([]);
  });
});
