import { NextResponse } from "next/server";

import { CONSOLE_CONTRACT, type ConsoleStart } from "@/lib/console-contract";
import { readPublicConfig } from "@/lib/public-config";

/**
 * What a console packaged in an app asks before it draws a screen: whether this
 * server speaks to it, and the settings `RootLayout` writes into every page.
 * Public for that reason: every visitor is sent the same settings already.
 */
export function GET() {
  const start: ConsoleStart = {
    contract: CONSOLE_CONTRACT,
    config: readPublicConfig(process.env),
  };
  return NextResponse.json(start, { headers: { "Cache-Control": "no-store" } });
}
