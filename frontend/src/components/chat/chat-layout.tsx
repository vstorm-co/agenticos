"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useId, useState, type ReactNode } from "react";
import "./chat-layout.css";
import {
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Ellipsis,
  ShieldCheck,
  SquareTerminal,
  RotateCcw,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useSavedChatControls } from "@/hooks/use-saved-chat-controls";
import { useModelProviders, usePermissions, useProviderModels } from "@/hooks";
import { useAgentSelectionStore } from "@/stores";
import { useAgents } from "@/hooks/use-agents";
import { useSubscriptionAccounts } from "@/hooks/use-subscription-accounts";
import { ModelIcon } from "@/components/icons/model-icon";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { PersonalCodingAccount } from "@/components/settings/coding-accounts";
import { Perm } from "@/types/permissions";
import { catalogModelName } from "@/lib/model-profiles";
import { cn } from "@/lib/utils";
import { AgentPicker } from "./agent-picker";
import { ChatModelPicker } from "./chat-model-picker";
import { PersonalModelConnection } from "./personal-model-connection";
import { ConversationNotifications, WorkOn } from "./work-on";
import { YourConnections } from "./your-connections";
import { RememberedApprovals } from "./remembered-approvals";

import { MainChatContext } from "./main-chat-context";

/** The main chat composition; embedded agent and Architect chats stay independent. */
export function ChatLayout({ children }: { children: ReactNode }) {
  return (
    <MainChatContext.Provider value={true}>
      <div className="chat-layout relative flex h-full min-h-0 flex-1 flex-col" data-chat-layout>
        <div className="chat-layout-content min-h-0 flex-1">{children}</div>
      </div>
    </MainChatContext.Provider>
  );
}

/** The model the next message runs on: this chat's override, else the agent's own. */
function useComposerModel() {
  const t = useTranslations("chat.controls");
  const sources = useTranslations("modelSources");
  const selectedAgentId = useAgentSelectionStore((state) => state.selectedAgentId);
  const { agents } = useAgents();
  const agent = agents.find((entry) => entry.id === selectedAgentId);
  const { profiles, catalog } = useModelProviders();
  const { can, isLoading: permissionsLoading } = usePermissions();
  const { modelProfileId, update } = useSavedChatControls();
  const model =
    modelProfileId === null
      ? (agent?.published_model ?? null)
      : (profiles.find((entry) => entry.id === modelProfileId) ?? null);
  const subscriptions = useSubscriptionAccounts({
    enabled: model?.provider === "subscription_accounts",
  });
  const account = subscriptions.accounts.data?.items.find(
    (entry) => entry.model_prefix && model?.model.startsWith(`${entry.model_prefix}/`),
  );
  const identity =
    model?.provider === "subscription_accounts"
      ? account?.email || account?.label || sources("subscriptions")
      : catalog.find((entry) => entry.id === model?.provider)?.name;
  const { models } = useProviderModels(model && can(Perm.agentsView) ? model.provider : "");
  const caption = model
    ? catalogModelName(
        model.model,
        models.find((entry) => entry.id === model.model)?.name ?? model.model.split("/").at(-1),
      )
    : t("modelSection");
  return {
    selectedAgentId,
    agent,
    model,
    caption,
    identity,
    modelProfileId,
    save: (id: string | null) => update({ modelProfileId: id }),
    permissionsLoading,
    // The provider library needs to add connections; without that it is a list.
    library: !agent?.personal_model_key && (permissionsLoading || can(Perm.connectionsManage)),
  };
}

/**
 * Who answers and on which model, as one chip: the agent's face, its name and
 * the model's. One panel picks either - the agents first, the model a step in.
 */
