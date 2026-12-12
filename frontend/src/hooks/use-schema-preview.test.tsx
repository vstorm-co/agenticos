import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { useSchemaPreview } from "./use-schema-preview";
import { ApiError } from "@/lib/api-error";
import { previewSchema } from "@/lib/tables-api";

vi.mock("@/lib/tables-api", () => ({ previewSchema: vi.fn() }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("useSchemaPreview", () => {
  it("reads nothing while no column changes type", () => {
    const { result } = renderHook(() => useSchemaPreview("t1", null), { wrapper });
    expect(result.current.fetchStatus).toBe("idle");
    expect(previewSchema).not.toHaveBeenCalled();
  });

  it("previews the change it is given", async () => {
    vi.mocked(previewSchema).mockResolvedValue({ columns: [] });
    const change = { expected_version: 3, columns: [], time_zone: "UTC" };
    const { result } = renderHook(() => useSchemaPreview("t1", change), { wrapper });

    await waitFor(() => expect(result.current.data).toEqual({ columns: [] }));
    expect(previewSchema).toHaveBeenCalledWith("t1", change, expect.any(AbortSignal));
  });

  it("reads the preview again when a save found other values to empty", async () => {
    vi.mocked(previewSchema).mockClear().mockResolvedValue({ columns: [] });
    const change = { expected_version: 3, columns: [], time_zone: "UTC" };
    const { rerender } = renderHook(
      ({ saveError }: { saveError: unknown }) => useSchemaPreview("t1", change, saveError),
      { wrapper, initialProps: { saveError: null as unknown } },
    );
    await waitFor(() => expect(previewSchema).toHaveBeenCalledTimes(1));

    rerender({
      saveError: new ApiError(409, "Somebody else", {
        error: { code: "SCHEMA_VERSION_CONFLICT", message: "Somebody else" },
      }),
    });
    expect(previewSchema).toHaveBeenCalledTimes(1);
    rerender({
      saveError: new ApiError(409, "Changed", {
        error: { code: "TYPE_CHANGE_LOSSES_CHANGED", message: "Changed" },
      }),
    });

    await waitFor(() => expect(previewSchema).toHaveBeenCalledTimes(2));
  });
});
