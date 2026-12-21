const uuid = "[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}";
/** References in chart values must have exactly the same shape as document bindings. */
export const tableReferenceSource =
  "\\{\\{table:(" + uuid + "):(" + uuid + "):(" + uuid + ")\\}\\}";
