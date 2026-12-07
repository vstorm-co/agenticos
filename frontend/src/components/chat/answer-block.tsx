"use client";

import { useState, type ReactNode } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  Check,
  CheckCircle2,
  Columns3,
  Copy,
  Info,
  ListChecks,
  ListOrdered,
  MessageCircleQuestion,
  OctagonAlert,
  Route,
  Sigma,
} from "lucide-react";
import { useTranslations } from "next-intl";

import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { blockText, type AnswerBlock, type BlockTone } from "@/lib/answer-blocks";
import { cn } from "@/lib/utils";
import { useAnswerInfo, useAnswerSend } from "./answer-context";
import { CitationMark } from "./markdown-extras";
import { LinkFavicon } from "./link-favicon";

/**
 * A block's own text, with its `[n]` citation markers drawn as they are in the
 * prose around it: a block is written inside the answer and cites the same sources.
 */
function Cited({ text }: { text: string }) {
  const t = useTranslations("chat");
  const info = useAnswerInfo();
  const cite = info?.cite;
  if (!cite || !/\[\d{1,3}\]/.test(text)) return <>{text}</>;
  return (
    <>
      {text.split(/(\[\d{1,3}\])/).map((piece, index) => {
        const n = /^\[(\d{1,3})\]$/.exec(piece)?.[1];
        if (n === undefined) return piece;
        const number = Number(n);
        return (
          <CitationMark
            key={index}
            n={number}
            source={info.sources.find((source) => source.index === number)}
            onOpen={() => cite(number)}
            title={t("sourceNumber", { marker: piece })}
          >
            {number}
          </CitationMark>
        );
      })}
    </>
  );
}

/** Framed as a card with a name and actions, or drawn straight into the text. */
export type BlockFrame = "card" | "bare";

const TONE_INK: Record<BlockTone, string> = {
  neutral: "text-foreground",
  positive: "text-success-ink",
  negative: "text-destructive-ink",
  warning: "text-warning-ink",
};

/**
 * One answer block, drawn in the console's own style.
 *
 * `bare` puts it in the text column with no box - hairlines and type do the
 * separating; `card` gives it a named header with Copy, the way a tool's result
 * reads. The data is the same either way, so a person comparing the two sees
 * the frame change and nothing else.
 */
export function AnswerBlockView({ block, frame }: { block: AnswerBlock; frame: BlockFrame }) {
  const t = useTranslations("chat.blocks");
  const body = <BlockBody block={block} frame={frame} />;
  if (frame === "bare" || block.type === "callout" || block.type === "link") {
    return <div className="my-4 first:mt-0 last:mb-0">{body}</div>;
  }
  return (
    <section
      aria-label={t(`name.${block.type}`)}
      className="bg-card border-border my-4 overflow-hidden rounded-xl border first:mt-0 last:mb-0"
    >
      <header className="border-border/60 flex min-h-10 items-center gap-2 border-b px-3.5 text-[13px] font-medium">
        <BlockIcon block={block} />
        <span className="min-w-0 flex-1 truncate">
          {headerOf(block) ?? t(`name.${block.type}`)}
        </span>
        <CopyBlock block={block} />
      </header>
      <div className={cn(block.type === "comparison" || block.type === "choice" ? "" : "p-3.5")}>
        {body}
      </div>
    </section>
  );
}

function headerOf(block: AnswerBlock): string | undefined {
  switch (block.type) {
    case "comparison":
    case "steps":
    case "timeline":
      return block.title;
    case "choice":
      return block.question;
    default:
      return undefined;
  }
}

function BlockIcon({ block }: { block: AnswerBlock }) {
  const Icon =
    block.type === "metrics"
      ? Sigma
      : block.type === "comparison"
        ? Columns3
        : block.type === "steps"
          ? ListOrdered
          : block.type === "timeline"
            ? Route
            : block.type === "choice"
              ? MessageCircleQuestion
              : ListChecks;
  return <Icon className="text-muted-foreground size-4 shrink-0" aria-hidden />;
}

function CopyBlock({ block }: { block: AnswerBlock }) {
  const t = useTranslations("chat.blocks");
  const { copy, copied } = useCopyToClipboard();
  return (
    <button
      type="button"
      onClick={() => void copy(blockText(block))}
      className="text-muted-foreground hover:text-foreground focus-visible:ring-ring inline-flex h-7 items-center gap-1 rounded-md px-2 text-xs font-normal focus-visible:ring-2 focus-visible:outline-none"
    >
      {copied ? (
        <Check className="size-3.5" aria-hidden />
      ) : (
        <Copy className="size-3.5" aria-hidden />
      )}
      {copied ? t("copied") : t("copy")}
    </button>
  );
}

