import {
  addToCart, bookToStripe, checkoutFromCart, expect, hydrated, newVisitor, test, uniqueEmail,
} from "./helpers/app";
import { bookingsFor, createProduct, fixture, ordersFor } from "./helpers/backend";
import { claimDate } from "./helpers/dates";
import { CARDS, STRIPE_ROUND_TRIP, payAndReturn } from "./helpers/stripe";
import { ADMIN_STATE } from "./helpers/users";

test.use({ storageState: ADMIN_STATE });

/** 2027-03-09 → 09/03/2027, as the admin pages show dates. */
const ukDate = (iso: string) => iso.split("-").reverse().join("/");
const tag = () => `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
// A real (tiny) PNG.
const PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

test.describe("staff admin", () => {
  test("the dashboard shows the shop's figures", async ({ page, pageErrors }) => {
    await page.goto("/admin");
    await expect(page.getByRole("heading", { name: "Dashboard" })).toBeVisible();
    for (const label of ["Orders", "Revenue", "Bookings", "Unread", "Subscribers"]) {
      await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
    }
    expect(pageErrors).toEqual([]);
  });

  test("staff ship a paid order, then refund it", async ({ page, browser }) => {
    const product = await createProduct({ price: "6.50", stock: 4 });
    const customer = await newVisitor(browser);
    const email = uniqueEmail("admin-order");
    await addToCart(customer.page, product.slug);
    const sessionId = await checkoutFromCart(customer.page);
    await payAndReturn(customer.page, { card: CARDS.visa, email, name: "Rosalind Franklin", shipping: true }, /\/checkout\/success$/);
    await expect(customer.page.getByTestId("order-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    await customer.context.close();
    const [order] = await ordersFor({ session_id: sessionId });
    const ref = order.short_id.toLowerCase();

    await page.goto("/admin/orders");
    await (await hydrated(page.getByLabel("Search orders"))).fill(email);
    const row = page.getByRole("row").filter({ hasText: email });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText("£10.00"); // £6.50 + £3.50 post
    const status = row.getByLabel(`Status of order #${ref}`);
    // "cancelled" isn't offered: cancelling happens by refunding, so money and status agree.
    await expect(status.locator("option")).toHaveText(["paid", "shipped", "delivered"]);
    await status.selectOption("shipped");
    await expect(page.getByText("Order status updated")).toBeVisible();
    await expect.poll(async () => (await ordersFor({ session_id: sessionId }))[0].status).toBe("shipped");

    await row.getByRole("link", { name: `#${ref}` }).click();
    await expect(page.getByRole("heading", { name: /^Order #/ })).toBeVisible();
    await expect(page.getByText("Rosalind Franklin").first()).toBeVisible();
    await page.getByRole("button", { name: "Issue refund" }).click();
    await page.getByRole("button", { name: "Yes, refund £10.00" }).click();
    await expect(page.getByText("Order refunded successfully")).toBeVisible(STRIPE_ROUND_TRIP);
    await expect.poll(async () => (await ordersFor({ session_id: sessionId }))[0].status).toBe("cancelled");
    await expect(page.getByRole("button", { name: "Issue refund" })).toHaveCount(0);

    await page.goto("/admin/orders");
    await (await hydrated(page.getByLabel("Search orders"))).fill(email);
    await expect(page.getByLabel(`Status of order #${ref}`)).toBeDisabled();
  });

  test("blocking a day with a paid booking warns staff, who find it, see its receipt and refund it", async ({ page, browser }) => {
    const date = claimDate();
    const customer = await newVisitor(browser);
    const email = uniqueEmail("admin-booking");
    const sessionId = await bookToStripe(customer.page, date, { name: "Dorothy Hodgkin", email });
    await payAndReturn(customer.page, { card: CARDS.visa, email }, /\/events\/success$/);
    await expect(customer.page.getByTestId("booking-confirmed")).toBeVisible(STRIPE_ROUND_TRIP);
    await customer.context.close();
    const [booking] = await bookingsFor({ session_id: sessionId });
    const ref = booking.short_id.toLowerCase();

    await page.goto("/admin/blocked-dates");
    await (await hydrated(page.locator("#blocked-date"))).fill(date);
    await page.locator("#blocked-reason").fill("Barrow in for repairs (E2E)");
    await page.getByRole("button", { name: "Add", exact: true }).click();
    const clash = page.getByTestId("blocked-date-clash");
    await expect(clash).toContainText(`1 paid booking is already on ${ukDate(date)}.`);
    expect((await bookingsFor({ date }))[0].status).toBe("confirmed"); // blocking never cancels a paid booking

    await clash.getByRole("link", { name: "View bookings" }).click();
    await expect(page.getByLabel("Event date")).toHaveValue(date);
    const row = page.getByRole("row").filter({ hasText: email });
    await expect(row).toHaveCount(1);
    await expect(row.getByLabel(`Status of booking #${ref}`)).toBeDisabled(); // paid: refund it instead

    await row.getByRole("link", { name: `#${ref}` }).click();
    await expect(page.getByRole("link", { name: "View receipt" })).toHaveAttribute("href", /^https:\/\/pay\.stripe\.com\/receipts\//, STRIPE_ROUND_TRIP);
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Refund booking" }).click();
    await expect(page.getByText("Refunded £250.00")).toBeVisible(STRIPE_ROUND_TRIP);
    await expect.poll(async () => (await bookingsFor({ session_id: sessionId }))[0].status).toBe("cancelled");

    await page.goto("/admin/blocked-dates");
    await (await hydrated(page.getByRole("button", { name: `Unblock ${ukDate(date)}` }))).click();
    await expect(page.getByText("Date unblocked")).toBeVisible();
    expect((await fixture<{ date: string }[]>("blocked-dates")).map((d) => d.date)).not.toContain(date);
  });

  test("staff add, pause and delete a time slot; one that ends before it starts is refused", async ({ page }) => {
    const label = `E2E Brunch ${tag()}`;
    await page.goto("/admin/event-config");
    const form = page.locator("form").filter({ has: page.getByRole("button", { name: "Add slot" }) });
    const fill = async (start: string, end: string) => {
      await (await hydrated(form.locator('input[name="label"]'))).fill(label);
      await form.locator('input[name="start_time"]').fill(start);
      await form.locator('input[name="end_time"]').fill(end);
      await form.getByRole("button", { name: "Sun", exact: true }).click();
      await form.getByRole("button", { name: "Add slot" }).click();
    };

    await fill("10:00", "09:00");
    await expect(page.getByText("Failed to create slot — end time: The slot must end after it starts.")).toBeVisible();
    expect((await fixture<{ label: string }[]>("slots")).map((s) => s.label)).not.toContain(label);

    await fill("09:00", "10:30");
    await expect(page.getByText("Time slot created")).toBeVisible();
    const toggle = page.getByRole("switch", { name: `${label} bookable` });
    await expect(toggle).toHaveAttribute("aria-checked", "true");
    await toggle.click();
    await expect(toggle).toHaveAttribute("aria-checked", "false");
    expect((await fixture<{ label: string; is_active: boolean }[]>("slots")).find((s) => s.label === label)?.is_active).toBe(false);

    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: `Delete ${label}` }).click();
    await expect(page.getByText("Time slot deleted")).toBeVisible();
    await expect(page.getByText(label, { exact: true })).toHaveCount(0);
    expect((await fixture<{ label: string }[]>("slots")).map((s) => s.label)).not.toContain(label);
  });

  test("event settings that contradict each other are refused", async ({ page }) => {
    await page.goto("/admin/event-config");
    await (await hydrated(page.getByLabel("Min Guests"))).fill("600"); // more than the maximum (500)
    await page.getByRole("button", { name: "Save Configuration" }).click();
    await expect(page.getByText("Failed to save — min guests: Must not exceed the maximum number of guests.")).toBeVisible();
    await page.reload();
    await expect(page.getByLabel("Min Guests")).toHaveValue("10");
  });

  test("staff create a product with a photo; files that aren't images are refused", async ({ page, browser }) => {
    const name = `E2E Admin Product ${tag()}`;
    await page.goto("/admin/products/new");
    await (await hydrated(page.getByLabel("Name", { exact: true }))).fill(name);
    await page.getByRole("button", { name: "Create product" }).click();
    await expect(page.getByText("Product created")).toBeVisible();
    await expect(page).toHaveURL(/\/admin\/products\/\d+$/);
    const slug = await page.getByLabel(/^Slug/).inputValue();
    expect(slug).toMatch(/^e2e-admin-product-/);

    const variantForm = page.locator("form").filter({ has: page.locator('input[name="variant_name"]') });
    await variantForm.locator('input[name="variant_name"]').fill("Jar");
    await variantForm.locator('input[name="variant_price"]').fill("3.25");
    await variantForm.locator('input[name="variant_stock"]').fill("7");
    await variantForm.getByRole("button", { name: "Add", exact: true }).click();
    await expect(page.getByText("Variant added")).toBeVisible();

    const fileInput = page.locator('input[type="file"]');
    const upload = async (file: { name: string; mimeType: string; buffer: Buffer }) => {
      const response = page.waitForResponse((r) => r.url().endsWith("/images") && r.request().method() === "POST");
      await fileInput.setInputFiles(file);
      return (await response).status();
    };
    // An HTML page dressed up as a PNG, and an SVG carrying a script.
    expect(await upload({ name: "photo.png", mimeType: "image/png", buffer: Buffer.from("<html><script>alert(1)</script></html>") })).toBe(400);
    await expect(page.getByText(/^Failed to upload image — image: Upload a valid image/).first()).toBeVisible();
    expect(await upload({ name: "logo.svg", mimeType: "image/svg+xml", buffer: Buffer.from('<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>') })).toBe(400);
    expect([200, 201]).toContain(await upload({ name: "jar.png", mimeType: "image/png", buffer: PNG }));
    await expect(page.getByText("Image uploaded")).toBeVisible();

    // Customers can now buy it, photo included; the photo is served inert.
    const visitor = await newVisitor(browser);
    await visitor.page.goto(`/shop/${slug}`);
    await expect(visitor.page.getByRole("heading", { name })).toBeVisible();
    await expect(visitor.page.getByText("£3.25").first()).toBeVisible();
    // Uploaded files live under /media/ (served via the image optimiser); the
    // site's own artwork is under /_next/static/media/.
    const photo = visitor.page.locator('img[src*="url=%2Fmedia%2F"], img[src^="/media/"]').first();
    await expect.poll(() => photo.evaluate((img: HTMLImageElement) => img.complete && img.naturalWidth > 0)).toBe(true);
    const src = new URL((await photo.getAttribute("src"))!, visitor.page.url());
    const mediaPath = src.pathname.startsWith("/_next/image") ? src.searchParams.get("url")! : src.pathname;
    const media = await visitor.page.request.get(mediaPath);
    expect(media.ok()).toBe(true);
    expect(media.headers()["content-type"]).toMatch(/^image\//);
    expect(media.headers()["content-security-policy"]).toContain("sandbox");
    expect(media.headers()["x-content-type-options"]).toBe("nosniff");
    await visitor.context.close();
  });

  test("a contact message full of HTML reaches staff as plain text", async ({ page, browser }) => {
    const visitor = await newVisitor(browser);
    const email = uniqueEmail("contact-xss");
    const payload = '<img src=x onerror="window.__pwned=1">';
    await visitor.page.goto("/contact");
    await (await hydrated(visitor.page.getByLabel("Your name"))).fill(`Eve ${payload}`);
    await visitor.page.getByLabel("Your email").fill(email);
    await visitor.page.getByLabel("Subject").fill("Order question <script>window.__pwned=1</script>");
    await visitor.page.getByLabel("Your message").fill(`Hello ${payload}, where is my order?`);
    await visitor.page.getByRole("button", { name: "Send message" }).click();
    await expect(visitor.page.getByText("Message sent! We'll get back to you shortly.")).toBeVisible();
    await visitor.context.close();

    await page.goto("/admin/messages");
    await (await hydrated(page.getByLabel("Search messages"))).fill(email);
    const row = page.getByRole("row").filter({ hasText: email });
    await expect(row).toContainText(`Eve ${payload}`);
    await row.getByRole("link").click();
    await expect(page.getByText(`Hello ${payload}, where is my order?`)).toBeVisible();
    await page.getByLabel("Message status").selectOption("read");
    await expect(page.getByText("Message status updated")).toBeVisible();
    expect((await fixture<{ status: string }[]>("messages", { email }))[0].status).toBe("read");
    expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
  });

  test("a review with HTML in it waits for approval, then shows as plain text", async ({ page, browser }) => {
    const product = await createProduct({ price: "4.00", stock: 5 });
    const author = `Mallory ${tag()}`;
    const text = 'Tasty! <img src=x onerror="window.__pwned=1"> Would buy again.';
    const visitor = await newVisitor(browser);
    await visitor.page.goto(`/shop/${product.slug}`);
    await (await hydrated(visitor.page.getByRole("button", { name: "Write a review" }))).click();
    await visitor.page.getByLabel("Your name").fill(author);
    await visitor.page.getByLabel("Your email").fill(uniqueEmail("review"));
    await visitor.page.getByLabel("Title (optional)").fill("<b>Great</b>");
    await visitor.page.getByLabel("Your review").fill(text);
    await visitor.page.getByRole("button", { name: "Submit review" }).click();
    await expect(visitor.page.getByText("Thanks! Your review will appear after moderation.")).toBeVisible();
    await visitor.page.reload();
    await expect(visitor.page.getByText(text)).toHaveCount(0); // not until staff approve it

    await page.goto("/admin/reviews");
    await (await hydrated(page.getByLabel("Search reviews"))).fill(author);
    await page.getByRole("button", { name: new RegExp(author) }).click();
    await page.getByRole("button", { name: "Approve", exact: true }).click();
    await expect(page.getByText("Review approved")).toBeVisible();
    expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();

    await visitor.page.reload();
    await expect(visitor.page.getByText(text)).toBeVisible();
    await expect(visitor.page.getByText("<b>Great</b>")).toBeVisible();
    expect(await visitor.page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
    await visitor.context.close();
  });

  test("newsletter sign-ups appear for staff, who can unsubscribe them", async ({ page, browser }) => {
    const visitor = await newVisitor(browser);
    const email = uniqueEmail("news-admin");
    await visitor.page.goto("/");
    await (await hydrated(visitor.page.getByLabel("Stay in the loop"))).fill(email);
    await visitor.page.getByRole("button", { name: "Subscribe" }).click();
    await expect(visitor.page.getByText("Welcome aboard. Check your inbox to confirm.")).toBeVisible();
    await visitor.context.close();

    await page.goto("/admin/newsletter");
    await (await hydrated(page.getByLabel("Search subscribers"))).fill(email);
    const toggle = page.getByRole("switch", { name: `${email} subscribed` });
    await expect(toggle).toHaveAttribute("aria-checked", "true");
    await toggle.click();
    await expect(page.getByText("Subscriber updated")).toBeVisible();
    await expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(await fixture("subscribers", { email })).toEqual([{ email, is_active: false }]);
  });

  test("staff create, rename and delete a category", async ({ page }) => {
    const name = `E2E Category ${tag()}`;
    await page.goto("/admin/categories");
    await (await hydrated(page.getByRole("button", { name: "Add category" }))).click();
    const create = page.locator("form").filter({ has: page.getByPlaceholder("Slug (auto)") });
    await create.getByPlaceholder("Name").fill(name);
    await create.getByRole("button", { name: "Create" }).click();
    await expect(page.getByText("Category created")).toBeVisible();

    await page.getByRole("button", { name: `Edit ${name}` }).click();
    const edit = page.locator("form").filter({ has: page.getByRole("button", { name: "Save" }) });
    await edit.locator('input[name="name"]').fill(`${name} renamed`);
    await edit.getByRole("button", { name: "Save" }).click();
    await expect(page.getByText("Category updated")).toBeVisible();

    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: `Delete ${name} renamed` }).click();
    await expect(page.getByText("Category deleted")).toBeVisible();
    await expect(page.getByText(`${name} renamed`, { exact: true })).toHaveCount(0);
  });
});
