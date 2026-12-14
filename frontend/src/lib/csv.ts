/**
 * A CSV file as rows of cells: RFC 4180 quoting (a quoted cell may hold the
 * delimiter, a line break or a doubled quote), `\r\n` or `\n` line ends, and a
 * leading byte-order mark dropped.
 *
 * The delimiter is the one the first record holds more of, comma or semicolon,
 * counted only outside quotes. A quote opens a field only at the start of a
 * cell, as the parser does, so a quote later in the cell is text. A doubled
 * quote is an escape, and a quoted line break stays inside the record, so it
 * cannot decide the separator. A spreadsheet in a locale that writes decimals
 * with a comma saves CSV with semicolons. A last empty line - the one a file's
 * final line break leaves - is not a row.
 */
export function parseCsv(text: string): string[][] {
  const source = text.startsWith("﻿") ? text.slice(1) : text;
  const delimiter = delimiterOf(source);
  const rows: string[][] = [];
  let row: string[] = [];
  let cell = "";
  let quoted = false;

  for (let i = 0; i < source.length; i++) {
    const char = source[i];
    if (quoted) {
      if (char === '"' && source[i + 1] === '"') {
        cell += '"';
        i++;
      } else if (char === '"') {
        quoted = false;
      } else {
        cell += char;
      }
    } else if (char === '"' && cell === "") {
      quoted = true;
    } else if (char === delimiter) {
      row.push(cell);
      cell = "";
    } else if (char === "\n" || char === "\r") {
      if (char === "\r" && source[i + 1] === "\n") i++;
      row.push(cell);
      rows.push(row);
      row = [];
      cell = "";
    } else {
      cell += char;
    }
  }
  if (cell !== "" || row.length > 0) {
    row.push(cell);
    rows.push(row);
  }
  return rows;
}

/**
 * Comma, unless the first record holds more semicolons outside quotes.
 * A quote opens a field only while the cell is empty, as `parseCsv` does.
 */
export function delimiterOf(source: string): "," | ";" {
  let commas = 0;
  let semicolons = 0;
  let quoted = false;
  let cellEmpty = true;

  for (let i = 0; i < source.length; i++) {
    const char = source[i];
    if (quoted) {
      if (char === '"' && source[i + 1] === '"') {
        cellEmpty = false;
        i++;
      } else if (char === '"') {
        quoted = false;
      } else {
        cellEmpty = false;
      }
      continue;
    }
    if (char === '"' && cellEmpty) {
      quoted = true;
    } else if (char === ",") {
      commas++;
      cellEmpty = true;
    } else if (char === ";") {
      semicolons++;
      cellEmpty = true;
    } else if (char === "\n" || char === "\r") {
      break;
    } else {
      cellEmpty = false;
    }
  }
  return semicolons > commas ? ";" : ",";
}
