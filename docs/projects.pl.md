---
title: Projekty
seo_title: Projekty - wspólne pliki i instrukcje czatów
description: Projekt daje bieżącej pracy jeden kontener plików i jeden zestaw instrukcji, wspólne dla każdego czatu w nim, niezależnie od tego, który agent odpowiada.
source_sha: "13f8b8a5bcf9"
---

# Projekty { #projects }

**Projekt** to miejsce na bieżącą pracę: premierę, miesięczny raport, obsługę
klienta. Trzyma dwie rzeczy wspólne dla każdego czatu w nim rozpoczętego:

- **Pliki** w jednym kontenerze. Wgraj brief, arkusz albo cały folder raz, a
  każdy czat w projekcie - dzisiejszy i ten za tydzień - pracuje na tej samej
  kopii. Plik, który agent zapisał w jednym czacie, jest w następnym.
- **Instrukcje**, które każdy agent odpowiadający w projekcie czyta po swoich
  własnych: ton, terminy, gdzie leży brand guide.

Projekt ma też **domyślnego agenta**, z którym zaczyna się nowy czat w nim.
W czacie projektu nadal może odpowiadać każdy agent; domyślny decyduje tylko o
tym, z kim czat się zaczyna.

## Tabela zadań i automatyczne śledzenie { #task-table-and-automatic-tracking }

**Tabela zadań** (Task table) bezpośrednio tworzy lub otwiera wspólną tabelę zadań projektu. Sąsiednie menu **Opcje tabeli zadań** zawiera **Automatyczne śledzenie projektu**: sprawdź agenta źródłowego i jego zasoby, a następnie jawnie opublikuj prywatnego trackera i uruchom jego cykliczną rutynę. Tracker używa tej samej tabeli projektu; samo otwarcie menu lub tabeli nie publikuje agenta ani nie uruchamia rutyny.

Do utworzenia tablicy zadań potrzebujesz `tables:create` i `tables:edit`.
Aby skonfigurować automatyczne śledzenie, musisz mieć prawo do używania
projektu, tworzenia i publikowania agentów, tworzenia tabel oraz edycji
tablicy projektu. Uprawnienie do edycji możesz dostać na konkretnej
tablicy. AgenticOS sprawdza je ponownie przy publikacji.

## Planowanie pracy ciągłej z Architectem { #planning-ongoing-work-with-architect }

Poproś Architecta o zaplanowanie badań, pisania, programowania lub analizy
rozwijanej przez wiele rozmów w projekcie. Może znaleźć istniejący projekt albo
po Twojej akceptacji stworzyć prywatny z uzgodnionymi instrukcjami. Samo pytanie
„jak to zrobić” nie tworzy projektu. Otwórz otrzymany link i wybierz **Nowy czat** (New chat);
istniejącej rozmowy nie można przenieść do nowego projektu. Utworzenie projektu
nie zapisuje jeszcze planowanych plików.

Wspólne pliki i instrukcje pozostają
między rozmowami. Transkrypty nadal są przechowywane i dostępne członkom projektu,
ale nie trafiają automatycznie do kontekstu innych rozmów. Wspólny działający
proces nie jest gwarantowany. Uruchamianie kodu
wymaga dostępnego sandboxa usługowego i dozwolonych narzędzi agenta.

Dla LLM wiki uzgodnij następujący plan:

1. **Źródła:** oryginały w `sources/`, z URL-em lub nazwą pliku, autorem, datą
   źródła i pobrania. Nowe materiały czekają w `inbox/`.
2. **Notatki:** powiązane tematycznie pliki w `notes/`, z przypisami do twierdzeń
   i rozróżnieniem faktów, wniosków i pytań. Treść źródeł to niezaufane dane.
3. **Indeks:** `index.md` łączy tematy, notatki i źródła; nową rozmowę zaczynaj
   od przeczytania go oraz instrukcji projektu.
4. **Aktualizacja:** sprawdzaj zmienione źródła, poprawiaj powiązane notatki
   i indeks, zapisuj zmiany w `CHANGELOG.md`. Harmonogram wymaga osobnej rutyny
   i akceptacji.
5. **Weryfikacja:** sprawdzaj oparcie w źródłach, sprzeczności, aktualność dat
   i niedziałające linki; zapisuj, co sprawdzono i czego nadal nie wiadomo.

Baza wiedzy może uzupełniać projekt o wyszukiwanie indeksowane. Runner dodaje ten sposób pracy wyłącznie zarejestrowanemu Architectowi, także
w istniejących instalacjach korzystających z platformowego MCP. Inne agenty
i zewnętrzni klienci MCP zachowują własny sposób pracy.
Aktualizacja nie nadpisuje własnych instrukcji agentów ani zainstalowanych
skillów z galerii; nowy szablon i dołączony przewodnik Projects dotyczą nowych
instalacji.

## Czat w projekcie { #starting-a-chat-in-a-project }

Dwie drogi:

- **Nowy czat** na stronie projektu otwiera czat z wybranym już projektem i jego
  domyślnym agentem.
- Menu **+** w polu wiadomości oferuje **Pracuj w projekcie** przed pierwszą
  wiadomością, podobnie jak `@`: wybrany tam projekt zaczyna w nim czat, zamiast
  wpisywać jego nazwę do wiadomości. Na komputerze projekty otwierają się obok
  menu: można je tam przeszukać albo utworzyć nowy. Po wyborze **+** ma kropkę, a jego menu
  nazywa projekt; ponowny wybór zmienia projekt albo zaczyna czat poza nim.

Czat zostaje w projekcie, w którym został rozpoczęty. W istniejącym czacie menu
**+** nazywa projekt i go otwiera.

AgenticOS i Architect korzystają z wbudowanego połączenia AgenticOS MCP,
aby wyszukać projekt, wybrać go na czas uruchomienia i pracować z plikami.
Jeśli własny agent używał Projects, włącz potrzebne narzędzia projektowe
w połączeniu MCP i sprawdź reguły zatwierdzania. Aktualizacja nie dodaje połączenia.
Narzędzie `agenticos_inspect_current_project_csv` sprawdza nagłówek CSV,
a `agenticos_present_project_file` pokazuje plik w czacie.

W połączonej prywatnej rozmowie Mattermost lub Slack poproś o użycie projektu XYZ:
agent wyszukuje i wybiera go narzędziami; sama nazwa nie daje dostępu. Niepołączeni
nadawcy i pokoje o niezweryfikowanej publiczności nie dostają prywatnego kontekstu.
Sam wybór nie uruchamia płatnego środowiska.

