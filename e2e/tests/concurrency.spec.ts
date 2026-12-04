import type { Locator, Page } from "@playwright/test";

import {
  addToCart, bookToStripe, cartItems, checkoutFromCart, expect, holdSlot, hydrated, newVisitor, showCalendarMonth, test,
  uniqueEmail,
} from "./helpers/app";
import { bookingsFor, createProduct, ordersFor, variantState } from "./helpers/backend";
import { claimDate } from "./helpers/dates";
import {
  CARDS, STRIPE_ROUND_TRIP, checkoutForm, expectStripeSessionClosed, fillCheckout, payAndReturn, payButton, waitForStripe, type PaymentDetails,
} from "./helpers/stripe";
import { ADMIN_STATE } from "./helpers/users";

const SHOP_SUCCESS = /\/checkout\/success$/;
const onStripe = (page: Page) => new URL(page.url()).hostname === "checkout.stripe.com";

/** Locator.count() that tolerates a page in the middle of navigating. */
async function present(locator: Locator): Promise<boolean> {
  try {
    return (await locator.count()) > 0;
  } catch {
    return false;
  }
}

/**
 * Try to pay on a Stripe page whose session the site has closed meanwhile.
 * Stripe may already have swapped the form for its "all done" page.
 */
async function tryToPay(page: Page, details: PaymentDetails): Promise<void> {
  if (!(await present(checkoutForm(page).locator("#payment-numberInput")))) return;
  try {
    await fillCheckout(page, details);
    await payButton(page).click({ timeout: 5_000 });
  } catch {
    // The form went away while filling it in: that's the outcome we want.
  }
}

