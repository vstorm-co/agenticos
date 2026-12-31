"use client";

import { RESOURCE_CARD_TRIGGER } from "@/components/ui/resource-card";
import { Settings2, ShieldAlert } from "lucide-react";
import { useTranslations } from "next-intl";

import { Badge, Switch } from "@/components/ui";
import { cn } from "@/lib/utils";
import type { CapabilityCatalogEntry } from "@/types/agents";

import { ART_DEFS, CAPABILITY_ART } from "./art.generated";
import { BrandTiles, CAPABILITY_BRAND } from "./brand-tile";
import "./capability-art.css";

/** The gradients every picture fills with: once on a page, before the first. */
export function CapabilityArtDefs() {
  return (
    // Not `display: none`, which some browsers take the gradients away with.
    <svg
      width="0"
      height="0"
      className="absolute"
      aria-hidden="true"
      dangerouslySetInnerHTML={{ __html: ART_DEFS }}
    />
  );
}

/**
 * What a capability does, as one drawn object, with the logo of the product it
 * works in - or its initial, for a capability nothing was drawn for.
 */
export function CapabilityArt({
  id,
  name,
  badged = false,
}: {
  id: string;
  name: string;
  /** A badge lies over the top left corner, so the object stands clear of it. */
  badged?: boolean;
}) {
  const art = CAPABILITY_ART[id];
  const brands = CAPABILITY_BRAND[id];
  return (
    <div className="cap-art aspect-[245/110] w-full">
      {art === undefined ? (
        <div className="grid h-full place-items-center">
          <span className="text-foreground/40 text-4xl font-semibold" aria-hidden>
            {name.charAt(0)}
          </span>
        </div>
      ) : (
        // Inline rather than an <img>, so it takes the console's theme.
        <svg viewBox="0 0 245 110" className="block size-full" aria-hidden="true">
          {/* Static markup generated from our own design canvas - no input of
              anybody's reaches it. */}
          <g
            transform={badged ? "translate(16 0)" : undefined}
            dangerouslySetInnerHTML={{ __html: art }}
          />
          {brands && <BrandTiles brands={brands} />}
        </svg>
      )}
    </div>
  );
}

/** Marks a capability the starter agent has, which a new agent starts with. */
export function RecommendedBadge({ className }: { className?: string }) {
  const t = useTranslations("agents");
  return (
    <Badge variant="success" className={cn("px-1.5 py-0 text-[11px] leading-4", className)}>
      {t("capabilityRecommended")}
    </Badge>
  );
}

/** One capability as a card: its scene, its name and switch, what it does, how many tools. */
export function CapabilityCard({
  entry,
  enabled,
  focused,
  disabled,
  onFocus,
  onToggle,
}: {
  entry: CapabilityCatalogEntry;
  enabled: boolean;
  focused: boolean;
  disabled?: boolean;
  onFocus: () => void;
  onToggle: () => void;
}) {
  const t = useTranslations("agents");
  return (
    <div
      data-tour={`capability-${entry.id}`}
      className={cn(
        "group bg-card relative isolate flex w-full flex-col overflow-hidden rounded-xl border transition-colors",
        focused ? "border-foreground/40" : "hover:border-foreground/25",
      )}
    >
      <button
        type="button"
        data-press-feedback="quiet"
        onClick={onFocus}
        aria-current={focused ? "true" : undefined}
        aria-label={t("capabilitySettingsTitle", { name: entry.name })}
        className={RESOURCE_CARD_TRIGGER}
      >
        <div className="relative w-full overflow-hidden border-b">
          <CapabilityArt id={entry.id} name={entry.name} badged={entry.recommended !== null} />
          {entry.recommended && (
            <RecommendedBadge className="bg-background/90 absolute top-2 left-2 shadow-sm backdrop-blur" />
          )}
        </div>
        <div className="w-full space-y-1 px-3 pt-3 pb-1">
          <span className="flex items-center gap-2">
            <span
              className={cn(
                "min-w-0 flex-1 text-sm font-medium",
                !enabled && "text-muted-foreground",
              )}
            >
              {entry.name}
            </span>
            {entry.side_effecting && (
              <ShieldAlert
                className="text-muted-foreground size-3 shrink-0"
                aria-label={t("actsWorld")}
              />
            )}
            <Settings2 className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
          </span>
          <span className="text-muted-foreground line-clamp-2 text-xs leading-relaxed">
            {entry.description}
          </span>
        </div>
      </button>
      <div className="text-muted-foreground mt-auto flex items-center justify-between gap-2 px-3 pt-1 pb-3 text-[11px]">
        <span className="flex items-center gap-2">
          <span
            aria-hidden
            className={cn("size-1.5 rounded-full", enabled ? "bg-success" : "bg-foreground/25")}
          />
          {t("capabilityToolCount", { count: entry.tools.length })}
        </span>
        <Switch
          checked={enabled}
          disabled={disabled}
          aria-label={t("giveThisAgent", { name: entry.name })}
          onCheckedChange={onToggle}
          className="relative z-10 shrink-0"
        />
      </div>
    </div>
  );
}
