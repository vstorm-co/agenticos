"use client";

import { useTranslations } from "next-intl";

import { useConnectEntry } from "@/components/agents/connect-server-dialog";
import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import { MENU_LABEL } from "@/components/ui/control-styles";
import { useMcpConnections } from "@/hooks/use-mcp-connections";
import { useMcpCatalog } from "@/hooks/use-mcp-servers";
import { ownAccountStatus } from "@/lib/mcp-servers";
import type { McpCatalogEntry } from "@/types/mcp";
import type { Mentionable } from "@/types/mention";
import { CHOICE_ROW } from "@/components/ui/choice-panel";

/**
 * The services the person has no account on, under the ones this agent has: picking
 * one connects it. Signing in runs in a tab of its own, so a message being written
 * here stays; a server that asks for a key opens its form through `onForm`.
 */
export function ConnectionsToAdd({
  query,
  had,
  onForm,
}: {
  query: string;
  had: readonly Mentionable[];
  onForm: (entry: McpCatalogEntry) => void;
}) {
  const t = useTranslations("mcp");
  const { servers } = useMcpCatalog();
  const { connections, isLoading } = useMcpConnections();
  const connect = useConnectEntry("personal", {
    openForm: onForm,
    keepThisTab: true,
    held: connections,
  });
  const names = new Set(had.map((item) => item.name));
  const wanted = query.trim().toLocaleLowerCase();
  const missing = servers.filter(
    (entry) =>
      entry.gallery_visible !== false &&
      !names.has(entry.name) &&
      entry.name.toLocaleLowerCase().includes(wanted) &&
      ownAccountStatus(entry.key, connections) === "not_connected",
  );
  // Until the accounts are read, every service would look like one to connect.
  if (isLoading || missing.length === 0) return null;

  return (
    <>
      <p className={MENU_LABEL}>{t("notConnected")}</p>
      <ul>
        {missing.map((entry) => (
          <li key={entry.key}>
            <button type="button" onClick={() => connect(entry)} className={CHOICE_ROW}>
              <McpServerIcon
                icon={entry.icon}
                name={entry.name}
                url={entry.url}
                className="size-5"
              />
              <span className="min-w-0 flex-1 truncate">{entry.name}</span>
              <span className="text-muted-foreground shrink-0 text-xs">{t("connectAction")}</span>
            </button>
          </li>
        ))}
      </ul>
    </>
  );
}
