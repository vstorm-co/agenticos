import { createTranslator } from "next-intl";
import { describe, expect, it } from "vitest";

import {
  chooseParser,
  DEFAULT_IMAGE_PROMPT,
  DEFAULT_INGESTION_CONFIG,
  hintOf,
  INGESTION_FORM_FIELDS,
  ingestionOverride,
  ingestionProblems,
  isConnectedParser,
  overrideSize,
  PDF_PARSERS,
  PYMUPDF_OUTPUT_FORMATS,
  readsWithModel,
  sameIngestion,
  settleHiddenFields,
  toNumber,
} from "./ingestion-config";
import type { Translate } from "@/lib/agent-step-captions";
import type { IngestionConfig } from "@/types";
import messages from "../../messages/en.json";

/**
 * The real `kb` messages, so a refusal is asserted as the sentence it renders as. Cast
 * because `createTranslator` types its key against the message tree while `Translate`
 * takes the string a module holds.
 */
const t = createTranslator({ locale: "en", messages, namespace: "kb" }) as Translate;

/** The defaults with something moved, without restating the other nine fields. */
function config(changes: Partial<IngestionConfig> = {}): IngestionConfig {
  return { ...DEFAULT_INGESTION_CONFIG, ...changes };
}

describe("ingestionProblems", () => {
  it("accepts the configuration nothing has been done to", () => {
    // The starting point of every form here. If this ever fails, every dialog
    // opens already refusing to submit.
    expect(ingestionProblems(DEFAULT_INGESTION_CONFIG, t)).toEqual({});
  });

  it("refuses an overlap that does not fit inside a chunk, under the overlap", () => {
    // The server's own cross-field rule. It reaches the browser attributed to
    // `ingestion_config` rather than to a field, so answering it locally is the
    // only way it lands on an input somebody can act on.
    const problems = ingestionProblems(config({ chunk_size: 256, chunk_overlap: 300 }), t);

    expect(problems.chunk_overlap).toContain("256");
    expect(problems.chunk_size).toBeUndefined();
  });

  it("refuses an overlap equal to the chunk, which is every chunk repeated whole", () => {
    // The boundary the server draws with `>=`, not `>`.
    expect(ingestionProblems(config({ chunk_size: 512, chunk_overlap: 512 }), t)).toHaveProperty(
      "chunk_overlap",
    );
  });

  it.each([
    ["chunk_size", config({ chunk_size: 63 })],
    ["chunk_size", config({ chunk_size: 8193 })],
    ["chunk_overlap", config({ chunk_overlap: 4097 })],
    ["parse_timeout_seconds", config({ parse_timeout_seconds: 0 })],
    ["parse_timeout_seconds", config({ parse_timeout_seconds: 3601 })],
    ["liteparse_dpi", config({ liteparse_dpi: 71 })],
    ["liteparse_dpi", config({ liteparse_dpi: 601 })],
    ["max_pages", config({ max_pages: 0 })],
    ["max_pages", config({ max_pages: 10001 })],
  ])("refuses a %s outside the bounds the API enforces", (field, value) => {
    expect(ingestionProblems(value, t)).toHaveProperty(field);
  });

  it.each(["en", "pl", "english", "eng+", "ENG", "eng pol", ""])(
    "refuses %p as an OCR language, because Tesseract wants three letters",
    (code) => {
      // The trap is that "pl" looks like the right answer - it is the code used
      // everywhere else in this product for a UI locale. Tesseract has no pack
      // under that name, so the parse would succeed and return nothing.
      expect(ingestionProblems(config({ ocr_language: code }), t)).toHaveProperty("ocr_language");
    },
  );

  it.each(["eng", "pol", "eng+pol", "deu+fra+spa"])("accepts %p", (code) => {
    expect(ingestionProblems(config({ ocr_language: code }), t)).not.toHaveProperty("ocr_language");
  });

  it("treats an emptied number box as unfinished rather than as zero", () => {
    // `Number("")` is 0, which for a chunk size is a plausible-looking value the
    // API refuses. The box says what it is: nothing typed yet.
    expect(ingestionProblems(config({ chunk_size: toNumber("") }), t)).toHaveProperty("chunk_size");
  });

  it("refuses an empty image prompt", () => {
    const problems = ingestionProblems(
      config({ image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, prompt: "" } }),
      t,
    );

    expect(problems).toHaveProperty("prompt");
  });

  it("says nothing about a model profile, which only the server can judge", () => {
    // Whether a profile resolves to a usable key is not knowable here, and a
    // guess would either block a working configuration or promise one that is
    // about to be refused.
    expect(ingestionProblems(config({ describe_images: true }), t)).toEqual({});
  });
});

