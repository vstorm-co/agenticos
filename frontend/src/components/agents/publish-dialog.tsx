"use client";

import { useCallback, useState, type ReactNode } from "react";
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
import { PublishButton } from "@/components/ui/publish-button";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";

/** How many callers one publish may move: the backend's `MAX_UPDATE_CALLERS`. */
export const MAX_UPDATE_CALLERS = 50;

export type PublishCallers =
  { status: "loading" } | { status: "failed" } | { status: "ready"; list: AgentCallerList };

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
   * The agents whose published version pins this one, or where asking for them
   * stands. The person selects which eligible callers move onto the new version
   * in the same publish; the rest keep their pin.
   * Left out where no agent can pin this one.
   */
  callers?: PublishCallers;
  /** Called with the ids of the callers left ticked; answers whether the version went live. */
  onConfirm: (updateCallers: string[]) => Promise<boolean>;
  /** Called once the button has said so, or the dialog was closed on it: what comes next. */
  onPublished: (version: number) => void;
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
  onConfirm,
  onPublished,
  version,
  ...body
}: PublishDialogProps) {
  // Kept from the click: once it is out, the next version is another one.
  const [live, setLive] = useState<number | null>(null);
  const finish = useCallback(
    (published: number) => {
      setLive(null);
      onOpenChange(false);
      onPublished(published);
    },
    [onOpenChange, onPublished],
  );
  return (
    <Dialog
      open={open}
      onOpenChange={(next) => (live !== null && !next ? finish(live) : onOpenChange(next))}
    >
      <DialogContent className={DIALOG_CONFIRM}>
        {/* Mounted only while open, so the choices of a cancelled dialog do not
          carry over into the next publish. */}
        <PublishDialogBody
          onOpenChange={onOpenChange}
          version={live ?? version}
          live={live}
          onSettled={finish}
          onConfirm={async (callers) => {
            if (await onConfirm(callers)) setLive(version);
          }}
          {...body}
        />
      </DialogContent>
    </Dialog>
  );
}

function PublishDialogBody({
  onOpenChange,
  version,
  environments,
  publishing,
  draftBreaks = false,
  onTest,
  guardNames = {},
  callers,
  onConfirm,
  live,
  onSettled,
  children,
}: Omit<PublishDialogProps, "open" | "onConfirm" | "onPublished"> & {
  onConfirm: (updateCallers: string[]) => Promise<void>;
  live: number | null;
  onSettled: (published: number) => void;
}) {
  const t = useTranslations("agents");
  const tUi = useTranslations("ui");
  const defaultEnvironment = environments?.find((environment) => environment.is_default);
  const list = callers?.status === "ready" ? callers.list : null;
  const movable = (list?.items ?? []).filter((caller) => caller.can_publish);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const isTicked = (agentId: string) => selected.has(agentId);
  const ticked = movable.map((caller) => caller.agent_id).filter(isTicked);
  const full = ticked.length >= MAX_UPDATE_CALLERS;
  const toggle = (agentId: string) =>
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(agentId)) next.delete(agentId);
      else next.add(agentId);
      return next;
    });
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t("publishDialogTitle", { version })}</DialogTitle>
        <DialogDescription>{t("publishFreezesDraft", { version })}</DialogDescription>
      </DialogHeader>
      {children}
      {environments !== null && (
        <div className="text-muted-foreground space-y-2 text-sm">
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
      {callers?.status === "failed" && (
        <p className="text-muted-foreground text-sm">{t("publishCallersFailed")}</p>
      )}
      {list !== null && (list.items.length > 0 || list.hidden > 0) && (
        <fieldset className="space-y-2 text-sm">
          <legend className="mb-1 font-medium">{t("publishCallersTitle")}</legend>
          {movable.length > 0 && (
            <p className="text-muted-foreground">{t("publishCallersExplain", { version })}</p>
          )}
          {movable.length > MAX_UPDATE_CALLERS && (
            <p className="text-muted-foreground">
              {t("publishCallersLimit", { max: MAX_UPDATE_CALLERS })}
            </p>
          )}
          {list.items.map((caller) => {
            const id = `publish-caller-${caller.agent_id}`;
            if (!caller.can_publish)
              return (
                <p key={caller.agent_id} className="text-muted-foreground">
                  {t("publishCallerLocked", { name: caller.name })}
                </p>
              );
            return (
              <div key={caller.agent_id} className="flex items-start gap-2">
                <Checkbox
                  id={id}
                  checked={isTicked(caller.agent_id)}
                  disabled={publishing || (full && !isTicked(caller.agent_id))}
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
          {list.hidden > 0 && (
            <p className="text-muted-foreground">
              {t("publishCallersHidden", { count: list.hidden })}
            </p>
          )}
        </fieldset>
      )}
      <DialogFooter>
        <Button
          variant="outline"
          onClick={() => onOpenChange(false)}
          disabled={publishing || live !== null}
        >
          {tUi("cancel")}
        </Button>
        {draftBreaks && onTest && (
          <Button disabled={publishing || live !== null} onClick={onTest}>
            {t("publishTestDraft")}
          </Button>
        )}
        <PublishButton
          publishing={publishing}
          live={live}
          onSettled={onSettled}
          variant={draftBreaks ? "outline" : "default"}
          // Not before the callers are known: publishing then would move none
          // of them, without the person having decided that.
          disabled={callers?.status === "loading"}
          onClick={() => void onConfirm(ticked)}
        >
          {t(draftBreaks ? "publishAnyway" : "publishConfirm")}
        </PublishButton>
      </DialogFooter>
    </>
  );
}
