"use client";

import { clientUuid } from "@/lib/ids";
import { useTranslations } from "next-intl";
import { useMemo, useState, useLayoutEffect, useRef, useEffect } from "react";

import { Input, Textarea } from "@/components/ui";

import { EditableFile, InsertFile, useFile } from "./app-file";
import type { AppFile } from "@/types/app-file";
import { htmlFile, inlineFormat, inspectHtml, replaceText } from "./html-editor-source";
import { ColorPicker } from "./slide-inspector";

function InlineMedia({ file, offset, port }: { file: AppFile; offset: number; port: MessagePort }) {
  const { data } = useFile(file, file.mime === "application/pdf", true);
  useEffect(() => {
    if (!data) return;
    const kind = data.type.startsWith("video/")
      ? "video"
      : data.type.startsWith("audio/")
        ? "audio"
        : "img";
    port.postMessage({ offset, kind, blob: data });
  }, [data, offset, port]);
  return null;
}

export function HtmlEditor({
  value,
  onChange,
  onSelectText,
  previewing,
}: {
  previewing?: boolean;
  value: string;
  onChange: (next: string) => void;
  onSelectText: (text: string) => void;
}) {
  const t = useTranslations("appWorkspace");
  const slides = useTranslations("appSlides");
  const layout = useMemo(() => inspectHtml(value), [value]);
  const [index, setIndex] = useState(0);
  const slide = Math.max(0, Math.min(index, layout.slides.length - 1));
  const blocks = layout.blocks.filter((block) => block.slide === null || block.slide === slide);
  const [offset, setOffset] = useState<number | null>(null);
  const [size, setSize] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  // A srcdoc frame also inherits Next's per-request script policy.
  // Only the fixed bridge has this nonce. The projection strips all App scripts.
  const [nonce] = useState(
    () =>
      document.querySelector<HTMLScriptElement>("script[nonce]")?.nonce ||
      clientUuid().replaceAll("-", ""),
  );
  const [channel] = useState(() => clientUuid());
  const [port, setPort] = useState<MessagePort | null>(null);
  useLayoutEffect(() => {
    let current: MessagePort | undefined;
    function connect(e: MessageEvent<unknown>) {
      if (
        e.source !== frame.current?.contentWindow ||
        e.origin !== "null" ||
        e.data !== channel ||
        !e.ports[0]
      )
        return;
      current?.close();
      current = e.ports[0];
      current.onmessage = ({ data }: MessageEvent<unknown>) => {
        if (typeof data === "number" && Number.isSafeInteger(data)) {
          setOffset(data);
          setSize(null);
        }
      };
      setPort(current);
    }
    window.addEventListener("message", connect);
    return () => {
      window.removeEventListener("message", connect);
      current?.close();
    };
  }, [channel]);
  const active = blocks.find((block) => block.start.startOffset === offset) ?? blocks[0];
  const start = active?.start.startOffset;
  useEffect(() => {
    if (previewing) port?.postMessage({ preview: true });
    else if (start !== undefined) port?.postMessage({ offset: start });
  }, [start, port, previewing]);
  const format = active && !active.file && inlineFormat(value, active);
  function replaceFile(block: (typeof blocks)[number], file?: AppFile) {
    onChange(
      value.slice(0, block.start.startOffset) +
        (file ? htmlFile(file) : "") +
        value.slice(block.after),
    );
  }
  function insert(file: AppFile) {
    const pos = layout.insertion(active, slide);
    onChange(value.slice(0, pos) + htmlFile(file) + value.slice(pos));
    setOffset(pos);
    setSize(null);
  }
  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col md:flex-row">
      {(!previewing || layout.slides.length > 0) && (
        <aside className="border-border max-h-1/2 min-w-0 space-y-3 overflow-y-auto border-b p-3 md:max-h-none md:w-72 md:border-e md:border-b-0">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm font-semibold">
              {layout.slides.length ? slides("slides") : t("html")}
            </span>
            {!previewing && <InsertFile onInsert={insert} />}
          </div>
          {layout.slides.length > 0 && (
            <div className="flex gap-1 overflow-x-auto pb-2">
              {layout.slides.map((end, n) => (
                <button
                  type="button"
                  className="bg-muted/50 hover:bg-muted aria-pressed:bg-primary aria-pressed:text-primary-foreground min-w-9 rounded-lg px-2 py-1.5 text-sm"
                  aria-label={slides("slide", { n: n + 1 })}
                  aria-pressed={slide === n}
                  key={end}
                  onClick={() => {
                    setIndex(n);
                    setOffset(layout.blocks.find((b) => b.slide === n)?.start.startOffset ?? null);
                    setSize(null);
                  }}
                >
                  {n + 1}
                </button>
              ))}
            </div>
          )}
          {!previewing && active && (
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
          )}
          {!previewing && active?.file && (
            <EditableFile
              key={active.file.src}
              file={active.file}
              change={(file) => replaceFile(active, file)}
              remove={() => replaceFile(active)}
            />
          )}
          {!previewing && active && format && (
            <>
              <label className="block space-y-1 text-xs font-medium">
                {slides("text")}
                <Textarea
                  aria-label={slides("text")}
                  value={active.text}
                  rows={4}
                  onChange={(event) =>
                    onChange(replaceText(value, active, event.currentTarget.value))
                  }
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
            </>
          )}
        </aside>
      )}
      {port &&
        blocks.map(({ start, file }) =>
          file?.display === "embed" ? (
            <InlineMedia
              key={start.startOffset + file.src}
              port={port}
              file={file}
              offset={start.startOffset}
            />
          ) : null,
        )}
      <iframe
        title={t("preview")}
        ref={frame}
        sandbox="allow-scripts"
        referrerPolicy="no-referrer"
        className="min-h-0 min-w-0 flex-1 [background-color:Canvas]"
        srcDoc={layout.preview(slide, nonce, channel)}
      />
    </div>
  );
}
