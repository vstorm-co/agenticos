import {
  CalendarClock,
  Code2,
  Eye,
  FlaskConical,
  Globe,
  Mic,
  Network,
  Mail,
  Reply,
  ServerCog,
  Smartphone,
  Sparkles,
  Zap,
} from "lucide-react";
import {
  ChatIcon as MessageSquare,
  TableIcon,
  WorkflowIcon as Workflow,
} from "@/components/icons/product-icons";
import { useTranslations } from "next-intl";

import { brandMark } from "@/components/icons/brand-icon";
import { cn } from "@/lib/utils";
import type { Translate } from "@/lib/agent-step-captions";

/**
 * One mark per name a run goes by (`surface_name`) - the single mapping the run
 * table and the surface filter both draw from, so a surface never wears two faces.
 *
 * The messaging channels get their brand marks, the same components the
 * channels list draws, monochrome `currentColor` like every brand mark in the
 * console. The console's own surfaces speak the exposure cards' vocabulary
 * (`surface-picker.tsx`): a run from the widget wears the Website widget
 * card's globe, an API run the Public API card's code tag - so what somebody
 * published and what ran through it carry the same face. The dashboard chat,
 * which no card publishes, is the chat bubble. A scheduled run - the one member
 * a trigger stamps rather than a person reaching the agent - wears the clock.
 */
const MARKS = {
  web: MessageSquare,
  embed: Globe,
  api: Code2,
  follow_ups: Sparkles,
  slack: brandMark("slack"),
  telegram: brandMark("telegram"),
  mattermost: brandMark("mattermost"),
  // Another system's agent, which A2A names by no brand of its own.
  a2a: Network,
  teams: brandMark("microsoftteams"),
  sms: Smartphone,
  email: Mail,
  imessage: MessageSquare,

  discord: brandMark("discord"),
  matrix: brandMark("matrix"),
  whatsapp: brandMark("whatsapp"),
  feishu: brandMark("feishu"),
  google_chat: brandMark("googlechat"),
  zalo: MessageSquare,
  // Nobody sat at a keyboard for these two: a clock for the run a schedule was
  // due to make, a bolt for the one an event fired. They are in this table and
  // not yet in `SURFACES` on the filter bar, because the filter's vocabulary is
  // what the backend will validate a query against - offering a value it refuses
  // is a 422, and the branch that writes these surfaces adds them there.
  schedule: CalendarClock,
  trigger: Zap,
  eval: FlaskConical,
  // A workflow's `agent.run` step - the workflows module's own mark, so a run a
  // graph asked for is recognisable as one.
  workflow: Workflow,
  // The routines list's own mark for a watch.
  watch_check: Eye,
  channel_reply: Reply,
  platform_work: ServerCog,
  // An agent filling a table column's cells: the tables module's own mark.
  table: TableIcon,
} as const;

/** The display name beside the mark - "Mattermost", not the enum's lowercase. */
const LABEL_KEYS = {
  web: "surfaceWeb",
  embed: "surfaceEmbed",
  api: "surfaceApi",
  follow_ups: "surfaceFollowUps",
  slack: "surfaceSlack",
  telegram: "surfaceTelegram",
  mattermost: "surfaceMattermost",
  a2a: "surfaceA2a",
  teams: "surfaceTeams",
  sms: "surfaceSms",
  email: "surfaceEmail",
  imessage: "surfaceImessage",

  discord: "surfaceDiscord",
  matrix: "surfaceMatrix",
  whatsapp: "surfaceWhatsapp",
  feishu: "surfaceFeishu",
  google_chat: "surfaceGoogleChat",
  zalo: "surfaceZalo",
  schedule: "surfaceSchedule",
  trigger: "surfaceTrigger",
  eval: "surfaceEval",
  workflow: "surfaceWorkflow",
  watch_check: "surfaceWatchCheck",
  channel_reply: "surfaceChannelReply",
  platform_work: "platformWork",
  table: "surfaceTable",
} as const;

/**
 * What a surface is called on screen, from the same module that draws its
 * mark - one vocabulary. A surface this build has no name for falls back to
 * the raw value, the same honesty the mark shows by rendering nothing.
 */
export function surfaceLabel(surface: string, t: Translate): string {
  const key = LABEL_KEYS[surface as keyof typeof LABEL_KEYS];
  return key === undefined ? surface : t(key);
}

/**
 * The mark alone, decorative beside its own name.
 *
 * Callers render the surface name next to it, which is what carries the fact
 * for a screen reader - so the icon is `aria-hidden`, never a second, redundant
 * announcement of the same word.
 */
export function SurfaceIcon({ surface, className }: { surface: string; className?: string }) {
  // The table directly rather than through the accessor below: a lookup that
  // goes via a function reads to the compiler's rules as a component *created*
  // during render, and the two are the same table either way.
  const Mark = MARKS[surface as keyof typeof MARKS];
  if (Mark === undefined) return null;
  return <Mark className={cn("h-3.5 w-3.5 shrink-0", className)} aria-hidden />;
}

/**
 * The mark itself, for a caller that needs the component rather than an element.
 *
 * The agent map's tiles take an icon as a prop, and reading `MARKS` there would
 * be a second table - which is the thing this module exists to prevent.
 */
export function surfaceIconComponent(surface: string) {
  return MARKS[surface as keyof typeof MARKS];
}

/** A microphone for a voice call (#54); nothing for text, which is every other run. */
export function ModalityBadge({ modality }: { modality: "text" | "voice" }) {
  const t = useTranslations("pages.runs");
  if (modality !== "voice") return null;
  return (
    <span className="inline-flex items-center" title={t("modalityVoice")}>
      <Mic className="h-3.5 w-3.5 shrink-0" aria-hidden />
      <span className="sr-only">{t("modalityVoice")}</span>
    </span>
  );
}
