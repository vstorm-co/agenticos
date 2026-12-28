import type { ReactNode } from "react";

/** One quiet heading across sign-in and account recovery. */
export function AuthHeading({ children }: { children: ReactNode }) {
  return (
    <h1 className="text-foreground text-xl leading-7 font-medium tracking-tight text-balance max-md:text-2xl max-md:font-semibold">
      {children}
    </h1>
  );
}
