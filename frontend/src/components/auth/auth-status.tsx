import { Spinner } from "@/components/ui/spinner";
import { CheckCircle2, CircleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { AuthHeading } from "@/components/auth/auth-heading";
import { ApiError } from "@/lib/api-client";

export type AuthStatusTone = "working" | "done" | "failed";

const ICON: Record<AuthStatusTone, ReactNode> = {
  working: <Spinner className="text-muted-foreground mx-auto size-8" aria-hidden />,
  done: <CheckCircle2 className="text-success mx-auto size-8" aria-hidden />,
  failed: <CircleAlert className="text-destructive-ink mx-auto size-8" aria-hidden />,
};

/**
 * Whether a failed link check carries the server's own reason. A 422 is the
 * token failing validation - a truncated or mangled link - and its message names
 * the validator, not anything the visitor can act on, so it reads as an invalid
 * link like a network failure does.
 */
export function linkRefusal(error: unknown): error is ApiError {
  return error instanceof ApiError && error.status !== 422;
}

/**
 * A page somebody lands on from an emailed link: what is happening to it, and
 * where to go next. One centred column, the sign-in pages' type, the actions
 * in a single row under the text.
 */
export function AuthStatus({
  tone,
  heading,
  children,
  actions,
}: {
  /** No tone for a question waiting on the visitor: nothing has happened yet. */
  tone?: AuthStatusTone;
  heading: ReactNode;
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <main
      id="main"
      className="bg-background min-h-app-view flex flex-col items-center justify-center px-6 py-10"
    >
      <div role="status" className="w-full max-w-sm space-y-6 text-center wrap-anywhere">
        {tone && ICON[tone]}
        <div className="space-y-2">
          <AuthHeading>{heading}</AuthHeading>
          {children && <p className="text-muted-foreground text-sm leading-5">{children}</p>}
        </div>
        {actions && <div className="flex flex-wrap justify-center gap-2">{actions}</div>}
      </div>
    </main>
  );
}
