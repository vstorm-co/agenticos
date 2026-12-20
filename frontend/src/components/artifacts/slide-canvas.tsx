"use client";

import { FilePreview } from "./app-file";
import { useTranslations } from "next-intl";
import { useRef, useState, type CSSProperties, type PointerEvent } from "react";

import { cn } from "@/lib/utils";
import {
  HEIGHT,
  WIDTH,
  type SlideItem,
  type SlidePage,
  type SlidePoint,
} from "@/types/artifact-slides";

type Geometry = Pick<SlideItem, "x" | "y" | "w" | "h">;

function rectangle(item: Geometry): CSSProperties {
  return {
    left: `${(item.x * 100) / WIDTH}%`,
    top: `${(item.y * 100) / HEIGHT}%`,
    width: `${(item.w * 100) / WIDTH}%`,
    height: `${(item.h * 100) / HEIGHT}%`,
  };
}

function typeStyle(item: Extract<SlideItem, { kind: "text" }>): CSSProperties {
  return {
    color: item.color,
    fontSize: `${(item.size * 100) / WIDTH}cqw`,
    lineHeight: 1.13,
    fontFamily: "Arial,sans-serif",
    fontWeight: item.bold ? 700 : 400,
  };
}

function Plot({ points, color }: { points: SlidePoint[]; color: string }) {
  const values = points.map((point) => (typeof point.value === "number" ? point.value : 0));
  const max = Math.max(...values, 0),
    min = Math.min(...values, 0),
    span = max - min || 1;
  return (
    <span
      className="flex h-full gap-[1%] text-center text-[1.65cqw] leading-[1.2]"
      style={{ color }}
    >
      {points.map((point, index) => {
        const value = typeof point.value === "number" ? point.value : 0;
        return (
          <span key={index} className="grid min-w-0 flex-1 grid-rows-[auto_1fr_auto] gap-[.45cqw]">
            <span className="truncate">{typeof point.value === "number" ? point.value : "–"}</span>
            <span className="relative min-h-0">
              <span
                className="absolute inset-x-[12%] rounded-[.3cqw]"
                style={{
                  height: `${(Math.abs(value) * 100) / span}%`,
                  bottom: `${((Math.min(value, 0) - min) * 100) / span}%`,
                  backgroundColor: color,
                }}
              />
            </span>
            <span className="truncate">{point.label}</span>
          </span>
        );
      })}
    </span>
  );
}

function Content({ item }: { item: SlideItem }) {
  if (item.kind === "file") return <FilePreview compact file={item.file} />;
  if (item.kind === "text")
    return (
      <span className="block [overflow-wrap:anywhere] whitespace-pre-wrap" style={typeStyle(item)}>
        {item.text}
      </span>
    );
  if (item.kind === "chart") return <Plot points={item.points} color={item.color} />;
  // The slide editor accepts embedded PNG/JPEG data only. There is no remote URL to optimize.
  // eslint-disable-next-line @next/next/no-img-element
  return <img draggable={false} src={item.src} alt={item.alt} className="block h-full w-full" />;
}

export function Thumbnail({ page }: { page: SlidePage }) {
  return (
    <span
      aria-hidden
      className="[container-type:inline-size] relative block aspect-video overflow-hidden rounded-md"
      style={{ backgroundColor: page.background }}
    >
      {page.items.map((item) => (
        <span key={item.id} className="absolute overflow-hidden text-left" style={rectangle(item)}>
          <Content item={item} />
        </span>
      ))}
    </span>
  );
}

interface Gesture {
  x: number;
  y: number;
  scale: number;
  resize: boolean;
  box: Geometry;
  pointer: number;
}

function clamp(value: number, low: number, high: number): number {
  return Math.max(low, Math.min(high, value));
}

export function transformBox(box: Geometry, dx: number, dy: number, resize: boolean): Geometry {
  const { x, y, w, h } = box;
  if (resize) return { x, y, w: clamp(w + dx, 1, WIDTH - x), h: clamp(h + dy, 1, HEIGHT - y) };
  return { x: clamp(x + dx, 0, WIDTH - w), y: clamp(y + dy, 0, HEIGHT - h), w, h };
}

