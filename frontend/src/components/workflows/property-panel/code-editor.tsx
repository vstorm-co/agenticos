"use client";

import { common, createLowlight } from "lowlight";
import { Maximize2 } from "lucide-react";
import {
  useId,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactElement,
  type ReactNode,
  type RefObject,
  type UIEvent,
} from "react";
import { useTranslations } from "next-intl";

import { toReact } from "@/components/files/code-highlight";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import { NativeSelect } from "@/components/ui/native-select";
import { DIALOG_CANVAS, DIALOG_FILL } from "@/lib/dialog-sizes";
import {
  type CodeLanguage,
  type Edit,
  argKeyAt,
  completeArg,
  erasePair,
  indent,
  matchingBracket,
  newline,
  typePair,
} from "@/lib/workflows/code-editing";
import { cn } from "@/lib/utils";

// The set the chat's fenced blocks use, so the colours are the same `hljs-*`
// classes; Python and JavaScript, the two a code step has, are in it.
const lowlight = createLowlight(common);

/** The rows the editor opens at, and grows to before it scrolls. */
const MIN_ROWS = 8;
const MAX_ROWS = 28;

type CodeEditorProps = {
  id: string;
  language: CodeLanguage;
  value: string;
  onChange: (next: string) => void;
  label: string;
  placeholder?: string;
  disabled?: boolean;
  actionCalls?: readonly ReactElement[];
  /** Keep room for action setup and offer a larger editor for long scripts. */
  compact?: boolean;
  /** The keys of the bound `args`, offered as a key is typed. */
  argKeys: readonly string[];
};

export function CodeEditor(props: CodeEditorProps) {
  const t = useTranslations("workflows");
  const inline = useRef<HTMLTextAreaElement>(null);
  const expanded = useRef<HTMLTextAreaElement>(null);
  const { language, value } = props;
  const highlighted = useMemo(
    () => toReact(lowlight.highlight(language, `${value}\n`).children),
    [language, value],
  );

  return (
    <div className="space-y-1.5">
      {props.compact && (
        <Dialog
          onOpenChange={(open) => {
            if (!open && inline.current && expanded.current) {
              inline.current.setSelectionRange(
                expanded.current.selectionStart,
                expanded.current.selectionEnd,
              );
            }
          }}
        >
          <div className="flex justify-end">
            <DialogTrigger asChild>
              <Button type="button" size="sm" variant="outline">
                <Maximize2 aria-hidden />
                {t("codeFullView")}
              </Button>
            </DialogTrigger>
          </div>
          <DialogContent
            aria-describedby={undefined}
            className={cn(DIALOG_CANVAS, DIALOG_FILL)}
            onOpenAutoFocus={(event) => {
              event.preventDefault();
              expanded.current?.focus();
              expanded.current?.setSelectionRange(
                inline.current?.selectionStart ?? 0,
                inline.current?.selectionEnd ?? 0,
              );
            }}
            onEscapeKeyDown={(event) => {
              // While editing, Escape releases Tab so it can reach the dialog controls.
              if (event.target === expanded.current && !props.disabled) event.preventDefault();
            }}
          >
            <DialogHeader>
              <DialogTitle>{props.label}</DialogTitle>
            </DialogHeader>
            <CodeEditorField
              {...props}
              id={`${props.id}-full`}
              area={expanded}
              highlighted={highlighted}
              expanded
            />
            <DialogClose asChild>
              <Button type="button" className="self-end">
                {t("nodeEditorDone")}
              </Button>
            </DialogClose>
          </DialogContent>
        </Dialog>
      )}
      <CodeEditorField {...props} area={inline} highlighted={highlighted} />
    </div>
  );
}

/**
 * A code field for a Python or JavaScript step: highlighted as it is typed, with
 * the keys a code editor has - Tab and Shift+Tab indent, Enter keeps the
 * indentation, brackets and quotes close themselves, the bracket beside the
 * caret is marked with its match - and the keys of the bound `args` offered as
 * they are typed.
 *
 * Drawn the way `CodeArea` is: the highlighted copy underneath, the real
 * textarea on top with invisible text, the two kept in register by the same
 * font, padding and scroll. Tab is the editor's until Escape is pressed, and
 * then the next Tab leaves it, so the field never traps the keyboard.
 */
