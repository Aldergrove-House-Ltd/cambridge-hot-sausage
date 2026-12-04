/**
 * The booking page keeps its slot hold in React state. A reload, or coming
 * back from Stripe without the back/forward cache, starts a fresh page that
 * no longer knows the token, while the server keeps the slot held (up to
 * ~37 minutes once a payment session exists): the customer's own slot then
 * shows as taken. Remembering the token per tab lets a fresh page give it
 * back.
 */
const KEY = "chs-event-hold";

export function rememberHold(token: string): void {
  try {
    sessionStorage.setItem(KEY, token);
  } catch {
    // storage disabled: the hold simply lapses on its own
  }
}

/** Forget the stored hold if it is `token` (or any hold, without one). */
export function forgetHold(token?: string): void {
  try {
    if (!token || sessionStorage.getItem(KEY) === token) sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
}

/** The hold a previous page in this tab left behind, removed from storage. */
export function takeStoredHold(): string | null {
  try {
    const token = sessionStorage.getItem(KEY);
    sessionStorage.removeItem(KEY);
    return token;
  } catch {
    return null;
  }
}
