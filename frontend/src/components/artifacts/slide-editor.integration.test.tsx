import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactElement, type ReactNode } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import {
  MAX_IMAGE_BYTES,
  MAX_ITEMS,
  parseValue,
  type SlideDeck,
  type SlideItem,
} from "@/types/artifact-slides";

import { SlideEditor } from "./slide-editor";
import { transformBox } from "./slide-canvas";
import {
  createDeck,
  isDeck,
  makeSlide,
  parseDeck,
  reorder,
  resolveDeck,
  resolveSlide,
  textPosition,
  textColor,
  serializeDeck,
} from "./slide-format";
import { UseTemplateButton } from "./use-template-button";

const state = vi.hoisted(() => ({ phone: false, canEdit: true, push: vi.fn() }));
vi.mock("@/hooks/use-phone-layout", () => ({ usePhoneLayout: () => state.phone }));
vi.mock("@/hooks/use-permissions", () => ({
  usePermissions: () => ({ can: () => state.canEdit }),
}));
vi.mock("@/lib/locale-navigation", () => ({ useRouter: () => ({ push: state.push }) }));
vi.mock("@/lib/file-access", () => ({ saveBlob: vi.fn() }));
vi.mock("sonner", () => ({ toast: { error: vi.fn() } }));

function mount(element: ReactElement) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } });
  return render(element, {
    wrapper: ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
}

beforeEach(() => {
  state.phone = false;
  state.canEdit = true;
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

function button(name: string) {
  return screen.getByRole("button", { name });
}
function edit(source: string | SlideDeck = "Quarterly review") {
  const onSelect = vi.fn();
  const initial = typeof source === "string" ? createDeck(source) : serializeDeck(source);
  const onChange = vi.fn<(value: string) => void>();
  function Editor() {
    const [value, setValue] = useState(initial);
    return (
      <SlideEditor
        value={value}
        onChange={(v) => {
          onChange(v);
          setValue(v);
        }}
        onSelectText={onSelect}
        resolveText={(text) => text.replaceAll("{{table:test}}", "42")}
      />
    );
  }
  mount(<Editor />);
  function current(): SlideDeck {
    const result = parseDeck(onChange.mock.lastCall?.[0] ?? initial);
    if (!result) throw new Error("Missing deck");
    return result;
  }
  return { current, onSelect, onChange };
}

function halfSizeCanvas(item: HTMLElement) {
  const canvas = item.parentElement;
  if (!canvas) throw new Error("Missing slide canvas");
  vi.spyOn(canvas, "getBoundingClientRect").mockReturnValue(new DOMRect(0, 0, 480, 270));
  return canvas;
}

function photoPage() {
  const page = makeSlide();
  page.items.push({
    kind: "image",
    id: "image",
    x: 0,
    y: 0,
    w: 200,
    h: 150,
    src: "data:image/png;base64," + "A".repeat(2_700_000),
    alt: "Photo",
  });
  return page;
}

function stubImage(width: number, height: number, ready = Promise.resolve()) {
  const decode = vi.fn(() => ready);
  vi.stubGlobal(
    "Image",
    class {
      naturalWidth = width;
      naturalHeight = height;
      decode = decode;
    },
  );
  return decode;
}

function importSlides() {
  const file = new File(["x"], "company.pptx");
  fireEvent.change(screen.getByLabelText("Import PPTX"), { target: { files: [file] } });
  return file;
}

describe("Slide format", () => {
  it("treats text as data and leaves hand-edited HTML in the source editor", () => {
    const attack = "</script><img src=x>";
    const deck = createDeck(attack);
    expect(isDeck(deck)).toBe(true);
    expect(deck).not.toContain(attack);
    expect(parseDeck(deck)?.slides[0]?.items[0]).toMatchObject({ text: attack });
    expect(isDeck(deck.replace('"slides":', '"foo":'))).toBe(false);
    expect(isDeck(deck.replace('"slides":', "!"))).toBe(false);
    expect(isDeck(deck.replace("<body>", "<body onclick='x'>"))).toBe(false);
    expect(resolveDeck("<h1>Title</h1>", () => "ignored")).toBe("<h1>Title</h1>");
    mount(<SlideEditor value="bad" onChange={vi.fn()} />);
    expect(screen.getByRole("alert")).toBeVisible();
  });
  it("resolves linked table data on a copy, with image descriptions and chart points", () => {
    const id = "088bf7cf-d173-49f7-81c4-5c29840ea856";
    const token = "{{table:" + id + ":" + id + ":" + id + "}}";
    expect(parseValue("{{table:bad}}")).toBeNull();
    expect(parseValue(token)).toEqual(token);
    const page = makeSlide(token + " " + token);
    const lookup = (text: string) => text.replaceAll(token, "12");
    const chart: SlideItem = {
      kind: "chart",
      x: 0,
      y: 0,
      w: 100,
      h: 50,
      color: "#772211",
      id: "chart",
      points: [
        { label: token, value: token },
        { label: "B", value: 2 },
      ],
    };
    const photo: SlideItem = {
      kind: "image",
      x: 0,
      y: 0,
      w: 20,
      h: 30,
      id: "i",
      src: "data:image/png;base64,QQ==",
      alt: "Logo " + token,
    };
    page.items.push(chart, photo);
    const html = serializeDeck({ slides: [page] });
    expect(parseDeck(resolveDeck(html, lookup))?.slides[0]?.items).toMatchObject([
      { text: "12 12" },
      { points: [{ label: "12", value: 12 }, { value: 2 }] },
      { alt: "Logo 12" },
    ]);
    expect(parseDeck(html)?.slides[0]?.items[1]).toEqual(chart);
    expect(resolveSlide(chart, (raw) => raw)).toEqual(chart);
    expect(() =>
      serializeDeck({
        slides: [{ ...page, items: [{ ...photo, src: "https://invalid.invalid/" }] }],
      }),
    ).toThrow();
    expect(() => serializeDeck({ slides: [{ ...page, items: [chart, chart] }] })).toThrow();
    expect(() => serializeDeck({ slides: [page, page] })).toThrow();
    expect(reorder([page], "bad", page.id)).toEqual([page]);
  });
  it("keeps moved and resized objects within the page", () => {
    const box = { x: 10, y: 15, w: 100, h: 200 };
    expect(transformBox(box, 960, -22, false)).toEqual({ x: 860, y: 0, w: 100, h: 200 });
    expect(transformBox(box, -250, 960, true)).toEqual({ x: 10, y: 15, w: 1, h: 525 });
    expect(box.x).toBe(10);
  });
});

describe("Slide editor", () => {
  it("does not offer edits when the supplied deck has no pages", () => {
    mount(<SlideEditor value="" parsed={{ slides: [] }} onChange={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Add slide" })).toBeNull();
  });

  it("propagates a failed write without reporting invalid slide data", () => {
    const failure = new Error("Draft write failed");
    const write = () => {
      throw failure;
    };
    const reported = vi.fn((event: ErrorEvent) => {
      if (event.error === failure) event.preventDefault();
    });
    mount(<SlideEditor value={createDeck()} onChange={write} />);
    window.addEventListener("error", reported);
    try {
      fireEvent.click(button("Add slide"));
      expect(reported).toHaveBeenCalledWith(expect.objectContaining({ error: failure }));
      expect(toast.error).not.toHaveBeenCalled();
      expect(screen.queryByRole("button", { name: "Slide 2" })).toBeNull();
    } finally {
      window.removeEventListener("error", reported);
    }
  });

  it("rejects a duplicate that would exceed the 5 MiB limit without changing selection", () => {
    const { onChange } = edit({ slides: [photoPage()] });
    fireEvent.click(button("Duplicate slide"));
    expect(toast.error).toHaveBeenCalledWith("The presentation is too large. Try smaller images.");
    expect(onChange).not.toHaveBeenCalled();
    expect(button("Slide 1")).toHaveAttribute("aria-current", "true");
  });

  it("preserves the draft when the deck-wide object limit blocks an insertion", () => {
    const fullPages = Array.from({ length: 300 / MAX_ITEMS }, () => ({
      ...makeSlide(),
      items: Array.from({ length: MAX_ITEMS }, () => makeSlide("Title").items).flat(),
    }));
    const { onChange, onSelect } = edit({ slides: [makeSlide(), ...fullPages] });
    fireEvent.click(button("Chart"));
    expect(toast.error).toHaveBeenCalledWith(
      "Check the slide data or reduce the number of objects.",
    );
    expect(onChange).not.toHaveBeenCalled();
    expect(onSelect).not.toHaveBeenCalled();
    fireEvent.click(button("Slide 2"));
    expect(button("Image")).toBeDisabled();
    expect(button("Chart")).toBeDisabled();
  });

  it("previews a scaled drag and resize but commits each only when its pointer is released", () => {
    const { current, onChange, onSelect } = edit();
    const title = button("Quarterly review");
    const canvas = halfSizeCanvas(title);
    const down = { pointerId: 1, clientX: 20, clientY: 10 };
    const moved = { pointerId: 1, clientX: 32, clientY: 27 };
    const other = { pointerId: 2, clientX: 80, clientY: 40 };
    fireEvent.pointerDown(title, { ...down, button: 2 });
    expect(onSelect).not.toHaveBeenCalled();
    fireEvent.pointerDown(title, down);
    expect(onSelect).toHaveBeenLastCalledWith("Quarterly review");
    fireEvent.pointerDown(title, other);
    fireEvent.pointerMove(title, moved);
    fireEvent.pointerMove(title, other);
    fireEvent.pointerCancel(title, other);
    fireEvent.pointerUp(title, other);
    expect(title).toHaveStyle({ left: "10%", top: "40%" });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.pointerUp(title, moved);
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 96, y: 216, w: 816, h: 220 });
    const handle = button("Resize object");
    const resized = { pointerId: 1, clientX: 44, clientY: 8 };
    fireEvent.pointerDown(handle, down);
    fireEvent.pointerMove(handle, resized);
    expect(title).toHaveStyle({ width: "90%", height: "40%" });
    expect(onChange).toHaveBeenCalledTimes(1);
    fireEvent.pointerUp(handle, resized);
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 96, y: 216, w: 864, h: 216 });
    expect(onChange).toHaveBeenCalledTimes(2);
    fireEvent.pointerDown(canvas);
    expect(onSelect).toHaveBeenLastCalledWith("");
    expect(title).toHaveAttribute("aria-pressed", "false");
  });

  it("discards cancelled and stationary drags and never overwrites newer geometry", () => {
    const { current, onChange } = edit();
    const title = button("Quarterly review");
    const down = { pointerId: 1, clientX: 10, clientY: 10 };
    const moved = { pointerId: 1, clientX: 22, clientY: 15 };
    fireEvent.pointerDown(title, down);
    expect(title).toHaveAttribute("aria-pressed", "true");
    fireEvent.pointerUp(title, moved);
    halfSizeCanvas(title);
    fireEvent.pointerDown(title, down);
    fireEvent.pointerUp(title, down);
    fireEvent.pointerDown(title, down);
    fireEvent.pointerMove(title, moved);
    expect(title).toHaveStyle({ left: "10%" });
    fireEvent.pointerCancel(title, moved);
    expect(title).toHaveStyle({ left: "7.5%" });
    fireEvent.pointerUp(title, moved);
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.pointerDown(title, down);
    fireEvent.change(screen.getByLabelText("Width"), { target: { value: "420" } });
    fireEvent.pointerUp(title, moved);
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 72, y: 182, w: 420 });
    expect(onChange).toHaveBeenCalledOnce();
  });

  it("nudges and resizes with the keyboard and leaves non-arrow keys alone", () => {
    const { current } = edit();
    const title = button("Quarterly review");
    fireEvent.keyDown(title, { key: "ArrowLeft" });
    fireEvent.keyDown(title, { key: "ArrowUp" });
    fireEvent.keyDown(title, { key: "ArrowDown", altKey: true });
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 71, y: 181, w: 816, h: 221 });
    const handle = button("Resize object");
    fireEvent.keyDown(handle, { key: "ArrowLeft" });
    expect(current().slides[0]?.items[0]).toMatchObject({ w: 815 });
    fireEvent.keyDown(handle, { key: "ArrowRight" });
    fireEvent.keyDown(handle, { key: "ArrowDown" });
    expect(fireEvent.keyDown(handle, { key: "Tab" })).toBe(true);
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 71, y: 181, w: 816, h: 222 });
  });

  it("selects text from both fields and keeps an empty text box accessible after blur", () => {
    const { current, onSelect } = edit();
    const title = button("Quarterly review");
    fireEvent.click(title);
    const field = screen.getByRole("textbox", { name: "Text" });
    fireEvent.select(field, { target: { selectionStart: 10, selectionEnd: 16 } });
    expect(onSelect).toHaveBeenLastCalledWith("review");
    fireEvent.select(field, { target: { selectionStart: 10, selectionEnd: 10 } });
    expect(onSelect).toHaveBeenLastCalledWith("Quarterly review");
    fireEvent.keyDown(title, { key: "Enter" });
    const inline = screen.getByRole("textbox", { name: "Edit text on slide" });
    expect(inline).toHaveFocus();
    fireEvent.select(inline, { target: { selectionStart: 5, selectionEnd: 5 } });
    expect(onSelect).toHaveBeenLastCalledWith("Quarterly review");
    fireEvent.keyDown(inline, { key: "Backspace" });
    fireEvent.change(inline, { target: { value: "" } });
    fireEvent.blur(inline);
    expect(inline).not.toBeInTheDocument();
    expect(current().slides[0]?.items[0]).toMatchObject({ text: "" });
    expect(screen.getByRole("button", { name: "Text", pressed: true })).toBeVisible();
  });

  it("edits in place, changes typography, exposes a selection, and moves an object using the keyboard", () => {
    const { current, onSelect } = edit();
    const title = button("Quarterly review");
    fireEvent.keyDown(title, { key: "ArrowRight", shiftKey: true });
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 82 });
    fireEvent.click(button("Bold"));
    fireEvent.change(screen.getByLabelText("Width"), { target: { value: "960" } });
    expect(current().slides[0]?.items[0]).toMatchObject({ w: 816 });
    fireEvent.change(screen.getByLabelText("Font size"), { target: { value: "42" } });
    fireEvent.change(screen.getByLabelText("Color"), { target: { value: "#123abc" } });
    fireEvent.change(screen.getByLabelText("Width"), { target: { value: "320" } });
    fireEvent.change(screen.getByLabelText("Height"), { target: { value: "118" } });
    fireEvent.change(screen.getByLabelText("Background"), { target: { value: "#eaffee" } });
    fireEvent.keyDown(button("Resize object"), { key: "ArrowUp" });
    fireEvent.change(screen.getByRole("textbox", { name: "Text" }), {
      target: { value: "New title" },
    });
    fireEvent.dblClick(button("New title"));
    const field = screen.getByRole("textbox", { name: "Edit text on slide" });
    fireEvent.change(field, { target: { value: "My {{table:test}}" } });
    fireEvent.select(field, { target: { selectionStart: 0, selectionEnd: 2 } });
    expect(onSelect).toHaveBeenCalledWith("My");
    fireEvent.keyDown(field, { key: "Escape" });
    expect(current().slides[0]).toMatchObject({
      background: "#eaffee",
      items: [
        {
          kind: "text",
          text: "My {{table:test}}",
          bold: false,
          size: 42,
          color: "#123abc",
          w: 320,
          h: 117,
        },
      ],
    });
    expect(screen.getAllByText("My 42").length).toBeGreaterThan(0);
    fireEvent.click(button("Bring to front"));
    fireEvent.click(button("Remove object"));
    expect(current().slides[0]?.items).toHaveLength(0);
    fireEvent.click(button("Text"));
    expect(current().slides[0]?.items[0]).toMatchObject({ kind: "text" });
  });
  it("drags slide thumbnails, duplicates, reorders and confirms deletion", async () => {
    const { current } = edit();
    fireEvent.click(button("Add slide"));
    fireEvent.click(button("Duplicate slide"));
    const first = button("Slide 1");
    const target = button("Slide 3");
    const transfer = { setData: vi.fn(), getData: vi.fn(() => current().slides[0]?.id) };
    fireEvent.dragStart(first, { dataTransfer: transfer });
    expect(transfer.setData).toHaveBeenCalledWith(
      "application/x-agenticos-slide",
      current().slides[0]?.id,
    );
    fireEvent.dragOver(target);
    fireEvent.drop(target, { dataTransfer: transfer });
    fireEvent.dragEnd(first);
    expect(current().slides[2]?.items[0]).toMatchObject({ text: "Quarterly review" });
    fireEvent.click(button("Move slide earlier"));
    fireEvent.click(button("Move slide later"));
    fireEvent.keyDown(button("Slide 3"), { key: "ArrowUp", altKey: true });
    expect(current().slides[1]?.items[0]).toMatchObject({ text: "Quarterly review" });
    fireEvent.click(button("Slide 1"));
    fireEvent.click(button("Delete slide"));
    fireEvent.click(button("Cancel"));
    expect(current().slides).toHaveLength(3);
    fireEvent.click(button("Delete slide"));
    fireEvent.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Delete slide" }),
    );
    expect(current().slides).toHaveLength(2);
  });

  it("duplicates objects with new IDs and edits the copy independently", () => {
    const { current } = edit();
    fireEvent.click(button("Chart"));
    const original = current().slides[0];
    fireEvent.click(button("Duplicate slide"));
    const copy = current().slides[1];
    expect(copy?.id).not.toEqual(original?.id);
    expect(copy?.items[0]?.id).not.toEqual(original?.items[0]?.id);
    fireEvent.click(button("Quarterly review"));
    fireEvent.change(screen.getByRole("textbox", { name: "Text" }), {
      target: { value: "Copy" },
    });
    expect(current().slides[0]).toEqual(original);
    expect(current().slides[1]?.items[0]).toMatchObject({ text: "Copy" });
    expect(current().slides[1]?.items[1]).toEqual(copy?.items[1]);
  });

  it("ignores invalid moves and selects the previous slide when the last slide is deleted", async () => {
    const user = userEvent.setup();
    const { current, onChange } = edit({ slides: [makeSlide("First"), makeSlide("Last")] });
    const first = button("Slide 1");
    fireEvent.keyDown(first, { key: "ArrowDown" });
    fireEvent.keyDown(first, { key: "Tab", altKey: true });
    fireEvent.keyDown(first, { key: "ArrowUp", altKey: true });
    fireEvent.drop(first, { dataTransfer: { getData: () => "unknown" } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.keyDown(first, { key: "ArrowDown", altKey: true });
    expect(button("Slide 2")).toHaveAttribute("aria-current", "true");
    fireEvent.click(button("Delete slide"));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(current().slides).toHaveLength(2);
    fireEvent.click(button("Delete slide"));
    fireEvent.click(
      within(screen.getByRole("dialog")).getByRole("button", { name: "Delete slide" }),
    );
    expect(button("Slide 1")).toHaveAttribute("aria-current", "true");
    expect(button("Last")).toBeVisible();
    expect(button("Delete slide")).toBeDisabled();
  });

  it("preserves the last slide if a remote revision removes the others during confirmation", () => {
    const page = makeSlide("Keep");
    const onChange = vi.fn();
    const renderDeck = (deck: SlideDeck) => (
      <SlideEditor value={serializeDeck(deck)} onChange={onChange} />
    );
    const { rerender } = mount(renderDeck({ slides: [page, makeSlide("Other")] }));
    fireEvent.click(button("Delete slide"));
    const dialog = screen.getByRole("dialog");
    rerender(renderDeck({ slides: [page] }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Delete slide" }));
    expect(onChange).not.toHaveBeenCalled();
    expect(button("Keep")).toBeVisible();
    expect(button("Delete slide")).toBeDisabled();
  });

  it("edits labels and chart values without losing incomplete numeric input", () => {
    const { current } = edit("");
    fireEvent.click(button("Chart"));
    const label = screen.getAllByLabelText("Label").at(0);
    const field = screen.getAllByLabelText("Value").at(0);
    if (!field || !label) throw new Error("Missing chart data");
    fireEvent.focus(label);
    fireEvent.change(label, { target: { value: "" } });
    expect(current().slides[0]?.items[0]).toMatchObject({
      points: [{ label: " " }, { label: "B" }, { label: "C" }],
    });
    fireEvent.change(label, { target: { value: "Jan" } });
    field.focus();
    fireEvent.change(field, { target: { value: "-" } });
    expect(field).toHaveAttribute("aria-invalid", "true");
    fireEvent.keyDown(field, { key: "Backspace" });
    expect(field).toHaveFocus();
    fireEvent.keyDown(field, { key: "Enter" });
    expect(field).toHaveValue("20");
    fireEvent.change(field, { target: { value: "-3.5" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.click(button("Add data point"));
    expect(screen.getAllByLabelText("Value")).toHaveLength(4);
    const remove = screen.getAllByLabelText("Remove data point").at(-1);
    if (remove) fireEvent.click(remove);
    expect(current().slides[0]?.items[0]).toMatchObject({
      kind: "chart",
      points: [{ label: "Jan", value: -3.5 }, { value: 44 }, { value: 30 }],
    });
  });
  it("reads a chosen local picture and never treats markup as an image", async () => {
    const { current } = edit("");
    const file = screen.getByLabelText("Image", { selector: "input" });
    const picker = vi.spyOn(file, "click");
    fireEvent.click(button("Image"));
    expect(picker).toHaveBeenCalledOnce();
    fireEvent.change(file, { target: { files: [] } });
    expect(current().slides[0]?.items).toHaveLength(0);
    const bad = new File(["x"], "x.svg", { type: "image/svg+xml" });
    fireEvent.change(file, { target: { files: [bad] } });
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(current().slides[0]?.items).toHaveLength(0);
    stubImage(20, 20);
    const photo = new File(["x"], "pic.png", { type: "image/png" });
    fireEvent.change(file, { target: { files: [photo] } });
    await waitFor(() =>
      expect(current().slides[0]?.items[0]).toMatchObject({ kind: "image", alt: "pic.png" }),
    );
    fireEvent.change(screen.getByLabelText("Image description"), { target: { value: "Logo" } });
    expect(current().slides[0]?.items[0]).toMatchObject({ alt: "Logo" });
  });

  it.each(["error", "load"])("rejects a FileReader %s without image data", async (event) => {
    vi.spyOn(FileReader.prototype, "readAsDataURL").mockImplementation(function (this: FileReader) {
      this.dispatchEvent(new ProgressEvent(event));
    });
    const { onChange } = edit();
    const photo = new File(["x"], "logo.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Image", { selector: "input" }), {
      target: { files: [photo] },
    });
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Choose a PNG or JPEG under 3 MB and 16 megapixels.",
      ),
    );
    expect(onChange).not.toHaveBeenCalled();
  });

  it("limits both the stored image size and the decoded pixel count", async () => {
    const decode = stubImage(4000, 4001);
    const { onChange } = edit();
    const input = screen.getByLabelText("Image", { selector: "input" });
    const large = new File([new Uint8Array(MAX_IMAGE_BYTES + 1)], "large.png", {
      type: "image/png",
    });
    fireEvent.change(input, { target: { files: [large] } });
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(1));
    expect(decode).not.toHaveBeenCalled();
    const compressed = new File(["x"], "compressed.jpg", { type: "image/jpeg" });
    fireEvent.change(input, { target: { files: [compressed] } });
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2));
    expect(decode).toHaveBeenCalledOnce();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("discards an image when the user changes slides during decoding", async () => {
    const pending = Promise.withResolvers<void>();
    const decode = stubImage(200, 100, pending.promise);
    const { current } = edit();
    const photo = new File(["x"], "logo.png", { type: "image/png" });
    fireEvent.change(screen.getByLabelText("Image", { selector: "input" }), {
      target: { files: [photo] },
    });
    await waitFor(() => expect(decode).toHaveBeenCalledOnce());
    fireEvent.click(button("Add slide"));
    const before = current();
    pending.resolve();
    await waitFor(() => expect(toast.error).toHaveBeenCalledOnce());
    expect(current()).toEqual(before);
  });

  it("keeps local templates available without permission to convert PowerPoint files", async () => {
    state.canEdit = false;
    const user = userEvent.setup();
    edit();
    await user.click(button("Presentation files"));
    expect(screen.queryByLabelText("Import PPTX")).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Import PPTX" })).toBeNull();
    expect(screen.queryByRole("menuitem", { name: "Export PPTX" })).toBeNull();
    expect(screen.getByRole("menuitem", { name: "Download HTML template" })).toBeVisible();
  });

  it("does not replace the draft when the import prompt is dismissed or cancelled", async () => {
    const user = userEvent.setup();
    const upload = vi.spyOn(apiClient, "upload").mockResolvedValue({
      deck: { slides: [makeSlide("Incoming")] },
      skipped: 0,
    });
    const { onChange } = edit();
    const picker = screen.getByLabelText("Import PPTX");
    const open = vi.spyOn(picker, "click");
    await user.click(button("Presentation files"));
    await user.click(screen.getByRole("menuitem", { name: "Import PPTX" }));
    expect(open).toHaveBeenCalledOnce();
    fireEvent.change(picker, { target: { files: [] } });
    expect(upload).not.toHaveBeenCalled();
    importSlides();
    await screen.findByRole("dialog");
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    importSlides();
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(button("Quarterly review")).toBeVisible();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("validates the combined size of imported slides before replacing the draft", async () => {
    vi.spyOn(apiClient, "upload").mockResolvedValue({
      deck: { slides: [photoPage(), photoPage()] },
      skipped: 0,
    });
    const { onChange } = edit();
    importSlides();
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Import PPTX" }));
    expect(toast.error).toHaveBeenCalledWith("The presentation is too large. Try smaller images.");
    expect(onChange).not.toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Quarterly review" })).toBeVisible();
  });

  it("refuses malformed import results and failed exports without saving any file", async () => {
    vi.spyOn(apiClient, "upload").mockResolvedValue({ deck: { slides: [] }, skipped: 0 });
    vi.spyOn(apiClient, "raw").mockRejectedValue(new Error("Access denied"));
    const user = userEvent.setup();
    const { onChange } = edit();
    importSlides();
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        "Could not import this PPTX. Check the file format and size.",
      ),
    );
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(button("Presentation files"));
    await user.click(screen.getByRole("menuitem", { name: "Export PPTX" }));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Could not export this presentation."),
    );
    expect(saveBlob).not.toHaveBeenCalled();
    expect(onChange).not.toHaveBeenCalled();
  });

  it("marks an unresolved chart value and blocks PowerPoint export before sending anything", async () => {
    const id = "088bf7cf-d173-49f7-81c4-5c29840ea856";
    const page = makeSlide();
    page.items.push({
      kind: "chart",
      id: "chart",
      x: 10,
      y: 20,
      w: 200,
      h: 100,
      color: "#123456",
      points: [{ label: "Revenue", value: "{{table:" + id + ":" + id + ":" + id + "}}" }],
    });
    const raw = vi.spyOn(apiClient, "raw");
    const user = userEvent.setup();
    mount(<SlideEditor value={serializeDeck({ slides: [page] })} onChange={vi.fn()} />);
    expect(button("Revenue")).toHaveTextContent("–");
    await user.click(button("Presentation files"));
    await user.click(screen.getByRole("menuitem", { name: "Export PPTX" }));
    expect(toast.error).toHaveBeenCalledWith("Check the chart’s linked values before exporting.");
    expect(raw).not.toHaveBeenCalled();
    expect(saveBlob).not.toHaveBeenCalled();
  });

  it("waits for confirmation before replacing slides and exports an editable presentation", async () => {
    const user = userEvent.setup();
    const deck = { slides: [makeSlide("Imported")] };
    const upload = vi.spyOn(apiClient, "upload").mockResolvedValue({ deck, skipped: 2 });
    const { current } = edit();
    const file = importSlides();
    const dialog = await screen.findByRole("dialog");
    expect(upload).toHaveBeenCalledWith("/apps/slides/import", file);
    expect(dialog).toHaveTextContent("Objects skipped — 2");
    expect(current().slides[0]?.items[0]).toMatchObject({ text: "Quarterly review" });
    await user.click(within(dialog).getByRole("button", { name: "Import PPTX" }));
    expect(current()).toEqual(deck);
    const raw = vi.spyOn(apiClient, "raw").mockResolvedValue(new Response("pptx"));
    await user.click(button("Presentation files"));
    await user.click(screen.getByRole("menuitem", { name: "Export PPTX" }));
    expect(raw).toHaveBeenCalledWith("/apps/slides/export", { method: "POST", body: deck });
    await waitFor(() =>
      expect(saveBlob).toHaveBeenCalledWith(expect.anything(), "presentation.pptx"),
    );
    await user.click(button("Presentation files"));
    await user.click(screen.getByRole("menuitem", { name: "Download HTML template" }));
    expect(saveBlob).toHaveBeenCalledWith(expect.anything(), "template.html");
  });
});

