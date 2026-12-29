"use client";

import { useState, type ComponentType } from "react";
import { BookOpen, Code2 } from "lucide-react";
import { useTranslations } from "next-intl";

import { brandMark } from "@/components/icons/brand-icon";
import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { CopyCode } from "@/components/settings/copy-code";
import { DOCS } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { SectionCard } from "@/components/settings/settings-section";
import {
  MCP_CLIENT_NAME,
  MCP_CLIENTS,
  mcpSnippet,
  type McpAuth,
  type McpClient,
} from "./mcp-snippets";

/**
 * Each client's own mark. VS Code has none in the generated set - Simple Icons
 * dropped it - so it wears the generic code glyph rather than a hand-drawn logo.
 */
const CLIENT_ICON: Record<McpClient, ComponentType<{ className?: string }>> = {
  "claude-code": brandMark("claudecode"),
  codex: brandMark("codex"),
  "claude-desktop": brandMark("claude"),
  cursor: brandMark("cursor"),
  vscode: Code2,
};

/**
 * How to point Claude Code, Codex or any MCP client at this deployment's own MCP
 * server: the address, the way the client signs in, and the command or config
 * each client takes.
 */
export function McpConnect() {
  const t = useTranslations("mcpConnect");
  const { apiUrl } = usePublicConfig();
  const [auth, setAuth] = useState<McpAuth>("browser");
  const [client, setClient] = useState<McpClient>("claude-code");
  const url = `${apiUrl}/mcp`;
  const snippet = mcpSnippet(client, auth, url);

  return (
    // The walkthrough lights the whole card, not only its header.
    <div data-tour="mcp-connect">
      <SectionCard
        framed
        title={t("title")}
        description={
          <>
            {t("why")}{" "}
            <a
              href={DOCS.MCP_SERVER}
              target="_blank"
              rel="noreferrer"
              className="hover:text-foreground inline-flex items-center gap-1 underline underline-offset-2"
            >
              <BookOpen className="h-3.5 w-3.5" aria-hidden />
              {t("docs")}
            </a>
          </>
        }
        contentClassName="space-y-6"
      >
        <div
          role="radiogroup"
          aria-label={t("client")}
          className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-5"
        >
          {MCP_CLIENTS.map((choice) => {
            const Icon = CLIENT_ICON[choice];
            return (
              <button
                key={choice}
                type="button"
                role="radio"
                aria-checked={client === choice}
                onClick={() => setClient(choice)}
                className="hover:border-foreground/25 focus-visible:ring-ring aria-checked:border-foreground aria-checked:bg-foreground/4 flex flex-col items-start gap-4 rounded-2xl border p-4 text-start text-sm font-medium transition-colors outline-none focus-visible:ring-2"
              >
                <Icon className="size-6" aria-hidden />
                {MCP_CLIENT_NAME[choice]}
              </button>
            );
          })}
        </div>
        <div className="space-y-2">
          <h3 className="text-sm font-medium" id="mcp-auth">
            {t("signIn")}
          </h3>
          <div
            role="radiogroup"
            aria-labelledby="mcp-auth"
            className="bg-muted inline-flex rounded-lg p-0.5 max-md:w-full max-md:[&>button]:flex-1"
          >
            {(["browser", "key"] as const).map((choice) => (
              <button
                key={choice}
                type="button"
                role="radio"
                aria-checked={auth === choice}
                onClick={() => setAuth(choice)}
                className={cn(
                  "touch-hit touch:min-h-10 touch-manipulation rounded-md px-3 py-1.5 text-xs font-medium",
                  auth === choice ? "bg-background shadow-sm" : "text-muted-foreground",
                )}
              >
                {t(choice === "browser" ? "viaBrowser" : "viaKey")}
              </button>
            ))}
          </div>
          {auth === "key" && (
            <p className="text-muted-foreground text-sm leading-5">{t("keyHint")}</p>
          )}
        </div>
        <div className="space-y-2" aria-live="polite">
          <p className="text-sm leading-5">{t(`note.${client}.${auth}`)}</p>
          {snippet && <CopyCode code={snippet} />}
        </div>
        <div className="space-y-2">
          <h3 className="text-muted-foreground text-sm">{t("serverUrl")}</h3>
          <CopyCode code={url} />
        </div>
      </SectionCard>
    </div>
  );
}
