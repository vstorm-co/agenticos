---
title: Parsing benchmark
description: 126 PDFs, from plain prose to scans, broken files and hostile drawings, parsed by PyMuPDF and LiteParse and scored on their words, order, headings, lists and tables, with a baseline CI holds every change to.
---

# Parsing benchmark

What a knowledge base can find is what its parser read. A word split in two, a
column read across, a table flattened into a paragraph or a page lost to a crash
are all invisible until a search misses. So there is a benchmark of PDFs with
known content, and a harness that parses each one the way an upload does and
scores what comes back, in `evals/parsing/`. No model is called: it measures the
parse, not an answer, so it costs minutes and no money, and it runs in CI.

It started with the follow-ups to the PDF ingestion work
([#3993](https://github.com/vstorm-co/agenticos/issues/3993)). The
[PDF corpus](testing.md#the-pdf-corpus) asserts exact chunks of documents real
tools exported; this benchmark measures many more documents with numbers, so a
change that reads one kind of PDF better and another worse shows up as both.

## The documents

`evals/parsing/pdf/` holds 126 PDFs, all made up for the benchmark. Most are
written from one description (`spec.py`) by several producers, so the same words
and structure arrive the way different tools write them:

| Producer | How the PDF is made |
|---|---|
| `story` | PyMuPDF's HTML writer, as a report generator would |
| `chrome` | Chrome printing the same HTML (vector bullets, its own fonts) |
| `writer` | LibreOffice Writer exporting a `.docx` built from the description |
| `scan` | One of those rendered to pixels, with noise, a skew or an OCR layer |
| `draw` | Built by hand with PyMuPDF, for what no producer draws on request |
| `raw` | Bytes that are not a PDF at all |

| Category | Cases | What they hold |
|---|---|---|
| `text` | 13 | Prose, sizes, typography, Polish, German, Greek and Russian, CJK and right-to-left scripts |
| `headings` | 3 | Four heading levels |
| `lists` | 3 | Bullets, numbers and three levels of nesting |
| `formatting` | 3 | Bold, italic, links, warnings in red and highlights |
| `layout` | 7 | Two and three columns, a long report |
| `tables` | 30 | Grid, rules only, no lines, zebra, merged and empty cells, wide, long, captions |
| `pictures` | 5 | Pictures with captions, a grid of them |
| `vectors` | 4 | A flowchart, a bar chart, decoration, five thousand small marks |
| `scans` | 6 | Clean, noisy, a table, two columns, a text layer, half scanned |
| `robustness` | 17 | Encrypted, truncated, a broken xref, rotated, forms, Symbol fonts, A0, a business card, not a PDF |
| `scale` | 1 | Two hundred short pages |
| `hard` | 34 | What people actually upload, below |

The `hard` cases are the ones that break parsers: letter-spaced headings,
hyphenated lines, zero-width characters inside words, sub- and superscripts, a
landscape table, columns a table interrupts, slides, an invoice, white text on a
dark band, a content stream drawn backwards, words drawn in shuffled order, text
drawn one character at a time, a watermark and a stamp, text over a photo, text
outside the crop box, nested form objects, a stream that lies about its length,
blank pages, an upside-down page, an OCR layer over a born-digital page, two
thousand map labels, and a monospace report laid out with spaces.

`cases.py` and `hard.py` hold each case's truth: its text in reading order, its
headings, lists and tables, how many pictures a describer should be asked about,
what may be read or left out (a chart's labels), what must never reach the index
(a `javascript:` address), and whether the PDF is to be read or refused.

## The runners

Each PDF goes through `DocumentProcessor.process_file`, the path an upload takes,
with a describer that answers `A picture.` and counts how often it was asked. Each
parse runs in a child process with a deadline, so a crash in native code or a hang
is one failed case rather than a dead run, and the memory measured is that parse's.

| Runner | Parser |
|---|---|
| `pymupdf` | PyMuPDF, OCR off (its OCR is a vision model) |
| `liteparse` | LiteParse, OCR off |
| `liteparse-ocr` | LiteParse with its own Tesseract |

The OCR runner reads the English model of `tessdata_fast` 4.1.0, the one Debian's
`tesseract-ocr-eng` and Homebrew's `tesseract` install. The harness fetches it once
from GitHub into `evals/parsing/tessdata/` and checks its SHA-256, so every machine
scores OCR with the same model.

## What is measured

Every measure is a share between 0 and 1 except the picture error, and is computed
on words, case folded, so the markdown around them never counts for or against a
parser.

| Measure | What it says |
|---|---|
| outcome | `ok` (text came back), `refused` (a stated `ValueError` or `RuntimeError`), `crash` (any other exception) or `timeout`. A crash or a timeout always fails |
| `content_f1` | Precision and recall of the parse's words against the document's. Recall is text lost; precision is text invented or left in |
| `order` | One minus the edit distance between the two word sequences, the parse's extra words left out |
| `heading_f1`, `heading_level` | The heading lines' words, and the share found at the right level |
| `list_f1`, `list_depth` | The list items' words, and the share found at the right depth |
| `table_cell_f1`, `table_rows` | The cells' words, and the share of rows read as one row with the right cells in their columns, an empty cell holding its place |
| `picture_error` | How many more or fewer pictures were sent to the describer |

The three F1s are scored on every case that scores structure, including one with
no headings, lists or tables: there the expected set is empty, so prose read as
list items or a framed code block read as a table scores 0. The level, depth and
row measures need something to compare with and are left out.

## Running it

```bash
make eval-parsing                                   # every runner, a report in results/
make eval-parsing-check                             # the same, failing on a regression
EVAL_ARGS="--runner pymupdf --case table" make eval-parsing
```

A run takes about five minutes on twelve cores. It prints a table per runner and
category, and writes the whole report, one row per parse, to
`evals/parsing/results/` as Markdown and JSON. `generate.py` writes the PDFs again;
a case whose producer is not installed (Chrome, LibreOffice) keeps its committed PDF.

## The gate

`evals/parsing/baseline.json` stores every parse's outcome and measures.
`make eval-parsing-check` fails on a crash or a timeout, on an outcome other than
one the baseline passed, on a measure no longer taken, and on any measure below its
stored value by more than 0.005 (0.03 for the OCR runner, whose last digits may
differ between machines). One more picture sent to the describer fails too. A case
the baseline does not hold fails until it is added, so a new case is looked at once
before it guards anything.

The `parsing-eval` job in CI runs the check on every pull request that can change
the backend. A change that moves a parse on purpose commits the new baseline with
it, written by `EVAL_ARGS=--update-baseline make eval-parsing`, and the diff of
`baseline.json` is the review of what moved.

`backend/tests/test_parsing_eval.py` holds the harness itself to its contract: the
arithmetic, the gate, and that every case has its PDF and its baseline entry.

## Where the parsers stand

All 378 parses give the outcome their truth expects, and none crashes. The means
over every case:

| Runner | content | order | headings | lists | table cells | table rows |
|---|---|---|---|---|---|---|
| `pymupdf` | 0.999 | 0.995 | 0.640 | 0.932 | 0.763 | 0.762 |
| `liteparse` | 0.994 | 0.987 | 0.977 | 0.534 | 0.970 | 0.956 |
| `liteparse-ocr` | 0.993 | 0.980 | 0.977 | 0.534 | 0.970 | 0.956 |

Where the means fall short, the cause is known:

- **PyMuPDF** reads headings from a PDF's tags or its outline, never from the size
  of the type, so the untagged `story` PDFs have none. It finds a table by its
  lines, so a table drawn with rules only or with no lines at all, an invoice's
  among them, is read as text.
- **LiteParse** writes the items of a Chrome list as one paragraph, reads a
  born-digital page with an invisible OCR layer over it twice, glues map labels
  that sit close together, and reads two columns that a table interrupts across
  the table.
- **OCR** keeps the words of a noisy or two-column scan but not always their order.
- **Every parser** drops the heading at the top of each page of the
  two-hundred-page case, `Entry 1`, `Entry 2` and so on: a line that repeats from
  page to page with only its number changing is what a running header looks like,
  and the running-text rule removes it.
