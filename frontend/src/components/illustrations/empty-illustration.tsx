import { Files, Folders, Layers, PanelTop, type LucideIcon } from "lucide-react";

import { SectionGlyph } from "@/components/states/section-glyph";
import { cn } from "@/lib/utils";

/** One decorative language for page, gallery and table empty states. */
export function EmptyIllustration({ icon, className }: { icon: LucideIcon; className?: string }) {
  return (
    <div
      aria-hidden
      data-empty-art
      className={cn(
        "relative mx-auto flex h-24 w-64 max-w-full items-center justify-center",
        className,
      )}
    >
      {[Layers, Folders, icon, Files, PanelTop].map((glyph, index) => {
        const position = index - 2;
        return (
          <SectionGlyph
            key={position}
            icon={glyph}
            className={cn(
              "relative",
              Math.abs(position) === 2 && "scale-65 opacity-15",
              Math.abs(position) === 1 && "scale-85 opacity-40",
              position < 0 && "-rotate-12",
              position > 0 && "rotate-12",
              position === 0 && "text-foreground shadow-sm",
            )}
          />
        );
      })}
    </div>
  );
}
