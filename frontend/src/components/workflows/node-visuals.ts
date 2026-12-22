import {
  ArrowLeftRight,
  ArrowLeftToLine,
  ArrowRightToLine,
  ArrowUpDown,
  Bell,
  Bot,
  Braces,
  Bug,
  CalendarClock,
  CircleX,
  ClipboardList,
  Code2,
  CodeXml,
  Combine,
  CopyX,
  Diff,
  Download,
  File,
  FileCode2,
  FileImage,
  FilePen,
  FileText,
  Filter,
  FingerprintPattern,
  Flag,
  Gauge,
  GitBranch,
  GitFork,
  GitMerge,
  Globe,
  Hourglass,
  Link2,
  ImageIcon,
  Layers,
  Library,
  ListChecks,
  ListEnd,
  Mail,
  MessageSquareText,
  MessagesSquare,
  Pencil,
  Play,
  Repeat,
  Reply,
  Scale,
  ScanText,
  Search,
  SearchCheck,
  Send,
  Server,
  ShieldAlert,
  Sigma,
  Siren,
  Split,
  TableProperties,
  Tag,
  Terminal,
  type LucideIcon,
  Ungroup,
  Upload,
  UserCheck,
  Users,
  WandSparkles,
  Webhook,
  Zap,
  BookPlus,
  Blocks,
  Languages,
  ScanSearch,
  Sparkles,
  Tags,
} from "lucide-react";
import {
  ChatIcon as MessageSquare,
  TableIcon as Table2,
  WorkflowIcon as Workflow,
} from "@/components/icons/product-icons";

/**
 * How a node looks wherever the editor shows one - its card on the canvas, its
 * row in the step picker, its settings dialog - so they agree.
 *
 * A step is drawn by its family, the picker's sections: an ink round Start,
 * a solid violet AI tile, a teal Data tile, an outlined white Apps tile, a grey
 * Flow tile and a red Error tile. Lightness and shape differ as well as hue, so
 * the families survive colour blindness and a canvas zoomed out past reading.
 * The icon still says what a step is; the family says what sort of thing it is.
 *
 * "Simple" is the person's switch back to the console's usual restraint: every
 * tile neutral, colour kept for meaning - an error step's tile is red. A chat
 * platform's steps carry the platform's own mark either way, since "which of
 * these is the Slack one" is the first question asked of a graph.
 */

import type { ComponentType, SVGProps } from "react";

import { brandMark } from "@/components/icons/brand-icon";
import { APP_MARKS } from "@/components/workflows/apps";
import type { NodeStyle } from "@/stores/workflow-node-style-store";

/** An icon a tile draws: a lucide icon, or a brand's mark. */
export type NodeIcon = LucideIcon | ComponentType<Omit<SVGProps<SVGSVGElement>, "name">>;

export type NodeTone = "neutral" | "danger";

/** What sort of step a node is - the picker's sections, plus the red Error family. */
export type NodeFamily = "start" | "ai" | "flow" | "data" | "apps" | "error";

const TONE_CLASS: Record<NodeTone, string> = {
  neutral: "bg-muted text-foreground",
  danger: "bg-destructive/10 text-destructive",
};

