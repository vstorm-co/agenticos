"use client";

import { useState } from "react";
import { UserPlus } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Button,
  Label,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui";
import type { Group } from "@/types/groups";
import type { OrganizationMember } from "@/types";
import type { ShareInput, SharingResourceType } from "@/types/sharing";
import { EditDataConfirm } from "./edit-data-confirm";
import {
  type AccessChoice,
  encodeSubject,
  levelOptions,
  parseSubject,
  shareInput,
  toLevel,
} from "./grants";
import { SubjectPicker } from "./subject-picker";

interface AddShareProps {
  resourceType: SharingResourceType;
  /** Whether the caller may give "including data" - the server's answer, never worked out here. */
  mayGrantEditData: boolean;
  /** Members who do not reach the resource yet - the owner and the shared already left out. */
  members: OrganizationMember[];
  /** Groups the resource is not shared with yet. */
  groups: Group[];
  pending: boolean;
  onShare: (input: ShareInput) => void;
}

/**
 * The row that shares a resource with one more member or group.
 *
 * One picker for both, grouped under two headings, because "who else should
 * reach this" is one question whichever kind of answer it gets - searched by
 * typing a name or an address. It sits at the top of the panel, as a document's
 * share box does: adding somebody is what the panel is opened for, and the list
 * under it is what that changed.
 */
export function AddShare({
  resourceType,
  mayGrantEditData,
  members,
  groups,
  pending,
  onShare,
}: AddShareProps) {
  const t = useTranslations("sharing");
  const [subject, setSubject] = useState("");
  const [level, setLevel] = useState<AccessChoice>(resourceType === "agent" ? "use_only" : "read");
  const [asking, setAsking] = useState(false);
  const empty = members.length === 0 && groups.length === 0;

  function send() {
    onShare(shareInput(parseSubject(subject), level));
    setSubject("");
  }

  // The names the confirmation says, as the picker shows them, by the picker's own values.
  const names = new Map<string, string>([
    ...members.map((member): [string, string] => [
      encodeSubject({ kind: "user", id: member.user_id }),
      member.full_name || member.email,
    ]),
    ...groups.map((group): [string, string] => [
      encodeSubject({ kind: "group", id: group.id }),
      group.name,
    ]),
  ]);

  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-end gap-2 sm:grid-cols-[minmax(0,1fr)_9rem_auto]">
      <div className="col-span-2 min-w-0 space-y-2 sm:col-span-1">
        <Label htmlFor="share-with">{t("addSubject")}</Label>
        <SubjectPicker
          id="share-with"
          members={members}
          groups={groups}
          value={subject}
          onChange={setSubject}
          placeholder={empty ? t("everyoneAlreadyHasAccess") : t("chooseSubject")}
          disabled={empty || pending}
        />
      </div>
      <div className="min-w-0 space-y-2">
        <Label htmlFor="share-level">{t("access")}</Label>
        <Select
          value={level}
          onValueChange={(value) => setLevel(toLevel(value))}
          disabled={pending}
        >
          <SelectTrigger id="share-level" className="touch-hit h-10 w-full">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {levelOptions(resourceType, { mayGrantEditData }).map((option) => (
              <SelectItem key={option.value} value={option.value}>
                {t(option.words)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <Button
        className="touch-hit h-10"
        onClick={() => (level === "edit_data" ? setAsking(true) : send())}
        disabled={subject === "" || pending}
      >
        <UserPlus className="h-4 w-4" />
        {t("share")}
      </Button>
      {asking && (
        <EditDataConfirm
          open
          onOpenChange={setAsking}
          name={names.get(subject) ?? subject}
          kind={parseSubject(subject).kind}
          onConfirm={() => {
            setAsking(false);
            send();
          }}
        />
      )}
    </div>
  );
}
