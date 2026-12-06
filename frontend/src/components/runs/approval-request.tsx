"use client";

import { useMoney } from "@/components/providers/currency-provider";

import { createElement, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { MarkdownContent } from "@/components/chat/markdown-content";
import { TableCallReadout } from "@/components/chat/tool-results/table-call";
import { BrandIcon, isBrandName } from "@/components/icons/brand-icon";
import { Monogram } from "@/components/icons/monogram";
import { destinationArgs, quotedPrice, serviceAction, spokenArgs } from "@/lib/approval-view";
import { writtenOut } from "@/lib/hidden-characters";
import { Badge } from "@/components/ui/badge";
import { MCP_LOGOS } from "@/lib/mcp-logos.generated";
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
  const { service } = serviceAction(toolName, entry !== null);
  const tile = cn(
    "bg-muted/35 border-border/70 flex size-8 shrink-0 items-center justify-center rounded-lg border",
    className,
  );
  if (service !== null && service !== "AgenticOS") {
    const logo = serviceLogo(service);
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
export function ApprovalMessage({ text, className }: { text: string; className?: string }) {
  return (
    <div dir="auto" className={cn("min-w-0 wrap-anywhere [unicode-bidi:plaintext]", className)}>
      <MarkdownContent content={writtenOut(text)} bareCode inertLinks />
    </div>
  );
}

/** Keep a single copy of the proposed message, with room to read longer replies in place. */
export function ApprovalMessagePreview({ text }: { text: string }) {
  const t = useTranslations("common");
  const id = useId();
  const viewport = useRef<HTMLDivElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [clipped, setClipped] = useState(false);

  useEffect(() => {
    const element = viewport.current;
    const content = element?.firstElementChild;
    if (!element || !content || expanded) return;
    const measure = () =>
      setClipped(content.getBoundingClientRect().height > element.clientHeight + 1);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    // The full content can grow when the Markdown renderer replaces its loading state.
    const observer = new ResizeObserver(measure);
    observer.observe(content);
    return () => observer.disconnect();
  }, [text, expanded]);

  return (
    <div className="bg-muted/40 rounded-md px-3 py-2.5 text-sm">
      <div id={id} ref={viewport} className={cn(!expanded && "max-h-28 overflow-clip")}>
        <ApprovalMessage
          text={text}
          className="[&_p]:mb-2 [&_p]:leading-normal [&_p:last-child]:mb-0"
        />
      </div>
      {(clipped || expanded) && (
        <button
          type="button"
          className="text-muted-foreground hover:text-foreground touch:min-h-11 focus-visible:outline-ring inline-flex min-h-7 items-center rounded-sm text-xs underline underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
          aria-expanded={expanded}
          aria-controls={id}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? t("showLess") : t("showMore")}
        </button>
      )}
    </div>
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

/** Each argument as its name in words and its value as text. */
function Fields({
  args,
  nested = false,
  channelMessage = false,
}: {
  args: Record<string, unknown>;
  nested?: boolean;
  channelMessage?: boolean;
}) {
  const t = useTranslations("pages.runs");
  return (
    <dl className={cn("divide-border/60 divide-y text-sm", !nested && "rounded-lg border px-3")}>
      {Object.entries(args)
        .sort(([left], [right]) => argumentOrder(left) - argumentOrder(right))
        .map(([name, value]) => {
          const object = value !== null && typeof value === "object" && !Array.isArray(value);
          const message = channelMessage && name === "text" && typeof value === "string";
          const prose = message || name === "description" || name === "notes";
          return (
            <div
              key={name}
              className={cn(
                "gap-x-4 gap-y-1.5 py-2.5",
                object || prose ? "space-y-2" : "grid @sm:grid-cols-[7rem_minmax(0,1fr)]",
              )}
            >
              <dt className="text-muted-foreground text-xs leading-5 font-medium">
                {name === "reason" ? t("approvalAgentSays") : titleWords(name)}
              </dt>
              <dd
                className={cn(
                  "min-w-0",
                  !prose && !object && /(^id$|_id$)/.test(name) && "font-mono text-xs break-all",
                )}
              >
                {message ? <ApprovalMessage text={value} /> : <Value value={value} />}
              </dd>
            </div>
          );
        })}
    </dl>
  );
}

/**
 * Everything the call will be given, folded until somebody asks.
 *
 * The sentence and the one telling argument above it are what a decision is
 * made on; this is the evidence for the person who wants it. The empty fields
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
}: {
  toolName: string;
  args: Record<string, unknown>;
  /** What a table write leads with instead while its table cannot be read. */
  fallback?: ReactNode;
  /** One of the platform's own tools, as the server marked it; only such a call shows a quote. */
  platformCall?: boolean;
  /** Whether the text argument is the body of the built-in channel send. */
  channelMessage?: boolean;
  /** A decided record: where the call went stays under Details with the rest of its arguments. */
  folded?: boolean;
}) {
  const t = useTranslations("pages.runs");
  const locale = useLocale();
  const money = useMoney();
  const [open, setOpen] = useState(false);
  const fields = spokenArgs(args);
  const destinations = folded ? [] : destinationArgs(fields);
  const inlineChannel = channelMessage && !folded;
  const detailFields = inlineChannel
    ? Object.fromEntries(
        Object.entries(fields).filter(([name]) => !destinations.some(([key]) => key === name)),
      )
    : fields;
  const hasDetails = !inlineChannel || Object.keys(detailFields).length > 0;
  const price = quotedPrice(toolName, args, platformCall);
  if (!hasDetails && destinations.length === 0 && price === null) return null;
  return (
    <div className="space-y-2">
      {price !== null && (
        <p className="text-foreground text-xs font-medium">
          {t("approvalQuotedPrice", { price: money.cost(price, locale) })}
        </p>
      )}
      {destinations.length > 0 && (
        <dl aria-label={t("approvalDestination")} className="space-y-1 text-sm">
          {destinations.map(([name, value]) => (
            <div
              key={name}
              className={cn(
                "gap-x-2",
                inlineChannel
                  ? "text-muted-foreground flex flex-wrap items-baseline text-xs"
                  : "grid @sm:grid-cols-[7rem_minmax(0,1fr)]",
              )}
            >
              <dt className="text-muted-foreground text-xs leading-5 font-medium">
                {name.split(".").map(titleWords).join(" › ")}
              </dt>
              <dd className="min-w-0">
                <Literal text={value} />
              </dd>
            </div>
          ))}
        </dl>
      )}
      {/* A table write in the table's own labels, above the ids it will run with. */}
      <TableCallReadout toolName={toolName} args={args} fallback={fallback} />
      {hasDetails && (
        <button
          type="button"
          onClick={() => setOpen((shown) => !shown)}
          aria-expanded={open}
          data-press-feedback="quiet"
          className="text-muted-foreground hover:bg-muted/45 hover:text-foreground active:bg-muted/60 focus-visible:ring-ring inline-flex min-h-8 items-center gap-1 rounded-md px-2 text-xs font-medium focus-visible:ring-2 focus-visible:outline-none"
        >
          <ChevronRight
            className={cn("size-3.5 transition-transform", open && "rotate-90")}
            aria-hidden
          />
          {t("approvalDetails")}
        </button>
      )}
      {open && (
        <div className="max-h-[min(28dvh,18rem)] scrollbar-thin space-y-2 overflow-y-auto overscroll-contain pr-1">
          {Object.keys(detailFields).length > 0 ? (
            <Fields args={detailFields} channelMessage={channelMessage} />
          ) : (
            <p className="text-muted-foreground text-xs">{t("approvalNoArguments")}</p>
          )}
          <p className="text-muted-foreground font-mono text-xs">{toolName}</p>
        </div>
      )}
    </div>
  );
}