function BlockBody({ block, frame }: { block: AnswerBlock; frame: BlockFrame }) {
  switch (block.type) {
    case "callout":
      return <Callout block={block} />;
    case "metrics":
      return <Metrics block={block} frame={frame} />;
    case "comparison":
      return <Comparison block={block} frame={frame} />;
    case "steps":
      return <Steps block={block} />;
    case "timeline":
      return <Timeline block={block} />;
    case "choice":
      return <Choice block={block} frame={frame} />;
    case "link":
      return <LinkCard block={block} />;
  }
}

type Of<T extends AnswerBlock["type"]> = Extract<AnswerBlock, { type: T }>;

const CALLOUT = {
  info: { icon: Info, box: "bg-foreground/[0.04]", ink: "text-foreground" },
  warning: { icon: AlertTriangle, box: "bg-warning/12", ink: "text-warning-ink" },
  success: { icon: CheckCircle2, box: "bg-success/12", ink: "text-success-ink" },
  danger: { icon: OctagonAlert, box: "bg-destructive/10", ink: "text-destructive-ink" },
} as const;

function Callout({ block }: { block: Of<"callout"> }) {
  const look = CALLOUT[block.tone];
  const Icon = look.icon;
  return (
    <div role="note" className={cn("flex gap-2.5 rounded-xl px-3.5 py-2.5", look.box)}>
      <Icon className={cn("mt-[3px] size-4 shrink-0", look.ink)} aria-hidden />
      <p className="text-[15px] leading-relaxed">
        {block.title && <strong className={cn("font-semibold", look.ink)}>{block.title} </strong>}
        <Cited text={block.text} />
      </p>
    </div>
  );
}

// Literal class names, so Tailwind finds them: one row once the answer is wide.
const ONE_ROW: Record<number, string> = {
  1: "@2xl:grid-cols-1",
  2: "@2xl:grid-cols-2",
  3: "@2xl:grid-cols-3",
  4: "@2xl:grid-cols-4",
};

/**
 * Numbers in two columns where the answer is narrow - a phone, the document
 * panel - and in one row where they fit; five or six make two rows of three.
 * Never three and a lone one.
 */
function Metrics({ block, frame }: { block: Of<"metrics">; frame: BlockFrame }) {
  const oneRow = ONE_ROW[block.items.length];
  return (
    <div className="@container">
      <dl
        className={cn(
          "grid grid-cols-2",
          oneRow ?? "@2xl:grid-cols-3",
          frame === "bare" ? "border-border border-y" : "gap-3",
        )}
      >
        {block.items.map((item, index) => (
          <div
            key={`${item.label}:${index}`}
            className={cn(
              "min-w-0",
              frame === "bare"
                ? cn(
                    "border-border/60 py-3 pr-4",
                    oneRow && "@2xl:[&:not(:first-child)]:border-l @2xl:[&:not(:first-child)]:pl-4",
                  )
                : "bg-muted/50 rounded-lg px-3 py-2.5",
            )}
          >
            <dt className="text-muted-foreground truncate text-xs">{item.label}</dt>
            <dd
              className={cn(
                "font-display mt-0.5 text-2xl leading-tight font-bold tracking-tight tabular-nums",
                TONE_INK[item.tone ?? "neutral"],
              )}
            >
              {item.value}
            </dd>
            {(item.delta || item.note) && (
              <dd className="text-muted-foreground mt-0.5 truncate text-xs tabular-nums">
                <Cited text={[item.delta, item.note].filter(Boolean).join(" · ")} />
              </dd>
            )}
          </div>
        ))}
      </dl>
    </div>
  );
}

/**
 * Options side by side where they fit; on a phone each option is its own card,
 * because four columns of wrapped words read as none.
 */
