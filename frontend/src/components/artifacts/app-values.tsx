"use client";

import { useMemo, useState } from "react";
import { skipToken, useQueries, useQuery } from "@tanstack/react-query";
import { Clipboard, Link2, Snowflake } from "lucide-react";
import MarkdownIt from "markdown-it";
import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { z } from "zod";
import { Button, Input, Label, Spinner } from "@/components/ui";
import { useAllTables, useTable } from "@/hooks/use-tables";
import { publishedTemplate } from "@/lib/artifact-slides-api";
import { getRecord, getTable, queryRecords } from "@/lib/tables-api";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";
import { tableReferenceSource } from "@/lib/app-table-reference";
import type { SlideDeck } from "@/types/artifact-slides";
import { resolveDeck } from "./slide-format";

const pattern = new RegExp(tableReferenceSource, "g");
const maxLinks = 20;
const markdown = new MarkdownIt("commonmark", { html: false }).enable("table");

interface Link {
  token: string;
  table: string;
  record: string;
  column: string;
}
export function readLinks(text: string) {
  const refs = new Map<string, Link>();
  for (const match of text.matchAll(pattern)) {
    const [token, table, record, column] = match;
    if (table && record && column) refs.set(token, { token, table, record, column });
    if (refs.size > maxLinks) break;
  }
  return [...refs.values()];
}

// Never put cell contents in a URL, a code fence (including a Visual), or HTML.
// Match the number of literal tokens in prose to those in the original source.
function plainReferences(text: string) {
  let count = 0;
  for (const block of markdown.parse(text, {})) {
    for (const item of block.children ?? []) {
      if (item.type === "text") count += item.content.match(pattern)?.length ?? 0;
    }
  }
  return count === (text.match(pattern)?.length ?? 0);
}

export function compileValues(
  source: string,
  deck: boolean | SlideDeck,
  values: Map<string, string>,
): string | null {
  if (!values.size) return source;
  if (!deck && !plainReferences(source)) return null;
  try {
    const output = deck
      ? resolveDeck(
          source,
          (text) => text.replace(pattern, (key) => values.get(key) ?? key),
          deck === true ? undefined : deck,
        )
      : source.replace(pattern, (key) => {
          const value = values.get(key);
          // Markdown entities make punctuation from a cell inert, even at a block boundary.
          return value?.replace(/[^\p{L}\p{N} ]/gu, (c) => "&#" + c.codePointAt(0) + ";") ?? key;
        });
    return output.match(pattern) ? null : output;
  } catch (error) {
    if (error instanceof z.ZodError) return null;
    throw error;
  }
}

export function useAppValues(
  text: string,
  deck: SlideDeck | null,
  published?: { id: string; version: string },
) {
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const links = useMemo(() => readLinks(text), [text]);
  // A published working copy retains its table tokens. Comparing that source
  // directly would offer a duplicate publication every time the editor opens.
  const baseline = useQuery({
    queryKey: qk.artifacts.publishedSource(published?.id, org, generation, published?.version),
    queryFn: published && links.length ? () => publishedTemplate(published.id) : skipToken,
    gcTime: 0,
    staleTime: Infinity,
    retry: false,
  });
  const rows = [...new Map(links.map((link) => [link.table + ":" + link.record, link])).values()];
  const results = useQueries({
    queries: rows.map((ref) => ({
      queryKey: qk.tables.linkedRecord(org, generation, ref.table, ref.record),
      queryFn: () => getRecord(ref.table, ref.record),
      gcTime: 0,
      retry: false,
      enabled: links.length <= maxLinks,
      refetchInterval: 10000,
    })),
  });
  const values = new Map<string, string>();
  for (const ref of links) {
    const row = results.find(
      (r) => !r.isError && r.data?.id === ref.record && r.data.table_id === ref.table,
    );
    const v = row?.data?.values[ref.column];
    if (v != null && !Array.isArray(v) && String(v).length <= 2000)
      values.set(ref.token, String(v));
  }
  const ready = !!links.length && links.length === values.size;
  const rendered = ready ? compileValues(text, deck ?? false, values) : null;
  return {
    links,
    values,
    rendered,
    unchanged: baseline.isLoading || baseline.data?.content === rendered,
    resolve: (value: string) => value.replace(pattern, (k) => values.get(k) ?? k),
    pending: results.some((r) => r.isLoading),
  };
}

function ValueLabel({ token }: { token: string }) {
  const ref = readLinks(token)[0];
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const t = useTranslations("appWorkspace");
  const table = useQuery({
    queryKey: qk.tables.linkedName(org, generation, ref?.table),
    queryFn: () => getTable(ref?.table ?? ""),
    enabled: !!ref,
    gcTime: 0,
    retry: false,
  });
  const record = useQuery({
    queryKey: qk.tables.linkedRecord(org, generation, ref?.table, ref?.record),
    queryFn: () => getRecord(ref?.table ?? "", ref?.record ?? ""),
    enabled: !!ref,
    gcTime: 0,
    retry: false,
    staleTime: 10000,
  });
  if (!ref) return null;
  const column = table.data?.columns.find((c) => c.id === ref.column);
  return (
    <dt title={token} className="text-muted-foreground text-xs break-words">
      {table.data?.name || t("table")} · {record.data?.external_id || ref.record.slice(0, 8)} ·{" "}
      {column?.label || t("field") + " " + ref.column.slice(0, 8)}
    </dt>
  );
}

