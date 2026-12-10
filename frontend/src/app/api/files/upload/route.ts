import { NextRequest, NextResponse } from "next/server";
import { bffRefusal } from "@/lib/server-api";
import { ACCESS_TOKEN_COOKIE } from "@/lib/session-cookie";

const BACKEND_URL = process.env.BACKEND_URL || "http://localhost:8000";
const ORG_HEADER = "X-Organization-Id";

export async function POST(request: NextRequest) {
  try {
    const accessToken = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
    if (!accessToken) {
      return bffRefusal("NOT_AUTHENTICATED", 401);
    }

    const formData = await request.formData();

    // The query names the agent the file is for, which decides how it is read. The
    // organization header names the organization that agent and reader are found in;
    // a member of several organizations without it is refused rather than guessed (#3989).
    const organizationId = request.headers.get(ORG_HEADER);
    const response = await fetch(`${BACKEND_URL}/api/v1/files/upload${request.nextUrl.search}`, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${accessToken}`,
        ...(organizationId ? { [ORG_HEADER]: organizationId } : {}),
      },
      body: formData,
    });

    if (!response.ok) {
      const error: unknown = await response.json().catch(() => null);
      if (error === null) return bffRefusal("UPLOAD_FAILED", response.status);
      return NextResponse.json(error, { status: response.status });
    }

    const data = await response.json();
    return NextResponse.json(data, { status: 201 });
  } catch {
    return bffRefusal("INTERNAL_SERVER_ERROR", 500);
  }
}
