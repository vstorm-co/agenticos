---
source_sha: "a9fd1720f330"
title: "Asystent tworzenia"
description: "Asystent tworzenia czyta, co ludzie ocenili negatywnie i jak kończyły się runy, i sugeruje zmiany w instrukcjach agenta, jego narzędziach, konfiguracji, skillach i plikach kontekstowych. O każdej decyduje człowiek."
---

# Asystent tworzenia { #authoring-assistant }

**Asystent tworzenia** ulepsza agentów na podstawie dowodów. Czyta, co ludzie
ocenili negatywnie i jak kończyły się runy, i sugeruje zmiany w instrukcjach
agenta, w nazwach i opisach jego narzędzi, w jego
[konfiguracji](#configuration) oraz w skillach i plikach kontekstowych, których
używa. Nigdy niczego nie zmienia sam: każda sugestia czeka na człowieka, przyjęta trafia do
[wersji roboczej](concepts.md), a nic nie dociera do nikogo, dopóki wersja
robocza nie zostanie opublikowana.

Robi trzy rzeczy:

- **Ulepsza** agenta: sugeruje zmiany na podstawie jego negatywnie ocenionych i
  nieudanych runów. W konsoli każde **Popraw** otwiera [kreator Popraw](#the-improve-wizard);
  jednorazowe żądanie jest nadal dostępne przez API.
- **Sprawdza** Twoje zmiany: porównuje wersję roboczą z wersją, na której się
  opiera - najnowszą opublikowaną - na tych samych dowodach i mówi, co zmiany
  poprawiają, czym ryzykują i co usunęły.
- **Ulepsza plik kontekstowy**: sugeruje nową treść na podstawie runów, które go
  czytały. Skill poprawia się krok po kroku na jego własnej stronie - zobacz
  [Poprawianie skilla](skills.md#improving-a-skill).

W Agent Builderze **Budowa** zawiera konfigurację, a **Test** otwiera interaktywny panel wersji roboczej. Otwórz **Ewaluacje**, aby porównać wersję roboczą z opublikowaną wersją na datasecie lub uruchomić **Popraw**. Wycena pojawia się przed wykonaniem. Dawny endpoint sprawdzania na podstawie dowodów pozostaje dostępny dla zgodności API.

**Popraw** (Improve) otwiera sesję ulepszania. Model ulepszania i ewentualne wskazówki datasetu należą do **Ustawień** wybranego datasetu; wskazówki dochodzą pod regułami platformy dla pomocnika i nigdy ich nie zastępują; pomocnicy mają domyślne instrukcje w kodzie i nie mają strony edycji w katalogu agentów. Dialog ulepszania pliku kontekstowego wybiera model bezpośrednio. Nadal obowiązują budżety i zapisy runów w Aktywności.

## Co czyta { #what-it-reads }

Asystent może w jednym żądaniu korzystać z kilku [pokoi](console.md#rooms). Żeby przeczytać zapisany raport lub zdecydować o sugestii, musisz należeć do wszystkich pokoi, z których korzystał, także tych, których nie cytuje. Dotyczy to również umiejętności i plików kontekstu. Po wyjściu z pokoju tracisz dostęp do tych wyników.

Jeśli wyszukiwanie wykorzystuje przykłady treningowe z pokoju, ta sama zasada obejmuje wygenerowane warianty, ich uzasadnienia i wybrane zmiany. Osoby spoza pokoju nadal widzą oceny i postęp wyszukiwania.

Gdy testujesz sugerowaną zmianę, jej instrukcje pozostają prywatne nawet przy publicznych pytaniach. Żeby otworzyć ewaluację, musisz należeć do wszystkich pokoi, z których pochodzi zmiana. Żeby zobaczyć odpowiedź i jej ocenę, potrzebujesz też dostępu do pokoi, z których pochodzi pytanie.

To, co asystent czyta, jest dla niego zebrane z runów agenta z
ostatnich 30 dni:

- odpowiedzi ocenione negatywnie, najpierw te z komentarzami;
- runy, które się nie udały, wyczerpały budżet albo zostały zablokowane przez
  guardrail;
- odpowiedzi ocenione pozytywnie, jako kontrast.

[Późniejszy wynik](#outcomes) liczy się jak ocena: `bad` razem z odpowiedziami
ocenionymi negatywnie, z etykietą i notatką czytanymi jako ich komentarz, `good`
jako kontrast. Udany run bez oceny nie mówi niczego i nie jest czytany. Nie jest też czytany
test z panelu testowego Buildera, run delegata ani
[praca platformy](governance.md#what-the-dashboards-aggregates-show).

Wbudowany asystent nie ma narzędzi. Agent pomocniczy wybrany w jego miejsce może
podpiąć `thinking`, `knowledge`, `context` albo `skills` i nic, co sięga dalej, a taki, który
wyszukuje, dostaje bazy wiedzy poprawianego agenta. Przy poprawianiu agenta jego instrukcje to
instrukcje poprawiania z ustawień datasetu albo wbudowane - nigdy te z jego
własnej opublikowanej wersji. Sesja Popraw skilla uruchamia go tak, jak jest
opublikowany, z jego własnymi instrukcjami.

**Uczy się wyłącznie na przypadkach treningowych.** Oprócz ocenionych rozmów asystent czyta błędne odpowiedzi treningowe, potwierdzone regresje, uzasadnienia sędziego i notatki przeglądu z dostępnych [datasetów](datasets.md). Dostaje skuteczność treningu według tagów i kryteriów sędziego oraz liczby napraw i regresji. Pytania kontrolne, odpowiedzi i oceny nigdy nie trafiają do jego promptu. Runy sędziego i samego asystenta nadal są pomijane.

Gdy do przeczytania jest więcej, niż mieści jedno zapytanie, runy są najpierw
czytane grupami, a sugestie powstają z tego, co pokazała każda grupa.

Jeśli konto osoby będącej źródłem danych zostanie usunięte podczas pracy modelu, cały wygenerowany wynik jest odrzucany, łącznie z podsumowaniami, proponowaną treścią i zapisem wejścia oraz wyjścia modelu pomocnika. Żądanie kończy się błędem z wyjaśnieniem; można uruchomić je ponownie na aktualnych danych. Poniesione koszty pozostają zapisane.

### Wyniki zgłaszane później { #outcomes }

To, czy odpowiedź zadziałała, często wiadomo dopiero po runie: klient odpisał,
umowa została podpisana, mail wrócił. Zgłoś to przez
`POST /runs/{run_id}/outcomes` - `label` taki jak `deal_won`, `verdict` równy
`good`, `bad` albo `neutral` i opcjonalnie `value`, `note` oraz chwilę, w której
się wydarzyło - albo pozwól agentowi zgłosić to narzędziem platformy
`report_run_outcome`. Oba wymagają `runs:view` i `agents:run`, więc klucz tylko do
odczytu nie zapisze dowodów, a run, który jeszcze trwa, jest odrzucany. Ponowne
zgłoszenie tej samej etykiety ją zastępuje, więc system, który ponawia wywołanie, nie
liczy się dwa razy; run mieści najwyżej 20 etykiet.

Wynik `bad` jest potem czytany tutaj, a przypadek zachowany z tej odpowiedzi
przez **Dodaj do datasetu** bierze go jako notatkę, gdy nikt nie skomentował
odpowiedzi; ewaluacje tego datasetu mierzą się z nim. Szczegóły runu w Aktywności
pokazują jego wyniki. Notatka to słowa zgłaszającego: jego eksport danych ją
zawiera, a usunięcie tej osoby czyści ją wszędzie, gdzie ją skopiowano.

### Każdy cytat jest sprawdzany { #every-quote-is-checked }

Każda sugestia ma uzasadnienie i dowody: runy, na których się opiera, i cytaty z
nich. Zanim ktokolwiek zobaczy sugestię, każdy cytat jest sprawdzany słowo w
słowo z runem, który wskazuje. Cytat, którego tam nie ma, run spoza tych, które
asystent przeczytał, oraz wszystko ponad dwanaście pozycji albo sześćset znaków
jest odrzucane, a sugestia podaje, ile tego było. Odczyt zleceń asystenta,
ustaleń i proponowanej treści wymaga `runs:view`: wygenerowane podsumowania
i zmiany mogą zawierać treść rozmów nawet bez jawnych cytatów.

Sprawdzenie dowodzi, że cytat jest w swoim runie, a nie że dotyczy tego, co
popiera: prawdziwy cytat o czymś innym je przechodzi. Dlatego ustalenie Sprawdź
wskazuje linię edycji, której dotyczy, a ta linia musi być częścią edycji. Pasek
pokazuje ją nad cytatami ustalenia, żeby czytelnik ocenił, czy go popierają.
Ustalenie, że edycja ma poparcie, któremu nie został żaden cytat do sprawdzenia,
nie jest pokazywane.

Gdy żądanie asystenta - Sprawdź albo Ulepsz przez API - kończy się przy otwartej zakładce Ewaluacje, dialog wyniku pokazuje liczbę przejrzanych odpowiedzi, zaproponowane i zapisane zmiany oraz odrzucone propozycje z powodami. Można otworzyć go ponownie przyciskiem **Zobacz wynik**. Pusty wynik informuje, że niczego nie można zastosować, bez oczekiwanego efektu. Opis efektu zawierający surowe identyfikatory runów jest zastępowany opisem z liczbą podlinkowanych odpowiedzi źródłowych.

Każdy zmieniony tekst - instrukcje, opis narzędzia, plik kontekstowy - jest pokazany jako diff: usunięte i dodane linie z zaznaczonymi zmienionymi słowami, kilka niezmienionych linii wokół każdej zmiany i zwinięta reszta, jednolicie albo obok siebie na szerokim ekranie. Każda zmiana zachowuje uzasadnienie i linki do materiału źródłowego; każdy element materiału źródłowego jest nazwany tym, czym jest - pytaniem testowym z datasetu (**Pytanie testowe 2**) albo prawdziwą rozmową (**Rozmowa 1**) - razem z zadanym pytaniem, a pomocnik ma polecenie cytować go dokładnie pod tą etykietą. Identyfikatory runów w uzasadnieniu są pokazane pod tą samą etykietą.

Po zakończeniu sprawdzenia osoby z `runs:view` mogą porównać odpowiedzi obu stron w dialogu i otworzyć pełne sprawdzenie. Wcześniej dialog proponuje jego uruchomienie. Agent bez sugestii nie pokazuje karty Sugestie.

## Sugestie { #suggestions }

Sugestie z sesji poprawy, ze Sprawdź albo z API czekają na sekcji **Sugestie** na
zakładce **Ewaluacje** agenta. Każda
sugestia pokazuje zmieniany fragment w jego otoczeniu, powód i dowody, a o
każdej decyduje się osobno:

| Akcja | Co się dzieje |
|---|---|
| **Przyjmij** | Zmiana trafia do wersji roboczej. Nic nie jest publikowane. |
| **Edytuj** | Zamiast sugestii przyjmowane jest Twoje sformułowanie. Dla instrukcji otwiera się cały tekst: obecna wersja obok proponowanej, którą edytujesz, a diff odświeża się w trakcie pisania. Zapisywany jest tylko sugerowany fragment; tekst poza nim zmienia się w edytorze instrukcji. |
| **Odrzuć** | Zapisane; żadne późniejsze zlecenie, sprawdzenie zmian ani sesja Improve nie zasugeruje tego ponownie aż do następnej publikacji agenta. |
| **Cofnij** | Odwraca decyzję, dopóki pasuje ona do wersji roboczej. |

Sugestia, której tekst zawiera znaki niewidoczne dla człowieka - znak sterujący
inny niż nowa linia albo tabulator, znak sterujący kierunkiem tekstu, znak tagu
Unicode - nie jest zapisywana, a zapisana wcześniej jest odrzucana przez check i
przy **Przyjmij**; tak samo taka propozycja dla skilla albo pliku kontekstowego,
wariant wyszukiwania, skill tworzony z pomysłu i własne sformułowanie człowieka. Znaki zerowej szerokości
przechodzą, a każdy diff wypisuje je kodem i o tym mówi. Koniec wiersza z Windows
albo samotny powrót karetki jest czytany jako nowa linia i tak zapisywany.

Sugestia przeredagowana w kroku **Zmiany** sesji Improve pokazuje to brzmienie,
oznaczone **Przeredagowane w kroku Zmiany**: to ono zostanie zapisane przy
**Przyjmij**, i od niego zaczyna się **Edytuj**.

Sugestia jest zakotwiczona w miejscu, w którym był jej fragment, i w tym, co go
otaczało, a nie w samym tekście, więc linia, która występuje dwa razy, jest
zmieniana tam, gdzie miała być. Jeśli wersja robocza poszła dalej - fragment
został usunięty albo opis narzędzia zmieniony ręcznie - sugestia mówi, że **nie
pasuje już do wersji roboczej**, i można ją tylko odrzucić. Cofnij odmawia tak samo, gdy
przyjęty tekst został potem zmieniony ręcznie: wyrzuciłoby to tę zmianę.

Fragment przeniesiony ręcznie albo stojący obok zmiany przyjętej przed nim jest
nadal odnajdywany, dopóki występuje tylko raz i jest całą linią, ma co najmniej 40
znaków albo zachował jedną stronę swojego otoczenia. Krótsza fraza, na przykład
kwota, nie jest śledzona do innego zdania: jej sugestia nie pasuje już do wersji
roboczej.

Pasek ma dwie zakładki, każdą z licznikiem. **Do decyzji** pokazuje w całości
każdą sugestię, która wciąż czeka. **Zdecydowane** zwija każdą przyjętą, zmienioną
albo odrzuconą do jednej linii z rodzajem zmiany - instrukcje, opis narzędzia,
ustawienie, nowy skill - decyzją i celem zmiany; rozwinięcie linii pokazuje zmianę
i Cofnij. Obie zakładki grupują zmiany według rodzaju. Pasek otwiera się na Do
decyzji albo na Zdecydowane, gdy nie zostało już nic do decyzji.

Nowsze Ulepsz zastępuje oczekujące sugestie; Sprawdź dodaje do nich swoje.
Opublikowanie wersji roboczej je zamyka: decyzje stają się ostateczne, a pasek
przestaje pokazywać je i resztę tego, co asystent zgłosił przed publikacją, bo
wszystko to dotyczyło wersji roboczej, która jest teraz wersją. Zostają zapisane
razem z decyzjami. Żądanie, które wciąż trwa w chwili publikacji, pokaże swoje
wyniki, gdy się zakończy.

Zmiana zaproponowana przez asystenta, której nie da się zapisać, nie znika po
cichu. Pasek wymienia ją pod **pomysły, których asystent nie dodał**, z
powodem: fragmentu, który zmienia, nie ma w instrukcjach albo występuje więcej
niż raz, agent nie ma takiego narzędzia, tego ustawienia asystent nie może
zmieniać. Worker loguje te same powody. Fragment skopiowany z wyprostowanymi
cudzysłowami, bez backticków albo ze złączonymi liniami nadal trafia na tekst
wersji roboczej.

### Sprawdź w ewaluacji { #check-with-evals }

**Sprawdź w ewaluacji** (Check with evals) uruchamia [dataset](datasets.md) na
bazie wersji roboczej - najnowszej opublikowanej wersji - z naniesionymi
wszystkimi oczekującymi sugestiami, obok tej wersji w tym samym
[runie ewaluacji](evals.md#a-baseline-in-the-same-run). Strażnik może trzymać
produkcję na starszej wersji; sprawdzenie nigdy nie mierzy względem niej, więc
to, co zmieniła najnowsza wersja, jest po obu stronach i nigdy nie jest
przypisywane sugestii. Gdy wersja robocza odeszła od swojej bazy - Twoimi
własnymi zmianami albo wcześniej przyjętymi sugestiami - baseline'em jest sama
wersja robocza, uruchomiona na nowo, a nie wzięta z wcześniejszego runu, więc
sugestie są jedyną różnicą; wycena kosztu obejmuje też tę stronę. Strony są
nazwane tym, czym są, w dialogu i na runie: „v2 + 1 sugestia” wobec „v2” albo
„Wersja robocza + 2 sugestie” wobec „Wersja robocza”. Sprawdzenie niczego nie
przyjmuje i nie zmienia wersji roboczej. Dopóki któraś oczekująca sugestia nie
pasuje już do wersji roboczej albo koliduje z inną, sprawdzenia nie da się
uruchomić, dopóki nie zostanie przyjęta lub odrzucona: run mierzy dokładnie to,
co czeka.

Zamiast datasetu sprawdzenie może uruchomić jedną z [suit](evals.md#suites)
agenta: jej dataset, w jej środowisku. Run porównuje obie strony tak jak każde
sprawdzenie, a gdy się zakończy, mówi też, jak oceniłaby go suita: zaliczona,
niezaliczona albo bez rozstrzygnięcia, i dlaczego, według progu, jaki suita
miała w chwili startu sprawdzenia. Widać to na runie i przy sprawdzeniu w pasku,
w tym samym brzmieniu co wyniki suity.

Pasek opisuje każde zakończone sprawdzenie jednym zdaniem z linkiem do jego
runu - „audit-smoke: nie przeszłoby - psuje »Do you ship to Canada?«” albo to,
co zepsuło i naprawiło na datasecie.

Sprawdzenie nie jest runem suity: nie trafia do żadnej historii suity, nikogo
nie powiadamia, a Przyjmij kieruje się werdyktem samego runu. Zmiana skilla albo
pliku kontekstu sprawdzana na suicie agenta, na którym działa, dostaje to samo.

Każdy przypadek ma stałe przypisanie do treningu albo kontroli, zachowane między wersjami datasetu. Ustawienia datasetu wybierają udział kontroli tylko dla przyszłych przypadków (domyślnie 50%); wszystkie własne pytania testowe skilla są kontrolne, a ich udziału nie można obniżyć. Sprawdzenia sugestii mierzą wyłącznie przypadki kontrolne; sesja poprawy dzieli pytania od nowa dla każdej próby, w proporcji, jaką dataset miał przy starcie sesji, i mierzy każdą próbę na jej własnej części kontrolnej. Oba wymagają co najmniej pięciu kontrolnych pytań z możliwością oceny.

Kopie pytań treningowych lub materiału źródłowego są wykluczane według znormalizowanej treści i identyfikatora runu, także po ręcznym wpisaniu lub wygenerowaniu. Poniżej minimum sesja zatrzymuje się z `no_data` albo odrzuca krok, który testowałby za mało pytań, i podaje liczbę brakujących pytań. Widok runu oznacza obie części i wykluczone kopie. Zwykłe suity i bramki promocji nadal liczą wszystkie przypadki.

Sesja poprawy przypina wersję datasetu, udział kontroli i identyfikatory rozmów źródłowych. Kolejna próba uczy się na wynikach treningowych własnego podziału, więc pytanie odłożone przez jedną próbę może pomóc napisać następną; nowe rozmowy, przypadki ani zmieniony udział kontroli nie zmieniają tego, co sesja mierzy. Próby mierzone na różnych pytaniach porównuje się po tym, co każda zmieniła względem własnej wersji wyjściowej, a nie po odsetku zaliczeń.

Kolejna próba uczy się na odpowiedziach, których udzielił sam agent - jego szkicu, z wersji wyjściowej ostatniego testu - a nigdy na wersji tylko zaproponowanej, której szkic nie zawiera: wcześniejszej próby, mierzonej przez test wiedzy ani takiej, która podaje zmianę skilla lub pliku kontekstu. Z każdej wcześniejszej próby czyta werdykt i tylko liczbę pytań odłożonych, które naprawiła i zepsuła, nigdy to, co próba zmieniła: każda próba odkłada własne pytania, losowane od nowa, więc wcześniejsza zmiana mogła powstać z pytań, na których mierzy się ta próba.

Kryteria, które przesunęła wcześniejsza próba, liczą się tylko na pytaniach treningowych tej próby; gdy jej test nie ocenił żadnego z nich, helper dostaje tę informację zamiast zer. Czytanych jest najwyżej sześć ostatnich zmierzonych prób.

Sprawdzenie liczy się jako test wersji roboczej, gdy wersja robocza jest
dokładnie tym, co sprawdzało - każda sprawdzona sugestia przyjęta i nic poza tym
nie zmienione - więc dialog publikacji podaje jego werdykt; po kolejnej zmianie
mówi, że ten test jest nieaktualny. Sprawdzenie mierzone względem samej wersji
roboczej nigdy się nie liczy: nie mówi nic o wersji roboczej względem
opublikowanej wersji, którą by zastąpiła. Sprawdzenie samo z siebie nie wysyła
niczego do [kolejki przeglądu](datasets.md#review) datasetu, bo nic nie zostało
przyjęte; strona jego runu mówi o tym obok **Wyślij niezaliczone przypadki do
przeglądu** (Send failed cases to review).

Każda sugestia podaje oczekiwany efekt. Pasek pokazuje go obok runów ewaluacji, które
sprawdzały sugestie, więc możesz porównać przewidywanie z tym, co wykazały runy.

## Konfiguracja { #configuration }

Zakończone sesje Improve pokazują razem wynik, zapisane zmiany i zmienione odpowiedzi. Pierwsza odpowiedź jest rozwinięta do porównania; regresje pojawiają się najpierw. Przy ponownym użyciu wyniku bazowego odpowiedź pochodzi z jego pierwotnego runu. Wynik skilla pokazuje wpływ na każdego agenta obok zmian — zastosowanie zmiany nie oznacza poprawy u wszystkich. Zakładki nad wynikiem udostępniają **Wynik**, **Zmiany**, **Pytania testowe** i **Próby**. **Analiza** i **Decyzja** pozostają w **Szczegółach sesji**; dotychczasowe linki nadal działają. Działania decyzyjne pojawiają się tylko, gdy decyzja jest dostępna.

**Próby** domyślnie rozwijają pierwszą kartę, a **Pytania testowe** — sekcję **Przejrzyj pytania**. Historia **Zmian** wykorzystuje pełną szerokość i pomija pustą sekcję wiedzy.

Poza tekstem asystent może zasugerować zmianę w kilku częściach konfiguracji
agenta. Każda jest sugestią jak każda inna, decydowaną osobno w pasku, i
pokazaną z nazwy: modelu, bazy wiedzy, pliku kontekstowego, capability albo
serwera MCP, do którego się odnosi, nigdy przez identyfikator.

| Część | Co może zrobić sugestia |
|---|---|
| Opis | Ustawić go |
| Model | Zmienić profil modelu |
| Ustawienia modelu | Ustawić temperaturę, top-p, maksymalną liczbę tokenów, timeout albo równoległe wywołania narzędzi |
| Limit kroków | Ustawić `max_steps` |
| Capabilities | Dodać albo usunąć jedną albo zmienić jej ustawienia - tylko tam, gdzie ustawienia dotyczą wyłącznie jakości, na przykład ile wiedzy pobrać albo kiedy kompaktować; ustawienia, które sięgają do URL-a, domeny, połączenia, dostawcy albo danych osobowych, nigdy się nie zmieniają, a Subagents nigdy nie są dodawane ani przekonfigurowywane. Capability, której narzędzia sięgają poza wdrożenie - do sieci, przeglądarki albo pulpitu, kanału komunikacji albo telefonu, podłączonej usługi, natywnego konta takiego jak Gmail lub Teams, sandboxa, workflowu albo innego agenta - nigdy nie jest dodawana. Zabezpieczenie - Guardrails - można tylko dodać: nigdy usunąć ani zmienić jego ustawień, niezależnie od tego, jak nazywa je sugestia |
| Zatwierdzanie | Sprawić, że capability albo jedno z jej narzędzi najpierw pyta |
| Specjaliści | Przepisać opis wbudowanego [specjalisty](reference/capabilities.md#delegation) |
| Bazy wiedzy | Podpiąć albo odpiąć jedną |
| Pliki kontekstowe | Podpiąć albo odpiąć jeden |
| Narzędzia MCP | Zmienić, które narzędzia podpiętego serwera agent może wywołać |

Nic poza tym nie jest sugestią: suity ewaluacji i ich progi, datasety, budgety,
obserwowalność i przypięty delegat nigdy nie są zmieniane przez asystenta.
**Edytuj** działa na pojedynczej wartości albo tekście - ustawieniu, limicie
kroków, opisie; wszystko inne przyjmuje się albo odrzuca tak, jak zasugerowano.

### Poszerzanie dostępu { #widening-access }

Asystent może zasugerować, by agent sięgał do większej liczby rzeczy: capability,
bazy wiedzy, pliku kontekstowego, kolejnych narzędzi MCP. Taka sugestia jest
oznaczona **Dodaje dostęp** i wymienia każdą rzecz, którą dodaje. Nigdy nie
poszerza tego, co działa bez udziału człowieka:

- Capability, którą dodaje, przychodzi z każdym swoim narzędziem, które coś
  zmienia, ustawionym na pytanie o zatwierdzenie, niezależnie od tego, na co
  ustawiła je sama sugestia.
- Dopuszczenie większej liczby narzędzi serwera MCP sprawia, że powiązanie, które
  o nic nie pytało, pyta o zatwierdzenie narzędzi zapisujących. **Cofnij**
  przywraca poprzednie narzędzia i zostawia je pytające: ponowne obniżenie
  zatwierdzania to decyzja człowieka. W przypadku serwera, do którego każdy
  sięga przez własne konto, narzędzie, którego opisu asystent nie widzi, liczy
  się jako zapisujące.
- Zatwierdzanie tylko się zaostrza: sugestia może sprawić, że capability albo
  narzędzie najpierw pyta, nigdy że przestaje pytać.
- Capability, którą dodaje, ustawia tylko swoje ustawienia i zatwierdzanie, przez
  które jej narzędzia najpierw pytają: nigdy innej nazwy ani opisu narzędzia,
  które czytałby model agenta, klucza ani wyłączonego powiązania. Sugestia, która
  niesie którąś z tych rzeczy, nie jest zapisywana, a taka zapisana wcześniej jest
  odrzucana przy **Przyjmij**. Karta pokazuje całe powiązanie, które zapisze, z
  każdym znakiem, który nic nie rysuje albo przestawia otaczający tekst,
  wypisanym, na przykład `\u{202E}`.
- Capability, której narzędzia sięgają poza wdrożenie, nigdy nie jest dodawana:
  trafia pod **pomysły, których asystent nie dodał**, do dodania w Builderze,
  gdzie ustawia się jej limity.
- Ponowne dodanie capability, którą wiąże opublikowana wersja, a wersja robocza
  już nie, jest oceniane jako zmiana względem opublikowanego powiązania:
  wyłączone powiązanie nie zostaje ponownie włączone, jej ustawienia
  zmieniają się tylko tam, gdzie dotyczą wyłącznie jakości, ustawienia
  zabezpieczenia nigdy, a żadne z jej narzędzi nie pyta o zatwierdzenie rzadziej
  niż wcześniej.

Sugestię, która podpina bazę wiedzy, plik kontekstowy, profil modelu albo serwer
MCP, albo pozwala agentowi wywołać więcej narzędzi MCP, przyjmie tylko ktoś, kto
mógłby wprowadzić tę zmianę ręcznie: przyjęcie jej przez kogokolwiek innego jest
odrzucane, tak jak odrzuciłby je Builder.

### Zmiana modelu { #a-change-of-model }

Sugestia zmiany modelu mówi, ile kosztowałby jeden run na każdym z modeli,
wycenione na podstawie ostatnich runów agenta, bez pracy platformy. Gdy wycena
opiera się na mniej niż pięciu, mówi, że to przybliżone oszacowanie, i z ilu runów.

Zmianę modelu przyjmuje się dopiero, gdy się opłaciła. **Przyjmij** pozostaje
wyłączone i mówi dlaczego, dopóki [sprawdzenie w ewaluacji](#check-with-evals)
dokładnie tego, co zostawia przyjęcie - wersji roboczej z naniesionymi wszystkimi wciąż
czekającymi sugestiami - nie przejdzie na tym modelu bez potwierdzonej regresji.
Odrzucenie innej sugestii albo edycja wersji roboczej sprawia, że ostatnie sprawdzenie
jest nieaktualne i potrzebne jest nowe.
Sprawdzenie, które zostawiło przypadek nierozstrzygnięty - nic go nie oceniło
albo zawiódł na nim provider lub oceniający - albo nie doszło do werdyktu, też ją
wstrzymuje: oceń odpowiedzi albo uruchom sprawdzenie ponownie. Tak samo
sprawdzenie, w którym agent się wysypał: napraw to, co zawiodło, i uruchom je
ponownie.

## Skille { #skills }

Skill poprawia się na jego własnej stronie w zakładce Skille. **Popraw** otwiera
tam sesję dla linii widocznej na ekranie, w tych samych pięciu krokach co dla
agenta, i sprawdza zmianę na każdym agencie tej linii, zanim cokolwiek zostanie
zastosowane - zobacz [Poprawianie skilla](skills.md#improving-a-skill).

Zastosowanie zmiany skilla działa od razu: każdy agent podążający za linią
skilla czyta nową treść przy następnym runie. Dlatego zmiana skilla trafia na
żywo tylko przez
[sprawdzenie na każdym agencie jej linii](skills.md#checking-a-change-on-every-agent):
opublikowana wersja każdego z nich odpowiada ze skillem takim, jaki jest, i ze
zmianą, a zmianę stosuje się z wyniku tego sprawdzenia. Zmiana napisana dla
starszej wersji skilla jest odrzucana, jeśli ktoś w międzyczasie zmienił skill.

## Pliki kontekstowe { #context-files }

[Plik kontekstowy](context.md) ulepsza się z jego edytora na stronie Context, na
podstawie runów agentów, które go czytają. Asystent sugeruje nową treść, a ta
czeka nad listą na tej stronie, z uzasadnieniem i dowodami, oraz z agentami,
do których plik jest podpięty - o ile możesz ich widzieć. Na każdy plik czeka naraz jedna
zmiana.

Zastosowanie jej działa od razu, jak w przypadku skilla: każdy agent podpięty do
pliku czyta nową treść przy swoim następnym runie. Dlatego pierwszą akcją jest
**Sprawdź w ewaluacji**, na agencie, który używa pliku, gdzie różni się tylko treść
pliku, a **Zastosuj** mówi, zanim go naciśniesz, dla których agentów i środowisk
zmiana zacznie działać, które suity ewaluacji ustawi w kolejce i którzy strażnicy
sprawdzą ją dopiero przy następnej promocji. Zastosowanie powiadamia właścicieli
tych agentów. Zmiany nie da się zastosować do pliku edytowanego po tym, jak ją
zaproponowano: porównaj obie wersje i edytuj plik ręcznie albo poproś asystenta
ponownie.

Asystent nigdy nie proponuje treści w jej obecnym brzmieniu, a nowa prośba
przepisuje zmianę, która już czeka. Zastosuj i Odrzuć wskazują wersję zmiany,
którą przeczytałeś, i odmawiają, jeśli od tamtej pory się zmieniła - przy
zmianie skilla tak samo jak przy pliku.

## Opisanie nowego agenta { #describing-a-new-agent }

Przycisk **Utwórz z AgenticOS** w stopce dialogu otwiera nowy czat z AgenticOS z prośbą o zbudowanie agenta wpisaną w pole wiadomości, niczego nie wysyłając. Opisz potrzeby w tej rozmowie; AgenticOS pyta przed utworzeniem zwykłej wersji roboczej. **Zrób z tego agenta** i **Zrób z tego skill** pod turą czatu oraz karty agentów w sugestiach i propozycjach konfiguracji otwierają taki sam czat z wpisaną prośbą.

## Koszt i budżet { #cost-and-budget }

Ulepsz i Sprawdź mówią, co przeczytają i ile to będzie kosztować, zanim
cokolwiek zostanie wydane, i ruszają po drugim kliknięciu. Asystent ma własny
miesięczny budżet, pięć dolarów przy utworzeniu, który może zmienić edytor
agenta. Zlecenie, które kosztowałoby więcej, niż zostało asystentowi albo
organizacji, jest odrzucane, zanim cokolwiek zostanie zapisane.

Na dashboardzie linia wydatków podaje osobno, ile asystent kosztował **na
ulepszenia**, niezależnie od kosztu ewaluacji.

Retencja aktywności zachowuje łączny koszt usuniętych płatnych runów sesji, bez przechowywania pytań i odpowiedzi. Usuwanie starych aktywności nie przywraca dostępnego limitu wydatków. Nowe sprawdzenia i ponowienia doliczają się do zachowanej kwoty; anulowanie nadal pozostawia widoczne poniesione koszty.

## Dostęp { #access }

| Żeby | Potrzebujesz |
|---|---|
| Uruchomić Ulepsz albo Sprawdź na agencie | `runs:view`, uprawnień edycji agenta i możliwości użycia asystenta |
| Ulepszyć skill | `runs:view`, uprawnień edycji skilla i możliwości użycia asystenta |
| Ulepszyć plik kontekstowy | `runs:view`, `context:edit` na pliku i możliwości użycia asystenta |
| Przyjąć, odrzucić albo cofnąć sugestię | `runs:view` i uprawnień edycji agenta |
| Przyjąć sugestię, która coś podpina albo do czegoś sięga | Także dostępu, by podpiąć to ręcznie |
| Zastosować albo odrzucić zmianę skilla | `skills:edit` na skillu i `runs:view` |
| Zastosować albo odrzucić zmianę pliku kontekstowego | `context:edit` na pliku i `runs:view` |
| Sprawdzić w ewaluacji | Tego, czego wymaga [run ewaluacji](evals.md#access), i uprawnień edycji agenta; przy zmianie skilla albo pliku kontekstu uprawnień edycji skilla lub pliku i uprawnień uruchamiania agenta, na którym jest sprawdzana |

Granty się liczą: członek z grantem edycji na jednym agencie może ulepszać tego
agenta, jeśli jego rola ma też `runs:view` - Owner, Admin, Builder albo Operator.
Role Member i Viewer nie mają `runs:view`, więc sam grant nie pozwala im
uruchomić ani odczytać sesji.

Jeśli żądanie API wybiera agenta pomocniczego, potrzebujesz uprawnień do jego
odczytu i uruchamiania. Brakujący lub niedostępny pomocnik zwraca `404` przed
odczytaniem jego ustawień lub wywołaniem modelu, tak jak w ulepszaniu skilla.

## Dostępność i koszt { #when-ai-assistance-is-off }

Dostępność wynika z dostępu do zasobów, gotowości modelu i budżetów. Nie ma organizacyjnego przełącznika wsparcia AI. Płatna praca wymaga jawnego startu; przyjęcie lub odrzucenie istniejącej propozycji nie wywołuje modelu.

## Sesje poprawiania w tle { #background-improvement-sessions }

Sesja poprawiania idzie krok po kroku i między krokami czeka na człowieka; nigdy
nie akceptuje, nie publikuje ani nie promuje zmian. Wyślij dataset lub zestaw do
`/agents/{agent_id}/improvements/estimate`, a potem ten sam cel wraz z
`budget_usd` do `/agents/{agent_id}/improvements`. Budżet ogranicza całą sesję.
Start płaci tylko za odczytanie, co poszło źle: sesja sortuje złe odpowiedzi,
grupuje ich braki w [tematy](knowledge-gaps.md#topics) wiedzy i zatrzymuje się
po **Zrozumieniu** ze stanem `waiting`.

Na postoju wyślij `budget_usd` do `/{run_id}/continue/estimate`, aby poznać cenę
kroku, który by ruszył, a potem tę wycenę z `confirmed: true` do
`/{run_id}/continue`. Po **Zrozumieniu** następny krok pisze zmiany i znów
zatrzymuje się po **Zmianach**. Tam `PUT /{run_id}/selection` z `hunk_ids`
wybiera zmiany do testu, a `PUT /{run_id}/changes/{hunk_id}` z `edited_text`
testuje Twoje sformułowanie zamiast sformułowania pomocnika; oba są bezpłatne.
Następny krok testuje wtedy wybrane zmiany.

Cena, która zmieniła się od wyceny,
jest odrzucana razem z nową, do ponownego potwierdzenia. Krok, który nie mieści
się w tym, co zostało z budżetu, jest odrzucany, a sesja dalej czeka: podnieś
`budget_usd` i wyceń ponownie. Rozpoczęty krok może się dokończyć, a rzeczywiste
koszty pozostają widoczne także po anulowaniu.

Test biegnie sam: obecna i zmieniona wersja agenta odpowiadają na te same
pytania, a nierozstrzygnięte porównanie jest zadawane jeszcze raz w cenie testu.
Odpowiedź, na której dostawca modelu przekroczył czas lub zawiódł, jest najpierw
zadawana ponownie sama, raz, w tym samym teście, jeśli reszta budżetu to pokrywa,
więc kilka utraconych odpowiedzi nie powtarza całego testu.
Kończy się wynikiem: `ready`, gdy próba poprawiła agenta - jej zmiany stają się
wtedy oczekującym pakietem sugestii - a w przeciwnym razie `stopped`, z
werdyktem jako powodem.

Ponawiane odpowiedzi są wyceniane osobno dla każdego modelu według zapisanej wyceny pytania, z kosztem oceniającego i rezerwą na ponowienia potwierdzające wynik. Koszt, tokeny i czas uwzględniają nieudaną odpowiedź. Starsze sprawdzenia bez zapisanych cen poszczególnych modeli pozostawiają utracone odpowiedzi niekompletne zamiast zgadywać budżet ponowienia.

Żadna próba nie rusza sama. **Spróbuj ponownie** to ten
sam `/continue` z wyniku, z opcjonalnym polem `note`, które pomocnik czyta obok
materiału; próba pisze nowe zmiany i zatrzymuje się po **Zmianach**, bo
**Zrozumienie** czyta się raz na sesję. Sesja wykonuje najwyżej trzy próby w
ramach budżetu. Dwa wyniki z rzędu bez zmiany albo nierozstrzygnięty wynik i
jego powtórzenie pokazują się na wyniku jako podpowiedź, że kolejna próba raczej
nie pomoże, a nie jako zatrzymanie.

Notatka cytująca pytanie, na którym mierzy się nowa próba, jest odrzucana na
polu `note`, tak samo jak notatka w sesji skilla cytująca pytanie, które może
ocenić jego następny test: pomocnik czytałby to, co test potem mierzy.
Porównanie pomija wielkość liter i odstępy i łapie kopię, a nie parafrazę,
dlatego Architekt w ogóle nie dostaje treści pytań odłożonych. Porównywane są tylko
pytania, które osoba wywołująca może czytać: odrzucenie notatki z powodu pytania,
którego nie widzi, potwierdzałoby jej domysł.

Kto może rozpocząć sesję dla agenta - prawo edycji, `runs:view` i  - może też wykonać jej następny krok, spróbować ponownie albo zatwierdzić jeden z jej płatnych testów: wybranych zmian, szkicu wiedzy albo tego, co dała każda zmiana. Sesja
zapisuje, kto to zrobił, a dalsze kroki idą z aktualnymi uprawnieniami i
poświadczeniem tej osoby i są zapisywane w dzienniku pod nią, więc sesję rozpoczętą przez Architekta można
poprowadzić dalej w konsoli.

Worker przed każdym przejściem sprawdza wersję
roboczą, ostatnią publikację, ocenianie i przypięcie zestawu: zmiana danych od
razu unieważnia sesję, a utrata uprawnień ją zatrzymuje.

Sesja czekająca na postoju, zatrzymana albo nieudana staje się nieaktualna także od razu, gdy zmieni się pod nią agent albo zestaw pytań; gotowa, której wersja robocza zmienia się, gdy w Budowie zapada decyzja o kandydacie, zamyka się dopiero po tygodniu. Sesja pozostawiona na
postoju albo na wyniku przez siedem dni zamyka się jako nieaktualna, z powodem
`expired`. Agent ma naraz jedną otwartą sesję - w kolejce, w toku, czekającą,
gotową, zatrzymaną albo nieudaną - więc rozpoczęcie kolejnej zwraca `409`,
dopóki otwarta się nie zakończy. Twórca lub administrator organizacji może
wysłać żądanie do `/{run_id}/cancel`.

Zatrzymanie nie wymaga `runs:view`. Bez tego uprawnienia odpowiedź zawiera tylko `id` i `status`, bez budżetu, datasetu, postępu ani metadanych błędu.

Osoba, która wykonała ostatni krok, dostaje powiadomienie na każdym postoju i
przy każdym zakończeniu: przeczytana analiza, zmiany gotowe do przejrzenia,
sprawdzony wynik, sesja zatrzymana, nieudana albo nieaktualna, rozstrzygnięta
poza kreatorem oraz zakończone sprawdzenie wiedzy lub atrybucji. Odczyt kolekcji
lub sesji pokazuje zapisaną historię, identyfikatory zadań, werdykty i koszty;
otwarta strona sesji śledzi każdy etap przez zdarzenia zmian na żywo.

Każda próba odkłada do sprawdzenia własne pytania. Pytania testowe są dzielone
od nowa dla każdej próby - ta sama ich część co w ustawieniach datasetu,
losowana z sesji i próby, więc dana próba zawsze losuje te same - a podział
zamraża się, gdy rusza jej test: powtórzenie nierozstrzygniętego porównania,
test wybranych zmian, sprawdzenia pojedynczych zmian i sprawdzenie szkicu wiedzy
mierzą na nim.

Najpierw odkłada się pytania, które test próby może zmierzyć - z
możliwością oceny, zadane w zestawie raz i niebędące kopią materiału sesji - więc
kopia materiału zajmuje miejsce tylko wtedy, gdy takich pytań jest za mało.

Każda próba potrzebuje co najmniej pięciu ocenialnych pytań odłożonych do
sprawdzenia. **Spróbuj ponownie** (Try again) sprawdza to, zanim cokolwiek zostanie wydane: gdy
pytania sesji nie dadzą nowej próbie pięciu, jest odrzucane - pytania są
ustalone w chwili startu sesji, więc dalsza droga to zakończyć ją i zacząć nową
z większą liczbą pytań. Krok, który mimo to testowałby mniej, jest odrzucany z
informacją, ile pytań dodać, a jego postój mówi o tym w `next_step_blocked` - w
sesji, na liście sesji czekających i w powiadomieniu.

Pole `held_out` każdej próby mówi, na ilu pytaniach
jest mierzona: według jej testu, a przed nim według analizy albo losowania. Szacunek na starcie
podaje `held_out` pierwszej próby, zanim sesja powstanie, liczone tak, jak policzy
je jej analiza.

Sesja, w której **Spróbuj ponownie** zostałoby odrzucone, mówi dlaczego, zanim ktoś je
naciśnie, w `try_again_blocked`: `nothing_to_learn`, gdy żadna odpowiedź, którą
przeczytałaby następna próba, już nie zawodzi, albo `missing_holdout` z liczbą
pytań, których brakuje kolejnej próbie. Nic nie jest przy tym wyceniane.

Pomocnik czyta odpowiedzi na pozostałe pytania
próby, nigdy na te odłożone. Ponieważ próby mierzy się na różnych pytaniach,
wynik porównuje je po tym, co każda zmieniła względem własnej wersji wyjściowej
- nowo naprawione minus nowo zepsute, w stosunku do liczby odłożonych pytań - a
odsetek zaliczeń próby zostaje w jej szczegółach. Najlepsza próba ma najlepszy
werdykt, a potem największą taką zmianę.

Po wyniku `/{run_id}/rounds/{number}/select` ustawia zmierzoną próbę jako
oczekującą propozycję, po sprawdzeniu aktualności bazy i dostępu. Opcjonalne
przypisanie skutków do zmian ma akcje `.../attribution/estimate` i
`.../attribution`. Uruchomienie wymaga `confirmed: true` i przejrzanej kwoty
`estimate_usd`; wyższa świeża wycena jest odrzucana. Każdą oczekującą zmianę
sprawdza osobno względem tej samej bazy i pytań próby. Koszt obciąża budżet
sesji. Nie przyjmuje ani nie publikuje zmian i nie zastępuje łącznego werdyktu
próby.

### Kreator Popraw { #the-improve-wizard }

Otwórz **Popraw** z paska narzędzi zakładki **Ewaluacje** agenta, z plakietki **Wymaga uwagi** na liście agentów, z karty na dashboardzie albo z zakładki **Luki w wiedzy**. Gdy bieżąca opublikowana wersja miała w ostatnich 30 dniach odpowiedzi ocenione negatywnie lub nieudane runy, przycisk Popraw ma kropkę uwagi. Karta **Poprawki czekające na Ciebie** na dashboardzie pokazuje sesje czekające na decyzję.

Ta sama kropka oznacza zakładki agenta, w których coś na Ciebie czeka. **Ewaluacje** mają ją z tych powodów, przy oblanej suicie albo sesji Popraw czekającej na Ciebie, a **Luki w wiedzy** przy otwartych lukach; powód podaje podpowiedź po najechaniu na zakładkę i czytnik ekranu. Agent oznaczony **Wymaga uwagi** na liście agentów albo na karcie dashboardu otwiera się na zakładce **Ewaluacje**.

Każde **Popraw** otwiera otwartą sesję agenta - pracującą, czekającą na Ciebie, na wyniku albo zatrzymaną lub nieudaną - a nową zaczyna, gdy ta sesja zostanie zachowana jako wersja robocza, opublikowana, odrzucona, anulowana albo zamknięta; zostaje wtedy w [historii usprawnień](#improvement-history) agenta. **Zakończ ją i zacznij nową** obok otwartej sesji najpierw ją kończy.

Sesja ma adres `/agents/<agent>/improve/<session>`; stronę można zamknąć i otworzyć ponownie, gdy praca trwa. Każdy ekran prosi o najwyżej jedną decyzję, podaje, kto co na nim zdecydował, a opcje zaawansowane trzyma pod **Pokaż szczegóły**. Każdy ekran zaczyna się od liczb i małych wykresów, a każdy stan oznacza ikoną, nie tylko kolorem; pełne odpowiedzi, cytaty i powody czekają w rozwijanych kartach. Jedna linia nad krokami podaje stan sesji - **Praca trwa**, gdy krok trwa, a na postoju, na co czeka: **Czeka na Ciebie: zobacz, co poszło nie tak** albo **Czeka na Ciebie: przejrzyj zmiany** - i ile wydała ze swojego limitu.

Krok otwiera się, gdy ma pracę do pokazania albo decyzję do podjęcia. Strona podąża za krokiem, na którym jest sesja, a po otwarciu innego kroku **Przejdź do bieżącego kroku** wraca do niego. Na postoju stopka zawiera następny krok z ceną, na przykład **Następny krok: napisz zmiany · ok. $0.04**; nic nie jest wydawane, zanim go naciśniesz. Gdy cena zmieniła się od pokazania, stopka to mówi - **Cena zmieniła się na ok. $0.05. Naciśnij jeszcze raz, aby przejść dalej.** - a gdy krok kosztuje więcej, niż zostało sesji, pozwala od razu podnieść jej limit.

**Start.** Improve otwiera okno nad Agent Builderem. Dataset wybierasz w głównym formularzu; własny zestaw testowy agenta jest wybrany, jeśli istnieje. Liczniki feedbacku podsumowują materiał do analizy. Jeśli nie ma odpowiedniego zestawu, **Napisz dla mnie pytania testowe** wycenia utworzenie pytań z ocenionych odpowiedzi i tematów bez przykładów, zanim cokolwiek zostanie napisane. Gdy dataset ma wskazówki dla pomocnika ulepszania, okno pokazuje je razem z tym, kto ostatnio je zmienił: członka z imienia i nazwiska, a osobę, która odeszła, jako byłego członka.

Koszt analizy i limit wydatków całej sesji pojawiają się przed **Zacznij poprawianie**. Każdy kolejny krok ma osobną wycenę i czeka na twoją decyzję. **Pokaż szczegóły** zawiera pole limitu wydatków, podział pytań, dzisiejszy test i link do ustawień pomocnika w datasecie. Uruchomiona sesja otwiera własną stronę. Zamknięcie okna konfiguracji wraca do agenta; istniejące linki `/improve/new` otwierają to samo okno.

1. **Zrozumienie.** Jedno zdanie i pasek liczą problemy do poprawy w agencie lub jego skillach i informacje, których brakuje w bazie wiedzy; gdy któraś próba została sprawdzona, osobna linia wymienia niespełnione kryteria, które pomocnik przypisał skillowi - poprawia się je w skillu, a nie w instrukcjach agenta. Przykłady, których braki trafiły do jednego tematu luk w wiedzy, tworzą jedną kartę, podobnie jak pytanie zadane zarówno jako pytanie testowe, jak i w rozmowie. Karta pokazuje pytanie i rozwija się do odpowiedzi, komentarzy, sposobu oceny odpowiedzi testowej - ocena sędziego dla każdego kryterium i to, czy każda reguła jest spełniona - oraz powodu, dla którego się liczy: oceny, których nie przeszła, jak ktoś ją ocenił i dlaczego klasyfikator ją tam przydzielił. Odpowiedzi ocenione pozytywnie albo takie, w których klasyfikator nie znalazł błędu, trafiają do **Nie wymaga poprawy** automatycznie; na tym kroku nic nie ustawia się ręcznie. Odpowiedź, której temat obejmuje już dokument dodany od tego czasu, jest liczona w grupie **Już w bazie wiedzy** razem z tym dokumentem i dniem jego dodania: nie ma już dla niej czego szkicować. Sesja zawsze się tu zatrzymuje; **Następny krok: napisz zmiany** prosi pomocnika o zmiany.
2. **Zmiany.** Ile zmian zaproponowano i ile włączono, a potem każda zmiana jako diff z sekcją Powinno naprawić oraz zwiniętymi sekcjami Dlaczego i Na podstawie. Na postoju każda zmiana ma **Uwzględnij zmianę N w teście**, z czego co najmniej jedna zostaje zaznaczona, oraz **Zmień sformułowanie**, które testuje Twoje sformułowanie zamiast sformułowania pomocnika: zmiana jest wtedy oznaczona **Przeredagowane przez Ciebie**, a **Wróć do proponowanego sformułowania** to cofa. **Następny krok: przetestuj zaznaczone zmiany** uruchamia test, wyceniony na najwyższą możliwą kwotę, a pod nim to, ile najpewniej kosztuje - jeden test zadający ponownie około połowy odłożonych odpowiedzi, które może, bez powtórzenia, które dostaje nierozstrzygnięty wynik; w jego trakcie listę można czytać, ale nie zmieniać. Szkice wiedzy tworzą osobną kolumnę, w której są szkice, o które ktoś poprosił. Gdy nie znaleziono zmiany, ekran wymienia, czego próbowała każda próba.
3. **Sprawdzenie.** Obecna i zmieniona wersja agenta odpowiadają na te same pytania w jednym teście, każda z paskiem postępu; odpowiedzi z testu sprzed rozpoczęcia sesji od razu wypełniają pasek obecnej wersji. Dalej etapy, każdy oznaczony jako gotowy, w toku albo nierozpoczęty: pytanie, ocenianie i ponowne zadanie pytań, których wynik się zmienił. Test biegnie sam, a wynik otwiera się, gdy się skończy. **Otwórz pełne sprawdzenie** prowadzi do runu ewaluacji.
4. **Wynik.** Najpierw to, do czego doszła sesja, w zdaniach zbudowanych z werdyktów - która próba poprawiła agenta albo że żadna, i która go pogorszyła - z tematami brakującymi w bazie wiedzy i powodem zatrzymania sesji. Pytanie przechodzi dopiero wtedy, gdy spełnia każde kryterium, według którego jest oceniane, więc próba, która naprawiła jedno kryterium, podczas gdy inne nadal nie są spełnione, nie odwraca żadnego pytania: jej werdykt to **Lepiej w kryteriach**, a zdanie wymienia każde kryterium z liczbą odłożonych pytań, które je spełniły przed i po - *Próba 1 poprawiła agenta Quote Builder w 1 kryterium: price break 9/40 → 40/40* - a potem kryteria nadal niespełnione, ze skillem, któremu helper je przypisał - *Żadne kolejne pytanie jeszcze nie przechodzi, bo inne kryteria nadal nie są spełnione: validity (skill „Quote rules”)*. Taka próba jest sprawdzonym kandydatem jak próba lepsza. Próba, która pogorszyła kryterium, choć żadne pytanie nie zostało zepsute, to **Gorzej w kryteriach** i jest opisana tak samo, a lepsza próba, która przy okazji pogorszyła kryterium, mówi o tym obok swoich napraw; ostrzeżenie przy zachowaniu takiej próby wymienia pogorszone kryteria. Kryteria są liczone według [rodziny](evals.md#a-flip-is-confirmed-before-it-counts), więc checki tej samej rzeczy we wszystkich przypadkach przesuwają się razem. Rodzina, którą pomocnik przypisał skillowi, a która się pogorszyła, nie sprawia, że próba jest gorsza: zdanie mówi, że agent teraz ściślej trzyma się skilla i że to skill trzeba poprawić. Próba, która zepsuła pytania, nadal wymienia rodziny, które poprawiła, więc część, która pomogła, można zachować, próbując ponownie z notatką. Wśród liczb są też **Spełnione kryteria** - jak często kryteria były spełnione przed i po na odłożonych pytaniach - oraz **Wciąż blokowane przez skill** - ile kryteriów nadal nie jest spełnionych z powodu skilla i których skilli to dotyczy. W obu przypadkach zmiana kryterium liczy się dopiero, gdy potwierdziło ją ponowne zadanie pytań, jak przy całych pytaniach. Wiersz próby podaje, ile kryteriów się poprawiło lub pogorszyło, a po otwarciu pokazuje tabelę wszystkich kryteriów z liczbą spełnień przed i po oraz potwierdzoną zmianą; po decyzji mówi, która próba została opublikowana jako która wersja albo zachowana jako wersja robocza. Pod **Co możesz zrobić** jest jedna główna akcja: **Przejrzyj i zaakceptuj zmiany**, gdy czeka sprawdzony kandydat, **Spróbuj ponownie**, póki zostały próby lub budżet, **Przygotuj dokumenty, których potrzebujesz**, gdy brakuje tylko wiedzy, a poza tym **Zakończ bez zmian**, obok **Rozpocznij nową sesję** i wskazówki, by dodać pytania testowe tam, gdzie agent odpowiada źle. Nieudany krok najpierw proponuje **Ponów ten krok w limicie wydatków**. Gdy zmierzono co najmniej dwie próby, **Którą próbę zachować** wymienia je z zaznaczoną zachowaną; wybór innej wymaga **Zachowaj próbę N**, a próba, która nie była lepsza, najpierw mówi, ile kosztuje jej akceptacja - które pytania zepsuła albo że nie daje zmierzonej poprawy. Zamknięta sesja wymienia je bez wyboru. **Spróbuj ponownie** przyjmuje opcjonalną **Notatkę dla pomocnika** - co zmienić albo zostawić - i pokazuje cenę, zanim ruszy; nowa próba zatrzymuje się na **Zmianach**. Krok zatrzymany, bo osoba, która go wykonała, straciła potrzebny dostęp, proponuje **Kontynuuj ten krok z moim dostępem** każdemu, kto może rozpocząć sesję. Potem liczby: nowo naprawione i nowo zepsute liczą tylko zmiany potwierdzone ponownym zapytaniem, a niepotwierdzone - zmienione raz, ale przy ponownym zadaniu już nie tak samo - stoją pod nimi małym drukiem; liczba brakujących tematów prowadzi do ich listy. Każda próba to jeden zwinięty wiersz - werdykt, co naprawiła i zepsuła względem własnej wersji wyjściowej na odłożonych przez siebie pytaniach, koszt napisania i przetestowania - łączny koszt sesji, z analizą, stoi nad listą - a najlepsza próba jest oznaczona - albo, gdy ktoś wybrał próbę, która nie była lepsza, oznaczona jako wybrana. Każda próba odkłada własne pytania, więc próby porównuje się po zmianie, a nie po odsetku zaliczeń, który widać tylko w szczegółach wiersza. Wiersz rozwija się do pasków pytań obsłużonych dobrze przed i po, kosztu odpowiedzi, gdy się zmienił, i każdego zmienionego pytania z odpowiedziami przed i po; zmiana niepotwierdzona przez powtórzone odpowiedzi czeka pod **Jeszcze niepotwierdzone**, oznaczona tylko jako być może naprawiona albo być może zepsuta. Pasek jest zielony albo czerwony tylko dla zmiany potwierdzonej ponownym zapytaniem; w przeciwnym razie zostaje szary, a różnica jednego pytania albo paski wskazujące przeciwne kierunki są opisane jako mieszczące się w szumie. Pod **Pokaż szczegóły** w wierszu: **Jak to zmierzyliśmy**, jedno zdanie o tym, ile pytań widział pomocnik, a ile odłożono do rozstrzygnięcia wyniku; **Która zmiana pomogła?**, gdy próba wprowadziła co najmniej dwie zmiany, z kosztem przetestowania każdej osobno; i tylko wtedy, gdy sesja ma szkic do przetestowania, **Sprawdź, czy szkic by pomógł** - jakby wyszukiwanie go znalazło albo przez prawdziwe wyszukiwanie. Gdy sprawdzenia były szumem - odpowiedzi dostały obie oceny przy ponownym zadaniu w obrębie próby albo dzisiejsza wersja dostała różne wyniki między próbami na wspólnych dla nich odłożonych pytaniach - a żadna próba nie była lepsza, karta najpierw mówi, że test nie odróżnia lepszej wersji od gorszej, potem podaje, co go uwiarygodni - kryteria oceny tak/nie zamiast skali, regułę dla długości i formatu zamiast sędziego, więcej pytań, do około 30 odłożonych, mocniejszy model sędziego - i wymienia pytania ocenione na oba sposoby z ocenami z każdej próby. Obok lepszej próby tylko odnotowuje szum. Próby, które miały mniej niż pięć wspólnych odłożonych pytań, nie są porównywane pod kątem szumu, a karta to mówi. Dwie próby z rzędu, które niczego nie zmieniły albo których nie dało się wiarygodnie ocenić, dają podpowiedź, że kolejna raczej nie pomoże; sesja nigdy nie zatrzymuje się sama przed limitem prób, a karta wymienia ten limit dopiero, gdy zostanie osiągnięty. Zobacz [gdy porusza się sama ocena](evals.md#a-flip-is-confirmed-before-it-counts) oraz [jak stabilne są odpowiedzi](evals.md#how-steady-the-answers-are).
5. **Akceptacja.** Liczby: co nowa wersja naprawi, zepsuje i ile będzie kosztować odpowiedź, oraz na ilu pytaniach ją przetestowano, z kosztem odpowiedzi względem dzisiejszej wersji na odłożonych pytaniach. Pod nimi akceptowana zmiana w tej postaci, w jakiej ją zmierzono - sformułowanie osoby oznaczone **Przeredagowane przez Ciebie**. Próba, która nie była lepsza, powtarza ostrzeżenie z wyniku, zostawia automatyczne sprawdzenie niezaznaczone, a pierwszym wyborem jest **Zachowaj jako wersję roboczą**; próba lepsza w kryteriach nie jest tak nazywana i zamiast tego powtarza, co naprawiła i co nadal nie przechodzi. Tematy, których według tej sesji nadal brakuje w bazie wiedzy, są policzone - razem z tym, ile ma szkic gotowy do dodania, a ile nieaktualny - i wymienione razem z ich pytaniami. Sesja nie pisze szkicu żadnego z nich: każdy ma **Napisz szkic** z najwyższym kosztem jednego szkicu, w trakcie pisania pokazuje **Piszę szkic…**, a gotowy szkic ma **Przejrzyj i dodaj** albo **Nie teraz**, które odkłada go na czas sesji (`PUT /{run_id}/topics/{topic_id}/later`). Każde miejsce, w którym ludzie używają agenta, mówi, czy przełączy się od razu, po zaliczeniu automatycznego sprawdzenia, czy zostanie przy swojej wersji. Potem **Opublikuj wersję N** albo **Zachowaj jako wersję roboczą**. Gdy wersja robocza miała edycje sprzed startu sesji, krok mówi, że publikacja wypuści także je, niezmierzone, i **Opublikuj** czeka, aż zostaną potwierdzone. Potwierdzenie dotyczy próby na ekranie w tej postaci, w jakiej ją zmierzono: gdy zostanie wybrana inna próba albo przegląd oceni ją na nowo, znika. Każda z tych decyzji kończy sesję, a ten krok mówi wtedy, co postanowiono, kto i kiedy, z linkiem do wersji i zmianą w zaakceptowanym brzmieniu; **Zmiany** pokazują wtedy wszystkie próby. Gdy nie ma czego akceptować, krok jest pomijany.

Link do kroku, którego już nie ma - `?step=testSet` albo `?step=today` - otwiera krok, który zajął jego miejsce, **Zrozumienie** albo **Sprawdzenie**, bez dodawania wpisu w historii.

Nieudany krok propozycji lub ewaluacji można jawnie ponowić przez `/{run_id}/retry`; powtórne kliknięcia nie tworzą kolejnego zadania. Automatyczne ponowienia zadań nie powtarzają płatnych wywołań. Decyzje człowieka zmieniają stan sesji na zaakceptowaną, opublikowaną lub odrzuconą. Potwierdzona akcja `/{run_id}/finish` akceptuje sprawdzone zmiany, w sformułowaniu podanym przez Ciebie tam, gdzie je podano, i opcjonalnie publikuje je w jednej transakcji.

Zakończenie wskazuje próbę, którą osoba obejrzała - `attempt` oraz `candidate_spec_hash` i `result_hash` tej próby z `iterations` sesji - i jest odrzucane z `409`, gdy sesja ma inną próbę, zmierzyła ją ponownie albo przegląd ocenił jej wynik na nowo: odczytaj sesję jeszcze raz i obejrzyj ją. Sesja, której wersja robocza miała edycje sprzed jej startu, ma `unmeasured_draft_edits`; te edycje są po obu stronach każdego checku, więc żaden ich nie zmierzył, a publikacja wymaga także `publish_unmeasured_edits`.

Sesja zachowana jako wersja robocza jest zakończona: wersję roboczą publikuje się zwykłym **Opublikuj** agenta, a gdy to wersja zmierzona przez sesję, zostaje zapisana w sesji. Nowsze zlecenie albo sesja, która zastąpi jej sugestie, zostawia ją zachowaną jako wersja robocza, bo jej zmiany nadal są w wersji roboczej; porzucenie wersji roboczej kończy ją jako odrzuconą. Zakończenie może utworzyć suite uruchamianą przy publikacji, z zerowym limitem regresji. Nadal obowiązują standardowe uprawnienia i walidacja publikacji, a chronione środowiska czekają na swoje sprawdzenia. Zmiany edytowane po teście trzeba przetestować ponownie.

Szacunek sesji obejmuje klasyfikację złych odpowiedzi z rozmów i nieudanych odpowiedzi treningowych względem edytowalnych baz wiedzy agenta oraz grupowanie ich braków w [tematy](knowledge-gaps.md#topics). Nie obejmuje szkiców: szkic powstaje tylko wtedy, gdy poprosi o niego człowiek, i jest rozliczany jako własny run szkicu. Każdy krok przed rozpoczęciem ponownie sprawdza swój pełny koszt. Klasyfikacja i grupowanie korzystają wyłącznie z przypiętych, niewymazanych rozmów i z odpowiedzi treningowych, z których uczy się sesja; odpowiedź treningowa z brakującą wiedzą pozostaje też materiałem agenta, a tekst kontrolny nie trafia do tych pomocników.

Nieudana odpowiedź treningowa, której brakuje tylko kluczy niezawartych w żadnym źródle agenta według jego raportu [pokrycia kluczy](datasets.md#key-coverage) dla tego datasetu, liczy się jako brakująca wiedza, a nie błąd agenta. Pomocnik czyta, które to klucze, po etykiecie, i że musi je dostarczyć użytkownik: żadna zmiana instrukcji tego nie zrobi.

Błąd klasyfikatora jest widoczny, rozmowy źródłowe pozostają dostępne, a sesja i tak zatrzymuje się na **Zrozumieniu**. Sesja wymagająca tylko wiedzy zatrzymuje się i wymienia tematy, których brakuje w bazie wiedzy, żeby napisać szkice tych, których potrzebujesz, bez pustej wersji agenta. Szkic staje się nieaktualny, gdy po jego napisaniu do bazy wiedzy zostanie dodany dokument, a **Napisz szkic od nowa** pisze go ponownie (zobacz [Szkic brakującej treści](knowledge-gaps.md#drafting-the-missing-content)). Sprawdzenie szkicu nadal wymaga własnej wyceny i potwierdzenia; dodanie treści pozostaje osobną decyzją człowieka.

Ręczna ocena i jej cofnięcie przeliczają aktualnie zmierzoną próbę w tej samej transakcji co wynik testu i automatycznego sprawdzenia. Wybrana próba i koszt pozostają bez zmian. Starsze pomiary oraz sprawdzenia pojedynczych sugestii nie zastępują aktualnego wspólnego werdyktu. Przegląd nie uruchamia nowego modelu, publikacji ani przeniesienia środowiska. Jeżeli autor sesji nie może już odczytać porównania, próba staje się nierozstrzygnięta zamiast zachować zielony wynik. Zdarzenia datasetu odświeżają widoki testów, automatycznych sprawdzeń, sesji i środowisk.

Pasek kroków rozróżnia pracę gotową, trwającą, wymagającą decyzji, pominiętą i jeszcze nierozpoczętą. Wybierz krok, aby go obejrzeć; nie uruchamia to płatnej akcji. Ponowne otwarcie sesji pokazuje aktualną pracę, a pasek zachowuje stan każdego kroku. Na telefonie nazwa bieżącego kroku i jego status są widoczne pod znacznikami.

**Zwiększ limit i kontynuuj** pojawia się tam, gdzie wyceniony krok się nie zmieścił. Kolejne wydatki poprzedza pełna nowa wycena i potwierdzenie; źródła, przypięte pytania i limit prób pozostają bez zmian. Ponowienie nieudanego kroku pozostaje w tej samej próbie. Wznowiony test rezerwuje tylko pozostałe pomiary, wraz z niewykorzystanym powtórzeniem nierozstrzygniętego porównania.

**Zakończ bez zmian** na wyniku, a **Odrzuć** na innych krokach, potwierdza odrzucenie wyłącznie oczekujących propozycji tej sesji. Nie zmienia innych zestawów i nie cofa zastosowanych zmian. Wycena nie ogłasza zapisu; potwierdzone decyzje odświeżają otwarte widoki agenta.

#### Historia usprawnień { #improvement-history }

Zakładka **Historia** agenta pokazuje jego sesje usprawniania, od najnowszej: kiedy każda się zaczęła i kto ją uruchomił, jak wypadła wybrana próba, co postanowiono i ile kosztowała.

Zakończona sesja - zachowana jako wersja robocza, opublikowana, odrzucona, anulowana albo zamknięta, bo zmienił się jej punkt wyjścia albo nikt nie poprowadził jej dalej przez siedem dni - otwiera kreator tylko do odczytu: każdy krok i jego szczegóły można otworzyć, a niczego nie da się zmienić ani opłacić. Jej ostatni krok mówi, co postanowiono, kto i kiedy, wymienia zmierzone zmiany z ich rozstrzygnięciem, mówi, co stało się z każdym napisanym dokumentem wiedzy i czy agenta pilnuje automatyczne sprawdzenie.

Sesja czekająca na Ciebie, na wyniku, zatrzymana albo zakończona błędem pozostaje otwarta: **Popraw** i jej wpis w historii prowadzą do niej, żeby wykonać następny krok, podnieść limit i kontynuować, wybrać próbę, ponowić nieudany krok albo ją odrzucić.

API odpowiada `409` na każdą zmianę zakończonej sesji, poza powtórzeniem anulowania albo odrzucenia, które ją zakończyło. `GET /{run_id}/changes` zwraca zmiany zmierzone w wybranej próbie. Odczyt sesji wymaga dostępu do odczytu agenta i `runs:view`; zmiana albo rozpoczęcie sesji wymaga też prawa edycji agenta. Jej zmiany i sugestie, które zostawia w Builderze, powstają z pytań datasetu, więc ich odczyt wymaga też dostępu do odczytu datasetu.

#### Pytanie Architekta { #asking-the-architect }

[Architekt](console.md#the-assistant) czyta sesje agenta, jego testowe runy i
pytania testowe, i wyjaśnia wynik prostymi słowami: co próba naprawiła, a co
zepsuła, czy zmianę potwierdziło ponowne zapytanie i jak zmieniły się pytania
wstrzymane. Odsyła do kreatora, zamiast go opowiadać.

Na każdym postoju mówi, co sesja znalazła, co zrobi następny krok i ile
kosztuje. Sesję uruchamia, wykonuje jej następny krok, ponawia, wybiera próbę,
przyjmuje, publikuje albo kończy tylko na Twoją prośbę; sesję, którą uruchomił,
można kontynuować w kreatorze, i odwrotnie.

Zapytany, co robić, poleca jeden krok i najpierw pyta. Każda zmiana, którą
wprowadza, czeka na Twoją zgodę na karcie, po jednym zdaniu o tym, co i
dlaczego; uruchomienie pokazuje koszt analizy i limit wydatków całej sesji, a
każdy kolejny krok swoją cenę. Woła te same akcje co kreator, jako Ty, więc
obowiązują te same sprawdzenia: zmieniony agent odmawia przyjęcia, chronione
środowisko czeka na swój check, a dziennik audytu zapisuje Ciebie, z
poświadczeniem Architekta obok.

### Wyszukiwanie wielu wariantów { #searching-many-variants }

Sesja może przeszukać wiele wersji instrukcji agenta, zamiast prosić o jedną
propozycję na próbę. Wybierz **Szukaj wariantów** przy starcie Popraw albo wyślij
`mode: "search"` z ustawieniami `search` do wyceny i do startu. Wyszukiwanie
potrzebuje co najmniej dziesięciu pytań treningowych w datasecie. Przy mniejszej
liczbie opcja jest wyłączona, a API odpowiada `422`.

Po **Zrozumieniu** kolejny krok uruchamia wyszukiwanie. Pomocnik pisze naraz
kilka pełnych wersji instrukcji. Każda wersja odpowiada na to samo losowanie
pytań treningowych próby, a jej odpowiedzi są oceniane. Następne wersje pomocnik
pisze na podstawie najlepszych i pytań, których wciąż nie przechodzą.
Wyszukiwanie nigdy nie czyta pytań odłożonych do sprawdzenia.

Wyszukiwanie kończy się na własnym budgecie, na limicie wariantów
(`max_variants`, domyślnie 40) albo po rundach, które nie znalazły nic lepszego
(`patience`, domyślnie 3). Najlepszy wariant, który wypada lepiej niż obecne
instrukcje, trafia do **Zmian** jako zwykłe zmiany, a jego sprawdzenie, wynik i
akceptacja działają jak w każdej próbie. Wynik z wyszukiwania to odsetek
spełnionych wymaganych kryteriów na pytaniach treningowych, a nie werdykt. W
**Zmianach**, przed sprawdzeniem, `PUT /{run_id}/search/choice` z `variant_id`
przenosi zamiast niego inny z trzech najlepszych wariantów. Gdy żaden wariant
nie wypada lepiej niż obecne instrukcje, sesja zatrzymuje się z `no_variant`.

Wyszukiwanie ma własny budget, `search.budget_usd`, w ramach limitu sesji, a
wycena startu dolicza do sumy ten budget i sprawdzenie znalezionego wariantu.
Wariant startuje tylko wtedy, gdy jego wycena, razem z kosztem przeczytania
dłuższych instrukcji, mieści się w tym, co zostało.
Każda odpowiedź ma limit dwukrotności swojej części wyceny, więc wyszukiwanie
może przekroczyć budget najwyżej o jeden oceniany wariant. Sesja pokazuje
wydatki wyszukiwania osobno od reszty.

Limit odpowiedzi obejmuje też koszt przeczytania dłuższych instrukcji wariantu,
a agent, którego dotychczasowe odpowiedzi nic nie kosztowały, dostaje limit w
wysokości ceny niewycenionego przypadku. Odpowiedź zatrzymana na własnym limicie
liczy się dla tego wariantu jako bez odpowiedzi; wyszukiwanie kończy dopiero
wyczerpany budget wyszukiwania, sesji albo miesięczny.

Zadanie oceniające przestaje zaczynać odpowiedzi, zanim skończy się czas jego
joba, przerywa odpowiedź trwającą tuż przed końcem joba i zachowuje to, na co
odpowiedziało; następne zadaje resztę, więc każde pytanie jest opłacone raz.
Zachowana odpowiedź na pytanie usunięte w międzyczasie odpada razem z nim. Przed każdym zadaniem wyszukiwanie sprawdza, czy osoba,
w której imieniu działa, nadal ma prawo edycji agenta, `runs:view` i prawo
uruchamiania datasetu; inaczej sesja zatrzymuje się tak, jak zrobiłaby to w
następnym kroku. Notatka podana przy **Spróbuj ponownie** trafia też do helpera, który
pisze warianty.

Treść wariantów, pisaną na podstawie pytań datasetu, czyta tylko ktoś, kto
mógłby uruchomić sesję - z prawem edycji agenta, `runs:view` i prawem
uruchamiania datasetu; pozostali widzą liczby. Pytanie, na które wariant nie
odpowiedział albo którego nie dało się ocenić, liczy się jako niezaliczone.

Rundę propozycji, na którą model nie odpowiedział - dostawca odmówił, przekroczył
czas albo był nieosiągalny - wyszukiwanie ponawia najwyżej trzy razy; potem
kończy się, bo helper nie mógł napisać więcej wariantów, a koszt nieudanych rund
wlicza się do jego wydatków. Wyszukiwanie bez postępu przez godzinę kończy się
błędem `stalled` i można je ponowić.

Domyślnie warianty ocenia sędzia datasetu na własnym modelu;
`grading_model_profile_id` ocenia je zamiast tego na tańszym albo lokalnym modelu.
Sprawdzenie po **Zmianach** zawsze ocenia sędzia datasetu. Odpowiedzi wariantów nie
są ewaluacjami: nie pojawiają się ani na karcie **Ewaluacje**, ani w porównaniach, a
sesja pokazuje, ile kosztowały.

Zadania wyszukiwania działają po jednym naraz w organizacji i nie zajmują miejsc
ewaluacji, a wyszukiwanie skilla dzieli to samo jedno miejsce. Treść skilla
przeszukuje się tak samo, a odpowiada jeden agent jego linii: zobacz [Wyszukiwanie
wariantów skilla](skills.md#searching-variants-of-a-skill).

### Propozycja nowego skilla { #proposing-a-new-skill }

Asystent może zaproponować **Warto utworzyć skill**, gdy procedura występuje w co najmniej trzech różnych odpowiedziach stanowiących materiał źródłowy. Każdy cytat musi występować w samej odpowiedzi; komentarze czytelników nie dowodzą powtarzającej się procedury. Karta pokazuje nazwę, opis, pełną treść, uzasadnienie i zweryfikowane cytaty. Ewaluacja przypina tymczasowy skill tylko do kandydata: nie tworzy rekordu skilla ani opublikowanej wersji.

**Przyjmij** (Accept) tworzy prywatny skill i przypina go do wersji roboczej agenta w jednej transakcji. Wymaga `skills:create` oraz edycji agenta. Bez uprawnienia tworzenia można czytać i sprawdzać propozycję, ale wyłączone Accept wyjaśnia powód. **Odrzuć** (Dismiss) niczego nie tworzy. **Cofnij** (Undo) usuwa przypięcie i zachowuje niezależny skill; kolejna akceptacja wykorzystuje go ponownie tylko wtedy, gdy nazwa i treść nadal pasują. Skill zawiera instrukcje i nie nadaje dostępu do narzędzi. Dodatkowy dostęp wymaga osobnych propozycji sprawdzanych przez politykę, z zatwierdzaniem narzędzi zapisujących.

Procedura z mniej niż trzech różnych odpowiedzi nie trafia do sugestii. Czeka w zakładce **Do decyzji**, w grupie Nowe skille, z pełną treścią. **Odrzuć** przenosi go do **Zdecydowane**, a Cofnij przywraca. **Utwórz skill** (Create skill) otwiera podgląd: nazwę, opis i treść można edytować, a ostrzeżenie mówi, na ilu odpowiedziach się opiera. **Utwórz skill** w podglądzie tworzy skill w bibliotece i przypina go do wersji roboczej agenta, nigdy do opublikowanej wersji. Wymaga tych samych uprawnień co Accept i nie wywołuje modelu. Drugie kliknięcie zwraca już utworzony skill.

Szacowany koszt uwzględnia pełną proponowaną treść dla każdej odpowiedzi kandydata i jej powtórzeń potwierdzających, oprócz historycznego kosztu odpowiedzi.

### Ulepszanie skilla { #improving-a-skill }

Skill czytany przez kilku agentów ulepsza się z jego własnej strony, jedną linię
naraz, jak opisuje [Poprawianie skilla](skills.md#improving-a-skill).

### Gdy błąd jest w skillu { #when-the-fault-is-in-a-skill }

Ten sam skill mogą czytać inni agenci, więc agent Improve nigdy go nie zmienia. Pomocnik czyta skille agenta: nazwę, opis i wersję każdego z nich oraz pełny tekst tych, których użyły dowody. Gdy runy pokazują, że skill jest błędny, pomocnik zgłasza problem dla tego skilla. Nie przepisuje tekstu skilla do instrukcji agenta. Wycena uwzględnia tekst skilli, który czyta pomocnik.

Zmiana, która powtarza 200-znakowy fragment powiązanego skilla, zostaje odrzucona, tak samo jak nowy skill z nazwą lub tekstem powiązanego skilla. Zgłoszony problem zostaje tylko wtedy, gdy wskazuje skill agenta i cytuje run, który użył wersji czytanej teraz przez agenta; cytaty z innych runów są z niego usuwane. Run, który dostał starszą wersję albo inny fork, nie jest dowodem przeciw tekstowi, który czyta pomocnik.

Kryterium należy do skilla tylko wtedy, gdy linia skilla podaje złą wartość lub regułę, więc agent nie mógłby go naprawić bez sprzeczności ze skillem - *Oferty są ważne 30 dni* wobec kryterium wymagającego 14. Pomocnik kopiuje tę linię razem z problemem, a problem zachowuje kryterium tylko wtedy, gdy tekst skilla zawiera tę linię, bez względu na odstępy, znaczniki list i wielkość liter.

Gdy skill tylko milczy albo tylko zabrania dodawania innych sekcji, a fakty potrzebne kryterium są w instrukcjach, kontekście lub wiedzy agenta, kryterium zostaje przy agencie: pomocnik proponuje zmianę agenta i może nadal zgłosić problem skilla jako radę. Werdykt odkłada na bok i liczy w **Wciąż blokowane przez skill** tylko kryteria samego skilla.

Krok Changes pokazuje te problemy w sekcji **Należy do skilla**. Każda karta zawiera problemy z cytatami oraz liczbę agentów czytających tę samą linię skilla. **Popraw X** otwiera Improve samego skilla z problemami z tej sesji jako dowodami startowymi. Jeśli agent korzysta z forka, ten Improve pracuje na forku; problemy przypiętego agenta trafiają do main. Bez prawa edycji skilla karta mówi, kogo poprosić.

Problem jest przekazywany tylko wtedy, gdy test skilla nie oceni żadnej z odpowiedzi, które cytuje: problem cytujący odpowiedź na pytanie zapisane w odłożonej części swojego datasetu albo na dowolne z własnych pytań testowych skilla w ogóle nie jest przekazywany, bo jego treść powstała także z tej odpowiedzi. Pomocnik skilla nigdy więc nie czyta tego, co jego test potem mierzy, a sesja skilla podaje, ile problemów pominięto (`seed_withheld`).

Dowodami skilla są też przeczytane przez sesję błędne odpowiedzi treningowe z jego użyciem: pytania testowe z zapisanej części treningowej datasetu tej sesji, na której sprawdzenie skilla nigdy nie mierzy. Tak uruchomiony Improve nie potrzebuje już do startu negatywnie ocenionych odpowiedzi z rozmów; kto nie może uruchamiać tego datasetu, żadnej z nich nie czyta.

Gdy agent jest za main, karta **Zaktualizuj do vN** albo **Dogoń main w forku** otwiera stronę skilla. Jeśli skilli nie da się odczytać, sekcja mówi o tym zamiast znikać.

### Sprawdzanie szkicu wiedzy { #checking-a-knowledge-draft }

W zakończonej sesji wybierz szkic i niezależne pytania na jego temat. Oszacowanie kosztu i potwierdzenie są oddzielne od akceptacji zmian agenta. Test porównuje **A**, wybrane zmiany agenta, z **B**, tymi samymi zmianami i szkicem. Osobny wynik zawiera zastrzeżenie **zakładając, że wyszukiwanie znajdzie ten fragment**: ten etap przekazuje fragment jako kontekst i nie sprawdza wyszukiwania.

Przypadki treningowe, rozmowy i tury źródłowe oraz znormalizowane kopie pytań źródłowych są wykluczane. Potrzeba co najmniej pięciu niezależnych pytań kontrolnych, które można ocenić; inaczej szkicu **nie można zmierzyć** i płatne sprawdzenie nie ruszy. Pełny szacunek obejmuje oba warianty i powtórzenia, obciąża limit sesji i dotyczy aktualnego szkicu oraz wybranych pytań.

**Bez źródła — sprawdź fakty** oznacza, że szkic nie ma istniejącego dokumentu źródłowego w bazie wiedzy. Poprawne odpowiedzi w teście nie dowodzą prawdziwości faktów. Sprawdź fragment w istniejącym dialogu tematu i samodzielnie zdecyduj o dodaniu. Test nie tworzy pliku kontekstu ani dokumentu bazy wiedzy i niczego nie publikuje. Po dodaniu dokumentu przez osobę nadal uruchamiają się zestawy zależne od bazy wiedzy.

Tymczasowe treści są usuwane po zakończeniu sprawdzenia lub zmianie szkicu. Zmiana szkicu unieważnia stary wynik. Usunięcie danych osoby źródłowej czyści także odpowiedzi testowe, uzasadnienia ocen i manifesty modeli. Anulowanie sesji anuluje jej sprawdzenia wiedzy. Koszt pozostaje zapisany po anulowaniu lub usunięciu danych.

Szkic zapisuje odciski wszystkich pytań wejściowych, także niecytowanych. Starszych szkiców bez pełnego pochodzenia nie można zmierzyć; najpierw przygotuj nowy szkic. Odciski i identyfikatory runów źródłowych są usuwane razem ze szkicem przy usuwaniu danych osoby.

#### Sprawdzenie rzeczywistego wyszukiwania { #checking-real-retrieval }

Wybierz **Sprawdź, czy wyszukiwanie go znajdzie**, aby porównać A z B z nakładką działającą wyłącznie w wyszukiwaniu. Szkic jest przeliczany na embeddingi wybranym modelem bazy wiedzy i dołącza do kandydatów zapytania tylko w danym runie. Nadal obowiązują ograniczenia organizacji, listy dozwolonych dokumentów, filtry, ranking i limity końcowych wyników. Nie powstaje tabela wektorowa, dokument ani plik kontekstu. Tymczasowe treści są usuwane również po błędzie lub anulowaniu.

Nowa naprawa jest potwierdzona tylko wtedy, gdy szkic dotarł do każdej potwierdzającej odpowiedzi kandydata w końcowym wyniku wyszukiwania. Inaczej wynik jest niekonkluzywny, nawet jeśli ocena odpowiedzi jest dobra; rzeczywiste odpowiedzi i oceny pozostają dostępne. Zignorowanie błędu narzędzia przez model nie zamienia błędu wyszukiwania w sukces.

Szacunek obejmuje dodatkowe wyszukiwania embeddingów i powtórzenia, a zamrożona cena każdej odpowiedzi kandydata zawiera jej część tych wyszukiwań, więc trwająca lub zastępowana odpowiedź rezerwuje też swoje wyszukiwania. Niedostępny lub niewyceniony model powoduje odmowę przed płatną pracą. Osoba nadal musi sprawdzić fakty i jawnie dodać dokument.

Ręczne testy i generowanie pytań testowych powiadamiają osobę, która je uruchomiła, o zakończeniu, także błędem. Ponowne dostarczenie zadania nie powiela powiadomienia. Testy podrzędne zestawu i sesji poprawy korzystają z powiadomienia procesu nadrzędnego. Preferencje tych zdarzeń znajdują się w **Ustawienia → Powiadomienia**. Otwarte strony testów i zbiorów danych odświeżają się przez strumień zmian po zatwierdzeniu wyniku.

Krok Zrozumienie w kreatorze pokazuje ograniczoną próbkę źródeł, zapisaną przyczynę, odpowiedź, komentarze oceniających i odnośnik do rozmowy. Nieznane przyczyny pozostają jawnie niesklasyfikowane. Krok Pytania testowe odczytuje przypiętą wersję pytań sesji i oznacza pytania treningowe oraz odłożone. Dzisiaj pokazuje punkt odniesienia dopiero po pomyślnym zakończeniu testu; pomiar częściowy lub nieudany nie jest przedstawiany jako gotowy wynik bazowy. Podgląd źródeł wymaga `runs:view`, ponownie sprawdza dostęp do baz wiedzy i usuwa dane uwierzytelniające z każdego pola tekstowego.

Dowody wysyłane do modelu pomocnika - pytania, odpowiedzi, komentarze oceniających, argumenty wywołań narzędzi i błędy - są redagowane tak samo, zanim wyjdą, więc cytaty, które zachowuje zmiana, też są zredagowane. Cytaty i podsumowania zapisane wcześniej są redagowane przy każdym odczycie.

Wszystko, co sugestia zapisałaby, a co cytuje dane uwierzytelniające - tekst instrukcji albo skilla, nazwa lub opis narzędzia, wartość pola, nowy skill, proponowany plik kontekstu albo treść skilla - jest pokazywane zredagowane i oznaczone `contains_credential`, a akceptacja, zastosowanie albo sprawdzenie jest odrzucane. Proponowany fragment można zedytować i zaakceptować bez tych danych; proponowany plik albo treść skilla się odrzuca, a zmianę wprowadza ręcznie. Konsola mówi o tym przy zmianie i wstrzymuje te akcje - akceptację, zastosowanie, sprawdzenie i wybór zmiany w kroku Zmiany w Improve - zanim cokolwiek zostanie wysłane.


Ekran akceptacji pokazuje numer następnej wersji i zmierzony wynik wybranej rundy. Oferta automatycznego sprawdzenia pojawia się tylko dla agenta bez zestawu sprawdzeń. Publikacja zapisuje identyfikator i numer wersji w sesji, więc ponowne otwarcie zakończenia prowadzi do tej publikacji także po kolejnej. Stare sesje bez zapisanego powiązania pokazują stan bez zgadywania wersji. Błąd odczytu sugestii pozwala ponowić odczyt; zastąpione sugestie są niedostępne zamiast bez końca się ładować. Chronione środowiska śledzące zmiany czekają na sprawdzenia, a przypięte zachowują obecną wersję.