const BY_ID: Record<string, NodeIcon> = {
  "trigger.manual": Play,
  "core.input": Server,
  "trigger.chat": MessageSquare,
  "trigger.webhook": Webhook,
  "trigger.schedule": CalendarClock,
  "trigger.table_record": TableProperties,
  "trigger.workflow_failed": Siren,
  "trigger.workflow_call": Workflow,
  "trigger.form": ClipboardList,
  "trigger.channel_message": MessagesSquare,
  "trigger.github": brandMark("github"),
  "trigger.gmail": brandMark("gmail"),
  "trigger.outlook": brandMark("microsoft"),
  "logic.switch": Split,
  "flow.wait": Hourglass,
  "flow.await_reply": Hourglass,
  "flow.resume_link": Link2,
  "data.filter": Filter,
  "data.combine": Combine,
  "transform.edit_fields": WandSparkles,
  "transform.sort": ArrowUpDown,
  "transform.limit": ListEnd,
  "transform.remove_duplicates": CopyX,
  "transform.aggregate": Layers,
  "transform.split_out": Ungroup,
  "transform.summarize": Sigma,
  "transform.date_time": CalendarClock,
  "transform.crypto": FingerprintPattern,
  "workflow.run": Workflow,
  "core.output": Flag,
  "webhook.respond": Reply,
  "logic.if": GitBranch,
  "logic.merge": GitMerge,
  "logic.split": GitFork,
  "control.foreach": Repeat,
  "loop.item": ArrowRightToLine,
  "loop.yield": ArrowLeftToLine,
  "error.handle": ShieldAlert,
  "error.raise": CircleX,
  "http.download": Download,
  "http.upload": Upload,
  "file.read": FileText,
  "file.write": FilePen,
  "text.extract": ScanText,
  "text.compare": Diff,
  "html.parse": CodeXml,
  "convert.csv_to_json": ArrowLeftRight,
  "convert.json_to_csv": ArrowLeftRight,
  "convert.markdown_to_email": Mail,
  "convert.text_to_file": File,
  "convert.pdf_to_png": FileImage,
  "image.transform": ImageIcon,
  "code.python.simple": Code2,
  "code.python.sandbox": Terminal,
  "code.javascript.sandbox": FileCode2,
  "ai.prompt": MessageSquareText,
  "ai.classify": Tags,
  "ai.extract": ScanSearch,
  "ai.rewrite": Languages,
  "knowledge.add": BookPlus,
  "decide.yes_no": Scale,
  "decide.choose": ListChecks,
  "decide.score": Gauge,
  "table.exists": TableProperties,
  "table.record.exists": SearchCheck,
};

const BY_CATEGORY: Record<string, NodeIcon> = {
  triggers: Zap,
  core: Flag,
  agent: Bot,
  model: Sparkles,
  decide: Scale,
  knowledge: Library,
  data: Braces,
  transform: WandSparkles,
  tables: Table2,
  files: File,
  code: Code2,
  logic: GitBranch,
  control: Repeat,
  error: ShieldAlert,
  http: Globe,
  mcp: brandMark("mcp"),
  email: Mail,
  notification: Bell,
  people: UserCheck,
  debug: Bug,
};

/** The chat platforms whose steps form a group of their own, drawn with the platform's mark. */
const PLATFORM_MARKS: Record<string, NodeIcon> = {
  slack: brandMark("slack"),
  mattermost: brandMark("mattermost"),
  whatsapp: brandMark("whatsapp"),
  telegram: brandMark("telegram"),
  teams: brandMark("microsoftteams"),
  // An app's group in the picker, which holds its trigger and its MCP actions.
  ...APP_MARKS,
};

/**
 * What a platform step does, by the operation its id ends with (`slack.message.send`),
 * in the order a group lists them: acting first, then reading, then looking up.
 */
const OPERATION_ICONS: Record<string, NodeIcon> = {
  "message.send": Send,
  "message.update": Pencil,
  "messages.read": MessageSquareText,
  "members.list": Users,
  "channels.find": Search,
  "message.mark": Tag,
};

/** Where a step sorts within its group: a platform's operations in their own order. */
export function operationRank(definitionId: string): number {
  const operation = definitionId.split(".").slice(1).join(".");
  const index = Object.keys(OPERATION_ICONS).indexOf(operation);
  return index === -1 ? Object.keys(OPERATION_ICONS).length : index;
}

const DANGER_CATEGORIES: ReadonlySet<string> = new Set(["error"]);

/**
 * The picker's sections, in the order a workflow reads, and the groups under
 * each. A group is a catalog `category`; a category no section names is shown
 * last, under its own name.
 */
