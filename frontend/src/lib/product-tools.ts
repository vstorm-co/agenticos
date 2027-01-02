/**
 * The tools of the products AgenticOS connects itself: whose they are, what the
 * product calls the action, and what one call was about.
 *
 * Their names are already written and translated, as the workflow node that runs
 * the same action ("Gmail: send message"), so a step and an approval read them
 * from there rather than from a second table.
 */

import type { BrandName } from "@/lib/brand-glyphs.generated";

/** The tools of the products AgenticOS connects itself, by the brand they act in. */
const PRODUCTS: readonly (readonly [prefix: string, brand: BrandName])[] = [
  ["gmail_", "gmail"],
  ["google_calendar_", "googlecalendar"],
  ["google_drive_", "gdrive"],
  ["google_docs_", "googledocs"],
  ["google_sheets_", "googlesheets"],
  ["google_slides_", "googleslides"],
  ["outlook_mail_", "outlook"],
  ["outlook_calendar_", "outlookcalendar"],
  ["microsoft_files_", "onedrive"],
  ["word_", "word"],
  ["excel_", "excel"],
  ["teams_", "microsoftteams"],
  ["slack_", "slack"],
  ["odoo_", "odoo"],
];

/** The brand a built-in product tool acts in, or null for a tool of ours. */
export function productBrand(toolId: string): BrandName | null {
  return PRODUCTS.find(([prefix]) => toolId.startsWith(prefix))?.[1] ?? null;
}

/** The `workflowNodes.node` translator, as far as naming an action goes. */
export interface NodeNames {
  (key: string): string;
  has(key: string): boolean;
}

/** "Gmail: send message" in its two halves; French puts a space before the colon, Chinese uses a wide one. */
const NODE_NAME = /^(.+?)\s*[:：]\s*(.+)$/;

/** The product and the action of a connected product's own tool, or null for any other. */
export function productAction(
  toolId: string,
  tNode: NodeNames,
): { product: string; action: string } | null {
  const key = `integration_${toolId}.name`;
  const [, product, verb] = (tNode.has(key) && NODE_NAME.exec(tNode(key))) || [];
  if (!product || !verb) return null;
  return { product, action: verb.charAt(0).toLocaleUpperCase() + verb.slice(1) };
}

/** What a product's request names its subject, most telling first. */
const SUBJECTS = [
  "subject",
  "title",
  "summary",
  "name",
  "filename",
  "q",
  "query",
  "search",
  "$search",
  "range",
  "email",
  "text",
];

function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {};
}

/**
 * What a product call was about, from the request it sent: the subject of a mail,
 * the title of an event, what was searched for.
 *
 * Only the fields that carry one. The rest of these requests is ids, and a step
 * reading "Read thread 18c0" tells its reader nothing.
 */
export function productSubject(args: Record<string, unknown> | undefined): string | null {
  const given = args ?? {};
  const body = record(given.body);
  const places = [
    body,
    record(body.message),
    record(body.values),
    record(body.properties),
    record(given.query),
    record(given.parameters),
    given,
  ];
  for (const key of SUBJECTS) {
    for (const place of places) {
      const value = place[key];
      if (typeof value === "string" && value.trim() !== "") return value.trim().split("\n")[0]!;
    }
  }
  return null;
}
