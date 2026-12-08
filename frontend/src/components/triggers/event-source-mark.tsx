import { Mail, Webhook } from "lucide-react";

import { BrandIcon, type BrandName } from "@/components/icons/brand-icon";
import type { EventSource } from "@/types/triggers";

/**
 * The one mark per event source, drawn wherever a source is shown - the "Fires
 * on" picker and every trigger row read this so a GitHub trigger never wears two
 * faces across the surfaces.
 *
 * Products get their bundled marks. IMAP and the API are protocols, so they use
 * mail and webhook glyphs. The text beside the mark names the source.
 */
const BRAND_SOURCES: Partial<Record<string, BrandName>> = {
  github: "github",
  gmail: "gmail",
  outlook: "outlook",
  hubspot: "hubspot",
  linear: "linear",
  zendesk: "zendesk",
  google_drive: "gdrive",
  google_calendar: "googlecalendar",
  microsoft_files: "onedrive",
  outlook_calendar: "outlookcalendar",
  slack: "slack",
  teams: "microsoftteams",
  google_sheets: "gsheets",
  odoo: "odoo",
} satisfies Partial<Record<EventSource, BrandName>>;

export function EventSourceMark({ source, className }: { source: string; className?: string }) {
  const brand = Object.hasOwn(BRAND_SOURCES, source) ? BRAND_SOURCES[source] : null;
  if (brand) {
    return <BrandIcon name={brand} aria-hidden className={className} />;
  }
  const Glyph = source === "imap_mail" ? Mail : Webhook;
  return <Glyph aria-hidden className={className} />;
}
