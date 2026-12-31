/** `next/link` for a console with no Next.js server behind it. */
import { createContext, use, useState, type ComponentProps, type MouseEvent } from "react";

import { navigate, useRouter } from "./navigation";

interface UrlObject {
  pathname?: string | null;
  query?: Record<string, string | number | boolean | null | undefined>;
  hash?: string | null;
}

interface LinkProps extends Omit<ComponentProps<"a">, "href"> {
  href: string | UrlObject;
  replace?: boolean;
  scroll?: boolean;
  /** Accepted for Next's sake: a local screen is loaded on the first touch. */
  prefetch?: boolean | "auto" | null;
}

const PendingContext = createContext(false);
export const useLinkStatus = () => ({ pending: use(PendingContext) });

function format(href: string | UrlObject): string {
  if (typeof href === "string") return href;
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(href.query ?? {}))
    if (value !== null && value !== undefined) query.set(name, String(value));
  const search = query.size > 0 ? `?${query}` : "";
  const hash = href.hash ? `#${href.hash.replace(/^#/, "")}` : "";
  return `${href.pathname ?? ""}${search}${hash}`;
}

function opensElsewhere(event: MouseEvent<HTMLAnchorElement>): boolean {
  const { target } = event.currentTarget;
  return (
    event.button !== 0 ||
    event.metaKey ||
    event.ctrlKey ||
    event.shiftKey ||
    event.altKey ||
    (target !== "" && target !== "_self") ||
    event.currentTarget.hasAttribute("download")
  );
}

export default function Link({
  href,
  replace,
  scroll,
  prefetch: _prefetch,
  onClick,
  onPointerDown,
  children,
  ...props
}: LinkProps) {
  const router = useRouter();
  const [pending, setPending] = useState(false);
  const address = format(href);
  return (
    <a
      {...props}
      href={address}
      onPointerDown={(event) => {
        onPointerDown?.(event);
        router.prefetch(address);
      }}
      onClick={(event) => {
        onClick?.(event);
        if (event.defaultPrevented || opensElsewhere(event)) return;
        if (event.currentTarget.origin !== window.location.origin) return;
        event.preventDefault();
        setPending(true);
        void navigate(event.currentTarget.href, replace ? "replace" : "push", { scroll }).finally(
          () => setPending(false),
        );
      }}
    >
      <PendingContext value={pending}>{children}</PendingContext>
    </a>
  );
}
