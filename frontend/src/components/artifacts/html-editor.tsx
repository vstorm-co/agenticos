"use client";

import { useTranslations } from "next-intl";
import { useEffect, useEffectEvent, useLayoutEffect, useMemo, useRef, useState } from "react";
import { z } from "zod";

import { clientUuid } from "@/lib/ids";
import type { AppFile } from "@/types/app-file";
import type { Comment } from "./app-discussion";
import { EditableFile, InsertFile, useFile } from "./app-file";
import { CommentPin } from "./comment-thread";
import { ElementBar, ElementPanel, type AppAgent } from "./html-element-panel";
import {
  htmlFile,
  inlineFormat,
  inspectHtml,
  pageColours,
  replaceText,
  type Block,
} from "./html-editor-source";

const place = z.number().min(-1000000).max(1000000);
/** What the bridge says of the page after a press, a scroll or an edit. */
const report = z.object({
  selected: z.int().nonnegative().nullable(),
  size: z.number().min(0).max(4096),
  color: z.string().max(64),
  boxes: z.array(z.tuple([z.int().nonnegative(), place, place, place, place])).max(4096),
});
type Report = z.infer<typeof report>;

function hex(color: string): string {
  const parts = color.match(/\d+/g)?.slice(0, 3) ?? [];
  return parts.length < 3
    ? "#000000"
    : "#" + parts.map((part) => Math.min(255, Number(part)).toString(16).padStart(2, "0")).join("");
}

function InlineMedia({ file, index, port }: { file: AppFile; index: number; port: MessagePort }) {
  const { data } = useFile(file, file.mime === "application/pdf", true);
  useEffect(() => {
    if (!data) return;
    const kind = data.type.startsWith("video/")
      ? "video"
      : data.type.startsWith("audio/")
        ? "audio"
        : "img";
    port.postMessage({ index, kind, blob: data });
  }, [data, index, port]);
  return null;
}

const words = (text: string) => text.trim().replace(/\s+/gu, " ");

/**
 * The page itself, edited by pressing what should change.
 *
 * A press outlines the element and puts a few tools beside it; its text, with
 * the rest of its card, is in the panel. The frame is written once and then only
 * told what changed, so typing neither reloads the page nor scrolls it away.
 */
