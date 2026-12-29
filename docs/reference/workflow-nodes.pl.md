---
source_sha: "42bef9102348"
---

# Węzły workflow { #workflow-nodes }

Każdy krok, jaki może zawierać workflow: czym się go konfiguruje, co czyta, co
produkuje i co znaczy jego błąd. Paleta w edytorze pokazuje te same węzły z tego
samego rejestru. Dokumentacja pól poniżej jest generowana ze źródła, dlatego
zostaje po angielsku.

Kilka zasad obowiązuje każdy węzeł:

- **Krawędź ustala kolejność, a binding niesie wartość.** Pola wejściowe węzła
  są wiązane z wcześniejszymi wyjściami, z literałem albo z referencją do pliku
  lub tabeli. Zobacz [Konfigurowanie węzła](../workflows.md#configuring-a-node).
- **Ścieżka w głąb wartości o dowolnym kształcie jest sprawdzana, gdy węzeł
  działa.** Ładunek triggera, zmapowany rekord i ustrukturyzowana odpowiedź
  agenta nie mają stałego kształtu, więc binding taki jak `payload.email` jest
  przyjmowany przy publikacji i sprawdzany względem celu, gdy węzeł zostaje
  wysłany. Wartość, która nie pasuje, kończy run błędem `INVALID_BINDING`, a
  handler nigdy jej nie widzi.
- **Zasoby są sprawdzane dwa razy.** Publikacja odrzuca kolekcję, wersję
  agenta, poświadczenie albo odbiorcę, do których autor grafu nie ma dostępu.
  Każdy run sprawdza je ponownie względem własnego principala, bo dostęp może
  zostać odebrany w międzyczasie.
- **Rodzaj efektu i ponowienia** decydują, co silnik może zrobić po błędzie.
  Krok `pure` albo `idempotent` jest ponawiany. Krok, który mógł już zadziałać
  i nie daje żadnej gwarancji, zatrzymuje się dla człowieka. Własna
  [polityka](#error-handling) węzła ustala, jak często jest ponawiany, jak długo
  może trwać wywołanie i dokąd trafia błąd.

## Wyzwalacze { #triggers }

Workflow startuje od jednego wyzwalacza, węzła, od którego zaczyna się jego graf.
Publikacja wersji włącza jej wyzwalacz; zobacz
[Uruchamianie workflow spoza konsoli](../workflows.md#starting-a-workflow-from-outside-the-console).
Każdy wyzwalacz przekazuje kolejnym krokom to, od czego jego powierzchnia uruchomiła
run, zamrożone przy przyjęciu runa i najwyżej `WORKFLOW_RUN_MAX_INPUT_BYTES`. Run
testowy uruchomiony z wejściem innego kształtu kończy wyzwalacz błędem
`TRIGGER_INPUT_INVALID`. Drugi wyzwalacz albo wyzwalacz, od którego graf się nie
zaczyna, jest odrzucany przy publikacji.

### core.input { #core-input }

**API request.** Uruchamiany żądaniem HTTP albo przez WebSocket. Jego id pozostaje `core.input`, więc graf zapisany, zanim Manual i API się rozdzieliły, dalej startuje z API. Przekazuje
grafowi wejście runa jako `payload`, cokolwiek wysłał wywołujący, i nazywa
powierzchnię w `triggered_by`.

::: app.workflows.contracts.io.WorkflowInputPayload

Jego **pola wejścia** robią z wejścia kontrakt. Pole ma nazwę, typ - tekst, lista tekstów, liczba,
liczba całkowita, tak lub nie, data, wybór, plik albo pliki - i to, czy jest wymagane. Bez pól
i schematu run przyjmuje dowolny obiekt JSON. Z polami **Uruchom run** (Start a run) prosi o każde po nazwie, run,
którego wejściu brakuje pola, który wysyła pole złego typu albo niezadeklarowane,
jest odrzucany przed startem błędem `WORKFLOW_RUN_INPUT_INVALID`, a binding do
`payload.<pole>` jest sprawdzany pod kątem typu przy publikacji.

**Lista tekstów** (`string_list`) przyjmuje tablicę ciągów znaków JSON, na przykład
`{"devices": ["leaf-01", "leaf-02"]}`. Wartości skalarne i elementy inne niż ciągi znaków są odrzucane.
API przyjmuje pustą tablicę; wymagane pole musi być obecne i nie może mieć wartości
`null`, a opcjonalne można pominąć lub ustawić na `null`. Kolejne kroki odczytują
`payload.devices` jako tablicę ciągów znaków.

W **Uruchom run**, **Testuj draft** (Test draft) i formularzach publicznych wpisz jeden element w wierszu.
Formularz usuwa białe znaki na końcach każdego wiersza i pomija puste wiersze, zachowując kolejność i duplikaty.
Pusta wymagana lista wymaga elementu; pusta opcjonalna lista jest pomijana. Wartości z API
są zachowywane dokładnie, w tym białe znaki i puste ciągi znaków. Ten sam typ pola
jest dostępny w wyzwalaczach Manual, Form i Called by a workflow.

**Plik** (`file`) i **Pliki** (`files`, do 20) przyjmują pliki, które dostarcza
[zadanie aplikacji](../artifacts.md#app-tasks), albo pliki wgrane przy starcie runa:
**Uruchom run** i **Testuj draft** proszą o nie z dysku, a API przyjmuje je przez
[`POST /api/v1/workflow-runs/with-files`](../api.md#running-a-workflow). Kolejne kroki
czytają każdy jako referencję pliku - `{kind, file_id, content_type, byte_size}` - którą
otwierają kroki plikowe i kroki agenta. Wgrany plik staje się jednym z własnych plików
runa, więc usuwa go retencja runów. Referencja wpisana ręcznie do wejścia jest odrzucana z
`file_not_supplied`, zanim run powstanie. Ponowienie i workflow wywołany przez run dostają
te same pliki. Wyzwalacz Form nie może ich deklarować.

::: app.workflows.contracts.fields.InputField

#### Kontrakty wejścia JSON Schema { #json-schema-input-contracts }

Dla zagnieżdżonego wejścia ustaw `config.input_schema` wyzwalacza na dokument
JSON Schema Draft 2020-12. **Żądanie API** (API request), **Ręcznie** (Manual) i **Wywołany przez workflow** (Called by a workflow)
przyjmują tę alternatywę dla prostych `fields`. Używaj jednego kontraktu naraz:
nie można połączyć schematu z niepustą listą `fields`. Publiczne wyzwalacze
**Formularz** (Form) zachowują kontrakt prostych pól.

Kontrakt obsługuje zagnieżdżone obiekty, tablice obiektów, `enum`, `required`,
długości ciągów znaków (`minLength` i `maxLength`), długości tablic (`minItems` i
`maxItems`) oraz `additionalProperties`. Używaj ponownie definicji przez `$defs`
i lokalne referencje `$ref`. Referencje muszą wskazywać na ten sam dokument;
referencje zewnętrzne są odrzucane i nigdy nie są pobierane. Bezwzględny lub względny
URI jest dozwolony, jeśli wskazuje zasób już zawarty w dokumencie. Kontrakt nie wymaga
modelu Python zdefiniowanego przez użytkownika ani konkretnego frameworka
wywołującego.

Wejście workflow jest zawsze obiektem JSON. Publikacja odrzuca kontrakt, gdy jego
jawne ograniczenia `type`, `const`, `enum`, statyczne lokalne `$ref` lub
`allOf`/`anyOf`/`oneOf` na poziomie głównym dowodzą, że żaden obiekt nie może go
spełnić. To zachowawcze sprawdzenie zgodności, a nie ogólny dowód spełnialności
schematu: ograniczenia z `not`, warunkami lub `$dynamicRef` mogą pozostać
nierozstrzygnięte i są sprawdzane względem rzeczywistego wejścia przy przyjęciu
runu. Podschematy wartości prostych i tablic we właściwościach obiektu nadal są
obsługiwane.

Umieść tę konfigurację w wyzwalaczu, aby przyjmował klienta i co najmniej jedną
pozycję zamówienia:

```json
{
  "input_schema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
      "customer": {
        "type": "object",
        "properties": {
          "name": {"type": "string", "minLength": 1, "maxLength": 120},
          "tier": {"enum": ["standard", "priority"]}
        },
        "required": ["name"],
        "additionalProperties": false
      },
      "items": {
        "type": "array",
        "minItems": 1,
        "maxItems": 100,
        "items": {"$ref": "#/$defs/line"}
      }
    },
    "required": ["customer", "items"],
    "additionalProperties": false,
    "$defs": {
      "line": {
        "type": "object",
        "properties": {
          "sku": {"type": "string", "minLength": 1},
          "quantity": {"type": "integer", "minimum": 1}
        },
        "required": ["sku", "quantity"],
        "additionalProperties": false
      }
    }
  }
}
```

Publikacja zamraża schemat w wersji workflow. Wejście jest sprawdzane względem
kontraktu tej wersji przed przyjęciem runu, także dla wywołań przez API,
WebSocket, MCP i podrzędny workflow; testy używają kontraktu szkicu. Nieprawidłowe
wejście zwraca `WORKFLOW_RUN_INPUT_INVALID` ze ścieżkami pól i komunikatami.
Schemat nie konwertuje wartości ani nie wstawia wartości domyślnych. Bez prostych
pól i schematu, także przy pustym obiekcie schematu, zachowane zostaje dotychczasowe
nietypowane wejście w postaci obiektu JSON.

Surowy schemat może mieć najwyżej 256 KiB przy publikacji. Przed przyjęciem
runu żądanie walidacji zapisane jako JSON, zawierające schemat i wejście, musi
mieścić się w 1 MiB. Walidacja działa w izolowanym procesie z limitem dwóch
sekund, wliczając start procesu. Każda pętla zdarzeń API lub workera dopuszcza
najwyżej dwie równoczesne walidacje; gdy oba miejsca są zajęte, przyjęcie runu
jest od razu odrzucane z `429`. Dotychczasowe kontrakty prostych pól nadal są
sprawdzane bez osobnego procesu.

Linux wymusza dodatkowo limit przestrzeni adresowej 256 MiB i limit CPU.
Przy natywnym uruchomieniu na macOS pozostają limity CPU i czasu, ale bez limitu
przestrzeni adresowej, ponieważ Darwin nie obsługuje `RLIMIT_AS`.

Przekroczenie czasu lub limitu rozmiaru protokołu albo wyczerpanie pamięci
walidatora odrzuca przyjęcie runu z `422 WORKFLOW_RUN_INPUT_INVALID`, wskazując `input` w `error.details.fields`
i `validation_limit` jako `type` problemu w dotychczasowym formacie. Błąd startu
walidatora, nieprawidłowe zakończenie procesu (także przez limit zasobów systemu
operacyjnego) lub nieprawidłowa odpowiedź zwraca
`503 WORKFLOW_INPUT_VALIDATION_UNAVAILABLE`. Żadna z tych odmów nie tworzy runu.
Diagnostyka ma limit 50 wpisów i 4 KiB JSON w UTF-8. Po osiągnięciu dowolnego
limitu ostatni wpis podsumowuje ucięcie listy. Diagnostyka nigdy nie cytuje przesłanych
wartości.

Schematy lub wyrażenia regularne przekraczające limity zagnieżdżenia albo
powtórzeń walidatora są odrzucane przy publikacji zamiast powodować błąd serwera.

Wywołujący może sprawdzić efektywny kontrakt przed wykonaniem przez
[API schematu wejścia workflow](../api.md#running-a-workflow) lub
[odkrywanie MCP](../mcp.md#workflow-and-table-tools). Istniejące kontrakty prostych
pól są również udostępniane jako JSON Schema.

Odkrywanie przez HTTP udostępnia tylko pierwsze wejście **Wywołany przez workflow**, z wejściem domyślnym na początku, ponieważ wywołania podrzędnego workflow nie pozwalają wybrać innego wejścia. Odkrywanie przez platformowy MCP udostępnia tylko wejścia Manual/API obsługiwane przez jego narzędzie uruchamiania.

Samodzielne gałęzie `then`/`else` oraz gałęzie wykluczone przez literalny warunek
logiczny `if` są sprawdzane pod kątem bezpieczeństwa referencji, ale nie tworzą
krawędzi rekurencji wykonywanej przy walidacji.

Kontrakty używające `$dynamicRef` mają podczas kontroli publikacji limit
2048 kontekstów resolvera i 64 różnych zasobów w zakresie dynamicznym.
Przekroczenie dowolnego limitu powoduje jawną odmowę przyjęcia konfiguracji.

### trigger.manual { #trigger-manual }

**Manual.** Uruchamia go osoba - **Testuj draft** w edytorze albo **Uruchom run** na stronie
runów. Przekazuje grafowi to samo, co **Żądanie API**, i przyjmuje te same pola
wejścia lub kontrakt JSON Schema. Edytor prosi o wejście przed startem runa.

### trigger.chat { #trigger-chat }

**Chat message.** Uruchamiany wiadomością na czacie, gdy ten workflow wybrano do
odpowiedzi. Tekst jego `core.output` trafia z powrotem do tej rozmowy.

::: app.workflows.nodes._triggers.ChatTriggerOutput

### trigger.webhook { #trigger-webhook }

**Webhook.** Uruchamiany podpisanym dostarczeniem na własny adres workflow, który
pierwsza publikacja węzła tworzy razem z sekretem do podpisu.

Przed publikacją **Nasłuchuj testowego wywołania** (Listen for test event) w panelu Output wyzwalacza otwiera
testowy URL dla szkicu na dwie minuty. Jedno wysłane na niego wywołanie, obiekt
JSON, zostaje przypięte jako wynik wyzwalacza, więc każdy kolejny krok da się
przetestować na prawdziwym dostarczeniu. Testowy URL nie sprawdza podpisu i nigdy
nie uruchamia runu.

::: app.workflows.nodes._triggers.WebhookTriggerOutput

### trigger.schedule { #trigger-schedule }

**Schedule.** Uruchamiany według zegara, w strefie czasowej workflow i najczęściej raz na
minutę.

::: app.workflows.nodes._triggers.ScheduleTriggerConfig

::: app.workflows.nodes._triggers.ScheduleTriggerOutput

### trigger.table_record { #trigger-table-record }

**Table record.** Uruchamiany dodaniem, zmianą lub usunięciem rekordu jego tabeli -
tym, co wymienia `events` - gdy rekord pasuje do każdego filtra. Zmiana uruchamia go
tylko wtedy, gdy zmieniła się kolumna wybrana dla tabeli, o ile kolumny są wybrane.
Publikacja wymaga dostępu do odczytu tabeli.

::: app.workflows.nodes._triggers.TableRecordTriggerConfig

::: app.workflows.nodes._triggers.TableRecordTriggerOutput

### trigger.workflow_call { #trigger-workflow-call }

**Called by a workflow.** Uruchamiany przez krok `workflow.run` innego workflow,
z deklarowanym kontraktem wejścia - prostymi polami lub JSON Schema, jak w
**Ręcznie** - i nigdy ręcznie ani przez API. Wejście wywołującego jest sprawdzane
względem tego kontraktu przed startem runa.

### trigger.form { #trigger-form }

**Form.** Startuje, gdy ktoś wypełni publiczną stronę workflow pod linkiem, który
tworzy pierwsza publikacja węzła. Strona pokazuje tytuł, opis i jedno pole na każde
pole - te same pola co **Ręcznie** - a zgłoszenie, które do nich pasuje, uruchamia run
jako członek, który go opublikował. `triggered_by` to `form`.

::: app.workflows.nodes.trigger_form._handler.FormTriggerConfig

### trigger.github { #trigger-github }

**GitHub.** Startuje od dostawy podpisanej przez GitHub dla repozytorium, jednego ze
zdarzeń i - jeśli węzeł je wymienia - jednej z akcji, które wskazuje węzeł. Publikacja
rejestruje hook przez podłączone konto GitHub organizacji, gdy może, albo raz pokazuje
sekret do wklejenia. `triggered_by` to `github`.

::: app.workflows.nodes.trigger_github._handler.GithubTriggerConfig

::: app.workflows.nodes._triggers.GithubTriggerOutput

### trigger.gmail { #trigger-gmail }

**Gmail.** Startuje od nowej wiadomości w podłączonej skrzynce Gmail organizacji,
pasującej do wszystkich ustawionych filtrów, czytanej w odstępie **Sprawdzaj nowe wiadomości co** (Check for new mail every) skrzynki (domyślnie minuta). Publikacja jest
odrzucana, dopóki skrzynka nie jest podłączona. `triggered_by` to `gmail`. **Nadawca zawiera** (Sender contains) dopasowuje adres nadawcy, nie nazwę
wyświetlaną: `@acme.com` to dokładnie ta domena, bez poddomen. Gdy jest ustawiony,
wiadomość musi też przejść sprawdzenie uwierzytelnienia nadawcy (DMARC albo podpis
DKIM domeny nadawcy). Wiadomości z etykietą `SENT`, `DRAFT`, `SPAM` lub `TRASH` są
pomijane, chyba że **Etykieta** (Label) je wskazuje.

Wyjście niesie wątek - `thread_id`, `rfc_message_id`, `in_reply_to`, `references`,
`received_at` - oraz treść `html`, czytaną do 20 000 znaków. Pola nagłówkowe pisze
nadawca, więc wiążą odpowiedź z wątkiem, ale nic nie dowodzą o tym, kto wysłał
wiadomość.

Run uruchomiony przez skrzynkę zapisuje załączniki wiadomości jako pliki runa, ale tylko
gdy workflow je czyta: graf, który nie wiąże ani `attachments` triggera, ani całego jego
wyjścia, zostawia każdy załącznik jako `not_fetched`. Każdy zapisany plik wlicza się do
limitu plików organizacji, a do triggera bez **Nadawca zawiera** może napisać każdy, więc
wiąż `attachments` tylko wtedy, gdy krok potrzebuje plików.

Skrzynka podaje najwyżej 20 na wiadomość, a brane jest pod uwagę tylko pierwsze 10 z
wymienionych, do 25 MiB łącznie, każdy w limicie rozmiaru uploadu czatu, na liście
dozwolonych typów plików i w limicie miejsca organizacji. Pominięty załącznik
zostaje w `attachments` z polem `reason`: `too_many`, `too_large`,
`type_not_allowed`, `quota`, `unreadable` lub `not_fetched`. Run, którego skrzynka
nie uruchomiła - testowy - niczego nie czyta, więc każdy załącznik jest
`not_fetched`.

`unreadable` oznacza odpowiedź 400, 401, 403 lub 404 dla załącznika albo grant
skrzynki, który jest brakujący, wyłączony lub nie da się go odnowić. Każda inna
awaria dostawcy kończy krok błędem `MAIL_ATTACHMENT_UNREACHABLE`, który jest
ponawiany. Oba wyzwalacze poczty przyjmują dane z zewnątrz.

::: app.workflows.nodes.trigger_gmail._handler.GmailTriggerConfig

::: app.workflows.nodes._triggers.EmailTriggerOutput

::: app.workflows.nodes._triggers.MailAttachment

### trigger.outlook { #trigger-outlook }

**Outlook.** Startuje od nowej wiadomości w folderze podłączonej skrzynki Microsoft
365 organizacji, pasującej do wszystkich ustawionych filtrów, czytanej w odstępie **Sprawdzaj nowe wiadomości co** skrzynki (domyślnie minuta). Publikacja jest odrzucana, dopóki skrzynka nie jest podłączona.
`triggered_by` to `outlook`. Microsoft Graph jest czytany folder po folderze, więc
**Folder** i **Skrzynka współdzielona** (Shared mailbox) są miejscem, w którym poller szuka, a zarazem
filtrem, a pierwszy odczyt folderu zaczyna się od chwili opublikowania lub ostatniego włączenia workflow. Wskazanie skrzynki
współdzielonej, którą otwiera grant Microsoft organizacji, wymaga uprawnienia do
zarządzania połączeniami, tak jak w triggerach agentów Outlook; wymaga go każda publikacja, która ją wskazuje, bo osoba publikująca staje się
członkiem, jako który skrzynka jest czytana, a wiadomość do workflow, którego
publikujący już go nie ma, nie uruchamia runa.
**Nadawca zawiera** dopasowuje adres nadawcy, jak w Gmailu, i wymaga poczty,
którą uwierzytelniła domena nadawcy albo która przyszła z wnętrza tenanta. Folder
lub skrzynka współdzielona, które według Outlooka nie dają się odczytać,
wyłączają workflow, z `mailbox_folder_unreadable` w dzienniku audytu. Zapisana konfiguracja,
która przestała przechodzić walidację, jest pomijana przez poller. Załączniki są
zapisywane jak w [trigger.gmail](#trigger-gmail), a `labels` zawiera kategorie
wiadomości. Jej wyjście jest takie samo jak [trigger.gmail](#trigger-gmail).

::: app.workflows.nodes.trigger_outlook._handler.OutlookTriggerConfig

### trigger.channel_message { #trigger-channel-message }

**Channel message.** Startuje od wiadomości do jednego z botów organizacji na
Slacku, Mattermost lub Telegramie, na którą bot odpowiedziałby własnym agentem i
która pasuje do filtra węzła. Publikacja wymaga `channels:manage`, sprawdzanego
ponownie przy każdej wiadomości, a wiadomości
jednego bota uruchamiają najwyżej jeden workflow. `triggered_by` to `channel_message`.
Bot Teams jest odrzucany przy publikacji i w przebiegu testowym; nasłuch Teams opublikowany
wcześniej oddaje swoje wiadomości agentowi bota.

::: app.workflows.nodes.trigger_channel_message._handler.ChannelMessageTriggerConfig
    options:
      show_bases: false

::: app.workflows.nodes._triggers.ChannelMessageTriggerOutput

### trigger.workflow_failed { #trigger-workflow-failed }

**On failure of a workflow.** Uruchamiany raz dla każdego nieudanego prawdziwego
przebiegu workflow, którego ustawienia wskazują ten jako workflow błędów, jako
członek, który go wybrał. Przebieg uruchomiony tym wyzwalaczem sam nigdy nie
uruchamia workflow błędów.

::: app.workflows.nodes._triggers.WorkflowFailedTriggerOutput

## core.output { #core-output }

To, czym workflow odpowiada. Jego zbindowane pola stają się `output` runa, który
zwraca API i dostarcza wywołująca powierzchnia. Ma te same pola co wyjście
`agent.run`, więc odpowiedź agenta binduje się wprost. Wyjście bez żadnego
bindingu to pusta odpowiedź. Run odpowiada raz, więc publikacja odrzuca graf z dwoma
takimi krokami, które mogą oba działać w jednym runie.

::: app.workflows.contracts.io.WorkflowOutputPayload

## webhook.respond { #webhook-respond }

**Respond to webhook.** Odpowiada na dostarczenie, które uruchomiło run, statusem
(od 200 do 599), nagłówkami i JSON-owym `body` powiązanym z wcześniejszego kroku.
Dostarczenie do grafu z tym krokiem czeka na niego zamiast dostać `202`, najwyżej
przez `WORKFLOW_WEBHOOK_RESPONSE_TIMEOUT_SECONDS`. Odpowiedzią jest pierwszy
ukończony krok respond, ponowienie tego samego dostarczenia dostaje ją jeszcze
raz, a run toczy się dalej. Run, który kończy się bez dojścia do kroku, odpowiada
`202`, jeśli się powiódł, i `500`, jeśli nie. Publikacja odrzuca graf
z dwoma takimi krokami, które mogą oba działać w jednym runie. Nagłówki należące do własnej
odpowiedzi API są odrzucane przy publikacji: ramkowanie, `Content-Type`,
`Set-Cookie` oraz nagłówki CORS i polityk przeglądarki.

::: app.workflows.nodes.webhook_respond.WebhookRespondConfig

## data.map { #data-map }

Wyrażenia obsługują działania na liczbach `+`, `-`, `*`, `/` i `%` oraz wycinki list, np.
`source[1:]`. Map udostępnia `source`, If i Switch udostępniają `value`, a Filter i Edit
fields udostępniają `item` oraz `index`. W tych krokach `@` na najwyższym poziomie oznacza
obiekt opakowujący. Aby sprawdzić, czy lista ma wyniki, użyj `length(value) > 0`. W
powiązaniu z wyjściem kroku `expression` działa na wartości wybranej przez `field_path`.

Buduje mały, typowany rekord z wcześniejszych wyjść. Każde mapowanie czyta jedną
wartość wyrażeniem JMESPath i zamienia ją na `string`, `number`, `integer`,
`boolean`, `json`, `file_ref` albo `table_ref`. Wartość, której nie da się
zamienić, kończy się błędem `MAPPING_COERCION_FAILED` z nazwą pola.

::: app.workflows.nodes.data_map._handler.DataMapConfig

::: app.workflows.nodes.data_map._handler.FieldMapping

## data.value { #data-value }

**Dane** (Data) przechowuje jedną wartość dla kolejnych kroków: obiekt, listę albo
pojedynczą liczbę, tekst lub wartość logiczną. Wpisz ją jako JSON albo podepnij
w całości pod wynik wcześniejszego kroku. Krok przekazuje ją bez zmian jako
`value`, a kolejny krok podpina całą wartość albo ścieżkę w niej, na przykład
`value.customer.email`.

Wartość jest ustawiana raz na run i nigdy nie jest nadpisywana. Wynik kroku jest
ustalony w chwili jego zakończenia, więc żaden kolejny krok nie może go zmienić:
Data to nazwana stała, a nie zmienna. Aby zmienić wartość, dodaj krok, który
zbuduje z niej nową. Aby zebrać wartości z elementów pętli, użyj `loop.yield`.
Testowy run kroku Data bez wartości kończy się błędem `DATA_NOT_SET`.

## data.filter i data.combine { #data-filter-and-data-combine }

**Filtruj listę** (Filter a list) zostawia te elementy powiązanej listy, dla których spełniony jest
warunek JMESPath nad `item` i `index`, i mówi, ile odrzucił. **Połącz listy** (Combine lists) tworzy
jedną listę z `first` i `second`: `append` stawia jedną po drugiej, `by_position`
łączy obiekty na tej samej pozycji, a `by_key` dołącza do każdego obiektu pierwszej
obiekt drugiej o tym samym `key`. Gdy oba mają pole, wygrywa druga; łączenie element
po elemencie wymaga obiektów, inaczej kończy się `COMBINE_NEEDS_OBJECTS`.

::: app.workflows.nodes.data_filter._handler.DataFilterConfig

::: app.workflows.nodes.data_combine._handler.DataCombineConfig

## text.compare { #text-compare }

**Porównaj teksty** (Compare texts) ocenia, jak bardzo podobne są dwa teksty, `a` i `b`: 1, gdy są takie
same po pominięciu ignorowanych różnic, 0, gdy nie mają nic wspólnego. Nie wywołuje
modelu i nic nie kosztuje, a te same dwa teksty zawsze dają te same liczby (wyniki
są zaokrąglane do sześciu miejsc). **Metoda** określa, co jest liczone:

- `char_ratio` (domyślna) to udział znaków, których edytor nie musiałby ruszać,
  liczony z dokładnej odległości edycyjnej po znakach.
- `token_f1` to udział słów wspólnych dla obu tekstów, bez względu na kolejność.
- `line_diff` to udział linii, które się nie zmieniły.

Złożone i rozłożone akcenty nigdy nie są edycją, podobnie jak zakończenia linii.
Resztę ustawia krok. **Ignore whitespace** jest domyślnie włączone: zwija odstępy
w obrębie linii, przycina każdą linię i usuwa puste linie. Podziały linii nadal się
liczą, więc miejsca końca linii ignoruje tylko `token_f1`, który liczy słowa.
**Ignore case** i **Ignore punctuation** są domyślnie wyłączone. Słowa w `token_f1`
to ciągi liter, cyfr i podkreślników: dzieli na apostrofach i nie dzieli na słowa
tekstu pisanego bez spacji.

**Pomiń cytowaną pocztę i podpisy** (Leave out quoted mail and signatures) pomija każdą linię, której pierwszy
niebiały znak to `>` (także cytaty z wcięciem), wiersz z atrybucją nad cytatem oraz
wszystko po separatorze podpisu `-- ` lub samym `--` albo po linii
`----- Original Message -----`. To heurystyka dla poczty w czystym tekście: nie
wykrywa cytatów HTML, odpowiedzi, w której cytat nie jest oznaczony `>`, atrybucji
zawiniętej na dwie linie (zostaje) ani podpisu bez separatora.

Każdy tekst ma co najwyżej 100 000 znaków, liczonych przed jakąkolwiek normalizacją;
ocena dwóch takich tekstów trwa kilka sekund. Dłuższy tekst kończy run błędem
`INVALID_BINDING` jeszcze przed uruchomieniem kroku, więc `error.handle` nie może go
przekierować. Krok, w którym nic nie jest powiązane z `a` i `b`, kończy się błędem
`TEXT_COMPARE_NOT_CONFIGURED`; gdy jeden jest powiązany, a drugi nie, run kończy się
błędem `INVALID_BINDING`. Puste teksty są dozwolone: dwa puste dają wynik 1, jeden
pusty daje 0. Paleta rysuje krok z ikoną różnic, wśród kroków danych.

::: app.workflows.nodes.text_compare._handler.TextCompareConfig

::: app.workflows.nodes.text_compare._handler.TextCompareOutput

## html.parse { #html-parse }

Od wersji 1.72.0 selektory dokumentu i zbieranie linków pomijają nieaktywną zawartość `<template>`. Wybranie samego elementu `template` nadal zwraca jego HTML i tekst. Soup Sieve 4 dostosowuje też selektory stanu formularzy do zachowania przeglądarek; przy aktualizacji sprawdź workflowy zależne od poprzednich reguł dopasowania. Dopasowanie korzysta z pamięci podręcznej; limity czasu i pamięci procesu czytnika pozostają w mocy.

**Parsuj HTML** (Parse HTML) zamienia HTML na jego tekst, linki i elementy wybrane selektorem CSS.
Służy do HTML-a, który spotyka przepływ: treści maila, body z `http.request`,
strony zapisanej przez `http.download`. `text.extract` czyta dokumenty, nie
znaczniki - oddałby tagi jako tekst. Powiąż albo `html` (najwyżej 2 000 000 znaków),
albo `file` (najwyżej 5 000 000 bajtów, sprawdzane przed odczytem pliku), nie oba
naraz. Plik jest dekodowany ze znacznika kolejności bajtów, z `<meta charset>` lub z
samych bajtów, w razie potrzeby stratnie, a jego zadeklarowany typ nie jest
sprawdzany: PDF czyta się jako zniekształcony tekst i nie jest odrzucany. Znak NUL
czyta się jako U+FFFD.

Krok ma trzy wyjścia, każde ograniczone:

- `text` to czytelny tekst jako Markdown, obcięty na **Maks. znaków tekstu** (Most characters of text)
  (domyślnie 100 000; `text_truncated` mówi, że go obcięto). Nagłówki, listy i kod
  zostają; skrypty, style, menu (`nav`), stopki i `<head>` nie. Tak samo czyta
  stronę konektor webowy kolekcji wiedzy. `title` to `<title>` strony, obcięty do
  500 znaków, albo `null`, gdy go nie ma (także pusty `<title>`).
- `links` zawiera każde `a[href]` raz, w kolejności dokumentu, z tekstem jego
  pierwszej kotwicy (obciętym do 500 znaków). Link jest rozwiązywany względem
  **Adres bazowy** (Base address), gdy jest ustawiony, a bez niego zostaje tak, jak napisano. Linki
  do adresów `javascript:`, `vbscript:` i `data:` są pomijane, żeby kolejny krok,
  który żąda każdego linku, nigdy nie dostał skryptu; pomijany jest też `href`
  dłuższy niż 2048 znaków i taki, którego nie da się odczytać jako adresu.
  Krok zachowuje najwyżej 500 linków i sprawdza pierwsze 5000 kotwic;
  `links_truncated` mówi, że strona miała więcej.
- `matches` zawiera elementy wybrane przez **Selektor CSS** (CSS selector), w kolejności
  dokumentu, najwyżej **Maks. dopasowań** (Most matches, domyślnie 20, do 200); `match_count` mówi,
  ile wybrał selektor przed obcięciem. Każde dopasowanie ma `text` i zewnętrzny
  `html` (oba obcięte do 10 000 znaków) oraz pierwszych 50 `attributes`, przy czym
  atrybut wielowartościowy, np. `class`, jest łączony spacjami, a każda wartość
  obcięta do 2000 znaków. Bez selektora nie ma dopasowań. Selektor, który nie jest
  poprawnym CSS-em, jest odrzucany przy publikacji z podaniem pola.

Nic nie jest pobierane i nic się nie uruchamia. Nie jest żądany żaden obraz, arkusz
stylów, **Adres bazowy** ani link, skrypt jest tylko tekstem, a parser pochodzi z
biblioteki standardowej - to nie parser XML, więc żadna encja spoza strony nie jest
rozwijana.

Parsowanie działa w procesie potomnym z 20 sekundami czasu zegarowego, limitem CPU i
limitem pamięci, bo selektor taki jak `p div div` na głęboko zagnieżdżonym znaczniku
może trwać minuty. Po 20 sekundach proces jest zabijany, a krok kończy się błędem
`HTML_TOO_COMPLEX`, bez ponawiania. Praca na każdą kotwicę i każde dopasowanie jest
również ograniczona, więc jedna strona nie spowolni kroku ani nie rozdmie jego
wyjścia.

| Co się stało | Wynik |
|---|---|
| Brak ustawień lub wejścia | `HTML_PARSE_NOT_CONFIGURED` |
| `html` ponad 2 000 000 znaków albo powiązane naraz `html` i `file` | `INVALID_BINDING`, jeszcze przed uruchomieniem kroku |
| Plik nie istnieje albo ma ponad 5 000 000 bajtów | `FILE_NOT_FOUND`, `FILE_TOO_LARGE` |
| Żaden dekoder nie czyta bajtów albo proces czytający pada | `HTML_NOT_READABLE`, szczegół `reason` mówi który przypadek |
| Strona zajmuje ponad 20 sekund | `HTML_TOO_COMPLEX` |

`INVALID_BINDING` kończy run, zanim krok się uruchomi, więc `error.handle` nie może
go przekierować; za duży plik to `FILE_TOO_LARGE`, którym krok kończy się błędem i
który da się przekierować.
Paleta rysuje krok z ikoną kodu, wśród kroków danych.

::: app.workflows.nodes.html_parse._handler.HtmlParseConfig

::: app.workflows.nodes.html_parse._handler.HtmlParseOutput

## Transform { #transform }

Kroki **Przekształcenia** (Transform) przekształcają listę obiektów bez kroku z kodem. Każdy przyjmuje
`items`, listę powiązaną z wcześniejszego kroku, a większość przekazuje dalej
`items`, więc da się je łączyć w łańcuch.

| Krok | Robi |
|---|---|
| `transform.edit_fields` | Ustawia pola z wyrażeń JMESPath nad każdym `item`, usuwa pola albo zostawia tylko ustawione |
| `transform.sort` | Sortuje po kolejnych polach, rosnąco lub malejąco |
| `transform.limit` | Zostawia pierwsze albo ostatnie elementy |
| `transform.remove_duplicates` | Zostawia pierwszy z każdej grupy elementów równych na wskazanych polach albo w całości |
| `transform.aggregate` | Zbiera wartości każdego pola ze wszystkich elementów w jedną listę na pole, jako `values` |
| `transform.split_out` | Zamienia listę wewnątrz każdego elementu w osobne elementy |
| `transform.summarize` | Liczy, sumuje, uśrednia, znajduje najmniejszą lub największą albo liczy różne wartości, w grupach |
| `transform.date_time` | Teraz albo powiązana `value` przesunięta o wartość, zapisana w strefie czasowej - workflow, chyba że krok wskazuje własną |
| `transform.crypto` | Liczy skrót lub koduje base64 powiązany `text` albo tworzy UUID lub losowy hex |

Pole to ścieżka z kropkami, `customer.email`, a element bez niego nigdy nie jest
błędem. Sort stawia go na końcu, Remove duplicates traktuje „brak” jako osobną
wartość, Aggregate i Summarize go pomijają, Split out zostawia element bez zmian, a
Edit fields ustawia `null`, gdy wyrażenie nic nie znajdzie. Crypto nie służy do
sekretów: nic w nim nie używa klucza.

Połączone w łańcuch odpowiadają na częste pytania bez kroku z kodem:

- **Najlepsze leady, każdy raz** - **Usuń duplikaty** (Remove duplicates) po `email`, **Sortuj** (Sort) po
  `score` malejąco, **Limit** do 10, potem **Edytuj pola** (Edit fields) zostawiające tylko `name`
  i `score`, gotowe do wiadomości.
- **Sumy według regionu** - **Rozbij na elementy** (Split out) `lines`, aby każda pozycja zamówienia była
  elementem, potem **Podsumuj** (Summarize) z `sum` pola `amount` grupowane po `region`: jeden
  element na region z `sum_amount`.
- **Jedna lista adresów** - **Agreguj** (Aggregate) `email` przekazuje `values.email`, wszystkie
  adresy na jednej liście, dla każdego ustawienia, które przyjmuje listę.

Każdy krok czyta `items` z poprzedniego. `tests/integration/test_workflow_transform_composed.py`
uruchamia dwa pierwsze dokładnie tak.

::: app.workflows.nodes.transform._handler.EditFieldsConfig

::: app.workflows.nodes.transform._handler.SummarizeConfig

::: app.workflows.nodes.transform._handler.DateTimeConfig

## logic.if i logic.merge { #logic-if-and-logic-merge }

`logic.if` wylicza warunek JMESPath na zbindowanej wartości `value` i prowadzi
dalej portem `true` albo `false`. Każdy węzeł na nieobranej gałęzi zostaje
zapisany jako `skipped`. `value` musi być zbindowane: publikacja i przebieg
testowy wersji roboczej odrzucają krok bez niego; wersja opublikowana wcześniej
działa dalej i czyta null.

`logic.merge` łączy gałęzie z powrotem. Domyślnie czeka na **gałąź, która się
wykonała**: działa, gdy ta gałąź do niego dotrze, i przekazuje jej wyjście dalej
jako `value`. Publikacja sprawdza, czy to bezpieczne, i odrzuca merge, którego
wejścia mogą działać w tym samym runie. Nie mogą tego wejścia wychodzące z jednego
kroku różnymi portami, jeśli ten krok w każdym przebiegu wybiera dokładnie jeden
port - If, Switch, decyzja, `ai.classify`, sprawdzenie tabeli, zatwierdzenie albo
krok kierujący swoje błędy. Nie mogą też gałęzie różnych takich kroków, które się
wzajemnie wykluczają, na przykład zagnieżdżony If ze wspólnym else.

Merge może przyjąć dwa lub więcej portów tego kroku bezpośrednio, bez kroku
pomiędzy, na przykład `needs_reply` i `unsure` z `ai.classify`: uruchamia się raz,
dla portu, który krok wybrał. Dwie krawędzie z tego samego portu nadal są
odrzucane.

Gałęzie działające obok siebie, takie jak odnogi [Split](#logic-split), wymagają
ustawienia **Czekaj na** (Wait for) na **Wszystkie gałęzie** (All branches, `wait_for: all`). Merge uruchamia się
wtedy, gdy każde wejście się zakończy, i przekazuje wyjście każdej gałęzi w
`branches`, obiekcie według nazw gałęzi, zamiast w `value`. Nazwę gałęzi daje wpis
w `branch_keys`: edytor uzupełnia go dla każdego połączenia, nazwą kroku albo
gałęzi Split, a krok dalej czyta `branches.<nazwa>`. Publikacja odrzuca nazwę,
której nic nie ma, oraz dwie gałęzie o tej samej nazwie.

Publikacja odrzuca też **Wszystkie gałęzie**, gdy jakieś wejście nie ma pewności
dotarcia, ilekroć merge działa - z jego nazwą - oraz gdy może działać tylko jedno
wejście, bo wtedy potrzebne jest **Gałąź, która się wykonała** (The branch that ran). `branches` jest
przechowywane jak wynik każdego kroku: wynik ponad limit inline kończy krok błędem
`NODE_OUTPUT_TOO_LARGE`, więc pliki przekazuj dalej jako referencje.

Starszy zapisany graf, który czeka na wszystkie gałęzie, a dociera do niego tylko
część z nich, kończy run błędem `JOIN_INCOMPLETE` ze wskazaniem merge'a. Publikacja
takiego grafu jest odrzucana; kod zostaje jako zabezpieczenie. `wait_for` i
`branch_keys` mają wartości domyślne, więc merge zapisany bez konfiguracji nadal
czeka na gałąź, która się wykonała.

Każdy krok z kilkoma krawędziami wejściowymi jest złączeniem (join) i nie potrzebuje
merge'a. Uruchamia się, gdy każdy krok prowadzący do niego się zakończy, o ile
choć jedna krawędź jest aktywna, a pomijany jest, gdy żadna nie jest. Jest też
pomijany, gdy źródło zawiodło bez ścieżki błędu: ta porażka należy już do runa.
Bindingi złączenia mogą czytać tylko kroki, które na pewno wykonały się wcześniej,
więc złączenie może czytać każdą odnogę grupy równoległej, ale nie jedną gałąź If.

Reguła, kategoria, gałąź albo wybór, któremu nadasz nazwę, staje się portem
wyjściowym, więc nie może powtarzać portu, który krok już ma: `in`, `otherwise`,
`other`, `default`, `approved` i `rejected` w krokach, które je mają, `unsure` w
klasyfikatorze z minimalną pewnością oraz `error` w kroku, który kieruje swoje
błędy. Edytor oznacza taką nazwę, a publikacja ją odrzuca, wskazując, która nazwa
koliduje i że trzeba ją zmienić.

Wyrażenia mogą wybierać, filtrować i porównywać oraz wywoływać stały zestaw
czystych funkcji: `abs`, `avg`, `ceil`, `contains`, `ends_with`, `floor`,
`join`, `keys`, `length`, `max`, `merge`, `min`, `not_null`, `reverse`, `sort`,
`starts_with`, `sum`, `to_array`, `to_number`, `to_string`, `type` i `values`.
Null, `false` oraz pusty napis, lista albo obiekt są fałszem, a wszystko inne
prawdą, także `0`. Wyrażenia, które się nie parsuje albo które wywołuje coś
innego, nie da się opublikować.

::: app.workflows.nodes.logic_if._handler.LogicIfConfig

::: app.workflows.nodes.logic_merge._handler.LogicMergeConfig

::: app.workflows.nodes.logic_merge._handler.MergeBranchKey

::: app.workflows.nodes.logic_merge._handler.LogicMergeOutput

## logic.split { #logic-split }

**Split.** Kieruje przebieg każdą ze swoich gałęzi naraz. Każda gałąź ma nazwę,
będącą jej portem wyjściowym, a gałęzi jest od dwóch do dwudziestu. Nic nie jest
wybierane i żaden warunek nie jest czytany: każda gałąź jest zawsze obierana, a
kroki po nich działają obok siebie. Krok nie przekazuje niczego dalej, więc krok w
gałęzi binduje się do tego, co działo się przed Split. Nazwa gałęzi nie może być
`in` ani powtarzać nazwy, którą krok już ma.

Split nie może kierować swoich błędów, bo Split, który zawiódł, nie uruchomił
żadnej gałęzi: publikacja odrzuca na nim `on_error: route`, a kroki każdej gałęzi
kierują własne. Gałęzie spotykają się znów w
[`logic.merge`](#logic-if-and-logic-merge), który czeka na wszystkie, albo w
dowolnym kroku mającym je jako wejścia. Także każdy inny krok może wysłać jeden
port do kilku kroków, które działają naraz tak samo; Split nadaje gałęziom nazwy i
trzyma je na widoku.

::: app.workflows.nodes.logic_split._handler.LogicSplitConfig

## logic.switch { #logic-switch }

**Switch.** Kieruje przebieg pierwszą z wielu gałęzi, której reguła jest spełniona.
Każda reguła ma nazwę, będącą portem jej gałęzi, i warunek JMESPath nad powiązaną
`value`, sprawdzane po kolei; `otherwise` przejmuje przebieg, gdy żadna nie jest
spełniona. `value` musi być zbindowane: publikacja i przebieg testowy wersji
roboczej odrzucają krok bez niego; wersja opublikowana wcześniej działa dalej i
czyta null. Gałęzie łączą się w `logic.merge` czekającym na gałąź, która się wykonała;
publikacja go przyjmuje, bo zawsze biegnie dokładnie jedna. Reguła, która zawodzi na swoich danych, kończy krok błędem
`CONDITION_FAILED` i wskazuje regułę.

::: app.workflows.nodes.logic_switch._handler.LogicSwitchConfig

::: app.workflows.nodes.logic_switch._handler.LogicSwitchOutput

## knowledge.search { #knowledge-search }

Przeszukuje kolekcje wiedzy według zbindowanego `query` i zwraca fragmenty jako
typowane źródła, od najlepszego. Pusty wynik to udane wyszukiwanie. Kolekcja,
której już nie ma albo której principal runa nie może już czytać, kończy krok
błędem `COLLECTION_NOT_ACCESSIBLE`. Krok nigdy nie przeszukuje mniej kolekcji,
niż wskazuje graf.

Kolekcje o tej samej nazwie kolekcji są przeszukiwane razem, każda w obrębie
własnej bazy. Kolekcji, która dzieli nazwę z inną o innym zakresie - kolekcją
całego wdrożenia i kolekcją organizacji - nie da się tak przeszukać, więc
publikacja odrzuca krok, a run kończy go błędem `COLLECTIONS_SHARE_STORAGE`.
Przeszukaj je w osobnych krokach.

Dokument przechowywany w kilku [wydaniach](../file-processing.md#editions-of-one-document) jest przeszukiwany w bieżącym, a `older_editions` w wyniku wymienia pozostałe. Powiąż opcjonalne `document`, aby przeszukać jeden dokument według nazwy lub jej części, i `edition`, aby wybrać inne jego wydanie; pusta wartość liczy się jak brak. Nazwa pasująca do kilku dokumentów kończy krok błędem `DOCUMENT_AMBIGUOUS`, a niepasująca do żadnego lub brakujące wydanie - `DOCUMENT_NOT_FOUND`. Żaden nie jest ponawiany, a `details.names` podaje nazwy, które zadziałają.

::: app.workflows.nodes.knowledge_search._handler.KnowledgeSearchConfig

::: app.workflows.contracts.io.SourceRef

## knowledge.add { #knowledge-add }

Dodaje zbindowany tekst z `title` albo plik runu do jednej do pięciu kolekcji
wiedzy, tym samym uploadem co strona kolekcji: z jej własnymi ustawieniami
parsowania i dzielenia na fragmenty, sprawdzeniem budżetu organizacji i ingestią
kolejkowaną, a nie oczekiwaną. Tekst jest zapisywany jako `<title>.md`, a
dokument o tej samej nazwie jest zastępowany, a nie dublowany, więc ponowienie go
aktualizuje. Kolekcja, do której principal nie może dodawać, kończy krok błędem
`KNOWLEDGE_ADD_REFUSED`.

::: app.workflows.nodes.knowledge_add._handler.KnowledgeAddConfig

## Kroki modelu { #model-steps }

Cztery kroki pytają jeden z modeli organizacji o jedną rzecz, bez narzędzi.
Każdy działa jako własny agent kroku - tworzony przy pierwszym runie,
publikowany ponownie, gdy zmienią się jego ustawienia - przez ten sam runner co
`agent.run`, więc `max_cost_usd` kroku, budżet workflow i limit organizacji są
sprawdzane przed zapytaniem, koszt trafia do runu, a run widać w Activity.
Publikacja sprawdza, czy autor może używać modelu.

| Krok | Robi | Przekazuje dalej |
|---|---|---|
| `ai.prompt` | Odpowiada na zbindowany `prompt` według `instructions` kroku | `text`, a `structured`, gdy `structured_output_schema` prosi o obiekt |
| `ai.classify` | Przypisuje zbindowany `text` do jednej z `categories` kroku albo do `other` | Wychodzi portem kategorii, z `category`, jednozdaniowym `reason`, `text` i `confidence`; poniżej `min_confidence` - portem `unsure` |
| `ai.extract` | Wyciąga ze zbindowanego `text` pola nazwane w `output_schema`, pomijając to, czego tekst nie mówi | `data`, obiekt tego kształtu |
| `ai.rewrite` | Streszcza (`short`, `medium`, `long`), tłumaczy na `language` albo przepisuje zbindowany `text` w danym `style` | `text` |

Kategorie klasyfikatora są jego portami, w kolejności, a model może odpowiedzieć
tylko nazwą jednej z nich albo `other`. Odpowiedź, która nie jest obiektem, o
który prosił krok, kończy go błędem `STRUCTURED_OUTPUT_MISMATCH`; wyczerpany
limit - błędem `AGENT_BUDGET_EXCEEDED`.

Gdy ustawiono `min_confidence`, model podaje też własną pewność co do kategorii,
od 0 do 1. To jego deklaracja, nie prawdopodobieństwo, i nie jest skalibrowana:
zanim zaufasz progowi, sprawdź go na własnych przypadkach za pomocą
[ewaluacji](../workflows.md#evals-for-a-model-step) kroku. Minimum dodaje port
`unsure` po `other`: poniżej niego krok wychodzi tym portem, niosąc to samo
wyjście, więc `category` nadal jest do dyspozycji workflow.

Bez minimum model nie jest pytany o liczbę, prompt się nie zmienia, `confidence`
jest null, a kategoria zawsze wygrywa. Odpowiedź bez liczby nigdy nie wychodzi
portem `unsure`, a gdy ten port istnieje, `unsure` nie może być nazwą kategorii.

Krok wychodzi dokładnie jednym portem, więc `logic.merge` może połączyć jego
gałęzie: poprowadzić `unsure` i jedną kategorię tą samą ścieżką albo dwie kategorie
do jednego kroku zapisu.

::: app.workflows.nodes.ai_classify._handler.AiClassifyConfig

::: app.workflows.nodes.ai_classify._handler.AiClassifyOutput

## Decyzje { #decisions }

Trzy kroki zadają natywnemu modelowi decyzyjnemu typowane pytanie o wejściowy `text`. Wybierz profil modelu z dostawcą, kluczem z sejfu i endpointem. Istniejące konfiguracje z kluczem TypeSafe i modelem Jev nadal wczytują się bez zmian. Możliwości dostawcy określają akceptowane rodzaje pytań.

Model zwraca odpowiedź i pewność. Poniżej `min_confidence` krok wybiera `unsure`; workflow może przekazać sprawę dalej lub wybrać inną ścieżkę. Profile natywne używają OpenAI, Google, OpenRouter, TypeSafe albo własnego endpointu System One przez Pydantic AI. Dostępność i różnicę względem ocen LLM opisują [modele decyzyjne](../models.md#decision-models).

| Krok | Pyta | Wychodzi portem |
|---|---|---|
| `decide.yes_no` | o tak albo nie | `yes`, `no` albo `unsure` |
| `decide.choose` | która z maksymalnie 255 opcji pasuje | `out` z `choice` albo `unsure` |
| `decide.score` | gdzie tekst leży na skali od 2 do 10 poziomów | `out` ze `score` albo `unsure` |

Klucze i dostęp sprawdzamy przy publikacji i ponownie przy każdym wykonaniu. Usunięty dawny klucz daje `SECRET_NOT_USABLE`, a profil bez natywnego API — `DECISION_MODEL_REQUIRED`. Błędy dostawcy dają `DECISION_FAILED` zgodnie z polityką ponowień kroku. Koszt wchodzi do budżetu workflow i organizacji. Merge może połączyć gałęzie decyzji.

::: app.workflows.nodes._decide.DecisionConfig

::: app.workflows.nodes.decide_choose._handler.ChooseConfig
    options:
      show_bases: false

::: app.workflows.nodes.decide_score._handler.ScoreConfig
    options:
      show_bases: false

## Kanały { #channels }

Slack, Mattermost i Telegram mają każdy własną grupę kroków, które działają jako
jeden z botów organizacji na tej platformie, przez ten sam adapter, którym idą jego
odpowiedzi, więc wiadomość wysłana przez workflow przychodzi od tego bota, a krok może
odczytać to, co bot może czytać. Platforma ma tylko te kroki, które jej boty mogą
wykonać.

| Krok | Slack | Mattermost | Telegram | Przekazuje dalej |
|---|---|---|---|---|
| **Send a message** (`<platform>.message.send`) | tak | tak | tak | gdzie ją wysłano |
| **Read messages** (`<platform>.messages.read`) | tak | tak | - | `messages`, od najstarszej |
| **List members** (`<platform>.members.list`) | tak | tak | administratorzy | `members`, z ich id na platformie |
| **Find channels** (`<platform>.channels.find`) | tak | tak | - | `channels` |

Krok przyjmuje tylko bota swojej platformy, a bot mówi w imieniu całej
organizacji, więc działanie jako on wymaga `channels:manage`: od autora grafu przy
publikacji i od podmiotu runa przy każdym runie. Bot usunięty, wyłączony albo z innej
platformy kończy krok błędem `CHANNEL_NOT_USABLE`. Platforma, która odmawia wywołania
w trakcie runa, kończy go błędem `CHANNEL_UNSUPPORTED`, a taka, która nie odpowiada,
błędem `CHANNEL_CALL_FAILED`. Wysyłanie nigdy nie jest powtarzane samo.

**Wyślij wiadomość** (Send a message) odpowiada w wątku, gdy ustawiono `thread_id`: znacznik czasu
wątku na Slacku, id posta głównego na Mattermost albo numer tematu forum na Telegramie.
Wiadomość trafia do wątku, nigdy jako cytowana odpowiedź. Pusty `thread_id` wysyła na
sam kanał. Id kanału lub wątku zawierające `:` albo wątek Telegrama, który nie jest
liczbą, kończy krok błędem `CHANNEL_TARGET_INVALID` przed wysłaniem czegokolwiek.

Bot Teams ma dwa własne kroki i nic do nasłuchiwania: przepływ pracy może publikować
jako bot Teams, ale taki bot go nie uruchomi. **Wyślij wiadomość** (`teams.message.send`)
publikuje `text` jako Markdown na kanale zespołu i przekazuje dalej `message_id`
nadany przez Teams, razem z `conversation_id` kanału i `thread_id` wątku, w którym
odpowiedział, jeśli taki był. **Zaktualizuj wiadomość** (`teams.message.update`)
przyjmuje te trzy identyfikatory i zastępuje tekst wiadomości; ustawienie tego samego
tekstu dwa razy zostawia tę samą wiadomość, więc krok jest ponawiany.

Kanał to
identyfikator z listy `GET /channels/teams-conversations`, kanał zespołu, w którym jest
bot kroku: kanał innego bota, czat grupowy albo kanał, który według Teams bot opuścił,
kończy krok błędem `CHANNEL_NOT_IN_CONVERSATION`. `reply_to` odpowiada w wątku posta na
kanale, podając jego `message_id`; identyfikator wiadomości nieznany Teams kończy krok
błędem `CHANNEL_MESSAGE_NOT_FOUND`. Boty nie mogą dodawać reakcji emoji w Teams, więc
nie ma kroku reakcji.

Wysyłka nigdy nie jest ponawiana, bo druga próba publikuje drugą wiadomość. Gdy
Teams opublikuje wiadomość, ale nie zwróci jej id, krok kończy się błędem
`CHANNEL_SENT_WITHOUT_ID`; gdy Teams przestanie odpowiadać po wysłaniu wiadomości,
kończy się błędem `CHANNEL_SEND_UNCERTAIN`. Zanim uruchomisz go ponownie, sprawdź
kanał.

W kroku **Wyślij wiadomość** dla Teams, Slacka, Telegrama lub WhatsAppa dodaj do trzech przycisków. Link otwiera adres HTTPS. Przyciski odpowiedzi wstrzymują krok do pierwszego wyboru na czacie. W następnym kroku odczytaj z `choice` wartość lub etykietę, jeśli nie podasz wartości. Każdy uczestnik może odpowiedzieć. Do autoryzacji użyj kroku zatwierdzania.

Same linki nie wstrzymują działania. Po 24 godzinach bez odpowiedzi krok kończy się błędem `CHANNEL_CHOICE_TIMEOUT`. W `whatsapp.message.send` wpisz w `channel_id` identyfikator użytkownika klienta przypisany do firmy i pozostaw wątek pusty. Bez otwartego okna 24 godzin krok zwraca `CHANNEL_WINDOW_CLOSED`. Każdy link przychodzi osobno.

**Karty adaptacyjne Teams.** W obu krokach Teams podaj `card_title`, aby wyświetlić wymagany `text` na karcie. Możesz powiązać `card_status`, `card_subtitle`, `card_logo_url` i do trzech par od `card_label_1` i `card_value_1` po `card_label_3` i `card_value_3`. Porównaj na przykład *Plan* (12 sztuk) z *Wynikiem* (15 sztuk). Teams określa wygląd. Użyj publicznych adresów HTTPS bez danych logowania. Teams pobiera logo.

Wpisz dodatkowy tekst w `card_details` i opcjonalnie etykietę przycisku w `card_details_label`. Każdy odbiorca otrzymuje także ukryty tekst. Po rozwinięciu szczegółów lub otwarciu linku przepływ nadal czeka na odpowiedź. Ważne informacje umieść w `text` dla klientów bez tej funkcji.

Po wyborze powiąż trzy identyfikatory wysłanej wiadomości z krokiem aktualizacji. Aby uzyskać krótkie potwierdzenie, włącz `card_completed`, wpisz krótki tytuł i tekst i pomiń porównanie. Aktualizacja zastępuje całą wiadomość i pokazuje ✅ przy tytule. Powiąż ponownie `card_link_label` i `card_link_url`, aby zachować link. Aktualizacja nie obsługuje przycisków odpowiedzi. Karta powyżej 24 000 bajtów po serializacji powoduje błąd `CHANNEL_CARD_TOO_LARGE` przed wysyłką.

::: app.workflows.nodes._channels.ChannelBotConfig

::: app.workflows.nodes.channel_read._handler.ChannelReadConfig
    options:
      show_bases: false

::: app.workflows.nodes.channel_read._handler.ChannelReadOutput

::: app.workflows.nodes.channel_members._handler.ChannelMembersOutput

::: app.workflows.nodes.channel_find._handler.ChannelFindOutput

## memory.observe { #memory-observe }

Zapisuje zweryfikowaną dostawę Gmaila albo podpisanego webhooka do pamięci
organizacji. Wymaga opublikowanego workflow i organizacyjnego `context:edit`
przy publikacji oraz wykonaniu. Konfiguracja określa typ, nazwę i klucz
obiektu oraz właściwość. Wersja robocza zwraca `preview`.

Dla [Gmaila](#trigger-gmail) ustaw pełny adres nadawcy w triggerze i wybierz
`deadline`. Krok czyta potwierdzony wiersz `Deadline: YYYY-MM-DD` lub
`Deadline: cancelled` i ponownie sprawdza autoryzację skrzynki.

Dla [Webhooka](#trigger-webhook) podpisany JSON ma pola `record_key`,
`object_key`, `subject`, `value`, `quote` i `effective_at`. Klucz obiektu
i właściwość muszą zgadzać się z konfiguracją. Wartość to tekst, liczba
całkowita, wartość logiczna albo null. Czas wymaga strefy lub offsetu.

Wynik zawiera `claim_id`, `status` i `changed`. Warunek na `changed`
może uruchomić [powiadomienie](#notification-send). Ponowienia, konflikty
i opóźnione obserwacje mają osobne statusy. Obowiązują istniejące reguły
dostaw i ponowień workflow.

Aby obsłużyć wiele obiektów tego samego typu i o tej samej właściwości,
włącz **Zezwól podpisanemu webhookowi na przestrzeń nazw** (Allow a signed webhook namespace) i ustaw prefiks, np.
`crm:deals/`. Podpisane żądanie musi podać `object_name` oraz
`object_key`, np. `crm:deals/42`. Bez tej opcji klucz i nazwa pochodzą
z konfiguracji. Gmail używa stałego klucza.

## agent.run { #agent-run }

Pyta opublikowanego agenta, dokładnie w wersji przypiętej w kroku albo, z
`agent.follow_live`, w wersji, która jest live w chwili uruchomienia kroku, przez ten
sam runner co chat i API, z budżetem, zatwierdzeniami, guardrailami i historią runów
agenta.

Wersja live, która nie może się uruchomić - agent został zarchiwizowany, nigdy
nie był opublikowany, jest wyłączony albo podmiot runa utracił `agents:run` - kończy
krok błędem z powodem podanym przez rejestr; nigdy nie wraca do starszej wersji. Run
agenta zapisuje wersję, która odpowiedziała, a widok runa pokazuje ją jako „live (vN)”.

Run jest zapisywany z powierzchnią `workflow`. Zbindowane `sources` są
dopisywane do promptu jako numerowany kontekst. Wywołanie narzędzia wymagające
zatwierdzenia zatrzymuje krok, a decyzja wznawia ten sam run agenta.

Istniejące narzędzie `ask_user_question` również wstrzymuje ten krok. Workflow pokazuje `waiting_for_user`, a karta pytania jest dostępna w czacie źródłowym i widoku runa. Odpowiedzieć może tylko osoba, której zadano pytanie. Odpowiedzi są zapisywane przed zakolejkowaniem kontynuacji workflow i wznawiają oczekujące wywołanie narzędzia z uwzględnieniem bieżącego budżetu workflow. Odświeżenie strony nie usuwa pytania. Anulowanie workflow zamyka oczekujące runy agentów; pytania bez odpowiedzi wygasają po `QUESTION_EXPIRY_HOURS` (domyślnie 24).

Dotyczy to własnego agenta kroku, gdy za runem stoi zalogowana osoba. Runy ze źródła publicznego nie mają osoby, której można zadać pytanie. Delegaci nadal wymagają aktywnego kanału pytań. Jeśli model wyśle pytanie razem z wywołaniem wymagającym zatwierdzenia, pierwszeństwo ma zatwierdzenie, a po wznowieniu pytanie jest traktowane jako odrzucone.

`inline` konfiguruje agenta w kroku zamiast `agent` i ustawione jest dokładnie jedno
z nich. Spec należy do kroku i jest wersjonowany razem z grafem: pierwszy run
tworzy agenta należącego do workflow, ukrytego w katalogu i osiągalnego przez
dostęp do workflow, a run, którego spec różni się od najnowszej wersji tego
agenta, najpierw publikuje nową, sprawdzaną tak jak publikacja agenta. Publikacja
workflow sprawdza spec względem dostępu autora. `max_cost_usd` ogranicza jedno
wykonanie: agent zatrzymuje się przed zapytaniem do modelu, które by je przekroczyło,
a krok kończy się błędem `AGENT_BUDGET_EXCEEDED`.

Agent z własnym formatem odpowiedzi przekazuje swój obiekt jako `structured`.
`structured_output_schema` prosi w zamian o inny kształt: agent jest uruchamiany
z tym schematem, a odpowiedź, która go łamie, wraca do modelu do poprawki. Obiekt
jest sprawdzany jeszcze raz, zanim cokolwiek dalej się wykona. Agent, który nigdy
nie da pasującego obiektu, kończy krok błędem `AGENT_RUN_FAILED`, a komunikat błędu
mówi, że ostatnia odpowiedź nie pasowała do schematu, albo że model wciąż odpowiadał
w innej formie. Nigdy nie cytuje odpowiedzi. Odpowiedź bez obiektu tam, gdzie o niego
proszono, kończy krok błędem `STRUCTURED_OUTPUT_MISMATCH`.

Publikacja odrzuca schemat,
którego walidator nie umie sprawdzić, na przykład wzorzec z lookaroundem albo
odwołaniem wstecznym; krok opublikowany przed tą zmianą działa z tym słowem
kluczowym niesprawdzanym.

Model, któremu nie da się wymusić wywołania narzędzia, gdy myśli - na przykład
Claude, który od rodziny 5 myśli domyślnie - dostaje schemat przez natywne wyjście
JSON schema swojego dostawcy zamiast przez narzędzie `answer`. Schemat, którego
ścisła gramatyka nie wyrazi, na przykład z dowolną wartością JSON albo granicami
liczbowymi, zawsze idzie jako narzędzie nieścisłe. Taki model może na niego
odpowiedzieć tekstem i zostać odesłany do ponownej próby.

| Jak zakończył się run agenta | Wynik kroku |
|---|---|
| Completed | Completed |
| Czeka na zatwierdzenie | Czeka, potem wznawia ten sam run |
| Czeka na odpowiedź | Czeka na osobę, potem wznawia tę samą rozmowę |
| Przekroczony budżet | `AGENT_BUDGET_EXCEEDED` |
| Zablokowany przez guardrail | `AGENT_GUARDRAIL_BLOCKED` |
| Inaczej | `AGENT_RUN_FAILED` z przyczyną zapisaną przez run |

Powiązane `attachments` to obrazy z plików runa - pobrany plik, wyrenderowana strona
PDF, przekształcone zdjęcie - pokazywane agentowi jako obrazy, a nie jako link,
którego nie może otworzyć. Pokazywane są tylko PNG, JPEG, WebP i GIF. Każdy inny plik
kończy się `UNSUPPORTED_ATTACHMENT_TYPE`, więc tekst dokumentu najpierw odczytaj
przez `text.extract`.

Nigdy nie jest ponawiany automatycznie, bo agent mógł wywołać narzędzia z
efektami ubocznymi.

::: app.workflows.nodes.agent_run._handler.AgentRunConfig

::: app.workflows.nodes.agent_run._handler.AgentRunOutput

## http.request { #http-request }

Wywołuje API HTTP. Każde żądanie i każde przekierowanie przechodzi kontrolę SSRF
wdrożenia i jest wysyłane pod adres, który ta kontrola zatwierdziła. Prywatny host, który operator wpisał do
[`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings), też jest dopuszczany, ale tylko dla URL-a, który od niego zaczyna: przekierowanie z URL-a publicznego nigdy do niego nie dociera.

URL podpięty z publicznego wyzwalacza (webhooka, formularza, e-maila) albo z argumentów narzędzia agenta może wskazać dowolny host z listy, więc wpisuj tylko hosty, które same sprawdzają swoje poświadczenie.

Poświadczenie to [HTTP credential](../secrets.md#kinds) z vaulta i jest wysyłane
tylko do originów, na które pozwala sekret. Odpowiedź jest czytana w granicy
`max_response_bytes` i oddawana bez `Set-Cookie`, nagłówków uwierzytelniania i
samego tokena. Odpowiedź w HTML wraca jako tekst w `body`; powiąż ją z
[`html.parse`](#html-parse), by odczytać jej tekst, linki i elementy.

Dane uwierzytelniające idą jako token bearer, uwierzytelnianie Basic, nagłówek o
podanej nazwie albo, z `query`, parametr URL o podanej nazwie. **Importuj cURL** (Import cURL) w
edytorze wczytuje polecenie wklejone z dokumentacji API do metody, URL-a,
nagłówków i treści JSON. Dane uwierzytelniające z polecenia nigdy nie zostają w
kroku: krok zostaje ustawiony, by wysyłał je tak samo, a formularz vault otwiera
się z nimi wypełniony.

`GET` może przechodzić listę stronami dzięki `pagination`: idąc za następnym URL-em,
który podaje odpowiedź, odsyłając kursor albo zwiększając parametr strony.
Elementy `items_path` każdej strony zbierane są do `items`, po kolei.
Stronicowanie kończy się, gdy nie ma następnej strony, gdy strona nie ma
elementów, albo na `max_pages`, kiedy `complete` jest fałszem. Wszystkie strony
razem czytają nie więcej niż `max_response_bytes`, a następna strona na innym
originie nie dostaje danych uwierzytelniających.

| Co się stało | Wynik |
|---|---|
| URL to loopback, metadata, nie http(s) albo prywatny i spoza [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) operatora | `URL_REFUSED`, nic nie wysłano |
| URL spoza originów poświadczenia | `SECRET_ORIGIN_DENIED`, nic nie wysłano |
| Połączenie nigdy się nie otworzyło | `HTTP_UNREACHABLE`, ponawiane |
| Wysłane, brak odpowiedzi, `GET` albo nagłówek idempotencji | `HTTP_NO_RESPONSE`, ponawiane |
| Wysłane, brak odpowiedzi, inny zapis | Niepewne: run zatrzymuje się dla człowieka |
| Status inny niż 2xx | `HTTP_ERROR_STATUS` albo odpowiedź jako wyjście przy `on_error_status: complete` |
| Większa niż limit | `RESPONSE_TOO_LARGE` |
| `items_path` strony znajduje coś, co nie jest listą | `PAGE_ITEMS_NOT_A_LIST` |

::: app.workflows.nodes.http_request._handler.HttpRequestConfig

::: app.workflows.nodes.http_request._handler.HttpAuth

::: app.workflows.nodes.http_request._handler.HttpPagination

::: app.workflows.nodes.http_request._handler.HttpRequestOutput

## mcp.call { #mcp-call }

**Wywołaj narzędzie MCP** (Call an MCP tool) wywołuje jedno narzędzie na jednym z
[serwerów MCP](../mcp.md) organizacji, z `arguments` zbindowanymi z wcześniejszych
kroków. Edytor pokazuje serwery ze znakiem ich usługi, a potem narzędzia, które
serwer wypisał przy ostatnim teście; **Odśwież narzędzia** (Refresh tools) testuje go ponownie.
Każdy argument narzędzia jest wtedy osobnym polem, wpisanym albo zbindowanym
jako `arguments/<name>`.
Kwalifikuje się tylko serwer należący do organizacji, nigdy własny serwer
członka, a publikacja odrzuca serwer, który nie jest organizacji, jest wyłączony
albo nie wypisał tego narzędzia. Poświadczenie pochodzi z vaultu, tak jak dla
agenta.

`approval` decyduje, kiedy osoba najpierw zatwierdza wywołanie: `writes`,
domyślnie, przed każdym narzędziem, którego serwer nie oznacza jako tylko do
odczytu; `all` przed każdym wywołaniem; `none` nigdy. Prośba trafia do zakładki
**Zatwierdzenia** (Approvals), tak jak przy [human.approval](#human-approval), do `approvers` albo
do każdego z `approvals:decide`. Zatwierdzone - narzędzie jest wywoływane;
odrzucone - krok kończy się błędem `MCP_CALL_REJECTED`. Oznaczenie „tylko do
odczytu” to deklaracja samego serwera, więc dla serwera, któremu tego nie
powierzasz, wybierz `all`.

Do tego dochodzą [reguły narzędzi](../tool-rules.md) organizacji, także przy `none`.
Reguła, która pyta, wymaga osoby z `approvals:decide` albo zgody udzielonej na tę
opublikowaną wersję. Reguła, która zabrania, kończy krok błędem
`TOOL_DENIED_BY_ORGANIZATION`.

Wyjście to `text` odpowiedzi, jej `structured` dane, gdy narzędzie je zwraca, i
`is_error`. Błąd, którym odpowiada narzędzie, kończy krok błędem
`MCP_TOOL_ERROR`, chyba że `on_tool_error` to `complete`.

MCP nie ma własnego klucza idempotencji. Serwer, który przyjmuje taki klucz jako
argument narzędzia, można mimo to uczynić bezpiecznym przy ponowieniu: ustaw
**Argument klucza idempotencji** (Idempotency key argument, `idempotency_key_argument`) na nazwę tego argumentu,
a krok wyśle tam swój stały klucz operacji - taki sam przy każdej próbie kroku i
inny w każdej iteracji pętli - bez względu na to, jaką wartość do niego podpięto.
Narzędzie musi deklarować ten argument jako tekst.

Publikacja odrzuca argument,
którego brakuje w zapisanym schemacie narzędzia, a narzędzie bez zapisanego
schematu przechodzi, więc najpierw przetestuj serwer. W czasie runu krok przed
wywołaniem wypisuje narzędzia serwera i kończy się błędem
`MCP_IDEMPOTENCY_ARGUMENT_UNDECLARED`, niczego nie wywołując, gdy aktualny schemat
nie ma takiego argumentu. Krok z kluczem liczy się jako idempotentny: silnik może
go uruchomić ponownie.

Gdy wywołanie się urwie, dalszy przebieg zależy od tego, czy mogło dotrzeć do
serwera:

- **Przed wywołaniem** - nie udało się połączyć z serwerem albo nie odpowiedział
  na połączenie lub listę narzędzi - nic nie wysłano, a krok kończy się
  ponawianym `MCP_CALL_FAILED`.
- **Po wywołaniu, wywołanie z kluczem albo narzędzie oznaczone przez serwer jako
  tylko do odczytu** (w liście, którą krok właśnie odczytał, a w razie braku w tej
  zapisanej przy teście serwera) - ten sam ponawiany błąd, bo powtórzenie jest
  bezpieczne.
- **Po wywołaniu, każde inne narzędzie, bez klucza** - narzędzie mogło zadziałać,
  a odpowiedź nie nadeszła. Krok kończy się jako **Uncertain** z komunikatem *The
  tool was called and no answer came back; it may have acted*, a run czeka na
  człowieka, który sprawdza drugi system, zanim uruchomi krok ponownie.

| Co się stało | Wynik |
|---|---|
| Serwera nie ma albo jest wyłączony | `MCP_SERVER_UNAVAILABLE`, nic nie wysłano |
| Jego poświadczenie trzeba ponownie autoryzować | `MCP_SERVER_UNAUTHORIZED`, nic nie wysłano |
| Serwer nie oferuje narzędzia | `MCP_TOOL_NOT_FOUND` |
| Nie udało się połączyć z serwerem albo połączenie zerwało się przed bezpiecznym wywołaniem lub po nim | `MCP_CALL_FAILED`, ponawiany |
| Połączenie zerwało się po wywołaniu bez klucza narzędzia nieznanego jako tylko do odczytu | Uncertain: run zatrzymuje się dla człowieka |
| Narzędzie nie deklaruje **Idempotency key argument** | `MCP_IDEMPOTENCY_ARGUMENT_UNDECLARED`, nic nie wysłano |
| Narzędzie odpowiedziało błędem | `MCP_TOOL_ERROR` albo odpowiedź jako wyjście |
| Ustrukturyzowana odpowiedź ma ponad 1 MiB | `MCP_RESULT_TOO_LARGE` |
| Ustrukturyzowana odpowiedź nie jest JSON-em | `MCP_RESULT_INVALID` |
| Krok nie wskazuje serwera ani narzędzia | `MCP_CALL_NOT_CONFIGURED`, nic nie wysłano |
| Narzędzie nie jest dozwolone w tym połączeniu | `MCP_TOOL_NOT_ALLOWED`, nic nie wysłano |
| Wskazany zatwierdzający nie może już podejmować decyzji | `APPROVER_UNAVAILABLE`, nic nie wysłano |
| Wywołanie nie zostało zatwierdzone | `MCP_CALL_REJECTED`, nic nie wysłano |
| Reguła narzędzi organizacji odrzuca wywołanie | `TOOL_DENIED_BY_ORGANIZATION`, nic nie wysłano |

::: app.workflows.nodes.mcp_call._handler.McpCallConfig

::: app.workflows.nodes.mcp_call._handler.McpCallOutput

## notification.send { #notification-send }

Powiadamia członków organizacji przez centrum powiadomień: w aplikacji, e-mailem,
push, na Slacku, Telegramie, Mattermoście, Microsoft Teams, SMS-em lub iMessage. Odbiorcy to członkowie wskazani po id. W chwili działania
każdy musi nadal być aktywnym członkiem, który widzi workflow, a pozostali są
pomijani. Jeśli nie zostanie nikt, krok kończy się błędem
`NO_PERMITTED_RECIPIENTS`. Preferencje każdej osoby dla **Powiadomienia z workflow** (Workflow notifications) nadal obowiązują. Krok kończy się, gdy powiadomienie zostanie
zapisane, a mail wychodzi później. Ponowiony krok nie zapisuje drugiego
powiadomienia.

Prywatny kanał wymaga własnej, jawnie zatwierdzonej trasy powiadomień i zgody
odbiorcy. Wybór kanału tutaj nie nadaje zgody ani nie przekierowuje danych na czat
wskazany przez workflow. Przed wysyłką kolejka ponownie sprawdza dostęp, preferencje
i uprawnienia trasy. Dostarczenie następuje po zakończeniu kroku; zakończenie nie
potwierdza odbioru.

::: app.workflows.nodes.notification_send._handler.NotificationSendConfig

## email.send { #email-send }

Dostawcy wysyłający wiadomości rezerwują każdego unikalnego odbiorcę we współdzielonych limitach Redis przed wysłaniem całej paczki: `WORKFLOW_EMAIL_MAX_PER_PRINCIPAL_PER_HOUR` (100), `WORKFLOW_EMAIL_MAX_PER_ORG_PER_HOUR` (500) i `WORKFLOW_EMAIL_MAX_PER_DEPLOYMENT_PER_HOUR` (1000). Limit użytkownika obejmuje jego klucze i organizacje. Stałe okna godzinne obejmują różne przebiegi i workery; na granicy okien można wykorzystać podwójny limit. Wyczerpanie daje `EMAIL_DELIVERY_LIMIT`, niedostępność liczników `EMAIL_ALLOWANCE_UNAVAILABLE`, bez wysyłki. Rezerwacje są konserwatywne i nie są zwracane po częściowej rezerwacji, błędzie dostawcy ani anulowaniu. Dostawca tylko logujący nie zużywa limitu. Limit deploymentu ustaw poniżej kwoty SMTP, zachowując zapas na pocztę transakcyjną.

**Wyślij e-mail** (Send an email) wysyła maila na maksymalnie dziesięć adresów z nadawcy i
[dostawcy poczty](../configuration.md#email-smtp) wdrożenia, osobną kopię do
każdego, więc żaden odbiorca nie widzi adresu innego. Jest dla osób spoza
organizacji, takich jak lead czy klient: członków dosięga
[notification.send](#notification-send) zgodnie z ich preferencjami. `to`,
`subject` i zwykły tekst `body` wpisuje się albo binduje z wcześniejszych
kroków, a `reply_to` kieruje odpowiedzi gdzie indziej niż na adres odpowiedzi
wdrożenia.

`attachments` przyjmuje do pięciu plików runu, na przykład PDF wygenerowany
przez wcześniejszy krok albo plik z formularza, i wysyła je z każdą kopią, razem
najwyżej 10 MB. Są czytane, zanim cokolwiek zostanie zarezerwowane lub wysłane,
z tą samą kontrolą co w każdym kroku plikowym: plik, którego run nie może czytać,
kończy się `FILE_NOT_FOUND`, więcej niż krok mieści `FILE_TOO_LARGE`, i nikt nie
dostaje maila.

Wyjście wymienia adresy, które dostawca przyjął. `delivered` jest fałszywe, gdy
dostawca tylko loguje pocztę, co jest domyślne w środowisku deweloperskim, więc
run nigdy nie twierdzi, że dotarł do kogoś, do kogo nie dotarł. Kopia odrzucona
przez dostawcę kończy krok błędem `EMAIL_NOT_SENT`, wymieniając, co już wysłano.
Poczta nie ma klucza idempotencji, więc ponowiony krok wysyła ponownie.

::: app.workflows.nodes.email_send._handler.EmailSendConfig

::: app.workflows.nodes.email_send._handler.EmailSendInput

::: app.workflows.nodes.email_send._handler.EmailSendOutput

## outlook.message.mark { #outlook-message-mark }

**Oznacz wiadomość** nadaje wiadomości w skrzynce Outlook organizacji status, który
ludzie widzą w Outlooku i po którym mogą filtrować. Dodaje `categories`, opcjonalnie
oznacza wiadomość jako przeczytaną lub nieprzeczytaną i może ją przenieść do
`move_to_folder`.
Powiąż `message_id` i `mailbox` z wyjściem [trigger.outlook](#trigger-outlook).
Folder zapisuje się jak folder triggera: znaną nazwą albo ścieżką nazw wyświetlanych.

Włącz `mark_read` lub `mark_unread`. Jeśli obie opcje są wyłączone, stan
przeczytania pozostaje bez zmian. Jeśli obie opcje są włączone, walidacja kończy
się błędem podczas wykonywania kroku, przed połączeniem z Outlookiem.

Krok najpierw czyta kategorie wiadomości i dodaje tylko brakujące, bez rozróżniania
wielkości liter. Kategoria ustawiona ręcznie zostaje, a ponowienie niczego nie dodaje
dwa razy. Zmiana wskazuje wersję wiadomości, do której ją scalono, więc kategoria
dodana w tej samej chwili przez inny run albo osobę jest odczytywana ponownie i
zostaje. Folder jest wyszukiwany, zanim cokolwiek się zmieni, więc brakujący folder
niczego nie zmienia. Kategorie i stan przeczytania zmieniają się potem, a
przeniesienie jest na końcu. Krok przekazuje id, które Graph zwraca dla przeniesionej wiadomości, więc
kolejne kroki wiąże się z `message_id` tego kroku. Przeniesienie do folderu, który
obserwuje inny trigger Outlook, może uruchomić ten trigger, jeśli nastąpi kilka minut
po nadejściu wiadomości.

Krok nie tworzy głównych kategorii Outlooka i nie ustawia ich kolorów: do tego
potrzebne jest `MailboxSettings.ReadWrite`, o które połączenie nie prosi. Utwórz każdą
kategorię raz w Outlooku, z jej kolorem. Kategoria, której Outlook nie zna, i tak jest
dodawana, bez koloru.

Zmienianie poczty wymaga delegowanych uprawnień `Mail.ReadWrite` i
`Mail.ReadWrite.Shared`, o które połączenie Outlook prosi obok uprawnień do odczytu.
Połączenie utworzone, zanim o nie prosiło, nadal odpytuje skrzynkę, a jego triggery
działają dalej. Tylko ten krok kończy się błędem `OUTLOOK_WRITE_NOT_GRANTED`, dopóki
ktoś z `mcp:manage` nie podłączy skrzynki ponownie z panelu kroku i nie zaakceptuje
nowego uprawnienia.

Principal runa także potrzebuje `mcp:manage`, inaczej krok kończy
się błędem `OUTLOOK_MARK_NOT_ALLOWED`. Usunięta lub przeniesiona wiadomość daje
`OUTLOOK_MESSAGE_NOT_FOUND`, a folder, którego skrzynka nie ma,
`OUTLOOK_FOLDER_NOT_FOUND`. Gdy Graph jest nieosiągalny, ogranicza krok albo odpowiada
statusem 5xx, krok kończy się błędem `OUTLOOK_UNREACHABLE` i jest ponawiany. Błąd
niesie status i kody błędów Graph, nigdy jego tekst błędu. Gdy przeniesienie się nie
uda po zmianie kategorii lub stanu przeczytania, pole `applied` błędu wymienia te
zmiany (`categories`, `read`, `unread`).

::: app.workflows.nodes.outlook_message_mark._handler.OutlookMessageMarkInput

::: app.workflows.nodes.outlook_message_mark._handler.OutlookMessageMarkOutput

## human.approval { #human-approval }

**Poproś o zatwierdzenie** (Ask for approval) zatrzymuje run, dopóki osoba nie zatwierdzi albo nie odrzuci
tego, co run ma zrobić, a potem idzie dalej przez `approved` albo `rejected`.
Zatwierdzający czyta `title` kroku i powiązane z nim `details` w zakładce
**Zatwierdzenia** w Activity albo przez `GET /api/v1/workflow-approvals`.
`approvers` i `approver_groups` wskazują, kto może zdecydować: te osoby i członkowie
grup z `approvals:decide` ([grupy akceptujące](../governance.md#approval-groups)).
Dostają powiadomienie w aplikacji. Gdy obie listy są puste, prośbę otrzymuje
aktywny członek, który uruchomił workflow, a przy automatycznym uruchomieniu
aktywny właściciel workflowu. Gdy żadna z tych osób nie jest dostępna, prośba
trafia do członków z `approvals:decide`. Członek może rozstrzygnąć przypisaną
mu prośbę po zalogowaniu. Prośba trafia na początek Inboxu osób, które mogą
ją rozstrzygnąć.
Po
`timeout_hours` prośba wygasa, a krok wychodzi przez `rejected` z
`decision: "expired"`. Anulowanie runa anuluje jego prośby, tak samo jak anulowanie workflowu, który ten run wywołał. Każdy przebieg kroku
pyta raz, więc ponowienie ani iteracja pętli nigdy nie pytają dwa razy o to samo.

Wskazani zatwierdzający muszą być aktywnymi członkami z `approvals:decide`. Publikacja to sprawdza, a krok sprawdza ponownie przed wysłaniem prośby; utrata tego uprawnienia kończy krok kodem `APPROVER_UNAVAILABLE` zamiast zostawiać prośbę, której nikt nie może rozstrzygnąć.

Krok może nieść **propozycję**: tekst powiązany z `proposal`, na przykład
przygotowaną odpowiedź. Zatwierdzający czyta ją obok prośby. Po włączeniu
`editable` kolejka pokazuje ją w edytorze, jako `text` albo `markdown`
(`proposal_format`), pod etykietą `proposal_label` („Propozycja (Proposal)”, gdy pusta), a
zatwierdzający może zatwierdzić zmienioną wersję. Krok bez powiązanego tekstu
otwiera pusty edytor, na wypadek gdy przygotowanie niczego nie dało. `details` się
nie zmienia i ma pozostać krótkie; propozycja może mieć do 100 000 znaków.

Zatwierdzone wyjście niesie trzy pola obok decyzji:

- `final` to wersja, którą zatwierdzający zatwierdził, a gdy niczego nie zmienił,
  sama propozycja.
- `original` to propozycja w chwili prośby, `""`, gdy edytowalny krok nie miał nic
  powiązanego.
- `edited` jest prawdą, gdy `final` różni się od `original`. Końce linii,
  spacje na końcu linii i puste miejsce wokół tekstu nie są różnicą.

Edytowana wersja jest zapisywana bez białych znaków na początku i na końcu, więc
edycja zaczynająca się od wciętego bloku kodu traci to pierwsze wcięcie.

Zatwierdzona prośba kroku `editable` zapisuje też swój współczynnik zmiany
(`edit_ratio`), czyli to, jak bardzo zatwierdzający zmienił propozycję, od `0` do `1`.
[Statystyki](../workflows.md#running-a-workflow) workflow podają go razem z pozostałymi
wynikami zatwierdzeń.

Krok, który nie jest `editable`, pokazuje propozycję tylko do odczytu, a po
zatwierdzeniu przekazuje ją bez zmian jako `final` z `edited` równym false, więc
kolejne kroki mogą wiązać `final` niezależnie od trybu kroku. Odrzucenie albo
wygaśnięcie nie niesie `final`. Wysłanie edytowanej wersji do kroku, który nie jest
`editable`, albo razem z odrzuceniem, kończy się odmową `422`. Decydujący, którego
krok nie wskazuje, widzi propozycję tylko do odczytu.

Krok może zamiast zwykłego zatwierdzenia oferować **wybory (`choices`)**, z których
każdy jest sposobem zatwierdzenia: na przykład zostawić szkic albo wysłać go od razu.
Można podać do pięciu, każdy z `id` (małe litery, cyfry i podkreślenia, nie `in`,
`approved` ani `rejected`) i `label` do 40 znaków. Kolejka pokazuje jeden przycisk na
wybór zamiast **Zatwierdź** (Approve), z etykietą dokładnie tak, jak ją zapisano, bez tłumaczenia,
a **Odrzuć** (Reject) zostaje. Krok ma wtedy po jednym porcie wyjściowym na wybór, w kolejności,
potem `rejected`, i nie ma portu `approved`: krawędź z `approved` jest odrzucana przy
publikacji workflow.

Wybór zatwierdzającego jest portem, którym krok wychodzi, a jego `id` to `choice` w
wyjściu. Jest null, gdy krok nie ma wyborów, przy odrzuceniu i przy wygaśnięciu. Krok
bez wyborów działa jak dotąd: ma `approved` i `rejected`. Zatwierdzenie kroku z wyborami
wymaga jednego z nich jako `choice`, a podanie `choice` przy każdej innej decyzji kończy
się odmową `422`. Statystyki nie dzielą się według wyboru.

Jeśli workflow wysyła zatwierdzone `final` przez [`mcp.call`](#mcp-call), ustaw
`approval` tego kroku na `none`, bo inaczej osoba zostanie zapytana dwa razy.

::: app.workflows.nodes.human_approval._handler.HumanApprovalConfig

::: app.workflows.nodes.human_approval._handler.HumanApprovalInput

::: app.workflows.nodes.human_approval._handler.HumanApprovalOutput

## flow.wait { #flow-wait }

**Wait.** Zatrzymuje przebieg na kroku przez `seconds` od dotarcia do niego albo do
powiązanego `until`, po czym idzie dalej; najwyżej trzydzieści dni. Krok jest
zaparkowany na zegarze, którego wiersz dyspozycji przypada na ten moment, więc
oczekiwanie przetrwa restart workera i nie zajmuje go, a inne gałęzie w tym czasie
działają. Moment, który już minął, przechodzi od razu, a termin przebiegu nadal
obowiązuje.
Powiązany `until` późniejszy niż trzydzieści dni od dojścia do kroku kończy krok błędem `WAIT_TOO_LONG`.

Z **Czekaj na wywołanie linku wznowienia runa** (Wait for a call to the run's resume link) krok czeka zamiast tego, aż zostanie
wywołany adres, który dał krok **Link wznowienia** (Resume link), najwyżej `seconds` (trzydzieści dni bez
ustawienia). Wyślij na ten adres `POST` z obiektem JSON albo bez treści: krok przekazuje
treść dalej jako `body`, z `called` równym true, i przebieg idzie dalej. Gdy nikt nie
wywoła go na czas, idzie dalej z `called` równym false. Wywołanie, gdy nic nie czeka -
przed dotarciem do kroku, po tym, jak poszedł dalej, albo po zakończeniu przebiegu -
jest odrzucane z `WORKFLOW_NOT_WAITING` (409), a link, który nie należy do przebiegu,
odpowiada `404`.

::: app.workflows.nodes.flow_wait._handler.FlowWaitConfig

::: app.workflows.nodes.flow_wait._handler.FlowWaitOutput

## flow.await_reply { #flow-await-reply }

**Oczekuj odpowiedzi e-mail.** Wybierz połączoną skrzynkę organizacji Gmail lub
Outlook, identyfikator wątku `thread_id` u dostawcy, dokładny adres
`expected_sender`, czas `not_before` i `deadline` ze strefą czasową oraz opcjonalny
oryginalny RFC `anchor_message_id`. Outlook obsługuje skrzynkę współdzieloną,
do której konto ma dostęp. Krok odczytuje tylko metadane co 60–3600 sekund
(domyślnie 300), korzystając z trwałego timera workflow. Podczas oczekiwania nie
zajmuje workera ani modelu. Zachowuje konto i generację zgody; zastąpienie konta
nie przekierowuje oczekiwania.

Port `reply` wygrywa, gdy uwierzytelniony nadawca odpowiedział w tym wątku po
`not_before`, najpóźniej w terminie. Opcjonalne nagłówki RFC tylko zawężają
wyszukiwanie. Wiadomości wysłane, szkice, automatyczne odpowiedzi i potwierdzenia
nie są odpowiedzią. Końcowy udany odczyt bez zweryfikowanego dopasowania wybiera
`deadline`, z liczbą odrzuconych niezweryfikowanych dopasowań
`ignored_unverified`. To **brak zweryfikowanej pasującej odpowiedzi**, a nie dowód,
że nikt nie napisał. Błąd, zbyt duży wątek lub cofnięta zgoda kończą krok jawnie
bez przejścia przez `deadline`. Limit to 500 wiadomości i pięć stron Graph.
Uwzględniane są również odpowiedzi otrzymane przed pierwszym zaparkowaniem kroku.

Zakładka kroki uruchomienia pokazuje oczekiwanie. Osoba uruchamiająca lub edytor
workflow może je wstrzymać lub poprawić, gdy krok czeka (w testach tylko edytor).
Wykonywany odczyt zwraca 409. Pauza zachowuje termin i zatrzymuje odczyty.
Jawny przegląd odnowionej zgody dotyczy wyłącznie tego samego konta. Krok wymagający
uwagi nadal potrzebuje osobnej decyzji ponowienia. Anulowanie uruchomienia zamyka
timer i blokuje dalsze kroki. Maksymalny czas to 30 dni; termin całego workflow
może zakończyć uruchomienie wcześniej. Follow-up przygotuj na gałęzi `deadline`
standardowymi węzłami powiadomień i akceptacji; ten krok nie wysyła poczty.

Jeśli termin minie podczas pauzy, krok kończy się błędem bez odczytu skrzynki
i bez twierdzenia, że odpowiedź nie przyszła. Wznów lub popraw go przed terminem.

::: app.workflows.nodes.flow_await_reply._handler.AwaitReplyConfig

::: app.workflows.nodes.flow_await_reply._handler.AwaitReplyInput

::: app.schemas.reply_expectation.ReplyExpectationOutput

## flow.resume_link { #flow-resume-link }

**Resume link.** Przekazuje `url`, adres, który wznawia kroki Wait tego przebiegu
czekające na wywołanie - dla wiadomości albo żądania przed Wait, aby ten, kto
odpowiada, mógł kontynuować przebieg. Każdy przebieg ma własny, zrobiony z jego id pod
sekretem wdrożenia i nikomu innemu niepokazywany: to jego posiadanie pozwala wznowić
przebieg, więc wysyła się go tylko tam, skąd ma przyjść odpowiedź.

Ponowienie uruchamia nowy przebieg. Krok Resume link generuje dla niego nowy adres, także przy wywołaniu z Pythona. Stary adres nie przekierowuje do nowego przebiegu, a wysłana wcześniej wiadomość z adresem nie jest wysyłana ponownie.

::: app.workflows.nodes.flow_resume_link._handler.ResumeLinkOutput

## Obsługa błędów { #error-handling }

Każdy węzeł przyjmuje opcjonalną `policy` obok swojej konfiguracji.

| Pole | Domyślnie | Skutek |
|---|---|---|
| `timeout_seconds` | brak | Wywołanie, które trwa dłużej, zostaje przerwane. Krok bez zewnętrznego zapisu albo z idempotentnym wywołaniem kończy się błędem `NODE_TIMEOUT` i może zostać ponowiony. Zapis, który mógł już dojść, staje się niepewny i zatrzymuje się dla człowieka |
| `retry.max_attempts` | `WORKFLOW_RETRY_CEILING` | Łączna liczba prób, łącznie z pierwszą. Ponawiany jest tylko błąd, który węzeł oznacza jako `retryable`, a publikacja odrzuca więcej niż jedną próbę dla kroku, którego wywołania nie da się bezpiecznie powtórzyć |
| `retry.backoff`, `base_delay_seconds`, `max_delay_seconds` | `exponential`, `2`, `60` | Odstęp między próbami: stały albo podwajany aż do sufitu |
| `on_error` | `fail_run` | `route` wysyła błąd, którego ponowienia nie rozwiązały, portem `error` węzła, zamiast kończyć run błędem |

Węzeł, którego polityka kieruje błędy, ma dodatkowy port wyjściowy `error`.
Niesie on `WorkflowError`: `code`, `message`, `details` i `retryable`. Zwykłe
wyjście węzła istnieje tylko na pozostałych portach, więc publikacja odrzuca
binding, który czyta wyjście na ścieżce błędu albo błąd na ścieżce sukcesu. Port
błędu musi dokądś prowadzić, a obie ścieżki mogą się połączyć w `logic.merge`.

Gdy kroki działają równolegle, każda gałąź ma własny handler. Gałąź, która zawodzi
bez ścieżki błędu, kończy run błędem, a kroki obok niej nie zaczynają niczego
więcej: ich oczekujące zatwierdzenia i timery są wycofywane, tak samo jak runy
agentów, na których są zaparkowane. Krok, którego praca już trwała, kończy się i
jest zapisany jako zakończony po zatrzymaniu runa, z zachowanym wyjściem. Ponowienie
runa używa go zamiast robić to jeszcze raz, a użyty ponownie krok Output albo Respond
to webhook zgłasza swoją odpowiedź na nowo. Publikacja odrzuca `error.handle`
zasilany przez dwa kroki, które mogą zawieść w tym samym runie.

Krok wymagający uwagi można rozstrzygnąć na runie, w którym jest. Uznanie go za
nieudany kończy go kodem `STEP_MARKED_FAILED`, który wychodzi portem `error` kroku,
jeśli ten kieruje swoje błędy, albo trafia do polityki błędów elementu jego pętli.
Zakończenie runa błędem kończy run tym błędem bez względu na połączenia grafu.
Anulowanie runa albo jego porażka zamyka też krok wymagający uwagi.

`error.handle` przyjmuje ten błąd na porcie `in` i wychodzi pierwszą gałęzią,
której `code` i `retryable` pasują, albo gałęzią `default`, która musi być
podłączona. `error.raise` kończy swoją gałąź błędem o kodzie, komunikacie i
szczegółach ustalonych przez autora.

Niektórych błędów nigdy się nie kieruje. Odebrany dostęp, wyczerpany budżet
(runa albo agenta), anulowany run, miniony termin, limit węzłów na run i efekt o
nieznanym wyniku kończą run bez względu na to, jak połączono graf. Konflikt
rewizji albo błąd walidacji można skierować, ale nigdy nie jest ponawiany na
ślepo, bo te same dane wejściowe zawiodą tak samo.

::: app.workflows.contracts.policy.NodePolicy

::: app.workflows.contracts.policy.RetryPolicy

::: app.workflows.nodes.error_handle._handler.ErrorHandleConfig

::: app.workflows.nodes.error_handle._handler.HandledError

::: app.workflows.nodes.error_raise._handler.ErrorRaiseConfig

## Pętle { #loops }

`control.foreach` uruchamia swoje ciało raz dla każdego elementu zbindowanej
listy `items`, po jednym elemencie i po kolei. Potem idzie dalej portem `done` z
`results` w kolejności wejścia, `errors` i `count`. Ciało to kroki, które wskazują
pętlę w `scope_id`; żadna krawędź do niego nie prowadzi. Zaczyna się od
`loop.item`, który udostępnia `item`, `index` i `count`, a do każdego kroku ciała
musi prowadzić z `loop.item` ścieżka po krawędziach samego ciała. Kończy się na `loop.yield`, którego zbindowane `value` jest wynikiem
iteracji.

Żadna krawędź nie prowadzi z powrotem do pętli. Krok w ciele może
bindować do wszystkiego, co działało przed pętlą, a nic spoza ciała nie może
bindować do jego wnętrza.

Lista zostaje zamrożona, gdy pętla startuje, więc iteracja nigdy nie widzi
źródła, które zmieniło się w trakcie runa. Lista dłuższa niż
`WORKFLOW_FOREACH_MAX_ITEMS` albo większa niż
`WORKFLOW_FOREACH_MAX_MANIFEST_BYTES` jest odrzucana, a nie przycinana. Pusta
lista daje `results: []` bez uruchamiania ciała. Kroki każdej iteracji działają
we własnym zakresie, z własnymi próbami, kluczami idempotencji i kosztami.
Następna iteracja jest planowana w transakcji, która kończy poprzednią, więc
restart wznawia od właściwego indeksu i nigdy nie powtarza potwierdzonego zapisu.
Zatwierdzenie wewnątrz iteracji wznawia tę samą iterację.

Przy `item_error_policy: stop`, domyślnym, pętla kończy się błędem przy
pierwszej nieudanej iteracji, a szczegóły błędu niosą `scope_path` tej
iteracji. Przy `collect` wynik elementu to `null`, błąd trafia do `errors`, a
pętla działa dalej. Pętle zagnieżdżają się najwyżej na
`WORKFLOW_FOREACH_MAX_DEPTH` poziomów, a każdy przebieg węzła, który tworzy run,
liczy się do `WORKFLOW_RUN_MAX_NODE_RUNS`. Nie ma pętli `while` ani
równoległego map.

Ciało może rozgałęziać się na równoległe odnogi, które działają obok siebie w
obrębie iteracji, a iteracja kończy się, gdy żaden jej krok nie jest aktywny. Gdy
krok w iteracji zawodzi bez ścieżki błędu, `collect` pozwala jego sąsiadom w tej
iteracji dokończyć, po czym przechodzi do następnego elementu. `stop` anuluje ich,
wycofując ich zatwierdzenia, timery i zaparkowane runy agentów, i kończy pętlę
błędem. Następna iteracja nigdy nie startuje, dopóki poprzednia ma jeszcze
działający krok.

::: app.workflows.nodes.control_foreach._handler.ForeachConfig

::: app.workflows.nodes.control_foreach._handler.ForeachOutput

::: app.workflows.nodes.loop_item._handler.LoopItemOutput

## Virtual Tables { #virtual-tables }

Siedem węzłów czyta i zapisuje [Virtual Tables](../virtual-tables.md) przez ten sam
serwis, którego używają konsola, API i narzędzia tabel agenta. Walidacja, konflikty
rewizji, limity, historia, paragony i audyt są takie same na każdej powierzchni.

| Węzeł | Co robi | Efekt |
|---|---|---|
| `table.record.create` | Dodaje rekord | write |
| `table.record.upsert` | Tworzy albo aktualizuje rekord z external id | write |
| `table.record.update` | Zmienia część komórek rekordu | write |
| `table.record.delete` | Usuwa rekord, zachowując jego historię | write |
| `table.record.get` | Znajduje jeden rekord po id albo external id | read |
| `table.record.query` | Czyta jedną stronę rekordów, z filtrem i sortowaniem | read |
| `table.create` | Tworzy nową tabelę z typowanym schematem | write |

Każdy węzeł rekordów przypina swoją tabelę w konfiguracji. Przy publikacji jest ona
sprawdzana względem autora grafu, a przy każdym runie ponownie jako principal runa.
Wartości są bindowane i podawane po id albo etykiecie kolumny. Rekord wraca z
wartościami dwa razy: `values` po id kolumny, do bindingów, i `fields` po etykiecie,
do czytania. Klucz, który nie wskazuje żywej kolumny, kończy się błędem
`UNKNOWN_COLUMN`.

Zapis niesie klucz operacji kroku, więc ponowiony krok odtwarza swój pierwszy zapis.
Update, upsert albo delete bez zbindowanej rewizji zapisuje przy bieżącej rewizji
rekordu, odczytanej pod blokadą rekordu, a odtworzenie działa nawet wtedy, gdy pierwszy
zapis już przesunął tę rewizję. Rewizja, która się przesunęła, to `REVISION_CONFLICT`, który nie jest ponawiany: ta sama rewizja
skonfliktowałaby się znowu, więc skieruj go przez `error.handle` do świeżego odczytu.
Brakujący rekord to `found: false` z `table.record.get`, a nie błąd.
`table.record.query` czyta najwyżej 100 rekordów na stronę i podaje `has_more`.
Nigdy sam nie czyta całej dużej tabeli.

`table.create` to osobny węzeł i wymaga `tables:create`. Jego wyjście niesie nową
tabelę jako referencję, do której można zbindować `table` kolejnego węzła, oraz id
każdej kolumny po etykiecie. Tabeli, którą czyta albo zapisuje żywy workflow, ani
kolumny, którą przypina, nie da się zarchiwizować, dopóki używa jej bieżąca wersja
tego workflow.

Cztery kolejne kroki odczytują, jakie tabele ma organizacja, i niczego nie
zmieniają.

| Krok | Robi | Wychodzi przez |
|---|---|---|
| `table.list` | wymienia tabele widoczne dla podmiotu, szukane po nazwie | `out`, z `tables` i `total` |
| `table.describe` | czyta nazwę i kolumny jednej tabeli | `out`, z `columns` |
| `table.exists` | czy istnieje tabela o dokładnie tej nazwie | `yes`, z jej id, albo `no` |
| `table.record.exists` | czy jakikolwiek rekord pasuje do filtrów | `yes`, z id pierwszego, albo `no` |

`table.exists` porównuje całą nazwę bez względu na wielkość liter, więc workflow
może utworzyć swoją tabelę przy pierwszym uruchomieniu, a potem jej używać. Oba
pytania wychodzą dokładnie jednym portem, a `logic.merge` może z powrotem
połączyć gałęzie.

`table.record.exists` i `table.record.query` przyjmują w zapisanych filtrach etykiety opcji select obok identyfikatorów. Rozwiązują etykiety według bieżącej tabeli przed zapytaniem; nieznane lub niejednoznaczne etykiety nadal powodują błąd walidacji.

Filtr może pobrać wartość z wcześniejszego kroku. Wybierz kolumnę i operator,
a następnie **Dane** obok pola **Wartość**. Aby odczytać jeden wątek e-mail,
ustaw `eq` dla kolumny z identyfikatorem wątku. W grafie powiąż `filters/0/value`
z portem `out` wyzwalacza ręcznego i ustaw `field_path` na `["payload", "thread_id"]`.
Pierwszy wiersz ma indeks 0. Brak wartości zatrzymuje krok przed zapytaniem.
Tekst w konfiguracji jest wartością dosłowną. Filtry w akcji Pythona pozostają stałe.

::: app.workflows.nodes.table_list._handler.TableListOutput

::: app.workflows.nodes.table_describe._handler.TableDescribeOutput

::: app.workflows.nodes.table_record_exists._handler.TableRecordExistsConfig

::: app.workflows.nodes._tables.TableRecordOutput

::: app.workflows.nodes.table_record_get._handler.TableRecordLookup

::: app.workflows.nodes.table_record_query._handler.TableRecordQueryConfig

::: app.workflows.nodes.table_create._handler.TableCreateConfig

::: app.workflows.nodes.table_create._handler.TableCreatedOutput

## Pliki { #files }

Plik, który tworzy krok, jest zapisywany jako plik jego runa i przekazywany dalej
jako `FileRef`: id, typ, jakim okazały się jego bajty, i rozmiar. Krok czyta plik
tylko wtedy, gdy utworzył go jego własny run albo run został z nim uruchomiony -
`FileRef` powiązany w grafie, sprawdzany przy publikacji wobec runa, który autor
widzi. Każdy inny plik, innej organizacji albo innego runa, to `FILE_NOT_FOUND`, więc
znajomość id niczego nie daje. Pliki runa są wymienione i do pobrania na jego stronie.

| Węzeł | Robi | Efekt |
|---|---|---|
| `http.download` | Pobiera plik przez HTTP, strumieniowo, i go zapisuje | write |
| `http.upload` | Wysyła plik do endpointu HTTP, strumieniowo z magazynu | write |
| `file.read` | Czyta plik jako tekst, wartość JSON albo wiersze CSV | read |
| `file.write` | Zapisuje tekst, wartość JSON albo wiersze jako plik | write |
| `text.extract` | Tekst pliku TXT, JSON, CSV, tekstowego PDF albo DOCX | read |
| `convert.csv_to_json` | Plik CSV jako plik JSON z wierszami | write |
| `convert.json_to_csv` | Lista płaskich obiektów JSON jako plik CSV | write |
| `convert.text_to_file` | Tekst jako plik TXT | write |
| `convert.markdown_to_email` | Markdown jako treść e-maila, z obrazami z tabel i dokumentów dołączonymi w treści | read |
| `convert.pdf_to_png` | Wybrane strony PDF jako obrazy PNG | write |
| `image.transform` | Przycina, skaluje, obraca albo konwertuje obraz | write |

`convert.markdown_to_email` zamienia komórkę rich text albo odpowiedź agenta na
treść e-maila. Każdy obraz, który tekst pokazuje z tabeli albo z dokumentu bazy
wiedzy jako `picture:<id>`, jest czytany jako principal runu i dołączany w treści,
a HTML wskazuje go przez `cid:`; publiczny obraz `https://` zostaje bez zmian.

`body` i `attachments` mają kształt, w jakim przyjmuje je Microsoft Graph, więc
podpina się je wprost pod `message` kroku Outlook *Send mail* lub *Create draft*.
Obraz, którego run nie może odczytać, daje `EMAIL_IMAGE_NOT_FOUND`, a obrazy
łącznie powyżej 3 MiB dają `EMAIL_IMAGES_TOO_LARGE`, poniżej 4 MB, które Graph
przyjmuje w jednym żądaniu.

Pobieranie stosuje te same reguły SSRF i poświadczeń co `http.request`, do pięciu
przekierowań. Jego treść jest liczona w trakcie napływu i odrzucana powyżej
`max_bytes`, a typ jest rozpoznawany po bajtach, więc nagłówek nie oszuka
`expected_content_types`. `text.extract` nie robi OCR: zeskanowana strona kończy
krok błędem `TEXT_EXTRACTION_NEEDS_OCR` i wymienia strony. Uszkodzony dokument to
`DOCUMENT_CORRUPT`, dokument Word, który rozpakowuje się ponad limity archiwum
obowiązujące upload na czacie, to `DOCUMENT_TOO_LARGE`, a PDF chroniony hasłem
`DOCUMENT_ENCRYPTED`.

Obraz jest mierzony, zanim zostanie zdekodowany. Jego szerokość razy wysokość, obszar
przycięcia i żądany rozmiar są każdy sprawdzane wobec `CHAT_IMAGE_MAX_PIXELS`, a
wynik nie niesie żadnych metadanych źródła. Każdy krok, który zapisuje plik, zapisuje
nowy przy każdej próbie, więc jest `at_least_once`.
Pliki runa mogą łącznie zająć `WORKFLOW_RUN_MAX_FILE_BYTES`, a pliki organizacji `WORKFLOW_ORG_MAX_FILE_BYTES`. Krok, którego plik przekroczyłby któryś z tych limitów, kończy się błędem `FILE_QUOTA_EXCEEDED` i niczego nie zapisuje. Aby zwolnić miejsce, usuń stare runy albo ustaw retencję runów w workflow, które tworzą pliki.

::: app.workflows.nodes.http_download._handler.HttpDownloadConfig

::: app.workflows.nodes.http_upload._handler.HttpUploadConfig

::: app.workflows.nodes.file_read._handler.FileReadConfig

Konwersje CSV dopuszczają najwyżej 10 000 wierszy, 1000 kolumn i 1 000 000 komórek. Oba kierunki ograniczają zakodowany wynik przez `max_bytes` kroku przed zapisaniem pliku. Ekstrakcja tekstu PDF odrzuca ponad 2000 stron i przestaje czytać strony po przekroczeniu `max_chars`. Pliki wskazane bezpośrednio są ponownie sprawdzane przy przyjęciu runa względem bieżącego dostępu jego osoby do źródłowego workflowu.

Wyniki sandboxa są ograniczane także podczas strumieniowego pobierania z hosta. Plik rosnący po pomiarze nie omija pozostałego wspólnego limitu bajtów; JSON wyniku też do niego wchodzi. Zakończone wywołane runy zostają do końca runa wywołującego, żeby retencja nie powodowała powtórzenia ich skutków przez oczekujący krok.

::: app.workflows.nodes.text_extract._handler.TextExtractOutput

::: app.workflows.nodes.convert_pdf_to_png._handler.ConvertPdfToPngConfig

::: app.workflows.nodes.image_transform._handler.ImageTransformConfig

## Python { #python }

**Python z akcjami** (`code.python.actions`) uruchamia skrypt bez modelu. Dostępne narzędzia możesz wywoływać bezpośrednio z argumentami nazwanymi.

- `mcp__github__search_issues(query="repo:org/project is:open")` wywołuje narzędzie z połączenia `github`. Przepływ korzysta z ostatniej wykrytej listy narzędzi z włączonych połączeń dostępnych dla osoby publikującej. Obowiązuje lista narzędzi dozwolonych dla każdego połączenia. Przetestuj połączenie, aby wykryć narzędzia lub odświeżyć listę.
- `workflow__table_record_get(table={...}, external_id="ticket-42")` i `workflow__agent_run(agent={...}, prompt="Summarize this")` wywołują akcje z katalogu. Przekaż ustawienia, takie jak odwołanie do tabeli lub agenta, razem z danymi wejściowymi. Opcja **Wstaw wywołanie funkcji w miejscu kursora** pozwala zacząć od sygnatury akcji.
- `step__save_customer(values={...})` wywołuje dostępny krok o nazwie **Save customer** z jego stałymi ustawieniami.

Nazwy zawierają małe litery, cyfry i podkreślenia. Jeśli nazwy się pokrywają, przepływ dodaje przyrostek. Publikacja utrwala nazwy i akcje dostępne do wywołania. Testy wersji roboczej korzystają z bieżącego katalogu. Każde wywołanie sprawdza bieżące uprawnienia oraz podlega zasadom zatwierdzania, budżetu i ponawiania danej akcji. Jeśli zasób wybiera skrypt, wywołanie sprawdza dostęp osoby uruchamiającej i osoby publikującej przepływ. Bezpośrednie wywołania MCP nadal wymagają zatwierdzenia zapisu.

Przykład odczytu rekordu tabeli bez ręcznego powiązania:

```python
record = workflow__table_record_get(
    table={"table_id": args["table_id"], "schema_version": 1},
    external_id="ticket-42",
)
record["found"]
```

Wybierz **Powiąż funkcję**, aby wybrać akcję i nadać jej nazwę w Pythonie. Po dodaniu powiązania użyj tych samych pól wyboru co na kanwie, aby ustawić stałe opcje, np. tabelę lub osoby i grupy, które mogą zatwierdzić wywołanie MCP. Powiązania możesz edytować lub usuwać w edytorze.

Wywołaj powiązaną funkcję, przekazując jako argumenty nazwane pola wejściowe akcji i pola danych, które można wiązać, np. nazwę pliku lub adres URL. Funkcja zwraca taki sam obiekt wyjściowy jak krok na kanwie.

Jeśli porównywanie tekstów zapisano pod nazwą `compare`, wyrażenie `compare(a=args["expected"], b=args["actual"])["score"]` przekaże do następnego kroku tylko wynik podobieństwa jako `result`.

Jeśli zapisano powiązanie z narzędziem MCP pod nazwą `lookup`, wywołaj `lookup(arguments={"hostname": "leaf-01"})` i odczytaj pole `structured` lub `text`. Jeśli akcja się nie powiedzie, obowiązują zasady obsługi błędów kroku Pythona, a nie klauzula `except` w skrypcie. Do przewidzianych rozgałęzień użyj wyniku, na przykład decyzji o zatwierdzeniu.

Skrypt wykonuje kolejno do 100 wywołań. Przed każdym wywołaniem interpreter zapisuje swoją pozycję. Interpreter kompresuje stan większy niż 512 KiB. Przyjmuje do 4 MiB przed kompresją i zapisuje do 512 KiB. Gdy pobierasz dane stronami, przed kolejnym wywołaniem wyczyść poprzednią stronę i zmienne pętli.

Zatwierdzenie dotyczy tylko tego wywołania. Jeśli nie wiadomo, czy zapis się powiódł, obowiązują reguły odzyskiwania danej akcji. Ponowienie nieudanego runa wykorzystuje wyniki zakończonych wywołań z tymi samymi argumentami i nie powtarza automatycznie niepotwierdzonego zapisu. Wyzwalacze, rozgałęzienia i oba kroki końcowe pozostają na kanwie.

Odczyt zapisanego wyniku nie rezerwuje budżetu. Jeśli przy ponowieniu zmienią się argumenty tej samej akcji bez skutków ubocznych lub tego samego żądania HTTP GET, wywołanie wykona się ponownie z nowymi wartościami. Nieudany zapis można ponowić w nowym przebiegu, jeśli dla każdej wcześniejszej próby odnotowano, że niczego nie wysłano. Przekroczenie czasu oczekiwania po wysłaniu lub brak takiego potwierdzenia dla starszej próby wyklucza automatyczne powtórzenie.

Limit czasu obejmuje łączny czas wykonywania kodu Pythona we wszystkich częściach skryptu. Oczekiwanie na akcję, zatwierdzenie lub odpowiedź nie wlicza się do limitu. Limit pamięci ogranicza rozmiar sterty interpretera podczas wykonywania kodu.

Wstrzymany krok **Python z akcjami** można wznowić tylko przy użyciu wersji Monty, która zapisała jego stan. Przed wdrożeniem wydania zmieniającego przypiętą wersję `pydantic-monty` poczekaj, aż wstrzymane skrypty zakończą się na starej wersji. Jeśli skrypt nadal jest wstrzymany w chwili zmiany, zakończy się błędem `PYTHON_CHECKPOINT_INVALID`. W widoku runa użyj opcji ponowienia od nieudanego kroku.

| Co się stało | Wynik |
|---|---|
| Wywołanie używa niepowiązanej funkcji lub metody obiektu | `PYTHON_ACTION_UNKNOWN` |
| Wywołanie używa argumentów pozycyjnych lub wartości, które nie są danymi JSON | `PYTHON_ACTION_ARGUMENTS` |
| Argumenty nazwane nie pasują do powiązanej akcji | `INVALID_BINDING` |
| Skrypt czeka na kilka wywołań naraz | `PYTHON_ACTION_ASYNC` |
| Skrypt wykonuje 101. wywołanie | `PYTHON_ACTION_LIMIT` |
| Argumenty wywołania przekraczają limit bajtów danych osadzonych | `PYTHON_ACTION_INPUT_TOO_LARGE` |
| Stan przekracza 4 MiB lub po kompresji nadal przekracza 512 KiB | `PYTHON_CHECKPOINT_TOO_LARGE` |
| Interpreter nie może przywrócić zapisanego stanu | `PYTHON_CHECKPOINT_INVALID`, nie można pominąć |
| Powiązana akcja lub jej zasoby nie są już dostępne dla tego uruchomienia | `SCRIPT_ACTION_UNAVAILABLE`, uruchomienie się kończy |
| Ponowienie nie może wykazać, że wcześniejszy zapis nie został wysłany | `SCRIPT_ACTION_RETRY_UNSAFE`, uruchomienie się kończy |
| Skrypt wyczerpuje limit czasu lub pamięci Pythona | `PYTHON_ERROR` |

::: app.workflows.python_actions.PythonActionsConfig
    options:
      show_bases: false

`code.python.simple` uruchamia krótki skrypt w sandboxie Monty, który nie ma systemu
plików, sieci i ma małą bibliotekę standardową. Skrypt czyta powiązane wartości jako
`args`, a jego ostatnie wyrażenie jest `result` kroku, które musi być wartością JSON.
Tylko liczy, więc jest `pure` i wymaga `code:execute`.

W edytorze skrypt kroku z kodem pisze się w edytorze kodu: Python albo
JavaScript podświetlony w obu motywach, Tab i Shift+Tab do wcięć, Enter
zachowujący wcięcie, nawiasy i cudzysłowy domykane podczas pisania, nawias przy
kursorze obrysowany razem z pasującym oraz klucze
powiązanego `args` podpowiadane po wpisaniu `args["` albo, w JavaScript, `args.`.
Esc, a potem Tab, opuszcza edytor. **Testuj krok** (Test step) uruchamia sam skrypt na tym, co
przekazały kroki przed nim.

`code.python.sandbox` uruchamia pełnego Pythona z pakietami i plikami runa na
połączeniu Docker (`sandboxd`) lub OpenSandbox organizacji i wymaga `sandbox:execute`. Skrypt znajduje pliki
wejściowe w `inputs`, zapisuje pliki do `outputs` i ustawia `result`. To trwałe
zadanie: pierwsze wysłanie uruchamia je w tle, a każde kolejne sprawdza je w tej samej
sesji, więc zrestartowany worker łączy się ponownie, zamiast uruchamiać je od nowa. Do
sandboxa nigdy nie trafia żadne poświadczenie platformy, a to, do czego skrypt sięga
poza swoimi plikami, zależy od konfiguracji runtime'u hosta - do niezaufanej pracy
wybierz runtime bez sieci.

W OpenSandbox pozostaw pole **Runtime** puste, aby użyć domyślnego obrazu
połączenia, lub wpisz nazwę obrazu. Obraz musi zawierać `python3`, powłokę
POSIX i standardowe narzędzia, takie jak `tail`, `nohup`, `find`, `wc`, `awk` i `stat`.
Użytkownik sandboxa potrzebuje prawa zapisu w `/workspace`. OpenSandbox ma
do 120 sekund na osiągnięcie gotowości. Ponowna próba może utworzyć sesję tylko
wtedy, gdy w poprzedniej próbie zapisano, że nie wysłano żądania jej utworzenia.
Jeśli takie żądanie mogło zostać wysłane, ponowne próby jedynie wyszukują
pierwotną sesję.

| Co się stało | Wynik |
|---|---|
| Wynik nie jest JSON-em | `PYTHON_OUTPUT_NOT_JSON` |
| Skrypt rzucił wyjątek albo przekroczył limit | `PYTHON_ERROR` |
| Zadanie przekroczyło `timeout_seconds` | `PYTHON_SANDBOX_TIMEOUT`, sesja wyczyszczona |
| Brak dostępnego połączenia Docker lub OpenSandbox | `SANDBOX_UNAVAILABLE` |
| Zapisał więcej niż 20 plików albo 100 MB albo wypisał więcej niż 10 MB | `PYTHON_OUTPUT_TOO_LARGE`, zmierzone w sandboksie, zanim cokolwiek zostanie pobrane, a sesja wyczyszczona |
| Host Docker odpowiedział, ale nie uruchomił sandboxa - nie może pisać do katalogu workspace albo obraz się nie zbudował | `SANDBOX_START_FAILED` z bezpieczną diagnozą; surowa odpowiedź pozostaje w logach hosta, ponawiane |
| Nie udało się połączyć z hostem lub odzyskać sesji OpenSandbox | `SANDBOX_UNREACHABLE`, ponawiane |

::: app.workflows.nodes.code_python_simple._handler.PythonSimpleConfig

::: app.workflows.nodes.code_python_sandbox._handler.PythonSandboxConfig

::: app.workflows.nodes.code_python_sandbox._handler.PythonSandboxOutput

## JavaScript { #javascript }

`code.javascript.sandbox` uruchamia JavaScript na Node jako to samo trwałe
zadanie, na połączeniu Docker lub OpenSandbox organizacji i wymaga `sandbox:execute`. Skrypt
jest ciałem funkcji asynchronicznej: czyta powiązane wartości jako `args`, swoje
pliki wejściowe w `inputs`, zapisuje pliki do `outputs`, może używać `await`, a
to, co zwróci przez `return`, jest `result` kroku - `null`, gdy nie zwraca
niczego. `require` ładuje moduły samego Node i to, co runtime ma zainstalowane.
W OpenSandbox użyj domyślnego obrazu połączenia lub wybierz obraz z Node.js
(`node`). Wymagane są te same narzędzia POSIX i prawo zapisu w `/workspace`.

Jego błędy są błędami sandboxa Pythona, nazwanymi dla JavaScriptu: rzucony błąd
to `JAVASCRIPT_ERROR`, wynik, który nie jest wartością JSON - funkcja, `BigInt` -
to `JAVASCRIPT_OUTPUT_NOT_JSON`, a limit czasu i limity wyjścia to
`JAVASCRIPT_SANDBOX_TIMEOUT` i `JAVASCRIPT_OUTPUT_TOO_LARGE`.

::: app.workflows.nodes.code_javascript_sandbox._handler.JavaScriptSandboxConfig

::: app.workflows.nodes.code_javascript_sandbox._handler.JavaScriptSandboxOutput

## workflow.run { #workflow-run }

**Run a workflow.** Uruchamia opublikowaną wersję innego workflow, zaczynającą się od
**Wywołany przez workflow**, z powiązanym `input`, tak jak działa ten przebieg. Krok
czeka, aż wywołany przebieg się skończy, i przekazuje jego `output` albo kończy się
błędem `CALLED_WORKFLOW_FAILED` z błędem wywołanego przebiegu; przy wyłączonym **Czekaj na zakończenie** (Wait for it to finish) od razu przekazuje uruchomiony przebieg. Wywołany przebieg jest
powiązany z krokiem i z łańcuchem tego przebiegu. Wywołanie workflow, który już działa
wyżej w łańcuchu, kończy się `WORKFLOW_CALL_LOOP`, a głębsze niż pięć wywołań -
`WORKFLOW_CALL_TOO_DEEP`. Przebieg testowy wersji roboczej naprawdę wywołuje
opublikowany workflow.

::: app.workflows.nodes.workflow_run._handler.WorkflowRunConfig

::: app.workflows.nodes.workflow_run._handler.WorkflowRunOutput

## Dodawanie węzła { #adding-a-node }

Węzeł to paczka w `backend/app/workflows/nodes/`: `__init__.py` rejestruje
`NodeDefinition`, `_handler.py` go implementuje, a `README.md` wyjaśnia, po co
istnieje. `load_builtins` importuje paczkę.
`tests/test_workflow_node_layout.py` pilnuje tego układu. Handler zwraca
`Completed`, `Waiting`, `Failed` albo `Uncertain` i nigdy nie rzuca wyjątku. Run,
dla którego działa, czyta z `app.services.workflow_execution.context.current()`.

Typowany węzeł deklaruje trzy modele Pydantic: konfigurację, ustawianą w edytorze i
zamrażaną przy publikacji; wejście, którego pola wypełniają bindingi; oraz wyjście, do
którego bindują się późniejsze kroki. `extra="forbid"` na każdym z nich trzyma literówkę
z dala od opublikowanego grafu. `retry_guarantee` wybierz według tego, co zrobiłoby
powtórzenie wywołania: `idempotent`, gdy handler sam czyni powtórzenie nieszkodliwym -
zapis do tabeli przekazuje `operation_key()` - `at_least_once`, gdy powtórzenie jest
dopuszczalne, i `none`, gdy nie jest. Węzeł, który czyta albo zapisuje zasób, deklaruje
`check_resources`, które publikacja uruchamia względem autora, a każdy run względem
swojego principala.

Konsola rysuje węzeł z jego definicji, z ikoną i odcieniem w
`frontend/src/components/workflows/node-visuals.ts`. Przetestuj handler bezpośrednio pod
kątem odmów i przeprowadź go raz przez `tests/integration/workflow_run_support.py`, żeby
jego konfiguracja, bindingi i wyjście zostały dowiedzione w prawdziwym runie.

::: app.workflows.contracts.definition.NodeDefinition
