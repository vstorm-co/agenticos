---
source_sha: "c7ecc5b838a0"
---

# Przetwarzanie plików { #file-processing }

Ten dokument opisuje, jak traktowane są pliki w dwóch kontekstach: uploady
plików w czacie, które należą do osoby, która je zrobiła, oraz ingestia
dokumentów RAG, która należy do kolekcji i jest uzależniona od tego,
[kto może do niej sięgnąć](#who-may-reach-a-collection).

## Uploady plików w czacie { #chat-file-uploads }

Kiedy ktoś wgrywa plik w interfejsie czatu, uruchamia się następujący pipeline:

### Przebieg { #flow }

```mermaid
flowchart TD
    U["Upload<br/><code>POST /api/v1/files/upload</code>"] --> V["Validate<br/>MIME against the allowed list, size limit"]
    V --> C["Classify<br/>image · pdf · docx · spreadsheet · document · presentation · email · text"]
    C --> P["Parse<br/>extract text — images skip this"]
    P --> S["Store<br/><code>media/{user_id}/</code>"]
    S --> R["Record<br/>a <code>ChatFile</code> row"]
    R --> L["Link<br/>attached to the message by <code>message_id</code>"]
    L --> D["Display<br/>a card per attachment: name, excerpt, type, size"]
```

Odpowiedź na upload niesie `preview` — pierwsze trzy linie wyciągniętego tekstu,
ograniczone do 240 znaków — żeby karta mogła pokazać, co jest *w* pliku, a nie
tylko jak się nazywa. Przeglądarka nie potrafi tego wyliczyć: PDF jest bajtami,
dopóki ten serwis go nie sparsuje, a klient ma id i nazwę pliku dopiero wtedy,
gdy upload odpowie. Dla obrazu i dla pliku, którego żaden parser nie umiał
przeczytać, jest to `null`, a karta bez fragmentu pokazuje samą miniaturę albo
samą nazwę.

### Blokująca praca dzieje się poza pętlą requestów, na własnej puli { #the-blocking-work-runs-off-the-request-loop-on-its-own-pool }

Parsowanie uploadu — PyMuPDF po każdej stronie, openpyxl po każdej komórce,
zdekodowanie całego pliku — oraz czytanie i zapisywanie jego bajtów blokują i nie
mają punktu zawieszenia. Dlatego dzieją się na wątku, a nie na pętli requestów;
inaczej jeden duży upload zamroziłby na tym workerze każdy inny request i każdy
strumień agenta.

Dzieją się na **dedykowanej, ograniczonej** puli (`app/core/blocking.py`, jej
rozmiar ustala `FILE_IO_MAX_WORKERS`), a nie na współdzielonym domyślnym
executorze `asyncio`. Ten executor niesie też hashowanie haseł przez `bcrypt`
i DNS dla przypiętych hostów, a seria uploadów nie może zająć tam każdego workera
i zostawić logowania oraz requestów wychodzących w kolejce za nieograniczonym
zaległym stosem buforów uploadu
([#1108](https://github.com/vstorm-co/agenticos/issues/1108)).

Zapis jest też **bezpieczny przy anulowaniu**. Executor nie umie przerwać
trwającego `write_bytes`, więc anulowany upload czeka na koniec zapisu i kasuje
plik, który utworzył — wywołujący nigdy nie dostaje ścieżki w storage, więc
inaczej nie mógłby ani odnotować sieroty, ani jej posprzątać.

### Celem upuszczenia jest cała strona { #the-whole-page-is-the-drop-target }

Plik przeciągnięty nad czat jest przyjmowany **w dowolnym jego miejscu**, a nie na
polu edycji. Kiedyś jedynym celem było pole edycji, przez co załączenie czegoś
było grą w trafienie w pasek wysokości kilku centymetrów — a nietrafienie nie było
niczym niewinnym: domyślne zachowanie przeglądarki dla upuszczonego pliku to
*otwarcie* go, więc karta odchodziła od rozmowy i od tego, co było w niej
w połowie napisane. Ten sam `preventDefault`, który pozwala stronie wziąć plik,
odbiera go przeglądarce, więc nasłuchiwanie na oknie naprawia obie połowy naraz.

Kiedy plik jest nad stroną, przykrywa ją nakładka: rozmyte tło, kreskowana karta
na środku i wypisany na niej limit rozmiaru pojedynczego pliku — film o rozmiarze
60 MB odrzucony *po* przeciągnięciu to podróż, której nikt nie musiał odbywać.
Nakładka jest portalowana do `body`, a nie pozycjonowana od pola edycji, bo
`fixed` mierzy się względem najbliższego przodka z transformacją i jeden
`backdrop-blur` na wrapperze powyżej po cichu skurczyłby nakładkę do rogu.

Dwóch rzeczy celowo nie robi. Przeciąganie niosące cokolwiek **innego** niż pliki
— zaznaczony tekst, link, jeden z własnych przeciągalnych wierszy aplikacji —
zostaje zupełnie w spokoju, nie jest nawet blokowane. I nic nie jest przyjmowane,
gdy pole edycji jest wyłączone: zarchiwizowana rozmowa, run czekający na
zatwierdzenie. Brak nakładki jest tym, co to komunikuje.

### Długie wklejenie jest plikiem { #a-long-paste-is-a-file }

Wklejenie do pola edycji więcej niż **2000 znaków** wgrywa tekst jako
`pasted-<date>.txt`, zamiast go wstawiać. Sama textarea zostaje nietknięta, więc
pytanie da się napisać obok rzeczy, której dotyczy, a transkrypcja trzyma
załącznik zamiast jednego ogromnego dymka. Wysłane bez niczego wpisanego obok
wklejenie jest prośbą: agent dostaje polecenie zrobienia tego, o co prosi
wklejony tekst, a nie analizy załączonego pliku.

Próg jest całym projektem tego zachowania. Ktoś, kto wkleja akapit i naciska
enter, chciał, żeby to *był* komunikat, więc próg leży powyżej wszystkiego, co
człowiek wkleiłby jako pytanie — mniej więcej 350 słów — i poniżej dowolnego
dokumentu. Poniżej niego nic się nie zmieniło: tekst ląduje w textarei tak jak
zawsze.

Dalej jest to zwykły załącznik `text/plain` i wszystko poniżej stosuje się do
niego bez zmian, o co właśnie chodzi: agent z workspace'em dostaje wklejkę jako
plik, który może otworzyć, a agent bez niego dostaje tekst w swoim prompcie.

### Obsługiwane typy plików { #supported-file-types }

| Kategoria | Typy MIME | Rozszerzenia | Przetwarzanie |
|----------|-----------|------------|------------|
| **Obrazy** | image/jpeg, image/png, image/webp, image/gif | .jpg, .png, .webp, .gif | Zapisywane bez zmian. Wysyłane do LLM jako `BinaryContent` do analizy wizyjnej. |
| **TIFF** | image/tiff | .tiff, .tif | Zapisywany bez zmian; w chwili pokazania modelowi konwertowany na stronę(-y) PNG, z limitem `CHAT_TIFF_MAX_INLINE_PAGES`. W przeglądarce nie jest pokazywany inline — serwowany jako pobranie. |
| **PDF** | application/pdf | .pdf | Tekst wyciągany skonfigurowanym parserem PDF. Doklejany do promptu jako kontekst. |
| **DOCX** | …wordprocessingml.document | .docx | Akapity wyciągane przez `python-docx`. Doklejane do promptu jako kontekst. |
| **DOC** | application/msword | .doc | Konwertowany na tekst przez zarządzany podproces LibreOffice (`soffice`). Wymaga LibreOffice w obrazie; gdy go brak, tekst jest zgłaszany jako niedostępny. |
| **Arkusz** | …spreadsheetml.sheet, …ms-excel.sheet.macroEnabled.12, application/vnd.ms-excel, …opendocument.spreadsheet | .xlsx, .xlsm, .xls, .ods | Każdy arkusz czytany, nazwany, wiersze rozdzielone tabulatorami — `openpyxl` dla OOXML, `xlrd` dla starego `.xls`, `odfpy` dla `.ods`. Doklejane do promptu jako kontekst. |
| **Prezentacja** | …presentationml.presentation, …opendocument.presentation | .pptx, .odp | Tekst kształtów, komórki tabel i notatki slajdów przez `python-pptx` (`.pptx`) lub `odfpy` (`.odp`). Doklejane do promptu jako kontekst. |
| **Dokument (OpenDocument)** | …opendocument.text | .odt | Akapity przez `odfpy`. Doklejane do promptu jako kontekst. |
| **E-mail** | application/vnd.ms-outlook | .msg | Nagłówki i treść czytane ze strumieni OLE/MAPI przez `olefile` (BSD); załączniki osadzone są wypisywane po nazwie, nie wypakowywane rekurencyjnie. Doklejane do promptu jako kontekst. |
| **Tekst** | text/plain, text/markdown, text/csv, text/html, text/xml, application/xml, application/json | .txt, .md, .csv, .html, .xml, .json | Dekodowany wprost jako UTF-8 (XML wg zadeklarowanego BOM/kodowania). Doklejany do promptu jako kontekst. |
| **Archiwum** | application/zip, application/x-zip-compressed, application/gzip, application/x-gzip | .zip, .tar.gz, .tgz | Czytane w całości przy przesłaniu i odrzucane, jeśli jest niebezpieczne (zob. [Archiwa](#archives)). Jego tekstem jest lista tego, co zawiera. Rozpakowywane do workspace'u; agent bez workspace'u je odrzuca. |
| **Kod i logi** | dowolny zadeklarowany typ; klasyfikowane po rozszerzeniu | .log, .jsonl, .ndjson, .tsv, .ini, .cfg, .conf, .properties, .c, .h, .cpp, .hpp, .cs, .go, .rs, .java, .kt, .swift, .rb, .php, .lua, .r, .scala, .dart, .sql, .sh, .bash, .zsh, .ps1, .bat, .tf, .hcl, .proto, .graphql, .vue, .svelte, .tex, .bib, .rst, .adoc, .srt, .vtt, .diff, .patch, .lock i inne | Dekodowane z UTF-8 jako tekst, jak w wierszu powyżej. |
| **Wskazane przez operatora** | zapisywane jako `application/octet-stream` | to, co wymienia `CHAT_EXTRA_UPLOAD_EXTENSIONS` | Zapisywane bez tekstu (typ pliku `binary`). Trafia do workspace'u; agent bez niego dostaje informację, że nie może go otworzyć. |

### Dokąd trafia załącznik, zależy od agenta { #where-an-attachment-goes-depends-on-the-agent }

Kolumna „doklejane do promptu” powyżej opisuje to, co dzieje się z agentem **bez
workspace'u**, i jest to cały plik, w każdej turze. Dwustustronicowy raport
kosztuje pełną wagę w tokenach, kiedy użytkownik zadaje pierwsze pytanie, i drugi
raz, kiedy pyta „a co z marcem”; pięćdziesięciomegabajtowego CSV nie da się
załączyć w ogóle.

Agent z [capability `sandbox`](reference/capabilities.md#files-shell) dostaje
plik zamiast tekstu:

| Załącznik | Bez workspace'u | Z workspace'em |
|---|---|---|
| text, csv, md, json, xml | sparsowany tekst wklejony inline | zapisany do `uploads/`, komunikat niesie referencję i 20 pierwszych linii |
| pdf, docx, spreadsheet, document, presentation, email | sparsowany tekst wklejony inline | zapisany do `uploads/`, z wyciągniętym tekstem obok, chyba że runtime umie go przeczytać (`email` dostaje go zawsze — `lit` nie czyta `.msg`); referencja i 20 pierwszych linii |
| obraz | `BinaryContent` | `BinaryContent` **oraz** zapis; referencja podaje ścieżkę |
| tiff | strona(-y) PNG jako `BinaryContent`, z odnotowanym limitem stron | zapisany oryginał `.tiff`; pokazane strony PNG, z odnotowanym limitem stron |
| archiwum (`.zip`, `.tar.gz`) | odrzucone: model dowiaduje się, że agent nie ma workspace'u, do którego mógłby je rozpakować, i nic z niego nie trafia do promptu | rozpakowane do `uploads/<id>-<nazwa>/`; odwołanie podaje folder i początek drzewa |

Jeśli przy dodawaniu obrazu środowisko robocze jest niedostępne, model nadal dostaje obraz bezpośrednio w ramach limitu bajtów na obraz i turę. Prompt informuje, że środowisko jest niedostępne.

### Archiwa { #archives }

`.zip` albo `.tar.gz` to sposób, by dać agentowi repozytorium albo dowolny folder
plików. Platforma rozpakowuje archiwum na serwerze, zanim agent zacznie działać,
a nie przekazuje go agentowi do rozpakowania. Przechowywany workspace nie ma
powłoki, w której można uruchomić `unzip`, obraz sandboxa nie musi go mieć, a
archiwum to znany sposób na zapis poza folderem. Jedno sprawdzenie na serwerze
da się przetestować; agent uruchamiający `tar -xf` na tym, co dostał — nie.

Archiwum jest czytane w całości przy przesłaniu. Przesłanie jest odrzucane z
kodem 400 i nic nie zostaje zapisane, gdy:

- ścieżka elementu wychodzi poza archiwum (`../`), zaczyna się od korzenia
  (`/etc/x`) lub od dysku (`C:/`), zawiera ukośnik wsteczny albo znak sterujący;
- element jest dowiązaniem symbolicznym, dowiązaniem twardym, plikiem urządzenia
  albo FIFO;
- ta sama ścieżka występuje dwa razy albo jednocześnie jako plik i folder;
- element jest zaszyfrowany albo plik nie jest archiwum, którym nazywa go nazwa;
- zawiera więcej niż `WORKSPACE_ARCHIVE_MAX_ENTRIES` plików i folderów (5000),
  rozpakowuje się do więcej niż `WORKSPACE_ARCHIVE_MAX_BYTES` (200 MiB) albo do
  więcej niż `WORKSPACE_ARCHIVE_MAX_RATIO` razy własny rozmiar (100) — to bomba
  dekompresyjna. Rozmiary są mierzone podczas czytania elementów, a nie brane z
  nagłówków archiwum, które mogą kłamać;
- jeden plik w nim rozpakowuje się do więcej niż
  `WORKSPACE_ARCHIVE_MAX_MEMBER_BYTES` (100 MiB), bo rozpakowywanie trzyma w pamięci
  jeden plik naraz.

Limit przesyłania, `CHAT_MAX_UPLOAD_SIZE_MB`, dotyczy samego archiwum.

Dla agenta z workspace'em elementy są zapisywane w
`uploads/<pierwsze 8 znaków hex id pliku>-<nazwa archiwum bez .zip>/` z
zachowaniem folderów — `repo.zip` zawierające `repo/src/app.py` staje się
`uploads/3f2a1b9c-repo/repo/src/app.py`. Odwołanie podaje ten folder i zaczyna
się od pierwszych linii listy elementów. Elementy są zapisywane po jednym, więc w
pamięci jest naraz tylko jeden. Jeśli workspace w połowie odmówi zapisu albo turn
zostanie zatrzymany w trakcie rozpakowywania, folder jest usuwany: model dowiaduje
się, że archiwum nie dało się zapisać, i nigdy nie bierze w połowie rozpakowanego
drzewa za całe.

Agent bez workspace'u nie ma gdzie go rozpakować. Model dowiaduje się, że nie
może otworzyć archiwum, i nie dostaje listy elementów, bo lista ścieżek
pozwoliłaby mu odpowiadać na pytania o kod, którego nie może przeczytać.

Żeby wydobyć pliki z powrotem, panel **Pliki** (Files) w czacie oferuje każdy folder i
cały workspace jako `.zip` — zob.
[Sandbox: pobieranie folderu](sandbox.md#downloading-a-folder-as-a-zip).

**Kolejna tura nadal ma plik.** To, co załącznik dodał do promptu - wklejony
tekst albo odwołanie z pierwszymi liniami - jest zapisywane przy wiadomości i
odtwarzane razem z historią, więc pytanie „a co z marcem” trafia do modelu, który
wciąż wie o pliku. Obraz jest w tej historii tylko nazwany, nie wysyłany ponownie;
agent, który musi znów na niego spojrzeć, prosi o niego albo otwiera go z
`uploads/`, jeśli ma workspace.

**Plik z tury, która się przerwała, wraca w następnej.** Plik jest przypięty do
wiadomości, z którą przyszedł, zanim run się zacznie, więc nie da się go załączyć
ponownie. Jeśli run odpowiadający na tę wiadomość skończył się bez ukończenia —
błędem, anulowaniem albo zatrzymaniem przez budżet lub strażnika pętli — następna
tura tego samego agenta dla tej osoby w tej rozmowie zapisuje plik z powrotem w
`uploads/` (z wyciągniętym tekstem tam, gdzie workspace nie umie przeczytać
oryginału, a sam tekst, jeśli tylko jego brakuje), zanim pierwszy raz użyje
workspace'u: od razu dla workspace'u zapisanego, przy pierwszym użyciu dla
sandboxa. Run dostaje polecenie, by wylistować `uploads/`, zanim powie, że pliku
brakuje, a jeśli pliku nadal nie ma — by powiedział, że nie dało się go przywrócić.

Wracają tylko własne pliki tej osoby, tylko z przerwanych tur tego agenta, najwyżej
50 najnowszych, i tylko do chwili, gdy ten agent ukończy dla tej samej osoby turę,
która zaczęła się po zakończeniu przerwanej i faktycznie wykonała przygotowanie załączników w workspace.
Ukończona tura bez workspace’u lub bez użycia sandboxa nie zamyka tego okresu. Tura uruchomiona kluczem API, dla
gościa widgetu albo zwolniona z akceptacji przez kogoś innego tego okresu nie
kończy. Plik usunięty później zostaje usunięty.

Niektóre pliki nie wracają: pliki tury zablokowanej przez guardrail, bo guardrail
wejścia odrzucił to, co niosła; pliki promptu, którego run nigdy się nie otworzył —
nie należy on do żadnego agenta; pliki z tury uruchomionej kluczem API albo dla
gościa widgetu.

Gdy agent ma guardrail wejścia, każdy plik jest też sprawdzany, zanim wróci, na
tym, co guardrail by z niego przeczytał: nazwie, ścieżce i pierwszych liniach. Tura
może się zatrzymać, zanim guardrail przeczyta jej wejście, na przykład na budżecie,
więc plik odrzucony przez guardrail nie jest zapisywany, a log podaje tylko jego
identyfikator. Gdy odrzucone są wszystkie pliki, run nie dostaje informacji, że
któryś może wrócić. Bez guardraila wejścia nic się nie zmienia.

**Wyciągnięty tekst idzie w parze z plikiem tylko tam, gdzie nic nie umie
przeczytać oryginału.** Kiedyś `.txt` z parsowania zapisywany był obok każdego
PDF-a, `.docx` i arkusza, przy założeniu, że shell nie ma biblioteki do żadnego
z nich — `read_file` na `.xlsx` zwraca krzaki, a `run_python` nie ma w ogóle
systemu plików. Na runtimie niosącym `lit` to założenie jest nieaktualne:
`lit parse q3.xlsx -o q3.md` to jedno polecenie, z OCR dla skanu i LibreOffice dla
starszych formatów (`sandbox.md`), więc plik obok jest drugą kopią zawartości na
dysku, żeby oszczędzić jedno wywołanie narzędzia.

Domyślnie tekst jest zapisywany w pozostałych przypadkach. Automatyczne pomijanie zależy od środowiska uruchomieniowego:
workspace typu `state` to pliki bez żadnego shella, sandbox Daytony i własny
runtime wdrożenia niosą to, co niesie ich obraz, i żadne z nich nie ma `lit`.
Warunkiem jest to, czy to wdrożenie *opisało* runtime modelowi — tym samym
briefingiem, który run dokleja do swoich instrukcji. Jeśli powiedziano mu, że ma
`lit`, pliku obok nie ma; w każdym innym przypadku tekst ląduje obok pliku.

W kreatorze agenta otwórz **Narzędzia → Sandbox → Ustawienia**. W trybie
**Kontener** lub **Komputer**, pod **Polecenia shella**, włącz **Pomijaj pliki z
tekstem wyodrębnionym z dokumentów**, jeśli agent potrafi czytać oryginały
własnymi narzędziami. W YAML ustaw `skip_document_text_companions: true`.
Następnie opublikuj agenta.

Opcja pomija nowe pliki tekstowe przy zapisywaniu i
przywracaniu PDF-ów, dokumentów Worda, arkuszy i prezentacji, również w czatach
projektowych korzystających z `PROJECT_DIR`. Istniejące pliki pozostają na
miejscu. Załączniki pocztowe nadal otrzymują wyodrębniony tekst.

Parsowanie i tak dzieje się po stronie serwera, bo *tekst* jest tym, co dostaje
agent bez workspace'u, i tym, z czego pochodzi 20-linijkowy początek w
komunikacie. Przyjęcie uploadu bez sparsowania dotarłoby do agenta z workspace'em
jako nieczytelne bajty, a do agenta bez niego jako zupełnie nic.

**Ograniczenia.** Zeskanowany PDF lub TIFF daje obraz, nie tekst z OCR — ścieżka
czatu nie ma OCR (baza wiedzy ma, przez LiteParse). Tabele w formatach biurowych i
w DOCX są spłaszczane do tekstu rozdzielonego tabulatorami lub nowymi liniami. DOC
wymaga LibreOffice w obrazie; bez niego tekst jest zgłaszany jako niedostępny.
Osadzone załączniki pliku `.msg` są wypisywane po nazwie, nie wypakowywane.
Wielostronicowy TIFF pokazuje modelowi do `CHAT_TIFF_MAX_INLINE_PAGES` stron; agent
z workspace'em otwiera resztę z oryginału na dysku. Wyciągnięty tekst jest
ograniczony do `CHAT_PARSED_TEXT_MAX_CHARS`, a budżety na plik i na turę ograniczają
to, co jest wklejane agentowi bez workspace'u.

**Limit to budżet, który zużywają parsery, a nie cięcie po parsowaniu.** PDF jest
wczytywany strona po stronie i zatrzymuje się na stronie, która przekracza limit,
albo po 2000 stron. `.xlsx` czyta wiersze strumieniowo, zatrzymuje się na wierszu i
odczytuje najwyżej milion komórek, więc arkusz deklarujący ogromny pusty zakres nic dodatkowo nie kosztuje, a
skoroszyt zatrzymany przez ten limit kończy się notką, która to mówi. DOCX, PPTX, ODT i ODP przestają wyciągać tekst na akapicie
lub slajdzie, ale ich biblioteki najpierw rozpakowują i parsują cały plik, w
granicach limitów rozmiaru archiwum. Zwykły tekst, `.msg` i `.doc` są czytane w
całości. Tekst, który przekracza limit, kończy się znacznikiem mówiącym, że reszta
dokumentu została pominięta.

**Odmowa zapisu jest powiedziana raz i dotyczy workspace'u.** Run, którego
workspace nie przyjmie pliku, to run, w którym shell i narzędzia plikowe też
zawiodą, a linia per plik nie potrafi tego powiedzieć: tura czytała każdą
porażkę jako problem z poleceniem, które właśnie napisała, i próbowała dalej —
`ls`, potem `curl` na URI `data:`, potem trzy obejścia zaproponowane
człowiekowi, przez dwie tury. Teraz jedno zdanie mówi, że workspace jest
niedostępny i że kolejna próba zawiedzie tak samo.

**Tura zablokowana przez guardrail wejścia nic nie zapisuje.** Odwołanie i jego
nagłówek są sprawdzane przez krawędź wejścia agenta, zanim plik zostanie zapisany,
więc plik z zablokowanej tury nigdy nie trafia do `uploads/` i późniejsza tura nie
może go otworzyć. Zobacz [Zabezpieczenia](reference/capabilities.md#guardrails).

Referencja jest tym, co model faktycznie czyta:

```
Attached file: raport.csv (/uploads/3f2a1b9c-raport.csv, 2.4 MB, text)
First 20 lines:
month,total
jan,10
...
```

Tyle, żeby odróżnić eksport sprzedaży od logu i zobaczyć nazwy kolumn — czyli
tyle, ile model potrzebuje, by zdecydować, czy przeczytanie reszty jest warte
wywołania narzędzia. Plik przestał być kontekstem i stał się danymi.

Cztery rzeczy są tu celowe:

- **Obrazy idą obiema drogami.** Model musi nadal *widzieć* obrazek — po to jest
  model multimodalny, a ciąg ze ścieżką go nie zastąpi — i musi też umieć go
  przeskalować albo przyciąć, co wymaga bajtów w systemie plików. Powyżej
  `SANDBOX_INLINE_IMAGE_MAX_BYTES` zostaje wyłącznie plik, bo od tego momentu
  płacenie za bajty dwa razy przestaje się opłacać.
- **PDF dostaje obie połowy.** Bajty są tym, o co człowiek poprosił; tekst, który
  ta platforma i tak już wyciągnęła, jest tą połową, którą shell faktycznie umie
  przeczytać.
- **Ten sam plik jest zapisywany raz.** Ścieżka jest wyprowadzana z id
  `ChatFile`, więc ponowne załączenie go w piątej turze rozwiązuje się do
  ścieżki, którą już ma — upload kosztuje jeden zapis, a nie jeden na turę przez
  resztę rozmowy.
- **Nazwa pliku nie jest zaufana.** `../../etc/passwd` staje się `etc_passwd`;
  dwa pliki o nazwie `report.csv` nie mogą się nawzajem nadpisać.

Plik, którego nie da się zapisać — pełny workspace — wraca na ścieżkę inline,
zamiast znikać, a plik, którego magazyn plików nie umie wczytać, jest pomijany,
zamiast wywracać turę: człowiek zadał pytanie, a odpowiedź bez załącznika jest
lepsza niż brak odpowiedzi.

Routing dzieje się w `app/services/attachments.py`, wołanym z runnera czatu,
a nie z każdej powierzchni. Musi tam być: to, dokąd trafia plik, zależy od tego,
czy agent ma workspace, a o tym decyduje `prepare`, który nie zdążył się wykonać,
gdy powierzchnia składa swój prompt.

### Kto czyta załącznik { #who-reads-an-attachment }

PDF, plik Word, arkusz, prezentację, plik OpenDocument albo e-mail dołączony w
czacie zamienia na tekst **czytnik**. Wybiera go organizacja w swoich
ustawieniach (*Czytanie załączników czatu*, `attachment_reader` w
`PATCH /orgs/{id}`, co wymaga `org:settings` i trafia do audytu jako
`organization.attachment_reader_changed`):

| Czytnik | Co dzieje się przy przesłaniu |
|---|---|
| Wbudowany (`builtin`, domyślny) | Czytniki z tabeli powyżej, w trakcie przesłania: PyMuPDF dla PDF, `python-docx` dla Worda i tak dalej. |
| Połączenie parsera (`connection`) | Połączenie usługi *Parser dokumentów* czyta plik w zadaniu w tle: Docling Serve, [model wizyjny](#vision-model-options) albo [serwer Markdown](#markdown-http). Przesłanie odpowiada od razu z `read_status: pending`. |
| Brak (`none`) | Nic go nie czyta. Plik jest zapisywany i trafia do agenta jako plik. |

Agent może wybrać inaczej w swoim specu (`attachment_reader`, w **Budowa** (Build) →
*Czytanie załączników czatu*): agent od skanów na modelu wizyjnym, agent
programistyczny na braku czytnika. Pominięte pole oznacza wybór organizacji.
Wskazane tam połączenie jest sprawdzane przy publikacji agenta i odrzucane już
wtedy, gdy organizacja nie może z niego korzystać, a nie przy pierwszym
przesłaniu. Konsola przesyła plik dla agenta, do którego pisze
(`POST /files/upload?agent_id=`), więc plik jest czytany tak, jak czyta ten
agent; przesłanie bez agenta używa czytnika organizacji.

Wskazanie nowego połączenia z kluczem wymaga `connections:view`, przy publikacji
i przy testowaniu szkicu, tak jak w kolekcji; połączenie, którym czyta już
opublikowana wersja, pozostaje dostępne dla każdego, kto edytuje agenta.
Ta sama zasada dotyczy czytnika organizacji: wybranie tam połączenia z kluczem
też wymaga `connections:view`, chyba że już jest czytnikiem organizacji.

Kanał zapisuje pliki wiadomości, zanim wie, który agent odpowie, więc gdy czytnikiem
organizacji jest połączenie, plik z kanału jest zapisywany nieprzeczytany i
czytany na turę tak, jak czyta agent tej tury.

Połączenie dostaje tylko to, co potrafi przeczytać. Arkusz nie ma stron, które
model wizyjny mógłby narysować, więc czyta go czytnik wbudowany; tak samo format,
którego Docling Serve nie przyjmuje. Połączenie usunięte, wstrzymane albo
zmienione na inny rodzaj nie jest po cichu zastępowane: odczyt kończy się błędem,
który je nazywa.

**Czekanie na odczyt.** Odpowiedź przesłania i `GET /files/{id}/info` niosą
`read_status`: `ready`, `pending` w trakcie zadania, `failed` z powodem w
`read_error` albo `unread` dla czytnika *brak*. Klucz API odpytuje go z
uprawnieniem `agents:run`, tym samym co przy przesłaniu, i widzi tylko własne
pliki. Konsola pokazuje *Czytam…* na
kafelku pliku i wstrzymuje Wyślij, aż wszystkie pliki zostaną przeczytane. Tura,
która przychodzi, gdy plik jest jeszcze `pending` (z API, kanału albo widżetu),
czeka na niego do `CHAT_ATTACHMENT_READ_WAIT_SECONDS`, a potem idzie dalej: model
dowiaduje się, że tekst jest jeszcze czytany. Gdy odczyt skończy się później,
historia kolejnych tur niesie przy tamtej wiadomości jego tekst albo powód, dla
którego go nie odczytano, więc pliku nie trzeba wysyłać ponownie. Nieudany odczyt jest opisany tak
samo, z powodem, a plik, którego nic nie czytało, jest nazwany jako
nieprzeczytany. Połączenie czyta najwyżej `CHAT_ATTACHMENT_READ_MAX_PAGES` stron w
czasie `CHAT_ATTACHMENT_READ_TIMEOUT_SECONDS`; awaria jest ponawiana raz, odmowa
dokumentu jest ostateczna.

**Agenci, którzy otwierają oryginały.** Agent z workspace'em, którego środowisko
samo czyta dokument, dostaje plik i nigdy nie czeka na czytnik wbudowany. Jego
podgląd to krótki podgląd wbudowany. Tekst z połączenia parsera, jeśli jest,
trafia obok pliku jako jego tekstowy towarzysz (ta sama zasada co
[`skip_document_text_companions`](reference/spec.md)), bo odczyt skanu przez
model wizyjny jest lepszy niż to, co środowisko wyciągnie z warstwy tekstowej.

Jeśli agent późniejszej tury czyta inaczej niż ten, dla którego plik przesłano,
plik jest na tę turę czytany ponownie nowym czytnikiem.

Znaki NUL są usuwane z wyodrębnionego tekstu przed zapisem, aby PostgreSQL mógł
przyjąć przesłany plik. Oryginalne bajty pozostają bez zmian. Wbudowany czytnik czyta ligatury złożone w druku jako ich litery (`ﬂoor` jako
`floor`), tak samo jak baza wiedzy, plik odczytany z połączonego konta i krok
dokumentu w workflow.

Zmiennej `CHAT_PDF_PARSER`, która kiedyś wybierała między trzema parserami, już
nie ma. Obie alternatywy były opakowane w `except Exception: return
self._parse_pdf_pymupdf(data)`, więc wdrożenie ustawiające ją na `llamaparse`
albo `liteparse` i tak po cichu używało PyMuPDF — a gałąź LiteParse nie mogła
zadziałać w ogóle, bo wołała metodę `parse_async`, której binding nie definiuje.

### Limity rozmiaru { #size-limits }

Podłączony kontener sandboxd przyjmuje pliki powyżej 100 MiB w częściach po 8 MiB. Zostaw kartę otwartą. Przeglądarka pokazuje postęp, a kontener udostępnia plik dopiero po odebraniu ostatniej części. Plik musi się zmieścić w pozostałym limicie projektu lub czatu. Jeśli nazwa jest zajęta, wybierz inną.

Jeśli podczas przesyłania wygaśnie token dostępu, konsola odświeży sesję i jeden raz wyśle ponownie tylko odrzuconą część. Zamknięcie karty lub wylogowanie przerywa transfer.

Na czacie projektu potwierdź udostępnienie pliku w projekcie. Na osobnym czacie najpierw rozpocznij rozmowę z własnym środowiskiem sandboxd. W szkicu wiadomości pojawi się ścieżka. Usunięcie ścieżki lub pliku w powłoce nie zwraca limitu czatu. Duże pliki przetwarzaj w kontenerze. Zwykłe załączniki, import do bazy wiedzy, podgląd i pobieranie mają osobne ograniczenia.

!!! warning "Dwa sufity, a przeglądarka ma własną kopię jednego z nich"

    Załącznik w czacie jest odrzucany przez `CHAT_MAX_UPLOAD_SIZE_MB` (100 MiB);
    dokument bazy wiedzy przez `MAX_UPLOAD_SIZE_MB` (100 MiB). Kontener frontendu
    czyta w czasie działania tę samą zmienną `CHAT_MAX_UPLOAD_SIZE_MB`, więc daj
    obu kontenerom jedną wartość: za wysoka po stronie przeglądarki i pole edycji
    przyjmuje plik, który API odrzuca, za niska i odrzuca taki, który API by
    przyjęło.

- Maksymalny rozmiar załącznika: `CHAT_MAX_UPLOAD_SIZE_MB` (domyślnie: **100 MiB**).
  To jest własny limit tej sekcji — załącznik w czacie jest odrzucany przez tę
  liczbę, a nie przez `MAX_UPLOAD_SIZE_MB` bazy wiedzy, i są to dwa
  osobne ustawienia, bo załącznik do agenta bez workspace'u jest wklejany
  w całości do promptu, a dokument bazy wiedzy jest dzielony na chunki
  i embedowany.
- Dokument bazy wiedzy jest ograniczany zamiast tego przez `MAX_UPLOAD_SIZE_MB`
  (domyślnie: **100 MiB**).
- Całe ciało requestu ma sufit powyżej obu, na poziomie większego z nich plus
  zapas na multipart, więc podniesienie któregokolwiek sufitu podnosi i ten.
- Limit jest egzekwowany po stronie serwera, po odczytaniu zawartości pliku.
  Własne sprawdzenie przeglądarki czyta tę samą zmienną
  `CHAT_MAX_UPLOAD_SIZE_MB` ze środowiska kontenera frontendu, więc oba kontenery
  powinny dostać jedną wartość: za wysoka i pole edycji przyjmuje plik, który API
  odrzuca, za niska i odrzuca taki, który API by przyjęło.

### Przechowywanie { #storage }

Każdy wgrany plik — załącznik z czatu, avatar, znak wdrożenia, oryginał dokumentu
bazy wiedzy — przechodzi przez jeden backend magazynu, wybrany przez
`FILE_STORAGE_BACKEND` w czasie wdrożenia i nigdy per organizacja. Niezależnie od
backendu wiersz zapisuje tę samą **ścieżkę magazynu**: `{owner}/{uuid}_{filename}`.

`local`, domyślny, zapisuje je pod `MEDIA_DIR`:

```
media/
  {user_id}/
    a1b2c3d4e5f6_document.pdf
    f6e5d4c3b2a1_screenshot.png
    ...
```

`s3` zapisuje te same ścieżki jako klucze obiektów w buckecie zgodnym z S3, pod
`FILE_STORAGE_S3_PREFIX`, i prosi magazyn o zaszyfrowanie każdego z nich —
domyślnie SSE-S3, a SSE-KMS kluczem, który nazywa wdrożenie. Ustawienia znajdziesz
w [konfiguracji](configuration.md#uploaded-files-at-rest).

Ingest bazy wiedzy przy lokalnym storage nadal wymaga współdzielenia
`MEDIA_DIR/_rag_tmp` przez API i worker. Przy S3 każde wykonanie workera pobiera
własny zapisany obiekt i usuwa kopię tymczasową po zakończeniu, błędzie parsera
lub anulowaniu. Pody nie współdzielą dysku tymczasowego API; zobacz
[wdrożenie Kubernetes](kubernetes.md). Zabite dziecko może pozostawić kopię do
momentu wymiany poda.

!!! info "Który backend uruchomić i czego każdy od Ciebie wymaga"

    Lokalny jest uczciwą odpowiedzią dla jednego hosta: zaszyfruj wolumen, a pliki
    są chronione tak jak dysk. Przestaje nią być przy drugiej replice API — dwa
    kontenery, dwa dyski, a plik wgrany do jednego jest 404 na drugim — oraz gdy
    klient chce mieć pliki pod kluczem, który kontroluje.

    Zmiana backendu nie przenosi tego, co trzyma już ten drugi, i nic tego tutaj
    nie migruje. To decyzja podejmowana przy stawianiu wdrożenia; późniejsza zmiana
    wymaga ręcznego skopiowania plików, a ścieżki są po obu stronach takie same,
    więc kopia wystarczy.

    Workspace'y agentów nie są w żadnym z backendów. Workspace `state` żyje w tej
    bazie danych, a `docker` w magazynie hosta sandboksa, więc storage obiektowy
    nie zmienia tego, gdzie są — zobacz [sandbox](sandbox.md).

`agenticos cmd doctor` wypisuje, którego backendu używa działające wdrożenie
i czy szyfrowanie jest włączone.

### Załączniki poczty w workflow { #mail-attachments-in-a-workflow }

[Workflow](workflows.md#from-an-email) uruchomiony wiadomością z Gmaila lub Outlooka
zapisuje jej załączniki jako pliki tego runa, wewnątrz runa, a nigdy w pollu, który
czytał skrzynkę. Obowiązuje je lista dozwolonych typów plików i limit rozmiaru
uploadu czatu: z załączników podanych przez skrzynkę brane jest pod uwagę tylko
pierwsze 10 na wiadomość, oraz 25 MiB na wiadomość. Pominięty załącznik jest
wypisany z powodem, a testowy run niczego nie pobiera.

`.zip` albo `.tar.gz` jest
pomijany jako `type_not_allowed`: czat sprawdza archiwum element po elemencie,
zanim je rozpakuje (zob. [Archiwa](#archives)), a archiwum, które dostaje workflow,
nie sprawdza nic.

Plik HTML w workflow, na przykład zapisaną stronę albo załącznik, czyta
[`html.parse`](reference/workflow-nodes.md#html-parse), a nie `text.extract`, który
czyta dokumenty i oddałby znaczniki jako tekst.

### Model ChatFile { #chatfile-model }

Model bazodanowy `ChatFile` śledzi wgrane pliki:

| Pole | Typ | Opis |
|-------|------|-------------|
| `id` | UUID | Klucz główny |
| `user_id` | UUID/FK | Właściciel (używany do kontroli dostępu) |
| `filename` | String | Oryginalna nazwa pliku |
| `mime_type` | String | Rozpoznany (kanoniczny) typ MIME — `.tiff` z `application/octet-stream` jest zapisywany jako `image/tiff`, więc ścieżka pobierania i konwersji inline czyta jedno wiarygodne pole. Wiersze wgrane przed FA-013 zachowują swój zadeklarowany typ; czytelnicy tolerują oba. |
| `size` | Integer | Rozmiar pliku w bajtach |
| `storage_path` | String | Ścieżka względna w magazynie |
| `organizational_unit` | Do której części organizacji należy ten dokument — z wgrania albo odziedziczone ze źródła synchronizacji. `null`, gdy nikt go nie przypisał |
| `file_type` | String | Sklasyfikowany typ: `image`, `pdf`, `docx`, `spreadsheet`, `document`, `presentation`, `email`, `text` |
| `parsed_content` | Text | Wyciągnięta treść tekstowa (NULL dla obrazów) |
| `message_id` | UUID/FK | Powiązany komunikat (ustawiany przy wysłaniu komunikatu) |
| `created_at` | DateTime | Znacznik czasu uploadu |

### Własność i dostęp { #ownership-access }

- Tylko właściciel pliku może pobrać swoje pliki (`GET /files/{id}`).
- Metoda `FileUploadService.get_user_file()` porównuje `chat_file.user_id` z ID
  użytkownika wykonującego request. Przy niezgodności zwraca `NotFoundError`.
- **Własność jest całą regułą i nic jej nie poszerza.** Żadne uprawnienie, żadna
  rola w organizacji i żaden grant nie sięgnie przez to API po plik czatu innej
  osoby — inaczej niż w przypadku kolekcji, którą grant może otworzyć.
  Porównanie idzie po `user_id` i nie ma drugiej gałęzi, która mieściłaby
  szerszy przypadek.
- **Krok wiązania przyjmuje tę samą regułę.** Komunikat załącza wyłącznie własne
  *niepowiązane* pliki nadawcy: id wskazujące plik innego użytkownika albo plik
  już przypięty do komunikatu jest odrzucane, a nie po cichu stosowane — więc
  tura nie może ani wyrenderować cudzej nazwy pliku, ani zerwać załącznika
  z komunikatu, na którym już wisi.

## Ingestia dokumentów RAG { #rag-document-ingestion }

W zakładce **Dokumenty** otwórz menu nazwy, parsera lub statusu, aby filtrować lub sortować całą bazę wiedzy. Możesz połączyć fragment nazwy z parserem i statusem. Filtr **Brak opisów obrazów** pokazuje ukończone pliki z obrazami do ponownego opisania. Ponowne wybranie tego samego kierunku sortowania przywraca kolejność od najnowszego pliku.

W widoku [Aktywność → Uruchomienia → RAG i podsumowania](console.md#activity) jedna paczka fragmentów wysłana do modelu embeddingów to jedno żądanie. Każdy opis obrazu i każda strona wysłana do parsera wizyjnego mają własny wpis. Odczyt zapisanego opisu nie wywołuje modelu. Aktywność pokazuje zużycie, jeśli dostawca je raportuje. Rozliczenia nadal korzystają z zapisów uruchomień i indeksowania.

Kiedy dokumenty są wciągane do bazy wiedzy RAG (przez CLI albo API),
parsowaniem, dzieleniem na chunki i embedowaniem zajmuje się inny pipeline.

### Przebieg ingestii { #ingestion-flow }

```mermaid
flowchart TD
    I["Input<br/>a path (CLI) or an upload (API)"] --> P["Parse<br/><code>DocumentProcessor</code> picks a parser by type"]
    P --> C["Chunk<br/>size, overlap and strategy are configurable"]
    C --> E["Embed<br/>through the collection's provider"]
    E --> S["Store<br/>vectors in <code>rag_&lt;collection&gt;</code>"]
    S --> T["Track<br/>a <code>RAGDocument</code> row carries the status"]
```

!!! note "Przez API kolejność jest odwrotna"

    Wiersz `RAGDocument` zapisywany jest **najpierw**, a cztery środkowe kroki
    wykonują się w zadaniu w tle z własną sesją - dlatego upload odpowiada
    `202 {"status": "processing"}`, zamiast czekać.

Równoległe pierwsze zapisy do tej samej kolekcji czekają na utworzenie jej
tabeli i indeksów w jednej transakcji. Jeśli tworzenie się nie powiedzie,
transakcja jest wycofywana, a oczekujący zapis może utworzyć tabelę.

Są dwa adresy, pod które może trafić upload —
`POST /rag/collections/{name}/ingest` i `POST /kb/{kb_id}/documents` — i oba
odpowiadają **202** tym samym `RAGIngestResponse`, każdym jego polem, łącznie
z `"document_id": null`. Id dokumentu w magazynie wektorów nie istnieje, dopóki
worker go nie zaindeksuje.

Jeden z tych dwóch pomijał kiedyś ten klucz, zamiast wysyłać go jako null, więc
klient normalizujący odpowiedź dostawał z każdego inny kształt
([#560](https://github.com/vstorm-co/agenticos/issues/560)).

**Czekaj na `complete`, nie na wektory.** `GET /rag/collections/{name}/info`
wylicza `indexing_status` ze śledzonych dokumentów kolekcji: `indexing`, dopóki
którykolwiek z nich ma status `processing` - czeka w kolejce albo jest w
trakcie ingestii - i `complete`, gdy żaden go nie ma. `processing_count`,
`indexed_count` i `failed_count` mówią, ile dokumentów jest w każdym stanie.
Dokument z błędem jest w stanie końcowym, więc nie trzyma kolekcji w
`indexing`; widać go w `failed_count`. Pole było kiedyś stałą `complete`, a
`total_vectors` rośnie, gdy worker przerabia partię, więc skrypt czekający na
którekolwiek z nich odpytywał w połowie zbudowaną kolekcję
([#2486](https://github.com/vstorm-co/agenticos/issues/2486)).
`GET /kb/{kb_id}/ingestion` odpowiada na to samo dla jednej bazy wiedzy i
liczy dokumenty, które wyświetla jej strona, a nie wszystko pod nazwą jej
kolekcji, którą może współdzielić inna baza; strona bazy wiedzy pokazuje ten
stan obok liczby dokumentów. Dokument, który utknie w `processing`, trzyma obie
odpowiedzi w `indexing`, dopóki nie zostanie usunięty albo, w przypadku
dokumentu synchronizowanego, dopóki jego źródło nie zsynchronizuje się ponownie.

!!! danger "Zadanie startuje po zatwierdzeniu transakcji requestu"

    Jest przekazywane przez `spawn_after_commit`, a **nie** `spawn`, i startuje je
    sama sesja, kiedy wiersz jest już trwały.

    Rozesłane wcześniej szukałoby dokumentu po id, nic by nie znalazło i by się
    zatrzymało — zostawiając upload, który już potwierdziło, w stanie
    `processing` na zawsze
    ([#417](https://github.com/vstorm-co/agenticos/issues/417)).

To samo dotyczy synchronizacji: wiersz `SyncLog` istnieje, zanim powstanie jego
flow. Zobacz
[Rozsyłanie pracy w tle z requestu](architecture.md#dispatching-background-work-from-a-request).

**Każdy flow buduje własny engine do magazynu wektorów i likwiduje go razem
z pracą tego flow.**

**Jedna pętla jest właścicielem pul procesu, a wszystko inne łączy się bez
puli.** Lifespan API zajmuje je przy starcie: obsługuje każdy request i
likwiduje je przy zamknięciu, więc to jedyna pętla, której połączenia mogą
cache'ować. Worker zajmuje je tak samo dla swojej jednej pętli, a każdy proces
potomny ingestii dla własnej. Poza pętlą-właścicielem `get_db_context` zachowuje
się jak `get_worker_db_context` — bezpulowy `worker_engine` procesu, osobne
połączenie na każdą sesję, zamykane na końcu — bo sięga się po niego z pętli kanałów oraz z resolvera
embeddingów agenta, każdy na własnej pętli
([#1079](https://github.com/vstorm-co/agenticos/issues/1079)).

Wyszukiwanie w wiedzy przez agenta trzyma się tej samej reguły dla swojego
magazynu wektorów: magazyn procesu na pętli właścicielskiej, a wszędzie indziej
`agent_vector_engine` — bez puli. To jedyny wywołujący wektory, który nie może
wiedzieć, na której pętli jest, a jego magazyn retrieval jest cache'owany na całe
życie procesu, więc magazyn z pulą współdzielony między dwiema pętlami w jednym
workerze podaje drugiej połączenie otwarte przez pierwszą. Zachowanie puli dla
API jest tym, co to ogranicza: `NullPool` otwiera połączenie na każde pobranie
i niczego nie limituje, podczas gdy pula kolejkuje przy
`DB_POOL_SIZE + DB_MAX_OVERFLOW`.

### Parsowanie przed indeksowaniem { #parse-before-indexing }

Pliki dodane na stronie bazy wiedzy są najpierw zapisywane i otwierają się w
podglądzie przesyłania. **Parsuj** uruchamia parser i podział kolekcji bez
tworzenia embeddingów, a podgląd pokazuje każdy plik obok tego, czym się stał,
chunk po ponumerowanym chunku. **Indeksuj** wysyła paczkę dalej; zamknięcie
podglądu zostawia pliki zapisane, do zaindeksowania później z listy dokumentów.

Dokument otwarty z listy otwiera to samo okno dla tego jednego pliku, więc plik
wygląda tak samo przed zaindeksowaniem i po nim: zaindeksowany dokument pokazuje
chunki z indeksu obok oryginału, a przycisk **JSON** same rekordy; zapisany plik
można tam nadal sparsować i zaindeksować. Sparsowany tekst zaimportowany bez
pliku pokazuje tylko tekst i jego rekordy.

Zakładka **Szukaj** bazy wiedzy zadaje jej pytanie tak, jak przeszukuje ją
podpięty agent: dziesięć najbliższych chunków, każdy z plikiem, stroną i
wynikiem, a słowa z zapytania są zaznaczone. Kliknięcie pliku wyniku otwiera
ten dokument.

Oryginał PDF-a jest pokazany jako jego strony, rysowane przez API, a nie w
przeglądarkowym podglądzie PDF, więc obie strony przewijają się razem:
przewinięcie jednej pokazuje w drugiej to samo miejsce tej samej strony. Każdy
obraz znaleziony przez parser jest obramowany na swojej stronie: przerywaną
ramką z zegarem, gdy model opisze go przy indeksowaniu, i szarą, gdy jest za
mały, by go odczytać. Zeskanowana strona, którą OCR PyMuPDF zostawia modelowi,
jest obramowana w całości.

Podgląd niczego nie wysyła do modelu, więc wybór modelu, który nie czyta
obrazów, nie zatrzymuje parsowania. W miejscu, gdzie trafi opis obrazu,
sparsowany tekst pokazuje obraz wycięty ze strony i model, który go opisze, a
notka nad tekstem podaje, ile obrazów i zeskanowanych stron czeka na
indeksowanie. Obrazy, o których nie wspomina żaden chunk, są wypisane nad swoją
stroną razem z powodem. Gdy kolekcja nie opisuje obrazów, podgląd to mówi i
każdemu, kto może edytować kolekcję, oferuje **Otwórz ustawienia**.

Przez API `POST /kb/{kb_id}/documents?index=false` zapisuje plik ze statusem
`stored` i niczego nie kolejkuje. `POST /rag/documents/{doc_id}/parse`
odpowiada 202 i kolejkuje zadanie `parse-document`, które zapisuje migawkę
sparsowanego tekstu serwowaną przez `GET /kb/{kb_id}/documents/{doc_id}/parsed`.
Pole `parse_state` dokumentu ma wartość `parsing`, `parsed` albo `failed`;
`GET /kb/{kb_id}/documents/{doc_id}` zwraca ten jeden wiersz do odpytywania.
`POST /rag/documents/{doc_id}/retry` go indeksuje.

Migawka sparsowanego tekstu zawiera też `describes_pictures`, `image_model` i
`pictures`: każdy obraz znaleziony przy parsowaniu, z jego stroną, prostokątem
na stronie i `fate`: `pending` dla obrazu, który model odczyta przy indeksowaniu
dokumentu, `too_small` dla zbyt małego, by go odczytać. `scan` oznacza całą
stronę bez warstwy tekstu, zostawioną OCR modelu. Strony PDF-a wraz z ich
rozmiarami wypisuje `GET /kb/{kb_id}/documents/{doc_id}/pages`, a
`GET /kb/{kb_id}/documents/{doc_id}/pages/{page_num}?width=` zwraca jedną stronę jako
JPEG o szerokości od 200 do 2000 pikseli.

Indeksowanie parsuje plik ponownie i dopiero wtedy obrazy i zeskanowane strony
trafiają do modelu kolekcji. LlamaParse i Docling naliczają opłatę za oba
parsowania. Chunki podglądu trzymają miejsce obrazu zamiast jego opisu, więc
chunki zapisane przy indeksowaniu mogą być pocięte w innych miejscach.

### Obsługiwane formaty { #supported-formats }

`.txt` i `.md` czyta wbudowany czytnik tekstu niezależnie od tego, jaki parser
ma kolekcja. Każdy inny format trafia do parsera kolekcji, a zestaw idzie za nim.
`.docx` trafia do parsera, gdy ten czyta Worda, a w przeciwnym razie do
wbudowanego czytnika Worda, który zachowuje nagłówki, tabele (jako tabele
markdown) i hiperłącza do adresów internetowych (jako linki markdown) w kolejności
dokumentu:

| Parser | Czyta dodatkowo | Wymaga |
|--------|-----------|-------|
| PyMuPDF | `.pdf`; `.docx` przez wbudowany czytnik Worda | niczego |
| LiteParse | `.pdf`, `.docx`; obrazy (`.png`, `.jpg`, `.tiff`, `.svg`, …); formaty biurowe (`.xlsx`, `.pptx`, `.odt`, `.csv`, `.rtf`, …) | LibreOffice **dla `.docx` i pozostałych formatów biurowych** — obrazy są konwertowane natywnie |
| LlamaParse | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.rtf`, `.epub`, `.html`, obrazy | Klucz LlamaParse w vaulcie organizacji, wskazany przez kolekcję (`llamaparse_secret_id`). Nie ma klucza na poziomie wdrożenia |
| Docling | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.html`, `.htm`, `.csv`; obrazy (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.bmp`, `.webp`) | Docling Serve zarejestrowany jako połączenie usługi, wskazany przez kolekcję (`parser_connection_id`) |
| Model wizyjny | `.pdf`; obrazy (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.bmp`, `.tif`, `.tiff`); stronicowane formaty biurowe (`.docx`, `.pptx`, `.odt`, `.odp`, …) po zamianie na PDF przez LibreOffice | Model wizyjny za API zgodnym z OpenAI, zarejestrowany jako połączenie usługi i wskazany przez kolekcję |
| Serwer Markdown | Formaty Doclinga, stronicowane formaty biurowe, `.xls`, `.ods`, `.gif`, `.epub`; serwer odrzuca to, czego nie czyta | Serwer zgodny z [kontraktem Markdown](#markdown-http), zarejestrowany jako połączenie usługi i wskazany przez kolekcję |

Plik `.docx`, `.pptx` lub `.xlsx` jest sprawdzany pod kątem zbyt dużego lub
uszkodzonego archiwum, zanim dostanie go jakikolwiek parser, według limitów archiwów czatu
(`CHAT_ARCHIVE_MAX_MEMBERS`, `CHAT_ARCHIVE_MEMBER_MAX_BYTES`,
`CHAT_ARCHIVE_TOTAL_MAX_BYTES`). Bardzo duży `.pptx` lub `.xlsx` ponad te limity
jest teraz odrzucany przy parsowaniu także w LiteParse i LlamaParse.

Dockerfile backendu instaluje LibreOffice i Tesseract, więc formaty biurowe i OCR
działają w kontenerze od razu. Przy backendzie uruchomionym poza Dockerem upload
pliku biurowego do kolekcji z LiteParse jest odrzucany komunikatem wskazującym
LibreOffice, zamiast wysypywać się w trakcie konwersji.

`GET /api/v1/rag/supported-formats?parser=liteparse` odpowiada dla jednego
parsera. Te zestawy to jest to, co `DocumentProcessor` faktycznie umie
poprowadzić — przypięte przez `backend/tests/test_supported_formats.py`, bo
kiedyś były aspiracyjne: `.xlsx` był przyjmowany, zapisywany, dostawał wiersz
dokumentu i był rozsyłany, a potem umierał w workerze jako „Unsupported file
type”.

### Wybór parsera (RAG) { #parser-selection-rag }

Per kolekcja, na `/rag`, z możliwością nadpisania per upload — nie przez zmienną
środowiskową. Przechowywany w `knowledge_bases.ingestion_config`.

| Parser | Najlepszy do |
|--------|----------|
| PyMuPDF (domyślny) | Szybkie przetwarzanie lokalne, dokumenty z dużą ilością tekstu |
| LiteParse | Lokalny, bez klucza, świadomy układu; czyta formaty biurowe i obrazy; wyjście w markdownie |
| LlamaParse | Złożone układy i skanowane PDF-y; chmura, rozliczana za stronę |
| Docling | Układ, tabele i strony zachowane wiernie, z OCR, na Docling Serve, który prowadzisz sam; czyta też Word, Excel, PowerPoint, HTML i obrazy |
| Model wizyjny | Skany, pismo odręczne, prace w dwóch kolumnach i PDF-y z zepsutą warstwą tekstową: model taki jak dots.ocr, olmOCR albo Qwen-VL czyta każdą stronę jak obraz |
| Serwer Markdown | Parser, który już prowadzisz (MinerU, Marker, własny), za jednym małym kontraktem |

### Opcje PyMuPDF { #pymupdf-options }

| Ustawienie | Domyślnie | Opis |
|---------|---------|-------|
| `pymupdf_output_format` | `markdown` | `markdown` zapisuje każdą tabelę jako tabelę markdown w miejscu, w którym leży na stronie: jej pierwszy wiersz jest nagłówkiem, a linie wewnątrz komórki są łączone przez `<br>`; linia zwykłego tekstu, która wyglądałaby jak markdown (`# 3`, `1. Step`, `- note`, początkowy `\|`), jest poprzedzana ukośnikiem wstecznym. `text` zachowuje wcześniejsze wyjście: tylko bloki tekstu, bez tabel. |
| `pymupdf_remove_headers_footers` | `true` | Usuwa powtarzające się nagłówki i stopki według reguły poniżej. `false` zostawia każdą linię. |

Kolekcja utworzona przed pojawieniem się tego ustawienia przy następnym wciąganiu
czyta `markdown`. Wybierz `text`, aby zachować poprzednie wyjście. PyMuPDF znajduje
tylko tabele z liniami; tabela bez obramowań zostaje tekstem, a jego wyszukiwarka
tabel potrafi scalić wiersz nagłówka albo zawinięty wiersz w jedną komórkę.
Komórka wypełniona tym samym kolorem dwa razy, tak jak Word eksportuje cieniowaną
komórkę, jest szukana jako jedna komórka, więc jej wypełnienie nie dodaje kolumn.
Tabela zapisuje każdy znak ze swoich komórek raz: blok tekstu, który biegnie przez
dwie tabele, zachowuje tylko swoje wiersze spoza ich komórek, umieszczone przed
pierwszą tabelą poniżej nich, a w przeciwnym razie po ostatniej.

Powtarzające się nagłówki i stopki PyMuPDF i LiteParse znajdują tak samo, linia po
linii, w dokumentach od trzech stron. Linia jest kandydatem, gdy zaczyna się w
górnych lub dolnych 15% swojej strony. Linie są tą samą powtarzającą się linią, gdy
ich tekst jest równy albo różni się tylko numerem tej strony: etykietą strony, którą
deklaruje PDF, a w przeciwnym razie pozycją strony plus jedno stałe przesunięcie.
Dlatego `Spring Forum 2026 – page 3` się powtarza, a `Day 1 – 13 May` nad `Day 2 –
14 May` nie, bo zmieniają się dwie liczby. Linia się powtarza, gdy jest na co
najmniej 70% stron z tekstem albo stron nieparzystych lub parzystych, dla
naprzemiennych nagłówków książki.

Na każdej stronie powtarzające się linie są zdejmowane od krawędzi do środka, a
pierwsza linia należąca do samej strony to zatrzymuje, więc linia sekcji powtarzana
pod nagłówkiem zmieniającym się co stronę zostaje. Pierwsza strona, na której jest
powtarzająca się linia, ją zachowuje, więc nazwa, którą niesie tylko nagłówek,
zostaje w dokumencie raz; linia będąca samym numerem strony znika ze wszystkich
stron.

PyMuPDF zostawia obróconą stronę bez zmian; LiteParse czyta ją tak, jak się ją
widzi, i reguła działa. Linia LiteParse jest usuwana tylko tam, gdzie słowo w słowo
pasuje do początku lub końca strony; w przeciwnym razie zostaje.

#### Co PyMuPDF czyta z tekstu strony { #what-pymupdf-reads-from-a-pages-text }

PyMuPDF zapisuje strukturę, którą PDF deklaruje o swoim tekście, nigdy strukturę
zgadywaną z wyglądu tekstu:

- **Nagłówki** (tylko `markdown`) pochodzą z tego, co PDF mówi o sobie. PDF
  otagowany, jaki eksportują Word, LibreOffice i Chrome, wskazuje swoje nagłówki w
  drzewie struktury (`H1` do `H6`), a te linie stają się nagłówkami na swoim
  poziomie. PDF, którego drzewo nie wskazuje żadnego nagłówka, korzysta z
  konspektu, czyli zakładek: wpis staje się nagłówkiem `#` na swoim poziomie, na
  linii, którą wskazuje, gdy ta linia zawiera tytuł wpisu. PDF bez jednego i
  drugiego nie dostaje nagłówków; rozmiar czcionki nie służy do ich zgadywania.
- **Wyróżnienia** (tylko `markdown`): pogrubienie i kursywa są zapisywane jako
  `**pogrubienie**` i `*kursywa*`, a tekst pod adnotacją wyróżnienia jako
  `==wyróżnienie==`.
- **Kolor** (tylko `markdown`): tekst wydrukowany wyraźną czerwienią lub
  pomarańczem jest ostrzeżeniem, `**⚠ Contains peanuts**`. Tekst niebieski, szary
  i blady nim nie jest, więc niebieskie nagłówki Worda zostają bez zmian. Jasny,
  wyraźnie kolorowy prostokąt wypełniony za linią, jak rysują wyróżnienie Pages i
  znacznik `<mark>` strony internetowej, to `==wyróżnienie==`; zacieniony akapit
  lub blok kodu jest wyższy niż linia i nim nie jest, a zacienione komórki tabeli
  zostają przy tabeli.
- **Listy**: linia zaczynająca się od znaku punktora albo z małym kołem, okręgiem
  lub kwadratem narysowanym tuż przed nią, jak listę drukuje Chrome, jest elementem
  listy, `- ` w `markdown` i `• ` w `text`. Dotyczy to też litery `o` w czcionce
  Courier, którą Word oznacza drugi poziom, oraz punktorów Wingdings i Symbol,
  których używa niżej, niezależnie od tego, czy punktor stoi osobno, czy w tej samej
  linii co tekst. Linie numerowane `1.` albo `1)` są listą numerowaną, gdy strona
  numeruje linię o jeden wcześniej albo później w tej samej kolumnie; pojedyncza
  linia, która tylko zaczyna się od liczby, zostaje tekstem. Element, którego
  punktor albo numer stoi dalej w prawo niż element powyżej, jest pod nim
  zagnieżdżony, z wcięciem równym szerokości znacznika rodzica; linia innego tekstu
  między dwiema listami zaczyna poziomy od nowa. Narysowane punktory są czytane tam,
  gdzie czytane są rysunki strony: w wyjściu `markdown` albo z włączonymi obrazami.
- **Przypisy**: przypis, do którego prowadzi link z odwołania, trafia zaraz za
  akapit, który go cytuje, jako `[^1]` i `[^1]: treść` w `markdown` oraz `[1]` w
  `text`. Eksporty z Worda nie mają takich linków, więc ich przypisy zostają na
  miejscu.
- **Czcionki Symbol**: tekst złożony w Symbol lub OpenSymbol, na przykład greckie
  litery i µ zapisane przez Word lub LibreOffice, czyta się jako znaki widoczne na
  stronie zamiast liter łacińskich lub nieczytelnych kodów.
- **Ligatury** czyta się jako ich litery: `ﬂoor` to `floor`, a `Konﬁguration` to
  `Konfiguration`, więc wyszukiwanie słowa je znajduje. `ß`, umlauty i `œ` są
  literami, nie ligaturami, i zostają.
- **Tekst narysowany dwa razy** w tym samym miejscu, jak niektóre narzędzia
  udają pogrubienie albo cień, czyta się raz. Te same słowa w innym miejscu strony
  zostają.
- **Znaki niewidoczne**: spacje o zerowej szerokości, łączniki słów, znaczniki
  kolejności bajtów i miękkie dywizy wewnątrz słowa są pomijane, więc słowo
  znajduje się tak, jak się je wpisuje. Łączniki i rozłączniki zerowej szerokości
  zostają, bo zapisuje się nimi perski i emoji. Spacja, która nie przesuwa pozycji
  pisania, tak jak niektóre programy rysują w PDF spację zerowej szerokości,
  również nie rozdziela słowa.
- **Przenoszenie wyrazów**: słowo, które skład podzielił na końcu linii dywizem
  (U+2010, jak drukują Chrome i Word) albo miękkim dywizem, znów jest jednym
  słowem, gdy następna linia zaczyna się małą literą. Zwykły `-` w tym miejscu
  często należy do słowa (`self-service`) i zostaje.
- **Rozstrzelenie**: nagłówek złożony rozstrzelonymi wersalikami,
  `Q U A R T E R L Y`, czyta się `QUARTERLY`. Liczą się co najmniej cztery
  pojedyncze litery z rzędu, oddalone najwyżej o 0,6 em; szersza przerwa między
  nimi rozdziela dwa słowa.
- **Kolejność rysowania**: strona, którą plik rysuje w innej kolejności, niż się
  ją czyta, od dolnej linii albo słowo po słowie, czyta się od góry do dołu. Słowa
  na jednej linii bazowej, które się nawzajem ciągną, stają się jedną linią, a
  linie i bloki biegnące w kolumnie w górę są układane od góry. Strona narysowana
  w kolejności czytania z wyjątkiem jednego bloku zachowuje swoją kolejność, a
  kolumny swoją.
- **Linki internetowe** (tylko `markdown`) są zapisywane jako `[etykieta](url)` na
  znakach, których środek leży w obszarze linku, a link zawinięty na dwie linie
  jest jednym linkiem. Zapisywane są tylko adresy, na które pozwala
  [reguła linków](#links-in-indexed-text); każdy inny link zachowuje swój tekst.
  Link w tabeli lub nagłówku zachowuje tylko tekst. Wynik `text` zachowuje słowa
  bez adresu.
- **Granica dopasowywania**: dopasowanie powyższych znaczników (nagłówków, linków,
  przypisów, punktorów, podświetleń) do linii strony kosztuje mniej więcej ich
  iloczyn, więc strona wydaje na nie najwyżej milion porównań. Rodzaj znacznika,
  który przekroczyłby tę granicę, na przykład tysiące otagowanych nagłówków na
  jednej stronie, nie jest tam dopasowywany, a jego linie czytają się jak zwykły
  tekst.

### Opcje LiteParse { #liteparse-options }

| Ustawienie | Domyślnie | Uwagi |
|---------|---------|-------|
| `liteparse_output_format` | `markdown` | Odtwarza nagłówki, tabele i listy — czyli to, po czym dzieli strategia chunkowania `markdown`. Komórka tabeli zapisana w kilku wierszach zachowuje je, połączone `<br>`, gdy jej wiersze zawierają dokładnie tekst komórki; komórka bez obramowania, której ramka pomija zawinięty wiersz, zachowuje jeden wiersz z LiteParse. Pusta kolumna tabeli bez obramowania znika, a nagłówek, który LiteParse wstawił do innej kolumny niż jego wartości, wraca do nich; łączony jest tylko nagłówek nad niczym obok wartości bez nagłówka, więc kolumny debetu i kredytu rzadkiej tabeli zostają dwiema. `text` zachowuje siatkę przestrzenną. |
| `liteparse_remove_headers_footers` | `true` | Usuwa powtarzające się nagłówki i stopki według tej samej reguły. Własne usuwanie LiteParse nigdy nie jest używane: usuwa ono też linie treści blisko góry strony. `false` zostawia każdą linię. |
| `auto_ocr` | `true` | Uruchamia tanie sprawdzenie warstwy tekstowej LiteParse dla każdego dokumentu i OCR-uje tylko to, co tego potrzebuje. OCR dominuje w koszcie parsowania. |
| `ocr_language` | `eng` | Kody Tesseracta — trzy litery, łączone przez `+` dla kilku (`eng+pol`). Język bez zainstalowanej paczki nie przeczyta nic; dodaj `tesseract-ocr-<lang>` do Dockerfile'a. Paczki są czytane stamtąd, gdzie wskazuje `TESSDATA_PREFIX`, a w przeciwnym razie z katalogu apt lub Homebrew; LiteParse nigdy żadnej nie pobiera, więc OCR działa bez dostępu do internetu. |
| `liteparse_dpi` | `150` | Wyżej czyta blade skany, ale wolniej. |
| `max_pages` | `1000` | Ustawienie, które ogranicza koszt jednego dokumentu; `parse_timeout_seconds` ogranicza tylko czas oczekiwania. |

W wyniku `markdown` linki internetowe z PDF są zapisywane jako `[etykieta](url)`
na słowach, które obejmują. Własne linki LiteParse nie są używane: część gubi, a
inne umieszcza w linii nad tą, którą obejmują. Linki pochodzą zamiast tego z
adnotacji linków strony, według tej samej reguły co w PyMuPDF: słowo należy do
linku, gdy jego środek leży w obszarze linku.

Akapit zmienia się tylko tam, gdzie jego słowa dokładnie odpowiadają jego tekstowi,
więc akapit, którego nie da się dopasować, zachowuje tekst bez linków. Kropka lub
przecinek po linku zostaje poza nim, tak jak GitHub kończy autolink. Zapisywane są
tylko adresy, na które pozwala [reguła linków](#links-in-indexed-text). Linki w
tabelach nie są zapisywane. Strona, której słowa i linki (lub podświetlenia)
wymagałyby ponad miliona porównań, nie dostaje ani jednych, ani drugich, a szukanie
akapitów do oznaczenia kończy się po 20 milionach znaków, więc spreparowana strona
nie zatrzyma parsowania.

Ostrzeżenia i wyróżnienia podlegają regule PyMuPDF, na podstawie tego, co LiteParse
zapisuje o stronie: linia przeczytana w czerwieni lub pomarańczu to `**⚠ …**`, a
słowa na wypełnieniu w kolorze zakreślacza to `==…==`. LiteParse nadaje linii kolor
jej pierwszego znaku, więc kolorowe zdanie wewnątrz czarnej linii nie jest
oznaczane.

Strona obrócona przez `/Rotate` o ćwierć albo pół obrotu jest czytana tak, jak
się ją widzi; sam LiteParse czyta ją tak, jak jest zapisana, z odwróconymi liniami
albo słowami w kolumnach. LiteParse zapisuje tekst nad linią, na przykład nad
krawędzią komórki tabeli, jako `<u>`; podkreślenie nie jest zapisywane, tak jak
nie zapisuje go PyMuPDF.

W otagowanym PDF nagłówki z drzewa struktury zastępują te, które LiteParse ocenia po
rozmiarze i grubości czcionki: linia, którą drzewo wskazuje jako nagłówek, dostaje
poziom z drzewa, a linia nagłówka, której drzewo nie wskazuje, staje się akapitem.
PDF, którego drzewo nie wskazuje żadnego nagłówka, zachowuje nagłówki LiteParse.

Znane ograniczenia LiteParse, które zapisuje [korpus PDF](testing.md#the-pdf-corpus),
każde z własnego wyniku silnika: tekst złożony czcionką Symbol (µ, α, Ω, °) zostaje
jako kody z obszaru prywatnego; dwie tabele obok siebie są czytane jako jedna;
ostatnia kolumna tabeli bez obramowania może przesunąć się pod tekst za nią;
element listy drugiego poziomu jest zapisywany w linii za swoim rodzicem; strona,
która jest tylko obrazem, nie daje obrazu przy wyłączonym OCR, więc tak czytany
skan jest odrzucany; a eksport z Chrome może dostać zbędne znaczniki `<sup>` wokół
słów.

[Benchmark parsowania](parsing-eval.md) odnotowuje więcej: strona utworzona
cyfrowo z niewidoczną kopią OCR jej tekstu jest czytana dwa razy, a dwie kolumny
przerwane tabelą są czytane przez tabelę w złej kolejności.

### Opcje Docling { #docling-options }

Docling to konwerter dokumentów, który hostujesz sam ([Docling Serve](https://docling-project.github.io/docling/usage/api_server/)).
Kolekcja, która go wybiera, wskazuje **połączenie z Docling**: połączenie usługi
rodzaju *Parser dokumentów*, z adresem serwera (zwykle w Twojej
sieci; platforma nie ogranicza go do adresów prywatnych) i, jeśli serwer o to
prosi, kluczem z Vaulta (cel `docling`, wysyłany jako `X-Api-Key`). Połączenie
na poziomie wdrożenia nie ma klucza. Połączenie należy do kolekcji, więc nadpisanie
przy wgrywaniu może zmienić poniższe opcje, ale nie może wybrać Docling dla
kolekcji bez połączenia; takie wgranie jest od razu odrzucane.

Wskazanie nowego połączenia Docling z kluczem, także w mapowaniu importu, wymaga `connections:view`. Edycja innych ustawień z zachowaniem tego samego połączenia oraz zwykłe przesyłanie plików do dostępnej kolekcji nie wymagają tego dodatkowego uprawnienia.

**Test** w formularzu połączenia sprawdza, czy adres odpowiada jak Docling Serve
i czy klucz jest przyjęty, niczego nie konwertując. Podaje wersję serwera albo
„klucz odrzucony”, „ten serwer wymaga klucza”, „nikt nie odpowiada” lub „to nie
jest Docling Serve”. Nigdy nie blokuje zapisu: zmiana parsera nie przesuwa
przestrzeni wektorowej.

| Ustawienie | Domyślnie | Uwagi |
|---------|---------|-------|
| `parser_connection_id` | brak | Wymagane, gdy parserem jest Docling. Musi być aktywnym połączeniem *Parser dokumentów* w stylu Docling, z którego organizacja może korzystać. Wcześniej `docling_connection_id`; migracja 0429 zmieniła nazwę w zapisanych kolekcjach i dokumentach. |
| `ocr` | `false` | Włącza OCR w Docling. Przy wyłączonym skan PDF nie ma tekstu, a wgranie jest odrzucane z komunikatem „włącz OCR”. |
| `auto_ocr` | `true` | Włączone: OCR tylko obszarów bitmapowych strony. Wyłączone: OCR każdej strony. |
| `docling_ocr_languages` | puste | Do ośmiu dwuliterowych kodów (`de`, `en`). Docling odrzuca trzyliterowe kody Tesseract, dlatego to osobne pole od `ocr_language`. Puste używa domyślnego ustawienia silnika. |
| `docling_ocr_preset` | `auto` | `auto`, `easyocr`, `rapidocr` lub `tesseract`. Dowolny tekst, bo Docling podaje silniki, których serwer może nie mieć zainstalowanych. |
| `docling_table_mode` | `accurate` | Szybkie (`fast`) lub dokładne (`accurate`) odtwarzanie tabel. |
| `max_pages` | `1000` | Liczba konwertowanych stron, od strony 1. |
| `parse_timeout_seconds` | `600` | Jak długo platforma czeka na jeden dokument, najwyżej 3000 sekund, by odmowa przyszła przed własnym, godzinnym limitem zadania. |

Chunki zachowują numery stron: markdown z Docling jest dzielony na strony, a
własny splitter kolekcji, rozmiar chunka i zakładka działają na każdej stronie
tak jak przy innych parserach. Plik `.docx` nie ma stron i jest czytany jako
strona 1; cytowania traktują `.docx` jako niestronicowany przy każdym parserze.

Dokument jest odrzucany, z komunikatem, który nigdy nie cytuje serwera, gdy
Docling zgłasza nieudaną lub częściowo nieudaną konwersję, gdy kończy się
wewnętrznym błędem (przyczyna jest w jego własnym logu; sprawdź języki OCR i
preset), gdy klucz jest odrzucony albo gdy nie skończył przed terminem. Konwersja,
która jeszcze trwa, gdy platforma się poddaje, **nie** jest anulowana — Docling
nie ma anulowania — a Ponów odbiera jej wynik zamiast zlecać drugą konwersję.
To samo dotyczy restartu workera lub ponowienia z kolejki. Jeśli sam serwer
Docling się zrestartował, zapomniał zadanie i kolejna próba zleca je od nowa.

Docling dostaje ten sam limit czasu, więc konwersja, która naprawdę trwała, gdy
platforma przestała czekać, zwykle też przekroczyła swój czas, a Ponów wskazuje
wtedy strony, których nie skończyła; podniesienie limitu przed Ponów zleca nową
konwersję. Błąd po parsowaniu (embedding, indeksowanie) jest ponawiany nową
konwersją, bo gotowa została już odebrana.

Sprawdzone z Docling Serve 1.39.0. Starszy serwer nie potrafi wskazać
nieudanych stron, a oferowane presety OCR nie są sprawdzane względem tego, co
jest zainstalowane.

### Opcje modelu wizyjnego { #vision-model-options }

Model dokumentów taki jak [dots.ocr](https://github.com/rednote-hilab/dots.ocr),
[olmOCR](https://github.com/allenai/olmocr) albo Qwen-VL, serwowany za API
zgodnym z OpenAI (vLLM, SGLang, Ollama), czyta stronę z jej obrazu. Nigdy nie
patrzy na warstwę tekstową, więc brakująca mapa fontów albo stara warstwa OCR nie
może go zmylić. Platforma sama rysuje każdą stronę, wysyła ją do
`POST {adres}/chat/completions` z promptem, po cztery strony naraz, i zachowuje
odpowiedź jako Markdown tej strony, więc chunki zachowują numery stron. Plik Word
albo PowerPoint jest najpierw zamieniany na PDF przez LibreOffice.

Połączenie to *Parser dokumentów* w stylu **Model wizyjny (zgodny z OpenAI)**:
adres razem z `/v1`, **model** tak, jak nazywa go serwer, i — gdy serwer go
wymaga — klucz z Vaulta o przeznaczeniu `openai_compatible`, wysyłany jako
`Authorization: Bearer`. **Test** pobiera `/models` serwera i zgłasza „serwer nie
udostępnia tego modelu”, gdy nazwy tam nie ma.

| Ustawienie | Domyślnie | Opis |
|---------|---------|-------|
| `parser_connection_id` | brak | Wymagane. Aktywne połączenie *Parser dokumentów* w stylu wizyjnym. |
| `vision_prompt` | puste | O co model jest proszony dla każdej strony, do 4000 znaków. Puste oznacza wbudowany prompt, który prosi o Markdown z tabelami, wzorami w LaTeX i bez stałych nagłówków. Model trenowany na własnym prompcie (dots.ocr, olmOCR) czyta najlepiej z tamtym. |
| `liteparse_dpi` | `150` | Jak dokładnie strona jest rysowana. Strona większa niż 12 megapikseli jest rysowana mniejsza, bo model i tak ją zmniejsza. |
| `max_pages` | `1000` | Czytane strony, od strony 1. Każda strona to jedno wywołanie modelu, więc to ogranicza koszt dokumentu. |
| `parse_timeout_seconds` | `600` | Jak długo platforma czeka na cały dokument; jedna strona może zająć z tego najwyżej pięć minut. |

Strona, którą model odrzuci, kończy dokument błędem i jest wskazana numerem;
tak samo strona, którą model przerwał na limicie wyjścia (`finish_reason:
length`), bo jej tekst byłby niepełny. Obraz większy niż 50 milionów pikseli
jest odrzucany przed dekodowaniem, podobnie jak obraz wielostronicowy, którego
strony razem przekraczają 200 milionów.
Awaria, zajęty serwer albo odpowiedź, która nie jest chat completion, są
ponawiane przez kolejkę. Model, który odpowie na stronę niczym, zostawia ją pustą.
Odpowiedź modelu to niezaufany tekst: nigdy nie trafia do logu ani komunikatu o
błędzie.

### Opcje serwera Markdown { #markdown-http }

Serwerem zgodnym z tym kontraktem może być dowolny parser, który już prowadzisz,
albo cienki adapter przed nim (MinerU, Marker, potok olmOCR):

- `GET {adres}/health` odpowiada `200`, opcjonalnie z
  `{"name": "...", "version": "..."}`.
- `POST {adres}/parse` przyjmuje plik jako pole multipart `file` i opcje jako
  pole JSON `options`: `{"max_pages": 1000, "ocr": false, "language": "eng"}`.
  Gdy połączenie ma klucz, jest wysyłany jako `Authorization: Bearer <klucz>`
  (przeznaczenie w Vaulcie `document_parser`).
- Odpowiada `{"pages": [{"number": 1, "markdown": "..."}, ...]}` w kolejności
  czytania. Dokument bez stron, na przykład arkusz, może zwrócić jedną stronę.

`401` albo `403` to odrzucony klucz, `408`, `429` albo `5xx` to awaria, którą
kolejka ponawia, a każde inne `4xx` to odmowa dokumentu przez serwer, która go
kończy. **Test** woła `/health` i zgłasza wersję, którą serwer poda.

| Ustawienie | Domyślnie | Opis |
|---------|---------|-------|
| `parser_connection_id` | brak | Wymagane. Aktywne połączenie *Parser dokumentów* w stylu Markdown. |
| `ocr` | `false` | Wysyłane jako `options.ocr`. Czy serwer to potrafi, zależy od niego. |
| `ocr_language` | `eng` | Wysyłane jako `options.language`. |
| `max_pages` | `1000` | Wysyłane jako `options.max_pages`; strony ponad limit są odrzucane. |
| `parse_timeout_seconds` | `600` | Jak długo platforma czeka na odpowiedź. |

### Koszt parsowania { #parse-cost }

Ile parsowanie kosztuje workera, zmierzone na dwóch PDF-ach tej witryny wydrukowanych
przez Chrome: referencji capabilities (112 stron tekstu, tabel i kodu) i stronie z
ekranami (80 stron, 122 zrzuty ekranu, 44 MB). Każda liczba to mediana z trzech
parsowań, każde w nowym procesie, na AMD Ryzen 5 5600G pod WSL, z PyMuPDF 1.28.2 i
LiteParse 2.21.5, bez OCR. Przy włączonym opisywaniu opisywacz odpowiadał od razu,
więc czas jest czasem samego parsera; wywołanie modelu dla każdego obrazu dochodzi do
niego.

| Dokument | Parser | Opisywanie | Czas na stronę | Szczyt pamięci | Obrazy |
|----------|--------|------------|----------------|----------------|--------|
| Tekst, 112 stron | PyMuPDF | wył. | 75 ms | 275 MB | - |
| Tekst, 112 stron | PyMuPDF | wł. | 80 ms | 280 MB | 7 |
| Tekst, 112 stron | LiteParse | wył. | 15 ms | 320 MB | - |
| Tekst, 112 stron | LiteParse | wł. | 25 ms | 350 MB | 11 |
| Zrzuty ekranu, 80 stron | PyMuPDF | wył. | 7,5 ms | 335 MB | - |
| Zrzuty ekranu, 80 stron | PyMuPDF | wł. | 290 ms | 860 MB | 122 |
| Zrzuty ekranu, 80 stron | LiteParse | wył. | 3 ms | 325 MB | - |
| Zrzuty ekranu, 80 stron | LiteParse | wł. | 45 ms | 385 MB | 122 |

Szczyt pamięci obejmuje około 210 MB, które proces workera zajmuje, zanim otworzy
plik.

W porównaniu z wydaniem sprzed czytania tabel, nagłówków i rysunków (1.118.1) strony
tekstu w PyMuPDF kosztują 75 ms zamiast 57, a zrzuty ekranu z opisywaniem 290 ms na
stronę i 860 MB zamiast 165 ms i 680 MB: PyMuPDF rysuje teraz to, co leży na każdym
obrazie, i renderuje nachodzące na siebie obrazy jako jeden. Dzięki temu do modelu
trafia 122 obrazów zamiast 202, a wywołanie modelu trwa znacznie dłużej niż render,
który zastępuje. Przy wyłączonym opisywaniu praca z obrazami jest pomijana, a
LiteParse czyta kolory, kształty i drzewo struktury strony za około 40 MB więcej.

Pomiar znalazł dwa koszty, oba poprawione przed wydaniem: odczyt figur otagowanego
PDF kopiował każdy obraz (12 s dla 80 zrzutów ekranu, teraz 0,2 s), a chipy z kodem
na stronie internetowej były opisywane jako obrazy (163 wywołania modelu dla
referencji capabilities w LiteParse, teraz 11).

### Konfiguracja chunkowania { #chunking-configuration }

Per kolekcja, obok parsera:

| Ustawienie | Domyślnie | Opis |
|---------|---------|-------------|
| `chunk_size` | `2500` | Maksymalna liczba znaków na chunk |
| `chunk_overlap` | `200` | Liczba znaków zachodzenia; musi być mniejsza niż `chunk_size` |
| `chunking_strategy` | `recursive` | Strategia: `recursive`, `markdown`, `fixed`, `structured` |

**Porównanie strategii:**

| Strategia | Najlepsza do |
|----------|----------|
| `recursive` | Tekst ogólny; dzieli po akapicie, potem po linii, potem po słowie, potem po znaku |
| `markdown` | Dokumenty markdown/ustrukturyzowane; dzieli na granicach nagłówków, a potem według rozmiaru wewnątrz każdej sekcji |
| `fixed` | Jednolite rozmiary chunków; dzieli wyłącznie po końcach linii, więc długa linia jest wypuszczana w całości |
| `structured` | Dokumenty z tabelami, listami i kodem; upakowuje całe bloki, a zbyt duży blok dzieli wzdłuż jego własnych wierszy, pozycji albo linii. W konsoli widoczna jako **Według struktury dokumentu** |

Pierwsze trzy pochodzą z `app/services/rag/_splitters.py`, który zastąpił
`langchain-text-splitters` w [#158](https://github.com/vstorm-co/agenticos/issues/158)
— wśród ośmiu paczek, które za sobą ciągnął, był `langsmith`, czyli drugi SDK
hostowanej telemetrii w platformie, która ustandaryzowała się na Logfire.

Trzy rzeczy o nich warto wiedzieć, zanim zacznie się kręcić liczbami:

- **`chunk_overlap` to sufit, a nie gwarancja.** Chunk powtarza tyle
  poprzedniego, ile jeszcze mieści się pod `chunk_size`, co bardzo często jest
  mniej niż ustawienie, a czasem niczym.
- **Kawałek, dla którego nie został żaden separator, jest wypuszczany w całości,
  a nie cięty.** `fixed` dzieli wyłącznie po końcach linii, więc linia o rozmiarze
  4 KB staje się chunkiem o rozmiarze 4 KB; splitter loguje ostrzeżenie, zamiast
  podawać modelowi embeddingów coś, co ten odrzuci. Ostrzeżenie oznacza
  *przekroczenie* `chunk_size` — linia o dokładnie `chunk_size` znakach mieści
  się w limicie i przechodzi po cichu.
- **`markdown` zostawia nagłówek w chunku**, a do czasu #158 nie stosował ani
  `chunk_size`, ani `chunk_overlap` — sekcja o rozmiarze 50 KB między dwoma `##` była
  jednym chunkiem. Teraz puszcza po każdej sekcji splitter rekurencyjny, więc oba
  ustawienia znaczą w tej strategii to samo, co w pozostałych.

Zanim jakakolwiek strategia przeczyta stronę, usuwane są z niej znaki sterujące:
powrót karetki zamienia się w nowy wiersz, a NUL, tabulator pionowy i reszta
kategorii Unicode `Cc` poza tabulatorem i nowym wierszem są odrzucane. Spacje
niełamliwe, znaki z obszaru prywatnego i wcięcia zostają. `markdown` zachowuje
każdą linię dokładnie tak, jak została zapisana.

#### Linki w indeksowanym tekście { #links-in-indexed-text }

Jedna reguła decyduje, które adresy linków trafiają do indeksowanego tekstu
dokumentu: `http`, `https` i `mailto`, najwyżej 2048 znaków. Warstwy linków PyMuPDF
i LiteParse, link obrazu i hiperłącza dokumentu Word są zapisywane według niej, a
każda strona markdown, czy napisał ją Docling, LlamaParse, czy jest to przesłany
plik `.md`, jest do niej doprowadzana przed chunkowaniem: link lub odwołanie do
obrazu z każdym innym adresem (`javascript:`, `data:`, `file:`, ścieżka względna
wobec dokumentu, którego nikt nie ma) zachowuje samą etykietę. Fragmenty i bloki
kodu zostają tak, jak zostały zapisane.

#### Według struktury dokumentu { #by-document-structure }

`structured` najpierw czyta każdą stronę jako bloki - nagłówki, akapity, listy,
tabele, kod, przypisy, HTML i cytaty, przez parser markdown, którego używa
konsola - i tnie między nimi, a nie przez nie
(`app/services/rag/_structured.py`).

- **Nagłówek nigdy nie kończy chunka.** Idzie razem z blokiem pod nim.
- **Całe bloki są pakowane** do `chunk_size`, który jest twardym sufitem.
- **Blok dłuższy niż chunk jest dzielony wzdłuż własnych szwów.** Tabela dzieli
  się między wierszami, z wierszem nagłówka powtórzonym w każdym kawałku, lista
  między pozycjami, blok kodu między liniami, z ogrodzeniem otwieranym i
  zamykanym na nowo. Akapit przechodzi przez splitter rekurencyjny. Pojedynczy
  wiersz, pozycja albo linia dłuższa niż chunk jest cięta jak tekst, z
  ostrzeżeniem.
- **Zakładka to całe bloki** z końca poprzedniego chunka, które mieszczą się w
  `chunk_overlap`; tabela i kawałek dzielonego bloku nigdy się nie powtarzają.
- **Linki i obrazy nigdy nie są cięte**, a tekst chunka jest wycinany ze strony,
  więc nic nie jest przepisywane.

To, czy strona jest czytana jako markdown, zależy od tego, skąd pochodzi, a nie od
tego, jak wygląda: upload `.txt`, wyjście `text` LiteParse i zwykłe wyjście
tekstowe PyMuPDF są czytane jako zwykłe akapity rozdzielone pustymi liniami, więc
`#` albo wcięta linia są w nich tekstem. Pozostałe parsery i uploady `.md` to
markdown.

Granice chunków są tym, z czym dopasowuje się wyszukiwanie, więc
kolekcja wciągnięta przed tą zmianą zachowuje chunki, z którymi ją wciągnięto.
Żeby przechunkować dokument na nowo, wgraj go ponownie albo puść jeszcze raz
`uv run agenticos cmd rag-ingest`.

**To, ile chunków ma dokument, decyduje o tym, jak długo trwa jego zapisanie, ale
już nie o tym, ile jest podróży do bazy.**

`insert_document` zapisuje je po 200 wierszy na instrukcję (`executemany`, które
asyncpg pipeline'uje). Kiedyś wydawał jeden `INSERT` na chunk w pętli
pythonowej, wewnątrz jednej otwartej transakcji — więc 200-stronicowy PDF przy
domyślnym `chunk_size` to było od jednego do trzech tysięcy sekwencyjnych podróży
do bazy: od pięciu do piętnastu sekund przy zarządzanym Postgresie z czasem
3-5 ms, zanim zapłacono za choćby jeden embedding
([#950](https://github.com/vstorm-co/agenticos/issues/950)).

Jest to batchowane, a nie zapisywane jedną instrukcją na cały dokument, bo lista
parametrów trzymana jest w pamięci, a każdy wiersz niesie swój embedding
wyrenderowany jako tekst — przy 3072 wymiarach to dziesiątki kilobajtów na wiersz.

**Nadpisanie jest sprawdzane względem scalonej pary, a nie względem własnej
wartości.**

Pole `ingestion` wysyłane per upload niesie wyłącznie to, co zmienia, więc
`chunk_overlap: 4096` wysłane do kolekcji chunkującej po 2500 to dwie z osobna
legalne liczby i jedna konfiguracja, która powtarza prawie wszystko, przez co
przechodzi.

Scalenie waliduje ponownie, a upload jest odrzucany z **400** wskazującym oba
ustawienia w `details.fields` — zanim plik zostanie zapisany i zanim powstanie
wiersz dokumentu, więc nie ma czego ponawiać ani sprzątać.

Do czasu [#874](https://github.com/vstorm-co/agenticos/issues/874) odpowiadało to
kodem 500 z pustym `details`: scalenie rzucało surowy błąd Pydantica, który nie
trafia do żadnego handlera. Ta sama para wysłana jako własna konfiguracja
kolekcji była zawsze odrzucana z 422, bo tam jest polem ciała JSON i FastAPI
waliduje je, zanim wejdzie w route.

Obie odmowy wskazują te same pola, `ingestion_config` dla reguły o parze
i `ingestion_config.chunk_size` dla pojedynczego ustawienia — więc formularz
zaznacza jedno miejsce niezależnie od tego, które wejście odmówiło. (Reguła
o parze wskazuje obiekt, bo Pydantic nie przypisuje
`model_validator(mode="after")` do żadnego z dwóch pól, których dotyczy.) Do
czasu [#882](https://github.com/vstorm-co/agenticos/issues/882) odpowiedź 400
wskazywała swoje pola pod `details.errors`, we własnym formacie błędów Pydantica,
którego nic na frontendzie nie czytało: zdanie docierało do tosta i żadne pole
nigdy nie zostało podświetlone.

### Embeddingi — model, czyj endpoint odpowiada i czyj klucz płaci { #embeddings-the-model-whose-endpoint-answers-and-whose-key-pays }

Wszystkie trzy rzeczy rozstrzygane są **per kolekcja**, a nie per wdrożenie,
przez `app/services/embedding_resolution.py` w oparciu o katalog w
`app/core/catalog/embedding_providers.json`:

| | |
|---|---|
| **Model i szerokość** | Zapisywane na bazie wiedzy przy tworzeniu (`embedding_model`, `embedding_dim`) i nigdy potem niezmieniane — `PgVectorStore` zapisuje `embedding vector(N)` raz, więc drugi model albo nie da się zapisać, albo jest po cichu porównywany z wektorami z innej przestrzeni. Nowa kolekcja wybiera jeden z modeli, które serwuje jej provider; nie ma wartości domyślnej wdrożenia. |
| **Provider** | Który dostawca obsługuje ten model (`embedding_provider`). **Zmienialny**, inaczej niż model: ten sam model o tej samej szerokości produkuje wektory w tej samej przestrzeni niezależnie od tego, skąd jest serwowany, więc `PATCH /kb/{id}` przenosi kolekcję między providerami i zostawia wszystko, co już zaindeksowane, ważne. |
| **Poświadczenie** | Klucz z vault wybrany na kolekcji (`embedding_secret_id`), czyli to, za co organizacja jest rozliczana i co musi być kluczem **dla tego providera**. Nie ma klucza embeddingowego na poziomie wdrożenia: nowa kolekcja osobista albo organizacyjna musi wskazać klucz, a kolekcja bez używalnego klucza odmawia indeksowania i wyszukiwania, dopóki go nie dostanie. Provider `ollama` jest **bezkluczowy** — to Ollama w sieci samego wdrożenia — więc kolekcja u niego nie wskazuje żadnego klucza i zostaje odrzucona, jeśli spróbuje; zamiast tego wskazuje **połączenie usługi** (`embedding_endpoint_id`), wiersz w Knowledge → Integrations, który niesie adres, własny organizacji albo ogólnowdrożeniowy, zarejestrowany przez administratora aplikacji. Własny provider `openai_compatible` osiąga się tak samo, a jego klucz mieszka na połączeniu ([niżej](#a-custom-openai-compatible-endpoint-and-the-test)). Kolekcja **app-scoped** nie należy do żadnej organizacji, więc nie ma vaultu, z którego mogłaby wskazać klucz; może embedować wyłącznie przez providera bezkluczowego na połączeniu ogólnowdrożeniowym, a wybór providera z kluczem jest dla niej odrzucany tam, gdzie provider był wybierany. |

#### Co jest osadzane i oceniane słowami kluczowymi { #what-is-embedded-and-keyword-scored }

Fragment jest zapisywany razem z linkami, aby agent mógł podać adres użytkownikowi,
a cytowanie go pokazywało. Adres linku nie mówi jednak nic o znaczeniu fragmentu,
więc osadzany tekst to fragment bez adresów:

- `[strona z cennikiem](https://example.com/p?utm_source=mail)` jest osadzana jako `strona z cennikiem`;
- autolink, taki jak `<https://docs.example.com>`, traci nawiasy i zachowuje adres, który jest jedynym tekstem, jaki pokazuje;
- znak ucieczki Markdown traci ukośnik, więc `1\. Krok` jest osadzany jako `1. Krok`.

Obrazy, inline HTML, kod oraz linki referencyjne i ich definicje są osadzane tak,
jak zapisano. Fragment ze strony `text` jest osadzany tak, jak jest zapisany. Link
przecięty na dwie części przez strategię `recursive` lub `fixed` nie zostaje
rozpoznany i pozostaje w osadzanym tekście.

Nowy fragment zapisuje te reguły w metadanych (`embedding_text`, obecnie `2`).
Fragment zapisany wcześniej nie ma tego zapisu i był osadzony jako zapisany tekst,
więc **Test** osadzeń osadza go ponownie tak, jak jest zapisany, i nadal przechodzi;
przetwórz bazę wiedzy ponownie, aby usunąć adresy linków z jej osadzeń.
Wyszukiwanie hybrydowe od razu ocenia każdy fragment na tym samym tekście bez
adresów, bo żaden zapisany wynik nie musi się z nim zgadzać.

#### Własny endpoint zgodny z OpenAI i Test { #a-custom-openai-compatible-endpoint-and-the-test }

Wpis katalogu `openai_compatible`, widoczny jako **Custom (OpenAI-compatible)**, nie
wymienia żadnych modeli. Embeduje przez dowolny endpoint zgodny z OpenAI, który
organizacja rejestruje jako **połączenie usługi** (Knowledge → Integrations →
**Dodaj serwer** (Add server), styl API *OpenAI-compatible*), a model wpisuje się jako dowolny tekst.
Połączenie może nieść klucz z vaultu organizacji (przeznaczenie `openai_compatible`):
klucz może mieć tylko połączenie należące do organizacji, a przypięcie klucza
użycza go każdej kolekcji na tym połączeniu, więc jego wybór wymaga `secrets:view`
na tym kluczu. Połączenie wymaga klucza, jeśli podano go przy tworzeniu albo dodano
później, a usunięcie klucza z połączenia z kluczem jest odrzucane. Połączenie
ogólnowdrożeniowe jest bezkluczowe. Usunięty klucz sprawia, że połączenie odmawia
z nazwą zamiast wysyłać żądania bez niego.

Wskazanie połączenia z kluczem dla
kolekcji, przeniesienia albo Testu wymaga `connections:view`, bo każde wywołanie
zużywa jego klucz; Member bez tego uprawnienia może używać tylko połączeń bez klucza.

Własny endpoint może serwować dowolny model, więc o niczym nie wolno zakładać. Dwa
Testy chronią przestrzeń wektorów kolekcji przed przypadkowym przesunięciem:

- **Tworzenie kolekcji.** **Test** wykonuje jedno wywołanie na stałym tekście i mierzy
  szerokość, która musi mieścić się między 1 a 4000 (limit indeksu). **Utwórz** (Create) pozostaje
  nieaktywne, dopóki Test dokładnie tego endpointu i modelu z formularza nie przejdzie.
  Przy tworzeniu nie ma obejścia.
- **Zmiana istniejącej.** Każda zmiana, która mogłaby przesunąć przestrzeń wektorów,
  wymaga zaliczonego Testu nowych wartości albo potwierdzonego zapisu niesprawdzonego:
  zmiana providera, klucza, endpointu lub modelu na bazie wiedzy oraz edycja adresu lub
  klucza połączenia embeddingowego. Zmiana nazwy połączenia, jego wstrzymanie czy edycja
  połączenia OCR nie wymaga żadnej.

Co robi Test:

- Embeduje ponownie do **3 zapisanych chunków** każdej objętej bazy wiedzy - dwa
  najkrótsze liczące co najmniej 100 znaków i najdłuższy - jedno żądanie na chunk, przez
  nowe ustawienia. Wektory są normalizowane i porównywane z zapisanymi; test przechodzi,
  jeśli najniższe podobieństwo cosinusowe wynosi **0,995 lub więcej**, a szerokości są
  dokładnie równe.
- Jeśli pierwsze porównanie się nie powiedzie, jest **powtarzane raz**, zanim Test
  zawiedzie.
- Baza wiedzy bez niczego zapisanego nie ma fragmentu do porównania, więc jedno wywołanie
  na stałym tekście sprawdza tylko jej szerokość, ustaloną przy tworzeniu. Połączenie współdzielone
  przez kilka baz wiedzy testuje każdą z nich, w jej własnym zakresie, a wynik wymienia
  każdą.
- Przed uruchomieniem okno pokazuje liczbę **prób**, z których każda jest płatnym wywołaniem embeddingu (`GET .../estimate`), a
  dwukrotność to najwięcej, ile Test może wykonać. Porażka to zwykła odpowiedź, nie błąd;
  wskazuje przyczynę dla każdej bazy wiedzy: `unreachable`, `key_refused`,
  `model_unknown`, `wrong_width` albo `vectors_differ`.
- Zaliczenie zwraca **token ważny 10 minut**, związany z dokładnie przetestowanymi
  wartościami: połączeniem, adresem, kluczem i jego generacją, modelem, zmierzoną
  szerokością i bazami wiedzy, które przeszły. Zmiana którejkolwiek wartości, rotacja
  klucza albo podpięcie kolejnej bazy wiedzy do połączenia go unieważnia. Serwer nie
  testuje ponownie przy zapisie, więc zapis nic nie kosztuje.

**Zapisz bez testu** (Save without testing) wysyła `unverified: true` po potwierdzeniu. Jest zapisywane w
audycie jako `knowledge_base.embedding_changed_unverified` albo
`service_connection.updated_unverified`, z poprzednimi i nowymi ustawieniami, które nie
są sekretne. Nie ma cofnięcia i nic poza wpisem audytu nie jest przechowywane. Przeniesienie
bazy wiedzy po zaliczonym Teście jest dozwolone, nawet gdy jej kolekcja jest współdzielona
z innymi bazami wiedzy; przeniesienie niesprawdzone jest odrzucane, gdy kolekcja jest
współdzielona, a jej ustawienia różniłyby się od ustawień pozostałych.

Płatne embeddingi w runie z limitem oraz własne endpointy z kluczem opłacane przez organizację
z limitem USD wymagają modelu z ceną i poprawnego raportowania zużycia. Jeśli endpoint
później pominie lub uszkodzi zużycie, częściowe rozliczenie zostaje zapisane, a zadanie zatrzymuje
się przed kolejnym batchem lub plikiem; odmowa zasad nie jest automatycznie ponawiana. Endpointy
bez limitu lub bez klucza nadal mogą zwrócić poprawne wektory z częściową informacją o kosztach.
Budżety ingestii i synchronizacji nadal dopuszczają całe zadanie lub okno pracy, więc dopuszczona
wcześniej praca może przekroczyć limit; częściowe rozliczenie nie ujawnia nieznanych opłat providera.

Wydatek na embeddingi synchronizacji konektora zapisuje, z której synchronizacji
pochodzi, zaplanowanej albo uruchomionej ręcznie. [Porządki](governance.md#housekeeping)
korzystają z tego powiązania, żeby oszacować, ile kosztują zaplanowane
synchronizacje bazy wiedzy i ile oszczędziłby rzadszy harmonogram. Gdy log
synchronizacji zostaje usunięty, jej wydatek zachowuje kwotę i traci powiązanie.

Model, którego katalog nie wycenia - samodzielnie hostowany `bge-m3` albo własna nazwa bramy -
dostaje cenę na swoim połączeniu: **Cena (USD za 1 mln tokenów)** przy dodawaniu lub edycji serwera,
`price_per_million_tokens` w API, `0` dla endpointu, który nic nie pobiera. Cena dotyczy tokenów
wejściowych, ma pierwszeństwo przed ceną z katalogu, obowiązuje dla każdej kolekcji na połączeniu i
dla Testu, a jej zmiana nie wymaga Testu, bo nie przesuwa żadnego wektora.

Połączenie musi używać
klucza organizacji z Vault. Ustawienie lub usunięcie stawki, zmiana adresu lub klucza połączenia
ze stawką oraz test takiej zmiany wymagają `budgets:manage`.

Odpowiedź embeddingowa z indeksami musi wskazać każde wejście dokładnie raz. Przestawione indeksy
są porządkowane według wejścia; duplikaty, mieszane, puste lub przekroczone indeksy są odrzucane.
Zgodne endpointy bez żadnych indeksów zachowują dotychczasowy kontrakt kolejności tablicy.

Ograniczenia:

- Nieudany Test nie ma dalszej drogi poza nową bazą wiedzy: **nie ma przebudowy**
  istniejącego indeksu na inny model.
- Każde wywołanie Testu z kluczem sprawdza miesięczny limit płacącej organizacji i zapisuje
  zgłoszone zużycie embeddingów przed zwróceniem wyniku lub ponowieniem, również przy
  nieudanym porównaniu lub anulowaniu żądania. Model bez ceny w katalogu i bez ceny połączenia blokuje Test przy limicie USD;
  brak zużycia pozostaje jawnie częściowym rozliczeniem i zatrzymuje dalsze płatne wywołania.
  Wcześniej dopuszczone równoległe wywołania mogą przekroczyć limit. Anulowanie czeka na
  ograniczone czasowo rozliczenie; utracona odpowiedź lub awaria procesu nie pozwala ustalić
  nieznanych opłat. Rozliczenie nigdy nie powtarza żądania po anulowaniu ani błędzie zapisu opłaty.
- Klucz zrotowany w miejscu w vaulcie po zapisie **nie jest testowany ponownie** - ten sam
  identyfikator klucza nadal przechodzi.
- Test próbkuje **3 chunki**. Endpoint, który się z nimi zgadza, a gdzie indziej różni,
  nie zostanie wykryty.
- Providery czatu, mowy i obrazów nie używają jeszcze połączeń usług.
- Narzędzie platform MCP `create_knowledge_base` nie utworzy własnej bazy wiedzy: nie ma
  tokenu testu. Użyj konsoli.

To, do której bazy wiedzy rozwiązuje się nazwa kolekcji, jest samo w sobie
pytaniem o tenanta. `collection_name` jest indeksowane, ale **nieunikalne** — dwie
organizacje mogą nazwać kolekcję tak samo i dzielić jedną tabelę wektorów — więc
rozwiązanie nazwy jest ograniczone do organizacji, *dla której* liczony jest
embedding: tej z wciągającego flow, tej z wyszukującego agenta. Wzięcie tego
wiersza, który baza uporządkowała jako pierwszy, rozwiązałoby model innego
tenanta i odpieczętowało *jego* klucz z vault na potrzeby tego requestu,
obciążając go kosztem i przepuszczając tekst tej organizacji przez jego
poświadczenie
([#913](https://github.com/vstorm-co/agenticos/issues/913)). Wspólna nazwa
rozwiązuje więc własną konfigurację każdej organizacji, spadając na kolekcję
o zasięgu app, ale nigdy na kolekcję trzeciego tenanta.

Rozwiązaniem zapasowym jest wyłącznie baza o zasięgu app: baza osobista poza
jakąkolwiek organizacją też nie ma organizacji, ale należy do jednej osoby
([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Źródło synchronizacji zapisuje bazę wiedzy, do której synchronizuje
(`knowledge_base_id`), a nie tylko nazwę kolekcji, i tylko ta baza je wyświetla,
uruchamia i pokazuje jego historię. Źródło dodane z zakładki **Sync** bazy zapisuje
tę bazę, więc dwie bazy o tej samej nazwie zachowują własne źródła. Route, który
kieruje źródło do kolekcji po nazwie, zapisuje bazę, do której ta nazwa rozwiązuje
się dla organizacji wywołującego (rozwiązywanie opisane wyżej), i sprawdza prawo
zapisu do tej bazy.

`rag-source-add` zapisuje sprawdzoną bazę organizacji, a
`--knowledge-base` wskazuje jedną, gdy nazwę ma kilka baz organizacji
([#2551](https://github.com/vstorm-co/agenticos/issues/2551)).

Źródło bez bazy wiedzy nie synchronizuje. Aktualizacja, która dodała kolumnę, dała
każdemu istniejącemu źródłu bazę, do której wcześniej pisała jego synchronizacja, a
źródło, którego kolekcji nie ma żadna baza jego organizacji ani wdrożenia,
dezaktywowała i zapisała jego id w logu: wskaż mu bazę wiedzy i ustaw z powrotem
`is_active` na true, aby znowu synchronizowało.
Zapisała w logu także każde źródło pozostawione w osobistej bazie członka, gdy
organizacja ma bazę organizacji o tej samej nazwie - tam to źródło synchronizowało
wcześniej: przenieś je, jeśli należy do bazy organizacji.

!!! warning "Jedna nazwa kolekcji to jedna przestrzeń embeddingów"

    Rozwiązywanie per organizacja jest bezpieczne tylko dlatego, że wszystkie
    wiersze o jednej nazwie kolekcji zgadzają się co do tego, jak embedują. Baza
    wiedzy utworzona pod nazwą, która już istnieje, **przejmuje** model,
    szerokość, provider i klucz z vault tamtej kolekcji, a jawny wybór, który się
    z nimi nie zgadza, jest odrzucany, a nie po cichu nadpisywany. Bez tego jedna
    fizyczna tabela mogłaby trzymać dwie przestrzenie embeddingów: pgvector
    odrzuca porównanie wprost tam, gdzie szerokości się różnią, a tam, gdzie
    akurat się zgadzają, rankuje wektory jednego modelu względem drugiego
    i odpowiada wiarygodnym nonsensem.

Provider był kiedyś zaszyty na sztywno: każdy request szedł do `openrouter.ai`,
więc organizacja mająca klucz OpenAI nie mogła go użyć, przeniesienie klucza na
inne konto oznaczało odtworzenie kolekcji i ponowne wciągnięcie do niej każdego
dokumentu, a nic nie powstrzymywało kolekcji przed wysłaniem poświadczenia
jednego dostawcy pod adres drugiego. Tym samym katalogiem odpowiada
`GET /rag/embedding-models`, więc formularz tworzenia proponuje modele, które
provider faktycznie umie obsłużyć — kiedyś proponował każdy model, dla którego ta
kompilacja znała *szerokość*, a trzy z nich to były wagi sentence-transformer,
których nic tutaj nie umie wywołać.

W przypadku hostowanych embeddingów wybierz w sejfie organizacji poświadczenia OpenRouter, OpenAI, Mistral lub Amazon Bedrock. Modele embeddingowe Gemini są dostępne przez OpenRouter. Bedrock korzysta z klucza dostępu AWS, opcjonalnego tokena sesji i regionu zapisanych w poświadczeniach. Wybrany model lub profil wnioskowania musi być dostępny w tym regionie, a poświadczenia muszą mieć uprawnienie `bedrock:InvokeModel`.

Wywołanie Bedrock odrzucone przed wykonaniem jakiejkolwiek pracy - przez ograniczenie liczby żądań, błąd 503 lub brak połączenia - jest powtarzane do trzech razy w ciągu około ośmiu sekund i nic nie kosztuje, dopóki nie dostanie odpowiedzi. Wywołanie, które nadal jest ograniczane, kończy się błędem `rate_limited`, a agent dowiaduje się, że baza wiedzy jest zajęta, a nie pusta. Przekroczenie czasu odczytu ani inny błąd serwera nie są powtarzane, bo wywołanie mogło już zostać naliczone.

Bazy wiedzy wysyłają wyodrębniony tekst do modeli Titan, Cohere Embed, Nova Multimodal i TwelveLabs Marengo. Jeśli model korzysta z wielu regionów, wybierz jawnie profil geograficzny. Na przykład `eu.cohere.embed-v4:0` kieruje żądania z obsługiwanego regionu do regionów UE. Marengo 2.7 wymaga profilu geograficznego do żądań synchronicznych. Dostosuj długość fragmentów do limitu modelu. Cohere Embed v3 przyjmuje do 512 tokenów, a Marengo 2.7 i 3.0 odpowiednio 77 i 500.

Kolekcja na OpenRouter może wskazać własny **endpoint** (`embedding_base_url`),
na przykład regionalny `https://eu.openrouter.ai/api/v1`. Endpoint regionalny
obsługuje tylko część katalogu i tylko on wie którą, więc
`GET /rag/embedding-models/openrouter?base_url=…` pyta go i zwraca te modele
z katalogu, które wymienia. Szerokość nadal pochodzi z katalogu, bo lista jej nie
podaje. Formularz tworzenia proponuje tę węższą listę, a serwis odrzuca kolekcję,
której modelu endpoint nie obsługuje: na `embedding_model` przy tworzeniu i na
`embedding_base_url` przy przenoszeniu istniejącej.

Endpointu, którego nie udało
się zapytać, nie traktuje się jako odmowy: formularz pokazuje cały katalog
i zaznacza, że lista jest niepotwierdzona. Model nieobsługiwany przez endpoint był
kiedyś przyjmowany, a potem każdy upload kończył się błędem OpenRoutera "No
endpoints found supporting your data region", zapisanym jako ogólna wskazówka, by
sprawdzić klucz. Teraz 404 z endpointu embeddingów zapisuje się jako model, którego
endpoint nie obsługuje.

Klucz jest walidowany przy tworzeniu. Klucz należący do innej organizacji, klucz
o niewłaściwym przeznaczeniu albo taki, którego wybierający sam nie widzi, jest
odrzucany właśnie tam, gdzie osoba wybierająca może to poprawić.

Ten ostatni przypadek jest powodem, dla którego związanie klucza wymaga
`secrets:view` na kluczu, a nie tylko `collections:edit` na kolekcji:
**związanie klucza to jego pożyczenie**, bo embeddingi kolekcji obciążają go za
każdego, kto może do niej pisać.

Picker zawsze proponował wyłącznie klucze, które wybierający widzi — ale API
przyjmuje id, a id da się zgadnąć. Do czasu
[#912](https://github.com/vstorm-co/agenticos/issues/912) Member mógł związać
**prywatny** klucz innego członka, podając jego UUID.

Klucz, którego nie może zobaczyć, jest odrzucany jako taki, którego vault nie ma,
więc odmowa nie może wyliczyć cudzych prywatnych sekretów.

W momencie embedowania resolver niczego nie odrzuca: wybrany klucz, który
został w międzyczasie usunięty, którego nie da się odpieczętować albo który nie
zawiera klucza API, rozwiązuje się do *żadnego* klucza, bo *czyj klucz płaci*
nigdy nie może decydować o tym, *czy da się odczytać wiersz kolekcji*. Klient
embeddingowy odmawia wtedy indeksowania albo wyszukiwania komunikatem
wskazującym kolekcję, jej providera i to, które z tych zdarzeń zaszło — nie ma
klucza ogólnowdrożeniowego, na który można by spaść, więc odmowa nigdy nie radzi
ustawić zmiennej.

To zejście jest ogłaszane, a nie zakładane. Rozwiązanie niesie informację, na
które z pięciu źródeł trafiło, a ingestia wpisuje każde gorsze do logu workera,
łącznie z kolekcją, która po prostu nie wskazuje żadnego klucza. Przed
zgłoszeniem #306 worker ingestii był jedynym wywołującym, który nigdy nie pytał
resolvera, więc każdy wgrany dokument był embedowany modelem wdrożenia i kluczem
ogólnowdrożeniowym, niezależnie od tego, co wybrała jego kolekcja; tamtego klucza
już nie ma.

### Magazyn wektorów { #vector-storage }
Wektory trzyma **pgvector**, korzystając z istniejącej bazy PostgreSQL.
Nie są potrzebne żadne dodatkowe usługi.

**Jedna tabela na kolekcję, tworzona w czasie działania.**

Magazyn wydaje `CREATE TABLE IF NOT EXISTS rag_<collection>` przy pierwszym
zapisie do kolekcji, więc te tabele istnieją w bazie danych i nigdzie indziej.
Żaden model ich nie deklaruje i żadna migracja ich nie tworzy, bo wdrożenie ma
ich tyle, ile ktoś zrobił baz wiedzy.

Alembic nie jest ich właścicielem i `alembic/env.py` mówi to przez `include_name`.
Bez tego `make db-check` czytał każdą z nich jako tabelę, którą modele usunęły,
i wysypywał się na każdej bazie, do której kiedykolwiek coś wciągnięto.

Predykat mieszka w `app/db/vector_tables.py` i jest celowo węższy niż sam
prefiks: `rag_documents` *jest* tabelą modelu, a wykluczenie jej wyłączyłoby
bramkę dla tej jednej tabeli, przez którą pisze ingestia.

Magazyn odpowiada na to samo pytanie tym samym predykatem: `list_collections`,
czyli to, co wypisuje `rag-collections`, raportuje tabelę `rag_` tylko wtedy, gdy
żaden model jej nie deklaruje. Dopasowanie po samym prefiksie sprawiało, że
raportował `rag_documents` jako kolekcję o nazwie `documents` — taką, której nikt
nie utworzył, której „liczba wektorów” była liczbą wciągniętych dokumentów i którą
każdy wywołujący mógł potem poprosić o przeszukanie.

#### Jak może nazywać się kolekcja { #what-a-collection-may-be-called }

Nazwa kolekcji to ciąg znaków, który wybiera wywołujący i z którego magazyn
buduje identyfikatory, więc **jedna funkcja decyduje, czy nadaje się do
użycia** — `validate_collection_name` w `app/db/vector_tables.py`. Cztery odmowy,
każda jako 400:

| Odrzucone | Ponieważ |
|---|---|
| Nie goły identyfikator — `foo-bar`, `2024_reports`, cokolwiek ze spacją albo cudzysłowem | Magazyn wstawia nazwę do DDL bez cudzysłowów. Wiodąca cyfra tylko *wygląda* bezpiecznie: prefiks `rag_` dostarcza literę, której nazwie brakuje. |
| Jakakolwiek wielka litera — `Handbook` | Postgres składa identyfikator bez cudzysłowów do małych liter, więc `Handbook` i `handbook` to jedna tabela. Nic powyżej bazy tego nie widzi: wszędzie indziej nazwy porównuje się jako całe ciągi, więc są to dwa wiersze, które platforma uważa za dwie kolekcje. Odrzucane, a nie zamieniane na małe litery — zapisanie nazwy, której wywołujący nie wpisał, jest dokładnie tą reinterpretacją, której ta reguła ma unikać. |
| Dłuższe niż 45 znaków | Postgres zachowuje 63 bajty identyfikatora, a resztę po cichu ucina. `rag_<name>` mieści się przy 59, ale `rag_<name>_embedding_idx` już nie, a granicę wyznacza najdłuższy identyfikator — nie najkrótszy. |
| `all` | Zarezerwowane. |
| Tabela należąca do modeli — `documents` | Zobacz niżej. |

Dwie z nich to ta sama awaria osiągnięta inaczej i obie są warte zdania.
**Granica długości** jest tą, która czyta się jak pedanteria, a nią nie jest.

Dwie kolekcje zgadzające się do punktu ucięcia są **jednym obiektem**:

- **Jedną tabelą**, jeśli za długa była nazwa — więc `DROP` którejkolwiek
  organizacji niszczy wektory drugiej, a każde wyszukiwanie przechodzi między
  nimi.
- **Jednym indeksem**, jeśli za długa była tylko nazwa indeksu, co jest cichsze:
  `CREATE INDEX IF NOT EXISTS` zastaje indeks pierwszej kolekcji już na miejscu
  i nie buduje nic, zostawiając drugą bez indeksu, przy szerokości, z jaką
  zbudowano pierwszą.

Nic powyżej bazy nie widzi żadnego z tych przypadków, bo wszędzie indziej nazwa
kolekcji porównywana jest jako cały ciąg.

Dlatego też liczy się **wielkość liter**: pisownia to krótsza droga do tej samej
wspólnej tabeli, a odrzucenie wielkich liter zamyka przy okazji drugą.
`_collection_exists` porównywało `rag_Handbook` z `information_schema.tables`,
która trzyma nazwę złożoną do małych liter, więc nigdy nie trafiało, a `search`,
`get_documents` i `get_document_chunks` odpowiadały **pusto** dla każdej kolekcji
z wielką literą w nazwie.

Ta ścieżka została usunięta, a nie naprawiona: taka nazwa jest teraz odrzucana
tam, gdzie budowana jest nazwa tabeli, zanim cokolwiek zdąży zapytać.

**Kolekcja nie może nazywać się tak jak tabela należąca do modeli**, co jest
predykatem tabeli runtime'owej odczytanym po raz trzeci — zadanym nazwie, zanim
jej tabela w ogóle istnieje. Odrzucane zarówno w API, jak i w samym magazynie, bo
`rag-drop <name>` dociera do magazynu bez żadnego route'u po drodze. Nazwą, która
to wymusiła, jest `documents`: z prefiksem *jest* tabelą śledzącą, więc usunięcie
takiej kolekcji celowało `DROP TABLE IF EXISTS` w historię ingestii każdej
organizacji. Odmowa jest wyprowadzana, a nie wypisana z listy, więc obejmuje też
tabelę modelu z prefiksem `rag_` dodaną później, a kolekcja o nazwie
`documents_archive` — którą dosłowne wykluczenie zabrałoby ze sobą — nie jest nią
dotknięta.

**I nazwa musi być wolna.**

Przestrzeń nazw wektorów jest globalna dla wdrożenia: dwie bazy wiedzy trzymające
jedną nazwę kolekcji dzielą jedną tabelę. Dlatego nazwa już zajęta poza zasięgiem
wywołującego jest odrzucana z 409 — `CollectionAccessService.claim`, wołane
zarówno przez `POST /kb`, jak i `POST /rag/collections/{name}`.

Kiedyś wołało je tylko jedno z nich. `POST /kb` zapisywało dowolne przysłane
`collection_name`, więc członek z `collections:edit` mógł wycelować bazę wiedzy
w tabelę wektorów innej organizacji, a potem czytać ją i pisać do niej przez
wszystkie bramki — bo kolekcja rozwiązuje się przez tę bazę wiedzy, którą
wywołujący *umie* przeczytać, a teraz jedna z nich jest jego.

Nazwa, której wywołujący nie podaje, wyprowadzana jest z nazwy wyświetlanej plus
sześciu losowych znaków szesnastkowych i jest zajmowana tą samą ścieżką, a nie
uznawana za bezpieczną dlatego, że jest losowa.

**Nie jest też wolna nazwa z treścią, której nie posiada żadna baza.** `rag-ingest`
zapisuje wiersze śledzące i tabelę `rag_<name>` bez bazy wiedzy i bez organizacji.
Dlatego `claim` odrzuca nazwę, której nie trzyma żadna baza, dopóki ma ona wiersze bez
bazy opisujące chunki dowolnego tenanta poza organizacją wywołującego albo tabelę
wektorową z takimi chunkami. Wcześniej członek z `collections:edit` mógł utworzyć bazę
na kolekcji operatora i ją usunąć, a razem z nią chunki operatora
([#2747](https://github.com/vstorm-co/agenticos/issues/2747)). Nazwy trzymanej przez
bazę to nie dotyczy: wywołujący może zapisywać każdą z tych baz, więc i tak mógłby je
usunąć lub wyczyścić. Taką nazwę może przejąć administrator aplikacji; nieudany wiersz
bez id wektorowego nie opisuje żadnego chunka i nazwy nie blokuje. `rag-ingest`
przerwany w trakcie pliku zostawia wiersz `processing`, który blokuje nazwę, dopóki
administrator aplikacji jej nie przejmie albo nie uruchomi `rag-drop <name>`.

Treści, która trafia pod nazwę *po* zajęciu jej przez bazę, nie da się tu odrzucić,
więc chroni ją rozbiórka: tabela ostatniej bazy zostaje, dopóki ma nieprzypisany chunk,
którego ta baza nie przejmuje, jak opisano niżej przy usuwaniu bazy.

**I nazwa w trakcie rozbiórki też nie jest wolna.** Usunięcie kolekcji kasuje jej
wiersze bazy wiedzy w ramach requestu, ale fizyczną tabelę wektorów `rag_<name>`
usuwa dopiero *po* zatwierdzeniu requestu, przekazując to trwałemu workerowi —
więc wycofanie transakcji zachowuje tabelę obok wierszy, które przywraca, a
proces, który umrze w trakcie sprzątania, nie zostawia jej osieroconej. Między
tym zatwierdzeniem a usunięciem nazwa nie ma wiersza, ale jej tabela wciąż trzyma
chunki starego tenanta, więc `claim` odrzuca też nazwę zarezerwowaną
w `collection_teardowns` — wiersz zatwierdzany *razem* z usunięciem i czyszczony,
gdy tabeli już nie ma. Bez tego zajęcie nazwy w tym oknie sprawiłoby, że
`CREATE TABLE IF NOT EXISTS` przygarnąłby zalegającą tabelę i czytał dane innego
tenanta (#1362). **Upload** pod zarezerwowaną nazwę jest odrzucany na tej samej
podstawie: `RAGDocumentService.dispatch_upload` sprawdza rezerwację, zanim
utworzy kolekcję, więc ingestia wciśnięta w to okno nie może odtworzyć tabeli,
którą usunięcie zaraz zniszczy, i stracić w niej własnych chunków (#1364).
Ścieżki ingestii w **workerze** — synchronizacja, ponowienie — też to sprawdzają,
przy bramce `still_wanted` tuż przed zapisem wektorów, więc synchronizacja do
wyczyszczonej kolekcji domyślnej (której wiersz czyszczenie zachowuje) zatrzymuje
się, zamiast zapełniać tabelę, która jest właśnie usuwana (#1382). Oba są
sprawdzeniami rezerwacji w trybie best-effort, a nie serializacją trzymaną na
blokadzie. Zapis przypisany do bazy opiera się na nich oraz na blokadach swojej bazy
i wiersza, a zamknięcie ostatniego wąskiego okna zostawiono #1382. Zapis chunków bez
bazy trzyma blokadę rozbiórki do swojego zatwierdzenia, co opisano niżej przy
rozbiórce ostatniej bazy.

Rezerwacja, której usunięcie nigdy się nie wykonało — stracone przez awarię
między zatwierdzeniem a rozesłaniem albo przez usunięcie, które zawiodło na
dobre — blokowałaby swoją nazwę na zawsze, bo nic innego jej nie ponawia.
**Cogodzinne zamiatanie** (`teardown-reservation-sweep`) zbiera takie przypadki:
dla każdej rezerwacji starszej niż godzina ponawia usunięcie i zwalnia nazwę,
żeby nazwa nie przepadała na dobre dlatego, że przepadł jeden przebieg workera
(#1364).

**Baza domyślna jest czyszczona, a nie usuwana.** Usunięcie kolekcji domyślnej
zachowuje jej wiersz bazy wiedzy — organizacja zostaje z używalną domyślną — ale
jej tabela wektorów i tak jest usuwana, więc dokumenty skasowane razem z nią
przestają być wyszukiwalne, zamiast zalegać w tabeli, której nic nie listuje
(#1361). Wyszukiwanie czyta nieobecną tabelę jako pustą, a kolejny upload tworzy
ją na nowo. Tabela jest oszczędzana tylko wtedy, gdy siostrzana baza wciąż trzyma
tę samą nazwę, bo przestrzeń nazw wektorów nie jest unikalna per tenant
i usunięcie zabrałoby także jej chunki (#913). Wtedy znikają tylko wiersze dokumentów
i pliki usuwanej bazy, a jej chunki są usuwane z zachowanej tabeli, jak dla usuniętej
bazy poniżej. Nieprzypisane wiersze dokumentów organizacji tej bazy (uploady z czasu,
zanim dokumenty zaczęły zapisywać swoją bazę) też znikają, razem z plikami i chunkami,
chyba że inna baza tej organizacji ma tę nazwę i nadal je listuje. Usunięcie kolekcji
kasowało wcześniej każdy wiersz dokumentu pod tą nazwą, także innej organizacji
(#2560).

`rag-drop <name>` przechodzi przez ten sam teardown. Wcześniej usuwał tabelę wektorów
bezpośrednio, bez sprawdzenia referencji, blokady ani rezerwacji, i zostawiał wiersze
dokumentów, więc mógł zniszczyć tabelę, której nadal używała inna baza. Teraz czyści
jedyną bazę, która ma tę nazwę, albo usuwa nazwę bez żadnej bazy (wypełnioną przez
`rag-ingest`) razem z jej wierszami dokumentów. Gdy nazwę ma kilka baz, odmawia i
wypisuje ich identyfikatory; `--knowledge-base <id>` wskazuje bazę do wyczyszczenia,
a tabela zostaje dla pozostałych. Tabelę i pliki usuwa worker po commicie polecenia
(#2560).

Tabela ostatniej bazy znika niezależnie od zawartości: to operator zlecił usunięcie i
to do niego należy treść, którą usuwanie w konsoli by oszczędziło (#2747).

`documents` było też kolekcją **domyślną**, więc quickstart w CLI celował kiedyś
w tabelę śledzącą; teraz domyślną jest `default`. Baza wiedzy utworzona pod starą
nazwą, zanim to weszło, nadal istnieje i nadal da się ją usunąć, ale nie da się
do niej nic wciągnąć — usuń ją i utwórz nową pod inną nazwą. Nic się przy tym nie
traci: ingestia do tamtej kolekcji nigdy się nie powiodła, bo zbudowanie indeksu
wektorowego na tabeli bez kolumny `embedding` kończy się błędem.

Usunięcie bazy odłącza i dezaktywuje dokładnie te źródła synchronizacji, które ją
zapisują, niezależnie od tego, kto jeszcze ma tę nazwę. Zachowują konfigurację
konektora, ale przed kolejną synchronizacją wymagają jawnego przypisania i ponownej
aktywacji; inna baza o tej samej nazwie ich nie przejmuje. Czyszczenie domyślnej bazy też
odłącza i dezaktywuje jej źródła: jej wiersz zostaje, ale źródło pozostawione na niej
zsynchronizowałoby usuniętą treść z powrotem. Ingest z CLI odrzuca nazwę zarezerwowaną
przez oczekujące usunięcie, dopóki cleanup jej nie zwolni.

### Kto może sięgnąć po kolekcję { #who-may-reach-a-collection }

Kolekcje nie są globalne i nikt wewnątrz organizacji nie jest w tym sensie
„adminem” — nie ma tu ról na route'ach, są tylko uprawnienia
([uprawnienia](permissions.md)).

Kolekcja ma dwie nazwy. Jedną jest tabela wektorów, w której mieszkają chunki,
czyli ciąg znaków, jaki każdy wywołujący może wpisać w URL; drugą jest wiersz
`knowledge_bases`, który jest jej właścicielem, i tylko ten wiersz zna
organizację. **Autorytetem jest wiersz**: każdy route `/rag` i `/kb` rozwiązuje
przez niego nazwę, w `app/services/collection_access.py`, zanim dotknie wektora,
dokumentu czy source'a synchronizacji. Listowanie i route'y per zasób czytają tę
regułę z tego jednego miejsca, bo to właśnie dwie jej kopie — `/rag/collections`
filtrujące po organizacji, podczas gdy `/rag/collections/{name}/info` tego nie
robiło — pozwoliły kiedyś jednemu tenantowi czytać dane drugiego.

Trzy zasięgi na wierszu i żadnego czwartego:

| Zasięg | Może czytać | Może pisać |
|---|---|---|
| `personal` | jego właściciel | jego właściciel, dopóki jest członkiem organizacji, w której ją utworzył |
| `org` | `collections:view` sięgające po ten wiersz | `collections:edit` sięgające po ten wiersz |
| `app` | ktokolwiek we wdrożeniu | superadmin wdrożenia (`is_app_admin`) |

Baza o zasięgu `app` nie należy do żadnej organizacji i schemat tego pilnuje: jej
`organization_id` jest zawsze puste. Dlatego agent nie może jej podpiąć - publikacja
odrzuca ją tak samo jak każdą kolekcję spoza organizacji publikującego - natomiast
węzeł Knowledge search w workflow, który sprawdza tylko, kto może ją czytać, może ją
przeszukiwać.

„Sięgnięcie po wiersz” to `resolve_access`, ta sama decyzja, którą podejmuje każdy
udostępnialny zasób: zasięg wywołującego dla tego uprawnienia, poszerzony o
dowolny jawny grant na tej jednej kolekcji. Grant poszerza to, na co pozwala rola,
i nigdy tego nie zawęża, więc **Viewer mający jawny grant `edit` może zarządzać tą
kolekcją** — czyli przypadek, który bramka rolowa odrzuciłaby, zanim w ogóle by
spojrzała. Dlatego route'y per zasób nie niosą `require(...)` i oddają decyzję
serwisowi.

Co to daje, per operacja:

| | |
|---|---|
| Wyszukiwanie — `POST /rag/search` oraz narzędzie retrieval agenta | `collections:view`. Każda wymieniona kolekcja jest rozwiązywana przed odczytem pierwszego wektora, a taka, po którą wywołujący nie może sięgnąć, powoduje odmowę **całego** wyszukiwania, a nie ciche wypadnięcie z niego |
| Odczyt — listowanie kolekcji i dokumentów, statystyki kolekcji, sparsowany tekst dokumentu albo jego oryginalny plik, logi synchronizacji i ingestii | `collections:view`, a każda odpowiedź zawiera tylko te kolekcje, po które ten wywołujący może sięgnąć |
| Tworzenie — nowa kolekcja albo baza wiedzy | `collections:create` |
| Zapis — usuwanie kolekcji, wgrywanie, wciąganie, ponawianie, usuwanie dokumentu, konfigurowanie albo anulowanie source'a synchronizacji | `collections:edit` |
| `POST /rag/sync/local` | Jedyny wyjątek, który zachowuje `is_app_admin`: jego `path` wskazuje katalog na **serwerze**, a nie cokolwiek, co należy do tenanta, więc otwarcie go na `collections:edit` dałoby każdemu członkowi odczyt dowolnych plików serwera, wciągniętych do kolekcji, którą potem może przeszukiwać |

Odmowa jest raportowana jako **„Collection not found”**, z tym samym komunikatem
i szczegółami, które daje nieistniejąca kolekcja. Cokolwiek innego zamienia API
w wyrocznię: te nazwy pochodzą od tego, jak ludzie nazywają swoje bazy wiedzy,
więc potwierdzenie, że `acme_handbook_d1fac1` gdzieś istnieje, jest już
informacją.

**Wewnątrz kolekcji nie ma izolacji per dokument.** Dostęp rozstrzygany jest na
poziomie kolekcji, więc sięgnięcie po jedną sięga po każdy dokument w niej — i to
jest ta rzecz, którą trzeba rozważyć, decydując, co gdzie wciągnąć.

Wyniki wyszukiwania rozróżniają fragmenty według dokumentu, strony i numeru
fragmentu. Powtórzone trafienia tego samego fragmentu są łączone; przy łączeniu
rankingów fragment otrzymuje najwyżej jeden głos z każdej listy.

Starsze fragmenty bez informacji o stronie zachowują numerację w obrębie
dokumentu. Gdy brakuje numeru fragmentu, zastępują go treść oraz znany dokument
i strona. Istniejące dokumenty nie wymagają ponownego indeksowania.

### Archiwizowanie bazy wiedzy { #archiving-a-knowledge-base }

Bazę, której nikt nie używa, można zarchiwizować zamiast usuwać
(`POST /kb/{id}/archive`, z prawem zapisu do niej). Archiwizacja niczego nie
usuwa: dokumenty, pliki, wektory, źródła synchronizacji i ich konfiguracja
zostają. Dopóki baza jest zarchiwizowana:

- jest tylko do odczytu. Przesyłanie, ponowienia, ręczne synchronizacje, zmiany
  ustawień i test embeddingu są odrzucane z komunikatem „Restore it first”.
  Dokumenty można czytać i pobierać, a bazę, jej dokumenty i źródła nadal można
  usunąć;
- jej zaplanowane synchronizacje i grupowanie luk wiedzy nie działają.
  Synchronizacja zakolejkowana przed archiwizacją kończy się bez synchronizacji,
  podobnie dokument przyjęty przed nią: kończy się błędem z powodem, a ponowna
  próba po przywróceniu bazy go wczytuje;
- agenty, które ją wiążą, zachowują powiązanie i pomijają ją w czasie runu, tak
  jak pomijają bazę usuniętą. Ich spec się nie zmienia, a publikacja z tym
  powiązaniem jest dozwolona. Builder i strona agenta mówią, że baza jest
  zarchiwizowana, i oferują **Przywróć** oraz **Odepnij**;
- selektory, `GET /kb` i narzędzia platformy, które listują bazy, ją pomijają;
  `GET /kb?include_archived=true` ją pokazuje.

Przed archiwizacją `GET /kb/{id}/archive-impact` wymienia żywe agenty, które
wiążą bazę, spośród tych, które wołający może podejrzeć, a resztę liczy. Bazy
domyślnej nie można zarchiwizować. `POST /kb/{id}/unarchive` przywraca bazę w
niezmienionym stanie: agenty przeszukują ją przy następnym runie, a zaległe
źródło synchronizuje się przy najbliższym przebiegu. Zarchiwizowane bazy nadal
trzymają dokumenty i wektory, więc liczą się wszędzie, gdzie liczone są bazy.

### Zawężanie wyszukiwania { #narrowing-a-search }

`POST /rag/search` i narzędzie retrieval agenta przyjmują obok zapytania obiekt
`filters`. Cztery wymiary, wszystkie stemplowane na każdym chunku przy ingestii:

| Pole | To |
|---|---|
| `source` | Skąd wziął się dokument — upload, konektor synchronizacji — ze stałego słownika |
| `document_type` | Sparsowany filetype, wyprowadzony przy ingestii, a nie podany |
| `organizational_unit` | Jedyny wymiar pochodzący od autora i zależny od korpusu |
| `date_from` / `date_to` | Domknięty zakres po własnej dacie dokumentu |

**OR wewnątrz pola, AND pomiędzy polami.** `source: ["upload", "google_drive"]`
pasuje do każdego z nich; dołożenie `document_type: ["pdf"]` zawęża do PDF-ów wśród
tych dwóch. Chunk, który nie niesie wartości dla filtrowanego wymiaru, **zawodzi
zamknięcie** — jest wykluczany, a nie dopuszczany, więc filtr nigdy nie poszerza tego,
do czego zapytanie już sięgało. Pusta lista jest odrzucana z 422, a nie czytana jako
„pasuje wszystko" — ta sama zasada odmowy zamiast ciszy, którą trzyma się cała ta
strona.

**Filtr nie sięgnie innego tenanta.** Ograniczenie tenantowe budowane jest z własnej
rozwiązanej kolekcji wołającego, nigdy z ciała żądania — nie ma pola, w którym można
by je nazwać — i jest ANDowane do zapytania przed policzeniem top-k, więc selektywny
filtr nie wyciągnie wiersza spoza zakresu. Kolekcja app-scoped, obejmująca całe
wdrożenie, dopasowywana jest po *braku ostemplowanego tenanta*, a nie po równości,
której każda organizacja by nie spełniła — i to właśnie pozwala wszystkim czytać
wspólną bazę, nie czytając siebie nawzajem.

**Filtr nie sięgnie też innej bazy wiedzy o tej samej nazwie.** Sam tenant nie
rozróżnia każdej pary: baza o zasięgu app i baza osobista poza jakąkolwiek organizacją
nie mają go wcale, a baza organizacji i osobista baza członka w tej organizacji mają
tę samą organizację. Dlatego każdy chunk zapisuje także bazę wiedzy, dla której został
zaindeksowany, a wyszukiwanie, licznik wektorów, wyszukiwanie przy zastępowaniu i
usuwanie czytają wyłącznie chunki danej bazy; usunięcie dokumentu usuwa też jego
własne chunki, które nie zapisują bazy. Chunk zapisany, zanim chunki zaczęły
zapisywać swoją bazę, i nieprzypisany przez aktualizację, pasuje jak dotąd po swoim
tenancie — z wyjątkiem bazy osobistej poza jakąkolwiek organizacją, której
wyszukiwanie i licznik nie biorą żadnego z nich ([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Usunięcie bazy wiedzy, której nazwę kolekcji wciąż ma inna baza, zostawia wspólną
tabelę, a zadanie porządkowe zakolejkowane razem z usunięciem usuwa chunki przypisane
do usuniętej bazy. Usunięcie organizacji i usunięcie konta robią to samo dla baz,
które usuwają, i tak samo usunięcie kolekcji (`DELETE /rag/collections/{name}`),
które kasuje też tylko wiersze dokumentów tej bazy; dla zachowanej domyślnej bazy
usuwa tylko chunki usuniętych dokumentów, więc upload wykonany po usunięciu zachowuje
swoje, a chunk bez wiersza dokumentu zostaje
([#2560](https://github.com/vstorm-co/agenticos/issues/2560)).

Usunięcie bazy wiedzy (`DELETE /kb/{id}`), gdy inna baza ma tę samą nazwę, usuwa też
nieprzypisane wiersze dokumentów jej organizacji, razem z ich plikami i chunkami,
chyba że inna baza tej organizacji ma tę nazwę i nadal je listuje - ta sama zasada
co przy usuwaniu kolekcji ([#2560](https://github.com/vstorm-co/agenticos/issues/2560)). W pozostałych przypadkach nieprzypisane chunki
zostają i pasują po swoim tenancie, a nieprzypisane wiersze dokumentów nadal są
listowane w bazach swojego tenanta ([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Gdy żadna inna baza nie ma tej nazwy, obie ścieżki i `rag-drop` usuwają te same
wiersze, razem z ich plikami: wiersze samej bazy i nieprzypisane wiersze jej tenanta.
Dla bazy organizacji albo bazy osobistej są to wiersze jej organizacji, dla bazy
app-scoped wiersze bez organizacji (te, które zapisuje `rag-ingest`), a dla bazy
osobistej poza organizacją żadne.

Obie ścieżki zachowują potem tabelę, jeśli ma nieprzypisany chunk, którego baza nie
przejmuje: `rag-ingest` albo synchronizację z CLI operatora do zajętej nazwy albo
chunk innego tenanta. Claim nie może odrzucić treści, która pojawia się po nim, a
wywołujący nie ma do niej uprawnień. Czyszczone są tylko chunki, które baza przejmuje,
a pozostałe wiersze pod tą nazwą zostają bez zmian.

Poza bazą domyślną, która zostaje na tej nazwie, nazwa wraca do stanu, jaki zostawia
`rag-ingest`: nie ma jej żadna baza, usuwa ją `rag-drop <name>`, a `claim` odrzuca ją
wszystkim poza administratorem aplikacji i organizacją, której chunki są jedynymi, jakie
zostały ([#2747](https://github.com/vstorm-co/agenticos/issues/2747)).

Zapis chunków bez bazy trzyma nazwę do swojego zatwierdzenia, więc tabela jest
sprawdzana dopiero po zakończeniu każdego takiego zapisu, który już trwa. Zapis, który
dotrze do nazwy, gdy jest zarezerwowana, jest odrzucany i plik trzeba zaindeksować
ponownie. Zadanie czyszczenia usuwa tylko zarezerwowaną nazwę, więc jego ponowne
uruchomienie zostawia zapis wykonany po pierwszym usunięciu.

Duży dokument może trzymać nazwę przez kilka sekund. Utworzenie na tej nazwie
(`POST /kb`, `POST /rag/collections/{name}`) czeka sekundę, a potem odpowiada 409
z prośbą o ponowienie, bo każde czekające żądanie zajmuje połączenie z bazą danych,
a dość takich żądań odrzuca wszystkie pozostałe. Usunięcie czeka na koniec zapisu.

Baza osobista poza organizacją nie przejmuje żadnego nieprzypisanego chunka, choć
chunk wskazany przez jej własne wiersze znika razem z nią. Historyczny fragment bez
bazy, organizacji i wiersza śledzącego ma nieznane pochodzenie. Zachowuje tabelę,
ale **baza aplikacyjna nie może go odczytać**, nawet gdy administrator aplikacji
przejmie nazwę ([#2773](https://github.com/vstorm-co/agenticos/issues/2773)).

Baza aplikacyjna przejmuje globalne nieprzypisane fragmenty i wiersze śledzące tylko
gdy ich `writer_kind` to `operator`. Nowe zapisy z `rag-ingest` i synchronizacji CLI
utrwalają to pochodzenie; ingestowanie przez platformę zapisuje `document`, które
pozostaje po usunięciu użytkownika lub bazy. Migracja
`0300_unfiled_writer_provenance.py` nie ufa dawnym znacznikom pochodzenia, zachowuje
pewne przypisania do dokumentów, a niejednoznaczne dane izoluje jako `legacy_unknown`.
Odczyt nieprzypisanych danych organizacji nadal ogranicza tenant.

**Po aktualizacji:** wykonaj audyt zachowanej kolekcji z powłoki serwera. Komenda
korzysta wyłącznie z bazy danych i zwraca zagregowane liczby, bez treści dokumentów:

```bash
uv run agenticos cmd rag-unfiled-provenance <name>
```

Dopiero po sprawdzeniu źródła i potwierdzeniu, że nieznane globalne nieprzypisane dane
są importem operatora przeznaczonym dla każdej organizacji, uruchom:

```bash
uv run agenticos cmd rag-unfiled-provenance <name> --confirm-operator
```

Wymagane jest interaktywne potwierdzenie (`--yes` zastępuje je w automatyzacji).
Aktualizacja jest atomowa i powtarzalna; pomija fragmenty i wiersze o znanym
pochodzeniu dokumentowym. Niepewne dane pozostaw w izolacji; ponownie zaimportuj je
do uprawnionej bazy albo usuń istniejącą procedurą operatora `rag-drop <name>`.
Przejęcie nazwy w konsoli nigdy nie potwierdza pochodzenia danych.

W pozostałych przypadkach, a przy `rag-drop` zawsze, zadanie porządkowe usuwa tabelę.
Nieprzypisane wiersze innego tenanta pod tą nazwą zostają, razem z plikami, bo
wywołujący nie ma do nich uprawnień. Po usunięciu tabeli nic już za nimi nie stoi, więc
zostają oznaczone jako nieudane: następna baza tego tenanta o tej nazwie listuje je
jako nieudane, przesłany dokument trzeba przesłać jeszcze raz, a synchronizacja
ponownie indeksuje zsynchronizowany dokument.

Wcześniej `DELETE /kb/{id}` zostawiało nieprzypisane wiersze tenanta za usuniętą
tabelą, nadal listowane jako zaindeksowane, a usunięcie kolekcji kasowało każdy
wiersz pod tą nazwą, niezależnie od tenanta
([#2568](https://github.com/vstorm-co/agenticos/issues/2568)).

Przesłanie lub synchronizacja, która wciąż indeksuje plik dla bazy w chwili jej
usunięcia, nie zostawia chunków. Zapis bierze blokadę wiersza bazy, która koliduje
z blokadą usunięcia, w transakcji wstawiającej chunki: zapis, który przychodzi drugi, nie
znajduje bazy, niczego nie zapisuje i kończy się błędem na etapie indeksowania, a
zapis, który przychodzi pierwszy, zatwierdza się przed usunięciem, którego
porządkowanie usuwa potem jego chunki
([#2561](https://github.com/vstorm-co/agenticos/issues/2561)).

Pojedynczy dokument usunięty w trakcie indeksowania również nie zostawia chunków.
Jego wiersz nie ma identyfikatora dokumentu wektorowego, dopóki ingest go nie
zapisze, więc usunięcie może nie mieć czego usunąć; worker, który przy zapisie
wyniku nie znajduje wiersza, kolejkuje w tej samej transakcji zadanie, które usuwa
chunki, które właśnie zapisał, i jest ponawiane, gdy usunięcie się nie powiedzie. Usunięcie, które
odczyta nowo zapisany identyfikator, kolejkuje takie samo trwałe zadanie
według identyfikatora z usuniętego wiersza
([#2565](https://github.com/vstorm-co/agenticos/issues/2565)).

Lokalna synchronizacja zakolejkowana dla bazy usuniętej przed jej uruchomieniem
kończy się błędem i niczego nie zapisuje
([#2561](https://github.com/vstorm-co/agenticos/issues/2561)).

Agent przeszukuje bazy wiedzy, do których jest przypięty, w ich własnych zakresach,
a nie przez ponowne rozwiązywanie ich nazw. Agent przypięty do dwóch baz o tej samej
nazwie przeszukuje ich połączony zakres, pomijając inne bazy o tej samej nazwie.

Agent przypina tylko bazy własnej organizacji: bazy organizacji i bazy osobiste
utworzone w niej. Publikacja odrzuca bazę dla całej aplikacji oraz bazę osobistą,
którą właściciel utworzył w innej organizacji. Lista baz wiedzy nadal pokazuje je
właścicielowi, bo może je czytać. Wybór kolekcji agenta i specjalisty ich nie
oferuje. Taka baza, którą agent już ma, zostaje zaznaczona i oznaczona, żeby dało
się ją usunąć. Krok Knowledge search w workflow czyta każdą bazę, którą wolno
czytać wywołującemu, i nadal oferuje je wszystkie.

Baza osobista zachowuje organizację, w której ją utworzono, i embeduje na kluczu
tej organizacji. Gdy właściciel opuści tę organizację, nadal może ją czytać, ale
nie może do niej przesyłać plików ani z niej usuwać, a nic już na niej nie
embeduje: przesłanie w kolejce lub synchronizacja do niej zatrzymuje się bez klucza.

**`GET /rag/collections/{name}/filter-values`** odpowiada wartościami
`organizational_unit` faktycznie obecnymi w kolekcji, w tym samym zakresie. Istnieje,
bo ten wymiar jest tym, co napisali autorzy: zgadnięta wartość zwraca po cichu pustkę,
co czyta się jako „nic na ten temat", a nie „nie ma takiej jednostki".

### Wydania jednego dokumentu { #editions-of-one-document }

Baza wiedzy często przechowuje wszystkie wydania dokumentu, każde jako osobny plik. To, które pliki należą do siebie i w jakiej kolejności, jest zapisane: nazwa pliku nie może o tym decydować, bo ludzie zapisują `doc_1`, a potem `doc_1_final`. Osoba z prawem zapisu do bazy grupuje pliki, nadaje każdemu etykietę i miejsce oraz nazywa dokument.

- Grupa zawiera pliki jednej bazy, niezależnie od ich nazw, a plik należy najwyżej do jednej grupy. Pliku, który nie jest przypisany do żadnej bazy, nie można zgrupować.
- Pliki mogą dzielić miejsce, na przykład PDF i DOCX albo dwie wersje językowe. Przeszukiwane są wszystkie oprócz **duplikatów**: plik oznaczony `is_duplicate` powtarza inny plik z tego miejsca i jest przeszukiwany tylko wtedy, gdy żadnego innego nie można przeszukać. Ten sam plik dodany dwa razy nie wymaga oznaczenia, przeszukiwana jest tylko jego późniejsza kopia.
- **Bieżące** wydanie to ostatnie w kolejności, które ma tekst do przeszukania. Dopóki nowy plik nie zostanie zindeksowany, bieżące pozostaje poprzednie.
- Grupa, w której został jeden plik, pozostaje. Rozwiązany dokument uwalnia swoje pliki, a wzorzec nazw nie zgrupuje ich ponownie.

**Wyszukiwanie czyta tylko bieżące wydanie.** Starsze wydania zgrupowanego dokumentu są pomijane już w samym zapytaniu, zanim zostaną wybrane najlepsze fragmenty, więc nie zajmują miejsca w wynikach. Dotyczy to tak samo narzędzia agenta, `POST /rag/search` i kroku Knowledge search w workflow. Plik, który nie należy do żadnej grupy, jest zawsze przeszukiwany, więc baza bez grup odpowiada tak jak dotąd.

Bieżące wydanie jest wybierane przed pozostałymi filtrami: zakres dat, w którym mieści się tylko starsze wydanie, nie znajdzie nic zamiast nieaktualnego tekstu. `filters.parent_doc_id` wskazuje jeden zapisany dokument i czyta go niezależnie od wydania. Polecenie operatora `rag-search` czyta wszystkie wydania.

**`document` i `edition` przeszukują jeden dokument.** Przyjmują je narzędzie agenta, `POST /rag/search` i krok Knowledge search. `document` to nazwa dokumentu, nazwa pliku albo część jednej z nich; wielkość liter, spacje, `-` i `_` nie mają znaczenia. Samo `document` czyta bieżące wydanie, a `edition` wybiera inne według etykiety. Nazwa pasująca do kilku dokumentów albo do żadnego nigdy nie jest zgadywana: API odpowiada 400, a nazwy, które zadziałają, są w `details.names`. Pola `document` nie można łączyć z `filters.parent_doc_id`.

`older_editions` w odpowiedzi wymienia te dokumenty spośród wyników, których starsze wydania pominięto, najwyżej pięć po dziesięć wydań. Każdy wynik ma też własne `older_editions` z polami `document` i `editions`, o które można zapytać dalej. Wyszukiwanie zwraca do 50 fragmentów (`limit`), tyle, ile można ustawić agentowi.

`GET /kb/{id}/editions` zwraca dokumenty z ich plikami oraz zindeksowane pliki, o których nikt nie zdecydował. **Niczego nie zapisuje się bez podglądu**: `POST /kb/{id}/editions/preview` pokazuje, które pliki są przeszukiwane przed zmianą i po niej, z uwagami o tym, co wygląda dziwnie, i zwraca `preview_token`. `POST /kb/{id}/editions` przyjmuje tę samą zmianę z tym tokenem w ciągu 30 minut. Jeśli plik lub dokument z podglądu zmienił się w międzyczasie, odpowiedzią jest 409 z kodem `GROUPING_CHANGED`. Pliki, które doszły w tym czasie, nie blokują zapisu.

**Nowa kopia zachowuje miejsce tej, którą zastępuje.** Chodzi o plik zsynchronizowany ponownie spod tego samego adresu albo przesłany z `replace` pod tą samą nazwą. Plik, którego nazwę zmieniono w źródle, zachowuje miejsce tam, gdzie źródło ma stałe identyfikatory, jak Google Drive i Dropbox. W S3 i w folderze lokalnym plik o zmienionej nazwie jest nowym plikiem i nie należy do żadnej grupy, dopóki ktoś go nie doda. Tak samo jest z plikiem przesłanym bez `replace`.

Pakiet rozwiązania przenosi grupy razem z dokumentami bazy. Każdy zapis trafia do dziennika audytu.

**W konsoli** nazywają się **wersjami** i są na karcie **Dokumenty** bazy wiedzy. Zaznacz pliki i wybierz, że są wersjami jednego dokumentu, albo otwórz menu pliku i wybierz **Dodaj do dokumentu**. Najnowsza wersja jest na górze. Przesuwaj pliki w górę lub w dół i sprawdź etykiety. Zaznacz co najmniej dwa, aby wybrać **Oznacz jako duplikaty** albo **Ta sama wersja, przeszukuj oba**. Każda zmiana jest sprawdzana sama, a potem włącza się **Zapisz**. Tabela pokazuje wersję każdego pliku, czy jest bieżąca i którego dokumentu dotyczy. Filtr nad tabelą pokazuje tylko bieżące wersje, tylko starsze albo pliki niezgrupowane. **Edytuj wersje** i **To nie jest wersja tego dokumentu** w menu pliku pozwalają poprawić grupowanie. Plik, który nie jest wersją niczego, można później zgrupować ręcznie.

Na karcie **Szukaj** wynik podaje, ile starszych wersji ma jego dokument. Wybierz jedną, aby zadać w niej to samo pytanie: tak szuka agent, gdy używa `document` i `edition`. **Fragmenty** określają, ile wyników wraca, na początku 5, jak u agenta.

**Można to wyłączyć dla danej bazy** przełącznikiem **Wersje dokumentów** w jej ustawieniach albo polem `editions_enabled` w `PATCH /kb/{id}`. Domyślnie jest włączone. Po wyłączeniu wyszukiwanie czyta każdy plik, żaden wzorzec niczego nie grupuje, a elementy sterujące są ukryte. Grupy zostają zachowane i działają znowu po włączeniu. Pliki, które doszły w tym czasie, nie są grupowane same.

#### Grupowanie według wzorca nazw { #group-by-a-name-pattern }

Osoba, która wie, jak nazywają się pliki bazy, może zostawić grupowanie wzorcom nazw. Podgląd i zapis to te same dwa wywołania, ze wszystkimi wzorcami bazy w polu `patterns`, najwyżej 20. Plik odczytuje pierwszy wzorzec, do którego pasuje:

```json
{"patterns": [
  {"template": "{name} rev {version}", "order": "letters", "automatic": true},
  {"kind": "regex", "template": "(?P<name>.+) v(?P<version>[\\d.]+).*", "order": "numbers"}
]}
```

| Część | Znaczenie |
|---|---|
| `{name}`, `{number}` | Który to dokument. Wymagane jest co najmniej jedno; `{number}` to cyfry |
| `{any}` | Dowolny tekst, który może się różnić między wydaniami |
| `{version}` | Wymagane. `order` określa, czym jest: `letters` (Z przed AA), `numbers` (1.9 przed 1.10) lub `dates` (2026, 2026-03, 2026-03-31, 31.03.2026) |
| Cała reszta | Dopasowywana dosłownie, bez względu na wielkość liter. Rozszerzenie pliku jest pomijane |

Dla nazw, których prosty wzorzec nie opisze, ustaw `kind` na `regex` (w konsoli **Wyrażenie regularne**, a prosty wzorzec to **Szablon**). Nazwij grupy `name` lub `number` oraz `version`. Wyrażenie musi pasować do całej nazwy pliku bez rozszerzenia, bez względu na wielkość liter, a `version` musi być tego rodzaju, który podaje `order`. Wyrażenie, które działa zbyt długo albo zbyt wiele razy powtarza swoje części, jest odrzucane.

Podgląd dodaje każdy zindeksowany plik, który pasuje i o którym nikt nie zdecydował. To, co ktoś tam zmieni lub wyjmie, zapisuje się jako jego decyzja, a **wzorzec nigdy nie zmienia decyzji człowieka**. Zmiana lub usunięcie wzorców zostawia utworzone przez nie dokumenty. Dwa wzorce nigdy nie dzielą dokumentu.

Przy włączonym `automatic` każdy nowy pasujący plik jest grupowany po zindeksowaniu. Dołącza do dokumentu, który ma plik o tej samej nazwie lub numerze, albo zaczyna nowy. Starsze wydanie dodane późno trafia na swoje miejsce w kolejności i nie staje się bieżące.

Plik **czeka na decyzję**, a do tego czasu jest przeszukiwany, gdy jego nazwa nie pasuje, gdy pasują dwa dokumenty, gdy nazwa dokumentu jest zajęta albo gdy jego miejsce jest niejasne. Tak jest po pliku w rodzaju „B final” albo w kolejności, którą ktoś zmienił.

!!! warning "Zostaw to wyłączone dla folderów, do których mogą pisać osoby z zewnątrz"

    Plik o pasującej nazwie staje się bieżącym wydaniem zaraz po zindeksowaniu. Każde automatyczne umieszczenie trafia do dziennika audytu wraz z plikami, które przestały być przeszukiwane, i można je cofnąć jednym krokiem.

Plik umieszczony przez wzorzec jest umieszczany ponownie, gdy zmieni nazwę w źródle ze stałymi identyfikatorami, albo wypuszczany, gdy nowa nazwa już nie pasuje. Pakiet rozwiązania przenosi grupy, ale nie wzorce.

### Skąd bierze się jednostka organizacyjna { #where-the-organizational-unit-comes-from }

Zapisują ją dwa miejsca i nic poza nimi. **Źródło synchronizacji** niesie wartość
domyślną, którą dziedziczy każdy dokument, jaki wnosi — współdzielony folder należy do
działu, a nikt nie opisuje tysiąca zsynchronizowanych plików po jednym. **Wgranie**
nazywa ją dla danego pliku, w ciele multipart obok `ingestion`, i trafia ona do wiersza
samego dokumentu, a nie do parametrów przepływu, więc run zakolejkowany przed
powstaniem tego pola nadal się wiąże. Konsola daje jedno i drugie: pole na ostatnim
kroku kreatora synchronizacji oraz pole w *How the next uploads are read and filed*,
które obowiązuje dla każdego kolejnego pliku, dopóki nie zostanie wyczyszczone.

To celowo swobodny tekst. Słownik jest taki, jakiego okazuje się używać korpus danego
wdrożenia, a `filter-values` zgłasza to, co kolekcja faktycznie zawiera — zamknięta
lista musiałaby powstać, zanim pierwszy dokument dałoby się gdziekolwiek przypisać.
Pusta wartość nie jest wartością: zapisuje się jako *brak jednostki*, więc faseta nigdy
nie zaproponuje jednostki o nazwie `""`.

**Nic nie jest uzupełniane wstecz.** Dokument zaindeksowany, zanim jego źródło lub
osoba wgrywająca nazwały jednostkę, nie niesie żadnej, a żadna reguła nie rozstrzygnie,
do której powinien należeć. Taki dokument jest wykluczany przez dowolny filtr na tym
wymiarze — fragmenty zawodzą domyślnie na „nie" — dopóki nie zostanie zaindeksowany
ponownie. Do [#1777](https://github.com/vstorm-co/agenticos/issues/1777) nic nie
zapisywało tego pola, więc filtr nie pasował do niczego, a `filter-values` odpowiadało
pustą listą dla każdej kolekcji w każdym wdrożeniu.

!!! warning "Stary string `filter` jest przestarzały"

    `POST /rag/search` przyjmował kiedyś string `filter`, z którego honorowany był
    wyłącznie `parent_doc_id == "<id>"` — każda inna klauzula była porzucana bez
    słowa. Teraz przyjmuje to jedno wyrażenie, a **wszystko inne odrzuca z 400**,
    zamiast ignorować. Używaj `filters`; podanie naraz stringa i
    `filters.parent_doc_id` to konflikt, również 400.

### Śledzenie dokumentów { #document-tracking }


Wciągnięte dokumenty śledzone są w bazie SQL przez model `RAGDocument`:

| Pole | Opis |
|-------|-------------|
| `collection_name` | Kolekcja docelowa |
| `filename` | Oryginalna nazwa pliku |
| `filesize` | Rozmiar pliku w bajtach |
| `filetype` | Rozszerzenie pliku (bez kropki) |
| `status` | `processing`, `done` albo `error` — członkowie `DocumentStatus` i jedyne trzy wartości, jakie trzyma ta kolumna. Licznik *zaindeksowanych* dokumentów kolekcji filtruje po `done`; do czasu [#148](https://github.com/vstorm-co/agenticos/issues/148) filtrował po czwartej wartości, której nic nigdy nie zapisało, więc każda baza wiedzy raportowała `indexed_count: 0`, niezależnie od tego, ile dokumentów się skończyło |
| `error_message` | Co zawiodło, jeśli `status` to `error` — zobacz niżej |
| `vector_document_id` | ID w magazynie wektorów |
| `chunk_count` | Liczba utworzonych chunków. Zapisywana od [#147](https://github.com/vstorm-co/agenticos/issues/147); dokument wciągnięty wcześniej trzyma `0`, a karta jego kolekcji zaniża, dopóki nie zostanie wciągnięty ponownie |
| `storage_path` | Ścieżka do oryginalnego pliku (do ponownej ingestii/pobrania) |
| `created_at` | Czas rozpoczęcia ingestii |
| `completed_at` | Czas zakończenia ingestii |

**Zastąpienie wycofuje wiersz, który zastąpiło.** Każda ścieżka ingestii —
upload, CLI, przebieg synchronizacji — zapisuje *nowy* wiersz śledzący, a ingestia
z `replace=true` kasuje dokument wektorowy, który zastępuje, i wstawia jeden
nowy. Starszy wiersz zostaje więc jako opis wektorów, których nikt nie ma: jego
`chunk_count` nadal wlicza się do sum kolekcji, a jego widok sparsowanej treści
nie ma czego czytać. Dlatego zakończenie ingestii kasuje wiersze śledzące
wskazujące na zastąpiony dokument wektorowy, razem z ich zapisanymi kopiami pliku.
Bez tego katalog synchronizowany co noc raportował kolekcję rosnącą co noc
o własny rozmiar.

**Zsynchronizowany dokument nie zachowuje oryginału i mówi o tym.** Ścieżka
uploadu zapisuje kopię pod `rag/{collection}`, a synchronizacja nie: bajty
zsynchronizowanego pliku mieszkają w systemie, z którego przyszedł, a lustrzane
kopiowanie każdego z nich na dysk tego wdrożenia po to, żeby jeden przycisk
działał, jest kosztem per korpus, a nie per awaria. Dlatego `storage_path` jest
dla nich puste, a `has_file` jest fałszem, i to właśnie musi przeczytać
powierzchnia oferująca pobranie. **Ponowieniem jest ponowne uruchomienie
synchronizacji** — od [#990](https://github.com/vstorm-co/agenticos/issues/990)
pomija ona wszystko, co niezmienione, i pobiera ponownie dokładnie to, co nie ma
dokumentu, więc ponowienie czterech porażek z czterdziestu kosztuje cztery
transfery, a nie czterdzieści.

**Każda ścieżka otwiera wiersz, zanim plik zostanie zaindeksowany.**

Gdy zapis następował po fakcie, wiersz, którego zapis zawiódł — chwilowy problem
bazy, nazwa dłuższa niż kolumna — zostawiał dokument wektorowy zapisany i
nieśledzony. Kolejny przebieg `new_only` dopasowywał potem jego hash i *pomijał*
plik, zanim doszedł do zapisu, więc plik zostawał wyszukiwalny, niewidoczny
i nieusuwalny na dobre.

Najgorszym przypadkiem tej kolejności jest wiersz mówiący `processing` obok
dokumentu, który się skończył, a taki wiersz jest widoczny i da się go usunąć.

Synchronizacja przez konektory przestała zapisywać po fakcie w
[#992](https://github.com/vstorm-co/agenticos/issues/992), a synchronizacja
lokalnego katalogu w [#997](https://github.com/vstorm-co/agenticos/issues/997) —
co dało też wiersz i powód lokalnie zsynchronizowanemu plikowi, którego
parsowanie zawodzi. Nie miał ani jednego, ani drugiego, więc log synchronizacji
mówiący, że cztery z czterdziestu zawiodły, nie wskazywał żadnego z nich.

**Zsynchronizowany wiersz mówi, który plik śledzi**, w `source_path`:
`gdrive://<id>`, `s3://bucket/key` albo ścieżka bezwzględna dla synchronizacji
lokalnej lub z CLI. To właśnie wycofuje poprzednią próbę na *tym samym pliku* —
nieudane parsowanie nie zapisuje wektorów, więc wycofanie w `complete_ingestion`
nie ma do czego dopasować i kiedyś oba wiersze przeżywały, po jednym więcej na
każdą porażkę, każdy licząc się do `document_count` kolekcji
([#996](https://github.com/vstorm-co/agenticos/issues/996)).

**Upload nie zapisuje adresu** i dlatego niczego nie wycofuje. Jedyną jego nazwą
jest nazwa bazowa, a ta nie jest adresem: dwie osoby mogą wgrać różne pliki
`report.pdf` i, przy `replace=false`, chcieć, żeby istniały oba. Wycofywanie po
tej nazwie skasowałoby nieudany wiersz pierwszej z nich — jej diagnozę, jej
ponowienie i jej zapisany plik — dla wywołującego, który o nic takiego nie
prosił. Adres `NULL` nie pasuje do żadnego porównania, co jest tu odpowiedzią
pożądaną, a nie taką, którą trzeba obchodzić, i jest tym, co ma każdy wiersz
zapisany przed powstaniem tej kolumny.

Cztery rzeczy decydują o tym, co wycofanie może zabrać, i każdą z nich najpierw
zrobiono źle:

- **Po adresie, nigdy po nazwie pliku.** To ta sama kolizja, którą
  [#990](https://github.com/vstorm-co/agenticos/issues/990) usunęło po stronie
  wektorów, osiągnięta z drugiej strony: `a/readme.md` i `b/readme.md` w jednym
  buckecie dzielą nazwę bazową, więc dopasowanie po nazwie kasuje wiersz drugiego
  pliku.
- **W zakresie nowego wiersza, nigdy po nazwie kolekcji.** Nazwa nie jest
  unikalna, więc dwie organizacje albo dwie bazy jednej mogą synchronizować do niej
  tę samą ścieżkę. Wiersz przypisany do bazy wycofuje tylko wiersze, które ta baza
  wyświetla — własne i niezaklasyfikowane wiersze swojego tenanta — a wiersz bez bazy
  tylko wiersze bez bazy własnej organizacji
  ([#2747](https://github.com/vstorm-co/agenticos/issues/2747)).
- **`ERROR`, a nie „nie ma id wektorowego”.** To są różne zbiory, a traktowanie
  ich jako jednego to wyścig: wiersz `PROCESSING` należy do próby, która wciąż
  trwa, i przy dwóch nakładających się ingestiach jednego source'a druga
  skasowałaby żywy wiersz pierwszej — po czym pierwsza kończy, zastępuje wektory
  i nie znajduje wiersza do domknięcia.
- **Nieudane *zastąpienie* to nie nieudana ingestia.** `ingest_file` wstawia nowy
  dokument, zanim skasuje ten, który zastępuje, więc kasowanie, które rzuci
  wyjątek, zwracało kiedyś błąd, mimo że wektory już tam były — wiersz `ERROR`
  bez id wektorowego, który kolejna próba by wycofała i osierociła je. Fakt, że
  wstawienie się powiodło, jest całą odpowiedzią: zalegający stary dokument
  trafia do logu, a duplikat, który ktoś widzi i może usunąć, nie jest porażką do
  raportowania.

Synchronizacja przez konektory nie zapisywała w ogóle żadnego wiersza do czasu
[#992](https://github.com/vstorm-co/agenticos/issues/992) — powyższe zdanie było
prawdziwe wyłącznie dla uploadu, CLI i synchronizacji *lokalnej*. Dokument
z folderu Drive był wyszukiwalny i niewidoczny: nieobecny w zakładce Documents
bazy wiedzy (`GET /kb/{kb_id}/documents` czyta `get_for_kb`), nieobecny we
własnym `document_count` kolekcji, nieosiągalny dla usunięcia, a porażka była
liczbą w logu synchronizacji, bez powodu per plik gdziekolwiek.

Nieudane ingestie da się ponowić przez `POST /rag/documents/{id}/retry`. Odczytuje
ono ponownie `storage_path` — kopię, którą upload zachował dokładnie na tę
okazję — i rozsyła parsowanie jeszcze raz, zastępując to, co zaindeksowała
nieudana próba. Dokument, który nie zawiódł, albo taki, który nie ma zapisanego
pliku — sprzed czasu, gdy uploady zaczęły zachowywać swoje, albo wciągnięty
przez synchronizację — jest odrzucany z 400, zamiast być przestawiony na
`processing`
([#441](https://github.com/vstorm-co/agenticos/issues/441)).

Własne ustawienia kolekcji są pod **Edytuj** (Edit) w nagłówku jej strony: nazwa,
provider embeddingów, klucz i adres (model zostaje taki jak przy tworzeniu, a
zmiana jest najpierw testowana) oraz sposób parsowania dokumentów. Kto może ją
przeszukiwać, jest pokazane, ale niezmienne; **Udostępnij** (Share) daje dostęp osobom i grupom.
**Prześlij z innymi ustawieniami…** (Upload with different settings…) w menu przycisku **Wgraj** (Upload) ustawia zmiany tylko dla kolejnych
uploadów i zostawia kolekcję bez zmian. Administrator wdrożenia, tworząc
kolekcję, widzi też **Każda organizacja (całe wdrożenie)** (Every organization (deployment-wide)): kolekcję app-scoped,
która może wskazywać tylko połączenia całego wdrożenia i providerów bez klucza.

W konsoli nieudany dokument ma ikonę ponowienia obok **Niepowodzenie** (Failed) dla każdego, kto
może edytować kolekcję. Ponowienie parsuje z ustawieniami kolekcji takimi, jakie
są w chwili kliknięcia, i zapisuje je na dokumencie. Skan, który zawiódł przy
wyłączonym OCR, ponawia się więc po włączeniu OCR, bez ponownego uploadu.
Ponowienie jest odrzucane, gdy obecny parser nie czyta już formatu pliku, a
dokument zachowuje swoje ustawienia. Ponowienie zastępuje tylko to, co zostawiła
jego własna nieudana próba; inny upload tego samego pliku zostaje na liście.

Zmiany oczekujące dla kolejnych uploadów (**Upload with different settings…** w menu przycisku **Wgraj**, potem **Zastosuj** (Apply))
dotyczą też ponowienia, zamiast tych, z którymi plik został przesłany. Gdy żadne
nie czekają - po **Cofnij** (Revert) - ponowienie czyta z samymi ustawieniami kolekcji.

Przez API `POST /rag/documents/{id}/retry` bez treści zachowuje zmiany, z
którymi plik został przesłany; `ingestion_override` w treści je zastępuje, a
pusty oznacza same ustawienia kolekcji. Ponowienie nigdy nie zastępuje innego
uploadu tego samego pliku, nawet gdy pierwotny upload prosił o zastąpienie: do
tego prześlij plik ponownie z `replace=true`. **Cofnij** w banerze usuwa oczekujące zmiany.

Ponowienie odrzuca też dokument organizacji nieprzypisany do żadnej bazy wiedzy: jego
chunki zostałyby zapisane dla całego wdrożenia, gdzie baza organizacji, która go
listuje, nie czyta, więc trzeba go przesłać jeszcze raz. Dokument bez organizacji
należy do bazy app-scoped, która tam czyta, i jest ponawiany
([#2568](https://github.com/vstorm-co/agenticos/issues/2568)).

### Co mówi nieudana ingestia { #what-a-failed-ingest-says }

`error_message` to zapisana kolumna, renderowana na stronie dokumentów
i w historii synchronizacji source'a wszystkim, którzy widzą kolekcję. Dlatego
niesie podsumowanie, a nie to, co akurat powiedział klient, który zawiódł:

```
The document could not be indexed (AuthenticationError) - check the
collection's embedding credential, then retry the upload. The worker log has
the full error.
```

Trzy części i każda jest tam z powodu. **Etap** — parsowanie, indeksowanie,
zapisanie wyniku albo cała synchronizacja — to jedyna rzecz, której czytający nie
odtworzy po fakcie, i to on oddziela plik, którego parser tej kolekcji nie czyta,
od poświadczenia, które provider odrzucił. **Typ wyjątku** jest zachowany, bo
nazwa klasy jest symbolem: mówi, że poświadczenie zostało odrzucone albo że usługa
wyżej przekroczyła czas, nie podając hosta, który to powiedział. **Rada** jest
tym, co czytający może faktycznie zrobić.

Jedna porażka jest raportowana przez maksymalnie trzy handlery — etap, który
rzucił, sprawdzenie, że zwrócona porażka to nie `done`, i zabezpieczenie flow — a
wiersz zatrzymuje **pierwszy**, który ją zapisze, bo jest najgłębszy
i najbardziej konkretny. Ponowienie czyści komunikat, więc kolejna próba zapisuje
własny.

Odmowa, którą ta platforma podniosła sama, jest przepuszczana w całości, bo jej
komunikat napisano tutaj i jest on najużyteczniejszą rzeczą do pokazania:
*„No embedding credential is configured for this collection”*, *„Organization
monthly budget exhausted: $40.15 spent of $40.00 limit”*.

Tym, czego **nie** zapisujemy, jest własny tekst klienta, który zawiódł. SDK
providera, `httpx`, `boto3` i klient Google Drive wkładają w komunikat swojego
wyjątku request, który właśnie wykonywały, co rutynowo oznacza endpoint,
wewnętrznego hosta, bucket albo URL z kluczem w query stringu — a w odróżnieniu od
ciała błędu HTTP kolumnę czyta się ponownie tygodnie później, przez każdego, kto
otworzy nieudany dokument.

Ten tekst nie ginie: każde z tych miejsc wywołania loguje go przez
`logger.exception`, więc log workera ma komunikat i traceback, a zadanie, które
rzuca ponownie, ma typ, komunikat i ostatnie ramki w swoim wierszu w
`background_jobs`, gdzie czyta je tylko właściciel wdrożenia. Miejscem, gdzie
kolumna i log są rozdzielane, jest `app/services/rag/failures.py`.

Log to mniejsza publiczność niż kolumna, a nie publiczność bezpieczna — traktuj
log workera jako coś, co czytają wyłącznie operatorzy, i zobacz [#440], żeby
dowiedzieć się, dlaczego filtr redakcyjny, który to wdrożenie dostarcza, obecnie
go nie czyści.

[#440]: https://github.com/vstorm-co/agenticos/issues/440


### Operacje synchronizacji { #sync-operations }

Operacje synchronizacji są śledzone przez model `SyncLog`, który zapisuje source,
tryb, łączną liczbę plików, liczniki plików wciągniętych, zaktualizowanych,
pominiętych i nieudanych oraz czasy. Historię synchronizacji obejrzysz przez
`GET /rag/sync/logs`.

**To, któremu zapisanemu dokumentowi odpowiada plik, jest jednym pytaniem, i to
zaindeksowanym.**

`IngestionService.existing_document` przekazuje je do `find_existing_document`
magazynu, które szuka dokumentu po jednym kluczu metadanych naraz —
`source_path`, potem `filename`, którego dokument nie zaadresował pod inną
ścieżką, potem `content_hash` — w takiej kolejności, zatrzymując się na pierwszym
trafieniu.

Odpowiada zarówno id dokumentu, **jak i** jego zapisanym `content_hash`, a te
dwie rzeczy wracają razem celowo: są faktami o *jednym* dokumencie. Wyliczone przez
osobne wyszukania z różnymi regułami mogłyby się nie zgadzać, więc synchronizacja
porównywała hash żywego pliku z hashem innego dokumentu i albo embedowała co noc
na nowo niezmieniony plik, albo pomijała zmieniony jako aktualny
([#548](https://github.com/vstorm-co/agenticos/issues/548)).

`PgVectorStore` obsługuje każde z tych wyszukań z indeksu **hash** na tym kluczu
metadanych. Hash, a nie btree, bo wyszukania są wyłącznie na równość, a
`source_path` jest nieograniczone — btree wysypałby się na swoim limicie rozmiaru
wiersza i pociągnął ingestię za sobą.

Indeksy budowane są razem z tabelą runtime'ową i dokładane do starszych kolekcji
przez migrację `0058_backfill_rag_lookup_indexes`. Dzięki temu sprawdzenie to
garść zaindeksowanych instrukcji, a nie — jak kiedyś — wczytanie całej tabeli
`rag_<collection>` do pamięci workera, raz na każdy wciągany dokument, na
kolekcji, która mogła trzymać setki tysięcy chunków
([#1102](https://github.com/vstorm-co/agenticos/issues/1102), czyli połowa
[#27](https://github.com/vstorm-co/agenticos/issues/27) dotycząca ingestii;
druga jego połowa spaginowała listowanie śledzonych dokumentów).

Fallback z klasy bazowej nadal odpowiada, czytając listowanie, na wypadek
magazynu, który nie ma indeksu, na którym mógłby się oprzeć.

`new_only` pomija plik, którego zapisany hash się zgadza, `update_only` pomija
plik niezmieniony i ignoruje nowy, a `full` zastępuje wszystko, co dopasuje.
Magazyn, który nie umie odpowiedzieć listowaniem, traktowany jest jako „brak
dopasowania”, a nie jako dopasowanie: nieudane zapytanie nie jest dowodem na to,
że dokumentu nie ma, ale zachowanie się tak, jakby dokument *był* obecny,
skasowałoby jakiś dokument.

**Oba flow, i muszą się zgadzać.** Jedna kolumna `sync_mode` zasila zarówno
lokalny katalog, jak i konektor, więc tryb znaczący dla każdego z nich co innego
jest defektem niezależnie od tego, co którykolwiek z nich robi sam.

Synchronizacja przez konektory nie implementowała z tego nic do czasu
[#990](https://github.com/vstorm-co/agenticos/issues/990). `sync_mode` docierał
wyłącznie do argumentu `replace` w `ingest_file`, a `ingest_file` nigdy niczego
nie pomija — więc przy domyślnym `new_only` poprzedni dokument nie był ani
znajdowany, ani kasowany, a przy każdym przebiegu wstawiana była **druga kopia**.

Tydzień nocnych synchronizacji to siedem kopii każdego chunka, rankowanych
przeciwko sobie w każdym wyszukiwaniu i każda opłacona w embeddingach. Stojący
obok licznik `skipped` był inicjalizowany i nigdy nie inkrementowany, czyli log
synchronizacji co noc zgodnie z prawdą raportował `skipped=0`.

To, gdzie zapada decyzja, różni się między nimi, bo pobranie bajtów zdalnego pliku
coś kosztuje. `update_only` nie potrzebuje bajtów, żeby pominąć plik, którego
nigdy nie widział, więc ta odpowiedź pada przed pobraniem; hash ich potrzebuje,
więc niezmieniony plik rozpoznawany jest po pobraniu, a przed embedowaniem, czyli
przed tą drogą połową.

Konektor, który podaje rewizję zmieniającą się razem z
treścią, tak jak hash treści Dropboxa, pozwala kolejnej synchronizacji pominąć
niezmieniony plik jeszcze przed pobraniem. Zapisany dokument bez `content_hash` jest wciągany
ponownie, a nie uznawany za aktualny: pominięcie pliku, który mógł się zmienić,
jest odpowiedzią, której nic potem nie koryguje. Plik, który został zastąpiony,
liczony jest jako **aktualizacja**, a nie ingestia, odczytywana z
`replaced_document_id`, a nie z własnego zdania wyniku.

**Dwie rzeczy o dopasowywaniu, i obie decydują o tym, czy dokument przeżyje.**

Przedostatnią deską ratunku dla `existing_document` jest dopasowanie po *nazwie
pliku* i istnieje po to, żeby plik wgrany przez przeglądarkę, a potem
zsynchronizowany z folderu, z którego pochodził, został zastąpiony, a nie
zduplikowany — upload zapisuje swoją nazwę pliku jako `source_path`, więc oba się
zgadzają i plik zostaje osiągalny po nazwie.

Dokument wskazujący **inny** adres nie jest do tego kandydatem. W buckecie
trzymającym `a/readme.md` obok `b/readme.md` drugi klucz znajdował po nazwie
dokument pierwszego, więc równa treść powodowała pominięcie, a różna zastąpienie
pierwszego — tak czy inaczej pierwsza synchronizacja nie umiała zachować obu
i nic o tym nie mówiła.

Ta sama kolizja dotyczyła dwóch lokalnych plików o jednej nazwie w różnych
katalogach.

I zastąpienie **wstawia, zanim skasuje**. To w `insert_document` liczone są
embeddingi, więc provider, który odmówił między tymi dwiema instrukcjami,
zostawiał kolekcję bez żadnego z dwóch dokumentów — na stałe, bo nieudana
ingestia jest zwracana, a nie rzucana, i nic jej nie ponawia. Oba dokumenty przez
czas trwania wstawienia to stan, który wyszukiwanie przeżyje; żaden — nie.

Historia źródła jest dostępna pod `GET /kb/{kb_id}/sync-sources/{source_id}/logs`.
Źródło musi należeć do tej bazy; w przeciwnym razie trasa zwraca **404**.
Każdy zapisany przebieg zachowuje swoją pierwotną bazę i organizację jako granicę
dostępu: przepięcie źródła nie udostępnia nowej bazie wcześniejszych prywatnych
przebiegów. Filtrowanie następuje przed limitem strony. Starsze przebiegi bez
zapisanej bazy pozostają przypisane przez swoje źródło.
Usunięcie zapisanej bazy archiwizuje historyczne powiązanie ze źródłem przed wyczyszczeniem identyfikatora bazy, więc historia nie staje się widoczna przez przepięte źródło.

Uzgadnianie dokumentów, przypisywanie niezmienionych dokumentów i śledzenie
wektorów używają zakresu dokumentów bazy docelowej. Przepięcie źródła czyści jego
stan pamięci synchronizacji i ostatni status; zakończenie przebiegu przyjętego dla
starej bazy nie może ich przywrócić.

### Czego source synchronizacji nie może rozstrzygać { #what-a-sync-source-is-not-allowed-to-decide }

!!! danger "Ktokolwiek może wrzucić plik do współdzielonego folderu, wybiera ciąg znaków, który obsłuży kolejna synchronizacja"

    Dwa z tych ciągów brano kiedyś za dobrą monetę: nazwę pliku, która była
    ścieżką (`../../../../home/app/.ssh/authorized_keys` to legalna nazwa
    w Drive), oraz id folderu, które docierało do języka zapytań Drive.
    `remote_names.py` odrzuca oba, a o tym, gdzie ląduje bajt, decyduje
    `BaseSyncConnector` - nie konektor - więc konektor dodany później dziedziczy
    tę odmowę, zamiast musieć o niej pamiętać.

Zawartość source'a nie jest czymś, czemu wdrożenie ma ufać, a przy folderze
Drive współdzielonym poza organizację nie należy nawet do tenanta:
współdzielenie jest tym, *do czego* służy współdzielenie folderów.

!!! danger "Nazwa pliku jest etykietą, a nie składnikiem ścieżki"

    `../../../../home/app/.ssh/authorized_keys` to legalna nazwa pliku w Drive,
    a konektor zapisywał `dest_dir / file.name` dosłownie — poza katalogiem
    tymczasowym, który zrobił worker, wszędzie tam, gdzie jego uid mógł pisać,
    a potem stamtąd wciągał.

Nazwa jest teraz redukowana do swojego ostatniego składnika, a wynik *rozwiązany
i potwierdzony* jako dziecko katalogu synchronizacji. Dzięki temu `..`, jego
kodowania, jego sobowtóry i symlink siedzący już w katalogu są **jednym
pytaniem**, a nie listą pisowni, za którą trzeba nadążać.

Nazwa, która nie jest żadnym składnikiem — `..`, `.`, `/` — jest odrzucana.
Wszystko inne ląduje w środku jako jeden plik.

**Miejsce docelowe to odpowiedź `BaseSyncConnector`, a nie konektora.**
Implementacja dostaje ścieżkę i do niej pisze (`_fetch`), i to właśnie sprawia,
że konektor dodany później dziedziczy tę odmowę, zamiast musieć o niej pamiętać.

**Id folderu dociera do języka zapytań.** Zapytanie Drive opakowuje id rodzica
w apostrofy, więc `x' in parents or name contains 'salary` jest poprawnym,
szerszym zapytaniem. Id folderu jest teraz sprawdzane względem tego, co Google
może wydać — litery, cyfry, `-` i `_` — tam, gdzie budowane jest zapytanie, czyli
w jednym lejku, przez który przechodzą zarówno skonfigurowany folder, jak i id
każdego podfolderu. `validate_config` zadaje to samo pytanie, więc na wrogą
wartość odpowiada route, który ją przyjął, a nie log synchronizacji godzinę
później.

**Source Google Drive działa na własnym poświadczeniu albo wcale.** Konektor
spadał kiedyś na `GOOGLE_DRIVE_CREDENTIALS_FILE`, ilekroć brakowało
`service_account_json`, co oznaczało, że id folderu tenanta wybierało to, co
listowało się pod kontem serwisowym *operatora*, i to, co temu kontu
udostępniono. Tego spadku już nie ma; to ustawienie służy teraz wyłącznie
poleceniu CLI `rag-sync-gdrive`, które operator uruchamia z własnej powłoki.

### Poświadczenie jest sekretem w vault, a nie polem konfiguracji { #the-credential-is-a-vault-secret-not-a-config-field }

!!! danger "Poświadczenie nigdy nie trafia do `CONFIG_MODEL` konektora"

    `sync_sources.config` mówi, jak *znaleźć* dokumenty. Tym, co uwierzytelnia,
    jest sekret w vault, który source wskazuje w `secret_id` - i nie ma
    fallbacku obowiązującego dla całego wdrożenia, bo fallback oznacza, że id
    folderu jednego tenanta wybiera to, co jest czytane pod tożsamością
    operatora.

To, co source wskazuje w `secret_id`, to `gcp_service_account` dla Drive, para
`aws_credentials` dla S3 albo `git_token` dla repozytorium Git, deklarowane przez
konektor jako `SECRET_KIND` i podawane kreatorowi jako `secret_kind` na listingu
konektorów.

Kiedyś siedziało to w `config`, zaszyfrowane przez `app/core/crypto.py` — jeden
klucz Fernet obowiązujący dla całego wdrożenia nad poświadczeniem każdego
tenanta, czyli dokładnie ta słabość, którą vault ma usuwać, i jedyne miejsce,
w którym zdanie z `CLAUDE.md` o tym, że „nie ma drugiego mechanizmu”, było
nieprawdziwe. Tego modułu już nie ma
([#937](https://github.com/vstorm-co/agenticos/issues/937)). Wynikają z tego trzy
rzeczy:

- **Poświadczenie dodaje się raz i się je referencjonuje.** Pięć baz wiedzy
  zasilanych z jednego folderu Drive oznaczało kiedyś ten sam JSON wklejony pięć
  razy, rotowany pięć razy i odwoływany w pięciu miejscach. Sklonowanie
  integracji kopiuje teraz referencję.
- **Kreator proponuje to, co ma organizacja**, przefiltrowane do rodzaju,
  którego potrzebuje konektor, i linkuje do Vault, kiedy nie ma nic —
  `InlineSecret` nie jest tu używany, bo obsługuje wyłącznie `api_key`, a konto
  serwisowe to wielopolowy formularz, którego uczciwym miejscem jest Vault.
- **Serwis odrzuca konfigurację niosącą poświadczenie.** Na wysłanie starych nazw
  pól odpowiada „poświadczenie nie trafia do konfiguracji source'a”, zamiast je
  wyrzucać, przez co source zapisywał się, a potem nie umiał się uwierzytelnić.

Odczyt dzieje się tam, gdzie jest sesja i tenant: worker odpieczętowuje sekret
dla własnej organizacji source'a i podaje go konektorowi obok konfiguracji.
Konektor nie może sam sięgnąć do vault, a source, którego sekret usunięto, nie
synchronizuje się dalej — konektory nie mają fallbacku obowiązującego dla całego
wdrożenia i nie wolno im takiego dorobić.

### Kto ostatecznie może przeczytać to, co source wciągnął { #who-ends-up-able-to-read-what-a-source-ingested }

**Granicą uprawnień jest kolekcja, a zasięg source'a to uprawnienia jego
poświadczenia zawężone jego własną konfiguracją.** Source synchronizacji wciąga
dokładnie do jednej kolekcji, dostęp rozstrzygany jest na poziomie kolekcji
(zobacz [Kto może sięgnąć po kolekcję](#who-may-reach-a-collection)), a wewnątrz
niej nie ma izolacji per dokument — więc **wszystko, co ten source przeczyta,
staje się czytelne dla każdego, kto może przeczytać tę kolekcję.**

Dwie połowy tego zasięgu nie są równie niezawodne i to jest ta część warta
wiedzenia.

Source Drive ograniczony jest swoim `folder_id`, a source S3 swoim `bucket`
i `prefix`, więc szerokie poświadczenie wycelowane w jeden folder wciąga jeden
folder.

Ale `config` to pole na wierszu, edytowalne przez każdego, kto ma
`collections:edit` na tej kolekcji.

!!! warning "Konfiguracja zawęża zasięg i nie można na niej polegać, że utrzyma go wąskim"

    Własne uprawnienia poświadczenia są sufitem, którego nic w tym produkcie nie
    podniesie.

    Token Confluence ważny na całą instancję, na source'ie, który ktoś później
    przeceluje na szerszą przestrzeń, publikuje całą instancję każdemu członkowi
    mającemu `collections:view`. Ten sam token ograniczony do jednej przestrzeni
    nie może tego zrobić, cokolwiek mówi konfiguracja.

To jest decyzja, którą ktoś musi podjąć, a odpowiedzią platformy jest uczynienie
jej **jawną, a nie sprytną**. Alternatywa — lustrzane odbicie własnych ACL-i
każdego source'a w magazynie i filtrowanie przy retrievalu — nie jest na mapie
drogowej, a powody warto wypowiedzieć, żeby nie proponowano jej ponownie jako
oczywistej wygranej:

- **Nie ma mapy tożsamości.** ACL SharePointa wskazuje principale Entra, ACL
  Confluence wskazuje konta Atlassiana i żadne z nich nie jest wierszem
  `organization_members`. Zgadywanie odpowiedniości po adresie e-mail to sposób,
  w jaki platforma daje niewłaściwej osobie dostęp do właściwego dokumentu.
- **ACL to ruchomy cel.** Uprawnienie zmienione w źródle jest tutaj niewidoczne
  do kolejnej synchronizacji, więc odbity ACL to *nieaktualna autoryzacja* —
  gorsza niż żadna, bo wygląda jak odpowiedź.
- **Crawler nie ma żadnego ACL-a**, a ACL repozytorium gita należy do platformy
  hostingowej, a nie do dokumentu. Model, który działa tylko dla dwóch
  z kandydujących konektorów, nie jest modelem.

Stąd reguła dla tego, kto tworzy source, i rzecz, którą musi powiedzieć krok
kreatora: **zawęź poświadczenie, a nie tylko konfigurację.** Konto serwisowe
udostępnione do jednego folderu, aplikacja Entra z zatwierdzeniem na jedną witrynę
zamiast na tenanta, aplikacja Dropbox z dostępem App folder, token Confluence ograniczony do jednej przestrzeni — to jest
ta połowa zasięgu, której edycja source'a nie poszerzy. Wycelowanie szerokiego
poświadczenia w kolekcję `personal` zawęża grono czytających, ale nie to, co
wciągnięto; wąskie poświadczenie na kolekcji `org` to kształt, do którego warto
dążyć.

**To, kto tak zdecydował, jest odnotowane.** Utworzenie, sklonowanie,
przecelowanie i usunięcie source'a zapisują po jednym wpisie audytowym -
`sync_source.created`, `.updated`, `.deleted` - wskazującym aktora, konektor,
kolekcję i *id* sekretu, nigdy dokumentu konfiguracji. Aktualizacja przenosząca
source do innej kolekcji odnotowuje też tę, którą opuścił, bo inaczej zmiana
nazwy i zmiana publiczności są tym samym wpisem. Klon odnotowywany jest jako
utworzenie wskazujące wiersz, z którego pochodzi: celuje poświadczenie, które
ktoś już zawęził, w inną kolekcję, więc jego publiczność się zmienia, a w samym
poświadczeniu nie zmienia się nic (#983).

**I mówi się to przed faktem, a nie tylko po nim.**

Ostatni krok kreatora — ten, który rozstrzyga o kolekcji — wymienia poświadczenie
i publiczność *razem*, bo decyzją jest ta para:

> *"&lt;credential&gt; can read whatever it has been granted, and everything it
> ingests becomes searchable in &lt;collection&gt; by …"*

Konektor, który uwierzytelnia się niczym, nie ma poświadczenia do wymienienia
i zdanie żadnego nie wymyśla. Nie wymienia też takiego, na które czytający nie ma
`secrets:view`.

Każdy zasięg kończy to zdanie inaczej — `personal` to jego właściciel, `org` to
wszyscy, którzy mogą zobaczyć kolekcję, `app` to ktokolwiek we wdrożeniu — a
integracja niepodpięta pod żadną bazę wiedzy mówi, że nic jeszcze nie może jej
przeszukać.

Zdanie nie czeka na *picker* kolekcji, który pojawia się wyłącznie tam, gdzie
jest więcej niż jedna kolekcja do wyboru. Przypadkiem, z którego to zgłoszono,
jest baza wiedzy oferująca dokładnie jedną, gdzie nie ma czego wybierać,
a konsekwencja jest ta sama (#982).

Klonowanie mówi to samo, i z powodu podanego wyżej: to jedyny sposób, żeby
zmienić publiczność source'a z własnego UI tego produktu. Przecelowanie
istniejącego to `PATCH` na `collection_name` do `/rag/sync/sources/{id}`. Edytor
source'ów w zakładce **Sync** bazy wiedzy go nie wysyła, a własny
`PATCH /kb/{kb_id}/sync-sources/{source_id}` tej bazy odrzuca `collection_name`
wskazujące inną bazę - więc przecelowanie jest osiągalne przez API i CLI, gdzie
odnotowuje je powyższy wpis audytowy.

### Co jest winien nowy konektor { #what-a-new-connector-owes }

Konektor to `list_files` + `_fetch` + `CONFIG_MODEL`, a wywołania API są tanią
częścią. `CONFIG_MODEL` to model Pydantica opisujący pola konfiguracji; listing
publikuje jego `model_json_schema()` jako `config_schema`, więc kreator rysuje
formularz przez `SchemaForm` - ten sam kształt, który publikuje capability
([#1093](https://github.com/vstorm-co/agenticos/issues/1093)).

**Magazyn obiektowy to jeszcze mniej**: S3, Azure Blob i GCS to jeden konektor
z trzema klientami, więc `ObjectStoreConnector` trzyma pętlę listowania, adres
`<scheme>://<container>/<key>` i pomijanie markerów katalogów, a podklasa
dostarcza klienta, `SCHEME` i to, które pole `CONFIG_MODEL` wskazuje kontener -
`bucket` dla S3 i GCS, `container` dla Azure. `S3Connector` jest taką podklasą
([#988](https://github.com/vstorm-co/agenticos/issues/988)); jego dwa haki są
celowo blokujące, bo blokujące są wszystkie trzy SDK, a wspólna klasa uruchamia
je na wątku roboczym.

Trzy rzeczy nie są tanie, a konektor bez nich jest rachunkiem albo
niespodzianką, a nie funkcją:

- **Sygnał zmiany.** Ścieżka synchronizacji porównuje go od
  [#990](https://github.com/vstorm-co/agenticos/issues/990), a tym, co porównuje,
  jest `content_hash` bajtów — co oznacza, że pobiera plik, żeby dowiedzieć się,
  że był niezmieniony. To oszczędza embedding, ale nie transfer. Konektor, który
  umie odpowiedzieć na pytanie „zmienione?” *bez* bajtów, powinien napisać to
  w swoim docstringu — token `delta` z Grapha, `version.number` strony, sha
  commita, HTTP-owy `ETag` — bo sygnał, który flow umie przeczytać przed
  pobraniem, jest różnicą między nocną synchronizacją kosztującą jedno listowanie
  a taką, która kosztuje cały folder. `content_hash` jest awaryjnym rozwiązaniem
  tam, gdzie zdalny system naprawdę nie oferuje żadnego.
- **Poświadczenie zawężone na źródle.** Zobacz sekcję wyżej. `SECRET_KIND`
  konektora mówi, jakiego kształtu jest poświadczenie; nic w platformie nie umie
  powiedzieć, jak szeroko je wydano, i dlatego wskazówka należy do miejsca,
  w którym tworzy się source.
- **Liczba plików, o której ktoś pomyślał.** Odczyt listy dokumentów kolekcji to
  wciąż pełne skanowanie
  ([#27](https://github.com/vstorm-co/agenticos/issues/27)), więc konektor
  przynoszący tysiące plików czyni tę paginację pilną, a nie porządkową.
- **Listing, który wie, czy jest pełny.** Synchronizacja usuwa dokumenty, które
  jej source wprowadził wcześniej, a których już nie wypisuje, więc `list_files`
  zwraca `RemoteListing`, którego `complete` mówi, czy to, co wymienia, to
  wszystko. Listing, który dobiega końca albo rzuca wyjątek, jest kompletny
  z samej konstrukcji. Taki, który może zatrzymać się w połowie - crawler webowy
  na limicie stron albo za stroną, która przekroczyła limit czasu - zgłasza
  `complete=False`, a ten run niczego nie usuwa
  ([#984](https://github.com/vstorm-co/agenticos/issues/984)). Usuwanie jest
  zawężone przez `rag_document_claims`, a nie przez `source_path`: dwa source'y
  mogą zasilać jedną kolekcję i wymieniać ten sam dokument, więc każdy source,
  który go wymienia, zgłasza do niego roszczenie. Source, który przestaje go
  wymieniać, wycofuje swoje roszczenie, a dokument jest usuwany dopiero wtedy,
  gdy żaden source zasilający kolekcję nie zgłasza już do niego roszczenia
  ([#1879](https://github.com/vstorm-co/agenticos/issues/1879)).

**Konektor synchronizacji to nie serwer MCP.** MCP to sposób, w jaki agent sięga
po produkt *na żywo*, w trakcie runu; source synchronizacji to zaplanowane
masowe pobranie z wykrywaniem zmian, którego wyjściem są chunki w pgvectorze.
Notion-jako-narzędzie to serwer MCP; Notion-jako-korpus to konektor. Kilku
kandydatów jest uczciwie jednym i drugim, a pytaniem, na które trzeba odpowiedzieć
przed napisaniem któregokolwiek, jest to, którą połowę się buduje — zobacz
[mcp](mcp.md).

O tym, które konektory są budowane i w jakiej kolejności, rozstrzyga
[#938](https://github.com/vstorm-co/agenticos/issues/938): crawler webowy
([#984](https://github.com/vstorm-co/agenticos/issues/984), dostarczony jako
konektor `web` - zobacz
[konfigurację strony internetowej](howto/configure-sync-sources.md#website-setup)),
SharePoint i OneDrive ([#985](https://github.com/vstorm-co/agenticos/issues/985),
dostarczone jako konektor `sharepoint` - zobacz [konfigurację SharePoint
i OneDrive](howto/configure-sync-sources.md#sharepoint-and-onedrive-setup)),
Confluence ([#986](https://github.com/vstorm-co/agenticos/issues/986)),
dokumentacja repozytorium gita
([#987](https://github.com/vstorm-co/agenticos/issues/987)), a potem Azure Blob
i GCS, których warunek jest spełniony: `S3Connector` jest podklasą
`ObjectStoreConnector`, więc każdy z nich to klient i `CONNECTOR_TYPE`, a nie
druga kopia pętli listowania
([#988](https://github.com/vstorm-co/agenticos/issues/988)). Dropbox, spoza tej
listy, trafił do produktu jako konektor `dropbox` — zobacz [konfigurację
Dropboxa](howto/configure-sync-sources.md#dropbox-setup).

Notion, Slack i archiwa poczty rozstrzygnięto na razie **przeciw**, każde z powodem zapisanym
tam — dwa ostatnie dlatego, że rozmowa źle się wyszukuje, a integracje kanałów
już stawiają agenta *w* Slacku.

### Odmowa konektora wskazuje pole, którego dotyczy { #a-connectors-refusal-names-the-field-it-is-about }

`validate_config` odpowiada `ConfigRefusal` — zdaniem i polem, którego to zdanie
dotyczy — albo `None`, gdy konfiguracja jest do przyjęcia. Konektor wskazuje
własne pole `CONFIG_MODEL`; `SyncSourceService` osadza je względem dokumentu,
który wysłał kreator (`folder_id` → `config.folder_id`), i podnosi z
`refused_field`, więc dociera to do przeglądarki jako `details["fields"]` w tym
jednym kształcie, który czyta formularz (`app/core/field_errors.py`), a krok
konfiguracji zaznacza pole odrzucone przez konektor.

Kiedyś odpowiadało `(bool, str | None)`, a flaga ze zdaniem nie umie powiedzieć,
*które z czterech pól* było błędne. Powyższe sprawdzenie id folderu wiedziało,
czytający nie: kreator pokazywał jedną linię prozy pod czterema polami.

Wskazanie pola jest opcjonalne i to celowo. Konektor może odrzucić konfigurację,
nie obwiniając jednej jej części — łączność, która zawodzi, dwa poświadczenia,
które nie należą do tego samego konta — i `ConfigRefusal(message=...)` bez pola
jest tam uczciwą odpowiedzią. Wymyślenie nazwy pola wysłałoby kogoś do edycji
wartości, która została przyjęta. `checked_drive_folder_id` nie wskazuje żadnego
z tego samego powodu: odpowiada trzem odbiorcom, a tylko do jednego z nich
wysłano formularz do oznaczenia.

### Opis obrazów { #image-description }

Przy przetwarzaniu dokumentów zawierających obrazy system może opcjonalnie
opisać obrazy, korzystając ze zdolności wizyjnych LLM-a. Opis obrazów jest
ustawieniem per kolekcja: włącz go w sekcji **Czytane przez model** dialogu
Create albo Edit bazy wiedzy i wybierz tam profil modelu ze zdolnością wizyjną.
Ta sekcja nie jest zwinięta razem z pozostałymi szczegółami parsowania, bo każdy
odczytany przez nią obraz to wywołanie modelu rozliczane na jego klucz; prompt,
temperatura, reasoning i minimalny rozmiar obrazu czekają w jej **Ustawieniach
modelu**.

Nowa baza wiedzy startuje z włączonymi **Opisuj obrazy** i **Czytaj zeskanowane
strony (OCR)**, bo baza bez nich pomija w indeksie podpisy diagramów i słowa
skanów. Model nie jest wybierany za nikogo: żaden profil nie mówi, że czyta
obrazy, więc Create czeka, z informacją pod pickerem, aż model zostanie wybrany
albo oba przełączniki wyłączone. Baza wiedzy utworzona przez API bez konfiguracji
ingestii nie czyta ani jednego, ani drugiego.

Picker jest ten sam, którego używa builder agentów, więc provider, model i jego
klucz da się zdefiniować bez wychodzenia z dialogu — wdrożenie bez żadnego
profilu modelu nie jest ślepą uliczką. Czego nie oferuje, to usunięcie profilu:
to należy tam, gdzie zarządza się modelami organizacji, a profilu, którego
używają agenci, w ogóle nie da się usunąć.

PyMuPDF nie ma własnego OCR: przy włączonym **Czytaj zeskanowane strony (OCR)**
strona prawie bez tekstu trafia do tego samego modelu co obraz, więc ten
przełącznik stoi w tej samej sekcji i też wymaga modelu. Opisywanie obrazów
pozostaje osobnym wyborem: kolekcja PyMuPDF może czytać swoje skany bez
opisywania obrazów. LiteParse, Docling i LlamaParse czytają skany same, bez
modelu. Nie ma domyślnego modelu organizacji: dopóki żaden nie jest wybrany,
zapisanie takiej kolekcji oraz przesłanie, ponowienie lub synchronizacja do niej
są odrzucane komunikatem wskazującym to ustawienie.

Parser wyciąga obrazy tylko wtedy, gdy opis obrazów jest włączony. PyMuPDF bierze
obrazy, które strona faktycznie rysuje, razem z obrazami wbudowanymi w treść, a nie
wszystkie obrazy z jej zasobów - niektóre eksporty wymieniają na każdej stronie
wszystkie obrazy dokumentu. LiteParse i Docling przekazują obrazy, które znalazły,
razem z własnym wynikiem. Identyczne bajty obrazu są opisywane raz na dokument.

PyMuPDF renderuje też jako obraz rysunek, który strona składa z linii i kształtów,
na przykład schemat połączeń albo schemat blokowy. Wiersz tekstu wewnątrz rysunku,
który jest sam w swoim kształcie, na przykład nazwa pola, idzie razem z rysunkiem i
znika z tekstu, podobnie jak etykiety stojące obok siebie w jednym rzędzie i etykieta,
którą PDF łączy z nimi tuż obok rysunku, na przykład napięcie podpisane za strzałką.

Akapit wewnątrz rysunku, rząd komórek wydzielony jego liniami, na przykład w tabelce
rysunkowej, i tekst tuż obok niego są renderowane razem z rysunkiem i zostają tekstem.

Tabela, którą PyMuPDF tam znajdzie, jest uznawana za linie rysunku tylko wtedy, gdy
jej komórki przecinają linie krzywe lub ukośne, jak zaciski na schemacie połączeń;
tabela z haczykiem albo zaokrąglonym obramowaniem zostaje tabelą. Obramowanie tabeli
i ramka wokół obrazu nie są rysunkami, podobnie jak ramka wokół sekcji tekstu, także
podzielona na wiersze tak, jak edytor tekstu eksportuje obramowane pole: jej
nagłówek i akapity zostają tekstem. Tabela odczytana przez LiteParse zostaje
tabelą, także gdy jej komórki są cieniowane lub scalone w pionie.

Części jednego rysunku, których obszary na
siebie nachodzą, są jednym rysunkiem, renderowanym raz. Obrócona strona nie jest
przeszukiwana pod kątem rysunków, podobnie jak strona, której kształty i linie
wymagałyby ponad miliona porównań.

Kształt narysowany pod słowami biegnącego tekstu, jak strona internetowa rysuje chip
z kodem albo zakreślenie o prostych lub zaokrąglonych rogach, jest tłem tekstu, a
nie rysunkiem.

#### Co PyMuPDF opisuje zamiast obrazu { #what-pymupdf-describes-for-a-picture }

Obraz w PDF często nie jest tym, co pokazuje strona: zdjęcie wklejone na część
schematu, strzałka albo podpis narysowane na zrzucie ekranu, białe pole zasłaniające
jego część albo ścieżka przycięcia, która go kadruje. PyMuPDF rozstrzyga dla każdego
obrazu, który rysuje strona:

| Co strona robi z obrazem | Co jest opisywane |
|--------------------------|-------------------|
| Nic na nim nie narysowano | Zapisany obraz z przezroczystością nałożoną na białe tło. Rysunek kreskowy zapisany jako czarny tusz z maską przezroczystości nie trafia już do modelu jako czarny prostokąt |
| Coś na nim narysowano albo napisano, albo przycina go ścieżka przycięcia | Render strony w widocznej części, w rozdzielczości samego obrazu, ograniczony jak podgląd strony |
| Obrazy nachodzące na siebie, z rysunkami na nich (zrzut ekranu z powiększonym wycinkiem) | Jeden wspólny render; każdy z nich jest pomijany jako **grouped** |
| Zasłonięty przez późniejszy obraz, widoczny wewnątrz renderowanego obrazu, umieszczony ponownie w tym samym miejscu albo całkowicie wycięty | Nic: pomijany jako **hidden**, **folded**, **duplicate** albo **clipped** |
| Wydrukowany na nim tekst główny (tło) albo grupa większa niż maksymalny rozmiar | Obrazy po kolei, jak wyżej |

Obrócona strona, obrócony albo pochylony obraz i obraz, którego nie da się dopasować
do tego, co rysuje strona, są opisywane tak, jak zostały zapisane. Pasek z gradientem
liczy się jako obraz, bo PyMuPDF wymienia go wśród obrazów. Podgląd uploadu pokazuje
każdy obraz, który nie jest opisywany osobno, z powodem i obrazem, który go opisuje.

#### Gdzie trafia opis { #where-a-description-goes }

Każdy opis jest zapisywany **tam, gdzie leży jego obraz**, jako osobny akapit, w
znaczniku, który wskazuje zapisany obraz:

```text
Dojazd

<image_description id="5f0c2a8e-1b7d-4c3e-9a51-2d6f8e0b4c17">Rozkład autobusu 12 - odjazdy 07:15, 07:45, 08:15 z dworca</image_description>

Ceny
```

Strona jest **dzielona na chunki, zanim obrazy zostaną opisane**. Każdy obraz
najpierw zajmuje swoje miejsce jako znacznik, którego żadna strategia nie tnie;
opis dołącza potem do chunka, który ten znacznik zawiera. Chunk z obrazami jest
więc dłuższy od rozmiaru chunka o ich opisy, a chunki pokazane w podglądzie to te
same chunki, które trafiają do indeksu. Dopiero gdy kilka długich opisów wydłuży
chunk ponad dwukrotność rozmiaru chunka, jest on cięty ponownie, między opisami,
żeby przeczytał go także model embeddingów o krótkim wejściu. Chunk, który
zawierał tylko obraz bez opisu, jest pomijany.

Znacznik to jedna linia: odpowiedź modelu jest sklejana w jedną linię, `&`, `<` i
`>` są zamieniane na encje, niewidoczne znaki formatujące są usuwane, a po
rozmiarze chunka opis jest ucinany z `…`, więc chunk mieści swój tekst i do drugiego
tyle opisu. Podgląd pokazuje do 4000 znaków opisu. Obraz narysowany dwa razy jest opisany w obu
miejscach za jedno wywołanie modelu. `image_count` chunka to liczba opisów w tym
chunku. Dokumenty zaindeksowane przed tą zmianą zachowują linie `[Image: …]`, dopóki
nie zostaną zaindeksowane ponownie.

| Parser | Jak znajdowane jest miejsce |
|--------|-----------------------------|
| PyMuPDF | Z geometrii strony, w obu formatach wyjścia: przed pierwszym tekstem poniżej górnej krawędzi obrazu w jego własnej kolumnie, z pominięciem nagłówków, stopek i tekstu narysowanego na samym obrazie, a gdy takiego nie ma, za ostatnim tekstem nad nim. Obraz, w którego kolumnie nie ma tekstu, zachowuje kolejność samego PyMuPDF, a rysunek trafia wtedy na koniec strony. Obraz wewnątrz tabeli trafia zaraz za tabelę. |
| LiteParse, `markdown` | Z odwołań LiteParse do obrazów (`![](img_p1_1.png)`). Odwołanie wewnątrz akapitu, wiersza tabeli lub bloku kodu stawia opis za tym blokiem. Żadne odwołanie nie trafia do chunka, przy opisie włączonym i wyłączonym. |
| LiteParse, `text` | Z bloków rycin LiteParse dopasowanych do linii, które zapisał. Na stronie z kilkoma kolumnami opis trafia za pas kolumn, a strona, której nie da się dopasować, dostaje opisy na końcu. |
| Docling | Z obrazów, które przychodzą w wyniku Doclinga. |
| Model wizyjny, serwer Markdown | Nie opisuje ich model kolekcji: te parsery zwracają Markdown bez obrazów. Model wizyjny sam wpisuje do strony, co pokazuje obraz (wbudowany prompt prosi o jedno zdanie w nawiasach kwadratowych). |

Znane ograniczenia, każde wynika z wyjścia samego silnika: LiteParse dzieli akapit
w miejscu, gdzie wypada górna krawędź ryciny, w obu formatach, więc opis może trafić
między dwie połowy zdania; LiteParse nie wyciąga obrazów zagnieżdżonych w obiekcie
formularza (form XObject); jego bajty obrazów są przeskalowane do rozmiaru, w jakim
strona je rysuje. Docling przycina obrazy do 144 dpi, potrafi połączyć stykające się
obrazy i nie podaje położenia na stronie dla obrazu w dokumencie Word (trafia on na
stronę 1). W naszych testach Docling nie wykrył obrazów, które PDF tylko umieszcza
jako zwykłe obrazy.

Docling wysyła obrazy w swoim wyniku, więc kolekcja, która opisuje obrazy, przesyła
i trzyma w pamięci więcej: około 90 MB dla 40-stronicowego dokumentu z 30 obrazami.
Worker odrzuca wynik większy niż `DOCLING_MAX_RESULT_MB` (domyślnie 256) i podaje
nazwę tego ustawienia; zobacz [Konfigurację](configuration.md).

Obraz może nieść dwie rzeczy, które mówi o nim jego dokument. **Link** narysowany
na nim, z co najmniej połową obszaru linku na obrazie, tak jak strona internetowa
łączy miniaturę z plikiem w pełnym rozmiarze, jest zapisywany w znaczniku jako
`link="https://…"` według [reguły linków](#links-in-indexed-text), gdy ma najwyżej
300 znaków: znacznik jest embedowany w całości, więc dłuższy link jest pomijany. Strona,
której obrazy i linki wymagałyby ponad miliona porównań, nie daje linku żadnemu
obrazowi.

**Tekst alternatywny** otagowanego PDF dla figury (`/Alt`, najwyżej 500 znaków)
trafia do modelu razem z obrazem jako opis autora, który może być błędny; opisem
nadal jest odpowiedź modelu. PyMuPDF dopasowuje tekst alternatywny do obrazu po
położeniu, LiteParse po kolejności, gdy strona ma tyle samo otagowanych figur co
obrazów, a obrazy stoją w jednej kolumnie albo w jednym rzędzie; obrazy obok
siebie w kilku rzędach nie dostają go wcale, bo kolejność drzewa pasowałaby do
nich na dwa sposoby.

Strona PyMuPDF, której obrazy i otagowane figury wymagałyby
ponad miliona porównań, nie daje tekstu alternatywnego żadnemu obrazowi.

Opis jest zapamiętywany dla obrazu razem z jego tekstem alternatywnym,
więc ten sam obraz z innym tekstem alternatywnym jest opisywany od nowa.

#### Gdy obrazu nie da się opisać { #when-a-picture-cannot-be-described }

| Co poszło nie tak | Co się dzieje |
|-------------------|---------------|
| Provider był chwilowo niedostępny: timeout, limit zapytań, błąd serwera (po własnych ponowieniach) | Obraz jest wysyłany ponownie, maksymalnie trzy próby w odstępie kilku sekund. Jeśli wszystkie trzy zawiodą, zostaje bez opisu; pozostałe są nadal opisywane |
| Model odrzucił ten obraz | Obraz zostaje bez opisu i nie jest wysyłany ponownie; pozostałe są nadal opisywane |
| Model odpowiedział pustym tekstem | Ten obraz zostaje bez opisu i nie liczy się jako nieopisany |
| Modelu w ogóle nie da się użyć: odrzucony klucz, model, który nie istnieje albo nie przyjmuje obrazów, wyczerpany limit | Dokument kończy się błędem z tym powodem i **nie** jest ponawiany. Synchronizacja zatrzymuje się na pierwszym takim dokumencie, a jej log podaje przyczynę. Model, którego nie znaleziono albo który nie przyjmuje obrazów, jest tak nazwany, więc wybierz taki, który czyta obrazy |
| Odmowa budżetu albo błąd samej platformy | Dokument kończy się błędem, jak przy każdym innym błędzie |

Ukończony dokument, którego obrazów nie udało się opisać w całości, pokazuje pod
statusem na stronie bazy wiedzy **Nieopisane obrazy: 2 z 6**, a API dokumentów
zwraca `ingestion_warnings.image_description` z polami `failed` i `total`. Do nieopisanych obrazów zaliczają się też te, których parser nie zdołał wyodrębnić.

Jeśli możesz edytować dokument i baza przechowuje oryginał, wybierz pod ostrzeżeniem
**Ponów brakujące opisy** lub wywołaj `POST /rag/documents/{id}/retry-pictures`.
Worker czyta oryginał z zapisanymi ustawieniami i wykorzystuje zachowane opisy.
Zmiana zestawu obrazów lub brak zapisanych opisów może zatrzymać próbę.
Gdy pojawią się nowe opisy, worker ponownie indeksuje dokument i aktualizuje licznik.
W przeciwnym razie dotychczasowy indeks i ostrzeżenie pozostają bez zmian.
Dostawca może naliczyć opłaty za opisy i embeddingi.

#### Minimalny i maksymalny rozmiar obrazu { #minimum-and-maximum-picture-size }

`image_description.prompt` to pytanie, które model dostaje przy każdym obrazie.
Wbudowany prompt prosi o wszystko, co obraz pokazuje, łącznie z drobnymi
szczegółami: jego rodzaj, cały tekst słowo w słowo, każdą wartość wykresu lub
tabeli z etykietą i jednostką, połączenia części diagramu i to, co pokazuje
zdjęcie. Prosi o najważniejsze na początku, zwykłymi zdaniami, w 4000 znaków, bo
opis trafia do indeksu jako jeden wiersz ucięty po rozmiarze chunka.

`image_description.min_image_area_percent` (domyślnie `0.5`, od `0` do `100`) pomija
obrazy narysowane mniejsze niż ten ułamek strony, zanim zostaną opisane: punktory,
ikony i linie. `0` opisuje wszystko.

`image_description.max_image_area_percent` (domyślnie `90`, od `0` do `100`) pomija
obrazy narysowane na większym ułamku strony: tło na całą stronę albo zeskanowana
strona pod własnym tekstem kosztuje wywołanie modelu i powtarza to, co strona już
mówi. Strona bez własnego tekstu zachowuje taki obraz, bo to wszystko, co mówi:
eksport z jednym obrazem na stronę albo skan czytany z wyłączonym OCR. `100` opisuje
każdy obraz.

Oba ustawienia dotyczą PyMuPDF, LiteParse i Doclinga, które podają, gdzie leży
obraz; konsola pokazuje stronę ze znajomymi obrazami oznaczonymi jako opisane albo
pominięte przy wybranych wartościach, a podgląd uploadu wymienia pominięte jako za
małe albo za duże.

#### Zachowane opisy i obrazy { #kept-descriptions-and-pictures }

Obrazy są opisywane **jeden po drugim**, a każdy opis jest zapisywany w chwili, gdy
model go poda. Dokument, który zakończy się błędem później, albo zostanie ponowiony
lub zaindeksowany ponownie, opisuje tylko brakujące obrazy. Odpowiedź jest zapisana
pod bajtami obrazu, modelem, endpointem, który go serwuje, oraz promptem
i ustawieniami modelu, więc zmiana
któregokolwiek z nich opisuje obrazy od nowa. System nie zapisuje nieudanych odpowiedzi.
Jeśli opisanie części obrazów się nie uda, system oznacza też poprawne puste
odpowiedzi, żeby pominąć te obrazy przy ponowieniu. W razie błędu OCR przy
ponowieniu poprzedni indeks pozostaje dostępny.

Każdy opisany obraz jest też zapisywany w magazynie plików wdrożenia, pod id, które
niesie jego znacznik. Narzędzie `view_picture` capability Knowledge otwiera obraz po
tym id: model widzi obraz, a czat pokazuje go z nazwą dokumentu i numerem strony.
Agent otwiera tylko obrazy dokumentów, do których sięga jego własne wyszukiwanie.
Podgląd dokumentu pokazuje zapisany obraz obok jego opisu.
Odpowiedź może pokazać obraz w tekście jako `![podpis](picture:<id>)`; jest on
serwowany pod `/api/v1/rag/pictures/<id>` każdemu, kto może czytać jego bazę wiedzy.

Opisy i obrazy należą do swojego dokumentu i są usuwane razem z nim, jego bazą
wiedzy lub organizacją. Synchronizacja przy każdym uruchomieniu tworzy nowy
dokument, więc synchronizowane dokumenty opisują swoje obrazy od nowa. Kopia, którą
`view_picture` pokazał w rozmowie, należy do tej rozmowy i zostaje z nią.

## Z kanału { #from-a-channel }

Plik wysłany do bota Slacka, Teams, Telegrama albo Mattermosta wchodzi tutaj, a nie obok.
Adapter pobiera go własnym poświadczeniem bota, plik przechodzi tę samą walidację
co upload z przeglądarki i staje się tym samym wierszem `ChatFile` — więc
powyższy routing stosuje się bez zmian, a kanał nie może stać się ścieżką
łagodniejszą.

Różni się wyłącznie to, jak wygląda odmowa: nie ma formularza, w którym można
pokazać błąd, więc plik, który był za duży albo miał nieobsługiwany typ, jest
wymieniony w odpowiedzi bota. Zobacz [Kanały](channels.md#files).

## Podsumowanie { #recap }

- Upload odpowiada **202**, a indeksowany jest w workerze, przekazany przez
  `spawn_after_commit`, żeby wiersz był trwały, zanim cokolwiek go poszuka.
- Parsowanie i I/O bajtów dzieją się na **dedykowanej, ograniczonej puli**, nigdy
  na współdzielonym executorze, który niesie też hashowanie haseł.
- **Jedna tabela na kolekcję**, tworzona w czasie działania, nienależąca do
  niczego w Alembicu — a nazwa musi być wolna, bo przestrzeń nazw wektorów jest
  globalna dla wdrożenia.
- Każdy flow workera buduje i **likwiduje własny engine**. Błąd połączenia
  w połowie dużego batcha ma właśnie taki kształt.
- **Poświadczenie jest sufitem; konfiguracja nie.** Związanie szerokiego tokena
  z kolekcją publikuje wszystko, po co ten token sięga, każdemu, kto może tę
  kolekcję zobaczyć.