describe("Shared App templates", () => {
  it("creates a fresh private draft from the published source without copying other metadata", async () => {
    const user = userEvent.setup();
    const source = { title: "Team deck", media_type: "text/html", content: createDeck("Demo") };
    const read = vi
      .spyOn(apiClient, "get")
      .mockResolvedValue({ ...source, public_url: "redacted" });
    const create = vi
      .spyOn(apiClient, "post")
      .mockResolvedValue({ id: "99adbf88-c7b2-4c48-8656-7259bc579921" });
    mount(
      <DropdownMenu>
        <DropdownMenuTrigger>Options</DropdownMenuTrigger>
        <DropdownMenuContent>
          <UseTemplateButton artifactId="source" />
        </DropdownMenuContent>
      </DropdownMenu>,
    );
    await user.click(button("Options"));
    await user.click(screen.getByRole("menuitem", { name: "Use as template" }));
    expect(read).toHaveBeenCalledWith("/apps/source/template");
    expect(create).toHaveBeenCalledWith("/apps/drafts", source, expect.anything());
    await waitFor(() =>
      expect(state.push).toHaveBeenCalledWith("/apps/99adbf88-c7b2-4c48-8656-7259bc579921"),
    );
  });
  it("disables copying without create access, handles revoked access on mobile", async () => {
    state.phone = true;
    state.canEdit = false;
    const { unmount } = mount(<UseTemplateButton artifactId="source" />);
    expect(screen.queryByText("Use as template")).toBeNull();
    unmount();
    state.canEdit = true;
    vi.spyOn(apiClient, "get").mockRejectedValue(new Error("Revoked"));
    const write = vi.spyOn(apiClient, "post");
    mount(<UseTemplateButton artifactId="source" />);
    fireEvent.click(button("Use as template"));
    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith("Could not create a private copy."),
    );
    expect(write).not.toHaveBeenCalled();
  });
});

