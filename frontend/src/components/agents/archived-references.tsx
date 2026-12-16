"use client";

import { Archive } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";

import {
  HousekeepingNotice,
  HousekeepingNoticeRow,
  StripCell,
  StripLine,
} from "@/components/housekeeping";
import { Button } from "@/components/ui";
import { specialistsOf, withoutArchived, type WithSpecialists } from "@/lib/agent-unbind";
import type { AgentSpec } from "@/types/agents";
import { useKBArchive, useKBCanRestore } from "@/hooks/use-kb-archive";
import { useMcpConnectionArchive } from "@/hooks/use-mcp-connection-archive";
import { useSkillArchive } from "@/hooks/use-skill-archive";

type Base = { id: string; name: string; archived_at?: string | null };
type SkillRow = Base & { can_edit?: boolean };

/** The rows `ids` names that are archived, in the order the spec names them. */
function archivedAmong<T extends Base>(ids: string[], rows: T[]): T[] {
  const archived = new Map(rows.filter((row) => row.archived_at).map((row) => [row.id, row]));
  return ids.flatMap((id) => archived.get(id) ?? []);
}

/**
 * The bound knowledge bases that are archived, the agent's own first and then its
 * inline specialists', each once.
 */
export function archivedBindings(
  spec: Pick<AgentSpec, "collection_ids"> & WithSpecialists,
  bases: Base[],
): Base[] {
  const ids = [
    ...spec.collection_ids,
    ...specialistsOf(spec).flatMap((specialist) => specialist.collection_ids ?? []),
  ];
  return archivedAmong([...new Set(ids)], bases);
}

/** The bound skills that are archived, the agent's own first and then its specialists'. */
export function archivedSkills(
  spec: Pick<AgentSpec, "skill_ids"> & WithSpecialists,
  skills: SkillRow[],
): SkillRow[] {
  const ids = [
    ...spec.skill_ids,
    ...specialistsOf(spec).flatMap((specialist) => specialist.skill_ids ?? []),
  ];
  return archivedAmong([...new Set(ids)], skills);
}

/** The organization connections the spec binds that are archived, in binding order. */
export function archivedConnections(
  spec: Pick<AgentSpec, "mcp_servers">,
  connections: Base[],
): Base[] {
  const ids = spec.mcp_servers.flatMap((ref) =>
    ref.account === "organization" ? [ref.connection_id] : [],
  );
  return archivedAmong(ids, connections);
}

/**
 * One line per bound knowledge base, skill or organization connection that is archived: the agent keeps the
 * binding and skips it, so a restore takes effect on its next run, without a publish.
 * Bases and skills bound by an inline specialist are listed too, since its runs skip them.
 *
 * Restore is offered to whoever may write to that base or skill; Unbind to whoever
 * may edit the agent, and it takes the id out of the draft, the specialists' included.
 */
export function ArchivedReferences({
  spec,
  collections,
  skills = [],
  connections = [],
  canRestoreConnections = false,
  onUnbind,
  canUnbind,
}: {
  spec: AgentSpec;
  collections: Base[];
  skills?: SkillRow[];
  /** Archived organization connections: every one, or only this agent's without `mcp:manage`. */
  connections?: Base[];
  /** Restoring a connection takes `mcp:manage`. */
  canRestoreConnections?: boolean;
  onUnbind: (changes: Partial<AgentSpec>) => void;
  canUnbind: boolean;
}) {
  const t = useTranslations("agents.archivedBinding");
  const locale = useLocale();
  const bases = archivedBindings(spec, collections);
  const archivedSkillRows = archivedSkills(spec, skills);
  const archivedConnectionRows = archivedConnections(spec, connections);
  const names = [...bases, ...archivedSkillRows, ...archivedConnectionRows].map((row) => row.name);
  if (names.length === 0) return null;
  const summary = (
    <StripLine
      icon={Archive}
      label={t("title")}
      text={t("summary", {
        count: names.length,
        names: new Intl.ListFormat(locale, { style: "short", type: "unit" }).format(names),
      })}
    />
  );
  return (
    <StripCell summary={summary}>
      <HousekeepingNotice role="status" icon={Archive}>
        <div className="space-y-2">
          {bases.map((kb) => (
            <ArchivedBinding
              key={kb.id}
              kb={kb}
              onUnbind={
                canUnbind
                  ? () => onUnbind(withoutArchived(spec, { type: "knowledge_base", id: kb.id }))
                  : undefined
              }
            />
          ))}
          {archivedSkillRows.map((skill) => (
            <ArchivedSkill
              key={skill.id}
              skill={skill}
              onUnbind={
                canUnbind
                  ? () => onUnbind(withoutArchived(spec, { type: "skill", id: skill.id }))
                  : undefined
              }
            />
          ))}
          {archivedConnectionRows.map((connection) => (
            <ArchivedConnection
              key={connection.id}
              connection={connection}
              canRestore={canRestoreConnections}
              onUnbind={
                canUnbind
                  ? () =>
                      onUnbind(withoutArchived(spec, { type: "mcp_connection", id: connection.id }))
                  : undefined
              }
            />
          ))}
        </div>
      </HousekeepingNotice>
    </StripCell>
  );
}