function Comparison({ block, frame }: { block: Of<"comparison">; frame: BlockFrame }) {
  const t = useTranslations("chat.blocks");
  return (
    <div className="@container overflow-x-auto">
      {frame === "bare" && block.title && (
        <p className="mb-2 text-[15px] font-semibold">{block.title}</p>
      )}
      {/* Inside a block's card the options are rows, not cards within a card. */}
      <ul
        className={cn("@xl:hidden", frame === "card" ? "divide-border/60 divide-y" : "space-y-2")}
      >
        {block.options.map((option, index) => (
          <li
            key={option.name}
            className={cn(
              "px-3.5 py-3",
              frame === "bare" && "rounded-xl border",
              frame === "bare" && (option.recommended ? "border-foreground/30" : "border-border"),
              option.recommended && "bg-foreground/[0.03]",
            )}
          >
            <p className="flex items-baseline justify-between gap-3">
              <span className="text-[15px] font-semibold">{option.name}</span>
              {option.recommended && (
                <span className="text-success-ink shrink-0 text-xs font-medium">
                  {t("recommended")}
                </span>
              )}
            </p>
            <dl className="mt-1.5 space-y-1 text-sm">
              {block.rows.map((row) => (
                <div key={row.label} className="flex gap-3">
                  <dt className="text-muted-foreground w-28 shrink-0 text-xs leading-5">
                    {row.label}
                  </dt>
                  <dd className="min-w-0">
                    <Cited text={row.values[index] ?? ""} />
                  </dd>
                </div>
              ))}
            </dl>
          </li>
        ))}
      </ul>
      <table className="hidden w-full border-collapse text-sm @xl:table">
        <thead>
          <tr>
            <th className="w-[22%]" aria-hidden />
            {block.options.map((option) => (
              <th
                key={option.name}
                scope="col"
                className={cn(
                  "px-3.5 py-2.5 text-left align-bottom font-semibold",
                  option.recommended && "bg-foreground/[0.04]",
                )}
              >
                <span className="block">{option.name}</span>
                {option.recommended && (
                  <span className="text-success-ink text-xs font-medium">{t("recommended")}</span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {block.rows.map((row) => (
            <tr key={row.label} className="border-border/60 border-t">
              <th
                scope="row"
                className="text-muted-foreground px-3.5 py-2.5 text-left text-xs font-medium"
              >
                {row.label}
              </th>
              {block.options.map((option, index) => (
                <td
                  key={option.name}
                  className={cn(
                    "px-3.5 py-2.5 align-top",
                    option.recommended && "bg-foreground/[0.04]",
                  )}
                >
                  <Cited text={row.values[index] ?? ""} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Steps({ block }: { block: Of<"steps"> }) {
  return (
    <div>
      <ol className="space-y-2.5">
        {block.items.map((item, index) => (
          <li key={`${item.title}:${index}`} className="flex gap-3">
            <span
              className={cn(
                "mt-[2px] grid size-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold tabular-nums",
                item.status === "done"
                  ? "bg-success/15 text-success-ink"
                  : item.status === "current"
                    ? "bg-foreground text-background"
                    : "bg-muted text-foreground",
              )}
            >
              {item.status === "done" ? <Check className="size-3" aria-hidden /> : index + 1}
            </span>
            <span className="min-w-0">
              <span className="block text-[15px] leading-6 font-medium">{item.title}</span>
              {item.detail && (
                <span className="text-muted-foreground block text-sm leading-5">
                  <Cited text={item.detail} />
                </span>
              )}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

const TONE_DOT: Record<BlockTone, string> = {
  neutral: "bg-foreground/35",
  positive: "bg-success",
  warning: "bg-warning",
  negative: "bg-destructive",
};

/**
 * Dates on a rail: down the side where the answer is narrow - a phone, a side
 * panel - and across once there is room for every date to sit on one line.
 */
function Timeline({ block }: { block: Of<"timeline"> }) {
  const last = block.items.length - 1;
  return (
    <div className="@container py-1">
      <ol className="grid @xl:auto-cols-fr @xl:grid-flow-col">
        {block.items.map((item, index) => (
          <li
            key={`${item.date}:${index}`}
            className="flex gap-3 @xl:flex-col @xl:gap-2.5 @xl:pr-3"
          >
            <span aria-hidden className="flex flex-col items-center @xl:flex-row">
              <span
                className={cn(
                  "mt-[7px] size-2.5 shrink-0 rounded-full @xl:mt-0",
                  TONE_DOT[item.tone ?? "neutral"],
                )}
              />
              <span
                className={cn(
                  "bg-border mt-1 w-px flex-1 @xl:mt-0 @xl:ml-1.5 @xl:h-px @xl:w-auto",
                  index === last && "invisible",
                )}
              />
            </span>
            <span className={cn("min-w-0", index < last && "pb-3.5 @xl:pb-0")}>
              <span className="block text-sm font-semibold tabular-nums">{item.date}</span>
              <span
                className={cn(
                  "block text-sm leading-5",
                  item.tone === undefined || item.tone === "neutral"
                    ? "text-muted-foreground"
                    : TONE_INK[item.tone],
                )}
              >
                {item.label}
              </span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function Choice({ block, frame }: { block: Of<"choice">; frame: BlockFrame }) {
  const t = useTranslations("chat.blocks");
  const send = useAnswerSend();
  const [picked, setPicked] = useState<number[]>([]);
  const [sent, setSent] = useState(false);
  const toggle = (index: number) =>
    setPicked((current) =>
      block.multiple
        ? current.includes(index)
          ? current.filter((one) => one !== index)
          : [...current, index]
        : [index],
    );
  const submit = () => {
    if (send === null || picked.length === 0) return;
    send(picked.map((index) => block.options[index]!.label).join("; "));
    setSent(true);
  };
  const disabled = sent || send === null;
  const options: ReactNode =
    frame === "bare" ? (
      <div className="flex flex-wrap gap-2">
        {block.options.map((option, index) => (
          <button
            key={option.label}
            type="button"
            aria-pressed={picked.includes(index)}
            disabled={disabled}
            onClick={() => toggle(index)}
            title={option.detail}
            className={cn(
              "focus-visible:ring-ring min-h-9 rounded-full border px-3.5 text-sm font-medium transition-colors focus-visible:ring-2 focus-visible:outline-none disabled:opacity-60",
              picked.includes(index)
                ? "bg-primary text-primary-foreground border-primary"
                : "bg-card border-border hover:bg-muted",
            )}
          >
            {option.label}
          </button>
        ))}
      </div>
    ) : (
      <div role="group" className="divide-border/60 divide-y">
        {block.options.map((option, index) => (
          <button
            key={option.label}
            type="button"
            aria-pressed={picked.includes(index)}
            disabled={disabled}
            onClick={() => toggle(index)}
            className={cn(
              "focus-visible:ring-ring flex w-full items-start gap-3 px-3.5 py-2.5 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset disabled:opacity-60",
              picked.includes(index) ? "bg-muted/60" : "hover:bg-muted/40",
            )}
          >
            <span
              aria-hidden
              className={cn(
                "border-foreground mt-[3px] grid size-4 shrink-0 place-items-center border-[1.5px]",
                block.multiple ? "rounded" : "rounded-full",
              )}
            >
              {picked.includes(index) && (
                <span
                  className={cn(
                    "bg-foreground size-2",
                    block.multiple ? "rounded-sm" : "rounded-full",
                  )}
                />
              )}
            </span>
            <span className="min-w-0">
              <span className="block text-sm font-medium">{option.label}</span>
              {option.detail && (
                <span className="text-muted-foreground block text-xs leading-5">
                  {option.detail}
                </span>
              )}
            </span>
          </button>
        ))}
      </div>
    );
  return (
    <div className={cn("space-y-2.5", frame === "card" && "pb-3")}>
      {frame === "bare" && <p className="text-[15px] font-semibold">{block.question}</p>}
      {options}
      {/* A shared or read-only chat shows the question; only its own reader answers it. */}
      {send !== null && (
        <div className={cn("flex items-center gap-2", frame === "card" && "px-3.5")}>
          <button
            type="button"
            onClick={submit}
            disabled={disabled || picked.length === 0}
            className="bg-primary text-primary-foreground hover:bg-primary-hover focus-visible:ring-ring min-h-9 rounded-full px-4 text-sm font-medium focus-visible:ring-2 focus-visible:outline-none disabled:opacity-50"
          >
            {sent ? t("sent") : t("send")}
          </button>
          <span className="text-muted-foreground text-xs">
            {block.multiple ? t("pickAny") : t("pickOne")}
          </span>
        </div>
      )}
    </div>
  );
}

function LinkCard({ block }: { block: Of<"link"> }) {
  return (
    <a
      href={block.url}
      target="_blank"
      rel="noopener noreferrer"
      className="bg-card border-border hover:border-foreground/25 group flex max-w-xl gap-3 rounded-xl border p-3.5 transition-colors"
    >
      <span className="bg-muted grid size-9 shrink-0 place-items-center rounded-lg">
        <LinkFavicon url={block.url} className="size-4" />
      </span>
      <span className="min-w-0 flex-1">
        <span className="flex items-center gap-1 text-sm font-semibold">
          <span className="truncate">{block.title}</span>
          <ArrowUpRight
            className="text-muted-foreground group-hover:text-foreground size-3.5 shrink-0"
            aria-hidden
          />
        </span>
        <span className="text-muted-foreground block truncate text-xs">
          {new URL(block.url).host}
        </span>
        {block.description && (
          <span className="mt-1.5 block text-sm leading-5">
            <Cited text={block.description} />
          </span>
        )}
        {block.facts && block.facts.length > 0 && (
          <span className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
            {block.facts.map((fact) => (
              <span key={fact.label}>
                <span className="text-muted-foreground">{fact.label} </span>
                <span className="font-medium">{fact.value}</span>
              </span>
            ))}
          </span>
        )}
      </span>
    </a>
  );
}

/** While a block's JSON is still arriving: its place, not its source. */
export function PendingBlock() {
  const t = useTranslations("chat.blocks");
  return (
    <div className="text-muted-foreground bg-muted/40 my-4 flex h-16 items-center justify-center rounded-xl text-xs">
      <span className="shimmer-text">{t("drawing")}</span>
    </div>
  );
}
