---
title: "Reguły narzędzi"
description: "Wymagaj zgody człowieka na wybrane narzędzia we wszystkich agentach i workflow organizacji albo ich zabroń, bez względu na ustawienia agenta."
source_sha: "856e6e472e19"
---

# Reguły narzędzi { #tool-rules }

Autor agenta decyduje, które jego narzędzia [czekają na osobę](governance.md#approvals).
Reguła narzędzia decyduje o tym dla całej organizacji: „wysłanie maila poza firmę
zawsze wymaga człowieka” albo „żaden agent nie usuwa repozytorium”. Obowiązuje
każdego agenta i każdy workflow, bez względu na to, kto go zbudował, i żadne ich
ustawienie jej nie znosi.

Reguła może tylko zaostrzać. Mówi o narzędziu jedną z dwóch rzeczy:

- **`ask`** - każde wywołanie zatwierdza osoba.
- **`deny`** - wywołanie jest odrzucane. Nikt nie może go zatwierdzić i nic nie jest
  wysyłane.

Gdy jedno wywołanie obejmuje kilka reguł, wygrywa `deny`.

## Pisanie reguły { #writing-a-rule }

Regułami zarządza się przez API pod `/api/v1/tool-rules`. Może to robić członek z
uprawnieniem `tool_rules:manage`. Mają je role Właściciel (Owner) i Administrator
(Admin), a można je dać także własnej roli. Nie zawiera go żaden preset klucza API,
nawet **Pełny dostęp** (Full access): wybierz je w **Własny** (Custom). Żadne narzędzie
platformy nie zapisuje reguł, więc agent nie poluzuje własnych ograniczeń.

```json
{
  "decision": "ask",
  "tool": {
    "source": "mcp",
    "connection_id": "6b0f1c1e-3a53-4e0f-9a43-5a2f6f0a7c11",
    "tool": "send_email"
  },
  "when": [
    {"arguments": ["to", "cc", "bcc"], "test": "emails_outside", "values": ["acme.com"]}
  ]
}
```

Ta reguła pyta o `send_email`, gdy adres w `to`, `cc` lub `bcc` jest spoza `acme.com`.
Wiadomość do kolegi z pracy wychodzi tak jak dotąd.

`tool` wskazuje, czego dotyczy reguła:

| `source` | Co wskazuje |
|---|---|
| `capability` | Narzędzie dostarczane z AgenticOS, przez `capability_id` i id narzędzia. Agent, który zmienił nazwę narzędzia, nadal jest objęty |
| `mcp` | Narzędzie serwera MCP, przez `connection_id` organizacji albo przez `catalog_key` usługi |
| `platform` | Narzędzie [serwera MCP AgenticOS](mcp.md) |

Pomiń w środku pole `tool`, żeby objąć wszystkie narzędzia tej capability, serwera lub
platformy. Taka reguła nie przyjmuje warunków. Organizacja może mieć 200 reguł.

`GET /api/v1/tool-rules/tools` podaje, co reguła może wskazać: capability, wspólne
połączenia, których możesz używać, usługi z katalogu i platformę. Przy każdym narzędziu są
argumenty, które warunek potrafi porównać. Żaden serwer nie jest przy tym pytany o
narzędzia, więc połączenie, którego nikt nie przetestował, nie pokazuje żadnych. Własnych
połączeń członków nie ma na liście.

Przy `arguments_incomplete` narzędzie może przyjmować argumenty, których nie ma na liście:
nic ich nie opisuje albo schemat narzędzia jest za długi, żeby podać go w całości, lub
zawiera sam siebie. Warunek może wskazać także taki argument.

### Warunki { #conditions }

Reguła działa, gdy spełniony jest każdy wpis z `when`. W ramach jednego wpisu wystarczy
jeden pasujący argument. Kropka wchodzi do wnętrza obiektu, a listy są przeglądane w
całości: `message.recipients.address` odczytuje adres każdego odbiorcy.

| `test` | Spełniony, gdy |
|---|---|
| `emails_outside` | Adres nie należy do żadnej z podanych domen. `*.example.com` to każda subdomena. Liczy się też adres w cudzysłowie obok nazwy nadawcy |
| `matches` | Wartość pasuje do któregoś wzorca, bez względu na wielkość liter |
| `not_matches` | Wartość nie pasuje do żadnego wzorca, przy dokładnym porównaniu |

We wzorcu specjalny jest tylko znak `*`. Oznacza dowolny tekst.

Gdy AgenticOS nie może stwierdzić, czy warunek jest spełniony, reguła działa. Dotyczy to
także wiadomości bez odbiorcy przy `emails_outside`: odpowiedź może wziąć odbiorców z
wątku. Dotyczy to też wywołania, w którym jest za dużo do porównania, na przykład bardzo
długi tekst albo bardzo długa lista.

!!! warning "Żeby ograniczyć adresy, napisz, które są dozwolone"

    `matches` na adresie URL to lista tego, co zabronione, a jeden adres da się zapisać
    na wiele sposobów. Użyj `not_matches` z adresami, które dopuszczasz, zacznij każdy od
    `https://` i zakończ host ukośnikiem: `https://acme.com/*`. Bez tego ukośnika
    `https://acme.com*` dopuszcza też `acme.com.other.com`.

- W hoście wzorca `not_matches` znak `*` to tylko część hosta, więc
  `https://*.acme.com/*` nie dopuszcza `https://other.com/a.acme.com/`.
- Wzorzec bez `https://` jest porównywany z adresem URL od jego hosta. Wzorzec z
  `https://` nie obejmuje `http://`.
- Jeśli narzędzie przyjmuje adresy bez `https://`, wyglądają one jak zwykły tekst i
  wzorzec porównuje je jak tekst.

### Których serwerów dotyczy reguła { #which-server-a-rule-reaches }

Reguła o serwerze MCP podąża za serwerem, a nie za nazwą połączenia. Obejmuje też inne
połączenia z tym serwerem, także własne konta członków.

- **Jedno narzędzie** jest objęte w każdym połączeniu z tym samym hostem i portem.
- **Cały serwer** obejmuje każde narzędzie pod tym samym adresem. Końcówki `/mcp` i
  `/sse` to jeden adres. Pod inną ścieżką tego hosta reguła obejmuje narzędzia, które
  serwer miał przy jej zapisaniu albo ma teraz, bo firmowa bramka może udostępniać różne
  systemy pod różnymi ścieżkami. Obejmuje wszystkie, gdy ta lista nie jest znana albo gdy
  host należy do usługi z wbudowanego katalogu.
- **Usługa z katalogu** (`catalog_key`) obejmuje każde konto w tej usłudze oraz serwer
  dodany ręcznie pod jej hostem.

Reguła pamięta, gdzie był jej serwer. Gdy ktoś skieruje połączenie gdzie indziej, objęte
są oba adresy. Reguła trzyma 50 ostatnich, a pierwszy zawsze: adres, dla którego
powstała, albo - dla usługi bez adresu w katalogu - pierwszy, który opuściło wspólne
połączenie. Jeśli adres był pomyłką, usuń regułę i napisz ją od nowa.

Niektóre usługi nie mają stałego adresu, na przykład GitLab czy Snowflake. Reguła bierze
wtedy adresy wspólnych połączeń organizacji z tą usługą. Gdy nie ma ani wspólnego
połączenia, ani opublikowanego własnego serwera, serwer dodany przez kogoś ręcznie
**nie** jest objęty.

Własny serwer opublikowany jako usługa nie liczy się jako host z katalogu dla reguły o
jednym połączeniu, bo może stać za bramką. Reguła przez jego `catalog_key` obejmuje cały
host.

!!! note "Dwie rzeczy, których reguła nie widzi"

    Ten sam serwer pod inną domeną jest dla reguły innym serwerem. A gdy serwer zmieni
    nazwę narzędzia, reguła już go nie znajdzie: lista oznacza ją wtedy jako
    `tool_unknown`.

### Ostrzeżenia na liście { #warnings-in-the-list }

Reguła zapisuje się także wtedy, gdy czegoś w niej nie dało się sprawdzić, a lista mówi,
czego:

| Ostrzeżenie | Znaczenie |
|---|---|
| `server_removed` | Połączenie usunięto. Reguła nadal obejmuje inne połączenia z tym serwerem |
| `tool_unknown` | Serwer nie wypisał tego narzędzia. Reguła zostaje, bo inne konto na tym samym serwerze może je mieć |
| `tool_unchecked` | Narzędzia serwera nie są znane. Przetestuj połączenie, żeby sprawdzić nazwę. Reguła o całym serwerze zapisana przed pierwszym testem obejmuje cały host, także później |
| `argument_unknown` | Narzędzie nie ma już argumentu, który nazywa reguła, więc ten warunek jej nie zawęża |
| `arguments_unchecked` | Narzędzie nie opisuje swoich argumentów albo jego schemat jest za długi, żeby go odczytać, więc ich nazw nie sprawdzono. Przy za długim schemacie warunek nie zawęża reguły |
| `runs_locally` | Narzędzie może uruchamiać sam provider modelu. Reguła sprawia, że uruchamia je AgenticOS, zob. [niżej](#what-the-model-provider-runs) |

### Zobacz, co reguła zatrzyma, zanim ją zapiszesz { #before-you-save }

Rutyna albo workflow, które używały narzędzia bez pytania, zatrzymują się na regule od
chwili jej zapisania. Najpierw sprawdź, które to są:

- `POST /api/v1/tool-rules/preview` dla nowej reguły,
- `POST /api/v1/tool-rules/{id}/preview` dla zmiany reguły.

Wyślij to, co chcesz zapisać. Nic nie zostanie zapisane. Odpowiedź podaje w `items` każdą
aktywną rutynę i każdy opublikowany workflow, które dziś używają narzędzia bez pytania
kogokolwiek. Nie ma w niej tego, co już pyta, bo tam reguła niczego nie zmienia. Warunki
nie są porównywane z żadnym wywołaniem, więc na liście jest też to, czego wywołania mogą
ich nigdy nie spełnić.

Żeby część z tego działała dalej, wymień te pozycje w `keep` przy zapisie:

```json
{
  "decision": "ask",
  "tool": {
    "source": "mcp",
    "connection_id": "6b0f1c1e-3a53-4e0f-9a43-5a2f6f0a7c11",
    "tool": "send_email"
  },
  "keep": [
    {"kind": "routine", "id": "0b2d6f5e-8a0c-4c52-9a43-1f7a8e6d2c90", "review_token": "..."}
  ]
}
```

Każda staje się Twoją [zgodą](#standing-consent), więc potrzebujesz tego samego, co przy
każdej zgodzie. `can_consent` mówi, czy to masz. Jeśli pozycja wygląda inaczej, niż
w podglądzie, zapis jest odrzucany z kodem 409, nic się nie zapisuje, a odpowiedź podaje
tę pozycję.

| W odpowiedzi | Znaczenie |
|---|---|
| `suggested` | `false`, gdy zgoda pozwoliłaby na więcej niż dziś, bo część wywołań teraz pyta albo jest odrzucana |
| `follows_published_agent` | Używana jest opublikowana wersja agenta, więc zgoda obejmuje też instrukcje napisane później |
| `not_listed` | Ile jest ich jeszcze. Jeden podgląd pokazuje 500, a reszty reguła też dotyczy |
| `hidden` | Ile jest jeszcze takich, których nie możesz otworzyć. Reguła ich dotyczy |
| `unlisted_accounts` | Ile kont na serwerze nie ma znanych narzędzi. Przetestuj ich połączenia i sprawdź ponownie, bo tego, co ich używa, nie ma na liście |

Zmiana reguły kończy wszystkie zgody na nią. Podgląd zmiany pokazuje więc także to, co
działa na podstawie takiej zgody, a `keep` udziela nowej.

**Kto się dowiaduje.** Twórca każdej rutyny i osoba, która opublikowała każdy workflow
zatrzymany przez regułę, dostają jedno powiadomienie, najwyżej z pięcioma nazwami. Gdy
osoba publikująca odeszła z organizacji, dostaje je właściciel workflow. Powiadomienie nie
pokazuje warunków reguły.

Lista i powiadomienia obejmują tylko rutyny i workflow. Reguła obejmuje też czaty, kanały,
obserwacje i ewaluacje.

## Co obejmuje reguła { #what-a-rule-holds }

- **Każdego agenta**, gdziekolwiek działa: czat, kanały, głos, API, embedy, rutyny,
  obserwacje, ewaluacje i [tryb kodu](governance.md#code-mode). Jego delegatów też.
- **Kroki workflow, które wywołują narzędzie**:
  [**Wywołaj narzędzie MCP**](reference/workflow-nodes.md#mcp-call) (Call an MCP tool),
  także z zatwierdzaniem ustawionym na **Nigdy** (Never), oraz kroki
  [połączonych produktów](integrations.md), takich jak Gmail, Outlook, Slack, Teams czy
  Dysk Google. Tak samo objęte jest narzędzie wywołane z
  [kroku Python](reference/workflow-nodes.md#python) i agent w kroku agenta.
- **[Strony MCP Apps](mcp.md#pages-a-tool-comes-with)** w rozmowie, gdy wywołują
  narzędzia swojego serwera. Sama strona nadal się otwiera.

Nowa lub zmieniona reguła dociera do trwającego runu w ciągu około 10 sekund. Krok
workflow czyta reguły przed każdą próbą.

### Czego reguła nie obejmuje { #what-a-rule-does-not-hold }

Niektóre kroki workflow działają bez wywoływania narzędzia, więc żadna reguła nie może
ich wskazać:

- **Poczta, czat i powiadomienia** - `email.send`, `flow.await_reply`, `notification.send`,
  `outlook.message.mark` oraz kroki, które wysyłają przez
  [bota kanału](reference/workflow-nodes.md#channels) w Slacku, Teams, Telegramie,
  Mattermost lub WhatsAppie albo czytają jego kanały i członków (`slack.message.send`,
  `teams.message.update` i pozostałe).
- **Sieć** - `http.request`, `http.download`, `http.upload` i `webhook.respond`.
- **Tabele, wiedza i pamięć** - każdy krok `table.*`, `knowledge.add`,
  `knowledge.search` i `memory.observe`.
- **Pliki i kod** - kroki `file.*`, `convert.*`, `text.*` i `image.*`, same kroki z kodem
  oraz to, co robi skrypt w sandboksie.
- **Modele** - kroki `ai.*` i `decide.*`.

`workflow.run` też nie jest objęty, ale workflow, który uruchamia, już tak, tymi samymi
regułami. Żeby mieć kontrolę nad krokami powyżej, postaw przed nimi krok
[**Poproś o zatwierdzenie**](reference/workflow-nodes.md#human-approval) (Ask for
approval) albo ogranicz, kto może [edytować workflow](permissions.md).

### Co uruchamia provider modelu { #what-the-model-provider-runs }

Niektóre modele przeszukują sieć lub czytają stronę po stronie providera, gdzie nikogo
nie dałoby się zapytać. Reguła o takim narzędziu sprawia, że uruchamia je AgenticOS. Nie
musisz nic ustawiać.

Reguła dodana w trakcie pisania odpowiedzi nie zatrzymuje wyszukiwania, które provider
prowadzi na jej potrzeby. Działa od następnej odpowiedzi. Jeśli nie możesz czekać,
zatrzymaj run.

## Kto zatwierdza { #who-approves }

Tylko członek, który ma `approvals:decide` **w chwili decyzji**. W workflow prośba trafia
do osób zatwierdzających wskazanych w kroku albo, gdy krok nikogo nie wskazuje, do
wszystkich z tym uprawnieniem. Wskazana osoba, która straciła uprawnienie, nie może już
zdecydować.

Gdy reguła powstaje, a krok już czeka na odpowiedź, ta odpowiedź liczy się dla reguły
tylko wtedy, gdy udziela jej osoba z uprawnieniem. W innym razie krok pyta jeszcze raz:
wskazane w nim osoby, które mają uprawnienie, albo wszystkich, którzy je mają, gdy nie ma
go żadna z nich.

Prośba mówi, że wymaga jej organizacja. Odpowiedź liczy się raz:

- Nie da się jej zapamiętać dla czatu, a czat, który zatwierdza wszystko, i tak się tu
  zatrzymuje.
- Nie może jej udzielić [recenzent zatwierdzeń](governance.md#approval-reviewer) ani inny
  agent.
- W rozmowie głosowej rozmówca decyduje głosem, jeśli jest zalogowany i ma to
  uprawnienie. W przeciwnym razie agent mówi, że tutaj nie da się tego zrobić.
- Gdy nie ma kogo zapytać, na przykład gdy delegat pracuje w tle, wywołanie jest
  odrzucane.

Prośba w workflow pokazuje pierwsze 4000 znaków argumentów i informuje, gdy jest ich
więcej. Reguła `deny` zapisana po tym, jak ktoś zatwierdził wywołanie, nadal je
zatrzymuje.

Odrzucone wywołanie nie przerywa runu: agent dostaje o nim informację i odpowiada bez
niego. Krok workflow kończy się błędem `TOOL_DENIED_BY_ORGANIZATION`, który może obsłużyć
[gałąź błędu](reference/workflow-nodes.md#error-handling).

## Rutyna lub workflow bez pytania { #standing-consent }

Rutyna o 6 rano nie ma kogo zapytać. Osoba, która może zatwierdzać, może więc wyrazić
zgodę **raz**: na jedno narzędzie, w jednej rutynie albo w jednej opublikowanej wersji
workflow. Czaty pytają zawsze.

| | Rutyna | Workflow |
|---|---|---|
| Zgoda dotyczy | Rutyny w obecnym kształcie | Jednej opublikowanej wersji |
| Kończy się, gdy | Zmieni się to, co robi rutyna | Opublikowana zostanie nowa wersja, która potrzebuje własnej zgody |
| Kto widzi listę | Jej twórca oraz członek, który może zobaczyć jej agenta i ma `approvals:decide` lub `tool_rules:manage` | Członek, który może edytować workflow albo może go zobaczyć i ma jedno z tych dwóch uprawnień |
| API | `/agents/{id}/triggers/{id}/rule-consents` | `/workflows/{id}/versions/{id}/rule-consents` |

Żeby wyrazić zgodę, trzeba mieć `approvals:decide`, być zalogowanym w konsoli, a
organizacja musi mieć włączone ustawienie, które [pozwala zatwierdzać z
góry](governance.md#how-much-one-conversation-wants-to-be-asked). Klucz API ani agent nie
może jej wyrazić. Zgodę może cofnąć każdy, kto widzi listę. Jednorazowe przypomnienie
należy tylko do jego twórcy.

Zgoda odpowiada wyłącznie na regułę. Jeśli pyta też autor agenta, połączenie albo krok
workflow, wywołanie nadal czeka, a lista mówi, które kroki tak robią.

### W workflow { #consent-in-a-workflow }

`GET /workflows/{id}/rule-consents` wypisuje narzędzia wersji roboczej objęte regułą. Te,
na które się zgadzasz, wyślij jako `rule_consents` przy publikacji albo wyraź zgodę na
wersję później. Publikacja udaje się w całości albo wcale: jeśli jednej zgody nie można
udzielić, wersja nie powstaje, a odpowiedź nazywa pole. Testowy run wersji roboczej
zawsze pyta.

- Agent w kroku działa z własnymi narzędziami i z narzędziami swoich delegatów. Jeśli
  krok podąża za opublikowaną wersją agenta, zgoda obejmuje też instrukcje napisane
  później. Przypnij wersję, żeby trzymać je razem. To samo dotyczy rutyny.
- Krok Python może wybrać narzędzie MCP lub agenta dopiero w trakcie działania. Lista
  podaje takie kroki w `open_steps`, bo zgoda obejmuje także je.
- Workflow uruchomiony przez inny workflow korzysta ze zgód własnej wersji.

!!! warning "Publiczny workflow wysyła to, co wpiszą obcy"

    Workflow dostępny przez publiczny link, formularz lub webhook też działa ze swoimi
    zgodami. Wysyła wtedy bez pytania wszystko, co wpisze ktoś obcy. Przy ważnych
    narzędziach ustaw w regule `every_time`.

`"every_time": true` sprawia, że reguła pyta przy każdym wywołaniu, także w rutynach i
workflow. Żadna zgoda na nią nie działa, również udzielona wcześniej.

### Prośba o zgodę { #asking-for-a-consent }

Twórca rutyny albo osoba edytująca workflow często nie może wyrazić zgody. Może jednak
poprosić tych, którzy mogą: `POST` na adres listy z `/request` na końcu, z zalogowanej
sesji w konsoli. Każdy, kto ma `approvals:decide` i może otworzyć agenta albo workflow,
dostaje powiadomienie. Mówi ono, kto prosi, o jakie narzędzia i w której rutynie albo
workflow. Nie pokazuje warunków reguły. Kto straci jedno z tych uprawnień, już go nie widzi.

O tę samą listę można poprosić raz dziennie, a jedna osoba może prosić 10 razy na godzinę.
Gdy nie ma na co się zgodzić albo nie ma kogo poprosić, prośba jest odrzucana, a `reason`
mówi dlaczego.

### Co kończy zgodę { #what-ends-a-consent }

- **Zmiana reguły**, dowolna, albo jej usunięcie.
- **Połączenie prowadzi do innego serwera.** Gdy wróci do pierwszego, zgoda znów się
  liczy, chyba że ktoś udzielił nowej albo ją cofnął. Nowy token albo inne konto na tym
  samym serwerze **nie** kończą zgody. [Ślad audytowy](governance.md#audit) zapisuje taką
  zmianę jako `mcp_connection.updated`.
- **Organizacja wyłącza** zatwierdzanie z góry. Po ponownym włączeniu zgody znów się
  liczą.

Zgoda nie kończy się, gdy odchodzi osoba, która jej udzieliła. W
[środowisku](environments.md) z połączeniem testowym zgoda dotyczy tego połączenia.

Lista pokazuje host serwera także dla prywatnego konta twórcy, żeby osoba decydująca
wiedziała, dokąd trafiają dane. Nie pokazuje nazwy konta.

[Przegląd dostępu](governance.md#routine-access) rutyny mówi, których prywatnych kont twórcy
i których ich narzędzi może ona używać. Pozostałych nie ma na liście ani w podglądzie, bo
żadne uruchomienie ich nie wywoła.

## Co jest zapisywane { #what-is-recorded }

Każda reguła napisana, zmieniona lub usunięta trafia do
[śladu audytowego](governance.md#audit) (`tool_rule.created`, `tool_rule.updated`,
`tool_rule.deleted`) razem z całą treścią, a przy zmianie także z poprzednią. Tak samo
każda zgoda udzielona lub cofnięta (`tool_rule.consent_given`,
`tool_rule.consent_revoked`), z narzędziem, hostem serwera oraz rutyną albo wersją
workflow. Jest tam też prośba o zgodę (`tool_rule.consent_requested`), z narzędziami
i liczbą poproszonych osób.

Wywołanie wykonane na podstawie zgody widać wśród zatwierdzeń, z argumentami i osobą,
która się zgodziła. Jest tam też wywołanie agenta odrzucone przez regułę. Jest i takie,
które wstrzymano, bo tuż przed wykonaniem zmieniły się reguły albo cofnięto zgodę. Żadne z
tych dwóch się nie wykonało i nie wskazuje osoby. Odrzucony krok workflow pokazuje swój
błąd w runie. Odrzucone wywołanie ze strony MCP App dostaje odpowiedź na stronie i nie
jest zapisywane.
