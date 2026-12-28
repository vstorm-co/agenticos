"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useFormatter, useTranslations } from "next-intl";
import { Spinner } from "@/components/ui";
import type { Draft } from "@/hooks/use-app-workspace";
import { apiClient } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { useAuthStore, useOrgStore } from "@/stores";

interface Change {
  author: string;
  created_at: string;
  published: boolean;
  revision: number;
}

export function changedText(before: string, after: string) {
  let start = 0,
    end = 0;
  const limit = Math.min(before.length, after.length);
  while (start < limit && before[start] === after[start]) start++;
  while (end < limit - start && before[before.length - end - 1] === after[after.length - end - 1])
    end++;
  return [before.slice(start, before.length - end), after.slice(start, after.length - end)];
}

export function AppHistory({ id, revision }: { id: string; revision: number }) {
  const org = useOrgStore((s) => s.activeOrgId);
  const generation = useAuthStore((s) => s.sessionGeneration);
  const t = useTranslations("appWorkspace");
  const format = useFormatter();
  const path = "/apps/" + id + "/revisions";
  const [open, setOpen] = useState<number | null>(null);
  const list = useQuery({
    queryKey: qk.artifacts.history(id, org, generation, revision),
    queryFn: () => apiClient.get<Change[]>(path, { organizationId: org }),
    gcTime: 0,
    retry: false,
  });
  const previous = list.data?.find((row) => row.revision === (open ?? 0) - 1);
  const result = useQuery({
    queryKey: qk.artifacts.changes(id, org, generation, open, previous?.revision),
    enabled: open !== null,
    queryFn: async () => {
      const read = (index: number) =>
        apiClient.get<Draft>(path + "/" + index, { organizationId: org });
      const [before, after] = await Promise.all([
        previous ? read(previous.revision) : null,
        read(open ?? 0),
      ]);
      return changedText(before?.content ?? "", after.content);
    },
    gcTime: 0,
    retry: false,
  });
  if (list.isLoading) return <Spinner />;
  if (list.isError) return <p role="alert">{t("requestFailed")}</p>;
  if (!list.data?.length) return <p>{t("noChanges")}</p>;
  return (
    <div className="divide-border max-h-[60dvh] divide-y overflow-y-auto">
      {list.data.map((row) => (
        <div key={row.revision}>
          <button
            type="button"
            className="hover:bg-muted flex w-full flex-wrap items-center gap-2 rounded-lg px-2 py-3 text-start text-sm"
            aria-expanded={open === row.revision}
            onClick={() => setOpen(open === row.revision ? null : row.revision)}
          >
            <span className="text-muted-foreground font-mono text-xs">#{row.revision}</span>
            <strong className="font-medium">{row.author || t("anonymous")}</strong>
            <span className="text-muted-foreground text-xs">
              {t(row.published ? "latest" : "draft")}
            </span>
            <span className="text-muted-foreground ms-auto text-xs">
              {format.dateTime(new Date(row.created_at), {
                day: "numeric",
                month: "short",
                hour: "numeric",
                minute: "2-digit",
                second: "2-digit",
              })}
            </span>
          </button>
          {open === row.revision &&
            (result.isError ? (
              <p role="alert">{t("requestFailed")}</p>
            ) : !result.data ? (
              <Spinner />
            ) : (
              <div className="max-h-64 space-y-3 overflow-y-auto p-2 text-sm">
                {result.data.map((line, i) => (
                  <div key={i}>
                    <p className="text-muted-foreground text-xs">{t(i ? "after" : "before")}</p>
                    <pre className="mt-1 [overflow-wrap:anywhere] whitespace-pre-wrap">
                      {line || "—"}
                    </pre>
                  </div>
                ))}
              </div>
            ))}
        </div>
      ))}
    </div>
  );
}
