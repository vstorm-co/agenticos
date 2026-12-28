import { describe, expect, it } from "vitest";

import {
  type InputField,
  fieldCaption,
  formValuesFrom,
  initialValues,
  inputFieldsOf,
  linkedValues,
  inputSchemaOf,
  isFileField,
  payloadSchema,
  runInputFrom,
  serverFieldProblems,
  typedPayloadPort,
} from "./input-fields";
import type { Port } from "./types";

describe("inputSchemaOf", () => {
  it("reads an object contract without changing nested references and ignores absent contracts", () => {
    const schema = {
      type: "object",
      $defs: { row: { type: "object" } },
      properties: { rows: { type: "array", items: { $ref: "#/$defs/row" } } },
    };
    expect(inputSchemaOf({ input_schema: schema })).toBe(schema);
    expect(inputSchemaOf({ input_schema: {} })).toEqual({});
    for (const value of [undefined, null, [], "object", true]) {
      expect(inputSchemaOf({ input_schema: value })).toBeNull();
    }
  });
});

function field(patch: Partial<InputField> = {}): InputField {
  return {
    name: "email",
    label: null,
    type: "text",
    required: true,
    description: null,
    options: [],
    from_link: "never",
    ...patch,
  };
}

describe("inputFieldsOf", () => {
  it("reads the declared fields and skips entries of no known shape", () => {
    expect(inputFieldsOf({})).toEqual([]);
    expect(
      inputFieldsOf({
        fields: [
          { name: "email", type: "text" },
          { name: "plan", type: "choice", label: "Plan", required: false, options: ["a", 1] },
          { name: "odd", type: "colour" },
          { type: "text" },
          "text",
          null,
        ],
      }),
    ).toEqual([
      field(),
      field({ name: "plan", type: "choice", label: "Plan", required: false, options: ["a"] }),
    ]);
  });
});

describe("the payload a trigger with fields hands on", () => {
  it("types each field as the backend's model does, optional ones as nullable", () => {
    expect(
      payloadSchema([field(), field({ name: "seats", type: "integer", required: false })]),
    ).toEqual({
      type: "object",
      title: "Payload",
      additionalProperties: false,
      properties: {
        email: { type: "string", title: "email" },
        seats: { anyOf: [{ type: "integer" }, { type: "null" }], default: null, title: "seats" },
      },
      required: ["email"],
    });
  });

  it("replaces only the payload of an output port, and only when fields are declared", () => {
    const out: Port = {
      id: "out",
      label: "Out",
      kind: "output",
      schema: {
        type: "object",
        properties: { payload: { type: "object" }, triggered_by: { type: "string" } },
      },
    };
    expect(typedPayloadPort(out, [])).toBe(out);
    expect(typedPayloadPort({ ...out, schema: null }, [field()]).schema).toBeNull();
    const input: Port = { ...out, kind: "input" };
    expect(typedPayloadPort(input, [field()])).toBe(input);
    const typed = typedPayloadPort(out, [field()]).schema as {
      properties: Record<string, unknown>;
    };
    expect(typed.properties["triggered_by"]).toEqual({ type: "string" });
    expect(typed.properties["payload"]).toEqual(payloadSchema([field()]));
    expect(typedPayloadPort({ ...out, schema: { type: "object" } }, [field()]).schema).toEqual({
      type: "object",
      properties: { payload: payloadSchema([field()]) },
    });
  });
});

