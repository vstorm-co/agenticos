import type { PublicConfig } from "@/lib/public-config";

/**
 * What the console packaged in an app needs from a server, as one number.
 *
 * An app carries the screens of the release it was built from and talks to a
 * server of any other. Raise this when a change under `/api` or in a socket frame
 * would break screens already installed: a removed route, a renamed field. An app
 * that finds another number opens the server's own console instead of its screens.
 */
export const CONSOLE_CONTRACT = 1;

/** What a console with no server render asks for before its first screen. */
export interface ConsoleStart {
  contract: number;
  config: PublicConfig;
}

/** Whether this build's screens can talk to the server that sent `start`. */
export function speaksTo(start: unknown): start is ConsoleStart {
  return (
    typeof start === "object" &&
    start !== null &&
    "contract" in start &&
    start.contract === CONSOLE_CONTRACT &&
    "config" in start &&
    typeof start.config === "object" &&
    start.config !== null
  );
}