export function ValueList({ values }: { values: Map<string, string> }) {
  return (
    <dl className="divide-border max-h-52 divide-y overflow-y-auto rounded-xl border px-3 text-xs">
      {[...values].map(([token, value]) => (
        <div key={token} className="space-y-1 py-2">
          <ValueLabel token={token} />
          <dd className="font-medium break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const picker = "bg-background h-10 w-full min-w-0 rounded-xl border px-2 text-sm";
export function LinkData({
  slide,
  insert,
  current,
  freeze,
}: {
  slide: boolean;
  insert: (token: string) => void;
  current: ReturnType<typeof useAppValues>;
  freeze: () => void;
}) {
  const t = useTranslations("appWorkspace");
  const common = useTranslations("common");
  const [tableId, setTableId] = useState("");
  const [column, setColumn] = useState("");
  const [record, setRecord] = useState("");
  const [search, setSearch] = useState("");
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const catalog = useAllTables();
  const selected = useTable(tableId || null);
  const records = useQuery({
    queryKey: qk.tables.linkOptions(org, generation, tableId, search),
    queryFn: () => queryRecords(tableId, { limit: 50, search: search.trim() || null }),
    enabled: !!tableId,
    gcTime: 0,
    retry: false,
  });
  const token = "{{table:" + tableId + ":" + record + ":" + column + "}}";
  const cell = records.data?.items.find((r) => r.id === record)?.values[column];
  const available = cell != null && !Array.isArray(cell) && String(cell).length <= 2000;
  async function copy() {
    try {
      await navigator.clipboard.writeText(token);
      toast.success(t("copied"));
    } catch {
      toast.error(t("requestFailed"));
    }
  }
  return (
    <div className="min-w-0 space-y-3">
      {!!current.links.length && (
        <div className="space-y-2 border-b pb-3">
          <Label>{t("currentValues")}</Label>
          {current.pending ? (
            <Spinner />
          ) : current.rendered === null ? (
            <p role="alert">{t("unavailable")}</p>
          ) : (
            <ValueList values={current.values} />
          )}
          <Button size="sm" variant="outline" onClick={freeze} disabled={current.rendered === null}>
            <Snowflake />
            {t("freeze")}
          </Button>
        </div>
      )}
      <Label htmlFor="link-table">{t("table")}</Label>
      <select
        className={picker}
        id="link-table"
        value={tableId}
        onChange={(e) => {
          setTableId(e.target.value);
          setColumn("");
          setSearch("");
          setRecord("");
        }}
      >
        <option value="">—</option>
        {catalog.tables.map((row) => (
          <option key={row.id} value={row.id}>
            {row.name}
          </option>
        ))}
      </select>
      {!!tableId && (
        <>
          <Label htmlFor="link-record">{t("record")}</Label>
          <Input
            aria-label={t("record")}
            value={search}
            placeholder={t("record")}
            onChange={(e) => {
              setSearch(e.target.value);
              setRecord("");
            }}
          />
          <select
            id="link-record"
            className={picker}
            value={record}
            onChange={(e) => setRecord(e.target.value)}
          >
            <option value="">—</option>
            {records.data?.items.map((r) => (
              <option key={r.id} value={r.id}>
                {r.external_id ||
                  Object.values(r.values).find((v) => typeof v === "string" && v) ||
                  r.id}
              </option>
            ))}
          </select>
          <Label htmlFor="link-column">{t("field")}</Label>
          <select
            id="link-column"
            className={picker}
            value={column}
            onChange={(e) => setColumn(e.target.value)}
          >
            <option value="">—</option>
            {selected.table?.columns
              .filter((col) => !col.system)
              .map((col) => (
                <option key={col.id} value={col.id}>
                  {col.label}
                </option>
              ))}
          </select>
          {available && (
            <p className="bg-muted rounded-xl p-3 text-sm break-words">{String(cell)}</p>
          )}
          {slide && <p className="text-muted-foreground text-xs">{t("dataHint")}</p>}
          <div className="flex items-center justify-end gap-2">
            <Button
              size="sm"
              disabled={!available}
              variant={slide ? "default" : "outline"}
              onClick={() => void copy()}
            >
              <Clipboard />
              {common("copy")}
            </Button>
            {!slide && (
              <Button disabled={!available} size="sm" onClick={() => insert(token)}>
                <Link2 />
                {t("insert")}
              </Button>
            )}
          </div>
        </>
      )}
      {(!!catalog.error ||
        !!selected.error ||
        records.isError ||
        (!!record && !!column && !available)) && <p role="alert">{t("unavailable")}</p>}
    </div>
  );
}
