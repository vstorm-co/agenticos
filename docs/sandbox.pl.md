---
source_sha: "4fbc611987a6"
---

# Sandbox { #the-sandbox }

Kontener, w którym agent może zapisywać pliki i uruchamiać polecenia.

W ten sposób run czyta arkusz, który ktoś załączył, rysuje wykres, klonuje
repozytorium albo trzyma notatki pomiędzy wiadomościami.

!!! info "Wydane zarządzane środowiska"

    AgenticOS korzysta z opublikowanego klienta `pydantic-ai-backend` i obrazu `ghcr.io/vstorm-co/sandboxd` w wersji `0.3.0`. Compose pobiera wydany obraz; budowanie ze źródeł Git nie jest potrzebne. Na zewnętrznych hostach uruchom zgodną wersję daemona przed włączeniem zarządzanych sesji Browser lub Computer. Podczas aktualizacji zachowaj zgodność zamrożonego pliku lock Pythona i wersji obrazu usługi.

!!! danger "To jedyna część platformy, która uruchamia kod napisany przez kogoś z zewnątrz"

    Dlatego ta strona poświęca tyle samo miejsca temu, co *otacza* sandbox, co
    temu, co jest w środku.

Ta strona to cały obraz: co gdzie działa, czym jest sesja, o jakie środowiska
agent może poprosić i jak je zmienić, co oddziela jedną organizację od drugiej
oraz jak długo cokolwiek z tego przeżywa.

