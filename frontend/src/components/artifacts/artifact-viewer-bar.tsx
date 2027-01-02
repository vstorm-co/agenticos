"use client";

import { useEffect, useId, useRef, useState } from "react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { PhoneResourceIcon } from "@/components/ui/phone-resource-row";
import { DIALOG_CONFIRM } from "@/lib/dialog-sizes";
import { useEdgeSwipe } from "@/hooks/use-edge-swipe";
import Link from "next/link";
import {
  Archive,
  ArrowLeft,
  Bell,
  BellOff,
  Building2,
  CircleHelp,
  Globe,
  Lock,
  MessageSquare,
  MoreHorizontal,
  Pencil,
  ShieldOff,
  Sparkles,
  UserRoundCog,
  GitPullRequest,
  Trash2,
  UserPlus,
  AppWindow,
} from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Badge,
  Button,
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
  IconButton,
  IconTooltip,
  InlineRename,
} from "@/components/ui";
import { AppMode } from "./app-mode";
import { UseTemplateButton } from "./use-template-button";
import { ArtifactActionsMenu } from "@/components/artifacts/artifact-actions-menu";
import { LiveBadge, type LiveHealth } from "@/components/artifacts/live-badge";
import { usePageTips } from "@/components/onboarding/restart-tour-button";
import { ROUTES } from "@/lib/constants";
import type { ArtifactActionView, ArtifactDetail } from "@/types/artifact";

/** The longest title; `ArtifactUpdate.title` in the service's schema. */
const MAX_TITLE = 200;

/**
 * How far one artifact reaches, in a word, beside its title.
 *
 * "Only people with access" rather than "Private": a private artifact may still
 * carry grants, which this page does not load, and naming it private would tell
 * its owner nobody else can open it when somebody can.
 */
export function AccessBadge({
  artifact,
}: {
  artifact: Pick<ArtifactDetail, "public_url" | "visibility">;
}) {
  const t = useTranslations("artifacts");
  const [Icon, label] =
    artifact.public_url !== null
      ? [Globe, t("accessPublic")]
      : artifact.visibility === "org"
        ? [Building2, t("sharedOrg")]
        : [Lock, t("accessRestricted")];
  return (
    <span
      className="text-muted-foreground max-md:bg-background inline-flex shrink-0 items-center max-md:absolute max-md:-end-1 max-md:-bottom-1 max-md:size-5 max-md:justify-center max-md:rounded-full"
      role="img"
      aria-label={label}
      title={label}
    >
      <Icon className="size-3.5" aria-hidden />
    </span>
  );
}

interface ArtifactViewerBarProps {
  backHref?: string | null;
  /** Null while it loads, or once it turned out not to be available. */
  artifact: ArtifactDetail | null;
  /** How the shown version's live data stands; absent when it reads none. */
  live?: LiveHealth;
  /** What the page may ask to run for this viewer; the menu is drawn only when there is some. */
  actions?: readonly ArtifactActionView[];
  /** The version picker, which only the loaded page has. */
  children?: React.ReactNode;
  onShare?: () => void;
  onEdit?: () => void;
  onComments?: () => void;
  /** Open comments, beside their button; the number is left out at none. */
  comments?: number;
  /** Opens the conversation with the agent that made it, beside the page. */
  onAsk?: () => void;
  onArchive?: () => void;
  onDelete?: () => void;
  /** Turns the caller's notifications about this page on or off. */
  onFollow?: () => void;
  /** Stops the audience reading the page's data; offered while it does. */
  onWithdrawConsent?: () => void;
  /** Opens the dialog that hands the page to another member; offered to who may. */
  onChangeOwner?: () => void;
  /** How many requests wait on the caller to decide; a badge draws only above zero. */
  waitingRequests?: number;
  /** Opens the Share dialog on its Requests. */
  onRequests?: () => void;
  /** Retitles the page; offered to who may edit it while it is not archived. */
  onRename?: (title: string) => Promise<unknown>;
}

/**
 * The one strip of console above an artifact: the way back, what it is and who
 * reaches it, and what people come to do - edit, comment, share. The rest waits in
 * a menu. Archive and Delete sit behind a menu, not beside
 * Share: each takes the page away from everyone who reads it. An archived page
 * has nothing to share - it serves nobody - so only the menu is left, without
 * Archive.
 */
