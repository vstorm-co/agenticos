---
source_sha: "ea667d967168"
---

# Konfiguracja źródeł synchronizacji { #configure-sync-sources }

Źródła synchronizacji samodzielnie pobierają dokumenty z usług zewnętrznych
(Google Drive, S3/MinIO, publiczna strona internetowa, repozytorium Git, witryna
SharePoint, OneDrive albo foldery Dropbox) do kolekcji wiedzy. Każde źródło przechowuje typ connectora, kolekcję docelową, ustawienia właściwe dla
connectora, tryb synchronizacji, opcjonalny harmonogram oraz id
[sekretu w vault](../secrets.md), który je uwierzytelnia - strona internetowa
żadnego nie potrzebuje.

Gdy synchronizacja się uruchamia, connector wypisuje zdalne pliki, pobiera je do
katalogu tymczasowego i przepuszcza przez standardowy potok przetwarzania
(parsowanie, dzielenie na fragmenty, embedowanie, zapis). Gdy lista jest
kompletna, dokumenty, które źródło wprowadziło wcześniej, a których już nie
wypisuje, zostają usunięte. Wpis `SyncLog` odnotowuje wynik każdej operacji
synchronizacji.

### Architektura w skrócie { #architecture-at-a-glance }

| Komponent | Lokalizacja | Rola |
|-----------|----------|------|
| `BaseSyncConnector` | `app/services/rag/connectors/__init__.py` | Abstrakcyjna baza wszystkich connectorów |
| `RemoteFile` | `app/services/rag/connectors/__init__.py` | Model Pydantic opisujący zdalny plik |
| `CONNECTOR_REGISTRY` | `app/services/rag/connectors/__init__.py` | Mapuje nazwy typów connectorów na klasy |
| `SyncSource` (model DB) | `app/db/models/sync_source.py` | Utrwala konfiguracje źródeł |
| `SyncLog` (model DB) | `app/db/models/sync_log.py` | Śledzi poszczególne operacje synchronizacji |
| `SyncSourceService` | `app/services/sync_source.py` | Logika biznesowa CRUD i wyzwalania |
| Komendy CLI dla RAG | `app/commands/rag.py` | Interfejs CLI do zarządzania źródłami |
| Trasy API dla RAG | `app/api/routes/v1/rag.py` | REST API do zarządzania źródłami |

## Szybki start -- CLI { #quick-start-cli }

### Wypisz dostępne typy connectorów { #list-available-connector-types }

```bash
# Shows all registered connectors (e.g. gdrive, s3, git, sharepoint)
uv run agenticos cmd rag-sources
```

### Dodaj źródło Google Drive -- synchronizacja co 2 godziny { #add-a-google-drive-source-sync-every-2-hours }

```bash
uv run agenticos cmd rag-source-add \
  --name "Legal docs" \
  --type gdrive \
  --org 0c8f2b1e-... \
  --collection legal \
  --config '{"folder_id": "1abc123def", "include_subfolders": true}' \
  --sync-mode new_only \
  --schedule 120
```

### Dodaj źródło S3 -- tylko synchronizacja ręczna { #add-an-s3-source-manual-sync-only }

```bash
uv run agenticos cmd rag-source-add \
  --name "Marketing" \
  --type s3 \
  --org 0c8f2b1e-... \
  --collection marketing \
  --config '{"bucket": "my-docs", "prefix": "marketing/"}' \
  --sync-mode full \
  --schedule 0
```

### Dodaj źródło Git -- dokumentacja repozytorium, co noc { #add-a-git-source-a-repositorys-docs-nightly }

```bash
uv run agenticos cmd rag-source-add \
  --name "Handbook" \
  --type git \
  --org 0c8f2b1e-... \
  --collection handbook \
  --config '{"repository_url": "https://github.com/acme/handbook.git", "branch": "main", "path_prefix": "docs"}' \
  --sync-mode new_only \
  --schedule 1440
```

