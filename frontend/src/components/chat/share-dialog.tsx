"use client";

import { Spinner } from "@/components/ui/spinner";
import { useEffect, useMemo, useState } from "react";
import { ArrowLeft, Globe, Lock, X } from "lucide-react";
import { CopyIcon } from "@/components/ui/copy-icon";
import { useTranslations } from "next-intl";
import { toast } from "sonner";

import { MemberIdentity, displayName } from "@/components/orgs/member-identity";
import type { IdentifiedMember } from "@/components/orgs/member-identity";
import { MemberPicker } from "@/components/orgs/member-picker";
import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/ui/icon-button";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useConversationShares, useMembers } from "@/hooks";
import { useCopyToClipboard } from "@/hooks/use-copy-to-clipboard";
import { getErrorMessage } from "@/lib/api-error";
import { DIALOG_BODY, DIALOG_COLUMN, DIALOG_FORM } from "@/lib/dialog-sizes";
import { cn } from "@/lib/utils";
import { serverOrigin } from "@/lib/server-origin";
import { useAuthStore, useOrgStore } from "@/stores";
import type { ConversationShare } from "@/types";

interface ShareDialogProps {
  conversationId: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Replace the mobile conversation list inside its existing modal surface. */
  embedded?: boolean;
}

type Permission = "view" | "edit";

/**
 * What each level looks like, and the order they are offered in.
 *
 * An icon per level in both places it is read - the picker and each row of the
 * access list - because "edit" on a conversation is not self-evident: it carries
 * renaming, archiving, deleting the thread and appending turns, which
 * `ConversationService._may_write` decides and nothing on this dialog used to
 * say. The word is the permission's own catalog key.
 */
const LEVELS: readonly Permission[] = ["view", "edit"];

/** Radix hands back a plain string; a level the catalog does not know is a bug. */
export function toPermission(value: string): Permission {
  // i18n-exempt: a bug in the caller, never shown to a reader
  if (value !== "view" && value !== "edit") {
    // i18n-exempt: the same
    throw new Error(`Unknown conversation permission: ${value}`);
  }
  return value;
}

/**
 * The person a share names, drawn as this application draws a person.
 *
 * Resolved against the organization's members first, so the row carries the face
 * and the name rather than only the address. A share whose member is gone still
 * has to be revocable, so it falls back to whatever the row itself holds - which
 * is the address for a share made by email, and the id otherwise.
 */
export function sharedPerson(
  share: ConversationShare,
  members: readonly IdentifiedMember[],
): IdentifiedMember | null {
  if (share.share_token) return null;
  const known = members.find((member) => member.user_id === share.shared_with);
  if (known) return known;
  const email = share.shared_with_email ?? share.shared_with;
  return email === undefined ? null : { user_id: share.shared_with ?? share.id, email };
}

/**
 * Sharing one conversation: with a person, or by link.
 *
 * Who it is shared with is **picked**, never typed. The product's member picker
 * is a popover over a `cmdk` list - open it and the organization is there, each
 * row a face and a name over the address - where this dialog had an email field
 * with a hand-rolled suggestion list that appeared only once something had been
 * typed. So the default state of the control was a blank box you had to already
 * know the answer to fill, and every mistyped address was a 404 (#931).
 *
 * The API takes the id the picker holds: `shared_with` has always been accepted
 * beside `shared_with_email`, so this is a client change rather than a contract
 * one - and it removes the whole class of "no user with that email" refusals,
 * along with sharing outside the organization by construction (#930's client
 * half).
 *
 * The link half stays its own row, below a separator. A share token is not a
 * person: it has no face, no level to read against a name, and putting it in the
 * same row as one made both harder to read.
 */
