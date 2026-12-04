import fs from "node:fs";
import path from "node:path";

import { addToCart, cartItems, expect, hydrated, test, uniqueEmail } from "./helpers/app";
import { fixture } from "./helpers/backend";
import { CLIENT_DIR } from "../scripts/env.mjs";

const LOCALES = ["en", "fr", "de", "es", "zh", "ja"] as const;
const PAGES = ["/", "/shop", "/events", "/reviews", "/contact", "/cart", "/about", "/locations"];

function messages(locale: string, file: string): Record<string, Record<string, string>> {
  return JSON.parse(fs.readFileSync(path.join(CLIENT_DIR, "messages", locale, `${file}.json`), "utf8"));
}

test.describe("public pages in every language", () => {
  for (const locale of LOCALES) {
    test(`${locale}: the main pages load in ${locale} without errors`, async ({ page, pageErrors }) => {
      const prefix = locale === "en" ? "" : `/${locale}`;
      const newsletterTitle = messages(locale, "footer").newsletter.title;
      for (const pagePath of PAGES) {
        const response = await page.goto(`${prefix}${pagePath === "/" && prefix ? "" : pagePath}`);
        expect(response?.status(), `${prefix}${pagePath}`).toBe(200);
        await expect(page.locator("html")).toHaveAttribute("lang", locale);
        await expect(page.getByText(newsletterTitle, { exact: true }).first()).toBeAttached();
      }
      await page.goto(`${prefix}/cart`);
      await expect(page.getByRole("heading", { name: messages(locale, "cart").page.title })).toBeVisible();
      expect(pageErrors).toEqual([]);
    });
  }

  test("an unknown page gets the site's 404", async ({ page }) => {
    const response = await page.goto("/no-such-page");
    expect(response?.status()).toBe(404);
  });
});

test.describe("public forms", () => {
  test("the contact form sends a message", async ({ page }) => {
    const email = uniqueEmail("contact");
    await page.goto("/contact");
    await (await hydrated(page.getByLabel("Your name"))).fill("Ada Lovelace");
    await page.getByLabel("Your email").fill(email);
    await page.getByLabel("Subject").fill("Catering for a garden party");
    await page.getByLabel("Your message").fill("Could you bring the barrow to Grantchester in June?");
    await page.getByRole("button", { name: "Send message" }).click();
    await expect(page.getByText("Message sent! We'll get back to you shortly.")).toBeVisible();
    expect(await fixture("messages", { email })).toEqual([
      expect.objectContaining({ subject: "Catering for a garden party", status: "new" }),
    ]);
  });

  test("newsletter: a valid address is signed up, a malformed one is explained", async ({ page }) => {
    const email = uniqueEmail("news");
    await page.goto("/");
    const input = await hydrated(page.getByLabel("Stay in the loop"));
    // "a@b" passes the browser's own check but isn't a deliverable address.
    await input.fill("a@b");
    await page.getByRole("button", { name: "Subscribe" }).click();
    await expect(page.getByRole("alert").filter({ hasText: "Please enter a valid email address." })).toBeVisible();
    expect(await fixture("subscribers", { email: "a@b" })).toEqual([]);

    await input.fill(email);
    await expect(page.getByRole("alert").filter({ hasText: "valid email" })).toHaveCount(0);
    await page.getByRole("button", { name: "Subscribe" }).click();
    await expect(page.getByText("Welcome aboard. Check your inbox to confirm.")).toBeVisible();
    expect(await fixture("subscribers", { email })).toEqual([{ email, is_active: true }]);
  });
});

test.describe("reviews and shop", () => {
  test("the reviews page shows Google reviews (4★+ only), as plain text", async ({ page, pageErrors }) => {
    await page.goto("/reviews");
    await expect(page.getByText("Best hot dog in Cambridge, served with a smile on Fitzroy Street.")).toBeVisible();
    // The stubbed Google data carries HTML in a name and a review: it must show as text.
    await expect(page.getByText("Mallory <img src=x onerror=window.__pwned=1>").first()).toBeVisible();
    await expect(page.getByText("Great onions <script>window.__pwned=1</script>", { exact: false }).first()).toBeVisible();
    await expect(page.getByText("Three stars should be filtered out by the backend.")).toHaveCount(0);
    await expect(page.getByText("4.7").first()).toBeVisible();
    expect(await page.evaluate(() => (window as unknown as { __pwned?: number }).__pwned)).toBeUndefined();
    expect(pageErrors).toEqual([]);
  });

  test("browsing the shop, choosing a variant and changing the cart", async ({ page, pageErrors }) => {
    await page.goto("/shop");
    await expect(page.getByText("Fitzroy Classic Kit").first()).toBeVisible();
    await (await hydrated(page.getByRole("link", { name: /Barrow Mustard/ }).first())).click();
    await expect(page).toHaveURL(/\/shop\/barrow-mustard$/);
    await expect(page.getByRole("heading", { name: "Barrow Mustard" })).toBeVisible();

    await addToCart(page, "barrow-mustard", { variant: "Big jar", quantity: 2 });
    expect(await cartItems(page)).toEqual([expect.objectContaining({ quantity: 2 })]);
    await page.getByRole("link", { name: "View full cart" }).click();
    await expect(page).toHaveURL(/\/cart$/);
    await expect(page.getByText("£14.00").first()).toBeVisible(); // 2 × £7.00
    const main = page.locator("main");
    await (await hydrated(main.getByRole("button", { name: "Increase quantity" }))).click();
    await expect(main.getByText("£21.00").first()).toBeVisible();
    await main.getByRole("button", { name: "Decrease quantity" }).click();
    await expect(main.getByText("£14.00").first()).toBeVisible();
    expect(await cartItems(page)).toEqual([expect.objectContaining({ quantity: 2 })]);

    await main.getByRole("button", { name: "Remove" }).click();
    await expect(page.getByRole("heading", { name: "Your cart" })).toBeVisible();
    expect(await cartItems(page)).toEqual([]);
    expect(pageErrors).toEqual([]);
  });
});
