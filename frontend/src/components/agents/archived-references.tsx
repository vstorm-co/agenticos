"use client";

import { Archive } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import { Button } from "@/components/ui";
import type { AgentSpec } from "@/types/agents";
import { useKBArchive, useKBCanRestore } from "@/hooks/use-kb-archive";

type Base = { id: string; name: string; archived_at?: string | null };

/** The bound knowledge bases that are archived, in the order the spec binds them. */
export function archivedBindings(spec: Pick<AgentSpec, "collection_ids">, bases: Base[]): Base[] {
  const archived = new Map(bases.filter((kb) => kb.archived_at).map((kb) => [kb.id, kb]));
  return spec.collection_ids.flatMap((id) => archived.get(id) ?? []);
}

/**
 * One line per bound knowledge base that is archived: the agent keeps the binding
 * and skips the base, so a restore takes effect on its next run, without a publish.
 *
 * Restore is offered to whoever may write to that base; Unbind to whoever may edit
 * the agent, and it takes the id out of the draft.
 */
export function ArchivedReferences({
  spec,
  collections,
  onUnbind,
  canUnbind,
}: {
  spec: AgentSpec;
  collections: Base[];
  onUnbind: (changes: Partial<AgentSpec>) => void;
  canUnbind: boolean;
}) {
  const archived = archivedBindings(spec, collections);
  if (archived.length === 0) return null;
  return (
    <div
      role="status"
      className="space-y-2 rounded-xl border border-amber-500/40 bg-amber-500/5 px-4 py-3 text-sm"
    >
      {archived.map((kb) => (
        <ArchivedBinding
          key={kb.id}
          kb={kb}
          onUnbind={
            canUnbind
              ? () => onUnbind({ collection_ids: spec.collection_ids.filter((id) => id !== kb.id) })
              : undefined
          }
        />
      ))}
    </div>
  );
}

function ArchivedBinding({ kb, onUnbind }: { kb: Base; onUnbind?: () => void }) {
  const t = useTranslations("agents.archivedBinding");
  const mayRestore = useKBCanRestore(kb.id);
  const { restore } = useKBArchive();
  return (
    <div className="flex flex-wrap items-center gap-3">
      <Archive className="h-4 w-4 shrink-0 text-amber-600" aria-hidden />
      <span className="min-w-0 flex-1">{t("notice", { name: kb.name })}</span>
      {mayRestore && (
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={restore.isPending}
          onClick={() => restore.mutate(kb.id)}
        >
          {t("restore")}
        </Button>
      )}
      {onUnbind && (
        <Button type="button" size="sm" variant="outline" onClick={onUnbind}>
          {t("unbind")}
        </Button>
      )}
    </div>
  );
}

/** For the publish dialog: publishing is allowed, and says which bases the agent skips. */
export function ArchivedBindingsNote({
  spec,
  collections,
}: {
  spec: Pick<AgentSpec, "collection_ids">;
  collections: Base[];
}) {
  const t = useTranslations("agents.archivedBinding");
  const locale = useLocale();
  const archived = archivedBindings(spec, collections);
  if (archived.length === 0) return null;
  const names = new Intl.ListFormat(locale).format(archived.map((kb) => kb.name));
  return (
    <p className="text-sm text-amber-700 dark:text-amber-400">
      {t("publishNote", { count: archived.length, names })}
    </p>
  );
}
