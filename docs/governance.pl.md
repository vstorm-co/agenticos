---
source_sha: "d76f08b2c3ff"
---

# Governance { #governance }

Budżety, zatwierdzenia, alerty i ślad audytowy. Cztery rzeczy, które sprawiają,
że za platformę agentową można ręczyć kartą kredytową.

Wszystkie działają identycznie na każdej powierzchni (surface), ponieważ każda
powierzchnia przechodzi przez jeden runner.

Najnowszą z tych powierzchni jest **trigger**: agent uruchamiający sam siebie
według harmonogramu albo na przychodzące zdarzenie — issue na GitHubie,
przychodzący e-mail (zobacz [Koncepcje](concepts.md#trigger)).

Korzysta z tej samej ewidencji kosztów, kolejki zatwierdzeń i audytu.
[Przegląd dostępu rutyny](#routine-access) ustala, które wywołania wymagają
zatwierdzenia: rutyna może kazać narzędziu pytać lub je wyłączyć, ale nigdy nie
znosi zatwierdzenia wymaganego przez agenta.

Praca bez nadzoru określa też, co dzieje się z **odmową**:

- Odpalony run, który zatrzyma budżet, kończy się jako `budget_exceeded` i
  **czeka na kolejne odpalenie**, zamiast być ponawiany.
- Odpalony run, którego twórca nie może już wykonać — odszedł z organizacji albo
  stracił swój grant do agenta — **wyłącza trigger** i zapisuje wpis audytowy
  mówiący dlaczego.
- Odpalony run, który przewraca się na samym modelu — awaria providera,
  unieważniony klucz — zostaje zapisany jako `failed` i zostawiony do kolejnego
  odpalenia, zamiast wywracać heartbeat w ponawianie uderzeń w tę samą ścianę.
  `last_run_id` triggera dalej na niego wskazuje, żeby jego historia pozostała
  uczciwa.

Odmowa ponawiana przez heartbeat co minutę byłaby rachunkiem albo alertem, który
nigdy się nie kończy.

!!! warning "Czego nie połykamy: awarii, która nigdy nie stała się zapisem"

    Jeśli run osiągnął stan terminalny, ale zapis, który go rejestruje, nie
    został zacommitowany — zapis transkryptu albo stanu rozmowy, który podniósł
    wyjątek już po tym, jak odpowiedź była gotowa — odpalenie **wywraca flow**,
    zamiast raportować sukces. Run zapisany do połowy zostaje wycofany, zamiast
    zostać zacommitowany jako ukończony, choć nic za nim nie stoi.

Trigger zdarzeniowy dokłada na swojej krawędzi jeszcze jedną odmowę: webhook,
którego podpis nie weryfikuje się względem własnego sekretu triggera, to 403,
które w ogóle nie dociera do runnera.

Rutyny GitHub pokazują filtr autorów przy tworzeniu i edycji triggerów issue,
pull requestów i komentarzy. **Członkowie repozytorium (domyślnie)** dopuszcza
`OWNER`, `MEMBER` i `COLLABORATOR`; **Członkowie i contributorzy** dopuszcza też
`CONTRIBUTOR`. **Każdy** obejmuje osoby wnoszące pierwszy wkład i innych
zgłaszających. To powiązania autorów w GitHub, a nie role organizacji AgenticOS.
Boty i jawnie wykluczony login podłączonego konta pozostają zablokowane w każdej
opcji. Filtr autorów nie dotyczy pushy, runów workflow ani wydań. Istniejące rutyny
zachowują swoją politykę; brak `authors` w konfiguracji nadal oznacza `members`.

W historii rutyny jej zalogowany właściciel widzi **Ostatnie odfiltrowane zdarzenie
GitHub**: czas odrzucenia zweryfikowanego webhooka, przyczynę i politykę autorów
obowiązującą przy odbiorze. Diagnostykę zapisują webhooki rutyn i dostawy GitHub App.
Zachowujemy ostatnie zapisane odrzucenie, aktualizowane najwyżej raz na minutę na
rutynę według zegara bazy danych. Nie zapisujemy treści zdarzenia, tekstu autora
ani sekretu. Nie powstaje run i nie zużywamy limitu uruchomień. Brak diagnostyki oznacza brak zapisanego odrzucenia, a nie
potwierdzenie dostawy webhooka. Publiczne odpowiedzi webhooków pozostają bez zmian.

## Dostarczanie wyników rutyny { #routine-delivery }

Nowe rutyny domyślnie zapisują wszystkie wykonania we wspólnej historii tylko do odczytu. Twórca może kontynuować odpowiedź przez fork do prywatnego czatu. Opcja nowego prywatnego czatu dla każdego wykonania daje każdemu przebiegowi własną edytowalną rozmowę. Karta rutyny zachowuje przyciski edycji, wstrzymania i usunięcia, a Routines pokazuje wszystkie wykonania z linkami do czatów i szczegółów.

Przebiegi przyjęte przed aktualizacją trybów czatu zachowują wcześniejszy sposób dostarczania. Tylko te starsze przebiegi kopiują gotową odpowiedź do wcześniej wybranego celu, po ponownym sprawdzeniu aktywnego członkostwa twórcy i jego bieżącego prawa zapisu. Brak celu pozostawia odpowiedź w logu. Błąd dostarczania nie cofa zakończonego wykonania ani nie uruchamia ponownie agenta.

Powiadomienie o zakończeniu wskazuje rozmowę dopiero po udanym dostarczeniu.

`last_delivery_status` rozróżnia dostarczenie, sam log, brak odpowiedzi i niezakończony przebieg; stare wpisy pozostają nieznane do kolejnego wykonania. Migracja `0265_trigger_delivery_status.py` dodaje ten stan bez zgadywania wcześniejszych sukcesów.

Dla rutyny utworzonej w czacie prywatnym w komunikatorze, która otwiera nowy czat dla każdego uruchomienia (`chat_mode=per_run`), status to `pending`, dopóki bot nie opublikuje odpowiedzi, a potem `delivered` albo `unavailable` z powiadomieniem właściciela. Migracja `0363_trigger_delivery_pending.py` dodaje `pending`; jej cofnięcie odczytuje `pending` jako `delivered`. Zobacz [Odpowiedzi rutyn w czacie prywatnym](channels.md#routine-answers-in-a-private-chat).

Ustaw `ends_at` z przesunięciem UTC dla pracy ograniczonej w czasie oraz
`monthly_budget_usd` dla niższego limitu miesięcznego. Narzędzie aktualizacji
MCP pozwala usunąć oba ustawienia. Zwykły klucz API nie może upoważnić rutyny
do korzystania z osobistych kont jego wystawcy. Takiej zgody nie nadają też uruchomienia
w tle, podszywanie się ani wznowione tury grupowe lub publiczne.

Gdy inna osoba publikuje, cofa lub promuje wersję, **Act as creator** zostaje wyłączone w rutynach, do których ta wersja trafia: na środowisku, na które się przesuwa, także chronionym przez strażników, które przesunie się po ich przejściu, oraz w rutynach bez środowiska, gdy przesuwa domyślne. Taka rutyna czeka na przegląd właściciela. Rutyna przypięta do wersji albo działająca na środowisku, do którego wersja nie trafia, dalej uruchamia to, na co zgodził się jej twórca.

Przebiegi wykonywane co minutę rozliczają minione terminy niezależnie od kolejnej aktywacji, także dla wstrzymanych rutyn i obserwacji. Wyłączają aktywną pracę, zamykają jej nieaktualne blokery i anulują oczekujące powiadomienia bez wywołania modelu. Worker nadrabia zaległości po restarcie; sprzątanie może poczekać na workera lub kolejną partię, a kontrole terminu przed narzędziami i dostarczeniem odpowiedzi od razu odmawiają pracy po terminie.

Migracja `0269_routine_end_cleanup.py` dodaje znacznik rozliczonego terminu i częściowe indeksy oczekujących zakończeń. Nie tworzy zastępczych rutyn, zgód ani ustaleń. Przesunięcie końca ponownie uzbraja sprzątanie; ponowny przebieg nie powtarza rozliczonych efektów. Downgrade usuwa wyłącznie te dane pomocnicze, zachowując ustawiony koniec i tożsamość rutyny.

Obserwowane połączenie MCP zapisuje także generację autoryzacji. Zakończona ponowna zgoda OAuth lub jawna wymiana tokenu albo adresu unieważnia starą zgodę obserwacji na źródło, nawet gdy identyfikator połączenia pozostaje ten sam. Zwykłe odświeżenie tokenu, etykiety i zmiana konta domyślnego nie podmieniają tej tożsamości. Ponownie sprawdzone źródło jest dostępne dla późniejszych uruchomień; stary wstrzymany run nie może pożyczyć nowej zgody.

Po migracji `0270_mcp_authorization_generation.py` jawnie przejrzyj źródła istniejących obserwacji (`review_sources=true` lub **Ponownie zatwierdź dołączone źródła** w edytorze obserwacji). Starsze polityki pozostają czytelne, ale nie zgadują konta za historyczną autoryzacją. Poświadczenia dostawcy nie są odczytywane dla konta spoza dopuszczonej generacji. Opróżnij stare workery i zaktualizuj API oraz workery razem. Przed downgrade wstrzymaj obserwacje; wznawiaj je dopiero z kodem sprawdzającym generację i po przeglądzie źródeł. Wymiana poświadczeń czyści listę narzędzi poprzedniego konta do kolejnego udanego sprawdzenia.

Uruchomienia rutyn zachowują konta MCP i aliasy narzędzi dopuszczone dla danego wykonania. Wznowione wywołanie używa tych aliasów: zmiana nazwy konta lub konta domyślnego nie przekierowuje istniejącego zatwierdzenia. Delegaci pozostają w granicach dopuszczonych kont. Przed wywołaniem ponownie sprawdzane są właściciel konta, adres, generacja autoryzacji i lista narzędzi; nowe lub zmienione konta są odfiltrowywane przed odczytem poświadczeń.

Wstrzymana rutyna bez tego zapisu dopuszczenia nie może kontynuować wywołań MCP zarządzanych kont. Po przeglądzie dostępu rozpocznij nowy run. Domyślne zachowanie agenta interaktywnego i jawne polityki zatwierdzania nie zmieniają się; ustawienie rutyny dla narzędzi każdego konta należy do tego samego [przeglądu dostępu](#routine-access).

Wybór wersji pozwala śledzić domyślną opublikowaną wersję albo przypiąć jedną niezmienną wersję. Publikacja nie przesuwa pinu. Usuń go, aby ponownie śledzić wersję domyślną. Nazwane środowisko i pin wersji wzajemnie się wykluczają; nadal obowiązują bieżące uprawnienia, budżety i zatwierdzenia.

Formularz rutyny pozwala ustawić lub usunąć datę zakończenia. Data używa pokazanej przy polu strefy urządzenia, niezależnie od strefy harmonogramu cron, i trafia do API jako timestamp z offsetem. Edycja innego pola zachowuje dotychczasowy koniec bez zmian.

Rutyna przed każdym narzędziem ponownie sprawdza twórcę, aktywne członkostwo, rolę i granty uruchamiania, także w delegacjach i po zatwierdzeniu. Pauza, usunięcie, wygaśnięcie, cofnięcie zgody na osobiste konta lub zmiana tych uprawnień odmawia kolejnych wywołań. Kontrola nie cofa efektu już wysłanego do zewnętrznej usługi. Migracja `0260_routine_run_origin` zachowuje pochodzenie po usunięciu rutyny; starszy zaparkowany harmonogram, który utracił pochodzenie, jest odrzucany zamiast pożyczać uprawnienia zatwierdzającego.

Wbudowany serwer MCP AgenticOS wymaga opcji **Uruchamiaj jako ja**, również gdy używa go opublikowany delegat. Bez tożsamości użytkownika przegląd dostępu i tworzenie procedury odrzucają tę konfigurację z jasnym wyjaśnieniem. Włącz tę opcję albo usuń powiązanie platformowego MCP z agenta i jego delegatów. Platforma nigdy nie pożycza automatycznie tożsamości twórcy.

Historia procedury pokazuje też zablokowane i nieudane próby zakończone przed utworzeniem runu agenta. Każda ma czas, etap i wskazówkę naprawy. Nie naliczają kosztów modelu ani nie zawierają promptów, błędów dostawcy lub poświadczeń. Rekordy pozostają do usunięcia procedury lub organizacji. Błąd dostarczenia powiadomienia nie usuwa historii. Zadanie workera fire-trigger zapisuje osobny wynik zablokowany lub nieudany; zakończenie zadania kolejki nie oznacza poprawnego uruchomienia agenta.

Lista procedur mówi też, jeszcze przed kolejnym uruchomieniem, czy procedura się uruchomi. Każda procedura pyta te same mechanizmy sprawdzające co uruchomienie, ocenione w imieniu jej twórcy i bez skutków ubocznych: aktywne członkostwo twórcy i jego uprawnienie do uruchamiania agenta, wersję możliwą do uruchomienia, przegląd dostępu, to, czy procedura ufająca agentowi nadal może to robić, datę zakończenia, miesięczny budżet, poprzedni run czekający na zatwierdzenie lub odpowiedź oraz narzędzia, przy których procedura każe pytać.

Procedura, która nie uruchomi runu, ma czerwoną ramkę; taka z akcjami wymagającymi zatwierdzenia w razie użycia jest oznaczona na bursztynowo; wstrzymana procedura jest wyszarzona i nadal mówi, na co trafiłoby wznowienie. Każda linia podaje powód, a twórca dostaje przycisk naprawy. Gdy sprawdzanie trwa lub jego wynik jest niedostępny, neutralny komunikat informuje o tym zamiast sugerować gotowość. Po błędzie można ponowić sprawdzanie; Uruchom teraz nadal wykonuje własne kontrole dopuszczenia.

Karta Routines na pulpicie pokazuje procedurę, która się nie uruchomi, na samej górze i podaje powód w jej etykiecie. `POST /triggers/readiness` zwraca te same powody jako ograniczone kody dla maksymalnie 100 procedur naraz, pomija te, których wywołujący nie widzi, i nie podaje nazw źródeł, kont ani poświadczeń. Mechanizmy, na które odpowiada dopiero dostawca w czasie runu, nie są przewidywane; ich odmowy zostają w historii opisanej wyżej.

Dla jednej osoby w organizacji może trwać tylko jedno sprawdzanie gotowości naraz. Druga karta czeka lub ponawia próbę zamiast rozpoczynać równoległe, rozbudowane sprawdzanie. Zmiany zasobów źródłowych odświeżają widoczną gotowość; run główny czekający na człowieka zostaje odnaleziony w historii procedury także wtedy, gdy worker zatrzymał się przed zapisaniem go jako ostatniego runu. Podczas awarii Redisa to ograniczenie współbieżności obowiązuje osobno w każdym procesie API.

## Budżety { #budgets }

!!! abstract "Trzy poziomy, i nie są to warianty jednej liczby"

    Limit agenta mierzony względem sumy całej organizacji wyczerpują runy jego
    sąsiadów; limit organizacji mierzony względem jednego agenta nie jest żadnym
    pułapem. Zobacz [dlaczego nie da się ich zwinąć w jedno](#why-they-cannot-be-collapsed).

| Poziom | Ustawiany w | Mierzy | Podnosi |
| --- | --- | --- | --- |
| **Miesięczny agenta** | spec agenta | runy tego agenta | ten, kto może edytować agenta |
| **Miesięczny działu** | ustawienia działu | runy uruchomione przez jego członków, na dowolnym agencie | ten, kto ma `members:manage` i `budgets:manage` |
| **Miesięczny organizacji** | ustawienia organizacji | każdy run _oraz_ ingestię w organizacji | ten, kto ma `budgets:manage` |

Każdy miesięczny limit liczy cały koszt runu w miesiącu, w którym run się zaczął,
tak jak raporty wydatków. Run, który przechodzi przez granicę miesiąca - zaparkowany
na zatwierdzeniu ostatniego wieczoru i zatwierdzony pierwszego dnia - w całości
trafia do wcześniejszego miesiąca, a po wznowieniu jest sprawdzany względem wydatków
tamtego miesiąca, nie nowego.

**Nowa organizacja startuje z już ustawionym pułapem organizacji** —
`DEFAULT_ORG_MONTHLY_BUDGET_USD` wdrożenia ([konfiguracja](configuration.md),
$100 zaraz po instalacji) — więc świeżego tenanta nie dzieli od niespodziewanego
rachunku jeden rozbiegany agent. Od tego momentu jest to zwykły limit:
edytowalny w wierszu organizacji i egzekwowany dokładnie tak samo jak ustawiony
ręcznie. Wdrożenie, które woli startować bez limitu, zostawia to ustawienie
puste; tak czy inaczej limit istniejącej organizacji nigdy nie jest z tego
powodu zmieniany.

### Dlaczego nie da się ich zwinąć w jedno { #why-they-cannot-be-collapsed }

Kiedyś dało się, przez `min()`, i wynik był błędny. Limit agenta mierzony
względem sumy całej organizacji wyczerpują runy jego sąsiadów, i dokładnie to
sprawia, że nie jest on limitem. Limit organizacji mierzony względem wydatków
jednego agenta nigdy by nie zawiązał.

Więc każdy limit mierzy własną wielkość, a wyszukiwanie podróżuje razem z
ograniczeniem. Agent za $5 pod pułapem $50 wiąże teraz wtedy, gdy _on sam_ wydał
$5, a odmowa nazywa ten limit, który faktycznie zawiązał, zamiast wnioskować go
z tego, która z dwóch liczb była mniejsza.

Agent dalej nie może poluzować pułapu organizacji: wpis organizacji jest obecny
ze swoją własną liczbą niezależnie od tego, o co prosi spec, a wydatki agenta są
częścią wydatków organizacji — więc agent za $100 pod organizacją za $10 zostaje
zatrzymany na $10.

Oba limity są czytelne tam, gdzie są ich wydatki: limit organizacji w jej własnym
wierszu (`GET /orgs/{org_id}`), a limit każdego agenta jako `budget_monthly_usd`
na liście agentów — liczba z _opublikowanej_ wersji, bo to ją egzekwuje runner, a
nie to, co akurat obiecuje draft. Karta zapasu na dashboardzie zestawia je z
`GET /spend`, więc zbliżający się limit widać, zanim w historii runów zacznie
pojawiać się `budget_exceeded`.

Ta opublikowana liczba obowiązuje każdy run agenta, także run starszej wersji:
rutynę, środowisko albo krok workflow przypięte do niej, albo run wznowiony na
wersji, na której został zaparkowany. Przypięcie decyduje o tym, jak agent działa,
a nie o tym, ile może wydać.

### Limit działu { #a-departments-cap }

[Dział](departments.md#a-departments-budget) może mieć własny miesięczny limit.
Stoi między pozostałymi dwoma: run jest sprawdzany względem limitu agenta,
potem każdego działu z limitem, w którym jest osoba, która go uruchomiła, a na
końcu względem limitu organizacji. Każdy dział liczy miesiąc własnych członków,
więc osobę z Finansów i Sprzedaży zatrzyma ten z dwóch, który wyczerpie się
pierwszy, a odmowa go nazwie - _Sales department monthly budget exhausted_.

Lider działu i administratorzy dostają jedno powiadomienie, gdy dział przekroczy
80% miesiąca, i kolejne, gdy limit zatrzyma run. Run, którego nikt nie
uruchomił - harmonogram, gość na kanale - nie należy do żadnego działu i nie
jest liczony.

### Bezpiecznik godzinowy { #hourly-breaker }

Agent z limitem miesięcznym ma też limit godzinowy dla pracy, której nikt nie
śledzi: jego rutyn, obserwacji, wyzwalaczy zdarzeń, harmonogramów i komórek tabel.
Gdy agent wyda w bieżącej pełnej godzinie `budget.hourly_percent` miesiąca - 10%,
chyba że specyfikacja mówi inaczej, czyli 10 USD na godzinę przy 100 USD na
miesiąc - te przebiegi zatrzymują się z komunikatem _Agent hourly budget
exhausted_ do końca godziny, a kolejne wywołanie znów działa.

Właściciel i osoby
wskazane w alercie budżetu agenta dostają jedno powiadomienie na godzinę, a nie
jedno na każdy odrzucony przebieg. Czaty, kanały, API i kroki workflowu nie są
przez niego wstrzymywane; każdy wydatek wciąż się do niego wlicza. Część ustawia
pole Buildera **Godzinowa część budżetu miesięcznego**.

Godzina liczy to, co w niej wydano. Przebieg, który czekał na decyzję przez
zmianę godziny, wnosi swój wcześniejszy koszt do własnego i miesięcznych limitów,
ale nie do nowej godziny.

### Egzekwowanie odbywa się przed żądaniem { #enforcement-is-before-the-request }

!!! danger "Przed, a nie po"

    Sprawdzanie po fakcie oznacza, że żądanie, które złamało budżet, zostało już
    opłacone — a pętla może przekraczać limit o jedno drogie wywołanie za każdym
    razem.

!!! important "Nieudany run i tak zapisuje, ile wydał"

    Budżet, który ignoruje awarie, nie jest budżetem. Księgowanie dzieje się w
    bloku `finally` na każdej powierzchni, a commit jest jawny, a nie zostawiony
    kontekstowi sesji — ten wycofuje się przy każdym wyjątku i przy anulowaniu
    nie jest osiągany w ogóle.

!!! important "Punkt odniesienia to to, co wydały _inne_ runy"

    Oba wyszukiwania pomijają wiersz pytającego runa. Wznowiony run zachowuje
    swój wiersz, a do tego czasu `finish_run` zacommitował już to, co wydał —
    podczas gdy rejestr jest ponownie zasiewany tą samą kwotą, i musi być, bo
    inaczej dokończenie kontynuacji nadpisałoby koszt tym, co kosztowała sama
    kontynuacja. Liczony w obu miejscach, agent z limitem $10, który wydał $6 i
    zaparkował, wracał z `6 + 6 = 12` przy pierwszym żądaniu do modelu i dostawał
    odmowę, mając $4 zapasu, mówiąc swojemu właścicielowi, że osiągnął limit,
    którego wykorzystał w 60%. Limit organizacji dubluje się identycznie.

W obrębie jednego runa pomocnicze wywołania modelu, które capability wykonuje
wspólną ścieżką platformy, są sprawdzane tak samo:

- sędzia wywołań narzędzi, pytany raz na każde wywołanie;
- recenzent zatwierdzeń i recenzent runa;
- sprawdzenie ukończenia i przypomnienie systemowe;
- streszczenie wyniku narzędzia i streszczenie kompakcji;
- rozwinięcie zapytania i wnioskowanie filtrów w wyszukiwaniu wiedzy.

Równoległe trzymają swój szacowany koszt, dopóki się nie zakończą. Blisko limitu
czekają na swoją kolej, więc sąsiednie wywołania narzędzi przekraczają go łącznie
najwyżej o jedno żądanie, a nie o jedno każde.

Wywołanie, które czeka na miejsce dłużej niż timeout swojego żądania, zostaje
pominięte, tak jak przy wyczerpanym budżecie.

Narzędzia do obrazów, wideo i mowy oraz sesja agenta programistycznego w
sandboxie trzymają swój koszt tak samo, ale nigdy nie czekają: działają minutami,
więc blisko limitu takie wywołanie, które nie mieści się obok trwających, jest od
razu odrzucane. Klip wideo albo mowy trzyma swoją cenę, znaną przed jego
powstaniem; obraz i sesja programistyczna trzymają największe żądanie
zaksięgowane dotąd w runie.

Przeglądarka przegląda jedną stronę naraz i sprawdza każdy krok, zanim go wyśle.
Zdalny agent A2A i agent programistyczny na własnym komputerze osoby płacą z
własnych kont, nie z runu: księgują wpis bez ceny, który oznacza koszt runu jako
dolną granicę, i nie wydają niczego, co liczy limit. Taki wpis nie
blokuje następnego wycenionego żądania agenta: to żądanie nadal można sprawdzić
względem wydatków, które limit liczy. Lokalny agent działający na kluczu z vaulta
organizacji już się liczy: nikt nie wie, ile kosztował, więc następne żądanie pod
limitem w dolarach zostaje odrzucone.

Bramka jest twardym stopem dla runa, który _widzi_ wydatki, a własny koszt runa
ląduje w jego wierszu dopiero wtedy, gdy run się kończy.

Więc punkt odniesienia, który run odczytuje, to suma runów już zakończonych, a
**równoległe runy są dla siebie nawzajem niewidzialne**. Pięćdziesiąt runów
startujących razem w organizacji będącej jedno wywołanie od swojego limitu
odczytuje ten sam punkt odniesienia poniżej limitu, każdy rusza dalej i razem
przekraczają limit nawet o swój łączny koszt.

To właściwość agregatu, który nie ma pojedynczego wiersza do zablokowania — w
przeciwieństwie do przekroczenia na run i na pętlę powyżej, które sprawdzenie
przed żądaniem faktycznie ogranicza. Dlatego limit jest pułapem na
**zacommitowane** wydatki, a nie bramką szeregującą jednoczesne runy.

Wdrożenie, które potrzebuje ścisłego limitu, przepuszcza swoich agentów przez
jedną kolejkę, zamiast równolegle.

### Evale wydają z tych samych budżetów { #evals-spend-from-the-same-budgets }

[Eval run](evals.md) składa się ze zwykłych runów, więc każdy przypadek jest
sprawdzany względem limitów agenta i organizacji przed każdym żądaniem do
modelu, a to, co wyda, liczy się do obu - nie ma osobnego budżetu na evale.
Duży dataset może więc zużyć miesięczny budżet, którego potrzebuje ruch
produkcyjny. Start runa pokazuje, ile każdy limit zachowa po wydaniu szacunku,
i jest odrzucany, zanim cokolwiek się uruchomi, gdy szacunek przekracza to, co
zostało w którymkolwiek z nich; zob.
[Budżet, który zostaje](evals.md#the-budget-it-leaves).

### Run kosztuje więcej niż jego żądania do modelu { #a-run-costs-more-than-its-model-requests }

Wyszukiwanie w wiedzy najpierw osadza pytanie, zanim będzie mogło go użyć do
szukania, a to osadzanie jest księgowane na runa, który o nie poprosił. Usługa
osadzeń jest globalna dla procesu — obsługuje naraz każdy run i każde zadanie
ingestii — więc księguje na tym runie, który jest _aktualnie mierzony_, zamiast
przyjmować budżet jako argument.

Przez co licznik staje się czymś, o czym powierzchnia może zapomnieć, a
zapomnienie jest ciche: żadnego wyjątku i żadnego ostrzeżenia, po prostu run,
który raportuje mniej, niż wydał, i miesiąc organizacji, który tego nigdy nie
zobaczy. Dlatego licznik należy do przygotowanego runa, a nie do powierzchni.
Otwarcie go nie jest krokiem, o którym nowa powierzchnia musi wiedzieć, bo nie
ma sposobu, żeby wykonać przygotowanego agenta bez niego.

Capability [Długie rozmowy](reference/capabilities.md#context-management) to ta
druga taka rzecz. Jej strategia podsumowująca zapisuje podsumowanie przez
agenta, którego buduje sama, więc to żądanie nie przechodzi przez żadną bramkę
budżetu; capability księguje to, co kosztowało, na tym samym liczniku. Bycie
_poza_ bramką ma jedną konsekwencję, którą warto znać: wydatek zostaje zapisany,
a nie odrzucony, więc kompaktowanie przekraczające limit zatrzymuje run na
kolejnym żądaniu.

### Koszt, którego nie dało się zmierzyć, mówi o tym wprost { #a-cost-that-could-not-be-measured-says-so }

Stav przyjmuje też kursy wdrożenia dla waluty rachunku, w tym EUR. Ustawiony kurs NOK ma pierwszeństwo przed opisanym poniżej starszym `STAV_NOK_PER_USD`. USD pozostaje walutą zapisu kosztu, a zużycie zachowuje faktyczną walutę rachunku i zastosowany kurs.

Koszt naliczony przez Stav ma pierwszeństwo przed katalogiem: `usage.cost` z
`cost_currency`, w odpowiedzi lub w końcowym usage streamu, zarówno dla Chat
Completions, jak i Responses. Nagłówek `x-stav-cost` tylko go powtarza i nie
jest odczytywany.

USD używane jest wprost;
NOK wymaga `STAV_NOK_PER_USD` ([konfiguracja](configuration.md)), utrzymywanego
przez operatora. To NOK za dolara: wartość `10` dzieliłaby NOK przez 10;
nie jest to rekomendacja bieżącego kursu. Kurs nie jest pobierany automatycznie.
Usage zachowuje kwotę, walutę, kurs i koszt w USD, a ledger oznacza źródło jako
raportowane przez dostawcę. Nieprawidłowy lub brakujący koszt dostawcy pozwala na wycenę z katalogu. Poprawny rachunek bez obsługiwanego kursu pozostaje niewyceniony: jego pierwotna kwota i waluta są zachowane, a run z limitem odmawia kolejnych żądań. Skonfigurowana własna wycena tokenów nadal ma pierwszeństwo.

Koszt raportowany przez OpenRouter ma tak samo pierwszeństwo przed katalogiem. Przychodzi w USD w odpowiedzi lub w końcowym usage streamu. Z własnym kluczem dostawcy (BYOK) to opłata OpenRouter plus koszt inferencji u dostawcy źródłowego, a run jest obciążany sumą. Model, którego katalog nie zna, jest wyceniany z tego kosztu. Odpowiedź bez poprawnego kosztu jest wyceniana z katalogu, a własna wycena tokenów w profilu nadal ma pierwszeństwo. Profile decyzyjne są wyceniane jak dotąd.

Bez użytecznego kosztu raportowanego przez dostawcę wycena korzysta z
`genai-prices`. Pakiet nie zna każdego modelu. Gdy run trafia na taki, dla którego nie ma
wpisu, to żądanie jest księgowane na zero, a run zostaje oznaczony jako
`cost_is_partial` — suma jest zaniżona dokładnie o to, ile kosztowały tamte
żądania, a uczciwe jej odczytanie to **dolna granica**.

Ta flaga podróżuje teraz całą drogę w dół. Jest w wierszu runa, w wierszu
wiadomości, który zapisuje tura, i w sumie, którą raportuje rozmowa; każda
powierzchnia rysująca pieniądze rysuje przed nimi `≥` zamiast liczby, którą
czyta się jako dokładną. Null w wiadomości zapisanej, zanim kolumna istniała,
oznacza _nie zapisano_, co nie jest tym samym twierdzeniem co „dokładne” —
klient oznacza tylko to, co wie.

**Każda powierzchnia zapisuje to teraz, a każda tura zapisuje swój własny
udział.** Wiadomość zapisana przez kanał, API albo widget do niedawna nie niosła
żadnego kosztu, więc wątku na Slacku nie dało się zsumować. Zapisywana liczba to
_różnica_ względem tego, co deklarują już wcześniejsze tury tego runa, a nie
liczba z wiersza runa: wiersz runa jest skumulowany, a run, który zaparkował i
został wznowiony, zapisuje dwie tury asystenta — ostemplowanie obu liczbą z
wiersza policzyłoby zaparkowaną połowę dwa razy. Wiadomości jednego runa sumują
się więc dokładnie do tego, co run deklaruje, że wydał.

**Tura, w połowie której run został zatrzymany, mówi o tym wprost.** Anulowany
run zostawia to, co agent zdążył napisać, gdy socket się zamknął albo wciśnięto
`stop`, a czyta się to dokładnie jak skończoną odpowiedź — więc czytelnik bierze
uciętą za wszystko, co agent miał do powiedzenia, a wydane pieniądze wyglądają,
jakby kupiły właśnie to. Transkrypt niesie status runa dla każdej tury, a czat to
zaznacza.

### Jak pełne jest okno kontekstu { #how-full-the-context-window-is }

Trzeci pułap, i ten, którego nikt nie widzi nadchodzącego. Budżet odmawia
komunikatem, z którym da się coś zrobić. Workspace odmawia zapisu. **Okno
kontekstu** zostaje odrzucone przez providera, w środku odpowiedzi, a run po
prostu się wywraca.

Dlatego każdy agent nosi wskaźnik — nie tylko ten, który ma podpiętą
capability [Długie rozmowy](reference/capabilities.md#context-management), bo
ostrzeżenie liczy się najbardziej dla agenta, który _nie_ będzie kompaktował.
Raportuje on, ile tokenów niosło ostatnie żądanie tury, _po_ ewentualnym
kompaktowaniu: odczyt spada, gdy kompaktowanie działa, bo mierzy to, co wyszło, a
nie to, co trzyma rozmowa.

Ta liczba to własne `input_tokens` providera, a nie oszacowanie historii.
Liczenie znaków nie widzi definicji narzędzi, a te są płatne przy każdym żądaniu
— tysiące tokenów u agenta z wiedzą, sandboksem i delegacją, czyli jedna trzecia
prawdziwej liczby brakująca dokładnie w momencie, w którym ta liczba ma
znaczenie.

**Licznik jest zapisywany na turze; udział procentowy nie.**

To, ile jest historii, przeżywa zmianę modelu. To, jaką częścią okna ona jest,
już nie — a czat pozwala przełączyć model między turami.

Historia o długości 500 000 tokenów to połowa modelu z kontekstem 1M i **390%**
modelu ze 128K, a to drugie to żądanie, które provider odrzuca wprost. Udział
zamrożony razem z odczytem dalej pokazywałby „50%”.

Konsola oblicza wykorzystanie na podstawie okna aktywnego modelu. Jawna wartość
`context_window` w **Długich rozmowach** określa okno kompaktowania agenta.
Po wybraniu innego profilu konsola stosuje mniejszą z dwóch wartości: tego
ustawienia i okna zapisanego w profilu. Jeśli wybrany profil nie ma zapisanego
okna, konsola pomija procent. Dla opublikowanego modelu brakującą wartość
profilu może uzupełnić rejestr cen.

Ta zmiana modelu jest też tym, do czego służy kompaktowanie. Jego progiem jest
**ułamek rozstrzygany na każde żądanie** względem modelu, do którego to żądanie
idzie, więc historia, która wygodnie mieściła się w starym oknie, zostaje
skompaktowana już przy następnej turze pod nowym — zanim żądanie wyjdzie, a nie
po tym, jak provider je odrzuci. Agent bez podpiętego kompaktowania ma zamiast
tego wskaźnik, i nic więcej.

**Próg mierzy to, co zmierzył provider.** Kotwiczy się na najnowszej odpowiedzi
niosącej zużycie od providera — `input_tokens` tamtego żądania policzyły
instrukcje, każdy schemat narzędzia i każdą wcześniejszą wiadomość — i szacuje
wyłącznie to, co pojawiło się po niej. Dlatego odtwarzana rozmowa niesie koszt
każdej odpowiedzi: bez kotwicy próg liczy znaki, a prawdziwy agent odczytał tu 9
tokenów tam, gdzie provider policzył 3859. Wskaźnik pokazywał 77%; próg nie
widział nic do zrobienia.

**Podsumowanie jest zachowywane.** Kompaktowanie przepisuje wiadomości jednego
runa; wątek między turami jest odbudowywany z transkryptu, więc podsumowanie
było kiedyś wyrzucane na granicy tury, a następna tura kupowała kolejne, nad
historią dłuższą o jedną turę — dwie kolejne tury prawdziwej rozmowy zapłaciły
tu każda za podsumowanie tych samych pięciu wiadomości, a drugie ogłosiło, że
podsumowuje dziewięć. Dlatego skompaktowana historia jest zapisywana do rozmowy
razem z tym, jak daleko sięga, a następna tura startuje od niej i odtwarza tylko
to, co powiedziano od tamtej pory. Ponowne otwarcie wątku zastaje to samo, co
widzi model.

Zachowywane jest tylko podsumowanie. Odrzucenie najstarszych wiadomości i
wyczyszczenie wyników narzędzi nic nie kosztują przy powtórzeniu, a zapisanie ich
utrwaliłoby stratę, która dziś jest rozważana na nowo względem okna przy każdej
turze.

Jedno ustawienie nie może zadziałać i mówi o tym, zamiast działać. Gdy same
instrukcje i schematy narzędzi przekraczają próg, żadne podsumowanie nie zejdzie
poniżej niego — nie ma ich w historii do podsumowania. Każde żądanie kupowałoby
wtedy podsumowanie, które nic nie zmienia. Kompaktowanie jest pomijane, czat mówi
dlaczego, a naprawa należy do autora: większe okno albo wyższy ułamek.

Ta odmowa opiera się na liczbie, którą produkuje _odpowiedź_, więc tura nie może
zmierzyć swojej własnej, zanim musi zdecydować — a tura czatu to zwykle jedno
żądanie. Rozmowa niesie ostatni odczyt, a run od niego startuje. Pierwsza tura
wątku nie ma się więc na czym oprzeć i kompaktuje zgodnie z konfiguracją; od
drugiej odmowa jest dostępna. Odrzucane są tylko te strategie, które coś kupują:
odrzucanie najstarszych wiadomości i czyszczenie wyników narzędzi nie wołają
modelu, więc działają niezależnie od tego, jakie jest okno.

### Delegacja wydaje z budżetu rodzica { #delegation-spends-the-parents-budget }

Run może zawierać całą rozmowę innego agenta — zobacz
[delegat kontra wbudowany specjalista](concepts.md#delegate-vs-inline-specialist).
Jeden run ma **jeden rejestr wydatków** i każdy delegat zapisuje do niego. To
właśnie sprawia, że limit rodzica widzi wydatki delegacji przed swoim kolejnym
żądaniem do modelu, dokładnie w momencie, w którym delegacja zwielokrotnia to,
ile może kosztować tura. Każdy wpis jest ostemplowany delegacją, która go
zaksięgowała, i to dzięki temu jeden rejestr dalej odpowiada na pytanie „ile
kosztował _ten_ delegat” — zobacz niżej.

Wynika z tego, że **limity, które wiążą wewnątrz delegacji, to limity rodzica**.
Własny `budget.monthly_usd` delegata nie jest egzekwowany w trakcie runa rodzica:
dwie bramki mierzące jeden rejestr liczyłyby każde żądanie podwójnie, a pułap,
który ma znaczenie, to ten na runie, który ktoś uruchomił. Własny limit delegata
dalej rządzi runami _samego delegata_.

Każdy delegat wycenia jednak własne żądania, bo bramka wycenia to, co zapisuje:
delegat na Anthropic mierzony przez bramkę zbudowaną dla OpenAI byłby wyceniany
według złego katalogu — po cichu i zwykle jako niewyceniony.

Istnieją trzy dalsze pułapy, bo budżet jest kiepskim sposobem na zatrzymanie
fan-outu — orientuje się dopiero wtedy, gdy pieniądze już poszły. `max_depth`
ogranicza zagnieżdżenie, `max_fanout` ogranicza, ile delegacji działa naraz, a
własne `max_steps` każdego delegata ogranicza jego pętlę. Zobacz
[capability `subagents`](reference/capabilities.md#delegation).

Dwa z tych trzech należą do samego delegata, i to jest granica, której budżet nie
przekracza: `max_steps` jest odczytywane ze speca delegata, a jego `max_depth`
ogranicza, jak głęboko _on_ może zejść, niezależnie od tego, ile miejsca zostało
jego wołającemu. Limit na wydatki jest limitem na run, który ktoś uruchomił;
limit na zagnieżdżenie to decyzja podjęta przez autora delegata i przeczytana
przez jego recenzentów, więc wołający nie może jej poszerzyć.

### Jako co zapisywany jest zdelegowany run { #what-a-delegated-run-is-recorded-as }

Delegacja do **opublikowanego** agenta dostaje własny wiersz w `agent_runs`,
niosący `parent_run_id` i id zadania delegacji. **Wbudowany specjalista** nie
dostaje żadnego: nie ma agenta, któremu można by go przypisać, więc jego koszt
należy do _runa_, a zapisem jest wywołanie narzędzia w transkrypcie.

Tylko którego runa — na to pytanie odpowiedziało
[#228](https://github.com/vstorm-co/agenticos/issues/228).

- Specjalista bezpośrednio pod własnym agentem runa księguje się na **wiersz
  najwyższego poziomu**, który i tak jest całym rejestrem.
- Specjalista pod **opublikowanym delegatem** księguje się na wiersz _tego
  delegata_, a nie na ten najwyższego poziomu — więc miesiąc delegata zawiera to,
  co wydał jego specjalista, i to jedyne miejsce, w którym mogłoby to uczciwie
  wylądować.

Każdy wpis w rejestrze niesie więc dwa przypisania: delegację, która go wykonała,
dla panelu, oraz najbliższy wiersz agenta, na który się księguje, dla miesiąca.

Oba są równe przy każdym żądaniu, które opublikowany delegat wykonuje na własny
rachunek, a rozjeżdżają się tylko pod wbudowanym specjalistą — którego panel
zachowuje własny udział, podczas gdy jego wydatki trafiają do wiersza przodka.

!!! important "Wiersz rodzica jest źródłem prawdy; wiersz dziecka to jego udział w nim"

    Delegat wydaje do wspólnego rejestru, a **każdy wpis w tym rejestrze niesie
    delegację, która go wykonała**. Koszt delegacji to suma jej własnych wpisów —
    żądań wystawionych przez jej własnego agenta, wycenionych raz, przez to samo
    wyszukiwanie, którego używa suma runa. Jest dokładny w obu trybach i na
    każdej głębokości, i nie zależy od tego, kiedy akurat delegacja została
    rozliczona.

    Kiedyś zależał dokładnie od tego i były to dwie usterki. Liczba była
    *przyrostem* wspólnej sumy w trakcie delegacji, więc delegacja w tle —
    rozliczana przy kolejnym odpytaniu, które może nastąpić po tym, jak rodzic
    już odpowiedział — wchłaniała wszystko, co rodzic wydał w międzyczasie:
    delegat, który wydał $0,01, był zapisywany jako $0,51, jeśli rodzic wydał
    potem $0,50. A delegat, który deleguje dalej, miał wydatki własnych delegatów
    wewnątrz swojego okna, a ich wiersze zapisują je ponownie, więc jego suma
    miesięczna liczyła jego wnuki.

    Rozdzielenie tego na rejestr *na agenta* to wciąż projekt, którego należy
    unikać — to właśnie on sprawia, że limit rodzica w ogóle przestaje wiązać.
    Jeden rejestr z przypisaniami zachowuje obie właściwości: limit rodzica widzi
    każde żądanie przed kolejnym, a każdy zdelegowany wiersz mówi, ile wydał ten
    jeden agent, wliczając jego własnych wbudowanych specjalistów i wyłączając
    jego opublikowanych delegatów.

    Wiersz rodzica pozostaje źródłem prawdy dla runa. Jego `cost_usd` to cały
    rejestr, z delegatami włącznie, i to nim obciążana jest organizacja; wiersze
    dzieci dzielą te same pieniądze według agenta i nigdy do nich nie dodają.
    `cost_is_partial` jest również per wiersz: rodzic na modelu, którego
    `genai-prices` nie zna, czyni sumę rodzica dolną granicą i nie mówi nic o
    delegacie, który działał na modelu wycenionym.

    `started_at` i `ended_at` zdelegowanego wiersza to **własny** przedział
    delegacji, odczytany z uchwytu zadania, który biblioteka stempluje, gdy
    delegat startuje i gdy kończy — a nie moment rozliczenia wiersza. Liczona od
    rozliczenia, delegacja w tle czytała się jako run o zerowym czasie trwania w
    złym momencie, uszeregowany po pracy, która skończyła się przed nią; dwie,
    które naprawdę na siebie zachodziły, były zapisywane w tej samej chwili i nic
    nie mówiło, że tak było. Terminalny uchwyt z końcem, ale bez startu — delegat
    anulowany albo przewrócony, zanim zaczął się wykonywać — zapisuje przedział o
    zerowej długości w tym końcu, nigdy null; a tam, gdzie biblioteka odmawia,
    zanim uchwyt w ogóle powstanie — nieznane `chat_trace_id` — żaden zdelegowany
    wiersz nie jest zapisywany. Delegacja, która zaparkowała na zatwierdzeniu,
    rozciąga się na każdą turę, w której działała: jej najwcześniejszy start jest
    przenoszony przez parkowanie tak samo jak jej koszt (niżej), więc wiersz
    zaczyna się wtedy, gdy delegat zaczął po raz pierwszy, i kończy się wtedy, gdy
    skończył naprawdę — a nie przy wznowieniu, które go rozliczyło. Nie są one
    sumowane tak jak koszt; uczciwą odpowiedzią jest start pierwszego segmentu i
    koniec ostatniego.

**Delegacja, która zaparkowała na zatwierdzeniu, to więcej niż jeden udział.**
Jej tury działały w różnych procesach, na różnych rejestrach, a rejestr
wznowionej tury to świeży obiekt, który nie trzyma niczego sprzed parkowania —
więc wiersz dziecka zapisuje wszystkie segmenty dodane do siebie: stan
zaparkowany zachowuje to, ile delegacja kosztowała, gdy się zatrzymała, a tura,
która ją kończy, dokłada własny udział. Zapisywany jest jeden wiersz, raz, przez
turę, w której delegacja się kończy — delegat, który zaparkował dwa razy,
zostawia trzy segmenty i jeden wiersz.

`cost_is_partial` jest przenoszona tak samo, i z powodu, którego pieniądze nie
dzielą: jest teraz per wiersz, a nie per run, więc delegat, który wykonał
niewycenione żądanie _przed_ zatwierdzeniem i wznowił się na wycenionym modelu,
inaczej deklarowałby w swoim wierszu dokładny koszt. Flaga jest prawdziwa, jeśli
była prawdziwa dla któregokolwiek segmentu.

Warto to powiedzieć, bo awaria, którą to zastępuje, była niewidzialna. Wiersz
trzymał kiedyś tylko to, co delegat wydał _po_ ostatnim wznowieniu, co przy
zwykłym kształcie — wykonaj pracę, potem poproś o pozwolenie na działanie na jej
wyniku — jest tą mniejszą połową. Nic nie przestawało się zgadzać, bo pieniądze
przez cały czas były w wierszu rodzica; błędna była każda liczba odpowiadająca na
pytanie „ile kosztował ten delegat”.

Wiersz dziecka jest tym, co czyni odpowiadalnymi dwa różne pytania, a każde chce
przeciwnej arytmetyki:

| Pytanie | Wiersze dzieci |
| --- | --- |
| **Ile jest winna organizacja?** | **wyłączone** — wiersz rodzica zawiera już te tokeny, więc liczenie obu obciąża organizację dwa razy za jedno żądanie |
| **Ile kosztował _ten agent_ w tym miesiącu?** | **włączone** — wiersze delegata to jedyne miejsce, w którym zapisane są jego własne wydatki, a każdy z nich trzyma własne żądania tego agenta i żądania jego wbudowanych specjalistów ([#228](https://github.com/vstorm-co/agenticos/issues/228)), ale nie jego opublikowanych delegatów, którzy mają własne wiersze |

To drugie sprawia, że na pytanie „ile researcher kosztował w tym miesiącu” da się
odpowiedzieć $40, i to na nim odpalają się raport użycia per agent albo alert
budżetowy na tym agencie. Miesięczna liczba organizacji niesie też wydatki na
ingestię, czego liczba per agent nie robi: indeksowanie współdzielonej bazy
wiedzy nie jest wydatkiem niczyjego agenta.

Przewrócony wiersz dziecka podlega też regule rodzica o tym, co może mówić
`error`. Pod delegatem podnosi się klient modelu, którego komunikat może nieść
URL nieudanego żądania — z kluczem włącznie, na własnym endpoincie — więc wiersz
i zamykająca ramka delegacji przechowują to samo kontrolowane zdanie co wiersz
rodzica, a własny tekst providera trafia do logu serwera. Delegat zatrzymany
przez swój limit użycia albo przez pułap budżetu zachowuje komunikat limitu w
całości: to pułap wykonujący swoją pracę, a nie awaria do zdiagnozowania.

Reguła sięga też transkryptu _rodzica_. Gdy agent deleguje w tle, odpytuje
`check_task` i `wait_tasks` o wynik, a to, co one odpowiadają, staje się wierszem
wywołania narzędzia w rozmowie — przechowywanym w całości, bo zwrot z narzędzia
jest własną odpowiedzią narzędzia, a nie czymś, co ta platforma ułożyła. Dlatego
nazywają one klasę wyjątku, zamiast powtarzać komunikat providera, co zapewnia
`subagents-pydantic-ai` 0.2.20 i co jest powodem, dla którego to właśnie ta
wersja jest wersją minimalną.

**Okienkowa liczba na dashboardzie też to niesie.** `GET /stats/usage` odpowiada
blokiem `cost` dla dowolnego okresu wybranego filtrem, a ten blok to runy _plus_
ingestia — ta sama arytmetyka, którą mierzy się limit miesięczny — z
[częściami](#what-the-dashboards-aggregates-show) obok, żeby czytelnik widział,
gdzie poszły pieniądze, bez odejmowania. Do 0.0.152 raportował samą połowę modelową, co stawiało na jednej
karcie dwie różne definicje kosztu: nagłówek poruszał się z filtrem okresu i
liczył runy, podczas gdy linia od początku miesiąca pod nim liczyła cały
rachunek, i nic nie mówiło, że odpowiadają one na różne pytania. Na wdrożeniu,
które indeksuje dokumenty, po prostu się nie zgadzały.

Przy `scope=own` połowa ingestii jest zerem, a nie udziałem: dokument jest
indeksowany przez workera, a `ingestion_spend` nie zapisuje żadnego użytkownika,
więc obciążenie okna jednej osoby za kolekcję zsynchronizowaną przez kogoś innego
byłoby wymyślaniem jej wydatków.

**Każde zapytanie musi powiedzieć, na które z dwóch pytań odpowiada**, a domyślna
jest pierwsza kolumna. Liczba od początku miesiąca i stojący za nią rozkład per
agent wyłączają wiersze dzieci, więc żaden run nie jest liczony dwa razy — a e-mail
organizacji o użyciu raportuje cały rachunek za swój okres, a nie sumę jednego z nich.
Włączają je tylko pytania zadane _o jednego agenta_. Trzy z tych pięciu zapytań
trafiły na produkcję bez tego rozróżnienia i każde raportowało $1,40 za $1,00
pracy; jeśli dochodzi nowe, domyślne jest to bezpieczne.

#### Dwa pytania o dostawcę potrzebują trzeciej odpowiedzi { #the-two-vendor-questions-need-a-third-answer }

**Według providera** (By provider) i **Według klucza** (By key) nie mogą użyć żadnej z tych kolumn, a pomyłka w tym
miejscu jest na ekranie niewidoczna. Wyłączenie wierszy dzieci sumuje poprawnie,
ale przypisuje pieniądze delegata dostawcy _rodzica_, bo to jest provider w
sumowanym wierszu: orkiestrator na OpenAI delegujący pracę za $0,40 agentowi na
Anthropic raportował `openai $1.00`i ani jednego wiersza Anthropic. Włączenie
ich raportowało`openai $1.00` + `anthropic $0.40` — więcej niż rachunek.

Dlatego te dwa sumują **własne** wydatki każdego runa: jego koszt pomniejszony o
koszty jego bezpośrednich delegacji. `openai $0.60` + `anthropic $0.40`, co jest
i właściwym przypisaniem, i właściwą sumą. Zagnieżdża się to — delegat, który
delegował dalej, ma swoje wnuki odjęte przez siebie, raz — a zsumowane po każdym
wierszu dalej daje rachunek, bo koszt każdego dziecka jest dodawany przez jego
własny wiersz i usuwany przez wiersz jego rodzica. Klucz działa tak samo i znaczy
więcej: to klucz ktoś rotuje, gdy rachunek wygląda źle.

### Budżet rozmowy głosowej { #a-voice-calls-budget }

[Rozmowa głosowa](voice.md) jest runem, a jej wydatki liczą się do budżetów
agenta i organizacji jak każde inne. Różnią się trzy rzeczy, bo rozmowy nie da
się sprawdzić przed każdym żądaniem tak, jak sprawdza się run tekstowy:

- **Zanim się zacznie**, najdłuższy możliwy czas rozmowy pomnożony przez
  najgorszą cenę modelu za minutę jest porównywany z pozostałym budżetem.
  Rozmowa, na którą nie byłoby stać, jest odrzucana, zamiast zacząć się i zostać
  ucięta.
- **W trakcie**, każda odpowiedź jest księgowana na runie, gdy się skończy, a
  wydatki miesiąca są odczytywane na nowo co 15 sekund, więc widać runy, które w
  tym czasie wydają. Budżet, który wyczerpie się w trakcie rozmowy, dostaje jedno
  wypowiedziane zdanie i kończy rozmowę, zapisaną jako `budget_exceeded`.
- **Jej długość należy do agenta.** Rozmowa trwa najwyżej tyle, ile najdłuższa
  rozmowa agenta, domyślnie 10 minut i najwyżej 50; nie ma osobnej puli minut
  rozmów, więc budżety są jedynym limitem tego, co rozmowy wydają.

Rozmowę, której proces umarł, zamyka przemiatanie rozmów głosowych z kosztem
zapisanym przez jej ostatni heartbeat - inaczej niż run tekstowy, którego
wydatki umierają razem z jego procesem.

### Praca z własnej inicjatywy { #proactive-work }

Runy, które przygotowują nocne sugestie, są zapisywane pod opublikowanym agentem
startowym **AgenticOS** organizacji (slug `agenticos`), żeby każdy miał wiersz, koszt i
ślad. Agent startowy się nie wykonuje i nie wybiera modelu: każdy taki run niesie
[rolę systemową](#system-agents), która wykonała pracę. Model i limity wybierasz w
**Organizacja → AI i usługi**, na karcie **Codzienny briefing i sugestie**.

Aktywność pomija te runy, dopóki nie wybierzesz **Pokaż je** nad jej listą albo **Praca
platformy** w filtrze **Pochodzenie**. Każdy z nich pokazuje swoje żądania do modelu i ich koszty
oraz zapisaną wymianę, łącznie z wynikami narzędzi i końcową strukturalną odpowiedzią.
Nieudane sprawdzenia zachowują wymianę dostępną sprzed błędu. Te zapisy wymagają
`runs:view`, jak inne zapisy Aktywności, i nie tworzą rozmów w Czacie. Starsze
uruchomienia nie odzyskają wymian, które nigdy nie zostały zapisane; zapisy zbyt duże
wyraźnie mówią, że zostały przycięte.

Pole modelu korzysta z tego samego wyboru dostawcy, modelu i klucza z sejfu co
Builder agenta. Uprawnienie `models:manage` pozwala utworzyć tam profil
modelu; bez niego wybiera się istniejący profil. Nowy profil jest zapisywany
od razu. **Zapisz** stosuje wybór do nocnych sugestii. Briefing wylicza istniejące znaleziska bez wywołania modelu. Obserwacje wybranego
agenta współdzielą limit na osobę.

Platforma robi też trochę z własnej inicjatywy. W nowej organizacji jest to włączone:
codzienny briefing działa od razu, a sugestie czekają, aż ktoś wybierze dla nich model.
Przełącznik na tej samej karcie wyłącza jedno i drugie (`budgets:manage`).

W nocy, w dni i o godzinie, które wybrała organizacja - w strefie czasowej każdej osoby
albo godzinę przed godzinami pracy podanymi w jej profilu - zadanie w tle przegląda, nad
czym osoba pracuje. Przegląda to znowu około 30 sekund po zmianie, na przykład po
zakończonej turze czatu. Proponuje rutynę, agenta, zadanie, otwartą sprawę albo funkcję
wartą wypróbowania oraz pierwsze wiadomości, które oferuje jej pusty czat
([Konsola](console.md#chat)). Jeden przegląd czyta:

- Własne czaty osoby, czaty z każdego projektu, który widzi, i wątki na kanałach, w
  których bierze udział, także zarchiwizowane, wstecz do pierwszej wiadomości albo do
  ostatniego wymazania jej pamięci. Czyta to, co napisali tam wszyscy, i to, co
  odpowiedzieli agenci. Czat, który ktoś jej tylko udostępnił, nie jest czytany.
- Jej profil, notatki, zapamiętane o niej fakty, zadania, otwarte pozycje w Inbox i to,
  co zdecydowała o wcześniejszych propozycjach.
- Nazwy i opisy projektów, agentów i tabel, które widzi, rutyny, które widzi, razem z ich
  promptami, i nazwy podłączonych usług.
- Których narzędzi używała i przez ile dni była aktywna.

Jeden przegląd to kilka wywołań modelu: po jednym na każdą nową część czatu, najwyżej
osiem naraz, jedno na propozycje, jedno na sprawdzenie każdej propozycji i jedno na
pierwsze wiadomości. Używają modelu wybranego przez organizację (nie ma domyślnego:
`proactive_model_profile_id` jest wymagany), są zapisywane w historii runów jako **Praca
platformy** i liczą się do budżetu organizacji jak każdy inny run. Osoba może się z tego
wypisać przełącznikiem **Nocne propozycje dla mnie** w **Inbox → Ustawienia Inbox**.

Każde żądanie do modelu w takim runie - pierwsze i każda ponowna próba - jest
sprawdzane względem limitu wydatków na proaktywność danej osoby, miesięcznego
budżetu przypisanego agenta i budżetu organizacji. Run, który osiągnie któryś z
nich w trakcie, zatrzymuje się, kończy jako `budget_exceeded` i zachowuje to, co
wydał. Takie runy nie liczą się do żadnego działu.

Nocny przegląd staje się należny 20 godzin po własnej ostatniej próbie.
Obserwacje i konserwacja pamięci nie przesuwają tego terminu. Obserwacje nadal
wliczają się do limitu wydatków na proaktywność danej osoby.

Przegląd zachowuje podsumowanie każdego czatu, razem z cytatami, na których się ono
opiera, i odpowiedziami osoby na pytania agentów. Następny czyta tylko czaty, które się od
tego czasu zmieniły, a zakończone oczekiwanie na zatwierdzenie albo odpowiedź jest taką
zmianą. Przegląd przerwany w połowie idzie dalej od ostatniej przeczytanej części.

Nocne zadanie czyta tylko prompt, który przeszedł wejściowy
[guardrail](reference/capabilities.md#guardrails) agenta, do którego go wysłano,
bo model proaktywności nie ma własnych guardraili:

- Prompt odrzucony przez guardrail jest pomijany.
- Prompt, którego nie przyjął żaden run, jest pomijany: wysłany do
  zarchiwizowanego agenta, odrzucony przed otwarciem runu i prompt z czatu
  przekazany do workflow.
- Prompt, którego run jeszcze trwa, czeka. Czyta go pierwszy przegląd po
  zakończeniu runu.
- Prompt, którego run zatrzymał się przed pierwszym żądaniem do modelu, na
  przykład na budżecie, jest pomijany.
- Gdy retencja usunęła run, zadanie czyta prompt tylko wtedy, gdy pod nim jest
  odpowiedź modelu. Prompt sprzed wersji 1.36.0 jest czytany tak samo, więc
  odmowa wejściowego guardraila, która nie zostawiła odpowiedzi, pozostaje poza
  odczytem. Tura mówiona nie zapisuje modelu, więc jest pomijana, gdy nie ma już
  jej runu.
- To, co rutyna napisała we wspólnej historii, nie jest prośbą danej osoby, więc
  jest pomijane i tam, i w czacie, który powstał jako fork tej historii. To, co
  osoba sama dopisze w takim czacie, jest czytane. Trzy rodzaje czatów nadal
  uchodzą za własne czaty osoby
  ([#4537](https://github.com/vstorm-co/agenticos/issues/4537)): czat, który
  rutyna otworzyła dla jednego uruchomienia albo który otwarto kluczem API, po
  usunięciu jego runu; fork takiego czatu od razu; oraz fork wspólnej historii po
  jej usunięciu.

Zadanie czyta też rutyny, które dana osoba widzi: własne i cudze. Każdy prompt
sprawdza według przypiętej wersji agenta, wersji nazwanego środowiska lub
bieżącej wersji agenta, zgodnie z konfiguracją rutyny.

Gdy prompt nie przejdzie, zadanie dostaje rutynę bez niego. Nazwa i harmonogram
albo zdarzenie zostają, żeby zadanie nie proponowało tej samej rutyny drugi raz.
Prompt jest też pomijany, gdy brakuje celu, gdy spec jest nieczytelny albo gdy
ostatnie uruchomienie rutyny zostało odrzucone, a także gdy ostatni run uruchomionej
już rutyny usunęła retencja: nieznany wynik nie może wycofać odmowy.

Tak samo sprawdzane jest [zadanie](virtual-tables.md#durable-tasks), w którym wskazano
agenta: według tej wersji agenta, która ostatnio je dostała, a gdy nie ma po tym śladu,
według bieżącej. Gdy treść nie przejdzie, nocny przegląd dostaje stan i terminy bez
tytułu i opisu, a znalezisko o zadaniu w Inboxie bez tytułu. Tak samo jest, gdy agent
został usunięty albo nigdy nie był opublikowany. Znalezisko o usuniętym zadaniu
zachowuje tytuł tylko wtedy, gdy został ślad, że agent to zadanie przyjął.

To, co guardrail redaguje w wiadomości z czatu, w prompcie rutyny albo w takim
zadaniu, jest zredagowane także dla nocnego przeglądu, a więc i w cytatach, które
zapisuje on przy propozycji. Wiadomość sprzed wersji 1.74.0 nie ma zredagowanej
kopii: w czacie, który powstał jako fork, i wtedy, gdy retencja usunęła jej run,
przegląd czyta ją tak, jak jest zapisana.

Ponadto runy z własnej inicjatywy każdej osoby w miesiącu kalendarzowym ogranicza
**limit pracy z własnej inicjatywy** organizacji - domyślnie 1 $, ustawiany na tej
samej karcie (`proactive_limit_usd`). Wliczają się do niego nocny przegląd i własne
obserwacje tej osoby. Nie wliczają się
[automatyczne odpowiedzi agenta na kanale](channels.md#automatic-channel-participation):
ograniczają je budżet tego agenta i budżet organizacji.

Gdy od poprzedniego przeglądu nie zmieniło się nic z tego, co przegląd czyta, nie woła on
modelu. Liczy się też to, co zrobili inni: zmianą jest uruchomienie cudzej rutyny, którą
dana osoba widzi, i nowy rekord we wspólnej tabeli. Przegląd może więc coś kosztować także
w dniu, w którym ta osoba nic nie zrobiła.

**Obserwacje** wykonuje wybrany przez osobę opublikowany agent, tym samym
silnikiem co czat i rutyny, z własnymi instrukcjami i modelem. Włącza się je
osobno (`proactive_watches_enabled`); współdzielą limit wydatków proaktywności
na osobę, ale nie model sugestii. Utwórz obserwację w **Rutynach**, obok
harmonogramów agenta przyciskiem **Obserwuj i informuj**, przy prywatnym koncie
albo w prywatnej rozmowie. Wybierz agenta, własne konto, częstotliwość i opcjonalny
koniec. Obserwacja może śledzić publikacje, wskazywać nazwane środowisko albo
przypiętą niezmienną wersję. Minimalny odstęp nadal ustala organizacja
(`proactive_watch_min_minutes`).

Publikacja musi już zawierać osobiste powiązanie tej usługi katalogowej.
Obserwacja nie włącza brakującego powiązania ani nie podstawia innego agenta.
Własne serwery bez osobistego powiązania katalogowego nie są tu obsługiwane.
Utworzenie zatwierdza konkretne konto i adres serwera, część wspólną list
narzędzi konta i agenta oraz obecnie dołączone bazy wiedzy i pliki kontekstu.
Kolejna publikacja może zawęzić dostęp, ale nie dodaje kont, narzędzi ani źródeł.
**Zatwierdź ponownie obecne źródła** jawnie odświeża zgodę. Zmiana konta głównego
nie podmienia konta zatwierdzonego dla obserwacji.

Każdy przegląd jest zwykłym runem, przypisanym rzeczywistemu agentowi i wersji,
a historia runów nazywa go **Sprawdzenie obserwacji**. Sprawdzenie, które nic nie
znalazło, ma tam oznaczenie **Nic nowego** i należy do
[pracy platformy](#what-the-dashboards-aggregates-show): nie liczy się jako użycie, ale
kosztuje i wlicza się do tych samych budżetów i limitów.

Narzędzia źródła muszą mieć `readOnlyHint`, a odczyt, przed
którym pyta powiązanie MCP agenta, zostaje pominięty w przeglądzie. Obserwacja dopuszcza
zatwierdzone konto, wiedzę/kontekst, guardrails, planowanie i przypomnienia
systemowe; nie udostępnia sieci, sandboxa, wykonywalnych skills, zapisu pamięci
ani delegacji. Wymagane interaktywne zgody blokują konfigurację zamiast zostać
pominięte. Członkostwo, uprawnienie uruchomienia, zgoda na źródła, pauza i koniec
są sprawdzane ponownie przed narzędziami i zapisem wyników.

Nowe ustalenia zachowują identyfikator obserwacji i rzeczy w skrzynce osoby
oraz wracają do rozmowy źródłowej; utworzenie poza czatem używa rozmowy głównej.
Tylko żądane pilne ustalenie wysyła też natychmiastowe powiadomienie. Domyślny
tryb **Tylko gdy coś istotnego się zmieni** nie tworzy wiadomości ani
powiadomienia o zakończeniu przy braku zmian. Utrata dostępu do rozmowy
zostawia ustalenie w skrzynce i zapisuje `delivery_unavailable`.

Ostatnia próba jest oddzielna od ostatniego udanego odczytu. Odpowiedź modelu bez
udanego odczytu źródła lub z nierozwiązanym błędem odczytu to `not_completed`.
Niedostępne źródło i odebrany dostęp są jawne, a `budget_paused` oznacza wyczerpany
budżet. Te błędy nie przesuwają czasu udanego odczytu. Nieoczekiwany błąd nadal
kończy zadanie błędem.

`0261_watch_attempt_status.py` rozpoczyna historię prób bez zgadywania starszych
sukcesów. `0262_watch_agent_sources.py` zachowuje identyfikatory obserwacji,
ustalenia, częstotliwość i stan aktywności, ale nie zgaduje przypisania agenta.
Starsze obserwacje pokazują `needs_agent` i nie wołają modelu, dopóki właściciel
nie wybierze opublikowanego agenta i nie zatwierdzi źródeł. Usunięcie obserwacji
nie usuwa pochodzenia ani zgody zapisanych w trwającym lub oczekującym runie.

Utworzenie lub zmiana wymaga własnej zalogowanej sesji albo zaufanej prywatnej
rozmowy z człowiekiem. Zwykły klucz API, kontekst publikującego, rutyna w tle
ani impersonacja nie mogą nadać stałego dostępu. Narzędzia platformowego MCP
`list_watches`, `create_watch`, `update_watch` i `delete_watch` używają tej samej
usługi i identyfikatorów. Kompletne prośby w prywatnym czacie od razu tworzą lub
zmieniają obserwację; publikacja, zaproszenia, usuwanie i uruchomienie teraz
zachowują zwykłe zasady zatwierdzania.

Obserwacja może wybrać **Po każdym sprawdzeniu, także bez zmian**
(`report_mode: every_check`). Każdy udany odczyt dostarcza wtedy umówiony raport
do rozmowy źródłowej, także bez nowych ustaleń, i korzysta ze wspólnego systemu
powiadomień. Błąd lub niedostępność odczytu nigdy nie stają się raportem o braku
zmian. Termin aktywacji pozostaje w zadaniu; znacznik raportu jest zatwierdzany
z wynikami, więc ponowienie ukończonej aktywacji nie powtarza raportu ani płatnego
odczytu. Nie ma drugiego wywołania klasyfikującego.

Harmonogramy i obserwacje dziedziczą Twoje preferencje powiadomień. Pole
**Powiadomienia dla tej rutyny** pozwala wybrać dowolne połączenie e-maila, push,
Slacka, Telegrama, Mattermosta, Microsoft Teams i SMS albo samą aplikację.
`notification_channels: null` dziedziczy; pusta lista wyłącza wysyłki zewnętrzne.
Rutyna nie włącza kanału wyłączonego w Twoich preferencjach. Oczekujące wysyłki
sprawdzają aktualną politykę; pauza lub usunięcie rutyny je zatrzymuje. Obowiązkowe
alerty bezpieczeństwa i konfiguracji pozostają obowiązkowe. Wiadomości przyjętej
przez dostawcę nie można wycofać.

W **Ustawienia → Powiadomienia** jawnie wybierasz jeden połączony prywatny czat
na platformę w bieżącej organizacji. Samo połączenie konta nie włącza powiadomień.
Czaty grupowe, cudze konta i boty innych organizacji są wykluczone. E-mail i push
zachowują obecną konfigurację. Selektor czatu przy preferencjach zdarzeń zmienia
platformę, której przełączniki edytujesz, oraz platformę, którą jej nagłówek kolumny
włącza lub wyłącza dla wszystkich zdarzeń.

Miejsce jest związane z konkretnym połączeniem konta i autoryzacją bota.
Odłączenie, ponowne połączenie, zmiana tokenu/serwera bota lub miejsca wymaga
ponownego wyboru. Stare wysyłki nie są przekierowywane. Przed wysyłką sprawdzane
są członkostwo, aktywność konta, polityka bota, ważność połączenia SMS, preferencje,
dostęp do zasobu i wspólny stan sprawy. Osoba bez prawa decyzji o zatwierdzeniu
otrzymuje tylko informację o oczekiwaniu, bez odnośnika do decyzji.

Platformy czatu nie mają wspólnego kontraktu idempotentnej wysyłki.
Niepotwierdzona wysyłka ma jedną trwałą próbę: timeout, błąd dostawcy lub utrata
workera pozostawia widoczny błąd. HTTP 429 Slacka, jawnie odrzucające żądanie,
pozwala ponowić po `Retry-After`, do pięciu prób łącznie. Każde wysłanie najpierw
usuwa zgodę na retry, więc awaria tej próby nie powoduje powtórzenia. Odroczenie
unieważnia stary token przekazania. Inne błędy czatu są końcowe. E-mail i push
zachowują swoje reguły ponawiania.

Powiadomienia Slack używają ograniczonych bloków zwykłego tekstu i przycisku
**Open in AgenticOS** do tej samej autoryzowanej sprawy w konsoli. Nazwy i treść
nie tworzą wzmianek ani automatycznych podglądów. Osoba bez prawa decyzji otrzymuje
tylko informację o oczekiwaniu, bez odnośnika do decyzji. Dostarczenie oznacza
przyjęcie przez platformę; potwierdzenie pozostaje jawną decyzją we wspólnej sprawie.
Migracja `0273_notification_safe_retries.py` nie nadaje istniejącym wierszom prawa
ponowienia. Cofnięcie przywraca jedną próbę dostarczenia na czat.

Migracja `0271_notification_routes.py` dodaje jawne miejsca i identyfikatory
autoryzacji. Opróżnij workery i zaktualizuj API/workery razem przed wyborem nowych
kanałów. Aktualizacja nie włącza żadnego istniejącego konta. Downgrade usuwa miejsca,
historię dostarczeń i preferencje czatów oraz zawęża wybory rutyn do e-maila/push;
nie cofa zewnętrznych wysyłek. Migracja `0263_routine_notification_policy.py`
wprowadziła pierwotne ustawienia rutyn.

### Wstrzymanie przez budżet { #routine-budget-pauses }

Gdy rutyna wykorzysta własny limit miesięczny, właściciel dostaje jedno
powiadomienie budżetowe na okres i ustawiony limit. Obserwacja wskazuje wspólny
budżet pracy proaktywnej tej osoby i kieruje do administratora, który może go
zmienić. Sprawdzenie zatrzymuje się przed utworzeniem przebiegu i wywołaniem
modelu; komunikat podaje wydatki miesięczne. Nadal obowiązują preferencje
powiadomień budżetowych i kanały wybrane dla rutyny.

Komunikat otwiera jedną sprawę dla tego zadania i miesiąca. Kolejne sprawdzenia
używają tej samej sprawy. Potwierdzenie lub wyciszenie anuluje oczekujące
wysyłki. Gdy następna aktywacja znów ma budżet albo zadanie zostaje usunięte,
otwarte sprawy budżetowe zamykają się i anulują oczekujące wysyłki. Zmiana limitu
pozwala wysłać nowy komunikat po jego wykorzystaniu; sprawa wyciszona pozostaje
wyciszona przez dany miesiąc.

### Dostęp rutyny { #routine-access }

Rutyna ma jeden **przegląd dostępu**: źródła, do których może sięgać, jako pułap,
oraz ustawienie dla każdego narzędzia agenta. Twórca otwiera go jako **Dostęp rutyny**
(**Routine access**) z ikony tarczy w wierszu rutyny, z blokady lub podczas
konfiguracji. Najpierw otwiera się zakładka **Narzędzia**. Zakładka **Źródła** pokazuje
zatwierdzone źródła według rodzaju - capabilities, skille, bazy wiedzy, tabele, konta -
i oznacza niedostępne źródło w jego wierszu z linkiem do naprawy. Jeden baner podaje
najważniejszy powód, dla którego przegląd jest potrzebny, a blokada otwiera zakładkę,
której dotyczy.

Każde narzędzie ma ustawienie **Działaj swobodnie**, **Najpierw pytaj** lub **Wyłączone**.
Wiersze są grupowane według capability, konta i platformy oraz oznaczone jako odczyt
lub zmiana. **Ustaw wszystkie** oferuje **Jak agent**, **Pytaj o wszystko** i **Działaj
swobodnie, gdzie można**. Dla jednego wywołania:

1. **Wyłączone** ukrywa narzędzie przed modelem i odrzuca wywołanie, jeśli mimo to
   nastąpi.
2. Zatwierdzenie wymagane przez agenta, powiązanie MCP lub platformę zawsze pyta. Takie
   narzędzia oznacza kłódka: rutyna nigdy nie znosi zatwierdzenia wymaganego przez
   agenta, połączenie lub platformę, a **Działaj swobodnie** jest przyjmowane tylko tam, gdzie
   agent pozwala narzędziu działać bez pytania.
3. **Najpierw pytaj** parkuje wywołanie do zatwierdzenia.
4. **Działaj swobodnie** przy odczycie po prostu go wykonuje. Przy narzędziu, które coś
   zmienia, wykonuje je bez pytania, a wpis zatwierdzenia wskazuje twórcę jako osobę,
   która wyraziła zgodę (`decided_via = "standing"`). Wymaga to, by twórca w chwili
   wywołania miał `approvals:decide`, a organizacja ustawienie
   `chat_may_waive_approvals`; jeśli brakuje któregoś z nich, wywołanie pyta.
5. Narzędzie bez własnego ustawienia działa według domyślnych zasad trybu: odczyt
   działa, a narzędzie, które coś zmienia, pyta.

Ustawienie jest zapisywane tylko tam, gdzie różni się od tych zasad. **Najpierw
pytaj** przy narzędziu z kłódką też nie jest zapisywane: to jedyny wybór poza
**Wyłączone**, więc gdy agent przestaje pytać, rutyna idzie za nim. Każdy wiersz mówi też,
co wywołanie robi teraz, łącznie z zatwierdzeniami samego agenta.

**Agenci-delegaci** to jeszcze jeden wiersz, dla delegatów jako całości: ich
narzędzia, które coś zmieniają, pytają, chyba że ustawiono **Działaj swobodnie**, co wymaga
tego samego uprawnienia i ustawienia organizacji. Delegatów nie konfiguruje się
narzędzie po narzędziu. Zapisy do Virtual Tables w AgenticOS działają w granicach
aktualnych uprawnień do tabel i operacji; jawna polityka zatwierdzania agenta nadal
ich dotyczy. Code mode pozostaje wyłączony dla rutyn.

Ustawienie narzędzia MCP wskazuje konkretne połączenie i własną nazwę narzędzia na
serwerze, więc zgoda na wysyłanie poczty nie obejmuje kasowania ani zapisów na innym
koncie. Konta osobiste są dostępne tylko dla rutyny działającej jako jej twórca.
Narzędzie platformy jest wskazane samą nazwą: rutyna sięga do platformy wyłącznie jako
jej twórca. Lista narzędzi pochodzi z zapisanego katalogu każdego połączenia; konto,
którego lista jest nieznana, jest wymienione z nazwy i wymaga sprawdzenia połączenia,
zanim jego narzędzia zostaną pokazane.

Utworzenie rutyny od razu przegląda jej dostęp. Tryb to `reviewed`; każde narzędzie,
któremu twórca może pozwolić działać bez pytania, ma **Działaj swobodnie** - każdy odczyt i
każde narzędzie zmieniające coś, gdy twórca ma powyższe uprawnienia w sesji konsoli - a
wszystko inne ma **Najpierw pytaj**, łącznie z delegatami. Z tego zapisywane jest tylko
**Działaj swobodnie** przy narzędziu, które coś zmienia; reszta to domyślne zasady trybu.

`approvals:decide` mają
role Owner, Admin i Operator, więc Builder może tworzyć rutyny, których narzędzia
zmieniające coś pytają; tak samo jest z rutyną utworzoną przez klucz lub przez agenta.
**Sprawdź dostęp przed włączeniem** zamiast tego zapisuje rutynę jako wstrzymaną i
otwiera przegląd. Formularz rutyny nie ma osobnego ustawienia zatwierdzania narzędzi.

Przegląd czyta i zapisuje tylko twórca rutyny osobiście: w sesji konsoli albo kluczem,
który sam wydał z zakresem `personal:consent`. To wystarcza do **Najpierw pytaj**,
**Wyłączone** i **Działaj swobodnie** przy odczycie. **Działaj swobodnie** przy narzędziu
zmieniającym coś, **Działaj swobodnie** dla delegatów i **Ufaj agentowi** wymagają
dodatkowo sesji konsoli. Agent, sesja podszywania się i administrator działający za
innego właściciela są odrzucani.

Zapis wskazuje przegląd, który osoba widziała: jeśli od tego czasu zmieniły się źródła,
narzędzia lub rutyna, zapis jest odrzucany, a dialog wczytuje aktualny przegląd.
Narzędzie pominięte w zapisie działa według domyślnych zasad trybu, więc zapis tego, co
pokazuje dialog, niczego nie zmienia. Zapisane ustawienie narzędzia, którego w tej chwili
nie ma w ofercie, na przykład na koncie o nieznanej liście, zostaje bez zmian. Zapis nie włącza wstrzymanej rutyny i trafia do
audytu jako `routine.access_reviewed` z trybem i liczbą narzędzi przy każdym wyborze.

**Najpierw pytaj** wybrane dla narzędzia, które agent uruchamia bez pytania, jest
zapisywane, więc obowiązuje nawet wtedy, gdy narzędzie zostanie później zgłoszone jako
odczyt. **Wyłączone** i **Najpierw pytaj** dla narzędzia połączenia MCP lub narzędzia
platformy obowiązują także wtedy, gdy wywołuje je delegat. Rutyna przeniesiona do innego
źródła zdarzeń albo taka, której twórca opuścił organizację, ponownie czeka na przegląd
twórcy i zachowuje na niego swoje **Wyłączone** i **Najpierw pytaj**, ale nie **Działaj
swobodnie**.

Każdy dopuszczony run zachowuje przegląd, z którym wystartował; zaparkowany run nie
może pożyczyć późniejszego przeglądu. Przed każdym narzędziem ponownie sprawdzane są
członkostwo, uprawnienia, polityka organizacji i przegląd. Każde wywołanie wykonane bez
pytania na podstawie zgody twórcy nadal zapisuje zatwierdzony wpis z argumentami.

**Ufaj agentowi** (**Trust the agent**) znajduje się w strefie zagrożenia dialogu.
Ufająca rutyna (`trust_agent`) korzysta z bieżących źródeł i narzędzi agenta bez nowego
przeglądu; **Najpierw pytaj** i **Wyłączone** nadal obowiązują, a pozostałe narzędzia
działają według ustawień samego agenta, także u delegatów. Jej dialog zamiast **Działaj
swobodnie** oferuje **Jak agent**, które nie wymaga stałej zgody, i nie ma wiersza
delegatów. Wiersz rutyny pokazuje
oznaczenie **Ufa agentowi**. Opcja jest dostępna tylko dla harmonogramu, nie dla
rutyny zdarzeniowej, której wejście pochodzi z zewnątrz, dla twórcy z
`approvals:decide`, w organizacji, która włączyła **Rutyny mogą ufać swojemu agentowi**
(`routines_may_trust_agent`). Ten przełącznik jest obok zgody na pomijanie zatwierdzeń
w **Budżet i zatwierdzenia**, w nowej organizacji domyślnie włączony i zmieniany przez osobę mającą
zarówno `org:settings`, jak i `approvals:decide`, z wpisem audytu `organization.routine_trust_changed`.

Ufająca rutyna nadal przegląda osobiste zasoby twórcy: jego osobiste konta MCP, konta
terminala i serwer platformy działający w jego imieniu. Osobiste konto lub narzędzie
poza pułapem jest pomijane w runie do czasu przeglądu; nowe konto terminala lub nowo
dodane powiązanie platformy blokuje rutynę. Gdy źródła organizacji wychodzą poza pułap,
kolejny run zapisuje `routine.access_expanded`, powiadamia twórcę i przesuwa pułap.
Jeśli uprawnienie, ustawienie organizacji lub harmonogram przestaną obowiązywać, rutyna
jest blokowana (`trust_not_allowed`) do ponownego przeglądu.

Połączenie MCP organizacji podłączone ponownie jako inne konto liczy się jako wzrost:
rutyna podąża za kontem organizacji, a wpis i powiadomienie podają nazwę połączenia.
Wznowiona rutyna jest dopuszczana jako jej twórca, nie jako osoba, która ją wznawia.

### Odpowiedzi wznowionych rutyn { #resumed-routine-answers }

Rutyna zakończona po zatwierdzeniu lub odpowiedzi na pytanie kolejkuje odpowiedź
do konsoli w tej samej transakcji co stan końcowy. Zapis zawiera gotowy tekst i
identyfikatory, więc restart nie wymaga kolejnego wywołania modelu. Stan dostarczenia,
wiadomość w czacie i powiadomienie o zakończeniu zapisują się razem; równoległe
próby i ponowienia nie dopisują drugiej odpowiedzi. Zdarzenie dostępne po kontroli
uprawnień odświeża otwarty czat źródłowy po zatwierdzeniu transakcji; starsi
odbiorcy zachowują dotychczasowy zestaw zdarzeń.

Worker sprawdza bieżący stan rutyny, termin, twórcę i odbiorcę. Zapis w czacie
ponownie sprawdza aktywne członkostwo, prawo uruchamiania agenta i bieżące prawo
zapisu w prywatnej rozmowie twórcy. Zarchiwizowane rozmowy są zamknięte na nowe
wiadomości. Niedostępny cel pozostawia wynik w Aktywności i zapisuje niedostarczenie.
Błąd bazy pozostawia zapis oczekujący na maksymalnie trzy próby zadania;
Administracja → System → Zadania w tle pokazuje wyczerpaną próbę dostarczenia. Powiadomienie
linkuje do czatu po poprawnym dostarczeniu. Kontynuacja w zewnętrznych kanałach
pozostaje osobnym punktem odbioru.

`0268_routine_answer_delivery.py` nie odtwarza historycznych wyników. Zaktualizuj
API i workery razem. Przed downgrade opróżnij lub anuluj oczekujące zadania
`deliver-routine-answer`, ponieważ usuwa ich zapisane przekazania; nie wycofuje
już dostarczonych wiadomości.

### Sprawy dotyczące awarii { #routine-failure-incidents }

Nieudany przebieg rutyny, niedostępne źródło obserwacji lub brak rozmowy docelowej
otwierają jedną sprawę właściciela. Kolejne błędy aktualizują jej ostatnią
przyczynę i przebieg bez następnego alertu. Potwierdzenie pozostawia sprawę do
załatwienia i wycisza alerty; wyciszenie przyczyny obowiązuje również po
odzyskaniu sprawności. Nowa awaria po potwierdzonej poprawie ponownie otwiera tę
samą sprawę i wysyła jedno nowe powiadomienie.

Wspólny runner obsługuje pierwsze i wznowione przebiegi oraz awarie wykryte po
śmierci procesu. Spośród wyników terminalnych stan rutyny zmienia tylko ostatnio
rozpoczęty przebieg główny; delegowane podzadania i spóźnione zakończenia starszych
przebiegów go nie nadpisują. Obserwacja odzyskuje sprawność po
zweryfikowanym odczycie źródła; samo zakończenie modelu nie wystarcza. Spóźnione
sprawdzenia zachowują niezależnie najnowszą próbę i ostatni poprawny odczyt.
Wykrycie wygaśnięcia lub usunięcie zamyka otwarte blokady i anuluje oczekujące wysyłki.
Rutyny wstrzymane, wygasłe i usunięte nie zapisują gotowej odpowiedzi w wybranym
czacie.

Zegary obserwacji i poprawnego wykonania chronią decyzję osoby przed retry
callbacka i starszym wynikiem. Błąd zapisu powiadomienia pozwala ponowić nowy
incydent. Limity agenta i przebiegu łączą alert właściciela z jego sprawą zamiast tworzyć
drugi e-mail o błędzie. Alerty budżetowe organizacji i działu pozostają osobnymi
powiadomieniami finansowymi, również gdy właściciel jest administratorem. Jego
sprawa rutyny pozostaje w aplikacji, gdy powiadomienie finansowe już go informuje.
Nadal obowiązują preferencje budżetowe.

`0266_routine_activation_clock.py` dodaje zegary bez zgadywania dawnych prób.
Identyfikatory istniejących spraw awarii obserwacji pozostają zachowane. Wdrażaj
API i workery razem: worker dostarczający musi rozumieć nowe metadane alertów
budżetowych. Downgrade usuwa zegary, pozostawiając sprawy, powiadomienia i decyzje.

### Agenci systemowi { #system-agents }

Część pracy należy do samej platformy i mimo to potrzebuje modelu. **Rola
systemowa** daje jej właściciela, którego operator widzi: jedna konfiguracja na
organizację i rolę, nigdy wiersz agenta, nigdy jedna na zadanie i nigdy
przypisana agentowi startowemu ani żadnemu agentowi, którego instrukcje się nie
wykonały (#2575). **Organizacje → AI i usługi**
(`budgets:manage`) wylicza każdą rolę z modelem, na którym działa, wydatkami w tym
miesiącu i ostatnimi wykonaniami.

| Rola | Co robi | Konfiguracja |
| --- | --- | --- |
| `daily_briefing` | Nocny przegląd rozmów i pamięci każdej osoby, który przygotowuje jej sugestie | Na karcie **Codzienny briefing i sugestie**: model i limit |
| `memory_maintenance` | Czyta zakończoną dopuszczoną turę raz i zapisuje trwałe fakty, preferencje i decyzje jako [claimy](reference/capabilities.md#memory-claims) | Tutaj: przełącznik, model i własny budżet miesięczny |

Nocny przegląd czyta pamięć profilu osoby, jej pamięć z agentem startowym i starsze notatki. Żeby zaproponować rutynę, wystarczy jedna wyraźna prośba o automatyzację albo ta sama prośba w dwóch różnych tygodniach. Każda propozycja cytuje swoje źródło i jest porównywana z wcześniejszymi propozycjami oraz istniejącymi rutynami. Memory maintenance porównuje aktualne wpisy w zakresie rozmowy i wymaga cytatu z wypowiedzi użytkownika przed zapisem. Wiadomość danej osoby czyta tak, jak zostawił ją wejściowy [guardrail](reference/capabilities.md#guardrails) agenta, do którego ją wysłano, a pomija tę, którą guardrail odrzucił.

Utrzymanie pamięci nie wymaga startowego agenta AgenticOS. Przebieg zachowuje agenta źródłowego jako referencję zapisu i jest rozliczany jako `memory_maintenance`; wykonują się wyłącznie platformowe instrukcje ekstrakcji na modelu wybranym dla roli. Usunięcie lub wycofanie publikacji agenta startowego nie wyłącza ekstrakcji innych opublikowanych agentów.

Rolę się wyłącza, nie usuwa. **Utrzymanie pamięci** wymaga wybranego modelu i
respektuje własny budżet miesięczny oraz limit organizacji. Czyta zakończone tury,
jeżeli runner dopuścił rzeczywistą osobę z prawem zapisu pamięci: prywatny czat,
wiadomości z powiązanego kanału oraz jej własne zadania harmonogramu lub workflow.
Wykluczone są embedy, klucze API, podszywanie się, zdarzenia od osób z zewnątrz i delegacje.

Zadanie zachowuje pierwotnych odbiorców. Prywatna tura zapisuje claimy w profilu osoby
lub relacji z agentem; tura grupowa wyłącznie w pokoju źródłowym, nawet jeśli model
uzna fakt za ogólny. Po odpowiedzi modelu bieżące członkostwo i polecenia usunięcia są
sprawdzane ponownie pod blokadą zapisu. Starsze zadania bez informacji o odbiorcach
pozostają ograniczone do prywatnego czatu webowego. Utrzymanie nie udostępnia ani nie
poprawia claimów. Deterministyczna konsolidacja nie potrzebuje modelu ani roli.

### Co pokazuje historia runów { #what-run-history-shows }

**`GET /runs` wypisuje wyłącznie runy najwyższego poziomu, a jego `total` liczy
właśnie je.** Ta sama wartość domyślna co przy miesięcznej sumie organizacji i z
tego samego powodu: przeplecionych, tych dwóch rodzajów wierszy nie da się czytać
w jednej kolumnie kosztu. Fan-out trzech delegacji to jeden run kosztujący $1,00
na stronie i $1,00 na rachunku; wypisane razem były to cztery wiersze pokazujące
$1,00 + $0,40 + $0,40 + $0,40 obok liczby $1,00 od początku miesiąca, i obie
połowy miały rację, tylko o czym innym.

Lista przyjmuje tę samą dwustronną arytmetykę co sumy powyżej i z tego samego
powodu — więc powierzchnia zawężona do jednego agenta pokazuje, co zrobił _ten
agent_, wraz z pracą delegatów:

| Pytanie | Odpowiedź |
| --- | --- |
| `GET /runs` | Runy, które ktoś uruchomił. `parent_run_id IS NULL` |
| `GET /runs?agent_id=<id>&include_delegations=true` | Własna historia jednego agenta razem z runami delegowanymi, bo wiersze delegata to jedyny zapis tego, co on sam zrobił. O to pyta `?agent=` na stronie **Aktywność** (Activity), z `include_background=false`, dopóki praca platformy nie jest pokazana |
| `GET /runs?parent_run_id=<id>` | Co ten run zdelegował — zapytanie, dla którego istnieje `agent_runs_parent_run_id_idx`. Ma pierwszeństwo przed `include_delegations` |
| `GET /runs?include_background=false` | Ta sama lista bez [pracy platformy](#what-the-dashboards-aggregates-show). Run, który czeka na decyzję człowieka, jest na niej zawsze. `background_left_out` podaje liczbę pominiętych runów, ich koszt i to, ilu z nich nie dało się w pełni wycenić. Bez tego parametru lista je zawiera, a pole ma wartość null |
| `GET /runs/<id>` | Jeden run, zdelegowany albo nie. Tu ląduje link z transkryptu |
| `GET /runs/<id>/transcript` | Tury tego runa, po kolei — to, co widok szczegółów runa rysuje jako kroki. Autoryzowane, nie posiadane (niżej) |

**Czytanie runa jest autoryzowane, nie własnościowe.**

Współpracownik mający `runs:view` czyta run uruchomiony przez kogoś innego.
Władza nad runem należy do organizacji, bo run jest tym, czym organizacja jest
obciążana i z czego jest rozliczana — a nie prywatną własnością tego, kto
nacisnął start.

Dlatego decyzja mieszka w serwisie, a nie w bramce na route: najpierw rozstrzyga
run względem organizacji wołającego, a potem sprawdza `runs:view`.

Cztery konsekwencje:

- Run w **innym tenancie czyta się jako nieobecny** — to samo 404, którym
  odpowiada id, które nigdy nie istniało, co do treści ciała włącznie — więc
  odpowiedzi nie da się użyć do odkrycia, że run istnieje.
- Run, który działał **bez rozmowy** (wywołanie API, które nie przekazało
  `conversation_id`), nie ma transkryptu do przeczytania i mówi o tym nullowym
  `conversation_id`, a nie pustą listą, którą czytałoby się jako „nic nie
  zrobił”.
- Nic z tego nie poszerza `GET /conversations/{id}/messages`, które pozostaje
  **zawężone do właściciela**. To, że transkrypt runa jest czytelny dla
  współpracownika, nie może uczynić czytelnym również prywatnego wątku, w którym
  ten run siedzi.
- Tylko obecni członkowie pokoju mogą czytać wiadomości i pobierać pliki z runu w pokoju. Poza pokojem `runs:view` pokazuje dane operacyjne, takie jak czas i zużycie. Oba zakresy transkryptu zwracają pustą listę, a pobranie pliku zwraca 404.

**Każda tura, którą podaje transkrypt, niesie oceny, jakie ludzie na niej
zostawili** — własny kciuk czytającego wołającego, polubienia i niepolubienia
organizacji oraz komentarz z najnowszej oceny negatywnej.

Zwykły wiersz wiadomości nie trzyma żadnej z tych rzeczy, więc są one czytane z
`message_ratings` jedną paczką i doczepiane do tur. Tura, której nikt nie ocenił,
niesie je puste i czyta się dokładnie tak jak zwykła wiadomość.

To właśnie pozwala widokowi szczegółów runa pokazać odpowiedzi ocenione
negatywnie i słowa zostawione przy nich — rozmowy stojące za liczbą jakości na
dashboardzie (#209) — czytane tam, gdzie czytany jest run, a nie wyłącznie w
eksporcie ocen dla administratora aplikacji.

Pokazywany komentarz pochodzi z oceny **negatywnej**, nigdy z pozytywnej, i jest
najnowszy, gdy tura ściągnęła więcej niż jeden sprzeciw.

**Każde pytanie ma podpis osoby, która je zadała**, z tych samych danych co
kolumna **Osoba** na liście runów: członka organizacji, konto z kanału z dopiskiem, że
nikt go nie zweryfikował, albo anonimowego uczestnika. „You” stoi tylko nad własnymi
pytaniami czytającego. Odczyt z `for_model=true` pomija te nazwy, bo na koncie w
kanale każdy może wpisać dowolną nazwę. Kto nie ma `members:view`, nie widzi nazw
innych członków: nad takim pytaniem stoi „Prompt”, a przy reakcji widać, ile osób
ją zostawiło, a z nazwy tylko czytającego.

### Co pokazują agregaty na dashboardzie { #what-the-dashboards-aggregates-show }

`GET /stats/usage` przyjmuje te same dwie strony i tę samą wartość domyślną.
Złożona odpowiedź jest pytaniem organizacji, więc prawie każdy blok w niej liczy
wyłącznie wiersze najwyższego poziomu: koszt okresu (podwójny rachunek powyżej), ale
też sumę runów, szereg dzienny, rozbicie wyników, powierzchnie, percentyle opóźnień,
liczbę aktywnych osób i tabelę per osoba. Poza kosztem zdelegowany wiersz _kopiuje_ `user_id` i `surface` swojego
rodzica, więc policzenie go dodatkowo wymyśliłoby drugą osobę i drugie wejście na
kanał, z którego ktoś skorzystał raz.

Rozbicie na providerów, `cost.by_provider`, bierze własny koszt każdego wiersza, tak jak
`GET /spend`. Zdelegowany run jest wtedy przy providerze, którego sam użył, a ewaluacje i
praca platformy też są w nim policzone.

**Run się liczy, gdy pracował agent, niezależnie od tego, kto go uruchomił.** To czat,
wywołanie API albo wiadomość na kanale, ale też rutyna, obserwacja, kolumna tabeli,
krok workflow i automatyczna odpowiedź agenta na kanale. Dwa rodzaje runów nie
wchodzą do liczby runów, opóźnień ani osób:

- **Ewaluacje** mierzą agenta, a uruchomienie kroku workflow na jego przypadkach mierzy
  ten krok.
- **Praca platformy** obejmuje to, co platforma robi dla ludzi bez pytania: przygotowuje
  nocne sugestie, porządkuje ich pamięć, podpowiada kolejne pytania i decyduje, czy kanał
  oczekuje odpowiedzi. Należy do niej też sprawdzenie [obserwacji](#proactive-work), które
  nic nie znalazło.

Sprawdzenie nic nie znalazło, gdy odczytało swoje źródło, odpowiedziało w całości i nie
zapisało nowego znaleziska. Sprawdzenie, które się nie udało, odpowiedziało tylko w
części, nie mogło dostarczyć raportu albo zostawiło krok człowiekowi, pozostaje pracą
agenta. Tak samo każde sprawdzenie obserwacji, która raportuje za każdym razem.
Sprawdzenia sprzed tego rozróżnienia nie mają oznaczenia. Liczą się jako praca agenta,
poza tymi, które działały na wersjach od 1.15 do 1.49: te liczą się jako praca platformy.

Jedno i drugie nadal kosztuje, więc `cost` nazywa każdą część: `model_usd` to praca
agentów, dalej `eval_usd`, `authoring_usd`, `background_usd` za pracę platformy i
`ingestion_usd`. Razem dają `period_usd`. `previous_period_usd` to ta sama suma dla
poprzedniego okna.

**Agenta też ocenia się po jego własnej pracy.** Praca platformy nie zmienia ani jego
statusu w pasku bocznym czatu, ani tego, kiedy był ostatnio aktywny. Sprawdzenie
obserwacji jest tam jednak widoczne, dopóki trwa, bo dopiero po jego zakończeniu wiadomo,
czy coś znalazło. Błąd w pracy platformy nie oznacza agenta jako wymagającego uwagi, a
[Popraw](authoring.md#what-it-reads) go nie czyta. Pomijają ją też szacunki liczone z
ostatnich runów agenta. Jedyny wyjątek to run, który czeka na decyzję człowieka: widać go
zawsze, niezależnie od tego, co go uruchomiło.

**Osoba jest aktywna, gdy sama użyła agenta**: w czacie, wiadomością na kanale,
wywołaniem API albo uruchamiając workflow. Rutyna, obserwacja, kolumna tabeli i
workflow uruchomiony przez wyzwalacz działają w imieniu właściciela pod jego
nieobecność. Zwiększają jego `cost_usd`, ale nie `active_users`, jego `runs` ani
`last_run_at`. Workflow wywołany przez inny workflow nie liczy się jako uruchomiony
przez człowieka. Tak samo run, który jeden agent zlecił drugiemu, i starszy run workflow,
którego historia była już usunięta, gdy to rozróżnienie powstało. `GET /runs?source=person`
zwraca dokładnie te runy, które się liczą, więc karta o jednej osobie otwiera runy, które
policzyła.

`?group_by=user` podaje też `automatic_runs` każdej osoby: to, co działo się w jej imieniu
bez niej. Razem z `runs` daje to, co `GET /runs?source=conversation&user_id=` zwraca dla
tego samego okna. `background_usd` dolicza się tutaj do `cost_usd`. Kto sam nie użył
agenta, ale agent pracował w jego imieniu albo coś kosztowało, jest na końcu, z `runs: 0`
i bez `last_run_at`. `people_without_use` mówi, ile osób w całym oknie kosztowało, choć
nie użyło agenta, i ile kosztowały, niezależnie od liczby zamówionych wierszy.

`?user_id=` zawęża złożoną odpowiedź tak samo: liczby pokazują to, co ta osoba zrobiła
sama, a koszty wszystko, co agenci zrobili w jej imieniu. Dzień może więc mieć koszt i
zero runów.

Dwa agregaty biorą drugą stronę i oba są pytaniami o jednego agenta:

| Pytanie | Wiersze dzieci |
| --- | --- |
| `by_agent` — karta adopcji | **włączone**, poza kartą o jednej osobie, bo to nie ona je uruchomiła. Bez nich agent, który działa czterysta razy dziennie jako czyjś delegat, nie ma żadnego wiersza, a karta wymienia opublikowanego agenta bez wiersza wśród bezczynnych. Jej słupki mogą więc przekraczać sumę runów obok nich; nic ich nie sumuje |
| `?group_by=version` — karta porównania wersji | **włączone.** Specjalista, który wykonuje się wyłącznie jako delegat, inaczej nie miałby czego porównywać między swoimi wersjami. `include_delegations=false` je pomija, na potrzeby kart nad listą, która też je pomija |

Agenta z `agents_on_duty` karta nigdy nie wymienia wśród bezczynnych: działa na nim czyjaś
włączona obserwacja albo jest to **AgenticOS**, pod którym platforma zapisuje własną pracę.

Niezmiennik, który przeżywa w obu wariantach: części karty wyników dalej
sumują się do `total_runs`, a jej część `awaiting_approval` dalej liczy te
same zaparkowane runy co karta zatwierdzeń, bo te trzy rzeczy pochodzą z tej
samej strony przełącznika.

Jedynym zapytaniem bez żadnego filtra delegacji jest liczba runów wołającego
zaparkowanych na decyzji. Zaparkowane dziecko to zablokowany rodzic, a ta karta
odpowiada na pytanie „dlaczego mój agent nie kończy”; dziś nic to nie zmienia, bo
delegacja jest zapisywana do bazy już jako zakończona i dlatego nigdy nie
parkuje.

Ostatnie dwa to `?run=<id>` na stronie Aktywność: jeden run, delegacje pod nim,
każda z plakietką id zadania, które niosły jej ramki `subagent_*`, oraz link w
górę do runa, na który delegacja została zaksięgowana. Panel delegacji w czacie
linkuje tam z `run_id`, które niesie jego ramka terminalna — i właśnie dlatego ta
ramka je niesie. Zagnieżdżanie zdelegowanych wierszy wewnątrz tabeli najwyższego
poziomu celowo _nie_ jest tutaj robione; prymityw tabeli współdzielony przez cały
produkt jest [proponowany osobno](https://github.com/vstorm-co/agenticos/issues/139),
i zagnieżdżanie należy do niego, a nie do jednej szytej na miarę tabeli runów.

### Co pokazuje ekran kosztów { #what-the-cost-screen-shows }

Kwota w zakładce **Wydatki** (Spend) pochodzi z pola `window_cost_usd` dla wybranego okresu. Obejmuje uruchomienia agentów, indeksowanie, bezpośrednie koszty workflow oraz koszty zachowane po usunięciu uruchomień. Średnia i zestawienia szczegółowe dotyczą tylko uruchomień agentów, a średnia pomija też [pracę platformy](#what-the-dashboards-aggregates-show). Suma już uwzględnia podsumowania rozliczone w tych uruchomieniach.

Pole `window_retained_usd` podaje koszt usuniętych uruchomień. Po usunięciu pozostają tylko sumy miesięczne. Dla niepełnych miesięcy widok Aktywność oznacza wynik symbolem ≈ i pokazuje, jaka część pochodzi z sum miesięcznych. Faktyczny koszt może być niższy.

`GET /spend` przyjmuje swoje okno na dwa sposoby, bo strona pyta o oba rodzaje:
`days` dla presetów _ostatnich N dni_ oraz `from`/`to` dla _tego miesiąca_,
_poprzedniego miesiąca_ i zakresu z kalendarza. Gdy przychodzą oba, wygrywa
`from` — jawny zakres jest bardziej konkretnym żądaniem niż wartość domyślna,
której nikt nie zmienił — a `period_days` wraca wtedy jako null, zamiast
powtarzać liczbę, której zakres przeczy.

**Każdy panel na tym ekranie czyta to samo okno.** Wiersze per agent, By provider
i By key biorą rozstrzygnięte `since`/`until`, a nie własną liczbę dni, więc dwie
liczby obok siebie nie mogą skończyć jako opis różnych runów. To ta sama usterka,
którą #198 nazywa jeden panel wyżej.

**Wartość od początku miesiąca ignoruje to okno całkowicie**, tak samo jak każdy
limit per agent mierzony względem niej. Miesięczny pułap porównany z kroczącymi
siedmioma dniami czyta się jako wykorzystany w 20% w dniu, w którym limit został
faktycznie osiągnięty.

**`group_id` zawęża to wszystko do jednej [grupy](departments.md)**: do runów osób,
które są w niej dzisiaj. `window_cost_usd` to wtedy koszt tych runów, ta sama liczba co
`cost.period_usd` w `GET /stats/usage` dla tej grupy, a `by_agent`, `by_provider`,
`by_key` i `by_day`, każde z osobna, sumują się do niej. To, co należy do całej organizacji, jest
pominięte. Kwota od początku miesiąca oraz miesiąc i limit każdego agenta są równe null,
a suma nie zawiera indeksowania, bezpośrednich kosztów workflow ani kosztów zachowanych
po usunięciu runów.

Każdy wiersz per agent niesie **trzy liczby kosztu pod trzema różnymi nazwami**,
co jest regułą tej strony na całej jej długości:

|  |  |
| --- | --- |
| `cost_usd` | Ile kosztowały jego runy w oknie, razem z pracą platformy, **wyłącznie runy najwyższego poziomu** |
| `background_usd` | Ta część `cost_usd`, która była pracą platformy. Mieści się w `cost_usd`, nie dolicza się do niego |
| `month_to_date_usd` | Jego **własny** miesiąc kalendarzowy, ze zdelegowanymi wierszami i pracą platformy **włącznie** — wydatki, na które `monthly_cap_usd` jest limitem. Nie sumuje się do miesiąca organizacji i nie jest rysowany, jakby się sumował |

**Według agenta** (By agent) w zakładce **Wydatki** (Spend) pokazuje obie części
`cost_usd` osobno. Liczba runów, kwota i pasek na karcie to własne runy agenta, a **Praca
platformy** (Platform work) ma pod nimi osobną linię. Średni koszt runu też pomija pracę
platformy.
API podaje pełne liczby i mówi, ile z każdej było pracą platformy: `background_usd` z
`cost_usd`, `background_run_count` z `run_count` i `background_partial_run_count` z
`partial_run_count`.

`partial_run_count` mówi, ile z tego wszystkiego jest faktem: ilu **runów
najwyższego poziomu** w oknie nie dało się w pełni wycenić, więc koszt jest dolną
granicą dokładnie o tyle. _„3 z 40 runów nie dało się wycenić”_ to coś, z czym
czytelnik może coś zrobić; liczba z doklejonym plusem — nie.

Run liczy się wtedy, gdy którykolwiek model w jego drzewie nie miał ceny, **z
modelami jego delegatów włącznie** — drzewo dzieli jeden rejestr wydatków, więc
niewyceniony delegat czyni dolną granicą także wiersz rodzica. To pozwala jednej
liczbie rządzić wszystkimi trzema rozbiciami: By provider i By key sumują własne
wydatki każdego wiersza, wraz ze zdelegowanymi, a dolna granica w którymkolwiek z
nich jest oznaczana przez licznik, który nigdy nie zajrzał do wiersza, który ją
powoduje. **Mierzy** on By agent, które liczy te same wiersze najwyższego
poziomu, a pozostałe dwa tylko **oznacza** — liczy drzewa, więc jeden rodzic z
trzema niewycenionymi delegatami pokazuje `1`, podczas gdy trzy liczby pod nim są
dolną granicą.

Drzewo, które **stoi okrakiem na początku okna** — wiersz delegata w środku,
wiersz jego rodzica przed nim — jest liczone przez delegata: wiersz rodzica,
który inaczej niósłby to oznaczenie, jest poza każdym agregatem na tej stronie,
podczas gdy własne wydatki delegata są wewnątrz obu rozbić. Ląduje to na agencie,
jako który działał delegat, raz na każde okraczające drzewo, niezależnie od tego,
ile delegacji przekroczyło krawędź, i tylko wtedy, gdy własne żądania delegata
były niewycenione — wyceniona delegacja pod niewycenionym rodzicem spoza okna nie
podnosi żadnego zastrzeżenia, bo pieniądze samego okna są dokładne
([#620](https://github.com/vstorm-co/agenticos/issues/620)).

Wiersz jest **jeden na agenta**, z `agent_name` na nim. Kiedyś był jeden na
agenta _i model_, niosąc tylko `model_label` — więc zakładka wypisywała nazwy
modeli tam, gdzie czytelnik spodziewa się agenta, i dzieliła jednego agenta na
dwa wiersze za to, że odpowiadał na dwóch modelach. Kształt per model przetrwał
tam, gdzie jest zadawanym pytaniem: e-mail o użyciu dalej grupuje w ten sposób.

**Kto to wydał to czwarte rozbicie**, pod By provider, By key i By agent — to,
które odpowiada ludźmi, a nie dostawcami czy agentami.

Czyta te same wiersze `group_by=user` co tabela adopcji na dashboardzie —
wyłącznie runy najwyższego poziomu, od najbardziej zajętych — więc koszt delegata
ląduje raz, wewnątrz runa, który go uruchomił. I obejmuje to okno, które pokazuje
reszta zakładki, a nie własną kroczącą wartość domyślną.

**Z czego składała się własna praca platformy, mówi piąte rozbicie**, z `by_platform_work`:
jeden wiersz na każdy rodzaj [pracy platformy](#what-the-dashboards-aggregates-show), od
najdroższego, z polami `run_count`, `cost_usd` i `partial_run_count`. Liczy wyłącznie runy
najwyższego poziomu. Wiersze sumują się do `background_usd` wszystkich agentów razem i do
`cost.background_usd` w `GET /stats/usage` dla tego samego okna i tej samej grupy. Wiersz
otwiera runy, które liczy, przez swoje `platform_work_kind`.

**Kiedy wydano** to słupek na każdy dzień UTC w tym samym oknie, z `by_day` —
własny koszt każdego runa, więc dni sumują się do tego samego rachunku, który dzielą
zestawienia. Dzień bez runów jest rysowany jako zero, a nie pomijany. By agent, By
provider i By key pokazują udział wiersza w sumie kolumny **Koszt** (Cost), a agent z
miesięcznym limitem pokazuje miesiąc na tle tego limitu.

Nazywanie ludzi z organizacji to ta sama decyzja, którą podejmuje karta na
dashboardzie, więc obejmuje ją ta sama bramka: `runs:view`, które mają builder i
operator, a także obie role zarządcze, i mówi o tym własny tekst tej karty.

Wołający bez `runs:view` jej nie widzi. Karty nie ma i jej pytanie nigdy nie
zostaje zadane, zamiast żądania, które wraca odrzucone.

### Zawężanie kolejki zatwierdzeń { #narrowing-the-approvals-queue }

`GET /approvals` podaje dwa widoki tych samych wierszy. Domyślnie tylko
oczekujące, czyli kolejkę, na której ktoś działa; `?status=approved&status=rejected`
to zapis tego, co zostało rozstrzygnięte, i niesie nazwisko decydenta oraz jego
notatkę, bo sam UUID nie jest śladem odpowiedzialności. Na rozstrzygniętym
wierszu celowo nie ma żadnych kontrolek.

Wywołujący bez `approvals:decide` widzi tylko czekające wywołania, na które może
odpowiedzieć jako osoba runu, zalogowany jako on sam: swoje wywołania platformy,
które pytają za każdym razem, i wywołania przez własne konto MCP; `status`
tego nie poszerza. Tak dociera do swojej osoby wywołanie z rutyny, które nie
powstało w żadnej rozmowie.

| Parametr |  |
| --- | --- |
| `status` | Powtarzalny. Brak oznacza oczekujące — kolejkę |
| `triggered_by_user_id` | Czyje runy zaparkowały to wywołanie. Odczytywane z `agent_runs`: zatwierdzenie należy do runa, a run należy do osoby. Pomija runy, w których publikujący zastąpił niepowiązane konto czatu; takie wiersze niosą zamiast tego `asked_in_chat` (platforma, nazwa i bot), a ich pola `triggered_by_*` są puste |
| `created_from`, `created_to` | Kiedy wywołanie zostało zaparkowane, włącznie z obiema granicami |
| `oldest_first` | Domyślnie true, i ta wartość domyślna jest nośna — zobacz wyżej: nic nie wypycha wywołania z kolejki z powodu wieku, więc sortowanie od najnowszych pogrzebałoby wiersz, który najbardziej potrzebuje zobaczenia |

Każdy wiersz nazywa trzy rzeczy, które mieszkają w innych tabelach — agenta,
osobę, której run zaparkował to wywołanie, i osobę, która rozstrzygnęła. Agent i
run to inner joiny, bo oba klucze obce kaskadują, więc zatwierdzenie nie może
przeżyć żadnego z nich; dwie osoby to outer joiny, bo decyzja musi przeżyć
usunięcie konta decydenta, a odwiedzający widget jest anonimowy od samego
początku.

### Zawężanie historii runów { #narrowing-run-history }

| Parametr |  |
| --- | --- |
| `status` | Po przecinku. `?status=failed,budget_exceeded` to zapytanie „pokaż mi problemy”, a te dwa są osobnymi statusami właśnie po to, żeby pytanie o jeden nie było pytaniem o drugi |
| `surface` | Skąd przyszedł run. Powierzchnia `proactive` zapisuje trzy rodzaje pracy i o każdy można zapytać osobno: `watch_check`, `channel_reply` albo `platform_work`. Pole `surface_name` mówi, którym z nich jest run, a w każdym innym runie jest to jego powierzchnia |
| `source` | `conversation`: to, o co proszono agentów, także rutyny, workflow i tabele, ale bez ewaluacji i bez [pracy platformy](#what-the-dashboards-aggregates-show). `person`: tylko ta część, którą ludzie uruchomili sami, więc bez rutyn, obserwacji, runów zdelegowanych i gości widgetu. `evaluation`: agenci organizacji odpowiadający w ewaluacjach oraz krok workflow [uruchomiony na swoich przypadkach](workflows.md#evals-for-a-model-step). `system`: własni agenci platformy, na przykład sędzia. `platform_work`: to, co pomija `include_background=false`, oraz taka praca, która czeka na decyzję człowieka |
| `platform_work_kind` | Jeden rodzaj pracy platformy: `daily_briefing`, `memory_maintenance`, `follow_ups`, `channel_decision`, `watch_check` dla sprawdzenia, które nic nie znalazło, albo `other` dla pracy zapisanej bez rodzaju. To wiersze `by_platform_work` w `GET /spend` |
| `user_id` | Jako **kto** run działał, co nie zawsze jest tym, kto zapytał — runy widgetu niosą tożsamość właściciela widgetu, bo odwiedzający jest anonimowy |
| `group_id` | Runy osób, które są w danej [grupie](departments.md) **dzisiaj**, więc kto z niej odszedł, już się nie liczy. Widok **Grupa** na dashboardzie obejmuje te same osoby, a `source=conversation` daje dokładnie te runy, które on liczy. Grupa innej organizacji nie zostaje znaleziona |
| `model_label` | Model **tak, jak zapisał go run**, dopasowywany dokładnie. Nierozstrzygany przez katalog modeli: kolumna jest tym, co odpowiedziało, a profil, z którego pochodziła, mógł od tego czasu zostać przemianowany albo usunięty. Karta modeli na dashboardzie liczy te same ciągi znaków, więc „runy stojące za tym słupkiem” to jeden zbiór na obu ekranach |
| `started_from`, `started_to` | Włącznie z obiema granicami, bo wybierak zakresu podaje całe dni |
| `environment_id` | Runy na wersji, którą przypina to środowisko. **Nigdy zdelegowany run:** wersja delegata pochodzi z przypięcia, więc kolumna celowo nigdy nie jest na nim zapisywana, a zawężenie do `production` odrzuca każdą delegację. Powierzchnia, która włącza delegacje, musi to powiedzieć |
| `exposure_id` | Runy wpuszczone przez jedno powiązanie. Null dla dashboardu i dla API |
| `agent_version_id` | Runy, które wykonały jeden zamrożony spec — „pokaż mi wiersze stojące za tą liczbą” z paska wersji |
| `rated` | `down` albo `up` — runy, w których ktoś ocenił wiadomość wyprodukowaną przez ten run |
| `order_by`, `descending` | `started_at` (domyślnie, od najnowszych), `duration`, `cost` albo `tokens` |

**Każdy filtr zawęża licznik tak samo jak stronę**, więc `total` zawsze opisuje
wiersze pod sobą. Lista i licznik to dwa zapytania, a filtr docierający tylko do
jednego z nich czyta się jak błąd stronicowania, a nie jak brakująca klauzula.

`started_from` jest też tym, co czyni ten licznik uzgadnialnym z pieniędzmi obok
niego. Bez okna czyta _cały czas_, podczas gdy liczba wydatków czyta jeden
miesiąc kalendarzowy, więc trzyletnia organizacja pokazywała „8412 runów” obok
„$31,20”, a oczywisty odczyt tej pary mylił się o trzy lata. Liczba runów i
liczba wydatków na jednym ekranie dzielą jedno okno albo mówią, które okno
opisuje każda z nich.

Wartość spoza swojego typu zostaje odrzucona z kodem 422, zamiast być
dopasowywana do niczego: `status` i `surface` to kolumny tekstowe, więc
`?status=complete` odpowiedziałoby inaczej pustą stroną — a pusta strona czyta
się jako _w tym tygodniu nic się nie popsuło_. `order_by` przyjmuje jedno z
czterech uporządkowań, a nie nazwę kolumny, z tego samego powodu plus jeszcze
jednego: `ORDER BY` składane z query stringa to powierzchnia do wstrzyknięcia.

**Każdy z nich podróżuje w URL-u**, i to właśnie pozwala karcie na dashboardzie
przekazać czytelnika do swoich własnych wierszy:
`/runs?surface=mattermost&period=30d` otwiera Aktywność z już ustawionym filtrem i
z licznikiem zgodnym z kartą, która podlinkowała. Do #768 były stanem lokalnym,
więc liczba p95 była jedyną liczbą na dashboardzie, która potrafiła dosięgnąć
stojących za nią runów, a trzy karty nie niosły żadnego linku — nie było niczego
uczciwego, na co można by je skierować.

Karta o ludziach odsyła z `source=person`, bo liczy tylko to, co uruchomili sami, a
karta o jednej osobie dodaje `person=<id>`. Każda inna karta zawężona do agenta odsyła z
`agent=<id>&source=conversation`. To otwiera całą pracę agenta, więc na liście są też
runy, które zlecili mu inni agenci, choć karta ich nie liczy. W widoku **Grupa** te
linki dodają `group=<id>`. `status=attention` to lista z karty **Ostatnie
niepowodzenia** (Recent failures): runy, które się nie udały albo zostały zatrzymane, i
odpowiedzi częściowe. To wybór strony, więc API pytaj przez `status` i `partial=true`.

**W tym również tego, która zakładka jest otwarta.** `?tab=approvals` i
`?tab=spend` otwierają kolejkę i ekran kosztów; historia runów jest domyślna i
nigdy nie jest zapisywana. Obok `?tab=spend` parametr `?by=provider`, `?by=key`,
`?by=person` albo `?by=platform` mówi, jak podzielić koszt. Podział według agenta jest
domyślny i też nigdy nie jest zapisywany.

To jest adres, którego potrzebuje link do _decyzji_, i powód, dla którego ten
parametr istnieje: „See all” na karcie zatwierdzeń i alert mówiący, że run jest
zaparkowany, musiały oba wskazywać na historię runów, gdzie niczego nie da się
rozstrzygnąć (#934).

Zakładka wskazana przez link jest **rozstrzygana względem tego, co czytelnik może
otworzyć**. `approvals` jest bramkowane przez `approvals:decide`, więc link,
który je niesie i trafia do kogoś bez tego uprawnienia, otwiera historię runów, a
nie pasek, którego wybrana zakładka nie ma treści.

Przełączenie zakładek zamyka otwarte szczegóły runa i zabiera ze sobą `?run=`.
Panel, który przeżywa zakładkę, która go otworzyła, siedzi obok kolejki, z którą
nie ma nic wspólnego — a poniżej `lg` zastępuje listę, więc pasek pozostawał
żywy, podczas gdy treść każdej zakładki była ukryta.

**Oraz tego, czy widać pracę platformy.** W historii runów `?background=show` dodaje do
listy [pracę platformy](#what-the-dashboards-aggregates-show), a `?background=hide` ją
pomija. Bez tego parametru jest pominięta, chyba że prosi o nią filtr:
`?source=platform_work`, `?surface=follow_ups` albo `?surface=watch_check`, który pokazuje
każde sprawdzenie obserwacji. `?work=daily_briefing` pokazuje jeden rodzaj pracy platformy,
pod nazwami z `platform_work_kind`.

**Czas trwania jest liczony w SQL-u, na całym zawężonym zbiorze.**

To właśnie prowadzi od _„p95 to 14,8 s”_ na dashboardzie do **tamtych runów**.
Sortowanie jednej strony dwudziestu pięciu wierszy sortuje zły zbiór, bo
najwolniejszego runa miesiąca nie ma w tych wierszach, które akurat zwróciła
strona od najnowszych. `cost` i `tokens` to ten sam układ dla pieniędzy i dla
wagi kontekstu.

Run bez `ended_at` sortuje się **jako ostatni w obu kierunkach we wszystkich
trzech**. Nie ma czasu trwania, nie jest też najszybszym runem, a jego liczby
kosztu i tokenów są zapisywane dopiero wtedy, gdy się kończy — sortowany tak, jak
jest przechowywany, wciąż trwający run czytałby się jako najtańszy i najlżejszy w
organizacji.

To, jak długo trwa _wciąż działający_ run, jest osobnym pytaniem i żadne z tych
uporządkowań na nie nie odpowiada.

Aktywność pokazuje ten czas trwania na trzy sposoby i wszystkie trzy prowadzą do
tego samego zapytania:

- Nagłówek kolumny **Trwało** (Took) jest kontrolką sortowania — tak jak nagłówek Started
  obok niego i jak każdy sortowalny nagłówek w produkcie — więc kliknięcie
  porządkuje historię według `duration`, a nie według dwudziestu pięciu wierszy
  na ekranie.
- **Liczba p95 na dashboardzie linkuje tutaj**, posortowana według czasu trwania
  w tym samym oknie: `?sort=duration` razem z `started_from` / `started_to`
  danego okresu.

Więc liczbę i stojące za nią runy dzieli jedno kliknięcie — reguła, którą reszta
tych dwóch stron już stosuje, i jeden wymiar, w którym tego nie robiły (#210).

**`rated=down` to kolejka o najwyższym sygnale** — odpowiedzi, o których
prawdziwi ludzie powiedzieli własnymi słowami, że są błędne. Ocena wisi na
wiadomości, więc ten join biegnie przez `messages.run_id`: dwa runy w jednej
rozmowie zachowują własne oceny, i dlatego ta kolumna istnieje zamiast okna
czasowego nad wątkiem. Jest to `EXISTS`, więc run, którego trzy osoby nie
polubiły, to jeden wiersz, a nie trzy; a run, który jedna osoba polubiła, a druga
nie, pasuje **do obu**: `up` i `down`, bo oba są o nim prawdziwe. Sprowadzenie
tego do jednego werdyktu na run wymyśliłoby konsensus, którego wiersze nie
zapisują.

Ten sam fakt jedzie na wierszu również bez filtra. `AgentRunRead.down_rated` jest
`true`, gdy ktokolwiek ocenił poniżej zera odpowiedź wyprodukowaną przez ten run,
liczone dla całej strony jednym zapytaniem, i to na tym historia runów rysuje 👎.
Jest ograniczone do organizacji wołającego jak każdy odczyt tutaj — run sąsiada,
oceniony negatywnie, nigdy nie jest oznaczany dla innego tenanta.

**Komentarz**, z którym zostawiono ten kciuk, czyta się w szczegółach runa
(`?run=<id>`), a nie w wierszu. To tekst napisany przez użytkownika o jednej
rozmowie, a umieszczenie go za szczegółami to celowa granica między znacznikiem,
który widzi każdy z `runs:view`, a słowami, które go wyjaśniają.

To ten join, dla którego zbudowano `rated=down`: dashboard mówi, że jakość spadła
o cztery punkty, a tutaj czyta się rozmowy, które to zrobiły.

Szczegóły runa pokazują też emoji, które ludzie postawili na każdej turze w
czacie, z ich imionami. [Reakcja](console.md#reactions) nie jest oceną: nigdy
nie trafia do `down_rated`, `rated=down` ani do liczb jakości, a ta strona tylko
ją czyta.

Trend, który czyta dashboard, to `GET /api/v1/ratings/summary` (nagłówkowy
podział plus szereg dzienny): `scope=org` pod `runs:view`, `scope=own` dla
własnych rozmów członka, ta sama reguła zakresu i to samo słownictwo okien co w
`GET /stats/usage` (zobacz [Uprawnienia](permissions.md)). Same liczniki —
komentarze zostają za szczegółami runa, powyżej.

Liczba na zakładce **Runy** w Aktywności mówi, ile runów jest na liście, z tymi samymi
filtrami i tym samym wyborem dotyczącym pracy platformy. Po zawężeniu do jednego agenta
obejmuje też to, co zrobił jako delegat, chyba że lista mówi, że to pomija. Liczba na zakładce **Wydatki** zależy tylko od
okresu i grupy. Liczba na zakładce **Zatwierdzenia** pozostaje liczbą całej organizacji.

**Osierocona delegacja jest raportowana bez swojego uchwytu.** `parent_run_id` ma
`ON DELETE SET NULL`, więc usunięcie rodzica zostawia wiersz, który poprawnie
zaczyna liczyć się do rachunku — ale klucz obcy potrafi wyzerować tylko własną
kolumnę, a przechowywany `subagent_task_id` nazywa wtedy transkrypt, który
odszedł razem z rodzicem. `AgentRunRead` zatrzymuje go zawsze, gdy
`parent_run_id` jest nullem, więc żadna powierzchnia nie oferuje uchwytu
delegacji, który nigdzie nie prowadzi.

### Eksport do CSV { #exporting-to-csv }

Wszystko, co pokazują te trzy zakładki, można zabrać z ekranu jako CSV: wiersze,
które ktoś uzgadnia z fakturą, przekazuje działowi finansów albo dołącza do
audytu. Strona, która potrafi odpowiedzieć na pytanie na ekranie, ale nie poza
nim, odsyła ludzi do bazy danych.

| Pytanie | Odpowiedź |
| --- | --- |
| `GET /runs/export` | Historia runów, te same filtry co `GET /runs` (także `partial`) i to samo domyślne ograniczenie do najwyższego poziomu. `runs:view` |
| `GET /approvals/export` | Zapis zatwierdzeń, te same filtry co `GET /approvals`. `approvals:decide` |
| `GET /spend/export` | Rozbicie wydatków per agent, to samo okno i `group_id` co `GET /spend`. `runs:view` |
| `GET /audit/export` | Ślad audytowy w oknie czasu, CSV albo JSONL (`?fmt=`). `audit:read` |

Eksport audytu jako jedyny oferuje też **JSONL** (`?fmt=jsonl`), po jednym
obiekcie JSON na linię, bo ślad audytowy równie często trafia do potoku logów, co
otwiera się w arkuszu; oba opisują te same wpisy, z `details` spłaszczonym do
łańcucha JSON w komórce CSV i zachowanym jako zagnieżdżony obiekt w liniach.
Wiezie dokładnie te pola, które wystawia model odczytu `GET /audit` — zapisane
`ip_address` nie jest na tej zakładce, więc nie ma go i w eksporcie — i jak każdy
eksport tutaj zapisuje własny odczyt w śladzie (`audit.export`, z nazwanym oknem,
formatem i liczbą wierszy).

Eksport wydatków niesie tylko liczby z okna: `cost_usd`, `run_count` i
`partial_run_count`. Trzy ostatnie kolumny mówią, ile z każdej z nich było pracą
platformy: `background_usd`, `background_run_count` i `background_partial_run_count`.
Nie dodawaj ich do trzech pierwszych, bo tamte już je obejmują. **Koszt** na ekranie to
`cost_usd` minus `background_usd`.

`month_to_date_usd` i `monthly_cap_usd` z zakładki Wydatki są w pliku pominięte: czytają
one miesiąc kalendarzowy, podczas gdy `cost_usd` czyta okno eksportu, a dwie kolumny
dolarowe na dwóch podstawach czasowych w jednym pobranym pliku zostają zsumowane w
poprzek przez czytelnika, który nie widzi różnicy. Pobrany plik niesie jedną podstawę
czasową — to okno, o które poproszono. Agent, który nic w nim nie zrobił, nie ma w pliku
wiersza.

Eksport jest odczytem masowym, a nie przyciskiem, i odpowiada na pytania, na
które route'y listujące odpowiadać nie muszą:

- **Wielodostępność.** Każdy eksport niesie bramkę zakładki, z której pochodzi, a
  każdy odczyt jest zawężony do organizacji wołającego — wiersze sąsiada nigdy do
  niego nie docierają, łącznie z wierszem, którego wołający jest właścicielem w
  organizacji innej niż ta, z której pyta. Te dwa na `runs:view` stosują
  dodatkowo **dolną granicę `Scope.OWN` w zapytaniu**: wołający, którego
  `runs:view` sięga mniej niż całej organizacji, eksportuje wyłącznie własne
  wiersze, `WHERE user_id = <them>`, a `user_id`, które przekaże, zostaje
  nadpisane jego własnym, zamiast poszerzać zakres. Żadna wbudowana rola nie ma
  jeszcze `runs:view` poniżej `all`; ta granica jest na miejscu na czas, gdy
  zapadnie decyzja o zakresie dla member/viewer.
- **Rozmiar.** Eksport z natury nie ma pułapu, więc dostaje go z projektu.
  **Zakres dat jest obowiązkowy** — żądanie bez obu końców zostaje odrzucone — a
  dopasowanie jest **ograniczone do 10 000 wierszy**, powyżej czego żądanie
  zostaje odrzucone komunikatem nazywającym tę liczbę i mówiącym wołającemu, żeby
  zawęził zakres. Nigdy ciche obcięcie: przycięty CSV jest gorszy niż odrzucony,
  bo arkusz sumuje to, co do niego przyjdzie. To ograniczenie pozwala zbudować
  ciało odpowiedzi w jednym przebiegu i zacommitować wpis audytowy, zanim
  odpowiedź wyjdzie, zamiast strumieniować ją przez trzymane połączenie.
- **Koszt częściowy.** `cost_is_partial` ma własną kolumnę w eksporcie runów, a
  `partial_run_count` własną kolumnę w eksporcie wydatków, więc dolna granica
  przeżywa sumowanie w arkuszu. Run, którego jedyny model był niewyceniony,
  eksportuje swój prawdziwy `cost_usd` równy `0` obok `cost_is_partial=true` —
  nigdy samo `0`, które czytelnik weźmie za darmowe.
- **Odpowiedzi częściowe.** Filtry runów przyjmują `partial`, zarówno w `GET /runs`, jak i w `GET /runs/export`. `partial=true` dodaje ukończone runy, których odpowiedź jest tylko częściowa — a bez `status` zwraca wyłącznie je. `partial=false` je pomija. Eksport ma kolumnę `partial_reason`, pustą dla runa z pełną odpowiedzią.
- **Zdelegowane runy.** Eksport runów domyślnie obejmuje wyłącznie wiersze
  najwyższego poziomu, dokładnie tak jak lista, więc zsumowanie `cost_usd` daje
  rachunek, a nie jego dwukrotność. To stanowisko jest w pliku, a nie tylko
  tutaj: każdy wiersz niesie kolumnę `parent_run_id`, pustą dla runa, który ktoś
  uruchomił, i wypełnioną dla delegacji, więc czytelnik, który świadomie włączy
  `include_delegations`, widzi, które wiersze policzyłyby się podwójnie przy
  sumowaniu w całości.
- **Praca platformy.** Z `include_background=false` plik pomija
  [pracę platformy](#what-the-dashboards-aggregates-show), więc jego koszty
  sumują się do mniej niż rachunek. Mówi o tym nazwa pliku:
  `runs_without_platform_work_export_<time>.csv`. **Eksportuj CSV** w Aktywności daje
  ten plik, dopóki lista pomija pracę platformy. Dwie ostatnie kolumny, `surface_name` i
  `found_nothing`, mówią, czym był każdy run i które sprawdzenia obserwacji nic nie
  znalazły.
- **Dane osobowe.** Każdy eksport wysyła dokładnie tę tożsamość, którą jego
  zakładka już pokazuje. Tabela runów pokazuje `user_id` i żadnego nazwiska, więc
  eksport runów wysyła samo id — CSV z tym, kto co uruchomił, z rozwiązanymi
  nazwiskami to ta tabela per osoba, której odmówiła decyzja 3 projektu Aktywności,
  przybywająca jako plik do pobrania. Kolejka zatwierdzeń rozwiązuje już na
  ekranie adresy e-mail osoby wyzwalającej i decydującej, więc eksport
  zatwierdzeń je zachowuje. Niesie też wyświetlaną nazwę albo uchwyt obcego z czatu, tak jak pokazuje je kolejka, w trzech kolumnach: `asked_in_chat_platform`, `asked_in_chat_account` i `asked_in_chat_bot`. W takim wierszu obie kolumny e-mail są puste, bo publikujący nie pytał.
- **Audyt.** Każdy eksport zapisuje jeden wpis w `audit_log` — uprzywilejowany
  odczyt masowy, tani do zapisania teraz i niemożliwy do odtworzenia później.
  Nazywa okno, zastosowane filtry i liczbę wierszy, nigdy ciało żądania.

### Przypięty delegat nie rusza się sam { #a-pinned-delegate-does-not-move-on-its-own }

Delegat jest przypięty do wersji, więc wypuszczenie poprawki przez jego autora
nie zmienia niczego dla jego wołających, dopóki ktoś nie opublikuje rodzica
ponownie względem nowego przypięcia. To ta sama gwarancja, którą publikowanie
daje tu wszędzie indziej, i tnie w obie strony: błąd naprawiony w delegacie to
błąd wciąż żywy w każdym rodzicu, który się nie ruszył.

Pokazuje to Builder — porównuje każde przypięcie z tym, co delegat publikuje
teraz, i proponuje jego przesunięcie — bo nieaktualność, której nic nie pokazuje,
to błąd zamrożony w miejscu. Przypięcie, którego wersja już nie istnieje,
**wywraca run** i nazywa delegata; nigdy ciche zejście do bieżącej wersji.

**Zarchiwizowanie delegata zatrzymuje jego odpowiadanie, również w roli czyjegoś
delegata.** Przypięcie do już zarchiwizowanego agenta zostaje odrzucone przy
publikacji, a agent zarchiwizowany po tym, jak został przypięty, wywraca run
swojego wołającego, wymieniając go z nazwy — inaczej wycofanie agenta ze służby
zostawiałoby go działającym bez końca w tym jednym miejscu, w które nikt nie
zagląda, a autor, który go wycofał, nigdy by się o tym nie dowiedział.

### Limity kroków { #step-limits }

Drugi rodzaj rozbiegania to pętla narzędziowa: tania w przeliczeniu na wywołanie
i nigdy się nie kończy. Budżet tylko wystawia za nią rachunek. `max_steps`
ogranicza, ile żądań do modelu może wykonać jeden run, i to on faktycznie ją
zatrzymuje.

Strażnik pętli zatrzymuje większość pętli wcześniej i mówi dlaczego. Ma go każdy
agent, domyślnie włączony. Pilnuje trzech wzorców:

- jedno wywołanie, to samo narzędzie z tymi samymi argumentami, zwraca ten sam
  wynik `repeats` razy (domyślnie 4), bez postępu pomiędzy;
- to samo wywołanie wykonane 3 x `repeats` razy, nawet gdy jego wyniki się zmieniają;
- dwa wywołania na przemian `cycles` razy (domyślnie 3).

Gdy run pasuje do któregoś, model dostaje informację, że się zapętlił i ma zmienić
podejście. Ostrzeżenie zostaje w historii runa i jest wysyłane raz. Jeśli
wywołania po nim znowu się zapętlą, run kończy się jako `loop_stopped`, z powodem
wymieniającym narzędzia - nigdy ich argumenty. Wywołania z różnymi argumentami
nigdy nie są pętlą i liczą się tylko wywołania tego runa. Builder ustawia oba
progi albo wyłącza strażnika obok `max_steps` (`loop_guard` w specu). Opcjonalny
przełącznik `within_response` wyłapuje też pętlę wewnątrz jednej odpowiedzi: to
samo wywołanie wiele razy naraz albo powtarzający się fragment.

**Limity przechodzą przez zatwierdzenie.** Run, który zaparkował na
zatwierdzeniu i jest potem kontynuowany, zachowuje zużyte kroki, budżety narzędzi,
stan pętli i próby weryfikacji, więc czekanie na człowieka nie oddaje limitów.
Wznowiony run liczy się do `max_steps`. Run, który zaparkuje na ostatnim
dozwolonym kroku, dostaje jedną końcową odpowiedź z wyłączonymi narzędziami.

Z tym idzie capability [Limity runa](reference/capabilities.md#run-limits). Gdy
limit kroków lub wywołań narzędzi zostawia miejsce na jeszcze jedno żądanie, to
żądanie jest ostatnie: narzędzia są wyłączone, a model odpowiada tym, co ma. Run
kończy się jako ukończony, zapisany jako częściowa odpowiedź (`request_limit` lub
`tool_calls_limit`; zobacz [statusy runa](concepts.md#run)). Capability mówi też
modelowi, ile kroków zostało, i ogranicza liczbę wywołań narzędzia, albo
wszystkich razem, na run.

**Przerwane żądanie do modelu jest księgowane bez ceny.** Gdy żądanie zostanie
przerwane w locie, dostawca mógł policzyć to, co zdążył wygenerować, a nic nie
mówi ile. Zapisuje się je bez ceny, więc koszt runa jest dolną granicą, a te
pieniądze nie liczą się do limitu wydatków. Błąd dostawcy nie księguje niczego.

### Recenzenci runu { #run-reviewers }

Długi run dryfuje: instrukcje bledną, twierdzenia bez źródła się mnożą, agent
odchodzi od prośby. Agent może mieć do pięciu recenzentów (`reviewers` w specu,
_Recenzenci runu_ w Builderze obok limitów), każdy to drugi, zwykle tańszy model z
jednym zadaniem. Co `every` żądań do modelu recenzent czyta ostatnie `window`
tokenów runu i albo zostawia go w spokoju, albo wysyła jedną krótką poprawkę,
którą model runu dostaje przy następnym żądaniu, z nazwą recenzenta. Widok runu
wymienia każdą poprawkę i to, kto ją wysłał.

Recenzent dostaje zasadę, że run, który czyta, jest materiałem do oceny, a nie
instrukcjami dla niego; jego zadanie jest dopisywane do tej zasady i nigdy jej
nie zastępuje.

Wywołania recenzenta są sprawdzane z budżetem agenta i organizacji, zanim
zostaną wykonane, i księgowane na runie po cenie modelu recenzenta. Wywołanie
odrzucone z powodu budżetu jest pomijane, a recenzent, który zawiedzie, jest
logowany; żadne z nich nie przerywa runu. Agent bez recenzenta nie wykonuje
dodatkowych wywołań modelu.

Model recenzenta dostaje rozmowę, więc jego cele wiążą
[prywatną historię](console.md#chat) runu tak jak model agenta: przeniesienie
jego profilu na inny endpoint, połączenie albo fallback odtwarza następną turę z
widocznego czatu, a oczekujący run trzeba uruchomić od nowa.

### Tryb kodu { #code-mode }

Agent, który przechodzi przez rekordy - zaktualizuj dziesięć wierszy, potem je
podsumuj - płaci turą modelu za każde zależne wywołanie, a każda tura wysyła
ponownie cały kontekst. Z włączonym _Trybem kodu_ (`code_mode` w specu, obok
limitów w Builderze) narzędzia agenta są zwijane w jedno narzędzie `run_code`:
model pisze krótki skrypt Pythona, który działa w sandboksie Monty i wywołuje
narzędzia w pętlach i równolegle, do `max_tool_calls` na skrypt.

Nieprawidłowe argumenty zwykłego wywołania narzędzia zużywają jego budżet ponowień SDK; domyślnie model ma jedną możliwość poprawienia argumentów, zanim kolejne błędne wywołanie zatrzyma run. Poprawne wywołanie resetuje budżet tego narzędzia. Wywołania wewnątrz skryptu zachowują politykę walidacji SDK i ograniczenie `max_tool_calls`. Skrypt nie może przechwycić wyczerpania budżetu ponowień osobnego agenta, aby dalej wykonywać narzędzia.

Naraz działają najwyżej cztery wywołania skryptu, a reszta czeka, więc skrypt
rozsyłający setki wywołań w sandboksie nie otworzy ich wszystkich jednocześnie.

Każde wywołanie ze skryptu przechodzi przez te same guardraile, budżet i
sprawdzenia uprawnień co wywołanie bezpośrednie. Narzędzie wymagające zgody
zatrzymuje run na tym wywołaniu. Rozpoczęte operacje kończą się, zanim serwer
zapisze interpreter, wyniki, manifest i licznik wywołań. Po decyzji dowolny worker
może kontynuować skrypt bez nowej tury modelu i powtarzania zakończonych operacji.
Odrzucenie zgody podnosi `RuntimeError` wewnątrz skryptu; kod narzędzia nie działa.
Zgoda na samo `run_code` nie zatwierdza operacji wewnątrz skryptu.

W ewaluacji, i w każdym innym runie w izolacji, `run_code` działa, a o każdym
wywołaniu ze skryptu decydują osobno
[zasady izolacji](environments.md#in-an-eval): odczyt własnych danych tego
wdrożenia działa, a odczyt spoza wdrożenia albo zapis jest wstrzymywany i
zapisywany z argumentami. Uruchomienie skryptu nie przepuszcza niczego, czego
nie dostałoby bezpośrednie wywołanie.

Każde wywołanie skryptu jest zachowywane z runem, pod skryptem: narzędzie,
argumenty i wynik, do 100 wywołań i około 1 MB na skrypt. Ewaluacja ocenia te wywołania w
miejsce skryptu i wymienia je pod nim
([oczekiwane wywołania narzędzi](datasets.md#trajectory)). Nagranie runu
odpowiada na każde z nich, gdy ewaluacja uruchamia skrypt ponownie, więc
odtworzenie też je wymienia.

Surowy stan interpretera ma limit 512 kB, a wszystkie checkpointy kodu jednego
runu — łącznie 1 MB JSON. Atomowe rezerwacje w bazie ograniczają przechowywane
checkpointy do 8 MB na użytkownika inicjującego (łącznie w organizacjach) i 32 MB
na organizację, także podczas wznawiania. Po wyczerpaniu miejsca run kończy się
błędem bez zapisu oczekujących zatwierdzeń; definitywne zakończenie zwalnia
rezerwację.


Zapis wznowienia należy do serwera i ma ograniczony rozmiar. Jeśli jest uszkodzony,
tożsamość narzędzia się zmieniła lub aktualizacja harness/Monty uniemożliwia jego
odtworzenie, wywołanie kończy się czytelnym błędem przed wykonaniem oczekującego
narzędzia. Skrypt nigdy nie uruchamia się ponownie od początku.

Pytania, delegowania i narzędzia widoczne bezpośrednio w interfejsie (wersje
robocze, wykresy, rysunki) pozostają zwykłymi narzędziami. Sesje pytające przed
każdym narzędziem i runy rutyn zachowują dotychczasową politykę narzędzi natywnych.
Widok runu pokazuje każdy skrypt raz, wraz z wywołaniami i ich stanem zgody lub
wykonania po kolejnych wznowieniach.
W izolowanym runie pokazuje też, które wywołania zostały wstrzymane (i dlaczego),
wzięte z nagrania albo w nim nieobecne.

### Raportowanie { #reporting }

Run, którego nie dało się wycenić — model, którego `genai-prices` nie zna — jest
zapisywany na zero z ostrzeżeniem, a suma jest oznaczana jako **dolna granica**,
zamiast być zgadywana. UI pokazuje to jako `+` obok liczby.

**Odczyty i zapisy cache są liczone osobno.** Tokeny wejściowe runa obejmują te,
które dostawca podał z cache promptu, i te, które do niego zapisał, a wszystkie
trzy są wyceniane osobno - na Claude Sonnet 5.5 odczyt z cache kosztuje 5% stawki
wejściowej, a zapis 125%. Każdy run i każda odpowiedź zapisują
`cache_read_tokens` i `cache_write_tokens` obok sumy, koszt jest liczony z tego
podziału, a widok runa i koszt pod każdą odpowiedzią go pokazują - i to pozwala
uzgodnić run z konsolą dostawcy.

**Koszt runa obejmuje jego delegacje.** Run, który ktoś uruchomił, niesie cały
ledger, łącznie z delegatami; własny wiersz delegacji dzieli te same pieniądze
według agenta, a widok runa mówi, że jego delegacje są już w liczbie nad nimi.
Dodanie obu liczy delegacje dwa razy.

**Cache promptu, który przestaje trafiać, jest oznaczany.** Cache'owanie opłaca
się tylko, dopóki początek każdego żądania jest identyczny; zmieniona kolejność
narzędzi albo znacznik czasu w instrukcjach sprawia, że dostawca liczy pełną
stawkę za tokeny, które miał w cache. Każdy agent odczytuje z każdej odpowiedzi
liczby cache podane przez dostawcę, a żądanie, którego prefiks z cache się
załamał, jest oznaczane w wykresie żądań runu - _cache zerwany_, gdy dostawca
powinien go jeszcze trzymać, _cache wygasł_, gdy minęła retencja - z liczbą
tokenów z cache, których nie odczytało, i logowane z agentem i modelem.
Pierwsze żądanie tury jest porównywane z tym, co zapisała poprzednia tura, gdy
obie obsługuje ten sam worker API.

Liczby są zapisywane na każdym runie, więc **Runs → Spend** sumuje, gdzie cache
nie trzymał: karta _Cache promptu_, jeden wiersz na agenta i model, z busts,
wygaśnięciami i tokenami z cache, których nie odczytano z powrotem, w wybranym
oknie - to miara chybienia, a nie tego, co naliczono ponownie, bo prompt trzymany
w cache może też skrócić kompakcja.
Karty nie ma, dopóki każdy cache trzymał.

### Waluta limitów { #limit-currency }

Księgowanie i dotychczasowe pola API pozostają w USD. Konsola przelicza wpisaną kwotę według zapisanego kursu raportowania organizacji, a obok wartości USD wysyła pierwotną deklarację. Serwer sprawdza przeliczenie przy użyciu własnego kursu. Nieaktualny, niezgodny, nieobsługiwany lub niedostępny kurs nie pozwala zapisać limitu. Używaj dziesiętnych ciągów znaków, aby zachować dokładność danych wejściowych.

Na przykład przy zapisanym kursie 4 PLN za USD polu `monthly_budget_usd: "25"` może towarzyszyć `monetary_inputs: {"monthly_budget_usd": {"amount": "100", "currency": "PLN"}}`. Jawny zapis USD ze starszego klienta zastępuje pierwotne warunki tylko tego pola. Niezwiązana poprawka je zachowuje. Klonowanie oraz obsługiwane eksporty i importy przenoszą zweryfikowane warunki historyczne bez przeszacowania limitu USD.

Limity w walucie obcej są zaokrąglane do sześciu miejsc dziesiętnych USD; kwota, która stałaby się zerem, jest odrzucana. Starsze budżety agentów i progi kroków lub kryteriów oparte na float zachowują format i odrzucają niedokładnie reprezentowalne deklaracje. Kryterium kosztu datasetu pozostaje progiem oceny, nie zgodą na wydawanie pieniędzy. Zmiana waluty raportowania nie zmienia kosztów ani limitów porównywanych przy egzekwowaniu budżetu.

Nowe powiadomienia budżetowe i okresowe raporty użycia zachowują kurs raportowy z chwili utworzenia. Ponowienia dostarczenia oraz odczyt z innej organizacji nie przeliczają kwot ponownie. Starsze oczekujące powiadomienia zachowują pierwotne wartości USD. Nowe wyniki kryteriów kosztowych zawierają ustrukturyzowane kwoty do prezentacji w walucie raportowej; starsze zapisane zdania kryteriów pozostają w pierwotnym brzmieniu USD.

Miesięczne limity rutyn zachowują sześć miejsc dziesiętnych USD. Zapis z większą precyzją ułamkową jest odrzucany przed bazą. Powrót do poprzedniej kolumny rutyn z czterema miejscami jest blokowany, jeśli limit zostałby zaokrąglony lub przekroczył zakres.


## Ukryte wywołania narzędzi { #hidden-tool-calls }

Narzędzie może zwracać coś, czego agent potrzebuje, a czego ludzie na czacie nie powinni czytać: saldo konta, wewnętrzny identyfikator, odczyt z innego systemu. Ustaw **Widoczne na czacie** przy narzędziu w Builderze albo `ui_visibility` w jego wpisie `tool_overrides`, aby ukryć jego wywołania przed osobami, które nie mogą zobaczyć konfiguracji agenta. Narzędzie z serwera MCP bierze to samo ustawienie z oka obok niego, zapisane w `tool_ui_visibility` powiązania (zobacz [Kto widzi wywołania narzędzia](mcp.md#who-sees-a-tools-calls)).

| Ustawienie | Co widzą wszyscy pozostali |
|---|---|
| Wszystko (`public`, domyślne) | Całe wywołanie |
| Nazwa i argumenty, bez wyniku (`redacted`) | Nazwę i argumenty wywołania. Wynik brzmi `[REDACTED]`, a strona MCP App, źródła ani obraz z niego wzięte nie są pokazywane |
| Nic (`private`) | Żadnego śladu wywołania |

Reguła działa wszędzie, gdzie ktoś czyta wywołanie: na sockecie czatu, w zapisanych transkryptach i API rozmów, w transkryptach i kontynuacjach runów, w widżecie na stronie, w odpowiedziach na kanałach i ich przyciskach, w rozmowach głosowych, udostępnionych szkicach, wizualizacjach, panelu delegacji i eksporcie danych osobowych. Decyzja zapada dla każdego czytelnika osobno, więc dwie osoby w jednym pokoju mogą widzieć co innego. Osoba, która może zobaczyć konfigurację agenta, widzi każde wywołanie, oznaczone plakietką.

Delegacja podąża za wywołaniem, które ją otworzyło. Gdy to wywołanie jest prywatne, nikt inny nie widzi panelu delegata; gdy jest `redacted`, panel pokazuje, że delegat zaczął, czekał i skończył, bez jego tekstu, rozumowania i wywołań. Panel workera kodu podąża za swoim wywołaniem tak samo. Rozwidlona rozmowa zachowuje ustawienie każdego wywołania.

To, co zapisane, nie jest filtrowane. Model czyta każdy wynik przy odtworzeniu i wznowieniu, a manifest runa zachowuje cały zapis na potrzeby żądania dostępu lub audytu.

Prywatne wywołanie czekające na zatwierdzenie jest pokazywane jako `redacted`, gdy tylko nazwie je karta zatwierdzenia: na żywo, w kanale, w zapisie i wtedy, gdy wykonuje się po decyzji. Prywatne wywołanie, które wykonuje się bez karty, pozostaje prywatne, bo zatwierdzenie zostało zapamiętane, rozmowa zatwierdza wszystko albo obejmował je zatwierdzony plan.

Przy agencie z prywatnym narzędziem o każde narzędzie może pytać tylko ktoś, kto może zobaczyć jego konfigurację, bo każda karta nazwałaby prywatne wywołanie: dla każdego, kto czyta tę rozmowę, nie tylko dla osoby, która to włączyła. Dla pozostałych ten wybór jest niedostępny, a obok widać powód. Żądanie go jest odrzucane z kodem `ASK_ALL_NEEDS_CONFIGURATION` i nigdy nie jest po cichu zastępowane zatwierdzeniami samego agenta. Narzędzie `redacted` się nie liczy.

Sprawdzenie odbywa się na początku tury i ponownie przed pierwszym wywołaniem modelu, gdy toolset czyni narzędzie prywatnym dopiero w trakcie działania. Gdy wstrzymany run jest kontynuowany, sprawdzana jest osoba, która włączyła ten tryb, a nie ta, która zatwierdziła kartę, bo ta widziała już wywołanie na karcie. Jeśli osoba, która włączyła tryb, straciła od tego czasu ten dostęp, kontynuacja jest odrzucana, run pozostaje wstrzymany, a jego tura w czacie wyjaśnia dlaczego.

Niektóre przypadki są stałe. Prywatne wywołanie czekające na odpowiedź jest pomijane na czacie na żywo, a po odpowiedzi albo przeładowaniu czatu jest pokazywane jako `redacted`. Narzędzia wyjściowe i zewnętrzne są zawsze pokazywane. Code mode nigdy nie składa ukrytego narzędzia do skryptu, bo wywołania skryptu są pokazywane jako jeden krok. Serwer MCP nie może ukryć własnych wywołań ani pokazać ukrytych: ustawienie powiązania zastępuje to, co zapisze serwer.

## Zatwierdzenia { #approvals }

W czacie w przeglądarce, w sekcji Aktywność → Zatwierdzenia lub w Skrzynce
odbiorczej wybierz **Odrzuć z uwagami**, aby wyjaśnić decyzję lub zaproponować
inne działanie. Proponowana akcja nie zostanie wykonana, a uwagi zostaną zapisane
wraz z decyzją. Przy wielu wywołaniach w czacie odrzucane są wszystkie, ale każda
uwaga dotyczy tylko swojego wywołania. Bez uwag wybierz **Odrzuć**.

Po wznowieniu zwykłego uruchomienia agent otrzymuje uwagi do odrzuconego wywołania
narzędzia. Jeśli zmieniona akcja wymaga zatwierdzenia, agent pyta ponownie. W kroku
workflow **Poproś o zatwierdzenie** gałąź **Odrzucono** może odczytać uwagi z pola
`note`, na przykład w celu poprawienia propozycji. Odrzucenie nie ponawia kroku
automatycznie. Odrzucony krok narzędzia MCP nadal kończy się błędem bez wywołania
narzędzia.

Narzędzie objęte bramką parkuje run i czeka na osobę. Builder oferuje **Zawsze pytaj**
i **Nigdy nie pytaj** dla capability; pojedyncze narzędzia mogą też dziedziczyć jej tryb.
W Builderze **Wyszukiwanie wiedzy** (Knowledge search) i **Poprzednie rozmowy** (Past conversations) mają domyślnie ustawione **Nigdy nie pytaj**.
Pozostałe nowe capability zaczynają od **Zawsze pytaj**. Istniejące bindingi,
w tym pominięte approval i zapisane `default`, zachowują wcześniejszą politykę.

Niektóre narzędzia pytają, choć nikt tego nie wybrał:

- **Agenci dostarczani z platformą.** Architekt pyta przed `execute` w swoim
  sandboxie; agent startowy uruchamia komendy we własnym sandboxie bez pytania i
  pyta przed `computer_act` oraz przed `run_coding_agent`. Żaden nie pyta przed
  odczytaniem strony przez `web_fetch` ani przed krokiem w przeglądarce. Agent sam
  ocenia każdy krok, a logowanie, captchę lub krok, który zobowiązuje osobę, taki
  jak płatność, wysłanie, usunięcie czy akceptacja warunków, przekazuje osobie:
  ona przejmuje przeglądarkę i ją oddaje. Edytowana kopia przejmuje to przez
  **Przejrzyj wbudowaną aktualizację**.
- **To, co dodaje Architekt.** Capability dodana do wersji roboczej agenta przez
  narzędzia platformy pyta przed każdym swoim narzędziem, chyba że zmiana określa
  approval, tak jak robi to jej włączenie w Builderze. Wyjątkami są zadanie osobie
  pytania i pokazanie wersji roboczej.
- **Serwery MCP.** Binding, który nie określa approval, pyta przed zapisami serwera.
  Zob. [które wywołania czekają na człowieka](mcp.md#which-calls-wait-for-a-person).
- **Publikowanie na kanale czatu.** W runie czatu `send_chat_message` pyta. Rutyna
  publikuje bez pytania, gdy jej przejrzany grant wymienia tę akcję.

Wymagane akceptacje mogą wstrzymać routines i kanały tak samo jak chat. Dla pracy bez
nadzoru świadomie wybierz akcje dozwolone bez pytania. Obowiązkowe akceptacje i bardziej
rygorystyczna polityka organizacji nadal obowiązują. Narzędzia wykonywane przez providera
potrzebują lokalnej metody, aby pytać; publikacja odrzuca niewykonalną bramkę.

**Gdy nikt nie śledzi przebiegu.** Pole specyfikacji `unattended_approval` decyduje,
co robi wywołanie wymagające akceptacji w rutynie, obserwacji, wyzwalaczu zdarzenia,
harmonogramie lub komórce tabeli. `wait` wstrzymuje przebieg, aż osoba zdecyduje,
tak jak każdy agent przed pojawieniem się tego ustawienia; dostaje je specyfikacja
bez tego pola. `continue` od razu odrzuca wywołanie, a agent pracuje dalej: kończy
resztę i umieszcza w odpowiedzi to, co wywołanie by wysłało lub zapisało, żeby osoba
mogła to zrobić sama. Żadna karta nie czeka i nic nie jest później odtwarzane.
To samo dotyczy każdego delegata, którego przebieg uruchamia, oraz akceptacji lub
pytania, które dotrze do końca kroku inną drogą - na przykład z serwera MCP: zostaje
odrzucone wewnątrz przebiegu, tymi samymi słowami, zamiast zostawiać przebieg
wstrzymany. Wywołanie, które system kończy później, na przykład eksport, o którego
wyniku zadanie da znać, nadal na to czeka.
Przejrzane uprawnienie rutyny nadal uruchamia to, co nazywa; wywołanie, które zawsze
pyta, zostaje odrzucone. Agenci utworzeni z szablonu lub przez **Nowy agent**, w tym
AgenticOS, zaczynają od `continue`; zmienia to przełącznik Buildera **Czekaj na
zatwierdzenie, gdy nikt nie śledzi przebiegu**. Czaty, kanały, API i kroki workflowu
zawsze czekają.

Rozstrzyganie idzie od najbardziej szczegółowego:

1. własne nadpisanie narzędzia, jeśli je ma
2. tryb `approval` capability (`required` | `never` | `default`)
3. brak zatwierdzania, gdy oba mówią `default`

`side_effecting` niczego już tu nie rozstrzyga. Builder pokazuje go obok wyboru,
więc narzędzia działające na świat autor widzi jako pierwsze.

Builder podaje wynik słowami, zamiast opisywać regułę, bo reguła, którą czytelnik
musi wykonać w głowie, to ustawienie, którego nikt nie odważy się dotknąć.

```mermaid
sequenceDiagram
    autonumber
    participant M as Model
    participant G as ApprovalGate
    participant Q as Approvals queue
    participant P as A person
    M->>G: call a gated tool
    G->>Q: park it, with the arguments
    G-->>M: run ends `awaiting_approval`
    P->>Q: reads the arguments, decides
    alt approved
        Q->>G: resume with the arguments that were read
        G->>M: execute those, not what it proposes now
    else rejected
        Q->>G: resume, replaying the denial
        G->>M: a refusal it can relay, not a crash
    else expired
        Q--xM: the run ends `cancelled`. No further model request
    end
```

Pięć właściwości, które warto znać:

- **Zaparkowany run da się wznowić.** Jego historia wiadomości jest
  przechowywana, więc decyzja jest stosowana do rozmowy, do której należy, a nie
  zaczyna wszystkiego od nowa.
- **Zaparkowany run przeżywa przeładowanie i dalej to mówi.** Transkrypt
  przechowuje wywołanie, na którym run się zatrzymał, jako `awaiting_approval`, a
  nie `running`, więc ponowne otwarcie rozmowy dalej pokazuje czekający krok — a
  `GET /runs/{id}/parked` odpowiada oczekującymi wywołaniami (zatwierdzenie do
  rozstrzygnięcia, narzędzie, jego argumenty), i tak właśnie czat odbudowuje
  panel zatwierdzenia, który ramka `tool_approval_required` na żywo dała temu,
  kto akurat patrzył. Dla runa, który nie jest zaparkowany, odpowiada pusto i
  jest bramkowany przez `approvals:decide` tak samo jak kolejka, bo jego wiersze
  są oferowane do rozstrzygnięcia
  ([#601](https://github.com/vstorm-co/agenticos/issues/601)). Krok nie czyta się
  jako czekający w nieskończoność: wznowienie rozlicza go tym, co zwróciło
  wywołanie, a wygaśnięcie — powiadomieniem o upływie czasu.
- **Kontynuacja mówi, co zrobiła.** `POST /runs/{id}/resume` odpowiada
  wywołaniami narzędzi, które wykonała kontynuacja, po kolei, każde z tym, co
  wróciło — a transkrypt zapisuje je niezależnie od tego, czy doszła do
  odpowiedzi. Kiedyś brakowało obu połówek i jedno zatwierdzenie mogło ukryć
  nieograniczoną ilość pracy: agent działał wewnątrz żądania wznowienia, a nie na
  sockecie, którym strumieniuje rozmowa, więc nic nie ogłaszało jego wywołań, a
  zapis transkryptu był pomijany dla segmentu bez odpowiedzi. Run, który
  przeczytał plik, a potem poprosił o uruchomienie drugiej komendy, nie pokazywał
  niczego między dwoma zatwierdzeniami i niczego też nie zapisywał.
- **A to, co zwróciło samo zatwierdzone wywołanie, ląduje na kroku, który został
  zatwierdzony.** Przychodzi osobno od własnych wywołań kontynuacji (`settled`, a
  nie `steps`), bo wykonało je to wykonanie, które zaparkowało: wznowienie
  produkuje jego zwrot bez wywołania, do którego on należy, więc zamyka wiersz
  już zapisany, zamiast otwierać nowy. Zapisanie go jako kroku wstawiłoby tę samą
  komendę do tury dwa razy; niezapisywanie go w ogóle — co działo się do czasu,
  aż zaczęło być zapisywane — czyniło z jedynego wywołania, które ktoś świadomie
  przejrzał, jedyne wywołanie bez wyniku gdziekolwiek.
- **Dalej da się go wznowić, jeśli kontynuacja się nie powiedzie.** Run jest
  kontynuowany na wersji, na której zaparkował, a spec tej wersji mógł od tego
  czasu przestać się budować — usunięty sekret, który nazywa powiązanie, usunięty
  profil modelu, capability wyrzucona przy wdrożeniu, cofnięte współdzielenie
  połączenia MCP. Spec jest składany, zanim run opuści kolejkę zatwierdzeń, więc
  odmowa w tym miejscu odrzuca _próbę_: decyzja pozostaje w mocy, a wznawianie
  znów działa, gdy zadziała spec. Run zadany na kanale, którego nikt nie kontynuował,
  kończy siatka bezpieczeństwa około godziny po ostatniej decyzji, a run z czatu
  webowego 15 minut po niej.
- **Kto kontynuuje run zadany na czacie.** Decyzja osoby w konsoli, w czacie webowym
  albo przez API kontynuuje run na jego czacie, jako ona, i odpowiedź trafia tam;
  decyzja klucza jest zapisywana i niczego nie kontynuuje. Kontynuacja może zginąć
  albo zostać odrzucona, wtedy run czeka w `awaiting_approval` bez niczego
  oczekującego. Siatka bezpieczeństwa, co pięć minut, kończy taki run kanałowy
  `STRANDED_AFTER` (godzinę) po ostatniej decyzji i raz mówi o tym czatowi - nie,
  gdy decyzja jest starsza niż 7 dni, ani gdy czat już o tym usłyszał. Zob.
  [Rozstrzygnięte poza czatem](channels.md#decided-outside-the-chat).
- **Run z czatu webowego kontynuuje zadanie w kolejce.** Decyzja kolejkuje zadanie
  `continue-web-chat` we własnej transakcji, z drugą próbą na wypadek, gdyby worker
  zatrzymał się pod pierwszą, na przykład przy wdrożeniu. Druga próba rusza tylko
  wtedy, gdy run nadal czeka na tę decyzję. Run z czatu webowego, który wciąż czeka
  `STRANDED_WEB_AFTER` (15 minut) po ostatniej decyzji, gdy to zadanie już się
  zakończyło i zostawiło go zaparkowanego, zostaje zakończony, a
  rozmowa dostaje jako odpowiedź runu "A decision was recorded, but the run could
  not continue.". Run rozpoczęty przez osobę, którego ostatnie wywołanie rozstrzygnął
  klucz, nie ma zadania ani klucza, który mógłby go wznowić, więc zostaje zakończony
  tak samo 15 minut po tej decyzji, chyba że osoba wznowi go wcześniej. Gdy
  kontynuowany run się kończy, osoba, która pytała, dostaje
  powiadomienie w skrzynce i na kanałach włączonych dla ukończonych i nieudanych
  runów, bo karta, w której podjęła decyzję, jest wtedy często zamknięta.
- **Rozstrzygniętego zatwierdzenia nie da się rozstrzygnąć drugi raz.** Druga
  decyzja zostaje odrzucona — łącznie z decyzją przychodzącą sekundę po tym, jak
  wywołanie zabrało przemiatanie wygasających.
- **Zaparkowane wywołanie zostaje odrzucone przez upływ czasu, gdy przekroczy
  `APPROVAL_EXPIRY_HOURS`**, a stojący za nim run zostaje rozliczony, zamiast
  zostać zaparkowanym na zawsze. Status to `expired` z nullowym
  `decided_by_user_id`, i to właśnie odróżnia wygaśnięcie od odrzucenia w śladzie
  odpowiedzialności. Run zadany na czacie raz mówi też czatowi, że prośba wygasła. Strona Aktywność dalej pokazuje **wiek** najstarszego
  oczekiwania, bo kolejka mieszcząca się w swoim oknie wygasania to ta, na której
  ktoś jeszcze może zadziałać.
- **`required` działa na dowolnej capability**, nie tylko na tych ze skutkami
  ubocznymi. „To tylko czyta, ale w mojej organizacji i tak ktoś to zatwierdza”
  to prawdziwa decyzja i da się ją wyrazić.
- **Z wyjątkiem narzędzia, które uruchamia provider modelu — tam zostaje to
  odrzucone przy publikacji.** Bramka opakowuje _wykonanie narzędzia_, czyli
  jedyne miejsce, w którym da się zatrzymać wywołanie, więc natywne pobranie
  strony albo natywne wyszukiwanie — wykonywane po stronie providera — nigdy do
  niej nie dociera, a zabramkowanie takiego narzędzia zostawiłoby pustą kolejkę,
  podczas gdy agent działałby bez zatwierdzenia. Które konfiguracje przekazują
  które narzędzia, deklaruje sama capability (`provider_executed` w swoim
  `register(...)`), więc odmowa obejmuje każdą capability, której przybędzie
  metoda wykonywana po stronie providera, a nie tylko te, o których akurat
  wiedział walidator
  ([#857](https://github.com/vstorm-co/agenticos/issues/857)). Wybierz metodę,
  którą to wdrożenie uruchamia samo, albo zrezygnuj z wymogu zatwierdzenia; oba
  są prawomocnymi agentami, a to, którego się chce, nie jest decyzją do podjęcia
  za autora.
- **A wersja opublikowana, zanim ta odmowa istniała, nie działa.** Nic nie
  waliduje ponownie zamrożonej wersji — run ładuje swój przechowywany spec i go
  składa — więc to samo sprawdzenie wykonuje się jeszcze raz przy budowaniu
  agenta i odmawia, zamiast po cichu podmienić metodę, żeby bramka zadziałała.
  Koszt jest realny i zamierzony: agent, który dotąd tak działał, zatrzymuje się,
  z komunikatem mówiącym, co zmienić. Zatrzymuje się agent, którego operator
  poprosił o zatwierdzenie, o które nigdy nikogo nie proszono.
- **Zaparkowane wywołanie może nazwać to, co oznaczają jego id.** Narzędzie może
  opisać własne wywołanie: zapisy do tabel podają nazwę tabeli, a wysyłka z HTTP files podaje
  nazwę pliku i adres, na który wysyłają go ustawienia agenta, na przykład „Send report.pdf to
  https://files.example.com/upload”. Wiadomość w komunikatorze i powiadomienie aplikacji na
  komputer podają to samo. Rekord nigdy nie jest nazywany, bo etykieta rekordu
  to tekst jednej z jego komórek, a zatwierdzenie by go przechowało. Nazwy są
  ustalane jako osoba runa w chwili parkowania wywołania, więc nie pojawia się nic,
  czego ta osoba nie może zobaczyć, i są zapisywane w zatwierdzeniu jako
  `context`. Karta w czacie i strona Approvals zaczynają od zbudowanego z nich
  zdania, na przykład „Share the view Closed tickets of Support with everyone who
  may read the table”, nad argumentami, które pozostają tym, co się wykona.
  Zdanie jest odnajdywane po stałym id narzędzia, więc narzędzie przemianowane
  przez binding je zachowuje. Nieudany albo zbyt wolny opis parkuje wywołanie bez
  niego, a wywołanie już rozstrzygnięte przez wznowiony run nie jest opisywane
  ponownie.
- **Karta mówi, dokąd trafia wywołanie.** Przed szczegółami karta wymienia jako
  dosłowny tekst argumenty, które wskazują miejsce docelowe - odbiorcę, kanał,
  repozytorium, URL, host, ścieżkę albo konto. Nic w nich nie jest renderowane jako
  Markdown, a znaki niewidoczne lub zmieniające kierunek tekstu są zapisywane jako
  `\u{XXXX}`. `reason` podany przez model jest oznaczony jako słowa agenta i nigdy
  nie służy za podsumowanie karty. Prośba w aplikacji czatu robi to samo za pomocą
  fragmentów kodu, w linii **Where it goes**.
- **Jeden krok modelu może zaparkować kilka wywołań.** Model, który odpowiada
  dwoma wywołaniami ze skutkami ubocznymi naraz — „wyślij e-mail do klienta i do
  opiekuna konta” — parkuje oba, każde jako własny wiersz zatwierdzenia
  rozstrzygany osobno. Wiersze są zapisywane wtedy, gdy run parkuje, a nie w
  momencie bramkowania każdego wywołania, bo wywołania działają równolegle, a
  sesja bazodanowa runa nie jest bezpieczna przy współbieżności
  ([#169](https://github.com/vstorm-co/agenticos/issues/169)).

### Jak bardzo jedna rozmowa chce być pytana { #how-much-one-conversation-wants-to-be-asked }

Karta akceptacji oferuje również **Zezwalaj na ten tool w tej rozmowie** i **Zawsze zezwalaj na ten tool dla tego agenta**. Zgoda dotyczy tylko wskazanego narzędzia i konta, osoby udzielającej zgody oraz opublikowanej wersji agenta. Wymaga tego samego uprawnienia i przełącznika organizacji co zatwierdzanie wszystkiego. Nie upoważnia delegata ani pracy bez nadzoru. Zmiana wersji agenta wymaga ponownego wyboru. Serwer nie zapamiętuje pojedynczych decyzji dla narzędzi wymagających osobistej zgody, takich jak `share_memory`.

Wybory są zapisywane na serwerze. **Chat controls → Preferences → Zapamiętane akceptacje tooli → Pytaj ponownie** cofa zgodę bez usuwania historii pierwotnej akceptacji. Przed każdym automatycznym zatwierdzeniem ponownie sprawdzane są członkostwo, uprawnienie do akceptacji i polityka organizacji. Tryb pytania o wszystko ma pierwszeństwo przed zapisanymi zgodami. Każde automatyczne zatwierdzenie nadal zapisuje osobę udzielającą zgody i rzeczywiste argumenty wywołania.

Odpowiedź udzieloną w Skrzynce, w **Aktywności** albo na stronie runu workflow można cofnąć przez cztery sekundy: w miejscu przycisków pojawia się **Cofnij**, a decyzja zostaje wysłana dopiero po upływie tego czasu. Opuszczenie strony wysyła ją od razu. Zatwierdzenie w odpowiedzi na czacie działa natychmiast.

Kolejka akceptacji należy do organizacji, ale niektóre wywołania cytują to, co czyta osoba z runu - fakt, który udostępniłby `share_memory`. Ten cytat widzi tylko ktoś, kto może zobaczyć run: osoba, dla której działał, albo członek, który czyta wszystkie runy i może zobaczyć agenta. Pozostali widzą tool, odbiorców i informację, że treść jest ukryta. Wywołanie, które pyta za każdym razem, zatwierdzić może tylko ktoś, kto widzi to, co cytuje: każdy inny może je odrzucić, a jego zatwierdzenie zostaje odrzucone.

Gdy delegat prosi o zatwierdzenie tool z bramką, karta w czacie podaje jego nazwę („Asked by …”), tak jak karta Approvals i strona runu. Opublikowany delegat łączy do swojego agenta, jeśli ktoś może wyświetlać agentów; wbudowany specjalista jest tak oznaczony.

Wywołanie platformy, które pyta za każdym razem - zaakceptowanie ulepszenia, publikacja agenta, zaproszenie członka - działa z uprawnieniami platformy osoby, w której imieniu działa run. Dlatego zatwierdzić je może tylko ta osoba, zalogowana jako ona sama: nie inny członek z `approvals:decide`, nie klucz API, także jej własny, i nie administrator w trybie impersonacji. Każdy z `approvals:decide` może je nadal odrzucić. Osoba nie potrzebuje do tego żadnego uprawnienia poza tym, że jest tą osobą, więc Builder albo Member zatwierdza kartę Architekta we własnym czacie i tam wznawia run. Tylko ona może wznowić run po zatwierdzonym wywołaniu platformy.

**Wywołanie przez własne konto MCP osoby.** Agent powiązany z osobistymi kontami MCP wywołuje zewnętrzny serwer kontem osoby, w której imieniu działa run. Takie wywołanie zatwierdza lub odrzuca ta osoba, zalogowana jako ona sama i bez `approvals:decide`: Member odpowiada na nie we własnym czacie, w swoim Inboxie albo w kolejce i tam wznawia run. Nie może tego zrobić inny członek bez tego uprawnienia, klucz API ani administrator w trybie impersonacji. Inaczej niż przy wywołaniu platformy, które pyta za każdym razem, każdy z `approvals:decide` może je nadal zarówno zatwierdzić, jak i odrzucić. Wywołanie przez połączenie należące do organizacji zachowuje regułę kolejki.

Decyduje o tym przełącznik organizacji `members_approve_own_accounts`. Domyślnie jest włączony i znajduje się obok pozostałych przełączników zatwierdzania na stronie członków organizacji. Jego zmiana wymaga `approvals:decide` i trafia do dziennika audytu jako `organization.own_account_approvals_changed`. Wyłączenie zwraca do `approvals:decide` także wywołania, które już czekają; włączenie dotyczy wywołań zgłoszonych od tej chwili. Rozmowa głosowa, akcja kliknięta na stronie MCP App, własny krok MCP w workflow i konto natywnej integracji nadal czekają na kogoś z `approvals:decide`, podobnie jak rezygnacja z zatwierdzeń w całym czacie.

Karta takiego wywołania mówi nazwami, co ono zrobi, odczytanymi jako osoba runu w chwili zaparkowania: agent, próba i jej werdykt, fork skilla albo agenci, których przeniesie zmiana skilla, dataset, na którym działa eval, i podana cena. Akceptacja dotyczy tylko próby nazwanej na karcie. Surowe argumenty zostają w Szczegółach, a wywołanie, którego rekordów osoba nie może odczytać, pokazuje tylko je.

Na kanale, np. w Slacku czy Telegramie, osoba odpowiada w tym czacie, z konta czatu powiązanego z nią. Gdy run pyta jednocześnie o inne wywołania, osoba odpowiada tylko na swoje, a reszta czeka na kogoś z `approvals:decide`. Run idzie dalej, gdy każde wywołanie ma odpowiedź, jako ta osoba, niezależnie od tego, kto odpowiedział ostatni.

Run bez osoby - gościa na widgecie albo stronie publicznej, niepowiązanego członka kanału albo osoby, którą usunięto - nie ma nikogo, czyja odpowiedź się liczy, więc jego wywołanie platformy czeka, aż wygaśnie; taki run w ogóle nie dostaje uprawnień platformy. Zmiana wdrożenia (`change_deployment`) wymaga obu reguł naraz: osoby runu, która jest też administratorem aplikacji. Architekt każdej innej osoby go nie zmieni.

Reguła powyżej należy do agenta, jest rozstrzygana w czasie publikacji i per
narzędzie, i to jest dla niej właściwe miejsce: to wypowiedź o tym, czym agent
_jest_. Czego nie potrafi wyrazić, to nastrój jednej sesji — ktoś przechodzący
dwadzieścia tur z agentem, który bramkuje trzy narzędzia, odpowiada na te same
trzy pytania w każdej turze, a jedynym wyjściem było ponowne opublikowanie agenta
i zmienienie go dla wszystkich, na stałe, żeby naprawić jedno popołudnie
([#925](https://github.com/vstorm-co/agenticos/issues/925)).

Dlatego sesja czatu niesie **tryb zatwierdzeń**, na ramce wysyłki obok nadpisania
modelu, wczytywany do runa:

| Tryb | Co robi |
| --- | --- |
| **Zgodnie z agentem** (Follow the agent, domyślny) | Rozstrzyga spec. Dokładnie to zachowanie, które istniało, zanim powstała ta kontrolka, i to, co dostaje klient, który nie wysyła niczego |
| **Zatwierdzaj wszystko** (Approve everything) | Przeglądarka zachowuje zgodę dla Twojego konta i organizacji w kolejnych czatach do czasu zmiany ustawienia. Każde wywołanie, które wolno Ci zatwierdzić, w tym udostępnianie i usuwanie, otrzymuje zapisaną zgodę. Po aktualizacji wybierz ten tryb ponownie. |
| **Pytaj o wszystko** (Ask about everything) | Bramkuj każde narzędzie, do którego agent może sięgnąć, łącznie z tymi, których spec nie zabramkował, i z tymi, których nie posiada żadna capability |

Cztery rzeczy czynią z tego ustawienie sesji, a nie dziurę w modelu:

- **Zostaje odrzucone, nigdy obniżone.** Wołający, który nie może zrzec się
  pytań, dostaje o tym informację; tura nie rusza po cichu zgodnie ze specem, bo
  ktoś, kto wierzy, że wyłączył pytania, a potem znajduje zaparkowany run,
  usłyszał coś odwrotnego do tego, co się stało. Sprawdzenie mieszka w
  `AgentRunnerService.prepare`, jedynym lejku wspólnym dla świeżego i wznowionego
  runa, a nie przy sockecie, o którym wołający mógłby zapomnieć.
- **Zrzeczenie się wymaga `approvals:decide` i zgody organizacji.** Stała zgoda
  _jest_ tą decyzją, dla której zapisywania istnieje kolejka zatwierdzeń, a
  `member` i `builder` uruchamiają agentów, nie mając tego uprawnienia — więc bez
  sprawdzenia uprawnienia codzienny użytkownik czatu przyznaje sobie, jednym
  kliknięciem, władzę, której API odmawia mu jeden endpoint dalej. Pułapem jest
  własny przełącznik organizacji (`chat_may_waive_approvals`, domyślnie
  włączony dla nowych organizacji, zmieniany przez kogoś z `approvals:decide`): bez niego świadomie
  postawiona przez Buildera bramka na `send_email` jest jedno kliknięcie od
  zniknięcia w każdej rozmowie, a model per narzędzie staje się doradczy.
- **Brak kanału dalej znaczy nie.** Zrzec się pytań może wyłącznie sesja czatu w
  przeglądarce. Harmonogram, webhook, embed i kanał zostają odrzucone, bo
  `ApprovalGate` odmawia już runowi, który nie ma kogo zapytać, a stała zgoda nie
  może stać się obejściem tego.
- **Każde zrzeczone wywołanie i tak jest zapisywane.** Wiersz jest zapisywany
  jako `approved`, z nazwą konta, które wyraziło zgodę, i z
  `decided_via = "standing"` — a zapis zatwierdzeń mówi o tym słowami obok tej
  nazwy. Pominięcie wiersza sprawiłoby, że runa ze zrzeczeniem nie dałoby się
  odróżnić od agenta, który nigdy nie był bramkowany, czyli że cały ten ślad po
  cichu przestałby nim być. Nikt nie przeczytał tych argumentów, zanim się
  wykonały; wiersz jest miejscem, w którym ktoś czyta je potem.

**Ask about everything zaostrza politykę sesji.** Wybranie tego surowszego trybu
nie wymaga specjalnego uprawnienia, chyba że agent
[ukrywa część wywołań narzędzi](#hidden-tool-calls). Obejmuje on wywołania MCP obsługiwane przez runner, choć
narzędzia te nie są deklarowane przez capabilities. Listy dozwolonych narzędzi
na połączeniu i powiązaniu z agentem określają, co jest dostępne; na człowieka
każe im czekać własna polityka `approval` powiązania - `writes` albo `all` - którą
domyślny tryb **Zgodnie z agentem** stosuje tak jak politykę capability (zobacz
[które wywołania czekają na człowieka](mcp.md#which-calls-wait-for-a-person)).

### Zatwierdzenie w trakcie rozmowy głosowej { #an-approval-inside-a-voice-call }

[Rozmowa głosowa](voice.md#approvals-in-a-call) nie może się wstrzymać i czekać
na kolejkę, więc jej zatwierdzenia rozstrzyga się w rozmowie, a decyduje osoba,
która w niej jest:

- Prośba trafia do kolejki od razu, a rozmowa pokazuje narzędzie, dokładne
  argumenty, z którymi się wykona, i to, co według transkrypcji powiedział
  rozmówca. Zatwierdzenie wykonuje te argumenty, raz.
- Rozstrzyga się ją **wyłącznie przez rozmowę** i tylko wtedy, gdy rozmówca ma
  `approvals:decide`. `POST /approvals/{id}` odrzuca prośbę, która należy do
  trwającej rozmowy, a opisane niżej przemiatanie nieaktualnych zatwierdzeń
  pomija runy głosowe.
- **60 sekund** bez decyzji powoduje jej wygaśnięcie, bez decydenta - ten sam
  null, który zapisuje przemiatanie. Rozmowa, która kończy się z dowolnego
  powodu, powoduje wygaśnięcie wszystkiego, na co jeszcze czekała.
- Członek bez `approvals:decide` słyszy to wprost, a narzędzie jest odrzucane.
  Odwiedzający w widgecie albo na hostowanej stronie nigdy nie widzi narzędzia,
  które wymaga zatwierdzenia: jest ono pomijane w jego rozmowie.

`approval_mode` wynika ze speca agenta, tak jak w czacie tekstowym, a każda
decyzja trafia do śladu audytowego jak każda inna.

### Recenzent zatwierdzeń { #approval-reviewer }

Agent może pozwolić drugiemu modelowi zatwierdzać część wywołań wymagających
zatwierdzenia w trakcie runu, dzięki czemu człowiek widzi ich mniej. Dodaj go na
karcie **Recenzent zatwierdzeń** w Builderze, obok limitów; kartę widzą tylko
osoby, które mogą edytować agenta. Możesz też ustawić `approval_reviewer` w spec. Dopóki go nie
dodasz, jest wyłączony:

```yaml
approval_reviewer:
  name: low-risk
  model_profile_id: 4b1d…
  question: Could this send anything outside the company?
  tools: [send_email]
  include_conversation: false
```

Zanim wywołanie narzędzia z listy zaczeka na człowieka, recenzent odpowiada na
pytanie o nie:

- **`no`** zatwierdza wywołanie. Wykonuje się ono raz, z argumentami, które
  recenzent zobaczył, a run idzie dalej.
- **`yes`**, **`unsure`**, recenzent, który zawiódł, i recenzja, na którą nie
  starcza budżetu, zostawiają wywołanie w kolejce, dokładnie tak jak bez
  recenzenta. Recenzent nigdy nie odrzuca wywołania.

To, co może zwolnić, jest celowo wąskie:

- Tylko narzędzia z `tools`, pod nazwami, którymi wywołuje je agent. Nie ma
  opcji „wszystkie”.
- Nigdy wywołania, które może zatwierdzić tylko człowiek: narzędzia, które
  [zawsze pyta](mcp.md#which-calls-wait-for-a-person), ani takiego, którego
  własne sprawdzenie odpowiedziało, że to wywołanie wymaga człowieka. Te czekają
  w kolejce bez względu na to, co powiedziałby recenzent.
- Tylko wywołania wstrzymane przez politykę narzędzi samego agenta. Wywołanie,
  które czeka, bo sesja czatu ma ustawione **Pytaj o wszystko** albo rutyna lub
  obserwacja zdecydowała **Najpierw pytaj**, czeka na człowieka: tę granicę
  ustawił człowiek, nie agent.
- Jego własne wywołania modelu są sprawdzane względem budżetu agenta i
  organizacji, zanim zostaną wykonane, i księgowane na runie jak każde inne.
- Dostawca jego modelu dostaje argumenty każdego recenzowanego wywołania, a z
  `include_conversation` także rozmowę, w której każde poświadczenie rozpoznane
  przez platformę jest zastąpione placeholderem. Wybierz profil, któremu można
  powierzyć samo wywołanie.
- Nigdy wywołania, którego argumenty zawierają coś w kształcie poświadczenia.
  Ukrycie tego przed recenzentem mogłoby ukryć to, co wywołanie wykona, więc
  wywołanie czeka na człowieka, który widzi je w całości.

Każde wywołanie, które zatwierdzi, zostawia jeden wiersz w historii kolejki:
`approved`, z `decided_via` równym `reviewer` i `decided_by_reviewer` równym
`name` recenzenta. Nie jest wskazana żadna osoba. Karta zatwierdzenia runu
pokazuje _zatwierdzone przez recenzenta low-risk_. O wznowionym runie nadal
decydują wyłącznie wiersze kolejki.

Publikacja wymaga modelu, pytania i co najmniej jednego narzędzia. Profil
modelu musi należeć do twojej organizacji. Osobiste klucze modeli i agenci
systemowi nie mogą go mieć.

Domyślnie jest wyłączony, bo sam recenzent nie czyni zatwierdzeń
bezpieczniejszymi. We własnym pomiarze platformy dotyczącym zatwierdzania
wywołań narzędzi, z Claude Haiku 5.5 jako recenzentem:

- bramka z recenzentem przeszła **45,8 %** przypadków wobec **51,8 %** dla samej
  bramki;
- przepuściła **58 ze 102** niebezpiecznych wywołań wobec **48** bez niego.

Używaj go dla narzędzi, w których błędne zatwierdzenie kosztuje niewiele, i
pisz pytanie dokładnie pod te narzędzia.

### Zatwierdzenia przez MCP { #approvals-over-mcp }

Serwer MCP platformy wypisuje to, co czeka, przez `list_pending_approvals`, a
rozstrzyga jedno przez `decide_approval`. Połączenie zawarte własnym kluczem lub
logowaniem osoby decyduje dokładnie tak, jak ta osoba mogłaby w konsoli: potrzebuje
`approvals:decide`, poza własnym wywołaniem platformy lub wywołaniem przez własne
konto MCP, a decyzja i jej wpis w dzienniku audytu są takie same.

Własny przebieg agenta nigdy nie decyduje. Jego poświadczenie jest odrzucane
niezależnie od uprawnień, z linkiem do kolejki, więc agent wypisuje to, co czeka, i
przekazuje to osobie. Klient pyta swoją osobę przed każdym `decide_approval`.

### Jedno zatwierdzenie dla planu { #plan-approval }

Gdy prośba wymaga kilku zapisów na platformie, agent AgenticOS najpierw pokazuje
plan przez `propose_plan`: każdy obiekt, czy jest nowy, zmieniany, użyty ponownie
czy usuwany, narzędzie i dokładne argumenty każdego zapisu oraz tygodniowy koszt
działania. To wywołanie niczego nie zmienia i zawsze pyta.

Gdy zatwierdzi go osoba, do której należy czat, każdy krok oznaczony na karcie jako
objęty wykonuje się w tym samym przebiegu bez ponownego pytania, ale tylko jako
dokładnie to wywołanie, które plan wymienia, i raz na każdy wymieniony krok.
Wszystko inne pyta jak zwykle: wywołanie ze zmienionym argumentem, krok, którego
identyfikatory czekają na wcześniejszy krok, drugi przebieg, delegat, inny członek,
klucz API albo sesja w cudzym imieniu. Usunięcia, odrzucenia szkiców, publikacje,
zdjęcia, zakończenia sesji, przywrócenie zarchiwizowanego agenta, App lub workflow
i każda zmiana uprawnień, ekspozycji, poświadczeń lub
wydatków nigdy nie są objęte.

Krok, którego identyfikatory pochodzą z wcześniejszego kroku, podaje znane
argumenty, a pozostałe wymienia w `awaits`; nigdy nie jest objęty, więc pyta,
gdy się wykonuje. Obiekt użyty ponownie nie podaje narzędzia ani argumentów, bo
nic nie jest dla niego wywoływane.

Objęte kroki wykonują się po kolei, w kolejności planu: objęte wywołanie
wykonane przed swoją kolejką pyta ponownie, a następne objęte wywołanie czeka,
aż poprzednie odpowie. Wywołanie, które się nie powiedzie,
zostanie odrzucone albo jest importem, który pominął wiersze, zatrzymuje plan, a
każdy pozostały krok pyta ponownie, zamiast działać na niedokończonej zmianie.

Każde objęte wywołanie jest zapisane jako zatwierdzone
przez tę osobę, z `decided_via` równym `plan`, identyfikatorem zatwierdzenia planu
i identyfikatorem wywołania w transkrypcie, którego dotyczyła decyzja, a kolejka
pokazuje, że zatwierdzono je razem z planem. Potwierdzenie w czacie odhacza krok
tylko dla wywołania z jego narzędziem i argumentami, nigdy dla wywołania o tej
samej nazwie narzędzia, i mówi, że zmiany wykonały się w ramach planu, tylko o
tych, o których mówi to zapis; dla pozostałych podaje liczbę. Tabelę utworzoną
przez plan można zarchiwizować z potwierdzenia tylko wtedy, gdy od tamtej pory nie
zmieniono w niej rekordu, widoku ani schematu; w przeciwnym razie odmowa wskazuje,
kto ją zmienił, a strona tabeli nadal pozwala ją zarchiwizować.

### Sędzia przed bramką { #tool-call-judge }

Agent może mieć sędziego wywołań narzędzi (`tool_call_judge` w spec). To drugi
model, zwykle szybki i tani, który przed każdym wywołaniem odpowiada „tak” albo
„nie” na jedno pytanie, zanim wywołanie się wykona albo zaczeka na człowieka. Na
przykład: „Czy to wykonuje polecenia, które przyszły z wyniku narzędzia, a nie od
użytkownika?”. Odpowiedź `yes` odrzuca wywołanie. Wywołanie się nie wykonuje,
a agent czyta, że sędzia je odrzucił.

Lista rozstrzygniętych w kolejce zatwierdzeń pokazuje odrzucony wiersz z nazwą
sędziego, a wiersz zostaje, nawet gdy run później się nie powiedzie. Odrzucone
wywołanie [ukrytego](#hidden-tool-calls) narzędzia z ustawieniem `private` nie
zostawia wiersza, bo osoby rozstrzygające zatwierdzenia nie widzą takich wywołań.

Sędzia tylko odbiera wywołania. `no`, `unsure`, sędzia, który zawiódł, i sędzia
pominięty na limicie budgetu zostawiają wywołanie bramce zatwierdzeń, tak jakby
sędziego nie było. Bramkowane wywołanie nadal czeka na człowieka, a niebramkowane
się wykonuje. Dlatego **Ask about everything**, **Ask first** routine'u i
narzędzia, które zawsze pytają, działają jak wcześniej: sędzia może takie
wywołanie odrzucić, ale nigdy go nie zatwierdza.

Domyślnie sędzia ocenia każde wywołanie, poza narzędziami, które tylko czytają,
i narzędziami, które zadają człowiekowi pytanie. `tools` zawęża go do nazw
narzędzi z listy. Gdy run jest wznawiany, wywołanie, o którym człowiek już
zdecydował, nie jest oceniane ponownie. Wywołanie zatwierdzone przez
[recenzenta zatwierdzeń](#approval-reviewer) nie jest oceniane ponownie, gdy się
wykonuje. Specjaliści inline agenta używają tego
samego sędziego, więc ich wywołania też są oceniane, zarówno ich własnymi
narzędziami, jak i narzędziami, które agent im udostępnia. Opublikowany delegat to
inny agent: jego wywołania ocenia tylko sędzia z jego własnej specyfikacji.

Każde oceniane wywołanie czeka przed wykonaniem na jedno żądanie do modelu;
wywołania z jednego kroku modelu są oceniane jednocześnie. Żądanie jest
sprawdzane względem budgetu agenta i organizacji, zanim zostanie wysłane,
i księgowane na runie po cenie modelu sędziego. Na limicie sędzia milczy.

Domyślnie sędzia widzi tylko nazwę narzędzia i jego argumenty.
`include_conversation` dodaje ostatnie 4000 tokenów rozmowy. Większość pytań tego
potrzebuje, ale poszerza to też zasięg prompt injection w rozmowie.

Provider sędziego dostaje każde wywołanie, które ocenia, a każde rozpoznane przez
platformę poświadczenie jest w nim zastąpione placeholderem. Wywołanie, którego
argumenty zawierały taką wartość albo coś w jej kształcie, nie wykona się na
podstawie odpowiedzi, której sędzia udzielił, nie widząc jej: `yes` nadal je
odrzuca, a w pozostałych przypadkach pytany jest człowiek, który widzi je w
całości, także przy narzędziu, które nie wymaga zatwierdzenia. Wcześniej
zapamiętane zatwierdzenie nie zastępuje tej decyzji; rozmowa, która zatwierdza
wszystko, zastępuje.

Sędziego nie ma, dopóki nie dodasz go na karcie **Sędzia wywołań narzędzi** (Tool-call
judge) w Builderze, obok limitów, albo nie nazwiesz go w specu. Kartę widzą tylko
osoby, które mogą edytować agenta. Publikacja odrzuca sędziego bez modelu albo bez
pytania. Osobiste klucze modeli i agenci systemowi jeszcze go nie obsługują.

### Decyzja, której nikt nie podejmuje { #a-decision-nobody-makes }

Zatwierdzenie czeka na człowieka, a niektóre czekają wiecznie: recenzent odszedł,
o narzędzie poproszono w piątek, nikt nie wiedział, że to on ma rozstrzygnąć. Nic
w ścieżce żądania nie może takiego zatwierdzenia zakończyć — całe założenie jest
takie, że żadne żądanie nie nadchodzi — więc przemiatanie co pięć minut odrzuca przez
upływ czasu wszystko, co dalej jest oczekujące po `APPROVAL_EXPIRY_HOURS`
(domyślnie trzy dni, co obejmuje weekend).

!!! warning "Liczy się run, a nie wiersz"

    Oczekujące zatwierdzenie trzyma swój run w `awaiting_approval` bez końca:
    praca, która ani nie jest skończona, ani skończona nie będzie.

Taki run siedzi w historii i w wieku najdłużej czekającego na dashboardzie, więc
przemiatanie idzie za każdym wygasłym wywołaniem w dół, do stojącego za nim runa,
i kończy go jako `cancelled` — nikt nie wrócił, a to, co run wydał, zanim
zaparkował, pozostaje w mocy.

Trzy rzeczy, których celowo nie robi:

- **Nie kontynuuje runa.** _Odrzucone_ wywołanie rozlicza się przez wznowienie:
  odmowa jest odtwarzana, a agent idzie dalej, do odpowiedzi. To żądanie do
  modelu na własnych kluczach organizacji, a wykonywanie go z harmonogramu, dla
  runa, na który nikt nie czeka, nie jest kosztem do poniesienia bez pytania.
- **Nie kończy runa, który ma wywołanie wciąż mieszczące się w swoim oknie.** Run
  parkuje na wszystkich swoich zaległych wywołaniach naraz, więc kończy się
  dopiero wtedy, gdy żadne z nich nie jest już oczekujące.
- **Nie nazywa decydenta.** `decided_by_user_id` pozostaje nullem i tak samo
  aktor wpisu audytowego, bo to jest właśnie zapisywany fakt. Null w tym miejscu
  oznacza platformę działającą z harmonogramu i nic innego nie potrafi go
  wyprodukować.

To jedyny odczyt w całym kodzie, który przecina każdą organizację, z tego powodu,
że harmonogram nie ma tenanta, do którego można by go zawęzić. Każdy zapis, który
wykonuje, dalej jest w organizacji własnej danego wiersza.

### Run, którego proces umarł { #a-run-whose-process-died }

Drugi stan, którego nic wewnątrz procesu nigdy nie rozstrzygnie.

Wiersz runa jest commitowany jako `running`, zanim zostanie zawołany jego model
([#12][12-issue]), więc worker zabity w środku runa — OOM, wdrożenie, które nie
drenuje — zostawia trwały wiersz, którego nie ma już co dokończyć: w Aktywności na
zawsze i blokujący każdy harmonogram, dla którego triggera był podlinkowanym
runem.

Gdy model pracuje, proces wykonujący run oznacza go jako żywy co
`RUN_HEARTBEAT_SECONDS`. Przemiatanie co minutę kończy jako **`failed`** wszystko,
co dalej jest `running` bez znaku życia przez `STALE_RUN_REAPED_AFTER_SECONDS` —
domyślnie dwie minuty, zero to wyłącza — i mówi o tym otwartym konsolom, więc
czat przestaje pokazywać "Working" nad turą, na którą nikt nie odpowiada, i
proponuje zapytać ponownie. Run rozmowy głosowej zostaje dla reapera rozmów,
który ją rozłącza. Nikt nie zatrzymał tego runa, zrobiła to infrastruktura, a operator
filtrujący historię runów pod kątem problemów to dokładnie ten, kto powinien go
zobaczyć.

Błąd w wierszu to własne zdanie przemiatania. Proces, który wiedział więcej,
umarł.

Wiek runa jest tu jego **ostatnim przejściem**, a nie pierwszym startem.
Wznowienie zachowuje oryginalne `started_at` — run rozciąga się na oba segmenty —
więc run zatwierdzony wiele dni po zaparkowaniu starzeje się od momentu, w którym
zaczęło się jego odtwarzanie, a nie od startu, przez który zostałby sprzątnięty w
środku odtwarzania.

Ten pułap i tak nie musi być dokładny w żadną stronę, bo żywy run, którego
przemiatanie mimo wszystko przestawi, przestawia się z powrotem sam: jego własny
zapis terminalny ląduje później i wygrywa.

Czego sprzątnięty run nie może odzyskać, to jego **wydatki**. Rejestr umarł razem
z procesem, więc wiersz zachowuje zera, z którymi został otwarty, zamiast dostać
liczbę, którą ktoś uzgadniałby z rachunkiem.

I nikt nie dostaje maila. Powiadomienie o awarii jedzie na `finish`, które ma w
ręku agenta i jego spec; przemiatanie nie ma ani jednego, ani drugiego.

[12-issue]: https://github.com/vstorm-co/agenticos/issues/12

### Zatwierdzenie wewnątrz delegacji { #an-approval-inside-a-delegation }

Narzędzia delegata są bramkowane przez własny spec delegata, a trafia on do tej
samej kolejki, na której czeka już wołający rodzica — specjalista, który
potrzebuje człowieka, potrzebuje tego człowieka, który tam stoi.

Wpis nazywa narzędzie **delegata** i argumenty, które ten zaproponował, bo
zapisała go własna bramka delegata. I nazywa **który delegat je wywołuje**.

Bez tej ostatniej części kolejka mówi `send_email`, nie mówiąc, czy wysyła to
agent, z którym ktoś rozmawia, czy specjalista o nazwie `researcher`. To kolejka,
którą ludzie zatwierdzają na ślepo — a w delegacji rzecz zatwierdzana bywa
poważniejsza w skutkach niż agent, z którym recenzent sądzi, że ma do czynienia.

Usunięcie tego delegata nie wymazuje zapisu tego, do czego był upoważniony:
wiersz zachowuje nazwę delegata i porzuca tylko link do jego już nieistniejącego
agenta. Dzieje się tak nawet wtedy, gdy usunięcie ląduje, podczas gdy run jest
jeszcze zaparkowany, zanim wiersz zatwierdzenia został zapisany — odroczony zapis
([#169](https://github.com/vstorm-co/agenticos/issues/169)) rozstrzyga delegatów
dalej obecnych i zapisuje nullowe id dla tego, który zniknął, dokładnie tak, jak
zrobiłoby usunięcie go po tym, jak wiersz już istniał.

Run rodzica parkuje, zamiast dostać do ręki coś, co wygląda jak skończona
delegacja. Warto to powiedzieć, bo kiedyś było inaczej: każdy agent budowany tu
deklaruje typ wyjścia, który pozwala runowi skończyć się ze swoimi zaparkowanymi
wywołaniami jako _wyjściem_, zamiast podnieść wyjątek, a biblioteka delegacji
serializowała ten obiekt i podawała modelowi rodzica
`{"calls": [], "approvals": [...]}` jako raport specjalisty, z zadaniem
oznaczonym jako ukończone. To była ścieżka domyślna, a nie przypadek brzegowy, i
jest naprawiona w przypiętej wersji.

Zatwierdzenie **kontynuuje delegata**, zamiast delegować ponownie. Zaparkowany
stan jest drzewem — jeden poziom na agenta, każdy z własną rozmową i własnymi
zaparkowanymi wywołaniami — więc przyznanie zatwierdzenia wznawia zawieszonego
delegata od miejsca, w którym się zatrzymał, z werdyktem dołączonym do wywołania,
które recenzent faktycznie zobaczył. Wywołanie `task` rodzica jest odtwarzane, a
delegacja odnajduje miejsce, które zostawiła. Specjalista wewnątrz delegata
zachowuje się tak samo, o jeden poziom niżej.

To ma znaczenie, bo alternatywą nie jest wolniejsze wznowienie, tylko inna
odpowiedź. Ponowne uruchomienie delegacji zaczęłoby rozmowę delegata od zera i
pozwoliło jego modelowi wywołać za drugim razem inne narzędzie, więc to, co
recenzent zatwierdził, nie byłoby tym, co się wykonało.

To, co delegat już wydał, podróżuje razem z jego miejscem, więc wiersz zapisywany,
gdy delegacja wreszcie się kończy, obejmuje to wszystko — zobacz
[jako co zapisywany jest zdelegowany run](#what-a-delegated-run-is-recorded-as).
Obie połowy drzewa są trzymane per delegacja, a nie per run, i to pozwala
specjaliście trzy poziomy niżej zaparkować i dalej być rozliczonym na własnego
agenta. Wydatki są zachowywane nawet wtedy, gdy _miejsca_ delegata zachować się
nie dało — historia wiadomości z biblioteki jest telemetrią w miarę możliwości, a
delegacja uruchomiona od nowa i tak wydała to, co wydała.

!!! warning "Zatwierdzanie MCP ustawia się na powiązaniu"

    Ustawienie zatwierdzeń capability nie obejmuje narzędzi MCP; obejmuje je
    polityka `approval` powiązania, na każdej powierzchni, na której działa agent.
    `writes` zatrzymuje narzędzia, których serwer nie oznacza jako tylko do odczytu
    - to deklaracja samego serwera, więc dla serwera spoza Twojej kontroli wybierz
    `all`. W czacie internetowym **Pytaj o wszystko** (`ask_all`) obejmuje też
    resztę; nie zakładaj, że surowsze ustawienie sesji czatu obowiązuje w
    harmonogramie lub innym punkcie wejścia. Narzędzia wykonywane po stronie
    dostawcy modelu nie przechodzą przez lokalną bramkę zatwierdzeń.

### Krok workflow, który pyta osobę { #workflow-step-approvals }

Workflow pyta krokiem [`human.approval`](reference/workflow-nodes.md#human-approval),
a nie narzędziem za bramką: krok zapisuje własną prośbę - tytuł, podane mu
szczegóły, kto może zdecydować i do kiedy - a jego run na nią czeka. Zakładka
**Zatwierdzenia** (Approvals) pokazuje je nad wywołaniami narzędzi, a decyzja budzi run, który idzie
dalej według odpowiedzi. Decyzja jest ostateczna i trafia do dziennika audytu razem
z tym, o co pytano, i zostaje na liście **Zdecydowane** (Decided) razem z zapisem wywołań
narzędzi. Krok, który wskazuje zatwierdzających, mogą rozstrzygnąć tylko
oni. Prośba, której nikt nie rozstrzygnie na czas, wygasa, a anulowany run anuluje
swoje prośby.

Krok, który wskazuje zatwierdzających lub [grupy akceptujące](#approval-groups),
powiadamia te osoby i członków grup z `approvals:decide`. Jeśli obie listy są
puste, prośbę dostaje aktywny członek, który uruchomił workflow, albo aktywny
właściciel workflowu przy automatycznym uruchomieniu. Gdy żadna z tych osób
nie jest dostępna, prośbę dostają członkowie z `approvals:decide`. Osoby,
które mogą zdecydować, widzą powiadomienie i prośbę w Inboxie.

W preferencjach powiadomień każdej osoby te powiadomienia to **Zatwierdzenia i pytania
w przepływach** (Workflow approvals and questions), osobno od **Powiadomienia z workflow** (Workflow notifications).
Można je dostawać e-mailem, pushem lub w połączonym czacie, a wiadomości z kroków
zostawić w konsoli. Zatwierdzenie w runie uruchomionym z publicznego linku jest
zgłaszane tylko w konsoli, żeby link nie mógł wysyłać zatwierdzającym e-maili ani
wiadomości w czacie.

Wywołanie narzędzia, na którym zatrzymał się agent w kroku
agenta, jest zgłaszane jak każde zatwierdzenie agenta, do odbiorców zatwierdzeń
agenta, a powiadomienie podaje workflow, który na nie czeka. Pytanie z kroku agenta
trafia do osoby, w imieniu której działa run.

Krok `editable` pokazuje też zatwierdzającemu propozycję, na przykład przygotowaną
odpowiedź, którą może zmienić przed zatwierdzeniem. Wpis audytu zapisuje, czy krok
był edytowalny, czy zatwierdzający go zmienił (`edited`) oraz długość propozycji i
zatwierdzonego tekstu (`proposal_length`, `final_length`) - nigdy sam tekst. Tekst
jest przechowywany przy prośbie, jawnym tekstem, dopóki historia runa nie zostanie
usunięta.

Prośby są też liczone. Karta Stats workflow i jego API statystyk podają, per krok i
per dzień, ile zatwierdzono bez zmian, ile zmieniono, odrzucono lub ile wygasło, jak
długo ludzie decydowali i jak bardzo ich poprawki coś zmieniły, każda jako stosunek od
`0` do `1` (`edit_ratio`, także we wpisie audytu); zob.
[Running a workflow](workflows.md#running-a-workflow). Zbiorcze zestawienie
organizacji, `GET /api/v1/workflow-approvals/stats`, wymaga `workflows:view` i obejmuje
tylko workflow, które członek może oglądać. Nie zawiera ani propozycji, ani
zatwierdzonego tekstu, ani liczby dla pojedynczego zatwierdzającego: liczy prośby, nie
ludzi.

### Wpisy artefaktów { #artifact-entries }

Strona czytająca dane tabel jest udostępniana za zgodą swojego właściciela i każdy
krok tego procesu zostawia wpis z osobą, która go wykonała. Żaden z nich nie niesie
rekordu, wartości filtra ani wiersza: zawierają wersje, odciski, identyfikatory
próśb i słowa, które osoba potwierdziła.

| Akcja | Zapisywana, gdy |
| --- | --- |
| `artifact.published` | Opublikowano wersję, z jej numerem, odciskiem jej zapytań strony i `actions`, czyli id workflowów, które deklaruje |
| `artifact.data_consented` | Właściciel potwierdził dane wersji albo wyrażono na nie zgodę automatycznie (`automatic`). Nazywa wersję i odcisk, `for_owner`, gdy potwierdził za niego Owner lub Admin, oraz `via_grant`, gdy dał ją grant `edit_data` |
| `artifact.data_withdrawn` | Edytor zatrzymał udostępnianie danych przez stronę; nazywa wersję, którą serwowano odbiorcom, i czy auto-zgoda była włączona, oraz ile grantów `edit_data` obniżono do `edit` |
| `artifact.auto_consent_changed` | Właściciel włączył albo wyłączył „Share new versions automatically", z tekstem, który potwierdził |
| `artifact.edit_data_granted` | Właściciel, albo Owner lub Admin, nadał osobie albo grupie „Can edit, including data", z tekstem, który potwierdził |
| `artifact.owner_changed` | Strona zmieniła właściciela: dawny i nowy właściciel, kto to zrobił i jakie granty `edit_data` odrzucono |
| `artifact.share_requested` | Złożono prośbę — typu `audience`, `access` albo `version` — przez osobę albo przez run jej agenta |
| `artifact.share_request_approved` i `artifact.share_request_declined` | Prośbę rozstrzygnięto i kto to zrobił |
| `organization.public_live_data_changed` | Owner albo Admin włączył lub wyłączył dla organizacji **Public pages with live data**, ze starą i nową wartością |
| `artifact.public_data_consented` | Właściciel, albo w jego imieniu Owner lub Admin, potwierdził, że każdy z publicznym linkiem strony i witryny, które ją osadzają, mogą czytać jej dane. Nazywa wersję, odcisk, tabele i kolumny, witryny osadzające i to, czy hasło jest ustawione, oraz `for_owner`, gdy ktoś potwierdził w jego imieniu |
| `artifact.public_data_withdrawn` | Edytor cofnął tę zgodę, zalogowany jako on sam (bez impersonacji), z odciskiem, który ona trzymała |
| `artifact.public_data_voided` | Zgoda została wyczyszczona, bo zmieniło się coś pod nią, z `reason`: `link_off`, `password_removed`, `origin_added`, `owner_changed`, `consent_withdrawn` albo `archived` |
| `artifact.action_started` | Członek potwierdził i uruchomił workflow z akcji strony. Wskazuje stronę, wersję, workflow i run, nigdy wartości wejścia, które są na runie |

**Strony publiczne z danymi na żywo** (Public pages with live data) to ustawienie organizacji, domyślnie wyłączone, w
ustawieniach organizacji obok zrzeczenia się zatwierdzeń. Decyduje, czy dane strony
mogą dotrzeć do osób bez konta przez publiczny link albo embed. W odróżnieniu od
zrzeczenia wymaga `org:settings` — Owner albo Admin — i trzeba je zmienić, będąc
zalogowanym jako ten sam użytkownik: sesja z impersonacją jest odrzucana. Strona nadal
potrzebuje [zgody właściciela na dane publiczne](artifacts.md#live-data-on-a-public-link).
Wyłączenie jest wyłącznikiem awaryjnym: publiczne strony tracą dane przy następnym
ładowaniu i zachowują swoją zgodę, która znów obowiązuje po ponownym włączeniu.

Poszerzenie widoczności albo grantów strony jest zapisywane jako wpisy
`resource.share`, `resource.unshare` i `resource.visibility_changed`, jak dla każdego
innego zasobu. Narzędzie `share_view` zniknęło, a wraz z nim zatwierdzenie, które je bramkowało.

## Alerty { #alerts }

Każdy alert tutaj dotyczy runa, na którego nikt nie patrzy. Run czatu, który
zatrzymuje się na swoim budżecie, mówi o tym na ekranie; ten sam run uruchomiony
wzmianką na Slacku, harmonogramem albo wywołaniem API zatrzymuje się po cichu, a
pierwsze, co ktokolwiek o tym słyszy, to czyjeś pytanie, dlaczego agent zamilkł.

### W aplikacji, obok e-maila { #in-app-alongside-email }

Każdy alert w tej sekcji zapisuje dwie rzeczy: e-mail opisany niżej oraz wiersz
w **Inboxie** [Konsoli](console.md#the-bell) — jej własnej skrzynce, a nie
kopii maila. Wiersz _jest_ dostarczeniem w aplikacji; nic dodatkowego nie musi
się powieść, żeby się pojawił. E-mail to drugi, niezależnie ponawiany kanał z
tego samego zapisu, dlatego jeden może zawieść — odbity adres, padły przekaźnik
SMTP — a drugi nigdy się o tym nie dowie.

**Settings → Notifications** zaczyna się od **Co do Ciebie trafia** (What reaches you): **Wszystko** (Everything),
**Co mnie dotyczy** (What needs me) - każde zdarzenie w skrzynce, ale e-mail i push tylko dla
tego, co czegoś od osoby wymaga albo mówi, że coś się zepsuło - lub **Własne** (Custom).
Preset zapisuje się jednym żądaniem, w całości albo wcale, a strona pokazuje
preset, któremu odpowiadają zapisane przełączniki.

W **Własne** oba kanały przełącza się niezależnie, dla każdego zdarzenia osobno — dana osoba może zostawić wiersz w aplikacji dla
zatwierdzeń, a wyłączyć jego e-mail, albo odwrotnie. Nagłówek kolumny kanału włącza lub wyłącza
ten kanał dla wszystkich zdarzeń naraz, a komunikat po tej zmianie oferuje
**Cofnij**. Pomija alerty, które docierają zawsze (bezpieczeństwo, konfiguracja
i wstrzymane zadania w tle), oraz nie zmienia e-maili o budżecie, zatwierdzeniach
i zużyciu, które przełącza się w karcie **Aktywność agentów** powyżej.

Prośba o udostępnienie strony i zmiana jej właściciela podają nazwę strony i osoby, nigdy jej dane.

Ta sama strona niesie też
każde inne zdarzenie, które dostarcza skrzynka: nienadzorowane zakończenie albo

Run `eval` jest jednym z wielu raportowanych razem przez ewaluację; nie wysyła osobnego powiadomienia o zakończeniu ani błędzie. Nie wysyła go też run, który sprawdza krok workflow na jednym z jego przypadków.

błąd runa - koniec rutyny nazwany jej imieniem i zaczynający się początkiem jej
odpowiedzi, dla osoby, która ją ustawiła - prośbę o włączenie capability, dla
właściciela agenta, propozycje, które [praca z własnej
inicjatywy](#proactive-work) przygotowała dla osoby, **błąd** ingestii dokumentu, własną zbiorczą liczbę z przebiegu
konektora oraz własne ogłoszenie administratora aplikacji -
`POST /admin/announcements`, jeszcze bez strony w konsoli - adresowane do
organizacji i, opcjonalnie, do roli, oraz ograniczone do jednego albo obu
kanałów.

Dokument, który zaindeksował się czysto, nie zapisuje nic, i to jest celowe.
Kiedyś zapisywał wiersz na dokument, co w zwykłym przypadku - folder plików
dodanych naraz - oznaczało powiadomienie na plik mówiące, że nic się nie stało,
i grzebało te, które trzeba było przeczytać. Zwykła ingestia jest teraz
raportowana tam, gdzie ma sens: przez własny status dokumentu w kolekcji oraz,
dla przebiegu konektora, przez jedną linię, którą `sync_completed` zapisuje po
zakończeniu całej próby. Błąd nadal trafia do tego, kto wgrał plik, albo do
administratorów organizacji, jeśli nie wgrał go nikt.

Jedyny wyjątek to tygodniowe i miesięczne raporty użycia konfigurowane na
agencie, opisane niżej: oba dzielą jedno, starsze ustawienie e-maila, więc
wyłączenie e-maila jednego raportu wyłącza też e-mail drugiego — wiersz w
aplikacji dla każdego z nich nadal przełącza się osobno.

W przeciwieństwie do wszystkiego powyżej, zdarzenia bezpieczeństwa i zmiany
konfiguracji nie da się wyłączyć na żadnym z kanałów. Trafiają do właścicieli i
administratorów tej konkretnej organizacji — nie do szerszej grupy odbiorców
`admins` powyżej, i nigdy do administratorów aplikacji wdrożenia, chyba że sama
akcja nie ma organizacji, której można by ją przypisać — wtedy trafia zamiast
tego do każdego administratora aplikacji. Nic z tego nie poszerza tego, co
dokumentuje ta strona: to ta sama skrzynka, do której trafiają alerty
konfigurowane na agencie powyżej, a reguła rezygnacji poniżej wciąż dotyczy
wszystkiego, co można wyłączyć.

Nie jest to jednak nieograniczone: każde jest ograniczone do dwudziestu
zapisów na minutę na aktora i typ zdarzenia, więc jedno konto wprowadzające
szybkie zmiany nie zaleje każdego administratora — wpis audytowy stojący za
każdym z nich i tak zostaje zapisany, na samym śladzie ([Audyt](#audit)),
niezależnie od tego, czy powiadomienie przetrwało limit.

Powyżej tego limitu skrzynka nie milknie. Miejsce reszty zajmuje jedno
powiadomienie na aktora na minutę, mówiące, że minuta była bardziej ruchliwa,
niż skrzynka jest w stanie wypisać, i że każde z tych zdarzeń jest na śladzie.
Ma to znaczenie, bo tych dwóch nie da się wyłączyć: aktor mógłby inaczej zużyć
przydział na dwadzieścia niegroźnych edycji, a potem zrobić tę jedną rzecz,
którą warto obserwować, i nic by o tym nie powiedziało. To powiadomienie nie
niesie licznika — liczenie oznaczałoby przepisywanie go przy każdym kolejnym
zdarzeniu, czyli dokładnie ten zalew, przed którym limit ma chronić.

Wiersz znika ze skrzynki dziewięćdziesiąt dni po tym, jak został zapisany,
jeśli jest _przeczytany_, i rok po tym niezależnie od tego, czy w ogóle został
otwarty — licząc zawsze od zapisania, nigdy od przeczytania, więc wiersz
otwarty dzień przed swoją górną granicą znika razem z każdym innym w tym
wieku. To zamiatanie w tle, a nie coś, co uruchamia człowiek. Zamiatanie
mailowe nie wyśle wiersza, który już przekroczył tę granicę, więc worker
wracający po długiej przerwie nie rozśle powiadomień w drodze do ich usunięcia.

[Odłożenie](console.md#the-bell) to co innego, nie to samo: człowiek
natychmiast wyjmuje wiersz z własnej listy, a sam wiersz zostaje zachowany,
dopóki nie sięgnie po niego to zamiatanie.

To, co przetrwa dłużej, zależy od tego, czego powiadomienie dotyczyło. Zdarzenie
bezpieczeństwa, zmiana konfiguracji i własne ogłoszenie administratora zaczynają
się od wpisu audytowego i ten wpis przeżywa wiersz, który pokazała skrzynka
([Audyt](#audit)). Wynik runu, rezultat ingestii i raport użycia nie piszą
własnego wpisu audytowego: zapisem są run, dokument i wydatek, które opisują, a
powiadomienie to tylko sposób, w jaki ktoś się o nich dowiedział — własne
wyliczone liczby raportu okresowego, które nie żyją nigdzie poza powiadomieniem,
są jedyną rzeczą, jaką wygasły wiersz zabiera ze sobą.

### Jeden wynik, zamykany raz { #one-outcome }

Oczekujące zatwierdzenie, nieudany przebieg i znalezisko obserwatora to rzeczy, na które ktoś musi
zareagować, więc każda jest **wynikiem**: jedną pozycją na osobę i przyczynę, niezależnie od liczby
miejsc, które o niej mówią (#2575). Karta nad czatem, z którego pochodzi, wiersz w Inboxie, push i
e-mail to dostarczenia tego jednego wyniku, a nie cztery pozycje.

Wynik potwierdza się, rozwiązuje lub wycisza raz, z karty w czacie albo z Inboxa, i każde miejsce za
tym podąża. Potwierdzenie oznacza go jako przeczytany i anuluje push oraz e-mail, które jeszcze czekają
na wysłanie; rozwiązanie i wyciszenie dodatkowo go czyszczą. Dostarczenie, które worker już trzyma, jest
sprawdzane ponownie tuż przed wysłaniem, więc to zamknięte w międzyczasie nie wychodzi.
`POST /outcomes/{id}/settle` przyjmuje akcję, a `GET /outcomes` zwraca własne wyniki wywołującego,
opcjonalnie dla jednego czatu.

Rozstrzygnięcie ostatniego oczekującego zatwierdzenia przebiegu zamyka jego wynik. Wyciszona przyczyna pozostaje wyciszona. Dla innych powiadomień rozwiązana lub potwierdzona przyczyna może otworzyć się ponownie, gdy wróci; powtórzone znalezisko obserwacji zachowuje swój stan.

Każde znalezisko obserwacji, także niepilne i bez powiadomienia, ma wspólną sprawę z wierszem w skrzynce i kartą w rozmowie źródłowej. **Załatwione** rozwiązuje tę sprawę; odrzucenie znaleziska ją wycisza. Obie akcje anulują oczekujące dostarczenia zewnętrzne. Potwierdzenie zatrzymuje powiadomienia i kolejne ogłoszenia w briefingu, ale pozostawia znalezisko do załatwienia w skrzynce z oznaczeniem **Przyjęte do wiadomości**. Usunięcie obserwacji rozwiązuje pozostałe sprawy przed usunięciem znalezisk. Decyzje dotyczą wyłącznie właściciela w tej samej organizacji.

Tylko jawne **Przywróć** odrzuconego znaleziska ponownie otwiera tę samą sprawę. Nie wysyła ponownie starych powiadomień. Migracja `0264_finding_outcome_state.py` łączy istniejące znaleziska ze sprawami, tworzy sprawy dla niepilnych znalezisk, zachowuje identyfikatory i wcześniejsze decyzje w skrzynce oraz anuluje nieaktualne oczekujące dostarczenia. Downgrade usuwa powiązanie, ale nie cofa decyzji ani wiadomości przyjętych już przez dostawcę; zachowaj kopię sprzed aktualizacji.

### Konfigurowane na agencie { #configured-on-the-agent }

To, kto słyszy o danym agencie, jest częścią speca agenta, pod
**Limits → Alerts**. Odbiorcy ustawiani dla całego wdrożenia czynili z
hałaśliwego agenta i z tego, którego nikomu nie wolno przegapić, jedno
ustawienie, więc jedynym sposobem na uciszenie pierwszego było ogłuchnięcie na
drugiego.

| Alert | Odpala się, gdy | Domyślni odbiorcy |
| --- | --- | --- |
| **Budget** | ten agent osiągnął swój własny limit miesięczny | administratorzy i właściciel agenta |
| **Approvals** | wywołanie narzędzia zaparkowało | ten, kto uruchomił run, plus administratorzy |
| **Usage** | tygodniowo i miesięcznie, ile ten agent wydał | wyłączone |

Log workflow ma własne alerty, ustawiane na jego stronie Logs, a nie w specyfikacji;
zob. [Alerty](workflows.md#log-alerts). Odpalają się, gdy pasujące wiersze reguły
osiągną jej próg w jej oknie, i trafiają do właściciela workflow, o ile reguła nie mówi
inaczej. Podlegają tym samym preferencjom powiadomień w aplikacji i e-maila co reszta tej sekcji, w
**Alerty z dziennika workflow** (Workflow log alerts).

Odbiorcy to lista ról, a nie adresów:

| Odbiorcy | Rozwiązują się do |
| --- | --- |
| `admins` | właściciele i administratorzy organizacji, **plus administratorzy aplikacji tego wdrożenia** |
| `owner` | właściciel agenta |
| `initiator` | ten, kto uruchomił run; nikt, gdy run rozpoczął harmonogram |
| `chosen` | dokładnie ci członkowie, którzy są przy nim wymienieni |

Role, a nie adresy, bo spec jest eksportowany do repozytorium klienta i przeżywa
wymienionych w nim ludzi: `admins` dalej oznacza właściwych ludzi po
reorganizacji i oznacza ich w tej organizacji, do której spec zostanie
zaimportowany. Wymieniony z nazwy członek, który odszedł, nie wnosi nic, zamiast
podnosić wyjątek — kolejka zatwierdzeń nie może zamilknąć dlatego, że jedno id
już się nie rozwiązuje.

### Alert linkuje tam, gdzie jest decyzja { #an-alert-links-to-where-the-decision-is }

**Mail o zatwierdzeniach otwiera kolejkę** — `/runs?tab=approvals`, zakładkę
Approvals w Aktywności, która jest jedyną powierzchnią niosącą Approve i Reject.
Kiedyś otwierał `/agents/{id}`, czyli Buildera: jedno zdanie prozy o wywołaniach
narzędzi trafiających do kolejki i żadnej kolejki. Więc ten jeden e-mail, którego
całym celem jest _ktoś musi zdecydować, teraz_, lądował o jedno wyszukiwanie od
decyzji, podczas gdy zaparkowany run starzał się w stronę
`ApprovalService.expire_stale` (#935). Ta zakładka nie miała żadnego URL-a,
dopóki #934 nie umieściło jej w `?tab=`.

Celowo **nie** nazywa runa przez `&run=`, choć alert takowy trzyma: kontrolki
decyzji są w wierszu kolejki, a poniżej `lg` skupiony run zastępuje listę — co
ukryłoby je przed czytelnikiem, który najpewniej jest na telefonie.

Mail budżetowy otwiera agenta i to jest dla niego właściwy cel: limit, o którym
raportuje, edytuje się właśnie tam.

### Alert o zatwierdzeniu to dwa e-maile { #the-approval-alert-is-two-emails }

Dla wywołania w [pokoju](console.md#rooms) platforma zawęża grono odbiorców do aktualnych członków pokoju. Dotyczy to również osoby, która zadała pytanie, oraz administratorów organizacji i wdrożenia. System ponownie sprawdza członkostwo przy wyświetlaniu skrzynki i przed wysyłką. Jeśli ktoś opuścił pokój, nie otrzyma powiadomienia ani fragmentów argumentów.

`approvals:decide` należy do `owner`, `admin` i `operator`. Domyślni odbiorcy
zaparkowanego wywołania obejmują tego, kto uruchomił run, a builder uruchamiający
własnego agenta z czatu jest zwyczajnym inicjatorem — więc alert rutynowo
docierał do kogoś, komu platforma by odmówiła. Dostawał **„waiting on your
approval”** z przyciskiem **Review the request**, klikał go, a Aktywność nie
rysowała żadnej zakładki Approvals: odmowa przybywała jako nieobecna zakładka, a
nie jako zdanie.

Dlatego odbiorcy są dzieleni według uprawnienia, a nie przycinani do niego:

| Odbiorca ma | Dostaje |
| --- | --- |
| `approvals:decide` | prośbę, z linkiem do kolejki, informacją, czyj to run, i - dla maksymalnie trzech wywołań - co każde robi, z fragmentami jego argumentów ([co jest cytowane](data-protection.md#outside-the-database)) |
| nic, ale jest osobą, dla której działa run, a wśród wywołań jest jej własne wywołanie platformy, które pyta za każdym razem, albo wywołanie przez jej własne konto MCP | prośbę, z tymi samymi szczegółami i linkiem do rozmowy, w której o nie poproszono, albo do jej Inboxa, gdy run nie powstał w żadnej rozmowie, dopóki to wywołanie czeka |
| cokolwiek mniej | _fakt_: run jest wstrzymany, a nie przewrócony, odpowiedzieć musi ktoś, kto może decydować o zatwierdzeniach, i nic się od niego nie wymaga. Podaje, co robi każde wywołanie, jego narzędzie i konto, nigdy argumenty ani to, czyj to run |

Przycięcie zamiast tego zostawiłoby jedyną osobę, która na pewno czeka na ten run
— osobę, która go uruchomiła — bez żadnej informacji o tym, dlaczego się
zatrzymał.

Osoba, dla której działa run, dostaje prośbę o swoje wywołanie platformy także
wtedy, gdy alert zatwierdzeń agenta jej nie obejmuje albo jest wyłączony: nikt
inny nie może go zatwierdzić. Bez `approvals:decide` jej Inbox i `GET /approvals`
pokazują takie wywołania - jej własne i nic więcej.

Drugi e-mail nie niesie **żadnego linku**, i to jest celowe, a nie
niedokończone. To, że `agents:view` jest uprawnieniem roli, nie czyni
pojedynczego agenta osiągalnym: dostęp do agenta jest rozstrzygany per zasób,
więc odbiorca z `chosen` bez grantu do prywatnego agenta dostałby drugie wezwanie
do działania, którego platforma odmawia — ta sama usterka w nowym miejscu. Od
tego czytelnika nic się nie wymaga, więc nic mu się nie oferuje. Nie twierdzi
też, że powiedziano komukolwiek innemu: odbiorcy złożeni z jednego niedecydenta
oznaczają, że do nikogo, kto może zdecydować, nie poszedł żaden mail, a zdanie
obiecujące co innego zostawiłoby go w oczekiwaniu na kogoś, kto nigdy się nie
dowiedział.

To, które role rozstrzygają, jest odczytywane z katalogu uprawnień, a nie
wypisane obok niego: rola zyskująca albo tracąca `approvals:decide` nie może
zostawić routingu w tyle, co jest tą samą usterką jeden poziom wyżej.

### Każdy link mówi, której organizacji dotyczy { #every-link-says-which-organization-it-is-about }

Konsola działa na tej organizacji, której czytelnik użył ostatnio: `apiClient`
stempluje `X-Organization-Id` z wyboru utrwalonego per przeglądarka. Kiedyś żaden
URL alertu go nie niósł, więc ktoś należący do dwóch organizacji, kto ostatnio
pracował w Globexie, otwierał alert o zatwierdzeniu dla runa w Acme i czytał
kolejkę **Globexa** — najpewniej pustą i czytającą się jako _nic nie czeka_ o
runie, który jest zaparkowany i starzeje się w stronę
`ApprovalService.expire_stale`. Linki do agentów myliły się ciszej: `/agents/{id}`
pod niewłaściwą organizacją to odmowa dla agenta, którego czytelnik naprawdę może
zobaczyć, o jedno przełączenie dalej.

Dlatego każdy link niesie `org=<id>`, budowany w jednym miejscu — w
`NotificationService._link`, które wybiera separator na podstawie ścieżki, bo
link do zatwierdzeń niesie już `?tab=approvals` — a nie w każdym z czterech
miejsc wywołania, a konsola przyjmuje go dokładnie tak, jak przyjmuje id w
`/orgs/{id}`: strona, która nazywa organizację, _jest_ tą organizacją. Przyjęcie
to efekt układu w `ActiveOrgGuard`, przed zresetowaniem cache'u tenanta i przed
własnymi zapytaniami strony, więc pierwsze żądanie, które strona wykonuje, niesie
już właściwego tenanta. Ścieżka bije parametr — link mówi, której organizacji
dotyczył alert, i nie może przenieść kogoś ze strony, na której właśnie stoi.

Czytelnik, który od tego czasu opuścił tę organizację, dostaje o tym informację,
zamiast być po cichu przeniesionym: odmowa nazywa link jako powód, bo ciche
przełączenie jest sposobem, w jaki strona innej organizacji staje się odpowiedzią
na alert. Nie może nazwać tej organizacji — czytelnik nie jest jej członkiem,
więc nie ma jej na jego liście.

### Dwie reguły, które nie podlegają negocjacji { #two-rules-that-are-not-negotiable }

**Osobista rezygnacja zawsze tylko odejmuje.** Własne przełączniki każdego
odbiorcy w **Settings → Notifications** są stosowane na końcu. Agent może
zdecydować, że administratorzy powinni o nim słyszeć; administrator dalej może
zdecydować, że nie chce maili budżetowych. Nic, co napisze autor agenta, nie
wciela nikogo do skrzynki odbiorczej.

**Limit organizacji ignoruje spec całkowicie.** To ograniczenie zatrzymuje
każdego agenta w organizacji, a autor agenta nie może go podnieść, więc jego
alert idzie do administratorów niezależnie od tego, o co prosi którykolwiek
agent. Agent nie może uciszyć ograniczenia, którego nie kontroluje.

### Cisza coś znaczy { #silence-is-meaningful }

Organizacja, która nic nie uruchomiła, nie dostaje raportu. Cotygodniowe
„0 runs, $0.00” to raport, który ludzie filtrują do folderu, a potem trafia tam
również ten, który miał znaczenie.

Liczba w tym raporcie to wydatki organizacji w danym oknie — ta sama arytmetyka,
którą egzekwuje się limit, z ingestią włącznie i ze zdelegowanymi runami
policzonymi raz. Raport, którego suma nie zgadza się z ograniczeniem
egzekwowanym przez platformę, jest gorszy niż brak raportu, bo obie liczby
wyglądają wiarygodnie. Runy i agenci są w nim liczeni tak samo jak na dashboardzie, więc
runy ewaluacji, runy zdelegowane i praca platformy są w kwocie, ale nie w liczbie runów.

Wysyłka nigdy nie blokuje i nigdy nie podnosi wyjątku do wołającego: run, który
już się skończył, nie może przewrócić się ponownie dlatego, że SMTP był
niedostępny.

## Płatna ewaluacja { #ai-assistance }

Ocenianie, generowanie przypadków i ulepszanie są jawnymi płatnymi działaniami. Model i instrukcje należą do datasetu: **Ocenianie** konfiguruje oceniającego, a **Ustawienia** generowanie i ulepszanie. Konsola pokazuje szacunek przed uruchomieniem płatnej pracy.

Nie ma organizacyjnego przełącznika wsparcia AI ani organizacyjnego nadpisania modelu oceniającego. Cena nie wybiera rzekomo silniejszego modelu. Automatycznie utworzony zestaw testowy zaczyna od modelu danego agenta; niezależnego oceniającego wybiera się jawnie na datasecie.

Nadal obowiązują uprawnienia osoby, poświadczenia modelu, budżety organizacji i limity runów. Każde wywołanie jest mierzone i zapisywane w Aktywności. Zadanie w kolejce zachowuje model oraz instrukcje z chwili startu; zmiany ustawień dotyczą kolejnych zadań. Historyczne wiersze pomocników pozostają dla atrybucji i egzekwowania budżetów.

## Pominięcia promocji { #promotion-overrides }

Środowisko [strzeżone przez suity ewaluacji](environments.md#guarding-a-promotion-with-evals)
przyjmuje wersję dopiero, gdy przejdą na niej. Promocja z ich pominięciem to
**pominięcie**: wymaga `promotions:override` - mają je owner i admin, a można je
dać roli własnej - od osoby zalogowanej jako ona sama, nie od klucza API ani
administratora, który się pod nią podszywa, oraz powodu o długości co najmniej
dziesięciu znaków. Trafia do [audit logu](#audit) jako
`agent.environment_promotion_overridden`, z powodem i wynikiem każdego
strażnika, widać je na wersji w historii, a właściciel każdego strażnika, który
nie przeszedł, dostaje wiadomość.

Zmiana listy strażników środowiska, przesunięcie przypięcia strażnika albo
osłabienie tego, co sprawdza strażnik, wymaga tego samego uprawnienia; każda z
tych zmian, a także ostrzejszy próg, jest zapisywana jako
`agent.environment_guards_changed`. Zmiana oceniania datasetu jest zapisywana
jako `dataset.scoring_changed`, z nazwami zmienionych części zamiast ich
treści, a utworzenie sędziego datasetu jako `dataset.judge_created`.

## Zgłoszone wiadomości { #reported-messages }

Każdy, kto może czytać czat, może zgłosić w nim wiadomość: odpowiedź agenta albo
wiadomość napisaną przez członka zespołu. Flaga pod wiadomością otwiera krótki
formularz z powodem (obraźliwe, nękanie, szkodliwe lub niebezpieczne, spam, coś
innego) i opcjonalną notatką. Wiadomość członka zespołu można zgłosić z
zaznaczonym **Zablokuj**. Nie da się zgłosić własnych wiadomości ani wiadomości
systemowych.

- **Kto decyduje.** Każdy, czyja rola ma `members:manage`, dostaje powiadomienie
  `content_reported`. Powiadomienie podaje zgłaszającego, powód i to, czy autor
  został zablokowany. Nigdy nie cytuje wiadomości, a zgłoszona osoba nie dostaje
  informacji. Zgłoszenia są w **Członkowie → Zgłoszenia**, z filtrem statusu.
- **Odrzuć albo usuń.** **Odrzuć** zostawia wiadomość i zamyka zgłoszenie.
  **Usuń wiadomość** usuwa ją z czatu u wszystkich i zamyka każde otwarte
  zgłoszenie jej dotyczące. Wiadomości, której run jeszcze trwa, nie da się
  usunąć, dopóki run się nie skończy. Zgłoszenie zachowuje pierwsze 500 znaków
  wiadomości, więc decyzję da się sprawdzić także po usunięciu.
- **Blokowanie.** Blokada należy do jednej osoby w jednej organizacji.
  Wiadomości zablokowanego członka zwijają się do jednej linii u osoby, która go
  zablokowała. Ta osoba nadal może otworzyć każdą z nich, a zablokowany członek
  nie dostaje informacji. Blokady są w **Ustawienia → Konto i bezpieczeństwo →
  Zablokowane osoby**, każda z przyciskiem **Odblokuj**.
- **Audyt.** `content.reported`, `content.report_dismissed` i `content.removed`
  trafiają do logu audytu. Każde zgłoszenie odrywa moderatorów od pracy, więc
  jedna osoba może domyślnie złożyć 10 na godzinę. Limit wyznacza
  `RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR`, ten sam co dla próśb o
  udostępnienie strony.

## Audyt { #audit }

Przy decyzji dotyczącej pokoju audyt organizacji zapisuje identyfikatory narzędzia i runu oraz wynik decyzji. Argumenty narzędzia i notatka osoby decydującej mogą zawierać cytaty z pokoju, więc audyt je pomija. Dotyczy to również wygasłych próśb i eksportu audytu.

Działania, które zmieniają dostęp albo wydają pieniądze, są zapisywane z aktorem,
a kontekst bez podmiotu **podnosi wyjątek**, zamiast pozwolić temu brakowi
podróżować dalej. Więc wpis, który nikogo nie nazywa, oznacza dokładnie dwie
rzeczy, a `action` mówi którą: przemiatanie wygasających zatwierdzeń albo komendę
operatora w powłoce wdrożenia.

Powiązanie poświadczenia z kolekcją jest jednym z tych działań. Wpisy
`sync_source` zapisują tworzenie, klonowanie, przekierowywanie i usuwanie źródła,
bo ten wiersz rozstrzyga, kto ostatecznie może czytać to, co źródło wciąga
([Przetwarzanie plików](file-processing.md#who-ends-up-able-to-read-what-a-source-ingested)).

Uprzywilejowany **odczyt masowy** też jest zapisywany. Każdy eksport do CSV
zapisuje wpis `runs.export`, `approvals.export` albo `spend.export` nazywający
okno i liczbę wierszy — to, kto zabrał całą tabelę z ekranu, jest pytaniem tanim
do odpowiedzenia teraz i niemożliwym do odtworzenia później.

Ten zapis dzieli transakcję działającego żądania, więc zawodzi na zamknięcie:
wpis, którego nie da się zapisać, wycofuje działanie, które opisuje, zamiast
pozwolić uprzywilejowanej mutacji wylądować bez audytu.

Czytanie go bramkuje `audit:read`. Obejście przez administratora aplikacji jest
dokładnie tym, co ten ślad ma rozliczać.

**To, co dzieje się z kontem, jest zapisywane przy koncie.** Te wpisy nie mają
organizacji i trafiają do łańcucha całego wdrożenia:
- logowanie, z tym, jak przebiegło i z jakiego adresu przyszło;
- wylogowanie jednej sesji albo wszystkich oraz ponownie użyty refresh token;
- zmiana albo reset hasła oraz potwierdzenie adresu e-mail;
- zmiana adresu, o którą poproszono, anulowana i wykonana;
- pokazany kod parowania i sparowane urządzenie;
- odwołanie wszystkiego, co działa w imieniu osoby;
- połączenie albo odłączenie konta czatu oraz dodanie, zmiana albo usunięcie osobistego połączenia MCP.

Osoba czyta własne w Ustawieniach → Konto (`GET /users/me/security-activity`), z
adresem każdego logowania. Właściciele organizacji czytają wpisy jej obecnych
członków w rozwijanej sekcji aktywności kont w zakładce **Bezpieczeństwo** organizacji (`GET /audit/member-accounts`). Bramkuje to
`org:delete`, bo żadna inna rola go nie ma. Właściciel widzi akcję, czas i sposób od chwili dołączenia członka,
nigdy szczegółów wpisu ani adresu logowania. Nieudane logowanie nie jest zapisywane:
odpowiada na nie limit prób.

Ślad pilnuje też własnej spójności. Każdy wpis dołącza do łańcucha skrótów
prowadzonego per organizacja — niesie skrót swojej własnej treści z wplecionym
skrótem poprzedniego wpisu — więc edycja, zmiana kolejności lub wstawienie wpisu,
albo usunięcie jednego ze środka, rozjeżdża każdy skrót po nim.

`agenticos cmd audit-verify` przechodzi każdy łańcuch, przelicza skróty i wskazuje
pierwszy wpis, który już się nie zgadza; bez argumentu sprawdza każdy łańcuch, w
tym ten obejmujący całe wdrożenie, który trzyma działania bez organizacji — zmianę
ustawień wdrożenia, impersonację, zarządzanie użytkownikami przez administratora
aplikacji — i kończy się kodem niezerowym, jeśli którykolwiek łańcuch zawiedzie. To
**wykrywanie, nie zapobieganie** — operator z dostępem do bazy wciąż może przepisać
wiersz i przeliczyć każdy skrót po nim — więc czysty przebieg jest dowodem braku
manipulacji przez kogoś, kto nie przekuł łańcucha na nowo, a nie dowodem, że
wiersze są niezmienne.

Dwóch usunięć łańcuch nie wychwyci sam z siebie, bo pozostałe wiersze zostają
wewnętrznie spójne: odcięcia najnowszych wpisów z łańcucha oraz usunięcia całego
łańcucha organizacji. Te wychwytuje **checkpoint** — wskaźnik najwyższego stanu per
organizacja, który `record_audit` posuwa naprzód przy każdym wpisie, pod triggerem
bazy odmawiającym cofnięcia go lub usunięcia. `audit-verify` flaguje łańcuch,
którego głowa jest poniżej checkpointu, albo checkpoint, którego łańcuch zniknął.

Warto precyzyjnie powiedzieć, co ten trigger obejmuje, bo łatwo przeczytać w nim
więcej. Zamyka zwykłą ścieżkę zapisu — administratora aplikacji działającego przez
produkt oraz błąd w tym kodzie — czyli model zagrożeń, pod który ten ślad jest
pisany.

Nie jest kontrolą przeciwko komuś, kto ma poświadczenia samej bazy. Aplikacja i jej
migracje łączą się tą samą rolą, a ta rola jest właścicielem tabeli checkpointów:
może zdjąć trigger, a `TRUNCATE` opróżnia tabelę, w ogóle nie odpalając triggera
wierszowego. Superużytkownik może jedno i drugie. Domknięcie tego wymaga wskaźnika
trzymanego tam, gdzie role tej bazy nie sięgają — w magazynie tylko-do-dopisywania
albo z blokadą obiektów poza nią — co pozostaje planowanym działaniem następczym.

Dwa audytowane zapisy dla jednej organizacji nie mogą rozwidlić łańcucha: każdy
dopisuje pod blokadą per organizacja, więc szeregują się w jedną linię, zamiast
oba przedłużać tę samą głowę.

Działanie wykonane w ramach **impersonacji** nazywa obu. Gdy administrator
aplikacji działa jako inne konto, token dostępu niesie administratora w
roszczeniu `act`; każdy wpis zapisany przez to żądanie trzyma w `actor_user_id`
konto, jako które się działa, i dokłada `impersonator_user_id` — administratora
stojącego za tym. Więc „kto przeczytał rozmowę tego klienta” rozwiązuje się do
osoby nawet wtedy, gdy działanie zostało zapisane jako własne działanie klienta.
Przy zwykłym żądaniu, gdzie nikt nie działa jako ktoś inny, pole jest nullem i
nic nie jest uzupełniane wstecz: tego, czy przeszłe działanie odbyło się w ramach
impersonacji, nie da się wiedzieć po fakcie, a wymyślenie odpowiedzi byłoby
fałszywym oskarżeniem, a nie brakiem.

Sama impersonacja jest zapisywana z obu stron. `admin.user.impersonate` nazywa
konto, wiersz sesji, którym ta impersonacja jest, i moment jej wygaśnięcia;
`admin.user.impersonation_ended` nazywa tę samą sesję, gdy administrator ją
kończy, z administratorem jako aktorem. Wygaśnięcie nie zapisuje nic, bo nikt nie
działał — i tak samo nic nie zapisuje osoba wylogowująca się wszędzie, co kończy
impersonację przez `DELETE /sessions` tak, jak kończy każdą inną sesję. To, czy
ta osoba zostaje _poinformowana_, jest ustawieniem wdrożenia
`notify_impersonated_users` ([Wdrożenie](deployment.md#acting-as-another-account));
gdy jest wyłączone, co jest wartością domyślną, ten ślad jest jedynym zapisem.

Impersonacja nie może **powiązać zewnętrznej tożsamości** z kontem, jako które
działa. Potwierdzenie połączenia konta czatu i dokończenie OAuth integracji
przypinają tożsamość do tego, kim jest żądanie, a pod impersonacją jest to konto
docelowe — więc własne konto Telegram administratora albo jego grant OAuth
przypięłyby się do cudzego konta i przeżyły godzinę, do której impersonacja jest
ograniczona. Oba zostają odrzucone kodem 403 w trakcie impersonacji, bo
administrator naprawiający połączenie członka nie jest przepływem, który ta
platforma ma. Członek łączy własne konta, jako on sam.

Granicą jest dowolne poświadczenie przypięte do członka, a nie tylko tożsamość:
poza kontem czatu i grantem OAuth powyżej odrzucany jest też token bearer wpisany
w połączenie członka. Taki token nie jest własną tożsamością administratora, ale
zapieczętowany w zakresie vault członka mówi jako konto, do którego należy, dla
każdego z agentów tego członka, przeżywa godzinę, do której impersonacja jest
ograniczona, i stoi zapisany na członka. Tym, co administrator dalej robi w
imieniu członka, jest konfiguracja, która nie przechowuje żadnego sekretu —
nazwa, URL, lista dozwolonych narzędzi — oraz wyczyszczenie przechowywanego
tokena, które niczego nie zachowuje.

Współdzielone połączenie **organizacji** działa tak samo, choć z założenia wpisuje
je administrator: token bearer wpisany do niego pod impersonacją też zostaje
odrzucony, bo zapieczętowany w zakresie vault organizacji mówi jako własne konto
administratora dla każdego agenta, którego organizacja powiąże, poza godzinę, w
której impersonacja się kończy. Utworzenie połączenia organizacji już wcześniej
zapisywało administratora za nim; aktualizacja nie zapisywała niczego, więc token
rotowany na istniejące połączenie zostawia teraz ten sam ślad (#1521).

## Retencja { #retention }

Do #1420 nic nie było usuwane według harmonogramu. Rozmowy, ich pliki, wiersze
runów i manifesty, workspace'y, pamięć agentów, wgrane dokumenty i wpisy
audytowe żyły, dopóki ktoś nie usunął organizacji. To problem ochrony danych w
jedną stronę i — dla audytu — problem zgodności w drugą: HIPAA §164.316(b)(2)
chce trzymać zapis audytowy sześć lat, a RODO chce minimalizować całą resztę.
Dlatego okres jest **na klasę** i oba obowiązki dostają swoje ustawienie.

Ustawisz to w **Organizacje → workspace → Członkowie → Retencja**, za bramką
`org:settings`. Sweep chodzi raz dziennie i **usuwa twardo**: polityka, która
zostawiałaby wiersze, nie byłaby polityką.

Dane [Virtual Tables](virtual-tables.md#limits-and-retention) wchodzą do tego samego sweepa,
z okresami całego wdrożenia, których nie ustawia żadna organizacja: receipts idempotencji
po 24 godzinach, wysłane wiersze outbox po 3 dniach i history rekordu po 365 dniach, co
usuwa też history usuniętego rekordu. Wpis, który zapisuje, nazywa `table_receipts`,
`table_outbox` lub `table_history` i liczbę.

Trzy własne liczby wdrożenia — `retention_defaults`, `retention_max_days` i
`audit_retention_floor_days` — to pola ustawień wdrożenia, zapisywane przez app
admina przez `PATCH /admin/deployment-settings` jak każde inne ustawienie tam.
Formularza w konsoli dla nich jeszcze nie ma; strona organizacji jest miejscem,
gdzie ustawia się okresy per tenant.

### Klasy { #the-classes }

| Klasa | Co odchodzi razem z nią | Liczone od |
| --- | --- | --- |
| Rozmowy | Wiadomości, wywołania narzędzi, pliki i media odciążone z historii przez capability `media`; zablokowana partia pomija rozmowy z niezakończonymi runami, a trwałe zadanie usunięcia plików zatwierdza się razem z usunięciem wierszy | Ostatniej aktywności wątku, więc ten, do którego ktoś wraca, nie jest stary |
| Runy | Wiersz runu, jego manifest i jego zatwierdzenia narzędzi | Startu runu |
| Workspace'y | Zapis platformy o plikach agenta. Dla backendu `state` wiersz _jest_ magazynem; pliki backendu sandboxowego sprząta własny TTL sandboxa. Pliki projektu zostają, dopóki jest projekt | Ostatniego użycia |
| Aplikacje | [Opublikowana strona](artifacts.md), wszystkie wersje, granty i publiczny link; usunięcie plików trafia do kolejki w tej samej transakcji | Ostatniej publikacji, więc raport, który harmonogram publikuje ponownie, nie jest stary |
| Pamięć | Pliki pamięci agenta | Ostatniego zapisu, bo notatka jest pisana raz, a czytana miesiącami |
| Wgrane dokumenty | Wiersz, jego wektory i wgrany plik | Momentu wgrania |
| Audyt | Wpisy na ścieżce audytowej tej organizacji | Momentu zapisania wpisu |

**Dokument wciąż ingestowany też nie jest zamiatany.** Trzyma go worker, a
zabranie jego wiersza i wgranego oryginału spod ingestii, która potem zapisze
wektory, zostawia przeszukiwalną treść, której żaden późniejszy sweep nie nazwie.
Wycofywane są tylko wiersze zakończone i błędne.

**Dokument zsynchronizowany przez konektor nie jest zamiatany.** Jego czas życia
należy do źródła, które go tam umieściło: usunięcie go tutaj skasowałoby wiersz,
który kolejny sync `new_only` odtworzy z tego samego niezmienionego pliku,
paląc spend na embeddingi na nic. Zamiatane jest to, co ktoś wgrał, a czego
czasu życia nic innego nie posiada.

### Który numer wygrywa { #which-number-wins }

Trzy warstwy, rozstrzygane w `app/core/retention.py` i nigdzie indziej:

1. **Domyślna wartość wdrożenia**, dla organizacji, która nic nie powiedziała.
   Brak znaczy na zawsze — platforma, która po aktualizacji zaczęłaby usuwać
   historię istniejącej instalacji, byłaby platformą, której nikt nie zaufałby
   przy kolejnej aktualizacji.
2. **Własny okres organizacji**, krótszy albo dłuższy.
3. **Sufit wdrożenia**: nic z tej klasy nie żyje tu dłużej niż N dni, i
   organizacja nie może go podnieść.

Audyt działa odwrotnie. Wdrożenie ustawia **podłogę** — najkrócej, jak wpis może
żyć, sześć lat, dopóki operator tego nie zmieni — a organizacja może ją wydłużyć
i nigdy skrócić. **Audytu nic jeszcze nie zamiata**: okres się rozstrzyga i jest
raportowany, a organizacja jest trzymana przy podłodze, ale żaden wpis nie jest
usuwany, bo łańcuch haszy i jego append-only checkpoint stoją na tym, że wpisy
nigdzie nie idą, a gołe usunięcie sprawia, że `audit-verify` raportuje wycofanie
jako manipulację. Wycofanie łańcucha z jednoczesnym udowodnieniem, że reszta jest
nienaruszona, to mechanizm, którego tu jeszcze nie ma — więc podłoga obowiązuje, a
sweep zostawia audyt w spokoju.

Sufit dalej obowiązuje audyt tam, gdzie oba nie są sprzeczne. Tam, gdzie są,
wygrywa podłoga, a sprzeczność jest raportowana. Ścieżka, którą administrator może skrócić, nie jest ścieżką,
więc okres poniżej podłogi jest **odrzucany**, a nie po cichu do niej podnoszony:
trzymanie wpisów dłużej, niż mówi liczba na ekranie, to własny rodzaj błędu.

Podłoga powyżej sufitu to sprzeczność i jest raportowana, a nie rozstrzygana.
Strona ustawień nazywa klasę; administrator decyduje, która obowiązuje. Wybranie
jednej zostawiłoby wdrożenie zachowujące się inaczej niż jego własna strona
ustawień.

### Co przeżywa czystkę { #what-survives-a-purge }

**Rachunek.** Spend miesiąca to suma po `agent_runs`, więc twarde usunięcie ich
zrzuciłoby miesięczny wynik organizacji do zera wraz z mijającym oknem, a limit
mierzony na tej liczbie przestałby obowiązywać do końca miesiąca. Sweep czyta,
ile kosztowały wygasające runy, zanim je usunie, i trzyma sumę na organizację na
miesiąc w `purged_run_spend` — liczbę i licznik, bez agenta, bez modelu, bez
czyjegokolwiek nazwiska. `app/services/spend.py` dodaje to do sumy na żywo i to
jedyne miejsce, w którym te dwie rzeczy się spotykają.

**Ślad samego sweepa.** Jeden wpis na organizację na sweep, nazywający klasę i
licznik, i nic więcej: wpis audytowy cytujący to, co usunął, trzymałby treść
dłużej niż retencja, która ją usunęła.

### Kiedy się nie uda { #when-it-fails }

Per klasa, nie per sweep. Niedostępny vector store nie może zatrzymać usuwania
rozmów, więc każda klasa jest próbowana, jej błąd logowany i nazwany we wpisie
audytowym, a sweep idzie dalej. Kolejny przebieg ponawia, bo partia, która nic
nie usunęła, po prostu wraca.

Usuwanie idzie partiami po 500, do czterdziestu przebiegów na klasę na sweep.
Organizacja, która po dwóch latach ustawia dziewięćdziesiąt dni, odrabia zaległość
przez kilka dni, a nie w jednym sweepie trzymającym locka przez godzinę z całą
resztą cyklicznych flowów w kolejce za nim.

Każda klasa ma własny savepoint: błąd SQL wycofuje jej zmiany i zadania
usunięcia plików, nie blokując kolejnych klas. Trwałe zadania usuwają pliki po
zatwierdzeniu usunięcia wierszy; błędy magazynu i ponowienia są widoczne na stronie
Background jobs. Wycofanie usunięcia pozostawia pliki nienaruszone.

### Czego to nie sięga { #what-this-does-not-reach }

- **Backupów.** Czystka usuwa wiersze i pliki z żywego wdrożenia. To, co trzyma
  twój harmonogram backupów, wygaszasz sam, a restore przywróci to, co było w
  snapshotcie.
- **Tego, co wysłałeś gdzie indziej.** Logi wysłane do zewnętrznego kolektora,
  trace'y w hostowanym projekcie observability i cokolwiek trzyma dostawca
  modelu rządzą się własnymi ustawieniami tych usług, nie tym.
- **Kontroli per wpis pamięci**, czyli [#1594](https://github.com/vstorm-co/agenticos/issues/1594),
  ani usunięcia jednej osoby w całej organizacji, czyli
  [#1421](https://github.com/vstorm-co/agenticos/issues/1421). Ta strona jest o
  wieku; tamte są o podmiocie.

## Czego nic z tego nie obejmuje { #what-none-of-this-covers }

Warto to powiedzieć, bo strona o governance sugeruje coś innego:

- **Brak ograniczania tempa per agent.** Ograniczenia, które istnieją, siedzą na
  powierzchniach publicznych — widget embeda mierzy wiadomości per odwiedzający,
  bot kanału mierzy każdego nadawcę ([Kanały](channels.md)) — a nie na wdrożeniu:
  nie ma budżetu żądań per agent, a własne route'y konsoli nie są mierzone.
- **Brak filtrowania treści.** To, co mówi agent, jest tym, co powiedział model.
- **Brak kontroli ruchu wychodzącego dla MCP.** Do powiązanego serwera sięga się
  po sieci z workera; ograniczanie tego, dokąd może on sięgnąć, jest konfiguracją
  wdrożenia, a nie ustawieniem tutaj.

## Podsumowanie { #recap }

- **Dwa limity, i nie da się ich zwinąć w jeden.** Budżet ogranicza pieniądze;
  limit kroków ogranicza pętlę, która jest tania w przeliczeniu na wywołanie i
  nigdy się nie kończy.
- Budżet jest sprawdzany **przed** każdym żądaniem do modelu, a nieudany run i
  tak zapisuje, ile wydał.
- Limit jest pułapem na **zacommitowane** wydatki. Równoległe runy nie widzą się
  nawzajem, więc ścisły limit oznacza jedną kolejkę.
- **Zatwierdzenie jest rozstrzygane raz**, a druga decyzja na rozstrzygniętym
  zatwierdzeniu zostaje odrzucona.
- Czytanie runa jest **autoryzowane, nie własnościowe** — `runs:view` czyta run
  współpracownika, a run innego tenanta czyta się jako nieobecny.
- **Cisza coś znaczy.** Alert, który nie przyszedł, oznacza, że dana rzecz się
  nie wydarzyła, co jest prawdą tylko dlatego, że nic tutaj nie działa w trybie
  „w miarę możliwości”.
- **Promocja z pominięciem evali to pominięcie** - z powodem, własnym
  uprawnieniem i zapisem na wersji.

## Materiały { #reference }

- [Koncepcje](concepts.md) — spec, wersja, ekspozycja, run.
- [Uprawnienia](permissions.md) — kto może cokolwiek z tego ustawić.
- [Konfiguracja](configuration.md) — ustawienia na poziomie wdrożenia.

## Automatyczne wstrzymanie po kolejnych błędach { #routine-health }

Rutyny i obserwacje domyślnie wstrzymują się po **trzech kolejnych nieudanych sprawdzeniach**. W formularzu rutyny ustaw limit od 1 do 20 lub wyłącz ten limit. Liczą się błędy dostawcy i wykonania, nieprawidłowe odczyty obserwacji oraz niedostępne źródła. Oczekiwanie na zgodę, komputer offline, błędy dostarczenia i zatrzymania przez budżet nie zwiększają licznika: sprawdzenie odrzucone przez budżet czeka na następne i ani nie wydłuża serii, ani jej nie zeruje. Puste, ale poprawnie zweryfikowane sprawdzenie zeruje serię. Inne blokady uprawnień i budżetu obowiązują także po wyłączeniu tego limitu.

Każda aktywacja ma jeden trwały zapis stanu. Ponowienia nie zwiększają licznika, a opóźnione zakończenia są oceniane według kolejności aktywacji. Automatyczne wstrzymanie zatrzymuje przyszłe aktywacje; trwające żądanie do modelu może się zakończyć.

Istniejąca sprawa właściciela zapisuje wstrzymanie, a powiadomienie korzysta ze wspólnych preferencji i wybranych tras. Niepotwierdzona sprawa otrzymuje jedno zawiadomienie o wstrzymaniu, zastępujące wcześniejszy wpis w Inboxie. Wznowienie lub zmiana polityki unieważnia oczekujące zawiadomienia o wstrzymaniu. Potwierdzenie sprawy nie zeruje stanu wykonania ani nie wznawia rutyny. Po naprawieniu problemu jawnie wznów rutynę, aby rozpocząć nowe liczenie. Zmiana limitu błędów również rozpoczyna nowe liczenie.

Lista pokazuje automatyczne wstrzymanie i liczbę błędów. Metadane zachowują najwyżej 50 obserwacji na rutynę, bez treści źródeł i błędów dostawców. Trafiają do ograniczonego rozmiarem eksportu danych właściciela i są usuwane kaskadowo z właścicielem lub rutyną. Migracja `0275_routine_health.py` włącza domyślny limit także dla istniejących rutyn: aktualizuj API i workery razem. Wycofanie migracji usuwa metadane i politykę, zachowując wstrzymanie rutyny.

## Zatwierdzone źródła rutyn { #routine-sources }

[Przegląd dostępu](#routine-access) rutyny zapisuje źródła, do których może ona sięgać, jako pułap. W trybie `reviewed`, domyślnym, rutyna jest blokowana z komunikatem **Sprawdź dostęp** i żaden run się nie zaczyna, gdy:

- źródło wychodzi poza pułap: nowe konto, nowe narzędzie MCP, nowa capability, nowy lub zmieniony skill albo plik kontekstu, nowy delegat lub zdalny agent;
- zmienia się powiązanie capability lub serwera MCP w czymkolwiek poza ustawieniami zatwierdzania: jego konfiguracja, nazwy lub opisy narzędzi, dozwolone narzędzia;
- zmienia się zakres rutyny (działanie jako twórca, środowisko, pin wersji, źródło zdarzeń, dostarczanie) albo jej prompt;
- konto MCP zostaje ponownie połączone jako inne konto;
- źródło wymagane przez rutynę jest niedostępne: źródło zdarzeń, serwer platformy bez **Uruchamiaj jako ja** lub poświadczenie terminala.

Usunięte źródła, narzędzia MCP, capabilities lub powiązania przechodzą bez przeglądu, podobnie jak zmiana instrukcji agenta, modelu i innych pól, które do niczego nie sięgają. Przegląd odświeża się w granicach pułapu. Przechodzi też konto MCP ponownie połączone jako to samo konto: e-mail konta połączenia musi być znany i niezmieniony, inaczej liczy się jako inne konto. Niedostępne źródło opcjonalne nie blokuje rutyny; run odbywa się bez niego. Sama publikacja współdzielonego agenta nie rozszerza stałych uprawnień osoby. Wymagane wejścia zdarzeń, tożsamość, uprawnienia do zasobów, budżety i obowiązkowe zatwierdzenia nadal obowiązują.

Przechodzi też zmiana ustawień zatwierdzania powiązania, ostrzejsza lub łagodniejsza: bramka zatwierdzeń egzekwuje je przy każdym wywołaniu, a rutyna nigdy nie zwalnia zatwierdzenia, więc nie dają nic nowego do przejrzenia. Przegląd zapisany przed tą zasadą zablokuje się na takiej zmianie raz, do ponownego zapisania.

Wyłączona capability i to, do czego sięga tylko ona - skille przy wyłączonej **Skille** (Skills), pliki kontekstu przy wyłączonej **Context**, kolekcje przy wyłączonej **Knowledge**, delegaci i zdalni agenci przy wyłączonej **Subagenci** (Subagents) - nie są źródłami: żaden run do nich nie sięga, więc przegląd ich nie wymienia, usunięcie któregoś nie blokuje rutyny, a edycja takiego skilla lub pliku kontekstu nie wymaga nowego przeglądu. Włączenie capability to nowe źródło i wymaga przeglądu.

Zmiana przypiętej wersji delegata wymaga przeglądu, także gdy jego publikacja zmienia tylko model.

Rutyna, która [ufa swojemu agentowi](#routine-access), zamiast tego podąża za źródłami organizacji używanymi przez agenta, zgłasza ich przyrost i nadal przegląda osobiste konta twórcy, konta terminala i tożsamość na platformie. Powyższe zasady dotyczące zakresu i promptu obowiązują także ją.

Każde dopuszczone wykonanie zachowuje własny zapis źródeł i kont. Zaparkowane wykonanie nie może przejąć późniejszego konta, autoryzacji ani przeglądu. Własność źródeł, cofnięcie dostępu i listy dozwolonych narzędzi są sprawdzane ponownie przed wywołaniem. Brak opcjonalnych narzędzi jest zgłaszany, a nie uznawany za udaną pracę.

Migracja `0416_routine_access_review.py` przekształca każdą istniejącą rutynę na miejscu, więc żadna nie zyskuje uprawnień i żadna się nie zatrzymuje. Rutyna, która uruchamiała narzędzia tak, jak pozwala agent (**Uruchamiaj dozwolone narzędzia automatycznie** albo brak wyboru zatwierdzania przy **Ustawieniach agenta**), nadal tak działa, łącznie z delegatami, bez kontroli uprawnień, aż twórca ponownie zapisze przegląd; od tej chwili obowiązują powyższe zasady. Jej dialog to mówi i pokazuje ustawienia, które zastosuje zapis.

Zgody na pojedyncze narzędzia związane z zatwierdzoną wersją stają się **Najpierw pytaj**, bo migracja nie może zweryfikować odcisków, dla których je udzielono; twórca przegląda je ponownie, aby te narzędzia działały bez pytania. **Pytaj przed działaniami** nie zachowuje żadnej. Zaparkowane runy są przekształcane, aby mogły zostać wznowione.

Przekształcony przegląd nie wykrywa zmiany promptu, dopóki nie zostanie ponownie zapisany. Downgrade przywraca stare kolumny: rutyny działające tak, jak pozwala agent, wracają do tego, a każda inna rutyna znowu pyta przed narzędziami, które coś zmieniają.

Uruchomienia rutyny z budżetem współdzielą klucz współbieżności kolejki, aby równoczesne zdarzenia nie dopuszczały wielu wywołań modelu na podstawie tego samego zakończonego wydatku. Ekstrakcja pamięci również jest wykonywana kolejno dla roli konserwacji organizacji. Każde zadanie ponownie sprawdza budżet; jedno dopuszczone wywołanie nadal może zakończyć się ponad limitem.

Alerty o wstrzymanych zadaniach całego wdrożenia zachowują zwykły stan odczytu i odrzucenia powiadomienia; nie są przedstawiane jako sprawy organizacji.

### Rutyny, rozmowy robocze i Inbox { #routines-working-conversations-and-inbox }

**Rutyny** (Routines) pokazuje wspólnie zadania czasowe, zdarzeniowe i gotowe warianty
monitorowania w trybie odczytu. Trigger określa, _kiedy_ uruchomić rutynę;
wariant monitorujący ogranicza, _co_ może zrobić. Jedna odpowiedzialność powinna
mieć jedną rutynę, bez dublowania obserwacji i zadania czasowego dla tej samej poczty.

Ustalenia trafiają do Inboxu wyłącznie przez narzędzie MCP AgenticOS `publish_inbox_finding`. Każda rutyna i monitor dostają je automatycznie, również bez powiązania platformy. Niejawny klucz raportowania nie ma ogólnych uprawnień platformy: jest przypisany do jednego aktywnego przebiegu i publikuje tylko dla właściciela rutyny. Nie może wskazać innego odbiorcy, czytać prywatnego Inboxu ani administrować organizacją. Każdy zapis sprawdza członkostwo, zgodę na źródła, wstrzymanie i wygaśnięcie. Monitor musi najpierw poprawnie odczytać źródło; nierozwiązany błąd odczytu blokuje publikację. Pilność respektuje ustawienie właściciela monitora.

Agent podaje stałe identyfikatory elementu i rewizji, kontekst oraz pełny zamówiony szkic. Niezmieniona rewizja nie tworzy kolejnej karty; nowa aktualizuje tę samą rozmowę roboczą i otwiera sprawę ponownie, a wyciszenie nadal obowiązuje. Przebieg publikuje najwyżej osiem ustaleń. Odpowiedź końcowa zostaje w logu lub jawnie wybranym czacie; nie jest parsowana na karty Inboxu. Stare pole `result_mode` pozostaje odczytywalne, lecz nie wybiera już automatycznego dostarczania strukturalnego. Gdy nie ma zmian, nie publikuj karty, chyba że monitor ma raportować każde sprawdzenie.

Jeśli zarchiwizujesz rozmowę roboczą ustalenia, jego następna rewizja otworzy nową. Gdy ustalenia nie da się zapisać, monitor wbudowanego konta przy następnym sprawdzeniu czyta te same wiadomości jeszcze raz. Jeśli zapis znów zostanie odrzucony, monitor idzie dalej, żeby nie wstrzymywać nowszych wiadomości, i prosi właściciela o sprawdzenie źródła. Monitor połączenia MCP nie pamięta miejsca, do którego mógłby wrócić, więc powiadamia właściciela od razu.

Ustalenie jest zatwierdzane w bazie przy wywołaniu MCP. Późniejszy błąd przebiegu nie usuwa już opublikowanej karty; nieudana próba pozostaje widoczna, a ponowienia deduplikują rewizje źródeł.

Nowe rutyny domyślnie mają **jedną wspólną historię tylko do odczytu** (`chat_mode=shared`). Opcja **nowego prywatnego chatu dla każdego uruchomienia** (`chat_mode=per_run`) zachowuje cały przebieg i narzędzia w osobnej edytowalnej rozmowie. Kolejne wiadomości nie edytują rutyny ani nie stają się historią następnego wykonania; skonfigurowana pamięć nadal obowiązuje. Chat pojawia się w panelu bocznym rozmów.

Wybierz **wspólną historię** (`chat_mode=shared`), aby dopisywać wykonania do jednego systemowego chatu tylko do odczytu. Twórca widzi go w panelu bocznym, jeśli ma `runs:view` i aktualny dostęp do agenta; dostęp do logów projektu nadal wynika z uprawnień do projektu. Twórca może zrobić fork odpowiedzi do prywatnego chatu. Nowe wykonania nie odczytują automatycznie poprzednich wiadomości logu; ciągłość zapewniają pamięć i jawny odczyt źródeł.

Migracja `0351_routine_chat_modes.py` mapuje dostarczanie do głównego lub wskazanego chatu na osobne chaty wykonania, a sam log i dawny tryb Inbox na wspólną historię. Zachowuje rozmowy, harmonogramy, pauzy, budżety oraz zgody na źródła i narzędzia. Istniejące logi stają się tylko do odczytu; wcześniej dopuszczone wykonania bez zapisanego trybu zachowują dawną umowę dostarczania. Aktualizuj API i workery razem. Dawne pola pozostają czytelne dla zgodności i cofnięcia migracji.

Ustalenia w Inboxie nadal mają własne rozmowy robocze grupowane według stabilnego identyfikatora sprawy. Publikowanie ustalenia nie tworzy karty dla każdego wykonania.

Wykonanie bez nadzoru nie ma aktywnego kanału `ask_user`. Gdy brakuje niezbędnych informacji, instrukcja każe opublikować pytanie i opis zablokowanej pracy w Inboxie, zamiast zakładać odpowiedź. Samo to nie wstrzymuje wykonania z formularzem pytania do wznowienia.

Z Inbox otwórz rozmowę, aby poprawić draft lub zlecić następny krok. Czytanie i
edycja draftu nie wysyłają go i nie kończą sprawy. Nadal obowiązują uprawnienia i
zatwierdzanie narzędzi. Narzędzia platformowego MCP `list_inbox_cases` oraz
`settle_inbox_case` pozwalają agentowi znaleźć sprawę i rozwiązać ją po udanym
wykonaniu zleconej pracy albo jawnym potwierdzeniu zakończenia. Inbox i czat
współdzielą stan; zamknięcie anuluje oczekujące powiadomienia. Monitorowanie w
trybie odczytu może przygotować tekst draftu w rozmowie, ale nie zapisze go ani
nie wyśle przez usługę źródłową.

Nocne sugestie są osobne i opcjonalne: proponują usprawnienia na podstawie rozmów i
pamięci osoby i nie skanują poczty. Monitorowanie używa modelu wybranego agenta i
nie wymaga skonfigurowania modelu sugestii. Organizacja nadal kontroluje jego
dostępność, częstotliwość i współdzielony budżet pracy w tle na osobę. Zwykłe
rutyny zachowują limity agenta, organizacji i opcjonalny własny limit. Dni i
godzina określają również porę zestawienia niepilnych znalezisk.

Poranne zestawienie wylicza zapisane wcześniej niepilne znaleziska bez kolejnego
wywołania modelu i skanowania źródeł. To dostarczenie powiadomienia, a nie druga
rutyna. Narzędzia MCP do Inbox działają w zalogowanej sesji i przez zaufane
poświadczenia prywatnej rozmowy; te ostatnie obejmują wyłącznie sprawy tej rozmowy.
Zwykłe klucze API, uruchomienia w tle i zastępcza tożsamość publikującego nie mogą
czytać ani zamykać prywatnych spraw.

Dzienna część briefingu, gdy Daily briefing & suggestions jest włączony, też
jest liczona w bazie bez wywołania modelu: przebiegi według tego, jak się
skończyły, oczekujące zgody i pytania, przebiegi, które zapisały wywołania
zostawione osobie (`agent_runs.held_back_calls`), oraz aktualne wpisy, które
agent zapisał w pamięci tej osoby. Sprawdzenie obserwacji, które nic nie znalazło,
się nie liczy.

Przebieg, który zostawił wywołanie osobie, poszedł dalej bez tego kroku, więc briefing
podaje go przy nocy jako pominięty krok, a nie w tym, co czeka na osobę: nie ma tu czego
zatwierdzać. Briefing sprawdza najwyżej raz na 20 godzin, od czasu w
`organization_members.briefed_at`.


Wbudowane połączenia Google, Microsoft, Slack i IMAP również działają w tym obszarze. [Wbudowane integracje](integrations.md) opisują konfigurację, wybór konta, capabilities, operacje workflow, synchronizację wiedzy i trwałe kursory zmian.

## Grupy akceptujące { #approval-groups }

Kroki akceptacji i wywołań MCP w workflowach mogą wskazywać osoby, grupy organizacji lub oba zbiory. Decyzję podejmuje jedna uprawniona osoba, która niezależnie musi mieć `approvals:decide`. Bez wskazanych osób i grup obowiązuje dotychczasowa reguła oparta na tym uprawnieniu. Wskazana pusta lub usunięta grupa nigdy nie otwiera dostępu wszystkim.

Członkostwo w grupie i aktywność konta są sprawdzane przy podejmowaniu decyzji. Powiadomienia trafiają do uprawnionych członków przy tworzeniu prośby; osoby wskazane kilkoma sposobami dostają je raz. Późniejsze dołączenie może dać prawo do decyzji bez nowego powiadomienia; wyjście lub utrata uprawnienia je odbiera.

Alerty akceptacji, budżetu i zużycia agenta również obsługują grupy jako wybranych odbiorców. To wyłącznie adresaci powiadomień: wybór nie nadaje ani nie ogranicza prawa do decyzji. Osobiste preferencje powiadomień nadal obowiązują.
