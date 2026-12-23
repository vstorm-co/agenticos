import { apiClient } from "@/lib/api-client";
import type {
  EditionFile,
  EditionGroup,
  EditionOverview,
  EditionPattern,
  GroupingChange,
  GroupingPreview,
} from "@/types/editions";

/** Which documents, and which of the files that wait for a decision, to read. */
export interface EditionQuery {
  skip?: number;
  limit?: number;
  name_contains?: string;
  group_id?: string;
  waiting_skip?: number;
  waiting_limit?: number;
}

export function fetchEditions(kbId: string, query: EditionQuery): Promise<EditionOverview> {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  return apiClient.get<EditionOverview>(`/kb/${kbId}/editions?${params}`);
}

/** What a change would do. Changes nothing. */
export function previewGrouping(kbId: string, change: GroupingChange): Promise<GroupingPreview> {
  return apiClient.post<GroupingPreview>(`/kb/${kbId}/editions/preview`, change);
}

/** Save a change that was previewed, with the token its preview answered. */
export function saveGrouping(
  kbId: string,
  change: GroupingChange,
  previewToken: string,
): Promise<EditionOverview> {
  return apiClient.post<EditionOverview>(`/kb/${kbId}/editions`, {
    ...change,
    preview_token: previewToken,
  });
}

/** A file on screen: its place is where it stands in the list, the newest version first. */
export interface DraftFile extends EditionFile {
  /** At the same place as the file above it: the same version. */
  joined: boolean;
  /** Added on this screen, so taking it out only takes the addition back. */
  added: boolean;
}

export interface DraftGroup {
  key: string;
  id: string | null;
  name: string;
  files: DraftFile[];
}

/** What is on the screen: the documents, and the files taken out of them. */
export interface GroupingDraft {
  groups: DraftGroup[];
  takenOut: { file: DraftFile; from: string; index: number }[];
}

/** What a file is to another one: a version of its own, a duplicate, or the same version. */
export type FileRelation = "own" | "duplicate" | "same";

/** The files of one group by version, the newest first. */
export function versionsOf(files: readonly DraftFile[]): DraftFile[][] {
  const versions: DraftFile[][] = [];
  for (const file of files) {
    const last = versions.at(-1);
    if (file.joined && last) last.push(file);
    else versions.push([file]);
  }
  return versions;
}

/** The list the versions make. The first file of each stands for it, so it duplicates nothing. */
function listed(versions: DraftFile[][]): DraftFile[] {
  return versions.flatMap((files) =>
    files.map((file, index) =>
      index === 0 ? { ...file, joined: false, is_duplicate: false } : file,
    ),
  );
}

/** Whether a later upload of the same file, in the same version, stands for this one. */
export function isCopy(file: DraftFile, version: readonly DraftFile[]): boolean {
  return (
    file.is_duplicate ||
    version.some(
      (held) =>
        held !== file &&
        held.indexed &&
        !held.is_duplicate &&
        held.filename === file.filename &&
        held.added_at > file.added_at,
    )
  );
}

/**
 * The files a normal search will read, worked out as the server does.
 *
 * Shown until the server has answered for what is on the screen, so that the marks
 * follow an edit at once.
 */
export function currentFiles(files: readonly DraftFile[]): Set<string> {
  const newest = versionsOf(files)
    .map((version) => version.filter((file) => file.indexed))
    .find((version) => version.length > 0);
  if (!newest) return new Set();
  const originals = newest.filter((file) => !isCopy(file, newest));
  const read = originals.length > 0 ? originals : newest.slice(0, 1);
  return new Set(read.map((file) => file.document_id));
}

/** The documents the server answered, ready to be edited. `added` are the files new to them. */
export function draftGroups(
  groups: readonly EditionGroup[],
  added: ReadonlySet<string> = new Set(),
  previous: readonly DraftGroup[] = [],
): DraftGroup[] {
  return groups.map((group) => {
    const files = group.files.toSorted(
      (a, b) =>
        (b.position ?? 0) - (a.position ?? 0) ||
        Number(a.is_duplicate) - Number(b.is_duplicate) ||
        b.added_at.localeCompare(a.added_at),
    );
    return {
      key: group.id ?? keyBefore(group, previous) ?? group.files[0]?.document_id ?? group.name,
      id: group.id,
      name: group.name,
      files: files.map((file, index) => ({
        ...file,
        joined: index > 0 && file.position === files[index - 1]?.position,
        added: added.has(file.document_id),
      })),
    };
  });
}

