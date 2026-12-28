---
source_sha: "691864d0f4d3"
---

# Sekrety i vault { #secrets-and-the-vault }

!!! abstract "Jeden moduł i celowo żadnego drugiego mechanizmu"

    Każdy klucz providera, każdy token bota kanału, każde poświadczenie MCP
    i każdy klucz API strony trzeciej na tej platformie przechodzi przez
    `app/core/vault.py`. Dodanie drugiego sposobu przechowywania poświadczenia
    w spoczynku to defekt, który usunęły dwie migracje.

    Wyjątkiem jest opisany niżej natywny magazyn subskrypcji CLIProxyAPI.

## Natywny magazyn subskrypcji { #native-subscription-store }

Konta subskrypcji CLIProxyAPI są zatwierdzonym przez maintenera wyjątkiem od zasady Vault. Natywny magazyn na `subscription_accounts` przechowuje tokeny dostawców, stan kont, dzienniki odświeżeń, `keys.json` i `config.yaml`. Binarka obsługuje logowanie, odświeżanie i odzyskiwanie; zapis do Vault dopiero przy zamknięciu mógłby po awarii utracić obrócone tokeny lub potwierdzenia odświeżeń. Pełny adapter Vault musi objąć wszystkie trwałe zmiany i dziennik przed zastąpieniem tego magazynu.

Katalogi mają `0700`, a konfiguracja i pliki kluczy `0600`; procesy są izolowane według organizacji, osoby i generacji członkostwa oraz nasłuchują na loopback. Te zabezpieczenia nie szyfrują wolumenu ani kopii zapasowych, nie wiążą kryptograficznie plików z właścicielem i nie podlegają rotacji klucza Vault. Chroń cały wolumen jak poświadczenia i szyfruj jego storage oraz backupy zgodnie z wymaganiami. Pozostałe klucze modeli i poświadczenia konektorów nadal używają Vault.

## W konsoli { #in-the-console }

Vault pokazuje klucze, Twoje połączone konta i konta organizacji w jednej tabeli. **Dodaj klucz** zapisuje poświadczenie; **Połącz konto** pozwala wybrać konto własne lub, z odpowiednim uprawnieniem, konto organizacji. Każdy wiersz zachowuje własny dostęp i akcje: udostępnianie lub rotację klucza albo ponowne połączenie lub odłączenie konta. Tokeny OAuth pozostają ukryte, a odłączenie konta wymaga potwierdzenia.

## Szyfrowanie kopertowe { #envelope-encryption }

Każdy sekret jest pieczętowany własnym losowym kluczem danych. Ten klucz danych
jest pieczętowany kluczem wyprowadzonym z klucza głównego **oraz ze scope'u,
który jest właścicielem sekretu** — organizacji albo członka, do którego należy
osobiste połączenie.

```mermaid
flowchart LR
    M["VAULT_MASTER_KEY<br/><i>version n</i>"] --> K
    S["the owning scope<br/><i>org id, or member id</i>"] --> K
    K["derived key"] -->|wraps| D["a random data key<br/><i>one per secret</i>"]
    D -->|seals| C["the ciphertext<br/><i>+ key_version</i>"]
```

Wynikają z tego dwie własności i obie są powodem takiego kształtu:

!!! success "Szyfrogramu nie da się przenieść między właścicielami"

    Nawet przy pełnym dostępie do bazy danych wiersz skopiowany z organizacji A
    do organizacji B nie da się odpieczętować. Izolacja tenantów jest tu
    kryptograficzna, a nie klauzulą `WHERE`, o której ktoś może zapomnieć.

**Klucz główny da się rotować.** Nigdy nie szyfruje ładunku bezpośrednio, tylko
klucze danych, więc rotacja opakowuje na nowo jeden mały blob na sekret, zamiast
przeszyfrowywać każdą wartość. Każda koperta zapisuje `key_version`, którym
została zapieczętowana, i to właśnie czyni etapową rotację w ogóle możliwą.

Vault nie decyduje o tym, *kto* może przeczytać sekret — od tego jest
[warstwa uprawnień](permissions.md). Gwarantuje wyłącznie, że sekret w spoczynku
jest nieczytelny bez klucza głównego i bezużyteczny poza scope'em, dla którego
został zapieczętowany.

## Jak stało się to jednym mechanizmem { #how-it-became-one-mechanism }

To zdanie na górze potrzebowało dwóch rund, żeby stać się prawdą, a ta historia
jest warta minuty, bo pokazuje kształt tego błędu.

**Kiedyś sekrety w spoczynku trzymały trzy mechanizmy i tylko jeden wiązał
szyfrogram z jego właścicielem.** Klucze providerów szły przez vault, tokeny
botów kanałów przez pojedynczy klucz Fernet obowiązujący dla całego wdrożenia,
a tokeny MCP przez jeszcze inny. Token Slacka dało się skopiować z wiersza jednej
organizacji do wiersza innej i dawał się odszyfrować. Jedna migracja usunęła te
dwa, zanim łańcuch został spłaszczony do `0001_baseline`.

**Czwarty to przeżył i przeżył też zdanie nad sobą o dobrych kilka miesięcy.**
`app/core/crypto.py` trzymał jeden klucz Fernet obowiązujący dla całego wdrożenia
nad polami poświadczeń w `sync_sources.config` — JSON-em konta serwisowego Google
i parą kluczy AWS, którymi uwierzytelnia się konektor synchronizacji RAG.

Był wobec siebie uczciwy we własnym docstringu i mimo to był drugim mechanizmem,
więc czytelnik, który wierzył, że „nie ma drugiego mechanizmu", nie miał racji co
do jednej tabeli.

