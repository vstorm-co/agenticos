import {
  useRef,
  type ComponentProps,
  type ReactNode,
  type RefCallback,
  type RefObject,
  type UIEvent,
} from "react";

import { cn } from "@/lib/utils";

// Match the console's 16px phone textarea on every layer.
const FONT = "p-3 font-mono text-[16px] leading-5 min-[768px]:text-xs";

type CodeEditorInputProps = {
  area: RefObject<HTMLTextAreaElement | null>;
  underlay: RefObject<HTMLPreElement | null>;
  highlighted: ReactNode;
  pair: readonly [number, number] | null;
  value: string;
  compact: boolean;
  disabled?: boolean;
  textareaProps: Pick<
    ComponentProps<"textarea">,
    | "id"
    | "aria-label"
    | "aria-controls"
    | "aria-activedescendant"
    | "placeholder"
    | "onBlur"
    | "onChange"
    | "onKeyDown"
    | "onSelect"
  >;
};

/** Keep the real textarea, syntax highlighting, and matching brackets in register. */
export function CodeEditorInput({
  area,
  underlay,
  highlighted,
  pair,
  value,
  compact,
  disabled,
  textareaProps,
}: CodeEditorInputProps) {
  const marks = useRef<HTMLPreElement>(null);
  const lineCount = value.split("\n").length;
  const rows = Math.min(compact ? 16 : 28, Math.max(compact ? 6 : 8, lineCount + 1));
  const shared = cn(FONT, "whitespace-pre-wrap break-words");
  const layer = "pointer-events-none absolute inset-0 m-0 overflow-hidden";

  const sync = (event: UIEvent<HTMLTextAreaElement>) => {
    const { scrollTop, scrollLeft } = event.currentTarget;
    for (const pane of [underlay.current, marks.current]) {
      if (pane !== null) {
        pane.scrollTop = scrollTop;
        pane.scrollLeft = scrollLeft;
      }
    }
  };

  const attachMarks: RefCallback<HTMLPreElement> = (pane) => {
    marks.current = pane;
    // A match can appear after the textarea is already scrolled.
    if (pane !== null && area.current !== null) {
      pane.scrollTop = area.current.scrollTop;
      pane.scrollLeft = area.current.scrollLeft;
    }
  };

  return (
    <div
      className={cn(
        "border-input focus-within:ring-ring/50 relative rounded-md border focus-within:ring-[3px]",
        disabled && "opacity-60",
      )}
      style={{ height: `calc(${rows} * 1.25rem + 1.5rem)` }}
    >
      <pre ref={underlay} aria-hidden className={cn(shared, layer, "hljs")}>
        {highlighted}
      </pre>
      {pair !== null && (
        <BracketMarks
          attach={attachMarks}
          value={value}
          pair={pair}
          className={cn(shared, layer, "text-transparent")}
        />
      )}
      <textarea
        {...textareaProps}
        ref={area}
        value={value}
        aria-autocomplete="list"
        // Read-only rather than disabled, so a reader can still select and copy the script.
        readOnly={disabled}
        spellCheck={false}
        autoCapitalize="off"
        autoCorrect="off"
        onScroll={sync}
        className={cn(
          shared,
          "caret-foreground text-foreground/0 placeholder:text-muted-foreground absolute inset-0 h-full w-full resize-none overflow-auto bg-transparent outline-none",
        )}
      />
    </div>
  );
}

/** Draw just the bracket outlines over the syntax highlighting. */
function BracketMarks({
  attach,
  value,
  pair: [left, right],
  className,
}: {
  attach: RefCallback<HTMLPreElement>;
  value: string;
  pair: readonly [number, number];
  className: string;
}) {
  const mark = "ring-foreground/40 rounded-[2px] bg-transparent text-transparent ring-1";
  return (
    <pre ref={attach} aria-hidden data-testid="bracket-match" className={className}>
      {value.slice(0, left)}
      <mark className={mark}>{value[left]}</mark>
      {value.slice(left + 1, right)}
      <mark className={mark}>{value[right]}</mark>
      {`${value.slice(right + 1)}\n`}
    </pre>
  );
}
