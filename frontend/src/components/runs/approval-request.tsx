"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { createElement, useId, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { TableCallReadout } from "@/components/chat/tool-results/table-call";
import { BrandIcon, isBrandName } from "@/components/icons/brand-icon";
import { Monogram } from "@/components/icons/monogram";
import {
  destinationArgs,
  isMail,
  outgoingText,
  quotedPrice,
  serviceAction,
  spokenArgs,
  withoutOutgoing,
} from "@/lib/approval-view";
import { isTableTool } from "@/lib/table-tool-calls";
import { writtenOut } from "@/lib/hidden-characters";
import { Badge } from "@/components/ui/badge";
import { MCP_LOGOS } from "@/lib/mcp-logos.generated";
import { productBrand } from "@/lib/product-tools";
import { toolIcon } from "@/lib/step-icons";
import { toolEntry } from "@/lib/tool-catalog";
import { titleWords } from "@/lib/tool-steps";
import { cn } from "@/lib/utils";

/** A service's own logo, in colour, by any MCP host that carries its name. */
function serviceLogo(service: string): string | null {
  const key = service.toLowerCase();
  const host = Object.keys(MCP_LOGOS).find((name) => name.split(".").includes(key));
  return host === undefined ? null : MCP_LOGOS[host]!;
}

/**
 * The mark of what is asking: the service's logo for a tool from an MCP server,
 * the kind of thing a built-in tool does for one of ours.
 */
export function ToolMark({ toolName, className }: { toolName: string; className?: string }) {
  const entry = toolEntry(toolName);
  // A connected product's own tool is in the catalog, and is still the product's.
  const product = entry === null ? null : productBrand(toolName);
  const service = product ?? serviceAction(toolName, entry !== null).service;
  const tile = cn(
    "bg-muted/35 border-border/70 flex size-8 shrink-0 items-center justify-center rounded-lg border",
    className,
  );
  if (service !== null && service !== "AgenticOS") {
    const logo = product ? null : serviceLogo(service);
    return (
      <span className={tile} aria-hidden>
        {logo !== null ? (
          // eslint-disable-next-line @next/next/no-img-element -- a baked data URI
          <img src={logo} alt="" className="size-5 rounded-[22%] object-contain" />
        ) : isBrandName(service) ? (
          <BrandIcon name={service} className="size-5" />
        ) : (
          <Monogram label={service} className="size-5" />
        )}
      </span>
    );
  }
  return (
    <span className={tile} aria-hidden>
      {createElement(toolIcon(toolName, entry?.kind), { className: "text-foreground/70 size-4" })}
    </span>
  );
}

/**
 * Which account the call acts as, where its binding names one: with two mailboxes
 * on one service, "Send in Gmail" is a question until it says from which.
 */
export function AccountBadge({ account }: { account: string | null | undefined }) {
  const t = useTranslations("pages.runs");
  if (!account) return null;
  return (
    <Badge variant="outline" className="max-w-full">
      <span className="truncate">{t("account", { account })}</span>
    </Badge>
  );
}

/**
 * Text the call will be given, exactly as it is: no formatting that could hide a
 * link's target, invisible and direction-changing characters written out, and the
 * text's own direction kept from reordering what is around it.
 */
function Literal({ text }: { text: string }) {
  return (
    <bdi dir="auto" className="wrap-anywhere whitespace-pre-wrap [unicode-bidi:plaintext]">
      {writtenOut(text)}
    </bdi>
  );
}

/** Preview prose sent as a channel message while leaving destinations and tool arguments literal. */
function ApprovalMessage({ text }: { text: string }) {
  return (
    <div dir="auto" className="min-w-0 wrap-anywhere [unicode-bidi:plaintext]">
      <MarkdownContent content={writtenOut(text)} bareCode inertLinks />
    </div>
  );
}

/** Past this many characters or lines the text is cut, with a button for the rest. */
const LONG_TEXT = { characters: 600, lines: 10 };

/**
 * What the call sends or writes, above the answers: a recipient and a subject alone let
 * somebody approve a message they never read.
 */