Przy życiu trzymał go problem kolejności, a nie różnica zdań: koperta jest
wyprowadzana z identyfikatora właściciela, a `sync_sources.organization_id` była
nullowalna, bo CLI tworzyło wiersze bez niej.
[#707](https://github.com/vstorm-co/agenticos/issues/707) dało `rag-source-add`
organizację, `0042_sync_source_secret_id` sprawiło, że kolumna to odzwierciedla,
a [#937](https://github.com/vstorm-co/agenticos/issues/937) usunęło moduł.

**Źródło synchronizacji odwołuje się teraz do sekretu w vault po id**, tak jak
robią to `ModelProfile.secret_id` i `CapabilityBindingSpec.secret_id`, a jego
`config` trzyma tylko to, czego konektor potrzebuje, żeby *znaleźć* dokumenty.

Dwie konsekwencje poza samą kryptografią, i to je zauważa operator:
poświadczenie dodaje się raz i używa go każde źródło, które go potrzebuje,
zamiast wklejać je osobno przy każdym źródle i rotować w tylu miejscach; oraz
pojawia się na stronie Vault jak wszystko inne, więc pytanie „czy ta organizacja
ma poświadczenie Google" ma odpowiedź.

## Rodzaje { #kinds }

Sekret nie zawsze jest łańcuchem znaków, a wtłaczanie każdego poświadczenia
w jedno pole „API key" daje formularz, który ktoś wypełnia poprawnie i i tak
kończy z poświadczeniem, które zawodzi przy pierwszym runie. Sekret ma więc
**rodzaj**, a rodzaj decyduje o tym, jakie pola istnieją.

| Rodzaj | Pola |
|---|---|
| `api_key` | Jeden nieprzezroczysty token |
| `azure_openai` | Klucz, endpoint, przypięta wersja API |
| `aws_credentials` | Access key id, secret access key, region, opcjonalny token sesji |
| `gcp_service_account` | JSON konta serwisowego, walidowany przy wprowadzaniu |
| `github_oauth_app` | Publiczny client id aplikacji GitHub OAuth App i jej sekret |
| `git_token` | Token dostępu do git przez HTTPS i jedyny host, do którego wolno go wysłać |
| `entra_app` | Tenant id, client id i client secret rejestracji aplikacji Microsoft Entra |
| `dropbox_app` | Klucz i sekret aplikacji Dropbox oraz refresh token, który przyznało jej jedno konto Dropbox |
| `http_credential` | Token wysyłany przez krok HTTP workflowu, opcjonalna nazwa użytkownika i originy, do których wolno go wysłać |
| `webhook_credentials` | Nazwa użytkownika i hasło tylko do zapisu dla Basic Auth przychodzących webhooków, bez podpowiedzi wartości; nie służy do wychodzących żądań HTTP |
| `smtp_account` | Serwer SMTP, port, TLS, nadawca i dane logowania zapieczętowane razem dla poczty workflow |
| `microsoft_oauth_app` | Te same trzy pola, dla rejestracji aplikacji, przez którą ludzie się logują |
| `openai_codex` | Logowanie do ChatGPT: token dostępu, refresh token i id konta |
| `none` | Nie jest sekretem — znacznik endpointu, który nie potrzebuje poświadczenia |

**Źródła zdarzeń wielokrotnego użytku.** Źródło może wskazywać sekret Vault widoczny w organizacji przez `credentials.vault_secret_id`. Uwierzytelnianie dostawcy, HMAC i klucz API używają `api_key`; przychodzące Basic Auth używa `webhook_credentials`. Źródło odczytuje aktualną wartość przy każdej dostawie, więc rotacja Vault nie wymaga kopiowania poświadczeń do źródeł ani definicji workflow. Wybór klucza wymaga `secrets:view`; klucze osobiste, z innej organizacji lub niezgodnego rodzaju są odrzucane. `webhook_credentials` nie zastępuje ograniczonego do originów `http_credential` dla wychodzących żądań HTTP.

`github_oauth_app` jest zużywany przez platformę, a nie wybierany przez
człowieka — proces łączenia z GitHubem czyta go po stronie serwera, żeby
przeprowadzić wymianę tokenów — musi więc być **widoczny dla organizacji i musi
być dokładnie jeden**: prywatne poświadczenie członka nigdy nie zostaje po cichu
użyte dla połączenia całej organizacji, a przy dwóch zapisanych aplikacjach
widocznych dla organizacji łączenie zostaje odrzucone (z nazwaniem obu), zamiast
zostać przypisane do tej, której nazwa sortuje się pierwsza.

Ta sama reguła — **tylko widoczne dla organizacji** — obejmuje klucz API,
z którym wysyłane są domyślne ustawienie zamiany mowy na tekst organizacji i
własna para transkrypcji bota kanału: platforma wydaje go na dyktowanie każdego
członka i każdą notatkę głosową, którą bot odbiera, więc prywatny klucz członka
jest odrzucany przy zapisie każdego z nich, a klucz, który później stał się
prywatny, przestaje być używany. W odróżnieniu od `github_oauth_app` te klucze
są wskazywane po identyfikatorze, więc może ich być kilka obok siebie.

Lista kluczy głosowych wskazuje widoczne klucze, których nie można wybrać,
ponieważ są prywatne lub udostępnione tylko wybranym osobom, i wyjaśnia potrzebę
udostępnienia ich organizacji. Logowanie ChatGPT jest rozpoznawane osobno:
zapewnia dostęp do modeli w ramach subskrypcji ChatGPT i nie zastępuje klucza
API OpenAI do funkcji głosowych. Lista nigdy nie zmienia automatycznie dostępu do poświadczeń.

`git_token` niesie swój host, bo źródło synchronizacji Git wysyła token pod adres
URL wybrany przez tego, kto edytuje źródło. Związany z hostem, z którym został
dodany, token nie może zostać skierowany na inny serwer przez edycję źródła
i żaden inny klucz nie może go zastąpić.

`http_credential` to reguła `git_token` dla kroku [`http.request`](reference/workflow-nodes.md#http-request) workflowu: URL kroku wpisuje ten, kto edytuje workflow, i może on pochodzić z wejścia runa, więc originy, do których token może trafić, są zapieczętowane razem z nim, np. `https://api.example.com`. Krok sprawdza origin URL-a, który zaraz wywoła, i każdego przekierowania, za którym idzie, i nie wysyła tokena nigdzie indziej. Żaden inny rodzaj sekretu nie może go zastąpić.

Pole sekretu w kroku workflow oferuje **Nowy sekret** (New secret): formularz samego vault,
ustalony na rodzaj, który pole przyjmuje, i zapisany jako `custom`, jedyny cel
przyjmujący dowolny kształt. Nowy sekret zostaje wybrany po zapisaniu. Jego wartość
trafia do vault i nigdzie indziej, a graf przechowuje tylko jego id.

`entra_app` to to, jako co loguje się źródło synchronizacji SharePoint albo
OneDrive. Jego zasięg ustala się w Microsoft Entra, nie tutaj: o tym, które
witryny może czytać, decydują uprawnienia Graph, na które administrator udzielił
zgody, a token nie mówi, które to są. Przyznaj mu `Sites.Selected` na tej jednej
witrynie, którą czyta źródło — zobacz [Konfiguracja SharePoint i
OneDrive](howto/configure-sync-sources.md#sharepoint-and-onedrive-setup). Jego
podpowiedź (hint) to ostatnie cztery znaki client id, który jest publiczny, a nie
sekretu.

`dropbox_app` to to, jako co loguje się źródło synchronizacji Dropbox. Jego zasięg
ustala się w Dropbox App Console i przez konto, które je autoryzowało: aplikacja
App folder czyta tylko własny folder, a aplikacja Full Dropbox czyta wszystko, co
to konto może otworzyć. Zobacz [Konfiguracja
Dropboxa](howto/configure-sync-sources.md#dropbox-setup). Trzy pola są
zapieczętowane razem, bo refresh token jest bezużyteczny bez aplikacji, dla
której go wydano. Jego podpowiedź to ostatnie cztery znaki app key, który jest
publiczny. Zapisuje się go przez [autoryzację aplikacji](#authorizing-a-dropbox-app)
albo przez wklejenie refresh tokenu. Krótkotrwały access token, zaczynający się
od `sl.`, jest odrzucany.

`microsoft_oauth_app` ma te same pola i jest wydawany inaczej: flow podłączania
triggera Outlook loguje przez niego osobę, z delegowanymi `Mail.Read` i `Mail.ReadWrite` tego, kto
wyraża zgodę - jego własna skrzynka i współdzielone, które już może otworzyć -
podczas gdy `entra_app` działa z uprawnieniami aplikacji przyznanymi dla całego
tenanta. Jak `github_oauth_app` musi być widoczny dla organizacji i musi być
dokładnie jeden. Zobacz [Outlook](triggers.md#outlook-1-minute-and-no-secret-anywhere).

`openai_codex` to jedyny rodzaj, którego nikt nie wpisuje. Zapisuje się go przez
[zalogowanie do ChatGPT](models.md#running-on-a-chatgpt-subscription) i zmienia
się w trakcie używania: każde odświeżenie zużywa refresh token, więc nowa para
jest zapieczętowywana z powrotem pod tym samym id. Jego podpowiedź to ostatnie
cztery znaki id konta. Gdy logowanie przestaje działać, **Połącz ponownie** (Reconnect) loguje
ponownie w jego miejsce.

`aws_credentials` to najczytelniejszy argument za tym, żeby rodzaje w ogóle
istniały: access key id nie jest tajny, a secret access key jest, i jedno pole
nie potrafi tego wyrazić. `gcp_service_account` jest walidowany w momencie
wklejenia, bo tryb awarii źle sformowanego JSON-a to błąd uwierzytelnienia wiele
godzin później, przy którym nic nie wskazuje z powrotem na wklejenie, które go
spowodowało.

`none` to jest to, co zapisujesz dla Ollamy na localhoście. Jest rodzajem, a nie
pustym łańcuchem znaków, żeby resolver mógł przełączać się po pełnym zbiorze —
i dlatego, że vault odmawia zapieczętowania pustej wartości. Tylko runtime może
trzymać `none`; nikt nie może takiego zapisać, i to właśnie trzyma „sekret bez
wartości" poza schematem API.

Każde pole, które uwierzytelnia — klucz API, secret access key, client secret —
musi mieć co najmniej osiem znaków. Lista pokazuje jako podpowiedź cztery ostatnie
znaki poświadczenia, więc krótsza wartość zostałaby opublikowana w całości przez
własną podpowiedź; ta dolna granica wyłapuje też ucięte wklejenie, póki formularz
jest jeszcze otwarty.

### Autoryzacja aplikacji Dropbox { #authorizing-a-dropbox-app }

Poświadczenie `dropbox_app` dodaje się przez autoryzację aplikacji w Dropbox, a
nie przez kopiowanie tokenu. Okno vault prosi o nazwę, klucz i sekret aplikacji
oraz pokazuje redirect URI, który trzeba zarejestrować w aplikacji. **Autoryzuj w
Dropbox** (Authorize with Dropbox) przenosi przeglądarkę do Dropboxa, który prosi
konto o zgodę na odczyt metadanych plików, treści plików i informacji o koncie
(`files.metadata.read`, `files.content.read`, `account_info.read`). Dodanie
poświadczenia wymaga `secrets:create`. Aplikacja musi istnieć wcześniej: jak ją
utworzyć, opisuje [Konfiguracja Dropboxa](howto/configure-sync-sources.md#dropbox-setup).

Gdy Dropbox odsyła przeglądarkę z powrotem, nic nie jest jeszcze zapisane. Okno
mówi **Autoryzowano w Dropbox** (Authorized with Dropbox), a zgoda czeka,
zapieczętowana, przez 15 minut:

- **Zapisz** (Save) zapisuje poświadczenie z nazwą i dostępem wybranymi w oknie.
  Poświadczenie istnieje dopiero od tej chwili.
- **Anuluj** (Cancel) albo zamknięcie okna odrzuca zgodę i prosi Dropbox o jej
  unieważnienie.
- Zamknięta karta zostawia zgodę nieużytą. Po 15 minutach AgenticOS ją
  zapomina, a około 5 minut później unieważnia ją w Dropbox, więc autoryzacja,
  której nikt nie zapisał, nie pozostaje ważna. Rozpoczęcie kolejnej
  autoryzacji zastępuje i unieważnia zgodę, która jeszcze czeka.

Autoryzacja, która się nie powiedzie albo którą osoba odrzuci w Dropbox, niczego
nie zapisuje. Okno otwiera się ponownie z wypełnioną nazwą, notatką, dostępem i
app key. Sekret aplikacji nigdy nie jest przechowywany w przeglądarce, więc wpisz
go ponownie.

**Autoryzuj ponownie** (Authorize again) przy wierszu poświadczenia Dropbox
odnawia je w miejscu, gdy Dropbox przestaje je akceptować albo po dodaniu
uprawnienia do aplikacji. Wymaga `secrets:edit` na tym poświadczeniu, a zgodzić
się musi to samo konto Dropbox: autoryzacja przez inne konto jest odrzucana i
niczego nie zapisuje.

Zastąpienie refresh tokenu poświadczenia - przez ponowną autoryzację albo rotację -
lub usunięcie poświadczenia unieważnia wcześniejszą autoryzację w Dropbox. Samo
żądanie nie wywołuje Dropboxa. Kolejkuje zadanie w tle w tej samej transakcji,
więc zadanie istnieje tylko wtedy, gdy zmiana zostanie zapisana. Zadanie
unieważnia wcześniejszą autoryzację po zapisie, niezależnie od tego, czy nowy
token działa, więc poświadczenie zmienione na coś błędnego nie zostawia przy
życiu wcześniejszego dostępu. Próbuje do 5 razy w ciągu kilku minut. Jedyny
wyjątek to token, który ma też inne poświadczenie w tej organizacji: zostaje
zachowany, bo jego unieważnienie zepsułoby tamto poświadczenie.

Vault mówi, która z dwóch rzeczy się stała: **unieważnianie** (revoking) albo
**zachowano** (kept). Jeśli zadanie zawiedzie przy ostatniej próbie,
administratorzy organizacji dostają powiadomienie bezpieczeństwa i wpis audytu
`secret.dropbox_revocation_failed`. Wcześniejsza autoryzacja może wtedy być nadal
ważna w Dropbox. Aby ją zakończyć, odłącz aplikację w **Connected apps** w
Dropbox, a potem autoryzuj ponownie tutaj.

Do końca zadania vault przechowuje wcześniejszy token zapieczętowany w zadaniu.
Zadanie czyści go po zakończeniu. Rotacja klucza głównego ponownie opakowuje
zadania w kolejce.

Nie zapisuj tego samego refresh tokenu Dropbox jako poświadczenia w dwóch
organizacjach. Każda organizacja porównuje tokeny tylko u siebie, więc zastąpienie
lub usunięcie tokenu w jednej organizacji unieważnia go w obu. Używaj jednej
autoryzacji na organizację.

Autoryzacja jest związana z osobą, która ją rozpoczęła: jednorazowym stanem
(state), który wygasa po 15 minutach, nonce trzymanym w przeglądarce i
weryfikatorem PKCE, który zostaje na serwerze, zapieczętowany razem z sekretem
aplikacji. Żaden state, kod, weryfikator ani token nie trafia do logów, a
autoryzacji nie można rozpocząć ani dokończyć podczas podszywania się pod członka.

## Gdzie wolno wysłać klucz { #where-a-key-may-be-sent }

Własne API providera to stały adres i klucz zapisany dla tego providera może tam
trafić. Kilka formularzy przyjmuje zamiast tego adres obok klucza, wpisywany przez
tego, kto je edytuje: endpoint profilu modelu, endpoint embeddingów kolekcji,
połączenie z usługą, usługę sandboxa, zdalnego agenta, gateway agenta kodującego, hostowaną
usługę albo proxy przeglądarki oraz daemona `computerd`. Widzieć klucz to nie to samo co go odczytać,
więc adres wpisany obok klucza musi być zapisany razem z jego wartością.

Te adresy to **endpointy** klucza: bazowe URL-e podawane razem z wartością, przy
dodaniu klucza albo zastąpieniu jego wartości, i widoczne na liście w vaulcie.
Żądanie wychodzi z kluczem tylko pod jednym z nich, dopasowanym po schemacie,
hoście, porcie i pełnych segmentach ścieżki, więc
`https://gateway.example.com/v1/acct-1` nie obejmuje `.../acct-2`. Zmiana
endpointów bez wartości jest odrzucana dla każdej roli, a wpis w audycie podaje
ich hosty. Klucz dodany z formularza obok adresu jest zapisywany dla tego adresu.

## Gdzie są używane { #where-they-are-used }

**Providerzy modeli.** Nazywani przez [profil modelu](models.md). Wydatek jest
przypisywany do sekretu, do którego rozwiązał się dany run, i tak właśnie pytanie
„który klucz kosztuje najwięcej" dostaje odpowiedź. Przypisanie klucza do profilu
pożycza go każdemu, kto na nim działa, więc utworzenie lub edycja profilu - jego
klucza albo endpointu - wymaga `secrets:view` na tym kluczu, a własny endpoint
profilu musi być [taki, dla którego klucz jest zapisany](#where-a-key-may-be-sent). Usunięty klucz
zostawia swoje profile oznaczone `missing_key`, dopóki nie dostaną innego, także
profil przed gatewayem. Bez klucza dalej działa tylko profil celowo zapisany bez
klucza ([Profil bez klucza](models.md#a-profile-without-a-key)).

**Połączenia usług.** Połączenie embeddingowe w stylu zgodnym z OpenAI może wskazywać klucz z
vaultu, klucz API o przeznaczeniu `openai_compatible`. Tylko połączenie należące do organizacji może go
mieć; połączenie ogólnowdrożeniowe jest bezkluczowe. Przypięcie klucza to jego użyczenie, jak przy
profilu modelu: jego wybór, przy tworzeniu i przy każdej zmianie klucza, wymaga `secrets:view` na tym
kluczu. Usunięty klucz sprawia, że połączenie odmawia z nazwą zamiast wysyłać żądania bez niego, a
wartość klucza nigdy nie trafia do wiersza połączenia, jego odpowiedzi API ani wpisów audytu. Rotacja
wartości w miejscu nie testuje połączenia ponownie.

**Zamiana mowy na tekst.** Klucz API, którego przeznaczeniem jest dostawca,
wskazany po identyfikatorze obok dostawcy i modelu wszędzie tam, gdzie
konfiguruje się zamianę mowy na tekst: w domyślnym ustawieniu organizacji,
w nadpisaniu agenta i we własnej parze bota kanału. Nic nie wyszukuje klucza
w czasie działania. Klucz organizacji i bota musi być widoczny dla organizacji;
klucz agenta podlega regule pożyczania — publikujący musi go widzieć.
[Zapis zużycia](ml-services.md#what-is-recorded) każdej transkrypcji wskazuje
klucz, z którym ją wysłano. Zobacz
[do którego silnika trafia nagranie](ml-services.md#which-engine-a-recording-reaches).
Lista agentów używających klucza nie pokazuje tego użycia.

**Rozmowy głosowe.** Klucz, z którym prowadzona jest
[rozmowa głosowa](voice.md), jest wskazany na karcie Głos (Voice) agenta, obok
providera i modelu realtime. Jego przeznaczeniem musi być ten provider, a jego
rodzajem rodzaj tego providera: `api_key` albo, dla Azure, sekret
`azure_openai`, który niesie też endpoint i wersję API. Podlega regule
pożyczania — publikujący musi go widzieć — i nic nie wyszukuje klucza w czasie
działania. Klucz jest odpieczętowywany, by otworzyć rozmowę, i nigdy nie trafia
do przeglądarki: serwer odpowiada na ofertę WebRTC i żaden sekret klienta nie
jest wydawany.

Aby rozłączyć rozmowę, której proces padł, sprzątanie rozmów głosowych czyta go
przez `OrganizationSecretService.voice_call_key`, czytnik, którego tekst jawny
trafia do endpointu rozłączania providera i nigdzie indziej. Wiersz rozmowy
przechowuje tylko identyfikator klucza, a usunięty klucz sprawia, że agent nie
może odbierać rozmów, dopóki nie zostanie wybrany inny.

**Capabilities.** Capability deklaruje, że potrzebuje poświadczenia danego
*rodzaju* — nigdy konkretnej instancji. Kod mówi „potrzebuję klucza API";
`secret_id` w bindingu mówi, którego. Gdy binding wskazuje usługę, dla której jest
klucz - wybranego providera albo jedyną usługę capability, na przykład LlamaParse -
publikacja odrzuca klucz zapisany dla innej usługi, bo przy każdym wywołaniu
trafiałby do niewłaściwego providera. Klucz `custom`, a takim jest każdy klucz
zapisany przed wprowadzeniem przeznaczeń, jest akceptowany. Zobacz
[katalog capabilities](reference/capabilities.md#what-a-binding-may-change).

**Połączenia MCP.** Tokeny bearer i ładunki OAuth, pieczętowane dla organizacji
albo dla członka. Zobacz [MCP](mcp.md#authentication).
[Zarchiwizowane](mcp.md#archiving-a-connection) połączenie zachowuje zapieczętowane
poświadczenie i porzuca trwające logowanie; usunięcie go usuwa poświadczenie.

<a id="connected-accounts"></a>

**Podłączone konta.** Konto Google, jako które czyta folder
[wirtualnego terminala](reference/capabilities.md#mirage), podłączone na stronie
vaulta. Osoba podłącza własne konta, a agent montujący „własne konta każdej osoby”
znajduje je, gdy ta osoba z nim rozmawia. Konta organizacji wymagają `mcp:manage`
do podłączenia lub odłączenia i `connections:view` do wyświetlenia listy, a folder
wskazuje jedno z nich po id. Zgoda używa sekretu `google_oauth_app` organizacji i
prosi naraz o Dysk, Gmail, Kalendarz, Dokumenty, Arkusze i Prezentacje. Google
pozwala odmówić dowolnego z nich, a folder, który potrzebuje odmówionego, mówi o
tym. Zgoda to payload OAuth zapieczętowany jak w połączeniu MCP, a odpowiedź
podaje adres konta i przyznane zakresy, nigdy token.

**Boty kanałów.** Każde poświadczenie w wierszu, zapieczętowane dla organizacji
bota jednym wspólnym `key_version`: token bota, signing secret i app token
aplikacji Slacka oraz wspólny sekret, wobec którego uwierzytelniany jest
przychodzący webhook — `X-Telegram-Bot-Api-Secret-Token` Telegrama, token
wychodzącego webhooka Mattermosta, app secret i verify token bota WhatsApp oraz App Secret bota Feishu lub Lark oraz tylko dla webhooków zapieczętowany z nim Verification Token i osobny Encrypt Key. Zobacz [Kanały](channels.md).

**Wyzwalacze zdarzeń.** Sekret, wobec którego weryfikowany jest przychodzący
webhook wyzwalacza zdarzeń — klucz HMAC GitHuba albo signing secret wysyłany
przez przekaźnik pocztowy lub API — zapieczętowany dla organizacji i zapisany
bezpośrednio w wierszu wyzwalacza razem z `key_version`, który go zapieczętował,
w tym samym kształcie co signing secret bota kanału. Nigdy nie jest zwracany ani
logowany jawnie; weryfikacja odpieczętowuje go, porównuje w stałym czasie,
a dostarczenie, które się nie powiedzie, to 403. Zobacz
[Pojęcia](concepts.md#trigger).

**Webhooki workflow.** Klucz HMAC, którym podpisywane są dostarczenia webhooka
workflow, wygenerowany przez platformę, zapieczętowany dla organizacji i
przechowywany w wierszu webhooka razem z jego `key_version`. Jest pokazywany raz, gdy
jest tworzony albo wymieniany, i nigdy więcej; rotacja klucza głównego przepakowuje go
razem z resztą. Zobacz [Workflow](workflows.md#a-webhook-or-a-schedule).

**Embedy.** Widget `jwt` weryfikuje tokeny odwiedzających wobec signing secretu
HS256, który trzyma backend klienta. Jest zapieczętowany dla organizacji agenta
i zapisuje swój `key_version` jak każdy inny zapieczętowany wiersz, więc rotacja
klucza głównego może go przepakować przez `rewrap`, a widget dalej weryfikuje —
podczas gdy embed, który nie zapisałby swojej wersji, nie dałby się już nigdy
otworzyć po rotacji.

Wiersz z kilkoma kolumnami szyfrogramów — cztery u bota kanału, jedna u embeda —
pieczętuje je przez `vault.seal_fields`, które pieczętuje każde pole jedną wersją
i zwraca tę wersję do zapisania: to jedyny sposób zapisania takiego wiersza, więc
„brak kolumny z wersją" i „zresetuj jedno pole do v1" nie dają się napisać
ręcznie.

**Usługi stron trzecich.** Niewielki katalog usług, do których organizacja może
przynieść własny klucz:

| Usługa | Używana przez |
|---|---|
| Tavily | [`web_research`](reference/capabilities.md#web-search) |
| Brave Search | `web_research` |
| Exa | `web_research` |
| Logfire | [Obserwowalność](reference/spec.md#observability) per agent — ślady do osobnego projektu |
| LlamaParse | Parsowanie PDF-ów, rozliczane na własny klucz organizacji |
| Docling Serve (cel `docling`) | Parsowanie dokumentów na Docling Serve hostowanym przez organizację; klucz jest opcjonalny, należy do połączenia należącego do organizacji i jest wysyłany jako `X-Api-Key` |
| ElevenLabs | [`text_to_speech`](reference/capabilities.md#text-to-speech) — mowa głosami z konta ElevenLabs organizacji |
| BytePlus ModelArk | [`video_generation`](reference/capabilities.md#video-generation) — modele wideo Seedance od ByteDance |
| Giky API | [`video_generation`](reference/capabilities.md#video-generation) — model wideo Wan od Alibaby, rozliczany na koncie Giky API |

## Co nigdy się nie zdarza { #what-never-happens }

!!! success "Cztery gwarancje, przypięte testami, a nie konwencją"

    Żadnego tekstu jawnego w odpowiedzi, w linii logu, we wpisie audytu ani
    w wyeksportowanym specu — a capability nigdy nie dowiaduje się, skąd wzięło
    się jej poświadczenie.

- **Żadna odpowiedź API nie zwraca tekstu jawnego.** Nie ma na to endpointu.
  Serwis, który jest właścicielem sekretów organizacji, ma dwóch czytelników,
  którzy go wydobywają, i żaden nie oddaje go wołającemu: czytelnik runnera,
  w trakcie budowania agenta, oraz czytelnik katalogu modeli, który zużywa token
  bearer na jedno wychodzące żądanie do providera i zwraca nazwy modeli, które
  wróciły. Nic poza tym serwisem nie otwiera sekretu — kiedyś robił to route
  listujący modele i to był właśnie defekt warstwowania.
- **Żadna linia logu ani wpis audytu nie zawiera tekstu jawnego.** Każde pole
  niosące sekret jest Pydanticowym `SecretStr`, więc dataclassy niosące
  poświadczenia maskują się same w reprze — a to jest droga, którą jawny klucz
  zwykle ucieka.
- **Żaden spec go nie niesie.** Wyeksportowany spec agenta odwołuje się do
  sekretów po id. To właśnie sprawia, że można go bezpiecznie zacommitować do
  repozytorium git klienta.
- **Capability nigdy nie dowiaduje się, skąd wzięło się jej poświadczenie**,
  a model nie widzi go w ogóle.

Te cztery są przypięte testami, a nie konwencją.

Dane uwierzytelniające, które ktoś wpisze albo wklei w czacie, nie są sekretem vaulta.
Bez guardraila są zapisywane z rozmową i wysyłane do modelu tak, jak je wpisano. Gdy
capability [zabezpieczeń](reference/capabilities.md#guardrails) ma włączone
`redact_secrets_in`, docierają do modelu i do zapisanej rozmowy jako znacznik. Dane
uwierzytelniające potrzebne agentowi należą do vaulta albo połączenia.

## Dostęp { #access }

| Uprawnienie | Daje |
|---|---|
| `secrets:view` | Zobaczenie, że sekret istnieje, jego rodzaju i etykiety |
| `secrets:create` | Zapisanie nowego sekretu |
| `secrets:edit` | Rotowanie, usuwanie |
| `mcp:manage` | Połączenia MCP organizacji i ich poświadczenia |
| `connections:manage` | Poświadczenia całej organizacji: integracje źródeł synchronizacji i hosty sandboxów |
| `models:manage` | Profile modeli: ich provider, endpoint i klucz |

Zakresy różnią się w zależności od roli — Owner edytuje dowolny sekret
w organizacji, Member edytuje tylko własne. Sekret można też udostępnić
konkretnemu członkowi albo agentowi przez resource grant, który poszerza dostęp
do tego jednego wiersza, nie awansując nikogo. Zobacz
[Uprawnienia](permissions.md).

Kolumna **Używany przez** w Vaulcie pokazuje wszystko, co teraz odwołuje się do
klucza: agentów, środowiska, rutyny, workflow, bazy wiedzy i ich źródła
synchronizacji, profile modeli, połączenia, boty kanałów i ustawienia samej
organizacji. Coś w prywatnej przestrzeni jednego członka, na przykład jego
obserwacja albo zadanie w jego czacie, widać tylko jako „obserwacja członka”, bez
nazwy i linku. Wszystko inne, czego nie możesz sam otworzyć, na przykład prywatny
workflow innego członka, widać jako „ukryty workflow”. Wcześniejsze uruchomienia opłacone kluczem nie liczą się jako użycie.

Klucz, do którego nic się nie odwołuje, jest proponowany do usunięcia, gdy
zapisano go ponad 30 dni temu. Zobacz
[Klucze API i klucze w vaulcie](governance.md#housekeeping-keys).

Rotowanie poświadczenia z sejfu używanego przez profil modelu z własnymi cenami
wymaga także uprawnienia `budgets:manage`.

## Operacje { #operations }

Kluczem głównym jest `VAULT_MASTER_KEY`. Spada z powrotem na `SECRET_KEY`, żeby
świeży checkout działał bez dodatkowej konfiguracji, a konfiguracja odrzuca
nieustawiony klucz wszędzie poza `local`/`development` — staging jest
pełnoprawnym wdrożeniem i rutynowo trzyma prawdziwe klucze providerów, więc
dostaje tę samą odmowę co produkcja.

!!! danger "Utrata każdego skonfigurowanego klucza oznacza, że każde zapisane poświadczenie przepadło"

    Nie ma ścieżki odzyskiwania ani kopii w depozycie: każdy sekret trzeba
    wprowadzić ręcznie od nowa. Zrób kopię zapasową klucza w miejscu, w którym
    nie leży kopia zapasowa bazy danych.

Rotacja jest operacją etapową, a `VAULT_MASTER_KEYS` jest formą etapową: mapą
JSON każdej wersji, która wciąż jest w użyciu. Najwyższa wersja pieczętuje nowe
sekrety; starsze utrzymują istniejące wiersze czytelnymi, dopóki nie zostaną
przepakowane. `key_version` w każdym zapieczętowanym wierszu zapisuje, która
wersja go opakowała, a poproszenie o wersję bez skonfigurowanego klucza kończy
się błędem nazywającym brakujący wpis, a nie ogólnym błędem odszyfrowania.

```bash
# 1. Configure both keys — the old one as the version that sealed today's rows,
#    the new one above it — and unset the single VAULT_MASTER_KEY.
#    VAULT_MASTER_KEYS={"1": "<old>", "2": "<new>"}
# 2. Prove every stored envelope opens before anything moves:
uv run agenticos cmd vault-rotate --dry-run
# 3. Re-wrap every sealed row to the new version:
uv run agenticos cmd vault-rotate
# 4. Once it reports zero failures, drop version 1 from VAULT_MASTER_KEYS.
```

!!! warning "Nie usuwaj starego klucza, dopóki `vault-rotate` nie zgłosi zera niepowodzeń"

    Wiersz, który zawiedzie, zostaje nazwany i zostawiony taki, jaki był,
    a komenda kończy się kodem niezerowym — usunięcie wersji 1 przy częściowej
    rotacji czyni te wiersze nieczytelnymi.

`vault-rotate` przechodzi po każdej tabeli trzymającej koperty i przesuwa
szyfrogramy wiersza razem z jego kolumną wersji albo nie przesuwa ich wcale.
Wiersz, który nie trzyma żadnej koperty, ale nazywa wersję — połączenie, którego
poświadczenia wyczyszczono — ma to wskazanie przesunięte na bieżącą wersję
również, więc następny zapieczętowany w nim sekret ląduje na kluczu, który
wciąż istnieje. Przepieczętowywany jest tylko opakowany klucz danych — ładunki
pozostają nietknięte i to właśnie czyni rotację tanią.

```bash
uv run agenticos cmd doctor    # says whether a dedicated key or the SECRET_KEY fallback seals the vault
```

`make platform-bootstrap BOOTSTRAP_API_KEY=sk-...` zapisuje za ciebie pierwszy
klucz providera. Zobacz [Konfigurację](configuration.md), żeby poznać zmienne
środowiskowe, oraz [listę kontrolną produkcji](configuration.md#production-checklist),
zanim wejdziesz na żywo z wygenerowaną wartością domyślną.

## Podsumowanie { #recap }

- **Jeden moduł**, `app/core/vault.py`. Nie ma drugiego mechanizmu, a dodanie go
  to defekt, który usunęły dwie migracje.
- Sekret jest pieczętowany własnym kluczem danych, opakowanym kluczem
  wyprowadzonym z klucza głównego **i ze scope'u właściciela** — więc szyfrogram
  nie może przenieść się między właścicielami.
- Sekret ma **rodzaj**, bo `aws_credentials` to cztery pola, z których jedno nie
  jest tajne.
- Cztery gwarancje, przypięte testami: żadnego tekstu jawnego w odpowiedzi,
  w logu, we wpisie audytu ani w wyeksportowanym specu.
- Rotacja jest **etapowa** — skonfiguruj obie wersje, `vault-rotate --dry-run`,
  zrotuj, a potem usuń stary klucz, gdy komenda zgłosi zero niepowodzeń.


Zgoda na źródło zewnętrznego agenta A2A obejmuje też generację autoryzacji wskazanego sekretu w sejfie. Podmiana wartości unieważnia przegląd mimo zachowania identyfikatora sekretu. Zmiana nazwy i konserwacja klucza szyfrowania zachowują tę generację. Istniejące zgody A2A po aktualizacji wymagają ponownego przeglądu.

## Copilot OAuth { #copilot-oauth-storage }

Osobiste tokeny OAuth Copilot trafiają do istniejącego magazynu poświadczeń modeli szyfrowanego dla użytkownika, bez zastępowania kluczem organizacji. Stan logowania jest związany z właścicielem, tenantem i agentem oraz wygasa w Redis; tokeny nie trafiają do odpowiedzi API ani audytu. Nowe logowanie, zmiana klucza i odłączenie zmieniają rewizję w bazie w tej samej transakcji. Metadane pozostają po usunięciu klucza, aby odrzucać starsze zgody; eksport danych właściciela obejmuje je bez wartości rewizji. Usuwa się je wraz z członkostwem lub użytkownikiem. Odłączenie usuwa lokalne poświadczenie; aplikację OAuth cofa się osobno w GitHub.

Przed każdym żądaniem modelu osobiste dane Copilota są sprawdzane względem zapisanej wersji połączenia. Odłączenie lub zastąpienie połączenia blokuje kolejne żądania aktywnego uruchomienia; wysłanego już żądania nie można wycofać.


## Przechowywanie klienta OAuth MCP { #mcp-oauth-client-storage }

Typ `mcp_oauth_client` szyfruje razem URL serwera, publiczny identyfikator klienta i opcjonalny sekret. Dodając go w Vault, wybierz przeznaczenie `custom`. W automatycznym logowaniu MCP uczestniczą wyłącznie instancje widoczne dla organizacji. Baza przechowuje znormalizowaną tożsamość serwera do jednoznacznego dopasowania; nigdy nie zapisuje sekretu klienta jawnym tekstem. Udostępnienie prywatnego klienta całej organizacji jest odrzucane, jeśli miejsce dla tego serwera zajmuje już inny klient.

Osobiste autoryzacje OAuth zapisują organizację źródłową, identyfikator sekretu i generację autoryzacji we własnym zaszyfrowanym ładunku. Rotacja, usunięcie lub utrata widoczności źródła dla organizacji unieważnia te autoryzacje. Zachowanie połączeń opisują [współdzielone klienty OAuth MCP](mcp.md#shared-mcp-oauth-clients).

Klucze prywatnych profili zarządzanej przeglądarki używają `VaultScope.user`; zaszyfrowana koperta zawiera też organizację, połączenie i logiczną tożsamość profilu. Nie są sekretami organizacji i nie trafiają do specyfikacji, odpowiedzi API ani audytu. Rotacja Vault obejmuje potwierdzenia sprzątania osieroconych profili oraz profile aktywne. Zaszyfrowane archiwum pozostaje w magazynie sandboxd; [uśpienie i usuwanie przeglądarki](sandbox.md#state-after-browser-and-desktop-sleep) opisują jego czas życia.

Automatycznie zapisane poświadczenie sandboxa wdrożenia ma zastrzeżoną nazwę w Vault. Zwykłe tworzenie, zmiana nazwy i ręczna rotacja nie mogą przejąć ani zmienić tej tożsamości; konfiguracja wdrożenia rotuje ją zaufaną ścieżką. Jest akceptowana wyłącznie dla znanych lokalnych URL sandboxd tego wdrożenia, także podczas testowania i rozwiązywania połączeń przy uruchomieniu. Zdalny host wymaga osobnego, jawnie wybranego wpisu Vault, nawet gdy operator celowo ustawi jednakowe wartości tokenów. Odpięcie poświadczenia połączenia nadal jest możliwe i uniemożliwia jego użycie. Starsze wpisy przemianowane przed tą ochroną nie mają niezmiennego oznaczenia pochodzenia i nie można ich wstecznie uznać za automatyczne.
