"use client";

import { useState, type ReactNode } from "react";
import { useTranslations } from "next-intl";

import {
  Button,
  Checkbox,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  Label,
} from "@/components/ui";
import type { AgentCallerList, AgentEnvironment } from "@/types/agents";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";

interface PublishDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** The number the new version will take: one past the newest published. */
  version: number;
  /**
   * Every environment of the agent, so the dialog can say which ones move - or
   * null for an agent nothing reaches through one, like a judge.
   */
  environments: AgentEnvironment[] | null;
  publishing?: boolean;
  draftBreaks?: boolean;
  onTest?: () => void;
  guardNames?: Record<string, string>;
  /**
   * The agents whose published version pins this one. Those the person may
   * republish are offered, ticked, to move onto the new version in the same
   * publish; the rest are named as keeping their pin.
   */
  callers?: AgentCallerList | null;
  /** Called with the ids of the callers left ticked. */
  onConfirm: (updateCallers: string[]) => void | Promise<void>;
  /** What the evals said about this draft, said before it goes live. */
  children?: ReactNode;
}

/**
 * What publishing is about to change, said before it happens.
 *
 * Publishing freezes the draft as a version. Followers take it immediately
 * unless guarded, in which case every guard must pass first; pinned
 * environments stay put. The first publish creates the default environment.
 * A breaking draft test makes retesting the primary action, while publishing
 * remains an explicit choice.
 */
export function PublishDialog({
  open,
  onOpenChange,
  version,
  environments,
  publishing,
  draftBreaks = false,
  onTest,
  guardNames = {},
  callers = null,
  onConfirm,
  children,
}: PublishDialogProps) {
  const t = useTranslations("agents");
  const tUi = useTranslations("ui");
  const defaultEnvironment = environments?.find((environment) => environment.is_default);
  // The ones the person unticked: a caller listed later starts ticked, so a
  // list that arrives after the dialog opens needs no effect to seed it.
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const movable = (callers?.items ?? []).filter((caller) => caller.can_publish);
  const ticked = movable
    .map((caller) => caller.agent_id)
    .filter((agentId) => !unticked.has(agentId));
  const toggle = (agentId: string) =>
    setUnticked((current) => {
      const next = new Set(current);
      if (next.has(agentId)) next.delete(agentId);
      else next.add(agentId);
      return next;
    });
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className={DIALOG_CONFIRM}>
        <DialogHeader>
          <DialogTitle>{t("publishDialogTitle", { version })}</DialogTitle>
          <DialogDescription>{t("publishFreezesDraft", { version })}</DialogDescription>
        </DialogHeader>
        {children}
        {environments !== null && (
          <div className="text-muted-foreground space-y-1.5 text-sm">
            {/* Where this version lands, environment by environment. Publishing
              mints a version and moves only what asked to be moved, so the one
              question worth answering before the click is "what changes for
              people using this agent" - and for most agents the answer is
              nothing until somebody promotes. */}
            {defaultEnvironment === undefined ? (
              <p>{t("publishFirstCreatesProduction", { version })}</p>
            ) : (
              environments.map((environment) => (
                <p key={environment.id}>
                  {environment.tracks_latest
                    ? environment.guard_suite_ids.length > 0
                      ? t("publishGuardedFollower", {
                          name: environment.name,
                          version,
                          guards: environment.guard_suite_ids.every((id) => guardNames[id])
                            ? environment.guard_suite_ids.map((id) => guardNames[id]).join(", ")
                            : t("publishGuardedChecks", {
                                count: environment.guard_suite_ids.length,
                              }),
                        })
                      : t("publishMovesFollower", { name: environment.name, version })
                    : t("publishPinnedStays", {
                        name: environment.name,
                        version: environment.version,
                      })}
                </p>
              ))
            )}
          </div>
        )}
        {callers !== null && (callers.items.length > 0 || callers.hidden > 0) && (
          <fieldset className="space-y-2 text-sm">
            <legend className="mb-1 font-medium">{t("publishCallersTitle")}</legend>
            {movable.length > 0 && (
              <p className="text-muted-foreground">{t("publishCallersExplain", { version })}</p>
            )}
            {callers.items.map((caller) => {
              const id = `publish-caller-${caller.agent_id}`;
              if (!caller.can_publish)
                return (
                  <p key={caller.agent_id} className="text-muted-foreground">
                    {t("publishCallerLocked", { name: caller.name })}
                  </p>
                );
              return (
                <div key={caller.agent_id} className="flex items-start gap-2.5">
                  <Checkbox
                    id={id}
                    checked={!unticked.has(caller.agent_id)}
                    disabled={publishing}
                    onCheckedChange={() => toggle(caller.agent_id)}
                  />
                  <Label htmlFor={id} className="-mt-0.5 text-sm font-normal">
                    {caller.pinned_version === null
                      ? t("publishCallerMoveGone", { name: caller.name, version })
                      : t("publishCallerMove", {
                          name: caller.name,
                          pinned: caller.pinned_version,
                          version,
                        })}
                  </Label>
                </div>
              );
            })}
            {callers.hidden > 0 && (
              <p className="text-muted-foreground">
                {t("publishCallersHidden", { count: callers.hidden })}
              </p>
            )}
          </fieldset>
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={publishing}>
            {tUi("cancel")}
          </Button>
          {draftBreaks && onTest && (
            <Button disabled={publishing} onClick={onTest}>
              {t("publishTestDraft")}
            </Button>
          )}
          <Button
            variant={draftBreaks ? "outline" : "default"}
            disabled={publishing}
            onClick={() => void onConfirm(ticked)}
          >
            {publishing ? "…" : t(draftBreaks ? "publishAnyway" : "publishConfirm")}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
