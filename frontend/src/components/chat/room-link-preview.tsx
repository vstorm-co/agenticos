"use client";

import { Spinner } from "@/components/ui/spinner";
import { createContext, useContext, useState, type ReactNode } from "react";
import { ArrowUpRight, Globe, PanelTopOpen, X } from "lucide-react";
import { useTranslations } from "next-intl";
import { BrandIcon } from "@/components/icons/brand-icon";
import { brandForUrl } from "@/lib/link-brands";
import { previewRoomLink, type RoomLinkDetails } from "@/lib/rooms-api";
import { cn } from "@/lib/utils";
import { serverOrigin } from "@/lib/server-origin";

const Dismissals = createContext<{
  hidden: ReadonlySet<string>;
  toggle: (url: string) => void;
} | null>(null);

/** Closing a draft's card also hides it after send, just for this visit to the room. */
export function RoomPreviewPreferences({
  children,
  scope,
}: {
  children: ReactNode;
  scope: string;
}) {
  const [closed, setClosed] = useState<{ scope: string; urls: Set<string> }>({
    scope,
    urls: new Set(),
  });
  const hidden = closed.scope === scope ? closed.urls : new Set<string>();
  function toggle(url: string) {
    const urls = new Set(hidden);
    if (urls.has(url)) urls.delete(url);
    else urls.add(url);
    setClosed({ scope, urls });
  }
  return <Dismissals value={{ hidden, toggle }}>{children}</Dismissals>;
}

function addresses(text: string): URL[] {
  const links = new Map<string, URL>();
  for (const [match] of text.matchAll(/\bhttps?:\/\/[^\s<>"']+/giu)) {
    const value = match.replace(/[.,!?:;\])}]+$/u, "");
    if (value.length > 2048 || !URL.canParse(value)) continue;
    const url = new URL(value);
    if (url.username || url.password) continue;
    links.set(url.href, url);
    if (links.size === 3) break;
  }
  return [...links.values()];
}

export function RoomLinks({
  text,
  roomId,
  draft = false,
}: {
  text: string;
  roomId: string;
  draft?: boolean;
}) {
  return addresses(text).map((url) => (
    <LinkCard key={url.href} url={url} roomId={roomId} draft={draft} />
  ));
}

function LinkCard({ url, roomId, draft }: { url: URL; roomId: string; draft: boolean }) {
  const t = useTranslations("chat.input");
  const preferences = useContext(Dismissals);
  const [closed, setClosed] = useState(false);
  const [details, setDetails] = useState<RoomLinkDetails | null>(null);
  const [pending, setPending] = useState(false);
  const brand = brandForUrl(url.href);
  const toggle = () => (preferences ? preferences.toggle(url.href) : setClosed(!closed));
  const show = t("showLinkPreview");
  const hide = t("hideLinkPreview");
  if (preferences?.hidden.has(url.href) ?? closed)
    return (
      <button
        type="button"
        className="text-muted-foreground hover:text-foreground my-1 inline-flex max-w-full items-center gap-2 rounded-lg px-1.5 py-1 text-xs"
        onClick={toggle}
      >
        <PanelTopOpen className="size-3.5 shrink-0" aria-hidden />
        {show}
        <span className="truncate">{url.hostname}</span>
      </button>
    );
  const canLoad =
    url.protocol === "https:" &&
    !url.search &&
    !url.port &&
    typeof window !== "undefined" &&
    url.origin !== serverOrigin();
  const path = url.pathname.split("/").filter(Boolean).join(" / ");
  async function load() {
    setPending(true);
    try {
      setDetails(await previewRoomLink(roomId, url.origin + url.pathname));
    } catch {
      setDetails({ title: null, description: null });
    } finally {
      setPending(false);
    }
  }
  return (
    <div
      role="group"
      aria-label={t("linkPreview")}
      className={cn(
        "border-border bg-background/80 my-2 flex min-w-0 items-center gap-2 rounded-xl border p-2 text-sm",
        draft ? "mx-1" : "w-full max-w-md",
      )}
    >
      <span className="bg-muted grid size-9 shrink-0 place-items-center rounded-lg" aria-hidden>
        {brand ? (
          <BrandIcon name={brand} className="size-5" />
        ) : (
          <Globe className="text-muted-foreground size-4" />
        )}
      </span>
      <a
        href={url.href}
        target="_blank"
        rel="noopener noreferrer"
        className="min-w-0 flex-1 rounded-sm text-left"
      >
        <span className="flex items-center gap-1 font-medium">
          <bdi className="truncate">{url.host}</bdi>
          <ArrowUpRight className="text-muted-foreground size-3.5 shrink-0" aria-hidden />
        </span>
        {(details?.title || path) && (
          <bdi className="text-muted-foreground block truncate text-xs">
            {details?.title || path}
          </bdi>
        )}
        {details?.description && (
          <bdi className="text-muted-foreground mt-1 line-clamp-2 text-xs [overflow-wrap:anywhere]">
            {details.description}
          </bdi>
        )}
      </a>
      <div className="text-muted-foreground flex shrink-0">
        {canLoad && !details && (
          <button
            type="button"
            aria-label={show}
            title={show}
            disabled={pending}
            onClick={() => void load()}
            className="hover:bg-control hover:text-foreground grid size-8 place-items-center rounded-full"
          >
            {pending ? (
              <Spinner className="size-4" aria-hidden />
            ) : (
              <PanelTopOpen className="size-4" aria-hidden />
            )}
          </button>
        )}
        <button
          type="button"
          aria-label={hide}
          title={hide}
          onClick={toggle}
          className="hover:bg-control hover:text-foreground grid size-8 place-items-center rounded-full"
        >
          <X className="size-4" aria-hidden />
        </button>
      </div>
    </div>
  );
}
