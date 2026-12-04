import { addToCart, cartItems, checkoutFromCart, expect, test, uniqueEmail } from "./helpers/app";
import { createProduct, ordersFor, variantState } from "./helpers/backend";
import {
  CARDS, STRIPE_ERRORS, STRIPE_ROUND_TRIP, answer3DS, expectPaymentError, leaveCheckout, pay, payAndReturn, payButton,
} from "./helpers/stripe";

const SUCCESS = /\/checkout\/success$/;
const SUCCESS_URL = /\/checkout\/success\?session_id=cs_test_/;

test.describe("shop checkout on Stripe", () => {
  test("a Visa payment confirms the order, empties the cart and takes the stock", async ({ page, pageErrors }) => {
    const product = await createProduct({ price: "6.00", stock: 5 });
    await addToCart(page, product.slug, { quantity: 2 });
    const sessionId = await checkoutFromCart(page);
    // The two units are held for this checkout while the customer pays.
    expect(await variantState(product.variant_id)).toMatchObject({ stock: 5, available: 3, checkouts_open: 1 });

    const email = uniqueEmail("visa");
    await payAndReturn(page, { card: CARDS.visa, email, shipping: true }, SUCCESS);

    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    await expect(page.getByTestId("order-total")).toContainText("£15.50"); // 2 × £6.00 + £3.50 post
    const [order] = await ordersFor({ session_id: sessionId });
    expect(order).toMatchObject({ status: "paid", email, subtotal: "12.00", shipping: "3.50", total: "15.50" });
    expect(order.items).toEqual([{ sku: product.sku, quantity: 2, unit_price: "6.00" }]);
    await expect(page.getByTestId("order-reference")).toHaveText(order.short_id);
    expect(await cartItems(page)).toEqual([]);
    expect(await variantState(product.variant_id)).toMatchObject({ stock: 3, available: 3, checkouts_open: 0, orders: 1 });
    expect(pageErrors).toEqual([]);
  });

  const refusals = [
    ["a declined card", CARDS.declined, STRIPE_ERRORS.declined],
    ["insufficient funds", CARDS.insufficientFunds, STRIPE_ERRORS.insufficientFunds],
    ["an expired card", CARDS.expired, STRIPE_ERRORS.expired],
    ["a wrong CVC", CARDS.incorrectCvc, STRIPE_ERRORS.incorrectCvc],
  ] as const;

  for (const [label, card, message] of refusals) {
    test(`${label} is refused and nothing is ordered`, async ({ page }) => {
      const product = await createProduct({ price: "3.00", stock: 2 });
      await addToCart(page, product.slug);
      const sessionId = await checkoutFromCart(page);
      await pay(page, { card, email: uniqueEmail("refused"), shipping: true });
      await expectPaymentError(page, message);
      expect(await ordersFor({ session_id: sessionId })).toEqual([]);
      // The unit stays reserved for this customer while they try again.
      expect(await variantState(product.variant_id)).toMatchObject({ stock: 2, available: 1 });
    });
  }

  test("after a decline, paying again with a good card makes exactly one order", async ({ page }) => {
    const product = await createProduct({ price: "5.00", stock: 3 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    const email = uniqueEmail("retry");
    await pay(page, { card: CARDS.declined, email, shipping: true });
    await expectPaymentError(page, STRIPE_ERRORS.declined);

    await page.frameLocator('iframe[src*="elements-inner-habanero"]').locator("#payment-numberInput").fill(CARDS.visa);
    await payButton(page).click();
    await page.waitForURL(SUCCESS_URL, { timeout: 60_000 });
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    expect(await ordersFor({ session_id: sessionId })).toHaveLength(1);
    expect((await variantState(product.variant_id)).stock).toBe(2);
  });

  test("3-D Secure: completing the challenge confirms the order", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 2 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    await pay(page, { card: CARDS.threeDSecure, email: uniqueEmail("3ds-ok"), shipping: true });
    await answer3DS(page, "complete");
    await page.waitForURL(SUCCESS_URL, { timeout: 60_000 });
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    expect(await ordersFor({ session_id: sessionId })).toHaveLength(1);
  });

  test("3-D Secure: failing the challenge leaves the customer on Stripe with no order", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 2 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    await pay(page, { card: CARDS.threeDSecure, email: uniqueEmail("3ds-fail"), shipping: true });
    await answer3DS(page, "fail");
    await expectPaymentError(page, STRIPE_ERRORS.threeDSecureFailed);
    expect(await ordersFor({ session_id: sessionId })).toEqual([]);
  });

  test("leaving Stripe returns to an intact cart and frees the reserved stock", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 1 });
    await addToCart(page, product.slug);
    await checkoutFromCart(page);
    expect((await variantState(product.variant_id)).available).toBe(0);

    await leaveCheckout(page);
    await expect(page).toHaveURL(/\/cart$/); // the ?checkout=cancelled marker is tidied away
    await expect(page.getByTestId("checkout-cancelled")).toBeVisible();
    expect(await cartItems(page)).toEqual([expect.objectContaining({ variantId: product.variant_id, quantity: 1 })]);
    await expect.poll(async () => (await variantState(product.variant_id)).available).toBe(1);
  });

  test("opening the success link without paying shows 'not paid' and keeps the cart", async ({ page }) => {
    const product = await createProduct({ price: "4.00", stock: 2 });
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);
    // The customer (or anyone) types the success URL instead of paying.
    await page.goto(`/checkout/success?session_id=${sessionId}`);
    await expect(page.getByTestId("checkout-status")).toContainText("Payment not completed");
    await expect(page.getByTestId("order-confirmed")).toHaveCount(0);
    expect(await cartItems(page)).toHaveLength(1);
    expect(await ordersFor({ session_id: sessionId })).toEqual([]);
  });

  test("a made-up session id shows no order, and doesn't reveal whether it exists", async ({ page }) => {
    const madeUp = "/checkout/success?session_id=cs_test_a1B2c3D4e5F6g7H8i9J0kLmNoPqRsT";
    // A visitor who never checked out learns nothing either way.
    await page.goto(madeUp);
    await expect(page.getByTestId("checkout-status")).toContainText("Order details unavailable here");
    // A shopper with a checkout of their own is told it doesn't exist.
    const product = await createProduct({ price: "4.00", stock: 2 });
    await addToCart(page, product.slug);
    await checkoutFromCart(page);
    await page.goto(madeUp);
    await expect(page.getByTestId("checkout-status")).toContainText("Order not found");
  });
});
