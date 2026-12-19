import type { NextRequest } from "next/server";

import { startDropboxAuthorize } from "@/lib/dropbox-authorize";

export const POST = (request: NextRequest) => startDropboxAuthorize(request, "reauthorize");