describe("runInputFrom", () => {
  it("reads text lists as ordered lines, trimming and dropping blank lines", () => {
    const list = field({ name: "devices", type: "string_list" });
    expect(inputFieldsOf({ fields: [list] })).toEqual([list]);
    expect(initialValues([list])).toEqual({ devices: "" });
    expect(runInputFrom([list], { devices: " leaf-01 \r\n\n leaf-02\nleaf-01\n" })).toEqual({
      input: { devices: ["leaf-01", "leaf-02", "leaf-01"] },
    });
    expect(runInputFrom([list], { devices: " \n " })).toEqual({
      problems: { devices: "required" },
    });
    expect(runInputFrom([{ ...list, required: false }], {})).toEqual({ input: {} });
    const array = { type: "array", items: { type: "string" } };
    expect(payloadSchema([list]).properties).toEqual({ devices: { ...array, title: "devices" } });
    expect(payloadSchema([{ ...list, required: false }]).properties).toEqual({
      devices: { anyOf: [array, { type: "null" }], default: null, title: "devices" },
    });
    expect(serverFieldProblems([{ field: "devices.1", type: "string_type" }], [list])).toEqual({
      problems: { devices: "invalid" },
      changed: false,
    });
  });

  const fields = [
    field(),
    field({ name: "n", type: "number", required: false }),
    field({ name: "i", type: "integer", required: false }),
    field({ name: "d", type: "date", required: false }),
    field({ name: "c", type: "choice", required: false, options: ["a"] }),
    field({ name: "b", type: "boolean" }),
  ];

  it("starts empty, and leaves an optional field left empty out", () => {
    expect(initialValues(fields)).toEqual({ email: "", n: "", i: "", d: "", c: "", b: false });
    expect(runInputFrom(fields, { email: " ada " })).toEqual({
      input: { email: "ada", b: false },
    });
  });

  it("types each value as declared", () => {
    expect(
      runInputFrom(fields, { email: "x", n: "1.5", i: "2", d: "2026-02-28", c: "a", b: true }),
    ).toEqual({ input: { email: "x", n: 1.5, i: 2, d: "2026-02-28", c: "a", b: true } });
  });

  it("says what is wrong with each field that cannot start the run", () => {
    expect(
      runInputFrom(fields, { email: "", n: "one", i: "1.5", d: "2026-02-30", c: "z" }),
    ).toEqual({
      problems: { email: "required", n: "number", i: "integer", d: "date", c: "choice" },
    });
    expect(runInputFrom([field({ type: "date" })], { email: "30/01/2026" })).toEqual({
      problems: { email: "date" },
    });
  });

  it("captions a field by its label, or its name", () => {
    expect(fieldCaption(field())).toBe("email");
    expect(fieldCaption(field({ label: "Email" }))).toBe("Email");
  });
});

describe("file fields", () => {
  const one = field({ name: "contract", type: "file" });
  const many = field({ name: "scans", type: "files", required: false });
  const ref = {
    type: "object",
    properties: {
      kind: { const: "file" },
      file_id: { type: "string", format: "uuid" },
      content_type: { type: "string" },
      byte_size: { type: "integer" },
    },
    required: ["kind", "file_id", "content_type", "byte_size"],
  };

  it("are told apart from fields a person types", () => {
    expect(isFileField(one)).toBe(true);
    expect(isFileField(many)).toBe(true);
    expect(isFileField(field())).toBe(false);
  });

  it("type a payload as the file references an App task stages", () => {
    expect(payloadSchema([one, many]).properties).toEqual({
      contract: { ...ref, title: "contract" },
      scans: {
        anyOf: [{ type: "array", items: ref }, { type: "null" }],
        default: null,
        title: "scans",
      },
    });
  });

  it("cannot be filled from the Run form: a required one asks for the App's task", () => {
    expect(runInputFrom([one], { contract: "" })).toEqual({ problems: { contract: "file" } });
    expect(runInputFrom([many], { scans: "" })).toEqual({ input: {} });
  });

  it("are left out of the input when the form uploads them, a required one chosen", () => {
    const chosen = new File(["%PDF"], "c.pdf");
    expect(runInputFrom([one, many], { contract: "" }, {})).toEqual({
      problems: { contract: "chooseFile" },
    });
    expect(runInputFrom([one, many], {}, { contract: [chosen], scans: [] })).toEqual({
      input: {},
    });
  });

  it("read the server's refusal as a missing file", () => {
    expect(
      serverFieldProblems(
        [
          { field: "contract", type: "missing" },
          { field: "scans", type: "file_not_supplied" },
        ],
        [one, many],
      ).problems,
    ).toEqual({ contract: "file", scans: "file" });
  });
});