export function CanvasItem({
  item,
  preview,
  selected,
  onSelect,
  onChange,
  onSelectText,
}: {
  item: SlideItem;
  preview: SlideItem;
  selected: boolean;
  onSelect: () => void;
  onChange: (item: SlideItem) => void;
  onSelectText?: (text: string) => void;
}) {
  const t = useTranslations("appSlides");
  const gesture = useRef<Gesture | null>(null);
  const [pending, setPending] = useState<Geometry | null>(null);
  const [editing, setEditing] = useState(false);
  const position = rectangle(pending ?? item);
  const label =
    item.kind === "text"
      ? item.text
      : item.kind === "image"
        ? item.alt
        : item.kind === "file"
          ? item.file.name
          : item.points.map((point) => point.label).join(", ");
  function start(event: PointerEvent<HTMLButtonElement>, resize: boolean) {
    if (event.button !== 0 || gesture.current) return;
    const target = event.currentTarget;
    const width = target.parentElement?.getBoundingClientRect().width;
    onSelect();
    if (!width) return;
    target.setPointerCapture(event.pointerId);
    gesture.current = {
      pointer: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      scale: WIDTH / width,
      resize,
      box: item,
    };
  }
  function delta(event: PointerEvent<HTMLButtonElement>, g: Gesture) {
    return transformBox(
      g.box,
      Math.round((event.clientX - g.x) * g.scale),
      Math.round((event.clientY - g.y) * g.scale),
      g.resize,
    );
  }
  function finishGesture(event: PointerEvent<HTMLButtonElement>): Gesture | null {
    const active = gesture.current;
    if (!active || active.pointer !== event.pointerId) return null;
    gesture.current = null;
    setPending(null);
    return active;
  }
  const drag = {
    onPointerMove: (event: PointerEvent<HTMLButtonElement>) => {
      const g = gesture.current;
      if (g?.pointer === event.pointerId) setPending(delta(event, g));
    },
    onPointerUp: (event: PointerEvent<HTMLButtonElement>) => {
      const g = finishGesture(event);
      if (!g) return;
      if (g.box.x !== item.x || g.box.y !== item.y || g.box.w !== item.w || g.box.h !== item.h)
        return;
      const box = delta(event, g);
      if (box.x !== item.x || box.y !== item.y || box.w !== item.w || box.h !== item.h)
        onChange({ ...item, ...box });
    },
    onLostPointerCapture: finishGesture,
    onPointerCancel: finishGesture,
  };
  if (selected && editing && item.kind === "text")
    return (
      <textarea
        aria-label={t("inline")}
        className="absolute resize-none border-0 bg-transparent p-0 text-left ring-2 ring-blue-500 outline-none"
        style={{ ...position, ...typeStyle(item) }}
        value={item.text}
        maxLength={8192}
        ref={focusInline}
        onChange={(event) => onChange({ ...item, text: event.currentTarget.value })}
        onBlur={() => setEditing(false)}
        onKeyDown={(event) => {
          if (event.key === "Escape") setEditing(false);
        }}
        onSelect={(event) => {
          const el = event.currentTarget;
          onSelectText?.(el.value.slice(el.selectionStart, el.selectionEnd) || el.value);
        }}
      />
    );
  return (
    <>
      <button
        type="button"
        aria-pressed={selected}
        aria-label={label || t(item.kind === "file" ? "files" : item.kind)}
        key={item.id}
        className={cn(
          "absolute block touch-none overflow-hidden text-left select-none hover:ring-1 hover:ring-blue-400 focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:outline-none",
          selected ? "ring-2 ring-blue-500" : "",
          pending ? "cursor-grabbing" : "cursor-grab",
        )}
        style={position}
        onClick={onSelect}
        onPointerDown={(event) => start(event, false)}
        {...drag}
        onDoubleClick={() => setEditing(true)}
        onKeyDown={(event) => {
          const step = event.shiftKey ? 10 : 1;
          const dx = event.key === "ArrowLeft" ? -step : event.key === "ArrowRight" ? step : 0;
          const dy = event.key === "ArrowUp" ? -step : event.key === "ArrowDown" ? step : 0;
          if (dx || dy) {
            event.preventDefault();
            onSelect();
            onChange({ ...item, ...transformBox(item, dx, dy, event.altKey) });
          }
          if (event.key === "Enter" && item.kind === "text") {
            event.preventDefault();
            onSelect();
            setEditing(true);
          }
        }}
      >
        <span className="pointer-events-none absolute inset-0">
          <Content item={preview} />
        </span>
      </button>
      {selected && (
        <button
          type="button"
          aria-label={t("resize")}
          className="absolute z-10 grid size-6 -translate-1/2 cursor-nwse-resize touch-none place-items-center rounded"
          style={{
            left: `${(((pending?.x ?? item.x) + (pending?.w ?? item.w)) * 100) / WIDTH}%`,
            top: `${(((pending?.y ?? item.y) + (pending?.h ?? item.h)) * 100) / HEIGHT}%`,
          }}
          {...drag}
          onPointerDown={(event) => start(event, true)}
          onKeyDown={(event) => {
            const dx = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
            const dy = event.key === "ArrowUp" ? -1 : event.key === "ArrowDown" ? 1 : 0;
            if (dx || dy) {
              event.preventDefault();
              onChange({ ...item, ...transformBox(item, dx, dy, true) });
            }
          }}
        >
          <span className="size-3 rounded-sm border-2 border-blue-500 bg-white" />
        </button>
      )}
    </>
  );
}

function focusInline(field: HTMLTextAreaElement | null) {
  if (field) {
    field.focus();
    field.select();
  }
}