export function HtmlEditor({
  value,
  onChange,
  onSelectText,
  previewing = false,
  agent = null,
  onAsk,
  threads = [],
  renderThread,
}: {
  previewing?: boolean;
  value: string;
  onChange: (next: string) => void;
  onSelectText: (text: string) => void;
  agent?: AppAgent | null;
  /** Asks the agent about the text of one element; gives the thread its answer comes in. */
  onAsk?: (body: string, quote: string) => Promise<string | null>;
  /** Open comments on a part of the page, pinned where that part is. */
  threads?: readonly Comment[];
  renderThread?: (
    threadId: string,
    at: { x: number; y: number },
    close: () => void,
  ) => React.ReactNode;
}) {
  const t = useTranslations("appWorkspace");
  const slides = useTranslations("appSlides");
  const layout = useMemo(() => inspectHtml(value), [value]);
  const colours = useMemo(() => pageColours(value, 5), [value]);
  const [index, setIndex] = useState(0);
  const slide = Math.max(0, Math.min(index, layout.slides.length - 1));
  // What the frame was written from. Our own edits are sent to it instead; anything
  // else - a file, another slide, somebody else's change - writes it anew.
  const [own, setOwn] = useState(value);
  const [built, setBuilt] = useState({ source: value, slide });
  if (value !== own || slide !== built.slide) {
    setOwn(value);
    setBuilt({ source: value, slide });
  }
  const [picked, setPicked] = useState<number | null>(null);
  const [panel, setPanel] = useState<"text" | "ask" | null>(null);
  const [seen, setSeen] = useState<(Report & { height: number }) | null>(null);
  const [thread, setThread] = useState<string | null>(null);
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
        const said = report.safeParse(data);
        if (!said.success) return;
        setSeen({ ...said.data, height: frame.current?.clientHeight ?? 0 });
        setPicked(said.data.selected);
        if (said.data.selected === null) setPanel(null);
      };
      setPort(current);
    }
    window.addEventListener("message", connect);
    return () => {
      window.removeEventListener("message", connect);
      current?.close();
    };
  }, [channel]);
  const active =
    previewing || picked === null
      ? undefined
      : layout.blocks.find(
          (block) => block.index === picked && (block.slide === null || block.slide === slide),
        );
  const pins = threads.flatMap((comment) => {
    const quote = words(comment.quote);
    const [block, ...others] = layout.blocks.filter(
      (one) => !one.file && words(one.text).includes(quote),
    );
    return block && others.length === 0 ? [{ comment, index: block.index }] : [];
  });
  const watched = pins.map((pin) => pin.index).join();
  // A frame written anew knows nothing of what was chosen in the one before it.
  const restore = useEffectEvent((to: MessagePort) => to.postMessage({ select: picked }));
  useEffect(() => {
    if (!port) return;
    port.postMessage({ preview: previewing });
    if (!previewing) restore(port);
  }, [port, previewing]);
  useEffect(() => {
    port?.postMessage({ watch: watched === "" ? [] : watched.split(",").map(Number) });
  }, [port, watched]);
  const edited = active?.file ? undefined : active;
  const { text, style } = edited ?? {};
  useEffect(() => {
    if (text !== undefined) port?.postMessage({ index: picked, text, style });
  }, [port, picked, text, style]);
  function choose(next: number | null) {
    setPicked(next);
    port?.postMessage({ select: next });
  }
  function close() {
    setPanel(null);
    choose(null);
  }
  function write(next: string) {
    setOwn(next);
    onChange(next);
  }
  const format = edited && inlineFormat(value, edited);
  const boxOf = (one: number) => {
    const found = seen?.boxes.find((box) => box[0] === one);
    return found && { left: found[1], top: found[2], width: found[3], height: found[4] };
  };
  const box = active && seen?.selected === active.index ? boxOf(active.index) : undefined;
  const look = edited && box && seen ? { size: seen.size, color: hex(seen.color) } : null;
  const setSize = (size: number | null) =>
    format && write(format.set("font-size", size === null ? null : `${size}px`));
  const setColor = (color: string) => format && write(format.set("color", color));
  function replaceFile(block: Block, file?: AppFile) {
    onChange(
      value.slice(0, block.start.startOffset) +
        (file ? htmlFile(file) : "") +
        value.slice(block.after),
    );
    if (!file) close();
  }
  function insert(file: AppFile) {
    const at = layout.insertion(active, slide);
    onChange(value.slice(0, at) + htmlFile(file) + value.slice(at));
  }
  const pin = pins.find((one) => one.comment.id === thread);
  const pinned = pin && boxOf(pin.index);
  return (
    <div className="flex min-h-0 min-w-0 flex-1 gap-2">
      <div className="relative flex min-h-0 min-w-0 flex-1 overflow-hidden md:rounded-2xl">
        {port &&
          layout.blocks.map(({ index: at, file, slide: on }) =>
            file?.display === "embed" && (on === null || on === slide) ? (
              <InlineMedia key={at + file.src} port={port} file={file} index={at} />
            ) : null,
          )}
        <iframe
          title={t("preview")}
          ref={frame}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          className="min-h-0 min-w-0 flex-1 [background-color:Canvas]"
          srcDoc={useMemo(
            () => inspectHtml(built.source).preview(built.slide, nonce, channel),
            [built, nonce, channel],
          )}
        />
        {pins.map(({ comment, index: at }) => {
          const spot = boxOf(at);
          return (
            spot && (
              <CommentPin
                key={comment.id}
                comment={comment}
                open={thread === comment.id}
                style={{ left: Math.max(4, spot.left + spot.width - 16), top: spot.top - 16 }}
                onClick={() => setThread(thread === comment.id ? null : comment.id)}
              />
            )
          );
        })}
        {pin &&
          pinned &&
          renderThread?.(
            pin.comment.id,
            { x: pinned.left + pinned.width + 24, y: pinned.top - 16 },
            () => setThread(null),
          )}
        {box && look && panel === null && (
          <ElementBar
            box={box}
            height={seen?.height ?? 0}
            look={look}
            colours={colours}
            agent={active?.text.trim() ? agent : null}
            onWrite={() => setPanel("text")}
            onAsk={() => setPanel("ask")}
            onSize={setSize}
            onColor={setColor}
            onClose={close}
          />
        )}
        {(!previewing || layout.slides.length > 0) && (
          <div className="bg-popover absolute bottom-3 left-1/2 flex max-w-[calc(100%-1.5rem)] -translate-x-1/2 items-center gap-1 overflow-x-auto rounded-2xl border p-1 shadow-lg empty:hidden">
            {!previewing && <InsertFile onInsert={insert} />}
            {layout.slides.map((end, n) => (
              <button
                type="button"
                className="hover:bg-muted aria-pressed:bg-foreground aria-pressed:text-background focus-visible:ring-ring min-w-8 shrink-0 rounded-xl px-2 py-1.5 text-sm tabular-nums outline-none focus-visible:ring-2"
                aria-label={slides("slide", { n: n + 1 })}
                aria-pressed={slide === n}
                key={end}
                onClick={() => {
                  setIndex(n);
                  close();
                }}
              >
                {n + 1}
              </button>
            ))}
          </div>
        )}
      </div>
      {active && (panel !== null || active.file) && (
        <ElementPanel
          block={active}
          together={active.file ? [active] : layout.group(active).filter((one) => !one.file)}
          look={look}
          colours={colours}
          agent={active.text.trim() ? agent : null}
          asking={panel === "ask"}
          onPick={(block) => choose(block.index)}
          onWrite={(block, next) => write(replaceText(value, block, next))}
          onSelectText={onSelectText}
          onSize={setSize}
          onColor={setColor}
          onAsk={async (body) => {
            const asked = await onAsk?.(body, active.text.trim());
            if (!asked) return;
            close();
            setThread(asked);
          }}
          onClose={active.file ? close : () => setPanel(null)}
        >
          {active.file && (
            <EditableFile
              key={active.file.src}
              file={active.file}
              change={(file) => replaceFile(active, file)}
              remove={() => replaceFile(active)}
            />
          )}
        </ElementPanel>
      )}
    </div>
  );
}
