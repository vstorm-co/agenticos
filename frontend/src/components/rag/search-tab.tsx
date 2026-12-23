"use client";

import { useEffect, useRef, useState } from "react";
import { useTranslations } from "next-intl";
import { highlightSegments } from "@/lib/search-highlight";
import { ChevronDown, Layers, Search } from "lucide-react";

import { Badge, badgeVariants, Button, Input, Skeleton } from "@/components/ui";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { FileIcon } from "@/components/files";
import { SourceViewer, type CitedFile } from "@/components/kb/source-viewer";
import { EmptyState, ErrorState } from "@/components/states";
import { useChanged } from "@/hooks/use-changed";
import { searchDocuments, type RAGSearchResult } from "@/lib/rag-api";
import { cn } from "@/lib/utils";
import { useOrgStore } from "@/stores";

/** What an agent asks for unless it is set up otherwise, and the most it can be set up for. */
const AGENT_DEFAULT = 5;
const MOST_PASSAGES = 50;

/** One version of one document, as an agent names it when it searches there. */
interface Version {
  document: string;
  edition: string;
}

type SearchStatus = "idle" | "searching" | "done" | "error";

/** The older versions a result's document has, each a way to ask the question there. */
function OlderVersions({
  older,
  onPick,
}: {
  older: NonNullable<RAGSearchResult["older_editions"]>;
  onPick: (version: Version) => void;
}) {
  const t = useTranslations("editions");
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className={cn(
            badgeVariants({ variant: "outline" }),
            "touch:min-h-10 hover:bg-muted gap-1.5",
          )}
          title={t("olderNotRead")}
        >
          <Layers className="size-3" aria-hidden />
          {t("olderCount", { count: older.editions.length })}
          <ChevronDown className="size-3" aria-hidden />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-72 overflow-y-auto">
        <DropdownMenuLabel>{t("searchInVersion")}</DropdownMenuLabel>
        {older.editions.map((edition) => (
          <DropdownMenuItem
            key={edition}
            onSelect={() => onPick({ document: older.document, edition })}
          >
            {edition}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/**
 * Semantic search in one knowledge base, as an agent bound to it would search.
 *
 * Each result carries its source document, page and score - enough to judge the
 * chunk without opening anything - and opens the document it came from.
 */
export function KBSearchTab({ kbId, collectionName }: { kbId: string; collectionName: string }) {
  const t = useTranslations("rag.search");
  const tVersions = useTranslations("editions");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<RAGSearchResult[]>([]);
  // The query the shown results answer, not what is being typed now.
  const [answered, setAnswered] = useState("");
  const [status, setStatus] = useState<SearchStatus>("idle");
  const [tookMs, setTookMs] = useState(0);
  const [opened, setOpened] = useState<CitedFile | null>(null);
  /** As typed; what is asked for is `passages`. */
  const [limit, setLimit] = useState(String(AGENT_DEFAULT));
  const typed = limit.trim() === "" ? AGENT_DEFAULT : Math.trunc(Number(limit));
  const passages = Math.min(MOST_PASSAGES, Math.max(1, typed));
  /** Searched instead of every current version, until it is taken off again. */
  const [version, setVersion] = useState<Version | null>(null);

  // Results from one organization, or one base, mean nothing in the next.
  const moved = useChanged(`${orgId}/${kbId}`);
  if (moved) {
    setQuery("");
    setResults([]);
    setStatus("idle");
    setOpened(null);
    setVersion(null);
  }

  // One request per current question. Changing the question cancels it; identity
  // checks also reject late responses from transports that finish anyway.
  const searching = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      searching.current?.abort();
      searching.current = null;
    },
    [orgId, kbId],
  );

  const resetSearch = () => {
    searching.current?.abort();
    searching.current = null;
    setResults([]);
    setStatus("idle");
    setOpened(null);
  };

  const runSearch = async (within = version) => {
    const trimmed = query.trim();
    if (!trimmed || searching.current) return;
    const startedIn = orgId;
    const controller = new AbortController();
    searching.current = controller;
    setStatus("searching");
    const startedAt = performance.now();
    try {
      const data = await searchDocuments(
        {
          query: trimmed,
          collection_names: [collectionName],
          limit: passages,
          ...within,
        },
        controller.signal,
      );
      // An answer that lands after an organization switch describes documents
      // the active tenant does not have.
      if (
        searching.current !== controller ||
        (useOrgStore.getState().activeOrgId ?? "") !== startedIn
      )
        return;
      setResults(data.results);
      setAnswered(trimmed);
      setTookMs(Math.round(performance.now() - startedAt));
      setStatus("done");
    } catch {
      if (
        searching.current !== controller ||
        (useOrgStore.getState().activeOrgId ?? "") !== startedIn
      )
        return;
      setResults([]);
      setStatus("error");
    } finally {
      if (searching.current === controller) searching.current = null;
    }
  };

  /** Ask the same question again, in one version or in the current ones. */
  const askWithin = (next: Version | null) => {
    resetSearch();
    setVersion(next);
    void runSearch(next);
  };

  return (
    <div
      className="border-border bg-card flex flex-1 flex-col gap-4 rounded-xl border p-4"
      data-tour="kb-search"
    >
      <form
        // A number out of range is put right below rather than refused.
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          setLimit(String(passages));
          void runSearch();
        }}
      >
        <div className="flex items-center gap-2">
          <Input
            placeholder={t("placeholder")}
            aria-label={t("queryLabel")}
            value={query}
            onChange={(e) => {
              resetSearch();
              setQuery(e.target.value);
            }}
            className="min-w-0 rounded-xl max-md:h-11"
          />
          <label
            className="text-muted-foreground flex shrink-0 items-center gap-2 text-sm"
            title={tVersions("passagesHint", { most: MOST_PASSAGES })}
          >
            <span className="max-md:sr-only">{tVersions("passages")}</span>
            <Input
              type="number"
              inputMode="numeric"
              min={1}
              max={MOST_PASSAGES}
              className="w-20 rounded-xl max-md:h-11"
              value={limit}
              onChange={(event) => setLimit(event.target.value)}
              onBlur={() => setLimit(String(passages))}
            />
          </label>
          <Button
            type="submit"
            disabled={status === "searching" || !query.trim()}
            className="h-10 shrink-0 rounded-xl max-md:size-11 max-md:p-0"
          >
            <Search className="size-4" />
            <span className="max-md:sr-only">
              {status === "searching" ? t("searching") : t("button")}
            </span>
          </Button>
        </div>
      </form>

      {version && (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <Badge variant="secondary" className="max-w-full gap-1.5">
            <Layers className="size-3 shrink-0" aria-hidden />
            <span className="truncate">{tVersions("searchingVersion", { ...version })}</span>
          </Badge>
          <Button
            type="button"
            variant="link"
            size="sm"
            className="touch:min-h-10 h-auto p-0"
            onClick={() => askWithin(null)}
          >
            {tVersions("backToCurrent")}
          </Button>
          <p className="text-muted-foreground text-xs">{tVersions("asAnAgentHint")}</p>
        </div>
      )}

      {status === "idle" && (
        <EmptyState
          icon={Search}
          title={t("idleTitle")}
          description={t("idleDescription")}
          className="flex-1 border-0 bg-transparent"
        />
      )}

      {status === "searching" && (
        <div className="divide-y" role="status" aria-label={t("searching")}>
          {[0, 1, 2].map((index) => (
            <div key={index} className="space-y-3 py-4 first:pt-0">
              <Skeleton className="h-4 w-40 max-w-full" />
              <Skeleton className="h-3 w-full" />
              <Skeleton className="h-3 w-3/4" />
            </div>
          ))}
        </div>
      )}

      {/* A failed search and an empty answer are different facts, and only one
          of them should suggest rephrasing the query. */}
      {status === "error" && (
        <ErrorState
          title={t("failedTitle")}
          description={t("failedDescription")}
          cta={{ label: t("retry"), onClick: () => void runSearch() }}
        />
      )}

      {status === "done" && (
        <p className="text-muted-foreground text-xs" role="status">
          {t("resultCount", { count: results.length, ms: tookMs })}
        </p>
      )}

      {status === "done" && results.length === 0 && (
        <EmptyState
          icon={Search}
          title={t("noResults")}
          description={t("noResultsHint")}
          className="flex-1 border-0 bg-transparent"
        />
      )}

      {status === "done" && results.length > 0 && (
        // Rows divided by rules rather than boxed: the tab is already a card,
        // and a card per result inside it was a box in a box.
        <div className="divide-y">
          {results.map((result, i) => {
            return (
              <div key={i} className="py-4 first:pt-0">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  {typeof result.metadata?.filename === "string" ? (
                    <button
                      type="button"
                      onClick={() =>
                        setOpened({ kbId, filename: String(result.metadata.filename) })
                      }
                      title={t("openFile", { name: String(result.metadata.filename) })}
                      className="text-foreground decoration-foreground/30 hover:decoration-foreground inline-flex items-center gap-1.5 text-xs font-medium underline underline-offset-2"
                    >
                      <FileIcon
                        name={String(result.metadata.filename)}
                        className="h-3.5 w-3.5 shrink-0"
                      />
                      {String(result.metadata.filename)}
                    </button>
                  ) : (
                    <span className="text-foreground inline-flex items-center gap-1.5 text-xs font-medium">
                      <FileIcon
                        name={String(result.metadata?.filename ?? "?")}
                        className="text-muted-foreground size-4"
                      />
                      {String(result.metadata?.filename ?? "?")}
                    </span>
                  )}
                  {result.page != null && (
                    <Badge variant="outline" className="font-mono text-xs">
                      {t("page", { page: String(result.page) })}
                    </Badge>
                  )}
                  {result.older_editions && (
                    <OlderVersions
                      older={result.older_editions}
                      onPick={(picked) => askWithin(picked)}
                    />
                  )}
                  <Badge variant="secondary" className="ml-auto font-mono text-xs">
                    {result.score.toFixed(3)}
                  </Badge>
                </div>
                <p className="text-muted-foreground text-sm leading-relaxed">
                  {highlightSegments(result.content, answered).map((segment, index) =>
                    segment.match ? (
                      <mark
                        key={index}
                        className="text-foreground rounded-sm bg-amber-200/70 px-0.5 dark:bg-amber-400/30"
                      >
                        {segment.text}
                      </mark>
                    ) : (
                      segment.text
                    ),
                  )}
                </p>
              </div>
            );
          })}
        </div>
      )}
      {opened && <SourceViewer cited={opened} onClose={() => setOpened(null)} />}
    </div>
  );
}
