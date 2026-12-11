import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { createTranslator } from "next-intl";
import type { ReactNode } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "../../../messages/en.json";
import { IngestionSettings } from "./ingestion-settings";
import type { Translate } from "@/lib/agent-step-captions";
import { apiClient } from "@/lib/api-client";
import { ApiError, submitFailure } from "@/lib/api-error";
import { DEFAULT_INGESTION_CONFIG, INGESTION_FORM_FIELDS } from "@/lib/ingestion-config";
import { brandMarkIn } from "@/test-utils/brand-marks";
import type { IngestionConfig } from "@/types";

/** The real `errors` copy, for the one part of a refusal a form cannot show. */
const tErrors = createTranslator({
  locale: "en",
  messages: en,
  namespace: "errors",
}) as Translate;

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

/**
 * Render the form over a configuration, and hand back what it tried to change.
 *
 * Nothing here drives a select; they are exercised end to end. This used to say
 * jsdom cannot open a Radix one, which is not true - `vitest.setup.ts` shims the
 * pointer-capture methods Radix needs, and `ingestion-settings.integration.test.
 * tsx` next door opens the provider select. What is asserted here is everything
 * the form decides on its own: which controls exist for a given parser, how an
 * unset value reads, and what leaves through `onChange`.
 */
function show(value: Partial<IngestionConfig> = {}) {
  const onChange = vi.fn<(next: IngestionConfig) => void>();
  render(
    <IngestionSettings
      idPrefix="test"
      value={{ ...DEFAULT_INGESTION_CONFIG, ...value }}
      onChange={onChange}
    />,
    { wrapper },
  );
  return onChange;
}

/** As `show`, with the model's own settings unfolded, the way the Builder folds them. */
function showModelSettings(value: Partial<IngestionConfig> = {}) {
  const onChange = show(value);
  fireEvent.click(screen.getByRole("button", { name: "Model settings" }));
  return onChange;
}

