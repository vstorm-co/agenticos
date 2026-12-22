"use client";

import { Check, Copy } from "lucide-react";
import { useTranslations } from "next-intl";
import { useLayoutEffect, useRef, type ComponentProps, type MouseEvent } from "react";

import { Button } from "@/components/ui";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { readTable, tableToHtml, tableToMarkdown } from "@/lib/table-copy";
import { useAnswerBlock, useAnswerPreference } from "./use-answer-preference";

/**
 * A table from an answer, with a copy button that appears on hover.
 *
 * The button reads the table as it is drawn rather than the markdown it came
 * from, so what is copied is what somebody sees - citations resolved, a
 * streamed answer's words joined back up - and it copies both forms a
 * destination might want (see `table-copy.ts`).
 */
export function MarkdownTable({
  sourceOffset,
  ...props
}: ComponentProps<"table"> & { sourceOffset?: number }) {
  const { renderKey, storageKey } = useAnswerBlock("sort", sourceOffset);
  return <SortableTable key={renderKey} storageKey={storageKey} {...props} />;
}

function SortableTable({
  children,
  storageKey,
  ...props
}: ComponentProps<"table"> & { storageKey?: string }) {
  const t = useTranslations("chat.copy");
  const table = useRef<HTMLTableElement>(null);
  const { copy, copied } = useCopyToClipboard();

  // +/- the one-based column selects ascending/descending. Zero restores source order.
  const [order, setOrder] = useAnswerPreference(storageKey, (stored) =>
    stored && /^-?[1-9][0-9]{0,4}$/.test(stored) ? Number(stored) : 0,
  );
  const sortByHeader = (event: MouseEvent<HTMLTableElement>) => {
    const header = (event.target as HTMLElement).closest("thead th");
    if (!(header instanceof HTMLTableCellElement) || header.closest("table") !== table.current)
      return;
    const column = header.cellIndex + 1;
    setOrder(order === column ? -column : order === -column ? 0 : column);
  };
  // Reapply after streaming appends rows. Preserve the renderer's original nodes
  // so copying still reads resolved citations and formatted values.
  useLayoutEffect(() => {
    const head = table.current?.tHead?.rows[0];
    const body = table.current?.tBodies[0];
    if (!head || !body || (!order && !head.querySelector("[aria-sort]"))) return;
    const column = Math.abs(order) - 1;
    const header = head.cells[column];
    if (order && !header) return;
    for (const other of head.cells) other.removeAttribute("aria-sort");
    const rows = [...body.rows];
    rows.forEach((row, index) => (row.dataset.order ??= String(index)));
    rows.sort((a, b) => {
      if (!order) return Number(a.dataset.order) - Number(b.dataset.order);
      const delta = compareCells(
        a.cells[column]?.textContent ?? "",
        b.cells[column]?.textContent ?? "",
      );
      return order > 0 ? delta : -delta;
    });
    header?.setAttribute("aria-sort", order > 0 ? "ascending" : "descending");
    body.append(...rows);
  }, [order, children]);

  const copyTable = async () => {
    /* v8 ignore next -- the button is only clickable once the table is mounted */
    if (table.current === null) return;
    const text = readTable(table.current);
    await copy(tableToMarkdown(text), tableToHtml(text));
  };

  return (
    <div className="group/table relative my-3">
      <div
        className="border-foreground/10 overflow-x-auto rounded-lg border focus-visible:outline-2 focus-visible:outline-offset-2"
        role="region"
        aria-label={t("dataTable")}
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- keyboard users need to scroll this overflow region
        tabIndex={0}
      >
        <table
          ref={table}
          onClick={sortByHeader}
          className="w-full border-collapse text-sm [&_th:last-child]:pr-10 [&_thead_th]:cursor-pointer [&_thead_th]:select-none [&_thead_th[aria-sort=ascending]]:after:content-['_↑'] [&_thead_th[aria-sort=descending]]:after:content-['_↓']"
          {...props}
        >
          {children}
        </table>
      </div>
      <Button
        type="button"
        variant="ghost"
        size="sm"
        onClick={copyTable}
        title={copied ? t("copied") : t("copyTable")}
        aria-label={copied ? t("copiedToClipboard") : t("copyTable")}
        // Inside the frame: on its corner it was clipped by the message column,
        // which hides what overflows it. The last header keeps room for it. On
        // hover or focus, and always where nothing can hover: a control a phone
        // can never reveal is a control a phone does not have. A quiet icon
        // centred on the header row (1px frame + 32px row), not a chip on it.
        className="text-muted-foreground enabled:hover:text-foreground enabled:hover:bg-foreground/[0.06] touch:opacity-100 absolute top-[5px] right-1.5 size-6 rounded-md p-0 opacity-0 transition-opacity group-focus-within/table:opacity-100 group-hover/table:opacity-100"
      >
        {copied ? (
          <Check className="text-success h-3.5 w-3.5" aria-hidden />
        ) : (
          <Copy className="h-3.5 w-3.5" aria-hidden />
        )}
      </Button>
    </div>
  );
}

/** Numbers by value - "$1,200" after "$900" - and anything else as text. */
function compareCells(a: string, b: string): number {
  const number = (text: string) => {
    const digits = text
      .replace(/[^\d.,\-\u2212]/g, "")
      .replace(/,/g, "")
      .replace("\u2212", "-");
    return /\d/.test(digits) && /^[\s\d.,:%/+\-\u2212\u2013$€£x×a-zA-Z]*$/.test(text)
      ? Number.parseFloat(digits)
      : Number.NaN;
  };
  const x = number(a);
  const y = number(b);
  if (!Number.isNaN(x) && !Number.isNaN(y)) return x - y;
  return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
}
