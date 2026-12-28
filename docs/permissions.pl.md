---
source_sha: "1aabbf1da9f3"
---

# Uprawnienia { #permissions }

Jedna zasada, której trzyma się cały kod:

!!! quote "Uprawnienia są zdefiniowane w kodzie. Role są z nich składane."

    Miejsca wywołań sprawdzają **uprawnienia**, nigdy nazwy ról — dodanie roli
    albo przemodelowanie jej nigdy nie oznacza więc edycji endpointu.

Katalogiem jest [`app/core/permissions.py`](reference/permissions.md). To jedyne
źródło prawdy, a ta strona je wyjaśnia.

!!! warning "Warstwy są trzy i są od siebie niezależne"

    Nie tworzą hierarchii i żadna nie implikuje innej. Większość nieporozumień
    wokół dostępu na tej platformie bierze się z założenia przeciwnego.

    Była kiedyś czwarta — kolumna `users.role` o wartościach `admin` | `user`,
    odziedziczona z szablonu projektu, a za nią `User.has_role()`, `RoleChecker`
    i alias `CurrentAdmin`. Została usunięta, zanim łańcuch migracji zgnieciono do
    jednej. Była trzecią odpowiedzią na pytanie, na które dwie poniższe już
    odpowiadały, i nie zgadzała się z żadną z nich: konto o nazwie
    `admin@example.com` siedziało na `role = 'user'`, co czyta się jak zepsuta
    instalacja i wysyłało ludzi do naprawiania niewłaściwej warstwy.

    Nie była całkiem bezczynna, dlatego jej usunięcie było zmianą zachowania:
    `GET /conversations/{id}` i bliźniacze `/messages` porzucały filtr
    właścicielski dla każdego, czyje `role` mówiło `admin`. Nigdzie nie ma dziś
    międzyużytkownikowego *odczytu* rozmów: przeglądarka obejmująca całe wdrożenie
    została usunięta na rzecz Activity, a `/admin/conversations?user_id=` listuje
    wątki jednego konta, nie otwierając żadnego z nich.

```mermaid
flowchart TD
    subgraph L1["Layer 1 · the deployment"]
        A["<code>users.is_app_admin</code><br/>a boolean outside every organization"]
    end
    subgraph L2["Layer 2 · the organization"]
        B["a row in <code>organization_members</code><br/>carrying a name from <code>OrgRoleName</code>"]
    end
    subgraph L3["Layer 3 · one row"]
        C["<code>resource_grants</code><br/>and a resource's own visibility"]
    end
    A -.->|"bypasses, and the audit log is what holds it"| B
    B -->|"role scope"| E{{"effective access<br/><code>max(role scope, grant)</code>"}}
    C -->|"grant on that row"| E
```

## Warstwa 1: `users.is_app_admin` — superadmin wdrożenia { #layer-1-usersis_app_admin-the-deployment-superadmin }

Boolean na użytkowniku, całkowicie poza organizacjami. Dwa skutki:

