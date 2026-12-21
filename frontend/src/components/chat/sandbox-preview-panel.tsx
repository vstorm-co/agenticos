"use client";
import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { ExternalLink, RefreshCw, X } from "lucide-react";
import { ApiError } from "@/lib/api-client";
import { Badge, ConfirmDialog, IconButton } from "@/components/ui";
import { ChatWorkspaceFrame } from "./chat-workspace-frame";
import { RestartPreview } from "./sandbox-preview-card";
import { usePreviewWorkspace } from "./sandbox-preview-context";

export function SandboxPreviewPanel({ contained }: { contained: boolean }) {
  const previews = usePreviewWorkspace();
  if (!previews?.visited) return null;
  return (
    <ChatWorkspaceFrame panel="preview" contained={contained}>
      <Panel key={JSON.stringify([previews.scope, previews.current?.id])} previews={previews} />
    </ChatWorkspaceFrame>
  );
}

type Previews = NonNullable<ReturnType<typeof usePreviewWorkspace>>;
function Panel({ previews }: { previews: Previews }) {
  const { items, current, refetch, entry, close } = previews;
  const t = useTranslations("chat.sandboxPreview");
  const [confirm, setConfirm] = useState(false);
  const [revision, reload] = useState(0);
  const [failure, setFailure] = useState<"gone" | "failed" | null>(null);
  async function refresh() {
    setFailure(null);
    await refetch();
    reload((n) => n + 1);
  }
  async function openTab(id: string) {
    // Reserve the tab during the click, before the asynchronous entry request.
    const tab = window.open("about:blank", "_blank");
    if (!tab) {
      setFailure("failed");
      return;
    }
    setFailure(null);
    tab.opener = null;
    try {
      tab.location.replace(await entry(id));
    } catch (error) {
      tab.close();
      setFailure(entryFailure(error));
    }
  }
  return (
    <>
      <header className="flex flex-wrap items-center gap-1 border-b p-2">
        {items.length > 1 || (!current && items.length > 0) ? (
          <select
            className="bg-background min-w-0 flex-1 truncate text-sm"
            aria-label={t("pick")}
            value={current?.id ?? ""}
            onChange={(event) => previews.select(event.target.value)}
          >
            {!current && (
              <option disabled value="">
                {t("pick")}
              </option>
            )}
            {items.map((item) => (
              <option key={item.id} value={item.id}>
                {item.title}
              </option>
            ))}
          </select>
        ) : (
          <strong className="min-w-0 flex-1 truncate text-sm">{current?.title}</strong>
        )}
        {current && <Badge role="status">{t(current.state)}</Badge>}
        <IconButton title={t("refresh")} aria-label={t("refresh")} onClick={refresh}>
          <RefreshCw />
        </IconButton>
        {current?.state === "ready" && (
          <IconButton
            title={t("external")}
            aria-label={t("external")}
            onClick={() => openTab(current.id)}
          >
            <ExternalLink />
          </IconButton>
        )}
        {current && current.state !== "closed" && (
          <IconButton title={t("close")} aria-label={t("close")} onClick={() => setConfirm(true)}>
            <X />
          </IconButton>
        )}
      </header>
      {failure && (
        <p role="alert" className="p-3">
          {t(failure)}
        </p>
      )}
      {!current ? (
        !previews.pending && (
          <p role="alert" className="p-3">
            {t("gone")}
          </p>
        )
      ) : (
        <>
          <ConfirmDialog
            open={confirm}
            onOpenChange={setConfirm}
            title={t("confirm", { title: current.title })}
            confirmLabel={t("close")}
            destructive
            loading={close.isPending}
            onConfirm={() =>
              close.mutate(current.id, {
                onError: (error) => {
                  if (error instanceof ApiError && error.status === 404) {
                    setConfirm(false);
                    void refetch();
                  }
                },
                onSuccess: () => {
                  setConfirm(false);
                  void refetch();
                },
              })
            }
          >
            {close.isError && <p role="alert">{t("failed")}</p>}
          </ConfirmDialog>
          {current.state === "ready" ? (
            <LiveFrame key={revision} id={current.id} title={current.title} entry={entry} />
          ) : (
            current.state !== "starting" && (
              <div className="space-y-2 overflow-auto p-4 text-sm wrap-anywhere">
                <RestartPreview preview={current} />
                {current.reason && <pre className="whitespace-pre-wrap">{current.reason}</pre>}
              </div>
            )
          )}
        </>
      )}
    </>
  );
}

/** 404: the preview is gone; 409: it is closed, stopped or expired; anything else may pass. */
function entryFailure(error: unknown): "gone" | "failed" {
  return error instanceof ApiError && (error.status === 404 || error.status === 409)
    ? "gone"
    : "failed";
}

function LiveFrame({ id, title, entry }: { id: string; title: string; entry: Previews["entry"] }) {
  const t = useTranslations("chat.sandboxPreview");
  const [src, setSrc] = useState<string>();
  const [failure, setFailure] = useState<"gone" | "failed">();
  useEffect(() => {
    let active = true;
    void entry(id).then(
      (url) => {
        if (active) setSrc(url);
      },
      (error: unknown) => {
        if (active) setFailure(entryFailure(error));
      },
    );
    return () => {
      active = false;
    };
  }, [entry, id]);
  if (failure)
    return (
      <p role="alert" className="p-3">
        {t(failure)}
      </p>
    );
  return src ? (
    <iframe
      className="min-h-0 w-full flex-1 border-0"
      title={title}
      src={src}
      sandbox="allow-scripts allow-same-origin allow-forms allow-modals"
      referrerPolicy="no-referrer"
    />
  ) : null;
}
