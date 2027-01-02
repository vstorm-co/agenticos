---
source_sha: "5cf8dfe3047d"
---

# Virtual Tables { #virtual-tables }

Ikonę tabeli wybierasz obok jej nazwy w szczegółach. Jej wiersz na [stronie głównej Tabel](#tables-home) oraz wiersz dashboardu używają tego samego symbolu. **Użyj domyślnej ikony** resetuje wybór; kolumny, rekordy i wersje schematu pozostają bez zmian. Kontrolka respektuje prawo zarządzania tabelą, także ograniczenia tablic zadań.

**Virtual table** to typowana tabela rekordów, którą organizacja trzyma dla swoich
agentów, [workflow](workflows.md) i integracji: zamówienia do uzgodnienia, pliki do przetworzenia,
leady do obsłużenia.

Tabele to metadane plus JSONB. Nic nie tworzy fizycznej tabeli SQL, więc założenie
tabeli kosztuje jeden wiersz, zmiana nazwy kolumny nie zmienia żadnego rekordu, a
żaden tenant nie może rozrastać katalogu bazy danych. Każdy odczyt i zapis przechodzi
przez jeden serwis, `VirtualTableService`, więc konsola, narzędzia agenta, węzły
workflow i publiczne API mają te same reguły. Ta strona opisuje serwis i jego trasy
HTTP pod `/api/v1/tables`; dokument OpenAPI jest ich kontraktem.


Obszar tabeli domyślnie wypełnia dostępne miejsce, bez przycisku rozszerzania. Na telefonie szczegóły rekordu wysuwają się od dołu, a na większym ekranie otwierają się z boku. Wiersze leżą bezpośrednio pod paskiem, bez drugiej ramki i pustego panelu z marginesami. Katalog wypełnia dostępną wysokość strony, i pokazuje paginację dopiero przy wielu stronach.

Na telefonie **Tabela** domyślnie pokazuje karty rekordów. Zapisany widok domyślny lub format wybrany w linku ma pierwszeństwo. Dotknij karty, żeby otworzyć szczegóły, lub zaznacz rekord polem wyboru. Ikona siatki włącza edycję komórek. Aby zobaczyć kompaktowe wiersze, w menu **Format** wybierz **Lista**. Na dole tabeli możesz wyszukiwać i dodawać rekordy.

Każda tabela pokazuje zablokowane pola `created_at`, `updated_at`, `created_by` i `updated_by` z rekordu. To te same właściwości, które są nad Markdownem, a nie edytowalne kopie w komórkach. Przed pierwszą aktualizacją `updated_at` pokazuje datę utworzenia. Pola pozostają widoczne po ukryciu kolumn użytkownika. Ich nazwy są zarezerwowane przy dodawaniu i zmianie nazw kolumn; istniejące starsze nazwy pozostają czytelne.

Typowaną **Wartość domyślną** ustawisz w ustawieniach lub przy dodawaniu kolumny. Nowe rekordy używają jej tylko po pominięciu pola; jawna wartość lub null ma pierwszeństwo. Domyślne opcje select mogą przy wysyłaniu schematu wskazywać ID albo etykiety; serwer zapisuje ID. Kolor opcji wybierzesz na liście opcji; **Automatyczny** zachowuje dotychczasową paletę. Zmiana koloru zachowuje identyfikatory i rewizję znaczenia kolumny.

Szybkie dodawanie jest bezpośrednio za załadowanymi wierszami, w ich obszarze przewijania. Eksport CSV w konsoli zawiera cztery właściwości rekordu. Eksport API zachowuje dotychczasowy format, chyba że podasz `include_metadata: true`. Przy tworzeniu tabeli z eksportowanego CSV pola systemowe są pomijane; importowane rekordy dostają nowe metadane systemowe.

W dokumencie Markdown wpisz `/` na początku wiersza, aby wyszukać blok: zadanie, nagłówek, listę, cytat, kod, separator, tabelę, zdjęcie, wideo lub link. Strzałki i Enter wybierają blok; Escape zamyka menu. Skopiowane zdjęcia można wkleić bezpośrednio do edytora. Zdjęcia PNG, JPEG, GIF i WebP do 100 MiB są przechowywane z tabelą, wliczane do jej limitu miejsca i objęte jej bieżącymi uprawnieniami dostępu. Pozostają dostępne po archiwizacji tabeli, również przez odwołania zachowane w historii rekordów.

Obraz z bazy wiedzy, który agent lub workflow zapisze jako `![podpis](picture:<id>)`, jest przy zapisie kopiowany do tabeli na podstawie dostępu zapisującego do bazy wiedzy, a potem pokazywany czytelnikom tabeli jak wklejone zdjęcie; obraz, którego zapisujący nie może odczytać, odrzuca rekord jako `INVALID_RECORD`. Jeden zapis kopiuje najwyżej 20 obrazów, każdy czytany raz, niezależnie od tego, ile rekordów i komórek go wskazuje. Krok workflow `convert.markdown_to_email` zamienia taką komórkę na treść e-maila z obrazami dołączonymi w treści, do wysłania przez Outlook.

Typy kolumn `user` i `agent` wskazują jednego członka organizacji lub dostępnego agenta AI; `multi_user` i `multi_agent` wskazują do 100 różnych osób lub agentów. Wybierasz je po nazwie z podpowiedzi z avatarami. Zapisane wartości to stabilne UUID, a członkostwo lub dostęp do agenta są sprawdzane przy zapisie i ustawianiu wartości domyślnej. Pojedyncze referencje obsługują `eq`, `ne`, `in` i `is_null`, a wielokrotne `contains` i `is_null`. Kolumn tożsamości nie można sortować.

**Szablony dokumentów** w polu Markdown otwierają bibliotekę tej kolumny. Zapisz bieżący dokument, dostosuj gotowy szablon, edytuj lub usuń nazwane szablony i wybierz domyślny. Domyślny szablon automatycznie uzupełnia nowe rekordy; jego edycja nie zmienia istniejących dokumentów. Każda kolumna mieści do 10 szablonów o łącznej długości do 100 000 znaków. Zwykłe właściwości rekordu są pokazywane nad treścią dokumentów w panelu rekordu.

Zaznaczanie rekordów pokazuje u dołu tabeli pływający pasek, który jej nie przesuwa: liczbę zaznaczonych rekordów, przycisk czyszczący zaznaczenie i **Usuń**. Zaznaczenie czyści też Escape, chyba że wcześniej obsłuży go otwarte menu, okno dialogowe albo pole, w którym piszesz.

Pierwsza kolumna numeruje wiersze; w tabeli, którą możesz edytować, numer wiersza zamienia się w jego pole zaznaczenia, gdy wskażesz wiersz, a gdy zaznaczysz choć jeden, pola widać przy wszystkich. Przycisk otwierania rekordu pozostaje przypięty obok, także po przewinięciu tabeli w poziomie, a na komputerze pojawia się po najechaniu.

Panel boczny rekordu pokazuje daty i autorów utworzenia oraz ostatniej zmiany, wraz z avatarami. Własna strona rekordu trzyma je w sekcji **Aktywność** (Activity): tytuł zmieniasz w miejscu, pola puste przy otwarciu czekają pod przyciskiem **Pokaż puste pola** (Show empty fields), a narzędzia dokumentu pojawiają się podczas pisania. Dokument z treścią otwiera się w Preview, a pusty w Write. Każdy nagłówek kolumny ma ikonę jej typu, także kolumny systemowe, a wybór widoku pokazuje, ile rekordów widok obejmuje.

Wiersz pod rekordami ma w każdej kolumnie napis **Oblicz**. Z jego menu wybierz, co ma liczyć: **Liczba**, **Puste** i **Wypełnione** dla każdej kolumny, **Zaznaczone** i **Niezaznaczone** dla kolumny tak/nie oraz **Suma**, **Średnia**, **Min** i **Maks** dla liczby, liczby całkowitej albo rollupu, zapisane tak jak komórki tej kolumny.

Tabela wczytuje rekordy stronami w miarę przewijania, więc wynik obejmuje rekordy wczytane do tej pory: dopóki nie wczyta wszystkich pasujących, wynik jest podkreślony kropkami, a jego podpowiedź i menu mówią, ilu rekordów dotyczy. Wybory są zapamiętywane dla każdej tabeli i widoku w tej przeglądarce; nie zapisują się w widoku, a inne osoby korzystające z tego widoku wybierają własne.

## Klienci zewnętrzni { #external-clients }

Źródło zapisu jest rejestrowane oddzielnie od osoby udzielającej uprawnień. Nowe zapisy przechowują `created_source` i `updated_source`: rodzaj, identyfikator i nazwę osoby, agenta, klucza API, workflow lub systemu. Konsola pokazuje avatar osoby, portret agenta albo ikonę API/workflow obok nazwy w kolumnach systemowych i właściwościach dokumentu. Utworzenie ustawia oba źródła; późniejsze zapisy zachowują twórcę. Starsze rekordy zachowują zapisaną osobę bez zgadywania historycznego źródła. Tych pól nie można ustawić przez dane rekordu ani Markdown.

Klucze API organizacji działają na `/api/v1/tables`. Wyślij
`Authorization: Bearer aos_…`; organizacja pochodzi z klucza. Odczyt wymaga
`tables:view`, zapis rekordów i schematu `tables:edit`, a utworzenie tabeli
`tables:create`. Obowiązują zarówno bieżący dostęp wystawcy, jak i zakres klucza.
Historia i potwierdzenia wskazują wystawcę; klucz nie rozszerza jego dostępu.
Niedostępna tabela zwraca `404`, brak uprawnienia kolekcji `403`, stara rewizja `409`,
a nieprawidłowe zapytanie lub rekord `422`. Ponowiony zapis z tym samym
`Idempotency-Key` i treścią zwraca pierwotny wynik bez kolejnego zdarzenia utworzenia.

`POST /api/v1/tables/{id}/records/query` przyjmuje `columns` (do 100 identyfikatorów
aktywnych kolumn) obok filtrów, sortowania, skip i limit. Odpowiedź zawiera tylko
wybrane komórki i etykiety powiązań. `null` zachowuje cały rekord; `[]` zwraca tylko
metadane. Kolumny obliczane są wyliczane przed projekcją, więc ich zależności nie
muszą być wybrane. Te same rekordy od razu widać w konsoli; asynchroniczne uruchomienie
wyzwalacza tabeli nie opóźnia odpowiedzi CRUD.

## Strona główna Tabel { #tables-home }

**Tabele** pokazują wszystkie tabele, które możesz otworzyć, na jednej liście, od
najnowszej zmiany; **Należy do** mówi, czyja jest każda z nich. **Filtry** zawężają
listę do **Moje** (tabele, których jesteś właścicielem, i Twoja tablica zadań),
**Organizacja** (tabele, które może otworzyć każdy w organizacji), **Agenci**
(tablice zadań agentów oraz tabele z rekordem, który agent utworzył lub zmienił jako
ostatni; rekord zmieniony później przez człowieka już się nie liczy), **Projekty** (tablice
zadań projektów i tabele połączone z projektem) albo **Udostępnione mi**, każda z
licznikiem. Tabela może się liczyć w kilku z nich. Filtr jest zapisany w adresie
(`?scope=`), więc link go otwiera.

**Nowa tabela** najpierw pyta, od czego zacząć: **Pusta tabela**, **Tablica zadań**
albo szablon. Szablon tworzy tabelę w jednym kroku i ją otwiera. **Notatka**, **Kalendarz**,
**Roadmapa**, **CRM** i **Notatki ze spotkań** przynoszą swoje kolumny i wspólne
widoki, z pierwszym jako domyślnym; zajęta nazwa dostaje kolejny numer. Status
**At risk** roadmapy jest żółty, a oś czasu go oznacza. **Tablica zadań** otwiera
Twoją własną tablicę zamiast tworzyć kolejną, a **Pusta tabela** otwiera okno kolumn.

**Sprinty** tworzą dwie tabele: backlog, którego rekordy dostają numerowany **Key**
i mają punkty, epik, osobę, agenta, daty i kolejność, oraz tabelę sprintów z ich
początkiem i końcem, z którą łączy się kolumna **Sprint** backlogu. Druga tabela
dostaje nazwę, którą konsola podaje w Twoim języku, z numerem, gdy jest zajęta.
Backlog otwiera się na **Sprint board**, która działa w sprintach, obok widoków
**Backlog** (rekordy bez sprintu), **By person**, **Timeline** i **All work**.

W widoku **Tabele** Twoja prywatna tabela zadań jest pierwsza, jeśli pasuje do
wyszukiwania i filtrów. Pozostałe tabele są uporządkowane od ostatnio zmienianych.
Liczą się też zmiany rekordów. Na każdej karcie widać właściciela, widoki, rozmiar
tabeli i autora ostatniej zmiany. Jeśli był nim agent, zobaczysz jego nazwę.
Na szerokim ekranie karta zaczyna się od trzech pierwszych kolumn i najnowszych
rekordów tabeli.
Opcja **Filtry** (Filters) pozwala zawęzić listę według właściciela.

Nad znalezionymi tabelami w sekcji **Strony** zobaczysz rekordy o pasujących
tytułach, od ostatnio zmienianych. Każdy wynik otwiera się jako [strona](#record-page).
Wyniki pochodzą tylko z tabel z kolumną dokumentu.

Trasy za nią: `GET /tables?scope=` z `sort=home`, licznikami `scopes`
i `previews=true` dla pierwszych wierszy na kartach,
`GET /tables/templates`, `POST /tables` z `template` oraz `GET /tables/pages?search=` dla stron po tytule.
Tytułem strony jest pierwsza kolumna tekstowa jej tabeli; wyszukiwanie czyta 200 tabel,
które zmieniono ostatnio.

## Jak zbudowana jest tabela { #how-a-table-is-built }

| Element | Czym jest | Tożsamość |
|---|---|---|
| **Table** | Nazwa, właściciel, widoczność i grants, jak w [pliku kontekstowym](context.md) | `id`, stałe |
| **Schema version** | Niezmienna migawka kolumn. Zmiana dodaje wersję N+1 | `version` |
| **Column** | Etykieta, typ, informacja czy może być pusta, opcjonalna wartość domyślna | `id`, stałe |
| **Option** | Jeden wybór kolumny typu select | `id`, stałe |
| **Record** | Wartości komórek kluczowane id kolumny, revision i opcjonalny `external_id` | `id`, stałe |

Wartości są kluczowane **id** kolumny, nigdy jej etykietą. Zmiana nazwy przepisuje więc
jedną wersję schematu i żaden rekord. Rekord pamięta wersję schematu, w której był
ostatnio zapisany.

Rekord przechowuje tylko komórki, które mają wartość. Komórka wysłana jako `null`
zostaje wyczyszczona, a odczyt nic dla niej nie pokazuje. Przy create wartość domyślna
kolumny wypełnia tylko komórki, które pominiesz; komórka wysłana jako `null` zostaje
pusta.

## Typy kolumn { #column-types }

| Typ | Zapisywany jako | Filtry |
|---|---|---|
| `text` | Tekst do 1000 znaków | `eq` `ne` `contains` `starts_with` `in` `is_null` |
| `long_text` | Tekst do 100 000 znaków | tak samo jak `text` |
| `rich_text` | Źródło Markdown do 100 000 znaków | tak samo jak `text` |
| `email` | Adres z jednym `@` i kropką w domenie, do 254 znaków | tak samo jak `text` |
| `url` | Adres `http` lub `https` z hostem, do 2048 znaków | tak samo jak `text` |
| `phone` | Cyfry, spacje i `+ ( ) - . /`, co najmniej pięć cyfr, oraz numer wewnętrzny, np. `x12` albo `ext. 12`, na końcu. Wklejona twarda spacja, myślnik typograficzny albo prefiks `tel:` zapisują się jako spacja, łącznik i nic | tak samo jak `text` |
| `number` | Skończona liczba | `eq` `ne` `lt` `lte` `gt` `gte` `in` `is_null` |
| `integer` | Liczba całkowita, co najwyżej 2^53 - 1 | tak samo jak `number` |
| `rating` | Liczba całkowita od 1 do 5 | tak samo jak `number` |
| `boolean` | `true` lub `false` | `eq` `ne` `is_null` |
| `date` | `YYYY-MM-DD` | tak samo jak `number` |
| `datetime` | ISO 8601 ze strefą czasową, zapisywany jako UTC | tak samo jak `number` |
| `single_select` | Id opcji | `eq` `ne` `in` `is_null` |
| `multi_select` | Lista id opcji | `contains` `is_null` |
| `link` | Lista do 100 id rekordów tabeli, z którą łączy | `contains` (id rekordu) `is_null` |
| `lookup`, `rollup` | Nic: wyliczane przy odczycie rekordu | brak |
| `formula` | Nic: wyliczana z pozostałych kolumn rekordu przy odczycie | brak |
| `autonumber` | Liczba całkowita, którą tabela nadaje każdemu rekordowi przy jego utworzeniu | jak `number`, bez `in` i `is_null` |

Tekst jest zapisywany dokładnie tak, jak został wysłany. Spacje na początku i na
końcu, podziały wierszy i wartości złożone z samych spacji to dane użytkownika, więc
nie są przycinane. Obowiązuje tylko limit długości, a znak NUL jest odrzucany, w komórkach i tak samo w nazwach, etykietach, opisach i
external id, bo PostgreSQL nie potrafi go zapisać.

Odrzucona wartość nazywa swoją kolumnę jej etykietą w komunikacie odmowy, a
`details.fields` zachowuje ścieżkę `values.<column id>`. W konsoli odrzucona
wartość zostaje w swojej komórce albo w polu panelu rekordu, z powodem pod spodem.

Porównania pasują tylko do komórek, które mają wartość. Puste znajdziesz przez `is_null`.
`contains` i `starts_with` przyjmują fragment wartości, więc `@example.com` znajdzie
w kolumnie `email` adresy w tej domenie.

Narzędzia tabel agenta i kroki tabel w workflow nazywają wybór etykietą opcji,
bez rozróżniania wielkości liter: po etykiecie zapisują i filtrują, a wybory rekordu
odczytują jako etykiety, także opcji zarchiwizowanej. Wartość, która nie wskazuje
żadnej aktywnej opcji, jest odrzucana wraz z listą opcji kolumny.

### Numery automatyczne { #automatic-numbers }

Kolumna **Numer automatyczny** (`autonumber`) nadaje każdemu nowemu rekordowi
kolejny numer w tabeli, zaczynając od 1, więc element może nazywać się `AOS-431`.
Opcjonalny `prefix`, czyli litera i najwyżej dziewięć liter lub cyfr, zmienia
tylko sposób wyświetlania: konsola i eksport pokazują `AOS-431`, a komórka, filtr
i sortowanie operują na `431`. Nikt nie zapisuje numeru, ani w konsoli, ani przez
API, ani agent, a przywrócenie rewizji go nie zmienia. Numer nigdy nie jest
nadawany dwa razy, nawet po usunięciu rekordu.

Dodanie kolumny albo przywrócenie
jej z archiwum numeruje rekordy, które numeru nie mają, od najstarszego, każdy
jako nowa rewizja. Kolumna może stać się tekstem, liczbą albo liczbą całkowitą;
żaden typ nie może stać się numerem automatycznym.

### Tekst formatowany i Markdown { #rich-text }

Wybierz **Tekst formatowany (Markdown)** (Rich text (Markdown)) dla notatek z nagłówkami, listami, zadaniami, tabelami, linkami i kodem. Kliknięcie komórki otwiera rekord. **Pisz** (Write) oferuje pole dokumentu i pasek pogrubienia, kursywy, linków, obrazów i filmów. **Podgląd** (Preview) używa renderera czatu dla linków i obrazów; bezpośrednie linki HTTP(S) do MP4, WebM lub Ogg stają się filmami z kontrolkami, bez autoodtwarzania. Surowy HTML nie jest wykonywany. Na szerszych ekranach **Expand editor** otwiera większy obszar pracy. Zapisane dokumenty zaczynają od podglądu; **Pisz** przełącza do edycji.

Kanban pokazuje kartę pod kursorem i docelową kolumnę, animuje przejście i od razu przenosi kartę na czas zapisu. Odmowa zapisu przywraca poprzednią kolumnę i zachowuje obsługę konfliktu. Menu Move to pozostaje dostępne z klawiatury.

Właściwości dokumentu są nad edytorem Markdown. **Utworzono**, **Ostatnia zmiana** i **Autor** pochodzą z rekordu i nie można ich zmienić przez Markdown. Data ostatniej zmiany uwzględnia zapis całego rekordu, także innych komórek; przed pierwszą zmianą pokazuje datę utworzenia.

Właściwości dokumentu przechowuj w typowanych kolumnach tabeli. Edytor Markdown nie dodaje ani nie edytuje już właściwości YAML. Nowe szablony notatnika zawierają tylko Markdown. Dotychczasowe nagłówki importowanych dokumentów są zachowywane podczas edycji treści, aby nie utracić danych historycznych. Automatyczne daty i tożsamości autorów nadal pochodzą z rekordu.

Domyślny szablon dokumentu wybierzesz przy tworzeniu kolumny rich text lub w **Kolumny** (Columns). Dostępne są pusty dokument, notatka, spotkanie i opis projektu; treść można dostosować. Szablon korzysta z istniejącego `default` kolumny: konsola, API i workflow stosują go przy tworzeniu, jeśli pominięto komórkę. Jawnie podana wartość, także pusty tekst, ma pierwszeństwo. Zmiana szablonu wpływa wyłącznie na nowe rekordy. **Użyj szablonu kolumny** zastępuje treść istniejącego dokumentu po potwierdzeniu i zachowuje właściwości. Zapytania tekstowe i konwersje działają jak wcześniej.

## Powiązania, odczyty i podsumowania { #links-lookups-and-rollups }

Kolumna `link` przechowuje rekordy innej tabeli albo tej samej, wskazanej przez
`link_table_id`. Zapis sprawdza, czy każdy rekord istnieje w tej tabeli i czy
zapisujący ją widzi, więc powiązanie nie pozwala sprawdzić, jakie id ma
prywatna tabela. Rekord zwraca swoje powiązania nazwane, w `links`, pierwszą
wartością tekstową każdego powiązanego rekordu, a w drugiej kolejności jego
zewnętrznym id. Powiązany rekord usunięty w międzyczasie po prostu znika.

`lookup` czyta jedną kolumnę powiązanych rekordów przez kolumnę powiązania tej
samej tabeli (`link_column_id`, `target_column_id`): wartości, a wybór po
etykiecie. `rollup` coś z nich wylicza: `count` powiązań albo `sum`, `avg`, `min`
lub `max` kolumny liczb - `min` i `max` także dat. Obie są wyliczane przy
odczycie rekordu i nigdy nie są zapisywane, filtrowane ani sortowane.

To, co pokazuje odczyt, nie sięga dalej niż czytelnik: powiązana tabela, której
czytelnik nie widzi, zostawia powiązania bez nazw, a każdy odczyt i każde
podsumowanie przez nie puste. Powiązanie zachowuje swoją tabelę na zawsze.
Odczyt czyta kolumnę z wartościami, nie inne powiązanie ani odczyt, a
archiwizacja kolumny powiązania jest odrzucana, dopóki czyta przez nią odczyt
lub podsumowanie. Eksport zapisuje powiązanie nazwami jego rekordów, a odczyt
tym, co przeczytał.

## Formuły { #formulas }

Kolumna `formula` wylicza wartość z pozostałych kolumn rekordu:
`{Price} * {Quantity}`, `IF({Total} > 100, "large", "small")`,
`ROUND({Total} / {Count}, 2)`, `DAYS({Due}, TODAY())`. Kolumnę wskazuje się jej
etykietą w nawiasach klamrowych, a zmiana nazwy przepisuje każdą formułę, która ją
wskazuje. Formuła liczy przez `+ - * / %`, porównuje przez `= <> < <= > >=`, łączy
warunki przez `and`, `or` i `not` oraz wywołuje `IF`, `ROUND`, `ABS`, `MIN`, `MAX`,
`CONCAT`, `LEN`, `UPPER`, `LOWER`, `DAYS` i `TODAY`. Wybór czyta się jego etykietą.

Może czytać każdą żywą kolumnę z wartościami, także wynik odczytu lub
podsumowania, ale nie powiązanie ani inną formułę, a kolumny czytanej przez
formułę nie można zarchiwizować. Zapis schematu sprawdza formułę i mówi, co jest
w niej nie tak. Wartość, której nie da się wyliczyć - dzielenie przez zero, tekst
w sumie, pusta komórka - zostawia komórkę tego rekordu pustą. Formuła jest
wyliczana przy odczycie rekordu, jak odczyt z powiązania, i nigdy nie jest
zapisywana, filtrowana ani sortowana.

Ułamki dziesiętne zapisuje się z kropką, `{Price} * 1.23`, w każdym języku:
przecinek oddziela argumenty funkcji, więc `{Price} * 1,23` zostaje odrzucone z tą
wskazówką, a nie odczytane jako liczba; tak samo wywołanie, któremu przecinek dodaje o jedną
wartość za dużo, jak `IF({Price} > 0,5, "yes", "no")`.

Liczba wartości wywołania jest sprawdzana przy zapisie formuły:
formuła zapisana wcześniej działa dalej, a pozostałe kolumny tabeli można zmieniać, dopóki
ktoś jej nie zmieni. Odmowa podaje stały powód w
`details.formula.reason`, na przykład `decimal_comma` albo `not_a_column`, dzięki
któremu konsola mówi o nim w języku czytelnika. Konsola pokazuje liczby, także
wynik formuły, z separatorem dziesiętnym czytelnika - `12,177` po polsku - i nie
grupuje liczb czterocyfrowych.

## Zmiana schematu { #changing-a-schema }

`PUT /tables/{id}/schema` przyjmuje pełną listę kolumn, jakie tabela ma mieć, oraz
`expected_version`, czyli wersję, którą wywołujący ostatnio odczytał. Serwis uzgadnia
ją z bieżącymi kolumnami:

- Kolumna z `id` to ta kolumna. Kolumna bez niego jest nowa.
- **Typ kolumny zmienia się tylko na taki, jako który dają się odczytać jej
  wartości**, a zmiana przepisuje wartość w każdym rekordzie. Każda wartość staje się
  tekstem; tekst staje się liczbą, tak/nie, datą albo pojedynczym wyborem, gdy to
  mówi - wybór dostaje opcję na każdą inną wartość; liczba całkowita staje się liczbą
  i z powrotem, gdy jest całkowita; data staje się datą z czasem, a data z czasem
  staje się dniem, na który przypada w strefie `time_zone` (strefa IANA, domyślnie
  `UTC`); jeden wybór staje się kilkoma i z powrotem, gdy jest jeden. Każda inna
  zmiana jest odrzucana.
- Zmiana, której któraś wartość nie przetrwa, jest odrzucana z liczbą i przykładem, a
  nic nie zostaje zapisane - chyba że `id` kolumny jest w `clear_unconvertible`. Wtedy
  te komórki zostają wyczyszczone, a historia każdego rekordu zachowuje wartość, którą
  miał. Wymagana kolumna nigdy nie jest czyszczona: najpierw trzeba ją ustawić jako
  opcjonalną. `POST /tables/{id}/schema/preview` przyjmuje tę samą treść i niczego nie
  zapisuje. Dla każdej kolumny zmieniającej typ podaje, ile wartości zostaje bez zmian,
  ile zostanie przepisanych, a ile nie da się przekształcić, z najwyżej trzema
  przykładami każdego rodzaju i polem `can_clear`.
- Coś, co używa kolumny, odrzuca zmianę typu tak jak archiwizację. Rekord, którego
  wartość w nowym typie brzmi inaczej, dostaje nową rewizję, więc edycja według starej
  wartości jest konfliktem, a jego historia zapisuje zmianę pod osobą, która ją zrobiła;
  wartość, której zmiana nie rusza, zostawia rewizję rekordu bez zmian. Zmiana typu nie
  uruchamia żadnego [triggera](#triggers): jedna edycja schematu nie startuje workflowu
  dla każdego rekordu.
- Tekst staje się kolumną `email`, `url`, `phone` lub `rating`, gdy każda wartość
  się nią czyta, a liczba staje się oceną, gdy jest liczbą całkowitą od 1 do 5. Każda
  z nich wraca do tekstu, a ocena także do liczby.
- Nic nie jest usuwane. Pominięta kolumna lub opcja zostaje **zarchiwizowana**: jej
  wartości pozostają czytelne i filtrowalne, a zapis do niej jest odrzucany kodem
  `ARCHIVED_COLUMN`.
- Zarchiwizowane liczą się do limitów. Tabela ma co najwyżej 100 kolumn, a kolumna typu
  select co najwyżej 100 opcji, wliczając zarchiwizowane. Zmiana, która przekroczyłaby
  któryś, jest odrzucana kodem `INVALID_SCHEMA` i nie dodaje wersji, więc nie można
  zastąpić pełnej listy opcji; dodaj zamiast tego nową kolumnę.
- Nowa kolumna wymagana potrzebuje wartości domyślnej, bo istniejące rekordy nic w
  niej nie mają. Istniejąca kolumna nie może stać się wymagana, dopóki jakikolwiek
  rekord nie ma w niej wartości, a wymagana kolumna nie może wrócić z archiwum bez
  wartości domyślnej, bo rekordy zapisane w czasie archiwizacji nie mogły jej mieć.
- Nieaktualne `expected_version` to `SCHEMA_VERSION_CONFLICT`.
- Zgłoszenie identyczne z bieżącymi kolumnami, z tymi samymi id, kolejnością, etykietami i
  opcjami, nie zmienia niczego: nie powstaje wersja, a zwracana jest bieżąca tabela.
  Zmiana kolejności lub etykiety jest zmianą.

Poza zmianą typu rekordy nie są przepisywane. Rekord zapisany w wersji 1 pozostaje czytelny i
edytowalny w wersji 4; wymagana kolumna, której nigdy nie miał, dostaje wartość
domyślną przy najbliższej edycji rekordu.

Każda kolumna ma tylko do odczytu **`revision`**, równe `0` dla nowej kolumny i dla
każdej kolumny, która istniała, zanim je dodano. Zlicza zmiany tego, co wartości
kolumny *oznaczają*, żeby opublikowana [strona](artifacts.md#live-data) mogła
rozpoznać, że kolumna, względem której ją opublikowano, nie jest już tą samą. Rośnie o jeden przy:

- konwersji typu;
- zmianie formuły, porównywanej po tym, jak przez nią przepisano zmianę nazwy, więc
  zmiana nazwy kolumny, którą czyta formuła, się nie liczy, ale przejęcie etykiety przez
  inną kolumnę tak;
- innym celu linku, lookupu albo rollupu, albo innym agregacie;
- archiwizacji albo przywróceniu kolumny, albo archiwizacji albo przywróceniu jednej z jej opcji wyboru.

Nowa etykieta, wartość domyślna czy wymaganie, zmiana etykiety opcji wyboru i nowa
opcja zostawiają je bez zmian. Filtr trzyma id opcji, więc żadna z tych zmian nie
zmienia tego, co filtr dopasowuje. Kolumnę `TableRead` można odesłać w zmianie schematu
tak, jak przyszła: pole jest przyjmowane i ignorowane, a ustawia je dopiero sama zmiana.

Zapis rekordu oraz zmiana schematu lub archiwizacja tej samej tabeli czekają na siebie:
zapis czeka na trwającą zmianę i jest potem oceniany według tego, co ona zatwierdziła,
więc rekord nigdy nie trafia do tabeli zarchiwizowanej chwilę wcześniej.

Archiwizacja kolumny lub całej tabeli najpierw pyta każdy zarejestrowany checker
zależności, czy coś, co wywołujący może zarówno zobaczyć, jak i zmienić, jeszcze z
niej korzysta. Zapisane widoki (zobacz [Zapisane widoki](#saved-views)) i workflow,
które czytają lub zapisują tabelę, rejestrują swoje w
`app/services/virtual_tables/dependencies.py`, podobnie wyzwalacze tabeli, które
blokują każdego, kto archiwizuje: wyzwalacz filtrujący po kolumnie, której już nie ma,
wróciłby zepsuty.

Odmowa wymienia każdą zależność w `SCHEMA_DEPENDENCY` z jej `kind`,
`id` i `name`, a `name` jest null dla wyzwalacza w workflow, którego wywołujący nie
może otworzyć. Konsola pokazuje je w dialogu, który pytał, workflow jako link do
niego. Każda inna zależność nigdy nie jest wymieniana i nigdy nie blokuje
wywołującego: jej funkcja sama radzi sobie ze zmianą.

## Archiwizacja i przywracanie tabeli { #archiving-a-table }

Tabela nigdy nie jest usuwana; jest archiwizowana. Zarchiwizowana tabela zachowuje
rekordy, kolumny, widoki i historię, a każdy odczyt nadal działa. Każdy zapis jest
odrzucany kodem `TABLE_ARCHIVED`, niezależnie od tego, kto pyta: żaden rekord nie
powstaje, nie zmienia się ani nie znika, a jej nazwa i kolumny też się nie zmieniają.
Jej nazwa jest wolna dla nowej tabeli, a ona sama nadal wlicza się do
[limitu tabel](#limits-and-retention) organizacji.

W konsoli członek, który może edytować tabelę, znajdzie **Zarchiwizuj tabelę** (Archive table) w menu
**Więcej akcji** (More actions) na jej stronie. Dialog mówi, co robi archiwizacja, zanim cokolwiek
się zmieni. Opublikowany workflow, który nadal czyta lub zapisuje tabelę i który
wywołujący może edytować, odrzuca archiwizację kodem `SCHEMA_DEPENDENCY`, a dialog
pokazuje go jako link. Zapisane widoki i wyzwalacze blokują tylko archiwizację kolumny.

Strona zarchiwizowanej tabeli mówi, kiedy ją zarchiwizowano. Dla członka, który może
edytować tabelę, komunikat zawiera **Przywróć** (Restore), które przywraca ją pod jej nazwą;
każdy inny czyta jej rekordy i dowiaduje się, kto może ją przywrócić. **Ostatnie** na
stronie głównej Tabel pokazują aktywne tabele, dopóki nad nimi nie wybierze się
**Także zarchiwizowane** (Archived included), a zarchiwizowaną oznaczają jako **Zarchiwizowana** (Archived).

| Akcja | Trasa | Kod odmowy |
|---|---|---|
| Archiwizacja | `POST /tables/{id}/archive` | `SCHEMA_DEPENDENCY` (409), gdy coś używa tabeli. Ponowna archiwizacja nie jest błędem. Z `?unchanged_since=` `CONFLICT` (409), jeśli po tej chwili zmienił się rekord, widok lub schemat, ze wskazaniem, kto to zrobił |
| Przywrócenie | `POST /tables/{id}/unarchive` | `BAD_REQUEST` (400), gdy tabela nie jest zarchiwizowana; `ALREADY_EXISTS` (409), gdy w międzyczasie aktywna tabela zajęła jej nazwę |

Obie wymagają prawa do edycji tej tabeli, z roli lub z grantu na nią, a każdy inny
dostaje 404. `can_edit` jest false dla zarchiwizowanej tabeli, więc to
`TableRead.can_restore` mówi, czy ten wywołujący może ją przywrócić. Każda trafia do
audytu, jako `table.archived` i `table.unarchived`, i liczy się do limitu
częstotliwości zapisów tabel. Nazwę zajętą w międzyczasie zmienia się
najpierw w aktywnej tabeli, bo zarchiwizowanej nie można przemianować.

## Rekordy i revisions { #records-and-revisions }

Każdy rekord ma `revision`, która zaczyna się od 1 i rośnie z każdą zmianą.

| Operacja | Trasa | Wymaga `expected_revision` |
|---|---|---|
| Utworzenie | `POST /tables/{id}/records` | Nie |
| Zmiana wskazanych komórek | `PATCH /tables/{id}/records/{record_id}` | Tak |
| Usunięcie | `DELETE /tables/{id}/records/{record_id}?expected_revision=` | Tak |
| Upsert | `PUT /tables/{id}/records/by-external-id/{external_id}` | Tylko gdy rekord istnieje |
| Odczyt, exists | `GET .../records/{record_id}`, `.../by-external-id/{external_id}`, `.../exists` | Nie |

Aktualizacja lub usunięcie ze starą revision jest odrzucane kodem `REVISION_CONFLICT`
(409) i `details.current_revision`; nic nie zostaje nadpisane. Odczytaj rekord ponownie
i spróbuj jeszcze raz. Upsert, który znajdzie istniejący rekord i nie dostanie
`expected_revision`, otrzymuje `REVISION_REQUIRED` (428), znów z revision do wysłania.

External id ma od 1 do 255 znaków i może zawierać `/`, jak w `2026/ORD-1`. Nie może zawierać NUL ani znaku nowego wiersza. Serwis sprawdza to
tak samo jak trasy. Przez HTTP trasa odrzuca to pierwsza, kodem `VALIDATION_ERROR`;
wywołujący, który używa serwisu bezpośrednio, dostaje `INVALID_RECORD`.

Równoległe upserty tego samego external id tworzą jeden rekord. Przegrywający go
znajduje i jest obsługiwany jak aktualizacja: potrzebuje revision albo dowiaduje się,
którą wysłać.

Aktualizacja, która zostawiłaby każdą komórkę bez zmian, nie zmienia niczego. Revision
zostaje, nie powstaje wiersz historii ani receipt, a zwracany jest bieżący rekord.
Nieaktualne `expected_revision` to nadal konflikt, bo jest sprawdzane najpierw. Upsert,
który znajdzie rekord, podlega tej samej regule.

Usunięcie jest twarde. Historia rekordu zostaje, dopóki nie usunie jej retencja.

### Historia i przywracanie wersji { #record-history }

`GET .../records/{record_id}/revisions` zwraca zmiany rekordu od najnowszej. Każda
podaje swoją wersję, to, czy rekord utworzyła czy zmieniła, kiedy, oraz kto lub co ją
wprowadziło: osoba, agent, klucz albo workflow. Aktualizacja pokazuje tylko komórki,
które zmieniła, przed zmianą i po niej. Starsze wiersze, sprzed zapisywania źródła
w historii, podają tylko członka, w którego imieniu działał zapis.

`POST .../revisions/{revision}/restore` z `expected_revision` przywraca komórki do stanu
z tej wersji. To zwykła aktualizacja w imieniu wywołującego, więc wymaga prawa edycji
i zapisuje nową wersję. Kolumny wyliczane i zarchiwizowane zachowują obecne wartości.
Gdy retencja usunęła już tę wersję albo którąś zmianę od niej, albo gdy kolumna, którą
przywrócenie by zapisało, zmieniła od tego czasu typ, nawet gdy komórka była pusta,
przywrócenie jest odrzucane z `BAD_REQUEST`.

### Komentarze { #comments }

Każdy, kto może oglądać tabelę, może czytać i pisać komentarze do jej rekordów pod
`.../records/{record_id}/comments`. Komentarz to Markdown do 10 000 znaków. Odpowiedź
wskazuje pierwszy komentarz wątku w `parent_id`; wątki mają jeden poziom. Komentarz
może zmienić tylko osoba, która go napisała. Komentarz napisany przez agenta lub klucz
zachowuje swoje brzmienie. Usunąć go może jego członek albo każdy, kto może edytować
tabelę. Usunięcie pierwszego komentarza wątku usuwa odpowiedzi, a usunięcie rekordu
usuwa jego komentarze.

`mentions` wskazuje członków. Każdy z nich, kto może otworzyć tabelę, dostaje
powiadomienie z linkiem do komentarza. Pozostałych odpowiedź wymienia w `unreached`.
Komentarz nigdy nie daje dostępu. Powiadomienie znika ze skrzynki, gdy odbiorca traci
dostęp do tabeli. Członek może napisać lub zmienić najwyżej 20 komentarzy na minutę,
obok limitu zapisów do tabel, bo każdy może powiadomić wszystkich, których wskazuje.

### Co linkuje do rekordu { #linked-from }

`GET .../records/{record_id}/linked-from` zwraca do 50 rekordów innych tabel, których
kolumna typu link wskazuje ten rekord, każdy z tabelą, kolumną i tytułem, oraz projekty
zawierające tabelę rekordu. Wymienia tylko tabele, które wywołujący może oglądać,
i projekty, które może otworzyć. `has_more` mówi, że lista zatrzymała się na limicie.

## Edycja rekordów w konsoli { #editing-in-the-console }

Katalog oraz widoki Table, Kanban i List mają wspólny panel z wyszukiwaniem i zapisanymi widokami. **Dodaj rekord** (Add record) używa dwóch kolumn na większym ekranie i jednej na telefonie; długi tekst i powiązania zachowują pełną szerokość. Panel rekordu korzysta ze wspólnej obsługi klawiatury i fokusu konsoli. **Kolumny** zwija istniejące opcje wyboru pod ich liczbą. Błąd pobierania rekordów daje **Ponów** (Retry).

Karty katalogu mówią, ile rekordów i aktywnych kolumn ma każda tabela, kto ma do niej
dostęp i kiedy ostatnio się zmieniła. Na stronie tabeli każdy nagłówek pokazuje typ
kolumny ikoną, liczby są wyrównane do prawej, a daty zapisane tak, jak zapisuje je
twój język. Panel rekordu ma w tytule pierwszą kolumnę rekordu i mówi, kiedy go dodano
i kiedy ostatnio zmieniono.

Kliknięcie nazwy tabeli u góry jej strony zmienia tę nazwę, tak samo jak **Zmień nazwę** (Rename) w
**Więcej akcji**: Enter albo kliknięcie obok zapisuje, Escape zostawia nazwę bez zmian, a
nazwa, którą ma już inna aktywna tabela, zostaje odrzucona pod polem, z wpisaną próbą.
Obie drogi widzi tylko ktoś, komu pozwala `can_manage` tabeli; na tablicy zadań to
właściciel lub administrator albo lider zakresu tablicy.

Członek, który może edytować tabelę, dodaje, zmienia i usuwa rekordy z jej strony.
**Dodaj rekord** prosi o wartość dla każdej aktywnej kolumny, w typie tej kolumny.
Kolumna wymagana i bez wartości domyślnej jest oznaczona `*` i trzeba ją wypełnić,
zanim rekord zostanie zapisany; każda inna pusta kolumna przyjmuje wartość domyślną.
Kliknięcie komórki edytuje ją w miejscu: Enter lub kliknięcie obok zapisuje, Escape
zostawia ją bez zmian, a pole tak/nie, które nie może być puste, przełącza się jednym
kliknięciem. Strzałki przenoszą między komórkami, a przycisk rozwinięcia na początku
wiersza, obok jego numeru, otwiera cały rekord.

Linia pod siatką dodaje rekordy podczas pisania: to, co wpiszesz, trafia do pierwszej
kolumny tekstowej, a Enter tworzy rekord i zostawia linię gotową na następny. Tabela z
inną wymaganą kolumną otwiera zamiast tego **Dodaj rekord** z wpisaną wartością, więc
nic nie zostaje zapisane, dopóki nie ma wszystkich wymaganych wartości.

Każda edycja to jeden `PATCH` względem rewizji widocznej na ekranie, więc edycja, która
przegrywa z nowszą zmianą, zostaje odrzucona, a nie zapisana na niej. Rekord otwiera się
wtedy z odrzuconą wartością zachowaną obok **Odśwież i zastosuj ponownie** (Reload and reapply) i zostaje odczytany
ponownie: pole mówi, co zawiera teraz, kto ostatnio zmienił rekord i kiedy, a tytuł
panelu się odświeża. Zaznaczenie wierszy
udostępnia **Usuń** (Delete) dla wszystkich naraz, każdy względem własnej rewizji: rekord,
który ktoś w międzyczasie zmienił, zostaje, a konsola mówi, ile takich było. Panel
rekordu usuwa pojedynczy rekord w ten sam sposób.

Usunięcie czeka kilka sekund z
**Cofnij** (Undo) w komunikacie, zanim zostanie wysłane; rekordy od razu znikają ze wszystkich
widoków, a Undo przywraca je nietknięte. Członek, który może tylko oglądać
tabelę, widzi tę samą siatkę tylko do odczytu, a kliknięcie wiersza otwiera rekord.

Członkowi, który może edytować tabelę, nagłówek kolumny otwiera menu. **Sortuj rosnąco** (Sort ascending)
i **Sortuj malejąco** (Sort descending) sortują siatkę według niej, a **Ukryj w tym widoku** (Hide in this view) zdejmuje ją z
ekranu, dopóki przycisk ukrytych kolumn nie pokaże jej z powrotem; **Zapisz widok** (Save view)
zapisuje jedno i drugie. **Zmień nazwę** i **Zarchiwizuj kolumnę** (Archive column) zmieniają tabelę dla wszystkich,
każda jako ta sama nowa wersja schematu, którą zapisałby dialog Columns, a archiwizacja
czegoś, co jest jeszcze używane, zostaje odrzucona, a workflow, widoki i wyzwalacze
pojawiają się w dialogu. **+** za ostatnią
kolumną dodaje nową, na początek opcjonalną.

**Zmień typ** (Change type) proponuje tylko typy, na
które dają się przekształcić wartości kolumny, i zanim cokolwiek zostanie zapisane,
pokazuje skutki zmiany: ile wartości zostanie przepisanych, a ile zostaje bez zmian,
kilka przykładów i ile nie da się przekształcić. Te ostatnie zostają wyczyszczone
dopiero po zaznaczeniu pola pod nimi, a wymagana kolumna, która je zawiera, zachowuje
typ, dopóki nie stanie się opcjonalna. **Kolumny** pokazuje ten sam podgląd pod każdą
kolumną, której typ się zmienia.

W **Kolumny** przełącznik **Wymagana** (Required) sprawia, że kolumna wymaga wartości, a
zarchiwizowana kolumna trafia do **Archived columns**, skąd **Przywróć** przywraca ją
razem z jej wartościami.

Odczyt porównania zachowuje niezapisane edycje innych pól i ich pierwotną rewizję. Kolejny konflikt odczytuje nowe porównanie; odpowiedź dla zamkniętego rekordu nie zamknie innego rekordu. Długie wartości mają skrócony podgląd.

### Rekord jako strona { #record-page }

**Otwórz jako stronę** u góry panelu rekordu otwiera rekord pod adresem
`/tables/{table_id}/records/{record_id}`: stronę z własnym adresem, którą można dodać do
zakładek albo wysłać. Czyta się ją jak dokument: nazwa rekordu jest tytułem (w rekordzie
numerowanym jego pierwszy tekst, a klucz w okruszkach), pola to pasek
właściwości, które pokazują pole dopiero po wskazaniu go, a kolumna tekstu
sformatowanego na końcu jest dokumentem rekordu. Każde pole zapisuje się osobno względem wersji rekordu, tak jak w
panelu, więc zmiana, którą ktoś zrobił w międzyczasie, pojawia się obok twojej edycji
zamiast zostać nadpisana. **Otwórz jako wiersz** wraca do tabeli z otwartym panelem.
Na tablicy zadań, którą możesz edytować, **Oznacz jako zrobione** kończy zadanie z jego strony.

Pod dokumentem **Komentarze** mieszczą rozmowę o rekordzie: **Odpowiedz** trzyma wątek
razem, a `@` w polu komentarza, na górze wątku, wskazuje członka z tego samego menu co w
czacie; dostaje on powiadomienie, jeśli może otworzyć tabelę. Powiadomienie prowadzi do swojego komentarza, do którego strona przewija i
który wyróżnia.

**Aktywność** wymienia każdą zmianę z tym, kto lub co ją zrobiło, i
zmienionymi komórkami, wartości wyboru w kolorach ich opcji, a **Przywróć** po potwierdzeniu przywraca wcześniejszą wersję,
chyba że kolumna, którą by przywróciło, zmieniła od tamtej pory typ: wartości sprzed
zmiany są zapisane w starym typie.
**Odwołania** wymieniają rekordy innych tabel linkujące tutaj i projekty zawierające
tabelę, a gdy takich nie ma, sekcji nie ma.

Menu `@` podsuwa też sekcję **Agenci**: komentarz, który wskazuje agenta przez `@`, pyta
go. Agent działa w Twoim imieniu, z Twoim budżetem i dostępem, i czyta rekord oraz
dotychczasowy wątek jako dane. Gdy pracuje, strona pokazuje, że odpowiada, a gdy
uruchomienie się nie powiedzie, mówi dlaczego. Jego odpowiedź nie publikuje się sama:
widzisz ją tylko Ty, w wątku, dopóki nie wybierzesz **Opublikuj odpowiedź**, co publikuje
ją tam jako agenta, albo **Odrzuć**.

Agent czytał to, co napisał każdy, kto może
komentować, i działał z Twoimi uprawnieniami, więc czytasz jego odpowiedź, zanim przeczyta
ją wątek. Z tego samego powodu każda zmiana, którą zrobiłby własnymi narzędziami platformy
albo przez dowolny podpięty serwer MCP, także komentarz, czeka na Twoją zgodę, a Twojego
planu dnia, kont czatu, czekających na Ciebie zgód ani plików projektu nie może odczytać.
Tak samo traktowani są agenci, którym przekazuje zadania.

Przez API to pole `ask_agent_id` w nowym komentarzu, a `asked` to żądanie uruchomienia do
odpytywania. `GET .../comments/answers` wymienia odpowiedzi czekające na Ciebie,
`POST .../comments/answers/{request_id}` publikuje jedną jako agenta, a `DELETE` na tej
samej ścieżce ją odrzuca. O każdej odpowiedzi decyduje się raz. Klucz API sięga do tych
trzech tylko wtedy, gdy wydano go dla `agents:run`, tak jak przy odczycie żądania uruchomienia,
a odpowiedź czeka na to poświadczenie, które o nią poprosiło: tej zleconej w konsoli nie
widzą Twoje klucze, a tej zleconej kluczem nie widzi konsola ani inny klucz.

### Żywe bloki w dokumencie { #document-blocks }

Wpisanie `/` na początku wiersza dokumentu podsuwa, obok nagłówków, list i reszty, trzy
żywe bloki. **Widok połączonej tabeli** pokazuje wiersze innej tabeli jako tabelę,
listę, tablicę albo kalendarz, opcjonalnie przez jeden z jej zapisanych widoków i tylko
dla rekordów, których kolumna typu link wskazuje ten rekord. **Wykres z tabeli** liczy
rekordy tamtej tabeli albo sumuje jedną z jej kolumn liczbowych według wartości innej
kolumny. **Wspomnij rekord** wstawia do zdania link do strony rekordu.

````text
```table-view
table: <table id>
view: <saved view id>
layout: board
links-here: <link column id>
limit: 10
```
````

Dokument pozostaje Markdownem. Widok albo wykres to blok kodu w języku `table-view` lub
`table-chart`, po jednym `key: value` w wierszu, więc agent albo API też mogą go
napisać. Wykres przyjmuje `table`, `group`, opcjonalną kolumnę liczbową `value` (bez
niej liczy rekordy), `type` (`bar`, `line` albo `pie`) i `title`.

Każdy blok jest czytany z uprawnieniami czytającego i odświeżany, dopóki strona jest
otwarta. Ktoś, kto nie może otworzyć tabeli, widzi, że jest tam tabela, ale nie jej
nazwę ani wiersze. Blok, którego konsola nie zna, albo blok z nieznanym kluczem pokazuje
się jako kod, którym go zapisano. Wykres czyta najwyżej 500 rekordów i rysuje dwanaście
grup, sumując resztę w jedną.

### Prośba do agenta o tekst { #agent-drafts }

**Poproś agenta o tekst** w tym samym menu `/` prosi jednego z opublikowanych
agentów, których możesz uruchomić, o tekst do dokumentu. Mówisz, czego chcesz; agent
czyta rekord - tytuł, właściwości, dokument i rekordy, do których linkuje - jako dane,
nie polecenia, i działa w Twoim imieniu, z Twoim budżetem i dostępem, jak każde
uruchomienie, które zaczynasz. Jego odpowiedź pojawia się obok dokumentu jako propozycja.
**Wstaw** wstawia ją tam, gdzie wpisano `/`, i zapisuje dokument w Twoim imieniu, a
aktywność rekordu mówi, który agent przygotował szkic. **Odrzuć** zostawia dokument bez
zmian. Dopóki nie wybierzesz, nic nie jest zapisywane. Rekord pisze każdy, kto może
edytować tabelę, więc przebieg cytuje innych: nie sięga po Twoje własne odczyty ani
osobiste konta, a każdy zapis na platformie czeka na Twoje zatwierdzenie.

Przez API `POST /api/v1/tables/{table_id}/records/{record_id}/drafts` z `agent_id` i
`instruction` kolejkuje uruchomienie i odpowiada `202` z żądaniem do odpytywania.
Wymaga prawa edycji tabeli i prawa do uruchomienia agenta. Przyjęcie odpowiedzi to
zwykła aktualizacja rekordu z identyfikatorem uruchomienia w `drafted_by_run_id`; tylko
osoba, która prosiła, może wskazać swoje uruchomienie.

### Kolumny wypełniane przez agenta { #agent-columns }

**Wypełniaj agentem** (Fill with an agent) w menu nagłówka kolumny ustawia jednego z opublikowanych agentów,
których możesz uruchamiać, do wpisywania komórek tej kolumny. Podajesz instrukcję i kolumny,
które czyta, najwyżej 20; agent dostaje ich wartości jako dane, nigdy jako polecenia, i
odpowiada po jednej komórce: wartością typu kolumny, tym, na ile jest pewny, i stronami,
z których skorzystał. Agent wypełnia tekst, długi tekst, liczby, liczby całkowite, oceny,
pojedynczy wybór, daty i linki. Pojedynczy wybór potrzebuje najpierw opcji: agent wybiera
jedną z nich.

Każda komórka jest wypełniana jako osoba, która jej chciała: ta, która nacisnęła
**Start**, albo ta, której zmiana dodała rekord do kolejki, w ramach jej budżetu i z jej
dostępem, jak każdy uruchomiony przez nią przebieg. Nigdy nie działa jako członek, który
ustawił kolumnę, więc edycja czytanej komórki nie wyda jego budżetu ani nie sięgnie tam,
gdzie on ma dostęp. Każda odpowiedź to przebieg ze źródłem `table`, więc widać go w
**Runy** (Runs) i w raportach kosztów jak każdy inny.

Zmiana kogoś, kto nie może uruchamiać agenta, albo zmiana agenta, rutyny czy przebiegu
API niczego nie dodaje do kolejki: rekord czeka, aż ktoś uprawniony naciśnie **Start**.
Jeśli osoba, dla której komórkę dodano do kolejki, odejdzie, straci tabelę albo prawo do
uruchamiania agenta, ta komórka zostaje pominięta, a pozostałe idą dalej.

Okno szacuje wypełnianie przed startem: ile komórek i ile by kosztowały, na podstawie
dotychczasowego kosztu tej kolumny albo, gdy kolumna nie była jeszcze wypełniana,
ostatnich przebiegów agenta bez [pracy platformy](governance.md#what-the-dashboards-aggregates-show).
**Start** wypełnia puste komórki; **Fill every cell again** nadpisuje
też komórki poprawione przez ludzi. Wypełnianie może też ruszać samo, gdy dodano rekord,
gdy zmieni się czytana kolumna, albo w obu przypadkach. Pasek nad tabelą pokazuje postęp,
koszt i **Zatrzymaj** (Stop). Kursor agenta z jego twarzą i nazwą stoi na komórce, którą właśnie wypełnia;
API podaje ten rekord jako `asking_record_id`.

Wypełnienie przechodzi przez komórki partiami po najwyżej dwadzieścia, a każdą
zaczyna nie dłużej niż przez połowę limitu czasu workera; jeśli każda próba partii się nie
uda, wypełnienie zatrzymuje się jako nieudane, zachowuje zapisane komórki, a reszta czeka na
kolejne **Start**. Wypełnienia jednej organizacji idą
między sobą partia po partii, więc wypełnienia wielu tabel czekają na swoją kolej, zamiast
zajmować wszystkie wspólne workery.

Każda wypełniona komórka ma znacznik: wypełniona, **Do sprawdzenia** (Needs review), gdy agent nie był
pewny, a kolumna prosi o sprawdzenie, albo nieudana. Po otwarciu widać notatkę agenta,
jego źródła i link do przebiegu. Edycja człowieka zawsze wygrywa: usuwa znacznik, a
nadpisuje ją tylko ponowne wypełnienie.

Gdy wypełnianie kończy się komórkami do sprawdzenia albo takimi, których agent nie
wypełnił, członek, którego zmiana lub **Start** je rozpoczęły, dostaje jedno powiadomienie
**Komórki do sprawdzenia** (Cells to review) dziennie na kolumnę. Tak samo zgłasza je
wypełnianie zatrzymane wcześniej: przez dzienny limit, wyczerpany budżet, nieudaną partię
albo **Zatrzymaj**; komórki, do których nie doszło, się nie liczą. Pojedyncza komórka nie
wysyła własnego powiadomienia, ani gdy zostanie wypełniona, ani gdy się nie uda.

Powiadomienie otwiera przegląd kolumny, który otwiera też
**Przejrzyj** na pasku: każdą niepewną odpowiedź z notatką i źródłami, potem każdą
komórkę, której agent nie wypełnił. **Zostaw** przyjmuje odpowiedź bez zmian, zmieniając
tylko jej znacznik; **Otwórz, by poprawić** otwiera rekord; **Wypełnij ponownie puste
komórki** uruchamia wypełnianie tych nieudanych. Wypełnianie zakończone nieudanymi
komórkami zostawia swój pasek, z kosztem, na dobę.

Odpowiedź nie jest zapisywana, gdy w czasie odpowiadania agenta zmieniło się to, co odczytał: komórka, z której ją wyliczono, wartość, którą `lookup` lub `rollup` wziął z połączonego rekordu, definicja formuły albo nazwa odczytywanej kolumny lub opcji wyboru. Rekord jest pytany ponownie o to, co zawiera teraz. Zmiana wypełniania kolumny zatrzymuje trwające wypełnianie, więc nic nie zostaje zapisane według starej instrukcji.

Jedno wypełnianie zapisuje najwyżej 500 komórek, a wypełniania tabeli rozpoczęte w ciągu
ostatnich 24 godzin razem najwyżej 2000; reszta czeka na kolejne wypełnianie. Każde wypełnianie sprawdza ten
licznik przed zapytaniem o komórkę, więc wypełniania jednej tabeli działające naraz mogą
każde dokończyć już rozpoczętą komórkę ponad limit. Gdy kończy się budżet,
wypełnianie się zatrzymuje, a jego komórki zostają w kolejce na następne.

Agent, który
potrzebuje zgody człowieka na wywołanie narzędzia, nie wypełni komórki: jego komórki są
nieudane. Pozostałe narzędzia agenta, w tym wyszukiwanie w sieci, to te, które daje mu
jego własna specyfikacja, ale wypełnianie działa jak przebieg cytujący innych ludzi, bo
wiersze pisze, a komórki czyta każdy, kto może edytować tabelę: nie dostaje własnych
odczytów osoby, takich jak jej agenda i oczekujące zatwierdzenia, a zapis na platformie
czeka na nią, więc komórka jest nieudana.

Przez API `POST /api/v1/tables/{table_id}/columns/{column_id}/fill` z `dry_run: true`
zwraca szacunek; bez tego także uruchamia wypełnianie. `POST .../fill/stop` je zatrzymuje,
a `GET .../fill` odczytuje ostatnie. `GET .../fill/review` stronicuje rekordy, których
komórka czeka na człowieka, a `POST .../fill/review/{record_id}/accept` zostawia niepewną
odpowiedź, gdy poda `revision` rekordu, przy której ją przeczytano, i `run_id` odpowiedzi z `cell_meta`:
jeśli wypełnienie odpowiedziało od tego czasu ponownie, nawet tą samą wartością, zwraca 409. Pole `fill` kolumny w schemacie trzyma jej
ustawienia, a `cell_meta` rekordu mówi, które jego komórki wypełnił agent.

### Import i eksport { #import-and-export }

Podczas importu CSV przypisz każdą kolumnę tabeli, także **Identyfikator zewnętrzny** (External id), tylko raz. Powtórzone przypisania są oznaczone i blokują import do czasu wybrania innej kolumny docelowej lub pominięcia jednej z kolumn pliku.

Eksport odczytuje najwyżej 4 MiB rozwiniętego JSON rekordów na stronę (albo jeden
rekord), maksymalnie 500 rekordów naraz. Organizacja może przesyłać jeden eksport
jednocześnie i rozpoczynać dziesięć na minutę. Kolejne żądania zwracają `429` z
`Retry-After`; ponów je po tym czasie. Bez Redis limit rozpoczęć zachowuje minimum
w każdym procesie; baza nadal wymusza jeden eksport na organizację naraz.
Jeden kursor serwera utrzymuje spójny snapshot rekordów eksportu, pobierając z
wyprzedzeniem najwyżej cztery rekordy. Zamyka się po zakończeniu lub anulowaniu;
kolejne strony nie skanują ponownie wcześniejszych rekordów.

**Eksportuj** (Export), w menu **…** obok **Udostępnij** (Share), zapisuje to, co pokazuje strona, jako plik CSV: rekordy pasujące do filtrów
i wyszukiwania, w kolejności siatki, w jej widocznych kolumnach. `POST
/tables/{id}/records/export` robi to samo dla wywołującego, z tymi samymi filtrami,
wyszukiwaniem, sortowaniem i listą `columns`. Opcja jest zapisywana jako jej etykieta,
kilka jako `a; b`, a komórka tekstowa, którą arkusz odczytałby jako formułę, zaczyna
się od `'`. Ponad 100 000 pasujących rekordów jest odrzucane z `EXPORT_TOO_LARGE` (413).

**Importuj** (Import), w tym samym menu, czyta plik CSV rozdzielany przecinkiem lub średnikiem, którego pierwszy
wiersz nazywa kolumny. Każda kolumna pliku jest dopasowana do kolumny tabeli o tej
samej nazwie albo do **Identyfikator zewnętrzny** i można ją skierować gdzie indziej lub pominąć.
Wartość, której nie da się odczytać w typie kolumny, odrzuca swój wiersz, zanim cokolwiek
zostanie wysłane. Reszta trafia po 200 do `POST /tables/{id}/records/batch`, który
zapisuje każdy rekord osobno i wymienia odrzucone z ich kodami, a konsola wypisuje każdy
nieudany wiersz z numerem linii. Każdy dodany rekord uruchamia wyzwalacze tabeli, jak
każdy inny.

Gdy zmapowane jest **Identyfikator zewnętrzny**, **Aktualizuj rekordy, które już tu są** (Update records already here) importuje plik
ponownie, żeby zaktualizować tabelę: wiersz, którego zewnętrzne id tabela już ma,
zmienia wskazane komórki tego rekordu zamiast zostać odrzucony jako zajęty
(`update_existing` w partii), a import podaje, ile dodał i ile zaktualizował.

Rekord, który ktoś zmienił po rozpoczęciu importu, zostaje bez zmian i trafia na listę
jako `REVISION_CONFLICT`: pierwsza partia odpowiada `as_of`, czyli chwilą rozpoczęcia
według zegara serwera, a kolejne go odsyłają. Wiersz powtarzający zewnętrzne id, które
plik już podał, trafia na listę zamiast zostać wysłany, a partia odrzuca wiersz
powtarzający id, które już zawiera, kodem `INVALID_RECORD`.

#### Duży plik { #import-a-large-file }

Plik powyżej 10 MB nie jest czytany w przeglądarce dalej niż jego pierwsze wiersze.
Import pokazuje jego rozmiar i ile rekordów tabela jeszcze przyjmie
(`TABLES_MAX_RECORDS_PER_TABLE`), po czym wysyła go na serwer w częściach po 8 MB, a
worker importuje go tam partia po partii, według tych samych zasad co wyżej: każdy
wiersz sprawdzony względem swojej kolumny, zewnętrzne id dopasowane albo odrzucone, a
każdy rekord jest zapisem członka, który uruchamia wyzwalacze tabeli.

Wiersze ponad
limit tabeli nie są importowane; import zatrzymuje się w tym miejscu i to mówi. Część,
której wysłanie się nie powiodło, jest wysyłana ponownie, do czterech razy, a ponowny
wybór tego samego pliku w tej samej przeglądarce wznawia niedokończone wysyłanie. Plik,
którego przeglądarka nie potrafi uznać za ten sam, na przykład zmieniona kopia o tej samej
nazwie i rozmiarze, zatrzymuje stare wysyłanie i zaczyna od nowa. Wysyłanie wymaga otwartej
karty; sam import po nim już nie.

Tabela pokazuje import nad swoimi rekordami, gdy trwa wysyłanie lub import, z przyciskiem
**Zatrzymaj**, a przez dobę po jego końcu to, co dodał, zaktualizował i odrzucił, z
pierwszymi 100 odrzuconymi wierszami i ich numerami. Tabela prowadzi jeden import naraz.
Wysyłanie niedokończone przez dobę zostaje anulowane, a części zakończonego importu są
usuwane. Import zatrzymuje się sam, gdy członek, który go zaczął, nie może już edytować
tabeli, tabela zostanie zarchiwizowana albo wiersza nie da się odczytać jako CSV.

`POST /tables/{id}/imports` zaczyna import z nazwą pliku, rozmiarem, separatorem (`,`,
`;` lub tabulator) i celem każdej kolumny pliku (id kolumny, `external_id` albo
`null`); jest odrzucany dla klucza agenta i powyżej `TABLES_MAX_IMPORT_BYTES` (100 MiB), a z
`QUOTA_EXCEEDED`, gdy importy organizacji trzymałyby naraz więcej plików niż
`TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` (10 GiB).
Każda część to surowe bajty `PUT /tables/{id}/imports/{import_id}/parts/{index}`, po
kolei, od członka i klucza, które zaczęły import (albo bez klucza, jeśli tak go zaczęto); `GET /tables/{id}/imports` i `GET /tables/{id}/imports/{import_id}` czytają postęp,
a `POST /tables/{id}/imports/{import_id}/stop` go zatrzymuje.

`time_zone` przy starcie wskazuje strefę IANA, w której czytany jest znacznik czasu bez
przesunięcia; bez niej to UTC. Konsola wysyła strefę przeglądarki, więc plik importowany
w tle czyta czas tak samo jak import w przeglądarce; sama data to w obu północ UTC.

**Nowa tabela** (New table) zaczyna się od kolumny **Nazwa** (Name). Podaj nazwę tabeli, wybierz, kto ją widzi, i dodaj kolumny; opis jest pod **Więcej opcji** (More options). Tabela zaczyna jako **Tylko ja** (Only me); **Wszyscy** (Everyone) otwiera ją dla organizacji, a **Wybrane osoby** (Some people) udostępnia ją wybranym grupom i osobom, każdej na poziomie `read`, w tym samym żądaniu (`group_ids` i `user_ids` w `POST /tables`). Zamiast tego może zacząć się od pliku:
**Zacznij od pliku CSV** (Start from a CSV file) zamienia nagłówek na kolumny i daje każdej najwęższy typ, w którym dają się odczytać
wszystkie jej wartości - liczba całkowita, liczba, tak/nie, data, data i godzina
w ISO, adres e-mail albo link - a w przeciwnym razie tekst lub długi tekst, gdy wartość ma podział wiersza albo
przekracza 1000 znaków. Nazwa pochodzi z pliku i obie rzeczy można zmienić przed
utworzeniem, co kosztuje mniej niż późniejsza zmiana typu. Gdy tabela już istnieje, import
otwiera się z każdą kolumną już przypisaną, a po nim otwiera się tabela.

## Bezpieczne ponawianie { #safe-retries }

Każdy zapis rekordu przyjmuje nagłówek `Idempotency-Key` (co najwyżej 128 znaków).
Ponowienie z tym samym kluczem i tą samą treścią zwraca pierwszą odpowiedź, z
`Idempotent-Replayed: true`, i niczego nie zapisuje, nawet jeśli rekord zmienił się w
międzyczasie. Ten sam klucz z inną treścią jest odrzucany kodem
`IDEMPOTENCY_KEY_REUSED`.

Nagłówek oznacza powtórzone create, update, upsert lub partię. Powtórzone usunięcie odpowiada 204
jak za pierwszym razem i nie jest oznaczane.

Klucz należy do wywołującego i do rodzaju zapisu, więc dwóch wywołujących może użyć
tego samego ciągu, a jeden wywołujący może go użyć do create i do upsert. Zapisywane
są tylko sukcesy: odrzucony zapis nie zostawia potwierdzenia, więc poprawiasz go i
ponawiasz z tym samym kluczem.

Powtórzona odpowiedź trafia tylko do wywołującego, który nadal może edytować tabelę.
Po cofnięciu dostępu to samo ponowienie to 404.

Receipt trwa 24 godziny. Potem klucz jest zapominany, a ten sam klucz z tą samą treścią to
nowy zapis: wykonuje się ponownie, zamiast zwrócić pierwszą odpowiedź. Ponawiaj w tym
oknie, a dłuższą przerwę traktuj jak nowe żądanie. Czas życia jest egzekwowany w chwili użycia
klucza, więc obowiązuje co do godziny; codzienny sweep tylko odzyskuje miejsce po receipts,
których nikt nie ponowił.

Usunięcie grupy, projektu albo konta usuwa potwierdzenia zapisów powiązane z tabelą
jej tablicy zadań, w tym wyniki operacji zbiorczych. Podczas aktualizacji starsze wyniki
operacji zbiorczych bez id tabeli są kasowane, bo nie można odtworzyć ich powiązania
z tabelą. Ich klucze pozostają do wygaśnięcia: ponowienie tego samego żądania zwraca
`IDEMPOTENCY_RESULT_PURGED` (409) i niczego nie zapisuje. Sprawdź tabelę przed
rozpoczęciem nowego zapisu. Pozostałe rodzaje potwierdzeń pozostają bez zmian.

## Listowanie i filtrowanie { #listing-and-filtering }

`GET /tables/{id}/records` przegląda tabelę stronami; `POST /tables/{id}/records/query`
dodaje typowane filtry, z których wszystkie muszą być spełnione. Oba są ograniczone:
`limit` wynosi od 1 do 100, `skip` co najwyżej 10 000, a zapytanie ma co najwyżej 20
filtrów.

`search` to tekst, który rekord musi zawierać, bez względu na wielkość liter, w dowolnej
aktywnej kolumnie tekstowej lub długiego tekstu albo w etykiecie opcji wyboru, którą
przechowuje. Łączy się z filtrami, a puste wyszukiwanie niczego nie szuka. Zapisany
widok przechowuje je obok swoich filtrów. W konsoli wysyła je pole wyszukiwania, a
**Filtr** (Filter) zapisuje warunki: kolumnę, operator obsługiwany przez jej typ i wartość.
Każdy kompletny warunek od razu zawęża rekordy, a **Zapisz widok** zapisuje warunki,
wyszukiwanie i sortowanie w widoku na ekranie.

Kolejność jest całkowita. Po żądanym sortowaniu (`created_at`, `updated_at` lub
kolumna, którą można sortować) następuje id rekordu, więc strona nigdy nie powtarza ani
nie pomija rekordu w niezmienionej tabeli. Rekordy bez wartości w sortowanej kolumnie
są na końcu w obu kierunkach. Kolumny `multi_select` nie da się sortować. `updated_at` jest ustawiane przy utworzeniu
rekordu i przesuwa się z każdą edycją, więc rekordy, których nikt nie edytował,
sortują się według czasu utworzenia.

Listowanie nie ma `total`, bo liczenie przefiltrowanej tabeli nie jest tanie: `has_more`
mówi, czy następuje kolejna strona. `POST /tables/{id}/records/count` odpowiada na to
pytanie osobno, dla filtrów i wyszukiwania zapytania, i liczy najwyżej do 100 000;
`capped` mówi, że pasuje więcej. Konsola pokazuje tę liczbę obok zakładek widoków, a jej
siatka wczytuje po sto rekordów podczas przewijania i rysuje tylko widoczne wiersze. Za
10 000 rekordów, które zapytanie może pominąć, prosi o filtr lub wyszukiwanie.

## Zapisane widoki { #saved-views }

**Sortuj** obok **Filtruj** wybiera kolumnę oraz kierunek rosnący lub malejący dla tabeli, listy albo kart w każdej kolumnie Kanbana. Dostępne są też ukryte kolumny obsługujące sortowanie i daty systemowe. Przycisk pokazuje aktywną kolumnę i kierunek. Serwer sortuje przed stronicowaniem, także rekordy jeszcze niewczytane. **Zapisz widok** zachowuje kolejność razem z filtrami i wyglądem; **Zapisz jako nowy widok** (Save as a new view) w menu **⋯** obok wyboru widoku zapisuje nowy widok. **Domyślna kolejność: najstarsze najpierw** przywraca sortowanie według daty utworzenia.

**Ustawienia widoku** pozwalają zmieniać kolejność i widoczność kolumn, także systemowych. Przeciągnij kolumnę lub użyj strzałek; w widoku Table przeciągnij nagłówek kolumny na inny albo wybierz **Przesuń w lewo** (Move left) lub **Przesuń w prawo** (Move right) w jej menu; ukrycie pola systemowego zachowuje jego automatyczną wartość. **Zawijaj tekst** pokazuje pełny tekst i podziały wierszy; wyłączenie przywraca kompaktowe wiersze. Wybierz datę automatyczną, ISO, dzień–miesiąc–rok, miesiąc–dzień–rok lub pełną oraz godzinę automatyczną, 24-godzinną, 12-godzinną albo ukrytą. Sama data zachowuje dzień, a znaczniki czasu używają strefy odbiorcy. **Zapisz widok** zachowuje ustawienia wybranego widoku; **Zapisz jako nowy widok** w menu **⋯** obok wyboru widoku tworzy nowy. Formatowanie nie zmienia wartości ani filtrów.

Tablica kanban bez zapisanego grupowania automatycznie korzysta z jedynej aktywnej kolumny jednokrotnego wyboru. Przy kilku kolumnach wybierz, która tworzy tory. Zapis widoku zachowuje grupowanie. Wiersze listy nazywają pola pomocnicze i pokazują **Rekord bez nazwy** (Unnamed record), gdy tytuł jest pusty. **Wyzwalacze** (Triggers) proponuje **Otwórz workflowy** (Open workflows), gdy żaden workflow nie startuje jeszcze z tej tabeli.

### Widoki kalendarza { #calendar-views }

**Kalendarz** (Calendar) układa rekordy na miesiącu, tygodniu lub dniu według kolumny daty albo
daty i godziny. Za pierwszym razem pyta, która kolumna z datą umieszcza każdy rekord,
i zapisuje prywatny widok nazwany od niej. Druga kolumna tego samego typu może
wskazywać koniec rekordu, który wtedy obejmuje kilka dni; inna kolumna może dawać mu
tytuł, a kolumna jednokrotnego wyboru - kolor jego opcji: nowy kalendarz bierze
pierwszą taką kolumnę tabeli, a opcja bez własnego koloru dostaje kolor według swojego
miejsca w kolumnie. **Dziś** (Today) i strzałki przesuwają kalendarz, a przełączanie tam
między miesiącem, tygodniem i dniem niczego nie zapisuje. W widoku miesiąca rekord
obejmujący kilka dni to jeden pasek przez te dni, w tygodniu mieszczą się trzy paski
jeden nad drugim, a **N more** przy dniu otwiera resztę. Pojedynczy dzień pokazuje rekordy jako wiersze z godziną
i mówi, gdy nic na niego nie przypada.

Wartość `date` oznacza dzień i jest pokazywana w tym dniu niezależnie od strefy
oglądającego. Wartość `datetime` jest chwilą i trafia na dzień oglądającego, razem z
godziną. Rekordy bez daty początku nie są rysowane; linia nad kalendarzem podaje ich
liczbę.

Przeciągnięcie rekordu na inny dzień zapisuje nowy początek, a koniec przesuwa o tyle
samo dni, przez zwykłą aktualizację rekordu z rewizją odczytaną przez kalendarz.
Rekord zmieniony w międzyczasie przez kogoś innego jest odrzucany; kalendarz pokazuje
wtedy wartość zapisaną teraz i proponuje **Przenieś ponownie** (Move it again) albo **Zostaw ich zmianę** (Keep their change).
Kliknięcie rekordu go otwiera; **+** w dniu dodaje rekord zaczynający się tego dnia
(o 09:00 dla kolumny daty i godziny). Osoby, które nie mogą edytować tabeli, widzą
kalendarz, ale nie mogą przeciągać ani dodawać.

**Ustawienia widoku** (View settings) wybiera kolumny początku, końca, tytułu i koloru, tryb, w którym
kalendarz się otwiera, oraz co jeszcze narysować pod rekordami, tylko do odczytu:
widok kalendarza innej tabeli, **Moje zadania** (My tasks; otwarte zadania z terminem w zakresie na
własnych tablicach oglądającego oraz zadania przypisane mu na tablicach
współdzielonych) i **Uruchomienia agentów** (Agent runs; nadchodzące zaplanowane uruchomienia rutyn, które
oglądający widzi, oraz praca, którą agent ma zaplanowaną przy widocznym zadaniu).
Każdą warstwę można ukryć z paska kalendarza. Warstwa, której kalendarza oglądający
nie może czytać, zostaje w widoku jako **Niedostępny** (Not available) i nic z niej nie jest
rysowane. Kliknięcie uruchomienia agenta pokazuje agenta, termin i mniej więcej czas
ostatnich uruchomień; **Uruchom teraz** (Run now) widzi ten, kto zarządza rutyną, **Przenieś** (Move) - kto może
edytować pracę przy zadaniu, a **Otwórz zadanie** (Open the task) otwiera rekord zadania.

`GET /tables/{id}/views/{view_id}/calendar?from=&to=` czyta jeden widok kalendarza w
zakresie najwyżej 62 dni. `from` i `to` to chwile ze strefą czasową; zakres jest
prawostronnie otwarty, a kolumna `date` pasuje do każdego dnia, którego zakres
dotyka. Odpowiedź zawiera do 500 rekordów z `capped`, gdy pasuje więcej, liczbę
`undated` oraz każdą warstwę z `available`, `capped` i jej elementami (najwyżej 300 na
warstwę). Widok innego rodzaju, zakres bez strefy, odwrócony albo dłuższy jest
odrzucany z `INVALID_QUERY` (422) z nazwą pola.

### Widoki osi czasu { #timeline-views }

**Oś czasu** (Timeline) rysuje każdy rekord jako pasek od kolumny początku do kolumny końca tego
samego typu, w tygodniach, miesiącach lub kwartałach. Za pierwszym razem pyta o obie
kolumny i zapisuje prywatny widok nazwany od kolumny początku. Rekord z końcem i bez
początku jest znacznikiem w kształcie rombu; gdy ustawiona jest kolumna tak/nie
**Linia wydania** (Release line), znacznik rysuje przerywaną linię przez cały widok. Rekord bez końca
nie ma paska: jest wymieniony pod wierszami z podpowiedzią, by uzupełnić koniec.
Linia oznacza dzień dzisiejszy, a **Dziś** przywraca ją do widoku.

Wiersze można grupować według kolumny jednokrotnego wyboru albo kolumny linku; grupę
da się zwinąć i pokazuje ona liczbę rekordów. Każdy wiersz pokazuje tytuł, a jeśli je
wybrano, także właściciela i status. Kolumna postępu (liczba od 0 do 100 albo
rollup) przyciemnia taką część paska i pokazuje obok procent.

Pasek ma kolor swojej opcji statusu, ten sam co jej chip, a bez statusu jest
neutralny. Tytuł za długi na
pasek jest wypisany za nim. Nagłówek nazywa tygodnie, miesiące albo kwartały, a pod
nimi dni (weekendy przyciemnione), tygodnie albo miesiące.

Przeciągnięcie paska przesuwa obie daty o całe dni, przeciągnięcie krawędzi przesuwa
tę jedną datę, a pasek z fokusem przesuwa się strzałkami o jedną jednostkę skali
(dzień, tydzień albo 30 dni), z Shift - jego koniec. Każde upuszczenie to zwykła
aktualizacja rekordu z rewizją odczytaną przez oś czasu, więc zmiana wprowadzona w
międzyczasie przez kogoś innego pokazuje to samo powiadomienie o konflikcie co
kalendarz. Koniec nigdy nie trafia przed początek. Osoby, które nie mogą edytować
tabeli, widzą oś czasu, ale nie mogą niczego przesuwać.

**Blokowane przez** (Blocked by) to kolumna linku do tej samej tabeli. Strzałka biegnie od końca każdego
blokującego rekordu do rekordu, który blokuje; rekord, który zaczyna się przed końcem
blokującego, jest oznaczony. Przesunięcie paska nigdy nie przesuwa innego.

`GET /tables/{id}/views/{view_id}/timeline?from=&to=` czyta jeden widok osi czasu w
zakresie najwyżej 400 dni: paski, których rozpiętość dotyka zakresu, i znaczniki,
których koniec w nim leży, razem do 500 z `capped`, gdy pasuje więcej, każdy z
rekordem odczytanym przez jego linki. Rekordy bez końca wracają osobno w
`unscheduled`, do 100, a `unscheduled_total` podaje ich liczbę.

**Widok** to zachowany filtr, sortowanie i grupowanie nad rekordami jednej tabeli -
to, co zapisują ekrany konsoli table/kanban/list/calendar/timeline, żeby nikt nie budował tej samej
tablicy przy każdej wizycie. Jest podzasobem tabeli, a nie osobnym zasobem
współdzielonym: widok nie ma własnego właściciela ani grantów swojego rodzaju, a
`shared` oznacza wyłącznie "widoczny dla każdego, kto już ma `tables:view` na
tabeli nadrzędnej" - nigdy nie poszerza dostępu ponad to, na co pozwala sama
tabela.

W konsoli ekran bez wybranego widoku nazywa się **Wszystkie rekordy** (All records), a **+** obok zapisuje
to, co pokazuje ekran, jako nowy widok. Tablica kanban automatycznie wybiera jedyną aktywną kolumnę jednokrotnego wyboru;
przy kilku pyta, która tworzy tory. Zapis widoku zachowuje grupowanie. Karta pokazuje pod tytułem do czterech kolumn ekranu, pomijając puste. Tabela bez kolumny jednokrotnego wyboru proponuje zamiast tego **Dodaj kolumnę** (Add a
column).

Właściciel widoku przełącza go między **Prywatny** (Private) a **Udostępniony** (Shared) przyciskiem obok
**Zmień nazwę**. Ktoś, kto zarządza widokiem innego członka, na przykład administrator, nie
dostaje tego przełącznika: o udostępnieniu czyichś filtrów decyduje ich autor.

Na telefonie menu **Widoki** (Views) zapisanego widoku zawiera zapis nowego widoku, zmianę nazwy, udostępnianie i usuwanie, zgodnie z tymi samymi uprawnieniami co kontrolki na komputerze.

`GET/POST /tables/{id}/views` oraz `GET/PATCH/DELETE /tables/{id}/views/{view_id}`
listują, tworzą, czytają, aktualizują i usuwają je. Lista jest stronicowana przez
`skip` i `limit` (najwyżej 100): najpierw własne widoki wywołującego, potem
współdzielone, w każdej grupie według nazwy; `total` liczy wszystkie. `config` to `{filters, search, sort,
visible_columns, group_by, display, calendar, timeline, kanban}` - `RecordQuery` oraz pola potrzebne tylko
renderowaniu konsoli: `visible_columns` (`null` oznacza każdą żywą kolumnę) i
`group_by` (żywa kolumna `single_select`, dla kolumn tablicy kanban).

`kanban` jest opcjonalne w widoku Kanban: `swimlane_by` (żywa kolumna
`single_select`, `user` lub `agent` inna niż `group_by`) dzieli tablicę na wiersze,
`column_limits` przypisuje identyfikatorowi opcji kolumny tablicy największą liczbę
kart, od 1 do 999, a `card_sum_field` (żywa kolumna `number`, `integer` lub `rating`)
jest sumowana w każdej kolumnie i wierszu. Kolumna, która nie pasuje, jest odrzucana
przy zapisie widoku; kolumna zarchiwizowana lub o zmienionym typie albo limit
kolumny tablicy, której już nie ma, znika przy odczycie widoku.

`kanban.sprint` uruchamia tablicę w sprintach: `link_field` (żywa kolumna `link`
tej tabeli, do tabeli ze sprintami), `start_field` i `end_field` (żywe kolumny
`date` tamtej tabeli, sprawdzane względem niej jako wywołujący przy zapisie widoku),
`done_lanes` (od jednej do dwudziestu opcji `group_by`, których rekordy liczą się
jako zrobione) i opcjonalne `assignee_field` (żywa kolumna `user`). Punktami jest
`card_sum_field`; bez niego każdy rekord liczy się jako jeden. Odczyt widoku usuwa
blok, gdy znika jego kolumna powiązania albo każda kolumna „zrobione”.

`GET /tables/{id}/views/{view_id}/sprint?on=&time_zone=` odczytuje sprint trwający
w dniu `on`, przy nakładaniu się ten rozpoczęty najpóźniej, z dniem sprintu,
punktami zrobionymi i wszystkimi, udziałem każdej osoby, niezrobionymi rekordami z
ich rewizjami i burndownem z punktem na każdy dzień do `on`, przy czym dzień kończy
się o północy w `time_zone`. Burndown pochodzi z historii statusów rekordów, przy
obecnym składzie i punktach sprintu. `sprint` jest `null`, gdy żaden nie trwa;
`next_sprint` to pierwszy, który zaczyna się po nim. Odczyt obejmuje do 500 rekordów.

`POST /tables/{id}/views/{view_id}/sprint/complete` z `sprint_id`, `move_to` (sprint
albo `null` dla backlogu) i `records` (każdy `record_id` i jego `expected_revision`)
wymaga `tables:edit`. Zapisuje każdy rekord osobno, więc rekord zmieniony w
międzyczasie zostaje, wraca w `failed` z `revision_conflict` (albo `not_in_sprint`,
`not_found` lub `refused`), a pozostałe i tak się przenoszą.

`calendar` jest wymagane w widoku kalendarza: `date_field` (żywa kolumna `date` lub `datetime`),
opcjonalne `end_field` tego samego typu, `title_field` i `color_by` (kolumna
`single_select`), `mode` (`month`, `week` lub `day`) oraz do ośmiu `layers`
(`{"kind": "view", "view_id": ...}`, `{"kind": "my_tasks"}`, `{"kind": "agent_runs"}`).

`timeline` jest wymagane w widoku osi czasu: `start_field` (żywa kolumna `date` lub
`datetime`) i `end_field` tego samego typu; opcjonalnie `title_field`, `group_by`
(kolumna `single_select` lub `link`), `status_field` (kolumna `single_select`),
`owner_field` (kolumna osoby lub agenta), `progress_field` (kolumna `number`,
`integer` lub `rollup`), `dependency_field` (kolumna `link` do tej samej tabeli),
`line_field` (kolumna `boolean`); oraz `scale` (`week`, `month` lub `quarter`).

Obiekt `display` przechowuje `column_order`, `hidden_system_columns`, `wrap_text`, `date_format` i `time_format`. Starsze widoki zachowują kompaktowy wygląd i formatowanie języka. Jawne `visible_columns: []` ukrywa wszystkie kolumny niestandardowe.

| Pole | Znaczenie |
|---|---|
| `kind` | `table`, `kanban`, `list`, `calendar` lub `timeline` - widok jest zapisany *dla* jednego rodzaju |
| `visibility` | `private` (tylko właściciel) lub `shared` (każdy, kto widzi tabelę) |
| `can_manage` | Czy ten wywołujący może zmienić nazwę lub przekonfigurować widok; udostępnia go tylko właściciel |
| `can_delete` | Czy ten wywołujący może usunąć widok |

Listowanie, odczyt i usunięcie rozwiązują się względem tabeli (`tables:view`);
utworzenie lub zmiana widoku wymaga `tables:edit` na tabeli, więc właściciel,
któremu odebrano prawo edycji, nadal może usunąć swoje widoki, ale nie może już
ich przekształcić ani udostępnić.

Zmiana lub usunięcie widoku jest węższe:
tylko jego właściciel albo wywołujący, którego [scope](permissions.md) dla
`tables:edit` to `ALL` - nie "każdy, kto może edytować tabelę" - więc
współdzielony edytor nie może po cichu przestawić zapisanego filtra innego
członka. Odmowa działa tak samo jak przy każdym innym zapisie na jednym zasobie
tutaj: `NOT_FOUND` (404), nigdy 403, który ujawniłby istnienie widoku wywołującemu,
któremu go odmówiono. `can_manage` i `can_delete` mówią, co z tych dwóch ten
wywołujący może zrobić.

Prywatny widok innego członka jest jeszcze węższy: nawet wywołujący ze scope
`ALL` może go tylko usunąć, nigdy zmienić ani odczytać, więc `PATCH` odpowiada
`NOT_FOUND` tak, jak dla widoku, który nie istnieje. A `visibility` widoku
zmienia tylko jego właściciel: każdy inny, kto wyśle inną wartość, dostaje
odmowę `AUTHORIZATION_ERROR` (403), bo ten widok i tak ma już przed sobą.

Zarchiwizowanie kolumny jest odrzucane z `SCHEMA_DEPENDENCY`, wskazując widok, gdy
widok, który wywołujący może zarówno zobaczyć, jak i zmienić, nadal używa jej do
filtrowania, sortowania lub grupowania: jeden z jego własnych albo - dla
wywołującego, którego scope dla `tables:edit` to `ALL` - współdzielony. Żaden inny
widok nie blokuje archiwizacji i nie jest wymieniany, bo wywołujący nie mógłby go
usunąć z drogi; dotyczy to każdego prywatnego widoku innego członka, którego nie
ujawnia się nawet wywołującemu ze scope `ALL`. Samo pokazywanie kolumny w
`visible_columns` też nie blokuje.

To, co widok nadal wskazuje z kolumny, która nie jest już żywa, jest pomijane przy
jego odczycie: filtr na niej znika, sortowanie po niej wraca do `created_at`,
grupowanie po niej jest czyszczone, a ona sama wypada z `visible_columns` - widok,
który nie pokazuje już żadnej z wybranych kolumn, pokazuje wszystkie żywe. Kalendarz,
którego kolumna początku zniknęła, nie ma kalendarza, dopóki nie wybierze się jej
ponownie; brakująca kolumna końca, tytułu lub koloru jest pomijana. Oś czasu bez
kolumny początku lub końca prosi o nie ponownie; każda inna brakująca kolumna jest
pomijana. Zapisana
konfiguracja nie jest przepisywana.

### Strony i widoki { #views-for-pages }

Opublikowany [artefakt](artifacts.md#live-data) nie czyta przez widok. Jego bindingi
to **zapytania strony**: tabela, filtry, sortowanie, limit i pola, które strona
czyta, a które platforma zapisuje w wersji strony przy publikacji. Binding może
wystartować od zapisanego widoku — agent znajduje go przez `list_views`, które dla
tabel, które może czytać, zwraca id każdego widoku, jego kolumny i to, czy jest
współdzielony — ale filtry i sortowanie widoku są wtedy **kopiowane** do strony.
Późniejsza edycja, udostępnienie, zmiana nazwy czy usunięcie widoku niczego na
stronie nie zmienia, a `visible_columns` i `group_by` widoku są ignorowane: o kolumnach
decyduje `fields` bindingu.

Widoku z wyszukiwaniem pełnotekstowym nie można powiązać, bo wyszukiwanie dopasowuje
każdą żywą kolumnę tekstową i poszerzałoby się wraz z dodawaniem kolumn; publikacja
jest odrzucana i nazywa widok. Tak samo widok, którego filtr wskazuje kolumnę, której już nie ma.

O tym, kto może czytać rekordy strony, nie decyduje widok. Są czytane z dostępem
właściciela strony, gdy właściciel wyraził zgodę, a dostęp do tabeli jest wszystko
albo nic: `read` daje każdy wiersz i każdą żywą kolumnę. Zapytanie strony to sposób,
w jaki wiersze tabeli docierają do osób, które nie mogłyby jej otworzyć, i właściciel
jest o to najpierw pytany. Zobacz
[Artefakty](artifacts.md#consent-the-owner-decides-who-reads-the-data).

Zapytanie strony zapisuje `revision` każdej kolumny, do której sięga: jej pola,
kolumny filtra i sortowania, wejścia formuły, link i cel lookupu albo rollupu oraz
kolumnę, którą każda powiązana tabela etykietuje swoje rekordy. Binding staje się
`unavailable` (`source_changed`), gdy któraś z nich poszła dalej albo została
zarchiwizowana, albo gdy zarchiwizowano tabelę, do której sięga, a pozostałe bindingi
nadal działają. Nic nie blokuje z tego powodu zmiany tabeli: strona nie jest
zależnością, która blokuje archiwizację. `share_view` już nie istnieje; dla strony
nie ma prywatnego widoku do udostępnienia.

## Wyzwalacze { #triggers }

**Ustawienia widoku** zapisanej tablicy ustalają jej **Wiersze**, **Sumę** i
największą liczbę kart w każdej kolumnie. Z wierszami każda kolumna każdego wiersza
przyjmuje upuszczoną kartę, a przeniesienie między wierszami zapisuje obie kolumny
w jednej aktualizacji z rewizją rekordu, z tym samym komunikatem o konflikcie co
przeniesienie między kolumnami. Tablica z wierszami wczytuje naraz do 500 rekordów,
więc liczniki i sumy obejmują całą tablicę; kolumna ponad limitem jest oznaczona,
ale nic nie blokuje przeniesienia. Karta pokazuje przypisanego agenta, który
pracuje dla Ciebie albo na Ciebie czeka, wraz z jego krokiem.

Tablica w sprintach pokazuje nad kolumnami trwający sprint, z jego dniem,
zrobionymi punktami, burndownem i udziałem każdej osoby, i wyświetla tylko rekordy
tego sprintu; gdy żaden nie trwa, podaje, kiedy zaczyna się następny, i pokazuje
wszystkie rekordy. **Zakończ sprint** przenosi to, co niezrobione, do następnego
sprintu albo do backlogu i podaje, ile rekordów ktoś zmienił po otwarciu tablicy;
te zostają na miejscu. **Ustawienia widoku** wybierają kolumnę sprintu, kolumny dat
sprintów, kolumny „zrobione” i kolumnę osoby; tablica nie ma sprintów, dopóki nie
wybierzesz trzech pierwszych.

Kolumny Kanbana wczytują po 25 kart. **Wczytaj więcej** zachowuje dotychczasowe karty; po błędzie strony dostępne jest ponowienie. Zmianę grupowania można zapisać w aktywnym widoku. Odczyt prywatnego widoku po zmianie typów kolumn przez innego członka usuwa niezgodne filtry, sortowanie i grupowanie ze zwracanej konfiguracji, bez nadpisywania zapisanego widoku właściciela. Zapytanie strony tracące filtr wymaga ponownej zgody.

Zdarzenia tabel używają zegara ściennego przy wstawianiu po blokadzie mutacji, zgodnego z aktywacją triggera. Transakcja rozpoczęta przed aktywacją może nadal utworzyć późniejsze, kwalifikujące się zdarzenie. Migracja `0229_table_event_wall_clock.py` zmienia przyszłe znaczniki czasu; nie odtwarza wcześniej pominiętych zdarzeń, co mogłoby powielić efekty.


[Workflow](workflows.md#when-a-table-record-is-added), którego węzłem wyzwalacza jest
**Rekord tabeli** (Table record), po publikacji uruchamia się dla tego, co dzieje się z rekordami jego
tabeli - dodania, zmiany lub usunięcia, zależnie od `events`; domyślnie tylko dodania -
niezależnie od drogi: w konsoli, przez API, przez narzędzie tabel agenta albo krok tabeli
innego workflow. Upsert, który tworzy rekord, to dodanie, a taki, który go aktualizuje,
to zmiana. Publikacja wymaga dostępu do odczytu tabeli i prawa do uruchamiania workflow,
bo działa on jako członek, który go opublikował, nigdy jako autor rekordu. Dostęp tego
członka jest sprawdzany ponownie przy każdym zdarzeniu.

Wyzwalacz uruchamia wersję, która go włączyła, a następna publikacja przenosi go na
nową wersję. Jego filtry używają operatorów z [Listowania i
filtrowania](#listing-and-filtering) i są oceniane na rekordzie takim, jaki został
dodany lub zmieniony, albo jaki był przed usunięciem. Zmiana uruchamia go tylko wtedy,
gdy zmieniła się jedna z kolumn wybranych dla tabeli, o ile kolumny są wybrane.

Przekazuje runowi rekord: `record_id`, `event`, `values` według id kolumn, te same
wartości jako `fields` według etykiet i `author_id`, a przy zmianie lub usunięciu
także `before` oraz kolumny `changed` według etykiet. **Wyzwalacze** na stronie tabeli
wymienia workflow, które od niej startują, wstrzymuje i wznawia każdy z nich oraz
otwiera jego historię.

Wstrzymanie go tam wymaga `tables:edit` na tabeli. Wznowienie znowu uruchamia
workflow jako osobę, która go opublikowała, więc wymaga też `workflows:edit` i
`workflows:run` na tym workflow, tak jak własny przełącznik **Aktywny** (Active) workflow;
członek, który może edytować tabelę, ale nie workflow, dostaje odpowiedź, że
workflow nie istnieje.

Wyzwalacz startuje tylko dla rekordów dodanych, gdy jest włączony. Włączenie -
publikacja albo wznowienie - bierze blokadę schematu tabeli, na którą czeka każdy zapis rekordu, więc żaden
rekord zatwierdzony przed tą chwilą go nie uruchomi, a nic dodanego, gdy był wyłączony,
nie zostanie odtworzone. Job `workflow-table-triggers`, uruchamiany co dziesięć sekund, odczytuje zdarzenie
outbox każdego nowego rekordu, więc wyzwalacz startuje w ciągu około dziesięciu sekund. Decyduje raz na wyzwalacz i zapisuje decyzję;
drugi przebieg albo drugi worker znajduje tę decyzję i niczego nie uruchamia.

**Historia** wymienia każdą decyzję, od najnowszej, bez wartości rekordu:

| Widoczne jako | Dlaczego |
|---|---|
| Rozpoczął uruchomienie | Każdy filtr był spełniony; run jest podlinkowany |
| Pominięty | Rekord nie pasował albo dodano go, zanim wyzwalacz włączono |
| Zablokowany | Uruchomiłby sam siebie ponownie, łańcuch przekroczył pięć wyzwalaczy w głąb albo 50 runów, albo run odrzucił limit przyjęć |
| Nie udało się uruchomić | Członek, jako który działa, nie może już czytać tabeli ani uruchamiać workflow, albo nie udało się odczytać utworzenia rekordu |

Workflow, który zapisuje do tabeli, może uruchomić jej wyzwalacze, i tak dalej przez
kolejne tabele. Każdy run niesie łańcuch, do którego należy, a wyzwalacz, przez który
łańcuch już przeszedł, jest blokowany zamiast uruchamiany ponownie - to powstrzymuje
dwa workflow dodające rekordy do swoich tabel przed zapętleniem. Kolumny, którą
wyzwalacz filtruje, nie da się zarchiwizować, dopóki wyzwalacz jego workflow nie
przestanie po niej filtrować i nie zostanie opublikowany, nawet gdy jest wstrzymany, a
tabeli, od której startuje opublikowany workflow, nie da się zarchiwizować, dopóki ten
workflow nie zacznie startować inaczej.

## Co zatwierdza się razem { #what-commits-together }

Zapis rekordu, jego wiersz historii, jego potwierdzenie idempotencji i, dla create,
wiersz outbox `table.record.created` są zapisywane w jednej transakcji i zatwierdzane
lub wycofywane razem. Błąd na dowolnym kroku nie zostawia żadnego z nich. Zmiany
tabeli i schematu trafiają do [audit log](governance.md); zmiany rekordów trafiają do
historii per rekord, która przechowuje komórki dotknięte każdą zmianą.

Dwa z tych magazynów trzymają kopie tego, co zapisano. Receipt trzyma cały rekord tak, jak
zwrócił go zapis, a history trzyma to, co się zmieniło, więc usunięcie rekordu usuwa
bieżący wiersz i zostawia oba, dopóki nie usunie ich retencja. Wiersze outbox trzymają id.
Traktuj wszystkie trzy jako dane osobowe, jeśli takie są komórki; zobacz
[ochronę danych](data-protection.md#the-database) oraz
[limity i retencję](#limits-and-retention).

Wiersz outbox to przekazanie temu, co reaguje na nowy rekord: dziś są to
[wyzwalacze](#triggers). Ich heartbeat pobiera niedostarczone wiersze we własnej sesji,
ocenia każdy względem wyzwalaczy tabeli i oznacza go jako wysłany w tej samej transakcji.
Niewysłany wiersz jest usuwany tylko przez własne, znacznie dłuższe okno retencji (poniżej)
- to dead-letter cutoff dla workera, który tak długo nie działał, a nie deklaracja, że
zdarzenie zostało kiedykolwiek odebrane.

## Limity i retencja { #limits-and-retention }

Tenant może rozrosnąć wspólną bazę tylko tak, jak pozwala wdrożenie. Każdy limit to
ustawienie wdrożenia, obowiązuje **per organizacja**, więc użycie jednego tenanta nigdy nie
liczy się na konto innego, i jest odrzucany kodem `QUOTA_EXCEEDED` (402), gdy zapis by go
przekroczył.

| Ustawienie | Domyślnie | Ogranicza |
|---|---|---|
| `TABLES_MAX_PER_ORGANIZATION` | 200 | Tabele organizacji. Zarchiwizowane się liczą, bo tabela nigdy nie jest usuwana |
| `TABLES_MAX_RECORDS_PER_TABLE` | 100 000 | Rekordy w jednej tabeli. Aktualizacja rekordu w pełnej tabeli jest dozwolona |
| `TABLES_MAX_IMPORT_BYTES` | 100 MiB | Jeden plik CSV importowany w tle |
| `TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` | 10 GiB | Pliki, które importy w tle jednej organizacji trzymają naraz |
| `TABLES_MAX_RECORD_BYTES` | 1 000 000 | Zserializowane wartości jednego rekordu, w bajtach |
| `TABLES_MAX_STORAGE_BYTES_PER_ORGANIZATION` | 1,073,741,824 | Bajty danych JSONB PostgreSQL na organizację łącznie dla rekordów (ich wartości i tego, co wypełnienie agenta zapisało o każdej komórce), historii, potwierdzeń, outboxa i komentarzy do rekordów; narzut tabel i indeksów jest osobny |

Łączny limit jest sprawdzany w savepoincie zmiany, pod blokadą organizacji, przed commitem. Przekroczenie cofa rekord i wszystkie zachowane kopie, także dla wiersza importu; pozostałe wiersze są raportowane jako odrzucone. Ponowienie z potwierdzenia, zapis bez zmian, odczyt i usuwanie nadal działają po obniżeniu limitu. Retencja zwalnia usuwane bajty.

Odmowa nazywa limit i jego pułap w `details` (`{"quota": "records", "limit": 100000}`),
nigdy treść, i zapisuje wpis `table.quota_refused` w [audit log](governance.md) z tymi
samymi dwoma polami. Odrzucone żądanie niczego nie zapisuje. Zapisy są też ograniczone do
`RATE_LIMIT_TABLE_WRITES_PER_MINUTE` (300) na członka i organizację, w konsoli tak samo jak
przez API; członek ponad limit dostaje 429 z `Retry-After`. Zobacz
[konfigurację](configuration.md#rate-limiting).

**Co trzyma history.** Create trzyma cały rekord w `after`, a delete trzyma cały rekord w
`before`; limit rekordu ogranicza oba. Rekord sprzed limitu, albo zapisany zanim
`TABLES_MAX_RECORD_BYTES` obniżono, wciąż może go przekraczać - jego delete trzyma wtedy
`before` jako `{"omitted": {"bytes": <jego rozmiar>, "limit": <limit>}}` zamiast wartości,
i mimo to się udaje. Update trzyma tylko komórki, które się zmieniły: `before` zawiera ich
wcześniejsze wartości, a `after` nowe, a kolumna nieobecna po jednej stronie była tam
pusta. Edycja jednej komórki dużego rekordu kosztuje więc jedną komórkę, choćby powtarzana
bez końca.

**Retencja.** Codzienny [sweep retencji](governance.md#retention) usuwa też dane tabel,
twardo i partiami, dla każdej organizacji:

| Co | Usuwane, gdy | Ustawienie |
|---|---|---|
| Receipts | Starsze niż 24 godziny | `TABLES_RECEIPT_TTL_HOURS` |
| Wiersze outbox | Wysłane ponad 3 dni temu | `TABLES_OUTBOX_RETENTION_DAYS` |
| Niewysłane wiersze outbox | Nigdy niewysłane i mające 30 dni: heartbeat wyzwalaczy nie działał tak długo i dla tych rekordów żaden wyzwalacz nie wystartuje | `TABLES_OUTBOX_UNDISPATCHED_RETENTION_DAYS` |
| History | Starsza niż 365 dni, dla usuniętego rekordu tak samo jak dla żywego | `TABLES_HISTORY_RETENTION_DAYS` |

Sweep zapisuje jeden wpis audytu na organizację, nazywający klasę (`table_receipts`,
`table_outbox`, `table_history`) i liczbę. To ustawienia wdrożenia, a nie per organizacja.
Samych rekordów i tabel sweep nigdy nie usuwa.

`RATE_LIMIT_TABLE_WRITES_PER_MINUTE` to przydział *per member*, więc budżet jednego przebiegu
dla każdej z trzech klas skaluje się zarówno z nim, jak i z liczbą aktywnych członków
organizacji, z zapasem, żeby istniejąca zaległość się kurczyła, a nie tylko utrzymywała na
stałym poziomie - każdy member piszący bez przerwy naraz nigdy nie wyprzedza sweepa, aż do
hojnego limitu na to, dla ilu członków budżet jednego przebiegu organizacji się skaluje.
Liczby są w [konfiguracji](configuration.md#virtual-tables-limits-and-retention). Zaległość
ponad to jest usuwana w kilku kolejnych przebiegach, tak jak w każdej innej klasie.

## Kto co może { #who-can-do-what }

| Permission | Kto ją ma |
|---|---|
| `tables:view` | Owner, admin, builder i operator widzą wszystkie tabele; member i viewer widzą własne, widoczne dla organizacji i udostępnione |
| `tables:edit` | Owner i admin edytują wszystkie; builder edytuje własne i udostępnione; member edytuje własne |
| `tables:create` | Owner, admin, builder, member |

`tables:view` i `tables:edit` to permissions zasobowe, więc [grant](permissions.md) na
jedną tabelę poszerza rolę tylko dla tej tabeli: viewer z `edit` na jednej tabeli
edytuje tę tabelę i nic więcej. Udostępnianie używa tych samych tras
`/tables/{id}/sharing` co inne zasoby współdzielone. Rekordy dziedziczą dostęp swojej
tabeli, a schemat to wymusza: wiersz records, history lub outbox odwołuje się do swojej
tabeli także przez organizację, więc nie może wskazać tabeli innego tenanta.

Tabela innej organizacji i tabela, do której wywołujący nie ma dostępu, to w obu
przypadkach 404. Kontekst bez zalogowanego podmiotu nie dociera do niczego.

Czy konkretny wywołujący może edytować konkretną tabelę, jest też bezpośrednio na
przewodzie: `TableSummary.can_edit` i `TableRead.can_edit` są rozwiązywane po
stronie serwera (scope roli lub jawny grant) i wysyłane przy każdym odczycie, tak
samo jak `Agent.can_run` - więc wiersz katalogu albo strona szczegółów nigdy nie
musi zgadywać, czy jej kontrolki edycji zostałyby odrzucone. Własne `can_manage` i
`can_delete` zapisanego widoku to ta sama idea, o jeden poziom niżej (zobacz
[Zapisane widoki](#saved-views)).

## Błędy { #errors }

Każda odmowa odpowiada `{"error": {"code", "message", "details"}}`, a `code` jest tym,
według czego klient się rozgałęzia.

| Kod | Status | Znaczenie |
|---|---|---|
| `REVISION_CONFLICT` | 409 | Rekord zmienił się od odczytu |
| `REVISION_REQUIRED` | 428 | Upsert istniejącego rekordu potrzebuje `expected_revision` |
| `SCHEMA_VERSION_CONFLICT` | 409 | Schemat zmienił się od odczytu |
| `SCHEMA_DEPENDENCY` | 409 | Coś zależy od tego, co zmiana usuwa |
| `TABLE_ARCHIVED` | 409 | Tabela odrzuca zapisy |
| `BAD_REQUEST` | 400 | Przywrócenie wskazało tabelę, która nie jest zarchiwizowana |
| `ALREADY_EXISTS` | 409 | Nazwa tabeli, nazwa widoku lub external id jest zajęte |
| `INVALID_RECORD` | 422 | Wartość nie pasuje do kolumny; `details.fields` wskazuje każdą |
| `ARCHIVED_COLUMN` | 422 | Wartość wskazuje zarchiwizowaną kolumnę |
| `INVALID_QUERY` | 422 | Filtr lub sortowanie, na które tabela nie odpowie |
| `INVALID_SCHEMA` | 422 | Niespójna zmiana schematu |
| `IDEMPOTENCY_KEY_REUSED` | 422 | Klucz został użyty dla innego żądania |
| `IDEMPOTENCY_RESULT_PURGED` | 409 | Wynik starszej operacji zbiorczej usunięto podczas aktualizacji; klucz blokuje kolejny zapis do wygaśnięcia |
| `QUOTA_EXCEEDED` | 402 | Zapis przekroczyłby limit przechowywania; `details` nazywa limit (`tables`, `records`, `record_bytes`, `storage_bytes`) i jego pułap |
| `RATE_LIMIT_EXCEEDED` | 429 | Za dużo zapisów do tabel w ostatniej minucie; zobacz `Retry-After` |
| `VALIDATION_ERROR` | 422 | Samo żądanie jest wadliwe: zły typ, nieznane pole, limit albo NUL, znak nowego wiersza lub osamotniony surogat w id, kluczu lub nazwie. Trasa odrzuca je, zanim uruchomi się serwis |
| `AUTHORIZATION_ERROR` | 403 | Wywołujący nie ma permission, której wymaga trasa kolekcji (`tables:view`, `tables:create`) |
| `CONCURRENT_CHANGE` | 409 | Upsert przegrał wyścig z usunięciem tego samego rekordu. Ponów go |
| `NOT_FOUND` | 404 | Nie ma takiej tabeli ani rekordu albo wywołujący nie ma do nich dostępu |

## Wywoływanie serwisu z Pythona { #calling-the-service-from-python }

```python
service = VirtualTableService(db)
table = await service.create_table(
    ctx,
    TableCreate(
        name="Orders",
        columns=[
            ColumnInput(label="Customer", type="text"),
        ],
    ),
)
customer = str(table.columns[0].id)

written = await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme"}),
    operation_key="import-2026-09-21-row-17",
)

# Send the revision back to change it; a stale one raises RevisionConflictError.
await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme Ltd"}, expected_revision=written.record.revision),
)
```

Organizacja zawsze pochodzi z `ctx`, nigdy z argumentu. Serwis nigdy nie robi commit:
robi go sesja żądania, a worker ma własny zakres sesji.

## Dodawanie typu kolumny { #adding-a-column-type }

Typ kolumny to jeden wpis w `COLUMN_TYPES` w
`backend/app/services/virtual_tables/types.py`, z nazwą w `ColumnTypeName` w
`backend/app/schemas/virtual_table.py`. Wpis mówi, jak komórka jest odczytywana z
rekordu do porównań i sortowania (`SqlKind`), które operatory filtrów przyjmuje, czy
się sortuje, i jaki walidator przechodzi każdy zapis i każdy operand filtra. Walidator
zwraca wartość tak, jak zostanie zapisana, albo rzuca `CellProblem` z komunikatem dla
tego, kto ją zapisał. Każda powierzchnia woła ten sam serwis, więc konsola, API,
agenci i workflow przyjmują nowy typ od razu, a [wyzwalacz](#triggers) filtruje po nim
według tych samych reguł.

Konsola potrzebuje typu w `ColumnTypeName` w `frontend/src/types/tables.ts`, edytora w
`record-cell-editor.tsx`, wyboru w dialogach schematu i tworzenia tabeli oraz etykiety
w trzech katalogach komunikatów. Testy należą do
`backend/tests/test_virtual_table_types.py` dla walidatora oraz do testu
integracyjnego, który zapisuje, filtruje i sortuje rekord nowego typu.

Przy tworzeniu pustej tabeli wymagane kolumny nie potrzebują wartości domyślnych: każdy nowy rekord musi podać ich wartości. Dodanie wymaganej kolumny do istniejącego schematu nadal wymaga wartości domyślnej, aby chronić istniejące rekordy.

## Trwałe zadania {#durable-tasks}

**Agent** również może mieć współdzieloną tablicę zadań. Dostęp wynika z aktualnych uprawnień do agenta; edycja zadań wymaga dodatkowo edycji tabel oraz możliwości uruchamiania tego agenta. Właściciel lub edytor agenta może zarządzać tablicą. Przypisanie agenta do prywatnego zadania nie udostępnia tego zadania. W AgenticOS MCP `create_task` i `ensure_task_board` używają istniejącej tabeli zakresu lub tworzą ją przy pierwszym użyciu. Wybieraj zakres prywatny dla spraw osobistych, projekt dla wyników projektu, a agenta dla jawnie wskazanej kolejki agenta. Przy niejasnym zakresie dopytaj; nie udostępniaj prywatnych treści domyślnie.

Zadanie projektowe można utworzyć z prywatnej rozmowy spoza projektu. Pozostaw rozmowę roboczą niewskazaną: zadanie otworzy własną rozmowę w projekcie, bez podpinania prywatnego transkryptu. Jawne wskazanie rozmowy z innego projektu zostanie odrzucone.

Zadaniami zarządzasz w **Tabele** (Tables, `/tables`). **Praca w tle** (`/work`) pokazuje uruchomione rozmowy w tle i ich historię. Zadanie jest rekordem Virtual Table z odnośnikiem do rozmowy roboczej i jedną sprawą w Inbox, gdy potrzebna jest reakcja. Tabela, Kanban i API używają tej samej rewizji; nie ma osobnej synchronizowanej listy TODO.

Tabela zadań powstaje przy pierwszym użyciu dla **osoby**, **projektu**, **grupy** lub **organizacji** i jest używana ponownie. Projects i Groups mają akcję **Zadania**, a Tables otwiera prywatną tabelę. Instalacja ani nowe członkostwo nie tworzą pustych tabel. Pierwsze utworzenie wymaga `tables:create`. Dostęp projektowy i członkostwo grupowe są sprawdzane na bieżąco; prywatne zadania są ukryte również przed innym właścicielem organizacji. Dotyczy to także zwykłego API tabel, odnośników i zapisanych widoków. Istniejące własne tabele zadań i presety śledzenia projektu nie są automatycznie konwertowane.

Zakładka **Zadania** projektu pokazuje jego tablicę wyłącznie jako kanban. **Nowe zadanie** zajmuje w nagłówku projektu miejsce **Nowego czatu**, a **Wyzwalacze** i akcje samej tabeli są pozycjami menu **…** obok zapisanego widoku.

Zadanie ma tytuł, notatki rich text, stan, osobne relacje **Osoba** i **Agent**, **Następny krok**, czas **Rozpocznij** i **Termin**. Termin jest wyłącznie datą wykonania. Rozpoczęcie zadania osoby planuje przypomnienie w Inbox bez modelu. Rozpoczęcie zadania agenta planuje jedno wykonanie przypiętej wersji przez obecny runner routines; brak czasu oznacza teraz. Nadal obowiązują sprawdzone źródła, aktualne uprawnienia, budżety i zgody. Przypisanie nie udostępnia kont innej osoby. Wynik agenta trafia do powiązanej rozmowy roboczej albo nowej prywatnej rozmowy i czeka na sprawdzenie. Błąd blokuje zadanie.

Wyniki routines kierowane do Inbox zachowują jedno prywatne zadanie na sprawę źródłową. Nowa rewizja źródła używa tego samego zadania i rozmowy. Oznaczenie zadania jako zrobione zamyka sprawę; zamknięcie sprawy kończy zadanie. Potwierdzenie odczytania tego nie robi. Anulowanie lub usunięcie wycofuje oczekujące przypomnienia i zatrzymuje kolejne narzędzia agenta; nie cofa działania już wysłanego do zewnętrznego dostawcy. Draft maila nie jest wysłany: najpierw zleć wysłanie w rozmowie, a zadanie zakończ dopiero po sukcesie.

AgenticOS MCP udostępnia `list_task_boards`, `ensure_task_board`, `list_tasks`, `get_task`, `create_task` i `update_task`. Stałe `external_id` deduplikuje źródła. Aktualizacja wymaga `expected_revision`; nieaktualna edycja zwraca 409. HTTP używa `/tasks/boards`, `/tasks` i `/tasks/{id}` pod `/api/v1`. Podstawowe pola i stany zachowują tożsamość; można dodawać własne kolumny, ale nie zmieniać typów ani archiwizować podstawowych. Tabela otrzymuje widoki Board, Planned, Agent tasks i Waiting for review. Checklista `write_plan` pozostaje wewnętrznym planem wykonania i nie planuje trwałych zobowiązań.


Członkostwo w grupie pozwala czytać jej tablicę zadań; zapis wymaga dodatkowo uprawnienia do edycji tabel lub jawnego grantu edycji. Gdy osoba przypisana do przypomnienia traci dostęp, zadanie zostaje zablokowane, a twórca otrzymuje sprawę w Inbox do przekazania pracy. Nowe rozmowy robocze zadań projektowych należą do tego projektu. Limit tabel może zablokować opcjonalne zadanie z wyniku routine, ale rozmowa robocza, sprawa Inbox i powiadomienie nadal są dostarczane.

Zapis na projektowej tablicy zadań wymaga dostępu do projektu oraz uprawnienia edycji tabel lub jawnego grantu Edit do tabeli. Usunięcie projektu, grupy albo prywatnego właściciela anuluje zadania w kolejce, zamyka ich sprawy i usuwa zarządzaną tabelę tego zakresu wraz z rekordami, historią i mediami w tej samej transakcji. Pozostałe zakresy pozostają nienaruszone.

Zmiana samej tablicy zadań jest węższa niż praca na niej. Zmiana nazwy tablicy, jej
kolumn albo domyślnego widoku oraz jej archiwizacja albo przywrócenie wymagają
`tables:edit` w scope `ALL` (owner albo admin) albo lidera scope tablicy: lidera grupy,
właściciela projektu, osoby, do której należy prywatna tablica. Każdy inny z odbiorców
tablicy nadal dodaje i edytuje zadania; `can_manage` tabeli mówi, co z tych dwóch może
wywołujący, a konsola pokazuje kontrolki samej tablicy tylko wtedy, gdy to prawda. Próba
bez tego kończy się odmową `AUTHORIZATION_ERROR` (403).

## Domyślny widok {#default-view}

Edytor tabeli może wybrać **Ustaw jako domyślny** w **Ustawieniach widoku**. Bieżący układ, filtry i grupowanie zapisują się jako współdzielony widok. Otwiera się on przy wejściu bez jawnych parametrów `view` lub `viewId`. Nowe tabele zadań zaczynają od Kanbana. Domyślny widok musi należeć do tej tabeli i być współdzielony; przed ustawieniem go jako prywatny trzeba wybrać inny domyślny widok. Usunięcie przywraca zwykły układ tabeli. API używa `PATCH /tables/{id}` z `default_view_id`; null usuwa wybór.

Notatki zadania są dokumentami rich text w Markdown, z edytorem i podglądem jak inne komórki dokumentowe. Osobne relacje **Osoba** i **Agent** mogą zachować człowieka odpowiedzialnego za zadanie i wykonującego je agenta. **Następny krok** wskazuje osobę albo agenta; po przygotowaniu wyniku wraca do osoby. Pracę agenta uruchamia odpowiedzialna osoba na własnym koncie. Przekazując zadanie, wybierz najpierw osobę jako następny krok i pozwól odbiorcy rozpocząć pracę na swoim koncie.


**Grupuj według** (Group by) w **Ustawienia widoku** zapisuje się automatycznie, gdy edytor wybierze kolumnę. Zmiana aktualizuje zapisany widok Kanban, którym może zarządzać; bez takiego widoku tworzy i wybiera widok prywatny. Odmowa zapisu zachowuje poprzednie grupowanie. Czytelnik może zmienić grupowanie tymczasowo. **Ustaw jako domyślny** (Set as default) w **Ustawienia widoku** zapisuje bieżący format dla wszystkich; zwykłe tabele otwierają się jako Table, dopóki edytor nie wybierze innego widoku domyślnego.

Nie można usunąć agenta, dopóki zarządzane zadanie zależy od jego zaplanowanego wykonania. Najpierw przepisz, ukończ lub anuluj te zadania; usunięcie agenta nie może po cichu porzucać ich wykonania.

Przywrócenie zarchiwizowanej zarządzanej tablicy zadań ponownie kolejkuje zaplanowane przypomnienia dla osób, także te, których termin minął podczas archiwizacji. Dostarczenie nadal sprawdza aktualny dostęp pierwotnego autora i odbiorcy; przywrócenie tablicy nie upoważnia do nowej pracy agenta. Zarchiwizowana tablica nie przyjmuje też zapisów od swoich zadań: sprawa rozstrzygnięta w tym czasie w Inbox zostawia zadanie bez zmian, a przywrócenie tablicy przenosi je wtedy do stanu zrobione lub anulowane. Ponowne otwarcie sprawy, której zadanie leży na zarchiwizowanej tablicy, jest odrzucane kodem `TABLE_ARCHIVED`.


Użytkownik z uprawnieniem tworzenia tabel dostaje brakującą prywatną tabelę zadań przy pierwszym wejściu do **Tabele**. Istniejąca tabela jest używana ponownie. Nie powstają wtedy zaległości organizacji ani agenta. W projekcie przycisk **Tabela zadań** (Task table) tworzy lub otwiera tabelę. Bez uprawnienia tworzenia dostępne tabele pozostają widoczne, bez próby niedozwolonego zapisu.

Inbox pokazuje zadanie, gdy człowiek ma coś zrobić albo sprawdzić wynik; nie jest drugim magazynem zadań. Monitory, triggery pocztowe i rutyny mogą tworzyć sprawy Inbox bez rekordów zadań. Task zapisujemy dla konkretnego zobowiązania wymagającego dalszej pracy, a nie każdego zdarzenia. Uzgodnioną konwencję tabeli i sprawdzony identyfikator można zapamiętać; aktualny stan zadania pozostaje w tabeli.
