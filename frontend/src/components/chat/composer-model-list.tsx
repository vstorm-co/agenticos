"use client";

import { useQuery } from "@tanstack/react-query";
import { Check, Library } from "lucide-react";
import { useTranslations } from "next-intl";
import type { KeyboardEvent } from "react";

import { ModelIcon } from "@/components/icons/model-icon";
import { Skeleton } from "@/components/ui/skeleton";
import { useModelProfiles } from "@/hooks/use-model-providers";
import { usePermissions } from "@/hooks/use-permissions";
import { secretListQuery } from "@/hooks/use-secrets";
import { modelName, usableForAgents } from "@/lib/model-profiles";
import { cn } from "@/lib/utils";
import type { PublishedModel } from "@/types/agents";
import { Perm } from "@/types/permissions";

interface ComposerModelListProps {
  /** The agent's published model, offered first; null when it has none. */
  agentModel: PublishedModel | null;
  /** The chat's model profile, or null while it runs on the agent's own. */
  value: string | null;
  /** A profile id, or null for the agent's own model. */
  onPick: (profileId: string | null) => void;
  /** Opens the whole library; absent for a member who may not add a model. */
  onBrowse?: () => void;
}

const ROW =
  "hover:bg-accent/60 focus-visible:ring-ring flex w-full min-w-0 items-center gap-2.5 rounded-lg px-2 py-2 text-left text-sm outline-none focus-visible:ring-2 focus-visible:ring-inset";

/**
 * What the chat's model button opens on: the agent's own model, then the
 * organization's models that can chat, and the whole library one step further.
 *
 * A pick is a profile, which already carries the provider, the model, the key
 * and the endpoint - the same thing the library saves when it settles on a
 * model - so choosing here and choosing there persist alike. A key's name is
 * shown only where a provider has more than one, the one case it tells two
 * otherwise identical rows apart.
 */
export function ComposerModelList({ agentModel, value, onPick, onBrowse }: ComposerModelListProps) {
  const t = useTranslations("chat.controls");
  const tPicker = useTranslations("chat.modelPicker");
  const { can, isLoading: permissionsLoading } = usePermissions();
  const { profiles, loaded } = useModelProfiles({ enabled: can(Perm.agentsView) });
  const secrets = useQuery({
    ...secretListQuery(),
    enabled: !permissionsLoading && can(Perm.secretsView),
  });
  const keys = secrets.data?.items ?? [];
  const keyName = (provider: string, secretId: string | null): string | null =>
    keys.filter((key) => key.purpose === provider).length > 1
      ? (keys.find((key) => key.id === secretId)?.name ?? null)
      : null;

  const own = agentModel && profiles.find((profile) => profile.id === agentModel.profile_id);
  // The chat's own pick stays listed even once it can no longer be chosen
  // again, so the list never hides what the next message runs on.
  const listed = profiles.filter(
    (profile) =>
      profile.id !== agentModel?.profile_id && (usableForAgents(profile) || profile.id === value),
  );

  const moveFocus = (event: KeyboardEvent<HTMLDivElement>) => {
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    const rows = Array.from(event.currentTarget.querySelectorAll<HTMLButtonElement>("button"));
    if (!rows.length) return;
    event.preventDefault();
    const at = rows.findIndex((row) => row === document.activeElement);
    const next =
      event.key === "Home"
        ? 0
        : event.key === "End"
          ? rows.length - 1
          : (at + (event.key === "ArrowDown" ? 1 : -1) + rows.length) % rows.length;
    rows[next]?.focus();
  };

  return (
    <div data-tour="chat-model-picker" onKeyDown={moveFocus} className="grid gap-px p-1.5">
      <div role="radiogroup" aria-label={t("modelSection")} className="grid gap-px">
        {agentModel && (
          <Row
            selected={value === null}
            onClick={() => onPick(null)}
            model={agentModel.model}
            provider={agentModel.provider}
            name={own ? modelName(own) : agentModel.label || agentModel.model}
            detail={tPicker("agentModel")}
          />
        )}
        {listed.map((profile) => (
          <Row
            key={profile.id}
            selected={value === profile.id}
            onClick={() => onPick(profile.id)}
            model={profile.model}
            provider={profile.provider}
            name={modelName(profile)}
            detail={keyName(profile.provider, profile.secret_id)}
          />
        ))}
        {!loaded && listed.length === 0 && (
          <div aria-hidden className="grid gap-2 px-2 py-2">
            <Skeleton className="h-5 w-3/4" />
            <Skeleton className="h-5 w-2/3" />
          </div>
        )}
      </div>
      {onBrowse && (
        <>
          <div aria-hidden className="bg-border mx-2 my-1 h-px" />
          <button type="button" onClick={onBrowse} className={ROW}>
            <Library aria-hidden className="text-muted-foreground size-4 shrink-0" />
            <span className="truncate">{t("browseModels")}</span>
          </button>
        </>
      )}
    </div>
  );
}

function Row({
  selected,
  onClick,
  model,
  provider,
  name,
  detail,
}: {
  selected: boolean;
  onClick: () => void;
  model: string;
  provider: string;
  name: string;
  detail: string | null;
}) {
  return (
    <button
      type="button"
      role="radio"
      aria-checked={selected}
      onClick={onClick}
      className={cn(ROW, selected && "bg-accent")}
    >
      <ModelIcon model={model} provider={provider} />
      <span className="min-w-0 flex-1 truncate">{name}</span>
      {detail && (
        <span className="text-muted-foreground max-w-[45%] shrink-0 truncate text-xs">
          {detail}
        </span>
      )}
      <Check
        aria-hidden
        className={cn("size-3.5 shrink-0", selected ? "text-foreground" : "invisible")}
      />
    </button>
  );
}
