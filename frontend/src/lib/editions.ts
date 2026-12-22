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
  token: string,
): Promise<EditionOverview> {
  return apiClient.post<EditionOverview>(`/kb/${kbId}/editions`, { ...change, token });
}

/** A file on screen: its place is where it stands in the list. */
export interface DraftFile extends EditionFile {
  /** The same version as the file above it, such as a PDF beside its Word original. */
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
  takenOut: { file: DraftFile; from: string }[];
}

/** The documents the server answered, ready to be edited. `added` are the files new to them. */
export function draftGroups(
  groups: readonly EditionGroup[],
  added: ReadonlySet<string> = new Set(),
  previous: readonly DraftGroup[] = [],
): DraftGroup[] {
  return groups.map((group) => ({
    key: group.id ?? keyBefore(group, previous) ?? group.files[0]?.document_id ?? group.name,
    id: group.id,
    name: group.name,
    files: group.files.map((file, index) => ({
      ...file,
      joined: index > 0 && file.position === group.files[index - 1]?.position,
      added: added.has(file.document_id),
    })),
  }));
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
 * out of it can still be put back.
 */
export function previewedDraft(
  from: GroupingDraft,
  groups: readonly EditionGroup[],
): GroupingDraft {
  const added = new Set(
    from.groups.flatMap((group) =>
      group.files.filter((file) => file.added).map((file) => file.document_id),
    ),
  );
  return {
    groups: [
      ...draftGroups(groups, added, from.groups),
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
  searched_now: boolean;
}): DraftFile {
  return {
    ...file,
    label: null,
    position: null,
    decided_by: null,
    searched_after: file.searched_now,
    notes: [],
    joined: false,
    added: true,
  };
}

/** The request the draft stands for. A document left without files is not in it. */
export function draftChange(draft: GroupingDraft, pattern?: EditionPattern | null): GroupingChange {
  return {
    groups: draft.groups
      .filter((group) => group.files.length > 0)
      .map((group) => {
        let position = 0;
        return {
          id: group.id,
          name: group.name,
          files: group.files.map((file) => {
            if (!file.joined) position += 1;
            return { document_id: file.document_id, label: file.label ?? "", position };
          }),
        };
      }),
    not_editions: draft.takenOut.map(({ file }) => file.document_id),
    ...(pattern === undefined ? {} : { pattern }),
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

/** The first file stands beside nothing. */
function settled(files: DraftFile[]): DraftFile[] {
  return files.map((file, index) =>
    index === 0 && file.joined ? { ...file, joined: false } : file,
  );
}

export function renameGroup(draft: GroupingDraft, key: string, name: string): GroupingDraft {
  return withGroup(draft, key, (group) => ({ ...group, name }));
}

export function changeFile(
  draft: GroupingDraft,
  key: string,
  documentId: string,
  change: Partial<Pick<DraftFile, "label" | "joined">>,
): GroupingDraft {
  return withGroup(draft, key, (group) => ({
    ...group,
    files: settled(
      group.files.map((file) => (file.document_id === documentId ? { ...file, ...change } : file)),
    ),
  }));
}

/** Move a file one place up or down. It then stands alone, wherever it stood before. */
export function moveFile(
  draft: GroupingDraft,
  key: string,
  documentId: string,
  by: -1 | 1,
): GroupingDraft {
  return withGroup(draft, key, (group) => {
    const from = group.files.findIndex((file) => file.document_id === documentId);
    const moved = group.files[from];
    if (!moved || !group.files[from + by]) return group;
    const files = group.files.filter((file) => file !== moved);
    files.splice(from + by, 0, { ...moved, joined: false });
    return { ...group, files: settled(files) };
  });
}

export function addFiles(
  draft: GroupingDraft,
  key: string,
  files: readonly DraftFile[],
): GroupingDraft {
  return withGroup(draft, key, (group) => ({
    ...group,
    files: [
      ...group.files,
      ...files.filter((file) => !group.files.some((held) => held.document_id === file.document_id)),
    ],
  }));
}

/** Take a file out. One that was added here is simply gone; another is kept to be put back. */
export function takeOut(draft: GroupingDraft, key: string, documentId: string): GroupingDraft {
  const file = draft.groups
    .find((group) => group.key === key)
    ?.files.find((held) => held.document_id === documentId);
  if (!file) return draft;
  const without = withGroup(draft, key, (group) => ({
    ...group,
    files: settled(group.files.filter((held) => held !== file)),
  }));
  return file.added
    ? without
    : { ...without, takenOut: [...without.takenOut, { file, from: key }] };
}

/** Put a file back at the end of the document it was taken out of. */
export function putBack(draft: GroupingDraft, documentId: string): GroupingDraft {
  const taken = draft.takenOut.find(({ file }) => file.document_id === documentId);
  if (!taken) return draft;
  return addFiles(
    { ...draft, takenOut: draft.takenOut.filter((each) => each !== taken) },
    taken.from,
    [{ ...taken.file, joined: false }],
  );
}
