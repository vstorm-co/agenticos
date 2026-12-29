"use client";

import { Spinner } from "@/components/ui/spinner";
import {
  createContext,
  useContext,
  useRef,
  useLayoutEffect,
  useCallback,
  useState,
  useEffect,
  type ReactNode,
} from "react";
import { useQuery, useMutation } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import {
  Paperclip,
  FileText,
  ArrowUpRight,
  Trash2,
  Download,
  UploadCloud,
  TriangleAlert,
} from "lucide-react";
import {
  Button,
  IconButton,
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
  DialogHeader,
  NativeSelect,
} from "@/components/ui";
import { apiClient, ApiError } from "@/lib/api-client";
import { qk } from "@/lib/query-keys";
import { saveBlob } from "@/lib/file-access";
import { useAuthStore, useOrgStore } from "@/stores";
import { appFile, type AppFile } from "@/types/app-file";

export const FileApp = createContext<string | null>(null);
const extensions = ".pdf,.jpg,.jpeg,.png,.gif,.webp,.mp4,.webm,.mp3,.ogg,.opus,.m4a,.wav";

type InsertProps = { onInsert: (block: AppFile) => void; disabled?: boolean };
export function InsertFile(props: InsertProps) {
  const app = useContext(FileApp);
  return app ? <FileDialog {...props} app={app} key={app} /> : null;
}
function FileDialog({ app, onInsert, disabled }: InsertProps & { app: string }) {
  const t = useTranslations("appFiles");
  const w = useTranslations("appWorkspace");
  const org = useOrgStore((s) => s.activeOrgId);
  const session = useAuthStore((s) => s.sessionGeneration);
  const [open, setOpen] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState("");
  // An incoming edit can replace the document while a transfer is in progress.
  const latestInsert = useRef(onInsert);
  useLayoutEffect(() => {
    latestInsert.current = onInsert;
  }, [onInsert]);
  const input = useRef<HTMLInputElement>(null);
  const controller = useRef<AbortController | null>(null);
  const [display, setDisplay] = useState<AppFile["display"]>("embed");
  const upload = useMutation({
    mutationFn: async ({ file, signal }: { file: File; signal: AbortSignal }) => {
      const result = await apiClient.upload<unknown>("/apps/" + app + "/files", file, {
        organizationId: org,
        signal,
        onProgress: setProgress,
      });
      return appFile.parse(result);
    },
    retry: false,
    gcTime: 0,
  });
  useEffect(() => () => controller.current?.abort(), []);
  function close() {
    controller.current?.abort();
    upload.reset();
    setOpen(false);
    setFile(null);
    setError("");
    setProgress(0);
    setDisplay("embed");
  }
  const trigger = useRef<HTMLButtonElement>(null);
  const select = useCallback(
    (next?: File) => {
      if (!next || upload.isPending) return;
      setError("");
      setFile(null);
      const extension = next.name.slice(next.name.lastIndexOf(".")).toLowerCase();
      if (!extensions.split(",").includes(extension)) setError(t("unsupported"));
      else if (!next.size || next.size > 100 * 1024 * 1024) setError(t("tooLarge"));
      else setFile(next);
    },
    [t, upload.isPending],
  );
  // Capture before the rich-text editor consumes the drop as an image paste.
  // Leave text, slide reordering and drag operations in other panels alone.
  useEffect(() => {
    const target = trigger.current?.closest<HTMLElement>("[data-app-file-target]");
    if (!target || open || disabled) return;
    const over = (event: DragEvent) => {
      if (event.dataTransfer?.types.includes("Files")) event.preventDefault();
    };
    const receive = (event: DragEvent | ClipboardEvent) => {
      const files = ("clipboardData" in event ? event.clipboardData : event.dataTransfer)?.files;
      if (!files?.length) return;
      event.preventDefault();
      event.stopPropagation();
      if (files.length === 1) select(files[0]);
      else setError(t("single"));
      setOpen(true);
    };
    target.addEventListener("dragover", over, true);
    target.addEventListener("drop", receive, true);
    target.addEventListener("paste", receive, true);
    return () => {
      target.removeEventListener("dragover", over, true);
      target.removeEventListener("drop", receive, true);
      target.removeEventListener("paste", receive, true);
    };
  }, [open, disabled, select, t]);
  function insert(selected: File) {
    const transfer = new AbortController();
    controller.current = transfer;
    setError("");
    setProgress(0);
    upload.mutate(
      { file: selected, signal: transfer.signal },
      {
        onSuccess: (result) => {
          if (
            transfer.signal.aborted ||
            session !== useAuthStore.getState().sessionGeneration ||
            org !== useOrgStore.getState().activeOrgId
          )
            return;
          latestInsert.current({ ...result, display });
          close();
        },
        onError: (cause) => {
          if (transfer.signal.aborted) return;
          const reason = cause instanceof ApiError ? cause.details?.reason : undefined;
          if (reason === "app_file_quota") setError(t("appQuota"));
          else if (reason === "organization_file_quota") setError(t("orgQuota"));
          else setError(t("failed"));
        },
      },
    );
  }
  return (
    <>
      <IconButton
        ref={trigger}
        type="button"
        disabled={disabled}
        aria-label={t("insert")}
        className="max-md:order-first max-md:size-11"
        onClick={() => setOpen(true)}
      >
        <Paperclip />
      </IconButton>
      <Dialog
        open={open}
        onOpenChange={(next) => {
          if (!next) close();
        }}
      >
        <DialogContent mobilePresentation="sheet" className="sm:max-w-md">
          <DialogHeader>
            <DialogTitle>{t("insert")}</DialogTitle>
            <DialogDescription>{t("formats")}</DialogDescription>
          </DialogHeader>
          <input
            hidden
            ref={input}
            type="file"
            accept={extensions}
            onChange={(e) => {
              select(e.target.files?.[0]);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            disabled={upload.isPending}
            onClick={() => input.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (e.dataTransfer.files.length > 1) {
                setFile(null);
                setError(t("single"));
              } else select(e.dataTransfer.files[0]);
            }}
            className="bg-muted/25 hover:bg-muted/50 flex min-h-32 flex-col items-center justify-center gap-2 rounded-2xl border border-dashed p-4 text-sm"
          >
            {file ? <FileText /> : <UploadCloud />}
            <span className="max-w-full break-all">{file?.name ?? t("pick")}</span>
            {file && <span className="text-muted-foreground text-xs">{fileSize(file.size)}</span>}
          </button>
          <Display value={display} onChange={setDisplay} disabled={upload.isPending} />
          {upload.isPending && (
            <div role="status" className="flex items-center gap-2 text-sm">
              <Spinner className="size-4" />
              <span>{progress === 1 ? t("processing") : Math.round(progress * 100) + "%"}</span>
              <progress
                aria-label={t("insert")}
                className="h-1.5 flex-1"
                value={progress}
                max={1}
              />
            </div>
          )}
          {error && (
            <p role="alert" className="text-destructive-ink text-sm">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={close}>
              {w("cancel")}
            </Button>
            <Button disabled={!file || upload.isPending} onClick={() => file && insert(file)}>
              {w("insert")}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

function fileSize(bytes: number) {
  return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + " MB" : Math.ceil(bytes / 1024) + " KB";
}

function Display({
  value,
  onChange,
  disabled,
}: {
  value: AppFile["display"];
  onChange: (value: AppFile["display"]) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("appFiles");
  return (
    <NativeSelect
      className="h-8 w-auto rounded-lg text-sm"
      aria-label={t("display")}
      disabled={disabled}
      value={value}
      onChange={(e) => onChange(appFile.shape.display.parse(e.target.value))}
    >
      {(["embed", "card", "link"] as const).map((mode) => (
        <option key={mode} value={mode}>
          {t(mode)}
        </option>
      ))}
    </NativeSelect>
  );
}

export function FileControls({
  file,
  change,
  remove,
}: {
  file: AppFile;
  change: (next: AppFile) => void;
  remove?: () => void;
}) {
  const t = useTranslations("appSlides");
  return (
    <div className="flex flex-wrap items-center justify-end gap-1">
      <Display value={file.display} onChange={(display) => change({ ...file, display })} />
      {remove && (
        <>
          {file.display !== "link" && (
            <NativeSelect
              aria-label={t("width")}
              value={file.width}
              className="h-8 w-auto rounded-lg text-sm"
              onChange={(e) =>
                change({ ...file, width: appFile.shape.width.parse(Number(e.target.value)) })
              }
            >
              {[25, 50, 75, 100].map((size) => (
                <option key={size} value={size}>
                  {size}%
                </option>
              ))}
            </NativeSelect>
          )}
          <IconButton type="button" aria-label={t("remove")} onClick={remove}>
            <Trash2 />
          </IconButton>
        </>
      )}
    </div>
  );
}

export function useFile(file: AppFile, cover: boolean, active: boolean) {
  const t = useTranslations("appFiles");
  const app = useContext(FileApp);
  const org = useOrgStore((s) => s.activeOrgId);
  const session = useAuthStore((s) => s.sessionGeneration);
  return useQuery({
    queryKey: qk.artifacts.file(app, org, session, file.src, cover),
    enabled: !!app && active,
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const res = await apiClient.raw(
        "/apps/" + app + "/files/" + file.src.slice(9) + (cover ? "?cover=true" : ""),
        { signal, organizationId: org },
      );
      const blob = await res.blob();
      if (blob.type !== (cover ? "image/png" : file.mime)) throw new TypeError(t("failed"));
      return blob;
    },
  });
}

function Media({
  file,
  blob,
  compact,
  playback,
}: {
  file: AppFile;
  blob: Blob;
  compact: boolean;
  playback?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const t = useTranslations("appFiles");
  const attach = useCallback(
    (element: HTMLImageElement | HTMLMediaElement | null) => {
      if (element) {
        const url = URL.createObjectURL(blob);
        element.src = url;
        return () => URL.revokeObjectURL(url);
      }
    },
    [blob],
  );
  if (failed) return <span role="alert">{t("failed")}</span>;
  const props = {
    ref: attach,
    onError: () => setFailed(true),
    className: compact
      ? "size-full object-contain"
      : "mx-auto max-h-[60dvh] w-full rounded-lg object-contain",
  };
  if (file.mime.startsWith("video/"))
    return (
      // eslint-disable-next-line jsx-a11y/media-has-caption -- local file preview has no separate transcript
      <video
        {...props}
        aria-label={file.name}
        playsInline
        controls={!compact || playback}
        preload="metadata"
      />
    );
  if (file.mime.startsWith("audio/"))
    return (
      // eslint-disable-next-line jsx-a11y/media-has-caption -- local file preview has no separate transcript
      <audio {...props} aria-label={file.name} controls={!compact || playback} preload="metadata" />
    );
  // eslint-disable-next-line @next/next/no-img-element
  return <img {...props} alt={file.name} />;
}

export function FilePreview({
  file,
  compact = false,
  playback,
}: {
  file: AppFile;
  compact?: boolean;
  playback?: boolean;
}) {
  const embed = file.display === "embed";
  const pdf = file.mime === "application/pdf";
  const t = useTranslations("appFiles");
  const preview = useFile(
    file,
    pdf,
    embed && !(compact && !playback && file.mime.startsWith("audio/")),
  );
  const source = useFile(file, false, false);
  const [error, setError] = useState(false);
  async function download() {
    setError(false);
    const result = await source.refetch();
    if (result.isError || !result.data) {
      setError(true);
      return;
    }
    saveBlob(result.data, file.name);
  }
  const busy = (embed && preview.isFetching) || source.isFetching;
  const fail = (embed && preview.isError) || error;
  const caption = (
    <span className="flex min-w-0 items-center gap-2 text-sm">
      {busy ? (
        <Spinner className="size-4" />
      ) : fail ? (
        <TriangleAlert className="size-4" />
      ) : (
        <FileText className="size-4 shrink-0" />
      )}
      <span className="min-w-0 truncate">{file.name}</span>
      {file.display !== "link" && (
        <span className="shrink-0 text-xs opacity-70">{fileSize(file.size)}</span>
      )}
      {file.display === "link" ? (
        <ArrowUpRight className="size-4 shrink-0" />
      ) : (
        <Download className="ms-auto size-4 shrink-0" />
      )}
    </span>
  );
  if (compact)
    return embed && preview.data && (playback || !file.mime.startsWith("audio/")) ? (
      <Media compact playback={playback} file={file} blob={preview.data} />
    ) : playback ? (
      <button type="button" onClick={() => void download()}>
        {caption}
      </button>
    ) : (
      caption
    );
  return (
    <div className="space-y-2" style={{ width: file.width + "%", marginInline: "auto" }}>
      {embed && preview.data && <Media compact={false} file={file} blob={preview.data} />}
      <button
        className={
          file.display === "card"
            ? "bg-muted/30 hover:bg-muted/60 w-full rounded-xl border p-4"
            : "text-muted-foreground hover:text-foreground max-w-full p-1"
        }
        type="button"
        disabled={busy}
        onClick={() => void download()}
      >
        {caption}
      </button>
      {fail && (
        <div role="alert" className="text-destructive-ink text-sm">
          {t("failed")}
        </div>
      )}
    </div>
  );
}

export function EditableFile({
  file,
  change,
  remove,
}: {
  file: AppFile;
  change: (next: AppFile) => void;
  remove: () => void;
}): ReactNode {
  return (
    <div className="group/file my-3 space-y-2">
      <FilePreview file={file} />
      <div className="transition-opacity group-data-[preview=true]/document:hidden md:opacity-60 md:group-focus-within/file:opacity-100 md:group-hover/file:opacity-100">
        <FileControls file={file} change={change} remove={remove} />
      </div>
    </div>
  );
}