describe("serverFieldProblems", () => {
  const fields = [
    field({ name: "name" }),
    field({ name: "seats", type: "integer" }),
    field({ name: "due", type: "date" }),
    field({ name: "plan", type: "choice", options: ["a"] }),
    field({ name: "price", type: "number" }),
    field({ name: "note", type: "text" }),
  ];

  it("does not call a form-level refusal a changed form", () => {
    expect(
      serverFieldProblems([{ field: "input", message: "x", type: "json_invalid" }], fields),
    ).toEqual({ problems: {}, changed: false });
    expect(serverFieldProblems([{ field: "gone", type: "missing" }], fields).changed).toBe(true);
  });

  it("marks each refused answer by what it needed", () => {
    expect(
      serverFieldProblems(
        [
          { field: "name", type: "missing" },
          { field: "seats", type: "int_type" },
          { field: "price", type: "float_type" },
          { field: "due", type: "value_error" },
          { field: "plan", type: "value_error" },
          { field: "note", type: "value_error" },
        ],
        fields,
      ),
    ).toEqual({
      problems: {
        name: "required",
        seats: "integer",
        price: "number",
        due: "date",
        plan: "choice",
        note: "invalid",
      },
      changed: false,
    });
    expect(
      serverFieldProblems(
        [
          { field: "due", type: "date_parsing" },
          { field: "plan", type: "literal_error" },
          { field: "price", type: "decimal_parsing" },
          { field: "seats", type: "int_parsing" },
        ],
        fields,
      ).problems,
    ).toEqual({ due: "date", plan: "choice", price: "number", seats: "integer" });
  });

  it("says the form changed for an answer it does not ask for", () => {
    expect(serverFieldProblems([{ field: "extra", type: "extra_forbidden" }], fields).changed).toBe(
      true,
    );
    expect(serverFieldProblems([{ field: "gone", type: "missing" }], fields).changed).toBe(true);
  });

  it("marks an extra_forbidden on a declared field's subpath as not fitting, not as a changed form", () => {
    expect(serverFieldProblems([{ field: "name.x", type: "extra_forbidden" }], fields)).toEqual({
      problems: { name: "invalid" },
      changed: false,
    });
  });

  it("marks anything else as not fitting, and ignores what it cannot read", () => {
    expect(
      serverFieldProblems([{ field: "name", type: "string_too_long" }, "x", null], fields),
    ).toEqual({ problems: { name: "invalid" }, changed: false });
    expect(serverFieldProblems([{ field: "name" }, { field: 3, type: "missing" }], fields)).toEqual(
      {
        problems: { name: "invalid" },
        changed: false,
      },
    );
    expect(serverFieldProblems("nope", fields)).toEqual({ problems: {}, changed: false });
  });

  it("reads the field from the first segment of a dotted name", () => {
    expect(serverFieldProblems([{ field: "seats.0", type: "int_type" }], fields).problems).toEqual({
      seats: "integer",
    });
  });
});

describe("formValuesFrom", () => {
  const fields = [
    field({ name: "email" }),
    field({ name: "devices", type: "string_list" }),
    field({ name: "price", type: "number" }),
    field({ name: "seats", type: "integer" }),
    field({ name: "urgent", type: "boolean" }),
    field({ name: "due", type: "date" }),
    field({ name: "plan", type: "choice", options: ["basic", "pro"] }),
  ];
  const input = {
    email: "a@b.co",
    devices: ["leaf-01", "leaf-02"],
    price: 12.5,
    seats: 3,
    urgent: true,
    due: "2026-12-10",
    plan: "pro",
  };

  it("is the inverse of runInputFrom for every field type", () => {
    expect(runInputFrom(fields, formValuesFrom(fields, input))).toEqual({ input });
  });

  it("leaves an optional field out again when the input did not hold it", () => {
    // A switch is always sent, off when untouched, so it is not a field that can be left out.
    const optional = fields
      .filter((entry) => entry.type !== "boolean")
      .map((entry) => ({ ...entry, required: false }));
    expect(runInputFrom(optional, formValuesFrom(optional, { email: "a@b.co" }))).toEqual({
      input: { email: "a@b.co" },
    });
  });

  it("never fills a file field, whatever the input holds for it", () => {
    const files = [field({ name: "cv", type: "file" }), field({ name: "scans", type: "files" })];
    const ref = { kind: "file", file_id: "f1", content_type: "text/plain", byte_size: 1 };
    expect(formValuesFrom(files, { cv: ref, scans: [ref] })).toEqual({});
  });

  it("skips a value of the wrong type instead of showing it as something else", () => {
    const values = formValuesFrom(fields, {
      email: 5,
      devices: "a",
      price: "x",
      seats: null,
      urgent: "yes",
      due: 20261210,
      plan: ["pro"],
      unknown: "ignored",
    });
    expect(values).toEqual({});
  });

  it("leaves out a list its lines would give back changed, so a run never sends it altered", () => {
    for (const devices of [["rack\nslot"], ["leaf-01", ""], [" leaf-01"]]) {
      expect(formValuesFrom(fields, { devices })).toEqual({});
    }
  });
});

