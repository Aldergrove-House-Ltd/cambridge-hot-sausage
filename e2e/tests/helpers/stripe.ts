import { expect, type Frame, type FrameLocator, type Page } from "@playwright/test";

import { FRONTEND_URL } from "../../scripts/env.mjs";

/** Stripe's published test cards (https://docs.stripe.com/testing). */
export const CARDS = {
  visa: "4242424242424242",
  declined: "4000000000000002",
  insufficientFunds: "4000000000009995",
  expired: "4000000000000069",
  incorrectCvc: "4000000000000127",
  threeDSecure: "4000002760003184",
} as const;

export const STRIPE_ERRORS = {
  declined: "Your card was declined",
  insufficientFunds: "Your card has insufficient funds",
  expired: "Your card has expired",
  // Stripe uses a typographic apostrophe here.
  incorrectCvc: /Your card.s security code is incorrect/,
  threeDSecureFailed: "We are unable to authenticate your payment method",
};

const STRIPE_HOST = "checkout.stripe.com";

/**
 * For waits on a page whose answer needs the backend to call Stripe (success
 * pages, refunds, receipts, closing a payment page). Stripe usually answers in
 * about a second, but test mode has slow moments; the backend gives up after
 * 15 s and retries once.
 */
export const STRIPE_ROUND_TRIP = { timeout: 45_000 } as const;

export function stripeSessionId(url: string): string {
  const match = /cs_test_[A-Za-z0-9]+/.exec(url);
  if (!match) throw new Error(`no test checkout session in ${url}`);
  return match[0];
}

/** Wait until the browser is on Stripe's hosted Checkout; returns the session id. */
export async function waitForStripe(page: Page): Promise<string> {
  await page.waitForURL((url) => url.hostname === STRIPE_HOST, { timeout: 45_000, waitUntil: "domcontentloaded" });
  await checkoutForm(page).locator("#payment-numberInput").waitFor({ timeout: 45_000 });
  return stripeSessionId(page.url());
}

/** Checkout renders its form inside an iframe. */
export function checkoutForm(page: Page): FrameLocator {
  return page.frameLocator('iframe[src*="elements-inner-habanero"]');
}

export interface PaymentDetails {
  card: string;
  email: string;
  name?: string;
  /** Shop orders collect a UK shipping address; event bookings don't. */
  shipping?: boolean;
}

export async function fillCheckout(page: Page, details: PaymentDetails): Promise<void> {
  const form = checkoutForm(page);
  const name = details.name ?? "Ada Lovelace";
  // Event sessions arrive with the customer's email already set.
  const email = form.locator("#linkAuthentication-emailInput");
  if ((await email.count()) && (await email.isEditable()) && !(await email.inputValue())) {
    await email.fill(details.email);
  }
  if (details.shipping) {
    await form.locator("#shippingAddress-nameInput").fill(name);
    await form.locator("#shippingAddress-countryInput").selectOption("GB");
    await form.locator("#shippingAddress-addressLine1Input").fill("1 Fitzroy Street");
    await form.locator("#shippingAddress-localityInput").fill("Cambridge");
    await form.locator("#shippingAddress-postalCodeInput").fill("CB1 1ER");
    const phone = form.locator("#shippingAddress-phoneInput");
    if (await phone.isVisible()) await phone.fill("07400 123456");
  }
  await form.locator("#payment-numberInput").fill(details.card);
  await form.locator("#payment-expiryInput").fill("12 / 34");
  await form.locator("#payment-cvcInput").fill("123");
  for (const selector of ["#payment-nameInput", "#billingAddress-nameInput"]) {
    const field = form.locator(selector);
    if ((await field.count()) && (await field.isVisible())) await field.fill(name);
  }
  // Don't save the card with Link: it would change the form on later runs.
  const link = form.locator("#payment-linkOptInInput");
  if ((await link.count()) && (await link.isChecked())) await link.uncheck();
}

export function payButton(page: Page) {
  return checkoutForm(page).locator('[data-testid="payment-form-submit-button"]');
}

/** Fill in and pay; for a card that succeeds, waits for the site's success page. */
export async function pay(page: Page, details: PaymentDetails): Promise<void> {
  await fillCheckout(page, details);
  await payButton(page).click();
}

export async function payAndReturn(page: Page, details: PaymentDetails, successPath: RegExp): Promise<void> {
  await pay(page, details);
  await page.waitForURL((url) => url.href.startsWith(FRONTEND_URL) && successPath.test(url.pathname), {
    timeout: 60_000,
  });
}

/** The error Stripe shows for a refused card. */
export async function expectPaymentError(page: Page, message: string | RegExp): Promise<void> {
  await expect(checkoutForm(page).locator("[role=alert]").filter({ hasText: message }).first()).toBeVisible({
    timeout: 45_000,
  });
  expect(new URL(page.url()).hostname).toBe(STRIPE_HOST);
}

/** Answer Stripe's test 3-D Secure challenge. */
export async function answer3DS(page: Page, outcome: "complete" | "fail"): Promise<void> {
  const selector = outcome === "complete" ? "#test-source-authorize-3ds" : "#test-source-fail-3ds";
  const challengeButton = async () => {
    const acs: Frame | undefined = page.frames().find((frame) => frame.url().includes("testmode-acs.stripe.com"));
    if (!acs) return null;
    const button = acs.locator(selector);
    return (await button.count().catch(() => 0)) ? button : null;
  };
  await expect
    .poll(async () => Boolean(await challengeButton()), { timeout: 45_000, message: "3-D Secure challenge did not appear" })
    .toBe(true);
  // The challenge page can show its buttons before its script is ready, and
  // then ignores the click: click again until the challenge closes.
  await expect
    .poll(
      async () => {
        const button = await challengeButton();
        if (!button) return "closed";
        await button.click({ timeout: 5_000 }).catch(() => undefined);
        return "open";
      },
      { timeout: 45_000, intervals: [2_000, 3_000, 5_000], message: "3-D Secure challenge did not close" },
    )
    .toBe("closed");
}

/** Stripe's "Back to <business>" link, which returns to the site's cancel_url. */
export async function leaveCheckout(page: Page): Promise<void> {
  await page.getByTestId("business-link").click();
  await page.waitForURL((url) => url.href.startsWith(FRONTEND_URL), { timeout: 45_000 });
}

/** Stripe's page for a Checkout Session that was paid or has been closed. */
export async function expectStripeSessionClosed(page: Page): Promise<void> {
  await expect(page.getByTestId("expired-payment-page-message")).toBeVisible({ timeout: 45_000 });
  await expect(checkoutForm(page).locator("#payment-numberInput")).toHaveCount(0);
}