export const PICKER_SECTIONS = [
  { id: "start", groups: ["triggers"] },
  { id: "ai", groups: ["agent", "model", "decide", "knowledge"] },
  { id: "flow", groups: ["logic", "control", "error", "people", "core"] },
  { id: "data", groups: ["tables", "data", "transform", "files", "code"] },
  {
    id: "apps",
    groups: [
      "gmail",
      "google_calendar",
      "google_drive",
      "google_docs",
      "google_sheets",
      "google_slides",
      "google_workspace",
      "outlook",
      "outlook_calendar",
      "onedrive",
      "excel",
      "word",
      "teams",
      "imap_mail",
      "odoo_contacts",
      "odoo_crm",
      "odoo_sales",
      "odoo_accounting",
      "odoo_inventory",
      "odoo_projects",

      "microsoft_365",
      "slack",
      "mattermost",
      "telegram",
      "whatsapp",
      "mcp",
      "http",
      "email",
      "notification",
    ],
  },
] as const;

/** Every group in picker order - what `categoryRank` sorts by. */
export const CATEGORY_ORDER: readonly string[] = PICKER_SECTIONS.flatMap(
  (section) => section.groups,
);

/** Categories a builder never needs in the picker. */
export const HIDDEN_CATEGORIES: ReadonlySet<string> = new Set(["debug"]);

/** The family a catalog `category` is drawn in; one no section names is Flow. */
export function nodeFamily(category: string): NodeFamily {
  if (DANGER_CATEGORIES.has(category)) return "error";
  const section = PICKER_SECTIONS.find((candidate) =>
    (candidate.groups as readonly string[]).includes(category),
  );
  return section?.id ?? "flow";
}

/** Tile colours by family, as the `node-tile-*` classes in the stylesheet; Flow and Error keep today's. */
const FAMILY_TILE: Record<NodeFamily, string> = {
  start: "node-tile-start rounded-full",
  ai: "node-tile-ai",
  flow: TONE_CLASS.neutral,
  data: "node-tile-data",
  apps: "node-tile-apps",
  error: TONE_CLASS.danger,
};

/**
 * The glyph at the left of a card's header, beside its "Family · Kind" label: the
 * family at a glance, where the step's own icon sits in the card's body.
 */
export const FAMILY_ICON: Record<NodeFamily, NodeIcon> = {
  start: Zap,
  ai: Sparkles,
  flow: Workflow,
  data: Braces,
  apps: Blocks,
  error: ShieldAlert,
};

/** The ink of the "Family · Kind" label above a card's name. */
const FAMILY_LABEL: Record<NodeFamily, string> = {
  start: "text-foreground",
  ai: "text-[var(--family-ai-ink)]",
  flow: "text-muted-foreground",
  data: "text-[var(--family-data-ink)]",
  apps: "text-[var(--family-apps-ink)]",
  error: "text-[var(--family-error-ink)]",
};

/** The ink of a family's label: its colour, or grey in Simple. */
export function familyLabelClass(family: NodeFamily, style: NodeStyle): string {
  return style === "colour" ? FAMILY_LABEL[family] : "text-muted-foreground";
}

/** A card's header: its family's tint, ruled off from the body in its family's line. */
const FAMILY_HEADER: Record<NodeFamily, string> = {
  start: "bg-[var(--family-start-subtle)] border-[var(--family-start-line)]",
  ai: "bg-[var(--family-ai-subtle)] border-[var(--family-ai-line)]",
  flow: "bg-[var(--family-flow-subtle)] border-[var(--family-flow-line)]",
  data: "bg-[var(--family-data-subtle)] border-[var(--family-data-line)]",
  apps: "bg-[var(--family-apps-subtle)] border-[var(--family-apps-line)]",
  error: "bg-[var(--family-error-subtle)] border-[var(--family-error-line)]",
};

/** A card's own border, in its family's line. */
const FAMILY_BORDER: Record<NodeFamily, string> = {
  start: "border-[var(--family-start-line)]",
  ai: "border-[var(--family-ai-line)]",
  flow: "border-[var(--family-flow-line)]",
  data: "border-[var(--family-data-line)]",
  apps: "border-[var(--family-apps-line)]",
  error: "border-[var(--family-error-line)]",
};