describe("IngestionSettings", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    // Everything this form reads is a list, except the caller's own permissions
    // - which the model field asks for, because whether it may offer to create
    // a model profile is `connections:manage`. A list-shaped answer there is not
    // "no permissions", it is a `TypeError` in `usePermissions`.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path === "/me/permissions"
        ? { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] }
        : { items: [], total: 0 },
    );
  });

  it.each([
    ["liteparse", "ocr", "liteparse", "OCR server"],
    ["docling", "document_parser", "docling", "Parser server"],
  ] as const)(
    "offers only deployment-owned %s connections for app collections",
    async (pdf_parser, kind, provider, label) => {
      vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
        if (path === "/me/permissions")
          return { organization_id: "org-1", role: "admin", is_app_admin: true, permissions: [] };
        if (path === "/service-connections")
          return {
            items: [
              {
                id: "org",
                organization_id: "org-1",
                kind,
                provider,
                name: "Organization server",
                is_active: true,
              },
              {
                id: "app",
                organization_id: null,
                kind,
                provider,
                name: "Shared server",
                is_active: true,
              },
            ],
            total: 2,
          };
        return { items: [], total: 0 };
      });
      render(
        <IngestionSettings
          deploymentOnly
          idPrefix="app"
          value={{ ...DEFAULT_INGESTION_CONFIG, pdf_parser, ocr: true }}
          onChange={vi.fn()}
        />,
        { wrapper },
      );
      await userEvent.click(screen.getByLabelText(label));
      expect(await screen.findByRole("option", { name: /Shared server/ })).toBeVisible();
      expect(screen.queryByRole("option", { name: /Organization server/ })).toBeNull();
    },
  );

  it("shows the PyMuPDF output format only for PyMuPDF", () => {
    show({ pdf_parser: "pymupdf" });
    expect(screen.getByLabelText("Output format")).toBeInTheDocument();
    cleanup();
    show({ pdf_parser: "liteparse" });
    expect(screen.queryByLabelText("Output format")).toBeNull();
    cleanup();
    show({ pdf_parser: "llamaparse" });
    expect(screen.queryByLabelText("Output format")).toBeNull();
  });

  it.each([
    ["pymupdf", true],
    ["liteparse", true],
    ["docling", true],
    ["llamaparse", false],
  ] as const)("shows the minimum picture size under %s: %s", (pdf_parser, shown) => {
    showModelSettings({ pdf_parser, describe_images: true });
    if (shown) {
      expect(screen.getByLabelText("Minimum picture size")).toBeInTheDocument();
      expect(screen.getAllByRole("img", { name: /A4/ })).toHaveLength(2);
    } else {
      expect(screen.queryByLabelText("Minimum picture size")).toBeNull();
    }
  });

  it.each([
    ["pymupdf", "pymupdf_remove_headers_footers"],
    ["liteparse", "liteparse_remove_headers_footers"],
  ] as const)("switches header and footer removal for %s on its own field", (pdf_parser, field) => {
    const onChange = show({ pdf_parser });
    fireEvent.click(screen.getByLabelText("Remove headers and footers"));
    expect(onChange.mock.lastCall?.[0][field]).toBe(false);
  });

  it.each(["docling", "llamaparse"] as const)(
    "offers no header and footer removal to %s",
    (pdf_parser) => {
      show({ pdf_parser });
      expect(screen.queryByLabelText("Remove headers and footers")).toBeNull();
    },
  );

  it("sends a typed maximum picture size through onChange", () => {
    const onChange = showModelSettings({ pdf_parser: "pymupdf", describe_images: true });
    fireEvent.change(screen.getByLabelText("Maximum picture size"), { target: { value: "100" } });
    expect(onChange.mock.lastCall?.[0].image_description.max_image_area_percent).toBe(100);
  });

  it("hides the minimum picture size while images are not described", () => {
    show({ pdf_parser: "pymupdf", describe_images: false });
    expect(screen.queryByLabelText("Minimum picture size")).toBeNull();
  });

  it("sends a typed minimum picture size through onChange", () => {
    const onChange = showModelSettings({ pdf_parser: "pymupdf", describe_images: true });
    const input = screen.getByLabelText("Minimum picture size");
    fireEvent.change(input, { target: { value: "2" } });
    expect(onChange.mock.lastCall?.[0].image_description.min_image_area_percent).toBe(2);
  });

  it("names every control it renders", () => {
    // Every label carries an `htmlFor`, which is what makes each of these
    // resolve. A form of unlabelled boxes is unusable with a screen reader and
    // untestable without test ids.
    show();

    expect(screen.getByLabelText("PDF parser")).toBeInTheDocument();
    expect(screen.getByLabelText("Read scanned pages (OCR)")).toBeInTheDocument();
    expect(screen.getByLabelText("Chunk size")).toBeInTheDocument();
    expect(screen.getByLabelText("Overlap")).toBeInTheDocument();
    expect(screen.getByLabelText("Strategy")).toBeInTheDocument();
    expect(screen.getByLabelText("Describe images")).toBeInTheDocument();
  });

  it.each([
    ["pymupdf", "PyMuPDF hands such a page to the image model."],
    ["liteparse", "LiteParse reads it with its own OCR."],
    ["llamaparse", "LlamaParse reads scanned pages itself, whatever this is set to."],
    ["docling", "Docling reads it with its own OCR"],
  ] as const)("says what the OCR switch does under %s alone", (parser, says) => {
    show({ pdf_parser: parser });

    expect(screen.getByText(says, { exact: false })).toBeInTheDocument();
    for (const other of [
      "PyMuPDF hands",
      "LiteParse reads it",
      "LlamaParse reads",
      "Docling reads",
    ]) {
      if (!says.startsWith(other)) expect(screen.queryByText(new RegExp(other))).toBeNull();
    }
  });

  it("shows the OCR switch off and locked where the parser ignores it", () => {
    show({ pdf_parser: "llamaparse", ocr: true });

    const ocr = screen.getByLabelText("Read scanned pages (OCR)");
    expect(ocr).not.toBeChecked();
    expect(ocr).toBeDisabled();
  });

  it("hides the settings a parser ignores", () => {
    // LlamaParse's ladder means nothing to PyMuPDF and LiteParse's OCR language
    // means nothing to either of the others. A control that changes nothing is
    // worse than an absent one.
    show();

    expect(screen.queryByLabelText("LlamaParse tier")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("OCR language")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Parse timeout (seconds)")).not.toBeInTheDocument();
  });

  it("offers a tier to the parser that has one", () => {
    show({ pdf_parser: "llamaparse" });

    expect(screen.getByLabelText("LlamaParse tier")).toBeInTheDocument();
  });

  it("tells two LlamaParse keys apart by their masked tails", async () => {
    // Both are called after the service they are for, because that is what the
    // inline form suggests - so with only a name in the row, "whose account is
    // billed" was a choice between two identical options.
    // Per path rather than for every one of them: the key form beside this
    // picker reads `/me/permissions`, and a list shape there is a `TypeError`
    // in `usePermissions` rather than "no permissions".
    vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
      path === "/me/permissions"
        ? { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] }
        : {
            items: [
              {
                id: "s-1",
                name: "LlamaParse",
                hint: "3123",
                purpose: "llamaparse",
                kind: "api_key",
              },
              {
                id: "s-2",
                name: "LlamaParse",
                hint: "9999",
                purpose: "llamaparse",
                kind: "api_key",
              },
            ],
            total: 2,
          },
    );
    show({ pdf_parser: "llamaparse" });

    await userEvent.click(screen.getByLabelText("LlamaParse key"));

    expect(await screen.findByRole("option", { name: /····3123/ })).toBeInTheDocument();
    expect(screen.getByRole("option", { name: /····9999/ })).toBeInTheDocument();
  });

  it("offers no deployment key: the LlamaParse key reads as empty until one is chosen", async () => {
    // There is no deployment-wide LlamaParse key any more, so there is nothing
    // for "none chosen" to stand in for; the server refuses a LlamaParse
    // collection without one, on this field.
    show({ pdf_parser: "llamaparse" });

    const key = screen.getByLabelText("LlamaParse key");
    expect(key).toHaveTextContent("Choose a key");
    await userEvent.click(key);
    expect(screen.queryByRole("option", { name: /Deployment key/ })).toBeNull();
  });

  it("offers LiteParse the OCR servers registered for it, behind the built-in Tesseract", async () => {
    // Only the `ocr` rows: an embedding server is somewhere to embed, not
    // somewhere to send a page. A deployment-wide row is marked as such.
    vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
      if (path === "/me/permissions")
        return { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] };
      if (path === "/service-connections")
        return {
          items: [
            {
              id: "ls-1",
              organization_id: "org-1",
              kind: "embedding",
              provider: "ollama",
              name: "GPU box",
              base_url: "http://ollama:11434/v1",
              is_active: true,
              created_at: "",
              updated_at: null,
            },
            {
              id: "ls-2",
              organization_id: null,
              kind: "ocr",
              provider: "liteparse",
              name: "OCR box",
              base_url: "http://ocr:8000",
              is_active: true,
              created_at: "",
              updated_at: null,
            },
          ],
          total: 2,
        };
      return { items: [], total: 0 };
    });
    const onChange = show({ pdf_parser: "liteparse", ocr: true });

    const server = await screen.findByLabelText("OCR server");
    expect(server).toHaveTextContent("Built-in Tesseract");
    await userEvent.click(server);
    expect(await screen.findByRole("option", { name: /OCR box \(deployment\)/ })).toBeVisible();
    expect(screen.queryByRole("option", { name: /GPU box/ })).toBeNull();
    await userEvent.click(screen.getByRole("option", { name: /OCR box/ }));

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({ pdf_parser: "liteparse", ocr_endpoint_id: "ls-2" }),
    );
  });

  it("offers no OCR server to a parser that sends pages nowhere", () => {
    show();

    expect(screen.queryByLabelText("OCR server")).toBeNull();
  });

  it("offers OCR language and a timeout to the parser that reads them", () => {
    show({ pdf_parser: "liteparse", ocr: true });

    expect(screen.getByLabelText("OCR language")).toBeInTheDocument();
    expect(screen.getByLabelText("Parse timeout (seconds)")).toBeInTheDocument();
  });

  it("keeps the OCR settings out of the way while scanned pages are not read", () => {
    show({ pdf_parser: "liteparse", ocr: false });

    expect(screen.queryByLabelText("OCR server")).toBeNull();
    expect(screen.queryByLabelText("OCR language")).toBeNull();
    expect(screen.queryByLabelText("OCR resolution (DPI)")).toBeNull();
    // What LiteParse does with any document stays: its output and its limits.
    expect(screen.getByLabelText("Parse timeout (seconds)")).toBeInTheDocument();
  });

  it("keeps the image settings out of the way until they are asked for", () => {
    show();

    expect(screen.queryByLabelText("Prompt")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Temperature")).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Reasoning")).not.toBeInTheDocument();
  });

  it("asks for the model when PyMuPDF reads scans, pictures or not", () => {
    // PyMuPDF has no OCR of its own: a scanned page goes to the image model, so
    // switching OCR on is choosing a model as much as describing pictures is.
    show({ pdf_parser: "pymupdf", ocr: true, describe_images: false });

    expect(screen.getByRole("group", { name: "Model" })).toBeInTheDocument();
    expect(screen.getByRole("switch", { name: "Describe images" })).not.toBeChecked();
  });

  it("asks for no model when OCR is the parser's own", () => {
    show({ pdf_parser: "liteparse", ocr: true, describe_images: false });

    expect(screen.queryByRole("group", { name: "Model" })).toBeNull();
  });

  it("leaves the model to the dialog that shows it apart", () => {
    const onChange = vi.fn<(next: IngestionConfig) => void>();
    render(
      <IngestionSettings
        idPrefix="test"
        value={{ ...DEFAULT_INGESTION_CONFIG, describe_images: true }}
        onChange={onChange}
        withoutModelReading
      />,
      { wrapper },
    );

    expect(screen.queryByRole("group", { name: "Read by a model" })).toBeNull();
    expect(screen.queryByLabelText("Describe images")).toBeNull();
  });

  it("shows the image settings once they are switched on", () => {
    showModelSettings({ describe_images: true });

    expect(screen.getByLabelText("Prompt")).toBeInTheDocument();
    expect(screen.getByLabelText("Temperature")).toBeInTheDocument();
    expect(screen.getByLabelText("Reasoning")).toBeInTheDocument();
  });

  it("shows an untouched temperature as unset rather than as a number", () => {
    // The reason this form exists in this shape: a slider resting at 1.00 and a
    // slider somebody moved to 1.00 mean different things on the wire, and only
    // the readout can tell them apart.
    showModelSettings({ describe_images: true });

    expect(screen.getByText("Provider default")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Use provider default" })).not.toBeInTheDocument();
  });

  it("offers the way back to unset once, and only once, a temperature is set", () => {
    showModelSettings({
      describe_images: true,
      image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, temperature: 0.4 },
    });

    expect(screen.getByRole("button", { name: "Use provider default" })).toBeInTheDocument();
    expect(screen.getByText("0.40")).toBeInTheDocument();
  });

  it("puts a temperature back to null rather than to zero", async () => {
    // `undefined` would drop the key from an object the API requires whole, and
    // `0` is a value reasoning models reject. Neither is what the button means.
    const onChange = showModelSettings({
      describe_images: true,
      image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, temperature: 0.4 },
    });

    await userEvent.click(screen.getByRole("button", { name: "Use provider default" }));

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        image_description: expect.objectContaining({ temperature: null }),
      }),
    );
  });

  it("puts an edited prompt back to the standard one", async () => {
    // The reset doubles as the marker that the prompt was edited at all: the
    // alternative to a button is retyping four sentences nobody has kept.
    const onChange = showModelSettings({
      describe_images: true,
      image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, prompt: "Read tables." },
    });

    await userEvent.click(screen.getByRole("button", { name: "Use the standard prompt" }));

    expect(onChange).toHaveBeenCalledWith(
      expect.objectContaining({
        image_description: expect.objectContaining({
          prompt: DEFAULT_INGESTION_CONFIG.image_description.prompt,
        }),
      }),
    );
  });

  it("offers no way back from a prompt nobody changed", () => {
    show({ describe_images: true });

    expect(
      screen.queryByRole("button", { name: "Use the standard prompt" }),
    ).not.toBeInTheDocument();
  });

  it("reports an emptied chunk size as nothing typed, not as zero", async () => {
    const onChange = show();

    await userEvent.clear(screen.getByLabelText("Chunk size"));

    const [next] = onChange.mock.calls.at(-1) ?? [];
    expect(next?.chunk_size).toBeNaN();
  });

  it("says what the server refused, on the control it refused it about", async () => {
    render(
      <IngestionSettings
        idPrefix="test"
        value={DEFAULT_INGESTION_CONFIG}
        onChange={vi.fn()}
        errors={{ chunk_overlap: "Must be smaller than the chunk size of 512." }}
      />,
      { wrapper },
    );

    const overlap = screen.getByLabelText("Overlap");
    expect(overlap).toHaveAttribute("aria-invalid", "true");
    expect(overlap).toHaveAccessibleDescription("Must be smaller than the chunk size of 512.");
  });

  it("shows a refusal about the object as a whole without blaming a field", () => {
    // The overlap rule arrives from the server attributed to `ingestion_config`,
    // because it is about two fields at once. Pinning it to either would mark
    // the one nobody edited as wrong.
    render(
      <IngestionSettings
        idPrefix="test"
        value={DEFAULT_INGESTION_CONFIG}
        onChange={vi.fn()}
        errors={{ ingestion_config: "chunk_overlap (600) must be smaller than chunk_size (512)" }}
      />,
      { wrapper },
    );

    expect(
      screen.getByText("chunk_overlap (600) must be smaller than chunk_size (512)"),
    ).toBeInTheDocument();
    expect(screen.getByLabelText("Overlap")).not.toHaveAttribute("aria-invalid", "true");
  });

  /**
   * From the body the server sends to the control it marks, with nothing made up
   * in between - the two tests above start from `errors` already sorted.
   *
   * Both bodies are copied from the backend tests that pin them
   * (`tests/test_ingestion_config.py`), and until #882 both carried their fields
   * under `details.errors` in Pydantic's own format instead. `fieldProblems`
   * reads `details.fields` and nothing else, so what reached this form was `{}`:
   * the sentence went to a toast and no control was ever marked.
   */
  describe("a refused upload override, from the wire", () => {
    const refusal = (message: string, fields: { field: string; message: string }[]) =>
      new ApiError(400, "…", {
        error: { code: "BAD_REQUEST", message, details: { fields } },
      });

    const shown = (error: ApiError) =>
      submitFailure(error, { fields: [...INGESTION_FORM_FIELDS] }, tErrors);

    it("marks the setting the server named", () => {
      const failure = shown(
        refusal("The 'ingestion' field is not a valid ingestion override", [
          { field: "chunk_size", message: "Input should be greater than or equal to 64" },
        ]),
      );
      render(
        <IngestionSettings
          idPrefix="test"
          value={DEFAULT_INGESTION_CONFIG}
          onChange={vi.fn()}
          errors={failure.fields}
        />,
        { wrapper },
      );

      const size = screen.getByLabelText("Chunk size");
      expect(size).toHaveAttribute("aria-invalid", "true");
      expect(size).toHaveAccessibleDescription("Input should be greater than or equal to 64");
      // Nothing is left over to announce separately: a field-shaped failure
      // shown on the field must not also arrive as a toast saying it broke.
      expect(failure.toast).toBeNull();
    });

    it("shows the pair rule on the settings block it is about", () => {
      const message = "Value error, chunk_overlap (4096) must be smaller than chunk_size (512)";
      const failure = shown(
        refusal("The 'ingestion' field is not a valid override for this collection", [
          { field: "ingestion_config", message },
        ]),
      );
      render(
        <IngestionSettings
          idPrefix="test"
          value={DEFAULT_INGESTION_CONFIG}
          onChange={vi.fn()}
          errors={failure.fields}
        />,
        { wrapper },
      );

      expect(screen.getByText(message)).toBeInTheDocument();
      expect(failure.toast).toBeNull();
    });
  });
});

