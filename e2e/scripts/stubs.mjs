// Local stand-ins for third-party services, so an E2E run never calls them:
//   /places/:id           Google Places API (New) Place Details (reviews page)
//   /nominatim/reverse    OpenStreetMap Nominatim reverse geocoding (events)
//   /attacker/*           pages on another origin, for CSRF/CORS tests
// Map tiles are stubbed in the browser instead (tests/helpers/app.ts).
import http from "node:http";

import { FRONTEND_URL, PORTS } from "./env.mjs";

const json = (res, status, body) => {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
};

const now = Date.now();
const iso = (daysAgo) => new Date(now - daysAgo * 86400000).toISOString();
const review = (name, rating, text, daysAgo) => ({
  rating,
  originalText: { text, languageCode: "en" },
  text: { text, languageCode: "en" },
  authorAttribution: { displayName: name, uri: "", photoUri: "" },
  publishTime: iso(daysAgo),
  relativePublishTimeDescription: `${daysAgo} days ago`,
  googleMapsUri: "",
});

export const PLACE = {
  rating: 4.7,
  userRatingCount: 1234,
  googleMapsUri: "https://maps.google.com/?cid=e2e",
  reviews: [
    review("Stub Reviewer One", 5, "Best hot dog in Cambridge, served with a smile on Fitzroy Street.", 2),
    // Review text is third-party input: it must render as text, never HTML.
    review("Mallory <img src=x onerror=window.__pwned=1>", 5, "Great onions <script>window.__pwned=1</script><img src=x onerror=window.__pwned=1>", 3),
    review("Stub Reviewer Three", 3, "Three stars should be filtered out by the backend.", 4),
  ],
};

function attackerPage(kind) {
  if (kind === "csrf") {
    // A cross-site form post at the admin API, as a malicious page would.
    return `<!doctype html><html><body>
      <form id="f" method="POST" action="${FRONTEND_URL}/api/v1/admin/blocked-dates" enctype="text/plain">
        <input name='{"date":"2099-01-01","reason":"csrf","x":"' value='"}'>
      </form>
      <script>document.getElementById("f").submit();</script>
    </body></html>`;
  }
  // Tries to read admin data cross-origin with the visitor's cookies.
  return `<!doctype html><html><body><pre id="out">pending</pre><script>
    fetch("${FRONTEND_URL}/api/v1/admin/orders", { credentials: "include" })
      .then((r) => r.text().then((t) => "read:" + r.status + ":" + t.slice(0, 80)))
      .catch((e) => "blocked:" + e.name)
      .then((result) => { document.getElementById("out").textContent = result; });
  </script></body></html>`;
}

const server = http.createServer((req, res) => {
  const url = new URL(req.url, "http://stub");
  if (url.pathname === "/health") return json(res, 200, { ok: true });

  if (url.pathname.startsWith("/places/")) {
    if (!req.headers["x-goog-api-key"]) return json(res, 403, { error: { message: "missing key" } });
    return json(res, 200, PLACE);
  }

  if (url.pathname === "/nominatim/reverse") {
    const lat = Number(url.searchParams.get("lat"));
    const lon = Number(url.searchParams.get("lon"));
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return json(res, 200, { error: "Unable to geocode" });
    // East of 1.6°E (off the Norfolk/Suffolk coast) counts as sea.
    if (lon > 1.6) return json(res, 200, { class: "natural", type: "water", display_name: "North Sea" });
    return json(res, 200, {
      class: "place",
      type: "house",
      display_name: `E2E Test Venue, ${lat.toFixed(3)}, ${lon.toFixed(3)}, Cambridgeshire, United Kingdom`,
    });
  }

  if (url.pathname === "/attacker/csrf" || url.pathname === "/attacker/cors") {
    res.writeHead(200, { "Content-Type": "text/html" });
    return res.end(attackerPage(url.pathname.split("/").pop()));
  }

  json(res, 404, { error: "not stubbed", path: url.pathname });
});

server.listen(PORTS.stubs, "127.0.0.1");
for (const signal of ["SIGTERM", "SIGINT"]) process.on(signal, () => server.close(() => process.exit(0)));