export function ComposerAnswerer({
  onModelProfileChange,
}: {
  onModelProfileChange?: (id: string | null) => void;
}) {
  const t = useTranslations("chat.controls");
  const common = useTranslations("common");
  const current = useComposerModel();
  const identityId = useId();
  const [open, setOpen] = useState(false);
  const [step, setStep] = useState<"answerer" | "model">("answerer");
  const openChange = (next: boolean) => {
    setOpen(next);
    if (!next) setStep("answerer");
  };
  const change = (id: string | null) => {
    current.save(id);
    onModelProfileChange?.(id);
  };

  const modelStep = (
    <>
      <div className="border-border bg-popover sticky top-0 z-10 flex shrink-0 items-center gap-1 border-b px-2 py-1.5 text-xs font-medium">
        <button
          type="button"
          aria-label={common("back")}
          onClick={() => setStep("answerer")}
          className="hover:bg-muted touch-hit grid size-8 shrink-0 place-items-center rounded-md"
        >
          <ChevronLeft className="size-4" aria-hidden />
        </button>
        {t("modelSection")}
        <div className="ml-auto flex min-w-0 items-center gap-1">
          {current.modelProfileId !== null && current.agent?.published_model && (
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="touch-hit min-w-0 px-2 text-xs"
              aria-label={t("backAgentAposS")}
              title={t("backAgentAposS")}
              onClick={() => {
                change(null);
                openChange(false);
              }}
            >
              <RotateCcw aria-hidden className="size-3.5 shrink-0" />
              <span className="hidden truncate sm:inline">{t("backAgentAposS")}</span>
            </Button>
          )}
          <button
            type="button"
            aria-label={common("close")}
            onClick={() => openChange(false)}
            className="hover:bg-muted touch-hit grid size-8 shrink-0 place-items-center rounded-md"
          >
            <X className="size-3.5" aria-hidden />
          </button>
        </div>
      </div>
      {current.agent?.personal_model_key ? (
        <PersonalModelConnection agentId={current.selectedAgentId} manage />
      ) : current.permissionsLoading ? (
        <div aria-busy="true" className="grid gap-3 p-4">
          <Skeleton className="h-8 w-1/3" />
          <Skeleton className="h-36 w-full" />
        </div>
      ) : (
        <ChatModelPicker
          compact
          presentation="library"
          value={current.modelProfileId}
          agentModel={current.agent?.published_model ?? null}
          onChange={(id) => {
            change(id);
            openChange(false);
          }}
        />
      )}
    </>
  );

  return (
    <AgentPicker
      open={open}
      onOpenChange={openChange}
      detail={current.model ? current.caption : undefined}
      footer={
        <div className="border-foreground/8 mt-1 border-t pt-1">
          <button
            type="button"
            data-chat-model
            data-tour="chat-settings-model"
            aria-label={t("modelTitle", { model: current.caption })}
            aria-describedby={current.identity ? identityId : undefined}
            onClick={() => setStep("model")}
            className="hover:bg-accent/60 focus-visible:ring-ring flex w-full min-w-0 items-center gap-2.5 rounded-lg px-2 py-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset"
          >
            <span className="grid size-6 shrink-0 place-items-center">
              {current.model ? (
                <ModelIcon model={current.model.model} provider={current.model.provider} />
              ) : (
                <Cpu className="text-muted-foreground size-4" aria-hidden />
              )}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block truncate text-[13px] font-medium">{current.caption}</span>
              {current.identity && (
                <span id={identityId} className="text-muted-foreground block truncate text-xs">
                  {current.identity}
                </span>
              )}
            </span>
            <ChevronRight className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
          </button>
        </div>
      }
      view={step === "model" ? modelStep : undefined}
      viewClassName={cn(
        "max-h-[min(600px,var(--radix-popover-content-available-height))] w-[min(640px,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl p-0",
        // Keep the anchor stable while permissions and the catalog settle.
        current.library &&
          "flex h-[min(29rem,var(--radix-popover-content-available-height,29rem))] min-h-0 flex-col overflow-clip",
      )}
    />
  );
}

/**
 * Everything else about this chat, behind one ⋯: what can be done to the
 * conversation, where its agent works, the person's connections and
 * notifications, remembered approvals, and what the chat has used so far.
 */
