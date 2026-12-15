import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { SyncSourcesSection } from "./sync-sources-section";

vi.mock("next-intl", async () => ({
  useTranslations: (await import("@/test-utils/intl")).keyTranslations(),
}));

vi.mock("@/hooks/use-housekeeping-findings", () => ({
  usePlannedPauses: () => () => undefined,
}));

describe("SyncSourcesSection", () => {
  it("scrolls below its heading, since the page around it is held to the window", () => {
    // The knowledge base page keeps its tabs in view and does not scroll itself;
    // a card that only clipped would hide the sources and runs past its foot.
    render(
      <SyncSourcesSection
        kbId="kb-1"
        syncSources={[]}
        connectors={[]}
        syncSourcesFailed={false}
        connectorsFailed={false}
        mayEdit={false}
        onConnect={vi.fn()}
        onEdit={vi.fn()}
        onTrigger={vi.fn()}
        onResume={vi.fn()}
        onDisconnect={vi.fn()}
        onRetry={vi.fn()}
      />,
    );

    const heading = screen.getByRole("heading", { name: "syncSources" });
    const body = screen.getByText("noConnectorsConfigured").closest(".overflow-y-auto");
    expect(body).not.toBeNull();
    expect(body).toHaveClass("min-h-0", "flex-1");
    expect(body!.contains(heading)).toBe(false);
  });
});
