---
name: quote-builder
description: Generate a shared workbook from a project input and a private template.
license: Apache-2.0
allowed-tools: [execute]
---

Use the agent's Python runtime with `openpyxl`. Keep this skill and its template
in the agent workspace. Ask for an explicit shared result filename if none was
provided. Run:

```sh
python /workspace/skills/quote-builder/scripts/build.py \
  'Wejście/Żółć 📊.xlsx' 'Wyniki/Oferta v1.xlsx'
```

Both arguments are relative to the server-provided `PROJECT_DIR`. The source
workbook uses numeric A1 and B1. The private template receives their product in
B1 and the formula `=B1*2` in B2. Existing output paths are refused; select a new
version name instead. Do not modify the input or copy private assets to the
project. Tell the user the exact saved project path and offer it through Files.
