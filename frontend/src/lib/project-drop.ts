/** Browser folder pickers supply webkitRelativePath. A dropped entry supplies its own path. */
export type ProjectUpload = File | { file: File; relativePath: string };

function isDirectory(entry: FileSystemEntry): entry is FileSystemDirectoryEntry {
  return entry.isDirectory;
}

function isFile(entry: FileSystemEntry): entry is FileSystemFileEntry {
  return entry.isFile;
}

async function collect(
  entry: FileSystemEntry,
  parent: string,
  files: ProjectUpload[],
): Promise<void> {
  const relativePath = parent + entry.name;
  if (isFile(entry)) {
    const file = await new Promise<File>((resolve, reject) => entry.file(resolve, reject));
    files.push({ file, relativePath });
    return;
  }
  if (!isDirectory(entry)) throw new TypeError();
  const reader = entry.createReader();
  // Chromium returns at most 100 entries per call, even for one directory.
  for (;;) {
    const batch = await new Promise<FileSystemEntry[]>((resolve, reject) =>
      reader.readEntries(resolve, reject),
    );
    if (batch.length === 0) return;
    for (const child of batch) await collect(child, relativePath + "/", files);
  }
}

/** Capture every handle during drop, before the browser clears the drag data store. */
export async function readProjectDrop(
  transfer: DataTransfer,
  upload: (files: ProjectUpload[]) => void,
  onFailure: () => void,
): Promise<void> {
  const files: ProjectUpload[] = [];
  try {
    const entries = Array.from(transfer.items ?? [])
      .filter((item) => item.kind === "file")
      .map((item) => item.webkitGetAsEntry?.() ?? item.getAsFile());
    if (!entries.some((entry) => entry && "isDirectory" in entry && entry.isDirectory)) {
      if (transfer.files.length) upload(Array.from(transfer.files));
      return;
    }
    for (const entry of entries) {
      if (!entry) return onFailure();
      if ("isDirectory" in entry) await collect(entry, "", files);
      else files.push(entry);
    }
  } catch {
    // Don't upload a partly enumerated directory as if it were the entire selection.
    return onFailure();
  }
  if (files.length === 0) return onFailure();
  upload(files);
}
