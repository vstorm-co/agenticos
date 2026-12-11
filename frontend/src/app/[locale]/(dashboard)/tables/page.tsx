"use client";

import { CatalogLoading } from "@/components/states/catalog-loading";

import { useEffect, useRef, useState } from "react";
import { ListFilters } from "@/components/ui/list-filters";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";
import { Plus } from "lucide-react";
import { TableIcon as Table2 } from "@/components/icons/product-icons";

import { useQueryClient } from "@tanstack/react-query";
import { useAuthStore } from "@/stores/auth-store";
import { useTenantGuard, useTenantId } from "@/hooks/use-organizations";
import { useDurableTasks } from "@/hooks/use-durable-tasks";
import { PinnedTableCard } from "@/components/tables/home/pinned-table-card";
import { RecentTables } from "@/components/tables/home/recent-tables";
import { NewTableDialog } from "@/components/tables/home/start-with";
import { PageHits } from "@/components/tables/home/page-hits";
import { ErrorState } from "@/components/states";
import { PageHeader } from "@/components/dashboard/page-header";
import { type CsvStart, CreateTableDialog } from "@/components/tables/create-table-dialog";
import { type CsvPreset, ImportCsvDialog } from "@/components/tables/import-csv-dialog";
import {
  Button,
  ListCard,
  ListCardEmpty,
  PAGE_SIZE,
  PaginationBar,
  SearchInput,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  useDebounced,
} from "@/components/ui";
import { useTablePins, useTableTemplates, useTables, usePermissions } from "@/hooks";
import { useUrlState } from "@/hooks/use-url-state";
import { ROUTES } from "@/lib/constants";
import { qk } from "@/lib/query-keys";
import { Perm } from "@/types/permissions";
import { TABLE_SCOPES, type TableRead, type TableScope } from "@/types/tables";

type Shown = "live" | "all";
const SHOWN: readonly Shown[] = ["live", "all"];

/** The file a table was started from, mapped onto the columns it was created with. */
function presetFor(table: TableRead, csv: CsvStart): CsvPreset {
  return {
    fileName: csv.fileName,
    headers: csv.headers,
    rows: csv.rows,
    mapping: csv.labels.map(
      (label) => table.columns.find((column) => column.label === label)?.id ?? null,
    ),
  };
}

/** `null` lists every table the caller may open. */
function parseScope(value: string | null): TableScope | null {
  return TABLE_SCOPES.find((scope) => scope === value) ?? null;
}

