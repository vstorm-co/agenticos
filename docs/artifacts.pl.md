---
source_sha: "f22a08404485"
---

# Aplikacje { #artifacts }

**Aplikacja** to strona, którą możesz opublikować samodzielnie lub z pomocą
agenta, na przykład raport tygodniowy, panel z wynikami albo prezentacja.
Czytelnicy otworzą kolejną wersję pod tym samym linkiem. Ty decydujesz,
[komu udostępnić stronę](#who-can-open-it).

## Tworzenie i edytowanie aplikacji { #create-and-edit-an-app }

Wybierz **Aplikacje → Nowa aplikacja (Apps → New app)**, a następnie
**Dokument (Document)**, **Slajdy (Slides)** lub **HTML**. Do utworzenia
aplikacji potrzebujesz konta członka organizacji z uprawnieniem
`artifacts:edit`. Zostajesz właścicielem nowej aplikacji. Na początku jest
prywatna i zawiera tylko szkic.

Możesz też zacząć od istniejącej treści.

- W opublikowanej aplikacji **Edytuj szkic (Edit draft)** otwiera wspólną
  kopię roboczą osób z prawem do edycji. **Użyj jako szablonu (Use as template)**
  tworzy osobny, prywatny szkic na podstawie źródła dostępnej Ci wersji.
  Komentarze, granty, zapytania o bieżące dane i akcje zostają w oryginale.
- W czacie ustaw podział wartości suwakiem lub wybierz ofertę, a następnie
  kliknij **… → Zapisz w Apps (Save to Apps)**. Powstanie prywatny szkic w formacie
  Markdown. Agent nie dostaje informacji o Twoim wyborze.

Tylko osoby z prawem do edycji widzą szkic, listę aktywnych redaktorów i
**Historię zmian (Edit history)**. Edytor automatycznie zapisuje pracę i może
połączyć zmiany w różnych miejscach tekstu źródłowego. Jeśli zmiany dotyczą
tego samego fragmentu lub ktoś opublikuje nowszą wersję, edytor wstrzyma
zapis. Przed ponownym wczytaniem strony wybierz **Zapisz kopię (Save a copy)**,
aby zachować własne zmiany w prywatnym szkicu. Historia obejmuje do 50 zapisów.
Po przekroczeniu 16 MiB lista może być krótsza.
Wybierz zapis w historii, aby porównać go z poprzednim.

Organizacja może przechowywać historię szkiców do 10 000 aplikacji. Łącznie
wszystkie zapisane rewizje, także w nieopublikowanych aplikacjach, mogą zajmować
1 GiB. Jeśli zapis przekroczyłby któryś z limitów, historia pozostaje bez zmian.

Poczekaj na komunikat **Zapisano (Saved)**, przejrzyj szkic i potwierdź
**Opublikuj zmiany (Publish changes)**. Jeśli szkic zmieni się w międzyczasie,
publikacja zostanie wstrzymana. Czytelnicy nadal widzą poprzednią wersję,
dopóki nie opublikujesz zmian i nie uzyskasz ewentualnej
[zgody na udostępnienie danych](#consent-the-owner-decides-who-reads-the-data).
Aby zmienić grono odbiorców, wybierz **Udostępnij (Share)**. Publiczny link
do konkretnej wcześniejszej wersji nadal ją otwiera.

### Dokumenty i slajdy { #documents-and-slides }

Przyciski **Podgląd (Preview)** i **Edytuj (Edit)** u góry przełączają czytanie i zmienianie aplikacji. Wybrany slajd pozostaje
na ekranie, a opublikowana wersja pozostaje bez zmian.

**Dokument** zapisuje treść w formacie Markdown. W edytorze wizualnym możesz
formatować tekst, nagłówki, listy i cytaty. Możesz też edytować źródło.
**Wstaw wizualizację (Insert a visual)** kopiuje do dokumentu jedną z ostatnich
[wizualizacji](#visuals). Każdy czytelnik opublikowanej wersji zobaczy kopię,
nawet jeśli później zmienisz oryginał.

W menu **DOCX** możesz wstawić w miejscu zaznaczenia wszystko, co dokument Word
pokazuje jako tekst: akapity, tabele, numery list, przypisy, zaznaczone pola
formularzy, równania, liczby z wykresów oraz każdy nagłówek i każdą stopkę raz.
Zachowane zostają tytuły, listy, pogrubienie, kursywa oraz linki do stron i adresów
e-mail. Komentarze recenzentów są pomijane.

Pobrany dokument ma edytowalne akapity,
listy, linki i tabele. Limit importu wynosi 10 MiB. Po konwersji sprawdź formatowanie.
Układ stron i osadzone multimedia nie przechodzą do nowego dokumentu: w miejscu obrazu
zostaje jego opis albo `[Image]`, a wizualizacje w Wordzie zastępują podpisy.

**Slajdy** otwierają edytor w formacie 16:9. Dodawaj i powielaj slajdy,
zmieniaj ich kolejność, przesuwaj pola tekstowe, obrazy PNG lub JPEG i wykresy
z jedną serią danych oraz zmieniaj rozmiar tych elementów. Prezentacja mieści
do 50 slajdów, po 50 obiektów na slajd i łącznie do 300 obiektów. Na wykresie
może być do 24 punktów. Wybieraj obrazy mniejsze niż 3 MB o rozdzielczości do
16 megapikseli. [Limit rozmiaru aplikacji](#supported-formats) obejmuje też obrazy.

Wybierz obiekt na slajdzie lub na liście **Warstwy**. Możesz zmienić krój,
rozmiar, kolor, wyrównanie i wyróżnienie tekstu. Zmień etykiety i wartości
wykresu, a potem wybierz typ kolumnowy, słupkowy, liniowy lub warstwowy.
Możesz też dodać prostokąt, elipsę, strzałkę lub linię.

W menu **Pliki prezentacji (Presentation files)** sprawdź liczbę pominiętych
obiektów przed potwierdzeniem importu PPTX. Import zastąpi slajdy w szkicu.
**Eksportuj PPTX (Export PPTX)** tworzy obiekty, które możesz edytować
w PowerPoincie. Możesz edytować wszystkie cztery typy wykresów. Układ i czcionki
mogą się zmienić.
Zachowaj oryginał, jeśli potrzebujesz pominiętych elementów.

**Pobierz szablon HTML (Download HTML template)** zapisuje edytowalną
prezentację wraz z kodem, który ją wyświetla. Jeśli zlecasz zmiany agentowi,
poproś go o edycję wyłącznie danych JSON w `agenticos-slides`. Pozostałych
stron HTML, w tym własnych prezentacji przeglądarkowych, nie można
eksportować do PPTX.

W edytorze **HTML** kliknij element na stronie. Pasek obok niego zmienia rozmiar
i kolor czcionki. **Edytuj tekst (Edit text)** otwiera panel z tekstami całej karty
lub wiersza, więc tytuł, cenę i przycisk zmienisz razem. Panel podpowiada trzy
rozmiary i kolory użyte na stronie. Kliknij wybrany rozmiar jeszcze raz, żeby wrócić
do rozmiaru ustawionego przez stronę.

Zmianę możesz też opisać słowami: wybierz **Zapytaj (Ask)** z nazwą agenta, który
zrobił aplikację. Jego propozycja otworzy się obok elementu, a **Użyj (Use it)**
wstawi ją do szkicu.

W prezentacji HTML z atrybutem `data-slide` lub klasą `slide` możesz wybrać slajd po
numerze. Zagnieżdżone znaczniki, style i skrypty zmienisz w widoku **Źródło**. Podgląd
szkicu blokuje skrypty aplikacji i żądania zewnętrzne. Interakcje sprawdź w prywatnej
opublikowanej wersji. Konwersja DOCX i PPTX wymaga `artifacts:view`.

Pliki DOCX i PPTX mają wspólny limit importu wynoszący 6 prób na osobę i 30 na
organizację w ciągu minuty. Eksport ma osobny limit z takimi samymi wartościami.
Każdy proces API obsługuje jednocześnie jeden eksport na organizację i najwyżej
dwa łącznie. Po odpowiedzi 429 odczekaj czas podany w nagłówku `Retry-After`.
Na przesłanie danych JSON masz 30 sekund. Limit to dwukrotność limitu rozmiaru
aplikacji plus 1 KiB, maksymalnie 10 MiB plus 1 KiB.

Apps odrzuca zbyt mocno skompresowane archiwa oraz pliki z ponad
1024 częściami lub o rozmiarze powyżej 24 MiB po rozpakowaniu. W danej instalacji
mogą obowiązywać niższe limity.

W dokumencie, na slajdzie lub na stronie HTML wybierz **Wstaw plik** (spinacz).
Wybierz plik lub upuść go w oknie. Wybierz **Podgląd**, **Karta pliku** lub **Link**.
Później możesz zmienić sposób wyświetlania. W dokumencie i na stronie zmienisz
szerokość, a na slajdzie także położenie i wysokość. PDF pokazuje pierwszą stronę i
link do oryginału.

Obsługiwane formaty to PDF, PNG, JPEG, GIF, WebP, MP4, WebM, MP3, M4A, Ogg, Opus i
WAV. Odtwarzanie zależy od przeglądarki. Limit jednego pliku wynosi 100 MiB lub
mniej, jeśli tak ustawił administrator. Aplikacja mieści 500 MiB wraz z miniaturami.
Łączny limit dla wszystkich aplikacji w organizacji wynosi 5 GiB i 10 000 plików.
W ciągu minuty każdy użytkownik może wysłać do sześciu żądań przesłania pliku, a cała organizacja do trzydziestu.
Miniatury PDF wliczają się do limitów miejsca.

Każda organizacja ma dwa osobne limity pobierania załączników na minutę.
Członkowie mogą pobrać 512 MiB, a osoby korzystające z linków publicznych
kolejne 512 MiB. Serwer rezerwuje żądany zakres danych. Po przerwaniu
pobierania zwraca niewykorzystaną część do tej samej puli w tej samej minucie.
Każdy proces API obsługuje do 16 pobrań
jednocześnie. Jedna organizacja może zająć do 10 miejsc, a edytor szkicu lub
użytkownicy jednego podpisanego tokenu do sześciu. Linki publiczne mogą zająć
łącznie do 10 miejsc w procesie i do ośmiu w jednej organizacji. Po osiągnięciu
limitu API zwraca kod 429 z nagłówkiem `Retry-After`.

Wersje korzystają z tych samych plików. Usunięcie bloku zachowuje poprzednie wersje
i nie zwalnia miejsca. Opcja **Użyj jako szablonu** kopiuje każdy plik z opublikowanej
treści tylko raz. Jeśli po konflikcie edycji zapiszesz prywatną kopię, trafią do niej
pliki z Twojego szkicu. Pliki i miniatury PDF wliczają się do limitów miejsca nowej
aplikacji i organizacji. W plikach DOCX i PPTX nazwy plików pojawiają się jako podpisy.

### Wartości z Tabel w szkicu { #table-values-in-a-draft }

Aby użyć liczby z [Virtual Tables](virtual-tables.md), kliknij
**Połącz dane (Link data)** i wybierz tabelę, rekord oraz kolumnę.
Odwołanie ma postać `{{table:<tableUUID>:<recordUUID>:<columnUUID>}}`.
W dokumencie wstaw je w zwykłym tekście Markdown. Na slajdzie skopiuj
odwołanie i wklej je do pola tekstowego lub jako wartość liczbową na wykresie.

Jeden szkic może zawierać do 20 różnych odwołań. Wybierz komórkę z pojedynczą
wartością o długości do 2000 znaków. Odwołania nie działają w adresach URL,
kodzie, osadzonych wizualizacjach ani w dowolnym kodzie HTML.

Edytor pobiera dane zgodnie z uprawnieniami osoby, która je odczytuje.
**Zamroź wartości (Freeze values)** zastępuje odwołania w szkicu widocznymi
wartościami. Od tej chwili widzą je wszystkie osoby z prawem do edycji.

Edytor sprawdza powiązane komórki co 10 sekund. Jeśli nie może odczytać
wartości, przed publikacją popraw odwołanie lub je usuń. Okno potwierdzenia
pokazuje dokładnie te wartości, które trafią do publikacji. Jeśli zachowasz
odwołania w szkicu, możesz ponownie opublikować stronę po zmianie danych.

!!! warning "Przed publikacją sprawdź, kto ma dostęp do strony"

    Gdy potwierdzisz publikację, widoczne wartości trafią do treści tej wersji.
    Odczyta je każdy jej czytelnik, nawet bez dostępu do tabeli. Późniejsze
    zmiany w tabeli nie wpłyną na tę wersję. Jeśli chcesz, żeby panel odświeżał
    dane przy otwarciu, skorzystaj z [danych na żywo](#live-data), dla których
    obowiązują osobne zasady zgody właściciela.

### Komentarze i sugestie { #comments-and-suggestions }

W oknie **Udostępnij (Share)** wybierz uprawnienia członka lub grupy.
Granty indywidualne i grupowe uzupełniają uprawnienia wynikające z roli.
Publiczny link nie daje dostępu do dyskusji.

| Dostęp | Na co pozwala |
|---|---|
| **Podgląd (View)** | Otwieranie opublikowanej strony bez komentarzy. |
| **Komentowanie (Comment)** | Dodatkowo odczyt i tworzenie wątków, odpowiedzi, wzmianki i sugestie. |
| **Edycja (Edit)** | Dodatkowo edycja szkiców, rozpatrywanie sugestii i publikowanie. |

Zaznacz tekst w edytorze lub na opublikowanej stronie i kliknij **Dodaj komentarz**.
Przy polu komentarza zobaczysz zaznaczony cytat. Podgląd wyróżnia fragmenty
z otwartymi wątkami, jeśli cytat występuje tylko raz. Awatar autora obok fragmentu
otwiera wątek w tym miejscu. Przy komentarzach i odpowiedziach widać, jak dawno
powstały. Najedź na czas, żeby zobaczyć dokładną datę i strefę czasową.

**Enter** wysyła komentarz lub odpowiedź. **Shift+Enter** zaczyna nowy wiersz.
W otwartym menu `@` wybierz osobę lub agenta strzałkami.
**Enter** lub **Tab** wstawia nazwę. **Esc** zamyka menu.

Edytor otwiera się ze zwiniętymi komentarzami, chyba że przechodzisz do konkretnego
wątku z linku. Kliknij awatar obok tekstu, żeby otworzyć jego wątek, lub **Komentarze**,
żeby zobaczyć wszystkie. Strzałka wstecz prowadzi do listy lub czatu, z którego
otwarto aplikację.

Komentarze dotyczą konkretnej opublikowanej wersji. Notatki w sekcji
**Tylko dla redaktorów (Editors only)** pozostają w kopii roboczej po
publikacji. Powiadomienia o wzmiankach dostają tylko osoby z dostępem do
dyskusji. Autor wątku z prawem do komentowania lub redaktor może zamknąć
i ponownie otworzyć wątek niezależnie od decyzji w sprawie zmiany.

Zaznacz tekst i w nowym komentarzu wpisz `@`. Wybierz dostępnego agenta,
opisz zmianę i kliknij **Zapytaj agenta (Ask an agent)**. Polecenie i zaznaczony
fragment pojawią się w wątku i trafią do agenta. Jego propozycje przejrzysz
prywatnie. Przy każdej, którą chcesz pokazać innym, wybierz
**Udostępnij sugestię (Share suggestion)**. W edytorze **Użyj (Use it)** od razu
udostępnia propozycję i ją przyjmuje.

Redaktor przyjmuje lub odrzuca każdą sugestię osobno. Przyjęcie zmienia
wyłącznie szkic. Oryginalny tekst musi występować w bieżącym źródle dokładnie
raz. Jeśli tekst się zmienił lub się powtarza, wprowadź poprawkę ręcznie.
Znaczniki HTML zmieniaj w edytorze źródła.

## Oznaczenie udostępnionych stron { #shared-page-attribution }

Publiczne podglądy aplikacji domyślnie pokazują pływające oznaczenie z logo AgenticOS i linkiem do GitHuba. Strony udostępnionych rozmów pokazują takie samo oznaczenie pod rozmową. Właściciel lub administrator może ukryć stopkę dla całej organizacji w **Ustawienia organizacji → Nadzór → AgenticOS na udostępnionych stronach**. Kolejne otwarcie strony odczytuje aktualne ustawienie. Aplikacje chronione hasłem pokazują stopkę dopiero po odblokowaniu. Stopka należy do podglądu; pobierane pliki i osadzona treść aplikacji nie są modyfikowane.

## Wygląd aplikacji { #app-appearance }

Podgląd w czacie, pełny widok i strony otwarte z publicznego linku korzystają
z **jasnego** lub **ciemnego** motywu czytelnika. Przy ustawieniu **Systemowy**
podążają za motywem urządzenia. Na stronie publicznej możesz przyciskiem
zmienić motyw tylko dla otwartej aplikacji. Zachowasz miejsce
w dokumencie, motyw konsoli i zapisane wersje.

Raporty Markdown i wbudowane szablony HTML obsługują oba motywy. Własny HTML
może reagować na `prefers-color-scheme`. Stałe kolory pozostają bez zmian.

Za kontrast nadal odpowiada strona. W dołączonych stylach `--ao-muted` jest
kolorem tła; tekst pomocniczy używa `--ao-muted-fg` lub klasy `.ao-muted`.
Użycie zmiennej tła jako koloru tekstu może uniemożliwić odczyt w obu motywach.

## Publikowanie przez agenta { #publishing-one }

Włącz agentowi capability **Aplikacje (Apps)**. Agent może publikować
strony (`publish_artifact`), szukać ich (`list_artifacts`), czytać je
(`read_artifact`) i sprawdzać podgląd (`preview_artifact`). Może też
poprosić o udostępnienie strony (`share_artifact`) lub wyeksportować PDF
do swojego [workspace'u](sandbox.md) (`export_artifact`). Narzędzia
korzystają z opublikowanych wersji. Agent może opublikować stronę
bezpośrednio, nawet gdy masz otwarty szkic.

Strona pochodzi z jednego z trzech miejsc:

- **Z pliku w workspace'ie agenta**, zakończonego na `.html` albo `.md`. To
  zwykły przypadek dla agenta z capability [Sandbox](reference/capabilities.md#files-shell):
  zapisuje `report.html`, uruchamia to, co go buduje, a potem publikuje plik.
  Bajty są czytane przez własny backend workspace'u runa, więc działa to na
  każdym backendzie sandboksa.
- **Ze strony przekazanej inline** — dla agenta bez workspace'u albo dla krótkiej
  strony.
- **Z edycji strony opublikowanej już** pod tą nazwą — zobacz niżej.

Czat pokazuje kartę opublikowanej strony. Karta prowadzi do wersji, którą
opublikował *ten* run, więc późniejsze czytanie rozmowy nadal pokazuje to, co w
niej opublikowano, a nie to, co strona pokazuje dziś.

### Zmiana części strony { #changing-part-of-a-page }

Zmiana jednego słowa nie powinna kosztować całej strony od nowa. Agent wywołuje
`read_artifact` z nazwą strony, co zwraca bieżącą wersję taką, jaką ją napisano,
a potem `publish_artifact` z tą samą nazwą i `edits`: dokładnymi zamianami,
nakładanymi po kolei. Każda musi pasować dokładnie do jednego miejsca na stronie;
brak dopasowania albo dopasowanie niejednoznaczne wraca do modelu do poprawienia.
Wynikiem jest nowa wersja, jak każda inna.

Edycje niosą wersję, na której je zrobiono. Jeśli w międzyczasie opublikował inny
run, nic nie jest zapisywane, a model dostaje polecenie, żeby przeczytał stronę
jeszcze raz — edytowana kopia starszej strony nigdy nie zastępuje nowszej. Odczyt
podlega tej samej zasadzie co otwarcie strony w konsoli: osoba, w imieniu której
działa run, musi mieć prawo ją otworzyć. Strona dłuższa niż 100 000 znaków wraca
ucięta i to mówi; edycja nadal może wskazać tekst za cięciem.

### Ponowne odnalezienie strony { #finding-a-page-again }

Każda wiadomość to nowy run, a run widzi wcześniejsze tury tylko jako tekst, więc
model nie pamięta nazw, pod którymi publikował. `list_artifacts` wymienia strony
agenta w środowisku runa, od najnowszej, najwyżej 50: każdą z nazwą, tytułem,
bieżącą wersją, formatem, bindingami na żywo, widocznością, informacją, czy
publiczny link jest włączony, datą publikacji, linkiem do konsoli i `may_edit` —
czy publikacja pod tą nazwą z tego runa zaktualizuje stronę, zamiast zostać
odrzucona. Model sprawdza listę, zanim wybierze nową nazwę.

Lista jest czytana jako osoba, dla której działa run, według zasady konsoli: jej
własne strony, strony organizacji i udostępnione jej, albo każda strona dla roli,
która widzi wszystkie strony. W czacie grupowym kanał widzi tylko strony całej
organizacji: nigdy prywatnych ani zespołowych stron mówiącego ani strony
udostępnionej tylko mówiącemu. Powierzchnia, na której nikt nie jest zalogowany,
na przykład publiczny widget, nie wymienia niczego.

## Dane na żywo { #live-data }

Strona może pokazywać rekordy z [Virtual Tables](virtual-tables.md), które są
aktualne, zamiast kopii, z którą ją opublikowano. Agent przekazuje `bindings` do
`publish_artifact`: każdy binding to nazwa i **zapytanie strony** — tabela, pola,
które strona z niej czyta, i opcjonalnie filtry, sortowanie i limit. Strona wywołuje
`agenticos.onData(render)`, a `render(data)` działa z pierwszymi danymi i ponownie
przy każdym odświeżeniu. `agenticos.data` to Promise pierwszych danych.

```js
agenticos.onData((data) => {
  // data.tickets = { status, records, fields, count, truncated, limit }
});
```

Każdy binding przychodzi jako `status` (`ok` albo `unavailable`), `records`
(`{id, <field>: value}`), `fields` (etykieta, typ, opcje i stan każdego pola),
`count`, `truncated` i `limit`. Strona, która nie dostanie odpowiedzi w ciągu
10 sekund, widzi każdy binding jako `unavailable`; listener dodany później pyta
jeszcze raz.

**Każdy, kto otwiera stronę na żywo, czyta te same rekordy**, niezależnie od własnego
dostępu do tabel. Zapytanie jest czytane z dostępem [właściciela](#who-owns-a-page)
strony i dopiero gdy właściciel zgodził się je udostępnić
([zgoda](#consent-the-owner-decides-who-reads-the-data)). Strona jest więc dla danych,
które może zobaczyć każdy, kto może ją otworzyć. Rekordy są czytane, gdy ktoś ogląda
stronę, i nigdy nie są w niej przechowywane.

### Co zamraża binding { #what-a-binding-freezes }

Zapytanie strony nie jest linkiem do zapisanego widoku. Agent podaje `table` albo
[zapisany widok](virtual-tables.md#saved-views) po id lub dokładnej nazwie, a platforma
**kopiuje** filtry i sortowanie widoku do strony przy publikacji. Późniejsza edycja
albo usunięcie widoku niczego na stronie nie zmienia.

| W bindingu | Znaczenie |
|---|---|
| `table` albo `view` | Tabela do czytania albo widok, którego filtry i sortowanie są kopiowane. Nie oba naraz |
| `fields` | Każda nazwa, którą czyta strona, przypisana do kolumny po id albo etykiecie |
| `filters` | `{column, op, value}`, wszystkie muszą być spełnione; dodawane do filtrów widoku |
| `sort` | `{by, direction}`; zastępuje sortowanie widoku |
| `limit` | Najwyżej 1000, co jest też wartością domyślną; zastępuje limit widoku |

`visible_columns` i `group_by` widoku są ignorowane: o kolumnach decyduje `fields`
bindingu. Filtr może wskazywać kolumnę, której strona nie czyta, a właściciel jest
informowany, którą. Zapytanie strony nie ma wyszukiwania pełnotekstowego, więc widoku
z wyszukiwaniem **nie można powiązać**; publikacja jest odrzucana i go nazywa. Tak
samo odrzucany jest widok, którego filtr wskazuje kolumnę, której już nie ma.

Formuły, lookupy, rollupy i etykiety linków są dozwolone. Czytają więcej niż kolumna,
którą nazywa strona, więc zapytanie zapisuje wszystko, do czego sięga: kolumny
wejściowe formuły, link i cel lookupu albo rollupu, każdą powiązaną tabelę oraz
kolumnę, którą każda powiązana tabela etykietuje swoje rekordy. Spec agenta musi
przyznawać odczyt tabeli, a osoba, w imieniu której działa run, musi czytać każdą
tabelę, do której sięga zapytanie, bo nikt nie może powiązać tego, czego nie może
przeczytać.

Wynik publikacji opisuje każde zapytanie słowami — jego tabelę, filtry, kolejność,
limit i każde pole z tym, co czyta (`Status (single_select)`, `Pay band: formula over
Salary, Level`). To tekst, na który zgadza się właściciel, więc agent sprawdza, czy
to jest to, o co mu chodziło. Binding przeniesiony bez zmian mówi `kept`.

Nazwa bindingu składa się z małych liter, cyfr i `_`. Pole można nazwać tak, jak
podpisana jest jego kolumna: słowami z liter dowolnej wielkości, cyfr i `_`,
rozdzielonymi pojedynczą spacją, np. `Status` albo `Created At`. Obie nazwy mają
najwyżej 64 znaki, a `__proto__`, `constructor` i `prototype` są zarezerwowane dla
obu (dla pola także `id`). Strona ma najwyżej 5 bindingów, a binding najwyżej 50 pól.

Wersja 3 [biblioteki stron](#the-library-set) rysuje binding za agenta:
`AO.records("#tickets", data.tickets)` wewnątrz `agenticos.onData` renderuje
rekordy jako tabelę z nagłówkiem z etykiet pól, liczbami i datami wyrównanymi do
prawej, wyborami jako plakietkami i każdą wartością wpisaną jako tekst. Zanim
przyjdą dane, pokazuje wiersz ładowania, a binding `unavailable` albo pusty
i ucięta lista dostają każdy własny komunikat. `AO.onData` w wersji 3 to to samo
wywołanie co `agenticos.onData`. Strona z bindingami, której skrypt nigdy nie prosi
o dane, nadal się publikuje, z
[ostrzeżeniem](#the-page-contract-and-the-publish-warnings).

### Log workflow jako dane na żywo { #a-workflows-log }

Binding może też czytać log [workflow](workflows.md) - wiersze, które zapisały Quick Logi
jego kroków - żeby zbudować dashboard na stronie, która pozostaje aktualna. Nadaj bindingowi
`"kind": "workflow_log"` (binding bez `kind` czyta tabelę, jak każdy opublikowany
dotąd). To drugi rodzaj zapytania strony i obowiązują go te same reguły: jest rozwiązywany
przy publikacji, zamrażany, czytany z dostępem [właściciela](#who-owns-a-page) strony
i dopiero po [zgodzie](#consent-the-owner-decides-who-reads-the-data).

| W bindingu | Znaczenie |
|---|---|
| `workflow` | Id workflow albo jego dokładna nazwa. Musi to być workflow związany w capability Workflows agenta, jak przy [akcji](#actions), a osoba, w imieniu której działa run, musi móc go zobaczyć - tak samo właściciel strony, gdy publikacja zmienia binding |
| `step` | Opcjonalnie: tylko wiersze tego kroku, po id kroku, jego etykiecie albo - dla kroku bez etykiety - nazwie jego rodzaju, np. `Send email`, gdy jest jednoznaczna. Krok musi być w wersji aktywnej albo w wersji roboczej. Krok bez Quick Log jest dozwolony, a wynik publikacji zaznacza, że nie odczyta żadnych wierszy |
| `outcomes` | Opcjonalnie: tylko wiersze z jednym z tych wyników - portem albo `error`. Pasuje którykolwiek, a wiersz z kilkoma portami, zapisany jako `a, b`, liczy się do każdego |
| `run` | Opcjonalnie: id runa albo jego pierwsze 4 lub więcej znaków |
| `include_test` | Także wiersze z uruchomień testowych. Domyślnie wyłączone |
| `lines` | Podaj najnowsze N wierszy, od najnowszego. Do 500 w jednym bindingu; własny endpoint logu stronicuje po 100 |
| `per_day` z `days` i `tz` | Podaj zamiast tego liczbę wierszy na dzień i wynik: `days` to 7, 30 albo 90, licząc dzisiejszy, a `tz` nazwa IANA, według której liczone są dni (domyślnie UTC) |

Podaj `lines` albo `per_day`, nie oba. To filtry i limity `GET /workflows/{id}/logs`
i `GET /workflows/{id}/logs/summary`, obsługiwane tym samym kodem. Workflow i krok są
rozwiązywane do id przy publikacji i zapisywane z filtrami: późniejsza zmiana nazwy workflow
albo kroku niczego na stronie nie zmienia. Nieznane workflow, takie, którego agent nie wiąże albo którego osoba nie może
zobaczyć (komunikat brzmi tak samo, więc odmowa nigdy nie potwierdza, że istnieje), nieznany
krok, filtr, który nie jest spełniony, albo limit ponad 500 odrzuca publikację, a komunikat
mówi, o co chodzi.

Strona dostaje go tym samym wywołaniem `agenticos.onData`. Z `lines` binding przychodzi jako
`status`, `records` (każdy `{id, created_at, step, outcome, status, message, run_id}`),
`count`, `truncated` i `limit`, ucinany limitami rekordów i bajtów strony jak tabela.
Z `per_day` przychodzi jako `status`, `days` (każdy dzień okna, od najstarszego, każdy
`{day, counts: {outcome: n}}`), `total`, `window_days` i `tz`, bez limitu rekordów.

```js
agenticos.onData((data) => {
  const week = data.errors_per_day;
  if (week.status !== "ok") return;
  AO.chart("#errors", {
    type: "bar",
    data: {
      labels: week.days.map((d) => d.day),
      datasets: [{ label: "Errors", data: week.days.map((d) => d.counts.error ?? 0) }],
    },
  });
});
```

opublikowany z `bindings: {"errors_per_day": {"kind": "workflow_log", "workflow": "Order intake", "outcomes": ["error"], "per_day": true, "days": 30, "tz": "Europe/Warsaw"}}`.

Wynik publikacji i zgoda właściciela mówią to słowami: które workflow, jakie filtry i czy
podaje najnowsze N wierszy, czy liczby na dzień z D dni.

Każda zmiana bindingu logu -
workflow, kroku, wyników, runa, wierszy testowych, `lines` albo `per_day`, limitu, dni albo
strefy czasowej - zmienia zapytania strony, więc wymaga ponownej zgody właściciela,
a [przegląd zmiany danych](#consent-the-owner-decides-who-reads-the-data) oznacza ją jako
pokazującą więcej.

Log nie ma kolumn, więc nie może się rozjechać; zamiast tego binding jest
`unavailable`, gdy właściciel nie może już zobaczyć workflow (`creator_lost_access`) albo
kroku już w nim nie ma (`source_changed`, z nazwą `step`). Dwa limity różnią się od limitów
tabeli: strona czytająca log **nie może mieć publicznego linku** - publikacja bindingu logu
jest odrzucana, gdy link jest włączony, linku nie można włączyć ani przypiąć do wersji,
która czyta log, a takiej wersji nie można przywrócić, gdy link jest włączony. Binding logu
nigdy nie jest serwowany na stronie publicznej.

Role, które czytają każdą tabelę, czytają też log strony bez zgody tylko wtedy, gdy
widzą każde workflow, co spełnia każda wbudowana rola czytająca każdą tabelę; rola, która
tego nie spełnia, czeka na zgodę właściciela jak edytor.

### Kto co widzi { #who-sees-what }

To, którą wersję oglądający dostaje i czy jej dane są dla niego czytane, zależy od
tego, kim jest.

| Oglądający | Dostaje | Jego dane |
|---|---|---|
| Właściciel strony | Najnowszą wersję | Zawsze |
| Owner, Admin, Builder i Operator, nawet tylko do podglądu | Najnowszą wersję | Zawsze, dla ról czytających każdą tabelę (`tables:view` w zakresie ALL) |
| Każdy inny, kto może edytować stronę | Najnowszą wersję, żeby agent edytora nadal edytował to, co aktualne | Dopóki obowiązuje zgoda właściciela na tę wersję |
| Wszyscy pozostali, którzy mogą ją otworzyć (**odbiorcy**) | Najnowszą wersję, na którą kiedykolwiek wyrażono zgodę, albo która nie czyta danych | Dopóki obowiązuje zgoda właściciela na nią |

Odbiorcy nigdy nie dostają wersji, na której udostępnienie nikt się nie zgodził. Gdy
zgoda na dane już nie obowiązuje — edytor ją wycofał albo zmienił się właściciel —
odbiorcy nadal dostają **całą stronę**, a każdy binding przychodzi jako `unavailable`
z powodem `awaiting_consent`; strona mówi „The data appears once the page's owner
confirms it." Gdy żadna wersja w ogóle nie ma zgody ani nie jest wolna od
danych, odbiorcy widzą „This page isn't available yet" i nic więcej.

Binding jest też `unavailable`, gdy to, co czyta, zmieniło się od opublikowania
strony. Powód widzi tylko ten, kto może edytować stronę; czytelnik widzi, ile źródeł
jest niedostępnych.

| Powód | Co się stało |
|---|---|
| `creator_gone` | Właściciel strony nie jest już aktywnym członkiem |
| `creator_lost_access` | Właściciel nie może już czytać tabeli, do której sięga zapytanie, ani zobaczyć workflow, którego log czyta |
| `source_changed` | Kroku bindingu logu nie ma już w workflow (podawany jest `step`), albo znaczenie kolumny się zmieniło (jej typ, formuła, cel linku albo lookupu, agregat, zarchiwizowana albo przywrócona opcja), albo zarchiwizowano kolumnę lub tabelę, albo powiązana tabela etykietuje teraz swoje rekordy inną kolumną. Podawana jest bieżąca etykieta kolumny |
| `awaiting_consent` | Właściciel nie potwierdził udostępnienia danych tej wersji albo zostało wycofane |
| `public_link` | Binding logu workflow został zażądany na stronie publicznej, która nigdy go nie serwuje |

Jeden binding, który staje się `unavailable`, nie psuje pozostałych. Strona nigdy nie
jest blokowana przez zmianę tabeli: nic nie powstrzymuje zmiany kolumny, a binding
przestaje serwować, dopóki agent nie opublikuje strony ponownie, co rozwiązuje
zapytanie względem tabeli takiej, jaka jest teraz. Zmiana nazwy kolumny nie zmienia
bindingu; strona czyta ją dalej pod nazwą, którą nadał agent. Dodanie opcji do
pola wyboru albo zmiana etykiety jednej z nich też nie.

### Zgoda: właściciel decyduje, kto czyta dane { #consent-the-owner-decides-who-reads-the-data }

Dane strony są czytane z dostępem jej właściciela, więc to właściciel decyduje, kto
jeszcze je czyta, per wersja. Ta decyzja to **zgoda**: właściciel przegląda słowami
zapytania strony — tabelę, filtry, kolejność, limit i pola każdego zapytania, każdą
powiązaną tabelę, do której sięgają, i to, kto będzie je czytał — i potwierdza.

Przegląd nazywa, kto zobaczy stronę: role, które widzą każdą stronę (Owner, Admin,
Builder i Operator), widoczność strony, osoby, którym jest udostępniona, i grupy,
razem z przyszłymi członkami. Właściciel może
potwierdzić tylko to, co sam przeczytał.

Dane wersji są w jednym z tych stanów:

| Stan | Znaczenie |
|---|---|
| `not_needed` | Wersja nie ma bindingów |
| `pending` | Nikt jej nie potwierdził. Odbiorcy zachowują wersję, którą mieli |
| `consented` | Właściciel ją potwierdził albo wyrażono na nią zgodę automatycznie |
| `declined` | Prośbę o jej potwierdzenie odrzucono |
| `withdrawn` | Zgoda, która już nie obowiązuje: edytor ją cofnął albo jej właściciel nie jest już właścicielem strony |

Nowa wersja dostaje zgodę **automatycznie**, gdy jej zapytania strony — i wszystko,
do czego sięgają — są tymi, na które właściciel już się zgodził. W przeciwnym razie
jest `pending`: dotyczy to także pierwszej wersji z bindingami, chyba że właściciel
ma włączoną [auto-zgodę](#auto-consent).

Potwierdza właściciel, i tylko on jako on sam, w podglądzie. Gdy najnowsza wersja
czeka, pasek pod tytułem strony mówi o tym, z przyciskiem **Potwierdź dane** (Confirm data): otwiera
to, co wersja udostępnia i komu, a potwierdzenie niesie odcisk dokładnie tego, co
pokazano. Jeśli strona została w międzyczasie opublikowana ponownie albo jej zapytania
się zmieniły, potwierdzenie jest odrzucane i właściciel patrzy jeszcze raz.
Potwierdzenie sprawdza też, czy właściciel nadal może czytać każdą tabelę, do której
sięga zapytanie.

Owner albo Admin może potwierdzić za właściciela. Jest to audytowane jako zgoda
wyrażona przez niego za właściciela, a dane nadal stoją na dostępie właściciela.
Nie może tego zrobić nikt z grantem `edit`: grant na edycję strony nie daje władzy
nad tym, czyje dane ona czyta.

**Wycofanie** cofa zgodę. Każdy, kto może edytować stronę, jako on sam, używa
**Przestań udostępniać dane** (Stop sharing data) w menu podglądu. Każda dotychczasowa zgoda staje się nieważna,
nie tylko ostatnia, a auto-zgoda się wyłącza. Każdy grant `edit_data` na stronie
spada też do `edit`, więc następna republikacja edytora danych czeka na właściciela
zamiast cofać wycofanie. Odbiorcy zachowują stronę i tracą jej dane, dopóki
właściciel nie potwierdzi ponownie. Wycofanie tylko zawęża, kto czyta, dlatego może
je wykonać każdy edytor.

Gdy właściciel opuszcza organizację, jego zgody wygasają wraz z jego członkostwem.
Właściciel usunięty i zaproszony ponownie zaczyna od zera. Właściciel dezaktywowany
i reaktywowany przywraca swoje zgody: reaktywacja jest aktem dotyczącym całego
konta, w każdej organizacji, do której konto należy.

Własność strony nie daje niczego, gdy członkostwo się kończy. Run działający
w imieniu właściciela, który odszedł lub został dezaktywowany, nie wyświetla już jego
stron na liście, nie otwiera ich ani nie zmienia, a on przestaje otrzymywać
powiadomienia o stronie.

#### Ponowna publikacja { #republishing }

Gdy edytor inny niż właściciel publikuje wersję, która czyta inne dane, wersja jest
`pending`, a platforma składa **prośbę o wersję** do właściciela — zobacz
[Prośby o udostępnienie](#share-requests). Dopóki właściciel nie zdecyduje, odbiorcy
nadal widzą wcześniejszą wersję. Wynik publikacji mówi „The audience still sees v2
until Alex confirms this version's data in the console." (z imieniem właściciela albo
„the page's owner").

Run bez osoby może ponownie opublikować stronę z bindingami tylko bez zmian — te same
bajty i te same zapytania, co nie wymaga osoby ani zgody. Nie może podmienić kodu,
który otrzymuje rekordy właściciela. Publikacja edytora jest odrzucana, gdy właściciel
strony nie może czytać tabeli, do której sięga zapytanie.

#### Auto-zgoda { #auto-consent }

Właściciel może włączyć dla strony **Udostępniaj nowe wersje automatycznie** (Share new versions automatically). Domyślnie
jest wyłączone i tylko właściciel, jako on sam, może to włączyć, nigdy agent. Najpierw
pyta: „Any data change your runs make to this page, including new tables and
columns, reaches everyone who can open it without asking you. This includes API runs." Wpis
audytu zapisuje potwierdzony tekst.

Obejmuje tylko własne republikacje właściciela. Republikacja edytora nadal czeka.
Auto-zgody są zapisywane jako automatyczne, a gdy któraś sięga dalej niż wersja
serwowana przed nią, pasek właściciela ją wymienia: „v4 was shared automatically
and shows more data: +Deals, +Salary". Właściciel albo Owner lub Admin może ją wyłączyć,
a wyłącza ją także wycofanie albo przekazanie strony komuś innemu.

Nigdy nie obejmuje runu, który zaczął się, gdy administrator podszywał się pod
właściciela, choćby publikował bardzo późno: run w tle, krok workflow albo run
wznowiony po zatwierdzeniu niesie to ze sobą, i to samo dotyczy grantu edytora
danych (niżej). Ponowna publikacja zapytań, które właściciel już potwierdził, nadal
jest objęta zgodą.

#### Edytorzy danych { #data-editors }

Menu udostępniania zawiera Podgląd, Komentowanie i Edycję. Dotychczasowe granty
`edit_data` nadal pozwalają osobie lub grupie zmienić zapytania przy ponownej
publikacji. Edycja nie daje tej dodatkowej zgody.

Republikacja osoby z `edit_data` dostaje zgodę automatycznie, zapisaną jako
dokonaną przez jej grant. Nadal musi czytać każdą tabelę, do której sięga zapytanie,
i właściciel też musi. Zakres roli Owner albo Admin nigdy go nie implikuje. Każdy, kto
może edytować stronę, go obniża albo usuwa, a zmiana właściciela obniża każdy grant
`edit_data` do `edit`.

### Kto jest właścicielem strony { #who-owns-a-page }

Pierwszym właścicielem jest twórca szkicu lub osoba, w imieniu której
pierwszy run opublikował stronę. Zapytania o dane na żywo korzystają
z uprawnień właściciela. To on wyraża zgodę na udostępnienie wyników.
Właściciel nie zmienia się automatycznie. Po usunięciu jego konta strona
pozostaje bez właściciela.

Właściciel przekazuje ją innemu aktywnemu członkowi organizacji przez **Zmień właściciela** (Change owner)
w menu podglądu, a Owner albo Admin może przypisać dowolną stronę, także taką, której
właściciela już nie ma. Każdy robi to jako on sam, nie przez impersonację. Grant
na edycję strony tego nie dopuszcza. Nie ma do tego narzędzia agenta.

Zmiana jest natychmiastowa, bez kroku akceptacji. Dane strony przestają docierać do
odbiorców, dopóki nowy właściciel ich nie potwierdzi, każda dotychczasowa zgoda jest
nieważna na stałe (więc oddanie strony nie przywraca starej), auto-zgoda się
wyłącza, każda oczekująca prośba jest unieważniana, każdy grant `edit_data` spada
do `edit`, a dawny i nowy właściciel dostają powiadomienie, poza tym, kto dokonał
zmiany. Jest audytowana jako `artifact.owner_changed`.

Nadanie stronie bez właściciela widoczności `private` jest uznawane za jej przejęcie
i jest dostępne tylko dla Ownera albo Admina. Przechodzi przez te same reguły.

### Prośby o udostępnienie { #share-requests }

Poszerzenie tego, kto może otworzyć stronę czytającą dane — szersza widoczność albo
nowy grant lub wyższy poziom — to decyzja właściciela albo Ownera lub Admina w jego
imieniu. Zawężanie jest otwarte dla każdego edytora. Strona, która nie czyta danych,
zachowuje zwykłe reguły udostępniania.

Każdy inny, kto może edytować stronę i próbuje ją poszerzyć, nie dostaje odmowy.
Platforma składa prośbę. Są trzy rodzaje:

| Rodzaj | Składa | Prosi o |
|---|---|---|
| `audience` | Edytor, w oknie Share albo przez `share_artifact` swojego agenta | Poszerzenie tego, kto otwiera stronę |
| `access` | Członek organizacji strony, który otwiera jej link bez dostępu | Możliwość otwarcia strony, z opcjonalną notatką |
| `version` | Publikacja innego edytora, którego wersja czyta inne dane | Potwierdzenie tej wersji |

Członek może mieć jedną oczekującą prośbę `audience` i jedną `access` na stronę,
a strona ma jedną oczekującą prośbę `version`; nowsza zastępuje starszą. Prośby
są domyślnie ograniczone do dziesięciu na godzinę na osobę
na organizację
([`RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR`](configuration.md)). Prośba `version`
wlicza się też do limitu publikującego: po jego przekroczeniu ponowna publikacja nadal
zastępuje oczekującą prośbę, ale właściciel nie dostaje kolejnego powiadomienia.

Decyduje właściciel strony. Gdy nie ma już właściciela, Ownerzy i Admini
mogą odrzucać; żeby zatwierdzić, najpierw przekazują stronę członkowi (**Change
owner**), który potwierdza dane. Prośba staje się nieważna bez decyzji, gdy zapytania
strony się zmienią, zmieni się właściciel albo strona zostanie zarchiwizowana.

Właściciel dostaje powiadomienie w konsoli i e-mailem, zgodnie z ustawieniem w
**Settings → Notifications** („Page requests"). Powiadomienie nazywa stronę
i proszącego, nigdy jej danych.

Odpowiada się na nie w sekcji **Prośby** (Requests) okna Share, a przycisk **Prośby** na
pasku podglądu pokazuje, ile czeka. Zatwierdzenie prośby `audience` albo `access`
stosuje widoczność i granty, o które prosiła, każde tylko tam, gdzie nadal poszerza.
**Nigdy nie wyraża zgody na dane**: gdy wersja serwowana odbiorcom nie ma obowiązującej
zgody, zatwierdzenie jest odrzucane z „Confirm the page's data before sharing it",
a właściciel najpierw potwierdza dane, potem zatwierdza. Odrzucenie niczego nie
udostępnia.

Prośby `audience` albo `access` złożonej w ramach członkostwa, które już się skończyło (członka
usunięto i zaproszono ponownie), nie można zatwierdzić; należy ją odrzucić.

Lista próśb (`GET /api/v1/artifacts/{id}/share-requests`) zawsze zawiera wszystkie
oczekujące prośby. Z `include_decided=true` dodaje rozpatrzone i nieważne, które są
przechowywane, od najnowszych i stronami z parametrami `skip` i `limit` (domyślnie 50,
najwyżej 100); `total` liczy wszystkie, a okno Share informuje, gdy pokazuje tylko
najnowsze rozpatrzone.

Proszący nie jest informowany o decyzji: odpowiedzią jest to, że strona się otwiera
albo nie. Strona, która nie czyta danych, przyjmuje zwykłą prośbę `access`, którą
może zatwierdzić każdy jej edytor.

#### Prośba o dostęp { #requesting-access }

Członek organizacji, który otwiera link strony, której nie może otworzyć, widzi „You
don't have access to this page", pole notatki i **Poproś o dostęp** (Request access). Nic więcej nie
jest ujawniane: ani tytuł, ani właściciel, ani agent. Niezalogowany odwiedzający albo
ktoś z innej organizacji dostaje zwykłe „nie znaleziono".

#### Przegląd zmienionej wersji { #reviewing-a-changed-version }

Prośba `version` otwiera właścicielowi stronę na oczekującej wersji, z jej prawdziwymi
danymi. Pasek mówi, kto zmienił dane, które pokazuje wersja, z przyciskiem **Sprawdź zmianę danych** (Review data
change). Panel porównuje zapytania strony wersji z tym, które odbiorcy widzą teraz,
binding po bindingu i słowami: dodane, usunięte albo zmienione pola, filtry, kolejność,
limit i powiązane tabele, każde oznaczone **Shows more**, **Shows less** albo bez
zmiany, nowe bindingi z pełnym ujawnieniem, a niezmienione zwinięte.

Przełącznik **Co widzą inni** (What others see) pokazuje stronę taką, jaką mają odbiorcy. Panel
nazywa, kto opublikował wersję i kiedy, i linkuje do rozmowy, gdy właściciel może ją
otworzyć. **Zatwierdź** (Approve) potwierdza wersję. **Odrzuć** (Decline) zostawia odbiorców przy wcześniejszej
wersji i oznacza wersję jako `declined` w jej historii; kolejna republikacja pyta
ponownie. Na liście Requests prośba o wersję oferuje **Sprawdź zmianę danych**, nie
Approve: potwierdza się ją z przeglądu.

### Udostępnianie strony przez agenta { #sharing-a-page-from-an-agent }

`share_artifact(name, visibility?, people?)` pozwala agentowi poprosić o udostępnienie
strony: `visibility` to `team` albo `org`, `people` to członkowie po pełnym imieniu
i nazwisku albo e-mailu oraz grupy po nazwie, każdy z prośbą o poziom podglądu.
**Nigdy niczego nie udostępnia.** Składa prośbę `audience` dla osoby, w imieniu której
działa run — także gdy to run samego właściciela — i odpowiada „Waiting for Alex to
approve in the page's Share dialog". Zatwierdzeniem jest człowiek w konsoli,
zalogowany jako on sam, nigdy wywołanie narzędzia.

Nazwa, która nie pasuje do nikogo albo do kilku osób, jest zgłaszana z powrotem,
nigdy zgadywana. Nie prosi o nic publicznego: publiczny link ustawia się tylko w
konsoli. Run bez osoby, taki jak odwiedzający widget, nie może prosić.

### Co widzi oglądający { #what-the-viewer-sees }

Strona z bindingami pokazuje plakietkę **Live** na swojej karcie, w widgecie
artefaktów na dashboardzie i w podglądzie. W podglądzie jej kropka pulsuje, gdy
dane napływają, i robi się bursztynowa, gdy część źródeł jest dla tego
oglądającego niedostępna. Oglądający, który nie może odczytać żadnego z nich, nie
widzi plakietki; nie ma jej też na starszej wersji.

Podgląd ma przycisk **Odśwież** (Refresh), który czyta dane ponownie i aktualizuje w miejscu
stronę korzystającą z `agenticos.onData`; w podpowiedzi przycisku widać, kiedy dane
odczytano ostatnio. Obok jest menu automatycznego odświeżania: wyłączone, co minutę,
co 5 albo 15 minut albo co godzinę. Każdy oglądający wybiera własne ustawienie, a wybór jest
zapamiętywany per strona w tej przeglądarce.

Automatyczne odświeżanie nic nie robi, gdy karta jest ukryta, i czyta raz, gdy karta
wraca, jeśli jakiś takt został pominięty. Zatrzymuje się, gdy dostęp do danych
zostaje odmówiony (strona nie istnieje już dla tego oglądającego) i gdy żadnego
źródła na stronie nie da się odczytać — dopóki oglądający nie kliknie Refresh i
odczyt się nie powiedzie. Błąd, który nic nie mówi o stronie, na przykład błąd
serwera, nie przerywa odpytywania. Odpowiedź „zajęty” (429) jest ponawiana dwa
razy, co sekundę, zanim oglądający zobaczy komunikat „Busy, try again in a
moment.”

Wiersz pod paskiem pojawia się tylko wtedy, gdy coś wymaga uwagi: wersja czekająca
na potwierdzenie, prośba do przejrzenia albo źródła, których nie da się odczytać.
Strona, do której dostępu odmówiono, mówi „This page's live data is not available to
you.” Czytelnik, którego źródeł nie da się odczytać, widzi, ilu („2 of 3 sources
unavailable to you”). Edytor widzi też dla każdego źródła powód, z linkiem **Otwórz tabelę** (Open the
table) do związanej tabeli.

Gdy agent opublikuje nową wersję, a ktoś ma otwartą bieżącą, najbliższy odczyt
(odświeżenie, ręczne albo automatyczne) przenosi podgląd na wersję, którą teraz
dostaje: strona ładuje się ponownie, z własnymi danymi. Oglądający, który wybrał
wersję z menu wersji, zostaje przy niej.

Na starszej wersji dane na żywo nie są czytane. Podgląd mówi „Live data only on the
current version.” z przyciskiem **Otwórz bieżącą** (Open current), a edytorowi pokazuje też
**Restore** dla tej wersji. Przywrócenie rozwiązuje zapytania strony tej wersji
względem tabel takich, jakie są teraz, więc jest nowym zapytaniem, gdy tabela poszła
dalej, i czeka na zgodę jak każda inna republikacja.

### Jak dane docierają do strony { #how-the-data-reaches-the-page }

Gdy konsola otwiera stronę, prosi o podpisany adres, który niesie, kim jest
oglądający. Trasa treści czyta każdy binding **raz, przy ładowaniu**, i wpisuje wynik
do platformowego skryptu strony, więc pierwsze wywołanie `onData` ma już swoje dane
i nie następuje żadna dodatkowa wymiana. [Publiczny link albo embed](#live-data-on-a-public-link)
jest zapisywany tak samo, ale pod ostrzejszymi bramkami. Nic nie jest wstrzykiwane
dla miniatury, karty ani wersji z historii.

Odświeżenie i automatyczne odświeżanie nadal używają trasy danych i `postMessage` z
konsoli, która teraz odpowiada tymi samymi wierszami zapytania strony każdemu, komu
serwowana jest ta wersja. Trasa nigdy nie jest cache'owana, adres jest krótkożyjący, a
treść rekordu nie trafia do logów. Binding, którego nie da się odczytać w czasie albo
który zawodzi w bazie, jest wstrzykiwany jako `unavailable`, a strona nadal się
renderuje.

### Limity { #limits }

Każda odpowiedź jest ograniczona, więc jedna strona nie położy wdrożenia:

| Limit | Wartość |
|---|---|
| Bindingi na stronę | 5 |
| Rekordy na binding | 1000 |
| Dane po ukształtowaniu na stronę | 4 MiB, podzielone sprawiedliwie między bindingi |
| Jedno zapytanie | najwyżej 2 s |
| Jedna strona | termin 5 s |
| Ładowania danych | 30 na minutę na oglądającego, jedno w toku na oglądającego i limit na proces |
| Odczyty samych powodów (`rows=false`, pasek edytora) | Te same limity, liczone osobno od ładowań danych |
| Prośby o udostępnienie | 10 na godzinę na osobę na organizację (audience, access i version) |

Ucięty binding mówi `truncated: true`, z `limit` ustawionym na `records` albo
`bytes` i `count` równym liczbie podanych rekordów. `bytes` obejmuje też odczyt,
którego zmierzony koszt wyczerpał się, zanim ukształtowane dane wypełniły przypadającą
na binding część strony.

Termin jest sprawdzany przed każdym zapytaniem, bez anulowania żadnego: każde zapytanie
trwa najwyżej krócej z 2 s i czasu pozostałego z 5 s, a po wyczerpaniu 5 s żadne nowe
zapytanie nie startuje, więc strona odpowiada w około 5 s, a czas rzeczywisty może
dojść do około 7 s. Wstrzyknięte ładowania wliczają się do 30 na minutę, tak jak
odświeżenia. Po przekroczeniu limitu zapytań trasa danych odpowiada 429, konsola
ponawia odpowiedź „zajęty” dwa razy, a strona serwowana z danymi dostaje bindingi
`busy`. Gdy Redis nie działa, dolny próg limitu zapytań i limit żądań w toku liczą się
per worker API, a limit na proces nadal ogranicza każdy worker.

### Kto może opublikować stronę z bindingami { #who-may-publish-a-bound-page }

Strona wiąże się z tabelą tylko wtedy, gdy spec publikującego agenta przyznaje
odczyt tej tabeli, a osoba, w imieniu której działa run, czyta każdą tabelę, do której
sięga zapytanie, co jest sprawdzane przy publikacji strony albo przywróceniu wersji.
Późniejsze odebranie któregokolwiek z tych uprawnień nie zatrzymuje stron już
opublikowanych; dostęp właściciela jest sprawdzany od nowa przy każdym załadowaniu.

Przy publikacji szkicu konsola ponownie sprawdza istniejące zapytania i akcje.
Gdy agent zmienia stronę z danymi na żywo, run musi działać w imieniu członka
organizacji. Może to być osoba zalogowana w czacie lub przez HTTP API,
powiązany nadawca z kanału albo twórca harmonogramu. Ponowna publikacja
bez zmian nie wymaga udziału człowieka.

Nie spełnia tego warunku osoba korzystająca z widgetu, embeda lub hostowanej
strony, niepowiązany nadawca z kanału ani zdarzenie wyzwalające agenta
(GitHub, e-mail lub przekaźnik webhooków). Dotyczy to również całego
łańcucha uruchomień workflow zainicjowanego przez publiczne wejście.

## Kopiowanie aplikacji { #copy-an-app }

W eksporcie projektu wybierz aplikację i sprawdź zależności. Kopia zawiera aktualne
źródło HTML lub Markdown wraz z osadzonymi zasobami. ZIP zapisuje kod w osobnym pliku.
Przed przekazaniem archiwum sprawdź, czy kod zawiera prywatne informacje. Potrzebujesz
uprawnień do edycji aplikacji źródłowej i agenta publikującego w miejscu docelowym.

Nowa aplikacja jest prywatna. Linki publiczne, uprawnienia, rekordy i zgody zostają
w miejscu źródłowym. Jeśli aplikacja zawiera akcje, zapytania lub formularz, kopia
otwiera się jako strona statyczna. Przypisz formularz do workflow z takim samym ID
kroku wyzwalacza Form. Pominięcie tego workflow usuwa powiązanie formularza z kopii.
Aby użyć powiązań, opublikuj przypisanego agenta i workflowy, sprawdź
powiązania w **Historii** i przywróć wersję 1. Przywracanie ponownie sprawdza dostęp.
Zapytania mogą wymagać nowej zgody.

Zapytania do tabel wymagają zgodnych nazw i typów kolumn. Przy zmianie tabeli sprawdź
też nazwy opcji. Aplikację bez agenta publikującego lub z zapytaniem o konkretne
historyczne uruchomienie możesz tylko powiązać z istniejącą aplikacją. Zapytania
wymagające dodatkowej tabeli trzeba skonfigurować ręcznie. Identyfikatory wpisane
bezpośrednio w kodzie strony pozostają bez zmian.

Pominięcie zależności pomija też akcje i zapytania, które jej używają.
Aplikację z zapytaniem do archiwalnej kolumny lub opcji można tylko powiązać.
Filtr kroku workflow zachowuje identyfikator kroku.

## Akcje { #actions }

Strona może uruchomić [workflow](workflows.md) albo poprosić o coś istniejącego agenta
([agent jako akcja](#agent-actions)), ale tylko gdy człowiek się zgodzi. Strona
nie działa sama: prosi, konsola pokazuje osobie, co by się stało, a run należy do niej.
Tak strona staje się małą aplikacją - formularzem, który składa wniosek, przyciskiem,
który zatwierdza fakturę - bez żadnej własnej władzy.

### Deklarowanie akcji { #declaring-actions }

Agent deklaruje workflowy, które strona może uruchomić, przy publikacji, argumentem
`actions` w `publish_artifact`: do pięciu wpisów, każdy to workflow (jego id albo
dokładna nazwa) i **label**, czyli słowo, którym strona go nazywa.

```json
{"actions": [{"workflow": "Approve invoice", "label": "Approve"}]}
```

Wpis może zamiast tego wskazać agenta, kluczem `agent`; zobacz
[agent jako akcja](#agent-actions).

Workflow może być akcją tylko wtedy, gdy spełnione jest wszystko naraz:

- agent publikujący ma go w [capability Workflowy](reference/capabilities.md#workflows),
  więc to, co strona może uruchomić, jest częścią tego, co sprawdził autor agenta;
- jest aktywny (opublikowany, niezarchiwizowany) i startuje od triggera **Ręcznie** (Manual) albo
  **API**;
- osoba stojąca za runem może go zobaczyć i uruchomić. Odpowiedź dla workflowu, którego
  nie może, brzmi tak, jakby nie był powiązany, więc odmowa nigdy nie wymienia workflowu,
  którego osoba nie widzi.

Label to zwykły tekst do 60 znaków, z usuniętymi znakami sterującymi i niewidocznymi;
pusty zamienia się w nazwę workflowu. Pominięcie `actions` zachowuje akcje obecnej
wersji, a `[]` je usuwa. Wynik publikacji wymienia każdą zadeklarowaną akcję słowami albo
podaje `kept`. Strona Markdown nie może mieć akcji. Run bez nikogo za sobą nie może
dodawać ani zmieniać akcji i może tylko opublikować bez zmian stronę, która już jakieś
ma. Przywrócenie starszej wersji sprawdza jej akcje ponownie względem agenta takiego,
jaki jest teraz, i jest odrzucane, jeśli któraś już nie obowiązuje.

Akcje są zapisane z wersją, więc nowa wersja zastępuje całą listę, a starsza zachowuje
swoją. Odpięcie workflowu od agenta później nie edytuje opublikowanej wersji; stan
samego workflowu i dostęp każdego oglądającego są sprawdzane przy każdym otwarciu strony
i jeszcze raz, gdy startuje run.

### Dostęp gości { #visitor-access }

Linki publiczne i strony osadzone domyślnie pozwalają tylko na podgląd. Przy linku bez
hasła właściciel aplikacji może w sekcji **Dostęp gości** wybrać jeden zadeklarowany
workflow, który może edytować i uruchamiać. Przed włączeniem sprawdź połączenia, koszty
i odpowiedź końcową. Każdy z linkiem może uruchomić ten workflow z uprawnieniami
właściciela i zobaczyć tekst oraz dane strukturalne odpowiedzi. Gość nie dostaje konta
w konsoli ani dostępu do logów.

Ustaw limit 1–30 uruchomień na minutę dla aplikacji i czas przechowywania 1–168 godzin
od zakończenia. Domyślnie przesyłanie plików i pobieranie wyników są wyłączone. Podaj
dozwolone rozszerzenia i limity na uruchomienie (maksymalnie 10 plików i 25 MB łącznie).

Użyj `agenticos.chooseFiles`, `run`, `onRun` i `openFile` jak w aplikacji członka organizacji.
Podgląd obsługuje tekst i popularne obrazy rastrowe. HTML widać jako kod źródłowy.
Gość otrzymuje tylko pliki zwrócone przez to uruchomienie. Pobierz je przed zamknięciem
lub przeładowaniem karty, które usuwa prywatny klucz dostępu. Najbliższe czyszczenie
po upływie ustawionego czasu usuwa uruchomienia i pliki.

Zmiana ustawień linku, jego wymiana lub wyłączenie uruchamiania unieważnia klucze.
Inna wersja aplikacji lub workflowu wymaga ponownego sprawdzenia. Cofnięcie dostępu
nie anuluje rozpoczętej pracy.

### Kto widzi które akcje { #who-sees-which-actions }

Gdy konsola otwiera stronę, wymienia akcje, które **podana wersja** deklaruje i które ten
oglądający może teraz uruchomić: każdą z prawdziwą nazwą workflowu, labelem strony
i polami, o które prosi jego trigger. Akcja, której oglądający uruchomić nie może, jest
pominięta. Menu **Workflow** na pasku zawiera linki do runów dostępnych workflowów;
strona, która uruchamia też agentów, nazywa je **Uruchom** i linkuje stronę każdego agenta.

Strona nie dostaje akcji, a jej wywołanie `run` jest od razu odrzucane, gdy jest
pokazywana:

- w publicznym linku lub embedzie bez [dostępu gości](#visitor-access), w podglądzie albo miniaturze karty;
- jako starsza wersja z historii albo wersja, która nie jest tą podaną temu
  oglądającemu (grono odbiorców wciąż czeka na zgodę dla nowszej);
- członkowi, który nie może uruchomić żadnego z jej workflowów, albo sesji
  impersonowanej.

Route startu odrzuca to samo, więc strona, która ominęła konsolę, nic by nie zyskała.
Strona pod publicznym linkiem albo w embedzie może jednak wysłać wartości do jedynego
[formularza](#public-form), który deklaruje.

### Uruchomienie ze strony { #running-one-from-the-page }

Na stronie `agenticos.run(action, input)` - `AO.run` w [zestawie strony](#the-library-set) -
prosi konsolę o uruchomienie akcji. `action` to id workflowu, label strony albo nazwa
workflowu. Konsola dopasowuje najpierw dokładne id, potem label, potem nazwę, bez
rozróżniania wielkości liter. Poziom, który pasuje do dwóch akcji, nie dopasowuje
niczego i nie przechodzi do następnego. `input` to obiekt z dokładnie tymi wartościami,
które deklaruje trigger workflowu. Wywołanie zwraca Promise zakończonego runa, a `onRun`
(`AO.onRun`) słyszy każdą zmianę po drodze:

```js
AO.run("Approve", { invoice: "INV-204" }).then(
  (run) => show(run.status, run.output_text),
  (error) => show("not run", error.message),
);
```

Konsola niczego nie uruchamia, dopóki osoba się nie zgodzi. Każdy run, ile by ich nie
było wcześniej, otwiera okno potwierdzenia:

- jego tytułem jest **własna nazwa workflowu**, a label strony pojawia się tylko jako
  cytat;
- pokazuje każdą wartość, którą wysyła strona, w całości i jako tekst, ze znakami, które
  niczego nie rysują albo zmieniają kolejność tekstu, wypisanymi wprost (`\u{202E}`);
- **Run** jest wyłączony przez pół sekundy i nigdy nie dostaje fokusu, więc kliknięcie
  już w drodze nie zgadza się na nic; fokus ma Cancel;
- otwarte jest jedno pytanie naraz, wspólnie dla okien runów i linków, a żądanie, które
  przychodzi w tym czasie, jest odrzucane jako `busy`;
- po **trzech odmowach** przy jednym otwarciu strony (przeładowanie ramki zachowuje
  licznik) konsola przestaje pytać i odrzuca kolejne żądania, dopóki strona nie zostanie
  otwarta ponownie.

Żądanie jest odrzucane bez okna, gdy jest za wcześnie (ramka się jeszcze nie załadowała),
wskazuje akcję, której strona nie deklaruje, nie pasuje do pól workflowu albo przychodzi
z czegokolwiek innego niż własna ramka strony, z nonce wydanym przez konsolę dla tego
załadowania. Wiadomość z innej ramki albo nieaktualnej strony jest odrzucana bez
odpowiedzi.

Promise jest odrzucany z `Error`, którego `message` to krótki kod, więc strona sama
formułuje swój komunikat:

| Kod | Kiedy |
|---|---|
| `cancelled` | Osoba odmówiła |
| `busy` | Otwarte było inne pytanie |
| `too_many_cancels` | Trzy odmowy; strona nie jest pytana ponownie, dopóki nie zostanie otwarta na nowo |
| `not_ready` | Strona zapytała, zanim jej ramka się załadowała |
| `unknown_action` | Żadna zadeklarowana akcja, którą oglądający może uruchomić, nie pasuje |
| `invalid_input` | Wartości brakuje, jest nieznana albo ma zły typ; `error.problems` wymienia `{field, kind}` tylko wtedy, gdy problem znalazła konsola, a nie ma go, gdy serwer odpowiedział 422 |
| `rate_limited` | Za dużo runów od tej osoby albo kwota przyjęć wywołującego lub organizacji |
| `not_found`, `unavailable` | Akcji już nie ma, nie da się jej już startować ręcznie albo jest zarchiwizowana, albo strona w ogóle nie może tu uruchamiać akcji (link lub embed tylko do odczytu, podgląd, historia, oglądający bez żadnej akcji do uruchomienia) |
| `failed` | Runa nie dało się uruchomić albo śledzić |
| `page_changed` | Strona została zastąpiona, gdy pytanie było otwarte |
| `no_task` | Dane wejściowe wskazują plik, a nie jest otwarte żadne [zadanie](#app-tasks), które osoba może kontynuować |

### Czym jest run { #what-the-run-is }

Run należy do **oglądającego**: startuje z jego uprawnieniami i liczy się do jego
budżetu, jakby uruchomił workflow z konsoli. Jego triggerem jest **App** (`app`), a run
zapisuje stronę i wersję, na którą osoba patrzyła. Strona niczego nie nadaje; run jest
odrzucany, gdy osoba nie mogłaby go uruchomić sama. Run, który czeka na zatwierdzenie
albo aż ktoś na niego spojrzy, zostaje w [historii runów](workflows.md#running-a-workflow)
workflowu, a oglądający pokazuje wiersz z **Otwórz run** (Open run).

Strona nigdy nie dostaje całego runa. Czyta projekcję: status, tekst odpowiedzi,
odpowiedź strukturalną z usuniętymi referencjami do plików, pierwszy wiersz błędu
(najwyżej 200 znaków) oraz, gdy run na kogoś czeka, ścieżkę do niego w konsoli. Run w
[zadaniu](#app-tasks) niesie też swoje `task_id`, dostarczone pliki z nazwą i id, nigdy
ich bajty ani miejsce, gdzie leżą, oraz `delivering`, dopóki są jeszcze zapisywane. Może go
czytać tylko osoba, która go uruchomiła, i tylko przez stronę, która go uruchomiła.

Konsola czyta run ze wzrastającym opóźnieniem i wysyła każdą zmianę do strony. Run
czekający na kogoś jest czytany przez dziesięć minut, gdy karta jest widoczna. Potem
promise strony kończy się ostatnim stanem, `paused: true` i bez `finished`, a strona
niczego więcej nie słyszy; wiersz w oglądającym jest drogą do runa. Strona przeładowana
albo zamknięta nie dostaje żadnej informacji.

### Agent jako akcja { #agent-actions }

Akcja może wskazać istniejącego agenta zamiast workflowu, więc strona przekazuje prośbę
agentowi, któremu organizacja już ufa:

```json
{"actions": [{"agent": "Contract reviewer", "label": "Review"}]}
```

Agent musi być jednym z [subagentów](reference/capabilities.md#delegation) agenta, który
publikuje stronę - to jest to, co przejrzał autor tego agenta - a osoba stojąca za runem
publikacji musi móc go uruchomić. Oglądający dostaje go tylko wtedy, gdy sam może go
uruchomić; przywrócenie wersji sprawdza go ponownie, tak jak workflow.

Akcja agenta ma dwa pola: `prompt`, prośbę słowami (wymagany, najwyżej 500 000 znaków),
i `files`, od 1 do 20 id bieżących wejść otwartego [zadania](#app-tasks). Każdy plik
trafia do agenta jako własny załącznik czatu osoby i jest czytany jak
[każdy załącznik](file-processing.md#who-reads-an-attachment). Pliki wymagają zadania.

Run należy do **oglądającego**: trafia do kolejki jako run agenta przez API, z jego
uprawnieniami, zatwierdzeniami i budżetem, i jest audytowany jako `artifact.action_started`
z agentem i żądaniem runu. W zadaniu każdy run agenta kontynuuje jedną rozmowę,
w Projekcie zadania, należącą do osoby, która uruchomiła pierwszy; inny członek
uruchamiający agenta w tym zadaniu dostaje odmowę, bo rozmowa jest tamtej osoby. Pasek
zadania linkuje tę rozmowę.

Gdy agent zadaje pytanie, run czeka (`awaiting_answer`). Karta nad stroną pokazuje
pytania, a odpowiedź tam kontynuuje **ten sam run** przez własną ścieżkę odpowiedzi runu
(`POST /runs/{id}/answers`). Run czekający na zatwierdzenie linkuje swoją rozmowę, gdzie
się go zatwierdza. Karta wymienia pliki, które agent pokazał przez `present_file`,
z przyciskami **Otwórz** i **Pobierz**: każdy otwiera się tam, gdzie jest przechowywany,
na własnym dostępie oglądającego, i nic nie jest kopiowane ani tworzone od nowa.

Strona czyta tę samą projekcję co przy runie workflowu, a do tego `questions` (treść
każdego pytania, nagłówek, opcje i to, czy można wybrać kilka) oraz `results` (id każdego
pokazanego pliku w obrębie runu, jego nazwę i rozmiar), nigdy miejsce przechowywania pliku.

### Praca w zadaniu { #app-tasks }

Redaktor może wybrać **Miejsce zapisu w projekcie** nad wewnętrzną aplikacją. Wybierz przepływ z polem pliku, projekt, folder główny i układ plików. Opcjonalnie wpisz nazwę pola tekstowego na najwyższym poziomie wyniku. Konsola użyje wartości pola jako nazwy jednego folderu. Jeśli folder istnieje, wybierz przerwanie zapisu lub podfolder z datą i godziną UTC. Równoczesne zgłoszenia dostają różne nazwy.

Gdy żadne zadanie nie jest otwarte, wybierz plik w formularzu. Sprawdź miejsce zapisu przed dodaniem pliku. Dodanie tworzy zadanie, gdy pole wskazuje jeden skonfigurowany przepływ. Nadal trzeba potwierdzić uruchomienie. Otwórz **Wyniki**, aby sprawdzić zapis niezależnie od przetwarzania. Jeśli nazwy brakuje lub jest niedozwolona, popraw ją i ponów zapis, dopóki pliki są dostępne. Pliki pochodzą z tego samego uruchomienia. Zadania ręczne, łącza publiczne i widoki osadzone działają jak wcześniej.

Run uruchomiony ze strony kończy się, a następny niczego nie pamięta. Gdy praca wymaga
plików albo więcej niż jednego podejścia - umowa do przejrzenia, paczka faktur - osoba
pracuje w **zadaniu aplikacji**: jednej pracy przez jedną aplikację, z jej odpowiedziami,
plikami, które dostała, jej runami i tym, co dostarczyły.

Pasek nad stroną z akcjami nazywa otwarte zadanie. Jego lista pokazuje ostatnio aktywne
zadania, każde z jego statusem, a każde inne znajduje po nazwie. **Nowe zadanie** (New task) pyta o nazwę i o to, gdzie są
trzymane pliki, i niczego nie zakłada:

- **W projekcie.** Pliki trafiają do folderu projektu, którego osoba może używać,
  domyślnie `<App>/<task>`: oryginały do `inputs/`, to, co dostarczą runy, do `results/`,
  nigdy na istniejący plik. Kto może oglądać projekt, czyta zadanie; kto może go używać,
  kontynuuje je, każdy jako on sam. Projekt pokazuje je w zakładce
  [Workflow runs](projects.md#workflow-runs).
- **Osobiste.** Zadanie samo trzyma swoje pliki i widzi je tylko jego autor.

**Wyniki** pokazują dostarczone pliki i miejsce ich przechowywania.

Zadanie jest w adresie (`?task=`), więc przeładowanie albo link z projektu otwiera to samo.
Udostępnienie aplikacji albo jej workflowu nie daje żadnych uprawnień do zadania.

Runy zadania czyta się tak jak runy agenta. Run wykonany dla zadania, jego ponowienie i
workflow, który wywołuje, czyta każdy z uprawnieniem `runs:view` (domyślnie Builder,
Operator, Admin i Owner) oraz każdy, kto może oglądać zadanie: kto może oglądać projekt,
a przy zadaniu osobistym osoba, która run uruchomiła. Członek, który może tylko oglądać
workflow, nie czyta żadnego z nich ani wierszy zapisanych przez ich
[Quick Logs](workflows.md#the-logs-page). Runy zostają tak chronione także po usunięciu
zadania.

Strona pracuje z zadaniem przez konsolę, pod tym samym nonce co run, i nigdy nie trzyma
ścieżki, klucza magazynu ani poświadczeń:

| Wywołanie (`AO.` w kicie) | Co robi |
|---|---|
| `agenticos.onTask(fn)` | Wywołuje `fn` z otwartym zadaniem albo z `null`, gdy go nie ma, teraz i przy każdej zmianie: jego tytuł, status, miejsce, zapisane odpowiedzi, `can_continue`, bieżące pliki wejściowe według pól i pliki dostarczone przez runy, każdy z nazwą i id |
| `agenticos.saveTask(state, {confirmed})` | Zapisuje odpowiedzi strony (obiekt, najwyżej 64 KB) względem ostatnio przeczytanej wersji; nowszy zapis kogoś innego to `conflict`, nigdy nie jest nadpisywany |
| `agenticos.chooseFiles(field, {multiple})` | Prosi osobę o pliki dla pola `file` albo `files`, które deklarują akcje strony, z jej komputera albo z projektu zadania, i zwraca dodane pliki |
| `agenticos.removeFile(id)` | Wyjmuje bieżący plik wejściowy z zadania |
| `agenticos.openFile(id, {download})` | Otwiera plik wejściowy albo wynik w przeglądarce konsoli albo go pobiera |

Każde odrzuca z kodem: `no_task`, `read_only` (osoba może to zadanie tylko czytać),
`cancelled`, `busy`, `unknown_file`, `conflict`, `too_large`, `invalid` albo `failed`.

Workflow przyjmuje pliki przez pola wejściowe **file** i **files** w triggerze Manual albo
API. W `agenticos.run` wartością takiego pola jest id jednego z bieżących plików wejściowych
zadania albo tablica od 1 do 20 różnych id; cokolwiek innego, albo plik bez otwartego
zadania, jest odrzucane, zanim run powstanie. Konsola pokazuje nazwę każdego pliku w oknie
potwierdzenia, razem z miejscem, gdzie zadanie trzyma pliki, i uruchamia run w zadaniu pod
jednym kluczem, więc podwójne kliknięcie uruchamia jeden run.

Run dostaje własną kopię
każdego pliku, więc retencja runów nigdy nie zabiera plików zadania; ponowienie i workflow,
który run wywołuje, dostają te same pliki.

Gdy run się powiedzie, zadanie w tle dostarcza jego pliki wyjściowe jako własny podmiot
runa: do folderu projektu albo do zadania osobistego. Podmiot, który nie może już tam
zapisywać, niczego nie dostarcza, a historia zadania to odnotowuje. Tak samo jest, gdy
zadanie w tle porzuci dostarczanie po ostatniej próbie, niezależnie od tego, co je
przerwało. Promise strony kończy się, gdy dostarczanie się zakończy, z plikami w wyniku
albo z powodem, dla którego ich nie ma.

Nieudane dostarczenie widać w wynikach zadania i w zakładce runów projektu, razem z
powodem. **Zapisz ponownie** (Save again) zapisuje pliki runa ponownie jako osoba, która go naciska, jeśli
może kontynuować zadanie; run nie wykonuje się ponownie, a działa to, dopóki pliki runa są
przechowywane. Dostarczenie powtórzone po awarii znajduje plik, który już zapisało, bajt w
bajt, i nie zapisuje drugiej kopii.

Wyniki zadania osobistego otwierają się w przeglądarce konsoli obok siebie, więc wynik
HTML, który wczytuje arkusz stylów albo obraz po adresie względnym, znajduje plik
dostarczony przez ten sam run pod tą nazwą.

Odpowiedzi, historia, dostarczone pliki i własne kopie plików wejściowych zadania zostają,
dopóki zadanie nie zostanie usunięte. Operator, który chce usuwać nieużywane kopie,
ustawia `APP_TASK_SCRATCH_DAYS`: kopie zadania, którego nikt nie ruszał przez tyle dni,
są wtedy usuwane, a ponowne dodanie pliku je wznawia. Usunięcie zadania
usuwa jego historię i własne kopie, nigdy pliki projektu. Usunięcie projektu albo aplikacji
usuwa jej zadania.

### Limity i audyt { #limits-and-audit }

| Limit | Wartość |
|---|---|
| Akcje na stronę | 5 |
| Label | 60 znaków |
| Runy uruchomione z jednej strony | 10 na minutę na osobę i stronę (`RATE_LIMIT_ARTIFACT_ACTIONS_PER_MINUTE`) |
| Odmowy, po których konsola przestaje pytać | 3 na jedno otwarcie strony (przeładowanie ramki zachowuje licznik) |
| Zaległa praca | własna kwota przyjęć runów workflowów, która też odpowiada `rate_limited` |

Po przekroczeniu limitu osoba widzi komunikat, a strona dostaje `rate_limited`. Każdy
start jest audytowany jako `artifact.action_started` ze stroną, wersją, workflowem albo
agentem i runem - nigdy z wejściem, które należy do osoby i jest na samym runie. Zobacz
[governance](governance.md#audit) i [stronę o bezpieczeństwie](security.md#a-page-that-starts-workflows).

### Formularz pod publicznym linkiem { #public-form }

Publiczny link i embed nie uruchamiają akcji: nie ma tam członka, który mógłby potwierdzić
run. Taka strona może jednak wysłać to, co wpisał odwiedzający, przez
[wyzwalacz **Form**](workflows.md#from-a-form) workflowu. Agent deklaruje jeden formularz
przy publikacji, argumentem `form` narzędzia `publish_artifact`: id albo dokładną nazwą
workflowu.

```json
{"form": "Contact request"}
```

Workflow musi być podpięty w capability Workflows agenta i uruchamialny przez osobę stojącą
za publikującym runem, a do tego musi zaczynać się od dokładnie jednego wyzwalacza
**Formularz** (Form), którego strona jest opublikowana i nie jest wstrzymana. Pominięcie `form`
zachowuje formularz bieżącej wersji, a `""` go usuwa. Tak jak akcje, formularz jest
zapisywany z wersją, deklaruje, zmienia lub usuwa go tylko run działający w imieniu
członka, a przywrócenie wersji sprawdza go ponownie.

Pod publicznym linkiem i w jego embedach, i nigdzie indziej, strona wywołuje
`agenticos.submit(values)` - `AO.submit` w page kicie - z dokładnie tymi polami, które ma
formularz:

```js
AO.submit({ name: "Ada", email: "ada@example.com" }).then(
  () => show("Thank you"),
  (error) => show("not sent", error.message, error.problems),
);
```

Strona nadal nie sięga do sieci. Przekazuje wartości stronie wokół swojej ramki, stronie
publicznej albo dokumentowi embedu, a ta wysyła je do route formularza linku,
`POST /api/v1/public/apps/<key>/form`, z wersją pokazaną odwiedzającemu, a dla linku
chronionego hasłem także z hasłem.

Serwer sprawdza, że link otwiera stronę i wciąż serwuje tę wersję, znajduje formularz,
który ta wersja deklaruje, i przekazuje mu wartości tak, jak zrobiłaby to własna strona
formularza: te same pola, to samo ukryte pole-pułapka i ten sam
`RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE`. Run startuje jako członek, który opublikował
formularz, z wyzwalaczem **Formularz** (`form`), i zapisuje stronę oraz jej wersję, które
kroki czytają jako [`source`](workflows.md#from-an-app).

Nikt nie jest pytany wcześniej, bo formularz jest tak publiczny jak jego własny link.
Odwiedzający widzi każdą wartość wysłaną przez stronę, jako tekst, na pasku pod stroną,
oraz to, czy dotarła. Strona dostaje kod, nigdy adres formularza, jego tytuł ani odpowiedź:

| Kod | Kiedy |
|---|---|
| `sent` | Formularz przyjął wartości; promise rozwiązuje się do `{status: "sent"}` |
| `invalid_input` | Brakuje wartości, jest nieznana albo ma zły typ; `error.problems` wymienia `{field, kind}`, gdy formularz je wskazał |
| `rate_limited` | Formularz albo link przyjął w tej minucie zbyt wiele żądań, albo w toku jest za dużo pracy organizacji |
| `unavailable` | Wersja nie deklaruje formularza; formularz jest wstrzymany albo ten, kto go opublikował, nie może go już uruchomić; link jest wyłączony, wygasł albo serwuje teraz inną wersję; albo strona jest otwarta w konsoli, gdzie zamiast tego uruchamia akcje |
| `busy` | Poprzednie wysłanie strony nie dostało jeszcze odpowiedzi |
| `not_ready` | Strona zapytała, zanim jej ramka się załadowała |
| `failed` | Żądanie nie dotarło do serwera albo serwer zawiódł |

Wstrzymanie formularza, wyłączenie linku strony albo opublikowanie wersji bez formularza
zatrzymuje to od razu. Zastąpienie własnego linku formularza niczego tu nie zmienia: strona
nigdy go nie znała.

## Jedna nazwa, jeden link { #one-name-one-link }

Aplikacja utworzona w edytorze automatycznie dostaje unikalną nazwę.
Agent rozpoznaje aplikację po **nazwie w obrębie agenta**, na przykład
`weekly-report` lub `churn-dashboard`. Publikacja pod tą nazwą z czatu, API,
[triggera](triggers.md) lub workflow aktualizuje tę samą aplikację.
Nowa nazwa tworzy nową stronę. Nazwa może zawierać do 64 małych liter,
cyfr i łączników.

Nazwa obowiązuje też **w obrębie środowiska**, z którego odpowiedział run. Run w
nazwanym [środowisku](environments.md) — `staging`, `dev` — publikuje własną
stronę obok strony środowiska domyślnego, więc próba nowej wersji agenta nie może
ponownie opublikować strony, którą czytelnicy produkcji mają w zakładkach.
Środowisko jest odczytywane z samego runa, nigdy od modelu, a lista i strona je
pokazują.

Nazwę dzielą wszyscy, którzy uruchamiają agenta, ale stronę już nie. Run
publikuje ponownie istniejącą aplikację tylko wtedy, gdy osoba, w której imieniu
działa, jest jej właścicielem albo ma na niej `artifacts:edit` — z roli albo z
grantu `edit`, ta sama zasada co przy zarządzaniu nią w konsoli. Run każdego
innego dostaje informację, że nazwa jest zajęta, i publikuje pod inną, więc
kolega, który poprosi tego samego współdzielonego agenta o `weekly-report`, nie
podmieni strony za Twoim linkiem.

Lista wersji zawiera publikacje. Zapisy szkicu znajdziesz osobno
w [historii zmian](#create-and-edit-an-app).

- Gdy agent ponownie publikuje tę samą treść z tymi samymi zapytaniami
  i akcjami, otrzymuje wynik `unchanged`. Okres retencji biegnie od nowa,
  a lista wersji pozostaje bez zmian.
- Zachowywane są tylko najnowsze wersje, `ARTIFACT_MAX_VERSIONS` z nich
  (domyślnie 20). Starsza wersja jest usuwana, gdy pojawia się nowa — poza tą, do
  której przypięty jest publiczny link. Rozmowa, która linkuje do usuniętej
  wersji, mówi, że wersja nie jest już przechowywana, i proponuje najnowszą.

**Przywróć tę wersję** (Restore this version) przywraca zachowaną wersję. Członek, który może edytować
stronę, otwiera wersję i ją przywraca; dodaje to nową wersję z bajtami starej,
więc historia zachowuje to, co się stało, a przywrócenie można cofnąć tak samo.
Nic nowego nie jest zapisywane w magazynie. Trafia to do dziennika audytu. Nowa
wersja mówi, skąd pochodzi: lista wersji pokazuje ją jako `v4 · restored from v2`,
a API podaje jej numer w `restored_from`, które publikacja zostawia puste.

## Obsługiwane formaty { #supported-formats }

| Format | Co jest przechowywane | Co jest serwowane |
|---|---|---|
| HTML (`.html`, `.htm` albo `format: html`) | Opublikowany HTML, w tym dane slajdów i kod wyświetlający prezentację | Dokument z krótkim [skryptem platformy](#how-the-page-is-isolated) |
| Markdown (`.md`, `.markdown` albo `format: markdown`) | Opublikowany Markdown | Strona z tabelami i odizolowanymi kopiami wizualizacji. Surowy HTML jest wyświetlany jako tekst. |

Jedna wersja to jeden samodzielny dokument o rozmiarze najwyżej
`ARTIFACT_MAX_BYTES` (domyślnie 5 MiB). Nie ma paczek wieloplikowych: wstaw własny
skrypt, style i obrazy (jako URI `data:`) do tego jednego pliku.

!!! warning "Strona nie ma sieci"

    Skrypty działają, więc wykres rysowany przez bibliotekę zadziała. Ale strona
    nie może niczego skądkolwiek załadować ani niczego nigdzie wysłać — skrypt z
    CDN, font z adresu URL i wywołanie API kończą się błędem. Wyjątkami są
    zestaw bibliotek poniżej, który wdrożenie serwuje samo, i
    [dane na żywo](#live-data), które konsola przekazuje stronie z
    zadeklarowanymi bindingami. Narzędzie mówi to modelowi. To celowe, a
    [Jak strona jest izolowana](#how-the-page-is-isolated) wyjaśnia dlaczego.

### Zestaw bibliotek { #the-library-set }

Wdrożenie serwuje kilka plików obok każdej strony, żeby model przestał wklejać do
każdej całą bibliotekę wykresów. Strona ładuje je adresem względnym i działa dalej,
jeśli wdrożenie przeniesie później treść do innego originu:

| Adres na stronie | Co to jest |
|---|---|
| `lib/chart-4.5.1.umd.min.js` | Chart.js 4.5.1, jako `window.Chart` |
| `lib/d3-7.9.0.min.js` | d3 7.9.0, jako `window.d3` |
| `lib/lucide-1.46.0.min.js` | Ikony Lucide 1.46.0, jako `window.lucide` - ten sam zestaw, którego używa konsola |
| `lib/agenticos-3.css` | Biblioteka stron: wygląd konsoli dla stron, jasny i ciemny, oraz komponenty `ao-`, z których buduje się stronę |
| `lib/agenticos-3.js` | `window.AO`: Chart.js w stylu konsoli, formatowanie liczb w języku strony, ikony, zakładki, `AO.onData`, `AO.records`, `AO.run` i `AO.onRun` dla [akcji](#actions) oraz `AO.onTask`, `AO.saveTask`, `AO.chooseFiles`, `AO.removeFile` i `AO.openFile` dla [zadań](#app-tasks) |
| `lib/agenticos-2.css`, `lib/agenticos-2.js` | Poprzednia wersja biblioteki, zostawiona dla stron opublikowanych z nią |
| `lib/agenticos-1.css` | Pierwsza wersja wyglądu, zostawiona dla stron opublikowanych z nią |
| `lib/three-0.186.0/three.module.js` | three.js 0.186.0 jako moduł ES, z `addons/controls/OrbitControls.js` obok - zmapuj `three` i `three/addons/` mapą importów |
| `lib/mermaid-12.1.0.min.js` | Mermaid 12.1.0, jako `window.mermaid` |
| `lib/leaflet-1.9.4/leaflet.js`, `leaflet.css` | Leaflet 1.9.4, jako `window.L` - rysuje na [kafelkach map](#visuals) deploymentu, jeśli je ma |
| `lib/agenticos-map-2.js` | `window.AOMap.itinerary`: ponumerowane pinezki pokazane po kolei i wbijane jedna po drugiej na życzenie, mapa w proporcji 16:9 do szerokości strony, linia między nimi oraz karty przystanków - na kafelkach map albo, bez nich, jako zarys przystanków. `lib/agenticos-map-1.js`, który wbija pinezki przy ładowaniu i ma jedną wysokość, jest dalej serwowany stronom, które go wskazują |
| `lib/agenticos-map-1.js` | `window.AOMap.itinerary`: ponumerowane pinezki wbijane po kolei, linia między nimi, pauza i powtórka oraz karty przystanków - na kafelkach map albo, bez nich, jako zarys przystanków |
| `lib/topojson-client-3.1.0.min.js`, `lib/world-atlas-2.0.2-110m.js`, `lib/agenticos-worldmap-1.js` | `window.AOWorldMap.draw`: mapa świata w SVG - kraje cieniowane wartością, pinezki i trasy po wielkim kole - bez serwera kafelków; ładuj je po d3, w tej kolejności |

Każda nazwa niesie swoją wersję i jest cache'owana przez rok. Aktualizacja dodaje
nowy plik obok starego, więc strona opublikowana z jedną wersją dalej ją dostaje,
a raz wydanego pliku nikt nie edytuje. Nic nie jest pobierane spoza wdrożenia,
więc wdrożenie bez dostępu do internetu działa tak samo. Pliki są wymienione w
`backend/app/core/catalog/artifact_lib/`.

Pliki odpowiadają `Access-Control-Allow-Origin: *`, bo skrypt modułowy jest pobierany
w trybie CORS, a strona w nieprzezroczystym originie wysyła `Origin: null` - bez tego
three.js by się nie zaimportował.

Wersja 3 zachowuje każdą klasę i każde wywołanie wersji 2. Wybacza też znaczniki,
które model pisze niedbale: tytuł, podtytuł i wiersz metadanych wstawione wprost
do nagłówka układają się jeden pod drugim, zamiast rozjeżdżać się po nim, tabela
zbudowana bez `<thead>` i tak dostaje wiersz nagłówka, a komunikat wpisany w
opakowanie tabeli dostaje marginesy. Dodaje wiersze ładowania i notatek, wiersz
podpisu, kropkę „na żywo”, listy, pasek narzędzi z polami oraz ikonę i akcje
nagłówka. Rysowane są też ikony, które skrypt dodaje po załadowaniu strony, tak
jak robią to rekordy strony na żywo.

Dołączony [skill](skills.md) **`artifact-pages`** uczy agenta z nich korzystać:
obowiązkowy szkielet, każda klasa biblioteki, trzy szablony (dashboard, raport i
tabela na żywo rysowana przez `AO.records`), styl domu, ikony zamiast emoji i
sposób zmiany strony przez `read_artifact`. Nowa organizacja dostaje go razem z
innymi dołączonymi skillami, istniejąca przez `seed-skills`, a zakładka
**Styl stron** (Page style) capability Aplikacje w Builderze go proponuje. Edytuj skill, żeby
opisać własny branding, a agent będzie się go trzymał.

### Kontrakt strony i ostrzeżenia przy publikacji { #the-page-contract-and-the-publish-warnings }

Instrukcje funkcji Aplikacje i opis narzędzia `publish_artifact` wyjaśniają,
jak przygotować edytowalny raport w Markdown, stronę HTML lub prezentację.
Zawierają szkielet strony, przykłady klas CSS, ikony Lucide i `AO.records` do
wyświetlania danych. Agent może też tworzyć własne komponenty i style.
Opcjonalny skill `artifact-pages` zawiera dodatkowe szablony i zasady marki.

Na komputerze podczas tworzenia strony po prawej stronie czatu otwiera się
zakładka **Aplikacje**. Obok awatara agenta widać, kiedy przechodzi od pisania
do publikacji. Jeśli model przesyła `content` fragmentami, w panelu pojawia się
statyczny podgląd kolejnych części. Skrypty i dane na żywo działają po publikacji.
Przy publikacji z pliku lub nanoszeniu poprawek panel pokazuje stan pracy do
czasu udostępnienia wersji. Panel możesz zamknąć i ponownie otworzyć w obszarze
roboczym. Na telefonie otwierasz go ręcznie.

Podgląd aktualizuje się bez przeładowywania strony. Kursor z awatarem agenta
wskazuje koniec widocznego tekstu. Przewiń w górę, żeby czytać wybraną sekcję,
gdy agent pisze dalej. Wróć na dół, żeby znów śledzić tekst. Karta w czacie
pokazuje tytuł i postęp pracy. Po publikacji zamiast postępu zobaczysz numer
wersji, a awatar pozostanie w nagłówku panelu.

Opublikowana strona HTML jest potem sprawdzana, a wynik niesie `warning` z jednym
wierszem na każdy znaleziony problem. Strona jest publikowana tak czy inaczej.
Sprawdzane są:

- brak `<!doctype html>` w pierwszym wierszu albo brak meta viewport;
- klasa `ao-`, w znacznikach albo wymieniona w skrypcie, której nie definiuje ani
  wersja biblioteki ładowana przez stronę, ani jej własny `<style>`;
- tabela bez `<thead>` albo bez klasy `ao-table`;
- ikony `data-lucide` bez `lib/lucide-1.46.0.min.js`;
- `AO.onData`, `AO.records`, `AO.run`, `AO.onRun` albo jedno z wywołań [zadania](#app-tasks) na stronie, która nie ładuje `lib/agenticos-3.js`;
- strona z bindingami, której skrypt nigdy nie wywołuje `agenticos.onData` ani nie
  czyta `agenticos.data`, więc nie pokazuje żadnych rekordów.

### Jak wygląda strona: podgląd { #seeing-the-page-preview }

`preview_artifact` rysuje bieżącą wersję strony tak, jak zobaczy ją ktoś, kto ją
otworzy, w szerokości 1280 pikseli, i daje modelowi obraz oraz pisemny raport.
Raport podaje dane każdego bindingu (rekordy, ucięcie albo niedostępność i jej
powód), czy strona poprosiła o dane, nieprzechwycone błędy z numerem wiersza,
błędy i ostrzeżenia konsoli, co odrzuciła polityka bezpieczeństwa strony,
odrzucone żądania, okna dialogowe i opisane wyżej ostrzeżenia przy publikacji.
Obraz ma najwyżej 2400 pikseli wysokości; dłuższa strona mówi, jak jest wysoka.
Strona, która po 15 sekundach nadal działa, jest tak zgłaszana, bez obrazu.

Każdy render przyjmuje najwyżej 2048 zdarzeń przeglądarki, z których najwyżej
256 może czekać na przetworzenie, w tym żądań i komunikatów konsoli. Dane JSON
każdego zdarzenia po zakodowaniu w ASCII mogą zajmować do 64 KiB, a łącznie
najwyżej 1 MiB na render, wliczając już przetworzone zdarzenia. Przekroczenie
limitu przerywa render, usuwa kontekst przeglądarki i nie zwraca zrzutu ekranu
ani PDF. Przed ponowną próbą ogranicz powtarzane lub duże logi i żądania.

Połączenie z przeglądarką ogranicza też wiadomości przychodzące do 4 MiB.
Odpowiedzi ze zrzutami ekranu i fragmenty strumienia PDF podlegają temu limitowi
transportu, niezależnie od limitu zdarzeń.

Dane są czytane jako osoba, dla której działa run, dokładnie tak, jak konsola
czytałaby je dla niej, i wliczają się do jej limitu odczytów danych. W czacie
grupowym da się podejrzeć tylko stronę całej organizacji, te same strony, które
pokazuje tam lista, i jest ona rysowana bez danych. Tak samo rysowana jest strona
podglądana przez run, za który nikt nie odpowiada: uruchomiony przez osobę z zewnątrz
przez webhook, formularz, wiadomość w kanale, e-mail albo zdarzenie repozytorium, bez
względu na to, jako kto się wykonuje. Powierzchnia, na której nikt nie jest zalogowany,
nie podgląda niczego.

Renderer odpowiada na żądania stroną, [zestawem bibliotek](#the-library-set)
albo odmową. `preview_visual`, podglądy aplikacji i eksporty PDF blokują kafelki
map, także dla wizualizacji bez obrazów i powiązań danych na żywo. Treść tworzona
przez model może zawierać prywatne informacje z rozmowy, które współrzędne
kafelków wybrane przez stronę mogłyby ujawnić dostawcy map.

Do podglądów bez połączeń sieciowych używaj dołączonych map SVG `AOWorldMap`.
Kafelki map ulic skonfigurowane we wdrożeniu nie są pobierane do tych zrzutów
ekranu ani eksportów PDF.

Obraz wymaga przeglądarki uruchomionej przez operatora, wskazanej w
[`ARTIFACT_RENDER_CDP_URL`](configuration.md#published-artifacts), i dodatku
`browser` backendu. To ustawienie należy wyłącznie do operatora: jest oddzielone
od hostów, którymi może sterować agent przeglądający strony, i żaden agent nie może
skierować na nie przeglądarki. Bez któregokolwiek z nich narzędzie nadal zwraca
raport, bez obrazu, i mówi, że wdrożenie nie ma renderera. Dla modelu, który nie
czyta obrazów, wyłącz **Preview screenshot** w ustawieniach capability; raport
nadal wraca. `agenticos cmd doctor` mówi, czy renderer odpowiada.

Trzy kolejne dołączone skille budują **prezentację** jako aplikację: `presentation-decks` (zróżnicowana prezentacja HTML 16:9 z `artifact-pages`, z nawigacją klawiaturą, przeglądem, wyborem palety i jednym slajdem na stronę wydruku), `deck-storyline` (odbiorcy, decyzja i opowieść z tez, zanim powstanie jakikolwiek slajd) i `deck-review` (tytuły czytane jak argument, jedna myśl na slajd, każda liczba prześledzona, czytelność z daleka). Żeby utworzyć edytowalny plik PowerPoint, skorzystaj ze [Slajdów](#documents-and-slides).

## Wizualizacje { #visuals }

[Wizual](reference/capabilities.md#visuals) to aplikacja, której jeszcze nie zapisano:
rysunek, który agent pisze w rozmowie przez `draw`, pokazywany pod jego wiadomością w
trakcie pisania. To ten sam rodzaj dokumentu - wizual `html` jest stroną, a `svg` czy
`mermaid` staje się stroną, która go zawiera - i jest rysowany z tą samą izolacją.

**Ramka.** `/api/v1/artifact-content/visual-frame` to jedna stała strona na originie
treści, serwowana z tą samą polityką, którą dostaje strona każdej aplikacji. Nie zawiera
rysunku: konsola wysyła do niej rysunek w trakcie strumieniowania, więc nic nie musi być
zapisane, zanim zostanie pokazane, a izolacja pochodzi z nagłówka odpowiedzi, a nie z
meta tagu `srcdoc`. Podczas strumieniowania ramka przekształca znaczniki na miejscu, bez
skryptów i atrybutów `on*`; po zakończeniu zapisuje cały dokument, żeby jego skrypty
ruszyły, dokładnie tak jak na zapisanej stronie. Ramka zgłasza swój rozmiar, błędy i
sygnał życia; rysunek, który przestaje go wysyłać, jest zamykany, zamiast blokować kartę.

**W czacie.** Rysunek zaczyna się przy lewej krawędzi tekstu i ma najwyżej
672 piksele szerokości. Podgląd dopasowuje SVG do jego `viewBox` do wysokości
480 pikseli, a stronę do 640 pikseli. Rezerwuje miejsce do chwili, gdy pojawi
się pierwsza treść. Postęp widać nad rysunkiem. Jeśli agent poprawi rysunek
w tej samej odpowiedzi, zobaczysz tylko ostatnią wersję.

Otwórz panel boczny przyciskiem w prawym górnym rogu rysunku. Na telefonie
wystarczy stuknąć w podgląd. W panelu możesz powiększyć i przewijać rysunek,
zobaczyć kod, zapisać rysunek w aplikacjach i pobrać źródło SVG, HTML lub
Mermaid. Agent otrzymuje błędy renderowania podczas pracy. Przycisk **Napraw**
wstawia prośbę o poprawkę wraz z błędem do pola wiadomości.

Gotowy obraz SVG możesz też skopiować lub pobrać jako PNG o szerokości 2000
pikseli z zachowaniem proporcji. Przycisk **Pobierz** jest nieaktywny, gdy
przeglądarka przygotowuje PNG. Jeśli eksport się nie uda, komunikat wyjaśni,
jak spróbować ponownie.

**Otwórz panel boczny** wyświetla wizualizację obok rozmowy i pola wiadomości na szerokim ekranie. W odpowiedzi zostaje w jej miejscu jedna linia z nazwą wizualizacji i przyciskiem **Pokaż tutaj**, który ją przywraca. Przeciągnij granicę panelu lub zmień szerokość klawiszami strzałek i przełączaj **Podgląd** oraz **Kod**. Wąska rozmowa wykorzystuje całe okno. Ta sama strona pozostaje zamontowana po zmianie widoku i zamknięciu panelu, więc pola formularzy, suwaki i pozycja kamery 3D zachowują stan. Otwarcie innej wizualizacji nie resetuje poprzedniej strony. Zmiana rozmowy kończy ten workspace.

Karty **Wizualizacje**, **Przeglądarka** i **Pliki** współdzielą ten obszar roboczy. Zmiana karty pozostawia wybraną wizualizację i plik zamontowane, wraz ze stanem kontrolek i pozycją przewijania. Sesja przeglądarki także pozostaje wybrana; podgląd na żywo wstrzymuje się, gdy jej karta jest ukryta. Automatyczne przeglądanie nie zastępuje wybranej karty. Otwarcie załącznika wybiera Pliki, gdzie **Wróć do wszystkich plików** przywraca listę. Zamknięcie obszaru zachowuje wybór do zmiany rozmowy.

**Sprawdź przed zapisaniem.** Poproś agenta o wywołanie `preview_visual` po utworzeniu lub poprawieniu wizualizacji. Narzędzie zwraca zrzut ekranu i diagnostykę z tego samego izolowanego renderera co Aplikacje. Możesz wskazać szerokość telefonu lub ciemny motyw. Sprawdzana jest nowa kopia źródła, a nie aktualne wartości w Twoim podglądzie. Wymagany jest renderer Aplikacji wdrożenia; bez niego narzędzie wyraźnie informuje, że zrzut nie powstał.

**Dalsze pytania (follow-upy).** Kontrolka w rysunku może oddać wybór osoby do
rozmowy - *Zaplanuj ten przystanek*, *Użyj tych liczb* - wywołując
`agenticos.followUp(text)`. Rysunek tylko prosi. Konsola pokazuje dokładny tekst
pod rysunkiem z *Wyślij*, *Edytuj* i *Odrzuć*, a wiadomością osoby staje się on
dopiero, gdy kliknie *Wyślij* - tego kliknięcia rysunek nie wykona za nią. Prośba,
za którą nie stoi interakcja użytkownika - przy ładowaniu, z timera - jest
odrzucana, podobnie jak dłuższa niż 2000 znaków, a gdy jedna czeka, druga nie może
jej zastąpić. Follow-upy są dostępne tylko w czacie: `agenticos.canFollowUp()` jest
fałszywe w udostępnionym wątku, w widżecie i w aplikacji, gdzie `followUp` nic nie
robi i zwraca `false`, więc zapisany rysunek nadal działa.

**Mapy.** Gdy ustawione jest
[`VISUAL_MAP_TILES`](configuration.md#published-artifacts), rysunek albo aplikacja
mogą rysować na prawdziwych kafelkach map: deployment pobiera każdy kafelek z
tego serwera i serwuje go z własnej ścieżki kafelków, `agenticos.map` mówi
gdzie, a kit map rysuje na nim trasę z atrybucją serwera pod spodem. Bez tego to
samo wywołanie rysuje zarys przystanków - pinezki i linię między nimi, bez ulic -
i tak samo mapa, której kafelki się nie ładują. Agent mówi o tym w odpowiedzi: że
nie podłączono serwera map i że administrator włącza prawdziwe mapy tym
ustawieniem. Miniatura mapy na liście aplikacji pokazuje wszystkie pinezki.

**Mapy świata nie potrzebują żadnej.** Do wszystkiego, co dotyczy krajów - klienci według kraju, biura, trasa między dwoma miastami - `AOWorldMap` rysuje mapę w SVG z konturów krajów, które wdrożenie serwuje samo: bez serwera kafelków, sieci i dodatkowego kontenera. To domyślny wariant nowych map, także tras między miastami. Agent ładuje lokalne kontury krajów i rysuje pinezki oraz połączenia bez dodatkowej konfiguracji. Administrator może włączyć podkład uliczny przez `VISUAL_MAP_TILES`; gdy kafelki są niedostępne, agent powinien użyć mapy SVG.

**Wybór formy.** Skill `visual-design` mówi agentowi, kiedy rysunek w ogóle jest
właściwą odpowiedzią: tekst dla faktu albo rady, tabela Markdown dla dokładnych
wartości, `create_chart` dla liczb do obejrzenia - więc „teraz zrób wykres” zamienia
tabelę w natywny wykres - a rysunek, by wyjaśnić, jak coś działa, zrobić narzędzie
na chwilę albo śledzić miejsca na mapie. Jego szablony to diagram, objaśnienie z
suwakami, samolot 3D z pochyleniem, przechyleniem i odchyleniem, kalkulator i
plan podróży; pokazują działający mechanizm, a nie wygląd do powtarzania. Skill
każe agentowi wybrać kierunek dla każdego rysunku - spokojny i dokładny dla
diagramu albo narzędzia, redakcyjny dla objaśnienia, oświetlony własny świat dla
sceny albo gry, kolor i typografia dla plakatu - zamiast jednego stylu dla
wszystkich. Pusty czat z agentem, który rysuje, otwiera się z jednym starterem na
każdy z nich. Włączenie Wizualizacji w Builderze podpina też Wykresy (Charts).

**Pobieranie.** Plik otwarty z dysku nie ma wokół siebie ramki, więc pobrany plik
niesie to, co wymuszała ramka. SVG zachowuje rysunek i traci to, co mogłoby się
uruchomić albo sięgnąć na zewnątrz: skrypty, handlery, osadzone dokumenty i każde
odwołanie poza plik. Strona otwiera się z polityką ramki przed wszystkim, co
napisała, i ładuje biblioteki z originu artefaktów tego wdrożenia.

**Zapis jako aplikacja.** *Zapisz w Aplikacjach* pyta tylko o tytuł, wypełniony,
i publikuje wizual jako wersję aplikacji pod agentem, którego tura go narysowała,
w środowisku, w którym ta tura działała, należącą do osoby, która zapisuje, i prywatną, dopóki jej nie udostępni. Serwer odtwarza
wizual z transkryptu - z naniesionymi poprawkami - zamiast brać bajty z przeglądarki,
więc aplikacja jest dokładnie tym, co narysował agent. Nazwa nowej aplikacji powstaje z
tytułu i nigdy nie jest taka, pod jaką agent ma już aplikację (dochodzi `-2`, `-3`),
więc dwa rysunki o tym samym tytule dają dwie aplikacje. Rysunek zapisany wcześniej -
albo jego poprawka - aktualizuje tę aplikację nową wersją; w ten sposób poprawka
aktualizuje stronę, którą udostępniono. Przez API `name` w `POST .../visuals/{id}/publish`
nadal wskazuje aplikację. Zapis wymaga `artifacts:edit`.

**Z delegata.** Rysunek zostaje w runie, który go zrobił, więc agent działający
jako delegat innego agenta nie rysuje: `draw` mu to mówi, a on opisuje obraz w
swoim wyniku, żeby agent, dla którego pracuje, narysował go w rozmowie.

## Kto może ją otworzyć { #who-can-open-it }

Nowa aplikacja jest **prywatna**. Opublikowane prywatne strony mogą
też otwierać osoby z rolami Owner, Admin, Builder i Operator, bo ich
`artifacts:view` ma [zakres](permissions.md#scope) `ALL`. Osoby z rolami
Member i Viewer mogą otwierać strony własne oraz udostępnione im przez innych.
Sam odczyt strony nie daje dostępu do szkicu. Osoby z prawem do edycji
w całej organizacji, w tym Owner i Admin, mogą edytować prywatne szkice.

Jego link - ten, na który wskazują karta w czacie i odpowiedź agenta - otwiera
samą stronę (karta w czacie otwiera ją w nowej karcie), na całe okno, pod
jednym paskiem z tytułem, wersją i przyciskiem **Udostępnij**. Sam link nikogo nie
wpuszcza: otwiera się tylko zalogowanemu członkowi, którego wpuszczają już
poniższe zasady. Link wskazuje organizację, w której jest artefakt (`?org=`), więc członek kilku organizacji trafia do
właściwej.

Jeśli masz prawo do edycji, kliknij tytuł aplikacji lub wybierz
**Więcej akcji → Zmień nazwę (More actions → Rename)**. Naciśnij Enter lub kliknij poza polem, aby zapisać.
Escape anuluje zmianę. Zmiana nazwy zachowuje treść i link.

Pod **Udostępnij** każdy, kto może nią zarządzać, może ją udostępnić
na trzy sposoby:

| Zasięg | Jak | Kto |
|---|---|---|
| Członkowie lub grupy | `read` z opcjonalnym [dostępem do dyskusji](#comments-and-suggestions), `edit` lub `edit_data` | Członkowie tej organizacji |
| Organizacja | Widoczność ustawiona na całą organizację | Każdy członek, którego rola sięga do udostępnionych artefaktów |
| Każdy, kto ma link | **Utwórz link publiczny** (Create a public link) | Każdy, kto zna adres, bez konta |

Udostępnianie i widoczność korzystają z tego samego panelu i tych samych reguł co
agenci i skille; zobacz [Uprawnienia](permissions.md). Zarządzanie aplikacją —
udostępnianie jej, jej publiczny link i jego ustawienia, przywracanie wersji,
usuwanie — wymaga `artifacts:edit` na tej aplikacji, z roli albo z grantu `edit`.
Otwarcie jej wymaga `artifacts:view`.

Agent składa wniosek przez `share_artifact`. O udostępnieniu aplikacji
decyduje człowiek. Pierwsza publikacja agenta jest prywatna, a
[dane na żywo](#live-data) wymagają
[zgody](#consent-the-owner-decides-who-reads-the-data). Jeśli chcesz
zatwierdzać każdą publikację agenta, ustaw `tool_approval` dla
`publish_artifact` w specu.

### Udostępnianie strony na żywo { #sharing-a-live-page }

Otwarcie [strony na żywo](#live-data) pokazuje jej dane każdemu, komu jest
serwowana, czytane z dostępem właściciela, a nie jego własnym, więc poszerzenie
tego, kto może ją otworzyć, jest decyzją właściciela. Właściciel, albo Owner lub
Admin w jego imieniu, poszerza to bezpośrednio w oknie Share, gdy dane są
potwierdzone; próba każdego innego edytora staje się [prośbą](#share-requests).
Zawężanie jest otwarte dla każdego edytora.

### Publiczny link { #the-public-link }

Publiczny link to `/a/<key>` pod własnym adresem konsoli, z losowym kluczem o
długości 192 bitów — według tej samej reguły co klucz hostowanej strony czatu. Nie
mówi nic o tym, kto ją opublikował ani do której organizacji należy.

**Wymień link** (Replace the link) wydaje nowy klucz, a stary od razu przestaje cokolwiek
otwierać. **Wyłącz** (Turn off) usuwa link. Oba działania trafiają do dziennika audytu.
Strona, którą ktoś ma już otwartą, wyświetla dalej to, co ma, ale jej ponowne
załadowanie albo ponowne otwarcie jej adresu treści od razu kończy się odpowiedzią
404: adres wskazuje klucz linku, a trasa sprawdza ten klucz przy każdym ładowaniu.
Własny czas życia adresu, `ARTIFACT_VIEW_TTL_SECONDS` (domyślnie pięć minut), jest
tylko zewnętrzną granicą.

Odwołany członek jest w tej samej sytuacji co wcześniej: traci aplikację przy następnym
żądaniu, a strona, którą miał już otwartą, zostaje najwyżej przez to samo okno.

Pod linkiem **Udostępnij** trzyma jego ustawienia. Zostają, gdy link jest wymieniany, a
link wyłączony i włączony ponownie je zachowuje:

| Ustawienie | Co robi |
|---|---|
| **Przestaje działać po** (Stops opening after) | Data, po której link niczego nie otwiera, jakby był wyłączony |
| **Pokazuje** (Shows) | Najnowszą wersję albo jedną zachowaną wersję przypiętą tak, żeby nowa publikacja nie zmieniła tego, co osoby z linkiem już widziały. Przypięta wersja nigdy nie jest usuwana |
| **Hasło** (Password) | Pytanie przed otwarciem strony. Link nie mówi nic — ani tytułu, ani kiedy ją opublikowano — dopóki hasło nie jest poprawne. Przechowywane jako hash, nigdy nie pokazywane ponownie; każda próba liczy się do limitu żądań linku. Zmiana albo usunięcie hasła kończy adresy otwarte pod starym: nie niosą żadnych danych |
| **Witryny, które mogą ją osadzić** (Sites that may embed it) | Zobacz niżej |

Karta mówi też, ile razy link otwarto i kiedy ostatnio. Liczy otwarcia, nie
osoby: nic o odwiedzającym nie jest zapisywane. Każda zmiana ustawień trafia do
audytu, z nazwami zmienionych ustawień i nigdy z hasłem.

### Osadzanie na innej witrynie { #embedding-it-on-another-site }

Publiczną stronę można umieścić na stronie intranetu, w wiki albo na witrynie
klienta za pomocą `<iframe>`. Wymień witryny w **Witryny, które mogą ją osadzić** — tylko
schemat i host, `https://intranet.example.com`, albo `https://*.example.com` dla
subdomen witryny — i skopiuj **Kod do osadzenia** (Embed code), który wtedy pokazuje Share.

Kod osadza `/api/v1/artifact-embed/<key>` z originu treści: mały dokument samego
wdrożenia, który z kolei osadza stronę w tym samym sandboksie co wszędzie indziej.
Jego polityka pozwala osadzić go tylko wymienionym witrynom, a polityka samej
strony pozwala osadzić stronę tylko temu dokumentowi i konsoli. Bez żadnej
wymienionej witryny nie może nikt. Strony za hasłem nie da się osadzić — osadzenie
mówi wtedy, żeby otworzyć ją na jej własnej stronie — i nikt nie loguje się w
ramce na cudzej witrynie.

Osadzenie niesie dane strony na tych samych zasadach co jej link; zobacz
[Dane na żywo w publicznym linku](#live-data-on-a-public-link). Dodanie witryny
poszerza krąg osób czytających te dane, więc czyści zgodę na dane.

### Dane na żywo w publicznym linku { #live-data-on-a-public-link }

Termin ważności linku publicznego blokuje również wcześniej wydane publiczne tokeny treści, przed odczytem bajtów dokumentu. Token wydany tuż przed terminem nie przedłuża linku o własny okres ważności. Tokeny treści członka nadal podlegają jego dostępowi i ważności tokenu.

[Strona z bindingami](#live-data) pokazuje swoje rekordy w publicznym linku i w embedach
tylko wtedy, gdy zapadły dwie osobne decyzje, a trzecia kontrola obowiązuje przy
każdym ładowaniu. Bez nich publiczna strona renderuje się tak, jak ją opublikowano,
z każdym bindingiem `unavailable`.

1. **Organizacja na to pozwala.** Owner albo Admin włącza w ustawieniach organizacji
   **Strony publiczne z danymi na żywo** (Public pages with live data). Domyślnie jest wyłączone, ostrzega przed
   włączeniem i trzeba je zmienić, będąc zalogowanym jako ten sam użytkownik, nigdy
   w czyimś imieniu. To wyłącznik, nie reset: wyłączenie ukrywa dane na każdej
   publicznej stronie i w każdym embedzie przy następnym ładowaniu, a zgodę każdej
   strony zostawia nietkniętą, więc ponowne włączenie przywraca strony, których
   zgoda nadal obowiązuje.
2. **Właściciel strony potwierdza to dla linku.** W ustawieniach linku w **Udostępnij**
   **Potwierdź dane** otwiera ekran z tym, co pokazuje zgoda członków — zapytania strony
   obsługiwanej wersji opisane słowami, każda powiązana tabela, do której sięgają —
   oraz z tym, kto może to czytać: każdy z linkiem, bez konta i bez logowania, czy
   chroni go hasło, kiedy wygasa i każda witryna osadzająca. Właściciel, albo w jego
   imieniu Owner lub Admin, potwierdza to, będąc zalogowanym jako ten sam użytkownik;
   grant `edit` nie wystarcza. Potrzebny jest włączony link, włączony wyłącznik
   organizacji i własna [zgoda](#consent-the-owner-decides-who-reads-the-data)
   członków dla tej wersji. Każdy edytor może ją wycofać, będąc zalogowanym jako ten
   sam użytkownik; Owner albo Admin nie może tego zrobić, podszywając się pod niego.
3. **Każda bramka obowiązuje przy każdym ładowaniu.** Zobacz [co dostaje anonimowy
   odwiedzający](#what-an-anonymous-visitor-gets).

Potwierdzenie dotyczy wersji, którą obsługuje link — przypiętej, a jeśli jej nie ma,
tej, którą obsługiwani są odbiorcy strony — i jest związane z dwoma skrótami: odciskiem
jej zapytań strony oraz skrótem tego, do kogo link sięga (witryny osadzające, to, czy
jest hasło, i to, czy link jest włączony). Jest odrzucane z konfliktem, jeśli któryś
z nich zmienił się po narysowaniu ekranu. Zapisuje się je pod członkostwem właściciela
i audytuje po nazwach tabel i kolumn, nigdy po wierszach.

#### Co je unieważnia, a co nie { #what-voids-it-and-what-does-not }

Wszystko, co poszerza krąg odbiorców albo zmienia to, czyje to dane, czyści zgodę, co
trafia do audytu jako `artifact.public_data_voided` z powodem. Ponowne włączenie wymaga
nowego potwierdzenia.

| Unieważnia zgodę | Zostawia ją w spokoju |
|---|---|
| Wyłączenie linku albo archiwizacja strony | Wymiana klucza linku: zmienia adres, nie dane |
| Usunięcie hasła | Zmiana hasła, wygaśnięcia linku albo przypiętej wersji |
| Dodanie witryny osadzającej | Usunięcie witryny osadzającej |
| Przekazanie strony innemu właścicielowi | Wyłączenie wyłącznika organizacji |
| Wycofanie zgody członków na dane | |

Inna przypięta wersja albo ponowna publikacja zmieniająca zapytania strony nie
unieważnia zgody, ale sprawia, że przestaje obowiązywać: odcisk obsługiwanej wersji
już nie pasuje, więc publiczna strona nie pokazuje danych, dopóki ktoś nie potwierdzi
ich ponownie. Wygasły link też niczego nie trzyma.

Właściciel i pozostali edytorzy widzą powód w pasku nad stroną: wyłącznik jest
wyłączony, link nie obsługuje żadnej wersji, zapytania się zmieniły, właściciel odszedł
albo się zmienił, brakuje zgody członków albo link wygasł.

#### Co dostaje anonimowy odwiedzający { #what-an-anonymous-visitor-gets }

Odwiedzający nie dowiaduje się, dlaczego. Zanim cokolwiek zostanie odczytane, każde
ładowanie sprawdza, czy link nadal ma klucz, dla którego wydano adres, czy nie wygasł,
czy stan hasła jest taki, pod jakim adres otwarto, czy wersja jest nadal tą, którą
link obsługuje, czy wyłącznik organizacji jest włączony oraz czy obowiązują zgoda strony
na dane i zgoda członków. Jeśli którakolwiek bramka zawiedzie, strona renderuje się z
każdym bindingiem `unavailable` i bez powodu.

Potem każdy binding jest sprawdzany osobno: właściciel nadal musi być aktywnym członkiem
czytającym tabelę, a tabela nie może się rozjechać z zapytaniem. Binding, który tu
zawiedzie, jest `unavailable`; pozostałe nadal się ładują.

Rekordy są wpisywane do strony przy ładowaniu i obowiązują na jego chwilę. Publiczna
strona i embed nie mają ani Refresh, ani trasy danych, a strona nie może poprosić o
więcej; odwiedzający ładuje ją ponownie, żeby zobaczyć zmianę. Zmieniony albo usunięty
klucz to 404, a nie strona bez danych, natomiast zmienione albo usunięte hasło daje
staremu adresowi stronę bez danych.

#### Cache i limit { #the-cache-and-the-cap }

Anonimowe ładowanie kosztuje odczyty tabel, więc odczyty są współdzielone. Rekordy
bindingu są trzymane przez 30 sekund w pamięci procesu API, pod kluczem złożonym z
wersji, bindingu, odcisku zapytań i członkostwa właściciela — **nigdy w Redisie**,
bo to rekordy. Każda bramka powyżej działa, zanim cache zostanie zapytany, więc
wyłączona organizacja, zmieniony klucz albo wycofana zgoda działają od razu, niezależnie
od tego, co jest trzymane. Nieudany albo niedostępny odczyt nigdy nie jest zachowywany.

Pamięć jest ograniczona: `ARTIFACT_PUBLIC_DATA_CACHE_BYTES` (domyślnie 32 MiB) i 64
odczyty na proces, przy czym najdawniej używane są usuwane pierwsze, a odczyt większy
niż budżet nie jest zachowywany. Osobno każda strona może czytać ze swoich tabel
`RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE` razy na minutę (60) dla wszystkich
swoich odwiedzających łącznie. Ładowanie, które musi czytać z tabel, liczy się raz,
więc ruchliwą stronę ogranicza limit, a nie jej publiczność. Po jego przekroczeniu, albo
gdy proces obsługuje już tyle ładowań danych, ile może, binding wymagający odczytu
wraca dla tego odwiedzającego jako `unavailable`.

## Jak strona jest izolowana { #how-the-page-is-isolated }

HTML aplikacji może zawierać skrypty napisane przez człowieka lub
wygenerowane przez agenta. Platforma izoluje stronę od konsoli i sesji
czytelnika.

- Bajty pochodzą z osobnej trasy, `/api/v1/artifact-content/<token>`, która nie
  czyta żadnego ciasteczka ani sesji. Token jest podpisany, wskazuje jedną wersję
  i wygasa po kilku minutach. Jest wydawany dopiero wtedy, gdy grant albo
  publiczny link dopuściły wywołującego.
- Każda odpowiedź z treścią niesie `Content-Security-Policy: sandbox
  allow-scripts allow-modals`, bez `allow-same-origin`. Strona działa w
  nieprzezroczystym originie (opaque origin), więc nie może czytać ciasteczek,
  pamięci ani strony konsoli, a żądanie, które wyśle, nie niesie niczego od
  oglądającego. To obowiązuje nawet wtedy, gdy ktoś otworzy adres treści
  bezpośrednio.
- Ta sama polityka ustawia `default-src 'none'` i `connect-src 'none'`. Jedynym
  zdalnym źródłem, jakie wymienia, jest własna ścieżka zestawu bibliotek w
  originie treści, dla skryptów, stylów i fontów. Na deploymencie, który ustawia `VISUAL_MAP_TILES`, dochodzą obrazy z jego własnej ścieżki kafelków, `/api/v1/artifact-content/tiles/{z}/{x}/{y}`. Ta trasa przyjmuje trzy liczby, każdą sprawdzoną względem przybliżenia, przy którym kafelek istnieje, i sama pobiera kafelek, więc strona nigdy nie poznaje adresu ani klucza serwera kafelków i nie może mu wysłać niczego, co sama wybrała. `frame-ancestors` wymienia tylko
  konsolę — a dla strony z publicznym linkiem i witrynami do osadzania także
  dokument osadzenia i te witryny. Ramka w konsoli niesie tę samą listę `sandbox`
  jako drugi zamek.
- Nie ma `allow-popups`. `connect-src` nie obejmuje nawigacji, więc link
  otwierający nowe okno byłby sposobem na wysłanie tego, co strona pokazuje, pod
  adres wybrany przez stronę. Zamiast tego każda serwowana strona dostaje najpierw
  krótki skrypt platformy: kliknięcie linku do innej witryny staje się
  wiadomością do rodzica ramki. Konsola i strona publiczna pokazują pełny adres i
  otwierają go w nowej karcie tylko wtedy, gdy człowiek się zgodzi; dokument
  osadzenia robi to samo w pasku pod stroną. Strona mogłaby wysłać tę wiadomość
  sama, więc jest ona prośbą, a nigdy zgodą — to człowiek czytający adres stoi
  między stroną po prompt injection a adresem, pod który wysłałaby swoje liczby. [Follow-up](#visuals) to prośba tego samego rodzaju: konsola pokazuje tekst, a wysyła go człowiek.
  między stroną po prompt injection a adresem, pod który wysłałaby swoje liczby.
- Dane na żywo docierają do strony członka na dwa sposoby, oba rozstrzygane per
  oglądający na serwerze. Przy ładowaniu trasa treści wpisuje rekordy każdego bindingu
  do platformowego skryptu strony, dla członka, którego nazywa podpisany adres;
  odświeżenie przychodzi przez `postMessage` z konsoli, która pobiera je z trasy
  danych z własną sesją oglądającego. Żądanie strony niesie nonce, dzięki któremu
  konsola dopasowuje każdą odpowiedź do właściwego załadowania strony; to
  **korelacja, a nie kontrola dostępu**. Publiczny link albo embed dostają swoje
  dane tylko przy ładowaniu, wpisane przez serwer, i nigdy o nie nie proszą: nie mają
  trasy danych ani odświeżania. Zobacz
  [dane na żywo w publicznym linku](#live-data-on-a-public-link) i
  [stronę o bezpieczeństwie](security.md#a-pages-data-and-its-address).
- Strona może poprosić o uruchomienie [workflowu](#actions) tym samym mostem, przez
  `agenticos.run`. Linki i strony osadzone wymagają [dostępu gości](#visitor-access).
  Prośba jest znów **tylko prośbą**. Konsola przyjmuje ją z własnej ramki, z nonce tego
  załadowania, dopasowuje do akcji, którą serwer wymienił dla tego oglądającego i podanej
  wersji, i pyta osobę w oknie, zanim cokolwiek wystartuje. Run jest wtedy jej, więc
  strona z wstrzykniętym promptem może sprawić, że osoba przeczyta pytanie, ale nigdy nie
  odpowie na nie za nią.
- Pod publicznym linkiem i w embedzie strona, która deklaruje
  [formularz](#public-form), może poprosić stronę wokół swojej ramki o wysłanie wartości
  do tego formularza, znowu przez `postMessage` i pod nonce swojego załadowania. Polityka
  samej strony się nie zmienia. Strona publiczna wysyła tylko do route formularza tego
  linku, podobnie dokument embedu, którego polityka pozwala wtedy na `connect-src 'self'`
  i nic więcej. Adres formularza nigdy nie trafia do strony.
- Jeden podpisany adres ładuje swoją stronę najwyżej kilka razy na minutę, licząc
  per adres, zanim cokolwiek zostanie odczytane. Konsola i strona publiczna
  wydają świeży adres za każdym razem, gdy rysują ramkę, a wydanie go przez
  publiczny link samo jest ograniczone per link.

Karty na liście **Aplikacje** korzystają z zapisanego obrazu opublikowanej
wersji. Gdy na serwerze brakuje usługi generującej obrazy, karta prezentacji
z edytora pokazuje pierwszy slajd bez załączników i wykresów zależnych od
danych na żywo. Pozostałe strony wczytują się w izolowanej ramce bez skryptów,
interakcji i danych na żywo. Aby zobaczyć wykresy rysowane przez skrypty,
otwórz aplikację.

Ponadto wdrożenie może serwować treść z **osobnej domeny rejestrowalnej**,
ustawiając `ARTIFACT_ORIGIN` — na przykład
`https://agenticos-content.example.net`, skierowaną do tego samego API. Strona
jest wtedy w zupełnie innej witrynie. Nieprzezroczysty origin już ją izoluje, więc
to jest utwardzenie, o które może poprosić przegląd bezpieczeństwa, a nie wymóg.
Ustaw zmienną dla backendu i dla frontendu, który dodaje ścieżkę treści tego
originu do swojego `frame-src`. Zobacz [Konfiguracja](configuration.md#published-artifacts).

## Archiwizacja strony { #archiving-a-page }

Archiwizacja zabiera stronę wszystkim, nie tracąc jej. Ktoś, kto może edytować
stronę, wybiera **Archiwizuj** (Archive) z menu **Więcej akcji** nad nią, a dialog mówi, co to
zrobi, zanim cokolwiek się zmieni. Strona, jej wersje, granty i nazwa zostają.
Nic jej nie serwuje, dopóki nie zostanie przywrócona z tej samej strony.
Archiwizacja trafia do audytu jako `artifact.archived`, a przywrócenie jako
`artifact.unarchived`.

Dopóki strona jest zarchiwizowana, każda droga, która by ją pokazała, odpowiada
tak, jakby jej nie było:

- **Konsola.** Jej podgląd i dane na żywo są odrzucane, podobnie jak podpisany
  adres wydany przed archiwizacją. Czytelnik, który otworzy jej link, dowiaduje
  się, że nie jest dostępna. Ktoś, kto może ją edytować, widzi, kiedy ją
  zarchiwizowano, razem z **Przywróć** (Restore) i **Usuń** (Delete).
- **Listy.** Lista Aplikacje i widget na dashboardzie ją pomijają. Wybierz na
  liście **Także zarchiwizowane** (Archived included), żeby ją zobaczyć, z przerywaną obwódką wokół
  strony tam, gdzie udostępniana strona ma zieloną; czytnik ekranu odczytuje ją
  jako **Zarchiwizowany** (Archived). Widzą ją tam tylko ci, którzy mogą ją edytować.
- **Publiczny link i embed.** Oba nie otwierają niczego.
- **Agent.** `publish_artifact` odrzuca nazwę komunikatem wskazującym archiwum,
  więc run nie może założyć pod nią drugiej strony. `read_artifact`,
  `preview_artifact` i `list_artifacts` traktują stronę jak nieistniejącą. Run,
  który nie może edytować strony, słyszy tylko, że nazwa nie jest jego do zmiany.

Archiwizacja wyłącza publiczny link, co trafia do audytu jako
`artifact.public_link_disabled`, i czyści jego [zgodę na dane](#what-voids-it-and-what-does-not).
Przywrócenie nie włącza żadnego z nich ponownie. Adres rozesłany przed archiwizacją
pozostaje martwy, dopóki ktoś nie utworzy nowego w **Udostępnij**. Na tę okazję zostają wygaśnięcie linku, przypięta wersja, hasło i
witryny, które mogą go osadzać.

Przez API `POST /api/v1/artifacts/{id}/archive` archiwizuje stronę, a ponowna
archiwizacja niczego nie zmienia. `POST /api/v1/artifacts/{id}/unarchive` ją
przywraca i odpowiada `400` dla strony, która nie jest zarchiwizowana. Oba
wymagają prawa do edycji tej strony, także z grantu. `GET /api/v1/artifacts`
wymienia zarchiwizowane strony, tym, którzy mogą je edytować, tylko z
`include_archived=true`, a `archived_at` na każdej stronie mówi, kiedy ją
zarchiwizowano.

## Obserwowanie strony { #following-a-page }

**Obserwuj** na pasku strony umieszcza powiadomienie w Twojej skrzynce za każdym
razem, gdy strona dostaje nową wersję - agent opublikował ją ponownie z inną
treścią albo ktoś przywrócił starszą wersję. Ponowna publikacja, która niczego
nie zmienia, nikogo nie powiadamia, więc harmonogram, który nie znalazł nic
nowego, pozostaje cichy. Osoba, której run albo przywrócenie utworzyło wersję,
nie dostaje powiadomienia o własnej zmianie.

Obserwowanie nie daje dostępu. Obserwować stronę może każdy, kto może ją
otworzyć, a obserwujący, który straci dostęp, przestaje dostawać powiadomienia
bez rezygnowania z obserwowania. Skrzynka sprawdza dostęp ponownie przy
odczycie, więc powiadomienie o stronie, której nie możesz już otworzyć, znika
razem z tym dostępem. Powiadomienie może też przyjść mailem; każdy kanał
wyłączysz w **Ustawienia → Powiadomienia → App updated**.

## Retencja i usuwanie { #retention-and-deletion }

Aplikacje są osobną [klasą retencji](governance.md#the-classes), liczoną od
**ostatniej publikacji** — raport publikowany ponownie co tydzień żyje, niezależnie
od tego, jak stara jest jego pierwsza wersja. Jak każda klasa, trzyma aplikacje
bezterminowo, dopóki organizacja albo wdrożenie nie ustawi okresu.

Usunięcie aplikacji — ręcznie albo przez retencję — usuwa każdą wersję, jej
przechowywane bajty, jej granty i jej publiczny link. Zarchiwizowana strona
starzeje się i jest usuwana jak każda inna. Usunięcie agenta nie
usuwa jego aplikacji: pozostają czytelne i po prostu nie mają wydawcy. Usunięcie
nazwanego środowiska robi to samo ze stronami z niego opublikowanymi, więc nigdy
nie trafiają na stronę środowiska domyślnego o tej samej nazwie. Usunięcie
organizacji je usuwa. Aplikacje usuniętej osoby zostają i tracą właściciela, tak
jak jej agenci i skille.

Bajty leżą w [magazynie plików](configuration.md#uploaded-files-at-rest)
wdrożenia, pod `artifacts/<organization>/<artifact>/`.

## Ograniczenia { #limitations }

- **Jeden samodzielny dokument na wersję.** Bez paczek i bez sieci z wnętrza
  strony poza serwowanym zestawem bibliotek i [danymi na żywo](#live-data), które
  przekazuje jej konsola.
- **Dane na żywo mają limity.** Strona może mieć pięć powiązań po 1000
  rekordów, a na załadowanie danych ma około 5 s. Zobacz [limity](#limits).
  [Wartości skopiowane przy publikacji](#table-values-in-a-draft) pozostają
  w tej wersji bez zmian.
- **Zapytania o dane na żywo korzystają z uprawnień właściciela.** Wszyscy
  czytelnicy strony widzą te same rekordy. Zapytania nie obsługują wyszukiwania
  pełnotekstowego ani filtrów zależnych od czytelnika, takich jak „ja” czy „dziś”.
  Tylko samo zapytanie ogranicza zestaw wierszy i kolumn.
- **Dane na żywo pod publicznym linkiem lub w embedzie wymagają dwóch potwierdzeń.**
  Organizacja musi na to pozwolić, a właściciel potwierdzić zgodę dla linku.
  Do tego czasu strona pokazuje „unavailable”. Strona pobiera dane z uprawnieniami
  właściciela przy otwarciu, z opóźnieniem do 30 sekund, i nie odświeża ich
  później. Zobacz [dane na żywo pod publicznym linkiem](#live-data-on-a-public-link).
- **Strona działa tylko przez zadeklarowane akcje.** Formularz albo przycisk nie mają
  dokąd wysłać tego, co zbiorą, poza uruchomieniem jednego z najwyżej pięciu workflowów,
  które zadeklarował publikujący, które osoba potwierdza za każdym razem i które działają
  w jej imieniu. Strona sama nie może wywołać API, zapisać rekordu ani wysłać
  wiadomości, a z powrotem dostaje tylko status i odpowiedź runa. Zobacz
  [akcje](#actions).
- **Otwarta strona przeżywa odwołany grant o jeden czas życia podpisanego adresu**,
  domyślnie pięć minut. Wyłączenie publicznego linku albo wymiana jego klucza kończy to
  przy następnym ładowaniu.
- **Link wewnątrz strony najpierw pyta.** Otwiera się w nowej karcie, gdy
  człowiek się zgodzi; sama strona nie może otworzyć okna ani nawigować konsolą.
- **Osadzenie wymaga publicznego linku i braku hasła.** Członkowie nie mogą
  zalogować się w ramce na cudzej witrynie.
- **Usunięte wersje przepadają.** Rozmowa, która linkuje do wersji starszej niż
  przechowywane okno, może zaproponować tylko najnowszą.
- **Bez renderera agent nie widzi swojej strony.** Ostrzeżenia przy publikacji
  czytają znaczniki i nie mogą powiedzieć, jak strona wygląda. Z rendererem obraz
  pochodzi z bezgłowego Chromium: fonty i rozmiary mogą się nieco różnić od tych
  w przeglądarce czytelnika.
- **Wizual rysuje się tylko w czacie konsoli i w udostępnionym wątku.** Aplikacja
  czatu dostaje jego obraz, gdy `VISUAL_RENDER_CDP_URL` wskazuje przeglądarkę, a w
  przeciwnym razie tytuł; widget i osadzenie na innej witrynie pokazują jego tytuł.
- **Udostępniony wątek pokazuje dwanaście najnowszych wizuali** i nie więcej niż
  16 MB łącznie. Każdy, kto ma link, może go otwierać dowolnie często, więc jedno
  wyświetlenie jest ograniczone; tura poza którymś z limitów zachowuje tekst i nie
  pokazuje rysunku.

## Podsumowanie { #recap }

- Redaktorzy pracują nad wspólnym szkicem, rozpatrują sugestie i publikują
  wybraną zapisaną wersję szkicu. Czytelnicy widzą opublikowane wersje.
- Agent publikuje przez `publish_artifact`. Środowisko agenta i nazwa strony
  wskazują, którą aplikację aktualizuje. Link pozostaje ten sam. Każdą
  zachowaną wersję możesz przywrócić.
- Domyślnie prywatny; udostępniany grantami, organizacji albo publicznym linkiem —
  przez człowieka. Publiczny link może wygasnąć, przypiąć wersję, pytać o hasło i
  być osadzony na wymienionych witrynach.
- Strona może związać się z zapytaniem strony — tabelą, filtrami, sortowaniem,
  limitem i polami — i pokazywać dane na żywo, czytane w chwili oglądania z
  dostępem swojego właściciela, dopiero gdy właściciel potwierdzi ich udostępnienie,
  i nigdy nie przechowywane w stronie. Każdy, kto może edytować, może tę zgodę
  wycofać; poszerzenie tego, kto otwiera stronę z bindingami, należy do właściciela
  albo jest prośbą. Publiczny link albo embed pokazują dane tylko wtedy, gdy Owner
  lub Admin pozwolił na to dla organizacji, a właściciel potwierdził to dla linku, a
  wyczyszczenie kręgu odbiorców linku czyści to potwierdzenie.
- Strona może zadeklarować do pięciu workflowów powiązanych przez agenta; jej przyciski
  proszą konsolę o uruchomienie jednego przez `AO.run`, a oglądający potwierdza każdy
  run w oknie, które nazywa prawdziwy workflow i pokazuje każdą wartość. Run należy do
  oglądającego, z triggerem `app`, a strona odczytuje tylko jego status i odpowiedź.
- Właściciel może przekazać stronę innemu członkowi, który musi ponownie potwierdzić
  jej dane.
- Krótki kontrakt strony w instrukcjach każdego agenta z Artifacts i ostrzeżenia w
  wyniku publikacji o tym, co wygląda źle w znacznikach.
- Serwowany z trasy bez ciasteczek, w nieprzezroczystym originie bez sieci poza
  własnym zestawem bibliotek wdrożenia, z linkami, które pytają przed otwarciem, i
  opcjonalnie z własnej domeny.
- Archiwizacja zachowuje stronę i nie serwuje z niej niczego, przy wyłączonym
  publicznym linku, dopóki ktoś, kto może ją edytować, jej nie przywróci.
- Osobna klasa retencji, liczona od ostatniej publikacji.

## Ładowanie podglądów i udostępnianie { #preview-loading-and-sharing }

Wybierz kartę aplikacji pod odpowiedzią, żeby otworzyć lub zamknąć tę wersję
w panelu bocznym. **Otwórz appkę** otwiera tę samą wersję w nowej karcie
przeglądarki lub w aplikacji mobilnej. Sama karta nie wczytuje dokumentu ani
miniatury.

Podglądy wizualizacji rezerwują miejsce podczas ładowania renderera i pojawiają się płynnie po zakończeniu renderowania; preferencja ograniczonego ruchu wyłącza animację. Lista Apps używa buforowanych, statycznych miniatur przypisanych do wersji, zamiast ponownie uruchamiać każdą aplikację po powrocie do listy.

Przejściowe błędy renderera i przekroczenia czasu otrzymują najwyżej dwie automatyczne próby ponowienia z rosnącym opóźnieniem. Brak konfiguracji renderera i odmowa dostępu nie uruchamiają ponowień. Powrót do karty ani zmiana jej widoczności nie odnawiają wyczerpanego limitu prób. Gotowe obrazy pozostają w buforze dla wersji, do której czytelnik ma dostęp.

Skill Apps zawiera interaktywne prezentacje HTML, style wydruku PDF i przykłady gotowych komponentów. Eksport PDF wymaga skonfigurowanego renderera; sama walidacja podglądu nie dowodzi wykonania skryptu. Wykresy, tabele i treści interaktywne sprawdzaj w wyrenderowanym podglądzie. Aby wyeksportować plik PPTX, otwórz prezentację w [edytorze slajdów](#documents-and-slides).

Narzędzie MCP platformy `create_app_public_link` wymaga prawa edycji i jawnego potwierdzenia publicznego udostępnienia aplikacji. Używa istniejącego linku, zachowując hasło, termin ważności i przypiętą wersję. Dane na żywo wymagają osobnej zgody właściciela. Wywołanie kończy się sukcesem dopiero po potwierdzeniu publicznego URL-a przez API.

Dołączony przykład prezentacji ma pięć różnych kompozycji: ilustrowaną okładkę, dużą metrykę, porównanie, sekwencję i decyzję. Przykład raportu przelicza wybrane sumy oraz wykres z tych samych liczebności. Visual design zawiera też proceduralne studio produktu z modelowanymi krawędziami, wariantami materiałów, lokalnym oświetleniem studyjnym, rozkładaniem części, nazwanymi widokami i widokiem zastępczym przy braku WebGL. To przykłady HTML do adaptacji, a nie eksport PowerPoint lub modelu produkcyjnego. Istniejące organizacje otrzymują wersje skilli przez standardowe aktualizacje biblioteki i przegląd; lokalnie edytowane kopie pozostają chronione.