describe("ingestionOverride", () => {
  it("says nothing when nothing was moved", () => {
    // An empty override still marks a document as overridden if it is sent, so
    // "I opened the dialog and closed it" must produce no departure at all.
    expect(ingestionOverride(DEFAULT_INGESTION_CONFIG, config())).toEqual({});
  });

  it("carries only the fields that differ", () => {
    const override = ingestionOverride(
      DEFAULT_INGESTION_CONFIG,
      config({ pdf_parser: "llamaparse", chunk_size: 1024 }),
    );

    expect(override).toEqual({ pdf_parser: "llamaparse", chunk_size: 1024 });
  });

  it("descends into the image settings rather than replacing them wholesale", () => {
    // Sending the whole object would carry the prompt and the model along with a
    // changed temperature, and each of those is recorded as a departure.
    const override = ingestionOverride(
      DEFAULT_INGESTION_CONFIG,
      config({
        image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, temperature: 0.2 },
      }),
    );

    expect(override).toEqual({ image_description: { temperature: 0.2 } });
  });

  it("carries a different describing model, which is the whole point of the override", () => {
    // An upload of scanned invoices may want a vision model the collection does
    // not use by default.
    const override = ingestionOverride(
      DEFAULT_INGESTION_CONFIG,
      config({
        image_description: {
          ...DEFAULT_INGESTION_CONFIG.image_description,
          model_profile_id: "p-vision",
        },
      }),
    );

    expect(override).toEqual({ image_description: { model_profile_id: "p-vision" } });
  });

  it("carries a temperature put back to unset, because null is a value here", () => {
    // The collection asks for 0.5; this upload asks for the parameter not to be
    // sent at all. Omitting the key would inherit 0.5 and mean the opposite.
    const base = config({
      image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, temperature: 0.5 },
    });

    expect(ingestionOverride(base, config())).toEqual({ image_description: { temperature: null } });
  });

  it("counts every departure, wherever it sits", () => {
    const override = ingestionOverride(
      DEFAULT_INGESTION_CONFIG,
      config({
        ocr: true,
        image_description: {
          ...DEFAULT_INGESTION_CONFIG.image_description,
          prompt: "Read the axis labels.",
          thinking: "high",
        },
      }),
    );

    expect(overrideSize(override)).toBe(3);
  });

  it("counts nothing for an empty one", () => {
    expect(overrideSize({})).toBe(0);
  });
});

describe("sameIngestion", () => {
  it("holds for a copy", () => {
    expect(sameIngestion(DEFAULT_INGESTION_CONFIG, config())).toBe(true);
  });

  it("notices a change buried in the image settings", () => {
    // The create dialog decides whether to send anything at all from this, so a
    // comparison that stopped at the top level would silently drop a chosen
    // prompt.
    const edited = config({
      image_description: {
        ...DEFAULT_INGESTION_CONFIG.image_description,
        prompt: `${DEFAULT_IMAGE_PROMPT} Name every axis.`,
      },
    });

    expect(sameIngestion(DEFAULT_INGESTION_CONFIG, edited)).toBe(false);
  });

  it("distinguishes an unset temperature from zero", () => {
    // The distinction the whole form is built around: one sends no parameter,
    // the other sends `0`, and reasoning models reject the second.
    const zero = config({
      image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, temperature: 0 },
    });

    expect(sameIngestion(DEFAULT_INGESTION_CONFIG, zero)).toBe(false);
  });
});

