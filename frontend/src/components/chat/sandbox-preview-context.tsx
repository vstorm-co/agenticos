"use client";
import { createContext, useContext, useState, useEffect, type ReactNode } from "react";
import { usePublicConfig } from "@/components/public-config/public-config-provider";
import { useChanged } from "@/hooks/use-changed";
import { useSandboxPreviews } from "@/hooks/use-sandbox-previews";
import { useRequiredChatWorkspace } from "./chat-workspace-context";

const Context = createContext<ReturnType<typeof usePreviewState> | null>(null);
export function usePreviewWorkspace() {
  return useContext(Context);
}

function usePreviewState(conversation: string, base: string) {
  const workspace = useRequiredChatWorkspace();
  const shown = workspace.activePanel === "preview";
  const [selected, select] = useState<string | null>(null);
  const [visited, setVisited] = useState(false);
  const { query, scope, ...actions } = useSandboxPreviews(conversation, base, selected, shown);
  if (useChanged(scope)) {
    select(null);
    setVisited(false);
  }
  if (shown && !visited) setVisited(true);
  const { refetch } = query;
  useEffect(() => {
    if (shown) void refetch();
  }, [shown, refetch, selected]);
  const items = query.isError ? [] : (query.data?.items ?? []);
  if (shown && !selected && items[0]) select(items[0].id);
  const current = selected ? items.find((item) => item.id === selected) : items[0];
  return {
    ...actions,
    scope,
    items,
    current,
    selected,
    select,
    visited,
    refetch,
    pending: query.isPending,
    discoveryFailed: query.isError,
    available: shown || selected !== null || items.length > 0,
    open(id: string) {
      select(id);
      workspace.openPanel("preview");
    },
  };
}

type Props = { children: ReactNode; conversationId: string | null };
export function SandboxPreviewProvider({ children, conversationId }: Props) {
  const { previewBaseUrl } = usePublicConfig();
  return previewBaseUrl ? (
    <Enabled conversation={conversationId ?? ""} base={previewBaseUrl}>
      {children}
    </Enabled>
  ) : (
    children
  );
}
function Enabled({
  children,
  conversation,
  base,
}: {
  children: ReactNode;
  conversation: string;
  base: string;
}) {
  const value = usePreviewState(conversation, base);
  return <Context.Provider value={conversation ? value : null}>{children}</Context.Provider>;
}
