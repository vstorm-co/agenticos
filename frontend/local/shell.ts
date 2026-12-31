/** What a web view does differently for an address of the app's own. */

const meta = (name: string) =>
  document.querySelector<HTMLMetaElement>(`meta[name="${name}"]`)?.content ?? "";

/** Whether the app serves this page, rather than a web server in development. */
export const packaged = () => meta("agenticos-server") !== "";

/** The language last picked, which the server's own pages keep as a cookie. */
export const keptLocale = () => meta("agenticos-locale");

/** Open the server's console, for a server these screens cannot talk to. */
export function leaveForServer(): void {
  const { pathname, search, hash } = window.location;
  if (!packaged()) throw new Error("This server needs its own console");
  const to = encodeURIComponent(pathname + search + hash);
  window.location.replace(`/-/server?to=${to}`);
}

/** Back to the app's connection page, which says why. */
export function leaveUnreachable(): void {
  if (packaged()) window.location.replace("/-/unreachable");
}

/**
 * WebKit hands the app a request without its body when that body holds a file, so
 * one is read into memory first.
 */
async function plain(body: Blob | FormData): Promise<{ bytes: ArrayBuffer; type: string }> {
  const read = new Response(body);
  return { bytes: await read.arrayBuffer(), type: read.headers.get("Content-Type") ?? "" };
}

const holdsFile = (body: unknown): body is Blob | FormData =>
  body instanceof Blob || body instanceof FormData;

function patchFetch(): void {
  const native = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    let sent = init;
    if (holdsFile(init?.body)) {
      const { bytes, type } = await plain(init.body);
      const headers = new Headers(init.headers);
      if (type && !headers.has("Content-Type")) headers.set("Content-Type", type);
      sent = { ...init, body: bytes, headers };
    }
    const response = await native(input, sent);
    // The app cannot fail a request, only answer it.
    if (response.headers.has("x-agenticos-unreachable")) throw new TypeError("Failed to fetch");
    return response;
  };
}

function patchUploads(): void {
  const { open, send, setRequestHeader } = XMLHttpRequest.prototype;
  const typed = new WeakSet<XMLHttpRequest>();
  XMLHttpRequest.prototype.open = function (this: XMLHttpRequest, ...args: unknown[]) {
    typed.delete(this);
    return Reflect.apply(open, this, args) as void;
  };
  XMLHttpRequest.prototype.setRequestHeader = function (name, value) {
    if (name.toLowerCase() === "content-type") typed.add(this);
    setRequestHeader.call(this, name, value);
  };
  XMLHttpRequest.prototype.send = function (body) {
    if (!holdsFile(body)) return send.call(this, body);
    let aborted = false;
    this.addEventListener("abort", () => (aborted = true), { once: true });
    void plain(body).then(
      ({ bytes, type }) => {
        if (aborted) return;
        if (type && !typed.has(this)) setRequestHeader.call(this, "Content-Type", type);
        send.call(this, bytes);
      },
      () => this.dispatchEvent(new ProgressEvent("error")),
    );
  };
}

/** `document.cookie` keeps nothing at such an address: the app keeps it instead. */
function patchCookies(): void {
  const kept = new Map<string, string>();
  if (keptLocale()) kept.set("NEXT_LOCALE", keptLocale());
  Object.defineProperty(document, "cookie", {
    configurable: true,
    get: () => [...kept].map(([name, value]) => `${name}=${value}`).join("; "),
    set: (cookie: string) => {
      const [pair = ""] = cookie.split(";");
      const at = pair.indexOf("=");
      kept.set(pair.slice(0, at).trim(), pair.slice(at + 1).trim());
      void window.fetch("/-/cookie", { method: "POST", body: cookie, keepalive: true });
    },
  });
}

export function installShell(): void {
  if (!packaged()) return;
  patchFetch();
  patchUploads();
  patchCookies();
}
