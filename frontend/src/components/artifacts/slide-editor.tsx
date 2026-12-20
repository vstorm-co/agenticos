"use client";

import { InsertFile } from "./app-file";
import { useMutation } from "@tanstack/react-query";
import { ChartColumn, ImagePlus, Plus, Type } from "lucide-react";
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

import { CanvasItem } from "./slide-canvas";
import { makeSlide, parseDeck, reorder, resolveSlides, serializeDeck } from "./slide-format";
import { ColorPicker, SlideInspector } from "./slide-inspector";
import { SlideList } from "./slide-list";
import { SlideTransfer } from "./slide-transfer";

interface SlideEditorProps {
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
            : (item?.points[0]?.label ?? ""),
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
  return (
    <div className="min-h-0 min-w-0 flex-1 space-y-3 overflow-y-auto p-3 sm:p-4">
      <div className="flex flex-wrap items-center gap-1">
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
        <IconButton
          type="button"
          aria-label={t("text")}
          disabled={full}
          onClick={() =>
            add(page, {
              id: clientId(),
              kind: "text",
              x: 72,
              y: 72,
              w: 710,
              h: 92,
              size: 36,
              bold: true,
              color: "#202638",
              text: t("text"),
            })
          }
        >
          <Type />
        </IconButton>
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
        <IconButton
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
              color: "#6155CF",
              points: [
                { label: "A", value: 20 },
                { label: "B", value: 44 },
                { label: "C", value: 30 },
              ],
            })
          }
        >
          <ChartColumn />
        </IconButton>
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
      <div className="flex min-w-0 flex-col gap-3 sm:flex-row sm:items-start">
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
        <div className="min-w-0 flex-1 space-y-4">
          <div className="bg-muted/50 rounded-xl p-3">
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
            <p className="text-muted-foreground text-center text-xs">
              {page.items.length ? t("hint") : t("empty")}
            </p>
          )}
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