/** A card header's tint and rule: its family's, or the neutral one in Simple. */
export function familyHeaderClass(family: NodeFamily, style: NodeStyle): string {
  return style === "colour" ? FAMILY_HEADER[family] : "bg-muted border-border";
}

/** A card's border: its family's line, or the plain border in Simple. */
export function familyBorderClass(family: NodeFamily, style: NodeStyle): string {
  return style === "colour" ? FAMILY_BORDER[family] : "border-border";
}

/** A picker section's swatch beside its heading; the catch-all "More" section has none. */
const SECTION_SWATCH: Record<string, string> = {
  start: "bg-primary",
  ai: "bg-[var(--family-ai)]",
  flow: "bg-muted-foreground/40",
  data: "bg-[var(--family-data-ink)]",
  apps: "bg-[var(--family-apps-ink)]",
};

export function sectionSwatchClass(sectionId: string): string | undefined {
  return SECTION_SWATCH[sectionId];
}

export interface NodeVisual {
  icon: NodeIcon;
  /** Classes for the icon tile: its background and the icon's colour. */
  tileClass: string;
  family: NodeFamily;
}

/** Triggers drawn with a brand's mark, which sits on the white tile like an Apps step's. */
const BRAND_TRIGGERS: ReadonlySet<string> = new Set(["trigger.github", "trigger.gmail"]);

function tile(
  category: string,
  style: NodeStyle,
  definitionId = "",
): { tileClass: string; family: NodeFamily } {
  const family = nodeFamily(category);
  if (style === "colour") {
    const branded = BRAND_TRIGGERS.has(definitionId);
    return { tileClass: branded ? "node-tile-apps rounded-full" : FAMILY_TILE[family], family };
  }
  return { tileClass: TONE_CLASS[family === "error" ? "danger" : "neutral"], family };
}

/** A step's own icon, its platform's mark, or its group's icon. */
function nodeIcon(definitionId: string, category: string): NodeIcon {
  return BY_ID[definitionId] ?? PLATFORM_MARKS[category] ?? BY_CATEGORY[category] ?? Zap;
}

/** The group a step belongs to where its id's own prefix names another. */
const PREFIX_CATEGORY: Record<string, string> = {
  trigger: "triggers",
  table: "tables",
  file: "files",
  human: "people",
};

/** A step's icon from its id alone, for a card that lists steps without their definitions. */
export function stepIcon(definitionId: string): NodeIcon {
  const prefix = definitionId.split(".")[0] ?? "";
  return nodeIcon(definitionId, PREFIX_CATEGORY[prefix] ?? prefix);
}

/** How one step is drawn: its icon and its family's tile. */
export function nodeVisual(definitionId: string, category: string, style: NodeStyle): NodeVisual {
  return { icon: nodeIcon(definitionId, category), ...tile(category, style, definitionId) };
}

/**
 * How one step is drawn among its group's steps in the picker: a platform
 * step by what it does, since every row beside it carries the same mark.
 */
export function operationVisual(
  definitionId: string,
  category: string,
  style: NodeStyle,
): NodeVisual {
  if (PLATFORM_MARKS[category] === undefined) return nodeVisual(definitionId, category, style);
  const operation = definitionId.split(".").slice(1).join(".");
  return { icon: OPERATION_ICONS[operation] ?? Zap, ...tile(category, style) };
}

/** How a group is drawn in the picker: its platform's mark, or its own icon. */
export function groupVisual(category: string, style: NodeStyle): NodeVisual {
  return {
    icon: PLATFORM_MARKS[category] ?? BY_CATEGORY[category] ?? Zap,
    ...tile(category, style),
  };
}

/** Where `category` sorts in the picker; an unknown one goes last, alphabetically. */
export function categoryRank(category: string): number {
  const index = CATEGORY_ORDER.indexOf(category);
  return index === -1 ? CATEGORY_ORDER.length : index;
}
