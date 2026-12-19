import { createNavigation } from "next-intl/navigation";
import { useRouter as useNextRouter } from "next/navigation";
import { useMemo } from "react";

import {
  routing,
  localePrefixOf,
  LOCALE_COOKIE_NAME,
  LOCALE_COOKIE_MAX_AGE,
} from "@/lib/locale-routing";
import { signalNavigation } from "@/lib/navigation-progress";
import { isSafeReturnPath } from "@/lib/safe-return-path";

/**
 * Locale-aware navigation, built from the one routing config.
 *
 * `router.push(pathname, { locale })` does what `next/navigation`
 * alone cannot: it resolves the target locale's path and writes the preference
 * cookie the middleware reads. Pushing a hand-built path through the raw router
 * did only the first, so the choice survived exactly until a link dropped the
 * prefix (#285).
 *
 * `usePathname` is next-intl's, which answers without the locale prefix - which is
 * what `push` expects.
 */
const navigation = createNavigation(routing);
export const { getPathname, usePathname } = navigation;

export function useRouter(): ReturnType<typeof navigation.useRouter> {
  const router = navigation.useRouter();
  const nextRouter = useNextRouter();

  return useMemo(() => {
    function navigate(method: "push" | "replace", ...args: Parameters<typeof router.push>): void {
      const [href, options] = args;
      const pathname = navigation.getPathname({
        href,
        locale:
          options?.locale ?? localePrefixOf(window.location.pathname) ?? routing.defaultLocale,
      });
      signalNavigation(pathname);

      if (
        options?.locale === routing.defaultLocale &&
        isSafeReturnPath(pathname, window.location.origin)
      ) {
        // next-intl forces a prefix for explicit locale changes. The redirect
        // from /en to the canonical unprefixed route loses fragments in RSC
        // navigation. Synchronize the preference before taking that route
        // directly, including when Next serves it from its client cache.
        const { locale, ...navigationOptions } = options;
        document.cookie = `${LOCALE_COOKIE_NAME}=${locale}; path=/; max-age=${LOCALE_COOKIE_MAX_AGE}; SameSite=Lax`;
        nextRouter[method](pathname, navigationOptions);
        return;
      }

      router[method](...args);
    }

    return {
      ...router,
      push: (...args: Parameters<typeof router.push>) => navigate("push", ...args),
      replace: (...args: Parameters<typeof router.replace>) => navigate("replace", ...args),
    };
  }, [router, nextRouter]);
}
