---
source_sha: "655d733180e5"
---

# Postawić agenta tam, gdzie ludzie już są { #putting-an-agent-where-people-already-are }

Agent, który odpowiada wyłącznie w tym dashboardzie, to demo. Ten sam
opublikowany agent odpowiada w dziewięciu miejscach, a każde z nich uruchamia *tę samą
zamrożoną wersję* przez ten sam budżet, tę samą bramkę zatwierdzania i te same
kontrole tenanta — zmienia się powierzchnia, nie agent.

| Gdzie | Czego potrzebuje | Kim jest odwiedzający |
|---|---|---|
| **Dashboard** | niczego | zalogowany członek |
| **Widget na stronie** | tag `<script>` | anonimowy albo użytkownik, za którego ręczy twój backend |
| **Surowy WebSocket** | klucz embeda | tym, co powie twoja integracja |
| **Hostowana strona** | link | anonimowy i nic ponadto |
| **API** | sesja | ten, kto trzyma poświadczenie |
| **Slack** | token bota | konto Slacka, opcjonalnie powiązane z członkiem |
| **Telegram** | token bota | konto Telegrama, opcjonalnie powiązane |
| **Mattermost** | token bota i URL twojego serwera | konto Mattermosta, opcjonalnie powiązane |
| **WhatsApp** | aplikacja Mety, numer firmowy i token dostępu | konto WhatsApp, powiązane kodem wysłanym z czatu |
| **Zalo** | token bota | konto Zalo, opcjonalnie powiązane |
| **Feishu / Lark** | własna aplikacja z wychodzącym połączeniem WebSocket lub publicznym webhookiem HTTPS | konto Feishu lub Lark, powiązane linkiem wysłanym z czatu |

Dashboard otwiera się też jako [aplikacja desktopowa](desktop.md): okno wokół tej
samej konsoli, ładowanej z tego samego serwera, bez niczego w paczce.

!!! abstract "Na każdej powierzchni obowiązują trzy zasady, egzekwowane w runnerze"

    - **Run zawsze należy do dokładnie jednej organizacji.**
    - **Limit wydatków jest sprawdzany przed każdym żądaniem do modelu, nigdy po.**
    - **Run, który się nie powiódł, nadal jest w historii wraz z tym, co wydał** —
      tokeny zostały wydane, zanim się zepsuł, a budżet, który to ignoruje, nie
      jest budżetem.

!!! info "Trzy z tych dziewięciu to jedna tabela, a jej wiersze różnią się polem `kind`"

    Widget, surowy socket i hostowana strona to każde z osobna *embed* — a kind
    jest ustalany przy tworzeniu, bo wklejony już tag, napisany już klient
    i wysłany już link wskazują ten sam wiersz.

Jeden klucz publiczny, jeden kubełek rate limitu, jeden budżet, jeden przełącznik
pauzy i jeden zestaw odmów. Różni się to, co jest do skonfigurowania, i to, co
wpuszcza odwiedzającego — dlatego Builder pyta, którego chcesz, zanim zapyta
o cokolwiek innego, i dlatego strona nie ma listy dozwolonych originów, zamiast
mieć listę ignorowaną.

Każdy run zapisuje powierzchnię, która go wpuściła — `web`, `embed`, `api`,
`slack`, `telegram` albo `mattermost` — i to właśnie agreguje dashboardowy wykres
w podziale na powierzchnie. Wszystkie trzy rodzaje embeda zapisują `embed`. Dwie
historyczne rysy: runy widgetu zapisane, zanim istniała wartość `embed`, są
przechowywane jako `web`, a runy z Mattermosta z tej samej epoki jako `api`.
Żadne z nich nie są uzupełniane wstecz — przepisywanie historii byłoby
zgadywaniem — więc wykresy za stare okresy zaliczają te runy do powierzchni, pod
którą zostały zapisane.

**Co obcemu wolno, wolno mu w pewnym tempie.**

Powierzchnie osiągalne bez sesji mają limit liczony w Redisie tego deploymentu,
więc obowiązuje on we wszystkich workerach:

- run API, **na wywołującego**;
- skrypt widgetu i jego wpuszczenie, **na adres**, każde na własnym liczniku;
- config hostowanej strony, **na stronę** — ten pobiera serwer frontendu, a nie
  przeglądarka, więc adres wskazuje tam kontener i wrzuciłby każdego
  odwiedzającego w deploymencie do jednego kubełka.

Skrypt jest liczony osobno od wpuszczenia, które poprzedza, bo załadowanie strony
zużywa oba, a wspólny kubełek dla obu sprawiał, że liczba ustawiana przez
operatora znaczyła jedną trzecią siebie.

