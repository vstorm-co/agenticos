"use client";

import { useState } from "react";
import { Eye, EyeOff, PencilLine, Search, ShieldCheck, ShieldOff } from "lucide-react";
import { useTranslations } from "next-intl";

import {
  Checkbox,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
  IconButton,
  Input,
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
  Switch,
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui";
import type { McpToolInfo } from "@/lib/mcp-connections-api";
import { narrowedSelection } from "@/lib/mcp-servers";
import type {
  McpApproval,
  McpToolApproval,
  McpToolVisibility,
  ToolUIVisibility,
} from "@/types/agents";

/** Past this many tools the list gets a search box. */
const SEARCHABLE = 8;

/** What people see of a tool's calls, as the capability tools' own select says it. */
const VISIBILITY_OPTIONS: { value: ToolUIVisibility; words: string }[] = [
  { value: "public", words: "callsShownAll" },
  { value: "redacted", words: "callsShownArgs" },
  { value: "private", words: "callsShownNone" },
];

/** The tools' visibilities with one changed, `public` written as no entry at all. */
export function withVisibility(
  shown: McpToolVisibility,
  tool: string,
  visibility: ToolUIVisibility,
): McpToolVisibility {
  const { [tool]: _previous, ...rest } = shown;
  return visibility === "public" ? rest : { ...rest, [tool]: visibility };
}

/**
 * A tool's name as a person reads it: `notion-create-pages` is "Create pages".
 * The server's own prefix is dropped, since every tool in the list carries it.
 */
export function readableToolName(name: string, prefix: string | null): string {
  let rest = name;
  if (prefix !== null) {
    for (const separator of ["-", "_"]) {
      if (rest.toLowerCase().startsWith(`${prefix.toLowerCase()}${separator}`)) {
        rest = rest.slice(prefix.length + 1);
        break;
      }
    }
  }
  const words = rest.replace(/[-_]+/g, " ").trim();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/**
 * Whether a call to this tool waits for a person: the tool's own approval, else
 * the binding's policy and the server's read-only hint. `approval_needed` in
 * `backend/app/agents/mcp.py` is the rule; this says it the same way.
 */
export function asksFirst(
  tool: McpToolInfo,
  approval: McpApproval,
  toolApproval: McpToolApproval,
  defaultAllow = false,
): boolean {
  if (Object.hasOwn(toolApproval, tool.name)) return toolApproval[tool.name] === "required";
  return approval === "all" || (approval === "writes" && tool.read_only !== true && !defaultAllow);
}

/**
 * Whether a binding set to run freely lets a tool that changes something run
 * without asking: one of its tools the server does not mark read-only, or a server
 * whose tools are not listed yet. Only `none` says so, and a binding that allows no
 * tools says nothing; a tool set to never ask on its own is a choice made for that tool.
 */
export function runsChangesUnasked(
  binding: {
    approval: McpApproval;
    allowed_tools: string[] | null;
    tool_approval?: McpToolApproval;
  },
  tools: McpToolInfo[] | null,
): boolean {
  const allowed = binding.allowed_tools;
  if (binding.approval !== "none" || allowed?.length === 0) return false;
  if (tools === null) return true;
  return tools.some(
    (tool) =>
      (allowed === null || allowed.includes(tool.name)) &&
      tool.read_only !== true &&
      !asksFirst(tool, binding.approval, binding.tool_approval ?? {}),
  );
}

/** What a group's select says: one answer for all of its tools, or each their own. */
export type GroupApproval = "ask" | "run" | "mixed";

/**
 * The tools an agent may call after ticking or unticking, always as a list:
 * ticking the last one back gives today's tools, and taking those the server
 * adds later is `NewToolsSwitch`'s decision alone. A tick never meets null, since
 * null has every tool ticked and the first click unticks one.
 */
export function chosenTools(tools: { name: string }[], chosen: Set<string>): string[] {
  return tools.map((tool) => tool.name).filter((name) => chosen.has(name));
}

/**
 * Whether a tool the server adds later reaches this agent on its own - `allowed`
 * null - or the agent keeps the tools listed. On only with every tool chosen: a
 * spec cannot say "these, and whatever comes", so turning it on with a tool
 * unticked would quietly give that tool back.
 */
export function NewToolsSwitch({
  tools,
  allowed,
  onChange,
  disabled,
}: {
  tools: { name: string }[];
  allowed: string[] | null;
  onChange: (next: string[] | null) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("agents");
  // With no tools read yet, switching it off would keep none.
  if (tools.length === 0) return null;
  const narrowed = allowed !== null && !tools.every((tool) => allowed.includes(tool.name));
  const state = allowed === null ? "on" : narrowed ? "narrowed" : "off";
  return (
    <div className="flex items-start justify-between gap-3">
      <div className="min-w-0 space-y-0.5">
        <p className="text-[13px] font-medium">{t("toolsAddNew")}</p>
        <p className="text-muted-foreground text-xs">{t("toolsAddNewHint", { state })}</p>
      </div>
      <Switch
        checked={allowed === null}
        disabled={disabled || narrowed}
        onCheckedChange={(on) => onChange(on ? null : tools.map((tool) => tool.name))}
        aria-label={t("toolsAddNew")}
        className="shrink-0"
      />
    </div>
  );
}

/**
 * Which of a server's tools the agent may call, and which wait for a person -
 * the reads and the changes as two groups, each with its own approval, and
 * every tool with its own beside it.
 *
 * `allowed` null is every tool, those the server adds later included, which is
 * what a fresh binding means; unticking one narrows to the rest, and ticking it
 * back gives today's tools only. `NewToolsSwitch` says which of the two it is.
 *
 * The group selects say the binding's one setting per group, `writes` until
 * somebody sets it; `writes` lets reads run and asks before changes. Asking
 * before a read means asking before everything, and letting changes run means
 * letting everything run. Choosing for a group sets every tool in it, so the
 * group's tools lose any setting of their own.
 *
 * A tool set apart from its group is kept in `toolApproval`, and only while it
 * differs: how a server that marks nothing read-only lets its reads run while
 * its writes ask (#2884). A group whose tools differ reads "Per tool", and a
 * tool the server adds later takes its group's setting.
 */
export function McpToolChecklist({
  tools,
  allowed,
  onChange,
  approval,
  toolApproval,
  onApproval,
  visibility,
  onVisibility,
  prefix,
  disabled,
}: {
  tools: McpToolInfo[];
  allowed: string[] | null;
  onChange: (next: string[] | null) => void;
  approval: McpApproval;
  /** Each tool's own approval, where it has one. */
  toolApproval: McpToolApproval;
  /** One callback for both: choosing for a group changes the two together. */
  onApproval: (approval: McpApproval, toolApproval: McpToolApproval) => void;
  /** What people see of each tool's calls, where any is hidden. */
  visibility: McpToolVisibility;
  onVisibility: (next: McpToolVisibility) => void;
  /** The server's catalog key, which its tool names usually start with. */
  prefix: string | null;
  disabled?: boolean;
}) {
  const t = useTranslations("agents");
  const [query, setQuery] = useState("");
  const chosen = new Set(allowed ?? tools.map((tool) => tool.name));
  const needle = query.trim().toLowerCase();
  const matches = (tool: McpToolInfo) =>
    needle === "" ||
    tool.name.toLowerCase().includes(needle) ||
    tool.description.toLowerCase().includes(needle);
  const toggle = (names: string[], on: boolean) => {
    const next = new Set(chosen);
    for (const name of names) {
      if (on) next.add(name);
      else next.delete(name);
    }
    onChange(narrowedSelection(next, tools, allowed));
  };

  const reads = tools.filter((tool) => tool.read_only === true);
  const writes = tools.filter((tool) => tool.read_only !== true);
  // What the binding's one setting says for each group, before any tool's own.
  const readsAsk = approval === "all";
  const writesAsk = approval !== "none";
  const asks = (tool: McpToolInfo) => asksFirst(tool, approval, toolApproval);
  const summary = (group: McpToolInfo[]): GroupApproval => {
    const asking = group.filter(asks).length;
    return asking === 0 ? "run" : asking === group.length ? "ask" : "mixed";
  };
  /** The tools' own settings, less those `dropped` says to drop. */
  const keeping = (dropped: (name: string) => boolean): McpToolApproval =>
    Object.fromEntries(Object.entries(toolApproval).filter(([name]) => !dropped(name)));
  const inGroup = (group: McpToolInfo[]) => (name: string) =>
    group.some((tool) => tool.name === name);
  const setToolAsks = (tool: McpToolInfo, ask: boolean) => {
    const others = keeping((name) => name === tool.name);
    // Set back to what its group does, the tool follows its group again.
    onApproval(
      approval,
      ask === asksFirst(tool, approval, {})
        ? others
        : { ...others, [tool.name]: ask ? "required" : "never" },
    );
  };
  const seen = (tool: McpToolInfo): ToolUIVisibility => visibility[tool.name] ?? "public";
  const setToolSeen = (tool: McpToolInfo, next: ToolUIVisibility) =>
    onVisibility(withVisibility(visibility, tool.name, next));

  return (
    <div className="space-y-4">
      <NewToolsSwitch tools={tools} allowed={allowed} onChange={onChange} disabled={disabled} />
      {tools.length > SEARCHABLE && (
        <div className="relative">
          <Search className="text-muted-foreground pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2" />
          <Input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={t("toolsSearch")}
            aria-label={t("toolsSearch")}
            className="h-8 rounded-lg pl-8 md:text-[13px]"
          />
        </div>
      )}
      {reads.length > 0 && (
        <ToolGroup
          label={t("toolsReads")}
          tools={reads}
          shown={reads.filter(matches)}
          chosen={chosen}
          approval={summary(reads)}
          onAsk={(ask) =>
            onApproval(ask ? "all" : writesAsk ? "writes" : "none", keeping(inGroup(reads)))
          }
          asks={asks}
          onToolAsk={setToolAsks}
          seen={seen}
          onToolSeen={setToolSeen}
          onToggle={toggle}
          prefix={prefix}
          disabled={disabled}
        />
      )}
      <ToolGroup
        // A server that marks nothing read-only is one list of tools, every
        // one of which may change something.
        label={reads.length > 0 ? t("toolsWrites") : t("serverTools")}
        tools={writes}
        shown={writes.filter(matches)}
        chosen={chosen}
        approval={summary(writes)}
        onAsk={(ask) =>
          onApproval(ask ? (readsAsk ? "all" : "writes") : "none", keeping(inGroup(writes)))
        }
        asks={asks}
        onToolAsk={setToolAsks}
        seen={seen}
        onToolSeen={setToolSeen}
        onToggle={toggle}
        prefix={prefix}
        disabled={disabled}
      />
      {approval === "none" && writes.some((tool) => chosen.has(tool.name) && !asks(tool)) && (
        <p className="text-warning-ink text-xs">{t("runsChangesUnaskedHint")}</p>
      )}
    </div>
  );
}

/**
 * One group of a server's tools: a tick for all of them, one approval for all of
 * them, and each tool on its own row.
 *
 * `changes` marks a tool that changes something, for a group that mixes reads
 * and changes; `fixed` names why a tool's approval cannot be changed, for a tool
 * that always or never asks whatever the binding says.
 */
export function ToolGroup({
  label,
  tools,
  shown,
  chosen,
  approval,
  onAsk,
  asks,
  onToolAsk,
  seen,
  onToolSeen,
  onToggle,
  prefix,
  changes,
  fixed,
  disabled,
}: {
  label: string;
  tools: McpToolInfo[];
  shown: McpToolInfo[];
  chosen: Set<string>;
  approval: GroupApproval;
  onAsk: (ask: boolean) => void;
  asks: (tool: McpToolInfo) => boolean;
  onToolAsk: (tool: McpToolInfo, ask: boolean) => void;
  /** What people see of each tool's calls; left out, the group offers no choice. */
  seen?: (tool: McpToolInfo) => ToolUIVisibility;
  onToolSeen?: (tool: McpToolInfo, visibility: ToolUIVisibility) => void;
  onToggle: (names: string[], on: boolean) => void;
  prefix: string | null;
  changes?: (tool: McpToolInfo) => boolean;
  fixed?: (tool: McpToolInfo) => string | null;
  disabled?: boolean;
}) {
  const t = useTranslations("agents");
  if (tools.length === 0) return null;
  const on = tools.filter((tool) => chosen.has(tool.name)).length;
  const all = on === tools.length;
  return (
    <section className="min-w-0 space-y-1">
      <div className="flex items-center gap-2">
        <Checkbox
          checked={all}
          disabled={disabled}
          onCheckedChange={() =>
            onToggle(
              tools.map((tool) => tool.name),
              !all,
            )
          }
          aria-label={t("toolsGroupAll", { group: label })}
        />
        <h4 className="text-sm font-medium">{label}</h4>
        <span className="text-muted-foreground bg-foreground/[0.05] rounded-full px-1.5 text-[11px] tabular-nums">
          {t("toolsOf", { chosen: on, total: tools.length })}
        </span>
        <Select
          // No value where the tools differ, so the trigger says so; either
          // choice then sets every one of them.
          value={approval === "mixed" ? "" : approval}
          disabled={
            disabled || (fixed !== undefined && tools.every((tool) => fixed(tool) !== null))
          }
          onValueChange={(next) => onAsk(next === "ask")}
        >
          <SelectTrigger
            icon={ShieldCheck}
            size="sm"
            className="ml-auto w-auto gap-1.5"
            aria-label={t("approvalForGroup", { group: label })}
          >
            <SelectValue placeholder={t("approvalPerTool")} />
          </SelectTrigger>
          <SelectContent align="end">
            <SelectItem value="run">{t("approvalRunFreely")}</SelectItem>
            <SelectItem value="ask">{t("approvalAskFirst")}</SelectItem>
          </SelectContent>
        </Select>
      </div>
      <ul className="grid gap-x-6 sm:grid-cols-2">
        {shown.map((tool) => (
          <ToolRow
            key={tool.name}
            tool={tool}
            chosen={chosen.has(tool.name)}
            asks={asks(tool)}
            onToggle={(on) => onToggle([tool.name], on)}
            onAsk={(ask) => onToolAsk(tool, ask)}
            seen={seen?.(tool)}
            onSeen={onToolSeen && ((next) => onToolSeen(tool, next))}
            prefix={prefix}
            changes={changes?.(tool) ?? false}
            fixed={fixed?.(tool) ?? null}
            disabled={disabled}
          />
        ))}
      </ul>
    </section>
  );
}

/** One tool: whether the agent may call it, whether it asks first, and who sees its calls. */
function ToolRow({
  tool,
  chosen,
  asks,
  onToggle,
  onAsk,
  seen,
  onSeen,
  prefix,
  changes,
  fixed,
  disabled,
}: {
  tool: McpToolInfo;
  chosen: boolean;
  asks: boolean;
  onToggle: (on: boolean) => void;
  onAsk: (ask: boolean) => void;
  seen?: ToolUIVisibility;
  onSeen?: (visibility: ToolUIVisibility) => void;
  prefix: string | null;
  changes: boolean;
  fixed: string | null;
  disabled?: boolean;
}) {
  const t = useTranslations("agents");
  return (
    <li className="border-foreground/[0.06] flex min-w-0 items-center gap-1 border-b">
      <label
        className="hover:bg-foreground/[0.03] flex min-w-0 flex-1 cursor-pointer items-center gap-2.5 rounded-md px-1 py-1.5"
        title={tool.description ? `${tool.name} - ${tool.description}` : tool.name}
      >
        <Checkbox
          checked={chosen}
          disabled={disabled}
          onCheckedChange={(checked) => onToggle(checked === true)}
          aria-label={tool.name}
        />
        <span className="min-w-0 flex-1 truncate text-[13px]">
          {readableToolName(tool.name, prefix)}
        </span>
      </label>
      {changes && (
        <Tooltip>
          <TooltipTrigger asChild>
            <span
              role="img"
              aria-label={t("toolChangesSomething")}
              className="text-muted-foreground grid size-6 shrink-0 place-items-center"
            >
              <PencilLine className="size-3.5" aria-hidden />
            </span>
          </TooltipTrigger>
          <TooltipContent>{t("toolChangesSomething")}</TooltipContent>
        </Tooltip>
      )}
      {/* Beside the label rather than in it, so pressing it is never a tick. */}
      <IconButton
        aria-label={t("approvalForTool", { tool: tool.name })}
        aria-pressed={asks}
        title={fixed ?? (asks ? t("approvalAskFirst") : t("approvalRunFreely"))}
        disabled={disabled || fixed !== null}
        onClick={() => onAsk(!asks)}
        className={asks ? "text-foreground" : "text-muted-foreground/60"}
      >
        {asks ? <ShieldCheck /> : <ShieldOff />}
      </IconButton>
      {seen !== undefined && onSeen && (
        <ToolVisibility tool={tool.name} seen={seen} onSeen={onSeen} disabled={disabled} />
      )}
    </li>
  );
}

/** Who sees one tool's calls: everything, the call without its result, or nothing. */
function ToolVisibility({
  tool,
  seen,
  onSeen,
  disabled,
}: {
  tool: string;
  seen: ToolUIVisibility;
  onSeen: (visibility: ToolUIVisibility) => void;
  disabled?: boolean;
}) {
  const t = useTranslations("agents");
  const words =
    VISIBILITY_OPTIONS.find((option) => option.value === seen)?.words ?? "callsShownAll";
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild disabled={disabled}>
        <IconButton
          aria-label={t("callsShownForTool", { tool })}
          title={t("callsShownNow", { shown: t(words) })}
          className={seen === "public" ? "text-muted-foreground/60" : "text-foreground"}
        >
          {seen === "public" ? <Eye /> : <EyeOff />}
        </IconButton>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel className="text-muted-foreground text-xs font-normal">
          {t("callsShown")}
        </DropdownMenuLabel>
        <DropdownMenuRadioGroup
          value={seen}
          onValueChange={(value) => onSeen(value as ToolUIVisibility)}
        >
          {VISIBILITY_OPTIONS.map((option) => (
            <DropdownMenuRadioItem key={option.value} value={option.value} indicator="check">
              {t(option.words)}
            </DropdownMenuRadioItem>
          ))}
        </DropdownMenuRadioGroup>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