function ArchivedBinding({ kb, onUnbind }: { kb: Base; onUnbind?: () => void }) {
  const t = useTranslations("agents.archivedBinding");
  const mayRestore = useKBCanRestore(kb.id);
  const { restore } = useKBArchive();
  return (
    <ArchivedRow
      notice={t("notice", { name: kb.name })}
      onRestore={mayRestore ? () => restore.mutate(kb.id) : undefined}
      restoring={restore.isPending}
      onUnbind={onUnbind}
    />
  );
}

function ArchivedSkill({ skill, onUnbind }: { skill: SkillRow; onUnbind?: () => void }) {
  const t = useTranslations("agents.archivedBinding");
  const { restore } = useSkillArchive();
  return (
    <ArchivedRow
      notice={t("skillNotice", { name: skill.name })}
      onRestore={skill.can_edit ? () => restore.mutate(skill.id) : undefined}
      restoring={restore.isPending}
      onUnbind={onUnbind}
    />
  );
}

function ArchivedConnection({
  connection,
  canRestore,
  onUnbind,
}: {
  connection: Base;
  canRestore: boolean;
  onUnbind?: () => void;
}) {
  const t = useTranslations("agents.archivedBinding");
  const { restore } = useMcpConnectionArchive("organization");
  return (
    <ArchivedRow
      notice={t("connectionNotice", { name: connection.name })}
      onRestore={canRestore ? () => restore.mutate(connection.id) : undefined}
      restoring={restore.isPending}
      onUnbind={onUnbind}
    />
  );
}

function ArchivedRow({
  notice,
  onRestore,
  restoring,
  onUnbind,
}: {
  notice: string;
  onRestore?: () => void;
  restoring: boolean;
  onUnbind?: () => void;
}) {
  const t = useTranslations("agents.archivedBinding");
  return (
    <HousekeepingNoticeRow
      actions={
        onRestore || onUnbind ? (
          <>
            {onRestore && (
              <Button
                type="button"
                size="sm"
                variant="outline"
                className="h-8"
                disabled={restoring}
                onClick={onRestore}
              >
                {t("restore")}
              </Button>
            )}
            {onUnbind && (
              <Button type="button" size="sm" variant="outline" className="h-8" onClick={onUnbind}>
                {t("unbind")}
              </Button>
            )}
          </>
        ) : undefined
      }
    >
      <span className="min-w-0">{notice}</span>
    </HousekeepingNoticeRow>
  );
}

/** For the publish dialog: publishing is allowed, and says which bindings the agent skips. */
export function ArchivedBindingsNote({
  spec,
  collections,
  skills = [],
  connections = [],
}: {
  spec: Pick<AgentSpec, "collection_ids"> &
    Partial<Pick<AgentSpec, "skill_ids" | "mcp_servers" | "capabilities">>;
  collections: Base[];
  skills?: SkillRow[];
  connections?: Base[];
}) {
  const t = useTranslations("agents.archivedBinding");
  const locale = useLocale();
  const bases = archivedBindings(spec, collections);
  const archivedSkillRows = archivedSkills(
    { skill_ids: spec.skill_ids ?? [], capabilities: spec.capabilities },
    skills,
  );
  const archivedConnectionRows = archivedConnections(
    { mcp_servers: spec.mcp_servers ?? [] },
    connections,
  );
  const list = (rows: Base[]) => new Intl.ListFormat(locale).format(rows.map((row) => row.name));
  return (
    <>
      {bases.length > 0 && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          {t("publishNote", { count: bases.length, names: list(bases) })}
        </p>
      )}
      {archivedSkillRows.length > 0 && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          {t("publishSkillNote", {
            count: archivedSkillRows.length,
            names: list(archivedSkillRows),
          })}
        </p>
      )}
      {archivedConnectionRows.length > 0 && (
        <p className="text-sm text-amber-700 dark:text-amber-400">
          {t("publishConnectionNote", {
            count: archivedConnectionRows.length,
            names: list(archivedConnectionRows),
          })}
        </p>
      )}
    </>
  );
}
