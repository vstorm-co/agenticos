"use client";
import { useEffect } from "react";
import { useTranslations } from "next-intl";
import { Button, Badge } from "@/components/ui";
import { parsePreview } from "@/lib/sandbox-previews-api";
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
    <div className="flex items-center gap-2 rounded-xl border p-3">
      <strong className="min-w-0 flex-1 truncate text-sm">{preview.title}</strong>
      <Badge>{t(state)}</Badge>
      {listed && (
        <Button size="sm" onClick={() => workspace.open(preview.id)}>
          {t("open")}
        </Button>
      )}
    </div>
  );
}
