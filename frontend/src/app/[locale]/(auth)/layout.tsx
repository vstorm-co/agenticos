"use client";

import { BookOpen, Bot, MessagesSquare, ShieldCheck, Table2, Workflow } from "lucide-react";

import { BrandMark } from "@/components/branding/brand-mark";
import { useBranding } from "@/components/branding/branding-provider";
import { useOnScreenKeyboard } from "@/hooks/use-on-screen-keyboard";
import { useTranslations } from "next-intl";

/**
 * Sign in, sign up, and the password and magic-link pages around them.
 *
 * A narrow form column, vertically centred, and beside it on wide screens a
 * quiet panel showing what the product joins up. The static mark does not
 * suggest that authentication is already loading. The form remains the only
 * primary task: the panel is decoration and hidden from assistive technology.
 */
export default function AuthLayout({ children }: { children: React.ReactNode }) {
  const { appName } = useBranding();
  useOnScreenKeyboard();

  return (
    <div className="bg-card text-foreground grid h-[calc(var(--app-height,100dvh)-var(--shell-inset-top,0px))] lg:grid-cols-[minmax(26rem,1fr)_minmax(0,2fr)]">
      <main id="main" className="flex min-h-0 flex-col overflow-y-auto pb-[var(--safe-bottom)]">
        {/* The desktop app's title bar on every width. Below `lg` it also names
            the product; beside the panel the mark sits over the form instead. */}
        <header
          data-auth-titlebar
          data-tauri-drag-region="deep"
          className="flex h-14 shrink-0 items-center px-6 sm:px-10"
        >
          {/* Not a link: the root redirects straight back here, so a brand mark
              that navigates would be a no-op. */}
          <span className="inline-flex items-center gap-2 text-sm font-semibold tracking-tight lg:hidden">
            <BrandMark size={20} />
            {appName}
          </span>
        </header>
        <div className="flex flex-1 items-center justify-center px-6 pt-4 pb-14 sm:px-10">
          <div className="w-full max-w-[22.5rem]">
            <span
              role="img"
              aria-label={appName}
              className="border-border bg-card mb-6 hidden size-10 items-center justify-center rounded-xl border shadow-xs lg:flex"
            >
              <BrandMark size={22} />
            </span>
            {children}
          </div>
        </div>
      </main>

      <AuthPanel />
    </div>
  );
}

/** Where an agent's work reaches: the nodes drawn around the mark. */
const NODES = [
  { Icon: Bot, x: 50, y: 16 },
  { Icon: BookOpen, x: 79, y: 33 },
  { Icon: Workflow, x: 79, y: 67 },
  { Icon: Table2, x: 50, y: 84 },
  { Icon: MessagesSquare, x: 21, y: 67 },
  { Icon: ShieldCheck, x: 21, y: 33 },
] as const;

/**
 * The panel beside the form: one mark joined to what an agent works with -
 * agents, knowledge, workflows, tables, channels and governance - over a soft
 * wash of the brand colour. Drawn from the theme's own tokens so it follows
 * light and dark, and an operator's brand hue, without a picture to swap.
 */
function AuthPanel() {
  const t = useTranslations("pages.auth");
  return (
    <aside aria-hidden className="hidden p-3 lg:block">
      <div className="bg-muted/60 relative flex h-full flex-col items-center justify-center overflow-hidden rounded-3xl">
        <div className="bg-brand/10 absolute -top-24 -left-24 size-[28rem] rounded-full blur-3xl" />
        <div className="bg-brand/[0.07] absolute -right-32 -bottom-32 size-[32rem] rounded-full blur-3xl" />
        <div className="bg-dots absolute inset-0" />

        <div className="relative aspect-square w-[min(26rem,70%)]">
          <svg
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="text-foreground/15 absolute inset-0 size-full"
          >
            {NODES.map(({ x, y }) => (
              <line
                key={`${x}:${y}`}
                x1="50"
                y1="50"
                x2={x}
                y2={y}
                stroke="currentColor"
                strokeWidth="0.35"
                strokeDasharray="1 1.4"
                vectorEffect="non-scaling-stroke"
              />
            ))}
          </svg>
          <span className="bg-brand/10 absolute top-1/2 left-1/2 flex size-28 -translate-1/2 items-center justify-center rounded-[2rem]">
            <span className="border-border bg-card shadow-card flex size-20 items-center justify-center rounded-3xl border">
              <BrandMark size={40} />
            </span>
          </span>
          {NODES.map(({ Icon, x, y }) => (
            <span
              key={`${x}:${y}`}
              style={{ left: `${x}%`, top: `${y}%` }}
              className="border-border bg-card text-foreground/70 shadow-card absolute flex size-11 -translate-1/2 items-center justify-center rounded-xl border"
            >
              <Icon className="size-[18px]" />
            </span>
          ))}
        </div>

        <p className="text-muted-foreground [&_b]:text-foreground relative mt-10 max-w-sm px-8 text-center text-sm leading-relaxed [&_b]:font-medium">
          {t.rich("tagline", { b: (chunks) => <b>{chunks}</b> })}
        </p>
      </div>
    </aside>
  );
}
