---
source_sha: "b43a4f85e300"
---

# MCP — narzędzia, których nikt tutaj nie musi pisać { #mcp-the-tools-nobody-here-has-to-write }

Serwery [Model Context Protocol](https://modelcontextprotocol.io) to odpowiedź
tej platformy na „nie da się napisać konektora do wszystkiego”.

Organizacja wskazuje serwer, jego narzędzia pojawiają się w Builderze i po naszej
stronie nie zmienia się żaden kod.

Wszystko w [katalogu capability](reference/capabilities.md) to kod, który
napisaliśmy i trzymamy na 100% pokrycia. Wszystko tutaj to URL, który ktoś
wkleił.

!!! info "To nie są alternatywy"

    **Capability** to właściwy kształt dla czegoś, co platforma musi
    zagwarantować — strażnika budżetu, sandboksa, retrievalu, który cytuje swoje
    źródła.

    **MCP** to właściwy kształt dla kilkudziesięciu produktów SaaS, z których
    firma akurat korzysta, gdzie jedyną liczącą się gwarancją jest „narzędzia są
    tymi, które opublikował dostawca”.

## Połączenie { #a-connection }

Jeden wiersz wskazujący zdalny serwer. Transport — streamable HTTP albo
server-sent events — jest wnioskowany z URL-a, więc serwer obsługujący wyłącznie
SSE, taki jak Atlassian, działa obok serwera na streamable HTTP i nie ma tu
niczego do konfigurowania.

|  |  |
| --- | --- |
| `name` | Zarazem prefiks narzędzi. Zobacz [Kolizje nazw](#name-collisions) |
| `url` | Sprawdzany pod kątem SSRF, zanim w ogóle wyślemy do niego żądanie |
| `auth_token` | Zapieczętowany w [vaulcie](secrets.md), nigdy nie zwracany przez żaden endpoint |
| `allowed_tools` | Lista dozwolonych albo null, czyli „wszystko, co serwer oferuje”. Powiązanie zawęża ją dalej — zobacz niżej |
| `is_enabled` | Wyłączenie bez utraty poświadczenia |
| `archived_at` | Kiedy zostało [zarchiwizowane](#archiving-a-connection), albo null |
| `include_instructions` | Wysyła modelowi własne instrukcje serwera z `initialize`. Trafiają jako informacja, na poziomie `none`, nigdy jako polecenia ([uprawnienia instrukcji](security.md#instruction-authority)). [Rozmowa głosowa](voice.md#what-a-call-can-use) je pomija. Domyślnie wyłączone - to tekst operatora serwera - włączane w oknie Edit połączenia |
| `mcp_apps` | Pokazuje stronę, z którą przychodzi narzędzie ([MCP Apps](#pages-a-tool-comes-with)), pod odpowiedzią w czacie webowym i pozwala jej wywoływać narzędzia tego serwera. Domyślnie wyłączone - strona to kod operatora serwera - włączane w oknie Edit połączenia |
| `last_status` | Co pokazało ostatnie odpytanie i kiedy |

!!! warning "Adres, do którego ten deployment nie może sięgać, zostaje odrzucony — i odmowa to mówi"

    URL, który rozwiązuje się na adres loopback, prywatny, link-local albo
    współdzielony CGNAT, taki, który nie rozwiązuje się wcale, taki, który niesie
    poświadczenia w userinfo, taki na schemacie innym niż `http`/`https` albo po
    prostu źle sformułowany, wraca jako **400** wskazujące `url` jako pole, które
    zawiniło — przy tworzeniu, przy edycji i przy starcie flow OAuth, zarówno
    osobistego, jak i na poziomie organizacji.

    Poza tym wskazuje **host**, nigdy URL: URL niesie klucz w query stringu,
    a zdanie wyjaśniające odmowę jest napisane w tym repozytorium, a nie jest
    tym, co parser URL-i miał do powiedzenia o wysłanym przez ciebie tekście.

    Kiedyś było to 500 bez szczegółów i traceback w logu, co czyta się jak awaria
    platformy, a nie jak adres do poprawienia
    ([#861](https://github.com/vstorm-co/agenticos/issues/861)) — self-hosting
    i wklejenie URL-a z `localhost` to przypadek zwyczajny, nie egzotyczny.

    Operator może pozwolić połączeniu sięgać do serwera we własnej sieci
    wdrożenia, na przykład do usługi compose albo serwera w VPN-ie lub
    tailnecie. W tym celu wpisuje jego host do
    [`OUTBOUND_PRIVATE_ALLOWLIST`](configuration.md#project-settings): dokładny
    host, sufiks z kropką na początku, taki jak `.corp.example` (który nie
    pasuje do samego `corp.example`), adres IP albo zakres CIDR, taki jak
    `10.1.2.0/24`. To ustawienie obejmuje też kroki HTTP workflow, konektory i A2A.
    `MCP_ALLOWED_HOSTS` przyjmuje te same formy, ale sięga tylko do MCP, więc
    użyj go, gdy nic innego nie ma sięgać do hosta. Host z listy może rozwiązywać się na adres
    prywatny, ale odpowiedzi loopback, link-local i metadanych są odrzucane, a nazwę
    z listy, która jeszcze się nie rozwiązuje, nadal można zapisać. URL nadal musi
    mieć `http` albo `https`.

    Do serwera z listy można też logować się przez OAuth. Taki serwer często
    sam prowadzi logowanie, więc jego wykrywanie, rejestracja klienta i
    żądania tokenów mogą sięgać do hostów z listy, i do żadnego innego adresu
    prywatnego. Każde żądanie nadal jest przypięte do adresu, który sprawdzono,
    a nazwa z listy, która odpowiada adresem loopback, link-local albo adresem
    metadanych chmury, jest odrzucana. Lista obowiązuje tylko łańcuch, który
    zaczyna się od hosta z listy: logowanie do serwera publicznego nigdy nie
    sięga do hosta z listy, nawet gdy jego metadane go wskazują.

    Każde konto we wdrożeniu może wtedy sięgnąć do każdego portu tego hosta.
    Wpisuj więc tylko serwer, który sprawdza token, i nigdy `localhost` ani
    usługi tego stacku, takiej jak `app`, `db` czy `redis`. Lista jest czytana
    przy zapisie połączenia oraz przy każdym logowaniu i odświeżeniu tokenu.
    Usunięcie hosta nie rozłącza zapisanego połączenia, ale połączenie OAuth
    do niego przestaje odnawiać token.

    Serwera, który mówi wyłącznie przez stdio, nie da się połączyć, bo
    połączenie to URL. Uruchom w sieci prywatnej most ze stdio na Streamable
    HTTP, wpisz host mostu na listę i połącz się z nim. Most musi sam sprawdzać
    token, bo każde konto może do niego sięgnąć.

### Osobiste albo dla całej organizacji { #personal-or-organization-wide }

Dwa rodzaje, i o tę różnicę właśnie chodzi. Okno połączenia pyta o to jednym
wyborem, prostymi słowami: **Jedno wspólne konto** - konfigurowane raz, zwykle
przez administratora na koncie serwisowym, i używane przez każdego agenta - albo
**Moje własne konto**, używane przez Ciebie i przez agentów ustawionych tak, by
działali w imieniu każdej osoby. Serwer z katalogu, do którego ludzie się logują
(Notion, Linear, Gmail), zaleca konto każdej osoby; serwer na klucz zaleca wspólne.

**Osobiste** (MCP servers → You) obejmuje jednego członka i jest osiągalne przez
jego własnego asystenta oraz przez agenta powiązanego z własnym kontem każdej
osoby, gdy to ona z nim rozmawia.

Jego poświadczenie jest zapieczętowane dla _członka_, a nie dla organizacji —
połączenie osobiste żadnej nie ma, a jego właściciel może należeć do kilku, więc
przypisanie go do tej, która była aktywna w chwili dodawania, sprawiłoby, że
token stałby się nieczytelny w momencie przełączenia.

**Organizacyjne** obejmuje organizację, jest bramkowane przez `mcp:manage` i jest
jedynym rodzajem, który spec opublikowanego agenta może wskazać _po id_.

Serwer organizacji może należeć do działu. W sekcji **Kto może z tego korzystać**
dialog podłączania proponuje **Wszyscy** - domyślnie - albo **Wybrane
osoby**, znajdowane przez wpisywanie; serwer staje się wtedy prywatny i
udostępniony każdej z nich na poziomie `use`. Oni i osoba, która go podłączyła,
widzą go i mogą go podpiąć; właściciele i administratorzy widzą każdy serwer.
Przycisk **Kto może z niego korzystać** przy serwerze zmienia to później. Agent,
który już go używa, działa dalej dla każdego, kto może go uruchomić: ten wybór
decyduje, kto może serwer wybrać, a nie kto dostaje przez niego odpowiedzi,
dlatego Builder oznacza go w sekcji
[skąd pochodzi wiedza agenta](departments.md#where-an-agents-knowledge-comes-from).

Opublikowany agent, który sięgałby po różne narzędzia zależnie od tego, czyja
sesja go zbudowała, nie dałby się ani przejrzeć, ani przemyśleć — i to jest cały
powód tego ograniczenia. Osobiste połączenie i tak dociera do agenta, jedną
drogą: powiązanie z [własnym kontem każdej
osoby](#whose-account-a-binding-speaks-through) wskazuje usługę, a ten, kto
rozmawia z agentem, dostarcza do niej własne połączenie.

```
GET  /api/v1/me/mcp-connections     personal
GET  /api/v1/mcp-connections        organization, requires mcp:manage; each server
                                    narrowed to groups only for them
GET  /api/v1/workflows/{id}/mcp-connections   the servers a step of this workflow may
                                    bind - for whoever may edit it (role or grant); name,
                                    tools, no URL or credential
POST /api/v1/mcp-connections/{id}/test   probe it, list its tools, store the status
GET  /api/v1/mcp-connections/{id}/sharing   who it is narrowed to, and the same
                                            grant routes as an agent's
```

### Dwie nazwy, i odpowiadają na różne pytania { #two-names-and-they-answer-different-questions }

Połączenie niesie **nazwę** i **prefiks narzędzi**, a ograniczony jest tylko ten
drugi. Prefiks to małe litery, cyfry i myślniki, unikalny wśród serwerów
organizacji, bo tyle może unieść nazwa narzędzia i to właśnie czyta model, zanim
którekolwiek wywoła. Nazwa jest dowolnym tekstem, jest opcjonalna i to ją widzi
człowiek.

Ten podział zaczyna się opłacać w chwili, gdy organizacja podłącza jedną usługę
dwa razy. Dwa konta Notion muszą być `notion` i `notion-2`, a żadne z nich nie
mówi, do którego workspace'u sięga; `Marketing workspace` i `Engineering
handbook` już tak.

!!! info "Prefiks nigdy nie znika"

    Gdziekolwiek pokazywana jest nazwa, obok pokazywany jest prefiks. Wywołania
    narzędzi w runie są zapisywane pod prefiksem, więc nazwa, która by go
    zastąpiła, zostawiłaby pytanie „dlaczego to wywołało `notion-2_search`” bez
    odpowiedzi na stronie, która nazywa konto. Wyczyść nazwę, a połączenie znów
    czyta się jako swój prefiks — dokładnie tak, jak robiło, zanim nazwę
    ustawiłeś.

Spec wskazuje połączenia organizacji w `mcp_servers`, po jednym wpisie na
powiązanie. Usunięcie połączenia, które agent wciąż wskazuje, odbiera agentowi
ten serwer, a nie runowi.

### Które narzędzia i kto o tym decyduje { #which-tools-and-who-decides }

Dwie listy dozwolonych i żadna nie unieważnia drugiej.

**Na połączeniu** `allowed_tools` to decyzja jednego administratora dla
wszystkich z nim powiązanych — narzędzia, po które ta organizacja w ogóle godzi
się sięgać na tym serwerze. **Na powiązaniu** zawęża się ona dalej, osobno dla
każdego agenta. Dzięki temu jeden serwer może obsłużyć agenta tylko do odczytu
i agenta edytującego, bez podłączania go dwa razy.

Przecinają się w czasie runu. Agent nie sięgnie po narzędzie, które połączenie
wyklucza — także po takie, które wykluczono już po opublikowaniu agenta:
powiązanie traci to narzędzie, a nie agent serwer. Null po którejkolwiek stronie
oznacza brak zawężenia z tej strony, więc powiązanie, które nie wymienia niczego,
dostaje to, na co pozwala połączenie — czyli to, co robiło każde powiązanie,
zanim to istniało.

Null na powiązaniu bierze więc też każde narzędzie, które serwer zyska później.
W Builderze przełącznik **Dodawaj narzędzia, które serwer zyska później** mówi,
które to z dwóch: włączony to null; wyłączony to lista dzisiejszych narzędzi, a
narzędzie dodane później zostaje poza nią. Zaznaczenie z powrotem wszystkich
narzędzi po zawężeniu daje dzisiejszą listę, nigdy null, a przełącznik da się
włączyć tylko przy wszystkich zaznaczonych - powiązanie nie umie powiedzieć „te,
i cokolwiek dojdzie”.

Builder wypisuje narzędzia serwera z jego **ostatniego udanego odpytania**,
zapisanego na połączeniu. Odpytanie wydzwania do zewnętrznej firmy i jest
bramkowane przez `connections:manage`; autor agenta ma `agents:edit` i potrzebuje
listy, z której wybiera, więc lista jest odczytywana, a nie pobierana.

Połączenie, którego nikt jeszcze nie odpytał, nie ma katalogu do zaoferowania —
lista wyboru mówi to wprost i kieruje na stronę serwerów, bo tam sprawdza się
połączenie. Powiązanie, które już wymienia narzędzia, pokazuje właśnie je, więc
to, z czym jest związane, pozostaje widoczne i wciąż można je zawęzić.

Z [wyszukiwaniem narzędzi](reference/capabilities.md#tool-search) kwalifikujące się
narzędzia MCP są ukryte, dopóki agent ich nie wyszuka. Ustawienia pozwalają odraczać
narzędzia MCP, narzędzia capability lub oba rodzaje oraz pozostawiać wybrane
przestrzenie nazw serwerów albo pojedyncze narzędzia widoczne od pierwszego żądania.
Te wykluczenia zmieniają moment pokazania schematu narzędzia; listy dozwolonych
narzędzi połączenia i powiązania nadal decydują, czy jest ono dostępne.

Nowe szablony AgenticOS i Architect odraczają także narzędzia capability, pozostawiając
pytania i narzędzia sandboxa widoczne od razu, oraz używają lokalnego wyszukiwania
BM25 z maksymalnie pięcioma wynikami. Istniejące opublikowane agenty zachowują
konfigurację; nowe wartości można przyjąć w ustawieniach wyszukiwania narzędzi.
Wyszukiwanie nie usuwa instrukcji ani historii rozmowy, a suma tokenów wejściowych
obejmuje wszystkie żądania do modelu.

Dostępność narzędzi przeglądarki zależy dodatkowo od stanu kart: otwieranie, czytanie
i lista kart pozostają dostępne do rozpoczęcia lub przywrócenia sesji. Zamykanie
i przełączanie wymagają otwartej karty, a działania na stronie — aktywnej karty.
Wyszukiwanie nie ujawnia działania niedostępnego w bieżącym stanie. Zmiany dostępności
mogą wpływać na cache promptu u dostawcy, więc sama mniejsza liczba schematów narzędzi
nie dowodzi niższego kosztu.

### Które wywołania czekają na człowieka { #which-calls-wait-for-a-person }

Dla zewnętrznego serwera `approval: none` przepuszcza wywołania, `writes` pyta przed
narzędziami bez `readOnlyHint: true`, a `all` także przed odczytami. Wskazówkę podaje
sam serwer; wybierz `all`, jeśli nie ufasz jego klasyfikacji. Zewnętrzny klient MCP,
np. Claude Code, stosuje własne ustawienia potwierdzania. Serwer samego AgenticOS
oznacza `destructiveHint: true` każde wywołanie, które w AgenticOS zawsze pyta osobę,
każdy zapis zadania lub rekordu tabeli, który może uruchomić agenta,
oraz każde delete, discard, end i publish, a jego instrukcje każą klientowi
potwierdzić je najpierw z osobą.

Powiązanie, które nie określa `approval`, pyta przed zapisami. Builder zapisuje
`writes` dla serwera, który sam powiąże, a spec w wersji 16 bez tego klucza odczytuje
go jako `writes`. Spec zapisany w wersji 15 lub wcześniejszej zachowuje `none` dla
powiązania, które niczego nie określało, więc zapisany agent działa tak jak dotąd.
W Builderze karta serwera pokazuje **Zmiany bez pytania**, gdy jego powiązanie ma
`none`, a dozwolone narzędzie zmienia coś bez pytania. Przejrzyj takie powiązania
i wybierz **Najpierw zapytaj** tam, gdzie zmiana powinna czekać na człowieka, albo
przełącz je wszystkie poleceniem
[`agenticos cmd mcp-approvals`](commands.md#moving-mcp-bindings-to-ask-before-writes).

Wersje, które publikuje, są zapisane jako opublikowane przez pierwszego Ownera
organizacji, z notatką, że utworzyła je komenda operatora.

Powiązanie platformy wymusza co najmniej `writes`. Zaufane wartości domyślne pozwalają
bez potwierdzenia wykonywać autoryzowane odczyty, przygotowywać wersje robocze,
zmieniać zwykłe zadania i rekordy tabel oraz tworzyć puste bazy wiedzy, projekty,
rozmowy, Skills, pliki Context i przypadki datasetów. Zapisy nadal deklarują
`readOnlyHint: false`: zmienia się zgoda, nie uprawnienia ani skutki operacji.
`prepare_solution` przygotowuje plan; `install_solution` nadal wymaga potwierdzenia.

Zmiany zadań nadal pytają, gdy mogą uruchomić lub przeplanować pracę agenta: aktywne
zadanie ma przypisanego agenta i następny krok Agent. Zadania ludzkie, zakończone,
anulowane, zablokowane i oczekujące nie uzyskują tego obowiązku. Ogólne aktualizacje
rekordów tablicy zadań stosują tę samą kontrolę, a zapis nadal wymaga odczytanej
rewizji. Upsert pyta, chyba że jawnie wybiera Person albo stan końcowy/oczekujący,
ponieważ może odtworzyć równolegle usunięty rekord. Zwykły zapis tabeli nie pyta
ponownie tylko dlatego, że nasłuchuje go wcześniej zatwierdzona automatyzacja.

Każda zmiana schematu, usunięcie, publikacja, przywrócenie zarchiwizowanego agenta,
App lub workflow, zmiana aktywnej wersji, promocja,
publiczny link App, rozstrzygnięcie Inboxa, wykonanie lub płatna operacja wymaga
nowej odpowiedzi. Dotyczy to testów, ewaluacji i kroków ulepszania, ingestii/sync,
testów połączeń, definicji automatyzacji i uruchamiania rutyn, środowisk agentów,
zmian profilu/modeli/embeddingów, zaproszeń oraz ustawień administracji i proaktywności.
W czacie internetowym tryb **Zatwierdzaj wszystko** zatwierdza każde dozwolone dla Ciebie wywołanie, w tym import plików projektu. Zapamiętane decyzje dla narzędzi i zgody rutyn tego nie umożliwiają. Własny język i preferencje interfejsu nadal nie wymagają zgody.

W Builderze użyj tarczy narzędzia lub kontroli grupy, aby wymagać zgody na operację
domyślnie wykonywaną bez pytania. `tool_approval`, z oryginalną nazwą narzędzia na
serwerze, zapisuje wybór: `required` pyta, a `never` omija zwykłą bramkę powiązania.
`all` pyta o każdą operację z domyślnym ustawieniem, również odczyty; obowiązkowe
minimum i warunkowa zgoda na pracę agenta wygrywają z `never`. Mieszana grupa pokazuje
**Dla każdego narzędzia** (Per tool). Nowe narzędzia podlegają polityce powiązania; niesklasyfikowane zapisy
platformy zachowawczo pytają.

Reguły obowiązują także w kanałach i akcjach rutyn. Nie nadają powiązanej tożsamości,
połączenia, dostępu do zasobu ani szerszych zakresów OAuth. Wyjątki pochodzą wyłącznie
z zaufanego katalogu platformy działającego w procesie; zdalny serwer nie uzyska ich
przez zadeklarowanie takich samych metadanych.

### Kto widzi wywołania narzędzia { #who-sees-a-tools-calls }

Narzędzie serwera może zwracać coś, czego agent potrzebuje, a czego jego
użytkownicy nie powinni czytać. Powiązanie ukrywa takie wywołania tak samo jak
[**Widoczne na czacie**](governance.md#hidden-tool-calls) przy narzędziu
capability. W Builderze oko obok tarczy narzędzia wybiera **Wszystko**, **Nazwa
i argumenty, bez wyniku** albo **Nic**. Spec trzyma ten wybór w
`tool_ui_visibility` powiązania, pod nazwą, jaką narzędziu nadaje serwer, i
zapisuje tylko ukryte narzędzia:

```yaml
mcp_servers:
  - account: organization
    connection_id: 7b1e…
    tool_ui_visibility:
      get_balance: redacted
      lookup_customer: private
```

Narzędzie, którego mapa nie wymienia, jest publiczne. Osoba, która może zobaczyć
konfigurację agenta, nadal widzi każde wywołanie. To ustawienie należy do
powiązania, nie do serwera: to, co serwer zapisze we własnej definicji
narzędzia, jest zastępowane, więc serwer nie może ani ukryć własnych wywołań,
ani pokazać tych, które ukrył autor. Ma je tylko
powiązanie organizacji. Powiązanie osobiste i własny serwer platformy go nie
mają, bo ich wywołania działają kontem osoby, która pyta, a ona powinna widzieć,
co zrobiono w jej imieniu. Propozycja ulepszenia nigdy go nie zmienia.

### Przez czyje konto mówi powiązanie { #whose-account-a-binding-speaks-through }

Powiązanie jest jednego z dwóch rodzajów, a Builder pyta, którego, w ustawieniach
serwera, które pokazują też Twoje własne konta w tej usłudze.

**Konto organizacji** (`account: organization`) wskazuje jedno z połączeń
organizacji i odpowiada za wszystkich, na każdej powierzchni. To ustawienie
domyślne i to wobec niego przegląda się agenta.

**Własne konto każdej osoby** (`account: personal`) wskazuje zamiast tego usługę
z katalogu — `catalog_key: notion` — i żadnego połączenia. Kto rozmawia
z agentem, podłącza swój własny Notion w MCP servers → You, a agent mówi do
Notion jako on: w dashboardzie, w wiadomości prywatnej i w kanale tak samo. Ślad
audytowy po stronie Notion mówi wtedy, kto co zrobił — czego współdzielone konto
serwisowe nigdy nie potrafi.

Kontem jest autor _tej wiadomości_, nigdy autor wątku. Ania pyta na `#ops`
i dostaje odpowiedź ze swojego Notion; Bartek zadaje to samo pytanie w tym samym
wątku i dostaje swoją albo słyszy, że ma podłączyć konto. Wątek nie jest granicą,
którą czyjekolwiek poświadczenia powinny przekraczać — gdyby pierwsza osoba,
która się podłączy, odpowiadała za wszystkich po niej, podpięcie Notion w kanale
oddawałoby go kanałowi.

!!! info "Gdzie nikt nie rozmawia, narzędzi nie ma — i agent to mówi"

    Klucz API bez [jawnego delegowania MCP](api.md#explicit-personal-mcp-delegation), osadzony widget, harmonogram, trigger i nadawca z kanału, który
    nie powiązał swojego konta czatu, nie mają konta, przez które mogliby mówić.
    Run idzie dalej bez tego serwera, z nietkniętymi pozostałymi powiązaniami,
    a do jego instrukcji dokładany jest jeden wiersz mówiący, której usługi
    brakuje i dlaczego — więc gdy ktoś poprosi o Notion, agent odpowie linkiem,
    który go podłącza (`/mcp-servers?connect=notion`), albo zdaniem „najpierw
    wyślij `/link` do tego bota”, gdy brakującym elementem jest konto czatu.


    Czat w dashboardzie pyta wtedy, gdy agent potrzebuje usługi, nie wcześniej.
    Usługa, której osoba nie podłączyła albo musi autoryzować ponownie, trafia
    do modelu jako `connect_account`: gdy pytanie
    wymaga Notion, run zatrzymuje się na karcie z przyciskiem podłączenia, a po
    podłączeniu konta ten sam run idzie dalej z narzędziami Notion. Pominięty,
    idzie dalej bez nich. Kontrolki czatu wypisują też osobiste usługi agenta
    wraz z ich statusem, więc nowy członek widzi, co podłączyć, jeszcze zanim
    zapyta. Zobacz [stronę konsoli](console.md#chat).

Prefiksem narzędzi osobistego powiązania jest klucz katalogowy, niezależnie od
tego, jak każdy nazwał swoje połączenie, więc agent przedstawia wszystkim
`notion_search`. `allowed_tools` na powiązaniu to sufit ustawiony przez
administratora; własne połączenie danej osoby może zawęzić dalej, a jedno
z drugim się przecina.

!!! warning "Trzy rzeczy, których publikacja odmawia"

    Osobiste powiązanie z kluczem, którego katalog nie ma — nic nigdy nie
    dopasowałoby do niego połączenia członka. Dwa osobiste powiązania z jedną
    usługą — te same narzędzia dwa razy pod jedną nazwą. I osobiste powiązanie,
    którego klucz jest zarazem nazwą połączenia organizacji powiązanego z tym
    samym agentem, co postawiłoby dwa serwery pod jednym prefiksem; Pydantic AI
    odrzuca zduplikowane nazwy narzędzi i tura się przerywa.

!!! note "Kolizja, która dociera do runa, zostaje zawężona, a nie utracona"

    Publikacja to punkt w czasie, a nazwę połączenia można później edytować, więc
    agent opublikowany przed tym sprawdzeniem albo taki, którego połączenie
    przemianowano na kolidującą nazwę, wciąż może dotrzeć do runa z dwoma
    serwerami pod jednym prefiksem. Taki run zatrzymuje pierwszy z nich, który
    odpowie na odpytanie, resztę odrzuca i mówi modelowi, który serwer jest w tej
    turze niedostępny — a gdy oba noszą jedną nazwę, przez które powiązanie mówi
    — zamiast gubić to w wierszu logu, którego nikt nie czyta. Naprawą po stronie
    autora jest przemianowanie jednego z dwóch połączeń.

Agent może powiązać usługę na oba sposoby — firmowe Notion z podręcznikiem
_i_ własne Notion każdej osoby — o ile połączenie organizacji nie nosi nazwy
klucza katalogowego, bo to ten prefiks dostaje własne konto każdej osoby.

### Kilka kont jednego serwera { #several-accounts-of-one-server }

Jeden agent może naraz czytać firmową skrzynkę i `info@`. Do osoby, która ma
kilka własnych kont w jednej usłudze, agent sięga przez **każde z nich**: konto
oznaczone przez nią jako główne w MCP servers → You (a bez tego to podłączone
jako pierwsze) zachowuje zwykły prefiks, `outlook_send`, a każde kolejne dokłada
swoją etykietę, `outlook_info_send` (dwie etykiety, które w nazwie narzędzia
brzmią tak samo, `Sales US` i `Sales-US`, rozróżnia krótki identyfikator konta
przy drugiej). Które to konta, decyduje osoba tym, co
podłączy - powiązanie tego nie zawęża.

Konta organizacji wiążą się obok siebie tak samo: każde jej połączenie z serwerem
to osobne powiązanie pod własną nazwą i z własnymi narzędziami. W Builderze
ustawienia serwera wypisują powiązane konta z przyciskiem
**Dodaj kolejne konto** (Add another account). W sekcji **Narzędzia** wybierz konto, którego narzędzia i zatwierdzenia
chcesz zmienić. Pozostałe konta pozostają bez zmian. Gdy run sięga do jednej
usługi przez więcej niż jedno konto, jeden
wiersz jego instrukcji wymienia każde konto obok jego prefiksu i każe modelowi
dopytać, gdy nie wiadomo, o które konto chodzi.

Drugie konto w serwisie musi mieć nazwę: jego etykieta odróżnia oba konta w każdym
wyborze i zatwierdzeniu, więc formularz prosi o nią przed połączeniem, a API
odrzuca nienazwane drugie konto na polu `label`.

Zatwierdzenie mówi potem, które konto działa. Wywołanie przez połączenie z
etykietą albo przez jedno z kilku kont w tym samym serwisie niesie nazwę tego
konta: czat, Activity i dashboard pokazują ją obok akcji, wiadomość w Slacku lub
Telegramie pyta o zgodę „to _send in Gmail_ as _Work_”, a e-mail z prośbą o
zatwierdzenie podaje ją po nazwie narzędzia. Jedno konto bez etykiety nie ma od
czego się odróżniać, więc nic nie jest dodawane.

Okno narzędzi połączenia pokazuje **tylko odczyt** dla jawnego `readOnlyHint: true`, **może zmieniać dane** dla jawnego false oraz **brak deklaracji**, gdy deklaracji nie ma lub starszy test jej nie zapisał. Polityka `writes` traktuje brak metadanych ostrożnie; nie dowodzi on zapisu. Ponownie przetestuj starsze połączenie, aby odświeżyć deklaracje. Klasyfikacja jest niezależna od zaufania do deklaracji serwera w izolowanych ewaluacjach.

## Uwierzytelnianie { #authentication }

Trzy tryby — i to jedyne, co naprawdę różni serwery między sobą.

=== "Brak"

    Przeważnie publiczne serwery z dokumentacją — serwer dokumentacji Cloudflare
    nie potrzebuje żadnych poświadczeń.

=== "Token"

    Token bearer wklejony raz i zapieczętowany.

    Każdy wpis w katalogu niesie własną podpowiedź, skąd go wziąć, bo ogólne
    instrukcje są głównym powodem, dla którego konfiguracja tokena się nie udaje.

    `PATCH` z `auth_token: ""` go czyści.

    Jeśli zarządzasz MCP w organizacji, wybierz **Serwery osobiste** na liście
    serwerów. Podaj nazwę, prefiks narzędzi i adres HTTPS. Dodaj zmienne wraz
    z nagłówkami i etykietami, po czym wybierz **Opublikuj**. Użytkownicy łączą
    się z poziomu galerii. Wpisz tu tylko definicje pól. Edycja lub wycofanie
    unieważnia dotychczasowe zgody, nawet gdy opublikujesz tę samą definicję.

    Jeśli serwer wymaga kilku nagłówków, administrator instalacji może dodać
    `personal_fields` do wpisu z tokenem w `backend/app/core/catalog/mcp_servers.json`.
    Ustaw stały adres HTTPS dla Streamable HTTP. Każdy element określa zmienną
    i nagłówek.
    Możesz też ustawić `description`, `type` (`text` lub `password`), `required`
    i `sensitive`. Domyślnie pola są wymagane i maskowane jak hasła. Zdefiniuj
    do dwunastu unikatowych pól, w tym przynajmniej jedno wymagane.

    W przypadku Atlassian przypisz `JIRA_PAT` do `X-Atlassian-Jira-Personal-Token`
    i `CONFLUENCE_PAT` do `X-Atlassian-Confluence-Personal-Token`. Używaj nazw
    nagłówków w formacie `X-<przestrzeń nazw>-<nazwa>`. Każdy segment może zawierać
    litery ASCII i cyfry, a segmenty muszą być rozdzielone pojedynczymi łącznikami.
    Nazwa może mieć najwyżej 80 znaków. Przy porównywaniu nazw wielkość liter nie
    ma znaczenia. Zastrzeżone nazwy i prefiksy to `X-Forwarded-*`, `X-Real-IP`,
    `X-Original-*`, `X-Rewrite-*`, `X-HTTP-Method*`, `X-Method-Override`,
    `X-Accel-*`, `X-Envoy-*` i `X-AgenticOS-*`.
    Standardowe nagłówki, takie jak `Authorization`, `Host` i `Cookie`, są również niedostępne.

    Każdy użytkownik wpisuje własne wartości. Konsola wysyła `auth_fields`
    i `field_revision` z katalogu. Sejf szyfruje cały zestaw wraz z polami
    tekstowymi. Przy wymianie ponownie podaj wszystkie wymagane wartości.
    Zmiana adresu lub przypisania nagłówków unieważnia poprzednią zgodę.
    Przekierowanie nie przeniesie nagłówków na inną ścieżkę ani do innego hosta.

=== "OAuth 2.1"

    Większość serwerów biznesowych — Notion, Linear, Atlassian, Asana — zwraca
    `401` z nagłówkiem `WWW-Authenticate` wskazującym metadane protected-resource
    z RFC 9728, i stamtąd rusza flow.

    1. **Wykrycie** — odpytaj serwer, ustal jego authorization server, pobierz
       metadane RFC 8414.
    2. **Rejestracja** — dynamiczna rejestracja klienta wg RFC 7591. AgenticOS
       rejestruje publicznego klienta z PKCE, jeśli serwer autoryzacji ogłasza
       obsługę `none` i nie obsługuje `client_secret_post`. Serwer bez endpointu
       rejestracji — tak jest u HubSpota — odmawia
       w tym miejscu i jedyna droga dalej to klient zarejestrowany u providera
       ręcznie: dialog podłączania przyjmuje jego client ID i, jeśli jest
       wymagany, secret w sekcji *Własny klient*. Zarejestruj u providera redirect
       URL dokładnie w pokazanej postaci.
    3. **Zgoda** — URL autoryzacji z PKCE, ze `state` i wskaźnikiem zasobu wg
       RFC 8707; przeglądarka idzie pod ten adres.
    4. **Wymiana** — callback wymienia kod na tokeny, po czym przekierowuje
       przeglądarkę z powrotem na stronę MCP servers, która mówi, czy się udało.
       To jedyne miejsce, w którym można przekazać wynik: człowiek patrzy na
       stronę, na którą sam nie wszedł.
    5. **Odświeżenie** — gdy access token wygaśnie.

```mermaid
sequenceDiagram
    participant O as An operator
    participant P as AgenticOS
    participant S as The MCP server
    participant A as Its authorization server
    P->>S: connect
    S-->>P: 401 + WWW-Authenticate (RFC 9728)
    P->>S: fetch protected-resource metadata
    P->>A: fetch RFC 8414 metadata, then register (RFC 7591)
    P-->>O: a PKCE consent URL
    O->>A: consents in a browser
    A-->>P: callback with the code
    P->>A: exchange for tokens, refresh later
    P-->>O: back to the MCP servers page, with the outcome
```

### Sprawdzany jest każdy URL w tym flow, nie tylko ten, który wpisałeś { #every-url-in-that-flow-is-checked-not-just-the-one-you-typed }

!!! danger "Discovery oznacza, że większość adresów, pod które dzwonimy, wybiera zdalny serwer"

    Kiedyś wystarczyło podłączyć jeden wrogi serwer: nazwa mogła odpowiedzieć
    adresem publicznym na sprawdzenie i prywatnym na żądanie, które po nim szło
    ([#860](https://github.com/vstorm-co/agenticos/issues/860)).

    Adres, który przeszedł sprawdzenie, jest teraz adresem, z którym nawiązywane
    jest połączenie.

Żądanie idzie na rozwiązany adres IP, z oryginalnym hostem w nagłówku `Host`
i w TLS SNI, więc certyfikat wciąż jest weryfikowany wobec nazwy i nic nie
rozwiązuje jej po raz drugi.

Ta druga połowa ma tu większe znaczenie niż gdziekolwiek indziej w produkcie.
Adres, który wpisuje operator, to dopiero pierwszy przeskok — authorization
server, token endpoint, registration endpoint i każde przekierowanie po nich są
wskazywane przez własne dokumenty discovery zdalnego serwera. Nikt w twojej
organizacji nie musiał być atakującym.

Przekierowania są podążane po jednym przeskoku, z limitem pięciu, każde
z własnym sprawdzeniem. `302` na nowy host jest rozwiązywane od nowa, a nie brane
na wiarę.

Gdy nazwa odpowiada kilkoma adresami, każdy z nich jest sprawdzany
i zachowywany, a po adresie, który odrzuci połączenie, idzie następny — to samo,
co zwykły klient dostaje z resolvera, bez pytania DNS po raz drugi. Nazwa
odpowiadająca jednym adresem publicznym i jednym prywatnym zostaje odrzucona
**w całości**, a nie zawężona do swojej publicznej połowy.

Zostają dwa brzegi, oba wąskie i oba celowe:

- **URL zgody** jest sprawdzany, a potem przekazywany czyjejś przeglądarce, która
  rozwiązuje go sama. Nie ma tu czego przypinać.
- **Własny URL połączenia** jest sprawdzany przy zapisie i rozwiązywany ponownie,
  gdy agent działa — wpisuje go operator, więc przestawienie go wymaga bycia
  operatorem. Host z listy (`OUTBOUND_PRIVATE_ALLOWLIST` albo
  `MCP_ALLOWED_HOSTS`) też jest rozwiązywany, a każda odpowiedź sprawdzana:
  odpowiedź prywatna przechodzi tylko dla hosta, który lista dopuszcza, odpowiedź
  loopback lub metadanych nigdy, a host wpisany po nazwie, który jeszcze się nie
  rozwiązuje, nadal można zapisać. Żądania OAuth połączenia, którego własny host
  jest na liście, mogą sięgać do hostów z listy, przypięte jak każdy inny
  krok.

Nic, co wybiera _model_, w ogóle nie dociera do tego sprawdzenia — i nie powinno:
URL wybrany przez agenta należy do `safe_download` z Pydantic AI.

!!! info "Za proxy wyjściowym łączy się proxy"

    `HTTP_PROXY` i `HTTPS_PROXY` są respektowane, bo deployment wymuszający proxy
    wyjściowe straciłby inaczej MCP OAuth w całości — a takie proxy samo w sobie
    jest kontrolą ruchu wychodzącego.

    Na tej ścieżce przypiętym adresem jest to, o co proxy jest *proszone*, żeby
    osiągnąć (`CONNECT 93.184.216.34:443` albo linia żądania w formie absolutnej
    dla zwykłego HTTP), a nie to, z czym łączy się ten proces, więc gwarancja
    kończy się na proxy. TLS wciąż jest end to end, więc certyfikat wciąż jest
    weryfikowany wobec oryginalnej nazwy.

    Proxy z polityką odrzucającą goły adres odrzuci te żądania; wiersz logu
    zapisywany, gdy proxy jest skonfigurowane, jest po to, by ta awaria dała się
    odczytać.

### Gdy krok się nie powiedzie { #when-a-step-fails }

Krok, który się nie powiedzie, mówi, **który krok się poddał i jakiej klasy rzecz
podniosła wyjątek**, nigdy tego, co napisał klient po drugiej stronie.

`httpx2` wstawia w swój komunikat żądanie, które zawiodło, a te dwa żądania to
rejestracja klienta i przyznanie tokena — więc zacytowanie go przeniosłoby do
przeglądarki token endpoint, osiągany z poświadczeniami. Błąd pydantica nad
nieczytelną odpowiedzią z tokenami odbija payload, który odrzucił, czyli właśnie
tokeny. Jedno i drugie zostaje w logu serwera, bo tam operator i tak zagląda.

**Dokument discovery wskazujący URL, którego w ogóle nie da się zażądać, to
odpowiedź tego samego rodzaju**: **400** mówiące, który endpoint był bezużyteczny
i że jest źle sformułowany.

To odmowa odrębna od „ten serwer skierował flow na zablokowany adres”. Jedna
mówi, że serwer wycelował nas tam, gdzie ten deployment nie pójdzie, druga — że
zapisał adres, którego nic nie wybierze; zgłoszenie jednej jako drugiej byłoby
pewnym siebie twierdzeniem o tym, po czyjej stronie leży wina.

Bezużyteczna podpowiedź `WWW-Authenticate` kończy tego _kandydata_ w discovery,
a nie całe flow, bo idące po nim URI well-known wywodzą się z URL-a wpisanego
przez operatora i mogą jak najbardziej odpowiedzieć.

Do [#889](https://github.com/vstorm-co/agenticos/issues/889) było to 500 z pustym
ciałem: `httpx2.InvalidURL` nie dziedziczy po `httpx2.HTTPError`, więc żaden
z catchów w tym flow go nie widział — i żadne sprawdzenie tutaj widzieć nie
mogło, bo URL zostaje odrzucony w trakcie budowania żądania, ponad sprawdzeniem
SSRF i ponad klientem z przypiętym adresem. To, czego parser nie umiał odczytać
(`Invalid port: 'client_secret=…'`), jest własnym tekstem zdalnego serwera
i zostaje w logu razem z resztą.

!!! warning "Połączenie OAuth organizacji wciąż jest czyjąś zgodą"

    `POST /mcp-connections/oauth/start` tworzy połączenie, którego właścicielem
    jest organizacja — i po to właśnie jest współdzielone konto serwisowe. Ale
    zgoda u providera pozostaje zgodą *osoby, która ją wyraziła*: odebranie jej
    tam dostępu zatrzymuje działanie serwera organizacji do czasu ponownej
    autoryzacji.

    Wyrażaj zgodę z konta, które kontroluje organizacja.

### Trzy zasady dotyczące tokenów { #three-rules-about-tokens }

**Token nigdy nie podąża za przeniesionym URL-em.** Edycja URL-a połączenia
kasuje jego payload OAuth, oczekujące flow i odwzorowane scope'y — tak samo
w połączeniach osobistych, jak i organizacji — więc połączenie czyta się jako
„wymaga ponownej autoryzacji”, zamiast wysyłać token wydany dla jednego hosta do
innego.

W wierszu organizacji jest to zarazem granica między administratorami: posiadacz
`mcp:manage`, który przestawia połączenie autoryzowane przez innego, nie może
sprawić, żeby platforma dostarczyła ten token na nowy host.

Statyczny token integracji też zostaje przy swoim hoście. Przeniesienie
połączenia na inny host wymaga ponownego podania tokenu w tym samym zapisie albo
pustego, żeby go wyczyścić; nowa ścieżka na tym samym hoście go zachowuje.

**Wyłączone połączenie nie wydaje tokenów nigdzie.** Ścieżka narzędzi agenta je
pomija i portale triggerów też — wywołujący, który zachował `connection_id`
triggera, nie będzie dalej wyliczał repozytoriów ani rejestrował hooków
poświadczeniem, które administrator wyłączył. Run, który już trwa, czyta
połączenie ponownie przed każdym wywołaniem narzędzia: gdy je wyłączono albo
zarchiwizowano, następne wywołanie kończy się błędem narzędzia i nic nie trafia
do serwera.

**Usunięcie połączenia zwalnia to, co przez nie zarejestrowano.** Każdy
[trigger zdarzeniowy](triggers.md), którego webhook u providera zarejestrowano
automatycznie tokenem tego konta, ma ten hook wyrejestrowany — best-effort,
dopóki token jeszcze istnieje — i wraca do ręcznego dostarczania. URL i sekret
triggera nadal obowiązują, więc ręczne skierowanie na niego providera dalej
działa.

Flow podłączania w portalu GitHuba jest też świadome aktualizacji w drugą stronę:
organizacja, która podłączyła wpis katalogowy GitHuba jako zwykłe połączenie
z tokenem bearer, zanim istniało flow OAuth, dostaje ten sam wiersz autoryzowany
ponownie w miejscu — odnajdywany po swoim kluczu katalogowym, niezależnie od
nazwy — zamiast odmowy albo duplikatu, a token bearer działa dalej, dopóki nie
wyląduje nowa zgoda.

### Weryfikacja tożsamości członka { #verify-member-identity }

W ustawieniach połączenia organizacji włącz **Informuj serwer, kto pyta**,
aby wysyłać opcjonalny nagłówek `X-AgenticOS-Identity`. Ustawienie jest
domyślnie wyłączone i dotyczy dokładnie skonfigurowanego adresu HTTPS z
transportem
Streamable HTTP lub SSE. Zmiana adresu wymaga ponownej zgody. Nagłówek
uzupełnia zwykłe uwierzytelnianie połączenia i zawiera nowy JWT ES256 w
każdym żądaniu.

Poświadczenie zawiera stały identyfikator członka (`sub`), zweryfikowany
adres `email`, opcjonalną nazwę wyświetlaną (`name`), identyfikator
organizacji (`org`), identyfikator i nazwę agenta (`agent`), identyfikator
głównego runu (`run`) i `surface` (`dashboard`, `channel`, `api` lub `page`).
W powiązanym kanale liczy się autor wiadomości. Runy API wskazują zalogowanego
członka lub wystawcę klucza API z delegacją `mcp:personal:use`. MCP Apps podają
bieżącego odbiorcę strony. Wywołania agenta w [pokoju](console.md#rooms) nie
wskazują nikogo, bo odpowiedź trafia do wszystkich jego uczestników.
Żądania bez uprawnionej tożsamości członka zawierają tylko zwykłe
uwierzytelnienie połączenia.

Sprawdzaj dane uwierzytelniające połączenia przy każdym żądaniu. Weryfikuj
JWT za pomocą publicznego JWKS pod adresem
`<PUBLIC_BASE_URL>/.well-known/agenticos/identity-jwks.json`. Skonfiguruj
zaufanego wystawcę (`PUBLIC_BASE_URL`), dokładny adres punktu końcowego jako
odbiorcę i organizację dla uwierzytelnionego połączenia. Dopuść tylko ES256,
wymagaj `typ=agenticos-identity+jwt`, wybierz klucz według `kid` i zweryfikuj
`iat`, `nbf` oraz `exp`. Dopuść najwyżej 30 sekund różnicy zegarów i odrzuć
okres ważności dłuższy niż pięć minut. Po weryfikacji zapisz `(iss, jti)`
atomowo we współdzielonym magazynie do wygaśnięcia z uwzględnieniem różnicy
zegarów. Odrzucaj powtórzenia oraz błędy weryfikacji lub magazynu. Powiąż
lokalne konta według `(iss, org, sub)` i zastosuj uprawnienia serwera. Jeśli
narzędzie wymaga tożsamości członka, odrzuć żądanie bez poświadczenia.

Przykłady korzystają z PyJWT z rozszerzeniem do kryptografii lub z jose
oraz ze współdzielonego Redis. Zaimplementuj `authenticate_connection` /
`authenticateConnection`, aby zweryfikować token Bearer lub OAuth i powiązać
z nim skonfigurowanego wystawcę i organizację.

```python
import time
import jwt
ISSUER = "https://agenticos.example.com"
AUDIENCE = "https://mcp.example.com/mcp"
ORG = "27d291dd-b5ab-489d-be27-f72eba90aac0"
SKEW = 30
jwks = jwt.PyJWKClient(
    f"{ISSUER}/.well-known/agenticos/identity-jwks.json", lifespan=3600, timeout=5
)
def verify_identity(headers, redis):
    authenticate_connection(headers)  # Application code. Raises on failure.
    token = headers["X-AgenticOS-Identity"]
    header = jwt.get_unverified_header(token)
    if header.get("typ") != "agenticos-identity+jwt" or header.get("alg") != "ES256":
        raise ValueError("Unexpected assertion type or algorithm")
    if not isinstance(header.get("kid"), str) or not header["kid"]:
        raise ValueError("Missing key ID")
    claims = jwt.decode(
        token,
        jwks.get_signing_key(header["kid"]),
        algorithms=["ES256"],
        issuer=ISSUER,
        audience=AUDIENCE,
        leeway=SKEW,
        options={
            "strict_aud": True,
            "require": ["iss", "aud", "sub", "org", "iat", "nbf", "exp", "jti"],
        },
    )
    if (
        claims["org"] != ORG
        or not claims["sub"]
        or not claims["jti"]
        or not all(type(claims[k]) is int for k in ("iat", "nbf", "exp"))
        or not claims["iat"] <= claims["nbf"] < claims["exp"] <= claims["iat"] + 300
    ):
        raise ValueError("Invalid member assertion")
    ttl = max(1, claims["exp"] + SKEW - int(time.time()) + 1)
    if not redis.set(f"mcp:identity:{ISSUER}:{claims['jti']}", "1", nx=True, ex=ttl):
        raise ValueError("Replayed member assertion")
    return claims
```

```typescript
import { createRemoteJWKSet, jwtVerify } from "jose";
import type { RedisClientType } from "redis";
const issuer = "https://agenticos.example.com";
const audience = "https://mcp.example.com/mcp";
const org = "27d291dd-b5ab-489d-be27-f72eba90aac0";
const skew = 30;
const jwks = createRemoteJWKSet(
  new URL(`${issuer.replace(/\/+$/, "")}/.well-known/agenticos/identity-jwks.json`),
  { cacheMaxAge: 3_600_000, timeoutDuration: 5_000 },
);
async function verifyIdentity(headers: Headers, redis: RedisClientType) {
  await authenticateConnection(headers); // Application code. Throws on failure.
  const token = headers.get("X-AgenticOS-Identity");
  if (!token) throw new Error("Missing member assertion");
  const { payload, protectedHeader } = await jwtVerify(token, jwks, {
    algorithms: ["ES256"],
    typ: "agenticos-identity+jwt",
    issuer,
    audience,
    clockTolerance: skew,
    maxTokenAge: 300,
    requiredClaims: ["sub", "org", "iat", "nbf", "exp", "jti"],
  });
  const { aud, sub, iat, nbf, exp, jti } = payload;
  if (
    !protectedHeader.kid || aud !== audience || payload.org !== org ||
    typeof sub !== "string" || !sub || typeof jti !== "string" || !jti ||
    typeof iat !== "number" || typeof nbf !== "number" || typeof exp !== "number" ||
    ![iat, nbf, exp].every(Number.isInteger) || iat > nbf || nbf >= exp || exp - iat > 300
  ) {
    throw new Error("Invalid member assertion");
  }
  const ttl = Math.max(1, exp + skew - Math.floor(Date.now() / 1000) + 1);
  if (!(await redis.set(`mcp:identity:${issuer}:${jti}`, "1", { NX: true, EX: ttl }))) {
    throw new Error("Replayed member assertion");
  }
  return payload;
}
```

Aby obrócić klucz podpisujący, uruchom na wdrożeniu
`agenticos keys rotate-identity`. Pierwszy klucz działa od razu, a kolejne są
publikowane godzinę przed aktywacją. Przechowuj JWKS w pamięci podręcznej
najwyżej godzinę. Poprzedni klucz pozostaje dostępny w okresie przejściowym.

## Co dzieje się w turze { #what-happens-on-a-turn }

Każdy serwer jest odpytywany krótką wymianą `tools/list`, zanim tura się zacznie,
a odpytania biegną równolegle. Serwer ma 3 sekundy na przyjęcie połączenia i 10
sekund na całą wymianę, bo serwer, który sprawdza token każdego żądania u swojego
dostawcy tożsamości, bywa wolny, choć działa. Serwer, który odpowiedział na
odpytanie w ciągu ostatnich dwóch minut, z tym samym poświadczeniem, nie jest
odpytywany ponownie: kolejna tura rozmowy dołącza go od razu. Jeśli w międzyczasie
przestał odpowiadać, ta tura idzie dalej bez jego narzędzi, a następna odpytuje go
znowu.

Nazwa narzędzia trafia do modelu jako prefiks połączony z własną nazwą serwera - a
dostawcy odrzucają nazwę dłuższą niż 64 znaki albo zawierającą coś poza literami,
cyframi, `_` i `-`, odrzucając całe zapytanie. Taka nazwa jest dopasowywana:
odrzucane znaki są zamieniane, koniec ucinany i dopisywanych jest osiem cyfr
szesnastkowych skrótu, więc dwie długie nazwy pozostają dwoma narzędziami. Serwer
jest nadal wywoływany pod prawdziwą nazwą.

!!! warning "Nieosiągalny serwer zostaje pominięty z ostrzeżeniem, a nie podnosi wyjątku"

    Inicjalizacja jest ponawiana raz, zanim wykona się jakiekolwiek narzędzie. Ochrona obejmuje świeżo odpytane serwery, zapamiętane połączenia i wbudowane MCP platformy. Błąd odkrywania narzędzi pozostawia pozostałe narzędzia dostępne. Błąd transportu podczas wywołania trafia do modelu jako nieudane żądanie o nieznanym wyniku; zapisy nigdy nie są automatycznie powtarzane. Lokalna inicjalizacja platformy ma limit 15 sekund na uwierzytelnienie i pierwsze przygotowanie, a połączenia zdalne zachowują limit 3 sekund.

    Pydantic AI wchodzi w każdy toolset przy starcie runa, więc martwy serwer
    przerwałby inaczej całą turę: jeden wygasły token na jednym połączeniu
    położyłby każdego agenta, który go wskazuje, łącznie z tymi, które nigdy go
    nie potrzebowały.

    Model odpowiada wtedy **bez** tych narzędzi i wie o tym: notatka platformy
    obok wiadomości osoby wymienia serwer, mówi, że nie odpowiedział albo odrzucił
    połączenie, i każe modelowi powiedzieć, że nie dało się z nim połączyć, zamiast
    zgłaszać pusty wynik. Dotyczy to także serwera, który odpowiedział chwilę
    wcześniej i zawodzi, gdy tura się łączy. Słusznie w turze czatu, niesłusznie,
    jeśli założyłeś, że narzędzie jest tam zawsze.

    Notatka nie trafia ani do promptu systemowego, ani do zapisanej rozmowy, więc
    nieudane sprawdzenie nie zmienia promptu systemowego. Narzędzia serwera znikają
    jednak z żądania w tej turze, więc cache promptu u dostawcy nadal może nie
    zadziałać. W rozmowie głosowej notatka jest w jej instrukcjach.

To świadomy kompromis. Dowiadujesz się o tym przez endpoint `/test`
i `last_status`, a [ślad audytowy](governance.md#audit) zapisuje, co faktycznie
się wykonało.

### W środowisku testowym i w evalu { #in-a-test-environment-and-in-an-eval }

Nazwane [środowisko](environments.md#test-connections) może zastąpić
organizacyjny binding połączeniem testowym — sandboxowym CRM w `staging`. Tura
sięga wtedy do serwera testowego pod nazwą połączenia produkcyjnego, więc model
widzi te same narzędzia; jeśli połączenie testowe zniknęło albo jest wyłączone,
binding jest w tej turze wyłączony i zamiast niego nigdy nie trafia na
produkcję.

W evalu każde wywołanie połączenia produkcyjnego jest wstrzymywane i zapisywane z
argumentami zamiast wykonywane. Jedyny wyjątek to narzędzie, które serwer oznacza
jednocześnie `readOnlyHint: true` i `openWorldHint: false` — tylko czyta i nie
sięga do niczego poza tym serwerem — na połączeniu z włączonym zaufaniem do tych
oznaczeń. Narzędzie, które tylko czyta, ale pomija `openWorldHint` albo ustawia
je na true, jest wstrzymywane z powodem `external`: narzędzie otwartego świata,
takie jak wyszukiwarka internetowa, przekazuje swoje argumenty wszystkiemu, do
czego sięga, a eval uruchamia tekst, którego nikt jeszcze nie przejrzał.

Oba oznaczenia to deklaracja samego serwera, a **zaufanie do nich to decyzja
operatora**: jest wyłączone na każdym połączeniu i nic po tej stronie nie
sprawdza, co serwer mówi o sobie. Włącz je tylko dla serwera, o którym wiesz, że
sięga do własnego systemu i do niczego więcej. Włącza się je w oknie **Narzędzia** (Tools)
połączenia. Okno podaje, ile narzędzi deklaruje, że tylko czyta, a zmiana trafia
do audytu razem z tą liczbą.

### Strony, z którymi przychodzi narzędzie { #pages-a-tool-comes-with }

Niektóre serwery odpowiadają na wywołanie narzędzia stroną, a nie tylko danymi:
[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview), oficjalne
rozszerzenie `io.modelcontextprotocol/ui`. Narzędzie wskazuje stronę `ui://` w
swoim `_meta.ui.resourceUri`, a host, który pokazuje strony, rysuje ją razem z
wynikiem - wykres, dashboard, diagram, z którym można pracować.

Na połączeniu z włączonym `mcp_apps`:

- Połączenie mówi serwerowi, że pokazuje strony, a wywołanie takiego narzędzia jest
  zapisywane z tym, czego strona potrzebuje: jej adresem, wejściem wywołania i
  całym wynikiem serwera (bez obrazów i blobów). Wynik powyżej 1 MiB jest
  pokazywany tylko jako tekst.

- **Czat webowy** rysuje stronę pod odpowiedzią, gdy tura jest zapisana, i
  ponownie przy ponownym otwarciu rozmowy. Kanały, API, embed i rozmowy głosowe
  pokazują wynik tekstowy, jak dotąd.

- Strona jest czytana z serwera przy każdym pokazaniu, przez podpisany adres ważny
  pięć minut, z poświadczeniem połączenia. Nic ze strony nie jest tu zapisywane.

- Strona jest wynikiem swojego wywołania. Gdy autor agenta ukryje wywołanie,
  jako `redacted` albo `private`, stronę, jej wywołania narzędzi i jej zasoby
  dostaje tylko osoba, która może zobaczyć konfigurację agenta; wszyscy inni
  słyszą, że jej już nie ma. Zobacz
  [Kto widzi wywołania narzędzia](#who-sees-a-tools-calls).

- Strona jest przypisana do konkretnej zapisanej wiadomości i wywołania
  narzędzia, więc ponowne użycie ID wywołania przez providera w późniejszej turze
  nie zastąpi starszej strony. Każde wczytanie podpisanego adresu sprawdza
  aktualny dostęp czytającego. Zmiana adresu połączenia lub autoryzacja innego
  konta unieważnia jego starsze strony. Kanał komunikacji należy do tego
  dokumentu: przejście ramki na inną stronę nie przekazuje nowemu dokumentowi
  dostępu do wywołań ani odpowiedzi będącej w toku.

Przy wyłączonym `mcp_apps` nic się nie zmienia: wpis strony, który Pydantic AI
dołącza do takiego wyniku, jest odrzucany już w toolsecie, więc żadna powierzchnia
go nie widzi.

!!! warning "Strona to kod operatora serwera, uruchamiany w przeglądarce czytającego"

    Strona ma nieprzezroczysty origin: nie odczyta ciasteczek, pamięci ani DOM
    konsoli i nie otworzy natywnych okien (`alert`, `confirm`, `prompt`). Domyślnie
    zewnętrzne zasoby i żądania sieciowe są zablokowane. Okno Edit połączenia
    pozwala zatwierdzić do 32 dokładnych originów HTTPS w
    `mcp_app_domains`. Dostęp dostają wyłącznie originy wskazane przez zasób w
    `_meta.ui.csp` **i** zatwierdzone dla połączenia: `resourceDomains` dla
    skryptów, stylów, fontów, obrazów i mediów, a `connectDomains` dla żądań fetch.
    Wildcardy, prywatne adresy IP, originy wdrożenia, zagnieżdżone ramki i własne
    bazowe URL są odrzucane. Zatwierdzony origin może otrzymywać dane wysyłane
    przez stronę; sprawdź go przed przyznaniem dostępu. Otwarcie linku wymaga
    decyzji osoby.

    Samowystarczalny diagram draw.io może działać bez zewnętrznych originów.
    Jeśli jego strona potrzebuje dodatkowych fontów lub zewnętrznych zasobów,
    zatwierdź tylko dokładne originy deklarowane przez aktualny zasób, np.
    `https://viewer.diagrams.net`. Metadane treści mają pierwszeństwo przed
    metadanymi listy zasobów; jawna pusta deklaracja nie przyznaje niczego.
    Usunięcie originu działa przy kolejnym załadowaniu strony.

Konsola przekazuje żądania MCP strony do jej serwera:
`tools/call` i `resources/read` (tylko zasoby `ui://`). Przekazane wywołanie może
tylko tyle, ile mógł run, który wykonał pierwotne wywołanie, i ile pozwala mu teraz
binding agenta:

- Trafia do połączenia tego wywołania, a własne połączenie osoby - tylko dla tej
  osoby. Czytający musi móc uczestniczyć w rozmowie; czytanie udostępnionej
  transkrypcji nie pozwala stronie działać.

- Narzędzie musi być oferowane stronom (`_meta.ui.visibility`). Narzędzia widoczne
  dla modelu są sprawdzane po własnej nazwie na zapisanej i aktualnej liście
  bindingu oraz na aktualnej liście połączenia.

- Pomocnicze narzędzie app-only z tym samym `resourceUri` co strona wymaga
  pierwotnego narzędzia strony na każdej liście. Inny lub niepoprawny jawny URI
  jest odrzucany. Współdzielone narzędzie app-only bez `resourceUri` wymaga **zarówno
  pierwotnego narzędzia strony, jak i własnej nazwy** na każdej ograniczającej
  liście; `null` oznacza brak ograniczenia. Zgoda na pokazanie strony nie daje
  dostępu do niewymienionego współdzielonego narzędzia. Wywołania pozostają
  na własnym połączeniu serwera tej strony.

- Obowiązuje je też binding agenta taki, jaki jest teraz, z jego opublikowanej
  wersji: zdjęcie narzędzia z listy bindingu albo zażądanie tam zatwierdzeń działa
  od razu na strony, które już są w rozmowach. Zarchiwizowany agent albo agent bez
  tego bindingu nie pozwala swoim stronom niczego wywołać. Poluzowany od tamtej
  pory binding nie luzuje bindingu runu.

- Wywołanie wymagające zatwierdzenia **czeka w istniejącej kolejce approvals**.
  Przy `writes` obejmuje to narzędzia bez jawnego `readOnlyHint`. Przed decyzją
  sprawdź dokładne narzędzie, argumenty i połączenie/konto MCP. Zatwierdzić może
  tylko członek mający obecnie `approvals:decide`; inny członek może zostawić
  stronę oczekującą, aż uprawniona osoba zdecyduje w kolejce.

- Decyzja jest związana z zapisanym wywołaniem źródłowym, proszącym członkiem,
  narzędziem i dokładnymi argumentami. Zezwala na jedno wysłanie, a nie stałą
  zgodę. Przed wykonaniem ponownie sprawdzane są aktualny dostęp do rozmowy,
  tożsamość połączenia, listy narzędzi i prawo do zatwierdzania. Źródłowy run
  agenta opisuje jedynie pochodzenie: zatwierdzenie akcji strony nie wznawia go
  ani nie uruchamia wywołania modelu.

- Oczekująca akcja wygasa po `APPROVAL_EXPIRY_HOURS`, jak pozostałe approvals
  narzędzi. Decyzja odrzucona, wygasła, niedopasowana lub już wykorzystana nie
  uruchomi wywołania. Zamknięcie strony niczego nie zatwierdza; w razie potrzeby
  otwórz ją ponownie i zgłoś nową akcję.

- Wysłanie jest trwale zapisywane przed kontaktem z serwerem, a wynik osobno jako
  wykonany, błąd serwera lub nieznany. Timeout lub utrata odpowiedzi mogą
  pozostawić nieznany skutek zdalny: sprawdź zdalny system przed zgłoszeniem
  nowej akcji. Konsola nigdy automatycznie nie powtarza takiego wysłania.

- [Ślad audytowy](governance.md#audit) zapisuje prośby o zatwierdzenie, decyzje,
  wykorzystanie zgody i próby/wyniki wywołań, bez argumentów i wyników narzędzi
  w tych wpisach. Sam approval zachowuje dokładne argumenty dla osoby
  zatwierdzającej. Strony jednej osoby mają wspólny limit 300 żądań na minutę,
  także dla odczytów statusu zgód. Ramka obsługuje najwyżej cztery żądania naraz
  i sprawdza oczekujące zgody co pięć sekund. Wczytanie rezerwuje z góry 8 MiB:
  64 MiB na zapisane wywołanie i osobę na minutę oraz 128 MiB na osobę na minutę.
  Nowe podpisane adresy korzystają z tych samych limitów. Jednocześnie może trwać
  jedno wczytanie na osobę i wywołanie oraz 16 na proces API; lokalne limity
  obowiązują również podczas awarii Redis. Zdekodowany HTML, odpowiedzi JSON
  i pojedyncze zdarzenia SSE mają limit 8 MiB. Klient prosi o nieskompresowane
  odpowiedzi i odrzuca nieuzgodnioną kompresję przed dekodowaniem.

Czego host nie oferuje stronie, na to odpowiada jak na nieznaleziony element:
wysłanie wiadomości w imieniu osoby, zmiana tego, co mówi się modelowi, i tryby
wyświetlania inne niż inline. Serwery osiągane przez SSE nie dostają stron.

!!! warning "Zastosuj obie migracje MCP Apps przed włączeniem stron"

    Zatrzymaj stare procesy API i workery przed zastosowaniem `0391_mcp_apps.py`,
    a następnie `0392_mcp_app_approvals.py`, po
    `0390_event_delivery_history_idx.py`. Pierwsza dodaje przełącznik i listę
    originów połączenia oraz zapisane rekordy stron. Istniejące połączenia
    pozostają wyłączone, bez zatwierdzonych originów. Druga wiąże approvals
    z wywołaniem źródłowym i proszącą osobą oraz zapisuje jednorazowe wysłanie.

    Przed aktualizacją wykonaj backup bazy. Downgrade jest odrzucany, gdy istnieje
    historia approvals akcji stron: starszy kod odczytałby ją jako zwykłe
    approvals runów. Aby cofnąć zmianę, przywróć backup sprzed MCP Apps; rollback
    samego kodu przez tę granicę nie jest wspierany. Nazwy narzędzi dłuższe niż
    64 znaki również blokują downgrade migracji approvals zamiast być obcinane.

#### Przykłady Excalidraw i Figma { #design-mcp-apps }

**Excalidraw:** wybierz istniejący wpis katalogu i połącz bez poświadczeń.
Włącz **Pokazuj w czacie własne strony serwera** (Show the server's own pages in the chat). Publiczny endpoint to
`https://mcp.excalidraw.com/mcp`. Zatwierdź `https://esm.sh` w **Dozwolone originy stron** (Allowed page origins)
tylko wtedy, gdy zasób nadal go deklaruje: obecna strona pobiera stamtąd zależności.
Żaden origin nie jest zatwierdzany automatycznie.

Przypisz połączenie do agenta, opublikuj go i poproś w web chacie o mały diagram
architektury. Podgląd inline udostępnia kontrolki widoku i otwiera się ponownie
z zapisanej rozmowy. Narzędzia checkpointów i eksportu nadal podlegają liście
narzędzi i polityce approvals; brak `readOnlyHint` wymaga zgody przy `writes`.

To **obsługa podglądu inline**, a nie pełnoekranowego edytora. Host nie udostępnia
fullscreen ani `ui/update-model-context`, którego edytor używa do przekazywania
zmian modelowi. Otwarcie aplikacji zewnętrznej przechodzi przez narzędzie eksportu
i potwierdzenie linku w konsoli. Zobacz [oficjalną dokumentację serwera Excalidraw](https://github.com/excalidraw/excalidraw-mcp).

Jeśli ograniczasz `allowed_tools` połączenia lub bindingu agenta, uwzględnij
`create_view` oraz każde potrzebne współdzielone narzędzie: `export_to_excalidraw`,
`save_checkpoint` lub `read_checkpoint`. Dodaj `read_me`, gdy model potrzebuje
instrukcji rysowania serwera. Narzędzia app-only pozostają ukryte przed modelem;
zgoda na narzędzie strony nie dopisuje ich do ograniczającej listy.

**Figma:** istniejący wpis katalogu używa `https://mcp.figma.com/mcp` z OAuth.
Postępuj według [instrukcji zdalnego serwera Figmy](https://developers.figma.com/docs/figma-mcp-server/remote-server-installation/):
Figma wymaga zatwierdzonego klienta MCP oraz konta Figma. Wpis katalogu nie
rejestruje ani nie zatwierdza AgenticOS u Figmy. Dla poświadczeń klienta wydanych
przez dostawcę użyj pól klienta OAuth w dialogu połączenia i zarejestruj dokładny
adres callback podany w tym dialogu.

Figma jest opisana bez deklaracji zweryfikowanej integracji po zalogowaniu:
anonimowe żądanie zwraca `401`, co nie weryfikuje narzędzi ani stron Apps.
Włączaj strony tylko dla narzędzi ogłaszających MCP Apps; zwykły kontekst projektu
lub link nie jest interaktywną stroną.

### Podłączenie serwera z poziomu Buildera { #connecting-one-from-the-builder }

Zakładka **Serwery MCP** (MCP servers) agenta wypisuje cały katalog, nie tylko to, co ma
poświadczenia. Serwer bez nich nie jest checkboksem — nie ma id połączenia, które
spec mógłby przechować — więc karta otwiera dialog podłączenia **na miejscu**.

Serwer na token albo w ogóle bez poświadczeń podłącza się bez opuszczania strony,
a nowe połączenie jest zaznaczane dla agenta, gdy tylko powstanie. Podłączenie
sprawdza serwer, a jego narzędzia pojawiają się od razu z tego sprawdzenia, więc
wybór serwera, podłączenie go i wybór tego, co agent może wywołać, to jedna ścieżka.
Nieudane sprawdzenie mówi w komunikacie, dlaczego, a połączenie zostaje do poprawy.

!!! info "OAuth otwiera kartę"

    Ekran zgody należy do providera, więc nie ma gdzie zostać — jest za to
    sposób, by nie stracić agenta, którego edytowałeś. Dokończ w karcie, która
    się otworzy, i wróć; serwer pojawi się na liście, gdy będzie autoryzowany.

### Jeden serwer podłączony kilka razy { #one-server-connected-several-times }

Organizacja może podłączyć ten sam serwer więcej niż raz — Notion z dostępem
tylko do odczytu do jednego workspace'u, drugi ograniczony do jednej bazy, trzeci
z poświadczeniem administratora. To wspierany kształt, a nie obejście: nazwy są
unikalne w obrębie organizacji, a nie w obrębie wpisu katalogowego, a nazwa jest
prefiksem narzędzi, więc model widzi `notion_readonly_search`
i `notion_admin_search` jako różne narzędzia.

Powiąż to, które agent ma mieć, albo kilka obok siebie — zobacz
[kilka kont jednego serwera](#several-accounts-of-one-server). Builder
pokazuje jedną kartę na serwer, a jego konta wypisuje w ustawieniach serwera,
każde pod etykietą i nazwą.

!!! tip "Cała różnica tkwi w nazwie"

    `notion` i `notion-2` nikomu nic nie mówią. Nazwij połączenie od tego, do
    czego może sięgać — `notion-handbook`, `notion-admin` — bo to ten ciąg znaków
    czyta model, gdy decyduje, które narzędzie wywołać.

### Kolizje nazw { #name-collisions }

!!! note "Narzędzia dostają prefiks z nazwy połączenia"

    `github-work` staje się `github_work_*`, bo dwa serwery udostępniające tę
    samą nazwę narzędzia sprawiają, że Pydantic AI podnosi wyjątek na
    duplikatach, co przerywa turę.

    Lista dozwolonych filtruje *przed* nadaniem prefiksu, więc porównuje z
    nazwami bez prefiksu, wybranymi w UI.

Dwa połączenia, których nazwy sprowadzają się do tego samego prefiksu, są
deduplikowane — wygrywa pierwsze, z ostrzeżeniem nazywającym przegranego. Serwery
zarządzane przez deployment są układane jako pierwsze, więc wygrywają
z połączeniem użytkownika, które trafiło na tę samą nazwę.

Prefiks oddziela narzędzia jednego serwera od narzędzi innego, ale nie od
pozostałych narzędzi agenta. Połączenie o nazwie `request`, którego serwer oferuje
`capability`, przedstawia `request_capability`, które ma już prawie każdy agent,
a `create` z `chart` trafia na `create_chart` z capability charts.

Publikacja odrzuca takie powiązanie, porównując narzędzia z ostatniego sprawdzenia połączenia
z narzędziami capability agenta i narzędziami samej platformy. Gdy kolizja mimo to
dociera do runa - serwer dodał narzędzie albo połączenie zmieniło nazwę - w tej
turze pomijany jest cały serwer, a model dowiaduje się dlaczego, tak jak przy
kolizji prefiksów. Zmień nazwę połączenia albo zawęź jego narzędzia.

### Stan, użycie i wywołania { #health-users-and-calls }

Karta serwera na stronie MCP servers pokazuje jego stan obwódką wokół logo:
zieloną, gdy jego konta odpowiadają, bursztynową, gdy któreś nie odpowiedziało
przy ostatnim sprawdzeniu albo wymaga autoryzacji, przerywaną, gdy wszystkie są
wyłączone, i żadną dla serwera, którego nikt nie połączył. Czytnik ekranu
odczytuje stan słowami. **Zarządzaj** na karcie otwiera listę jego kont, która
mówi, które konto i co zwróciło; kto zarządza serwerami MCP, może sprawdzić go
tam ponownie.
Konto OAuth, którego logowania nie udało się odnowić, jest pokazywane jako
wymagające autoryzacji, a nie nieosiągalne, z przyciskiem **Autoryzuj**, by
zalogować się ponownie.

Co piętnaście minut wdrożenie sprawdza każdy serwer organizacji, a każdy run
sprawdza przed turą serwery, do których podpięty jest jego agent. Gdy serwer
przestaje odpowiadać, administratorzy i właściciele agentów, którzy z niego
korzystają, dostają jedno powiadomienie **Serwer MCP nie odpowiada** na tę
awarię, niezależnie od tego, ile sprawdzeń czy runów to wykryje, oraz **Serwer
MCP znów odpowiada**, gdy wróci. Kolejna awaria znów wywołuje alert. Oba
przychodzą w aplikacji i e-mailem, a każdy może wyłączyć dowolne z nich w
**Ustawienia → Powiadomienia**. Własne połączenie członka nie wysyła żadnego, a
logowanie do odnowienia nie jest liczone jako awaria.

Na stronie MCP każde konto organizacji wymienia agentów, którzy są do niego
podpięci, a **O co pytały agenty** pokazuje ostatnie wywołania jego narzędzi:
które narzędzie, który agent, jak poszło i w którym runie. Treść pytań i
odpowiedzi nie jest pokazywana - zostaje w rozmowie. Każde wywołanie zapisuje połączenie, które
je obsłużyło, więc własne połączenie członka o tej samej nazwie nie trafia na
listę, a wywołania sprzed tej zmiany nie są pokazywane wcale. API: `used_by` w `GET /api/v1/mcp-connections` i
`GET /api/v1/mcp-connections/{id}/calls`.

**Dodaj do agenta** wpina konto w wersję roboczą wybranego agenta, a
podłączenie konta kluczem lub zakończenie logowania proponuje to samo.

### Archiwizowanie połączenia { #archiving-a-connection }

Konto, z którego nikt nie korzysta, można zarchiwizować zamiast usuwać:
**Archiwizuj** w menu konta na stronie serwerów MCP. Konta organizacji wymagają
`mcp:manage`; członek archiwizuje tylko własne. Nic nie jest usuwane:
poświadczenie, lista dozwolonych narzędzi i każde powiązanie z kontem zostają.
Dopóki jest zarchiwizowane:

- agenty, które je wpinają, zachowują powiązanie i pomijają jego narzędzia, tak
  jak przy koncie wyłączonym. Ich speci się nie zmieniają, a publikacja z tym
  powiązaniem jest dozwolona. Strona agenta i okno publikacji mówią, że konto
  jest zarchiwizowane, każdemu, kto może czytać konfigurację agenta, z
  **Przywróć** dla posiadacza `mcp:manage` i **Odepnij** dla tego, kto może
  edytować agenta. `GET /agents/{id}/archived-connections` wymienia
  zarchiwizowane konta, które wpina ten agent, i żadnych innych;
- gdy ktoś ma kilka kont jednego serwera, powiązanie z *własnym kontem każdej
  osoby* pomija zarchiwizowane i bierze następne;
- jest tylko do odczytu. Edycja, sprawdzenie, ponowne logowanie i podłączenie
  konta o tej samej nazwie są odrzucane z „Restore it first”. Usunięcie zostaje
  dostępne, a nazwa pozostaje zajęta;
- domyślne listy, wybierak w Builderze, krok workflow **MCP call** i okresowe
  sprawdzanie zdrowia je pomijają. Archiwizacja zamyka otwartą awarię, więc nie
  przychodzi po niej **Serwer MCP znów odpowiada**. Watche, które je czytają,
  zatrzymują się jako **Połączenie zarchiwizowane** i wracają po przywróceniu.
  Aktywna rutyna, która dostaje przez nie zdarzenia albo czyta je jako źródło,
  nie uruchamia się, dopóki jest zarchiwizowane, i działa znów po przywróceniu.
  Nic nowego nie da się przez nie skonfigurować.

`GET /mcp-connections/{id}/archive-impact` (i to samo pod `/me/mcp-connections`)
wymienia żywe agenty wpinające konto albo używające go jako systemu testowego
środowiska spośród tych, które możesz oglądać, liczy pozostałe oraz liczy aktywne
rutyny i watche, do których sięga, oraz opublikowane workflowy, których krok **MCP
call** go używa; pokazuje to potwierdzenie.

`POST …/archive` odkłada konto z wpisem audytu `mcp_connection.archived`.
`POST …/unarchive` przywraca je włączone albo wyłączone, jak było, zapisuje
`mcp_connection.unarchived` i raz sprawdza konto włączone: `needs_reconnect` w
odpowiedzi i ostrzeżenie w konsoli mówią, że sprawdzenie się nie udało.
`GET /mcp-connections?include_archived=true` pokazuje zarchiwizowane konta obok
pozostałych; stan **Zarchiwizowane** w filtrze strony serwerów MCP pokazuje je do
przywrócenia albo usunięcia.

Porządki podpowiadają archiwizację serwera organizacji, którego żaden agent
dawno nie wywołał, i usunięcie serwera długo leżącego w archiwum. To samo
podpowiadają członkowi o jego własnych połączeniach, tylko jemu; zobacz
[Porządki](governance.md#housekeeping). Stan **Do przejrzenia** w filtrze
pokazuje serwery organizacji członkom z `mcp:manage`, a własne połączenia
członka, każde na karcie swojego serwera, temu członkowi. Strona trzyma filtr stanu w
swoim adresie, jako `?show=review` albo `?show=archived`.

W oknie połączeń serwera konto organizacji mówi, kiedy agent ostatnio go
wywołał, jak często sprawdza go kontrola stanu i ile alertów o awarii zgłosił w
30 dni. Własne konto czytającego mówi, kiedy ostatnio je wywołał, i pokazuje
swoją podpowiedź. Wywołanie własnego połączenia członka zapisuje to połączenie,
w organizacji, w której wywołanie padło; wywołania sprzed tego zapisu liczą się
jako żadne, więc własne połączenie, którego od tego czasu nikt nie wywołał,
liczy się od aktualizacji, która zaczęła je zapisywać.

## Katalog { #the-catalog }

Lista wyboru, która startuje pusta i prosi o URL, to lista, z której nikt nie
korzysta, więc popularne serwery są dostarczane z metadanymi potrzebnymi do ich
podłączenia: URL-em, sposobem uwierzytelniania i tym, co powiedzieć osobie
wklejającej poświadczenie.

To lista utrzymywana ręcznie, **nie** lustro publicznego rejestru. Każdy wpis
jest małą obietnicą — że ktoś zajrzał do serwera, że flow uwierzytelniania
działa, że opis jest uczciwy — a odbity rejestr takiej obietnicy złożyć nie może.

!!! info "Co naprawdę dałoby lustrzane odbicie rejestru"

    Oficjalny rejestr został przeczytany w całości w sierpniu 2026: 20 100
    rekordów, z czego 7127 to bieżąca wersja aktywnego serwera, a 5824 niosą
    hostowany endpoint HTTPS, w sumie na 5141 różnych hostach. Tak więc „tysiące
    serwerów”, którymi rejestr się chwali, to fakt.

    Po zestawieniu z tym katalogiem **cztery** z tych hostów należały do firmy,
    którą większość czytelników by rozpoznała, i tutaj ich brakowało — CircleCI,
    New Relic, Statsig i Lusha, wszystkie cztery są już na liście. Reszta
    z nieobjętych hostów to serwery jednoprojektowe, proxy na
    `workers.dev`, narzędzia SEO i gry: alfabetycznie pierwsze z brzegu to
    wyszukiwarka cen gruntów, narzędzie do przetargów dla wykonawców i węgierski
    serwis wyceny okien.

    Warto trzymać oba te fakty naraz. Katalogowi nie brakuje wpisów dlatego, że
    nikt nie szukał; ma taką długość, jaką ma, bo ręcznie sprawdzona lista
    rzeczy, z których firma naprawdę korzysta, zbiega się w okolicach setki.

### Rejestr jest na tej samej liście i w bazie danych { #the-registry-is-in-the-same-list-and-in-the-database }

Lustro jest więc dostarczane razem z nim, a **/mcp to jedna lista ich
wszystkich** — najpierw wyselekcjonowany katalog, potem własne serwery organizacji, potem
odbity rejestr, stronicowane:
ponad 4700 serwerów, tyle, ile pokazuje galeria. Nie wyselekcjonowana siatka z wyszukiwarką sięgającą dalej: jedna
lista, jeden pager, jeden licznik.

To wymagało tabeli. `mcp_registry_servers` jest wspólna dla całego deploymentu
i nie ma `organization_id` — i to jest cały powód, dla którego jest tabelą, a nie
pięcioma tysiącami wierszy na tenanta; galeria skilli rozstrzygnęła sąsiednie
pytanie odwrotnie, a różnica polega na tym, że katalog nie jest danymi tenanta.
Wypełnia ją `agenticos cmd mcp-registry-sync`, z dołączonego snapshotu albo,
z `--fetch`, z żywego rejestru.

Trzymane w bazie danych, bo pliku nie da się stronicować. Mając tysiące wpisów
w pamięci, dałoby się odpowiedzieć na „serwery pasujące do »linear«”, ale nie na
„czwartą stronę ich wszystkich” bez wczytania całości i pokrojenia jej. Wraz
z tym do SQL-a przeniosło się rankowanie, z tego samego powodu: rankowanie strony
to rankowanie tego, co akurat się na niej znalazło. Trzy pasma — serwer
_nazywający się_ Linear, potem nazwy, które to tylko zawierają, potem opisy,
które o tym wspominają — wewnątrz pasma najpierw krótsza nazwa, więc `Stripe`
bije `Sweden Payments (Stripe)`.

To jedna lista z faktem dopisanym do niektórych wierszy, a nie dwie listy. Wiersz
z rejestru niesie plakietkę **Rejestr** (Registry) tam, gdzie wyselekcjonowany niesie swój
rodzaj uwierzytelniania, bo tę różnicę warto znać, zanim ktoś wklei
poświadczenie: nikt tutaj tego nie przejrzał, opis pochodzi od wydawcy,
a podpowiedzi o tokenie nie ma — rejestr nie ma takiego pola do odbicia.

Z rozmiaru wynikają trzy rzeczy i każda z nich jest powodem, dla którego jest to
wyszukiwanie, a nie wyliczanka:

- **Stronicowane przez serwer, nie filtrowane przez przeglądarkę.** Pięćdziesiąt
  na stronę, a zapytanie, kategoria i strona to wszystko żądania. Granica strony
  wypada w środku złączenia — 99 wyselekcjonowanych wierszy przy rozmiarze strony
  50 — więc arytmetyka mieszka w `mcp_listing.page`, z testem na tej granicy, bo
  pomyłka o jeden pomija tam serwer albo pokazuje go dwa razy na liście, na
  której nikt by nie zauważył którego.

  **Podłączony (Connected)** obejmuje każdy dostępny serwis z zapisanym kontem
  organizacji lub osobistym, w tym własne serwery oraz wpisy katalogu lub rejestru
  na innych stronach. Wiele kont mieści się na jednej karcie serwera. Konta
  wyłączone i wymagające uwagi pozostają widoczne, aby można było nimi zarządzać.
  Filtry wyszukiwania, kategorii, logowania i stanu połączenia działają przed
  zliczaniem i stronicowaniem wyników.

  Zapisane linki do serwerów ponownie otwierają okno kont, nawet gdy nieudany test
  rejestru lub duplikat ukrywa serwer w widoku **Wszystkie (All)**. Porównywanie URL
  zachowuje wielkość liter w ścieżkach i wartościach parametrów zapytania, dzięki
  czemu różne punkty końcowe pozostają osobne. Ponowna autoryzacja konta korzysta
  z adresu URL zapisanego dla tego konta.

  W Connected i rejestrze dokładny klucz serwera ma pierwszeństwo przed powiązanymi wynikami,
  więc zapisany link działa także wtedy, gdy inne opisy zawierają ten sam klucz. Wpisy
  rejestru o identycznych nazwach zachowują stałą kolejność między stronami.

  Gdy synchronizacja usunie wpis rejestru, zapisany klucz katalogu nadal otwiera istniejące
  konta. Powrót z logowania w popupie odświeża zarówno strony listy, jak i zapisane zakładki
  kont.

- **Kategoria sięga też lustra.** Rejestr nie ma kategorii, więc każdy wpis
  dostaje ją przy synchronizacji z własnej nazwy i opisu, przez policzenie słów,
  po których rozpoznaje się każdą kategorię; wpis, który nie wymienia żadnego z
  nich, trafia do _other_, zamiast być zgadywany pod nagłówek. Filtr **Logowanie** (Sign-in)
  pyta o to, czego serwer chce - OAuth, tokenu, niczego - a dla odbitego wpisu
  jest to to, co ustaliło sprawdzenie katalogu.
- **Lokalne ikony.** Wyselekcjonowane usługi mają dołączone znaki marek. Wpisy rejestru bez znanego logo korzystają z ikon usługi lub kategorii zamiast pobierania favikony dla każdego serwera. Prywatne połączenia bez klasyfikacji zachowują monogram. Przeglądanie katalogu działa offline i nie ujawnia domen oglądanych serwerów zewnętrznej usłudze favikon.
- **Snapshot, nie proxy.** Instalacja nie może przestać działać dlatego, że
  czyjś rejestr leży, a nazwa, która wczoraj się rozwiązywała, a dziś nie
  rozwiązuje się do niczego, jest gorsza niż taka, której nigdy nie było.

  `make platform-bootstrap` go ładuje, więc nowy deployment ma go bez czytania
  tego przez kogokolwiek. `agenticos cmd mcp-registry-sync` go odświeża,
  a `--fetch` czyta żywy rejestr zamiast dołączonego snapshotu. Na deploymencie
  starszym niż ta tabela listą jest wyselekcjonowana setka, dopóki nie
  przebiegnie synchronizacja — czyli to, czym była przed tym wszystkim, więc
  nic się nie cofa, zanim ktoś się tym zajmie.

Serwer, którego nie ma na żadnej z list, i tak jest osiągalny: **Własny serwer** (Custom server)
przyjmuje dowolny URL i w ogóle nie potrzebuje wpisu w katalogu.

!!! info "Cztery z nich to gatewaye, a to inna obietnica"

    Composio, Pipedream, Activepieces i Smithery nie są API jednego produktu —
    każdy z nich jest endpointem do setek albo tysięcy innych, z poświadczeniami
    trzymanymi po ich stronie. Wpis katalogowy ręczy więc za *gateway*, a to, po
    co agent faktycznie może sięgnąć, rozstrzyga się w konsoli tego gatewaya,
    u tego, kto go tam skonfigurował.

    Warto o tym wiedzieć, zanim porówna się rozmiary katalogów z dostawcą
    reklamującym tysiące integracji: ta liczba to prawie zawsze jeden endpoint
    tego rodzaju, a nie tysiące serwerów, które ktoś przejrzał. Oba kształty są
    użyteczne i nie są tym samym twierdzeniem.

### Egzekwowanie dostępu do serwerów { #enforce-server-access }

Preferencje galerii określają widoczność. Aby ograniczyć użycie, ustaw `MCP_SERVER_POLICY_FILE` w każdym procesie API i workera. Zamontuj ten sam katalog tylko do odczytu i atomowo zastępuj w nim plik JSON. Następna kontrola odczyta nowe reguły także w otwartym czacie. Brak pliku, błąd lub przekroczenie 1 MiB blokuje dostęp. Bez ustawienia zachowanie pozostaje bez zmian.

```json
{
  "deployment": {"mode": "allow-list", "keys": ["notion", "linear"]},
  "personal": {"mode": "allow-list", "keys": []},
  "organizations": {
    "5faca47a-18d2-4856-a476-07359600fa43": {"mode": "allow-list", "keys": ["notion"]}
  }
}
```

Każde połączenie musi spełniać regułę `deployment`. Reguła dla UUID organizacji może ją zawęzić. Osobiste przestrzenie bez własnej reguły i żądania bez organizacji korzystają z `personal`, jeśli ją ustawiono. W przykładzie wskazana organizacja ma dostęp tylko do Notion, pozostałe wspólne organizacje także do Linear, a przestrzenie osobiste do żadnego z tych serwerów.

Każda reguła przyjmuje `mode` o wartości `all` (domyślnie) lub `allow-list` z kluczami katalogu `keys`. Własne adresy wymagają dokładnego wpisu w `custom_urls` lub `allow_custom: true`. Ta druga opcja z `all` dopuszcza wszystkie serwery. Przy ograniczeniach adres musi być identyczny z katalogowym. Dla zmiennych i prywatnych wpisów podaj w głównym polu `endpoints` mapę kluczy katalogu na dokładne adresy URL. Pomiń dane logowania.

Kontrola obejmuje tworzenie połączeń, logowanie, testy, publikację agentów, wywołania workflow, MCP Apps oraz narzędzia agentów w czacie i API. Zablokowane połączenie zachowuje dane logowania i można je usunąć. Nadal obowiązują uprawnienia i kontrole ruchu wychodzącego. Wbudowany serwer platformy i natywne połączone konta działają osobno.

### Jak katalog jest utrzymywany { #how-the-catalog-is-kept }

Obietnica się starzeje. Oficjalny referencyjny serwer Postgresa został w 2025 roku
zarchiwizowany i usunięty z `modelcontextprotocol/servers`, a ten katalog dalej do
niego linkował, więc jedyne, co wpis oferował czytelnikowi, to 404. W październiku
2026 Linear odszedł od `/sse`, Pipedrive przeniósł się na nowy host, a dwanaście
wpisów kuratorowanych miało hostowany serwer, którego nikt nie zapisał. Dlatego
każdy wymieniony serwer jest teraz wywoływany - tak, jak wywołuje go pierwsze
połączenie - jedną komendą:

```bash
uv run agenticos cmd mcp-catalog-check --report catalog-check.md
```

Wysyła ona każdemu serwerowi handshake MCP bez poświadczeń i zapisuje, co się
stało: odpowiedział i wylistował swoje narzędzia (**open**, z liczbą tych, które
tylko czytają), odmówił i publikuje metadane OAuth (**sign in**), odmówił bez tych
metadanych (**token**) albo w ogóle nie odpowiedział jak serwer MCP
(**unreachable**, **broken** lub **refused** dla adresu wewnątrz sieci). Dwa wpisy
rejestru pod jednym adresem to jeden serwer i zostaje krótsza nazwa. Nic nigdzie
się nie loguje: czy narzędzia działają po połączeniu, sprawdza test samego
połączenia.

To, co ustalono, widać na kartach. Serwer, który odpowiedział, mówi **Checked** z
datą i liczbą narzędzi tam, gdzie je wylistował. Serwer kuratorowany, który nie
odpowiedział, mówi to na czerwono i zostaje na liście, bo ktoś go wybrał; odbity
wpis, który nie odpowiedział albo powtarza inny, nie jest już oferowany. Wpis
kuratorowany, który obiecuje OAuth, a nie opublikował do tego metadanych, nie
jest oznaczony jako sprawdzony, bo jego **Podłącz** (Connect) to przycisk, który by zawiódł.

Sprawdzenie uruchamia się przed każdym wydaniem z `--snapshot`, które zapisuje
`app/core/catalog/mcp_checks.json`; `make platform-bootstrap` je wczytuje, więc nowe
wdrożenie zaczyna od tego, na czym sprawdzono wydanie. Uruchom komendę na
wdrożeniu, żeby sprawdzić ponownie; jego własne wyniki mają pierwszeństwo przed
dołączonymi. `--source catalog` sprawdza samą listę kuratorowaną w około dziesięć
sekund; cały rejestr zajmuje kilka minut. Raport wymienia każdy wpis kuratorowany
z tym, co deklaruje, co ustalono i dlaczego któryś nie przeszedł.

`(self-hosted)` poniżej oznacza, że wpis opisuje serwer, ale URL podajesz ty:
albo dlatego, że działa on na twojej własnej infrastrukturze, albo dlatego, że
dostawca wydaje endpoint osobno dla każdego konta.

### Programowanie { #development }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| GitHub | token | `https://api.githubcopilot.com/mcp/` |
| Cloudflare docs | none | `https://docs.mcp.cloudflare.com/mcp` |
| battle.training | none | `https://api.battle.training/mcp` |
| GitLab | token | self-hosted |
| Postman | token | `https://mcp.postman.com/mcp` |
| Vercel | oauth | `https://mcp.vercel.com/` |
| Netlify | oauth | `https://mcp.netlify.com/mcp` |
| Railway | token | `https://mcp.railway.app/mcp` |
| Floo | token | `https://api.getfloo.com/mcp` |
| Replit | oauth | `https://mcp.replit.com/server/mcp` |
| Hugging Face | token | `https://huggingface.co/mcp` |
| Buildkite | oauth | `https://mcp.buildkite.com/mcp` |
| Semgrep | token | `https://mcp.semgrep.ai/mcp` |
| Clerk | oauth | `https://mcp.clerk.com/mcp` |
| WorkOS | oauth | `https://mcp.workos.com/mcp` |
| Render | token | `https://mcp.render.com/mcp` |
| CircleCI | oauth | `https://mcp.circleci.com/v1/mcp` |

### Zarządzanie projektami { #project-management }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| Linear | oauth | `https://mcp.linear.app/mcp` |
| Jira & Confluence | oauth | `https://mcp.atlassian.com/v1/sse` |
| Asana | oauth | `https://mcp.asana.com/sse` |
| ClickUp | oauth | `https://mcp.clickup.com/mcp` |
| Trello | oauth | `https://mcp.trello.com/v1` |
| Todoist | oauth | `https://ai.todoist.net/mcp` |
| monday.com | oauth | `https://mcp.monday.com/mcp` |

### Dane i analityka { #data-and-analytics }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| PostgreSQL | token | self-hosted |
| Supabase | token | `https://mcp.supabase.com/mcp` |
| Elasticsearch | token | self-hosted |
| Airtable | token | `https://mcp.airtable.com/mcp` |
| Snowflake | token | self-hosted |
| Databricks | token | self-hosted |
| Google BigQuery | oauth | `https://bigquery.googleapis.com/mcp` |
| PostHog | token | `https://mcp.posthog.com/mcp` |
| Mixpanel | token | `https://mcp.mixpanel.com/mcp` |
| Google Analytics 4 | token | self-hosted |
| Neon | oauth | `https://mcp.neon.tech/mcp` |
| Amplitude | token | `https://mcp.amplitude.com/mcp` |
| Firecrawl | token | `https://mcp.firecrawl.dev/mcp` |
| Exa | token | `https://mcp.exa.ai/mcp` |
| Tavily | token | `https://mcp.tavily.com/mcp` |
| Bright Data | token | `https://mcp.brightdata.com/mcp` |
| Qdrant | none | `https://mcp.qdrant.tech/mcp` |
| Statsig | token | `https://api.statsig.com/v1/mcp` |

### Komunikacja, wsparcie, wiedza { #communication-support-knowledge }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| Slack | oauth | `https://mcp.slack.com/mcp` |
| Microsoft Work IQ | oauth | `https://workiq.svc.cloud.microsoft/mcp` |
| Google Workspace (self-hosted) | oauth | self-hosted |
| Microsoft 365 (self-hosted) | oauth | self-hosted |
| Zoom | oauth | self-hosted |
| Intercom | oauth | `https://mcp.intercom.com/sse` |
| Notion | oauth | `https://mcp.notion.com/mcp` |
| GitBook | token | `https://mcp.gitbook.com/mcp` |
| Sanity | token | `https://mcp.sanity.io/mcp` |
| DeepWiki | none | `https://mcp.deepwiki.com/mcp` |
| Health Vietnam | none | `https://healthvietnam.com/mcp` |
| Supermemory | token | `https://mcp.supermemory.ai/mcp` |
| Contentful | token | `https://mcp.contentful.com/mcp` |
| Storyblok | token | `https://mcp.storyblok.com/mcp` |
| Vapi | token | `https://mcp.vapi.ai/mcp` |

### Finanse, sprzedaż, handel { #finance-sales-commerce }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| Stripe | token | `https://mcp.stripe.com` |
| PayPal | oauth | `https://mcp.paypal.com/sse` |
| Xero | oauth | `https://mcp.xero.com/mcp` |
| HubSpot | oauth | `https://mcp.hubspot.com/` |
| Shopify | oauth | self-hosted |
| Attio | oauth | `https://mcp.attio.com/mcp` |
| Pipedrive | oauth | `https://mcp.pipedrive.ai/mcp` |
| Lusha | oauth | `https://mcp.lusha.com` |

### Obserwowalność { #observability }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| Sentry | oauth | `https://mcp.sentry.dev/mcp` |
| [LogBrew](https://docs.logbrew.co/guides/mcp) | oauth | `https://logbrew.co/mcp` |
| Grafana | token | `https://mcp.grafana.com/mcp` |
| PagerDuty | oauth | `https://mcp.pagerduty.com/mcp` |
| Datadog | token | `https://mcp.datadoghq.com/api/unstable/mcp-server/mcp` |
| Pydantic Logfire | token | `https://logfire-us.pydantic.dev/mcp` |
| LangSmith | token | `https://api.smith.langchain.com/mcp` |
| Honeycomb | token | `https://mcp.honeycomb.io/mcp` |
| New Relic | token | `https://mcp.newrelic.com/mcp` |

### Marketing i design { #marketing-and-design }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| Mailchimp | oauth | `https://ai-inc.mailchimp.com/claude/mcp/v2` |
| Resend | token | `https://mcp.resend.com/mcp` |
| Webflow | oauth | `https://mcp.webflow.com/mcp` |
| Wix | oauth | `https://mcp.wix.com/mcp` |
| WordPress.com | oauth | `https://public-api.wordpress.com/wpcom/v2/mcp/v1` |
| Semrush | oauth | `https://mcp.semrush.com/v1/mcp` |
| Meta Ads | oauth | `https://mcp.facebook.com/ads` |
| Google Ads | token | self-hosted |
| Similarweb | token | `https://mcp.similarweb.com/mcp` |
| Figma | oauth | `https://mcp.figma.com/mcp` |
| Miro | oauth | `https://mcp.miro.com/mcp` |
| Lucid | oauth | `https://mcp.lucid.app/mcp` |
| Excalidraw | none | `https://mcp.excalidraw.com/mcp` |
| Canva | oauth | `https://mcp.canva.com/mcp` |
| Mint | oauth | `https://mcp.mint.gg/mcp` |
| Klaviyo | oauth | `https://mcp.klaviyo.com/mcp` |

### Automatyzacja, przechowywanie, produktywność, media { #automation-storage-productivity-media }

| Serwer | Uwierzytelnianie | URL |
| --- | --- | --- |
| Zapier | oauth | `https://mcp.zapier.com/api/mcp/mcp` |
| Make | token | self-hosted |
| n8n | token | self-hosted |
| Box | oauth | `https://mcp.box.com/mcp` |
| Dropbox | oauth | `https://mcp.dropbox.com/mcp` |
| Calendly | oauth | `https://mcp.calendly.com/` |
| Typeform | oauth | `https://api.typeform.com/mcp` |
| SurveyMonkey | oauth | `https://mcp.surveymonkey.com/mcp` |
| QuestionPunk | oauth | `https://app.questionpunk.com/api/v1` |
| DeepL | oauth | `https://mcp.deepl.com/v1/mcp` |
| ElevenLabs | oauth | `https://api.elevenlabs.io/v1/mcp` |
| Magic Hour | token | `https://mcp.magichour.ai/?profile=core` |
| Fireflies | token | `https://mcp.fireflies.ai/mcp` |
| Egnyte | oauth | `https://mcp-server.egnyte.com/mcp` |
| Apify | token | `https://mcp.apify.com` |
| Tally | token | `https://api.tally.so/mcp` |
| Pipedream | oauth | `https://mcp.pipedream.net/v2` |
| Composio | token | self-hosted |
| Activepieces | token | `https://mcp.activepieces.com/mcp` |
| Cal.com | token | `https://mcp.cal.com/mcp` |

### Wszystko inne { #anything-else }

**Smithery** — token — `https://mcp.smithery.ai/mcp`. Gateway do rejestru:
serwery osiągane przez niego to te, które dane konto zainstalowało na Smithery,
więc to, co agent może zrobić, rozstrzyga się tam, a nie tutaj.

**Własny serwer** — dowolny serwer MCP osiągalny po URL-u. Jego narzędzia są
odczytywane przy podłączeniu i nic o nim nie musi być wcześniej w katalogu.
Katalog oszczędza komuś szukania URL-a; nie jest bramką.

Wpisanie adresu własnego serwera pyta go, czy ludzie mogą się do niego logować:
to samo wykrywanie, które wykonuje przepływ OAuth (RFC 9728, potem RFC 8414), bez
rejestrowania czegokolwiek, przez `POST /api/v1/me/mcp-connections/probe`. Jeśli
mogą, **OAuth** zostaje wybrany za Ciebie, a połączenie otwiera logowanie; jeśli
serwer sam nie rejestruje aplikacji, okno prosi o identyfikator i sekret klienta
utworzone u dostawcy; jeśli nie publikuje metadanych OAuth, zostaje token albo
brak poświadczeń.

Aby dodać wpis do listy, zobacz
[Dodawanie serwera do katalogu MCP](howto/add-mcp-server.md).

<a id="outlook-setup"></a>

### Microsoft 365 i Outlook { #microsoft-365-and-outlook }

Do Microsoft 365 prowadzą dwa wpisy katalogu i robią co innego.

**Microsoft 365 (self-hosted)** to
[`softeria/ms-365-mcp-server`](https://github.com/softeria/ms-365-mcp-server),
serwer, który uruchamiasz z `--http` i z aplikacją zarejestrowaną w Microsoft
Entra. Przeszukuje i czyta pocztę Outlooka, tworzy szkice odpowiedzi w wątku,
wysyła je i zarządza wydarzeniami w kalendarzu. Dodaj `--org-mode`, by sięgnąć do
skrzynek współdzielonych i Teams. Wpisz jego adres, kończący się na `/mcp`; każde
połączenie loguje się jako jedno konto Microsoft. Host w Twojej własnej sieci
wymaga `OUTBOUND_PRIVATE_ALLOWLIST` albo `MCP_ALLOWED_HOSTS`, jak wyżej. To wpis,
którego workflow używa do odpowiadania na pocztę: zobacz [odpowiedz na pocztę
zatwierdzonym szkicem](howto/answer-mail-with-approved-draft.md).

**Microsoft Work IQ** to hostowany serwer samego Microsoftu, do pytania o pocztę,
spotkania, czaty i pliki jednym wywołaniem. Różni się tym, na co pozwala:

- Blokuje zmiany - tworzenie, aktualizację, wysyłanie - dopóki administrator
  tenanta nie dopuści ich polityką.
- Jest rozliczany w Copilot Credits i domyślnie zwraca 25 wyników.
- Loguje wyłącznie przez Microsoft Entra, jako osoba, która się łączy: zarejestruj
  aplikację z uprawnieniem Work IQ i
  przekierowującym URL tej konsoli, który pokazuje okno połączenia, a przy
  łączeniu wpisz jej client ID. Entra nie rejestruje klienta na miejscu, więc
  client ID nie jest opcjonalny.

Serwerów Work IQ per aplikacja - Mail, Calendar, Teams, SharePoint, OneDrive i
Word - nie ma już w katalogu, bo Microsoft utrzymuje je tylko dla zgodności.
Połączenie już utworzone z jednym z nich działa dalej, po swoim adresie. Agent,
który podpina taki serwer jako własną usługę każdej osoby, zostanie odrzucony przy
następnej publikacji: podepnij zamiast niego **Microsoft 365 (self-hosted)** albo
**Microsoft Work IQ**.

### Gmail i Google Workspace { #gmail-and-google-workspace }

### MCP czy gotowe capabilities Google { #choose-mcp-or-built-in-google-capabilities }

Dla operacji Gmail, Kalendarza, Dysku, Dokumentów, Arkuszy i Prezentacji obsługiwanych przez AgenticOS zacznij od [gotowych capabilities](integrations.md). Wywołują zwykłe API Google, bez udziału w Developer Preview hostowanego MCP i bez klienta OAuth dla agenta AI. Administrator konfiguruje Google raz w **Vault → Integracje**; użytkownicy podłączają konta w **Ustawienia czatu → Preferencje → Twoje konta** lub **Integracje** (`/mcp-servers`), gdzie wbudowane usługi są na początku listy. Agent może też używać jawnie wybranych kont organizacji. Można podłączyć kilka kont.

Hostowane serwery Workspace MCP Google są inną opcją, ale mają dodatkowe wymagania: udział w Developer Preview, włączone API produktu i MCP, klient OAuth oznaczony jako klient agenta AI oraz poprawny callback. Przyjęcie do preview i zgody administratorów mogą opóźnić konfigurację; nie obiecuj natychmiastowego dostępu ani stałego czasu oczekiwania. Samodzielnie hostowane i zewnętrzne serwery Workspace MCP mają własną konfigurację i nie są tą samą usługą preview. Zobacz [wymagania konfiguracji MCP Google](https://developers.google.com/workspace/guides/configure-mcp-servers).

Weryfikacja OAuth jest oddzielna od przyjęcia do MCP. Zewnętrzna aplikacja z zakresami sensitive lub restricted może wymagać kontroli Google; istnieją wyjątki dla uprawnionych zastosowań wewnętrznych, osobistych i testowych. Zakresy restricted mogą wymagać także oceny bezpieczeństwa. Dotyczy to również capabilities: nie omijają weryfikacji. Zobacz [weryfikację sensitive scopes](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) i [restricted scopes](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification). Sprawdź faktyczny status aplikacji, zamiast twierdzić, że każde połączenie musi czekać na kontrolę.

Pomagając podłączyć Google, ustal operację i właściciela kont. Preferuj gotową capability, jeśli ją obsługuje; zaproponuj MCP dla dodatkowych narzędzi, już skonfigurowanego serwera lub preferencji użytkownika. Sprawdź faktyczne powiązania agenta i dostęp do kont przed obietnicą wykonania działania. Przy braku dostępu skieruj administratora do konfiguracji dostawcy albo użytkownika do podłączenia własnego konta. Obecność capability w AgenticOS nie oznacza, że jest włączona i podłączona dla danego agenta.

### Oficjalne zdalne serwery Google { #official-google-remote-servers }

Katalog zawiera hostowane serwery Workspace od Google: Gmail, Calendar, Drive,
Docs, Sheets, Slides, Chat, People, Classroom i Universal Search. Są to usługi
Developer Preview, niezależne od samodzielnie hostowanej integracji Workspace.
Dołącz do programu testowego Google, włącz API produktu i usługę MCP, a następnie
utwórz klienta OAuth typu web przeznaczonego dla agenta AI. Zarejestruj dokładny
adres callback z okna połączenia i podaj tam identyfikator oraz sekret klienta.
Chat wymaga też skonfigurowanej aplikacji Chat, a Classroom klasy i ucznia testowego.
Zobacz [instrukcję Google](https://developers.google.com/workspace/guides/configure-mcp-servers).

Połączenia z hostowanymi serwerami MCP Google otwierają wymagany formularz klienta przed logowaniem, z adresem przekierowania i linkiem do instrukcji Google. Identyfikator i sekret klienta są wymagane; AgenticOS nie próbuje automatycznie rejestrować klienta w Google. Odrzucenie rejestracji przez innych dostawców zwraca instrukcję naprawy zamiast ogólnego komunikatu.

Pozycje Cloud obejmują BigQuery, Cloud Storage, Cloud Run, Compute Engine, GKE,
Firestore, Cloud SQL, Spanner, Logging, Monitoring i inne. Włącz API danej usługi
i nadaj kontu rolę MCP Tool User oraz wymagane uprawnienia IAM produktu.
Sprawdź dostępność, koszty i ograniczenia regionalne w podlinkowanej instrukcji.
Secure Source Manager domyślnie używa przeglądu kodu w US Central, a Gemini
Enterprise Agent Platform zestawu generate. Zmień adres dla innego udokumentowanego
regionu lub zestawu narzędzi. [Katalog Google](https://docs.cloud.google.com/mcp/supported-products)
zawiera również usługi, których adresów lub autoryzacji jeszcze tutaj nie obsługujemy.

OAuth Google prosi o dostęp offline i ponowną zgodę, aby otrzymać token odświeżania.
Połącz ponownie istniejące konto Google, jeśli go nie ma. Publiczny handshake i lista
narzędzi nie oznaczają anonimowego dostępu do danych konta: audyt katalogu sprawdza
również metadane OAuth. Wpisy katalogu pojawiają się na istniejących instalacjach po
aktualizacji i restarcie. Konta podłącza się jawnie; zapisane adresy i dane logowania
istniejących połączeń pozostają zachowane.

| Serwer | Oficjalny adres |
| --- | --- |
| Gmail | `https://gmailmcp.googleapis.com/mcp/v1` |
| Google Calendar | `https://calendarmcp.googleapis.com/mcp/v1` |
| Google Chat | `https://chatmcp.googleapis.com/mcp/v1` |
| Google Classroom | `https://classroommcp.googleapis.com/mcp/v1` |
| Google Docs | `https://docsmcp.googleapis.com/mcp/v1` |
| Google Drive | `https://drivemcp.googleapis.com/mcp/v1` |
| Google People API | `https://people.googleapis.com/mcp/v1` |
| Google Sheets | `https://sheetsmcp.googleapis.com/mcp/v1` |
| Google Slides | `https://slidesmcp.googleapis.com/mcp/v1` |
| Google Workspace Universal Search | `https://workspacemcp.googleapis.com/mcp/v1` |
| Google API keys | `https://apikeys.googleapis.com/mcp` |
| Google Agent Registry | `https://agentregistry.googleapis.com/mcp` |
| Google Agent Search | `https://discoveryengine.googleapis.com/mcp` |
| Google AlloyDB for PostgreSQL | `https://alloydb.googleapis.com/mcp` |
| Google Android Management API | `https://androidmanagement.googleapis.com/mcp` |
| Google Apigee API hub | `https://apihub.googleapis.com/mcp` |
| Google App Lifecycle Manager | `https://saasservicemgmt.googleapis.com/mcp` |
| Google App Topology | `https://apptopology.googleapis.com/mcp` |
| Google Audit Manager | `https://auditmanager.googleapis.com/mcp` |
| Google Backup and DR Service | `https://backupdr.googleapis.com/mcp` |
| Google BigQuery Data Transfer Service | `https://bigquerydatatransfer.googleapis.com/mcp` |
| Google BigQuery Migration Service | `https://bigquerymigration.googleapis.com/mcp` |
| Google Bigtable | `https://bigtableadmin.googleapis.com/mcp` |
| Google Capacity Planner | `https://capacityplanner.googleapis.com/mcp` |
| Google Cloud Asset Inventory | `https://cloudasset.googleapis.com/mcp` |
| Google Cloud CLI | `https://cloudcli.googleapis.com/mcp` |
| Google Cloud Location Finder | `https://cloudlocationfinder.googleapis.com/mcp` |
| Google Cloud Logging | `https://logging.googleapis.com/mcp` |
| Google Cloud Monitoring | `https://monitoring.googleapis.com/mcp` |
| Google Cloud NetApp Volumes | `https://netapp.googleapis.com/mcp` |
| Google Cloud Quotas | `https://cloudquotas.googleapis.com/mcp` |
| Google Cloud Run | `https://run.googleapis.com/mcp` |
| Google Cloud SQL | `https://sqladmin.googleapis.com/mcp` |
| Google Cloud Storage | `https://storage.googleapis.com/storage/mcp` |
| Google Cloud Support API | `https://cloudsupport.googleapis.com/mcp` |
| Google Cloud Trace | `https://cloudtrace.googleapis.com/mcp` |
| Google Compute Engine | `https://compute.googleapis.com/mcp` |
| Google Database Center | `https://databasecenter.googleapis.com/mcp` |
| Google Database Migration Service | `https://datamigration.googleapis.com/mcp` |
| Google Dataform | `https://dataform.googleapis.com/mcp` |
| Google Datastream | `https://datastream.googleapis.com/mcp` |
| Google Developer Connect | `https://developerconnect.googleapis.com/mcp` |
| Google Developer Knowledge API | `https://developerknowledge.googleapis.com/mcp` |
| Google Error Reporting | `https://clouderrorreporting.googleapis.com/mcp` |
| Google Filestore | `https://file.googleapis.com/mcp` |
| Google Firebase SQL Connect | `https://firebasedataconnect.googleapis.com/mcp` |
| Google Firestore | `https://firestore.googleapis.com/mcp` |
| Google GKE | `https://container.googleapis.com/mcp` |
| Google Gemini Cloud Assist | `https://geminicloudassist.googleapis.com/mcp` |
| Google Gemini Enterprise Agent Platform | `https://aiplatform.googleapis.com/mcp/generate` |
| Google Home Developer | `https://homedevelopers.googleapis.com/mcp` |
| Google Identity and Access Management | `https://iam.googleapis.com/mcp` |
| Google Knowledge Catalog | `https://dataplex.googleapis.com/mcp` |
| Google Managed Service for Apache Kafka | `https://managedkafka.googleapis.com/mcp` |
| Google Managed Service for Apache Spark | `https://dataproc.googleapis.com/mcp` |
| Google Maps Grounding Lite | `https://mapstools.googleapis.com/mcp` |
| Google Memorystore | `https://redis.googleapis.com/mcp` |
| Google Network Intelligence Center | `https://networkmanagement.googleapis.com/mcp` |
| Google Oracle Database@Google Cloud | `https://oracledatabase.googleapis.com/mcp` |
| Google Organization Policy Service | `https://orgpolicy.googleapis.com/mcp` |
| Google Pay and Wallet | `https://paydeveloper.googleapis.com/mcp` |
| Google Personalized Service Health | `https://servicehealth.googleapis.com/mcp` |
| Google Policy Assist | `https://policyassist.googleapis.com/mcp` |
| Google Policy Troubleshooter | `https://policytroubleshooter.googleapis.com/mcp` |
| Google Pub/Sub | `https://pubsub.googleapis.com/mcp` |
| Google Recommender | `https://recommender.googleapis.com/mcp` |
| Google Resource Manager | `https://cloudresourcemanager.googleapis.com/mcp` |
| Google Secure Source Manager | `https://securesourcemanager.us-central1.rep.googleapis.com/mcp/code_review` |
| Google Security Command Center Management | `https://securitycentermanagement.googleapis.com/mcp/manage-services` |
| Google Service Metadata API | `https://cloud.googleapis.com/mcp` |
| Google Spanner | `https://spanner.googleapis.com/mcp` |
| Google Stitch | `https://stitch.googleapis.com/mcp` |
| Google Unified Maintenance | `https://maintenance.googleapis.com/mcp` |

Usługi katalogu korzystają z dołączonych znaków marek, w tym osobnych ikon aplikacji Workspace. Wpisy rejestru bez logo otrzymują ikonę usługi lub kategorii, np. kalendarz dla CalendarMCP. Prywatne połączenia bez klasyfikacji zachowują monogram. Renderowanie ikon nie pobiera faviconów od stron trzecich.

**Google Workspace (self-hosted)** to
[`taylorwilsdon/google_workspace_mcp`](https://github.com/taylorwilsdon/google_workspace_mcp),
uruchamiany z `--transport streamable-http` i `MCP_ENABLE_OAUTH21=true`, z Twoim
własnym klientem Google OAuth. Przeszukuje i czyta Gmaila, tworzy szkice i wysyła
pocztę w wątku oraz obsługuje Calendar, Drive i Sheets. Wpisz jego adres,
kończący się na `/mcp`; każde połączenie loguje się jako jedno konto Google. [Odpowiedz
na pocztę zatwierdzonym szkicem](howto/answer-mail-with-approved-draft.md) pokazuje,
jak odpowiada na pocztę z workflow.

Outlook jest też dostępny przez zewnętrzne usługi MCP. Dołączony rejestr zawiera
wpisy Mintive (formerly MintMCP) dla poczty i kalendarza:

| Wpis w rejestrze | URL serwera |
| --- | --- |
| `com.mintmcp/outlook-email` | `https://outlook-email.mintmcp.com/mcp` |
| `com.mintmcp/outlook-calendar` | `https://outlook-calendar.mintmcp.com/mcp` |

Znajdź wpis w katalogu MCP lub dodaj jego URL jako własny serwer. Skorzystaj z
[instrukcji dostawcy](https://mintive.com/servers), skonfiguruj konto i
autoryzację, a następnie przetestuj połączenie i wybierz narzędzia agenta.
Dostępność, uprawnienia i ewentualne opłaty zależą od dostawcy. Wpis w rejestrze
nie oznacza testu całej integracji z AgenticOS. Przed włączeniem narzędzi zapisu
sprawdź opisane poniżej tryby zatwierdzania.

## AgenticOS jako serwer MCP { #agenticos-as-an-mcp-server }

Wszystko powyżej to platforma wołająca inne serwery. Sama też jest serwerem:
**`/mcp`** na hoście API mówi MCP przez streamable HTTP, więc Claude Code, Claude
Desktop albo dowolny klient MCP może obsługiwać organizację — listować i tworzyć
agentów, uruchamiać ich, czytać runy i ich koszt, zasilać i przeszukiwać bazy
wiedzy, zapraszać członków.

Serwer jest zbudowany na [FastMCP](https://gofastmcp.com): obsługuje protokół i
endpointy OAuth 2.1, a AgenticOS dostarcza narzędzia i każdą decyzję stojącą za
logowaniem.

Klient loguje się przez przeglądarkę: rejestruje się, otwiera w konsoli stronę
zgody, na której wybierasz organizację i to, co może robić, i dostaje token ważny
godzinę, który sam się odnawia. Nigdzie nie wklejasz klucza.

Rejestracja nie wymaga poświadczeń, więc jest limitowana per adres jak logowanie,
a klient, z którym nikt nie dokończył logowania, znika po dobie.

W konsoli **Ustawienia → Klienci MCP** pokazuje adres tego serwera i dokładne polecenie albo konfigurację dla Claude Code, Codexa, Claude Desktop, Cursora i VS Code, dla obu sposobów logowania.

```bash
claude mcp add --transport http agenticos https://<your-deployment>/mcp
```

Albo połącz się [kluczem API organizacji](api.md#organization-api-keys), jeśli
klient nie potrafi otworzyć przeglądarki:

```bash
claude mcp add --transport http agenticos https://<your-deployment>/mcp \
  --header "Authorization: Bearer $AGENTICOS_KEY"
```

Połączenie działa jako członek, który wydał klucz, w granicach uprawnień klucza.
Każde narzędzie to wywołanie [publicznego API](api.md) tym kluczem, więc jest
odrzucane, limitowane i audytowane dokładnie tak jak to samo żądanie po HTTP;
odmowa wraca jako błąd narzędzia nazywający brakujące uprawnienie.

Zatwierdzanie osobistych routines i watchy wymaga jawnego scope’u `personal:consent`, wybranego w **Własny** (Custom) przy wystawianiu klucza lub autoryzacji klienta MCP. Nie zawiera go żaden preset, także **Pełny dostęp** (Full access). Potwierdzenie pozwala credentialowi zatwierdzać trwałe routines i watche korzystające z twoich osobistych połączeń i danych; zwykłe scope’y `agents:run` i `runs:view` tego nie umożliwiają. Istniejące klucze i autoryzacje MCP nie zyskują osobistej zgody automatycznie.

Sprawdzenie połączenia aktualizuje wykryte narzędzia i status. Dlatego `test_my_connection` wymaga nowego potwierdzenia przy każdym wywołaniu.

| Narzędzie | Wymaga |
| --- | --- |
| `whoami` | — |
| `list_agents`, `get_agent`, `list_capabilities`, `get_capability`, `list_models`, `search_mcp_servers` | `agents:view` |
| `create_agent_draft` | `agents:create` |
| `update_agent_draft`, `test_agent_draft` | `agents:edit` |
| `list_sandbox_connections`, `list_sandbox_runtimes`, `get_sandbox_policy` | `connections:view` |
| `list_org_connections` | `mcp:manage` |
| `list_mcp_connection_tools`, `get_mcp_connection_tool` | `mcp:manage` (organizacja); własne połączenia osobiste (klucz: `agents:run` i `personal:consent` albo własny prywatny czat) |
| `publish_agent` | `agents:publish` na tym agencie |
| `discard_agent_draft` | `agents:edit`, dla twojego draftu, który nigdy nie był opublikowany |
| `run_agent` | `agents:run` |
| `list_routines` | `agents:view` |
| `create_routine`, `run_routine_now` | `agents:run` na agencie; w przebiegu samego agenta `create_routine` może pominąć `agent_id`, co oznacza tego agenta |
| `update_routine`, `delete_routine` | twórca rutyny albo `agents:edit` na jej agencie |
| `list_runs`, `get_run`, `read_run_transcript`, `read_run_tool_call`, `read_conversation`, `read_conversation_tool_call`, `list_conversations`, `get_spend` | `runs:view` |
| `report_run_outcome` | `runs:view`, `agents:run`; bez pytania działa tylko w rozmowie z osobą, dla której działa agent, a wszędzie indziej, także w czacie projektu lub udostępnionym, pyta przy każdym wywołaniu, bo etykieta staje się dowodem w ocenach |
| `create_conversation` | `agents:run` |
| `update_proactivity_settings` | `org:settings`, `budgets:manage` |
| `list_knowledge_bases`, `search_knowledge` | `collections:view` |
| `list_embedding_models` | — |
| `create_knowledge_base` | `collections:create` Aby utworzyć prywatną bazę wiedzy lub agenta, przekaż `visibility="private"` do `create_knowledge_base` lub `create_agent_draft`. Domyślnie oba zasoby widzi organizacja. |
| `import_project_files_into_knowledge_base` | Odczyt projektu i edycja bazy. Przekaż do 25 ścieżek do oryginałów. Sprawdź `get_knowledge_ingestion` i status każdego dokumentu pod kątem błędów. |
| `inspect_project_csv`, `import_project_csv_batch` | Na prywatnym czacie użyj `inspect_project_csv`, a na czacie projektu narzędzia `inspect_current_project_csv` z Projects. Sprawdź nagłówki i skrót, przypisz kolumny i z prawem edycji tabeli dodaj do 200 rekordów na wywołanie. Model dostaje liczniki i numery odrzuconych rekordów. Kontynuuj, aż `next_offset` zwróci null. Inspektor wykrywa średnik jako separator. Aby użyć wymaganej kolumny również jako klucza rekordu, zmapuj jej identyfikator i przekaż ten sam identyfikator w `external_id_from`. |
| `add_document` | `collections:edit` |
| `list_skills` | `skills:view` |
| `create_skill` | `skills:create` |
| `get_skill`, `list_skill_versions`, `get_skill_version` | `skills:view`; agenci, których wywołujący nie widzi, są tylko policzeni |
| `update_skill`, `add_skill_resource` | `skills:edit` |
| `list_skill_improvements`, `get_skill_improvement` | `skills:view` i `runs:view` |
| `estimate_skill_improvement`, `start_skill_improvement`, `estimate_next_skill_improvement_step`, `run_next_skill_improvement_step`, `retry_skill_improvement_step`, `accept_skill_improvement`, `end_skill_improvement` | prawo edycji skilla i `runs:view`; przypięcie gorszych agentów także `agents:publish` na każdym z nich |
| `change_skill_version` | prawo edycji agenta; wejście na żywo także `agents:publish` |
| `list_skills_behind_main` | `skills:view` |
| `estimate_skill_update_check`, `start_skill_update_check`, `estimate_skill_catch_up`, `start_skill_catch_up` | prawo edycji skilla i `runs:view`; sprawdzenie aktualizacji także dostęp do agenta |
| `return_skill_fork_to_main` | prawo edycji każdego agenta; wejście na żywo także `agents:publish` |
| `list_context_files`, `get_context_file` | `context:view` |
| `create_context_file` | `context:create` |
| `update_context_file` | `context:edit` |
| `list_projects` | `projects:view` |
| `get_project` | dostęp do projektu |
| `create_project` | `projects:create` |
| `list_members` | `members:view` |
| `invite_member` | `members:manage` i `roles:manage` |
| `list_pending_approvals` | — (własne wywołania platformy); kolejka organizacji z `approvals:decide`. Niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i wątku rekordu. |
| `propose_plan` | — (pokazuje plan i niczego nie zmienia; zawsze pyta, a jego zatwierdzenie obejmuje wymienione w planie wywołania, zob. [zarządzanie](governance.md#plan-approval)) |
| `decide_approval` | `approvals:decide`, w połączeniu zalogowanym jako osoba; nigdy we własnym przebiegu agenta |
| `create_virtual_table_view`, `update_virtual_table_view`, `delete_virtual_table_view` | `tables:edit` na tabeli; widok innego członka także `tables:edit` dla wszystkich tabel |
| `set_default_virtual_table_view`, `archive_virtual_table`, `restore_virtual_table`, `import_virtual_table_records` | `tables:edit` na tabeli |
| `estimate_column_fill`, `get_column_fill`, `list_cells_to_review` | `tables:view` na tabeli; wycena wymaga prawa edycji tabeli kolumny. `get_column_fill` pokazuje, kto uruchomił wypełnianie, ile kosztowało i dlaczego się zatrzymało, więc jest niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i wątku rekordu. |
| `start_column_fill` | prawo edycji tabeli i `agents:run` na agencie kolumny; zawsze pyta, a żaden zatwierdzony plan go nie obejmuje, bo każda komórka to płatny przebieg agenta |
| `stop_column_fill`, `keep_filled_cell` | prawo edycji tabeli |
| `list_record_revisions` | `tables:view` na tabeli. Pokazuje, kto i na co zmienił rekord, więc jest niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i wątku rekordu. |
| `restore_record_revision` | prawo edycji tabeli i rewizja, którą wywołujący odczytał; zawsze pyta |
| `preview_column_type_change` | prawo edycji kolumn tabeli; niczego nie zmienia, a jego `losses` wraca z `update_virtual_table_schema`, by opróżnić to, czego nie da się przekształcić |
| `import_project_file_into_table`, `get_table_import`, `stop_table_import` | dostęp do pliku projektu i `tables:edit` na tabeli; import zawsze pyta i działa w tle. `get_table_import` cytuje wiersze odrzucone z pliku, więc jest niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i wątku rekordu. |
| `get_sprint`, `read_calendar_view`, `read_timeline_view` | `tables:view` na tabeli; każdą warstwę i link czyta z dostępem wywołującego. Warstwy kalendarza zawierają własne zadania i przebiegi agentów wywołującego, więc `read_calendar_view` jest niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i wątku rekordu. |
| `complete_sprint` | prawo edycji tabeli; zawsze pyta, a każdy rekord przenosi względem odczytanej rewizji |
| `list_record_comments`, `comment_on_record` | `tables:view` na tabeli; wzmianki w komentarzu powiadamiają tylko osoby, które mogą ją otworzyć. `list_record_comments` jest niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i wątku rekordu. |
| `delete_task` | prawo edycji tablicy zadania |
| `repeat_task` | dostęp do zadania i `agents:run` na agencie, którego rutyna tworzy każdą kopię; zawsze pyta. Rutyna wskazuje zadanie tylko po id i wywołuje `copy_task`, więc tekst zadania nigdy nie staje się jej promptem. Każde wystąpienie tworzy jedną kopię, także co godzinę, a ponowione wystąpienie znajduje kopię, którą już zrobiło |
| `copy_task` | prawo edycji tablicy zadania; serwer kopiuje zadanie i zwraca tylko id kopii; pyta, gdy kopia przekazuje pracę agentowi |
| `list_project_files`, `read_project_file` | dostęp do projektu. Niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i w wątku rekordu. |
| `list_project_resources` | dostęp do projektu. Niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i w wątku rekordu, bo czytelnicy mogą widzieć różne powiązane zasoby. |
| `update_project`, `write_project_file`, `link_project_resources`, `unlink_project_resource` | prawo edycji projektu |
| `get_sharing`, `share_resource`, `unshare_resource`, `set_resource_visibility` | prawo udostępniania zasobu; nigdy sekretu, połączenia MCP ani źródła zdarzeń. `get_sharing` wymienia, kto ma dostęp, więc nie jest oferowane w czacie grupowym, czacie projektu, czacie udostępnionym ani w wątku rekordu. |
| `list_apps`, `get_app`, `list_app_versions` | dostęp do aplikacji. `list_apps` i `get_app` zwracają publiczny link aplikacji, a `list_app_versions` jej uruchomienia i zgody, więc żadne z nich nie jest dostępne w czacie grupowym, czacie projektu, czacie udostępnionym ani w wątku rekordu. |
| `archive_app`, `restore_app` | prawo edycji aplikacji. Odpowiedź pomija publiczny link. |
| `archive_agent`, `restore_agent`, `set_agent_budget` | `agents:edit` na agencie |
| `archive_workflow`, `restore_workflow` | `workflows:edit` na workflow |
| `remove_knowledge_document`, `remove_knowledge_source` | prawo edycji bazy wiedzy |
| `list_groups` | `members:view` |
| `create_group` | `members:manage` |
| `add_group_member`, `remove_group_member` | `members:manage` albo prowadzenie tej grupy |
| `change_member_role` | `roles:manage`; nigdy na właściciela |
| `start_mcp_connection` | `agents:view`; logowanie odbywa się we własnej sesji konsoli tej osoby |
| `list_chat_apps` | `channels:manage`. Niedostępne w czacie grupowym, czacie projektu, czacie udostępnionym i w wątku rekordu. |
| `list_my_chat_accounts`, `get_my_agenda` | — (własne dane wywołującego; niedostępne w czacie grupowym, czacie projektu i czacie udostępnionym ani w przebiegu uruchomionym kluczem API lub dla gościa opublikowanego czatu, gdzie nie słucha żadna osoba) |
| `list_my_connections`, `test_my_connection`, `set_my_language`, `set_my_profile` | — (własne wywołującego; klucz wymaga `agents:run` dla `test_my_connection`) |
| `list_improvements`, `get_improvement` | `runs:view` i dostęp do odczytu agenta |
| `estimate_improvement`, `start_improvement`, `use_attempt`, `accept_improvement`, `estimate_next_improvement_step`, `run_next_improvement_step`, `estimate_improve_again`, `improve_again`, `end_improvement` | dostęp do edycji agenta i `runs:view`; uruchomienie także `datasets:run`, publikacja `agents:publish` |
| `list_datasets` | `datasets:view` |
| `get_eval_run` | `runs:view` |
| `estimate_knowledge_draft`, `draft_knowledge_topic` | `runs:view` i dostęp do edycji bazy wiedzy tematu |
| `list_watches`, `delete_watch` | własne obserwacje wywołującego |
| `create_watch`, `update_watch`, `archive_watch` | sama osoba - zalogowana, przez wydany przez nią klucz lub token MCP albo w jej prywatnym czacie; `agents:run` przy wyborze agenta |
| `list_housekeeping_suggestions` | — (wymienia tylko to, z czym wywołujący może coś zrobić; kwoty wymagają `runs:view` albo `budgets:manage`) |
| `archive_agent` | `agents:edit` na tym agencie |
| `archive_routine` | twórca rutyny albo `agents:edit` na jej agencie |
| `archive_knowledge_base`, `update_knowledge_source` | prawo zapisu do tej bazy wiedzy |
| `archive_skill` | `skills:edit` na tym skillu |
| `archive_skill_fork` | `skills:edit` na skillu forka |
| `deactivate_channel_bot` | `channels:manage` |
| `archive_workflow` | `workflows:edit` na tym workflow |
| `archive_mcp_connection` | `mcp:manage` (organizacja); własne połączenia osobiste (klucz: `agents:run` i `personal:consent` albo własny prywatny czat) |
| `keep_resource` | dostęp, który pokazuje podpowiedź dla zasobu |

Narzędzie platformy `read_conversation` pomija tury odrzucone przez guardrail
i cytaty odpowiedzi. `list_conversations` pomija rozmowy zawierające odrzucone
tury, aby wygenerowany tytuł nie powtórzył ich treści modelowi. Konsola zachowuje
pełny transkrypt dla uprawnionej osoby.

Narzędzia Popraw i evali wołają trasy, które nie należą jeszcze do publicznego API:
odpowiadają Architektowi w aplikacji i klientowi MCP zalogowanemu przez OAuth, a
kluczowi API organizacji odmawiają tak jak trasa konsoli. To akcje samego
[kreatora Popraw](authoring.md#the-improve-wizard), więc obowiązują jego
sprawdzenia, a Architekt używa tych, które coś zmieniają, tylko na prośbę. Klient MCP
też może uruchamiać, przyjmować, publikować i kończyć sesje; tam zamiast karty
Architekta decyduje własne okno zgody klienta.

Narzędzia porządków działają na podpowiedziach
[Porządków](governance.md#housekeeping). `list_housekeeping_suggestions` je
czyta; narzędzia archiwizacji, `deactivate_channel_bot`,
`update_knowledge_source` i `keep_resource`
pytają o zgodę przy każdym wywołaniu, także przy stałej zgodzie, podobnie jak
`update_routine`, `update_watch` i `update_eval_suite`, które wstrzymują rutynę,
obserwację albo zestaw ewaluacji. Żadne narzędzie porządków nie usuwa:
podpowiedź usunięcia wykonuje się w konsoli. Tak jak narzędzia Popraw, trasy
podpowiedzi, Zostaw, wyłączania botów kanałów i archiwizacji serwerów MCP
odpowiadają Architektowi w
aplikacji i klientowi MCP zalogowanemu przez OAuth, a nie kluczowi API
organizacji.

Wyszukiwanie przez `list_projects` zwraca tylko ID i nazwy projektów.
Instrukcje i konfigurację wybranego projektu odczytuje `get_project`.
To operacja tylko do odczytu: przy `writes` działa bez akceptacji,
z zachowaniem uprawnień pytającej osoby do projektu.

Agenta da się tu zbudować od początku do końca: utworzyć szkic, edytować go,
wypróbować jako nieopublikowany draft przez `test_agent_draft` - run testowy,
liczony do budżetu i zapisywany, odrzucany z podaniem powodu, gdy draft by się nie
opublikował - i opublikować przez `publish_agent`, które wykonuje te same
sprawdzenia co przycisk **Opublikuj** (Publish) w konsoli. `cron_expression` rutyny jest
liczony w UTC. `set_my_language` przełącza język konsoli wywołującego (`en`, `pl`
albo `de`) na każdym urządzeniu, na którym się loguje, a `set_my_profile`
zapisuje jego rolę i to, czym się zajmuje, co od tej pory słyszy każdy agent.
`create_skill` zapisuje procedurę, która zadziałała, jako [skill](skills.md) - na
„zrób z tego skill”.

Celowo nie ma tu dotykania poświadczeń ani usuwania agenta, tabeli czy projektu.
Usunąć można draft agenta, który wywołujący sam utworzył i nigdy nie opublikował -
to cofnięcie draftu utworzonego przez pomyłkę - rutynę, zapisany widok, zadanie oraz
dokument lub źródło bazy wiedzy; agenty, workflow, tabele i aplikacje się
archiwizuje i przywraca. Podłączone aplikacje są
widoczne w **Ustawienia → Klienci MCP**, gdzie odłączenie kończy ich dostęp razem
z każdym tokenem. Wywołania, które coś
zmieniają, czekają na zatwierdzenie, jak wyjaśnia [sekcja wyżej](#which-calls-wait-for-a-person).

Narzędzia draftów przyjmują skonfigurowane wiązania możliwości oraz same identyfikatory.
Na przykład `capabilities: [{id: sandbox, config: {backend: service,
include_execute: true}}]` daje agentowi programistycznemu powłokę na domyślnym
hoście sandboxa organizacji. `list_capabilities` zwraca `config_schema`;
`list_sandbox_connections`, `list_sandbox_runtimes` i `get_sandbox_policy`
pozwalają sprawdzić hosty, aliasy runtime’ów i ograniczenia przed wyborem ustawień.
Sandbox tylko na pliki (`state`) nie wykonuje poleceń.

`update_agent_draft.add_capabilities` dodaje lub aktualizuje wiązania: pominięte
pola zachowują wartości, a podany `config` zastępuje całą konfigurację. Najpierw
odczytaj draft, żeby zachować potrzebne ustawienia. Oba narzędzia przyjmują
`mcp_servers`: identyfikatory połączeń organizacji z `list_org_connections` albo
osobiste klucze katalogowe z `search_mcp_servers`. Identyfikator osobistego
połączenia nie należy do współdzielonej specyfikacji. Lista wiązań MCP jest
zastępowana w całości; `[]` odłącza wszystkie. Tworzenie przyjmuje też `skill_ids`
i `collection_ids`. Testowanie i publikowanie zachowują te same zasady walidacji i akceptacji.

### Udostępnienie go agentowi { #giving-it-to-an-agent }

Ten sam serwer jest też bindingiem MCP, który może mieć każdy agent, więc agent
odpowie na „co wczoraj padło” albo „którzy agenci używają tej bazy wiedzy” z
własnych zapisów platformy. W Builderze to pierwsza karta w **Serwerach MCP**,
nazwana jak to wdrożenie; jej włączenie wiąże go jako
`mcp_servers: [{account: platform, approval: writes}]`.

- **Działa jako osoba, dla której działa agent.** Run tworzy krótkotrwały klucz z
  uprawnieniami tej osoby, więc agent Viewera czyta to, co może czytać Viewer, i
  niczego nie tworzy. Nic nowego nie jest przyznawane, a gdy za runem nikt nie
  stoi - publiczny widget, harmonogram działający w niczyim imieniu - bindingu nie
  ma.
- **Zmiany używają zaufanych wartości domyślnych platformy.** Wersje robocze i zwykłe
  rekordy działają bez potwierdzenia; działania o istotnych skutkach i możliwa nowa
  praca agenta nad zadaniem pytają. `set_my_language` i `set_my_preferences` nie
  wymagają zgody. Autor może wymagać jej dla domyślnie swobodnych operacji.
  Zobacz [reguły zgód](#which-calls-wait-for-a-person).

- **Narzędzia można zawęzić** w ustawieniach karty, które grupują je według tego,
  na czym działają - tabele, zadania, workflowy, agenci, bazy wiedzy, skille,
  projekty, automatyzacje, aplikacje, runy, połączenia i konto - a każde narzędzie,
  które coś zmienia, oznaczają ikoną, która mówi o tym po najechaniu.
- **Każde narzędzie działa bez pytania albo najpierw pyta.** Ustawienie grupy
  zmienia wszystkie jej narzędzia, a tarcza obok narzędzia zmienia tylko je. Spec
  przechowuje własne ustawienie narzędzia w `tool_approval` powiązania, pod nazwą
  narzędzia; publikacja odrzuca nazwę, której platforma nie oferuje. Zgoda na
  zmianę bez pytania dotyczy tylko tego narzędzia: domyślne ustawienie powiązania
  pozostaje `writes` albo staje się `all`, gdy pytają wszystkie odczyty, więc
  odczyt dodany później do platformy też pyta.
- **Niektóre narzędzia zawsze pytają.** `invite_member` i
  `update_proactivity_settings` zmieniają, kto ma uprawnienia w organizacji, a
  działają z uprawnieniami osoby, dla której agent działa, nie jego autora - więc
  agent opublikowany przez Buildera nie zaprosi Admina bez pytania w runie
  Ownera. Ich tarczy nie da się wyłączyć, a publikacja odrzuca dla nich `never`.
  W czacie możesz wyrazić zgodę przez **Zatwierdzaj wszystko**. Sama zapamiętana decyzja dla narzędzia nie wystarcza.
- **Część z nich może działać bez pytania w rozmowie.** Narzędzie, które osoba
  widzi i może cofnąć - jej własne rutyny i obserwacje, testy, pliki projektu,
  importy, synchronizacje, edycja skilla lub pliku Context, uruchomienie agenta
  albo workflowu - można ustawić tak, by działało bez pytania, a publikacja
  przyjmuje dla niego `never`. Działa wtedy bez pytania tylko w rozmowie z osobą,
  dla której agent działa: w jej własnym czacie albo w wiadomości prywatnej.
  Rutyna, wyzwalacz, krok workflowu, czat grupowy, czat projektu, czat udostępniony
  do edycji, klucz API i delegat nadal pytają za każdym razem. Usunięcie rutyny działa bez pytania tylko dla własnej rutyny tej
  osoby; cudza pyta. Publikacja, udostępnianie, widoczność, role, organizacja,
  ewaluacje i ulepszanie nigdy do nich nie należą.

Szablon **AgenticOS** wiąże go właśnie tak, z tymi narzędziami ustawionymi na
działanie bez pytania, podobnie jak każdy agent tworzony od
zera, więc agent od razu sięga do platformy - i ustawia rutynę albo przełącza język
konsoli, gdy się go o to poprosi.

W przebiegu samego agenta `whoami` zwraca też `run_agent_id`, czyli agenta, do którego
przebieg należy, a `create_routine` bez `agent_id` planuje właśnie jego. Klucz API
ani klient MCP nie mają takiego agenta i podają go jawnie. Delegat, który go pomija,
planuje agenta, dla którego wydano jego poświadczenie, czyli ten, który rozpoczął przebieg.

### Desktop, mobile i lokalne środowiska { #desktop-mobile-and-local-environments }

Serwer MCP wyjaśnia te same rozróżnienia co instrukcje agentów: Desktop może korzystać z zatwierdzonego folderu, przeglądarki, modelu lub usługi HTTP MCP wybranych dla rozmowy. Mobile nie udostępnia wykonania desktopowego. Nadal potrzebna jest natywna zgoda; MCP nie wybiera folderu ani nie nadaje dostępu za użytkownika.

`create_project` przyjmuje `backend` (`auto`, `state`, `service`) i opcjonalne `sandbox_connection_id` wspólnego środowiska serwerowego. Zwrócony backend nie opisuje osobistego wyboru Komputer. Lokalne foldery i wspólne kopie pozostają osobne, a odpowiedzi we wspólnym czacie mogą ujawniać lokalną treść. Przewodnik Architecta zawiera strony Desktop, Mobile i Sandbox; każde uruchomienie otrzymuje opis faktycznie wybranych lokalnych zasobów po ich walidacji.

## Czego MCP ci nie daje { #what-mcp-does-not-get-you }

- **Gwarancji pokrycia.** Wpisy katalogowe to metadane. Narzędzia należą do
  dostawcy i mogą zmienić ci się pod ręką między jedną turą a następną.
- **Zatwierdzeń, które wiedzą, co robi narzędzie.** Polityka `writes` ufa, że
  serwer oznaczył narzędzia tylko do odczytu; narzędzie tak oznaczone, które coś
  zmienia, uruchamia się bez pytania. Dla serwera, którego nie kontrolujesz, użyj
  `all` i zawęź `allowed_tools`. Zobacz [które wywołania czekają](#which-calls-wait-for-a-person).
- **Przypisania kosztów.** To, co serwer robi po swojej stronie, nie jest
  w [budżecie](governance.md#budgets) tej platformy. Są w nim tylko tokeny
  modelu.

## Podsumowanie { #recap }

- Serwer MCP to **URL, który ktoś wkleił**, a jego narzędzia pojawiają się bez
  deploymentu.
- Połączenia **osobiste** docierają do asystenta jednego członka; tylko
  połączenia **organizacji** może wskazać opublikowany spec.
- Każdy adres we flow OAuth jest **sprawdzany i przypinany**, łącznie z tymi,
  które wybrał zdalny serwer.
- Token nigdy nie podąża za przeniesionym URL-em, wyłączone połączenie nie wydaje
  żadnego, a usunięcie połączenia wyrejestrowuje to, co ono zarejestrowało.
- Nieosiągalny serwer zostaje **pominięty**, a nie podnosi wyjątku — tura
  odpowiada bez tych narzędzi.

Każda zaplanowana kontrola obejmuje najwyżej 64 aktywne serwery organizacji, zaczynając od najdawniej sprawdzanych, i wykonuje najwyżej osiem prób równocześnie. Nieużyteczne poświadczenia również aktualizują czas kontroli, bez zgłaszania awarii. Większe instalacje sprawdzają więc wszystkie serwery w kolejnych cyklach.

Odświeżenie OAuth ma osobną krótką transakcję: blokuje i ponownie sprawdza konto, wymienia poświadczenie i zatwierdza zapis przed zwróceniem tokena. Anulowanie czeka na zakończenie tej operacji; późniejszy rollback uruchomienia jej nie cofa. Błąd zapisu po wymianie u dostawcy jawnie przerywa żądanie i może wymagać ponownej autoryzacji konta. Polling skrzynek używa osobnej blokady doradczej konta; pozycja odczytu i zlecone zadania zatwierdzają się razem, a nieprawidłowa odpowiedź wycofuje tylko pracę tej skrzynki.

Kolejka kontroli stanu korzysta z osobnego, indeksowanego znacznika czasu. Odświeżenie OAuth ani polling skrzynki nie przesuwają kolejnej kontroli serwera. Po migracji istniejące serwery trafiają do kolejki jako jeszcze niesprawdzone.

## Budowanie workflows i tabel { #workflow-and-table-tools }

Serwer platformy MCP udostępnia też narzędzia workflows i Virtual Tables. Zacznij od `list_workflow_definitions`, `get_workflow_definition`, `list_workflow_nodes` i `get_workflow_node`. Twórz i zapisuj prywatne grafy przez `create_workflow_draft` i `update_workflow_draft`, zachowując `expected_revision`. `test_workflow_draft` przyjmuje opcjonalne `entry_node_id`; przed ogłoszeniem sukcesu sprawdź `get_workflow_execution` i `get_workflow_execution_steps`. Test może wywołać prawdziwe API i zapisać dane. `publish_workflow` aktywuje skonfigurowane wejścia, wymaga dotychczasowych uprawnień publikacji i ukrywa przed modelem jednorazowe sekrety podpisu. Publikacja zachowująca uprawnienia człowieka nadal wymaga jego sesji; klucz API nie może ich przejąć.

Przed `run_workflow` użyj `get_workflow_input_schema`, aby sprawdzić opublikowany
kontrakt wejścia bez wykonywania workflow. Narzędzie przyjmuje `workflow_id` i
opcjonalne `version_id`, zwracając te same kontrakty `input_schema` poszczególnych
wejść co [endpoint odkrywania HTTP](api.md#running-a-workflow). Wybierz właściwe
`entry_node_id` i wyślij zgodne `fields`. Kontrakty JSON Schema Draft 2020-12,
dotychczasowe proste pola i nietypowane wejścia używają tego samego formatu
odkrywania; przyjęcie runu sprawdza kontrakt wersji przyjętej dla runu.

Narzędzie MCP zwraca tylko wejścia Manual/API, które może uruchomić powiązane
`run_workflow`. Kontrakty Form i Called by a workflow pozostają dostępne przez
odkrywanie HTTP dla właściwych im sposobów uruchamiania.

`get_workflow_input_schema` odmawia odpowiedzi większych niż 32 KiB zakodowanego
JSON, wliczając wszystkie zwracane wejścia. Nigdy nie zwraca części kontraktu.
Większe kontrakty sprawdzaj przez endpoint HTTP poza kontekstem modelu.

Do rekordów operacyjnych służą `list_virtual_tables`, `get_virtual_table`, `create_virtual_table`, `update_virtual_table_schema`, `query_virtual_table`, `add_virtual_table_record` i `update_virtual_table_record`. Zmiany schematu i rekordów zachowują kontrolę rewizji. Wszystkie narzędzia działają w organizacji wywołującego, z jego uprawnieniami i grantami zasobów; zwykłe zapisy wersji roboczych i rekordów stosują zaufane wartości domyślne, a zmiany schematu, wykonanie i publikacja zawsze pytają. Skille Architecta workflow-builder i virtual-tables wyjaśniają wybór wyzwalaczy, opakowanie udokumentowanego HTTP API, gdy brakuje integracji w galerii MCP, oraz podpięcie opublikowanego workflow jako narzędzia agenta. Poświadczenia konfiguruje się w sejfie, nigdy w grafie ani wyniku dla modelu.

Workflows i Tables używają serwera AgenticOS MCP jako wspólnego interfejsu narzędzi. Udostępniaj agentowi tylko potrzebne narzędzia.

`run_workflow` uruchamia opublikowany workflow i zwraca przyjęty run; wynik sprawdzaj przez `get_workflow_execution` albo zostaw: domyślnie wywołujący dostaje powiadomienie, gdy run się skończy. Narzędzia tabel obejmują `get_virtual_table_record`, `virtual_table_record_exists`, `upsert_virtual_table_record`, `delete_virtual_table_record` i `list_virtual_table_views`. Aktualizacja i usunięcie używają odczytanej rewizji, zwykłe rekordy zapisują się domyślnie bez pytania, usunięcie zawsze pyta, a praca agenta zachowuje warunkowy obowiązek zgody. Lista widoków używa tego samego uwierzytelnionego publicznego API i kontroli dostępu do tabeli. Dotychczasowe powiązania Workflows pozostają edytowalne. Capability Tables zostało usunięte: uprawnienia aplikacji przechodzą do `table_bindings`, a operacje na tabelach wymagają jawnego połączenia z platformowym MCP.

Oczekiwane odmowy API zwracają jawny obiekt `error` ze statusem HTTP, kodem, komunikatem i bezpiecznymi szczegółami pól. To odmowa operacji, nigdy udany zapis. Obiekt pozostaje czytelny w historii czatu; nieoczekiwane błędy serwera nadal są maskowane. Narzędzie `prepare_workflow_draft` pozwala przejrzeć tabelę i graf razem, a `check_workflow_draft` sprawdza je bez wykonywania akcji. Odświeżenie niezmodyfikowanego Architekta instaluje i podpina także skille workflow-builder i virtual-tables, zachowując obecne powiązania i odmawiając nadpisania niezapisanych zmian szkicu.

Dla istniejącego Architekta z własnymi zmianami uruchom `uv run agenticos cmd refresh-assistant --org <organization-id> --workflow-support`.

## Tworzenie Context i skilli { #context-and-skill-authoring }

Przed `update_skill` odczytaj `get_skill`; pominięte pola zachowują wartości.
`add_skill_resource` dodaje tekstowy szablon lub materiał, nie uruchamia skryptu.
Znajdź Context przez `list_context_files`, odczytaj treść i tryb przez
`get_context_file`, a zapisuj przez `create_context_file` i `update_context_file`.
Wybierz `inject` dla kontekstu każdego uruchomienia albo `link` dla odczytu na
żądanie. Oba narzędzia draftów agentów przyjmują `context_ids`; podana lista
zastępuje cały zestaw powiązań. Edycja podpiętego pliku działa przy kolejnym
uruchomieniu; zmiana powiązania draftu wymaga publikacji. Nadal obowiązują
uprawnienia i zatwierdzenia zapisów.

`update_skill`, `add_skill_resource` i
`update_context_file` zmieniają to, co działające agenty czytają przy kolejnym
uruchomieniu, więc wymagają zgody, chyba że wybierzesz **Zatwierdzaj wszystko**. Utworzenie nowego skilla lub pliku Context działa domyślnie.

### Uprawnienia źródłowe połączonego konta { #connected-account-source-authority }

Konto Google połączone przez klienta OAuth organizacji działa wyłącznie w tej organizacji. Użycie konta osobistego wymaga aktualnego członkostwa. Rotacja lub usunięcie klienta unieważnia skopiowaną zgodę do ponownego połączenia konta. Połączenia, ponowne połączenia i odłączenia kont organizacji są audytowane. Eksport osobisty zawiera metadane kont, bez tokenów i sekretów klienta.

Migracja `0293_connected_account_sources.py` wymaga ponownej zgody dla starszych kont osobistych bez potwierdzonego źródła. Jej cofnięcie usuwa zgody kont osobistych, ponieważ starsza wersja nie potrafi egzekwować organizacji źródłowej; zwykłe połączenia MCP pozostają.

Pauzy akceptacji Mirage przypinają tożsamość kont i generacje sekretów. Ich zmiana podczas oczekiwania wymaga nowego uruchomienia i zgody. Przegląd dostępu rutyny wiąże te same generacje, a zapis i komendy terminala liczą się dla rutyny jako zmiany: pytają, chyba że jej przegląd pozwala im działać bez pytania, nawet przy wyłączonych akceptacjach zapisu dla montowania.

Usunięcie członka trwale odwołuje jego osobiste zgody wydane przez tę organizację; ponowne zaproszenie wymaga nowej zgody.


Wbudowane połączenia Google, Microsoft, Slack i IMAP również działają w tym obszarze. [Wbudowane integracje](integrations.md) opisują konfigurację, wybór konta, capabilities, operacje workflow, synchronizację wiedzy i trwałe kursory zmian.

## Ograniczone odkrywanie i analiza uruchomień { #bounded-discovery }

MCP platformy zwraca najpierw podsumowania, a pełne kontrakty dopiero na żądanie. `list_org_connections` i `list_my_connections` przyjmują `q`, `limit` (1–50, domyślnie 20) i `skip`; kolejne strony wskazuje `next_skip`, aż do null. Listy pomijają zapisane schematy narzędzi i tablice agentów korzystających z połączenia. `tool_count: null` oznacza brak zapisanego katalogu, a zero — zapisany pusty katalog. Null w `allowed_tool_count` oznacza brak listy dozwolonych narzędzi. `list_my_connections(include_tools=true)` nadal obsługuje małe odpowiedzi, ale odmawia zwrócenia ponad 64 KiB.

`list_mcp_connection_tools(connection_id, account, q, limit, skip)` wyszukuje narzędzia jednego dostępnego połączenia. Zwraca nazwy, ograniczone fragmenty opisów, status listy dozwolonych narzędzi i jawną deklarację serwera `read_only_hint`. Null oznacza brak deklaracji, a nie dowód zapisu. `get_mcp_connection_tool` odczytuje jeden pełny zapisany kontrakt ze schematem wejścia. Schemat null oznacza, że go nie zachowano, a nie brak argumentów. Oba wywołania czytają ostatni zapisany katalog, bez wykonywania narzędzi ani testowania serwera; sprawdź `last_checked_at` i `tools_cached`. Odczyt organizacji wymaga `mcp:manage`, a odczyt osobisty dotyczy wyłącznie własnych połączeń.

`list_capabilities(q, limit, skip)` zwraca podsumowania; przed konfiguracją wywołaj `get_capability(capability_id)`, aby poznać schemat, wartości domyślne i kontrakty narzędzi. `list_skills` domyślnie zwraca 20 pozycji, przekazuje `q` do API i pomija fragmenty treści. `get_skill` czyta treść, a `include_usage=true` dodaje agentów korzystających z umiejętności. Odpowiedzi odkrywania mają limit 64 KiB i jawnie odmawiają przekroczenia, wskazując potrzebę zawężenia zapytania. Nie usuwają po cichu wymaganych pól schematu. Klienci MCP odczytujący konfigurację bezpośrednio z list muszą używać narzędzi szczegółów i stronicowania. Odpowiedzi REST konsoli pozostają bez zmian.

W diagnostyce `list_runs` obsługuje filtry statusu, kanału, zapisanej wersji oraz dat ze strefą czasową. Historyczne awarie nie dowodzą błędu obecnej wersji. `read_conversation` nadal czyta tylko własne chaty. `read_run_transcript` pozwala czytać autoryzowane uruchomienie, także kolegi lub kanału, według istniejących zasad `runs:view`. Pomija tury odrzucone przez guardrails przed stronicowaniem i wyklucza cytowane odpowiedzi.

Indeksy wiadomości dotyczą przefiltrowanej transkrypcji. Zwraca ograniczone okna tekstu i metadane wywołań, bez wszystkich argumentów i wyników. Korzystaj z `next_skip`, `next_offset` i `next_tool_skip`; dla dalszego fragmentu długiej wiadomości ustaw `limit=1`. `read_run_tool_call` czyta okno `args` albo `result` jednego wywołania, sprawdza zgodność identyfikatora wiadomości ze stroną i niczego nie wykonuje. Niezapisany wynik jest null. Nie przyznaje to dodatkowego dostępu do prywatnych rozmów.

Wyszukiwanie agenta po nazwie w Improve sprawdza wszystkie strony przed wyborem lub zgłoszeniem niejednoznaczności; pierwsze 100 agentów nie jest uznawane za cały katalog.

`read_conversation` stosuje te same ograniczone okna wiadomości i metadanych wywołań co analiza runów, domyślnie po 10 wiadomości. `read_conversation_tool_call` czyta wybrany zapisany wynik, także w starszych wiadomościach bez identyfikatora runu, przez niezmienione API własnych rozmów. Klienci MCP muszą korzystać ze wskaźników kontynuacji zamiast oczekiwać pełnych wyników narzędzi w transkrypcji.

## Plugin klienta AI i cykl zarządzania { #ai-client-plugin-and-lifecycle-tools }

[Przewodnik klienta AI](howto/operate-with-ai.md) opisuje instalację pluginu,
konfigurację zależności, wydawanie agentów przez evale i środowiska oraz instalację
sprawdzonych pakietów. Odkrywanie kontraktu 1 rozróżnia funkcje serwera od scopes.
Referencje vaultu zwracają ID i metadane, bez wartości ani końcówek kluczy;
sekrety wprowadza się w konsoli. Nowe operacje tylko dla asystenta wymagają OAuth.

## Ograniczone wyniki i preferencje użytkownika { #bounded-results-and-personal-preferences }

Kontrakt MCP 2 ogranicza kontekst: najpierw wyszukiwanie, domyślnie strony po 10
rekordów i kontynuacja `next_skip`. Listy zwracają metadane. Osobne narzędzia
szczegółów odczytują przypadek datasetu, treść Context, plik skilla, model,
dostawcę, środowisko, węzeł workflow lub krok wykonania. `get_authoring_schema`
udostępnia rozbudowane kontrakty na żądanie; API nadal waliduje pełne dane.
Przed zastąpieniem grafu trzeba odczytać go w całości i zachować bindings.

Udany wynik mieści się w 16 KiB. Duży odczyt wystawia pięciominutową
`continuation` dla `read_platform_details`, powiązaną z konkretnym poświadczeniem
i wcześniej autoryzowanym wywołaniem. Nie można zmienić jego argumentów ani
wybrać innego narzędzia; każda część ponownie sprawdza dostęp w API. Najpierw
sprawdź wskaźniki JSON, potem pobieraj fragmenty treści, zachowując `value_hash`
jako `expected_hash`. Fragmenty JSON trzeba złożyć przed parsowaniem. Zmiana
wyniku lub wygaśnięcie kontynuacji wymaga nowego autoryzowanego odczytu.
Duży zapis zwraca identyfikator i status: odczytaj zasób z właściwym uprawnieniem,
zamiast powtarzać zapis. Potwierdzenie żądania nie oznacza zakończenia zadania.

`prepare_solution` zachowuje przegląd pakietu przez 24 godziny, tylko dla danej
osoby i organizacji. `install_solution` przyjmuje `plan_id`, klucz instalacji i
sprawdzony hash manifestu. Trwałe potwierdzenia instalacji przeżywają ten przegląd.

`get_my_console_experience` odczytuje prezentację strony startowej czatu i przypomnień
o konfiguracji dla aktywnego członkostwa w organizacji: dostępność, wartości domyślne
organizacji, własne nadpisania i wartości efektywne. `set_my_console_experience(update)`
zmienia tylko własne nadpisania. Opcje czatu to `inbox`, `starters`, `greeting`
i `feature_hints`, a przypomnień: `enabled` i `snooze_days` (1, 3 lub 7).

Pominięte pola pozostają bez zmian; zagnieżdżony `null` przywraca dziedziczenie
jednej opcji, a `preferences: null` lub `reminders: null` resetuje całą grupę.
Zapis nie wymaga zgody, jak inne odwracalne preferencje interfejsu. Nie zmienia
ograniczeń instalacji, domyślnych ustawień organizacji, inicjatywy agenta, uprawnień
ani zgód; nie zmienia też motywu, stylu ani języka konta. Oba narzędzia wymagają
aktywnego osobistego członkostwa; nie przyjmują selektora użytkownika ani organizacji.

`get_my_preferences` odczytuje motyw, styl i język osoby wywołującej.
`set_my_preferences` zmienia tylko podane pola: motyw `light`, `dark`, `system`;
styl `standard`, `glass`, `graphite`, `midnight`, `paper`; język z enumu narzędzia.
W czacie zmiana działa od razu; inne otwarte konsole synchronizują preferencje mniej
więcej co dziesięć sekund, gdy są widoczne. Ustawienia zapisują te same wybory na
koncie. Migracja `0344_user_appearance.py` dodaje opcjonalne kolumny; dotychczasowe
konta zachowują domyślny wygląd urządzenia, dopóki nie zapiszą wyboru.

Jawny wybór zapisuje się także wtedy, gdy ekran już używa tej wartości; wybierz ją ponownie, aby powtórzyć nieudany zapis.

Duże odpowiedzi uruchomień zachowują `parked`, w tym identyfikatory oczekujących
zgód. Gdy wywołania nie mieszczą się w limicie, odpowiedź zawiera maksymalnie
dziesięć identyfikatorów zgód, `parked_total` i `approval_review_url` do konsoli.
`approval_details_omitted` oznacza niepełne argumenty: przed decyzją sprawdź tam
całe wywołania; nigdy nie zatwierdzaj na podstawie skróconej odpowiedzi.

## Administracja przez MCP {#administration-through-mcp}

Wyszukaj zadanie lub pole przez `list_administration_actions`, a następnie pobierz
kontrakt ścieżki i danych przez `get_administration_schema`. Katalog obejmuje
ustawienia instalacji, aktualizacje, diagnostykę i gotowość powiadomień push oraz
ustawienia organizacji, retencję, AI Architect, agentów systemowych, członków,
grupy i zaproszenia. Listy zawierają metadane; `read_administration` odczytuje
wybraną konfigurację w ograniczonych oknach szczegółów.

Działania organizacji wymagają jej dotychczasowych uprawnień i dotyczą wyłącznie
organizacji połączenia. `change_organization` nie nadaje administratorowi organizacji
uprawnień do instalacji. Odczyt konfiguracji AI Architect i agentów systemowych nie
tworzy zasobów. Instalacja lub odświeżenie dostarczonych asystentów jest jawnym
zapisem; może opublikować gotowe ustawienia domyślne.

Działania instalacji wymagają bieżącej flagi administratora aplikacji oraz jawnego
grantu OAuth `deployment:admin`. Ekran zgody pokazuje osobne, domyślnie niezaznaczone
pole tylko administratorom aplikacji. Aby dodać ten zakres do istniejącego
połączenia, autoryzuj je ponownie. Zakres nie należy do uprawnień ani zestawów
organizacji. Wewnętrzni agenci, rutyny i zwykłe klucze API go nie dziedziczą;
`change_deployment` jest wykluczone z narzędzi wewnętrznych agentów.

Zapisuj ustawienia instalacji przez `change_deployment` i odczytaj wynik.
Przygotowanie, zastosowanie i anulowanie aktualizacji to osobne działania:
przyjęcie żądania nie oznacza ukończenia aktualizacji. Uwierzytelnianie MCP pozostaje
dostępne w trybie konserwacji, aby uprawniony klient mógł go wyłączyć; zwykłe
operacje API pozostają zablokowane. Odebranie flagi administratora aplikacji blokuje
kolejne żądanie, nawet gdy token nadal wymienia wcześniej przyznany zakres.

Wprowadzenie prywatnego klucza APNs i przesłanie binarnego logo lub favicony
odbywa się przez bezpieczny formularz konsoli. Wartości sekretów i bajty obrazów
nie trafiają do kontekstu modelu. Ustawienia zarządzane przez środowisko pozostają
tylko do odczytu. Pamięć podręczna frontendu może opóźnić widoczność zmiany
identyfikacji wizualnej wykonanej przez MCP o maksymalnie pięć minut.


## Współdzielone klienty OAuth MCP { #shared-mcp-oauth-clients }

Dla serwera MCP OAuth bez dynamicznej rejestracji klientów administrator może dodać widoczny dla organizacji **klient OAuth MCP** w Vault (`mcp_oauth_client`, przeznaczenie `custom`). Zapisz dokładny URL serwera MCP, identyfikator klienta i opcjonalny sekret. Dla jednego serwera dozwolony jest tylko jeden klient widoczny dla organizacji. Tożsamość URL zachowuje ścieżkę endpointu i normalizuje host, domyślny port oraz końcowy ukośnik; dane logowania, parametry zapytania i fragmenty nie są przyjmowane.

Gdy członek wybiera OAuth bez wpisania identyfikatora klienta, połączenie używa tego klienta tylko wtedy, gdy serwer nie oferuje endpointu rejestracji. Jawnie wpisany klient ma pierwszeństwo; dynamiczna rejestracja działa bez zmian. Sprawdzenie dostępności zwraca tylko wartość logiczną, nigdy dane klienta. Brak konfiguracji skutkuje wskazówką, aby administrator dodał klienta w Vault.

Każda osobista autoryzacja pozostaje zaszyfrowana dla użytkownika i związana z organizacją wydającą, aktualnym członkostwem oraz konkretną generacją sekretu. Rotacja, usunięcie lub zmiana widoczności klienta na prywatną wymaga ponownego połączenia, nawet jeśli token dostępu nie wygasł. Autoryzacji wydanej przez klienta jednej organizacji nie można używać w innej.
