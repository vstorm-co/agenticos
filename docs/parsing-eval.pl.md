---
title: Benchmark parsowania
description: 126 PDF-ów, od zwykłej prozy po skany, uszkodzone pliki i wrogie rysunki, parsowanych przez PyMuPDF i LiteParse i ocenianych pod kątem słów, kolejności, nagłówków, list i tabel, z baseline'em, którego CI pilnuje przy każdej zmianie.
source_sha: "fdb7c346af62"
---

# Benchmark parsowania { #parsing-benchmark }

Baza wiedzy znajdzie tylko to, co przeczytał jej parser. Słowo rozcięte na dwa,
kolumna przeczytana w poprzek, tabela spłaszczona do akapitu albo strona utracona
przez crash są niewidoczne, dopóki wyszukiwanie czegoś nie przeoczy. Dlatego
istnieje benchmark PDF-ów o znanej treści i harness, który parsuje każdy z nich
tak, jak robi to upload, i ocenia wynik, w `evals/parsing/`. Nie wywołuje modelu:
mierzy parsowanie, a nie odpowiedź, więc kosztuje minuty, a nie pieniądze, i
działa w CI.

Powstał przy pracach następczych po ingestii PDF
([#3993](https://github.com/vstorm-co/agenticos/issues/3993)).
[Korpus PDF](testing.md#the-pdf-corpus) sprawdza dokładne chunki dokumentów
wyeksportowanych prawdziwymi narzędziami; ten benchmark mierzy liczbami znacznie
więcej dokumentów, więc zmiana, która jeden rodzaj PDF-a czyta lepiej, a inny
gorzej, pokazuje oba efekty.

## Dokumenty { #the-documents }

`evals/parsing/pdf/` zawiera 126 PDF-ów, wszystkie zmyślone na potrzeby
benchmarku. Większość powstaje z jednego opisu (`spec.py`) w kilku producentach,
więc te same słowa i ta sama struktura docierają tak, jak zapisują je różne
narzędzia:

| Producent | Jak powstaje PDF |
|---|---|
| `story` | Writer HTML z PyMuPDF, jak generator raportów |
| `chrome` | Chrome drukujący ten sam HTML (wektorowe punktory, własne czcionki) |
| `writer` | LibreOffice Writer eksportujący `.docx` zbudowany z opisu |
| `scan` | Jeden z powyższych wyrenderowany do pikseli, z szumem, przekosem albo warstwą OCR |
| `draw` | Zbudowany ręcznie w PyMuPDF, dla tego, czego żaden producent nie narysuje na życzenie |
| `raw` | Bajty, które w ogóle nie są PDF-em |

| Kategoria | Przypadki | Co zawierają |
|---|---|---|
| `text` | 13 | Proza, rozmiary, typografia, polski, niemiecki, grecki i rosyjski, pisma CJK i pisane od prawej do lewej |
| `headings` | 3 | Cztery poziomy nagłówków |
| `lists` | 3 | Punktory, numery i trzy poziomy zagnieżdżenia |
| `formatting` | 3 | Pogrubienie, kursywa, linki, ostrzeżenia na czerwono i wyróżnienia |
| `layout` | 7 | Dwie i trzy kolumny, długi raport |
| `tables` | 30 | Siatka, same linie poziome, bez linii, pasy, scalone i puste komórki, szerokie, długie, podpisy |
| `pictures` | 5 | Obrazy z podpisami, siatka obrazów |
| `vectors` | 4 | Schemat blokowy, wykres słupkowy, dekoracje, pięć tysięcy drobnych znaczków |
| `scans` | 6 | Czysty, zaszumiony, tabela, dwie kolumny, warstwa tekstu, w połowie skan |
| `robustness` | 17 | Zaszyfrowany, ucięty, zepsuta tabela xref, obrócony, formularze, czcionki Symbol, A0, wizytówka, nie-PDF |
| `scale` | 1 | Dwieście krótkich stron |
| `hard` | 34 | To, co ludzie naprawdę wrzucają, poniżej |

Przypadki `hard` to te, na których parsery się wykładają: nagłówki pisane
rozstrzelonymi literami, wyrazy przenoszone dywizem, znaki zerowej szerokości
wewnątrz słów, indeksy dolne i górne, tabela w poziomie, kolumny przerwane tabelą,
slajdy, faktura, biały tekst na ciemnym pasie, strumień treści narysowany od końca,
słowa narysowane w losowej kolejności, tekst rysowany znak po znaku, znak wodny i
pieczątka, tekst na zdjęciu, tekst poza obszarem przycięcia, zagnieżdżone obiekty
formularzy, strumień kłamiący o swojej długości, puste strony, strona do góry
nogami, warstwa OCR na stronie cyfrowej, dwa tysiące etykiet mapy i raport w
czcionce o stałej szerokości ułożony spacjami.

`cases.py` i `hard.py` trzymają prawdę o każdym przypadku: jego tekst w kolejności
czytania, nagłówki, listy i tabele, o ile obrazów należy zapytać model opisujący,
co wolno przeczytać albo pominąć (etykiety wykresu), co nigdy nie może trafić do
indeksu (adres `javascript:`) oraz czy PDF ma zostać przeczytany, czy odrzucony.

## Runnery { #the-runners }

Każdy PDF przechodzi przez `DocumentProcessor.process_file`, tę samą ścieżkę co
upload, z modelem opisującym, który odpowiada `A picture.` i liczy, ile razy go
zapytano. Każde parsowanie działa w osobnym procesie potomnym z limitem czasu,
więc crash w kodzie natywnym albo zawieszenie to jeden nieudany przypadek, a nie
martwy przebieg, a zmierzona pamięć należy do tego jednego parsowania.

| Runner | Parser |
|---|---|
| `pymupdf` | PyMuPDF, OCR wyłączony (jego OCR to model wizyjny) |
| `liteparse` | LiteParse, OCR wyłączony |
| `liteparse-ocr` | LiteParse z własnym Tesseractem |

Runner z OCR czyta angielski model `tessdata_fast` 4.1.0, ten sam, który instalują
debianowy `tesseract-ocr-eng` i `tesseract` z Homebrew. Harness pobiera go raz z
GitHuba do `evals/parsing/tessdata/` i sprawdza jego SHA-256, więc każda maszyna
ocenia OCR tym samym modelem.

## Co jest mierzone { #what-is-measured }

Każda miara to udział od 0 do 1, z wyjątkiem błędu obrazów, i jest liczona na
słowach po ujednoliceniu wielkości liter, więc markdown wokół nich nigdy nie
liczy się ani na korzyść, ani na niekorzyść parsera.

| Miara | Co mówi |
|---|---|
| wynik | `ok` (wrócił tekst), `refused` (podany `ValueError` albo `RuntimeError`), `crash` (każdy inny wyjątek) albo `timeout`. Crash albo timeout zawsze oblewa |
| `content_f1` | Precyzja i kompletność słów parsowania względem słów dokumentu. Kompletność to utracony tekst; precyzja to tekst wymyślony albo pozostawiony |
| `order` | Jeden minus odległość edycyjna między dwoma ciągami słów, bez nadmiarowych słów parsowania |
| `heading_f1`, `heading_level` | Słowa linii nagłówków i udział znalezionych na właściwym poziomie |
| `list_f1`, `list_depth` | Słowa elementów list i udział znalezionych na właściwej głębokości |
| `table_cell_f1`, `table_rows` | Słowa komórek i udział wierszy przeczytanych jako jeden wiersz z właściwymi komórkami we właściwych kolumnach, a pusta komórka trzyma swoje miejsce |
| `picture_error` | O ile więcej albo mniej obrazów wysłano do modelu opisującego |

Trzy miary F1 są liczone dla każdego przypadku, który ocenia strukturę, także bez
nagłówków, list czy tabel: wtedy oczekiwany zbiór jest pusty, więc proza
przeczytana jako elementy listy albo blok kodu w ramce przeczytany jako tabela
daje 0. Poziom, głębokość i wiersze potrzebują czegoś do porównania i są pomijane.

## Uruchamianie { #running-it }

```bash
make eval-parsing                                   # każdy runner, raport w results/
make eval-parsing-check                             # to samo, z błędem przy regresji
EVAL_ARGS="--runner pymupdf --case table" make eval-parsing
```

Przebieg trwa około pięciu minut na dwunastu rdzeniach. Wypisuje tabelę dla
każdego runnera i kategorii, a cały raport, wiersz na parsowanie, zapisuje w
`evals/parsing/results/` jako Markdown i JSON. `generate.py` zapisuje PDF-y od
nowa; przypadek, którego producent nie jest zainstalowany (Chrome, LibreOffice),
zachowuje zacommitowany PDF.

## Bramka { #the-gate }

`evals/parsing/baseline.json` przechowuje wynik i miary każdego parsowania.
`make eval-parsing-check` oblewa przy crashu albo timeoucie, przy wyniku innym niż
ten, który baseline zaliczył, przy mierze, której już się nie liczy, i przy każdej
mierze niższej od zapisanej o więcej niż 0,005 (0,03 dla runnera z OCR, którego
ostatnie cyfry mogą się różnić między maszynami). Oblewa też jeden obraz więcej
wysłany do modelu opisującego. Przypadek, którego baseline nie zawiera, oblewa,
dopóki nie zostanie dodany, więc nowy przypadek ktoś obejrzy, zanim zacznie
czegokolwiek pilnować.

Job `parsing-eval` w CI uruchamia sprawdzenie przy każdym pull requeście, który
może zmienić backend. Zmiana, która celowo przesuwa parsowanie, commituje razem ze
sobą nowy baseline, zapisany przez `EVAL_ARGS=--update-baseline make eval-parsing`,
a diff `baseline.json` jest przeglądem tego, co się przesunęło.

`backend/tests/test_parsing_eval.py` pilnuje kontraktu samego harnessu:
arytmetyki, bramki oraz tego, że każdy przypadek ma swój PDF i wpis w baseline.

## Gdzie są parsery { #where-the-parsers-stand }

Wszystkie 378 parsowań daje wynik, którego oczekuje ich prawda, i żadne nie kończy
się crashem. Średnie ze wszystkich przypadków:

| Runner | treść | kolejność | nagłówki | listy | komórki tabel | wiersze tabel |
|---|---|---|---|---|---|---|
| `pymupdf` | 0.999 | 0.995 | 0.640 | 0.932 | 0.763 | 0.762 |
| `liteparse` | 0.994 | 0.987 | 0.977 | 0.534 | 0.970 | 0.956 |
| `liteparse-ocr` | 0.993 | 0.980 | 0.977 | 0.534 | 0.970 | 0.956 |

Tam, gdzie średnie nie dobijają do 1, przyczyna jest znana:

- **PyMuPDF** czyta nagłówki ze znaczników PDF-a albo z jego spisu treści, nigdy z
  rozmiaru czcionki, więc nieotagowane PDF-y `story` nie mają żadnych. Tabelę
  znajduje po jej liniach, więc tabela narysowana samymi liniami poziomymi albo w
  ogóle bez linii, w tym tabela faktury, jest czytana jako tekst.
- **LiteParse** zapisuje elementy listy z Chrome jako jeden akapit, dwa razy czyta
  stronę cyfrową z niewidoczną warstwą OCR, skleja etykiety mapy leżące blisko
  siebie i czyta dwie kolumny przerwane tabelą w poprzek tabeli.
- **OCR** zachowuje słowa zaszumionego albo dwukolumnowego skanu, ale nie zawsze
  ich kolejność.
- **Każdy parser** gubi nagłówek na górze każdej strony przypadku z dwustoma
  stronami, `Entry 1`, `Entry 2` i tak dalej: linia, która powtarza się ze strony
  na stronę i zmienia tylko numer, wygląda jak żywa pagina, a reguła tekstu
  bieżącego ją usuwa.