describe("settleHiddenFields", () => {
  const scanning = config({ pdf_parser: "liteparse", ocr: true });

  it("puts a refused OCR pair back to the defaults when OCR is turned off", () => {
    // The field showing the error goes away with OCR, so keeping the value would
    // disable submit with nothing on screen to fix (#1930).
    const settled = settleHiddenFields(
      { ...scanning, ocr: false, ocr_language: "pl", liteparse_dpi: 9000 },
      t,
    );

    expect(settled.ocr_language).toBe(DEFAULT_INGESTION_CONFIG.ocr_language);
    expect(settled.liteparse_dpi).toBe(DEFAULT_INGESTION_CONFIG.liteparse_dpi);
    expect(ingestionProblems(settled, t)).toEqual({});
  });

  it("keeps a valid hidden value, so switching back finds what was set", () => {
    const settled = settleHiddenFields({ ...scanning, ocr: false, ocr_language: "pol" }, t);

    expect(settled.ocr_language).toBe("pol");
  });

  it("leaves a refused value alone while its field is on screen", () => {
    // Somebody halfway through typing is shown the problem, not overruled.
    const settled = settleHiddenFields({ ...scanning, ocr_language: "pl" }, t);

    expect(settled.ocr_language).toBe("pl");
  });

  it("settles LiteParse's own limits when another parser is chosen", () => {
    const settled = settleHiddenFields(
      config({ pdf_parser: "pymupdf", max_pages: 0, parse_timeout_seconds: 0 }),
      t,
    );

    expect(settled.max_pages).toBe(DEFAULT_INGESTION_CONFIG.max_pages);
    expect(settled.parse_timeout_seconds).toBe(DEFAULT_INGESTION_CONFIG.parse_timeout_seconds);
  });

  it("puts a hidden picture-size pair back together when the minimum blocks the maximum", () => {
    // A collection saved before the maximum existed may keep a minimum of 95; the
    // maximum's default of 90 alone would still sit below it.
    const settled = settleHiddenFields(
      config({
        describe_images: false,
        image_description: {
          ...DEFAULT_INGESTION_CONFIG.image_description,
          min_image_area_percent: 95,
        },
      }),
      t,
    );

    expect(settled.image_description.min_image_area_percent).toBe(
      DEFAULT_INGESTION_CONFIG.image_description.min_image_area_percent,
    );
    expect(settled.image_description.max_image_area_percent).toBe(
      DEFAULT_INGESTION_CONFIG.image_description.max_image_area_percent,
    );
    expect(ingestionProblems(settled, t)).toEqual({});
  });

  it("settles an emptied image prompt once images are no longer described", () => {
    const settled = settleHiddenFields(
      config({
        describe_images: false,
        image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, prompt: "" },
      }),
      t,
    );

    expect(settled.image_description.prompt).toBe(DEFAULT_IMAGE_PROMPT);
  });

  it("keeps a refused image prompt in view while PyMuPDF's OCR still reads with it", () => {
    const settled = settleHiddenFields(
      config({
        pdf_parser: "pymupdf",
        ocr: true,
        describe_images: false,
        image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, prompt: "" },
      }),
      t,
    );

    expect(settled.image_description.prompt).toBe("");
  });

  it("returns the same object when nothing hidden is refused", () => {
    expect(settleHiddenFields(DEFAULT_INGESTION_CONFIG, t)).toBe(DEFAULT_INGESTION_CONFIG);
  });
});

describe("readsWithModel", () => {
  it.each([
    [{ describe_images: true }, true],
    [{ pdf_parser: "pymupdf", ocr: true }, true],
    [{ pdf_parser: "liteparse", ocr: true }, false],
    [{ pdf_parser: "docling", ocr: true }, false],
    [{ pdf_parser: "pymupdf", ocr: false }, false],
  ] as const)("%o reads with a model: %s", (changes, expected) => {
    expect(readsWithModel(config(changes))).toBe(expected);
  });
});

