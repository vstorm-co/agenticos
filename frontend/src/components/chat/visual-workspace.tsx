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
import { Code2, Shapes } from "lucide-react";
import { useTranslations } from "next-intl";

import { HighlightedCode } from "@/components/files/code-highlight";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui";
import { PortalContainerContext } from "@/components/ui/portal-container";
import { ConsoleToaster } from "@/components/ui/console-toaster";
import { cn } from "@/lib/utils";
import { ChatPanelResize } from "./chat-panel-resize";
import { useVisualWorkspace } from "./chat-workspace-context";
import { ChatPanelHeader } from "./chat-panel-parts";
import { ChatPanelRail } from "./chat-panel-rail";
import { ChatWorkspaceHeader } from "./chat-workspace-header";
import { FULLSCREEN_SAFE } from "@/lib/safe-area";
import { useVisualWorkspaceLayout } from "./use-visual-workspace-layout";

/** One of the two views of an open drawing, over the whole of the panel under the tabs. */
const VIEW = "absolute inset-0 p-3 transition-[opacity,visibility] duration-200 ease-out";
/** The view that is not chosen: out of sight and out of reach. */
const AWAY = "invisible opacity-0";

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
  // Kept once it was read, so it can fade out as the drawing comes back.
  const [codeSeen, setCodeSeen] = useState(code);
  if (code && !codeSeen) setCodeSeen(true);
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
            className="border-foreground/10 text-muted-foreground flex min-h-11 items-center gap-2 rounded-xl border py-1.5 pr-1.5 pl-3 text-sm"
          >
            <Shapes className="size-4 shrink-0" aria-hidden />
            <span className="text-foreground min-w-0 truncate font-medium">{title}</span>
            <span className="shrink-0 text-xs">{t("shownBeside")}</span>
            <button
              type="button"
              onClick={dismiss}
              className="hover:bg-accent hover:text-foreground focus-visible:ring-ring ml-auto h-8 shrink-0 rounded-lg px-3 text-xs font-medium transition-colors outline-none focus-visible:ring-2"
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
          role={workspace.open ? "region" : undefined}
          aria-label={workspace.open ? t("workspaceTitle", { title }) : undefined}
          data-visual-workspace={workspace.open ? (docked ? "docked" : "fullscreen") : "inline"}
          data-native-browser-blocked={workspace.open ? "" : undefined}
          style={{ ...placement, display: workspace.open ? "flex" : "block" }}
          className={cn(
            "relative inset-auto m-0 block w-full max-w-none border-0 p-0 text-inherit outline-none",
            workspace.open
              ? cn(
                  "fixed z-30 flex min-h-0 min-w-0 flex-col",
                  docked ? "bg-panel rounded-2xl" : "bg-background",
                )
              : "bg-transparent",
            workspace.open && !docked && FULLSCREEN_SAFE,
          )}
        >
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
          {workspace.open &&
            (workspace.shared ? (
              <ChatWorkspaceHeader
                panel="visuals"
                title={title}
                subtitle={subtitle}
                actions={actions}
                onBack={workspace.visuals.length > 1 ? workspace.openVisuals : workspace.openHome}
              />
            ) : (
              <ChatPanelHeader
                title={title}
                subtitle={subtitle}
                actions={actions}
                closeLabel={t("closeWorkspace")}
                onClose={dismiss}
              />
            ))}
          <Tabs
            value={code ? "code" : "preview"}
            onValueChange={(value) => onCodeChange(value === "code")}
            className={workspace.open ? "flex min-h-0 flex-1 flex-col" : undefined}
          >
            {workspace.open && (
              <div className="@container/tools flex shrink-0 items-center gap-1 pr-2 shadow-[inset_0_-1px_0_var(--color-border)]">
                <TabsList aria-label={t("workspaceViews")} className="flex-1 px-2">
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
            {/* Opened, the two views lie on each other and fade across, so neither
                leaves the panel empty; the drawing stays mounted, and keeps running. */}
            <div className={cn(workspace.open && "relative min-h-0 flex-1")}>
              <TabsContent
                forceMount
                inert={code}
                value="preview"
                className={cn(
                  "relative m-0 data-[state=inactive]:block",
                  workspace.open && VIEW,
                  code && AWAY,
                )}
              >
                {children}
              </TabsContent>
              {workspace.open && (codeSeen || code) && (
                <TabsContent
                  forceMount
                  inert={!code}
                  value="code"
                  className={cn("m-0 data-[state=inactive]:block", VIEW, !code && AWAY)}
                >
                  <pre className="bg-foreground/[0.04] [&_.hljs-comment]:text-muted-foreground h-full scrollbar-thin overflow-auto rounded-xl p-4 font-mono text-xs leading-relaxed [overflow-wrap:anywhere] whitespace-pre-wrap transition-opacity duration-200 starting:opacity-0">
                    <HighlightedCode text={content} language={language} />
                  </pre>
                </TabsContent>
              )}
            </div>
          </Tabs>
          {docked && workspace.shared && <ChatPanelRail active="visuals" />}
        </div>
      </div>
      {dialogs}
    </PortalContainerContext.Provider>
  );
}
