"use client";

import { Spinner } from "@/components/ui/spinner";
import { useState } from "react";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { useTranslations } from "next-intl";
import {
  ArrowLeft,
  Building2,
  Check,
  Code2,
  Factory,
  HeartPulse,
  Landmark,
  Library,
  Scale,
  ShoppingBag,
  Sparkles,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { Avatar, AvatarFallback, AvatarImage, Badge, Button } from "@/components/ui";
import { ErrorState, LoadingState } from "@/components/states";
import { DIALOG_SCROLL_GUTTER } from "@/lib/dialog-sizes";
import {
  TemplateLibraryDialog,
  TemplateCategoryButton,
  TemplateLibraryItem,
} from "@/components/templates/template-library";
import { ROUTES } from "@/lib/constants";
import { cn } from "@/lib/utils";
import { useAgentTemplates } from "@/hooks/use-agent-templates";
import { useCapabilityGuide } from "@/hooks/use-capability-guide";
import { useMcpCatalog } from "@/hooks/use-mcp-servers";
import { McpServerIcon } from "@/components/mcp/mcp-server-icon";
import { AgentLimitNotice, isAtAgentLimit } from "@/components/agents/agent-limit-notice";
import { AvatarFace } from "@/components/ui/avatar-face";
import type { AgentCeiling } from "@/types/agents";
import type { AgentTemplate, TemplateIndustry } from "@/types/providers";

/** Icon per industry directory. An id with no entry falls back rather than blank. */
const INDUSTRY_ICONS: Record<string, LucideIcon> = {
  healthcare: HeartPulse,
  finance: Landmark,
  ecommerce: ShoppingBag,
  software: Code2,
  "public-sector": Building2,
  legal: Scale,
  manufacturing: Factory,
  general: Sparkles,
};

/**
 * At the agent limit (`ceiling`) installing a template would be refused - it
 * creates an agent - so the dialog says why and disables installs. Browsing
 * stays open.
 */
export function AgentTemplateDialog({
  open,
  onOpenChange,
  ceiling,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  ceiling: AgentCeiling | null;
}) {
  const t = useTranslations("agentTemplates");
  const router = useRouter();
  const atLimit = isAtAgentLimit(ceiling);
  const [industryId, setIndustryId] = useState<string | null>(null);

  const { industries, isLoading, isError, install, isInstalling, installingKey } =
    useAgentTemplates(open, (result) => {
      // Straight into the Builder: the agent is a draft that still needs a model
      // and, usually, a collection - so leaving the reader on a list would leave
      // them one click from an agent that cannot answer.
      onOpenChange(false);
      router.push(ROUTES.AGENT_DETAIL(result.agent_id));
    });

  const industry = industries.find((entry) => entry.id === industryId) ?? null;
  const setOpen = (next: boolean) => {
    setIndustryId(null);
    onOpenChange(next);
  };

  return (
    <TemplateLibraryDialog
      open={open}
      onOpenChange={setOpen}
      detail={industry !== null}
      title={industry ? t(`industry.${industry.id}`) : t("title")}
      description={industry ? t("industryHint") : t("description")}
    >
      {atLimit ? <AgentLimitNotice ceiling={ceiling} /> : null}

      {isLoading ? (
        <LoadingState variant="skeleton-tiles" />
      ) : isError ? (
        <ErrorState />
      ) : industry ? (
        <IndustryTemplates
          industry={industry}
          onBack={() => setIndustryId(null)}
          onInstall={install}
          isInstalling={isInstalling}
          installingKey={installingKey}
          blocked={atLimit}
        />
      ) : (
        <IndustryCards industries={industries} onPick={setIndustryId} />
      )}
    </TemplateLibraryDialog>
  );
}

function IndustryCards({
  industries,
  onPick,
}: {
  industries: TemplateIndustry[];
  onPick: (id: string) => void;
}) {
  const t = useTranslations("agentTemplates");

  return (
    <div className={cn("min-h-0 flex-1 overflow-y-auto", DIALOG_SCROLL_GUTTER)}>
      <div className="grid grid-cols-1 gap-4 p-1 sm:grid-cols-2 lg:grid-cols-3">
        {industries.map((industry) => {
          const Icon = INDUSTRY_ICONS[industry.id] ?? Library;
          return (
            <TemplateCategoryButton
              key={industry.id}
              icon={Icon}
              title={t(`industry.${industry.id}`)}
              count={t("count", { count: industry.templates.length })}
              onClick={() => onPick(industry.id)}
            />
          );
        })}
      </div>
    </div>
  );
}

function IndustryTemplates({
  industry,
  onBack,
  onInstall,
  isInstalling,
  installingKey,
  blocked,
}: {
  industry: TemplateIndustry;
  onBack: () => void;
  onInstall: (key: string) => void;
  isInstalling: boolean;
  installingKey: string | undefined;
  /** At the agent limit, where every install would be refused. */
  blocked: boolean;
}) {
  const t = useTranslations("agentTemplates");

  return (
    <>
      <Button variant="ghost" size="sm" className="self-start" onClick={onBack}>
        <ArrowLeft className="mr-2 size-4" />
        {t("back")}
      </Button>

      <div className={cn("min-h-0 flex-1 space-y-3 overflow-y-auto p-1", DIALOG_SCROLL_GUTTER)}>
        {industry.templates.map((template) => (
          <TemplateRow
            key={template.key}
            template={template}
            busy={isInstalling && installingKey === template.key}
            disabled={isInstalling || blocked}
            onInstall={() => onInstall(template.key)}
          />
        ))}
      </div>
    </>
  );
}

function TemplateRow({
  template,
  busy,
  disabled,
  onInstall,
}: {
  template: AgentTemplate;
  busy: boolean;
  disabled: boolean;
  onInstall: () => void;
}) {
  const t = useTranslations("agentTemplates");
  const guide = useCapabilityGuide();
  const { servers } = useMcpCatalog();

  return (
    <TemplateLibraryItem>
      <Avatar className="size-9 shrink-0 ring-0" aria-hidden>
        {template.avatar_url && <AvatarImage src={template.avatar_url} alt="" />}
        <AvatarFallback className="bg-transparent" delayMs={template.avatar_url ? 600 : undefined}>
          <AvatarFace
            seed={template.slug ?? template.key}
            background={false}
            className="scale-110"
          />
        </AvatarFallback>
      </Avatar>
      <div className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">{template.name}</span>
          {template.budget_usd !== null ? (
            <Badge variant="outline">{t("budget", { amount: template.budget_usd })}</Badge>
          ) : null}
        </div>
        <p className="text-muted-foreground text-sm">{template.description}</p>

        {/* Named the way the Toolbox names them, not by registry id. */}
        <div className="flex flex-wrap gap-2">
          {template.capabilities.map((id) => (
            <Badge key={id} variant="secondary">
              {guide(id)?.name ?? id}
            </Badge>
          ))}
        </div>

        {template.skills.length > 0 ? (
          <p className="text-muted-foreground text-xs">
            {t("bringsSkills", { count: template.skills.length })}
          </p>
        ) : null}
        {template.mcp.length > 0 ? (
          <div className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-2 text-xs">
            <span>{t("suggestsMcp")}</span>
            {template.mcp.map((key) => {
              const server = servers.find((entry) => entry.key === key);
              return (
                <span key={key} className="text-foreground inline-flex items-center gap-2">
                  <McpServerIcon
                    icon={server?.icon ?? null}
                    name={server?.name ?? key}
                    url={server?.url}
                    className="size-3.5"
                  />
                  {server?.name ?? key}
                </span>
              );
            })}
          </div>
        ) : null}
      </div>

      {template.installed ? (
        <span className="text-muted-foreground col-start-2 flex shrink-0 items-center gap-2 text-sm sm:col-start-auto">
          <Check className="size-4" />
          {t("alreadyInstalled")}
        </span>
      ) : (
        <Button
          variant="outline"
          size="sm"
          className="col-start-2 w-fit shrink-0 sm:col-start-auto"
          disabled={disabled}
          onClick={onInstall}
        >
          {busy ? <Spinner className="size-4" /> : t("use")}
        </Button>
      )}
    </TemplateLibraryItem>
  );
}