describe("linkedValues", () => {
  it("ignores file references and inherited query properties", () => {
    const fields = [
      field({ name: "invoice", from_link: "prefill", type: "file" }),
      field({ name: "docs", from_link: "hidden", type: "files", required: false }),
      field({ name: "constructor", from_link: "prefill" }),
    ];
    expect(linkedValues(fields, { invoice: "x", docs: ["a", "b"] })).toEqual({});
  });

  it("reads whether a field comes from the link, and treats anything unknown as never", () => {
    const fields = inputFieldsOf({
      fields: [
        { name: "offer", type: "text", from_link: "prefill" },
        { name: "utm", type: "text", required: false, from_link: "hidden" },
        { name: "email", type: "text", from_link: "always" },
        { name: "plan", type: "text" },
      ],
    });
    expect(fields.map((entry) => entry.from_link)).toEqual(["prefill", "hidden", "never", "never"]);
  });

  it("fills only the fields that take the link, by their names", () => {
    const fields = [
      field({ name: "email" }),
      field({ name: "offer", from_link: "prefill" }),
      field({ name: "campaign", required: false, from_link: "hidden" }),
      field({ name: "missing", from_link: "prefill" }),
    ];
    expect(
      linkedValues(fields, { email: "a@example.com", offer: "review", campaign: ["24doa", "x"] }),
    ).toEqual({ offer: "review", campaign: "24doa" });
  });

  it("distinguishes an absent query value from an explicitly empty field", () => {
    const fields = [
      field({ name: "offer", from_link: "prefill" }),
      field({ name: "campaign", required: false, from_link: "hidden" }),
      field({ name: "email", from_link: "prefill" }),
    ];
    expect(linkedValues(fields, { offer: undefined, campaign: undefined, email: "" })).toEqual({
      email: "",
    });
  });

  it("types a switch and a list from the link", () => {
    const fields = [
      field({ name: "yes", type: "boolean", from_link: "prefill" }),
      field({ name: "no", type: "boolean", from_link: "prefill" }),
      field({ name: "items", type: "string_list", from_link: "prefill" }),
      field({ name: "none", from_link: "prefill" }),
    ];
    expect(linkedValues(fields, { yes: " On ", no: "nope", items: ["a", "b"], none: [] })).toEqual({
      yes: true,
      no: false,
      items: "a\nb",
    });
  });

  it("drops a hidden value that would not fit, and keeps a shown one for the visitor to fix", () => {
    const plan = { type: "choice" as const, options: ["basic", "pro"] };
    const fields = [
      field({ name: "hidden_plan", ...plan, required: false, from_link: "hidden" }),
      field({ name: "hidden_ok", ...plan, required: false, from_link: "hidden" }),
      field({ name: "hidden_empty", required: false, from_link: "hidden" }),
      field({ name: "shown_plan", ...plan, from_link: "prefill" }),
    ];
    expect(
      linkedValues(fields, {
        hidden_plan: "gold",
        hidden_ok: "pro",
        hidden_empty: "",
        shown_plan: "gold",
      }),
    ).toEqual({ hidden_ok: "pro", hidden_empty: "", shown_plan: "gold" });
  });
});