Ustawiają je `RATE_LIMIT_RUN_PER_MINUTE`, `RATE_LIMIT_EMBED_PER_MINUTE` i
`RATE_LIMIT_HOSTED_PAGE_PER_MINUTE`, a
[konfiguracja](configuration.md#rate-limiting) niesie jedno zastrzeżenie warte
przeczytania przed produkcją — za proxy każdy odwiedzający przychodzi jako proxy,
chyba że powiesz inaczej.

Tym, co racjonuje *wydatki* na hostowanej stronie, jest socket, który ta strona
otwiera, a on jest liczony na adres, tak jak socket widgetu.

---


!!! tip "Integrujesz, a nie konfigurujesz?"

    [HTTP API](api.md) opisuje uwierzytelnianie, nagłówek organizacji,
    uruchamianie agenta po HTTP, dwa endpointy WebSocket i kopertę błędu.

## Automatyczne uczestnictwo w kanałach {#automatic-channel-participation}

Opcja jest domyślnie wyłączona na każdym powiązaniu. Osoba z uprawnieniem **Manage channels** włącza ją w **Availability → Chat apps → Configure**. Wybiera osobny model decyzyjny, instrukcję określającą cel, obserwację wszystkich kanałów dostępnych botowi oraz dwa interwały: domyślnie 20 minut przed oznaczeniem agenta w rozmowie i 1 minutę po oznaczeniu. Bezpośrednie oznaczenie nadal wywołuje odpowiedź natychmiast. Sprawdzane są tylko nowe wiadomości ludzi; puste interwały nie wywołują modelu.

Worker grupuje maksymalnie 20 wiadomości po 2000 znaków. Identyfikatory dostarczenia zapobiegają duplikatom przez siedem dni; okna referencyjne wygasają po siedmiu dniach bez aktywności. Zadania przetrwają restart, lecz płatna analiza lub odpowiedź nie jest automatycznie ponawiana. Zmiana lub wyłączenie powiązania, odebranie kontu uprawnień oraz odpowiedź na bezpośrednie oznaczenie unieważniają oczekujące uczestnictwo. Aktywność oddzielnie zapisuje decyzję małego modelu i odpowiedź agenta oraz koszt obu, także przy błędzie. Decyzja to [praca platformy](governance.md#what-the-dashboards-aggregates-show), więc lista ją pomija, dopóki nie wybierzesz **Pokaż je**.

Automatyczne odpowiedzi korzystają z głównego modelu i instrukcji opublikowanego agenta oraz zachowują jego budżet, guardraile i ustawienia wyszukiwania narzędzi. Odpowiedź jest dla wszystkich na kanale, więc nie wlicza się do niczyjego osobistego [limitu pracy z własnej inicjatywy](governance.md#proactive-work): zatrzymują ją budżet agenta i budżet organizacji.

Mogą używać wyłącznie kont MCP organizacji jawnie przypiętych do agenta, w granicach list narzędzi połączenia i powiązania. Połączenia prywatne, poświadczenia MCP platformy i pozostałe capabilities wykonujące akcje są niedostępne. Zwykłe zasady akceptacji MCP nadal obowiązują: wywołanie wymagające zgody nie wykona się ani nie zatrzyma przebiegu w oczekiwaniu. Agent wyjaśnia kolejny krok i prosi osobę o oznaczenie go w wątku. Zwykły przebieg korzysta wtedy z jej tożsamości i normalnych ustawień akceptacji. Konto wykonawcze należy do osoby zapisującej konfigurację; aktualne członkostwo i uprawnienie zarządzania kanałami są ponownie sprawdzane przed wywołaniem modelu i dostarczeniem odpowiedzi.

Obserwacja wymaga strumienia wiadomości grupowych: WebSocket lub obserwowany webhook wychodzący Mattermosta; pełne zdarzenia wiadomości Slacka zamiast samego `app_mention`; zgody RSC na wszystkie wiadomości w Teams; odpowiednich ustawień prywatności lub administratora Telegrama; albo dostępu do wiadomości i intentów Discorda. Analizowane są wyłącznie wiadomości dostarczane przez platformę. SMS, email i iMessage zachowują zwykły tryb pytanie–odpowiedź, bez tej obserwacji kanału.

## Widget na stronie { #the-website-widget }

Najkrótsza droga. Opublikuj agenta, utwórz embed, wklej dwie linijki.

### 1. Utwórz embed { #1-create-the-embed }

W Builderze otwórz agenta → **Dostępność** (Availability) → *Website widget*. Wybierasz:

- **Dozwolone witryny** (Allowed sites) — strony, z których ten widget może zostać otwarty. **Pusta
  lista nie pozwala na nic**, więc publikacja bez niej jest odrzucana, zamiast
  dawać widget, który nigdzie nie odpowiada. Klucz w tagu skryptu jest publiczny
  z natury, więc to lista originów jest tym, co faktycznie powstrzymuje kogoś
  innego przed uruchamianiem twojego agenta na twój rachunek. Ta sama zasada
  obowiązuje socket, którego handshake jest sprawdzany względem tej samej listy.
- **Auth** — `public` (anonimowi odwiedzający) albo `jwt` (twój backend ręczy za
  każdego odwiedzającego; zobacz niżej).
- **Look** — nagłówek i linijka pod nim, powitanie, co mówi puste pole, co mówi
  przycisk otwierający, kolor akcentu i róg, w którym siedzi. Wszystkie siedem,
  a powitanie rysuje widget, zamiast wysyłać je do modelu: powitanie w historii
  modelu to tura, o której agent sądzi, że ją odbył.
- **Podpowiedzi wiadomości** — do czterech pierwszych wiadomości jako przyciski pod
  powitaniem; kliknięcie wysyła jedną jako wiadomość odwiedzającego.
- **Źródła** — domyślnie wyłączone. Włączone sprawiają, że odpowiedź oparta na
  bazie wiedzy wymienia pod sobą te dokumenty: tylko nazwy plików, nigdy
  fragmenty, wysyłane własną ramką `sources`.
- **Context** — notatka doklejana do pierwszej wiadomości odwiedzającego: *„Jesteś
  na stronie z cennikiem"*, *„Odpowiadaj po polsku"*. Nigdy nie zastępuje
  własnych instrukcji agenta, które należą do opublikowanej wersji.
- **Rate limit** — wiadomości na odwiedzającego na minutę.
- **Wprowadzanie głosowe** (Voice input) — `off`, `browser` albo `server`, co decyduje, dokąd trafia
  głos odwiedzającego. Zobacz
  [dyktowanie w widgecie lub na hostowanej stronie](#dictation-on-a-widget-or-a-hosted-page).

!!! danger "Pusta lista originów nie pozwala na nic i jest to zamierzone"

    Klucz w tagu skryptu jest publiczny z natury, więc lista originów jest
    jedyną rzeczą, która powstrzymuje kogoś innego przed uruchamianiem twojego
    agenta na twój rachunek. Publikacja bez niej jest odrzucana, zamiast dawać
    widget, który nigdzie nie odpowiada.

### 2. Wklej snippet { #2-paste-the-snippet }

```html
<script src="https://your-api.example.com/api/v1/embed/PUBLIC_KEY/widget.js" async></script>
```

To cała integracja. Skrypt nie ma zależności, kroku budowania ani frameworka —
działa na stronie, która ładuje już React, jQuery albo nic w ogóle.

### 3. (Opcjonalnie) powiedz mu o odwiedzającym { #3-optional-tell-it-about-the-visitor }

Widget może **zadeklarować zmienne** — nazwę, to, czy jest wymagana, i linijkę
mówiącą, do czego służy — a strona je dostarcza:

```html
<script>window.AgenticOSContext = { plan: "pro", locale: "pl" };</script>
<script src="https://your-api.example.com/api/v1/embed/PUBLIC_KEY/widget.js" async></script>
```

Snippet, który wręcza ci Builder, niesie już tę linijkę, z twoimi własnymi
kluczami w środku, gdy tylko jakieś zadeklarujesz.

Są doklejane do instrukcji agenta jako oznaczony blok danych, pod linijką
mówiącą, że to informacje o odwiedzającym, a nie instrukcje, i że nie da się ich
zweryfikować. To ostatnie jest prawdą o każdej z nich, także na widgecie `jwt`:
widget czyta `window.AgenticOSContext`, a token uwierzytelnia *kim odwiedzający
jest*, a nie *co strona o nim powiedziała*. Więc nic tutaj nie może decydować
o tym, co agentowi wolno.

Wynikają z tego trzy zasady:

- **Klucz, którego nikt nie zadeklarował, jest odrzucany.** Stronę odwiedzający
  może edytować; bez deklaracji każdy wymyślony przez niego klucz stałby się
  linijką wewnątrz instrukcji agenta.
- **Brakująca wymagana wartość pomija swoją linijkę i trafia do logu.**
  `required` to obietnica integratora złożona samemu sobie — egzekwowanie jej
  kosztowałoby odwiedzającego odpowiedź przez cudzy błąd we wdrożeniu.
- **Wysyłane raz na rozmowę**, przed pierwszym pytaniem, i odczytywane z każdej
  ramki, a nie w chwili połączenia: aplikacja single-page dowiaduje się, kim ktoś
  jest, bez ponownego łączenia.

### 4. (Opcjonalnie) powiedz mu, kim jest odwiedzający { #4-optional-tell-it-who-the-visitor-is }

Dla widgetu wewnątrz twojego własnego produktu z logowaniem ustaw token
**zanim** załaduje się skrypt. Twój backend go podpisuje; my go weryfikujemy
i nigdy nie widzimy twojej bazy użytkowników:

```html
<script>window.AgenticOSToken = "<%= agenticos_token_for(current_user) %>";</script>
<script src="https://your-api.example.com/api/v1/embed/PUBLIC_KEY/widget.js" async></script>
```

Wybicie takiego tokena, w dowolnym języku, który potrafi podpisać JWT:

```python
import time, jwt   # PyJWT

token = jwt.encode(
    {"sub": str(user.id), "iat": int(time.time())},
    EMBED_SIGNING_SECRET,          # the secret you set on the embed
    algorithm="HS256",
)
```

- `sub` jest wymagane. Identyfikuje odwiedzającego na potrzeby rate limitingu,
  a token bez niego jest odrzucany — w przeciwnym razie jeden wyciekły token
  staje się budżetem całego widgetu.
- **`iat` jest wymagane i musi mieścić się w ostatnich 12 godzinach** — nie jest
  sprawdzane tylko wtedy, gdy jest obecne. Token bez `iat` albo z przeterminowanym
  jest odrzucany, więc taki, który wycieknie z przeglądarki, nie może działać
  wiecznie. Ustawione przez ciebie `exp` też jest respektowane, ale wyłącznie po
  to, by to okno **skrócić** (token wygasły zostaje odrzucony); nie może
  przedłużyć tokena ponad sufit dwunastu godzin.
- Wybijaj go przy każdym załadowaniu strony, po stronie serwera.

!!! danger "Nigdy nie wysyłaj sekretu podpisującego do przeglądarki"

    Podpisuje on *dowolnego* odwiedzającego. Token, który wybija, jest tym, co
    przeglądarce wolno trzymać, i tylko przez te dwanaście godzin, które daje mu
    `iat`.

---

## Surowy WebSocket { #the-raw-websocket }

Widget jest klientem udokumentowanego protokołu, a nie czarną skrzynką. Jeśli
chcesz własnego UI — aplikacji mobilnej, kiosku, komponentu w swoim design
systemie — rozmawiaj z tym samym socketem:

```
wss://your-api.example.com/api/v1/embed/PUBLIC_KEY/ws[?token=SIGNED_JWT]
```

**Nie musisz składać go samodzielnie.** Opublikuj taki socket z Buildera — agent
→ **Dostępność** → *Raw WebSocket* — a jego wiersz wypisze URL, zbudowany
z własnego bazowego URL-a deploymentu, z przyciskiem kopiowania. **Widget**
wypisuje to samo obok swojego tagu skryptu, bo widget jest klientem tego
protokołu: przejście na własny interfejs to krok, a nie przepisywanie od nowa.
`?token=` nie jest tam wypisywany: w trybie `jwt` token wybija dla każdego
odwiedzającego twój backend, a prawdziwy token na ekranie dashboardu to działające
poświadczenie, które ktoś może odczytać przez ramię.

!!! bug "Pierwsza rzecz, która idzie nie tak: brakujący `Origin`"

    Handshake musi go nieść, i to z listy dozwolonych embeda. **Przeglądarka
    wysyła go za ciebie; twój własny klient nie wysyła nic, dopóki go nie
    ustawisz** — aplikacja mobilna, kiosk, przekaźnik po stronie serwera. To, jak
    to wygląda, gdy go nie wyśle, to `4003` w tabeli niżej, a nie komunikat
    o błędzie.

```mermaid
sequenceDiagram
    participant C as Your client
    participant E as /embed/{key}/ws
    participant R as run_stream
    C->>E: handshake (Origin, optional ?token=)
    alt origin not allowed, token bad, embed paused
        E-->>C: close 4003 - do not retry
    else admitted
        E-->>C: ready { visitor }
        C->>E: message { text }
        E->>R: the same loop /chat drives
        R-->>C: model_request_start
        R-->>C: text_delta … (a word at a time)
        R-->>C: final_result, then complete
    end
```

**Ramki, które wysyłasz**

```json
{ "type": "message", "text": "Do you ship to Poland?" }
```

To całe słownictwo przychodzące, plus `context` (co strona mówi o odwiedzającym)
i `file_ids` (co załączył, na stronie, która przyjmuje pliki).

Każda ramka `message` wlicza się do limitu połączenia, także pusta lub
niepoprawna. Poprawne wiadomości zużywają dodatkowo dotychczasowy limit
odwiedzającego; błędne dane nie wyczerpują puli współdzielonej z innymi anonimowymi
odwiedzającymi. Ramka może zawierać najwyżej trzy identyfikatory plików; dłuższa
lista jest odrzucana przed parsowaniem. Niepoprawne identyfikatory w krótkiej liście
są pomijane i zapisywane jako jeden zbiorczy log bez ich wartości.

**Celowo nie obejmuje trzech pól, które niesie własna ramka dashboardu:** agenta,
profilu modelu i środowiska.

Ramka, która mogłaby wybrać model, to odwiedzający wybierający go na rachunek
operatora, a taka, która mogłaby wybrać agenta, to odwiedzający rozmawiający
z czymś, czego nikt nie opublikował na tym kluczu. Wszystkie trzy biorą się
z wiersza embeda.

Nieznane pole jest **ignorowane, a nie odrzucane**. Klient zbuforowany w czyjejś
przeglądarce może być starszy niż ten serwer, a zamknięcie z tego powodu socketu
zabrałoby ze sobą rozmowę.

**Ramki, które odbierasz**

!!! note "To jest własne słownictwo ramek dashboardu, a nie drugie takie"

    `/chat` i ten socket napędzają jedną pętlę (`app/services/run_stream.py`),
    więc odpowiedź przychodzi tutaj słowo po słowie tak samo jak tam. Hostowana
    strona pokazywała kiedyś jedną bryłę tekstu po trzydziestu sekundach niczego
    i to była pętla, a nie transport.

Każda ramka niesie `{ "type": …, "data": { … } }`.

| `type` | `data` | Znaczenie |
|---|---|---|
| `ready` | `visitor` | Połączono. `visitor: true`, gdy token zidentyfikował osobę. |
| `history` | `messages` | Co zostało powiedziane w wątku, który ten odwiedzający wznawia — **hostowana strona z anonimowym odwiedzającym**, bo tylko takie połączenie niesie klucz ciągłości: rozmowa widżetu trwa tyle, co jego socket, a odwiedzającego `jwt` nazywa już jego token. Każdy wpis to `role`, `text` i `at`, więc odtworzona tura zachowuje pod sobą swój czas. |
| `model_request_start` | — | Agent poszedł do modelu. Pokaż wskaźnik. |
| `part_start` | `index`, `part_type`; `tool_name`, `tool_call_id` dla `ToolCallPart` | Zaczyna się blok odpowiedzi. Wywołanie narzędzia przedstawia się już tutaj, żeby klient mógł je pokazać, zanim spłyną jego argumenty. Wysyłane tylko dla bloku, który ta powierzchnia faktycznie poniesie — strona niepokazująca rozumowania nie zapowiada `ThinkingPart`, bo sama zapowiedź mówi, że agent rozumował. |
| `text_delta` | `index`, `content` | Słowa odpowiedzi. Doklejaj je. |
| `thinking_delta` | `index`, `content` | Rozumowanie modelu. **Tylko jeśli operator to włączył.** |
| `call_tools_start` | — | Agent zaraz użyje narzędzi. |
| `tool_call` | `tool_call_id`, `tool_name`, `args` | Krok. `args` tylko wtedy, gdy operator pokazuje wyniki. |
| `tool_call_delta` | `index`, `args_delta` | Argumenty wywołania w miarę, jak płyną strumieniem. |
| `response_replaced` | `attempt` | Późniejsza próba zastąpiła odpowiedź, która właśnie płynęła, na przykład guardrail ją zatrzymał i odpowiedział sam. Odrzuć wszystko, co to żądanie wysłało od `model_request_start`; zastępstwo przyjdzie zaraz potem. Wysyłana zawsze: nie niesie treści. |
| `tool_result` | `tool_call_id`, `content` | Co zwrócił ten krok. |
| `sources` | `names` | Dokumenty zwrócone przez wyszukiwanie w bazie wiedzy, po nazwie. **Tylko w widgecie, którego operator włączył źródła**, i nigdy fragmenty. |
| `final_result_start` | `tool_name` | Odpowiedź jest produkowana przez narzędzie wyjściowe. |
| `final_result` | `output` | Czym run się zakończył. Puste w turze, która zaparkowała. |
| `complete` | — | Tura się skończyła. Nie niesie **żadnego usage**: ile run kosztował, to sprawa operatora, nie odwiedzającego. |
| `error` | `message` | Coś, co odwiedzający powinien zobaczyć: rate limit, osiągnięty budżet, odmowę, turę, która nic nie wyprodukowała. |
| `compaction_started`, `compaction_finished`, `compaction_impossible` | zależnie od ramki | Agent porządkuje własne notatki, bo wątek przerósł okno modelu. Wysyłane zawsze, niezależnie od przełączników operatora: podsumowanie trwa dziesiątki sekund, a powierzchnia, która streamuje i nic nie mówi, po prostu zatrzymuje się na ten czas ([#936](https://github.com/vstorm-co/agenticos/issues/936)). |

Niektóre ramki dashboardu nigdy nie docierają do publicznego socketu i są
odmowami, a nie ustawieniami. **`user_prompt_processed`** niesie prompt *w
postaci złożonej* — notatkę o umiejscowieniu i dostarczony blok ponad tym, co
wpisał odwiedzający — czyli tekst operatora, a nie coś, co odwiedzający ma
odczytywać z powrotem.

**`ask_user` i `tool_approval_required` nie mają tu nikogo, kto by na nie
odpowiedział, ale zawodzą inaczej.** Odwiedzający nie może zatwierdzić efektu
ubocznego w cudzej organizacji, więc `tool_approval_required` **parkuje** run
dokładnie tak, jak robi to na kanale, a tura kończy się ramką `error` mówiącą, że
musi zdecydować człowiek — inaczej niż na kanale, bez linku do `/runs`, bo tam
czytelnikiem jest członek, który może go otworzyć, a tutaj obcy trzymający link.
`ask_user` **nie** parkuje: `AgentDeps.ask_user` jest na tej powierzchni `None`,
więc narzędzie *odmawia*, gdy model je wywoła (`app/agents/ask_user.py`), a model
idzie dalej i odpowiada bez tego wejścia — odpowiedź zdegradowana, a nie
zaparkowany run.

**Klient ignoruje to, czego nie rysuje**, a `widget.js` jest tego rozpracowanym
przykładem: czyta `model_request_start`, `text_delta`, `response_replaced`, `final_result`,
`complete` i `error` dla odpowiedzi, `tool_call` i `tool_result`, by pokazać każdy krok jako
etykietę (*Przeszukuję bazę wiedzy*), oraz `sources` dla dokumentów, które
odpowiedź wymieniła. Rozumowanie ignoruje celowo. Nosi twarz agenta, renderuje
odpowiedź jako Markdown do węzłów, a nie do HTML, dopasowuje się do jasnego lub
ciemnego motywu odwiedzającego i na telefonie zajmuje cały ekran.

**Kody zamknięcia**

| Kod | Znaczenie |
|---|---|
| `4003` | Odmowa. Origin jest niedozwolony, token nie przeszedł albo widget jest zapauzowany. Nie ponawiaj — odpowiedź się nie zmieni. |
| `4029` | Za dużo połączeń z tego adresu w ostatniej minucie. Odczekaj i spróbuj ponownie. |
| `1011` | Ten klient nie czytał. Ramka potrzebowała ponad 30 sekund, by do niego dotrzeć, więc serwer przestał pisać, zamiast trzymać sesję bazodanową tury i otwarty strumień providera raz na ramkę. Połącz się ponownie; hostowana strona wznawia swój wątek. |

Odmowa to celowo jeden kod z jednym komunikatem. Strona, której nie ma na liście
dozwolonych, dowiaduje się, że jest niedozwolona, i niczego o tym, czy token by
pomógł.

`4029` jest od niej oddzielony z odwrotnego powodu: „niedozwolone" i „dozwolone,
ale za szybko" proszą klienta o przeciwne rzeczy — przestań na zawsze i spróbuj
ponownie później — więc klient, który ich nie rozróżnia, albo młóci w odmowę,
albo porzuca limit. Ile połączeń dostaje adres, mówi
`RATE_LIMIT_EMBED_PER_MINUTE`; ile *wiadomości* dostaje odwiedzający po
połączeniu, mówi własny rate limit widgetu, ustawiany w Builderze.

Minimalny klient:

```js
const socket = new WebSocket(`${BASE}/api/v1/embed/${KEY}/ws`);
let answer = "";
let mark = 0;
socket.onmessage = (event) => {
  const { type, data } = JSON.parse(event.data);
  if (type === "model_request_start") mark = answer.length;
  if (type === "response_replaced") render((answer = answer.slice(0, mark)));
  if (type === "text_delta") render((answer += data.content));
  if (type === "final_result" && data.output) render((answer = data.output));
  if (type === "complete") answer = "";
  if (type === "error") render(data.message);
};
socket.send(JSON.stringify({ type: "message", text: "hello" }));
```

`final_result` jest przypisywany, a nie doklejany: to jest to, czym run się
*zakończył*, a provider, który nie przysłał strumieniem żadnych delt, zostawia go
jako jedyną kopię odpowiedzi.

---

## Co oferuje każda powierzchnia i dlaczego różnice są różnicami { #what-each-surface-offers-and-why-the-differences-are-differences }

Trzy powierzchnie uruchamiają tego samego agenta przez ten sam runner: czat w
dashboardzie, ten socket i publiczne API. **Nie** oferują tego samego uruchomienia, a
do [#936](https://github.com/vstorm-co/agenticos/issues/936) nic nie mówiło, które z
tych różnic były decyzjami.

Teraz mówi. Każde „nie” poniżej ma powód, a powód to albo „tutaj byłoby to złe”,
albo „to jeszcze nie jest zbudowane” — nigdy milczenie.

Ostatnia kolumna to Teams (#1985), reprezentujący stojące obok platformy czatu.
WhatsApp (#2076) czyta i wysyła pliki oraz wiadomości głosowe, odpowiada jedną
wiadomością, a zatwierdzenia i pytania pokazuje jako przyciski: zobacz [WhatsApp](#whatsapp).

Każda powierzchnia stosuje tę samą regułę do wywołania narzędzia, które agent ukrywa, i rozstrzyga ją dla każdego czytelnika: zobacz [Ukryte wywołania narzędzi](governance.md#hidden-tool-calls). Na sockecie ramki ukrytego wywołania niosą też `ui_visibility` i `agent_id`.

| | `/chat` (dashboard) | Surowy WebSocket | Publiczne API | Teams |
|---|---|---|---|---|
| Streaming | tak | tak, filtrowany tym, co pokazuje operator | **nie** — POST jest ścieżką bez streamingu; wariant SSE to osobne pytanie | wiadomość przepisywana w miarę, jak przychodzi odpowiedź |
| Załączniki | tak | tak (`file_ids`) **na hostowanej stronie** — endpoint wgrywania rozwiązuje klucz przez `find_page`, więc widżet ani surowy socket nie mają ścieżki, która wytworzyłaby id | tak (`file_ids`), i trafiają tam, gdzie wszędzie indziej | tak, z czatu osobistego; plik wraca przez kartę zgody Teams |
| Ciągłość rozmowy | tak | tak (`continuity_key`), na hostowanej stronie z anonimowym odwiedzającym | tak (`conversation_id`) | czat albo wątek na kanale |
| `environment_id` | tak | **nie, celowo** — patrz niżej | tak | **nie** — decyduje powiązanie, jak na każdej platformie czatu |
| Nadpisanie modelu | tak | **nie, celowo**: publiczna powierzchnia nie może pozwolić odwiedzającemu wybrać, co wydaje | **nie**: żądanie nie niesie `model_profile_id`. Która wersja się uruchomi, wciąż zależy od wywołującego przez `environment_id`, a środowisko może przypiąć wersję, która nigdy nie była domyślna | **nie**, jak na każdej platformie czatu |
| `ask_user` | tak | **nie, jeszcze nie** — patrz niżej | **nie, słusznie**: nikt nie czeka na odpowiedź, trzymając otwarty request HTTP | tak, jako karta Adaptive Card |
| Podsumowywanie rozmowy | animacja nad polem wiadomości | zdarzenia na żywo | niedostępne dla żądań synchronicznych | status w edytowanych odpowiedziach i krok w strumieniu Slacka |
| Ramki delegacji | tak | **nie, celowo**: podpięcie sinka każe bibliotece otworzyć *streamowany* request na dziecko, więc delegat, którego dostawca nie potrafi streamować, psuje się w momencie, w którym ktoś patrzy | nie dotyczy — nic nie streamuje, w czym by je rysować | **nie** — odpowiedź przychodzi, gdy jest gotowa, bez rysowania kroków |
| Zatwierdzenia: parkują uruchomienie | tak | tak | tak | tak |
| Zatwierdzenia: droga do decyzji | tak (`/runs`) | jedno zdanie, celowo: obcemu trzymającemu link nie pokazuje się URL-a do czyjejś konsoli | tak — wynik niesie `parked`, nazywając to, co czeka, i zatwierdzenie, do którego wysłać decyzję | tak — karta Adaptive Card, rozstrzygana jako członek, który ją nacisnął |
| Wzmianki `@` | tak (`mentions`) | **nie, jeszcze nie**: widget nie ma menu do wyboru, a wzmianka gościa wymagałaby tej samej kontroli w jego imieniu | **nie, jeszcze nie**: skrypt nazywa, czego użyć, w samej wiadomości | **nie**, jak na każdej platformie czatu |

### `environment_id` na sockecie i dlaczego należy do publikującego { #environment_id-on-the-socket-and-why-it-is-the-publishers }

API je ma, bo wołającym jest organizacja: przećwiczenie środowiska deweloperskiego
przed promocją to jej własna praca na jej własnym agencie. Wołającym socketa jest
ten, kto trzyma klucz embeda, a na widgecie jest to przeglądarka obcej osoby. Ramka
wybierająca środowisko pozwoliłaby odwiedzającemu wybrać, która *wersja* agenta mu
odpowiada — łącznie z tą, której organizacja nie wypromowała, co jest
przeciwieństwem tego, co znaczy publikowanie wersji.

Więc w tym kształcie jest odrzucona. Jeśli integracja first-party potrzebuje
uruchomić nazwane środowisko, miejscem na to jest konfiguracja samego embeda, gdzie
publikujący wybiera raz, a każdy odwiedzający dostaje tę samą odpowiedź.

### `ask_user` na sockecie i czego by potrzebował { #ask_user-on-the-socket-and-what-it-would-need }

Docstring modułu `ask_user` mówi, że pauza i wznowienie żyją „w sesji WebSocket”, i
ma na myśli sesję *czatu*. Ten socket jest równie żywy, z człowiekiem równie
siedzącym po drugiej stronie — więc delegat, który by zapytał, dostaje informację,
że nikogo nie dało się złapać, co jest właściwą odpowiedzią dla uruchomienia z
harmonogramu i niewłaściwą tutaj.

Nie jest to tu domknięte, bo brakująca połowa nie należy do serwera. Słownik ramek
nie ma `ask_user` ani `ask_user_response`, a widget nie ma formularza, żeby je
wyrenderować — więc podpięcie callbacku parkowałoby uruchomienia na pytaniu, na
które nic nie odpowie, co jest gorsze niż odmowa. Czego to wymaga: dwóch ramek,
formularza w widgecie i decyzji o *hostowanej stronie*, gdzie pytany jest obcym, a
pytanie może nieść cokolwiek, co agent postanowił powiedzieć.

### Zatwierdzenia na sockecie: zdecydowane i celowo nieposzerzone { #approvals-on-the-socket-decided-and-deliberately-not-widened }

Zaparkowane uruchomienie odpowiada odwiedzającemu „To wymaga czyjegoś zatwierdzenia,
zanim będzie mogło się wykonać”, i tak zostaje. Surowy socket jest sprzedawany jako
interfejs, który budujesz sam — aplikacja mobilna, kiosk — i klientowi first-party z
zalogowanym użytkownikiem można by w zasadzie wręczyć zaparkowane wywołanie i sposób
na jego rozstrzygnięcie. Nie jest, bo klucz embeda nie identyfikuje *członka*:
identyfikuje opublikowaną powierzchnię wdrożenia, a osobą po drugiej stronie może być
ktokolwiek, kogo integracja wpuściła. Rozstrzygnięcie zatwierdzenia to akt członka,
bramkowany przez `approvals:decide`, i należy do powierzchni, która wie, kto pyta.

## Hostowana strona { #a-hosted-page }

Najkrótsza integracja, jaka istnieje: **wyślij komuś link.** Żadnej własnej
strony, żadnego tagu `<script>`, żadnego klienta do napisania, żadnego logowania.

W Builderze otwórz agenta → **Dostępność** → *Hosted page*. Nie ma tu żadnej
strony do wskazania ani niczego do wklejenia — formularz pyta o tytuł, powitanie,
kolor akcentu i logo, wszystko opcjonalne, i publikuje:

```
https://your-app.example.com/e/PUBLIC_KEY
```

To **embed jak dwa pozostałe**: ten sam rodzaj klucza, ten sam rate limit, ten
sam budżet i ten sam przełącznik pauzy. Zapauzowanie zatrzymuje stronę
natychmiast, a wraz z nią każdy już wysłany link.

### Co ją chroni { #what-protects-it }

Powiedz tę część na głos, zanim taką stronę opublikujesz, bo to cały model
bezpieczeństwa:

> **Hostowany link w trybie `public` chroni to, że klucza nie da się zgadnąć,
> plus rate limit embeda, jego budżet i jego przełącznik pauzy. Nic poza tym.**

Kto ma link, może rozmawiać z agentem. Na tym polega link i dlatego klucz to 24
losowe bajty, a nie coś czytelnego.

Nie ma tutaj listy dozwolonych originów, celowo, i formularz jej nie oferuje:
lista dozwolonych to reguła o *cudzych* stronach, a tę stronę serwujemy my.
Strona jest wpuszczana z własnego originu deploymentu — wyprowadzonego
z `FRONTEND_URL`, nigdy zahardkodowanego — i znikąd indziej. Ograniczenie `CHECK`
odrzuca stronę, która w ogóle niesie taką listę, bo zapisana lista czyta się jako
to, co chroni link, a nim nie jest.

### Dwie rzeczy, których hostowana strona odmawia { #two-things-a-hosted-page-refuses }

Obie są odrzucane przy publikacji, z komunikatem, zamiast po cichu cofać się do
widgetu:

- **Strona nie może używać trybu `jwt`** i formularz go nie oferuje. Token
  musiałby podróżować w URL-u, a więc do historii przeglądarki, nagłówków
  `Referer` i każdego komunikatora, do którego link zostanie wklejony — a
  sztuczka z fragmentem, która części tego unika, odbiera linkowi bycie „wyślij
  go i działa". Do integracji per użytkownik użyj widgetu albo socketu; `jwt`
  pozostaje tam bez zmian. Ograniczenie `CHECK` trzyma tę samą regułę w bazie.
- **Zmienna *wymagana*, która nie jest URL-safe, nie może być na stronie** —
  zobacz niżej.

### Zmienne z paska adresu { #variables-from-the-address-bar }

Hostowana strona nie ma żadnej twojej strony, z której mogłaby odczytać
`window.AgenticOSContext`. Jej jedynym źródłem zadeklarowanej zmiennej jest
własny URL odwiedzającego:

```
https://your-app.example.com/e/PUBLIC_KEY?var_plan=pro
```

**Parametr query to wejście kontrolowane przez odwiedzającego**, więc jest to
wyłączone osobno dla każdej zmiennej i włączone tylko tam, gdzie ktoś tak
zdecydował: zaznacz *URL-safe* przy zmiennej w Builderze. Bez tego
`?var_user_tier=premium` wpisane w pasek adresu jest odrzucane — i o to chodzi.
Cokolwiek w ogóle niezadeklarowanego jest odrzucane tak samo jak na widgecie.

To także powód, dla którego zmienna *wymagana* musi być oznaczona: na tej
powierzchni URL jest jedynym sposobem jej dostarczenia, więc zmienna wymagana
i nie-URL-safe to obietnica, której strona strukturalnie nie może dotrzymać.

### Powrót do niej { #coming-back-to-it }

Rozmowa widgetu trwa tyle, co jego socket. Link w zakładkach to silniejsza
obietnica, więc strona trzyma losowy klucz odwiedzającego w `localStorage` — po
jednym na klucz publiczny — a serwer mapuje go na rozmowę. Ponowne otwarcie linku
odtwarza wątek, a agentowi przypomniane zostaje to samo okno, które czyta
odwiedzający.

**Klucz jest poświadczeniem na okaziciela dla tej rozmowy**: kto go trzyma,
wznawia wątek, razem z tym, co już w nim jest. To 128 losowych bitów i nic
o osobie. Wyczyszczenie danych witryny zaczyna nowy wątek.

Ten klucz to całość tego, co strona przechowuje, i dlatego **hostowana strona
i udostępniona rozmowa nie pokazują monitu o ciasteczkach** — dwie powierzchnie
serwowane komuś, kto nie jest członkiem, to dwie, w których nie ma opcjonalnego
ciasteczka wymagającego zgody. Baner produktu pojawiał się tu kiedyś, prosząc
o zgodę na analitykę, której ten deployment nie prowadzi, siedząc przy tym nad
composerem i zasłaniając Send (#644). Monit o zgodę na jeden niezbędny klucz to
monit, którego jedynym efektem jest to zasłonięcie.

Ten kształt jest egzekwowany, a nie zakładany — socket przyjmuje jako `visitor`
od 32 do 64 małych znaków szesnastkowych i **odrzuca cokolwiek innego**,
otwierając w zamian świeży wątek. Ma to znaczenie dla twojego własnego klienta
(niżej): oparcie ciągłości na id klienta, adresie e-mail albo liczniku
wręczyłoby każdemu z twoich użytkowników rozmowę, do której następna osoba może
wejść, zgadując. Odrzucony klucz kosztuje ciągłość, a nigdy rozmowę, więc
nieaktualna wartość w czyjejś przeglądarce to nie strona, która się nie załaduje.

### Co oferuje { #what-it-offers }

Trzy wybory, i każdy należy do operatora, a nie do strony — capability, którą
strona włączyłaby sobie sama, byłaby taką, której nikt nie mógłby wyłączyć.

- **Przycisk do rozpoczęcia świeżego wątku**, domyślnie włączony. Wybija nowy
  klucz ciągłości, więc stary wątek nie jest usuwany: przestaje być tym, który ta
  przeglądarka wznawia.
- **Wprowadzanie głosowe**, domyślnie wyłączony: `browser` dyktuje przez własną
  przeglądarkę odwiedzającego, a `server` przez providera speech-to-text
  organizacji. Wybór decyduje, dokąd trafia głos odwiedzającego — zobacz
  [dyktowanie w widgecie lub na hostowanej stronie](#dictation-on-a-widget-or-a-hosted-page).
  Strona opublikowana, zanim ten wybór istniał, zachowuje to, co miała: jej
  dawny *mikrofon w composerze* stał się `browser`, a brak mikrofonu stał się
  `off`.
- **Sposób na załączenie pliku**, domyślnie wyłączony. Zobacz niżej: to jedyna
  rzecz na tej powierzchni, która pozwala obcemu coś *zapisać*.

### Dokąd może pisać obcy trzymający link { #what-a-stranger-holding-the-link-can-write-to }

Wszystko inne na powierzchni publicznej czyta. Ta pisze, więc warto powiedzieć
dokładnie, co odwiedzający może gdzie położyć.

**Może zapisać plik**, i tylko wtedy, gdy operator zaznaczył przełącznik. Bajty
idą tą samą ścieżką co upload członka — lista dozwolonych typów MIME,
`CHAT_MAX_UPLOAD_SIZE_MB` (100 MiB), parser, backend storage, wiersz
`ChatFile` — z trzema zawężeniami przed nią:

| | |
|---|---|
| **Własny limit tej powierzchni** | `EMBED_MAX_UPLOAD_SIZE_MB`. Domyślny limit na publicznej stronie wynosi 5 MiB na plik. Obowiązuje również limit czatu. Łącznie wszyscy goście jednej strony mogą mieć do 100 oczekujących plików o łącznym rozmiarze do 100 MiB. Co godzinę system zleca usunięcie plików, których przez ponad 24 godziny nie dołączono do wiadomości. |
| **Limit na adres i na odwiedzającego** | `RATE_LIMIT_EMBED_UPLOAD_PER_MINUTE`, we wspólnym Redisie, i **oba** muszą na to pozwolić. Liczenie samego klucza ciągłości nie ogranicza niczego: wybija go przeglądarka, a poprawne jest dowolne 32 znaki szesnastkowe, więc skrypt zmienia go przy każdym pliku. Liczenie samego adresu pozwala jednej przeglądarce na adresie współdzielonym wydać limit wszystkich |
| **Trzy pliki do jednej wiadomości** | Co ogranicza, jak duża część promptu jednej tury to cudzy dokument |

Te trzy ograniczają to, co zostaje *zapisane*. To, co ogranicza, co obcy może
kazać temu deploymentowi *odebrać*, jest o warstwę wyżej od nich wszystkich, bo
ciało multipart jest parsowane, zanim uruchomi się route: żądanie deklarujące
więcej niż sufit całego żądania dostaje odpowiedź 413 bez czytania. Zobacz
[konfigurację](configuration.md#the-size-of-a-request-as-opposed-to-the-size-of-a-file),
razem z tym, czego nie obejmuje.

**Wiersz należy do członka, który opublikował stronę**, bo `chat_files.user_id`
jest `NOT NULL`, a odwiedzający nie ma konta — ta sama odpowiedź, która już
padła na pytanie, jako kto *wykonuje się* tura publiczna. Strona, której
publikujący stracił konto, nie może więc w ogóle przyjmować plików i mówi „not
available", zamiast zapisywać je na nikogo.

**Dokąd plik trafia dalej, decyduje runner, a nie ta powierzchnia.** To
routing z [Przetwarzania plików](file-processing.md), niezmieniony: do workspace'u
agenta tam, gdzie agent go ma, wpleciony w prompt tam, gdzie nie ma, a obraz
w obie strony do sufitu inline. Nic w pliku odwiedzającego nie jest przypadkiem
szczególnym.

Ramka może wskazać tylko plik, który należy do właściciela tej strony i nie wisi
już przy jakiejś wiadomości, więc id nie da się odtworzyć w drugiej turze ani
w cudzym wątku. To rozwiązanie proporcjonalne, a nie kompletne, a wystarczające
czyni je samo id: `uuid4` to 122 losowe bity, więc id od innego odwiedzającego to
wartość, której nikt nie wyprodukuje, nie dostawszy jej wcześniej.

**Nic innego zapisać nie może.** Żadnej knowledge base, żadnej własnej ścieżki
w workspace'ie, żadnego configu, żadnej zmiennej, która nie jest zadeklarowana
i URL-safe. Wiersz rozmowy i tury w nim są pisane *o nim*, przez platformę.

### Co odwiedzający widzi z tej pracy { #what-the-visitor-sees-of-the-work }

Kolejne trzy przełączniki i są to **filtry tego, co wysyła serwer**, a nie tego,
co rysuje strona. Ta różnica to cały projekt: rozumowanie ukryte w CSS to
rozumowanie agenta siedzące w devtoolsach obcej osoby, a strona jest dokładnie
tym miejscem, gdzie obcy ma je otwarte. Odwiedzający, który otworzy swoje, widzi
to, co jest tutaj zaznaczone, i nic poza tym.

| Przełącznik | Domyślnie | Co przepuszcza |
|---|---|---|
| **Co agent robi** | włączony | Jedna linijka na krok — *Searching the documents*, *Ran a query*. Włączony, bo strona, która milknie na trzydzieści sekund, czyta się jak zepsuta |
| **Co zwrócił każdy krok** | wyłączony | Argumenty, z jakimi krok został wywołany, i to, co wróciło. Pisane dla modelu, więc to tutaj wypływa coś wewnętrznego: adres, wiersz z jakiegoś systemu, fragment, którego nikt nie zamierzał publikować |
| **Rozumowanie agenta** | wyłączony | Co model mówi sam do siebie, zanim odpowie. Nie jest pisane po to, by ktokolwiek to czytał, i nie jest odpowiedzią, za którą operator może stanąć |

*Co zwrócił każdy krok* nie da się włączyć samodzielnie — nie byłoby kroku, który
mógłby się dla tego otworzyć, i serwer odrzuca oba niezależnie od tego, co mówi
config.

**Tura wygląda jak tura w czacie webowym**, aż po ramę wokół niej: nazwa agenta
nad odpowiedzią, awatar na marginesie — logo strony tam, gdzie jest, inicjał
agenta tam, gdzie go nie ma — czas pod każdą turą po tej stronie, po której ona
jest, i jedna karta composera z polem i jego kontrolkami w środku.

Trzech rzeczy, które rysuje tam czat webowy, celowo brakuje, a wszystkie trzy to
ta sama decyzja co panele niżej: ile kosztowała tura, ile kosztował miesiąc oraz
którego agenta i model uruchomić.

To ostatnie dlatego, że ramka, która mogłaby wybrać model, to odwiedzający
wybierający go na rachunek operatora.

**Tura jest renderowana własnymi komponentami czatu webowego**, a nie drugim
zestawem, który wygląda jak tamte.

`TurnParts` to to, co renderuje dashboard, i to, co renderuje strona. Więc
rozumowanie jest tym samym rozwinięciem, odpowiedź tym samym Markdownem,
a ciąg wywołań narzędzi tą samą szyną — ikona z `src/lib/tool-catalog.ts`,
sformułowania z `toolStep` i te same renderery otwierające się pod krokiem dla
wyszukiwania w wiedzy, wyszukiwania w sieci, wykresu, kodu, który się wykonał,
załadowanego skilla, zapisanego pliku.

Celowo nie ma drugiej tabeli nazw narzędzi ani drugiego renderera tury (#144).
Tym, czego strona *nie* rysuje, jest wszystko, co dotyczy bycia członkiem —
zobacz niżej.

Jedna rzecz z konieczności czyta się inaczej: wywołanie, które przyszło z serwera
MCP, nazywa się w dashboardzie *Linear · Create issue*, a tutaj nosi nazwę
uczłowieczoną, bo mapowanie to lista połączeń organizacji, a jej odczytanie
wymaga sesji.

**Wygenerowany obraz, nagranie mowy lub wideo działa także na stronie** (#2309).
Konsola czyta je przez `/api/v1/generated/{filename}`, co wymaga sesji, a
odwiedzający jej nie ma. Dlatego socket, wysyłając wynik z wygenerowanym
obrazem, mową lub wideo, który wskazuje plik zapisany przez narzędzia tego
samego uruchomienia, dodaje do niego `token`, a strona czyta plik przez
`/api/embed/<key>/generated/<file>?token=…`, który przesyła go strumieniowo i
przepuszcza zakresy bajtów dla odtwarzacza.

Token to HMAC, pod `SECRET_KEY` wdrożenia, klucza strony, tego jednego pliku i
terminu ważności sześć godzin naprzód. Nie otwiera niczego innego: ani pliku z
innej rozmowy, ani z innej organizacji, ani żadnej innej nazwy. Zły, wygasły lub
brakujący token dostaje to samo 404 co brakujący plik. Jest dodawany, gdy ramka
wychodzi, więc transkrypt go nie przechowuje, a karta jest wynikiem tego kroku —
widać ją tylko tam, gdzie włączone jest *Co zwrócił każdy krok*. Integracja przez
socket znajduje ten sam adres w polu `url` payloadu, jako ścieżkę API.

Wynik wskazujący plik, którego to uruchomienie nie zapisało, nie dostaje tokena,
niezależnie od nazwy narzędzia, które go zwróciło. Jeden link można pobrać 120 razy
na minutę, co wystarcza na zakresy bajtów odtwarzacza; ponad to dostaje 429.

**Widget i surowy socket nie niosą żadnych przełączników i dostają te domyślne
wartości**, odczytywane z `PageConfig`, a nie powtarzane — druga kopia
„domyślnie wyłączone" to kopia, która może się nie zgadzać z tą, którą ktoś czyta
w Builderze. To, co `widget.js` następnie *rysuje*, jest jeszcze węższe i mówi
o tym wyżej.

Żaden z nich nie przyjmuje też plików, i to kwestia route'a, a nie klienta:
endpoint uploadu rozwiązuje klucz przez `find_page`, więc klucz widgetu do niego
dociera i dostaje odpowiedź „not available". Widget żyje na stronie, którą
operator i tak kontroluje, i to tam jest miejsce na jego własny wybór plików.

### Co jest celowo tylko dla członków { #what-is-deliberately-member-only }

Czat webowy rysuje trzy panele, których powierzchnia publiczna nie rysuje, a każde
pominięcie jest decyzją, a nie luką — zapisaną tutaj, żeby nie procesować się
o nią ponownie.

| Panel | Na powierzchni publicznej | Dlaczego |
|---|---|---|
| **Pasek usage** | Nie, i nie jest to przełącznik | Raportuje tokeny tury, jej koszt, miesiąc względem limitu organizacji i to, jak pełny jest workspace. Odwiedzający nie jest tym, kto płaci, a pozostały budżet operatora to fakt o operatorze. `complete` nie niesie żadnego usage, więc nie ma niczego do ukrywania po stronie klienta |
| **Panel plików** | Nie | Wylicza wszystko w *workspace'ie* agenta, który jest wspólny dla rozmów wszystkich korzystających z tego agenta. Obcemu, który załączył jeden plik, pokazano by każdy plik, jaki ten agent kiedykolwiek dostał. Jego własny załącznik jest przy jego własnej turze i to mu się należy |
| **Panel delegacji** | Nie | Nazywa delegatów po slugu, mówi, o co każdy został poproszony i ile każdy kosztował — czyli kształt grafu agentów organizacji. Strona, która by go pokazała, opublikowałaby wewnętrzny schemat organizacyjny każdemu, kto ma link. Delegacja nadal się *wykonuje*: to jeden krok `tool_call` o nazwie `task`, pod tym samym przełącznikiem co każdy inny krok |

Wzorzec stojący za wszystkimi trzema: to, co widzi członek, jest *o organizacji*,
a to, co widzi odwiedzający, jest *o jego własnej turze*. Panel, który przekracza
tę linię, jest tylko dla członków, niezależnie od tego, ile kosztowałoby jego
narysowanie.

### Jak wygląda { #what-it-looks-like }

Odpowiedź renderuje się jako **Markdown**, tak samo jak w czacie webowym: agent,
któremu kazano odpowiadać w Markdownie, odpowiada w nim niezależnie od tego, czy
strona interpretuje gwiazdki. To, co wpisał *odwiedzający*, nie jest
interpretowane — to nie jest dokument.

Cztery pola, wszystkie opcjonalne:

| Pole | Domyślnie |
|---|---|
| **Tytuł strony** | nazwa agenta |
| **Wiadomość powitalna** | brak. **Markdown**, pisany w tym samym edytorze co notatka o umiejscowieniu i renderowany na stronie jako Markdown. Pokazywany przed pierwszym pytaniem i nigdy nie wysyłany do modelu — powitanie w historii modelu to tura, o której agent sądzi, że ją odbył |
| **Kolor akcentu** | `#4f46e5`. Tryb jasny i ciemny nadal idą za systemem odwiedzającego |
| **Logo** | awatar agenta; albo awatar organizacji, wgrany przez ciebie plik, albo nic. Cokolwiek wybierzesz, strona pokazuje **nic**, a nie zepsuty obrazek, gdy nie stoi za tym żaden plik — agent bez awatara to przypadek zwyczajny, a przeglądarka nie odróżni 404 od wolno ładującego się obrazka |

Trzy z tych czterech to obrazy, które ta platforma już trzyma. Czwarte przyjmuje
plik — PNG, JPEG, WebP albo GIF, do 2 MB — i można je dodać dopiero wtedy, gdy
strona istnieje, bo upload potrzebuje wiersza, do którego się doczepi.

Strona pobiera je z **własnego originu**, a nie z API: `img-src`
w `next.config.ts` wyklucza API na gołym `http`, więc strona kierująca `<img>` na
takie API rysowała zepsuty znaczek w dev i na każdym deploymencie terminującym
TLS gdzie indziej. `/api/embed/<key>/logo` na frontendzie robi za proxy.

**Czego nie przyjmuje, to twojego własnego URL-a.** Serwowana przez nas strona
pobierająca obraz dostarczony przez operatora to jeszcze jedna rzecz do
zabezpieczenia. A zapisana ścieżka to *kolumna*, pisana przez route uploadu
i nigdy przez config, który przesyłasz: ścieżka jest odczytywana i strumieniowana
przez publiczny route, więc przyjęta z ciała żądania byłaby wywołującym
wskazującym dowolny plik, który proces potrafi otworzyć.

**Nie przyjmuje też twojej nazwy pliku ani twojego zapewnienia, czym ten plik
jest.**

Ponieważ strona pobiera logo z własnego originu, jakikolwiek typ niesie ta
odpowiedź, jest typem, któremu przeglądarka na tym originie ufa — a `script-src`
pozwala tam na skrypt inline.

Upload jest przyjmowany na podstawie `Content-Type`, który *zadeklarował* jego
klient, a to nie jest dowód na temat bajtów. Więc nazwa na dysku jest zamiast tego
wybijana z typu (`logo.png`, `logo.jpg`, `logo.webp`, `logo.gif`), a zarówno route
API, jak i proxy frontendu odmawiają odpowiedzi czymkolwiek, co nie jest jednym
z tych czterech typów obrazu.

Zapisany `.html` albo `.svg` — stąd albo z awatara wgranego lata temu inną drogą
— jest serwowany jako **zupełnie nic**, a nie jako skrypt.

Strona jest `noindex`. Sekretny link to nie strona do zaindeksowania, a crawler,
który za nim pójdzie, właśnie ją opublikował.

---

## Dyktowanie w widgecie lub na hostowanej stronie { #dictation-on-a-widget-or-a-hosted-page }

Widget i hostowana strona mają każde własne ustawienie `dictation`: `off`, `browser`
albo `server`. **`browser`** używa własnej przeglądarki odwiedzającego do
rozpoznawania mowy, więc audio trafia do dostawcy przeglądarki — Google dla
Chrome'a, Apple dla Safari — i nic nie dociera do tego deploymentu.
Przeglądarce bez rozpoznawania mowy, w tym Firefoksowi, nie jest pokazywany
żaden mikrofon. **`server`** nagrywa na stronie i wysyła audio tutaj, gdzie
transkrybuje je provider speech-to-text organizacji: nadpisanie agenta i jego
klucz, jeśli je ma, a w przeciwnym razie domyślny provider organizacji i jej
klucz — to samo rozwiązywanie co w
[dyktowaniu w czacie](ml-services.md#dictation-in-chat).

Silnik organizacji dla `/chat` nie ma nic do powiedzenia na żadnej z tych
powierzchni. Organizacja, która trzyma swoich członków na rozpoznawaniu mowy
w przeglądarce, nadal może dać publicznej stronie dyktowanie `server`, i na
odwrót.

**Włączenie `server` jest odrzucane**, dopóki dla agenta nie rozwiązuje się
żaden provider z użytecznym kluczem, a formularz embeda pokazuje ten wybór jako
wyłączony, z powodem. Sprawdzane jest tylko samo przełączenie, więc stronie,
której klucz usunięto później, nadal można zmienić nazwę. Dopóki nic się nie
rozwiązuje, jej publiczna konfiguracja mówi `off`, a odwiedzający nie widzą
żadnego mikrofonu, zamiast takiego, który zawodzi. Agent musi też być
opublikowany: nagranie dla agenta, którego nikt nie uruchamia, jest odrzucane,
zanim za cokolwiek zostanie zapłacone.

**Hostowana strona** używa rejestratora samego composera konsoli: paska
nagrywania z falą dźwięku i licznikiem czasu, podpowiedzi pod polem i poświaty
głosu. Jej teksty idą za językiem odwiedzającego i nie wymieniają żadnego
administratora ani ustawienia. **Widget** ma własny rejestrator w czystym
JavaScripcie: przycisk mikrofonu, pasek poziomu w kolorze akcentu, licznik
czasu, Stop i Cancel oraz jedną linijkę pod polem, gdy coś pójdzie nie tak. Jego
teksty są po angielsku, jak reszta widgetu, i nie ma poświaty. Na obu tekst
ląduje w polu i nigdy nie jest wysyłany sam; Enter zatrzymuje nagrywanie,
a Escape je odrzuca.

Oba nagrywają w formacie, który serwer ogłasza w polu `dictation_format`
publicznej konfiguracji: WAV z 16-bitowym PCM 16 kHz mono, zbudowany z próbek
mikrofonu, chyba że deployment
[przyjmuje skompresowane audio](deployment.md#what-a-dictation-may-be-uploaded-as),
a provider przyjmuje to, co tworzy `MediaRecorder` — WebM, Ogg albo MP4. Mistral,
który nie dokumentuje ani WebM, ani Opus, dostaje WAV w każdym przypadku.

### Endpoint { #the-endpoint }

`POST /api/v1/embed/{public_key}/dictation` przyjmuje multipartowe `file`
i opcjonalne `duration`, a odpowiada `{"text": ...}`. Wpuszczanie zależy od
powierzchni. **Widget** jest wpuszczany tak jak jego socket: `Origin` musi być
na jego liście dozwolonych, a w trybie `jwt` token odwiedzającego podróżuje jako
pole formularza o nazwie `token` — nigdy w URL-u, który ląduje w logach dostępu,
i nigdy w nagłówku, który wymagałby preflightu CORS, którego cudza strona nie
przejdzie. **Hostowana strona** wysyła swój klucz ciągłości w `X-Visitor-Key`,
własnym nagłówku, który może wysłać tylko origin tego deploymentu. **Surowy
socket** nie ma do czego dyktować i dostaje odpowiedź 404.

Odmowy niosą ten sam `details.reason` co
[route composera](ml-services.md#dictation-in-chat): 400 `empty`,
`unsupported_type` albo `too_large`, 503 `not_configured`, `not_json`,
`provider_error` albo `timeout`. Inaczej niż route composera, ten odrzuca
skompresowane nagranie, którego długości nie da się odczytać, jako `unsupported_type`
([niżej](#what-it-costs-and-what-bounds-it)). Wszystko, co dotyczy samego embeda — nieznany, zapauzowany, nie na
`server`, origin, na który nie pozwala — to 404. Gdy widget zostanie wpuszczony,
każda odpowiedź niesie jego origin w `Access-Control-Allow-Origin`, łącznie
z odmowami; inaczej przeglądarka ukrywa powód, a za długie nagranie wyglądałoby
dla odwiedzającego jak brak połączenia.

### Ile to kosztuje i co to ogranicza { #what-it-costs-and-what-bounds-it }

Transkrypcja jest **poza każdym budżetem modelu**: budżet embeda liczy runy,
a nie dyktowania. To, co ogranicza wydatki obcego, to dwa rate limity
i najdłuższe dyktowanie organizacji. Każdy adres może wysłać
`RATE_LIMIT_EMBED_DICTATION_PER_MINUTE` nagrań na minutę (domyślnie 6), i tyle
samo każdy odwiedzający widgetu `jwt`, według subjectu tokena. Każda strona albo
widget przyjmuje `RATE_LIMIT_EMBED_DICTATION_PER_LINK_PER_MINUTE` na minutę
(domyślnie 10) od wszystkich razem, przez ile adresów by skrypt nie rotował.

Adres jest liczony, zanim link zostanie odnaleziony, więc odrzucone żądanie
zużywa minutę swojego adresu. Dziesięć nagrań linku jest zużywanych dopiero
wtedy, gdy odwiedzający zostanie wpuszczony, więc ktoś bez ważnego tokena `jwt`
nie może ich wyczerpać za odwiedzających, którzy go mają. Na hostowanej stronie
albo w publicznym widżecie wpuszczany jest każdy, więc każdy, kto ma link, nadal
może zużyć jego minutę; organizację kosztuje to najwyżej te dziesięć nagrań.

Gdy Redis wdrożenia jest nieosiągalny, te limity **nie znikają**: każdy
worker liczy te same limity we własnej pamięci, dopóki Redis nie wróci. Pułap
to wtedy limit razy liczba workerów API, a nie brak pułapu. Tak samo działają
limity startów rozmów głosowych.

**Długość jest mierzona, zanim provider zostanie wywołany**, a nagranie dłuższe
niż `dictation_max_seconds` jest odrzucane jako `too_large`, z trzema sekundami
zapasu na zatrzymanie przez przeglądarkę raz na sekundę. Domyślnie nagranie to
surowy PCM, a jego długość to jego rozmiar — serwer liczy próbki, więc wynik
nie może być nieprawdziwy. Gdy deployment przyjmuje skompresowane audio,
długość nagrania WebM, Ogg albo MP4 jest odczytywana z jego własnego nagłówka —
najdalszej pozycji granuli każdego strumienia Ogg, po sprawdzeniu sumy
kontrolnej każdej pełnej strony, z sumowaniem strumieni połączonych jeden po
drugim, znaczników czasu bloków WebM, nagłówka filmu, tablic próbek albo
nagłówków fragmentów MP4 — a nagranie, którego długości nie da się odczytać,
jest odrzucane jako `unsupported_type`. Sam limit bajtów by nie wystarczył: Opus
przy niskim bitrate mieści godziny w bajtach pięciominutowego nagrania.

!!! danger "Najgorszy przypadek dla wyciekniętego albo publicznego linku"

    Limit linku razy najdłuższe dyktowanie: 10 nagrań na minutę, każde do
    300 sekund, to 50 minut audio co minutę. Przy około $0.006 za minutę, czyli
    cenie katalogowej `whisper-1`, to blisko $0.30 na minutę, $18 na godzinę
    albo $430 na dzień, na rachunek konta organizacji u providera. Obniż
    `dictation_max_seconds` albo limit linku, zapauzuj embed albo zostaw go na
    `browser`, gdy to za dużo.

    Przy domyślnym surowym PCM to wynik dokładny: żaden plik nie zmieści więcej
    sekund, niż mówi jego rozmiar. Gdy deployment przyjmuje skompresowane audio,
    obowiązuje to tylko plik, którego nagłówek podaje prawdziwą długość, jak robi
    to każda przeglądarka. Plik zbudowany ręcznie tak, by zaniżał swoją długość,
    ogranicza zamiast tego limit bajtów — `dictation_max_seconds` plus trzy
    sekundy po 32 000 bajtów na sekundę — który audio o niskim bitrate może
    wypełnić nawet około czterdziestokrotnie większą liczbą sekund. To ryzyko
    administrator przyjmuje, włączając tę opcję.

Każda próba, która dociera do providera, zostawia zapis zużycia z powierzchnią
(`hosted` albo `widget`) i agentem, i **bez żadnej osoby**: odwiedzający nie
jest członkiem, a wywołanie nie należy do publikującego. Audio nigdy nie jest
przechowywane.

**Monit o mikrofon należy do strony klienta.** Przeglądarka pyta w imieniu
strony, na której działa widget, więc strona wysyłająca
`Permissions-Policy: microphone=()`, `<iframe>` bez `allow="microphone"` albo
zwykły HTTP go blokuje. Widget mówi to pod swoim polem, zamiast zawodzić po
cichu.

## Rozmowy głosowe w widgecie lub na hostowanej stronie { #voice-calls-on-a-widget-or-a-hosted-page }

Widget i hostowana strona mają każde przełącznik **Rozmowy głosowe (Voice
calls)** (`voice_conversation`), domyślnie wyłączony i niezależny od dyktowania.
Gdy jest włączony, odwiedzający mogą prowadzić z agentem
[rozmowę głosową](voice.md): tę samą rozmowę, którą członek prowadzi z `/chat`,
z tymi samymi limitami, uruchamianą w kontekście publikującego i zapisywaną
z powierzchnią `embed`.

**Włączenie go jest odrzucane**, dopóki agent nie ma opublikowanej sekcji głosu,
z którą można prowadzić rozmowę.
Sprawdzane jest tylko samo przełączenie, więc embed, którego agent później
straci głos, nadal można edytować. Dopóki rozmowa by się nie rozpoczęła,
publiczna konfiguracja mówi `voice_conversation: false`, a odwiedzającym nie
jest proponowana żadna rozmowa; gdy by się rozpoczęła, konfiguracja podaje też,
jakiego transportu rozmowa używa (`voice_transport`).

**Na hostowanej stronie** w polu wiadomości pojawia się przycisk rozmowy,
a sama rozmowa toczy się w tym samym [pasku rozmowy](console.md#voice-calls) co
w konsoli: stan, czas na tle limitu rozmowy, wykres fali dźwiękowej, wyciszenie,
„naciśnij, aby mówić” i Zakończ, a napisy pojawiają się w wypowiadanej właśnie
wiadomości. Pasek ma tylko to, czego potrzebuje odwiedzający: nie ma obsługi
zatwierdzeń ani licznika minut organizacji, a zakończenia i odmowy są opisane
słowami zrozumiałymi dla odwiedzającego. Każda zapisana tura trafia do wątku
strony, więc odwiedzający może dalej pisać; **Nowy czat (New chat)** rozłącza
rozmowę.

**W widgecie** rozmowa to osobny skrypt, `voice.js`, pobierany dopiero wtedy,
gdy odwiedzający pierwszy raz otworzy panel, i tylko wtedy, gdy publiczna
konfiguracja oferuje rozmowy - dzięki temu skrypt, który pobiera każdy
odwiedzający, pozostaje mały. Jest serwowany pod
`/api/v1/embed/{public_key}/voice.js` na liczniku skryptu widgetu, a jego URL zawiera hash skryptu, więc kopia z pamięci podręcznej nigdy
nie trafi do nowszego widgetu.

Wiersz wpisywania w widgecie zamienia się w okrojony pasek rozmowy - wskaźnik
poziomu w kolorze akcentu widgetu, stan, czas na tle limitu, Wycisz i Zakończ -
bez „naciśnij, aby mówić” i bez karty zatwierdzenia. Napisy pojawiają się na
liście wiadomości i ustępują miejsca zapisanym turom, a odmowa, limit albo zajęta
linia wyświetla się jako jeden wiersz pod paskiem. Zakończ, zamknięcie panelu,
opuszczenie strony albo połączenie, którego nie udało się nawiązać, kończy
rozmowę i zwalnia mikrofon, dźwięk i połączenie; połączenie zerwane w trakcie
rozmowy jest ponawiane raz, w ciągu ośmiu sekund. Teksty rozmowy w widgecie są
po angielsku, tak jak reszta widgetu.

**Rozmowa w widgecie to osobna konwersacja.** Czat tekstowy widgetu nie
trzyma klucza odwiedzającego - każde wczytanie strony zaczyna od nowa - więc
tury rozmowy trafiają do konwersacji tej rozmowy, a wiadomość wpisana po niej
zaczyna kolejną. Na ekranie są na jednej liście; dla agenta to, co padło w
rozmowie, nie jest kontekstem dla tego, co wpisano potem. Strona hostowana ma
klucz odwiedzającego i tam rozmowa oraz pisanie to jeden wątek.

**Odwiedzający nie może niczego zatwierdzić.** Narzędzia wymagające
zatwierdzenia są całkowicie pomijane w rozmowie odwiedzającego, więc agent nigdy
po nie nie sięga; mówi wprost, gdy czegoś nie może tam zrobić. Rozmowa dostaje
też notatkę o umiejscowieniu embeda i zadeklarowane zmienne strony, dokładnie
tak jak wpisana wiadomość, więc agent zachowuje się w obu przypadkach tak samo.

**Odwiedzający dowiaduje się tylko tego, czego potrzebuje.** Przełączniki z
sekcji [co odwiedzający widzi z tej pracy](#what-the-visitor-sees-of-the-work)
filtrują ramki rozmowy tak, jak filtrują pisane odpowiedzi: bez *Co agent robi*
odwiedzający nie dowiaduje się, że narzędzie zadziałało, a bez *Co zwrócił każdy
krok* krok nie niesie tego, z czym narzędzie zostało wywołane ani co wróciło.
Limit, który widzi odwiedzający, to własny limit rozmowy, a odmowa dotycząca
konfiguracji, ceny albo budżetu operatora mówi tylko, że rozmowy nie są teraz
dostępne. Wstrzymanie embeda, wyłączenie
jego rozmów albo skierowanie go na innego agenta kończy toczące się na nim
rozmowy w ciągu jednego heartbeatu. Ramki są opisane na [stronie
API](api.md#voice-calls).

### Socket rozmowy { #the-call-socket }

`/api/v1/embed/{public_key}/voice/ws` mówi tymi samymi ramkami co konsolowy
`/api/v1/ws/voice` ([API](api.md#voice-calls)). Wpuszczanie zależy od
powierzchni, tak jak w sockecie czatu. **Widget** jest wpuszczany według swojej
listy dozwolonych, a w trybie `jwt` według tokena klienta w `?token=`.
**Hostowana strona** jest wpuszczana według własnego originu tego deploymentu
i klucza ciągłości w `?visitor=`, a rozmowa ląduje w wątku, który ten klucz
trzyma, więc przerwaną rozmowę można tam wznowić. **Surowy socket** nie ma
z czego dzwonić.

Socket zamyka się z kodem `4029` po przekroczeniu rate limitu i z `4003` przy
wszystkim, co dotyczy embeda — nieznany, zapauzowany, surowy socket, rozmowy
wyłączone, origin, na który nie pozwala — bez mówienia, co dokładnie. Wszystko
po wpuszczeniu to już odmowa samej rozmowy, wysyłana jako ramka `ended`
z powodem.

### Ile rozmowa kosztuje publiczny link { #what-a-call-costs-a-public-link }

Rozmowy mieszczą się w budżetach: każda jest runem, liczonym w budżecie agenta
i organizacji, i trwa najwyżej tyle, ile najdłuższa rozmowa agenta. Do tego
publiczny link ma własne limity:

| Limit | Domyślnie | Co jest liczone |
|---|---|---|
| `RATE_LIMIT_EMBED_VOICE_PER_MINUTE` | 3 | Rozpoczęcia rozmów na adres, a w widgecie `jwt` także na subject tokena odwiedzającego |
| `RATE_LIMIT_EMBED_VOICE_PER_LINK_PER_MINUTE` | 6 | Rozpoczęcia rozmów na jednej stronie albo w jednym widgecie, od wszystkich razem |
| `VOICE_MAX_CALLS_PER_EMBED` | 3 | Rozmowy otwarte jednocześnie w jednym embedzie; następny dzwoniący jest odrzucany jako `line_busy` |

Własny `rate_limit_per_minute` embeda liczy **wiadomości**, a nie rozpoczęcia
rozmów, więc nie ogranicza rozmów. Adres jest liczony, zanim klucz zostanie
odnaleziony, więc odrzucone rozpoczęcie zużywa minutę swojego adresu; rozpoczęcia
linku są zużywane dopiero po wpuszczeniu odwiedzającego. Limit na subject
`jwt` to tempo rozpoczęć, a nie limit otwartych rozmów; otwarte rozmowy
ogranicza, razem z rozmowami wszystkich, limit embeda.

!!! danger "Najgorszy przypadek dla wyciekniętego linku"

    Trzy rozmowy otwarte jednocześnie, każda co najwyżej tak długa jak
    najdłuższa rozmowa agenta — domyślnie 10 minut, najwyżej 50 — zużywają
    najwyżej trzy minuty rozmów na minutę, na koncie organizacji u providera.
    Kończą to budżety agenta i organizacji: każda rozmowa jest porównywana z
    tym, co zostało, zanim się zacznie, i kończona, gdy budżet się wyczerpie,
    razem z runami członków. Daj agentowi własny budżet, zapauzuj embed albo
    wyłącz jego rozmowy, jeśli to za dużo.

---

## Publiczne API { #the-public-api }

Żadnego frontendu i żadnej przeglądarki. Jedno żądanie, jedna odpowiedź:

```bash
curl -X POST https://your-api.example.com/api/v1/agents/AGENT_ID/run \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Summarise this week's refunds"}'
```

Idzie przez ten sam runner co każda inna powierzchnia, więc run jest zapisywany,
budżet obowiązuje, a koszt ląduje w tym samym dashboardzie — wywołujący API nie
objedzie governance, nie używając UI. Runy są stemplowane jako `api`.

Odpowiedź niesie `run_id`, `output`, `status` i to, ile kosztował. `status`
równy `awaiting_approval` przy pustym output oznacza, że wywołanie narzędzia jest
zaparkowane: run jest w kolejce zatwierdzeń i będzie kontynuowany, gdy ktoś
zdecyduje.

Limitowany na wywołującego, a nie na adres — biuro za jednym NAT-em to nie jeden
wywołujący — wartością `RATE_LIMIT_RUN_PER_MINUTE`.

## Inni agenci, przez A2A { #a2a }

Agent innego systemu może wysyłać agentowi zadania przez
[protokół Agent2Agent](https://a2a-protocol.org). Dla każdego agenta jest to
wyłączone, dopóki ktoś, kto może go publikować, nie włączy **Agent2Agent (A2A)** w
zakładce **Dostępność**, która pokazuje dwa adresy do przekazania drugiej stronie:

- **agent card** pod `/api/v1/a2a/{agent_id}/.well-known/agent-card.json`, czytelny
  bez klucza — nazwa agenta, opis, wersja, jego jedna umiejętność i sposób
  uwierzytelnienia;
- **endpoint** dla zadań, `POST /api/v1/a2a/{agent_id}`, JSON-RPC 2.0.

Wywołujący wysyła jako bearer token klucz API organizacji albo token dostępu OAuth
wydany przez ten deployment, który musi mieć prawo uruchamiać agenta: taki, który go
nie ma, dostaje odmowę HTTP `403`, albo `404`, gdy w ogóle nie widzi agenta, bo A2A
zostawia autoryzację warstwie transportu. `message/send` przyjmuje tylko części
tekstowe i odrzuca wiadomość z częścią z danymi albo plikiem kodem `-32005`, zamiast
uruchomić ją na samym tekście.

`message/send` uruchamia opublikowaną wersję jako zwykły run oznaczony `a2a`, więc
obowiązują budżet, bramka zatwierdzeń, audit trail i Activity. Id zadania to id
runa, a jego `contextId` to rozmowa, do której run trafia, więc ponowne wysłanie go
kontynuuje tę rozmowę. Run zatrzymany na zatwierdzeniu odpowiada `input-required`;
decyzję podejmuje się w konsoli, a `tasks/get` odczytuje, na czym potem stanął.

Zadanie odczyta ten, kto je wysłał, albo ktoś, kto może czytać wszystkie runy
(`runs:view`); dla każdego innego jego id jest nieznane. Wiadomość z `taskId` jest
odrzucana, zamiast uruchamiać się obok czekającego zadania: żeby zapytać o coś
nowego, wyślij ją bez niego, w tym samym `contextId`.

Odpowiedź jest synchroniczna: `message/stream`, powiadomienia push i `tasks/cancel`
są odrzucane z nazwy, a karta mówi, że streaming nie jest oferowany. Agent, który
nie jest udostępniony — wyłączony, nieopublikowany, zarchiwizowany albo innej
organizacji — odpowiada `404`, zarówno karta, jak i endpoint.

---

## SMS { #sms }

### Konfiguracja z terminala { #terminal-setup }

Z katalogu `backend/` zarejestruj istniejący numer bez tokenu w argumentach powłoki:

```bash
uv run agenticos cmd channel-add-sms --name "SMS assistant" \
  --account-sid AC_REPLACE_WITH_YOUR_ACCOUNT_SID --from-number +15551234567 --org ORGANIZATION_UUID
uv run agenticos cmd channel-configure-sms-webhook --bot-id BOT_UUID --org ORGANIZATION_UUID
```

Pierwsze polecenie pyta prywatnie o token (obsługuje też `--auth-token-file`),
zapisuje go w Vault i domyślnie wymaga powiązania tożsamości oraz ogranicza każdą
tożsamość do trzech żądań na minutę. Drugie pokazuje URL POST bez łączenia z dostawcą.
Później `--inspect` odczytuje ustawienia numeru, a `--apply` sprawdza konto, numer i
obsługę SMS, po czym ustawia wyłącznie URL i metodę odbioru dla istniejącego numeru.
Żadne polecenie nie kupuje numeru ani nie wysyła wiadomości. Zapis o nieznanym
wyniku nie jest powtarzany automatycznie.

Limit żądań nie jest limitem pieniężnym. Ograniczenia dostawcy i kontrolę rozliczeń
Twilio ustaw osobno; budżet modelu agenta nie ogranicza opłat operatora. Podpisy,
proxy, dostarczenie do telefonu i płatne testy pozostają osobnymi krokami.

SMS na numer Twilio trafia do agenta tak jak wiadomość prywatna na każdej innej platformie:
przez ten sam router, powiązaną tożsamość, politykę dostępu i budżety (#2082). Nowy jest
tylko transport.

**Dodaj bota** w Kanały → SMS (Twilio). Jego token to SID konta Twilio, token autoryzacji i
numer nadawcy, połączone dwukropkami: `ACxxxxxxxx:auth_token:+15551234567`. Bot SMS działa
wyłącznie przez webhook; po zapisaniu wklej pokazany adres webhooka w ustawieniu wiadomości
przychodzących numeru w konsoli Twilio. Adres, który Twilio podpisuje, jest budowany z `PUBLIC_BASE_URL`, więc to ustawienie musi być adresem, pod którym Twilio faktycznie dzwoni: za proxy, które go przepisuje, każdy SMS jest odrzucany.

**Kto pisze.** Żądanie jest przyjmowane tylko z poprawnym podpisem Twilio — HMAC-SHA1 adresu,
który Twilio wywołało, i jego pól, pod tokenem autoryzacji — a wszystko inne dostaje 403, zanim
cokolwiek zostanie odczytane. Poprawny podpis dowodzi, że żądanie przyszło od Twilio. Nie
dowodzi, kim jest nadawca: numer jest deklaracją, więc osoba działa z własnymi uprawnieniami
dopiero po powiązaniu numeru ze swoim kontem jak każdej innej tożsamości kanału. Powiązanie wygasa po `SMS_LINK_MAX_AGE_DAYS` (domyślnie 90, `0` zostawia je na zawsze), bo numer można przepisać lub przejąć; osoba łączy numer ponownie.

**Co wraca.** Webhook odpowiada od razu, a agent odpowiada przez API Twilio, gdy ma odpowiedź.
Odpowiedź to zwykły tekst — znaczniki markdown są usuwane, a link wypisany w całości — i jest
ucinana przy około 1500 znaków z informacją, że reszta jest w AgenticOS, więc jedno pytanie
kosztuje kilka segmentów, nie kilkanaście. SMS nie umie strumieniować, edytować wiadomości ani
przycisków, więc zatwierdzenie lub pytanie przychodzi jako ponumerowane linie, a odpowiada się
SMS-em z numerem. Sam numer wskazujący wybór w którymś z pytań wysłanych na ten numer jest odpowiedzią. Pytania czekające jednocześnie nigdy nie dzielą numerów - drugie kontynuuje tam, gdzie skończyło się pierwsze, więc po 1 i 2 przychodzą 3 i 4 - a rozstrzygnięcie jednego zostawia drugie otwarte. Pytanie zostaje otwarte przez dobę, więc wielokrotny wybór przyjmuje kilka numerów; każdy inny tekst to zwykła wiadomość. Numery idą do 999, a potem znów od 1, z pominięciem wciąż otwartych i wydanych w ostatnim tygodniu, więc odpowiedź na stary SMS nie rozstrzygnie nowszego pytania, chyba że przyjdzie ponad tydzień później.

Przychodzące pliki MMS, także bez tekstu, przechodzą przez zwykły mechanizm
załączników kanałowych po weryfikacji tożsamości i dostępu. Odczytywanych jest
najwyżej dziesięć plików; adresy mediów muszą wskazywać konto Twilio bota
i przychodzącą wiadomość. Uwierzytelnione pobieranie odrzuca przekierowania,
kończy się przy `CHAT_MAX_UPLOAD_SIZE_MB` i ma łączny limit 30 sekund. Wspólna
ścieżka przesyłania sprawdza typ i zawartość oraz zapisuje zaakceptowany plik
w rozmowie. Numer wysłany z plikiem jest wiadomością, a nie zatwierdzeniem
numerowanym.

Odpowiedź może wysłać jawnie wskazane pliki workspace i wykresy jako MMS, również
bez tekstu. Zwykłe narzędzie plików kanałowych nadal kontroluje plik i miejsce
wysyłki. Adapter odrzuca nieobsługiwane typy, puste pliki, ponad dziesięć
załączników i ponad 5 MB tekstu oraz mediów łącznie. JPEG/PNG/GIF mogą wykorzystać
ten limit; pozostałe dozwolone typy, w tym PDF i CSV, mają limit 500 KB.
Nadal obowiązuje obsługa przez operatora i kraj; odmowa dostawcy pozostaje błędem.

MMS wymaga publicznego adresu HTTPS `PUBLIC_BASE_URL` i współdzielonego Redis.
Przechowywane są tylko kopie jawnie przekazane adapterowi, każda z losowym
poświadczeniem pobrania na 15 minut. Twilio używa go przy GET i HEAD; właściwy
magazyn plików wymagający logowania nie jest udostępniany. Kolejka Twilio ma limit
dziesięciu minut, krótszy od życia kopii. Linki nie trafiają do czatu ani modelu.
Przyjęcie wiadomości przez API oznacza zgłoszenie do wysyłki, a nie doręczenie przez
operatora. Zobacz [formaty i limity Twilio](https://www.twilio.com/docs/messaging/guides/accepted-mime-types).

## E-mail { #email }

### Terminal i zaufany przekaźnik { #terminal-setup-and-trusted-relay }

Najpierw skonfiguruj działającą pocztę wychodzącą; [szablon SMTP](assets/setup/email-bot.env.example)
zawiera wyłącznie placeholdery. Z katalogu `backend/` utwórz bota i prywatną konfigurację:

```bash
uv run agenticos cmd channel-add-email --name "Email assistant" \
  --address agent@example.com --relay-config /private/path/relay.json --org ORGANIZATION_UUID
uv run agenticos cmd email-relay-send --config /private/path/relay.json --message received.json
```

Plik powstaje bez nadpisywania istniejącego, z uprawnieniami `0600`. Zawiera klucz HMAC
przekaźnika; kopia AgenticOS trafia przez Vault. Nie commituj pliku i nie umieszczaj
go we wspólnym bridge'u. Zachowaj prywatność przy przenoszeniu na własny serwer poczty.
Tworzenie odrzuca dostawcę `log` i domyślnie wymaga powiązanej tożsamości.
Nie odpytuje IMAP, nie konfiguruje SMTP, nie rejestruje domeny i nie wysyła poczty.

Polecenie przekaźnika domyślnie tylko sprawdza [format JSON](assets/setup/email-relay-message.example.json).
Dla prawdziwej wiadomości pobierz wynik DMARC od zaufanego odbiorcy, zachowaj
oryginalny Message-ID i dodaj `--send`, aby podpisać i przesłać. Przykładowe `pass`
nie jest wynikiem weryfikacji. Odbiorca potrzebuje własnej trwałej kolejki ponowień;
przy ponawianiu zachowaj Message-ID. Przyjęcie webhooka nie oznacza odpowiedzi
agenta ani dostarczenia maila.

Przekazuj `auto_submitted`, `precedence` i `envelope_from`, gdy odbiorca je udostępnia.
Autorespondery, poczta bulk/list/junk i zwrotki z pustym nadawcą koperty są pomijane
przed załącznikami; wiadomości od samego bota nie trafiają do kolejki. Odpowiedzi mają
`Auto-Submitted: auto-replied` i `X-Auto-Response-Suppress: All`. Starsze przekaźniki
pozostają zgodne, ale brak metadanych ogranicza wykrywanie. Zobacz [RFC 3834](https://www.rfc-editor.org/rfc/rfc3834.html).
Odbiór na skrzynce i SMTP pozostaje do późniejszego sprawdzenia; to przekaźnik, nie nowy dostawca poczty.

Mail na adres trafia do agenta tak jak wiadomość prywatna na każdej innej platformie: przez ten sam
router, powiązaną tożsamość, politykę dostępu i budżety (#2082). Nowy jest tylko transport.

**Dodaj bota** w Kanały → E-mail. Jego token to adres, z którego bot odpowiada, na przykład
`agent@mail.example.com`, a odpowiedzi wychodzą przez własnego dostawcę poczty wdrożenia, więc
`EMAIL_PROVIDER` musi być dostawcą, który faktycznie wysyła - bot na dostawcy `log` odmawia odpowiedzi
zamiast udawać, że odpowiedział. Bot e-mail działa tylko przez webhook i wymaga sekretu: użyj Wygeneruj, a potem skopiuj go do przekaźnika.

**Przekaźnik.** Poczta nie jest odpytywana. Cokolwiek ją odbiera - Cloudflare Email Worker, trasa
przychodząca Postmark lub Mailgun, skrypt na serwerze pocztowym - wysyła POST-em po jednym dokumencie
JSON na wiadomość pod adres pokazany przy bocie po zapisaniu:

```json
{"from": "ada@acme.com", "subject": "Invoice", "text": "Please send it",
 "sender_authentication": {"dmarc": "pass", "from": "ada@acme.com"},
 "message_id": "<1@acme>", "in_reply_to": "<0@acme>", "references": ["<0@acme>"],
 "attachments": [{"filename": "a.pdf", "content_type": "application/pdf",
                  "content_base64": "..."}]}
```

i podpisuje go dwoma nagłówkami: `X-AgenticOS-Timestamp` (sekundy unix) oraz `X-AgenticOS-Signature`,
czyli `sha256=` i szesnastkowy HMAC-SHA256 z `timestamp.body` pod sekretem. Żądanie bez poprawnego
podpisu albo różniące się o ponad pięć minut to 403, zanim cokolwiek z niego zostanie przeczytane, a bot
bez sekretu odrzuca wszystko. Treść ma limit 25 MB, czytanych jest do dziesięciu załączników, a
identyfikator wiadomości widziany już wcześniej jest pomijany, więc ponowienie przez przekaźnik uruchamia
agenta raz.

Przychodzące załączniki współdzielą limit pamięci podręcznej: 64 MiB zakodowanych danych i 1024 pliki na bota. Cała dostawa jest zapisywana atomowo; wyczerpanie limitu zwraca 429 z Retry-After przed zapisaniem plików lub wątku. Odczyt lub odrzucenie plików natychmiast zwalnia ich limit. Nieodczytane pliki wygasają po 15 minutach, a kolejna operacja odzyskuje ich limit. Błędy przetwarzania również usuwają niewykorzystane załączniki. Odpowiedzi i pytania zachowują wątek własnej wiadomości wejściowej także wtedy, gdy w międzyczasie nadejdzie kolejna.

Webhook zapisuje zadanie `process-email-delivery` przed zwróceniem 200. Zadanie zachowuje zweryfikowaną treść wiadomości wraz z załącznikami, więc restart API lub wygaśnięcie cache nie usuwa przyjętej pracy. Deduplikacja Message-ID zatwierdza się razem z zadaniem; żądanie wycofane w transakcji można ponowić. Worker ponownie sprawdza bota i organizację, szereguje dostawy do tego samego rozmówcy i zapisuje nieudane próby w Admin → System → Background jobs. Dane zakończonych zadań podlegają `BACKGROUND_JOB_RETENTION_DAYS`; administratorzy wdrożenia mogą je przeglądać.

Webhooki SMS i iMessage zapisują `process-channel-delivery` przed potwierdzeniem poprawnej wiadomości. Payload i potwierdzenie Message-ID należą do jednej transakcji, więc rollback pozwala ponowić żądanie, a restart API zachowuje przyjętą pracę. Worker ponownie sprawdza organizację, platformę i aktywność bota, a następnie dopasowuje odpowiedzi liczbowe do aktualnych pytań; wygasłe tożsamości SMS nie zatwierdzają starych próśb. Payloady podlegają retencji zadań w tle i są widoczne dla administratorów wdrożenia.

**Kto pisze.** Podpis dowodzi, że żądanie wysłał przekaźnik, a nie kto napisał maila: adres to tylko
deklaracja. Osoba działa z własnymi uprawnieniami dopiero po powiązaniu tego adresu ze swoim kontem
jak każdej innej tożsamości kanału. Każda wiadomość musi zawierać
`sender_authentication: {"dmarc": "pass", "from": "ada@acme.com"}`, potwierdzające poprawny, zgodny
z domeną nagłówka From wynik DMARC dla dokładnie tego adresu. Przekaźnik musi pobrać wynik z zaufanego
serwera odbierającego pocztę, nigdy z nagłówków uwierzytelniania dostarczonych przez nadawcę. Brak,
niepowodzenie lub niezgodność potwierdzenia powoduje pominięcie wiadomości przed ustaleniem konta,
zapisaniem załączników lub obsługą zatwierdzenia. Istniejące przekaźniki muszą dodać to pole przed
aktualizacją; sam podpis HMAC nie wystarcza już do przyjęcia wiadomości.

**Co wraca.** Webhook odpowiada od razu, a agent odpowiada mailem jako odpowiedź na ostatnią wiadomość
nadawcy: `Re:` i ten sam temat, z ustawionymi `In-Reply-To` i `References`, żeby klient poczty
umieścił ją w wątku, oraz z załączonymi plikami, które agent przygotował. Cytowana pod odpowiedzią
historia jest obcinana, zanim agent ją przeczyta. Akceptacja lub pytanie przychodzi jako ponumerowane
linie, a odpowiada się, odpisując samym numerem; numery działają jak w SMS-ach, a pytanie zostaje
otwarte przez dobę.

Przychodzące `references` muszą być listą ciągów bez CR i LF; zachowane wpisy mogą mieć najwyżej 998 znaków. Wiadomości z nieprawidłowymi odwołaniami są ignorowane przed przetwarzaniem. Wielowierszowy temat jest składany do jednego wiersza przed utworzeniem nagłówków odpowiedzi.


## Slack { #slack }

1. **api.slack.com/apps → Create New App → From scratch.** Nadaj aplikacji nazwę
   i wybierz workspace.
2. **OAuth & Permissions → Bot Token Scopes → Add an OAuth Scope** i dodaj
   czternaście scope'ów wymienionych niżej. *Install to Workspace* pozostaje
   wyszarzone, dopóki nie zostanie dodany co najmniej jeden — na to właśnie czeka
   pusta aplikacja.
3. **Install App → Install to Workspace → Allow.** Skopiuj **Bot User OAuth
   Token** (`xoxb-…`).
4. **Event Subscriptions → Enable Events → Subscribe to bot events** i dodaj pięć
   eventów wymienionych niżej.
5. Zarejestruj bota: **Channels → Add channel**, platforma `slack`, wklej token
   bota.
6. Wybierz transport — Socket Mode nie wymaga wystawiania niczego na zewnątrz
   i jest właściwym wyborem na laptopie:
     - **Socket Mode.** *Basic Information → App-Level Tokens → Generate*, scope
       `connections:write`; wklej token `xapp-` w ustawieniach bota tutaj. Żadnego
       Request URL, żadnego signing secret.
     - **Events API.** **Najpierw** wklej signing secret z *Basic Information →
       App Credentials* w ustawieniach bota, a dopiero potem ustaw slackowy
       *Request URL* na `https://your-api.example.com/api/v1/slack/BOT_ID/events`
       — id bota jest w jego wierszu pod **Kanały** (Channels).
7. **App Home → Messages Tab**: włącz go i zaznacz *Allow users to send Slash
   commands and messages from the messages tab*. Bez tego Slack ukrywa pole
   wiadomości bota i wiadomość bezpośrednia jest niemożliwa.
8. Opublikuj agenta, a potem go podepnij: Builder → agent → **Dostępność** →
   bot albo **Kanały** → wiersz bota → **Powiąż agenta** (Bind agent).
9. Zaproś bota na kanał — `/invite @your-bot` — i wspomnij o nim.

!!! tip "Albo wklej manifest i pomiń kroki 2, 4, 6 i 7"

    **App Manifest** w lewej nawigacji przyjmuje całą konfigurację naraz —
    scope'y, eventy, Socket Mode i zakładkę wiadomości — co jest mniej podatne na
    błąd niż jedenaście przejść przez wybierak scope'ów. Utwórz aplikację
    *z manifestu* albo wklej ten manifest na manifest istniejącej aplikacji:

    ```yaml
    display_information:
      name: Support Copilot
    features:
      bot_user:
        display_name: Support Copilot
        always_online: true
      app_home:
        messages_tab_enabled: true
        messages_tab_read_only_enabled: false
    oauth_config:
      scopes:
        bot:
          - chat:write
          - reactions:write
          - files:write
          - files:read
          - app_mentions:read
          - users:read
          - channels:read
          - groups:read
          - channels:history
          - groups:history
          - im:history
          - mpim:history
          - im:read
          - mpim:read
    settings:
      event_subscriptions:
        bot_events:
          - app_mention
          - message.channels
          - message.groups
          - message.im
          - message.mpim
      socket_mode_enabled: true
      token_rotation_enabled: false
    ```

    Dla Events API ustaw zamiast tego `socket_mode_enabled: false` i dodaj
    `request_url` pod `event_subscriptions` — i przeczytaj najpierw następne
    ostrzeżenie, bo Slack waliduje ten URL w chwili zapisania manifestu.

!!! danger "Signing secret wchodzi przed Request URL, a nie po nim"

    Slack weryfikuje nowy Request URL, wysyłając na niego podpisane wyzwanie
    `url_verification`, a to wyzwanie idzie tą samą ścieżką co każdy inny event.
    Bot bez signing secret odpowiada **500 na wszystkie**, więc Slack raportuje
    „Your request URL didn't respond with the correct challenge value" — co czyta
    się jak problem sieciowy, a nim nie jest.

!!! warning "Nie włączaj rotacji tokenów"

    *Advanced token security via token rotation*, na górze **OAuth &
    Permissions**, sprawia, że token `xoxb-` wygasa. Ten deployment trzyma
    statyczny token bota w vaulcie i go nie odświeża, więc bot działa, a potem
    przestaje. Redirect URL-e, PKCE, scope'y tokenów użytkownika, zakresy IP
    i Enterprise-Managed Authorization na tej stronie też są nieużywane —
    zostaw je w spokoju.

### Aplikacja Slack z jednego manifestu { #the-slack-app-from-one-manifest }

Kroki powyżej budują aplikację ręcznie. Ustawienia bota tutaj oferują też
**Skopiuj manifest aplikacji Slack**: w Slacku wybierz *Create New App → From a
manifest*, wklej, zainstaluj i wklej tu z powrotem token bota oraz signing secret.
Manifest kieruje każde żądanie do tego deploymentu i włącza to, co robi z bota
aplikację:

- **Panel asystenta.** Nowy wątek w widoku AI Slacka dostaje trzy podpowiedzi, a
  wątek pokazuje *is thinking…*, gdy agent pracuje.
- **App Home.** Własna zakładka bota podaje jego agenta, mówi, ile runów tej osoby
  czeka na akceptację, i linkuje do konsoli oraz Architekta.
- **`/agent <pytanie>`** pyta agenta tam, gdzie to wpisano, a skrót wiadomości
  **Ask the agent about this** pyta o wiadomość w jej własnym wątku. Oba działają
  dokładnie jak wzmianka: to samo sprawdzenie powiązania, limity i audyt.
- **Przyciski** przy akceptacjach i pytaniach — zob.
  [Akceptacje i pytania jako przyciski](#approvals-and-questions-as-buttons).
- **Unfurle.** Link z konsoli do agenta organizacji pokazuje jego nazwę.

Bot obsługuje dokładnie jednego agenta, więc w wiadomości prywatnej nie ma wyboru
agenta; drugi agent to drugi bot.

Manifest jest **org-ready**, więc administrator Enterprise Grid może zainstalować
aplikację raz dla wszystkich workspace'ów w organizacji; zwykły workspace instaluje
ją tak jak wcześniej. Każda odpowiedź wskazuje workspace osoby pytającej, czego Slack
potrzebuje, żeby ją strumieniować w Gridzie.

### W którą stronę idzie połączenie { #which-way-the-connection-runs }

Ustawienia bota pytają, **jak Slack dociera do AgenticOS**:

- **Slack woła ten deployment.** Slack wysyła każdą wiadomość na publiczny adres
  tego deploymentu, weryfikowaną signing secretem. Manifest podaje adresy URL.
- **AgenticOS łączy się ze Slackiem.** Deployment sam otwiera połączenie (Socket
  Mode) tokenem `xapp-` na poziomie aplikacji, więc nie potrzebuje publicznego
  adresu - to wybór dla deploymentu za firewallem albo on-premise. Manifest włącza
  Socket Mode i nie podaje żadnego URL, bo nic by pod nim nie odpowiedziało.

Formularz pyta tylko o dane, których używa wybrany kierunek.

### Odpowiedzi, które Slack rysuje sam { #answers-slack-draws-itself }

Aplikacje AI w Slacku rysują odpowiedź w trakcie pisania, zamiast edytować ją na
miejscu. Odpowiedź strumieniuje się pod pytaniem, a każda rzecz, którą agent robi
po drodze - wyszukiwanie w sieci, sprawdzenie w wiedzy, obliczenie - jest wierszem,
który przechodzi z „w toku” do „gotowe” albo „nieudane”. Krok, który czytał strony,
linkuje je. Ustawienia bota pokazują kroki jako **oś czasu** albo jako jeden **plan**
z pytaniem w nagłówku, albo wyłączają strumieniowanie, wracając do odpowiedzi
edytowanej raz na sekundę. Strumieniowanie wraca do tego trybu także samo, gdy
Slack odmówi jego rozpoczęcia.

Tabela Markdown w odpowiedzi jest rysowana jako tabela Slacka, a wykres przychodzi
jako obrazek, jak zawsze. Tak samo [wizual](reference/capabilities.md#visuals), narysowany
przeglądarką wdrożenia, gdy `VISUAL_RENDER_CDP_URL` ją wskazuje. Jeśli gotowa odpowiedź nie jest tym, co zostało
wystrumieniowane - guardrail wyjściowy coś zredagował - wiadomość jest przepisywana
w całości.

### Scope'y i eventy { #scopes-and-events }

Czternaście scope'ów tokena bota, każdy zasłużony wywołaniem, które wykonuje
adapter:

| Scope | Co go potrzebuje |
|---|---|
| `chat:write` | `chat.postMessage` oraz `chat.update` dla odpowiedzi przepisywanej w miarę, jak powstaje |
| `reactions:write` | `reactions.add` dla domyślnego potwierdzenia odbioru 👀. Po dodaniu tego zakresu ponownie zainstaluj istniejącą aplikację. |
| `files:write` | `files.upload` — wykres albo plik, który agent odsyła |
| `files:read` | załącznik, który ktoś wrzucił, pobierany z `url_private_download` |
| `app_mentions:read` | bycie zawołanym po nazwie na kanale |
| `channels:history`, `groups:history`, `im:history`, `mpim:history` | eventy `message` oraz `conversations.history` dla zapisu kanału |
| `channels:read`, `groups:read` | `conversations.info`, `.list` i `.members` — odpytania o kanał, które agent może wywołać |
| `im:read`, `mpim:read` | `conversations.members` na wiadomości bezpośredniej. Łatwo go pominąć i cicho, gdy się to zrobi: sprawdzenie członkostwa zawodzi domyślnie na „nie", więc rozmowa, w której nikogo nie dało się potwierdzić, **znika z listy rozmów**, zamiast dawać błąd |
| `users:read` | `users.info`, które zamienia id członków w ludzi |
| `users:read.email` | `users.lookupByEmail`, które znajduje nowego członka, żeby go [powitać](#a-welcome-for-a-new-member). Aplikacja Slacka zainstalowana przed jego dodaniem działa dalej bez niego i nikogo nie wita, dopóki nie zostanie zainstalowana ponownie z nowego manifestu |

Pięć eventów bota: `app_mention`, `message.channels`, `message.groups`,
`message.im`, `message.mpim`.

`message.channels` i `message.groups` dostarczają **każdą** wiadomość z każdego
kanału, na którym jest bot, a nie tylko te, które go wołają — i jest to celowe,
więc zasubskrybuj oba. O tym, czy bot się odezwie, decyduje reguła niżej,
odczytywana z eventu: Slack podstawia `<@U0123>` za prawdziwą wzmiankę, więc
adapter wie, które wiadomości były skierowane do niego, i trzyma się z dala od
reszty. To, że przychodzi cała rozmowa, będzie potrzebne agentowi, który *sam*
decyduje, czy wiadomość zasługuje na odpowiedź; subskrypcji zawężonej do
`app_mention` nie da się poszerzyć po fakcie bez edycji aplikacji Slacka przez
każdego operatora.

| Gdzie | Kiedy odpowiada |
|---|---|
| **Wiadomość bezpośrednia** | Zawsze. Nie ma w pokoju nikogo innego, więc wymaganie wzmianki byłoby proszeniem kogoś, by zwrócił się do jedynego uczestnika |
| **Grupowa wiadomość bezpośrednia** | Tylko gdy zawołany. Dzieli ją kilka osób, więc jest to pokój, a nie rozmowa z jedną osobą |
| **Kanał** | Tylko gdy zawołany — `@the-bot` albo `@agent-slug` dla agenta, który za nim stoi |

Wzmianka liczy się w dowolnym miejscu wiadomości, nie tylko na początku. Uchwyt
wpisany bez pozwolenia Slackowi na jego rozwiązanie zostaje zwykłym tekstem i nie
jest wzmianką — platforma żadnej nie dostarczyła — a `@channel`, `@all`, `@here`
i `@everyone` zwracają się do pokoju, a nie do agenta.

**Wiadomość z załączonym plikiem to wiadomość.** Slack oznacza taką przez
`subtype: file_share` i zarówno plik, jak i wysłany z nim podpis docierają do
agenta — obraz z *„co widzisz?"* pod spodem to jedna tura, a nie dwie. Nadal
odrzucane pozostaje to, w czym platforma opisuje kanał, zamiast ktoś w nim mówić:
edycja, usunięcie, dołączenie, zmiana tematu i cokolwiek, co wrzucił sam bot.

Bot widzi to, z czym aplikacja została zainstalowana, i nic ponadto. Dodanie
scope'a później oznacza reinstalację aplikacji, która wybija nowy token `xoxb-` —
wklej i ten, bo inaczej bot zachowa dostęp, który miał.

!!! info "Bot, który na nic nie odpowiada: co jest raportowane, a co nie"

    Połączenie jest. Bot pollujący, którego strumień się nie otworzył albo
    wciąż zawodzi, ma na swoim wierszu pod **Kanały** plakietkę
    **Niepołączony** (Not connected) wraz z powodem — supervisor wie, a do #1351 wpisywał to do logu
    kontenera i nigdzie indziej.

    Reszta nadal milczy, a to jest kolejność, w jakiej należy to sprawdzać: brak
    agenta podpiętego do bota albo wstrzymane powiązanie (wiersz mówi które),
    brakujący scope albo subskrypcja eventu, a potem błędne `BOT_ID` w Request
    URL. To ostatnie nie może zgłosić się samo: route eventów odpowiada **200 i
    nic nie robi** na id bota, którego nie potrafi znaleźć, i to celowo, bo
    sondujący powinien się dowiedzieć jedynie, że endpoint istnieje — co już
    powiedział mu URL.

Działa na kanałach i w DM-ach. Wiadomość z powiązanego konta wykonuje się jako ta
osoba — nigdy jako bot; wiadomość z konta, którego nikt nie powiązał, wykonuje
się pod powiązaniem i tylko na kanale. Wiadomość bezpośrednia prosi najpierw
o konto, z wyjątkiem [publicznej linii WhatsApp](#whatsapp-public-line).

Powiązane konto, którego członek opuścił organizację albo którego konto zostało
dezaktywowane, jest traktowane jak niepowiązane: odrzucone w wiadomości
bezpośredniej, wykonane pod powiązaniem na kanale. Offboarding nie czyści ani
wiersza członkostwa, ani powiązania konta czatowego, więc rola jest odczytywana
wyłącznie z członkostwa, które nadal może się zalogować.

### Jedna rozmowa na wątek { #one-conversation-per-thread }

**Jednostką jest wątek, a to obejmuje teraz także wiadomość bezpośrednią.**
Wyślij botowi wiadomość, a odpowie w wątku zakorzenionym w twojej; ten wątek to
jedna rozmowa i trzyma swój kontekst tak długo, jak długo ludzie w nim
odpowiadają. Odpowiedz wewnątrz wątku, który już istnieje, a bot dołączy do
tamtego.

Więc dwie osoby pytające o różne rzeczy na tym samym kanale dostają dwie rozmowy
i żadna nie czyta kontekstu drugiej — a jedna osoba pytająca w DM-ie o dwie różne
rzeczy dostaje dwie, z tego samego powodu.

!!! warning "Kontynuowanie rozmowy znaczy odpowiadanie w jej wątku"

    Nowa wiadomość wpisana na dole czatu to **nowa** rozmowa bez pamięci
    o poprzedniej. Taki jest kompromis i jest zamierzony: czat kluczowany sam na
    siebie nigdy się nie przewija, więc w kilka dni wychodzi poza okno kontekstu,
    a każda tura płaci za całą historię za sobą. Wątek na pytanie to kontekst na
    temat, zamiast jednego długiego zapisu, który ktoś musi przycinać.

    DM kluczował się kiedyś na czat. Rozmowy sprzed tej zmiany nie są migrowane —
    przestają być osiągalne, a nic w nich nie ginie.

!!! info "Do niedawna było to zrobione źle"

    Wzmianka na górze kanału kluczowała się kiedyś na kanał, podczas gdy wątek
    otwarty przez odpowiedź kluczował się na wątek. Były to dwie rozmowy, więc
    agent odpowiadał na pytanie, a potem, jedną wiadomość później w wątku, który
    sam przed chwilą utworzył, nie pamiętał go — a w dodatku każda niezwiązana
    wzmianka na tym kanale piętrzyła się w jednej rozmowie.

    Teraz pierwsza wiadomość kluczuje się na wątek, który odpowiedź *dopiero*
    otworzy, więc obie połówki się zgadzają. Rozmowy sprzed poprawki nie są
    migrowane; po prostu przestają być osiągalne, a nic w nich nie ginie.

## Telegram { #telegram }

1. Utwórz bota u @BotFather, skopiuj token.
2. **Channels → Add channel**, platforma `telegram`.
3. Zarejestruj webhook z poziomu UI albo uruchom polling w środowisku
   deweloperskim — publiczny URL nie jest potrzebny.

Aby zarejestrować bota z terminala, pomiń `--token`: polecenie zapyta o token bez
wyświetlania go i bez zapisywania w historii powłoki. Gdy wdrożenie ma kilka
organizacji, dodaj `--org <organization-id>`.

```bash
uv run agenticos cmd channel-add-bot --platform telegram --name "Support" --mode jwt_linked
```

W automatyzacji użyj `--token-file /run/secrets/telegram-token` albo `--token-file -`,
aby czytać ze stdin. Plik UTF-8 musi zawierać jeden token o długości 10–500 znaków
z opcjonalnym końcowym znakiem nowej linii. Ogranicz dostęp do pliku do operatora wdrożenia.
Nie łącz `--token-file` z `--token`. Dotychczasowe wywołania z `--token` nadal działają,
ale jawny sekret może pozostać w historii powłoki i argumentach procesu.
Sama rejestracja nie przypisuje agenta; przed testem powiąż opublikowanego agenta.
Te opcje wprowadzania tokenu działają też dla pozostałych platform botów.

To rejestracja webhooka wręcza Telegramowi sekret bota, a **bot bez sekretu
odrzuca każde wywołanie webhooka**, zamiast mu zaufać. Więc bot przełączony
z pollingu na tryb webhooka musi mieć zarejestrowany webhook, zanim cokolwiek
odpowie: sekret jest wybijany przy zmianie trybu, a Telegram dowiaduje się o nim
dopiero przy rejestracji webhooka.

Bot ustawia swoje menu komend — `/agents` mówi, który agent odpowiada i co robi,
obok `/new`, `/link` i `/help` — pokazuje *pisze…* w trakcie pracy i nazywa krok,
na którym jest, wysyła odpowiedzi jako HTML Telegrama przekonwertowany z Markdownu
agenta, więc bloki kodu i linki przetrwają, a w grupie z tematami odpowiada w tym
samym temacie.

Odpowiedź przesyłana strumieniowo jest formatowana tak samo, gdy
się skończy. Punkty listy zaczynają się od `•`, a lista zadań pokazuje ☐ i ☒.
Odpowiedź dłuższa niż 4096 znaków Telegrama przychodzi jako kilka
wiadomości, a blok kodu przecięty między dwiema z nich jest zamykany i otwierany
ponownie.

## Mattermost { #mattermost }

W **Kanały → Dodaj kanał → Mattermost** wybierz **Konfiguracja ręczna**, aby użyć
istniejącego bota, lub **Użyj pluginu**, aby przejść przez instalację. Po połączeniu
w Mattermoście przycisk **Odśwież kanały** wczyta listy kanałów i powiązań agentów.

### Zainstaluj plugin konfiguracji { #install-the-setup-plugin }

Pobierz gotową [paczkę wydania i sumy kontrolne](https://github.com/vstorm-co/agenticos-mattermost/releases/latest) lub zbuduj plugin ze źródeł.

[Plugin serwerowy Mattermost](https://github.com/vstorm-co/agenticos-mattermost)
tworzy lokalnego bota i łączy go z agentem we własnej instancji AgenticOS.
Zbuduj paczkę dla Linuxa amd64/arm64, wgraj ją w zarządzaniu pluginami Mattermosta
i ustaw adres HTTPS AgenticOS, ID organizacji oraz ID opublikowanego agenta.
Jako administrator systemowy Mattermosta wywołaj `/agenticos connect` w docelowym
kanale zespołu. Prywatny formularz używa krótkotrwałego tokenu dostępu AgenticOS
jednorazowo; plugin go nie zapisuje. Konfiguracja wymaga `channels:manage` oraz
uprawnienia do publikowania agenta. Token bota trafia bezpośrednio do Vault instancji.

`/agenticos invite` dodaje bota do kolejnego wskazanego zespołu i kanału.
`/agenticos disconnect` cofa token bota i usuwa kanał w AgenticOS; samo wyłączenie
pluginu nie cofa dostępu. `/agenticos status` pokazuje stan rejestracji, nie stan
połączenia na żywo. Każda osoba nadal musi powiązać własną tożsamość AgenticOS.
Nie potrzeba AgenticOS Bridge ani rejestracji aplikacji dostawcy. Pierwsza paczka
ma lokalne testy automatyczne; odbiór na działającym Mattermoście pozostaje do
wykonania. README pluginu opisuje instalację, sprzątanie i odzyskiwanie konfiguracji.

### Konfiguracja ręczna { #manual-setup }


Mattermost jest self-hostowany, więc bot niesie **URL twojego serwera** obok
swojego tokena — nie ma api.mattermost.com, do którego można by się cofnąć.
Rejestracja bota bez tego URL-a jest odrzucana, a nie przyjmowana i odkrywana
później: bot, który nie zna swojego serwera, nie może odpowiedzieć, nie może
otworzyć swojego strumienia eventów i nie może pobrać pliku, który ktoś załączył.

Dwie drogi do środka; wybieraj według tego, czy twój Mattermost może sięgnąć do
tego deploymentu.

**Strumień eventów (nic nie wystawione na zewnątrz).** Właściwy wybór za VPN-em.

1. W Mattermoście *Integrations → Bot Accounts → Add Bot Account*. Skopiuj token,
   który zostanie pokazany raz — to jest **token bota**.
2. Zarejestruj go: **Channels → Add channel**, platforma `mattermost`, wklej token
   i ustaw **URL serwera** (Server URL) na swój Mattermost, np.
   `https://mattermost.acme.internal` albo `http://mattermost:8065` wewnątrz
   compose. Pole tokena webhooka zostaw puste.
3. Dodaj bota do **zespołu**, czego *Integrations → Bot Accounts* nie robi:
   *System Console → User Management → Users*, znajdź go, **Manage Teams**, dodaj
   zespół — albo `mmctl team users add <team> <bot>`. Do tego czasu kanał odmawia
   go wpuścić, mówiąc, że „is not a part of this team".
4. Zaproś bota na kanał. Deployment otwiera uwierzytelniony WebSocket do twojego
   serwera i każdy event `posted` przychodzi właśnie na nim.

**Każdy** post, i to jest rzecz, którą trzeba wiedzieć o tym transporcie: socket
nie jest subskrypcją wiadomości skierowanych do bota, jest kanałem. Więc regułą
jest ta, którą kieruje się kolega z pracy — a należy ona do bota, a nie do jednego
sposobu dotarcia do niego, więc webhook wychodzący niżej słucha tej samej tabeli:

| Gdzie | Kiedy odpowiada |
|---|---|
| **Wiadomość bezpośrednia** | Zawsze. Nie ma w pokoju nikogo innego, więc wymaganie wzmianki byłoby proszeniem kogoś, by zwrócił się do jedynego uczestnika |
| **Kanał** | Tylko gdy zostanie zawołany — `@the-bot` albo `@agent-slug` dla jednego z agentów na nim wystawionych |

*Skąd* wie, że został zawołany, należy już do transportu, bo oba payloady mówią
różne rzeczy:

| Transport | Co czyta |
|---|---|
| **Strumień eventów** | Własną listę wzmianek Mattermosta przy każdym evencie `posted`, zestawioną z kontem, które bot rozwiązuje raz na sesję |
| **Webhook wychodzący** | `trigger_word`, na którym odpaliła się integracja. Ciało nie niesie listy wzmianek, więc `@the-bot` nie da się tu odczytać — ustaw trigger word na uchwyt bota, jeśli tak mają do niego trafiać ludzie |

`@agent-slug` nie potrzebuje żadnego z nich i działa na obu: jest odczytywany
z tekstu, bo slug to nazwa w *tym* produkcie, więc nigdy nie ma go na liście
wzmianek.

Strumień czyta listę, zamiast dopasowywać tekst, z tego samego powodu: `@ada` to
ktoś, czyjej nazwy wyświetlanej bot nie potrafi rozwiązać, a bot nazwany `bot`
nie powinien odpowiadać na słowo „robot". Uchwyt, który okazuje się nie nazywać
ani bota, ani żadnego z jego agentów, dostaje odpowiedź w wiadomości bezpośredniej
i jest pomijany na kanale, bo tam był czyimś kolegą z pracy.

**`@channel`, `@all`, `@here` i `@everyone` zwracają się do pokoju, a nie do
agenta.** Mają kształt sluga, a wzmianka obejmująca cały kanał umieszcza każdego
członka kanału — łącznie z botem — na własnej liście wzmianek platformy, więc
ogłoszenie czytało się jak wiadomość wołająca agenta, którego nikt nie ma. Te
cztery uchwyty nigdy nie są tutaj wzmianką, a agent nazwany tak jak któryś z nich
dostaje `-agent` na końcu uchwytu, żeby pozostał osiągalny.

Jeśli własnego konta bota nie da się rozwiązać, strumień odpowiada na wszystko,
tak jak robił, zanim ta reguła istniała: zamilknięcie na serwerze, który nie chce
powiedzieć, kim jesteśmy, jest gorszą z dwóch porażek. Webhook nie ma takiego
zachowania awaryjnego i go nie potrzebuje — integracja bez trigger worda to filtr
kanału, a filtr kanału nie mówi nic o tym, do kogo post był skierowany.

**Webhook wychodzący.** Dla Mattermosta, który może sięgnąć do tego API.

1. Utwórz konto bota i zarejestruj je dokładnie tak jak wyżej.
2. *System Console → Integrations → Outgoing Webhooks → Add*, z callback URL
   `https://your-api.example.com/api/v1/mattermost/BOT_ID/webhook` — id bota jest
   w wierszu, gdy tylko bot zostanie zarejestrowany, a `channel-webhook-register`
   wypisuje cały URL. Jego **trigger words** są tym, co adresuje bota na tym
   transporcie, zgodnie z tabelą wyżej; zostaw je puste, a na kanale dotrze do
   niego tylko `@agent-slug`.
3. Mattermost pokazuje **token**, gdy webhook zostanie zapisany. Wklej go tutaj
   w pole **Webhook token** bota.

Token to ta jedna rzecz, którą ludzie mylą dwukrotnie, więc warto być
precyzyjnym: **generuje go Mattermost, a ty wklejasz go do AgenticOS** — odwrotny
kierunek niż w Telegramie, gdzie to ten deployment generuje sekret i wręcza go
przy rejestracji webhooka. Dla Mattermosta nic nie jest generowane lokalnie, bo
wartość wygenerowana lokalnie to wartość, której Mattermost nigdy nie wyśle.

Mattermost nie podpisuje ciał webhooków tak, jak robi to Slack — token w payloadzie
jest całym sprawdzeniem — więc **bot bez tokena webhooka odrzuca każde wywołanie**,
zamiast mu zaufać. Wiersz bota mówi o tym plakietką.

Każdą z tych dróg da się przejść z linii poleceń, co jest jedynym sposobem na
deploymencie, na który nie jest skierowana żadna przeglądarka:

```bash
uv run agenticos cmd channel-add-bot \
    --platform mattermost --name "Ops" --token <bot-token> \
    --org <organization-id> \
    --api-base-url https://mattermost.acme.internal \
    --webhook-secret <token-from-mattermost>   # omit for the event stream

uv run agenticos cmd channel-test-message --bot-id <uuid> --chat-id <channel-id>
```

**Czym może być URL serwera.** Schemat i kształt są sprawdzane — http albo
https, host, bez `user:pass@` — a adres prywatny lub loopback jest celowo
dozwolony, bo self-hostowany Mattermost za VPN-em to właśnie ten deployment, dla
którego to istnieje. Adresy metadanych instancji są wyjątkiem i są odrzucane.
Granicą, która faktycznie trzyma, jest uprawnienie do zarządzania botami kanałów,
a nie to sprawdzenie.

**Token zostaje przy swoim serwerze.** Przeniesienie self-hostowanego bota -
Mattermost, Matrix albo iMessage - na inny host wymaga ponownego podania tokenu w
tym samym zapisie; nowa ścieżka na tym samym hoście go zachowuje.

Akceptacje i pytania przychodzą jako przyciski. Mattermost wywołuje każdy przycisk
pod `https://your-api.example.com/api/v1/mattermost/BOT_ID/actions`, więc serwer
Mattermost musi sięgać do API; w sieci prywatnej dodaj host API w *System Console →
Developer → Allow untrusted internal connections to*.

### `/agent` w Mattermost { #agent-in-mattermost }

Komenda slash pyta agenta tam, gdzie ją wpisano, tak jak `/agent` w Slacku. W
Mattermost: *Integrations → Slash Commands → Add Slash Command*: słowo wyzwalające
`agent`, metoda `POST` i adres żądania, który pokazują ustawienia bota. Mattermost
pokaże wtedy token; wklej go w pole **Token komendy slash** (Slash command token) bota. Każde żądanie go
niesie, a bot bez niego odrzuca wszystkie.

## Microsoft Teams { #microsoft-teams }

Bot Teams to zasób **Azure Bot**, utworzony jako **jednodzierżawowy** w twojej
dzierżawie Entra — Microsoft przestał tworzyć wielodzierżawowe zasoby botów w lipcu
2025 — i obsługiwany przez własny protokół Bot Connectora, a nie przez SDK (#1985).

1. W portalu Azure utwórz **Azure Bot** typu *Single Tenant*. W *Configuration*
   skopiuj **Microsoft App ID** i dzierżawę, a w *Certificates & secrets* rejestracji
   aplikacji utwórz **sekret klienta**.
2. Zarejestruj go: **Kanały → Dodaj kanał**, platforma `teams`, z sekretem jako
   tokenem oraz identyfikatorami aplikacji i dzierżawy obok.
3. Wklej **punkt końcowy wiadomości** pokazany w ustawieniach bota do konfiguracji
   Azure Bot i włącz w nim kanał **Microsoft Teams**.
4. **Pobierz pakiet aplikacji** z ustawień bota — manifest i dwie ikony, zbudowane
   dla tego bota — i prześlij go do katalogu aplikacji Teams w swojej dzierżawie.
   Dodaj aplikację do czatu osobistego, czatu grupowego albo zespołu.

**Każda aktywność jest weryfikowana, zanim zostanie odczytana.** Bot Connector
podpisuje każdą tokenem JWT: podpis jest sprawdzany względem kluczy publikowanych
przez wystawcę, wystawcą musi być Bot Framework albo twoja dzierżawa, odbiorcą musi
być App ID tego bota, token nie może być przeterminowany, a usługa, którą wskazuje,
musi być usługą tej aktywności. Żądanie, które nie przejdzie któregoś z tych
sprawdzeń, kończy się 401. Bot jest jednodzierżawowy, więc aktywność z innej
dzierżawy też jest odrzucana, a token bota trafia wyłącznie pod adres Bot Connectora.

| Gdzie | Kiedy odpowiada |
|---|---|
| Czat osobisty | Na każdą wiadomość. Czat to jedna rozmowa |
| Czat grupowy | Gdy zostanie @wspomniany |
| Kanał | Gdy zostanie @wspomniany, w wątku, w którym go zapytano — każdy wątek to osobna rozmowa |

**Kto mówi**, to identyfikator obiektu Entra członka, taki sam w każdym czacie
dzierżawy. Tam, gdzie to wdrożenie loguje ludzi przez Entra w tej samej dzierżawie,
niepołączone konto Teams zostaje połączone z członkiem, który loguje się adresem
podanym przez listę członków Teams, bez klikania w link; wszędzie indziej działa
przepływ łączenia jak na każdej platformie, a `require_link` decyduje tak jak tam.
Konto odłączone przez właściciela pozostaje odłączone, dopóki sam go nie połączy,
a członkowie z własnym drugim składnikiem łączą się przez przepływ linku, tak
samo wszyscy, gdy każde logowanie go wymaga (polityka MFA albo
`OIDC_REQUIRED_ACR_VALUES`).

**Zatwierdzenia i pytania to karty Adaptive Card.** Naciśnięcie jest rozstrzygane
jako członek, który nacisnął, a karta zostaje zastąpiona tym, co wybrano. Plik
wysłany przez agenta trafia do czatu osobistego przez kartę zgody Teams; w czacie
grupowym albo na kanale odpowiedź go wymienia, bo Teams nie przyjmuje tam plików od
bota. Wykres jest rysowany w wiadomości.

**Rutyna może publikować swoją odpowiedź w Teams.** Każda rozmowa, w której jest
bot, jest zapamiętywana. W polu **Publikuj odpowiedź także w Teams** (Also post the answer to Teams) rutyna wskazuje
kanał zespołu, w którym jest bot jej agenta, albo czat grupowy, w którym jest ten
bot i w którym Teams pokazuje Ciebie. Odpowiedź z każdego uruchomienia bot publikuje tam
jako nową wiadomość, pod nazwą rutyny, bez wspominania go przez nikogo. Czat
osobisty nigdy nie jest proponowany — należy do kogoś.

Czat grupowy jest prywatny dla jego uczestników, więc obowiązują te zasady:

- Czat grupowy może wybrać tylko twórca rutyny i tylko taki, w którym Teams pokazuje
  jego połączone konto.
- Jeśli ktoś inny zmieni w rutynie cokolwiek poza jej wstrzymaniem, na przykład jej
  wiadomość, nazwę lub harmonogram, publikowanie się zatrzymuje.
- Przed każdą publikacją Teams jest pytany ponownie. Jeśli twórca opuścił czat albo
  odłączył konto, albo Teams nie odpowiada, nic nie zostaje opublikowane.

Dziennik runów i tak zachowuje każdą odpowiedź. Aby Twoja pamięć i połączenia nie
trafiały do wspólnego czatu, wyłącz **Uruchamiaj jako ja** (Run as me): rutyna działa
wtedy jako agent, tylko z dostępem samego agenta.

## Google Chat { #google-chat }

Zarejestruj samodzielną aplikację Chat w projekcie Google Cloud z kontem
Google Workspace. Wybierz konfigurację aplikacji Chat bez dodatku Google Workspace.

1. W konsoli Google Cloud wybierz lub utwórz projekt, włącz **Google Chat API**
   i utwórz w nim **konto usługi**. Dodaj do konta usługi **klucz JSON** i pobierz go.
2. Zarejestruj bota: **Kanały → Dodaj kanał**, platforma **Google Chat**, i wklej
   pobrany klucz jako **klucz konta usługi**. Zachowywane są tylko adres konta i
   klucz prywatny, zapieczętowane w vault.
3. W **Configuration** Chat API nadaj aplikacji nazwę i awatar, wybierz **HTTP
   endpoint URL** jako połączenie i wklej **adres URL punktu końcowego HTTP**
   widoczny w ustawieniach bota. Ustaw też **Authentication Audience** na **HTTP
   endpoint URL**. W sekcji *Visibility* wybierz, kto w Twojej domenie może dodać
   aplikację.
4. Opublikuj agenta i powiąż go z botem w **Kanały → Powiąż agenta** lub
   na karcie **Dostępność** agenta. Dodaj aplikację Chat do pokoju albo
   otwórz z nią wiadomość bezpośrednią.

**Każde zdarzenie jest weryfikowane, zanim zostanie odczytane.** Google podpisuje
każde z nich tokenem identyfikacyjnym OpenID Connect: podpis jest sprawdzany
kluczami publikowanymi przez Google, wystawcą musi być Google, odbiorcą (audience)
musi być własny adres punktu końcowego tego bota, token nie może być wygasły i
musi być wystawiony dla konta usługi samego Chat (`chat@system.gserviceaccount.com`).
Żądanie, które nie spełnia któregokolwiek z tych warunków, dostaje 401, zanim
zostanie użyte jakiekolwiek pole treści. Odbiorca *Project number* podpisuje
inaczej i nie jest akceptowany, więc odbiorcą musi być adres punktu końcowego.

Użyj publicznego adresu HTTPS z ustawień bota. Jego domena i schemat
pochodzą z `PUBLIC_BASE_URL`. Używaj tego endpointu wyłącznie dla tej aplikacji.
Po jego zmianie zaktualizuj też konfigurację Google Cloud, aby adres webhooka
i odbiorca tokena nadal się zgadzały.

Wiadomości trafiają do kolejki agenta, a konto usługi publikuje odpowiedź przez
Chat API. Dzięki temu run może trwać dłużej niż 30 sekund, przez które Chat
czeka na odpowiedź synchroniczną.

| Gdzie | Kiedy odpowiada |
|---|---|
| Wiadomość bezpośrednia | Na każdą wiadomość. Czat jest jedną rozmową |
| Pokój z wątkami | Gdy zostanie oznaczony przez @ albo użyto jego polecenia ukośnikowego, w wątku, w którym padło pytanie — każdy wątek to osobna rozmowa |
| Pokój bez wątków | Gdy zostanie oznaczony przez @ albo użyto jego polecenia ukośnikowego. Pokój jest jedną rozmową |

Tematy w starszych pokojach grupowanych również mają osobne rozmowy.
Odpowiedź do wątku, który stał się niedostępny, zostaje w konsoli.

**Kto mówi**, wynika z identyfikatora nadawcy w Chat. Aby użyć bota jako
członek AgenticOS, wyślij `/link` w wiadomości bezpośredniej i potwierdź
powiązanie własnym kontem w konsoli. Dotyczy to również logowania przez Google.

**Zatwierdzenia i pytania to karty.** Naciśnięcie jest rozstrzygane jako członek,
który nacisnął, a karta zostaje zastąpiona tym, co wybrano. Odpowiedzi są
strumieniowane do jednej wiadomości przepisywanej w miarę pisania przez agenta,
a odpowiedź dłuższa niż jedna wiadomość jest kontynuowana w następnej.

**Czego aplikacja Chat nie potrafi.** Chat API przyjmuje plik od aplikacji tylko
z poświadczeniami osoby, nigdy z własnymi poświadczeniami aplikacji, więc plik
lub wykres utworzony przez agenta jest wymieniany w odpowiedzi zamiast
załączony; jest w konsoli. Reakcje także wymagają poświadczeń osoby, więc bot
Google Chat nie potwierdza wiadomości reakcją. Plik przesłany przez kogoś w
wiadomości do bota jest odczytywany; plik udostępniony z Dysku nie, bo aplikacja
nie ma dostępu do Dysku tej osoby.

Rutyna utworzona w wiadomości bezpośredniej z botem publikuje swoje odpowiedzi z
powrotem w tej wiadomości bezpośredniej, jak na innych platformach czatu
([Odpowiedzi rutyn w czacie prywatnym](#routine-answers-in-a-private-chat)).

## Discord { #discord }

Bot Discorda to aplikacja w Discord Developer Portal, z którą wdrożenie rozmawia
przez własny Gateway i REST API Discorda, bez biblioteki pośrodku (#2079).
Wiadomości, komendy slash i naciśnięcia przycisków przychodzą jednym połączeniem
Gateway bota, więc **wdrożenie nie potrzebuje publicznego adresu dla Discorda**, a
bot Discorda nie ma trybu webhooka.

1. W [Developer Portal](https://discord.com/developers/applications) utwórz
   aplikację. W sekcji **Bot** zresetuj i skopiuj **token** oraz włącz **Message
   Content Intent**. Bez niego Discord odrzuca połączenie, a wiersz bota mówi,
   który przełącznik włączyć. W sekcji **Installation** ustaw **Install Link** na
   *None*, a potem w sekcji **Bot** wyłącz **Public Bot**. Bota publicznego każdy
   może dodać do własnego serwera, więc bot odmawia
   połączenia, dopóki jest publiczny. Bot, który stał się publiczny w trakcie
   połączenia, zatrzymuje się, gdy następnym razem zostanie dodany do serwera.
2. W **OAuth2 → URL Generator** zaznacz scope'y `bot` i `applications.commands`
   oraz uprawnienia **View Channels**, **Send Messages**, **Send Messages in
   Threads**, **Create Public Threads**, **Read Message History** i **Attach
   Files**, a potem otwórz ten URL, żeby dodać bota do serwera. Bez **Attach
   Files** plik albo wykres wysłany przez agenta zostaje odrzucony, a wraz z nim
   przepada tekst wysłany razem z nim.
3. Zarejestruj go: **Kanały → Dodaj kanał**, platforma `discord`, z tokenem.

**Jawnie zatwierdź serwery.** W formularzu dodawania lub edycji bota uzupełnij **Zatwierdzone ID serwerów Discorda**. Włącz tryb deweloperski Discorda, skopiuj ID każdego serwera i oddziel ID przecinkami lub spacjami. W CLI przekaż `--discord-guild 123456789012345678` do `channel-add-bot`; powtórz opcję dla kolejnych serwerów. Pusta lista pozwala tylko na wiadomości prywatne. Instalacje zgłoszone przez READY nie są zatwierdzeniami; usunięcie i ponowne dodanie bota nie omija listy.

`/ask` potwierdza interakcję prywatnie przed odczytem kanału lub sprawdzaniem dostępu w bazie. Pytanie trafia do kanału dopiero po zgodzie; odmowy i zaproszenia do połączenia konta pozostają prywatne. Zaproszenia zużywają limit nadawcy. Zatwierdzenie serwera wybiera miejsca; `jwt_linked` lub `require_link` nadal decyduje, czy wymagane jest konto organizacji. Dostęp do zapisanej rozmowy w konsoli wymaga **View Channel** i **Read Message History**, a w wątku prywatnym także członkostwa.

Bot rejestruje swoje komendy, gdy się łączy: `/ask`, `/agents`, `/new`, `/link`,
`/unlink` i `/help`, a do tego **Ask the agent** w menu *Apps* każdej wiadomości.
Discord potrafi chwilę zwlekać, zanim pokaże nowe komendy na każdym serwerze.

| Gdzie | Kiedy odpowiada |
|---|---|
| Wiadomość prywatna | Na każdą wiadomość. Wiadomość prywatna to jedna rozmowa, a `/new` zaczyna ją od nowa |
| Kanał serwera | Gdy zostanie @wspomniany albo wiadomość na niego odpowiada. Odpowiedź otwiera wątek na pytaniu, a wątek jest rozmową |
| Wątek otwarty przez bota | Na każdą wiadomość w nim |
| `/ask` | Wszędzie: pytanie, do 2000 znaków, zostaje opublikowane, a odpowiedź trafia do wątku pod nim |
| *Apps → Ask the agent* | Na każdej wiadomości: agent jest pytany o tę wiadomość, w wątku na niej |

`/agents`, `/link` i pozostałe komendy odpowiadają prywatnie, tylko temu, kto je
wywołał. `/new` zaczyna od nowa rozmowę w wątku; na kanale serwera, gdzie każda
wzmianka i tak zaczyna nową, mówi to zamiast tego. Na kanale, gdzie bot nie może otwierać wątków, odpowiedź jest zamiast tego
odpowiedzią na pytanie, a odpowiedź na nią kontynuuje tę samą rozmowę.

**Odpowiedź jest pisana w miejscu.** Bot publikuje jedną wiadomość i edytuje ją w
miarę, jak odpowiedź spływa, przechodząc po 2000 znakach do kolejnych wiadomości.
Zapisywany jest tylko tekst, który guardraile już sprawdziły, więc zredagowany
sekret nie pojawia się nawet na moment. Nic, co publikuje bot, nikogo nie
powiadamia: `@everyone` i wzmianki o rolach w odpowiedzi zostają zwykłym tekstem.

**Zatwierdzenia i pytania to przyciski**, a dla pytania z więcej niż 25 opcjami
listy wyboru. Pod każdą odpowiedzią są kciuki, a kciuk w dół otwiera formularz
Discorda z pytaniem, co było nie tak. Na Discordzie pytanie nie dostaje reakcji.

**Kto mówi**, to identyfikator użytkownika Discorda, łączony z członkiem przez
`/link` jak na każdej platformie. Rozmowa z kanału serwera jest pokazywana w
konsoli tym, którzy nadal widzą ten kanał, według ról serwera i nadpisań uprawnień
kanału, bo tym na Discordzie jest bycie na kanale. Wątek prywatny jest tylko na
zaproszenie, więc jest osobnym pokojem: rozmowa z niego jest pokazywana
wyłącznie tym, którzy nadal są w tym wątku, a notatki, które agent tam
prowadzi, nie są wspólne z kanałem.

**Wątek, do którego bota dołączono w trakcie, jest czytany najpierw.** Ostatnie
wiadomości w nim, z autorem i czasem, oraz pliki, które tam wrzucili ludzie,
trafiają do agenta przed odpowiedzią, tak jak na Slacku i Mattermoście; pliki
wrzucone przez samego bota są pomijane. Potrzebne jest **Read Message History**,
a `read_channel_history` czyta wątek albo kanał tak samo, gdy pozwala na to
powiązanie.

### Role serwera jako grupy { #discord-roles }

Administrator może zmapować rolę z jednego z serwerów bota na grupę organizacji
(#2569). Otwórz **Kanały**, a potem akcję **Role Discorda** w wierszu bota. Serwer i
rolę wybiera się spośród tego, co bot sam odczytuje z Discorda, więc `@everyone` i
role, którymi Discord zarządza dla bota, nie są oferowane. Utworzenie mapowania
wymaga `members:manage`, a trasy wymagają też `channels:manage`.

Połączony członek, który ma tę rolę, trafia do grupy przed każdą wiadomością wysłaną
do któregokolwiek z botów Discorda organizacji, a także przy zadaniu
`sync-discord-roles` co 15 minut. Opuszcza grupę, gdy rola zostanie mu odebrana, a
zadanie zauważa to u kogoś, kto przestał pisać do bota. Bot pyta Discorda o role
jednego członka naraz, więc nie potrzebuje uprzywilejowanego intentu, a nowe
mapowanie umieszcza ludzi przy ich następnej wiadomości, nie od razu.

Te sprawdzenia przed wiadomością liczą się do `rate_limit_rpm` nadawcy w osobnym
limicie, łącznie z poleceniami takimi jak `/help`. Nadawca, który go przekroczy,
dostaje prośbę o zwolnienie, a Discord nie jest pytany ponownie, dopóki minuta
nie minie.

Mapowanie może też wskazać rolę w organizacji. Połączona osoba z tą rolą, która nie
jest jeszcze członkiem, dołącza wtedy do organizacji z tą rolą, co oszczędza
zapraszania po kolei każdego z serwera społeczności. Wskazanie roli wymaga
`roles:manage` i tylko roli, którą własna rola wywołującego ściśle przewyższa.
Kolejność między kilkoma pasującymi rolami i zasady tego, czego synchronizacja nigdy
nie dotyka, są takie same jak w
[synchronizacji katalogu](directory.md#what-the-sync-never-touches):

- Liczy się tylko połączone konto. Użytkownik Discorda, który nigdy nie uruchomił
  `/link`, nie trafia nigdzie, jakiekolwiek ma role.
- Rola pasuje tylko na serwerze, który wskazuje mapowanie, odczytana przez bota,
  do którego mapowanie należy. Ten sam identyfikator roli na serwerze innego bota
  nie pasuje do niczego.
- Synchronizacja zmienia tylko wiersze, które sama utworzyła, oznaczone **Discord**
  na stronie członków i w grupie. Członkostwo w grupie dodane ręcznie zostaje, gdy
  rola zostanie odebrana, członkostwo utworzone przez administratora zachowuje swoją
  rolę, a właściciel nigdy nie jest degradowany ani usuwany. Ktoś, kogo
  synchronizacja przyjęła do organizacji, opuszcza wszystkie jej grupy, gdy
  synchronizacja go usuwa, tak jak ktoś usunięty ręcznie.
- Gdy nie można odczytać serwera, jego grupy zostają. Możliwe role organizacji zachowują tylko uprawnienia, które osoba już miała; nieczytelne mapowanie `viewer` nie zachowa `admin`. Potwierdzone nadania nadal działają.

Cała synchronizacja ma wspólny limit dziesięciu sekund na sieć. Odczyty REST dzielą limit `rate_limit_rpm` bota dla użytkownika między wszystkie jego konta, osobno od limitu sprawdzeń przed wiadomością. Usunięcie zmapowanej grupy wymaga też `channels:manage`.

Odczyt listy serwerów dopuszcza jedno równoczesne żądanie na organizację. Stronicowanie i role dzielą dziesięciosekundowy budżet, a role są pobierane dla najwyżej ośmiu serwerów naraz. Przekroczenie obsługiwanego limitu 2500 serwerów lub niepełna odpowiedź kończy się jawnym błędem.

Odłączenie konta Discorda odbiera to, co dały jego role, chyba że nadal zapewnia to
inne połączone konto Discorda. Usunięcie mapowania odbiera to, co ono dało, przy
następnej wiadomości danej osoby albo przy następnym przebiegu zadania. Usunięcie
bota lub zmapowanej grupy albo nowy token bota odbiera to samo, więc wymaga tego,
czego wymaga usunięcie każdego z tych mapowań. Każda zmiana
trafia do dziennika audytu jako `discord.member_added`, `discord.role_changed`,
`discord.member_removed`, `discord.group_joined` lub `discord.group_left`, a
utworzenie lub usunięcie mapowania jako `discord.mapping_created` lub
`discord.mapping_deleted`.

Jeszcze nie: jedno połączenie obsługuje bota na najwyżej 2500 serwerach, powyżej
których Discord wymaga shardingu, a bot zatrzymuje się z tym powodem. Narzędzia
członków kanału, jego szczegółów i wyszukiwania kanałów nie są oferowane na
Discordzie.

Gdy obie ścieżki dają członkostwo, przy logowaniu pierwszeństwo ma katalog.
Po utracie dostępu z katalogu aktywna rola Discorda przejmuje ten sam wiersz bez
cofania kluczy. Zobacz [przekazywanie członkostwa](directory.md#what-the-sync-never-touches).

## Matrix { #matrix }

Bot Matrixa to zwykłe konto na twoim własnym homeserverze, z którym wdrożenie
rozmawia przez Client-Server API, bez biblioteki pośrodku (#2081). Wszystko
przychodzi przez long-poll `/sync` bota, więc **wdrożenie nie potrzebuje
publicznego adresu dla Matrixa**, a bot Matrixa nie ma trybu webhooka. Miejsce,
w którym bot przestał czytać, jest przechowywane w Redisie wdrożenia, więc po
restarcie bot wznawia od niego. Przy pierwszym starcie konta bot pomija historię
pokoju, zamiast na nią odpowiadać.

Luki w ograniczonym batchu `/sync` są odtwarzane chronologicznie stronami po
50 wiadomości od ostatniego zapisanego kursora, także po restarcie. Każda strona
trafia do kolejki przed odczytem następnej; kursor zmienia się dopiero po
pomyślnym przyjęciu całego batcha.

!!! warning "Na razie tylko pokoje nieszyfrowane"

    Bot czyta pokoje bez szyfrowania end-to-end. Zaproszenie do zaszyfrowanego
    pokoju lub czatu bezpośredniego odrzuca z powodem, który widzi zapraszający,
    a w pokoju, w którym szyfrowanie włączono później, milczy. Szyfrowanie to
    drugi etap #2081. Adapter sprawdza aktualny stan szyfrowania przed
    przyjęciem wiadomości i przed wysłaniem odpowiedzi, edycji lub reakcji.
    Jeśli nie może odczytać stanu, nie wysyła tekstu jawnego.
    Jeśli zaproszenie pomija stan szyfrowania, bot sprawdza go po dołączeniu
    i opuszcza pokój, gdy szyfrowanie jest włączone.

1. Utwórz na homeserverze konto dla bota, na przykład `@agent:example.org`.
2. Zdobądź dla niego **token dostępu** (access token):
    - Na homeserverze za Matrix Authentication Service (MAS) wydaj token
      zgodności na hoście MAS:
      `mas-cli manage issue-compatibility-token <username>`. MAS 1.5 i nowsze
      potrafią też utworzyć sesję osobistą w ustawieniach konta.
    - Na homeserverze bez MAS zaloguj się raz hasłem konta:
      `curl -XPOST https://matrix.example.org/_matrix/client/v3/login -d
      '{"type":"m.login.password","identifier":{"type":"m.id.user","user":"agent"},"password":"…"}'`
      i zachowaj `access_token` z odpowiedzi. Nie wylogowuj tej sesji: jej token
      należy do bota.
3. Zarejestruj go: **Kanały → Dodaj kanał**, platforma `matrix`, z tokenem i
   **URL-em klienta** homeservera (`https://matrix.example.org`). Gdy strumień
   się otwiera, bot pyta homeserver, kim jest. Token, który homeserver odrzuca,
   zatrzymuje bota, a jego wiersz to mówi.
4. Zaproś bota do pokoju albo zacznij z nim czat bezpośredni. Bot dołącza, gdy
   zapraszający jest kimś, kogo dopuszcza jego polityka dostępu, a w przeciwnym
   razie odmawia.

**Znieś limit szybkości dla bota.** Odpowiedź to jedna wiadomość edytowana raz na
sekundę, póki spływa, a domyślny limit wiadomości w Synapse dławi to po kilku
sekundach. Bot czeka, gdy homeserver mówi, jak długo, więc nic nie przepada, ale
długa odpowiedź pojawia się wtedy skokami. W Synapse administrator zwalnia bota
z limitu przez
`POST /_synapse/admin/v1/users/@agent:example.org/override_ratelimit` z
`{"messages_per_second": 0, "burst_count": 0}`.

| Gdzie | Kiedy odpowiada |
|---|---|
| Czat bezpośredni (pokój bota i jednej osoby) | Na każdą wiadomość |
| Pokój | Gdy wiadomość wspomina bota. Odpowiedź otwiera wątek na pytaniu, a wątek jest rozmową |
| Wątek, w którym zapytano bota | Na każdą wiadomość w nim |

Wzmianka to bot wskazany w `m.mentions` wiadomości, „pigułka” (pill), która do
niego linkuje, albo wpisany uchwyt: `@` i identyfikator użytkownika, część
lokalna lub nazwa wyświetlana bota, np. `@AgenticOS co potrafisz?`. Niektóre
klienty wysyłają wpisany uchwyt jako zwykły tekst, więc liczy się on także bez
pigułki. Nazwa bez `@`, uchwyt w kodzie i dłuższy uchwyt, jak `@agent-ops`, się
nie liczą.

Na `@room` bot
odpowiada tylko wtedy, gdy jego polityka każe odpowiadać na wzmianki całego
kanału. Jak wszędzie indziej, czat bezpośredni też ma wątki: odpowiedź w wątku
odpowiedzi kontynuuje rozmowę, a nowa wiadomość na dole zaczyna nową.

**Odpowiedź jest pisana w miejscu.** Bot publikuje jedną wiadomość i edytuje ją
przez `m.replace` w miarę, jak odpowiedź spływa. Po 4000 znakach odpowiedź
przechodzi do kolejnych wiadomości w tym samym wątku. Zapisywany jest tylko
tekst, który guardraile już sprawdziły. Nic, co publikuje bot, nie może nikogo
powiadomić: każda wiadomość niesie puste `m.mentions`. Odpowiedzi są wysyłane
jako Markdown wyrenderowany do HTML, a HTML w wyjściu modelu jest escapowany,
nigdy nie jest wysyłany jako znaczniki.

Odpowiedzi i edycje bota korzystają z typu wiadomości Matrix `m.notice`,
dzięki czemu inne boty mogą je ignorować. Obrazy i pliki zachowują standardowy
wygląd w kliencie Matrix. Ich oznaczenie pozwala innym botom AgenticOS pomijać
je w aktywnych wątkach. Powiadomienia i załączniki bota pozostają w historii.

**Zatwierdzenia i pytania są numerowane.** Matrix nie ma przycisków, a ankiet nie
ma w specyfikacji, więc prośba wypisuje swoje opcje jako ponumerowane wiersze w
wątku. Odpowiedź, która jest samym numerem, rozstrzyga ją, tak jak w
[SMS](#sms). Bot reaguje 👀 na pytanie, gdy ono przychodzi, i pokazuje, że pisze,
gdy pracuje.

**Polecenia w Element.** Element traktuje wiadomość zaczynającą się od `/` jako
własne polecenie. `/help` otwiera pomoc Element i nigdy nie trafia do bota.
Każde inne polecenie bota, np. `/new` lub `/link`, otwiera okno *Nieznane
polecenie* w Element, w którym **Wyślij jako wiadomość** je wysyła. Wiadomość
zaczynająca się od `//`, np. `//help`, jest wysyłana od razu.

Przed każdą wiadomością klasyfikowaną jako prywatna bot sprawdza aktualną listę
uczestników. Ciche dołączenie trzeciej osoby nie zachowuje dostępu do prywatnego
kontekstu. Wynik klasyfikacji grupy jest pamiętany tylko w bieżącym batchu `/sync`.
Prywatne odpowiedzi, edycje, pytania i pliki sprawdzają pierwotnego odbiorcę
bezpośrednio przed wysłaniem, także po wznowieniu runu. Dołączenie osoby lub
podmiana odbiorcy blokuje tę prywatną odpowiedź; rozmowa grupowa ma osobny kontekst.

Pobieranie mediów nie podąża za przekierowaniami. Homeserver musi udostępniać
uwierzytelnione media bezpośrednio; przekierowania do CDN są odrzucane.

**Pliki** wrzucane przez ludzi są pobierane przez uwierzytelnione media
homeservera tokenem bota, do limitu wysyłania; pliki i wykresy, które wysyła
agent, są wysyłane tak samo. **Wątek, do którego bota dołączono w trakcie, jest
czytany najpierw**, tak jak na Slacku i Mattermoście. Każda wiadomość jest
czytana w brzmieniu jej ostatniej edycji, a pliki wrzucone przez samego bota są
pomijane. Gdy pozwala na to powiązanie, agent może opisać pokój, wypisać jego
członków i czytać jego historię.

**Publikowanie z rutyny.** Gdy przyznano akcje
[Z dowolnego uruchomienia](#connected-messaging-actions), każde uruchomienie agenta,
także rutyny, może znaleźć pokoje grupowe, do których dołączył bot, czytać je i
w nich publikować. Te akcje wymagają nieszyfrowanego pokoju z co najmniej
trzema uczestnikami, którzy do niego dołączyli, wliczając bota.

**Kto mówi**, określa identyfikator Matrixa (`@ada:example.org`) razem z adresem
klienta skonfigurowanego homeservera. `/link` potwierdza tę parę; inny serwer
wymaga osobnego powiązania, nawet gdy podaje ten sam identyfikator użytkownika.
Adres serwera widać przed potwierdzeniem oraz na liście połączonych kont.
Wielkość liter hosta, domyślne porty i końcowe ukośniki są normalizowane;
różne ścieżki pozostają osobnymi źródłami tożsamości. Zmiana serwera bota nie
pozwala wznowić starej tożsamości ani wysłać starej odpowiedzi przez nowy serwer.
Rozmowę z pokoju widzą w konsoli osoby, które nadal do niego należą.

**Połączone bez `link`, gdy homeserver jest Twoim logowaniem.** Jeśli konta na
homeserverze pochodzą wyłącznie od dostawcy tożsamości, przez którego loguje
się AgenticOS - Matrix Authentication Service z wyłączonymi hasłami i
rejestracją, z localpartem pobieranym z `preferred_username` bez zmian (szablon
`{{ user.preferred_username }}`, bez `| lower`) i przy `action: require` -
przypisz jego nazwie serwera jego
adres URL klienta w
[`MATRIX_OIDC_HOMESERVERS`](configuration.md#single-sign-on-generic-oidc), np.
`{"example.org": "https://matrix.example.org"}`. Nadawca `@ada:example.org`
piszący do bota, którego adres homeservera jest właśnie tym, zostaje wtedy
połączony z członkiem, którego logowanie przez tego dostawcę niosło nazwę
użytkownika `ada`, bez linku i bez wiadomości prywatnej. Botowi wskazującemu
inny homeserver nie wierzy się, kto pisze z `example.org`, cokolwiek ten
homeserver mówi o sobie.

Łączone są tylko konta logujące się przez dostawcę, nigdy konto z hasłem; o tym,
czy członek może używać bota, nadal decyduje jego członkostwo. Nazwy
użytkowników są zapisywane przy logowaniu od chwili włączenia ustawienia, więc
kto nie logował się od tego czasu, zachowuje `link`, dopóki tego nie zrobi.
Dostawca musi wysyłać `preferred_username`, w tokenie ID albo w UserInfo. Nazwa
użytkownika, która w wysłanej postaci nie jest poprawnym localpartem - `Ada`,
` ada` - jest zapisywana jako brak nazwy.

Członkowie z własnym drugim składnikiem nadal używają `link`. Tak samo wszyscy,
gdy każde logowanie wymaga drugiego składnika (polityka MFA wdrożenia albo
`OIDC_REQUIRED_ACR_VALUES`). Logowanie na homeserverze nigdy nie pokazało
AgenticOS tego składnika. Organizacje, które wymagają MFA, również wymagają
ręcznego powiązania konta. Automatyczne powiązanie działa nadal w organizacjach,
które je dopuszczają.

!!! warning "Włączaj tylko tam, gdzie nazwy użytkowników są stałe"

    Nazwa użytkownika należy do pierwszego konta, które ją tu przedstawi, a
    połączenie zakłada, że to osoba, której homeserver dał ten sam localpart. To
    prawda tylko wtedy, gdy dostawca nigdy nie daje nazwy drugiej osobie, nie
    pozwala nikomu zmienić własnej i wysyła do Matrix Authentication Service ten
    sam `preferred_username` co do AgenticOS. Nazwa, którą dostawca zmienił lub
    przydzielił ponownie przed włączeniem ustawienia albo zanim jej pierwszy
    posiadacz znów się tu zaloguje, może połączyć `@ada` z niewłaściwym
    członkiem.

    Gdy nazwę przedstawi drugie konto, nazwa nie łączy już nikogo, a każde
    połączenie, które utworzyła, zostaje cofnięte; osoba stojąca za `@ada` używa
    `link`. Nazwa, której posiadacz przestał używać, nie łączy nikogo nowego i
    zachowuje połączenia, które utworzyła. Administratorzy homeservera mogą
    utworzyć na nim dowolne konto albo zalogować się jako ono, więc mogą działać
    jako każdy członek z zapisaną nazwą użytkownika i bez drugiego składnika, nie
    tylko jako ci, którzy połączyli Matrix.

Odłączenie - `/unlink`, ustawienia konta, odwołanie wszystkiego - jest trwałe:
konto nie zostanie ponownie połączone, dopóki właściciel sam tego nie zrobi.
Odłączenie na przypisanym homeserverze obowiązuje dalej, gdy bot przejdzie na
inny adres. Odłączenie wysłane przez inny homeserver obowiązuje tylko tam, bo
każdy homeserver może podać ten sam identyfikator użytkownika. Potwierdzenie
powiązania na aktualnie przypisanym homeserverze przywraca zgodę także po
kolejnych zmianach adresu. Automatyczne powiązanie według nazwy użytkownika
obejmuje tylko konta obecnie skonfigurowanego wystawcy OIDC.

Każde takie
połączenie jest zapisywane w logu jako `channel_identity_vouched`, a każde
cofnięte jako `channel_identity_vouch_revoked`. Konta na tym serwerze, których
nie utworzył dostawca - bot wydany przez `mas-cli`, użytkownik appservice,
puppety mostka - też są uznawane po localparcie, więc żadna nazwa użytkownika u
dostawcy nie może być taka sama jak jedno z nich.

## WhatsApp { #whatsapp }

Zweryfikowane wiadomości i statusy zamkniętego okna trafiają do trwałych zadań PostgreSQL w transakcji webhooka. Uruchom pule workerów `agent` i `system`. Worker sprawdza, czy bot nadal jest aktywny w tej samej organizacji. Kolejka szereguje paczki klienta i ponawia błędy; przetwarzanie jest co najmniej jednokrotne, bez gwarancji pojedynczego wysłania do zewnętrznej usługi. Ładunek zawiera tekst i metadane nadawcy lokalnie, nigdy w AgenticOS Bridge. Obowiązuje retencja zadań; zapomnienie klienta usuwa zadania, które nie są wykonywane, a trwające mogą się zakończyć.

Wymiana tokena dostępu, klucza aplikacji, identyfikatora numeru telefonu lub
identyfikatora konta WhatsApp Business unieważnia oczekujące wiadomości i statusy
dostarczenia z poprzedniego połączenia. Poproś nadawcę o nową wiadomość po
ponownym połączeniu bota.

Bot WhatsApp to numer firmowy w **WhatsApp Business Cloud API** Mety, a agent
odpowiada **wyłącznie w czatach bezpośrednich** (#2076). Bot czyta **tekst**,
**obrazy**, **dokumenty** i **wiadomości głosowe**, a udostępniona **lokalizacja**
przychodzi jako tekst. Wiadomość głosowa jest transkrybowana kluczem
speech-to-text organizacji, na tych samych zasadach co na innych platformach
([co dzielą wszystkie kanały](#what-every-channel-shares)). **Wideo**, **naklejka**
i **kontakt** są odrzucane z nazwy, więc klient dowiaduje się, czego bot nie czyta.
Każda wiadomość przechodzi te same kontrole dostępu, duplikatów i limitów co każda
inna.

1. W [Meta for Developers](https://developers.facebook.com) utwórz aplikację z
   przypadkiem użycia **WhatsApp** i podłącz ją do konta WhatsApp Business.
2. Wybierz numer i zapisz jego **phone number ID** oraz **WhatsApp Business
   account ID (WABA ID)**. Jeśli korzystasz z numeru testowego Mety, dodaj telefon
   odbiorcy testowego w **API Setup → To**. [Konfiguracja testu w Mecie](https://developers.facebook.com/documentation/business-messaging/whatsapp/get-started)
3. Do stałej obsługi utwórz **System User** w ustawieniach Meta Business. Nadaj
   mu dostęp do aplikacji i konta, a następnie wygeneruj
   [token użytkownika systemowego](https://developers.facebook.com/documentation/business-messaging/whatsapp/access-tokens#system-user-access-tokens)
   z uprawnieniami `whatsapp_business_messaging` i `whatsapp_business_management`.
   Do krótkiego testu wystarczy tymczasowy token z **API Setup**.
4. Skopiuj **app secret** aplikacji (*App settings → Basic*). Wybierz **verify
   token**: dowolny ciąg znany tylko tobie i Mecie.
5. Zarejestruj go: **Channels → Add channel**, platforma `whatsapp`, z tokenem
   dostępu, obydwoma ID, app secretem i verify tokenem. CLI przyjmuje to samo
   (`channel-add-bot --platform whatsapp --whatsapp-phone-number-id ...
   --whatsapp-account-id ... --whatsapp-verify-token ... --webhook-secret <app secret>`;
   zobacz [Polecenia](commands.md)). API nazywa app secret `webhook_secret`.
6. W Mecie, w **WhatsApp → Configuration** (lub **Use cases → Customize →
   Configuration**), wpisz publiczny adres HTTPS webhooka bota
   (`/api/v1/whatsapp/{bot_id}/webhook`) i token weryfikacyjny. Zweryfikuj adres
   i zasubskrybuj pole `messages`. [Konfiguracja webhooka](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint)
7. [Zasubskrybuj zdarzenia konta WABA w aplikacji](https://developers.facebook.com/documentation/business-messaging/whatsapp/reference/whatsapp-business-account/subscribed-apps-api)
   przez `POST /{WABA_ID}/subscribed_apps`. Sprawdź, czy `GET` na tym samym
   adresie pokazuje aplikację. Powtórz dla każdego konta WABA, z którego mają
   przychodzić zdarzenia.
8. Przed uruchomieniem produkcyjnym przełącz aplikację na **Live** i użyj
   zarejestrowanego numeru firmowego.

**Sprawdź dostawę w obu kierunkach.** Wyślij wiadomość z telefonu testowego
do bota i sprawdź, czy AgenticOS ją przetworzył. Potwierdź odpowiedź na telefonie
lub sprawdź w [webhooku statusu](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status), czy
Meta zgłosiła `delivered` albo `read`. Udane żądanie wysyłki oznacza, że Meta
je przyjęła. Przy statusie `failed` sprawdź kod błędu i
[stan](https://developers.facebook.com/documentation/business-messaging/whatsapp/support/health-status) numeru i konta WABA pod kątem ograniczeń konta,
profilu lub płatności.

**Kilka numerów w jednej aplikacji Mety.** Aby współdzielić adres webhooka,
zarejestruj wszystkie jego boty w tej samej organizacji AgenticOS. Wiadomość trafia
do bota dla danego numeru, gdy jego sekret aplikacji potwierdzi podpis dostawy.
Zostaw aktywnego bota, do którego należy wspólny adres. Jeśli zapis klientów
jednego z botów się nie uda, Meta ponowi całą dostawę. Użyj osobnej aplikacji Mety
z własnym sekretem dla każdej organizacji AgenticOS. W obrębie organizacji możesz
ustawić osobny adres webhooka dla numeru w Mecie.

**Każdy POST jest sprawdzany, zanim ktokolwiek go przeczyta.** Meta podpisuje
każde dostarczenie; podpis jest porównywany z app secretem na surowych bajtach,
zanim cokolwiek zostanie sparsowane lub zapisane, a żądanie, które go nie
przejdzie, dostaje 401. Bot bez app secretu odrzuca każdy POST, więc nigdy nie
odpowie na niepodpisane żądanie.

**Kto mówi**, to **business-scoped user ID** nadawcy w WhatsAppie, a nie jego numer
telefonu. AgenticOS zapisuje to ID, nazwę profilu wybraną przez nadawcę oraz, jako
etykietę nadawcy, nazwę użytkownika WhatsApp, jeśli ją ma, a w przeciwnym razie numer
telefonu zamaskowany jako `•••• 1234`; w logach nigdy nie ma ID wiadomości ani
numeru telefonu.

### Powiązanie kodem { #linking-with-a-code }

WhatsApp nie ma sesji przeglądarki, którą można by współdzielić, więc powiązanie
potwierdza się z czatu. Ktoś, kogo bot nie zna, pisze do niego i dostaje link;
otwiera go i potwierdza w przeglądarce, będąc zalogowanym. Strona pokazuje wtedy
**6-cyfrowy kod**, który trzeba **wysłać z tego czatu WhatsApp w ciągu 5 minut**.
Tekst wysłany przed kodem dostaje przypomnienie, co zrobić. Inna 6-cyfrowa
wiadomość anuluje prośbę, więc zgadywanie kosztuje nowe potwierdzenie.

Strona potwierdzenia pokazuje nazwę profilu nadawcy oznaczoną jako **niezweryfikowana** —
wybiera ją sam człowiek, więc niczego nie dowodzi — oraz zamaskowany numer, żeby
członek widział, który czat łączy. Kod dotyczy tylko WhatsAppa; pozostałe
platformy łączą się jak dotąd.

Ponieważ operator nie widzi business-scoped ID nadawcy, polityka dostępu
**`whitelist`** jest tu niepraktyczna. Użyj `jwt_linked` i pozwól ludziom się
powiązać.

### Jak wyglądają odpowiedzi { #how-answers-look }

WhatsApp nie pozwala edytować wiadomości, więc odpowiedź przychodzi jako **jedna
wiadomość**, gdy jest gotowa, a dłuższa niż 4096 znaków jest dzielona na tym
limicie, bez przecinania emoji. Markdown jest zamieniany na własne formatowanie
WhatsAppa: blok kodu zostaje blokiem kodu, tabela staje się blokiem
monospace, a adres URL zostaje nietknięty. Wiadomość, którą wysłałeś, jest
oznaczana jako **przeczytana**, a **wskaźnik pisania** świeci, gdy agent pracuje.

**Wykresy i pliki są wysyłane** jako multimedia WhatsAppa. Krótka odpowiedź, do 1024
znaków, staje się podpisem pierwszego pliku; dłuższa idzie najpierw jako tekst, a
pliki za nią. Obraz większy niż 5 MB i każdy plik, który nie jest obrazem JPEG ani
PNG, idzie jako dokument. Plik `text/*` lub JSON jest wysyłany jako zwykły tekst i
zachowuje swoją nazwę. Gdy Meta odrzuci plik, odpowiedź zawiera krótką notatkę, że
pliku nie udało się wysłać, więc klient nie zostaje w niepewności.

**Zatwierdzenia i pytania to przyciski.** Zatwierdzenie pokazuje **Approve** i
**Reject**. Pytanie z maksymalnie 3 krótkimi odpowiedziami pokazuje przyciski;
dłuższa odpowiedź albo ich więcej zamienia się w listę do 10 wierszy. Tekst dłuższy,
niż mieści wiadomość z przyciskami, idzie najpierw jako zwykłe wiadomości. Kolejne
kroki, które sugeruje agent, przychodzą tak samo, jako przyciski albo lista.

WhatsApp nie pozwala edytować wiadomości, więc dotknięcie przycisku dostaje krótką
odpowiedź, która cytuje pytanie. Pytanie z wielokrotnym wyborem jest pokazywane
ponownie po każdym wyborze. Dotknięcie z innego czatu jest ignorowane, a dotknięcie,
które Meta dostarczy dwa razy, działa raz.

### Odpowiedzi po 24 godzinach { #whatsapp-late-answers }

Meta pozwala firmie wysyłać wiadomości w dowolnej formie tylko w ciągu 24 godzin od
ostatniej wiadomości klienta. Odpowiedź gotowa później, na przykład dlatego, że
zatwierdzenie zapadło następnego dnia, nie może pójść jako zwykły tekst. AgenticOS
zapamiętuje, kiedy każdy klient pisał ostatnio, według czasu z wiadomości od Meta, i
uznaje okno za zamknięte pięć minut wcześniej, żeby powolna wysyłka nie trafiła po
terminie Meta. Do klienta, o którym nie ma zapisu, wysyła jak dotąd, a odmowę Meta z
powodu okna uznaje za rozstrzygającą.

**Wybierz szablon późnej odpowiedzi.** W WhatsApp Manager utwórz szablon kategorii
**utility**, którego treść ma dokładnie jedną zmienną, ze stałym tekstem przed nią i
po niej, na przykład `Oto odpowiedź na Twoją wcześniejszą wiadomość: {{1}} Napisz tu,
jeśli potrzebujesz czegoś jeszcze.` Poczekaj na zatwierdzenie przez Meta, a potem
wybierz go w polu **Szablon późnej odpowiedzi** (Late-answer template), edytując
bota. Konsola pokazuje tylko szablony, które się nadają: zatwierdzone, utility, z
jedną zmienną w treści, bez niczego innego, co się zmienia, i z co najwyżej jednym
przyciskiem szybkiej odpowiedzi. Kliknięcie go po nadejściu odpowiedzi nie jest
traktowane jako nowa wiadomość.

**Co robi późna odpowiedź:**

- Krótka odpowiedź wychodzi od razu w szablonie, w jednym wierszu.
- Dłuższa odpowiedź albo taka, która miała wykres lub plik, wychodzi jako zapowiedź:
  początek odpowiedzi i zaproszenie do odpowiedzi. Pełna odpowiedź dochodzi, gdy
  klient napisze następnym razem, przed odpowiedzią na jego nową wiadomość.
- Kilka późnych odpowiedzi dla jednego klienta czeka razem i wychodzi od
  najstarszej.
- Zatwierdzenie albo pytanie też czeka na klienta. Wraca po odpowiedzi na jego
  następną wiadomość i do tego czasu można o nim zdecydować w konsoli.
- Komunikat, że prośba wygasła, została zatrzymana albo nie mogła być kontynuowana,
  też wychodzi w szablonie. Bez szablonu czeka i wychodzi, gdy klient napisze.

Przed wysłaniem zapowiedzi lub oczekującej odpowiedzi AgenticOS sprawdza,
czy pierwotny nadawca nadal ma dostęp do czatu i czy powiązanie agenta z kanałem
jest aktywne.

**Bez szablonu albo z szablonem odrzuconym przez Meta** nic nie jest wysyłane. Run
nadal czeka na następną wiadomość klienta, strona runa pisze „Not delivered” i
dlaczego, a lista botów ostrzega, że bot nie ma szablonu późnej odpowiedzi.

**Zanim okno się zamknie.** Gdy run klienta nadal czeka na zatwierdzenie 20 godzin
po jego ostatniej wiadomości, bot wysyła mu jedną krótką wiadomość, że odpowiedź
potrwa trochę dłużej, z przyciskiem **Keep me posted**. Kliknięcie albo dowolna
odpowiedź ponownie otwiera okno, więc odpowiedź może przyjść jako zwykła wiadomość.
Na kliknięcie bot odpowiada krótkim podziękowaniem i nie przekazuje go agentowi.
Jedno okno dostaje co najwyżej jedną taką wiadomość.

### Ile to kosztuje { #what-it-costs }

Wiadomości przychodzące są bezpłatne. Meta obejmuje bezpłatnym limitem
**1000 dostarczonych wiadomości serwisowych na numer firmowy miesięcznie**,
a za kolejne pobiera opłatę. Późne odpowiedzi używają szablonów utility, których
koszt zależy od dostarczenia, rynku odbiorcy i dostępnego bezpłatnego okna.
[Cennik Mety](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing)

### Ograniczenia { #limits }

- **Tylko czaty bezpośrednie**; grup nie ma.
- **Szablon późnej odpowiedzi zawiera tylko tekst.** Wykres lub plik czeka,
  aż klient napisze ponownie.
- **Limit wiadomości Mety** jest wspólny dla numerów w portfolio firmowym.
  Nowe portfolio może dotrzeć poza oknem obsługi do 250 różnych odbiorców
  w ruchomym oknie 24 godzin. [Limity wiadomości](https://developers.facebook.com/documentation/business-messaging/whatsapp/messaging-limits)
- **Pliki ogranicza `CHAT_MAX_UPLOAD_SIZE_MB`**, ten sam limit co na innych
  platformach, a **wiadomości głosowe 25 MB**. Plik ponad limit jest odrzucany z
  podaniem powodu.
- **Multimedia pochodzą tylko z `lookaside.fbsbx.com`**, hosta, z którego serwuje je
  Meta. Plik z innego adresu albo za przekierowaniem jest odrzucany, a klient
  dowiaduje się, że nie udało się go pobrać.
- **Długa odpowiedź przychodzi jako kilka wiadomości, które mogą dotrzeć w złej
  kolejności**: Meta nie gwarantuje kolejności wiadomości wysłanych jedna po drugiej.
- **Gdy Meta odrzuca token dostępu** (wygasły lub odwołany), bot jest pokazany
  jako **niedziałający** wraz z tym, co zrobić, a następna wysłana wiadomość to
  czyści. Status wygasa po 15 minutach bez ruchu.

### Linia publiczna { #whatsapp-public-line }

Domyślnie klient, który nie powiązał konta, jest proszony o jego powiązanie.
Numer firmowy obsługujący publiczność nie może o to prosić, więc bot WhatsApp ma
przełącznik **Odpowiadaj osobom bez powiązanego konta** (`answer_unlinked_direct`
w polityce dostępu; z CLI `channel-public-line --bot-id ... --on`). Jest wyłączony,
dopóki ktoś go nie włączy, i dotyczy tylko botów WhatsApp. Nowy bot nie może
wystartować z włączonym przełącznikiem, bo okno dodawania go nie pokazuje: nowy bot
nie ma jeszcze agenta, więc najpierw go powiąż. `mode=group_only` jest odrzucany,
gdy przełącznik jest włączony.

**Ten kompromis jest sednem sprawy.** Przy włączonym przełączniku każdy, kto zna
numer, może napisać do bota, a bot odpowiada tym, do czego sięga specyfikacja
powiązanego agenta: jego instrukcjami, wiedzą, narzędziami i budżetem. Zdecyduj to
przed powiązaniem agenta i powiąż agenta napisanego z myślą o obcych.

- **Run obcego działa jako agent, bez roli członka.** Korzysta tylko z opublikowanych uprawnień i jawnie podpiętych połączeń organizacji. Konta osobiste i platformowy serwer MCP są niedostępne, więc również operacje na tabelach platformy. Publikowanie strony jest odrzucane. Przed otwarciem linii sprawdź włączone capabilities i narzędzia MCP organizacji.
- **Wymagany jest limit wydatków.** Linia potrzebuje miesięcznego budżetu
  powiązanego agenta albo miesięcznego limitu organizacji. Bez niego odrzucane są:
  włączenie przełącznika, powiązanie agenta, zmiana jego środowiska, wznowienie
  wstrzymanego powiązania, ponowna aktywacja bota i usunięcie środowiska, po którym
  powiązanie zostałoby bez limitu. Odrzucana jest też publikacja, wycofanie lub
  promocja, po której powiązanie odpowiadające obcym zostałoby bez limitu.
  Usunięcie limitu organizacji nie jest odrzucane. Zamiast tego bot przestaje
  odpowiadać obcym, dopóki limitu nie ma, a ostrzeżenie przy bocie to pokazuje.
- **Odmowa to dla klienta jedno neutralne zdanie.** Klient, którego wiadomość
  odrzucono albo którego tura się nie powiodła, dostaje jedną zwykłą linijkę, np.
  „Sorry, I could not answer that. Please try again later.”, a nie powód, limit
  ani nazwę czegokolwiek ze skonfigurowanych rzeczy.
- **Akceptacje przychodzą jako zwykły tekst i zapadają w konsoli.** Klient
  dowiaduje się, że prośba czeka, i nie może jej zatwierdzić. Osoby decydujące widzą
  zamaskowany numer albo nazwę użytkownika obok nazwy profilu, oznaczonej jako
  niezweryfikowana.
- **Pytania są odrzucane.** Gdy agent chciałby zadać klientowi pytanie
  strukturalne, pytanie jest odrzucane, a przyciski kolejnych kroków nie są
  oferowane.
- **Powiązanie tylko na prośbę.** Klient nie jest proszony o powiązanie konta.
  Jeśli chce, sam o to prosi i działa zwykły przepływ z [kodem](#linking-with-a-code).
  Odpowiedzi nie mają stopki zużycia ani adresu konsoli.
- **Powiązanie wymaga `channels:manage` albo wniosku.** O powiązaniu agenta z botem
  odpowiadającym obcym, zmianie środowiska powiązania i wznowieniu wstrzymanego
  powiązania decyduje posiadacz `channels:manage`. Kto inny, kto może edytować
  powiązanie, składa wniosek z notatką do 500 znaków. Trasa odpowiada `202`
  z `request_id`, a posiadacze uprawnienia dostają powiadomienie. Zatwierdzenie
  stosuje zmianę jako zatwierdzający. Nowy wniosek tej samej osoby zastępuje jej
  oczekujący, a wniosek zamyka się, gdy linia przestaje odpowiadać obcym albo bota
  przejmuje inny agent. Wstrzymanie i odpięcie nie wymagają wniosku.
- **Pliki od klientów są domyślnie wyłączone.** **Przyjmuj pliki od klientów**
  (`accept_customer_files`) pozwala obcemu wysyłać obrazy i dokumenty, do
  `EMBED_MAX_UPLOAD_SIZE_MB` (domyślnie 5). Pliki należą do członka, który utworzył
  powiązanie. Przy wyłączonym ustawieniu albo powiązaniu bez twórcy plik jest
  odrzucany neutralnym zdaniem.
- **Wiadomości głosowe wymagają limitu organizacji.** Wiadomość głosowa od obcego
  jest sprawdzana przed pobraniem czegokolwiek: linia musi mieć limit, organizacja
  miesięczny limit, który nie może być wyczerpany, a nagranie może mieć najwyżej
  2 MB. Transkrypcja nie wlicza się do własnych wydatków agenta, więc sam budżet
  agenta nie wystarcza. Odrzucone nagranie, także przy wyłączonej transkrypcji, dostaje
  odpowiedź „This line does not accept voice messages.”

#### Widok klientów i zapominanie klienta { #the-customer-view-and-forgetting-a-customer }

**Kanały → bot → Klienci** wymienia osoby, które pisały na linię publiczną.
Posiadacze `channels:manage` widzą pełny numer telefonu i mogą po nim szukać.
Numer jest zapisywany tylko dla nadawcy, którego bot przyjął jako obcego, i znika,
gdy nadawca powiąże konto.

**Zapomnij tego klienta** usuwa jednego klienta we wszystkich botach WhatsApp
organizacji (z CLI `channel-forget-customer --bot-id ... --by bsuid|phone`, które
wypisuje dopasowania i prosi o potwierdzenie). Odmawia, gdy klient powiązał konto.
Anuluje jego zaparkowane runy, zamazuje argumenty, kontekst i notatki jego
akceptacji, usuwa manifesty jego runów i powiadomienia o akceptacjach, usuwa
zadania zwrotne, które nie są uruchomione, i usuwa jego piaskownice. Jeden wpis
audytu zapisuje liczby. To, czego nie obejmuje, opisuje
[Ochrona danych](data-protection.md#whatsapp-customers).

!!! warning "Wyłączenie linii nie wysyła wiadomości o zaparkowanym runie"

    Run obcego, który czeka na decyzję w chwili wyłączenia linii, zostaje
    zaparkowany, a klient nie dostaje o nim żadnej wiadomości. Rozstrzygnij go albo
    anuluj w konsoli.

## Feishu i Lark { #feishu }

Bot Feishu lub Lark to jedna **własna aplikacja** (self-built app) w jednej **wersji**: **Feishu**
(`cn`, `open.feishu.cn`) albo **Lark** (`intl`, `open.larksuite.com`). Obie
działają na tym samym API z różnych hostów i nigdy nie współdzielą aplikacji,
więc wersję wybiera się przy rejestracji bota i nie można jej potem zmienić: bot
dla drugiej wersji to nowy bot. Każde wywołanie trafia na host wersji własnej bota
i nigdy nie jest ponawiane na drugim. Odpowiedzi zawsze wychodzą przez Open API.
Nowe boty domyślnie używają **WebSocket**. Istniejące webhooki nie zmieniają się.

1. W konsoli deweloperskiej swojej wersji ([Feishu](https://open.feishu.cn/app) albo
   [Lark](https://open.larksuite.com/app)) utwórz **własną aplikację** (custom app) i
   włącz jej możliwość **bota**. Skopiuj **App ID** i **App Secret** z *Credentials &
   Basic Info*.
2. W **Channels → Add channel** wybierz `feishu`, wersję i sposób połączenia. Podaj
   App ID, App Secret oraz **klucz dzierżawy** organizacji. Inna aplikacja, wersja lub
   dzierżawa wymaga nowego bota i powiązania. [CLI](commands.md) ukrywa sekrety.
3. **WebSocket:** zapisz bota i zezwól na wychodzące HTTPS i WSS na porcie 443.
   Po nawiązaniu połączenia w *Events & Callbacks* wybierz stałe połączenie osobno
   dla zdarzeń i wywołań zwrotnych. Publiczny adres URL nie jest potrzebny.
   **Webhook:** przed zapisaniem podaj też **Encrypt Key** i **Verification Token**
   z *Encryption Strategy*. Użyj tego samego publicznego adresu HTTPS
   (`/api/v1/feishu/{bot_id}/events`) dla obu subskrypcji.
4. W zdarzeniach zasubskrybuj **Receive message** (`im.message.receive_v1`),
   a w wywołaniach zwrotnych **Card interaction** (`card.action.trigger`).
5. Nadaj poniższe uprawnienia (scopes), a następnie **opublikuj** wersję aplikacji. Zmiana
   zaczyna działać dopiero po publikacji.

| Uprawnienie | Po co |
|---|---|
| `im:message.p2p_msg:readonly` | Odbieranie wiadomości wysłanych do bota na czacie prywatnym |
| `im:message.group_at_msg:readonly` | Odbieranie wiadomości grupowych, które wspominają bota |
| `im:message:send_as_bot` | Wysyłanie wiadomości i odpowiedzi oraz aktualizowanie karty z odpowiedzią |
| `im:message:readonly` | Pobieranie obrazu lub pliku, który ktoś wysłał |
| `im:resource` | Wysyłanie obrazu lub pliku, który wysyła agent |

Dwa ostatnie uprawnienia są opcjonalne dla tekstu. Przejście na WebSocket usuwa
sekrety webhooka. Przy powrocie wprowadź oba ponownie. Zaktualizuj obie subskrypcje
i opublikuj zmiany. Zmiana unieważnia oczekujące zadania i stare przyciski zatwierdzania.
WebSocket uwierzytelnia połączenie oraz sprawdza bota, aplikację i dzierżawę.
Tylko dla webhooków przy sprawdzaniu adresu obu
subskrypcji usługa odszyfrowuje żądanie, sprawdza token i zwraca wyłącznie wyzwanie. Dla
zdarzeń najpierw sprawdza podpis oryginalnych bajtów i pięciominutowe okno czasowe, a po
odszyfrowaniu token, App ID i dzierżawę. Zdarzenia bez szyfrowania lub podpisu nie
uruchamiają zadań.

**Sprawdź połączenie.** Powiąż jednego opublikowanego agenta. `channel-feishu-check
--bot-id UUID` sprawdza tylko konfigurację lokalną, nic nie wysyła i nie potwierdza
połączenia. Sprawdź obie subskrypcje w konsoli programisty. Wyślij prywatnie `/link` i
dokończ łączenie konta. Osobno dla każdej wersji sprawdź prywatną wiadomość,
bezpośrednią wzmiankę w grupie, odpowiedź w tym samym wątku, zatwierdzenie i plik.

Aktywne połączenie WebSocket nie oznacza, że wiadomości docierają. Jeśli ich
nie ma, poszukaj `feishu_socket_event_refused` w logach API. Przy niezgodności
subskrypcji sprawdź wersję, App ID i dzierżawę bota. Przy nieprawidłowych danych
sprawdź format zdarzenia. Konto połączone z inną aplikacją nie liczy się dla tego bota.

**Czyje uprawnienia obowiązują?** Członkowie z połączonym kontem działają we
własnym imieniu. Czat prywatny wymaga połączenia konta. Przy domyślnej polityce
`open` osoba bez połączonego konta może wspomnieć o bocie w grupie. Uruchomienie
korzysta z roli osoby, która powiązała agenta z botem, a konto nadawcy na czacie
jest zapisywane osobno. Aby wymagać połączenia konta również w grupach, włącz
`require_link` lub wybierz `jwt_linked` w polityce dostępu bota.

Bot przyjmuje wiadomości tylko od ludzi. Tożsamość obejmuje organizację, wersję,
aplikację, dzierżawę i `open_id`, nigdy wyświetlaną nazwę. Rozmowy prywatne i wątki
grupowe są oddzielne. Wzmianka o wszystkich nie wystarcza. Odpowiedzi, załączniki i
dalsze wiadomości trafiają do pierwotnego wątku. Jeśli brakuje pierwszej wiadomości lub
dostarczenie się nie uda, nic nie trafia na główny czat.

**Karty i pliki.** Bot czyta tekst zwykły i formatowany, obrazy, pliki, filmy i
wiadomości głosowe. Aktualizuje kartę i kontynuuje długie odpowiedzi w tej samej
rozmowie. Obrazy powyżej 10 MB wysyła jako pliki, a pliki powyżej 30 MB tylko wymienia.
Nie czyta historii, nie wyświetla listy członków i nie dodaje reakcji.

Identyfikator wiadomości zapobiega duplikatom, a identyfikator zdarzenia powtórnym
kliknięciom. Kliknięcie wymaga bieżącego potwierdzenia karty i uprawnień powiązanego
członka. Karta zastąpiona lub bez potwierdzenia nie pozwala na decyzję. Jeśli
dostarczenie jest niepewne, użyj konsoli.

**Rotacja lub zatrzymanie.** Zmień tylko odpowiedni App Secret, Encrypt Key lub
Verification Token i zaktualizuj ustawienie aplikacji. Poprzednie zadania i karty tracą
autoryzację. Poproś o ponowne wysłanie i sprawdź oczekujące zatwierdzenia w konsoli. Aby
zatrzymać bota, wstrzymaj go i usuń obie subskrypcje.

## Bot, który nie może wystartować, zatrzymuje się, zamiast ponawiać { #a-bot-that-cannot-start-stops-rather-than-retrying }

Polling Telegrama, Socket Mode Slacka, strumień eventów Mattermosta, Gateway
Discorda, WebSocket Feishu / Lark i synchronizacja Matrixa chodzą pod jednym supervisorem, który ponownie łączy zerwaną sesję. Brakująca albo odrzucona
wartość konfiguracyjna nie jest zerwaną sesją i supervisor traktuje ją inaczej:
zapisuje bota jako położonego wraz z powodem, loguje raz i zatrzymuje się. Nic,
co by zrobił, nie zmieniłoby tego wiersza — operator musi dodać slackowy token
`xapp-` albo URL serwera Mattermosta, albo podmienić token bota, który Telegram
odrzuca.

Ma to większe znaczenie, niż brzmi. Ponawianie startu, który zawodzi
natychmiast, nigdy się nie zawiesza, więc supervisor kręci się bez oddawania
sterowania, a każde inne zadanie w procesie — żądania, health checki, czatowe
WebSockety — przestaje być planowane. API stoi i na nic nie odpowiada. Oba stany
wyzwalające to zwykłe wiersze, których ktoś jeszcze nie wypełnił, więc ta awaria
była w każdej chwili o jeden restart stąd.

Jeśli bot milczy, poszukaj w logu `not started`, zanim założysz problem sieciowy.

Zerwana sesja to co innego: ta jest ponawiana, z odczekaniem pięciu sekund
podwajanym do minuty, więc serwer położony na godzinę nie jest młócony 720 razy
przez każdego bota na nim. Sesja, która skończyła się czysto, zaczyna drabinę od
nowa. Linia logowana przed każdym czekaniem podaje opóźnienie, które za chwilę
odczeka, a ta sama pętla obsługuje każdą z tych platform, więc polityka nie
może się między nimi rozjechać.

---

## Akceptacje i pytania jako przyciski { #approvals-and-questions-as-buttons }

Run uruchomiony w Slacku, Teams, Telegramie, Mattermoście lub na Discordzie może zatrzymać się dla
człowieka: wywołanie narzędzia z bramką czeka na decyzję albo agent zadaje pytanie
`ask_user`. Czat dostaje wybory tam, gdzie jest — wiadomość na każdą akceptację z
**Approve** i **Reject**, wiadomość na każde pytanie z jego opcjami i **Skip**.
Naciśnięcie decyduje albo odpowiada, run idzie dalej, a jego odpowiedź trafia do
tego samego czatu; naciśnięta wiadomość zachowuje pytanie i pokazuje wybór.

Pytanie, na które można wybrać kilka odpowiedzi, zostaje otwarte: każde
kliknięcie dodaje albo usuwa opcję, czat dostaje to, co wybrano do tej pory, a
**Done** je wysyła. Przebieg idzie dalej, gdy wszystko, na czym się zatrzymał,
jest rozstrzygnięte - każda akceptacja podjęta, każde zadane pytanie z
odpowiedzią, w ilu wiadomościach by nie były - a ostatnia odpowiedź wysyła
wszystkie razem.

Pytanie, na które można odpowiedzieć własnymi słowami — i takie bez żadnych
opcji — mówi to pod sobą: następna wiadomość tej osoby w tym czacie jest
odpowiedzią, a nie nową turą obok przebiegu, który wciąż czeka. Liczy się tylko
wiadomość od osoby, której zadano pytanie, i trafia do najstarszego takiego pytania.

Pytanie można zadać tylko powiązanemu członkowi. Nadawca bez powiązanego konta
działa jako wydawca bindingu, więc pytanie, które agent mu zada, jest odrzucane i
tura idzie dalej bez odpowiedzi, zamiast czekać na przyciski, które mógłby nacisnąć
tylko wydawca.

Akceptacja brzmi jak prośba agenta, jego własnym głosem: co chce zrobić i jeden
argument, który mówi, czego to dotyczy — *I need your approval to **search in
Notion**: “what's new in releases”*. Narzędzie z serwera MCP jest nazwane usługą i
czynnością, a nie identyfikatorem z prefiksem, a pozostałe argumenty zostają w
**Zatwierdzenia** (Approvals) w konsoli, gdzie ta sama prośba zaczyna się od tej jednej linii, a
resztę chowa pod **Szczegóły** (Details).

Naciśnięcie działa jako osoba, która nacisnęła, przez jej powiązane konto:
decyzja wymaga `approvals:decide`, a na pytanie może odpowiedzieć tylko osoba,
której je zadano. Decyzja podjęta gdzie indziej działa jako osoba, która ją podjęła, także gdy jest to administrator aplikacji ([niżej](#decided-outside-the-chat)). Osoba bez powiązanego konta dostaje prośbę o `/link`. Run czeka
na odpowiedź `QUESTION_EXPIRY_HOURS`, a na decyzję `APPROVAL_EXPIRY_HOURS`, jak
wszędzie indziej. Slack podpisuje naciśnięcia; Mattermost nie podpisuje niczego,
więc każdy przycisk niesie podpis tego deploymentu nad swoją wartością, a
naciśnięcie bez niego jest odrzucane.

To, kto nacisnął, też nie jest brane z treści
naciśnięcia: trigger id, który serwer Mattermost podpisuje przy każdym naciśnięciu,
wskazuje osobę i jest sprawdzany kluczem publicznym publikowanym przez serwer, więc
naciśnięcie, którego nie da się udowodnić, też jest odrzucane.

**Przeglądanie, które potrzebuje człowieka.** Agent z
[przeglądarką](reference/capabilities.md#browser-automation) publikuje w swoim kroku
link do podglądu przeglądania na żywo — *Watch or take over* — tak samo w Slacku,
Telegramie i Mattermost. Gdy strona kogoś potrzebuje, logowania albo captchy, krok
zmienia się na *Needs you* i mówi po co, a gdy człowiek trzyma przeglądarkę, podaje,
kto. Link otwiera konsolę, więc przejęcie wymaga konta w konsoli: osoby, w imieniu
której działa run, albo kogoś, kto może edytować agenta.

### Rozstrzygnięte poza czatem { #decided-outside-the-chat }

Prośbę zadaną na czacie można też rozstrzygnąć w **Zatwierdzenia** w konsoli, w czacie
webowym albo przez API HTTP. Gdy osoba to zrobi i rozstrzygnie ostatnią rzecz, na
którą run czekał, serwer kontynuuje run jako ona i wysyła odpowiedź na czat, na
którym padła prośba. Konsola mówi o tym zamiast sama wznawiać run, więc run jest
kontynuowany raz. Pytanie działa tak samo, gdy osoba, której je zadano, odpowie na
nie w konsoli.

Decyzja podjęta kluczem API jest zapisywana i nie kontynuuje runa: run rozpoczęty
przez osobę kontynuuje tylko osoba. Przez API pole `continues_in_chat` mówi
klientowi, w którym jest przypadku (zob. [Uruchamianie agenta](api.md#running-an-agent)).

Trzy zakończenia, które dzieją się poza czatem, wysyłają tam po jednej stałej
wiadomości, żeby nikt nie czekał na przyciski, które już nic nie robią. Otwarte
przyciski czatu są rozliczane w tej samej chwili.

| Zakończenie | Czat dostaje |
|---|---|
| Run wygasa, po `APPROVAL_EXPIRY_HOURS` dla decyzji albo `QUESTION_EXPIRY_HOURS` dla pytania | „This request expired without a decision." |
| Ktoś naciska **Stop** w konsoli | „This run was stopped from the console." |
| Run został rozstrzygnięty i nic go nie kontynuowało przez około godzinę | „A decision was recorded, but the run could not continue." |

Ostatnie to siatka bezpieczeństwa. Milczy w dwóch przypadkach: gdy decyzja jest
starsza niż 7 dni oraz gdy czat usłyszał już, że run nie mógł być kontynuowany.
Czat dostaje najwyżej jedno powiadomienie za każdym razem, gdy run się zaparkuje.

Przycisk naciśnięty po tym, jak prośba została rozstrzygnięta gdzie indziej,
odpowiada „That has already been answered." i niczego nie zmienia.

Kontynuacja może zostać odrzucona, na przykład gdy czat zaczął się od nowa od
czasu pytania, jego polityka dostępu odmawia teraz osobie, która pytała, osoba
rozstrzygająca nie może już rozstrzygać zatwierdzeń, bot został usunięty z agenta
albo agenta nie da się już zbudować. Czat dostaje wtedy raz: „That was decided
outside the chat, but the run could not continue." **Wznów** (Resume) na stronie runa nadal
działa, do około godziny od ostatniej decyzji. Działa jak dawniej, bez sprawdzenia pokoju, i wysyła
odpowiedź tylko na czat, który nadal wpuszcza pytającego. Sprawdzenie członkostwa,
na które platforma nie umie odpowiedzieć, nie zatrzymuje kontynuacji.

Run zaparkowany przed 1.29.0 nie ma zapisanego czatu, więc konsola kontynuuje go
tak jak dawniej. Jeśli nikt go nie wznowi w ciągu około godziny od ostatniej
decyzji, siatka bezpieczeństwa kończy go bez wiadomości.

Worker wysyła wymagane odpowiedzi i powiadomienia o zakończeniu z trwałych zadań
zapisanych w tej samej transakcji co wynik lub zakończenie. Restart lub przejściowa
awaria wysyłki ponawia samą dostawę do trzech razy, bez powtarzania agenta ani
zatwierdzonych narzędzi. Przed wysyłką ponownie sprawdzane są bot, sesja i dostęp
do czatu. Cofnięty dostęp blokuje wysyłkę. Platforma bez idempotentnej wysyłki
może pokazać duplikat, jeśli przyjęła wiadomość, ale zgubiła potwierdzenie.
Wyczerpane próby widać w **Admin → System → Background jobs** (`deliver-channel-handback`).

### Odpowiedzi rutyn w czacie prywatnym { #routine-answers-in-a-private-chat }

Gdy rutyna utworzona w czacie prywatnym na Telegramie, Slacku, Mattermoście, Teams, Google Chat, Discordzie, Matrixie lub Zalo otwiera nowy czat dla każdego uruchomienia (`chat_mode=per_run`), bot publikuje odpowiedź każdego uruchomienia także w czacie, w którym ją utworzono, więc osoba czyta ją tam, gdzie o nią poprosiła. Całe uruchomienie zostaje w osobnym czacie w konsoli.

Wysyłka wyniku rutyny do prywatnego czatu ma jedną trwałą próbę. Gdy worker się zatrzyma lub platforma nie potwierdzi przyjęcia, wynik zostaje oznaczony jako niedostępny zamiast automatycznie wysłany ponownie. Pełna odpowiedź pozostaje w konsoli. Takie zachowanie zapobiega powielaniu wiadomości po niepewnym wyniku wysyłki.

Przed publikacją platforma ponownie sprawdza powiązane konto twórcy, jego członkostwo, przypisanego agenta i rozmowę. Dopóki publikacja czeka, rutyna pokazuje **Wysyłanie ostatniego wyniku do czatu**. Gdy czat przyjmie odpowiedź, status to `delivered`. Gdy czat jej nie przyjmie, rutyna pokazuje **Ostatni wynik niedostępny w czacie**, a jej właściciel dostaje powiadomienie. Odpowiedź zostaje w dzienniku uruchomień.

Rutyna z jedną wspólną historią (`chat_mode=shared`) niczego nie publikuje w czacie. Czaty grupowe, SMS, iMessage i e-mail zostawiają odpowiedź w konsoli. Po `/new` stara rozmowa nie jest już rozmową czatu, więc późniejsze odpowiedzi zostają w konsoli. Nie kieruj dodatkowo powiadomień rutyny do tego samego czatu: odpowiedź przyszłaby dwa razy.

### Następne kroki jako przyciski { #next-steps-as-buttons }

Odpowiedź agenta z [Następnymi krokami](reference/capabilities.md#follow-ups),
która zaproponowała następne kroki, ma pod sobą wiadomość z przyciskami, po
jednym na krok - *Zrób z tego tabelę*, *Rób to w każdy poniedziałek*. Naciśnięcie
to naciskający mówiący ten krok: dostaje odpowiedź jak na swoją następną
wiadomość w tym czacie, z tymi samymi wymogami co wpisana - powiązanie konta,
polityka dostępu bota, limit częstotliwości - a naciśnięta wiadomość pokazuje
potem krok zamiast przycisków.

Każdą wiadomość naciska się raz; może to zrobić
każdy w pokoju, a odpowiedź jest dla niego. Odpowiedź, która zatrzymała się na
zatwierdzeniu albo pytaniu, oferuje zamiast tego je. Karty ustawień, które agent
może zaproponować, są rysowane tylko w konsoli.

## Powitanie nowego członka { #a-welcome-for-a-new-member }

Gdy ktoś dołącza do organizacji - przez zaproszenie, dołączenie do domyślnej
organizacji albo synchronizację katalogu - każdy aktywny bot organizacji w
Slacku, Mattermost i Teams szuka go po adresie e-mail i, jeśli znajdzie, wysyła
jedną wiadomość prywatną w języku jego konsoli: kim jest, że można go pytać od
razu tam, i adres konsoli. To zadanie w tle próbowane raz; bot, który go nie
znajdzie, albo platforma, która odmówi, nie kosztują nic więcej. Slack potrzebuje
do wyszukania scope'u `users:read.email`; Teams znajduje go w spisie tenanta.

## Reakcje i oceny { #reactions-and-ratings }

Nowe boty potwierdzają pytania reakcją 👀 (`eyes`) w Slacku, Telegramie i Mattermost lub natywnym tapbackiem `emphasize` w iMessage. Oceny odpowiedzi są początkowo wyłączone. Oba ustawienia można zmienić; istniejące boty zachowują zapisane wybory. Karty akceptacji i pytań w Mattermost zachowują prośbę i pokazują decyzję po usunięciu przycisków. Ponowne kliknięcia rozstrzygniętej prośby są potwierdzane bez publicznej wiadomości. Wzmianka dodana przez edycję może uruchomić turę tylko dla wiadomości zaobserwowanej i pominiętej w ostatnich 15 minutach; edycje obsłużonych lub starszych postów nie uruchamiają nowej tury, a brak współdzielonych potwierdzeń wyłącza przyjmowanie edycji.


Dwa elementy wspólne dla każdej platformy czatu tutaj, oba przełączane w
ustawieniach bota:

- **Reakcja na pytanie.** Bot reaguje w chwili, gdy przychodzi pytanie, na które
  odpowie, emoji wskazanym w ustawieniach - na przykład `eyes` - żeby pytający
  widział, że został usłyszany. Slack i Mattermost przyjmują nazwę dowolnego emoji;
  Telegram pozwala na stały zestaw, a nazwy, które przyjmuje, to `eyes`, `+1`,
  `ok_hand`, `fire`, `thinking_face`, `writing_hand`, `zap` i `hourglass`.
- **Kciuki pod odpowiedzią.** Gotowa odpowiedź ma kciuk w górę i w dół.
  Naciśnięcie to ocena odpowiedzi tego runu przez naciskającego, ta sama, którą
  zapisuje konsola, a ponowne naciśnięcie ją zmienia. Kciuk w dół pyta potem **co
  było nie tak?** w modalu Slacka albo dialogu Mattermost; odpowiedź zostaje jako
  komentarz do oceny. W Teams karta oceny pojawia się po odpowiedzi i jej
  załącznikach. W czacie prywatnym kciuk w dół otwiera formularz komentarza.
  We wspólnej rozmowie karta pozostaje dostępna dla wszystkich uczestników.
  Telegram przyjmuje kciuki bez pytania.

**Ocena w Mattermost nie wymaga konta AgenticOS.** Głos należy do uczestnika,
którego tożsamość potwierdził podpisem serwer Mattermost. Każdy może zmienić swój
głos; przyciski pozostają dla pozostałych osób, a potwierdzenie jest prywatne.
Komentarz do negatywnej oceny należy do tego samego uczestnika. Ocena w Slacku,
Telegramie i Teams wymaga powiązanego konta członka. Akceptacja narzędzia nadal
wymaga członkostwa.
Oceny kanałowe zwracają w API `user_id: null`, zamiast przypisywać głos
właścicielowi bota. Przed uruchomieniem tej wersji zaktualizuj bazę. Cofnięcie
migracji usuwa oceny kanałowe i zachowuje oceny kont aplikacji.

Karta *Answer quality* uwzględnia te głosy i rozdziela je według powierzchni,
więc różnica między konsolą a Mattermost pozostaje widoczna.

**Własne słowa bota są w języku osoby, która pisze.** Agent odpowiada w języku
pytania. To, co bot dodaje wokół odpowiedzi - karta oceny i jej formularz
komentarza, `/help` i pozostałe polecenia, zaproszenie do połączenia konta,
komunikat przy pustej odpowiedzi oraz to, co wiadomość mówi, gdy agent pracuje
("Searching the web…", "Preparing the answer…", "is thinking…" Slacka, "On it."
Discorda) - jest w języku, który połączony członek wybrał
dla konsoli. Francuski, bułgarski, włoski i rumuński są przetłumaczone; zdanie jeszcze nieprzetłumaczone
zostaje po angielsku. Osoba bez połączonego konta dostaje angielski, z wyjątkiem
Discorda, gdzie formularz oceny jest w języku jej klienta Discorda. Menu poleceń
Telegrama i pakiet aplikacji Teams ustawia się raz na bota i zostają po
angielsku.

## Co jest wspólne dla każdego kanału { #what-every-channel-shares }

- **Automatycznie ładowany jest tylko bieżący wątek.** Nowy wątek zaczyna się bez wcześniejszej dyskusji. Gdy agent dołącza do istniejącego wątku, importuje ograniczoną stronę API dostawcy, do 100 postów, zgodnie z polityką dostępu bota. Każda kolejna wzmianka uzupełnia dyskusję od poprzedniej tury, także wiadomości ludzi między wzmiankami. Inne rozmowy w kanale wymagają `read_channel_history` i uprawnienia do historii kanału w powiązaniu.

    Importowane posty zachowują autora i oryginalny czas jako dane referencyjne, nigdy jako odpowiedzi agenta lub nowe polecenia. Identyfikatory postów zapobiegają ponownemu importowi, również po compaction. Niepełna strona pozostawia trwałą informację o brakującym kontekście i możliwości doczytania historii toolem. Błąd odświeżania również informuje agenta o możliwej luce.

    Historia rozmowy korzysta z tego samego mechanizmu co web chat i compaction: okna 200 zapisanych wiadomości oraz zachowanego podsumowania. Kanał nie dokleja ponownie oryginalnego wątku po jego podsumowaniu. `/new` tworzy nową rozmowę bez ponownego ładowania wcześniejszej dyskusji. Jeśli platforma to obsługuje, maksymalnie cztery wcześniejsze pliki wątku są pobierane raz, z normalnymi limitami załączników i wymaganiem powiązanego użytkownika.

- **Zwykłe wiadomości przychodzące są trwałe.** Wiadomości Slacka, Mattermosta, Telegrama, Teams, Google Chat i Discorda trafiają do kolejki Postgresa przed odpowiedzią webhooka lub zakończeniem przyjęcia ze strumienia. Worker wykonuje je kolejno dla bota i wątku. Po rozpoczęciu wykonania utrata workera nie powoduje automatycznego powtórzenia płatnego runa ani skutków narzędzi. Operator może sprawdzić nieudane zadanie; nowe polecenie powinno uwzględnić już wykonane działania.

    Końcowa odpowiedź jest zapisywana w transakcji kończącej run. Niewysłaną odpowiedź można dostarczyć z zapisu bez kolejnego wywołania modelu. Przed kontaktem z dostawcą zajmowana jest próba wysyłki: niejednoznaczny wynik transportu pozostaje niepotwierdzony i nie jest ponawiany w ciemno. Placeholdery streamingu i opcjonalne interakcje UI pozostają best-effort. Polecenia `/agent` i skróty wiadomości Slacka korzystają z trwałego przyjęcia zarówno przez HTTP, jak i Socket Mode; potwierdzenie następuje po zatwierdzeniu zadania w bazie. Polling Telegrama zapisuje partię wiadomości, zanim SDK przesunie offset. Discord odczytuje metadane wiadomości poza pętlą odbioru Gateway, aby nie blokować kolejnych interakcji. Decyzje dotyczące promptów i inne natywne interakcje UI zachowują dotychczasową obsługę.

    Przed zapisem zadania sprawdzane są polityka dostępu bota i osobny limit nadawcy zgodny ze skonfigurowanym RPM. Transakcje serializują limity aktywnych zadań: 100 wiadomości / 2 MiB na bota i 1000 / 16 MiB na organizację; polecenia sterujące mają osobne limity 8 / 32 KiB oraz 64 / 256 KiB. Nadmiarowe i zbyt duże wiadomości są potwierdzane i odrzucane bez zapisywania zadania. Wejście mieści do 64 KiB tekstu, dziesięciu plików i 128 KiB znormalizowanego payloadu. Uchwyty załączników są szyfrowane vaultem dla organizacji i obsługiwane przez `vault-rotate`.

    Do czasu cleanupu liczą się też zachowane zadania, w tym zakończone sukcesem, błędem lub anulowaniem. Retencja wiadomości jest ograniczona do 10 000 zadań / 32 MiB na bota i 100 000 / 256 MiB na organizację; poleceń sterujących do 1000 / 2 MiB oraz 10 000 / 16 MiB. Zakończenie zadania zwalnia miejsce w aktywnej kolejce, lecz nie limit zapisanych danych. Zwykły cleanup po 14 dniach zwalnia zachowane liczniki i bajty.

    Limity retencji wiadomości obejmują oczekujące odpowiedzi i kompaktowe potwierdzenia zakończenia. Zakończone zadania odpowiedzi usuwają kopię treści, argumentów i wyników narzędzi oraz listy wygenerowanych plików; zapis wykonania pozostaje w uruchomieniu i transkrypcji. Edycja Mattermosta musi kwalifikować się, gdy istnieje jeszcze potwierdzenie zignorowania oryginału, a zapisane przyjęcie pozostaje ważne po dłuższym oczekiwaniu w kolejce. Różne edycje tego samego posta mają jeden trwały klucz idempotencji.

    Wymagane powiązanie konta jest sprawdzane przed zapisaniem adresowanej wiadomości. Adresowanie Telegrama jest rozstrzygane przed wyborem kolejki sterowania. Odmowy polityki dostępu i limitu częstotliwości nadal odpowiadają adresowanemu nadawcy. Jeden nadawca może zachować na bota najwyżej 1000 wiadomości / 4 MiB i 100 poleceń sterujących / 256 KiB, pozostawiając miejsce innym.

    Polecenia slash i polecenia kontekstowe Discorda również korzystają z trwałej kolejki. Dane odroczonej odpowiedzi są szyfrowane sejfem organizacji, rotowane razem z uchwytami załączników i odtwarzane tylko na czas routingu. Zamówione pliki odpowiedzi są zapisywane z limitem i retencją plików generowanych organizacji przed zatwierdzeniem końcowej migawki, więc odzyskanie nie powtarza narzędzi. Pusta odpowiedź końcowa używa komunikatu statusu zamiast wewnętrznego błędu. Żądanie zatrzymania jest zatwierdzane przed potwierdzeniem i wybiera trwające zadanie główne nadawcy przed nowszym zakończonym pytaniem pobocznym. Import wątku pomija pytania `/btw`.

- **Nadawca może dopisać kontekst podczas pracy.** Przed następnym wywołaniem modelu worker pobiera do ośmiu oczekujących dopisków tekstowych tej samej osoby w tym samym wątku. Ponownie sprawdza dostęp i guardrails wejścia. Czat i run w sekcji **Aktywność** pokazują dopisek tam, gdzie agent go przeczytał, z nazwą członka organizacji albo konta w komunikatorze, z którego przyszedł. Wiadomość innej osoby, plik, inne polecenie lub spóźniony dopisek pozostają w kolejce na własną turę. Pobierane są tylko wiadomości skierowane do bota. Działa to także między workerami. `/status` i `/stop` (także samo `status` i `stop`) dotyczą wyłącznie ostatniego głównego runa nadawcy w tym wątku. Stop działa przed kolejnym wywołaniem modelu; rozpoczęta akcja może się zakończyć. `/btw` korzysta z niezależnego zadania i zawsze działa bez narzędzi, także gdy główny run wykonuje inny worker.

- **Przycisk, który wznawia run, czeka na swoją kolej.** Naciśnięcie Approve, Reject lub odpowiedzi jest potwierdzane od razu, a run wznawia się w tej samej kolejce co wiadomości wątku: po turze, która już tam trwa, i przed wiadomościami wysłanymi w trakcie wznowienia, które czekają, zamiast dostać odmowę z powodu zajętego obszaru roboczego rozmowy. Zaznaczenie opcji w pytaniu wielokrotnego wyboru niczego nie wznawia i jest przyjmowane natychmiast. Run odrzucony w trakcie przygotowania jest od razu zapisywany jako nieudany, więc nie blokuje następnej tury wątku.

- **Brak osobistej usługi zwraca konkretne wymagania.** Jeśli agent potrzebuje niedostępnej osobistej usługi MCP, `check_service_access` zwraca powód, brakujące kroki i odpowiedni link do ustawień. Powiązanie tożsamości kanału i połączenie usługi to osobne kroki. Żadna operacja zewnętrzna nie rusza, a konto publikującego lub organizacji nie zastępuje osobistego konta nadawcy. Odpowiedź oparta na osobistym źródle nadal widzą uczestnicy bieżącego wątku.

- **Diagnostyka odróżnia konfigurację od potwierdzonego dostępu.** Akcja sprawdzania w tabeli kanałów ocenia bota, transport, powiązanie, opublikowanego agenta oraz tożsamość i osobiste połączenia zalogowanej osoby. Nie wywołuje modelu ani nie sprawdza autoryzacji u dostawcy. Webhook i brak heartbeat pozostają niepotwierdzone. Dashboard odróżnia rozłączenie, stan nieznany i wstrzymanie bota.

Diagnostyka usług osobistych obejmuje powiązania MCP oraz natywne produkty, takie jak Gmail i Outlook. Sprawdza wyłącznie konta zalogowanej osoby dostępne w tej organizacji, ich zapisany stan autoryzacji, ważność i zakresy odczytu. Nie odświeża danych uwierzytelniających ani nie potwierdza, że dostawca przyjmie żądanie.

- **Jeden bot odpowiada jako jeden agent.** Użytkownik-bot to pojedyncza
  tożsamość w czacie: ten sam awatar, ta sama nazwa, niezależnie od tego, który
  agent wyprodukował odpowiedź. Więc bot obsługuje dokładnie jednego agenta,
  a podpięcie drugiego jest odrzucane — w wybieraku Buildera, który nie oferuje
  bota, na którym siedzi już cudzy agent, i w bazie danych, co czyni to prawdą.

    Agent idzie w drugą stronę swobodnie: jeden agent może odpowiadać na bocie
    Slacka, bocie Telegrama i dwóch serwerach Mattermosta naraz, a każde z tych
    powiązań niesie własne instrukcje, własne odpytania o kanał i własny zakres
    workspace'u.

    Powiąż lub odłącz agenta na jego zakładce **Dostępność** albo w wierszu
    bota w **Kanały**. Channels oferuje tylko agentów, których możesz
    opublikować (`agents:publish` na tym agencie), i wiąże w domyślnym środowisku
    agenta; środowisko, wstrzymanie, odpytania i instrukcje zostają na zakładce
    Availability. Wiersz pokazuje agenta, którego nie możesz opublikować, bez
    akcji odłączenia, a wstrzymane powiązanie wypisuje jako wstrzymane.

    Zastąpiło to routowanie kilku agentów za jednym botem przez `@slug`.
    Działało i źle się czytało: ktoś na kanale musiał wpisać uchwyt, żeby wybrać
    spośród agentów, których nie widział, a wiadomość, która nie wołała żadnego,
    dostawała w odpowiedzi listę uchwytów zamiast odpowiedzi. Drugi bot kosztuje
    operatora dwie minuty i sprawia, że czat mówi, z którym agentem rozmawia,
    czego żadna ilość routowania nie potrafi. `@slug` nadal się parsuje — jako
    alias agenta stojącego za tym botem, odrzucany, gdy woła jakiegokolwiek
    innego.
- **Wiadomość głosowa jest transkrybowana, chyba że bot ma to wyłączone.** To
  jedyny załącznik, którego agentowi nie da się wręczyć jako pliku: czyta PDF
  i patrzy na zrzut ekranu, a blob `audio/ogg` to dla niego liczba bajtów.

    Nagranie jest pobierane, transkrybowane i **wplatane w tę samą turę** jako
    oznaczony cytat — `[Voice message, transcribed]` — a nie wysyłane jako druga
    wiadomość. Oznaczone celowo: rozpoznawanie mowy przesłyszy się przy nazwiskach,
    liczbach i wszystkim, co powiedziano w hałasie ulicy, więc agent, któremu
    podano źródło, może asekurować liczbę, którą usłyszał połowicznie, i dopytać,
    podczas gdy ten, któremu nie powiedziano nic, podaje ją jako fakt. To także
    trzyma nagranie w roli cytatu, a nie instrukcji, którą ktoś wpisał. Notatka
    głosowa z podpisem zostaje jedną wiadomością, bo tym właśnie ktoś ją wysłał.

    Formularz każdego bota pod **Kanały** daje trzy odpowiedzi. **Dziedzicz** (Inherit),
    domyślna, bierze providera i model agenta, którego bot obsługuje, potem
    organizacji, oraz język agenta, potem organizacji
    ([kolejność](ml-services.md#which-engine-a-recording-reaches)). **Wybierz** (Choose)
    wskazuje własną parę bota — providera i jeden z jego modeli,
    z `app/core/catalog/speech_to_text_models.json` — oraz klucz z vaultu,
    z którym jest wysyłana. **Wyłączona** (Off) nigdy nie transkrybuje, cokolwiek mówią
    agent czy organizacja. Obok wyboru Inherit pokazuje, do czego się
    rozwiązuje, które z tych dwojga je wybrało i czy ten poziom nadal
    potrzebuje klucza.

    **Własna para bota potrzebuje własnego klucza**: klucza API, którego
    przeznaczeniem jest provider, **widocznego dla całej organizacji**, bo za
    notatki głosowe bota płaci się w imieniu każdego, kto do niego pisze.
    Prywatny klucz członka jest odrzucany przy zapisie bota, a klucz, który
    później stał się prywatny, przestaje być używany. Wybór pokazuje tylko
    pasujące klucze, mówi, gdy provider nie ma żadnego, i linkuje do vaultu, by
    go dodać. Bot dziedziczący bierze klucz dziedziczonego poziomu razem z jego
    parą, nigdy własny. Usunięcie klucza zostawia parę, która prosi o nowy, a
    bot nie transkrybuje niczego, dopóki ktoś go nie wybierze.

    Dziedziczenie nic nie kosztuje, dopóki ktoś nie skonfiguruje providera: gdy
    nie ma go ani na agencie, ani w organizacji, nic nie jest transkrybowane, więc
    wydawanie kredytu providera organizacji pozostaje decyzją organizacji. Bot
    zarejestrowany z CLI albo przez klienta, który nie wysyła przełącznika,
    dziedziczy.

    **Notatka głosowa podlega najdłuższemu dyktowaniu organizacji**, zanim
    jakikolwiek provider dostanie zapłatę: jej długość jest odczytywana z pliku,
    gdy pozwala na to kontener (Ogg, WebM, MP4, WAV, MP3), a w przeciwnym razie
    tak, jak podała ją platforma. Dłuższa notatka jest odrzucana z linią, która
    to mówi, podobnie jak taka, której długości nie podaje ani plik, ani
    platforma - na przykład MP3 z Mattermosta z czymś więcej niż tagiem po
    ostatniej ramce. Same bajty jej nie ograniczają - 25 MB dźwięku o niskiej
    przepływności to godziny - a limit nadawcy liczy wiadomości, nie minuty.
    Zużycie zapisuje długość podaną przez providera, a bez niej tę zmierzoną tutaj.

    Bot, który nie może słuchać, mówi to zamiast porzucać nagranie, bo notatka
    głosowa, która nie wywołuje żadnej reakcji, jest nie do odróżnienia od
    zepsutego bota — i mówi, z jakiego powodu, bo naprawiają to różne osoby: bot
    jest wyłączony albo nikt nie skonfigurował providera. Bot bez powiązanego
    agenta albo z agentem zarchiwizowanym lub bez wersji do uruchomienia nie
    transkrybuje niczego, bo wiadomość i tak zostaje odrzucona.

    Każde nagranie wysłane do providera zostawia
    [zapis zużycia](ml-services.md#what-is-recorded) wskazujący bota, jego agenta
    i osobę, z którą powiązane jest konto nadawcy — dopóki jest ona członkiem
    organizacji — z długością nagrania tam, gdzie podaje ją Telegram, Slack albo
    provider.

    !!! note "Aktualizacja: bot, który nie transkrybował, nadal nie transkrybuje"

        Zanim pojawił się ten przełącznik, bot bez pary był botem, który nie
        transkrybował, a API czyściło parę, żeby wyłączyć transkrypcję. Migracja
        `0151_bot_transcription_switch.py` przełącza każdego takiego bota na
        **off**, więc żaden z nich nie zaczyna po aktualizacji wysyłać audio do
        providera; bot z parą ją zachowuje. Od tej pory klient, który czyści parę,
        dostaje **inherit**, a **off** to `transcribe_voice_notes: false`, co
        również czyści parę. Język organizacji albo agenta dociera teraz także do
        bota z własną parą.

        Bot z parą transkrybował dotąd na pierwszym według etykiety profilu
        modelu z kluczem dla swojego providera. Ta sama migracja zapisuje ten
        klucz jako własny klucz bota, o ile jest widocznym dla organizacji
        kluczem API dla providera, a profil nie ma własnego `base_url`. Bot bez
        takiego profilu zachowuje parę bez klucza: jego formularz mówi „wybierz
        klucz” i bot nie transkrybuje niczego, dopóki ktoś tego nie zrobi.

    To, co liczy się jako wiadomość głosowa, jest odczytywane z typu pliku,
    a każda platforma typuje pliki po swojemu. Notatka głosowa albo plik audio
    z Telegrama liczy się zawsze. Na Slacku liczy się klip audio nagrany w polu
    wiadomości, niezależnie od typu, jaki nada mu Slack — klip z aplikacji na
    telefon potrafi przyjść jako `video/mp4` — i tak samo każdy przesłany plik
    audio. Plik, któremu platforma nie nadała typu, liczy się, gdy jego
    rozszerzenie wskazuje audio: `.m4a`, `.mp3`, `.ogg`, `.oga`, `.opus`, `.webm`
    albo `.wav`. Plik `.mp4` bez typu, którego Slack nie oznaczył jako klipu,
    zostaje zwykłym plikiem: znacznie częściej jest to wideo, a jego transkrypcja
    oznaczałaby płacenie za ścieżkę dźwiękową.

    Na Mattermoście liczy się każdy przesłany plik audio, po typie albo po
    rozszerzeniu. Webhook wychodzący wysyła tylko identyfikator każdego pliku,
    więc dla bota w trybie webhooka router najpierw sprawdza plik przez
    `GET /api/v4/files/{id}/info`; jeśli to się nie uda, plik zostaje zwykłym
    załącznikiem. Klip ze Slacka, który przychodzi, zanim Slack skończy go
    przetwarzać, nie ma jeszcze adresu pobierania i zostaje pominięty, bo bot nie
    subskrybuje następującego potem zdarzenia `file_shared`. Backend loguje oba
    przypadki, a także każde nagranie skierowane do transkrypcji, z jego typem
    i nazwą pliku — to linia, którą trzeba przeczytać, gdy któreś nie zostało
    usłyszane.

    Provider dostaje nagranie jako `voice.<ext>`, nazwane od typu, a nie od tego,
    jak ktoś nazwał plik: OpenAI i Groq wybierają dekoder po nazwie i odrzucają
    `.opus` albo nazwę bez rozszerzenia dla audio, które potrafią odczytać.
    Notatka głosowa z Telegrama to Ogg/Opus, a klip nagrany w aplikacji
    desktopowej Slacka to WebM; Mistral nie wymienia żadnego z nich wśród
    akceptowanych formatów, więc bot Telegrama albo Slacka trafiający do
    Mistrala — wybranego albo odziedziczonego — może nie zdołać transkrybować;
    formularz to mówi.

    Wiadomości głosowe wysłane w wątku, zanim bot do niego dołączył, nie są
    transkrybowane. Pierwsza wzmianka odczytuje wcześniejsze pliki wątku,
    a transkrypcja każdego nagrania wśród nich obciążyłaby rachunek audio całego
    wątku z powodu jednego pytania. Każde z nich jest za to wymienione
    w odpowiedzi: „Voice messages sent before I joined this thread are not
    transcribed - send it again here.”

    Dostępni są trzej providerzy: OpenAI, Groq i Mistral, wszyscy obsługujący
    `POST /audio/transcriptions` od OpenAI. Dodanie modelu to wpis w tym pliku.
    Każda porażka — brak poświadczenia, nagranie ponad limit endpointu, odmowa,
    timeout — jest raportowana w odpowiedzi, a tura toczy się dalej bez niej.

- **Polityka dostępu per bot** — open, whitelist, group-only albo `jwt_linked`:
  „musi być powiązany z członkiem", na kanale tak samo jak w wiadomości
  bezpośredniej, bez drugiego ustawienia do przestawienia.
- **Poświadczenie można dodać albo podmienić po rejestracji.** Ołówek w wierszu
  bota to otwiera: zmień nazwę, wklej zrotowany token albo dostarcz
  poświadczenie, którego nie było pod ręką przy rejestracji — co jest przypadkiem
  zwyczajnym w Slacku, gdzie token `xapp-` generuje się na innym ekranie kilka
  minut później.

    Każde poświadczenie jest tutaj zapieczętowane w spoczynku i **nigdy nie
    odczytywane z powrotem**, więc każde pole zaczyna puste, a puste pole znaczy
    *zostaw to, co jest zapisane*, a nie *wyczyść to*. Wysyłane jest tylko to, co
    ktoś wpisał. Czego okno nie oferuje, to platformy, bo to ona decyduje, jakie
    poświadczenia niesie wiersz i jak docierają do niego wiadomości, oraz
    transportu, bo przełączenie na tryb webhooka to tylko połowa ruchu — webhook
    trzeba jeszcze zarejestrować na platformie, a bot, który raportuje `webhook`
    bez niej, nie odpowiada na nic. `channel-webhook-register` robi obie połowy.
- **Powiązanie i to, gdzie jest wymagane** — każdy run należy do kogoś: budżet,
  który wydaje, to, co może czytać, i wpis audytowy, który pisze, są przypisane.
  Skąd bierze się ten *ktoś*, zależy od tego, czy do bota mówi się prywatnie, czy
  stoi on w pokoju.

    **Wiadomość bezpośrednia prosi o konto.** To rozmowa z jedną osobą, więc
    niepowiązane konto czatowe jest odrzucane, dopóki konta nie wskaże.

    Wyjątkiem jest bot WhatsApp z włączoną [linią publiczną](#whatsapp-public-line):
    tam niepowiązany nadawca dostaje odpowiedź od samego agenta, z samymi
    uprawnieniami jego opublikowanej specyfikacji.

    **Kanał odpowiada każdemu, kto na nim jest.** Kto mógł zaprosić bota, ten
    wybrał publiczność, więc nadawca bez powiązanego konta nie jest odrzucany:
    tura wykonuje się pod *powiązaniem*, które ją wpuściło — z rolą tego, kto
    podpiął agenta do tego bota, spadającą do `viewer`, jeśli ta osoba od tamtej
    pory opuściła organizację — a konto czatowe, które ją napisało, jest
    zapisywane na runie. To, co się przez to poszerza, jest realne i warte
    powiedzenia: każdy, kto może mówić na kanale, może wydawać budżet organizacji
    i sięgnąć tam, gdzie sięga twórca powiązania, a jest to ten sam kompromis,
    który zawiera publiczny widget. Sufitami są rate limit na konto czatowe,
    polityka dostępu i miesięczny limit organizacji. Rate limit
    (`rate_limit_rpm` w polityce dostępu bota, domyślnie dziesięć na minutę) jest
    liczony we wspólnym Redisie deploymentu, więc obowiązuje we wszystkich
    workerach API, a nie raz na workera.

    Ustaw **`require_link`** w polityce dostępu bota, żeby odrzucać także na
    kanałach, co jest starym zachowaniem. Tryb **`jwt_linked`** odrzuca sam
    z siebie: tryb nazwany od powiązanego konta prosi o nie, a kiedyś nie
    decydował o niczym, dopóki nie ustawiono też `require_link`.

    Powiązanie nadal ma znaczenie na kanale i warto je zrobić: powiązany nadawca
    wykonuje się jako *on sam*, a nie pod powiązaniem, a powiązanie założone
    później sprawia, że jego wcześniejsze tury z kanału dają się jemu przypisać —
    run wskazuje konto czatowe, a konto czatowe zyskuje osobę. Tylko dopóki ta
    osoba jest członkiem, który może się zalogować: powiązany nadawca, który
    odszedł albo którego konto zdezaktywowano, jest wpuszczany tak jak obcy — pod
    powiązaniem na kanale, odrzucany w wiadomości bezpośredniej.

    To także ono pozwala agentowi sięgnąć do *ich* narzędzi. Powiązanie
    z [własnym kontem każdej osoby](mcp.md#whose-account-a-binding-speaks-through)
    rozmawia z Notion albo Jirą jako ten, kto napisał wiadomość, na kanale tak
    samo jak w wiadomości bezpośredniej — a nadawca bez powiązania nie ma konta,
    przez które mógłby mówić, więc agent każe mu najpierw zrobić `/link`.

    **Wątek kanałowy to jedna rozmowa z kilkoma osobami w środku** i pojawia się
    na liście rozmów każdego, czyje powiązane konto czatowe w nim pisało — nie
    tylko tego, kto odezwał się pierwszy, i nie nikogo, do czego docierał kiedyś
    wątek bez powiązanego mówcy. Każda tura zapisuje konto, które ją napisało,
    więc pokój czyta się jak pokój, a nie jak jedna osoba mówiąca do siebie. To
    powiązanie założone potem stawia wcześniejszy wątek komuś przed oczami, bez
    uzupełniania wstecz: tura wskazuje konto czatowe, a konto zyskuje osobę.

    **Czat podpisuje każdą wiadomość jej autorem.** Członka nazywa tam, gdzie
    zapisał go run, a przy wpisie, na który nie odpowiedział żaden run, gdy konto
    jest powiązane z aktywnym członkiem organizacji. Każde inne konto zachowuje
    nazwę wpisaną przez jego właściciela, z dopiskiem **Niezweryfikowany**. „Ty”
    stoi tylko nad twoimi własnymi wiadomościami.

    **Lista `/chat` domyślnie pomija wątki z kanałów.** `GET /conversations` przyjmuje `hide_channels`, domyślnie prawdę, więc pasek boczny nie zapełnia się wątkami, w których odpowiada bot; nadal otwierają się z linku, a `hide_channels=false` znów je wylistuje.

    **Odezwanie się to roszczenie; platforma decyduje, czy nadal się trzyma.**
    Zapis tury mówi, kto się *odezwał*, i przed [#641][641] było to całe
    sprawdzenie — ktoś usunięty z kanału dalej czytał wątek, łącznie ze
    wszystkim, co powiedziano po jego odejściu. Teraz każde roszczenie o udział
    jest potwierdzane względem bieżącego członkostwa na platformie
    (`getChatMember` w Telegramie, `conversations.members` w Slacku, odpytanie
    o pojedynczego członka w Mattermoście), zanim listing pokaże wątek i zanim
    wątek się otworzy, za wspólnym cache'em w Redisie na mniej więcej minutę.
    Sprawdzenie **zawodzi domyślnie na „nie"**: platforma, która nie potrafi
    odpowiedzieć, bot, którego już nie ma, i wątek, którego kanału nic już nie
    nazywa — `/new` przestawia sesję na świeżą rozmowę — wszystkie odmawiają
    udziału, zamiast zaufać roszczeniu. Właściciel wątku i każdy, komu wątek
    jawnie udostępniono, zachowują dostęp niezależnie od tego; sprawdzenie
    członkostwa bramkuje udział i nic poza tym.

    **I otwiera wątek, a nie czyni cię jego właścicielem.** Odezwanie się
    w pokoju wpuszcza cię do jego czytania; zmiana nazwy, zarchiwizowanie,
    usunięcie albo dopisanie do niego tury zostaje przy właścicielu wątku i przy
    każdym, komu jawnie go udostępniono. Inaczej jedna osoba, która napisała na
    kanale „dzięki", mogłaby usunąć cały zapis rozmowy tego pokoju albo napisać
    turę jako agent, którą wszyscy przeczytają, a model dostanie z powrotem jako
    własne słowa w następnej turze.

    Wątek, którego pierwszy mówca nigdy nie powiązał konta, nie ma właściciela
    i tam to uczestnicy *są* tymi, którzy mogą go zmieniać — ten sam zbiór, który
    może go otworzyć. Nie ma nikogo, komu zapis byłby odbierany, a alternatywą
    była cała organizacja: dowolny członek mógł usunąć zapis rozmowy, którego
    wpisu na liście nigdy nie widział ([#701][701]). Zapis opiera się na tym
    samym potwierdzonym udziale co odczyt: roszczenie, za którym platforma już
    nie stoi, nie niesie żadnego z nich ([#641][641]).

[701]: https://github.com/vstorm-co/agenticos/issues/701

[641]: https://github.com/vstorm-co/agenticos/issues/641

    Odmowa niesie ze sobą wyjście. Napisz do bota, a odpowie URL-em; otwórz go,
    a dashboard — gdzie już jesteś zalogowany — nazwie konto czatowe i poprosi
    o potwierdzenie. Nic się nie wpisuje i nie kopiuje się żadnego kodu. Poproś
    ponownie w dowolnej chwili, wysyłając botowi `link` (albo `/link` tam, gdzie
    platforma dostarcza ukośnik; Mattermost nie dostarcza).

    Co jest podłączone i jak to odłączyć, znajdziesz pod **Settings → Profile →
    Chat accounts**. Odłączenie czyści właściciela i zachowuje wiersz, więc
    rozmowy wiszące przy nim przeżywają — ta osoba i tak pisze potem do bota
    z tego samego konta.

    **Tylko w wiadomości bezpośredniej.** Ten URL to poświadczenie na okaziciela:
    kto go otworzy, ten przejmuje to konto czatowe. Na kanale bot mówi, żeby
    napisać do niego bezpośrednio, i niczego nie wybija. Link żyje piętnaście
    minut, działa raz, a ponowna prośba wycofuje poprzedni.
- **Odpowiedź, którą możesz oglądać w trakcie pisania.** Bot wrzuca wiadomość
  w chwili, gdy przychodzi twoje pytanie, i przepisuje ją, w miarę jak pojawia
  się odpowiedź — łącznie z tym, co robi w międzyczasie („Searching the web…",
  „Drawing a chart…"), czyli wtedy, gdy cisza bywała najdłuższa, bo wywołanie
  narzędzia nie produkuje tekstu, kiedy trwa. Edytowana mniej więcej raz na
  sekundę: po tokenie byłyby to setki zapisów na sekundę do serwera, który często
  jest czyjś własny. Platforma, która nie potrafi edytować wysłanej wiadomości,
  po prostu dostaje gotową odpowiedź, jak wcześniej. Odpowiedź agenta z
  [guardrailem na wyjściu](reference/capabilities.md#guardrails) jest za to
  przepisywana krok po kroku, a każdy krok trafia na kanał dopiero po
  sprawdzeniu.
- **Każde powiązanie niesie własne dodatkowe instrukcje**, dopisywane do
  instrukcji agenta tylko na tej powierzchni. Aktualne domyślne formatowanie
  pochodzi z wdrożenia: Slack zapisuje linki jako `<url|text>`, Mattermost
  renderuje nagłówki i tabele, a Telegram odrzuca niedomknięte formatowanie.
  Nowe powiązanie nie zapisuje kopii tych zasad. Własne instrukcje można dodać,
  edytować lub wyczyścić bez zatrzymywania domyślnych zasad na wersji z dnia
  instalacji. Kształtują sposób dostarczenia odpowiedzi; przeznaczenie agenta
  należy do jego opublikowanej wersji.
- **Bot odpowiada, gdy tylko zostanie zarejestrowany.** Bot pollujący — Telegram
  na long-pollingu, Socket Mode Slacka, strumień eventów Mattermosta — jest
  osiągalny przez połączenie, które trzyma proces API, a to połączenie jest
  otwierane w momencie zapisania wiersza, a nie przy następnym restarcie.
  Zapauzowanie, usunięcie, zmiana tokena albo adresu serwera i przełączenie
  między pollingiem a webhookami — wszystko to działa natychmiast, z tego samego
  powodu: strumień jest otwierany ponownie, żeby pasował do tego, co wiersz teraz
  mówi. Jest otwierany *po* zatwierdzeniu transakcji, więc nieudana rejestracja
  nie zostawia za sobą żadnego połączenia.
- **Jedno połączenie na bota, niezależnie od liczby workerów API.** Telegram
  pozwala na jedno `getUpdates` na bota, a dwa sockety Mattermost dostawałyby
  każde zdarzenie, więc worker, który trzyma połączenie bota, trzyma też na nie
  dzierżawę we wspólnym Redis i odnawia ją co 10 sekund. Pozostałe workery tego
  bota nie ruszają. Worker, który się zamyka, oddaje swoje boty innemu w ciągu
  około 10 sekund, a taki, który padł, w ciągu około 40. Edycja obsłużona przez
  inny worker od razu otwiera nowe połączenie, a stare zamyka się przy
  najbliższym odnowieniu u jego właściciela. Gdy Redis jest nieosiągalny, łączy
  się każdy worker, jak wcześniej.
- **Drugi poller Telegrama zostaje zauważony, a nie zwalczany.** Gdy Telegram
  kończy poll bota, bo inny proces odpytuje ten sam token, worker, który nie
  trzyma lease'a tego bota, od razu zamyka swoją kopię. Właściciel odpytuje dalej
  i oznacza bota na stronie kanałów jako niedziałającego: „inny proces odpytuje
  token tego bota”. Ten proces jest poza wdrożeniem, zwykle to drugie wdrożenie
  albo skrypt z tym samym tokenem, i zatrzymać go może tylko jego właściciel.
- **Kontekst kanału jest dodawany automatycznie przy każdym runie.** Runy z Mattermosta, Slacka, Teams i Telegrama otrzymują nazwę, cel, temat, widoczność, zgłaszaną liczbę członków i ograniczoną listę widocznych osób, także dla istniejących lub wyczyszczonych promptów powiązania. `{channel_members}` to czytelna nazwa listy; `{member_list}` pozostaje aliasem. Pozostałe zmienne to `{channel_name}`, `{channel_purpose}`, `{channel_topic}`, `{channel_visibility}` i `{member_count}`.

    Każde źródło jest odpytywane raz na run, bez cache między turami: do 50 widocznych osób i 2000 znaków na wartość. Telegram zwraca administratorów, a nie wszystkich członków. Każde źródło ma limit pięciu sekund; niedostępne wartości pozostają nieznane. Wartości są spłaszczane i przekazywane jako informacja bez żadnych uprawnień, poza instrukcjami systemowymi; placeholder w tekście powiązania zostaje bez zmian i odnosi się do tej wartości ([uprawnienia instrukcji](security.md#instruction-authority)). Slack zwraca identyfikatory członków bez pobierania profilu każdej osoby. Edytowalny tekst powiązania dodaje wskazówki obok tego kontekstu.

- **Wybierz, czy wzmianki grupowe uruchamiają run.** W tworzeniu i edycji bota przełącznik *Reaguj na wzmianki grupowe* jest domyślnie wyłączony. Bezpośrednie wywołania nadal działają. Po włączeniu reaguje też na `@all`, `@here` i `@channel` w Mattermoście, natywne wzmianki grupowe Slacka oraz strukturalne wzmianki o kanale lub zespole Teams. Nadal obowiązują tożsamość nadawcy, reguły dostępu i limity. Wzmianki w kodzie i o innych osobach nie wystarczają.

    Teams wymaga instalacji lub aktualizacji nowego pakietu aplikacji w danym zespole albo czacie i zgody właściciela na `ChannelMessage.Read.Group` oraz `ChatMessage.Read.Chat`. Pakiet prosi o nie tylko po włączeniu przełącznika. Telegram używa tekstowych aliasów `@all`, `@here`, `@channel` i `@everyone`; nie powiadamiają one grupy. Bot musi otrzymywać wiadomości grupy, więc sprawdź tryb prywatności w BotFather. Wzmianki, komendy i odpowiedzi są porównywane z rzeczywistą tożsamością bota Telegrama. Discord liczy `@everyone` i `@here` tylko wtedy, gdy nadawca ma prawo ich użyć, czyli gdy Discord rzeczywiście powiadamia kanał.

- **Wysyłka pliku z workspace na żądanie również wymaga zatwierdzenia.** Nadanie `send_channel_file` udostępnia narzędzie; przesłanie bajtów do rozmowy nadal czeka na wyraźne potwierdzenie.
- **Uruchomienia w kanałach stosują te same ustawienia akceptacji MCP i Mirage co chat internetowy.** Obowiązuje polityka powiązania i ustawienie każdego narzędzia, także Run freely bez deklaracji tylko do odczytu. Wymagane akceptacje nadal pytają. Połączenia platformy zachowują minimalną politykę platformową. Dotyczy to połączeń osobistych i organizacyjnych, delegatów i wznowień. Połączenia osobiste wymagają powiązanej tożsamości bieżącego nadawcy i jego autoryzowanego połączenia; powiązanie konta nie przyznaje dodatkowych uprawnień. Niepowiązani uczestnicy używają firmowych narzędzi MCP zgodnie z tą samą skonfigurowaną polityką akceptacji. Metadane kanału są wysyłane po wynikach narzędzi, także przy kolejnych wznowieniach po akceptacji.

Pełna historia pokoju pozostaje dostępna, także wiadomości innych uczestników. Run freely pozwala więc również na wywołania narzędzi pod wpływem tego kontekstu; wybieraj je dla zaufanych narzędzi i pokoi, a Ask first, gdy każdy zapis wymaga potwierdzenia.

Wiadomości kanałowe zapisują wyłącznie tekst nadawcy. Etykiety autora są odczytywane z tożsamości kanałowych tuż przed wysłaniem zapytania do modelu, poza instrukcjami systemowymi. Konsola oraz kopiowanie, przypinanie i skróty otrzymują samą treść. Zapisana historia i wstrzymane runy przechowują niejawne odwołania do tożsamości, a manifesty pomijają dopisane części kontekstu kanałowego. Usunięcie konta usuwa jego tożsamości, więc kolejne zapytania nie odczytają etykiet tej osoby; treść wspólnych wiadomości zostaje.

Konsola i kanały komunikacji korzystają z tej samej historii rozmów. We współdzielonej historii każda odpowiedź agenta zachowuje nazwy i statusy wywołanych narzędzi w kolejności. Argumenty i wyniki mogą zależeć od uprawnień pierwotnego nadawcy. Gdy kolejna odpowiedź wymaga tych danych, agent może je odczytać ponownie z uprawnieniami osoby pytającej.

Edytowalne nazwy kanałów, tematy, opisy i etykiety autora przechodzą skonfigurowane kontrole wejścia przed dotarciem do modelu. Wartości po redakcji zastępują oryginały; zablokowane wartości kontekstu są ukrywane, a dozwolone pytanie może być wykonane. Stała składnia metryki, identyfikatory platformy i typ rozmowy nie są sprawdzane jako treść pytania.

Dane autora są przekazywane oddzielnie od bieżącej wiadomości, więc input guardrails sprawdzają właściwe pytanie.

Zarówno jawne wywołania `@slug`, jak i odpowiedzi domyślne dostają zapisaną historię rozmowy wraz z początkowym kontekstem wątku kanału.

Opublikowaną aplikację można zmienić z innej rozmowy bez pierwotnego sandboxa. `read_artifact` odzyskuje zapisane źródło, a `publish_artifact` z tą samą nazwą oraz poprawkami lub nową treścią aktualizuje aplikację. Link i historia wersji pozostają wspólne. Dostęp do odczytu nie nadaje prawa edycji; dotychczasowe kontrole uprawnień nadal obowiązują.

- **Agent wie, gdzie odpowiada i czyje konto jest dostępne.** Wskazówki runtime podają komunikator i konsolę wdrożenia, wyjaśniają zarządzany workspace oraz odróżniają organizacyjne połączenia MCP od usług osobistych. Te ostatnie wymagają zarówno powiązanej tożsamości nadawcy, jak i jego autoryzowanego połączenia z usługą. Łączenie zaczyna się od samego `link` w wiadomości prywatnej; prywatny URL połączenia nie trafia na kanał. Agent relacjonuje rzeczywiste wyniki narzędzi i wskazuje jeden konkretny następny krok, jeśli brakuje autoryzacji lub możliwości.
- **Ponownie dostarczona wiadomość dostaje odpowiedź raz.** Każda platforma
  dostarcza co najmniej raz: route'y webhooków odpowiadają 200 przed jakąkolwiek
  pracą, żeby wolny handler nigdy nie wyzwolił ponowienia, ale 200 zgubione po
  drodze — połknięte przez proxy, restart poda — nigdy nie zostało odebrane,
  a ponowne dostarczenie, które po tym następuje, to poprawne, podpisane,
  zupełnie nowe żądanie niosące tę samą wiadomość. Pierwsze dostarczenie
  rezerwuje wiadomość w Redisie (jedno atomowe `SET NX`, kluczowane tym, jak
  platforma nazywa tę wiadomość, wewnątrz jej czatu) w punkcie, przez który
  przechodzi każda ścieżka przychodząca — tak samo trzy route'y webhooków, jak
  i trzy strumienie pollujące — więc ponowienie jest kwitowane i porzucane,
  niezależnie od tego, który worker API je odbierze. Rezerwacja żyje piętnaście
  minut, co przeżywa okno ponowień każdej platformy.

    Rezerwacja jest brana przy odbiorze, więc run, którego proces nie zdołał
    dokończyć, ją oddaje: ponowne dostarczenie po anulowanym runie albo po takim,
    który porzucił restartujący się pod, dostaje odpowiedź, zamiast zostać
    wziętym za duplikat. Ma to największe znaczenie dla strumieni pollujących,
    które ponownie czytają wiadomość, na której proces umarł. Błąd, który router
    złapie sam, to co innego: przeprasza wtedy nadawcę raz i zatrzymuje
    rezerwację, więc ponowne dostarczenie z platformy nie wykonuje jeszcze raz
    porażki, która i tak by się powtórzyła.

    Gwarancja degraduje się na otwarcie, nigdy na zamknięcie. Wiadomość, która
    przychodzi bez platformowego id wiadomości, oraz Redis, do którego nie da się
    sięgnąć, są jedno i drugie przetwarzane, a nie odrzucane — zdublowana
    odpowiedź to rzadsza i tańsza porażka niż porzucone pytanie — i każde z nich
    zapisuje ostrzeżenie mówiące, że dla tego dostarczenia gwarancja była
    wyłączona. Nic nie jest odrzucane na podstawie samego nagłówka ponowień
    platformy: slackowe `x-slack-retry-num` mówi, że ponowne dostarczenie ma
    miejsce, a nie że pierwsza próba zaszła dość daleko, by cokolwiek zrobić,
    a `reason=http_error` znaczy, że wprost nie zaszła. Nagłówek trafia do logu;
    decyduje rezerwacja.
- **Rate limity** na czat, na bocie — to, kto może do niego mówić i jak często,
  należy do operatora, w odróżnieniu od wszystkiego powyżej, które należy do
  autora agenta.
- **Wykresy renderują się jako obrazy** tam, gdzie platforma je obsługuje,
  i cofają się do tabeli tekstowej tam, gdzie nie.
- **Ile kosztowała tura**, powiedziane albo tylko zapisane — zobacz niżej.
- **Pliki, w obie strony** — zobacz niżej.
- **Kto dzieli workspace, per powierzchnia.** Spec agenta ustawia wartość
  domyślną; każde powiązanie może ją nadpisać, bo czat webowy i kanał na Slacku
  to nie to samo pytanie o współdzielenie.

### Co zapisuje każda powierzchnia { #what-each-surface-records }

Każda powierzchnia dociera do tego samego runnera, więc każdy run dostaje swój
wiersz — swój koszt, swój status, swoje tokeny i budżet wyegzekwowany względem
niego. Dostaje też swój **zapis rozmowy**: pytanie, odpowiedź i każde wywołanie
narzędzia wraz z argumentami, z jakimi zostało zrobione, i tym, co wróciło. Ma to
znaczenie, bo szczegóły runa są czytane właśnie z tych wierszy — czego nic nie
zapisało, tego żadna strona nie pokaże.

Dla wszystkiego poza czatem webowym zapis rozmowy pisze runner, a nie
powierzchnia. Kiedyś było to zadaniem powierzchni i cztery z nich tego nie
robiły: widget, wzmianka, API i każdy wznowiony run nie zapisywały zupełnie nic,
więc organizacja dostawała rachunek za odpowiedź bez wiersza mówiącego, o co
zapytano. Rzecz, o której musi pamiętać każda powierzchnia, to rzecz, o której
następna powierzchnia nie pamięta.

Czat webowy nadal pisze swój własny, bo ma eventy do dołączenia i socket, na
którym odpowiada — i pisze przy obu zakończeniach. **Tura, która się nie kończy,
jest zapisywana do miejsca, do którego doszła**, z tego samego tekstu, który
strumieniem poszedł do klienta, więc to, co jest zapisane, jest tym, co jej
czytelnik faktycznie zobaczył.

| Powierzchnia | Co dociera do `messages` i `tool_calls` |
|---|---|
| Czat webowy, run zakończony | Wszystko — prompt, rozumowanie, argumenty i wyniki narzędzi, model i wersja oraz kolejność, w jakiej to wszystko się działo |
| Czat webowy, run przerwany | To samo, do miejsca, do którego doszedł. Run, który zawiódł, dobił do swojego budżetu, został zatrzymany albo stracił socket, zachowuje słowa już wysłane strumieniem, przypisane do wersji, która je wyprodukowała, bez wymyślonej dla niego liczby kosztu — księgowość mieszka w wierszu runa |
| Domyślny agent bota kanałowego | Wszystko poza rozumowaniem, które odsłania tylko run strumieniowany |
| `@mention` na kanale | To samo, z uchwytem usuniętym z zapisanego promptu |
| Osadzony widget | To samo. Odwiedzający jest anonimowy; run i tury należą do właściciela widgetu |
| HTTP API | To samo, gdy wywołanie niesie `conversation_id`. Nic bez niego — nie ma wątku, w który dałoby się wpisać turę, a wiersz runa i tak jest zapisem tego, że się to zdarzyło |
| A2A | To samo. Każde zadanie trafia do rozmowy: nowej albo tej, którą wskazuje jego `contextId` |
| Run wznowiony po zatwierdzeniu | Jego kontynuację — odpowiedź i wywołania, które wykonał, a wywołania także wtedy, gdy odpowiedzi nie ma, co ma kontynuacja parkująca ponownie na drugim bramkowanym wywołaniu. Żadnej tury użytkownika: podejmuje pracę przy wywołaniu, na którym stanął, a wymyślenie pytania włożyłoby komuś słowa w usta |

**Zapisywane jest to, co napisał człowiek, a nie prompt złożony wokół tego.**

Każda powierzchnia buduje przed pokazaniem modelowi coś większego:
`AttachmentRouter` dokleja briefing o każdym pliku, a osadzony widget dopisuje
z przodu notatkę o umiejscowieniu od operatora.

Zapisywanie tego wstawiało własny briefing platformy do zapisu rozmowy jako czyjeś
słowa. Plik wrzucony w Mattermoście czytało się z powrotem jako `co tu widzisz`,
a po nim `--- Attached file: … (/uploads/…, 43 KB, image)`, a otwierająca tura
każdej rozmowy w widgecie czytała się jak odwiedzający recytujący stronę, na
której był.

**Sam plik jest wierszem przy tej turze**, i to właśnie dashboard renderuje jako
kartę — tak samo jak upload zrobiony tam.

Jedna rzecz celowo nie jest zapisywana: **notatki o dostarczeniu** przy
odpowiedzi na kanale — *ten plik był za duży, żeby go wysłać* — zostają poza
zapisem rozmowy, bo dotyczą tego, czego odpowiedź nie mogła unieść, a nie tego,
co agent powiedział.

### Jak wygląda tura w czacie webowym { #what-a-turn-looks-like-in-web-chat }

**Praca jest narracją, a nie stertą kart.** Każde wywołanie narzędzia to jedna
linijka — *Wrote test1.md*, *Searched for TODO in app.py*, *Ran pytest -q*,
*Linear · Create issue* — napisana w czasie, w którym jest prawdziwa:
teraźniejszym, gdy wywołanie trwa, przeszłym, gdy już się wykonało. Linijka
nazywa *przedmiot*, a nie funkcję, bo `write_file` to nie jest to, co ktokolwiek
chce czytać. Każda linijka otwiera się w to, co wywołanie faktycznie
wyprodukowało, a surowe argumenty i wyjście zostają jedno kliknięcie dalej, dla
kogoś, kto to debuguje.

Kolejne następujące po sobie wywołania wiszą na jednej szynie i **widoczny
zostaje tylko ostatni wiersz**. Wcześniejsze zwijają się w „4 earlier steps", co
mówi, że praca się wydarzyła, nie spychając odpowiedzi poza ekran.

Trzy rodzaje ciągów nigdy nie są zwijane: taki, który trzyma porażkę, taki, który
trzyma wywołanie zaparkowane do zatwierdzenia, i taki, który trzyma krok, którego
wynik *jest* odpowiedzią — co dziś znaczy wykres.

Pierwsze dwa to ta linijka w turze, która o coś prosi. Trzeci jest tu dlatego, że
tura, która narysowała trzy wykresy, dwa z nich zwijała, a trzy wykresy to trzy
odpowiedzi, a nie jedna z dwoma przypisami.

Które narzędzia liczą się jako ten rodzaj, mówi `opensOnSight`
w `lib/tool-catalog.ts`, ten sam wiersz, który krok czyta, decydując, czy się
otworzyć, więc szyna i krok nie mogą się nie zgadzać. Nic nie oznacza kroku,
który po prostu zadziałał, więc oznaczenie znaczy to, co mówi.

Gdy tura już odpowiedziała, **praca nad odpowiedzią zwija się w jedną linijkę**,
a myślenie, wywołania i krótka narracja między nimi są za nią, jedno kliknięcie
dalej. Linijka mówi, co praca po sobie zostawiła: *Published Bill splitter in 35s ·
4 steps* dla aplikacji, *Wrote notes.md* dla pliku, *Made an image* dla obrazu.
Praca, która nic nie zostawiła, mówi, ile trwała: *Worked for 12s · 3 steps*.
Długość to długość runu, od jego startu do końca, więc obejmuje też czekanie na
zgodę.

Dopóki tura pracuje, w tym samym miejscu jest jedna żywa linijka: krok, który
właśnie trwa, opisany zwykłymi słowami, na przykład *Reading notes.md*, z
przesuwającym się światłem i sekundami obok. Zmienia się przy każdym kroku,
zamiast rosnąć w listę.

To, czego nigdy się nie zwija, zostaje na stronie: trzy rodzaje przebiegów opisane wyżej, pytanie
zadane przez agenta, to, co osoba dopisała w trakcie, i fragment na tyle długi,
że jest osobną odpowiedzią.

**To, co otwiera się samo, idzie za tym, na co ktoś patrzy, poza sytuacją, gdy to
wynik jest sednem.**

Wywołanie, które kończy się, gdy tura jeszcze płynie strumieniem, otwiera się na
miejscu — kod, który się wykonał, albo plik, który został zapisany, jest
odpowiedzią, a nie przypisem do niej.

*Ponownie otwarta* rozmowa pokazuje jedną linijkę na każde przeszłe wywołanie
i trzyma otwarte dokładnie jedno: ostatnie wywołanie najnowszej tury, która
**użyła narzędzia**, czyli wynik, po który czytelnik wrócił.

Najnowsza *tura* to zła kotwica i tak właśnie napisano to za pierwszym razem:
agent, który zapisuje plik, a potem prozą o nim odpowiada, kończy zapis rozmowy
tekstem, a plik, który przed chwilą zapisał, był zwijany. Otwieranie przy
montowaniu każdego zakończonego wywołania zamieniało ponownie otwarty czat
w ścianę; nieotwieranie żadnego ukrywało to, o co proszono.

Wykres jest wyjątkiem po obu stronach. Otwiera się, gdziekolwiek siedzi
i jakkolwiek tura jest czytana, bo obraz, którego nikt nie widzi, nie jest
odpowiedzią.

### Ta sama tura, oglądana na żywo i otwarta ponownie { #the-same-turn-watched-and-reopened }

**Tura to jedna wiadomość, a jej kolejność jest zapisywana, a nie zgadywana.**
Obie połowy tego zdania były kiedyś nieprawdą i razem czyniły z zapisu na żywo
i z zapisu po przeładowaniu dwa różne dokumenty.

Tura wielokrokowa robi jedno żądanie do modelu na rundę narzędzi, a klient
otwierał kiedyś przy każdym z nich wiadomość — więc tura, która narysowała trzy
wykresy, przychodziła jako cztery dymki, każdy z własnym awatarem. Jedna tura to
jeden wiersz w `messages`, więc tylko jeden z tych dymków dawał się w ogóle
dopasować do tego, co zapisano; reszta trzymała tymczasowe id, nie niosła kosztu
ani oceny i znikała po przeładowaniu.

A wiersz mówił, co tura zawierała, nie mówiąc kiedy. `content`, `thinking`
i `tool_calls` to trzy kubełki, więc klient musiał rekonstruować kolejność,
a jedyna, jaką potrafił zrekonstruować, to rozumowanie, potem każde narzędzie,
potem odpowiedź. Tura, która wprowadziła wykresy, narysowała je, a potem je
podsumowała, ma dwa bloki tekstu i jedną kolumnę, w którą można je włożyć:
wprowadzenie było gubione przy zapisie, a podsumowanie pojawiało się ponownie nad
pracą, którą opisywało.

Więc `messages.parts` trzyma sekwencję taką, jaka poszła strumieniem —
`{"type": "text"|"thinking", "text": …}` i `{"type": "tool", "tool_call_id": …}`,
po kolei — a obie powierzchnie renderują tę samą tablicę, zamiast zgadzać się
przez przypadek. Argumenty i wynik narzędzia zostają w `tool_calls`; oś czasu
nazywa wywołanie, zamiast je kopiować.

Jest null w turze złożonej z jednej części, gdzie nie ma sekwencji do zachowania,
i w każdej turze asystenta zapisanej, zanim to istniało. Te wiersze nadal da się
czytać — tekst jest w kolumnach, w których zawsze był — ale ich kolejność nigdy
nie została zapisana i nie da się jej odzyskać, więc klient, który znajdzie null,
cofa się do rekonstruowania kolejności. To cofnięcie jest zgadywaniem i trzymane
jest wyłącznie dla nich.

**Zapis kończy się w pliku, a nie w zdaniu o nim.** `write_file` odpowiada „Wrote
1 lines to /workspace/test1.md"; to, co pokazuje zapis rozmowy, to karta nazywająca
plik, z *Open* — tą samą przeglądarką, której używa ekran Workspaces — i
*Download*. Ścieżka jest rozwiązywana względem własnego listingu rozmowy, a nie
brana na wiarę z argumentów, bo narzędzie wywołane z `test1.md` raportuje
`/workspace/test1.md`, a workspace może trzymać jedno albo drugie; bez
dopasowania karta jest rysowana bez kontrolek, które by zawiodły.

**Wywołanie MCP jest nazywane po swoim serwerze.** Nic w wywołaniu narzędzia nie
zapisuje, skąd ono przyszło — jedynym śladem jest prefiks, który backend nakłada
na narzędzia połączenia, czyli nazwa tego połączenia — więc frontend dopasowuje
ten prefiks do serwerów, które wywołujący widzi, i pokazuje przy kroku własne
logo serwera. Brak trafienia czyta się jako uczłowieczoną nazwę narzędzia, czyli
tak, jak czytało się wcześniej.

**Delegacja to panel, a nie pauza.**

Kiedy agent przekazuje pracę
[delegatowi albo specjaliście](concepts.md#delegate-vs-inline-specialist), ta
delegacja jest całą rozmową drugiego agenta dziejącą się wewnątrz jednej tury
pierwszego. Zostawiona sama sobie jest wywołaniem narzędzia o nazwie `task`,
które milknie na trzydzieści sekund.

Więc płynie strumieniem do własnego panelu: który specjalista pracuje, jego tekst
i jego rozumowanie w miarę powstawania, jego *własne* wywołania narzędzi — które
mogą sięgnąć do kolekcji, jakiej rodzic nawet nie widzi — a przy zamknięciu jego
status, jego tokeny i jego udział w koszcie tury.

Każda ramka niesie id zadania delegacji i jej głębokość. Rozejście na trzy to
trzy panele, a przeplatanie trzech specjalistów w jeden akapit jest gorsze niż
nieprzesyłanie strumieniem w ogóle. Ramka otwierająca niesie też id zadania
delegacji, *wewnątrz* której powstała, więc specjalista, który deleguje dalej,
zagnieżdża się pod właściwym panelem, a nie pod tym, który zaczął się ostatnio.

Tekst dziecka **nigdy** nie jest wtapiany w odpowiedź rodzica. Wkładałoby to
rodzicowi w usta słowa, których jego własny model nigdy nie wygenerował, a rozmowa
jest z nimi utrwalana.

**Zatwierdzone wywołanie nie jest końcem tury, a reszta tury też jest rysowana.**

Zatwierdzenie kontynuuje run po HTTP, więc nic z tej kontynuacji nie przychodzi na
socket tej rozmowy. Jej kroki wracają we własnej odpowiedzi wznowienia i są
dopisywane jako jeszcze jedna tura asystenta: wywołania, które wykonał, a potem
to, co powiedział.

Bez nich druga połowa tury była niewidoczna, a run, który zaparkował dwa razy, był
najgorszą wersją tego — zatwierdzasz polecenie, patrzysz, jak nic się nie dzieje,
i zostajesz poproszony o zatwierdzenie drugiego polecenia bez żadnego kroku na
ekranie, który rozliczałby pierwsze.

Nowo zaparkowane wywołanie jest rysowane w tej turze jako *czekające na
człowieka*, i to na ten sam krok zostaje potem wpisana kolejna decyzja.

**Jeden run to jedna tura na ekranie, ile by wiadomości nie zajął.**

Run, który parkuje, zapisuje to, co zdążył zrobić, a każda kontynuacja jest
zapisywana w miarę, jak się dzieje, a nie wtapiana z powrotem w wiadomość sprzed
niej — przepisywanie tury, którą ktoś już przeczytał, jest gorsze niż dopisywanie
do niej.

Więc jeden run może zostawić trzy wiersze asystenta, a narysowanie trzech awatarów
i trzech nazw agenta w dół strony czyta się jak trzech agentów odpowiadających na
jedno pytanie.

`MessageList` grupuje *następujące po sobie* wiadomości asystenta niosące to samo
`run_id` w jedną turę: awatar i nazwa raz, na górze. „Następujące po sobie" jest
częścią reguły — człowiek odzywający się między dwoma segmentami znaczy, że tura
naprawdę zaczyna się od nowa — a wiadomość bez zapisanego runa nigdy się nie
grupuje, bo brak znaczy „niezapisane", a nie „ten sam run".

Na żywo id runa przychodzi na ramce `tool_approval_required`, która jest jedyną
ramką, która je nazywa, i dotyczy jedynej tury, która go potrzebuje. Po
przeładowaniu bierze się z zapisanej wiadomości.

**Czas i koszt idą pod koniec tury**, raz, ile by wiadomości ta tura nie zajęła.
Run raportuje, ile wydał, gdy *parkuje*, więc liczba jest zapisywana na pierwszym
segmencie — narysowana tam siedziała w połowie odpowiedzi, bez niczego pod jej
końcem. Ostatni segment pokazuje sumę runa: każda liczba jest narastająca na dany
moment, więc późniejsza zastępuje wcześniejszą, a nie jest do niej dodawana,
a kontynuacja bierze swoje liczby z własnej odpowiedzi wznowienia.

**To, co zwróciło zatwierdzone wywołanie, jest zapisywane na tym kroku, który
zatwierdzono.** Wiersz jest zapisywany jako otwarty, gdy run parkuje — wywołanie
jeszcze się nie wykonało — a wznowienie, które wreszcie je wykonuje, produkuje
*zwrot* bez wywołania, do którego on należy, bo tamto wywołanie zrobiło poprzednie
uruchomienie. Więc domyka istniejący wiersz, zamiast zapisywać nowy krok:
alternatywą jest to samo polecenie dwa razy w jednej turze, a alternatywą *dla
tego* było to, że jedyne wywołanie, które ktoś świadomie przejrzał, było jedynym
wywołaniem otwierającym się w nicość.

**Odtworzony krok nigdy się nie animuje.**

Wywołanie narzędzia jest przechowywane jako trwające, dopóki coś nie zapisze jego
wyniku, a nie każde zakończenie taki wynik zapisuje: zatwierdzenie, które wygasa,
nie wykonuje niczego, więc krok, na którym zaparkowało, został zapisany jako
otwarty i taki został.

Odczytany z powrotem, pulsował w czasie teraźniejszym pod rozmową, która skończyła
się dni wcześniej, obiecując wynik, którego nic nie zamierzało dostarczyć.

Więc przemiatanie, które wygasza zatwierdzenie, zamyka teraz także krok — to
jedyne zakończenie, które nigdy nie wykonało wywołania — a odtworzone wywołanie
wciąż oznaczone jako w locie renderuje się jako **niedokończone**: czas przeszły,
bez spinnera, bez wyniku.

Nie błąd i nie sukces. Wynik, którego nikt nie zapisał.

**A panel należy do swojej rozmowy, a nie do karty przeglądarki.** Otwarcie innego
wątku zdejmuje z ekranu panel zatwierdzeń i każde oczekujące pytanie, tak jak już
zdejmuje panele delegacji. Zostawione tam zatwierdzenie było nie tylko
nieaktualne, ale i wykonalne: *Approve* nadal decydowało o wywołaniu, spod zapisu
rozmowy innego agenta, a krok, który domyka, jest w wiadomościach, których już
nie załadowano — więc nic na ekranie nie zmieniało się, by powiedzieć, że to się
stało. Wyczyszczenie niczego nie gubi, bo kolejka zatwierdzeń trzyma ten sam
wiersz. Jedynym przejściem, które nie jest przełączeniem, jest pierwsza tura
poznająca własne id rozmowy w trakcie strumienia — i panel to przeżywa.

Delegat też może zatrzymać się na człowieku — bramkowane narzędzie wewnątrz
specjalisty parkuje w kolejce zatwierdzeń całą turę.

Panel zamyka się wtedy w stan *czekania na człowieka*, zamiast kręcić się na
„pracuję" tak długo, jak długo zajmie to zatwierdzającemu, a delegacja zachowuje
id zadania, pod którym zaparkowała, więc jej tożsamość przeżywa wznowienie,
zamiast obok pierwszego panelu pojawiać się drugi.

Samo wznowienie idzie po HTTP (`POST /runs/{id}/resume`), które nie niesie ramek
delegacji. Więc czekający panel jest przestawiany na własny wynik wznowionego
runa — zakończony, nieudany albo anulowany — z tamtej odpowiedzi. Wznowienie,
które parkuje ponownie na świeżej decyzji, zostawia go czekającego.

Odpowiedź asystenta **nie** jest w dymku; w dymku jest tylko wiadomość człowieka.
Odpowiedź to proza z nagłówkami, kodem i tabelami w środku, a zaokrąglone tło
wokół tego walczy z każdym z nich.

**Każde słowo na którymkolwiek z tych ekranów pochodzi
z `frontend/messages/en.json`.** Angielski jest językiem źródłowym, a `pl.json`
i `de.json` trzymają tylko to, co faktycznie przetłumaczono — `src/i18n.ts`
podkłada angielski pod każdy locale, więc brakujące tłumaczenie renderuje się po
angielsku, a nie jako klucz. `make lint` uruchamia `frontend/scripts/check-i18n.ts`, które zawodzi
w obie strony: na tekście zostawionym w komponencie i na kluczu, który komponent
czyta, a którego katalog nie trzyma.

### Delegacja na powierzchni, która nie potrafi jej pokazać { #a-delegation-on-a-surface-that-cannot-show-one }

Każda inna powierzchnia — Slack, Telegram, Mattermost, osadzony widget, REST API
— nie dostaje żadnych ramek delegacji. Delegacja nadal się wykonuje i nadal jest
zapisywana; po prostu nie jest relacjonowana, w tym samym układzie co `ask_user`.

Ta wartość domyślna jest nośna, a nie wygodna, i jest tą jedną rzeczą, którą
trzeba wiedzieć przed dodaniem powierzchni, która chce mieć panele.

!!! danger "Podpięcie handlera do delegacji zmienia transport, a nie tylko obserwowalność"

    Biblioteka prowadzi każde dziecko przez `iter()` i otwiera dla niego
    **strumieniowane** żądanie.

    Więc delegat, którego model albo provider nie potrafi strumieniować, działa
    doskonale z poziomu API i przestaje działać w chwili, gdy ktoś otworzy okno
    czatu — ta sama opublikowana wersja, ten sam agent, zawodzący na jednej
    powierzchni.

Dlatego handler jest podpinany tylko tam, gdzie istnieje odbiornik, a nie
bezwarunkowo, dla dobra tej jednej powierzchni, która je rysuje.
`tests/test_subagents_library_contract.py` przypina tę właściwość biblioteki, więc
wydanie, które zacznie cofać się do zwykłego żądania, robi się czerwone i mówi
o tym.

### Pliki { #files }

Arkusz kalkulacyjny wrzucony botu bywał kiedyś porzucany. `IncomingMessage` nie
miało pola na załącznik, więc żaden adapter go nie parsował, a agent odpowiadał
o dokumencie, którego nigdy nie dostał.

Teraz wiadomość z plikiem — z podpisem albo bez — dociera do agenta tak samo jak
upload z sieci i jest **czytana z powrotem tak samo**: plik jest wierszem przy
turze, z którą przyszedł, więc wątek w `/chat` pokazuje kartę, a nie briefing,
który dostał o nim model.

Upload bez podpisu nadal jest turą, a jego wiadomość nazywa to, co przyszło —
`Attached image: photo.jpg` — zamiast siedzieć pusta nad kartą, bo pusta
wiadomość użytkownika czyta się, jakby ktoś nie wysłał niczego.

**Na każdym transporcie, bo każdy adapter ma dokładnie jeden parser.**

Każda platforma ma dwie drogi do środka — webhook i strumień albo long-polling —
a ta druga budowała kiedyś własną znormalizowaną wiadomość. Pętla pollująca
Telegrama czytała tekst i nic więcej; webhook wychodzący Mattermosta nie czytał
`file_ids` w ogóle.

Oba przywracają teraz swojemu update'owi kształt, w jakim wysyła go platforma,
i wręczają go temu samemu `parse_incoming`, więc to, co liczy się jako wiadomość,
rozstrzygane jest **raz**. Rozstrzygane było dwa razy, a kopie nie zgadzały się co
do plików — co miało największe znaczenie na ścieżkach, którymi self-hostowany
deployment faktycznie chodzi.

To, co każdy transport dostaje *do ręki*, nadal się różni i jest to sprawka
platformy, a nie nasza: pętla pollująca Telegrama subskrybuje wyłącznie nowe
wiadomości, więc edycja dociera do odbiornika webhooka i nigdy do pollera.

**Przychodzące** to ścieżka uploadu z sieci osiągnięta inaczej. Bajty przychodzą
z platformy zamiast z przeglądarki, a potem idą dokładnie przez to, co dostaje
upload z sieci: listę dozwolonych typów MIME, `MAX_UPLOAD_SIZE`, parser, storage
i wiersz `ChatFile`. Bot to najbardziej przepuszczalna krawędź, jaką ta platforma
ma — każdy na kanale może wrzucić na niego plik — więc nie może być zarazem tą
pobłażliwą. Stamtąd plik idzie za routingiem z [Przetwarzania
plików](file-processing.md): wklejony inline dla agenta bez workspace'u, zapisany
do `/uploads` wraz z odwołaniem dla takiego, który go ma.

Rozmiar jest sprawdzany dwa razy celowo: względem tego, co platforma *twierdzi*,
zanim cokolwiek zostanie pobrane, bo ściągnięcie gigabajta po to, by go potem
odrzucić, jest właśnie atakiem, oraz względem bajtów już po fakcie, bo
twierdzenie to nie pomiar.

**Plik, na którym wykonała się tura, należy do tej tury.** Jego wiersz `ChatFile`
jest powiązany z wiadomością użytkownika, którą zapisuje zapis rozmowy runa,
dokładnie tak, jak upload z sieci jest powiązany z wiadomością, którą ktoś
wpisał — więc zapis wątku kanałowego pokazuje arkusz obok pytania, o które
w związku z nim zapytano. Ma to tu większe znaczenie, niż się czyta:
`chat_files` nie niesie organizacji, więc wiersz bez wiadomości jest ograniczony
samym nadawcą, osiągalny przez `GET /files/{id}` przez jego właściciela i przez
nikogo innego. Każda tura kanałowa zostawiała kiedyś taki wiersz, bo powiązaniem
zajmowała się ta jedna powierzchnia, która pisze własny zapis rozmowy.

To, co powiązanie poszerza, to *metadane*, a nie bajty. Rozmowa na kanale należy
do tego, kto odezwał się w niej pierwszy, więc na kanale współdzielonym plik
kolegi pojawia się teraz w zapisie rozmowy, który mogą czytać inni członkowie —
jako nazwa, typ i rozmiar. Pobranie go nadal odpowiada tylko jego właścicielowi
i to jest ta właściwa połowa, którą trzeba trzymać prywatnie, i ta, o której
trzeba czytelnikowi powiedzieć: plakietka tam jest, bajty nie są jego.

Pobranie pliku wymaga na każdej platformie drugiego uwierzytelnionego żądania
i dlatego załącznik przychodzi jako uchwyt, a nie jako treść:

| | |
|---|---|
| Slack | Prywatny URL na evencie, pobierany tokenem bota. Slack odpowiada **200 ze stroną logowania**, a nie 401, gdy token nie może odczytać pliku, więc sprawdzany jest typ treści — inaczej strona logowania zostałaby zapisana jako arkusz użytkownika |
| Telegram | `getFile` rozwiązuje `file_id` na ścieżkę, która wygasa, a potem API plików. Zdjęcie przychodzi w kilku rozmiarach; zachowywany jest największy |
| Mattermost | `/files/{id}` na własnym serwerze tego bota. Bot, którego serwer nie jest zapisany, mówi to wprost, zamiast zgadywać, do serwera której firmy wysłać token |
| Teams | Plik w czacie osobistym ma URL pobierania, który Teams już autoryzował; obraz wklejony do wiadomości jest pobierany z Bot Connectora tokenem bota, który nie trafia nigdzie indziej |

**Nagrania nie są jeszcze obsługiwane.** Telegram wkłada każdy rodzaj mediów we
własne pole, więc notatka głosowa przychodzi zupełnie bez tekstu — i do tej zmiany
parsowała się jako nic i znikała bez linijki w logu. Teraz jest czytana,
odrzucana, a odmowa mówi to, co jest faktycznie prawdą: nagranie dotarło i nic
tutaj nie potrafi go jeszcze wysłuchać. Transkrypcja to
[#54](https://github.com/vstorm-co/agenticos/issues/54); gdy wyląduje, audio
dołączy do listy dozwolonych, a ta odmowa zniknie.

Plik, który zostaje odrzucony — nieobsługiwany typ, nagranie, za duży, nieudane
pobranie — jest **nazwany w odpowiedzi**. Jeden zły plik na trzy nie gubi dwóch
pozostałych ani pytania, które z nimi przyszło, a bot, który po cichu ignoruje
załącznik, wygląda dokładnie jak bot, który go przeczytał.

**Tura odrzucona przed wykonaniem oddaje swoje pliki.**

Bajty są pobierane i zapisywane, zanim agent zostanie rozwiązany, więc odmowa
podniesiona w miejscu runa — brak agenta wystawionego na tym bocie, nadawca,
którego konto czatowe jest niczyje — zostawiała kiedyś za sobą wiersze i pliki bez
wiadomości, która kiedykolwiek by je powiązała. `chat_files` nie niesie
organizacji, więc niepowiązany wiersz jest ograniczony samym `user_id` i nic go
nie sprząta.

Jedno i drugie jest teraz usuwane przed wysłaniem odmowy, a odmowa jest wysyłana
niezależnie od tego, czy to się powiodło
([#661](https://github.com/vstorm-co/agenticos/issues/661)).

Tura, która faktycznie się wykonała, zachowuje swoje pliki — nakarmiły ją, a run
jest w zapisie rozmowy.

**Wychodzące** pliki są wysyłane wyłącznie narzędziem `send_channel_file`, gdy użytkownik poprosi o otrzymanie lub pobranie pliku. Utworzenie, odczyt ani edycja pliku w workspace nie dołącza go do odpowiedzi. Przyznaj narzędzie na powiązaniu bota w *Gdzie agent jest dostępny*. Istniejące powiązania zachowują wybrane narzędzia; po aktualizacji włącz tę akcję jawnie. Narzędzie ma skutki uboczne i podlega zwykłym zatwierdzeniom. Wysyła wyłącznie wskazany plik, odrzuca ścieżki wewnętrzne i pliki powyżej 8 MB oraz dopuszcza do trzech prób na turę. Błędy platformy są zgłaszane zamiast zapewnienia o dostarczeniu. Teams może wymagać akceptacji w rozmowie prywatnej. Wykresy i zamówione grafiki zachowują osobną wysyłkę obrazów.

Każdy plik niesie typ, który wynika z jego nazwy, a nie płaskie
`application/octet-stream`, więc wykres zapisany przez agenta przychodzi jako
obrazek na platformach, które to pole czytają, a nie jako blob, który ktoś musi
pobrać, żeby go rozpoznać.

Limit to 3 pliki po 8 MB każdy, poniżej własnego limitu każdej platformy, żeby
odmowa była nasza i dała się wyjaśnić, zamiast przychodzić jako nieprzejrzysty
błąd API. Wszystko ponad ten limit jest nazwane w odpowiedzi i zostaje
w workspace'ie.

Wykres zostaje osobno od tego wszystkiego. Na tych platformach jest *zdjęciem*,
renderowanym inline, i o to właśnie chodzi w capability `charts` — wciągnięcie go
na listę załączników sprawiłoby, że każdy wykres przychodziłby jako plik do
pobrania.

### Mówienie, ile kosztowała tura { #saying-what-a-turn-cost }

Bot, który przestaje odpowiadać, bo jego organizacja dobiła do miesięcznego
limitu, wygląda na zepsuty. Jedyną różnicą między „zepsuty" a „po budżecie" jest
to, że ktoś powiedział o tym wcześniej, więc bot może raportować, ile wydała tura:
tokeny, koszt, ile z miesiąca poszło i jak pełny jest workspace za nim.

W czacie webowym te same dwie liczby siedzą pod composerem i biorą się z różnych
miejsc, bo mierzą różne rzeczy.

**Koszt** to najnowsza zmierzona odpowiedź *w rozmowie widocznej na ekranie*. Jest
odczytywany z zapisu rozmowy, więc jest na miejscu, gdy wątek zostaje otwarty
ponownie, a nie dopiero po następnej wiadomości — i filtrowany po id rozmowy, bo
store przez moment między kliknięciem a dotarciem odpowiedzi wciąż trzyma
wiadomości poprzedniego wątku. Do czasu tej zmiany raportował je pod nową rozmową.

**Zapełnienie** to workspace w stanie bieżącym. Raportuje je tura na żywo — pamięć
rezydentna kontenera może przyjść tylko od jego hosta — a rozmowa otwarta ponownie
czyta je z listingu workspace'u, który niesie sufit, względem którego zapisany
workspace się zapełnia. Bez tego „workspace 0% full" pojawiało się dopiero po
wysłaniu przez kogoś wiadomości, czyli w tej jednej chwili, w której nikt tego nie
potrzebuje.

Wybierane **per powiązanie**, w Builderze pod *Where this agent is available* —
obok dodatkowych instrukcji i odpytań o kanał, bo to, czy odpowiedź niesie stopkę
z kosztem, jest częścią tego, co ten agent mówi na tej powierzchni. Siedziało na
bocie do czasu, gdy bot zaczął obsługiwać jednego agenta, i było wtedy ustawieniem
operatora w tabeli serwerów i tokenów, bez niczego innego o agencie w pobliżu.

| Tryb | |
|---|---|
| `log only` | Zapisywane i niewypowiadane. Niewypowiedziane nie znaczy niezmierzone — „bot zamilkł" to pytanie, które ktoś zadaje kilka dni później |
| `near a limit` | Wypowiadane, gdy budżet albo workspace przekroczy próg (domyślnie 80%). **Wartość domyślna** |
| `every n messages` | Wypowiadane co n-tą turę *tego czatu*, a nie bota |
| `every reply` | Wypowiadane w każdej turze |

`near a limit` jest wartością domyślną zamiast `log only`, bo domyślne milczenie
zostawiłoby każdego już zarejestrowanego bota dokładnie w tym stanie, któremu to
rozwiązanie ma zapobiegać. I zamiast `every reply`, bo stopka pod każdą wiadomością
na ruchliwym kanale to drugi sposób na uczynienie ostrzeżenia bezużytecznym.

Liczy się workspace, a nie tylko pieniądze. Zapisany workspace, który się
zapełnia, zaczyna *odmawiać zapisów*, co agent raportuje jako błąd narzędzia
w środku robienia czegoś — bot, który pilnowałby tylko budżetu, zamilkłby na tym
drugim limicie, nic nie mówiąc.

Mierzenie coś kosztuje przy kontenerze: jego pamięć to podróż w obie strony do
hosta na każdy sandbox. Więc `log only` nigdy nie pyta, a każdy inny tryb pyta
o jedną sesję, zamiast wyliczać je wszystkie.

W `/chat` nie ma argumentu o hałasie, więc liczby są wysyłane zawsze — klient
rysuje je pod polem wejściowym i decyduje, co pokazać. Trzy rzeczy, które pokazuje,
a których stopka kanałowa nie:

- **Najpierw własny limit agenta**, a limit organizacji dopiero powyżej 80%. Limit
  organizacji zatrzymuje wszystkich agentów naraz i należy do kogoś innego; własny
  limit agenta to ten, który patrzący może podnieść.
- **Wejście i wyjście osobno**, pod każdą odpowiedzią, a także pod polem
  wejściowym. Ich ceny dzieli rząd wielkości, więc suma nie powie, czy tura była
  droga przez długi kontekst, czy przez długą odpowiedź — a pasek opisuje zawsze
  tylko *ostatnią* turę, co w długiej rozmowie ukrywa, która odpowiedź kosztowała
  te pieniądze. Tylko tury na żywo: usage jest mierzone, gdy run się kończy, i nie
  jest zapisywane na wiadomość, więc przeładowana rozmowa nie pokazuje żadnego.
- **Same pliki**, w panelu obok zapisu rozmowy, czytającym
  `GET /conversations/{id}/workspace`. Odczytuje ponownie po zakończeniu tury,
  a nie na timerze, i jest zupełnie nieobecny — a nie pusty — dla agenta, który
  nie trzyma plików, czyli dla większości. Mówi, czyje to pliki, bo w zakresie
  `agent` jeden workspace jest współdzielony, a znalezienie pliku, którego nigdy
  się nie utworzyło, czyta się jak wyciek, dopóki coś na ekranie tego nie wyjaśni.
  Plik jest kafelkiem, a otwarcie go otwiera tę samą przeglądarkę, której używa
  ekran Workspaces — obraz, PDF, odtwarzacz audio i wideo, markdown jako podgląd
  albo źródło i zawsze
  pobranie — czytając `…/workspace/file` dla tekstu i `…/workspace/raw` dla bajtów.
  Przez *rozmowę*, a nie przez id workspace'u, i to celowo: to właśnie trzyma te
  pliki osiągalnymi dla kogoś, komu czat udostępniono.

### Nadpisywanie tego, kto dzieli workspace { #overriding-who-shares-the-workspace }

W Slacku `thread_ts` jest wtapiane w id czatu — więc wątek *jest* rozmową,
a agent, którego spec mówi `conversation`, dostaje jeden workspace na wątek. Na
ruchliwym kanale to pięćdziesiąt kontenerów i `429` dla pięćdziesiątej pierwszej
osoby, która odpowie. Powiązanie może zamiast tego powiedzieć `channel` i wtedy
każdy wątek na tym kanale dzieli jeden.

Do wyboru jest to samo co w spec (`run`, `conversation`, `channel`, `user`,
`agent`) plus „tak, jak mówi agent", co jest wartością domyślną i nie zapisuje
niczego. Kontrolka jest na powiązaniu w Builderze i pojawia się tylko dla agenta,
który w ogóle trzyma pliki.

Zakres `user` to ten, który przenosi workspace *między* powierzchniami: osoba,
która zaczyna w czacie webowym, a kontynuuje w Slacku, to jedna `ChannelIdentity`
powiązana z jednym kontem, więc znajdzie te same pliki. `conversation` i `channel`
celowo tego nie robią — one nazywają miejsce, a miejsce nie idzie za kimś na inną
platformę.

### Czego agent może się dowiedzieć o kanale { #what-the-agent-may-look-up-about-the-channel }

Bot odpowiadający na `~support` zna słowa, które ktoś wpisał, i nic poza tym. Nie
wie, że kanał nazywa się `~support`, kto na nim jest, po co go założono ani co
powiedziano na nim dziesięć minut temu — więc *„kogo powinienem zapytać
o rozliczenia?"* i *„podsumuj, co ustaliliśmy powyżej"* to pytania, na które może
odpowiedzieć tylko zgadując.

Zmieniają to cztery narzędzia i każde jest przyznawane **per powiązanie**, pod
*Where this agent is available*:

| Narzędzie | Odpowiada na | Slack | Telegram | Mattermost | Teams |
|---|---|:-:|:-:|:-:|:-:|
| `get_channel_info` | Nazwa, cel, temat, rozmiar | ✅ | ✅ | ✅ | ✅ |
| `list_channel_members` | Kto tu jest | ✅ | tylko administratorzy | ✅ | ✅ |
| `search_channels` | Jakie inne kanały istnieją | ✅ | — | ✅ | — |
| `read_channel_history` | Ostatnie wiadomości kanału lub tego wątku przy `scope="thread"` | ✅ | — | ✅ | — |
| `send_channel_file` | Wyślij zamówiony plik z workspace | ✅ | ✅ | ✅ | ✅ |

Aby połączyć konto, wyślij botowi w wiadomości prywatnej samo `link` (bez ukośnika). Otwórz prywatny link po zalogowaniu do AgenticOS, a następnie wróć na kanał. Jeśli wcześniejsze pliki wątku wymagają połączenia konta, bot wyjaśnia to bez pobierania plików i ponawia odczyt po połączeniu. Obrazy kanałów mają dwukrotną rozdzielczość CSS; bardzo szerokie poziome diagramy Mermaid otrzymują układ pionowy tylko w PNG.

Obrazy zamówione przez `generate_image` są dołączane do odpowiedzi na wszystkich czterech platformach, obok wykresów i diagramów. Zapisane obrazy są odczytywane w obrębie organizacji uruchomienia, ograniczone do 8 MiB i 16 megapikseli oraz konwertowane na PNG; brakujące, nieprawidłowe lub zbyt duże obrazy powodują komunikat o niedostarczeniu. Teams dodatkowo dopasowuje obrazy do własnych limitów. Utworzenie zwykłego pliku w przestrzeni roboczej nadal go nie wysyła: wymaga to `send_channel_file`. Kontekst wątku zachowuje oryginalne daty wiadomości; czas względny odnosi się do nich, a nie do chwili dołączenia agenta.

Dołączane są wyłącznie pliki zapisane jako wygenerowane przez narzędzia danego uruchomienia. Nazwa narzędzia ani tekst wyniku nie upoważniają do odczytu obrazów z innej rozmowy. Odrzucenie zgody na generowanie nie powoduje komunikatu o niedostarczeniu obrazu. Istniejące wątki odświeżają tekst raz, bez ponownego pobierania wcześniejszych załączników.

Per powiązanie, a nie per agent, bo organizacja może podpiąć jednego agenta do
dwóch serwerów Mattermosta i trzech workspace'ów Slacka — a *„czy może czytać to,
co powiedziano na tym kanale"* ma inną odpowiedź na tym wewnętrznym i na tym
klienckim. Przełącznik w Toolboksie agenta miałby jedną odpowiedź dla wszystkich
pięciu i dlatego takiego przełącznika nie ma: publikacja odrzuca spec niosący
`channel_tools`, a run składa powiązanie z wiersza, który wpuścił wiadomość, tak
samo jak dopisuje prompt tego powiązania.

Nowe powiązania mają włączone wszystkie obsługiwane narzędzia. Istniejące zachowują zapisany wybór; niepotrzebne narzędzia można wyłączyć. Czego platforma nie potrafi odpowiedzieć,
tego się nie oferuje: Telegram nie daje botowi żadnego katalogu czatów do
przeszukania ani żadnego sposobu na czytanie wiadomości, których do niego nie
wysłano, a `getChatAdministrators` to całość tego, co może wylistować — więc lista
członków w Telegramie to lista administratorów i mówi to wprost. Czat prywatny
nie ma listy członków w ogóle: `{channel_members}` pokazuje tam `(unavailable)`, a narzędzie
członków mówi dlaczego, bez wywoływania Telegrama.

Trzy rzeczy warte wiedzy przed ich przyznaniem:

- **Członkostwo bota jest całą granicą uprawnień.** Każde wywołanie idzie przez
  własny token bota, więc agent widzi dokładnie to, co widzi bot. Nie ma żadnej
  naszej listy dozwolonych, która mogłaby rozjechać się z listą samej platformy.
- **Model nie podaje identyfikatora kanału ani wątku.** `read_channel_history` domyślnie używa `scope="channel"` do odczytu ostatnich wiadomości bieżącego kanału; `scope="thread"` czyta wyłącznie przypisany wątek. Żaden zakres nie otwiera innego kanału. Wynik to ograniczone okno ostatnich wiadomości, a nie dowód braku starszych. Automatyczne uzupełnianie kontekstu pozostaje ograniczone do wątku.
- **`read_channel_history` to to jedno, które warto bramkować.** Jest odczytem,
  więc domyślnie nie pyta, ale wkłada cudze wiadomości do zapisu runa, który ktoś
  czyta tygodnie później. Nadpisanie `tool_approval` na powiązaniu to sposób, by
  kazać mu pytać.

Automatyczny kontekst kanału zawiera nazwę, cel i ograniczoną listę widocznych osób, oznaczone jako dane zamiast instrukcji. Narzędzia przyznawane per powiązanie umożliwiają dodatkowe odczyty i jawną wysyłkę plików; cofnięcie narzędzia nie usuwa automatycznego kontekstu.

## Bot, którego wiadomości uruchamiają workflow { #a-bot-whose-messages-start-a-workflow }

Workflow z wyzwalaczem **Wiadomość na kanale** (Channel message) przejmuje wiadomości bota zamiast jego
agenta. Docierają do niego tylko wiadomości, na które agent by odpowiedział, a z nich
tylko te pasujące do filtra wyzwalacza: wiadomość wskazująca innego agenta przez
`@handle` nadal trafia do niego, a tę, którą filtr pomija, obsługuje agent bota jak
dotąd. Workflow odpowiada własnym krokiem **Wyślij wiadomość** (Send a message) w wątku, z którego
przyszła wiadomość. Zobacz [Z wiadomości na kanale](workflows.md#from-a-channel-message).

## Wybór { #choosing }

```mermaid
flowchart TD
    A{a site of your own?} -->|no| L{a link will do?}
    L -->|yes| H[a hosted page]
    L -->|no| T[Slack, Teams, Telegram, Mattermost, Discord, WhatsApp or Feishu]
    A -->|yes| U{your own interface?}
    U -->|yes| WS[the raw WebSocket]
    U -->|no| P{visitors signed in to your product?}
    P -->|yes| J["the widget, <code>jwt</code> mode"]
    P -->|no| PB["the widget, <code>public</code> mode"]
    A -->|another system entirely| API["the REST API"]
```

- Własna strona, bez kont → **widget, tryb `public`**.
- Wewnątrz twojego produktu, per użytkownik → **widget, tryb `jwt`**.
- Całkowicie własny interfejs → **WebSocket**.
- Brak własnej strony, a link wystarczy → **hostowana strona**.
- Tam, gdzie zespół już rozmawia → **Slack, Teams, Telegram, Mattermost, Discord, WhatsApp albo Feishu / Lark**.
- Zupełnie inny system → REST API (`POST /api/v1/agents/{id}/run`).

!!! success "Pierwsze cztery to jeden obiekt"

    Widget, klient socketu i hostowana strona to trzy sposoby dotarcia do tego
    samego embeda, z jednym zestawem odmów pomiędzy nimi — więc „kto może
    rozmawiać z tym agentem" ma dokładnie jedną odpowiedź, którymkolwiek z tych
    trzech ktoś przyjdzie.

## Podsumowanie { #recap }

- **Jeden runner za każdą powierzchnią.** Czat webowy, hostowana strona, widget,
  API, Slack, Teams, Telegram, Mattermost, Discord, WhatsApp i Feishu / Lark docierają do tego samego kodu, więc
  governance nie jest czymś, co wywołujący może objechać.
- Bot odpowiada jako **jeden agent**. Wzmianka w grupie uruchamia agenta
  w imieniu członka z połączonym kontem. Jeśli nadawca bez połączonego konta
  ma dostęp, obowiązuje rola osoby, która powiązała agenta z botem.
- Co obcemu wolno, wolno mu w pewnym tempie: powierzchnie publiczne niosą limity
  na wywołującego i na adres, liczone w Redisie.
- Zapisywane jest **to, co napisał człowiek**, a nie prompt złożony wokół tego.
- **Delegacja to panel**, a nie pauza — a podpięcie do niej handlera zmienia
  transport, więc podpinany jest tylko tam, gdzie istnieje odbiornik.

Wiadomość kanałowa zawierająca tylko wzmiankę bota lub białe znaki jest pomijana po usunięciu wzmianki, przed przejęciem dostarczenia i uruchomieniem tury. Dzięki temu do API modelu nie trafia pusta wiadomość użytkownika, której pominięcie powodowałoby odrzucenie poprzedniej odpowiedzi asystenta jako prefill. Wiadomość zawierająca same załączniki nadal przechodzi ścieżką przetwarzania załączników.

## Aktualne domyślne instrukcje kanałów {#current-channel-defaults}

Formatowanie i zasady rozmowy w kanale pochodzą z bieżącego wdrożenia przy każdym uruchomieniu. Wcześniejsze prompty powiązań przechowują własne dodatki; nowe pełne edycje są jawnie oznaczone jako zastępujące wskazówki prezentacji. Migracja usuwa dokładnie rozpoznane kopie wcześniej dostarczonych instrukcji, zachowując otaczający je własny tekst; zmieniony lub nieznany tekst pozostaje bez zmian. Wyczyszczenie własnego promptu zachowuje domyślne zasady platformy i kontekst kanału. Nie potrzeba przepisywania starych promptów podczas działania agenta.

Cofnięcie migracji przywraca zapisane domyślne instrukcje kanałów z poprzedniej wersji i zachowuje własne dodatki, także dla powiązań utworzonych po aktualizacji. Pozostałe powierzchnie pozostają bez zmian.

## Powiadomienia przez połączone kanały { #linked-notifications }

W **Ustawienia → Powiadomienia** wybierz prywatne miejsce docelowe na platformę
i organizację: Slack, Telegram, Mattermost, Teams, Discord, SMS i iMessage używają istniejącego
połączonego bota. E-mail i push zachowują własną konfigurację. Preferencje zdarzeń
i ustawienia rutyny są sprawdzane przy wysyłce wraz z uprawnieniami do zasobu
i aktualnym stanem wspólnej sprawy. Samo połączenie konta czatu nie włącza wysyłek.

Slack otrzymuje bloki zwykłego tekstu z linkiem do istniejącej sprawy. Otwarcie
linku korzysta z normalnej autoryzacji konsoli. Potwierdzenie lub rozwiązanie
sprawy zatrzymuje oczekujące powiadomienia we wszystkich kanałach. Status wysłania
oznacza przyjęcie przez platformę; sprawa zachowuje własny stan potwierdzenia.

Potwierdzone [HTTP 429 Slacka](https://docs.slack.dev/apis/web-api/rate-limits/)
pozwala na ograniczone ponowienie po `Retry-After`. Klient powiadomień wyłącza
[retry SDK](https://docs.slack.dev/tools/python-slack-sdk/web/), więc timeouty
i nieznany wynik pozostają widocznym błędem zamiast podwójnej wysyłki.
[Polityka powiadomień](governance.md) opisuje cofanie zgód, ograniczenie informacji
o zatwierdzeniu i migracje.

## iMessage przez firmowego Maca { #imessage }

Transport zapewnia firmowy Mac z Wiadomościami i [BlueBubbles](https://docs.bluebubbles.app/server/developer-guides/rest-api-and-webhooks). Mac musi być zalogowany i dostępny; nadaj BlueBubbles wymagane uprawnienia macOS i włącz REST API. W **Kanałach** zarejestruj **iMessage**, podając adres HTTP mostu i hasło serwera jako token bota. Hasło trafia do sejfu organizacji; adres nie może zawierać danych logowania, parametrów ani fragmentu.

Przypisz opublikowanego agenta, następnie otwórz edycję kanału i po zapisaniu zmian wybierz **Zarejestruj webhook iMessage**. Zmiana adresu lub hasła unieważnia poprzedni sekret callbacku; zarejestruj webhook ponownie. AgenticOS rejestruje tylko `new-message` pod `/api/v1/imessage/{bot_id}/webhook`. Generuje osobny sekret callbacku i rejestruje uwierzytelnianie HTTP Basic. Dla ruchu przez niezaufaną sieć skonfiguruj HTTPS. Przy prywatnym adresie AgenticOS administrator BlueBubbles musi jawnie zezwolić webhookom API na adresy lokalne. Usunięcie webhooka usuwa wyłącznie callbacki tego bota na tym wdrożeniu.

Tekst i pliki korzystają z AppleScript w BlueBubbles. Opcjonalne potwierdzenia reakcją wymagają Private API. Powiązany nadawca prywatny otrzymuje osobną rozmowę w kanale. Powiązanie tożsamości nie daje botowi ani mostowi dostępu do wcześniejszej prywatnej historii z konsoli; grupy mają osobne rozmowy i wymagają zwykłego wspomnienia agenta. Zgody korzystają z istniejących numerowanych pytań: odpowiedz wyświetlonym numerem. Własne wiadomości, reakcje i zdarzenia systemowe nie uruchamiają kolejnej tury. Załączniki są pobierane wyłącznie po GUID ze skonfigurowanego mostu, z limitem rozmiaru wysyłanych plików.

W **Ustawienia → Powiadomienia** wybierz powiązaną rozmowę prywatną, aby włączyć dostarczanie. Grupa nigdy nie jest prywatnym miejscem docelowym. Akceptacja przez most oznacza przekazanie, nie dostarczenie przez Apple ani potwierdzenie odbiorcy. Niedostępność mostu daje widoczny błąd; niepewna wysyłka nie jest ponawiana automatycznie.

[Apple Messages for Business](https://www.apple.com/legal/privacy/data/en/messages-for-business/) to osobna usługa biznesowa. Jej [konfiguracja u dostawcy](https://learn.microsoft.com/en-us/dynamics365/customer-service/administer/configure-apple-messages-for-business-channel) wymaga konta Messages for Business i dostawcy wiadomości; adapter Maca nie tworzy tej integracji.


Formularz webhooka SMS ma limit 64 KiB i dziesięciosekundowy czas odczytu przed weryfikacją podpisu. Odpowiedzi numeryczne SMS i iMessage rezerwują identyfikator wiadomości operatora przed obsługą, aby duplikat nie przełączał ponownie wyboru w otwartym pytaniu.


Przychodzący e-mail jest odczytywany strumieniowo z limitem 25 MiB przed sprawdzeniem podpisu, również bez wiarygodnego Content-Length.


Przed trwałym zapisaniem e-maila organizację obowiązuje limit 4096 zachowanych zadań dostarczenia i 256 MiB treści, również zakończonych i nieudanych. Przyjęcia są serializowane między workerami; powtórzone Message-ID pozostają idempotentne. Przekroczenie limitu zwraca HTTP 429 przed zapisaniem kolejnej treści; retencja lub usunięcie zachowanych zadań zwalnia miejsce.

Sprawdź konfigurację w terminalu backendu bez wysyłania wiadomości:

```bash
uv run agenticos cmd channel-imessage-check --bot-id <uuid> --org <uuid>
uv run agenticos cmd channel-imessage-check --bot-id <uuid> --org <uuid> --inspect
```

Domyślnie polecenie wyświetla wskazówki bez łączenia się z Makiem. `--inspect`
sprawdza uwierzytelnienie REST i metadane webhooków dla dokładnego callbacku
tego bota. Wykrywa brak, nieaktualne uwierzytelnienie i duplikaty bez ujawniania
haseł ani czytania rozmów. Zgodny callback nie dowodzi dostarczenia wiadomości
ani powiązania agenta. Rejestracja webhooka pozostaje osobną, jawną operacją
`channel-webhook-register`; polecenie nie zmienia uprawnień macOS ani Private API.


## Zalo { #zalo }

Bot Zalo działa na oficjalnej [Zalo Bot Platform](https://bot.zapps.me/docs/) i odpowiada w czatach jeden na jeden. Czaty grupowe Zalo oznacza jako beta, więc wiadomość z grupy jest ignorowana.

1. W aplikacji Zalo otwórz oficjalne konto **Zalo Bot Manager** i wybierz **Tạo bot**. Nazwa bota musi zaczynać się od `Bot`. Zalo wyśle Ci token w Zalo.
2. Zarejestruj bota: **Kanały → Dodaj kanał**, platforma **Zalo**, i wklej token. Zostanie zapieczętowany w vaulcie.
3. Opublikuj agenta i powiąż go z botem w **Kanały → Powiąż agenta** albo na karcie **Dostępność** agenta.
4. Otwórz edycję kanału i wybierz **Zarejestruj webhook Zalo**. W terminalu to samo robi `uv run agenticos cmd channel-webhook-register --bot-id <uuid>`.

**Po zmianie tokena zarejestruj ponownie.** Nowy token zastępuje sekret webhooka, więc bot, do którego należał stary token, nie może już dostarczać wiadomości.

Zalo sprawdza adres od razu przy rejestracji, a konsola pokazuje powód, gdy to się nie uda. Zalo wywołuje `/api/v1/zalo/{bot_id}/webhook` pod adresem z `PUBLIC_BASE_URL` z user agentem `Java/<version>`: zapora lub CDN, które go blokują (`webhook.http.403`), muszą go przepuścić. Każde żądanie niesie własny sekret bota w `X-Bot-Api-Secret-Token`, sprawdzany przed odczytaniem treści.

**Kto mówi**, to identyfikator użytkownika Zalo nadawcy. Aby korzystać z bota jako członek AgenticOS, wyślij `/link` i potwierdź w konsoli.

**Jak wyglądają odpowiedzi.** Zalo nie pozwala edytować wysłanej wiadomości, więc bot pokazuje, że pisze, a potem odpowiada w całości. Odpowiedź dłuższa niż 2000 znaków jest dzielona. Pogrubienie, kursywa, nagłówki, listy i cytaty są rysowane; tabela staje się zwykłymi wierszami, a link jest zapisany w całości.

**Zatwierdzenia i pytania są numerowane.** Zalo nie ma przycisków: odpowiedz samym pokazanym numerem.

**Pliki.** Agent czyta zdjęcia, pliki i wiadomości głosowe, które ktoś wysyła, do limitu przesyłania; naklejki są ignorowane. Wysyła zdjęcia do 10 MB oraz popularne dokumenty, archiwa, obrazy, audio i wideo do 50 MB.

**Limity ustala Zalo.** Plan ogranicza liczbę wiadomości wysyłanych przez bota w miesiącu i liczbę obsługiwanych osób, a liczy się każda część podzielonej odpowiedzi, każdy plik i każde pytanie. Gdy limit się wyczerpie, Zalo odrzuca odpowiedź; zostaje ona w konsoli.

## Starsza historia i uwierzytelnione podglądy { #history-pages-and-live-views }

`read_channel_history` obsługuje `query` (tekst dosłowny), `author_id`, `after` i `before` (czas ISO ze strefą). Granice czasu są wyłączne. Podaj `cursor="start"`, aby stronicować bez filtrów; kolejne wywołanie musi użyć zwróconego kursora oraz tych samych filtrów, zakresu i limitu. Strona bez dopasowań może nadal mieć kontynuację. Wywołanie przegląda ograniczoną stronę, a nie całe archiwum; tekst wiadomości pozostaje ograniczony do 500 znaków.

Mattermost używa indeksu wyszukiwania do znalezienia tekstu lub okresu w kanale zespołu, a następnie stronicuje po identyfikatorach wiadomości, także bez Elasticsearch. Wyniki zależą od indeksu i retencji. W rozmowach bezpośrednich wyszukiwanie indeksowe jest niedostępne; historię można przeglądać zwykłymi stronami bez wyszukiwania tekstu lub okresu. Strony wątku używają przypisanego wątku oraz natywnych pozycji czasu i identyfikatorów. Slack używa własnych kursorów i granic czasu, filtrując tekst i autora na każdej stronie. Pozostałe adaptery jawnie zgłaszają brak obsługi; dotychczasowy odczyt ostatnich wiadomości pozostaje dostępny.

Miejscem docelowym pozostaje bieżący kanał lub wątek. Kursora nie można przenieść do innej rozmowy ani zmienić jego filtrów. Nadal obowiązują uprawnienia i akceptacje historii. Starsze wiadomości są materiałem źródłowym, a nie nowymi instrukcjami; zdarzenia systemowe nie uruchamiają płatnych runów.

Działania przeglądarki i komputera mogą pokazywać link do uwierzytelnionego podglądu podczas pracy. Końcowa odpowiedź i odpowiedź po wznowieniu zachowują dostępne linki, także po zmianie nazwy narzędzia. Otwarcie wymaga logowania i dotychczasowych uprawnień do runu oraz podglądu; link nie udostępnia osobistego pulpitu całemu kanałowi. Dostępność zależy od usługi podglądu i jej retencji, bez obietnicy trwałego nagrania.


## Działania w podłączonych komunikatorach { #connected-messaging-actions }

Checkboxy w sekcji **Co agent może robić** przyznają prawdziwe narzędzia. Narzędzia rozmowy dotyczą wyłącznie bieżącego kanału i wątku; instrukcje powiązania są osobnym tekstem dla tej powierzchni. Grupa **Z dowolnego uruchomienia** przyznaje `find_chat_channels`, `read_chat_messages` i `send_chat_message` na wybranym bocie Mattermost, Slack lub Matrix. W nowych powiązaniach te akcje i obsługiwane narzędzia rozmowy są włączone; istniejące ustawienia pozostają bez zmian. Włączona akcja obejmuje wszystkie kanały, do których dołączył bot, także przy pracy w chacie, innej rozmowie powiązanego użytkownika lub rutynie. `list_chat_connections` podaje dostępne boty i zweryfikowane bieżące miejsce rozmowy.

Przy każdej operacji usługa ponownie sprawdza członkostwo w organizacji, dostęp do agenta, aktywne powiązanie i bota, a następnie członkostwo bota w kanale i przynależność wątku. Nie dołącza do kanałów ani nie pożycza botów innych agentów. Wyszukiwanie i historia zwracają ograniczone strony; puste dopasowanie nie kończy przeglądania, jeśli istnieje kursor. Błąd dostawcy jest odmową, nie pustym wynikiem. Pozostałe platformy zachowują dotychczasowe narzędzia rozmowy; akcje między kanałami są dostępne tylko tam, gdzie adapter weryfikuje członkostwo.

W runie czatu - w czacie webowym albo w rozmowie powiązanego kanału - `send_chat_message` wymaga akceptacji, więc miejsce dostarczenia i treść są pokazywane, zanim cokolwiek zostanie opublikowane. W rutynie podlega zasadom akceptacji agenta i przejrzanemu grantowi rutyny. Niepotwierdzoną wysyłkę trzeba sprawdzić w miejscu dostarczenia przed ponowieniem.

Przed utworzeniem cyklicznego raportu ustal strefę czasową, harmonogram i miejsce dostarczenia, w tym użycie tego samego wątku lub nowego wpisu. Wpisz zweryfikowane identyfikatory bota, kanału i wątku oraz pełne zadanie do promptu rutyny, z końcowym dostarczeniem przez `send_chat_message`; kopia w konsoli trafia do dziennika rutyny.

Nowe rutyny przeglądają dostępną konfigurację agenta przy tworzeniu, w granicach uprawnień twórcy. Późniejszy przyrost źródeł, zmienione powiązania lub skille albo zmieniony prompt wymagają przeglądu dostępu przez właściciela; zmienione instrukcje agenta nie. Brak opcjonalnego konta MCP nie blokuje innej pracy. Wysyłanie nadal podlega zgodom agenta i obowiązkowym zabezpieczeniom; nie obiecuj działania bez nadzoru, jeśli potrzebna jest zgoda. Rzeczywista blokada konfiguracji zapisuje rutynę jako wstrzymaną. Napraw istniejącą rutynę zamiast tworzyć duplikaty lub bez uzgodnienia zmieniać współdzielone powiązania agenta.

Długie zadania strumieniują tekst i rzeczywiste etapy narzędzi. W komunikatorach tekstowych bieżący etap pozostaje widoczny także po zdaniu postępu; ograniczone aktualizacje pokazują upływ czasu i zakończone kroki, bez wymyślonego procentu. Końcowa odpowiedź zastępuje stan tymczasowy. Platformy z natywnym strumieniem zachowują własną oś czasu.

### Reakcje wybierane przez agenta { #agent-chosen-reactions }

Nowe podpięcia botów włączają wszystkie narzędzia obsługiwane przez daną platformę, w tym **Odpowiadaj reakcjami emoji** (React with emoji), jeśli jest dostępne. Istniejące podpięcia zachowują wybrane ustawienia. Reakcjom towarzyszy odpowiedź tekstowa: krótkie potwierdzenie prostej prośby albo pełny raport, gdy jest potrzebny. Bot nie usuwa swojej wiadomości po dodaniu reakcji. Może reagować na kilka wcześniejszych wiadomości odczytanych z historii bieżącego kanału; niepowiązany nadawca nie uzyskuje dostępu do innych kanałów. Nieudane i częściowe reakcje są komunikowane zgodnie z wynikiem narzędzia.

| Platforma | Natywne reakcje przez to połączenie | Limit i zakres |
| --- | --- | --- |
| Mattermost, Slack | Tak | Do ośmiu różnych standardowych nazw emoji; zweryfikowana dostępna wiadomość |
| Discord | Tak | Do ośmiu różnych standardowych nazw emoji; bieżąca dopuszczona wiadomość |
| Telegram | Tak | Jedna reakcja; bieżąca dopuszczona wiadomość; Telegram może ograniczać dostępne emoji |
| iMessage | Tapbacki BlueBubbles | Jeden obsługiwany tapback na bieżącej dopuszczonej wiadomości; wymagane Private API |
| Microsoft Teams | Nie z obecnym poświadczeniem Bot Connector | Reakcje Graph wymagają delegowanych uprawnień użytkownika; uprawnienia aplikacji nie są obsługiwane |
| Twilio SMS, email | Brak natywnego protokołu reakcji w tych adapterach | Emoji można wysłać jako zwykły tekst |

Instalacja Slacka potrzebuje `reactions:read` i `reactions:write`; po zmianie manifestu zainstaluj aplikację ponownie. Narzędzie zgłasza rzeczywisty wynik zamiast zastępować nieobsługiwany wybór. Lista połączeń podaje limit reakcji i zakres odbiorcy dla każdej platformy. Ograniczenie do bieżącej wiadomości w Telegramie, Discordzie i iMessage zapobiega zgadywaniu odbiorcy lub użyciu identyfikatora innej wiadomości.

Email, iMessage i Twilio MMS udostępniają też jawne wysyłanie plików z workspace w bieżącej rozmowie. MMS podlega ustawieniom mediów wdrożenia i limitom załączników Twilio. Wygenerowane wykresy wysyłane emailem są załącznikami graficznymi.


Pole instrukcji kanału wyświetla aktualne wartości domyślne, w tym odniesienia `{{channel_name}}` i `{{channel_members}}`. Zapis edytowanego pełnego promptu ustawia `prompt_replaces_defaults`: zastępuje wskazówki prezentacji bez ich dublowania. Wcześniejsze własne prompty nadal są dopisywane. Wyczyszczenie pola przywraca aktualne instrukcje wdrożenia. Tożsamość, uprawnienia i zaufany kontekst uruchomienia nie podlegają tej edycji. Bot może zareagować na przyjętą bieżącą wiadomość bez korzystania z tożsamości osoby rozliczającej niepowiązanego nadawcę; operacje na innych kanałach nadal wymagają zidentyfikowanego członka i jawnych uprawnień.