describe("Docling options", () => {
  it("starts with the API's defaults, so an old collection and a new one agree", () => {
    expect(DEFAULT_INGESTION_CONFIG).toMatchObject({
      parser_connection_id: null,
      docling_ocr_languages: [],
      docling_ocr_preset: "auto",
      docling_table_mode: "accurate",
    });
  });

  it("offers Docling, a vision model and a Markdown server beside the other three parsers", () => {
    expect(PDF_PARSERS.map((choice) => choice.value)).toEqual([
      "pymupdf",
      "llamaparse",
      "liteparse",
      "docling",
      "openai_vision",
      "markdown_http",
    ]);
  });

  it("refuses a language that is not two letters, and more than eight", () => {
    expect(ingestionProblems(config({ docling_ocr_languages: ["de", "en"] }), t)).toEqual({});
    expect(ingestionProblems(config({ docling_ocr_languages: ["deu"] }), t)).toHaveProperty(
      "docling_ocr_languages",
    );
    expect(
      ingestionProblems(
        config({ docling_ocr_languages: ["aa", "bb", "cc", "dd", "ee", "ff", "gg", "hh", "ii"] }),
        t,
      ),
    ).toHaveProperty("docling_ocr_languages");
  });

  it("refuses a preset the API would", () => {
    expect(ingestionProblems(config({ docling_ocr_preset: "Rapid OCR" }), t)).toHaveProperty(
      "docling_ocr_preset",
    );
    expect(ingestionProblems(config({ docling_ocr_preset: "" }), t)).toHaveProperty(
      "docling_ocr_preset",
    );
    expect(ingestionProblems(config({ docling_ocr_preset: "rapidocr" }), t)).toEqual({});
  });

  it("settles a refused Docling option when another parser is chosen", () => {
    const settled = settleHiddenFields(
      config({
        pdf_parser: "pymupdf",
        docling_ocr_preset: "Not Valid",
        docling_ocr_languages: ["x"],
      }),
      t,
    );

    expect(settled.docling_ocr_preset).toBe("auto");
    expect(settled.docling_ocr_languages).toEqual([]);
  });

  it("settles LiteParse's limits only when neither LiteParse nor Docling is chosen", () => {
    const docling = config({ pdf_parser: "docling", max_pages: 0 });
    expect(settleHiddenFields(docling, t)).toBe(docling);
    expect(settleHiddenFields(config({ pdf_parser: "pymupdf", max_pages: 0 }), t).max_pages).toBe(
      1000,
    );
  });

  it("carries a changed language list and table mode in an override, not the connection", () => {
    const base = config({ pdf_parser: "docling", parser_connection_id: "c-1" });
    const override = ingestionOverride(base, {
      ...base,
      docling_ocr_languages: ["de"],
      docling_table_mode: "fast",
    });

    expect(override).toEqual({ docling_ocr_languages: ["de"], docling_table_mode: "fast" });
  });

  it("compares language lists by content, not by identity", () => {
    const a = config({ docling_ocr_languages: ["de", "en"] });
    expect(sameIngestion(a, config({ docling_ocr_languages: ["de", "en"] }))).toBe(true);
    expect(sameIngestion(a, config({ docling_ocr_languages: ["en", "de"] }))).toBe(false);
    expect(ingestionOverride(a, config({ docling_ocr_languages: ["de", "en"] }))).toEqual({});
  });
});

describe("the OCR switch under a parser that ignores it", () => {
  it("is turned off when LlamaParse is chosen", () => {
    const settled = settleHiddenFields(
      { ...DEFAULT_INGESTION_CONFIG, pdf_parser: "llamaparse", ocr: true },
      t,
    );
    expect(settled.ocr).toBe(false);
  });

  it("is kept where the parser reads it", () => {
    for (const parser of ["pymupdf", "liteparse", "docling"] as const) {
      const settled = settleHiddenFields(
        { ...DEFAULT_INGESTION_CONFIG, pdf_parser: parser, ocr: true },
        t,
      );
      expect(settled.ocr).toBe(true);
    }
  });
});

describe("PyMuPDF header and footer removal", () => {
  it("is on by default, as in the API", () => {
    expect(DEFAULT_INGESTION_CONFIG.pymupdf_remove_headers_footers).toBe(true);
  });

  it("switched off, is a change an override carries", () => {
    const off = config({ pymupdf_remove_headers_footers: false });

    expect(ingestionOverride(DEFAULT_INGESTION_CONFIG, off)).toEqual({
      pymupdf_remove_headers_footers: false,
    });
    expect(sameIngestion(DEFAULT_INGESTION_CONFIG, off)).toBe(false);
  });
});

