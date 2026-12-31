"use client";

import type { CSSProperties } from "react";
import { useTranslations } from "next-intl";

import { FileIcon } from "@/components/files";
import { ResourceCard, TextPeek } from "@/components/ui";
import { PreviewBand } from "@/components/ui/preview-band";
import { RESOURCE_CARD_TRIGGER } from "@/components/ui/resource-card";
import { cn } from "@/lib/utils";
import { wikiFolder, wikiTints } from "@/lib/wiki-areas";
import type { WikiGraph, WikiPage } from "@/lib/wiki-graph";

/** One size for every card, so the lines between them need no measuring. */
const CARD = 192;
const GAP = 20;
const STEP = CARD + GAP;

/** One file in the middle: what mentions it on the left, what it uses on the right. */
export function WikiFocus({
  graph,
  page,
  onFocus,
  onOpen,
}: {
  graph: WikiGraph;
  page: WikiPage;
  onFocus: (path: string) => void;
  onOpen: (path: string) => void;
}) {
  const t = useTranslations("wikiGraph");
  const tints = wikiTints(graph.pages);
  const byPath = new Map(graph.pages.map((entry) => [entry.path, entry]));
  const files = (side: "source" | "target", reason: string) =>
    graph.edges.flatMap((edge) => {
      const other = byPath.get(edge[side === "source" ? "source" : "target"]);
      return edge[side === "source" ? "target" : "source"] === page.path && other
        ? [{ page: other, reason: edge.quote || reason }]
        : [];
    });
  const before = files("source", t("mentionsIt"));
  const after = files("target", t("usedHere"));
  const broken = graph.unresolved.filter((link) => link.source === page.path);
  const rows = Math.max(before.length, after.length, 1);
  const height = rows * STEP - GAP;
  // Beside a long list the file stays near the top, where the page opens.
  const middle = Math.min(height / 2, STEP * 1.5);
  const centres = (count: number) => {
    const top = Math.max(0, middle - (count * STEP - GAP) / 2);
    return Array.from({ length: count }, (_, index) => top + index * STEP + CARD / 2);
  };
  const card = (entry: WikiPage, reason: string, open: (path: string) => void) => (
    <FileCard
      page={entry}
      reason={reason}
      tint={tints.get(wikiFolder(entry.path)) as string}
      onClick={() => open(entry.path)}
    />
  );
  const side = (label: string, entries: typeof before, className: string) => (
    <section
      aria-label={label}
      className={cn("lg:pt-(--top)", entries.length === 0 && "max-lg:hidden", className)}
      style={
        { "--top": `${(centres(entries.length)[0] ?? CARD / 2) - CARD / 2}px` } as CSSProperties
      }
    >
      <h3 className="text-muted-foreground mb-2 text-sm lg:sr-only">{label}</h3>
      <ul className="flex flex-col" style={{ gap: GAP }}>
        {entries.map((entry) => (
          <li key={entry.page.path}>{card(entry.page, entry.reason, onFocus)}</li>
        ))}
      </ul>
    </section>
  );

  return (
    <div className="min-h-0 flex-1 overflow-y-auto pb-4">
      <div className="mx-auto grid w-full max-w-5xl gap-6 px-0.5 lg:grid-cols-[minmax(0,15rem)_minmax(3rem,1fr)_minmax(0,15rem)_minmax(3rem,1fr)_minmax(0,15rem)] lg:gap-0">
        {side(t("mentionedIn"), before, "max-lg:order-2")}
        <Connectors height={height} from={centres(before.length)} to={[middle]} />
        <div
          className="max-lg:order-1 lg:pt-(--top)"
          style={{ "--top": `${middle - CARD / 2}px` } as CSSProperties}
        >
          {card(page, before.length + after.length === 0 ? t("noLinks") : t("open"), onOpen)}
        </div>
        <Connectors height={height} from={[middle]} to={centres(after.length)} />
        {side(t("uses"), after, "max-lg:order-3")}
      </div>
      {broken.length > 0 && (
        <section className="text-muted-foreground mx-auto mt-8 w-full max-w-5xl text-sm">
          <h3 className="text-foreground font-medium">{t("unresolved")}</h3>
          <ul className="mt-1 space-y-1 break-words">
            {broken.map((link) => (
              <li key={link.target}>{t(link.reason, { target: link.target })}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Connectors({ height, from, to }: { height: number; from: number[]; to: number[] }) {
  return (
    <svg
      aria-hidden
      viewBox={`0 0 100 ${height}`}
      preserveAspectRatio="none"
      className="w-full max-lg:hidden"
      style={{ height }}
    >
      {from.flatMap((a) =>
        to.map((b) => (
          <path
            key={`${a}-${b}`}
            d={`M 0 ${a} C 50 ${a} 50 ${b} 100 ${b}`}
            fill="none"
            vectorEffect="non-scaling-stroke"
            strokeWidth={1.25}
            className="stroke-muted-foreground/50"
          />
        )),
      )}
    </svg>
  );
}

function FileCard({
  page,
  reason,
  tint,
  onClick,
}: {
  page: WikiPage;
  reason: string;
  tint: string;
  onClick: () => void;
}) {
  return (
    <ResourceCard
      className="min-h-0 p-4 lg:h-(--card)"
      style={{ "--card": `${CARD}px` } as CSSProperties}
    >
      <button type="button" title={page.path} onClick={onClick} className={RESOURCE_CARD_TRIGGER}>
        <PreviewBand tint={tint} className="-mx-4 -mt-4 mb-3 h-24 self-stretch">
          <span
            aria-hidden
            className="bg-card ring-foreground/6 absolute inset-x-6 top-4 bottom-0 block overflow-hidden rounded-t-lg ring-1"
          >
            {page.excerpt ? (
              <span className="block px-3 py-2.5">
                <TextPeek source={page.excerpt} />
              </span>
            ) : (
              <span className="flex h-full items-center justify-center">
                <FileIcon name={page.path} className="text-muted-foreground size-7" />
              </span>
            )}
          </span>
        </PreviewBand>
        <span className="text-foreground w-full truncate font-semibold">{page.title}</span>
        <span className="text-muted-foreground mt-0.5 line-clamp-2 text-xs leading-4">
          {reason}
        </span>
      </button>
    </ResourceCard>
  );
}
