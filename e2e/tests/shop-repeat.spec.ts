import { addToCart, checkoutFromCart, expect, hydrated, test, uniqueEmail } from "./helpers/app";
import { createProduct, ordersFor, variantState } from "./helpers/backend";
import {
  CARDS, STRIPE_ROUND_TRIP, expectStripeSessionClosed, fillCheckout, payAndReturn, payButton, waitForStripe,
} from "./helpers/stripe";
import { checkoutEvent, deliver, sign } from "./helpers/webhook";

const SUCCESS = /\/checkout\/success$/;
const SUCCESS_URL = /\/checkout\/success\?session_id=cs_test_/;

test.describe("shop: repeated clicks, back button and reloads", () => {
  test("double-clicking 'Checkout' opens a single Stripe session", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 5 });
    await addToCart(page, product.slug);
    await page.goto("/cart");
    const checkoutPosts: string[] = [];
    page.on("request", (request) => {
      if (request.method() === "POST" && new URL(request.url()).pathname === "/api/v1/orders/checkout") {
        checkoutPosts.push(request.url());
      }
    });
    await (await hydrated(page.getByTestId("cart-checkout"))).dblclick();
    await waitForStripe(page);
    expect(checkoutPosts).toHaveLength(1);
    expect(await variantState(product.variant_id)).toMatchObject({ checkouts_started: 1, checkouts_open: 1, available: 4 });
  });

  test("double-clicking 'Pay' makes one order", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 5 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    await fillCheckout(page, { card: CARDS.visa, email: uniqueEmail("dbl-pay"), shipping: true });
    await payButton(page).dblclick();
    await page.waitForURL(SUCCESS_URL, { timeout: 60_000 });
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    const orders = await ordersFor({ sku: product.sku });
    expect(orders).toHaveLength(1);
    expect(orders[0].session_id).toBe(sessionId);
    expect((await variantState(product.variant_id)).stock).toBe(4);
  });

  test("going back from Stripe and checking out again closes the first payment page", async ({ page, context }) => {
    const product = await createProduct({ price: "4.00", stock: 5 });
    await addToCart(page, product.slug);
    const first = await checkoutFromCart(page);
    const firstPaymentPage = page.url();

    await page.goBack();
    await expect(page).toHaveURL(/\/cart$/);
    await (await hydrated(page.getByTestId("cart-checkout"))).click();
    const second = await waitForStripe(page);
    expect(second).not.toBe(first);
    // Only one checkout holds stock; the first was closed on Stripe.
    expect(await variantState(product.variant_id)).toMatchObject({ checkouts_started: 2, checkouts_open: 1, available: 4 });

    // A second tab still showing the first payment page can't pay it any more…
    const oldTab = await context.newPage();
    await oldTab.goto(firstPaymentPage);
    await expectStripeSessionClosed(oldTab);
    await oldTab.close();

    // …and paying the current one makes exactly one order.
    await payAndReturn(page, { card: CARDS.visa, email: uniqueEmail("back-again"), shipping: true }, SUCCESS);
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    const orders = await ordersFor({ sku: product.sku });
    expect(orders).toHaveLength(1);
    expect(orders[0].session_id).toBe(second);
  });

  test("reloading the success page keeps showing the one order", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 5 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    await payAndReturn(page, { card: CARDS.visa, email: uniqueEmail("reload"), shipping: true }, SUCCESS);
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    const reference = (await page.getByTestId("order-reference").textContent())!.trim();

    for (let i = 0; i < 2; i++) {
      await page.reload();
      await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
      await expect(page.getByTestId("order-reference")).toHaveText(reference);
    }
    expect(await ordersFor({ session_id: sessionId })).toHaveLength(1);
    expect((await variantState(product.variant_id)).stock).toBe(4);
  });

  test("Stripe's webhook arriving after the success page doesn't add a second order", async ({ page, request }) => {
    const product = await createProduct({ price: "4.00", stock: 5 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    await payAndReturn(page, { card: CARDS.visa, email: uniqueEmail("late-hook"), shipping: true }, SUCCESS);
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);

    // Stripe delivers checkout.session.completed late, and then again (it retries).
    const event = checkoutEvent("checkout.session.completed", { id: sessionId, metadata: { type: "shop_order" } });
    for (let i = 0; i < 2; i++) {
      expect((await deliver(request, event, sign(event))).status()).toBe(200);
    }
    expect(await ordersFor({ session_id: sessionId })).toHaveLength(1);
    expect((await variantState(product.variant_id)).stock).toBe(4);
  });
});