describe("LiteParse header and footer removal", () => {
  it("is on by default, as in the API, and switched off is a change an override carries", () => {
    const off = config({ liteparse_remove_headers_footers: false });

    expect(DEFAULT_INGESTION_CONFIG.liteparse_remove_headers_footers).toBe(true);
    expect(ingestionOverride(DEFAULT_INGESTION_CONFIG, off)).toEqual({
      liteparse_remove_headers_footers: false,
    });
  });
});

describe("PyMuPDF output format and minimum picture size", () => {
  it("starts with the API's defaults", () => {
    expect(DEFAULT_INGESTION_CONFIG.pymupdf_output_format).toBe("markdown");
    expect(DEFAULT_INGESTION_CONFIG.image_description.min_image_area_percent).toBe(0.5);
  });

  it("carries a changed output format and a changed minimum into an override", () => {
    expect(
      ingestionOverride(DEFAULT_INGESTION_CONFIG, config({ pymupdf_output_format: "text" })),
    ).toEqual({ pymupdf_output_format: "text" });
    expect(
      ingestionOverride(
        DEFAULT_INGESTION_CONFIG,
        config({
          image_description: {
            ...DEFAULT_INGESTION_CONFIG.image_description,
            min_image_area_percent: 2,
          },
        }),
      ),
    ).toEqual({ image_description: { min_image_area_percent: 2 } });
  });

  it("sees both as changes", () => {
    expect(sameIngestion(DEFAULT_INGESTION_CONFIG, config({ pymupdf_output_format: "text" }))).toBe(
      false,
    );
    expect(
      sameIngestion(
        DEFAULT_INGESTION_CONFIG,
        config({
          image_description: {
            ...DEFAULT_INGESTION_CONFIG.image_description,
            min_image_area_percent: 0,
          },
        }),
      ),
    ).toBe(false);
  });

  it("starts the maximum at 90 and refuses one not above the minimum", () => {
    expect(DEFAULT_INGESTION_CONFIG.image_description.max_image_area_percent).toBe(90);
    const sizes = (min_image_area_percent: number, max_image_area_percent: number) =>
      ingestionProblems(
        config({
          describe_images: true,
          image_description: {
            ...DEFAULT_INGESTION_CONFIG.image_description,
            min_image_area_percent,
            max_image_area_percent,
          },
        }),
        t,
      );
    expect(sizes(5, 5)).toHaveProperty("max_image_area_percent");
    expect(sizes(0.5, 101)).toHaveProperty("max_image_area_percent");
    expect(sizes(0.5, 100)).not.toHaveProperty("max_image_area_percent");
  });

  it("carries a changed maximum in an override and compares it", () => {
    const edited = config({
      image_description: {
        ...DEFAULT_INGESTION_CONFIG.image_description,
        max_image_area_percent: 100,
      },
    });
    expect(ingestionOverride(DEFAULT_INGESTION_CONFIG, edited)).toEqual({
      image_description: { max_image_area_percent: 100 },
    });
    expect(sameIngestion(DEFAULT_INGESTION_CONFIG, edited)).toBe(false);
  });

  it.each([-1, 100.5, Number.NaN])("refuses a minimum of %s", (min_image_area_percent) => {
    const problems = ingestionProblems(
      config({
        describe_images: true,
        image_description: {
          ...DEFAULT_INGESTION_CONFIG.image_description,
          min_image_area_percent,
        },
      }),
      t,
    );
    expect(problems).toHaveProperty("min_image_area_percent");
  });

  it.each([0, 0.5, 99])(
    "accepts a minimum of %s below a maximum of 100",
    (min_image_area_percent) => {
      expect(
        ingestionProblems(
          config({
            image_description: {
              ...DEFAULT_INGESTION_CONFIG.image_description,
              min_image_area_percent,
              max_image_area_percent: 100,
            },
          }),
          t,
        ),
      ).toEqual({});
    },
  );

  it("settles a refused minimum when it is no longer shown", () => {
    const refused = {
      ...DEFAULT_INGESTION_CONFIG.image_description,
      min_image_area_percent: 500,
    };
    for (const changes of [
      { describe_images: false },
      { describe_images: true, pdf_parser: "llamaparse" as const },
    ]) {
      const settled = settleHiddenFields(config({ ...changes, image_description: refused }), t);
      expect(settled.image_description.min_image_area_percent).toBe(0.5);
    }
  });

  it("leaves a refused minimum alone while PyMuPDF shows it", () => {
    const settled = settleHiddenFields(
      config({
        describe_images: true,
        image_description: {
          ...DEFAULT_INGESTION_CONFIG.image_description,
          min_image_area_percent: 500,
        },
      }),
      t,
    );
    expect(settled.image_description.min_image_area_percent).toBe(500);
  });

  it("routes a server refusal to the input", () => {
    expect(INGESTION_FORM_FIELDS).toContain("min_image_area_percent");
    expect(INGESTION_FORM_FIELDS).toContain("pymupdf_output_format");
  });
});

