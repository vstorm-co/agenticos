import Link from "next/link";

import { AvatarFace } from "@/components/ui/avatar-face";
import { Button } from "@/components/ui/button";
import { NotFoundBackButton } from "@/components/layout/not-found-back-button";
import { NotFoundTheme } from "@/components/layout/not-found-theme";
import { ROUTES } from "@/lib/constants";

/**
 * The 404 page.
 *
 * Its copy is English in the file, deliberately. This is the *root*
 * `not-found`, so it renders under `app/layout.tsx` and never under
 * `NextIntlClientProvider`, which lives one level down in
 * `[locale]/layout.tsx`. A translator here throws for want of that context,
 * and the 404 it was rendering answers 500 instead - as `global-error.tsx`,
 * outside the provider for the same reason, already knows.
 */
export default function NotFound() {
  return (
    <div className="bg-background flex min-h-screen flex-col items-center justify-center px-4 text-center">
      <NotFoundTheme />
      {/* The platform's blob, lost too: it looks round for the page with the
          reader, and hops when poked. */}
      <span className="mb-5 block size-16">
        <AvatarFace seed="not-found" background={false} alive />
      </span>
      <p className="text-muted-foreground font-mono text-xs tracking-wider">404</p>
      {/* i18n-exempt: rendered outside NextIntlClientProvider - see the docstring */}
      <h1 className="text-foreground mt-2 text-2xl font-medium tracking-tight">Page not found</h1>
      {/* i18n-exempt: rendered outside NextIntlClientProvider - see the docstring */}
      <p className="text-muted-foreground mt-2 text-sm">
        The page you&apos;re looking for doesn&apos;t exist or has been moved.
      </p>
      <div className="mt-6 flex flex-wrap items-center justify-center gap-2">
        <Button asChild>
          {/* i18n-exempt: rendered outside NextIntlClientProvider - see the docstring */}
          <Link href={ROUTES.DASHBOARD}>Dashboard</Link>
        </Button>
        <NotFoundBackButton />
      </div>
    </div>
  );
}