/** The key a document that is not stored yet had, whichever of its files is first now. */
function keyBefore(group: EditionGroup, previous: readonly DraftGroup[]): string | undefined {
  const files = new Set(group.files.map((file) => file.document_id));
  return previous.find(
    (before) => before.id === null && before.files.some((file) => files.has(file.document_id)),
  )?.key;
}

/**
 * What a preview answered, in the place of the draft it was asked about.
 *
 * A document left without files is not answered but kept: a file that was taken
 * out of it can still be put back. A label left blank stays blank, so that it is not
 * filled in under the hands of somebody typing another.
 */
export function previewedDraft(
  from: GroupingDraft,
  groups: readonly EditionGroup[],
): GroupingDraft {
  const before = new Map(
    from.groups.flatMap((group) => group.files.map((file) => [file.document_id, file] as const)),
  );
  const added = new Set([...before.values()].filter((f) => f.added).map((f) => f.document_id));
  return {
    groups: [
      ...draftGroups(groups, added, from.groups).map((group) => ({
        ...group,
        files: group.files.map((file) =>
          before.get(file.document_id)?.label === "" ? { ...file, label: "" } : file,
        ),
      })),
      ...from.groups.filter((group) => group.files.length === 0),
    ],
    takenOut: from.takenOut,
  };
}

/** A file that is about to become a version of a document. */
export function addedFile(file: {
  document_id: string;
  filename: string;
  added_at: string;
  chunk_count: number;
  indexed: boolean;
  searched_now: boolean;
}): DraftFile {
  return {
    ...file,
    label: null,
    position: null,
    is_duplicate: false,
    decided_by: null,
    searched_after: file.searched_now,
    notes: [],
    joined: false,
    added: true,
  };
}

/** The request the draft stands for. A document left without files is not in it. */
export function draftChange(draft: GroupingDraft, patterns?: EditionPattern[]): GroupingChange {
  return {
    groups: draft.groups
      .filter((group) => group.files.length > 0)
      .map((group) => {
        const versions = versionsOf(group.files);
        return {
          id: group.id,
          name: group.name,
          files: versions.flatMap((files, index) =>
            files.map((file) => ({
              document_id: file.document_id,
              label: file.label ?? "",
              position: versions.length - index,
              is_duplicate: file.is_duplicate,
            })),
          ),
        };
      }),
    not_editions: draft.takenOut.map(({ file }) => file.document_id),
    ...(patterns === undefined ? {} : { patterns }),
  };
}

function withGroup(
  draft: GroupingDraft,
  key: string,
  change: (group: DraftGroup) => DraftGroup,
): GroupingDraft {
  return {
    ...draft,
    groups: draft.groups.map((group) => (group.key === key ? change(group) : group)),
  };
}

export function renameGroup(draft: GroupingDraft, key: string, name: string): GroupingDraft {
  return withGroup(draft, key, (group) => ({ ...group, name }));
}

export function relabelFile(
  draft: GroupingDraft,
  key: string,
  documentId: string,
  label: string,
): GroupingDraft {
  return withGroup(draft, key, (group) => ({
    ...group,
    files: group.files.map((file) => (file.document_id === documentId ? { ...file, label } : file)),
  }));
}

/** The versions without one file, the file, and which version it was in. */
function lifted(files: readonly DraftFile[], documentId: string) {
  const versions = versionsOf(files);
  const at = versions.findIndex((version) => version.some((f) => f.document_id === documentId));
  const file = versions[at]?.find((held) => held.document_id === documentId);
  if (!file) return null;
  const alone = versions[at]?.length === 1;
  const rest = versions
    .map((version) => version.filter((held) => held !== file))
    .filter((version) => version.length > 0);
  return { file, at, alone, rest };
}