it("makes new text legible, separates boxes and saves the type controls", () => {
  const page = makeSlide("", "#302951");
  const { current } = edit({ slides: [page] });
  fireEvent.click(button("Text"));
  const text = screen.getByRole("textbox", { name: "Text" });
  fireEvent.change(text, { target: { value: "Report" } });
  fireEvent.change(screen.getByLabelText("Font"), { target: { value: "Georgia" } });
  const size = screen.getByLabelText("Font size");
  fireEvent.change(size, { target: { value: "4" } });
  expect(size).toHaveValue(4);
  fireEvent.change(size, { target: { value: "48" } });
  fireEvent.blur(size);
  fireEvent.click(button("Italic"));
  fireEvent.click(button("Underline"));
  fireEvent.click(button("Center"));
  expect(current().slides[0]?.items[0]).toMatchObject({
    font: "Georgia",
    size: 48,
    italic: true,
    underline: true,
    align: "center",
    color: "#FFFFFF",
  });
  fireEvent.click(button("Text"));
  expect(current().slides[0]?.items[1]?.y).toBeGreaterThanOrEqual(164);
  fireEvent.click(button("Select layer Report"));
  expect(button("Center")).toHaveAttribute("aria-pressed", "true");
  expect(textColor("#777777")).toBe("#000000");
  const crowded = makeSlide("Title");
  const second = makeSlide("Another title");
  crowded.items.push(...second.items.map((item) => ({ ...item, y: 0, h: 90 })));
  expect(textPosition(crowded).y).toBe(414);
  crowded.items.pop();
  crowded.items = crowded.items.map((item) => ({ ...item, y: 0, h: 540 }));
  expect(textPosition(crowded)).toMatchObject({ x: 96, y: 96 });
});

