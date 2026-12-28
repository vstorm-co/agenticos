"use client";

import {
  useCallback,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react";
import { Code2, Shapes, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { HighlightedCode } from "@/components/files/code-highlight";
import { IconButton, Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { PortalContainerContext } from "@/components/ui/portal-container";
import { ConsoleToaster } from "@/components/ui/console-toaster";
import { cn } from "@/lib/utils";
import { ChatPanelResize } from "./chat-panel-resize";
import { useVisualWorkspace } from "./chat-workspace-context";
import { ChatWorkspaceTabs, WORKSPACE_RAIL } from "./chat-workspace-tabs";
import { FULLSCREEN_SAFE } from "@/lib/safe-area";
import { useVisualWorkspaceLayout } from "./use-visual-workspace-layout";

/** One live document across inline, code and docked views; over the chat where it cannot dock. */
export function VisualWorkspace({
  visualId,
  title,
  content,
  language,
  code,
  onCodeChange,
  actions,
  subtitle,
  zoomControls,
  dialogs,
  layerRef,
  children,
}: {
  visualId: string;
  title: string;
  content: string;
  language: string | null;
  code: boolean;
  onCodeChange: (code: boolean) => void;
  actions: ReactNode;
  subtitle?: ReactNode;
  zoomControls?: ReactNode;
  dialogs?: ReactNode;
  layerRef?: RefObject<HTMLDivElement | null>;
  children: ReactNode;
}) {
  const t = useTranslations("chat.visuals");
  const common = useTranslations("common");
  const workspace = useVisualWorkspace(visualId);
  const inlineId = useId();
  const id =
    workspace.shared && workspace.selection?.id === visualId
      ? `${workspace.id}-panel-visuals`
      : inlineId;
  const layer = useRef<HTMLDivElement | null>(null);
  const [portal, setPortal] = useState<HTMLDivElement | null>(null);
  const ref = useCallback(
    (node: HTMLDivElement | null) => {
      layer.current = node;
      if (layerRef) layerRef.current = node;
      setPortal(node);
    },
    [layerRef],
  );
  const { bounds, inlineHeight, dismiss } = useVisualWorkspaceLayout(
    layer,
    workspace.slot,
    workspace.open,
    workspace.close,
  );
  const docked = workspace.open && bounds !== null;
  const placement: CSSProperties | undefined = workspace.open
    ? docked
      ? { left: bounds.left, top: bounds.top, width: bounds.width, height: bounds.height }
      : { inset: 0, width: "100%", height: "100%" }
    : undefined;
  return (
    <PortalContainerContext.Provider value={workspace.open ? (portal ?? undefined) : undefined}>
      {/* Full screen covers the transcript, so the drawing's height is kept under
          it and the scroll position survives coming back. Docked beside the chat,
          that height was an empty hole in the answer; a line says where it went. */}
      <div style={workspace.open && !docked ? { height: inlineHeight } : undefined}>
        {docked && (
          <div
            data-visual-elsewhere
            className="border-foreground/10 text-muted-foreground flex min-h-11 items-center gap-2 rounded-xl border py-1.5 pr-1.5 pl-3 text-[13px]"
          >
            <Shapes className="size-4 shrink-0" aria-hidden />
            <span className="text-foreground min-w-0 truncate font-medium">{title}</span>
            <span className="shrink-0 text-xs">{t("shownBeside")}</span>
            <button
              type="button"
              onClick={dismiss}
              className="hover:bg-accent hover:text-foreground focus-visible:ring-ring ml-auto h-8 shrink-0 rounded-lg px-2.5 text-xs font-medium transition-colors outline-none focus-visible:ring-2"
            >
              {t("showHere")}
            </button>
          </div>
        )}
        <div
          ref={ref}
          id={id}
          popover={workspace.open ? "manual" : undefined}
          tabIndex={workspace.open ? -1 : undefined}
          role={workspace.open ? (workspace.shared ? "tabpanel" : "region") : undefined}
          aria-labelledby={
            workspace.shared && workspace.open ? `${workspace.id}-tab-visuals` : undefined
          }
          aria-label={workspace.open ? t("workspaceTitle", { title }) : undefined}
          data-visual-workspace={workspace.open ? (docked ? "docked" : "fullscreen") : "inline"}
          data-native-browser-blocked={workspace.open ? "" : undefined}
          style={{ ...placement, display: workspace.open ? "flex" : "block" }}
          className={cn(
            "relative inset-auto m-0 block w-full max-w-none border-0 p-0 text-inherit outline-none",
            workspace.open
              ? "bg-background fixed z-30 flex min-h-0 min-w-0 flex-col border-l shadow-xl"
              : "bg-transparent",
            workspace.open && !docked && FULLSCREEN_SAFE,
            workspace.open && workspace.shared && WORKSPACE_RAIL,
          )}
        >
          {workspace.open && <ChatWorkspaceTabs panel="visuals" />}
          {workspace.open && <ConsoleToaster id={id} closeLabel={common("close")} />}
          {docked && (
            <ChatPanelResize
              label={t("resizeWorkspace")}
              controls={id}
              width={workspace.width}
              onWidthChange={workspace.setWidth}
              getBounds={() => workspace.slot?.parentElement?.getBoundingClientRect()}
              className="hover:bg-foreground/10 focus-visible:bg-foreground/10 absolute inset-y-0 left-0 z-50 w-2 cursor-col-resize touch-none bg-transparent focus-visible:outline-none"
            />
          )}
          {workspace.open && (
            <header className="flex min-h-14 shrink-0 items-center gap-2 border-b px-3">
              <Shapes className="text-muted-foreground size-4 shrink-0" aria-hidden />
              <div className="min-w-0 flex-1">
                <h2 className="truncate text-sm font-medium">{title}</h2>
                {subtitle}
              </div>
              <div className="flex shrink-0 items-center gap-0.5">
                {actions}
                {!workspace.shared && (
                  <IconButton aria-label={t("closeWorkspace")} onClick={dismiss}>
                    <X />
                  </IconButton>
                )}
              </div>
            </header>
          )}
          <Tabs
            value={code ? "code" : "preview"}
            onValueChange={(value) => onCodeChange(value === "code")}
            className={workspace.open ? "flex min-h-0 flex-1 flex-col" : undefined}
          >
            {workspace.open && (
              <div className="@container/tools flex shrink-0 items-center gap-1 pr-2 shadow-[inset_0_-1px_0_var(--color-border)]">
                <TabsList aria-label={t("workspaceViews")} className="flex-1 px-2 shadow-none">
                  <TabsTrigger value="preview" title={t("showVisual")}>
                    <Shapes className="size-3.5" />
                    <span className="@max-[22rem]/tools:sr-only">{t("previewTab")}</span>
                  </TabsTrigger>
                  <TabsTrigger value="code" title={t("showCode")}>
                    <Code2 className="size-3.5" />
                    <span className="@max-[22rem]/tools:sr-only">{t("codeTab")}</span>
                  </TabsTrigger>
                </TabsList>
                {zoomControls}
              </div>
            )}
            {/* Opened beside the chat, the drawing keeps a margin from the tabs
                above it and the panel's edges, as the code view does. */}
            <TabsContent
              forceMount
              hidden={code}
              value="preview"
              className={cn("relative m-0 min-h-0 flex-1", workspace.open && "p-3")}
            >
              {children}
            </TabsContent>
            <TabsContent
              value="code"
              className={cn("m-0 min-h-0 flex-1 overflow-auto", workspace.open && "p-3")}
            >
              <pre
                className="bg-foreground/[0.04] [&_.hljs-comment]:text-muted-foreground h-full max-h-[32rem] scrollbar-thin overflow-auto rounded-xl p-4 font-mono text-xs leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap"
                style={workspace.open ? { maxHeight: "none" } : undefined}
              >
                <HighlightedCode text={content} language={language} />
              </pre>
            </TabsContent>
          </Tabs>
        </div>
      </div>
      {dialogs}
    </PortalContainerContext.Provider>
  );
}
