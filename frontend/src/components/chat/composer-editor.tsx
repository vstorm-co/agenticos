"use client";
import { PHONE_QUERY } from "@/hooks/use-phone-layout";
import { prefersReducedMotion } from "@/lib/motion";

import {
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type ClipboardEvent,
  type KeyboardEvent,
  type Ref,
} from "react";
import { createPortal } from "react-dom";

import { readableLink, richSegments } from "@/lib/rich-text";
import { cn } from "@/lib/utils";
import type { Mentionable } from "@/types/mention";

import { highlightComposer, highlightDictation } from "./composer-highlight";
import { codeBlocks, listEdit } from "./composer-markdown";
import { LinkFavicon } from "./link-favicon";
import { MentionMark } from "./mention-chip";

/** What the composer can ask of the editor it types into. */
export interface ComposerEditorHandle {
  focus: (options?: FocusOptions) => void;
  blur: () => void;
  /** Put the caret `offset` characters into the message, after a chip that spans it. */
  setCaret: (offset: number) => void;
  /**
   * What is selected in the message - an empty range at the caret - or, once
   * focus has left the editor, what was selected as it left. Null before the
   * editor has held one.
   */
  selection: () => { from: number; to: number } | null;
}

/**
 * One run of the message as the editor draws it. A mention is always a chip; an
 * address becomes one once something follows it, so it can still be typed.
 */
type Piece =
  | { kind: "text"; text: string }
  | { kind: "mention"; text: string; item: Mentionable }
  | { kind: "link"; text: string; url: string };

function piecesOf(value: string, mentions: readonly Mentionable[]): Piece[] {
  let offset = 0;
  const pieces: Piece[] = [];
  const blocks = codeBlocks(value);
  let block = blocks.next();
  for (const segment of richSegments(value, mentions)) {
    while (!block.done && offset >= block.value.end) block = blocks.next();
    const inCode = !block.done && offset >= block.value.start;
    offset += segment.text.length;
    const settled = /\s/.test(value.charAt(offset));
    const piece: Piece =
      !inCode && segment.item
        ? { kind: "mention", text: segment.text, item: segment.item }
        : !inCode && segment.url && settled
          ? { kind: "link", text: segment.text, url: segment.url }
          : { kind: "text", text: segment.text };
    const last = pieces.at(-1);
    if (piece.kind === "text" && last?.kind === "text") last.text += piece.text;
    else pieces.push(piece);
  }
  return pieces;
}

const CHIP = "data-chip";
const SENTINEL = "data-sentinel";

/** What a chip stands for in the message - the token or address it was drawn from. */
function chipText(chip: HTMLElement): string {
  return chip.dataset.text ?? "";
}

/**
 * The message a run of the editor's DOM holds, and the shape of it.
 *
 * A text node is its text; a chip is what it stands for; a `<br>` is a line
 * break unless it is ours (the sentinel) or the browser's placeholder after a
 * chip left last - `trailingBreak` says whether a last `<br>` can be a real one,
 * which it can in the slice of the editor before the caret.
 */
function read(root: Node, trailingBreak = false): { text: string; shape: string } {
  let text = "";
  const shape: string[] = [];
  const plain = (data: string) => {
    text += data;
    if (shape.at(-1) !== "t") shape.push("t");
  };
  const walk = (node: Node, first: boolean) => {
    if (node instanceof Text) return plain(node.data.replace(/\u00a0/g, " "));
    // A comment, or anything else that is not text or an element, says nothing.
    if (!(node instanceof HTMLElement)) return;
    const kind = node.getAttribute(CHIP);
    if (kind !== null) {
      text += chipText(node);
      shape.push(`${kind}:${chipText(node)}`);
      return;
    }
    if (node.tagName === "BR") {
      const placeholder = node === root.lastChild && !trailingBreak;
      if (!node.hasAttribute(SENTINEL) && !placeholder) plain("\n");
      return;
    }
    // A block a browser wrapped a line in: a new line before it, unless first.
    if ((node.tagName === "DIV" || node.tagName === "P") && !first) plain("\n");
    node.childNodes.forEach((child, index) => walk(child, index === 0));
  };
  root.childNodes.forEach((child, index) => walk(child, index === 0));
  return { text, shape: shape.join("|") };
}

