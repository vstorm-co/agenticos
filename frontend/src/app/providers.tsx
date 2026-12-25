"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { ConsoleToaster } from "@/components/ui/console-toaster";
import { MotionProvider, ThemeProvider } from "@/components/theme";
import { TooltipProvider } from "@/components/ui";
import { releaseUnobservedQueries } from "@/lib/query-release";

interface ProvidersProps {
  children: ReactNode;
  toastCloseLabel: string;
}

export function Providers({ children, toastCloseLabel }: ProvidersProps) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            // Data is considered fresh for 5 min → no refetch on remount/navigation.
            staleTime: 5 * 60 * 1000,
            // Keep cached data 10 min after last use for quick back-navigation,
            // then release it so a long session's cache cannot grow without bound.
            gcTime: 10 * 60 * 1000,
            // Don't hammer the API when the tab regains focus.
            refetchOnWindowFocus: false,
            refetchOnReconnect: "always",
            retry: 1,
          },
          mutations: {
            retry: 0,
          },
        },
      }),
  );

  // When the window is hidden - the person switched away, or the desktop app lost
  // focus - release the cached data no view is showing. A view returned to
  // fetches it again under its own staleTime.
  useEffect(() => {
    const release = () => {
      if (document.visibilityState === "hidden") releaseUnobservedQueries(queryClient);
    };
    document.addEventListener("visibilitychange", release);
    return () => document.removeEventListener("visibilitychange", release);
  }, [queryClient]);

  return (
    <QueryClientProvider client={queryClient}>
      <ThemeProvider>
        <MotionProvider>
          <TooltipProvider>{children}</TooltipProvider>
          <ConsoleToaster closeLabel={toastCloseLabel} />
        </MotionProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}
