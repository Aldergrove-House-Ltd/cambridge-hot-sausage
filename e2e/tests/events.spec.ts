import {
  bookToStripe, expect, fillBookingForm, holdSlot, hydrated, newVisitor, pickLocation, showCalendarMonth, test,
  uniqueEmail,
} from "./helpers/app";
import { bookingsFor } from "./helpers/backend";
import { claimDate } from "./helpers/dates";
import { CARDS, STRIPE_ERRORS, STRIPE_ROUND_TRIP, expectPaymentError, leaveCheckout, pay, payAndReturn, waitForStripe } from "./helpers/stripe";

const EVENT_SUCCESS = /\/events\/success$/;

async function slotButton(page: import("@playwright/test").Page, iso: string, label: string) {
  const day = await showCalendarMonth(page, iso);
  await (await hydrated(day)).click();
  return page.locator("[data-slot-id]").filter({ hasText: label });
}

test.describe("event bookings on Stripe", () => {
  test("paying confirms the booking and the slot stops being offered", async ({ page, browser, pageErrors }) => {
    const date = claimDate();
    const email = uniqueEmail("event");
    const sessionId = await bookToStripe(page, date, { name: "Grace Hopper", email, guests: 60 });
    expect((await bookingsFor({ session_id: sessionId }))[0]).toMatchObject({ status: "held", date, slot: "Lunch" });

    await payAndReturn(page, { card: CARDS.visa, email }, EVENT_SUCCESS);
    await expect(page.getByTestId("booking-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    await expect(page.getByTestId("booking-total")).toContainText("£250.00"); // base price, inside the free radius
    const [booking] = await bookingsFor({ session_id: sessionId });
    expect(booking).toMatchObject({ status: "confirmed", date, slot: "Lunch", price: "250.00", email });
    expect(pageErrors).toEqual([]);

    const other = await newVisitor(browser);
    await expect(await slotButton(other.page, date, "Lunch")).toBeDisabled();
    await expect(await slotButton(other.page, date, "Evening")).toBeEnabled();
    await other.context.close();
  });

  test("a declined card keeps the date held; Stripe's back link gives it back", async ({ page, browser }) => {
    const date = claimDate();
    const sessionId = await bookToStripe(page, date, { name: "Alan Turing", email: uniqueEmail("event-decline") });
    await pay(page, { card: CARDS.declined, email: uniqueEmail("unused") });
    await expectPaymentError(page, STRIPE_ERRORS.declined);
    expect((await bookingsFor({ session_id: sessionId }))[0].status).toBe("held");

    const other = await newVisitor(browser);
    await expect(await slotButton(other.page, date, "Lunch")).toBeDisabled(); // held for the first customer

    await leaveCheckout(page);
    await expect(page.getByTestId("booking-cancelled")).toBeVisible();
    await expect(page).toHaveURL(/\/events$/); // no hold token left in the address bar
    await expect.poll(async () => (await bookingsFor({ date })).length).toBe(0);
    await expect(await slotButton(other.page, date, "Lunch")).toBeEnabled();
    await other.context.close();
  });

  test("a venue out at sea is refused before any payment", async ({ page }) => {
    const date = claimDate();
    await holdSlot(page, date);
    await pickLocation(page, "sea");
    await expect(page.getByText(/appears to be on water/)).toBeVisible();
    await expect(page.locator("#customer_name")).toHaveCount(0);
  });

  test("reloading mid-booking gives the customer's own slot back to them", async ({ page }) => {
    const date = claimDate();
    await holdSlot(page, date);
    const released = page.waitForResponse((r) => r.url().includes("/api/v1/events/release"));
    await page.reload();
    expect((await released).ok()).toBe(true);
    // Before the fix the old hold stayed on the server for its full lifetime
    // and this said "someone has just taken that slot".
    await holdSlot(page, date);
    await expect(page.getByTestId("hold-error")).toHaveCount(0);
    expect((await bookingsFor({ date })).filter((b) => b.status === "held")).toHaveLength(1);
  });

  test("coming back from Stripe with the browser's back button still books exactly once", async ({ page }) => {
    const date = claimDate();
    const email = uniqueEmail("event-back");
    const first = await bookToStripe(page, date, { name: "Ada Lovelace", email });
    const released = page
      .waitForResponse((r) => r.url().includes("/api/v1/events/release"), { timeout: 30_000 })
      .catch(() => null);
    await page.goBack();
    await expect(page).toHaveURL(/\/events$/);
    if (!(await page.locator("#customer_name").count())) {
      // A fresh page (no back/forward cache): it gives the old hold back
      // (closing its Stripe session) and the customer starts again.
      expect(await released, "the page should release the hold it left behind").not.toBeNull();
      await holdSlot(page, date);
      await pickLocation(page);
      await expect(page.locator("#customer_name")).toBeVisible();
      await fillBookingForm(page, { name: "Ada Lovelace", email });
    }
    await (await hydrated(page.getByRole("button", { name: /proceed to payment/i }))).click();
    const second = await waitForStripe(page);
    expect(second).not.toBe(first);
    await payAndReturn(page, { card: CARDS.visa, email }, EVENT_SUCCESS);
    await expect(page.getByTestId("booking-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);

    const bookings = await bookingsFor({ date });
    expect(bookings).toHaveLength(1);
    expect(bookings[0]).toMatchObject({ status: "confirmed", session_id: second });
  });

  test("double-clicking 'Proceed to payment' opens one payment session", async ({ page }) => {
    const date = claimDate();
    await holdSlot(page, date);
    await pickLocation(page);
    await fillBookingForm(page, { name: "Katherine Johnson", email: uniqueEmail("event-dbl") });
    const bookCalls: string[] = [];
    page.on("request", (request) => {
      if (request.url().includes("/api/v1/events/book")) bookCalls.push(request.method());
    });
    await page.getByRole("button", { name: /proceed to payment/i }).dblclick();
    await waitForStripe(page);
    expect(bookCalls).toEqual(["POST"]);
  });
});
