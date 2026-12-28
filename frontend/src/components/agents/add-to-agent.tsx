"use client";

import { useState } from "react";
import { Bot, Check, Plus } from "lucide-react";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { useAddToAgent, useAgents, usePermissions } from "@/hooks";
import type { AgentResourceRef } from "@/lib/agent-spec";
import { ROUTES } from "@/lib/constants";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { useConsoleRouter as useRouter } from "@/hooks/use-console-router";
import { cn } from "@/lib/utils";
import { useAddToAgentStore } from "@/stores";
import { Perm } from "@/types/permissions";

interface AddToAgentProps {
  resource: AgentResourceRef;
  /** What the resource is called, for the confirmation. */
  name: string;
  size?: "sm" | "default";
  /** `ghost` where the button repeats on every card of a list. */
  variant?: "outline" | "ghost";
  className?: string;
  compactOnPhone?: boolean;
  /**
   * Agents a served version already binds it in. Marked, still offered: a draft may
   * have dropped it since, and adding says so when it has not.
   */
  has?: string[];
}

/**
 * "Add to an agent", on a skill, a context file, a knowledge base or one of the
 * organization's MCP servers (#2075).
 *
 * Somebody who has just written a skill should not have to know that it is
 * bound in the Builder, under the Toolbox tab, inside the Skills capability's
 * panel. Two clicks here: open the list, pick the agent. The draft changes and
 * nothing is published, which the confirmation says, with the way to the
 * Builder. Not rendered for a caller who may not edit agents.
 */
export function AddToAgent({
  resource,
  name,
  compactOnPhone,
  size = "sm",
  variant = "outline",
  className,
  has,
}: AddToAgentProps) {
  const t = useTranslations("agents");
  const { can } = usePermissions();
  const [open, setOpen] = useState(false);

  const phone = usePhoneLayout();
  if (!can(Perm.agentsEdit)) return null;

  const contents = (
    <>
      <Plus className="h-3.5 w-3.5" />
      <span className={compactOnPhone ? "max-md:sr-only" : undefined}>{t("addToAgent")}</span>
    </>
  );
  // A phone command may outlive its menu. An anchored popover would be
  // positioned against a hidden button after the menu closes.
  if (phone) {
    return (
      <>
        <Button
          variant={variant}
          size={size}
          className={cn("gap-2", className)}
          onClick={() => setOpen(true)}
        >
          {contents}
        </Button>
        <AgentChoiceDialog
          offer={open ? { resource, name, has } : null}
          close={() => setOpen(false)}
        />
      </>
    );
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant={variant} size={size} className={cn("gap-2", className)}>
          {contents}
        </Button>
      </PopoverTrigger>
      <PopoverContent align="end" className="w-72 p-1">
        <p className="text-muted-foreground px-2 py-1.5 text-xs">{t("addToAgentHint")}</p>
        {open && (
          <AgentChoices resource={resource} name={name} has={has} onDone={() => setOpen(false)} />
        )}
      </PopoverContent>
    </Popover>
  );
}

/**
 * The agents a resource can be added to, and the adding (#2075).
 *
 * Shared by the button on a card and by the dialog the creation toast opens
 * (#2072), so both add the same way and confirm in the same words. Mounted only
 * while shown, so the agent list is fetched only when somebody looks.
 */
export function AgentChoices({
  resource,
  name,
  has = [],
  onDone,
}: {
  resource: AgentResourceRef;
  name: string;
  /** Agents a served version already binds it in: marked, still offered. */
  has?: string[];
  onDone: () => void;
}) {
  const t = useTranslations("agents");
  const router = useRouter();
  const { agents, isLoading } = useAgents();
  const add = useAddToAgent();

  const pick = async (agentId: string, agentName: string) => {
    // A refusal is toasted by the mutation; the list stays open to pick another.
    const result = await add.mutateAsync({ agentId, resource }).catch(() => null);
    if (result === null) return;
    const { already } = result;
    onDone();
    const toBuilder = {
      label: t("openInBuilder"),
      onClick: () => router.push(ROUTES.AGENT_DETAIL(agentId)),
    };
    if (already) toast.info(t("alreadyOnAgent", { name, agent: agentName }), { action: toBuilder });
    else toast.success(t("addedToAgent", { name, agent: agentName }), { action: toBuilder });
  };

  return (
    <div className="max-h-72 overflow-y-auto">
      {isLoading ? (
        <p className="text-muted-foreground px-2 py-3 text-sm">{t("loadingAgents")}</p>
      ) : agents.length === 0 ? (
        <div className="space-y-2 px-2 py-3 text-sm">
          <p className="text-muted-foreground">{t("noAgentToAddTo")}</p>
          <Button size="sm" variant="outline" onClick={() => router.push(ROUTES.AGENTS)}>
            <Bot className="h-3.5 w-3.5" />
            {t("createAnAgent")}
          </Button>
        </div>
      ) : (
        agents.map((agent) => (
          <button
            key={agent.id}
            type="button"
            disabled={add.isPending}
            onClick={() => pick(agent.id, agent.name)}
            className="hover:bg-accent flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm focus-visible:outline-offset-[-2px] disabled:opacity-50 max-md:min-h-12 max-md:gap-3 max-md:rounded-2xl"
          >
            <AgentAvatar
              agentId={agent.id}
              slug={agent.slug}
              hasAvatar={agent.has_avatar}
              colorSlot={agent.avatar_color}
              size="sm"
            />
            <span className="min-w-0 flex-1 truncate">{agent.name}</span>
            {has.includes(agent.id) && (
              <span className="text-muted-foreground flex shrink-0 items-center gap-1 text-xs">
                <Check className="h-3 w-3" aria-hidden />
                {t("alreadyHasIt")}
              </span>
            )}
          </button>
        ))
      )}
    </div>
  );
}

/**
 * The dialog the creation toast's "Add to an agent" opens (#2072), mounted once
 * in the layout and driven by `useAddToAgentStore`.
 */
export function AddToAgentPrompt() {
  const offer = useAddToAgentStore((state) => state.offer);
  const close = useAddToAgentStore((state) => state.close);
  return <AgentChoiceDialog offer={offer} close={close} />;
}

function AgentChoiceDialog({
  offer,
  close,
}: {
  offer: Pick<AddToAgentProps, "resource" | "name" | "has"> | null;
  close: () => void;
}) {
  const t = useTranslations("agents");

  return (
    <Dialog open={offer !== null} onOpenChange={(open) => !open && close()}>
      <DialogContent className={DIALOG_CONFIRM}>
        {offer !== null && (
          <>
            <DialogHeader>
              <DialogTitle>{t("addNamedToAgent", { name: offer.name })}</DialogTitle>
              <DialogDescription>{t("addToAgentHint")}</DialogDescription>
            </DialogHeader>
            <AgentChoices
              resource={offer.resource}
              name={offer.name}
              has={offer.has}
              onDone={close}
            />
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
