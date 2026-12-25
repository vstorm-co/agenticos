---
source_sha: "69dc06b362f0"
---

# Katalog capability { #the-capability-catalog }

Wszystko, co agent potrafi _zrobić_, pochodzi z jednego z dwóch miejsc: z
capability zarejestrowanej w kodzie tego deploymentu albo z
[serwera MCP](../mcp.md), który ktoś podłączył. Ta strona jest pierwszą z tych
list.

Capability to jednostka, którą warto włączyć albo wyłączyć — jedna pozycja w
Builderze, jeden wpis w specu. Celowo nie jest to „narzędzie": wyszukiwanie w
bazie wiedzy to jedna decyzja osoby konfigurującej agenta, a to, czy wystawia
dziś jedną funkcję, a za miesiąc trzy, nie jest jej problemem. Capability
obejmują też rzeczy, które nie są narzędziami w ogóle — dlatego `thinking` i
`clock` figurują tutaj bez żadnych narzędzi.

!!! note "API jest źródłem prawdy, ta strona jest tylko migawką"

    `GET /api/v1/agents/capabilities` zwraca rejestr w takim stanie, w jakim jest
    w działającym deploymencie, łącznie ze wszystkim, co dodano po napisaniu tej
    strony. Builder rysuje swój wybór i formularze konfiguracji z tej odpowiedzi.
    Jeśli oba źródła się różnią, rację ma API.

Builder wyjaśnia capability w języku konsoli i grupuje je według zadań: codzienna praca, wiedza i pamięć, research w sieci, wyniki, delegowanie, automatyzacja i kanały. W każdej grupie najpierw są włączone capability, potem zalecane. Zaawansowane ustawienia runu są zwinięte na końcu i otwierają się podczas wyszukiwania. Te grupy UI nie zmieniają kategorii rejestru ani zapisanych identyfikatorów capability.

**Delegowanie do agentów** obejmuje subagentów, **Claude Code i Codex** (`coding_agent`) oraz **Inne zainstalowane agenty** (`external_acp`). Przekazują one zadania do innego harnessu; wybór modelu subskrypcji zachowuje runtime Pydantic AI i narzędzia AgenticOS. Coding Agent pozostaje włączony w domyślnym szablonie AgenticOS.

W ustawieniach capability limity, czasy życia cache, prompty i inne strojenie są
zwinięte pod **Ustawieniami zaawansowanymi**, które otwierają się same, gdy
któreś z nich zostało ustawione.

Capabilities, które ma agent startowy - szablon **AgenticOS**, który świeża
organizacja dostaje przy pierwszym uruchomieniu - mają odznakę **Polecane**, a
agent utworzony przez **Nowy agent** (New agent) startuje dokładnie z nimi włączonymi i
skonfigurowanymi tak, jak konfiguruje je szablon, razem z instrukcjami, skillami,
narzędziami platformy i budżetem szablonu. Jego autor wyłącza to, czego agent nie
powinien robić.

Niezależnie od tego, z jakimi capabilities agent skończy, każdy run dostaje w
instrukcjach, pod **Your setup**, listę tych, które ma, i tych, których nie ma -
więc opisuje tylko to, co potrafi, i mówi, co trzeba by włączyć do reszty. Agent
ze skillami słyszy na końcu, pod **Your skills**, że skill, którego dotyczy
pytanie, otwiera przez `read_skill`; prośba o skill kartą dostaje w
odpowiedzi właśnie to.

Gdy prośba wymaga capability, której agent nie ma, pokazuje w czacie kartę z
nią i z powodem. Ktoś, kto może edytować agenta, włącza ją z karty - powiązaną
tak, jak wiąże ją agent startowy, i sprawdzoną tak, jak sprawdza publikacja.
Publikuje się od razu tylko wtedy, gdy w szkicu nie było nic nieopublikowanego,
a ta osoba może publikować; inaczej czeka w szkicu na Builder. Każdy inny prosi
z karty właściciela agenta, a właściciel dostaje powiadomienie, które otwiera
Toolbox agenta.

Dwie z nich zależą od tego, co uruchamia wdrożenie. Przestrzeń robocza to
kontener w usłudze sandbox samego wdrożenia, którą bootstrap i pierwsza publikacja
rejestrują jako domyślną dla organizacji; bez niej przechowuje tylko pliki.
Przeglądarka jest kierowana do usługi przeglądarki wdrożenia
(`BROWSER_SIGN_IN_CDP_URL`) i pomijana, gdy jej nie ma.

## Błędy narzędzi i odzyskiwanie działania { #tool-errors-and-recovery }

W runach tekstowych błędy walidacji, niedostępne narzędzia i nieoczekiwane błędy
wykonania zwracają obiekt `error` z polami `id`, `code`, `tool`, `execution`,
`message`, `issues` i `recovery`. Problemy walidacji
wskazują `field`, walidacyjny `code` i `expected_type`, wraz z komunikatem lub
przykładem poprawki. ID workflow musi być UUID zwróconym przez wyszukiwanie
workflow; tablicę nazw pól podaje się jako `["name", "primary_ip"]`, a nie tekst
rozdzielony przecinkami.

`execution` ma wartość `not_started`, gdy walidacja lub rejestracja odrzuci wywołanie
przed uruchomieniem, `started`, gdy rozpoczęcie zostało ustalone, i `unknown`, gdy
błąd pozostawia wynik niepewny. Przekroczenie czasu po wywołaniu nie dowodzi, że
działanie się nie powiodło. Sprawdź stan wykonania przed ponowną próbą.

| Kod błędu | Dalsze działanie |
| --- | --- |
| `invalid_arguments` | `correct_arguments`: popraw wskazane pole przed ponowną próbą. |
| `tool_unavailable` | `rediscover_tools`: znajdź narzędzia i sposoby wywołania dostępne w tym kontekście. |
| `capacity_reached` | `stop`: platforma osiągnęła limit pojemności i nic się nie uruchomiło; powiedz osobie, co zaleca błąd. |
| `permission_denied` | `stop`: wyjaśnij odmowę. |
| `transient_failure` | `retry`, gdy wynik jest znany, a kolejna próba bezpieczna; w innym przypadku `inspect_execution_status`. |
| `execution_unknown` | `inspect_execution_status`: najpierw ustal wynik istniejącego działania. |

Jeśli reguła obszaru roboczego odrzuci ścieżkę przed uruchomieniem narzędzia,
narzędzie zwraca `permission_denied` z `execution: not_started`.
Operacja zostaje zatrzymana, a agent może wyjaśnić użytkownikowi przyczynę odmowy.

Wyszukanie narzędzia nie sprawia, że każdą zwróconą nazwę można wywołać bezpośrednio.
Błąd rejestracji oznacza niedostępność narzędzia w bieżącym kontekście wywołania;
nie dowodzi braku uprawnień użytkownika. Środowisko wykonawcze podaje obsługiwany
sposób wywołania tylko wtedy, gdy może go ustalić. Instrukcje odzyskiwania każą
agentowi korzystać z tego sposobu, poprawiać konkretne argumenty i trzymać się
zadania: nieudane wyszukanie workflow nie uzasadnia przeszukiwania systemu plików.

Ten sam ustrukturyzowany błąd trafia do modelu i zapisanego transkryptu po wznowieniu
zatwierdzonego wywołania. Nieoczekiwane wyjątki ujawniają zwięzłe wyjaśnienie i typ
wyjątku, gdy jest to bezpieczne; niezaufane komunikaty usług zewnętrznych i wewnętrzne
ślady stosu pozostają w logach serwera. Użyj `id` błędu, aby znaleźć szczegółowy wpis.

Gdy `run_code` zgłasza błąd zagnieżdżonego narzędzia, `cause_tool` i `cause_execution`
wskazują to wywołanie i określają, czy się rozpoczęło. Identyfikator błędu i problemy
pól przechodzą przez granicę sandboxa. Nieznany wynik zewnętrznego wywołania nadal
wymaga sprawdzenia wcześniejszych działań przed ponownym uruchomieniem skryptu.

Brakujące wymagane pola są wskazywane osobno. Ograniczenia wartości podają dozwolone
opcje, granice liczbowe, liczbę elementów lub wymaganą długość. Walidacja argumentów
MCP korzysta z udostępnionego schematu bez pobierania odwołań zewnętrznych.
Sprawdzanie schematu działa w osobnych procesach z ograniczoną współbieżnością
i limitem czasu. Nieprawidłowy, nierozwiązywalny lub rekurencyjny schemat oraz
przekroczenie limitu czasu zwracają `tool_unavailable` przed wywołaniem narzędzia.

Błędy kompilatora zachowują bezpieczną diagnostykę i dostępną lokalizację w kodzie,
w tym identyfikator nierozpoznanej nazwy. Diagnostyka pomija surowy kod źródłowy,
wewnętrzne ślady stosu i dowolne komunikaty wyjątków.

Czyszczenie wyników narzędzi zachowuje kontrolowane struktury błędów, nawet gdy
skonfigurowana liczba zachowywanych wyników wynosi zero. Podsumowania i przesuwane
okna nadal mogą ograniczać starsze wymiany.

Wyczerpanie budżetu, blokady guardraili, zatrzymanie pętli i limity użycia modelu
nadal kończą wykonanie i zachowują dotychczasowe rozliczanie. Tryb kodu zachowuje te
zatrzymania po przejściu przez granicę sandboxa.

## Co jest dostarczane { #what-ships }

| id | Nazwa | Kategoria | Narzędzia | Zakres | Klucz | Głos |
| --- | --- | --- | --- | --- | --- | --- |
| `knowledge` | Wyszukiwanie wiedzy | wiedza | `search_documents`, `view_picture`, `read_document` | `knowledge:read` | — | bez zmian |
| `skills` | Skille | wiedza | `read_skill_resource` | `knowledge:read` | — | dostosowana |
| `context` | Kontekst | wiedza | `list_context`, `read_context` | — | — | bez zmian |
| `memory_files` | Pamięć | wiedza | `list_memory`, `read_memory`, `write_memory`, `edit_memory`, `delete_memory`, `remember`, `recall`, `correct_memory`, `share_memory` | — | — | bez zmian |
| `conversation_search` | Poprzednie rozmowy | wiedza | `search_conversations`, `read_conversation` | `conversations:read` | — | bez zmian |
| `workflows` | Workflowy | automatyzacja | `list_workflows`, `run_workflow`, `get_workflow_run` | `workflows:run` | — | bez zmian |
| `web_research` | Wyszukiwanie w internecie | badania | `web_search` | `web:read` | dla usług płatnych | bez zmian |
| `web_fetch` | Czytanie stron | badania | `web_fetch` | `web:fetch` | — | bez zmian |
| `browser_use` | Przeglądarka | badania | `browse_web`, `browser_open`, `browser_new_tab`, `browser_tabs`, `browser_switch_tab`, `browser_close_tab`, `browser_read`, `browser_click`, `browser_type`, `browser_select`, `browser_scroll`, `browser_back` | `web:browse` | przez dodatek `browser` | przekazana |
| `computer_use` | Obsługa komputera | badania | `computer_screenshot`, `computer_act`, `computer_apps`, `computer_save_screenshot` | `computer:use` | dla daemona | przekazana |
| `code_execution` | Obliczenia | analiza | `run_python` | `code:execute` | — | bez zmian |
| `mirage` | Wirtualny terminal | analiza | `mirage_ls`, `mirage_read_file`, `mirage_glob`, `mirage_grep`, `mirage_write_file`, `mirage_edit_file`, `mirage_execute` | — | dla każdego folderu, przez extra `mirage` | przekazana |
| `charts` | Wykresy | analiza | `create_chart` | — | — | bez zmian |
| `visuals` | Wizualizacje | analiza | `draw`, `revise_visual`, `list_visuals`, `read_visual`, `preview_visual` | — | — | bez zmian |
| `image_generation` | Generowanie obrazów | analiza | `generate_image` | — | wymagany | bez zmian |
| `text_to_speech` | Zamiana tekstu na mowę | analiza | `generate_speech` | — | wymagany | bez zmian |
| `video_generation` | Generowanie wideo | analiza | `generate_video` | — | wymagany | przekazana |
| `coding_agent` | Coding agent | analiza | `run_coding_agent` | `sandbox:execute` | wymagany | przekazana |
| `monitor` | Obserwuj polecenie | analiza | `start_monitor`, `list_monitors`, `stop_monitor` | `sandbox:execute` | — | przekazana |
| `github_git` | Git dla GitHuba | analiza | `git_clone`, `git_fetch`, `git_push` | `sandbox:execute` | własne połączenie GitHub osoby | bez zmian |
| `subagents` | Subagenci | rozumowanie | `task`, `check_task`, `wait_tasks`, `list_active_tasks`, `answer_subagent`, `send_message_to_subagent`, `soft_cancel_task`, `hard_cancel_task`, `create_agent`, `delegate` | `agents:delegate` | — | przekazana |
| `background_tasks` | Tematy w tle | reasoning | `start_background_task`, `list_background_tasks`, `stop_background_task` | — | — | przekazywane |
| `planning` | Planowanie | rozumowanie | `write_plan`, `read_plan`, `add_task`, `update_task_status`, `update_task_statuses`, `remove_task`, `add_subtask`, `set_dependency`, `get_available_tasks` | — | — | bez zmian |
| `thinking` | Myślenie | rozumowanie | brak, celowo | — | — | odwzorowana |
| `system_reminders` | Przypomnienia instrukcji | rozumowanie | brak, celowo | — | — | bez efektu |
| `tool_search` | Wyszukiwanie narzędzi | użytkowe | brak, celowo | — | — | pominięta |
| `clock` | Data i godzina | użytkowe | brak, celowo | — | — | bez zmian |
| `guardrails` | Zabezpieczenia | użytkowe | brak, celowo | — | — | na transkrypcjach |
| `compaction` | Długie rozmowy | użytkowe | brak, celowo | — | — | bez efektu |
| `media` | Odciążenie z obrazów | użytkowe | brak, celowo | — | — | bez efektu |
| `run_limits` | [Limity runa](#run-limits) | użytkowe | brak, celowo | — | — | bez efektu |
| `require_verification` | [Wymagana weryfikacja](#require-verification) | użytkowe | brak, celowo | — | — | bez efektu |
| `completion_check` | [Kontrola ukończenia](#completion-check) | użytkowe | brak, celowo | — | — | bez efektu |
| `tool_output_limits` | Limity wyników narzędzi | użytkowe | `read_tool_result` | — | — | bez zmian |
| `history_shelf` | [Półka historii](#history-shelf) | użytkowe | `recall_tool_call` | — | — | bez zmian |
| `artifacts` | Aplikacje | użytkowe | `publish_artifact`, `read_artifact`, `list_artifacts`, `preview_artifact`, `export_artifact`, `share_artifact` | — | — | bez zmian |
| `channel_tools` | Informacje o kanale czatu | kanały | `get_channel_info`, `list_channel_members`, `search_channels`, `read_channel_history`, `send_channel_file` | — | — | niedostępna |
| `phone_calls` | [Połączenia telefoniczne](../voice.md#telephone-calls) | channels | `get_phone_contact_policy`, `call_me`, `list_phone_transfer_contacts`, `transfer_phone_call`, `end_phone_call` | `endpoint_id` | — | — |
| `ask_user` | Pytania do użytkownika | narzędzia | `ask_user_question` | — | — | na ekranie |
| `drafts` | Wersje robocze | narzędzia | `write_draft` | — | — | niedostępna |
| `follow_ups` | Następne kroki | narzędzia | `offer_buttons`, `suggest_next_steps`, `propose_setup` | — | — | niedostępna |

Siedem z nich celowo nie ma narzędzi. `thinking` zmienia sposób, w jaki model
pracuje, a nie to, do czego sięga, `clock` dodaje do instrukcji dzień tygodnia, datę i godzinę,
`tool_search` wnosi swoją funkcję wyszukiwania dopiero wtedy, gdy opakuje zestaw
narzędzi zawierający narzędzia odroczone — w izolacji nie deklaruje niczego —
`guardrails` bada i przepisuje tekst płynący przez run, `compaction` przepisuje
historię, którą niesie żądanie, `media` przepisuje to, jak _zapisywana_ jest
skompaktowana historia, a `system_reminders` dokleja tekst sterujący na końcu
żądania.

`run_limits`, `require_verification` i `completion_check` też ich nie mają: trzymają run w limitach i kontrolach.

Żadna z tej siódemki nie zostawia niczego, co człowiek mógłby
zatwierdzić, więc żadna nie deklaruje narzędzia. Capability, która naprawdę nie
ma narzędzi, mówi to przez `tools=()`, a nie przez pominięcie argumentu — zobacz
[Dodaj capability](../howto/add-capability.md).

**Ta kolumna mówi, co capability deklaruje, a to nie zawsze jest to, co dostaje
model.** Delegowanie jest jedynym miejscem, w którym jedno różni się od drugiego:
`create_agent` i `delegate` pojawiają się tylko przy `allow_dynamic`, a
`answer_subagent` nie pojawia się nikomu — oba wyjaśnione niżej w sekcji
[Delegowanie](#delegation).

**Kolumna Głos mówi, co capability robi w [rozmowie głosowej](../voice.md#what-a-call-can-use).**
_Bez zmian_ działa tak samo. _Dostosowana_: skille ładują się na żądanie jako
instrukcje, bez narzędzia do ich czytania. _Pominięta_: wyszukiwanie narzędzi
daje rozmowie jej narzędzia MCP bezpośrednio, bo narzędzia rozmowy są ustalane
w chwili połączenia. _Odwzorowana_: myślenie staje się własnym ustawieniem
rozumowania modelu realtime. _Przekazana_ działa w modelu tekstowym
agenta, któremu rozmowa przekazuje zadanie
([Przekazywanie pracy](../voice.md#handing-work-off)); karta Głos (Voice) w
Builderze wymienia je dla agenta, który je ma, tak jak pracę w trakcie narzędzi,
która tylko wysyła przekazane narzędzie w tło. _Na ekranie_ zadaje pytania na
karcie w widoku rozmowy w `/chat`. Podgląd kanału czatu jest _niedostępny_, bo
rozmowy nigdy nie prowadzi się w kanale, i tak samo Następne kroki - rozmowa
głosowa nie ma gdzie pokazać ich przycisków. _Bez efektu_ oznacza trzy capability, które działają na żądaniach
do modelu w tekstowym runie i na ich zapisanej historii, a tych rozmowa nie
wysyła.

Guardraile sprawdzają transkrypcje rozmowy. Wynik narzędzia jest sprawdzany i
blokowany, zanim agent go przeczyta; sprawdzeniem przed wykonaniem narzędzia
jest zatwierdzenie, dla narzędzi, które go wymagają. Guardraile nie sprawdzają
argumentów narzędzia. API katalogu podaje, jak każda capability bierze udział w rozmowie, w polu
`voice`: `live` na własnym modelu rozmowy, `hand_off` albo `never`.

**Jedna z nich w ogóle nie jest w Toolboksie.** `channel_tools` wybiera się
osobno dla każdego powiązanego bota, w sekcji _Where this agent is available_, a
publikacja odrzuca spec, który próbuje ją nieść — zobacz
[Podgląd kanału czatu](#chat-channel-lookup).

## Co uruchamia eval { #what-an-eval-runs }

Eval uruchamia agenta naprawdę, więc wykonuje narzędzie tylko wtedy, gdy czyta
ono własne dane tego wdrożenia albo sięga do połączenia testowego
[środowiska](../environments.md#in-an-eval). Każda capability deklaruje, które z
jej narzędzi tylko czytają — `read_only`, obok `side_effecting` — a narzędzie,
które niczego nie deklaruje, zapisuje. Oto narzędzia, które zapisują i które eval
wstrzymuje i zapisuje:

| id | Narzędzia, które zapisują |
| --- | --- |
| `artifacts` | `publish_artifact`, `export_artifact`, `share_artifact` |
| `ask_user` | `ask_user_question` |
| `background_tasks` | `start_background_task`, `list_background_tasks`, `stop_background_task` |
| `browser_use` | `browse_web`, `browser_open`, `browser_new_tab`, `browser_tabs`, `browser_switch_tab`, `browser_close_tab`, `browser_read`, `browser_click`, `browser_type`, `browser_select`, `browser_scroll`, `browser_back` |
| `channel_actions` | `react_to_chat_message`, `send_chat_message` |
| `coding_agent` | `run_coding_agent` |
| `computer_use` | `computer_screenshot`, `computer_act`, `computer_apps`, `computer_save_screenshot` |
| `drafts` | `write_draft` |
| `excel` | `excel_append_rows` |
| `external_acp` | `run_acp_agent`, `inspect_acp_agent` |
| `follow_ups` | `offer_buttons`, `suggest_next_steps`, `propose_setup` |
| `gmail` | `gmail_create_draft`, `gmail_modify_labels`, `gmail_send_message` |
| `google_calendar` | `google_calendar_create_event`, `google_calendar_update_event` |
| `google_docs` | `google_docs_batch_update`, `google_docs_create` |
| `google_drive` | `google_drive_copy_file`, `google_drive_upload_file` |
| `google_sheets` | `google_sheets_append_rows`, `google_sheets_batch_update`, `google_sheets_create`, `google_sheets_update_cells` |
| `google_slides` | `google_slides_batch_update`, `google_slides_create` |
| `image_generation` | `generate_image` |
| `memory_files` | `write_memory`, `edit_memory`, `delete_memory`, `remember`, `correct_memory`, `share_memory` |
| `microsoft_files` | `microsoft_files_upload_file` |
| `mirage` | `mirage_ls`, `mirage_read_file`, `mirage_glob`, `mirage_grep`, `mirage_write_file`, `mirage_edit_file`, `mirage_execute` |
| `github_git` | `git_clone`, `git_fetch`, `git_push` |
| `monitor` | `start_monitor`, `list_monitors`, `stop_monitor` |
| `odoo_accounting` | `odoo_accounting_create_invoice_lines`, `odoo_accounting_create_invoices`, `odoo_accounting_post_invoices`, `odoo_accounting_update_invoice_lines`, `odoo_accounting_update_invoices` |
| `odoo_contacts` | `odoo_contacts_create_contacts`, `odoo_contacts_update_contacts` |
| `odoo_crm` | `odoo_crm_create_leads`, `odoo_crm_update_leads` |
| `odoo_inventory` | `odoo_inventory_confirm_transfers`, `odoo_inventory_create_moves`, `odoo_inventory_create_products`, `odoo_inventory_create_transfers`, `odoo_inventory_reserve_transfers`, `odoo_inventory_update_moves`, `odoo_inventory_update_products`, `odoo_inventory_update_transfers`, `odoo_inventory_validate_transfers` |
| `odoo_projects` | `odoo_projects_create_projects`, `odoo_projects_create_tasks`, `odoo_projects_update_projects`, `odoo_projects_update_tasks` |
| `odoo_sales` | `odoo_sales_confirm_orders`, `odoo_sales_create_order_lines`, `odoo_sales_create_orders`, `odoo_sales_update_order_lines`, `odoo_sales_update_orders` |
| `outlook_calendar` | `outlook_calendar_create_event`, `outlook_calendar_update_event` |
| `outlook_mail` | `outlook_mail_create_draft`, `outlook_mail_send_mail` |
| `phone_calls` | `get_phone_contact_policy`, `list_phone_transfer_contacts`, `call_me`, `transfer_phone_call`, `end_phone_call` |
| `sandbox` | `write_file`, `edit_file`, `execute` |
| `slack` | `slack_open_dm`, `slack_post_message`, `slack_react` |
| `teams` | `teams_post_channel`, `teams_post_message` |
| `text_to_speech` | `generate_speech` |
| `video_generation` | `generate_video` |
| `visuals` | `draw`, `revise_visual`, `read_visual` |
| `word` | `word_write_document` |
| `workflows` | `run_workflow` |

Każde inne narzędzie powyżej tylko czyta, ale samo czytanie nie wystarcza, by
działać w evalu. Eval uruchamia tekst, którego nikt jeszcze nie przejrzał —
warianty Improve, zmianę skilla w trakcie sprawdzania — a odczyt nadal może
wynieść poza wdrożenie to, co model w niego włoży. Dlatego eval uruchamia odczyt
tylko wtedy, gdy jest on na spisanej liście odczytów, które zostają w środku
(`LIVE_IN_ISOLATION` w `app/agents/isolation.py`), a te wstrzymuje i zapisuje z
powodem `external`:

| id | Narzędzia, które tylko czytają, a mimo to są wstrzymywane |
| --- | --- |
| `artifacts` | `preview_artifact` |
| `channel_actions` | `list_chat_connections`, `find_chat_channels`, `read_chat_messages` |
| `channel_tools` | `get_channel_info`, `list_channel_members`, `search_channels`, `read_channel_history`, `send_channel_file` |
| `excel` | `excel_list_sheets` |
| `gmail` | `gmail_list_labels`, `gmail_read_message`, `gmail_read_thread`, `gmail_search_threads` |
| `google_calendar` | `google_calendar_free_busy`, `google_calendar_list_events` |
| `google_docs` | `google_docs_read` |
| `google_drive` | `google_drive_file_metadata`, `google_drive_read_file`, `google_drive_search_files` |
| `google_sheets` | `google_sheets_read`, `google_sheets_read_range` |
| `google_slides` | `google_slides_read` |
| `imap_mail` | `imap_mail_read_message`, `imap_mail_search_messages` |
| `microsoft_files` | `microsoft_files_list_children`, `microsoft_files_read_file`, `microsoft_files_read_metadata`, `microsoft_files_search_files` |
| `odoo_accounting` | `odoo_accounting_fields_invoice_lines`, `odoo_accounting_fields_invoices`, `odoo_accounting_read_invoice_lines`, `odoo_accounting_read_invoices`, `odoo_accounting_search_invoice_lines`, `odoo_accounting_search_invoices` |
| `odoo_contacts` | `odoo_contacts_fields_contacts`, `odoo_contacts_read_contacts`, `odoo_contacts_search_contacts` |
| `odoo_crm` | `odoo_crm_fields_leads`, `odoo_crm_read_leads`, `odoo_crm_search_leads` |
| `odoo_inventory` | `odoo_inventory_fields_moves`, `odoo_inventory_fields_products`, `odoo_inventory_fields_stock_levels`, `odoo_inventory_fields_transfers`, `odoo_inventory_read_moves`, `odoo_inventory_read_products`, `odoo_inventory_read_stock_levels`, `odoo_inventory_read_transfers`, `odoo_inventory_search_moves`, `odoo_inventory_search_products`, `odoo_inventory_search_stock_levels`, `odoo_inventory_search_transfers` |
| `odoo_projects` | `odoo_projects_fields_projects`, `odoo_projects_fields_tasks`, `odoo_projects_read_projects`, `odoo_projects_read_tasks`, `odoo_projects_search_projects`, `odoo_projects_search_tasks` |
| `odoo_sales` | `odoo_sales_fields_order_lines`, `odoo_sales_fields_orders`, `odoo_sales_read_order_lines`, `odoo_sales_read_orders`, `odoo_sales_search_order_lines`, `odoo_sales_search_orders` |
| `outlook_calendar` | `outlook_calendar_free_busy`, `outlook_calendar_list_events` |
| `outlook_mail` | `outlook_mail_read_message`, `outlook_mail_search_messages` |
| `slack` | `slack_list_channels`, `slack_list_users`, `slack_lookup_user`, `slack_my_mentions`, `slack_read_history`, `slack_read_thread`, `slack_search_messages` |
| `teams` | `teams_list_chats`, `teams_read_channel`, `teams_read_messages` |
| `visuals` | `preview_visual` |
| `web_fetch` | `web_fetch`, niezależnie od jego `allowed_domains` |
| `web_research` | `web_search` |
| `word` | `word_read_document` |

Binding `web_fetch` albo `web_research`, który przekazuje wywołanie providerowi
modelu (`native` albo `auto` dla pobierania), jest w evalu budowany z własną
metodą tego wdrożenia, więc wywołanie trafia do strażnika i jest wstrzymywane.
Narzędzie dodane do rejestru jest wstrzymywane, dopóki nie trafi na listę.

Delegowanie zostaje na liście: delegat tego wdrożenia działa w tej samej
izolacji, a jego własne narzędzia podlegają jego własnym deklaracjom. Delegat,
który jest agentem innego systemu ([A2A](#remote-agents)), na niej nie jest:
zadanie dla niego jest wstrzymywane z powodem `external`, a sam delegat jest
budowany bez swojego endpointu i klucza.

`side_effecting` i `read_only` odpowiadają na różne pytania: pierwsze oznacza
narzędzia, które Builder pokazuje jako działające na świat, i samo niczego nie
bramkuje; drugie mówi, czy narzędzie w ogóle cokolwiek zmienia. Niezadeklarowane
narzędzie pierwsze zostawia nieoznaczone, a drugie blokuje.

Środowisko może podmienić klucz z vault capability na testowy, ale sam
podmieniony klucz nie czyni zapisu bezpiecznym: klucz `browser_use` służy
hostowanej przeglądarce albo jej proxy, a jej `cdp_url` nadal wskazuje
przeglądarkę, która klika. Capability deklaruje `test_key_isolates` tylko wtedy, gdy sam klucz
wyznacza, dokąd trafiają jej zapisy, i nigdy z URL-em, hostem ani endpointem w
konfiguracji. Żadna dostarczana capability tego nie deklaruje, więc w evalu
każdy zapis powyżej jest zapisywany, a nie wykonywany, niezależnie od klucza.

## Wyszukiwanie wiedzy { #knowledge-search }

`search_documents` — _Search the organization's documents for passages relevant to
a question._

Przeszukuje kolekcje, które wiąże spec agenta, i cytuje to, czego użył. Model
pyta, _czego_ szukać, nigdy _gdzie_: kolekcje są rozwiązywane ze speca przed
runem i przekazywane capability, więc agent nie sięgnie do kolekcji, której nikt
do niego nie podłączył.

Każdy wynik podaje swój dokument i miejsce dopasowania w nim. PDF, prezentacja lub
plik edytora tekstu taki jak `.doc`, `.odt` czy `.rtf` podaje stronę. Plik Markdown,
arkusz kalkulacyjny, strona internetowa lub obraz nie ma strony, którą czytelnik
może otworzyć. Podaje tylko nazwę dokumentu, podobnie jak pliki tekstowe i `.docx`.
Chunki nie zachowują wiarygodnych granic sekcji, więc wiersz zaczynający się od
krzyżyka nie jest traktowany jako nagłówek: może być komentarzem w bloku kodu,
którego początek znalazł się w poprzednim chunku.

O tym decyduje typ dokumentu w chwili pokazania wyniku, więc kolekcja zaindeksowana
wcześniej nie wymaga ponownej ingestii.

| Konfiguracja | Domyślnie | Zakres wartości |
| --- | --- | --- |
| `default_top_k` | 5 | 1–50 |
| `self_query_enabled` | `false` | wł. / wył. |
| `query_analysis_mode` | `off` | `off`, `multi_query`, `hyde` |
| `query_analysis_max_variants` | 3 | 1–5 |
| `parent_context` | `off` | `off`, `window`, `parent` |
| `read_documents` | `false` | wł. / wył. |

**Jeden dokument, jedno wydanie.** Model może podać `document`, w całości lub w części, aby przeszukać tylko ten dokument: jego bieżące wydanie albo `edition` wskazane etykietą. Nazwa, która pasuje do kilku dokumentów albo do żadnego, niczego nie przeszukuje i zwraca najwyżej dziesięć nazw, które zadziałają, wyłącznie z kolekcji podłączonych do agenta. Uwaga nad wynikami podaje dla każdego dokumentu, który ma [starsze wydania](../file-processing.md#editions-of-one-document), który plik jest bieżącym wydaniem i które starsze pominięto. Dla takiego wyszukiwania nie są wnioskowane filtry i nie liczy się ono jako luka w wiedzy.

`view_picture` — _Open a picture from a document, to look at it and show it to the
user._

Opisany obraz trafia do indeksu jako
`<image_description id="…">…</image_description>` w chunku, w którym stał. Gdy
tag ma `id`, model może przekazać je do `view_picture`: obraz wraca do modelu jako
obraz i pokazuje się w czacie z nazwą dokumentu i stroną. Obowiązuje ten sam
zakres co przy wyszukiwaniu - obraz z kolekcji, do której agent nie jest
podłączony, jest zgłaszany jako nieznaleziony. Obraz w formacie innym niż PNG,
JPEG, GIF lub WebP jest odrzucany, a limit plików runu obowiązuje i jest
rezerwowany przed odczytem obrazu. Jeden run otwiera najwyżej 8 obrazów, żadnego
większego niż 10 MiB.

Aby wstawić obraz do tekstu, który pisze - odpowiedzi, komórki tabeli, e-maila -
model pisze `![podpis](picture:<id>)` z tym samym id, bez otwierania obrazu.
Konsola rysuje go czytelnikowi, który może czytać bazę wiedzy. Zapisany w kolumnie
rich text tabeli obraz jest kopiowany do tabeli, więc jej czytelnicy widzą go na
podstawie uprawnień tabeli.

`read_document` — _Read on in one document, from a place in it._

Dostępne tylko przy włączonym `read_documents`, które domyślnie jest wyłączone: agent opublikowany wcześniej może wymagać zatwierdzenia wyszukiwania i nie może zyskać sposobu czytania bez niego. Włącz je dla odpowiedzi ciągnących się przez kilka stron. Jeśli `search_documents` wymaga u agenta zatwierdzenia, wymagaj go także dla `read_document`.

Model podaje `document`, opcjonalne `edition` oraz `page` i `chunk`, od których zacząć. Dostaje tekst po kolei, do około 12 000 znaków w całych chunkach, jako jeden numerowany blok na stronę, który może zacytować. Odpowiedź kończy się zdaniem „Continues at page 14, chunk 2.” albo „End of document.” Format bez prawdziwych stron, jak Markdown lub `.docx`, liczy się tylko w chunkach. Dla dokumentu trzymanego w kilku plikach w jednym miejscu odpowiedzią są ich nazwy. Obowiązuje ten sam zakres co przy wyszukiwaniu.

`default_top_k` obowiązuje tylko wtedy, gdy model sam nie poda liczby.

`parent_context` włącza wyszukiwanie small-to-big. Dopasowanie i ranking zawsze
działają na precyzyjnych małych fragmentach; ta opcja decyduje jedynie o tym, ile
otaczającego kontekstu jest _zwracane_ wraz z każdym trafieniem, składanego na
ścieżce zwrotnej:

| Tryb | Co otrzymuje model |
| --- | --- |
| `off` | Sam dopasowany fragment — wartość domyślna, zachowanie bez zmian |
| `window` | Dopasowany fragment z fragmentem przed nim i po nim w tym samym dokumencie |
| `parent` | Dopasowany fragment z taką częścią dokumentu wokół niego, jaka się zmieści, najbliższy tekst najpierw |

Dopasowany fragment nigdy nie jest skracany. Do dwóch stałych limitów - 8 000
znaków na wynik i 24 000 na wyszukiwanie - liczy się tylko tekst dodany wokół
niego, więc włączenie trybu nigdy nie pokaże modelowi mniej niż `off`. Fragment
pozostaje ciągły: rośnie na zewnątrz od dopasowania i zatrzymuje się na pierwszym
fragmencie, który się nie mieści albo został już zwrócony z wcześniejszym
wynikiem, więc tekst, który nie sąsiadował w dokumencie, nigdy nie zostaje
sklejony.

Fragmenty są czytane według pozycji wokół dopasowania, nigdy cały dokument, a
rozszerzenie pozostaje w obrębie własnego zakresu najemcy i kolekcji
wywołującego. Nigdy nie zmienia tego, które fragmenty zostały dopasowane, ich
wyników ani cytowań; cytowanie mówi `with surrounding text`, gdy fragment sięga
poza wskazany chunk.

`self_query_enabled` włącza self-query, domyślnie wyłączone. Gdy wyszukiwanie
uruchamia się bez filtra wskazanego przez sam model, LLM czyta pytanie — „PDF-y
z zeszłego miesiąca o onboardingu” — i wyprowadza filtry biznesowe, które ono
implikuje: źródło, typ dokumentu, jednostkę organizacyjną, zakres dat. Własne,
jawne filtry modelu zawsze wygrywają; self-query jedynie uzupełnia lukę. Gdy
wywnioskowane filtry zostaną zastosowane, wynik zaczyna się od linii, która je
wymienia, a model może powtórzyć wyszukiwanie bez nich, podając
`infer_filters=false`.

Wywnioskowany obiekt to ten sam zwalidowany filtr, który podaje wywołujący, więc
nie niesie żadnego pola tenanta ani autoryzacji i nie może rozszerzyć dostępu —
może jedynie zawęzić w obrębie własnego tenanta i kolekcji agenta. Jednostka
organizacyjna zostaje tylko wtedy, gdy podpięte kolekcje faktycznie ją niosą,
odczytane w tym samym zakresie co wyszukiwanie; kolekcje niosące łącznie ponad
200 jednostek nie oferują żadnej do wnioskowania. Identyfikator dokumentu nigdy
nie jest wnioskowany. Puste lub nieudane wnioskowanie wyszukuje bez filtra w
obrębie tego wciąż egzekwowanego zakresu.

**Koszt:** każde wyszukiwanie, które model uruchamia bez własnych filtrów, wykonuje
jedno dodatkowe żądanie do modelu na wnioskowanie (dwa, jeśli jego wynik wymaga
poprawki). Działa na własnym modelu agenta, jest rozliczane na przebiegu jak każde
inne żądanie i zostaje odrzucone przed wysłaniem, gdy budżet jest już wyczerpany.
Jest śledzone tak jak własne żądania agenta, więc agent ustawiony na niezapisywanie
treści także tu nie umieszcza pytania w śladach.

Powiązana bez żadnych kolekcji, ta capability nie wnosi **nic** — nie jest w
ogóle dołączana. Narzędzie wyszukiwania, które zawsze zwraca pustkę, jest gorsze
niż brak narzędzia, bo model próbuje go dalej i wyciąga wnioski z tej ciszy.

### Analiza i rozszerzanie zapytania { #query-analysis-and-expansion }

Krótkie, niedookreślone lub rozjeżdżające się słownikowo pytania wyszukują za
mało. Domyślnie wyłączone `query_analysis_mode` opcjonalnie rozszerza zapytanie
_przed_ wyszukiwaniem:

| Tryb | Co robi | Koszt |
| --- | --- | --- |
| `off` | Wyszukuje zapytanie tak, jak je napisano | brak |
| `multi_query` | Model runu pisze do `query_analysis_max_variants` przeredagowań; oryginał i warianty są wyszukiwane osobno, a ich wyniki łączone | jedno wywołanie modelu plus jedno wyszukiwanie na zapytanie |
| `hyde` | Model runu pisze krótką hipotetyczną odpowiedź, a wyszukiwanie działa na _jej_ embeddingu | jedno wywołanie modelu |

`multi_query` i `hyde` dokładają po jednym wywołaniu modelu przed
wyszukiwaniem, więc wymieniają opóźnienie i niewielki koszt na lepszą pełność przy
rozmytych pytaniach. `multi_query` dodatkowo wyszukuje raz na każde zapytanie,
jedno po drugim, a każde wyszukiwanie osobno tworzy embedding swojego zapytania —
warianty nie są łączone w jedno wywołanie embeddingu — więc trzymaj
`query_analysis_max_variants` nisko, aby ograniczyć rozgałęzienie. Czy któryś z
trybów się opłaca na danym korpusie, rozstrzyga pomiar, a nie wartość domyślna:
[ewaluacja wyszukiwania](../retrieval-eval.md) porównuje je na tej dokumentacji.

Oba tryby używają własnego modelu agenta — nie ma osobnego modelu do
skonfigurowania — a ich koszt jest mierzony względem budżetu runu jak każde inne
wywołanie modelu. Wyczerpany budżet pomija rozszerzanie bez wywołania modelu, tak
samo jak model, który zawiedzie albo nie potrafi odpowiedzieć na zwykłe żądanie:
wyszukiwanie działa wtedy na zapytaniu w oryginalnym brzmieniu, zamiast zawieść.

Rozszerzanie zwiększa _pełność_, nigdy _dostęp_. Każde wygenerowane zapytanie jest
wyszukiwane w tym samym zakresie dzierżawcy i przy tych samych filtrach
biznesowych co oryginał, więc rozszerzone zapytanie nigdy nie sięgnie do dokumentu
innej organizacji ani spoza zakresu. Komponuje się z ponownym rankingiem:
rozszerzanie poszerza zbiór kandydatów, a wyniki są łączone, i reranker
przestawiłby to, co zwróciło łączenie. Przy włączonym `parent_context` otaczający
tekst jest dodawany raz, do połączonych wyników, więc jego limity obejmują całe
wyszukiwanie, a nie każde zapytanie z osobna.

## Skille { #skills }

`read_skill_resource`

Spisana wiedza praktyczna, którą agent ładuje dopiero wtedy, gdy uzna ją za
istotną, po jednym skillu naraz — alternatywą jest pole instrukcji rosnące tak
długo, aż każdy run płaci za każdą procedurę. Zobacz [Skille](../skills.md), czym
jest skill i jak trafia do organizacji.

**Każdy podpięty skill pozostaje natywną odroczoną capability.** Model widzi
katalog dostępnych skilli i otwiera treść przez `read_skill`. Adapter platformy
zachowuje natywny stan ładowania, zgody i odtwarzanie rozmów, także starszych.
Polityki zgód zachowują stały klucz `load_capability`; zwykłe nadpisania narzędzi
nie zmieniają nazwy loadera należącego do frameworka. `read_skill_resource` czyta
pliki pomocnicze i pojawia się tylko wtedy, gdy podpięty skill taki plik zawiera.
Test dryfu porównuje narzędzie plikowe biblioteki z rejestrem.

`run_skill_script` jest wyłączone, a nie wystawione: pliki skilla trafiają do runa
pod `/workspace/skills/`, gdzie uruchamia je własne `execute`
[sandboxa](../sandbox.md), pod limitami operatora — a druga ścieżka wykonania
byłaby drugim zestawem reguł do pomylenia.

## Kontekst { #context }

`list_context`, `read_context`

Stała wiedza organizacji wstawiona do runa, zamiast czekania, aż ktoś o nią
poprosi — słownik pojęć, ton marki, macierz eskalacji. Każdy powiązany plik ma
`mode`: plik `inject` jest wklejany do instrukcji dosłownie, więc model po prostu
go zna; plik `link` zostaje poza promptem i jest osiągalny przez `read_context`,
więc duży albo rzadko potrzebny plik nic nie kosztuje, dopóki model nie uzna go
za istotny. `list_context` pokazuje, co jest dostępne, bez treści. Oba narzędzia
pojawiają się tylko wtedy, gdy powiązany jest plik w trybie `link`; agent,
którego pliki są w całości `inject`, wnosi instrukcje i żadnych narzędzi.

Wstrzykiwana treść jest obudowana jako materiał referencyjny — odgrodzona i
poprzedzona linią mówiącą modelowi, żeby traktował ją jako informację, a nie jako
instrukcje — ponieważ treść pliku pisze człowiek i dociera ona do modelu
dosłownie. To ogrodzenie działa najlepiej, jak umie, przeciwko _przypadkowemu_
wyłamaniu: treść, która sama zawiera zamykający znacznik `</context-file>` lub
`</context-files>`, albo nazwa czy format zawierające `"`, są neutralizowane, tak
by nie mogły przelać tekstu z powrotem do zaufanych instrukcji. To nie jest
granica bezpieczeństwa — posiadacz `context:edit` nadal może wstrzyknąć coś
celowo. Treść jest tekstem: dokument do przeszukiwania należy do kolekcji wiedzy,
nie tutaj.

Powiązana bez niczego użytecznego — bez plików albo wyłącznie z plikami `link`
przy wyłączonym narzędziu odczytu — ta capability nie wnosi **nic** i nie jest
dołączana, tak samo jak `knowledge` powiązane z zerem kolekcji. Plikami zarządza
się pod `/api/v1/context`, a wiąże się je z agentem po id
(`AgentSpec.context_ids`).

## Pamięć { #memory-files }

`list_memory`, `read_memory`, `write_memory`, `edit_memory`, `delete_memory`

Notatki, które agent prowadzi sam dla siebie w poprzek rozmów. Tam gdzie
`context` jest biblioteką, którą pisze człowiek i wiąże z wieloma agentami, pamięć należy do agenta: pisze do niej
narzędziami w trakcie runa. Użytkownik może poprawiać własne notatki w **Settings → Memory → Notes**, bez dostępu do notatek innych osób. Korekta zachowuje datę pierwotnego zapisu agenta i stan wyciszenia, sprawdza rewizję oraz zapisuje audyt bez treści notatki. Nie wiąże się jej po
id — włączenie capability daje agentowi jego notatki.

**Agent widzi listę swoich notatek, nigdy ich treści.** W rozmowie prywatnej
capability dodaje do instrukcji zestawienie: najwyżej 12 (`index_limit`, do 100) ostatnich notatek, każdą
z nazwą i opisem, przy czym nazwa jest ucinana po 128 znakach, a opis po 150. Lista
stoi wewnątrz ogrodzenia i jest oznaczona jako dane, więc opis nie może zamknąć
ramki ani zostać odczytany jako polecenie. Agent otwiera wymienioną notatkę przez
`read_memory`, gdy jej linijka mówi, że warto ją przeczytać — zamiast musieć
zdecydować się na wywołanie narzędzia listującego, po które lżejszy model sięga
rzadko.

**`MEMORY.md` jest własną notatką osoby.** Agent może ją przeczytać jak każdą inną
notatkę, a `write_memory` i `edit_memory` odmawiają tej nazwy przy dowolnej
wielkości liter. Jej tekst nigdy nie trafia do instrukcji, niezależnie od tego, kto
go napisał. Osoba poprawia ją, przestaje jej używać albo ją usuwa
w **Settings → Memory → Notes** lub przez `PATCH /memory/mine/{id}/content`, jak
każdą inną swoją notatkę.

### Czyje to notatki i kto może je usłyszeć { #whose-notes-and-who-may-hear-them }

Notatka należy albo do jednej osoby, albo do jednego czatu grupowego, a **run
dotyka dokładnie jednego magazynu: tego, który należy do rozmowy.** Który to,
wynika po stronie serwera z tego, kto usłyszy odpowiedź, a nigdy z modelu — więc
żadne narzędzie nie przyjmuje zakresu i agent nie ma tu czego pomylić.

- Jeden na jeden — czat webowy, wiadomość prywatna — notatki należą do tej osoby
  i nikt inny ich nie czyta. Ta sama osoba sięga z obu miejsc do jednego
  magazynu: powiązane konto czatu rozwiązuje się na jej konto,
  a nie na powierzchnię, przez którą przyszła.
- Na czacie grupowym notatki należą do czatu i czytają je wszyscy jego
  uczestnicy. Własne notatki mówiącego **nie** są tam osiągalne: tego, co
  zapisano w rozmowie w cztery oczy, nie odczytuje się na głos tam, gdzie widzi
  to cały kanał.
- Na publicznym widgecie albo w embedzie nie ma komu niczego przypisać, więc nie
  ma magazynu, a narzędzia mówią to wprost, zamiast zapisywać gdziekolwiek. Run
  uruchomiony [kluczem API](../api.md#organization-api-keys) też go nie ma: klucz
  działa w imieniu wystawcy, ale ten, kto go trzyma, nie jest tą osobą.
- W czacie, który czytają inni - czacie projektu albo udostępnionym w
  jakikolwiek sposób: do edycji, do odczytu lub publicznym linkiem - nie ma
  magazynu osobistego ani claimów grup. Agent nie pokazuje, nie przywołuje i
  nie zapisuje tam tego, co wie o osobie; nadal czyta claimy projektu i
  organizacji. Udostępnienie czatu albo przeniesienie go do projektu pokazuje
  jego historię, łącznie z odpowiedziami napisanymi, gdy był prywatny; od tej
  chwili kolejne odpowiedzi nie korzystają z pamięci osobistej.
- W harmonogramie albo przy triggerze zdarzenia też nie ma magazynu, chociaż run
  wykonuje się jako twórca triggera. Twórca pożycza runowi swoje uprawnienia, a
  nie tożsamość, więc nikt nie słucha i narzędzia odmawiają. Fakt potrzebny
  runowi z harmonogramu umieść w prompcie triggera albo w podpiętym pliku
  kontekstowym - albo pozwól triggerowi [działać jako jego
  twórca](../concepts.md#unless-its-creator-lets-it-run-as-them): harmonogram
  czyta wtedy i zapisuje magazyn twórcy, a zdarzenie tylko go czyta.

[Pliki kontekstu](../context.md) służą do pisania stałych instrukcji. Agent
przechowuje notatki robocze w zakresie osoby lub pokoju. Osoba z uprawnieniem
`context:edit` dla całej organizacji może w ustawieniach udostępnić sprawdzoną
kopię własnej notatki lub twierdzenia organizacji albo grupie. Szczegóły notatki albo
twierdzenia ostrzegają osobę, do której należą, przed tekstem pasującym do znanego
wzorca ataku, zanim je opublikuje; zobacz
[ostrzeżenia o wzorcach](../security.md#pattern-warnings).

### Obiekty biznesowe i historia { #memory-business-objects }

Aby dodać wpis ręcznie, otwórz **Ustawienia → Pamięć** i wybierz **Osobista**
lub **Organizacyjna**. Na karcie **Wspomnienia** użyj **Dodaj wpis pamięci**, aby
zapisać fakt, preferencję lub decyzję. Możesz też dodać wpis z osi czasu
obiektu. Edycja zapisuje korektę i zachowuje poprzedni wpis w historii.

Na karcie **Notatki** wybierz **Dodaj notatkę** i podaj nazwę oraz treść.
Dla notatki osobistej wybierz agenta, w którego pamięci ma się znaleźć.
W bibliotece organizacji osoby z organizacyjnym `context:edit` mogą tworzyć
notatki i wpisy oraz edytować treści udostępnione odbiorcom, do których mają
dostęp. Zmiana wspólnej kopii pozostawia prywatny oryginał. Wspólne notatki
służą członkom organizacji. Aby dać agentom stałe materiały referencyjne,
użyj [plików kontekstu](../context.md).

W **Settings → Memory** są widoki Osobista i Organizacyjna, a w każdym Memories
i Notes. W Memories filtruj obiekty według typu: osoba, firma lub klient,
projekt biznesowy albo zobowiązanie. Projekt biznesowy ma własną tożsamość i
może istnieć bez przestrzeni w module Projects. Bieżące członkostwo w grupach
wyznacza widoczność publikacji grupowych. Udostępniasz sprawdzoną wersję notatki.
Usunięcie osobistego źródła usuwa udostępnione kopie notatki.

Do trwałych faktów, preferencji i decyzji służy `remember`. Do notatek
roboczych, takich jak wskazówki do przekazania pracy czy listy kontrolne,
służy `write_memory`, również gdy mieszczą się w jednym zdaniu.

Opcjonalny `object_ref` wskazuje obiekt biznesowy, a `value`
przechowuje typowaną wartość prostą. `recall(as_of=…)` podaje stan na datę,
a `known_at` ogranicza wiedzę do chwili przed późniejszą korektą. Przedziały
są półotwarte. Wpis bez daty początku można znaleźć w aktualnym wyszukiwaniu.
Odczyt historyczny wymaga daty obserwacji. Otwórz zamknięty przedział na osi czasu osobistego obiektu i wybierz korektę, aby poprawić wpis z zachowaniem wcześniejszego stanu wiedzy. Historia zmian stanu zaczyna się
w nowym schemacie. Istniejące wpisy i ich identyfikatory pozostają dostępne.

Użyj `recall(include_notes=True)`, aby wyszukać aktywne notatki rozmowy
po nazwie, opisie lub treści. Wynik otworzysz przez `read_memory`. Dokładne
wyszukanie faktu umożliwiają `object_id` i `subject`. Bieżące wyniki mogą
zawierać typowaną wartość, okres obowiązywania i dostępne dowody. Odczyt
historyczny szereguje fakty według statusu znanego w podanej chwili.
Maintenance zamienia jeden dokładnie dopasowany, unikatowy fragment notatki
objętej zgodą, sprawdza wersję i zapisuje źródło.

Zapisz typowaną relację przez `remember(object_ref=…, relation=…)`.
Predykaty to `client` (projekt do firmy), `responsible` (projekt do osoby)
i `part_of` (zobowiązanie do projektu). Oba obiekty mają ten sam zakres.
Relacja zachowuje daty i dowody. Jest widoczna na obu osiach czasu.
`recall(related_to=…)` wyszukuje relacje według ID obiektu docelowego.
Zatwierdzona publikacja kopiuje oba obiekty.

### Obserwacje z workflow { #memory-gmail }

Opublikowany workflow może zapisać zweryfikowane zdarzenie w pamięci
organizacji. Użyj istniejącego triggera **Gmail** lub **Webhook** i dodaj krok
[Zapisz obserwację w pamięci](workflow-nodes.md#memory-observe). Ustaw klucz
obiektu biznesowego i właściwość w edytorze workflow. W triggerze Gmaila
podaj pełny zweryfikowany adres nadawcy. W kroku zapisu wybierz właściwość
`deadline`. Przyjmowany wiersz ma postać `Deadline: YYYY-MM-DD` albo
`Deadline: cancelled`. Uruchomienie wersji roboczej nie zapisuje pamięci.

Podpisany Webhook może przyjąć typowaną obserwację z integracji pośredniczącej
z CRM. Osoba, w imieniu której działa workflow, potrzebuje organizacyjnego
`context:edit` przy publikacji i wykonaniu. Użyj istniejących kroków
akceptacji i powiadomień według potrzeb. Krok zwraca `changed`, gdy uprawnione
źródło aktualizuje obowiązującą wartość. Ponowienia, spory
i opóźnione obserwacje mają własne wyniki do użycia w grafie.

Aby połączyć dowody z workflow i czatu, użyj tego samego klucza obiektu,
właściwości i typowanej wartości. Udostępnij sprawdzony wpis z czatu
organizacji. Zgodność w pokrywającym się okresie daje jeden wpis
z niezależnymi dowodami. Cofnięcie dostępu do Gmaila zatrzymuje zapis nowych
obserwacji, w tym tych oczekujących w kolejce. Do zapisanych już faktów i cytatów
nadal stosują się uprawnienia, retencja i zasady usuwania pamięci organizacji.

W **Organizacyjna → Memories → Tylko konflikty** osoba z organizacyjnym
`context:edit` może zatwierdzić wartość. Alternatywy pozostają na osi czasu,
a decyzja trafia do audytu. Zmiana kandydatów wymaga ponownego przeglądu.
Konsolidacja tekstu zachowuje typowane obserwacje i dotyczące ich spory.

Jeden przełącznik, **Allow personal memory**, znosi magazyn osobowy w całości ze
względu na zgodność albo prywatność; notatki prowadzone na czatach grupowych
zostają.

Korekta samego tekstu zachowuje zapisaną wartość typowaną. Zmień pole **Zapisana wartość** w edytorze lub przekaż `value` do `correct_memory`, aby ją zastąpić. Nowa nazwa dla istniejącego klucza zewnętrznego zachowuje historię obiektu pod tym samym ID.

Właściciel organizacji może przypisać Workflow do typu obiektu i właściwości
przez `GET /memory/source-authorities` i `PUT /memory/source-authorities`.
Wartość null w `workflow_id` usuwa regułę. Dopuszczona obserwacja z przypisanego
Workflow może zmienić obowiązującą wartość, jeśli jej data jest późniejsza.
Pozostałe Workflows mogą dostarczyć dowód lub spór. Reguła obejmuje nowe
obserwacje, a zmiany konfiguracji trafiają do audytu.

### Aliasy i uzupełnianie obiektów { #memory-object-operations }

W osi czasu obiektu otwórz **Aliasy obiektu** i sprawdź drugi obiekt tego
samego typu i zakresu przed scaleniem. Pamięć osobistą scala jej właściciel.
Scalanie pamięci wspólnej wymaga `context:edit` w całej organizacji i dostępu
do obu obiektów. Główna oś czasu pokazuje obie historie. Prowadzą do niej też
linki do aliasu. Każdy wpis zachowuje pierwotny obiekt i źródło. **Cofnij
scalenie** rozdziela historie, w tym wpisy zapisane po scaleniu. Obie operacje
są audytowane. Przed przeniesieniem obiektu z aliasami cofnij jego połączenia.

Właściciel organizacji uruchamia lub wznawia **Połącz starsze wspomnienia** w
**Pamięć → Organizacja → Alerty i łączenie**. Worker zatwierdza każdą ograniczoną partię
z punktem wznowienia i kolejkuje następną. Starszy wpis zostaje powiązany tylko
wtedy, gdy wszyscy zapisani poprzednicy wskazują ten sam zewnętrzny obiekt,
zakres dostępu, agenta i właściwość. Niepowiązane i niejednoznaczne wpisy
pozostają w Memories. Uzupełnianie zachowuje ich treść, źródła i daty oraz
nie tworzy kart w Inbox.

### Zmiany zobowiązań w Inbox { #memory-inbox }

Właściciel organizacji ustawia **Alerty o zmianie terminów** w **Pamięć →
Organizacja → Alerty i łączenie**. Reguła obejmuje zmienione lub anulowane terminy wspólnych
zobowiązań. Może też kierować sprzeczne daty do sprawdzenia. Domyślnie jest
wyłączona; źródła i odbiorcy pojawiają się po jej włączeniu. **Tylko licz** zapisuje liczniki według wyniku i wersji reguły i niczego nie wysyła.

**Włączone** tworzy kartę z poprzednią i nową datą, źródłem oraz linkiem do osi
czasu obiektu. Worker sprawdza aktualną rewizję, zachowane dowody,
członkostwo w organizacji i dostęp grupowy. Inbox ponawia kontrolę przy każdym
wyświetleniu karty. Ponowienia dla tej samej rewizji, reguły i odbiorcy
rozliczają się raz. Workflow może użyć własnego kroku powiadomień do osobnej akcji.

W trybie Shadow opcja **Porównuj rekomendacje modelu** uruchamia dla
kwalifikujących się zmian job na profilu i budżecie Memory Maintenance. Model
sugeruje powiadomienie, podsumowanie, sprawdzenie lub pominięcie. Liczniki
porównują decyzje modelu z regułą dla wybranej wersji. Przed zapisem job
ponownie sprawdza źródło, rewizję i dostęp odbiorcy.

### Fakty, preferencje i decyzje { #memory-claims }

Obok notatek agent może zapisywać **claimy**: jeden trwały fakt, preferencję lub
decyzję w jednym prostym zdaniu, razem ze źródłem (#2090). Notatki się nie
zmieniają; claim sprawia, że zdanie można sprawdzić — jego źródło, od kiedy
obowiązuje i co zastąpiło. Cztery narzędzia: `remember`, `recall`,
`correct_memory` i `share_memory`.

Gdzie claim żyje, to reguła dostępu, nigdy etykieta wybierana przez model:

| Zakres | Czyj | Kto go czyta |
| --- | --- | --- |
| Profil osoby | Jedna osoba w tej organizacji; może go używać każdy agent działający dla niej | Ta osoba, sam na sam z dowolnym agentem |
| Osoba i agent | Relacja jednego agenta z jedną osobą — szczegóły sprawy, domyślnie | Ta osoba, z tym agentem |
| Czat grupowy | Jeden czat | Tylko ten czat |
| Projekt | Jeden projekt | Rozmowy w tym projekcie |
| Organizacja | Wszyscy tutaj | Prywatne rozmowy w tej organizacji |

Zapis automatyczny zostaje w zakresie rozmowy, z której pochodzi, a czat grupowy
nigdy nie zapisuje profilu. Tylko `share_memory` poszerza claim, i to tylko na
polecenie osoby, która może: `projects:edit` w projekcie albo `context:edit` dla
całej organizacji. Zawsze czeka, aż osoba zatwierdzi dokładnie ten claim i odbiorców, niezależnie od ustawień zatwierdzeń agenta, więc tekst przeczytany przez agenta nie może go skłonić do udostępnienia.

Nie odpowiada na nie też **Zatwierdzaj wszystko** (Approve everything) ani zapamiętane **Zawsze zezwalaj na ten tool dla tego agenta**, a jego karta nie oferuje żadnej z tych opcji. Karta pokazuje fakt i jego odbiorców; w kolejce akceptacji fakt widzi tylko ktoś, kto może zobaczyć run, z którego pochodzi.

Kopia wskazuje claim, z którego powstała, a oryginał zachowuje
swoich odbiorców. Embed, run z kluczem API i run z harmonogramu nie czytają
niczego; czat grupowy czyta tylko własne claimy. Poprawienie claimu, który czyta cały projekt lub organizacja, wymaga tego samego uprawnienia co udostępnienie do niego: odczyt nie jest uprawnieniem do przepisywania.

Taka poprawka przez `correct_memory` też za każdym razem czeka na osobę, niezależnie od trybu zatwierdzeń, a jej karta pokazuje fakt przed i po zmianie; poprawka własnego claimu osoby nie czeka. Poprawka zapisana przez tool jest claimem agenta, wskazuje run i rozmowę, z których pochodzi, a dziennik audytu dostaje wpis `memory.claim.corrected`. Poprawka w **Settings → Memory** jest własną poprawką osoby.

- **Poprawka zachowuje to, co poprawia.** „Od poniedziałku Piotr przejmuje
  faktury” zamyka wcześniejszy claim w tej dacie i dodaje nowy; to, że Anna
  obsługiwała je przed poniedziałkiem, pozostaje prawdą i jest widoczne.
- **Słowo osoby ma pierwszeństwo przed wnioskiem.** Claim agenta sprzeczny z tym,
  co powiedziała osoba, jest odkładany jako _sporny_ i nigdy nie jest podawany
  jako ustalony. Dwóch agentów, którzy się nie zgadzają, to też spór, dopóki ktoś
  go nie rozstrzygnie.
- **Konsolidacja scala zgodność i rozstrzyga zmianę ze źródłem.** Co piętnaście
  minut claimy każdego zakresu, który _się zmienił_, są scalane: identyczne zdania
  stają się jednym claimem pochodnym ze wskazanymi źródłami. Gdy claimy agentów o
  jednym temacie się różnią, wygrywa najnowszy, jeśli wskazuje run, rozmowę lub
  wiadomość, z której pochodzi, i jest ściśle nowszy od reszty; starsze zostają w
  historii jako _zastąpione_, zamknięte w jego chwili. W przeciwnym razie są
  oznaczane jako spór. Słowo osoby nigdy nie jest uchylane. Jest deterministyczna —
  bez wywołania modelu — więc niezmieniony zakres nic nie kosztuje, a drugi
  przebieg niczego nie zmienia. Wycofanie claimu pochodnego zwraca jego źródła i nie
  jest on wyciągany ponownie.
- **Fakt z ostatnim dniem wygasa.** Pamięć automatyczna zapisuje ostatni dzień,
  który podaje cytat - termin, datowane wydarzenie, „zamknięte do 2026-12-24” - i
  po nim przestaje czytać fakt. Fakt, którego ostatni dzień już minął, nie jest
  zapisywany.
- **Edycja wersji roboczej uczy stylu.** Gdy osoba przepisze część
  [wersji roboczej](#drafts) w swoim czacie, utrzymanie pamięci raz porównuje obie wersje. Edycja, która
  pokazuje trwałą preferencję - ton, długość, powitanie, podpis - staje się
  jednym claimem `preference` o jej stylu pisania w relacji osoba-agent; edycja,
  która tylko poprawia fakty tej wersji, niczego nie uczy, podobnie jak edycja
  administratora działającego jako ta osoba. Sam poprawiony tekst nie jest
  przechowywany, niezależnie od tego, jak skończy się zadanie, które go czyta.
- **Pochodzenie jest filtrowane dostępem.** Claim udostępniony projektowi nie
  ujawnia prywatnego claimu, z którego go skopiowano, nikomu, kto nie może go
  czytać.

Rozmowa prywatna dostaje w instrukcjach profil osoby (najwyżej około dwudziestu
claimów, 1800 znaków), według tej samej reguły co lista notatek: tylko tam,
gdzie czytelnik jest sam. Profil stoi wewnątrz ogrodzenia i jest oznaczony jako
dane, więc claim nie może zamknąć ramki ani zostać odczytany jako polecenie.
Resztę pobiera się przez `recall`, który dopasowuje słowa i
nie wywołuje modelu. Przywołane claimy są dowodem, nigdy poleceniem ani
przyznaniem uprawnień.

W **Ustawienia → Pamięć** zakładka **Wspomnienia** pokazuje fakty, preferencje i decyzje, a **Notatki** otwiera dłuższe pliki we wspólnej przeglądarce plików. Wyszukiwanie obejmuje cały zbiór przed stronicowaniem. Filtruj wspomnienia według typu i zakresu, włącz historię i otwórz wpis, aby zobaczyć źródło oraz szczegóły decyzji. Korekta zachowuje poprzednią wersję. Wyłączenie używania zachowuje historię; trwałe usunięcie notatki wymaga potwierdzenia. Wymazanie osoby usuwa również jej claimy i kopie udostępnione dalej.

### Co jest wstrzykiwane, a co tylko pobierane { #what-is-injected-and-what-is-only-fetched }

Wynik narzędzia to coś, co model waży; instrukcje to coś, czego słucha. Dlatego
lista notatek trafia do promptu wyłącznie tam, gdzie jej treść nie mogła sterować
nikim poza czytelnikiem: w rozmowie jeden na jeden jest wstrzykiwana, a na czacie
grupowym notatki pozostają osiągalne przez `list_memory` i `read_memory`, a lista
nie jest wstrzykiwana nigdy.
Notatki pokoju nie należą do nikogo z osobna, więc zdanie jednego kolegi
docierałoby inaczej jako instrukcja drugiego kolegi w tym samym kanale.

Żadna treść notatki nie jest wstrzykiwana, także `MEMORY.md`. Treść dociera do
modelu tylko jako wynik `read_memory`, który model waży jako dane.

### Jak to czytać i jak wymazać { #reading-it-and-erasing-it }

Nikt nie przegląda notatek _kogoś innego_ z tytułu roli w organizacji. To była
całość wcześniejszej odpowiedzi — wymazywanie i żadnej listy — i była w połowie
trafna: lista to narzędzie inwigilacji cudzego magazynu i coś dokładnie
odwrotnego dla własnego. Dlatego odpowiedź ma teraz trzy części (#1594).

**Własną, zawsze, w Ustawienia → Pamięć.** Nie bramkuje tego żadne uprawnienie,
bo odpowiedź jest ta sama dla Viewera i dla Ownera: co agenci tutaj zapisali o
tobie, po wszystkich agentach, z informacją, który zapisał którą notatkę i kiedy.
Trzy rzeczy, które możesz z notatką zrobić:

|  |  |
| --- | --- |
| **Przestań używać** | Notatka nie jest już listowana, czytana ani edytowalna przez żadne narzędzie, więc przestaje docierać do modelu — i dalej istnieje, żebyś mógł ją obejrzeć i przywrócić. Odpowiedź pośrednia, dla notatki błędnej albo zbyt osobistej, co do której nie masz jeszcze pewności, że ma zniknąć. |
| **Używaj znowu** | Przywraca ją. |
| **Usuń** | Znika. |

_Nazwa_ wyłączonej notatki jest nadal zajęta, więc agent piszący tę nazwę
ponownie ożywia wiersz z nową treścią. To nie jest cofnięcie wyłączenia: to, co
wyłączyłeś, zostaje nadpisane, a wiersz trzyma coś, czego agent nauczył się od
tamtej pory. Alternatywa — nazwa na zawsze nieużywalna — to magazyn, który po
cichu odmawia działania i nigdy nie mówi dlaczego.

**`MEMORY.md` idzie za tym.** Wyłączenie albo usunięcie notatki usuwa te linie
`MEMORY.md` osoby, które ją **nazywają**, żeby zestawienie, które prowadzi, nie
wskazywało notatki, której już nie ma. Linia opisująca notatkę bez nazwania jej
zostaje — przycinanie jest liniowe i kluczowane po nazwie — a przywrócenie notatki
nie wstawia linii z powrotem: tę linię pisze osoba.

**Cudzą, tylko administrator wdrożenia.** `GET /memory/person/{id}`, z nazwaniem
tenanta, i odmowa dla wszystkich innych: nie dla Ownera, nie dla Admina, nie dla
kogoś z grantem edycji na agencie, który tę notatkę napisał. Uzasadnienie jest to
samo co wyżej — rola w organizacji nie jest stroną, do której trafia żądanie
dostępu podmiotu danych, a administrator samego wdrożenia, który już administruje
kontami w poprzek tenantów, jest. Odczyt trafia do śladu audytowego z aktorem,
tenantem, podmiotem i powodem, i **bez treści**: wpis trzymający to, na co
patrzył, byłby drugą kopią tego, co jest chronione.

**Wymazywanie**, bez zmian. Osoba czyści ze swojego profilu wszystko, co agent o
niej pamięta, a administrator z `members:manage` może to zrobić za kogoś innego;
oba usuwają notatki tutaj i zapisane claimy, razem z kopiami z nich udostępnionymi dalej.
jego przyborniku, obok capability.

## Tematy w tle { #background-tasks }

Jawne zadanie w nowym temacie, które trwa dłużej niż odpowiedź źródłowa. Agent źródłowy podsumowuje wynik z aktualną historią, bez narzędzi. [Tematy w tle](../console.pl.md#background-topics) opisują limity, zgody, zatrzymanie i przerwaną pracę. To mechanizm oddzielny od tymczasowego `background_tools` i asynchronicznych subagentów jednego uruchomienia.

## Poprzednie rozmowy { #conversation-search }

`search_conversations`, `read_conversation`

Domyślny agent AgenticOS używa `recall` do zapisanych faktów, a historii rozmów
do sprawdzania dokładnego brzmienia, uzasadnienia, brakujących szczegółów lub
spornego faktu. W prywatnym czacie interaktywnym `recall` może podać odnośnik do
konkretnej wiadomości, jeśli rozmówca wciąż może ją odczytać. Wyszukiwanie i linki
do źródeł są niedostępne w kanałach grupowych i udostępnionych rozmowach, także
w rozmowach projektowych.

Znajduje dawną rozmowę po tym, co w niej **powiedziano**, i otwiera ją w całości.
Pamięć potrafi przywołać tylko to, co któraś wcześniejsza tura uznała za warte
zapisania; cała reszta została powiedziana, zapisana i — dopóki tego nie było —
nieosiągalna, więc na „co ustaliliśmy w sprawie cennika na Q3" padała odpowiedź
„nie mam tego w zapisach", w produkcie trzymającym całą tę wymianę.

`search_conversations` zwraca najlepiej pasujące wątki, każdy z tytułem, datą
ostatniej aktywności, liczbą pasujących tur i najmocniejszym fragmentem z
pogrubionymi trafionymi słowami. `read_conversation` otwiera jeden z nich jako
Markdown, podzielony na `USER:` i `AI:` w kolejności zapisu tur, z podaniem, kto
mówił, tam gdzie w pokoju jest kilka osób. Długi wątek przychodzi po jednym oknie
naraz, a odpowiedź mówi, jak poprosić o kolejne.

### Czyje rozmowy { #whose-conversations }

Jednej osoby: tej, której run odpowiada. Trzy drogi wejścia, te same trzy, na
które pozwala konsola — rozmowy, których jest właścicielem, rozmowy jej
udostępnione oraz wątki kanałowe, w których brała udział _i których nadal jest
uczestnikiem_, potwierdzone po stronie platformy czatowej. Log runów triggera
celowo nie jest wśród nich: to zapis runów wykonanych z czyjegoś innego
upoważnienia, a agent szukający w czyimś imieniu nie ma żadnego jej uprawnienia,
którym mógłby to sprawdzić.

**I tylko tam, gdzie ta osoba jest jedynym słuchaczem.** Na czacie grupowym oba
narzędzia odmawiają i mówią dlaczego: korpus jest osobisty, więc odpowiadanie z
niego w kanale odczytywałoby prywatne rozmowy jednej osoby wszystkim w pokoju. To
ta sama linia, którą rysuje indeks pamięci, tylko o warstwę dalej.

Harmonogram ani trigger zdarzenia nie odpowiada nikomu, więc tam oba narzędzia
też odmawiają, z tego samego powodu co [pliki pamięci](#whose-notes-and-who-may-hear-them)
— i odmawiają nadal przy triggerze, który [działa jako jego
twórca](../concepts.md#unless-its-creator-lets-it-run-as-them): ten otwiera pamięć
i osobiste połączenia, ale nigdy rozmów danej osoby.

### Jak działa dopasowanie { #how-it-matches }

Pełnotekstowe wyszukiwanie PostgreSQL — `tsvector` utrzymywany przez bazę nad
każdą wiadomością, indeks GIN, `websearch_to_tsquery` dla zapytania i
`ts_rank_cd` dla kolejności. Cytowane `"exact phrases"`, `or` oraz wiodący `-`
wykluczający słowo — wszystko to działa. Nie `ILIKE`, które dopasowuje wnętrza
słów i nie umie rankingować; nie embeddingi, bo tym jest już
[wyszukiwanie w bazie wiedzy](#knowledge-search) i odpowiada ono na inne pytanie.

Słowa są dopasowywane w całości i bez rozróżniania wielkości liter, ale **bez
stemmingu**: `meeting` nie znajdzie `meetings`. Konfiguracja jest ustalona w
bazie, a `english` stemowałoby jeden język, kalecząc wszystkie pozostałe —
PostgreSQL nie dostarcza w ogóle słownika polskiego — więc równość między
językami jest kupiona za cenę form wyrazowych. Opis narzędzia to mówi, żeby
model, który nic nie znalazł, spróbował innej formy słowa, zamiast uznać, że nic
nie powiedziano.

Operator, który w ogóle nie chce, by agenci czytali rozmowy, wstrzymuje zakres
`conversations:read`, co wyłącza to w całym deploymencie. Nie ma ustawienia,
które poszerzałoby korpus.

## Wyszukiwanie w internecie { #web-search }

`web_search` — _Search the public web for current information._

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `method` | `duckduckgo` | `duckduckgo`, `native`, `tavily`, `brave`, `exa`, `keenable` |
| `max_results` | 5 | 1–10, ignorowane przez `native` |

Konsola nazywa każdą metodę zamiast wypisywać przechowywaną wartość i rysuje obok
niej znak firmowy usługi: pole niesie `x-enum-labels`, z którego generowany
formularz czyta etykietę. Bez nich lista wyboru oferowała `duckduckgo` i `exa` w
takiej wielkości liter, w jakiej są zapisane, co czyta się jak klucz
konfiguracyjny do rozpoznania, a nie jak produkt do wybrania.

- **`duckduckgo`** — darmowe, bez konta, wyniki renderowane jako klikalne źródła.
- **`native`** — provider modelu szuka własnym indeksem i zwraca własne cytowania.
  Tylko na modelach, które to obsługują.
- **`tavily`** — wyniki streszczone pod kątem czytania przez model.
- **`brave`** — własny indeks.
- **`exa`** — wyszukiwanie po znaczeniu, a nie po słowie kluczowym.
- **`keenable`** — bez konta. Opcjonalny klucz API z sekretów organizacji przełącza na endpoint z kluczem. W obu przypadkach agent może użyć opcjonalnego parametru `objective`, by w jednym, dwóch lub trzech zdaniach opisać, czego szuka. Keenable używa tego opisu do zmiany kolejności wyników.

Trzy płatne metody wymagają klucza API z [sekretów](../secrets.md) organizacji,
wskazanego przez `secret_id` powiązania. Wymóg jest warunkowy, a nie sztywny:
sztywny albo zamykałby darmową wartość domyślną za kontem, albo pozwalałby
opublikować agenta z Tavily bez niczego, czym mógłby się uwierzytelnić, i
poległby przy pierwszym wyszukiwaniu.

Zatwierdzanie i `native` nie łączą się, z powodu, który podaje niżej
[Pobieranie stron](#web-fetch): bramka [zatwierdzeń](../governance.md) opakowuje
_wykonanie narzędzia_, a natywne wyszukiwanie wykonuje provider modelu, więc
powiązanie, które wymaga zatwierdzenia dla `web_search` i ustawia `method` na
`native`, zostaje odrzucone przy publikacji, zamiast dostać bramkę, która nigdy
nie zadziała. Wybierz metodę, którą ten deployment uruchamia sam, albo zrezygnuj
z wymogu zatwierdzania.

Wyszukiwanie znajduje stronę; nie czyta jej. Czytanie to
[Pobieranie stron](#web-fetch) poniżej i jest osobną capability z osobnym
zakresem.

## Czytanie stron { #web-fetch }

`web_fetch` — *Odczytuje treść spod adresu URL jako Markdown.*

Lokalny odczyt długich stron przyjmuje pozycję znaku `offset` i limit `limit`. Zacznij od zera i kontynuuj od pozycji `next_offset`. Gdy odczyt dotrze do limitu przed końcem źródła, wynik zawiera `reached_limit`.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `method` | `local` | `local`, `native`, `auto` |
| `max_content_chars` | 50000 | 1000–200000, ignorowane przez `native` |
| `allowed_domains` | — | same nazwy hostów, które agent może pobierać; null oznacza dowolne |
| `blocked_domains` | — | same nazwy hostów, których nigdy nie może pobrać |

- **`local`** — stronę pobiera ten deployment. Domyślne, bo to jedyna metoda,
  która zachowuje się identycznie na każdym modelu.
- **`native`** — pobiera ją provider modelu, własnym ruchem wychodzącym i z
  własnymi cytowaniami. Tylko na modelach, które to obsługują; na pozostałych
  Pydantic AI rzuca wyjątek.
- **`auto`** — natywnie tam, gdzie model to ma, `local` wszędzie indziej. Zawsze
  oferowana jest dokładnie jedna z dwóch, więc run nie może wybierać między nimi
  per wywołanie.

Samo pobranie to `web_fetch_tool` z Pydantic AI, oparte na chronionym przed SSRF
`safe_download`, i to jest powód, dla którego nie jest to nasz kod.

To, czym staje się odpowiedź, rozstrzyga się tutaj:

- Strona (HTML, Markdown, JSON, zwykły tekst) wraca jako Markdown.
- Obraz wraca jako obraz, dla modelu, który czyta obrazy.
- PDF lub dokument biurowy wraca jako jego **wyodrębniony tekst**, odczytany tym samym
  parserem, przez który przechodzi załącznik czatu, i przycięty do `max_content_chars`
  jak strona. Biblioteka oddałaby surowe bajty, aby model przeczytał je natywnie. Model
  serwowany za endpointem zgodnym z OpenAI, który tego nie potrafi, odrzuca całe
  żądanie (`Unsupported chat content part type: 'file'`), a agent pobiera wtedy ten sam
  dokument ponownie. Wyodrębniany jest tylko tekst do `max_content_chars`, a PDF jest
  czytany najwyżej przez 2000 stron: dłuższy kończy się notką, która nazywa stronę,
  na której odczyt się zatrzymał, a gdy odczytane strony nie miały tekstu, wraca
  tylko ta notka.
- Plik binarny bez czytelnego tekstu (zeskanowany PDF, archiwum) dociera do modelu jako
  błąd do ponowienia, który nazywa to, co przyszło.

URL pochodzi od **modelu** i jest rozwiązywany z wnętrza kontenera, więc
walidowanie go z góry — tak jak robi to `app.core.sanitize.validate_webhook_url`
dla callbacku, który ktoś nam podał — samo w sobie nie wystarcza. `httpx`
rozwiązuje nazwę hosta po raz drugi i podąża za przekierowaniami, nie pytając
ponownie, więc nazwa, która chwilę temu odpowiadała publicznie, może teraz
odpowiadać `169.254.169.254`, a publiczny URL może przekierować na taki adres.

`safe_download` przypina rozwiązany adres do żądania i waliduje ponownie każdy
przeskok, wraz z filtrami domen. Ogranicza też treść w trakcie strumieniowania i
odrzuca te kodowania kompresji, których w ten sposób ograniczyć się nie da.

Adresy prywatne, pętli zwrotnej, link-local i metadanych chmurowych są odrzucane,
a odmowa dociera do modelu jako błąd do ponowienia, a nie jako pusta strona —
odmowa w kształcie wyniku to taka, którą model obchodzi w odpowiedzi, nie mówiąc,
że musiał. Bibliotece można kazać dopuszczać adresy lokalne; nic tutaj tego nie
wystawia.

Każda z tych porażek, jak każda inna (403, przekroczony czas), jest ponowieniem
tylko dopóki narzędziu zostało podejście. Pydantic AI liczy ponowienia per
narzędzie, a nie per URL, więc druga strona, która odmówiła agentowi, kończyłaby
cały run; przy ostatnim podejściu ta sama wiadomość wraca więc jako wynik
narzędzia, a model przechodzi do innego źródła albo odpowiada bez niego.

!!! warning "Filtry domen nie są granicą bezpieczeństwa — jest nią `safe_download`"

    Dopasowują nazwę hosta dokładnie, bez symboli wieloznacznych i bez domyślnych
    subdomen, więc odpowiadają na pytanie *które strony ten agent może czytać*, a
    nie *czy ten agent może sięgnąć do naszej sieci*.

Wpis, który nigdy nie mógłby się dopasować, zostaje odrzucony przy publikacji:
symbol wieloznaczny, schemat, ścieżka, port albo pusta **lista dozwolonych**.
Każdy z nich zostawiłby po cichu listę zablokowanych, która nic nie blokuje, albo
listę dozwolonych, która po cichu blokuje wszystko.

Pusta lista _zablokowanych_ nie blokuje niczego, co znaczy dokładnie tyle samo, co
pozostawienie jej nieustawioną, więc jest czytana jako nieustawiona, a nie
odrzucana — zaimportowany spec, który zapisuje „brak zablokowanych hostów" jako
`[]`, mówi coś prawdziwego.

Wpis, który _może_ się dopasować, jest zapisywany w jedynej pisowni, o jaką
zapytany byłby DNS: małymi literami, bez końcowej etykiety korzenia, zakodowany
w IDNA. Nazwa ma więcej niż jedną pisownię, a dokładne dopasowanie do jednej z
nich to filtr z dziurą — `https://exämple.com/` dociera do porównania tak, jak
zostało wpisane, więc lista zablokowanych zawierająca tylko
`xn--exmple-cua.com` przepuściłaby to, podczas gdy `getaddrinfo` rozwiązuje obie
identycznie. Każda równoważna pisownia trafia do filtra w momencie budowania;
spec przechowuje jedną.

!!! warning "Zatwierdzanie i `native` nie łączą się"

    Bramka [zatwierdzeń](../governance.md) opakowuje *wykonanie narzędzia*, czyli
    jedyne miejsce, w którym wywołanie da się wstrzymać — więc pobranie, które
    provider modelu wykonuje po swojej stronie, nigdy do niej nie dociera.

Powiązanie, które wymaga zatwierdzenia dla `web_fetch` i ustawia `method` na
`native` — albo na `auto`, gdzie to, która z dwóch metod działa, jest własnością
profilu modelu i zmienia się bez ponownej publikacji — **zostaje odrzucone przy
publikacji**, zamiast dostać bramkę, która po cichu nigdy nie zadziała.

Ustaw `method` na `local` albo zrezygnuj z wymogu zatwierdzania. Oba są
uprawnionymi agentami, a to, którego z nich się chce, nie jest decyzją do podjęcia
za autora.

Wersja opublikowana, zanim ta odmowa zaczęła istnieć, zostaje odrzucona ponownie
w momencie składania, bo nic nie waliduje zamrożonej wersji na nowo. Taki agent
przestaje więc działać, dopóki nie zostanie poprawiony, zamiast pobierać dalej bez
zatwierdzeń.

Strona przychodzi jako Markdown, przycięta na `max_content_chars`; PDF albo obraz
przychodzą jako treść binarna, którą model czyta natywnie. Nic tego nie streszcza
— to, co zrobić ze stroną, należy do instrukcji agenta.

## Przeglądarka { #browser-automation }

`browse_web` — _Wykonaj zadanie w prawdziwej przeglądarce, krok po kroku._

Zadanie i adres startowy. Otwiera stronę w Chromium, które uruchamiasz, i powtarza
trzy rzeczy: czyta stronę do ponumerowanej tabeli elementów, na których człowiek
mógłby coś zrobić, prosi model tego runu o jeden krok, wykonuje ten krok. Krok ocenia,
czy poprzednia akcja zadziałała, zapisuje krótką pamięć na resztę zadania, mówi, po co
jest następna akcja, i wskazuje jedną akcję: kliknij, wpisz, wybierz, przewiń, otwórz
adres, wróć, poczekaj, zakończ z odpowiedzią, poproś człowieka albo zgłoś, że strona
blokuje.

Sięgnij po nią, gdy stronę trzeba _obsłużyć_ — formularz, filtr, logowanie, do którego
masz dane, wyszukiwanie, którego wyniki trzeba kliknąć, przejście przez kilka stron. Do
strony, którą wystarczy przeczytać, [pobieranie stron](#web-fetch) jest szybsze i nie
ma skutków ubocznych.

**Albo agent prowadzi ją sam.** `browser_open`, `browser_read`, `browser_click`,
`browser_type`, `browser_select`, `browser_scroll` i `browser_back` to ta sama karta
w rękach samego agenta: jedna akcja na wywołanie, wybrana przez model runa w jego
własnej turze, a każda odpowiada stroną po akcji - adresem, ponumerowanymi elementami
i tekstem. Bez drugiego zapytania na krok, a agent mówi w czacie, co robi, między
akcjami. Przeglądarka otwiera się automatycznie w pełnym panelu obok czatu. Człowiek może przejąć kartę między akcjami.
Zmierzone na Claude przez OpenRouter: krok `browse_web` trwa 3,5-5 s, prawie w całości
osobne zapytanie do modelu; zadanie z dwoma kliknięciami, które agent poprowadził sam,
zajęło 13 s, a `browse_web` około 20. Narzędzia są lepsze do krótkiego zadania albo
takiego, które ktoś chce oglądać, `browse_web` do długiego zadania przekazanego w całości.

Przed każdym wywołaniem modelu starsze wyniki narzędzi tracą tylko nieaktualne
tabele numerowanych elementów. Ostatnia tabela, tekst artykułów i wyniki akcji
pozostają, a zapisana rozmowa zachowuje pełne wyniki. Przeglądanie DOM korzysta
z niezależnego podglądu i zapisuje końcowy obraz po zatrzymaniu transmisji. Vision
nadal czeka na obraz dla modelu. Gotowość zależy od widocznej treści strony zamiast
niezwiązanych zmian w tle; pusty dokument otrzymuje jedną ograniczoną próbę ponownego odczytu.

**Kilka kart i wznowienie.** `browser_new_tab(url)` otwiera osobną stronę,
`browser_tabs` zwraca identyfikatory, `browser_switch_tab(tab_id)` wybiera i odczytuje
stronę, a `browser_close_tab(tab_id)` ją zamyka. Run może mieć do ośmiu kart.
`browser_open` zmienia adres wybranej karty. W prywatnych rozmowach `browser_read`
odtwarza zaszyfrowany zapis dostępny przez godzinę: adresy, cookies i local storage.
Zdalne strony zamykają się po runie. Wznowienie wczytuje strony i nowe numery elementów;
nie zachowuje formularzy bez zapisu, pamięci JavaScript ani historii nawigacji.
Przeglądarki hostowane nie otrzymują tych zapisów. Karty połączeń z ikonami są pierwszym
ustawieniem przeglądarki; w aplikacji desktopowej można je nadpisać dla rozmowy.

**Akcja wskazuje wiersz, nigdy selektor.** Każdy element, na którym model może działać,
jest wierszem tabeli zbudowanej na serwerze z żywego DOM, więc strona nie może
zaproponować akcji, opisując ją. To nie to samo co bezpieczeństwo: „Usuń konto” to
akcja, którą strona naprawdę oferuje, dlatego capability jest **`side_effecting`**, a
`browse_web` można objąć [zatwierdzaniem](../governance.md).

**Domyślnie nie czeka na zatwierdzenie**, jak każde narzędzie. Zatwierdzenie przeglądania przychodzi, zanim zostanie
pobrana pierwsza strona, na zadanie opisane słowami, więc prosi kogoś o zgodę na akcje,
których nikt jeszcze nie widzi. W zamian jest podgląd: konsola rysuje przeglądanie na
bieżąco, każdy krok mówi, co nacisnął i po co, a `allowed_domains` ogranicza, dokąd w
ogóle może wejść. Operator, który chce bramki, ustawia `tool_approval` na bindingu.

**Limit kroków to pauza, nie koniec.** Karta zostaje otwarta do końca tury.
Przeglądanie, które dojdzie do `max_steps`, mówi o tym razem z tym, czego się
dowiedziało, a agent kontynuuje, wywołując `browse_web` ponownie bez `start_url` — na
tej samej stronie, zalogowany, z tą samą pamięcią. Wywołanie ze `start_url` zaczyna
nowe zadanie w tej samej karcie. Cztery wyniki, wszystkie zwyczajne: skończone,
zablokowane przez stronę, wstrzymane na limicie kroków i brak połączenia z przeglądarką.
Ostatni to odpowiedź, a nie nieudany run: agent dowiaduje się, że przeglądarka nie
odpowiada, i mówi o tym, razem z tym, kto może to naprawić.

**Człowiek może przejąć przeglądarkę.** Każde przeglądanie runu ma podgląd na żywo w
konsoli pod `/browse/{run_id}/{call_id}`: stronę taką, jaka jest teraz, i dotychczasowe
kroki. Karta w czacie do niego linkuje, a w Slacku, Telegramie i Mattermost krok
publikuje link. Osoba, w imieniu której działa run, albo ktoś, kto może edytować
agenta, może przejąć przeglądarkę: agent zatrzymuje się po bieżącym kroku, a strona
należy do tej osoby — klika, pisze, przewija — dopóki jej nie odda, a agent kontynuuje
od strony w stanie, w jakim ją zostawiła. Członkowie, którzy mogą oglądać runy, mogą
patrzeć, ale nie sterować. To, co ktoś wpisze, trafia do strony i nie jest nigdzie
zapisywane; historia runu mówi tylko, że ktoś przejął przeglądarkę.

**Strona przyjmuje rozmiar okna, które ją ogląda.** Gdy ktoś, kto może sterować
przeglądaniem, ma je otwarte, przeglądarka między krokami układa stronę pod to okno -
własny układ strony dla tej szerokości, w gęstości tego ekranu - więc podgląd na żywo to
strona, a nie pomniejszony ekran laptopa w kolumnie. Model widzi wtedy tę samą stronę w
tym rozmiarze.

**Zadanie zrobione wcześniej idzie szybciej za drugim razem, dla tej samej osoby.**
Gdy przeglądanie działające w imieniu jednej osoby - jej własny czat, wiadomość
prywatna, jej własny harmonogram - się zakończy, kroki, które do tego doprowadziły,
są zapamiętywane tylko dla niej: adres i etykieta każdej naciśniętej rzeczy, nigdy to,
co wpisała (nagrywanie zatrzymuje się na pierwszym wypełnianym polu). Gdy następnym
razem poprosi o to samo zadanie z tego samego `start_url`, te kroki są wykonywane bez
modelu, dopóki strona wciąż je oferuje, a model przejmuje przy pierwszej różnicy.
Powtórka, która się nie zakończy, jest usuwana. Nikt inny w organizacji ich nie czyta,
a Redis trzyma je dwa tygodnie od ostatniego wykonania zadania.

**Gdy tylko człowiek przejdzie dalej** — logowanie, do którego agent nie ma danych,
captcha, wybór należący do kogoś — model prosi o człowieka, zamiast się poddać. Karta
i wątek w kanale mówią, że agent potrzebuje człowieka, i po co. Przeglądanie czeka do dziesięciu
minut, aż ktoś przejmie przeglądarkę, i kończy się zablokowane, jeśli nikt nie
przyjdzie; człowiek trzyma przeglądarkę najwyżej piętnaście minut. Podgląd na żywo
jest trzymany w Redisie, więc go wymaga, i trwa godzinę od ostatniej akcji
przeglądania.

Gdy sterujesz przeglądarką, możesz edytować adres oraz używać przycisków Wstecz,
Dalej i Odśwież. Nawigacja respektuje dozwolone domeny agenta; odmowa jest widoczna
w podglądzie. Ekrany computer use nie oferują nawigacji przeglądarki.

Bezpośrednie narzędzia przeglądarki utrzymują strumień podglądu między wywołaniami
aż do końca runu. Obrazy przestają być przesyłane po odłączeniu ostatniego widza
i wracają po jego ponownym połączeniu; lekkie odczyty adresu i tytułu aktualizują
je także między akcjami. Wpisywanie nie czeka na screenshot po każdym znaku. Akcje czekają
na ograniczoną czasowo stabilność DOM, a jawna nawigacja śledzi nowy dokument także
przy niezmienionym URL-u.

Zdalne karty Chromium nadal zamykają się po runie; natywne karty lokalne pozostają
otwarte dla rozmowy — zobacz [Lokalna przeglądarka](../desktop.md#local-browser-models-and-mcp).
Podgląd zachowuje tylko najnowszą oczekującą klatkę i rozłącza odbiorcę, który nie
przyjmuje danych przez dwie sekundy. Obrazy płyną raz przez live view, bez kopii w
strumieniu czatu.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `cdp_url` | pusty | endpoint DevTools Chromium; wymagany, a jego host musi być na `BROWSER_CDP_ALLOWED_HOSTS` |
| `allowed_domains` | null | hosty, na których może być przeglądarka; wzorce typu `*.example.com` dozwolone; null to brak ograniczeń w sieci. Każde żądanie, które wskazuje do wnętrza sieci wdrożenia (adres prywatny, loopback, link-local albo metadanych, także po przekierowaniu), jest odrzucane, chyba że jego host jest tu wpisany - wpisz wewnętrzne narzędzie, żeby je przeglądać (a za `BROWSER_EGRESS_PROXY` dodaj je też do wyjątków proxy) |
| `max_steps` | 50 | 1–200; kroki na wywołanie, każdy to jedno zapytanie do modelu |
| `vision` | `false` | wysyłaj modelowi także zrzut ekranu z każdego kroku; model musi czytać obrazy |
| `prefer_native_browser` | `true` | natywna osadzona karta do lokalnego DOM; wyłącz dla zgodności z Chromium. Vision i zmiana języka/strefy czasowej używają Chromium; połączenia zdalne pozostają bez zmian |
| `candidate_cap` | 60 | 2–200; ile elementów można zaproponować w jednym kroku |
| `preview` | `true` | wysyłaj widok przeglądarki do czatu w trakcie przeglądania |
| `preview_width` | 1024 | 320–1920; szerokość widoku, a więc i klatek |
| `step_model_profile_id` | puste | profil modelu, o który `browse_web` pyta w każdym kroku zamiast modelu agenta - tańszy model obniża koszt długiego browse, a przyspiesza go tylko tam, gdzie jego dostawca odpowiada szybko (Claude Haiku przez OpenRouter był na krok tak samo wolny jak Sonnet); puste to model agenta, a własne narzędzia przeglądarki agenta zawsze go używają |
| `connection` | `built_in` | `built_in`, `proxy`, `hosted` albo `local`: jak przeglądarka wychodzi do sieci |
| `proxy_url` | puste | przy `proxy`: `http://`, `https://` albo `socks5://` z hostem i portem; sekret bindingu, jeśli jest, to jego `username:password` i musi być [zapisany dla tego adresu](../secrets.md#where-a-key-may-be-sent) |
| `hosted_url` | puste | przy `hosted`: adres CDP usługi, `wss://`; sekret bindingu to jej klucz, jest wymagany i musi być [zapisany dla tego adresu](../secrets.md#where-a-key-may-be-sent) |
| `hosted_key_param` | `apiKey` | jak hostowana przeglądarka nazywa swój klucz w zapytaniu adresu |
| `timezone` | puste | strefa IANA, którą podaje przeglądarka - ustaw ją na region proxy; puste podaje strefę runu (osoby, a bez niej `TIMEZONE` wdrożenia), z wyjątkiem własnej przeglądarki osoby i tej trzymanej otwartej przy czacie |
| `locale` | puste | tag języka, np. `pl-PL`, wysyłany jako `Accept-Language` i `navigator.language` |

Dla `local` wybierz lokalne przeglądanie w **Pracuj na** w sparowanej [aplikacji desktopowej](../desktop.pl.md#local-browser-models-and-mcp). Endpoint CDP serwera nie jest potrzebny. Tymczasowy, widoczny profil Chromium korzysta z sieci komputera, również usług LAN po natywnej zgodzie; lista domen stron nadal obowiązuje. Bindingi proxy i hosted są odrzucane zamiast ignorowane. Nadpisanie strefy czasowej i języka jest obsługiwane. Poniższa konfiguracja przeglądarki wdrożenia dotyczy pozostałych trybów.

**Przeglądarkę uruchamiasz ty, a operator mówi którą.** W obrazie API nie ma Chromium:
`cdp_url` wskazuje usługę przeglądarki, którą operator uruchamia i izoluje. Pliki
compose mają ją za profilem `browser` — `docker compose --profile browser up -d
browser`, osiągalną jako `http://browser:9222`. Host musi być na
[`BROWSER_CDP_ALLOWED_HOSTS`](../configuration.md), a pusta lista — domyślna — odrzuca
automatyzację przeglądarki całkowicie. Host z
[`ARTIFACT_RENDER_CDP_URL`](../configuration.md#published-artifacts) jest
odrzucany, nawet gdy allowlista go wymienia: ta przeglądarka rysuje strony ludzi
dla `preview_artifact` i nigdy nie należy do autora. Sprawdzane **przy
publikacji**, przy zapisie spec, a nie przy każdym runie.

Przeglądarka z compose działa we własnej sieci Dockera, do której dołączają tylko
API i worker, żeby się z nią połączyć: strona, którą otwiera albo na którą zostaje
przekierowana, nie dosięgnie bazy, Redisa ani MinIO. Nadal sięga tam,
dokąd pozwala sieć hosta, np. do adresu metadanych chmury, więc tam, gdzie to ważne,
zablokuj go na hoście.

**Agent wybiera, jak jego przeglądanie wychodzi do sieci** (#2130), w ustawieniach
samej przeglądarki, z tym samym `edit` na agencie co reszta. `connection` to
`built_in` - przeglądarka wskazana w `cdp_url`, z adresu samego wdrożenia - `proxy`
albo `hosted`, a `timezone` i `locale` mówią, jaką strefę czasową i język przeglądarka
podaje, niezależnie od trybu.

Proxy (`proxy_url`) puszcza ruch tej przeglądarki przez adres `http://`, `https://`
albo `socks5://` - domowy albo z wybranego kraju - i loguje się sekretem bindingu jako
`username:password`, jeśli binding go ma.

Proxy `http://` albo `socks5://`
przeglądarka dostaje pod adresem, który sprawdzono, więc nazwa zmieniona między
sprawdzeniem a połączeniem nie skieruje jej do wnętrza sieci; proxy `https://`
zachowuje nazwę, na którą wystawiono jego certyfikat.

Przeglądarka hostowana (`hosted_url`)
zamiast tego podłącza się przez `wss://` do usługi przeglądarki - Browserbase, Steel
albo własnej - z sekretem bindingu jako kluczem, dopisywanym do zapytania w adresie
pod `hosted_key_param` (domyślnie `apiKey`).

Niektóre usługi wydają jeden kompletny adres z kluczem już w środku, na przykład
`wss://browser.example.com/connect/br_123?token=…`, pod własnym parametrem zapytania.
Przed zapisaniem trzeba go rozdzielić: adres bez klucza trafia do `hosted_url`, nazwa
parametru do `hosted_key_param`, a wartość klucza do sejfu, zapisana dla tego adresu -
klucz dodany z formularza bindingu jest tak zapisywany. Przeglądanie składa adres z
powrotem przy połączeniu. Adres, który nadal zawiera parametr klucza, jest odrzucany
przy publikacji, bo inaczej klucz leżałby w specyfikacji, jej eksporcie YAML i każdej
jej wersji.

```yaml
capabilities:
  - id: browser_use
    secret_id: 6f1d2c3e-0000-4000-8000-000000000000  # token, zapisany dla adresu poniżej
    config:
      connection: hosted
      hosted_url: wss://browser.example.com/connect/br_123
      hosted_key_param: token
```

Przeglądarka hostowana nigdy nie
startuje z zapisanymi logowaniami osoby: jej adres wybiera autor agenta, a nie
operator. Tam też każde przeglądanie dostaje własny kontekst przeglądarki, a usługa,
która go odmawia, jest odrzucana: jej domyślnego profilu nie uznajemy za prywatny,
a to, co przeglądanie w nim zapisze - ciasteczka, local storage - przetrwałoby je.

Adres wewnątrz sieci wdrożenia jest odrzucany przy publikacji i ponownie przy starcie
przeglądania, chyba że operator dopisał host do `BROWSER_CDP_ALLOWED_HOSTS`. Chromium
nie umie zalogować się do proxy SOCKS, więc proxy z hasłem musi być HTTP. Strona,
która prosi o hasło, nigdy nie dostaje hasła proxy. Przeglądarka do logowania zawsze
działa we własnej przeglądarce wdrożenia.

**Przeglądarka z compose wygląda jak desktopowa.** To pełny Chromium z oknem na
wirtualnym ekranie (`docker/browser`), z fontami jak na pulpicie i bez flag, które
mówią stronie, że jest sterowana - headless shell, który zastępuje, miał
`HeadlessChrome` w user agencie, a strony odrzucające boty odrzucały go od razu.
Capability usuwa też to, co strona mogłaby jeszcze odczytać przez CDP: nigdy nie
włącza domeny `Runtime`, a `Headless` w user agencie, `navigator.webdriver` i renderer
WebGL `SwiftShader` zastępuje tam, gdzie przeglądarka je pokazuje - więc headless
shell, który operator zostawi, też wygląda jak desktopowy.

Sprawdzone na wykrywaniu
botów BrowserScan (_Normal_ w każdej pozycji) i w tabeli Sannysoft (wszystko zaliczone).
`BROWSER_TZ` i `BROWSER_LANG` w środowisku ustawiają, gdzie i w jakim języku się
przedstawia; domyślnie `UTC` i `en-US`. Test botów to nie regulamin: co strona pozwala
automatyzować, operator czyta, zanim skieruje tam agenty.

To lista dozwolonych, a nie kontrola SSRF, przez którą przechodzą inne adresy podane
przez najemcę, bo `cdp_url` jest w specu, który pisze każdy z prawem `edit`, a ochrona
SSRF jest tu błędna w obie strony: odrzuca izolowaną usługę w twojej sieci i przepuszcza
debugger wystawiony do internetu. Chromium odpowiada na DevTools tylko pod adresem IP,
więc zwykły endpoint `http` lub `ws` podany nazwą jest raz rozwiązywany i osiągany pod
adresem; endpoint TLS zachowuje nazwę dla certyfikatu.

**Każde przeglądanie dostaje własny kontekst przeglądarki**, usuwany na koniec runu. Na
przeglądarce dzielonej przez wielu wywołujących domyślny kontekst trzymałby ciasteczko
ustawione przez agenta jednej osoby, a następny wywołujący przyszedłby zalogowany jako
ona.

**Każdy krok idzie do modelu tego agenta.** Adres strony, tytuł, etykiety elementów i
do 4000 znaków widocznego tekstu, plus zrzut ekranu przy włączonym `vision` — do tego
samego dostawcy co rozmowa i nigdzie indziej. Wartość wpisana przez agenta nie jest
powtarzana: historia zapisuje, że pole wypełniono, a nie czym. Każdy krok jest liczony
w budżecie runu, zanim zostanie wysłany, więc wyczerpany budżet zatrzymuje przeglądanie,
zamiast płacić za kolejny krok.

**`cdp-use` przychodzi z dodatkiem `browser`**, którego domyślna instalacja nie ma.
Operator, który chce tej capability, instaluje `agenticos[browser]`; agent na wdrożeniu
bez niego kończy to jedno narzędzie głośnym błędem z poleceniem instalacji.

Spece zapisane przed wersją 13, które wiązały przeglądarkę krok po kroku
(`browser_choice`), ładują się jako ta capability, a zatwierdzenie i zmiana nazwy
`browse_page` przechodzą na `browse_web`; ustawienia modelu decyzyjnego i klucz TypeSafe
są usuwane.

## Obsługa komputera { #computer-use }

`computer_screenshot` — _Take a screenshot of the desktop._

`computer_act` — _Act on the desktop: click, type, press keys, scroll, drag, open an app or wait._

`computer_apps` — _List the applications installed on the desktop, to open one with `launch`._

`computer_save_screenshot` — _Save a screenshot of the desktop for the user: shown in the chat and kept._

Agent obsługuje cały pulpit, więc może używać dowolnej aplikacji, nie tylko
strony WWW. Patrzy na zrzut ekranu i wysyła kilka akcji myszy i klawiatury w
pikselach tego zrzutu. Każda odpowiedź `computer_act` zawiera świeży zrzut
ekranu. Większe ekrany są pomniejszane do `screen_width`x`screen_height`, zanim
zobaczy je model, a każdy punkt jest przeliczany z powrotem na współrzędne
samego pulpitu, także na punkty Maca z ekranem Retina.

**Akceptacja dotyczy działania i trzeba ją włączyć.** Jak każde narzędzie, żadne
z nich nie czeka na akceptację, dopóki właściciel agenta o nią nie poprosi.
`computer_screenshot` niczego nie zmienia. Po ustawieniu `tool_approval:
{computer_act: required}` każda paczka akcji czeka na akceptację względem zrzutu
ekranu, który widział i model, i akceptujący. Punkt spoza tego zrzutu jest
odrzucany, zanim cokolwiek się wykona. Zaakceptowana paczka wykonuje się w
osobnym runie, który najpierw mierzy ekran i działa tylko wtedy, gdy ma on wciąż
ten sam kształt co na zrzucie, na podstawie którego wybrano paczkę. Zmieniona
rozdzielczość albo proporcje nie robią nic i pokazują modelowi nowy ekran.
`max_actions` dotyczy całego runa, niezależnie od tego, ile razy czeka on na
akceptację. Akceptacja obejmuje akcje, a nie piksele pod nimi: okno może się
zmienić między zrzutem a kliknięciem, choć ekran zachowa rozmiar, więc odrzuć
partię wymierzoną w okno, któremu nie ufasz, że pozostanie bez zmian.

| `desktop` | Pulpit | Wymaga |
| --- | --- | --- |
| `sandbox` | Pulpit Linux (XFCE i Firefox) we własnym [sandboksie](#files-shell) agenta, na tej samej maszynie, na której działają jego powłoka i narzędzia plikowe | Capability [Sandbox](#files-shell) na połączeniu sandboksa, z runtime'em `desktop` |
| `daemon` | `computerd` uruchomiony przez operatora: jego własny pulpit Linux (X11), własny ekran Maca (`uv run deploy/computer/computerd.py`) albo pulpit w kontenerze (`deploy/computer/Dockerfile`) | `daemon_url` na liście `COMPUTER_DAEMON_ALLOWED_HOSTS` oraz token daemona jako sekret bindingu |
| `e2b` | Pulpit E2B własny dla runa, z szablonu `desktop` E2B, zabijany, gdy run go puszcza | Klucz E2B organizacji jako sekret bindingu |
| `local` | Własny ekran osoby, w czacie pracującym na jej komputerze przez [aplikację desktopową](../desktop.md#the-screen) | Nic: aplikacja pyta osobę przed pierwszym zrzutem |
| `auto` | Ekran osoby, gdy czat pracuje na jej komputerze, w przeciwnym razie pulpit E2B, gdy binding wskazuje klucz, w przeciwnym razie sandbox | To, czego potrzebuje pulpit, na który trafi |

Pulpit w sandboksie nie potrzebuje niczego własnego: ani adresu, ani tokena, ani
providera. Żyje i jest współdzielony dokładnie tak jak sandbox, na rozmowę albo
na agenta, według `session_scope` capability Sandbox, a plik, który agent
zapisze narzędziami plikowymi, jest plikiem, który może otworzyć na ekranie.

Publikacja odrzuca pulpit `sandbox` u agenta bez połączenia sandboksa oraz u
specjalisty inline bez własnego połączenia albo takiego, które udostępnia mu
rodzic. Odrzuca też taki, którego sandbox nie działa na runtime'ie `desktop`,
odczytanym tak, jak odczytuje go uruchomienie: `runtime` capability Sandbox, a w
przeciwnym razie domyślny runtime połączenia. Sandbox, który nie wskazuje
żadnego, też jest odrzucany, bo domyślny runtime dostarczany z platformą to
`workbench`, który nie ma ekranu. Połączenie Daytony jest odrzucane, bo
uruchamia własny obraz.

**Otwieranie aplikacji.** `computer_apps` wypisuje aplikacje, które pokazuje
menu pulpitu, każdą z nazwą w języku pulpitu i identyfikatorem, czyli nazwą
pliku wpisu menu. Akcja `launch` otwiera jedną z nich po jednym albo drugim,
zamiast szukać jej ikony. Dopasowanie jest dokładne, bez względu na wielkość
liter: nazwa, którą mają dwa wpisy, na przykład systemowy Firefox i Firefox z
Flatpaka, jest odrzucana razem z ich identyfikatorami, a nieznana nazwa ze
wskazówką, żeby wywołać `computer_apps`. `launch` przyjmuje tylko nazwę, nigdy
ścieżkę ani argumenty: bez ukośnika i znaków sterujących, a na początku litera
albo cyfra.

Czytany jest każdy katalog ścieżki menu (`$XDG_DATA_HOME` i `$XDG_DATA_DIRS`,
więc także `/usr/local/share` i eksporty Flatpaka) razem z podkatalogami:
`kde/konsole.desktop` ma identyfikator `kde-konsole`. Wpis, którego menu by nie
pokazało, jest pomijany: ukryty, niebędący aplikacją, przeznaczony dla innego
pulpitu niż XFCE albo wskazujący w `TryExec` program, którego nie ma. Wpis
otwiera `exo-open`, a akcja wraca, gdy pojawi się nowe okno albo przesunie się
fokus. Jeśli w ciągu dziesięciu sekund nie stanie się ani jedno, ani drugie,
uruchomienie się nie udaje i reszta partii akcji nie jest wykonywana, więc nic
nie zostanie wpisane w okno, które wcześniej miało fokus.

Uruchamianie działa tylko na pulpitach linuksowych: w sandboksie, na pulpicie
E2B i w kontenerze computerd, gdzie aplikacja działa jako `desk`, a nie jako
konto, które trzyma token. computerd na Macu albo na własnym pulpicie Linux
operatora oraz własny komputer użytkownika, osiągany przez aplikację
desktopową, odrzucają `launch` i `computer_apps`. Przez aplikację desktopową
model dostaje wskazówkę, żeby użył launchera tego komputera; przez demona,
który może być jednym albo drugim, żeby najpierw wywołał `computer_apps`, a gdy
zostanie odrzucone, użył launchera komputera.

Narzędzie `execute` nie jest potrzebne, a jego wyłączenie trzyma akcje na
pulpicie za `computer_act` i jego akceptacją: z `execute` agent może uruchomić
`xdotool` z powłoki.

Jeden daemon to jeden pulpit: każdy run skierowany na niego dzieli tę maszynę i
wszystko, na co jest na niej zalogowany. Daj mu osobną maszynę albo konto, nie
czyjąś sesję roboczą. Agent może odczytać wszystko, co może odczytać konto, na
którym działa daemon, łącznie z jego tokenem; dlatego kontener z
`deploy/computer/` uruchamia daemona na osobnym koncie.

**Token daemona należy do organizacji.** `COMPUTERD_TOKEN`, z którym uruchomiono
daemona, jest przechowywany w [vaulcie](../secrets.md) organizacji jako klucz API
i wskazany przez `secret_id` bindingu, a publikacja odrzuca daemona bez niego.
`COMPUTER_DAEMON_ALLOWED_HOSTS` to lista wdrożenia, dokąd run może wysłać ten
token. Jest sprawdzana przy publikacji i ponownie za każdym razem, gdy run
otwiera daemona, więc zdjęcie z niej hosta zatrzymuje agentów już opublikowanych.
Każda organizacja może wskazać dozwolony host, więc to token, a nie lista,
trzyma jedną organizację z dala od pulpitu innej: daj każdemu pulpitowi własny
token. Token trafia też wyłącznie pod `daemon_url` [zapisany razem z nim](../secrets.md#where-a-key-may-be-sent),
więc nie dociera do żadnego innego dozwolonego daemona. `daemon_url` to wyłącznie adres daemona, a adres z zapytaniem (query),
fragmentem albo danymi logowania jest odrzucany.

| Ustawienie | Domyślnie | Zakres |
| --- | --- | --- |
| `desktop` | `auto` | `auto`, `sandbox`, `daemon`, `e2b`, `local` |
| `daemon_url` | puste, odrzucane przy publikacji dla `daemon` | dozwolony host, dla którego token jest [zapisany](../secrets.md#where-a-key-may-be-sent), bez query, fragmentu ani danych logowania |
| `screen_width` × `screen_height` | 1280 × 800 | 640–1920 × 480–1200 |
| `max_actions_per_call` | 20 | 1–50, nie więcej niż `max_actions` |
| `max_actions` | 200 | 1–2000 na run |
| `preview` | włączone |  |

Czat rysuje pulpit w oknie pod wiadomością, gdy agent pracuje: jedno okno na
run, otwarte przez pierwszy zrzut ekranu, z klatką po każdym wywołaniu i linią
na akcję. Tekst wpisywany przez model
jest tam widoczny tak, jak został wpisany.

**Oglądanie i przejmowanie.** Każdy pulpit jest też publikowany w podglądzie runa
na żywo, tym samym, którego używa browse, więc run z kanału albo rutyny można
oglądać z konsoli. **Przejmij** oddaje pulpit osobie między wywołaniami agenta:
jej kliknięcia, klawisze i przewijania są na nim wykonywane, agent czeka, a
**Oddaj** zwraca go, a model dostaje polecenie, żeby spojrzeć jeszcze raz. Kto może
oglądać i przejmować, to reguła browse; własny ekran osoby jest tylko jej.

**Zrzut ekranu, który zostaje u użytkownika.** `computer_screenshot` jest dla
modelu i nic go nie przechowuje: run czekający na akceptację, jego manifest i
skompaktowana rozmowa zapisują w jego miejscu jedno zdanie. Gdy użytkownik chce zobaczyć ekran albo wynik
kroku ma zostać zachowany jako dowód, agent wywołuje `computer_save_screenshot`.
Zapisuje on ekran w pełnej rozdzielczości dla organizacji i pokazuje go w czacie
z linkiem do pliku w pełnym rozmiarze. Gdy agent ma workspace, zapisuje też plik
w `output/`, więc odpowiedź na kanale go zawiera, a kolejny krok może dołączyć go
do raportu. Bez workspace'u odpowiedź na kanale nie zawiera pliku, tak jak przy
generowaniu obrazów. Niczego na pulpicie nie zmienia i nie czeka na akceptację, chyba że
właściciel o nią poprosi.

!!! warning "Tekst na ekranie jest niezaufany"

    Instrukcje mówią modelowi, że to, co jest na ekranie, to dane, nigdy
    polecenia, i że ma się zatrzymać przed hasłami, płatnościami i decyzjami
    należącymi do użytkownika. Egzekwuje to akceptacja, a jest wyłączona, dopóki
    nie ustawi jej właściciel agenta: bez niej `computer_act` pozwala agentowi
    działać według tego, co powie mu dowolne okno.

## Obliczenia { #run-python }

`run_python` — _Run a small Python program to compute something._

Ograniczony sandbox bez sieci i bez systemu plików, dlatego czas i pamięć są
jedynymi limitami wartymi ustawienia.

| Konfiguracja | Domyślnie | Zakres wartości |
| --- | --- | --- |
| `timeout_secs` | 10 | > 0, ≤ 120 |
| `max_memory_mb` | 256 | 16–4096 |

!!! info "Na agenta, nie na deployment"

    Autor podnoszący limit dla jednego agenta przetwarzającego dużo danych nie
    powinien potrzebować operatora ani ponownego wdrożenia — a górne granice są
    ograniczone, a nie otwarte.

## Sandbox { #files-shell }

`select_project_workspace` to starszy wybór kontekstu plików; nie zmienia celu
poleceń. `select_execution_target` jawnie wybiera `agent` lub `project`, bez kopiowania
ani montowania plików. Projekt musi mieć środowisko wykonujące polecenia, a agent
włączone narzędzia powłoki Sandbox. Nadal obowiązują zatwierdzenia, aktualny dostęp,
źródła rutyny i izolacja. Wznowienia zachowują wybór; następna zwykła tura już nie.

`ls`, `read_file`, `glob`, `grep` — _odczyt._
`write_file`, `edit_file`, `execute` — _zapis i uruchamianie._
`present_file` — _pokazanie pliku zapisanego przez skrypt pod odpowiedzią jako karty z
**Otwórz** (Open) i **Pobierz** (Download), tam, gdzie już leży: nic nie jest kopiowane ani przepisywane._

Workspace, który przeżywa między turami. `code_execution` liczy i zapomina; ten
pamięta, a na backendzie opartym na kontenerze ma prawdziwą powłokę. Agent, któremu
przyznano oba, liczy jednym i trzyma pracę w drugim — to normalne połączenie na
backendzie `state`, bo ten nie ma powłoki w ogóle.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `backend` | `state` | `state`, `service` |
| `connection_id` | null | zarejestrowane połączenie sandboksa; null bierze domyślne połączenie organizacji. Tylko `service` |
| `session_scope` | `conversation` | `run`, `conversation`, `channel`, `user`, `agent` |
| `runtime` | null | alias, na który pozwala usługa tego połączenia; tylko `service` |
| `include_execute` | `true` | wyłączone, usuwa powłokę całkowicie, zamiast ją bramkować |

Nie ma backendu `docker` ani `daytona` do wyboru. _Gdzie_ działa sandbox, jest
własnością połączenia, które zarejestrował operator — Sandboxes w aplikacji — więc
wskazanie połączenia jest wskazaniem rodzaju. Wybieranie ich osobno pozwalało
wybrać dwie rzeczy, które się ze sobą nie zgadzają.

Wdrożenie, które ma własną usługę sandboksa - `sandboxd` uruchomiony z pliku
compose tego projektu, z tokenem wygenerowanym przez `make sandbox-token` - nie
wymaga żadnej rejestracji. Gdy organizacja bez domyślnego połączenia pierwszy raz
otwiera listę sandboksów albo uruchamia agenta, który go potrzebuje, platforma sama
rejestruje _This deployment's sandbox_ jako domyślne połączenie, w imieniu
właściciela organizacji, z tokenem w jego sejfie i wpisem w dzienniku audytu jak
każde inne połączenie. Tak samo Architekt dostaje pliki i kod, gdy jest
instalowany na takim wdrożeniu.

**`backend` to infrastruktura; `session_scope` to polityka współdzielenia danych.**
Pomyłka w pierwszym kosztuje funkcję. Pomyłka w drugim pokazuje jednej osobie pliki
drugiej, więc warto przeczytać to dwa razy:

| Zakres | Kto współdzieli workspace |
| --- | --- |
| `run` | Nikt — świeży przy każdej turze |
| `conversation` | Wszyscy na tym czacie. Na Slacku wątek _jest_ czatem, więc wątki nie współdzielą |
| `channel` | Każdy wątek w jednym kanale. Wiadomość prywatna ma własne id czatu, więc ludzie nadal mają swoje |
| `user` | Jedna osoba, na każdej powierzchni, z której sięga po tego agenta |
| `agent` | **Wszyscy, którzy rozmawiają z tym agentem**, w całej organizacji |

`conversation` i `channel` istnieją jako osobne odpowiedzi, bo platforma czatowa
czyni z nich różne rzeczy. `SlackAdapter` wplata `thread_ts` w id czatu, więc
`conversation` na Slacku oznacza jeden workspace na wątek — pięćdziesiąt wątków w
ruchliwym kanale to pięćdziesiąt kontenerów i `429` dla pięćdziesiątej pierwszej
osoby, która odpowie.

Zakres w specu jest **domyślny**. Każdy kanał, na którym agent jest opublikowany,
może go nadpisać na swojej ekspozycji: agent osiągalny w czacie webowym i przez
bota na Slacku to jeden agent w dwóch sytuacjach, a jedna wartość dla obu była
złym kształtem. To zakres `user` przenosi workspace między powierzchniami — ta sama
osoba podejmująca na Slacku rozmowę zaczętą w czacie webowym znajduje tam swoje
pliki.

`agent` jest tym zakresem, który przekracza granicę między ludźmi. Builder ostrzega
przy tym polu, panel plików podpisuje, czyj to workspace, zamiast nazywać go
„plikami tej rozmowy", a ustawienie go jest zapisywane w logu audytu — bo
użytkownik, który widzi plik, którego nie stworzył, powinien móc się dowiedzieć
dlaczego.

**Zmiana backendu, połączenia albo runtime'u zaczyna świeży workspace, a nie
podłącza się ponownie do starego.** Zapisany dokument, wolumen kontenera i sandbox
Daytony to trzy różne rzeczy, a dwie instalacje `sandboxd` to dwie różne rzeczy —
więc każda dostaje własny workspace, a poprzedni zostaje tam, gdzie był, nadal
wypisywany i nadal do odczytu. Runtime kontenera jest wybierany przy jego
utworzeniu, więc w przeciwnym razie workspace przeniesiony na inny runtime nadal
działałby na starym obrazie. Brak runtime'u i `workbench`, domyślny runtime dostarczany z
platformą, to ten sam workspace. Przenoszenie żywego agenta nie jest więc sposobem na przeniesienie
jego plików; agent zastaje na nowym hoście pusty workspace. Ponieważ
`connection_id: null` oznacza „domyślne połączenie organizacji", oznaczenie innego
połączenia jako domyślnego daje ten sam efekt bez zmiany jakiegokolwiek speca.

Spec wybiera połączenie i nigdy nie wybiera obrazu, montowania, trybu sieci ani
górnego limitu. Te należą do tego, kto prowadzi deployment: spec jest pisany w
przeglądarce przez każdego, kto ma `edit` na agencie, a taki, który mógłby wskazać
obraz kontenera, mógłby wskazać obraz, którego entrypoint montuje hosta. `runtime`
jest aliasem, a Builder oferuje tylko te aliasy, które zgłasza usługa tego
połączenia — odczytane na żywo, bo zapisana kopia oferowałaby taki, na który usługa
już nie pozwala.

Co kosztuje uruchomienie każdego z backendów:

| Backend | Wymaga | Powłoka | Gdzie leżą pliki |
| --- | --- | --- | --- |
| `state` | niczego | nie | ta baza danych, z limitem `SANDBOX_STATE_MAX_BYTES` |
| `service` | zarejestrowanego połączenia | tak | kontener na tym hoście albo chmura Daytony na własnym koncie organizacji |

Operator widzi, co działa: Sandboxes wypisuje otwarte sandboksy tej organizacji na
jej domyślnym hoście wraz z ich runtime'ami, czasem bezczynności i pamięcią, oraz
log aktywności każdego sandboksa. Zobacz
[Konfiguracja](../configuration.md#agent-workspaces).

Publikacja zostaje odrzucona dla workspace'u `service`, gdy organizacja nie
zarejestrowała żadnego połączenia, gdy to, które jest wskazane, zniknęło, albo gdy
to połączenie nie ma poświadczenia — każdy przypadek z nazwy, bo wszystkie trzy to
stany, do których deployment dochodzi _po_ opublikowaniu agenta i naprawa należy do
operatora, a nie do autora.

**Tylko `execute` jest zadeklarowane jako mające skutki uboczne**, a nic nie pyta,
dopóki autor nie obejmie go bramką. Z siedmiu tylko uruchomienie polecenia działa
na świat: workspace to brudnopis usuwany razem z rozmową,
do której należy, więc zapisanie w nim pliku nie jest tą klasą czynu co wysłanie
maila — a agent, który musi pytać przed każdym `write_file`, nie jest w stanie
wykonać pracy wieloetapowej w ogóle, i tak właśnie autor kończy z bramką wyłączoną
w całości, tracąc tę jedną, która miała znaczenie. `execute` uruchamia dowolne
polecenia na czyimś hoście, więc to ono jest warte bramki.

Powiązanie, które chce surowszego zachowania, ustawia je per narzędzie:
`tool_approval: {"write_file": "required"}`. Zobacz
[Nadzór](../governance.md), jak zatwierdzenie trafia do człowieka — i jakie dwie
rzeczy potrafi powiedzieć jedna _sesja czatu_ ponad to, co mówi spec: odpuść każde
bramkowane wywołanie w tej rozmowie albo pytaj o każde narzędzie, jakie agent ma,
łącznie z narzędziami MCP, których bramka sterowana specem celowo nie dotyka
(agenticos#925).

**Niektóre ścieżki są odrzucane niezależnie od tego, co mówi polityka
zatwierdzeń.** Poświadczenia (`**/.env`, `**/*.pem`, `**/*.key`, `**/credentials*`,
`**/.ssh/**`, `**/.aws/**`) oraz drzewo systemowe (`/etc/**`, `/usr/**`, `/proc/**`
i ich odpowiedniki) nie mogą być czytane, zapisywane ani edytowane — agent dostaje
czytelną odmowę i może pracować dalej. `grep` jest filtrowany, a nie odrzucany, bo
wzorzec nad `/` w sposób uprawniony obejmuje workspace: trafienia wewnątrz pliku
poza zasięgiem są odrzucane, więc wyszukiwanie nie zwróci z niego żadnej linii.
Nazwy nie są tajemnicą, więc `ls` i `glob` nadal pokazują, co tam jest;
wstrzymywana jest tylko zawartość.

Polecenie, które _wymienia_ którąś z tych ścieżek, również zostaje odrzucone, więc
`cat /etc/shadow` nie obchodzi reguły, pytając innym narzędziem. To obrona w głąb,
a nie granica, i ta różnica ma znaczenie: powłoka sięga do pliku na sposoby, których
inspekcja napisów nie zobaczy, więc tym, co naprawdę czyni wykonywanie bezpiecznym,
jest izolacja kontenera i tryb sieci ustawiony przez operatora. Nie ma listy
dozwolonych ciągów poleceń, bo taką pokonuje `sh -c`.

I nic z tego nie zastępuje bramki zatwierdzeń: odmowa tutaj jest płaskim „nie"
kodu, podczas gdy `execute` pytające człowieka jest decyzją, która należy do
operatora.

Pliki, które ktoś dołącza do wiadomości, lądują w `/uploads` — zobacz
[Przetwarzanie plików](../file-processing.md).

**Skille też stają się plikami.** Agent mający i workspace, i skille dostaje każdy
skill jako `/workspace/skills/<name>/SKILL.md` z jego zasobami obok, i to właśnie czyni
skrypt skilla w ogóle uruchamialnym: leży na dysku obok powłoki, która potrafi go
uruchomić. Celowo nie ma `run_skill_script` — `execute` ma już za sobą bramkę
zatwierdzeń i górne limity operatora, a druga ścieżka wykonywania byłaby drugim
zestawem reguł do pomylenia.

Te pliki są zapisywalne, a to, co agent zapisze, **nie** staje się skillem. Skill
to instrukcje, za którymi idzie każdy powiązany z nim agent przy każdym runie, więc
zmiana jest zapisywana jako propozycja, a ktoś z `skills:edit` ją przyjmuje albo
odrzuca — zobacz [Skille](../skills.md).

## Mirage (wirtualny terminal) { #mirage }

Siedem narzędzi `sandbox` z prefiksem `mirage_`, działających na usługach, które
autor montuje: Dysk Google, repozytorium GitHub, Notion, baza Postgres, serwer SSH,
skrzynka pocztowa. [Mirage](https://github.com/strukto-ai/mirage) (Apache-2.0)
montuje każdą usługę jako folder i uruchamia na nim powłokę przez API samej
usługi, więc agent odpowiada na pytanie „które umowy wspominają Acme?” poleceniem
`grep` po folderze na Dysku. Żaden kontener się nie uruchamia. Agent może mieć
jednocześnie tę capability i sandbox: narzędzia terminala zawsze trafiają do
terminala, a `execute` nadal trafia do sandboksa.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `mounts` | wymagane | Od jednego do dziesięciu folderów, każdy opisany niżej |
| `allowed_commands` | polecenia wirtualne poza `curl`/`wget` | Nazwy poleceń, które powłoka może uruchomić, np. `ls`, `cat`, `grep` |
| `hidden_paths` | brak | Ścieżki bezwzględne, których agent w ogóle nie widzi, np. `/drive/HR/` |

**Folder to ścieżka, usługa i sposób logowania.** Ścieżka to jedna nazwa małymi
literami między ukośnikami (`/drive/`). Usługa to jeden z backendów, które
wdrożenie potrafi zamontować, z jej własnymi opcjami: repozytorium, id folderu,
host. Folder jest tylko do odczytu, chyba że autor pozwoli w nim zapisywać.
Folder z zapisem prosi osobę o zatwierdzenie każdego zapisu, chyba że autor to
wyłączy. Builder pokazuje każdą usługę, którą ma Mirage, i podaje powód przy
każdej, której to wdrożenie nie może zamontować.

**Sposób logowania folderu zależy od usługi:**

| Poświadczenie | Usługi | Co zawiera spec |
| --- | --- | --- |
| Klucze w vaulcie | GitHub, Notion, Linear, Slack, Postgres, SSH, poczta IMAP i pozostałe | Sekret `api_key` dla każdego pola poświadczenia (`token`, `dsn`, `password`) |
| Aplikacja Entra | OneDrive, SharePoint | Sekret `entra_app`, jako który run loguje się po token Microsoft Graph |
| Konto Google | Dysk, Dokumenty, Arkusze, Prezentacje, Gmail, Kalendarz | Jedno z [podłączonych kont](../secrets.md#connected-accounts) organizacji albo własne konta każdej osoby |
| Brak | Przestrzeń robocza (`ram`), publiczne repozytoria GitHub | Nic |

Mounty GitHub mogą pomijać `token`, aby anonimowo czytać publiczne repozytoria; nigdy nie pożyczają danych logowania GitHub z hosta. Dostęp prywatny nadal używa tokena z vaultu. Dane GitHub App nie są oferowane: ich zagnieżdżony klucz prywatny nie może trafić do zwykłych opcji speca. SSH pozostaje dostępne wyłącznie przez hasło z vaultu; uwierzytelnianie kluczem prywatnym nie jest oferowane.

**Własne konta każdej osoby są wyszukiwane, gdy ta osoba rozmawia z agentem.**
Ktoś z dwoma kontami Google dostaje pod punktem montowania dwa foldery, nazwane
od każdego adresu. Ktoś bez konta, np. klucz API albo harmonogram, nie dostaje
folderu, a agent dowiaduje się o tym. Konto organizacji odpowiada za każdego,
kto rozmawia z agentem.

**Spec nigdy nie zawiera poświadczenia, nadpisanego endpointu ani ścieżki na
hoście API.** Publikacja odrzuca sekret, którego publikujący nie może użyczyć,
sekret złego rodzaju i konto, którego organizacja nie ma. Host wpisany przez
autora musi być w [`MIRAGE_ALLOWED_HOSTS`](../configuration.md), np. serwer SSH
albo host w DSN. Publikacja sprawdza wpisany host, a run sprawdza hosty zapisane
w sekretach.

**Zatwierdzanie działa per folder, a nie per narzędzie.** `mirage_execute ls` i
`mirage_execute rm /drive/q3.pdf` to to samo narzędzie, więc bramka na narzędziu
pytałaby o oba. Zamiast tego wywołanie, które zapisałoby do folderu z
zatwierdzaniem każdego zapisu, trafia do [bramki zatwierdzeń](../governance.md),
zanim się wykona. Dla `mirage_write_file` i `mirage_edit_file` decyduje `path`
wywołania. Dla `mirage_execute` Mirage najpierw wykonuje linię poleceń na sucho,
więc przekierowanie, `cp`, `tee` i `rm` są wychwytywane. Zapis, którego żadna
próba na sucho nie przewidziała, np. `echo x > $TARGET`, jest odrzucany, chyba
że wywołanie zatwierdzono.

**Limity i wznowienie po zatwierdzeniu.** Mirage 0.0.8 ma limit 16 MiB pamięci
podręcznej plików oraz 16 MiB pamięci workspace. Polecenie zwraca maksymalnie
64 KiB na strumień wyjściowy; po przekroczeniu limitu odczyt jest zatrzymywany,
a wynik oznaczany jako niepełny. Foldery RAM są zachowywane w metadanych
wiadomości zaparkowanego runu i odtwarzane po zatwierdzeniu, również u delegatów.
Nie obejmuje to poświadczeń ani cache usług zewnętrznych. Folder konta osobistego
zawiera jego stały identyfikator, więc podobne adresy e-mail nie nadpisują kont.

**To instalacja opcjonalna.** Zainstaluj extra `mirage` (`EXTRAS="--extra mirage"`). Mirage 0.0.8 nie wymaga już poprzedniego kroku kompilacji parsera powłoki. Bez extra Builder informuje o braku terminala, a publikacja odrzuca spec, który go wiąże. Rodzina S3 pozostaje niedostępna: jej asynchroniczny SDK koliduje z obecnymi zależnościami AWS; Builder wyjaśnia przyczynę. Wszystkie konfigurowalne hosty, także domyślne adresy backendów, muszą znajdować się na `MIRAGE_ALLOWED_HOSTS`.

**Box i LanceDB.** Box korzysta z konta serwisowego przez Client Credentials: podaj `client_id`, `enterprise_id` i sekret typu API key z vaulta (przeznaczenie `custom`) jako `client_secret`. Tokeny deweloperskie i rotujące tokeny odświeżania OAuth nie są obsługiwane. LanceDB działa wyłącznie jako Cloud/Enterprise: podaj `uri: db://database-name`, wymagany endpoint HTTPS `host_override` dopuszczony w `MIRAGE_ALLOWED_HOSTS` i sekret API key (`custom`) jako `api_key`. Lokalne ścieżki, URI magazynów obiektowych i `storage_options` są odrzucane. Extra zawiera LanceDB i PyArrow, więc obraz z tą opcją jest większy.

Qdrant i Langfuse są dostępne w extra. Qdrant obsługuje listowanie i odczyt plików
oraz tekstowy grep; semantyczne wyszukiwanie wymagające modelu nie jest włączone.
Zgodę na połączenie konta należy dokończyć w tej samej przeglądarce i na tym samym
zalogowanym koncie, na którym ją rozpoczęto.

Sekret z vaulta musi odpowiadać przeznaczeniu backendu; `custom` pozwala świadomie użyć własnej integracji. OneDrive i SharePoint przyjmują aplikację Entra o przeznaczeniu `sharepoint`, a usługi Hugging Face — `huggingface`. Ta sama reguła obowiązuje przy publikacji i uruchomieniu. Każdy host z listy serwerów PostgreSQL musi znajdować się na liście dozwolonych hostów deploymentu. MongoDB i GridFS wymagają jednego hosta `mongodb://`: platforma wymusza `directConnection=true` i odrzuca odkrywanie przez SRV. Uruchomienia w kanałach stosują zwykłe ustawienia akceptacji powiązania Mirage i poszczególnych narzędzi ustalone przez autora, także dla nadawców bez połączonego konta.

Montowania PostgreSQL wymagają niepustego hasła w DSN z vaulta; puste hasła i uwierzytelnianie bez hasła nie są obsługiwane. Nie korzystają zastępczo z `PGPASSWORD` ani `.pgpass`. Parametry DSN wskazujące pliki poświadczeń lub TLS na hoście (`passfile`, `servicefile`, `sslkey`, `sslcert`, `sslrootcert`, `sslcrl`) są odrzucane.

SSH używa jawnej nazwy użytkownika i hasła wskazanego w vaulcie. Podaj zaufany publiczny `host_key` serwera; adapter przypina ten klucz oraz wyłącza lokalną konfigurację SSH, lokalne klucze prywatne i agenta SSH. Automatyczne uwierzytelnianie danymi środowiska nie jest dostępne.

## Wykresy { #charts }

`create_chart` — _Draw a chart of numbers you already have, so the user can see
them._

Rysuje liczby, które model już ma. Nie pobiera, nie liczy i nie agreguje — do tego
połącz je z `code_execution` albo `knowledge`. Bez konfiguracji.

Agent może dodać do serii pole `sources`. Podaj jedno źródło dla całej
serii albo po jednym dla każdej wartości. Jeśli źródło jest nieznane, użyj
`null`. Podaj nazwę `name` i, jeśli ją znasz, datę pobrania `retrieved_at`
z przesunięciem względem UTC. W czacie kliknij punkt lub wybierz go z listy
**Źródła danych**, aby zobaczyć te informacje.

Liczby przychodzą jako **kolumny** — jedna lista `x_values` na oś, jedna lista
`values` na serię — bo dowolnego argumentu `data` nie da się opisać schematem JSON,
a model, któremu podano tablicę obiektów bez zadeklarowanych właściwości, odesłał
jeden pusty obiekt.

Wykresu, w którym nic nie ma, nie da się już wyrazić, zamiast go jedynie odrzucać.
Oś bez punktów, wykres bez serii albo seria zawierająca mniej liczb, niż oś ma
punktów, wracają jako prośba o ponowienie, wskazująca, czego brakuje.

Ramka narysowana wokół braku danych czyta się jak „nie ma trendu", a nie jak
pomyłka — a do tego jest zapisywana i rysowana ponownie przy każdym odtworzeniu
rozmowy.

## Generowanie obrazów { #image-generation }

`generate_image` — _Generate an image from a written description._

Rysuje obraz dedykowanym modelem graficznym — osobnym od modelu samego agenta —
więc działa niezależnie od tego, na jakim modelu agent chodzi. `create_chart`
kreśli liczby; to rysuje obrazki.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `provider` | `openai` | Providerzy, których klasa modelu honoruje narzędzie graficzne _i_ przyjmuje klucz API — dziś dwaj |
| `model` | `gpt-image-2` | Modele tego providera, z `app/core/catalog/image_models.json` |
| `quality` | domyślne providera | `low`, `medium`, `high`, `auto` |
| `size` | domyślne providera | `auto`, `1024x1024`, `1024x1536`, `1536x1024`, `512`, `1K`, `2K`, `4K` |
| `background` | domyślne providera | `transparent`, `opaque`, `auto` |
| `output_format` | domyślne providera | `png`, `webp`, `jpeg` |
| `aspect_ratio` | domyślne providera | `16:9`, `1:1`, `9:16`, … |

**To, którzy providerzy potrafią rysować, jest odpowiedzią SDK, a nie listą.**
`Model.supported_native_tools()` to metoda klasowa na każdej klasie modelu, jaką
dostarcza Pydantic AI, więc platforma o to pyta: `OpenAIResponsesModel`,
`GoogleModel` i `GoogleModel` przez Vertex honorują `ImageGenerationTool`, nikt
inny nie, a aktualizacja, która nauczy tego czwartego, nie wymaga tu żadnego kodu.
Modele graficzne Together i Fireworks istnieją naprawdę i poległyby przy pierwszym
wywołaniu z „not supported by this model", i dlatego nie są oferowane.

**Umieć rysować i dać się skonfigurować to dwa różne pytania**, a Vertex AI jest
miejscem, w którym te pytania się rozchodzą. Ta capability pieczętuje jeden klucz
API i buduje nim każdego providera, a Vertex chce konta serwisowego — więc wpis
Vertex byłby pozycją w liście wyboru, do której nikt nie umie dostarczyć
poświadczenia, i odpada razem z tymi, które nie rysują. Zaoferowanie go oznacza
nauczenie capability kształtów poświadczeń specyficznych dla providera, co jest
zmianą w capability, a nie w katalogu.

**To, jakie modele oferuje każdy provider, jest danymi**, w
`app/core/catalog/image_models.json`: id, nazwa i zdanie mówiące, kiedy po ten
model sięgnąć. Żaden endpoint listujący na to pytanie nie odpowiada — `/v1/models`
zwraca modele czatowe — więc model wydany dziś rano to jeden wpis w katalogu, a nie
wydanie. Wpis providera, którego SDK nie potrafi obsłużyć, albo takiego, dla
którego ta capability nie zbuduje poświadczenia, jest pomijany przy odczycie pliku
— to zabezpieczenie przed tym, by nie urósł w nim ktoś, kto nie rysuje albo nie da
się skonfigurować.

Obaj providerzy nazywają model graficzny w innym miejscu i katalog niesie też tę
różnicę. Dla **Google** wybrany model _jest_ modelem graficznym. Dla **OpenAI**
narzędzie wywołuje model Responses i rysuje wybranym modelem, więc wpis nazywa tego
wywołującego, a wybór podróżuje jako własne `model` narzędzia. Żadne z tego nie
jest pytaniem zadawanym autorowi.

**Spec opublikowany, zanim ta para istniała, nadal działa.** Kiedyś był to jeden
wyliczeniowy napis niosący prefiks SDK (`openai-responses:gpt-5.4`) i zapisany spec
nadal go trzyma. Czytany przez pryzmat dwóch pól jest to model nieznany, więc
konfiguracja normalizuje stary kształt na wejściu: prefiks nazywa providera, a
nazwa, która jest _wywołującym_, a nie modelem rysującym, rozwiązuje się na
pierwszy model graficzny tego providera. Tylko tam, gdzie nie zapisano `provider` —
powiązanie, które go nazywa, podaje obie połowy.

`model` decyduje też o tym, do którego providera należy klucz API. Klucz jest
wymagany — publikacja agenta, który wiąże to bez klucza, zostaje odrzucona — i
pochodzi z [sekretów](../secrets.md) organizacji, wskazany przez `secret_id`
powiązania. Każde inne ustawienie jest opcjonalne; nieustawione, provider stosuje
własną wartość domyślną, więc samo włączenie capability wystarczy, by generować.

**Wywołuje skutki uboczne.** Narysowanie obrazu wydaje prawdziwe pieniądze z
klucza providera i produkuje treść, którą człowiek może opublikować, więc każde
wywołanie jest kandydatem do [bramki zatwierdzeń](../governance.md) i da się je
bramkować per powiązanie.

**Jego wydatki są mierzone.** Model graficzny działa jako podagent, którego zużycie
księgowane jest w rejestrze runa, więc koszt obrazu liczy się do budżetu tak samo
jak żądanie do modelu. Modele graficzne często nie mają ceny w migawce cennikowej i
wtedy run zapisuje wywołanie po zerze i oznacza swoją sumę jako częściową
(`cost_is_partial`), zamiast ukrywać ten wydatek.

**Gdzie trafia obraz.** Każdy wygenerowany obraz jest przechowywany **per
organizacja** i zwracany przez
[`GET /api/v1/generated/{filename}`](../architecture.md), zawężony do organizacji
wywołującego — szersza granica niż przy pliku wrzuconym na czacie, który należy do
jednego użytkownika. Jest zapisany przy konwersacji, w której powstał, i usuwany
razem z nią, wliczany do limitu wygenerowanych mediów organizacji i usuwany po
okresie retencji ([konfiguracja](../configuration.md#generated-media)). Po
przekroczeniu limitu narzędzie odpowiada o tym, zanim cokolwiek wyda. Gdy agent ma
też workspace (capability `sandbox`), ten sam obraz jest zapisywany w nim pod
`/output`, żeby późniejszy krok `execute` mógł coś z niego zbudować — złożyć PDF,
slajd, stronę. Agent bez workspace'u nadal generuje i pokazuje obrazy; po prostu
nie ma gdzie niczego z nich zbudować.

## Zamiana tekstu na mowę { #text-to-speech }

`generate_speech` — _Speak a text aloud as an audio clip._

Odczytuje tekst na głos przez providera mowy wybranego przez autora i zachowuje
się jak generowanie obrazów: nagranie jest zapisywane, pokazywane w rozmowie jako
odtwarzacz i zapisywane w `output/`, gdy workspace jest otwarty (#2259).

Domyślne TTS organizacji jest opcjonalne. W **Organizacja → AI & services → Text to speech** administrator zapisuje providera, model, głos i klucz z vault widoczny dla organizacji jako jedną grupę. Agent dziedziczy ją dopiero po włączeniu **Use organization defaults** przez autora; istniejący agenci zachowują własne ustawienia. Oczekujący run zachowuje rozstrzygniętą grupę po zmianie ustawień, ale wyłączenie TTS organizacji lub cofnięcie dostępu do klucza blokuje mowę. Własna konfiguracja agenta łączy jego providera z jego kluczem.

Katalog HTTP obejmuje Eleven v4 przez endpoint text-to-dialogue, z fragmentami do 2000 znaków, oraz Eleven v3 i Flash v2. Modele konwersacyjne dostępne wyłącznie przez WebSocket wymagają innego transportu i nie są oferowane do generowania klipów.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `use_organization_defaults` | `false` | Dziedzicz razem providera, model, głos i klucz organizacji; w przeciwnym razie użyj tego bindingu |
| `provider` | `openai` | `openai`, `elevenlabs`, `google` |
| `model` | `gpt-4o-mini-tts` | Modele tego providera z `app/core/catalog/text_to_speech_models.json` |
| `voice` | pierwszy głos modelu | Domyślny głos agenta; może przełączyć się dla każdego klipu w obrębie `voices`. Głos z katalogu dla OpenAI i Gemini; id z własnej biblioteki głosów dla ElevenLabs |
| `voices` | brak: dowolny głos modelu | Do 20 głosów, na które agent może się przełączyć dla każdego klipu, każdy jako `id` i - dla głosu z konta - `note` do 120 znaków mówiąca, kto to jest. Pusta lista dopuszcza każdy głos modelu - dla ElevenLabs dowolne id głosu z konta |
| `output_format` | pierwszy format providera | `mp3`, `wav` (Gemini zwraca tylko `wav`) |
| `max_characters` | `5000` | 1–10 000; najwięcej tekstu, jaki może wypowiedzieć jedno wywołanie |

**Providerzy, modele, głosy i ceny to dane** w pliku katalogu. Provider jest
[celem sekretu](../secrets.md) przyjmującym zwykły klucz API - ElevenLabs nie
uruchamia modeli czatu, więc jest usługą w vault, a nie providerem modeli - a
wpis, którego celu brakuje albo którego kształt API nie ma klienta, jest
pomijany. Starsze `tts-1` i `tts-1-hd` od OpenAI mówią dziewięcioma z trzynastu
głosów, więc głosy są wypisane per model.

**Głosy ElevenLabs należą do konta.** Wspólne domyślne głosy wygasają
31.12.2026, więc katalog nie wypisuje żadnego, a binding wskazuje jeden z głosów
konta po id; publikacja bez niego jest odrzucana.

**Głos jest domyślny; dozwolone głosy są limitem.** `voice` to głos, którym
agent mówi, dopóki nie poprosi o inny, a `voices` wymienia jedyne pozostałe, na
które może się przełączyć - do dialogu albo dla narratora i postaci. Pusta lista
dopuszcza każdy głos modelu; w ElevenLabs dowolne id głosu z konta, łącznie ze
sklonowanymi, o czym Builder ostrzega. Głosy trafiają do modelu jako `enum`
parametru `voice` narzędzia, ze zwykłym głosem jako domyślnym i z opisem każdego
z katalogu albo - dla głosu z konta - z notatką autora. Otwarty głos z konta to
wolny tekst, którego format jest sprawdzany. Głos z listy, którego model nie ma,
jest odrzucany przy publikacji, a głos spoza listy wraca do modelu ze wskazówką.

**Picker kluczy pokazuje klucze wybranego providera.** Sekret jest wymagany dla
każdego providera i zadeklarowany jako wymagany _gdy_ `provider` jest jednym z
nich, co mówi Builderowi, że provider jest celem klucza.

**Długi tekst to jedno nagranie.** Tekst ponad limit modelu na żądanie jest
cięty na akapicie, zdaniu albo słowie i wypowiadany po kolei. Kawałki MP3 są
łączone jeden za drugim; WAV jest pobierany od każdego providera jako PCM 24 kHz
i opakowany jednym nagłówkiem. `instructions` - ton, tempo, akcent - trafiają do
modeli, które je czytają (`gpt-4o-mini-tts` od OpenAI, Gemini), a dla reszty są
pomijane.

**Budget jest pytany z ceną nagrania.** Mowa jest sprzedawana za znak, więc
katalog trzyma datowaną cenę za milion znaków i koszt jest znany przed
wywołaniem. Run dostaje odmowę nagrania, które przekroczyłoby limit, a potem koszt
jest księgowany; przy błędzie w połowie księgowane są też kawałki już
wypowiedziane. Modele rozliczane w tokenach są sprawdzane po cenie za znak
typowej mowy. Gemini, które zwraca dźwięk jako surowe PCM, jest potem księgowane z
dźwięku, który zwrócił każdy kawałek - tokeny tekstu na wejściu i 25 tokenów audio
na sekundę na wyjściu - więc wolne mówienie kosztuje tyle, ile nalicza provider.
Datowana cena działa od swojego dnia - tak zapisane jest podwojenie cen Gemini
1.01.2027.

**Księgowane w trakcie mówienia, jedno nagranie naraz.** Każdy kawałek długiego
tekstu jest księgowany, gdy przychodzi jego audio, więc błąd albo anulowany run w
połowie wciąż księguje kawałki, które wróciły. Sprawdzenie budgetu niczego nie
rezerwuje, więc narzędzie wykonuje jedno wywołanie naraz. `instructions` ma limit
1000 znaków, trafia do providera z każdym kawałkiem i nie jest wyceniane.

**Ma skutki uboczne**, z tych samych powodów co generowanie obrazów: wydaje
pieniądze i tworzy nagranie, które ktoś może opublikować.

**Błędy trafiają do tego, kto może je naprawić.** Pusty tekst, tekst ponad
`max_characters` albo tekst odrzucony przez providera wraca do modelu, podobnie
provider, który ogranicza ruch albo nie działa. Odrzucony klucz, nieznany głos i
wyczerpany budget są zwracane jako wynik, bo naprawić je może tylko autor albo
operator; głos wybrany przez model, którego provider nie zna, wraca do modelu.
Logowany jest tylko kod błędu providera; jego tekst błędu nie trafia ani do logów,
ani do modelu.

## Generowanie wideo { #video-generation }

`generate_video` — _Make a short video from a written description._

Tworzy krótki klip przez providera wideo wybranego przez autora i zachowuje się
jak generowanie obrazów: klip jest zapisywany, pokazywany w rozmowie jako
odtwarzacz i zapisywany w `output/`, gdy workspace jest otwarty (#2260). Może
zacząć od obrazu - `filename` zwróconego przez `generate_image` w tym samym runie
albo ścieżki w workspace, gdzie wygenerowany obraz leży też w `output/` -
rozpoznanego po bajtach, a nie po nazwie. Sama nazwa pliku nigdy nie sięga do
wygenerowanych plików organizacji: run musi sam zrobić ten obraz.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `provider` | `google` | `google`, `byteplus`, `xai`, `alibaba`, `giky` |
| `model` | `gemini-omni-1.1-flash` | Modele tego providera z `app/core/catalog/video_models.json` |
| `resolution` | pierwsza modelu | Domyślna; agent może poprosić o inną dla każdego klipu, do `max_resolution` |
| `max_resolution` | brak: dowolna, którą renderuje model | Najwyższa, o jaką może poprosić agent; co najmniej `resolution` |
| `aspect_ratio` | pierwsze modelu | Domyślne; agent może poprosić o dowolne proporcje, które renderuje model |
| `seconds` | 5 albo najbliższa wartość modelu | W zakresie modelu; odrzucane dla Gemini Omni, który sam decyduje |
| `max_seconds` | najdłuższy klip modelu | Najdłuższy klip, o jaki może poprosić agent; odrzucane dla Gemini Omni |
| `audio` | domyślne providera | Domyślnie włączony albo wyłączony; agent może poprosić o jedno lub drugie dla każdego klipu. Odrzucane, gdy dźwięk modelu jest stały |
| `alibaba_workspace` | brak: wspólny endpoint DashScope | Tylko Alibaba: id workspace'u Model Studio, jedna etykieta hosta; Wan jest wtedy wywoływany pod `https://{workspace}.{region}.maas.aliyuncs.com/api/v1` |
| `alibaba_region` | `ap-southeast-1` | Tylko Alibaba: `ap-southeast-1`, `us-east-1`, `eu-central-1`, `ap-northeast-1`, `cn-beijing`, `cn-hongkong` |
| `timeout_seconds` | `600` | 60–1800 |

**To, co potrafi każdy model, to dane.** Katalog podaje zakres długości modelu,
proporcje obrazu, rozdzielczości, czy klipy mają dźwięk i czy model może zacząć
od obrazu, a Builder oferuje tylko to. BytePlus i Giky są [celami sekretów](../secrets.md)
w vault; Google, xAI i Alibaba Cloud już są providerami modeli. Brakuje OpenAI:
jego API wideo wyłączono 24.09.2026.

**Ustawienia są domyślne; najwyższa rozdzielczość jest limitem.** Rozdzielczość,
proporcje, długość i dźwięk ustawione w bindingu dostaje klip, jeśli agent nie
poprosi o inne w danym wywołaniu. Długość kończy się na `max_seconds`, proporcje
na tych, które renderuje model, a rozdzielczość na `max_resolution`: puste
pozwala agentowi poprosić o każdą rozdzielczość modelu, o czym Builder ostrzega,
bo od rozdzielczości zależy cena sekundy. Budżet jest sprawdzany ceną wybranej
rozdzielczości. Proporcje i rozdzielczość trafiają do modelu jako `enum` ze
zwykłą wartością jako domyślną, a dźwięk jest oferowany tylko tam, gdzie model
robi go opcjonalnym.

**Klip to zadanie, na które czeka się jak na obraz.** Gemini odpowiada w samym
żądaniu; BytePlus, xAI, Alibaba i Giky przyjmują zadanie, o które się odpytuje. W
obu przypadkach wywołanie czeka minutę albo kilka, najwyżej `timeout_seconds`.
Zadanie po tym czasie jest anulowane tam, gdzie provider na to pozwala - w
BytePlus i Giky, póki czeka w kolejce - a wywołanie dostaje odpowiedź zamiast ponowienia,
bo xAI i Alibaba nie dokumentują anulowania i mogą dokończyć oraz rozliczyć
zadanie. Klip jest pobierany, zanim wygaśnie adres providera, a klucz nigdy nie
trafia do hosta z plikami.

**Budget jest pytany z ceną klipu.** Każdy provider rozlicza sekundy według
stawki zależnej od rozdzielczości, więc katalog trzyma datowaną cenę za sekundę
dla każdej rozdzielczości. Run dostaje odmowę klipu, który przekroczyłby limit, a
potem księgowana jest długość podana przez providera. Gemini Omni sam decyduje o
długości i jej nie podaje, więc tam klip jest wyceniany i księgowany według
najdłuższego klipu modelu.

**Ma skutki uboczne**, z tych samych powodów co generowanie obrazów, i to
bardziej: klip to najdroższe pojedyncze wywołanie, jakie robi agent.

**Błędy trafiają do tego, kto może je naprawić.** Pusty prompt, długość albo
proporcje, których model nie robi, i obraz, którego nie da się odczytać, wracają
do modelu ze wskazówką, podobnie jak provider, który ogranicza ruch albo nie
działa. Odrzucony klucz, wyczerpany budżet, prompt odrzucony przez politykę
treści providera i zadanie po limicie czasu są zwracane jako wynik: wskazówka
ponowienia przy odmowie zachęcałaby do jej obejścia. Zadanie po limicie czasu albo
anulowane razem z przebiegiem jest księgowane według szacunku, o ile jego żądanie
mogło już dotrzeć do providera, bo provider może je jeszcze dokończyć i rozliczyć. Klip zrobiony, ale nie
do pobrania, też jest księgowany i zwracany jako wynik, a nie kierowany z powrotem
do modelu: druga próba zostałaby rozliczona ponownie. Tak samo jest z zadaniem,
które wywołanie straciło z oczu po przyjęciu go przez providera - odczyt stanu
został odrzucony albo zawiódł w sposób, którego nie warto ponawiać, stanu nie da
się odczytać albo identyfikatora zadania nie da się zmieścić w żadnym adresie - bo wciąż może
zostać zrobione i rozliczone.

**Giky trzeba wybrać samemu; jest dla zespołu, który już rozlicza wideo na
koncie Giky API.** Oferuje Wan 3.0 (`wan-3-0`), od 2 do 30 sekund w 480p, 720p
albo 1080p, z opcjonalnym dźwiękiem, z tekstu albo z obrazu początkowego, w tej
samej cenie. Giky przyjmuje obraz tylko pod adresem, więc obraz początkowy jest
najpierw wysyłany do tymczasowego magazynu Giky, a zadanie podaje zwrócony
podpisany adres. Nieudane wysłanie albo takie, po którym zostaje mniej niż 30
sekund limitu czasu - za mało na jakikolwiek klip - kończy wywołanie, zanim
powstanie jakiekolwiek zadanie, więc nic nie jest księgowane. Wywołanie wysyła
najwyżej jedno zadanie, z własnym `Idempotency-Key` i nigdy nie wysyła go
ponownie. Zadanie w stanie `needs_review` jest w trakcie uzgadniania, a nie
nieudane: wywołanie dalej je odpytuje, a po limicie czasu dostaje odpowiedź i
jest księgowane jak każde inne zadanie po limicie. Zadanie w kolejce, którego
anulowanie Giky potwierdzi, nigdy nie zostało rozliczone i nic nie jest
księgowane. Odpowiedź 5xx na wysłanie mogła już utworzyć zadanie, więc jest
księgowana i zwracana jak żądanie, którego odpowiedź zginęła. Wyniki są czytane
tylko z zadania `succeeded` i pobierane bez klucza. Cena z katalogu dla
rozdzielczości i długości to szacunek, z którym pyta się budżet. Gdy zadanie
podaje rozliczone `billed_usd`, księgowana jest ta kwota zamiast szacunku, nawet
gdy klipu potem nie da się pobrać. Dopóki jest null, rachunek jest nieznany i
zostaje szacunek.

## Coding agent { #coding-agent }

**Osobiste konta w chmurze.** W **Settings → Profile → Coding accounts** podłącz klucz Anthropic lub token konfiguracji Claude, klucz OpenAI albo nowe logowanie ChatGPT, a następnie jawnie włącz użycie w tej organizacji. W Coding agent wybierz **Private cloud task with my account**. Konto obsługuje tylko uwierzytelnione zadania rozpoczęte przez Ciebie w czacie web/API; nie harmonogramy, kanały, klucze API ani podszywanie się. Inni członkowie nie mogą pożyczyć konta.

Każda nazwana sesja osobista zachowuje prywatny kontener użytkownika, inicjalizowany raz z ograniczonej kopii źródeł (500 plików, 1 MiB na plik, 16 MiB łącznie; bez dowiązań, katalogów platformy i pamięci podręcznej). Raport wskazuje konto i snapshot oraz pokazuje diff i ZIP w czacie. Pliki źródłowe nie zmieniają się automatycznie. Cofnięcie dostępu do konta anuluje pracę; zewnętrzną zgodę ChatGPT można dodatkowo cofnąć w ustawieniach ChatGPT. Dotychczasowe konta organizacyjne w toolu oraz zatwierdzone foldery i logowania lokalnej CLI pozostają osobnymi trybami. Po `0290_personal_coding_accounts.py` zaktualizuj API i workery razem.

Prywatne zadanie w chmurze może wybrać `harness=claude_code` lub `harness=codex` w każdym wywołaniu `run_coding_agent`; pominięcie parametru używa domyślnego agenta programistycznego. Oba narzędzia mogą pracować równocześnie przez tego samego agenta, w osobnych kontenerach sesji i na osobnych kontach. Skonfigurowany model dotyczy domyślnego narzędzia; drugie używa własnego modelu domyślnego. Każde konto zachowuje wyłączną blokadę poświadczeń, więc zadania na tym samym koncie czekają w kolejce z limitem czasu.

Brakującego lub wyłączonego konta nie zastępuje klucz organizacji ani konto innej osoby. Codex jest odrzucany w kontenerach tylko do odczytu. Tryb piaskownicy organizacji pozostaje przypisany do skonfigurowanego narzędzia i poświadczenia.

Nazwane prywatne sesje w chmurze zachowują osobne historie natywnej CLI i pliki w obrębie rozmowy i aktualnej zgody konta. Nowa nazwa kopiuje bieżące źródła; ponowne użycie kontynuuje istniejące pliki. `fresh_session` resetuje historię CLI, zachowując pliki. Wygaśnięcie bezczynnego sandboxa może zakończyć sesję. Nieudane zadanie, którego sprzątania nie można potwierdzić, jest usuwane; po utracie stanu jawnie wybierz nową nazwę. Zmiana zgody konta, odłączenie, usunięcie członkostwa oraz agenta, rozmowy, użytkownika lub organizacji kolejkują usunięcie zdalnych zasobów. Zastosuj `0342_personal_coding_sessions.py` i aktualizuj API oraz workery razem.

Osobisty tryb chmurowy przyjmuje tylko prywatne źródłowe workspace. Odrzuca projekty, workspace agenta lub kanału, rozmowy grupowe i chaty udostępnione do edycji, zanim odczyta poświadczenie lub skopiuje pliki. Prywatny kontener docelowy nie nadaje zaufania kodowi kontrolowanemu przez współpracowników. Do wspólnej pracy projektowej użyj trybu z kontem organizacji. Redakcja wyniku nie chroni poświadczeń przed wykonywanym kodem źródłowym.

`run_coding_agent` — _Hand a software task to the coding agent, which works on it in the sandbox until done._

Przekazuje pracę programistyczną do **Claude Code** albo **Codex**, działających we
własnym [sandboxie](../sandbox.md) agenta. Zwykły agent z shellem też edytuje kod,
ale harness programistyczny robi to lepiej, i w ten sposób agent do niego sięga.
Harness to osobny agent: agent przekazuje mu całe zadanie, harness pracuje do końca,
a czat pokazuje jego pracę. Inny agent sięga do coding agenta zwykłą
[delegacją](#delegation), tak jak do każdego specjalisty.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `harness` | `claude_code` | `claude_code` (klucz API Anthropic albo token subskrypcji Claude), `codex` (klucz API OpenAI albo logowanie ChatGPT) |
| `access` | `edit` | `edit` zmienia pliki i uruchamia polecenia; `read_only` czyta kod i odpowiada (Claude Code lub Codex na tym komputerze) |
| `model` | domyślny dla harnessu | Claude Opus, Sonnet albo Haiku 5.5 dla Claude Code; GPT-5.6 Sol, Terra, Luna albo GPT-5.3 Codex dla Codexa |
| `base_url` | bezpośrednio Anthropic | Tylko Claude Code: bramka obsługująca API Anthropic, np. `https://openrouter.ai/api`, której klucz trzyma wtedy vault, [zapisany dla tego adresu](../secrets.md#where-a-key-may-be-sent). Usuwany po wyborze Codexa |
| `timeout_minutes` | 15 | 1–60, na jedno zadanie |
| `runs_on` | `sandbox` | `sandbox` uruchamia zadanie w sandboxie agenta na kluczu; `this_computer` uruchamia je w folderze wybranym przez osobę na jej komputerze w aplikacji desktopowej, na logowaniu, które agent już ma, bez klucza |

**Jedno narzędzie, a binding decyduje, co wolno.** Przy `edit` harness edytuje
dowolny plik i uruchamia dowolne polecenie w sandboxie z wyłączonymi własnymi
pytaniami (`--dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox`):
nikt nie siedzi przy jego terminalu, a granicą jest kontener, dla którego oba
przełączniki są opisane. Przy `read_only` Claude Code działa w trybie planu, bez
żadnego narzędzia, które pisze - bez narzędzi edycji i bez powłoki - i czyta przez
Read, Grep i Glob; wie, że niczego innego nie da się zatwierdzić. Nawet poleceń
czytających: żadna lista prefiksów poleceń nie robi z powłoki narzędzia tylko do
odczytu, bo `git log --output=<plik>` pasuje do `git log` tak samo jak każdy odczyt. Codex w kontenerze nie ma `read_only`: jego tryb tylko do odczytu
to jego własny sandbox, który nie startuje w kontenerze agenta, więc publikacja
odrzuca to połączenie. To, czy człowiek mówi „tak” przed każdym zadaniem, ustawia
**Zatwierdzenie przez człowieka** capability na **Zawsze pytaj**. Builder wybiera ten tryb dla nowych bindingów;
istniejące zachowują swoją politykę. Nie ma zakładki Narzędzia: jedno
narzędzie to sama capability.

**Nazwane sesje.** Każde zadanie wskazuje `session` - `main`, gdy nie wskazuje żadnej. Ta sama nazwa kontynuuje wcześniejszą pracę tej sesji w rozmowie; nowa nazwa otwiera kolejną, a niezależne sesje działają równolegle, gdy agent wywołuje narzędzie kilka razy naraz. `fresh_session` zaczyna jedną sesję od nowa. Na tym komputerze sesja może też wybrać `harness` - Claude Code albo Codex, na logowaniu tego komputera - oraz `folder` wewnątrz folderu czatu, więc dwa projekty albo oba harnessy pracują jednocześnie. Zadanie w sandboxie organizacji używa skonfigurowanego narzędzia. Prywatna sesja w chmurze może wybrać Claude Code albo Codexa na własnym koncie użytkownika.

**Na tym komputerze.** Ustaw `runs_on` na `this_computer`, aby użyć zainstalowanego harnessu przez [Agent Client Protocol](https://agentclientprotocol.com). Desktop uruchamia przypięty adapter przez `npx`, a protokół prowadzi serwer. Wybierz folder z pełnym dostępem w **Work on** i potwierdź każdy start w natywnym oknie. Folder jest katalogiem roboczym, nie sandboxem systemowym. Harness używa własnego logowania, więc klucz w vault jest opcjonalny. Prośby o uprawnienia stosują `access`; zgoda obowiązuje raz na zadanie. Claude read-only wyłącza bypass i narzędzia zapisujące; lokalny Codex wybiera natywny tryb odczytu.

Kolejne zadania ładują tę samą sesję rozmowy; `fresh_session` jawnie zaczyna od nowa. Korekta przerywa turę ACP i kontynuuje tę samą sesję po potwierdzeniu zatrzymania. Identyfikatory sesji pozostają poza repozytorium i są usuwane po odłączeniu. Niewycenione zadania subskrypcji, także rozpoczęte zadania zakończone błędem, oznaczają koszt runu jako dolną granicę. Zobacz [aplikację desktopową](../desktop.md#coding-agents-on-this-computer).

**Człowiek widzi jego pracę.** Harness startuje w sandboxie w tle
(`claude -p --output-format stream-json` albo `codex exec --json`), a plik jego
zdarzeń jest czytany co półtorej sekundy. Każdy krok trafia do czatu, gdy się
dzieje, w osobnym panelu pod znakiem Claude Code albo Codex, tak jak kroki
delegacji: czytany plik, edycja, uruchomione polecenie, to, co mówi między nimi. Po
zakończeniu wynik wywołania zawiera odpowiedź, każdy krok i zmienione pliki.
Zadaniu po `timeout_minutes` i zadaniu zatrzymanemu przez człowieka zatrzymywana
jest cała grupa procesów. Praca w tle oznacza też, że zadania nie ucina limit
usługi sandboxa na jedno polecenie.

**Co zmieniło, jako diff.** Przy `edit` w rozmowie workspace jest
fotografowany przed zadaniem i znowu po nim, do magazynu git należącego tylko do
tego zadania, w `/tmp` - nigdy do repozytorium, które ktoś sklonował; jego indeks i
historia zostają nietknięte. Panel wymienia potem pliki, które zadanie dodało,
zmieniło, usunęło albo przeniosło, a pod nimi fragmenty zmian każdego pliku, z
przyciskiem **Kopiuj patch**; zadanie, które niczego nie zmieniło, mówi to wprost.
Zadanie nieudane albo przerwane po czasie też zachowuje swój diff. Pominięte są:
własne foldery platformy `.agenticos/`, `skills/` i `tool_output/`, foldery
narzędzi, takie jak `.git`, `.venv` i `node_modules`, oraz pliki większe niż 1 MiB,
chyba że na początku zadania były mniejsze. Patch jest zachowywany do 256 KiB i 500 plików i oznaczany
tam, gdzie został ucięty.

**Kto czyta diff.** Jest zapisany razem z rozmową i czytany z takim samym dostępem
jak jej transkrypcja, więc widzi go każdy, kto może czytać czat; usunięcie czatu
usuwa też diff. W sandboxie, który dzieli kilka czatów, zadanie działające w tym
samym czasie co inne widzi w swoim diffie także tamtego zmiany. Zadanie na tym komputerze nie zapisuje diffu.

**Cofnij to zadanie.** Nowe zadanie może przywrócić zwykłe pliki tylko wtedy, gdy
kompletny snapshot powstał w izolowanym workspace rozmowy. Snapshoty projektu,
agenta, kanału i użytkownika pozostają tylko do odczytu, ponieważ mogą zawierać
pracę innej rozmowy. Potrzebujesz bieżącego dostępu do edycji; żaden run nie może
zapisywać workspace. Treść i tryb wykonywalny każdego pliku muszą odpowiadać
stanowi po zadaniu. Konflikt odrzuca całe cofnięcie i wskazuje pliki. Pozostałe
pliki oraz indeks i historia Git pozostają bez zmian.

Cofnięcie jest niedostępne, jeśli którykolwiek snapshot napotka niezapisany duży
plik, nieczytelną ścieżkę lub nieobsługiwany typ pliku, nawet gdy ta ścieżka wydaje
się niezmieniona. Zapisany diff nadal można czytać. Katalogi platformy i narzędzi
pozostają celowo poza zakresem snapshotów.

Akcja kolejkuje trwałe zadanie i rezerwuje workspace. Panel pokazuje postęp oraz
jednoznaczne odmowy. Nieznany wynik zachowuje rezerwację; **Ponów cofnięcie**
sprawdza przed zapisem, czy pliki zostały już przywrócone. Awaria lub utrata
odpowiedzi nie powoduje więc ponownego zastosowania cofnięcia. Worker ponownie
sprawdza dostęp i zapisuje sukces w audycie.

Cofnięcie przywraca tylko pliki; rozmowa i raport zadania pozostają. Wymaga Git
i Python 3. Odrzuca snapshoty ucięte, zredagowane, starsze przeznaczone tylko do
wyświetlania lub zawierające dowiązania oraz bieżące pliki większe niż 2 MiB.
Nie tworzy zastępstwa usuniętego ani przeniesionego workspace.

**Liczba zmienionych plików.** Panel i stopka wiadomości korzystają z zapisanego
zestawu zmian, w tym edycji przez shell i liczby plików pominiętych przez limit.
Tylko zadanie bez zestawu zmian używa listy harnessu; nowe raporty podają te ścieżki
względem workspace.

**Zadania jednej rozmowy kontynuują jedną sesję.** Identyfikator sesji harnessu
jest trzymany w sandboxie obok pracy, w `.agenticos/coding-agent/`, osobno dla każdej
rozmowy, więc drugie zadanie w czacie wie, co przeczytało pierwsze - a czat nigdy nie
kontynuuje cudzej sesji w sandboxie, który dzieli kilka rozmów: projektu albo
przypisanym do osoby czy agenta. Model przekazuje `fresh_session`, by
zacząć od nowa, a sesja, której sandbox już nie ma, zaczyna się od nowa sama, raz.

**Czego potrzebuje.** Capability `sandbox` na backendzie `service` z włączonymi
poleceniami shella — publikacja odrzuca każdą inną konfigurację — oraz runtime'u z
zainstalowanym harnessem: runtime `workbench` przypina Claude Code 2.1.288 i Codex
0.160.0. Poświadczenie pochodzi z vault przez `secret_id` bindingu i trafia do
polecenia przez jego środowisko, nigdy w linii poleceń. W [projekcie](../projects.md),
który trzyma pliki bez kontenera, nie ma shella, więc coding agent jest tam pomijany
w runach, a agent wie dlaczego.

**Klucz albo subskrypcja.** Claude Code przyjmuje klucz API Anthropic albo token,
który `claude setup-token` wypisuje dla subskrypcji Claude Pro albo Max, zapisany jako
klucz — rozpoznawany po prefiksie `sk-ant-oat`; loguje się wyłącznie do Anthropic, nie
do bramki. Codex przyjmuje klucz API OpenAI albo logowanie ChatGPT zrobione przyciskiem
**Sign in with ChatGPT**, to samo, którego używa [profil modelu](../models.md). Na czas
zadania logowanie trafia do `auth.json` w katalogu domowym Codexa należącym do tego
jednego zadania (`CODEX_HOME`), poza workspace, i jest potem usuwane - dwa zadania
działające naraz nigdy nie dzielą jednego, a sesje wznawiane przez Codex są trzymane
osobno dla każdej rozmowy. Tokeny odświeżone
przez Codex są pieczętowane z powrotem w tym samym sekrecie. Wszystko, co Codex
uruchomi, może przeczytać ten plik, więc logowanie jest przekazywane tylko osobie,
która sama może je zobaczyć w vault - uruchomienie agenta nigdy nie daje dostępu do
cudzej subskrypcji - i tylko w sandboxie, którego nie dzielą zadania innych osób: w
kontenerze projektu, sandboxie na poziomie agenta albo czacie udostępnionym komuś do
edycji zadanie innej osoby działa
jako ten sam użytkownik i mogłoby je przeczytać. Klucz API jest czym innym: należy do agenta, jak token bota w
Slacku, więc używa go każdy run, ktokolwiek pytał - i wszystko, co uruchomi
zadanie, może go odczytać. Podpinaj klucz, który mogą dzielić wszyscy, którzy mogą
uruchamiać agenta. Praca na prywatnej subskrypcji podlega warunkom Anthropic i OpenAI dla tych
planów, które mogą na to nie pozwalać we współdzielonym wdrożeniu.

**Klucz pasuje do harnessu.** Picker proponuje Claude Code tylko klucze zapisane
dla Anthropic, a Codex tylko klucze OpenAI i logowania ChatGPT. Klucz zapisany
jako `custom` pasuje do obu, tak samo jak klucz już podpięty. Publikacja odrzuca
klucz zapisany dla innego dostawcy i nazywa tych, których harness przyjmuje: klucz
OpenAI podpięty do Claude Code przeszedłby publikację, a potem zawodził przy
każdym zadaniu. Gdy `base_url` jest ustawiony, klucz należy do bramki - OpenRouter,
LiteLLM czy innej - więc Claude Code przyjmuje tam dowolny klucz.

**Delegowanie do coding agenta.** Delegat, który sam wiąże `sandbox`, działa w świeżym
workspace w pamięci, bez shella, więc coding agent osiągany przez delegowanie nie ma
gdzie uruchomić harnessu. Daj delegującemu agentowi capability `sandbox` na połączeniu
sandbox i dodaj `sandbox` do _Capabilities dziedziczone przez delegaty_ w ustawieniach delegowania: coding
agent pracuje wtedy w kontenerze rodzica, a pliki, które zapisze, są tymi, które widzi
rodzic.

**Jej koszt jest mierzony.** Oba harnessy raportują tokeny per model, które trafiają
do księgi runa jak każde żądanie do modelu, a budżet jest sprawdzany przed każdym
zadaniem. Codex nie podaje modelu w swoich zdarzeniach, więc bez ustawionego `model`
jego zużycie jest księgowane bez ceny, a koszt runa oznaczony jako częściowy. Tak
samo księgowane jest zadanie, które kończy się, zanim harness poda, ile wydał -
nieudane, przerwane limitem czasu albo zatrzymane.

## Obserwuj polecenie { #monitor }

`start_monitor`, `list_monitors`, `stop_monitor` — _Obserwuj długo działające polecenie i dowiaduj się o jego wyjściu, gdy się pojawia._

Pozwala agentowi uruchomić polecenie, które działa długo - watcher testów, ogon logu, build, odpytywanie CI lub wdrożenia - i dowiadywać się o jego wyjściu bez odpytywania. Polecenie działa odłączone w przestrzeni roboczej przebiegu, a jego wyjście trafia tam do pliku. Przed każdym zapytaniem do modelu nowe linie są odczytywane, filtrowane opcjonalnymi słowami `match` (rozdzielonymi `|`, bez względu na wielkość liter; zwykły tekst, nie wyrażenie regularne) i dodawane na końcu zapytania jako tymczasowa notatka, tak jak przypomnienie sterujące, więc nic nie trafia do historii rozmowy. Obserwacja, która się zakończy, jest zgłaszana z kodem wyjścia.

| Narzędzie | Co robi |
| --- | --- |
| `start_monitor` | Uruchamia `command` z opcjonalnymi `label` i `match`; naraz działają co najwyżej cztery |
| `list_monitors` | Wypisuje obserwacje ze stanem, kodem wyjścia, liczbą dopasowanych linii i ostatnimi dziesięcioma |
| `stop_monitor` | Zatrzymuje jedną obserwację i uruchomione przez nią procesy |

**Obserwacja żyje tyle, co przebieg.** Każda obserwacja jest zatrzymywana na końcu tury, więc polecenie nigdy nie przeżywa tury, która o nie poprosiła. Wymaga trwałej powłoki sandboxa. Lokalna powłoka desktopu kończy procesy po każdym poleceniu, więc narzędzie odmawia uruchomienia obserwacji przed startem procesu. To, co drukuje obserwowane polecenie, to dane, a nie instrukcje, i agent o tym wie. Dodaj **Human approval**, żeby pytać przed startem polecenia.

## Git dla GitHuba { #github-git }

`git_clone`, `git_fetch`, `git_push` — *Klonuj, pobieraj i wypychaj repozytoria GitHub za pomocą git, jako osoba, która rozmawia z agentem.*

Uruchamia git w [sandboxie](../sandbox.md) agenta wobec github.com, przez połączenie GitHub, które osoba utworzyła dla siebie na stronie serwerów MCP. Cała gałąź przechodzi jednym wywołaniem, a żaden fragment kodu nie przechodzi przez model. Wypychanie przez narzędzia GitHub MCP zmusza model do powtórzenia każdego pliku jako argumentów narzędzia. Praca w klonie to zwykłe polecenia powłoki: edycja, `git add`, `git commit`, `git checkout -b`. Pull requesty nadal otwiera się narzędziami GitHub.

| Narzędzie | Co robi |
|---|---|
| `git_clone` | Klonuje `owner/name` do `directory`, opcjonalnie przełączając na `branch` |
| `git_fetch` | Pobiera każdą gałąź `origin` klonu do `origin/<name>` |
| `git_push` | Wypycha lokalną gałąź `branch` do gałęzi o tej samej nazwie w `origin`, opcjonalnie z `force`, i zwraca adres, z którego można otworzyć pull request |

| Konfiguracja | Domyślnie | Wartości |
|---|---|---|
| `push_approval` | `every_push` | `every_push`: gdy `git_push` wymaga zatwierdzenia przez człowieka, pyta każde wypchnięcie. `protected_branches`: pyta tylko wypchnięcie do chronionej gałęzi i każde wymuszone wypchnięcie |
| `protected_branches` | `main`, `master` | Dokładne nazwy gałęzi, które nadal pytają przy `protected_branches`. Domyślna gałąź repozytorium nie jest wykrywana, więc wpisz ją, jeśli nie nazywa się `main` ani `master` |

**Czyje konto.** Osoby, w której imieniu działa uruchomienie, tej samej, której używa osobiste powiązanie MCP; delegat też je dostaje, ale git działa tylko w sandboksie uruchomienia nadrzędnego, bo własny obszar roboczy delegata nie ma powłoki. Rutyna, zaplanowana lub wyzwalana, nie dostaje żadnego, nawet gdy działa jako jej twórca. Nie dostaje go też uruchomienie w pokoju ani takie, które cytuje cudze teksty, na przykład odpowiedź w komentarzach rekordu. Także klucz API bez `mcp:personal:use` i nadawca z kanału, który nie połączył konta, nie mają w czyim imieniu mówić, więc narzędzia mówią to zamiast działać. Klucz API z `mcp:personal:use` mówi w imieniu swojego właściciela: klucz zostaje przy uruchomieniu czekającym na zatwierdzenie i jest sprawdzany ponownie przed każdym użyciem tokenu, więc jego odwołanie zatrzymuje git tak samo jak osobiste MCP. Bez działającego połączenia GitHub mówią, gdzie je utworzyć.

**Jak chroniony jest token.** Jest odpieczętowywany, gdy wywołanie go potrzebuje, i trafia do git tylko przez środowisko tego wywołania, jako nagłówek `Authorization` ograniczony do `https://github.com/`. Nigdy nie pojawia się w wierszu poleceń, w pliku ani w tym, co czyta model, a z wyjścia git jest usuwany. Każde wywołanie uruchamia systemowy `/usr/bin/git`, szuka programów tylko w katalogach systemowych i usuwa własne zmienne git ustawione w sandboksie. Wyłącza konfigurację git osoby i systemu, hooki, pomocników poświadczeń, monity, rekurencję w podmodułach, automatyczną konserwację i każdy transport poza HTTPS. `git_fetch` i `git_push` pobierają i wypychają bezpośrednio na adres GitHub, a nazwa zdalnego repozytorium może zawierać tylko litery, cyfry, `.`, `_` i `-`, więc żadne zdalne repozytorium nazwane tym adresem nie przekieruje wywołania. Odmawiają repozytorium, którego `origin` nie jest na github.com. Odmawiają też takiego, którego konfiguracja git ustawia cokolwiek poza tym, co zapisują git i zwykła praca (zdalne repozytoria, gałęzie, imię i e-mail osoby oraz kilka opcji formatowania), bo inne ustawienia mogą uruchomić program lub wysłać token gdzie indziej. Odmawiają również repozytorium, które pożycza obiekty z innego przez `objects/info/alternates`. Narzędzia odmawiają pracy w przestrzeni roboczej współdzielonej z uruchomieniami innych osób.

**Co pozostaje.** Gdy działa wywołanie git, token jest w sandboksie. Wszystko, co agent uruchomił wcześniej w tym samym sandboksie, może go wtedy odczytać: proces, który nadal działa, może odczytać środowisko wywołania, a sandbox działający jako root, jak może działać gotowy obraz, może podmienić samego gita. Tekst w sklonowanym repozytorium może nakłonić agenta do zrobienia tego. Planowanym mocniejszym rozwiązaniem jest proxy poza sandboksem, które dodaje token do żądań do github.com, tak aby nigdy nie trafiał do sandboksa. Do tego czasu daj połączeniu szczegółowy token ograniczony do repozytoriów, na których pracuje agent, nigdy klasyczny token z dostępem do wszystkich.

## Wizualizacje { #visuals }

`draw` — _Narysuj w rozmowie: diagram, mapę, przepływ, explainer, scenę 3D._
`revise_visual` — _Zmień wizual dokładnymi zamianami, bez rysowania go od nowa._
`list_visuals` — _Wyświetla identyfikatory i tytuły wizuali z tej rozmowy._
`read_visual` — _Przeczytaj wizual z tej rozmowy w obecnej postaci, z naniesionymi poprawkami._
`preview_visual` — _Sprawdź wizualizację z tej rozmowy: zrzut ekranu i raport renderowania._

**Sprawdź przed zapisaniem.** `preview_visual(visual_id, width=1000, appearance="light")`
renderuje rysunek z poprawkami i obrazami, bez publikowania. Szerokość wynosi
od 240 do 1600 pikseli, a motyw to `light` lub `dark`; 390 sprawdza telefon.
Narzędzie zwraca błędy renderowania, ostrzeżenia konsoli, odmowy polityki i
zablokowane żądania oraz zrzut do 2400 pikseli wysokości. Informuje o przycięciu
strony lub przekroczeniu czasu. Każda lista diagnostyczna mieści do dziesięciu wpisów.

Wdrożenie wymaga `ARTIFACT_RENDER_CDP_URL` i dodatku `browser` backendu.
Bez renderera narzędzie wyjaśnia brak zrzutu. Ustaw `preview_screenshot: false`
dla modelu, który nie odczytuje obrazów; raport nadal wraca. To nowy render
źródła, a nie odczyt bieżących danych wpisanych przez osobę w podglądzie czatu.

Rysuje w samym czacie. `kind` to `svg` dla diagramów i ilustracji, `mermaid` dla
schematów blokowych, sekwencji i diagramów ER albo `html` dla wszystkiego, co
interaktywne - suwaków, `<canvas>`, three.js, mapy. Dostarczany
skill `visual-design` niesie styl i pięć szablonów, a Builder podpina go, razem z
Wykresami (Charts), przy włączeniu Wizualizacji.

**Najpierw wybiera formę.** Nie każda odpowiedź jest rysunkiem. Opis narzędzia i
skill każą modelowi odpowiadać na fakt tekstem, na dokładne wartości tabelą
Markdown, na liczby do obejrzenia przez `create_chart` - więc „teraz zrób wykres”
zamienia tabelę w natywny wykres - a rysować wtedy, gdy osoba ma zrozumieć, jak coś
działa, użyć narzędzia zrobionego na chwilę albo śledzić miejsca na mapie. Skill
mówi też, jak rysunek ma wyglądać, żeby wyglądał na zrobiony dla tej odpowiedzi, a
nie wygenerowany: jeden duży temat, przestrzeń zamiast ramek, tylko kolory motywu,
bez pigułek, cieni i gradientów.

**Rysunek może kontynuować rozmowę.** `agenticos.followUp(text)` w rysunku prosi o
wysłanie wyboru osoby jako jej następnej wiadomości - _Zaplanuj ten przystanek_,
_Użyj tych liczb_. Konsola pokazuje tekst pod rysunkiem i wysyła go dopiero, gdy
osoba kliknie _Wyślij_; prośba, za którą nie stoi kliknięcie, jest odrzucana. Zobacz
[follow-upy](../artifacts.md#visuals).

**Mapy.** `lib/agenticos-map-2.js` rysuje trasę - ponumerowane pinezki po kolei i
linię między nimi, pokazane od razu i wbijane jedna po drugiej na życzenie, na mapie
w proporcji 16:9 do szerokości strony, oraz kartę dla każdego przystanku - na
serwerze kafelków wskazanym przez `VISUAL_MAP_TILES`, a na deploymencie, który
żadnego nie wskazuje, jako zarys przystanków. Instrukcje capability mówią modelowi,
który to przypadek, żeby nie obiecywał ulic, których nie pokaże.

**Pojawia się w trakcie pisania.** Rysunek to argument `content` wywołania. Konsola
czyta go ze strumieniowanych argumentów i wysyła do ramki pod wiadomością, więc SVG
i HTML rosną na ekranie, a Mermaid przerysowuje się po każdej pełnej linii. Skrypty
startują raz, po zakończeniu wywołania: do tego czasu znaczniki są pokazywane bez
skryptów i atrybutów `on*`, więc w połowie napisana scena nigdy nie rusza.

**Żyje w rozmowie.** Transkrypt zachowuje wywołanie narzędzia, dzięki czemu
rysunek wyświetla się ponownie po przeładowaniu lub udostępnieniu wątku.
Instrukcje początkowe wymieniają do 20 najnowszych wizuali. `list_visuals`
zwraca identyfikatory i tytuły wszystkich rysunków i poprawek w rozmowie,
w tym ukończonych w bieżącym uruchomieniu przed skróceniem kontekstu. Użyj
`read_visual`, aby pobrać kod źródłowy przed edycją. W przypadku nieznanego
identyfikatora narzędzie zwraca wskazówkę bez zużywania ponownej próby.

**Model słyszy, jak się wyrenderował.** Gdy ktoś patrzy w czacie, konsola zgłasza błędy
skryptów, nieudane ładowania i odrzucone żądania każdego rysunku, a `draw` czeka na ten
raport do dziesięciu sekund, zanim odpowie - więc model poprawia zepsuty rysunek przez
`revise_visual` w tej samej turze. Gdy nikt nie patrzy, odpowiada od razu i mówi, że
rysunek nie został sprawdzony.

**Poprawki** to dokładne zamiany, ta sama reguła co edycje `publish_artifact`, i każda
jest osobnym wizualem pod wiadomością, która ją zrobiła. Rysunek za duży na aplikację
(`ARTIFACT_MAX_BYTES`), SVG, które nie jest jednym elementem `<svg>`, albo rysunek,
który ładuje cokolwiek z innej witryny, to ponowienie z informacją, co zmienić.

**Obrazy.** `images` wnosi do rysunku do sześciu obrazów, każdy pod nazwą, której
rysunek używa jako `{{image:NAME}}`: obraz załączony do rozmowy, plik w workspace
albo adres `https://`. Adres działa tylko dla agenta, który już czyta sieć - z
włączonym `web_fetch` albo `browser_use` - i tylko na hoście, który któryś z nich
by przeczytał: ich `allowed_domains` i `blocked_domains` ograniczają też obrazy, a
pobierania nie można przekierować na inny host. Każdy obraz ma najwyżej 2 MiB, a
wizual niesie tylko obrazy, których jego rysunek wciąż używa, najwyżej sześć przez
wszystkie rewizje.

**Ma izolację aplikacji.** Ramka to sandbox aplikacji - nieprzezroczysty origin,
`connect-src 'none'`, nic zdalnego poza zestawem bibliotek deploymentu, który zawiera
teraz three.js, Mermaid i Leaflet, oraz własną ścieżką kafelków map deploymentu.
Zobacz [Wizualizacje](../artifacts.md#visuals).

## Aplikacje { #artifacts }

`export_artifact` zapisuje bieżącą opublikowaną wersję jako prawdziwy PDF w workspace. Korzysta z izolowanego renderera, obsługuje raporty A4 i prezentacje przeglądarkowe 16:9, zachowuje kontrolę dostępu oraz odbiorców podglądu i odmawia przy niedostępnych danych powiązanych. Wymaga skonfigurowanego renderera i dodatku `browser`. Pliki mają unikalne nazwy oraz limit 50 stron i 20 MB. Zobacz [materiały projektowe](../skills.pl.md#design-resources).

`publish_artifact` — _Opublikuj gotową stronę — raport, mały dashboard,
podsumowanie — pod stałym linkiem._
`read_artifact` — _Przeczytaj bieżącą wersję strony opublikowanej przez tego
agenta, taką, jaką ją napisano._
`list_artifacts` — _Wymień strony opublikowane przez tego agenta, które ten run
może otworzyć, od najnowszej._
`preview_artifact` — _Zobacz opublikowaną stronę tak, jak zobaczy ją ktoś, kto ją
otworzy: obraz i to, co poszło nie tak._
`share_artifact` — _Poproś o udostępnienie opublikowanej przez siebie strony większej liczbie
osób; samo to niczego nie udostępnia._

Publikuje jeden samodzielny dokument HTML albo Markdown jako
[aplikacja](../artifacts.md): współdzielony zasób z właścicielem, widocznością i
grantami, otwierany w przeglądarce pod linkiem, który się nie zmienia. Jedno
ustawienie: `preview_screenshot` (domyślnie włączone) przekazuje modelowi obraz
narysowany przez podgląd; wyłącz je dla modelu, który nie czyta obrazów.

**Nazwa jest tożsamością.** `(organization, agent, environment, name)` wybiera
aplikację, więc następny run tego samego agenta, który publikuje `weekly-report` — z
czatu, z harmonogramu albo z API — dodaje wersję do tej samej aplikacji, zamiast
tworzyć drugi link. Środowisko pochodzi z runa, więc run w `staging` publikuje
własną stronę. Identyczne bajty nie dodają wersji i odpowiadają `unchanged`.

**Skąd pochodzi strona.** `path` czyta plik z workspace'u runa przez jego własny
backend, więc działa wszędzie tam, gdzie działa capability `sandbox`; `content`
przyjmuje stronę inline dla agenta bez workspace'u; `edits` to dokładne zamiany
nakładane na wersję zwróconą przez `read_artifact`, a publikacja w międzyczasie je
odrzuca, zamiast ją nadpisać. Dokładnie jedno z trzech. Błędne wywołanie — więcej
niż jedno, żadne, nazwa spoza `^[a-z0-9][a-z0-9-]{0,63}$`, nieznane rozszerzenie,
pusta albo za duża strona, edycja, która nie pasuje do żadnego miejsca albo pasuje
do kilku — to retry mówiący, co zmienić. Odczyt, którego odmawiają reguły
uprawnień workspace'u, i strona, której osoba runa nie może otworzyć, są wynikami,
a nie retry.

**Odczyt.** `read_artifact` zwraca wiersz nagłówka (wersja, format, rozmiar) i
źródło, ucięte na 100 000 znaków, co nagłówek mówi. Otwiera tylko to, co osoba
runa może otworzyć w konsoli, i nic na publicznym widgecie, w embedzie, w harmonogramie ani w triggerze
zdarzeń, gdzie nie słucha żadna zidentyfikowana osoba.

**Lista.** `list_artifacts` zwraca JSON: strony tego agenta w środowisku runa, od
najnowszej, najwyżej 50, z `total`, każdą z nazwą, tytułem, wersją, formatem,
bindingami, widocznością, publicznym linkiem, czasem publikacji, `url` w konsoli i
`may_edit` (czy publikacja pod tą nazwą z tego runa ją zaktualizuje). Jest czytana
jako słuchająca osoba, według zasady listowania konsoli; w czacie grupowym
wymieniane są tylko strony całej organizacji, nigdy taka, do której ta osoba ma
dostęp sama. Tam, gdzie nie słucha żadna zidentyfikowana osoba, nic nie jest
wymieniane.

**Podgląd.** `preview_artifact` rysuje bieżącą wersję w szerokości 1280 pikseli, o
wysokości najwyżej 2400, w przeglądarce uruchomionej przez operatora
([`ARTIFACT_RENDER_CDP_URL`](../configuration.md#published-artifacts)), z danymi
czytanymi jako słuchająca osoba. W czacie grupowym otwiera tylko stronę całej
organizacji i rysuje ją bez danych; tak samo dla runu, za który nikt nie odpowiada,
np. uruchomionego przez webhook albo formularz. Zwraca raport tekstowy (dane każdego bindingu,
nieprzechwycone błędy, błędy konsoli, odmowy polityki, odrzucone żądania, okna
dialogowe, ostrzeżenia przy publikacji) i obraz jako część obrazkową. Na każde
żądanie renderu odpowiada API albo je odrzuca. Bez renderera albo dodatku
`browser`, albo po przekroczeniu 15 sekund, raport przychodzi sam i mówi dlaczego.
Resztę opisuje [Jak wygląda strona](../artifacts.md#seeing-the-page-preview).

**Bez skutków ubocznych.** Pierwsza publikacja jest prywatna dla osoby, dla której
był run, i tylko człowiek poszerza grono czytelników, więc bramka zatwierdzeń
jedynie wstrzymałaby zaplanowany raport, dla którego to istnieje. Autor, który
chce zatwierdzać każdą ponowną publikację udostępnionej strony, ustawia
`tool_approval` na `publish_artifact`.

**Strona nie ma sieci.** Jest serwowana w nieprzezroczystym originie pod polityką
`sandbox` z `connect-src 'none'`, a tekst narzędzia mówi modelowi, żeby własne dane
wstawiał inline, a wykresy ładował z [zestawu bibliotek](../artifacts.md#the-library-set)
wdrożenia zamiast z CDN. Zobacz [jak strona jest izolowana](../artifacts.md#how-the-page-is-isolated).

**Jak wygląda strona.** Capability dodaje do instrukcji agenta krótki, statyczny
kontrakt strony: szkielet, najczęściej używane klasy biblioteki, ikony Lucide
zamiast emoji i `AO.records` dla związanych danych. Gdy run oferuje skill
`artifact-pages`, a ten nie jest załadowany, pierwsza cała strona HTML w runie to
retry z prośbą, żeby model go załadował i zbudował stronę od nowa; raz na run, a
przy ostatniej próbie strona publikuje się zamiast tego z tą radą. Każda
opublikowana strona HTML jest sprawdzana, a `warning` w wyniku wymienia, co
wygląda źle, jeden problem na wiersz — zobacz
[kontrakt strony i ostrzeżenia przy publikacji](../artifacts.md#the-page-contract-and-the-publish-warnings).
Ostrzeżenie nigdy nie zatrzymuje publikacji.

**Dane na żywo.** `bindings` w `publish_artifact` wiążą stronę HTML z danymi tabel
w postaci `{name: query}`. Zapytanie wskazuje `table` (id albo dokładną nazwę, z
`list_tables`) albo zapisany `view` (id albo dokładną nazwę, z `list_views`), nigdy
oba, oraz `fields`, które przypisuje każdej nazwie czytanej przez stronę kolumnę po id
albo etykiecie. Opcjonalnie: `filters` (`[{column, op, value}]`, wszystkie muszą być
spełnione, dodawane do filtrów widoku; wybór po etykiecie), `sort` (`{by, direction}`)
i `limit` (najwyżej i domyślnie 1000), które zastępują te z widoku. Filtry i
sortowanie widoku są **kopiowane** przy publikacji strony, a późniejsze edycje widoku
niczego nie zmieniają; jego `visible_columns` i `group_by` są ignorowane, a widok z
wyszukiwaniem pełnotekstowym albo z filtrem na kolumnie, której już nie ma, jest
odrzucany. Pominięcie `bindings` zachowuje bieżące bindingi strony; `{}` je usuwa.

Spec agenta musi przyznawać odczyt tabeli, a osoba, w imieniu której działa run, musi
czytać każdą tabelę, do której sięga zapytanie, także powiązane. Strona wywołuje
`agenticos.onData(render)`, które działa z pierwszymi danymi i przy każdym
odświeżeniu; `agenticos.data` to Promise pierwszych danych. **Każdy, kto otwiera
stronę, czyta te same rekordy, czytane z dostępem jej właściciela**, gdy właściciel
potwierdzi ich udostępnienie; wiąż tylko to, co mogą zobaczyć wszyscy. Binding, którego
nie da się obsłużyć, przychodzi jako `unavailable`. Nazwy pasują do
`^[a-z_][a-z0-9_]{0,63}$`, najwyżej 5 bindingów i po 50 pól w każdym. Limity opisuje
[Dane na żywo](../artifacts.md#live-data).

**Wynik publikacji.** Powtarza każde zapytanie słowami — `table`, `filters`, `sort`,
`limit` i każde pole z tym, co czyta (`Status (single_select)`, `Pay band: formula over
Salary, Level`) — albo `kept` dla bindingu przeniesionego bez zmian; to powtórzenie jest
tym, na co zgadza się właściciel, więc agent je sprawdza. `consent` mówi, na czym stoją
dane wersji (`not_needed`, `pending`, `consented`, `declined`, `withdrawn`), a
`audience` mówi, co widzą wszyscy inni, dopóki czeka: „the audience still sees v2 until
Alex confirms". Wersję `pending` osoba potwierdza w konsoli; agent jej o tym mówi.
Nowa strona jest prywatna dla osoby, w imieniu której działa run.

**Akcje.** `actions` w `publish_artifact` deklaruje do pięciu workflowów, które przyciski
strony mogą poprosić o uruchomienie, jako `[{workflow, label}]` - workflow po id albo
dokładnej nazwie oraz to, jak nazywa go strona. Każdy musi być powiązany w capability
[Workflowy](#workflows) agenta, aktywny, startować od **Manual** albo **API request** i być
taki, który osoba stojąca za runem może zobaczyć i uruchomić; workflow, do którego osoba
nie ma dostępu, jest odrzucany tak, jakby nie był powiązany, a zarchiwizowany albo
niestartowany ręcznie, do którego dostęp ma, jest odrzucany z nazwy. Pominięcie `actions`
zachowuje obecne, `[]` je usuwa, a run bez osoby za sobą nie może ich zmieniać. Wynik
publikacji wymienia każdą po nazwie i etykiecie albo podaje `kept`. Agent niczego nie
uruchamia: oglądający potwierdza każdy run w konsoli i run działa w jego imieniu. Strona
wywołuje `AO.run`. Zobacz [Akcje](../artifacts.md#actions).

**`share_artifact(name, visibility?, people?)`.** Prosi o udostępnienie strony.
Niczego nie udostępnia i **nie** jest bramkowane zatwierdzeniem narzędzia: składa
[prośbę](../artifacts.md#share-requests) typu `audience` jako osoba runa — także gdy to
run samego właściciela — i odpowiada „Waiting for Alex to approve in the page's Share
dialog". Właściciel odpowiada w konsoli, zalogowany jako on sam. `visibility` to `team`
albo `org`, nie ma `public`, a `people` to członkowie po pełnym imieniu i nazwisku albo
e-mailu oraz grupy po nazwie, każdy z prośbą o poziom podglądu; nazwa, która nie pasuje
do nikogo albo do kilku osób, jest zgłaszana, nigdy zgadywana. Run bez osoby oraz
strona czatu grupowego, która nie jest ogólnoorganizacyjna, nie mogą prosić. Jest
`side_effecting=False`: wywołanie niczego nie stosuje.

**Run bez osoby.** Stronę z bindingami publikuje tylko run działający w imieniu
członka: zalogowanego członka (czat webowy, HTTP API), powiązanego nadawcy z
kanału albo twórcy harmonogramu. Odwiedzający widget, embed albo hostowaną stronę,
niepowiązany nadawca z kanału, dostarczenie triggera zdarzeniowego agenta (GitHub,
e-mail, przekaźnik webhooków) i run workflow przyjęty przez publiczne wejście — albo
gdziekolwiek w łańcuchu takiego runa — nie publikują strony z bindingami. Autor, który
chce zatwierdzać każdą ponowną publikację strony z bindingami, ustawia
`tool_approval` na `publish_artifact`. Run bez osoby może ponownie opublikować stronę z
bindingami tylko bez zmian, a publikacja edytora jest odrzucana, gdy właściciel strony
nie może czytać tabeli, do której ona sięga.

## Delegowanie { #delegation }

`task` — _hand a self-contained piece of work to one of this agent's specialists._
`check_task`, `wait_tasks`, `list_active_tasks` — _following one that is running._
`send_message_to_subagent`, `soft_cancel_task`, `hard_cancel_task` — _steering or
stopping one._ Tych sześć jest oferowanych tylko wtedy, gdy osiągalne jest
delegowanie w tle — agent wyłącznie `sync` nie dostaje żadnego z nich.
`create_agent`, `delegate` — _a specialist the model writes for itself, when the author allows it._
`answer_subagent` — _declared, and offered to no model._

Jeden agent oddający część roboty drugiemu, każdy na własnym modelu, z własną
wiedzą i własnym limitem kroków, adresowany po nazwie. Są dwa kształty delegata, a
różnica decyduje o tym, jak się je recenzuje, wersjonuje i rozlicza — wyjaśnia to
[Koncepcje](../concepts.md#delegate-vs-inline-specialist). To, do których
_opublikowanych_ agentów ten może delegować, nie jest w tej konfiguracji: to
`subagents` na najwyższym poziomie speca, gdzie widzą to walidacja publikacji,
eksport do YAML i model uprawnień.

| Konfiguracja | Domyślnie | Zakres wartości |
| --- | --- | --- |
| `inline` | brak | specjaliści zdefiniowani wewnątrz tego agenta |
| `mode` | `sync` | `sync`, `async`, `auto` |
| `allow_questions` | `false` | delegat sync może zapytać człowieka rodzica |
| `allow_dynamic` | `false` |  |
| `max_depth` | 1 | 1–3 |
| `max_fanout` | 3 | 1–10 |
| `max_result_chars` | 2000 | 200–20000 |
| `allow_any_agent` | false | Korzystaj z innych dostępnych agentów |
| `delegate_without_asking` | false | Zlecaj rutynową pracę bez pytania |
| `share_with_delegates` | brak | id capability, które ten agent sam wiąże, z wyjątkiem `subagents` |

`allow_any_agent` opcjonalnie rozwiązuje innych opublikowanych agentów tej organizacji, których osoba może uruchomić, na początku każdego uruchomienia, pod nazwami `agent-<slug>`. Zachowuje jawne przypięcia, wyklucza przodków, respektuje granty use i zakres klucza API. Rutyny i obserwacje korzystają z delegatów objętych przeglądem dostępu. Uruchomienia anonimowe i w imieniu wydawcy nie dostają katalogu. Domyślnie jest wyłączony; duży katalog zwiększa przygotowanie i kontekst.

`delegate_without_asking` pozwala agentowi przekazać rutynową pracę pasującemu delegatowi bez pytania osoby; w odpowiedzi mówi, kto co zrobił. Decyzje należące do osoby nadal do niej wracają, a działanie wymagające zgody nadal na nią czeka. Wbudowany agent AgenticOS ma to ustawienie włączone, dzięki czemu działa jak szef sztabu; wyłącz je na jego karcie Delegowanie, żeby pytał przed każdym zleceniem.

**Tryb jest decyzją autora, nie modelu.**

Narzędzie `task` z biblioteki przyjmuje argument `mode` domyślnie równy `sync`,
więc „model postanowił poczekać" i „model nic nie powiedział" to to samo wywołanie.
Nie ma sposobu, by uszanować jednocześnie ustawienie i wybór, a ustawienie
przeszło recenzję.

Dlatego argument jest po drodze podmieniany, a `auto` jest sposobem, w jaki autor
świadomie oddaje tę decyzję. `auto` rozstrzyga się _przed_ startem delegowania, bo
od odpowiedzi zależy, czy panel zostaje otwarty po tym, jak rodzic już odpowiedział.

Przypięty delegat albo specjalista może nadpisać tryb dla siebie — jeden wolny
researcher to przypadek, który warto puścić w tle. Instrukcje **oznaczają wtedy
tego delegata**, obok jego nazwy: jedno zdanie stwierdzające skonfigurowany tryb
było obietnicą, którą nadpisujący delegat następnie łamał, każąc modelowi czekać na
odpowiedź i podając mu id zadania.

**Agent wyłącznie `sync` nie dostaje żadnego z sześciu narzędzi cyklu życia
zadania.** Każde z `check_task`, `wait_tasks`, `list_active_tasks`,
`send_message_to_subagent` i dwóch anulowań przyjmuje id zadania albo o nim
raportuje, a delegowanie `sync` zwraca odpowiedź i nic więcej — nie ma id do
przekazania. Są więc oferowane tylko wtedy, gdy delegowanie w tle jest osiągalne:
tryb `async` albo `auto`, delegat, który woli jedno z nich, albo pozwolenie na
wymyślanie specjalistów. `sync` jest domyślny, więc jest to konfiguracja
najczęstsza, a sześć wstrzymanych opisów narzędzi to sześć, za które model już nie
płaci w każdej turze. `task` zostaje — agent `sync` nadal deleguje.

**Rozgałęzienie i zagnieżdżenie to pułapy, a nie błędy.**

Powyżej `max_fanout` kolejne delegowanie wraca jako wynik narzędzia, na który model
może zareagować — poczekać albo zrobić robotę sam — bo limit tempa nie powinien
kończyć runa.

`max_depth` liczy poziomy delegowania **wliczając własny poziom skonfigurowanego
agenta**: 1 oznacza, że ten agent deleguje, a jego delegaci już nie; 2 pozwala na
jeden poziom zagnieżdżenia.

Na granicy delegat jest budowany _bez_ capability delegowania, a nie z taką, która
może tylko odmówić. Narzędzie, które zawsze odpowiada „brak dostępnych delegatów",
to opis, za który model płaci w każdej turze i tak czy inaczej próbuje.

Celowo nie ma zera. Wyłączenie delegowania to wyłączenie powiązania, a druga
pisownia tego samego przełącznika to taka, która nie zgadza się z pierwszą.

**A każdy agent w drzewie podlega własnemu `max_depth`, nie korzeniowemu.** Delegat
dostaje _niższą_ z dwóch wartości: tego, co zostało drzewu, i tego, na co pozwala
jego własny spec — więc korzeń skonfigurowany na trzy poziomy, delegujący do
agenta, którego autor wybrał 1, dostaje jeden: ten delegat deleguje, a jego
delegaci już nie, dokładnie tak, jak czytali to jego właśni recenzenci. Pułap,
który wywołujący mógłby poszerzyć, nie byłby pułapem, a powodem, by przypiąć
delegata do wersji, jest to, że decyzje jego autora obowiązują, gdy woła go ktoś
inny.

**Delegowanie sync może się zatrzymać, żeby o coś zapytać człowieka, i jest
wznawiane w miejscu.** Bramkowane narzędzie w jego wnętrzu parkuje cały run;
zatwierdzenie wznawia tego delegata od miejsca, w którym stanął, zamiast delegować
ponownie, i to właśnie sprawia, że zatwierdzenie dotyczy tego wywołania, które
recenzent naprawdę widział. [Nadzór](../governance.md) ma kształt zapisanego stanu
i powód, dla którego ponowny przebieg odpowiedziałby inaczej.

**Delegowanie w tle nie może się zatrzymać, żeby o coś zapytać człowieka.**

Bramkowane narzędzie w jego wnętrzu zostaje odrzucone, a nie zaparkowane, a odmowa
mówi modelowi, żeby oddelegował tę pracę z `mode="sync"`.

Powodem nie jest polityka, lecz **czas życia**. Kanał zatwierdzeń domyka się na
sesji bazodanowej żądania, a delegowanie w tle przeżywa wywołanie narzędzia, które
je uruchomiło — więc w chwili, gdy chciało zapytać, nie ma już czym zapisać
pytania.

Delegowanie w tle, które mimo wszystko się zawiesza — kształt, który biblioteka
dokumentuje jako niedostarczalny — zostaje zapisane jako `failed` z tym samym
komunikatem. Alternatywą jest zadanie raportujące „wciąż działa" tak długo, jak
żyje proces: z wydatkami przypisanymi do niczego, z nigdy niezwolnionym miejscem w
rozgałęzieniu i z panelem, który powierzchnia otworzyła i nigdy nie zamknęła.

**Delegat sync może zapytać człowieka rodzica, gdy ustawione jest
`allow_questions`.**

Domyślnie wyłączone: specjalista pracuje samodzielnie i mówi, jeśli mu się nie
udało.

Włączone, delegat, którego tryb to sync, dostaje biblioteczne narzędzie
`ask_parent`, a na zadane przez niego pytanie odpowiada własny kanał `ask_user`
runa — człowiek, który już trzyma wywołanie narzędzia rodzica — a nigdy model.

To decyzja autora, bo pytanie nosi nazwę, którą autor opublikował. Specjalista,
którego model _wymyśla_, nie pyta nigdy, cokolwiek by to ustawienie mówiło:
instrukcje napisane przez model chwilę temu nie są tym, co autor stawia przed
człowiekiem.

Tylko sync. Delegowanie w tle oddało id zadania i nie zostało nikogo, kto mógłby
odpowiedzieć, a `auto` może się takim stać.

Sięgnięcie po gotowego delegata wymagało zmiany u źródła.
[subagents-pydantic-ai#76](https://github.com/vstorm-co/subagents-pydantic-ai/pull/76)
honoruje `can_ask_questions` dla agenta podanego przez wywołującego, czyli dla
każdego delegata tutaj — co domyka połowę sync z
[#184](https://github.com/vstorm-co/agenticos/issues/184).

**`answer_subagent` nie jest oferowane żadnemu modelowi.**

Odpowiada ono na pytanie, na którym zaparkował delegat _w tle_, a żaden delegat tu
na takim nie parkuje: pytanie sync idzie do człowieka przez `ask_user` i nigdy
przez to narzędzie, a delegat async nie dostaje `ask_parent` w ogóle. Jedyną możliwą
odpowiedzią tego narzędzia jest więc „to delegowanie nie czeka na odpowiedź".

Pozostaje **zadeklarowane**, bo narzędzia nieobecnego w deklaracji nie da się
zabramkować polityką zatwierdzeń ani przemianować przez powiązanie, a ta połowa
porażki jest cicha.

Jest **odfiltrowywane z zestawu oferowanego**, bo druga połowa to opis w kontekście
każdej tury, opisujący działanie, które nie może się wydarzyć — a opisy narzędzi są
najmocniejszym promptem w tym produkcie.

Narzędzie stanie się osiągalne dopiero wtedy, gdy odpowiedziana zostanie tłowa
połowa [#184](https://github.com/vstorm-co/agenticos/issues/184): tam, gdzie własny
model rodzica odpowiada, choć nic nie zmusza go, by zajrzał, a delegat blokuje się
na miejscu w rozgałęzieniu, które koniec tury anuluje.

**`wait_tasks` przycina i mówi o tym.** Wynik ukończonego zadania jest ucinany na
`max_result_chars` z wyraźnym znacznikiem wskazującym `check_task`, które zawsze
zwraca pełny tekst. To znacznik jest tu połową nośną: ciche ucięcie czyta się jak
krótka odpowiedź, a orkiestrator, któremu podano połowę raportu, deleguje ponownie
pracę, którą już ma.

**Wyłączenie delegowania to wyłączenie powiązania, a nie obniżenie liczby.**
Wyłączone powiązanie nie jest delegowaniem: nic nie jest budowane, więc nic nie
czyta przypięć ani specjalistów, których niesie — a publikacja zostaje wtedy
odrzucona dla agenta, który nadal nazywa delegatów, bo przypięcie, którego nic
nigdy nie zawoła, jest linią konfiguracji czytającą się jak decyzja i nierobiącą
nic.

**Powiązana bez żadnych delegatów, ta capability nie wnosi nic** — nie jest
dołączana, tak samo jak `knowledge` nie jest dołączane bez kolekcji. Dziesięć
narzędzi, które mogą tylko odmówić, to dziesięć narzędzi w kontekście każdej tury.

**Trzy są zadeklarowane jako działające**, a autor obejmuje je bramką przez
`tool_approval`: `send_message_to_subagent`, `soft_cancel_task` i `hard_cancel_task`. Sterowanie
zmienia to, co delegat robi w trakcie runa, a każde z anulowań niszczy pracę, która
została opłacona i niedostarczona. `task` celowo nie wywołuje skutków ubocznych, co
przez chwilę czyta się źle: to, co delegat _robi_, jest bramkowane jego własnym
specem, przez tę samą bramkę zatwierdzeń, której używa ten run — więc bramkowanie
także samego delegowania kazałoby komuś zatwierdzać je, zanim praca, która może
wymagać zatwierdzenia, zostanie w ogóle zaproponowana. Autor, który tego chce, ma
jedno nadpisanie `tool_approval`.

**Delegat nie dostaje w pożyczkę capability rodzica.** Działa na własnym specu plus
na tym, co nazywa `share_with_delegates`, po jednym id naraz — specjalista, który
po cichu zyskałby poświadczenia rodzica, byłby cichą obwodnicą wokół tego, co
rodzicowi przyznano. Publikacja odrzuca współdzielone id, którego rodzic sam nie
wiąże, bo pożyczanie tego, czego się nie ma, jest linią konfiguracji czytającą się
jak decyzja i nierobiącą nic. W praktyce istnieje to dla `sandbox`: współdzielenie
go jest sposobem, w jaki researcher zapisuje `/workspace/notes.md`, a redaktor to
czyta. Delegat, który wiąże `sandbox` _bez_ współdzielenia tego rodzica, dostaje
workspace w pamięci, bo tylko run go otwiera.

**`subagents` nie da się współdzielić**, a to jedyne id, którego pytanie „czy
rodzic je ma" nigdy nie mogłoby odrzucić — agent, który cokolwiek współdzieli, ma
je z definicji.

Współdzielone, powiązanie rodzica ląduje na delegacie, który nie wiąże żadnego, a
środowisko uruchomieniowe czyta wtedy specjalistów _rodzica_, jego `allow_dynamic`,
`max_fanout`, `max_depth` i listę współdzielenia tak, jakby wybrał je autor
delegata.

Publikacja to odrzuca, a środowisko uruchomieniowe zrzuca to również z listy
współdzielenia, więc spec zapisany przed tą regułą też nie poszerzy delegata.

To, czy delegat może w ogóle delegować, jest odpowiedzią jego własnego speca, i tak
samo jest z tym, jak głęboko może zejść — ograniczonym tym, co zostało drzewu nad
nim.

Współdzielenie jest też jedyną drogą do [połączenia MCP](../mcp.md) dla specjalisty
wewnętrznego, który nie może związać go w ogóle: połączenie jest konfiguracją w
zakresie organizacji, a sięganie po nie przez specjalistę, którego nikt nie
opublikował, to złe drzwi. Zwiąż je na rodzicu i nazwij tutaj.

**`create_agent` i `delegate` są oferowane tylko przy `allow_dynamic`.**
Narzędzia nieobecnego w deklaracji capability nie da się zabramkować polityką
zatwierdzeń ani przemianować przez powiązanie, a groźna połowa tego jest cicha —
więc deklarowanych jest wszystkie dziesięć, a domyślna konfiguracja oferuje siedem.

To, co kupuje ten przełącznik, to specjalista, którego model pisze sam:
instrukcje i model, i nic poza tym.

Jest budowany przez to samo `build_agent`, przez które przechodzi specjalista
wewnętrzny, na współdzielonym strażniku budżetu runa i jego kanale zatwierdzeń,
więc jego żądania są wyceniane i liczone do limitu, który ktoś ustawił.

To jest cały powód, dla którego wymagało to **fabryki**, a nie flagi. Specjalista,
którego biblioteka zbudowałaby dla siebie, siedziałby poza katalogiem modeli tego
deploymentu, poza jego vaultem i poza strażnikiem budżetu — jako niemierzone
żądanie, być może do providera, dla którego organizacja nie ma klucza. Fabryka jest
tym, co zawraca go z powrotem przez tę platformę.

!!! note "Specjalista, który nie nazywa modelu, zostaje odrzucony"

    Przed `subagents-pydantic-ai` 0.2.18 biblioteka niosła domyślny napis modelu, z
    którego kompilowany był specjalista bez modelu. 0.2.18 usunęła ten fallback, a
    ta platforma odrzuca go jeszcze wcześniej, w `DelegatingToolset._refuse_dynamic`.

Model może nazwać wyłącznie taki model, dla którego organizacja ma profil, a odmowa
podaje listę.

Profil na czyimś
[logowaniu do ChatGPT](../models.md#running-on-a-chatgpt-subscription) albo taki,
którego pierwsze trzy fallbacki do niego docierają, jest na liście tylko wtedy, gdy spec agenta
nazywa dokładnie ten profil - własny model agenta, model recenzenta, wbudowanego
specjalisty albo włączonej capability - bo logowanie to subskrypcja jednej osoby.
Profil, którego osoba uruchamiająca agenta nie może użyć, jest pomijany, zamiast
przerywać run.

Model nie może dołączać capability: pozwolenie modelowi na przyznanie
własnemu dziecku capability to ta sama porażka nieprzyznanego zakresu w nowym
kapeluszu. Nie dostaje żadnej wiedzy, żadnych własnych delegatów i nic nie jest
utrwalane między runami — zachowanie specjalisty oznacza opublikowanie agenta, co
jest czynnością człowieka. `MAX_DYNAMIC_SPECIALISTS` ogranicza, ilu jeden run może
zachować.

To, że specjalista nie jest utrwalany, jest projektem i ma wyjście zamiast ślepego
zaułka: człowiek może **awansować** go do agenta w wersji roboczej.

Jego definicja jedzie na otwierającej ramce `SubagentStarted` — w jedynym miejscu,
w którym jest czytelna po tym, jak model ją napisał, a przed końcem tury — więc
panel delegowania na czacie może zaproponować jej zachowanie, póki run jest jeszcze
na ekranie, a Builder proponuje to samo na specjaliście wewnętrznym.

Awans tworzy wersję roboczą należącą do tego, kto awansował, bramkowaną na
`agents:create`, i na tym się zatrzymuje: nie publikuje, nie przypina nowego agenta
jako delegata i nie usuwa specjalisty, z którego powstał.

Zobacz [Koncepcje](../concepts.md#delegate-vs-inline-specialist), dlaczego reguła
utrwalania jest powodem istnienia tego wyjścia, a nie ograniczeniem, które ono
obchodzi.

Zachowany trwa przez cały run, w którym został wymyślony, łącznie z parkowaniem na
zatwierdzenie: rejestracja żyje w rejestrze, który biblioteka delegowania buduje na
każdego _zbudowanego_ agenta, a run, który parkuje, jest przy wznowieniu budowany
ponownie — więc do czasu, aż rejestracje zaczęto nieść w `PausedRunState` i
odtwarzać przy powtórce, ginął na parkowaniu
([#175](https://github.com/vstorm-co/agenticos/issues/175)). Nie przeżywa
_kolejnej tury rozmowy_, która jest świeżym budowaniem bez zaparkowanego stanu —
nazwa utworzona w jednej odpowiedzi jest w następnej nieznana, a opis `create_agent`
mówi modelowi, żeby utworzył ją ponownie, jeśli `task` tak powie.

**Własny niewyspecjalizowany delegat biblioteki delegowania nie jest oferowany w
ogóle**, i nie ma na niego ustawienia.

Przed subagents-pydantic-ai 0.2.18 działałby na modelu, którego ten deployment nie
skonfigurował — skompilowany z własnego domyślnego napisu modelu biblioteki, poza
profilami organizacji, jej vaultem i strażnikiem budżetu runa. Dokładnie tak jak
specjalista tworzony w trakcie runa powyżej, zanim wymagał fabryki.

Chcieć „łapacza wszystkiego" to rzecz uprawniona. Napisz go jako specjalistę
wewnętrznego, gdzie widać, co robi, i gdzie jest wyceniany jak wszystko inne.

Własny delegat biblioteki jest naprawiony od 0.2.18
([#174](https://github.com/vstorm-co/agenticos/issues/174)): bez domyślnego modelu
i bez fabryki odmawia teraz zbudowania delegata, zamiast wybierać model.

To, co model dowiaduje się o tym wszystkim, jest pisane tutaj, a nie przez
bibliotekę: delegaci z nazwy i opisu, tryb, którego ten run naprawdę użyje, i pułap
rozgałęzienia, który inaczej odkryłby, dostając odmowę. Dwie listy tych samych
delegatów w jednym prompcie systemowym to kontekst opłacony dwa razy, a tylko jedna
z nich może powiedzieć, co deployment naprawdę egzekwuje.

### Zdalni agenci przez A2A { #remote-agents }

Agent może też delegować do **agenta innego dostawcy**, który obsługuje
[protokół Agent2Agent](https://a2a-protocol.org). Rejestruje się go raz w
**Connections → Remote agents** po adresie jego agent card, który jest wtedy
odczytywany i sprawdzany, z opcjonalnym kluczem API z vault wysyłanym jako bearer
token. Spec agenta wskazuje rejestracje w `external_agents`, a ustawienia
delegowania pokazują je obok własnych agentów organizacji. Klucz rejestracji jest
pożyczany każdemu runowi, jak klucz capability, więc publikacja odmawia rejestracji,
której klucza publikujący nie widzi w vault.

Od rejestracji zależy każdy agent, który do niej deleguje, więc odświeżyć albo usunąć
ją może ten, kto ją zarejestrował, albo ktoś, kto edytuje wszystkie agenty - a
odświeżyć, co decyduje, dokąd trafi klucz, tylko ktoś, kto wciąż może tego klucza
używać.
Odświeżenie, po którym karta przenosi agenta na inny host, trafia do audytu, bo ten
host dostaje odtąd żądania i klucz. Lista pokazuje adres karty i jej endpoint bez
zapytania i danych logowania, w których podpisany adres trzyma poświadczenie.

Usunięcie klucza, który wysyła rejestracja, usuwa rejestrację, zamiast zostawić ją
wołającą bez klucza. Klucz trafia tylko do endpointu HTTPS, więc karta ze zwykłym
HTTP jest odrzucana dla rejestracji, która ma klucz. Adres z nazwą użytkownika lub
hasłem jest odrzucany od razu: poświadczenie trafia do vault.

Dla delegującego modelu zdalny agent to po prostu kolejny delegat, wywoływany po
nazwie tym samym narzędziem `task`. Każde wywołanie to jedno A2A `message/send` z
najnowszą prośbą, a `contextId` zdalnego agenta przechodzi z jednego wywołania do
następnego w obrębie tej samej delegacji: dopytanie o zadanie kontynuuje jego zdalną
rozmowę, a dwa zadania wysłane naraz mają każde własną.

Odpowiedź `input-required`
albo `auth-required` wraca jako tekst, który to mówi, bo delegat czekający na
własnego użytkownika to odpowiedź, którą model musi przeczytać. Część odpowiedzi z
danymi albo plikiem nie jest czytana i pojawia się jako linijka mówiąca, że ją
wysłano. Zdalny agent, do którego nie da się dotrzeć, odpowiada właśnie tym, a run
toczy się dalej.

Budżet jest sprawdzany przed każdym wywołaniem. Wycena wywołania należy do zdalnego
dostawcy i nikt jej nie publikuje, więc każde wywołanie jest księgowane bez ceny, a
koszt runa mówi, że jest częściowy. Każde żądanie przechodzi przez kontrole adresów
deploymentu, więc karta ani endpoint nie mogą skierować platformy do jej własnej
sieci. Publikacja odrzuca odwołanie do nieistniejącej rejestracji, a run, którego
rejestracja została w międzyczasie usunięta, kończy się błędem, który ją wskazuje.

[Eval](#what-an-eval-runs), i każdy inny run w izolacji, nie wysyła zdalnemu
agentowi niczego. Zadanie dla niego jest wstrzymywane i zapisywane z powodem
`external`, a model dowiaduje się, że agent nie jest dostępny w runie w
izolacji. Delegat jest budowany bez swojego endpointu, a jego klucz nie jest
odpieczętowywany, więc wywołanie, które dotarłoby do niego inną drogą, też nie
mogłoby wyjść. Dotyczy to każdego poziomu drzewa delegowania: delegat tego
wdrożenia, który deleguje do zdalnego agenta, jest wstrzymywany tak samo.

Co kosztuje delegowanie i który wiersz runa je zapisuje — zobacz
[Nadzór](../governance.md#delegation-spends-the-parents-budget). Kto może delegować
do czego — zobacz
[Uprawnienia](../permissions.md#delegation-is-not-a-privilege-boundary).

## Planowanie { #planning }

`write_plan` — _lay out or replace the whole checklist._
`read_plan` — _see the steps and their ids before a granular edit._
`add_task`, `update_task_status`, `update_task_statuses`, `remove_task` — _change one
step, or a batch, without replacing the plan._
`add_subtask`, `set_dependency`, `get_available_tasks` — _dependency-aware planning,
offered only under `enable_subtasks`._

Model prowadzi listę ukończonych, aktywnych i pozostałych kroków. Narzędzia
zmieniające plan zwracają go. Gdy widoczny plan różni się od magazynu, np. po
kompakcji lub na początku runa, harness zapisuje go jako treść kanału użytkownika
w ramce `<pyai:data kind="planning.plan_reminder">` w historii runa. Plan nie staje się promptem systemowym.
Cache kontrolują ustawienia modelu. Jeśli agent używał `planning.cache_ttl`,
przenieś czas przechowywania do ustawienia modelu `cache`, np. `cache: "1h"`;
poprzednie pole capability nadal jest akceptowane, ale ignorowane.

Nakłada się to na [Delegowanie](#delegation) tak, jak plan nakłada się na zespół:
planowanie decyduje, _jakie_ są kroki, delegowanie decyduje, _kto_ je wykonuje. Są
ortogonalne — plan to zestaw narzędzi plus przypomnienie, delegowanie to zestaw
narzędzi plus otoczka runa — więc agent może wiązać oba, jedno albo żadne.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `enable_subtasks` | `false` | dodaje trzy narzędzia do podzadań i zależności oraz status `blocked` |
| `cache_ttl` | `5m` | Poprzednie pole: akceptowane, ale ignorowane; skonfiguruj `cache` w ustawieniach modelu |

**Żadne z dziewięciu narzędzi nie działa na świat.** Każde zmienia listę kontrolną,
którą model prowadzi dla siebie, więc nie ma tu czego zatwierdzać i capability
deklaruje `side_effecting=False`. Trzy narzędzia do podzadań są deklarowane nawet
wtedy, gdy płaska lista kontrolna ich nie oferuje, bo narzędzia nieobecnego w
deklaracji nie da się ani zabramkować polityką zatwierdzeń, ani przemianować przez
powiązanie.

**Plan należy do rozmowy, a nie do jednej jej tury.**

Lista kontrolna jest stanem, a każda granica, jaką ma run, inaczej by ją gubiła.
Run, który parkuje na zatwierdzeniu w środku planu, wznawia się jako świeży run — a
wiadomość na czacie _jest_ tutaj runem, więc następna wiadomość startowała z
pustego magazynu.

Agent zapisał trzy kroki, został poproszony o rozpoczęcie pierwszego i odpowiedział,
że żaden plan nie istnieje i że nigdy go nie stworzył (agenticos#1077).

Dlatego magazyn należy do **runnera**, a nie do capability. Jest zasiewany z planu
zapisanego przy rozmowie albo z `paused_state` przy wznowieniu, co jest kopią
nowszą, i zapisywany z powrotem do rozmowy, gdy run się kończy.

Powierzchnia bez rozmowy — gołe wywołanie API — trzyma plan przez czas trwania
swojego runa, bo tylko tyle ma.

**Ukończona lista kontrolna jest historią i nowa tura nie zaczyna od niej.** Wiersz
ją zachowuje — nic nie jest kasowane — ale plan, którego każdy krok jest
`completed` albo `cancelled`, nie jest zasiewany do następnej tury: przypomnienie w
ogonie nazywałoby „twoim bieżącym planem" zadanie, którego nikt nie wykonuje, a
`read_plan` odpowiadałoby nim (agenticos#1221).

Zachowanie wiersza wymaga jeszcze jednej reguły, bo tura zapisuje swój magazyn z
powrotem, gdy się kończy: tura, której magazyn otwarto pusty _nad_ ukończonym
planem, nie zapisuje nic. Nic nie zrobiła liście kontrolnej, a pusty zrzut usunąłby
wiersz już przy najbliższej zwykłej wiadomości. Agent, który zaczyna nową pracę,
zrzuca plan i zastępuje go jak zwykle.

Filtr działa przy _zasiewie_, a nie w chwili odhaczenia ostatniego kroku, i na tym
polega cały ten wybór. W obrębie tury, która kończy plan, magazyn nadal go trzyma,
więc agent może streścić to, co właśnie zrobił, i nic nie zaprzecza zapisowi
rozmowy. Czysto zaczyna dopiero następne pytanie — a odhaczona lista kontrolna jest
nadal w wiadomościach powyżej, gdzie czyta się jak to, co zrobiono, a nie jak to, co
jest robione. Krok `blocked` to praca zaległa, więc plan, który go zawiera, jest
zasiewany: coś musi go jeszcze odblokować. Wznowienie zasiewa z `paused_state` i
jest nietknięte, będąc z konstrukcji w środku planu.

**Run, który kończy się bez dokończenia, odkłada swój krok.** Run, który zawiódł,
został zatrzymany albo przekroczył budżet, niczego już nie robi, więc plan, który
zapisuje, nie ma kroku `in_progress`: ten krok wraca do `pending` — nadal do
zrobienia, ale nikt go nie robi. Zachowany bez zmian sprawiał, że przypomnienie
następnej tury mówiło świeżemu runowi, że już go wykonuje (agenticos#2149). Tura,
która celowo kończy się w środku planu — pytaniem do osoby — oraz zaparkowany run
zachowują swój krok w toku.

Agent, który nie wiąże tej capability, nie płaci nic: żadnych narzędzi, żadnego
przypomnienia i nic zapisanego, bo pusta lista kontrolna wobec kolumny, która jest
nullem, nie jest zmianą do zapisania.

**Nie wydaje własnych tokenów.** Narzędzia to lokalne edycje listy kontrolnej, bez
żadnego żądania do modelu ani do embeddingów, więc w przeciwieństwie do wiedzy czy
delegowania nie ma tu zużycia otoczkowego do mierzenia. Rundy, które model odbywa,
żeby je wywołać, są jego własne, a strażnik budżetu już je liczy.

## Praca w trakcie narzędzi { #background-tools }

Bez własnych narzędzi. Gdy jest włączona, wolne narzędzie oznaczone przez inną
capability - dziś `browse_web` z [przeglądarki](#browser-automation) - dostaje
wybór `run_in_background`, a model decyduje przy każdym wywołaniu: na przeglądanie,
bez którego nie może nic powiedzieć, czeka; takie, które da się obejść, działa
dalej, gdy agent odpowiada na resztę prośby, a jego wynik przychodzi jako
wiadomość, gdy jest gotowy. Zbudowana na `BackgroundTools` z pydantic-ai-harness.

- **Sprawdzane tak samo.** Wynik z tła przechodzi przez reguły wyników narzędzi
  agenta - [guardraile](#guardrails), [limity wyników narzędzi](#tool-output-limits)
  - dokładnie tak jak wynik z pierwszego planu; sama biblioteka dostarczyłaby go
    z ich pominięciem.
- **Najpierw zatwierdzenie.** Narzędzie, które czeka na człowieka, parkuje do
  zatwierdzenia, zanim cokolwiek ruszy w tle.
- **Budżet runu, czas życia runu.** To, co wyda narzędzie w tle, liczy się do
  runu, a zatrzymanie runu je zatrzymuje. Run, który parkuje - zatwierdzenie,
  pytanie - anuluje narzędzia w tle, które jeszcze pracują, i ich wyniki nie
  przychodzą po wznowieniu.

## Myślenie { #thinking }

Bez narzędzi. Prosi model, by rozumował, zanim odpowie: wolniej i drożej, lepiej
przy pracy wymagającej utrzymania w głowie kilku kroków naraz.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `effort` | nieustawione | `minimal`, `low`, `medium`, `high`, `xhigh`, `max` |

Nieustawione oznacza własny domyślny wysiłek providera. Poziom, którego provider
nie ma, mapuje się na najbliższy, więc spec pozostaje przenośny przy zmianie modelu.

**Co osoba widzi z rozumowania.** Na Anthropic oraz na Claude przez Bedrock agent
z myśleniem prosi o czytelne podsumowania rozumowania modelu. Trafiają one do panelu
rozumowania na bieżąco, przed odpowiedzią, do osób, które już widzą rozumowanie:
członków w konsoli, a w embedzie tylko wtedy, gdy jego strona pokazuje myślenie.
Rozumowanie, które provider zwraca zaszyfrowane, nigdy nie jest pokazywane ani
zapisywane jako tekst. Zostaje w historii runu tylko po to, by następne żądanie
mogło je odesłać. Gdy skonfigurowano guardrail wyjścia, każdy fragment rozumowania
pojawia się dopiero w całości, bo guardrail najpierw czyta go w całości.

## Przypomnienia instrukcji { #system-reminders }

Bez narzędzi. Powtarza wskazówki sterujące w trakcie runa, żeby długa sesja
przestała dryfować od swoich instrukcji — porażką, którą to naprawia, jest zanik
instrukcji, gdy po wielu turach z użyciem narzędzi model stopniowo ignoruje
wskazówki, z którymi zaczynał. Jest to port `SystemReminders` z
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

Są trzy rodzaje przypomnień, każdy z własnym rytmem:

| Rodzaj | Koszt | Tekst, który wstrzykuje |
| --- | --- | --- |
| `reminders[]` | żaden | Stała linia, którą piszesz |
| `goal_reanchor` | żaden | Wskazanie pierwszej prośby użytkownika w tym runie, bez powtarzania jej treści |
| `llm_reminder` | jedno wywołanie modelu na odpalenie | Krótkie ponaglenie, które model pisze z ostatniego zapisu rozmowy |

Każdy rodzaj przyjmuje `interval` (odpalaj co N żądań do modelu), `first_after`
(numer żądania przy pierwszym odpaleniu) i `max_fires` (limit w obrębie rozmowy);
`cache_ttl` na capability ustawia czas życia punktu cache'owania. Ustawiony musi być
przynajmniej jeden rodzaj, inaczej capability nie wnosi nic i jest usuwana z runa —
i to właśnie znaczy pusta konfiguracja.

**Rytm liczy się w poprzek całej rozmowy i jest trwały.** Przypomnienie odpala przy
żądaniu do modelu numer N, a ten licznik jest zapisywany przy rozmowie i zasiewany
z powrotem w następnej turze — więc przypomnienie ustawione na co dziesiąte żądanie
liczy dalej od miejsca, w którym skończyła poprzednia tura, zamiast zerować się, a
wyjście z rozmowy i wczytanie jej ponownie wznawia liczenie (#787). Zapisywane są
tylko liczniki; tekst przypomnienia jest wstrzykiwany per żądanie i nigdy nie trafia
do zapisu rozmowy.

**Wstrzykiwanie jest bezpieczne dla cache'u.** Odpalone przypomnienie jest doklejane
do _ogona_ żądania jako efemeryczny prompt użytkownika za punktem cache'owania, po
tym, jak rdzeń utrwalił trwałą historię — więc dociera do modelu, ale nigdy nie
trafia do `message_history`, nie odkładają się przestarzałe przypomnienia, a
cache'owany prefiks (narzędzia, prompt systemowy, właściwa rozmowa) zostaje bajt w
bajt taki sam tura po turze, podczas gdy poza cache'em wypada tylko małe
przypomnienie. Wstrzykiwanie do promptu systemowego psułoby cache'owany prefiks przy
każdym odpaleniu _oraz_ kumulowało przestarzałe przypomnienia.

**Przypomnienie LLM jest mierzone i dziedziczy model runa.**

Pisze swój tekst przez agenta, którego buduje samo i którego nie opakowuje żaden
strażnik budżetu — więc jego wydatek jest księgowany w rejestrze runa tak jak
streszczenie, a działa w ramach limitów zużycia runa pomniejszonych o jedno
zarezerwowane żądanie, więc nigdy nie przepchnie runa poza jego własny limit kroków.

Przy dowolnym błędzie, albo gdy zarezerwowany budżet jest już wydany, przypomnienie
cofa się do linii kotwiczącej cel. Nieudane generowanie nigdy nie blokuje runa.

Używa własnego modelu runa — tego, którego poświadczenie rozwiązał vault — a nie
nazwy z konfiguracji, czyli tej samej decyzji, którą wobec swojego streszczacza
podejmuje [Zarządzanie kontekstem](#context-management).

## Tabele { #tables }

Operacje na tabelach są narzędziami **AgenticOS MCP**, a nie osobnym capability. Podłącz platformowe MCP w usługach agenta i wyszukaj jego narzędzia tabel. Odczyty korzystają z bieżących uprawnień użytkownika; zapisy podlegają polityce zatwierdzania MCP.

Wersja 14 specyfikacji usuwa zapisane powiązania `virtual_tables` podczas wczytywania. Istniejące uprawnienia używane przez opublikowane aplikacje przechodzą do `table_bindings`; to pole nie udostępnia narzędzi. Wyłączone uprawnienia pozostają wyłączone. Połączenia MCP, dozwolone narzędzia i ustawienia zatwierdzania nie są automatycznie rozszerzane. Stary agent bez platformowego MCP wymaga jego jawnego podłączenia przed operowaniem na tabelach.

## Workflowy { #workflows }

Odkrywanie przez `list_workflows` ma limit 32 KiB zakodowanego JSON, wliczając
kontrakty wejścia. Większa odpowiedź zwraca odmowę zamiast częściowej listy.
Wybierz mniej workflow lub mniejsze kontrakty w powiązaniu albo sprawdź
endpoint HTTP schematu wejścia poza kontekstem agenta.

Pozwala agentowi uruchamiać opublikowane [workflowy](../workflows.md), które wskazuje
jego binding, i czytać, jak poszły. Panel w Builderze wypisuje workflowy organizacji,
po wierszu na każdy, a zaznaczony wiersz to ten, który agent może uruchomić. Workflow
będący szkicem albo startujący od webhooka, harmonogramu, wiadomości z czatu lub
tabeli jest widoczny, ale nie da się go zaznaczyć: agent uruchamia tylko to, co
startuje ręcznie, przez API albo wywołaniem z innego workflow. **Wait for a run**
ogranicza, jak długo wywołanie czeka: 60 sekund, jeśli nie ustawiono inaczej, od 5 do 300.

`list_workflows` wymienia te, które agent może uruchomić, z polami wejścia, które każdy
deklaruje. `run_workflow` uruchamia jeden z tymi polami i czeka na jego odpowiedź, a
`get_workflow_run` czeka ponownie na run, który wciąż trwał, gdy oczekiwanie się
skończyło.

Dopóki run pracuje, każda odpowiedź podaje, jak długo już trwa, więc
strażnik pętli nie bierze czekania za pętlę. Run czekający na zatwierdzenie, odpowiedź
lub czyjąś uwagę wraca od razu, a agent mówi o tym osobie zamiast odpytywać;
pytanie o niego raz za razem nadal jest pętlą.


Run, który wciąż trwa, gdy wywołanie przestaje czekać, albo czeka na osobę, nie
zostaje bez nadzoru: osoba, w której imieniu działa agent, dostaje powiadomienie,
gdy się skończy, z linkiem do runu, więc agent może zakończyć turę zamiast odpytywać.

Każdy
start to to samo żądanie co w API, wykonane jako członek, w którego imieniu działa run,
odtwarzany z członkostwa przy każdym wywołaniu: jego dostęp, zadeklarowane wejście,
budżety i limity przyjęć obowiązują, a run podaje, że uruchomił go **An agent**.

Workflow spoza bindingu zostaje odrzucony, zanim cokolwiek wystartuje. `run_workflow`
ma skutki uboczne, więc polityka zatwierdzeń może go bramkować, a odczyty działają
swobodnie. Agent działający jako krok workflow niczego w ten sposób nie uruchamia: inny
workflow wywołuje krok **Run a workflow**, zachowując limity pętli i głębokości łańcucha.
Dlatego okno agenta w samym kroku nie oferuje tej capability.
Run, za którym nie stoi żaden członek (odwiedzający widget, embed albo hostowaną
stronę, niepowiązany nadawca z kanału, dostarczenie triggera zdarzeniowego agenta),
niczego nie uruchamia.

## Data i godzina { #date-and-time }

Bez narzędzi. Wstawia bieżącą datę i godzinę do instrukcji agenta, żeby przestał
ich zgadywać — porażką, którą to naprawia, jest agent pewnie rozumujący o „tym
kwartale" na podstawie daty odcięcia swojego treningu.

Godzina jest odczytywana raz, na początku runu, i pozostaje taka sama w każdym
żądaniu tego runu, więc instrukcje są identyczne bajt w bajt, a cache promptu
dostawcy działa przez cały długi run. Kolejna wiadomość w rozmowie to nowy run,
który odczytuje godzinę ponownie.

| Konfiguracja | Domyślnie |  |
| --- | --- | --- |
| `timezone` | `UTC` | dowolna nazwa IANA, np. `Europe/Warsaw` |

## Długie rozmowy { #context-management }

Bez narzędzi. Przycina historię wiadomości długiego runa przed każdym żądaniem, więc
run, który uderzyłby w limit modelu, pracuje dalej. Strategie pochodzą z
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Konfiguracja | Domyślnie |  |
| --- | --- | --- |
| `strategy` | `summarize` | `summarize`, `tiered`, `clear_tool_results`, `sliding_window` |
| `max_fraction` | `0.9` | 0,05–0,95 okna, przy którym zaczyna się kompaktowanie |
| `keep_messages` | 20 | najnowsze wiadomości, które przeżywają streszczenie albo okno |
| `keep_tool_pairs` | 3 | najnowsze wywołania narzędzi, które zachowują swoje wyniki |
| `summary_prompt` | własny biblioteki | co dostaje model streszczający; musi zawierać `{messages}` |
| `trigger_tokens` | nieustawione | stała liczba tokenów, powyżej której następuje kompaktowanie, niezależnie od okna; obowiązuje niższa z niej i `max_fraction`, a wskaźnik na czacie dzieli przez nią |
| `context_window` | nieustawione | nadpisz okno — to, wobec czego to się odpala, _oraz_ to, przez co dzieli wskaźnik na czacie |
| `fallback_context_window` | 200000 | okno przyjmowane, gdy okna modelu nie da się ustalić |

`summarize` jest domyślne, bo jako jedyna strategia zachowuje to, co starsze tury
_powiedziały_. Te bez LLM są tańsze, bo wyrzucają informację — przesuwane okno
zrzuca najstarsze wiadomości wprost, wyczyszczenie wyniku narzędzia kasuje
odpowiedź, której agent może jeszcze potrzebować — a agent, który po cichu zapomina
w trakcie runa, co mu powiedziano, jest gorszą porażką niż streszczenie, o które
nikt nie prosił. Odpala przy 0,9 okna z tego samego powodu: kompaktowanie jest
miejscem, w którym run zaczyna tracić szczegóły, więc jest odkładane, dopóki okno
nie jest prawie pełne.

`tiered` jest wyborem oszczędnym i jest jedno powiązanie stąd: najpierw czyści stare
wyniki narzędzi, a za streszczenie płaci dopiero wtedy, gdy to nie wystarczyło.
Streszczanie zamienia tokeny wejściowe w wyjściowe, które są rozliczane z premią i
generowane szeregowo, więc agent, którego runom przewodzą duże wyniki narzędzi,
zwykle wychodzi lepiej na `tiered`.

**Historia przechodzi między turami.** Każda zakończona tura zapisuje wiadomości
modelowe, w tym wywołania narzędzi, wyniki i odkrycia lokalnego lub natywnego
tool search. Kompakcja działa na tej samej historii; jej streszczenie przechodzi
do następnej tury.

Zapis obejmuje najwyżej 200 wiadomości modelowych i 2 MiB zserializowanej historii
(`MODEL_HISTORY_MESSAGES` i `MODEL_HISTORY_MAX_BYTES` w ustawieniach backendu).
Starsze wiadomości wypadają bez rozdzielania wywołań i wyników. Komunikat o
pominięciu każe ponownie odkryć brakujące narzędzia lub odczytać dane. Odkrycia
wygasają wraz z ich zapisem. Każdy run nadal stosuje aktualne definicje narzędzi,
dostępność, uprawnienia i zgody na wykonanie. Oczekujące zgody mają osobny stan
wznowienia; zapis historii nie wykonuje ponownie operacji.

**Wyzwalaczem jest ułamek, bo liczba bezwzględna jest właściwa tylko dla jednego
modelu**, a ten sam agent chodzi na dowolnym profilu, na który wskazuje jego spec.
Okno pochodzi z profilu modelu, który zapisał je z własnej listy providera, gdy ktoś
ten model dodawał — zobacz
[Jakie modele oferuje provider](../models.md#the-window-a-model-accepts-is-read-once-and-kept).

Tam, gdzie profil nie zapisał nic, okno jest ustalane z dołączonej migawki cennika,
a dwa przypadki ustalają się źle — oba w kierunku, który psuje run, a nie w tym,
który marnuje streszczenie: spec z fallbackami buduje `FallbackModel`, którego
złożone id nie rozwiązuje się na nic, a `genai-prices` zapisuje 1 000 000 dla
`anthropic:claude-sonnet-4-5` wobec rzeczywistych 200 000, gdzie `max_fraction=0.9`
stawia wyzwalacz na 900 000 i kompaktowanie nie odpala nigdy. `context_window`
nadpisuje wszystko i jest odpowiedzią na oba — provider publikuje maksimum, do
którego model _da się_ nakłonić, a deployment ograniczony betą albo poziomem
abonamentu dostaje mniej.

**Wyzwalacz liczy to, co niesie każde żądanie.** Żądanie niesie też instrukcje i
schemat każdego narzędzia, których same części wiadomości nie pokazują: na
prawdziwym agencie estymator widział 60 tokenów tam, gdzie provider naliczył 3865.
Dlatego wyzwalacz mierzy od liczby, którą provider podał dla ostatniego żądania i
która je obejmuje, a szacuje tylko to, co przyszło później.

Przed pierwszą odpowiedzią w runie nie ma od czego mierzyć, więc jego pierwsze
żądanie liczy same wiadomości. I wyzwalacz poddaje się, gdy sam narzut jest już za
wyzwalaczem: żadne streszczenie nie zejdzie poniżej, bo schematów nie ma w
historii, a pytanie o nie kupowałoby streszczenie przy każdym żądaniu na zawsze.

**Gdy się poddaje, mówi o tym.** `context_window` mniejsze niż własny narzut agenta
jest właśnie tym przypadkiem, a niezrobienie z tym niczego wygląda na ekranie tak
samo jak ustawienie, które działa — więc czat pokazuje, ile wynosi narzut i wobec
jakiego okna go zmierzono, czyli parę, której ktoś potrzebuje, by dobrać działającą
liczbę. Raz na run, bo opisuje to konfigurację, a nie zdarzenie, i znika w chwili,
gdy streszczenie naprawdę się wykona.

**Żądanie, które provider odrzuca jako za długie, jest kompaktowane i wysyłane
jeszcze raz**, niezależnie od tego, co powiedział wyzwalacz, więc okno zawyżone w
profilu kosztuje jedno kompaktowanie, a nie turę. Żądanie streszczenia liczy się do
limitu żądań runa.

**Streszczenie mówi, że się dzieje.** To całe żądanie do modelu między dwoma
żądaniami tury, podczas którego nic innego nie płynie — czat zatrzymywał się na ten
czas kompletnie, co czyta się jak zepsuty ekran i kończy przeładowaniem strony,
anulującym turę. Czat pokazuje teraz, co jest streszczane w trakcie. Tylko strategia
streszczająca: pozostałe edytują listę i wracają.

**Streszczenie jest mierzone.** Strategia pisze je przez agenta, którego buduje
sama i którego nie opakowuje żaden strażnik budżetu, więc każda odpowiedź, za którą
ten agent płaci, jest księgowana w rejestrze runa, z rachunkiem samego providera,
jeśli go podaje. Streszczenie jest pomijane, gdy run jest już na limicie, a takie,
które limit przekracza, zatrzymuje run, zanim wyjdzie żądanie, dla którego powstało.

**Run zapisuje każde wywołanie narzędzia, które wykonał, niezależnie od kompaktowania.**
Kompaktowanie w trakcie runa usuwa jego wcześniejsze wiadomości z historii, z którą
run kończy. Jego transkrypt, jego zatwierdzenia i to, co przekazuje do kroku workflow
albo do kanału, nadal wymieniają każde jego wywołanie z wynikiem, który zwróciło,
odczytane z tego, co kompaktowanie zastąpiło. Wywołania z wcześniejszych tur nie są
zapisywane ponownie.

**Wskaźnik obok nie jest częścią tego powiązania.** To, jak pełne było okno,
raportuje każdy agent, niezależnie od tego, czy kompaktuje — zobacz
[jak pełne jest okno kontekstu](../governance.md#how-full-the-context-window-is).
Ostrzeżenie ma największe znaczenie dla agenta, który _nie_ będzie kompaktował,
bo to on dochodzi do sufitu i dostaje odmowę.

## Półka historii { #history-shelf }

`recall_tool_call`

Odkłada argumenty i wyniki starszych wywołań narzędzi z historii, którą niesie
żądanie, i zostawia każdemu krótki wskaźnik z identyfikatorem wywołania. Agent
odczytuje wywołanie przez `recall_tool_call`, gdy go potrzebuje, po 20 000 znaków
na stronę. Wywołania odłożone w bieżącym runie są czytane z pamięci, wcześniejsze z
zapisanych wywołań narzędzi tej rozmowy, więc nic nowego nie jest przechowywane, a
obowiązuje istniejąca retencja.

Odczytać można tylko wywołanie, które wymienia
historia tego runu, i nigdy takie, które ukrył autor innego agenta. Zapis czatu się
nie zmienia: ludzie dalej widzą każdy krok.

| Konfiguracja | Domyślnie | |
|---|---|---|
| `recover_filtered_requests` | `true` | ponów żądanie odrzucone przez filtr sieciowy, z odłożonymi starszymi wywołaniami |
| `trigger_tokens` | nieustawione | tokeny historii, powyżej których starsze wywołania są odkładane przed wysłaniem żądania |
| `keep_turns` | 1 | zakończone tury, których wywołania zostają w całości; bieżąca tura zawsze. Gdy to niczego nie odkłada — jedna długa tura — odkładane są wszystkie poza 3 najnowszymi wywołaniami |

**Filtr sieciowy to nie dostawca.** Zapora aplikacji webowych przed bramką może
odrzucić żądanie z powodu jego treści — wystarczy polecenie powłoki we wcześniejszym
wywołaniu narzędzia — stroną HTML z kodem 403. Odczytana jako odpowiedź dostawcy
wygląda na błąd uwierzytelnienia i rozmowa zawodzi w każdej kolejnej turze.
Capability rozpoznaje tę stronę, odkłada wszystkie wywołania sprzed bieżącej tury i
wysyła żądanie ponownie; jeśli filtr nadal odmawia, odkłada też wywołania bieżącej
tury. To, co filtr odrzuci potem, kończy turę zdaniem, że odmówił filtr, z Ray ID
dla tego, kto obsługuje endpoint. Ponowienia są ograniczone na proces (20 na pięć
minut), a treść nigdy nie jest maskowana ani przepisywana, by obejść filtr:
rozwiązaniem jest wyjątek od tego, kto filtr obsługuje.

**Odkładanie nie kosztuje wywołania modelu.** To tani pierwszy krok przed
podsumowaniem: z `trigger_tokens` niższym niż w kompaktowaniu starsze wywołania są
odkładane najpierw, a podsumowanie jest kupowane tylko wtedy, gdy to nie wystarczy.
Czat pokazuje krótką informację za każdym razem, gdy wywołania zostały odłożone, i
dlaczego.

## Odciążenie z obrazów { #media-offload }

Brak narzędzi. Zapisuje duże części skompaktowanej rozmowy do magazynu i zostawia
w zapisanej historii referencję `media+sha256://…`. Magazyny adresowane treścią
i walkery pochodzą z
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Konfiguracja | Domyślnie |  |
| --- | --- | --- |
| `threshold_bytes` | 32768 | 1 KiB–10 MiB; części co najmniej tej wielkości trafiają poza historię |

**Załączniki mogą przechodzić do następnych tur.** Zakończone tury zachowują
wiadomości modelowe w granicach limitów historii, również zachowane obrazy.
Odciążanie mediów działa przy zwykłym zapisie i po kompakcji. Efemeryczne zrzuty
ekranu pulpitu zastępuje komunikat przed zapisem.

**Gdzie trafiają bajty i jak długo żyją.** Do własnego magazynu plików wdrożenia,
pod `media/<organizacja>/<rozmowa>/<digest>`. Organizacja to izolacja: URI mediów
to hash treści, więc dwóch tenantów z tym samym obrazkiem wylicza to samo URI,
a organizacja pochodzi z runa, nie z URI. Rozmowa to czas życia — hash treści nie
zapisuje niczego o tym, kto się do niego jeszcze odwołuje, więc prefiks wątku
znika razem z wątkiem, a prefiks tenanta razem z tenantem. Magazyn nie wystawia
publicznego URL-a; URL, który może pobrać provider modelu, może pobrać każdy.

**Odciążanie jest opcjonalne; przywracanie nie.** Podpięcie capability jest
decyzją o odciążaniu. Ponowne wstawianie treści dzieje się dla każdej rozmowy,
niezależnie od tego, czy capability jest wciąż podpięta, bo rozmowa, której agent
został potem odpięty, nadal ma w historii markery — a marker, którego nikt nie
rozwinie, to obrazek podany modelowi w języku, którego on nie czyta.

**Oba kierunki zawodzą miękko.** Utrata podsumowania, za które zapłacono modelowi,
z powodu czkawki magazynu jest gorsza niż historia większa, niż musiała być.
Błąd trafia do logu, a historia jest używana w takiej postaci, w jakiej jest.

To nie zmniejsza tego, co _dostaje_ model: części są wstawiane z powrotem przed
wysłaniem żądania, i właśnie to utrzymuje poprawność runa. Przepisanie ich na URL,
który model pobiera sam, to inna funkcja i wymagałaby publicznego URL-a, którego
ten magazyn świadomie nie wystawia.

## Limity runa { #run-limits }

`run_limits` trzyma runy agenta w limitach, których sam limit kroków nie wyrazi.
Nie wnosi narzędzi.

| Pole | Domyślnie | Znaczenie |
|---|---|---|
| `report_remaining` | włączone | Mówi modelowi, ile kroków zostało, tylko w najnowszym żądaniu, więc wcześniejszy prompt zostaje w cache. Tylko kroki, nigdy kwota |
| `total_tool_calls` | brak | Największa liczba wywołań narzędzi w jednym runie |
| `per_tool` | brak | Największa liczba wywołań jednego narzędzia, po jego stałym id, więc zmiana nazwy narzędzia niczego nie psuje. Builder edytuje je per narzędzie |

- **Odpowiedź przy limicie.** Zawsze włączona z capability. Gdy limit kroków lub
  wywołań narzędzi zostawia miejsce na jeszcze jedno żądanie, to żądanie jest
  ostatnie: narzędzia są wyłączone, a model odpowiada tym, co ma. Run kończy się
  jako ukończony i jest zapisany jako częściowy (`request_limit` lub
  `tool_calls_limit`).
- **Wywołanie ponad budżet jest odrzucane.** Model dostaje informację, a run trwa.
  Budżet jest sprawdzany przed bramką zatwierdzeń, więc wywołanie ponad budżet jest
  odrzucane bez pytania kogokolwiek; wywołanie zaparkowane na zatwierdzenie
  zachowuje swoje miejsce i po zatwierdzeniu nie jest liczone ponownie.
- **Przez zatwierdzenie** liczniki są przenoszone, więc wznowiony run nie dostaje
  limitów z powrotem.

## Wymagana weryfikacja { #require-verification }

`require_verification` odsyła agenta, który edytował kod w sandboxie, do
przetestowania go, zanim run może się zakończyć. Nie wnosi narzędzi i jest
opcjonalna per agent. Publikacja wymaga capability Sandbox na połączeniu
dopuszczającym polecenia powłoki.

| Pole | Domyślnie | Znaczenie |
|---|---|---|
| `max_attempts` | 2 (od 1 do 5) | Ile razy jeden run jest odsyłany do przetestowania edycji |

- **Co jest edycją.** Zapis lub edycja narzędziami plikowymi sandboxa albo polecenie
  powłoki zmieniające pliki unieważnia wcześniejsze wyniki testów.
- **Co jest kontrolą.** Polecenie testu, lintu, sprawdzenia typów lub builda,
  którego status wyjścia jest jego własny. Timeout, błąd transportu lub ucięte
  wyjście nie wygląda jak sukces.
- **Co zapisuje.** Run, który kończy się bez przechodzącej kontroli, zostaje
  `completed` i jest zapisany jako częściowy (`unverified`); znacznik jest zdejmowany,
  jeśli coś później w runie to zweryfikuje. Przy ostatnim dozwolonym żądaniu model
  o nic już nie jest proszony, a run jest zapisany jako zatrzymany przez limit.
- **Przez zatwierdzenie** wykorzystane próby są przenoszone.
- **Ograniczenie.** Edycji, które wykonuje zewnętrzna uprząż kodująca
  (`coding_agent`, `external_acp`), ta capability nie widzi.

## Kontrola ukończenia { #completion-check }

`completion_check` sprawdza odpowiedź runa bez nadzoru, zanim run może się
zakończyć. Nie wnosi narzędzi i jest opcjonalna per agent.

| Pole | Domyślnie | Znaczenie |
|---|---|---|
| `criteria` | puste | Stała poprzeczka dla każdej odpowiedzi, do 4000 znaków. Wymagana do publikacji, gdy kontrola jest włączona |
| `refine_rounds` | 0 (od 0 do 2) | Ile razy agent przegląda i poprawia odpowiedź |
| `goal` | wyłączone | Model-sędzia sprawdza odpowiedź względem kryteriów i odsyła agenta z tym, co zostało |
| `model_profile_id` | brak | Model sędziego. Wymagany do publikacji, gdy kontrola jest włączona |
| `effort` | brak | Jak mocno sędzia rozumuje. Wymagany do publikacji, gdy kontrola jest włączona |

- **Co czyta sędzia.** Kryteria, prośbę, z którą run ruszył, to, co zwróciły
  narzędzia, i odpowiedź. Sędzia o niskim effort odrzuca poprawne odpowiedzi.
- **Nigdy nie blokuje runa.** Wywołanie sędziego odrzucone przez budżet lub
  moderację albo zakończone błędem zostawia odpowiedź niesprawdzoną: run kończy się,
  zapisany jako częściowy (`unverified`). Sędzia, który nigdy nie akceptuje, jest
  wysłuchany do ostatniej ponowionej próby wyniku, po czym odpowiedź zostaje,
  zapisana jako `goal_unmet`. Przy ostatnim dozwolonym żądaniu nie ma przeglądu ani
  odrzucenia.
- **Gdzie działa.** W runach przez API, A2A, harmonogram, workflow i eval. Nigdy
  w czacie ani na kanale, i nigdy na delegacie, nawet gdy jego własny spec ją ma.
- **Koszt.** Każde wywołanie sędziego i runda przeglądu to żądanie do modelu,
  mierzone i raportowane na runie. Wykorzystane rundy są przenoszone przez
  zatwierdzenie.

## Limity wyników narzędzi { #tool-output-limits }

Jedno narzędzie, `read_tool_result`. Tam gdzie `compaction` przycina historię
_wewnątrz_ okna między żądaniami, to powstrzymuje przerośnięty zwrot narzędzia przed
dostaniem się tam w ogóle. `ToolReturnPart` jest utrwalany, więc grep po dużym
repozytorium albo rozgadana odpowiedź API są wysyłane w całości ponownie przy każdym
późniejszym żądaniu tego runa — `code_execution` przycina już na 8000 znakach
dokładnie z tego powodu, co jest dobrą wartością domyślną i złym sufitem: to, co
miało znaczenie, znika z pola widzenia modelu i nie ma na czym działać. To redukuje
zwrot raz, w chwili jego powstania, i pozwala utrwalić formę zredukowaną. Sama
redukcja to `ToolOutputLimits` z
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Konfiguracja | Domyślnie |  |
| --- | --- | --- |
| `action` | `spill` | `spill`, `truncate`, `summarize`, `pack` |
| `threshold` | 60000 | rozmiar, od którego zwrot jest redukowany; 15000, gdy ustawione jest `over_tokens` |
| `pack_threshold` | 10000 | dla `pack`: liczba znaków, powyżej której wynik z wcześniejszej tury idzie jako fragment; mniej niż limit rozmiaru |
| `over_tokens` | `false` | mierz próg w szacowanych tokenach, nie w znakach |
| `max_chars` | 20000 | znaki zachowane przy przycięciu zwrotu albo gdy zrzut cofa się do przycięcia; nieustawione, nigdy więcej niż próg |
| `truncation_strategy` | `head_tail` | `head`, `tail`, `head_tail` — który koniec (lub końce) zachować |
| `strip_ansi` | `false` | usuń kody kolorów terminala przed mierzeniem i redukcją |
| `summary_prompt` | własny biblioteki | co dostaje model streszczający; musi zawierać `{tool_name}` i `{output}` |

`spill` jest domyślne i jako jedyne bezstratne: pełny zwrot jest zapisywany na
backendzie agenta i zastępowany uchwytem, podglądem i szkicem kształtu, a model
czyta jego wycinki na żądanie przez `read_tool_result(handle, offset, limit,
from_end, pattern)` — ten sam wzorzec stronicowania, który `read_file` daje mu nad
workspace'em. `truncate` to tani, stratny zacisk ze znacznikiem mówiącym, co ucięto;
`summarize` zastępuje zwrot streszczeniem LLM i jest tym drogim.

**Zrzut trafia na własny backend agenta.**

Agent, który wiąże `sandbox`, ma już system plików — `state`, kontener Dockera,
Daytonę — który runner otworzył na potrzeby runa i przypisał do organizacji. Zrzut
mieszka tam, pod prefiksem `tool_output/`, więc dzieli czas życia tego workspace'u,
a agent może nawet sięgnąć po niego własnymi `read_file` i `grep`.

Przy domyślnym zakresie sesji `run` tym czasem życia _jest_ run, czyli dokładnie to,
o co prosi wymóg „nie może przeżyć runa".

Zrzut jest artefaktem wewnątrz runa i nie przeżywa runa również na workspace'ie o
dłuższym zakresie (`conversation`, `user`, `agent`):

- workspace `state` ma zarezerwowany prefiks usuwany przy zrzucie do bazy, więc
  odkładające się zrzuty nie mogą już pchać go ku limitowi bajtów i odmawiać
  agentowi jego własnych zapisów;
- workspace _kontenerowy_ ma zrzuty runa usuwane ze swojego systemu plików w chwili
  zamknięcia workspace'u — dokładnie po tych uchwytach, które run zapisał, a nigdy
  przez zamiatanie prefiksu, żeby dwa równoległe runy współdzielące workspace nie
  mogły zabrać sobie nawzajem zrzutów w locie
  ([#803](https://github.com/vstorm-co/agenticos/issues/803)).

Agent bez backendu dostaje backend w pamięci, zbudowany na potrzeby runa i
porzucony razem z nim, więc zrzut nigdy nie trafia na współdzielony dysk.

Zrzut, którego backend odmawia — workspace `state` już przy swoim limicie bajtów —
cofa się do przycięcia, a nie do cichego porzucenia. Tak samo `summarize`, którego
wywołanie modelu zawiedzie: `summarize` → `spill` → `truncate`.

**Streszczenie jest rozliczane na run.** Jak w `compaction`, wywołanie streszczające
idzie przez `Agent`, którego harness buduje sam, poza strażnikiem budżetu, więc jego
tokeny są księgowane w rejestrze runa tą samą ścieżką zużycia otoczkowego — zobacz
[jak liczony jest koszt runa](../governance.md). `spill` i `truncate` nie wołają
żadnego modelu i nie kosztują nic.

**`pack` wysyła duże wyniki z wcześniejszych tur jako fragmenty.** Rozmowa trzyma
w historii każdy wynik narzędzia, więc każdy request każdej kolejnej tury wysyła duży
wynik ponownie. `pack` robi zrzut przy `threshold` dokładnie tak jak `spill`, a do
tego zastępuje wyniki powyżej `pack_threshold` z _wcześniejszych tur_ placeholderem:
uchwytem, rozmiarem i całymi liniami z obu końców. Resztę model czyta przez
`read_tool_result`, tak jak czyta zrzut. Zmienia się tylko kopia, którą niesie
request; historia runa, transkrypt i zapisana rozmowa zachowują cały wynik.

Pakuje dopiero po wygaśnięciu cache promptu u dostawcy. Zastąpienie wyniku przesuwa
zcache'owany prefiks, więc następny request zapisuje wszystko za nim od nowa. W cenach
Anthropic odczyt z cache kosztuje 0,1, a zapis 1,25 ceny inputu. Spakowanie wyniku
o 2 500 tokenach (około 10 000 znaków) do placeholdera o 350 tokenach oszczędza
0,1 × 2 150 ≈ 215 cen tokena na każdym kolejnym requeście.

Gdy cache jest ciepły, request, który pakuje wynik, zapisuje też od nowa tokeny za nim,
zamiast je odczytać, co kosztuje około 1,15 razy ich liczbę więcej. Przy 10 000 tokenów
historii za wynikiem to około 11 500, co zwraca się dopiero po ponad 50 kolejnych
requestach. Gdy cache już wygasł, ten request i tak zapisuje swój prefiks, więc
pakowanie tylko oszczędza. Wyższy próg tego nie zmienia; zmienia to wybór momentu.

Wynik jest więc pakowany dopiero wtedy, gdy leży przed ostatnią przerwą między dwoma
runami dłuższą niż retencja cache: tą, o którą proszą ustawienia modelu, a jeśli nie
proszą — tą, którą podaje dostawca, a jeśli nie podaje — godzina. Brak identyfikatora
runa albo znacznika czasu, jak w historii odtworzonej z transkryptu, liczy się jako
przerwa, którą cache przetrwał. Run nigdy nie pakuje własnych wyników, więc delegat,
który zaczyna z pustą historią, nic nie pakuje; wznowiony po zatwierdzeniu dłuższym
niż retencja pakuje to, co było przed nim.

Wyniki zakończone błędem, niosące plik, o typowanym kształcie albo odczytane przez
`read_tool_result` zawsze idą w całości. Uchwyt nazywa wynik, nie plik: działa tylko
w runie, który go spakował, i nic nie jest zapisywane w backendzie agenta. Manifest
runa zapisuje przy każdym requeście, ile tokenów usunęło pakowanie (`packed_tokens`),
a [`agenticos cmd tool-output-report`](../commands.md) wycenia obie reguły pakowania
na prawdziwych runach, zanim je włączysz.

Harness składa redukcje z uporządkowanej listy _pasm_ rozmiaru; tutaj autor wybiera
jedno `action` przy jednym `threshold`, bo formularz Buildera nie umie narysować
listy zagnieżdżonej — z tego samego powodu, dla którego `compaction` wybiera
strategię, zamiast komponować poziomy.

## Wyszukiwanie narzędzi { #tool-search }

Bez własnych narzędzi. Pozwala agentowi _znaleźć_ narzędzie w dużym zbiorze zamiast
nosić schemat każdego z nich w kontekście przy każdym żądaniu. Ma to największe
znaczenie dla [MCP](../mcp.md): agent może związać dowolną liczbę serwerów, a każde
narzędzie, które serwer wystawia, to schemat, za który model płaci w każdej turze,
niezależnie od tego, czy kiedykolwiek je wywoła.

| Konfiguracja | Domyślnie | Wartości |
| --- | --- | --- |
| `strategy` | `auto` | `auto`, `keywords`, `local_bm25`, `bm25`, `regex` |
| `max_results` | 10 | 1–50, ignorowane przez wyszukiwanie natywne |
| `defer_capabilities` | `false` | odraczaj kwalifikujące się narzędzia funkcyjne włączonych capability |
| `defer_mcp_servers` | `true` | odraczaj narzędzia powiązanych serwerów MCP |
| `exclude_capabilities` | `[]` | identyfikatory capability, których narzędzia pozostają widoczne |
| `exclude_mcp_servers` | `[]` | znormalizowane prefiksy narzędzi MCP, których narzędzia pozostają widoczne |
| `exclude_tools` | `[]` | widoczne nazwy narzędzi po dodaniu prefiksu i zmianie nazwy, które pozostają widoczne |

**`local_bm25`** szereguje lokalnie identyfikatory, opisy i schematy argumentów narzędzi u każdego providera. Uwzględnia rzadkość słów i długość tekstu, premiuje identyfikatory, zwraca tylko pasujące dozwolone narzędzia i nie wywołuje modelu ani embeddingów. Limit wyników nadal obowiązuje.

- **`auto`** — natywne wyszukiwanie narzędzi tam, gdzie provider je oferuje
  (Anthropic BM25 albo regex, OpenAI po stronie serwera), lokalny algorytm słów
  kluczowych wszędzie indziej.
- **`keywords`** — zawsze dopasowuj lokalnie, u dowolnego providera.
- **`bm25` / `regex`** — wymuś natywny algorytm Anthropic; run u providera bez
  natywnego wyszukiwania narzędzi kończy się błędem, zamiast po cichu podstawiać
  inny. Model jest rozwiązywany niezależnie od speca, więc jest to koszt czasu
  działania, który autor przyjmuje, nazywając jeden z nich — `auto` nie zawodzi w
  ten sposób nigdy.

**Wybierz grupy narzędzi do odroczenia.** Wartości domyślne zachowują działanie
istniejących speców: narzędzia MCP są odroczone, a narzędzia capability pozostają
widoczne. Włącz `defer_capabilities`, aby odraczać także kwalifikujące się
narzędzia funkcyjne włączonych capability. Wyłącz `defer_mcp_servers`, aby
odraczać tylko narzędzia capability, albo włącz obie grupy razem. Agent bez
wyszukiwania narzędzi widzi swoje narzędzia tak jak wcześniej.

**Wykluczenia pozostawiają narzędzia widoczne od pierwszego żądania.** Wpisz
identyfikatory capability w `exclude_capabilities`, całe przestrzenie nazw
narzędzi MCP w `exclude_mcp_servers` lub końcowe nazwy narzędzi w `exclude_tools`.
Połączenie o nazwie `github-work` używa przestrzeni nazw `github_work`; osobiste
powiązanie używa rzeczywistej przestrzeni nazw konta, zwykle klucza katalogowego,
takiego jak `notion`. Kilka osobistych kont może mieć różne przestrzenie nazw.
Dla pojedynczego narzędzia MCP uwzględnij prefiks, np. `github_work_search`, oraz
nazwę nadaną przez zmianę nazwy w powiązaniu. Wykluczenia wpływają na widoczność;
listy dozwolonych narzędzi połączenia i powiązania nadal kontrolują dostęp.

Natywne narzędzia providera i hooki capability pozostają aktywne. Skille zachowują
własne odkrywanie przez `read_skill`. Głos w czasie rzeczywistym nie używa
odraczania przez wyszukiwanie narzędzi. Jeśli każde narzędzie pozostaje widoczne,
wyszukiwanie nie ma odroczonego katalogu do odkrycia.

**Builder mówi, kiedy warto.** Gdy powiązania MCP agenta dają razem więcej niż 30
narzędzi - według listy dozwolonych narzędzi powiązania, a bez niej według tego, co
serwer wymienił przy ostatnim sprawdzeniu - zakładka MCP pokazuje ostrzeżenie z
przybliżoną liczbą tokenów i przycisk włączający wyszukiwanie narzędzi MCP. Dodaje
on wyszukiwanie narzędzi lub włącza odraczanie MCP w istniejącej konfiguracji,
zachowując wykluczenia i ustawienia capability. Nigdy nie włącza odraczania sam:
zmienia to, co widzi model, więc decyzja należy do edytora.

**Odraczanie zmienia to, co widzi model, nigdy tożsamość narzędzia.** Odnalezione
narzędzie MCP przychodzi pod swoją prawdziwą, prefiksowaną nazwą, więc
[bramka zatwierdzeń](#what-a-binding-may-change) nadal paruje się z nim, a zmiana
nazwy z powiązania nadal go dosięga; `ToolSearch` siedzi najbardziej na zewnątrz i
czyta nazwy, które zmiana nazwy już nałożyła.

**Nie wymaga mierzenia.** Lokalne strategie działają w Pythonie i nie wydają
tokenów; wyszukiwanie natywne działa wewnątrz własnego żądania providera, którego
zużycie mierzy już [strażnik budżetu](../governance.md); a rundy odkrywania to
zwykłe żądania do modelu, opakowane przez tego samego strażnika. Jedyny kształt,
który by mu umknął — własna funkcja wyszukująca, która sama woła model albo
embeddingi — celowo nie jest wystawiony.

## Zabezpieczenia { #guardrails }

Bez narzędzi. Bada tekst płynący przez run na czterech krawędziach i albo
**redaguje** trafienie, albo **blokuje** run. Sprawdzenia to gotowe detektory z
`pydantic-ai-harness` oraz detektor numerów telefonu, którego harness nie dostarcza;
agent jest danymi, więc konfiguracja wybiera je i parametryzuje, zamiast nieść
pythonowego strażnika.

| Krawędź | Czyta | Redagowanie | Blokowanie |
| --- | --- | --- | --- |
| wejście | prompt użytkownika | `redact_secrets_in`, `redact_pii_in` | `blocked_keywords_in` |
| wyjście | odpowiedź agenta i tekst, który pokazują jego wersje robocze, rysunki, wykresy, strony i pytania | `redact_secrets_out`, `redact_pii_out` | `blocked_keywords_out` |
| wynik narzędzia | to, co zwróciło narzędzie, zanim przeczyta to model | `redact_secrets_tool`, `redact_pii_tool` | `blocked_keywords_tool` |
| argumenty narzędzia | to, co agent przekazuje narzędziu, zanim narzędzie zadziała | `redact_secrets_args`, `redact_pii_args` | `blocked_keywords_args` |

| Konfiguracja | Domyślnie |  |
| --- | --- | --- |
| `redact_secrets_*` | `false` | wymaż klucze API, tokeny, JWT, bloki PEM, hasła w adresach, klucze w query stringach i formularzach oraz nagłówki autoryzacji Basic i Bearer |
| `redact_pii_*` | `false` | wymaż e-mail, numer telefonu (poprawny w swoim planie numeracji), IBAN (mod-97), kartę (Luhn) i US SSN |
| `blocked_keywords_*` | `""` | terminy rozdzielone przecinkiem albo nową linią; trafienie kończy run |
| `phone_regions` | `"US, GB, DE, PL"` | kody ISO 3166 rozdzielone przecinkiem albo nową linią, których krajowe formaty numerów telefonu czyta redagowanie PII, najwyżej 16 |

Każde pole krawędzi jest domyślnie wyłączone, a capability włączona bez
skonfigurowanej krawędzi nie dołącza niczego — agent, który jej nie używa, nie
płaci nic.

**Numer telefonu jest redagowany tylko wtedy, gdy jest prawdziwym numerem.**
Detektor pochodzi z libphonenumber i działa z poziomem `STRICT_GROUPING`: kandydat
jest przyjmowany tylko wtedy, gdy pasuje do planu numeracji swojego kraju, a jego
separatory stoją tam, gdzie ten kraj grupuje cyfry, więc data, kwota albo numer
zamówienia, które wziąłaby reguła licząca cyfry, przechodzą bez zmian. Numer zapisany z `+` sam wskazuje kraj i jest redagowany
niezależnie od tego, co zawiera `phone_regions`. Numer krajowy, taki jak
`415-555-0132`, jest czytany względem każdego wymienionego kraju, a każdy dodany
kraj poszerza to, czym może być goły ciąg cyfr: `123456789` to poprawny polski
numer stacjonarny, więc z `PL` na liście redagowany jest też dziewięciocyfrowy
numer zamówienia. Grupowanie działa w obie strony: amerykański kod pocztowy ZIP+4
zaczynający się od `0`, np. `02134-1234`, jest pogrupowany jak niemiecki numer
kierunkowy z numerem abonenta, więc z `DE` na liście jest redagowany. Wymień
kraje, które agent obsługuje. Nieznany kod (najczęściej
`UK` zamiast `GB`) albo lista dłuższa niż 16 kodów jest odrzucana przy publikacji.
Przy najwyżej czterech krajach tekst dłuższy niż 200 000 znaków albo z więcej niż
10 000 cyfr nie jest w ogóle czytany. Każdy kraj ponad cztery to kolejne przejście
przez tekst, więc oba limity maleją proporcjonalnie, przy szesnastu do 50 000 znaków
i 2500 cyfr. Tekst ponad limitem kończy run statusem `guardrail_blocked`, bo
przekazanie go dalej bez czytania przekazałoby każdy numer, który zawiera.

**Redagowanie przepisuje; blokada jest wynikiem runa.** Redaktor wymazuje trafienie
i run kończy się normalnie — odpowiedź, która przytoczyła klucz z powrotem, mimo to
wykonała pracę. Blokada na słowie kluczowym zamiast tego kończy run ze statusem
`guardrail_blocked`, własnym wynikiem obok `budget_exceeded`, bo odmowa jest
platformą działającą poprawnie, a operator filtrujący problemy powinien móc ją
znaleźć, a nie czytać ją jak każdą ukończoną odpowiedź. Zobacz
[Nadzór](../governance.md).

**Wiadomość z zablokowanej tury nie wraca do modelu.** Każde sprawdzenie czyta
tylko to, co nowe w jego własnej turze, więc historia kolejnej tury nie odtwarza
wiadomości z runa `guardrail_blocked`, niezależnie od tego, które sprawdzenie go
zatrzymało. W jej miejscu model czyta krótką notkę, że guardrail zatrzymał tę turę,
bez treści wiadomości i bez tego, co dodały wysłane z nią pliki. Rozmowa nadal
pokazuje osobie to, co wpisała. Odmowa kroku agenta w workflow oznacza też
konkretną wiadomość źródłową z czatu. Wyszukiwanie w dawnych rozmowach
(`conversation_search`) pomija odrzucone wiadomości w dopasowaniach, fragmentach
i odczycie transkryptu. Narzędzia nie otrzymują tytułu rozmowy zawierającej
odrzuconą turę, także gdy tytuł zapisano wcześniej.

Ponowienia i wywołane workflow zachowują powiązanie odmowy z wiadomością. Nie
dziedziczą miejsca dostarczenia odpowiedzi ani dostępu do workspace czatu źródłowego.
Jeśli nowo odrzucona tura była już skompaktowana, zapisane podsumowanie, które ją
obejmuje, jest usuwane, aby kolejna historia odbudowała się z notką o odmowie.
Wzmianki rozmów korzystają z tej samej filtrowanej listy, aby ich etykiety nie
powtarzały modelowi odrzuconej treści.

Trwająca już kompakcja nie może przywrócić do cache tury odrzuconej później.
Aktualizacja jednorazowo odbudowuje istniejące podsumowania; oryginalne wiadomości
pozostają.

Każdy run sprawdza aktualność historii przed każdym żądaniem do modelu, również po wykonaniu narzędzi. Kroki agenta, modelu i decyzji w workflow sprawdzają też wspólne źródło czatu przed startem; zakolejkowany krok nie może użyć źródła odrzuconego ani usuniętego. Podsumowania voice i nowe sesje realtime korzystają z tej samej kontroli wersji.

Harnessy kodujące sprawdzają ten sam kontekst przed uruchomieniem i przed każdym promptem ACP, również po korekcie zadania.

Jeśli wcześniejsza tura zostanie odrzucona, gdy run czeka na akceptację lub
odpowiedź, run zatrzyma się przed ponownym wykonaniem narzędzi lub wywołaniem
modelu. Zacznij nową turę, aby kontynuować z aktualną, przefiltrowaną historią.

**Sprawdzenie wyjścia działa, zanim ktokolwiek zobaczy odpowiedź.** Każda
powierzchnia streamuje: czat w przeglądarce i osadzony widżet wysyłają odpowiedź
w trakcie pisania, a bot na kanale edytuje swoją odpowiedź, w miarę jak przychodzi
tekst. Gdy skonfigurowane jest jakiekolwiek sprawdzenie wyjścia, każdy fragment
tekstu i rozumowania jest wstrzymywany, aż będzie kompletny, sprawdzany tymi samymi
detektorami i dopiero wtedy wysyłany. Klucz rozdzielony na dwa kawałki nadal zostaje
wychwycony. Klucz rozdzielony na dwie części, na przykład tekst przed wywołaniem
narzędzia i po nim albo rozumowanie i odpowiedź, kończy run, zanim zostanie
wysłana jego druga połowa, bo pierwsza jest już na ekranie. Tak samo tekst, który model pisze przed wywołaniem narzędzia — nie jest
częścią końcowej odpowiedzi, ale i tak jest wyświetlany i zapisywany. Kosztem jest
to, że odpowiedź takiego agenta przychodzi krok po kroku, a nie słowo po słowie.
Agent bez sprawdzenia wyjścia streamuje jak wcześniej. Blokada na słowie kluczowym
w odpowiedzi kończy run, zanim jakakolwiek część zablokowanego tekstu zostanie
pokazana lub zapisana. Rozumowanie nie jest odpowiedzią, więc zablokowane słowo
kluczowe w rozumowaniu nie kończy runu: ten krok rozumowania pokazuje wtedy
`[reasoning withheld by the output guardrail]`.

**Argumenty narzędzi to osobna krawędź.** Każdy tekst, który agent przekazuje
narzędziu, jest sprawdzany, gdy przychodzi odpowiedź modelu, zanim narzędzie
zadziała. Zredagowaną wartość dostaje narzędzie, zapisuje transkrypt i pokazuje
stream, a zablokowane słowo kończy run, zanim jakiekolwiek narzędzie zostanie
wywołane. To osobna krawędź, a nie część kontroli wyjścia, bo redakcja argumentu
zmienia to, co robi narzędzie: e-mail wychodzi z zamiennikiem w miejscu klucza.
Gdy jest włączona, argumenty wywołania są wstrzymywane, aż wywołanie będzie
kompletne, tak jak odpowiedź. Wyjątkiem jest to, co wywołanie pokazuje osobie - [wersja robocza](#drafts), rysunek,
wykres, strona lub pytanie: krawędź wyjścia sprawdza jego tekst tak jak odpowiedź,
niezależnie od tego, czy ta krawędź jest włączona. W rysunku lub stronie jest to tekst,
czytelne atrybuty (`alt`, `title`, `aria-label`, `aria-description`, `label`,
`placeholder`, `value`, `href`, `src`, poza osadzonym obrazem lub URI `data:` w base64) i napisy w
skrypcie; znaczniki, komentarze, style i kod nie są zmieniane. Rysunek lub strona
pojawia się, gdy wywołanie jest kompletne, nie w trakcie pisania.

**Delegat streamuje pod kontrolą wyjścia runu, który go wywołał.** Tekst i
rozumowanie, które delegat pisze w panelu delegacji, przechodzą tę samą kontrolę co
odpowiedź runu, na każdym poziomie delegacji. Zablokowane słowo kończy tę delegację,
zanim cokolwiek z niej zostanie pokazane, a agent, który delegował, dowiaduje się,
że się nie powiodła.

Ekran streamu dziedziczy limity rozmiaru detektora numerów telefonów, więc część
odpowiedzi za długa dla niego kończy run tak, jak zakończyłaby go odpowiedź końcowa.
Ponieważ ekran podpina się pod strumień zdarzeń runu, żądania do modelu agenta z
guardrailem są streamowane nawet przez HTTP API, więc jego model musi obsługiwać
streaming.

**Dla danych osobowych krawędź wejścia zmienia to, co czyta model, a nie
transkrypt.** Zredagowany prompt dociera do modelu wyczyszczony, ale rozmowa
przechowuje wiadomość tak, jak wpisała ją osoba, łącznie z danymi osobowymi. Każdy,
kto może czytać rozmowę, może przeczytać tę wiadomość.

**`redact_secrets_in` czyści też to, co jest zapisywane.** Gdy jest włączone, dane
uwierzytelniające, które osoba wpisze albo wklei, stają się znacznikiem w rodzaju
`[redacted:anthropic_key]`, zanim zostaną zapisane, pokazane innym uczestnikom
rozmowy albo wysłane do modelu. Dotyczy to wiadomości, briefingu załączonego pliku,
odpowiedzi na pytanie agenta i notatki napisanej przy odrzuceniu wywołania narzędzia.
Bez tej opcji wklejony klucz jest zapisywany i wysyłany tak, jak go wpisano. Krok
zatwierdzenia w workflow nie ma własnego guardraila: jego notatka i zatwierdzona
wersja zostają takie, jak je napisano, a krok agenta po nim czyta je przez własną
krawędź wejścia. Dane uwierzytelniające potrzebne agentowi należą do
[vaulta](../secrets.md) albo połączenia.

Transkrypt dla człowieka pozostaje oryginalnym zapisem audytowym, bez danych
uwierzytelniających, gdy `redact_secrets_in` jest włączone. Osobna kopia po redakcji, wraz z briefingiem załącznika, jest zapisywana do odtwarzania przez model i cytowania. Kolejne tury zachowują tę kopię nawet po późniejszym wyłączeniu redakcji wejścia. Starsza historia jest sprawdzana przed zarządzaniem kontekstem runu; zablokowane tury nadal używają znacznika odmowy.

**Krawędź wejścia sprawdza załącznik, zanim zostanie zapisany.** Załączony plik
trafia do promptu jako nazwa, ścieżka i pierwsze 20 linii (najwyżej 2000 znaków), a
krawędź wejścia czyta je razem z wiadomością osoby. Agent z workspace'em ma ten
tekst sprawdzony, zanim plik zostanie skopiowany do `uploads/`, więc tura
zablokowana przez krawędź nic nie zapisuje, a późniejsza tura w workspace'ie o
zakresie `conversation`, `user` lub `agent` nie ma odrzuconego pliku do otwarcia.
Krawędź czyta tylko te początkowe linie, więc zablokowane słowo dalej w pliku nie
jest tu wychwytywane; do tego służy sprawdzanie wyników narzędzi. Obraz wysłany
bezpośrednio nie jest tekstem, więc krawędź go nie czyta: w prompcie z obrazem
krawędź sprawdza same słowa, nigdy bajty obrazu, a redakcja zmienia te słowa i
zostawia obraz. Prompt zbudowany w kodzie może też nieść
plik tekstowy, sprawdzany jako tekst UTF-8, który dostaje model; plik, który
deklaruje inne kodowanie znaków albo nie jest poprawny w zadeklarowanym, blokuje
turę. Taki prompt może też nieść link, który też jest sprawdzany:
redakcji nie da się wpisać w link bez jego zepsucia, więc dopasowanie w linku
blokuje. Ponieważ bajty już nie decydują, sprawdzenie przed
zapisem przewiduje turę z obrazem tak samo jak każdą inną.

**Prześwietlanie wyników narzędzi redaguje i blokuje; nie wykrywa instrukcji.**
Wymazuje sekrety i dane osobowe z tego, co zwróciło narzędzie, i blokuje na
wymienionych słowach. Nie rozpoznaje instrukcji podłożonej w pobranej stronie, pliku
ani odpowiedzi serwera MCP. To, co powstrzymuje taką instrukcję przed działaniem, to
[bramka zatwierdzeń](../governance.md) na narzędziach, które coś zmieniają. Treść,
która trafia do modelu z zewnątrz - fragment dokumentu, wynik wyszukiwania w sieci,
odpowiedź zewnętrznego serwera MCP, załączony plik - jest ogrodzona i oznaczona jako
dane, a nie instrukcje.

Jedna rzecz jest celowo poza zakresem: werdykt `approve` z
narzędzi harnessu nie jest przeniesiony: [zatwierdzenia](../governance.md) już
parkują run per narzędzie na decyzję człowieka, a druga, sterowana regułami droga do
tego samego mechanizmu to dokładnie to, czego unika się jednymi drzwiami.

## Informacje o kanale czatu { #chat-channel-lookup }

`get_channel_info` — _Describe the channel this conversation is happening in._
`list_channel_members` — _List the people in this channel._
`search_channels` — _Find other channels by name or purpose, without reading them._
`read_channel_history` — _Read the most recent messages in this channel, newest last._
`send_channel_file` — _Wyślij zamówiony plik z workspace._

Aby połączyć konto, wyślij botowi w wiadomości prywatnej samo `link` (bez ukośnika). Otwórz prywatny link po zalogowaniu do AgenticOS, a następnie wróć na kanał. Jeśli wcześniejsze pliki wątku wymagają połączenia konta, bot wyjaśnia to bez pobierania plików i ponawia odczyt po połączeniu. Obrazy kanałów mają dwukrotną rozdzielczość CSS; bardzo szerokie poziome diagramy Mermaid otrzymują układ pionowy tylko w PNG.

Jedyna capability, której spec agenta nie może związać. Przyznaje się ją **per
powiązanie**, w Builderze pod _Where this agent is available_, bo organizacja może
związać jednego agenta z dwoma serwerami Mattermost i trzema workspace'ami Slacka —
a „czy może czytać, co powiedziano w tym kanale" ma inną odpowiedź na kanale
wewnętrznym i na klienckim. Pole w specu miałoby jedną odpowiedź dla wszystkich
pięciu, więc walidacja publikacji odrzuca `channel_tools` w specu, a run składa
powiązanie z tego wiersza, który dopuścił wiadomość — dokładnie tak samo, jak dokleja
prompt tego wiersza do instrukcji.

Nadal jest zwyczajną capability z rejestru, i to jest sens robienia tego w ten
sposób, a nie przez wstrzyknięcie zestawu narzędzi: jej narzędzia da się bramkować
przez `tool_approval` i przemianować przez `tool_overrides`, a oba czytają spec.

| Konfiguracja | Domyślnie | Zakres wartości |
| --- | --- | --- |
| `tools` | `[]` | dowolne z czterech id |
| `default_limit` | 20 | 1–200 |

Domyślnie nie jest przyznane nic, a to, na co platforma nie umie odpowiedzieć, nie
jest oferowane: Telegram nie daje botowi żadnego katalogu czatów do przeszukania ani
sposobu na czytanie wiadomości, których mu nie wysłano. `docs/channels.md` ma tabelę
per platforma i uzasadnienie.

Trzy własności obowiązują na każdej platformie:

- **Członkostwo bota jest całą granicą uprawnień.** Każde wywołanie używa własnego
  tokena bota, więc agent widzi dokładnie to, co widzi bot.
- **Model nigdy nie nazywa kanału.** Narzędzia są przypięte po stronie serwera do
  tego kanału, z którego przyszła wiadomość — a w wątku do kanału, który go trzyma.
- **Poza kanałem nie wnosi nic.** Run z dashboardu, z API albo z harmonogramu nie ma
  żadnego katalogu, więc capability nie jest w ogóle dołączana — z tego samego
  powodu, dla którego nie jest dołączane `knowledge` bez kolekcji.

## Pytania do użytkownika { #ask-the-user }

Gdy agent potrzebuje decyzji, którą może podjąć tylko człowiek, pyta zamiast
zgadywać: `ask_user_question` przyjmuje od jednego do dziesięciu pytań
wielokrotnego wyboru, każde z krótkim nagłówkiem, od dwóch do sześciu opcji z
opisem, co każda oznacza, i informacją, czy można wybrać kilka. Konsola pokazuje je
jako kartę, jedno pytanie naraz, z miejscem na własną odpowiedź i podsumowaniem
przed wysłaniem; agent dostaje wybory według nagłówka albo informację, że osoba
odmówiła, i działa dalej.

Narzędzie i jego schemat pochodzą z `AskUser` z pydantic-ai-harness. Jest
domyślnie włączone w każdym nowym agencie i każdym szablonie, a autor może je
wyłączyć. Samodzielny run agenta bez kanału pytań — z harmonogramu, webhooka
lub API — otrzymuje informację, że osoba odmówiła.

W czacie konsoli run zapisuje pytania i wstrzymuje się przed wyświetleniem karty
— w historii runów jako **Oczekuje na odpowiedź**. Przełączenie czatu, odświeżenie
strony lub otwarcie rozmowy na innym urządzeniu przywraca kartę bez odpowiedzi.
Konsola wysyła odpowiedź przez aktywne połączenie czatu, dzięki czemu delegat może
zadawać dalsze pytania podczas kontynuacji. Karta bez połączenia czeka na jego
przywrócenie.

Odpowiedzi są zapisywane w chwili przyjęcia, a kolejne tury rozmowy je niosą - także w
rozmowie projektu, współdzielonej i kanałowej - więc agent czyta to, na co już
odpowiedziano, zamiast pytać ponownie, nawet gdy kontynuacja się nie powiodła albo
osiągnęła limit kroków.

Odpowiedzieć może tylko osoba, której zadano pytanie. Klienci API mogą używać
`POST /runs/{run_id}/answers`; `GET /runs/{run_id}/questions` odczytuje kartę. Po dobie
(`QUESTION_EXPIRY_HOURS`, 24) run kończy się jako anulowany, a krok zapisuje, że
osoba nie odpowiedziała na czas.

W kroku agenta workflow to samo narzędzie zapisuje rozmowę i wstrzymuje workflow ze stanem **Oczekiwanie na użytkownika**. Odpowiedz w widoku runa workflow lub czacie źródłowym. Odpowiedź zostaje zapisana, a worker workflow wznawia ten sam run agenta, zachowując jego budżet i wcześniejsze wyniki narzędzi. Klienci workflow odczytują `GET /workflow-runs/{run_id}/questions` i wysyłają `POST /workflow-runs/{run_id}/nodes/{node_run_id}/answers` ze zwykłym obiektem `responses`. Każdy wpis wskazuje `workflow_run_id` właściciela; użyj tego identyfikatora, odpowiadając na pytanie z workflow wywołanego synchronicznie.

Karty pytań są widoczne tylko wtedy, gdy nadal masz uprawnienie do uruchamiania workflow, do którego należą. Grant **use** na konkretny workflow również pozwala odpowiedzieć; inna osoba z dostępem do podglądu nie może odpowiadać w Twoim imieniu.

## Wersje robocze { #drafts }

`write_draft` — _Show a draft the person will send or paste somewhere else, as a card
they copy from._

Gdy ktoś prosi o e-mail, odpowiedź na Slacku, wpis albo opis zgłoszenia, agent
umieszcza tekst w osobnej karcie zamiast mieszać go z odpowiedzią, więc nic nie
trzeba zaznaczać ręcznie ani poprawiać po wklejeniu.

Karta ma tytuł i rodzaj
(Email, Slack message, Post). Tekst z częściami wklejanymi w różne miejsca - temat
i treść e-maila - ma jeden segment na część, a każdy segment ma własną ikonę
kopiowania w rogu. Segment pokazuje nazwę tylko tam, gdzie pomaga odróżnić części,
oraz małą wskazówkę typu w dolnym rogu: domyślnie `text`, `markdown`, gdy osoba o
to poprosiła, albo nazwę języka dla fragmentu kodu, który niesie tekst.

Kopiowanie wkłada do schowka **zwykły tekst**: dokładnie tekst segmentu, bez jego
nazwy i bez pustych linii na początku i końcu. Nigdy HTML ani tekst sformatowany,
więc wkleja się w czcionce i kolorach miejsca docelowego. Pole jest pokazywane tak,
jak zostało wpisane, a `<b>` nigdy nie jest interpretowane. Część `markdown` ma przycisk
Podgląd, który pokazuje ją zrenderowaną: linki działają, a obrazy są pokazane jako
linki i nie są ładowane; Źródło wraca do tekstu. Kopiowanie zawsze daje źródło.

Gdy osoba musi sama uzupełnić szczegół, którego agent nie zna, agent zamiast go
zmyślać wpisuje krótki symbol zastępczy w nawiasach kwadratowych, na przykład
`[Twoje imię]` lub `[data]`. Karta pokazuje na czerwono każdy tekst w nawiasach
kwadratowych z literą, z wyjątkiem linków, przypisów, cytowanych wierszy i kodu,
aby nic nie poszło nieuzupełnione, poza podglądem części markdown. Kopiowanie
zachowuje nawiasy.

Od dwóch do pięciu wariantów tej samej wersji roboczej („daj mi dwie wersje")
trafia do jednego wywołania jako **warianty** i jest pokazywane jako zakładki w
jednej karcie o nazwach z jednego lub dwóch słów („Krótka", „Ze szczegółami"). Limity: tytuł do
120 znaków, do 10 pól w wariancie, do 20 000 znaków w polu i żadnego pustego pola, tytułu ani rodzaju.
Wywołanie, które przekracza limit, jest odrzucane z komunikatem wskazującym, co
poprawić, więc model ponawia próbę i pusta karta nigdy się nie pojawia.

[Krawędź wyjścia](#guardrails) agenta sprawdza wersję roboczą tak jak jego odpowiedź:
sekret lub dane osobowe, które zredaguje, są zredagowane także na karcie, a
zablokowane słowo zatrzymuje run. Wersje robocze zapisane, zanim agent miał to
zabezpieczenie, nie są przepisywane.

Karta jest odtwarzana z argumentów zapisanego wywołania, więc po ponownym
otwarciu rozmowy widać tę samą kartę. Rozmowa udostępniona linkiem też niesie swoje
wersje robocze (do 50 najnowszych i do 500 000 znaków tekstu łącznie, bo każdy z linkiem
może ją wczytywać). Wywołanie odrzucone albo takie, którego argumentów nie da się
już odczytać, nie pokazuje karty.

Jest oferowane **tylko w czacie w przeglądarce**, bo to jedyna powierzchnia, która
rysuje kartę. Aplikacje na komputer i telefon ładują tę samą konsolę, więc też ją
mają, razem z szybkim pytaniem. Na każdej innej powierzchni - strony hostowane i
widżet osadzony, kanały czatu, API, harmonogramy, workflowy, tematy w tle, głos - oraz dla subagenta, którego
wynik trafia do modelu nadrzędnego, a nie do osoby, agent nie widzi narzędzia i
pisze tekst w odpowiedzi jak dotąd.

Jest domyślnie włączone w każdym nowym agencie, każdym szablonie i agentach
tworzonych przez Architekta, a autor może je wyłączyć. Istniejące agenty się nie
zmieniają, dopóki autor ich nie włączy i nie opublikuje nowej wersji.

W rozmowie samej osoby każda część tekstowa lub markdown ma przycisk
**Edytuj**. Jej wersja zastępuje wersję agenta na karcie i w tym, co daje Kopiuj,
dopóki strona jest otwarta; zapisana wersja robocza się nie zmienia. Gdy agent ma
[pamięć osobistą](#memory-claims), a utrzymanie pamięci jest włączone, edycja jest też
raz czytana pod kątem tego, jak osoba lubi takie teksty, a agent
[to zapamiętuje](#memory-claims). Udostępnione transkrypty i części z kodem nie mają
Edytuj.

!!! note "Ograniczenie: zmieniona nazwa narzędzia"
Konsola znajduje kartę po nazwie narzędzia, tak jak dla `draw` i
`create_chart`. Powiązanie, które zmienia nazwę `write_draft`, traci kartę:
wywołanie pokazuje się jako zwykły krok. Śledzone w
[#2740](https://github.com/vstorm-co/agenticos/issues/2740).

## Następne kroki { #follow-ups }

W Teams, Slacku, WhatsAppie, Telegramie oraz Feishu / Lark funkcja **Następne kroki** udostępnia też głównemu agentowi narzędzie `offer_buttons` do konkretnych działań po odpowiedzi. Nie wymaga ono modelu sugestii. Możesz poprosić o maksymalnie trzy przyciski. Link otwiera adres HTTPS. Przycisk odpowiedzi wysyła swoją etykietę jako kolejną wiadomość. Zastępuje to automatyczne sugestie w tej turze. Odpowiedź nie jest zatwierdzeniem.

Przyciski są obsługiwane w czacie konsoli i wymienionych kanałach wiadomości.
Publiczne widgety, strony hostowane i surowe sockety embed nie obsługują kart
propozycji, więc nie uruchamiają płatnego przebiegu follow-up. Przed generowaniem
i dostarczeniem kanały ponownie sprawdzają zapisaną tożsamość nadawcy, powiązanie
bota, aktualną politykę dostępu i członkostwo w pokoju. Dopuszczony nadawca bez
podpiętego konta pozostaje odrębny od publikującego używanego do rozliczeń.

Przyciski następnych kroków generuje wyłącznie osobny model wybrany w polu
**Model następnych kroków** (`model_profile_id`). Puste pole wyłącza sugestie.
Po aktualizacji wybierz profil w możliwości Follow-ups, aby nadal używać
przycisków. Główny model nie dostaje `suggest_next_steps` i nie czeka na sugestie,
aby zakończyć odpowiedź lub przyjąć następny prompt.

Po zatwierdzeniu zapisu odpowiedzi opcjonalne zadanie w tle czyta pytanie tego
runu i zapisaną odpowiedź. Zwraca do trzech krótkich kroków w języku użytkownika
albo pustą listę. Konsola dostaje późniejsze zdarzenie z identyfikatorem rozmowy
i konkretnej odpowiedzi; nowsza tura pozostaje bez zmian. Zapisane przyciski
wracają po otwarciu rozmowy. Slack, Teams, Telegram i Mattermost rozpoczynają to
zadanie po wysłaniu głównej odpowiedzi i osobno wysyłają przyciski.

Model pomocniczy nie ma narzędzi ani instrukcji głównego agenta. Jego osobny run
sprawdza budżety agenta, działu i organizacji, dziedziczy prywatność trace’ów i
osobno zapisuje koszt, również po błędzie. Koszt głównej odpowiedzi się nie
zmienia. Jeden proces dopuszcza cztery takie zadania naraz; nadmiar pomija.
Wywołanie modelu ma limit 15 sekund, najwyżej dwóch żądań i 512 tokenów wyjścia.
Nie ma automatycznego retry. Sugestie mogą przepaść przy zamykaniu procesu lub
utracie połączenia; nigdy nie zastępują odpowiedzi błędem.

Activity oznacza run pomocniczy jako **Następne kroki**. Dziedziczy on
prawo odczytu rozmowy źródłowej i wchodzi do jej łącznego kosztu, ale nie oznacza
rozmowy jako zajętej i nie zastępuje jej ostatniego głównego runu.

`suggest_next_steps` pozostaje identyfikatorem zapisanych przycisków, dla historii
i istniejących ustawień specyfikacji; główny model nie może wywołać tego narzędzia.

`propose_setup` proponuje do trzech rzeczy do ustawienia, rysowanych jako karty
pod odpowiedzią: własnego agenta osoby, rutynę albo usługę do podłączenia. Karta
działa jednym kliknięciem - rutyna otwiera wypełnione okno rutyny na agencie,
który ją zaproponował; agent to pytanie do Architekta.

Połączenie, które wskazuje serwer kluczem z katalogu, jest kartą tej usługi - z jej logo i przyciskiem
Podłącz, który prowadzi prosto do logowania u dostawcy i z powrotem do rozmowy -
a połączenie bez klucza otwiera stronę serwerów MCP przy przycisku dodawania.
Agent AgenticOS kończy nimi rozmowę powitalną i proponuje kartę połączenia
zawsze, gdy prośba wymaga usługi, której osoba jeszcze nie podłączyła. Karty są tylko w konsoli; aplikacja czatu ich nie rysuje.

Jest włączona w agencie startowym i w Architekcie, a autor może ją wyłączyć.
Rozmowa głosowa jej nie używa.

Propozycja konfiguracji `watch` otwiera formularz prywatnej obserwacji z uzupełnioną nazwą i zadaniem. Użytkownik wybiera podłączone konto oraz sprawdza częstotliwość i zatwierdzone źródła agenta przed utworzeniem obserwacji. Sama propozycja niczego nie tworzy ani nie aktywuje.

## Co może zmienić powiązanie { #what-a-binding-may-change }

Katalog jest odpowiedzią deploymentu na pytanie „co istnieje". Wpis w
`capabilities[]` speca jest odpowiedzią jednego agenta na pytanie „jak z tego
korzystam" i może zmienić cztery rzeczy:

| Pole | Efekt |
| --- | --- |
| `config` | Walidowane wobec schematu tej capability **przy publikacji**, a nie w czasie działania |
| `approval` | `default` \ | `required` \ | `never` dla każdego narzędzia, które wnosi capability |
| `tool_approval` | To samo, per narzędzie, nadpisując `approval` |
| `tool_overrides` | Per narzędzie: `name` i `description`, które widzi model, oraz `ui_visibility`, kto widzi jego wywołania |
| `secret_id` | Który sekret organizacji spełnia zadeklarowany wymóg klucza |
| `enabled` | Wyłączenie bez utraty konfiguracji |

Zatwierdzanie jest powodem, dla którego capability w ogóle deklaruje swoje
narzędzia. „Czy ten agent może zapisywać pliki" i „czy może je czytać" to dwie
decyzje, mimo że odpowiada na nie jedna capability, więc włączanie pozostaje per
capability, a zatwierdzanie dzieje się per narzędzie. `default` nie pyta
nikogo; `side_effecting` mówi Builderowi tylko, które narzędzia działają na świat.

!!! tip "Opis narzędzia jest promptem o największej dźwigni w tym produkcie"

    To jego czyta model, zanim zdecyduje się zawołać, a jego nazwa steruje równie
    mocno: `search_refund_policy` to nie `search_documents`. Agent, który potrzebuje
    innego zachowania od tego samego narzędzia, zwykle potrzebuje przeredagowania
    tych dwóch, a nie napisania drugiej capability.

!!! danger "Kluczem jest stabilne id narzędzia, nigdy nazwa, którą widzi model"

    To właśnie trzyma bramkę zatwierdzeń przypiętą do przemianowanego narzędzia.
    Kluczowanie po nazwie widocznej znaczyłoby, że zmiana nazwy po cichu usuwa
    bramkę, a wywołanie ze skutkami ubocznymi przechodzi wtedy bez nadzoru i nic
    tego nie zgłasza. Id, którego żadna taka capability nie wystawia, zostaje

odrzucone przy publikacji, i tak samo nazwa, której żaden model nie mógłby zawołać, albo taka, którą ma już inne narzędzie agenta - narzędzie innej capability albo takie, które platforma dodaje sama, jak `request_capability`. Nowa nazwa nie może też zaczynać się od `agenticos_`, którym nazywają się własne narzędzia platformy. To, kto może zatwierdzić wywołanie, nigdy nie zależy od jego nazwy: binding platformy oznacza jej własne narzędzia, a wywołanie zapisuje ten znacznik, gdy czeka na zatwierdzenie.

`ui_visibility` decyduje, co ludzie widzą z wywołań narzędzia; model zawsze czyta cały wynik. `public`, domyślne, pokazuje wszystko. `redacted` pokazuje nazwę i argumenty wywołania, a wynik zastępuje tekstem `[REDACTED]`. `private` pomija wywołanie. Każdy, kto może zobaczyć konfigurację agenta, nadal widzi każde wywołanie, oznaczone plakietką. [Ukryte wywołania narzędzi](../governance.md#hidden-tool-calls) wymienia każdą powierzchnię, której dotyczy to ustawienie.

## Zakresy { #scopes }

Capability może deklarować zakresy (scopes), które organizacja musi mieć przyznane,
sprawdzane w chwili składania agenta:

| Zakres | Deklarowany przez |
| --- | --- |
| `knowledge:read` | `knowledge`, `skills` |
| `conversations:read` | `conversation_search` |
| `web:read` | `web_research` |
| `web:fetch` | `web_fetch` |
| `web:browse` | `browser_use` |
| `code:execute` | `code_execution` |
| `sandbox:execute` | `sandbox` |
| `agents:delegate` | `subagents` |
| `tables:read` | `virtual_tables` i każdy [węzeł workflow dla tabel](workflow-nodes.md#virtual-tables) |
| `tables:write` | węzły workflow dla tabel, które zapisują |
| `workflows:run` | `workflows` |
| `computer:use` | `computer_use` |

!!! note "Wszystkie dwanaście jest dziś przyznanych domyślnie"

    `DEFAULT_GRANTED_SCOPES` w `app/services/agent_registry.py`. Zarządzanie
    zakresami per organizacja jest pracą z
    [roadmapy](https://github.com/vstorm-co/agenticos/blob/main/docs/ROADMAP.md);
    sprawdzenie jest w międzyczasie żywe i uczciwe, a nie wyłączone i zapomniane.

!!! warning "`agents:delegate` nie jest bramką na to, _do kogo_ można delegować"

    Tym jest `agents:run`, sprawdzane na publikującym wobec wiersza każdego
    delegata. Ten zakres odpowiada na pytanie, na które nie odpowie żadne
    uprawnienie: czy ten **deployment** w ogóle pozwala agentom wołać agentów. Usuń
    go z tego zbioru, a delegowanie jest wyłączone wszędzie, jedną zmianą.

Operator, który nie chce zagnieżdżonych runów ani rozliczania rozgałęzień, usuwa go,
a każdy spec, który deleguje, mówi to wtedy przy publikacji, a nie o trzeciej w nocy.
`conversations:read` jest takim samym lewarem dla wyszukiwania w rozmowach: jedna
zmiana powstrzymuje każdego agenta przed czytaniem dawnych rozmów, dla deploymentu,
który uznaje zapis rozmowy za zbyt wrażliwy, by dał się przeszukać, choćby najwęziej
zawężonym korpusem.

## Co narzędzie mówi modelowi { #what-a-tool-tells-the-model }

Definicja narzędzia jest promptem. Model wybiera narzędzie i wypełnia jego
argumenty, mając do dyspozycji wyłącznie dołączony do niego tekst — więc każde
narzędzie tutaj niesie cztery rzeczy, a czwarta jest tą zwykle pomijaną:

1. **Co robi**, w jednym zdaniu. To jest zarazem to, co Builder pokazuje obok pola
   wyboru zatwierdzeń, więc pisze się to raz, a czyta w obu miejscach.
2. **Kiedy go użyć, a kiedy użyć czegoś innego.** `create_chart` mówi, że jest do
   liczb, które już się ma, a `generate_image` do czegoś, co trzeba narysować;
   `glob` mówi, że szuka rekurencyjnie tam, gdzie `ls` tego nie robi.
3. **Co znaczy każdy argument**, wraz z jego wartością domyślną i górną granicą.
4. **Co wraca** — kształt odpowiedzi, jak wygląda niepowodzenie i gdzie wynik jest
   przyciętym wycinkiem, a nie całym zbiorem. Model, który nie wie, że `grep`
   odpowiada w trzech różnych kształtach zależnie od `output_mode`, albo że `glob`
   zatrzymuje się na 100 ścieżkach, rozumuje z wycinka tak, jakby był całością.

Wszystkie cztery docierają do modelu w jednym kształcie, a jest to własny kształt
pydantic-ai: proza wewnątrz `<summary>`, opis zwrotu wewnątrz `<returns>`.

Narzędzie napisane tutaj dostaje to za darmo — framework buduje to z sekcji
`Returns:` w docstringu.

Narzędzie, które przychodzi z biblioteki, jest rejestrowane z jawnym opisem, co
odbiera tamtą drogę. Jego tekst idzie więc przez `ToolText` w
`app/agents/capabilities/_tool_text.py`, które renderuje to, co zrobiłby framework.

Dwie konwencje w jednej liście narzędzi to jeszcze jedna rzecz do pogodzenia przez
model, a `tests/test_tool_text_shape.py` jest tym, co pilnuje, by konwencja była
jedna: przypina `ToolText` do narzędzia, które pydantic-ai buduje samo, i sprawdza,
czy narzędzia każdej capability niosą kształt zwrotu.

Obejmuje to również te narzędzia, których ten deployment nie napisał: `planning` i
narzędzia delegowania dostają tekst z tego repozytorium, `web_fetch` i
`search_tools` są opisywane na nowo tam, gdzie są budowane, a `read_tool_result` i
`read_skill_resource` są opisywane na nowo w miejscu, na własnym zestawie narzędzi
biblioteki. Jedno z nich było warte zachodu poza samą spójnością — biblioteczne
zdanie o `read_tool_result` nie mówiło nic o tym, czym odpowiada uchwyt, czyli o
jedynej rzeczy, której potrzebuje model trzymający uchwyt.

Narzędzie z biblioteki, dla którego to repozytorium nie ma tekstu, zachowuje tekst
biblioteczny, i jest to właściwa wartość domyślna: `run_skill_script` jest wykluczone,
a nie opisane, a jeśli kiedyś się pojawi, pojawi się mówiąc to, co napisał jego autor.

### Pomyłka, wynik i odmowa { #a-mistake-a-result-and-a-refusal }

To, jak narzędzie zgłasza kłopot, decyduje o tym, co model zrobi dalej, a te trzy
rzeczy nie są wymienne.

| Niepowodzenie | Co robi narzędzie | Dlaczego |
| --- | --- | --- |
| Własne argumenty modelu — seria wykresu z błędną liczbą wartości, nieistniejący plik kontekstu, `NameError` w Pythonie, który sam napisał | Prośba o ponowienie | Zawołanie ponownie, inaczej, jest wiarygodną naprawą, a komunikat mówi, jak wygląda poprawne wywołanie |
| Przejściowa awaria tego, co stoi za narzędziem — niedostępny provider wyszukiwania, baza wiedzy przekraczająca czas odpowiedzi | Prośba o ponowienie | Błąd w kształcie wyniku czyta się jak „nic nie znaleziono", a model odpowiada wtedy z pamięci, pewnie, nie mówiąc, że musiał |
| Wynik, który jest po prostu złą wiadomością — polecenie zakończone kodem innym niż zero, wyszukiwanie bez trafień, kanał, którego ten bot nie widzi | Zwracane jako tekst | To jest odpowiedź. Model rozumuje o niej i idzie dalej |
| Odmowa — reguła uprawnień, capability, której ten deployment nie oferuje | Zwracane jako tekst | Prośba o ponowienie zaprasza model do szukania obejścia |

Ponowienia mają budżet: wywołanie narzędzia dostaje jedną próbę poprawienia się, a
ponowienie podniesione _poza_ ten budżet kończy cały run, a nie samo wywołanie.
Ostatnia próba zwraca więc swój komunikat, zamiast rzucać wyjątkiem — sterowana,
póki jest na to budżet, i nigdy nie gorsza niż odpowiedź, którą i tak by dała.
Jedynym pomocnikiem, który o tym decyduje, jest
`app/agents/capabilities/_failures.py`; `pydantic-ai-backend` trzyma tę samą regułę
dla narzędzi workspace'u.

## Jak dopisać coś do tej listy { #adding-to-this-list }

Capability są kodem — nic, co wpisze operator, nie powołuje nowej do istnienia, i to
właśnie czyni zbiór rzeczy, które agent może robić, możliwym do zrecenzowania.
Zobacz [Dodaj capability](../howto/add-capability.md) dla nowej albo
[Dodaj narzędzie do capability](../howto/add-capability.md#adding-a-tool-to-an-existing-capability),
gdy capability już istnieje.

Narzędzia, których nikt tutaj nie musi pisać — zobacz [MCP](../mcp.md).

### Epizody decyzji i Improve { #decision-episodes-and-improve }

Wpis decyzji może przechowywać ustrukturyzowane dowody: sytuację, wybór, alternatywy, oczekiwany wynik, zaobserwowany wynik i korektę. Agent używa `remember` z `kind: decision` i `episode`; utrzymanie pamięci może przechwycić te same informacje z dopuszczonej rozmowy. Nieznane wyniki pozostają puste. Epizod zostaje w zakresie relacji osoba-agent lub pokoju źródłowego. Udostępnianie nadal wymaga jawnego zatwierdzenia odbiorców.

W **Ustawienia → Pamięć** przeczytaj dowody i zapisz zaobserwowany wynik przez korektę. Korekta dopisuje nowy wpis; wcześniejszy epizod i jego pochodzenie pozostają w historii. Konsolidacja deterministyczna nie zamienia epizodów w ogólne reguły. Usuwanie pamięci usuwa ich treść razem z wpisami; eksport danych osobistych ją uwzględnia.

**Dodaj jako przypadek do Improve** otwiera edytowalne wejście i oczekiwaną odpowiedź oraz pyta, do którego datasetu je dodać; przycisk widzi członek, który może edytować datasety. Przejrzyj tekst, usuń to, co ma zostać prywatne, i wyraźnie zatwierdź dodanie. Przypadek dostaje tag `decision-episode`, zapisuje Ciebie jako osobę, która zadała pytanie, i łączy run oraz rozmowę, z których pochodzi epizod, dopóki istnieją, więc wymazanie Ciebie anonimizuje go jak każdy przypadek wzięty z Twoich rozmów. Oceń go oraz zaakceptuj lub opublikuj zmiany w Improve. Samo dodanie nie uruchamia optymalizatora ani nie publikuje automatycznie instrukcji.

Wybór lokalnego dostępu należy do wybranego agenta, a nie do globalnego ustawienia dziedziczonego przez innych agentów. Cofnięcie dostępu do folderu usuwa także zapamiętane wybory i zgody coding agentów dla jego podfolderów. Starsze aplikacje desktopowe zachowują zgodę na cały komputer tylko w jednej rozmowie; aktualizacja pozwala zapamiętać ją we wszystkich rozmowach agenta.

Korekta `[session:api] Użyj danych z UE` trafia do sesji `api`. Przy jednej aktywnej sesji trafiają do niej także korekty bez adresu; przy wielu pozostają u agenta nadrzędnego, aby nie zmieniać innego zadania. Agent nadrzędny zapisuje korektę raz po wznowieniu pracy.

Zadania coding w sandboxie w tym samym zestawie narzędzi wykonują się kolejno, aby ich migawki plików się nie nakładały; niezależne sesje lokalne nadal działają równolegle.


Wbudowane połączenia Google, Microsoft, Slack i IMAP również działają w tym obszarze. [Wbudowane integracje](../integrations.md) opisują konfigurację, wybór konta, capabilities, operacje workflow, synchronizację wiedzy i trwałe kursory zmian.

### Obszary biznesowe Odoo { #odoo-business-areas }

`odoo_contacts`, `odoo_crm`, `odoo_sales`, `odoo_accounting`, `odoo_inventory` i `odoo_projects` korzystają ze wspólnych ustawień konta integracji. Wyszukiwanie, odczyt i metadane pól są tylko do odczytu; tworzenie i edycja zawsze wymagają zatwierdzenia. Stany magazynowe są tylko do odczytu. Transport JSON-2, wymagane moduły, limity zmian i indeksowanie wybranych pól opisuje [Odoo](../integrations.md#odoo). Podpięcie konta organizacji wymaga dostępu do połączenia; wykonanie ponownie sprawdza aktualne uprawnienia autora opublikowanej wersji.

## Podłączone komunikatory (`channel_actions`) { #connected-chat-apps-channel_actions }

Jawne uprawnienia bota do znajdowania kanałów, wyszukiwania wiadomości i dostarczania raportów z dowolnego uruchomienia.

| Narzędzie | Działanie |
| --- | --- |
| `list_chat_connections` | Identyfikatory botów, uprawnienia i bieżące miejsce rozmowy |
| `find_chat_channels` | Metadane kanałów bota i stronicowanie |
| `read_chat_messages` | Ograniczona historia z filtrami |
| `send_chat_message` | Wiadomość lub raport w nowym wpisie albo istniejącym wątku |

Przy każdej operacji usługa ponownie sprawdza członkostwo w organizacji, dostęp do agenta, aktywne powiązanie i bota, a następnie członkostwo bota w kanale i przynależność wątku. Nie dołącza do kanałów ani nie pożycza botów innych agentów. Wyszukiwanie i historia zwracają ograniczone strony; puste dopasowanie nie kończy przeglądania, jeśli istnieje kursor. Błąd dostawcy jest odmową, nie pustym wynikiem. Wysyłanie podlega zasadom akceptacji; niepotwierdzoną wysyłkę trzeba sprawdzić przed ponowieniem. Pozostałe platformy zachowują dotychczasowe narzędzia rozmowy; akcje między kanałami są dostępne tylko tam, gdzie adapter weryfikuje członkostwo.

## Zewnętrzny agent ACP { #external-acp }

`external_acp` udostępnia `run_acp_agent` do przekazywania całych zadań programowi
ACP v1 zainstalowanemu na komputerze osoby rozpoczynającej zadanie. Korzysta z
istniejącego cyklu zadań Desktop; nie tworzy endpointu A2A, zadania w tle ani
środowiska prowadzącego główną rozmowę.

W **Ustawienia → Aplikacja Desktop → Zewnętrzni agenci ACP** (również przy kontach
programistycznych w profilu) zarejestruj stałe ID, nazwę, bezwzględną ścieżkę
programu i tablicę JSON argumentów, np. `["acp"]`. Najpierw zaloguj się poleceniem
programu. Nie umieszczaj danych logowania w argumentach. Natywne potwierdzenie
pokazuje polecenie. W Builderze włącz **Zewnętrzny agent ACP** i podaj to samo ID.
Specyfikacja zapisuje ID, limit 1–60 minut (domyślnie 15), opcjonalny wybór logowania/modelu, opcjonalne odwołanie do dostawcy i klucza Pi oraz flagę przekazywania narzędzi. Program, argumenty polecenia i jawne dane logowania pozostają poza specyfikacją.

W czacie wybierz pracę na tym komputerze z folderem o zatwierdzonym pełnym
dostępie. Start wymaga natywnej zgody dla połączenia, folderu i rejestracji.
Program działa na Twoim koncie lokalnym bez izolacji systemowej i sam zarządza
narzędziami, modelem i logowaniem; nie gwarantujemy trybu tylko do odczytu.
Zatwierdzanie przez człowieka może wymagać zgody przed każdym zadaniem.
Narzędzia platformy są domyślnie wyłączone. Jawnie włącz [przekazywanie dla tego uruchomienia](../desktop.md#runtime-platform-tools).

Kroki i odpowiedź trafiają do istniejącego panelu delegacji. Nazwane sesje są
wznawiane tylko przy zadeklarowanym `loadSession`; w przeciwnym razie jawnie
rozpocznij nową sesję. Stop, przekroczenie czasu i cofnięcie dostępu do folderu
kończą proces. Usunięcie lub ponowna rejestracja ID zatrzymuje jego zadania i
usuwa zapisane zgody oraz ID sesji. Po zmianie konta programu zarejestruj go
ponownie. Zmiana połączenia Desktop usuwa także rejestracje.

Użycie jest zapisywane jako niewycenione; dostępność subskrypcji, limity i opłaty
API zależą od konta programu. Brak programu, konieczność logowania, nieobsługiwana
wersja protokołu i brak obsługi wznowienia kończą się jawnym błędem. Rejestracja
nie potwierdza uprawnienia do korzystania z subskrypcji dostawcy.

`inspect_acp_agent` odczytuje modele i poziomy reasoning konta/sesji bez promptu do inferencji. `auth_method` domyślnie ma wartość `configured`; `oauth-personal` jawnie wybiera osobiste logowanie Google w Antigravity. Rejestracja Antigravity w Desktop wymusza ten tryb. Opcjonalne `model_id` wybiera dokładne ID modelu środowiska. [Konfiguracja Antigravity](../desktop.md#antigravity-acp) opisuje rozliczenia i oczekujący test konta.

Rejestracje OpenCode odczytują opóźnione aktualizacje katalogu sesji. Osobny szablon Go filtruje katalog i ogranicza główny model do `opencode-go/`; modele pomocnicze oraz Extra Usage pozostają ustawieniami CLI i konta. Zobacz [konfigurację OpenCode i Go](../desktop.md#opencode-acp).

Szablon Cursor korzysta z logowania kontem CLI przez `cursor_login`, usuwa odziedziczone przełączniki danych API i anuluje pytania wymagające człowieka. Rejestracja klucza API wymaga potwierdzenia izolacji. Zobacz [konfigurację Cursor](../desktop.md#cursor-acp).

Cline ma osobne szablony konta i odziedziczonego klucza API; oba wymuszają providera Cline i bezpośrednie `--acp`. [Konfiguracja Cline](../desktop.md#cline-acp) opisuje dane logowania, kredyty i warunki odbioru.

Mistral Vibe korzysta z własnej konfiguracji przeglądarkowej i kluczy; katalog i raport zadania podają oczyszczone źródło klucza. [Konfiguracja Vibe](../desktop.md#mistral-vibe-acp) opisuje rozliczanie i weryfikację konta.

Mistral Vibe zgłasza `configuration_policy=cli`: pozostaw puste ID modelu zewnętrznego i wybierz model w Vibe. AgenticOS odmawia zmiany przed rozpoczęciem protokołu, ponieważ runtime może zapisać ją jako ustawienie domyślne użytkownika.
