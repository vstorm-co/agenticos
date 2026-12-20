import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactElement } from "react";
import { toast } from "sonner";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui";
import { apiClient } from "@/lib/api-client";
import { saveBlob } from "@/lib/file-access";
import { parseValue, type SlideDeck, type SlideItem } from "@/types/artifact-slides";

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
  return render(<QueryClientProvider client={client}>{element}</QueryClientProvider>);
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
function edit(title = "Quarterly review") {
  const onSelect = vi.fn();
  const initial = createDeck(title);
  let latest = initial;
  function Editor() {
    const [value, setValue] = useState(initial);
    return (
      <SlideEditor
        value={value}
        onChange={(v) => {
          latest = v;
          setValue(v);
        }}
        onSelectText={onSelect}
        resolveText={(text) => text.replaceAll("{{table:test}}", "42")}
      />
    );
  }
  mount(<Editor />);
  function current(): SlideDeck {
    const result = parseDeck(latest);
    if (!result) throw new Error("Missing deck");
    return result;
  }
  return { current, onSelect };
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
  it("edits in place, changes typography, exposes a selection, and moves an object using the keyboard", () => {
    const { current, onSelect } = edit();
    const title = button("Quarterly review");
    fireEvent.keyDown(title, { key: "ArrowRight", shiftKey: true });
    expect(current().slides[0]?.items[0]).toMatchObject({ x: 82 });
    fireEvent.click(button("Bold"));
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
  it("edits labels and chart values without losing incomplete numeric input", () => {
    const { current } = edit("");
    fireEvent.click(button("Chart"));
    const label = screen.getAllByLabelText("Label").at(0);
    const field = screen.getAllByLabelText("Value").at(0);
    if (!field || !label) throw new Error("Missing chart data");
    fireEvent.focus(label);
    fireEvent.change(label, { target: { value: "Jan" } });
    fireEvent.change(field, { target: { value: "-" } });
    expect(field).toHaveAttribute("aria-invalid", "true");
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
    const bad = new File(["x"], "x.svg", { type: "image/svg+xml" });
    fireEvent.change(file, { target: { files: [bad] } });
    await waitFor(() => expect(toast.error).toHaveBeenCalled());
    expect(current().slides[0]?.items).toHaveLength(0);
    vi.stubGlobal(
      "Image",
      class {
        naturalWidth = 20;
        naturalHeight = 20;
        decode = vi.fn().mockResolvedValue(undefined);
      },
    );
    const photo = new File(["x"], "pic.png", { type: "image/png" });
    fireEvent.change(file, { target: { files: [photo] } });
    await waitFor(() =>
      expect(current().slides[0]?.items[0]).toMatchObject({ kind: "image", alt: "pic.png" }),
    );
    fireEvent.change(screen.getByLabelText("Image description"), { target: { value: "Logo" } });
    expect(current().slides[0]?.items[0]).toMatchObject({ alt: "Logo" });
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
  it("waits for confirmation before replacing slides and exports an editable presentation", async () => {
    const user = userEvent.setup();
    const deck = { slides: [makeSlide("Imported")] };
    const upload = vi.spyOn(apiClient, "upload").mockResolvedValue({ deck, skipped: 2 });
    const file = new File(["x"], "company.pptx");
    const { current } = edit();
    fireEvent.change(screen.getByLabelText("Import PPTX"), { target: { files: [file] } });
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