export function ChatComposerControls({
  usageSlot,
  conversationSlot,
  attention = false,
  desktop,
  harnesses,
  agentCapabilities,
  floating = false,
}: {
  /** What this chat has used, as readings. */
  usageSlot?: ReactNode;
  /** What can be done to the open conversation. */
  conversationSlot?: ReactNode;
  /** A reading is near its limit: the ⋯ carries a dot. */
  attention?: boolean;
  desktop: boolean;
  harnesses: readonly ("claude_code" | "codex")[];
  agentCapabilities?: readonly string[] | null;
  floating?: boolean;
}) {
  const t = useTranslations("chat.controls");
  const chat = useTranslations("chat");
  const usage = useTranslations("chat.usage");
  const common = useTranslations("common");
  const coding = useTranslations("codingAccounts");
  const { can } = usePermissions();
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={t("label")}
          title={open ? undefined : t("label")}
          data-chat-settings
          data-chat-settings-trigger
          data-tour="chat-settings"
          className={cn(
            "focus-visible:ring-ring text-muted-foreground hover:bg-muted relative grid size-9 shrink-0 place-items-center rounded-lg outline-none focus-visible:ring-2",
            floating && "size-11 rounded-full",
          )}
        >
          <Ellipsis className="size-4" aria-hidden />
          {attention && (
            <span
              aria-hidden
              data-testid="usage-attention"
              className="bg-warning absolute top-1.5 right-1.5 size-1.5 rounded-full"
            />
          )}
        </button>
      </PopoverTrigger>
      <PopoverContent
        onInteractOutside={(event) => {
          if (
            document.querySelector(".driver-popover") ||
            (event.target instanceof Element &&
              event.target.closest("[data-coding-account-connect], [role='dialog']"))
          )
            event.preventDefault();
        }}
        data-chat-settings-panel
        collisionPadding={12}
        aria-label={t("label")}
        side={floating ? "bottom" : "top"}
        align={floating ? "start" : "end"}
        className="chat-settings-panel w-[min(360px,calc(100vw-1.5rem))] rounded-2xl p-0"
      >
        <div className="chat-settings-heading">
          {t("label")}
          <button
            type="button"
            aria-label={common("close")}
            onClick={() => setOpen(false)}
            className="chat-settings-close grid size-9 shrink-0 place-items-center rounded-lg"
          >
            <X className="size-4" aria-hidden />
          </button>
        </div>
        <div className="chat-settings-body">
          {conversationSlot}
          {(desktop ||
            agentCapabilities?.some(
              (capability) => capability === "sandbox" || capability === "projects",
            )) && (
            <NativeDisclosure className="chat-settings-section" open>
              <summary data-plain>
                <SquareTerminal className="size-4" aria-hidden />
                <span>{t("toolsTab")}</span>
                <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
              </summary>
              <div className="chat-settings-section-body">
                <WorkOn agentCapabilities={agentCapabilities} />
              </div>
            </NativeDisclosure>
          )}
          <YourConnections />
          {harnesses.length > 0 && (
            <NativeDisclosure className="chat-settings-section">
              <summary data-plain>
                <SquareTerminal className="size-4" aria-hidden />
                <span>{coding("title")}</span>
                <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
              </summary>
              <div className="chat-settings-section-body space-y-2">
                <p className="text-muted-foreground text-xs leading-5">{coding("chatHelp")}</p>
                {harnesses.map((harness) => (
                  <PersonalCodingAccount compact key={harness} harness={harness} />
                ))}
              </div>
            </NativeDisclosure>
          )}
          <ConversationNotifications />
          {can(Perm.approvalsDecide) && (
            <NativeDisclosure className="chat-settings-section">
              <summary data-plain>
                <ShieldCheck className="size-4" aria-hidden />
                <span>{chat("approvalRememberedTitle")}</span>
                <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
              </summary>
              <div className="chat-settings-section-body">
                <RememberedApprovals showTitle={false} />
              </div>
            </NativeDisclosure>
          )}
          {usageSlot && (
            <section className="chat-settings-usage" aria-label={usage("label")}>
              <h3 className="text-muted-foreground px-2 pb-1 text-xs font-medium">
                {usage("label")}
              </h3>
              {usageSlot}
            </section>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}
