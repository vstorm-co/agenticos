"use client";

import { useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Network, Search } from "lucide-react";
import { useTranslations } from "next-intl";

import { FileViewer } from "@/components/files";
import { Button, IconButton, Input, Skeleton } from "@/components/ui";
import { ListCardEmpty } from "@/components/ui/list-card-empty";
import { useWikiGraph } from "@/hooks/use-wiki-graph";
import { matchesWikiPage } from "@/lib/wiki-areas";
import { bytesKey, textKey, workspaceFileAccess, type FileSource } from "@/lib/workspace-files";
import { WikiAreas } from "./wiki-areas";
import { WikiDiagnostics } from "./wiki-diagnostics";
import { WikiFocus } from "./wiki-focus";

/**
 * How a set of files hangs together: folders as areas with their files inside,
 * and behind each file the ones it is connected to.
 */
export function WorkspaceGraph({
  source,
  renderEditor,
}: {
  source: FileSource;
  renderEditor?: (path: string) => ReactNode;
}) {
  const t = useTranslations("wikiGraph");
  const query = useWikiGraph(source);
  const client = useQueryClient();
  const [search, setSearch] = useState("");
  const [focused, setFocused] = useState<string | null>(null);
  const [opened, setOpened] = useState<string | null>(null);
  // A refresh that fails may have lost access: what was read before goes too.
  const graph = query.error ? undefined : query.data;
  const page = graph?.pages.find((entry) => entry.path === focused);
  const found = graph?.pages.filter((entry) => matchesWikiPage(entry, search)) ?? [];

  const open = async (path: string) => {
    await Promise.all([
      client.invalidateQueries({ queryKey: textKey(source, path) }),
      client.invalidateQueries({ queryKey: bytesKey(source, path) }),
    ]);
    setOpened(path);
  };

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3">
      {page ? (
        <div className="flex min-h-9 flex-wrap items-center gap-2">
          <IconButton aria-label={t("allFiles")} onClick={() => setFocused(null)}>
            <ArrowLeft aria-hidden />
          </IconButton>
          <h2 className="text-muted-foreground min-w-0 flex-1 text-sm">
            {t.rich("connectedTo", {
              file: page.title,
              name: (name) => (
                <span className="text-foreground text-base font-semibold">{name}</span>
              ),
            })}
          </h2>
          {/\.md$/i.test(page.path) && renderEditor?.(page.path)}
          <Button
            variant="outline"
            size="sm"
            className="max-sm:hidden"
            onClick={() => void open(page.path)}
          >
            {t("open")}
          </Button>
        </div>
      ) : (
        graph &&
        graph.pages.length > 0 && (
          <form
            className="flex items-center gap-3"
            onSubmit={(event) => {
              event.preventDefault();
              if (search.trim() && found[0]) setFocused(found[0].path);
            }}
          >
            <div className="relative w-full sm:w-72">
              <Search
                className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2"
                aria-hidden
              />
              <Input
                aria-label={t("search")}
                placeholder={t("search")}
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                className="pl-9"
              />
            </div>
            {found.length === 0 && (
              <p role="status" className="text-muted-foreground text-sm">
                {t("noMatches")}
              </p>
            )}
          </form>
        )
      )}
      {query.error ? (
        <ListCardEmpty
          title={t("failed")}
          error={query.error}
          onRetry={() => void query.refetch()}
        />
      ) : !graph ? (
        <div role="status" className="flex min-h-[26rem] flex-1 items-center justify-center gap-8">
          <span className="sr-only">{t("loading")}</span>
          <Skeleton className="size-64 rounded-full max-sm:size-48" />
          <Skeleton className="size-52 rounded-full max-sm:hidden" />
        </div>
      ) : graph.pages.length === 0 ? (
        <ListCardEmpty icon={Network} title={t("emptyTitle")} description={t("empty")} />
      ) : page ? (
        <WikiFocus
          graph={graph}
          page={page}
          onFocus={setFocused}
          onOpen={(path) => void open(path)}
        />
      ) : (
        <WikiAreas graph={graph} search={search} onOpen={setFocused} />
      )}
      {graph && !page && <WikiDiagnostics graph={graph} />}
      {opened && graph?.files.some((entry) => entry.path === opened && !entry.is_dir) && (
        <FileViewer
          key={opened}
          file={{ name: opened.split("/").at(-1) ?? opened, path: opened }}
          access={workspaceFileAccess(source, opened)}
          onClose={() => setOpened(null)}
        />
      )}
    </div>
  );
}
