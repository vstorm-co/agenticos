import type { ReactNode } from "react";
import { ArrowLeft, ChevronRight, X } from "lucide-react";
import { useTranslations } from "next-intl";

import { IconButton } from "@/components/ui";
import { cn } from "@/lib/utils";

/** What every panel beside a chat is built of, so one looks like the next. */

const BUTTON = "size-8 shrink-0 max-md:size-11";

/** Back on the left, what this is, what can be done with it, close on the right. */
export function ChatPanelHeader({
  title,
  subtitle,
  actions,
  onBack,
  inner = false,
  closeLabel,
  onClose,
}: {
  title?: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  onBack?: () => void;
  /** One thing opened from a list: its way back stays where the icons along the foot are. */
  inner?: boolean;
  closeLabel: string;
  onClose: () => void;
}) {
  const t = useTranslations("common");
  return (
    <header
      className={cn(
        "flex min-h-14 shrink-0 items-center gap-1 px-3 py-2",
        onBack ? !inner && "@min-[880px]/sources-layout:ps-4" : "ps-4",
      )}
    >
      {onBack && (
        <IconButton
          className={cn(BUTTON, !inner && "@min-[880px]/sources-layout:hidden")}
          aria-label={t("back")}
          title={t("back")}
          onClick={onBack}
        >
          <ArrowLeft />
        </IconButton>
      )}
      <div className="min-w-0 flex-1">
        {title &&
          (typeof title === "string" ? (
            <h2 className="truncate text-sm font-semibold">{title}</h2>
          ) : (
            title
          ))}
        {subtitle && <div className="text-muted-foreground truncate text-xs">{subtitle}</div>}
      </div>
      {actions}
      <IconButton className={BUTTON} aria-label={closeLabel} title={closeLabel} onClick={onClose}>
        <X />
      </IconButton>
    </header>
  );
}

/** One group of a panel: a quiet caption, with its controls at the far end. */
export function PanelSection({
  title,
  actions,
  children,
}: {
  title?: string;
  actions?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="space-y-2">
      {title && (
        <div className="flex min-h-8 items-center gap-1 px-1">
          <h3 className="text-muted-foreground min-w-0 flex-1 truncate text-xs font-medium">
            {title}
          </h3>
          {actions}
        </div>
      )}
      {children}
    </section>
  );
}

/** The soft card a group's rows lie on. */
export function PanelRows({ children }: { children: ReactNode }) {
  return <ul className="bg-muted/50 rounded-2xl p-1">{children}</ul>;
}

/** One thing to open: its mark, its name, and a line about it. */
export function PanelRow({
  mark,
  name,
  note,
  count,
  onOpen,
}: {
  mark: ReactNode;
  name: string;
  note?: ReactNode;
  /** How many it holds, where that is worth a glance. */
  count?: number;
  onOpen: (from: HTMLElement) => void;
}) {
  return (
    <li>
      <button
        type="button"
        title={name}
        onClick={(event) => onOpen(event.currentTarget)}
        className="hover:bg-foreground/5 focus-visible:ring-ring flex min-h-12 w-full items-center gap-3 rounded-xl px-3 py-2 text-start text-sm transition-colors outline-none focus-visible:ring-2"
      >
        <span className="text-muted-foreground grid size-5 shrink-0 place-items-center [&>svg]:size-[18px]">
          {mark}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate font-medium">{name}</span>
          {note && <span className="text-muted-foreground block truncate text-xs">{note}</span>}
        </span>
        {count !== undefined && (
          <span className="text-muted-foreground text-xs tabular-nums">{count}</span>
        )}
        <ChevronRight className="text-muted-foreground size-4 shrink-0" aria-hidden />
      </button>
    </li>
  );
}