test.describe("several people at once", () => {
  test("two customers race for the last unit: one pays, the other is told it sold out", async ({ browser }) => {
    const product = await createProduct({ price: "9.00", stock: 1 });
    const alice = await newVisitor(browser);
    const bob = await newVisitor(browser);
    for (const { page } of [alice, bob]) {
      await addToCart(page, product.slug);
      await page.goto("/cart");
      await hydrated(page.getByTestId("cart-checkout"));
    }

    await Promise.all([alice, bob].map(({ page }) => page.getByTestId("cart-checkout").click()));
    const outcome = async (page: Page) =>
      onStripe(page)
        ? "stripe"
        : (await present(page.getByRole("alert").filter({ hasText: /has just sold out/ })))
          ? "sold out"
          : "waiting";
    await expect
      .poll(async () => (await Promise.all([alice.page, bob.page].map(outcome))).sort().join(" + "), { timeout: 45_000 })
      .toBe("sold out + stripe");

    const winner = onStripe(alice.page) ? alice : bob;
    const loser = winner === alice ? bob : alice;
    expect(await cartItems(loser.page)).toEqual([]); // the sold-out item left their cart
    await waitForStripe(winner.page);
    await payAndReturn(winner.page, { card: CARDS.visa, email: uniqueEmail("last-unit"), shipping: true }, SHOP_SUCCESS);
    await expect(winner.page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    expect(await ordersFor({ sku: product.sku })).toHaveLength(1);
    expect(await variantState(product.variant_id)).toMatchObject({ stock: 0, available: 0 });
    await alice.context.close();
    await bob.context.close();
  });

  test("two customers pick the same slot at the same moment: only one gets it", async ({ browser }) => {
    const date = claimDate();
    const alice = await newVisitor(browser);
    const bob = await newVisitor(browser);
    const lunch: Locator[] = [];
    for (const { page } of [alice, bob]) {
      await (await hydrated(await showCalendarMonth(page, date))).click();
      lunch.push(await hydrated(page.locator("[data-slot-id]").filter({ hasText: "Lunch" })));
    }

    await Promise.all(lunch.map((slot) => slot.click()));
    const outcome = async (page: Page) =>
      (await present(page.getByTestId("hold-summary")))
        ? "held"
        : (await present(page.getByTestId("hold-error")))
          ? "taken"
          : "waiting";
    await expect
      .poll(async () => (await Promise.all([alice.page, bob.page].map(outcome))).sort().join(" + "), { timeout: 30_000 })
      .toBe("held + taken");

    const loser = (await present(alice.page.getByTestId("hold-error"))) ? alice : bob;
    await expect(loser.page.getByTestId("hold-error")).toHaveText("Sorry, someone has just taken that slot. Please pick another.");
    expect((await bookingsFor({ date })).filter((b) => b.status === "held")).toHaveLength(1);

    // The evening slot is still free for the customer who lost the race.
    await holdSlot(loser.page, date, "Evening");
    expect((await bookingsFor({ date })).map((b) => b.slot).sort()).toEqual(["Evening", "Lunch"]);
    await alice.context.close();
    await bob.context.close();
  });

  test("the same customer in two tabs: only the newest payment page can be paid", async ({ page, context }) => {
    const product = await createProduct({ price: "5.00", stock: 5 });
    await addToCart(page, product.slug);
    const first = await checkoutFromCart(page);
    const secondTab = await context.newPage();
    const second = await checkoutFromCart(secondTab);
    expect(second).not.toBe(first);
    expect(await variantState(product.variant_id)).toMatchObject({ checkouts_open: 1, available: 4 });

    // Paying in the first tab is refused by Stripe: nothing is charged twice.
    await tryToPay(page, { card: CARDS.visa, email: uniqueEmail("tab-one"), shipping: true });
    await expectStripeSessionClosed(page);
    expect(await ordersFor({ session_id: first })).toEqual([]);

    await payAndReturn(secondTab, { card: CARDS.visa, email: uniqueEmail("tab-two"), shipping: true }, SHOP_SUCCESS);
    await expect(secondTab.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    expect(await ordersFor({ sku: product.sku })).toEqual([expect.objectContaining({ session_id: second })]);
  });

  test("staff hide a product mid-checkout: the paying customer still gets it, a later one is told it's gone", async ({ page, browser }) => {
    const product = await createProduct({ price: "7.00", stock: 3 });
    const later = await newVisitor(browser);
    await addToCart(later.page, product.slug); // in their cart, not checked out yet
    await addToCart(page, product.slug);
    const sessionId = await checkoutFromCart(page);

    const admin = await newVisitor(browser, { storageState: ADMIN_STATE });
    await admin.page.goto(`/admin/products/${product.id}`);
    await (await hydrated(admin.page.getByLabel("Active", { exact: true }))).uncheck();
    await admin.page.getByRole("button", { name: "Save changes" }).click();
    await expect(admin.page.getByText("Product saved")).toBeVisible();

    // The customer already on Stripe pays the price they were shown.
    const email = uniqueEmail("hidden-mid-checkout");
    await payAndReturn(page, { card: CARDS.visa, email, shipping: true }, SHOP_SUCCESS);
    await expect(page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    const [order] = await ordersFor({ session_id: sessionId });
    expect(order.items).toEqual([{ sku: product.sku, quantity: 1, unit_price: "7.00" }]);

    // The other customer can't start a checkout for it any more.
    await later.page.goto("/cart");
    await (await hydrated(later.page.getByTestId("cart-checkout"))).click();
    // (Next.js keeps its own role="alert" route announcer on every page.)
    await expect(later.page.getByRole("alert").filter({ hasText: "has just sold out" })).toBeVisible();
    expect(await cartItems(later.page)).toEqual([]);
    expect((await later.page.goto(`/shop/${product.slug}`))?.status()).toBe(404);
    await later.context.close();
    await admin.context.close();
  });

  test("staff block a date while a customer is paying for it: the payment page closes", async ({ page, browser }) => {
    const date = claimDate();
    await bookToStripe(page, date, { name: "Mary Somerville", email: uniqueEmail("blocked-mid-pay") });

    const admin = await newVisitor(browser, { storageState: ADMIN_STATE });
    await admin.page.goto("/admin/blocked-dates");
    await (await hydrated(admin.page.locator("#blocked-date"))).fill(date);
    await admin.page.locator("#blocked-reason").fill("Private hire (E2E)");
    await admin.page.getByRole("button", { name: "Add", exact: true }).click();
    await expect(admin.page.getByText("Date blocked. 1 unpaid hold released.")).toBeVisible(STRIPE_ROUND_TRIP);
    expect(await bookingsFor({ date })).toEqual([]);

    await tryToPay(page, { card: CARDS.visa, email: uniqueEmail("unused") });
    await expectStripeSessionClosed(page);
    expect(await bookingsFor({ date })).toEqual([]);

    const other = await newVisitor(browser);
    const day = await showCalendarMonth(other.page, date);
    await expect(day).toHaveAttribute("data-status", "blocked");
    await expect(day).toBeDisabled();
    await other.context.close();
    await admin.context.close();
  });
});