[Konfiguracja](configuration.md#the-services-own-settings) to referencja zmienna
po zmiennej.

Wdrożenia Podmana korzystają z [ręcznej ścieżki z Docker Compose](deploy.md#podman-support)
i dodatkowego override dla socketu sandboxa i uprawnień workspace. Quickstart
obsługuje Dockera; `podman-compose` 1.6.0 nie jest wspierany.

## Co gdzie działa { #what-runs-where }

Trzy procesy, a ten układ jest modelem bezpieczeństwa:

```mermaid
flowchart LR
    B["app - the API<br/><i>no docker.sock</i>"] -->|HTTP + SANDBOXD_TOKEN| S["sandboxd<br/><i>holds /var/run/docker.sock</i>"]
    S -->|start a container| D[["the host's Docker daemon"]]
    D --> C["a session's container<br/><i>a sibling of sandboxd, not a child</i>"]
```

- **Kontener API nie trzyma gniazda Dockera.** To cały powód, dla którego
  `sandboxd` jest osobną usługą, a nie wywołaniem biblioteki: uruchomienie
  kontenera wymaga demona, a dostęp do demona jest równoważny rootowi na hoście.
- **`sandboxd` trzyma gniazdo i prosi demona _hosta_** o uruchomienie kontenera.
  Sandbox jest więc **rodzeństwem** `sandboxd`, a nie kontenerem w jego środku.
  Nie ma tu żadnego Docker-in-Docker, nic nie jest `--privileged` i nie działa
  żaden zagnieżdżony demon.
- Dlatego katalog workspace'u jest podmontowany **pod tą samą ścieżką po obu
  stronach**: `sandboxd` go tworzy, potem prosi demona o zamontowanie, a demon
  rozstrzyga tę ścieżkę na hoście. Wolumen nazwany albo ścieżka istniejąca tylko
  wewnątrz kontenera `sandboxd` zostaje odrzucona z `mounts denied`.

`sandboxd` to serwer z [`pydantic-ai-backend`](https://github.com/vstorm-co/pydantic-ai-backend),
dostarczany jako `ghcr.io/vstorm-co/sandboxd`; backend rozmawia z nim po HTTP,
z tokenem w `SANDBOXD_TOKEN`. Pozostałe backendy sandboksa — połączenia `daytona`,
`e2b` i `boxd` oraz `state` — to usługi hostowane i dokument w Postgresie i żaden z nich
nie ma nic wspólnego z powyższym; własny komputer osoby też nie (zobacz
[Poza sandboxd](#beyond-sandboxd)).

`sandboxd` może też działać na osobnej maszynie, z dala od API i bazy danych,
jako drugie połączenie obok lokalnego:
[Uruchamianie sandboxów na osobnej maszynie](howto/remote-sandbox.md).

### Pliki projektu na żywo w sandboxie agenta { #live-project-files-in-the-agent-sandbox }

Host sandboxd 0.2.40 z włączoną funkcją udostępnia pliki wybranego projektu w
prywatnym kontenerze agenta o zakresie rozmowy/runu pod
`/project/<niezmienny UUID dzierżawy>`. Agent zachowuje obraz, pakiety i własny
workspace. Każde polecenie dostaje `PROJECT_DIR`; ścieżki względne nadal dotyczą
zwykłego workspace agenta. Dane, także projektów przechowujących pliki w bazie,
są podawane na żywo przez uwierzytelnioną bramę, zamiast kopiowane do agenta.
Jawnie wybrany wykonawca projektu pozostaje osobną opcją.

Operator włącza razem `SANDBOXD_FILESYSTEM_GATEWAY_URL` i
`SANDBOXD_FILESYSTEM_EXPORT_IMAGE`, zachowując kontenery i trwały katalog workspace.
Obraz eksportera ma tę samą przypiętą wersję sandboxd co SDK. URL bramy kończy się
na `/api/v1/project-filesystem` i musi być osiągalny z sandboxd oraz prywatnego
mostu pomocnika. Może to być osiągalny adres HTTPS API; wewnętrzna nazwa Compose,
np. `api`, nie jest dostępna na izolowanym moście. `host.docker.internal:<port>`
wymaga API nasłuchującego na interfejsie osiągalnym z Dockera; produkcyjny port
opublikowany tylko na loopback nie spełnia tego warunku.

W Compose przy włączaniu montowania na żywo dodaj `-f docker-compose.project-filesystem.yml` po plikach bazowych i proxy. `scripts/deploy.sh` tworzy tę samą konfigurację poza checkoutem, gdy ustawiono obie zmienne, dzięki czemu działa też rollback do starszej wersji; odmawia niepełnej konfiguracji. Osobny most z wyjściem do sieci dostaje tylko sandboxd; prywatna sieć danych, izolacja agentów i brak opublikowanych portów supervisora pozostają bez zmian.

Funkcja jest wyłączona do skonfigurowania. Klient nie wybiera ścieżek hosta, obrazów
ani adresu bramy. Pomocnik nie publikuje portów, agent nie dołącza do jego mostu
i nie otrzymuje urządzenia FUSE ani dodatkowych uprawnień montowania. Istniejące
sesje bez montowania wymagają jawnego odzyskania/odtworzenia z zachowaniem plików.
Nieobsługiwane zakresy i dostawcy odmawiają poleceń projektu zamiast używać innych
plików. Restart pomocnika unieważnia uchwyty NFS i zatrzymuje agenta do jawnego
odzyskania systemu plików; nie uruchamia pustego zamiennika.

Natywny magazyn projektu wymaga trwałych rozszerzonych atrybutów i atomowych twardych
dowiązań; obsługiwane są zweryfikowany magazyn Linux oraz state w bazie. Bind mounty
macOS mogą odmawiać wymagań natywnych. Dowiązania symboliczne i zmiany właściciela nie
są obsługiwane. [Projekty](projects.md#what-an-agent-gets-in-a-project) opisują dostęp
przez dzierżawę i opcjonalnego jawnego wykonawcę projektu.

### Usługa i backend zmieniają się razem { #the-service-and-the-backend-move-together }

Usługa i klient backendu pochodzą z tego samego wydania `pydantic-ai-backend`,
a klient wywołuje ścieżki, które obsługuje tylko jego własne wydanie. Dlatego
każdy plik compose przypina obraz dokładnie do wersji z `backend/uv.lock`, a test
backendu nie przechodzi, gdy pliki compose albo inwentarz licencji podają inną.
Podbijaj lock, pliki compose i inwentarz w jednej zmianie. Nowy pin to tag,
którego host jeszcze nie ma, więc `make dev` i `scripts/deploy.sh` pobierają go
przy następnym starcie.

Pin żyje w checkoucie, nie w `AGENTICOS_VERSION`, więc host, który ręcznie
przypina albo wycofuje backend, robi też checkout tagu tego wydania ([Przypnij wydanie](deploy.md#the-images)).
Instalacja bez checkoutu, taka jak ta z `scripts/quickstart.sh`, pobiera zamiast
tego `docker-compose.yml` tego wydania ([Instalacja](install.md)).

Aktualizator hosta przenosi nowe przypięcie razem z wydaniem. Odmawia obrazu
innego niż w locku wydania, wydania, które zmienia wolumeny, porty albo
użytkownika usługi, oraz eksportera plików projektu na żywo pozostawionego na
innej wersji ([przewodnik operatora](https://github.com/vstorm-co/agenticos/tree/main/deploy/updater#sandbox-service-versions)).

Zachowany stan zostaje na hoście:
przejście między 0.3.0 a 0.4.0 z zachowanymi kontenerami zachowało pliki
nazwanego workspace'u, jego trwały katalog domowy i zachowany profil Browser w
obu kierunkach. Tokeny sesji wydane przed odtworzeniem usługi są potem
odrzucane; platforma przechowuje tylko identyfikatory sesji i podłącza się
ponownie własnym tokenem połączenia.

Ruchomy tag już raz to zepsuł (#2484). Zapisany w pamięci podręcznej
`sandboxd:0.2` obsługiwał starsze API niż to, którym mówił klient, i każde
polecenie kończyło się błędem `sandboxd session '…' is gone`, choć sesja żyła.
Platforma odróżnia teraz te dwa przypadki. Gdy 404 niesie gołe
`{"detail":"Not Found"}` FastAPI zamiast własnego `No such session` usługi,
platforma czyta indeks usługi pod `/`. Jeśli w indeksie brakuje ścieżki, której
klient potrzebuje, wywołanie narzędzia kończy się błędem, a agent dostaje
komunikat:

```text
The sandbox service does not serve /sessions/{session_id}/run,
/sessions/{session_id}/runs/{run_id}/stop - its version does not match this
platform (expected <version>). Run ghcr.io/vstorm-co/sandboxd:<version> and
redeploy it
```

To samo sprawdzenie obsługuje `409` przy podłączaniu referencji sesji zapisanej
przed aktualizacją: stara usługa może ją odrzucić, choć sesja nadal istnieje. Tylko
potwierdzony brak endpointu zmienia konflikt w błąd wersji; zwykłe konflikty
i niedostępny indeks zachowują pierwotny błąd.

Komunikat pomija adres usługi, którego członkowie i model mogą nie mieć prawa
widzieć; backend zapisuje go w logu jako `sandboxd_version_mismatch`. Sesja nie
jest zgłaszana jako utracona, ale rozmowa zapomina zapisane odwołanie do niej:
starsza usługa odmawia dołączenia do żywej sesji po odwołaniu. Następna tura
otwiera sesję po nazwie, więc po aktualizacji rozmowa wraca do tej samej sesji,
jeśli usługa ją zachowała.

`agenticos cmd doctor` robi to samo sprawdzenie dla
każdego zarejestrowanego połączenia i podaje obraz, który trzeba uruchomić.
Wdróż ponownie stos, który uruchamia usługę: `scripts/deploy.sh` w produkcji
(uruchamia profil `sandbox`, gdy ustawiony jest `SANDBOXD_TOKEN`), `make dev` na
laptopie. `make prod` nie rusza usługi, bo nie uruchamia tego profilu; na stosie
uruchomionym w ten sposób pobierz i odtwórz ją sam:

```bash
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox pull sandboxd
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox up -d sandboxd
```

!!! danger "Ten token jest równoważny rootowi"

    Kto go ma, może uruchamiać kontenery na tym hoście. Traktuj go jak gniazdo
    Dockera, przed którym stoi.

`make sandbox-token` generuje go raz do `backend/.env` i potem go nie rusza,
ponieważ wygenerowanie go na nowo osierocia każdy workspace, który usługa
aktualnie trzyma. To także powód, dla którego własny dashboard usługi jest
wyłączony (`SANDBOXD_UI_ENABLED: 0`): ta strona prosi człowieka o wklejenie
tokena do przeglądarki.

## Workspace nowego agenta { #a-new-agents-workspace }

Nowy agent zaczyna z workspace'em, który jego organizacja może opublikować.
Kontenerowy workspace z szablonu startowego zostaje, gdy organizacja ma domyślne
połączenie z sandboxem albo gdy to wdrożenie uruchamia `sandboxd`, a organizacja
ma właściciela, na którego można je zarejestrować — pierwsza publikacja zakłada
wtedy to połączenie. W przeciwnym razie agent zaczyna na przechowywanym
workspace'ie `state`: pliki bez shella, które niczego nie potrzebują, więc nowy
agent publikuje się na wdrożeniu bez usługi sandboxa.

Katalog capability, od którego zaczyna Builder, i instalacja szablonu pytają o to
dla każdej organizacji osobno, a odpowiedź jest trzymana przez minutę. `sandboxd`,
który powinien odpowiedzieć, a nie odpowiada, trafia do logu jako
`sandbox_service_not_answering`, a agent zaczyna na `state`. Zapisany już agent
zachowuje swój spec.

Publikacja odrzucona z braku sandboxa proponuje poprawkę obok powodu.
**Przełącz workspace na Pliki** przepisuje wersję roboczą na workspace `state`,
zapisuje ją i sprawdza ponownie. **Przestań udostępniać to, czego ten agent nie
może udostępnić** robi to samo z listą udostępniania delegacji, która nazywa
capability, której agent już nie ma, i usuwa z niej też `subagents`, którego delegat
nigdy nie dziedziczy. Żadna z nich nie publikuje: to pozostaje
osobnym kliknięciem. Kody przychodzą w `details.fixes` odmowy (zob.
[architekturę](architecture.md#a-refusal-that-names-a-field)).

## Sesja i to, co ją współdzieli { #a-session-and-what-shares-one }

!!! abstract "Jeden kontener na sesję, nigdy jeden dla wszystkich"

    To, co klucz sesji w sobie zawiera — zasięg, organizacja, rodzaj backendu
    i host — jest dokładnie tym, co decyduje, które runy dzielą kontener
    i katalog.

Sesja jest identyfikowana przez klucz wyprowadzany przez backend, a ten klucz
decyduje o tym, co jest współdzielone:

```
xc-4f2a91c8-7b3e5d10-9c1f…      backend · scope · organization · host · subject
^^                              `x` a container service, `d` a document; `c` the conversation scope
```

**Zasięg** jest polem speca agenta — `run`, `conversation`, `channel`, `user`
albo `agent`. Zatem `conversation`, czyli zwykły wybór, oznacza jeden kontener
i jeden katalog na czat; `agent` oznacza, że każdy run tego agenta dzieli jeden.

`user` należy do zalogowanej osoby, więc run, który kogoś zastępuje, go nie ma:
gość widgetu i odpalenie triggera dostają odmowę zamiast workspace'u wydawcy albo
twórcy — chyba że trigger
[działa jako jego twórca](concepts.md#unless-its-creator-lets-it-run-as-them).

Klucz jest też **nazwą** sesji na hoście — id sesji `sandboxd`, nazwą sandboksa
Daytona — więc każdy run danego zasięgu otwiera ją po tej nazwie: pierwszy ją
tworzy, a pozostałe się podłączają, także te równoległe, i nic nie musi zapisywać
id nadanego przez dostawcę, zanim drugi run będzie mógł ją znaleźć.

**Gdy sesja raz zostanie otwarta, kolejny run już tylko się do niej podłącza.**
Wiersz workspace'u zapisuje ją, gdy kończy się run, który ją otworzył, a następny run
prosi host o tę sesję, a nie o nazwę. Sesja, której pliki usunięto — wymiecione przez
`SANDBOXD_WORKSPACE_TTL`, po przebudowie hosta — zostaje wtedy zgłoszona agentowi
jako utracona, zamiast po cichu zastąpić ją pustą, w której pracowałby dalej. Wiersz
zapomina ją na końcu tego runu, więc kolejna tura zaczyna świeżą sesję.

W klucz wpisane jest też, **jakiego rodzaju backend** i **jaki host** trzyma
workspace. Dokument `state` i wolumen kontenera to nie ta sama rzecz pod różnymi
nazwami, i tak samo nie są nią dwie instalacje `sandboxd` — rejestracja drugiego
hosta i ustawienie go jako domyślnego dla organizacji przenosiło kiedyś każdy
istniejący workspace, bez czyjejkolwiek edycji speca.

Co oddziela jednego tenanta od drugiego:

- **własny kontener** i **własny katalog na hoście** dla każdej sesji;
- klucze sesji są wyprowadzane z `uuid4`, więc są nie do odgadnięcia — czytelny
  prefiks organizacji służy do czytania dashboardu, a **nie** jest granicą;
- sprawdzenie organizacji przy każdym wierszu, który produkuje te klucze — i to
  ono jest faktyczną granicą;
- `tenant` (id organizacji) wysyłany przy otwarciu sesji, który usługa zlicza
  względem `SANDBOXD_MAX_SESSIONS_PER_TENANT` (10) w puli
  `SANDBOXD_MAX_SESSIONS` (20) — więc jedna organizacja nie zajmie całej
  instalacji. Powyżej pułapu usługa odrzuca z `already holds 10 of 10`.

### Jego zegar jest zegarem tej osoby { #its-clock-is-the-persons }

Obraz sandboxa trzyma UTC. Żeby `date`, `datetime.now()` w skrypcie i czas
modyfikacji pliku pokazywały czas osoby, dla której jest run, każde polecenie
uruchamiane tam przez narzędzia agenta - shell, wykonywanie kodu, coding agent,
pulpit computer use - dostaje `TZ` ustawione na jedną strefę IANA, wybraną na
starcie runu:

1. własne `time_zone` agenta, gdy podaje strefę, a nie `system` ani `user`;
2. strefa osoby: ta, którą jej przeglądarka zgłosiła dla tego czatu, albo zapisana
   na jej koncie;
3. [`TIMEZONE`](configuration.md) wdrożenia, czyli `UTC`, dopóki operator go nie ustawi.

Strefa jedzie z każdym poleceniem, nie z kontenerem: `sandboxd` nie przyjmuje od
klienta żadnych ustawień kontenera, a jedna sesja może obsługiwać runy osób w
różnych strefach. Polecenie, które samo ustawia `TZ`, zachowuje swoje. Używana jest
tylko nazwa zapisana tak, jak zapisuje ją baza tz, bo pliki stref w kontenerze
rozróżniają wielkość liter, a nieznane `TZ` czyta się po cichu jako UTC. Własny
komputer osoby zostaje bez zmian - i tak trzyma jej czas.

[Przeglądarka](reference/capabilities.md#browser-automation) podaje tę samą strefę,
gdy jej własne `timezone` jest puste. Przeglądarki ani pulpitu trzymanych otwartych
przy prywatnym czacie run nie otwiera, więc zachowują własny zegar.

## O jakie środowiska agent może poprosić { #which-environments-an-agent-may-ask-for }

**Dostarczane są dwa runtime'y i są one zdefiniowane w tym repozytorium** —
`backend/app/core/catalog/sandbox_runtimes.json`:

|                  | `workbench` — 1,93 GB, budowany w około 65 s na rozgrzanym hoście                                                                                                |
| ---------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Zbudowany na     | `python:3.12-slim`                                                                                                                                               |
| Języki           | Python 3.12; Node 24.19.0 LTS z npm 11 oraz `tsx` dla TypeScriptu                                                                                                |
| Coding agenci    | Claude Code 2.1.288 i Codex 0.160.0, dla [coding agenta](reference/capabilities.md#coding-agent)                                                                 |
| Narzędzia        | `git`, `curl`, `ripgrep`, `fd`, `jq`, `less`, `procps`, `unzip`, `zip`, `uv`, `pdftotext`/`pdfinfo`                                                              |
| Czytanie         | **liteparse** (`lit`) — PDF-y i obrazy do tekstu lub markdownu, z OCR-em włącznie; `poppler-utils` dla szybkiej ścieżki po warstwie tekstowej i dla liczby stron |
| Dokumenty        | `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `reportlab`; **LibreOffice** headless do konwersji i do starszych formatów                                    |
| Dane             | `pandas`, `duckdb`, `tabulate`                                                                                                                                   |
| Wykresy i obrazy | `matplotlib` (Agg), `pillow`                                                                                                                                     |
| Web              | `httpx`, `requests`, `beautifulsoup4`, `lxml`, `markdownify`                                                                                                     |
| Inne             | `pyyaml`                                                                                                                                                         |
| Pamięć           | 2 GiB                                                                                                                                                            |
| Sieć             | tak                                                                                                                                                              |

|              | `desktop` — do [obsługi komputera](reference/capabilities.md#computer-use)                       |
| ------------ | ------------------------------------------------------------------------------------------------ |
| Zbudowany na | `python:3.12-slim`                                                                               |
| Pulpit       | Xvfb na ekranie `:0`, XFCE, Firefox ESR; `xdotool` i `scrot`, które nim sterują i go fotografują |
| Narzędzia    | `git`, `curl`, `jq`, `procps`, `unzip`                                                           |
| Pamięć       | 2 GiB                                                                                            |
| Sieć         | tak, żeby przeglądarka na nim mogła otworzyć stronę                                              |

Dwa zamiast ośmiu, a powodem jest `prewarm`: usługa buduje przy starcie
**każdy** wpis swojej listy dozwolonych, więc osiem aliasów to osiem instalacji
`pip` w starcie, któremu nikt się nie przygląda, osiem obrazów w cache hosta
i agent poproszony o przeczytanie PDF-a dostający ten alias, który akurat wskazał
jego spec. `workbench` jest zbudowany tak, by być odpowiedzią na _napisz
i uruchom trochę kodu, przeczytaj to, co załączył użytkownik, narysuj wykres,
pobierz stronę_, i jest pierwszy, więc dostaje go agent, który nie wskazuje
żadnego runtime'u.

`desktop` jest jedynym, czym `workbench` być nie może: ekranem, na który agent
z `computer_use` patrzy i w który klika. Jego pulpit startuje przy pierwszym
zrzucie ekranu w runie, a nie razem z kontenerem.

Do #1040 tym katalogiem było `BUILTIN_RUNTIMES` z biblioteki sandboksa:
piętnaście receptur, z których `sandboxd` uruchomiony przez ten projekt
dopuszczał trzy. Oznaczało to również, że dodanie pakietu do jednego obrazu było
wydaniem zależności, podbiciem wersji i przypięciem.

### Co w nim jest, a czego celowo nie ma { #what-is-in-it-and-what-is-deliberately-not }

Zmierzone na `python:3.12-slim` (205 MB), arm64:

- **liteparse pochodzi z `pip` i to cała odpowiedź.** Wheel ma 13,8 MB, niesie
  binarkę w Ruście i CLI `lit`, **nie ma żadnych zależności pythonowych**
  i dowozi OCR — zmierzony na 1,3 s dla jednostronicowego PDF-a z OCR-em i 79 ms
  dla PNG. Zatem `cargo install` (toolchain Rusta), paczka npm (druga kopia tej
  samej binarki) i build WASM (dla przeglądarek) nie dają tu nic.
- **LibreOffice, za +683 MB, i jest tego wart.** Kupuje trzy rzeczy, których nic
  innego tutaj nie daje: `lit` potrafi czytać starsze formaty `.doc`, `.xls`
  i `.ppt`, czyli to, co biznesowy użytkownik naprawdę załącza; `soffice
--headless --convert-to pdf deck.pptx` renderuje prezentację, którą agent
  zbudował przez `python-pptx`, czyli tak prezentacja staje się czymś, co człowiek
  może otworzyć; a `--convert-to png` zamienia slajd w obraz, który agent może
  odczytać z powrotem i _obejrzeć_, bo `read_file` jest tu multimodalne. Około
  sekundy na dokument po pierwszym. Writer i Calc to +135 MB z tych 683 i są tu
  z jednego powodu: konwersja biurowa, która działa dla prezentacji, a nie dla
  dokumentów, byłaby wyjątkiem w produkcie i wyjątkiem w promptcie.
- **Działa to tylko dlatego, że runtime jest _budowany_.** LibreOffice tworzy przy
  pierwszym uruchomieniu profil użytkownika, więc potrzebuje prawdziwego konta
  z zapisywalnym katalogiem domowym — a takie tworzy builder, gdy ustawione jest
  `SANDBOXD_SANDBOX_UID` (`useradd --uid 10001 --create-home`). Uruchom ten sam
  obraz jako goły uid bez wpisu w passwd, a każda konwersja kończy się błędem
  `User installation could not be completed`. To także powód, dla którego gotowy
  runtime typu `image` nie może po prostu dołożyć LibreOffice'a: te dwie decyzje
  są jedną decyzją.
- **Node z nodejs.org, a nie z apt.** Debianowe `nodejs npm` to +398 MB i npm
  w wersji 9; oficjalny tarball to +239 MB _i_ jest aktualny — a Node 20, który ta
  receptura przypięła jako pierwszy, jest po końcu wsparcia od kwietnia 2026.
  Architektura jest wykrywana w poleceniu, bo ten sam katalog buduje się na amd64
  i na arm64.
- **`poppler-utils` (+67 MB) obok liteparse, a nie zamiast niego.** `lit` jest
  lepszym czytnikiem — układ, tabele, markdown — a `pdftotext` jest szybszy na
  PDF-ie, który ma już tekst: studwudziestostronicowa książka w niecałą sekundę.
  `pdfinfo` jest prawdziwym powodem jego obecności, bo liczba stron w
  milisekundach jest tym, co zamienia „wyciągnij tę książkę” w plan.
- **OCR jest kosztem, który ma znaczenie, i jest zmierzony.** `lit` OCR-uje tylko
  strony bez warstwy tekstowej, więc 120 wygenerowanych stron kosztuje ułamek
  sekundy — ale strona _skanowana_ kosztuje **8,8 s**, więc skan liczący 300 stron
  to około 44 minut wobec 300-sekundowego pułapu polecenia: zabity, bez niczego do
  pokazania. `--target-pages 1-40` to ogranicza (trzy skanowane strony w 1,6 s),
  a `--no-ocr` na skanie **kończy się powodzeniem i zwraca 179 bajtów** — cicha,
  niemal pusta odpowiedź, czyli gorsza z tych dwóch porażek. Obie są w briefingu
  poniżej, bo to jest dokładnie ta prośba, którą użytkownik zgłasza:
  „streść tę książkę”.
- **Brak `build-essential` (+94 MB) i brak `scikit-learn`/`scipy` (~200 MB).** Oba
  są o jedno `uv pip install` stąd na runtimie, który ma sieć. Kosztem pominięcia
  ich jest jednorazowa instalacja; koszt wpieczenia ich płaci każdy host przy
  każdym starcie.
- **`requests` obok `httpx` i `tabulate` obok `pandas`**, za pół megabajta na
  spółkę: model pisze `import requests` i `df.to_markdown()` z pamięci mięśniowej,
  a żadne z nich nie jest warte nieudanego skryptu i ponownej próby.
- **`tzdata` i `fonts-dejavu-core`** są w warstwie apt, bo `python:slim` nie ma
  żadnego z nich, więc `zoneinfo` rzuca wyjątek, a `PIL.ImageDraw.text` nie
  potrafi wczytać fontu — jedno i drugie sprawdzone przed i po.
- **`env_vars`, a nie nawyk.** `MPLBACKEND=Agg`, `PYTHONUTF8=1`,
  `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1` są własnościami obrazu; run,
  który musi o nich pamiętać, to run, który nie zapamięta.

### Model jest o tym wszystkim informowany { #the-model-is-told-all-of-this }

Kontener jest bezużyteczny dla agenta, który nie wie, co jest w środku.

Przed #1040 agent poproszony o wykres robił `import plotly`, a ten, któremu podano
PDF-a, pisał własny ekstraktor obok `lit`, które go czyta — i każdy z nich uczył
się inaczej, przez porażkę w środku czyjejś prośby.

**I jest informowany o tym, jak pracować, a nie tylko o tym, co jest
zainstalowane.**

Instrukcja, która zasługuje na swoje miejsce, to ta, której nic innego nie
nauczy: _nie czytaj dużego pliku po to, żeby go przejrzeć_. Wyciągnij go raz do
pliku tekstowego, `rg -n` po miejsca, które mają znaczenie, `sed -n '400,460p'`,
żeby przeczytać jedno.

Książka to tysiące linii, a odpowiedź potrzebuje ich dziesiątek. Model, który
wciąga całość do własnego kontekstu, wydaje budżet runa na strony, o które nikt
nie pytał. Ten sam akapit niesie obie powyższe pułapki OCR-u, bo skanowana
książka jest miejscem, w którym obie lądują naraz.

Dlatego każdy run na runtimie, który to wdrożenie dostarcza, ma dopisany do swoich
instrukcji akapit: jaki runtime dostał, listę pakietów, linijkę o `lit`, co
konwertuje `soffice`, tę jedną lukę (brak kompilatora C) oraz to, czy ma sieć.

Jest on **składany z katalogu**, a nie pisany obok niego. `runtime_briefing`
odczytuje listę pakietów z definicji, więc pakiet dodany do pliku trafia do
promptu tą samą edycją, którą trafia do obrazu. Prozą jest tylko to, czego nie da
się wyprowadzić — w liście `briefing` danego wpisu.

Dwie konsekwencje, o których warto wiedzieć:

- Jest dopisywany **na run**, tak jak prompt powiązania kanału, bo to, jaki
  runtime dostaje run, jest rozstrzygane ze speca, z połączenia i z hosta w chwili
  startu runa. Opublikowany spec pozostaje nietknięty.
- Alias, którego to wdrożenie **nie** dostarcza, nie dostaje akapitu. Host
  uruchomiony z własną listą dozwolonych nie jest hostem, którego obrazy możemy
  uczciwie opisać, a prompt, który zgaduje, jest gorszy niż prompt, który milczy.

### Jak to zmienić { #changing-it }

```bash
$EDITOR backend/app/core/catalog/sandbox_runtimes.json
make sandbox-runtimes          # writes SANDBOXD_RUNTIMES into all three compose files
docker compose up -d sandboxd  # prewarm rebuilds what the list now names
```

Wpis ma jeden z dwóch kształtów, nigdy oba naraz:

```json
{
  "alias": "workbench",
  "description": "What it is for - shown in the connection dialog",
  "base_image": "python:3.12-slim",
  "setup_commands": [
    "apt-get update && apt-get install -y --no-install-recommends git"
  ],
  "packages": ["pillow"],
  "mem_limit": "2g",
  "needs_network": true
}
```

| Pole             |                                                                                              |
| ---------------- | -------------------------------------------------------------------------------------------- |
| `alias`          | To, co wskazuje spec. Małe litery, `[a-z][a-z0-9-]*`                                         |
| `description`    | Pokazywane w polu `Default runtime` w dialogu połączenia. Powiedz, _do czego_ służy          |
| `image`          | Gotowy obraz. Startuje w czasie, jaki zajmuje pobranie, i nic nie instaluje                  |
| `base_image`     | Budowany raz, przy pierwszym użyciu, i potem cache'owany — kształt, który potrafi instalować |
| `setup_commands` | Powłoka w czasie budowania, przed pakietami: warstwa apt, instalator                         |
| `packages`       | `pip`, instalowane w czasie budowania. Wymaga `base_image`                                   |
| `env_vars`       | Ustawiane w każdym kontenerze na tym runtimie — `MPLBACKEND`, `PYTHONUTF8`                   |
| `briefing`       | Zdania przekazywane modelowi, których nie da się wyprowadzić z powyższych pól                |
| `mem_limit`      | Własna składnia Dockera (`2g`). Przy braku obowiązuje `SANDBOXD_MEM_LIMIT`                   |
| `needs_network`  | Czy **sesja** na nim dostaje sieć. Budowanie ma ją zawsze                                    |

Cztery rzeczy, których plik nie pozwoli ci pomylić albo które ugryzą, jeśli
pominiesz tę sekcję:

- **`image` i `base_image` wykluczają się**, a lista `packages` lub
  `setup_commands` we wpisie z `image` zostaje odrzucona przy imporcie. Przyjęta,
  dawałaby runtime, którego pakiety są w katalogu, są w pliku compose, a nie ma
  ich w kontenerze.
- **Pierwszy wpis jest domyślny** dla agenta, którego spec nie wskazuje żadnego
  runtime'u, więc kolejność w pliku ma znaczenie.
- **`network_mode` nie jest dziedziczone.** `SANDBOXD_NETWORK_MODE` obowiązuje
  całą usługę i każdy dostarczany plik compose ustawia je na `none`, więc wpis,
  który instaluje cokolwiek w czasie działania, potrzebuje własnej sieci.
  `needs_network` jest tą decyzją, podejmowaną raz tam, gdzie są pakiety, zamiast
  pamiętaną osobno w każdym pliku compose; pominięta, objawia się agentem,
  któremu `uv pip install` wchodzi w timeout.
- **Zniekształcony wpis zatrzymuje wdrożenie**, celowo — katalog jest walidowany
  przy imporcie, a nie przy pierwszym użyciu, bo listę wyboru z dziurą odkrywa
  użytkownik.

### Dlaczego ta wartość jest też w plikach compose { #why-the-value-is-also-in-the-compose-files }

`SANDBOXD_RUNTIMES` to **jedyny** kanał, którym usługa przyjmuje runtime'y. Plik
compose nie umie wywołać polecenia, więc wartość tam jest wygenerowaną kopią,
a jedyne pytanie warte odpowiedzi brzmi, czy może się rozjechać:
`backend/tests/test_sandbox_runtime_catalog.py` zawodzi, gdy tak się stało,
nazywając plik i mówiąc ci, żeby uruchomić `make sandbox-runtimes`.

Generowana _do_ śledzonego pliku, a nie czytana przy starcie z pliku obok,
ponieważ `docker compose up` musi działać bez wcześniejszego generowania
czegokolwiek — alternatywą jest wdrożenie po cichu biorące własną domyślną listę
dozwolonych biblioteki.

I nie jest to formularz w produkcie. `PUT /policy` zmienia pułapy i czasy życia
w czasie działania i celowo odrzuca _skład_ tej listy, wraz z `network_mode`,
`oci_runtime`, `sandbox_uid`, `work_dir` i `persist_containers`: wskazanie obrazu
jest decyzją o izolacji, a token usługi trzyma aplikacja, a nie ten, kto prowadzi
hosta. Zmiana listy to restart.

### Dwie listy w produkcie, odpowiadające na różne pytania { #two-lists-in-the-product-answering-different-questions }

Pole `Default runtime` w **dialogu połączenia** oferuje ten katalog — to, co pliki
compose dały usłudze — wypełnione, zanim jakikolwiek host został o cokolwiek
zapytany, i oznaczone, gdy któryś już odpowiedział. Pole `Runtime` w **Builderze
agenta** oferuje to, na co usługa na tym połączeniu _faktycznie_ pozwala, czytane
z niej na żywo, więc alias, który wskazuje, jest aliasem, który następne wywołanie
narzędzia przyjmie. Tam, gdzie te dwie się nie zgadzają, rację ma druga: host
mógł zostać uruchomiony z inną listą dozwolonych, a wdrożenie, które wygenerowało
własną, jest właśnie tym przypadkiem, którego nie warto zgubić.

**Dlatego host jest pytany, zanim połączenie zostanie zapisane, i dlatego usługę,
którą uruchamia `make dev`, można zapytać w ogóle bez klucza.**

Dodanie właśnie jej jest najczęstszą drogą przez ten dialog i aż do zatwierdzenia
nie wskazuje ona żadnego klucza z vaultu — więc nie było czym testować,
a nieaktualną lokalną usługę można było zarejestrować z domyślnym runtimem, który
jej pierwsze wywołanie narzędzia odrzuca.

!!! danger "Sonda bez klucza sięga po `SANDBOXD_TOKEN` tylko dla dwóch adresów"

    Tych dwóch, których używa własny plik compose tego projektu. Ten token
    uruchamia kontenery na każdym hoście, który go przyjmie, a sonda nigdy nie
    może być sposobem na wysłanie go gdzieś nowo.

Każdy inny adres jest pytany kluczem z vaultu i tylko wtedy, gdy operator naciśnie
przycisk.

## Kiedy pojawia się kontener { #when-a-container-appears }

**Przy pierwszej operacji na workspasie: narzędziu, które agent tam wywoła, albo
pliku, który ktoś załączył i który trafia do workspace'u.** Skille agenta są
zapisywane do workspace'u właśnie wtedy, tuż przed tą operacją, a nie podczas
przygotowania runu, więc tura, która nie używa sandboxa, nie otwiera sesji i nie
uruchamia kontenera. Tura, która go używa, ma skille na dysku od razu. Na liście
sesji nadal może się pojawić sandbox, którego log aktywności zawiera same zapisy:
taki, do którego załączono plik i który potem nie był używany.

## Co w nim zrobiono i gdzie żyje ten zapis { #what-was-done-in-one-and-where-that-record-lives }

**We własnej tabeli tej platformy, `sandbox_operations` — nie w usłudze.**

Usługa prowadzi własny log aktywności i jest on 200-elementowym buforem cyklicznym
w pamięci tamtego procesu. O to, co wyrzucił, nie dało się zapytać, rozmowa, nad
którą pracowano cały dzień, traciła swój poranek, a restart `sandboxd` gubił każdy
log na hoście. Nic poza tamtym procesem nigdy tych wpisów nie widziało (#1061).

Każde wywołanie workspace'u i tak przechodzi przez tę aplikację — run woła nas, my
wołamy usługę — więc to nasz zapis do zrobienia.

`RecordingWorkspace` opakowuje workspace, w którym pracuje run, i dlatego dodanie
dziewiątego narzędzia nie może zapomnieć o zapisaniu. Zapisuje to, co dotarło do
sandboksa — `read`, `write`, `ls_info`, `mkdir`, `remove` i `execute` — więc
narzędzie złożone z kilku operacji widać jako każdą z nich: `edit_file` to `read`
i `write`, a `glob` czy `grep` to `execute` polecenia `find` albo `grep`, które
uruchomiło. `exists` i `stat` są pytaniami, a nie operacjami, a log pełen ich
przykryłby zapisy, po które ktoś przyszedł.

Niesie dwa fakty, których usługa nigdy nie mogła, i są to dokładnie te dwa,
o które pyta audyt: **który agent i który run**. Oba są `SET NULL` przy usunięciu,
bo zapis tego, co się stało, musi przeżyć agenta, którego usunięto później.

!!! warning "Ścieżka, nigdy zawartość"

    `write` zapisuje ścieżkę i to, że się udało. `execute` zapisuje polecenie
    i nigdy jego wyjścia — niezerowy kod wyjścia jest zapisywany jako porażka
    z jego liczbowym statusem (`exit 2`), czyli jedynym bezpiecznym faktem
    o nieudanym poleceniu. `read` zapisuje ścieżkę i liczbę bajtów.

    Te wiersze są czytelne dla każdego, kto widzi sandbox, więc log niosący
    zawartość byłby sposobem na *czytanie* pracy agenta, a nie jej audytem — ta
    sama linia, którą rysuje usługa, narysowana tu ponownie.

    Ta jedna linijka o wyniku jest pisana przez nas, nigdy cytowana z dołu:
    komunikat powłoki *jest* wyjściem polecenia (#423).

Wiersze lądują, gdy commituje się transakcja runa, ponieważ są pisane w jego
własnej sesji, a nie po jednym połączeniu na wywołanie narzędzia. Operacje z jednej
tury pojawiają się więc razem, jakąś sekundę po jej zakończeniu.

Żywy licznik w wierszu dashboardu wciąż czyta bufor usługi dokładnie z tego
powodu: on odpowiada w trakcie tury, a zapis odpowiada tydzień później.

`GET /api/v1/sandbox-connections/operations` stronicuje go, a jego filtry zawężają
**zapytanie**: wyszukiwarka w dialogu, jego filtr operacji i przełącznik „tylko
nieudane” są żądaniami, więc pager nad trzystoma operacjami ma po czym stronicować.

## Kiedy płaci się za budowanie { #when-a-build-is-paid-for }

`prewarm` jest włączony, więc lista dozwolonych jest pobierana i budowana w tle
**w czasie startu usługi**, a nie w środku czyjegoś pierwszego żądania —
budowanie to dziesięć sekund i więcej. Obrazy są cache'owane, więc host płaci raz.

Deploy buduje je jeszcze wcześniej. `scripts/deploy.sh` uruchamia biblioteczne
`python -m pydantic_ai_backends.remote.prepare` w jednorazowym kontenerze nowego
obrazu sandboxd, zanim stara usługa zostanie zastąpiona. Wydanie, które zmienia
runtime, płaci więc za build, gdy stara usługa wciąż obsługuje ruch. Wcześniej,
18.10.2026, pierwszy czat z sandboxem po takim wydaniu czekał minuty, a każde
żądanie sesji dostawało 409, dopóki build się nie skończył. Build, który się nie
uda, jest tam ponawiany trzy razy, a przy starcie dwa. Runtime, który nadal nie
jest zbudowany, buduje się na żądanie, jak wcześniej, a log deployu go wymienia.

Gdy sesja czeka na taki build, czat mówi o tym nad polem wpisywania:
„Przygotowuję sandbox”. Otwarcie czeka na niego do dziesięciu minut, a nie 30
sekund zwykłego żądania.

Co zostaje do czekania: runtime, którego deploy nie zdołał przygotować, oraz
host, któremu wyczyszczono cache obrazów. `SANDBOXD_PERSIST_CONTAINERS: true` usuwa
wtedy większość reszty — zamknięta sesja zachowuje swój kontener, więc następna
sesja na tym workspasie startuje bez budowania i z tym, co agent zainstalował
ostatnim razem, nadal zainstalowanym.

## Izolacja, wprost { #isolation-plainly }

Co się trzyma:

- sandbox nie widzi gniazda Dockera; widzi je tylko `sandboxd`;
- żadnej sieci, chyba że runtime o nią prosi, a robią to oba dostarczane runtime'y;
- 2 CPU, 512 procesów i 64 MiB `tmpfs` pod `/tmp` na sandbox, plus
  `SANDBOXD_EXECUTE_TIMEOUT` (300 s) na każde polecenie oraz
  `SANDBOXD_MAX_READ_BYTES` (100 MiB w Compose) na każdy odczyt;
- `SANDBOXD_SANDBOX_UID: 10001` — sandbox działa jako użytkownik
  nieuprzywilejowany, a nie jako root, i każdy plik zapisany przez agenta należy
  na hoście do tego uid. **Musi to być własny uid usługi**: otwarcie sesji robi
  `chown` workspace'u na tego użytkownika, a nieuprzywilejowany `sandboxd` potrafi
  to zrobić tylko dla siebie, więc inny numer zawodzi przy pierwszej sesji, a nie
  przy starcie. Dotyczy to runtime'u, który to wdrożenie _buduje_ — gotowy obraz
  nie ma takiego konta ani virtualenva, więc agent w jego środku nie mógłby nic
  zainstalować.

Co pozostaje, powiedziane wprost, a nie tylko zasugerowane:

1. **Token usługi jest równoważny rootowi.** Patrz wyżej.
2. **Ucieczka z kontenera jest ucieczką na hosta.** Zwykły `runc`; `oci_runtime`
   może wskazać sandboksowany (`runsc` z gVisora) tam, gdzie wdrożenie chce
   takiego kompromisu.
3. **Runtime z siecią może dosięgnąć portów opublikowanych na hoście.**
   `docker-compose.yml` publikuje Postgresa i Redisa na potrzeby lokalnego
   rozwoju, z `postgres/postgres`; `docker-compose-prod.yml` nie publikuje
   żadnego z nich.

!!! warning "Zastrzeżenie dla laptopa, ale sprawdź je, zanim skopiujesz lokalny plik compose"

    `docker-compose.yml` publikuje Postgresa i Redisa z `postgres/postgres`,
    a oba dostarczane runtime'y mają sieć. Na współdzielonym hoście jest to
    osiągalne z wnętrza sandboksa; `docker-compose-prod.yml` nie publikuje żadnego
    z nich.

## Co pokazuje przeglądarka plików, a co pomija { #what-the-file-browser-shows-and-what-it-leaves-out }

**Dokumenty** (Documents, `/documents`) wypisuje to, co agent trzyma **dla człowieka**, a nie jest to ten
sam zbiór co to, co leży na wolumenie. Trzy prefiksy są pomijane w każdym
zestawieniu, które czyta człowiek — na liście wszystkich plików, w plikach
jednego folderu, w panelu rozmowy i w liczbach plików:

- `skills/` — treść skilla i jego zasoby, zapisywane na starcie każdego runa,
  który ma i skille, i workspace. Są tam potrzebne: zasób to skrypt, który
  uruchamia powłoka, a `collect_changes` porównuje te pliki do propozycji, którą
  ktoś przyjmuje. Usunięto je raz, bo zestawienie składało się głównie z nich, co
  było słuszną pretensją o niewłaściwą rzecz (#1064).
- katalog przelewowy — tam, gdzie zapisano nadmiarowe wyjście narzędzia.
- `.agenticos/` — zdarzenia zadania coding agenta i sesja, którą kontynuuje następne.

Pomijane są też foldery, które wypełnia toolchain, gdziekolwiek leżą: `.venv`,
`venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`,
`.ruff_cache`, `.tox`, `.git`, `.next` i `.cache`. Coding agent, który postawił
jedną aplikację FastAPI, wrzucił ich na stronę tysiąc, między tuzin plików, które
napisał.

Liczba plików też musi je pominąć, bo workspace raportujący cztery pliki, z których
widać jeden, to liczba, której nikt nie sprawdzi.
**Wszystkie pliki** grupują to, co zostało, według workspace'u, który je trzyma,
od najnowszych, pod rozmową, do której należą: luźne pliki i załączniki jako
wiersze, każdy folder najwyższego poziomu jako jeden wiersz z pierwszymi plikami i
link do folderu po resztę. Najnowsze pliki mają podgląd nad grupami, a wyszukiwanie
pokazuje trafienia płasko.

### Czyj to workspace i kto jeszcze go widzi { #whose-workspace-it-is-and-who-else-can-see-it }

Dwie odpowiedzi, a tabela niesie obie.

`access_label` to **zasięg** wyrażony słowami — „każdy, kto rozmawia z tym
agentem”, „ktokolwiek jest w tej rozmowie”. Nie nazywa nikogo, co jest dokładnie
tym pytaniem, które operator ma o workspace w zasięgu agenta, dzielony przez sześć
osób.

Dlatego wiersz niesie też `owner_name`: e-mail konta albo id platformowe
właściciela, który przyszedł przez kanał i nie ma tu konta. Jest rysowane jako
słowa, a nigdy jako link, bo połowa z nich nie jest kontami, do których dałoby się
linkować. I jest puste dla każdego zasięgu poza `user`, jedynym, który w ogóle
zapisuje właściciela — trzy z czterech uczciwie żadnego nie mają, a kolumna to
mówi, zamiast powtarzać zasięg.

### Plik mówi, kto go tam położył { #a-file-says-who-put-it-there }

`uploads/` to miejsce, w którym ląduje załącznik, więc ścieżka pod nim to plik
**załączony przez człowieka**, a wszystko inne jest własną pracą agenta. Jest to
oferowane jako filtr i powiedziane na kafelku.

To jedyny dostępny sygnał: host nie zapisuje autora i nie robi tego również
dokument stanu. Wynika stąd ograniczenie — agent piszący sam do `uploads/` jest
nie do odróżnienia od człowieka i nic go przed tym nie powstrzymuje.

### Wypisanie zawartości kontenera kosztuje obiegi, więc dwie rzeczy są ograniczone { #listing-a-container-costs-round-trips-so-two-things-are-bounded }

`ls` z archiwum czyta jeden katalog, więc zestawienie prosi hosta o `tree`:
jedno żądanie, drzewo przechodzone wszerz na dysku samego hosta, najwyżej na sześć
poziomów w głąb, z zatrzymaniem na 2000 wpisach — bo host trzymający
`node_modules` nie może zamienić jednego workspace'u w dziesięć tysięcy wierszy.

**Oba ograniczenia są raportowane.** Strona workspace'u mówi wprost, że to nie są
wszystkie pliki, bo drzewo, które zatrzymuje się bez uprzedzenia, ktoś przeczyta
jako wszystko, co agent trzyma.

Katalog, który nie chce odpowiedzieć, jest pomijany, a zestawienie zgłasza, że jest
niepełne. Dopiero odmowa
_korzenia_ czyni workspace nieczytelnym, bo jeden folder, któremu agent zabrał
prawa, to nie jest host, którego nikt nie potrafi odczytać.

A miniatura obrazu to `read_bytes` dla tego pliku: rozszerzenie i rozmiar są
sprawdzane we wpisie zestawienia, zanim cokolwiek zostanie pobrane, a jedno żądanie
rysuje najwyżej 24. Powyżej tego kafelek zostaje przy znaku.

Workspace _przechowywany_ nie płaci żadnego z tych kosztów — jego pliki i ich
bajty są kolumną wiersza, który zestawienie już odczytało.

Panel **Pliki** (Files) w czacie i własna lista plików workspace'u rysują kafle tak samo
jak **Wszystkie pliki** (All files): pierwsze linie zapisanego pliku tekstowego, a obraz jako
miniaturę w tym samym limicie.

### Pobieranie folderu jako zip { #downloading-a-folder-as-a-zip }

Panel **Pliki** w czacie ma **Pobierz jako .zip** dla całego workspace'u oraz
przycisk pobierania przy każdym folderze. Oba wywołują
`GET /api/v1/conversations/{id}/workspace/archive?path=<folder>` (pusty `path` to
cały workspace), autoryzowane tak samo jak `/workspace/raw`: przez odczyt
rozmowy. Osoba, której udostępniono czat, może więc pobrać jego folder, a nikt
inny nie może.

Zip zawiera to, co pokazuje panel. Prefiksy i foldery narzędzi wymienione wyżej
(`.git`, `node_modules`, `.venv`, ...) są pomijane. Lista dla zipa sięga 64
poziomów w głąb, a nie sześciu, bo repozytorium jest głębsze niż strona kafli, i
prosi host o najwyżej 100 000 wpisów, bo host listuje też ukryte foldery. Pliki
leżą pod jednym folderem głównym nazwanym jak pobierany folder.

Foldery są osobnymi wpisami, więc pusty folder, na przykład rozpakowany z
załączonego archiwum, też trafia do zipa. Pusty folder pobrany osobno to zip
zawierający tylko ten folder, a nie 404: panel go pokazuje, więc pobranie daje to,
co pokazano. Folder, którego panel nie pokazuje, to 404.

Ukośnik wsteczny,
`%` albo znak sterujący w nazwie pliku są w zipie zakodowane procentowo (`a\b`
staje się `a%5Cb`), bo program rozpakowujący na Windows czyta ukośnik wsteczny jako
separator folderów.

Całość jest wyliczana przed wysłaniem pierwszego bajtu. Folder z więcej niż
`WORKSPACE_ARCHIVE_MAX_ENTRIES` wpisami (pliki i foldery, z folderem głównym,
liczone jak w załączonym archiwum) albo większy niż `WORKSPACE_ARCHIVE_MAX_BYTES`,
albo taki, którego host nie wylistował w całości, jest odrzucany z kodem 413; zip, w
którym bez słowa brakuje plików, byłby gorszy. Potem pliki są czytane i
strumieniowane po jednym.

Plik, którego nie da się przeczytać po rozpoczęciu pobierania, jest pomijany i
wymieniony, z powodem podanym przez host, w `NOT-INCLUDED.txt` w głównym folderze
zipa (`_NOT-INCLUDED.txt`, jeśli folder ma plik o tej nazwie). To plik usunięty po
wylistowaniu albo większy niż własny limit odczytu hosta (`SANDBOXD_MAX_READ_BYTES`,
domyślnie 100 MiB w Compose). Jeśli host przestanie odpowiadać albo po wylistowaniu pliki urosną
ponad limit bajtów, strumień się zatrzymuje, a pobrany plik jest niekompletny i się
nie otworzy.

Folder na tym komputerze, w aplikacji desktopowej, nie ma takiego przycisku: on
już jest folderem na tym komputerze.

Archiwa działają też w drugą stronę: `.zip` albo `.tar.gz` załączone do czatu
jest rozpakowywane do `uploads/` — zob. [Archiwa](file-processing.md#archives).

## Podgląd aplikacji na żywo { #live-app-previews }

Agent, który buduje aplikację internetową, może pokazać ją działającą na karcie
**Podgląd (Preview)** obok czatu, a osoba może z niej tam korzystać, podczas gdy
agent dalej ją edytuje. Agent uruchamia serwer deweloperski przez `execute`, w
tle, a potem wywołuje `open_preview` z numerem portu. Karta podąża za serwerem:
zmianę, którą przeładuje serwer deweloperski, przeładowuje też podgląd.

Podgląd jest wyłączony potrójnie i wszystkie trzy warunki muszą być spełnione:

- Wdrożenie ustawia `SANDBOX_PREVIEW_BASE_URL`, witrynę z hostem wieloznacznym
  (wildcard); zob. [Konfiguracja](configuration.md#agent-workspaces).
- `sandboxd` działa z `SANDBOXD_PREVIEWS_ENABLED=true`. Domyślnie podglądy są
  tam wyłączone i `sandboxd` odrzuca każdy podgląd, dopóki to nie jest ustawione.
- Binding Sandbox agenta włącza **Podgląd aplikacji na żywo (Live app previews)**
  (`dev_server_preview`). Publikacja go odrzuca na backendzie `state` i na
  wdrożeniu bez tego ustawienia.

!!! warning "Usługa sandboksa też musi obsługiwać podglądy"

    Przekaźnik podglądu to funkcja `sandboxd`, a `sandboxd` dostarczany z tym
    wydaniem jeszcze jej nie ma. Dopóki jej nie ma, `open_preview` mówi agentowi,
    że podglądy nie są dostępne w tej usłudze sandboksa, a agent mówi osobie, jak
    zamiast tego uruchomić aplikację. Połączenia Daytona, E2B i boxd nie są
    obsługiwane.

**Gdzie podgląd działa.** Tylko w czacie webowym, w rozmowie, która ma własny
kontener: workspace `service` o zakresie `conversation`, poza projektem, nie
izolowany run. W każdym innym miejscu agent dostaje informację, że podglądy są
pokazywane tylko w czacie webowym. Na sandbox rozmowy przypada jeden otwarty
podgląd. Otwarcie kolejnego zastępuje pierwszy, gdy `sandboxd` przyjmie nowy
port; port, którego nie obsługuje, zostawia otwarty podgląd bez zmian, a agent
dowiaduje się, które porty są obsługiwane. Podgląd pozostaje otwarty przez
`SANDBOX_PREVIEW_TTL_SECONDS`, domyślnie godzinę, i kończy się wcześniej, gdy
sandbox się zatrzyma lub zostanie uśpiony albo ktoś zamknie podgląd z karty.
Serwer deweloperski, który przestał nasłuchiwać, jest pokazywany jako błąd, a
karta znowu pokazuje aplikację, gdy serwer odpowie na swoim porcie.

**Kto go widzi.** Osoby, które mogą wykonać turę w tej rozmowie, zalogowane do
konsoli. Karta nigdy nie trzyma sesji konsoli: dostaje link ważny przez minutę,
który host podglądu wymienia na własne cookie, ważne tylko na tym jednym hoście.
Każde żądanie z tym cookie sprawdza ponownie, czy osoba nadal jest członkiem z
aktywnym logowaniem i nadal ma dostęp do rozmowy oraz czy podgląd jest nadal
otwarty. Pozytywny wynik sprawdzenia jest używany ponownie przez pięć sekund, bo
pierwsze ładowanie serwera deweloperskiego to setki żądań. Żądanie, które
nadal trwa, jest sprawdzane ponownie co 30 sekund: takie, które czeka na
powolną pierwszą kompilację, odpowiedź, która nadal płynie, na przykład
strumień zdarzeń, i otwarty WebSocket. Utrata dostępu, zanim aplikacja
odpowie, pokazuje stronę z komunikatem; później odpowiedź zostaje przerwana.
Klucz API nie może otworzyć podglądu, a sesja impersonacji nie może go
otworzyć, wyświetlić na liście ani zamknąć.

**Co aplikacja dostaje, a czego nie.** Każdy podgląd ma własny host w witrynie
podglądów, a ta witryna leży w domenie rejestrowalnej innej niż domena konsoli,
więc żadne cookie konsoli nie trafia do podglądu. Własne cookie logowania
podglądu jest ważne tylko na jego jednym hoście. Podglądy dzielą jednak jedną
witrynę: skrypt strony może ustawić cookie dla całej witryny podglądów, a inne
podglądy je wtedy dostają, więc aplikacja nie powinna trzymać sekretów w
cookies.

Zanim żądanie dotrze do serwera deweloperskiego, API wyjmuje z `Cookie` własne
cookie, więc aplikacja dostaje z powrotem tylko cookies, które sama ustawiła.
Usuwa `Authorization`, nagłówek klucza API i wszystko, co jest adresowane do
`sandboxd`, a `Origin` wysyła jako `http://localhost:<port>`, adres, który
aplikacja dostaje jako swój host, więc framework porównujący te dwa przyjmie
wysłany formularz. WebSocket dostaje te same cookies i ten sam `Origin`.

API odrzuca żądanie lub WebSocket rozpoczęte przez stronę innej witryny. Strona,
która nie wysyła referera, wysyła ze swoimi formularzami `Origin: null`;
nagłówek przeglądarki `Sec-Fetch-Site`, którego żadna strona nie może ustawić,
odróżnia formularze samego podglądu, które przechodzą, od formularzy innej
witryny.

Z odpowiedzi usuwa cookies ustawione dla szerszej domeny, odrzuca
przekierowanie do innej witryny, oznacza odpowiedź jako `private` i usuwa
nagłówki pamięci podręcznej przeznaczone tylko dla CDN, takie jak
`CDN-Cache-Control` i `Surrogate-Control`, więc współdzielona pamięć podręczna
niczego z niej nie przechowuje. Aplikację może osadzić w ramce tylko konsola.

**Limity.** Treść żądania lub wiadomość WebSocket ma najwyżej 8 MiB, a nagłówki
żądania 16 KiB. Jeden proces API przekazuje naraz 16 żądań i WebSocketów
jednego podglądu; kolejne czekają na swoją kolej do 15 sekund, a potem dostają
429 z `Retry-After` albo zamknięcie WebSocketu z kodem 1013. Gdy treść żądania
zostanie wysłana, aplikacja ma 120 sekund, żeby zacząć odpowiedź. Odpowiedź lub
upload, który się urwie, jest przerywany, a nie kończony, więc żadna strona nie
weźmie połowy pliku za cały.

## Jak długo cokolwiek przeżywa { #how-long-anything-survives }

Pliki żyją na hoście, pod `{SANDBOXD_WORKSPACE_ROOT}/{session_id}/workspace` —
`/tmp/agenticos-sandbox-workspaces` lokalnie,
`/var/lib/agenticos/sandbox-workspaces` na serwerze deweloperskim i na produkcji.
Ten bind mount jest też tym, co umożliwia panel Files w produkcie: odczyt
workspace'u nigdy nie uruchamia kontenera.

|                         | Ustawienie                                | Co się dzieje                                                                                                 |
| ----------------------- | ----------------------------------------- | ------------------------------------------------------------------------------------------------------------- |
| Bezczynna sesja         | `SANDBOXD_IDLE_TIMEOUT` 1800 s            | Kontener jest zamykany i sprzątany. **Pliki zostają**                                                         |
| Zatrzymany kontener     | `SANDBOXD_CONTAINER_TTL` 86400 s          | To, co zainstalowała sesja — build, wheele, `node_modules` — jest odzyskiwane. Workspace pozostaje nietknięty |
| Katalog workspace'u     | `SANDBOXD_WORKSPACE_TTL` **nieustawione** | Trzymany **bezterminowo**                                                                                     |
| Zapis tego, co zrobiono | `OPERATION_RETENTION_DAYS` 30             | Codzienny `sandbox-log-sweep` kasuje te wiersze. Pliki pozostają nietknięte                                   |

Ostatni wiersz to domyślna wartość biblioteki i jest celowa — notatki i skrypty są
tą pracą, a użytkownik agenta oczekuje ich w przyszłym tygodniu.

!!! info "Zużycie dysku tylko rośnie"

    Nic nie sprząta workspace'u, którego rozmowy nikt już nie otworzy. Ustaw
    `SANDBOXD_WORKSPACE_TTL` na to, co mówi twoja polityka retencji, a pliki
    starsze niż ona znikną.

`/tmp` jest czyszczone przez restart na laptopie; `/var/lib` nie.

Usunięcie rozmowy czyści jej workspace poprzez produkt, więc rzecz dotyczy tego,
czego nikt nie usuwa, a nie tego, co ludzie robią.

To czyszczenie nie zależy od tego, czy dostawca akurat odpowiada. Usunięcie w tej
samej transakcji zapisuje nagrobek dla każdego zdalnego sandboxa, a destroy usuwa
nagrobek, gdy dostawca je potwierdzi. Gdy host sandboxa leży, klucz Daytony
zostanie odrzucony albo worker zrestartuje się w międzyczasie, sweep workera
`sandbox-destroy-retry` próbuje ponownie. Przerwa podwaja się za każdym razem, od
2 minut do 6 godzin, aż destroy się uda. Sandbox Daytony nie ma za sobą TTL, więc
tylko to go kończy.

Połączenie wyłączone dalej ma swoje sandboxy usuwane, bo wyłączenie wstrzymuje
nową pracę, a nie rachunek. Połączenia, na którym zostały tombstone'y, nie da się
usunąć: zniknęłyby razem z nim, a to jedyny zapis tego, co nadal działa u
dostawcy. Gdy sweep nie ma szans się udać, bo poświadczenie połączenia zostało
usunięte albo unieważnione, usuń sandboxy w konsoli dostawcy. Potem usuń
połączenie jeszcze raz i potwierdź, że to zrobiono: tombstone'y zostaną
zapomniane, a ich liczba trafi do logu audytu.

## Poza sandboxd { #beyond-sandboxd }

Jeszcze dwa miejsca, gdzie mogą działać narzędzia sandboksa runa - z tymi samymi
narzędziami i bez niczego z powyższej izolacji.

**Połączenie E2B.** Połączenie sandboksa rodzaju `e2b` uruchamia sandboksy na
własnym koncie [E2B](https://e2b.dev) organizacji: jego klucz API to sekret
połączenia w vault, a domyślny runtime połączenia nazywa szablon E2B - puste dla
domyślnego szablonu E2B, `desktop` dla szablonu, którym steruje computer use.
Każde utworzenie, podłączenie i zniszczenie odbywa się tym kluczem, nigdy
`E2B_API_KEY`, który akurat ma proces wdrożenia, więc sandboksy każdej organizacji
działają i są rozliczane na jej własnym koncie. Sandbox jest na koniec swojej
godziny wstrzymywany, a nie zabijany, więc workspace o dłuższym zakresie zachowuje
pliki, a sweep niszczenia kończy go tak jak sandbox Daytona.

**Połączenie OpenSandbox.** Wybierz `opensandbox` w **Ustawienia → Sandboksy → Połączenia**, wpisz adres serwera dostępny z backendu, wybierz jego klucz API z sejfu, [zapisany dla tego adresu](secrets.md#where-a-key-may-be-sent), i podaj obraz, np. `python:3.12-slim`. Obraz wymaga powłoki POSIX i podstawowych narzędzi plików. Serwer jest utrzymywany osobno; obsługiwane są wdrożenia Docker i Kubernetes. Zobacz [konfigurację serwera OpenSandbox](https://open-sandbox.ai/getting-started/configuration). Użyj server/execd `release-1.2.0` lub późniejszej zgodnej wersji; execd musi mieć co najmniej 1.1.1 dla wyników poleceń. AgenticOS używa SDK 1.2 bez ponawiania poleceń i tworzenia.

Przycisk **Testuj serwer i obraz** tworzy tymczasowy sandbox, sprawdza powłokę i usuwa go. Jawny test może pobrać obraz i zużyć zasoby; otwarcie formularza niczego nie tworzy. Opublikuj agenta z dotychczasową zdolnością sandboxa na tym połączeniu; narzędzia plików, powłoki i zakresy współdzielenia działają jak wcześniej. Domyślny obraz połączenia może mieć 512 znaków; opcjonalne nadpisanie runtime agenta nadal ma limit 64.

Opcjonalny **Secure Access** wymaga bramy ingress OpenSandbox na Kubernetes. Docker odrzuca ten tryb. Ustawienie dotyczy nowych przestrzeni; jego zmiana nie odtwarza istniejących plików. Zresetuj lub przenieś przestrzeń jawnie, aby zmienić tryb. AgenticOS zawsze używa uwierzytelnionego proxy serwera API. Chroni to dostęp do endpointów, nie izolację procesów ani ruch wychodzący. Klucz API kontroluje wszystkie sandboxy tego serwera: osobne połączenia AgenticOS nie zapewniają odrębnych kluczy serwera ani izolacji wykonania organizacji. Operator izoluje serwer, socket Dockera, obciążenia i sieci; zastosuj osobne serwery, gdy wspólny serwer wykracza poza granicę zaufania. API powinno być w sieci prywatnej lub za uwierzytelnionym TLS; nie udostępniaj endpointów sandboxów publicznie.

Kolejna tura łączy się z zapisaną przestrzenią. Brak lub niedostępność powoduje odmowę; identyfikator pozostaje, zamiast cichego tworzenia pustych plików. Reset wykonuj jawnie po odzyskaniu potrzebnych plików. Zamknięcie tury zwalnia klientów HTTP, a przestrzeń żyje zgodnie ze swoim zakresem; jawne sprzątanie korzysta z trwałej kolejki usuwania. Zachowaj połączenie i klucz do zakończenia oczekujących usunięć. AgenticOS nie wylicza wszystkich sandboxów serwera; panele sesji i limitów sandboxd nie opisują tego dostawcy.

Walidacja objęła cykl życia na Dockerze, trwałość plików, ponowne połączenie, odmowę brakującej przestrzeni i sprzątanie na server/execd 1.2.0.

Lokalna walidacja OpenShift 5.0.0 objęła również Kubernetes BatchSandbox, Secure Access, próbę powłoki i trwałość plików na server/controller/execd/gateway 1.2.1. Usuwanie rozmowy wymaga poprawki kolejności sprzątania opisanej w [przewodniku Kubernetes](kubernetes.md#oidc-and-sandbox-configuration); wydana wersja 1.80.0 zostawia zdalne workspace. Narzędzia agenta odczytują i zapisują pliki, ale API archiwum workspace konsoli nie przegląda ani nie pobiera plików OpenSandbox.

 Cofnięcie migracji `0317_opensandbox_connections.py` jest odrzucane, dopóki istnieją połączenia OpenSandbox lub nazwy runtime dłuższe niż 64 znaki.

**Połączenie boxd.** Połączenie sandboksa rodzaju `boxd` uruchamia każdą
przestrzeń roboczą we własnej maszynie [boxd](https://boxd.sh/?ref=agenticos),
maszynie wirtualnej z Linuksem i własnym dyskiem, na własnym koncie boxd
organizacji. Utwórz klucz API dla organizacji boxd, zapisz go w sejfie i wybierz
`boxd` w **Ustawienia → Sandboksy → Połączenia**. Domyślne środowisko połączenia
wskazuje snapshot boxd, z którego startują nowe maszyny; puste oznacza domyślny
obraz boxd. Każde utworzenie, podłączenie i usunięcie odbywa się tym kluczem,
nigdy kluczem `BOXD_API_KEY` z procesu wdrożenia ani poświadczeniem maszyny boxd,
w której działa samo wdrożenie, więc maszyny każdej organizacji działają i są
rozliczane w jej własnej organizacji boxd.

Każda maszyna powstaje jako izolowana: nie ma drogi do innych maszyn boxd
organizacji i nie przechowuje żadnego poświadczenia boxd. AgenticOS odmawia
podłączenia się do maszyny, która nie jest izolowana, i jej usunięcia, więc
zmieniony identyfikator nie skieruje agenta na inną maszynę. Maszyny mają nazwy
`agenticos-` z losowym sufiksem. Domyślny snapshot zapisz z maszyny, która nie
należy do żadnej nazwanej sieci boxd: maszyna utworzona ze snapshotu zachowuje
sieci maszyny, z której go zapisano, a AgenticOS odrzuca maszynę w sieci, więc
każda tura na tym połączeniu kończy się błędem.

Maszyna zachowuje pliki między turami; gdy jest bezczynna, ustawienia
organizacji boxd usypiają ją lub hibernują, a następne polecenie ją budzi.
Kolejna tura łączy się z zapisaną maszyną. Tak jak w OpenSandbox brakująca
maszyna jest odrzucana, a jej identyfikator zostaje, zamiast zastąpienia go pustą
maszyną; zatrzymana maszyna jest uruchamiana ponownie. Maszyna przestrzeni o
zakresie `run` jest usuwana po zakończeniu przebiegu, a usunięcie rozmowy usuwa
jej maszynę przez opisaną wyżej kolejkę usuwania.

Pulpit sandboksa dla obsługi komputera nie jest dostępny na tym połączeniu,
ponieważ jego środowisko wskazuje snapshot, a nie środowisko `desktop`. Narzędzia
agenta czytają i zapisują pliki; panel Pliki w konsoli i panele sesji sandboxd
nie opisują tego dostawcy.

**Własny komputer osoby.** W [aplikacji desktopowej](desktop.md#work-on-this-computer)
czat może pracować w folderze na komputerze, na którym działa. Narzędzia sięgają
go przez połączenie aplikacji z serwerem, a to aplikacja - nie ten serwer -
odrzuca każdy folder i tryb, którego osoba nie przyznała; zapisy działają pod
Seatbelt na macOS albo bubblewrap na Linuksie. Tylko własne czaty osoby i
triggery działające jako ich twórca sięgają jej komputera; run czeka do dziesięciu
minut, aż się połączy. Nic z tego nie jest tu trzymane: nie ma wiersza workspace'u
ani sesji do sprzątania.

## Podsumowanie { #recap }

- Kontener API **nie trzyma gniazda Dockera**. Trzyma je `sandboxd`, a sandbox
  jest jego rodzeństwem, a nie kontenerem w jego środku.
- **Klucz sesji** zawiera w sobie zasięg, organizację, rodzaj backendu i host —
  czyli dokładnie to, co decyduje, kto dzieli kontener.
- **Dostarczane są dwa runtime'y**, `workbench` i `desktop`, a model jest
  informowany o tym, co jest w tym, na którym działa, składanym z tego samego
  katalogu, który go zbudował.

- **Nowy agent zaczyna na workspace'ie, który jego organizacja może
  opublikować**: kontenerowym tam, gdzie połączenie istnieje albo da się je
  założyć, a w przeciwnym razie na `state`.
- **Dostarczany jest jeden runtime**, `workbench`, a model jest informowany o tym,
  co w nim jest, składanym z tego samego katalogu, który go zbudował.
- Zapis tego, co zrobił agent, żyje w **tabeli tej platformy**, trzyma ścieżkę,
  a nigdy zawartości, i przeżywa agenta.
- **Pliki są trzymane bezterminowo**, chyba że ustawisz `SANDBOXD_WORKSPACE_TTL`.
  Zużycie dysku tylko rośnie.
- **E2B i własny komputer osoby** to też sandboksy: jeden na własnym kluczu
  organizacji, drugi trzymany tego, co osoba na nim przyznała.

Backend `state` wlicza do limitu przechowywania swoje pliki, katalogi i skrót SHA-256 zapisany dla każdego pliku, również przy końcowym scalaniu równoległych zmian. Obniżenie limitu poniżej rozmiaru istniejącego dokumentu nadal pozwala go zmniejszać.

Jeśli osobno zaakceptowane dokumenty nie mieszczą się razem, wspólny dokument pozostaje bez zmian, a późniejszy zapis trafia do kopii odzyskiwania w **Dokumenty**. Run zapisuje błąd z identyfikatorem kopii; operacja na projekcie zwraca konflikt zamiast sukcesu. Kopie projektów wymagają uprawnień do przeglądania i używania projektu. Klucz obcy usuwa kopię wraz ze źródłem, także przy równoczesnym usuwaniu danych.

Instrukcje workbench wyjaśniają agentom, że polecenia działają w POSIX `/bin/sh`, a nie w Bashu. Na przykład `mkdir -p sources inbox notes` tworzy trzy foldery; ta powłoka nie rozwija `{sources,inbox,notes}`. Aktywny wykonawca zachowuje własny katalog roboczy. Przy dostępie na żywo `PROJECT_DIR` wskazuje `/project/<UUID dzierżawy>`; używaj tej ścieżki dla wspólnych plików projektu. Katalog domowy (`~`) jest poza nimi. Każde polecenie uruchamia nowy proces, więc zmienne powłoki i zmiany katalogu nie przechodzą do kolejnego wywołania. Agent ma sprawdzać błędy i pliki przed zgłoszeniem powodzenia.

## Czas życia przeglądarki i pulpitu w rozmowie { #conversation-environments }

Uprawniony obserwator przeglądarki dopasowuje bezczynną stronę do faktycznej szerokości, wysokości i gęstości pikseli panelu. Każde dopasowanie chroni krótka, wyłączna dzierżawa sterownika fizycznego; nie przyznaje ona prawa do wpisywania danych ani nie przedłuża czasu bezczynności. Gdy steruje agent lub inny obserwator, dopasowanie czeka na potwierdzony stan bezczynności; obraz zachowuje w tym czasie proporcje. Fizyczny ekran pulpitu nie jest skalowany zdalnie. Pasek narzędzi wskazuje, kto steruje, i pokazuje tekstowe przyciski przejęcia oraz oddania kontroli.

`browser_use` i `computer_use` konfigurują `session_lifetime` (`run` lub `conversation`) oraz `session_idle_seconds` (60–86400). Brak pól w istniejącym bindingu zachowuje `run`; publikacja starej specyfikacji nie włącza ukrytego dłuższego naliczania. Nowe bindingi w konsoli jawnie wybierają `conversation` i 900 sekund; autor może to zmienić. `CONVERSATION_ENVIRONMENT_MAX_IDLE_SECONDS` ogranicza efektywny czas bezczynności widoczny w panelu. `CONVERSATION_ENVIRONMENTS_PER_USER` ogranicza liczbę środowisk osoby, wliczając znane zasoby czekające na sprzątanie.

Retencja dotyczy zwykłego uwierzytelnionego prywatnego czatu webowego. API, kanały, evale i sparowane urządzenia zachowują dotychczasowy kontrakt. Zasób nie startuje przed jawnym **Open** lub pierwszym faktycznym użyciem narzędzia. Ręcznie przygotowane środowisko jest przejmowane po sprawdzeniu aktualnego właściciela, członkostwa, prawa do uruchamiania agenta i połączenia. Prawo zapisu we współdzielonym czacie nie daje dostępu do cudzej prywatnej przeglądarki. Zmiana samych instrukcji może zachować dokładnie ten sam zasób niezmienionego bindingu; zmiana połączenia, klucza, generacji projektu lub celu wykonania wymaga nowego środowiska. Pulpit projektu korzysta z wybranego uprawnionego executora i rzeczywistego katalogu, bez fikcyjnego runu ani wygasłej dzierżawy plików projektu.

Każda żywa zdalna przeglądarka ma stale podłączonego właściciela CDP egzekwującego politykę żądań, również po odłączeniu wszystkich paneli i obserwatorów agenta. Izolowany kontekst używa Chromium `disposeOnDetach`: utrata procesu API/workera lub połączenia właściciela kończy przeglądarkę, zamiast pozostawiać JavaScript bez ochrony ruchu wychodzącego. Po restarcie oryginalna karta jest pokazywana jako wygasła; nie powstaje zastępstwo z zapisanego URL lub cookies. Ponowne użycie pulpitu sprawdza oryginalną referencję dostawcy i katalog. Osobny pulpit E2B nadal jest osobnym ekranem, a nie deklaracją wspólnego workspace powłoki.

Dzierżawy fizycznego sterowania serializują wejście człowieka i agenta, także dla prywatnych podglądów tego samego executora lub zdalnego komputera. Heartbeaty chronią aktywną pracę; utrata uprawnień lub tokenu blokuje kolejne komendy. Jawne End unieważnia dostęp przed trwałym zadaniem sprzątania. Okresowe kontrole i zadania zachowują zaszyfrowane uchwyty po usunięciu obiektów nadrzędnych i ponawiają nieudane usuwanie. Przed cofnięciem `0376_conversation_environments.py` zakończ środowiska i opróżnij kolejkę sprzątania; migracja odmawia porzucenia żywego rejestru zasobów.

Konteksty przeglądarki są izolowane dla właściciela i rozmowy. Pulpit ma zakres skonfigurowanego workspace lub projektu: executor o zakresie agenta albo inny współdzielony executor ma wspólny fizyczny interfejs. Dzierżawa serializuje sterowanie, ale nie zmienia wspólnego pulpitu w prywatny. Menu dostępne tylko właścicielowi ogranicza podłączenie podglądu czatu, a nie widoczność ekranu celowo współdzielonego executora.

Przejęcie sterowania, faktyczne ręczne wejście i oddanie sterowania są aktywnością. Bierny podgląd i heartbeaty ręcznego sterowania nie przesuwają terminu bezczynności; aktywny sterujący agent chroni trwającą pracę. Starsze przeglądanie w trybie run bez ręcznie przygotowanej karty zachowuje dotychczasową przeglądarkę na turę i checkpoint adresów/cookies. Ręcznie przygotowana karta run zachowuje natomiast dokładnie swój żywy DOM do zakończenia runu, który jej używa.

Pulpit zachowywany w sandboxie wymaga kontenerowego executora o zakresie konwersacji, użytkownika, agenta lub projektu. Istniejące pulpity o czasie życia jednego uruchomienia, korzystające z efemerycznych executorów run/channel, zachowują dotychczasową fabrykę uruchomienia i nie mogą być otwierane ręcznie między uruchomieniami. End i wygaśnięcie bezczynności zamykają własny widok oraz sesję sterowania; nie niszczą współdzielonego daemona ani kontenera workspace, których cykl życia zależy od osobnej konfiguracji. Własne konteksty przeglądarki i oddzielne pulpity E2B są usuwane.

Prywatny pulpit Docker może zachować własną [ścieżkę do plików projektu](projects.pl.md#what-an-agent-gets-in-a-project)
po zakończeniu pracy agenta. Polecenie w środowisku agenta może przygotować pulpit.
Narzędzia do obsługi plików projektu działają bez otwierania pulpitu. Dostęp do plików
nie wydłuża czasu bezczynności. Zamknięcie sesji pulpitu cofa dostęp do ścieżki.

## Stan po uśpieniu przeglądarki i pulpitu { #state-after-browser-and-desktop-sleep }

Compose tworzy dla każdego projektu osobną sieć zarządzanych przeglądarek: `${COMPOSE_PROJECT_NAME}_browser_sessions`. `AGENTICOS_BROWSER_NETWORK` zmienia tę nazwę zarówno w deklaracji sieci, jak i w runtime sandboxd. Używaj osobnej sieci dla każdej instalacji.

Przed cofnięciem `0387_private_browser_profiles.py` usuń zapisane profile przeglądarek przez aplikację i poczekaj na zakończenie zadań usuwających ich dane z hostów. Migracja odmawia cofnięcia, dopóki istnieje jakikolwiek wpis profilu, także oczekujący na zdalne usunięcie.

Trwałość wymaga włączenia `SANDBOXD_PERSIST_BROWSER_PROFILES` w sandboxd i trwałego `SANDBOXD_WORKSPACE_ROOT`. Dostarczone pliki compose włączają tę flagę; AgenticOS nadal wymaga `BROWSER_SANDBOX_ENABLED`. Tryby trwałe wymagają jednego procesu sandboxd zarządzającego danym katalogiem roboczym.

Zarządzana przeglądarka zachowuje prywatny, zaszyfrowany profil Chromium po uśpieniu GUI: cookies, local storage i IndexedDB. Klucz szyfrowania jest zapieczętowany w osobistym zakresie Vault. Zakres user pozostaje osobny dla osoby **i agenta**, tak jak pliki executora; nie oznacza jednej wspólnej przeglądarki dla wszystkich agentów. Tożsamość logiczna wynika z zakresu executora: rozmowy, użytkownika lub agenta, z dodatkowym podziałem według osoby i połączenia. Bez capability Sandbox domyślnym zakresem jest rozmowa. Zakresy run/channel oraz współdzielone projekty i rozmowy udostępnione do edycji używają profili tymczasowych bez osobistych zapisanych logowań.

Odczyt wygasłego celu nie budzi przeglądarki. Otwórz środowisko jawnie, aby uruchomić nową generację z zapisanego profilu. Nie zakładaj, że niezapisane formularze, pamięć JavaScript lub uruchomione procesy przetrwają uśpienie GUI. Zakończenie środowiska jednej rozmowy zamyka jej zakładki; inna rozmowa używająca tego samego prywatnego profilu pozostaje dostępna. Zamknięcie panelu jedynie odłącza podgląd.

Wcześniej jawnie zapamiętane logowania zasilają wyłącznie pierwszy nowy pusty profil prywatny. Kolejne uruchomienia zachowują bieżący stan wylogowania zamiast ponownie importować stare cookies logowania. Jeżeli pierwsze przygotowanie nie powiedzie się przed importem, zaloguj się ręcznie przy ponowieniu. Usunięcie zapamiętanego logowania unieważnia wszystkie Twoje zarządzane profile w tej organizacji, aby stare archiwum go nie odtworzyło. Potwierdzenia sprzątania przetrwają usunięcie właściciela i awarie providera do czasu skutecznego usunięcia zdalnych danych.

Dla runtime pulpitu `SANDBOXD_PERSIST_DESKTOP_HOME=true` zachowuje HOME i ustawienia aplikacji niezależnie od `/workspace`. Katalog runtime określa zapisywalny `home_path`; dostarczony pulpit używa `/home/agent`. Dane podlegają istniejącemu zakresowi współdzielenia executora: pulpit agenta lub projektu jest współdzielony wraz z ustawieniami aplikacji. Pliki projektu zachowują oddzielną autoryzację i montowanie.

HOME pulpitu pozostaje poza przestrzenią Files i jej pobieranymi archiwami, więc konfiguracja aplikacji nie jest automatycznie publikowana jako plik agenta.

Zarządzana przeglądarka i pulpit mogą działać na zdalnym hoście sandboxd. Zarejestruj URL usługi i token z Vault w Połączenia → Sandboxy. Oba używają wybranego połączenia usługi Sandbox agenta; bez niego przeglądarka korzysta z domyślnego hosta organizacji. Wykrywanie lokalnej usługi jest opcjonalnym ułatwieniem konfiguracji.

Builder odczytuje uwierzytelnioną politykę wybranego hosta bez tworzenia kontenera. Rozróżnia niedostępny host od brakującego runtime przeglądarki lub pulpitu. Dostępny runtime można uruchomić na żądanie; nie oznacza to działającego GUI. Zarządzany tryb Built in nie wymaga URL DevTools ani osobnego klucza przeglądarki. Własny zatwierdzony endpoint CDP pozostaje edytowalny w ustawieniach zaawansowanych i wybiera dotychczasową ścieżkę przeglądarki.

### Testowanie nieopublikowanego buildu lokalnego { #testing-an-unpublished-local-build }

Zbuduj wheel SDK w jego repozytorium poleceniem `uv build --wheel`. Ustaw `BACKEND_WHEEL` na jego bezwzględną ścieżkę, a `SDK_CHECKOUT` na repozytorium SDK. Poniższe polecenia uruchom z `backend/` AgenticOS po zwykłej synchronizacji zależności. Oddzielne środowisko sandboxd instaluje z lockfile SDK dodatki `server` i `docker`, w tym szyfrowanie profili przez `cryptography`. W obu środowiskach nałóż dokładnie ten wheel z `--no-deps`: instalacja nie może ponownie rozwiązywać ani aktualizować zależności Pydantic AI aplikacji. Zachowaj istniejące ustawienia i poświadczenia sandboxd w jego środowisku.

```bash
uv pip install --python .venv/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
UV_PROJECT_ENVIRONMENT=/tmp/agenticos-local-sandboxd \
  uv sync --project "$SDK_CHECKOUT" --locked --no-dev --extra server --extra docker
uv pip install --python /tmp/agenticos-local-sandboxd/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
/tmp/agenticos-local-sandboxd/bin/python -c "import cryptography, docker; print(cryptography.__version__)"
/tmp/agenticos-local-sandboxd/bin/python -m pydantic_ai_backends.remote.server
```

Uruchamiaj API i worker dotychczasowymi poleceniami przez `.venv/bin/python` albo ustaw `UV_NO_SYNC=1` dla `uv run`. Zwykła synchronizacja przywraca opublikowaną zależność z `uv.lock` (obecnie 0.2.40), zastępując lokalny build. Nie wpisuj nieopublikowanej wersji do lockfile. Po instalacji tego samego wheel uruchom ponownie sandboxd interpreterem jego środowiska; nie uruchamiaj dwóch trwałych serwerów z jednym katalogiem roboczym.
