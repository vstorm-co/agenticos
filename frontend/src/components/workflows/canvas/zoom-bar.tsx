"use client";

import { type FitViewOptions, useReactFlow, useStore } from "@xyflow/react";
import {
  ChevronDown,
  Hand,
  LayoutGrid,
  Maximize,
  MousePointer2,
  Search,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { cn } from "@/lib/utils";

/** What a left drag on the empty canvas does: draw a selection box, or move the canvas. */
export type CanvasTool = "select" | "pan";

interface ZoomBarProps {
  /** How "fit" frames the graph - the same framing the canvas opened with. */
  fitOptions: FitViewOptions;
  /** The tool a left drag uses; absent on a read-only canvas, where a drag always pans. */
  tool?: CanvasTool;
  onToolChange?: (tool: CanvasTool) => void;
  /** Arrange the steps in view left to right; absent where nothing may move. */
  onTidy?: () => void;
}

const DURATION = 200;

/**
 * The bar at the bottom of the canvas: how far it is zoomed, with the zoom steps
 * behind it, the select and hand tools, fitting the graph to the view, and tidying
 * the steps. It stands in for xyflow's own controls, which only zoom.
 */
export function ZoomBar({ fitOptions, tool, onToolChange, onTidy }: ZoomBarProps) {
  const t = useTranslations("workflows");
  const { zoomIn, zoomOut, zoomTo, fitView } = useReactFlow();
  const phone = usePhoneLayout();
  const percent = useStore((state) => Math.round(state.transform[2] * 100));
  const fit = () => void fitView({ ...fitOptions, duration: DURATION });

  return (
    <div
      role="toolbar"
      aria-label={t("zoomBarLabel")}
      className="panel absolute bottom-3 left-1/2 z-10 flex -translate-x-1/2 items-center gap-0.5 rounded-xl p-1"
    >
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button
            size="sm"
            variant="ghost"
            aria-label={t("zoomMenu", { percent })}
            className="touch:h-12 h-8 gap-1.5 rounded-lg px-2 tabular-nums"
          >
            <Search aria-hidden="true" className="text-muted-foreground touch:hidden size-3.5" />
            {t("zoomPercent", { percent })}
            <ChevronDown aria-hidden="true" className="text-muted-foreground size-3.5" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent side="top" align="start">
          <DropdownMenuItem onSelect={() => void zoomIn({ duration: DURATION })}>
            <ZoomIn className="size-4" />
            {t("zoomIn")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void zoomOut({ duration: DURATION })}>
            <ZoomOut className="size-4" />
            {t("zoomOut")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={() => void zoomTo(1, { duration: DURATION })}>
            <Search className="size-4" />
            {t("zoomActual")}
          </DropdownMenuItem>
          <DropdownMenuItem onSelect={fit}>
            <Maximize className="size-4" />
            {t("zoomFit")}
          </DropdownMenuItem>
          {phone && onTidy && (
            <DropdownMenuItem onSelect={onTidy}>
              <LayoutGrid className="size-4" />
              {t("toolbarTidy")}
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {tool !== undefined && onToolChange !== undefined && (
        <>
          <Divider />
          <BarButton
            label={t("toolPan")}
            pressed={tool === "pan"}
            onClick={() => onToolChange("pan")}
          >
            <Hand className="size-4" />
          </BarButton>
          <BarButton
            label={t("toolSelect")}
            pressed={tool === "select"}
            onClick={() => onToolChange("select")}
          >
            <MousePointer2 className="size-4" />
          </BarButton>
        </>
      )}
      <Divider />
      <BarButton label={t("zoomFit")} onClick={fit}>
        <Maximize className="size-4" />
      </BarButton>
      {!phone && onTidy !== undefined && (
        <BarButton label={t("toolbarTidy")} onClick={onTidy}>
          <LayoutGrid className="size-4" />
        </BarButton>
      )}
    </div>
  );
}

function Divider() {
  return <span aria-hidden="true" className="bg-border mx-1 h-5 w-px" />;
}

function BarButton({
  label,
  pressed,
  onClick,
  children,
}: {
  label: string;
  pressed?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <Button
      size="icon"
      variant="ghost"
      aria-label={label}
      aria-pressed={pressed}
      title={label}
      onClick={onClick}
      className={cn(
        "touch:size-12 touch:shrink-0 size-8 rounded-lg",
        pressed &&
          "bg-primary text-primary-foreground hover:bg-primary/90 hover:text-primary-foreground",
      )}
    >
      {children}
    </Button>
  );
}
