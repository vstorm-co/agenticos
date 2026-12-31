import type { ReactNode } from "react";
import Link from "next/link";
import { Inbox, type LucideIcon } from "lucide-react";

import { EmptyIllustration } from "@/components/illustrations/empty-illustration";
import { Button } from "@/components/ui";
import { cn } from "@/lib/utils";

interface EmptyStateProps {
  icon?: LucideIcon;
  /** Drawn instead of the icon, for the one page with a picture of its own. */
  illustration?: ReactNode;
  title: string;
  description?: string;
  cta?: { label: string; href?: string; onClick?: () => void };
  secondaryCta?: { label: string; href?: string; onClick?: () => void };
  className?: string;
  /** When true, fills its parent (use inside a flex/grid cell). Default: content-sized padding. */
  fill?: boolean;
}

/**
 * A boxed empty state for a page or panel without a card of its own. An empty
 * *list* - nothing yet, nothing matches, could not load - is `ListCardEmpty`
 * inside the list's `ListCard`, never this box inside a card.
 */
export function EmptyState({
  icon: Icon,
  illustration,
  title,
  description,
  cta,
  secondaryCta,
  className,
  fill,
}: EmptyStateProps) {
  return (
    <div
      className={cn(
        "border-border bg-card flex flex-col items-center justify-center rounded-xl border text-center",
        fill ? "h-full px-6 py-6" : "px-6 py-6 sm:px-6 sm:py-8",
        className,
      )}
    >
      {illustration ?? <EmptyIllustration icon={Icon ?? Inbox} className="mb-3" />}
      <h3 className="text-foreground max-w-full text-base font-semibold tracking-tight break-words">
        {title}
      </h3>
      {description && (
        <p className="text-muted-foreground mt-1.5 max-w-sm text-sm leading-relaxed text-pretty">
          {description}
        </p>
      )}
      {(cta || secondaryCta) && (
        <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
          {cta && <CtaButton variant="default" {...cta} />}
          {secondaryCta && <CtaButton variant="outline" {...secondaryCta} />}
        </div>
      )}
    </div>
  );
}

function CtaButton({
  label,
  href,
  onClick,
  variant,
}: {
  label: string;
  href?: string;
  onClick?: () => void;
  variant: "default" | "outline";
}) {
  if (href) {
    return (
      <Button asChild variant={variant} size="sm">
        <Link href={href}>{label}</Link>
      </Button>
    );
  }
  return (
    <Button type="button" variant={variant} size="sm" onClick={onClick}>
      {label}
    </Button>
  );
}
