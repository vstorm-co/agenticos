/** What the server sends every visitor: its addresses and its name. */
import type { BrandingResponse } from "@/lib/branding";
import { speaksTo, type ConsoleStart } from "@/lib/console-contract";

const CONSOLE = "/api/public/console";
const BRANDING = "/api/branding";
const keyOf = (path: string) => `agenticos:start:${path}`;

export interface ServerSettings {
  /** Null for a server these screens cannot talk to. */
  console: ConsoleStart | null;
  branding: BrandingResponse;
  /** The app wrote this page with settings the server no longer has. */
  changed: boolean;
}

const settingsOf = (server: unknown, branding: unknown, changed: boolean): ServerSettings => ({
  console: speaksTo(server) ? server : null,
  branding: branding as BrandingResponse,
  changed,
});

/** The settings of the last start, when these screens can be drawn with them. */
export function keptSettings(): ServerSettings | null {
  const [server, branding] = [CONSOLE, BRANDING].map((path) =>
    window.localStorage.getItem(keyOf(path)),
  );
  if (!server || !branding) return null;
  const kept = settingsOf(JSON.parse(server), JSON.parse(branding), false);
  return kept.console && kept;
}

async function read(path: string): Promise<{ body: unknown; changed: boolean }> {
  const response = await fetch(path, { cache: "no-store" });
  // A server from before this console has no such route.
  if (response.status === 404) return { body: null, changed: false };
  if (!response.ok) throw new Error(`${path} answered ${response.status}`);
  const text = await response.text();
  window.localStorage.setItem(keyOf(path), text);
  return { body: JSON.parse(text), changed: response.headers.has("x-agenticos-changed") };
}

export async function askSettings(): Promise<ServerSettings> {
  const [server, branding] = await Promise.all([read(CONSOLE), read(BRANDING)]);
  return settingsOf(server.body, branding.body, server.changed || branding.changed);
}
