"use client";

import { useEffect } from "react";
import { useLocale } from "next-intl";

import { usePathname, useRouter } from "@/lib/locale-navigation";
import { ACCOUNT_LOCALE_STORAGE_KEY, sharedAccountLocale } from "@/lib/account-locale";
import { useAuthStore } from "@/stores";

/**
 * Keeps the console in the language the account chose (#2301).
 *
 * A choice made on another device, or by an agent asked to switch, arrives as
 * `user.locale`; a page in any other language moves to it, through
 * `locale-navigation` so the cookie follows. An account that never chose has no
 * `locale`, and the cookie and the URL decide as they always did.
 */
export function AccountLocale() {
  const chosen = useAuthStore((state) => state.user?.locale ?? null);
  const locale = useLocale();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    const onStorage = (event: StorageEvent) => {
      if (event.key !== ACCOUNT_LOCALE_STORAGE_KEY || event.storageArea !== window.localStorage)
        return;
      const { user } = useAuthStore.getState();
      if (!user) return;
      const next = sharedAccountLocale(event.newValue, user.id);
      if (next && next !== user.locale) useAuthStore.setState({ user: { ...user, locale: next } });
    };
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, []);

  useEffect(() => {
    // Preserve query and fragment just as the explicit language picker does:
    // this account-follow effect can run during the same language change.
    // Read here rather than through `useSearchParams`, which would need a
    // Suspense boundary around the whole dashboard.
    if (chosen && chosen !== locale) {
      router.replace(`${pathname}${window.location.search}${window.location.hash}`, {
        locale: chosen,
      });
    }
  }, [chosen, locale, pathname, router]);

  return null;
}