export function ArtifactViewerBar({
  artifact,
  live,
  actions = [],
  children,
  onShare,
  onEdit,
  onComments,
  comments = 0,
  onAsk,
  onArchive,
  onDelete,
  onFollow,
  onWithdrawConsent,
  onChangeOwner,
  waitingRequests = 0,
  backHref = null,
  onRequests,
  onRename,
}: ArtifactViewerBarProps) {
  useEdgeSwipe();
  const t = useTranslations("artifacts");
  const tc = useTranslations("common");
  const phone = usePhoneLayout();
  const showTips = usePageTips();
  const [controlsOpen, setControlsOpen] = useState(false);
  const controlsId = useId();
  const controlsButton = useRef<HTMLButtonElement>(null);
  const [renaming, setRenaming] = useState(false);
  const titleField = useRef<HTMLInputElement>(null);
  const renamable =
    artifact !== null && artifact.can_edit && artifact.archived_at === null && onRename;
  useEffect(() => {
    if (!controlsOpen || phone) return;
    const close = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      setControlsOpen(false);
      controlsButton.current?.focus();
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [controlsOpen, phone]);

  const focusRename = (event: Event) => {
    if (!titleField.current) return;
    event.preventDefault();
    titleField.current.focus();
  };
  const work = useTranslations("appWorkspace");
  const tips = useTranslations("onboarding");
  const toolbar = (
    <>
      {children}
      <ArtifactActionsMenu actions={actions} />
    </>
  );
  const command = (run?: () => void) => () => {
    setControlsOpen(false);
    run?.();
  };
  const commands = artifact &&
    (onFollow ||
      artifact.can_edit ||
      artifact.may_change_owner ||
      (artifact.discussion && artifact.current_version)) && (
      <>
        {onFollow && (
          <AppCommand onSelect={command(onFollow)}>
            {artifact.following ? <BellOff aria-hidden /> : <Bell aria-hidden />}
            {t(artifact.following ? "unfollow" : "follow")}
          </AppCommand>
        )}
        {artifact.discussion && artifact.current_version && !artifact.archived_at && (
          <UseTemplateButton artifactId={artifact.id} />
        )}
        {renamable && (
          <AppCommand onSelect={command(() => setRenaming(true))}>
            <Pencil aria-hidden /> {tc("rename")}
          </AppCommand>
        )}
        {artifact.consent?.may_withdraw === true && artifact.consent.shared && (
          <AppCommand onSelect={command(onWithdrawConsent)}>
            <ShieldOff aria-hidden /> {t("consent.withdraw")}
          </AppCommand>
        )}
        {artifact.may_change_owner && (
          <AppCommand onSelect={command(onChangeOwner)}>
            <UserRoundCog aria-hidden /> {t("changeOwner.menu")}
          </AppCommand>
        )}
        {!phone && showTips && (
          <AppCommand onSelect={showTips}>
            <CircleHelp aria-hidden /> {tips("pageHelp")}
          </AppCommand>
        )}
        {artifact.can_edit && artifact.archived_at === null && (
          <AppCommand onSelect={command(onArchive)}>
            <Archive aria-hidden /> {t("archive")}
          </AppCommand>
        )}
        {artifact.can_edit && (
          <AppCommand onSelect={command(onDelete)}>
            <Trash2 aria-hidden /> {tc("delete")}
          </AppCommand>
        )}
      </>
    );
  const sharing = artifact && (
    <>
      {onAsk && (
        <Button size="sm" variant="ghost" onClick={command(onAsk)}>
          <Sparkles aria-hidden />
          {t("chat.open")}
        </Button>
      )}
      {onComments && (
        <Button size="sm" variant="ghost" onClick={command(onComments)}>
          <MessageSquare aria-hidden />
          {work("comments")}
          {comments > 0 && (
            <span className="text-muted-foreground tabular-nums" aria-hidden>
              {comments}
            </span>
          )}
        </Button>
      )}
      {waitingRequests > 0 && (
        <Button
          size="sm"
          variant="outline"
          aria-label={t("requests.waiting", { count: waitingRequests })}
          data-tour="artifact-requests"
          onClick={command(onRequests)}
        >
          <GitPullRequest className="size-4" aria-hidden />
          <span aria-hidden>{t("requests.title")}</span>
          <Badge variant="warning" aria-hidden>
            {waitingRequests}
          </Badge>
        </Button>
      )}
      {artifact.archived_at === null && (
        <Button variant={phone ? "ghost" : "default"} size="sm" onClick={command(onShare)}>
          <UserPlus className="size-4" aria-hidden />
          {t("share")}
        </Button>
      )}
    </>
  );
  return (
    <header
      data-tour="artifact-strip"
      className="relative flex shrink-0 items-center gap-2 px-3 pt-3 pb-2 max-md:z-40 max-md:flex-wrap max-md:py-3 md:min-h-12 md:py-1.5"
    >
      <IconButton
        asChild
        aria-label={backHref ? t("backToConversation") : t("backToArtifacts")}
        className="max-md:bg-background max-md:size-11 max-md:rounded-full max-md:border"
      >
        <Link data-phone-back href={backHref ?? ROUTES.ARTIFACTS}>
          <ArrowLeft className="h-4 w-4" />
        </Link>
      </IconButton>
      {/* Keep the controls outside the frame. An embedded app can put a target
          or title at either top corner, even while the strip is collapsed. */}
      <div className="flex min-w-0 flex-1 items-center gap-3 md:basis-0">
        {artifact !== null && (
          <>
            {phone && !renaming && (
              <span className="relative shrink-0">
                <PhoneResourceIcon>
                  <AppWindow />
                </PhoneResourceIcon>
                <AccessBadge artifact={artifact} />
              </span>
            )}
            <h1 className="text-foreground min-w-0 truncate text-sm font-semibold max-md:text-base max-md:tracking-tight">
              {renamable && (!phone || renaming) ? (
                <InlineRename
                  value={artifact.title}
                  maxLength={MAX_TITLE}
                  onRename={onRename}
                  editing={renaming}
                  onEditingChange={setRenaming}
                  fieldRef={titleField}
                  className="mx-0 max-w-full px-0 max-md:min-h-11"
                />
              ) : (
                artifact.title
              )}
            </h1>
            {artifact.environment_name !== null && (
              <Badge
                variant="outline"
                className="hidden max-w-32 shrink-0 truncate md:inline-block"
                title={t("environmentBadge")}
              >
                {artifact.environment_name}
              </Badge>
            )}
            {!phone && <AccessBadge artifact={artifact} />}
          </>
        )}
      </div>
      {!phone && onEdit && <AppMode preview change={onEdit} />}
      <div className="flex items-center gap-2 md:min-w-0 md:flex-1 md:basis-0 md:justify-end">
        {live !== undefined && (
          <span className="max-md:bg-background/95 shrink-0 max-md:rounded-full max-md:border max-md:px-3 max-md:py-2 max-md:shadow-sm">
            <LiveBadge health={live} />
          </span>
        )}
        {phone && !renaming && artifact && onEdit && (
          <Button
            size="sm"
            variant="ghost"
            aria-label={work("edit")}
            className="size-11 shrink-0 rounded-full border p-0"
            onClick={onEdit}
          >
            <Pencil aria-hidden />
          </Button>
        )}
        {artifact !== null && (
          <IconButton
            ref={controlsButton}
            aria-label={t("viewerControls")}
            aria-expanded={controlsOpen}
            aria-controls={controlsId}
            aria-describedby={waitingRequests > 0 ? `${controlsId}-waiting` : undefined}
            onClick={() => setControlsOpen(!controlsOpen)}
            aria-haspopup="dialog"
            className="bg-background/95 pointer-events-auto relative size-11 rounded-full border shadow-sm md:hidden"
          >
            <MoreHorizontal aria-hidden />
            {waitingRequests > 0 && (
              <>
                <span id={`${controlsId}-waiting`} className="sr-only">
                  {t("requests.waiting", { count: waitingRequests })}
                </span>
                <Badge variant="warning" aria-hidden className="absolute -top-1 -right-1">
                  {waitingRequests}
                </Badge>
              </>
            )}
          </IconButton>
        )}
        {artifact !== null &&
          (phone ? (
            <Dialog open={controlsOpen} onOpenChange={setControlsOpen}>
              <DialogContent
                id={controlsId}
                mobilePresentation="sheet"
                className={DIALOG_CONFIRM}
                onCloseAutoFocus={focusRename}
              >
                <DialogHeader>
                  <DialogTitle>{t("viewerControls")}</DialogTitle>
                </DialogHeader>
                <div data-action-rows className="min-h-0 overflow-y-auto overscroll-contain">
                  {sharing}
                  {toolbar}
                  {commands && <div className="mt-1 border-t pt-1">{commands}</div>}
                </div>
              </DialogContent>
            </Dialog>
          ) : (
            <div id={controlsId} className="flex min-w-0 items-center gap-1 max-md:hidden">
              {/* Only these scroll in a narrow bar: a menu whose button had scrolled
                  away would open out of reach. */}
              <div className="flex min-w-0 items-center gap-1 overflow-x-auto">
                {toolbar}
                {sharing}
              </div>
              {commands && (
                <DropdownMenu>
                  <IconTooltip
                    label={t("moreActions")}
                    contentClassName="border-border/60 bg-popover text-muted-foreground rounded-lg border px-2 py-1 text-xs leading-4 shadow-sm"
                  >
                    <DropdownMenuTrigger asChild>
                      <IconButton
                        aria-label={t("moreActions")}
                        tooltip={false}
                        className="text-muted-foreground hover:bg-foreground/5 hover:text-foreground active:bg-foreground/10 aria-expanded:bg-foreground/[0.07] aria-expanded:text-foreground shrink-0 focus-visible:-outline-offset-2"
                        data-tour={artifact.may_change_owner ? "artifact-change-owner" : undefined}
                      >
                        <MoreHorizontal className="h-4 w-4" />
                      </IconButton>
                    </DropdownMenuTrigger>
                  </IconTooltip>
                  <DropdownMenuContent align="end" onCloseAutoFocus={focusRename}>
                    {commands}
                  </DropdownMenuContent>
                </DropdownMenu>
              )}
            </div>
          ))}
      </div>
    </header>
  );
}

function AppCommand({ children, onSelect }: { children: React.ReactNode; onSelect?: () => void }) {
  return usePhoneLayout() ? (
    <button type="button" className="flex [&_svg]:size-4" onClick={onSelect}>
      {children}
    </button>
  ) : (
    <DropdownMenuItem className="[&_svg]:size-4" onSelect={onSelect}>
      {children}
    </DropdownMenuItem>
  );
}