describe("the PDF parser choices", () => {
  it("draws something beside every one of them, and the brand for the one that has one", async () => {
    // Lines of text where every other picker in the product draws a mark.
    // Only LlamaParse is a product: the others take a lucide icon rather than
    // one row getting special treatment and two getting blanks (#940).
    show();

    await userEvent.click(screen.getByLabelText("PDF parser"));

    const options = await screen.findAllByRole("option");
    expect(options).toHaveLength(6);
    for (const option of options) {
      expect(option.querySelector("svg")).not.toBeNull();
    }
    const llamaparse = options.find((option) => option.textContent?.includes("LlamaParse"));
    expect(brandMarkIn(llamaparse ?? null)).toBe("llamaparse");
  });

  describe("Docling", () => {
    const connections = [
      {
        id: "d-1",
        organization_id: "org-1",
        kind: "document_parser",
        provider: "docling",
        name: "Docling box",
        base_url: "http://docling:5001",
        is_active: true,
        created_at: "",
        updated_at: null,
      },
      {
        id: "d-2",
        organization_id: "org-1",
        kind: "document_parser",
        provider: "docling",
        name: "Paused box",
        base_url: "http://docling-2:5001",
        is_active: false,
        created_at: "",
        updated_at: null,
      },
      {
        id: "v-1",
        organization_id: "org-1",
        kind: "document_parser",
        provider: "openai_vision",
        name: "dots.ocr box",
        base_url: "http://vllm:8000/v1",
        is_active: true,
        created_at: "",
        updated_at: null,
      },
      {
        id: "o-1",
        organization_id: "org-1",
        kind: "ocr",
        provider: "liteparse",
        name: "OCR box",
        base_url: "http://ocr:8000",
        is_active: true,
        created_at: "",
        updated_at: null,
      },
    ];

    beforeEach(() => {
      vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
        if (path === "/me/permissions")
          return { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] };
        if (path === "/service-connections")
          return { items: connections, total: connections.length };
        return { items: [], total: 0 };
      });
    });

    it("offers Docling the document-parser connections only", async () => {
      const onChange = show({ pdf_parser: "docling" });

      const server = await screen.findByLabelText("Parser server");
      await userEvent.click(server);
      expect(await screen.findByRole("option", { name: /Docling box/ })).toBeVisible();
      expect(screen.queryByRole("option", { name: /OCR box/ })).toBeNull();
      expect(screen.queryByRole("option", { name: /Paused box/ })).toBeNull();
      await userEvent.click(screen.getByRole("option", { name: /Docling box/ }));

      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({ pdf_parser: "docling", parser_connection_id: "d-1" }),
      );
    });

    it("opens the server form for the parser chosen now, not the one before it", async () => {
      vi.mocked(apiClient.get).mockImplementation(async (path: string) => {
        if (path === "/me/permissions")
          return {
            organization_id: "org-1",
            role: "member",
            is_app_admin: false,
            permissions: [{ permission: "connections:manage", scope: "all" }],
          };
        return { items: [], total: 0 };
      });
      const config = (pdf_parser: IngestionConfig["pdf_parser"]) => (
        <IngestionSettings
          idPrefix="test"
          value={{ ...DEFAULT_INGESTION_CONFIG, pdf_parser }}
          onChange={vi.fn()}
        />
      );
      const { rerender } = render(config("docling"), { wrapper });
      await screen.findByRole("button", { name: "Add server" });

      rerender(config("openai_vision"));
      await userEvent.click(screen.getByRole("button", { name: "Add server" }));

      const style = await screen.findByRole("combobox", { name: "API style" });
      expect(style).toHaveTextContent("Vision model (OpenAI-compatible)");
    });

    it("leaves the collection's vision prompt out of an upload's override", () => {
      const settings = (connectionLocked: boolean) => (
        <IngestionSettings
          idPrefix="test"
          value={{ ...DEFAULT_INGESTION_CONFIG, pdf_parser: "openai_vision" }}
          onChange={vi.fn()}
          connectionLocked={connectionLocked}
        />
      );
      const { rerender } = render(settings(false), { wrapper });
      expect(screen.getAllByText("Page prompt").length).toBeGreaterThan(0);

      rerender(settings(true));
      expect(screen.queryByText("Page prompt")).toBeNull();
    });

    it("refuses a three-letter language", async () => {
      const onChange = show({ pdf_parser: "docling" });

      await userEvent.type(screen.getByLabelText("OCR languages"), "deu{Enter}");

      expect(screen.getByText(/two letters/i)).toBeVisible();
      expect(onChange).not.toHaveBeenCalled();

      await userEvent.clear(screen.getByLabelText("OCR languages"));
      await userEvent.type(screen.getByLabelText("OCR languages"), "de{Enter}");
      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({ docling_ocr_languages: ["de"] }),
      );
    });

    it("says how many languages may be chosen, never a raw key", async () => {
      show({ pdf_parser: "docling" });

      const help = screen
        .getByText("OCR languages")
        .parentElement?.querySelector("button[aria-label]");
      await userEvent.click(help as Element);

      expect(await screen.findByText(/up to 8/i)).toBeVisible();
      expect(screen.queryByText(/doclingLanguagesHint/)).toBeNull();
    });

    it("reports a pending invalid language draft to the form", async () => {
      const onDraftInvalid = vi.fn<(invalid: boolean) => void>();
      render(
        <IngestionSettings
          idPrefix="test"
          value={{ ...DEFAULT_INGESTION_CONFIG, pdf_parser: "docling" }}
          onChange={vi.fn()}
          onDraftInvalid={onDraftInvalid}
        />,
        { wrapper },
      );

      await userEvent.type(screen.getByLabelText("OCR languages"), "deu");
      expect(onDraftInvalid).toHaveBeenLastCalledWith(true);
      await userEvent.clear(screen.getByLabelText("OCR languages"));
      expect(onDraftInvalid).toHaveBeenLastCalledWith(false);
    });

    it("shows the collection's connection read-only when it is locked", async () => {
      render(
        <IngestionSettings
          idPrefix="test"
          value={{
            ...DEFAULT_INGESTION_CONFIG,
            pdf_parser: "docling",
            parser_connection_id: "d-1",
          }}
          onChange={vi.fn()}
          connectionLocked
        />,
        { wrapper },
      );

      expect(await screen.findByText("Docling box")).toBeVisible();
      expect(screen.queryByLabelText("Parser server")).toBeNull();
      expect(screen.queryByRole("button", { name: "Add server" })).toBeNull();
    });

    it("removes a language already chosen", async () => {
      const onChange = show({ pdf_parser: "docling", docling_ocr_languages: ["de", "en"] });

      await userEvent.click(screen.getByRole("button", { name: "Remove de" }));

      expect(onChange).toHaveBeenCalledWith(
        expect.objectContaining({ docling_ocr_languages: ["en"] }),
      );
    });

    it("shows the pages, timeout and OCR settings Docling shares with LiteParse", () => {
      show({ pdf_parser: "docling", ocr: true });

      expect(screen.getByLabelText("Maximum pages")).toBeInTheDocument();
      expect(screen.getByLabelText("Parse timeout (seconds)")).toBeInTheDocument();
      expect(screen.getByLabelText("Table mode")).toBeInTheDocument();
      expect(screen.getByLabelText("OCR preset")).toBeInTheDocument();
      // LiteParse's own render settings do not apply.
      expect(screen.queryByLabelText("OCR resolution (DPI)")).toBeNull();
      expect(screen.queryByLabelText("OCR language")).toBeNull();
    });

    it("hides Docling options under PyMuPDF", () => {
      show();

      expect(screen.queryByLabelText("Parser server")).toBeNull();
      expect(screen.queryByLabelText("OCR languages")).toBeNull();
      expect(screen.queryByLabelText("OCR preset")).toBeNull();
      expect(screen.queryByLabelText("Table mode")).toBeNull();
    });

    it("offers each connected parser only the servers of its own style", async () => {
      show({ pdf_parser: "openai_vision" });

      await userEvent.click(await screen.findByLabelText("Parser server"));
      expect(await screen.findByRole("option", { name: /dots\.ocr box/ })).toBeVisible();
      expect(screen.queryByRole("option", { name: /Docling box/ })).toBeNull();
    });

    it("asks a vision model for its prompt, resolution and limits, and no OCR", () => {
      show({ pdf_parser: "openai_vision", ocr: true });

      expect(screen.getByLabelText("Page prompt")).toBeInTheDocument();
      expect(screen.getByLabelText("Page resolution (DPI)")).toBeInTheDocument();
      expect(screen.getByLabelText("Maximum pages")).toBeInTheDocument();
      expect(screen.getByLabelText("Parse timeout (seconds)")).toBeInTheDocument();
      // The model reads every page as a picture: the switch is shown off and locked.
      expect(screen.getByLabelText("Read scanned pages (OCR)")).toBeDisabled();
      expect(screen.queryByLabelText("OCR preset")).toBeNull();
    });

    it("stores an emptied page prompt as the built-in one", async () => {
      const onChange = show({ pdf_parser: "openai_vision", vision_prompt: "x" });

      await userEvent.clear(screen.getByLabelText("Page prompt"));

      expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ vision_prompt: null }));
    });

    it("asks a Markdown server for its OCR language only while OCR is on", () => {
      show({ pdf_parser: "markdown_http", ocr: true });

      expect(screen.getByLabelText("OCR language")).toBeInTheDocument();
      expect(screen.queryByLabelText("Page prompt")).toBeNull();
      expect(screen.queryByLabelText("Page resolution (DPI)")).toBeNull();
    });

    it("leaves the connected parsers out when the form says none may be chosen", async () => {
      vi.mocked(apiClient.get).mockImplementation(async (path: string) =>
        path === "/me/permissions"
          ? { organization_id: "org-1", role: "member", is_app_admin: false, permissions: [] }
          : { items: [], total: 0 },
      );
      render(
        <IngestionSettings
          idPrefix="test"
          value={DEFAULT_INGESTION_CONFIG}
          onChange={vi.fn()}
          connectedParsers={[]}
        />,
        { wrapper },
      );

      await userEvent.click(screen.getByLabelText("PDF parser"));
      expect(await screen.findByRole("option", { name: /LiteParse/ })).toBeVisible();
      expect(screen.queryByRole("option", { name: /Docling/ })).toBeNull();
      expect(screen.queryByRole("option", { name: /Vision model/ })).toBeNull();
      expect(screen.queryByRole("option", { name: /Markdown server/ })).toBeNull();
    });
  });
});
