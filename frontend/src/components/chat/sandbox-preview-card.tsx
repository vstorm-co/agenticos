"use client";
import { useEffect } from "react";
import { useTranslations } from "next-intl";
import { Button, Badge } from "@/components/ui";
import { parsePreview, type SandboxPreviewRead } from "@/lib/sandbox-previews-api";
import { useRequiredChatWorkspace } from "./chat-workspace-context";
import { useComposeDraft } from "./composer-draft-context";
import { usePreviewWorkspace } from "./sandbox-preview-context";

export function SandboxPreviewCard({ result }: { result: string }) {
  const t = useTranslations("chat.sandboxPreview");
  const preview = parsePreview(result);
  const workspace = usePreviewWorkspace();
  const refetch = workspace?.refetch;
  const id = preview?.id;
  useEffect(() => {
    if (id && refetch) void refetch({ cancelRefetch: false });
  }, [id, refetch]);
  if (!workspace || !preview) return null;
  // Open only what the list returned: that is what this person may open now.
  const listed = workspace.items.find((item) => item.id === preview.id);
  const state = listed?.state ?? preview.state;
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-xl border p-3">
      <strong className="min-w-0 flex-1 basis-24 truncate text-sm">{preview.title}</strong>
      <Badge>{t(state)}</Badge>
      {workspace.discoveryFailed && (
        <Button size="sm" onClick={() => void workspace.refetch({ cancelRefetch: false })}>
          {t("retry")}
        </Button>
      )}
      {listed && (listed.state === "stopped" || listed.state === "error") && (
        <RestartPreview preview={listed} />
      )}
      {listed && (
        <Button size="sm" onClick={() => workspace.open(preview.id)}>
          {t("open")}
        </Button>
      )}
    </div>
  );
}

export function RestartPreview({ preview }: { preview: SandboxPreviewRead }) {
  const t = useTranslations("chat.sandboxPreview");
  const workspace = useRequiredChatWorkspace();
  const compose = useComposeDraft();
  // Only where this chat has a message box to write into.
  if (!compose) return null;
  function ask() {
    const prompt = t("restartPrompt", {
      title: preview.title,
      port: String(preview.port),
      state: t(preview.state),
    });
    compose?.(preview.reason ? `${prompt}\n${preview.reason}` : prompt);
    if (workspace.activePanel === "preview") workspace.close();
  }
  return (
    <Button
      type="button"
      size="sm"
      variant="outline"
      className="h-auto min-h-8 max-w-full py-1 whitespace-normal"
      onClick={ask}
    >
      {t("restart")}
    </Button>
  );
}
