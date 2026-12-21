"use client";

import { useState } from "react";
import { Moon, Sun } from "lucide-react";
import { useTranslations } from "next-intl";

import { useResolvedTheme } from "@/hooks/use-resolved-theme";
import { IconButton } from "@/components/ui";
import type { ArtifactTheme } from "@/types/artifact";

/** Follow the console until the reader chooses a theme for this viewer. */
export function useArtifactTheme() {
  const consoleTheme = useResolvedTheme();
  const [override, setOverride] = useState<ArtifactTheme>();
  return [override ?? consoleTheme, setOverride] as const;
}

/** Only the embedded app's preference; no console CSS or document rewrite. */
export function ArtifactThemeToggle({
  theme,
  onChange,
  showLabel = false,
}: {
  theme: ArtifactTheme;
  showLabel?: boolean;
  onChange: (theme: ArtifactTheme) => void;
}) {
  const t = useTranslations("artifacts");
  const next = theme === "light" ? "dark" : "light";
  const label = t(next === "dark" ? "darkTheme" : "lightTheme");
  const Icon = next === "dark" ? Moon : Sun;
  return (
    <IconButton variant="ghost" aria-label={label} title={label} onClick={() => onChange(next)}>
      <Icon className="h-4 w-4" aria-hidden />
      {showLabel && <span className="md:hidden">{label}</span>}
    </IconButton>
  );
}