describe("settling a hidden minimum picture size", () => {
  it.each([
    ["pymupdf", "min_image_area_percent", false],
    ["liteparse", "min_image_area_percent", false],
    ["docling", "min_image_area_percent", false],
    ["llamaparse", "min_image_area_percent", true],
  ] as const)(
    "settles a refused minimum under %s only when hidden",
    (pdf_parser, field, hidden) => {
      const settled = settleHiddenFields(
        config({
          pdf_parser,
          describe_images: true,
          image_description: { ...DEFAULT_INGESTION_CONFIG.image_description, [field]: 500 },
        }),
        t,
      );
      expect(settled.image_description[field]).toBe(hidden ? 0.5 : 500);
    },
  );
});

describe("a choice's hint", () => {
  it("is the translated hint of a known choice, and nothing for one this build does not know", () => {
    expect(hintOf(PYMUPDF_OUTPUT_FORMATS, "text", t)).toBe(t("pymupdfFormatTextHint"));
    expect(hintOf(PYMUPDF_OUTPUT_FORMATS, "html", t)).toBe("");
  });
});

describe("the connected parsers", () => {
  it("are the three that convert through a connection", () => {
    expect(PDF_PARSERS.map((choice) => choice.value).filter(isConnectedParser)).toEqual([
      "docling",
      "openai_vision",
      "markdown_http",
    ]);
  });

  it("forget a connection when another connected parser is chosen", () => {
    const docling = config({ pdf_parser: "docling", parser_connection_id: "d-1" });

    expect(chooseParser(docling, "openai_vision", t).parser_connection_id).toBeNull();
    // Leaving for a parser with no connection keeps it, so coming back finds it.
    expect(chooseParser(docling, "pymupdf", t).parser_connection_id).toBe("d-1");
    expect(chooseParser(docling, "docling", t).parser_connection_id).toBe("d-1");
  });

  it("refuse a page prompt longer than the API takes, and drop it once hidden", () => {
    const long = "x".repeat(4001);
    const vision = config({ pdf_parser: "openai_vision", vision_prompt: long });

    expect(ingestionProblems(vision, t)).toHaveProperty("vision_prompt");
    expect(chooseParser(vision, "pymupdf", t).vision_prompt).toBeNull();
  });

  it("never carry the connection or the page prompt into an upload's override", () => {
    const base = config({ pdf_parser: "openai_vision", parser_connection_id: "v-1" });

    expect(
      ingestionOverride(base, { ...base, parser_connection_id: "v-2", vision_prompt: "Read it" }),
    ).toEqual({});
  });

  it("keep the render resolution for a vision model and the OCR language for a Markdown server", () => {
    const dpi = config({ pdf_parser: "openai_vision", liteparse_dpi: 1 });
    const language = config({ pdf_parser: "markdown_http", ocr: true, ocr_language: "pl" });

    expect(settleHiddenFields(dpi, t).liteparse_dpi).toBe(1);
    expect(settleHiddenFields(language, t).ocr_language).toBe("pl");
    expect(settleHiddenFields({ ...language, ocr: false }, t).ocr_language).toBe("eng");
  });
});