/** The message an editor holds - its text, each chip read as what it stands for. */
export function messageOf(root: HTMLElement): string {
  return read(root).text;
}

function shapeOf(pieces: readonly Piece[]): string {
  return pieces
    .map((piece) => (piece.kind === "text" ? "t" : `${piece.kind}:${piece.text}`))
    .join("|");
}

/** How many characters of the message come before `node` at `nodeOffset`: the slice of the DOM before it, read. */
function offsetOf(root: HTMLElement, node: Node, nodeOffset: number): number {
  // Plain typing in the first text node needs no cloned DOM fragment.
  // Non-breaking spaces normalise one-to-one, preserving UTF-16 offsets.
  if (node instanceof Text && root.firstChild === node) return nodeOffset;
  const range = document.createRange();
  range.setStart(root, 0);
  range.setEnd(node, nodeOffset);
  return read(range.cloneContents(), true).text.length;
}

function select(range: Range) {
  const selection = window.getSelection();
  selection?.removeAllRanges();
  selection?.addRange(range);
}

/** Put the caret `offset` characters in, after a chip that spans it, or at the end. */
function placeCaret(root: HTMLElement, offset: number) {
  const range = document.createRange();
  let left = offset;
  for (const child of Array.from(root.childNodes)) {
    const chip = child instanceof HTMLElement && child.hasAttribute(CHIP);
    const size =
      child instanceof Text ? child.data.length : chip ? chipText(child as HTMLElement).length : 0;
    if (left <= size && (child instanceof Text || chip)) {
      if (child instanceof Text) range.setStart(child, left);
      else range.setStartAfter(child);
      range.collapse(true);
      return select(range);
    }
    left -= size;
  }
  range.selectNodeContents(root);
  range.collapse(false);
  select(range);
}

/** What is selected in the message, in order, or null when the selection is not in the editor. */
function selectionIn(root: HTMLElement): { from: number; to: number } | null {
  const selection = window.getSelection();
  const { anchorNode, focusNode } = selection ?? {};
  if (!selection || !anchorNode || !focusNode) return null;
  if (!root.contains(anchorNode) || !root.contains(focusNode)) return null;
  const anchor = offsetOf(root, anchorNode, selection.anchorOffset);
  if (selection.isCollapsed) return { from: anchor, to: anchor };
  const focus = offsetOf(root, focusNode, selection.focusOffset);
  return { from: Math.min(anchor, focus), to: Math.max(anchor, focus) };
}

/** Where the caret is in the message, or null when it is not in the editor. */
function caretIn(root: HTMLElement): number | null {
  const selection = window.getSelection();
  const node = selection?.focusNode;
  if (!selection || !node || !root.contains(node)) return null;
  return offsetOf(root, node, selection.focusOffset);
}

interface ChipHost {
  element: HTMLElement;
  piece: Exclude<Piece, { kind: "text" }>;
}

/**
 * The composer's text box: plain text with real chips in it.
 *
 * The message stays one string - `@Name` for a mention, the address for a link -
 * so sending, the slash palette and the server read exactly what they did. The
 * editor draws that string as text and chips, rebuilding its DOM only when the
 * shape changes (a mention picked, a space typed after an address) and putting
 * the caret back where it was; ordinary typing is the browser's.
 *
 * A chip is `contenteditable=false`: the caret steps over it, Backspace takes it
 * whole, and no spelling squiggle ever lands under a name. Pasted or dropped
 * content arrives as plain text, and formatting shortcuts do nothing, so the
 * DOM never holds anything the message cannot say.
 */
