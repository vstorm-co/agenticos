import { platformProxy } from "@/lib/platform-proxy";

// Org-scoped: the caller sets or clears their own status. It is read through
// `/api/presence`, like everybody else's, so no GET is mounted here.
export const { PUT, DELETE } = platformProxy();
