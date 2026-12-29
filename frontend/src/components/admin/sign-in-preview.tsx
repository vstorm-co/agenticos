"use client";

import { useTranslations } from "next-intl";

import { BrandMark } from "@/components/branding/brand-mark";
import { BUILT_IN_BRANDING } from "@/lib/branding";

/**
 * The sign-in page as the form beside it would leave it, before anything is saved.
 * A drawing, not a form: it takes no focus and nothing in it can be pressed.
 */
export function SignInPreview({
  name,
  tagline,
  footer,
  logo,
}: {
  name: string | null | undefined;
  tagline: string | null | undefined;
  footer: string | null | undefined;
  /** The stored logo's address, or null while the built-in mark is in use. */
  logo: string | null;
}) {
  const t = useTranslations("pages.admin");
  const auth = useTranslations("auth");
  const terms = useTranslations("legal.terms");
  const field =
    "border-input bg-background text-muted-foreground flex h-10 items-center rounded-lg border px-3 text-sm";
  return (
    <figure className="space-y-3 xl:sticky xl:top-4">
      <figcaption className="text-muted-foreground text-sm">{t("signInPreview")}</figcaption>
      <div
        aria-hidden
        data-slot="sign-in-preview"
        className="bg-background flex min-h-120 flex-col items-center justify-center rounded-2xl border px-8 py-10 text-center"
      >
        {logo ? (
          // Served through this app's proxy, like the mark on the real page.
          // eslint-disable-next-line @next/next/no-img-element
          <img src={logo} alt="" className="size-12 rounded-md object-contain" />
        ) : (
          <BrandMark size={48} />
        )}
        <p className="mt-4 text-xl font-semibold break-words">
          {name || BUILT_IN_BRANDING.appName}
        </p>
        <p className="text-muted-foreground mt-1.5 text-sm">
          {tagline || BUILT_IN_BRANDING.tagline}
        </p>
        <div className="mt-6 w-full max-w-72 space-y-3 text-start">
          <div className={field}>{auth("email")}</div>
          <div className={field}>{auth("password")}</div>
          <div className="bg-primary text-primary-foreground grid h-10 place-items-center rounded-lg text-sm font-medium">
            {auth("login")}
          </div>
        </div>
        <p className="text-muted-foreground mt-6 text-xs">
          {[terms("title"), auth("privacyPolicy")].join(" · ")}
        </p>
        {footer && <p className="text-muted-foreground mt-2 text-xs">{footer}</p>}
      </div>
    </figure>
  );
}
