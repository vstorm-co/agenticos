"use client";

import { useTranslations } from "next-intl";
import { useMemo, useState } from "react";

import { Input, Textarea } from "@/components/ui";

import { inlineFormat, inspectHtml, replaceText } from "./html-editor-source";
import { ColorPicker } from "./slide-inspector";

export function HtmlEditor({
  value,
  onChange,
  onSelectText,
}: {
  value: string;
  onChange: (next: string) => void;
  onSelectText: (text: string) => void;
}) {
  const t = useTranslations("appWorkspace");
  const slides = useTranslations("appSlides");
  const { blocks, preview } = useMemo(() => inspectHtml(value), [value]);
  const [offset, setOffset] = useState<number | null>(null);
  const [size, setSize] = useState<string | null>(null);
  const active = blocks.find((block) => block.start.startOffset === offset) ?? blocks[0];
  const format = active && inlineFormat(value, active);
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col md:flex-row">
      {active && format && (
        <aside className="border-border max-h-1/2 min-w-0 space-y-3 overflow-y-auto border-b p-3 md:max-h-none md:w-72 md:border-e md:border-b-0">
          <label className="block space-y-1 text-xs font-medium">
            {t("visual")}
            <select
              aria-label={t("visual")}
              className="border-input bg-background block h-9 w-full rounded-lg border px-2 text-sm"
              value={active.start.startOffset}
              onChange={(event) => {
                setOffset(Number(event.currentTarget.value));
                setSize(null);
              }}
            >
              {blocks.map((block, index) => (
                <option key={block.start.startOffset} value={block.start.startOffset}>
                  {`${index + 1}. <${block.tag}> ${block.text.slice(0, 64)}`}
                </option>
              ))}
            </select>
          </label>
          <label className="block space-y-1 text-xs font-medium">
            {slides("text")}
            <Textarea
              aria-label={slides("text")}
              value={active.text}
              rows={4}
              onChange={(event) => onChange(replaceText(value, active, event.currentTarget.value))}
              onSelect={(event) => {
                const {
                  selectionStart: start,
                  selectionEnd: end,
                  value: text,
                } = event.currentTarget;
                if (end > start) onSelectText(text.slice(start, Math.min(end, start + 8000)));
              }}
            />
          </label>
          <div className="flex flex-wrap items-center gap-2">
            <ColorPicker
              label={slides("color")}
              color={format.color}
              onChange={(color) => onChange(format.set("color", color))}
            />
            <label className="flex items-center gap-2 text-xs">
              {slides("size")}
              <Input
                aria-label={slides("size")}
                type="number"
                min={1}
                max={512}
                // i18n-exempt: CSS uses the pixel unit px in every locale.
                placeholder="px"
                className="h-8 w-20"
                value={size ?? format.size}
                onChange={(event) => {
                  const field = event.currentTarget;
                  setSize(field.value);
                  if (field.value && field.validity.valid)
                    onChange(format.set("font-size", `${field.valueAsNumber}px`));
                }}
                onBlur={() => setSize(null)}
              />
            </label>
          </div>
        </aside>
      )}
      <iframe
        title={t("preview")}
        sandbox=""
        referrerPolicy="no-referrer"
        className="min-h-0 min-w-0 flex-1 bg-white"
        srcDoc={preview(active)}
      />
    </div>
  );
}