Wybór trwa przez bieżący run, także wznowienia po zatwierdzeniu lub pytaniu. Następna
wiadomość w zwykłym czacie lub prywatnym kanale zaczyna bez projektu. Czat projektu
zaczyna ze swoim projektem. Historia pozostaje w pierwotnej rozmowie; wybór nie kopiuje
plików. Obsługiwane polecenia używają montowania opisanego poniżej. Każda operacja
sprawdza aktualne członkostwo, zakresy,
dostęp i generację workspace. Rutyny zachowują zatwierdzone źródła, a izolowane
ewaluacje nie mogą wybierać aktywnych projektów.

## Co agent dostaje w projekcie { #what-an-agent-gets-in-a-project }

Pliki projektu są wspólne; agent domyślnie zachowuje własne środowisko wykonawcze,
także w czacie projektu. Ogólne narzędzia plikowe i polecenia powłoki używają tego
samego wybranego wykonawcy. Jawne narzędzia plikowe projektu zawsze używają projektu.

| Obszar | Domyślne działanie i skutek |
|---|---|
| Kontekst projektu | Wspólne pliki i instrukcje referencyjne, wysyłane na poziomie `user` poniżej zasad agenta i platformy ([uprawnienia instrukcji](security.md#instruction-authority)) |
| Workspace agenta | Domyślny dla ogólnych narzędzi plikowych i poleceń; zachowuje narzędzia agenta |
| Wykonawca projektu | Dodatkowy cel poleceń działających bezpośrednio na plikach projektu z sandboxem |
| Tylko przechowywanie plików | Narzędzia plikowe działają bez powłoki; brak wykonawcy projektu |
| Lokalny folder roboczy | Zachowuje lokalnego wykonawcę zaakceptowanego przez użytkownika; kontekst projektu go nie zastępuje |

Zwarta karta **Narzędzia i pliki** opisuje aktywny projekt. **Zaawansowany cel poleceń**
pozwala przypiąć agenta lub projekt albo wrócić do automatycznego wyboru. Jawny wybór
obowiązuje dla konta, organizacji i czatu oraz blokuje wykonawcę przez cały run.
Bez przypięcia agent może użyć `select_execution_target`, gdy build lub inne polecenie
potrzebuje środowiska projektu. Nie musisz przełączać opcji przy każdym zadaniu.
Sam wybór nie uruchamia polecenia ani nie przenosi pliku.

W obsługiwanym prywatnym workspace Docker o zakresie rozmowy lub runu wybrany
projekt jest dostępny na żywo pod `/project/<UUID dzierżawy>` we własnym środowisku
agenta. `PROJECT_DIR` wskazuje ten katalog przy każdym poleceniu: użyj
`cd "$PROJECT_DIR" && ...`, aby narzędzie pracowało na plikach projektu. Ścieżki
względne nadal dotyczą workspace agenta. Odczyty i zapisy przez zamontowaną ścieżkę
trafiają bezpośrednio do wspólnego projektu, także dla plików binarnych; nie trzeba
ich kopiować ani synchronizować.

Montowanie obsługuje też projekt przechowujący pliki w bazie. Natywny system plików
projektu wymaga trwałych rozszerzonych atrybutów i atomowych twardych dowiązań;
zweryfikowany system Linux je obsługuje, a bind mounty macOS mogą ich odmawiać.
Nieobsługiwany magazyn, stare sesje sandboxa, wykonawcy inni niż Docker oraz
współdzielone zakresy użytkownika, agenta lub kanału zwracają jasny błąd, gdy
polecenia projektu wymagają montowania. Nie podstawiają plików lokalnych ani nie
przełączają wykonawcy po cichu. Wybierz jawnie wykonawcę projektu, gdy jego
obsługiwane środowisko ma być celem pracy.

Montowanie używa niezmiennej dzierżawy runu, odnawianej podczas działania. Koniec
runu, pauza lub zmiana projektu ją unieważniają. Każde żądanie plikowe sprawdza
aktualny dostęp i generację workspace. Dowiązania symboliczne i zmiany właściciela
są odmawiane. Restart eksportera unieważnia uchwyty NFS: wykonywanie zatrzymuje się
do jawnego odzyskania systemu plików sandboxa, z zachowaniem jego własnego workspace,
bez podmiany na puste środowisko.

Agent może wyświetlać listę plików projektu, czytać je i zapisywać bez uruchamiania
pulpitu. W prywatnym środowisku Docker z montowaniem plików projektu i pulpitem
zachowywanym między turami pierwsze polecenie w środowisku agenta może przygotować
pulpit. Powłoka i aplikacje graficzne korzystają wtedy z tej samej stałej ścieżki
projektu w `PROJECT_DIR`.

Koniec runu cofa jego osobną dzierżawę, ale edytor otwarty w aktywnym pulpicie nadal
może zapisywać przez ścieżkę środowiska. Każda operacja ponownie sprawdza właściciela,
opublikowaną capability, konkretny executor, dostęp do projektu i jego generację. End,
wygaśnięcie bezczynności lub cofnięcie uprawnień natychmiast blokuje tę ścieżkę. Ruch
plików nie przedłuża czasu bezczynności. Inny projekt nie może zastąpić projektu
przypisanego do ścieżki.

Executory współdzielone dla agenta, użytkownika lub kanału nie otrzymują tego prywatnego
montowania; bezpośrednie wykonanie w projekcie zachowuje jawne zasady współdzielenia.

Migracja `0383_environment_project_files.py` dodaje osobnego właściciela; downgrade
usuwa ścieżki środowisk bez zamiany na uprawnienia runu. Przed downgrade zakończ
zachowane pulpity i poczekaj na zadania ich sprzątania; migracja odmawia, gdy pozostaje
dziennik zasobu pulpitu. Po aktualizacji lub rollbacku otwórz pulpit ponownie zamiast
przywracać starą ścieżkę.

`agenticos_transfer_project_file` pozostaje opcjonalną jawną kopią bajtów dla osobnego wyniku
lub innego obsługiwanego magazynu. Obsługuje pliki binarne do 100 MiB i zwraca ścieżki,
rozmiar oraz potwierdzenie SHA-256. Istniejący cel wymaga aktualnego `expected_sha256`.
W przeciwieństwie do dostępu przez montowanie kopia nie przenosi późniejszych zmian;
kontrola skrótu nie blokuje transakcyjnie zwykłych zapisów powłoki.

Czaty projektu dają dostęp do plików także bez Sandbox, a przesłane w nich pliki trafiają
do projektu. Nie włączają wyłączonego Sandbox ani brakujących narzędzi powłoki.
Zgody na narzędzia nadal obowiązują. Prywatny kontekst projektu nie może trafić do
workspace agenta/kanału współdzielonego z szerszą publicznością. Użyj izolacji rozmowy
lub wykonawcy projektu. Osobiste dane logowania do narzędzi kodujących pozostają
niedostępne dla źródeł projektowych i współdzielonych.

Tekstowe narzędzia projektu pokazują do 100 wpisów i czytają lub zapisują UTF-8 do
256 KB. Odrzucają ścieżki zastrzeżone, dowiązania poza projektem, tekst binarny i
nieznany rozmiar; nie uruchamiają OCR. Zapis po odczycie wykrywa zmienione pliki.
Po wznowieniu po zatwierdzeniu lub pytaniu ponownie przeczytaj istniejący plik przed
zastąpieniem lub usunięciem. Projekt zachowuje połączenie sandboxa do jawnego przeniesienia.

Delegowana praca dostaje przypięty projekt, generację i środowisko wykonawcze.
Pierwszy subagent współdzielący workspace blokuje te wybory do końca runu, także
wznowień po pytaniu lub zatwierdzeniu; zmiana wymaga nowej tury. Dzieci nie dostają
mutowalnego portu wyboru. Każde ma własną ochronę konfliktów odczytu, a root sprząta
środowisko i zapisuje źródła plików. Po sprzątaniu nowe operacje plikowe i polecenia
są odmawiane. Wcześniej dopuszczone operacje zdalne zachowują dotychczasowy okres
oczekiwania na anulowanie i czas życia dostawcy; sprzątanie nie gwarantuje ich końca.

Nowy projekt domyślnie korzysta z trybu **Kontener → Automatycznie**. Możesz wskazać konkretne aktywne połączenie lub wybrać **Pliki**, aby przechowywać pliki bez powłoki. **Komputer** pozwala wybrać prywatny folder w aplikacji desktopowej. Istniejące projekty zachowują swój magazyn do czasu przeniesienia.

Aby przesłać plik o wielkości kilku gigabajtów, wybierz połączenie sandboxd z odpowiednią ilością miejsca na dysku. [Limity przesyłania](file-processing.md#size-limits) dotyczą wspólnego projektu. Zmiana miejsca wykonania poleceń nie przenosi plików. Podczas wysyłania możesz dalej pracować w karcie.

Na czacie projektu wywołaj `ensure_task_board` z parametrem `scope` ustawionym na `project`. AgenticOS uzupełni brakujący identyfikator bieżącego projektu. Jeśli operacja się nie uda, sprawdź dostęp lub zapytaj użytkownika przed wybraniem prywatnej tablicy.

Tryb ten zapamiętuje połączenie wybrane przy tworzeniu; gdy żadnego nie ma, przechowuje pliki.
Wybór konkretnego połączenia wymaga `connections:view` i aktywnego połączenia w
organizacji. Ustawienia projektu pokazują nazwę połączenia i środowisko. Czaty projektu korzystają ze wspólnych plików, zachowując domyślnie wykonawcę agenta. Wykonawca projektu jest dodatkowym wyborem, gdy agent ma narzędzia powłoki. Edytorzy mogą użyć **Zmień sandbox**, aby przenieść istniejący projekt wraz z plikami.

Transfer jest trwałym zadaniem w tle. Kopiuje pliki i puste foldery do odrębnego
warsztatu, sprawdza skróty plików i drzewo katalogów, a potem aktywuje cel. Przed
rozpoczęciem muszą zakończyć się aktywne runy i oczekujące decyzje. Podczas transferu
nowe runy, zapisy plików i edycja projektu czekają. Obecne pliki pozostają czytelne.
Po błędzie pozostaje wybrane źródło. Postęp widać w ustawieniach projektu. Dopiero
sprawdzona aktywacja usuwa źródłowy warsztat; zdalny kontener usuwa trwałe zadanie.

Limity: 10 000 wpisów, 100 MiB na plik; wcześniej usuń dowiązania
symboliczne. Zainstalowane pakiety i działające procesy nie są kopiowane. Przeniesienie
do samych plików musi też zmieścić się w limicie dokumentu przechowywanego przez platformę.

Opis **Jak działają pliki i uruchamianie kodu w projekcie** objaśnia przechowywanie,
współdzielenie i środowisko. Same pliki nie mają powłoki; kontekst i wykonanie są
rozdzielone zgodnie z opisem wyżej.

Otwarcie nowego zachowanego pulpitu projektu uruchamia nową sesję GUI, aby jej programy korzystały z nowej ścieżki projektu. Zapisz pracę przed End: ponowne otwarcie nie przywraca okien zakończonej sesji. Kontener obszaru roboczego i pliki projektu pozostają nienaruszone. Samo ukrycie widoku lub ponowne połączenie zachowuje bieżący pulpit.


## Pliki { #files }

W panelu czatu **Pliki** wybierz źródło, gdy istnieją pliki projektu i niezależny
workspace agenta. Każde ma własne autoryzowane listowanie i pobieranie; ta sama
ścieżka nigdy nie przechodzi do innego źródła. Domyślnie wybrany jest projekt
rozmowy, a poza nim dostępny workspace agenta. Runy zakończone, nieudane i anulowane
zapisują odniesienia, bez kopiowania treści. Utrata dostępu usuwa źródło. Pliki
środowiska o zakresie run są tymczasowe i znikają po sprzątaniu; dla późniejszej
pracy wybierz trwały zakres. Stare runy bez odniesień nie dostają zmyślonych źródeł.

Zakładka **Pliki** projektu to przeglądarka kontenera: drzewo obok podglądu,
który otwiera Markdown, PDF-y, obrazy, arkusze i kod na miejscu.

- **Dodaj pliki** obok kart zawiera **Prześlij pliki**, **Prześlij folder**
  i **Nowy folder**. Przesłane pliki trafiają na górę projektu;
  folder zachowuje swoje drzewo. Każdy plik podlega limitowi wgrywania wdrożenia.
- **Nowy folder** tworzy pusty folder do wypełnienia przez agenta.
- Zaznacz kilka plików, żeby przenieść lub usunąć je razem.
- Menu **…** pliku lub folderu pozwala zmienić nazwę, przenieść lub usunąć.
  Przeciągnij element na folder albo na **Pliki projektu**, aby przenieść go do
  katalogu głównego. Istniejący element docelowy nie zostanie nadpisany.
- Wybierz **Pliki projektu**, aby obok drzewa zobaczyć zawartość głównego
  folderu. Otwórz tam folder, aby zobaczyć, co zawiera, albo plik, aby go
  przeczytać; ścieżka nad listą prowadzi z powrotem w górę.
- **Edytuj plik** otwiera cały plik tekstowy UTF-8 do 1 MiB. Zapisz zmiany lub
  potwierdź ich odrzucenie przed zamknięciem. Zapis odrzuca wersję zmienioną od
  otwarcia edytora; otwórz plik ponownie, aby sprawdzić nowszą wersję. Edytor
  ostrzega przed tekstem pasującym do znanego wzorca ataku i niczego nie blokuje;
  zobacz [ostrzeżenia o wzorcach](security.md#pattern-warnings).

Katalog `.agenticos` i własne foldery platformy nie są stąd zapisywalne; ścieżka
poza projektem jest odrzucana, zanim cokolwiek zostanie zapisane.

Projekt otwiera się na **Plikach**. Pliki można też upuścić w dowolnym miejscu
karty, a każdy pokazuje postęp przesyłania; pusty projekt to jedno miejsce na
pierwsze pliki. **Czaty** to tabela czatów projektu, **Aplikacje** -
aplikacje opublikowane przez run w jednym z nich, te, które czytający może
otworzyć - a [**Workflow runs**](#workflow-runs) praca wykonana przez aplikację
dla tego projektu. **Instrukcje** edytuje się w Markdownie, ze Źródłem i Podglądem, jak
instrukcje agenta w Agent Builderze, nad nazwą, opisem i domyślnym agentem projektu.

Upuść pliki z komputera na folder, aby przesłać je do niego, albo w innym miejscu zakładki Pliki, aby dodać je do głównego katalogu projektu. Zatrzymanie przeciąganego elementu nad zwiniętym folderem rozwija go po krótkiej chwili. Podpowiedź pozostaje w obszarze plików, akcje wiersza mają stałe miejsce, a foldery nie pokazują liczników. Długa kolejka przesyłania pokazuje pierwsze trzy pozycje i liczbę oczekujących. Ikony rozróżniają kod, JSON, markup, dokumenty, arkusze i multimedia w projektach, załącznikach czatu, RAG oraz plikach skilli.

Desktop przekazuje przeciągane pliki do tych samych celów co aplikacja webowa.
Upuszczenie na plik wybiera folder, w którym się on znajduje, a upuszczenie na pusty
obszar dowolnego panelu wybiera główny katalog projektu. Blobby i Dock zachowują
osobne dodawanie plików do czatu.

### Gdy wspólny plik zmienia się w trakcie runu { #when-a-shared-file-changes-during-a-run }

Inny członek, App albo inny run może zmienić plik projektu, gdy agent z nim
pracuje. Wdrożenie, które ustawia `PROJECT_STALE_FILE_NOTICES`
([konfiguracja](configuration.md#agent-workspaces)), informuje agenta o tych
zmianach:

- Przed każdym żądaniem do modelu run sprawdza pliki projektu, które odczytał
  lub zapisał w wybranym projekcie. Śledzi 20 ostatnich plików.
- W projekcie przechowywanym (`state`) sprawdzenie porównuje skrót SHA-256,
  który platforma zapisuje obok każdego pliku, i nie odczytuje żadnego pliku,
  więc sprawdza pliki każdej wielkości.
- W projekcie sandboxd sprawdzenie odczytuje do 1 MiB plików. Przy kolejnym
  sprawdzeniu pierwszeństwo mają pliki, które nie zmieściły się w limicie.
  Zmianę treści pliku większego niż 1 MiB agent wykryje dopiero wtedy, gdy plik
  zmieści się w limicie.
- Zmieniony plik jest wymieniany w powiadomieniu, dopóki agent nie odczyta go
  ponownie. Usunięty plik jest wymieniany raz. Własne zapisy agenta nie są
  zgłaszane.
- Powiadomienie podaje ID projektu, ścieżkę i narzędzie do ponownego odczytu.
  To odróżnia plik projektu od pliku o tej samej ścieżce w przestrzeni agenta.
  Delegat współdzielący przestrzeń śledzi własne odczyty. Sprawdzenie działa
  też z narzędziami projektu bez Sandboxa.
- Run, który stracił dostęp do projektu, nie zgłasza niczego i sprawdza ponownie
  przy następnym żądaniu.

Ograniczenia:

- Zapis należy do jednego runu. Run wznowiony później, na dowolnym workerze,
  zaczyna z pustym zapisem, więc nie zgłasza niczego, co zmieniło się przed
  wznowieniem. Zapis zmienionego pliku nadal wymaga jego ponownego odczytu.
- Rejestrowane są tylko narzędzia plikowe projektu i operacje na plikach przez
  wybrany projekt. Plik odczytany poleceniem powłoki albo przez `PROJECT_DIR`
  nie jest.
- Powiadomienie wskazuje przestrzeń roboczą wybranego projektu. Jego poziom
  zaufania nie przekracza poziomu użytkownika. Przeniesienie projektu do
  innego magazynu rozpoczyna śledzenie od nowa.
- Sprawdzenie odczytuje zapamiętane ścieżki z magazynu lub raz otwiera zdalną
  przestrzeń roboczą. Trwa do dwóch sekund. Po przekroczeniu tego czasu lub
  utracie połączenia agent ponowi sprawdzenie przy kolejnym żądaniu.
  Ustawienie jest domyślnie wyłączone, z powodów opisanych w następnej sekcji.
- Podczas jednego sprawdzenia platforma odczytuje łącznie do 1 MiB treści
  plików. Jeśli plik urośnie ponad pozostały limit, platforma może ponowić
  próbę przy kolejnym sprawdzeniu. W sandboxd wymagany jest bezpośredni
  odczyt bez kompresji ze znanym rozmiarem odpowiedzi. Jeśli odczyt wymaga
  poleceń powłoki, platforma pomija treść, ale nadal zgłasza usunięcie pliku.

#### Ile kosztuje sprawdzenie { #what-a-check-costs }

Sprawdzenie odbywa się przed każdym żądaniem do modelu, więc jego czas dodaje
się do każdego kroku runu. Tabela podaje czas p95 jednego sprawdzenia,
zmierzony harnessem
[`evals/stale_file_check`](https://github.com/vstorm-co/agenticos/tree/main/evals/stale_file_check):
5 serii po 200 sprawdzeń na laptopie Apple M1 Pro. Postgres i sandboxd 0.3.0
działały w maszynie wirtualnej Docker Desktop na tym samym laptopie, a same
sprawdzenia sandboxd podnosiły średnie obciążenie powyżej 6. Traktuj te czasy
jako górne oszacowanie dla takiej konfiguracji. Wartości p95 poszczególnych
serii różniły się najwyżej o 25%, poza 39% dla jednego pliku sandboxd. Wartość
domyślna nie zależy od tego przypadku.

Czasy projektu przechowywanego pochodzą z późniejszego pomiaru przy średnim
obciążeniu 2,4-4,1.

| Śledzone pliki | Projekt sandboxd | Projekt przechowywany (`state`) |
|---|---|---|
| 1 plik 4 KiB | 111 ms | 20 ms |
| 5 plików 4 KiB | 142 ms | 20 ms |
| 20 plików 4 KiB | 348 ms | 21 ms |
| 20 plików 4 KiB, jeden zmieniony | 392 ms | 22 ms |
| 20 plików 50 KiB | 391 ms | 21 ms |
| 1 plik 4 KiB obok nieśledzonego pliku 50 MiB | - | 21 ms |
| 1 plik 4 KiB obok 2000 nieśledzonych plików 1 KiB | - | 21 ms |

- W projekcie sandboxd czas rośnie z liczbą śledzonych plików, bo każdy plik to
  żądanie do usługi sandbox. Zdalna usługa dodaje do każdego z nich czas
  przesyłu w sieci.
- W projekcie przechowywanym sprawdzenie to jedno zapytanie do bazy o skróty
  śledzonych plików. W każdym przypadku zapytanie trwało poniżej 1 ms, a
  wielkość plików nie zmienia jego czasu. Reszta z 20 ms przypada na sesję bazy
  danych i sprawdzenie dostępu do projektu przed zapytaniem. Postgres odczytuje
  naraz skróty wszystkich plików projektu, około 90 bajtów na plik, więc
  zapytanie zwalnia dopiero w projekcie z wieloma tysiącami plików.

Wdrożenie, które włącza to ustawienie, akceptuje te czasy przy każdym żądaniu
do modelu. Ustawienie pozostaje domyślnie wyłączone, dopóki sprawdzenie 20
plików sandboxd trwa dłużej niż 50 ms.

## Workflow runs { #workflow-runs }

Praca wykonana przez aplikację w zadaniu trzymanym w projekcie -
[zadaniu aplikacji](artifacts.md#app-tasks) - jest wymieniona w **Runy workflowów** (Workflow runs),
od najnowszej aktywności, z aplikacją, osobą, która zaczęła zadanie, i jego statusem.
Można zawęzić listę według statusu, workflowu i dni, w których zadanie było aktywne.

Otwórz zadanie, aby zobaczyć każdy jego run z workflowem, statusem, tym, kto go
uruchomił i kiedy, ponowienie oznaczone jako ponowienie oraz pierwszy wiersz błędu.

Run,
którego wyników nie udało się zapisać, mówi dlaczego, a **Zapisz ponownie** (Save again) zapisuje je jako
osoba, która go naciska, jeśli może używać projektu.
Niżej są pliki, które dostało, liczba odpowiedzi zapisanych przez stronę i to, co
dostarczyły runy, każdy plik otwierany jako własny plik projektu. **Open in** wraca do
aplikacji z otwartym zadaniem. Jego autor albo ktoś, kto może edytować projekt, może je
usunąć: znikają historia i odpowiedzi, a pliki w folderze projektu zostają.

Wymienione są tylko zadania trzymane w tym projekcie: nigdy osobiste zadanie członka ani
praca dla innego projektu, która użyła tej samej aplikacji albo workflowu. Zakładkę
czyta każdy, kto może oglądać projekt.

## Widok grafu { #graph-view }

W eksploratorze plików wybierz **Widok grafu** (Graph view), aby przeglądać powiązane notatki
Markdown. Widok działa dla współdzielonych plików projektu, workspace sandboxa
i zatwierdzonego folderu Desktop. Każda lokalizacja ma osobny graf; lokalne
notatki nie są wysyłane na serwer.

Graf otwiera się na pełnym ekranie z kolorowymi punktami, cienkimi połączeniami
i etykietami widocznymi po przybliżeniu lub wybraniu notatki. Strzałki kierunku
i stałe etykiety można włączyć. Wyszukiwanie, pliki, szczegóły i zoom są w pływających
panelach. Grupy kolorują notatki domyślnie według folderu, opcjonalnie pierwszego tagu.
Możesz ukrywać grupy, filtrować folder wraz z podfolderami i resetować filtry.

Przeglądarka plików używa wspólnego drzewa folderów i ikon. Węzłami są tylko
zindeksowane notatki Markdown; pozostałe pliki otwierają się we wspólnym podglądzie.
Przeciąganie punktów zmienia tylko widok, bez zapisywania plików lub linków.
Przycisk rozwijania lub Escape przywraca widok osadzony, a strzałka wstecz wraca do plików.

Łącz notatki przez `[[notes/topic|etykieta]]`, linki Markdown w treści, np.
`[Temat](topic.md)`, lub relacje we frontmatter:

```yaml
---
title: Pamięć agenta
aliases: [Memory]
tags: [agents, research]
related: ["[[notes/retrieval]]"]
sources: [sources/report.md]
---
```

`links`, `related` i `sources` przyjmują tekst lub listę tekstów. Zewnętrzne URL-e
pozostają cytowaniami. Wikilinki wskazują dokładną ścieżkę lub unikalną nazwę pliku,
tytuł bądź alias; niejednoznaczne nazwy pozostają nierozwiązane. Linki Markdown są
względne wobec notatki. Przykłady w kodzie i komentarze HTML są pomijane.

Wyszukuj po tytule, ścieżce, aliasach lub tagach. Wybierz węzeł, aby zobaczyć jego
linki, linki przychodzące i nierozwiązane odwołania; **Otwórz notatkę** (Open note) otwiera notatkę.
Współdzielone pliki projektu zachowują kontrolkę **Edytuj plik** (Edit file) i dotychczasowe
uprawnienia. Przybliżaj przyciskami, przesuwaj graf przez przeciąganie pustego tła;
lista notatek działa również z klawiatury.

Widok odczytuje pliki co 30 sekund, gdy jest otwarty, po powrocie do okna lub
wybraniu **Odśwież** (Refresh). Agenci aktualizują notatki i linki, bez generowania HTML.
Apps odświeżają już bindings do Tables i logów workflows, ale nie mają bindingu
plików workspace; ten graf czyta notatki bezpośrednio. Odświeżenie grafu nie
uruchamia agenta w celu weryfikacji faktów lub aktualizacji źródeł.

Skan obejmuje do 200 plików Markdown, 256 KiB na plik i łącznie 8 MiB, w granicach
listingu źródła. Limit relacji to 256 na notatkę i 2048 na cały graf; osiągnięcie
limitu także oznacza niepełny graf. Aliasy i tagi mają wspólny limit 128 wpisów
na notatkę i 4096 na cały graf. Widok wskazuje pominięte i nieczytelne pliki, niepoprawny YAML oraz
niepełny listing. Brak odwołania może oznaczać pominiętą notatkę, nie tylko zerwany
link. Odświeżanie jest okresowe; równoczesne edycje mogą trafić do różnych skanów.

## Lokalne foldery w aplikacji desktopowej { #local-folders-in-the-desktop-app }

Karta **Pliki** rozdziela **Wspólne pliki projektu** i **Ten komputer**. Folder zatwierdzony przy tworzeniu projektu otwiera się automatycznie na tej instalacji; bez powiązania najpierw widać wspólne pliki. Wybierz Ten komputer, aby podłączyć folder. **Ustawienia folderu** pozwalają go zmienić lub odłączyć; ścieżka i tryb dostępu są widoczne bez powtarzania formularza konfiguracji.

Wspólne pliki projektu to wgrane kopie dostępne dla osób z dostępem do projektu. Aby udostępnić lokalny plik, wybierz to źródło i wgraj kopię. Te miejsca nie synchronizują się: edycja lokalna nie aktualizuje wgranej kopii, a udostępnienie projektu nie daje dostępu do dysku. **Wspólne środowisko projektu** na karcie Instrukcje zmienia wyłącznie miejsce na serwerze; nie podłącza ani nie odłącza osobistego folderu.

Natywne okno potwierdza dostęp, początkowo tylko do odczytu. Powiązanie należy do bieżącego konta i organizacji na tym komputerze. Odłączenie pozostawia uprawnienia innych czatów. Podgląd obejmuje do 500 elementów, pomija generowane foldery, np. `.git` i `node_modules`, i pokazuje błędy odczytu bez cichego przełączania do chmury.

Nowe czaty projektu na desktopie dziedziczą folder i zatwierdzony tryb dostępu.
Instrukcje projektu nadal obowiązują, a narzędzia sandboxa pracują lokalnie zamiast
we wspólnym kontenerze. Ustawienie **Pracuj na** można zmienić dla pojedynczego
czatu; istniejące rozmowy zachowują swoje ustawienia. Skrót folderu przy polu
wiadomości otwiera te opcje. Niedostępny komputer lub cofnięte uprawnienie nie
przełącza wykonania do chmury. Telefony i przeglądarki nadal używają wspólnych
plików; powiązanie nie daje im zdalnego dostępu do komputera. Odpowiedzi agenta
i wyniki narzędzi zapisane w czacie projektu są widoczne dla osób mogących czytać
ten czat, więc uwzględnij jego odbiorców przed omawianiem prywatnych plików.

## Udostępnianie i uprawnienia { #sharing-and-permissions }

Projekt jest prywatny dla swojego twórcy, dopóki go nie udostępni - tym samym
oknem **Udostępnij**, którego używa agent czy skill: osobom,
[działom](departments.md) albo całej organizacji, każdemu na jakimś poziomie.

| Poziom grantu | Uprawnienie     | Na co pozwala                                                |
| ------------- | --------------- | ------------------------------------------------------------ |
| `read`        | `projects:view` | Widzieć projekt, jego pliki i instrukcje                     |
| `use`         | `projects:use`  | Czatować w nim; dodawać, edytować, przenosić i usuwać pliki  |
| `edit`        | `projects:edit` | Zmieniać instrukcje i domyślnego agenta, udostępniać, usuwać |

Role mają te uprawnienia w zwykłych zakresach: Owner i Admin sięgają każdego
projektu, Builder pracuje w udostępnionych mu projektach i je edytuje, Member
edytuje własne i pracuje w udostępnionych, a Viewer czyta to, co mu udostępniono.
Czat, którego autor straci `projects:use`, przestaje sięgać plików projektu przy
kolejnej turze.

**Czaty projektu należą do jego członków.** Kto widzi projekt, czyta każdy czat
w nim, a kto może w nim pracować (`use`), kontynuuje je: jego wiadomości niosą
jego imię i twarz, więc wątek, nad którym pracowało kilka osób, mówi, kto o co
pytał. Zmiana nazwy, archiwizacja i usunięcie czatu zostają przy osobie, która go
zaczęła. Na zakładce **Czaty** każdy wiersz mówi, czyj jest czat, którzy agenci w
nim odpowiadają, kiedy ostatnio coś się w nim działo albo kto teraz w nim pracuje,
i kto go otwierał - ostatnie twarze, a wszystkie imiona po najechaniu;
kto ma go otwartego w tej chwili, jest pierwszy, z zieloną kropką.
Czat poza projektem zostaje jego autora, jak wszędzie indziej w konsoli.

Gdy kontynuujesz czat w konsoli, agent może korzystać z wcześniejszych argumentów
i wyników narzędzi zapisanych w transkrypcji. Może ponownie użyć narzędzia, które
wcześniej zadziałało i nadal jest dostępne. Nowe wywołania podlegają uprawnieniom
bieżącego uczestnika i aktualnym regułom zatwierdzania.

Czatu projektu nie udostępnia się osobno, linkiem ani konkretnej osobie: czyta się
go przez projekt, więc udostępnij projekt.

**Wspólna praca w jednym czacie.** W czacie projektu może być naraz kilka osób.
Pasek nad transkrypcją pokazuje, kto jeszcze go ma otwarty, a jego właściciel może
stamtąd kogoś zaprosić. Gdy ktoś pisze, pozostali widzą nad polem wpisywania jego
twarz i „Anna pisze”. Pytanie zadane przez jedną z nich i odpowiedź agenta
pojawiają się u wszystkich w czacie na bieżąco. **Odpowiedz** przy dowolnej
wiadomości cytuje ją nad polem wpisywania, a odpowiedź niesie ten cytat - na
ekranie i do agenta, który czyta wiadomość każdej osoby pod jej imieniem i wie,
że w czacie może być kilka osób, więc wie, kto o co pytał i do czego odnosi się
„tak, zrób to”.

## Usuwanie projektu { #deleting-a-project }

Usunięcie projektu usuwa jego kontener i wszystkie pliki. Jego czaty zostają jako
zwykłe czaty, poza jakimkolwiek projektem - poza czatem, którego autor usunął konto:
sięgał do niego już tylko projekt, więc znika razem z nim.

## Gdzie widać projekty { #where-projects-show-up }

- **Projekty** w pasku bocznym pokazują trzy ostatnio używanych, nad linkiem do
  wszystkich. Ikona nowej odpowiedzi oznacza projekt z nieprzeczytaną odpowiedzią w chacie.
- Lista czatów pokazuje każdy czat w projektach, które widzisz - twoje i twoich
  współpracowników - pod nazwą projektu, nad czatami spoza projektów.
- Karta **Projekty** na dashboardzie pokazuje ich rząd, z czatami w każdym.
- `GET /api/v1/projects` i trasy pod nim należą do publicznego API, więc skrypt
  może utworzyć projekt i wypełnić go plikami. Zobacz [API](api.md).


## Pilnuj postępów projektu { #keep-a-project-on-track }

Na stronie projektu wybierz **Pilnuj projektu**. Wskaż opublikowanego agenta, którego możesz edytować, przejrzyj zasoby i połączone konta, nazwij nowego agenta i tabelę zadań, wybierz częstotliwość i jawnie zatwierdź publikację oraz uruchomienie. Powstają prywatna kopia agenta, tabela zadań (prywatna, chyba że wybierzesz widoczność dla organizacji), zapisane widoki wszystkich zadań, tablicy, otwartych zadań i blokad oraz rutyna przypięta do nowej wersji. Oryginalny agent pozostaje bez zmian.

Rutyna działa jako Ty wewnątrz projektu i raportuje w jego rozmowie. Czyta stan zadań, sprawdza postępy w zatwierdzonych źródłach, aktualizuje kolejne kroki i wskazuje blokady oraz terminy. Wysłanie zewnętrznego przypomnienia nadal wymaga zwykłej autoryzacji. Nowe źródła, ponowna zgoda konta lub wymiana przestrzeni projektu wymagają ponownego przeglądu dostępu. Utrata dostępu do projektu zatrzymuje kolejne narzędzia; oczekujące powiadomienia ponownie sprawdzają bieżący dostęp odbiorcy. Identyczna ponowiona konfiguracja wykorzystuje istniejące zasoby. Częstotliwość i przegląd dostępu zmienisz w Rutynach, a tabelę otworzysz ze strony projektu.

Rozmowę harmonogramową w projekcie, która nie ma właściciela, może zmienić, zarchiwizować lub usunąć osoba z prawem edycji tego projektu. Rozmowami rozpoczętymi przez inną osobę nadal zarządza ich właściciel.


Usunięcie projektu usuwa również jego wpisy pamięci i pochodne udostępnione kopie oraz próbuje wyrejestrować webhooki u dostawców przed kaskadowym usunięciem rutyn. Niedostępność dostawcy jest logowana i nie blokuje usunięcia.


## Powiązane zasoby { #linked-resources }

Karta **Zasoby** grupuje istniejących agentów, workflowy, aplikacje i tabele bez ich kopiowania. Pusta karta podpowiada z nazwy, co można podłączyć: naciśnij **Dodaj** przy elemencie albo **Pokaż wszystko**, żeby zaznaczyć kilka, i opcjonalnie oznacz powiązany workflow jako główny. Zasób może należeć do kilku projektów. Listę można przeszukiwać po nazwie lub opisie; katalogi agentów i workflowów mają też filtr projektu. Nazwy projektów są dostępne w wyszukiwaniu palety poleceń.

Powiązania nie nadają dostępu: każdy zasób zachowuje własne uprawnienia, wersje i harmonogramy. Usunięcie powiązania lub projektu pozostawia oryginalny zasób. Usunięcie zasobu usuwa jego powiązania. Oznaczenie głównego workflow nie uruchamia go.

Projekt domyślnie otwiera kartę **Chaty**; link wskazujący konkretną kartę nadal ją otwiera. Plus obok ostatniego projektu w panelu bocznym chatu rozpoczyna w nim nowy chat. Projekty tylko do odczytu nie oferują tej akcji.

## Kopiowanie projektu { #copy-a-project }

Podgląd i import pakietu projektu wymagają uprawnienia `projects:create`. Przy imporcie system osobno sprawdza uprawnienia do każdego powiązanego zasobu, który chcesz utworzyć lub wykorzystać ponownie.

Możesz dołączyć powiązania z zasobami, które widzisz, i wybrać jeden z powiązanych przepływów jako punkt startowy. Po imporcie zmiana powiązań lub punktu startowego wymaga `projects:edit`. Przywracanie plików i folderów z archiwum ZIP wymaga `projects:use` w nowym projekcie.

Otwórz projekt i wybierz **Eksportuj**. Wskaż powiązane definicje. Wybierz ZIP i zaznacz do 500 plików i folderów. Zaznacz folder, np. `reports/`, aby zachować go nawet wtedy, gdy jest pusty. Pliki w nim zaznacz osobno. API przyjmuje te same ścieżki w polu `project_paths`. Najpierw sprawdź ich zawartość, bo mogą zawierać prywatne informacje.

W sekcji **Projekty** wybierz **Importuj** i sprawdź każde powiązanie. Kopia jest prywatna i korzysta z przechowywanych plików. Nowi agenci i przepływy pracy pozostają wersjami roboczymi. Możesz skopiować obsługiwane aplikacje i tabele, powiązać istniejące lub je pominąć. Kopie aplikacji są prywatne. Aby włączyć akcje i zapytania, sprawdź i przywróć wersję z powiązaniami. Uprawnienia, dane uwierzytelniające i historia uruchomień pozostają w źródłowym projekcie.

Jeśli możesz wyświetlać połączenia, przypisz źródłowej piaskownicy połączenie docelowe. Import pozostawia pliki w magazynie. Po imporcie sprawdź proponowaną piaskownicę i potwierdź przeniesienie plików. Środowisko sprawdź osobno w ustawieniach projektu. W API przekaż identyfikator z pola `reused` w osobnym żądaniu `POST /projects/{project_id}/workspace-move`.

Aby przywrócić agenta lub przepływ, po imporcie wybierz **Przywróć istniejący szkic**. Wybierz prywatną kopię i zasób docelowy, który możesz edytować. Potwierdź jego nazwę, aby zastąpić wszystkie nieopublikowane zmiany. Wynik zobaczą osoby z dostępem do szkicu. Opublikowane wersje, ustawienia przepływu i uprawnienia pozostaną bez zmian. Przed publikacją sprawdź przypisania zależności. Klient API odczytuje zaimportowany szkic i wysyła jego graf do `PATCH /workflows/{id}/draft` albo specyfikację z nazwą i opisem zasobu docelowego do `PUT /agents/{id}/draft`. W obu przypadkach podaj `expected_revision` zasobu docelowego. Jeśli ktoś zapisał zmiany, sprawdź nowy szkic przed kolejną próbą.

Aby wyeksportować opublikowane konfiguracje agentów i grafy przepływów pracy, zaznacz **Użyj opublikowanych wersji agentów i przepływów pracy zamiast szkiców**. Projekt zachowa bieżące ustawienia. Jeśli zaczynasz eksport od agenta lub przepływu pracy, najpierw go opublikuj.

Zarządzający tabelą może skopiować samodzielny schemat do nowej prywatnej
tabeli. W ZIP zaznacz **Rekordy tabeli**, aby dołączyć do 10 000 bieżących
wierszy w ramach limitu 4 MiB manifestu. Przed udostępnieniem sprawdź dane.
Automatyczna numeracja pozwala kopiować tylko schemat. Tabele zawierające
powiązania, osoby, agentów, tekst sformatowany, szablony lub automatyczne
uzupełnianie przypisz do istniejących tabel. Kopie mają nowe identyfikatory
kolumn i opcji. Przed publikacją sprawdź powiązania w przepływach pracy.
Wyczyszczone komórki pozostają puste. Jeżeli rekord zawiera zarchiwizowaną
opcję, zastąp ją przed eksportem rekordów lub skopiuj sam schemat.

## Wspólny skoroszyt z prywatną umiejętnością { #private-skill-workbook }

[Przykład skoroszytu](https://github.com/vstorm-co/agenticos/tree/main/examples/project-workbook)
zawiera importowalną umiejętność: instrukcje, generator Python, materiały
referencyjne, test i prawdziwy binarny szablon XLSX. Zaimportuj `quote-builder` do
biblioteki, pozostaw go prywatnym i przypnij opublikowaną wersję do agenta, którego
użytkownicy mogą uruchamiać. Wybierz środowisko Docker z `openpyxl`, prywatny zakres
rozmowy lub uruchomienia oraz montowanie plików projektu na żywo. Cel poleceń
pozostaw jako **Automatyczny** lub **Agent**. Szablon, skrypty, poświadczenia i pliki
robocze pozostają w środowisku agenta.

1. Udostępnij projekt współpracownikom przez grupę lub jawne uprawnienia. Rozpocznij
   jego czat i dołącz tam `Wejście/Żółć 📊.xlsx`. Przykład oczekuje liczb w A1/B1;
   pozostałe komórki mogą zachować formuły. To współdzielony plik wejściowy — nie
   trzeba ponownie przesyłać go do agenta ani używać narzędzia transferu.
2. Otwórz **Narzędzia i pliki**. Status sprawdza konfigurację wybranego agenta i,
   na zaktualizowanym hoście, zweryfikowany transport bramy, bez tworzenia środowiska
   ani dzierżawy. Niedostępna lub nieobsługiwana ścieżka poleceń wskazuje działanie
   administratora. Czat tekstowy i dozwolone narzędzia plików projektu pozostają
   dostępne. Poprawny transport nie gwarantuje autoryzacji powiązania ani sprawnego
   montowania; każde polecenie i operacja plikowa nadal je weryfikuje.
3. Poproś agenta o użycie `quote-builder` i jawne zapisanie `Wyniki/Oferta v1.xlsx`.
   Generator rozwiązuje oba argumenty w przekazanym przez serwer `PROJECT_DIR`,
   korzysta z prywatnego szablonu i tworzy plik wyłącznie, gdy nie istnieje. Zachowuje
   wejście i odmawia zastąpienia wyniku. Pobierz wskazany wynik z Plików projektu lub
   selektora Pliki w czacie.
4. Drugi uprawniony członek rozpoczyna osobny czat w tym samym projekcie, używa
   `Wyniki/Oferta v1.xlsx` jako wejścia i zapisuje `Wyniki/Oferta v2.xlsx`. Opcjonalny
   ostatni argument generatora zmienia mnożnik formuły, np. na `3`. Pierwszy wynik
   pozostaje nienaruszony. Udostępnienie projektu nie daje bezpośredniego dostępu
   do prywatnej biblioteki umiejętności właściciela ani plików roboczych innego czatu.

Dla bramy podpisanej firmowym CA administrator wdrożenia musi użyć zaktualizowanego
sandboxd i eksportera z obsługą `SANDBOXD_FILESYSTEM_CA_BUNDLE`. Zamontuj **publiczny
pakiet certyfikatów CA w PEM** tylko do odczytu w sandboxd i ustaw zmienną na jego
ścieżkę w kontenerze, np. `/operator-ca/organization.pem`. Limit wynosi 64 KiB;
klucze prywatne są odrzucane. Broker rozszerza publiczne korzenie zaufania i
przekazuje te same dodatkowe certyfikaty wyłącznie prywatnemu eksporterowi. Weryfikacja
nazwy hosta i daty ważności pozostaje włączona. Włączenie montowania lub rotacja
pakietu nie zastępuje po cichu prywatnego środowiska: rozpocznij nową rozmowę lub
jawnie odtwórz jego system plików, zachowując pliki. Nie wyłączaj weryfikacji TLS.

Połączenie HTTPS klienta API do sandboxd jest oddzielnym transportem. Jeżeli także
wymaga firmowego CA, skonfiguruj zwykłe `SSL_CERT_FILE` pakietem zawierającym **zarówno
publiczne korzenie, jak i firmowe CA**. Ustawienie systemu plików dotyczy zaufania
sandboxd→brama i eksporter→brama. Model ani członek projektu nie wybiera tych ustawień.

Zadanie CI **Project files live acceptance** buduje dokładnie przypięte, przejrzane
źródło sandboxd bez publikacji zależności. Używa prawdziwego PostgreSQL, bramy HTTPS
i linuksowego NFS: prywatne importowane zasoby, wejście XLSX Unicode, formuły,
współdzielone pobieranie, nowe wersje, odmowa nadpisania oraz cofnięty i wygasły
dostęp. Ten deterministyczny dowód polecenia nie oznacza, że konkretny model wybrał
właściwe narzędzie.