it("switches the same chart between supported plots and keeps signed values", () => {
  const { current } = edit("");
  fireEvent.click(button("Chart"));
  fireEvent.change(screen.getAllByLabelText("Value")[0]!, { target: { value: "-13" } });
  for (const kind of ["Bar", "Line", "Area", "Column"]) {
    fireEvent.click(button(kind));
    expect(current().slides[0]?.items[0]).toMatchObject({
      plot: kind.toLowerCase(),
      points: [{ value: -13 }, { value: 44 }, { value: 30 }],
    });
    if (kind === "Area") expect(document.querySelector("polygon")).toBeInTheDocument();
    if (kind === "Line") expect(document.querySelector("polyline")).toBeInTheDocument();
  }
  fireEvent.change(screen.getByLabelText("Color"), { target: { value: "#123456" } });
  expect(current().slides[0]?.items[0]).toMatchObject({ color: "#123456" });
  fireEvent.click(button("Shape"));
  const shape = screen.getByRole("combobox", { name: "Shape" });
  for (const kind of ["ellipse", "line", "arrow", "rectangle"]) {
    fireEvent.change(shape, { target: { value: kind } });
    expect(current().slides[0]?.items[1]).toMatchObject({
      shape: kind,
      ...(kind === "line" ? { h: 4 } : {}),
    });
  }
});

