---
title: Parsing-Benchmark
description: 126 PDFs, von schlichtem Fließtext bis zu Scans, kaputten Dateien und feindseligen Zeichnungen, von PyMuPDF und LiteParse gelesen und nach Wörtern, Reihenfolge, Überschriften, Listen und Tabellen bewertet, mit einer Baseline, an der CI jede Änderung misst.
source_sha: "fdb7c346af62"
---

# Parsing-Benchmark { #parsing-benchmark }

Eine Wissensdatenbank findet nur, was ihr Parser gelesen hat. Ein in zwei Teile
gespaltenes Wort, eine quer gelesene Spalte, eine zu einem Absatz plattgedrückte
Tabelle oder eine durch einen Absturz verlorene Seite bleiben unsichtbar, bis eine
Suche etwas verfehlt. Deshalb gibt es einen Benchmark aus PDFs mit bekanntem
Inhalt und ein Harness, das jedes davon so liest wie ein Upload und das Ergebnis
bewertet, in `evals/parsing/`. Es wird kein Modell aufgerufen: Gemessen wird das
Parsen, nicht eine Antwort, daher kostet es Minuten und kein Geld und läuft in CI.

Er entstand bei den Folgearbeiten zur PDF-Aufnahme
([#3993](https://github.com/vstorm-co/agenticos/issues/3993)). Das
[PDF-Korpus](testing.md#the-pdf-corpus) prüft exakte Chunks von Dokumenten, die
echte Werkzeuge exportiert haben; dieser Benchmark misst viel mehr Dokumente mit
Zahlen, sodass eine Änderung, die eine Art PDF besser und eine andere schlechter
liest, beides zeigt.

## Die Dokumente { #the-documents }

`evals/parsing/pdf/` enthält 126 PDFs, alle für den Benchmark erfunden. Die meisten
entstehen aus einer Beschreibung (`spec.py`) in mehreren Erzeugern, sodass
dieselben Wörter und dieselbe Struktur so ankommen, wie verschiedene Werkzeuge sie
schreiben:

| Erzeuger | Wie das PDF entsteht |
|---|---|
| `story` | Der HTML-Writer von PyMuPDF, wie ein Berichtsgenerator |
| `chrome` | Chrome druckt dasselbe HTML (Vektor-Aufzählungszeichen, eigene Schriften) |
| `writer` | LibreOffice Writer exportiert ein aus der Beschreibung gebautes `.docx` |
| `scan` | Eines davon in Pixel gerendert, mit Rauschen, Schräglage oder OCR-Schicht |
| `draw` | Von Hand mit PyMuPDF gebaut, für das, was kein Erzeuger auf Wunsch zeichnet |
| `raw` | Bytes, die gar kein PDF sind |

| Kategorie | Fälle | Was sie enthalten |
|---|---|---|
| `text` | 13 | Fließtext, Schriftgrößen, Typografie, Polnisch, Deutsch, Griechisch und Russisch, CJK und Schriften von rechts nach links |
| `headings` | 3 | Vier Überschriftenebenen |
| `lists` | 3 | Aufzählungszeichen, Nummern und drei Verschachtelungsebenen |
| `formatting` | 3 | Fett, kursiv, Links, Warnungen in Rot und Hervorhebungen |
| `layout` | 7 | Zwei und drei Spalten, ein langer Bericht |
| `tables` | 30 | Gitter, nur Linien, ohne Linien, Streifen, verbundene und leere Zellen, breit, lang, Beschriftungen |
| `pictures` | 5 | Bilder mit Beschriftungen, ein Raster aus Bildern |
| `vectors` | 4 | Ein Flussdiagramm, ein Balkendiagramm, Dekoration, fünftausend kleine Marken |
| `scans` | 6 | Sauber, verrauscht, eine Tabelle, zwei Spalten, eine Textschicht, halb gescannt |
| `robustness` | 17 | Verschlüsselt, abgeschnitten, kaputte xref, gedreht, Formulare, Symbol-Schriften, A0, eine Visitenkarte, kein PDF |
| `scale` | 1 | Zweihundert kurze Seiten |
| `hard` | 34 | Was Menschen wirklich hochladen, siehe unten |

Die `hard`-Fälle sind die, an denen Parser scheitern: gesperrt gesetzte
Überschriften, getrennte Zeilen, Zeichen ohne Breite in Wörtern, Tief- und
Hochstellungen, eine Tabelle im Querformat, Spalten, die eine Tabelle unterbricht,
Folien, eine Rechnung, weißer Text auf dunklem Band, ein rückwärts gezeichneter
Inhaltsstrom, in zufälliger Reihenfolge gezeichnete Wörter, Zeichen für Zeichen
gezeichneter Text, ein Wasserzeichen und ein Stempel, Text auf einem Foto, Text
außerhalb der Crop-Box, verschachtelte Formularobjekte, ein Strom, der über seine
Länge lügt, leere Seiten, eine auf dem Kopf stehende Seite, eine OCR-Schicht über
einer digitalen Seite, zweitausend Kartenbeschriftungen und ein mit Leerzeichen
ausgerichteter Bericht in Festbreitenschrift.

`cases.py` und `hard.py` halten die Wahrheit jedes Falls: seinen Text in
Lesereihenfolge, seine Überschriften, Listen und Tabellen, wie oft ein
Beschreibungsmodell nach Bildern gefragt werden soll, was gelesen oder ausgelassen
werden darf (die Beschriftungen eines Diagramms), was nie in den Index gelangen
darf (eine `javascript:`-Adresse) und ob das PDF gelesen oder abgelehnt werden soll.

## Die Runner { #the-runners }

Jedes PDF geht durch `DocumentProcessor.process_file`, den Weg eines Uploads, mit
einem Beschreibungsmodell, das `A picture.` antwortet und zählt, wie oft es
gefragt wurde. Jedes Parsen läuft in einem eigenen Kindprozess mit Frist, sodass
ein Absturz in nativem Code oder ein Hänger ein einzelner fehlgeschlagener Fall
ist und kein toter Lauf, und der gemessene Speicher gehört diesem Parsen allein.

| Runner | Parser |
|---|---|
| `pymupdf` | PyMuPDF, OCR aus (sein OCR ist ein Vision-Modell) |
| `liteparse` | LiteParse, OCR aus |
| `liteparse-ocr` | LiteParse mit seinem eigenen Tesseract |

Der OCR-Runner liest das englische Modell von `tessdata_fast` 4.1.0, das Debians
`tesseract-ocr-eng` und Homebrews `tesseract` installieren. Das Harness lädt es
einmal von GitHub nach `evals/parsing/tessdata/` und prüft seinen SHA-256, sodass
jede Maschine OCR mit demselben Modell bewertet.

## Was gemessen wird { #what-is-measured }

Jedes Maß ist ein Anteil zwischen 0 und 1, außer dem Bildfehler, und wird auf
Wörtern ohne Groß- und Kleinschreibung berechnet, sodass das Markdown um sie herum
nie für oder gegen einen Parser zählt.

| Maß | Was es sagt |
|---|---|
| Ergebnis | `ok` (Text kam zurück), `refused` (ein begründeter `ValueError` oder `RuntimeError`), `crash` (jede andere Ausnahme) oder `timeout`. Ein Absturz oder Timeout scheitert immer |
| `content_f1` | Präzision und Vollständigkeit der Wörter des Parsens gegenüber denen des Dokuments. Vollständigkeit ist verlorener Text; Präzision ist erfundener oder stehengebliebener Text |
| `order` | Eins minus der Editierdistanz zwischen den beiden Wortfolgen, ohne die überzähligen Wörter des Parsens |
| `heading_f1`, `heading_level` | Die Wörter der Überschriftenzeilen und der Anteil, der auf der richtigen Ebene gefunden wurde |
| `list_f1`, `list_depth` | Die Wörter der Listenelemente und der Anteil, der in der richtigen Tiefe gefunden wurde |
| `table_cell_f1`, `table_rows` | Die Wörter der Zellen und der Anteil der Zeilen, die als eine Zeile mit den richtigen Zellen in ihren Spalten gelesen wurden, eine leere Zelle an ihrem Platz |
| `picture_error` | Wie viele Bilder mehr oder weniger an das Beschreibungsmodell gingen |

Die drei F1-Werte werden für jeden Fall berechnet, der Struktur bewertet, auch
für einen ohne Überschriften, Listen oder Tabellen: dort ist die erwartete Menge
leer, also ergibt als Listenpunkte gelesene Prosa oder ein als Tabelle gelesener
gerahmter Codeblock 0. Ebene, Tiefe und Zeilen brauchen etwas zum Vergleichen und
entfallen.

## Ausführen { #running-it }

```bash
make eval-parsing                                   # jeder Runner, ein Bericht in results/
make eval-parsing-check                             # dasselbe, scheitert bei einer Regression
EVAL_ARGS="--runner pymupdf --case table" make eval-parsing
```

Ein Lauf dauert auf zwölf Kernen etwa fünf Minuten. Er gibt eine Tabelle je Runner
und Kategorie aus und schreibt den ganzen Bericht, eine Zeile je Parsen, als
Markdown und JSON nach `evals/parsing/results/`. `generate.py` schreibt die PDFs
neu; ein Fall, dessen Erzeuger nicht installiert ist (Chrome, LibreOffice), behält
sein eingechecktes PDF.

## Die Schranke { #the-gate }

`evals/parsing/baseline.json` speichert Ergebnis und Maße jedes Parsens.
`make eval-parsing-check` scheitert bei einem Absturz oder Timeout, bei einem
anderen Ergebnis als dem, das die Baseline bestanden hat, bei einem Maß, das nicht
mehr erhoben wird, und bei jedem Maß, das mehr als 0,005 unter seinem gespeicherten
Wert liegt (0,03 für den OCR-Runner, dessen letzte Stellen sich zwischen Maschinen
unterscheiden können). Auch ein Bild mehr an das Beschreibungsmodell scheitert. Ein
Fall, den die Baseline nicht enthält, scheitert, bis er aufgenommen ist, sodass ein
neuer Fall einmal angesehen wird, bevor er etwas schützt.

Der Job `parsing-eval` in CI führt die Prüfung bei jedem Pull Request aus, der das
Backend ändern kann. Eine Änderung, die ein Parsen absichtlich verschiebt, checkt
die neue Baseline mit ein, geschrieben von
`EVAL_ARGS=--update-baseline make eval-parsing`, und der Diff von `baseline.json`
ist die Durchsicht dessen, was sich bewegt hat.

`backend/tests/test_parsing_eval.py` hält das Harness selbst an seinen Vertrag: die
Arithmetik, die Schranke und dass jeder Fall sein PDF und seinen Baseline-Eintrag
hat.

## Wo die Parser stehen { #where-the-parsers-stand }

Alle 378 Parsevorgänge liefern das Ergebnis, das ihre Wahrheit erwartet, und keiner
stürzt ab. Die Mittelwerte über alle Fälle:

| Runner | Inhalt | Reihenfolge | Überschriften | Listen | Tabellenzellen | Tabellenzeilen |
|---|---|---|---|---|---|---|
| `pymupdf` | 0.999 | 0.995 | 0.640 | 0.932 | 0.763 | 0.762 |
| `liteparse` | 0.994 | 0.987 | 0.977 | 0.534 | 0.970 | 0.956 |
| `liteparse-ocr` | 0.993 | 0.980 | 0.977 | 0.534 | 0.970 | 0.956 |

Wo die Mittelwerte zurückbleiben, ist die Ursache bekannt:

- **PyMuPDF** liest Überschriften aus den Tags eines PDFs oder seiner Gliederung,
  nie aus der Schriftgröße, sodass die ungetaggten `story`-PDFs keine haben. Es
  findet eine Tabelle an ihren Linien, sodass eine nur mit Linien oder ganz ohne
  Linien gezeichnete Tabelle, darunter die einer Rechnung, als Text gelesen wird.
- **LiteParse** schreibt die Elemente einer Chrome-Liste als einen Absatz, liest
  eine digitale Seite mit einer unsichtbaren OCR-Schicht darüber doppelt, klebt
  nah beieinander liegende Kartenbeschriftungen zusammen und liest zwei Spalten,
  die eine Tabelle unterbricht, quer über die Tabelle.
- **OCR** behält die Wörter eines verrauschten oder zweispaltigen Scans, aber
  nicht immer ihre Reihenfolge.
- **Jeder Parser** verliert die Überschrift oben auf jeder Seite des Falls mit
  zweihundert Seiten, `Entry 1`, `Entry 2` und so weiter: Eine Zeile, die sich von
  Seite zu Seite wiederholt und nur ihre Nummer ändert, sieht aus wie ein
  laufender Kopf, und die Regel für laufenden Text entfernt sie.
