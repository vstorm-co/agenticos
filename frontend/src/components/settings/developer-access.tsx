"use client";

import { KeyRound, Plug } from "lucide-react";
import { useUrlState } from "@/hooks/use-url-state";
import { useTranslations } from "next-intl";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { ApiKeysManager } from "./api-keys-manager";
import { ApiUsage } from "./api-usage";
import { McpConnect } from "./mcp-connect";
import { ConnectedApps } from "./connected-apps";

/**
 * MCP clients first, at /settings/mcp and /settings/api-keys alike: connecting Claude,
 * Cursor or ChatGPT is what most people come for. `?access=api` opens the API keys.
 */
export function DeveloperAccess() {
  const initial = "mcp";
  const t = useTranslations("nav");
  const keys = useTranslations("apiKeys");
  const [section, setSection] = useUrlState("access");
  const selected = section === "api" || section === "mcp" ? section : initial;
  return (
    <Tabs
      value={selected}
      onValueChange={(value) => setSection(value === initial ? null : value)}
      className="flex min-h-0 flex-1 flex-col gap-4"
    >
      <TabsList aria-label={t("developerAccess")} className="w-fit">
        <TabsTrigger value="mcp">
          <Plug className="size-4" aria-hidden />
          {t("mcpClients")}
        </TabsTrigger>
        <TabsTrigger value="api">
          <KeyRound className="size-4" aria-hidden />
          {keys("title")}
        </TabsTrigger>
      </TabsList>
      <TabsContent value="api" className="flex min-h-0 flex-1 flex-col gap-4">
        <ApiUsage />
        <ApiKeysManager />
      </TabsContent>
      <TabsContent value="mcp" className="flex min-h-0 flex-1 flex-col gap-4">
        <McpConnect />
        <ConnectedApps />
      </TabsContent>
    </Tabs>
  );
}
