import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CreateKBDialog } from "./create-kb-dialog";
import { apiClient } from "@/lib/api-client";
import { ApiError } from "@/lib/api-error";
import { DEFAULT_INGESTION_CONFIG } from "@/lib/ingestion-config";

vi.mock("@/lib/api-client", () => ({
  apiClient: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
}));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

const create = () => screen.getByRole("button", { name: "Create" });

/** Unfold the settings the parser cards leave folded: chunking, OCR and images. */
async function openIngestion() {
  await userEvent.click(screen.getByRole("button", { name: "Chunking and parsing details" }));
}

/** The body of the one `POST /kb` the dialog made. */
function posted(): Record<string, unknown> {
  const call = vi.mocked(apiClient.post).mock.calls.at(-1);
  expect(call?.[0]).toBe("/kb");
  return call?.[1] as Record<string, unknown>;
}

describe("CreateKBDialog", () => {
  beforeEach(async () => {
    vi.clearAllMocks();
    // Every list this dialog reads is empty, except the one that is not a list:
    // `/rag/embedding-models` answers `{providers}`,
    // and the two selects are built from it rather than tolerating whatever
    // arrives - the provider decides which models and which keys are on offer.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/rag/embedding-models")
        return {
          providers: [
            {
              provider: "openrouter",
              name: "OpenRouter",
              keyless: false,
              any_model: false,
              models: [{ model: "text-embedding-3-large", dim: 3072 }],
            },
          ],
        };
      // Nor is `/me/permissions`, which the two key forms read: a list shape
      // there is a `TypeError` in `usePermissions`, not "no permissions".
      if (path === "/me/permissions")
        return { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] };
      return { items: [], total: 0 };
    });
    vi.mocked(apiClient.post).mockResolvedValue({ id: "kb-1", name: "Handbook" });
    render(<CreateKBDialog open onOpenChange={vi.fn()} />, { wrapper });
    // A new base starts with pictures and scans read by a model, which waits for
    // a model to be chosen; these tests are about the rest, so both go off.
    await userEvent.click(screen.getByRole("switch", { name: "Describe images" }));
    await userEvent.click(screen.getByRole("switch", { name: "Read scanned pages (OCR)" }));
  });

  it("freezes the draft while creation is pending and restores editing after refusal", async () => {
    let reject!: (error: Error) => void;
    const pending = new Promise<never>((_resolve, fail) => {
      reject = fail;
    });
    vi.mocked(apiClient.post).mockReturnValueOnce(pending);
    const name = screen.getByLabelText("Name");
    await userEvent.type(name, "Handbook draft");
    await userEvent.click(create());
    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(name).toBeDisabled();
    expect(screen.getByLabelText("Embedding provider")).toBeDisabled();
    await act(async () => reject(new Error("Refused")));
    await waitFor(() => expect(name).toBeEnabled());
    expect(name).toHaveValue("Handbook draft");
  });

  it("sends no ingestion configuration for a collection nobody configured", async () => {
    // The one that matters. The API fills a *missing* object from the
    // deployment's own settings, which an operator may have set to something
    // other than the platform's - so posting the form's starting values would
    // quietly overrule them for every collection anyone ever made here.
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(posted()).not.toHaveProperty("ingestion_config");
  });

  it("sends nothing even after the settings were opened and looked at", async () => {
    // Opening a disclosure is not a decision. This is the difference between
    // "shows the defaults" and "chose the defaults".
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await openIngestion();
    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(posted()).not.toHaveProperty("ingestion_config");
  });

  it("asks for the parser as three choices, and sends the one picked", async () => {
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    expect(screen.getByRole("radio", { name: /PyMuPDF/ })).toHaveAttribute("aria-checked", "true");

    await userEvent.click(screen.getByRole("radio", { name: /LiteParse/ }));
    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(posted().ingestion_config).toMatchObject({ pdf_parser: "liteparse" });
  });

  it("offers Docling as a fourth choice and opens the details for its connection", async () => {
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");

    await userEvent.click(screen.getByRole("radio", { name: /Docling/ }));

    expect(screen.getByRole("button", { name: "Chunking and parsing details" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
    expect(screen.getByLabelText("Parser server")).toBeVisible();
    // No connection is chosen yet, and the server refuses without one.
    expect(create()).toBeDisabled();
  });

  it("enables Create once a Docling connection is chosen", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/me/permissions")
        return { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] };
      if (path === "/service-connections")
        return {
          items: [
            {
              id: "d-1",
              organization_id: "org-1",
              kind: "document_parser",
              provider: "docling",
              name: "Docling box",
              base_url: "http://docling:5001",
              is_active: true,
              secret_id: null,
              requires_key: false,
              price_per_million_tokens: null,
              created_at: "",
              updated_at: null,
            },
          ],
          total: 1,
        };
      return { items: [], total: 0 };
    });
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(screen.getByRole("radio", { name: /Docling/ }));
    expect(create()).toBeDisabled();

    await userEvent.click(screen.getByLabelText("Parser server"));
    await userEvent.click(await screen.findByRole("option", { name: /Docling box/ }));

    expect(create()).toBeEnabled();
  });

  it("holds Create while a refused language is typed and not yet added", async () => {
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(screen.getByRole("radio", { name: /Docling/ }));
    // The connection is irrelevant to this rule; the draft alone must block.
    await userEvent.type(screen.getByLabelText("OCR languages"), "deu");

    expect(create()).toBeDisabled();
  });

  it("unfolds the details itself when the parser picked needs something there", async () => {
    // LlamaParse needs a key, and a required field behind a closed fold is a
    // Create button that stays grey for no reason anybody can see.
    expect(screen.queryByLabelText("LlamaParse key")).toBeNull();

    await userEvent.click(screen.getByRole("radio", { name: /LlamaParse/ }));

    expect(screen.getByRole("button", { name: "Chunking and parsing details" })).toHaveAttribute(
      "aria-expanded",
      "true",
    );
  });

  it.each([/LlamaParse/, /Docling/])(
    "lets the details be folded away again under %s",
    async (parser) => {
      await userEvent.click(screen.getByRole("radio", { name: parser }));
      const fold = screen.getByRole("button", { name: "Chunking and parsing details" });
      expect(fold).toHaveAttribute("aria-expanded", "true");

      await userEvent.click(fold);

      expect(fold).toHaveAttribute("aria-expanded", "false");
    },
  );

  it("keeps the description folded under More options, and sends it", async () => {
    expect(screen.queryByLabelText("Description (optional)")).toBeNull();

    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await userEvent.click(screen.getByRole("button", { name: "More options" }));
    await userEvent.type(screen.getByLabelText("Description (optional)"), "The staff handbook");
    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(posted().description).toBe("The staff handbook");
  });

  it("sends the whole configuration once one field is moved off it", async () => {
    // Update and create both replace it wholesale - there is no partial merge -
    // so a chosen chunk size has to arrive with the nine other fields it was
    // chosen alongside.
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await openIngestion();
    await userEvent.clear(screen.getByLabelText("Chunk size"));
    await userEvent.type(screen.getByLabelText("Chunk size"), "1024");
    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(posted().ingestion_config).toEqual({
      ...DEFAULT_INGESTION_CONFIG,
      chunk_size: 1024,
    });
  });

  it("refuses to send an overlap that does not fit inside a chunk", async () => {
    // The server refuses this with a 422 attributed to the object rather than to
    // a field. Answering it here puts it under the input that caused it, and
    // saves a round trip that would discard nothing but is still a round trip.
    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await openIngestion();
    // Both typed, rather than one against whatever the default chunk happens to
    // be: the pair is what is illegal, and a test that reads the default moves
    // the day the default does.
    await userEvent.clear(screen.getByLabelText("Chunk size"));
    await userEvent.type(screen.getByLabelText("Chunk size"), "512");
    await userEvent.clear(screen.getByLabelText("Overlap"));
    await userEvent.type(screen.getByLabelText("Overlap"), "600");

    expect(create()).toBeDisabled();
    expect(screen.getByLabelText("Overlap")).toHaveAccessibleDescription(/smaller than/);
    expect(apiClient.post).not.toHaveBeenCalled();
  });

  it("puts a refused chunk size under the chunk size", async () => {
    // The server names `ingestion_config.chunk_size`; the input is called
    // `chunk_size`. Anything less specific than this ends up as a toast that
    // leaves nothing behind on the form still holding the value.
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(422, "chunk size", {
        error: {
          code: "VALIDATION_ERROR",
          message: "ingestion_config.chunk_size: Input should be less than or equal to 8192",
          details: {
            fields: [
              {
                field: "ingestion_config.chunk_size",
                message: "Input should be less than or equal to 8192",
              },
            ],
          },
        },
      }),
    );

    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await openIngestion();
    await userEvent.clear(screen.getByLabelText("Chunk size"));
    await userEvent.type(screen.getByLabelText("Chunk size"), "1024");
    await userEvent.click(create());

    await waitFor(() =>
      expect(screen.getByLabelText("Chunk size")).toHaveAccessibleDescription(
        "Input should be less than or equal to 8192",
      ),
    );
  });

  it("keeps the name and its own settings when the server refuses", async () => {
    // A dialog that clears itself on a refusal makes the refusal cost the whole
    // form, which is how people learn not to open the settings at all.
    vi.mocked(apiClient.post).mockRejectedValue(
      new ApiError(400, "Model profile 'openai default' has no credential configured", {
        error: {
          code: "BAD_REQUEST",
          message: "Model profile 'openai default' has no credential configured",
          details: { profile_id: "b37074c9" },
        },
      }),
    );

    await userEvent.type(screen.getByLabelText("Name"), "Handbook");
    await openIngestion();
    await userEvent.clear(screen.getByLabelText("Chunk size"));
    await userEvent.type(screen.getByLabelText("Chunk size"), "1024");
    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(screen.getByLabelText("Name")).toHaveValue("Handbook");
    expect(screen.getByLabelText("Chunk size")).toHaveValue(1024);
  });
});

