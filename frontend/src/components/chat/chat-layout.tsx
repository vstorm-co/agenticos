"use client";

import { NativeDisclosure } from "@/components/ui/native-disclosure";

import { useId, useRef, useState, type ReactNode } from "react";
import "./chat-layout.css";
import {
  ChevronDown,
  Cpu,
  Ellipsis,
  FolderOpen,
  Gauge,
  KeyRound,
  ShieldCheck,
  SlidersHorizontal,
  SquareTerminal,
  RotateCcw,
  X,
} from "lucide-react";
import { useTranslations } from "next-intl";
import { useChatModelOverride, useSavedChatControls } from "@/hooks/use-saved-chat-controls";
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
import { ChatModelPicker } from "./chat-model-picker";
import { PersonalModelConnection } from "./personal-model-connection";
import { ConversationNotifications, WorkOn } from "./work-on";
import { YourConnections } from "./your-connections";
import { RememberedApprovals } from "./remembered-approvals";
import { WorkStatusIcon } from "./work-status";
import { ActionSheetHeader } from "@/components/ui/action-sheet";
import { Sheet, SheetContent } from "@/components/ui/sheet";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useProjectOfConversation } from "@/hooks/use-projects";
import { useConversationStore } from "@/stores";
import type { WorkStatus } from "@/types";

import { MainChatContext, useMainChat } from "./main-chat-context";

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
  const saved = useSavedChatControls();
  const canChangeModel = can(Perm.connectionsManage);
  const modelProfileId = useChatModelOverride(
    agent,
    canChangeModel,
    saved.modelProfileId,
    profiles,
  );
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
    save: (id: string | null) => saved.update({ modelProfileId: id }),
    permissionsLoading,
    // The provider library needs to add connections; without that it is a list.
    library: !agent?.personal_model_key && (permissionsLoading || canChangeModel),
  };
}

/**
 * The model the next message runs on. A phone can also open the same library
 * from chat settings when the composer row has no room for its model button.
 */
export function ComposerModel({
  onModelProfileChange,
  inMenu = false,
}: {
  onModelProfileChange?: (id: string | null) => void;
  inMenu?: boolean;
}) {
  const t = useTranslations("chat.controls");
  const common = useTranslations("common");
  const current = useComposerModel();
  const captionId = useId();
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const change = (id: string | null) => {
    current.save(id);
    onModelProfileChange?.(id);
  };
  return (
    <Popover modal={inMenu} open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          aria-label={t("modelSection")}
          aria-describedby={current.model ? captionId : undefined}
          data-chat-model={inMenu ? undefined : true}
          data-tour={inMenu ? undefined : "chat-model-open"}
          title={open ? undefined : [current.caption, current.identity].filter(Boolean).join(" · ")}
          className={cn(
            "group/model focus-visible:ring-ring hover:bg-muted inline-flex min-h-10 min-w-0 items-center gap-2 rounded-lg px-2.5 text-sm outline-none focus-visible:ring-2",
            inMenu && "min-h-11 w-full",
          )}
        >
          {current.model ? (
            <ModelIcon model={current.model.model} provider={current.model.provider} />
          ) : (
            <Cpu className="text-muted-foreground size-4 shrink-0" aria-hidden />
          )}
          {inMenu && <span className="shrink-0">{t("modelSection")}</span>}
          <span id={captionId} className={cn("chat-model-caption", inMenu && "ms-auto")}>
            <span className="chat-model-name">{current.caption}</span>{" "}
            {current.identity && <span className="chat-model-identity">{current.identity}</span>}
          </span>
          <ChevronDown
            className="chat-model-chevron text-muted-foreground size-3 shrink-0 transition-transform duration-150 group-data-[state=open]/model:rotate-180 motion-reduce:transition-none"
            aria-hidden
          />
        </button>
      </PopoverTrigger>
      <PopoverContent
        data-chat-popover
        collisionPadding={12}
        // The library searches, and opens a dialog to add a model: neither
        // closes the panel it was opened from.
        onEscapeKeyDown={(event) => {
          if (event.target instanceof Element && event.target.closest("[data-model-search]"))
            event.preventDefault();
        }}
        onInteractOutside={(event) => {
          if (event.target instanceof Element && event.target.closest('[role="dialog"]'))
            event.preventDefault();
        }}
        ref={panel}
        tabIndex={-1}
        // The panel itself takes focus, as the ⋯ panel does, so the close
        // button shows no focus ring on a pointer's open.
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          panel.current?.focus({ preventScroll: true });
        }}
        aria-label={t("modelSection")}
        side="top"
        align="end"
        className={cn(
          "max-h-[min(600px,var(--radix-popover-content-available-height))] w-[min(640px,calc(100vw-1.5rem))] overflow-y-auto rounded-2xl p-0 outline-none",
          // Keep the anchor stable while permissions and the catalog settle.
          current.library &&
            "flex h-[min(29rem,var(--radix-popover-content-available-height,29rem))] min-h-0 flex-col overflow-clip",
        )}
      >
        <div className="border-border bg-popover sticky top-0 z-10 flex shrink-0 items-center justify-between gap-2 border-b px-4 py-2 text-xs font-medium">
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
                  setOpen(false);
                }}
              >
                <RotateCcw aria-hidden className="size-3.5 shrink-0" />
                <span className="hidden truncate sm:inline">{t("backAgentAposS")}</span>
              </Button>
            )}
            <button
              type="button"
              aria-label={common("close")}
              onClick={() => setOpen(false)}
              className="text-muted-foreground hover:bg-accent hover:text-foreground focus-visible:ring-ring touch-hit grid size-8 shrink-0 place-items-center rounded-md transition-colors outline-none focus-visible:ring-2"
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
              setOpen(false);
            }}
          />
        )}
      </PopoverContent>
    </Popover>
  );
}

