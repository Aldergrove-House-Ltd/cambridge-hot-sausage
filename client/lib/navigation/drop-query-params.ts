/**
 * Remove one-shot markers (?checkout=cancelled, ?hold_token=…) from the
 * address bar without a navigation, so a reload or a shared link doesn't
 * replay them. Next's App Router keeps useSearchParams/usePathname in sync
 * with history.replaceState; router.replace() to the same path, by
 * contrast, is dropped.
 */
export function dropQueryParams(...names: string[]): void {
  const url = new URL(window.location.href);
  for (const name of names) url.searchParams.delete(name);
  window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
}
