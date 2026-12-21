import type {
  GrantLevel,
  GrantSubject,
  ResourceGrant,
  ShareInput,
  SharingResourceType,
} from "@/types/sharing";

export type AccessChoice = Exclude<GrantLevel, "edit_data"> | "comment";
type LevelOption = { value: AccessChoice; words: string };
const APP_ACCESS: LevelOption[] = [
  { value: "read", words: "appView" },
  { value: "comment", words: "appComment" },
  { value: "edit", words: "appEdit" },
];
const USE_ONLY_OPTION: LevelOption = { value: "use_only", words: "levelUse" };

/** Each level's word is in the `sharing` catalog; `words` names the key. */
export const LEVEL_OPTIONS: LevelOption[] = [
  { value: "read", words: "levelRead" },
  { value: "use", words: "levelUse" },
  { value: "edit", words: "levelEdit" },
];

/**
 * A level a resource no longer offers, worded to say why, for a grant that still holds it.
 *
 * A dataset's `use` gives no built-in role anything: running evals also needs
 * permission to read runs, and every role that reads runs already runs every
 * dataset. It comes back with custom roles; until then it is not offered.
 */
const RETIRED: Partial<Record<SharingResourceType, LevelOption>> = {
  dataset: { value: "use", words: "levelUseNoEffect" },
};

/** Existing wider grants remain visible in their row, never in the menu. */
export function levelOptions(resourceType: SharingResourceType, held?: GrantLevel): LevelOption[] {
  if (resourceType === "artifact") return APP_ACCESS;
  const retired = RETIRED[resourceType];
  const base: LevelOption[] =
    resourceType === "agent"
      ? [
          USE_ONLY_OPTION,
          { value: "use" as const, words: "levelReadConfiguration" },
          { value: "edit" as const, words: "levelEdit" },
          ...(held === "read"
            ? [{ value: "read" as const, words: "levelReadConfigurationOnly" }]
            : []),
        ]
      : LEVEL_OPTIONS.filter((option) => option.value !== retired?.value);
  return retired !== undefined && held === retired.value ? [...base, retired] : base;
}

/** Radix hands back a plain string; a level the catalog does not know is a bug, not a default. */
export function toLevel(value: string): AccessChoice {
  if (value === "comment") return value;
  const option = [...LEVEL_OPTIONS, USE_ONLY_OPTION].find((candidate) => candidate.value === value);
  // i18n-exempt: a bug in the caller, never shown to a reader
  if (!option) throw new Error(`Unknown grant level: ${value}`);
  return option.value;
}

/** Who a grant is to, in the shape the revoke endpoints are addressed by. */
export function subjectOf(grant: ResourceGrant): GrantSubject {
  return grant.subject_group_id === null
    ? { kind: "user", id: grant.subject_user_id }
    : { kind: "group", id: grant.subject_group_id };
}

/**
 * A grant subject the server could not name is shown by id.
 *
 * Emails are resolved from the organization's members and group names from its
 * groups, so a subject whose membership is gone has neither - and printing the
 * id is more useful than printing nothing when the row still has to be revoked.
 */
export function subjectLabel(grant: ResourceGrant): string {
  return grant.subject_group_id === null
    ? (grant.subject_email ?? grant.subject_user_id)
    : (grant.subject_group_name ?? grant.subject_group_id);
}

/**
 * The picker's value for a subject.
 *
 * A Radix select holds one string, and a member and a group are both bare UUIDs,
 * so the kind travels in the value: `user:<id>` or `group:<id>`.
 */
export function encodeSubject(subject: GrantSubject): string {
  return `${subject.kind}:${subject.id}`;
}

/** The subject a picker value names. Anything else is a bug in the picker, not a default. */
export function parseSubject(value: string): GrantSubject {
  for (const kind of ["user", "group"] as const) {
    const prefix = `${kind}:`;
    if (value.startsWith(prefix) && value.length > prefix.length) {
      return { kind, id: value.slice(prefix.length) };
    }
  }
  // i18n-exempt: a bug in the caller, never shown to a reader
  throw new Error(`Unknown grant subject: ${value}`);
}

/** Commenters can read the app. Only the discussion is writable. */
export function shareInput(subject: GrantSubject, choice: AccessChoice): ShareInput {
  const grant =
    choice === "comment" ? ({ level: "read", discussion: "comment" } as const) : { level: choice };
  return subject.kind === "group"
    ? { subject_group_id: subject.id, ...grant }
    : { subject_user_id: subject.id, ...grant };
}
