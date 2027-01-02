"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";
import { ArrowUp, ChevronDown, X } from "lucide-react";

import { AgentAvatar } from "@/components/agents/agent-avatar";
import {
  Button,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuTrigger,
  IconButton,
  Popover,
  PopoverContent,
  PopoverTrigger,
  Textarea,
} from "@/components/ui";
import { SEGMENTED_CLASS, segment } from "@/components/dashboard/segmented";
import { SidePanel } from "@/components/ui/side-panel";
import { cn } from "@/lib/utils";
import type { AgentDetail } from "@/types/agents";
import type { Block } from "./html-editor-source";

/** Who is asked for a change: the agent that made the App. */
export type AppAgent = Pick<AgentDetail, "id" | "slug" | "name" | "has_avatar" | "avatar_color">;

/** What the frame says of the chosen element, as the browser drew it. */
export interface ElementLook {
  size: number;
  /** `#rrggbb`. */
  color: string;
}

const SIZES = [12, 14, 16, 18, 20, 24, 28, 32, 40, 48, 64, 80] as const;
/** Small, medium and large, for a heading and for the text under it. */
const STEPS = { heading: [20, 28, 40], text: [14, 16, 20] } as const;
const STEP_NAMES = ["small", "medium", "large"] as const;

/** A name somebody who never saw HTML would give the element. */
function fieldName(
  block: Block,
): "heading" | "price" | "link" | "button" | "cell" | "item" | "text" {
  if (/^h[1-6]$/.test(block.tag)) return "heading";
  if (
    /^\D{0,3}\d[\d\s.,]*\s?(?:zł|€|\$|£|PLN|EUR|USD|GBP)?$/i.test(block.text.trim()) &&
    /[^\d\s.,]/.test(block.text)
  )
    return "price";
  if (block.tag === "a") return "link";
  if (block.tag === "button") return "button";
  if (block.tag === "td" || block.tag === "th") return "cell";
  if (block.tag === "li") return "item";
  return "text";
}

function Colours({
  label,
  color,
  colours,
  onChange,
}: {
  label: string;
  color: string;
  colours: readonly string[];
  onChange: (color: string) => void;
}) {
  const t = useTranslations("appWorkspace");
  return (
    <div role="group" aria-label={label} className="flex flex-wrap items-center gap-2">
      {colours.map((one) => (
        <button
          key={one}
          type="button"
          aria-label={one}
          aria-pressed={one === color}
          className="border-foreground/15 aria-pressed:ring-foreground focus-visible:ring-ring ring-offset-background size-7 rounded-full border ring-offset-2 outline-none focus-visible:ring-2 aria-pressed:ring-2"
          style={{ background: one }}
          onClick={() => onChange(one)}
        />
      ))}
      <label
        title={t("otherColour")}
        className="border-foreground/25 focus-within:ring-ring relative grid size-7 cursor-pointer place-items-center overflow-hidden rounded-full border border-dashed text-sm focus-within:ring-2"
      >
        <span aria-hidden>+</span>
        <input
          type="color"
          aria-label={t("otherColour")}
          className="absolute inset-0 size-full cursor-pointer opacity-0"
          value={color}
          onChange={(event) => onChange(event.currentTarget.value)}
        />
      </label>
    </div>
  );
}

/** The few things done to one element, beside it: the rest is a press away in the panel. */
export function ElementBar({
  box,
  height,
  look,
  colours,
  agent,
  onWrite,
  onSize,
  onColor,
  onAsk,
  onClose,
}: {
  box: { left: number; top: number; height: number };
  /** Of the frame, to keep the bar inside it. */
  height: number;
  look: ElementLook;
  colours: readonly string[];
  agent: AppAgent | null;
  onWrite: () => void;
  onSize: (size: number) => void;
  onColor: (color: string) => void;
  onAsk: () => void;
  onClose: () => void;
}) {
  const t = useTranslations("appWorkspace");
  const slides = useTranslations("appSlides");
  if (box.top + box.height < 0 || box.top > height) return null;
  const under = box.top + box.height + 10;
  const fits = under + 48 < height;
  const sizes = SIZES.some((size) => size === look.size)
    ? SIZES
    : [...SIZES, look.size].sort((a, b) => a - b);
  return (
    <div
      role="toolbar"
      aria-label={t("elementTools")}
      className="bg-popover animate-in fade-in absolute z-10 flex max-w-[calc(100%-1rem)] items-center gap-0.5 rounded-2xl border p-1 shadow-xl duration-150"
      style={{
        left: "clamp(0.5rem, " + box.left + "px, max(0.5rem, 100% - 25rem))",
        top: fits ? under : Math.max(8, box.top - 54),
      }}
    >
      <Button size="sm" variant="ghost" onClick={onWrite}>
        {t("editText")}
      </Button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button size="sm" variant="ghost" aria-label={slides("size")} className="tabular-nums">
            {t("pixels", { size: look.size })}
            <ChevronDown className="text-muted-foreground size-3.5" aria-hidden />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent className="max-h-72 min-w-28 overflow-y-auto">
          <DropdownMenuRadioGroup
            value={String(look.size)}
            onValueChange={(size) => onSize(Number(size))}
          >
            {sizes.map((size) => (
              <DropdownMenuRadioItem key={size} value={String(size)} className="tabular-nums">
                {t("pixels", { size })}
              </DropdownMenuRadioItem>
            ))}
          </DropdownMenuRadioGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <Popover>
        <PopoverTrigger asChild>
          <IconButton aria-label={slides("color")}>
            <span
              className="border-foreground/25 size-4 rounded-full border"
              style={{ background: look.color }}
            />
          </IconButton>
        </PopoverTrigger>
        <PopoverContent className="w-auto">
          <Colours
            label={slides("color")}
            color={look.color}
            colours={colours}
            onChange={onColor}
          />
        </PopoverContent>
      </Popover>
      <IconButton aria-label={t("close")} onClick={onClose}>
        <X />
      </IconButton>
      {agent && (
        <Button
          size="sm"
          variant="secondary"
          aria-label={t("askAgent", { name: agent.name })}
          onClick={onAsk}
        >
          <AgentAvatar
            agentId={agent.id}
            slug={agent.slug}
            hasAvatar={agent.has_avatar ?? false}
            colorSlot={agent.avatar_color}
            size="sm"
          />
          <span className="max-w-32 truncate max-sm:hidden">
            {t("askAgent", { name: agent.name })}
          </span>
        </Button>
      )}
    </div>
  );
}