/** Whether a file can go a version up or down: one that shares a version can always leave it. */
export function canMove(files: readonly DraftFile[], documentId: string, by: -1 | 1): boolean {
  const from = lifted(files, documentId);
  if (!from) return false;
  return !from.alone || (by === -1 ? from.at > 0 : from.at < from.rest.length);
}

/** Move a file one version up or down. It then stands alone, wherever it stood before. */
export function moveFile(
  draft: GroupingDraft,
  key: string,
  documentId: string,
  by: -1 | 1,
): GroupingDraft {
  return withGroup(draft, key, (group) => {
    const from = lifted(group.files, documentId);
    if (!from || !canMove(group.files, documentId, by)) return group;
    const to = from.alone ? from.at + by : from.at + (by === 1 ? 1 : 0);
    return { ...group, files: listed(from.rest.toSpliced(to, 0, [from.file])) };
  });
}

/** Say what files are to the first of them, which the others are then listed under. */
export function relateFiles(
  draft: GroupingDraft,
  key: string,
  documentIds: readonly string[],
  relation: FileRelation,
): GroupingDraft {
  const [first, ...others] = documentIds;
  if (first === undefined) return draft;
  return relation === "own"
    ? documentIds.reduce((from, id) => relateFile(from, key, id, "own"), draft)
    : others.reduce((from, id) => relateFile(from, key, id, relation, first), draft);
}

function relateFile(
  draft: GroupingDraft,
  key: string,
  documentId: string,
  relation: FileRelation,
  otherId?: string,
): GroupingDraft {
  return withGroup(draft, key, (group) => {
    const from = lifted(group.files, documentId);
    if (!from) return group;
    if (relation === "own") {
      if (from.alone) return group;
      return { ...group, files: listed(from.rest.toSpliced(from.at + 1, 0, [from.file])) };
    }
    const file = { ...from.file, joined: true, is_duplicate: relation === "duplicate" };
    return {
      ...group,
      files: listed(
        from.rest.map((version) =>
          version.some((held) => held.document_id === otherId) ? [...version, file] : version,
        ),
      ),
    };
  });
}

/** Add files as the newest versions, in the order they are given. */
export function addFiles(
  draft: GroupingDraft,
  key: string,
  files: readonly DraftFile[],
): GroupingDraft {
  // A file that is added again is not one to be kept out any more.
  const back = new Set(files.map((file) => file.document_id));
  const wanted = {
    ...draft,
    takenOut: draft.takenOut.filter(({ file }) => !back.has(file.document_id)),
  };
  return withGroup(wanted, key, (group) => ({
    ...group,
    files: [
      ...files.filter((file) => !group.files.some((held) => held.document_id === file.document_id)),
      ...group.files,
    ],
  }));
}

/** Take a file out. One that was added here is simply gone; another is kept to be put back. */
export function takeOut(draft: GroupingDraft, key: string, documentId: string): GroupingDraft {
  const group = draft.groups.find((held) => held.key === key);
  const from = group && lifted(group.files, documentId);
  if (!from) return draft;
  const without = withGroup(draft, key, (held) => ({ ...held, files: listed(from.rest) }));
  return from.file.added
    ? without
    : {
        ...without,
        takenOut: [...without.takenOut, { file: from.file, from: key, index: from.at }],
      };
}

/** Put a file back about where it stood, as a version of its own. */
export function putBack(draft: GroupingDraft, documentId: string): GroupingDraft {
  const taken = draft.takenOut.find(({ file }) => file.document_id === documentId);
  if (!taken) return draft;
  const without = { ...draft, takenOut: draft.takenOut.filter((each) => each !== taken) };
  return withGroup(without, taken.from, (group) => ({
    ...group,
    files: listed(versionsOf(group.files).toSpliced(taken.index, 0, [taken.file])),
  }));
}

/** A label somebody or a pattern gave, or nothing when it is only the file's own name. */
export function givenLabel(label: string, filename: string): string | null {
  const own = filename
    .replace(/\.[A-Za-z][A-Za-z0-9]{0,9}$/, "")
    .slice(0, 64)
    .trim();
  return label === "" || label === own ? null : label;
}
