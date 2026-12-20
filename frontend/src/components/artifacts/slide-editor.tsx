"use client";

import { InsertFile } from "./app-file";
import { useMutation } from "@tanstack/react-query";
import {
  ChartColumn,
  ImagePlus,
  Plus,
  Type,
  Shapes,
  ChevronLeft,
  ChevronRight,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { z } from "zod";

import { Button, IconButton } from "@/components/ui";
import { clientId } from "@/lib/ids";
import {
  MAX_IMAGE_BYTES,
  MAX_ITEMS,
  MAX_PAGES,
  type SlideDeck,
  type SlideItem,
  type SlidePage,
} from "@/types/artifact-slides";

import { CanvasItem, Thumbnail } from "./slide-canvas";
import {
  makeSlide,
  parseDeck,
  reorder,
  resolveSlides,
  serializeDeck,
  textColor,
  textPosition,
} from "./slide-format";
import { ColorPicker, SlideInspector } from "./slide-inspector";
import { SlideList } from "./slide-list";
import { SlideTransfer } from "./slide-transfer";

interface SlideEditorProps {
  previewing?: boolean;
  value: string;
  onChange: (value: string) => void;
  onSelectText?: (text: string) => void;
  resolveText?: (text: string) => string;
}

async function makePicture(file: File): Promise<SlideItem> {
  if (!["image/jpeg", "image/png"].includes(file.type) || file.size > MAX_IMAGE_BYTES)
    throw new RangeError();
  const src = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () =>
      typeof reader.result === "string" ? resolve(reader.result) : reject(new TypeError());
    reader.onerror = () => reject(reader.error);
    reader.readAsDataURL(file);
  });
  const picture = new Image();
  picture.src = src;
  await picture.decode();
  if (picture.naturalWidth * picture.naturalHeight > 16_000_000) throw new RangeError();
  const scale = Math.min(520 / picture.naturalWidth, 336 / picture.naturalHeight);
  const w = Math.max(1, Math.round(picture.naturalWidth * scale)),
    h = Math.max(1, Math.round(picture.naturalHeight * scale));
  return {
    kind: "image",
    src,
    alt: file.name.slice(0, 256),
    id: clientId(),
    x: Math.floor((960 - w) / 2),
    y: Math.floor((540 - h) / 2),
    w,
    h,
  };
}

