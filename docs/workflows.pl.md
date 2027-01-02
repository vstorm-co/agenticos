---
source_sha: "c8f7fcdfa3cb"
---

# Workflows { #workflows }

Ikonę workflow wybierasz obok jego nazwy w edytorze. Ten sam neutralny kafelek pojawia się w katalogu. Wybór pozostaje po odświeżeniu; **Użyj domyślnej ikony** go resetuje. Zmieniają się metadane wyglądu, a nie rewizja draftu ani opublikowany graf.

**Workflow** łączy kroki w automatyzację, którą wykonują Twoje agenty: odczytać
[tabelę](virtual-tables.md), wywołać agenta, rozgałęzić się na podstawie wyniku,
przejść w pętli po liście. Budujesz go na kanwie, łączysz kroki ze sobą i
publikujesz jako niezmienną wersję — to ten sam kształt, który ma
[agent](concepts.md): draft, który edytujesz, i opublikowana wersja, która
działa.

Ta strona opisuje edytor wizualny: listę, kanwę i wybór kroków, sposób konfiguracji
węzła, autozapis i publikowanie oraz drogi klawiaturowe przez to wszystko. Edytor
znajduje się w sekcji **Workflow** (Workflows) w konsoli. Strona **listy** Workflows ma
**"?"**, które odtwarza przewodnik po tej liście; sam edytor nie ma przewodnika.

## Tworzenie i duplikowanie workflow { #creating-and-duplicating-a-workflow }

**Nowy workflow** (New workflow) wymaga nazwy i wyboru odbiorców, tak jak tworzenie agenta: wszyscy, tylko Ty lub wybrane osoby i działy. Wybierz wyzwalacz, opcjonalnie dodaj opis i tagi, a następnie kliknij **Utwórz** (Create). Sam wybór wyzwalacza nie tworzy workflow. **Szablony workflow** (Workflow templates), w menu **Więcej akcji** (More actions) strony razem z **Importuj** (Import) i **Runy** (Runs), otwiera osobną galerię kategorii; wybranie szablonu otwiera ten formularz z uzupełnioną nazwą i opisem. Pusta lista oferuje **Zacznij od szablonu** (Start from a template) obok **Nowy workflow**.

Aby zmienić dostęp do istniejącego workflow, otwórz go i wybierz **More → Settings → Access**. W sekcji **Dostęp ogólny** (General access) wybierz **Tylko osoby z dostępem** (Only people with access) lub **Wszyscy w organizacji** (Everyone in the organization). Jeśli możesz edytować workflow, możesz tu też nadawać i odbierać dostęp osobom i grupom. Zmiana na prywatny zachowuje jawne granty. Osoby z rolą obejmującą tylko współdzielone workflowy mogą utracić dostęp; role obejmujące wszystkie workflowy zachowują go. Udostępnianie dotyczy też wcześniejszych runów; nie wstrzymuje harmonogramów ani nie wyłącza webhooków.

Katalog trzyma karty i wyszukiwanie we wspólnym panelu. **Filtry** (Filters) odsłania status, tagi i sortowanie oraz pokazuje liczbę aktywnych filtrów. Nieudane pobranie danych daje **Ponów** (Retry) zamiast pustego katalogu. Import przyjmuje plik wybrany z dysku albo upuszczony na okno.

Lista pokazuje każdy workflow, który widzisz, jako kartę: jego status, kto może do
niego dotrzeć, czy ma żywą wersję i kiedy ostatnio go edytowano. **Filtruj według statusu** (Filter by status) zawęża ją do **Robocze** (Drafts), które wciąż budujesz, **Published**, które działają,
albo **Zarchiwizowane** (Archived). Z karty otwierasz edytor, runy workflow albo kopię.

**Duplikuj** (Duplicate) kopiuje bieżący draft workflow do nowego o nazwie *{name} (copy)*.
Duplikat to nowy workflow z własnym draftem, nigdy kopia opublikowanej wersji.

!!! info "Pusta lista może być filtrem, a nie pustą organizacją"

    **Nie ma jeszcze workflow** (No workflows yet) i **Nic nie pasuje** (Nothing matches) to różne stany: pierwszy to
    organizacja bez żadnego workflow, drugi to filtr statusu, pod który nie
    wpada żaden wiersz. **Wyczyść filtr** (Clear filter) przywraca pełną listę. Workflow
    udostępniony Tobie pojawia się na tej samej liście, gdy masz `workflows:view`.

### Szablony, eksport i import { #templates-exporting-and-importing }

Eksport zachowuje filtry tabel wraz z identyfikatorami kolumn. Jeśli przy imporcie
wybierzesz inną tabelę, przed publikacją sprawdź kolumny w każdym filtrze. Przy błędnym
odwołaniu do zasobu komunikat podaje numer i typ kroku.