export function ShareDialog({
  conversationId,
  open,
  onOpenChange,
  embedded = false,
}: ShareDialogProps) {
  const tErrors = useTranslations("errors");
  const tc = useTranslations("common");
  const t = useTranslations("chat");
  const tSharing = useTranslations("sharing");
  const {
    shares,
    isLoading,
    error,
    shareConversation,
    fetchShares,
    revokeShare,
    changePermission,
  } = useConversationShares();
  const activeOrgId = useOrgStore((state) => state.activeOrgId);
  const currentUserId = useAuthStore((state) => state.user?.id);
  const { members, error: membersError, fetchMembers } = useMembers(activeOrgId ?? "");
  const [picked, setPicked] = useState<string | null>(null);
  const [permission, setPermission] = useState<Permission>("view");
  const [generatedLink, setGeneratedLink] = useState<ConversationShare | null>(null);
  const [isSharing, setIsSharing] = useState(false);
  const [isGeneratingLink, setIsGeneratingLink] = useState(false);
  const [revokingId, setRevokingId] = useState<string | null>(null);

  // Somebody who already has access is not a candidate, and neither is the
  // reader: offering either is a row that answers "already shared" or "cannot
  // share with yourself" after the click rather than before it. Every option the
  // picker offers can succeed.
  const candidates = useMemo(() => {
    const already = new Set(shares.map((share) => share.shared_with));
    return members.filter(
      (member) => member.user_id !== currentUserId && !already.has(member.user_id),
    );
  }, [members, shares, currentUserId]);

  useEffect(() => {
    if (open && conversationId) {
      fetchShares(conversationId);
    }
  }, [open, conversationId, fetchShares]);

  const handleShare = async (userId: string) => {
    setIsSharing(true);
    try {
      await shareConversation(conversationId, { shared_with: userId, permission });
      setPicked(null);
      toast.success(t("conversationShared"));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("failedToShare")));
    } finally {
      setIsSharing(false);
    }
  };

  const handleGenerateLink = async () => {
    setIsGeneratingLink(true);
    try {
      const share = await shareConversation(conversationId, {
        generate_link: true,
        // Always view, whatever the picker above says. A token reaches exactly
        // one route - `GET /conversations/shared/{token}` - so there is no
        // token-authorised write to grant, and an `edit` link would promise
        // renaming, archiving and appending that the surface cannot do (#931).
        permission: "view",
      });
      if (share?.share_token) {
        setGeneratedLink(share);
        toast.success(t("linkGenerated"));
      }
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("failedToGenerateLink")));
    } finally {
      setIsGeneratingLink(false);
    }
  };

  const [changingId, setChangingId] = useState<string | null>(null);
  // Radix calls this only for a level other than the one shown, so every call is a change.
  const handleChange = async (share: ConversationShare, next: Permission) => {
    setChangingId(share.id);
    try {
      await changePermission(conversationId, share.id, next);
      toast.success(t("accessChanged"));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("failedToChangeAccess")));
    } finally {
      setChangingId(null);
    }
  };

  const handleRevoke = async (share: ConversationShare) => {
    setRevokingId(share.id);
    try {
      await revokeShare(conversationId, share.id);
      if (share.id === generatedLink?.id) setGeneratedLink(null);
      toast.success(t("accessRevoked"));
    } catch (err) {
      toast.error(getErrorMessage(err, tErrors, t("failedToRevoke")));
    } finally {
      setRevokingId(null);
    }
  };

  // The chosen member rather than the id, and the difference matters while the
  // shares are being refetched: an answer that says somebody already has access
  // takes them out of `candidates`, and a button enabled on the id alone would
  // then submit a share the server refuses.
  const chosen = candidates.find((member) => member.user_id === picked);
  // People and the link apart: a share token has no face and no level to read
  // against a name, so it is the general access below rather than a row here.
  const people = shares.flatMap((share) => {
    const person = sharedPerson(share, members);
    return person ? [{ share, person }] : [];
  });
  const linkShare = shares.find((share) => share.share_token) ?? generatedLink;
  const link = linkShare?.share_token ? `${serverOrigin()}/shared/${linkShare.share_token}` : null;

  const content = (
    <div className={cn(DIALOG_BODY, "space-y-6")}>
      <div className="space-y-2">
        <div className="grid grid-cols-2 items-center gap-2 sm:grid-cols-[minmax(0,1fr)_auto_auto]">
          <div className="col-span-2 min-w-0 sm:col-span-1 [&>button]:min-h-10 [&>button]:w-full [&>button]:justify-start pointer-coarse:[&>button]:min-h-9">
            <MemberPicker
              members={candidates}
              selected={picked === null ? [] : [picked]}
              onToggle={(userId) => setPicked((current) => (current === userId ? null : userId))}
              label={() => (chosen ? displayName(chosen) : t("choosePerson"))}
              scope={t("shareConversationTitle")}
              disabled={candidates.length === 0 || isSharing}
            />
          </div>
          <Select
            value={permission}
            onValueChange={(v) => setPermission(toPermission(v))}
            disabled={isSharing}
          >
            <SelectTrigger
              className="touch-hit h-10 w-full sm:w-28"
              aria-label={t("accessLevel")}
              // What the level permits, on hover rather than as a line under the
              // row: "edit" on a chat is rename, archive, delete and append.
              title={permission === "edit" ? t("editMeans") : t("viewMeans")}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {LEVELS.map((level) => (
                <SelectItem key={level} value={level}>
                  {t(level)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            // The narrowing *is* the guard: the button is disabled with
            // nobody picked, so a handler that re-checked would hold a
            // branch nothing can reach.
            onClick={chosen === undefined ? undefined : () => void handleShare(chosen.user_id)}
            disabled={isLoading || isSharing || chosen === undefined}
            className="shrink-0"
          >
            {isSharing && <Spinner className="h-4 w-4" aria-hidden />}
            {tSharing("share")}
          </Button>
        </div>
        {/* Said, because the picker is the only way to name somebody: a
                members request that failed would otherwise leave it empty and
                disabled with no explanation and nothing to press. */}
        {membersError !== null && (
          <p className="text-destructive-ink flex flex-wrap items-center gap-2 text-xs">
            {t("membersCouldNotBeRead")}
            <Button variant="ghost" size="sm" onClick={() => fetchMembers()}>
              {tc("retry")}
            </Button>
          </p>
        )}
      </div>

      {error != null && (
        <div role="alert" className="text-destructive-ink space-y-1 text-sm">
          <p>{error}</p>
          <Button variant="ghost" size="sm" onClick={() => void fetchShares(conversationId)}>
            {tc("retry")}
          </Button>
        </div>
      )}
      <section className="space-y-2">
        <h3 className="text-sm font-medium">{tSharing("peopleWithAccess")}</h3>
        {isLoading && people.length === 0 ? (
          <p role="status" className="text-muted-foreground flex items-center gap-2 text-sm">
            <Spinner className="size-4" aria-hidden />
            {tc("loading")}
          </p>
        ) : error != null && people.length === 0 ? null : people.length === 0 ? (
          <p className="text-muted-foreground text-sm">{tSharing("notSharedWithAnyone")}</p>
        ) : (
          <ul className="divide-border divide-y rounded-xl border">
            {people.map(({ share, person }) => (
              <li key={share.id} className="flex items-center gap-3 px-3 py-2">
                <MemberIdentity member={person} className="min-w-0 flex-1" />
                {/* Changed in place: revoking and sharing again was the only
                        way to turn a reader into an editor, or back. */}
                <Select
                  value={share.permission}
                  onValueChange={(v) => void handleChange(share, toPermission(v))}
                  disabled={changingId !== null || revokingId !== null}
                >
                  <SelectTrigger
                    className="touch-hit h-10 w-24 shrink-0"
                    aria-label={t("accessLevelFor", { name: displayName(person) })}
                    aria-busy={changingId === share.id}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {LEVELS.map((level) => (
                      <SelectItem key={level} value={level}>
                        {t(level)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                <IconButton
                  size="icon"
                  onClick={() => handleRevoke(share)}
                  disabled={changingId !== null || revokingId !== null}
                  className="text-muted-foreground hover:text-foreground touch-hit size-10 shrink-0"
                  aria-label={t("revokeAccess")}
                >
                  {revokingId === share.id ? <Spinner /> : <X />}
                </IconButton>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* One row, as a document's share box draws it: who can open it, and
          the link to copy once anyone with it can. */}
      <section className="space-y-2">
        <h3 className="text-sm font-medium">{tSharing("generalAccess")}</h3>
        <div className="flex items-center gap-3">
          <span className="bg-muted flex size-8 shrink-0 items-center justify-center rounded-full">
            {link ? (
              <Globe className="size-4" aria-hidden />
            ) : (
              <Lock className="size-4" aria-hidden />
            )}
          </span>
          <Select
            value={link ? "link" : "restricted"}
            onValueChange={(value) => {
              if (value === "link") void handleGenerateLink();
              else if (linkShare) void handleRevoke(linkShare);
            }}
            disabled={isLoading || isGeneratingLink || changingId !== null || revokingId !== null}
          >
            <SelectTrigger
              className="touch-hit h-10 w-auto min-w-0 flex-1 sm:flex-none"
              aria-label={tSharing("generalAccess")}
              aria-busy={isGeneratingLink || revokingId === linkShare?.id}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="restricted">{t("restricted")}</SelectItem>
              <SelectItem value="link">{t("anyoneWithLink")}</SelectItem>
            </SelectContent>
          </Select>
          {link && <CopyLinkButton url={link} label={t("copyShareLink")} />}
        </div>
      </section>
    </div>
  );
  if (embedded)
    return (
      <div className="flex min-h-0 flex-1 flex-col gap-4 p-4">
        <div className="shrink-0 space-y-2">
          <Button autoFocus variant="ghost" size="sm" onClick={() => onOpenChange(false)}>
            <ArrowLeft className="size-4" aria-hidden />
            {tc("back")}
          </Button>
          <h3 className="text-base font-semibold">{t("shareConversationTitle")}</h3>
        </div>
        {content}
      </div>
    );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent
        mobilePresentation="sheet"
        className={cn(DIALOG_FORM, DIALOG_COLUMN)}
        aria-describedby={undefined}
      >
        <DialogHeader>
          <DialogTitle>{t("shareConversationTitle")}</DialogTitle>
        </DialogHeader>

        {/* Drawn as a document's share box, the one permission screen most
            people already know: add somebody, the people with access, and the
            general access a link gives - the same three parts the agent's
            Share panel has. */}
        {content}
      </DialogContent>
    </Dialog>
  );
}

/** The link's one action, named: an icon alone beside a select read as part of it. */
function CopyLinkButton({ url, label }: { url: string; label: string }) {
  const tc = useTranslations("common");
  const tCopy = useTranslations("chat.copy");
  const { copy, copied } = useCopyToClipboard();
  return (
    <Button
      type="button"
      variant="outline"
      className="touch-hit h-10 shrink-0"
      onClick={async () => {
        if (!(await copy(url))) toast.error(tc("copyFailed"));
      }}
    >
      <CopyIcon copied={copied} className="size-4" />
      {copied ? tCopy("copied") : label}
    </Button>
  );
}