Następnie wybierz jego token dostępu jako poświadczenie źródła w interfejsie albo
wyślij `secret_id` metodą `PATCH` — zobacz
[Konfiguracja repozytorium Git](#git-repository-setup).

### Dodaj źródło SharePoint -- jeden folder biblioteki, co 6 godzin { #add-a-sharepoint-source-one-library-folder-every-6-hours }

```bash
uv run agenticos cmd rag-source-add \
  --name "HR policies" \
  --type sharepoint \
  --org 0c8f2b1e-... \
  --collection hr \
  --secret-id <vault-secret-id> \
  --config '{"site_url": "https://contoso.sharepoint.com/sites/HR", "folder_path": "Policies"}' \
  --sync-mode new_only \
  --schedule 360
```

`--secret-id` to aplikacja Microsoft Entra w vault organizacji — zobacz
[Konfiguracja SharePoint i OneDrive](#sharepoint-and-onedrive-setup).

### Dodaj źródło Dropbox -- dwa foldery, co 2 godziny { #add-a-dropbox-source-two-folders-every-2-hours }

```bash
uv run agenticos cmd rag-source-add \
  --name "Handbook" \
  --type dropbox \
  --org 0c8f2b1e-... \
  --collection handbook \
  --secret-id <vault-secret-id> \
  --config '{"folders": ["/Handbook", "/Policies"], "space": "personal"}' \
  --sync-mode new_only \
  --schedule 120
```

`--secret-id` to poświadczenie aplikacji Dropbox w vault organizacji — zobacz
[Konfiguracja Dropboxa](#dropbox-setup).

### Wyzwól synchronizację ręcznie { #trigger-sync-manually }

```bash
# Sync a single source by ID
uv run agenticos cmd rag-source-sync <source-id>

# Sync all active sources
uv run agenticos cmd rag-source-sync --all
```

### Usuń źródło { #remove-a-source }

```bash
uv run agenticos cmd rag-source-remove <source-id>
```

`<source-id>` to UUID wypisywany przy tworzeniu źródła i pokazywany na
liście `rag-sources`.

## Szybki start -- interfejs { #quick-start-ui }

1. Przejdź do **Baza wiedzy** (Knowledge Base) i otwórz zakładkę **Sync**.
2. Kliknij **"+ Add Source"**.
3. Wybierz typ connectora (Google Drive, S3, Website, Git
   repository, SharePoint & OneDrive, Dropbox). Pola formularza są
   generowane ze schematu JSON Schema z `CONFIG_MODEL` connectora. Strona
   internetowa nie ma kroku poświadczenia.
4. Wypełnij pola konfiguracji właściwe dla connectora (na przykład folder ID,
   nazwę bucketa). Pole listy, takie jak foldery Dropboxa, przyjmuje jeden wpis
   w wierszu.
5. Wybierz poświadczenie. Dla SharePoint i Dropbox kliknij **Przetestuj połączenie** (Test connection),
   żeby przed zapisaniem sprawdzić, czy poświadczenie sięga skonfigurowanych
   folderów. Test niczego nie zapisuje i poddaje się po 20 sekundach.
6. Wybierz kolekcję docelową, tryb synchronizacji i interwał harmonogramu.
7. Kliknij **"Create Source"**.
8. Przyciskiem **"Sync Now"** wyzwolisz synchronizację natychmiast albo
   poczekasz, aż harmonogram zadziała sam.

Żeby później zmienić source, kliknij ołówek w jego wierszu. Otworzy się ten sam
kreator z wypełnionymi wartościami source'a. Connectora nie da się zmienić, a
**"Save Changes"** wysyła tylko pola, które zmieniłeś. Source zostaje w bazie
wiedzy, w której jest.

Interfejs wywołuje to samo REST API, które opisano poniżej: cokolwiek zrobisz
w interfejsie, zrobisz też przez `curl` lub dowolnego klienta HTTP.

## Tryby synchronizacji { #sync-modes }

Kreator nazywa każdy tryb tym, co robi. API i CLI używają wartości z pierwszej
kolumny.

| Wartość | W kreatorze | Zachowanie |
|-------|---------------|----------|
| `full` | **Pełna** (Full) | Przy każdym przebiegu ponownie indeksuje każdy plik, zmieniony czy nie. Istniejące dokumenty są zastępowane, więc po pierwszym przebiegu każdy plik liczy się jako `updated`. |
| `new_only` | **Nowe i zmienione** (New and changed, domyślny) | Dodaje nowe pliki i ponownie indeksuje zmienione. Pliki bez zmian są pomijane. |
| `update_only` | **Tylko zmienione** (Changed only) | Ponownie indeksuje zmienione pliki, które już są w bazie wiedzy. Nowe pliki są pomijane, bez pobierania. |

!!! tip "**Nowe i zmienione** do większości zastosowań"

    Dodaje nowe pliki i ponownie indeksuje zmienione, pomijając te bez zmian —
    to najszybsza synchronizacja przyrostowa. **Tylko zmienione** odświeża
    istniejące dokumenty, nie dodając nowych. **Pełna** przy każdym przebiegu
    embeduje wszystko od nowa, więc używaj jej na jeden przebieg, gdy chcesz
    czystego importu, a nie w harmonogramie.

### Co usuwa synchronizacja { #what-a-sync-removes }

W każdym trybie synchronizacja usuwa dokumenty, które jej źródło wprowadziło
wcześniej, a których już nie wypisuje: stronę zdjętą z witryny, plik skasowany z
folderu na Drive, obiekt usunięty z bucketa. Log synchronizacji liczy je w polu
`removed`.

Nie usuwa niczego, jeśli lista nie była **kompletna**. Crawl, który zatrzymał się
na limicie stron albo nie zdołał odczytać jednej z nich, nie widział tego, czego
nie wypisuje. Taki przebieg zachowuje wszystkie dokumenty i mówi o tym w
komunikacie logu synchronizacji. Następna synchronizacja z kompletną listą usuwa
to, czego już nie ma. Dokument, którego nie udało się usunąć, liczy się jako
nieudany plik, a następna synchronizacja próbuje ponownie.

Jedno źródło ma naraz tylko jedną synchronizację. Synchronizacja uruchomiona, gdy
inna synchronizacja tego samego źródła wciąż trwa, nie startuje, a jej log mówi o
tym.

Usuwane są wyłącznie dokumenty samego źródła. Przesłany plik ani dokument, który
do tej samej kolekcji wprowadziło inne źródło, nigdy nie są ruszane. Gdy dwa
źródła jednej kolekcji wymieniają ten sam dokument, zostaje on, dopóki oba nie
przestaną go wymieniać. Dokument przetworzony, zanim źródło zaczęło to
odnotowywać (wrzesień 2026), zostaje zachowany, dopóki synchronizacja źródła
znowu go nie wymieni.

Dwa pliki o tej samej treści to dwa dokumenty. Synchronizacja zastępuje tylko
dokument pod własnym adresem pliku, nigdy dokumentu innego pliku o tych samych
bajtach.

### Co robi druga synchronizacja { #what-a-second-sync-does }

Każda synchronizacja po pierwszej robi tak mało, jak pozwala na to źródło:

- **Niezmieniony plik kosztuje pobranie, nie embedowanie.** Jego SHA-256 zgadza
  się ze skrótem zapisanego dokumentu, więc jest liczony jako `skipped` i nigdy
  nie jest ponownie parsowany ani embedowany. Plik z Dropboxa kosztuje mniej:
  Dropbox podaje na liście hash treści, a plik, którego hash jest równy
  zapisanemu, jest pomijany bez pobierania.
- **Plik o zmienionej nazwie pokazuje nową nazwę.** Plik, który synchronizacja
  pomija jako niezmieniony, przyjmuje nazwę, którą źródło podaje teraz, w bazie
  wiedzy i w wynikach wyszukiwania, bez ponownego indeksowania.
- **Niezmienione źródło kosztuje jedno zapytanie.** Connector, który potrafi
  powiedzieć, w jakim stanie jest cała jego zawartość — w przypadku gałęzi Git
  jest to jej commit na czubku (head), w przypadku biblioteki SharePoint jej
  strumień zmian, a w przypadku folderu Dropbox jego kursor zmian — zapisuje tę wartość po każdym przebiegu,
  który zakończył się bez żadnego błędu. Następny przebieg `new_only` albo
  `update_only`, który zastanie tę samą wartość przy tej samej konfiguracji,
  zatrzymuje się, zanim cokolwiek wypisze: jego log nie pokazuje żadnych
  przetworzonych plików, a przebieg niczego nie usuwa. Zmiana konfiguracji, kolekcji albo trybu sprawia, że
  następny przebieg czyta wszystko od nowa, a `full` nigdy nie kończy się
  wcześniej.
- **Plik, który przerwana synchronizacja zostawiła w połowie, zostaje
  naprawiony.** Worker zatrzymany po zapisaniu wektorów pliku, a przed ich
  odnotowaniem, zostawia je bez śledzącego wiersza. Następna synchronizacja tego
  źródła usuwa to, czego nic nie śledzi, i ponownie przetwarza plik; dopóki taki
  plik czeka, nie kończy się wcześniej.

Przebieg z plikiem, którego nie udało się przetworzyć, nie zapisuje stanu, więc
następny przebieg czyta źródło w całości i ponawia próbę.

### Anulowanie synchronizacji { #cancelling-a-sync }

Konsola nie ma przycisku anulowania. Trwającą synchronizację anulujesz przez API
wywołaniem `DELETE /api/v1/rag/sync/{sync_id}`, gdzie `sync_id` to id logu
synchronizacji danego przebiegu. Synchronizacja, która nie trwa, jest odrzucana.

Przebieg zatrzymuje się przed kolejnym plikiem, a jego log pozostaje w stanie
`cancelled`. To, co przetworzył przed anulowaniem, zostaje w kolekcji, i niczego
nie usuwa, bo nie dotarł do reszty źródła. Źródło zachowuje wynik ostatniego
zakończonego przebiegu, a następna synchronizacja czyta źródło jak zwykle.

## Harmonogram { #schedule }

Pole `schedule_minutes` decyduje, jak często źródło synchronizuje się
samoczynnie:

| Wartość | Znaczenie |
|-------|---------|
| `0` (lub `null`) | Tylko ręcznie -- wyzwalane z CLI lub interfejsu |
| `30` | Co 30 minut |
| `120` | Co 2 godziny |
| `1440` | Raz dziennie |

API zapisuje `0` jako `null` i odrzuca wartość ujemną.

!!! warning "Harmonogram wymaga workera"

    Harmonogram `dispatch-due-syncs` budzi się co 60 sekund i kolejkuje
    synchronizację każdego źródła, którego termin nadszedł, więc bez kontenera
    `worker`, który startuje `make dev`, `schedule_minutes` nie robi nic. Bez
    niego ręczne wyzwolenie (CLI, API lub interfejs) też kolejkuje swoją
    synchronizację, która również czeka na workera. Jedno źródło nigdy nie ma
    dwóch synchronizacji naraz.

Źródło synchronizowane częściej, niż baza potrzebuje, wydaje na embeddingi na
próżno. [Porządki](../governance.md#housekeeping) podpowiadają rzadszy
harmonogram, gdy źródło synchronizuje się częściej, niż ktoś przeszukuje bazę,
albo gdy niemal żadna z jego zaplanowanych synchronizacji nie zmienia pliku.
Podpowiadają też wstrzymanie zaplanowanych synchronizacji bazy, której nikt nie
przeszukuje. Podpowiedź pojawia się na stronie bazy wiedzy i nic się nie zmienia,
dopóki ktoś jej tam nie potwierdzi, chyba że organizacja włączyła
[automatyczne wstrzymywanie](../governance.md#housekeeping-auto-pause). Wtedy
strona bazy pokazuje dzień, w którym jej zaplanowane źródła zostaną wstrzymane,
a każde tak wstrzymane źródło jest oznaczone, dopóki ktoś go nie włączy.

## Konfiguracja Google Drive { #google-drive-setup }

### 1. Utwórz konto usługi { #1-create-a-service-account }

1. Wejdź do [Google Cloud Console](https://console.cloud.google.com/).
2. Utwórz nowy projekt (albo wybierz istniejący).
3. Włącz **Google Drive API**.
4. Przejdź do **IAM & Admin > Service Accounts** i utwórz nowe konto
   usługi.
5. Utwórz dla niego klucz JSON i pobierz go.

### 2. Udostępnij folder na Drive { #2-share-your-drive-folder }

1. Otwórz Google Drive i przejdź do folderu, który chcesz synchronizować.
2. Kliknij **Share** i dodaj adres e-mail konta usługi (wygląda tak:
   `name@project.iam.gserviceaccount.com`).
3. Przyznaj co najmniej dostęp **Viewer**.

### 3. Przekaż źródłu klucz { #3-give-the-source-the-key }

Wklej zawartość pliku z kluczem JSON w pole **Service Account JSON** źródła.
Źródło `gdrive` działa na poświadczeniu, które niesie jego własna konfiguracja,
i na niczym innym — nie ma zapasowego poświadczenia obowiązującego dla całego
deploymentu, bo pozwoliłoby ono, żeby `folder_id` źródła decydowało o tym, co
zostanie wypisane spod konta usługi operatora.

`GOOGLE_DRIVE_CREDENTIALS_FILE` w `.env` służy wyłącznie komendzie CLI
`rag-sync-gdrive`.

### 4. Odczytaj folder ID { #4-get-the-folder-id }

Folder ID to ostatni segment adresu URL folderu Google Drive:

```
https://drive.google.com/drive/folders/1abc123def456ghi
                                        ^^^^^^^^^^^^^^^
                                        This is the folder ID
```

### 5. Pola konfiguracji connectora Google Drive { #5-google-drive-connector-config-fields }

| Pole | Typ | Wymagane | Domyślnie | Opis |
|-------|------|----------|---------|-------------|
| `folder_id` | string | Tak | -- | Folder ID Google Drive z adresu URL |
| `include_subfolders` | boolean | Nie | `true` | Rekurencyjnie obejmuje pliki z podfolderów |

Samo konto usługi **nie** jest polem konfiguracji. Dodaj je do vault jako
poświadczenie rodzaju `gcp_service_account` i wskaż je źródłu przez `secret_id`:
zostaje zapisane raz i jest przywoływane przez każde źródło, które go potrzebuje,
zamiast być wklejane do każdego z osobna
([#937](https://github.com/vstorm-co/agenticos/issues/937)). Przesłanie go pod
`config` jest odrzucane.

`folder_id` może zawierać wyłącznie to, co wydaje Google — litery, cyfry, `-`
i `_`. Cokolwiek innego jest odrzucane przy tworzeniu źródła, bo id trafia
przez interpolację do zapytania Drive, a pojedynczy apostrof w nim poszerza
to, co zapytanie wypisuje.

Google Docs, Sheets i Slides są przy pobieraniu samoczynnie eksportowane do
formatów przenośnych (PDF, XLSX, PPTX). Plik, którego nazwa na Drive zawiera
separatory ścieżki, zapisywany jest jako jeden plik wewnątrz katalogu
synchronizacji, nigdy pod ścieżką, którą literuje jego nazwa.

## Konfiguracja S3 / MinIO { #s3-minio-setup }

### 1. Skonfiguruj środowisko { #1-configure-the-environment }

Dodaj do swojego pliku `.env` następujące zmienne:

```bash
S3_RAG_ENDPOINT=https://s3.amazonaws.com   # or your MinIO URL, e.g. http://localhost:9000
S3_RAG_ACCESS_KEY=your-access-key
S3_RAG_SECRET_KEY=your-secret-key
S3_RAG_REGION=us-east-1                    # required for AWS, optional for MinIO
```

W MinIO endpoint ma zwykle postać `http://minio:9000` (Docker) albo
`http://localhost:9000` (lokalnie).

`endpoint_url` źródła jest sprawdzany tak jak początkowy adres URL źródła
strony internetowej, przy zapisie źródła i ponownie, gdy startuje synchronizacja:
adres loopback, link-local albo metadanych chmury jest zawsze odrzucany, a
endpoint w sieci prywatnej, na przykład kontener MinIO, wymaga wpisania jego hosta
do [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings).
`S3_RAG_ENDPOINT` ustawiony przez operatora nie jest sprawdzany.

### 2. Pola konfiguracji connectora S3 { #2-s3-connector-config-fields }

| Pole | Typ | Wymagane | Domyślnie | Opis |
|-------|------|----------|---------|-------------|
| `bucket` | string | Tak | -- | Nazwa bucketa S3 |
| `prefix` | string | Nie | `""` | Prefiks kluczy zawężający zakres synchronizacji (np. `documents/legal/`). Zostaw pusty, aby objąć cały bucket. |

## Konfiguracja strony internetowej { #website-setup }

Źródło `web` czyta publiczną stronę internetową, zwykle witrynę z dokumentacją
produktu. Nie potrzebuje poświadczenia ani wpisu w vault. Podaj mu początkowy
adres URL, a będzie albo podążać za linkami z tej strony, albo czytać strony
wypisane w sitemapie.

```bash
uv run agenticos cmd rag-source-add \
  --name "Product docs" \
  --type web \
  --org 0c8f2b1e-... \
  --collection product-docs \
  --config '{"root_url": "https://docs.example.com/guide/", "max_depth": 3}' \
  --sync-mode new_only \
  --schedule 1440
```

### Pola konfiguracji connectora strony internetowej { #website-connector-config-fields }

| Pole | Typ | Wymagane | Domyślnie | Opis |
|-------|------|----------|---------|-------------|
| `root_url` | string | Tak | -- | Strona, od której zaczyna się crawl. Jej host jest jedynym hostem, który źródło czyta. |
| `max_depth` | integer | Nie | `2` | Na ile linków od początkowego adresu URL podążać, od `0` do `10`. `0` czyta tylko stronę początkową. |
| `path_prefix` | string | Nie | folder początkowego adresu URL | Czytane są tylko strony, których ścieżka zaczyna się od tej wartości. `https://docs.example.com/guide/intro` domyślnie czyta `/guide/`; ustaw `/`, aby objąć cały host. |
| `sitemap_url` | string | Nie | -- | Czyta strony wypisane w tej sitemapie zamiast podążać za linkami. Musi leżeć na hoście początkowego adresu URL i używać `https://`, gdy używa go początkowy adres URL. Indeks sitemap jest rozwijany do jego sitemap. |
| `max_pages` | integer | Nie | `500` | Crawl zatrzymuje się po odczytaniu tylu stron, od `1` do `5000`. |

### Co ogranicza crawl { #what-bounds-a-crawl }

- **Jeden host i jedna ścieżka.** Linki do innych hostów i do ścieżek spoza
  `path_prefix` nie są śledzone. Przekierowanie, które je opuszcza, także nie.
  Początkowy adres URL na `https://` nigdy nie jest opuszczany na rzecz
  `http://`: link ani przekierowanie do strony bez szyfrowania nie są śledzone.
- **Sieć deploymentu jest poza zasięgiem.** Każde żądanie - robots.txt, sitemapa,
  każda strona i każde przekierowanie - jest sprawdzane według tej samej polityki
  SSRF co webhooki i serwery MCP. Wysyłane jest na adres, który przeszedł
  sprawdzenie. Początkowy adres URL, który rozwiązuje się na adres
  loopback, link-local albo metadanych chmury, jest zawsze odrzucany przy zapisie źródła.
  Taki, który rozwiązuje się na adres prywatny, też jest odrzucany, chyba że operator wpisał jego host do [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings).
- **robots.txt jest przestrzegany** dla sitemap i stron, łącznie z `Crawl-delay`
  do dziesięciu sekund. Crawler przedstawia się jako `AgenticOS-Crawler`. Między
  żądaniami czeka co najmniej pół sekundy, a strona oznaczona `noindex` lub
  `nofollow` jest respektowana. Strona, którą sitemapa wciąż wypisuje, choć jest
  oznaczona `noindex` albo już nie istnieje, jest usuwana z kolekcji.
- **Rozmiar i czas.** Strona większa niż 5 MB nie jest czytana. Crawl zatrzymuje
  się na `max_pages`. Synchronizacja przestaje czytać witrynę po sześciu
  godzinach, a synchronizacja, która się zatrzymała, niczego nie usuwa.

Każda strona jest zapisywana jako dokument Markdown zawierający jej tekst i adres
URL, z którego pochodzi, bez query stringa. Nawigacja, nagłówki, stopki i skrypty są pomijane. Strona
jest embedowana ponownie tylko wtedy, gdy zmieni się jej tekst. Nowy znacznik
builda albo skrypt śledzący w znacznikach HTML nie liczy się jako zmiana.

### Kto może czytać to, co importuje { #who-can-read-what-it-imports }

Źródło strony internetowej nie ma poświadczenia, więc jego zasięg to wszystko, co
strona pokazuje każdemu w internecie. Nigdy nie przechodzi przez logowanie.
Wszystko, co importuje, może przeszukiwać każdy, kto może przeszukiwać zasilaną
przez nie kolekcję, tak jak w przypadku każdego innego źródła. Zobacz
[kto ostatecznie może czytać to, co źródło przetworzyło](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

Importowane są wyłącznie strony HTML. PDF ani inny plik podlinkowany ze strony nie
jest pobierany.

## Konfiguracja repozytorium Git { #git-repository-setup }

Źródło `git` czyta dokumentację repozytorium przez HTTPS — z GitHuba, GitLaba
albo dowolnego innego hosta, który serwuje git przez HTTPS. Potrzebuje adresu
URL do klonowania i tokena dostępu, a nie API którejkolwiek z tych platform.

### 1. Wystaw token dla jednego repozytorium { #1-issue-a-token-for-the-one-repository }

**Zasięg tokena to zasięg źródła.** Wszystko, co źródło przetworzy, staje się
możliwe do przeszukania przez każdego, kto może czytać kolekcję, więc token,
który może czytać każde prywatne repozytorium swojego właściciela, to token,
który może je wszystkie opublikować tym odbiorcom. Zobacz
[kto ostatecznie może czytać to, co przetworzyło
źródło](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

- **GitHub:** fine-grained personal access token, *Only select repositories*,
  z tym jednym repozytorium i **Contents: Read-only** jako jedynym uprawnieniem.
- **GitLab:** project access token w tym jednym projekcie, rola **Reporter**,
  wyłącznie zakres **`read_repository`**.

Nadaj mu datę wygaśnięcia. Gdy wygaśnie, następna synchronizacja źródła kończy
się błędem *the repository refused the source's token*, a naprawą jest nowy
token w tym samym sekrecie w vault.

### 2. Dodaj go do vault { #2-add-it-to-the-vault }

Dodaj token do vault jako **Git access token**, razem z **hostem**, do którego
należy: `github.com`, `gitlab.com` albo własny serwer, na przykład
`git.example.com:8443`. Host z literami spoza ASCII wpisuje się w postaci
zakodowanej, na przykład `xn--bcher-kva.example` dla `bücher.example`. Potem
wybierz token w kroku poświadczenia źródła. Jest
wysyłany jako nagłówek HTTP `Authorization`, nigdy w adresie URL i nigdy
w wierszu poleceń, który mógłby odczytać inny proces.

**Host należy do tokena, nie do źródła.** Adres URL repozytorium wybiera ten,
kto edytuje źródło, a token jest wysyłany wyłącznie do hosta, z którym został
dodany. Edycja źródła nie może więc skierować tokena organizacji na inny serwer,
a żadnego innego rodzaju klucza, na przykład klucza API dostawcy modelu, nie da
się w ogóle wybrać dla źródła Git.

### 3. Pola konfiguracji connectora Git { #3-git-connector-config-fields }

| Pole | Typ | Wymagane | Domyślnie | Opis |
|-------|------|----------|---------|-------------|
| `repository_url` | string | Tak | -- | Adres URL klonowania przez HTTPS, np. `https://github.com/acme/handbook.git`. Bez nazwy użytkownika i tokena. |
| `branch` | string | Nie | `main` | Gałąź do odczytu. |
| `path_prefix` | string | Nie | -- | Katalog wewnątrz repozytorium, np. `docs`. Zostaw pusty, aby objąć całe repozytorium. |
| `include` | lista stringów | Nie | `**/*.md`, `**/*.txt` | Które pliki przetwarzać, jako wzorce w stylu `.gitignore` względem `path_prefix`. |

Domyślnie jest to dokumentacja, a nie całe drzewo: kod źródłowy repozytorium nie
jest korpusem, a jego przetworzenie wypełnia bazę wiedzy kodem, którego nikt nie
chciał przeszukiwać. Dodaj wzorzec taki jak `**/*.pdf` dla innego formatu, który
czyta parser kolekcji. Wzorzec nie może zaczynać się od `!`.

Każdy plik jest dokumentem o adresie
`git://<host>/<owner>/<repo>@<branch>/<path>`, z `:<port>` po hoście, gdy port
nie jest 443. Gałąź jest częścią adresu, więc dwa źródła czytające dwie gałęzie
jednego repozytorium do jednej kolekcji mają osobne dokumenty.

### 4. Co przesyła synchronizacja { #4-what-a-sync-transfers }

Pierwszym zapytaniem każdej synchronizacji jest `git ls-remote` dla gałęzi —
około kilobajta. Gdy commit na czubku gałęzi nie przesunął się od ostatniego
czystego przebiegu, synchronizacja na tym się kończy. Gdy się przesunął,
connector wykonuje płytki, częściowy i rzadki (sparse) klon: jeden commit
i wyłącznie pliki pasujące do wzorców `include`. Dokumentacja monorepo kosztuje
więc tyle, co dokumentacja, a nie całe drzewo źródeł.

Zanim klon zapisze cokolwiek na dysk workera, connector mierzy każdy plik, który
by zapisał. Plik większy niż limit dokumentu bazy wiedzy (`MAX_UPLOAD_SIZE_MB`,
domyślnie 100 MiB) albo łącznie ponad 512 MB plików zostaje odrzucony i nic nie
jest zapisywane.

Dowiązania symboliczne i submoduły nie są śledzone, a dowiązanie nie jest
przetwarzane jako dokument.

### Reguły sieciowe { #network-rules }

Adres URL musi zaczynać się od `https://`. Jego host jest rozwiązywany raz
i sprawdzany tak jak każdy inny adres wybrany przez tenanta: host, który
rozwiązuje się na adres prywatny, loopback albo link-local, jest odrzucany przy
zapisie źródła i ponownie przy synchronizacji, a git łączy się wyłącznie
z adresami, które ta kontrola zatwierdziła. Operator może dopuścić host z sieci
deploymentu przez [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings). Przekierowania nie są śledzone.
Deployment za proxy wyjściowym (`HTTPS_PROXY`) nadal z niego korzysta; proxy
rozwiązuje wtedy host samo.

Obraz workera zawiera `git`. Worker zbudowany z innego obrazu potrzebuje `git`
w wersji 2.37 lub nowszej na swoim `PATH`.

## Konfiguracja SharePoint i OneDrive { #sharepoint-and-onedrive-setup }

Źródło `sharepoint` czyta jedną bibliotekę dokumentów przez Microsoft Graph:
bibliotekę witryny SharePoint albo OneDrive konkretnej osoby, który Microsoft 365
przechowuje jako osobną witrynę. Może czytać całą bibliotekę albo jeden folder
w niej. Loguje się jako rejestracja aplikacji Microsoft Entra, którą administrator
Twojego tenanta tworzy jednorazowo.

### 1. Zarejestruj aplikację w Microsoft Entra { #1-register-an-app-in-microsoft-entra }

W [Microsoft Entra admin center](https://entra.microsoft.com) otwórz
**App registrations → New registration**. Nadaj jej nazwę, na przykład *AgenticOS
sync*, zostaw **Accounts in this organizational directory only** i nie wypełniaj
redirect URI. Źródło loguje się jako sama aplikacja, a nie jako osoba.

Na stronie **Overview** aplikacji zanotuj **Application (client) ID** oraz
**Directory (tenant) ID**. W **Certificates & secrets** dodaj client secret
i skopiuj jego **Value**. Wartość jest pokazywana tylko raz. *ID* sekretu to nie
jest to, czego potrzebuje źródło.

### 2. Przyznaj jej jedną witrynę, nie cały tenant { #2-grant-it-one-site-not-the-tenant }

**Zasięg aplikacji to zasięg źródła.** Wszystko, co źródło przetworzy, staje się
możliwe do przeszukania przez każdego, kto może czytać zasilaną przez nie
kolekcję. Zobacz [kto ostatecznie może czytać to, co przetworzyło
źródło](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

W **API permissions** dodaj uprawnienie Microsoft Graph typu **application**
**`Sites.Selected`** i udziel dla niego zgody administratora (admin consent).
Samo `Sites.Selected` nie pozwala niczego odczytać. Administrator przyznaje
następnie aplikacji dostęp do odczytu tej jednej witryny, którą czyta źródło:

```http
POST https://graph.microsoft.com/v1.0/sites/{site-id}/permissions
Content-Type: application/json

{
  "roles": ["read"],
  "grantedToIdentities": [
    {"application": {"id": "<client-id>", "displayName": "AgenticOS sync"}}
  ]
}
```

To wywołanie wymaga `Sites.FullControl.All`, więc administrator wykonuje je
z Graph Explorer albo poleceniem PnP PowerShell
`Grant-PnPAzureADAppSitePermission`, a nie samą aplikacją.
`GET https://graph.microsoft.com/v1.0/sites/contoso.sharepoint.com:/sites/HR?$select=id`
zwraca id witryny. OneDrive przyznaje się tak samo, przez jego witrynę:
`contoso-my.sharepoint.com:/personal/jane_contoso_com`.

!!! danger "`Files.Read.All` albo `Sites.Read.All` otwiera do odczytu każdą bibliotekę w tenancie"

    Na te uprawnienia zgoda jest udzielana dla całego tenanta. Źródło, które je
    ma, nadal czyta wyłącznie bibliotekę, którą wskazuje. Ale ten, kto może
    edytować źródło, może skierować jego adres URL witryny na dowolną witrynę albo
    dowolny OneDrive w organizacji, a następna synchronizacja udostępni tę
    bibliotekę do przeszukiwania każdemu, kto może czytać kolekcję. Nic w tym
    produkcie nie potrafi rozpoznać, jakie uprawnienie dostała aplikacja, bo token
    tego nie mówi. Używaj `Sites.Selected` i przyznawaj jedną aplikację na jedną
    grupę odbiorców.

### 3. Dodaj ją do vault { #3-add-it-to-the-vault }

Dodaj aplikację do vault jako **Microsoft Entra app**: tenant id (albo domenę
tenanta, na przykład `contoso.onmicrosoft.com`), client id oraz wartość client
secretu. Potem wybierz ją w kroku poświadczenia źródła. Sekret jest wysyłany
wyłącznie do `login.microsoftonline.com`, w celu zalogowania.

Client secret wygasa, najpóźniej po dwóch latach. Gdy wygaśnie, następna
synchronizacja kończy się błędem *Microsoft Entra refused the app registration's
credentials (invalid_client)*. Dodaj aplikacji nowy sekret i podmień wartość
w tym samym sekrecie w vault. Każde źródło, które z niego korzysta, pobierze nową
wartość przy następnej synchronizacji.

### 4. Pola konfiguracji connectora SharePoint { #4-sharepoint-connector-config-fields }

| Pole | Typ | Wymagane | Domyślnie | Opis |
|-------|------|----------|---------|-------------|
| `site_url` | string | Tak | -- | Witryna, np. `https://contoso.sharepoint.com/sites/HR`, albo OneDrive, np. `https://contoso-my.sharepoint.com/personal/jane_contoso_com`. Wyłącznie witryna: adres URL biblioteki lub strony skopiowany z przeglądarki jest odrzucany. |
| `library` | string | Nie | domyślna biblioteka witryny | Nazwa biblioteki tak, jak pokazuje ją SharePoint, np. `Documents`. OneDrive ma wyłącznie swoją bibliotekę domyślną. |
| `folder_path` | string | Nie | -- | Folder wewnątrz biblioteki, np. `Policies/HR`. Zostaw pusty, aby objąć całą bibliotekę. |
| `include_subfolders` | boolean | Nie | `true` | Czy czytać foldery poniżej `folder_path`. |
| `extensions` | lista stringów | Nie | `.pdf`, `.docx`, `.md`, `.txt` | Które typy plików przetwarzać. Dodaj `.pptx`, `.xlsx` albo inny typ tylko wtedy, gdy czyta go parser kolekcji: plik, którego parser nie potrafi odczytać, liczy się jako nieudany plik przy każdej synchronizacji. |

Każdy plik jest dokumentem o adresie `sharepoint://<drive-id>/<item-id>`. Adres
podąża za plikiem, a nie za jego ścieżką, więc plik, którego nazwę zmieniono albo
który przeniesiono wewnątrz biblioteki, zachowuje swój dokument. Następna
synchronizacja, która wypisze plik, pokaże jego nową nazwę.

Notesy OneNote i pliki innych typów nie są przetwarzane.

### 5. Co przesyła synchronizacja { #5-what-a-sync-transfers }

Każda synchronizacja zaczyna się od strumienia zmian Microsoft Graph dla
biblioteki. Gdy od ostatniego czystego przebiegu nic w bibliotece się nie
zmieniło, synchronizacja na tym się kończy: jedno zapytanie i żadnego wypisywania.
Strumień obejmuje całą bibliotekę, bo Graph udostępnia go wyłącznie dla korzenia
biblioteki. Zmiana w innym folderze tej samej biblioteki sprawia więc, że następna
synchronizacja ponownie wypisuje folder źródła.

Gdy coś się zmieniło, synchronizacja wypisuje folder i pobiera każdy plik
skonfigurowanych typów. Plik, którego zawartość się nie zmieniła, jest następnie
pomijany przed embedowaniem, więc embedowanie kosztują wyłącznie pliki nowe
i zmienione. Plik jest pobierany z samego Microsoft Graph (z `contentStream`
elementu), z tokenem aplikacji. Wstępnie uwierzytelniony adres pobierania
SharePoint nie jest używany: tenant może go już odrzucać, a Microsoft wycofuje go
1 kwietnia 2027. Plik większy niż limit dokumentu bazy wiedzy
(`MAX_UPLOAD_SIZE_MB`, domyślnie 100 MiB) nie jest pobierany i liczy się jako
nieudany plik.

Graph spowalnia klienta, który czyta szybko. Zapytanie, które Graph dławi
(HTTP 429) albo które kończy się błędem 5xx lub błędem sieci, jest próbowane
łącznie cztery razy, a synchronizacja czeka tak długo, jak prosi `Retry-After`
z Graph, najwyżej minutę. Folder, którego nadal nie da się wypisać, jest
wymieniany w logu synchronizacji, a ta synchronizacja niczego nie usuwa, bo pliki
w tym folderze nie zostały zobaczone. Pliki z pozostałych folderów są nadal
przetwarzane.

Plik usunięty po wypisaniu, a przed pobraniem, jest usuwany tak jak plik, którego
lista nie wymieniła.

### Sieć { #network }

Worker potrzebuje wyjściowego HTTPS do `login.microsoftonline.com` oraz
`graph.microsoft.com`. Nie łączy się z hostami `*.sharepoint.com` Twojego
tenanta. Nic, co
wpisze osoba edytująca źródło, nie staje się adresem, z którym łączy się worker:
adres URL witryny to tylko nazwa, którą wyszukuje Graph. Chmury krajowe
Microsoftu, takie jak US Government i Chiny, używają innych hostów i nie są
obsługiwane.

## Konfiguracja Dropboxa { #dropbox-setup }

Źródło `dropbox` czyta jeden lub więcej folderów jednego konta Dropbox przez API
Dropboxa. Loguje się jako aplikacja Dropbox, którą administrator organizacji
tworzy raz, z autoryzacją, której tej aplikacji udzieliło jedno konto Dropbox.
Czyta własny Dropbox tego konta (**Personal**) albo, dla członka zespołu Dropbox,
foldery udostępnione zespołowi (**Team space**).

### 1. Utwórz aplikację Dropbox { #1-create-a-dropbox-app }

1. Otwórz [Dropbox App Console](https://www.dropbox.com/developers/apps) i
   kliknij **Create app**.
2. Wybierz **Scoped access**.
3. Wybierz rodzaj dostępu, którego aplikacja potrzebuje:
    - **App folder**: aplikacja widzi tylko własny folder, `Apps/<nazwa aplikacji>`
      na koncie. Wybierz go, jeśli możesz umieścić tam dokumenty.
    - **Full Dropbox**: aplikacja widzi wszystko, co może otworzyć autoryzujące
      konto, łącznie z folderami udostępnionymi. Źródło Team space potrzebuje
      tego rodzaju.
4. Nazwij aplikację i kliknij **Create app**.

Rodzaju dostępu nie da się zmienić po utworzeniu aplikacji.

!!! danger "Zasięg aplikacji to zasięg źródła"

    Wszystko, co źródło przetworzy, staje się wyszukiwalne dla każdego, kto może
    czytać kolekcję, którą zasila. Aplikacja Full Dropbox czyta wszystko, co
    autoryzujące konto może otworzyć, a foldery wybiera ten, kto edytuje źródło.
    Gdy to możliwe, używaj dostępu App folder. W przeciwnym razie autoryzuj
    kontem, które może otworzyć tylko to, co ma trafić do kolekcji. Zobacz
    [kto ostatecznie może czytać to, co przetworzyło
    źródło](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

### 2. Nadaj jej trzy uprawnienia { #2-give-it-three-permissions }

Na karcie **Permissions** aplikacji zaznacz te trzy uprawnienia, a potem kliknij
**Submit**:

| Uprawnienie | Do czego źródło go używa |
|---|---|
| `files.metadata.read` | Wypisywanie folderów i plików |
| `files.content.read` | Pobieranie plików i eksport dokumentów Paper |
| `account_info.read` | Odnalezienie team space i nazwy własnego folderu konta |

Vault prosi Dropbox o wszystkie trzy podczas autoryzacji, więc zaznacz wszystkie
trzy, zanim autoryzujesz. Uprawnienie zaznaczone później nie wchodzi do
wcześniejszej autoryzacji: autoryzuj poświadczenie ponownie z vault.

### 3. Zarejestruj redirect URI { #3-register-the-redirect-uri }

W vault kliknij **Dodaj klucz** (Add a key) i wybierz rodzaj **Dropbox app**.
Okno pokazuje **Redirect URI**, `<FRONTEND_URL>/api/secrets/dropbox/callback`.
Na karcie **Settings** aplikacji dodaj go w sekcji **OAuth 2 → Redirect URIs**
dokładnie tak, jak pokazuje go vault. Dropbox odsyła przeglądarkę tylko na adres
tam zarejestrowany.

Dropbox akceptuje adres `http` tylko dla `localhost`. Wdrożenie udostępnione przez
zwykłe `http` na innym hoście nie może autoryzować z vault. Udostępnij je przez
`https` albo wklej zamiast tego refresh token, jak opisuje
[Autoryzacja aplikacji Dropbox](../secrets.md#authorizing-a-dropbox-app).

### 4. Pozwól autoryzować ją większej liczbie kont { #4-let-more-accounts-authorize-it }

Nowa aplikacja ma status deweloperski (development) i Dropbox pozwala ją
autoryzować tylko niewielkiej liczbie kont. Potem każde nowe konto dostaje w
Dropbox komunikat *This app has reached its user limit*. Zanim autoryzują ją inni
członkowie, na karcie **Settings** aplikacji kliknij **Enable additional users**
obok **Development users**.

### 5. Autoryzuj ją z vault { #5-authorize-it-from-the-vault }

1. W oknie vault wpisz nazwę poświadczenia oraz **App key** i **App secret** z
   karty **Settings** aplikacji.
2. Kliknij **Autoryzuj w Dropbox** (Authorize with Dropbox). Zaloguj się w
   Dropbox na konto, które ma czytać źródło, i zezwól aplikacji.
3. Po powrocie do vault okno mówi **Autoryzowano w Dropbox** (Authorized with
   Dropbox). Sprawdź nazwę i kliknij **Zapisz** (Save).

Poświadczenie istnieje dopiero po kliknięciu **Zapisz**.
[Autoryzacja aplikacji Dropbox](../secrets.md#authorizing-a-dropbox-app) opisuje,
co robią **Anuluj** (Cancel), zamknięta karta i nieudana autoryzacja oraz jak
autoryzować poświadczenie ponownie.

Następnie utwórz źródło i wybierz to poświadczenie w jego kroku poświadczenia.
Kliknij **Przetestuj połączenie**, żeby sprawdzić foldery przed zapisaniem.

### 6. Pola konfiguracji connectora Dropbox { #6-dropbox-connector-config-fields }

| Pole | Typ | Wymagane | Domyślnie | Opis |
|-------|------|----------|---------|-------------|
| `folders` | lista stringów | Tak | -- | Foldery do czytania, w kreatorze po jednym w wierszu, każdy zaczyna się od `/`, np. `/Handbook`. `/` to cała przestrzeń. Najwyżej 20. |
| `space` | `personal` lub `team` | Nie | `personal` | **Personal** czyta własny Dropbox konta. **Team space** czyta foldery udostępnione zespołowi. |
| `include_subfolders` | boolean | Nie | `true` | Czytaj też foldery wewnątrz każdego folderu, na dowolnej głębokości. |
| `include` | lista stringów | Nie | `*.pdf`, `*.docx`, `*.md`, `*.txt`, `*.paper` | Które pliki czytać. Zobacz [Wzorce include i exclude](#include-and-exclude-patterns). |
| `exclude` | lista stringów | Nie | -- | Które pliki pominąć i do których folderów nie wchodzić. |

### Foldery i ścieżki { #folders-and-paths }

Każdy folder wpisz jako ścieżkę zaczynającą się od `/`. Wielkość liter jest
ignorowana, więc folder wpisany dwukrotnie w różnej wielkości liter jest
odrzucany. Identyfikatory i przestrzenie nazw Dropboxa (`id:`, `ns:`) też są
odrzucane: nazywaj foldery ścieżkami.

`/` to cała przestrzeń. Dla aplikacji z dostępem App folder `/` to jej własny
folder, w którym nic nie ma, dopóki nie umieścisz w nim plików.

W **Personal** wpisuj ścieżki tak, jak pokazuje je Dropbox. Na koncie zespołowym
Dropbox pokazuje twój własny folder pod twoim imieniem i nazwiskiem, więc ścieżka
może się od niego zaczynać, np. `/Jane Doe/Handbook`. Źródło najpierw próbuje
ścieżki w wpisanej postaci. Gdy Dropbox nie ma folderu pod tą ścieżką, źródło
odnajduje własny folder konta i próbuje ścieżki bez jego nazwy, np. `/Handbook`.
To wyszukanie wymaga `account_info.read`. Bez niego próbowana jest tylko ścieżka w
wpisanej postaci.

Gdy dwa skonfigurowane foldery się nakładają, np. `/Policies` i `/Policies/HR`,
synchronizacja przechodzi wspólne foldery dwa razy. Każdy plik jest i tak czytany
raz, a wzorzec ścieżki dopasowuje go względem tego skonfigurowanego folderu, który
wypisał go pierwszy.

### Personal i Team space { #personal-and-team-space }

**Personal** czyta własny Dropbox konta, łącznie z plikami na jego najwyższym
poziomie.

**Team space** czyta foldery udostępnione zespołowi i pliki leżące na najwyższym
poziomie team space. `/` to najwyższy poziom team space, np. `/Marketing` to
folder zespołu. Własny folder konta też jest tam wypisany, a Team space go
pomija, niezależnie od jego nazwy. Skonfigurowany folder, który jest własnym
folderem konta albo leży w nim, jest odrzucany. Czytaj go źródłem Personal z tą
samą ścieżką.

W zespole bez osobnego team space, w którym foldery zespołu leżą w folderze
każdego członka, Team space czyta to samo co Personal.

Obie przestrzenie czytają z dostępem autoryzującego konta:

- Źródło widzi tylko to, co to konto może otworzyć. Folder, którego konto nie może
  otworzyć, jest pomijany.
- W Dropbox autoryzacja kończy się, gdy członek opuszcza zespół lub zostaje
  zawieszony albo gdy administrator zespołu odłącza aplikację. Źródło przestaje
  wtedy czytać.
- Treść udostępniona kontu, ale niedodana do jego Dropboxa, nie jest czytana.

Źródło Team space potrzebuje:

- Aplikacji z dostępem **Full Dropbox**.
- Autoryzacji obejmującej `account_info.read`. Poświadczenie autoryzowane bez
  niego, np. refresh token wklejony z aplikacji, która nie miała tego uprawnienia,
  kończy się błędem z komunikatem nazywającym uprawnienie. Zaznacz je na karcie
  **Permissions** aplikacji, kliknij Submit i autoryzuj poświadczenie ponownie.

Plik należy do tej przestrzeni, której lista go zwraca. Gdy zmienisz **Space**
źródła, następna synchronizacja przeczyta źródło od nowa. Plik wypisany w obu
przestrzeniach zachowuje swój dokument. Dokument, którego nowa przestrzeń nie
wypisuje, jest usuwany, ale dopiero po kompletnej liście.

!!! note "Nieobsługiwane"

    Aplikacja połączona z zespołem (team-linked), którą administrator podłącza
    dla całego zespołu z uprawnieniami zespołowymi, nie jest obsługiwana. Źródło
    zawsze czyta jako jeden członek, nigdy jako administrator całego zespołu.

### Wzorce include i exclude { #include-and-exclude-patterns }

Każda lista przyjmuje jeden wzorzec w wierszu. Wielkość liter jest ignorowana.

- Wzorzec **bez** `/` dopasowuje nazwę pliku lub folderu na dowolnej głębokości:
  `*.pdf` pasuje do każdego PDF-a, a `Archive` do każdego folderu o nazwie Archive.
- Wzorzec **z** `/` dopasowuje ścieżkę poniżej skonfigurowanego folderu:
  `Policies/**/*.md` pasuje do plików Markdown w dowolnym miejscu pod `Policies`.

Plik pasujący do wzorca exclude nie jest czytany. Do folderu pasującego do wzorca
exclude synchronizacja nie wchodzi, więc nic poniżej niego nie jest wypisywane:

| Wzorzec exclude | Efekt |
|---|---|
| `Archive` | Synchronizacja nie wchodzi do żadnego folderu o nazwie `Archive`, na dowolnej głębokości. |
| `Archive/**` | Pliki w folderze `Archive` na najwyższym poziomie skonfigurowanego folderu nie są czytane, a do jego podfolderów synchronizacja nie wchodzi, ale sam folder `Archive` nadal jest wypisywany. Żeby pominąć go całkiem, użyj `Archive`, co pomija też głębsze foldery o tej nazwie. |
| `*.tmp` | Pliki z końcówką `.tmp` nie są czytane. |

Wzorzec nie może zaczynać się od `!` ani `#`. Lista mieści najwyżej 100 wzorców,
każdy najwyżej 200 znaków, bez segmentów `..`. Dodaj typ do `include` tylko
wtedy, gdy czyta go parser kolekcji: plik, którego parser nie potrafi odczytać,
kończy się błędem przy każdej synchronizacji.

### Co synchronizacja czyta i przesyła { #what-a-sync-reads-and-transfers }

Każdy plik jest dokumentem o adresie `dropbox://<file id>`. Id podąża za plikiem,
więc plik, którego nazwę zmieniono albo który przeniesiono, zachowuje swój
dokument i pokazuje nową nazwę.

Każda synchronizacja zaczyna się od strumienia zmian Dropboxa, z jednym kursorem
na każdy skonfigurowany folder. Gdy od ostatniego czystego przebiegu żaden folder
się nie zmienił, synchronizacja kończy się na tym: jedno zapytanie na folder i
jedno więcej w Team space, żeby odnaleźć team space. Gdy coś się zmieniło,
synchronizacja wypisuje foldery. Plik, którego hash treści się nie zmienił, jest
pomijany bez pobierania.

Dokumenty **Dropbox Paper** są czytane jako Markdown i zapisywane jako
`<nazwa>.md`. Paper zapisuje edycję do pliku jakiś czas po tym, jak przestaniesz
pisać, więc edycja może dotrzeć do synchronizacji przebieg później. Dokument
Paper jest czytany tylko wtedy, gdy w Dropbox jest plikiem `.paper`. W team space
wymaga to, by zespół przechowywał dokumenty Paper jako pliki.

Innych dokumentów, które otwierają się tylko w przeglądarce, takich jak Google
Docs albo pliki Office utworzone w Dropbox, nie da się pobrać. Gdy wzorce include
wybiorą taki dokument, kończy się on błędem osobno, a log synchronizacji go
nazywa. Pomiń go wzorcem exclude.

Ponadto:

- Dowiązania symboliczne nie są śledzone.
- Plik większy niż limit dokumentu bazy wiedzy (`MAX_UPLOAD_SIZE_MB`, domyślnie
  100 MiB) nie jest pobierany i liczy się jako nieudany plik.
- Plik, którego nazwa ma więcej niż 255 bajtów, kończy się błędem osobno. Litera
  spoza ASCII zajmuje od dwóch do czterech bajtów, więc taka nazwa może mieć mniej
  niż 255 liter.
- Zapytanie, które Dropbox ogranicza (HTTP 429) albo które kończy się błędem 5xx
  lub błędem sieci, jest próbowane łącznie cztery razy. Synchronizacja czeka tak
  długo, jak prosi Dropbox, najwyżej pięć minut.
- Folder poniżej skonfigurowanego folderu, którego nie da się wypisać, jest
  nazwany w logu synchronizacji, a ta synchronizacja niczego nie usuwa.
  Skonfigurowany folder, którego nie da się wypisać, kończy synchronizację
  błędem.

### Sieć { #network_1 }

Worker potrzebuje wyjściowego HTTPS do `api.dropboxapi.com` i
`content.dropboxapi.com`. Przeglądarka osoby, która autoryzuje aplikację, łączy
się z `www.dropbox.com`. Nic, co wpisze osoba edytująca źródło, nie staje się
adresem, z którym łączy się worker, a przekierowania nie są śledzone.

## Dokumentacja API { #api-reference }

Wszystkie endpointy źródeł synchronizacji leżą pod `/api/v1/rag/sync/`.
Wypisanie listy wymaga `collections:view`, a wszystko, co zmienia źródło, wymaga
`collections:edit`. Rola administratora w tym nie występuje. Poniższe akapity
mówią, do których źródeł sięga każda z tych operacji. Zobacz
[kto może sięgnąć do kolekcji](../file-processing.md#who-may-reach-a-collection).

`GET /api/v1/rag/sync/sources` wypisuje wszystkie źródła, w tym nieprzypisane szablony, tylko z `connections:manage`. W przeciwnym razie pokazuje źródła zasilające dostępne do odczytu bazy. Tworzenie, odłączanie, edycja, usuwanie i klonowanie nieprzypisanego szablonu wymaga **Manage connections**. Źródła przypisane wymagają edycji swojej bazy, również przez `/org/integrations`; uprawnienie organizacyjne tej strony nie omija dostępu do bazy. Klonowanie osobno sprawdza źródło i cel.

Edycja źródła weryfikuje adresy zdalne przed założeniem blokad zapisu. Zapis pod blokadą sprawdza zweryfikowaną rewizję i odrzuca nieaktualne zmiany. Synchronizacja z kolejki ponownie sprawdza pierwotny cel przed ingestion. Usuwanie kont i organizacji używa tych samych zasad własności i blokad co usuwanie bazy; ingestion z CLI również zapisuje pochodzenie i respektuje te blokady.

Historia synchronizacji zachowuje organizację inicjującą i docelową bazę po usunięciu źródła. Uruchomienie bez źródła jest widoczne tylko przy potwierdzonej własności i dostępie do tej bazy. Stare logi bez źródła i potwierdzonego właściciela są ukryte; wspólna nazwa kolekcji nie przypisuje ich organizacji.

### CRUD źródeł synchronizacji { #sync-sources-crud }

| Metoda | Endpoint | Opis |
|--------|----------|-------------|
| `GET` | `/api/v1/rag/sync/sources` | Wypisuje źródła synchronizacji (wszystkie z `connections:manage`) |
| `POST` | `/api/v1/rag/sync/sources` | Tworzy nowe źródło synchronizacji |
| `PATCH` | `/api/v1/rag/sync/sources/{id}` | Zmienia istniejące źródło synchronizacji |
| `DELETE` | `/api/v1/rag/sync/sources/{id}` | Usuwa źródło synchronizacji |
| `POST` | `/api/v1/rag/sync/sources/{id}/trigger` | Ręcznie wyzwala synchronizację |

### Connectory i logi { #connectors-logs }

| Metoda | Endpoint | Opis |
|--------|----------|-------------|
| `GET` | `/api/v1/rag/sync/connectors` | Wypisuje dostępne typy connectorów wraz ze schematami konfiguracji |
| `GET` | `/api/v1/rag/sync/logs` | Wypisuje historię synchronizacji (filtrowaną po `collection_name`) |
| `DELETE` | `/api/v1/rag/sync/{sync_id}` | Anuluje trwającą synchronizację (zobacz [Anulowanie synchronizacji](#cancelling-a-sync)) |
| `POST` | `/api/v1/kb/{kb_id}/sync-sources/check` | Testuje połączenie przed zapisaniem źródła w bazie wiedzy; wymaga prawa zapisu do bazy. Niczego nie zapisuje |
| `POST` | `/api/v1/org/integrations/check` | Ten sam test dla integracji, z `connections:manage` |

Test połączenia przyjmuje `connector_type`, `config` i `secret_id`, a odpowiada
polami `ok` i `findings`, czyli zdaniami mówiącymi, co zawiodło. Testować można
SharePoint i Dropbox; lista connectorów wskazuje, które, polem `can_check`.

### Przykład: utworzenie źródła przez API { #example-create-a-source-via-api }

```bash
curl -X POST http://localhost:8000/api/v1/rag/sync/sources \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Legal Drive",
    "connector_type": "gdrive",
    "collection_name": "legal",
    "config": {
      "folder_id": "1abc123def",
      "include_subfolders": true
    },
    "sync_mode": "new_only",
    "schedule_minutes": 120
  }'
```

### Przykład: wyzwolenie synchronizacji przez API { #example-trigger-a-sync-via-api }

```bash
curl -X POST http://localhost:8000/api/v1/rag/sync/sources/{source_id}/trigger \
  -H "Authorization: Bearer $TOKEN"
```

### Przykład: sprawdzenie historii synchronizacji { #example-check-sync-history }

```bash
curl http://localhost:8000/api/v1/rag/sync/logs?limit=10 \
  -H "Authorization: Bearer $TOKEN"
```

### Przykład: wykrycie dostępnych connectorów { #example-discover-available-connectors }

```bash
curl http://localhost:8000/api/v1/rag/sync/connectors \
  -H "Authorization: Bearer $TOKEN"
```

Odpowiedź zawiera `config_schema` każdego connectora, na podstawie którego
frontend renderuje dynamiczne formularze. Przydaje się też przy programowym
budowaniu integracji.

## Zmiana źródła { #updating-a-source }

Metodą `PATCH` możesz zmienić dowolny podzbiór pól istniejącego źródła:

```bash
curl -X PATCH http://localhost:8000/api/v1/rag/sync/sources/{source_id} \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "sync_mode": "full",
    "schedule_minutes": 60,
    "is_active": false
  }'
```

Pola, które można zmienić: `name`, `config`, `sync_mode`, `schedule_minutes`,
`is_active`, `collection_name`.

Nowa wartość `collection_name` przenosi źródło do bazy wiedzy, do której ta nazwa
rozwiązuje się dla twojej organizacji i do której musisz mieć prawo zapisu; `null`
odłącza je od każdej bazy, a źródło bez bazy nie synchronizuje.

Ustaw `is_active` na `false`, aby wstrzymać źródło bez usuwania go.
Wstrzymane źródło nie uruchamia się według harmonogramu ani na żądanie przez
API lub CLI. Konsola oznacza je jako **Wstrzymane** z dniem wstrzymania, wyłącza
przycisk synchronizacji i pokazuje **Wznów**, które ustawia `is_active` z powrotem
na `true`; API zwraca ten dzień jako `paused_at`. Zadanie w kolejce sprawdza
stan ponownie przed pobraniem plików i kończy się błędem, jeśli źródło
wstrzymano podczas oczekiwania. Wstrzymanie nie przerywa już rozpoczętej
synchronizacji. Ustaw `is_active` na `true`, aby zezwolić na nowe synchronizacje.

Przy rozwiązywaniu nazwy kolekcji wybierana jest najstarsza baza w organizacji
źródła, a jeśli jej nie ma — baza o zakresie aplikacji. Przy jednakowych
czasach utworzenia kolejność określa identyfikator bazy. API odmawia przypisania
źródła przez nazwę kolekcji, jeśli kilka pasujących baz ma ten sam najstarszy
czas utworzenia. Użyj bazy wiedzy z unikalną nazwą kolekcji, aby usunąć tę
niejednoznaczność.

## Monitorowanie operacji synchronizacji { #monitoring-sync-operations }

Każda synchronizacja tworzy wpis `SyncLog` z następującymi polami:

| Pole | Opis |
|-------|-------------|
| `source` | Typ connectora albo `"local"` dla przetwarzania z CLI |
| `collection_name` | Kolekcja docelowa |
| `status` | `running`, `done`, `error` albo `cancelled` |
| `mode` | `full`, `new_only` albo `update_only` |
| `total_files` | Liczba znalezionych plików |
| `ingested` | Poprawnie przetworzone (nowe) |
| `updated` | Poprawnie przetworzone ponownie (zastąpione) |
| `skipped` | Pominięte (już obecne lub bez zmian) |
| `failed` | Nieudane przetworzenie, łącznie ze stronami lub plikami, których lista nie zdołała odczytać, oraz dokumentami, których nie udało się usunąć |
| `removed` | Usunięte, bo źródło już ich nie wypisuje (zobacz [co usuwa synchronizacja](#what-a-sync-removes)) |
| `error_message` | Co poszło nie tak albo dlaczego nic nie usunięto. Przebieg może mieć status `done` i mimo to komunikat, na przykład gdy crawl zatrzymał się na limicie stron |
| `started_at` | Kiedy synchronizacja się zaczęła |
| `completed_at` | Kiedy synchronizacja się skończyła |

Logi obejrzysz w wyjściu CLI albo przez API:

```bash
curl http://localhost:8000/api/v1/rag/sync/logs?collection_name=legal&limit=5 \
  -H "Authorization: Bearer $TOKEN"
```

### Wiersz źródła w bazie wiedzy { #a-sources-row-in-the-knowledge-base }

Wiersz źródła na zakładce **Sync** bazy wiedzy pokazuje jego najnowszy przebieg:
trwający, gdy synchronizacja jest w toku, a potem to, jak się zakończyła. Błąd
pokazuje powód tego przebiegu. Historia synchronizacji w wierszu aktualizuje się
w trakcie przebiegu, bez przeładowania strony.

Gdy usługa odrzuci poświadczenie źródła, wiersz mówi też *The credential was
refused on <date>. Fix it in the Vault.*, z linkiem do vault. Zgłaszają to źródła
SharePoint i Dropbox. Ten wiersz zostaje, dopóki synchronizacja znowu się nie
zaloguje albo dopóki nie wybierzesz dla źródła innego poświadczenia.

## Dodawanie własnych connectorów { #adding-custom-connectors }

Aby dodać nowy typ connectora (na przykład Notion, Confluence), zobacz
[Dodaj connector synchronizacji](./add-sync-connector.md).

W skrócie:

1. Utwórz klasę dziedziczącą po `BaseSyncConnector` w
   `app/services/rag/connectors/`.
2. Zaimplementuj `list_files()`, `_fetch()` i opcjonalnie `validate_config()`.
3. Zadeklaruj `SECRET_KIND` — rodzaj sekretu w vault, który go uwierzytelnia —
   oraz `CONFIG_MODEL`, model Pydantic mówiący, jak odnaleźć dokumenty.
   Poświadczenie nigdy nie jest jednym z jego pól.
4. Zarejestruj go w `CONNECTOR_REGISTRY` w
   `app/services/rag/connectors/__init__.py`.

Po zarejestrowaniu connector pojawia się samoczynnie w CLI, API i w
interfejsie.

## Rozwiązywanie problemów { #troubleshooting }

### "No sync sources configured" { #no-sync-sources-configured }

Nie utworzono jeszcze żadnego źródła. Utwórz je poleceniem `rag-source-add`
(CLI) albo `POST /api/v1/rag/sync/sources` (API).

### "Unknown connector type" { #unknown-connector-type }

Podany typ connectora nie występuje w `CONNECTOR_REGISTRY`. Sprawdź dostępne
typy poleceniem `rag-sources` albo `GET /api/v1/rag/sync/connectors`.
Google Drive (`gdrive`) jest dostępny.
S3 (`s3`) jest dostępny.
Strona internetowa (`web`) jest dostępna.
Git (`git`) jest dostępny.
SharePoint i OneDrive (`sharepoint`) są dostępne.
Dropbox (`dropbox`) jest dostępny.

### Google Drive: "this source has no credential" { #google-drive-this-source-has-no-credential }

Pole `secret_id` źródła jest puste albo sekret w vault, który wskazywało,
został usunięty. Dodaj JSON konta usługi do vault i wybierz go w kroku
poświadczenia źródła — `GOOGLE_DRIVE_CREDENTIALS_FILE` go nie zastępuje,
a to ustawienie czyta wyłącznie komenda CLI `rag-sync-gdrive`.

### "A Google Drive source needs a service account credential" { #a-google-drive-source-needs-a-service-account-credential }

`secret_id` wskazuje poświadczenie niewłaściwego rodzaju — na przykład parę
kluczy AWS. Źródło Drive przyjmuje `gcp_service_account`, a źródło S3 parę
`aws_credentials`; kreator proponuje wyłącznie pasujące, więc ten przypadek
osiągalny jest przez API.

### Google Drive: "folder ID may contain only letters, digits, '-' and '\_'" { #google-drive-folder-id-may-contain-only-letters-digits-and-_ }

Wartość nie jest identyfikatorem folderu Drive. Weź ją z adresu URL folderu:
to ostatni segment, a nic innego z tego adresu do tego pola nie należy.

### Google Drive: "Cannot access folder" { #google-drive-cannot-access-folder }

Upewnij się, że udostępniono folder adresowi e-mail konta usługi. Konto usługi
potrzebuje co najmniej dostępu Viewer.

### S3: "Cannot access bucket" { #s3-cannot-access-bucket }

Sprawdź, czy `S3_RAG_ACCESS_KEY`, `S3_RAG_SECRET_KEY` i `S3_RAG_ENDPOINT` są
poprawnie ustawione w `.env`. W MinIO upewnij się, że endpoint zawiera port
(na przykład `http://localhost:9000`).

### Website: "resolves to private/internal address" { #website-resolves-to-privateinternal-address }

Początkowy adres URL albo sitemapa wskazuje do wnętrza sieci deploymentu albo
jego nazwa się tam rozwiązuje. Źródło strony internetowej czyta wyłącznie adresy
publiczne, chyba że operator wpisał host witryny do
[`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings). W przeciwnym razie opublikuj jej strony gdzieś publicznie albo prześlij pliki bezpośrednio.

### Website: "The site's robots.txt could not be read, so it was not crawled" { #website-the-sites-robotstxt-could-not-be-read-so-it-was-not-crawled }

`/robots.txt` na hoście początkowego adresu URL trzy razy z rzędu przekroczył
limit czasu albo odpowiedział błędem serwera (5xx). Crawler nie zgaduje, na co
pozwoliłby nieosiągalny robots.txt, więc przebieg się zatrzymuje. Brakujący
robots.txt (404) albo zabroniony (403) oznacza brak reguł i crawl rusza.

### Website: "The start URL … did not lead to an HTML page" { #website-the-start-url-did-not-lead-to-an-html-page }

Początkowy adres URL odpowiedział 404, przekierował na inny host albo poza
`path_prefix`, albo zwrócił coś innego niż HTML. Otwórz go w przeglądarce, a
potem użyj adresu, pod którym się kończy, jako `root_url`.

### Website: "robots.txt does not allow the start URL" { #website-robotstxt-does-not-allow-the-start-url }

Witryna prosi crawlery, by trzymały się z dala od tej ścieżki. Wybierz początkowy
adres URL, na który witryna pozwala, albo poproś jej właściciela o dopuszczenie
`AgenticOS-Crawler`.

### Website: "… answered HTTP 403" or "… could not be reached" { #website-answered-http-403-or-could-not-be-reached }

Strona wymaga logowania albo witryna odmówiła crawlerowi. Jeśli odpowiedzią był
przekroczony limit czasu, 429 albo 5xx, strona zawiodła po trzech próbach. Każda
taka strona liczy się jako nieudany plik. W tym przebiegu nic nie jest usuwane, bo
strony za nią nie zostały zobaczone.

### "The source could not be listed completely, so documents it may no longer hold were kept" { #the-source-could-not-be-listed-completely-so-documents-it-may-no-longer-hold-were-kept }

Lista urwała się przed końcem: crawl osiągnął `max_pages`, części stron nie
udało się odczytać albo nie udało się wypisać folderu SharePoint lub Dropbox. To, co
znaleziono, zostało przetworzone, a nic nie usunięto. W przypadku strony
internetowej zwiększ `max_pages` albo zawęź crawl przez `path_prefix`, aż przebieg
skończy się bez tego komunikatu. W przypadku SharePoint zobacz wpis dotyczący tego
folderu poniżej.

### Git: "The repository refused the source's token" { #git-the-repository-refused-the-sources-token }

Token wygasł, został unieważniony albo nie może czytać tego repozytorium. Wystaw
nowy zgodnie z opisem w [Konfiguracja repozytorium Git](#git-repository-setup)
i podmień wartość sekretu w vault, którego używa źródło; każde źródło korzystające
z tego sekretu pobierze ją przy następnej synchronizacji.

### Git: "The repository was not found, or the source's token cannot see it" { #git-the-repository-was-not-found-or-the-sources-token-cannot-see-it }

Najpierw sprawdź adres URL klonowania. Prywatne repozytorium odpowiada tokenowi,
który nie może go czytać, *not found* zamiast *forbidden*, więc fine-grained
token wystawiony dla innego repozytorium wygląda właśnie tak.

### Git: "The repository has no branch named …" { #git-the-repository-has-no-branch-named }

Pole `branch` wskazuje gałąź, której repozytorium nie ma. Domyślnie jest to
`main`; w starszym repozytorium gałęzią domyślną może być `master`.

### Git: "… is … MB, and a synced file may be at most … MB" { #git-is-mb-and-a-synced-file-may-be-at-most-mb }

Plik pasujący do wzorców `include` jest większy niż limit dokumentu bazy wiedzy.
Zawęź `include` albo `path_prefix` tak, by ten plik został pominięty. W tej
synchronizacji nic nie zostało zapisane.

### Git: "… over the … MB one sync may check out" { #git-over-the-mb-one-sync-may-check-out }

Wszystkie pliki pasujące do wzorców `include` mają łącznie ponad 512 MB. Zawęź
`include` albo `path_prefix` albo podziel repozytorium na kilka źródeł, każde
z własnym prefiksem.

### Git: "This token was added for …, and the repository is on …" { #git-this-token-was-added-for-and-the-repository-is-on }

Repozytorium źródła jest na innym hoście niż ten, z którym dodano jego token.
Albo adres URL jest błędny, albo źródło potrzebuje tokena dodanego dla tego
hosta. Do hosta repozytorium nic nie zostało wysłane.

### Git: "A Git source needs a Git access token" { #git-a-git-source-needs-a-git-access-token }

Źródło wskazuje sekret innego rodzaju, na przykład API key. Dodaj token jako
**Git access token**, razem z jego hostem, i wybierz właśnie ten.

### "Another sync of this source is still running" { #another-sync-of-this-source-is-still-running }

Przebieg został wyzwolony, gdy trwał inny przebieg tego samego źródła, więc nie
wystartował. Trwający przebieg kończy się normalnie; wyzwól synchronizację
ponownie po nim, jeśli źródło w międzyczasie się zmieniło.

### Git: "… resolves to a private address" { #git-resolves-to-a-private-address }

Host repozytorium rozwiązuje się na adres wewnątrz sieci deploymentu, więc
źródło jest odrzucane. Źródło synchronizacji nie może dotrzeć do
samodzielnie hostowanego serwera Git pod adresem wewnętrznym, chyba że operator wpisał jego host do [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings).

### Git: "git is not installed on this worker" { #git-git-is-not-installed-on-this-worker }

Worker działa z obrazu bez `git`. Dostarczany `backend/Dockerfile` go instaluje;
do własnego obrazu trzeba go dodać.

### Git: synchronizacja zakończyła się bez przetworzonych plików { #git-a-sync-finished-with-no-files-processed }

Commit na czubku gałęzi jest tym samym, który przeczytał ostatni czysty
przebieg, przy tej samej konfiguracji, więc nie było nic do zrobienia. Przełącz
źródło na `full` na jeden przebieg, aby mimo to przeczytać wszystko od nowa.

### SharePoint: "Microsoft Entra refused the app registration's credentials (…)" { #sharepoint-microsoft-entra-refused-the-app-registrations-credentials }

Microsoft Entra nie zalogował aplikacji. `invalid_client` zwykle oznacza, że
client secret wygasł albo vault przechowuje ID sekretu zamiast jego wartości.
`unauthorized_client` albo `invalid_request` zwykle oznacza błędny tenant id albo
client id. Porównaj te trzy wartości z **Overview** i **Certificates & secrets**
aplikacji i podmień je w sekrecie w vault.

### SharePoint: "Microsoft Graph did not accept the app's token for …" { #sharepoint-microsoft-graph-did-not-accept-the-apps-token-for }

Aplikacja się zalogowała, ale jej token nie niesie żadnego uprawnienia Microsoft
Graph. Dodaj uprawnienie typu **application** `Sites.Selected`, a nie delegowane,
i udziel zgody administratora, zgodnie z opisem w
[kroku 2](#2-grant-it-one-site-not-the-tenant).

### SharePoint: "Microsoft Graph denied the app access to … (accessDenied)" { #sharepoint-microsoft-graph-denied-the-app-access-to-accessdenied }

Aplikacja ma `Sites.Selected`, ale żadnego przyznania na tej witrynie. Przyznaj
jej `read` na witrynie, zgodnie z opisem w
[kroku 2](#2-grant-it-one-site-not-the-tenant). Jeśli komunikat wymienia folder
poniżej folderu źródła, ten folder ma własne uprawnienia, które wykluczają
aplikację. Reszta biblioteki została przetworzona, a nic nie usunięto.

### SharePoint: "There is no SharePoint site at …, or the app cannot see it" { #sharepoint-there-is-no-sharepoint-site-at-or-the-app-cannot-see-it }

Najpierw sprawdź adres URL witryny: to własny adres witryny, na przykład
`https://contoso.sharepoint.com/sites/HR`, a nie biblioteka czy strona wewnątrz
niej. Przy `Sites.Selected` tak samo może odpowiedzieć witryna, na której
aplikacja nie ma przyznania.

### SharePoint: "The site has no document library named …" { #sharepoint-the-site-has-no-document-library-named }

Komunikat wymienia biblioteki, które aplikacja widzi. Skopiuj jedną z tych nazw do
`library` albo zostaw `library` puste, aby użyć domyślnej biblioteki witryny.
Domyślna biblioteka jest nazwana w języku witryny, na przykład *Documents* albo
*Dokumente*.

### SharePoint: "The library has no folder …" or "… is a file, not a folder" { #sharepoint-the-library-has-no-folder-or-is-a-file-not-a-folder }

`folder_path` nie wskazuje folderu w bibliotece. Jest podawany względem
najwyższego poziomu biblioteki, np. `Policies/HR`, i nie powtarza nazwy
biblioteki.

### SharePoint: "The folder … could not be listed: …" { #sharepoint-the-folder-could-not-be-listed }

Nie udało się odczytać folderu poniżej folderu źródła. Przyczyna następuje po
dwukropku. Pozostałe foldery zostały przetworzone, a w tym przebiegu nic nie
usunięto.

### SharePoint: "Microsoft 365 stayed unavailable or kept throttling … after 4 attempts" { #sharepoint-microsoft-365-stayed-unavailable-or-kept-throttling-after-4-attempts }

Graph nadal dławił zapytania albo zwracał błędy po czterech próbach. Następna
synchronizacja zaczyna od nowa. Jeśli dzieje się tak przy każdej synchronizacji,
planuj źródło rzadziej albo podziel bardzo dużą bibliotekę na kilka źródeł, każde
z własnym `folder_path`.

### SharePoint: "A SharePoint source needs a Microsoft Entra app credential" { #sharepoint-a-sharepoint-source-needs-a-microsoft-entra-app-credential }

Źródło wskazuje sekret innego rodzaju, na przykład API key. Dodaj aplikację do
vault jako **Microsoft Entra app** i wybierz właśnie tę.

### SharePoint: synchronizacja zakończyła się bez przetworzonych plików { #sharepoint-a-sync-finished-with-no-files-processed }

Od ostatniego czystego przebiegu przy tej samej konfiguracji nic w bibliotece się
nie zmieniło, więc nie było nic do zrobienia. Przełącz źródło na `full` na jeden
przebieg, aby mimo to przeczytać wszystko od nowa.

### Dropbox: "This app has reached its user limit" { #dropbox-this-app-has-reached-its-user-limit }

Dropbox pokazuje to podczas autoryzacji. Aplikacja ma status deweloperski i ma już
tyle kont, ile pozwala Dropbox. Na karcie **Settings** aplikacji kliknij **Enable
additional users**, a potem autoryzuj ponownie. Zobacz
[krok 4](#4-let-more-accounts-authorize-it).

### Dropbox: "There is no folder … in this Dropbox, or the app cannot see it" { #dropbox-there-is-no-folder-in-this-dropbox-or-the-app-cannot-see-it }

Wpisz ścieżkę tak, jak pokazuje ją Dropbox, z nazwą własnego folderu, jeśli
Dropbox ją pokazuje. Aplikacja z dostępem App folder widzi tylko własny folder,
jako `/`, więc ścieżka poza nim nie zostanie znaleziona.

### Dropbox: "There is no folder … among your team's shared folders" { #dropbox-there-is-no-folder-among-your-teams-shared-folders }

Źródło Team space nazywa foldery od najwyższego poziomu team space, np.
`/Marketing`. Dropbox odpowiada tak również dla folderu zespołu, którego konto nie
może otworzyć. Twój własny folder czyta źródło Personal.

### Dropbox: "… is your own Dropbox folder or inside it, which Team space leaves out" { #dropbox-is-your-own-dropbox-folder-or-inside-it-which-team-space-leaves-out }

Dla tego folderu utwórz źródło Personal z tą samą ścieżką.

### Dropbox: "The Dropbox app is missing the … permission" { #dropbox-the-dropbox-app-is-missing-the-permission }

Zaznacz to uprawnienie na karcie **Permissions** aplikacji, kliknij **Submit**, a
potem autoryzuj poświadczenie ponownie z vault. Uprawnienie dodane do aplikacji
nie trafia do wcześniejszej autoryzacji.

### Dropbox: "Dropbox no longer accepts the refresh token … (invalid_grant)" { #dropbox-dropbox-no-longer-accepts-the-refresh-token-invalid_grant }

Autoryzacja się skończyła, na przykład dlatego, że konto odłączyło aplikację albo
poświadczenie zostało unieważnione. Autoryzuj poświadczenie ponownie z vault.
Każde źródło, które go używa, przejmie nową autoryzację przy następnej
synchronizacji.

### Dropbox: "Dropbox refused the app key or the app secret (invalid_client)" { #dropbox-dropbox-refused-the-app-key-or-the-app-secret-invalid_client }

Sprawdź oba z kartą **Settings** aplikacji w Dropbox App Console i zastąp je w
vault.

### Dropbox: "… is a Dropbox cloud document that opens only in the browser" { #dropbox-is-a-dropbox-cloud-document-that-opens-only-in-the-browser }

Wzorce include wybrały dokument, którego Dropbox nie potrafi wydać do pobrania,
na przykład Google Doc. Spośród takich dokumentów czytane są tylko dokumenty
Paper. Pomiń go wzorcem exclude albo trzymaj w Dropbox kopię do pobrania.

### Dropbox: "The Dropbox account's team space changed while this source was read" { #dropbox-the-dropbox-accounts-team-space-changed-while-this-source-was-read }

W trakcie synchronizacji konto przeszło do innego zespołu albo jego team space
się zmienił. Nic nie usunięto, a następna synchronizacja przeczyta przestrzeń od
nowa.

### Dropbox: "A Dropbox source needs a Dropbox app credential" { #dropbox-a-dropbox-source-needs-a-dropbox-app-credential }

Źródło wskazuje sekret innego rodzaju. Dodaj do vault **Dropbox app** i wybierz
właśnie ten sekret.

### Dropbox: synchronizacja zakończyła się bez przetworzonych plików { #dropbox-a-sync-finished-with-no-files-processed }

Od ostatniego czystego przebiegu przy tej samej konfiguracji żaden skonfigurowany
folder się nie zmienił, więc nie było nic do zrobienia. Przełącz źródło na
**Pełna** (Full) na jeden przebieg, aby mimo to przeczytać wszystko od nowa.

### Zaplanowane synchronizacje nie działają { #scheduled-syncs-are-not-running }

Musi działać system zadań w tle. Sprawdź, czy proces workera jest aktywny:

Bez workera zadziałają wyłącznie ręczne wyzwolenia z CLI lub API.
