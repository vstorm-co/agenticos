"use client";

import { useState, type ReactNode } from "react";
import { usePhoneLayout } from "@/hooks/use-phone-layout";
import { ChevronDown, Globe, Monitor, Moon, Sun } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import type { LucideIcon } from "lucide-react";

import {
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubContent,
  DropdownMenuSubTrigger,
} from "@/components/ui/dropdown-menu";
import { useChooseLocale } from "@/hooks/use-choose-locale";
import { useMounted } from "@/hooks/use-mounted";
import { useResolvedTheme } from "@/hooks/use-resolved-theme";
import { LookPreview } from "@/components/settings/look-preview";
import { PaletteSwatch } from "@/components/settings/palette-picker";
import {
  CHAT_FONT_FAMILY,
  CHAT_FONTS,
  isChatFont,
  isLook,
  isPalette,
  LOOKS,
  PALETTES,
} from "@/lib/appearance";
import { getLocaleFlag, getLocaleLabel, locales, type Locale } from "@/i18n";
import { getResolvedTheme, useThemeStore, type Theme } from "@/stores/theme-store";

/**
 * The preferences that belong to the person rather than to the page: which
 * theme and which language. The rest of them - the voice glow and motion - live
 * with the theme under Settings → Profile → Appearance.
 *
 * They used to be two icon buttons in a strip at the foot of the column,
 * beside search and the bell. That strip mixed two things a person does
 * ("find something", "what happened") with two they set once and forget, and
 * it filed all four under a row of unlabelled glyphs - so the language control
 * was a globe you had to click to find out what it did.
 *
 * Here they are named rows in the account menu, which is where every
 * comparable product keeps them and where the question they answer already
 * lives: this menu is "who am I, and how do I want this". Each one says its
 * current value on the trigger, so the menu answers "what language is this in"
 * without a second click.
 *
 * Submenus rather than a flat list of rows: the account menu's own entries are
 * the organization, the profile and signing out, and burying those under three
 * themes and three languages inverts what it is for.
 *
 * Each choice is a Radix `RadioItem`, not a `<button role="menuitemradio">`.
 * The hand-rolled version looked identical and was unreachable: Radix builds a
 * roving-focus collection from its own primitives, so a plain button inside a
 * menu is skipped by the arrow keys while the menu suppresses Tab - which made
 * both of these keyboard-inaccessible the moment they moved in here.
 */

type SectionProps = { expanded: boolean; toggle: () => void };

export function AccountPreferences() {
  const [section, setSection] = useState<"appearance" | "language" | null>(null);
  return (
    <>
      <AppearanceMenu
        expanded={section === "appearance"}
        toggle={() => setSection(section === "appearance" ? null : "appearance")}
      />
      <LanguageMenu
        expanded={section === "language"}
        toggle={() => setSection(section === "language" ? null : "language")}
      />
    </>
  );
}

/** A second column cannot fit beside the account menu on a phone. */
function PreferenceSection({
  expanded,
  toggle,
  trigger,
  width,
  children,
}: SectionProps & {
  trigger: ReactNode;
  width: string;
  children: ReactNode;
}) {
  const phone = usePhoneLayout();
  if (!phone)
    return (
      <DropdownMenuSub>
        <DropdownMenuSubTrigger className="gap-2">{trigger}</DropdownMenuSubTrigger>
        <DropdownMenuSubContent className={width}>{children}</DropdownMenuSubContent>
      </DropdownMenuSub>
    );
  return (
    <>
      <DropdownMenuItem
        aria-expanded={expanded}
        className="gap-2"
        onSelect={(event) => {
          event.preventDefault();
          toggle();
        }}
      >
        {trigger}
        <ChevronDown aria-hidden className={expanded ? "rotate-180" : undefined} />
      </DropdownMenuItem>
      {expanded && <div className="bg-muted my-1 rounded-xl p-1">{children}</div>}
    </>
  );
}

const THEME_ICON: Record<Theme, LucideIcon> = {
  light: Sun,
  dark: Moon,
  system: Monitor,
};

const THEME_LABEL: Record<Theme, string> = {
  light: "light",
  dark: "dark",
  system: "system",
};