function CodeEditorField({
  id,
  language,
  value,
  onChange,
  label,
  placeholder,
  disabled,
  argKeys,
  actionCalls,
  compact = false,
  area,
  highlighted,
  expanded = false,
}: CodeEditorProps & {
  area: RefObject<HTMLTextAreaElement | null>;
  highlighted: ReactNode;
  expanded?: boolean;
}) {
  const t = useTranslations("workflows");
  const listId = useId();
  const underlay = useRef<HTMLPreElement>(null);
  const marks = useRef<HTMLPreElement>(null);
  const gutter = useRef<HTMLPreElement>(null);
  const pending = useRef<{ start: number; end: number } | null>(null);
  const [released, setReleased] = useState(false);
  const [caret, setCaret] = useState<number | null>(null);
  const [active, setActive] = useState(0);

  const typing = caret === null ? null : argKeyAt(value, caret, language);
  const pair = caret === null ? null : matchingBracket(value, caret);
  // Each key offered with the edit that completes it, worked out while the
  // caret and the key being typed are known.
  const offered =
    typing === null || caret === null
      ? []
      : argKeys
          .filter((key) => key.startsWith(typing.prefix) && key !== typing.prefix)
          .map((key) => ({ key, edit: completeArg(value, caret, typing, key) }));
  const open = offered.length > 0;
  const lineCount = value.split("\n").length;
  const rows = Math.min(compact ? 16 : MAX_ROWS, Math.max(compact ? 6 : MIN_ROWS, lineCount + 1));
  const lineNumbers = useMemo(
    () => (expanded ? Array.from({ length: lineCount }, (_, index) => index + 1).join("\n") : ""),
    [expanded, lineCount],
  );

  useLayoutEffect(() => {
    const target = pending.current;
    if (target === null || area.current === null) return;
    area.current.setSelectionRange(target.start, target.end);
    pending.current = null;
  }, [area, value]);

  const apply = (edit: Edit) => {
    setCaret(edit.end);
    if (edit.text === value) {
      // Stepping over a closer changes no text, so no render will place the caret.
      area.current?.setSelectionRange(edit.start, edit.end);
      return;
    }
    pending.current = { start: edit.start, end: edit.end };
    onChange(edit.text);
  };

  const pick = (edit: Edit) => {
    apply(edit);
    setActive(0);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    const { selectionStart: start, selectionEnd: end } = event.currentTarget;
    const edit: Edit = { text: value, start, end };
    if (open && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      event.preventDefault();
      const step = event.key === "ArrowDown" ? 1 : -1;
      setActive((active + step + offered.length) % offered.length);
      return;
    }
    if (open && (event.key === "Enter" || event.key === "Tab")) {
      event.preventDefault();
      const chosen = offered[Math.min(active, offered.length - 1)];
      if (chosen !== undefined) pick(chosen.edit);
      return;
    }
    if (event.key === "Escape") {
      setReleased(true);
      setCaret(null);
      return;
    }
    if (event.key === "Tab" && !released && !event.altKey && !event.ctrlKey && !event.metaKey) {
      event.preventDefault();
      apply(indent(edit, language, event.shiftKey));
      return;
    }
    setReleased(false);
    if (event.metaKey || event.ctrlKey || event.altKey) return;
    const next =
      event.key === "Enter"
        ? newline(edit, language)
        : event.key === "Backspace"
          ? erasePair(edit)
          : event.key.length === 1
            ? typePair(edit, event.key)
            : null;
    if (next === null) return;
    event.preventDefault();
    apply(next);
  };

  const sync = (event: UIEvent<HTMLTextAreaElement>) => {
    const { scrollTop, scrollLeft } = event.currentTarget;
    for (const pane of [underlay.current, marks.current]) {
      if (pane !== null) {
        pane.scrollTop = scrollTop;
        pane.scrollLeft = scrollLeft;
      }
    }
    if (gutter.current !== null) gutter.current.style.transform = `translateY(${-scrollTop}px)`;
  };

  const font = "p-3 font-mono text-xs leading-5";
  const shared = cn(font, expanded ? "whitespace-pre" : "whitespace-pre-wrap break-words");
  const layer = cn(
    "pointer-events-none absolute inset-0 m-0",
    expanded ? "overflow-auto [scrollbar-color:transparent_transparent]" : "overflow-hidden",
  );

  const panes = (
    <>
      <pre ref={underlay} aria-hidden className={cn(shared, layer, "hljs")}>
        {highlighted}
      </pre>
      {pair !== null && (
        // The same text again, invisible, with the two brackets boxed: laid
        // over the highlighting so it keeps its colours.
        <pre
          ref={(pane) => {
            marks.current = pane;
            // Mounted as the caret reaches a bracket, into a field that may be
            // scrolled already.
            if (pane !== null && area.current !== null) {
              pane.scrollTop = area.current.scrollTop;
              pane.scrollLeft = area.current.scrollLeft;
            }
          }}
          aria-hidden
          data-testid="bracket-match"
          className={cn(shared, layer, "text-transparent")}
        >
          {value.slice(0, pair[0])}
          <mark className="ring-foreground/40 rounded-[2px] bg-transparent text-transparent ring-1">
            {value[pair[0]]}
          </mark>
          {value.slice(pair[0] + 1, pair[1])}
          <mark className="ring-foreground/40 rounded-[2px] bg-transparent text-transparent ring-1">
            {value[pair[1]]}
          </mark>
          {`${value.slice(pair[1] + 1)}\n`}
        </pre>
      )}
      <textarea
        ref={area}
        id={id}
        value={value}
        aria-label={label}
        aria-autocomplete="list"
        aria-controls={open ? listId : undefined}
        aria-activedescendant={open ? `${listId}-${active}` : undefined}
        placeholder={placeholder}
        disabled={disabled && !expanded}
        readOnly={disabled && expanded}
        wrap={expanded ? "off" : undefined}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        onChange={(event) => {
          setCaret(event.target.selectionEnd);
          onChange(event.target.value);
        }}
        onSelect={disabled ? undefined : (event) => setCaret(event.currentTarget.selectionEnd)}
        onKeyDown={disabled ? undefined : onKeyDown}
        onBlur={() => setCaret(null)}
        onScroll={sync}
        className={cn(
          shared,
          "caret-foreground text-foreground/0 placeholder:text-muted-foreground absolute inset-0 h-full w-full resize-none overflow-auto bg-transparent outline-none",
        )}
      />
    </>
  );

  return (
    <div className={expanded ? "flex min-h-0 min-w-0 flex-1 flex-col gap-1.5" : "space-y-1.5"}>
      <div
        className={cn(
          "border-input focus-within:ring-ring/50 relative rounded-md border focus-within:ring-[3px]",
          disabled && !expanded && "opacity-60",
          expanded && "flex min-h-0 flex-1",
        )}
        style={expanded ? undefined : { height: `calc(${rows} * 1.25rem + 1.5rem)` }}
      >
        {expanded ? (
          <>
            <div
              aria-hidden
              className="border-input bg-muted/40 text-muted-foreground shrink-0 overflow-hidden rounded-l-md border-r"
            >
              <pre
                ref={gutter}
                data-testid="code-line-numbers"
                className={cn(font, "m-0 text-right")}
              >
                {lineNumbers}
              </pre>
            </div>
            <div className="relative min-w-0 flex-1">{panes}</div>
          </>
        ) : (
          panes
        )}
      </div>
      {open && (
        <ul
          id={listId}
          role="listbox"
          aria-label={t("codeArgKeys")}
          className="border-border bg-popover flex flex-wrap gap-1 rounded-md border p-1"
        >
          {offered.map(({ key, edit }, index) => (
            <li
              key={key}
              id={`${listId}-${index}`}
              role="option"
              aria-selected={index === active}
              className={cn(
                "cursor-pointer rounded px-2 py-0.5 font-mono text-xs",
                index === active ? "bg-accent text-accent-foreground" : "text-muted-foreground",
              )}
              // Before the textarea blurs, so the caret the key completes at is kept.
              onMouseDown={(event) => {
                event.preventDefault();
                pick(edit);
              }}
            >
              {key}
            </li>
          ))}
        </ul>
      )}
      {actionCalls && actionCalls.length > 0 && (
        <NativeSelect
          aria-label={t("pythonInsertCall")}
          value=""
          disabled={disabled}
          onChange={(event) => {
            const call = event.target.value;
            const target = area.current;
            if (!target || !call) return;
            const { selectionStart: start, selectionEnd: end } = target;
            const replacement = call.indexOf("...");
            const cursor = start + (replacement >= 0 ? replacement : call.length);
            target.focus();
            apply({
              text: value.slice(0, start) + call + value.slice(end),
              start: cursor,
              end: cursor + (replacement >= 0 ? 3 : 0),
            });
          }}
        >
          <option value="">{t("pythonInsertCall")}</option>
          {actionCalls}
        </NativeSelect>
      )}
      {(!expanded || !disabled) && (
        <p className="text-muted-foreground text-xs">{t("codeKeysHint")}</p>
      )}
    </div>
  );
}