function DeckEditor({
  deck,
  onChange,
  onSelectText,
  resolveText,
  previewing,
}: Omit<SlideEditorProps, "value"> & { deck: SlideDeck }) {
  const t = useTranslations("appSlides");
  const [active, setActive] = useState("");
  const [selected, setSelected] = useState("");
  const input = useRef<HTMLInputElement>(null);
  const preview = useMemo(
    () => (resolveText ? resolveSlides(deck, resolveText) : deck),
    [deck, resolveText],
  );
  const page = deck.slides.find((slide) => slide.id === active) ?? deck.slides[0];
  const picture = useMutation({
    mutationFn: async ({ file, pageId }: { file: File; pageId: string }) => ({
      item: await makePicture(file),
      pageId,
    }),
    onSuccess: ({ item, pageId }) => {
      if (page?.id === pageId) add(page, item);
      else toast.error(t("imageFailed"));
    },
    onError: () => toast.error(t("imageFailed")),
  });
  if (!page) return null;
  const shown = preview.slides.find((slide) => slide.id === page.id) ?? page;
  const choice = page.items.find((item) => item.id === selected);
  const index = deck.slides.indexOf(page);
  const full = page.items.length >= MAX_ITEMS;
  function update(next: SlideDeck): boolean {
    try {
      const source = serializeDeck(next);
      if (new TextEncoder().encode(source).length > 5 * 1024 * 1024) {
        toast.error(t("tooLarge"));
        return false;
      }
      onChange(source);
      return true;
    } catch (error) {
      if (!(error instanceof z.ZodError)) throw error;
      toast.error(t("invalid"));
      return false;
    }
  }
  function replace(next: SlidePage) {
    return update({ slides: deck.slides.map((old) => (old.id === next.id ? next : old)) });
  }
  function select(item?: SlideItem) {
    setSelected(item?.id ?? "");
    onSelectText?.(
      item?.kind === "text"
        ? item.text
        : item?.kind === "image"
          ? item.alt
          : item?.kind === "file"
            ? item.file.name
            : item?.kind === "chart"
              ? (item.points[0]?.label ?? "")
              : "",
    );
  }
  function open(next: SlidePage) {
    setActive(next.id);
    select();
  }
  function insert(next: SlidePage) {
    const slides = deck.slides.slice();
    slides.splice(index + 1, 0, next);
    if (update({ slides })) open(next);
  }
  function add(target: SlidePage, item: SlideItem) {
    if (replace({ ...target, items: [...target.items, item] })) select(item);
  }
  const edit = (changed: SlideItem) =>
    replace({ ...page, items: page.items.map((old) => (old.id === changed.id ? changed : old)) });
  if (previewing) {
    const previous = deck.slides[index - 1],
      next = deck.slides[index + 1];
    return (
      <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-3 p-3">
        <div className="w-full max-w-[calc((100dvh-10rem)*16/9)]">
          <Thumbnail page={shown} playback />
        </div>
        {deck.slides.length > 1 && (
          <div className="bg-muted/70 inline-flex items-center gap-2 rounded-full p-1 text-xs tabular-nums">
            <IconButton
              aria-label={t("previousSlide")}
              disabled={!previous}
              onClick={() => previous && open(previous)}
            >
              <ChevronLeft />
            </IconButton>
            <span>
              {index + 1} / {deck.slides.length}
            </span>
            <IconButton
              aria-label={t("nextSlide")}
              disabled={!next}
              onClick={() => next && open(next)}
            >
              <ChevronRight />
            </IconButton>
          </div>
        )}
      </div>
    );
  }
  return (
    <div className="@container min-h-0 min-w-0 flex-1 overflow-y-auto">
      <div className="bg-background sticky top-0 z-20 flex flex-wrap items-center gap-1 border-b p-2 sm:px-4">
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={deck.slides.length >= MAX_PAGES}
          onClick={() => insert(makeSlide("", page.background))}
        >
          <Plus />
          {t("new")}
        </Button>
        <Button
          size="sm"
          variant="ghost"
          type="button"
          aria-label={t("text")}
          disabled={full}
          onClick={() =>
            add(page, {
              id: clientId(),
              kind: "text",
              ...textPosition(page),
              size: 36,
              bold: true,
              color: textColor(page.background),
              text: t("text"),
            })
          }
        >
          <Type />
          <span className="hidden @3xl:inline">{t("text")}</span>
        </Button>
        <InsertFile
          key={page.id}
          disabled={full}
          onInsert={(file) =>
            add(page, { id: clientId(), kind: "file", file, x: 180, y: 80, w: 600, h: 380 })
          }
        />
        <IconButton
          type="button"
          aria-label={t("image")}
          disabled={full}
          loading={picture.isPending}
          onClick={() => input.current?.click()}
        >
          <ImagePlus />
        </IconButton>
        <input
          ref={input}
          hidden
          type="file"
          aria-label={t("image")}
          accept="image/png,image/jpeg"
          onChange={(event) => {
            const file = event.target.files?.[0];
            event.target.value = "";
            if (file) picture.mutate({ file, pageId: page.id });
          }}
        />
        <Button
          size="sm"
          variant="ghost"
          type="button"
          aria-label={t("chart")}
          disabled={full}
          onClick={() =>
            add(page, {
              id: clientId(),
              kind: "chart",
              x: 72,
              y: 198,
              w: 550,
              h: 260,
              color: textColor(page.background) === "#FFFFFF" ? "#B9B2FF" : "#6155CF",
              points: [
                { label: "A", value: 20 },
                { label: "B", value: 44 },
                { label: "C", value: 30 },
              ],
            })
          }
        >
          <ChartColumn />
          <span className="hidden @3xl:inline">{t("chart")}</span>
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          aria-label={t("shape")}
          disabled={full}
          onClick={() =>
            add(page, {
              id: clientId(),
              kind: "shape",
              shape: "rectangle",
              color: "#897BEE",
              x: 360,
              y: 195,
              w: 240,
              h: 150,
            })
          }
        >
          <Shapes />
          <span className="hidden @3xl:inline">{t("shape")}</span>
        </Button>
        <div className="ms-auto flex items-center gap-2">
          <ColorPicker
            label={t("background")}
            color={page.background}
            onChange={(background) => replace({ ...page, background })}
          />
          <SlideTransfer
            deck={deck}
            preview={preview}
            onImport={(incoming) => {
              const first = incoming.slides[0];
              if (first && update(incoming)) open(first);
            }}
          />
        </div>
      </div>
      <div className="flex min-w-0 flex-col gap-3 p-3 sm:flex-row sm:items-start sm:p-4">
        <SlideList
          pages={preview.slides}
          active={page}
          onSelect={open}
          onOrder={(from, to) => {
            const slides = reorder(deck.slides, from, to);
            const moved = slides.find((slide) => slide.id === from);
            if (moved && slides !== deck.slides && update({ slides })) open(moved);
          }}
          onDuplicate={() =>
            insert({
              ...page,
              id: clientId(),
              items: page.items.map((item) => ({ ...item, id: clientId() })),
            })
          }
          onDelete={() => {
            const slides = deck.slides.filter((slide) => slide.id !== page.id);
            const next = slides[index] ?? slides[index - 1];
            if (next && update({ slides })) open(next);
          }}
        />
        <div className="grid min-w-0 flex-1 gap-4 @4xl:grid-cols-[minmax(0,1fr)_18rem] @4xl:items-start">
          <div className="bg-muted/50 mx-auto w-full max-w-[calc((100dvh-11rem)*16/9)] rounded-xl p-2 sm:p-3">
            <div
              className="[container-type:inline-size] relative aspect-video overflow-hidden rounded-sm shadow-sm"
              style={{ backgroundColor: page.background }}
              onPointerDown={(event) => {
                if (event.target === event.currentTarget) select();
              }}
            >
              {page.items.map((item, n) => (
                <CanvasItem
                  key={item.id}
                  item={item}
                  preview={shown.items[n] ?? item}
                  selected={choice === item}
                  onSelect={() => select(item)}
                  onChange={edit}
                  onSelectText={onSelectText}
                />
              ))}
            </div>
          </div>
          <aside className="bg-muted/25 space-y-3 rounded-xl border p-3 @4xl:max-h-[calc(100dvh-10rem)] @4xl:overflow-y-auto">
            {choice ? (
              <SlideInspector
                key={choice.id}
                item={choice}
                onChange={edit}
                onSelectText={onSelectText}
                onDelete={() => {
                  replace({ ...page, items: page.items.filter((item) => item !== choice) });
                  select();
                }}
                onFront={() =>
                  replace({
                    ...page,
                    items: [...page.items.filter((item) => item !== choice), choice],
                  })
                }
              />
            ) : (
              <p className="text-muted-foreground text-xs leading-relaxed">
                {page.items.length ? t("hint") : t("empty")}
              </p>
            )}
            {page.items.length > 0 && (
              <div className="space-y-0.5 border-t pt-3">
                <h3 className="text-muted-foreground mb-2 px-2 text-xs font-medium">
                  {t("layers")}
                </h3>
                {page.items.toReversed().map((item) => {
                  const Icon =
                    item.kind === "text"
                      ? Type
                      : item.kind === "chart"
                        ? ChartColumn
                        : item.kind === "shape"
                          ? Shapes
                          : ImagePlus;
                  const name =
                    item.kind === "text"
                      ? item.text
                      : item.kind === "image"
                        ? item.alt
                        : item.kind === "file"
                          ? item.file.name
                          : item.kind === "shape"
                            ? t(item.shape)
                            : t("chart");
                  return (
                    <button
                      key={item.id}
                      type="button"
                      aria-pressed={choice === item}
                      aria-label={t("layer", { name })}
                      className="hover:bg-muted aria-pressed:bg-muted flex w-full items-center gap-2 rounded-lg px-2 py-2 text-start text-xs"
                      onClick={() => select(item)}
                    >
                      <Icon className="text-muted-foreground size-3.5 shrink-0" />
                      <span className="truncate">{name}</span>
                    </button>
                  );
                })}
              </div>
            )}
          </aside>
        </div>
      </div>
    </div>
  );
}

export function SlideEditor({
  value,
  parsed,
  ...props
}: SlideEditorProps & { parsed?: SlideDeck }) {
  const t = useTranslations("appSlides");
  const deck = useMemo(() => parsed ?? parseDeck(value), [value, parsed]);
  return deck ? <DeckEditor deck={deck} {...props} /> : <p role="alert">{t("invalid")}</p>;
}
