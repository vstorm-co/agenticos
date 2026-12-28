import { Plug } from "lucide-react";
import {
  WorkflowIcon as Workflow,
  RoutineIcon as TimerReset,
} from "@/components/icons/product-icons";
import { describe, expect, it } from "vitest";

import {
  brandForUrl,
  consolePageIcon,
  hostOf,
  isAppLink,
  offsiteUrl,
  publishedAppPath,
} from "./link-brands";

const ORIGIN = "https://agents.example.com";

/** A console page an agent links to wears the sidebar's mark for it (#2301). */
describe("the console page behind a link", () => {
  it("draws the section's icon for a relative link, its query and anchor aside", () => {
    expect(consolePageIcon("/routines?highlight=routines-create", ORIGIN)).toBe(TimerReset);
    expect(consolePageIcon("/workflows", ORIGIN)).toBe(Workflow);
    expect(consolePageIcon("/mcp-servers?highlight=mcp-add", ORIGIN)).toBe(Plug);
  });

  it("draws nothing for another site, a protocol-relative address or a page outside every section", () => {
    expect(consolePageIcon("https://example.org/routines", ORIGIN)).toBeNull();
    expect(consolePageIcon("//evil.example/routines", ORIGIN)).toBeNull();
    expect(consolePageIcon("/settings/profile", ORIGIN)).toBeNull();
  });
});

/** Which service a link an agent wrote belongs to - the mark drawn beside it. */
describe("the service behind a link", () => {
  it("finds a page on the domain people link, not the MCP server's host", () => {
    expect(brandForUrl("https://www.notion.so/Roadmap-2b1f")).toBe("notion");
    expect(brandForUrl("https://acme.atlassian.net/browse/OPS-12")).toBe("atlassian");
    expect(brandForUrl("https://docs.google.com/document/d/1")).toBe("gdrive");
  });

  it("matches a whole domain, never a name that only ends the same way", () => {
    expect(brandForUrl("https://notgithub.com/x")).toBeNull();
    expect(brandForUrl("https://example.com/github.com")).toBeNull();
  });

  it("has nothing to say about an address that is not one", () => {
    expect(brandForUrl("not a url")).toBeNull();
    expect(hostOf("not a url")).toBeNull();
    expect(hostOf("https://www.ledgerly.app/pricing")).toBe("ledgerly.app");
  });
});

/** The console's own apps, which an agent links to after publishing one. */
describe("an app's link", () => {
  const origin = "http://localhost:3000";
  const id = "866b63c3-92b5-4ac7-82b9-8e97b6f09b9f";

  it("keeps the query and fragment of a loopback app published in this turn", () => {
    const path = `/apps/${id}?org=abc#review`;
    for (const host of [origin, "https://127.0.0.1", "http://[::1]:8000"]) {
      expect(publishedAppPath(host + path, [{ artifactId: id }])).toBe(path);
      expect(publishedAppPath(host + path, [])).toBe(host + path);
    }
  });

  it("leaves unrelated addresses and credentials untouched even with a matching app id", () => {
    for (const href of [
      "http://[bad",
      `https://user@localhost/apps/${id}`,
      `https://:pass@localhost/apps/${id}`,
      `http://localhost.example/apps/${id}`,
      `ftp://localhost/apps/${id}`,
      `${origin}/apps/${id}/other`,
    ]) {
      expect(publishedAppPath(href, [{ artifactId: id }])).toBe(href);
    }
  });

  it("is an app's page on this console, absolute or not, with its query", () => {
    expect(isAppLink(`${origin}/apps/${id}?org=abc`, origin)).toBe(true);
    expect(isAppLink(`/apps/${id}`, origin)).toBe(true);
  });

  it("is not the apps list, another site's apps, or nonsense", () => {
    expect(isAppLink(`${origin}/apps`, origin)).toBe(false);
    expect(isAppLink(`https://elsewhere.example/apps/${id}`, origin)).toBe(false);
    expect(isAppLink("http://[bad", origin)).toBe(false);
  });
});

/**
 * Where a link really goes. The `href` is model-written, so a link is off-site
 * by where the browser resolves it, not by how it starts (#2550).
 */
describe("an off-site link", () => {
  const origin = "https://console.example";

  it("is another site however the scheme is written, or left out", () => {
    expect(offsiteUrl("https://evil.example/login", origin)).toBe("https://evil.example/login");
    expect(offsiteUrl("//evil.example/login", origin)).toBe("https://evil.example/login");
    expect(offsiteUrl("/\\evil.example", origin)).toBe("https://evil.example/");
    expect(offsiteUrl("http:/evil.example", origin)).toBe("http://evil.example/");
    expect(offsiteUrl("HTTPS://Evil.example", origin)).toBe("https://evil.example/");
    // A scheme other than the console's own reads the rest as another host.
    expect(offsiteUrl("https:evil.example", "http://localhost:3000")).toBe("https://evil.example/");
  });

  it("is not a page of this console, relative or absolute", () => {
    expect(offsiteUrl("/routines?highlight=routines-create", origin)).toBeNull();
    expect(offsiteUrl("settings/profile", origin)).toBeNull();
    expect(offsiteUrl("#section", origin)).toBeNull();
    expect(offsiteUrl(`${origin}/agents`, origin)).toBeNull();
    // The console's own scheme makes the rest a path here.
    expect(offsiteUrl("https:evil.example", origin)).toBeNull();
  });

  it("is not an address that opens no web page, or none at all", () => {
    expect(offsiteUrl("mailto:team@example.com", origin)).toBeNull();
    expect(offsiteUrl("/\\[", origin)).toBeNull();
  });
});