export function ComposerEditor({
  value,
  mentions,
  onChange,
  onBlur,
  onKeyDown,
  onPaste,
  placeholder,
  disabled = false,
  readOnly = false,
  dictated,
  listening,
  enterKeyHint,
  suggestions,
  className,
  ref,
}: {
  value: string;
  mentions: readonly Mentionable[];
  /** The new message and where the caret is in it. */
  onChange: (text: string, caret: number) => void;
  onBlur?: () => void;
  onKeyDown?: (event: KeyboardEvent<HTMLDivElement>) => void;
  onPaste?: (event: ClipboardEvent<HTMLDivElement>) => void;
  placeholder: string;
  disabled?: boolean;
  /** Shown, focusable and dimmed, but not editable - the box while a dictation runs. */
  readOnly?: boolean;
  dictated?: { at: number; length: number } | null;
  listening?: boolean;
  enterKeyHint?: "enter" | "send";
  suggestions?: { id: string; activeIndex?: number };
  className?: string;
  ref?: Ref<ComposerEditorHandle>;
}) {
  const rootRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const editor = rootRef.current;
    const shell = editor?.parentElement;
    if (
      !editor ||
      !shell ||
      !editor.closest("[data-main-composer]") ||
      typeof ResizeObserver === "undefined" ||
      !window.matchMedia
    )
      return;

    // WebKit measures the dock in the same delivery. Resize its shell on the
    // next frame to avoid a second layout pass inside the observer.
    const phone = window.matchMedia(PHONE_QUERY);
    let frame: number | undefined;
    const observer = new ResizeObserver(([entry]) => {
      const height = entry?.borderBoxSize?.[0]?.blockSize ?? editor.offsetHeight;
      if (frame !== undefined) cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        frame = undefined;
        if (height > 0) shell.style.setProperty("--draft-height", height + "px");
        else shell.style.removeProperty("--draft-height");
      });
    });
    const disconnect = () => {
      observer.disconnect();
      if (frame !== undefined) cancelAnimationFrame(frame);
      shell.style.removeProperty("--draft-height");
    };
    const sync = () => {
      if (phone.matches) observer.observe(editor, { box: "border-box" });
      else disconnect();
    };
    sync();
    phone.addEventListener("change", sync);
    return () => {
      phone.removeEventListener("change", sync);
      disconnect();
    };
  }, []);
  const [hosts, setHosts] = useState<ChipHost[]>([]);
  // What this editor last reported, and where its caret was then: a rebuild for
  // a value it reported itself (a space typed after an address) keeps the caret;
  // one for a value set from outside (a send, a slash command, dictation) puts
  // it at the end.
  const reported = useRef<{ text: string; caret: number } | null>(null);
  const composing = useRef(false);
  const [isComposing, setIsComposing] = useState(false);
  // The selection as focus left: a control outside the box - the `+` menu's
  // Dictate - acts on where the person was, which is no longer the document's.
  const leftAt = useRef<{ from: number; to: number } | null>(null);

  const emit = useCallback(
    (text: string, caret: number) => {
      reported.current = { text, caret };
      onChange(text, caret);
    },
    [onChange],
  );

  useImperativeHandle(ref, () => ({
    // A disabled box takes no focus, as a disabled field does not: the call bar
    // that stands in for the composer keeps the focus it was given.
    focus: (options) => {
      if (!disabled) rootRef.current?.focus(options ?? { preventScroll: true });
    },
    blur: () => rootRef.current?.blur(),
    setCaret: (offset: number) => {
      const root = rootRef.current;
      if (root === null) return;
      root.focus({ preventScroll: true });
      placeCaret(root, offset);
    },
    selection: () => (rootRef.current && selectionIn(rootRef.current)) ?? leftAt.current,
  }));

  useLayoutEffect(() => {
    const root = rootRef.current;
    if (root === null || composing.current) return;
    // Let WebKit own plain typing, selection and undo. Only decorated or
    // externally changed content needs parsing and DOM reconciliation.
    if (
      mentions.length === 0 &&
      root.childNodes.length === 1 &&
      root.firstChild instanceof Text &&
      root.firstChild.data === value &&
      !value.includes("://") &&
      !value.endsWith("\n")
    )
      return;
    const pieces = piecesOf(value, mentions);
    const held = read(root);
    if (held.text === value && held.shape === shapeOf(pieces)) return;
    const focused = document.activeElement === root;
    const keep = reported.current?.text === value ? reported.current.caret : value.length;
    root.replaceChildren();
    const nextHosts: ChipHost[] = [];
    for (const piece of pieces) {
      if (piece.kind === "text") {
        root.appendChild(document.createTextNode(piece.text));
        continue;
      }
      const chip = document.createElement("span");
      chip.setAttribute(CHIP, piece.kind);
      chip.dataset.text = piece.text;
      chip.setAttribute("contenteditable", "false");
      chip.className = CHIP_CLASS;
      root.appendChild(chip);
      nextHosts.push({ element: chip, piece });
    }
    // A trailing line break takes a line only when something follows it.
    if (value.endsWith("\n")) {
      const sentinel = document.createElement("br");
      sentinel.setAttribute(SENTINEL, "");
      root.appendChild(sentinel);
    }
    setHosts(nextHosts);
    if (focused) placeCaret(root, keep);
  }, [value, mentions]);

  useEffect(() => {
    if (rootRef.current && !isComposing) return highlightComposer(rootRef.current);
  }, [value, mentions, isComposing]);

  const lastInsert = useRef(dictated);
  useLayoutEffect(() => {
    const fresh = lastInsert.current !== dictated;
    lastInsert.current = dictated;
    const root = rootRef.current;
    if (
      !root ||
      (!listening && !fresh) ||
      isComposing ||
      prefersReducedMotion() ||
      !window.matchMedia?.(PHONE_QUERY).matches
    )
      return;
    if (listening)
      return highlightDictation(root, Math.max(0, value.lastIndexOf("\u200B")), value.length, 1);
    if (dictated && fresh)
      return highlightDictation(root, dictated.at - dictated.length, dictated.at, 8);
  }, [dictated, isComposing, listening, value]);

  /** Tell the composer what the editor now says, and where its caret is. */
  const report = (root: HTMLElement) => {
    const text = read(root).text;
    emit(text, caretIn(root) ?? text.length);
  };

  /** Put `text` where the caret is, through the message rather than the DOM. */
  const insert = (root: HTMLElement, text: string) => {
    const selected = selectionIn(root);
    const from = selected?.from ?? caretIn(root) ?? value.length;
    const to = selected?.to ?? from;
    emit(value.slice(0, from) + text + value.slice(to), from + text.length);
  };

  return (
    <div className="composer-editor-shell relative [--composer-padding:0.375rem] sm:[--composer-padding:0.625rem]">
      {value === "" && !isComposing && (
        <span
          aria-hidden
          className="text-muted-foreground pointer-events-none absolute inset-x-0 top-0 truncate py-(--composer-padding) text-base"
        >
          {placeholder}
        </span>
      )}
      <div
        ref={rootRef}
        role="textbox"
        aria-multiline="true"
        aria-label={placeholder}
        aria-autocomplete={suggestions ? "list" : undefined}
        aria-controls={suggestions?.id}
        aria-activedescendant={
          suggestions?.activeIndex === undefined
            ? undefined
            : `${suggestions.id}-${suggestions.activeIndex}`
        }
        aria-disabled={disabled || undefined}
        aria-readonly={readOnly || undefined}
        contentEditable={!disabled && !readOnly}
        tabIndex={disabled ? -1 : 0}
        suppressContentEditableWarning
        enterKeyHint={enterKeyHint}
        autoCapitalize="sentences"
        spellCheck
        className={cn(
          "composer-editor relative block max-h-[min(8rem,calc(var(--app-height,100dvh)*0.25))] min-h-[max(2.25rem,calc(1lh+var(--composer-padding)*2))] w-full scrollbar-thin overflow-y-auto py-(--composer-padding) text-base break-words whitespace-pre-wrap focus:outline-none sm:max-h-[200px]",
          disabled && "cursor-not-allowed opacity-50",
          readOnly && "text-foreground/55",
          className,
        )}
        onBlur={(event) => {
          leftAt.current = selectionIn(event.currentTarget);
          onBlur?.();
        }}
        onInput={(event) => {
          if (!composing.current) report(event.currentTarget);
        }}
        onCompositionStart={() => {
          composing.current = true;
          setIsComposing(true);
        }}
        onCompositionEnd={(event) => {
          composing.current = false;
          setIsComposing(false);
          report(event.currentTarget);
        }}
        onKeyDown={(event) => {
          // Enter can confirm an IME candidate, including Safari's out-of-order
          // compositionend. Leave that keystroke to the editor, never the send menu.
          if (composing.current || event.nativeEvent.isComposing || event.keyCode === 229) return;
          onKeyDown?.(event);
          if (event.defaultPrevented || disabled || readOnly) return;
          // Formatting has nowhere to go in a plain message.
          if (
            (event.metaKey || event.ctrlKey) &&
            ["b", "i", "u"].includes(event.key.toLowerCase())
          ) {
            event.preventDefault();
            return;
          }
          if (
            ["Enter", "Tab", "Backspace"].includes(event.key) &&
            !event.altKey &&
            !event.metaKey &&
            !event.ctrlKey
          ) {
            const selected = selectionIn(event.currentTarget);
            if (!selected || selected.from === selected.to) {
              const edit = listEdit(
                value,
                selected?.from ?? value.length,
                event.key,
                event.shiftKey,
              );
              if (edit) {
                event.preventDefault();
                emit(edit.text, edit.caret);
                return;
              }
            }
          }
          if (event.key === "Enter") {
            event.preventDefault();
            insert(event.currentTarget, "\n");
          }
        }}
        onCopy={(event) => {
          const selected = selectionIn(event.currentTarget);
          if (selected === null) return;
          event.preventDefault();
          event.clipboardData.setData(
            "text/plain",
            messageOf(event.currentTarget).slice(selected.from, selected.to),
          );
        }}
        onCut={(event) => {
          const selected = selectionIn(event.currentTarget);
          if (selected === null || disabled || readOnly) return;
          event.preventDefault();
          event.clipboardData.setData(
            "text/plain",
            messageOf(event.currentTarget).slice(selected.from, selected.to),
          );
          insert(event.currentTarget, "");
        }}
        onPaste={(event) => {
          onPaste?.(event);
          if (event.defaultPrevented) return;
          event.preventDefault();
          insert(event.currentTarget, event.clipboardData.getData("text/plain"));
        }}
        onDrop={(event) => {
          const text = event.dataTransfer.getData("text/plain");
          if (event.dataTransfer.files.length > 0 || text === "") return;
          event.preventDefault();
          insert(event.currentTarget, text);
        }}
      />
      {hosts.map((host, index) =>
        createPortal(<ChipFace piece={host.piece} />, host.element, `${index}:${host.piece.text}`),
      )}
    </div>
  );
}

const CHIP_CLASS =
  "bg-foreground/[0.07] text-foreground mx-px inline-flex max-w-[min(18rem,100%)] items-center gap-1 rounded-md px-1.5 align-baseline text-[0.95em] leading-6 font-medium select-none";

function ChipFace({ piece }: { piece: Exclude<Piece, { kind: "text" }> }) {
  if (piece.kind === "mention") {
    return (
      <>
        <MentionMark item={piece.item} className="h-4 w-4 text-[8px]" />
        <span className="truncate">{piece.item.name}</span>
      </>
    );
  }
  const { host, path } = readableLink(piece.url);
  return (
    <>
      <LinkFavicon url={piece.url} className="h-3.5 w-3.5" />
      <span className="truncate">
        {host}
        {path && <span className="text-muted-foreground font-normal">{path}</span>}
      </span>
    </>
  );
}