1. **Bramka przed routami wdrożenia.** `CurrentAppAdmin` chroni `/admin/users`,
   `/admin/stats`, `/admin/conversations` (listowanie, nigdy transkrypt),
   `/admin/ratings`, `/admin/announcements`, `/admin/notifications/deliveries`
   oraz zbiorcze endpointy pod `/rag`.
   Announcements stoją tutaj, a nie za `Perm`, bo każdy wpis w katalogu
   uprawnień rozwiązuje się względem jednej organizacji, a żaden z nich nie
   umie wyrazić „każdej organizacji” ([Governance](governance.md#alerts)).
2. **Dostęp administratora na żywo.** `PrincipalService` sprawdza kontekst
   wykonania i dane uwierzytelniające. Administrator korzystający z sesji lub
   połączenia WebSocket może działać w całym wdrożeniu tam, gdzie zezwala na to
   endpoint. Klucz API dodatkowo wymaga `deployment:admin` i zachowuje nadane
   zakresy. Nadal obowiązują warunki dostępu do organizacji oraz własności.

Zadania z kolejki, workflow, cykliczne uruchomienia i wiadomości z połączonych
kanałów korzystają z bieżącej roli członka. Nie dziedziczą uprawnień
administracyjnych z poprzedniej sesji. Flaga konta pozostaje dostępna do audytu.
Decyzję podejmuje `app.services.authz.policies.app_admin_bypass`.

```bash
# Grant, or revoke with --revoke.
agenticos cmd create-app-admin someone@example.com
```

`agenticos cmd bootstrap` przyznaje go dodatkowo ownerowi, którego zakłada, i
robi to idempotentnie.

!!! note "Świeży klon, stara baza danych"

    Jeśli `/admin` jest odrzucane dla konta założonego przez bootstrap, baza
    niemal na pewno została zbootstrapowana, zanim to nadanie zaczęło istnieć.
    Kolumna ma wartość domyślną `false` i nic jej nie uzupełnia. Uruchom
    `create-app-admin` z góry.

## Warstwa 2: rola w organizacji { #layer-2-the-organization-role }

Wiersz w `organization_members` — jeden na organizację i użytkownika — niosący
wartość z `OrgRoleName`. To tutaj zapada zdecydowana większość decyzji.

Dwa rodzaje uprawnień, i zachowują się różnie.

**Globalne** uprawnienia są binarne i obejmują całą organizację: `members:view`, `members:manage`,
`roles:manage`, `org:settings`, `org:delete`, `budgets:manage`,
`approvals:decide`, `promotions:override`, `connections:view`, `connections:manage`, `models:manage`,
`channels:manage`, `runs:view`, `audit:read`, `ml:invoke`, `api_keys:create`, `api_keys:view`, `api_keys:revoke`, `personal:consent`, `mcp:personal:use`, `rooms:create`.

**Tworzenie** to osobne uprawnienie globalne dla każdego typu zasobu:
`agents:create`, `collections:create`, `skills:create`, `context:create`, `tables:create`,
`workflows:create`, `secrets:create`, `artifacts:create`, `datasets:create`,
`event_sources:create` i `projects:create`. Nie ma zakresu, bo nie istnieje jeszcze wiersz,
do którego zakres mógłby sięgać. Jest oddzielone od `edit`, ponieważ grant
poszerza `edit` na jednym wierszu, a udostępnienie nigdy nie może dawać prawa do
dodawania nowych. Każda wbudowana rola ma `<resource>:create` dokładnie tam, gdzie
ma `<resource>:edit` w jakimkolwiek zakresie, więc Operator ma tylko
`projects:create`. Wyjątkiem są połączenia MCP: dodanie ich obejmuje `mcp:manage`.

Przygotowanie zainstalowanego agenta startowego AgenticOS wymaga uprawnień do jego edycji i publikacji. Jeśli organizacja nie ma jeszcze tego agenta, instalacja wymaga dodatkowo `agents:create`.

Podczas tworzenia zasobu możesz wybrać, kto będzie miał do niego dostęp, w tym wskazać konkretne osoby i grupy. Późniejsza zmiana odbiorców wymaga uprawnienia do edycji tego zasobu.

Aby zapisać nowe dane uwierzytelniające integracji, potrzebujesz uprawnienia `secrets:create`. Formularz możesz otworzyć bez uprawnienia `secrets:view`, które pozwala wyświetlić listę zapisanych danych. Aby podłączyć aplikację działającą w imieniu użytkownika, musisz też mieć prawo do edycji wybranych danych uwierzytelniających.

Zapisanie wizualizacji z czatu jako nowej aplikacji wymaga `artifacts:create`. Aktualizacja zapisanej aplikacji wymaga `artifacts:edit` dla tej aplikacji. Gdy agent
z włączonymi aplikacjami publikuje nową stronę w imieniu członka organizacji,
usługa sprawdza jego aktualne członkostwo. Rola własna wymaga wtedy
`artifacts:create`. Role wbudowane, w tym Operator, zachowują możliwość publikacji
przez agenta, którego mogą uruchomić. Istniejącą stronę nadal może zmienić jej
właściciel lub osoba z prawem do edycji.

Po cofnięciu sugestii redaktor agenta, który może przeglądać uruchomienia i odczytać niezmienioną umiejętność, może ją ponownie przypiąć bez tworzenia kopii. Utworzenie zestawu testów umiejętności wymaga `datasets:create` i `datasets:edit`. Usługa ustawia ocenianie nawet dla pustego zestawu.

Pamięć organizacji wymaga `context:view` z zakresem co najmniej `SHARED`. Treści udostępnione grupie wymagają też aktualnego członkostwa w tej grupie. Te same zasady obowiązują, gdy agent sięga do pamięci i gdy użytkownik dostaje powiadomienia w skrzynce odbiorczej. Pamięć osobista pozostaje dostępna oddzielnie.

Klucze API i granty OAuth wydane przed tym podziałem dostały uprawnienie create dla
każdego `edit`, który miały (`0494_create_permissions.py`).

Jawny scope `mcp:personal:use` pozwala zewnętrznym runom API lub OAuth korzystać z osobistych połączeń MCP wystawcy credentiala. Wybierz go w **Własny** (Custom) i potwierdź delegację; żaden preset, także **Pełny dostęp** (Full access), go nie zawiera, a istniejące credentiale zachowują dostęp wyłącznie do zasobów organizacji. Nie daje dostępu do osobistej pamięci, wyszukiwania rozmów ani zgody na routines. Wznowienie po zatwierdzeniu zachowuje pierwotnego właściciela i credential; przed wywołaniem osobistego narzędzia ponownie sprawdzane są połączenia, aktualne scope’y klucza oraz dostęp do agenta głównego i automatycznie dobranych subagentów.

Zatwierdzanie osobistych routines i watchy wymaga jawnego scope’u `personal:consent`, wybranego w **Własny** przy wystawianiu klucza lub autoryzacji klienta MCP. Nie zawiera go żaden preset, także **Pełny dostęp**. Potwierdzenie pozwala credentialowi zatwierdzać trwałe routines i watche korzystające z twoich osobistych połączeń i danych; zwykłe scope’y `agents:run` i `runs:view` tego nie umożliwiają. Istniejące klucze i autoryzacje MCP nie zyskują osobistej zgody automatycznie.

`approvals:decide` odpowiada na kolejkę akceptacji organizacji. Wyjątkiem jest
wywołanie platformy, które pyta za każdym razem - Architekt akceptujący ulepszenie
albo publikujący agenta: działa z uprawnieniami platformy osoby, w której imieniu
działa run, więc zatwierdzić je może tylko ta osoba, zalogowana jako ona sama, i nie
potrzebuje do tego żadnego uprawnienia. Każdy inny z `approvals:decide` może je
odrzucić, a klucz API ani sesja w trybie impersonacji nie mogą go zatwierdzić.
Kolejka pokazuje przy takim wywołaniu, kto może je zatwierdzić.

Bez `approvals:decide` kolejka pokazuje tylko własne takie wywołania tej osoby, które
widzi ona też w swoim Inboxie, więc wywołanie z rutyny dociera do niej, choć nie
powstało w żadnej rozmowie.

`promotions:override` promuje wersję na
[środowisko strzeżone przez suity evali](environments.md#guarding-a-promotion-with-evals),
choć te na niej nie przeszły, i zmienia, które suity go strzegą. Mają je owner i
admin; sama promocja nadal wymaga `agents:publish` na agencie.

`rooms:create` pozwala otworzyć [pokój](console.md#rooms), rozmowę, którą ludzie
dzielą przez członkostwo. Mają je wszystkie wbudowane role poza `viewer`. Można je też nadać roli własnej. To, kto czyta
pokój, zależy od członkostwa, nie od roli: owner lub admin spoza prywatnego pokoju
go nie widzi, a otwarty pokój można znaleźć i do niego dołączyć, ale nie czytać go
z zewnątrz.

`api_keys:create` pozwala członkowi wydawać [klucze
API](api.md#organization-api-keys) dla siebie, a każdy widzi i unieważnia własne.
`api_keys:view` pokazuje klucze wszystkich, a `api_keys:revoke` unieważnia klucze
wszystkich - dwa uprawnienia, żeby rola mogła przejrzeć każdy klucz bez możliwości
odcięcia komuś integracji. Klucz trzyma podzbiór tych uprawnień, nigdy więcej, niż
jego wydający ma teraz.

!!! example "Dlaczego `ml:invoke` to nie `agents:run`"

    [Usługi ML](ml-services.md) wywołuje inny komponent z kluczem, bez rozmowy i
    bez agenta. Wciągnięcie ich do `agents:run` dałoby każdej takiej integracji
    również możliwość wydawania budżetu modelowego organizacji - wyłącznie
    dlatego, że jedno i drugie to "poproszenie platformy o pracę".

    Trzyma je każda rola poza `viewer`, bo odczytanie struktury dokumentu nie
    jest czynnością uprzywilejowaną; wydawanie pieniędzy na model jest.

!!! example "Dlaczego `connections:view` i `connections:manage` to dwa uprawnienia"

    Obserwowanie hosta sandboksa — listy jego sesji, jego logu aktywności,
    pułapów pamięci i CPU, które wymusza jego usługa — jest tym, co odpowiada na
    „dlaczego ten agent właśnie dostał 429”, czyli na pytanie, dla którego
    operatora budzi się w nocy.

    Zarejestrowanie hosta, wskazanie mu adresu i podpięcie sekretu z vaulta,
    który potrafi tam startować kontenery, to inna władza.

    Zwinięte w jedno, operator dostałby odczyt tylko wtedy, gdyby przyznano mu
    również tworzenie, edycję i usuwanie. Nic tutaj nie implikuje jednego
    uprawnienia z drugiego, więc rola, która zarządza connections, trzyma oba.

    Profile modeli do tego nie należą. Tworzenie, zmiana i usuwanie profilu to
    `models:manage`, które mają Owner, Admin i Builder. Edycja przenosi każdego
    agenta na danym profilu, także agentów, których edytujący nie może edytować, a
    profil bez klucza można skierować na dowolny host. Ustawienie klucza profilu
    albo przeniesienie endpointu profilu, który ma klucz, wymaga też
    `secrets:view` na tym kluczu ([Modele](models.md#changing-a-profiles-key-or-endpoint)).

    `connections:manage` wypisuje też integracje synchronizacji organizacji:
    źródła wszystkich baz, z ich konfiguracją, sekretem w vault, którego każde
    używa, i ostatnim błędem, oraz źródła nieprzypisane. Tę listę zwracają
    `/org/integrations` i `GET /rag/sync/sources`, a propozycja ponownego użycia
    jednej z nich w kreatorze bazy wiedzy
    (`GET /kb/{kb_id}/sync-sources/org-integrations`) zwraca ją bez bazy, na
    której jest otwarta. Czytanie jednej bazy ani grant na nią nie otwiera tej
    listy. Bez tego uprawnienia `GET /rag/sync/sources`
    wypisuje tylko źródła, które zasilają bazę czytaną przez wywołującego, a
    kreator pomija propozycję.

Uprawnienia **zasobowe** niosą `Scope`, ponieważ odpowiadają na drugie pytanie,
na które rola nie potrafi: nie „czy ta rola może ruszać agentów?”, lecz _których_
agentów.

Jednym z nich jest `mcp:manage`: serwer MCP organizacji można zawęzić do grup lub
osób, tak jak skill ([Działy](departments.md#a-departments-mcp-servers)). Rola z
nim na poziomie `SHARED` widzi serwery organizacji, własne i te jej udostępnione;
`ALL` widzi każdy.

Przy zakresie `OWN` członek organizacji zarządza połączeniami, które utworzył
lub do których otrzymał dostęp przez jawny grant. Ten zakres obowiązuje na
liście połączeń, w ustawieniach i przy eksporcie. Workflow lub wyzwalacz może
nadal użyć serwera dostępnego dla całej organizacji. Samo użycie serwera nie
daje prawa do zmiany jego konfiguracji.

Vault pokazuje konta organizacji osobom z uprawnieniem `connections:view`. Ponowne połączenie lub odłączenie konta wymaga `mcp:manage` dla tego konta. Ta sama kontrola obowiązuje, gdy nowa zgoda miałaby zastąpić połączenie dla tego samego adresu.

Przy ponownej autoryzacji serwera organizacji usługa sprawdza dostęp do połączenia odnalezionego po nazwie lub wpisie w katalogu. W nowych procesach OAuth organizacji po powrocie od dostawcy usługa ponownie sprawdza bieżące uprawnienia osoby, która rozpoczęła autoryzację.

Utworzenie, edycja lub wycofanie szablonu serwera osobistego zmienia galerię całej organizacji. Te operacje wymagają uprawnienia `mcp:manage` z zakresem co najmniej `SHARED`. Grant na pojedyncze połączenie nie obejmuje jego szablonu.

Ten sam zakres jest potrzebny, by podłączyć lub zmienić konto portalu organizacji, ustawić częstotliwość odczytu poczty, wskazać udostępnioną skrzynkę Outlooka lub witrynę SharePoint albo zmienić wiadomość w przepływie pracy. Rutyny i przepływy sprawdzają dostęp ponownie przed uruchomieniem. Odczyt własnej skrzynki lub dysku OneDrive podłączonego konta nadal działa bez tego uprawnienia.

### Scope { #scope }

Uporządkowany jako `NONE < OWN < SHARED < TEAM < ALL`.

| Scope | Sięga |
| --- | --- |
| `NONE` | niczego |
| `OWN` | wierszy, które należą do tej osoby |
| `SHARED` | jej własnych, plus wszystkiego widocznego dla organizacji |
| `TEAM` | jej własnych, plus widocznego dla zespołu i dla organizacji |
| `ALL` | każdego wiersza w organizacji |

!!! info "Dlaczego operatory porównania są przeciążone"

    `Scope` dziedziczy po `str`, więc bez nich Python porównywałby wartości
    alfabetycznie — `all < none < own`, czyli odwrotnie, niż one znaczą.
    Porównania mieszane podnoszą `TypeError`, zamiast po cichu zwracać błędną
    odpowiedź, ponieważ błędna odpowiedź w sprawdzeniu autoryzacji jest gorsza
    niż głośna.

`TEAM` nie jest dziś używany przez żadną wbudowaną rolę; istnieje dla ról
własnych.

### Wbudowane role { #the-built-in-roles }

| Rola | Zamysł | Agents | Secrets | Globalne |
| --- | --- | --- | --- | --- |
| `owner` | jest właścicielem organizacji | wszystko `ALL` | `ALL` | wszystko, łącznie z `org:delete` |
| `admin` | prowadzi ją na co dzień | wszystko `ALL` | `ALL` | wszystko **poza** `org:delete` |
| `builder` | buduje i uczy się od całej organizacji | `view`/`run` `ALL`, `edit`/`publish` `SHARED` | `view` `SHARED`, `edit` `OWN` | `mcp:manage` `SHARED`, `connections:view`+`connections:manage`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `operator` | utrzymuje działający system w zdrowiu | `view`/`run` `ALL`, bez edycji | `view` `SHARED` | `approvals:decide`, `connections:view`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `member` | codzienny użytkownik | `view`/`run` `SHARED`, `edit` `OWN` | `view` `SHARED`, `edit` `OWN` | `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `viewer` | czyta | `view` `SHARED` | żadne | `members:view` |

Rozróżnienie między `builder` a `admin` jest tym ciekawym: builder widzi całą
organizację, żeby się od niej uczyć, ale edytuje tylko to, co jego albo co z nim
udostępniono — więc jeden builder nie przepisze agenta drugiego.

Sześć ról wbudowanych nie jest edytowalnych przez użytkownika i nic ich nie
zasiewa. Rola wbudowana to string w wierszu członkostwa, a tym, co ona znaczy,
jest `ROLE_PERMS` w kodzie — zmiana roli jest więc zmianą tam, a nie migracją, i o
to właśnie chodzi w składaniu ról z uprawnień. Organizacja dodaje własne jako
[role własne](#custom-roles).

Tym, co trzyma zmyśloną nazwę roli na zewnątrz, jest walidator na schematach
member i invitation, a gdyby jakaś kiedykolwiek się przedostała, nieznana rola
rozwiązuje się do braku uprawnień, a nie do uprawnień kogoś innego.

### Kto może przyznać którą rolę { #who-may-hand-out-which-role }

Posiadanie `roles:manage` mówi, że członek może zmieniać role; nie mówi, _które_.
`assignable_roles` odpowiada na to z katalogu: rola może przyznać taką, której
władzę ściśle przewyższa — każde uprawnienie trzymane przez oferowaną rolę,
trzymane co najmniej tak samo szeroko przez przyznającego, plus coś, co
przyznający trzyma, a ona nie. Dwie konsekwencje, i obie są celem:

- **Nikt nie przyznaje `owner`**, bo żadna rola go nie przewyższa. Własność
  wędruje przez `POST /orgs/{id}/transfer-ownership`, które tym samym ruchem
  degraduje ustępującego ownera; zmiana roli, która tylko awansuje, zostawiłaby
  dwóch ownerów i wpis audytowy czytający `member.role_changed` (#672).
  Przekazanie wymaga [niedawnego logowania](api.md#confirming-its-you), tak jak
  usunięcie organizacji i zapraszanie ludzi, i trafia do audytu jako
  `organization.ownership_transferred`.
- **Nikt nie przyznaje własnego poziomu.** Admin może zrobić kogoś Builderem albo
  Viewerem, nigdy drugim Adminem — awansowanie równego sobie na własny poziom
  jest decyzją właścicielską.

Wyprowadzone z katalogu, a nie z nazwy roli, więc rola własna jest ograniczona
tym, co faktycznie trzyma. Pułap, który został tym zastąpiony,
porównywał z literałem `"admin"` i takiej roli w ogóle nie widział — na ścieżkach
zaproszeń tak samo jak na `change_role`, co zamknęło #696.

!!! warning "Organizacją strony jest ta z jej adresu URL"

    `X-Organization-Id` podróżuje z każdym żądaniem, z *aktywnego* wyboru, więc
    strona działająca na organizacji ze swojej ścieżki, a czytająca uprawnienia
    dla aktywnej, rozstrzyga o członkach Acme według roli wywołującego w Globex.

Lista organizacji otwiera `/orgs/{id}/members` bez przełączania, więc ta strona
trzymała kiedyś dwa pojęcia „którego tenanta”.

Dziś są jednym. `ActiveOrgGuard` dashboardu przyjmuje organizację, którą nazywa
ścieżka, zanim strona o cokolwiek zapyta, więc to, co wywołujący może tam zrobić,
jest tym, co może zrobić _tam_ (#1032).

**Zaproszenie jest linkiem, a wysyłający zawsze dostaje jego kopię.**

Dialog zaproszenia pokazuje link raz, po wysłaniu, z przyciskiem kopiowania — i
mówi, czy e-mail, który go niesie, faktycznie wyszedł. To dwa fakty, a nie jeden:
wdrożenie bez skonfigurowanego `SMTP_*` nie wysyła do nikogo, czyli każde
wdrożenie w swoim pierwszym dniu, a dialog i tak mówił „invitation sent”.

Link jest pokazywany raz, ponieważ jest poświadczeniem na okaziciela: nic go nie
cachuje, żadne listowanie go nie niesie i żadne późniejsze żądanie go nie zwraca.
Zamknięcie dialogu jest więc momentem, w którym znika — zaproszenie pozostaje
oczekujące i można je unieważnić, ale świeży link oznacza świeże zaproszenie.

**Konsola wylicza tę samą relację, zamiast dostawać ją podaną.**

Każdy wybór roli — dwa dialogi zaproszeń i szczegóły członka — oferuje to, co
odpowiada `assignableRoles` w `frontend/src/lib/assignable-roles.ts`, na katalogu
ról, który `GET /roles/catalog` i tak zwraca wraz z uprawnieniami każdej roli.

To arytmetyka po stronie klienta z tego samego powodu, co po stronie serwera:
wybór trzymający _listę_ oferował każdą rolę poza `owner`, kimkolwiek był
pytający, więc Adminowi oferowano Admina i odrzucano go po wpisaniu adresu e-mail
(#1028).

Szczegóły członka pozwalają zmienić jego rolę, gdy serwer zezwala na tę operację, a w katalogu jest rola, którą można nadać. Zmiana roli nadanej przez katalog lub Discord wymaga potwierdzenia przejścia na ręczne zarządzanie członkostwem.

Na stronie **Członkowie** otwórz szczegóły innego członka i wybierz
**Działania na koncie** → **Przekaż własność**. Przed potwierdzeniem sprawdź imię
i nazwisko oraz adres e-mail. Otrzymasz rolę Admin. Tylko nowy Owner może oddać ci własność.

Tylko Owner działający osobiście może przekazać organizację, która nie jest osobista.
`POST /orgs/{id}/transfer-ownership` wymaga niedawnego logowania. Jeśli konto odbiorcy
jest wyłączone lub osiągnęło limit organizacji w tym wdrożeniu, zobaczysz powód,
a obie role pozostają bez zmian.

### Role własne { #custom-roles }

Organizacja może zdefiniować własne role na stronie **Role**: nazwę, opis i
dowolne z powyższych uprawnień w dowolnym zakresie. Członkostwo z taką rolą niesie
rolę `custom` i identyfikator roli, a to, co rola znaczy, jest czytane razem z
członkostwem przy każdym żądaniu.

Edytor wysyła tylko zmienione pola i wersję otwartą do edycji. Jeśli w międzyczasie inny administrator zmienił rolę, serwer zwraca HTTP 409 i formularz zachowuje szkic. Przed ponowną edycją sprawdź bieżące uprawnienia roli. Klient API może przekazać `version` z katalogu w polu `expected_version` żądania PATCH. Otwarte konsole odświeżają uprawnienia i liczbę osób po zmianie roli lub członkostwa.

W tabeli i edytorze możesz szukać po nazwie lub identyfikatorze uprawnienia.
W edytorze zaznacz **Tylko nadane**, żeby sprawdzić, jakie uprawnienia ma rola
i w jakim zakresie.

- **Definiują je i nadają tylko Owner i Admin.** Tworzenie, zmiana, usuwanie i
  nadawanie roli własnej wymaga `roles:manage`, a rola własna nigdy nie może mieć
  `roles:manage`, `members:manage` ani `org:delete`, więc zarządzanie rolami i
  ludźmi zostaje przy Ownerze i Adminie.
- **Nigdy więcej niż osoba, która ją definiuje.** Rola przed zmianą i po niej
  musi być taka, którą edytujący [ściśle przewyższa](#who-may-hand-out-which-role).
  Admin definiuje role poniżej Admina; nikt nie definiuje własnego poziomu.
- **Osobiście.** Role definiuje i role własne nadaje zalogowana osoba we własnym
  imieniu - nie przez klucz API, klienta MCP ani pod impersonacją.
- **Zmiana obejmuje wszystkich, którzy ją mają.** Edycja roli zmienia dostęp
  każdego posiadacza od jego następnego żądania, a także jego kluczy API, w
  granicach uprawnień, które dany klucz wymienia. Przed zapisem konsola pokazuje,
  ile osób ma rolę i co zyskają albo stracą. Każda zmiana trafia do audytu z
  uprawnieniami roli przed i po.
- **Usuwana tylko, gdy nieużywana.** Roli, którą ktoś ma, którą oferuje oczekujące
  zaproszenie, którą wydaje mapowanie katalogu albo Discorda lub którą dostają
  nowe konta, nie da się usunąć; baza też tego odmawia.

Uprawnienie do zarządzania rolami jest odczytywane z członkostwa osoby, która o to
prosi. Obejście administratora aplikacji, działające w całym wdrożeniu, nie sięga
zarządzania rolami w organizacji, w której jego rola na to nie pozwala.

Klienci nie mogą wymyślać uprawnień; rola własna jedynie rekombinuje katalog.

## Warstwa 3: widoczność i granty { #layer-3-visibility-and-grants }

Każdy zasób, który da się udostępnić, niesie `owner_user_id` i `visibility`
(`private` | `team` | `org`). Na to nakłada się `resource_grants`, które trzyma
jeden wiersz na udostępnienie: jeden zasób, jedna osoba albo jedna
[grupa](directory.md#groups), jeden poziom.

**Nowy agent jest `org`, chyba że autor powie inaczej** — i dialog, który go
tworzy, o to pyta. Agent to rzecz, którą firma buduje, więc firma ma go znaleźć;
`private` jest wyjątkiem, dla tego jednego, który dopiero się kształtuje.
Kiedyś było odwrotnie, co znaczyło, że każdy agent powstawał niewidoczny i był
potem udostępniany ręcznie — a druga osoba, która go szukała, dostawała
odpowiedź, że taki nie istnieje. Szkic i tak nie może zostać uruchomiony i nie
sięga po niego żadna ekspozycja, więc to rozstrzyga, kto go widzi, a nie co
robi.

Poniższe uporządkowane poziomy dotyczą zasobów innych niż agenci; zobacz [Profile agentów i konfiguracja](#agent-profiles-and-configuration).

| Poziom | Pozwala |
| --- | --- |
| `read` | zobaczyć konfigurację |
| `use` | dodatkowo uruchomić go albo podpiąć |
| `edit` | dodatkowo go zmienić |
| `edit_data` | dodatkowo zmienić dane, które pokazuje strona — [tylko strony](#a-page-that-reads-data) |

W konsoli to jeden dialog, tak jak udostępnia się dokument: przycisk **Udostępnij** (Share)
przy agencie, skillu, bazie wiedzy lub pliku kontekstu - w dowolnej chwili po
utworzeniu, nie tylko przy tworzeniu - dodaje osobę lub grupę na danym poziomie, pokazuje, kto ma dostęp, z
właścicielem na początku, i ustawia **Dostęp ogólny** - _Tylko osoby z dostępem_
to `private`, _Wszyscy w organizacji_ to `org`.

Grant dla grupy sięga do każdego, kto jest w grupie w chwili sprawdzania dostępu,
więc dołączenie do grupy oznacza zyskanie dostępu, a odejście z niej — jego
utratę. Dla zasobów innych niż agenci osoba trzymająca kilka grantów na jednym wierszu — własny i grantów
swoich grup — dostaje najwyższy z nich. Baza danych trzyma grant dla dokładnie
jednego podmiotu, osoby albo grupy, a grupa z innej organizacji nie sięga tutaj
do nikogo, nawet gdyby jakiś wiersz ją wskazywał.

Tabela jest celowo generyczna — `resource_type` + `resource_id`, bez klucza obcego
do celu — ponieważ agenci, kolekcje, skille, pliki kontekstu,
[tabele](virtual-tables.md), workflow i przechowywane klucze dzielą te same reguły. Kosztem jest to, że baza danych nie potrafi
kaskadowo usunąć grantu, kiedy jego cel znika, więc serwisy usuwają granty razem
z zasobem.

### Zmiana właściciela { #changing-the-owner }

Agenta, workflow, bazę wiedzy organizacji, skill albo dataset można przekazać
innemu członkowi przyciskiem **Przekaż** w wierszu właściciela w oknie
udostępniania. Rutynę i suitę ewaluacji przekazuje się z ich własnego wiersza.
Zmiana działa od razu; nikt nie musi jej przyjmować.

| | |
| --- | --- |
| Kto może | właściciel albo osoba z uprawnieniem do edycji danego rodzaju w zakresie `ALL` (Owner lub Admin). Nigdy przez grant i nigdy podczas impersonacji |
| Kto może przyjąć | aktywny członek tej samej organizacji, którego rola może edytować ten rodzaj. Rutyna wymaga też odbiorcy, który może uruchomić jej agenta; suita ewaluacji — takiego, który może edytować i uruchomić agenta, uruchomić jej dataset i widzieć uruchomienia |
| Co zachowuje poprzedni właściciel | grant `edit`, chyba że osoba zmieniająca właściciela go wyłączyła. Rutyny i suity ewaluacji nie mają grantów: poprzedni właściciel zachowuje tylko taki dostęp do agenta, jaki już miał |
| Co nigdy się nie przenosi | dane uwierzytelniające. Połączenia, których element używa, zostają u tego, kto je zapisał |

Rutyna, która działała jako jej twórca (**Uruchamiaj jako ja**), przestaje tak
działać, traci dostęp do komputera i czatu twórcy i zostaje wstrzymana, dopóki nowy
właściciel nie przejrzy, do czego ma dostęp. Tak samo każda inna rutyna: jej przegląd był zgodą poprzedniego twórcy, a nowy właściciel daje własną. Suita ewaluacji zachowuje harmonogram i
działa jako nowy właściciel.

Obaj właściciele dostają powiadomienie, poza osobą, która dokonała zmiany. Dziennik
audytu zapisuje `resource.owner_changed`. API to `PUT /{kind}/{id}/owner` dla pięciu
udostępnianych rodzajów oraz `PUT /agents/{agent_id}/triggers/{id}/owner` i
`PUT /agents/{agent_id}/eval-suites/{id}/owner` w konsoli. Osobiste bazy wiedzy,
klucze, serwery MCP i klucze API nigdy nie zmieniają właściciela, a strona ma
własną [zmianę właściciela](#a-page-that-reads-data).

## Jak warstwy się składają { #how-the-layers-combine }

Jeden wzór, w `app/services/access.py`:

```
effective access to one row = max(role scope, grant on that row)
```

„Grant on that row” to najlepszy z własnego grantu danej osoby i grantów dla
grup, w których ona jest.

!!! danger "Grant poszerza to, na co pozwala rola; nigdy tego nie zawęża"

    Udostępnienie jednego agenta Viewerowi działa bez awansowania go, a widok
    Buildera na całą organizację nie zostaje mu odebrany przez brak grantu.

`resolve_access`, po kolei:

```mermaid
flowchart TD
    S{"a subject in the context?"} -->|no| R1([refused])
    S -->|yes| T{"same organization<br/>as the row?"}
    T -->|no| R2([refused])
    T -->|yes| Sc{"does the role's scope<br/>reach this row?"}
    Sc -->|yes| Y([allowed — no query])
    Sc -->|no| G{"a grant on the row,<br/>at or above the level<br/>the permission needs?"}
    G -->|yes| Y2([allowed])
    G -->|no| R3([refused])
```

Przynależność do tenanta sprawdzana jest przed czymkolwiek innym, a kontekst bez
podmiotu zostaje odrzucony, cokolwiek mówi jego rola.

### Praca, która biegnie po żądaniu { #work-that-runs-after-the-request }

Sprawdzenie luk w wiedzy jest przyjmowane jako sesja zalogowanego użytkownika,
a potem wykonywane jako zadanie dla tego samego członka. `AuthorizationService`
rozstrzyga oba pytania na faktach zbudowanych przez `PrincipalService`
(`request_facts` / `direct_job_facts`). Flaga app-admin konta jest zapisywana
w obu przypadkach; tylko żywe poświadczenie żądania może zamienić ją w bypass.
Żądanie więc sprawdza uprawnienia zadania przed kolejką, a każda partia
workera pyta ponownie przy bieżącym członkostwie.

### Powierzchnia, przed którą nikt nie stoi { #a-surface-with-nobody-in-front-of-it }

`PrincipalService.for_public_surface` (`app/services/authz/`) odpowiada na inne pytanie: **jaką rolę
przyjmuje tura, kiedy osoby nie da się nazwać?** Widget na czyjejś stronie,
hostowana strona za linkiem, agent podpięty do kanału na Slacku — odwiedzający
jest anonimowy albo jest kontem czatowym bez użytkownika platformy za sobą, a run
i tak potrzebuje podmiotu, bo to rola rozstrzyga, do czego agent może sięgnąć.

Odpowiedzią jest **ten, kto opublikował powierzchnię**, a wartym poznania
fragmentem jest zachowanie awaryjne: `viewer`, gdy ta osoba nie jest już
członkiem, `viewer`, gdy jej konto zostało dezaktywowane, i `viewer`, gdy żaden
publikujący w ogóle nie został zapisany. Odejście nie może po cichu _poszerzyć_
tego, do czego sięga publiczna powierzchnia, a widget na stronie klienta przeżywa
osobę, która go tam wkleiła.

Dezaktywacja się liczy, bo wiersz członkostwa ją przeżywa. Bycie dezaktywowanym
jest odrzucane na każdej ścieżce, którą człowiek się loguje, więc rola czytana z
samego członkostwa zostawiała widget, hostowaną stronę i podpięcie kanału
dezaktywowanego Ownera odpowiadające z pełną władzą — konto, które nie może się
zalogować, a wciąż wydaje budżet organizacji. To jeden złączony odczyt
(`member_repo.get_active`), a nie dwa, ponieważ odpowiada się na to w każdej
turze, którą bierze publiczna powierzchnia.

Bot WhatsApp z włączoną [linią publiczną](channels.md#whatsapp-public-line) jest
wyjątkiem od zasady „run potrzebuje roli członka”. Obcy działa tam **jako agent**:
run nie ma żadnej roli, a to, do czego sięga, to uprawnienia niesione przez
opublikowaną specyfikację agenta, nic z tego, co ma członek. Zastępstwo
publikującego jest nadal zapisane w runie, a run jest oznaczony jako działający
jako agent, więc później da się go odróżnić.

To, kto **zapytał**, niesione jest osobno — `channel_identity_id`, konto czatowe,
które się odezwało. Zlanie obu w jedno sprawiłoby, że run z kanału rościłby sobie
władzę nadawcy, a właśnie tego niepowiązany nadawca nie ma.

Jedna funkcja, a nie jedna na powierzchnię, od czasu #640: była napisana dwa razy,
pod `agent_embeds.owner_user_id` i pod `agent_exposures.created_by_user_id`, a
dwie kopie decyzji autoryzacyjnej to decyzja, którą naprawia się raz.

### Listowania { #listings }

`visible_resource_ids` odpowiada na to samo pytanie dla listy i ma jedną wartą
poznania pułapkę: zwraca `None`, kiedy rola już sięga wszystkiego („nie trzeba
filtrować”), a **pustą listę** dla kontekstu bez podmiotu. To przeciwieństwa, więc
pomylenie ich poszerzyłoby listowanie do całej organizacji dokładnie w momencie, w
którym powinno zostać zawężone do niczego.

`accessible_ids` jest wsadowym odpowiednikiem `resolve_access`: dla wczytanej
już strony wierszy zwraca ten podzbiór, na którym wywołujący może skorzystać z
uprawnienia, stosując tę samą regułę `max(role scope, grant)` na każdym wierszu,
ale czytając wszystkie granty w jednym odczycie zamiast po jednym na wiersz (i
wcale, kiedy rola sięga wszystkiego).

To `accessible_ids` wypełnia flagi możliwości przy
każdym wierszu listowania — `AgentRead.can_run`, podłogę dla zaoferowania „new
trigger” na karcie, `AgentRead.can_edit`, z którego konsola czyta, czy
zaoferować kontrolki edycji na stronie agenta, test draftu i zatrzymanie eval
runa, oraz `AgentRead.can_publish` dla publikacji — więc Viewer z przyznanym
runem na jednym agencie widzi tę kontrolkę tam i nigdzie indziej.

Kontekst bez podmiotu oraz puste wejście rozwiązują się oba do pustego zbioru
przed jakimkolwiek zapytaniem.

Listy kontekstów, skilli i sekretów zwracają `can_edit` dla każdego zasobu.
Konsola używa tego efektywnego dostępu do edycji, usuwania, udostępniania i rotacji
kluczy. Viewer z grantem edycji dostaje kontrolki; Builder z samym odczytem cudzego
prywatnego zasobu ich nie dostaje. Tworzenie nadal zależy od uprawnienia roli.
Serwer ponownie sprawdza dostęp przy każdym zapisie.

Bez `members:view` lista w sejfie nadal zawiera dostępne klucze. Identyfikatory
i adresy e-mail właściciela i autora oraz awatar autora mają wtedy wartość
`null`. Ta sama zasada dotyczy kluczy API z ograniczonym zakresem uprawnień.

Historia wersji, wyjątki przy promocji, zestawy ewaluacyjne, obszary
robocze i listy udostępnień wyświetlają adresy e-mail członków tylko
z uprawnieniem `members:view`. Bez niego historia nadal zawiera powody
promocji, a okno potwierdzenia udostępnienia pokazuje identyfikatory kont
odbiorców. We wnioskach o udostępnienie pomijane są nazwy wnioskodawców
i adresy odbiorców.

Listowania agentów, skilli i kb przyjmują też `?shared_with_me=true`: tylko
wiersze celowo udostępnione wywołującemu — widoczne dla organizacji albo jawnie
przyznane, i nigdy jego własne. Zawężenie stosuje się niezależnie od scope'u roli,
co wymaga jednej dbałości: rola, która sięga wszystkiego, nigdy nie sprawdza
swoich grantów przy zwykłym listowaniu, więc filtr i tak je pobiera — bez tego
„udostępnione mi” Buildera zdegenerowałoby się do „całej organizacji minus moje”.
Dla kb wyklucza dodatkowo wiersze osobiste (z konstrukcji należące do
wywołującego) i wiersze o zasięgu aplikacji (należące do wdrożenia — nigdy nikomu
nieudostępniane).

### Runy workflowów { #workflow-runs }

Run nie ma własnej widoczności: dziedziczy ją po swoim workflowie. Uruchomienie
wymaga `workflows:run` na workflowie, a run w trybie `test`, na
nieopublikowanym drafcie, wymaga dodatkowo `workflows:edit`. Odczyt runa i jego
zdarzeń wymaga `workflows:view`, a lista bez filtra pokazuje runy workflowów,
które wywołujący widzi - własnych, widocznych dla organizacji i udostępnionych
mu. Run, którego wywołujący nie widzi, odpowiada dokładnie tak, jak run, który
nie istnieje.

**Anulowanie jest węższe niż uruchomienie.** Osoba, która uruchomiła run, może
go anulować, dopóki wolno jej uruchamiać ten workflow, a każdy, kto może
edytować workflow, może anulować każdy jego run. Member, który może uruchomić
workflow widoczny dla organizacji, zatrzyma swoje runy, ale nie runy kolegi;
widzenie runa bez żadnego z tych uprawnień kończy się odmową `403`. Ponowienie
anulowanego runa wymaga tego samego uprawnienia, więc run zatrzymany przez kogoś
nie zostanie uruchomiony znowu przez członka, który nie mógł go zatrzymać.

**Run działa w imieniu osoby, która go uruchomiła, sprawdzanej ponownie przy
każdym węźle.** Węzeł może zostać wysłany dni po starcie runa, więc każde
wysłanie wymaga, by konto nadal było aktywne, nadal było członkiem organizacji -
także app admin, tak jak przy każdym żądaniu - i nadal miało `workflows:run` na
workflowie, a przy runie `test` także `workflows:edit`. Gdy
cokolwiek z tego się zmieniło, run kończy się błędem `PRINCIPAL_REVOKED`, zanim
handler węzła się uruchomi. Run potrzebuje osoby, w której imieniu działa, więc
kontekst bez podmiotu nie może go uruchomić.

## Strona, która czyta dane { #a-page-that-reads-data }

Opublikowana [strona powiązana z danymi tabel](artifacts.md#live-data) to jedyne
miejsce, w którym ktoś czyta tabelę **z cudzego upoważnienia**. Każdy oglądający
dostaje rekordy strony przez jej zapytania strony, czytane z dostępem **właściciela**
strony, niezależnie od własnej roli czy grantów na tabeli. Warstwy powyżej decydują
więc, kto może otworzyć stronę, a dalszy zestaw reguł decyduje, kto może to poszerzyć.

**Dostęp właściciela stoi za każdym załadowaniem.** Właściciel strony musi być aktywnym
członkiem i mieć `read` na każdej tabeli, do której sięgają zapytania, przy każdym
serwowaniu; w przeciwnym razie dane są `unavailable` (`creator_gone`,
`creator_lost_access`). Osoba publikująca też musi czytać każdą tabelę, przy
publikacji, więc nikt nie wiąże tego, czego nie może przeczytać.

**Zgoda je udostępnia.** Zgoda właściciela na udostępnienie danych wersji jest per
wersja, wyrażana jako on sam (nie przy impersonacji, nie przez klucz API, nigdy przez
narzędzie agenta) i zapisana z członkostwem właściciela. Owner albo Admin —
`artifacts:edit` w zakresie `ALL` — może potwierdzić za właściciela, co trafia do
audytu jako takie. Grant na edycję strony nie wystarcza. Każdy edytor może zgodę wycofać,
bo wycofanie tylko zawęża; obniża też każdy grant `edit_data` na stronie do `edit`.

**`edit_data`** to oddzielny grant w Apps. Menu udostępniania zawiera Podgląd,
Komentowanie i Edycję. Dotychczasowe granty danych nadal pozwalają na zmianę zapytań
przy ponownej publikacji. API wymaga potwierdzenia przez właściciela aplikacji,
właściciela organizacji lub administratora. Każdy z prawem edycji może obniżyć grant.
Sprawdź `grant_level`. Sama rola nie daje tego uprawnienia.

**Własność się przekazuje, nigdy nie przejmuje.** Właściciel, albo Owner lub Admin dla
dowolnej strony, przekazuje ją aktywnemu członkowi jako on sam; grant na edycję tego
nie dopuszcza. Zmiana unieważnia każdą zgodę, obniża granty `edit_data` do `edit`
i wyłącza auto-zgodę. Przejęcie strony bez właściciela przez uczynienie jej prywatną
to ten sam akt i ta sama reguła.

**Poszerzanie jest strzeżone.** Przed ogólnymi trasami udostępniania stoi strażnik dla
stron czytających dane: szersza widoczność, nowy grant albo wyższy poziom to decyzja
właściciela, albo Ownera lub Admina w jego imieniu, gdy dane są potwierdzone. Każdy inny
z `edit` dostaje [prośbę](artifacts.md#share-requests) zamiast odmowy. Zawężanie jest
otwarte dla każdego edytora, a strona, która nie czyta danych, zachowuje ogólne
reguły. Admini działają bezpośrednio, zamiast składać prośbę. Trzy uprawnienia, których
używa strona, to `artifacts:view`, `artifacts:edit` i, dla tabel, `tables:view`; Owner,
Admin, Builder i Operator mają pierwsze i ostatnie w zakresie `ALL`, dlatego są częścią
odbiorców każdej strony.

## Gdzie stoją bramki { #where-the-gates-go }

!!! danger "`require(...)` należy do routów kolekcyjnych, a nie tych per zasób"

    Listowanie, tworzenie i odczyt katalogu niosą bramkę rolową. Nic, co działa
    na *jednym* agencie, skillu albo kolekcji, nieść jej nie może.

    Bramka rolowa nie widzi grantów na wierszu, więc odrzuciłaby Viewera
    trzymającego jawny grant `edit`, zanim `resolve_access` w ogóle poszerzyłoby
    jego dostęp — co przeczy zdaniu „grant poszerza to, na co pozwala rola”.
    Routy per zasób oddają decyzję serwisowi, który woła `resolve_access`.

    `tests/api/test_platform_routes.py` egzekwuje obie połowy.

Istnieje trzecie umiejscowienie, dla route'a, w którym o pytaniu rozstrzyga jego
**parametr**.

`GET /stats/usage` i `GET /ratings/summary` obsługują dwóch pytających za jedną
ścieżką. `scope=org` czyta wiersze wszystkich i wymaga `runs:view`; `scope=own`
czyta tylko własne wiersze wywołującego i nie wymaga niczego ponad zalogowane
członkostwo.

`require(runs:view)` na poziomie route'a odrzuciłoby `scope=own` członka, zanim
parametr zostałby w ogóle odczytany. Route nie niesie więc żadnej bramki, a
decyzję podejmuje `StatsService` — ta sama zasada, co przy routach per zasób: że
decyduje ta warstwa, która widzi rozstrzygający fakt, przy czym tym faktem jest
tutaj parametr scope, a nie grant na wierszu.

Przebieg po routach rozpoznaje taki serwis tak samo, jak rozpoznaje te świadome
grantów, a
`tests/api/test_platform_routes.py::TestStatsScopeIsDecidedInTheService` dowodzi
odmów.

!!! warning "`?group_by=user` odpowiada nazwiskami, adresami e-mail i tym, ile kosztowały runy każdej osoby"

    To ta sama reguła scope'u i żadne dodatkowe uprawnienie: `runs:view` jest tym,
    co to ujawnia, co oznacza, że **widzą to builder i operator** tak samo jak
    owner i admin.

    To świadoma decyzja, a nie przeoczenie. Karta dashboardu niosąca te wiersze
    mówi o tym we własnym tekście, ponieważ uprawnienie szersze, niż spodziewają
    się jego podmioty, da się obronić tylko wtedy, gdy mogą się o tym dowiedzieć.
    Węższa odpowiedź byłaby osobnym uprawnieniem, a nie cichszym route'em.

### Agent systemowy to ustawienie organizacji { #system-agents }

[Agent systemowy](concepts.md#system-agents) - sędzia, generator przypadków,
autor szkiców albo klasyfikator luk, asystent poprawiania - ocenia, szkicuje
albo proponuje dla wszystkich, którzy korzystają z tego, czemu służy. Dlatego
jego zmiana wymaga `org:settings` oprócz `agents:edit` albo `agents:publish` na
wierszu: draft, import YAML, publikacja, przywrócenie wersji, archiwizacja,
usunięcie, jego środowiska. Inaczej Builder sięgałby do agentów utworzonych
przez platformę przez ich widoczność w całej organizacji. Odczyt, uruchamianie
i tworzenie zostają przy zwykłych uprawnieniach; sędzia, którego Builder tworzy
dla datasetu, jest od razu publikowany, a późniejsze zmiany wymagają
administratora.

Sprawdzenie jest w `AgentRegistryService.get`, więc pilnuje go każda ścieżka
zapisu, a `can_edit`/`can_publish` są fałszywe dla kogoś bez tego uprawnienia.

## Delegacja nie jest granicą uprawnień { #delegation-is-not-a-privilege-boundary }

Agent może [zdelegować do innego
agenta](concepts.md#delegate-vs-inline-specialist), a model autoryzacji jest dla
tego ten sam, którym kierują się już kolekcje i połączenia MCP: **referencja
sprawdzana jest raz, w chwili publikacji rodzica, a delegat działa potem dla
każdego, kto może uruchomić rodzica.**

Konkretnie: opublikowanie agenta, który nazywa delegata, wymaga od publikującego
trzymania `AGENTS_RUN` na wierszu tego delegata — przez `resolve_access`, więc
jawny grant się liczy, a Viewer, któremu udostępniono jednego agenta, może go
przypiąć. W czasie runu nic nie jest sprawdzane ponownie: delegacja działa jako
ten sam użytkownik, w tej samej organizacji, na własnych opublikowanych
capabilities delegata.

To jest celowe, a alternatywa jest gorsza. Ponowne sprawdzanie per wywołujący
sprawiłoby, że jeden opublikowany agent działałby dla jednego kolegi, a dla
drugiego nie, na tej samej wersji, przy czym różnicy nie byłoby widać nigdzie — i
oznaczałoby, że odpowiedź agenta wsparcia zależy od tego, do których z jego
delegatów _pytający_ akurat dostał grant. Pożyczyć delegata to pożyczyć to, co się
trzyma, dokładnie tak jak przy podpięciu kolekcji.

!!! note "Odmowa czyta się jako 'Agent not found'"

    Brakujący wiersz, wiersz innej organizacji i wiersz, którego ten publikujący
    nie może uruchomić, raportowane są identycznie i to celowo. Odmowa, która by
    je rozróżniała, zmapowałaby prywatnych agentów organizacji, jedno zgadnięcie
    po drugim.

    Przypięta *wersja* jest sprawdzana pod kątem przynależności do nazwanego
    agenta, a nie samego tylko istnienia: id wersji od innego agenta to odczyt
    międzytenantowy w poprawnie wyglądającym UUID.

Specjalista inline dostaje te same sprawdzenia, co własne podpięcia rodzica —
scope'y capability, własność sekretu, dostęp do kolekcji,
[dostęp do skilli](skills.md#access) oraz swój profil modelu, jeśli go nazywa —
każde raportowane z nazwą specjalisty, żeby formularz Buildera mógł wskazać
właściwe pole. Specjalista jest kuszącym miejscem, by przemycić kolekcję, której
nikt nie udostępnił, właśnie dlatego, że nikt nie myśli o nim jak o agencie.

Przełącznik obejmujący całe wdrożenie jest od tego oddzielny i jest scope'em
capability, a nie uprawnieniem: `agents:delegate`. Odpowiada na „czy agenci w tym
wdrożeniu w ogóle mogą wołać agentów”, czego nie potrafi żadne sprawdzenie per
wiersz. Zobacz [Scopes](reference/capabilities.md#scopes).

## Konteksty bez podmiotu { #contexts-with-no-subject }

`AuthContext.user_id` jest opcjonalne i jest to stwierdzenie, a nie wygoda. Każdy
run na tej platformie ma podmiot: budżety, granty, ślad audytowy i bramka
zatwierdzeń — wszystkie kluczują po nim.

- `AuthContext.anonymous()` jest jedynym konstruktorem takiego kontekstu, więc
  „skąd może się wziąć kontekst bez podmiotu” to `grep`, a nie audyt.
- Jego rolą jest string `"anonymous"`, celowo niebędący elementem `OrgRoleName`
  ani kluczem w `ROLE_PERMS`, żeby nigdy nie mógł nabrać uprawnień z późniejszej
  zmiany w którymkolwiek z nich.
- `.permissions` zwraca `{}`, kiedy nie ma podmiotu — sprawdzane na podmiocie, a
  nie na stringu roli, bo kontekst bez podmiotu zbudowany z `"owner"` sięgnąłby
  w przeciwnym razie każdego wiersza w organizacji.
- `.subject_id` podnosi `AuthorizationError`, zamiast zwrócić `None`:
  uwierzytelniona ścieżka, która zaszła tak daleko, ma człowieka, a pozwolenie,
  by ten brak podróżował dalej, zapisuje wpis nienazywający nikogo —
  nieodróżnialny od dwóch miejsc zapisu, które robią to zasadnie, a żądanie jest
  wtedy w połowie wykonane. Wywołujący, który nie ma żadnej sesji, czyta
  `.user_id` i tak właśnie mówi.

Powierzchnie otwarte na ludzi, których to wdrożenie nie potrafi nazwać, nie
używają tego konstruktora. Hostowana strona, widget i kanał prowadzą turę pod tym,
kto ją _opublikował_ — właścicielem embeda albo podpięciem, które umieściło agenta
na bocie — z odwrotem do `viewer`, gdy ta osoba odeszła z organizacji albo jej
konto zostało dezaktywowane, żeby żadne z tego nie mogło po cichu poszerzyć tego,
do czego sięga publiczna powierzchnia. Podmiot jest więc prawdziwy i nie jest nim
osoba, która wpisała wiadomość.

Nadawca z kanału, który _powiązał_ konto członka, działa jako ten członek — a ten
sam złączony odczyt rozstrzyga, czy nadal nim jest. Dezaktywacja zostawia na
miejscu i wiersz członkostwa, i powiązanie konta czatowego, więc rola czytana z
samego członkostwa pozwalała Ownerowi po offboardingu dalej prowadzić tury ze
Slacka jako Owner. Nadawca dezaktywowany albo taki, który odszedł, traktowany
jest zamiast tego jak niepowiązany: odrzucany w wiadomości bezpośredniej,
uruchamiany pod podpięciem w pokoju.

`AuthContext.channel_identity_id` to ten, kto to wpisał, kiedy jest to konto
czatowe, a nie członek. Nie niesie żadnej władzy — żadne uprawnienie go nie czyta
— i istnieje po to, żeby tura z kanału była przypisywalna: jest stemplowany na
`agent_runs`, a powiązanie tego konta czatowego później przypisuje te runy
człowiekowi bez przepisywania tego, jako kto zostały uruchomione. Zobacz
[Kanały](channels.md#what-every-channel-shares).

To, co takiemu runowi wolno zrobić, wynika z **ekspozycji** (exposure), która go
wpuściła, stworzonej przez kogoś, kto rolę jednak miał.

Run działający jako agent to jedyny przypadek, w którym nie czyta się roli żadnego
członka:

- Ma tylko opublikowane uprawnienia agenta i jawnie podpięte połączenia organizacji. Nie korzysta z kont osobistych ani platformowego serwera MCP, w tym jego operacji na tabelach. Osoba zatwierdzająca wywołanie musi nadal być aktywnym członkiem.
- Powiązanie agenta z botem linii publicznej wymaga `channels:manage` albo wniosku,
  który zatwierdza posiadacz. Builder publikujący szerszą wersję agenta już
  powiązanego z linią publiczną nie potrzebuje `channels:manage`; publikacja jest
  nadal odrzucana, gdy zostawiłaby linię bez limitu wydatków.

## Co czyta frontend { #what-the-frontend-reads }

| Endpoint | Odpowiada |
| --- | --- |
| `GET /me/permissions` | rolą wywołującego, `is_app_admin`, każdym uprawnieniem wraz z jego scope'em oraz, dla poświadczenia przebiegu agenta, `run_agent_id` |
| `GET /roles/catalog` | całym katalogiem i tym, co pakuje w sobie każda rola |

Oba są **wygodą dla interfejsu i niczym więcej**. Serwer sprawdza każde
uprawnienie ponownie na endpoincie, który wykonuje działanie, więc klient
ignorujący te API nic na tym nie zyskuje.

## Podsumowanie { #recap }

- **Trzy warstwy, niezależne.** Flaga superadmina wdrożenia, rola w organizacji i
  grant na jednym wierszu. Żadna nie implikuje innej.
- Rola wbudowana to **string w wierszu członkostwa**, a tym, co ona znaczy, jest
  `ROLE_PERMS` w kodzie. **Rola własna** to wiersz zdefiniowany przez
  organizację, czytany razem z członkostwem przy każdym żądaniu.
- Efektywny dostęp do jednego wiersza to `max(role scope, grant)`. **Grant
  poszerza; nigdy nie zawęża.**
- `require(...)` trafia na routy **kolekcyjne**. Cokolwiek działa na jednym
  wierszu, oddaje decyzję serwisowi, który woła `resolve_access`.
- Strona czytająca dane tabel jest czytana z dostępem swojego **właściciela** i
  udostępniana tylko za jego zgodą; jej poszerzanie należy do właściciela, a każdy
  inny składa prośbę.
- Powierzchnia, przed którą nikt nie stoi, działa jako **ten, kto ją
  opublikował**, z odwrotem do `viewer`, gdy ta osoba odeszła albo została
  dezaktywowana.

## Referencja { #reference }

[Katalog uprawnień (`Perm`, `Scope`, `AuthContext`)](reference/permissions.md)

Administracja instalacją przez MCP wymaga bieżącej flagi administratora aplikacji oraz osobno zatwierdzonego zakresu OAuth `deployment:admin`. Nie jest to `Perm`, uprawnienie roli ani zestaw uprawnień. Administrator organizacji nie może go nadać. Otrzymuje go wyłącznie jawnie autoryzowany klient zewnętrzny; wewnętrzni agenci, rutyny i zwykłe klucze API go nie dziedziczą. Istniejące połączenie wymaga ponownej autoryzacji. Zobacz [administrację przez MCP](mcp.pl.md#administration-through-mcp).

## Profile agentów i konfiguracja { #agent-profiles-and-configuration }

`agents:view` pozwala odnaleźć agenta i odczytać publiczne metadane czatu. Nie udostępnia instrukcji, szkiców spec, powiązań narzędzi, eksportów ani historii wersji. `GET /agents/{id}/card` zwraca nazwę, opis, avatar, opublikowane wiadomości początkowe i flagi dostępu wywołującego. Konsola montuje Builder dopiero po potwierdzeniu dostępu do konfiguracji; pozostali widzą profil publiczny oraz, jeśli mają uprawnienie, przycisk otwarcia czatu.

Na listach kanałów i widżetów (`GET /agents/{id}/exposures` i `GET /agents/{id}/embeds`) osoby z samym prawem podglądu widzą wyłącznie platformę kanału lub typ widżetu oraz informację, czy dana publikacja jest aktywna. Dane bota, prompty, narzędzia, ustawienia obserwacji, klucze widżetów i kontekst wymagają dostępu do konfiguracji. Tylko osoby z takim dostępem mogą wyświetlić publikacje zarchiwizowanych agentów.

`agents:configuration` pozwala czytać zapisaną konfigurację. Właściciele, administratorzy i builderzy mają zakres `ALL`; pozostałe role wbudowane mają `OWN`. Grant `use_only`, dostępny tylko dla agentów, pozwala odnaleźć agenta i korzystać z czatu bez konfiguracji. Istniejący `read` pozwala czytać konfigurację, `use` dodatkowo korzystać z czatu, a `edit` także edytować. Granty bezpośrednie i grupowe łączą się: `read` razem z `use_only` zachowuje obie czynności. Dialog domyślnie udostępnia nowego agenta jako Can use (`use_only`); Can view configuration odpowiada `use`. Istniejące udostępnienia tylko do odczytu mają osobną etykietę.

Serwisy ponownie sprawdzają dostęp do konfiguracji dla eksportów, wersji, zasięgu wiedzy, inspekcji powiązań i szczegółów udostępniania. Zarchiwizowani agenci nie pojawiają się w profilach publicznych, wynikach ani filtrach, chyba że wywołujący może czytać ich konfigurację. Lista wzmianek dla osoby mającej tylko czat ujawnia wyłącznie niezależnie dostępne publiczne tożsamości agentów i rozmowy. Lista agentów zachowuje publiczne identyfikatory funkcji potrzebne do podglądów przeglądarki i pulpitu, zgody na pracę lokalną i kontrolek czatu, bez parametrów powiązań.

Istniejące granty zachowują znaczenie. Zmień `use` na `use_only`, jeśli odbiorca ma tylko korzystać z czatu. Klucze API nie otrzymują `agents:configuration` automatycznie; klient konfiguracji potrzebuje tego zakresu w granicach bieżących uprawnień wystawcy, a klient wyszukiwania korzysta z endpointu karty. Migracja `0393_agent_use_only_grants.py` dodaje poziom bez przepisywania wierszy. Cofnięcie migracji jest odrzucane, dopóki istnieją granty `use_only`: operator musi je jawnie zastąpić lub odwołać, bo stare poziomy nie zachowują dostępu wyłącznie do czatu.

Manifesty uruchomień zachowują czasy żądań, zużycie i nazwy wywołanych narzędzi. Osoby bez dostępu do konfiguracji nie otrzymują promptów, schematów narzędzi ani surowego kontekstu modelu.