/** Theme and style share the same preferences as the full Appearance settings. */
function AppearanceMenu(props: SectionProps) {
  const t = useTranslations("theme");
  const ta = useTranslations("appearance");
  const { theme, setTheme, look, setLook, palette, setPalette, chatFont, setChatFont } =
    useThemeStore();
  const resolved = useResolvedTheme();
  // `false` on the server, `true` once hydrated - `useMounted` says why.
  const mounted = useMounted();

  const current: Theme = theme ?? "system";
  // Before hydration the stored preference is unknown, so the trigger shows the
  // resolved theme's own icon rather than guessing at the setting behind it.
  const TriggerIcon = mounted ? THEME_ICON[current] : THEME_ICON[getResolvedTheme(theme)];

  return (
    <PreferenceSection
      {...props}
      width="w-72"
      trigger={
        <>
          {" "}
          <TriggerIcon className="h-4 w-4 shrink-0" aria-hidden />
          <span className="flex-1">{t("appearance")}</span>
          {mounted ? (
            <span className="text-muted-foreground text-xs">{ta(`looks.${look}.name`)}</span>
          ) : null}
        </>
      }
    >
      <DropdownMenuLabel className="text-muted-foreground text-xs">{ta("theme")}</DropdownMenuLabel>
      <DropdownMenuRadioGroup
        className="grid grid-cols-3 gap-1"
        value={mounted ? current : undefined}
        onValueChange={(next) => {
          if (next === "light" || next === "dark" || next === "system") setTheme(next);
        }}
      >
        {(["light", "dark", "system"] as const).map((option) => {
          const Icon = THEME_ICON[option];
          return (
            <DropdownMenuRadioItem
              key={option}
              value={option}
              onSelect={(event) => event.preventDefault()}
              className="data-[state=checked]:bg-control-active flex-col justify-center gap-1 rounded-lg px-0.5 text-xs [&>span[aria-hidden]]:hidden"
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden />
              {t(THEME_LABEL[option])}
            </DropdownMenuRadioItem>
          );
        })}
      </DropdownMenuRadioGroup>
      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-muted-foreground text-xs">
        {ta("palette")}
      </DropdownMenuLabel>
      <DropdownMenuRadioGroup
        className="grid grid-cols-2 gap-1"
        value={mounted ? palette : undefined}
        onValueChange={(next) => {
          if (isPalette(next)) setPalette(next);
        }}
      >
        {PALETTES.map((option) => (
          <DropdownMenuRadioItem
            key={option}
            value={option}
            onSelect={(event) => event.preventDefault()}
            className="data-[state=checked]:bg-accent min-h-11 justify-start gap-2.5 rounded-lg px-1.5 py-2 text-xs wrap-anywhere [&>span:first-child]:hidden"
          >
            <PaletteSwatch palette={option} checked={mounted && palette === option} />
            {ta(`palettes.${option}`)}
          </DropdownMenuRadioItem>
        ))}
      </DropdownMenuRadioGroup>
      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-muted-foreground text-xs">
        {ta("chatFont")}
      </DropdownMenuLabel>
      <DropdownMenuRadioGroup
        aria-label={ta("chatFont")}
        className="grid grid-cols-3 gap-1"
        value={mounted ? chatFont : undefined}
        onValueChange={(next) => {
          if (isChatFont(next)) setChatFont(next);
        }}
      >
        {CHAT_FONTS.map((font) => (
          <DropdownMenuRadioItem
            key={font}
            value={font}
            onSelect={(event) => event.preventDefault()}
            style={{ fontFamily: CHAT_FONT_FAMILY[font] }}
            className="data-[state=checked]:bg-control-active justify-center rounded-lg px-1 text-sm max-md:min-h-11 [&>span[aria-hidden]]:hidden"
          >
            {ta(`chatFonts.${font}`)}
          </DropdownMenuRadioItem>
        ))}
      </DropdownMenuRadioGroup>
      <DropdownMenuSeparator />
      <DropdownMenuLabel className="text-muted-foreground text-xs">{ta("look")}</DropdownMenuLabel>
      <DropdownMenuRadioGroup
        className="max-md:grid max-md:grid-cols-2"
        value={mounted ? look : undefined}
        onValueChange={(next) => {
          if (isLook(next)) setLook(next);
        }}
      >
        {LOOKS.map((option) => (
          <DropdownMenuRadioItem
            key={option}
            value={option}
            className="max-md:data-[state=checked]:bg-control-active gap-3 py-2 max-md:justify-center max-md:px-1 max-md:text-xs max-md:[&>span[aria-hidden]]:hidden"
          >
            <LookPreview
              look={option}
              dark={resolved === "dark"}
              className="h-8 w-12 shrink-0 max-md:hidden"
            />
            {ta(`looks.${option}.name`)}
          </DropdownMenuRadioItem>
        ))}
      </DropdownMenuRadioGroup>
    </PreferenceSection>
  );
}

/**
 * Which language the console is in.
 *
 * Each row is a flag, the language's own name, and a tick on the one in use -
 * and nothing else. The previous list put a monospace locale code (`en`, `pl`)
 * on every row *except* the active one, where the tick went: two different
 * kinds of information in one column, so the eye read the codes as the thing
 * being chosen and the tick as an exception to it.
 *
 * The name is the language's own - Polski, Deutsch - because somebody looking
 * for their language is looking for the word they call it by, not for its
 * English name.
 */
function LanguageMenu(props: SectionProps) {
  const t = useTranslations("common");
  const locale = useLocale() as Locale;
  const choose = useChooseLocale();

  return (
    <PreferenceSection
      {...props}
      width="w-44"
      trigger={
        <>
          {" "}
          <Globe className="h-4 w-4 shrink-0" aria-hidden />
          <span className="flex-1">{t("language")}</span>
          <span className="text-muted-foreground text-xs">{getLocaleLabel(locale)}</span>
        </>
      }
    >
      <DropdownMenuRadioGroup
        className="max-md:grid max-md:grid-cols-2"
        value={locale}
        // Kept on the account, and switched through `locale-navigation` -
        // never `next/navigation`: the locale lives in a cookie as well as in
        // the path, and a switch that only rewrites the URL survives exactly
        // one navigation.
        onValueChange={(next) => choose(next as Locale)}
      >
        {locales.map((option) => (
          <DropdownMenuRadioItem
            key={option}
            value={option}
            className="max-md:data-[state=checked]:bg-control-active gap-2.5 max-md:gap-1.5 max-md:px-1.5 max-md:text-xs max-md:[&>span.absolute]:hidden"
          >
            <span aria-hidden className="text-base leading-none">
              {getLocaleFlag(option)}
            </span>
            {getLocaleLabel(option)}
          </DropdownMenuRadioItem>
        ))}
      </DropdownMenuRadioGroup>
    </PreferenceSection>
  );
}
