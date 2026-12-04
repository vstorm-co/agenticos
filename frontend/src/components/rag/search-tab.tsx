"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useTranslations } from "next-intl";
import { highlightSegments } from "@/lib/search-highlight";
import { Database, Search } from "lucide-react";

import {
  Badge,
  Button,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Skeleton,
} from "@/components/ui";
import { FileIcon } from "@/components/files";
import { SourceViewer, type CitedFile } from "@/components/kb/source-viewer";
import { EmptyState, ErrorState, LoadingState } from "@/components/states";
import { useChanged } from "@/hooks/use-changed";
import { ROUTES } from "@/lib/constants";
import { searchDocuments, type RAGSearchResult } from "@/lib/rag-api";
import { useOrgStore } from "@/stores";
import type { KnowledgeBase } from "@/types";

const ALL_BASES = "__all__";
const RESULT_LIMIT = 10;

type SearchStatus = "idle" | "searching" | "done" | "error";

interface SearchTabProps {
  /** The knowledge bases the caller can read; the search scope options. */
  kbs: KnowledgeBase[];
  onCreate?: () => void;
  loading?: boolean;
}

/**
 * Semantic search across the caller's knowledge bases.
 *
 * The scope defaults to every readable base because "where did the agent get
 * that" rarely comes with a collection name attached. Each result carries the
 * base it came from, its source document, page and score - enough for a human
 * to judge the chunk without opening anything.
 */
export function SearchTab({ kbs, onCreate, loading = false }: SearchTabProps) {
  const t = useTranslations("rag.search");
  const tKb = useTranslations("pages.kb");
  const orgId = useOrgStore((state) => state.activeOrgId) ?? "";
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState<string>(ALL_BASES);
  const [results, setResults] = useState<RAGSearchResult[]>([]);
  // The query the shown results answer, not what is being typed now.
  const [answered, setAnswered] = useState("");
  const [status, setStatus] = useState<SearchStatus>("idle");
  const [tookMs, setTookMs] = useState(0);
  const [opened, setOpened] = useState<CitedFile | null>(null);

  // Results from one organization mean nothing inside the next; a scope picked
  // there may not even exist here.
  if (useChanged(orgId)) {
    setQuery("");
    setScope(ALL_BASES);
    setResults([]);
    setStatus("idle");
    setOpened(null);
  }

  // Several bases may share one physical collection, so names are deduplicated on
  // the way out and a result maps back to the first base claiming its collection.
  const collectionNames = (selected: string): string[] => {
    const chosen = selected === ALL_BASES ? kbs : kbs.filter((kb) => kb.id === selected);
    return [...new Set(chosen.map((kb) => kb.collection_name))];
  };
  const baseFor = (collection: unknown): KnowledgeBase | undefined =>
    kbs.find((kb) => kb.collection_name === collection);

  // One request per current question. Changing the question or scope cancels
  // it; identity checks also reject late responses from transports that finish anyway.
  const searching = useRef<AbortController | null>(null);
  useEffect(
    () => () => {
      searching.current?.abort();
      searching.current = null;
    },
    [orgId],
  );

  const resetSearch = () => {
    searching.current?.abort();
    searching.current = null;
    setResults([]);
    setStatus("idle");
    setOpened(null);
  };

  const runSearch = async () => {
    const trimmed = query.trim();
    const names = collectionNames(scope);
    if (loading || !trimmed || names.length === 0 || searching.current) return;
    const startedIn = orgId;
    const controller = new AbortController();
    searching.current = controller;
    setStatus("searching");
    const startedAt = performance.now();
    try {
      const data = await searchDocuments(
        {
          query: trimmed,
          collection_names: names,
          limit: RESULT_LIMIT,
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

  return (
    <div
      aria-busy={loading}
      className="border-border bg-card flex flex-1 flex-col gap-4 rounded-xl border p-4"
    >
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void runSearch();
        }}
      >
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input
            placeholder={t("placeholder")}
            aria-label={t("queryLabel")}
            value={query}
            onChange={(e) => {
              resetSearch();
              setQuery(e.target.value);
            }}
            className="rounded-xl"
          />
          <div className="flex gap-2">
            <Select
              disabled={loading || kbs.length === 0}
              value={scope}
              onValueChange={(next) => {
                if (next !== scope) {
                  resetSearch();
                  setScope(next);
                }
              }}
            >
              <SelectTrigger className="w-full rounded-xl sm:w-56" aria-label={t("scopeLabel")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={ALL_BASES}>{t("allBases")}</SelectItem>
                {kbs.map((kb) => (
                  <SelectItem key={kb.id} value={kb.id}>
                    {kb.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button
              type="submit"
              disabled={loading || kbs.length === 0 || status === "searching" || !query.trim()}
              className="rounded-xl"
            >
              <Search className="mr-2 h-4 w-4" />
              {status === "searching" ? t("searching") : t("button")}
            </Button>
          </div>
        </div>
      </form>

      {loading && <LoadingState variant="pending" />}
      {!loading && kbs.length === 0 && (
        <EmptyState
          icon={Database}
          title={t("noBasesTitle")}
          description={t("noBases")}
          cta={onCreate ? { label: tKb("newKnowledgeBase"), onClick: onCreate } : undefined}
          className="flex-1 border-0 bg-transparent"
        />
      )}
      {!loading && kbs.length > 0 && status === "idle" && (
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
            const source = baseFor(result.metadata?.collection);
            return (
              <div key={i} className="py-4 first:pt-0">
                <div className="mb-2 flex flex-wrap items-center gap-2">
                  {source && typeof result.metadata?.filename === "string" ? (
                    <button
                      type="button"
                      onClick={() =>
                        setOpened({ kbId: source.id, filename: String(result.metadata.filename) })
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
                  {source && (
                    <Link
                      href={ROUTES.RAG_DETAIL(source.id)}
                      className="text-muted-foreground hover:text-foreground inline-flex items-center gap-1 text-xs font-medium"
                    >
                      <Database className="h-3 w-3" />
                      {source.name}
                    </Link>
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
