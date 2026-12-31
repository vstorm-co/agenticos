/**
 * The address this console's server is reached at, for a link that leaves the app
 * or one that came from outside it.
 *
 * In a browser that is the page's own origin. A console packaged in an app runs at
 * an address only that app has, and the app names the server in the page.
 */
export function serverOrigin(): string {
  const named = document.querySelector<HTMLMetaElement>('meta[name="agenticos-server"]')?.content;
  return named || window.location.origin;
}
