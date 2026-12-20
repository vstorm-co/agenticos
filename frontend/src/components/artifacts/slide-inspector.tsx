"use client";

import { FileControls, FilePreview } from "./app-file";
import { ArrowUpToLine, Bold, Plus, Trash2, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { useState } from "react";

import { Button, IconButton, Input, Textarea } from "@/components/ui";
import {
  MAX_POINTS,
  WIDTH,
  HEIGHT,
  parseValue,
  type SlideItem,
  type SlidePoint,
} from "@/types/artifact-slides";

export function ColorPicker({
  label,
  color,
  onChange,
}: {
  label: string;
  color: string;
  onChange: (color: string) => void;
}) {
  return (
    <label
      title={label}
      className="border-border inline-flex h-8 cursor-pointer items-center gap-2 rounded-xl border px-2 text-xs"
    >
      <input
        type="color"
        aria-label={label}
        className="size-5 cursor-pointer border-0 p-0"
        value={color}
        onChange={(event) => onChange(event.currentTarget.value)}
      />
      {label}
    </label>
  );
}

function PointValue({
  point,
  onChange,
}: {
  point: SlidePoint;
  onChange: (point: SlidePoint) => void;
}) {
  const t = useTranslations("appSlides");
  const [raw, setRaw] = useState<string | null>(null);
  const invalid = raw !== null && parseValue(raw) === null;
  return (
    <Input
      aria-label={t("value")}
      aria-invalid={invalid}
      value={raw ?? point.value}
      className="h-8 min-w-0 flex-1 font-mono text-xs"
      onChange={(event) => {
        const input = event.currentTarget.value;
        setRaw(input);
        const result = parseValue(input);
        if (result !== null) onChange({ ...point, value: result });
      }}
      onBlur={() => setRaw(null)}
      onKeyDown={(event) => {
        if (event.key === "Enter") event.currentTarget.blur();
      }}
    />
  );
}

function ChartData({
  item,
  onChange,
  onSelectText,
}: {
  item: Extract<SlideItem, { kind: "chart" }>;
  onChange: (item: SlideItem) => void;
  onSelectText?: (text: string) => void;
}) {
  const t = useTranslations("appSlides");
  const set = (index: number, point: SlidePoint) =>
    onChange({
      ...item,
      points: item.points.map((existing, i) => (i === index ? point : existing)),
    });
  return (
    <div className="grid w-full gap-1.5 sm:grid-cols-2 xl:grid-cols-3">
      {item.points.map((point, index) => (
        <div key={index} className="flex min-w-0 items-center gap-1">
          <Input
            aria-label={t("label")}
            value={point.label}
            maxLength={128}
            className="h-8 min-w-0 flex-1 text-xs"
            onFocus={() => onSelectText?.(point.label)}
            onChange={(event) => set(index, { ...point, label: event.currentTarget.value || " " })}
          />
          <PointValue point={point} onChange={(updated) => set(index, updated)} />
          <IconButton
            type="button"
            aria-label={t("removePoint")}
            disabled={item.points.length === 1}
            onClick={() => onChange({ ...item, points: item.points.filter((_, i) => i !== index) })}
          >
            <X />
          </IconButton>
        </div>
      ))}
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={item.points.length >= MAX_POINTS}
        onClick={() =>
          onChange({
            ...item,
            points: [...item.points, { label: String(item.points.length + 1), value: 10 }],
          })
        }
      >
        <Plus />
        {t("addPoint")}
      </Button>
    </div>
  );
}

function SizeInput({
  label,
  value,
  min = 1,
  max,
  onChange,
}: {
  label: string;
  value: number;
  min?: number;
  max: number;
  onChange: (value: number) => void;
}) {
  return (
    <label className="text-muted-foreground flex items-center gap-2 text-xs">
      {label}
      <Input
        type="number"
        aria-label={label}
        className="text-foreground h-8 w-18 px-2 text-xs"
        min={min}
        max={max}
        step={1}
        value={value}
        onChange={(event) => {
          if (
            event.currentTarget.validity.valid &&
            Number.isInteger(event.currentTarget.valueAsNumber)
          )
            onChange(event.currentTarget.valueAsNumber);
        }}
      />
    </label>
  );
}

export function SlideInspector({
  item,
  onChange,
  onDelete,
  onFront,
  onSelectText,
}: {
  item: SlideItem;
  onChange: (item: SlideItem) => void;
  onDelete: () => void;
  onFront: () => void;
  onSelectText?: (text: string) => void;
}) {
  const t = useTranslations("appSlides");
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        {item.kind !== "image" && item.kind !== "file" && (
          <ColorPicker
            label={t("color")}
            color={item.color}
            onChange={(color) => onChange({ ...item, color })}
          />
        )}
        {item.kind === "text" && (
          <>
            <SizeInput
              label={t("size")}
              min={6}
              max={160}
              value={item.size}
              onChange={(size) => onChange({ ...item, size })}
            />
            <IconButton
              type="button"
              aria-label={t("bold")}
              aria-pressed={item.bold}
              variant={item.bold ? "secondary" : "ghost"}
              onClick={() => onChange({ ...item, bold: !item.bold })}
            >
              <Bold />
            </IconButton>
          </>
        )}
        <SizeInput
          label={t("width")}
          value={item.w}
          max={WIDTH - item.x}
          onChange={(w) => onChange({ ...item, w })}
        />
        <SizeInput
          label={t("height")}
          value={item.h}
          max={HEIGHT - item.y}
          onChange={(h) => onChange({ ...item, h })}
        />
        <IconButton type="button" aria-label={t("front")} className="ms-auto" onClick={onFront}>
          <ArrowUpToLine />
        </IconButton>
        <IconButton
          type="button"
          variant="destructive-ghost"
          aria-label={t("remove")}
          onClick={onDelete}
        >
          <Trash2 />
        </IconButton>
      </div>
      {item.kind === "text" && (
        <Textarea
          aria-label={t("text")}
          rows={2}
          className="min-h-16"
          value={item.text}
          maxLength={8192}
          onChange={(event) => onChange({ ...item, text: event.currentTarget.value })}
          onSelect={(event) => {
            const field = event.currentTarget;
            onSelectText?.(
              field.value.slice(field.selectionStart, field.selectionEnd) || field.value,
            );
          }}
        />
      )}
      {item.kind === "file" && (
        <>
          <FileControls file={item.file} change={(file) => onChange({ ...item, file })} />
          <FilePreview file={item.file} />
        </>
      )}
      {item.kind === "image" && (
        <Input
          aria-label={t("alt")}
          placeholder={t("alt")}
          value={item.alt}
          maxLength={256}
          onChange={(event) => onChange({ ...item, alt: event.currentTarget.value })}
        />
      )}
      {item.kind === "chart" && (
        <ChartData item={item} onChange={onChange} onSelectText={onSelectText} />
      )}
    </div>
  );
}