/** The chosen element and what stands with it, as plain fields; or say it in words. */
export function ElementPanel({
  block,
  together,
  look,
  colours,
  agent,
  asking,
  children,
  onPick,
  onWrite,
  onSelectText,
  onSize,
  onColor,
  onAsk,
  onClose,
}: {
  block: Block;
  /** The card or row the element is in, itself included. */
  together: readonly Block[];
  look: ElementLook | null;
  colours: readonly string[];
  agent: AppAgent | null;
  /** Whether it opened to ask, rather than to type the text. */
  asking: boolean;
  /** In place of the fields, for an element that is a file. */
  children?: React.ReactNode;
  onPick: (block: Block) => void;
  onWrite: (block: Block, text: string) => void;
  onSelectText: (text: string) => void;
  onSize: (size: number | null) => void;
  onColor: (color: string) => void;
  /** Sends the wish about this element; the panel stays when it was not sent. */
  onAsk: (body: string) => Promise<void>;
  onClose: () => void;
}) {
  const t = useTranslations("appWorkspace");
  const slides = useTranslations("appSlides");
  const [wish, setWish] = useState("");
  const [sending, setSending] = useState(false);
  const text = useRef<HTMLTextAreaElement>(null);
  const ask = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    (asking ? ask : text).current?.focus();
  }, [asking]);
  const steps = STEPS[fieldName(block) === "heading" ? "heading" : "text"];
  async function send() {
    if (!wish.trim() || sending) return;
    setSending(true);
    await onAsk(wish.trim());
    setSending(false);
  }
  const names = together.map(fieldName);
  const shortNames = {
    small: t("sizes.smallShort"),
    medium: t("sizes.mediumShort"),
    large: t("sizes.largeShort"),
  };
  return (
    <SidePanel
      title={(together[names.indexOf("heading")] ?? block).text.trim() || t("element")}
      onClose={onClose}
      className="max-h-none w-80 self-stretch xl:w-88 2xl:w-96"
      footer={
        agent &&
        !children && (
          <form
            className="relative w-full"
            onSubmit={(event) => {
              event.preventDefault();
              void send();
            }}
          >
            <Textarea
              ref={ask}
              rows={1}
              value={wish}
              maxLength={8000}
              disabled={sending}
              aria-label={t("askAgent", { name: agent.name })}
              placeholder={t("sayWhat")}
              className="min-h-0 pe-12"
              onChange={(event) => setWish(event.currentTarget.value)}
              onKeyDown={(event) => {
                if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
                  return;
                event.preventDefault();
                void send();
              }}
            />
            <IconButton
              type="submit"
              variant="default"
              className="absolute end-1.5 bottom-1.5 rounded-full"
              aria-label={t("askAgent", { name: agent.name })}
              disabled={!wish.trim() || sending}
            >
              <ArrowUp />
            </IconButton>
          </form>
        )
      }
    >
      {children ?? (
        <div className="space-y-4">
          {together.map((one, at) => {
            const name = names[at] ?? "text";
            const label = t("fields." + name);
            // Two texts in one card are told apart by their number.
            const nth = names.slice(0, at + 1).filter((other) => other === name).length;
            const many = names.filter((other) => other === name).length > 1;
            return (
              <label key={one.index} className="block space-y-1.5">
                <span className="text-muted-foreground text-xs">
                  {many ? `${label} ${nth}` : label}
                </span>
                <Textarea
                  ref={one.index === block.index ? text : undefined}
                  rows={1}
                  className="min-h-0"
                  value={one.text}
                  onFocus={() => {
                    if (one.index !== block.index) onPick(one);
                  }}
                  onChange={(event) => onWrite(one, event.currentTarget.value)}
                  onSelect={(event) => {
                    const { selectionStart: from, selectionEnd: to, value } = event.currentTarget;
                    if (to > from) onSelectText(value.slice(from, Math.min(to, from + 8000)));
                  }}
                />
              </label>
            );
          })}
          {look && (
            <>
              <div className="flex items-center justify-between gap-3">
                <span className="text-muted-foreground text-xs">{slides("size")}</span>
                <div role="group" aria-label={slides("size")} className={SEGMENTED_CLASS}>
                  {STEP_NAMES.map((name, at) => {
                    const size = steps[at] ?? steps[0];
                    const on = look.size === size;
                    return (
                      <button
                        key={name}
                        type="button"
                        aria-label={t("sizes." + name)}
                        aria-pressed={on}
                        className={cn(segment(on), "min-w-9 justify-center")}
                        // Pressed again it goes back to what the page says on its own.
                        onClick={() => onSize(on ? null : size)}
                      >
                        {shortNames[name]}
                      </button>
                    );
                  })}
                </div>
              </div>
              <div className="flex items-center justify-between gap-3">
                <span className="text-muted-foreground text-xs">{slides("color")}</span>
                <Colours
                  label={slides("color")}
                  color={look.color}
                  colours={colours}
                  onChange={onColor}
                />
              </div>
            </>
          )}
        </div>
      )}
    </SidePanel>
  );
}
