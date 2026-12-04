# End-to-end tests

Browser tests for The Hot Sausage Company, written with [Playwright](https://playwright.dev).
They act like real visitors and staff: they open pages, click, fill in forms and pay on
**Stripe's own hosted Checkout** with Stripe's published test cards. Nothing drives the API
in place of the UI, except where no page exists (Stripe's webhooks) or where a test plays an
attacker.

## Running

```bash
cd e2e
npm install
npx playwright install chromium
npm test
```

`npm test` starts its own isolated stack, runs the suite and stops the stack again:

| Service  | Address                 | What it is                                                         |
| -------- | ----------------------- | ------------------------------------------------------------------ |
| stubs    | `http://127.0.0.1:8199` | Stand-ins for Google Places and Nominatim, plus "attacker" pages   |
| backend  | `http://127.0.0.1:8100` | Django (`runserver`, `DEBUG=False`) on a fresh SQLite database      |
| frontend | `http://localhost:3100` | A production `next build` served by the standalone `server.js`     |

The ports were chosen so the suite never touches a dev server on 3000/8000.

Other commands:

```bash
npm run test:headed               # watch the browser
npx playwright test tests/events.spec.ts
npm run report                    # open the last HTML report
npm run typecheck
```

### Requirements

- The backend virtualenv at `server/.venv` (or point `E2E_PYTHON` at a Python with the
  server's requirements).
- A **Stripe test-mode** secret key. The suite reads `E2E_STRIPE_SECRET_KEY`, or else
  `STRIPE_SECRET_KEY` from `server/.env`, and refuses to start unless it begins with
  `sk_test_`. The key's value is never printed.
- Network access to Stripe (Checkout pages, the test 3-D Secure page, the API).

### Options

| Variable                                           | Effect                                                                                       |
| -------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `E2E_SKIP_BUILD=1`                                 | Reuse the last frontend build (`client/.next-e2e`) instead of running `next build` again      |
| `E2E_REUSE=1`                                      | Use servers that are already running on the E2E ports instead of starting them               |
| `E2E_WORKERS=n`                                    | Parallel workers (default 4)                                                                  |
| `E2E_BACKEND_PORT`, `E2E_FRONTEND_PORT`, `E2E_STUBS_PORT` | Move the stack to other ports                                                         |
| `E2E_STRIPE_SECRET_KEY`                            | Stripe test key to use instead of the one in `server/.env`                                   |
| `E2E_PYTHON`                                       | Python interpreter for the backend                                                           |

To keep a stack up between runs (much faster while writing tests), start the three servers
yourself and then run with `E2E_REUSE=1`:

```bash
node scripts/stubs.mjs &
node scripts/backend.mjs &
node scripts/frontend.mjs &        # add E2E_SKIP_BUILD=1 to reuse the last build
E2E_REUSE=1 npx playwright test
```

### When a test fails

- `npm run report` opens the HTML report. Failed tests keep a trace, a video and a
  screenshot under `test-results/`. Open a trace with `npx playwright show-trace <trace.zip>`;
  its network tab shows any request that never got an answer.
- The servers' output is in `e2e/.state/backend.log` and `e2e/.state/frontend.log`. Django
  logs a request when it finishes, so a request missing from the log was still running.
- Stripe test mode is sometimes slow. Waits on pages whose answer needs the backend to
  call Stripe use `STRIPE_ROUND_TRIP` (45 s). The backend itself gives up on Stripe after
  15 s and retries once.

## How it is isolated

- **Database:** `e2e/.state/e2e.sqlite3`, created fresh (migrated and seeded by
  `backend/seed.py`) every time the backend starts. `server/db.sqlite3` is never opened:
  `backend/_django.py` refuses to run against a database outside `e2e/`.
- **Settings:** `scripts/backend.mjs` sets every setting the backend reads, so nothing from
  `server/.env` leaks in except the Stripe test key. Uploads go to `e2e/.state/media`,
  e-mail sending is off (`RESEND_API_KEY` empty), there's no Redis.
- **Secrets:** a Django `SECRET_KEY`, the internal API token and a webhook signing secret
  are generated per run into `e2e/.state/run-env.json` (git-ignored).
- **Accounts:** `fixtures/test-users.json` holds generated credentials that exist only in
  the E2E database: an admin, a second staff user for the login tests, and a customer
  (non-staff) account.
- **Third parties:** Google Places (`/reviews`) and Nominatim (event address lookup) point
  at `scripts/stubs.mjs`, so runs spend no API quota. Map tiles are answered inside the
  browser with a blank image. Stripe is real, in test mode.
- **Webhooks:** no Stripe CLI is needed. The success pages fulfil orders themselves, and
  tests that need a webhook sign it with the run's own secret (`tests/helpers/webhook.ts`).
- **Frontend build:** `next build` runs with `NEXT_DIST_DIR=.next-e2e` and the backend URL
  baked into its rewrites, so it doesn't disturb `client/.next`. The build briefly rewrites
  `client/tsconfig.json` and `next-env.d.ts`; `scripts/frontend.mjs` puts them back.

> **Deployment note found while building this:** the standalone server must be started
> with `HOSTNAME=localhost` (or `0.0.0.0`), not a literal IP such as `127.0.0.1`. With an
> IP, next-intl's locale rewrite is treated as an external rewrite and every page answers
> with a redirect to itself.

## What is covered

| Spec                    | Scenarios                                                                                                                                                                                         |
| ----------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `shop-payments.spec.ts` | Visa; declined, insufficient funds, expired card, wrong CVC; decline then success; 3-D Secure pass and fail; leaving Stripe; opening the success link unpaid; made-up session ids                  |
| `shop-repeat.spec.ts`   | Double-click on checkout and on Pay; back from Stripe then checkout again (first page closed); reloading the success page; a late and retried webhook                                              |
| `events.spec.ts`        | Paid booking and slot taken off sale; declined card keeps the hold, Stripe's back link releases it; venue at sea refused; reload mid-booking; back button from Stripe; double submit             |
| `concurrency.spec.ts`   | Two customers racing for the last unit and for one slot; one customer in two tabs; staff hiding a product mid-checkout; staff blocking a date while a customer pays                                |
| `admin.spec.ts`         | Dashboard; order status and refund; blocked-date clash warning, booking receipt and refund; time slots; event-setting validation; product creation and image uploads; messages, reviews, newsletter, categories |
| `public.spec.ts`        | Main pages in all six languages; 404; contact form; newsletter sign-up and a malformed address; Google reviews (filtered, as text); shop browsing and cart                                         |
| `auth.spec.ts`          | Redirect to login; same answer for a wrong password and a customer's right one; staff login and logout; per-account throttling; a customer session can't use the admin                            |
| `security.spec.ts`      | Other people's success links; cart price and quantity tampering; forged, unsigned, replayed and unpaid webhooks; script in product descriptions (page and admin preview); CSRF and CORS from another site; admin API without staff; security headers; secrets in the client bundle |

Attacks that bypass the UI entirely (crafted API calls, races at the API level, throttles)
are covered by the backend's own tests in `server/*/tests/`.

## Layout

```
e2e/
  playwright.config.ts     projects, timeouts, the three web servers
  scripts/                 env.mjs (ports, paths), backend.mjs, frontend.mjs, stubs.mjs
  backend/                 seed.py (E2E data), fixtures.py (arrange/inspect data for tests)
  fixtures/test-users.json generated test accounts
  tests/helpers/           app.ts (site actions), stripe.ts (Checkout), backend.ts, dates.ts, webhook.ts, users.ts
  tests/setup/             signs the admin in once and saves the session
  tests/*.spec.ts          the scenarios above
```

Tests run in parallel. Each creates its own products, picks its own event date
(`claimDate()`), and uses unique e-mail addresses, so they don't depend on each other or
on order.