/** The open conversation, as the ⋯ panel heads and acts on it. */
export interface ConversationMenu {
  title: string;
  status: WorkStatus | null;
  /** Its actions; `close` shuts the panel, so a dialog one opens is not covered by it. */
  actions: (close: () => void, phone: boolean) => ReactNode;
}

/**
 * Everything else about this chat, behind one ⋯: what can be done to the
 * conversation, where its agent works, the person's connections and
 * notifications, remembered approvals, and what the chat has used so far.
 * Headed by the conversation's own title; on a phone, a sheet from the bottom
 * edge like the composer's `+`.
 */
export function ChatComposerControls({
  usageSlot,
  conversation,
  onOpenWorkspace,
  attention = false,
  desktop,
  harnesses,
  agentCapabilities,
  floating = false,
  onModelProfileChange,
}: {
  /** What this chat has used, as readings. */
  usageSlot?: ReactNode;
  /** The open conversation, when the reader may act on it. */
  conversation?: ConversationMenu;
  /** Opens the chat's workspace, as a row: for a chat that shows no folder button. */
  onOpenWorkspace?: () => void;
  /** A reading is near its limit: the ⋯ carries a dot. */
  attention?: boolean;
  desktop: boolean;
  harnesses: readonly ("claude_code" | "codex")[];
  agentCapabilities?: readonly string[] | null;
  floating?: boolean;
  onModelProfileChange?: (id: string | null) => void;
}) {
  const t = useTranslations("chat.controls");
  const chat = useTranslations("chat");
  const usage = useTranslations("chat.usage");
  const common = useTranslations("common");
  const coding = useTranslations("codingAccounts");
  const nav = useTranslations("nav");
  const { can } = usePermissions();
  const phone = usePhoneLayout();
  const mainChat = useMainChat();
  const inProject = useChatInProject();
  const [open, setOpen] = useState(false);
  const panel = useRef<HTMLDivElement>(null);
  const close = () => setOpen(false);
  const title = conversation?.title ?? t("label");
  const settings = (
    <>
      {(desktop ||
        (inProject &&
          agentCapabilities?.some(
            (capability) => capability === "sandbox" || capability === "projects",
          ))) && (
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
            <KeyRound className="size-4" aria-hidden />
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
    </>
  );
  const workspace = onOpenWorkspace && (
    <button
      type="button"
      onClick={() => {
        close();
        onOpenWorkspace();
      }}
      className={
        phone
          ? "chat-conversation-action"
          : "hover:bg-muted focus-visible:ring-ring flex min-h-9 w-full items-center gap-2 rounded-xl px-2.5 py-2 text-left text-[13px] outline-none focus-visible:ring-2"
      }
    >
      <FolderOpen className="text-muted-foreground size-4 shrink-0" aria-hidden />
      <span>{chat("workspace.title")}</span>
    </button>
  );
  const trigger = (
    <button
      type="button"
      aria-label={t("label")}
      title={open ? undefined : t("label")}
      onClick={phone ? () => setOpen(true) : undefined}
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
  );

  if (phone)
    return (
      <>
        {trigger}
        <Sheet open={open} onOpenChange={setOpen}>
          <SheetContent side="bottom" focusContent className="bg-background rounded-t-3xl">
            <div data-chat-settings-panel className="contents">
              <ActionSheetHeader title={title} closeLabel={common("close")} onClose={close} />
              <div className="px-3 pt-1 pb-3">
                <div className="chat-settings-sheet-group chat-settings-body">
                  {workspace}
                  {conversation?.actions(close, true)}
                  <NativeDisclosure className="chat-settings-section chat-settings-sheet-options">
                    <summary data-plain>
                      <SlidersHorizontal className="size-4" aria-hidden />
                      <span>{nav("settings")}</span>
                      <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
                    </summary>
                    <div className="chat-settings-section-body">
                      {mainChat && (
                        <ComposerModel inMenu onModelProfileChange={onModelProfileChange} />
                      )}
                      {settings}
                    </div>
                  </NativeDisclosure>
                  {usageSlot && (
                    <NativeDisclosure className="chat-settings-section">
                      <summary
                        data-plain
                        aria-label={attention ? usage("labelNearLimit") : undefined}
                      >
                        <Gauge className="size-4" aria-hidden />
                        <span>{usage("label")}</span>
                        {attention && <span className="chat-settings-attention" aria-hidden />}
                        <ChevronDown className="chat-settings-chevron size-3.5" aria-hidden />
                      </summary>
                      <section className="chat-settings-section-body" aria-label={usage("label")}>
                        {usageSlot}
                      </section>
                    </NativeDisclosure>
                  )}
                </div>
              </div>
            </div>
          </SheetContent>
        </Sheet>
      </>
    );

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>{trigger}</PopoverTrigger>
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
        ref={panel}
        tabIndex={-1}
        // The panel itself takes focus, so its close button shows no focus ring
        // on a pointer's open; Tab reaches the first row from here.
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          panel.current?.focus({ preventScroll: true });
        }}
        collisionPadding={12}
        aria-label={t("label")}
        side={floating ? "bottom" : "top"}
        align={floating ? "start" : "end"}
        className="chat-settings-panel w-[min(360px,calc(100vw-1.5rem))] rounded-2xl p-0 outline-none"
      >
        <div className="chat-settings-heading">
          <h2 className="chat-settings-title">
            {conversation?.status && <WorkStatusIcon status={conversation.status} />}
            <span>{title}</span>
          </h2>
          <button
            type="button"
            aria-label={common("close")}
            onClick={close}
            className="chat-settings-close grid size-9 shrink-0 place-items-center rounded-lg"
          >
            <X className="size-4" aria-hidden />
          </button>
        </div>
        <div className="chat-settings-body">
          {workspace}
          {conversation?.actions(close, false)}
          {settings}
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

/** Whether this chat, or the one about to start, belongs to a project. */
function useChatInProject(): boolean {
  const conversationId = useConversationStore((state) => state.currentConversationId);
  const pendingProjectId = useConversationStore((state) => state.pendingProjectId);
  const project = useProjectOfConversation(conversationId);
  return conversationId === null ? pendingProjectId !== null : Boolean(project.data);
}