export default function TablesPage() {
  const t = useTranslations("pages.tables");
  const th = useTranslations("pages.tables.home");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(0);
  const search = useDebounced(query);
  // Kept in the URL like the workflows list's status, so a link can open a filter or the archive.
  const [scopeParam, setScopeParam] = useUrlState("scope");
  const scope = parseScope(scopeParam);
  const [shownParam, setShownParam] = useUrlState("show");
  const shown: Shown = shownParam === "all" ? "all" : "live";
  const { tables, total, scopes, isLoading, error, refetch, create } = useTables({
    search,
    includeArchived: shown === "all",
    sort: "last_change",
    scope,
    skip: page * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const { templates } = useTableTemplates();
  const pins = useTablePins();
  const { can } = usePermissions();
  const { boards, ensure } = useDurableTasks();
  const userId = useAuthStore((state) => state.user?.id);
  const tenant = useTenantId();
  const guard = useTenantGuard();
  const queryClient = useQueryClient();
  const attempted = useRef(new Set<string>());
  const ensureBoard = ensure.mutate;
  const canCreate = can(Perm.tablesCreate);
  const myBoard = boards.data?.find(
    (board) => board.scope_kind === "private" && board.scope_id === userId,
  );
  const [chooseOpen, setChooseOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [importing, setImporting] = useState<{ table: TableRead; preset: CsvPreset } | null>(null);
  const router = useRouter();
  const tc = useTranslations("common");

  useEffect(() => {
    if (!tenant || !userId || !canCreate || !boards.isSuccess || !boards.data || error) return;
    if (boards.data.some((board) => board.scope_kind === "private" && board.scope_id === userId))
      return;
    const scope = `${tenant}:${userId}`;
    if (attempted.current.has(scope)) return;
    attempted.current.add(scope);
    ensureBoard({ kind: "private" });
  }, [tenant, userId, canCreate, boards.isSuccess, boards.data, ensureBoard, error]);

  const openTaskBoard = () => {
    if (myBoard) router.push(ROUTES.TABLE_DETAIL(myBoard.table_id));
    else
      ensure.mutate(
        { kind: "private" },
        {
          onSuccess: (board) => {
            if (guard(tenant)) router.push(ROUTES.TABLE_DETAIL(board.table_id));
          },
        },
      );
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col gap-4">
      <PageHeader
        title={t("title")}
        description={t("description")}
        secondaryActions={
          <SearchInput
            className="min-w-0 md:w-72 max-md:[&_input]:h-11"
            value={query}
            onChange={(next) => {
              setQuery(next);
              setPage(0);
            }}
            placeholder={t("searchPlaceholder")}
          />
        }
        actions={
          canCreate && (
            <Button data-tour="tables-new" onClick={() => setChooseOpen(true)}>
              <Plus className="h-4 w-4" /> {t("newTable")}
            </Button>
          )
        }
      />

      <div className="flex min-h-0 flex-1 flex-col gap-6">
        {pins.pinned.length > 0 && !search && (
          <section aria-labelledby="tables-pinned" className="space-y-3">
            <h2
              id="tables-pinned"
              className="text-muted-foreground text-xs font-medium tracking-wide uppercase"
            >
              {th("pinned")}
            </h2>
            <div className="grid grid-cols-1 gap-3 lg:grid-cols-2 xl:grid-cols-3">
              {pins.pinned.map((table) => (
                <PinnedTableCard
                  key={table.id}
                  table={table}
                  onUnpin={() => pins.unpin(table.id)}
                />
              ))}
            </div>
          </section>
        )}

        {search && <PageHits search={search} />}

        <ListCard
          fill
          aria-label={th("recent")}
          title={th("recent")}
          counted={isLoading ? null : t("shownCount", { count: total })}
          controls={
            <ListFilters
              compact
              mobilePopover
              active={Number(shown !== "live") + Number(scope !== null)}
            >
              <Select
                value={scope ?? "all"}
                onValueChange={(value) => {
                  setScopeParam(parseScope(value));
                  setPage(0);
                }}
              >
                <SelectTrigger size="sm" className="w-44" aria-label={th("tabsLabel")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="all">{th("scope.all")}</SelectItem>
                  {TABLE_SCOPES.map((value) => (
                    <SelectItem key={value} value={value}>
                      {th(`scope.${value}`)}
                      {scopes ? ` · ${scopes[value]}` : ""}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <Select
                value={shown}
                onValueChange={(value) => {
                  setShownParam(value === "all" ? "all" : null);
                  setPage(0);
                }}
              >
                <SelectTrigger size="sm" className="w-44" aria-label={t("shownFilter")}>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {SHOWN.map((value) => (
                    <SelectItem key={value} value={value}>
                      {t(`shown.${value}`)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </ListFilters>
          }
          data-tour="tables-catalog"
        >
          {isLoading && tables.length === 0 ? (
            <CatalogLoading kind="resource" />
          ) : error && tables.length === 0 ? (
            <ErrorState cta={{ label: tc("retry"), onClick: () => void refetch() }} />
          ) : tables.length === 0 ? (
            <ListCardEmpty
              onClearFilters={
                search
                  ? () => {
                      setQuery("");
                      setPage(0);
                    }
                  : undefined
              }
              icon={Table2}
              title={
                search ? t("empty.filteredTitle") : scope ? th(`empty.${scope}`) : t("empty.title")
              }
              description={search ? undefined : t("empty.description")}
            />
          ) : (
            <RecentTables
              tables={tables}
              isPinned={pins.isPinned}
              canPin={!pins.isFull && !pins.isSaving}
              onPin={pins.pin}
              onUnpin={pins.unpin}
            />
          )}
          {total > PAGE_SIZE && (
            <div>
              <PaginationBar
                page={page}
                pageSize={PAGE_SIZE}
                total={total}
                isLoading={isLoading}
                onPage={setPage}
              />
            </div>
          )}
        </ListCard>
      </div>

      {canCreate && (
        <NewTableDialog
          open={chooseOpen}
          onOpenChange={setChooseOpen}
          templates={templates}
          onCreated={(table) => {
            setChooseOpen(false);
            void queryClient.invalidateQueries({ queryKey: qk.tables.lists() });
            router.push(ROUTES.TABLE_DETAIL(table.id));
          }}
          onTaskBoard={() => {
            setChooseOpen(false);
            openTaskBoard();
          }}
          onBlank={() => {
            setChooseOpen(false);
            setCreateOpen(true);
          }}
        />
      )}

      <CreateTableDialog
        open={createOpen}
        onOpenChange={setCreateOpen}
        onCreate={(input, csv) =>
          create.mutate(input, {
            onSuccess: (table) => {
              setCreateOpen(false);
              // Started from a file: its rows go in first, with the progress
              // and every row that did not make it in view, then the table.
              if (csv) setImporting({ table, preset: presetFor(table, csv) });
              else router.push(ROUTES.TABLE_DETAIL(table.id));
            },
          })
        }
        isCreating={create.isPending}
        error={create.error}
      />

      {importing && (
        <ImportCsvDialog
          key={importing.table.id}
          tableId={importing.table.id}
          columns={importing.table.columns}
          preset={importing.preset}
          open
          onOpenChange={() => {
            setImporting(null);
            router.push(ROUTES.TABLE_DETAIL(importing.table.id));
          }}
        />
      )}
    </div>
  );
}
