import { platformProxy } from "@/lib/platform-proxy";

// An attachment's state, read again while a document parser reads it (#3986).
export const { GET } = platformProxy();
