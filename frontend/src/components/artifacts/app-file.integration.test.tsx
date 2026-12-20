import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactNode } from "react";
import { afterEach, expect, it, vi } from "vitest";
import { useOrgStore } from "@/stores";
import * as office from "@/lib/artifact-slides-api";
import { apiClient, ApiError } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import { appFile, parseAppFile } from "@/types/app-file";
import { FileApp, InsertFile, FilePreview } from "./app-file";
import { asMarkdown, parseDocument } from "./document-markdown";
import { DocumentEditor } from "./document-editor";
import { HtmlEditor } from "./html-editor";
import { htmlFile } from "./html-editor-source";
import { createDeck, parseDeck, serializeDeck, resolveSlide } from "./slide-format";
import { SlideEditor } from "./slide-editor";

vi.mock("@/hooks/use-permissions", () => ({ usePermissions: () => ({ can: () => true }) }));
vi.mock("@/lib/file-access", () => ({ saveBlob: vi.fn() }));

const id = "39b68ecb-8586-40da-a8e3-dc4a60a21b05";
const meta = { src: "app-file:" + id, name: "Brief.pdf", size: 123, mime: "application/pdf" };
const card = appFile.parse({ ...meta, display: "card" });
function mount(children: ReactNode) {
  return render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <FileApp value={id}>{children}</FileApp>
    </QueryClientProvider>,
  );
}
afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});
const button = (name: string) => screen.getByRole("button", { name });
function drop(file: File) {
  fireEvent.drop(button("Choose a file or drop it here"), { dataTransfer: { files: [file] } });
}
const valid = new File(["data"], "Brief.pdf");
it("rejects unsupported, empty and oversized files, handles processing errors and supports retry", async () => {
  const user = userEvent.setup();
  const insert = vi.fn();
  const send = vi
    .spyOn(apiClient, "upload")
    .mockRejectedValueOnce(new Error("unsupported"))
    .mockResolvedValueOnce(meta);
  mount(<InsertFile onInsert={insert} />);
  await user.click(button("Insert file"));
  drop(new File(["text"], "bad.svg"));
  expect(screen.getByRole("alert")).toHaveTextContent("not supported");
  drop(new File([], "empty.pdf"));
  expect(screen.getByRole("alert")).toHaveTextContent("non-empty");
  const large = new File(["text"], "large.mp4");
  Object.defineProperty(large, "size", { value: 104857601 });
  drop(large);
  expect(button("Insert")).toBeDisabled();
  expect(send).not.toHaveBeenCalled();
  drop(valid);
  await user.selectOptions(screen.getByRole("combobox"), "card");
  await user.click(button("Insert"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not open");
  expect(insert).not.toHaveBeenCalled();
  await user.click(button("Insert"));
  await waitFor(() => expect(insert).toHaveBeenCalledWith(card));
  expect(send).toHaveBeenCalledWith("/apps/" + id + "/files", valid, expect.anything());
  expect(screen.queryByRole("dialog")).toBeNull();
});
it.each([
  ["app_file_quota", "this App"],
  ["organization_file_quota", "organization"],
])("explains %s without inserting the file", async (reason, scope) => {
  const user = userEvent.setup();
  const insert = vi.fn();
  vi.spyOn(apiClient, "upload").mockRejectedValueOnce(
    new ApiError(400, "capacity", {
      error: { code: "BAD_REQUEST", message: "capacity", details: { reason } },
    }),
  );
  mount(<InsertFile onInsert={insert} />);
  await user.click(button("Insert file"));
  drop(valid);
  await user.click(button("Insert"));
  expect(await screen.findByRole("alert")).toHaveTextContent(scope);
  expect(insert).not.toHaveBeenCalled();
  expect(button("Insert")).toBeEnabled();
});

it("inserts into the latest editor revision after a concurrent update", async () => {
  const user = userEvent.setup();
  const previous = vi.fn();
  const latest = vi.fn();
  const pending = Promise.withResolvers<unknown>();
  vi.spyOn(apiClient, "upload").mockReturnValue(pending.promise);
  const client = new QueryClient();
  const dialog = (onInsert: () => void) => (
    <QueryClientProvider client={client}>
      <FileApp value={id}>
        <InsertFile onInsert={onInsert} />
      </FileApp>
    </QueryClientProvider>
  );
  const view = render(dialog(previous));
  await user.click(button("Insert file"));
  drop(valid);
  await user.click(button("Insert"));
  await screen.findByRole("progressbar");
  view.rerender(dialog(latest));
  pending.resolve(meta);
  await waitFor(() => expect(latest).toHaveBeenCalledOnce());
  expect(previous).not.toHaveBeenCalled();
});
it("shows progress, then aborts without applying an outdated result", async () => {
  const user = userEvent.setup();
  const insert = vi.fn();
  const deferred = Promise.withResolvers<unknown>();
  const send = vi.spyOn(apiClient, "upload").mockImplementation((_path, _body, opts) => {
    opts?.onProgress?.(0.45);
    return deferred.promise;
  });
  mount(<InsertFile onInsert={insert} />);
  await user.click(button("Insert file"));
  drop(valid);
  await user.click(button("Insert"));
  expect(await screen.findByRole("progressbar")).toHaveAttribute("value", "0.45");
  await user.click(button("Cancel"));
  expect(send.mock.calls[0]?.[2]?.signal?.aborted).toBe(true);
  deferred.resolve(meta);
  await deferred.promise;
  expect(insert).not.toHaveBeenCalled();
});
it("keeps an aborted request silent when its rejection reaches the open dialog", async () => {
  const user = userEvent.setup();
  const insert = vi.fn();
  const pending = Promise.withResolvers<unknown>();
  const send = vi.spyOn(apiClient, "upload").mockReturnValue(pending.promise);
  const controllers = new WeakMap<AbortSignal, AbortController>();
  vi.stubGlobal(
    "AbortController",
    class extends AbortController {
      constructor() {
        super();
        controllers.set(this.signal, this);
      }
    },
  );
  mount(<InsertFile onInsert={insert} />);
  await user.click(button("Insert file"));
  drop(valid);
  await user.click(button("Insert"));
  expect(await screen.findByRole("progressbar")).toBeVisible();

  const signal = send.mock.calls[0]?.[2]?.signal;
  const transfer = signal && controllers.get(signal);
  if (!transfer) throw new Error("Missing file transfer");
  transfer.abort();
  pending.reject(transfer.signal.reason);

  await waitFor(() => expect(button("Insert")).toBeEnabled());
  expect(screen.queryByRole("alert")).toBeNull();
  expect(insert).not.toHaveBeenCalled();
});
it("embeds a PDF cover, downloads the original and releases the preview URL", async () => {
  const user = userEvent.setup();
  const fetch = vi
    .spyOn(apiClient, "raw")
    .mockResolvedValueOnce(new Response("img", { headers: { "Content-Type": "image/png" } }))
    .mockResolvedValueOnce(new Response("doc", { headers: { "Content-Type": "application/pdf" } }));
  const create = vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
  const revoke = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  const view = mount(<FilePreview file={appFile.parse(meta)} />);
  expect(await screen.findByAltText("Brief.pdf")).toHaveAttribute("src", "blob:test");
  expect(fetch).toHaveBeenCalledWith(
    "/apps/" + id + "/files/" + id + "?cover=true",
    expect.anything(),
  );
  await user.click(screen.getByRole("button"));
  await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(expect.anything(), "Brief.pdf"));
  expect(fetch).toHaveBeenLastCalledWith("/apps/" + id + "/files/" + id, expect.anything());
  view.unmount();
  expect(revoke).toHaveBeenCalledWith("blob:test");
  expect(create).toHaveBeenCalledOnce();
});
it("refuses a response with the wrong media type", async () => {
  vi.spyOn(apiClient, "raw").mockResolvedValue(new Response("not a cover"));
  mount(<FilePreview file={appFile.parse(meta)} />);
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not open");
});
it("preserves Markdown file blocks across edits, changes their width, and removes only the block", async () => {
  const user = userEvent.setup();
  const source = "Before\n\n~~~agenticos-file\n" + JSON.stringify(card) + "\n~~~\n\nAfter";
  expect(asMarkdown(parseDocument(source))).toBe(source);
  expect(parseAppFile("{")).toBeNull();
  expect(parseDocument("~~~agenticos-file\n{}\n~~~").firstChild?.type.name).toBe("code_block");
  const write = vi.fn();
  mount(<DocumentEditor onChange={write} value={source} />);
  await user.selectOptions(await screen.findByLabelText("Width"), "50");
  expect(write.mock.lastCall?.[0]).toContain('"width":50');
  await user.selectOptions(screen.getByLabelText("Display as"), "link");
  expect(write.mock.lastCall?.[0]).toContain('"display":"link"');
  await user.click(button("Remove object"));
  expect(write.mock.lastCall?.[0]).toBe("Before\n\nAfter");
});
it.each(["html", "document", "deck"])("inserts a card onto the active %s surface", async (mode) => {
  const user = userEvent.setup();
  vi.spyOn(apiClient, "upload").mockResolvedValue(meta);
  const convert = vi.spyOn(office, "exportPowerPoint").mockResolvedValue();
  const initial =
    mode === "deck"
      ? createDeck()
      : mode === "html"
        ? "<main><h1>Hi</h1></main><script>custom()</script>"
        : "Hi";
  let latest = initial;
  function Editor() {
    const [value, setValue] = useState(initial);
    const props = {
      value,
      onChange: (next: string) => {
        latest = next;
        setValue(next);
      },
      onSelectText: vi.fn(),
    };
    return mode === "html" ? (
      <HtmlEditor {...props} />
    ) : mode === "deck" ? (
      <SlideEditor {...props} />
    ) : (
      <DocumentEditor {...props} />
    );
  }
  mount(<Editor />);
  await user.click(button("Insert file"));
  drop(valid);
  await user.selectOptions(within(screen.getByRole("dialog")).getByLabelText("Display as"), "card");
  await user.click(button("Insert"));
  await waitFor(() => expect(latest).toContain(card.src));
  if (mode === "deck") {
    const parsed = parseDeck(latest);
    if (!parsed) throw Error("Expected a recognized deck");
    expect(serializeDeck(parsed)).toBe(latest);
    expect(parsed.slides[0]?.items[0]).toMatchObject({ kind: "file", file: card });
    const page = parsed.slides[0]?.items[0];
    expect(page && resolveSlide(page, (s) => s)).toEqual(page);
    await user.selectOptions(screen.getByLabelText("Display as"), "link");
    expect(latest).toContain('"display":"link"');
    await user.click(button("Presentation files"));
    await user.click(await screen.findByText("Export PPTX"));
    await waitFor(() => expect(convert).toHaveBeenCalled());
    expect(convert.mock.calls[0]?.[0].slides[0]?.items[0]).toMatchObject({
      kind: "text",
      text: "Brief.pdf",
    });
    expect(JSON.stringify(convert.mock.calls[0])).not.toContain("app-file:");
  } else if (mode === "html") {
    expect(latest).toBe(initial.replace("</main>", htmlFile(card) + "</main>"));
    await user.selectOptions(screen.getByLabelText("Display as"), "link");
    expect(latest).toContain('data-display="link"');
    await user.click(button("Remove object"));
    expect(latest).toBe(initial);
  } else expect(latest).toContain("~~~agenticos-file");
});

it("handles dropping or pasting one file on the editor and leaves text alone", async () => {
  const user = userEvent.setup();
  mount(
    <div data-app-file-target>
      <p>Body</p>
      <InsertFile onInsert={vi.fn()} />
    </div>,
  );
  const target = screen.getByText("Body");
  expect(fireEvent.dragOver(target, { dataTransfer: { types: ["text/plain"] } })).toBe(true);
  expect(fireEvent.dragOver(target, { dataTransfer: { types: ["Files"] } })).toBe(false);
  fireEvent.paste(target, { clipboardData: { files: [] } });
  expect(screen.queryByRole("dialog")).toBeNull();
  fireEvent.paste(target, { clipboardData: { files: [valid, valid] } });
  expect(screen.getByRole("alert")).toHaveTextContent("one file");
  const zone = button("Choose a file or drop it here");
  fireEvent.dragOver(zone);
  fireEvent.drop(zone, { dataTransfer: { files: [valid, valid] } });
  await user.click(zone);
  const input = document.querySelector<HTMLInputElement>("input[type=file]");
  if (!input) throw Error("Expected input");
  fireEvent.change(input, { target: { files: [] } });
  await user.upload(input, valid);
  expect(button("Insert")).toBeEnabled();
  await user.keyboard("{Escape}");
  fireEvent.drop(target, { dataTransfer: { files: [valid] } });
  expect(button("Insert")).toBeEnabled();
  expect(screen.getByText(valid.name)).toBeVisible();
});
it("never inserts a file after a workspace switch", async () => {
  const user = userEvent.setup();
  const insert = vi.fn();
  const previous = useOrgStore.getState().activeOrgId;
  try {
    vi.spyOn(apiClient, "upload").mockImplementation(async (_path, _body, opts) => {
      opts?.onProgress?.(1);
      useOrgStore.setState({ activeOrgId: "other" });
      return meta;
    });
    mount(<InsertFile onInsert={insert} />);
    await user.click(button("Insert file"));
    drop(valid);
    await user.click(button("Insert"));
    await waitFor(() => expect(apiClient.upload).toHaveBeenCalled());
    expect(insert).not.toHaveBeenCalled();
  } finally {
    act(() => useOrgStore.setState({ activeOrgId: previous }));
  }
});
it.each(["audio/ogg", "video/mp4"])("renders %s and reports playback errors", async (mime) => {
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  vi.spyOn(apiClient, "raw").mockResolvedValue(
    new Response("media", { headers: { "Content-Type": mime } }),
  );
  mount(<FilePreview file={appFile.parse({ ...meta, mime })} />);
  const media = await screen.findByLabelText(meta.name);
  expect(media).toHaveAttribute("controls");
  fireEvent.error(media);
  expect(screen.getByRole("alert")).toHaveTextContent("Could not open");
});
it("shows a media thumbnail separately from playback, including download failure", async () => {
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
  vi.spyOn(apiClient, "raw")
    .mockResolvedValueOnce(new Response("media", { headers: { "Content-Type": "video/mp4" } }))
    .mockRejectedValueOnce(new Error("offline"));
  mount(
    <>
      <FilePreview compact file={appFile.parse({ ...meta, mime: "video/mp4" })} />
      <FilePreview file={{ ...card, src: "app-file:00000000-0000-0000-0000-000000000001" }} />
    </>,
  );
  const media = await screen.findByLabelText(meta.name);
  expect(media).not.toHaveAttribute("controls");
  fireEvent.click(screen.getByRole("button"));
  expect(await screen.findByRole("alert")).toHaveTextContent("Could not open");
});
it.each([
  ["application/pdf", "image/png", "img"],
  ["video/webm", "video/webm", "video"],
  ["audio/mpeg", "audio/mpeg", "audio"],
])(
  "only sends %s to the isolated preview's own channel and selects by source offset",
  async (mime, responseType, kind) => {
    vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
    vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
    vi.spyOn(apiClient, "raw").mockImplementation(
      async () => new Response("cover", { headers: { "Content-Type": responseType } }),
    );
    const value = "<h2>One</h2><p>Two</p>" + htmlFile(appFile.parse({ ...meta, mime }));
    const view = mount(<HtmlEditor value={value} onChange={vi.fn()} onSelectText={vi.fn()} />);
    const frame = screen.getByTitle<HTMLIFrameElement>("Preview");
    const channel = frame.srcdoc.match(/data-channel="([^"]+)"/)?.[1];
    expect(channel).toBeTruthy();
    const endpoints = new MessageChannel();
    const send = vi.spyOn(endpoints.port1, "postMessage");
    function connect(data: string | undefined, origin = "null") {
      fireEvent(
        window,
        new MessageEvent("message", {
          source: frame.contentWindow,
          origin,
          data,
          ports: [endpoints.port1],
        }),
      );
    }
    try {
      connect("wrong");
      connect(channel, "https://outside.test");
      expect(send).not.toHaveBeenCalled();
      connect(channel);
      await waitFor(() =>
        expect(send).toHaveBeenCalledWith(
          expect.objectContaining({ kind, blob: expect.anything() }),
        ),
      );
      await act(async () => endpoints.port2.postMessage("invalid offset"));
      expect(screen.getByRole("textbox")).toHaveValue("One");
      await act(async () => endpoints.port2.postMessage(value.indexOf("<p>")));
      await waitFor(() => expect(screen.getByRole("textbox")).toHaveValue("Two"));
    } finally {
      view.unmount();
      endpoints.port1.close();
      endpoints.port2.close();
    }
  },
);

it("displays the rounded size of a large attachment while selecting a display mode", async () => {
  const user = userEvent.setup();
  mount(<InsertFile onInsert={vi.fn()} />);
  await user.click(button("Insert file"));
  drop(new File([new Uint8Array(1572864)], "Video.webm", { type: "video/webm" }));
  expect(screen.getByText("1.5 MB")).toBeVisible();
});

it("downloads a file card during slide playback", async () => {
  vi.spyOn(apiClient, "raw").mockResolvedValue(
    new Response("doc", { headers: { "Content-Type": "application/pdf" } }),
  );
  mount(<FilePreview compact playback file={card} />);
  fireEvent.click(screen.getByRole("button", { name: /Brief.pdf/ }));
  await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(expect.anything(), "Brief.pdf"));
});