function Outgoing({
  text,
  formatted,
  whole,
  ruled,
}: {
  text: string;
  /** The built-in channel send renders Markdown, so its text is read as it will look. */
  formatted: boolean;
  /** The reader unfolded the whole call, its text included. */
  whole: boolean;
  /** A hairline above, where rows saying who it goes to stand over it. */
  ruled: boolean;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const id = useId();
  const [shown, setShown] = useState(false);
  const long =
    text.length > LONG_TEXT.characters || text.trim().split("\n").length > LONG_TEXT.lines;
  const cut = long && !shown && !whole;
  return (
    <section aria-label={t("approvalOutgoing")} className="space-y-1">
      <div
        id={id}
        className={cn(
          "text-base leading-relaxed",
          ruled && "border-border/70 mt-1 border-t pt-3",
          cut && "max-h-44 overflow-hidden mask-b-from-70%",
        )}
      >
        {formatted ? <ApprovalMessage text={text} /> : <Literal text={text} />}
      </div>
      {long && !whole && (
        <button
          type="button"
          aria-expanded={shown}
          aria-controls={id}
          onClick={() => setShown((now) => !now)}
          className="focus-visible:ring-ring touch:min-h-11 inline-flex min-h-8 items-center rounded-sm text-xs font-medium underline underline-offset-4 focus-visible:ring-2 focus-visible:outline-none"
        >
          {shown
            ? t("approvalShowLess")
            : t("approvalShowAll", { count: text.length.toLocaleString(locale) })}
        </button>
      )}
    </section>
  );
}

/** A value as text a person reads, nested values as lines of their own. */
function Value({ value }: { value: unknown }) {
  if (typeof value === "string") return <Literal text={value} />;
  if (Array.isArray(value) && value.every((item) => typeof item !== "object" || item === null)) {
    return <Literal text={value.map(String).join(", ")} />;
  }
  if (value !== null && typeof value === "object" && !Array.isArray(value)) {
    return <Fields args={value as Record<string, unknown>} nested />;
  }
  if (Array.isArray(value)) {
    return <pre className="overflow-x-auto text-xs">{JSON.stringify(value, null, 2)}</pre>;
  }
  return <span className="font-mono text-xs">{String(value)}</span>;
}

/** Put the content being approved before routing metadata and opaque IDs. */
function argumentOrder(name: string): number {
  if (name === "title" || name === "name") return 0;
  if (name === "description" || name === "notes") return 1;
  if (name === "id" || name.endsWith("_id")) return 3;
  return 2;
}

/** Arguments a message is read by, named in the reader's language. */
const NAMED = ["to", "cc", "bcc", "email", "recipients", "subject", "channel", "body"] as const;

/** An argument's name in words: the reader's where it is a common one, else its own. */
export function useArgumentLabel(): (name: string) => string {
  const t = useTranslations("pages.runs.argument");
  return (name) => {
    const known = NAMED.find((key) => key === name);
    return known === undefined ? titleWords(name) : t(known);
  };
}

/** Arguments that hold a command or code, shown as a code block. */
const CODE_ARGUMENT = /^(command|cmd|code|script|query|sql|python|bash|shell|patch|diff)$/;

/** Each argument as its name in words and its value as text. */
export function Fields({
  args,
  nested = false,
  channelMessage = false,
}: {
  args: Record<string, unknown>;
  nested?: boolean;
  channelMessage?: boolean;
}) {
  const t = useTranslations("pages.runs");
  const label = useArgumentLabel();
  return (
    <dl className={cn("divide-border/60 divide-y text-sm", !nested && "rounded-lg border px-3")}>
      {Object.entries(args)
        .sort(([left], [right]) => argumentOrder(left) - argumentOrder(right))
        .map(([name, value]) => {
          const object = value !== null && typeof value === "object" && !Array.isArray(value);
          const message = channelMessage && name === "text" && typeof value === "string";
          const prose = message || name === "description" || name === "notes";
          // A command or a script is read line by line, by its characters: in a
          // code block of its own width, not wrapped in the value column.
          const code = typeof value === "string" && CODE_ARGUMENT.test(name);
          return (
            <div
              key={name}
              className={cn(
                "gap-x-4 gap-y-2 py-3",
                object || prose || code ? "space-y-2" : "grid @sm:grid-cols-[7rem_minmax(0,1fr)]",
              )}
            >
              <dt className="text-muted-foreground text-xs leading-5 font-medium">
                {name === "reason" ? t("approvalAgentSays") : label(name)}
              </dt>
              <dd
                className={cn(
                  "min-w-0",
                  !prose && !object && /(^id$|_id$)/.test(name) && "font-mono text-xs break-all",
                )}
              >
                {message ? (
                  <ApprovalMessage text={value} />
                ) : code ? (
                  <pre className="bg-muted/60 overflow-x-auto rounded-md px-3 py-2 font-mono text-xs leading-5 wrap-anywhere whitespace-pre-wrap">
                    {writtenOut(value)}
                  </pre>
                ) : (
                  <Value value={value} />
                )}
              </dd>
            </div>
          );
        })}
    </dl>
  );
}

/**
 * What the call sends and where, in sight, and everything else it will be given
 * folded until somebody asks.
 *
 * A channel message keeps its opaque destination folded. The empty fields
 * an MCP schema always sends are left out, and the tool's own id closes it for
 * whoever needs to look it up.
 */
export function ApprovalDetails({
  toolName,
  args,
  fallback,
  platformCall,
  channelMessage = false,
  folded = false,
  named = false,
  open: shownFromOutside,
}: {
  toolName: string;
  args: Record<string, unknown>;
  /** What a table write leads with instead while its table cannot be read. */
  fallback?: ReactNode;
  /** One of the platform's own tools, as the server marked it; only such a call shows a quote. */
  platformCall?: boolean;
  /** Whether the text argument is the body of the built-in channel send. */
  channelMessage?: boolean;
  /** Keep destinations under Details in a decided record. */
  folded?: boolean;
  /** The card already says in names what the call does and where; only the fold is left. */
  named?: boolean;
  /**
   * Set where something else unfolds the arguments - the inbox's row title -
   * so the card draws no Details button of its own.
   */
  open?: boolean;
}) {
  const t = useTranslations("pages.runs");
  const label = useArgumentLabel();
  const locale = useLocale();
  const money = useMoney();
  const id = useId();
  const [openHere, setOpen] = useState(false);
  const controlled = shownFromOutside !== undefined;
  const open = controlled ? shownFromOutside : openHere;
  const fields = spokenArgs(args);
  const destinations: [string, string][] =
    folded || named || channelMessage ? [] : destinationArgs(fields);
  if (destinations.length > 0 && isMail(fields))
    destinations.push(["subject", String(fields.subject)]);
  // A table write is read in its table's own labels instead, and a decided record
  // keeps its text with the rest of what was decided.
  const outgoing = folded || named || isTableTool(toolName) ? null : outgoingText(fields);
  const rest = outgoing === null ? fields : withoutOutgoing(fields, outgoing);
  const price = quotedPrice(toolName, args, platformCall);
  return (
    // A grid, whose gap skips the closed fold: a stack left its margin behind.
    <div className="grid grid-cols-1 gap-2">
      {price !== null && (
        <p className="text-foreground text-xs font-medium">
          {t("approvalQuotedPrice", { price: money.cost(price, locale) })}
        </p>
      )}
      {destinations.length > 0 && (
        <dl aria-label={t("approvalDestination")} className="space-y-0.5 text-sm">
          {destinations.map(([name, value]) => (
            <div key={name} className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3">
              <dt className="text-muted-foreground text-sm leading-5">
                {name.split(".").map(label).join(" › ")}
              </dt>
              <dd className={cn("min-w-0", name === "subject" && "font-medium")}>
                <Literal text={value} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {outgoing !== null && (
        <Outgoing
          text={outgoing.text}
          formatted={channelMessage}
          whole={open}
          ruled={destinations.length > 0}
        />
      )}
      {/* A table write in the table's own labels, above the ids it will run with. */}
      {!named && <TableCallReadout toolName={toolName} args={args} fallback={fallback} />}
      <button
        type="button"
        hidden={controlled}
        onClick={() => setOpen((shown) => !shown)}
        aria-expanded={open}
        aria-controls={id}
        data-press-feedback="quiet"
        className="text-muted-foreground hover:bg-muted/45 hover:text-foreground active:bg-muted/60 focus-visible:ring-ring -ms-2 inline-flex min-h-8 items-center gap-1 justify-self-start rounded-md px-2 text-xs font-medium focus-visible:ring-2 focus-visible:outline-none"
      >
        <ChevronRight
          className={cn("size-3.5 transition-transform", open && "rotate-90")}
          aria-hidden
        />
        {t("approvalDetails")}
      </button>
      <div
        id={id}
        hidden={!open}
        className="max-h-[min(28dvh,18rem)] scrollbar-thin space-y-2 overflow-y-auto overscroll-contain pr-1"
      >
        {open && (
          <>
            {Object.keys(rest).length > 0 && <Fields args={rest} channelMessage={channelMessage} />}
            {Object.keys(fields).length === 0 && (
              <p className="text-muted-foreground text-xs">{t("approvalNoArguments")}</p>
            )}
            <p className="text-muted-foreground font-mono text-xs">{toolName}</p>
          </>
        )}
      </div>
    </div>
  );
}
