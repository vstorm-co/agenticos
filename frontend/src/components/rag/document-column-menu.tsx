"use client";

import { useState } from "react";
import { ArrowDown, ArrowUp, Check, ChevronDown, Search } from "lucide-react";
import { useTranslations } from "next-intl";

import { Input, Popover, PopoverTrigger, PopoverContent } from "@/components/ui";
import type { KBDocumentQuery } from "@/types/knowledge-base";

const parsers = [
  "pymupdf",
  "llamaparse",
  "liteparse",
  "docling",
  "openai_vision",
  "markdown_http",
  "unrecorded",
] as const;
const statuses = ["processing", "parsing", "done", "stored", "error", "missing_pictures"] as const;
const row =
  "hover:bg-muted focus-visible:bg-muted flex w-full touch:min-h-11 items-center gap-2 rounded-lg px-3 py-2 text-start text-sm aria-pressed:bg-muted";

export function DocumentColumnMenu({
  field,
  label,
  query,
  onQuery,
}: {
  field: NonNullable<KBDocumentQuery["sort_by"]>;
  label: string;
  query: KBDocumentQuery;
  onQuery: (next: KBDocumentQuery) => void;
}) {
  const [open, setOpen] = useState(false);
  const t = useTranslations("pages.kb");
  const s = useTranslations("ragStatus");
  const kb = useTranslations("kb");
  const menu = useTranslations("tables.columnMenu");
  const common = useTranslations("common");
  const admin = useTranslations("admin");
  const current = field === "filename" ? query.name_contains : query[field];
  const direction = query.sort_by === field ? query.direction : undefined;
  const Icon = direction === "asc" ? ArrowUp : direction === "desc" ? ArrowDown : ChevronDown;
  const apply = (change: KBDocumentQuery) => {
    setOpen(false);
    onQuery({ ...query, ...change });
  };
  const options =
    field === "parser"
      ? parsers.map((parser) => ({
          text: parser === "unrecorded" ? t("notRecorded") : parser,
          change: { parser },
          value: parser,
        }))
      : statuses.map((status) => ({
          text:
            status === "parsing"
              ? kb("previewParsing")
              : status === "missing_pictures"
                ? t("missingPictures")
                : s(status),
          change: { status },
          value: status,
        }));
  const active = field === "filename" ? current : options.find((o) => o.value === current)?.text;
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="hover:bg-muted hover:text-foreground aria-expanded:bg-muted data-[active=true]:text-foreground -ms-2 inline-flex max-w-full items-center gap-2 rounded-lg px-2 py-1.5 text-xs font-medium [thead_&]:text-base [thead_&]:font-semibold"
          data-active={!!(direction || current)}
        >
          {label}
          <Icon className="size-3.5 shrink-0" aria-hidden />
          {active && (
            <span
              className="bg-muted max-w-40 min-w-0 truncate rounded-md px-1.5 py-0.5"
              title={active}
            >
              {active}
            </span>
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" aria-label={label} className="w-64 p-1.5">
        {(["asc", "desc"] as const).map((order) => {
          const SortIcon = order === "asc" ? ArrowUp : ArrowDown;
          return (
            <button
              key={order}
              type="button"
              className={row}
              aria-pressed={direction === order}
              onClick={() =>
                apply(
                  direction === order
                    ? { sort_by: undefined, direction: undefined }
                    : { sort_by: field, direction: order },
                )
              }
            >
              <SortIcon className="text-muted-foreground size-4" />
              {menu(order === "asc" ? "sortAsc" : "sortDesc")}
              {direction === order && <Check className="ms-auto size-4" />}
            </button>
          );
        })}
        <div className="mt-1.5 border-t pt-1.5">
          {field === "filename" ? (
            <form
              className="relative p-1"
              onSubmit={(event) => {
                event.preventDefault();
                const name = new FormData(event.currentTarget).get("name");
                apply({
                  name_contains: typeof name === "string" ? name.trim() || undefined : undefined,
                });
              }}
            >
              <Input
                type="search"
                aria-label={label}
                name="name"
                defaultValue={current}
                maxLength={255}
                placeholder={common("search")}
                className="h-9 pe-9"
              />
              <button
                className="hover:bg-muted absolute inset-y-1 end-1 grid w-9 place-items-center rounded-lg"
                type="submit"
                aria-label={common("search")}
              >
                <Search className="size-4" />
              </button>
            </form>
          ) : (
            <>
              <p className="text-muted-foreground px-3 py-1 text-xs font-medium">
                {common("filters")}
              </p>
              <button
                type="button"
                className={row}
                aria-pressed={!current}
                onClick={() => apply({ [field]: undefined })}
              >
                {admin("all")}
                {!current && <Check className="ms-auto size-4" />}
              </button>
              {options.map(({ text, value, change }) => (
                <button
                  type="button"
                  key={value}
                  className={row}
                  aria-pressed={current === value}
                  onClick={() => apply(change)}
                >
                  {text}
                  {current === value && <Check className="ms-auto size-4 shrink-0" />}
                </button>
              ))}
            </>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
