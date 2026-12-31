import { Blob as NodeBlob, File as NodeFile } from "node:buffer";

import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { installShell } from "./shell";

const native = {
  fetch: window.fetch,
  open: XMLHttpRequest.prototype.open,
  send: XMLHttpRequest.prototype.send,
  setRequestHeader: XMLHttpRequest.prototype.setRequestHeader,
};
const sent = vi.fn<typeof fetch>();
// jsdom has a form and a blob of its own, which Node's `Response` cannot read.
const NodeFormData = (await new Response(new URLSearchParams("a=1")).formData()).constructor;

beforeEach(() => {
  vi.stubGlobal("Blob", NodeBlob);
  vi.stubGlobal("File", NodeFile);
  vi.stubGlobal("FormData", NodeFormData);
  document.head.innerHTML = `<meta name="agenticos-server" content="https://acme.test">
    <meta name="agenticos-locale" content="pl">`;
  sent.mockReset().mockResolvedValue(new Response("{}"));
  window.fetch = sent;
});

afterEach(() => {
  vi.unstubAllGlobals();
  document.head.innerHTML = "";
  window.fetch = native.fetch;
  Object.assign(XMLHttpRequest.prototype, {
    open: native.open,
    send: native.send,
    setRequestHeader: native.setRequestHeader,
  });
  Reflect.deleteProperty(document, "cookie");
});

it("changes nothing on a page the app did not write", () => {
  document.head.innerHTML = "";
  installShell();
  expect(window.fetch).toBe(sent);
});

it("sends a form with a file as bytes, with the type that names its boundary", async () => {
  installShell();
  const form = new FormData();
  form.append("file", new File(["hello"], "note.txt"));
  await fetch("/api/files", { method: "POST", body: form });
  const init = sent.mock.calls[0]![1]!;
  expect(init.body).not.toBeInstanceOf(FormData);
  expect((init.body as ArrayBuffer).byteLength).toBeGreaterThan(5);
  expect(new Headers(init.headers).get("Content-Type")).toMatch(/^multipart\/form-data; boundary=/);
});

it("leaves any other request as it is", async () => {
  installShell();
  const init = { method: "POST", body: "{}" };
  await fetch("/api/me", init);
  expect(sent).toHaveBeenCalledExactlyOnceWith("/api/me", init);
});

it("fails like a network when the app could not reach the server", async () => {
  sent.mockResolvedValue(
    new Response("", { status: 504, headers: { "x-agenticos-unreachable": "1" } }),
  );
  installShell();
  await expect(fetch("/api/me")).rejects.toBeInstanceOf(TypeError);
});

it("keeps the picked language with the app, where the server's pages find it", () => {
  installShell();
  expect(document.cookie).toBe("NEXT_LOCALE=pl");
  document.cookie = "NEXT_LOCALE=de; path=/; max-age=60";
  expect(document.cookie).toBe("NEXT_LOCALE=de");
  expect(sent).toHaveBeenCalledWith(
    "/-/cookie",
    expect.objectContaining({ body: "NEXT_LOCALE=de; path=/; max-age=60" }),
  );
});

it("sends an upload with progress as bytes too", async () => {
  const send = vi.fn();
  const setHeader = vi.fn();
  Object.assign(XMLHttpRequest.prototype, { send, setRequestHeader: setHeader });
  installShell();
  const request = new XMLHttpRequest();
  request.open("POST", "/api/files");
  request.send(new Blob(["hello"], { type: "text/plain" }));
  await vi.waitFor(() => expect(send).toHaveBeenCalled());
  expect((send.mock.calls[0]![0] as ArrayBuffer).byteLength).toBe(5);
  expect(setHeader).toHaveBeenCalledWith("Content-Type", "text/plain");
});