describe("a deployment-wide collection", () => {
  function serve(isAppAdmin: boolean) {
    vi.clearAllMocks();
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/rag/embedding-models")
        return {
          providers: [
            {
              provider: "ollama",
              name: "Ollama",
              keyless: true,
              any_model: false,
              models: [{ model: "nomic-embed-text", dim: 768 }],
            },
          ],
        };
      if (path === "/me/permissions")
        return {
          organization_id: "org-1",
          role: "owner",
          is_app_admin: isAppAdmin,
          permissions: [],
        };
      return { items: [], total: 0 };
    });
    render(<CreateKBDialog open onOpenChange={vi.fn()} />, { wrapper });
  }

  it("is offered to a deployment admin, and replaces the audience choice", async () => {
    serve(true);
    await screen.findByLabelText("Name");
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/me/permissions"));
    await userEvent.click(screen.getByRole("button", { name: "More options" }));
    const choice = await screen.findByRole("switch", {
      name: /Every organization \(deployment-wide\)/,
    });
    expect(screen.getByRole("radio", { name: /Everyone/i })).toBeInTheDocument();

    await userEvent.click(choice);

    expect(choice).toBeChecked();
    expect(screen.queryByRole("radio", { name: /Everyone/i })).toBeNull();
  });

  it("creates an app-scoped collection with no audience, then starts the next one afresh", async () => {
    serve(true);
    vi.mocked(apiClient.post).mockResolvedValue({ id: "kb-9", name: "App docs" });
    await screen.findByLabelText("Name");
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/me/permissions"));
    await userEvent.click(screen.getByRole("button", { name: "More options" }));
    const choice = await screen.findByRole("switch", { name: /Every organization/ });
    await userEvent.click(choice);
    await userEvent.type(screen.getByLabelText("Name"), "App docs");
    await userEvent.click(screen.getByRole("switch", { name: "Describe images" }));
    await userEvent.click(screen.getByRole("switch", { name: "Read scanned pages (OCR)" }));

    await userEvent.click(create());

    await waitFor(() => expect(apiClient.post).toHaveBeenCalled());
    expect(posted()).toMatchObject({ scope: "app", group_ids: [], user_ids: [] });
    // The next collection is not deployment-wide just because the last one was.
    await waitFor(() => expect(choice).not.toBeChecked());
  });

  it("is not offered to anyone else", async () => {
    serve(false);
    await screen.findByLabelText("Name");
    await waitFor(() => expect(apiClient.get).toHaveBeenCalledWith("/me/permissions"));

    await userEvent.click(screen.getByRole("button", { name: "More options" }));
    expect(screen.queryByRole("switch", { name: /Every organization/ })).toBeNull();
  });
});