it("previews the active slide, navigates without a write and keeps the slide on return", () => {
  const source = serializeDeck({ slides: [makeSlide("First"), makeSlide("Second")] });
  const change = vi.fn();
  const view = (previewing: boolean) => (
    <SlideEditor previewing={previewing} value={source} onChange={change} />
  );
  const { rerender } = mount(view(false));
  fireEvent.click(button("Slide 2"));
  rerender(view(true));
  expect(screen.getByText("Second")).toBeVisible();
  expect(screen.queryByText("First")).toBeNull();
  fireEvent.click(button("Previous slide"));
  expect(screen.getByText("First")).toBeVisible();
  fireEvent.click(button("Next slide"));
  rerender(view(false));
  expect(button("Second")).toBeVisible();
  expect(change).not.toHaveBeenCalled();
});

it("propagates parser errors other than invalid JSON", () => {
  const deck = createDeck("Report");
  const failure = new RangeError("Parser exhausted");
  const parse = vi.spyOn(JSON, "parse").mockImplementationOnce(() => {
    throw failure;
  });
  try {
    expect(() => parseDeck(deck)).toThrow(failure);
  } finally {
    parse.mockRestore();
  }
});

it("renders styled objects in the standalone player and disowns a modified shell", () => {
  const page = makeSlide("Styled");
  const first = page.items[0];
  if (first?.kind !== "text") throw Error("Missing title");
  Object.assign(first, { italic: true, underline: true, font: "Georgia", align: "center" });
  for (const plot of ["bar", "area", "line", "column"] as const) {
    page.items.push({
      id: plot,
      kind: "chart",
      x: 4,
      y: 5,
      w: 200,
      h: 100,
      color: "#445566",
      plot,
      points: [
        { label: "A", value: -1 },
        { label: "B", value: 2 },
      ],
    });
  }
  page.items.push({
    id: "point",
    kind: "shape",
    shape: "ellipse",
    x: 5,
    y: 5,
    w: 8,
    h: 8,
    color: "#123456",
  });
  const source = serializeDeck({ slides: [page] });
  expect(parseDeck(source)?.slides[0]).toEqual(page);
  expect(parseDeck(source.replace("ellipse", "invalid"))).toBeNull();
  const doc = new DOMParser().parseFromString(source, "text/html");
  const script = doc.querySelector("script:not([id])")?.textContent;
  if (!script) throw Error("Missing player");
  new Function("document", "addEventListener", "scrollY", script)(doc, vi.fn(), 0);
  expect(doc.querySelector<HTMLElement>(".object")?.style.fontFamily).toContain("Georgia");
  expect(doc.querySelectorAll("polyline")).toHaveLength(2);
  expect(doc.querySelectorAll("polygon")).toHaveLength(1);
  expect(doc.querySelectorAll(".bar i")).toHaveLength(4);
  expect(doc.querySelector<HTMLElement>(".object:last-child")?.style.borderRadius).toBe("50%");
});