Szablony z tabelą to **Publiczne API → tabela** (Public API → table) i **Notatnik Markdown** (Markdown notebook). Serwer w jednej transakcji przygotowuje tabelę i kompletnie skonfigurowany szkic. Domyślnie są prywatne; jawnie wybrani odbiorcy dotyczą workflow i jego tabeli. Nie trzeba wybierać konta, klucza API ani tabeli. Pierwszy przykład pobiera wpis z [JSONPlaceholder](https://jsonplaceholder.typicode.com/) i zapisuje tytuł oraz treść; drugi zapisuje notatkę Markdown. Kolejne runy używają tej samej tabeli i aktualizują ten sam przykładowy rekord. Utworzenie wymaga uprawnień do tworzenia i edycji tabel. **Na start** (Starter) i **Sekwencja dwóch kroków** (Two-step sequence) pozostają małymi lokalnymi przykładami.

**Oczekuj odpowiedzi** tworzy prywatny workflow uruchamiany ręcznie, ze skrzynką
Gmail lub Outlook wybraną jawnie podczas tworzenia. Nie wymaga uprawnień do tabel,
modelu ani poświadczeń do wysyłania, tylko istniejącej zgody na odczyt. Opublikuj
szkic; formularz **Run** poprosi o identyfikator wątku u dostawcy, dokładnego nadawcę,
czas początkowy i termin (ISO 8601 ze strefą czasową). Zweryfikowana odpowiedź kończy
przez swoją gałąź. W przeciwnym razie udany końcowy odczyt zapisuje jedno przypomnienie
dla twórcy o przeglądzie wątku i przygotowaniu follow-upu. Nic nie wysyła automatycznie.

Dla Outlooka formularz tworzenia pozwala też wskazać skrzynkę współdzieloną dostępną dla połączonego konta.

Domyślnie powiadamia w aplikacji. Węzeł **Powiadom członków** (Notify members) pozwala wybrać pozostałe
kanały, z zachowaniem preferencji odbiorcy i zgody na prywatny kanał.
[Węzeł oczekiwania](reference/workflow-nodes.md#flow-await-reply) zachowuje reguły
dopasowania, pauzy, korekty, anulowania i terminu.

Historia uruchomień domyślnie wypełnia dostępną przestrzeń strony, bez przycisku rozszerzania. Katalog wypełnia dostępną wysokość strony. Paginacja pojawia się dopiero przy kolejnej stronie. Import ma opisany obszar wyboru pliku, który przyjmuje też upuszczony plik JSON.

Paginacja historii uruchomień jest na dole panelu. Szczegóły runu mają zwarty pasek podsumowania, canvas wypełniającą obszar pracy oraz jeden panel boczny z krokami, wynikiem i dostępnymi plikami. Kliknięcie kroku otwiera jego zapisane dane.

W obu widokach historii wybierz **Anuluj run** w wierszu aktywnego runu. Edytor workflow może anulować każdy jego run. Osoba, która uruchomiła run, może go anulować, dopóki ma uprawnienie do uruchamiania workflow. W edytorze otwórz **Aktywne runy**, aby sprawdzić identyfikator i źródło każdego runu, który możesz anulować, przed wybraniem **Anuluj run**. Działa to także dla runów rozpoczętych poza edytorem i po zamknięciu nakładki na canvasie.

**Eksportuj workflow** w menu **Więcej** otwiera pakiet z wyborem zasobów. Wybierz powiązane definicje, a w ZIP także oryginały dokumentów bazy wiedzy lub przetworzony tekst. **Importuj** na liście workflow pokazuje zależności przed utworzeniem prywatnych szkiców. Pomijane powiązania są widoczne przed importem i w jego wyniku; opublikowaną wersję delegata wybiera się dla agenta docelowego.

**Eksportuj starszy plik workflow** zachowuje format `.workflow.json`: bez identyfikatorów zasobów, przypiętych wyników testów i workflow obsługi błędów. **Importuj starszy plik workflow** zachowuje dotychczasowy proces i listę zasobów do ponownego wyboru przed publikacją. Nieobsługiwane typy kroków są odrzucane bez utworzenia workflow.

Karta przeglądarki może przywrócić transfer po odświeżeniu dla tej samej zalogowanej osoby i organizacji. Session storage przechowuje wyłącznie identyfikator operacji. Serwer ponownie sprawdza dostęp przed pokazaniem wyniku. Po przerwanym wysyłaniu trzeba ponownie wybrać oryginalny ZIP i przesłać go od początku; przeglądarka nie zapisuje pliku ani pozycji wysyłania. Wygasły lub niedostępny transfer można rozpocząć od nowa.

### Wyszukiwanie, nazywanie i wycofywanie workflow { #finding-naming-and-retiring-a-workflow }

Na szerokim ekranie karta zaczyna się od pierwszych kroków workflow, najwyżej czterech.
Kropka przy statusie jest zielona, gdy workflow jest aktywny, bursztynowa dla szkicu
i szara dla zarchiwizowanego; filtr statusu pokazuje te same kolory.

Nad kartami wyszukiwanie znajduje workflow po nazwie, opisie lub tagach, filtr tagów
zawęża listę do jednego tagu, a kolejność to ostatnia edycja, nazwa albo najnowsze
najpierw. Wszystko zostaje w adresie, więc przeładowanie lub udostępniony link
pokazują tę samą listę.

**More → Settings** zawiera nazwę, opis, tagi i ustawienia wykonania workflow, zapisywane automatycznie. Edytor kroku wypełnia dostępne okno: Input po lewej, Parameters i Settings pośrodku, Output po prawej. Wyzwalacze mają dwa panele, bo nie odbierają danych z poprzednich kroków. Na dużym ekranie panele przewijają się osobno, a na telefonie tworzą jedną przewijaną kolumnę. Zapisane wykonanie pokazuje parametry tylko do odczytu obok danych. Wartości rekordu mają pola nazwane według kolumn tabeli. Notatki oferują gotowe rozmiary i uchwyty zmiany rozmiaru, a długa notatka przewija się wewnątrz karty.

Picker aplikacji pokazuje serwery z katalogu MCP także przed połączeniem; ogólna pozycja Call an MCP tool jest ukryta, a te, których nikt nie połączył, czekają pod **aplikacjami do połączenia** na końcu swojej sekcji. Połącz usługę na miejscu, a następnie wybierz wykryte narzędzie. Lista dozwolonych narzędzi połączenia nadal obowiązuje.

Kanwa domyślnie pokazuje kolorowe kroki i minimapę. Na telefonie otwiera się na pierwszych krokach przepływu, z ukrytą minimapą; **Opcje kanwy** pokazuje ją z powrotem.

Kroki modeli AI odsłaniają instrukcje, temperaturę i effort; puste ustawienia zachowują domyślne wartości dostawcy. Kroki **Decyzje**, na które odpowiada model decyzyjny Jev, pokazują model, pytanie i próg pewności. Send an email używa nadawcy platformy albo łączy Gmail lub Outlook i po potwierdzeniu zmienia krok na rzeczywiste narzędzie MCP tej skrzynki. Zmiana usuwa niezgodne mapowania wejścia i można ją cofnąć.

Krok **Wyślij e-mail** (Send an email) oferuje też **SMTP account → Nowe konto SMTP**. W formularzu vault podaj serwer, port, login, hasło i nadawcę. STARTTLS zwykle korzysta z 587, a implicit TLS z 465; oba tryby weryfikują certyfikat. Workflow zapisuje tylko `smtp_secret_id`. Opcja **Nadawca platformy** usuwa wybór. Publikacja i wykonanie sprawdzają dostęp do sekretu; niedostępne konto zatrzymuje krok zamiast zmieniać nadawcę.

HTTP request, upload i download mają wspólny panel **Uwierzytelnianie**: brak, Bearer, klucz API w nagłówku, klucz API w parametrze URL albo Basic Auth. Wybierz istniejące **HTTP credential** z vault lub utwórz je w kroku; dozwolony adres API jest podpowiadany na podstawie URL. Workflow zapisuje tylko `auth.secret_id`. Własna nazwa nagłówka i opcjonalny prefiks obsługują np. `Authorization: Token …`. Basic Auth używa nazwy użytkownika i tokenu z vault jako loginu i hasła. Zmiana metody usuwa nieaktualne ustawienia, zachowując referencję; wyłączenie uwierzytelniania usuwa też referencję.

Wyszukiwanie aplikacji obejmuje też lustrzany rejestr MCP, także niepodłączone usługi. Podłączony serwer bez listy narzędzi udostępnia administratorom połączeń **Odśwież narzędzia** (Refresh tools). Kroki kanałów pozwalają utworzyć i wybrać konto bota bez opuszczania workflow; przycisk widzą tylko osoby z prawem zarządzania kanałami.

Architect potrafi poznać katalog kroków, tworzyć i zmieniać prywatne szkice workflows, testować je oraz sprawdzać wyniki runów. Tworzy też typowane Virtual Tables oraz wyszukuje i aktualizuje rekordy. Skille workflow-builder i virtual-tables wyjaśniają, kiedy używać tych funkcji. Jeśli usługi nie ma w galerii MCP, Architect może opakować jej udokumentowane API krokiem HTTP request i udostępnić opublikowany workflow jako narzędzie agenta przez narzędzia AgenticOS MCP. Poświadczenia pozostają w sejfie. Testy mogą wykonywać rzeczywiste działania; publikacja zachowująca uprawnienia człowieka nadal wymaga jego sesji.

Pod nazwą edytor mówi, na czym stoi workflow: **Szkic, nieopublikowany** (Draft, not published) albo
**Live · version 3**, z **Nieopublikowane zmiany** (Unpublished changes) obok, gdy szkic różni się od tej
wersji w sposób, który przeniosłaby publikacja. Przesunięcie kroku ani przypięcie
danych testowych się nie liczy.

Opublikowany workflow, którego wyzwalacz działa sam - webhook, harmonogram lub nowy
rekord tabeli - ma przełącznik **Aktywny** (Active) w nagłówku edytora, a jego karta mówi
**Aktywny** albo **Wstrzymany** (Paused). Wyłączenie od razu wstrzymuje wyzwalacz; włączenie wznawia
go jako publikującego, więc wymaga uprawnienia do uruchamiania workflow. Menu **...**
na karcie archiwizuje workflow, co również wstrzymuje wyzwalacz. Zarchiwizowany można
przywrócić, nadal wstrzymany, albo usunąć razem z wersjami, przebiegami i
udostępnieniami; taki, którego przebiegi się nie zakończyły, jest odrzucany z
`WORKFLOW_IN_USE`.

Kroki agentów przechowują prywatne rozmowy dla historii modelu i przestrzeni roboczych o zakresie rozmowy. Kolejne wiadomości czatu korzystają z tego samego kontekstu kroku; widoczny czat otrzymuje wynik workflow oraz pytania agenta. Czaty testowe mają osobne sesje, a rozpoczęcie nowego czatu testowego resetuje kontekst. Rozmowy wewnętrzne nie pojawiają się na liście czatów i są usuwane wraz z workflow lub czatem źródłowym.

Krok agenta może wywołać `ask_user_question`, aby wstrzymać się ze stanem **Oczekiwanie na użytkownika**. Odpowiedz na karcie pytania w czacie źródłowym lub na stronie runa. Odpowiedź kończy oczekujące wywołanie narzędzia, a worker workflow wznawia tę samą rozmowę agenta. Agent może zadać kolejne pytanie, zanim zwróci końcowy wynik. Niezależne gałęzie mogą działać dalej, gdy ten krok czeka.

Agenci wywoływani z workflow mogą używać narzędzi AgenticOS MCP w workerze w tle, tak samo jak w czacie internetowym.

## Kanwa i dodawanie kroków { #the-canvas-and-the-palette }

Po **Testuj draft** (Test draft) kanwa pokazuje status runu i liczbę ukończonych kroków. **Otwórz run** (Open run) otwiera szczegóły. Na wąskim ekranie pasek statusu zawija się wewnątrz kanwy, dzięki czemu link i przycisk zamknięcia pozostają dostępne.

Edytor pozostawia widoczne **Runy**, **Testuj draft** i **Opublikuj** (Publish). **Więcej** (More) zawiera **Wersje** (Versions) i przełącznik edycji/podglądu. **Opcje kanwy** mieści minimapę, styl połączeń i skróty. Krok bez połączenia wejściowego pomija pusty panel Input, zostawiając więcej miejsca na parametry; **Oczekiwane pola wyjściowe** (Expected output fields) rozwija schemat wyjścia. **Sprawdź konfigurację przed testem** (Review setup before testing) odsłania brakującą konfigurację.

**Kanwa** to miejsce, w którym pojawiają się kroki i połączenia workflow, pod
nagłówkiem. **Węzeł** to jeden krok; **krawędź** to
połączenie ustalające kolejność: krok, na który wskazuje, działa po tym, z którego
wychodzi.

Na szerokim ekranie, dopóki żaden krok nie jest zaznaczony, na prawo od kanwy stoi
**podsumowanie**: nazwa i opis workflow, lista tego, co dzieli szkic od publikacji,
oraz szczegóły - czy to szkic, czy działa, co go uruchamia, ile ma kroków, kiedy
ostatnio działał (liczy się też uruchomienie testowe) i ile razy go uruchamiano.
Zaznaczenie kroku oddaje to miejsce kanwie na ustawienia kroku. Panel zwija się
przyciskiem do wąskiego paska i pozostaje zwinięty w tej przeglądarce. Poniżej 1280 px
szerokości się nie pokazuje.

Kanwa otwiera się w rozmiarze, w którym karty da się przeczytać. Przepływ zbyt długi,
by zmieścić się w tym rozmiarze, otwiera się na swoim początku - wyzwalaczu i krokach
za nim, które się mieszczą - a resztę widać po przesunięciu; **Dopasuj do widoku** obejmuje
całość. Telefon otwiera kanwę tak samo, zwykle na pierwszym kroku lub dwóch.

Każdy węzeł to karta z ikoną kroku, jego nazwą i jedną linią pod nią: co krok ma
robić - warunek, URL, liczba zmapowanych pól - po agencie, modelu albo tabeli,
z którymi pracuje. Krok z więcej niż jednym wyjściem wymienia porty z
nazwy: **true** i **false**, **Done** pętli oraz czerwony port **Error** w
kroku, który obsługuje swoje błędy. Krok, który blokuje publikację, ma znacznik
konfiguracji (czerwony po próbie testu lub publikacji): po najechaniu na niego widać pierwsze problemy, a kliknięcie otwiera krok.

Gładzik albo kółko myszy przesuwa kanwę, a gest szczypania - albo Ctrl lub
Cmd z kółkiem - ją przybliża. Pasek na dole pośrodku pokazuje powiększenie, a jego menu przybliża, oddala, ustawia 100% albo dopasowuje widok; obok są rączka, z którą przeciąganie przesuwa kanwę zamiast zaznaczać kroki, narzędzie zaznaczania, **Dopasuj do widoku** (Fit to view) i **Uporządkuj** (Tidy up).

Kroki wybiera się w **wyborze kroków**. Pokazuje sekcje - **Start**, **AI**,
**Przepływ**, **Dane**, **Aplikacje i sieć** (Apps and the web) - z grupami pod każdą. Grupa taka jak
**Slack**, **Tabele** (Tables) czy **Decisions** otwiera się na swoje kroki, a grupa z jednym
krokiem jest tym krokiem. **Szukaj kroków** (Search steps) znajduje dowolny krok po nazwie, tym, co
robi, albo po grupie. Krok dodajesz na cztery sposoby:

- **+** w lewym górnym rogu kanwy - albo **Dodaj krok** na środku pustej kanwy -
  otwiera wybór. Krok trafia za zaznaczony krok albo na koniec widocznego przepływu i
  łączy się z nim, gdy porty pasują. Krok startowy trafia zamiast tego przed obecny
  start i staje się nim.
- **+** przy wyjściu kroku otwiera wybór kroku, który idzie po tym wyjściu. Gdy
  wyjście prowadzi już do kroku, wybór pyta, gdzie trafi nowy: **Insert before** wstawia
  go w to połączenie, a **Dodaj równoległą gałąź** (Add a parallel branch) zostawia połączenie i uruchamia nowy
  krok obok. Wyjście, które prowadzi już do kilku kroków, przyjmie tylko kolejną gałąź.
- **Prawy przycisk** na kanwie: ten sam wybór kroków otwiera się tam, gdzie kliknąłeś,
  i tam trafia krok. Pod nim **Dodaj notatkę** (Add a note) oraz, gdy coś skopiowano, **Wklej** (Paste).
- **Przeciągnij** krok z wyboru, żeby położyć go tam, gdzie go upuścisz, bez połączeń.

Aplikacje Google Workspace (**Gmail**, **Google Calendar**, **Google Drive**,
**Google Docs**, **Google Sheets**) i Microsoft 365 (**Outlook**, **Outlook
Calendar**, **OneDrive**, **Excel**) to osobne grupy w **Aplikacje i sieć**.
Każda zawiera natywny trigger aplikacji, tam gdzie kanwa może go przyjąć, oraz po
jednym wpisie na narzędzie każdego organizacyjnego połączenia MCP z odpowiednim
serwerem - na przykład **Utwórz wersję roboczą** (Create draft) albo **Wyślij wiadomość** (Send message). Narzędzia połączenia
są przydzielane do tych grup według nazwy; narzędzie, którego żadna nie przejmuje,
trafia do grupy samego serwera (**Google Workspace**, **Microsoft 365**), gdzie
pokazywane są też **Połącz** (Connect) i nieprzetestowane połączenie. Narzędzi logowania
(`start_google_auth`, `login`, `verify-login`) nie oferujemy.

Wybranie wpisu dodaje [MCP call](reference/workflow-nodes.md#mcp-call)
od razu ustawiony na to połączenie i to narzędzie, więc zapisane workflowy i kontrakt
węzła się nie zmieniają. Wpis niczego nie ukrywa: ma plakietkę **MCP** i nazwę
połączenia, pod nią stoi własna nazwa narzędzia w osobnym wierszu, a serwer jest nazwany raz w nagłówku grupy; nic nie jest
ucinane.

**Szukaj kroków**
znajduje go po którejkolwiek z nazw albo po aplikacji. Na kanwie krok czyta się
**Gmail · Create draft** z plakietką **MCP**, a pod spodem widać połączenie i własną
nazwę narzędzia; jego ustawienia mówią, że to wywołanie narzędzia MCP w tym połączeniu,
i linkują do niego. Każde narzędzie Gmaila, które oferuje serwer, ma zwykłą nazwę, na przykład **Wyświetl etykiety** (List labels)
lub **Przeczytaj wątek** (Read thread); narzędzie spoza listy nazw pokazuje własną nazwę. Natywny trigger nie jest wywołaniem MCP i nie ma plakietki.

Bez pasującego połączenia grupa samego serwera pokazuje wiersz **Połącz** do podłączenia serwera.
Wypisane są tylko połączenia organizacji, a narzędzia połączenia to te, które zapisał
jego ostatni test, więc przetestuj je ponownie, żeby zobaczyć nowe. Członek, który nie
może edytować danego workflow, widzi same triggery. Członek, który go edytuje, ale nie zarządza serwerami MCP,
widzi wszystkie akcje i nie dostaje wiersza **Połącz**: serwer podłącza tylko osoba nim zarządzająca. Wiersze akcji aplikacji się wybiera, nie przeciąga: na kanwę można
przeciągać tylko własne wiersze kroków.

Nowy krok nigdy nie ląduje na innym, zostaje zaznaczony, otwiera swoje ustawienia,
gdy jakieś ma, a kanwa przewija się do niego, gdy wypada poza widok. Krok dodany
albo wklejony w ciele pętli należy do tego ciała: zostaje wpięty za ostatnim krokiem
z wolnym wyjściem, a gdy żaden go nie ma, czeka na podłączenie. Nowa pętla ma już
swoje **Element pętli** (Loop item) i **Wynik pętli** (Loop result), więc wybór ich nie oferuje; pętlę oferuje,
dopóki pętle nie są zagnieżdżone tak głęboko, jak pozwala publikacja.

Prawy przycisk na kroku daje **Otwórz ustawienia** (Open settings), **Duplikuj**, **Wyłącz** (Switch off) i
**Usuń krok** (Delete step). Gdy
zaznaczonych jest kilka kroków, pasek na dole usuwa je razem.

**Przełącz na podgląd** (Switch to view only) w nagłówku pokazuje komuś, kto może edytować workflow, to, co widzi
czytelnik: na kanwie nic się nie przesuwa, nie łączy ani nie usuwa, krok otwiera się
tylko do odczytu po jednym kliknięciu, a **Testuj draft** i **Opublikuj** znikają. **Przełącz na edycję** (Switch to editing)
przywraca edycję, a edytor zawsze otwiera się w trybie edycji. Zapis, który jeszcze
trwa, w obu trybach i tak się kończy.

!!! note "Katalog kroków rośnie z czasem"

    Wybór zasila lista węzłów zarejestrowanych we wdrożeniu, a nie stała lista.
    Rodzaj węzła zarejestrowany później pojawia się w nim od razu, bez zmiany
    workflow, który już zbudowałeś.

### Notatki, porządkowanie i skróty { #notes-tidying-and-shortcuts }

**Dodaj notatkę** (Add a note) pod wyborem kroków otwieranym prawym przyciskiem stawia notatkę obok kroków: markdown,
pisany po dwukrotnym kliknięciu lub ołówkiem, przesuwany przeciąganiem i zmieniający
rozmiar od rogów; gdy jest zaznaczona, jej przycisk palety rozwija próbki kolorów -
szary, żółty, zielony, niebieski, fioletowy albo czerwony - żeby ostrzeżenie
odróżniało się od zadania.
Notatka jest zapisana w grafie, więc wersje, przywrócenia i kopie
workflow ją zachowują, ale nic jej nie uruchamia ani nie sprawdza. Zaznaczone połączenie
pokazuje **+**, które wstawia następny wybrany krok w jego środek, połączony z obu stron,
gdzie porty pasują. **Uporządkuj** (Tidy up) na dolnym pasku układa widoczne kroki od lewej do prawej
jako jedną edycję do cofnięcia. **Opcje kanwy** (Canvas options) obok **Dodaj krok** pokazują minimapę, przełączają kroki między kolorem a trybem Prosty (patrz [Jak rysowany jest krok](#how-a-step-is-drawn)) i wypisują wszystkie skróty,
tak jak **?**; **Tab** otwiera wybór kroku. Żaden nie działa,
gdy piszesz w polu.

### Jak rysowany jest krok { #how-a-step-is-drawn }

Każdy krok ma ten sam kształt: jedną kartę z paskiem nagłówka nad wierszami kroku.
Nagłówek mówi, jakiego rodzaju jest krok, zanim wiersze powiedzą, co robi - **Rodzina ·
Rodzaj** małymi wersalikami, jak w **AI · CLASSIFY** albo **DANE · SAVE A RECORD** - a
nagłówek jest podbarwiony kolorem rodziny kroku, a karta obramowana tym samym kolorem,
według tych samych sekcji, które ma wybór kroków. Każde wyjście kroku, który ma ich kilka,
jak **True** i **False** w If, to osobny wiersz na dole karty, z uchwytem na krawędzi:

| Rodzina | Jej nagłówek |
|---|---|
| **Start** | Błyskawica w kolorze tekstu - ciemna w jasnym motywie, jasna w ciemnym |
| **AI** | Iskry, fioletowe |
| **Przepływ** (Flow) | Szary |
| **Dane** (Data) | Nawiasy klamrowe, morskie (teal) |
| **Aplikacje** (Apps) | Niebieski |
| **Błąd** (Error) | Czerwony |

Każda rodzina ma własną ikonę, nie tylko kolor, więc rozróżni je też osoba
z zaburzeniami widzenia barw. Minimapa też rysuje każdy krok w kolorze jego rodziny. Poświata karty nigdy nie
należy do rodziny, a obramowanie należy do niej tylko do chwili, gdy run (patrz niżej),
zmiana albo wyłączenie kroku narysują na nim własne. Zaznaczony krok dostaje obrys,
nałożony na obramowanie, jakie ma.

Własna ikona kroku jest mała i szara, obok nazwy; aplikacja zachowuje znak marki, a
agent pokazuje swoją twarz. Plakietki na końcu nagłówka mówią to, co warto zobaczyć od
razu: **Aktywny** albo **Wstrzymany** (Active, Paused) na wyzwalaczu, który sam
uruchamia runy, gdy wersja jest opublikowana; **N reguł** na If albo Filter z więcej
niż jedną regułą; liczba kroków pętli; oraz **Dodany**, **Usunięty** albo **Zmieniony**
przy porównywaniu wersji.

Krok, którego jedyne wyjście jeszcze nigdzie nie prowadzi,
kończy się wierszem **Dodaj krok** (Add step), który otwiera wybór kroku i łączy
wybrany krok za nim. Połączenia biegną pod kątem prostym z zaokrąglonymi narożnikami i
kończą się grotem strzałki; gałąź rozpoznasz po etykiecie na jej linii.
Za krokiem If etykietą jest sam warunek - **powyżej 5000** (over 5000) - a po drugiej
stronie **w pozostałych** (otherwise). Po najechaniu na połączenie w jego środku
pojawia się **+**, który wstawia krok pomiędzy.

Linia pod nazwą zaczyna się od tego, z czym krok pracuje - agent, model, tabela - i
ciągnie się dalej tym, co krok ma robić, jak w **gpt-4.1-mini · 3 categories**.

Krok, który może wstrzymać run, ma pod nazwą wiersz, sformułowany na podstawie jego
ustawień, nigdy runu:

| Krok | Wiersz mówi |
|---|---|
| Approval | **Czeka na osobę** |
| Wait | **Czeka 2 dni** (albo godziny, minuty, sekundy), **Czeka do wskazanej chwili** albo **Czeka ustalony czas**, gdy chwilę lub długość dostarcza wcześniejszy krok, albo **Czeka na wywołanie** - to wygrywa, gdy ustawiono i czas, i wywołanie |
| Run a workflow | **Czeka na wywołany workflow**; bez wiersza, gdy **Czekaj na zakończenie** (Wait for it to finish) jest wyłączone |
| MCP call | **Pyta przed zapisem** albo **Pyta przed każdym wywołaniem**, według ustawienia zatwierdzania; bez wiersza, gdy nigdy nie pyta |

Krok pytający człowieka ma wiersz różowy; timer albo wywołanie - szary. Krok agenta
takiego wiersza nie ma: jego zatwierdzenia pochodzą ze spec samego agenta, a tego karta nie widzi.

Na kanwie runu krok czekający na osobę jest rysowany na różowo, z klepsydrą w
plakietce, niezależnie od sposobu rysowania kroków.

**Prosty** rysuje każdy nagłówek na szaro, z szarą ikoną i etykietą, obramowanie karty zwykłe, a minimapę też na szaro, tak jak kanwa
wyglądała, zanim kroki miały rodziny. Zachowuje to, co nie zależy od koloru: szarą
etykietę i neutralny wiersz oczekiwania. Przełączysz go w **Opcjach
kanwy** (Canvas options) albo w **Ustawienia → Profil → Wygląd (Settings →
Profile → Appearance) → Kroki workflow**; jest zapamiętywany dla każdej przeglądarki,
jak motyw.

Przeciągnij prawą krawędź, dolną krawędź lub prawy dolny róg zaznaczonego kroku, aby
zmienić jego rozmiar. Karta ma na start 300 px szerokości, od 240 do 560 px szerokości i do 400 px wysokości, i nigdy
nie jest niższa, niż wymaga jej zawartość. Większa szerokość mieści więcej nazwy i
podsumowania; większa wysokość pozwala zawinąć nazwę do trzech wierszy, a potem
podsumowanie do dwóch, a porty zostają na dole karty.

Rozmiar jest zapisywany razem z
wersją roboczą, więc cofanie, kopiowanie, wklejanie, duplikowanie, opublikowane wersje i
eksport go zachowują. **Przywróć rozmiar** (Reset size) w menu kontekstowym kroku przywraca domyślny
rozmiar, a **Uporządkuj** (Tidy up) rozmieszcza kroki wokół ich rozmiarów. Opublikowana wersja, run
i porównanie pokazują zapisany rozmiar bez uchwytów.

## Konfigurowanie węzła { #configuring-a-node }

Co robi każdy węzeł, czym się go konfiguruje i co znaczą jego błędy, opisuje
[referencja węzłów](reference/workflow-nodes.md). Konsola nazywa każdy krok, jego porty i
ustawienia w języku czytelnika; referencja, API i wyeksportowany workflow zachowują
angielskie nazwy.

Kliknięcie zaznacza krok, a dwuklik otwiera go nad kanwą. W opublikowanej wersji lub w trybie **View only** wystarczy jedno kliknięcie. Nagłówek pokazuje nazwę kroku i jedno rozwijane podsumowanie brakującej konfiguracji. Rozwiń je, aby zobaczyć braki; wybranie pola przenosi do jego inputu. Po próbie testu lub publikacji szczegóły walidacji rozwijają się automatycznie.

**Połącz konto** (Connect account) w kroku lub wyborze aplikacji otwiera istniejącą konfigurację kont nad workflowem. Połącz konto organizacji, zakończ konfigurację i wybierz je w kroku. Selektor sekretu oferuje **Dodaj klucz API** (Add API key) lub **Nowy sekret** (New secret), automatycznie wybiera zapisany sekret i przechowuje w drafcie tylko jego id. Trigger bez danych aplikacji OAuth oferuje **Dodaj dane uwierzytelniające** (Add credentials) na miejscu; ten sam formularz sejfu zapisuje je dla organizacji.

**Parametry** (Parameters) to to, na czym krok pracuje i co ma
zrobić, w jednej liście, z listą, na której krok pracuje, na początku: **Elementy** (Items) w
Filter przed jego **Warunek** (Condition). **Ustawienia** (Settings) to to, jak krok działa. Każda zmiana
zapisuje się w drafcie od razu, więc **Gotowe** (Done) tylko zamyka okno, a **Usuń krok**
usuwa krok. Okno tylko do odczytu pokazuje każde ustawienie, wyłączone, z jego
wartością.

Parametr przyjmujący tekst to jedno pole na wpisany tekst i wartości z wcześniejszych
kroków naraz, na przykład `New lead: {{Form.payload.name}} from {{Form.payload.company}}`.
Przycisk **Dane** obok wstawia wartość w miejscu kursora, podobnie jak pole
przeciągnięte z panelu **Wejście** (Input). Wpisanie `{{` wyświetla te same wartości, a wewnątrz payloadu triggera
albo elementu pętli także pola, które widział tam ostatni przebieg testowy; dalsze
pisanie zawęża listę, a `Enter` lub `Tab` wstawia placeholder.

Placeholder wskazuje krok i ścieżkę w jego wyjściu i jest w polu pokolorowany - na
czerwono, gdy po wyjściu z pola okaże się, że nie wskazuje niczego, co ten krok może
czytać. Jest sprawdzany przy publikacji jak każda wartość czytana z kroku i podąża za
krokiem po zmianie jego nazwy.
Z danymi przebiegu testowego wynik jest podglądany pod spodem. Nic nie jest wykonywane:
gdy krok działa, każdy placeholder staje się tekstem swojej wartości, JSON-em dla listy
albo obiektu, a taki, za którym nic nie stoi, kończy krok błędem `INVALID_BINDING` i go
nazywa.

Każdy inny parametr - liczba, wybór, przełącznik, lista wpisana jako JSON - ma własną
kontrolkę, a **Dane** obok bierze wartość z wcześniejszego kroku zamiast niej. **Dane**
pokazuje tylko wartości osiągalne w tym miejscu i o zgodnym typie, pogrupowane według
kroków, każdą z rodzajem wartości, a gdy takich nie ma, mówi **Brak zgodnych wyjść wcześniejszych kroków** (No compatible upstream outputs).

To przeszukiwalne drzewo: kroki startują zwinięte, poza tymi, z których pole
już czyta albo które nazywa szablon, a wyszukiwanie rozwija trafienia. Zagnieżdżone pole
otwiera się strzałką. Podgląd parametru tekstowego zachowuje podziały wierszy, a długi
tekst zwija za **Pokaż więcej** (Show more). Parametr pokazuje wtedy, co czyta - *Run an agent › text* - a **×** wraca do
wpisanej wartości.

Wymagany parametr bez wartości to problem walidacji, oznaczany na kroku, a nie
wypełniany po cichu wartością domyślną. Niektóre parametry mają wartości
strukturalne: listę wierszy, do której robisz **Dodaj wiersz** (Add row), zmieniasz kolejność i
usuwasz, albo typowany wybór, który podmienia formularz pod spodem. Okno wchodzi w nie
rekurencyjnie, zamiast odsyłać na osobny ekran.

### Warunki { #conditions }

**Filtruj listę** (Filter a list), **If** i **Przełącznik** (Switch) decydują warunkiem zbudowanym z wierszy: pole
elementu albo wartości, sprawdzenie - **jest równe** (is equal to), **jest co najmniej** (is at least), **zawiera** (contains),
**nie jest puste** (is not empty) i pozostałe - oraz to, z czym jest porównywane. Liczba, `true` i
`false` są porównywane jako takie, cała reszta jako tekst. Przy kilku wierszach
**Match all of these** albo **any** mówi, jak się łączą, a pola, które pokazał ostatni
przebieg albo dane testowe, są podpowiadane. Warunek jest zapisywany jako wyrażenie
JMESPath, które krok wylicza. **Zapisz jako wyrażenie** (Write it as an expression) edytuje go jako to
wyrażenie, a takie, którego wiersze nie pokażą, zostaje wyrażeniem.

Zmiana nazwy reguły **Przełącznik**, kategorii klasyfikatora, gałęzi błędu, gałęzi **Rozdziel** (Split) lub wyboru
zatwierdzenia przenosi połączenia, powiązania i szybki log, które używały starej nazwy,
chyba że zmieniono kolejność wpisów, wstawiono je lub usunięto, albo naraz zmieniły się
dwie nazwy.

### Nazywanie kroku, notatka i wyłączanie { #naming-noting-and-switching-off-a-step }

Kliknięcie nazwy kroku u góry jego okna nadaje mu własną nazwę, widoczną na karcie i
wszędzie tam, gdzie późniejszy krok wybiera, co czytać - dwa kroki **Wyślij wiadomość** (Send a message)
stają się *Tell sales* i *Tell support*. Dwa kroki nie mogą mieć tej samej nazwy, bez
względu na wielkość liter.

W **Ustawienia** **Notatka** (Note) zostawia linijkę dla tego, kto będzie edytował workflow jako
następny, oznaczoną na karcie, a zakładka ma kropkę, gdy cokolwiek tam zmieniono.

Wyłączenie tam **Wykonuj ten krok** (Run this step) albo **Wyłącz** w menu pod prawym przyciskiem
zostawia krok na kanwie, przygaszony, i pomija go, gdy przebieg do niego dotrze: nic nie
robi i przekazuje dalej to, co do niego dotarło. Publikacja odrzuca wyłączony trigger
albo połączony krok decydujący o drodze oraz krok czytający wyłączony krok, chyba że to, co do
niego dociera - jedynym połączeniem wejściowym, od kroku włączonego - ma czytane pole,
które wtedy przekazuje dalej. Wszystkie trzy są zapisywane w grafie, więc wersje je
zachowują.

U wyłączonego kroku, połączonego czy nie, nie sprawdza się wejść ani ustawień: nie
czyta ani jednych, ani drugich. Ponowne włączenie to zmiana do opublikowania, a
publikacja sprawdza je wtedy.

Możesz odłożyć pojedynczy krok lub grupę kroków, również wewnątrz pętli.
Wyłącz wszystkie kroki w grupie i odłącz ją od aktywnych kroków. Zachowasz
połączenia wewnątrz grupy i zapisane powiązania. **Testuj draft** i uruchomienia
opublikowanego workflow pominą te kroki, w tym **If** i **Połącz listy** (Combine lists).
Nie wliczają się one do limitu kroków. Po podłączeniu grupy do aktywnego kroku
musi do niej znów prowadzić ścieżka od wyzwalacza. Wyzwalacze, **Element pętli**
i **Wynik pętli** muszą być zawsze włączone.


Wyłączony krok może zachować politykę błędów i powiązania z plikami lub tabelami, nawet gdy zasób nie jest już dostępny. Nie odczytuje ich; po ponownym włączeniu zostaną sprawdzone. Odstawiony krok pojawia się jako **Wyłączony** na karcie kroków przebiegu, bez rekordu wykonania. Przed użyciem **Testuj krok** (Test step) połącz go z wyzwalaczem.

### Dane kroku, dane testowe i testowanie jednego kroku { #a-steps-data-pinning-and-testing-one-step }

W obu panelach możesz szukać po nazwie pola lub ścieżce. W widoku **Rekord** (Record) przechodź
między wierszami, aby przeczytać długie wartości w całości. Przeciągnij uchwyt w nagłówku,
aby użyć całego wyniku, lub upuść pole w miejscu kursora w tekście. W **Dane** i w
odwołaniach `records.0.fields.number` wybiera kolumnę pierwszego wiersza.

Aby wykonać obliczenie, wybierz **Expression** obok **Dane**, wskaż krok źródłowy i wpisz
`records[0].fields.number + 1`. Ścieżka zaczyna się od wybranego wyniku. Edytor sprawdza
składnię podczas pisania. W **Wypisz rekordy** (List records) wybierz kolumnę sortowania lub wpisz jej
unikalną nazwę. Puste pole oznacza `created_at`.

**Testuj draft** sprawdza gałąź od wybranego wyzwalacza. **Testuj krok** sprawdza część
potrzebną do testu. Publikacja nadal sprawdza cały workflow. Jeśli wynik przekroczy 64 000
bajtów lub suma wyników przekroczyłaby 262 144 bajty, przed potwierdzeniem przeczytaj listę
kroków. Mogą wykonać się ponownie, także te zapisujące dane. Zmiany przypięć i wyłączanie
kroków w trakcie testu obowiązują od następnego uruchomienia.

W trakcie edycji okno umieszcza parametry kroku między dwoma panelami. **Wejście**
pokazuje, co przekazał jeden wcześniejszy krok, najpierw ten najbliższy; gdy jest ich
więcej, w nagłówku panelu można wybrać dowolny krok, z którego ten może czytać.
**Wyjście** (Output) pokazuje, co przekazał sam krok, oba z ostatniego przebiegu testowego
uruchomionego w edytorze albo z najnowszego przy otwarciu. **Tabela** (Table) układa dane w
wiersze, listę rekordów po jednym wierszu na rekord. **JSON** pokazuje je takimi, jakie
są, a **Pola** (Fields) wymienia każde pole po ścieżce ze zwykłym słowem na to, co zawiera -
text, number, list, ID: ścieżki, które czyta późniejszy krok.

Przed pierwszym przebiegiem oba panele pokazują w ten sam sposób pola, które krok
przekazuje, i je także można przeciągać; krok, do którego nic nie prowadzi, mówi **Jeszcze niepodłączony** (Not connected yet). Tabela pokazuje pierwsze 50 wierszy, dopóki **Pokaż więcej** nie rozłoży
reszty, a komórka przycięta do szerokości kolumny pokazuje całą wartość po najechaniu.

W panelach **Wejście** i **Wyjście** możesz przeciągnąć pole albo użyć przycisku
kopiowania obok niego. Wklej odwołanie, np. `{{Manual trigger.payload.thread_id}}`,
do pasującego parametru, np. wartości filtra `eq`. Przy każdym uruchomieniu
krok odczyta aktualną wartość. Wyniku z **Wyjście** możesz użyć w kolejnym
kroku. Krok nie może odczytywać własnego wyniku. Na liście skopiuj lub
przeciągnij konkretną komórkę. `{{Lookup.records.1.fields.name}}` odczyta
drugi wiersz w bieżącej kolejności. Jeśli wiersza brakuje, wynikiem jest
`null`. Wymagane pole może odrzucić taką wartość.

Wewnątrz wartości bez określonego kształtu, takiej jak
`values` mapowania albo `payload` triggera, typ jest taki, jaki pokazał przebieg.
Przycisk **Dane** oferuje wartości bez kształtu każdemu parametrowi, z **Pole w środku** (Field inside it) na
ścieżkę. Przytrzymanie przeciąganego pola przy górnej lub dolnej krawędzi formularza
go przewija, więc da się sięgnąć parametru poza widokiem.

**Przypnij krok** (Pin step) zostawia wyjście na kroku, a **Edytuj przypięte dane** (Edit pinned data) pozwala wpisać je
jako obiekt JSON o rozmiarze najwyżej 64 000 bajtów. Przebieg testowy przekazuje przypięte
dane dalej zamiast uruchamiać krok, więc wolne wywołanie modelu albo zapis do żywego
systemu robi się raz i używa ponownie. Krok decydujący o drodze nie może zostać przypięty,
a publikacja usuwa wszystkie przypięcia: opublikowana wersja zawsze uruchamia swoje
kroki. Ikona pinezki oznacza kartę, a **Odepnij krok** (Unpin step) je usuwa. **Przypnij krok** i **Odepnij krok**
są też w menu kontekstowym kroku. Przypięcie lub odpięcie nie oznacza szkicu jako
zmienionego.

Gdy ustawienia przypiętego kroku zmienią się po przypięciu, **Zmieniono po przypięciu** (Edited since pinned)
pojawia się pod kartą, w oknie kroku i w dymku przypięć, bo przypięte dane mogą już nie
pasować do tego, co krok by wytworzył. Nic nie jest odpinane za Ciebie. Przesunięcie,
zmiana nazwy ani wyłączenie kroku się nie liczą, a przypięcia sprzed tej kontroli nigdy
nie ostrzegają.

**Testuj krok** uruchamia sam krok i jest głównym przyciskiem panelu, dopóki nie ma
danych. Przebieg zachowuje tylko ten krok i kroki do niego prowadzące, a każdy z nich o
znanym wyjściu, z danych testowych albo z ostatniego przebiegu testowego, przekazuje je
zamiast działać. Reszta działa, a nic po tym kroku już nie. Krok, który zapisuje, najpierw
pyta, bo test naprawdę zapisuje. Kroku w pętli nie da się przetestować osobno, bo działa
raz na element, więc testuj pętlę. W trakcie testu kwadrat obok **Testuj krok** go
zatrzymuje. Gdy test skończy się bez uruchomienia kroku - bo go zatrzymano, run poszedł
inną gałęzią albo skończył się wcześniej - znak ostrzeżenia w tym miejscu mówi, co się
stało. Przez API to samo robi `step` w `POST /api/v1/workflow-runs`.

### Wybór zasobów { #resource-pickers }

Ustawienie, które przypina zasób, otwiera pole wyboru zamiast pola tekstowego, więc
krok nazywa realną rzecz, którą ma Twoja organizacja:

| Pole wyboru | Co przypina |
|---|---|
| **Agent** i **Wersja** (Version) | Agenta, po jego awatarze i opisie, a potem jedną z jego opublikowanych wersji, z oznaczoną wersją live oraz datą i notatką każdej, albo **Zawsze wersja live** (Always the live version). Zmiana agenta czyści przypiętą wersję, bo wersja należy do jednego agenta. Karta kroku pokazuje wtedy awatar agenta i „nazwa · v3” lub „nazwa · live” |
| **Tabela** i **Kolumny** (Columns) | [Virtual Table](virtual-tables.md), a potem kolumny, które krok odczytuje — ograniczone do bieżącego schematu tej tabeli |
| **Sekret** (Secret) | Sekret w [vault](secrets.md), przez referencję. Krok zapisuje id sekretu, nigdy jego wartość |
| **Serwer MCP** (MCP server) i **Narzędzie** (Tool) | Jeden z [serwerów MCP](mcp.md) organizacji, ze znakiem jego usługi, a potem jedno z narzędzi, które wypisał przy ostatnim teście. Wybór wymaga prawa do edycji workflow - z roli lub z udzielonego dostępu, tak jak publikacja kroku - a nie `mcp:manage`; tylko osoba zarządzająca serwerami może przetestować serwer lub dodać kolejny |

Każde pole wyboru rozróżnia jednakowo nazwane wiersze przez kontekst i oznacza
referencję, której cel zniknął. Pola wyboru **Agent** i **Sekret** mają też link do
utworzenia nowego — zawsze, nie tylko gdy lista jest pusta — natomiast pole wyboru
**Tabela** nie ma żadnego.

Gdy schemat tabeli zmieni się po powiązaniu z nią kroku, edytor sam przenosi krok
na nowy schemat, o ile każda kolumna, którą krok czyta, nadal istnieje i ma ten sam
typ - dodana kolumna albo zmiana kolumny, której krok nie czyta, nie wymaga od
ciebie niczego. Gdy czytana kolumna została usunięta albo zmieniła typ, krok
pokazuje problem, a zarówno pole **Tabela** kroku, jak i lista problemów na pasku
narzędzi oferują **Zaktualizuj do bieżącego schematu** (Update to the current schema), które zachowuje każdą wybraną
kolumnę, która nadal istnieje. Potem sprawdź, co czyta ten krok.

Edytor sprawdza też filtry, kolumny sortowania i powiązania wartości. Usuń lub zastąp zależne ustawienia używające zmienionych kolumn przed aktualizacją schematu tabeli; zbiorcza aktualizacja pozostawia takie kroki bez zmian. Powiązanie wartości całego rekordu również wymaga ręcznego przeglądu.

### Ewaluacje kroku z modelem { #evals-for-a-model-step }

Krok, na który odpowiada model - agent, **Zapytaj model** (Ask a model), **Klasyfikuj** (Classify), **Wyciągnij dane** (Extract data), **Podsumuj lub przetłumacz** (Summarize or translate) albo decyzja - ma zakładkę **Ewaluacje** (Evals): przypadki,
które powinien obsłużyć, i co powinna wtedy mówić jego odpowiedź. **Dodaj przypadek** (Add a case)
bierze wejście, z którym krok był ostatnio testowany - wejście runu i to, co
przekazały kroki przed nim - więc najpierw przetestuj krok raz, a potem nazwij
przypadek i wskaż, gdzie w odpowiedzi patrzeć (`text`, `category`, ścieżka taka jak
`structured.amount` albo nic dla całego wyjścia), i czy ma **zawierać**, **nie
zawierać** czy **równać się** wartości, bez względu na wielkość liter i spacje wokół.

**Try** uruchamia run testowy kroku dla każdego przypadku, sprawdzany i rozliczany jak
każdy inny, a każdy przypadek jest oznaczany jako zaliczony lub nie, gdy jego run się
skończy, z tym, co powiedziała odpowiedź, albo powodem, dla którego jej nie było.
Przypadek, którego run nie może wystartować - za dużo pracy w toku, wyczerpany budżet
miesięczny - jest oznaczany jako niezaliczony z powodem. Uruchamiaj przypadki po zmianie
promptu, modelu lub instrukcji. Krok mieści do 50 przypadków, a ich uruchomienie wymaga
`workflows:edit`, jak testowanie szkicu.

Te runy mierzą krok, więc nie są niczyim użyciem agenta. Dashboard dolicza ich koszt do
ewaluacji, a Aktywność pokazuje je pod **Poprawianie i ewaluacje** (Improve and evals)
i jako runy testowe. Nikt nie dostaje osobnego powiadomienia o każdym runie, który się
zakończył albo nie powiódł, ale prośba o zgodę lub odpowiedź nadal przychodzi. Agent
uruchomiony w ten sposób do nikogo nie zadzwoni. **Testuj krok** (Test step) pozostaje
użyciem osoby, która go kliknęła.

### Agenci z katalogu { #an-agent-configured-in-the-step }

**Uruchom agenta** (Run an agent) wybiera opublikowanego agenta z katalogu i przypina jego aktualną opublikowaną wersję. Możesz wybrać starszą wersję albo **Zawsze wersja live**. Przypięta wersja jest niezmienna: opublikowany workflow nadal ją uruchamia. **Zawsze wersja live** uruchamia tę wersję, która jest live w chwili uruchomienia kroku, czyli tę, którą obsługuje domyślne środowisko agenta. Jeśli ta wersja nie może się uruchomić, krok kończy się błędem z powodem i nigdy nie wraca do starszej. Karta runa pokazuje „live (v4)”, czyli wersję, która odpowiedziała. W istniejącym niekompletnym kroku **Użyj opublikowanej wersji** uzupełnia brak przed testem. Agentów tworzysz i edytujesz w Agent Builderze.

Starsze grafy z agentem skonfigurowanym wewnątrz kroku nadal działają. Edytor zachowuje tę konfigurację, dopóki świadomie nie zastąpisz jej agentem z katalogu. Nowych agentów nie buduje się w workflows. **Maks. koszt (USD)** (Max cost (USD)) nadal ogranicza wykonanie obok pozostałych budżetów.


### Gdy krok jest wolny albo zawodzi { #when-a-step-is-slow-or-fails }

W **Ustawienia** kroku sekcja **Gdy jest wolny albo zawodzi** (When it is slow or fails) ustala jego politykę. **Obsługuj błędy** (Handle errors) daje krokowi port **Error**: błąd, którego ponowienia nie rozwiązały, wychodzi
nim do kroku **Obsłuż błąd** (Handle error) albo czegokolwiek innego, co podłączysz, zamiast
kończyć run błędem. **Próby** (Tries) to łączna liczba prób kroku, a **Przerwa między próbami** (Wait between tries) i
**First wait** ustalają przerwę między próbami. Krok, którego wywołania nie da się
bezpiecznie powtórzyć, na przykład uruchomienie agenta, mówi o tym i nigdy nie jest
ponawiany. **Time limit** przerywa wywołanie po tylu sekundach. Co każde ustawienie
robi w trakcie runa, opisuje [referencja węzłów](reference/workflow-nodes.md#error-handling).

Binding do wartości bez zadeklarowanego kształtu - bieżącego elementu pętli, payloadu
triggera - oferuje pod źródłem pole **Pole w środku**, w którym wpisujesz ścieżkę
wewnątrz tej wartości, na przykład `record_id` albo `fields.Email`. Run sprawdza tę
ścieżkę, gdy krok zostaje wysłany do wykonania, bo tylko run wie, co zawiera wartość.

### Szybki log { #quick-log }

Szybki log zapisuje jedną linię w logu workflow za każdym razem, gdy krok kończy się w
przebiegu, dzięki czemu widzisz, co zrobił workflow, bez otwierania każdego przebiegu.
To ustawienie kroku. Najedź na kartę i wybierz **+ Log**: pasek **LOG** zadokuje się
przy prawej stronie karty na zewnątrz, uchwyty wyjść kroku przesuną się na jego
zewnętrzną krawędź, a każde logowane wyjście ma swój pasek. Usuń szybki log, aby
przestać logować ten krok.

**Wiadomość** to szablon o długości od 1 do 500 znaków, domyślnie
`{{step}} → {{outcome}}: {{output}}{{error}}`, więc wiersz pokazuje, co krok przekazał
dalej albo dlaczego zawiódł. Może używać:

| Odwołanie | Zapisuje |
|---|---|
| `{{step}}` | Nazwę kroku |
| `{{outcome}}` | Wyjście, którym krok wyszedł, albo `error` |
| `{{output}}`, `{{output.record.id}}` | Całe wyjście kroku jako zwarty JSON albo jedno jego pole |
| `{{input}}`, `{{input.prompt}}` | To, z czym krok wywołano, albo jedno jego pole |
| `{{error}}` | Komunikat błędu nieudanego kroku |
| `{{error.code}}`, `{{error.message}}` | Kod albo komunikat błędu |

Goła ścieżka, na przykład `{{record.id}}`, czyta wyjście, tak jak `{{output.record.id}}`.
Krok, którego wyjście ma pole o nazwie `output` lub `input`, czyta je przez korzeń, jako
`{{output.output}}`. Odwołanie, które nie daje się rozwiązać, jest puste, tak samo jak
indeks listy: ścieżki przechodzą tylko przez obiekty. Wejście jest znane, gdy krok kończy
się lub zawodzi w swojej własnej próbie; zamykający wiersz pętli i wynik, który dotarł
późno, nie mają wejścia, więc `{{input}}` nic tam nie zapisuje. Wiersz jest ucinany po
2000 znakach.

Wpisanie `{{` w wiadomości wyświetla `step`, `outcome`, `output`, `input` i `error`;
pisz dalej, a pojawią się pola samego kroku, każde z informacją, co zawiera. **{ }**
obok wiadomości wstawia jedno z tych pięciu w miejscu kursora. Odwołanie, którego krok
mieć nie może, jest podkreślone.

**Outputs** wybiera, które wyniki zapisują linię. Domyślnie każde wyjście; zaznacz
mniej, aby logować tylko je, a usuń szybki log, aby nie logować nic. Szybki log nie
jest dozwolony na kroku **Element pętli** ani **Loop yield**. Dodaj go do samego kroku
**Dla każdego** (For each): zapisuje linię przez wyjście `done`, gdy jego pętla się zamyka. Krok bez
wyjść loguje swoje błędy.

Błędy są zapisywane zawsze. Błąd, którego nie kieruje żaden port `error`, jest logowany
niezależnie od zaznaczonych wyjść, bo log służy właśnie temu, by cichy błąd przebiegu
nie przeszedł niezauważony. Błąd skierowany portem `error` podlega filtrowi **Outputs**
jak każdy inny wynik.

Wiersz nie jest zapisywany dla kroku pominiętego, wyłączonego lub nigdy nierozpoczętego,
ani dla takiego, który [ponowienie od nieudanego kroku](#running-a-workflow) ponownie
wykorzystało zamiast uruchomić. Log nigdy nie zmienia przebiegu: wiadomość, której nie
da się zapisać, jest pomijana, a przebieg toczy się dalej tak, jak by się toczył. Przebieg
testowy też zapisuje wiersze, oznaczone jako testowe, a wiersz z przypiętego kroku jest oznaczony jako przypięty.

Wiersze są przechowywane razem z przebiegiem i usuwane razem z nim, gdy retencja historii
usuwa przebieg (zob. [Ustawienia workflow](#workflow-settings)). Czytasz je na
[stronie Logs](#the-logs-page) albo, osobno dla każdego kroku, w widoku przebiegu.

## Połączenia i scope foreach { #connections-and-foreach-scope }

Krawędź rysujesz, łącząc port wyjściowy jednego węzła z portem wejściowym innego
węzła. Edytor odrzuca połączenie między portami, które niosą różne kształty, zanim je
narysuje, więc niezgodne połączenie nigdy nie ląduje na kanwie, a narysowanie
połączenia, które już istnieje, nic nie robi.

Krawędź ustala kolejność, w jakiej wykonują się kroki; nie przenosi żadnych danych.
Wartości, które krok czyta, to jego **bindingi**, opisane w sekcji
[Konfigurowanie węzła](#configuring-a-node).

Żebyś nie musiał wiązać każdego pola
ręcznie, połączenie dwóch portów, które niosą dokładnie ten sam kształt — na przykład
wyjścia Echo z wejściem Relay — wiąże też każdy input celu z polem o tej samej nazwie
na źródle. Pole, które już związałeś, zostaje nietknięte.

Gdy kształty się różnią albo port nie niesie danych, jeden wybór i tak zapada za Ciebie:
krok pracujący na jednej liście, podłączony za krokiem, który przekazuje dokładnie jedną
- **Filtruj listę** za **Wypisz rekordy** - czyta tę listę. Nic więcej nie jest wiązane i
każde źródło wybierasz sam przez **Dane**. Undo (`Ctrl`/`Cmd` + `Z`) cofa połączenie razem z jego bindingami, a późniejsze usunięcie
krawędzi zostawia jej bindingi na miejscu, więc usuń je lub zwiąż ponownie w ustawieniach kroku.

Aby usunąć połączenie, zaznacz je: kliknij linię, a zostanie narysowana grubiej i pojawi się na niej przycisk **Usuń połączenie** (Delete connection).
Naciśnij przycisk albo `Delete` lub `Backspace`, a połączenie zniknie, podczas gdy oba kroki
zostaną. Połączeń opublikowanej wersji nie można zaznaczyć, więc nie można ich usunąć.

Krok **Dla każdego** wykonuje swoje ciało raz na każdy element listy. Ciało nie jest
osobnym dokumentem - jest częścią tego samego płaskiego grafu, pokazaną osobno.
**Edytuj wnętrze pętli** (Edit loop body) na kroku, które podaje, ile kroków zawiera ciało, wchodzi do tego
widoku, a okruszki **Zakres workflow** (Workflow scope) w rogu kanwy pokazują, gdzie jesteś, od
**Workflow** w dół do pętli, którą otworzyłeś. Każdy okruszek nawiguje z powrotem na
zewnątrz.

Ciało zaczyna się od **Element pętli** i kończy na **Wynik pętli**. Każdy krok pamięta
pętlę, do której należy, więc usunięcie połączenia nigdy nie wyrzuca kroku z ciała;
krok, do którego **Element pętli** nie prowadzi, jest zgłaszany, dopóki go nie
podłączysz. Żadne połączenie nie prowadzi z pętli do ciała ani z ciała z powrotem do
pętli, która idzie dalej przez **Done**, gdy każdy element przeszedł przez ciało.
**Element pętli** i **Wynik pętli** znikają tylko razem z pętlą: usunięcie pętli usuwa
całe jej ciało, a skopiowanie jej kopiuje ciało.

Wybór kroków i źródła binding podążają za scope, w którym jesteś, a krok w ciele może czytać wszystko, co
działało przed pętlą. Co robi pętla, opisuje
[referencja węzłów](reference/workflow-nodes.md#loops).

### Równoległe gałęzie { #parallel-branches }

Każdy krok może wysłać jeden port wyjściowy do kilku kroków, a te działają w tym
samym czasie. Krok **Rozdziel** robi to samo z nazwanymi gałęziami i obiera je
wszystkie; nie ma warunku i nie może kierować błędów. Która gałąź skończy pierwsza,
nie jest określone, więc nic nie może polegać na kolejności. Narysuj odnogi i połącz
je tam, gdzie późniejszy krok potrzebuje tego, co zrobiły.

Krok z kilkoma połączeniami wejściowymi jest złączeniem (join) i nie potrzebuje
**Scal** (Merge). Uruchamia się, gdy każdy krok prowadzący do niego się zakończy, o ile
choć jedno z jego połączeń jest aktywne: odnoga, której If nie obrał, go nie
wstrzymuje. Jest pomijany, gdy żadne połączenie nie jest aktywne oraz gdy krok
prowadzący do niego zawiódł bez ścieżki błędu. Jego bindingi mogą czytać tylko
kroki, które na pewno wykonały się wcześniej, więc złączenie może czytać każdą
odnogę grupy równoległej, ale nie gałąź If, która mogła się nie wykonać.

**Scal** ma ustawienie **Czekaj na** (Wait for). **Gałąź, która się wykonała** (The branch that ran) przekazuje dalej
wyjście jedynej gałęzi, która do niego dotarła, a publikacja go odrzuca, gdy dwa
jego wejścia mogą działać razem. **Wszystkie gałęzie** (All branches) czeka na każde wejście i
przekazuje każde z nich według nazwy jako `branches`, więc kolejne kroki czytają
`branches.<nazwa>`; każde połączenie ma **Nazwa gałęzi** (Branch name). Publikacja odrzuca je, gdy
wejście może się nie wykonać - ze wskazaniem go - albo gdy może działać tylko jedno.
Podłączenie drugiej odnogi do merge'a wybiera ustawienie, którego potrzebuje graf, a
zmiana nazwy gałęzi przenosi kroki, które ją czytają, w jednym cofnięciu. Szczegóły
są w [opisie węzłów](reference/workflow-nodes.md#logic-if-and-logic-merge).

Publikacja odrzuca też graf z dwoma krokami **Wynik** (Output) albo dwoma krokami **Odpowiedz na webhook** (Respond to webhook), które mogą oba działać w jednym runie, oraz **Error handler**
zasilany przez dwa kroki, które mogą zawieść w tym samym runie. Daj każdej odnodze
własny.

Gałąź, która zawodzi bez ścieżki błędu, kończy run błędem. Kroki obok niej nie
zaczynają niczego więcej, a to, co miały w toku, jest zamykane: oczekujące
zatwierdzenia, timery i runy agentów, na których krok jest zaparkowany. Krok, który
skończy się potem, jest zapisany jako **Finished after the run stopped**, z
zachowaną pracą, a [ponowienie](#running-a-workflow) używa go zamiast robić to
jeszcze raz. Status runa wynika z jego aktywnych kroków, więc gałąź czekająca na
zatwierdzenie jest widoczna, nawet gdy inna jeszcze działa.

Budżet runa jest wspólny. Każdy krok, który wydaje, i każdy workflow, który
wywołuje, czerpie z tego, co limit zostawia po wydatkach i po tym, co trzymają inne
kroki w toku, nigdy więcej niż własne `max_cost_usd`. Krok, który zastaje resztę
w rękach swoich sąsiadów, czeka i pyta ponownie, za każdym razem nieco później,
zamiast dostać całą resztę. Rezerwacja kończy się, gdy krok, który ją wziął, się
zakończy.

Rodzeństwo kroków AI działa równolegle pod budżetem runa tylko wtedy, gdy
każdy ma własne `max_cost_usd`: krok bez niego trzyma całą resztę, więc sąsiedzi czekają,
aż się zakończy.

O tym, ile gałęzi działa naraz, decyduje worker, nie run. Nie ma limitu na run, więc
gałęzie jednego runa mogą zająć każdy slot workflow workera,
`WORKER_WORKFLOW_CONCURRENCY` (domyślnie pięć, zobacz
[Konfiguracja](configuration.md)), a reszta czeka w kolejce. Run, na który ktoś
czeka, wyprzedza ten, który wystartował sam. Szerokie rozgałęzienie w jednym runie
spowalnia więc inne runy na tym workerze; niech będzie tak szerokie, jak wymaga
praca.

## Informacja zwrotna walidacji { #validation-feedback }

Edytor sprawdza graf podczas edycji. Przed testowaniem niekompletne kroki mają neutralny znacznik konfiguracji, a kanwa pokazuje **Dokończ konfigurację** (Finish setup). Rozwiń znacznik, aby zobaczyć listę i przejść do kroku. Podsumowanie obok kanwy wymienia te same problemy - wyciszone do pierwszego testu lub publikacji, potem bursztynowe - a kliknięcie problemu otwiera jego krok. Testowanie lub publikacja ujawnia błędy, a opuszczenie pustego wymaganego pola pokazuje komunikat przy nim. Publikacja pozostaje zablokowana do usunięcia wszystkich problemów walidacji.

Ustawienia kroku pozostają krótkie. To, czego krok potrzebuje, i to, co już ustawiłeś,
widać od razu; opcjonalne ustawienia wciąż z wartościami domyślnymi czekają za
przyciskiem, który je liczy - **3 more options** - i wysuwa je nad sobą, dopóki nie
wybierzesz **Mniej opcji** (Fewer options), a to, jak krok działa, czeka w zakładce **Ustawienia**. Wymagana wartość, której jeszcze nie podano, nie jest oznaczana przy polu,
dopóki nie opuścisz tego pola albo nie spróbujesz uruchomić lub opublikować: znacznik
kroku na kanwie mówi o niej od początku. Opis, który tylko powtarza
nazwę pola, jest podpowiedzią przy nazwie zamiast wiersza pod polem.

Komunikaty nazywają konkretną usterkę: wymagany input bez wartości, input ustawiany
przez więcej niż jedno źródło, połączenie, którego porty niosą różne kształty, krok,
którego nie da się osiągnąć od startu, pętlę z powrotem do wcześniejszego kroku,
wartość, która czyta krok niewykonany na każdej prowadzącej tutaj ścieżce, albo
połączenie, które przekracza granicę ciała pętli — do środka lub na zewnątrz.

!!! info "Kontrola edytora to podgląd; publikowanie jest autorytetem"

    Walidacja w edytorze to szybkie lustro reguł, które wymusza serwer. Istnieje po
    to, by złapać problem, gdy na niego patrzysz, ale nigdy nie jest ostatnim słowem:
    publikowanie ponownie uruchamia pełną walidację na serwerze, a problem, który
    edytor przeoczył, jest pokazywany tak samo, przy węźle lub polu, do którego
    należy.

## Autozapis i banner konfliktu rewizji { #autosave-and-the-revision-conflict-banner }

Twój draft zapisuje się sam. Krótka przerwa po tym, jak przestajesz edytować,
zapisuje bieżący graf, a status pod tytułem, za tagami, to odzwierciedla — **Niezapisane zmiany** (Unsaved changes),
gdy zapis oczekuje, **Zapisywanie…** (Saving…), gdy trwa, **Zapisano** (Saved), gdy się dokona, i **Nie udało się zapisać - spróbujemy ponownie** (Save failed — will retry), gdy się nie dokonał.

Każdy zapis jest zapisywany względem rewizji, którą otworzyłeś, więc draft edytowany
w dwóch miejscach naraz nie może po cichu nadpisać. Gdy to się zdarza, edytor podnosi
banner zatytułowany **Ktoś inny też edytował ten workflow** (Someone else also edited this workflow): *They saved changes while you were editing. Keep your changes, or load
their version and lose your unsaved edits.* Wybierasz:

- **Zachowaj moje zmiany** (Keep my changes) — zachowaj swoją wersję i zapisz ją nad tą zapisaną gdzie indziej.
- **Wczytaj ich wersję** (Load their version) — odrzuć niezapisane zmiany i weź ostatnio zapisany draft.

## Publikowanie wersji i historia wersji { #publishing-a-version-and-version-history }

Konfiguracja uprawnień automatyzacji wymaga sesji członka: publikowanie triggera webhook, harmonogramu, tabeli, formularza, GitHub, e-mail lub kanału, włączanie jego ekspozycji, rotacja sekretu lub linku formularza, zmiana harmonogramu i wybór workflow obsługi błędów. Klucze API organizacji mogą publikować ręczne workflow, rozpoczynać dozwolone przebiegi i wstrzymywać automatyzację; nie mogą zachować uprawnień użytkownika wystawiającego klucz na przyszłe zdarzenia. W instalacji przedpremierowej istniejącą automatyzację opublikuj ponownie z zaufanej sesji członka; historyczne wiersze nie zapisują pochodzenia klucza publikującego.

Kroki MCP sprawdzają aktualną widoczność połączenia, dostęp grup i granty do zasobu oraz `allowed_tools` przy publikacji i wykonaniu. Pusta lista nie pozwala na żadne narzędzia. Odebranie dostępu po publikacji blokuje wykonanie przed odczytem sekretów i kontaktem z serwerem.

Ekstrakcja DOCX czyta XML strumieniowo i zatrzymuje się na skonfigurowanym limicie znaków, z ograniczeniem rozpakowania i zagnieżdżenia. Egzekwowanie limitu nie wymaga zbudowania całego drzewa dokumentu.


Historia ładuje po 50 wpisów metadanych; **Więcej** pobiera starsze wersje. API
przyjmuje `before` i `limit` (1–100), zwracając `next_before`, dopóki istnieją
starsze wersje. Graf jest pobierany dopiero przy otwarciu wersji. Błąd strony
można ponowić bez utraty już wczytanych wpisów.

**Opublikuj** zamraża bieżący draft jako niezmienną wersję, która działa — wersja nigdy
nie jest zmieniana po utworzeniu. Okno publikowania mówi, którą wersję utworzy, i przyjmuje opcjonalną
**Opis wersji** (Release note) opisującą, co się zmieniło; gdy draft nie zmienił się od aktywnej
wersji, mówi to najpierw. Jeśli graf wciąż ma problemy, publikowanie jest
zablokowane z **Fix the problems below before publishing**, więc wersja, która by nie
przeszła walidacji, nigdy nie powstaje.

Niektóre rzeczy warto sprawdzić, choć nie są błędem, i oznacza je bursztynowy znak na
kroku: wynik **Poproś o zatwierdzenie** (Ask for approval), który nigdzie nie prowadzi, albo krok wybierający
między wyjściami, z których żadne nigdzie nie prowadzi. Run po prostu się tam kończy.
Okno publikacji też je wymienia, ale nigdy nie blokują testu ani publikacji.

Publikowanie nie kończy Twojej edycji. Draft istnieje dalej niezależnie od każdej
opublikowanej wersji, więc edytujesz go od razu dalej. **Wersje** pod **Więcej** w nagłówku edytora
otwiera każdą opublikowaną wersję wraz z jej release note, a aktywną oznacza **Live**. **Zobacz** (View) otwiera
wcześniejszą wersję tylko do odczytu - opublikowana wersja jest tylko do odczytu, a
aby wprowadzić zmiany, edytujesz draft dalej.

Aby wrócić do opublikowanej wersji, otwórz ją przez **Zobacz** i wybierz **Przywróć do wersji roboczej** (Restore to draft). Po potwierdzeniu draft przejmuje graf tej wersji, a wszystko, co w drafcie
było nieopublikowane, przepada. Sama wersja się nie zmienia i nic nie zostanie
opublikowane, dopóki znowu nie opublikujesz draftu. Undo zaczyna od nowa od
przywróconego grafu. Jeśli ktoś zmienił draft od chwili, gdy go otworzyłeś,
przywrócenie zostaje odrzucone z tym samym bannerem konfliktu, który zgłasza zapis,
zamiast nadpisać jego zmianę. Przywrócenie wymaga `workflows:edit` na tym workflow,
a zarchiwizowanego workflow nie da się przywrócić. Każde przywrócenie trafia do
[dziennika audytu](governance.md) jako `workflow.version_restored`.

**Porównaj ze szkicem** (Compare with draft) w podglądzie wersji rysuje wersję i szkic na jednym
płótnie: każdy krok, który szkic dodał, zmienił albo usunął, jest oznaczony na swojej
karcie, a lista obok wymienia każdy zmieniony krok z tym, co się w nim zmieniło -
ustawienie, wejście, nazwę, notatkę lub wersję, czy jest wyłączony i co robi, gdy
działa wolno albo zawodzi. Przesunięcie kroku i przypięte dane testowe nie są
zmianami. **Pokaż tę wersję** (Show this version) wraca do samej wersji.

## Ustawienia workflow { #workflow-settings }

**Ustawienia** grupuje czas i obsługę błędów, historię i retencję oraz limity w rozwijanych sekcjach. Sekcje ze zmienionymi wartościami są początkowo otwarte. Strona uruchomień zaczyna się od karty na każdy workflow - ostatnie 30 dni, po jednym kafelku na dzień, udział zakończonych i ostatnie uruchomienie - a pod nimi jest historia; **Wyniki opublikowanych wersji** (Live performance) rozwija statystyki opublikowanych uruchomień. Runs i Logs trzymają dodatkowe kontrolki pod **Filtry**. Odrzucony filtr uruchomienia z linku automatycznie odsłania swoje pole i błąd.

Zarówno wspólna historia wszystkich workflow, jak i historia jednego workflow
pokazują krótki identyfikator runa. Wybierz go, aby otworzyć run. Użyj przycisku
kopiowania w wierszu historii lub w nagłówku szczegółów runa, aby skopiować pełny UUID.

Wyniki inline mają wspólne limity: `WORKFLOW_RUN_MAX_INLINE_RESULT_BYTES` (64 MiB na run) i `WORKFLOW_ORG_MAX_INLINE_RESULT_BYTES` (1 GiB łącznie dla zachowanych runów). Rezerwacje obejmują kompaktowe wyniki prób, również syntetyczne wyjścia pętli, oraz możliwe kopie w wyniku runa, odpowiedzi webhooka i błędzie. Nie mierzą fizycznego storage PostgreSQL ani nie zastępują polityki całego deploymentu. Małe końcowe rekordy błędu mogą przekroczyć pełny limit, aby zamknąć przebieg. `WORKFLOW_INLINE_RESULT_LIMIT` nie da się ominąć routingiem błędów; koszty pozostają, efekty nie są automatycznie ponawiane. Handler mógł już wykonać działanie przed odmową zapisu wyniku. Użyj referencji do plików albo retencji historii, która zwalnia rezerwacje.

Wznowiony agent zachowuje ciaśniejszy limit: zapisany na pauzie albo sumę dotychczasowego kosztu i aktualnie pozostałego budżetu workflow. Wydatki równoległych gałęzi podczas oczekiwania na approval nie przywracają dawnego zapasu. Każdy przypadek eval zużywa jednostkę limitu runów, również wewnątrz paczki; wyczerpane przypadki są zapisane jako refused. Pierwsza rezerwacja żądania HTTP jest zaliczana pierwszemu przypadkowi.

Przypięte wyniki importują zagnieżdżone referencje plików po sprawdzeniu aktualnego dostępu. Admission i retencja współdzielą blokadę cyklu życia pliku: zatwierdzony import chroni producenta, a retencja ponawia sprawdzenie po oczekiwaniu na blokadę. Przykłady edytora zachowują dane najnowszego runa mimo opóźnionych starszych odpowiedzi; wklejanie zachowuje notatki, a mieszane zmiany notatek i stepów są stosowane razem.

Migracja `0231_workflow_result_bytes.py` odtwarza liczniki z istniejącego nieskompresowanego tekstu JSON, konserwatywnie względem nowych kompaktowych rezerwacji. Na czas backfill zatrzymaj zapisujące API i workery. Historie przekraczające kwotę pozostają zachowane, ale blokują kolejne duże wyniki do sprzątnięcia lub zwiększenia limitu. Nie odtwarza to wcześniej usuniętych treści.

Rezerwacje obejmują także początkowe wejście runa, snapshot draftu w trybie testowym i każdy zapisany payload wznowienia Wait. Admission i resume rezerwują bajty przed zapisem lub wybudzeniem kroków; odmowa zwraca `WORKFLOW_INLINE_STORAGE_LIMIT` (429). Link resume uwierzytelnia przed odczytem body. Migracja `0232_workflow_input_bytes.py` dodaje istniejące payloady do liczników, zachowując wyniki i opłaty. Na czas backfillu zatrzymaj zapisujące API i workery; organizacja już przekraczająca limit musi usunąć zachowaną historię albo zwiększyć limit przed kolejnymi zapisami.

Drafty, opublikowane wersje i zachowane importy chronią wskazane pliki przed retencją. Usunięcie workflow-producenta jest odrzucane, dopóki inne workflow wskazuje jego pliki; usuń odwołania albo zarchiwizuj workflow. Edycja, admission, importy i cleanup współdzielą blokadę cyklu życia organizacji. Usunięcie sprawdza zależności runów przed usunięciem triggerów i próbuje wyrejestrować hook GitHub przez istniejącą integrację konta; błędy dostawcy pozostają w logach.

Combine by key przyjmuje skalarne klucze i odrzuca listy lub obiekty bez retry. Tworzenie eval cases serializuje kontrolę limitu i nadawanie pozycji. Dashboard sumuje wszystkie widoczne workflow, również powyżej 500, a zakończenie runa odświeża listę plików niezależnie od czasu odczytu kroków.

Zagnieżdżone importy są deduplikowane po ID pliku i ograniczone przez `WORKFLOW_GRAPH_MAX_BINDINGS` przed walidacją w bazie.

Run źródłowy zostaje, gdy trwa jego retry albo inny zachowany run importuje któryś z jego plików. Zakończenie retry nie unieważnia plików nadal wskazywanych przez jego kroki.

**Ustawienia** w menu **Więcej** w nagłówku edytora zawierają to, z czym workflow jest uruchamiany, a nie
to, co robi. Należą do workflow, nie do wersji: zmiana dotyczy każdego przebiegu
rozpoczętego po niej, a publikacja je zachowuje.

- **Strefa czasowa** (Timezone) - w niej czytane jest wyrażenie cron harmonogramu, także przy zmianie
  czasu, i w niej pisze krok **Data i czas** (Date & time), który nie wskazuje własnej strefy.
  Przebieg zachowuje tę ustawioną w chwili startu. Bez ustawienia UTC. Pole mówi,
  która jest tam teraz godzina, i odrzuca strefę, której przeglądarka nie zna.
- **Default deadline** - termin, który dostaje przebieg, gdy to, co go uruchamia, nie
  podaje żadnego.
- **Workflow błędów** (Error workflow) - opublikowany workflow zaczynający się od **Po błędzie workflow** (On failure of a workflow), uruchamiany raz, gdy przebieg zawiedzie. Zobacz
  [Gdy inny workflow zawiedzie](#when-another-workflow-fails).
- **Keep runs for** i **Przechowuj udane runy** (Keep runs that succeeded) - codzienne sprzątanie usuwa
  przebieg i zapisane przez niego pliki po tylu dniach od jego końca, a udany przebieg
  następnego dnia, gdy udanych się nie przechowuje. Bez ustawienia przebiegi zostają
  na zawsze.

**Limity** (Limits) ograniczają, co jego runy robią naraz i ile wydają, ponad własnymi
limitami każdego kroku - w tym pułapem kosztu kroku agenta:

- **Runy działające naraz** (Runs under way at once) - prawdziwy run uruchomiony ponad limit jest odrzucany
  z `429`, dopóki któryś się nie skończy. Nadawca webhooka lub GitHub dostaje prośbę
  o ponowienie, harmonogram czeka na kolejny takt, a zdarzenie tabeli lub odpowiedź z formularza ponad
  limit są odrzucane. Skrzynka jest czytana ponownie minutę później, niezależnie od odstępu, więc wiadomość czeka
  na koniec runu - chyba że limit zajmują runy czekające na zatwierdzenie: wiadomość jest
  wtedy pomijana dla tego workflow, a dziennik audytu to zapisuje
  (`workflow.mail_message_skipped`). Runy testowe
  nie są ani liczone, ani wstrzymywane.
- **Most one run may spend** - własny budżet runu, ciaśniejszy z niego i budżetu
  wersji: run, który go osiągnie, zatrzymuje się przed kolejnym krokiem, poza budżetem.
- **Most its runs may spend a month** - liczony w miesiącu kalendarzowym w UTC,
  łącznie z runami testowymi. Po osiągnięciu żaden run nie startuje - `402` - dopóki
  nie zmieni się miesiąc albo budżet nie zostanie podniesiony. Strona runów pokazuje
  wydatki miesiąca na tle budżetu.

Przez API zastępuje je `PUT /api/v1/workflows/{id}/settings`.

Retencja usuwa treść i pliki przebiegów, lecz zachowuje kwoty oraz czas przyjęcia
przebiegu na potrzeby miesięcznego rozliczenia budżetu. Usunięcie historii nie
odnawia miesięcznego budżetu workflow. Kosztów usuniętych przed wprowadzeniem
tego rozliczenia nie można odtworzyć.

## Uruchamianie workflow { #running-a-workflow }

**Testuj draft** w nagłówku edytora od razu uruchamia szkic, nigdy opublikowaną wersję - `Ctrl`/`Cmd` + `Enter` też -
najpierw prosząc o pola, które deklaruje wyzwalacz Manual albo API. Run pokazuje się
potem na kanwie na bieżąco. Plakietka w rogu każdego kroku mówi, na jakim jest etapie -
**Oczekuje** (Pending), **Uruchamia się** (Starting), **W toku** (Running) z bieżącym czasem, **Czeka** (Waiting), **Nieudany** (Failed),
**Wymaga uwagi** (Needs attention), **Pominięty** (Skipped) albo **Niewykonany** (Not reached) - a krok, który się udał, pokazuje,
ile trwał. Połączenie prowadzące do działającego kroku jest animowane, przebyta ścieżka
zmienia kolor na zielony, a gałąź, którą run nie poszedł, blednie. Krok, który
zawiódł, pokazuje błąd pod swoją kartą i raz się trzęsie.

Połączenie mówi, ile elementów nim przeszło, gdy krok przed nim przekazał listę, a
pasek na dole mówi, jak run stoi, z **Otwórz run** do jego strony. Dopóki run trwa,
kwadrat obok **Testuj draft** go zatrzymuje, bez pytania. Kanwa zachowuje run po jego końcu, a edycja
szkicu zachowuje stany jego kroków: krok zmieniony od runa albo dodany nie pokazuje
żadnego, a pasek mówi **Draft zmieniono od ostatniego runa** (Draft changed since last run), nadal z **Otwórz run**.
Przesunięcie karty, zmiana nazwy i przypięcie danych nie liczą się jako edycja.

Gdy przebieg testowy zawiedzie, pasek oferuje **Kontynuuj** (Continue). Uruchamia on przebieg
testowy bieżącego szkicu od nieudanego kroku: kroki przed nim, których od tego czasu nie
zmieniono, przekazują to, co wytworzyły w nieudanym runie, i widnieje przy nich
**Użyty ponownie** (Reused), a nieudany krok i wszystko po nim działa. Poprawiasz więc krok i idziesz dalej
od niego, bez ponownego uruchamiania wcześniejszych.

Kroki decydujące o drodze - gałąź,
pętla, zatwierdzenie, decyzja - działają ponownie, więc zatwierdzenie pyta jeszcze raz,
a decyzja może pójść inną drogą. Błąd wewnątrz pętli wznawia od pętli.

Pętla przed nieudanym krokiem
wykonuje całe swoje ciało ponownie dla każdego elementu, więc e-mail, żądanie albo zapis
do tabeli w niej dzieje się jeszcze raz; zmiana w ciele pętli liczy się jako zmiana pętli. **Kontynuuj** nie
jest oferowane, gdy zawiódł sam wyzwalacz albo wejście runa zawiera plik. **Testuj draft**
zawsze startuje od początku, a **Ponów od nieudanego kroku** (Retry from failed step) ponawia własną wersję
nieudanego runa. Na liście runów kontynuowany run widnieje jako **Draft (test) ·
continued from** jego krok.

Krok, który poczekał i poszedł dalej, liczy jedną próbę, nie dwie.
**Testuj draft** czeka, dopóki zmiana się zapisuje, i mówi, czemu nie może ruszyć, gdy szkic
ma problemy.

**Runy** w nagłówku edytora i ikona runów na karcie workflow otwierają jego runy,
od najnowszego, każdy z jego statusem, tym, czy uruchomił draft czy opublikowaną
wersję, co go uruchomiło, kiedy, jak długo trwał i ile kosztował. **Uruchom run** (Start a run)
uruchamia run ręcznie: **Przetestuj wersję roboczą** (Test the draft) uruchamia draft w obecnym stanie, a
**Opublikowana wersja** (Published version) uruchamia żywą wersję. Jego **Wejście (JSON)** (Input (JSON)) to to, co krok
**Input** workflow przekazuje dalej jako `payload`.

Nad listą **How it ran** podsumowuje prawdziwe runy z ostatnich 7, 30 lub 90 dni: ile
się uruchomiło i ile zawiodło, jaki odsetek zakończonych się udał, typowy czas i czas,
w jakim kończy się 95 na 100, oraz ile kosztowały w poszczególne dni. Karta kosztu
podaje też wydatki z tego miesiąca, łącznie z runami testowymi, na tle miesięcznego
budżetu workflow - na czerwono, gdy jest wyczerpany. **Według kroków** (By step) pokazuje, skąd
wziął się czas, koszt i błędy, od najdroższych. Przez API to
`GET /api/v1/workflows/{id}/stats?days=30`.

Jeśli workflow w tym okresie prosił osobę o zatwierdzenie, sekcja **Zatwierdzenia
(Approvals)** podsumowuje, jak ludzie zdecydowali: **Zatwierdzone bez zmian (Approved as
proposed)**, **Zmienione przed zatwierdzeniem (Edited before approval)** z medianą tego,
jaką część tekstu zmieniły poprawki, **Odrzucone (Rejected)**, ile próśb **wygasło**,
oraz **Czas do decyzji (Time to decide)**, typowy i taki, w jakim zapada 95 na 100.
Tabela podaje te same liczby dla każdego kroku zatwierdzenia.

Okno to te same dni, liczone od chwili, gdy osobę o coś zapytano, a runy testowe są
pominięte. Odsetek zatwierdzonych i odsetek zatwierdzonych bez zmian (w API
`acceptance_rate` i `unchanged_rate`; karta pokazuje drugi) liczy się z próśb, o których
zdecydowano, czyli zatwierdzonych lub odrzuconych: prośba, która wygasła albo została
anulowana wraz z runem, nie doczekała się decyzji, więc jest policzona, ale nie wchodzi
do odsetków. Krok, którego nie można edytować, liczy się jako zatwierdzony bez zmian.
Liczby podają, co się stało, i niczego nie oceniają.

Liczby są per krok i per dzień, nie per rodzaj wiadomości. Aby porównać kategorie,
skieruj każdą do własnego kroku zatwierdzenia.

To, jak bardzo poprawka coś zmieniła, mierzy się raz, w chwili decyzji, tym samym
narzędziem co [`text.compare`](reference/workflow-nodes.md#text-compare), znak po znaku:
`0`, gdy osoba zatwierdziła propozycję bez zmian w kroku, który można edytować, aż do
`1`, gdy nic z niej nie zostało. Krok, którego nie można edytować, odrzucenie i
wygaśnięcie nie mają takiej liczby. Poprawka rozstrzygnięta, zanim zatwierdzenia zaczęto
mierzyć, też jej nie ma i nie wchodzi do mediany, zamiast liczyć się jako brak zmian;
gdy w okresie nie zmierzono żadnej poprawki, karta pokazuje **Zmiany nie zmierzono** (Change not measured)
(„Nie zmierzono zmiany”).

Te same liczby przychodzą przez API w bloku `approvals` statystyk. Dla wszystkich
workflow, które widzisz, w wybranych datach, `GET
/api/v1/workflow-approvals/stats?from=2026-10-01&to=2026-10-31` podaje sumy i pięć
workflow z największą liczbą próśb, a pokazuje je karta **Wyniki zatwierdzeń (Approval
outcomes)** na [dashboardzie](console.md#the-dashboard).

Karta **Workflow** na dashboardzie sumuje to samo dla każdego workflow, który
widzisz, w okresie ustawionym na dashboardzie: runy, błędy, koszt i pięć najczęściej
uruchamianych. Nad nimi liczy runy, które czekają teraz na człowieka - na
zatwierdzenie albo krok wymagający uwagi - niezależnie od tego, kiedy się zaczęły.
Przez API to `GET /api/v1/workflows/summary?from=2026-10-01&to=2026-10-31`.
Liczby z podziałem na dni, które pokazują karty na stronie uruchomień, daje
`GET /api/v1/workflows/run-days?days=30`.

Run otwiera się na czasie trwania, koszcie (wydatek poniżej $0.0001 pokazuje się jako `<$0.0001`, nie zero) i liczbie wykonanych kroków, a potem na
błędzie, którym się zakończył, jeśli taki był. Obok jest graf, który wykonał,
narysowany tak, jak edytor rysuje run: plakietka każdego kroku, jego próby i błąd oraz
wyszarzone kroki, do których nigdy nie dotarł. Rusza się tylko strona otwarta w
trakcie runu; otwarta później jest nieruchoma. **Otwórz wnętrze pętli** (Open loop body) pokazuje w ten
sam sposób iteracje pętli.

Pod grafem **Przebieg w czasie** (Timeline) rysuje każdy krok jako pasek tam, gdzie naprawdę
działał, więc widać, co zajęło czas; czekanie jest kreskowane, ponowiony krok
bursztynowy, a nieudany czerwony. Przesuń **Moment przebiegu** (Moment of the run), by zobaczyć
graf z tamtej chwili. W nieudanym runie wyróżnia się krok, który zawiódł, a reszta
schodzi na dalszy plan.

Odpowiedź runa - jego tekst, wynik strukturalny, fragmenty, na których się oparł, i
liczba utworzonych plików, z samym JSON-em pod **Surowy wynik** (Raw output) - oraz każdy wykonany
krok, iteracja po iteracji, są obok.

Lista zawiera kroki, które się zaczęły, w kolejności startu. Błędy pozostają
widoczne, nawet jeśli krok zawiódł przed startem. Pozostałe kroki, które się nie
zaczęły, widać tylko na kanwie; pominięte są wyszarzone. Kliknięcie wiersza kroku
w pętli pokazuje jego wejście i wyjście w tej iteracji.

Trwający run odświeża się co kilka sekund. **Anuluj run** blokuje uruchamianie kolejnych kroków i wycofuje pracę z kolejki, w tym liczniki czasu. Rozpoczęta już praca zewnętrzna może trwać dalej, także w sandboxie. Szczegóły anulowanego runu pokazują kroki oczekujące na wynik i odświeżają się, dopóki trwa choć jedna próba. Kroki pozostają na liście, jeśli wynik próby jest niepewny.

Anulowanie zatrzymuje też agenta, który pracuje. W ciągu kilku sekund jego worker anuluje
agenta wraz z trwającym żądaniem MCP i nie zaczyna się już żadne żądanie do modelu ani
wywołanie narzędzia. Na sprzątanie jest do 30 sekund, potem krok i run agenta kończą się z
zapisanym kosztem.

Aby zatrzymać agenta jednego kroku i nie przerywać runu, wybierz
**Zatrzymaj agenta** przy tym kroku albo wywołaj
`POST /api/v1/workflow-runs/{id}/steps/{node_run_id}/stop`. Wymaga to tego samego dostępu co **Anuluj
run**. Krok kończy się błędem `AGENT_STOPPED` i nie jest ponawiany: działa jego gałąź błędu
albo run kończy się niepowodzeniem. Agent, który skończył, zanim dotarło zatrzymanie,
zachowuje wynik.

Jeśli zatrzymanie przerwało wywołanie, które mogło coś zmienić, nikt nie może potwierdzić
jego skutku. Krok ma wtedy wynik niepewny, a nie błąd: wymaga uwagi, a w anulowanym runie
pozostaje na liście. AgenticOS sam nie powtarza takiego wywołania. Sprawdź jego skutek,
zanim ponowisz run.

W sekcji **Pliki** pobierzesz to, co zapisał run, na przykład wyrenderowaną stronę albo wynik skryptu.

Gdy agent w workflow zada Ci pytanie, wybierz **Odpowiedz** w
[Inbox](console.md#the-inbox) w widoku **Wszystkie** lub **Czeka na Ciebie**. Link otwiera
run i przenosi fokus do formularza odpowiedzi dla oczekującego kroku. Jeśli
czeka kilka kroków, każdy ma osobny wpis. Dostajesz też powiadomienie: osoba,
której zadano pytanie, otrzymuje powiadomienie **Zatwierdzenia i pytania w przepływach**
(Workflow approvals and questions), które podaje agenta i workflow i otwiera run.

Run czekający na krok [**Ask for approval**](reference/workflow-nodes.md#human-approval)
widać w skrzynce odbiorczej osoby zatwierdzającej oraz w zakładce **Zatwierdzenia (Approvals)**
w Activity. Wybierz **Sprawdź propozycję**, aby otworzyć dokument i podjąć decyzję
w oknie przeglądu. Markdown otwiera się jako sformatowany tekst. Jeśli krok
zezwala na edycję, wybierz **Edytuj**, aby zmienić Markdown, lub edytuj propozycję
w zwykłym tekście bezpośrednio. Przed zatwierdzeniem swojej wersji możesz użyć
**Przywróć oryginał (Restore original)** lub **Pokaż zmiany (Show changes)**.

Gdy run czeka na człowieka, jego strona to pokazuje. Na liście kroków czekający
krok ma pod swoim czasem napis **Czeka na decyzję** (Waiting for a decision) lub
**Czeka na odpowiedź** (Waiting for an answer). Panel **Czeka na Twoją decyzję**
(Waiting on your decision) nad kanwą wymienia to, o czym możesz tam zdecydować:
prośbę kroku **Poproś o zatwierdzenie** albo zapisu przez
[**Call an MCP tool**](reference/workflow-nodes.md#mcp-call) oraz wywołanie
narzędzia, na którym zatrzymał się agent w kroku agenta. To ostatnie jest
zatwierdzeniem samego agenta, o którym decydują osoby dopuszczone przez ustawienia
zatwierdzeń agenta, więc jest też w zakładce **Zatwierdzenia (Approvals)**.
Pytania zachowują swój formularz odpowiedzi poniżej.

Krok przekazuje wtedy
dalej `final`, `original` i `edited`, więc kolejny krok wysyła to, co osoba
zatwierdziła. Decydujący, którego krok nie wskazuje, widzi propozycję tylko do odczytu, a
prośba rozstrzygnięta ze zmienioną wersją ma pod **Zdecydowane (Decided)** znacznik
**Zmieniono (Edited)**.

W samym runie zakończony krok zatwierdzenia zaczyna się od tego, kto i kiedy zdecydował -
**Zatwierdzone przez** albo **Odrzucone przez** osobę i czas - same decyzję i czas, gdy
konta już nie ma albo czytelnik nie może przeglądać członków - nad wynikiem kroku. Gdy zatwierdzający zmienił propozycję,
**Pokaż zmiany (Show changes)** porównuje obie wersje. Prośba, która wygasła albo została
anulowana razem z runem, mówi o tym zamiast tego.

Gdy krok wymienia **Sposoby zatwierdzenia** (Ways to approve), kolejka pokazuje po jednym przycisku na każdy, z
etykietą, którą napisał autor, zamiast **Zatwierdź** (Approve); **Odrzuć** (Reject) zostaje. Każdy sposób
jest portem wyjściowym kroku, więc workflow idzie dalej tym, który wybrał zatwierdzający,
a zdecydowany wiersz go wymienia. Edycja idzie z dowolnym naciśniętym przyciskiem.


Na liście test całej wersji roboczej ma **Wersja robocza (test)** (Draft (test)), [test jednego kroku](#a-steps-data-pinning-and-testing-one-step)
**Test kroku** (Step test) z nazwą kroku, a prawdziwy przebieg **Opublikowana** (Published). **Wersja** może
pokazać same testy kroków albo je pominąć.

Przebieg uruchomiony z konsoli albo przez HTTP API ma **Konsola lub API** (Console or API). **Status**, **Wersja**, **Uruchomione przez** (Started by) i **Uruchomione** (Started) (ostatnia godzina, doba, tydzień
albo 30 dni) zawężają przebiegi, a lista odpowiada po
jednej stronie naraz; każdy filtr trafia do adresu, więc przefiltrowaną listę można
podlinkować. **Runy** na liście workflow pokazuje przebiegi wszystkich workflow
razem. Na stronie przebiegu kliknięcie kroku pokazuje jego **Wejście** i **Wyjście** z
tego przebiegu. Wiersze, które zapisał [szybki log](#quick-log) kroku, widać pod krokiem.

**Ponów od nieudanego kroku** rozpoczyna nowy przebieg tej samej wersji z tym samym wejściem. Wykorzystuje wyniki zakończonych kroków i wywołań bloku Pythona, nie powtarzając ich zapisów. Pętla działa ponownie i wykorzystuje zakończone pomyślnie kroki każdego elementu. Krok Resume link generuje nowy adres: adres poprzedniego przebiegu nie może wznowić nowego. Krok użyty ponownie pokazuje **Użyty ponownie**, nigdy **W toku**, z czasem, jaki zajął w runie, który go wykonał, i linkiem do tego runa; podsumowanie runa liczy kroki użyte ponownie. Krok, który w przebiegu testowym przekazał przypięte dane, pokazuje **Przypięty** (Pinned).

Nieudany krok **Uruchom agenta** pokazuje **Otwórz run agenta** (Open agent run), który otwiera własny run agenta z każdym wywołaniem modelu i narzędzia aż do błędu, oraz **Numer referencyjny błędu** (Error reference) do podania, gdy pytasz o ten błąd.

**Debuguj w edytorze** (Debug in editor) przypina do kroków wersji
roboczej to, co każdy krok poza pętlą przekazał w tym przebiegu, więc przebieg
testowy zaczyna od miejsca, w którym tamten był. Przez API ponawia `POST
/api/v1/workflow-runs/{id}/retry`, a `GET /api/v1/workflow-runs` przyjmuje
`status`, `mode`, `triggered_by`, `created_after` i `created_before`.

**Rozstrzygnij** (Resolve) pojawia się przy kroku wymagającym uwagi, dopóki jego run jest aktywny.
Krok wymaga uwagi, gdy mógł zadziałać, a nikt nie widział jego końca, albo gdy
przestał czekać i nic już go nie obudzi. Okno nazywa krok i mówi, o który przypadek
chodzi. **Uruchom ponownie** (Run it again) kolejkuje krok do nowej próby w tym samym runie, a przy
kroku, który mógł coś zapisać, ostrzega, że to może zrobić to dwa razy. **Uznaj za nieudany** (Treat it as failed) to **Przejdź jego ścieżką błędu** (Take its error route), gdy krok kieruje swoje błędy albo leży w
pętli, albo **Zakończ run błędem** (Fail the run). Jeśli krok zgłosił wynik po tym, jak go porzucono,
**Użyj tego wyniku** (Use that result) idzie dalej od niego. Nic innego w runie nie jest ruszane, więc
sąsiednie kroki, zatwierdzenia i timery toczą się dalej.

Krok może rozstrzygnąć tylko osoba, która uruchomiła run, albo edytor workflow, a w
runie testowym tylko edytor może rozstrzygnąć krok albo ponowić run. Anulowany run
ponawia tylko osoba, która go uruchomiła, albo edytor, czyli ci, którzy mogli go
anulować. Przez API służy do tego `POST
/api/v1/workflow-runs/{id}/steps/{node_run_id}/rerun` z polem `choice`, a decyzja
trafia do audytu. Run anulowany albo zakończony błędem nie ma kroku do rozstrzygnięcia:
**Ponów od nieudanego kroku** uruchamia nowy run. Krok, który skończył się po zatrzymaniu
runa, jest oznaczony **Finished after the run stopped**, a ponowienie go używa.

### Strona Logs { #the-logs-page }

**Logi** (Logs), w menu **Więcej** w nagłówku edytora, wyświetla to, co szybkie logi workflow
zapisały w jego przebiegach, od najnowszych: kiedy, krok, jego wynik i wiadomość. Zawęż
wiersze po **Krok** (Step), **Wynik** (Outcome) i **Zapisane** (Written) (ostatnia godzina, doba, tydzień albo 30
dni), przeszukaj wiadomości. Przebiegi testowe są domyślnie na liście, bo szybki log przydaje
się najbardziej podczas testowania: przełącznik **Runy testowe** (Test runs) obok wyszukiwania je
ukrywa. **Tylko ostatni run** (Last run only) pokazuje wiersze najnowszego runa, który coś zapisał, i podąża
za nowym runem, gdy startuje. Alerty liczą tylko prawdziwe runy, niezależnie od tego, co
pokazuje strona. Aby zobaczyć wiersze jednego przebiegu, wklej jego
identyfikator w polu **Run** albo wpisz kilka pierwszych znaków (co najmniej cztery);
**Pokaż tylko ten run** (Show only this run) przy wierszu wypełnia to pole, a **Zobacz w logach** (See in Logs) na stronie
przebiegu otwiera log przefiltrowany do tego przebiegu. Wiersz otwiera przebieg, który
go zapisał. W widoku przebiegu wiersze każdego kroku są pod nim, w kolejności zapisu.
Klucz API organizacji z `workflows:view` też je odczytuje, dla runów o publicznym
pochodzeniu: zob. [Odczyt logu workflow](api.md#reading-a-workflows-log).

Nowe wiersze Quick Log pokazują domyślne nazwy kroków w języku czytelnika, także na dashboardzie. Zapisany graf runu identyfikuje nazwy domyślne, także w starszych wierszach. Własne etykiety i wiersze, których zapisany graf nie identyfikuje już kroku, zachowują zapisany tekst.

### Alerty { #log-alerts }

Alert informuje ludzi, gdy log zbyt często zapisuje coś konkretnego. Pod listą karta
**Alerty** (Alerts) zawiera reguły workflow; **Dodaj alert** (Add alert) otwiera nową. Reguła ma nazwę i liczy
pasujące wiersze:

- **Wyniki** (Outcomes): wyniki, które się liczą, spośród tych, które zapisuje log wybranego
  kroku, plus `error`. Wiersz, który wyszedł kilkoma portami, pasuje do każdego z nich.
- **Krok**: jeden krok albo każdy krok, który loguje.
- **Wiadomość zawiera** (Message contains): opcjonalne słowa, dopasowywane bez względu na wielkość liter.
- **Wystąpienia** (Occurrences) i **W ciągu** (Within): co najmniej tyle pasujących wierszy (od 1 do 1000) w ciągu
  5, 15, 30 lub 60 minut, 4 godzin albo doby.

Reguła odpala się najwyżej raz na okno: po odpaleniu milczy przez długość swojego okna,
potem liczy od nowa od tego momentu, a żaden wiersz nie jest liczony do dwóch odpaleń.
Liczą się tylko prawdziwe przebiegi; wiersze przebiegu testowego nigdy nie wywołują
alertu. Workflow ma do 25 reguł, a przełącznik przy każdej ją wstrzymuje.

**Kogo powiadomić** (Who is told) to **właściciel** workflow, od którego zaczyna nowa reguła,
**administratorzy** organizacji albo **wskazane osoby**; osoba, która opuściła
organizację, jest pomijana. Każda z nich dostaje powiadomienie w Inboxie i e-mail, zgodnie
z własnymi [preferencjami powiadomień](governance.md#alerts), a ten, kto nie może już
zobaczyć workflow, nie widzi powiadomienia. Powiadomienie podaje, ile wierszy pasowało, a
jego link otwiera stronę Logs przefiltrowaną do kroku i wyników reguły. Reguła z wynikiem, którego krok opublikowanej
wersji nie ma, jest oznaczona na liście.

Reguły widzi każdy, kto może zobaczyć workflow; dodaje, zmienia, wstrzymuje i usuwa je
każdy, kto może go edytować, przez rolę albo przez grant na nim. Reguły nie są częścią
publicznego API.

## Uruchamianie workflow spoza konsoli { #starting-a-workflow-from-outside-the-console }

Workflow może mieć kilka niezależnych **wyzwalaczy**, np. Manual, Webhook i Schedule. Dodanie wyzwalacza zachowuje dotychczasowe wejścia i ich połączenia. Run wybiera jedno wejście i wykonuje tylko osiągalną z niego gałąź; nie czeka na inny wyzwalacz. Wspólny krok może czytać wyłącznie dane dostępne z każdego wejścia, które do niego prowadzi. Różne formaty danych znormalizuj osobno przed wspólnymi krokami.

Publikacja aktywuje wszystkie skonfigurowane wejścia automatyczne z uprawnieniami publikującego. Workflow może mieć po jednym wyzwalaczu każdego rodzaju automatycznego. Ponowna publikacja zachowuje adresy i poświadczenia pozostawionych węzłów oraz usuwa skasowane rejestracje. **Wyzwalacz** (Trigger) w **Więcej** pokazuje wszystkie opublikowane wejścia i ich opcje. Przełącznik **Aktywny** w nagłówku wstrzymuje lub wznawia wszystkie rejestracje. **Testuj draft** pozwala wybrać wejście; API przyjmuje `entry_node_id`, ale rzeczywiste wywołanie może wybrać tylko Manual/API, nigdy wejście automatyczne.

Wersję, która startuje od **Ręcznie** (Manual) albo **Żądanie API** (API request) albo w ogóle bez wyzwalacza, uruchamia
każdy, kto może ją uruchomić, jako on sam: **Uruchom run** w Runs,
[HTTP API](api.md#running-a-workflow) albo WebSocket. Każdy run jest sprawdzany,
rozliczany i audytowany tak samo jak uruchomiony tutaj. Te drogi nie uruchamiają
żadnego innego wyzwalacza, a każdy inny wyzwalacz ma własną. Run testowy szkicu
przyjmuje dowolny wyzwalacz, a **Uruchom run** otwiera go z wejściem w kształcie
tego wyzwalacza.

**Ręcznie** to wyzwalacz, który osoba uruchamia przyciskiem **Testuj draft**; **Żądanie API** to ten, który wywołuje system, a **Wyzwalacz** pokazuje jego endpoint i przykładowe żądanie. Daj któremuś **pola wejścia**, a run poprosi o to, czego potrzebuje: **Testuj draft** i **Uruchom run** pokazują formularz z jednym polem na każde pole zamiast
JSON-a, z typem pola, a wywołanie API, którego wejście nie pasuje, jest odrzucane z
listą błędnych pól. Zobacz [core.input](reference/workflow-nodes.md#core-input).

Gdy nie ma pól wejścia, okno prosi o JSON. Błąd wskazuje wiersz, kolumnę i sposób
poprawki, a **Sformatuj JSON** (Format JSON) porządkuje wpisany tekst. Przy polach każde pole pokazuje swój
typ. Okno zaczyna od wejścia Twojego ostatniego testu. **Zachowaj to wejście dla runów testowych** (Keep this input for test runs)
przypina je do wyzwalacza, więc **Testuj draft** startuje od razu z zachowanymi wartościami.
Pyta ponownie, gdy zachowane wejście zawiera plik albo serwer je odrzuci. **Zmień wejście testowe** (Change test input) w dymku przypiętych kroków otwiera okno ponownie.

Dla zagnieżdżonych obiektów i tablic skonfiguruj opcjonalne `input_schema`
JSON Schema Draft 2020-12 w **Ręcznie**, **Żądanie API** lub **Wywołany przez workflow** (Called by a workflow)
zamiast prostych pól. Schemat jest zapisywany z opublikowaną wersją, a każdy run
musi spełniać kontrakt tej wersji przed startem. Wywołujący przez API i MCP mogą
sprawdzić ten sam kontrakt przed wysłaniem wejścia. Zobacz
[Kontrakty wejścia JSON Schema](reference/workflow-nodes.md#json-schema-input-contracts),
aby poznać konfigurację, referencje i błędy walidacji. Istniejące wejścia prostych
pól i workflow bez kontraktu zachowują dotychczasowe działanie.

### Z czatu { #from-the-chat }

Wybór tego, kto odpowiada na czacie, wymienia pod agentami opublikowane workflow,
które startują od **Wiadomość w czacie** (Chat message). Gdy wybrany jest jeden z nich, każda wiadomość
uruchamia jego run, a wyzwalacz przekazuje kolejnym krokom wiadomość jako `prompt`,
razem z `conversation_id` i `user_id` nadawcy. Wątek pokazuje kartę ze statusem runa
i linkiem do jego kroków, a odpowiedź workflow pojawia się pod nią, gdy run się
skończy.

Odpowiedź jest zapisywana w rozmowie, gdy run się kończy, niezależnie od tego, czy
czat jest jeszcze otwarty, więc ponowne otwarcie rozmowy ją odczytuje. Run pisze do
rozmowy, z której został uruchomiony, i nigdzie indziej: dotarcie do kogokolwiek
innego wymaga kroku HTTP albo powiadomienia w grafie.

**Open chat** w nagłówku edytora pozwala wypróbować szkic zaczynający się od
wiadomości czatu bez wychodzenia z niego. Każda wiadomość wysłana w panelu
uruchamia testowy run szkicu z tą wiadomością, run otwiera się na płótnie, a jego
odpowiedź - tekst kroku Output - pojawia się pod wiadomością. To testowe runy bez
rozmowy, do której mogłyby odpowiedzieć, więc nic z panelu nie trafia do
prawdziwego czatu. **Nowy czat** (New chat) zaczyna od nowa z nowym id rozmowy.

### Przez WebSocket { #over-a-websocket }

`/api/v1/ws/workflow-runs` uruchamia run i strumieniuje jego zdarzenia albo śledzi
run, który już trwa. Klient, który stracił połączenie, łączy się ponownie z kursorem
ostatniego zdarzenia, które widział, i podejmuje dokładnie tam, gdzie przerwał.
Zdarzenia są zapisywane, zanim zostaną wysłane, więc nic nie ginie i nic nie
uruchamia się dwa razy. Gniazdo ponownie sprawdza sesję i dostęp członka przed każdą
ramką i każdym odczytem strumienia. Ramki opisuje [HTTP API](api.md#following-a-run-over-a-websocket).

### Źródła webhooków wielokrotnego użytku { #reusable-webhook-sources }

Selektor źródła prowadzi do **Źródeł zdarzeń**, dostępnych również na pasku bocznym. Poświadczenia nowego źródła wybiera się lub tworzy w Vault: widoczny w organizacji `api_key` dla podpisów i tokenów albo `webhook_credentials` dla przychodzącego Basic Auth. Workflow zachowuje tylko powiązanie ze źródłem; rotacja poświadczeń pozostaje w Vault.

Nowe kroki **Webhook** w edytorze workflow zaczynają od wyboru lub utworzenia źródła zdarzeń. Przed wybraniem źródła możesz zapisać wersję roboczą i przetestować ją za pomocą wklejonego JSON-a. Publikacja wymaga wybrania źródła lub jawnego wybrania **dedykowanego endpointu**. Wybierz dedykowany endpoint, gdy nadawca potrzebuje odpowiedzi synchronicznej. Istniejące dedykowane kroki zachowują ustawienia i adresy URL.

W wyzwalaczu **Webhook** wybierz istniejące **Źródło zdarzeń** lub utwórz nowe. Publikacja subskrybuje konkretne wejście workflow; kolejne publikacje zachowują subskrypcję, gdy źródło i wejście się nie zmieniają. Podaj nadawcom adres webhooka źródła, a nie adres wejścia workflow. Poświadczenia pozostają w źródle, poza definicją workflow. Pozostałe rutyny i workflow otrzymują te same uwierzytelnione zdarzenia niezależnie. [Źródła zdarzeń](triggers.md#reusable-event-sources) opisują adres URL, dostawców, uwierzytelnianie, uprawnienia, pauzowanie i retencję.

Źródło, do którego nie masz już prawa używania, możesz zastąpić innym, którego wolno Ci używać. Aktywna subskrypcja zmienia się po publikacji. Przypięcie próbki zmienia wersję roboczą workflow i wymaga prawa do edycji.

Każdy, kto ma wgląd w wykonania workflow, może zobaczyć w historii dostarczone dane, nawet jeśli źródło jest prywatne. Późniejsze udostępnienie workflow może ujawnić dane z wcześniejszych wykonań. Nie daje ono prawa do nasłuchiwania źródła na żywo.

**Nasłuchuj zdarzenia** przechwytuje następne uwierzytelnione zdarzenie z aktywnego URL źródła. Okno trwa dwie minuty; tymczasowe przykłady pozostają przez dziesięć minut i podlegają limitowi przypięcia 64 KB. **Aktywni subskrybenci nadal się wykonują.** Przechwycenie nie tworzy dodatkowego wykonania ani nie zmienia dostaw. Można zamiast tego wkleić przykład JSON; zapis i publikacja nie wymagają próbki.

Przykład wybranego wyzwalacza zachowuje `{body, delivery_id}`. Przypnij go i użyj dotychczasowych powiązań pól i testów kroków; kolejne węzły mogą bezpośrednio czytać JSON. Przy wielu wejściach wybierz jawnie właściwy węzeł Webhook do przechwycenia i przypięcia.

Testowanie gałęzi ręcznej lub korzystanie z przypiętego przykładu JSON nie wymaga uprawnienia do używania źródła webhooka. Uprawnienie to jest potrzebne przy publikowaniu workflow subskrybującego źródło oraz przy nasłuchiwaniu zdarzeń na żywo.

Wspólne źródło asynchronicznie potwierdza trwały odbiór. Publikacja odmawia, jeśli osiągalna gałąź takiego wejścia zawiera **Odpowiedz na webhook**. Użyj dedykowanego endpointu workflow, gdy nadawca potrzebuje synchronicznego statusu, nagłówków lub body tego węzła. URL, poświadczenia, wykrywanie duplikatów i zachowanie odpowiedzi dedykowanych endpointów pozostają bez zmian.

### Webhook albo harmonogram { #a-webhook-or-a-schedule }

Wyzwalacz **Webhook** dostaje adres i **signing secret** przy pierwszej publikacji
wersji, która go zawiera. Publikacja pokazuje sekret raz, a kolejne publikacje tego
samego węzła zachowują oba; węzeł webhooka usunięty i dodany ponownie dostaje nowy
adres. Nadawca podpisuje sekretem dokładną treść żądania, HMAC-SHA256 w
`X-Signature-256`, i nazywa każde dostarczenie w `X-Delivery-Id`; własne nagłówki
GitHuba też działają. Wyzwalacz przekazuje JSON dostarczenia jako `body`, razem z
jego `delivery_id`. Ponowienie, które powtarza id, dostaje odpowiedź z pierwszym
runem i niczego nie uruchamia, bo id jest zapisywane razem z runem, który wpuściło,
w jednej transakcji.

Id nie jest częścią tego, co nadawca podpisuje, więc to samo podpisane żądanie pod innym
id w ciągu 24 godzin też jest kopią: dostaje odpowiedź z pierwszym runem i niczego nie
uruchamia, niezależnie od tego, który z dwóch nagłówków podpisu je niesie. Ta sama treść
wysłana ponownie po 24 godzinach uruchamia run. Nadawca, który celowo wysyła to samo body
częściej, sprawia, że każde się różni, umieszczając w nim własne id albo czas, albo
podpisuje czas: z `X-Signature-Timestamp` (sekundy Unix) podpis obejmuje
`{timestamp}.{body}` i jest odrzucany, gdy różni się od zegara serwera o ponad pięć minut.

Dostawy przyjęte przed zapisywaniem skrótów podpisów zachowują deduplikację po identyfikatorze dostawy. Starsze wiersze nie pozwalają rozpoznać podpisanej kopii pod innym identyfikatorem; wykrywanie kopii po podpisie zaczyna się od dostaw zapisanych przez nową wersję.

Wyzwalacz **Harmonogram** (Schedule) uruchamia się co jakiś czas, codziennie o ustalonej godzinie
albo według wyrażenia cron, w strefie czasowej workflow (UTC, chyba że jego **Ustawienia** wskazują inną) i
najczęściej raz na minutę. Rusza w swoim tyknięciu, a nie przy następnym przeglądzie
po nim. Jego
**Wejście** to to, od czego zaczyna każdy run, przekazywane jako `input` obok
`fired_at` danego tyknięcia. Tyknięcie, które zastaje poprzedni run wciąż trwający,
jest pomijane, zamiast ustawiać za nim drugi run, a tyknięcie odrzucone przez limit
przyjęć czeka na następne.

Oba działają jako członek, który opublikował wersję, a jego dostęp jest sprawdzany od
nowa przy każdym odpaleniu. Webhook, którego członek nie może już uruchomić
workflow, odrzuca dostarczenia, a taki harmonogram jest wyłączany i odnotowywany w
dzienniku audytu. **Wstrzymaj** (Pause) w arkuszu **Wyzwalacz** zatrzymuje każdy z nich bez
publikacji, a **Nowy sekret** wymienia sekret webhooka; stary od razu przestaje
przechodzić weryfikację.

Treść webhooków jest ograniczana podczas strumieniowania, również bez Content-Length.
Testowe dostarczenie ma limit przypiętych danych 64 KB; webhooki produkcyjne i GitHub
używają `WORKFLOW_RUN_MAX_INPUT_BYTES`. Odpowiedzi webhooka o statusie 204, 205 lub
304 nie mają treści, zgodnie z HTTP, ale zachowują dozwolone nagłówki. Konwersja PDF
do obrazów odrzuca dokumenty ponad 2 000 stron przed odczytaniem rozmiarów stron,
nawet gdy wybrano tylko jedną stronę.

### Gdy rekord tabeli zostanie dodany, zmieniony lub usunięty { #when-a-table-record-is-added }

Wyzwalacz **Rekord tabeli** (Table record) wskazuje tabelę, zdarzenia rekordu (`events`), od których
startuje - dodanie, zmiana, usunięcie - oraz filtry na rekordzie takim, jaki został
dodany lub zmieniony, albo jaki był przed usunięciem, z konsoli, API, od agenta lub z
kroku tabeli innego workflow. Zmiana uruchamia go tylko wtedy, gdy zmieniła się
wybrana kolumna, o ile kolumny tabeli są wybrane.

Przekazuje rekord: `record_id`, `event`, `values` według id kolumn, te same wartości
jako `fields` według etykiet, wybór jako etykietę opcji, `before` i kolumny `changed`
przy zmianie lub usunięciu oraz `author_id` osoby, która to zrobiła. Publikacja wymaga
dostępu do odczytu tabeli, a nic, co stało się przed publikacją, go nie uruchamia.

Run uruchomiony w ten sposób niesie łańcuch wyzwalaczy, przez które przeszedł, więc
workflow zapisujący z powrotem do tabeli, której wyzwalacz go uruchomił, jest
blokowany zamiast się zapętlić.

**Wyzwalacze** (Triggers) samej tabeli wymienia workflow, które od niej startują, wstrzymuje je i
wznawia oraz pokazuje, co każdy zdecydował o każdym rekordzie. Zobacz
[Virtual Tables](virtual-tables.md#triggers).

### Z formularza { #from-a-form }

**Testuj draft** otwiera podgląd formularza po zalogowaniu dla pojedynczego triggera Form. URL wskazuje konkretny node, więc niezależne formularze mają osobne podglądy. Wysłanie odpowiedzi uruchamia test zapisanego szkicu; otwórz run, aby sprawdzić wynik. Podgląd nie publikuje linku publicznego. Użytkownik z prawem odczytu może obejrzeć stronę, ale nie wykonać szkicu.

Krok Form pokazuje link testowy i opublikowany przy konfiguracji. **Wygląd** ustawia akcent, standardową lub szeroką stronę oraz kartę lub prosty układ. Podgląd wyglądu korzysta z tego samego renderera co strona publiczna. Opis obsługuje Markdown; pola, tekst przycisku i komunikat po wysłaniu są konfigurowalne. Test może wykonać akcje workflow.

Wyzwalacz **Formularz** (Form) daje workflow publiczną stronę: tytuł, opis i jedno pole na
każde zadeklarowane pole, typowane tak jak pola **Ręcznie**, z własnymi słowami na
przycisku i po wysłaniu. Publikacja tworzy stronę, a **Wyzwalacz** pokazuje link do
skopiowania lub otwarcia. Każdy z linkiem wypełnia ją bez logowania, a każda
odpowiedź pasująca do pól uruchamia jeden run jako członek, który opublikował
formularz. Kolejne kroki czytają odpowiedzi jako `payload`, a strona runów mówi,
że uruchomił go formularz.

Link jest jedynym poświadczeniem strony i przetrwa każdą publikację tego samego
węzła. **Nowy link** (New link) go zastępuje, a stary odpowiada wtedy tak, jakby formularza nie
było; wstrzymanie wyzwalacza zamyka stronę. Odpowiedzi, które nie pasują, są
wskazane na stronie i niczego nie uruchamiają, ukryte pole łapie skrypty, a każdy
formularz przyjmuje najwyżej `RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE` odpowiedzi na
minutę. Zobacz [trigger.form](reference/workflow-nodes.md#trigger-form).

W wyzwalaczu formularza opcja **Wartość z linku do formularza** odczytuje
parametr adresu o nazwie pola. **Wypełnij pole z linku** pozwala odwiedzającemu
zmienić wartość. **Prześlij z linku bez pokazywania pola** wysyła ją w tle.
Ukryte pole musi być opcjonalne. Formularz pomija błędne wartości ukrytych pól.

Przykładowy link `/f/<link>?offer=review&utm_source=newsletter` przekazuje
ofertę i oznaczenie kampanii. Każdy może zmienić link, więc traktuj te dane
jak inne odpowiedzi odwiedzającego.

[Opublikowana strona](artifacts.md#public-form) może zadeklarować formularz i wysyłać do
niego wartości ze swojego publicznego linku albo z embedu. Jej wartości przechodzą te same
kontrole i liczą się do tego samego limitu, run startuje jako ten sam członek, a jego
`source` wskazuje stronę.

### Z GitHuba { #from-github }

Wyzwalacz **GitHub** uruchamia workflow, gdy coś dzieje się w jednym repozytorium:
zgłoszenie, komentarz, pull request lub jego recenzja, push, wydanie albo przebieg
Actions - to, co wskazuje **Uruchamia się przy** (Starts on), i tylko wymienione **actions**, takie jak
`opened`, jeśli jakieś są. Publikacja daje mu własny adres i sekret podpisu. Gdy
**Skonfiguruj webhook za mnie** (Set up the webhook for me) jest włączone, a konto GitHub organizacji jest
podłączone z uprawnieniem do zarządzania webhookami, publikacja rejestruje hook w
repozytorium i rejestruje go ponownie przy każdej kolejnej publikacji; w przeciwnym
razie raz pokazuje sekret do wklejenia razem z adresem z **Wyzwalacz** w
**Settings > Webhooks** repozytorium.

Każda dostawa podpisana przez GitHub dla tego repozytorium, zdarzenia i akcji
uruchamia run jako członek, który opublikował workflow, z `event`, `action`,
`repository`, `sender` i całym `payload`. Ponowna dostawa odpowiada pierwszym runem,
a wszystko inne - łącznie z `ping` GitHuba - jest pomijane. **Nowy sekret** zastępuje
sekret i ponownie rejestruje hook tam, gdzie założyło go konto. Zobacz
[trigger.github](reference/workflow-nodes.md#trigger-github).

### Z e-maila { #from-an-email }

Wyzwalacz **Gmail** uruchamia workflow, gdy do skrzynki Gmail organizacji - tej
podłączonej przez portal **Gmail** - przyjdzie wiadomość. Panel kroku mówi, czy
skrzynka jest podłączona, i pozwala ją podłączyć, a publikacja jest odrzucana, dopóki
nie jest. Skrzynka jest czytana tym samym odczytem, który uruchamia wyzwalacze Gmail agentów, co minutę, a każda nowa wiadomość pasująca do wszystkich ustawionych
filtrów - **Temat zawiera** (Subject contains) i **Nadawca zawiera** (Sender contains) bez względu na wielkość liter
oraz **Etykieta** (Label) dokładnie - uruchamia run jako członek, który opublikował workflow.

**Sprawdzaj nowe wiadomości co** (Check for new mail every) w bloku skrzynki w kroku zmienia ten takt (1, 5, 15, 30 lub 60 minut). To ustawienie skrzynki i dotyczy każdego triggera na niej.

**Użyj innego konta** (Use another account) w tym samym bloku podłącza skrzynkę ponownie innym kontem, po potwierdzeniu. Użyj go, gdy podłączone konto nie może otworzyć skrzynki, którą czytają wyzwalacze, na przykład konto gościa. Nowe konto zastępuje stare dla każdego wyzwalacza i kroku na tym portalu. Wymaga uprawnienia do zarządzania połączeniami. Google prosi o wybór konta, nawet gdy w przeglądarce aktywne jest tylko jedno konto.

**Nadawca zawiera** czyta adres nadawcy, nigdy nazwę wyświetlaną: `@acme.com`
pasuje dokładnie do tej domeny, a nie do jej poddomen, pełny adres pasuje do tego
adresu, a inny tekst do fragmentu adresu. Gdy jest ustawiony, wiadomość musi też
przejść sprawdzenie uwierzytelnienia nadawcy - DMARC zakończony powodzeniem albo
podpis DKIM domeny nadawcy - więc `From`, który każdy może wpisać, nie uruchamia
runa. Wiadomości z etykietą `SENT`, `DRAFT`, `SPAM` lub `TRASH` nie są nowymi
wiadomościami i niczego nie uruchamiają, chyba że **Etykieta** wskazuje jedną z nich.

Run dostaje `sender`, `to`, `subject`, `text`, `snippet`, `labels` i `message_id`
skrzynki oraz wątek, do którego wiadomość należy: `thread_id`, `rfc_message_id`
(nagłówek `Message-ID`), `in_reply_to`, `references`, `received_at` i treść `html`.
Trzy pola nagłówkowe pisze nadawca, więc pozwalają powiązać odpowiedź z wątkiem, ale
nic nie dowodzą o tym, kto wysłał wiadomość. Wiadomość przeczytana dwa razy uruchamia
run raz, a ta, dla której organizacja nie miała jeszcze miejsca, jest czytana ponownie minutę później. Zobacz
[trigger.gmail](reference/workflow-nodes.md#trigger-gmail). Aby odczytać treść `html`
jako tekst, linki albo to, co wybiera selektor CSS, powiąż ją z
[`html.parse`](reference/workflow-nodes.md#html-parse).

Wyzwalacz **Outlook** robi to samo dla skrzynki Microsoft 365 organizacji,
podłączonej przez portal **Outlook**. Microsoft Graph jest czytany folder po
folderze, więc krok wskazuje **Folder**, który obserwuje - domyślnie skrzynkę
odbiorczą - oraz, aby czytać skrzynkę współdzieloną, którą podłączone konto może
otworzyć, **Skrzynka współdzielona** (Shared mailbox). Filtry to **Temat zawiera**, **Nadawca zawiera**,
**Ma załączniki** (Has attachments), **Ważność** (Importance) i **Kategoria** (Category). Pierwszy odczyt folderu zaczyna
się od chwili opublikowania lub ostatniego włączenia workflow, więc poczta, która już tam leży, niczego nie
uruchamia.

Wskazanie skrzynki współdzielonej, którą otwiera grant Microsoft organizacji, wymaga
uprawnienia do zarządzania połączeniami, tak jak w triggerach agentów Outlook; wymaga go każda publikacja, która ją wskazuje, bo osoba publikująca staje się
członkiem, jako który skrzynka jest czytana, a wiadomość do workflow, którego
publikujący już go nie ma, nie uruchamia runa. Jeśli Outlook zgłosi, że folderu nie da się już czytać, workflow jest
wyłączany, a dziennik audytu podaje powód. Run dostaje te same pola co run z Gmaila,
przy czym `labels` zawiera kategorie wiadomości, a `mailbox` skrzynkę współdzieloną,
z której przyszła. Zobacz
[trigger.outlook](reference/workflow-nodes.md#trigger-outlook).

Administrator może zawczasu znaleźć triggery Outlook, które to zatrzyma: te, które
czytają skrzynkę współdzieloną dla publikującego, który nie jest ownerem, adminem
ani builderem, więc nie ma `mcp:manage`. Każdy wymaga ponownej publikacji przez
kogoś, kto je ma, albo podniesienia roli publikującego. Zapytanie do bazy wdrożenia:

```sql
SELECT o.name AS organization,
       w.name AS workflow,
       u.email AS publisher,
       m.role AS publisher_role,
       node -> 'config' ->> 'mailbox' AS shared_mailbox
FROM workflow_exposures AS e
JOIN workflow_versions AS v ON v.id = e.workflow_version_id
JOIN workflows AS w ON w.id = e.workflow_id
JOIN organizations AS o ON o.id = e.organization_id
JOIN users AS u ON u.id = e.execution_principal_user_id
LEFT JOIN organization_members AS m
  ON m.organization_id = e.organization_id AND m.user_id = e.execution_principal_user_id
CROSS JOIN LATERAL jsonb_array_elements(v.graph -> 'nodes') AS node
WHERE e.adapter = 'outlook'
  AND e.is_active
  AND (node ->> 'id')::uuid = e.node_instance_id
  AND coalesce(node -> 'config' ->> 'mailbox', '') <> ''
  AND NOT u.is_app_admin
  AND coalesce(m.role, '') NOT IN ('owner', 'admin', 'builder');
```

Oba wyzwalacze poczty przyjmują dane z zewnątrz: każdy może wysłać wiadomość do
skrzynki, więc to, co run z nią robi, wiąż tak jak dla webhooka.

Pole `attachments` wiadomości wymienia nazwę, zadeklarowany typ i rozmiar każdego
pliku; skrzynka podaje najwyżej 20 na wiadomość, a treść `text` lub `html` jest
czytana do 20 000 znaków. Run uruchomiony przez skrzynkę zapisuje je jako pliki
runa, a każdy dostaje `file` i `stored: true`. Z wymienionych załączników brane jest
pod uwagę tylko pierwsze 10, do 25 MiB łącznie, a każdy musi mieścić się w limicie
rozmiaru uploadu czatu, na liście dozwolonych typów plików i w limicie miejsca
organizacji.

Pominięty załącznik ma `reason`: `too_many` (poza pierwszymi 10), `too_large`,
`type_not_allowed`, `quota` albo `unreadable` - skrzynka odpowiedziała na niego
kodem 400, 401, 403 lub 404 albo jej grant jest brakujący, wyłączony lub nie da się
go odnowić. Testowy run niczego nie czyta ze skrzynki, więc jego załączniki mają
`not_fetched`. Gdy skrzynka zawodzi w sposób, który ponowienie może naprawić, krok
kończy się błędem `MAIL_ATTACHMENT_UNREACHABLE` i jest ponawiany.

### Z wiadomości na kanale { #from-a-channel-message }

Wyzwalacz **Wiadomość na kanale** (Channel message) przekazuje workflow wiadomości do bota na Slacku,
Mattermost lub Telegramie. Każda wiadomość, na którą bot odpowiedziałby własnym
agentem - przeszła politykę dostępu bota, jej nadawca został dopuszczony, a na
kanale wskazała bota - uruchamia run jako członek, który opublikował workflow, jeśli
pasuje do **Gdzie** (Where) i **Tylko gdy wiadomość zawiera** (Only when the message contains). Wiadomość wskazująca
agenta przez `@handle` nadal trafia do niego, a ta, która nie pasuje, dostaje
odpowiedź od agenta bota jak dotąd, więc workflow może przejąć zwroty i zostawić resztę.

Wyzwalacz przekazuje `text`, `sender` - z członkiem, którego nadawca powiązał, jeśli
to zrobił - oraz `channel_id` i `thread_id`, które przyjmuje krok **Wyślij wiadomość**
tej samej platformy, więc odpowiedź trafia do wątku, z którego przyszła wiadomość.
Wyzwalacze Slacka i Mattermost przekazują wątek nawet przy wiadomości z najwyższego
poziomu, bo sama wiadomość go zakłada, więc powiązana odpowiedź jest w wątku;
wyzwalacz Telegrama przekazuje temat tylko wewnątrz tematu forum.

Krok **Wyślij wiadomość** dodany po triggerze **Wiadomość na kanale** startuje jako bot tego
triggera, z powiązanymi `channel_id` i `thread_id`, gdy platformy się zgadzają.
Wiadomości jednego bota uruchamiają najwyżej jeden workflow, a nasłuchiwanie bota wymaga `channels:manage`,
sprawdzanego przy każdej wiadomości: gdy publikujący je straci, odpowiada własny
agent bota. Notatka głosowa przychodzi jako transkrypcja; inne
załączniki nie są przekazywane. Zobacz
[trigger.channel_message](reference/workflow-nodes.md#trigger-channel-message).

### Gdy wywołuje go inny workflow { #when-another-workflow-calls-it }

Wyzwalacz **Wywołany przez workflow** tworzy workflow, który inne uruchamiają jako krok:
wspólna logika - wzbogacenie leada, założenie zgłoszenia - trzymana w jednym miejscu.
Deklaruje pola tak jak **Ręcznie**, a krok **Uruchom workflow** (Run a workflow) innego workflow, który
oferuje tylko tak opublikowane workflow, uruchamia go z powiązanym wejściem,
sprawdzonym najpierw względem tych pól.

Krok czeka na wywołany run i przekazuje jego `output` albo od razu przechodzi
dalej, gdy opcja **Czekaj na zakończenie** jest wyłączona. Z poziomu kroku na
stronie wywołującego runa możesz otworzyć run, który ten krok uruchomił.
W historii i szczegółach runa pozycja **Wywołane przez (Called by)** prowadzi
do bezpośrednio wywołującego runa i podaje nazwę workflow oraz krótki
identyfikator runa. Run uruchomiony po błędzie zawiera link do nieudanego runa.
Linki są widoczne, gdy możesz otworzyć run źródłowy. Ponowienie ma osobny link
do runa, który ponawia.

Wywołanie workflow, który już działa w łańcuchu, albo przekroczenie pięciu
poziomów wywołań powoduje odrzucenie wywołania.

Wywołany workflow dziedziczy pozostały budżet przebiegu nadrzędnego i wcześniejszy
termin zakończenia. Jego koszt powiększa koszt nadrzędny; `own_cost` podaje wyłącznie
bezpośrednie opłaty danego przebiegu, aby sumowanie rekordów nie liczyło ich podwójnie.
Przy skończonym budżecie opcja oczekiwania na zakończenie musi pozostać włączona.

Anulowanie przebiegu nadrzędnego albo wyczerpanie jego budżetu anuluje każdy
niezakończony podproces, który wywołał, i każdy wywołany przez nie, razem z ich prośbami
o zatwierdzenie i pytaniami. Podproces, którego krok właśnie się wykonuje, zatrzymuje
się przed kolejnym krokiem, tak samo jak podproces, którego przebieg nadrzędny stracił
dostęp. Agent działający w tym kroku też jest zatrzymywany; inne rozpoczęte żądanie
zewnętrzne może się zakończyć.

Ponowienie wywołania korzysta z udanych kroków pierwotnej, zamrożonej wersji podprocesu.
Jeśli podproces nadal działa, trzeba go najpierw zakończyć lub zatrzymać. Pliki wynikowe
są jawnie importowane do przebiegu nadrzędnego, a wznowienie oczekiwania ponownie
sprawdza dostęp.

Wykres dzienny i statystyki kroków przebiegu nadrzędnego także obejmują opłaty podprocesu.

Odzyskiwanie zatrzymuje się, gdy udany krok utracił wynik albo wywołany przebieg
usunięto lub jego historia ponowień zawiera cykl. Nie powtarza efektów, aby
odtworzyć tę historię. Anulowanie podprocesu, wyczerpanie budżetu i odebranie
uprawnień także pozostają błędami, których gałąź obsługi błędów nie może ukryć.

### Z agenta { #from-an-agent }

Nowe narzędzia agenta konfiguruj przez serwer AgenticOS MCP, wybierając potrzebne narzędzia odkrywania workflow, `run_workflow` i odczytu wykonania. Zadeklarowane wejście opublikowanego workflow przekaż jako `fields`; odczytuj zwrócony run do zakończenia. MCP używa uprawnień pytającej osoby i zachowuje zatwierdzanie zapisów. Agent działający wewnątrz workflow wywołuje inny workflow przez krok `workflow.run`. Istniejące bindings Workflows pozostają zgodne: zachowują jawne identyfikatory workflow, limit oczekiwania i granty akcji opublikowanych stron.

Run, za którym nie stoi żaden członek (odwiedzający widget, embed albo hostowaną
stronę, niepowiązany nadawca z kanału, dostarczenie triggera zdarzeniowego agenta),
niczego nie uruchamia.

### Z aplikacji { #from-an-app }

[Opublikowana strona](artifacts.md#actions) może uruchomić workflow, który jej agent
powiązał i który startuje od **Ręcznie** albo **Żądanie API**. Strona tylko prosi.
Członkowi, który ją ogląda, pojawia się okno z nazwą samego workflowu i każdą wartością
wejścia, a run startuje dopiero po jego potwierdzeniu. Jest jego: jego dostęp, jego
budżet i jego strona runów, sprawdzane, rozliczane i audytowane jak run uruchomiony
przez **Uruchom run**, z tą samą kwotą przyjęć. Run bez członka za sobą albo z sesji
impersonowanej niczego nie uruchamia.

Strona runów podaje, że taki run uruchomiła **Strona** (A page), a filtr **Uruchomione przez** pozwala
po tym filtrować; w API jego `triggered_by` to `app`. Run zapisuje też stronę i wersję,
na którą członek patrzył, a ponowienie je zachowuje. Strona odczytuje tylko status runa,
jego odpowiedź i pierwszy wiersz błędu.

Kroki czytają tę stronę jako `source`, obok `payload` w wyjściu wyzwalacza:
`{"kind": "page", "page_id": "...", "version": 3}`, więc krok odwołuje się do niej przez
`{{Manual.source.page_id}}`. Serwer zapisuje ją z tego, co zapisał run, nigdy z wejścia
strony, więc strona nie może podać się za inną. Run, którego nie uruchomiła żadna strona,
nie ma `source` (`null`). Run, który [strona publiczna wysłała do swojego
formularza](artifacts.md#public-form), zapisuje swoją stronę tak samo.

### Gdy inny workflow zawiedzie { #when-another-workflow-fails }

Wyzwalacz **Po błędzie workflow** tworzy workflow błędów. Wybrany jako workflow
błędów innego workflow w jego **Ustawienia**, uruchamia się raz dla każdego prawdziwego
przebiegu tamtego workflow, który zakończy się niepowodzeniem, z `run_id` przebiegu,
jego `workflow_id` i `workflow_name`, `step_id` i `step_name` kroku, który zawiódł,
oraz `error`, którym się zakończył. Działa jako członek, który go wybrał i który
nadal musi móc go uruchomić. Przebieg testowy niczego nie uruchamia, podobnie jak
porażka przebiegu, który sam jest workflow błędów, więc zawodzący workflow błędów
nigdy nie uruchamia się ponownie.
## Gdy coś pójdzie nie tak { #when-something-goes-wrong }

**Co obiecuje run.** Wynik kroku i wysłanie kroków po nim zapisują się razem, więc
worker, który zatrzyma się między krokami, niczego nie gubi: inny podejmuje run tam,
gdzie był. Worker, który zatrzyma się w środku kroku, zostawia próbę, której końca
nikt nie widział. Krok bezpieczny do powtórzenia jest ponawiany. Zapis do tabeli
odtwarza swój pierwszy zapis przez potwierdzenie zamiast zapisywać drugi raz, a
powiadomienie idzie raz. Krok, który mógł już zadziałać gdzie indziej i niczego więcej
nie obiecuje - jak uruchomienie agenta - nigdy nie jest powtarzany sam: run zatrzymuje
się jako **Wymaga uwagi**, żeby nikt nie zapłacił za model dwa razy ani nie wysłał
wiadomości dwa razy, zanim ktoś o tym zdecyduje.

Nic innego nie dzieje się dokładnie raz. Wywołanie HTTP, upload albo zapis pliku mogą
zostać wykonane ponownie po takim zatrzymaniu, więc system odbierający, który nie może
zobaczyć żądania dwa razy, potrzebuje własnego klucza idempotencji. Obietnica ponowień
każdego kroku jest w [referencji węzłów](reference/workflow-nodes.md).

| Co widzisz | Dlaczego | Co zrobić |
|---|---|---|
| **Wymaga uwagi** | Przerwano krok, który mógł zadziałać, albo przestał czekać i nic go nie obudzi | Sprawdź, czy jego efekt nastąpił, a potem użyj **Rozstrzygnij** na kroku w runie: uruchom go ponownie, użyj wyniku zgłoszonego późno, przejdź jego ścieżką błędu albo zakończ run błędem. Anulowanie runa, a potem **Ponów od nieudanego kroku**, zaczyna od nowa |
| `PRINCIPAL_REVOKED` | Członek, jako który działa run, stracił dostęp albo jego konto dezaktywowano, albo klucz API, który uruchomił run, został unieważniony | Niech członek, który może uruchamiać workflow, opublikuje go ponownie, żeby jego wyzwalacz działał jako on |
| `WORKFLOW_TRIGGER_MISMATCH` | Run zażądano drogą, którą nie jest żywy wyzwalacz: ręcznie albo przez API dla workflow startującego od webhooka, albo na czacie dla takiego, który nie startuje od wiadomości na czacie | Uruchom go tak, jak mówi jego wyzwalacz, albo przetestuj szkic, który przyjmuje dowolny wyzwalacz |
| `INVALID_BINDING` | Wartość nie pasowała do pola, do którego ją zbindowano | Błąd kroku wskazuje pole; popraw binding albo wartość wcześniej w grafie |
| `REVISION_CONFLICT` | Ktoś zmienił rekord po tym, jak krok go odczytał | Skieruj błąd kroku przez `error.handle` do świeżego odczytu |
| Historia wyzwalacza tabeli mówi **Zablokowany** | Run uruchomiłby sam siebie ponownie albo jego łańcuch sięgnął za głęboko | Zobacz [Wyzwalacze](virtual-tables.md#triggers) |
| Webhook odpowiada `403` | Podpis nie pasuje do treści albo członek, jako który działa, nie może już uruchamiać workflow | Podpisz dokładnie wysłane bajty bieżącym sekretem albo niech członek, który może go uruchamiać, opublikuje go ponownie |

## Klawiatura i dostępność { #keyboard-and-accessibility }

Każda część edytora ma drogę, która nie wymaga wskaźnika. Wybór kroków to lista, po której poruszasz się strzałkami i wybierasz Enterem, a kliknięcie węzła w nim
dodaje go bez przeciągania, każdy element sterujący z samą ikoną nosi wypowiadaną
etykietę, a kanwa przyjmuje fokus klawiatury, więc możesz przechodzić tabem po jej
krokach i połączeniach. Połączenie da się wykonać z klawiatury: zacznij je przy
węźle, a potem zakończ przy zgodnym celu.

Skróty kanwy działają tylko wtedy, gdy fokus jest w edytorze, więc nigdy nie kradną
klawisza polu gdzie indziej na stronie:

Przeciągaj lewym przyciskiem myszy, aby zaznaczać obiekty. Przytrzymaj Shift podczas przeciągania, aby przesuwać widok; środkowy i prawy przycisk również przesuwają widok. `Ctrl`/`Cmd` + `A` zaznacza wszystkie obiekty w bieżącym obszarze, w tym notatki na poziomie głównym.

Obserwowane wykonania pokazują ruchomy impuls prowadzący do aktywnego kroku i przesuwające się podświetlenie jego ramki. Krótkie podświetlenie zakończenia pomaga odczytać szybkie wykonania bez zmieniania ich rzeczywistego statusu lub czasu. Historyczne wykonania pozostają nieruchome, a systemowe ograniczenie animacji wyłącza ruch. Czas trwania, koszt i liczba ukończonych kroków są wyrównane w podsumowaniu, z czasem startu obok statusu.

| Klawisze | Robi |
|---|---|
| `Tab` | Otwórz wybór kroków |
| `Ctrl`/`Cmd` + `Enter` | Uruchom testowo szkic, gdziekolwiek na stronie jest fokus |
| `Ctrl`/`Cmd` + `Z` | Cofnij |
| `Ctrl`/`Cmd` + `Shift` + `Z` lub `Ctrl`/`Cmd` + `Y` | Ponów |
| `Ctrl`/`Cmd` + `C` | Kopiuj zaznaczenie |
| `Ctrl`/`Cmd` + `X` | Wytnij zaznaczenie |
| `Ctrl`/`Cmd` + `V` | Wklej, przesunięte, tak by nie zakrywało oryginału |
| `Delete` lub `Backspace` | Usuń zaznaczenie |
| `Escape` | Przerwij trwające połączenie |
| `?` | Pokaż te skróty |

Wklejenie dostaje świeże id i przemapowuje bindingi wśród skopiowanych kroków, więc
wklejone kroki czytają od siebie nawzajem, a nie od oryginałów. Każdy skrót edycji
jest bezczynny, gdy edytor jest tylko do odczytu - w opublikowanej wersji albo w trybie
**View only**; `Escape` wciąż przerywa zabłąkane połączenie, a `?` wciąż pokazuje
skróty.

Kopiowanie i wklejanie mają cztery ograniczenia:

- **Krok z bindingami czyta stamtąd, skąd czytał.** Skopiowany krok zachowuje swoje
  bindingi. Ten, który czyta z kroku, którego nie skopiowałeś, wciąż czyta z oryginału,
  ale nic nie łączy wklejonego kroku z tamtym, więc nie przejdzie walidacji, dopóki ich
  nie połączysz. Zaznacz oba kroki, aby skopiować parę, a kopia będzie czytać z własnego
  kroku poprzedzającego.
- **Połączenie podróżuje tylko ze swoimi dwoma krokami.** Zaznaczenie samego połączenia
  i skopiowanie niczego nie robi.
- **Skróty należą do kanwy.** Działają, gdy fokus jest na kanwie, a kliknięcie w dowolnym
  jej miejscu — w krok, pustą kanwę, połączenie — go tam zatrzymuje. Fokus w ustawieniach kroku lub w wyborze kroków zostawia klawisze tamtym polom, więc kliknij kanwę, zanim
  ich użyjesz.
- **Wklejenie trafia tylko tam, gdzie paleta by je wstawiła.** Wewnątrz pętli wklejenie
  wyzwalacza jest odrzucane, podobnie jak pętli, która razem z niesionymi pętlami
  zagnieździłaby się głębiej niż na trzy poziomy. Odrzucane jest całe wklejenie, a schowek
  je zachowuje, więc otwórz najwyższy poziom albo płytszą pętlę i wklej tam.

Załączniki obrazów agenta mają wspólny limit 20 MB, sprawdzany przed odczytem
każdego pliku, również dla powtórzonych referencji. Wyniki MCP usuwają nagłówki
uwierzytelnienia i poświadczenia z tekstu oraz zagnieżdżonych danych. Nazwy plików
są normalizowane przed zapisem, z zachowaniem rozszerzeń i limitu 255 znaków. Pola
CSV mieszczą się w limicie bajtów kroku, do 50 MB; odmowy parsera mają jawny typ.

Pętla mierzy w SQL najnowsze wyniki yield i nieobsłużone błędy przed ich pobraniem.
`WORKFLOW_FOREACH_MAX_OUTPUT_BYTES` domyślnie wynosi 10 MiB, łącznie z narzutem
kolekcji; przekroczenie daje `FOREACH_OUTPUT_TOO_LARGE`. Dla dużych wyników zwracaj
mniejsze wartości lub referencje plików. Kolizja klucza podsumowania z polem grupy
kończy się `SUMMARY_KEY_COLLISION`.

Wejścia przebiegów, konfiguracje draftów i przypięte wyniki muszą mieścić się
w formacie JSONB PostgreSQL. Niezapisywalny wynik węzła daje `INVALID_NODE_OUTPUT`,
bez automatycznego ponowienia i z zachowaniem poniesionych kosztów. Zewnętrzna
operacja mogła już się zakończyć; sprawdź ją przed ręcznym powtórzeniem węzła.

Wyniki węzła mają wspólny limit `WORKFLOW_NODE_MAX_OUTPUT_BYTES` (domyślnie 10 MiB): wynik próby, wyjście runa i odpowiedź webhooka łącznie. Przekroczenie daje `NODE_OUTPUT_TOO_LARGE`, zachowuje koszty i nie uruchamia automatycznego retry. Split out sprawdza liczbę po rozwinięciu (maks. 10 000) przed kopiowaniem oraz konserwatywnie szacuje rozmiar powielonych pól. Przekroczenie daje `SPLIT_OUTPUT_TOO_LARGE`. Większe dane przekazuj przez referencje plików.

Kontrola płytkiej projekcji pól modelu odrzuca też powielone duże wartości przed skopiowaniem całego wyniku przez serializację.

Socket workflow zachowuje tożsamość klucza organizacji i jego zakresy przy każdej klatce oraz odczycie strumienia. Klucz tylko do podglądu nie uruchamia runów; klucze nie śledzą prywatnych przebiegów człowieka ani nie piszą w osobistych czatach. Run zachowuje ograniczenia klucza dla workera, a cofnięcie klucza zamyka strumień przy następnym odczycie.

Galerie skills i kontekstu agenta w kroku pobierają wszystkie strony metadanych i pozwalają ponowić nieudany odczyt. Nowe wejścia evali mają limity JSONB i bajtów jak uruchomienie; starsze zbyt duże przypadki pozostają czytelne do usunięcia. Nieudany pakiet plików PDF lub sandboxa usuwa wcześniejsze zapisy tego pakietu, zachowując istniejące pliki. Skrypt zgłaszający błąd nadal zachowuje log diagnostyczny.

## Podsumowanie { #recap }

- Workflow to **draft, który edytujesz, i opublikowana, niezmienna wersja, która
  działa** — zacznij go od wyzwalacza lub z szablonu, a **Duplikuj** kopiuje draft do
  nowego workflow.
- **Wybór kroków** dodaje kroki - z **+**, z wyjścia kroku albo prawym przyciskiem; **kanwa** je łączy i
  odrzuca połączenie między niezgodnymi portami.
- Krawędź ustala **kolejność**, a bindingi niosą **wartości**; połączenie portów o tym
  samym kształcie tworzy bindingi za Ciebie.
- Parametr to **wartość albo dane z kroku** — **Dane** czyta je z osiągalnego, zgodnego
  typem wyjścia wcześniejszego kroku albo wstawia je do tekstu.
- Draft **zapisuje się sam**, a edycja z dwóch miejsc podnosi banner z **Zachowaj moje zmiany**
  lub **Wczytaj ich wersję**.
- **Opublikuj** jest zablokowany, dopóki problem istnieje, i waliduje ponownie na
  serwerze; wcześniejsze wersje pozostają widoczne tylko do odczytu, a **Przywróć do wersji roboczej** robi z jednej z nich z powrotem draft.
- Każda akcja ma **drogę klawiaturową**, a skróty edycji są bezczynne na opublikowanej
  wersji tylko do odczytu i w trybie **View only**.
- Workflow może mieć kilka niezależnych **wyzwalaczy**, np. Manual, Webhook i Schedule. Dodanie wyzwalacza zachowuje dotychczasowe wejścia i ich połączenia. Run wybiera jedno wejście i wykonuje tylko osiągalną z niego gałąź; nie czeka na inny wyzwalacz. Wspólny krok może czytać wyłącznie dane dostępne z każdego wejścia, które do niego prowadzi. Różne formaty danych znormalizuj osobno przed wspólnymi krokami.
- **Polityka** kroku ustala jego próby, limit czasu i to, czy jego błędy wychodzą
  portem **Error**; ciało kroku **Dla każdego** wykonuje się od **Element pętli** do **Wynik pętli** raz na każdy element.
- **Runy** wymienia każdy run, **Uruchom run** testuje draft albo uruchamia
  opublikowaną wersję, a run pokazuje swój graf krok po kroku tak, jak przebiegł.

Nową automatyzację można przekazać przez `prepare_workflow_draft`: jedna akceptacja tworzy prywatną tabelę i kompletny graf w jednej transakcji. Błąd walidacji wycofuje oba zasoby. `check_workflow_draft` sprawdza graf i odwołania do zasobów bez uruchamiania kroków i bez akceptacji zapisu. Jawnie informuje, że integracje pozostają niezweryfikowane. Testy wykonujące akcje nadal wymagają zgody; test harmonogramu przyjmuje zwykłe dane i automatycznie dodaje czas zdarzenia oraz skonfigurowane wartości. Widok runa odróżnia test szkieletu od weryfikacji integracji.


### Szkice follow-upów { #follow-up-drafts }

W konfiguracji oczekiwania na odpowiedź możesz też włączyć **Przygotuj szkic follow-upu po terminie**. Wybierz istniejący model i maksymalny koszt szkicu. Przy uruchomieniu workflow podaj kontekst do przygotowania treści. Agent działa tylko w gałęzi terminu po udanym sprawdzeniu skrzynki; zweryfikowana odpowiedź pomija szkic, a błąd skrzynki kończy sprawdzenie błędem. Agent nie ma narzędzi. Szkic zapisuje się w wyniku workflow, a powiadomienie prowadzi do niego. Przed wysyłką sprawdź aktualny wątek. Preset nie tworzy szkicu w Gmail/Outlook ani nie wysyła poczty.

Pakiety zasobów obsługują też workflow jako zasób główny przez `/workflows/{id}/export-preview`, `/workflows/{id}/bundle-export` i endpointy bundle-import. Wybierz definicje do skopiowania, ponownego użycia lub pominięcia. Import tworzy prywatne, nieopublikowane szkice bez aktywacji wyzwalaczy. Powiązania przesłanych plików i przypięte wyniki uruchomień nie są przenoszone. Wynik importu podaje ścieżki pominiętych powiązań; publikacja nadal sprawdza brakujące zasoby. Delegaci wymagają jawnego wyboru istniejącej opublikowanej wersji należącej do wskazanego agenta. Workflow obsługi błędów musi wskazywać dostępną opublikowaną obsługę awarii; szkice nigdy nie są automatycznie publikowane. Cykle tworzenia zależności wymagają ponownego użycia istniejącego zasobu lub pominięcia powiązania.

Powiązania wybranych kolumn tabel są pomijane do ręcznego wyboru na miejscu; powiązania całej tabeli używają wersji schematu docelowego.

Powiązania akcji Pythona korzystają ze schematu zasobów wybranej akcji. Ponowne użycie zasobu docelowego zmienia razem ID tabeli i wersję schematu. Pominięcie zależności akcji usuwa całe jej powiązanie; przed publikacją sprawdź kod Pythona. Eksport z wyborem konkretnych kolumn tabeli jest odrzucany: wyczyść wybór przed eksportem i wybierz kolumny ponownie w miejscu docelowym.

Subskrypcje współdzielonych źródeł zdarzeń nie są przenoszone w pakiecie workflow. Eksport i import usuwają identyfikator źródła, pokazują ścieżkę pominiętego powiązania i pozostawiają krok webhook wymagający źródła. Przed publikacją wybierz ponownie dostępne źródło w prywatnym szkicu; import nie włącza osobnego endpointu jako zastępstwa.
