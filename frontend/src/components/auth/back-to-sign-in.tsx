import Link from "next/link";

/**
 * The way back from recovery and confirmation pages: one quiet line centred
 * under the form, like the sign-in page's own "no account" line.
 */
export function BackToSignIn({ href, label }: { href: string; label: string }) {
  return (
    <p className="text-center text-xs">
      <Link
        href={href}
        className="text-muted-foreground hover:text-foreground font-medium underline-offset-4 hover:underline"
      >
        {label}
      </Link>
    </p>
  );
}
