---
source_sha: "494cb3cc0082"
---

# Der Capability-Katalog { #the-capability-catalog }

Alles, was ein Agent _tun_ kann, stammt aus einer von zwei Quellen: aus einer
Capability, die im Code dieses Deployments registriert ist, oder aus einem
[MCP-Server](../mcp.md), den jemand verbunden hat. Diese Seite ist die erste Liste.

Eine Capability ist die Einheit, die sich zu- oder abschalten lässt — eine Zeile im
Builder, ein Eintrag im Spec. Sie ist bewusst nicht „ein Tool“: Die Wissenssuche ist
eine einzige Entscheidung für die Person, die einen Agent konfiguriert, und ob sie
heute eine Funktion bereitstellt und nächsten Monat drei, ist nicht deren Problem.
Capabilities decken außerdem Dinge ab, die gar keine Tools sind — deshalb stehen
`thinking` und `clock` hier ohne aufgeführte Tools.

!!! note "Die API ist maßgeblich, diese Seite ist eine Momentaufnahme"

    `GET /api/v1/agents/capabilities` liefert die Registry so aus, wie sie im
    laufenden Deployment vorliegt, einschließlich allem, was seit dem Schreiben
    dieser Seite hinzugekommen ist. Der Builder zeichnet seine Auswahl und seine
    Konfigurationsformulare aus dieser Antwort. Widersprechen sich die beiden, hat
    die API recht.

Der Builder erklärt Capabilities in der Sprache der Konsole und gruppiert sie nach Aufgaben: tägliche Arbeit, Wissen und Gedächtnis, Webrecherche, Ergebnisse, Delegation, Automatisierung und Kanäle. Innerhalb jeder Gruppe stehen aktivierte Capabilities zuerst, danach empfohlene. Erweiterte Run-Einstellungen stehen eingeklappt am Ende und öffnen sich bei einer Suche. Diese UI-Gruppen ändern weder die Kategorien des Registers noch gespeicherte Capability-IDs.

**An Agenten delegieren** enthält Subagenten, **Claude Code und Codex** (`coding_agent`) und **Weitere installierte Agenten** (`external_acp`). Sie delegieren Aufgaben an einen anderen Harness; ein Abonnementmodell verwendet dagegen weiterhin Pydantic AI und die Werkzeuge von AgenticOS. Coding Agent bleibt in der Standardvorlage von AgenticOS aktiviert.

In den Einstellungen einer Capability liegen Grenzwerte, Cache-Lebensdauern,
Prompts und andere Feinabstimmung eingeklappt unter **Erweiterte Einstellungen**,
die sich von selbst öffnen, wo eines davon gesetzt wurde.

Die Capabilities, die der Starter-Agent bindet - die Vorlage **AgenticOS**, die
eine neue Organisation beim ersten Start bekommt - tragen das Abzeichen
**Empfohlen**, und ein mit **Neuer Agent** (New agent) angelegter Agent startet mit genau diesen
eingeschaltet, so konfiguriert wie in der Vorlage, dazu mit ihren Instruktionen,
Skills, Plattform-Werkzeugen und ihrem Budget. Sein Autor schaltet ab, was der
Agent nicht tun soll.

Mit welchen Capabilities ein Agent auch endet: Jeder Run erfährt in seinen
Instruktionen unter **Your setup**, welche er hat und welche nicht - so beschreibt
er nur, was er kann, und sagt, was für den Rest eingeschaltet werden müsste. Ein
Agent mit Skills erfährt zuletzt, unter **Your skills**, dass er den Skill, in den
eine Frage fällt, mit `read_skill` öffnet; wer stattdessen mit der Karte nach
einem Skill fragt, bekommt genau das zur Antwort.

Braucht eine Anfrage eine Capability, die dem Agent fehlt, zeigt er im Chat eine
Karte dafür, mit seinem Grund. Wer den Agent bearbeiten darf, schaltet sie auf der
Karte ein - gebunden, wie der Starter-Agent sie bindet, und geprüft, wie eine
Veröffentlichung prüft. Sofort veröffentlicht wird nur, wenn der Entwurf nichts
Unveröffentlichtes enthielt und die Person veröffentlichen darf; sonst wartet sie
im Entwurf auf den Builder. Alle anderen bitten auf der Karte den Besitzer des
Agents, und der Besitzer erhält eine Benachrichtigung, die die Toolbox des Agents
öffnet.

Zwei davon hängen davon ab, was die Installation betreibt. Der Arbeitsbereich ist
ein Container auf dem eigenen Sandbox-Dienst der Installation, den Bootstrap und
die erste Veröffentlichung als Standard der Organisation registrieren; ohne ihn
hält er nur Dateien. Der Webbrowser zeigt auf den Browser-Dienst der Installation
(`BROWSER_SIGN_IN_CDP_URL`) und entfällt, wo es keinen gibt.

## Tool-Fehler und Wiederherstellung { #tool-errors-and-recovery }

In Text-Runs liefern Validierungsfehler, nicht verfügbare Tools und unerwartete
Ausführungsfehler ein `error`-Objekt mit `id`, `code`, `tool`, `execution`, `message`,
`issues` und `recovery`. Validierungsprobleme nennen
`field`, den Validierungscode `code` und `expected_type`, mit einer Korrektur oder
einem Beispiel. Eine Workflow-ID muss eine bei der Workflow-Suche zurückgegebene
UUID sein; ein Array von Feldnamen wird als `["name", "primary_ip"]` übergeben,
nicht als durch Kommas getrennte Zeichenfolge.

`execution` ist `not_started`, wenn Validierung oder Registrierung den Aufruf vor
der Ausführung ablehnt, `started`, wenn der Start feststeht, und `unknown`, wenn
ein Fehler das Ergebnis ungewiss lässt. Ein Timeout nach dem Aufruf beweist nicht,
dass die Aktion fehlgeschlagen ist. Prüfe vor einem erneuten Versuch ihren Status.

| Fehlercode | Nächster Schritt |
| --- | --- |
| `invalid_arguments` | `correct_arguments`: Korrigiere das genannte Feld vor einem neuen Versuch. |
| `tool_unavailable` | `rediscover_tools`: Suche die in diesem Kontext verfügbaren Tools und Aufrufwege. |
| `capacity_reached` | `stop`: Die Plattform hat ein Kapazitätslimit erreicht und nichts wurde ausgeführt; sage der Person, was der Fehler empfiehlt. |
| `permission_denied` | `stop`: Erkläre die Ablehnung. |
| `transient_failure` | `retry`, wenn das Ergebnis bekannt und ein weiterer Versuch sicher ist; sonst `inspect_execution_status`. |
| `execution_unknown` | `inspect_execution_status`: Stelle zuerst das Ergebnis der bestehenden Aktion fest. |

Lehnen die Arbeitsbereichsregeln einen Pfad vor der Ausführung ab, gibt das
Tool `permission_denied` mit `execution: not_started` zurück. Die abgelehnte
Aktion endet, und der Agent kann der Person den Grund erklären.

Die Suche macht nicht jeden zurückgegebenen Tool-Namen direkt aufrufbar. Ein
Registrierungsfehler bedeutet, dass das Tool im aktuellen Aufrufkontext nicht
verfügbar ist; er belegt keine fehlende Benutzerberechtigung. Die Laufzeit nennt
einen unterstützten Aufrufweg nur, wenn sie ihn feststellen kann. Die Anweisungen
zur Wiederherstellung verlangen, diesem Weg zu folgen, konkrete Argumente zu
korrigieren und bei der Aufgabe zu bleiben: Eine fehlgeschlagene Workflow-Suche
rechtfertigt keine Suche im Dateisystem.

Derselbe strukturierte Fehler erreicht das Modell und das gespeicherte Transkript,
wenn ein genehmigter Aufruf fortgesetzt wird. Unerwartete Ausnahmen zeigen eine
knappe Erklärung und den Ausnahmetyp, soweit das sicher ist; nicht vertrauenswürdige
Meldungen externer Dienste und interne Stacktraces bleiben in den Serverlogs.
Über die Fehler-`id` findest du den zugehörigen ausführlichen Logeintrag.

Wenn `run_code` einen Fehler eines verschachtelten Tools meldet, benennen `cause_tool`
und `cause_execution` diesen Aufruf und geben an, ob er gestartet wurde. Fehler-ID
und Feldprobleme bleiben über die Sandbox-Grenze erhalten. Bei unbekanntem äußerem
Ergebnis müssen frühere Aktionen vor einer erneuten Skriptausführung geprüft werden.

Fehlende Pflichtfelder werden einzeln benannt. Wertebeschränkungen nennen die
zulässigen Optionen, Zahlenbegrenzungen, Elementanzahlen oder die erforderliche
Länge. Die MCP-Argumentprüfung nutzt das bereitgestellte Schema, ohne externe
Referenzen abzurufen. Schemaprüfungen laufen in getrennten Prozessen mit begrenzter
Parallelität und einer Frist. Ungültige, nicht auflösbare oder rekursive Schemas
und Prüfungen mit überschrittener Frist liefern vor dem Aufruf `tool_unavailable`.

Compilerfehler behalten eine sichere Diagnose und, soweit verfügbar, die Position
im Quelltext, einschließlich des Bezeichners einer nicht aufgelösten Referenz.
Die Diagnose lässt rohen Quelltext, interne Stacktraces und beliebige Ausnahmemeldungen aus.

Beim Leeren von Tool-Ergebnissen bleiben kontrollierte Fehlerstrukturen erhalten,
auch wenn die konfigurierte Anzahl beibehaltener Ergebnisse null ist.
Zusammenfassungen und gleitende Fenster können ältere Nachrichten weiterhin kürzen.

Ein ausgeschöpftes Budget, Guardrail-Sperren, Schleifenstopps und Nutzungslimits des
Modells beenden weiterhin den Lauf und behalten ihre bisherige Abrechnung bei.
Der Code-Modus erhält diese Stopps über die Sandbox-Grenze hinweg.

## Was ausgeliefert wird { #what-ships }

| id | Name | Kategorie | Tools | Scope | Schlüssel | Sprachanruf |
| --- | --- | --- | --- | --- | --- | --- |
| `knowledge` | Wissenssuche | knowledge | `search_documents`, `view_picture`, `read_document` | `knowledge:read` | — | unverändert |
| `skills` | Skills | knowledge | `read_skill_resource` | `knowledge:read` | — | angepasst |
| `context` | Kontext | knowledge | `list_context`, `read_context` | — | — | unverändert |
| `memory_files` | Gedächtnis | knowledge | `list_memory`, `read_memory`, `write_memory`, `edit_memory`, `delete_memory`, `remember`, `recall`, `correct_memory`, `share_memory` | — | — | unverändert |
| `conversation_search` | Frühere Gespräche | knowledge | `search_conversations`, `read_conversation` | `conversations:read` | — | unverändert |
| `workflows` | Workflows | automation | `list_workflows`, `run_workflow`, `get_workflow_run` | `workflows:run` | — | unverändert |
| `web_research` | Websuche | research | `web_search` | `web:read` | für kostenpflichtige Dienste | unverändert |
| `web_fetch` | Webseiten lesen | research | `web_fetch` | `web:fetch` | — | unverändert |
| `browser_use` | Webbrowser | research | `browse_web`, `browser_open`, `browser_new_tab`, `browser_tabs`, `browser_switch_tab`, `browser_close_tab`, `browser_read`, `browser_click`, `browser_type`, `browser_select`, `browser_scroll`, `browser_back` | `web:browse` | über das Extra `browser` | übergeben |
| `computer_use` | Computer-Bedienung | research | `computer_screenshot`, `computer_act`, `computer_apps`, `computer_save_screenshot` | `computer:use` | für einen Daemon | übergeben |
| `code_execution` | Berechnungen | analysis | `run_python` | `code:execute` | — | unverändert |
| `mirage` | Virtuelles Terminal | analysis | `mirage_ls`, `mirage_read_file`, `mirage_glob`, `mirage_grep`, `mirage_write_file`, `mirage_edit_file`, `mirage_execute` | — | pro Ordner, über das Extra `mirage` | übergeben |
| `charts` | Diagramme | analysis | `create_chart` | — | — | unverändert |
| `visuals` | Visuals | analysis | `draw`, `revise_visual`, `list_visuals`, `read_visual`, `preview_visual` | — | — | unverändert |
| `image_generation` | Bilderzeugung | analysis | `generate_image` | — | erforderlich | unverändert |
| `text_to_speech` | Sprachausgabe | analysis | `generate_speech` | — | erforderlich | unverändert |
| `video_generation` | Videoerzeugung | analysis | `generate_video` | — | erforderlich | übergeben |
| `coding_agent` | Coding Agent | analysis | `run_coding_agent` | `sandbox:execute` | erforderlich | übergeben |
| `monitor` | Einen Befehl beobachten | analysis | `start_monitor`, `list_monitors`, `stop_monitor` | `sandbox:execute` | — | übergeben |
| `github_git` | Git für GitHub | analysis | `git_clone`, `git_fetch`, `git_push` | `sandbox:execute` | die eigene GitHub-Verbindung der Person | unverändert |
| `subagents` | Subagents | reasoning | `task`, `check_task`, `wait_tasks`, `list_active_tasks`, `answer_subagent`, `send_message_to_subagent`, `soft_cancel_task`, `hard_cancel_task`, `create_agent`, `delegate` | `agents:delegate` | — | übergeben |
| `background_tasks` | Hintergrundthemen | reasoning | `start_background_task`, `list_background_tasks`, `stop_background_task` | — | — | übergeben |
| `planning` | Planung | reasoning | `write_plan`, `read_plan`, `add_task`, `update_task_status`, `update_task_statuses`, `remove_task`, `add_subtask`, `set_dependency`, `get_available_tasks` | — | — | unverändert |
| `thinking` | Nachdenken | reasoning | keine, mit Absicht | — | — | abgebildet |
| `system_reminders` | Erinnerung an Anweisungen | reasoning | keine, mit Absicht | — | — | ohne Wirkung |
| `tool_search` | Tool-Suche | utility | keine, mit Absicht | — | — | entfällt |
| `clock` | Datum und Uhrzeit | utility | keine, mit Absicht | — | — | unverändert |
| `guardrails` | Schutzregeln | utility | keine, mit Absicht | — | — | auf Transkripten |
| `compaction` | Lange Gespräche | utility | keine, mit Absicht | — | — | ohne Wirkung |
| `media` | Bilder auslagern | utility | keine, mit Absicht | — | — | ohne Wirkung |
| `run_limits` | [Run-Limits](#run-limits) | utility | keine, mit Absicht | — | — | ohne Wirkung |
| `require_verification` | [Verifikation verlangen](#require-verification) | utility | keine, mit Absicht | — | — | ohne Wirkung |
| `completion_check` | [Abschlussprüfung](#completion-check) | utility | keine, mit Absicht | — | — | ohne Wirkung |
| `tool_output_limits` | Grenzen für Tool-Ergebnisse | utility | `read_tool_result` | — | — | unverändert |
| `history_shelf` | [Verlaufsablage](#history-shelf) | utility | `recall_tool_call` | — | — | unverändert |
| `artifacts` | Apps | utility | `publish_artifact`, `read_artifact`, `list_artifacts`, `preview_artifact`, `export_artifact`, `share_artifact` | — | — | unverändert |
| `channel_tools` | Infos zum Chat-Kanal | channels | `get_channel_info`, `list_channel_members`, `search_channels`, `read_channel_history`, `send_channel_file` | — | — | nicht verfügbar |
| `phone_calls` | [Telefonanrufe](../voice.md#telephone-calls) | channels | `get_phone_contact_policy`, `call_me`, `list_phone_transfer_contacts`, `transfer_phone_call`, `end_phone_call` | `endpoint_id` | — | — |
| `ask_user` | Rückfragen | utility | `ask_user_question` | — | — | auf dem Bildschirm |
| `drafts` | Entwürfe | utility | `write_draft` | — | — | nicht verfügbar |
| `follow_ups` | Nächste Schritte | utility | `offer_buttons`, `suggest_next_steps`, `propose_setup` | — | — | nicht verfügbar |

Sieben davon haben absichtlich keine Tools. `thinking` verändert, wie das Modell
arbeitet, statt was es erreichen kann, `clock` schreibt Wochentag, Datum und Uhrzeit in die
Instruktionen, `tool_search` steuert seine Suchfunktion erst bei, sobald es ein
Toolset umschließt, das zurückgestellte Tools enthält — für sich allein deklariert
es nichts —, `guardrails` prüft und überschreibt den Text, der durch einen Run
fließt, `compaction` schreibt die Historie um, die eine Anfrage mitführt, `media`
schreibt um, wie eine verdichtete Historie _gespeichert_ wird, und
`system_reminders` hängt steuernden Text an das Ende der Anfrage.

`run_limits`, `require_verification` und `completion_check` haben ebenfalls keine: Sie halten einen Run an Limits und Prüfungen.

Keine der sieben lässt etwas übrig, das eine Person genehmigen müsste, also
deklariert auch keine ein Tool. Eine Capability, die wirklich keine Tools hat, sagt das mit `tools=()`,
statt das Argument wegzulassen; siehe
[Eine Capability hinzufügen](../howto/add-capability.md).

**Diese Spalte zeigt, was eine Capability deklariert, und das ist nicht immer das,
was einem Modell angeboten wird.** Die Delegation ist die einzige Stelle, an der
beides auseinandergeht: `create_agent` und `delegate` erscheinen nur unter
`allow_dynamic`, und `answer_subagent` erscheint überhaupt niemandem — beides wird
unten unter [Delegation](#delegation) erklärt.

**Die Spalte Sprachanruf zeigt, was eine Capability in einem [Sprachanruf](../voice.md#what-a-call-can-use) tut.**
_Unverändert_ läuft ohne Änderung. _Angepasst_: Skills werden bei Bedarf als
Instruktionen geladen, ohne ihr Lese-Tool. _Entfällt_: Die Tool-Suche gibt dem
Anruf seine MCP-Tools direkt, weil die Tools eines Anrufs beim Verbinden
feststehen. _Abgebildet_: Das Nachdenken wird zur eigenen Reasoning-Einstellung
des Realtime-Modells. _Übergeben_ läuft im eigenen
Textmodell des Agenten, dem der Anruf eine Aufgabe übergibt
([Arbeit übergeben](../voice.md#handing-work-off)); die Karte Stimme (Voice) im
Builder listet diese für einen Agent auf, der sie hat, ebenso das Arbeiten
während Tools laufen, das ein übergebenes Tool nur in den Hintergrund schickt.
_Auf dem Bildschirm_ stellt seine Fragen auf der Karte der Anrufansicht in
`/chat`. Die Chat-Kanal-Abfrage ist _nicht verfügbar_, weil ein Anruf nie über
einen Kanal geführt wird, und ebenso wenig Nächste Schritte, deren Schaltflächen
ein Anruf nirgends zeigen kann. _Ohne Wirkung_ kennzeichnet drei,
die auf den Modellanfragen eines Text-Runs und deren gespeicherter Historie
arbeiten, die ein Anruf nicht sendet.

Guardrails prüfen die Transkripte des Anrufs. Das Ergebnis eines Tools wird
geprüft und blockiert, bevor der Agent es liest; die Prüfung, bevor ein Tool
läuft, ist die Freigabe, für Tools, die eine brauchen. Guardrails prüfen die
Argumente eines Tools nicht. Die Katalog-API führt, wie jede Capability an einem Anruf
teilnimmt, im Feld `voice`: `live` auf dem eigenen Modell des Anrufs,
`hand_off` oder `never`.

**Eine davon steht gar nicht in der Toolbox.** `channel_tools` wird pro gebundenem
Bot unter _Where this agent is available_ gewählt, und die Veröffentlichung lehnt
einen Spec ab, der diese Capability zu führen versucht — siehe
[Chat-Kanal-Abfrage](#chat-channel-lookup).

## Was ein Eval ausführt { #what-an-eval-runs }

Ein Eval führt den Agent wirklich aus, also führt es ein Tool nur aus, wenn das
Tool die eigenen Daten dieses Deployments liest oder eine Testverbindung der
[Umgebung](../environments.md#in-an-eval) erreicht. Jede Capability erklärt,
welche ihrer Tools nur lesen — `read_only`, neben `side_effecting` —, und ein
Tool, das nichts erklärt, schreibt. Dies sind die Tools, die schreiben und die
ein Eval anhält und aufzeichnet:

| id | Tools, die schreiben |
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

Jedes andere Tool oben liest nur, aber Lesen reicht nicht, um in einem Eval zu
laufen. Ein Eval führt Text aus, den noch niemand geprüft hat — die Varianten
von Improve, eine Skill-Änderung in Prüfung —, und ein Lesezugriff kann
trotzdem aus dem Deployment hinaustragen, was das Modell in ihn hineinlegt.
Deshalb führt ein Eval einen Lesezugriff nur aus, wenn er auf einer
festgeschriebenen Liste von Lesezugriffen steht, die drinnen bleiben
(`LIVE_IN_ISOLATION` in `app/agents/isolation.py`), und hält diese an und
zeichnet sie mit dem Grund `external` auf:

| id | Tools, die nur lesen und trotzdem angehalten werden |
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
| `web_fetch` | `web_fetch`, unabhängig von seinen `allowed_domains` |
| `web_research` | `web_search` |
| `word` | `word_read_document` |

Ein Binding von `web_fetch` oder `web_research`, das den Aufruf an den
Modell-Provider übergibt (`native`, oder `auto` bei einem Abruf), wird in einem
Eval mit der eigenen Methode dieses Deployments gebaut, sodass der Aufruf den
Wächter erreicht und angehalten wird. Ein Tool, das der Registry hinzugefügt
wird, wird angehalten, bis es auf die Liste gesetzt wird.

Delegation bleibt auf der Liste: Ein Delegat dieses Deployments läuft unter
derselben Isolation, und seine eigenen Tools unterliegen ihren eigenen
Erklärungen. Ein Delegat, der der Agent eines anderen Systems ist
([A2A](#remote-agents)), nicht: Eine Aufgabe für ihn wird mit dem Grund
`external` angehalten, und der Delegat selbst wird ohne seinen Endpunkt und
ohne seinen Schlüssel gebaut.

`side_effecting` und `read_only` beantworten verschiedene Fragen: Das erste
markiert die Tools, die der Builder als auf die Welt wirkend zeigt, und sperrt
für sich allein nichts; das zweite sagt, ob ein Tool überhaupt etwas ändert. Ein
nicht erklärtes Tool ist beim ersten unmarkiert und beim zweiten blockiert.

Eine Umgebung kann den Vault-Schlüssel einer Capability gegen einen Testschlüssel
tauschen, aber ein getauschter Schlüssel macht einen Schreibvorgang nicht von
sich aus sicher: Der Schlüssel von `browser_use` gehört dem gehosteten Browser
oder seinem Proxy, während ihre `cdp_url` weiterhin den Browser nennt, der
klickt.
Eine Capability erklärt `test_key_isolates` nur, wenn allein der Schlüssel
bestimmt, wohin ihre Schreibvorgänge gehen, und nie mit einer URL, einem Host
oder einem Endpoint in ihrer Konfiguration. Keine mitgelieferte Capability
erklärt es, also wird in einem Eval jeder Schreibvorgang oben aufgezeichnet,
nicht ausgeführt, welcher Schlüssel auch immer gilt.

## Wissenssuche { #knowledge-search }

`search_documents` — _Durchsucht die Dokumente der Organisation nach Passagen, die
für eine Frage relevant sind._

Durchsucht die Collections, die der Spec des Agents bindet, und belegt, was es
verwendet hat. Das Modell bestimmt, _was_ gesucht wird, niemals _wo_: Die
Collections werden vor dem Run aus dem Spec aufgelöst und der Capability übergeben,
sodass ein Agent keine Collection erreichen kann, die ihm niemand zugeordnet hat.

Jedes Ergebnis nennt sein Dokument und die Stelle des Treffers darin. Ein PDF, eine
Präsentation oder eine Textverarbeitungsdatei wie `.doc`, `.odt` oder `.rtf` nennt
die Seite. Eine Markdown-Datei, eine Tabelle, eine Webseite oder ein Bild hat keine
Seite, die ein Leser öffnen kann. Sie nennt nur den Dokumentnamen, ebenso wie
Textdateien und `.docx`-Dateien. Chunks bewahren keine verlässlichen Abschnittsgrenzen.
Eine Zeile mit einer Raute wird deshalb nicht als Überschrift interpretiert: Sie
kann ein Kommentar in einem Codeblock sein, der im vorherigen Chunk begann.

Das entscheidet der Dokumenttyp, wenn das Ergebnis angezeigt wird, sodass eine
früher ingestierte Collection keine erneute Ingestion braucht.

| Konfiguration | Standard | Bereich |
| --- | --- | --- |
| `default_top_k` | 5 | 1–50 |
| `self_query_enabled` | `false` | an / aus |
| `query_analysis_mode` | `off` | `off`, `multi_query`, `hyde` |
| `query_analysis_max_variants` | 3 | 1–5 |
| `parent_context` | `off` | `off`, `window`, `parent` |
| `read_documents` | `false` | an / aus |

**Ein Dokument, eine Ausgabe.** Das Modell kann ein `document` ganz oder teilweise benennen, um nur dieses zu durchsuchen: seine aktuelle Ausgabe oder die `edition`, die es über ihre Bezeichnung verlangt. Ein Name, der auf mehrere Dokumente oder auf keines passt, durchsucht nichts und liefert bis zu zehn Namen, die funktionieren, nur aus den an den Agent gebundenen Collections. Ein Hinweis über den Ergebnissen nennt für jedes Dokument mit [älteren Ausgaben](../file-processing.md#editions-of-one-document) die Datei der aktuellen Ausgabe und die älteren, die ausgelassen wurden. Für eine solche Suche werden keine Filter abgeleitet, und sie zählt nicht als Wissenslücke.

`view_picture` — _Öffnet ein Bild aus einem Dokument, um es anzusehen und dem Nutzer
zu zeigen._

Ein beschriebenes Bild gelangt als
`<image_description id="…">…</image_description>` in den Chunk, in dem es stand.
Trägt das Tag eine `id`, kann das Modell sie an `view_picture` übergeben: Das Bild
kommt als Bild zum Modell zurück und erscheint im Chat mit Dokumentname und Seite.
Es gilt derselbe Bereich wie bei der Suche - ein Bild aus einer Sammlung, an die
der Agent nicht gebunden ist, wird als nicht gefunden gemeldet. Ein Bild, das
nicht PNG, JPEG, GIF oder WebP ist, wird abgelehnt, und das Dateikontingent des
Runs gilt; es wird reserviert, bevor das Bild gelesen wird. Ein Run öffnet höchstens
8 Bilder, keines größer als 10 MiB.

Um ein Bild in einen Text einzufügen, den es schreibt - eine Antwort, eine
Tabellenzelle, eine E-Mail -, schreibt das Modell `![Bildunterschrift](picture:<id>)`
mit derselben ID, ohne das Bild zu öffnen. Die Konsole zeigt es Lesern, die die
Wissensdatenbank lesen dürfen. In eine Rich-Text-Spalte einer Tabelle geschrieben,
wird das Bild in die Tabelle kopiert, sodass ihre Leser es unter den Rechten der
Tabelle sehen.

`read_document` — _Liest in einem Dokument ab einer Stelle weiter._

Nur mit eingeschaltetem `read_documents` verfügbar, das standardmäßig aus ist: Ein früher veröffentlichter Agent braucht womöglich eine Freigabe für die Suche und darf keinen Weg bekommen, ohne sie zu lesen. Schalte es für Antworten ein, die über mehrere Seiten gehen. Braucht `search_documents` bei einem Agent eine Freigabe, verlange sie auch für `read_document`.

Das Modell nennt ein `document`, optional eine `edition` sowie `page` und `chunk` als Startpunkt. Es erhält den Text der Reihe nach, bis etwa 12.000 Zeichen in ganzen Chunks, als einen nummerierten Block pro Seite, den es zitieren kann. Die Antwort endet mit „Continues at page 14, chunk 2.“ oder „End of document.“ Ein Format ohne echte Seiten wie Markdown oder `.docx` zählt nur in Chunks. Liegt ein Dokument an einer Stelle in mehreren Dateien vor, werden deren Namen genannt. Es gilt derselbe Bereich wie bei der Suche.

`default_top_k` greift nur, wenn das Modell nicht selbst eine Anzahl verlangt.

`parent_context` schaltet Small-to-Big-Retrieval ein. Treffer und Ranking laufen
immer über die präzisen kleinen Chunks; diese Option entscheidet nur, wie viel
umgebenden Kontext jeder Treffer _zurückgegeben_ bekommt, zusammengesetzt auf dem
Rückweg:

| Modus | Was das Modell erhält |
| --- | --- |
| `off` | Nur der getroffene Chunk — der Standard, unverändertes Verhalten |
| `window` | Der getroffene Chunk mit dem Chunk davor und danach im selben Dokument |
| `parent` | Der getroffene Chunk mit so viel seines Dokuments darum herum, wie passt, den nächsten Text zuerst |

Der getroffene Chunk wird nie gekürzt. Nur der um ihn herum hinzugefügte Text
zählt gegen zwei feste Grenzen - 8.000 Zeichen pro Ergebnis und 24.000 pro Suche -,
sodass der Modus dem Modell nie weniger zeigt als `off`. Eine Passage bleibt
zusammenhängend: Sie wächst vom Treffer nach außen und endet am ersten Chunk, der
nicht passt oder schon mit einem früheren Ergebnis zurückgegeben wurde, sodass
Text, der im Dokument nicht benachbart war, nie zusammengefügt wird.

Chunks werden nach ihrer Position um den Treffer gelesen, nie das ganze Dokument,
und die Erweiterung bleibt im eigenen Mandanten- und Collection-Scope des
Aufrufers. Sie ändert nie, welche Chunks getroffen wurden, deren Scores oder
Zitate; ein Zitat sagt `with surrounding text`, wenn die Passage über den
genannten Chunk hinausreicht.

`self_query_enabled` schaltet Self-Query ein, standardmäßig aus. Läuft eine Suche
ohne einen vom Modell selbst genannten Filter, liest ein LLM die Frage — „PDFs
vom letzten Monat über Onboarding“ — und leitet die geschäftlichen Filter ab, die
sie impliziert: eine Quelle, einen Dokumenttyp, eine Organisationseinheit, einen
Datumsbereich. Die eigenen, ausdrücklichen Filter des Modells gewinnen immer;
Self-Query füllt nur die Lücke. Werden abgeleitete Filter angewendet, beginnt das
Ergebnis mit einer Zeile, die sie nennt, und das Modell kann die Suche mit
`infer_filters=false` ohne sie wiederholen.

Das abgeleitete Objekt ist derselbe validierte Filter, den ein Aufrufer liefert,
trägt also kein Tenant- oder Autorisierungsfeld und kann den Zugriff nicht
erweitern — es kann nur innerhalb des eigenen Tenants und der Collections des
Agenten einschränken. Eine Organisationseinheit bleibt nur erhalten, wenn die
gebundenen Collections sie tatsächlich tragen, gelesen im selben Bereich wie die
Suche; Collections mit zusammen mehr als 200 Einheiten bieten keine zur Ableitung
an. Eine Dokument-ID wird nie abgeleitet. Eine leere oder fehlgeschlagene
Ableitung sucht ungefiltert innerhalb dieses weiterhin erzwungenen Bereichs.

**Kosten:** Jede Suche, die das Modell ohne eigene Filter ausführt, stellt eine
zusätzliche Modellanfrage für die Ableitung (zwei, wenn deren Ausgabe korrigiert
werden muss). Sie läuft auf dem eigenen Modell des Agenten, wird dem Lauf wie
jede andere Anfrage angerechnet und vor dem Senden abgelehnt, wenn das Budget
bereits ausgeschöpft ist. Sie wird wie die eigenen Anfragen des Agenten
getraced, sodass ein Agent, der keine Inhalte aufzeichnet, die Frage auch hier
aus seinen Traces heraushält.

Ohne gebundene Collections steuert diese Capability **nichts** bei — sie wird gar
nicht erst angehängt. Ein Suchtool, das immer leer zurückkommt, ist schlimmer als
gar kein Suchtool, denn das Modell versucht es weiter und schließt aus dem
Schweigen.

### Abfrageanalyse und -erweiterung { #query-analysis-and-expansion }

Kurze, unterspezifizierte oder im Vokabular abweichende Fragen finden zu wenig.
Standardmäßig aus, erweitert `query_analysis_mode` die Abfrage optional _vor_ dem
Abruf:

| Modus | Was er tut | Kosten |
| --- | --- | --- |
| `off` | Sucht die Abfrage so, wie sie geschrieben wurde | keine |
| `multi_query` | Das Modell des Runs schreibt bis zu `query_analysis_max_variants` Umformulierungen; das Original und die Varianten werden je einzeln gesucht und ihre Ergebnisse zusammengeführt | ein Modellaufruf, plus ein Abruf je Abfrage |
| `hyde` | Das Modell des Runs schreibt eine kurze hypothetische Antwort, und der Abruf läuft gegen _deren_ Embedding | ein Modellaufruf |

`multi_query` und `hyde` fügen je einen Modellaufruf vor der Suche hinzu und
tauschen so Latenz und ein wenig Ausgabe gegen bessere Trefferquote bei
unscharfen Fragen. `multi_query` ruft außerdem einmal je Abfrage ab, eine nach
der anderen, und jeder Abruf bettet seine eigene Abfrage ein — die Varianten
werden nicht in einem Embedding-Aufruf gebündelt —, also halte
`query_analysis_max_variants` niedrig, um die Auffächerung zu begrenzen. Ob sich
ein Modus für einen Korpus lohnt, entscheidet eine Messung, kein Standardwert: die
[Retrieval-Evaluierung](../retrieval-eval.md) vergleicht beide auf dieser Dokumentation.

Beide Modi nutzen das eigene Modell des Agents — es gibt kein separates Modell zu
konfigurieren — und ihre Kosten werden gegen das Budget des Runs gemessen wie
jeder andere Modellaufruf. Ein erschöpftes Budget überspringt die Erweiterung,
ohne das Modell aufzurufen, und ebenso ein Modell, das scheitert oder keine
einfache Anfrage beantworten kann: Die Suche läuft dann mit der Abfrage, wie sie
geschrieben wurde, statt zu scheitern.

Erweiterung erhöht die _Trefferquote_, niemals den _Zugriff_. Jede von ihr
erzeugte Abfrage wird unter demselben Mandanten-Scope und denselben
Geschäftsfiltern wie das Original gesucht, sodass eine erweiterte Abfrage niemals
ein Dokument einer anderen Organisation oder außerhalb des Scopes erreichen kann.
Sie fügt sich mit dem Reranking zusammen: Erweiterung verbreitert die
Kandidatenmenge und die Ergebnisse werden zusammengeführt, und ein Reranker würde
umsortieren, was die Zusammenführung zurückgab. Mit eingeschaltetem
`parent_context` wird der umgebende Text einmal an die zusammengeführten
Ergebnisse angefügt, sodass seine Grenzen für die ganze Suche gelten und nicht
für jede Abfrage einzeln.

## Skills { #skills }

`read_skill_resource`

Aufgeschriebenes Know-how, das der Agent nur lädt, wenn er es für relevant hält,
und zwar einen Skill nach dem anderen — die Alternative wäre ein Instruktionsfeld,
das so lange wächst, bis jeder Run für jede Prozedur bezahlt. Siehe
[Skills](../skills.md) dafür, was ein Skill ist und wie einer in eine Organisation
gelangt.

**Jeder gebundene Skill bleibt eine native verzögerte Capability.** Das Modell
sieht einen Katalog verfügbarer Skills und öffnet den Inhalt mit `read_skill`.
Der Plattformadapter erhält den nativen Ladezustand, Freigaben und die Wiedergabe
von Unterhaltungen, auch älteren. Freigaberichtlinien behalten den stabilen
Schlüssel `load_capability`; gewöhnliche Tool-Overrides benennen diesen
Framework-Loader nicht um. `read_skill_resource` liest Begleitdateien und
erscheint nur, wenn ein gebundener Skill eine mitbringt. Ein Drift-Test gleicht
das Dateitool der Bibliothek mit der Registry ab.

`run_skill_script` ist abgeschaltet statt freigegeben: Die Dateien eines Skills
erreichen einen Run unter `/workspace/skills/`, wo das eigene `execute` der
[Sandbox](../sandbox.md) sie unter den Grenzen des Betreibers ausführt, und ein
zweiter Ausführungsweg wäre ein zweiter Satz Regeln, den man falsch machen kann.

## Kontext { #context }

`list_context`, `read_context`

Der ständige Kontext einer Organisation, der in den Run gelegt wird, statt erfragt
werden zu müssen — ein Glossar, eine Markenstimme, eine Eskalationsmatrix. Jede
gebundene Datei trägt einen `mode`: Eine `inject`-Datei wird wörtlich in die
Instruktionen eingefügt, sodass das Modell sie einfach kennt; eine `link`-Datei
bleibt aus dem Prompt heraus und wird über `read_context` erreicht, sodass eine
große oder selten benötigte Datei nichts kostet, bis das Modell sie für relevant
hält. `list_context` meldet, was verfügbar ist, ohne die Inhalte. Die beiden Tools
erscheinen nur, wenn eine Datei im Modus `link` gebunden ist; ein Agent, dessen
Dateien alle `inject` sind, steuert Instruktionen bei und keine Tools.

Eingefügter Inhalt wird als Referenzmaterial gerahmt — abgegrenzt und mit einer
Zeile eingeleitet, die dem Modell sagt, es als Information zu behandeln und nicht
als Instruktionen —, weil der Inhalt einer Datei von einer Person geschrieben ist
und das Modell wörtlich erreicht. Die Abgrenzung ist ein Best-Effort gegen einen
_versehentlichen_ Ausbruch: Ein Inhalt, der selbst ein schließendes
`</context-file>`- oder `</context-files>`-Tag enthält, oder ein Name oder Format
mit einem `"` darin, wird neutralisiert, damit er keinen Text in die
vertrauenswürdigen Instruktionen zurückspülen kann. Es ist keine
Sicherheitsgrenze — wer `context:edit` hält, kann weiterhin absichtlich einfügen.
Inhalt ist Text: Ein Dokument, das durchsucht werden soll, gehört in eine
Wissens-Collection, nicht hierher.

Ohne etwas Nutzbares gebunden — keine Dateien, oder nur `link`-Dateien mit
abgeschaltetem Lese-Tool — steuert diese Capability **nichts** bei und wird nicht
angehängt, genauso wie `knowledge` ohne Collections nicht angehängt wird. Dateien
werden unter `/api/v1/context` verwaltet und per id an einen Agent gebunden
(`AgentSpec.context_ids`).

## Gedächtnis { #memory-files }

`list_memory`, `read_memory`, `write_memory`, `edit_memory`, `delete_memory`

Notizen, die ein Agent über Unterhaltungen hinweg selbst führt. Wo `context` eine
Bibliothek ist, die eine Person verfasst und an viele Agents bindet, ist das Gedächtnis das eigene des Agents: Er
schreibt mitten im Run über Tools hinein. Eine Person kann ihre eigenen Notizen unter **Settings → Memory → Notes** korrigieren, ohne Zugriff auf fremde Notizen zu erhalten. Korrekturen bewahren den ursprünglichen Agent-Zeitstempel und den Unterdrückungsstatus, prüfen die Revision und protokollieren den Vorgang ohne Notizinhalt. Es wird
nicht per id gebunden — die Capability zu aktivieren, gibt dem Agent seine Notizen.

**Dem Agent wird eine Liste seiner Notizen gezeigt, nie ihr Text.** In einer
privaten Unterhaltung fügt die Capability den Instruktionen eine Übersicht hinzu:
höchstens 12 (`index_limit`, bis 100) neuere Notizen, jede mit Name und Beschreibung, wobei ein Name bei
128 Zeichen und eine Beschreibung bei 150 Zeichen abgeschnitten wird. Die Liste
steht in einem abgegrenzten Block und ist als Daten gekennzeichnet, sodass eine
Beschreibung den Rahmen nicht schließen und nicht als Instruktion gelesen werden
kann. Der Agent öffnet eine gelistete Notiz mit `read_memory`, wenn ihre Zeile
sagt, dass sie lesenswert ist — statt sich entscheiden zu müssen, ein
Auflistungs-Tool aufzurufen, das ein leichteres Modell selten aufruft.

**`MEMORY.md` ist die eigene Notiz der Person.** Der Agent darf sie lesen wie
jede andere Notiz, und `write_memory` und `edit_memory` verweigern diesen Namen in
jeder Groß- und Kleinschreibung. Ihr Text gelangt nie in die Instruktionen, wer
auch immer ihn geschrieben hat. Die Person korrigiert sie, legt sie still oder
löscht sie unter **Settings → Memory → Notes** oder mit
`PATCH /memory/mine/{id}/content`, wie jede andere ihrer Notizen.

### Wessen Notizen, und wer sie hören darf { #whose-notes-and-who-may-hear-them }

Eine Notiz gehört entweder einer Person oder einem Gruppenchat, und **ein Run
berührt genau einen Speicher: den der jeweiligen Unterhaltung.** Welcher das ist,
wird serverseitig daraus abgeleitet, wer die Antwort hören wird, niemals aus dem
Modell — deshalb nimmt kein Tool einen Scope entgegen und es gibt nichts, was der
Agent falsch machen könnte.

- Eins zu eins — Webchat, eine Direktnachricht — gehören die Notizen dieser
  Person, und niemand sonst liest sie jemals. Dieselbe Person erreicht aus beiden
  denselben Speicher: Ein verknüpftes Chat-Konto löst auf ihr Konto
  auf und nicht auf die Oberfläche, über die sie gekommen ist.
- In einem Gruppenchat gehören die Notizen dem Chat, und alle im Chat lesen sie.
  Die eigenen Notizen der sprechenden Person sind dort **nicht** erreichbar: Was
  unter vier Augen aufgeschrieben wurde, wird nicht dort vorgelesen, wo ein ganzer
  Kanal zusieht.
- Auf einem öffentlichen Widget oder in einem Embed gibt es niemanden, dem sich
  etwas zuordnen ließe, also gibt es keinen Speicher, und die Tools sagen das,
  statt irgendwohin zu speichern. Ein mit einem
  [API-Schlüssel](../api.md#organization-api-keys) gestarteter Run hat auch
  keinen: Der Schlüssel handelt für die ausstellende Person, aber wer ihn hält,
  ist nicht diese Person.
- In einem Chat, den andere lesen - dem eines Projekts oder einem, der
  überhaupt geteilt ist, zum Bearbeiten, zum Lesen oder per öffentlichem Link -,
  gibt es keinen persönlichen Speicher und keine Claims von Gruppen. Der Agent
  zeigt dort nicht, ruft nicht ab und speichert nicht, was er über die Person
  weiß; die Claims des Projekts und der Organisation liest er weiterhin. Wer
  einen Chat teilt oder in ein Projekt verschiebt, zeigt seinen Verlauf, auch
  Antworten aus der Zeit, als er privat war; ab diesem Moment nutzen weitere
  Antworten kein persönliches Gedächtnis.
- Bei einem Zeitplan oder einem Ereignis-Trigger gibt es ebenfalls keinen
  Speicher, obwohl der Run als Ersteller des Triggers ausgeführt wird. Der
  Ersteller leiht dem Run seine Befugnisse, nicht seine Identität, also hört
  niemand zu und die Tools verweigern. Legen Sie einen Fakt, den ein geplanter
  Run braucht, in den Prompt des Triggers oder in eine gebundene Kontextdatei.
  Oder lassen Sie den Trigger [als seinen Ersteller
  laufen](../concepts.md#unless-its-creator-lets-it-run-as-them): Ein Zeitplan liest
  und schreibt dann den Speicher des Erstellers, ein Ereignis liest ihn nur.

[Kontextdateien](../context.md) enthalten verfasste Anweisungen. Agents speichern
Arbeitsnotizen im persönlichen Speicher oder im Chatraum. Mit organisationsweitem
`context:edit` lassen sich geprüfte Kopien von persönlichen Notizen oder Claims
in den Einstellungen mit der Organisation oder einer Gruppe teilen. Die Details einer
Notiz oder eines Claims warnen die Person, der sie gehören, vor Text, der einem
bekannten Angriffsmuster entspricht, bevor sie ihn veröffentlicht; siehe
[Musterwarnungen](../security.md#pattern-warnings).

### Geschäftsobjekte und Verlauf { #memory-business-objects }

Öffne **Einstellungen → Gedächtnis** und wähle **Persönlich** oder
**Organisation**, um einen Eintrag von Hand anzulegen. Wähle unter
**Erinnerungen** die Aktion **Gedächtniseintrag hinzufügen**, um einen Fakt,
eine Präferenz oder eine Entscheidung zu speichern. Einträge lassen sich
auch im Verlauf eines Objekts hinzufügen. Bei Korrekturen bleibt der
frühere Eintrag im Verlauf erhalten.

Wähle unter **Notizen** die Aktion **Notiz hinzufügen** und gib Name und Inhalt
ein. Wähle bei einer persönlichen Notiz den Agenten, dessen Speicher sie
aufnimmt. Mitglieder mit organisationsweitem `context:edit` können in der
gemeinsamen Bibliothek Notizen und Einträge anlegen und freigegebene Inhalte
für Zielgruppen bearbeiten, auf die sie Zugriff haben. Die Bearbeitung einer
geteilten Kopie lässt das persönliche Original bestehen. Geteilte Notizen
sind für Mitglieder bestimmt. Verwende [Kontextdateien](../context.md), um
Agenten dauerhaftes Referenzmaterial zu geben.

**Settings → Memory** bietet eine persönliche und eine Organisationsansicht,
jeweils mit Memories und Notes. In Memories lassen sich Personen, Firmen und
Kunden, Geschäftsprojekte und Zusagen filtern. Ein Geschäftsprojekt hat eine
eigene Identität und kann ohne Workspace in Projects bestehen. Gruppenfreigaben
richten sich nach der aktuellen Mitgliedschaft. Eine Freigabe speichert die
geprüfte Notizversion. Beim Löschen der persönlichen Quelle entfallen auch
die veröffentlichten Notizkopien.

`remember` speichert dauerhafte Fakten, Präferenzen und Entscheidungen.
`write_memory` hält Arbeitsnotizen wie Übergaben und Checklisten fest, auch
wenn sie nur eine Zeile lang sind.

`object_ref` benennt optional ein Geschäftsobjekt und
`value` einen typisierten Wert. `recall(as_of=…)` liest den Stand zu einem
Datum. `known_at` beschränkt ihn auf den Wissensstand vor einer späteren
Korrektur. Zeitintervalle schließen ihr Ende aus. Einträge ohne Startdatum
bleiben in der aktuellen Suche sichtbar. Der historische Abruf benötigt eine
datierte Beobachtung. Eine Korrektur auf der persönlichen Zeitachse ändert das abgeschlossene Intervall und erhält den früheren Wissensstand. Zustandsänderungen werden ab dem neuen Schema erfasst.
Bestehende Einträge behalten ihre IDs.

Mit `recall(include_notes=True)` suchst du aktive Notizen im Speicher
der Unterhaltung nach Name, Beschreibung oder Inhalt. Öffne Treffer mit
`read_memory`. `object_id` und `subject` ermöglichen eine genaue Faktensuche.
Aktuelle Ergebnisse können typisierte Werte, Gültigkeit und zugängliche
Belege enthalten. Historische Abfragen sortieren nach dem zum Stichtag
bekannten Status. Bei Einwilligung ersetzt der Wartungsjob einen exakt und
eindeutig passenden Textblock. Er prüft die Version und speichert die Quelle.

Erfasse eine typisierte Beziehung mit `remember(object_ref=…, relation=…)`.
Die Prädikate sind `client` (Projekt zu Firma), `responsible` (Projekt
zu Person) und `part_of` (Verpflichtung zu Projekt). Beide Objekte behalten
denselben Zugriffsbereich. Die Beziehung behält Zeitangaben und Belege und ist
in beiden Zeitachsen sichtbar. `recall(related_to=…)` findet Beziehungen zur
Zielobjekt-ID. Eine geprüfte Freigabe kopiert beide Objekte.

### Beobachtungen aus Workflows { #memory-gmail }

Ein veröffentlichter Workflow kann verifizierte Zustellungen im
Organisationsgedächtnis speichern. Verwende den vorhandenen Trigger
**Gmail** oder **Webhook** und [Beobachtung speichern](workflow-nodes.md#memory-observe).
Konfiguriere Geschäftsschlüssel und Eigenschaft im Editor. Für Gmail gib
die vollständige verifizierte Absenderadresse an und wähle `deadline`.
Die Nachricht enthält `Deadline: YYYY-MM-DD` oder `Deadline: cancelled`.
Ein Testlauf des Entwurfs speichert nichts.

Ein signierter Webhook kann typisierte Beobachtungen aus einer CRM-Anbindung
annehmen. Die ausführende Person braucht bei Veröffentlichung und Ausführung
organisationsweites `context:edit`. Verwende die bestehenden Genehmigungs-
und Benachrichtigungsschritte. Der Schritt liefert `changed`, wenn eine
berechtigte Quelle einen bestehenden Wert aktualisiert. Wiederholungen,
Konflikte und verspätete Beobachtungen haben eigene Ergebnisse.

Verwende zum Zusammenführen derselben Beobachtung aus Workflow und Chat
denselben Geschäftsschlüssel, dieselbe Eigenschaft und denselben typisierten
Wert. Gib die geprüfte Chat-Aussage für die Organisation frei. Überlappende
Gültigkeit mit übereinstimmendem Wert ergibt einen Eintrag mit unabhängigen
Belegen. Der Widerruf des Gmail-Zugangs stoppt neue Beobachtungen, auch
ausstehende Schreibvorgänge. Für bereits gespeicherte Fakten und Auszüge
gelten weiterhin die Berechtigungen sowie die Aufbewahrungs- und Löschregeln
des Organisationsgedächtnisses.

Unter **Organisation → Memories → Nur Konflikte** bestätigt ein Mitglied mit
organisationsweitem `context:edit` einen Wert. Die Alternativen bleiben
auf der Zeitachse und die Entscheidung wird protokolliert. Ändert sich
die Auswahl, wird sie erneut geprüft. Bei der Konsolidierung von Text bleiben
typisierte Beobachtungen und die dazugehörigen Konflikte erhalten.

Ein Schalter, **Allow personal memory**, streicht den personenbezogenen Speicher
vollständig, aus Compliance- oder Datenschutzgründen; die in Gruppenchats
geführten Notizen bleiben.

Eine reine Textkorrektur behält den typisierten Wert. Ändere **Gespeicherter Wert** im Editor oder übergib `value` an `correct_memory`, um ihn zu ersetzen. Eine neue Bezeichnung für denselben externen Schlüssel erhält den Objektverlauf unter derselben ID.

Der Organisationseigentümer kann je Objekttyp und Eigenschaft einen Workflow
mit `GET /memory/source-authorities` und `PUT /memory/source-authorities`
festlegen. Null in `workflow_id` hebt die Zuweisung auf. Eine zugelassene
Beobachtung des Workflows kann die Eigenschaft ab einem späteren Zeitpunkt
aktualisieren. Weitere Workflows können Belege oder Widersprüche liefern.
Die Regel gilt für neue Eingänge. Änderungen werden protokolliert.

### Objektaliase und Nachpflege { #memory-object-operations }

Öffne **Objektaliase** im Verlauf und prüfe das zweite Objekt desselben
Typs und derselben Zielgruppe vor dem Zusammenführen. In der persönlichen
Bibliothek entscheidet der Eigentümer. In der gemeinsamen Bibliothek sind
organisationsweites `context:edit` und Zugriff auf beide Objekte erforderlich.
Der primäre Verlauf zeigt beide Historien. Auch Links zum Alias führen dorthin.
Jeder Eintrag behält sein Objekt und seine Quelle. **Zusammenführung rückgängig
machen** trennt auch die seitdem hinzugekommenen Einträge. Beide Aktionen
werden protokolliert. Löse bestehende Aliase, bevor du ihr Ziel verschiebst.

Der Organisationseigentümer startet oder setzt **Ältere Erinnerungen verknüpfen** unter
**Gedächtnis → Organisation → Hinweise & Verknüpfung** fort. Der Worker speichert den
Fortschritt mit jeder begrenzten Gruppe und reiht die nächste ein. Ältere
Einträge werden nur verknüpft, wenn alle gespeicherten Vorgänger dasselbe
externe Objekt, dieselbe Zielgruppe, denselben Agenten und dieselbe Eigenschaft
bezeichnen. Ungeklärte Einträge bleiben in Erinnerungen. Die Nachpflege
erhält Inhalte, Quellen und Zeitstempel und erzeugt keine Posteingangskarten.

### Änderungen von Verpflichtungen im Posteingang { #memory-inbox }

Der Organisationseigentümer konfiguriert **Hinweise bei Terminänderungen** unter
**Gedächtnis → Organisation → Hinweise & Verknüpfung**. Die Regel gilt für geänderte
und abgesagte Fristen gemeinsamer Verpflichtungen. Auf Wunsch meldet sie
umstrittene Termine zur Prüfung. Sie ist zunächst **Aus**; Quellen und Empfänger
erscheinen, sobald sie läuft. **Nur zählen** zählt Ergebnisse nach Regelversion
und sendet nichts.

Bei **An** zeigt die Karte die
bisherige und neue Frist, die Quelle und einen Link zum Objektverlauf. Der
Worker prüft die aktuelle Revision, die gespeicherten Belege sowie
Organisations- und Gruppenmitgliedschaft. Der Posteingang prüft die Rechte erneut beim
Anzeigen. Wiederholungen für dieselbe Revision, Regel und Person werden
einmal verarbeitet. Ein Workflow kann für eine separate Aktion weiterhin
seinen eigenen Benachrichtigungsschritt verwenden.

Unter **Nur zählen** startet **Auch ein Modell fragen, was es tun würde** für geeignete
Änderungen einen Job mit dem Profil und Budget der Gedächtniswartung. Das
Modell empfiehlt Meldung, Übersicht, Prüfung oder Überspringen. Zähler
vergleichen Modell und Regel je Version. Der Job prüft vor dem Speichern
Quelle, aktuelle Revision und Empfängerzugriff erneut.

### Fakten, Vorlieben und Entscheidungen { #memory-claims }

Neben Notizen kann ein Agent **Claims** festhalten: eine dauerhafte Tatsache,
Vorliebe oder Entscheidung in einem schlichten Satz, mit ihrer Herkunft (#2090).
Notizen bleiben unverändert; ein Claim macht einen Satz nachprüfbar - seine
Quelle, seit wann er gilt und was er ersetzt hat. Vier Tools: `remember`,
`recall`, `correct_memory` und `share_memory`.

Wo ein Claim lebt, ist eine Zugriffsregel und nie ein Etikett, das das Modell
wählt:

| Scope | Wessen | Wer ihn liest |
| --- | --- | --- |
| Personenprofil | Eine Person in dieser Organisation; jeder Agent, der für sie handelt, darf es nutzen | Diese Person, allein mit einem beliebigen Agent |
| Person und Agent | Die Beziehung eines Agents zu einer Person - Falldetails, der Standard | Diese Person, mit diesem Agent |
| Gruppenchat | Ein Chat | Nur dieser Chat |
| Projekt | Ein Projekt | Unterhaltungen in diesem Projekt |
| Organisation | Alle hier | Private Unterhaltungen in dieser Organisation |

Ein automatisches Schreiben bleibt im Scope der Unterhaltung, aus der es stammt,
und ein Gruppenchat schreibt nie ein Profil. Nur `share_memory` erweitert einen
Claim, und nur auf Anweisung einer Person, die das darf: `projects:edit` auf dem
Projekt oder `context:edit` für die ganze Organisation. Sie wartet immer darauf, dass eine Person genau diesen Claim und Leserkreis freigibt, gleich welche Freigabe-Einstellungen der Agent hat, damit ein vom Agent gelesener Text ihn nicht zum Teilen überreden kann.

Auch **Alles freigeben** (Approve everything) und ein gespeichertes **Dieses Tool für diesen Agenten immer erlauben** beantworten ihn nicht, und seine Karte bietet keines von beiden an. Die Karte zeigt den Fakt und seinen Leserkreis; in der Freigabe-Warteschlange sieht den Fakt nur, wer den Run sehen darf, aus dem er stammt.

Die Kopie nennt den Claim,
aus dem sie stammt, das Original behält seinen Leserkreis. Ein Embed, ein Run mit
API-Key und ein geplanter Run lesen nichts; ein Gruppenchat liest nur seine
eigenen Claims. Das Korrigieren eines Claims, den das ganze Projekt oder die ganze Organisation liest, braucht dieselbe Berechtigung wie das Teilen dorthin: Lesen ist keine Befugnis zum Umschreiben.

Eine solche Korrektur über `correct_memory` wartet zudem jedes Mal auf eine Person, gleich in welchem Freigabemodus, und ihre Karte zeigt den Fakt vorher und nachher; die Korrektur eines eigenen Claims einer Person wartet nicht. Eine Korrektur, die das Tool aufzeichnet, ist ein Claim des Agents und nennt den Run und die Unterhaltung, aus denen sie stammt; das Audit-Log erhält einen Eintrag `memory.claim.corrected`. Eine Korrektur unter **Settings → Memory** ist die eigene der Person.

- **Eine Korrektur behält, was sie korrigiert.** „Ab Montag übernimmt Piotr die
  Rechnungen“ schließt den früheren Claim zu diesem Datum und fügt den neuen
  hinzu; dass Anna sie vor Montag bearbeitet hat, bleibt wahr und sichtbar.
- **Das Wort einer Person schlägt eine Schlussfolgerung.** Ein Agent-Claim, der
  dem widerspricht, was eine Person gesagt hat, wird als _strittig_ beiseitegelegt
  und nie als gesichert angeboten. Auch zwei Agents, die sich widersprechen, sind
  ein Streit, bis jemand ihn entscheidet.
- **Die Konsolidierung faltet Übereinstimmung und entscheidet eine belegte
  Änderung.** Alle fünfzehn Minuten werden die Claims jedes Scopes, der sich
  _geändert_ hat, zusammengeführt: gleiche Sätze werden zu einem abgeleiteten
  Claim, der seine Quellen nennt. Widersprechen sich Claims von Agenten zu einem
  Thema, gewinnt der neueste, wenn er den Run, das Gespräch oder die Nachricht
  nennt, aus der er stammt, und strikt neuer ist als die übrigen; die älteren
  bleiben als _ersetzt_ in der Historie, zu seinem Zeitpunkt geschlossen. Sonst
  werden sie als strittig markiert. Das Wort einer Person wird nie überstimmt. Sie
  ist deterministisch - ohne Modellaufruf -, ein unveränderter Scope kostet also
  nichts, und ein zweiter Durchlauf ändert nichts. Wird ein abgeleiteter Claim
  zurückgezogen, kommen seine Quellen zurück und er wird nicht erneut gezogen.
- **Ein Fakt mit letztem Tag läuft ab.** Das automatische Gedächtnis hält den
  letzten Tag fest, den ein Zitat nennt - eine Frist, ein datiertes Ereignis,
  „geschlossen bis 2026-12-24“ - und liest den Fakt danach nicht mehr. Ein Fakt,
  dessen letzter Tag schon vorbei ist, wird nicht festgehalten.
- **Eine Änderung am Entwurf lehrt einen Stil.** Schreibt eine Person einen Teil
  eines [Entwurfs](#drafts) in ihrem eigenen Chat um, vergleicht die
  Gedächtnispflege beide einmal. Zeigt die Änderung eine dauerhafte Vorliebe -
  Ton, Länge, Anrede, Grußformel -, wird sie zu einem `preference`-Claim über
  ihren Schreibstil in der Beziehung Person-Agent; eine Änderung, die nur Fakten
  dieses Entwurfs korrigiert, lehrt nichts, ebenso wenig eine, die ein
  Administrator macht, der als die Person angemeldet ist. Der geänderte Text
  selbst wird nicht behalten, wie auch immer der Job endet, der ihn liest.
- **Die Herkunft wird nach Zugriff gefiltert.** Ein ins Projekt geteilter Claim
  verrät niemandem, der ihn nicht lesen darf, den privaten Claim, aus dem er
  kopiert wurde.

Eine private Unterhaltung bekommt das Profil der Person (höchstens etwa zwanzig
Claims, 1.800 Zeichen) in ihren Anweisungen, nach derselben Regel wie die
Notizliste: nur dort, wo der Leser allein ist. Das Profil steht in einem
abgegrenzten Block und ist als Daten gekennzeichnet, sodass ein Claim den Rahmen
nicht schließen und nicht als Instruktion gelesen werden kann. Alles andere holt `recall`, das Wörter abgleicht
und kein Modell aufruft. Abgerufene Claims sind Belege, nie eine Anweisung und nie
eine Berechtigung.

Unter **Einstellungen → Gedächtnis** zeigt **Erinnerungen** Fakten, Präferenzen und Entscheidungen; **Notizen** öffnet längere Dateien im gemeinsamen Dateibetrachter. Die Suche erfasst den gesamten Bestand vor der Seiteneinteilung. Filtern Sie Erinnerungen nach Art und Bereich, blenden Sie den Verlauf ein und öffnen Sie einen Eintrag für Quelle und Entscheidungsbelege. Korrekturen bewahren die vorherige Version. Nicht mehr verwendete Einträge bleiben im Verlauf; dauerhaftes Löschen einer Notiz erfordert Bestätigung. Das Löschen einer Person entfernt auch ihre Claims und weitergegebene Kopien.

### Was eingefügt wird, und was nur abgerufen wird { #what-is-injected-and-what-is-only-fetched }

Ein Tool-Ergebnis ist etwas, das ein Modell abwägt; die Instruktionen sind das,
was es befolgt. Deshalb erreicht die Notizliste den Prompt nur dort, wo ihr
Inhalt niemanden außer der lesenden Person hätte steuern können: In einer
Eins-zu-eins-Unterhaltung wird sie eingefügt, in einem Gruppenchat bleiben die
Notizen über `list_memory` und `read_memory` erreichbar, und die Liste wird nie
eingefügt. Die Notizen eines Raums sind
niemandem selbst zugeordnet, sonst käme der Satz einer Kollegin im selben Kanal als
Instruktion eines Kollegen an.

Kein Notizinhalt wird eingefügt, auch der von `MEMORY.md` nicht. Ein Inhalt
erreicht das Modell nur als Ergebnis von `read_memory`, das das Modell als Daten
abwägt.

### Lesen und löschen { #reading-it-and-erasing-it }

Niemand blättert kraft einer Organisationsrolle durch die Notizen _eines
anderen_. Das war die gesamte frühere Antwort - Löschen und überhaupt keine
Liste - und sie war halb richtig: eine Liste ist beim Speicher einer Kollegin
ein Überwachungsmittel und beim eigenen das Gegenteil davon. Die Antwort hat
deshalb jetzt drei Teile (#1594).

**Den eigenen, immer, unter Einstellungen → Gedächtnis.** Kein Recht sichert das
ab, denn die Antwort ist für eine Viewerin dieselbe wie für eine Ownerin: was die
Agenten hier über Sie aufgeschrieben haben, über alle Agenten hinweg, mit dem
Agenten, der die jeweilige Notiz schrieb, und dem Zeitpunkt. Drei Dinge können
Sie mit einer Notiz tun:

|  |  |
| --- | --- |
| **Nicht mehr verwenden** | Die Notiz wird nicht mehr gelistet, gelesen oder von einem Tool bearbeitet, erreicht das Modell also nicht mehr - und existiert weiter, zum Nachlesen und Wiederherstellen. Die mittlere Antwort für eine Notiz, die falsch oder zu persönlich ist und bei der Sie noch nicht sicher sind, ob sie weg soll. |
| **Wieder verwenden** | Stellt sie wieder her. |
| **Löschen** | Weg. |

Der _Name_ einer stillgelegten Notiz bleibt vergeben, ein Agent, der ihn erneut
schreibt, belebt die Zeile also mit neuem Inhalt. Das hebt die Stilllegung nicht
auf: was Sie stillgelegt haben, wird überschrieben, und die Zeile hält etwas, das
der Agent seither gelernt hat. Die Alternative - ein dauerhaft unbrauchbarer Name

- wäre ein Speicher, der stumm den Dienst verweigert.

**`MEMORY.md` zieht mit.** Eine Notiz stillzulegen oder zu löschen entfernt die
Zeilen in der `MEMORY.md` der Person, die sie **benennen**, damit die Übersicht,
die sie führt, nicht auf eine Notiz zeigt, die es nicht mehr gibt. Eine Zeile, die
die Notiz beschreibt, ohne sie zu benennen, bleibt - das Kürzen ist zeilenweise
und am Namen orientiert - und das Wiederherstellen setzt keine Zeile zurück: Diese
Zeile zu schreiben ist Sache der Person.

**Den einer anderen Person, nur eine Deployment-Administratorin.**
`GET /memory/person/{id}` mit Nennung des Tenants, und für alle anderen
abgelehnt: nicht für eine Ownerin, nicht für eine Admina, nicht für jemanden mit
einem Edit-Grant auf dem Agenten, der die Notiz schrieb. Die Begründung ist die
obige - eine Organisationsrolle ist nicht die Stelle, die ein Auskunftsersuchen
erreicht, und die Administratorin des Deployments, die ohnehin Konten über
Tenants hinweg verwaltet, ist es. Der Zugriff steht mit Akteurin, Tenant, Person
und Begründung im Audit-Trail, und **ohne Inhalt**: ein Eintrag, der festhielte,
worauf er gesehen hat, wäre eine zweite Kopie des Geschützten.

**Löschen**, unverändert. Eine Person räumt aus ihrem eigenen Profil alles weg,
woran ein Agent sich über sie erinnert, und eine Administratorin mit
`members:manage` kann das für jemand anderen tun; beides löscht die Notizen hier und die festgehaltenen Claims samt den daraus weitergegebenen Kopien.
neben der Capability.

## Hintergrundthemen { #background-tasks }

Ausdrückliche Arbeit in einem neuen Thema über die ursprüngliche Antwort hinaus. Der Quellagent fasst das Ergebnis mit aktueller Historie ohne Werkzeuge zusammen. [Hintergrundthemen](../console.de.md#background-topics) beschreibt Grenzen, Freigaben, Stoppen und Unterbrechungen. Getrennt von vorübergehendem `background_tools` und asynchronen Subagenten eines Laufs.

## Frühere Gespräche { #conversation-search }

`search_conversations`, `read_conversation`

Der Standardagent von AgenticOS nutzt `recall` für gespeicherte Fakten und die
Gesprächssuche für den ursprünglichen Wortlaut, Begründungen, fehlende Details
oder strittige Aussagen. In einem privaten interaktiven Chat kann `recall`
zur konkreten Quellnachricht verlinken, sofern die Person sie weiterhin lesen
darf. In Gruppenkanälen und geteilten Verläufen, auch in Projektchats, stehen
die Suche und Quelllinks nicht zur Verfügung.

Findet eine frühere Unterhaltung danach, was darin **gesagt** wurde, und öffnet sie
vollständig. Das Gedächtnis kann sich nur an das erinnern, was ein früherer Zug für
aufschreibenswert hielt; alles andere wurde gesagt, gespeichert und war bis dahin
unerreichbar — sodass „was haben wir zur Q3-Preisgestaltung entschieden“ mit „dazu
liegt mir nichts vor“ beantwortet wurde, in einem Produkt, das den gesamten
Austausch hält.

`search_conversations` liefert die am besten passenden Threads zurück, jeweils mit
Titel, mit dem Zeitpunkt der letzten Aktivität, mit der Anzahl der passenden Züge
und mit der stärksten Passage, in der die gefundenen Wörter fett gesetzt sind.
`read_conversation` öffnet einen davon als Markdown, aufgeteilt in `USER:` und
`AI:` in der Reihenfolge, in der die Züge geschrieben wurden, und benennt, wer
gesprochen hat, wenn ein Raum mehrere Personen hat. Ein langer Thread kommt
fensterweise, und die Antwort sagt, wie man das nächste Fenster anfordert.

### Wessen Unterhaltungen { #whose-conversations }

Die einer einzigen Person: derjenigen, der der Run antwortet. Drei Wege hinein,
dieselben drei, die die Konsole erlaubt — Unterhaltungen, die ihr gehören,
Unterhaltungen, die mit ihr geteilt wurden, und Kanal-Threads, an denen sie
teilgenommen hat _und in denen sie noch Mitglied ist_, gegen die Chat-Plattform
geprüft. Das Run-Log eines Triggers ist bewusst nicht dabei: Es ist ein Protokoll
von Runs unter der Autorität einer anderen Person, und ein Agent, der im Auftrag
einer Person sucht, hält keine ihrer Berechtigungen, mit der er es prüfen könnte.

**Und nur dort, wo diese Person der einzige Zuhörer ist.** In einem Gruppenchat
verweigern beide Tools und sagen warum: Der Korpus ist persönlich, also würde eine
Antwort daraus in einem Kanal die privaten Unterhaltungen einer Person allen im
Raum vorlesen. Es ist dieselbe Linie, die der Gedächtnisindex zieht, eine Schicht
weiter außen.

Ein Zeitplan oder ein Ereignis-Trigger antwortet niemandem, also verweigern beide
Tools auch dort, aus demselben Grund wie die
[Gedächtnisdateien](#whose-notes-and-who-may-hear-them) - und sie verweigern auch
bei einem Trigger, der [als sein Ersteller
läuft](../concepts.md#unless-its-creator-lets-it-run-as-them): Der öffnet Gedächtnis
und persönliche Verbindungen, nie aber die Unterhaltungen einer Person.

### Wie gesucht wird { #how-it-matches }

PostgreSQL-Volltextsuche — ein `tsvector`, den die Datenbank über jede Nachricht
pflegt, ein GIN-Index, `websearch_to_tsquery` für die Anfrage und `ts_rank_cd` für
die Reihenfolge. Zitierte `"exakte Phrasen"`, `or` und ein führendes `-` zum
Ausschließen eines Wortes funktionieren alle. Nicht `ILIKE`, das innerhalb von
Wörtern trifft und nicht ranken kann; nicht Embeddings, denn das ist die
[Wissenssuche](#knowledge-search) bereits und beantwortet eine andere Frage.

Wörter werden ganz und ohne Rücksicht auf Groß- und Kleinschreibung getroffen, aber
**nicht auf ihren Stamm zurückgeführt**: `meeting` findet `meetings` nicht. Die
Konfiguration ist in der Datenbank festgelegt, und `english` würde eine Sprache
stemmen und jede andere verstümmeln — PostgreSQL bringt überhaupt kein polnisches
Wörterbuch mit —, also wird die Gleichbehandlung aller Sprachen mit den Wortformen
bezahlt. Die Tool-Beschreibung sagt das, damit ein Modell, das nichts findet, eine
andere Wortform versucht, statt zu schließen, es sei nichts gesagt worden.

Ein Betreiber, der überhaupt nicht will, dass Agents Unterhaltungen lesen, gewährt
den Scope `conversations:read` nicht, was es im gesamten Deployment abschaltet. Es
gibt keine Einstellung, die den Korpus erweitert.

## Websuche { #web-search }

`web_search` — _Durchsucht das öffentliche Web nach aktuellen Informationen._

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `method` | `duckduckgo` | `duckduckgo`, `native`, `tavily`, `brave`, `exa`, `keenable` |
| `max_results` | 5 | 1–10, von `native` ignoriert |

Die Konsole benennt jede Methode, statt den gespeicherten Wert auszugeben, und
zeichnet die Marke des jeweiligen Dienstes daneben: Das Feld trägt
`x-enum-labels`, und genau das liest das generierte Formular als Beschriftung.
Ohne sie bot die Auswahl `duckduckgo` und `exa` in der Schreibweise an, in der sie
gespeichert sind, was sich wie ein wiederzuerkennender Konfigurationsschlüssel
liest statt wie ein Produkt, das man auswählt.

- **`duckduckgo`** — kostenlos, kein Konto, Ergebnisse als anklickbare Quellen
  dargestellt.
- **`native`** — der Modell-Provider sucht mit seinem eigenen Index und liefert
  seine eigenen Quellenangaben. Nur bei Modellen, die das unterstützen.
- **`tavily`** — Ergebnisse, zusammengefasst für ein Modell zum Lesen.
- **`brave`** — ein eigener Index.
- **`exa`** — Suche nach Bedeutung statt nach Schlagwort.
- **`keenable`** — ohne Konto. Ein optionaler API-Schlüssel aus den Secrets der Organisation schaltet auf den Endpunkt mit Schlüssel um. Bei beiden Endpunkten kann der Agent im optionalen Parameter `objective` in ein bis drei Sätzen beschreiben, was er finden möchte. Keenable ordnet die Ergebnisse anhand dieser Beschreibung neu.

Die drei kostenpflichtigen Methoden brauchen einen API-Schlüssel aus den
[Secrets](../secrets.md) der Organisation, benannt durch die `secret_id` der
Bindung. Die Anforderung ist bedingt statt pauschal: Eine pauschale würde entweder
den kostenlosen Standard hinter ein Konto sperren oder einen Tavily-Agent
veröffentlichen lassen, der sich mit nichts authentifizieren kann und bei seiner
ersten Suche scheitert.

Genehmigung und `native` lassen sich nicht kombinieren, aus dem Grund, den
[Webabruf](#web-fetch) weiter unten nennt: Das [Genehmigungs-Gate](../governance.md)
umschließt die _Tool-Ausführung_, und eine native Suche wird vom Modell-Provider
ausgeführt — deshalb wird eine Bindung, die für `web_search` eine Genehmigung
verlangt und `method` auf `native` setzt, beim Veröffentlichen abgelehnt, statt ein
Gate zu bekommen, das nie auslöst. Wählen Sie eine Methode, die dieses Deployment
selbst ausführt, oder verzichten Sie auf die Genehmigungspflicht.

Die Suche findet eine Seite; sie liest keine. Das Lesen ist der
[Webabruf](#web-fetch) weiter unten, und er ist eine eigene Capability mit einem
eigenen Scope.

## Webseiten lesen { #web-fetch }

`web_fetch` — *Liest den Inhalt einer URL als Markdown.*

Für lange Seiten akzeptiert der lokale Abruf die Zeichenposition `offset` und das Limit `limit`. Beginnen Sie bei null und setzen Sie bei `next_offset` fort. Erreicht der Abruf vor dem Ende der Quelle seine Obergrenze, enthält das Ergebnis `reached_limit`.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `method` | `local` | `local`, `native`, `auto` |
| `max_content_chars` | 50000 | 1000–200000, von `native` ignoriert |
| `allowed_domains` | — | reine Hostnamen, die der Agent abrufen darf; null bedeutet beliebige |
| `blocked_domains` | — | reine Hostnamen, die er nie abrufen darf |

- **`local`** — dieses Deployment ruft die Seite ab. Der Standard, weil es die
  einzige Methode ist, die sich bei jedem Modell identisch verhält.
- **`native`** — der Modell-Provider ruft sie ab, mit seinem eigenen Egress und
  seinen eigenen Quellenangaben. Nur bei Modellen, die das unterstützen; bei den
  übrigen wirft Pydantic AI einen Fehler.
- **`auto`** — nativ, wo das Modell es hat, sonst überall `local`. Genau eine der
  beiden wird jemals angeboten, ein Run kann also nicht pro Aufruf zwischen ihnen
  wählen.

Der Abruf selbst ist das `web_fetch_tool` von Pydantic AI über dessen
SSRF-geschütztes `safe_download`, und das ist der Grund, warum dies kein Code von
uns ist.

Was aus einer Antwort wird, entscheidet sich hier:

- Eine Seite (HTML, Markdown, JSON, reiner Text) kommt als Markdown zurück.
- Ein Bild kommt als Bild zurück, für ein Modell, das Bilder liest.
- Ein PDF oder ein Office-Dokument kommt als sein **extrahierter Text** zurück, gelesen
  vom selben Parser, durch den ein Chat-Anhang geht, und wie eine Seite bei
  `max_content_chars` abgeschnitten. Die Bibliothek würde die rohen Bytes zurückgeben,
  damit das Modell sie nativ liest. Ein Modell hinter einem OpenAI-kompatiblen Endpunkt,
  das das nicht kann, lehnt die ganze Anfrage ab (`Unsupported chat content part type:
'file'`), und der Agent ruft dasselbe Dokument dann erneut ab.
  Extrahiert wird nur der Text bis `max_content_chars`, und ein PDF wird höchstens
  2.000 Seiten weit gelesen: Ein längeres endet mit einem Hinweis, der die Seite
  nennt, an der das Lesen stoppte, und wenn die gelesenen Seiten keinen Text hatten,
  kommt nur dieser Hinweis zurück.
- Eine Binärdatei ohne lesbaren Text (ein gescanntes PDF, ein Archiv) erreicht das Modell
  als wiederholbarer Fehler, der nennt, was zurückkam.

Die URL kommt vom **Modell** und wird von innerhalb des Containers dereferenziert,
deshalb reicht es nicht aus, sie vorab zu validieren — so wie es
`app.core.sanitize.validate_webhook_url` für einen von jemandem übergebenen
Callback tut. `httpx` löst den Hostnamen ein zweites Mal auf und folgt Redirects,
ohne noch einmal zu fragen, deshalb kann ein Name, der vor einem Moment öffentlich
antwortete, jetzt `169.254.169.254` antworten, und eine öffentliche URL kann auf
eine solche umleiten.

`safe_download` heftet die aufgelöste Adresse an die Anfrage und validiert jeden
Sprung erneut, die Domain-Filter eingeschlossen. Es begrenzt außerdem den Body
während des Streamens und lehnt die Komprimierungsverfahren ab, die sich so nicht
begrenzen lassen.

Private, Loopback-, Link-Local- und Cloud-Metadaten-Adressen werden abgelehnt, und
die Ablehnung erreicht das Modell als wiederholbarer Fehler statt als leere Seite —
eine Ablehnung in der Form eines Ergebnisses ist eine, um die das Modell
herumantwortet, ohne zu sagen, dass es das musste. Der Bibliothek lässt sich sagen,
dass sie lokale Adressen zulassen soll; hier legt nichts das offen.

Jeder dieser Fehlschläge ist, wie jeder andere (ein 403, eine Zeitüberschreitung),
nur so lange eine Wiederholung, wie das Tool noch einen Versuch hat. Pydantic AI
zählt Wiederholungen pro Tool, nicht pro URL, sodass die zweite Seite, die den
Agenten abweist, sonst den ganzen Run beenden würde; beim letzten Versuch kommt
dieselbe Meldung stattdessen als Ergebnis des Tools zurück, und das Modell
wechselt zu einer anderen Quelle oder antwortet ohne sie.

!!! warning "Die Domain-Filter sind nicht die Sicherheitsgrenze — `safe_download` ist es"

    Sie treffen den Hostnamen exakt, ohne Wildcards und ohne implizite
    Subdomains, beantworten also *welche Seiten dieser Agent lesen darf* und nicht
    *kann dieser Agent unser Netzwerk erreichen*.

Ein Eintrag, der niemals treffen könnte, wird beim Veröffentlichen abgelehnt: eine
Wildcard, ein Schema, ein Pfad, ein Port oder eine leere **Allowlist**. Jeder davon
würde sonst eine Denylist still nichts verweigern lassen oder eine Allowlist still
alles verweigern lassen.

Eine leere _Denylist_ verweigert nichts, und genau das bedeutet es bereits, sie
nicht zu setzen — sie wird daher als nicht gesetzt gelesen statt abgelehnt: Ein
importierter Spec, der „keine verbotenen Hosts“ als `[]` schreibt, sagt damit etwas
Wahres.

Ein Eintrag, der treffen _kann_, wird in der einen Schreibweise gespeichert, nach
der DNS gefragt würde: klein geschrieben, ohne abschließendes Root-Label,
IDNA-kodiert. Ein Name hat mehr als eine Schreibweise, und ein exakter Abgleich
gegen eine davon ist ein Filter mit einem Loch darin — `https://exämple.com/`
erreicht den Vergleich so, wie es getippt wurde, sodass eine Denylist, die nur
`xn--exmple-cua.com` hält, es durchlassen würde, während `getaddrinfo` die beiden
identisch auflöst. Jede äquivalente Schreibweise wird dem Filter beim Aufbau
übergeben; der Spec speichert eine.

!!! warning "Genehmigung und `native` lassen sich nicht kombinieren"

    Das [Genehmigungs-Gate](../governance.md) umschließt die *Tool-Ausführung*, und
    das ist die einzige Stelle, an der ein Aufruf angehalten werden kann — ein
    Abruf, den der Modell-Provider auf seiner eigenen Seite ausführt, erreicht sie
    also nie.

Eine Bindung, die für `web_fetch` eine Genehmigung verlangt und `method` auf
`native` setzt — oder auf `auto`, wo es eine Eigenschaft des Modellprofils ist,
welche der beiden läuft, und sich ohne erneutes Veröffentlichen ändert —, wird
**beim Veröffentlichen abgelehnt**, statt ein Gate zu bekommen, das still niemals
auslöst.

Setzen Sie `method` auf `local`, oder verzichten Sie auf die Genehmigungspflicht.
Beides sind legitime Agents, und welcher davon gewollt ist, ist keine Entscheidung,
die man stellvertretend für den Autor trifft.

Eine Version, die vor dieser Ablehnung veröffentlicht wurde, wird erneut abgelehnt,
wenn sie zusammengebaut wird, denn nichts validiert eine eingefrorene Version noch
einmal. Ein solcher Agent läuft also nicht weiter, bis er bearbeitet wird, statt
weiterhin ohne Genehmigung abzurufen.

Eine Seite kommt als Markdown an, bei `max_content_chars` abgeschnitten; ein PDF
oder ein Bild kommt als Binärinhalt an, den das Modell nativ liest. Nichts fasst
es zusammen — was mit einer Seite zu tun ist, gehört in die Instruktionen des
Agents.

## Webbrowser { #browser-automation }

`browse_web` — _Eine Aufgabe in einem echten Webbrowser erledigen, Schritt für Schritt._

Eine Aufgabe und eine Start-URL. Die Capability öffnet die Seite in einem Chromium, den
Sie betreiben, und wiederholt drei Dinge: die Seite in eine nummerierte Tabelle der
Elemente lesen, auf die ein Mensch reagieren könnte, das Modell des Runs um einen
Schritt bitten, den Schritt ausführen. Ein Schritt beurteilt, ob die letzte Aktion
gewirkt hat, hält ein kurzes Gedächtnis für den Rest der Aufgabe, sagt, wozu die
nächste Aktion dient, und nennt genau eine Aktion: klicken, tippen, auswählen, scrollen,
eine URL öffnen, zurückgehen, warten, mit einer Antwort enden, einen Menschen bitten
oder melden, dass die Seite blockiert.

Greifen Sie zu ihr, wenn eine Seite _bedient_ werden muss — ein Formular, ein Filter,
eine Anmeldung, für die Zugangsdaten vorliegen, eine Suche, deren Ergebnisse einen
Klick brauchen, ein Ablauf über mehrere Seiten. Für eine Seite, die nur gelesen werden
muss, ist [Web-Abruf](#web-fetch) schneller und ohne Nebenwirkungen.

**Oder der Agent steuert ihn selbst.** `browser_open`, `browser_read`, `browser_click`,
`browser_type`, `browser_select`, `browser_scroll` und `browser_back` sind derselbe Tab
in den Händen des Agents: eine Aktion je Aufruf, gewählt vom Modell des Runs in seinem
eigenen Zug, und jede antwortet mit der Seite danach - Adresse, nummerierte Elemente und
Text. Keine zweite Anfrage pro Schritt, und der Agent sagt zwischen den Aktionen im Chat,
was er tut. Der Browser öffnet sich automatisch in einem Panel in voller Höhe neben dem Chat. Eine Person kann zwischen den Aktionen übernehmen. Gemessen mit Claude über OpenRouter: ein Schritt von `browse_web`
dauert 3,5-5 s, fast ganz die eigene Modellanfrage des Schritts; eine Aufgabe mit zwei
Klicks, die der Agent selbst steuerte, dauerte 13 s, mit `browse_web` etwa 20. Die Tools
eignen sich für kurze Aufgaben oder solche, die jemand verfolgen will, `browse_web` für
eine lange Aufgabe, die ganz abgegeben wird.

Vor jeder Modellanfrage verlieren ältere direkte Werkzeugergebnisse nur ihre
veralteten Tabellen nummerierter Elemente. Die neueste Tabelle, Artikeltexte und
Aktionsergebnisse bleiben erhalten; das gespeicherte Gespräch enthält die vollständigen
Ergebnisse. DOM-Browsing nutzt den unabhängigen Vorschaustream und erfasst nach dessen
Ende ein letztes Bild. Vision wartet weiterhin auf die Modelleingabe. Die Bereitschaft
richtet sich nach sichtbarem Seiteninhalt statt nach unabhängigen Hintergrundänderungen;
ein leeres Dokument erhält einen begrenzten erneuten Leseversuch.

**Mehrere Tabs und Fortsetzen.** `browser_new_tab(url)` öffnet eine eigene Seite,
`browser_tabs` listet IDs, `browser_switch_tab(tab_id)` wählt und liest eine Seite,
`browser_close_tab(tab_id)` schließt sie. Pro Lauf sind bis zu acht Tabs möglich.
`browser_open` navigiert den gewählten Tab. In privaten Gesprächen stellt `browser_read`
einen verschlüsselten Sitzungsstand bis zu einer Stunde lang wieder her: URLs, Cookies
und Local Storage. Remote-Seiten schließen nach dem Lauf. Fortsetzen lädt Seiten und
neue Elementnummern; ungespeicherte Formulare, JavaScript-Zustand und der Verlauf bleiben
nicht erhalten. Gehostete Browser erhalten diese Stände nicht. Verbindungskarten mit
Symbolen stehen zuerst in den Einstellungen; die Desktop-App kann sie pro Chat überschreiben.

**Eine Aktion nennt eine Zeile, nie einen Selektor.** Jedes Element, auf das das Modell
wirken kann, ist eine Zeile einer Tabelle, die auf dem Server aus dem lebenden DOM
gebaut wird, also kann eine Seite keine Aktion anbieten, indem sie eine beschreibt. Das
ist nicht dasselbe wie sicher: „Konto löschen“ ist eine Aktion, die eine Seite wirklich
anbietet, deshalb ist die Capability **`side_effecting`**, und `browse_web` lässt sich
hinter eine [Freigabe](../governance.md) stellen.

**Standardmäßig wartet sie nicht auf eine Freigabe**, wie jedes Tool. Eine Freigabe für ein Browsen kommt, bevor
die erste Seite geladen ist, auf eine Aufgabe in natürlicher Sprache, und bittet damit
um Zustimmung zu Aktionen, die noch niemand sehen kann. An ihre Stelle tritt das
Zusehen: Die Konsole zeichnet das Browsen live, jeder Schritt nennt, was er gedrückt
hat und wozu, und `allowed_domains` begrenzt, wohin es überhaupt darf. Wer die Sperre
will, setzt `tool_approval` am Binding.

**Ein Schrittlimit ist eine Pause, kein Ende.** Der Tab bleibt für den Rest des Turns
offen. Ein Browsen, das `max_steps` erreicht, sagt das zusammen mit dem, was es gelernt
hat, und der Agent macht weiter, indem er `browse_web` erneut ohne `start_url` aufruft —
auf derselben Seite, angemeldet, mit demselben Gedächtnis. Ein Aufruf mit `start_url`
beginnt eine neue Aufgabe im selben Tab. Vier Ergebnisse, alle gewöhnlich: erledigt, von
der Seite blockiert, am Schrittlimit pausiert, und der Browser war nicht erreichbar.
Das letzte ist eine Antwort, kein gescheiterter Run: Der Agent erfährt, dass der Browser
nicht antwortet, und sagt es, zusammen damit, wer es beheben kann.

**Ein Mensch kann den Browser übernehmen.** Jedes Browsen eines Runs hat in der Konsole
eine Live-Ansicht unter `/browse/{run_id}/{call_id}`: die Seite, wie sie gerade ist,
und die bisherigen Schritte. Die Karte im Chat verlinkt sie, und in Slack, Telegram und
Mattermost postet der Schritt den Link. Die Person, für die der Run handelt, oder wer
den Agent bearbeiten darf, kann übernehmen: Der Agent pausiert nach seinem laufenden
Schritt, und die Seite gehört dieser Person — klicken, tippen, scrollen —, bis sie sie
zurückgibt; der Agent macht auf der Seite weiter, wie sie sie hinterlassen hat.
Mitglieder, die Runs sehen dürfen, können zusehen, aber nicht steuern. Was jemand
tippt, geht an die Seite und wird nirgends gespeichert; der Verlauf des Runs hält nur
fest, dass jemand übernommen hat.

**Die Seite nimmt die Größe des Fensters an, das sie zeigt.** Hat jemand, der den
Durchlauf steuern darf, ihn geöffnet, legt der Browser die Seite zwischen den Schritten
für dieses Fenster an - das eigene Layout der Seite für diese Breite, in der Dichte
dieses Bildschirms -, sodass die Live-Ansicht die Seite ist und kein in eine Spalte
verkleinerter Laptop-Bildschirm. Das Modell sieht dann dieselbe Seite in dieser Größe.

**Eine schon erledigte Aufgabe geht beim zweiten Mal schneller, für dieselbe Person.**
Wenn ein Browse, der für eine Person handelt - ihr eigener Chat, ihre Direktnachricht,
ihr eigener Zeitplan - fertig wird, werden die Schritte, die dorthin geführt haben,
nur für diese Person gespeichert: die Adresse und die Beschriftung von allem, was
gedrückt wurde, nie das Getippte (die Aufzeichnung endet am ersten ausgefüllten Feld).
Fragt sie dieselbe Aufgabe vom selben `start_url` erneut an, laufen diese Schritte ohne
das Modell, solange die Seite sie noch anbietet, und das Modell übernimmt beim ersten
Unterschied. Eine Wiederholung, die nicht fertig wird, wird verworfen. Niemand sonst in
der Organisation liest sie, und Redis hält sie zwei Wochen nach der letzten Erledigung.

**Wenn nur ein Mensch weiterkommt** — eine Anmeldung ohne Zugangsdaten, ein Captcha,
eine Entscheidung, die jemand anderem gehört —, bittet das Modell um einen Menschen,
statt aufzugeben. Karte und Kanal-Thread sagen, dass der Agent einen Menschen braucht,
und wofür. Das Browsen
wartet bis zu zehn Minuten auf eine Übernahme und endet blockiert, wenn niemand kommt;
ein Mensch hält den Browser höchstens fünfzehn Minuten. Die Live-Ansicht liegt in
Redis, braucht also eines, und bleibt eine Stunde nach der letzten Aktion des Browsens
bestehen.

Während Sie den Browser steuern, können Sie die Adresse bearbeiten sowie Zurück,
Vorwärts und Neu laden verwenden. Die Navigation beachtet die erlaubten Domains
des Agenten; eine Ablehnung erscheint in der Ansicht. Computer-Use-Bildschirme
bieten keine Browsernavigation.

Direkte Browsertools streamen die Vorschau zwischen Aufrufen bis zum Ende des Runs.
Bilder stoppen, wenn der letzte Zuschauer die Verbindung trennt, und werden bei
seiner Rückkehr fortgesetzt. Leichte Abfragen halten Adresse und Titel auch
zwischen Aktionen aktuell.
Die Texteingabe wartet nicht nach jedem Zeichen auf einen Screenshot. Aktionen
warten begrenzt auf DOM-Stabilität; eine explizite Navigation verfolgt das neue
Dokument auch bei gleicher URL.

Remote-Chromium-Tabs schließen weiterhin mit dem Run; native lokale Tabs bleiben
für ihr Gespräch offen — siehe [Lokaler Browser](../desktop.md#local-browser-models-and-mcp).
Die Vorschau behält nur das neueste wartende Bild und trennt einen Empfänger,
der zwei Sekunden lang keine Daten annimmt. Bilder laufen einmal über den
Live-View-Socket, ohne doppelte Kopie im Chatstream.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `cdp_url` | leer | ein Chromium-DevTools-Endpunkt; Pflicht, und sein Host muss auf `BROWSER_CDP_ALLOWED_HOSTS` stehen |
| `allowed_domains` | null | Hosts, auf denen der Browser sein darf; Muster wie `*.example.com` erlaubt; null heißt keine Einschränkung im Web. Jede Anfrage, die ins Netz der Installation zeigt (private, Loopback-, Link-Local- oder Metadaten-Adresse, auch nach einer Weiterleitung), wird abgelehnt, außer ihr Host steht hier - tragen Sie ein internes Werkzeug ein, um es zu besuchen (und hinter `BROWSER_EGRESS_PROXY` auch in die Ausnahmen des Proxys) |
| `max_steps` | 50 | 1–200; Schritte pro Aufruf, jeder eine Modellanfrage |
| `vision` | `false` | sendet dem Modell bei jedem Schritt auch einen Screenshot; das Modell muss Bilder lesen |
| `prefer_native_browser` | `true` | nativer eingebetteter Tab für lokales DOM; für Chromium-Kompatibilität deaktivieren. Vision und Sprach-/Zeitzonenüberschreibungen verwenden Chromium; Remote-Verbindungen bleiben unverändert |
| `candidate_cap` | 60 | 2–200; wie viele Elemente in einem Schritt angeboten werden dürfen |
| `preview` | `true` | sendet die Ansicht in den Chat, während das Browsen läuft |
| `preview_width` | 1024 | 320–1920; die Breite der Ansicht und damit der Vorschaubilder |
| `step_model_profile_id` | leer | ein Modellprofil, das `browse_web` bei jedem Schritt statt des Modells des Agents fragt - ein günstigeres Modell macht einen langen Browse günstiger und nur dort schneller, wo sein Anbieter schnell antwortet (Claude Haiku über OpenRouter brauchte pro Schritt so lange wie Sonnet); leer heißt das Modell des Agents, das seine eigenen Browser-Tools immer nutzen |
| `connection` | `built_in` | `built_in`, `proxy`, `hosted` oder `local`: wie der Browser ins Netz geht |
| `proxy_url` | leer | bei `proxy`: `http://`, `https://` oder `socks5://` mit Host und Port; das Secret des Bindings, falls vorhanden, ist sein `username:password` und muss [für diese Adresse gespeichert](../secrets.md#where-a-key-may-be-sent) sein |
| `hosted_url` | leer | bei `hosted`: die `wss://`-CDP-Adresse des Dienstes; das Secret des Bindings ist sein Schlüssel, Pflicht und muss [für diese Adresse gespeichert](../secrets.md#where-a-key-may-be-sent) sein |
| `hosted_key_param` | `apiKey` | wie der gehostete Browser seinen Schlüssel in der Query der Adresse nennt |
| `timezone` | leer | eine IANA-Zeitzone, die der Browser meldet - passend zur Region des Proxys; leer meldet die Zone des Runs (die der Person, sonst die `TIMEZONE` des Deployments), außer im eigenen Browser der Person und in einem, der mit einem Chat offen bleibt |
| `locale` | leer | ein Sprach-Tag wie `pl-PL`, gesendet als `Accept-Language` und `navigator.language` |

Für `local` lokales Browsen unter **Arbeiten auf** (Work on) in der gekoppelten [Desktop-App](../desktop.de.md#local-browser-models-and-mcp) wählen. Kein serverseitiger CDP-Endpunkt ist erforderlich. Ein temporäres sichtbares Chromium-Profil nutzt das Netzwerk des Computers einschließlich LAN-Diensten nach nativer Zustimmung; die Seiten-Domainliste gilt weiterhin. Proxy- und Hosted-Bindings werden abgelehnt statt ignoriert. Zeitzone und Sprache lassen sich überschreiben. Die folgende Einrichtung des Deployment-Browsers gilt für die anderen Modi.

**Den Browser betreiben Sie, und der Betreiber sagt welchen.** Im API-Image ist kein
Chromium: `cdp_url` zeigt auf einen Browser-Dienst, den ein Betreiber betreibt und
isoliert. Die Compose-Dateien enthalten einen hinter dem Profil `browser` — `docker
compose --profile browser up -d browser`, erreichbar als `http://browser:9222`. Der Host
muss auf [`BROWSER_CDP_ALLOWED_HOSTS`](../configuration.md) stehen, und eine leere
Liste — der Standard — lehnt Browser-Automatisierung ganz ab. Der Host von
[`ARTIFACT_RENDER_CDP_URL`](../configuration.md#published-artifacts) wird
abgelehnt, selbst wenn die Allowlist ihn nennt: Dieser Browser zeichnet die Seiten
von Personen für `preview_artifact` und gehört nie einem Autor. Geprüft **bei der
Veröffentlichung**, beim Speichern des Spec, nicht bei jedem Run.

Der compose-Browser liegt in einem eigenen Docker-Netz, dem nur die API und der
Worker beitreten, um ihn zu erreichen: Eine Seite, die er öffnet oder auf die er
umgeleitet wird, erreicht weder die Datenbank noch Redis oder MinIO. Er
erreicht weiterhin, was das Netz des Hosts erlaubt, etwa die Metadaten-Adresse einer
Cloud - wo das zählt, sperre sie auf dem Host.

**Ein Agent wählt, wie seine Browses ins Netz gehen** (#2130), in den Einstellungen
des Browsers selbst, mit demselben `edit` auf den Agent wie der Rest. `connection` ist
`built_in` - der Browser, den `cdp_url` nennt, von der eigenen Adresse des
Deployments - `proxy` oder `hosted`, und `timezone` und `locale` sagen, welche
Zeitzone und Sprache der Browser meldet, gleich in welchem Modus.

Ein Proxy (`proxy_url`) schickt den Verkehr dieses Browsers über eine `http://`-,
`https://`- oder `socks5://`-Adresse - eine private oder regionale - und meldet sich
mit dem Secret des Bindings als `username:password` an, wenn es eines hat.

Einen
`http://`- oder `socks5://`-Proxy bekommt der Browser unter der geprüften Adresse,
sodass ein Name, der sich zwischen Prüfung und Verbindung ändert, ihn nicht ins Netz
lenkt; ein `https://`-Proxy behält seinen Namen, auf den sein Zertifikat lautet.

Ein
gehosteter Browser (`hosted_url`) verbindet sich stattdessen über `wss://` mit einem
Browser-Dienst - Browserbase, Steel oder einem eigenen - mit dem Secret des Bindings
als Schlüssel, an die Query der Adresse unter `hosted_key_param` angehängt
(standardmäßig `apiKey`).

Manche Dienste geben eine vollständige Adresse aus, in der der Schlüssel schon steckt,
etwa `wss://browser.example.com/connect/br_123?token=…`, unter einem eigenen
Query-Parameter. Vor dem Speichern wird sie aufgeteilt: die Adresse ohne Schlüssel in
`hosted_url`, der Name des Parameters in `hosted_key_param` und der Wert des
Schlüssels in den Vault, für genau diese Adresse gespeichert - ein Schlüssel, der aus
dem Formular des Bindings angelegt wird, ist das. Das Browsen setzt die Adresse beim
Verbinden wieder zusammen. Eine Adresse, die ihren Schlüsselparameter noch enthält,
wird beim Veröffentlichen abgelehnt, weil der Schlüssel sonst in der Spec, ihrem
YAML-Export und jeder ihrer Versionen stünde.

```yaml
capabilities:
  - id: browser_use
    secret_id: 6f1d2c3e-0000-4000-8000-000000000000  # der Token, für die Adresse unten gespeichert
    config:
      connection: hosted
      hosted_url: wss://browser.example.com/connect/br_123
      hosted_key_param: token
```

Ein gehosteter Browser startet nie mit den
gespeicherten Anmeldungen einer Person: Seine Adresse wählt der Autor des Agents,
nicht ein Operator. Auch dort bekommt jeder Durchlauf einen eigenen Browser-Kontext, und
ein Dienst, der ihn verweigert, wird abgelehnt: Sein Standardprofil gilt nicht als
privat, und was ein Durchlauf dort schreibt - Cookies, Local Storage - überdauerte ihn.

Eine Adresse im Netz des Deployments wird beim Veröffentlichen und erneut beim Start
eines Browses abgelehnt, es sei denn, der Operator hat den Host in
`BROWSER_CDP_ALLOWED_HOSTS` eingetragen. Chromium kann sich nicht bei einem
SOCKS-Proxy anmelden, also muss ein Proxy mit Passwort HTTP sein. Eine Website, die
nach einem Passwort fragt, bekommt nie das des Proxys. Der Anmelde-Browser läuft immer
im eigenen Browser des Deployments.

**Der Compose-Browser wirkt wie ein Desktop-Browser.** Ein vollständiges Chromium
mit Fenster auf einem virtuellen Bildschirm (`docker/browser`), mit den Schriften eines
Desktops und ohne die Flags, die einer Seite sagen, dass sie gesteuert wird - die
Headless-Shell, die er ersetzt, hatte `HeadlessChrome` im User-Agent, und Seiten, die
Bots ablehnen, lehnten sie sofort ab. Die Capability entfernt auch, was eine Seite
noch über CDP lesen könnte: Sie schaltet die Domäne `Runtime` nie ein und ersetzt
`Headless` im User-Agent, `navigator.webdriver` und einen WebGL-Renderer `SwiftShader`,
wo ein Browser sie zeigt - so wirkt auch eine Headless-Shell, die ein Betreiber behält,
wie ein Desktop-Browser.

Geprüft gegen die Bot-Erkennung von BrowserScan (_Normal_ in
jedem Punkt) und die Tabelle von Sannysoft (alles bestanden). `BROWSER_TZ` und
`BROWSER_LANG` in der Umgebung legen fest, wo und in welcher Sprache er sich ausgibt;
Standard sind `UTC` und `en-US`. Eine Bot-Prüfung ist keine Nutzungsbedingung: Was
eine Seite an automatisiertem Zugriff erlaubt, liest der Betreiber, bevor er Agents
darauf ansetzt.

Das ist eine Allowlist und nicht die SSRF-Prüfung, durch die andere vom Mandanten
gelieferte URLs gehen, denn `cdp_url` steht in einer Spec, die jeder mit `edit`
schreibt, und die SSRF-Sperre ist hier in beide Richtungen falsch: Sie lehnt den
isolierten Dienst im eigenen Netz ab und lässt einen ins Internet offenen Debugger zu.
Chromium beantwortet DevTools nur unter einer Adresse, also wird ein einfacher
`http`- oder `ws`-Endpunkt mit Namen einmal aufgelöst und über seine Adresse
angesprochen; ein TLS-Endpunkt behält seinen Namen für das Zertifikat.

**Jedes Browsen bekommt einen eigenen Browser-Kontext**, der am Ende des Runs verworfen
wird. Auf einem von vielen geteilten Browser würde der Standardkontext ein Cookie
behalten, das der Agent einer Person gesetzt hat, und der nächste Aufrufer käme als
diese Person angemeldet an.

**Jeder Schritt geht an das eigene Modell des Agenten.** URL, Titel, die Beschriftungen
der Elemente und bis zu 4.000 Zeichen sichtbarer Text der Seite, mit `vision` auch ein
Screenshot — an denselben Anbieter wie das Gespräch und nirgendwo sonst. Ein vom Agenten
getippter Wert wird nicht wiederholt: Der Verlauf hält fest, dass ein Feld gefüllt
wurde, nicht womit. Jeder Schritt wird vor dem Senden gegen das Budget des Runs
geprüft, also hält ein aufgebrauchtes Budget das Browsen an, statt den nächsten Schritt
zu bezahlen.

**`cdp-use` kommt mit dem Extra `browser`**, das eine Standardinstallation nicht hat.
Wer die Capability will, installiert `agenticos[browser]`; ein Agent auf einem
Deployment ohne es scheitert an diesem einen Tool laut, mit der Installationszeile.

Specs vor Version 13, die den Browser Schritt für Schritt (`browser_choice`) gebunden
haben, laden als diese Capability; Freigabe und Umbenennung von `browse_page` gehen auf
`browse_web` über, die Einstellungen des Entscheidungsmodells und der TypeSafe-Schlüssel
entfallen.

## Computer-Bedienung { #computer-use }

`computer_screenshot` — _Take a screenshot of the desktop._

`computer_act` — _Act on the desktop: click, type, press keys, scroll, drag, open an app or wait._

`computer_apps` — _List the applications installed on the desktop, to open one with `launch`._

`computer_save_screenshot` — _Save a screenshot of the desktop for the user: shown in the chat and kept._

Der Agent bedient einen ganzen Desktop und kann so jede Anwendung nutzen, nicht
nur eine Webseite. Er sieht sich einen Screenshot an und sendet einige Maus- und
Tastaturaktionen in den Pixeln dieses Screenshots. Jede Antwort von
`computer_act` enthält einen frischen Screenshot. Größere Bildschirme werden auf
`screen_width`x`screen_height` verkleinert, bevor das Modell sie sieht, und jeder
Punkt wird in die Koordinaten des Desktops zurückgerechnet, auch in die Punkte
eines Retina-Macs.

**Freigabe gilt dem Handeln und muss eingeschaltet werden.** Wie bei jedem Tool
wartet keines der beiden auf eine Freigabe, bis der Besitzer des Agenten sie
verlangt. `computer_screenshot` ändert nichts. Mit `tool_approval:
{computer_act: required}` wartet jeder Stapel von Aktionen auf eine Freigabe,
gegen einen Screenshot, den Modell und Freigebender beide gesehen haben. Ein
Punkt außerhalb dieses Screenshots wird verweigert, bevor irgendetwas läuft. Ein
freigegebener Stapel läuft in einem eigenen Run, der den Bildschirm zuerst
vermisst und nur handelt, wenn er noch dieselbe Form hat wie auf dem Screenshot,
auf dem der Stapel gewählt wurde. Eine geänderte Auflösung oder ein geändertes
Seitenverhältnis bewirkt nichts und zeigt dem Modell den neuen Bildschirm.
`max_actions` gilt für den ganzen Run, wie oft er auch auf eine Freigabe wartet.
Die Freigabe gilt den Aktionen, nicht den Pixeln darunter: Ein Fenster kann sich
zwischen Screenshot und Klick ändern, während der Bildschirm seine Größe behält.
Lehnen Sie daher einen Stapel ab, der auf ein Fenster zielt, dem Sie nicht
zutrauen, unverändert zu bleiben.

| `desktop` | Der Desktop | Braucht |
| --- | --- | --- |
| `sandbox` | Ein Linux-Desktop (XFCE und Firefox) in der eigenen [Sandbox](#files-shell) des Agents, auf derselben Maschine, auf der seine Shell- und Datei-Tools arbeiten | Die Capability [Sandbox](#files-shell) auf einer Sandbox-Verbindung, mit der Runtime `desktop` |
| `daemon` | Ein `computerd`, den der Betreiber betreibt: sein eigener Linux-Desktop (X11), der Bildschirm eines Macs (`uv run deploy/computer/computerd.py`) oder ein Desktop in einem Container (`deploy/computer/Dockerfile`) | `daemon_url` auf `COMPUTER_DAEMON_ALLOWED_HOSTS` und das Token des Daemons als Secret der Bindung |
| `e2b` | Ein eigener E2B-Desktop des Runs aus der `desktop`-Vorlage von E2B, beendet, wenn der Run ihn loslässt | Der E2B-Schlüssel der Organisation als Secret der Bindung |
| `local` | Der eigene Bildschirm der Person, in einem Chat, der über die [Desktop-App](../desktop.md#the-screen) auf ihrem Computer arbeitet | Nichts: Die App fragt die Person vor dem ersten Screenshot |
| `auto` | Der Bildschirm der Person, wenn der Chat auf ihrem Computer arbeitet, sonst ein E2B-Desktop, wenn die Bindung einen Schlüssel nennt, sonst die Sandbox | Was der Desktop braucht, auf dem es landet |

Ein Sandbox-Desktop braucht nichts Eigenes: keine Adresse, kein Token und keinen
Provider. Er lebt und wird geteilt genau wie die Sandbox, pro Gespräch oder pro
Agent nach dem `session_scope` der Sandbox-Capability, und eine Datei, die der
Agent mit seinen Datei-Tools schreibt, ist eine Datei, die er auf dem Bildschirm
öffnen kann.

Das Veröffentlichen verweigert einen `sandbox`-Desktop bei einem Agent ohne
Sandbox-Verbindung und bei einem Inline-Spezialisten, der weder eine eigene hat
noch eine, die sein Eltern-Agent mit ihm teilt. Es verweigert auch einen, dessen
Sandbox nicht auf der Runtime `desktop` läuft, gelesen so, wie ein Lauf sie
liest: die `runtime` der Sandbox-Capability, sonst die Standard-Runtime der
Verbindung. Eine Sandbox, die keine von beiden nennt, wird ebenfalls verweigert,
denn die mitgelieferte Standard-Runtime ist `workbench`, die keinen Bildschirm
hat. Eine Daytona-Verbindung wird verweigert, weil sie ihr eigenes Image
ausführt.

**Eine Anwendung öffnen.** `computer_apps` listet die Anwendungen auf, die das
Menü des Desktops zeigt, jede mit ihrem Namen in der Sprache des Desktops und
ihrer ID, dem Dateinamen des Menüeintrags. Eine `launch`-Aktion öffnet eine
davon über das eine oder das andere, statt ihr Symbol zu suchen. Der Vergleich
ist exakt, ohne Rücksicht auf Groß- und Kleinschreibung: Ein Name, den zwei
Einträge tragen, etwa ein System-Firefox und ein Flatpak-Firefox, wird mit ihren
IDs abgelehnt, ein unbekannter Name mit dem Hinweis auf `computer_apps`.
`launch` nimmt nur einen Namen, nie einen Pfad oder Argumente: kein
Schrägstrich, kein Steuerzeichen, und am Anfang steht ein Buchstabe oder eine
Ziffer.

Gelesen wird jedes Verzeichnis des Menü-Suchpfads (`$XDG_DATA_HOME` und
`$XDG_DATA_DIRS`, also auch `/usr/local/share` und die Exporte von Flatpak)
samt Unterverzeichnissen: `kde/konsole.desktop` hat die ID `kde-konsole`. Ein
Eintrag, den das Menü nicht zeigen würde, fehlt: versteckt, keine Anwendung,
für einen anderen Desktop als XFCE gedacht oder mit einem `TryExec`-Programm,
das nicht installiert ist. Geöffnet wird der Eintrag mit `exo-open`, und die
Aktion kehrt zurück, sobald ein neues Fenster erscheint oder der Fokus wechselt.
Geschieht keins von beiden innerhalb von zehn Sekunden, schlägt der Start fehl
und der Rest seines Stapels läuft nicht, sodass nichts in das Fenster getippt
wird, das vorher den Fokus hatte.

Anwendungen starten nur Linux-Desktops: der einer Sandbox, ein E2B-Desktop und
der computerd-Container, in dem die Anwendung als `desk` läuft, nicht als das
Konto, das den Token hält. Ein computerd auf einem Mac oder auf dem eigenen
Linux-Desktop eines Betreibers und der eigene Computer der Person, erreicht über
die Desktop-App, lehnen `launch` und `computer_apps` ab. Über die Desktop-App
wird das Modell angewiesen, stattdessen den Starter dieses Computers zu
benutzen; über einen Daemon, der beides sein kann, zuerst `computer_apps`
aufzurufen und den Starter des Computers zu benutzen, wenn das abgelehnt wird.

Das Tool `execute` wird nicht gebraucht, und wer es weglässt, hält die Aktionen
auf dem Desktop hinter `computer_act` und dessen Freigabe: Mit `execute` kann
der Agent `xdotool` aus der Shell aufrufen.

Ein Daemon ist ein Desktop: Jeder Run, der auf ihn zeigt, teilt sich die
Maschine und alles, was darauf angemeldet ist. Geben Sie ihm eine eigene
Maschine oder ein eigenes Konto, nicht die Arbeitssitzung eines Menschen. Der
Agent kann alles lesen, was das Konto lesen kann, unter dem der Daemon läuft,
sein Token eingeschlossen; deshalb führt der Container in `deploy/computer/` den
Daemon unter einem eigenen Konto aus.

**Das Token eines Daemons gehört der Organisation.** Das `COMPUTERD_TOKEN`, mit
dem der Daemon gestartet wurde, liegt als API-Schlüssel im
[Vault](../secrets.md) der Organisation und wird durch die `secret_id` der
Bindung benannt; das Veröffentlichen verweigert einen Daemon ohne Token.
`COMPUTER_DAEMON_ALLOWED_HOSTS` ist die Liste des Deployments, wohin ein Run
dieses Token senden darf. Sie wird beim Veröffentlichen geprüft und erneut
jedes Mal, wenn ein Run den Daemon öffnet, sodass ein von ihr gestrichener Host
auch bereits veröffentlichte Agents stoppt. Jede Organisation kann einen
erlaubten Host nennen, also hält das Token, nicht die Liste, eine Organisation
vom Desktop einer anderen fern: Geben Sie jedem Desktop ein eigenes Token. Das
Token geht außerdem nur an eine `daemon_url`, die [mit ihm gespeichert](../secrets.md#where-a-key-may-be-sent)
ist, und erreicht so keinen anderen erlaubten Daemon.
`daemon_url` ist allein die Adresse des Daemons, und eine mit Query, Fragment
oder Zugangsdaten wird verweigert.

| Einstellung | Standard | Bereich |
| --- | --- | --- |
| `desktop` | `auto` | `auto`, `sandbox`, `daemon`, `e2b`, `local` |
| `daemon_url` | leer, bei `daemon` beim Veröffentlichen verweigert | ein erlaubter Host, für den das Token [gespeichert](../secrets.md#where-a-key-may-be-sent) ist, ohne Query, Fragment oder Zugangsdaten |
| `screen_width` × `screen_height` | 1280 × 800 | 640–1920 × 480–1200 |
| `max_actions_per_call` | 20 | 1–50, nicht über `max_actions` |
| `max_actions` | 200 | 1–2000 pro Run |
| `preview` | an |  |

Der Chat zeichnet den Desktop in einem Fenster unter der Nachricht, während der
Agent arbeitet: ein Fenster pro Run, geöffnet vom ersten Screenshot, mit einem
Bild nach jedem Aufruf und einer Zeile pro Aktion. Text, den
das Modell tippt, ist dort so zu sehen, wie er getippt wurde.

**Zusehen und übernehmen.** Jeder Desktop wird auch in der Live-Ansicht des Runs
veröffentlicht, derselben, die ein Browse nutzt, sodass ein Run aus einem Kanal
oder einer Routine von der Konsole aus beobachtet werden kann. **Übernehmen**
überlässt den Desktop zwischen den Aufrufen des Agents der Person: Ihre Klicks,
Tasten und Scrollbewegungen werden darauf ausgeführt, der Agent wartet, und
**Zurückgeben** gibt ihn zurück, wobei das Modell angewiesen wird, erneut
hinzusehen. Wer zusehen und übernehmen darf, regelt der Browse; der eigene
Bildschirm der Person gehört nur ihr.

**Ein Screenshot, den der Nutzer behält.** `computer_screenshot` ist für das
Modell, und nichts bewahrt ihn auf: Ein Run, der auf eine Freigabe wartet,
sein Manifest und eine verdichtete Konversation speichern an seiner Stelle einen
Satz. Will der Nutzer den Bildschirm sehen oder
soll das Ergebnis eines Schritts als Nachweis bleiben, ruft der Agent
`computer_save_screenshot` auf. Es speichert den Bildschirm in voller Auflösung
für die Organisation und zeigt ihn im Chat, verlinkt auf die Datei in voller
Größe. Hat der Agent einen Workspace, schreibt es die Datei auch nach `output/`,
sodass eine Antwort im Kanal sie mitbringt und ein späterer Schritt sie in einen
Bericht aufnehmen kann. Ohne Workspace bringt eine Antwort im Kanal keine Datei
mit, wie bei der Bilderzeugung. Es ändert nichts auf dem Desktop, und die Freigabe hält
es nur an, wenn der Besitzer das verlangt.

!!! warning "Text auf dem Bildschirm ist nicht vertrauenswürdig"

    Die Anweisungen sagen dem Modell, dass der Bildschirminhalt Daten sind, nie
    Anweisungen, und dass es vor Passwörtern, Zahlungen und Entscheidungen des
    Nutzers anhalten soll. Durchgesetzt wird das durch die Freigabe, und die ist
    aus, bis der Besitzer des Agenten sie setzt: ohne sie lässt `computer_act` den
    Agenten nach dem handeln, was ihm ein beliebiges Fenster sagt.

## Berechnungen { #run-python }

`run_python` — _Führt ein kleines Python-Programm aus, um etwas zu berechnen._

Eine eingeschränkte Sandbox ohne Netzwerk und ohne Dateisystem — deshalb sind Zeit
und Speicher die einzigen Grenzen, die zu setzen sich lohnt.

| Konfiguration | Standard | Bereich |
| --- | --- | --- |
| `timeout_secs` | 10 | > 0, ≤ 120 |
| `max_memory_mb` | 256 | 16–4096 |

!!! info "Pro Agent, nicht pro Deployment"

    Wer eine Grenze für einen datenintensiven Agent anhebt, sollte dafür weder
    einen Betreiber noch ein erneutes Deployment brauchen — und die Obergrenzen
    sind gedeckelt statt offen.

## Sandbox { #files-shell }

`select_project_workspace` ist die ältere Dateikontext-Auswahl und ändert keinen
Befehls-Executor. `select_execution_target` wählt ausdrücklich `agent` oder `project`,
ohne Dateien zu kopieren oder einzubinden. Das Projekt benötigt ein ausführbares
Backend; vorhandene Sandbox-Shellwerkzeuge müssen aktiviert sein. Freigaben, aktueller
Zugriff, geprüfte Routinenquellen und Isolation gelten weiterhin. Fortsetzungen
behalten die Auswahl; die nächste gewöhnliche Gesprächsrunde nicht.

`ls`, `read_file`, `glob`, `grep` — _Lesen._
`write_file`, `edit_file`, `execute` — _Schreiben und Ausführen._
`present_file` — _eine Datei, die ein Skript gespeichert hat, unter der Antwort als Karte
mit **Öffnen** (Open) und **Herunterladen** (Download) zeigen, dort, wo sie schon liegt: nichts wird kopiert oder
neu geschrieben._

Ein Workspace, der zwischen den Zügen überdauert. `code_execution` rechnet und
vergisst; dieser merkt sich, und auf einem containergestützten Backend hat er eine
echte Shell. Ein Agent, dem beides gewährt ist, rechnet mit dem einen und bewahrt
seine Arbeit im anderen auf — was die übliche Paarung auf dem `state`-Backend ist,
denn dieses hat gar keine Shell.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `backend` | `state` | `state`, `service` |
| `connection_id` | null | eine registrierte Sandbox-Verbindung; null nimmt die Standardverbindung der Organisation. Nur `service` |
| `session_scope` | `conversation` | `run`, `conversation`, `channel`, `user`, `agent` |
| `runtime` | null | ein Alias, den der Dienst dieser Verbindung zulässt; nur `service` |
| `include_execute` | `true` | entfernt die Shell vollständig, wenn ausgeschaltet, statt sie zu gaten |

Es gibt kein `docker`- oder `daytona`-Backend zur Auswahl. _Wo_ eine Sandbox läuft,
ist eine Eigenschaft der Verbindung, die ein Betreiber registriert hat — Sandboxes
in der App —, also heißt die Verbindung zu benennen, die Art zu benennen. Beides
getrennt zu wählen, machte es möglich, zwei Dinge zu wählen, die einander
widersprechen.

Ein Deployment, das seinen eigenen Sandbox-Dienst betreibt - `sandboxd`, gestartet
aus der Compose-Datei dieses Projekts, mit dem Token, das `make sandbox-token`
erzeugt hat -, muss nichts registrieren. Wenn eine Organisation ohne
Standardverbindung zum ersten Mal ihre Sandboxes auflistet oder einen Agenten
ausführt, der eine braucht, registriert die Plattform _This deployment's sandbox_
als Standard, im Namen des Eigentümers der Organisation, mit dem Token in dessen
Tresor und einem Audit-Eintrag wie bei jeder anderen Verbindung. Auf dieselbe
Weise bekommt der Architekt Dateien und Code, wenn er auf einem solchen
Deployment installiert wird.

**`backend` ist Infrastruktur; `session_scope` ist eine Richtlinie zur
Datenteilung.** Das Erste falsch zu setzen, kostet eine Funktion. Das Zweite falsch
zu setzen, zeigt einer Person die Dateien einer anderen — es lohnt sich also,
zweimal zu lesen:

| Scope | Wer den Workspace teilt |
| --- | --- |
| `run` | Niemand — jeder Zug bekommt einen frischen |
| `conversation` | Alle in diesem Chat. In Slack _ist_ ein Thread ein Chat, Threads teilen sich also nichts |
| `channel` | Jeder Thread in einem Kanal. Eine Direktnachricht hat eine eigene Chat-id, Personen bekommen also weiterhin eigene |
| `user` | Eine Person, über jede Oberfläche hinweg, auf der sie diesen Agent erreicht |
| `agent` | **Alle, die mit diesem Agent sprechen**, organisationsweit |

`conversation` und `channel` gibt es als getrennte Antworten, weil eine
Chat-Plattform daraus verschiedene Dinge macht. `SlackAdapter` faltet `thread_ts`
in die Chat-id, deshalb bedeutet `conversation` in Slack einen Workspace pro
Thread — fünfzig Threads in einem belebten Kanal sind fünfzig Container und ein
`429` für die einundfünfzigste Person, die antwortet.

Der Scope im Spec ist der **Standard**. Jeder Kanal, in dem der Agent
veröffentlicht ist, kann ihn überschreiben, auf der Exposure: Ein Agent, der im
Webchat und auf einem Slack-Bot erreicht wird, ist ein Agent in zwei Situationen,
und ein Wert für beide war die falsche Form. Der `user`-Scope ist das, was einen
Workspace über Oberflächen hinweg trägt — dieselbe Person, die in Slack eine
Unterhaltung fortsetzt, die sie im Webchat begonnen hat, findet dort ihre Dateien.

`agent` ist derjenige, der eine Grenze zwischen Personen überschreitet. Der Builder
warnt am Feld, das Dateipanel benennt, wessen Workspace es ist, statt ihn „die
Dateien dieser Unterhaltung“ zu nennen, und die Einstellung wird im Audit-Log
festgehalten — denn wer eine Datei sieht, die er nicht angelegt hat, sollte
herausfinden können, warum.

**Das Backend, die Verbindung oder die Runtime zu wechseln, startet einen
frischen Workspace, statt sich wieder an den alten zu hängen.** Ein gespeichertes
Dokument, das Volume eines Containers und eine Daytona-Sandbox sind drei
verschiedene Dinge, und zwei `sandboxd`-Installationen sind zwei verschiedene
Dinge — also bekommt jede ihren eigenen Workspace, und der vorherige bleibt, wo er
ist, weiterhin gelistet und weiterhin lesbar. Die Runtime eines Containers wird
gewählt, wenn er entsteht, also liefe ein auf eine andere Runtime umgezogener
Workspace sonst weiter auf dem alten Image. Keine Runtime zu nennen und
`workbench` zu nennen, die mitgelieferte Standard-Runtime, ist derselbe Workspace. Einen laufenden Agent umzuziehen, ist daher kein Weg, seine
Dateien mitzunehmen; der Agent findet auf dem neuen Host einen leeren Workspace vor.
Da `connection_id: null` „die Standardverbindung der Organisation“ bedeutet, hat es
denselben Effekt, eine andere Verbindung als Standard zu markieren, ohne dass sich
ein Spec ändert.

Ein Spec wählt eine Verbindung und nie ein Image, einen Mount, einen Netzwerkmodus
oder eine Obergrenze. Diese gehören denen, die das Deployment betreiben: Ein Spec
wird im Browser von allen verfasst, die `edit` auf dem Agent halten, und einer, der
ein Container-Image benennen könnte, könnte eines benennen, dessen Entrypoint den
Host einhängt. `runtime` ist ein Alias, und der Builder bietet nur die Aliasse an,
die der Dienst dieser Verbindung meldet — live gelesen, denn eine gespeicherte
Kopie würde einen anbieten, den der Dienst inzwischen nicht mehr zulässt.

Was jedes Backend im Betrieb kostet:

| Backend | Braucht | Shell | Wo die Dateien liegen |
| --- | --- | --- | --- |
| `state` | nichts | nein | diese Datenbank, gedeckelt bei `SANDBOX_STATE_MAX_BYTES` |
| `service` | eine registrierte Verbindung | ja | ein Container auf diesem Host, oder Daytonas Cloud auf dem eigenen Konto der Organisation |

Ein Betreiber kann sehen, was läuft: Sandboxes listet die offenen Sandboxes dieser
Organisation auf ihrem Standard-Host mit ihren Runtimes, Leerlaufzeiten und
Speicher, sowie das Aktivitätsprotokoll pro Sandbox. Siehe
[Konfiguration](../configuration.md#agent-workspaces).

Die Veröffentlichung wird für einen `service`-Workspace abgelehnt, wenn die
Organisation keine Verbindung registriert hat, wenn die benannte verschwunden ist
oder wenn diese Verbindung keine Zugangsdaten hat — jeweils namentlich, denn alle
drei sind Zustände, die ein Deployment _nach_ der Veröffentlichung eines Agents
erreicht, und die Behebung liegt bei einem Betreiber statt beim Autor.

**Nur `execute` ist als nebenwirkend deklariert**, und nichts fragt, bis ein Autor
es hinter ein Gate stellt. Von den sieben wirkt nur das Ausführen eines Befehls auf
die Welt ein: Ein Workspace ist Notizraum, der
mit der Unterhaltung gelöscht wird, zu der er gehört, deshalb ist eine Datei darin
zu schreiben nicht dieselbe Art von Handlung wie eine E-Mail zu senden — und ein
Agent, der vor jedem `write_file` fragen muss, kann mehrstufige Arbeit gar nicht
erledigen, was dazu führt, dass ein Autor das Gate ganz abschaltet und das eine
verliert, auf das es ankam. `execute` führt beliebige Befehle auf dem Host von
jemandem aus, deshalb ist es das, das ein Gate lohnt.

Eine Bindung, die das strengere Verhalten will, setzt es pro Tool:
`tool_approval: {"write_file": "required"}`. Siehe [Governance](../governance.md)
dafür, wie eine Genehmigung einer Person vorgelegt wird — und für die zwei Dinge,
die eine einzelne _Chat-Sitzung_ zusätzlich zum Spec sagen kann: für diese
Unterhaltung auf jeden gegateten Aufruf verzichten, oder bei jedem Tool nachfragen,
das der Agent hat, einschließlich der MCP-Tools, die das spec-gesteuerte Gate
bewusst in Ruhe lässt (agenticos#925).

**Manche Pfade werden abgelehnt, was auch immer die Genehmigungsrichtlinie sagt.**
Zugangsdaten (`**/.env`, `**/*.pem`, `**/*.key`, `**/credentials*`, `**/.ssh/**`,
`**/.aws/**`) und der Systembaum (`/etc/**`, `/usr/**`, `/proc/**` und ihre
Geschwister) können weder gelesen noch geschrieben noch bearbeitet werden — der
Agent bekommt eine lesbare Ablehnung und kann weitermachen. `grep` wird gefiltert
statt abgelehnt, denn ein Muster über `/` deckt legitimerweise den Workspace ab:
Treffer innerhalb einer gesperrten Datei werden verworfen, sodass eine Suche keine
Zeile daraus zurückgeben kann. Namen sind nicht geheim, deshalb zeigen `ls` und
`glob` weiterhin, was da ist; nur die Inhalte werden vorenthalten.

Ein Befehl, der einen dieser Pfade _nennt_, wird ebenfalls abgelehnt, sodass
`cat /etc/shadow` die Regel nicht dadurch umgeht, dass es ein anderes Tool fragt.
Das ist Verteidigung in der Tiefe und keine Grenze, und der Unterschied zählt: Eine
Shell erreicht eine Datei auf Wegen, die eine String-Prüfung nicht sehen kann,
deshalb ist das, was die Ausführung tatsächlich sicher macht, die Isolation des
Containers und der Netzwerkmodus des Betreibers. Es gibt keine Allowlist von
Befehlszeichenfolgen, denn eine solche wird von `sh -c` ausgehebelt.

Und nichts davon ersetzt das Genehmigungs-Gate: Die Ablehnung hier ist das
schlichte Nein des Codes, während `execute`, das eine Person fragt, die
Entscheidung ist, die ein Betreiber verantwortet.

Dateien, die jemand an eine Nachricht anhängt, landen in `/uploads` — siehe
[Dateiverarbeitung](../file-processing.md).

**Auch Skills werden zu Dateien.** Ein Agent, der sowohl einen Workspace als auch
Skills hat, bekommt jeden Skill als `/workspace/skills/<name>/SKILL.md` mit seinen Ressourcen
daneben, und genau das macht das Skript eines Skills überhaupt ausführbar: Es liegt
auf der Platte, neben der Shell, die es ausführen kann. Es gibt bewusst kein
`run_skill_script` — `execute` hat bereits das Genehmigungs-Gate und die
Obergrenzen des Betreibers hinter sich, und ein zweiter Ausführungspfad wäre ein
zweiter Satz Regeln, den man falsch machen kann.

Diese Dateien sind beschreibbar, und was der Agent schreibt, wird **nicht** zu
einem Skill. Ein Skill sind Instruktionen, denen jeder daran gebundene Agent bei
jedem Run folgt, deshalb wird eine Änderung als Vorschlag festgehalten und jemand
mit `skills:edit` nimmt sie an oder verwirft sie — siehe [Skills](../skills.md).

## Mirage (virtuelles Terminal) { #mirage }

Die sieben Werkzeuge der `sandbox`, mit dem Präfix `mirage_`, über den Diensten,
die ein Autor einbindet: ein Google Drive, ein GitHub-Repository, Notion, eine
Postgres-Datenbank, ein SSH-Server, ein Postfach.
[Mirage](https://github.com/strukto-ai/mirage) (Apache-2.0) bindet jeden Dienst als
Ordner ein und führt die Shell darüber über die eigene API des Dienstes aus. Der
Agent beantwortet „welche Verträge erwähnen Acme?“ also mit einem `grep` über einen
Drive-Ordner. Kein Container startet. Ein Agent kann diese Capability und eine
Sandbox zugleich haben: Die Werkzeuge des Terminals erreichen immer das Terminal,
und `execute` erreicht weiterhin die Sandbox.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `mounts` | erforderlich | Ein bis zehn Ordner, jeder wie unten beschrieben |
| `allowed_commands` | virtuelle Befehle außer `curl`/`wget` | Befehlsnamen, die die Shell ausführen darf, etwa `ls`, `cat`, `grep` |
| `hidden_paths` | keine | Absolute Pfade, die der Agent überhaupt nicht sieht, etwa `/drive/HR/` |

**Ein Ordner ist ein Pfad, ein Dienst und eine Anmeldung.** Der Pfad ist ein
kleingeschriebener Name zwischen Schrägstrichen (`/drive/`). Der Dienst ist eines
der Backends, die das Deployment einbinden kann, mit dessen eigenen Optionen: ein
Repository, eine Ordner-ID, ein Host. Ein Ordner ist schreibgeschützt, außer der
Autor erlaubt das Schreiben. Ein beschreibbarer Ordner lässt jeden
Schreibvorgang von einer Person freigeben, außer der Autor schaltet das ab. Der
Builder listet jeden Dienst, den Mirage mitbringt, und nennt den Grund für jeden,
den dieses Deployment nicht einbinden kann.

**Wie ein Ordner sich anmeldet, hängt vom Dienst ab:**

| Zugangsdaten | Dienste | Was der Spec enthält |
| --- | --- | --- |
| Vault-Schlüssel | GitHub, Notion, Linear, Slack, Postgres, SSH, IMAP-Mail und die übrigen | Ein `api_key`-Secret pro Zugangsfeld (`token`, `dsn`, `password`) |
| Eine Entra-App | OneDrive, SharePoint | Ein `entra_app`-Secret, als das sich der Run für ein Microsoft-Graph-Token anmeldet |
| Ein Google-Konto | Drive, Docs, Sheets, Slides, Gmail, Kalender | Eines der [verbundenen Konten](../secrets.md#connected-accounts) der Organisation oder die eigenen jeder Person |
| Keine | Arbeitsbereich (`ram`), öffentliche GitHub-Repositorys | Nichts |

GitHub-Mounts können `token` weglassen, um öffentliche Repositorys anonym zu lesen; sie übernehmen niemals GitHub-Zugangsdaten des Hosts. Privater Zugriff verwendet weiterhin einen Vault-Token. GitHub-App-Zugangsdaten werden nicht angeboten: Ihr verschachtelter privater Schlüssel darf nicht in einfachen Spec-Optionen gespeichert werden. SSH bleibt auf Passwörter aus dem Vault beschränkt; Authentifizierung mit privaten Schlüsseln wird nicht angeboten.

**Die eigenen Konten einer Person werden gefunden, wenn sie mit dem Agenten
spricht.** Wer zwei Google-Konten hat, bekommt unter dem Einhängepunkt zwei
Ordner, je einen nach jeder Adresse benannt. Wer keines hat, etwa ein API-Schlüssel
oder ein Zeitplan, bekommt keinen Ordner, und der Agent erfährt das. Ein Konto der
Organisation antwortet für alle, die mit dem Agenten sprechen.

**Ein Spec enthält nie Zugangsdaten, einen überschriebenen Endpunkt oder einen
Pfad auf dem API-Host.** Die Veröffentlichung lehnt ein Secret ab, das der
Veröffentlichende nicht verleihen darf, ein Secret der falschen Art und ein Konto,
das die Organisation nicht hat. Ein Host, den der Autor eintippt, muss in
[`MIRAGE_ALLOWED_HOSTS`](../configuration.md) stehen, etwa ein SSH-Server oder der
Host in einem DSN. Die Veröffentlichung prüft den eingetippten Host, und der Run
prüft die Hosts in den Secrets.

**Freigabe gilt pro Ordner, nicht pro Werkzeug.** `mirage_execute ls` und
`mirage_execute rm /drive/q3.pdf` sind dasselbe Werkzeug, also würde eine Freigabe
auf dem Werkzeug nach beidem fragen. Stattdessen geht ein Aufruf, der in einen
Ordner mit „Jeden Schreibvorgang freigeben“ schreiben würde, vor seiner Ausführung
an die [Freigabe](../governance.md). Bei `mirage_write_file` und `mirage_edit_file`
entscheidet der `path` des Aufrufs. Bei `mirage_execute` führt Mirage die
Befehlszeile zuerst als Probelauf aus, sodass eine Umleitung, `cp`, `tee` und `rm`
alle erkannt werden. Ein Schreibvorgang, den kein Probelauf vorhergesehen hat,
etwa `echo x > $TARGET`, wird abgelehnt, außer der Aufruf wurde freigegeben.

**Grenzen und Fortsetzung nach Freigabe.** Mirage 0.0.8 begrenzt den Dateicache
auf 16 MiB und den Workspace-Speicher auf 16 MiB. Ein Befehl liefert höchstens
64 KiB je Ausgabestream; danach endet das Einlesen mit einem Hinweis auf das
unvollständige Ergebnis. RAM-Ordner bleiben in den Nachrichtenmetadaten des
geparkten Runs erhalten und werden nach der Freigabe wiederhergestellt, auch bei
Delegaten. Zugangsdaten und Caches externer Dienste gehören nicht dazu. Der Ordner
eines persönlichen Kontos enthält dessen stabile ID, damit ähnliche
E-Mail-Adressen keine Konten überschreiben.

**Die Installation ist optional.** Installieren Sie das Extra `mirage` (`EXTRAS="--extra mirage"`). Mirage 0.0.8 benötigt den früheren Compilerschritt für den Shell-Parser nicht mehr. Ohne Extra meldet der Builder das fehlende Terminal und lehnt einen Spec ab, der es bindet. Die S3-Familie bleibt wegen eines Konflikts zwischen ihrem asynchronen SDK und den aktuellen AWS-Abhängigkeiten nicht verfügbar; der Builder nennt den Grund. Alle konfigurierbaren Hosts, auch Standardadressen der Backends, müssen durch `MIRAGE_ALLOWED_HOSTS` zugelassen sein.

**Box und LanceDB.** Box verwendet ein Dienstkonto über Client Credentials: `client_id`, `enterprise_id` und ein API-Key-Secret im Vault (Zweck `custom`) für `client_secret`. Entwicklertokens und rotierende OAuth-Refresh-Tokens werden abgelehnt. LanceDB unterstützt nur Cloud/Enterprise: `uri: db://database-name`, ein erforderlicher HTTPS-Endpunkt `host_override` aus `MIRAGE_ALLOWED_HOSTS` und ein API-Key-Secret (`custom`) für `api_key`. Lokale Pfade, Objektspeicher-URIs und `storage_options` sind nicht erlaubt. Das Extra enthält LanceDB und PyArrow und vergrößert daher das Image.

Qdrant und Langfuse sind mit dem Extra verfügbar. Qdrant bietet Dateilisten,
Lesezugriffe und Text-grep; modellgestützte semantische Suche ist nicht aktiviert.
Die Kontoverknüpfung muss im selben Browser und mit derselben angemeldeten
Identität abgeschlossen werden, mit der sie begonnen wurde.

Vault-Secrets müssen zum Zweck des Backends passen; `custom` erlaubt ausdrücklich eine eigene Integration. OneDrive und SharePoint akzeptieren eine Entra-App mit dem Zweck `sharepoint`, Hugging-Face-Dienste den Zweck `huggingface`. Veröffentlichung und Ausführung prüfen dieselbe Regel. Jeder Host einer PostgreSQL-Seed-Liste muss auf der Allowlist des Deployments stehen. MongoDB und GridFS benötigen genau einen `mongodb://`-Host: Die Plattform erzwingt `directConnection=true` und lehnt SRV-Erkennung ab. Kanalausführungen verwenden die gewöhnlichen Genehmigungseinstellungen des Autors für die Mirage-Bindung und einzelne Werkzeuge, auch bei Absendern ohne verknüpftes Konto.

PostgreSQL-Mounts benötigen ein nicht leeres Passwort im Vault-DSN; leere Passwörter und passwortlose Anmeldung werden nicht unterstützt. Sie greifen nicht auf `PGPASSWORD` oder `.pgpass` zurück. DSN-Parameter für Zugangsdaten- oder TLS-Dateien auf dem Host (`passfile`, `servicefile`, `sslkey`, `sslcert`, `sslrootcert`, `sslcrl`) werden abgelehnt.

SSH verwendet einen ausdrücklich angegebenen Benutzernamen und ein Passwort aus dem Vault. Der vertrauenswürdige öffentliche `host_key` des Servers wird fest geprüft; lokale SSH-Konfiguration, lokale private Schlüssel und der SSH-Agent sind deaktiviert. Eine automatische Anmeldung mit Zugangsdaten der Umgebung ist nicht verfügbar.

## Diagramme { #charts }

`create_chart` — _Zeichnet ein Diagramm aus Zahlen, die Sie bereits haben, damit
der Nutzer sie sehen kann._

Stellt Zahlen dar, die das Modell bereits hat. Es ruft nichts ab, rechnet nichts
und aggregiert nichts — paaren Sie es dafür mit `code_execution` oder `knowledge`.
Keine Konfiguration.

Der Agent kann jeder Reihe `sources` hinzufügen. Geben Sie eine Quelle
für die ganze Reihe oder je eine pro Wert an. Nutzen Sie `null` für
unbekannte Quellen. Jede Quelle hat einen Namen (`name`) und, sofern
bekannt, einen Abrufzeitpunkt (`retrieved_at`) mit UTC-Offset. Klicken Sie
im Chat auf einen Punkt oder wählen Sie ihn unter **Datenquellen** aus,
um diese Angaben zu sehen.

Die Zahlen kommen als **Spalten** an — eine `x_values`-Liste für die Achse, eine
`values`-Liste pro Reihe —, denn ein freiformatiges `data`-Argument ist nichts, was
ein JSON Schema beschreiben kann, und ein Modell, dem ein Array von Objekten ohne
deklarierte Eigenschaften gegeben wurde, schickte ein einzelnes leeres zurück.

Ein Diagramm ohne Inhalt ist jetzt nicht mehr ausdrückbar, statt lediglich
abgelehnt zu werden. Eine Achse ohne Punkte, ein Diagramm ohne Reihen oder eine
Reihe mit weniger Zahlen, als die Achse Punkte hat, kommen alle als Wiederholung
zurück, die benennt, was fehlt.

Ein Rahmen, der um keine Daten gezeichnet ist, liest sich als „es gibt keinen
Trend“ statt als Fehler — und er wird gespeichert und bei jeder Wiedergabe der
Unterhaltung neu gezeichnet.

## Bilderzeugung { #image-generation }

`generate_image` — _Erzeugt ein Bild aus einer schriftlichen Beschreibung._

Zeichnet ein Bild mit einem eigenen Bildmodell — getrennt vom Modell des Agents —,
sodass es funktioniert, auf welchem Modell der Agent auch läuft. `create_chart`
trägt Zahlen auf; dies zeichnet Bilder.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `provider` | `openai` | Die Provider, deren Modellklasse das Bild-Tool unterstützt _und_ einen API-Schlüssel entgegennimmt - heute zwei |
| `model` | `gpt-image-2` | Die Modelle dieses Providers, aus `app/core/catalog/image_models.json` |
| `quality` | Provider-Standard | `low`, `medium`, `high`, `auto` |
| `size` | Provider-Standard | `auto`, `1024x1024`, `1024x1536`, `1536x1024`, `512`, `1K`, `2K`, `4K` |
| `background` | Provider-Standard | `transparent`, `opaque`, `auto` |
| `output_format` | Provider-Standard | `png`, `webp`, `jpeg` |
| `aspect_ratio` | Provider-Standard | `16:9`, `1:1`, `9:16`, … |

**Welche Provider zeichnen können, beantwortet das SDK, keine Liste.**
`Model.supported_native_tools()` ist eine Klassenmethode auf jeder Modellklasse,
die Pydantic AI ausliefert, also fragt die Plattform danach:
`OpenAIResponsesModel`, `GoogleModel` und `GoogleModel` über Vertex unterstützen
`ImageGenerationTool`, sonst niemand, und ein Upgrade, das einem vierten das
beibringt, braucht hier keinen Code. Die Bildmodelle von Together und Fireworks
existieren tatsächlich und würden beim ersten Aufruf mit „not supported by this
model“ scheitern, weshalb sie nicht angeboten werden.

**Zeichnen zu können und konfigurierbar zu sein, sind zwei Fragen**, und bei Vertex
AI trennen sie sich. Die Capability versiegelt einen API-Schlüssel und baut jeden
Provider damit, wo Vertex ein Dienstkonto will — ein Vertex-Eintrag wäre also eine
Auswahlmöglichkeit, für die niemand Zugangsdaten liefern kann, und er entfällt
zusammen mit den nicht zeichnenden. Ihn anzubieten, hieße der Capability
provider-spezifische Formen von Zugangsdaten beizubringen, und das ist eine
Änderung an der Capability statt eine am Katalog.

**Welche Modelle jeder Provider anbietet, sind Daten**, in
`app/core/catalog/image_models.json`: eine id, ein Name und ein Satz dazu, wann man
danach greift. Kein Listing-Endpunkt beantwortet diese Frage - `/v1/models` liefert
Chat-Modelle -, deshalb ist ein heute Morgen erschienenes Modell ein Katalogeintrag
statt ein Release. Ein Provider-Eintrag, den das SDK nicht ansteuern kann oder
dessen Zugangsdaten diese Capability nicht bauen kann, wird beim Lesen der Datei
verworfen - die Absicherung dagegen, dass in der Datei etwas Unzeichenbares oder
Unkonfigurierbares wächst.

Die beiden Provider benennen das Bildmodell an verschiedenen Stellen, und der
Katalog trägt auch das. Bei **Google** _ist_ das gewählte Modell das Bildmodell.
Bei **OpenAI** wird das Tool von einem Responses-Modell aufgerufen und zeichnet mit
dem gewählten, deshalb benennt der Eintrag diesen Aufrufer und die Wahl reist als
das eigene `model` des Tools. Keines von beidem ist eine Frage, die dem Autor
gestellt wird.

**Ein Spec, der vor dem Bestehen des Paares veröffentlicht wurde, läuft weiterhin.**
Früher war dies ein einziger aufgezählter String, der das SDK-Präfix trug
(`openai-responses:gpt-5.4`), und ein gespeicherter Spec hält das noch. Gegen die
beiden Felder gelesen, ist das ein unbekanntes Modell, deshalb normalisiert die
Konfiguration die alte Form beim Einlesen: Das Präfix benennt den Provider, und ein
Name, der der _Aufrufer_ statt eines zeichnenden Modells ist, löst auf das erste
Bildmodell dieses Providers auf. Nur dort, wo kein `provider` gespeichert war —
eine Bindung, die einen benennt, sagt beide Hälften.

`model` entscheidet außerdem, zu welchem Provider der API-Schlüssel gehört. Der
Schlüssel ist erforderlich — einen Agent zu veröffentlichen, der dies ohne
Schlüssel bindet, wird abgelehnt — und kommt aus den [Secrets](../secrets.md) der
Organisation, benannt durch die `secret_id` der Bindung. Jede andere Einstellung
ist optional; ungesetzt wendet der Provider seinen eigenen Standard an, sodass es
genügt, die Capability einzuschalten, um zu erzeugen.

**Sie hat Seiteneffekte.** Ein Bild zu zeichnen, gibt echtes Geld auf einem
Provider-Schlüssel aus und erzeugt Inhalte, die eine Person veröffentlichen kann,
deshalb ist jeder Aufruf ein Kandidat für das
[Genehmigungs-Gate](../governance.md) und kann pro Bindung gegatet werden.

**Ihre Ausgaben werden erfasst.** Das Bildmodell läuft als Subagent, dessen
Verbrauch auf das Konto des Runs gebucht wird, sodass Bildkosten genauso gegen ein
Budget zählen wie eine Modellanfrage. Bildmodelle sind in der Preis-Momentaufnahme
oft nicht bepreist; in dem Fall verbucht der Run den Aufruf mit null und markiert
seine Summe als unvollständig (`cost_is_partial`), statt die Ausgaben zu verbergen.

**Wohin das Bild geht.** Jedes erzeugte Bild wird **pro Organisation** gespeichert
und über [`GET /api/v1/generated/{filename}`](../architecture.md) zurückgeliefert,
begrenzt auf die eigene Organisation der aufrufenden Person — eine weitere Grenze
als bei einem Chat-Upload, das einem Nutzer gehört. Es wird bei der Conversation
erfasst, in der es entstand, und mit ihr gelöscht, gegen das Kontingent der
Organisation für erzeugte Medien gezählt und nach der Aufbewahrungsfrist gelöscht
([Konfiguration](../configuration.md#generated-media)). Über dem Kontingent
antwortet das Tool das, bevor es etwas ausgibt. Wenn der Agent zusätzlich einen
Workspace hat (die `sandbox`-Capability), wird dasselbe Bild dort unter `/output`
abgelegt, sodass ein späterer `execute`-Schritt damit bauen kann — ein PDF, eine
Folie, eine Seite zusammensetzen. Ein Agent ohne Workspace erzeugt und zeigt
Bilder trotzdem; er hat nur nichts, womit er damit bauen könnte.

## Sprachausgabe { #text-to-speech }

`generate_speech` — _Liest einen Text als Audioclip vor._

Liest einen Text über einen Sprach-Provider vor, den der Autor wählt, und verhält
sich wie die Bilderzeugung: Der Clip wird gespeichert, im Gespräch als Player
gezeigt und unter `output/` abgelegt, wenn ein Workspace offen ist (#2259).

Organisationsvorgaben sind optional. Unter **Organisation → AI & services → Text to speech** speichert ein Administrator Provider, Modell, Stimme und organisationsweit sichtbaren Vault-Schlüssel als eine Gruppe. Ein Agent übernimmt sie erst, wenn sein Autor **Use organization defaults** aktiviert; bestehende Agenten behalten ihre eigenen Einstellungen. Ein wartender Run behält seine aufgelöste Gruppe bei Änderungen der Vorgabe. Deaktiviertes Organisations-TTS oder ein entzogener Schlüssel verhindert die Sprachausgabe weiterhin. Ein Agent-Override verwendet seinen eigenen Provider und Schlüssel gemeinsam.

Der HTTP-Katalog enthält Eleven v4 über den Text-to-dialogue-Endpunkt mit Abschnitten von höchstens 2.000 Zeichen sowie Eleven v3 und Flash v2. Konversationsmodelle, die nur WebSocket unterstützen, benötigen einen anderen Transport und werden nicht für Audioclips angeboten.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `use_organization_defaults` | `false` | Provider, Modell, Stimme und Schlüssel der Organisation gemeinsam übernehmen; sonst dieses Binding verwenden |
| `provider` | `openai` | `openai`, `elevenlabs`, `google` |
| `model` | `gpt-4o-mini-tts` | Die Modelle dieses Providers aus `app/core/catalog/text_to_speech_models.json` |
| `voice` | die erste des Modells | Die Voreinstellung, mit der der Agent spricht; er darf pro Clip innerhalb von `voices` wechseln. Eine Katalogstimme für OpenAI und Gemini; eine ID aus Ihrer eigenen Stimmenbibliothek für ElevenLabs |
| `voices` | keine: jede Stimme des Modells | Bis zu 20 Stimmen, zu denen der Agent pro Clip wechseln darf, jede als `id` und, für eine Kontostimme, eine `note` mit bis zu 120 Zeichen, die sagt, wer es ist. Leer erlaubt jede Stimme des Modells - bei ElevenLabs jede Stimmen-ID im Konto |
| `output_format` | das erste des Providers | `mp3`, `wav` (Gemini liefert nur `wav`) |
| `max_characters` | `5000` | 1–10 000; der meiste Text, den ein Aufruf sprechen darf |

**Provider, Modelle, Stimmen und Preise sind Daten** in der Katalogdatei. Ein
Provider ist ein [Secret-Zweck](../secrets.md) mit einem einfachen API-Schlüssel -
ElevenLabs betreibt kein Chatmodell und ist deshalb ein Dienst im Vault statt ein
Modell-Provider -, und ein Eintrag ohne Zweck oder mit einer API-Form ohne Client
wird verworfen. OpenAIs ältere `tts-1` und `tts-1-hd` sprechen mit neun der
dreizehn Stimmen, deshalb werden Stimmen pro Modell aufgeführt.

**ElevenLabs-Stimmen gehören zum Konto.** Die gemeinsamen Standardstimmen laufen am
31.12.2026 ab, also führt der Katalog keine auf, und ein Binding nennt eine der
eigenen Stimmen des Kontos per ID; Veröffentlichen ohne sie wird abgelehnt.

**Die Stimme ist eine Voreinstellung; die erlaubten Stimmen sind die Grenze.**
`voice` ist die Stimme, mit der der Agent spricht, solange er keine andere
verlangt, und `voices` nennt die einzigen übrigen, zu denen er wechseln darf - für
einen Dialog oder für Erzähler und Figur. Leer erlaubt jede Stimme des Modells;
bei ElevenLabs jede Stimmen-ID im Konto, geklonte eingeschlossen, wovor der
Builder warnt. Die Stimmen erreichen das Modell als `enum` am Parameter `voice`
des Tools, mit der üblichen als Voreinstellung und der Beschreibung jeder Stimme
aus dem Katalog oder, für eine Kontostimme, der Notiz des Autors. Eine offene
Kontostimme ist freier Text, dessen Form geprüft wird. Eine aufgelistete Stimme,
die das Modell nicht hat, wird beim Veröffentlichen abgelehnt, und eine Stimme
außerhalb der Liste wird beim Aufruf an das Modell zurückgelenkt.

**Die Schlüsselauswahl zeigt die Schlüssel des gewählten Providers.** Das Secret
ist für jeden Provider erforderlich und als erforderlich deklariert, _wenn_
`provider` einer von ihnen ist - das sagt dem Builder, dass der Provider der Zweck
des Schlüssels ist.

**Ein langer Text ist ein Clip.** Ein Text über dem Limit des Modells pro Anfrage
wird an einem Absatz, einem Satz oder einem Wort geschnitten und der Reihe nach
gesprochen. MP3-Stücke werden aneinandergehängt; WAV wird von jedem Provider als
PCM mit 24 kHz angefordert und in einen Header gepackt. `instructions` - Ton,
Tempo, Akzent - erreichen die Modelle, die sie lesen (OpenAIs `gpt-4o-mini-tts`,
Gemini), und entfallen bei den übrigen.

**Das Budget wird mit dem Preis des Clips gefragt.** Sprache wird pro Zeichen
verkauft, also hält der Katalog einen datierten Preis pro Million Zeichen, und die
Kosten sind vor dem Aufruf bekannt. Ein Run, den der Clip über eine Grenze tragen
würde, wird abgelehnt; danach werden die Kosten gebucht, und bei einem Fehler
mittendrin auch die bereits gesprochenen Stücke. Token-abgerechnete Modelle werden
zu einem Preis pro Zeichen typischer Sprache geprüft. Gemini, das sein Audio als
rohes PCM liefert, wird danach aus dem Audio gebucht, das jedes Stück zurückgab -
Text-Tokens hinein und 25 Audio-Tokens pro Sekunde heraus -, sodass eine langsame
Sprechweise kostet, was der Provider dafür abrechnet. Ein datierter Preis gilt ab seinem Tag

- so ist die Verdopplung der Gemini-Preise am 01.01.2027 erfasst.

**Gebucht beim Sprechen, ein Clip nach dem anderen.** Jedes Stück eines langen
Textes wird gebucht, sobald sein Audio ankommt, sodass ein Fehler oder ein
abgebrochener Run mittendrin die zurückgekommenen Stücke trotzdem bucht. Die
Budget-Prüfung reserviert nichts, also führt das Tool einen Aufruf nach dem
anderen aus. `instructions` ist auf 1.000 Zeichen begrenzt, geht mit jedem Stück
an den Provider und wird nicht bepreist.

**Sie hat Nebenwirkungen**, aus denselben Gründen wie die Bilderzeugung: Sie gibt
Geld aus und erzeugt eine Aufnahme, die jemand veröffentlichen kann.

**Fehler gehen an den, der sie beheben kann.** Leerer Text, Text über
`max_characters` oder vom Provider abgelehnter Text geht an das Modell zurück,
ebenso ein Provider, der drosselt oder ausgefallen ist. Ein abgelehnter
Schlüssel, eine unbekannte Stimme und ein ausgeschöpftes Budget werden als
Ergebnis beantwortet, weil nur der Autor oder der Betreiber sie beheben kann; eine
vom Modell gewählte Stimme, die der Provider nicht kennt, geht an das Modell
zurück. Protokolliert wird nur der Fehlercode des Providers; sein Fehlertext
erreicht weder die Logs noch das Modell.

## Videoerzeugung { #video-generation }

`generate_video` — _Erzeugt ein kurzes Video aus einer schriftlichen Beschreibung._

Erzeugt einen kurzen Clip über einen Video-Provider, den der Autor wählt, und
verhält sich wie die Bilderzeugung: Der Clip wird gespeichert, im Gespräch als
Player gezeigt und unter `output/` abgelegt, wenn ein Workspace offen ist (#2260).
Er kann mit einem Bild beginnen - dem `filename`, den `generate_image` im selben
Run zurückgab, oder einem Pfad im Workspace, wo ein erzeugtes Bild auch unter
`output/` liegt -, erkannt an seinen Bytes, nicht am Namen. Ein Dateiname allein
erreicht nie die erzeugten Dateien der Organisation: Der Run muss das Bild selbst
gemacht haben.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `provider` | `google` | `google`, `byteplus`, `xai`, `alibaba`, `giky` |
| `model` | `gemini-omni-1.1-flash` | Die Modelle dieses Providers aus `app/core/catalog/video_models.json` |
| `resolution` | die erste des Modells | Die Voreinstellung; der Agent darf pro Clip eine andere verlangen, bis `max_resolution` |
| `max_resolution` | keine: jede, die das Modell rendert | Die höchste, die der Agent verlangen darf; mindestens `resolution` |
| `aspect_ratio` | das erste des Modells | Die Voreinstellung; der Agent darf jedes Seitenverhältnis verlangen, das das Modell rendert |
| `seconds` | 5 oder der nächste Wert des Modells | Im Bereich des Modells; für Gemini Omni abgelehnt, das selbst entscheidet |
| `max_seconds` | der längste Clip des Modells | Der längste Clip, den der Agent verlangen darf; für Gemini Omni abgelehnt |
| `audio` | Voreinstellung des Providers | Die Voreinstellung, an oder aus; der Agent darf pro Clip beides verlangen. Abgelehnt, wo der Ton des Modells feststeht |
| `alibaba_workspace` | keiner: der gemeinsame DashScope-Endpunkt | Nur Alibaba: die Workspace-ID in Model Studio, ein Host-Label; Wan wird dann unter `https://{workspace}.{region}.maas.aliyuncs.com/api/v1` aufgerufen |
| `alibaba_region` | `ap-southeast-1` | Nur Alibaba: `ap-southeast-1`, `us-east-1`, `eu-central-1`, `ap-northeast-1`, `cn-beijing`, `cn-hongkong` |
| `timeout_seconds` | `600` | 60–1800 |

**Was jedes Modell erzeugen kann, sind Daten.** Der Katalog nennt für jedes
Modell den Längenbereich, die Seitenverhältnisse, die Auflösungen, ob seine Clips
Ton haben und ob es mit einem Bild beginnen kann, und der Builder bietet nur das
an. BytePlus und Giky sind [Secret-Zwecke](../secrets.md) im Vault; Google, xAI und
Alibaba Cloud sind bereits Modell-Provider. OpenAI fehlt: Seine Video-API wurde
am 24.09.2026 abgeschaltet.

**Die Einstellungen sind Voreinstellungen; die höchste Auflösung ist die
Grenze.** Auflösung, Seitenverhältnis, Länge und Ton eines Bindings bekommt ein
Clip, sofern der Agent nicht pro Aufruf etwas anderes verlangt. Die Länge endet
bei `max_seconds`, das Seitenverhältnis bei dem, was das Modell rendert, und die
Auflösung bei `max_resolution`: leer darf der Agent jede Auflösung des Modells
verlangen, wovor der Builder warnt, weil die Auflösung den Preis einer Sekunde
bestimmt. Das Budget wird mit dem Preis der gewählten Auflösung geprüft.
Seitenverhältnis und Auflösung erreichen das Modell als `enum` mit der üblichen
als Voreinstellung, und Ton wird nur angeboten, wo das Modell ihn optional macht.

**Ein Clip ist ein Job, auf den gewartet wird wie auf ein Bild.** Gemini antwortet
in der Anfrage selbst; BytePlus, xAI, Alibaba und Giky nehmen einen Job an, der
abgefragt wird. In beiden Fällen wartet der Aufruf eine Minute oder mehrere,
höchstens `timeout_seconds`. Ein Job darüber hinaus wird abgebrochen, wo der
Provider es erlaubt - bei BytePlus und Giky, solange er wartet -, und der Aufruf wird beantwortet statt
wiederholt, weil xAI und Alibaba keinen Abbruch dokumentieren und den Job noch
fertigstellen und abrechnen können. Der Clip wird heruntergeladen, bevor die
Adresse des Providers abläuft, und der Schlüssel geht nie an einen Speicher-Host.

**Das Budget wird mit dem Preis des Clips gefragt.** Jeder Provider rechnet pro
Sekunde ab, zu einem Satz, den die Auflösung bestimmt, also hält der Katalog einen
datierten Preis pro Sekunde und Auflösung. Ein Run, den der Clip über eine Grenze
tragen würde, wird abgelehnt; danach wird die Länge gebucht, die der Provider
meldet. Gemini Omni bestimmt seine Länge selbst und meldet keine, also wird ein
Clip dort zur längsten Länge des Modells bepreist und gebucht.

**Sie hat Nebenwirkungen**, aus denselben Gründen wie die Bilderzeugung, und
stärker: Ein Clip ist der teuerste einzelne Aufruf, den ein Agent macht.

**Fehler gehen an den, der sie beheben kann.** Ein leerer Prompt, eine Länge oder
ein Seitenverhältnis, die das Modell nicht macht, und ein Bild, das sich nicht
lesen lässt, gehen mit einem Hinweis an das Modell zurück, ebenso ein Provider,
der drosselt oder ausgefallen ist. Ein abgelehnter Schlüssel, ein aufgebrauchtes
Budget, ein Prompt, den die Inhaltsrichtlinie des Providers abgelehnt hat, und ein
Job über dem Zeitlimit werden als Ergebnis beantwortet: ein Wiederholungshinweis
bei einer Ablehnung würde zu ihrer Umgehung einladen. Ein Job über dem Zeitlimit
oder einer, der mit dem Lauf abgebrochen wird, wird mit seiner Schätzung gebucht,
sobald seine Anfrage den Provider erreicht haben kann, weil der Provider ihn noch beenden und abrechnen kann.
Ein Clip, der erstellt, aber nicht abgerufen werden konnte, wird ebenfalls gebucht
und als Ergebnis beantwortet statt an das Modell zurückgegeben: ein zweiter
Versuch würde erneut abgerechnet. Ebenso ein Job, den der Aufruf nach der Annahme
durch den Provider aus den Augen verliert - eine Statusabfrage wird abgelehnt oder
scheitert so, dass sich eine Wiederholung nicht lohnt, ein Status ist nicht
lesbar, oder eine Job-ID passt in keine Adresse -, weil er noch erstellt und abgerechnet werden kann.

**Giky ist Opt-in, für ein Team, das Video bereits über ein Giky-API-Konto
abrechnet.** Es bietet Wan 3.0 (`wan-3-0`), 2 bis 30 Sekunden in 480p, 720p oder
1080p, mit optionalem Ton, aus Text oder aus einem Startbild zum selben Preis.
Giky nimmt ein Bild nur per Adresse an, also wird ein Startbild zuerst in Gikys
temporären Speicher hochgeladen, und der Task nennt die signierte Adresse, die
zurückkommt. Ein fehlgeschlagener Upload, oder einer, nach dem weniger als 30
Sekunden des Zeitlimits bleiben - zu wenig für jeden Clip -, beendet den Aufruf,
bevor ein Task existiert, also wird nichts gebucht. Ein Aufruf reicht höchstens
einen Task mit eigenem `Idempotency-Key` ein und reicht ihn nie erneut ein. Ein
Task in `needs_review` wird abgeglichen und ist nicht fehlgeschlagen: Der Aufruf
fragt ihn weiter ab und wird beim Zeitlimit wie jeder andere Job über dem Limit
beantwortet und gebucht. Ein wartender Task, dessen Abbruch Giky bestätigt,
wurde nie abgerechnet und bucht nichts. Eine 5xx-Antwort auf die Einreichung
kann den Task trotzdem angelegt haben, also wird er wie eine Anfrage gebucht und
beantwortet, deren Antwort verloren ging. Ausgaben werden nur aus einem Task mit
`succeeded` gelesen und ohne den Schlüssel abgerufen. Der Katalogpreis für
Auflösung und Länge ist die Schätzung, mit der das Budget gefragt wird. Nennt
der Task ein abgerechnetes `billed_usd`, wird dieser Betrag statt der Schätzung
gebucht, auch wenn der Clip danach nicht abgerufen werden kann. Solange es null
ist, ist die Rechnung unbekannt und die Schätzung bleibt gebucht.

## Coding Agent { #coding-agent }

**Persönliche Cloud-Konten.** Verbinde unter **Settings → Profile → Coding accounts** einen Anthropic-API-Schlüssel/Claude-Setup-Token, OpenAI-API-Schlüssel oder eine neue ChatGPT-Anmeldung und aktiviere die Nutzung ausdrücklich für diese Organisation. Wähle in Coding agent **Private cloud task with my account**. Nur selbst gestartete, authentifizierte Web/API-Chat-Aufgaben dürfen das Konto nutzen; Zeitpläne, Kanäle, API-Schlüssel und Identitätswechsel nicht. Andere Mitglieder können es nicht ausleihen.

Jede benannte persönliche Sitzung behält einen privaten benutzergebundenen Container, der einmal mit einer begrenzten Quellkopie initialisiert wird (500 Dateien, 1 MiB je Datei, 16 MiB insgesamt; keine Symlinks, Plattform- oder Cache-Ordner). Der Abschlussbericht nennt Konto und Snapshot; Diff und ZIP erscheinen im Chat. Quelldateien ändern sich nicht automatisch. Entzogener Kontozugriff bricht die Arbeit ab. Eine externe ChatGPT-Freigabe lässt sich zusätzlich in den ChatGPT-Einstellungen widerrufen. Bestehende Organisationsschlüssel und freigegebene lokale CLI-Anmeldungen bleiben getrennt. Aktualisiere API und Worker nach `0290_personal_coding_accounts.py` gemeinsam.

Private Cloud-Aufgaben können bei jedem Aufruf von `run_coding_agent` zwischen `harness=claude_code` und `harness=codex` wählen; ohne Angabe gilt der Standard-Code-Agent. Beide können über denselben Agenten gleichzeitig in getrennten Sitzungscontainern und Konten arbeiten. Das konfigurierte Modell gilt für den Standard; der andere Coding-Agent verwendet sein eigenes Standardmodell. Jedes Konto behält eine exklusive Anmeldedatensperre, sodass Aufgaben mit demselben Konto in einer zeitlich begrenzten Warteschlange warten.

Ein fehlendes oder deaktiviertes Konto wird weder durch einen Organisationsschlüssel noch durch ein fremdes Konto ersetzt. Codex wird für schreibgeschützte Containeraufgaben abgelehnt. Der Organisations-Sandboxmodus bleibt an den konfigurierten Coding-Agenten und dessen Zugangsdaten gebunden.

Benannte private Cloud-Sitzungen behalten getrennte native CLI-Verläufe und Dateien innerhalb derselben Unterhaltung und Kontofreigabe. Ein neuer Name kopiert die aktuellen Quellen; derselbe Name setzt bestehende Dateien fort. `fresh_session` setzt den CLI-Verlauf zurück und behält Dateien. Sandbox-Ablauf bei Inaktivität kann eine Sitzung beenden. Fehlgeschlagene Aufgaben mit unbestätigter Bereinigung werden verworfen; wähle nach verlorenem Zustand ausdrücklich einen neuen Namen. Änderungen der Kontofreigabe, Trennung, Mitgliedschaftsentzug sowie Löschen von Agent, Unterhaltung, Benutzer oder Organisation stellen entfernte Bereinigung in die Warteschlange. Wende `0342_personal_coding_sessions.py` an und aktualisiere API und Worker gemeinsam.

Der persönliche Cloud-Modus akzeptiert nur private Quell-Workspaces. Er verweigert Projekte, Agenten-/Kanal-Workspaces, Gruppenchats und zur Bearbeitung freigegebene Unterhaltungen, bevor Anmeldedaten geladen oder Dateien kopiert werden. Ein privater Zielcontainer macht von Mitarbeitern kontrollierten Quellcode nicht vertrauenswürdig. Nutze für gemeinsame Projektarbeit den organisationsseitig konfigurierten Coding-Modus. Die Schwärzung der Ausgabe schützt Anmeldedaten nicht vor ausführbarem Quellcode.

`run_coding_agent` — _Hand a software task to the coding agent, which works on it in the sandbox until done._

Übergibt Softwarearbeit an **Claude Code** oder **Codex**, die im eigenen
[Sandbox](../sandbox.md) des Agent laufen. Ein gewöhnlicher Agent mit Shell kann
Code bearbeiten; ein Coding-Harness kann es besser, und so erreicht ein Agent eines.
Das Harness ist ein eigener Agent: Der Agent übergibt ihm eine ganze Aufgabe, es
arbeitet, bis sie erledigt ist, und der Chat zeigt es bei der Arbeit. Ein anderer
Agent erreicht einen Coding Agent über gewöhnliche [Delegation](#delegation), wie
jeden Spezialisten.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `harness` | `claude_code` | `claude_code` (ein Anthropic-API-Key oder ein Claude-Abo-Token), `codex` (ein OpenAI-API-Key oder eine ChatGPT-Anmeldung) |
| `access` | `edit` | `edit` ändert Dateien und führt Befehle aus; `read_only` liest den Code und antwortet (Claude Code oder Codex auf diesem Computer) |
| `model` | Standard des Harness | Claude Opus, Sonnet oder Haiku 5.5 für Claude Code; GPT-5.6 Sol, Terra, Luna oder GPT-5.3 Codex für Codex |
| `base_url` | direkt Anthropic | Nur Claude Code: ein Gateway, das die API von Anthropic spricht, etwa `https://openrouter.ai/api`, dessen Key dann im Vault liegt, [für diese Adresse gespeichert](../secrets.md#where-a-key-may-be-sent). Entfällt, sobald Codex gewählt ist |
| `timeout_minutes` | 15 | 1–60, pro Aufgabe |
| `runs_on` | `sandbox` | `sandbox` führt die Aufgabe in der Sandbox des Agenten mit einem Schlüssel aus; `this_computer` führt sie im Ordner aus, den eine Person auf ihrem eigenen Computer in der Desktop-App gewählt hat, mit der Anmeldung, die der Agent schon hat, ohne Schlüssel |

**Ein Tool, und das Binding entscheidet, was es darf.** Bei `edit` bearbeitet das
Harness jede Datei und führt jeden Befehl im Sandbox aus, mit abgeschalteten eigenen
Rückfragen (`--dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox`):
Niemand sitzt an seinem Terminal, und die Grenze ist der Container, für den beide
Schalter dokumentiert sind. Bei `read_only` läuft Claude Code im
Planmodus ohne jedes Tool, das schreibt - ohne seine Bearbeitungstools und ohne Shell -
und liest mit Read, Grep und Glob; es weiß, dass nichts anderes freigegeben werden
kann. Nicht einmal lesende Befehle: Keine Liste von Befehlspräfixen hält eine Shell
schreibgeschützt, denn `git log --output=<Datei>` passt auf `git log` wie jeder
Lesezugriff. Codex in einem Container hat kein `read_only`: Sein
Nur-Lesen-Modus ist ein eigener Sandbox, der im Container des Agent nicht startet,
und das Veröffentlichen lehnt die Kombination ab. Ob ein Mensch vor jeder Aufgabe Ja
sagt, ist die **Freigabe durch einen Menschen** der Capability, auf **Immer fragen**
gesetzt. Der Builder wählt diesen Modus für neue Bindings; bestehende behalten ihre Politik. Es gibt keinen
Tools-Tab: Das eine Tool ist die Capability.

**Benannte Sitzungen.** Jede Aufgabe nennt eine `session` - `main`, wenn sie keine nennt. Derselbe Name setzt die bisherige Arbeit dieser Sitzung in der Unterhaltung fort; ein neuer Name öffnet eine weitere, und unabhängige Sitzungen laufen nebeneinander, wenn der Agent das Tool mehrmals gleichzeitig aufruft. `fresh_session` beginnt eine Sitzung neu. Auf diesem Computer kann eine Sitzung außerdem ihren `harness` wählen - Claude Code oder Codex, mit der Anmeldung dieses Computers - und einen `folder` innerhalb des Chat-Ordners, sodass zwei Projekte oder beide Harnesses gleichzeitig arbeiten. Organisations-Sandboxaufgaben bleiben an den konfigurierten Coding-Agenten gebunden. Private Cloud-Sitzungen können beide Coding-Agenten über das eigene Konto der Person wählen.

**Auf diesem Computer.** Setze `runs_on` auf `this_computer`, um den installierten Harness über das [Agent Client Protocol](https://agentclientprotocol.com) zu nutzen. Die Desktop-App startet einen fest versionierten Adapter mit `npx`; der Server spricht ACP. Wähle einen Ordner mit Vollzugriff in **Arbeiten auf** und bestätige jeden Start nativ. Der Ordner ist ein Arbeitsverzeichnis, keine Betriebssystem-Sandbox. Der Harness verwendet seine eigene Anmeldung; ein Vault-Schlüssel ist optional. Berechtigungsanfragen folgen `access`; die Freigabe gilt einmal pro Aufgabe. Claude read-only deaktiviert Bypass und Schreibwerkzeuge; lokales Codex wählt seinen nativen Lesemodus.

Weitere Aufgaben laden dieselbe Unterhaltungssitzung; `fresh_session` beginnt ausdrücklich neu. Korrekturen unterbrechen den ACP-Turn und setzen dieselbe Sitzung nach bestätigtem Stopp fort. Sitzungskennungen bleiben außerhalb des Repositorys und werden beim Trennen gelöscht. Unbepreiste Abonnementaufgaben, auch gestartete fehlgeschlagene Aufgaben, machen die Run-Kosten zur Untergrenze. Siehe [Desktop-App](../desktop.md#coding-agents-on-this-computer).

**Man sieht ihm bei der Arbeit zu.** Das Harness wird im Sandbox im Hintergrund
gestartet (`claude -p --output-format stream-json` oder `codex exec --json`), und
seine Ereignisdatei wird alle anderthalb Sekunden gelesen. Jeder Schritt erreicht den
Chat, während er geschieht, in einem eigenen Panel unter dem Zeichen von Claude Code
oder Codex, wie die einer Delegation: die gelesene Datei, die Bearbeitung, der
ausgeführte Befehl, was es dazwischen sagt. Am Ende enthält das Ergebnis des Aufrufs
die Antwort, jeden Schritt und die geänderten Dateien. Bei einer Aufgabe über
`timeout_minutes` und einer, die ein Mensch stoppt, wird die ganze Prozessgruppe
gestoppt. Im Hintergrund heißt auch, dass eine Aufgabe nicht an der Obergrenze des
Sandbox-Dienstes für einen Befehl abgeschnitten wird.

**Was sie geändert hat, als Diff.** Bei `edit` in einer Unterhaltung wird der
Workspace vor der Aufgabe und danach erneut erfasst, in einen eigenen Git-Speicher
der Aufgabe unter `/tmp` - nie in das Repository, das jemand geklont hat, dessen
Index und Historie unberührt bleiben. Das Panel listet dann die Dateien, die die
Aufgabe hinzugefügt, geändert, gelöscht oder umbenannt hat, und darunter die Hunks
jeder Datei, mit **Patch kopieren**; eine Aufgabe, die nichts geändert hat, sagt das.
Auch eine fehlgeschlagene oder abgelaufene Aufgabe behält ihren Diff. Ausgelassen
werden die eigenen Ordner der Plattform `.agenticos/`, `skills/` und `tool_output/`,
Werkzeugordner wie `.git`, `.venv` und `node_modules` sowie Dateien über 1 MiB, es sei
denn, sie waren zu Beginn der Aufgabe kleiner. Der Patch wird bis 256 KiB und 500 Dateien gespeichert und dort
markiert, wo er abgeschnitten wurde.

**Wer den Diff liest.** Er wird mit der Unterhaltung gespeichert und mit demselben
Zugriff gelesen wie ihr Transkript, also sieht ihn jeder, der den Chat lesen darf;
wird der Chat gelöscht, verschwindet er mit. In einem Sandbox, den mehrere Chats
teilen, sieht eine Aufgabe, die gleichzeitig mit einer anderen läuft, auch deren
Änderungen in ihrem Diff. Eine Aufgabe auf diesem Computer zeichnet keinen Diff auf.

**Diese Aufgabe rückgängig machen.** Neue Aufgaben können reguläre Dateien nur
wiederherstellen, wenn ihr vollständiger Snapshot in einem isolierten
Unterhaltungs-Workspace entstand. Snapshots mit Projekt-, Agent-, Kanal- oder
Benutzerumfang bleiben schreibgeschützt, weil sie Arbeit anderer Unterhaltungen
enthalten können. Du brauchst aktuellen Bearbeitungszugriff; kein Run darf im
Workspace schreiben. Inhalt und Ausführungsmodus jeder Datei müssen dem Zustand
nach der Aufgabe entsprechen. Ein Konflikt lehnt die gesamte Aktion ab und nennt
die Dateien. Andere Dateien sowie Git-Index und Git-Verlauf bleiben unverändert.

Die Rücknahme ist nicht verfügbar, wenn einer der Snapshots eine nicht erfasste
übergroße Datei, einen unlesbaren Pfad oder einen nicht unterstützten Dateityp
findet, auch wenn der Pfad unverändert erscheint. Der erfasste Diff bleibt lesbar.
Plattform- und Werkzeugordner bleiben bewusst außerhalb der Snapshot-Abdeckung.

Die Aktion reiht einen dauerhaften Job ein und reserviert den Workspace. Das
Panel zeigt Fortschritt und eindeutige Ablehnungen. Bei unbekanntem Ergebnis
bleibt die Reservierung bestehen; **Erneut versuchen** prüft vor dem Schreiben,
ob die Dateien bereits wiederhergestellt wurden. Ein Absturz oder eine verlorene
Antwort kann die Rücknahme deshalb nicht unbemerkt doppelt anwenden. Der Worker
prüft den Zugriff erneut und protokolliert den Erfolg.

Die Aktion stellt nur Dateien wieder her; Unterhaltung und Aufgabenbericht
bleiben erhalten. Sie benötigt Git und Python 3 und lehnt abgeschnittene,
bereinigte, ältere reine Anzeige-Snapshots, verknüpfte Dateien und aktuelle
Dateien über 2 MiB ab. Ein entfernter oder verschobener Workspace wird nicht ersetzt.

**Anzahl geänderter Dateien.** Panel und Nachrichtenfuß verwenden den gespeicherten
Änderungssatz, einschließlich Shell-Änderungen und der Anzahl nicht aufgelisteter
Dateien. Nur Aufgaben ohne Änderungssatz nutzen die Dateiliste des Harness;
neue Berichte geben diese Pfade relativ zum Workspace an.

**Die Aufgaben einer Unterhaltung setzen eine Sitzung fort.** Die Sitzungs-ID des
Harness liegt im Sandbox neben der Arbeit, unter `.agenticos/coding-agent/`, eine je
Unterhaltung, sodass die zweite Aufgabe in einem Chat weiß, was die erste gelesen hat -
und ein Chat setzt nie die Sitzung eines anderen fort, in einem Sandbox, den mehrere
teilen: dem eines Projekts oder einem, der einer Person oder einem Agent gehört. Das Modell übergibt
`fresh_session`, um neu zu beginnen, und eine Sitzung, die der Sandbox nicht mehr
hat, beginnt von selbst neu, einmal.

**Was es braucht.** Die Capability `sandbox` auf dem Backend `service` mit
erlaubten Shell-Befehlen — alles andere lehnt das Veröffentlichen ab — und eine
Runtime mit installiertem Harness: Die Runtime `workbench` fixiert Claude Code
2.1.288 und Codex 0.160.0. Die Zugangsdaten kommen über die `secret_id` des
Bindings aus dem Vault und erreichen den Befehl über seine Umgebung, nie auf dessen
Befehlszeile. In einem [Projekt](../projects.md), das seine Dateien ohne Container
hält, gibt es keine Shell; dort wird der Coding Agent in Runs weggelassen, und der
Agent erfährt, warum.

**Ein Key oder ein Abo.** Claude Code nimmt einen Anthropic-API-Key oder das Token,
das `claude setup-token` für ein Claude-Pro- oder -Max-Abo ausgibt, als Key
gespeichert — erkannt an seinem Präfix `sk-ant-oat`; es meldet sich nur bei Anthropic
an, nicht bei einem Gateway. Codex nimmt einen OpenAI-API-Key oder eine
ChatGPT-Anmeldung über **Sign in with ChatGPT**, dieselbe, die ein
[Modellprofil](../models.md) nutzt. Für eine Aufgabe wird die Anmeldung in eine
`auth.json` in einem eigenen Codex-Verzeichnis dieser einen Aufgabe (`CODEX_HOME`)
außerhalb des Workspace geschrieben und danach entfernt - zwei gleichzeitig laufende
Aufgaben teilen sich nie eines, und die Sitzungen, die Codex fortsetzt, werden je
Unterhaltung daneben gehalten. Von Codex erneuerte Tokens
werden über dasselbe Secret zurückversiegelt. Alles, was Codex ausführt, kann diese
Datei lesen, darum wird die Anmeldung nur für eine Person übergeben, die sie selbst im
Vault sehen darf - den Agent auszuführen ist nie ein Weg zum Abo eines anderen -,
und nur in einer Sandbox, die keine Aufgaben anderer teilen: Im Container eines
Projekts, einer Sandbox auf Agent-Ebene oder einem jemandem zum Bearbeiten geteilten
Chat läuft die Aufgabe einer anderen Person als
derselbe Benutzer und könnte sie lesen.
Ein API-Key ist etwas anderes: Er gehört dem Agent, wie das Token eines Bots in
Slack, also nutzt ihn jeder Run, wer auch immer gefragt hat - und alles, was eine
Aufgabe ausführt, kann ihn lesen. Binde einen Key, den alle teilen dürfen, die den
Agent ausführen dürfen. Die Arbeit auf
einem persönlichen Abo unterliegt den Bedingungen von Anthropic und OpenAI für diese
Pläne, die das auf einem geteilten Deployment womöglich nicht erlauben.

**Der Key passt zum Harness.** Die Auswahl bietet Claude Code nur Keys an, die für
Anthropic gespeichert sind, und Codex nur OpenAI-Keys und ChatGPT-Anmeldungen. Ein
als `custom` gespeicherter Key passt zu beiden, ebenso der schon gebundene. Die
Veröffentlichung lehnt einen Key ab, der für einen anderen Anbieter gespeichert
ist, und nennt die, die das Harness annimmt: Ein OpenAI-Key an Claude Code würde
veröffentlicht und dann bei jeder Aufgabe scheitern. Ist `base_url` gesetzt,
gehört der Key dem Gateway - OpenRouter, LiteLLM oder einem anderen -, daher nimmt
Claude Code dort jeden Key an.

**An einen Coding Agent delegieren.** Ein Delegierter, der `sandbox` selbst bindet,
läuft in einem frischen Workspace im Speicher ohne Shell, sodass ein per Delegation
erreichter Coding Agent sein Harness nirgends starten kann. Geben Sie dem
delegierenden Agent die Capability `sandbox` auf einer Sandbox-Verbindung und nehmen
Sie `sandbox` in _Capabilities, die Delegaten erben_ der Delegation auf: Der Coding Agent
arbeitet dann im Container des Elternteils, und die Dateien, die er schreibt, sind
die, die der Elternteil sieht.

**Seine Kosten werden gemessen.** Beide Harnesses melden ihre Tokens pro Modell; sie
werden wie jede Modellanfrage im Ledger des Runs gebucht, und das Budget wird vor
jeder Aufgabe geprüft. Codex nennt in seinen Ereignissen kein Modell, daher wird
seine Nutzung ohne gesetztes `model` ohne Preis gebucht und die Kosten des Runs als
unvollständig markiert. Ebenso gebucht wird eine Aufgabe, die endet, bevor ihr
Harness meldet, was sie verbraucht hat - fehlgeschlagen, abgelaufen oder gestoppt.

## Einen Befehl beobachten { #monitor }

`start_monitor`, `list_monitors`, `stop_monitor` — _Einen lange laufenden Befehl beobachten und seine Ausgabe erfahren, sobald sie erscheint._

Lässt einen Agenten einen lange laufenden Befehl starten - einen Test-Watcher, einen Log-Tail, einen Build, eine CI- oder Deploy-Abfrage - und seine Ausgabe erfahren, ohne nachzufragen. Der Befehl läuft losgelöst im Arbeitsbereich des Laufs, seine Ausgabe geht dort in eine Datei. Vor jeder Modellanfrage werden die neuen Zeilen gelesen, mit den optionalen Wörtern `match` gefiltert (getrennt durch `|`, Groß- und Kleinschreibung egal; einfacher Text, kein regulärer Ausdruck) und als flüchtige Notiz ans Ende der Anfrage gesetzt, wie eine Steuerungserinnerung, sodass nichts in den Gesprächsverlauf geschrieben wird. Eine Beobachtung, die endet, wird mit ihrem Exit-Code gemeldet.

| Tool | Was es tut |
| --- | --- |
| `start_monitor` | Startet `command` mit optionalem `label` und `match`; höchstens vier laufen gleichzeitig |
| `list_monitors` | Listet die Beobachtungen mit Zustand, Exit-Code, Anzahl passender Zeilen und den letzten zehn |
| `stop_monitor` | Beendet eine Beobachtung und die Prozesse, die sie gestartet hat |

**Eine Beobachtung lebt so lange wie der Lauf.** Jede Beobachtung wird am Ende der Runde beendet, sodass ein Befehl nie die Runde überlebt, die ihn verlangt hat. Nötig ist eine dauerhafte Sandbox-Shell. Die Desktop-Shell beendet ihre Prozesse nach jedem Befehl; das Tool lehnt Beobachtungen dort vor dem Prozessstart ab. Was ein beobachteter Befehl ausgibt, sind Daten, keine Anweisungen, und der Agent wird darauf hingewiesen. Füge **Human approval** hinzu, um vor dem Start eines Befehls zu fragen.

## Git für GitHub { #github-git }

`git_clone`, `git_fetch`, `git_push` — *GitHub-Repositories mit git klonen, holen und pushen, als die Person, die mit dem Agenten spricht.*

Führt git in der [Sandbox](../sandbox.md) des Agenten gegen github.com aus, mit der GitHub-Verbindung, die die Person für sich selbst auf der Seite MCP-Server angelegt hat. Ein ganzer Branch wird in einem Aufruf übertragen, und nichts vom Code läuft durch das Modell. Ein Push über die GitHub-MCP-Werkzeuge lässt das Modell dagegen jede Datei als Werkzeugargumente wiederholen. Die Arbeit im Klon geschieht mit gewöhnlichen Shell-Befehlen: bearbeiten, `git add`, `git commit`, `git checkout -b`. Pull Requests werden weiterhin mit den GitHub-Werkzeugen geöffnet.

| Werkzeug | Was es tut |
|---|---|
| `git_clone` | Klont `owner/name` nach `directory` und checkt optional `branch` aus |
| `git_fetch` | Holt jeden Branch des `origin` eines Klons nach `origin/<name>` |
| `git_push` | Pusht einen lokalen `branch` auf den gleichnamigen Branch von `origin`, optional mit `force`, und gibt die Adresse zurück, von der aus sich ein Pull Request öffnen lässt |

| Konfiguration | Standard | Werte |
|---|---|---|
| `push_approval` | `every_push` | `every_push`: Wenn `git_push` menschliche Freigabe braucht, fragt jeder Push. `protected_branches`: Nur ein Push auf einen geschützten Branch und jeder Force-Push fragen |
| `protected_branches` | `main`, `master` | Die exakten Branch-Namen, die unter `protected_branches` weiterhin fragen. Der Standard-Branch des Repositorys wird nicht erkannt; trage ihn ein, wenn er nicht `main` oder `master` heißt |

**Wessen Konto.** Das der Person, für die der Lauf spricht, dieselbe Person, die eine persönliche MCP-Bindung verwendet; ein Delegat erhält es ebenfalls, doch git läuft nur in der Sandbox seines Elternlaufs, weil der eigene Arbeitsbereich eines Delegaten keine Shell hat. Eine Routine, ob geplant oder ausgelöst, erhält keines, auch wenn sie als ihr Ersteller läuft. Ebenso wenig erhält es ein Lauf in einem Raum oder einer, der Texte anderer Personen zitiert, etwa eine Antwort in den Kommentaren eines Datensatzes. Auch ein API-Schlüssel ohne `mcp:personal:use` und ein Kanal-Absender ohne verknüpftes Konto haben niemanden, für den sie sprechen könnten, und die Werkzeuge sagen das, statt zu laufen. Ein API-Schlüssel mit `mcp:personal:use` spricht für seinen Inhaber: Der Schlüssel bleibt bei einem Lauf, der auf eine Freigabe wartet, und wird vor jeder Verwendung des Tokens erneut geprüft. Wer ihn widerruft, stoppt git so wie persönliches MCP. Ohne funktionierende GitHub-Verbindung sagen sie, wo man eine anlegt.

**Wie das Token geschützt wird.** Es wird entsiegelt, wenn ein Aufruf es braucht, und erreicht git nur über die Umgebung dieses Aufrufs, als `Authorization`-Header, der auf `https://github.com/` beschränkt ist. Es erscheint nie in einer Befehlszeile, in einer Datei oder in dem, was das Modell liest, und aus der Ausgabe von git wird es entfernt. Jeder Aufruf führt das `/usr/bin/git` des Systems aus, findet Programme nur in Systemverzeichnissen und entfernt die git-eigenen Variablen der Sandbox. Er schaltet die git-Konfiguration der Person und des Systems, Hooks, Credential-Helper, Rückfragen, die Rekursion in Submodule, die automatische Wartung und jedes Transportprotokoll außer HTTPS ab. `git_fetch` und `git_push` holen und pushen direkt an die GitHub-Adresse, und der Name eines Remotes darf nur Buchstaben, Ziffern, `.`, `_` und `-` enthalten, sodass kein nach dieser Adresse benanntes Remote den Aufruf umleiten kann. Sie lehnen ein Repository ab, dessen `origin` nicht auf github.com liegt. Sie lehnen auch eines ab, dessen git-Konfiguration etwas anderes setzt als das, was git und die gewöhnliche Arbeit schreiben (Remotes, Branches, Name und E-Mail der Person und einige Formatierungsoptionen), weil andere Einstellungen ein Programm ausführen oder das Token anderswohin senden können. Ein Repository, das über `objects/info/alternates` Objekte aus einem anderen Repository leiht, wird ebenfalls abgelehnt. Die Werkzeuge lehnen einen Arbeitsbereich ab, den Läufe anderer Personen mitbenutzen.

**Was bleibt.** Während ein git-Aufruf läuft, ist das Token in der Sandbox. Alles, was der Agent zuvor in derselben Sandbox ausgeführt hat, kann es dann lesen: Ein weiterlaufender Prozess kann die Umgebung des Aufrufs lesen, und eine Sandbox, die als root läuft, wie es ein fertiges Image tun kann, kann git selbst ersetzen. Text in einem geklonten Repository kann den Agenten dazu bringen. Die geplante stärkere Lösung ist ein Proxy außerhalb der Sandbox, der das Token zu Anfragen an github.com hinzufügt, sodass es die Sandbox nie erreicht. Bis dahin gib der Verbindung ein fein granuliertes Token, das auf die Repositories beschränkt ist, an denen der Agent arbeitet, niemals ein klassisches Token mit Zugriff auf alle.

## Visuals { #visuals }

`draw` — _Zeichnet im Gespräch: ein Diagramm, eine Karte, einen Ablauf, eine Erklärung, eine 3D-Szene._
`revise_visual` — _Ändert ein Visual durch exakte Ersetzungen, ohne es neu zu zeichnen._
`list_visuals` — _Listet die IDs und Titel der Visuals dieses Gesprächs auf._
`read_visual` — _Liest ein Visual dieses Gesprächs, wie es jetzt ist, mit angewendeten Überarbeitungen._
`preview_visual` — _Prüft ein Visual dieses Gesprächs: Screenshot und Renderdiagnose._

**Vor dem Speichern prüfen.** `preview_visual(visual_id, width=1000, appearance="light")`
rendert die Zeichnung mit Überarbeitungen und Bildern, ohne sie zu veröffentlichen.
Die Breite liegt zwischen 240 und 1600 Pixeln, das Farbschema ist `light` oder
`dark`; 390 prüft die Telefonansicht. Zurück kommen Renderfehler, Konsolenwarnungen,
Richtlinienverstöße und blockierte Anfragen sowie ein bis zu 2400 Pixel hoher
Screenshot. Zuschnitt und Zeitüberschreitung werden genannt. Jede Diagnoseliste
enthält höchstens zehn Einträge.

Die Bereitstellung benötigt `ARTIFACT_RENDER_CDP_URL` und das Backend-Extra `browser`.
Ohne Renderer erklärt das Tool, weshalb kein Screenshot vorliegt. Mit
`preview_screenshot: false` erhält ein Modell ohne Bilderkennung weiterhin den
Bericht. Der Quelltext wird neu gerendert; aktuelle Eingaben der Person in der
Chat-Vorschau werden nicht gelesen.

Zeichnet im Chat selbst. `kind` ist `svg` für Diagramme und Illustrationen,
`mermaid` für Flussdiagramme, Sequenzen und ER-Diagramme oder `html` für alles
Interaktive - Schieberegler, `<canvas>`, three.js, eine Karte. Der mitgelieferte Skill `visual-design` trägt den Stil und fünf Vorlagen, und der
Builder bindet ihn, zusammen mit Charts, wenn Visuals eingeschaltet wird.

**Es wählt zuerst die Form.** Nicht jede Antwort ist eine Zeichnung. Der Text des
Tools und der Skill sagen dem Modell, eine Tatsache als Text zu beantworten, genaue
Werte als Markdown-Tabelle und Zahlen zum Ansehen mit `create_chart` - sodass
„jetzt als Diagramm“ eine Tabelle in ein natives Diagramm verwandelt - und zu
zeichnen, wenn die Person verstehen soll, wie etwas funktioniert, ein Werkzeug für
den Moment nutzen oder Orten auf einer Karte folgen will. Der Skill sagt auch, wie
eine Zeichnung aussehen soll, damit sie für die Antwort gemacht und nicht generiert
wirkt: ein großes Thema, Raum statt Kästen, nur die Farben des Themes, keine Pills,
Schatten oder Verläufe.

**Eine Zeichnung kann das Gespräch fortsetzen.** `agenticos.followUp(text)` in einer
Zeichnung bittet darum, die Wahl der Person als ihre nächste Nachricht zu senden -
_Diesen Stopp planen_, _Diese Zahlen verwenden_. Die Konsole zeigt den Text unter
der Zeichnung und sendet ihn erst, wenn die Person auf _Senden_ klickt; eine Bitte
ohne Klick dahinter wird verworfen. Siehe
[Folgenachrichten](../artifacts.md#visuals).

**Karten.** `lib/agenticos-map-2.js` zeichnet eine Reiseroute - nummerierte Pins
der Reihe nach und die Linie dazwischen, sofort alle gezeigt und auf Wunsch einzeln
gesetzt, auf einer Karte im Verhältnis 16:9 zur Breite der Seite, und eine Karte
pro Stopp - auf dem Kachelserver, den `VISUAL_MAP_TILES` nennt, oder auf einem
Deployment ohne einen als Umriss der Stopps. Die Anweisungen der Capability sagen
dem Modell, welcher Fall vorliegt, damit es keine Straßen verspricht, die es nicht
zeigen kann.

**Es erscheint, während es geschrieben wird.** Die Zeichnung ist das Argument
`content` des Aufrufs. Die Konsole liest es aus den gestreamten Argumenten und gibt
es in einen Rahmen unter der Nachricht, sodass SVG und HTML auf dem Bildschirm wachsen
und Mermaid bei jeder vollständigen Zeile neu zeichnet. Skripte laufen einmal, wenn der
Aufruf vollständig ist: bis dahin wird das Markup ohne Skripte und `on*`-Attribute
gezeigt, sodass eine halb geschriebene Szene nie startet.

**Es lebt im Gespräch.** Das Transkript speichert den Tool-Aufruf der Zeichnung,
damit sie beim Neuladen oder Teilen des Gesprächs erneut gerendert wird. Die
Startanweisungen nennen bis zu 20 der neuesten Visuals. `list_visuals` liefert
die IDs und Titel aller Zeichnungen und Überarbeitungen im Gespräch. Dazu gehören
auch Aufrufe, die im aktuellen Lauf vor der Kontextkomprimierung abgeschlossen
wurden. Mit `read_visual` lässt sich der Quelltext vor dem Bearbeiten abrufen.
Bei einer unbekannten ID gibt das Tool einen Hinweis und verbraucht keinen
Wiederholungsversuch.

**Das Modell erfährt, wie es gerendert wurde.** Während jemand im Web-Chat zusieht,
meldet die Konsole die Skriptfehler, fehlgeschlagenen Ladevorgänge und abgelehnten
Anfragen jeder Zeichnung, und `draw` wartet bis zu zehn Sekunden auf diesen Bericht,
bevor es antwortet - so behebt das Modell eine kaputte Zeichnung mit `revise_visual` im
selben Turn. Sieht niemand zu, antwortet es sofort und sagt, dass die Zeichnung nicht
geprüft wurde.

**Überarbeitungen** sind exakte Ersetzungen, dieselbe Regel wie bei den Edits von
`publish_artifact`, und jede ist ein eigenes Visual unter der Nachricht, die sie gemacht
hat. Eine Zeichnung, die für eine App zu groß ist (`ARTIFACT_MAX_BYTES`), ein SVG, das
nicht ein einzelnes `<svg>`-Element ist, oder eine, die etwas von einer anderen Website
lädt, ist ein Retry, der sagt, was zu ändern ist.

**Bilder.** `images` bringt bis zu sechs Bilder in eine Zeichnung, jedes unter
einem Namen, den die Zeichnung als `{{image:NAME}}` verwendet: ein an das Gespräch
angehängtes Bild, eine Datei im Workspace oder eine `https://`-Adresse. Eine
Adresse funktioniert nur für einen Agent, der das Web bereits liest - mit
eingeschaltetem `web_fetch` oder `browser_use` - und nur auf einem Host, den einer
von beiden lesen würde: ihre `allowed_domains` und `blocked_domains` begrenzen
auch die Bilder, und der Download darf nicht auf einen anderen Host umgeleitet
werden. Jedes Bild hat höchstens 2 MiB, und ein Visual trägt nur die Bilder, die
seine Zeichnung noch verwendet, über alle Revisionen höchstens sechs.

**Es hat die Isolation einer App.** Der Rahmen ist die App-Sandbox - ein opaker
Origin, `connect-src 'none'`, nichts Entferntes außer dem Bibliothekssatz des
Deployments, der jetzt three.js, Mermaid und Leaflet enthält, und dem eigenen
Kachelpfad des Deployments. Siehe [Visuals](../artifacts.md#visuals).

## Apps { #artifacts }

`export_artifact` speichert die aktuell veröffentlichte Version als echte PDF-Datei im Workspace. Der isolierte Renderer unterstützt A4-Berichte und 16:9-Browserpräsentationen, behält die Zugriffs- und Zielgruppenprüfung der Vorschau bei und verweigert nicht verfügbare gebundene Daten. Renderer und Extra `browser` müssen konfiguriert sein. Dateien erhalten eindeutige Namen und sind auf 50 Seiten und 20 MB begrenzt. Siehe [Designressourcen](../skills.de.md#design-resources).

`publish_artifact` — _veröffentlicht eine fertige Seite — einen Bericht, ein
kleines Dashboard, eine Zusammenfassung — unter einem stabilen Link._
`read_artifact` — _liest die aktuelle Version einer Seite, die dieser Agent
veröffentlicht hat, so wie sie geschrieben wurde._
`list_artifacts` — _listet die Seiten auf, die dieser Agent veröffentlicht hat
und die dieser Run öffnen darf, die neueste zuerst._
`preview_artifact` — _zeigt eine veröffentlichte Seite so, wie jemand sie beim
Öffnen sähe: ein Bild und was schiefgegangen ist._
`share_artifact` — _bittet darum, eine Seite, die Sie veröffentlicht haben, mit
mehr Personen zu teilen; das teilt selbst nichts._

Veröffentlicht ein in sich geschlossenes HTML- oder Markdown-Dokument als
[App](../artifacts.md): eine geteilte Ressource mit einem Besitzer, einer
Sichtbarkeit und Grants, die im Browser unter einem Link geöffnet wird, der
bleibt. Eine Einstellung: `preview_screenshot` (standardmäßig an) übergibt dem
Modell das Bild, das eine Vorschau zeichnet; schalten Sie sie für ein Modell aus,
das keine Bilder lesen kann.

**Der Name ist die Identität.** `(organization, agent, environment, name)` wählt
die App aus, sodass der nächste Run desselben Agents, der `weekly-report`
veröffentlicht — aus einem Chat, einem Zeitplan oder der API —, derselben App
eine Version hinzufügt, statt einen zweiten Link anzulegen. Die Umgebung kommt vom
Run, also veröffentlicht ein Run in `staging` eine eigene Seite. Identische Bytes
fügen keine Version hinzu und antworten mit `unchanged`.

**Woher die Seite kommt.** `path` liest eine Datei aus dem Workspace des Runs über
dessen eigenes Backend, funktioniert also überall, wo die Capability `sandbox`
funktioniert; `content` nimmt die Seite inline für einen Agent ohne Workspace;
`edits` sind exakte Ersetzungen, angewendet auf die Version, die `read_artifact`
geliefert hat, und eine Veröffentlichung dazwischen lehnt sie ab, statt sie zu
überschreiben. Genau eines der drei. Ein falscher Aufruf — mehr als eines, keines,
ein Name außerhalb von `^[a-z0-9][a-z0-9-]{0,63}$`, eine unbekannte Endung, eine
leere oder zu große Seite, eine Ersetzung, die keine oder mehrere Stellen trifft —
ist ein Retry, der nennt, was zu ändern ist. Ein Lesen, das die
Berechtigungsregeln des Workspace ablehnen, und eine Seite, die die Person des
Runs nicht öffnen darf, sind Ergebnisse, keine Retries.

**Zurücklesen.** `read_artifact` liefert eine Kopfzeile (Version, Format, Größe)
und den Quelltext, bei 100.000 Zeichen abgeschnitten, was die Kopfzeile sagt. Es
öffnet nur, was die Person des Runs in der Konsole öffnen darf, und nichts in einem öffentlichen Widget, einem Embed, einem Zeitplan oder einem
Ereignis-Trigger, wo keine identifizierte Person zuhört.

**Auflisten.** `list_artifacts` liefert JSON: die Seiten dieses Agents in der
Umgebung des Runs, die neueste zuerst und höchstens 50, mit `total`, jede mit
Name, Titel, Version, Format, Bindings, Sichtbarkeit, öffentlichem Link,
Veröffentlichungszeit, `url` in der Konsole und `may_edit` (ob eine
Veröffentlichung unter diesem Namen aus diesem Run sie aktualisiert). Gelesen wird
als die zuhörende Person, nach der Listenregel der Konsole; in einem Gruppenchat
werden nur Seiten der ganzen Organisation aufgeführt, nie eine, die nur diese
Person erreicht. Wo keine identifizierte Person zuhört, wird nichts aufgeführt.

**Vorschau.** `preview_artifact` zeichnet die aktuelle Version 1280 Pixel breit
und höchstens 2400 hoch in einem Browser, den der Betreiber bereitstellt
([`ARTIFACT_RENDER_CDP_URL`](../configuration.md#published-artifacts)), mit Daten,
die als die zuhörende Person gelesen werden. In einem Gruppenchat öffnet es nur
eine Seite der ganzen Organisation und zeichnet sie ohne Daten; ebenso für einen
Run, für den niemand einsteht, etwa einen, den ein Webhook oder ein Formular
gestartet hat. Es liefert einen Textbericht (Daten je Binding, nicht abgefangene Fehler, Konsolenfehler,
Ablehnungen der Policy, abgelehnte Anfragen, Dialoge, die Warnungen beim
Veröffentlichen) und das Bild als Bildteil. Jede Anfrage des Renderings
beantwortet die API oder lehnt sie ab. Ohne Renderer oder das Extra `browser`
oder nach einer Frist von 15 Sekunden kommt der Bericht allein und sagt, warum.
[Die Seite sehen](../artifacts.md#seeing-the-page-preview) hat den Rest.

**Ohne Seiteneffekte.** Eine erste Veröffentlichung ist privat für die Person,
für die der Run lief, und nur eine Person erweitert, wer sie liest; das
Genehmigungs-Gate würde also nur den geplanten Bericht parken, für den das hier
existiert. Ein Autor, der jede erneute Veröffentlichung einer geteilten Seite
genehmigt haben möchte, setzt `tool_approval` auf `publish_artifact`.

**Die Seite hat kein Netzwerk.** Sie wird in einem opaken Origin unter einer
`sandbox`-Policy mit `connect-src 'none'` ausgeliefert, und der Tool-Text sagt dem
Modell, seine eigenen Daten einzubetten und Diagramme aus dem
[Bibliothekssatz](../artifacts.md#the-library-set) des Deployments statt aus einem
CDN zu laden. Siehe
[wie die Seite isoliert wird](../artifacts.md#how-the-page-is-isolated).

**Wie eine Seite aussieht.** Die Capability fügt den Anweisungen des Agents einen
kurzen, statischen Seitenvertrag hinzu: das Grundgerüst, die meistgenutzten
Klassen des Kits, Lucide-Icons statt Emoji und `AO.records` für gebundene Daten.
Bietet der Run den Skill `artifact-pages` ungeladen an, ist die erste vollständige
HTML-Seite des Runs ein Retry, der das Modell bittet, ihn zu laden und neu zu
bauen; einmal pro Run, und beim letzten Versuch wird die Seite stattdessen mit
diesem Hinweis veröffentlicht. Jede veröffentlichte HTML-Seite wird geprüft, und
die `warning` des Ergebnisses führt auf, was falsch aussieht, ein Problem pro
Zeile - siehe
[den Seitenvertrag und die Warnungen beim Veröffentlichen](../artifacts.md#the-page-contract-and-the-publish-warnings).
Eine Warnung hält eine Veröffentlichung nie auf.

**Live-Daten.** `bindings` an `publish_artifact` binden eine HTML-Seite an
Tabellendaten, als `{name: query}`. Eine Abfrage nennt eine `table` (ID oder exakter
Name, aus `list_tables`) oder eine gespeicherte `view` (ID oder exakter Name, aus
`list_views`), nie beides, und `fields`, das jeden Namen, den die Seite liest, per
ID oder Label einer Spalte zuordnet. Optional: `filters` (`[{column, op, value}]`,
alle müssen zutreffen, zu denen einer Ansicht hinzugefügt; eine Auswahl per Label),
`sort` (`{by, direction}`) und `limit` (höchstens und standardmäßig 1.000), die die
der Ansicht ersetzen. Die Filter und die Sortierung einer Ansicht werden beim
Veröffentlichen der Seite **kopiert**, und spätere Änderungen an der Ansicht ändern
nichts; ihre `visible_columns` und `group_by` werden ignoriert, und eine Ansicht
mit Freitextsuche oder mit einem Filter auf eine nicht mehr vorhandene Spalte wird
abgelehnt. Ohne `bindings` bleiben die aktuellen der Seite erhalten; `{}` entfernt
sie.

Der Spec des Agents muss Lesezugriff auf die Tabelle freigeben, und die Person
hinter dem Run muss jede Tabelle lesen können, die die Abfrage erreicht,
verknüpfte eingeschlossen. Die Seite ruft `agenticos.onData(render)` auf, das mit
den ersten Daten und bei jeder Aktualisierung läuft; `agenticos.data` ist ein
Promise auf die ersten Daten. **Alle, die die Seite öffnen, lesen dieselben
Datensätze, gelesen mit dem Zugriff ihres Besitzers**, sobald der Besitzer das
Teilen bestätigt hat; binden Sie nur, was alle sehen dürfen. Ein Binding, das nicht
ausgeliefert werden kann, kommt als `unavailable` an. Namen folgen
`^[a-z_][a-z0-9_]{0,63}$`, höchstens 5 Bindings mit je 50 Feldern.
[Live-Daten](../artifacts.md#live-data) nennt die Grenzen.

**Das Ergebnis der Veröffentlichung.** Es gibt jede Abfrage in Worten wieder -
`table`, `filters`, `sort`, `limit` und jedes Feld mit dem, was es liest (`Status
(single_select)`, `Pay band: formula over Salary, Level`) - oder `kept` für ein
übernommenes Binding; dieses Echo ist das, wozu der Besitzer einwilligt, deshalb
prüft der Agent es. `consent` sagt, wo die Daten der Version stehen (`not_needed`,
`pending`, `consented`, `declined`, `withdrawn`), und `audience` sagt, was alle
anderen sehen, solange sie wartet: „the audience still sees v2 until Alex
confirms“. Eine `pending`-Version muss die Person in der Konsole bestätigen; der
Agent sagt es ihr. Eine neue Seite ist privat für die Person, für die der Run
lief.

**Aktionen.** `actions` an `publish_artifact` deklariert bis zu fünf Workflows, die die
Knöpfe der Seite starten lassen dürfen, als `[{workflow, label}]` - ein Workflow per ID oder
exaktem Namen und das, wie die Seite ihn nennt. Jeder muss in der
[Workflows](#workflows)-Capability des Agents gebunden sein, live sein und aus **Manual**
oder **API request** gestartet werden, und die Person hinter dem Run muss ihn ansehen und
ausführen dürfen; einen, den die Person nicht erreicht, weist die Plattform ab, als wäre er
nicht gebunden, und einen archivierten oder nicht von Hand startbaren, den sie erreicht,
weist sie mit Namen ab. Ohne `actions` bleiben die bisherigen erhalten, `[]` entfernt sie,
und ein Run ohne Person dahinter kann sie nicht ändern. Das Ergebnis führt in `actions`
jede nach Name und Label auf, oder `kept`. Der Agent startet nichts: Der Betrachter
bestätigt jeden Run in der Konsole, und er läuft als er. Die Seite ruft `AO.run` auf. Siehe
[Aktionen](../artifacts.md#actions).

**`share_artifact(name, visibility?, people?)`.** Bittet darum, eine Seite zu
teilen. Es teilt nie etwas und wird **nicht** durch eine Tool-Freigabe abgesichert:
Es stellt eine `audience`-[Anfrage](../artifacts.md#share-requests) als die Person
des Runs - der eigene Run des Besitzers eingeschlossen - und antwortet „Waiting for
Alex to approve in the page's Share dialog“. Der Besitzer antwortet in der Konsole,
als er selbst angemeldet. `visibility` ist `team` oder `org`, ein `public` gibt es
nicht, und `people` sind Mitglieder per vollem Namen oder E-Mail und Gruppen per
Namen, jeweils auf Leseebene angefragt; ein Name, der auf niemanden oder auf
mehrere passt, wird gemeldet, nie geraten. Ein Run ohne Person dahinter und die
Seite eines Gruppenchats, die nicht für die ganze Organisation gilt, können nicht
anfragen. Es ist `side_effecting=False`: Der Aufruf wendet nichts an.

**Ein Run ohne Person.** Eine Seite mit Bindings veröffentlicht nur ein Run, der
für ein Mitglied handelt: das angemeldete Mitglied (Web-Chat, HTTP-API), ein
verknüpfter Absender in einem Kanal oder der Ersteller eines Zeitplans. Der
Besucher eines Widgets, eines Embeds oder einer gehosteten Seite, ein nicht
verknüpfter Absender in einem Kanal, die Zustellung eines Ereignis-Triggers eines
Agents (GitHub, E-Mail, Webhook-Relay) und ein Workflow-Run, den ein öffentlicher
Eingang zugelassen hat, oder irgendein Run in der Kette eines solchen Runs
veröffentlichen keine gebundene Seite. Ein Autor, der jede erneute
Veröffentlichung einer gebundenen Seite genehmigt haben möchte, setzt
`tool_approval` auf `publish_artifact`. Ein Run ohne Person darf eine gebundene
Seite nur unverändert erneut veröffentlichen, und die Veröffentlichung eines Editors
wird abgelehnt, wenn der Besitzer der Seite eine Tabelle, die sie erreicht, nicht
lesen kann.

## Delegation { #delegation }

`task` — _übergibt ein in sich geschlossenes Stück Arbeit an einen der
Spezialisten dieses Agents._
`check_task`, `wait_tasks`, `list_active_tasks` — _eine laufende verfolgen._
`send_message_to_subagent`, `soft_cancel_task`, `hard_cancel_task` — _eine steuern
oder stoppen._ Diese sechs werden nur angeboten, wenn eine Delegation im
Hintergrund erreichbar ist — ein Agent mit reinem `sync` bekommt keine davon.
`create_agent`, `delegate` — _ein Spezialist, den das Modell sich selbst
schreibt, wenn der Autor es erlaubt._
`answer_subagent` — _deklariert, und keinem Modell angeboten._

Ein Agent übergibt einen Teil einer Aufgabe an einen anderen, jeder auf seinem
eigenen Modell mit seinem eigenen Wissen und seinem eigenen Schrittlimit, namentlich
angesprochen. Es gibt zwei Formen von Delegierten, und der Unterschied entscheidet,
wie geprüft, versioniert und abgerechnet wird — [Konzepte](../concepts.md#delegate-vs-inline-specialist)
ist der Ort, an dem das erklärt wird. An welche _veröffentlichten_ Agents dieser
delegieren darf, steht nicht in dieser Konfiguration: Es ist `subagents` auf der
obersten Ebene des Specs, wo die Veröffentlichungsprüfung, der YAML-Export und das
Berechtigungsmodell es alle sehen können.

| Konfiguration | Standard | Bereich |
| --- | --- | --- |
| `inline` | keine | Spezialisten, die in diesem Agent definiert sind |
| `mode` | `sync` | `sync`, `async`, `auto` |
| `allow_questions` | `false` | eine synchrone Delegierte darf die Person des übergeordneten Agents fragen |
| `allow_dynamic` | `false` |  |
| `max_depth` | 1 | 1–3 |
| `max_fanout` | 3 | 1–10 |
| `max_result_chars` | 2000 | 200–20000 |
| `allow_any_agent` | false | Andere zugängliche Agenten verwenden |
| `delegate_without_asking` | false | Routinearbeit ohne Rückfrage delegieren |
| `share_with_delegates` | keine | Capability-ids, an die dieser Agent selbst gebunden ist, außer `subagents` |

`allow_any_agent` löst optional zu Beginn jedes Laufs weitere veröffentlichte Agenten dieser Organisation auf, die die Person ausführen darf, unter `agent-<slug>`. Explizite Pins bleiben erhalten, Vorfahren werden ausgeschlossen, use-Freigaben und API-Key-Grenzen gelten weiter. Routinen und Beobachtungen verwenden die Delegierten aus ihrer Zugriffsprüfung. Anonyme Läufe und Läufe im Namen des Herausgebers erhalten keinen Katalog. Standardmäßig ausgeschaltet; große Kataloge erhöhen Vorbereitung und Kontext.

`delegate_without_asking` lässt den Agenten Routinearbeit an einen passenden Delegierten übergeben, ohne die Person vorher zu fragen; seine Antwort sagt, wer was getan hat. Entscheidungen, die der Person zustehen, gehen weiterhin an sie zurück, und eine Aktion, die eine Freigabe braucht, wartet weiterhin darauf. Der eingebaute AgenticOS-Agent wird damit eingeschaltet ausgeliefert, was ihn zum Stabschef macht; schalte es auf seiner Delegationskarte aus, damit er vor jeder Übergabe fragt.

**Der Modus ist die Entscheidung des Autors, nicht die des Modells.**

Das `task`-Tool der Bibliothek nimmt ein `mode`-Argument entgegen, das auf `sync`
voreingestellt ist, deshalb sind „das Modell hat sich zum Warten entschieden“ und
„das Modell hat nichts gesagt“ derselbe Aufruf. Es gibt keine Möglichkeit, sowohl
eine Einstellung als auch eine Wahl zu ehren, und die Einstellung wurde geprüft.

Also wird das Argument unterwegs ersetzt, und `auto` ist die Art, wie ein Autor
die Entscheidung bewusst abgibt. `auto` wird _vor_ dem Start der Delegation
aufgelöst, denn ob ein Panel offen bleibt, nachdem der übergeordnete Agent
geantwortet hat, hängt von der Antwort ab.

Eine angeheftete Delegierte oder ein Spezialist darf den Modus für sich selbst
überschreiben — ein langsamer Rechercheur ist der Fall, der sich im Hintergrund
zu laufen lohnt. Die Instruktionen **markieren diese Delegierte** dann neben ihrem
Namen: Ein einzelner Satz, der den konfigurierten Modus angibt, war ein
Versprechen, das die überschreibende Delegierte dann brach, indem er dem Modell
eine Antwort ankündigte und ihm eine Task-id gab.

**Einem Agent mit reinem `sync` wird keines der sechs Task-Lebenszyklus-Tools
angeboten.** Jedes von `check_task`, `wait_tasks`, `list_active_tasks`,
`send_message_to_subagent` und den beiden Abbrüchen nimmt eine Task-id entgegen
oder berichtet über sie, und eine `sync`-Delegation liefert die Antwort und sonst
nichts — es gibt keine id zum Weitergeben. Sie werden also nur angeboten, wenn eine
Hintergrund-Delegation erreichbar ist: der Modus `async` oder `auto`, eine
Delegierte, die eines von beiden bevorzugt, oder die Erlaubnis, Spezialisten zu
erfinden. `sync` ist der Standard, das ist also die übliche Konfiguration, und sechs
zurückgehaltene Tool-Beschreibungen sind sechs, für die das Modell nicht mehr in
jedem Zug bezahlt. `task` bleibt — ein `sync`-Agent delegiert weiterhin.

**Fan-out und Verschachtelung sind Obergrenzen, keine Fehler.**

Jenseits von `max_fanout` kommt die nächste Delegation als Tool-Ergebnis zurück,
auf das das Modell reagieren kann — warten oder die Arbeit selbst erledigen —, denn
eine Taktgrenze sollte keinen Run beenden.

`max_depth` zählt Delegationsebenen **einschließlich der des konfigurierten Agents
selbst**: 1 heißt, dieser Agent delegiert und seine Delegierten nicht; 2 erlaubt
eine verschachtelte Ebene.

An der Grenze wird eine Delegierte _ohne_ die Delegations-Capability gebaut statt
mit einer, die nur ablehnen kann. Ein Tool, das immer „keine Delegierten verfügbar“
antwortet, ist eine Beschreibung, für die das Modell in jedem Zug bezahlt und die
es trotzdem versucht.

Es gibt bewusst keine 0. Delegation abzuschalten heißt, die Bindung zu
deaktivieren, und eine zweite Schreibweise desselben Schalters ist eine, die der
ersten widerspricht.

**Und jeder Agent im Baum wird an seinem eigenen `max_depth` gemessen, nicht an dem
der Wurzel.** Eine Delegierte bekommt den _niedrigeren_ Wert aus dem, was der Baum
noch übrig hat, und dem, was ihr eigener Spec erlaubt — eine für drei Ebenen
konfigurierte Wurzel, die an einen Agent delegiert, dessen Autor 1 gewählt hat,
bekommt eins: Diese Delegierte delegiert und ihre Delegierten nicht, genau so, wie
ihre eigenen Prüfer es gelesen haben. Eine Obergrenze, die ein Aufrufer
erweitern könnte, wäre keine, und der Grund, eine Delegierte auf eine Version
anzuheften, ist, dass die Entscheidungen ihres Autors gelten, wenn jemand anderes
sie aufruft.

**Eine synchrone Delegation kann anhalten, um eine Person zu fragen, und wird an
Ort und Stelle fortgesetzt.** Ein gegatetes Tool darin parkt den gesamten Run; es
zu genehmigen, setzt diese Delegierte dort fort, wo sie stehen geblieben ist,
statt erneut zu delegieren — und genau das lässt die Genehmigung für den Aufruf
gelten, den die prüfende Person tatsächlich gesehen hat.
[Governance](../governance.md) beschreibt die Form des gespeicherten Zustands und
warum ein erneuter Lauf anders antworten würde.

**Eine Hintergrund-Delegation kann nicht anhalten, um eine Person zu fragen.**

Ein gegatetes Tool darin wird abgelehnt statt geparkt, und die Ablehnung sagt dem
Modell, es solle diese Arbeit stattdessen mit `mode="sync"` delegieren.

Der Grund ist keine Richtlinie, sondern die **Lebensdauer**. Der Genehmigungskanal
schließt über die Datenbanksitzung der Anfrage, und eine Hintergrund-Delegation
überdauert den Tool-Aufruf, der sie gestartet hat — bis sie fragen wollte, ist also
nichts mehr da, womit sich die Frage schreiben ließe.

Eine Hintergrund-Delegation, die trotzdem aussetzt — eine Form, die die Bibliothek
als nicht zustellbar dokumentiert —, wird mit derselben Meldung als `failed`
festgehalten. Die Alternative wäre eine Task, die „läuft noch“ meldet, solange der
Prozess lebt: ihre Ausgaben niemandem zugeordnet, ihr Fan-out-Platz nie
freigegeben und das von einer Oberfläche geöffnete Panel nie geschlossen.

**Eine synchrone Delegierte darf die Person des übergeordneten Agents fragen, wenn
`allow_questions` gesetzt ist.**

Standardmäßig aus: Ein Spezialist arbeitet autonom und sagt es, wenn er nicht
konnte.

Eingeschaltet bekommt eine Delegierte, deren Modus sync ist, das `ask_parent`-Tool
der Bibliothek, und eine Frage, die sie stellt, wird über den eigenen
`ask_user`-Kanal des Runs beantwortet — von der Person, die den Tool-Aufruf des
übergeordneten Agents ohnehin schon hält — und niemals vom Modell.

Es ist die Entscheidung des Autors, weil die Frage einen Namen trägt, den der
Autor veröffentlicht hat. Ein Spezialist, den das Modell _erfindet_, fragt
nie, was auch immer hier steht: Instruktionen, die ein Modell vor einem Moment
geschrieben hat, sind nicht die des Autors, um sie einer Person vorzulegen.

Nur sync. Eine Hintergrund-Delegation hat eine Task-id zurückgegeben, und es ist
niemand mehr da, der antworten könnte, und `auto` kann zu einer solchen werden.

Eine vorgefertigte Delegierte zu erreichen, brauchte eine Änderung stromaufwärts.
[subagents-pydantic-ai#76](https://github.com/vstorm-co/subagents-pydantic-ai/pull/76)
ehrt `can_ask_questions` für einen vom Aufrufer gelieferten Agent, was hier
jede Delegierte ist — damit ist die synchrone Hälfte von
[#184](https://github.com/vstorm-co/agenticos/issues/184) erledigt.

**`answer_subagent` wird keinem Modell angeboten.**

Es beantwortet eine Frage, auf der eine _Hintergrund_-Delegierte geparkt hat, und
keine Delegierte hier parkt auf einer: Eine synchrone Frage geht über `ask_user` an
eine Person und nie über dieses Tool, und einer asynchronen Delegierten wird
`ask_parent` gar nicht erst gegeben. Die einzig mögliche Antwort des Tools ist
daher „diese Delegation wartet auf keine Antwort“.

Es bleibt **deklariert**, denn ein Tool, das in der Deklaration fehlt, kann weder
von der Genehmigungsrichtlinie gegatet noch von einer Bindung umbenannt werden, und
diese Hälfte des Versagens ist still.

Es wird **aus der angebotenen Menge herausgefiltert**, denn die andere Hälfte ist
eine Beschreibung im Kontext jedes Zugs, die eine Aktion beschreibt, die nicht
stattfinden kann — und Tool-Beschreibungen sind der stärkste Prompt in diesem
Produkt.

Das Tool wird erst erreichbar, wenn die Hintergrund-Hälfte von
[#184](https://github.com/vstorm-co/agenticos/issues/184) beantwortet ist: dort, wo
das eigene Modell des übergeordneten Agents antwortet, während nichts es
verpflichtet hinzusehen, und die Delegierte auf einem Fan-out-Platz blockiert, den
das Ende des Zuges abbricht.

**`wait_tasks` kürzt, und sagt das.** Das Ergebnis einer abgeschlossenen Task wird
bei `max_result_chars` abgeschnitten, mit einer ausdrücklichen Markierung, die auf
`check_task` verweist, das immer den vollständigen Text zurückgibt. Die Markierung
ist die tragende Hälfte: Ein stiller Schnitt liest sich als kurze Antwort, und ein
Orchestrator, dem ein halber Bericht gereicht wurde, delegiert Arbeit erneut, die
er schon hat.

**Die Delegation abzuschalten heißt, die Bindung zu deaktivieren, nicht eine Zahl
zu senken.** Eine deaktivierte Bindung ist keine Delegation: Es wird nichts gebaut,
also liest nichts die Pins oder die Spezialisten, die sie mitführt — und die
Veröffentlichung wird dann für einen Agent abgelehnt, der immer noch Delegierte
benennt, denn ein Pin, den nie jemand aufrufen wird, ist Konfiguration, die sich
wie eine Entscheidung liest und nichts tut.

**Ohne jede gebundene Delegierte steuert diese Capability nichts bei** — sie wird
nicht angehängt, genauso wie `knowledge` ohne Collections nicht angehängt wird.
Zehn Tools, die nur ablehnen können, sind zehn Tools im Kontext jedes Zuges.

**Drei sind als handelnd deklariert**, und ein Autor stellt sie mit
`tool_approval` hinter ein Gate: `send_message_to_subagent`, `soft_cancel_task` und `hard_cancel_task`. Das Steuern
ändert mitten im Run, was eine Delegierte tut, und jeder der beiden Abbrüche
vernichtet Arbeit, die bezahlt und nicht geliefert wurde. `task` hat bewusst keine
Seiteneffekte, was sich einen Moment lang falsch liest: Was eine Delegierte _tut_,
wird vom eigenen Spec der Delegierten gegatet, über dasselbe Genehmigungs-Gate, das
dieser Run benutzt — die Delegation zusätzlich zu gaten hieße also, jemanden um
Genehmigung zu bitten, bevor die Arbeit, die vielleicht Genehmigung braucht,
überhaupt vorgeschlagen wurde. Wer das trotzdem will, hat eine
`tool_approval`-Überschreibung.

**Einer Delegierten werden die Capabilities des übergeordneten Agents nicht
geliehen.** Sie läuft auf ihrem eigenen Spec plus dem, was
`share_with_delegates` benennt, eine id nach der anderen — ein Spezialist, der
still die Zugangsdaten des übergeordneten Agents erhielte, wäre der leise Weg um
das herum, was diesem gewährt wurde. Die Veröffentlichung lehnt eine geteilte id
ab, an die der übergeordnete Agent selbst nicht gebunden ist, denn zu verleihen,
was man nicht hält, ist eine Konfigurationszeile, die sich wie eine Entscheidung
liest und nichts tut. In der Praxis existiert das für `sandbox`: Es zu teilen, ist
die Art, wie ein Rechercheur `/workspace/notes.md` schreibt und ein Autor es
liest. Eine Delegierte, die `sandbox` bindet, _ohne_ dass ihr der des übergeordneten
Agents geteilt wurde, bekommt den In-Memory-Workspace, denn nur der Run öffnet
einen.

**`subagents` kann nicht geteilt werden**, und es ist die eine id, bei der „hält
der übergeordnete Agent es“ niemals ablehnen könnte — ein Agent, der irgendetwas
teilt, hält es per Definition.

Geteilt landet die Bindung des übergeordneten Agents bei einer Delegierten, die
keine bindet, und die Laufzeit liest dann die Spezialisten, `allow_dynamic`,
`max_fanout`, `max_depth` und die Teilungsliste des _übergeordneten_ Agents, als
hätte der Autor der Delegierten sie gewählt.

Die Veröffentlichung lehnt das ab, und die Laufzeit streicht es außerdem aus der
Teilungsliste, sodass auch ein vor dieser Regel gespeicherter Spec eine Delegierte
nicht erweitern kann.

Ob eine Delegierte überhaupt delegieren darf, beantwortet ihr eigener Spec, und wie
tief sie gehen darf, ebenfalls — begrenzt durch das, was der Baum über ihr übrig
hat.

Das Teilen ist außerdem der einzige Weg zu einer
[MCP-Verbindung](../mcp.md) für einen Inline-Spezialisten, der selbst gar keine
binden kann: Eine Verbindung ist organisationsweite Konfiguration, und sie über
einen Spezialisten zu erreichen, den niemand veröffentlicht hat, ist die falsche
Tür. Binden Sie sie am übergeordneten Agent und benennen Sie sie hier.

**`create_agent` und `delegate` werden nur unter `allow_dynamic` angeboten.** Ein
Tool, das in der Deklaration einer Capability fehlt, kann weder von der
Genehmigungsrichtlinie gegatet noch von einer Bindung umbenannt werden, und die
gefährliche Hälfte davon ist still — deshalb sind alle zehn deklariert, und eine
Standardkonfiguration bietet sieben an.

Was der Schalter einbringt, ist ein Spezialist, den das Modell selbst schreibt:
Instruktionen und ein Modell, und sonst nichts.

Er wird über dasselbe `build_agent` gebaut, über das ein Inline-Spezialist
kommt, auf dem gemeinsamen Budget-Guard des Runs und dessen Genehmigungskanal,
sodass seine Anfragen bepreist und gegen das von jemandem gesetzte Cap gezählt
werden.

Das ist der ganze Grund, warum es dafür eine **Factory** brauchte statt eines
Schalters. Ein Spezialist, den die Bibliothek für sich selbst gebaut hätte, säße
außerhalb des Modellkatalogs dieses Deployments, seines Vaults und seines
Budget-Guards — eine nicht erfasste Anfrage, womöglich an einen Provider, für den
die Organisation keinen Schlüssel hält. Die Factory ist das, was sie stattdessen
durch diese Plattform zurückleitet.

!!! note "Ein Spezialist, der kein Modell benennt, wird abgelehnt"

    Vor `subagents-pydantic-ai` 0.2.18 führte die Bibliothek einen
    Standard-Modellstring mit, aus dem ein modellloser Spezialist kompiliert
    wurde. 0.2.18 hat diesen Rückfall entfernt, und diese Plattform lehnt es noch
    früher ab, in `DelegatingToolset._refuse_dynamic`.

Das Modell darf nur ein Modell benennen, für das die Organisation ein Profil hat,
und die Ablehnung nennt die Liste.

Ein Profil auf der
[ChatGPT-Anmeldung](../models.md#running-on-a-chatgpt-subscription) einer Person,
oder eines, dessen erste drei Fallbacks eine erreichen, steht nur dann auf der Liste,
wenn der Spec des Agents genau dieses Profil nennt - sein eigenes Modell, das eines
Reviewers, eines Inline-Spezialisten oder einer eingeschalteten Capability -, denn
eine Anmeldung ist das Abonnement einer Person. Ein Profil, das die Person, die den
Agenten ausführt, nicht verwenden darf, wird ausgelassen, statt den Run scheitern zu
lassen.

Das Modell darf keine Capabilities anhängen: Einem
Modell zu erlauben, seinem eigenen Kind eine Capability zu gewähren, ist das
Versagen des nicht gewährten Scopes mit einem neuen Hut. Er bekommt kein Wissen,
keine eigenen Delegierten, und nichts wird über Runs hinweg gespeichert — einen
Spezialisten zu behalten heißt, einen Agent zu veröffentlichen, und das ist die
Handlung einer Person. `MAX_DYNAMIC_SPECIALISTS` begrenzt, wie viele ein Run
behalten darf.

Dass ein Spezialist nicht gespeichert wird, ist Absicht, und es hat einen
Ausgang statt einer Sackgasse: Eine Person kann einen solchen zu einem Entwurfs-Agent
**befördern**.

Seine Definition reist auf dem eröffnenden `SubagentStarted`-Frame mit — der einen
Stelle, an der sie lesbar ist, nachdem das Modell sie geschrieben hat und bevor der
Zug endet —, sodass das Delegationspanel im Chat anbieten kann, sie zu behalten,
während der Run noch auf dem Bildschirm ist, und der Builder bietet dasselbe bei
einem Inline-Spezialisten an.

Die Beförderung erzeugt einen Entwurf, der demjenigen gehört, der befördert hat,
gegatet auf `agents:create`, und hört dort auf: Sie veröffentlicht nicht, heftet den
neuen Agent nicht als Delegierten an und entfernt auch nicht den Spezialisten, aus
dem er hervorging.

Siehe [Konzepte](../concepts.md#delegate-vs-inline-specialist) dafür, warum die
Speicherregel der Grund für den Ausgang ist statt eine Einschränkung, die er
umgeht.

Ein behaltener hält den gesamten Run, in dem er erfunden wurde, eine
Genehmigungsparkung eingeschlossen: Die Registrierung lebt in einer Registry, die
die Delegationsbibliothek pro _gebautem_ Agent aufbaut, und ein Run, der parkt,
wird bei der Fortsetzung erneut gebaut — sie ging also über die Parkung hinweg
verloren, bis die Registrierungen in `PausedRunState` mitgeführt und beim erneuten
Abspielen neu registriert wurden
([#175](https://github.com/vstorm-co/agenticos/issues/175)). Er überdauert nicht
in den _nächsten Zug der Unterhaltung_, der ein frischer Aufbau ohne pausierten
Zustand ist — ein in einer Antwort erzeugter Name ist in der nächsten unbekannt,
und die Beschreibung von `create_agent` sagt dem Modell, es solle ihn erneut
erzeugen, wenn `task` das nahelegt.

**Die eigene unspezialisierte Delegierte der Delegationsbibliothek wird gar nicht
angeboten**, und es gibt keine Einstellung dafür.

Vor subagents-pydantic-ai 0.2.18 wäre sie auf einem Modell gelaufen, das dieses
Deployment nicht konfiguriert hat — kompiliert aus dem bibliothekseigenen
Standard-Modellstring, außerhalb der Profile der Organisation, ihres Vaults und des
Budget-Guards des Runs. Genau wie der Laufzeit-Spezialist oben, bevor es dafür
eine Factory gab.

Ein Auffangbecken ist ein legitimer Wunsch. Schreiben Sie es als
Inline-Spezialisten, wo Sie lesen können, was er tut, und er wie alles andere
bepreist wird.

Die Delegierte der Bibliothek ist seit 0.2.18 behoben
([#174](https://github.com/vstorm-co/agenticos/issues/174)): Ohne Standardmodell
und ohne Factory weigert sie sich nun, die Delegierte zu bauen, statt ein Modell
auszuwählen.

Was dem Modell über all das gesagt wird, wird hier geschrieben statt von der
Bibliothek: die Delegierten mit Namen und Beschreibung, der Modus, den dieser Run
tatsächlich verwenden wird, und die Fan-out-Obergrenze, die es sonst dadurch
entdecken würde, dass es abgelehnt wird. Zwei Listen derselben Delegierten in einem
System-Prompt sind doppelt bezahlter Kontext, und nur eine davon kann sagen, was
das Deployment durchsetzt.

### Remote Agents über A2A { #remote-agents }

Ein Agent kann auch an den **Agent eines anderen Anbieters** delegieren, der das
[Agent2Agent-Protokoll](https://a2a-protocol.org) spricht. Er wird einmal unter
**Connections → Remote agents** über die Adresse seiner Agent Card registriert, die
dabei gelesen und geprüft wird, optional mit einem API-Key aus dem Vault, der als
Bearer-Token mitgeht. Die Spec eines Agent nennt Registrierungen in
`external_agents`, und die Delegationseinstellungen zeigen sie neben den eigenen
Agents der Organisation. Der Key einer Registrierung wird jedem Run geliehen, wie der
einer Capability, darum lehnt das Veröffentlichen eine Registrierung ab, deren Key
die veröffentlichende Person im Vault nicht sehen kann.

Jeder Agent, der an eine Registrierung delegiert, hängt von ihr ab, darum darf sie
nur aktualisieren oder entfernen, wer sie registriert hat, oder wer jeden Agent
bearbeitet - und aktualisieren, was bestimmt, wohin der Key geht, nur wer diesen Key
noch verwenden darf. Eine Aktualisierung, deren Karte den Agent auf einen anderen Host
verlegt, wird auditiert, denn dieser Host bekommt nun die Anfragen und den Key. Die
Liste zeigt die Adresse einer Karte und ihren Endpoint ohne Query und Userinfo, in
denen eine signierte Adresse ihr Credential trägt.

Wird der Key gelöscht, den eine Registrierung sendet, wird die Registrierung mit
gelöscht, statt ohne Key weiter aufzurufen. Ein Key geht nur an einen
HTTPS-Endpoint, darum wird eine Karte mit reinem HTTP für eine Registrierung mit Key
abgelehnt. Eine Adresse mit Benutzername oder Passwort wird gleich abgelehnt: Ein
Credential gehört in den Vault.

Für das delegierende Modell ist ein Remote Agent ein weiterer Delegierter, über
seinen Namen mit demselben Tool `task` aufgerufen. Jeder Aufruf ist ein A2A
`message/send` mit der jüngsten Anfrage, und die `contextId` des Remote Agent wird
innerhalb derselben Delegation von Aufruf zu Aufruf weitergegeben: Eine Rückfrage zu
einer Aufgabe setzt deren entferntes Gespräch fort, und zwei gleichzeitig gesendete
Aufgaben haben jeweils ein eigenes.

Eine Antwort `input-required` oder
`auth-required` kommt als Text zurück, der das sagt, denn ein Delegierter, der auf
seinen eigenen Nutzer wartet, ist eine Antwort, die das Modell lesen muss. Ein
Daten- oder Dateiteil einer Antwort wird nicht gelesen und erscheint als Zeile, die
sagt, dass einer gesendet wurde. Ein unerreichbarer Remote Agent antwortet genau
damit, und der Run geht weiter.

Das Budget wird vor jedem Aufruf geprüft. Was ein Aufruf kostet, bepreist der
entfernte Anbieter, und niemand veröffentlicht es, daher wird jeder Aufruf ohne
Preis gebucht und die Kosten des Runs als unvollständig ausgewiesen. Jede Anfrage
läuft durch die Adressprüfungen des Deployments, sodass weder eine Karte noch ein
Endpunkt die Plattform auf ihr eigenes Netz richten kann. Das Veröffentlichen lehnt
einen Verweis auf eine nicht vorhandene Registrierung ab, und ein Run, dessen
Registrierung inzwischen entfernt wurde, scheitert und nennt sie.

Ein [Eval](#what-an-eval-runs), und jeder andere isolierte Run, sendet einem
Remote Agent nichts. Eine Aufgabe für ihn wird angehalten und mit dem Grund
`external` aufgezeichnet, und das Modell erfährt, dass der Agent in einem
isolierten Run nicht verfügbar ist. Der Delegat wird ohne seinen Endpunkt
gebaut, und sein Schlüssel wird nicht entsiegelt, sodass auch ein Aufruf, der
ihn auf anderem Weg erreichte, nicht hinausgelangen könnte. Das gilt auf jeder
Ebene des Delegationsbaums: Ein Delegat dieses Deployments, der an einen Remote
Agent delegiert, wird genauso angehalten.

Was eine Delegation kostet und welche Run-Zeile sie festhält, steht unter
[Governance](../governance.md#delegation-spends-the-parents-budget). Wer an wen
delegieren darf, steht unter
[Berechtigungen](../permissions.md#delegation-is-not-a-privilege-boundary).

## Planung { #planning }

`write_plan` — _legt die ganze Checkliste an oder ersetzt sie._
`read_plan` — _zeigt die Schritte und ihre ids vor einer feinkörnigen Änderung._
`add_task`, `update_task_status`, `update_task_statuses`, `remove_task` — _ändern
einen Schritt oder eine Gruppe, ohne den Plan zu ersetzen._
`add_subtask`, `set_dependency`, `get_available_tasks` — _abhängigkeitsbewusste
Planung, nur unter `enable_subtasks` angeboten._

Das Modell führt eine Checkliste erledigter, aktiver und verbleibender Schritte.
Planändernde Tools geben sie zurück. Weicht der sichtbare Plan vom Store ab, etwa
nach einer Kompaktierung oder zu Run-Beginn, speichert der Harness ihn als
Nutzerkanal-Inhalt in einem `<pyai:data kind="planning.plan_reminder">`-Rahmen im
Run-Verlauf. Er wird nie zum
System-Prompt. Die Modelleinstellungen steuern den Cache. Nutzte ein Agent
`planning.cache_ttl`, verschieben Sie die Cache-Dauer in die Modelleinstellung
`cache`, etwa `cache: "1h"`; das bisherige Capability-Feld wird weiterhin
akzeptiert, aber ignoriert.

Sie überschneidet sich mit der [Delegation](#delegation) so, wie sich ein Plan mit
einem Team überschneidet: Die Planung entscheidet, _was_ die Schritte sind, die
Delegation entscheidet, _wer_ sie macht. Sie sind orthogonal — ein Plan ist ein
Toolset plus eine Erinnerung, Delegation ist ein Toolset plus eine Run-Hülle —,
deshalb darf ein Agent beides binden, eines oder keines.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `enable_subtasks` | `false` | fügt die drei Subtask-/Abhängigkeits-Tools und den Status `blocked` hinzu |
| `cache_ttl` | `5m` | Bisheriges Feld: akzeptiert, aber ignoriert; `cache` in den Modelleinstellungen konfigurieren |

**Keines der neun Tools wirkt auf die Welt.** Jedes verändert eine Checkliste, die
das Modell für sich selbst führt, deshalb gibt es hier nichts, was eine Person
genehmigen müsste, und die Capability deklariert `side_effecting=False`. Die drei
Subtask-Tools sind auch dann deklariert, wenn eine flache Checkliste sie nicht
anbietet, denn ein Tool, das in der Deklaration fehlt, kann weder von der
Genehmigungsrichtlinie gegatet noch von einer Bindung umbenannt werden.

**Der Plan gehört der Unterhaltung, nicht einem einzelnen Zug davon.**

Die Checkliste ist Zustand, und jede Grenze, die ein Run hat, würde sie sonst
verlieren. Ein Run, der mitten im Plan auf einer Genehmigung parkt, wird als
frischer Run fortgesetzt — und eine Chat-Nachricht _ist_ hier ein Run, deshalb
begann die nächste Nachricht mit einem leeren Speicher.

Ein Agent schrieb drei Schritte, wurde gebeten, mit dem ersten zu beginnen, und
antwortete, es gebe keinen Plan und er habe nie einen erstellt (agenticos#1077).

Der Speicher gehört also dem **Runner**, nicht der Capability. Er wird aus dem
gespeicherten Plan der Unterhaltung befüllt, oder bei einer Fortsetzung aus
`paused_state`, was die neuere Kopie ist, und beim Anhalten des Runs in die
Unterhaltung zurückgeschrieben.

Eine Oberfläche ohne Unterhaltung — ein reiner API-Aufruf — hält einen Plan für die
Dauer ihres Runs, und das ist alles, was sie hat.

**Eine fertige Checkliste ist Geschichte, und ein neuer Zug beginnt nicht mit ihr.**
Die Zeile behält sie — nichts wird gelöscht —, aber ein Plan, dessen Schritte alle
`completed` oder `cancelled` sind, wird nicht in den nächsten Zug übernommen: Die
Erinnerung am Ende würde eine Aufgabe, die niemand erledigt, „Ihren aktuellen Plan“
nennen, und `read_plan` würde damit antworten (agenticos#1221).

Die Zeile zu behalten, braucht eine weitere Regel, denn ein Zug schreibt seinen
Speicher am Ende zurück: Der Zug, dessen Speicher _über_ einem fertigen Plan leer
geöffnet wurde, schreibt nichts. Er hat nichts an der Checkliste getan, und ein
leerer Dump würde die Zeile schon bei der nächsten gewöhnlichen Nachricht löschen.
Ein Agent, der neue Arbeit beginnt, legt wie üblich einen Plan an und ersetzt ihn.

Der Filter sitzt beim _Befüllen_, nicht beim Abhaken des letzten Schritts, und
darin besteht die ganze Entscheidung. Innerhalb des Zuges, der
einen Plan abschließt, hält der Speicher ihn noch, sodass der Agent zusammenfassen
kann, was er gerade getan hat, und nichts dem Transkript widerspricht. Erst die
nächste Frage beginnt sauber — und die abgehakte Checkliste steht weiterhin in den
Nachrichten darüber, wo sie sich als das liest, was getan wurde, statt als das, was
gerade getan wird. Ein `blocked`-Schritt ist ausstehende Arbeit, deshalb wird ein
Plan, der einen hält, übernommen: Irgendetwas muss ihn noch entsperren. Eine
Fortsetzung wird aus `paused_state` befüllt und bleibt unangetastet, da sie
konstruktionsbedingt mitten im Plan steht.

**Ein Run, der endet, ohne fertig zu werden, legt seinen Schritt ab.** Ein
fehlgeschlagener, gestoppter oder über das Budget gelaufener Run arbeitet an
nichts mehr, also hat der Plan, den er zurückschreibt, keinen Schritt
`in_progress`: Dieser Schritt geht zurück auf `pending` — noch zu tun, aber nicht
in Arbeit. Unverändert behalten, sagte die Erinnerung des nächsten Zuges einem
frischen Run, er erledige ihn bereits (agenticos#2149). Ein Zug, der absichtlich
mitten im Plan endet — mit einer Rückfrage an die Person —, und ein geparkter Run
behalten ihren Schritt in Arbeit.

Ein Agent, der die Capability nicht bindet, zahlt nichts: keine Tools, keine
Erinnerung und nichts Gespeichertes, denn eine leere Checkliste gegen eine Spalte,
die null ist, ist keine Änderung, die geschrieben werden müsste.

**Sie gibt keine eigenen Tokens aus.** Die Tools sind lokale Änderungen an einer
Checkliste, hinter denen keine Modell- oder Embedding-Anfrage steht, deshalb gibt
es anders als bei Wissen oder Delegation keinen Umgebungsverbrauch zu erfassen. Die
Runden, die das Modell macht, um sie aufzurufen, sind seine eigenen, und die zählt
der Budget-Guard bereits.

## Weiterarbeiten, während Tools laufen { #background-tools }

Keine eigenen Tools. Ist sie gebunden, bekommt ein langsames Tool, das eine andere
Capability markiert - heute `browse_web` des [Webbrowsers](#browser-automation) -,
die Wahl `run_in_background`, und das Modell entscheidet pro Aufruf: Auf einen
Durchlauf, ohne dessen Ergebnis es nichts sagen kann, wartet es; einer, um den es
herumarbeiten kann, läuft weiter, während der Agent den Rest der Anfrage
beantwortet, und sein Ergebnis kommt als Nachricht, sobald es fertig ist. Gebaut
auf `BackgroundTools` aus pydantic-ai-harness.

- **Genauso geprüft.** Ein Ergebnis aus dem Hintergrund durchläuft die Regeln des
  Agenten für Tool-Ergebnisse - [Guardrails](#guardrails),
  [Tool-Ausgabelimits](#tool-output-limits) - genau wie eines im Vordergrund; die
  Bibliothek allein würde es an ihnen vorbei zustellen.
- **Erst die Freigabe.** Ein Tool, das auf einen Menschen wartet, parkt für seine
  Freigabe, bevor irgendetwas im Hintergrund läuft.
- **Budget und Lebensdauer des Runs.** Was ein Hintergrund-Tool ausgibt, gehört
  dem Run, und wer den Run stoppt, stoppt es. Ein Run, der parkt - eine Freigabe,
  eine Frage -, bricht die noch laufenden Hintergrund-Tools ab, und ihre
  Ergebnisse kommen nach dem Fortsetzen nicht an.

## Nachdenken { #thinking }

Keine Tools. Bittet das Modell, vor der Antwort nachzudenken: langsamer und teurer,
besser bei Arbeit, die mehrere Schritte gleichzeitig im Kopf braucht.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `effort` | ungesetzt | `minimal`, `low`, `medium`, `high`, `xhigh`, `max` |

Ungesetzt bedeutet den eigenen Standardaufwand des Providers. Eine Stufe, die ein
Provider nicht hat, wird auf die nächstliegende abgebildet, sodass ein Spec über
einen Modellwechsel hinweg portabel bleibt.

**Was eine Person vom Nachdenken sieht.** Auf Anthropic und bei Claude über
Bedrock fordert ein Agent mit Nachdenken lesbare Zusammenfassungen des Nachdenkens
des Modells an. Sie fließen beim Eintreffen in den Bereich für das Nachdenken, vor
der Antwort, und zwar zu den Personen, die das Nachdenken bereits sehen: Mitglieder
in der Konsole und ein Embed nur, wenn seine Seite das Nachdenken zeigt. Nachdenken,
das der Provider verschlüsselt zurückgibt, wird nie als Text angezeigt oder
gespeichert. Es bleibt nur im Verlauf des Runs, damit der nächste Request es
zurücksenden kann. Ist ein Output-Guardrail konfiguriert, erscheint jedes Stück
Nachdenken erst vollständig, weil der Guardrail es zuerst ganz liest.

## Erinnerung an Anweisungen { #system-reminders }

Keine Tools. Wiederholt steuernde Hinweise mitten im Run, damit eine lange Sitzung
nicht von ihren Instruktionen abdriftet — das Versagen, das dies behebt, ist das
Verblassen der Instruktionen, bei dem ein Modell nach vielen Tool-Zügen die
Hinweise, mit denen es begonnen hat, zunehmend ignoriert. Es ist eine Portierung
von `SystemReminders` aus
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

Es gibt drei Arten von Erinnerungen, jede mit ihrem eigenen Takt:

| Art | Kosten | Text, den sie einfügt |
| --- | --- | --- |
| `reminders[]` | keine | Eine feste Zeile, die Sie schreiben |
| `goal_reanchor` | keine | Ein Verweis auf die erste Nutzeranfrage des Runs, ohne ihren Text zu wiederholen |
| `llm_reminder` | ein Modellaufruf pro Auslösung | Ein kurzer Hinweis, den ein Modell aus dem jüngsten Transkript schreibt |

Jede Art nimmt `interval` (bei jeder N-ten Modellanfrage auslösen), `first_after`
(die Nummer der Anfrage, bei der zum ersten Mal ausgelöst wird) und `max_fires`
(die Obergrenze über die Unterhaltung hinweg) entgegen; `cache_ttl` auf der
Capability legt die Lebensdauer des Cache-Breakpoints fest. Mindestens eine Art
muss gesetzt sein, sonst steuert die Capability nichts bei und wird aus dem Run
gestrichen — und genau das bedeutet eine leere Konfiguration.

**Der Takt zählt über die gesamte Unterhaltung, und er ist dauerhaft.** Eine
Erinnerung löst bei Modellanfrage Nummer N aus, und dieser Zähler wird auf der
Unterhaltung gespeichert und im nächsten Zug zurückgeladen — eine Erinnerung, die
alle zehn Anfragen auslösen soll, zählt also dort weiter, wo der letzte Zug
aufgehört hat, statt auf null zurückzuspringen, und eine Unterhaltung zu verlassen
und neu zu laden, setzt sie fort (#787). Gespeichert werden nur die Zähler; der
Erinnerungstext wird pro Anfrage eingefügt und gelangt nie ins Transkript.

**Das Einfügen ist cache-sicher.** Eine ausgelöste Erinnerung wird an das _Ende_
der Anfrage als flüchtiger Nutzer-Prompt hinter einem Cache-Breakpoint angehängt,
nachdem der Kern die dauerhafte Historie gespeichert hat — sie erreicht also das
Modell, gelangt aber nie in `message_history`, es häufen sich keine veralteten
Erinnerungen an, und das gecachte Präfix (Tools, System, die echte Unterhaltung)
bleibt Zug um Zug bytegleich, während nur die kleine Erinnerung außerhalb des
Caches liegt. In den System-Prompt einzufügen, würde stattdessen bei jeder
Auslösung das gecachte Präfix sprengen _und_ veraltete Erinnerungen ansammeln.

**Eine LLM-Erinnerung wird erfasst und erbt das Modell des Runs.**

Sie schreibt ihren Text über einen Agent, den sie selbst baut und den kein
Budget-Guard umschließt — ihre Ausgaben werden daher auf das Konto des Runs gebucht,
so wie bei einer Zusammenfassung, und sie läuft unter den Verbrauchsgrenzen des
Runs abzüglich einer reservierten Anfrage, sodass sie den Run nie über sein eigenes
Schrittlimit hinausschieben kann.

Sie verwendet das eigene Modell des Runs — dasjenige, dessen Zugangsdaten der Vault
aufgelöst hat — statt eines Namens aus der Konfiguration, dieselbe Entscheidung,
die die [Kontextverwaltung](#context-management) für ihren Zusammenfasser trifft.

Bei jedem Fehler, oder wenn das reservierte Budget bereits verbraucht ist, fällt
sie auf die Zielanker-Zeile zurück. Eine fehlgeschlagene Erzeugung blockiert den
Run nie.

## Tabellen { #tables }

Tabellenoperationen sind Werkzeuge von **AgenticOS MCP**, keine separate Capability. Verbinden Sie das Plattform-MCP unter den Diensten des Agenten und suchen Sie dessen Tabellenwerkzeuge. Lesezugriffe verwenden die aktuellen Rechte des Mitglieds; Schreibzugriffe folgen der MCP-Genehmigungsrichtlinie.

Spezifikationsversion 14 entfernt gespeicherte `virtual_tables`-Bindungen beim Laden. Bestehende Freigaben für veröffentlichte Apps wechseln zu `table_bindings`; dieses Feld stellt keine Werkzeuge bereit. Deaktivierte Freigaben bleiben deaktiviert. MCP-Verbindungen, erlaubte Werkzeuge und Genehmigungen werden nicht automatisch erweitert. Bei alten Agenten ohne Plattform-MCP muss es ausdrücklich verbunden werden, bevor sie Tabellen bearbeiten können.

## Workflows { #workflows }

Die Erkennung mit `list_workflows` ist auf 32 KiB kodiertes JSON einschließlich
der Eingabeverträge begrenzt. Größere Antworten werden vollständig abgelehnt.
Wählen Sie weniger Workflows oder kleinere Verträge für die Bindung oder prüfen
Sie den HTTP-Endpunkt für Eingabeschemas außerhalb des Agentenkontexts.

Lässt den Agenten die veröffentlichten [Workflows](../workflows.md) starten, die sein
Binding nennt, und lesen, wie sie liefen. Das Panel im Builder listet die Workflows der
Organisation, eine Zeile je Workflow, und eine angehakte Zeile ist einer, den der Agent
starten darf. Ein Entwurf oder ein Workflow, der über einen Webhook, einen Zeitplan,
eine Chatnachricht oder eine Tabelle startet, wird angezeigt, lässt sich aber nicht
anhaken: Ein Agent startet nur, was von Hand, per API oder per Aufruf aus einem anderen
Workflow beginnt. **Wait for a run** begrenzt, wie lange ein Aufruf wartet: 60 Sekunden,
sofern nicht anders gesetzt, zwischen 5 und 300.

`list_workflows` nennt die, die der Agent starten darf, mit den Eingabefeldern, die
jeder deklariert. `run_workflow` startet einen mit diesen Feldern und wartet auf seine
Antwort, und `get_workflow_run` wartet erneut auf einen Lauf, der noch lief, als das
Warten endete.

Solange ein Lauf arbeitet, sagt jede Antwort, wie lange er schon läuft,
sodass der Schleifenschutz Warten nicht für eine Schleife hält. Ein Lauf, der auf eine
Freigabe, eine Antwort oder jemandes Aufmerksamkeit wartet, kommt sofort zurück, und
der Agent sagt es der Person, statt abzufragen; immer wieder danach zu fragen, bleibt
eine Schleife.


Ein Lauf, der noch läuft, wenn ein Aufruf zu warten aufhört, oder der auf eine Person
wartet, bleibt nicht unbeobachtet: Die Person, für die der Agent handelt, erfährt in
ihren Benachrichtigungen, wenn er endet, mit einem Link zum Lauf, sodass der Agent
seinen Zug beenden kann, statt abzufragen.

Jeder Start ist dieselbe Anfrage wie in der API, ausgeführt als das Mitglied, für das
der Lauf handelt, bei jedem Aufruf aus seiner Mitgliedschaft neu aufgebaut: Sein
Zugriff, die deklarierte Eingabe, Budgets und Aufnahmekontingente gelten, und der Lauf
sagt, dass **An agent** ihn gestartet hat.

Ein Workflow außerhalb des Bindings wird abgelehnt, bevor etwas startet. `run_workflow`
hat Nebenwirkungen, also kann eine Freigaberichtlinie es sperren, während die Lesezugriffe
frei laufen. Ein Agent, der als Schritt eines Workflows läuft, startet auf diesem Weg
nichts: Ein Schritt **Run a workflow** ruft einen anderen Workflow auf und behält die
Schleifen- und Tiefengrenzen der Kette. Deshalb bietet auch der Agentendialog des
Schritts diese Capability nicht an.
Ein Run, hinter dem kein Mitglied steht (der Besucher eines Widgets, eines Embeds
oder einer gehosteten Seite, ein nicht verknüpfter Absender in einem Kanal, die
Zustellung eines Ereignis-Triggers eines Agents), startet keinen.

## Datum und Uhrzeit { #date-and-time }

Keine Tools. Legt das aktuelle Datum und die aktuelle Uhrzeit in die Instruktionen
des Agents, damit er aufhört, eines anzunehmen — das Versagen, das dies behebt, ist
ein Agent, der selbstbewusst über „dieses Quartal“ von seinem Trainingsstand aus
nachdenkt.

Die Uhrzeit wird einmal beim Start eines Runs gelesen und bleibt für jede Anfrage
dieses Runs gleich, sodass die Instruktionen Byte für Byte identisch bleiben und
der Prompt-Cache des Providers über einen langen Run hinweg hält. Die nächste
Nachricht im Gespräch ist ein neuer Run und liest die Uhrzeit erneut.

| Konfiguration | Standard |  |
| --- | --- | --- |
| `timezone` | `UTC` | ein beliebiger IANA-Name, z. B. `Europe/Warsaw` |

## Lange Gespräche { #context-management }

Keine Tools. Stutzt die Nachrichtenhistorie eines langen Runs vor jeder Anfrage,
sodass ein Run, der sonst an die Grenze des Modells gestoßen wäre, weiterarbeitet.
Die Strategien stammen aus
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Konfiguration | Standard |  |
| --- | --- | --- |
| `strategy` | `summarize` | `summarize`, `tiered`, `clear_tool_results`, `sliding_window` |
| `max_fraction` | `0.9` | 0,05–0,95 des Fensters, ab dem die Compaction beginnt |
| `keep_messages` | 20 | jüngste Nachrichten, die eine Zusammenfassung oder ein Fenster überleben |
| `keep_tool_pairs` | 3 | jüngste Tool-Aufrufe, die ihre Ergebnisse behalten |
| `summary_prompt` | der bibliothekseigene | was dem zusammenfassenden Modell gesagt wird; muss `{messages}` enthalten |
| `trigger_tokens` | ungesetzt | feste Tokenzahl, ab der kompaktiert wird, unabhängig vom Fenster; es gilt der kleinere Wert aus ihr und `max_fraction`, und die Anzeige im Chat teilt durch sie |
| `context_window` | ungesetzt | überschreibt das Fenster — das, wogegen dies auslöst, _und_ das, wodurch die Anzeige im Chat teilt |
| `fallback_context_window` | 200000 | Fenster, das anzunehmen ist, wenn das des Modells nicht aufgelöst werden kann |

`summarize` ist der Standard, weil es die einzige Strategie ist, die bewahrt, was
die älteren Züge _gesagt_ haben. Die Strategien ohne LLM sind billiger, weil sie
Information wegwerfen — ein gleitendes Fenster verwirft die ältesten Nachrichten
rundheraus, ein geleertes Tool-Ergebnis löscht eine Antwort, die der Agent noch
brauchen könnte —, und ein Agent, der mitten im Run still vergisst, was ihm gesagt
wurde, ist ein schlimmeres Versagen als eine Zusammenfassung, um die niemand gebeten
hat. Sie löst aus demselben Grund bei 0,9 des Fensters aus: Bei der Compaction
beginnt ein Run, Details zu verlieren, deshalb wird sie aufgeschoben, bis das
Fenster nahezu voll ist.

`tiered` ist die sparsame Wahl und eine Bindung entfernt: Es leert zuerst alte
Tool-Ergebnisse und bezahlt eine Zusammenfassung nur, wenn das nicht gereicht hat.
Zusammenfassen macht aus Eingabe-Tokens Ausgabe-Tokens, die mit einem Aufschlag
abgerechnet und seriell erzeugt werden, deshalb ist ein Agent, dessen Runs von
großen Tool-Ergebnissen dominiert werden, meist mit `tiered` besser bedient.

**Der Verlauf bleibt über Runden hinweg erhalten.** Jede abgeschlossene Runde
speichert Modellnachrichten einschließlich Tool-Aufrufen, Ergebnissen und lokaler
oder nativer Tool-Suche. Die Komprimierung bearbeitet denselben Verlauf; ihre
Zusammenfassung bleibt für die nächste Runde erhalten.

Der gespeicherte Verlauf umfasst höchstens 200 Modellnachrichten und 2 MiB
(`MODEL_HISTORY_MESSAGES` und `MODEL_HISTORY_MAX_BYTES` in den Backend-Einstellungen)
serialisierte Daten. Ältere Nachrichten werden entfernt, ohne Aufrufe von ihren
Ergebnissen zu trennen. Ein Hinweis fordert das Modell auf, fehlende Tools erneut
zu suchen oder Belege erneut zu lesen. Entdeckungen verfallen mit ihrem Nachweis.
Aktuelle Tool-Definitionen, Verfügbarkeit, Berechtigungen und Freigaben gelten
weiterhin bei jedem Run. Ausstehende Freigaben haben einen eigenen Fortsetzungszustand;
der Verlauf führt keine Aktionen erneut aus.

**Der Auslöser ist ein Bruchteil, weil eine absolute Zahl nur für ein Modell
stimmt**, und derselbe Agent läuft auf dem Profil, auf das sein Spec gerade zeigt.
Das Fenster kommt aus dem Modellprofil, das es aus dem eigenen Listing des Providers
übernommen hat, als jemand das Modell hinzugefügt hat — siehe
[Welche Modelle ein Provider anbietet](../models.md#the-window-a-model-accepts-is-read-once-and-kept).

Wo das Profil nichts festgehalten hat, wird das Fenster stattdessen aus der
mitgelieferten Preis-Momentaufnahme aufgelöst, und zwei Fälle lösen falsch auf —
beide in die Richtung, die einen Run kaputt macht, statt in die, die eine
Zusammenfassung verschwendet: Ein Spec mit Fallbacks baut ein `FallbackModel`,
dessen zusammengesetzte id auf nichts auflöst, und `genai-prices` hält für
`anthropic:claude-sonnet-4-5` 1.000.000 fest gegenüber echten 200.000, wo
`max_fraction=0.9` den Auslöser auf 900.000 legt und die Compaction nie auslöst.
`context_window` überschreibt alles und ist die Antwort auf beides — ein Provider
veröffentlicht das Maximum, das ein Modell annehmen _kann_, und ein Deployment mit
Beta- oder Tier-Beschränkung bekommt weniger.

**Der Auslöser zählt, was jede Anfrage mitführt.** Eine Anfrage trägt außerdem
die Instruktionen und jedes Tool-Schema, die die Nachrichtenteile allein nicht
zeigen: Bei einem echten Agent sah der Schätzer 60 Tokens, wo der Provider 3.865
abrechnete. Der Auslöser misst deshalb ab der Zahl, die der Provider für die
letzte Anfrage gemeldet hat und die sie enthält, und schätzt nur, was danach kam.

Vor der ersten Antwort eines Runs gibt es nichts, an dem er messen kann, deshalb
zählt dessen erste Anfrage allein die Nachrichten. Und er gibt auf, wenn der
Overhead allein bereits jenseits des Auslösers liegt: Keine Zusammenfassung kommt
darunter, weil die Schemata nicht in der Historie stehen, und eine Anfrage danach
würde für immer bei jeder Anfrage eine Zusammenfassung einkaufen.

**Wenn sie aufgibt, sagt sie das.** Ein `context_window`, das kleiner ist als der
Overhead des Agents selbst, ist dieser Fall, und nichts dagegen zu tun, ist auf dem
Bildschirm nicht von einer funktionierenden Einstellung zu unterscheiden — deshalb
zeigt der Chat, wie hoch der Overhead ist und gegen welches Fenster er gemessen
wurde, und das ist das Paar, das jemand braucht, um eine funktionierende Zahl zu
wählen. Einmal pro Run, weil es eine Konfiguration beschreibt statt eines
Ereignisses, und es wird in dem Moment verdrängt, in dem tatsächlich eine
Zusammenfassung läuft.

**Eine Anfrage, die der Provider als zu lang ablehnt, wird kompaktiert und noch
einmal gesendet**, unabhängig davon, was der Auslöser sagte, sodass ein im Profil zu
groß angegebenes Fenster eine Compaction kostet und nicht den Zug. Eine
Zusammenfassungsanfrage zählt zum Anfragelimit des Runs.

**Eine Zusammenfassung sagt, dass sie stattfindet.** Sie ist eine ganze
Modellanfrage zwischen zwei eigenen des Zuges, bei der sonst nichts streamt — der
Chat blieb früher für ihre Dauer stehen, was sich wie ein kaputter Bildschirm liest
und dazu führt, dass die Seite neu geladen und der Zug abgebrochen wird. Der Chat
zeigt jetzt, was gerade zusammengefasst wird, während es geschieht. Nur die
zusammenfassende Strategie: Die anderen bearbeiten eine Liste und kehren zurück.

**Eine Zusammenfassung wird erfasst.** Die Strategie schreibt sie über einen Agent,
den sie selbst baut und den kein Budget-Guard umschließt, deshalb wird jede Antwort,
die diesem Agent berechnet wird, auf das Konto des Runs gebucht, mit der Rechnung
des Providers, wo er eine liefert. Eine Zusammenfassung wird übersprungen, wenn der
Run bereits an einem Cap steht, und eine, die ein Cap überschreitet, stoppt den Run,
bevor die Anfrage hinausgeht, für die sie gemacht wurde.

**Ein Run erfasst jeden Tool-Aufruf, den er gemacht hat, was auch immer komprimiert wurde.**
Eine Komprimierung mitten in einem Run nimmt dessen frühere Nachrichten aus der
History, mit der er endet. Sein Transkript, seine Freigaben und was er an einen
Workflow-Schritt oder einen Kanal übergibt, führen trotzdem jeden seiner Aufrufe mit
dem Ergebnis, das er zurückgab, gelesen aus dem, was die Komprimierung ersetzt hat.
Aufrufe aus früheren Zügen werden nicht erneut erfasst.

**Die Anzeige daneben gehört nicht zu dieser Bindung.** Wie voll das Fenster war,
meldet jeder Agent, ob er komprimiert oder nicht — siehe
[wie voll das Kontextfenster ist](../governance.md#how-full-the-context-window-is).
Die Warnung zählt am meisten für den Agent, der _nicht_ komprimieren wird, denn das
ist der, der an die Decke stößt und abgelehnt wird.

## Verlaufsablage { #history-shelf }

`recall_tool_call`

Legt Argumente und Ergebnisse älterer Tool-Aufrufe aus dem Verlauf zurück, den eine
Anfrage trägt, und hinterlässt für jeden einen kurzen Verweis mit seiner Aufruf-ID.
Der Agent liest einen Aufruf mit `recall_tool_call` nach, wenn er ihn braucht, je
Seite 20.000 Zeichen. Im laufenden Run zurückgelegte Aufrufe kommen aus dem
Speicher, frühere aus den aufgezeichneten Tool-Aufrufen des Gesprächs, es wird also
nichts Neues gespeichert, und die bestehende Aufbewahrung gilt.

Nachlesen lässt sich
nur ein Aufruf, den der Verlauf des Runs selbst nennt, und nie einer, den der Autor
eines anderen Agents verborgen hat. Das Chatprotokoll bleibt unberührt: Alle sehen
weiterhin jeden Schritt.

| Konfiguration | Standard | |
|---|---|---|
| `recover_filtered_requests` | `true` | eine von einem Netzwerkfilter abgelehnte Anfrage mit zurückgelegten älteren Aufrufen erneut senden |
| `trigger_tokens` | ungesetzt | Tokens im Verlauf, ab denen ältere Aufrufe vor dem Senden zurückgelegt werden |
| `keep_turns` | 1 | abgeschlossene Züge, deren Aufrufe vollständig bleiben; der laufende Zug immer. Legt das nichts zurück — ein einziger langer Zug —, werden alle außer den 3 neuesten Aufrufen zurückgelegt |

**Ein Netzwerkfilter ist nicht der Anbieter.** Eine Web Application Firewall vor
einem Gateway kann eine Anfrage wegen ihres Inhalts ablehnen — ein Shell-Befehl in
einem früheren Tool-Aufruf genügt — mit einer HTML-Seite und Status 403. Als
Antwort des Anbieters gelesen, ist das ein Authentifizierungsfehler, und das
Gespräch scheitert in jedem weiteren Zug. Die Capability erkennt die Seite, legt
alle Aufrufe vor dem laufenden Zug zurück und sendet erneut; lehnt der Filter
weiter ab, legt sie auch die Aufrufe des laufenden Zugs zurück. Was ein Filter
danach ablehnt, beendet den Zug mit einem Satz, dass ein Filter abgelehnt hat, samt
Ray ID für den Betreiber des Endpunkts. Wiederholungen sind pro Prozess begrenzt
(20 in fünf Minuten), und Inhalte werden nie verschleiert oder umgeschrieben, um
einen Filter zu umgehen: Die Lösung ist eine Ausnahme beim Betreiber des Filters.

**Zurücklegen kostet keinen Modellaufruf.** Es ist der günstige erste Schritt vor
einer Zusammenfassung: Mit `trigger_tokens` unter dem der Kompaktierung werden
ältere Aufrufe zuerst zurückgelegt, und eine Zusammenfassung wird nur gekauft, wenn
das nicht reicht. Der Chat zeigt jedes Mal einen kurzen Hinweis, wenn Aufrufe
zurückgelegt wurden, und warum.

## Bilder auslagern { #media-offload }

Keine Tools. Schreibt die großen Teile einer verdichteten Konversation in den
Speicher und hinterlässt in der gespeicherten Historie eine
`media+sha256://…`-Referenz. Die inhaltsadressierten Speicher und die Walker
stammen aus
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Konfiguration | Standard |  |
| --- | --- | --- |
| `threshold_bytes` | 32768 | 1 KiB–10 MiB; Teile ab dieser Größe werden ausgelagert |

**Anhänge können in späteren Runden erhalten bleiben.** Abgeschlossene Runden
behalten Modellnachrichten einschließlich gespeicherter Bilder innerhalb der
Verlaufsgrenzen. Medien werden sowohl bei gewöhnlichen Speicherungen als auch
nach Komprimierung ausgelagert. Flüchtige Desktop-Screenshots werden vor dem
Speichern durch einen Hinweis ersetzt.

**Wohin die Bytes gehen, und wie lange sie leben.** In den eigenen Dateispeicher
des Deployments, nach `media/<Organisation>/<Konversation>/<Digest>`. Die
Organisation ist die Isolation: eine Medien-URI ist ein Inhalts-Hash, zwei
Mandanten mit demselben Bild berechnen dieselbe URI, und die Organisation kommt
aus dem Run und nicht aus der URI. Die Konversation ist die Lebensdauer — ein
Inhalts-Hash hält nicht fest, wer ihn noch referenziert, also verschwindet das
Präfix des Threads mit dem Thread und das des Mandanten mit dem Mandanten. Der
Speicher gibt keine öffentliche URL aus; eine URL, die ein Modellanbieter abrufen
kann, kann jeder abrufen.

**Auslagern ist optional, Wiederherstellen nicht.** Die Capability zu binden ist
die Entscheidung auszulagern. Das Wiedereinsetzen geschieht für jede Konversation,
ob sie noch gebunden ist oder nicht: eine Konversation, deren Agent danach
entbunden wurde, hat weiterhin Marker in ihrer Historie — und ein Marker, den
niemand auflöst, ist ein Bild, das dem Modell in einer Sprache gereicht wird, die
es nicht liest.

**Beide Richtungen scheitern weich.** Eine Zusammenfassung zu verlieren, für die
ein Modell bezahlt wurde, weil der Speicher gestockt hat, ist schlimmer als eine
Historie, die größer ist als nötig. Ein Fehler wird geloggt und die Historie so
verwendet, wie sie ist.

Es reduziert nicht, was das Modell _bekommt_: die Teile werden vor dem Absenden
wieder eingesetzt, und genau das hält den Run korrekt. Sie in eine URL
umzuschreiben, die das Modell selbst abruft, ist eine andere Funktion und bräuchte
die öffentliche URL, die dieser Speicher bewusst nicht ausgibt.

## Run-Limits { #run-limits }

`run_limits` hält die Runs eines Agents an Limits, die das Schrittlimit allein
nicht ausdrücken kann. Es steuert keine Tools bei.

| Feld | Standard | Bedeutung |
|---|---|---|
| `report_remaining` | an | Dem Modell sagen, wie viele Schritte übrig sind, nur in der neuesten Anfrage, damit der frühere Prompt im Cache bleibt. Nur Schritte, nie ein Geldbetrag |
| `total_tool_calls` | nicht gesetzt | Die meisten Tool-Aufrufe eines Runs |
| `per_tool` | keine | Die meisten Aufrufe eines Tools, nach seiner stabilen id, sodass eine Umbenennung nichts bricht. Der Builder bearbeitet sie je Tool |

- **Antwort am Limit.** Immer an, solange die Capability an ist. Lässt das Schritt-
  oder Tool-Aufruf-Limit Platz für eine weitere Anfrage, ist diese die letzte:
  Tools sind aus, und das Modell antwortet mit dem, was es hat. Der Run wird
  abgeschlossen und als Teilantwort erfasst (`request_limit` oder
  `tool_calls_limit`).
- **Ein Aufruf über dem Budget wird abgelehnt.** Das Modell wird informiert, und
  der Run läuft weiter. Das Budget wird vor dem Genehmigungs-Gate geprüft, ein
  Aufruf darüber wird also abgelehnt, ohne jemanden zu fragen; ein auf Genehmigung
  geparkter Aufruf behält seinen Platz und wird nach der Genehmigung nicht erneut
  gezählt.
- **Über eine Genehmigung hinweg** werden die Zähler übernommen, ein fortgesetzter
  Run bekommt seine Limits also nicht zurück.

## Verifikation verlangen { #require-verification }

`require_verification` schickt einen Agent, der Code in seiner Sandbox geändert
hat, zum Testen zurück, bevor der Run enden darf. Es steuert keine Tools bei und
ist je Agent optional. Das Veröffentlichen braucht die Capability Sandbox auf
einer Verbindung, die Shell-Befehle erlaubt.

| Feld | Standard | Bedeutung |
|---|---|---|
| `max_attempts` | 2 (1 bis 5) | Wie oft ein Run zum Testen seiner Änderungen zurückgeschickt wird |

- **Was als Änderung zählt.** Ein Schreiben oder Bearbeiten mit den Dateitools der
  Sandbox oder ein Shell-Befehl, der Dateien ändert, macht frühere Testergebnisse
  veraltet.
- **Was als Prüfung zählt.** Ein Test-, Lint-, Typprüfungs- oder Build-Befehl, dessen
  Exit-Status sein eigener ist. Ein Timeout, ein Transportfehler oder abgeschnittene
  Ausgabe liest sich nicht als Erfolg.
- **Was es erfasst.** Ein Run, der ohne bestandene Prüfung endet, bleibt
  `completed` und wird als Teilantwort erfasst (`unverified`); die Markierung wird
  zurückgenommen, wenn später im Run etwas es verifiziert. Bei der letzten erlaubten
  Anfrage wird das Modell um nichts mehr gebeten, und der Run wird als vom Limit
  gestoppt erfasst.
- **Über eine Genehmigung hinweg** werden die verbrauchten Versuche übernommen.
- **Grenze.** Änderungen, die ein externes Coding-Harness vornimmt (`coding_agent`,
  `external_acp`), sieht diese Capability nicht.

## Abschlussprüfung { #completion-check }

`completion_check` prüft die Antwort eines unbeaufsichtigten Runs, bevor der Run
enden darf. Sie steuert keine Tools bei und ist je Agent optional.

| Feld | Standard | Bedeutung |
|---|---|---|
| `criteria` | leer | Die ständige Messlatte für jede Antwort, bis 4000 Zeichen. Zum Veröffentlichen nötig, wenn die Prüfung an ist |
| `refine_rounds` | 0 (0 bis 2) | Wie oft der Agent seine Antwort prüft und überarbeitet |
| `goal` | aus | Ein Judge-Modell prüft die Antwort gegen die Kriterien und schickt den Agent mit dem Fehlenden zurück |
| `model_profile_id` | keins | Das Judge-Modell. Zum Veröffentlichen nötig, wenn die Prüfung an ist |
| `effort` | keiner | Wie gründlich der Judge denkt. Zum Veröffentlichen nötig, wenn die Prüfung an ist |

- **Was der Judge liest.** Die Kriterien, die Anfrage, mit der der Run startete,
  was die Tools zurückgaben und die Antwort. Ein Judge mit niedrigem Effort lehnt
  richtige Antworten ab.
- **Sie blockiert nie einen Run.** Ein Judge-Aufruf, den Budget oder Moderation
  ablehnen oder der fehlschlägt, lässt die Antwort ungeprüft: Der Run wird
  abgeschlossen und als Teilantwort erfasst (`unverified`). Ein Judge, der nie
  akzeptiert, wird bis zum letzten Ausgabe-Retry gehört, dann bleibt die Antwort
  stehen, erfasst als `goal_unmet`. Bei der letzten erlaubten Anfrage gibt es
  weder Prüfung noch Ablehnung.
- **Wo sie läuft.** Bei Runs über API, A2A, Zeitplan, Workflow und Eval. Nie im
  Chat oder auf einem Kanal und nie bei einem Delegaten, auch wenn sein eigener
  Spec sie trägt.
- **Kosten.** Jeder Judge-Aufruf und jede Prüfrunde ist eine Modellanfrage,
  gemessen und im Run berichtet. Die verbrauchten Runden werden über eine
  Genehmigung hinweg übernommen.

## Grenzen für Tool-Ergebnisse { #tool-output-limits }

Ein Tool, `read_tool_result`. Wo `compaction` die Historie _innerhalb_ des Fensters
zwischen zwei Anfragen stutzt, verhindert dies, dass eine übergroße Tool-Rückgabe
überhaupt dorthin gelangt. Ein `ToolReturnPart` bleibt bestehen, deshalb wird ein
grep über ein großes Repository oder eine geschwätzige API-Antwort bei jeder
späteren Anfrage des Runs vollständig erneut gesendet — `code_execution` schneidet
genau aus diesem Grund bereits bei 8.000 Zeichen ab, was der richtige Standard und
die falsche Obergrenze ist: Der Teil, auf den es ankam, ist aus dem Blick des
Modells verschwunden, und es bleibt nichts, worauf es reagieren könnte. Dies
verkleinert eine Rückgabe einmal, wenn sie entsteht, und lässt die verkleinerte Form
bestehen. Die Verkleinerung selbst ist `ToolOutputLimits` aus
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Konfiguration | Standard |  |
| --- | --- | --- |
| `action` | `spill` | `spill`, `truncate`, `summarize`, `pack` |
| `threshold` | 60000 | Größe, ab der eine Rückgabe verkleinert wird; 15000, wenn `over_tokens` gesetzt ist |
| `pack_threshold` | 10000 | für `pack`: Zeichenzahl, ab der ein Ergebnis aus einer früheren Runde als Auszug gesendet wird; unter der Größengrenze |
| `over_tokens` | `false` | die Schwelle in geschätzten Tokens messen, nicht in Zeichen |
| `max_chars` | 20000 | Zeichen, die beim Abschneiden einer Rückgabe erhalten bleiben, oder wenn ein Spill darauf zurückfällt; nicht gesetzt, nie mehr als der Schwellenwert |
| `truncation_strategy` | `head_tail` | `head`, `tail`, `head_tail` — welches Ende bzw. welche Enden behalten werden |
| `strip_ansi` | `false` | Terminal-Farbcodes vor dem Messen und Verkleinern entfernen |
| `summary_prompt` | der bibliothekseigene | was dem zusammenfassenden Modell gesagt wird; muss `{tool_name}` und `{output}` enthalten |

`spill` ist der Standard und der einzige verlustfreie: Die vollständige Rückgabe
wird in das Backend des Agents geschrieben und durch ein Handle, eine Vorschau und
eine Strukturskizze ersetzt, und das Modell liest bei Bedarf Ausschnitte davon über
`read_tool_result(handle, offset, limit, from_end, pattern)` — dasselbe Muster zum
Durchblättern, das ihm `read_file` über den Workspace gibt. `truncate` ist die
billige, verlustbehaftete Klammer mit einer Markierung, die sagt, was abgeschnitten
wurde; `summarize` ersetzt die Rückgabe durch eine LLM-Zusammenfassung und ist die
teure Variante.

**Ein Spill geht in das eigene Backend des Agents.**

Ein Agent, der `sandbox` bindet, hat bereits ein Dateisystem — `state`, einen
Docker-Container, Daytona —, das der Runner für den Run geöffnet und der
Organisation zugeordnet hat. Der Spill lebt dort, unter einem `tool_output/`-Präfix,
teilt also die Lebensdauer dieses Workspace, und der Agent kann ihn sogar über sein
eigenes `read_file` und `grep` erreichen.

Beim standardmäßigen Sitzungs-Scope `run` _ist_ diese Lebensdauer der Run, und
genau das verlangt die Anforderung „darf den Run nicht überdauern“.

Ein Spill ist ein Artefakt innerhalb eines Runs und überdauert den Run auch auf
einem länger gefassten Workspace (`conversation`, `user`, `agent`) nie:

- bei einem `state`-Workspace wird das reservierte Präfix beim Schreiben entfernt,
  sodass angesammelte Spills ihn nicht mehr in Richtung seiner Byte-Obergrenze
  drücken und die eigenen Schreibvorgänge des Agents ablehnen lassen können;
- bei einem _Container_-Workspace werden die Spills des Runs beim Schließen des
  Workspace von dessen Dateisystem gelöscht — anhand genau der Handles, die der Run
  festgehalten hat, nie durch ein Abräumen des Präfixes, sodass zwei gleichzeitige
  Runs, die sich einen Workspace teilen, einander die Spills nicht mitten im Flug
  wegnehmen können ([#803](https://github.com/vstorm-co/agenticos/issues/803)).

Ein Agent ohne Backend bekommt ein In-Memory-Backend, das für den Run gebaut und
mit ihm verworfen wird, sodass der Spill nie auf eine geteilte Platte geschrieben
wird.

Ein Spill, den das Backend ablehnt — ein `state`-Workspace, der bereits an seiner
Byte-Obergrenze ist —, fällt auf ein Abschneiden zurück statt still verworfen zu
werden. Ebenso ein `summarize`, dessen Modellaufruf scheitert:
`summarize` → `spill` → `truncate`.

**Eine Zusammenfassung wird dem Run berechnet.** Wie bei `compaction` läuft der
zusammenfassende Aufruf über einen `Agent`, den der Harness selbst baut, außerhalb
des Budget-Guards, deshalb werden seine Tokens über denselben Pfad für
Umgebungsverbrauch auf das Konto des Runs gebucht — siehe
[wie die Kosten eines Runs gezählt werden](../governance.md). `spill` und
`truncate` rufen kein Modell auf und kosten nichts.

**`pack` sendet große Ergebnisse früherer Runden als Auszüge.** Eine Unterhaltung
behält jedes Tool-Ergebnis im Verlauf, also sendet jeder Request jeder späteren Runde
ein großes erneut. `pack` macht bei `threshold` genau wie `spill` einen Spill und
ersetzt außerdem Ergebnisse über `pack_threshold` aus _früheren Runden_ durch einen
Platzhalter: ein Handle, die Größe und ganze Zeilen von beiden Enden. Den Rest liest
das Modell über `read_tool_result`, wie einen Spill. Nur die Kopie, die ein Request
mitführt, ändert sich; der Verlauf des Runs, das Transkript und die gespeicherte
Unterhaltung behalten das ganze Ergebnis.

Es packt erst, wenn der Prompt-Cache des Anbieters abgelaufen ist. Ein ersetztes
Ergebnis verschiebt das gecachte Präfix, also schreibt der nächste Request alles
danach neu. Zu den Preisen von Anthropic kostet ein Cache-Lesevorgang das 0,1-Fache
und ein Cache-Schreibvorgang das 1,25-Fache des Input-Preises. Ein Ergebnis von
2.500 Tokens (etwa 10.000 Zeichen) in einen Platzhalter von 350 Tokens zu packen,
spart 0,1 × 2.150 ≈ 215 Tokenpreise bei jedem späteren Request.

Solange der Cache warm ist, schreibt der Request, der das Ergebnis packt, auch die
Tokens dahinter neu, statt sie zu lesen, was etwa das 1,15-Fache ihrer Anzahl mehr
kostet. Bei 10.000 Tokens Verlauf hinter dem Ergebnis sind das rund 11.500, die sich
erst nach mehr als 50 späteren Requests auszahlen. Ist der Cache abgelaufen, schreibt
dieser Request sein Präfix ohnehin, also spart das Packen nur. Ein höherer
Schwellenwert ändert daran nichts; der Zeitpunkt schon.

Ein Ergebnis wird also erst gepackt, wenn es vor der letzten Pause zwischen zwei Runs
liegt, die länger als die Cache-Aufbewahrung war: die, die die Einstellungen des
Modells verlangen, sonst die, die der Anbieter dokumentiert, sonst eine Stunde. Eine
fehlende Run-ID oder ein fehlender Zeitstempel, wie in einem aus dem Transkript
wiederhergestellten Verlauf, gilt als Pause, die der Cache überstanden hat. Ein Run
packt nie seine eigenen Ergebnisse, also packt ein Delegat, der mit leerem Verlauf
startet, nichts; einer, der nach einer Freigabe länger als die Aufbewahrung
fortgesetzt wird, packt, was davor lag.

Fehlgeschlagene Ergebnisse, solche mit einer Datei, mit typisierter Form oder die mit
`read_tool_result` zurückgelesen wurden, gehen immer ganz hinaus. Ein Handle benennt
das Ergebnis, keine Datei: Es gilt nur in dem Run, der es gepackt hat, und nichts wird
in das Backend des Agents geschrieben. Das Manifest des Runs zeichnet pro Request auf,
wie viele Tokens das Packen entfernt hat (`packed_tokens`), und
[`agenticos cmd tool-output-report`](../commands.md) bepreist beide Packregeln an
echten Runs, bevor Sie es einschalten.

Der Harness setzt Verkleinerungen aus einer geordneten Liste von Größen-_Bändern_
zusammen; hier wählt ein Autor eine `action` bei einer `threshold`, denn das
Builder-Formular kann keine verschachtelte Liste zeichnen — aus demselben Grund
wählt `compaction` eine Strategie, statt Stufen zusammenzusetzen.

## Tool-Suche { #tool-search }

Keine eigenen Tools. Lässt den Agent ein Tool aus einer großen Menge _finden_,
statt bei jeder Anfrage das Schema jedes Tools in seinem Kontext mitzuführen. Das
zählt am meisten für [MCP](../mcp.md): Ein Agent darf beliebig viele Server binden,
und jedes Tool, das ein Server bereitstellt, ist ein Schema, für das das Modell in
jedem Zug bezahlt, ob es es jemals aufruft oder nicht.

| Konfiguration | Standard | Werte |
| --- | --- | --- |
| `strategy` | `auto` | `auto`, `keywords`, `local_bm25`, `bm25`, `regex` |
| `max_results` | 10 | 1–50, von der nativen Suche ignoriert |
| `defer_capabilities` | `false` | geeignete Funktionstools aktivierter Capabilities zurückstellen |
| `defer_mcp_servers` | `true` | Tools gebundener MCP-Server zurückstellen |
| `exclude_capabilities` | `[]` | Capability-IDs, deren Tools sichtbar bleiben |
| `exclude_mcp_servers` | `[]` | normalisierte MCP-Tool-Präfixe, deren Tools sichtbar bleiben |
| `exclude_tools` | `[]` | sichtbare Tool-Namen nach Präfix und Umbenennung, die sichtbar bleiben |

**`local_bm25`** bewertet Werkzeugkennungen, Beschreibungen und Argumentschemata lokal bei jedem Provider. Seltenheit und Textlänge beeinflussen die Rangfolge, Kennungen werden bevorzugt. Nur passende autorisierte Werkzeuge werden zurückgegeben, ohne Modell- oder Embedding-Aufruf. Die Ergebnisgrenze gilt weiterhin.

- **`auto`** — native Tool-Suche, wo der Provider sie anbietet (Anthropic BM25 oder
  regex, OpenAI serverseitig), sonst überall der lokale Schlagwortalgorithmus.
- **`keywords`** — immer lokal abgleichen, bei jedem Provider.
- **`bm25` / `regex`** — einen Anthropic-nativen Algorithmus erzwingen; ein Run auf
  einem Provider ohne native Tool-Suche wirft einen Fehler, statt still einen
  anderen einzusetzen. Das Modell wird getrennt vom Spec aufgelöst, das ist also
  eine Laufzeitkosten, die der Autor akzeptiert, indem er einen benennt — `auto`
  scheitert nie auf diese Weise.

**Wählen Sie die zurückzustellenden Tool-Gruppen.** Die Standardwerte bewahren das
Verhalten bestehender Specs: MCP-Tools werden zurückgestellt, Capability-Tools
bleiben sichtbar. Aktivieren Sie `defer_capabilities`, um auch geeignete
Funktionstools aktivierter Capabilities zurückzustellen. Deaktivieren Sie
`defer_mcp_servers`, um nur Capability-Tools zurückzustellen, oder aktivieren Sie
beide Gruppen gemeinsam. Ein Agent ohne Tool-Suche sieht seine Tools wie zuvor.

**Ausnahmen halten Tools ab der ersten Anfrage sichtbar.** Tragen Sie
Capability-IDs in `exclude_capabilities`, ganze MCP-Tool-Namensräume in
`exclude_mcp_servers` oder die endgültig angebotenen Tool-Namen in `exclude_tools`
ein. Eine Connection namens `github-work` nutzt den Namensraum `github_work`;
ein persönliches Binding nutzt den tatsächlichen Namensraum des Kontos, häufig
den Katalogschlüssel wie `notion`. Mehrere persönliche Konten können verschiedene
Namensräume haben. Geben Sie für ein einzelnes MCP-Tool sein Präfix an, etwa
`github_work_search`, und verwenden Sie den durch ein Binding umbenannten Namen.
Ausnahmen beeinflussen die Sichtbarkeit; die Allowlists von Connection und
Binding kontrollieren weiterhin den Zugriff.

Native Tools des Providers und Capability-Hooks bleiben aktiv. Skills behalten
ihre eigene Entdeckung über `read_skill`. Echtzeit-Sprachgespräche nutzen
keine Zurückstellung durch Tool-Suche. Bleibt jedes Tool sichtbar, gibt es für
die Suche keinen zurückgestellten Katalog zu entdecken.

**Der Builder sagt, wann es sich lohnt.** Sobald die MCP-Bindungen eines Agenten
zusammen mehr als 30 Tools ergeben - nach der eigenen Positivliste jeder Bindung,
sonst nach dem, was ihr Server bei der letzten Prüfung gelistet hat -, zeigt der
MCP-Tab einen Hinweis mit einer groben Token-Schätzung und eine Schaltfläche zum
Aktivieren der MCP-Tool-Suche. Sie fügt die Tool-Suche hinzu oder aktiviert die
MCP-Zurückstellung in der bestehenden Konfiguration und bewahrt dabei Ausnahmen
und Capability-Einstellungen. Von selbst aktiviert er die Zurückstellung nie:
Sie ändert, was das Modell sieht, also bleibt es die Entscheidung des Bearbeiters.

**Die Zurückstellung ändert, was das Modell sieht, nie die Identität eines Tools.**
Ein gefundenes MCP-Tool kommt unter seinem echten, präfigierten Namen an, sodass
das [Genehmigungs-Gate](#what-a-binding-may-change) weiterhin darauf passt und die
Umbenennung einer Bindung es weiterhin erreicht; `ToolSearch` sitzt ganz außen und
liest die Namen, die eine Umbenennung bereits angewandt hat.

**Sie braucht keine Erfassung.** Die lokalen Strategien laufen in Python und
geben keine Tokens aus; die native Suche läuft innerhalb der Anfrage des Providers
selbst, deren Verbrauch der [Budget-Guard](../governance.md) bereits erfasst; und
die Runden zur Entdeckung sind gewöhnliche Modellanfragen, die derselbe Guard
umschließt. Die eine Form, die ihm entgehen würde — eine eigene Suchfunktion, die
selbst ein Modell oder ein Embedding aufruft —, ist bewusst nicht freigegeben.

## Schutzregeln { #guardrails }

Keine Tools. Prüft den Text, der durch einen Run fließt, an vier Kanten und
**schwärzt** entweder einen Treffer oder **blockiert** den Run. Die Prüfungen sind
fertige Detektoren aus `pydantic-ai-harness` und ein Detektor für Telefonnummern,
den der Harness nicht mitbringt; ein Agent ist Daten, deshalb wählt und
parametrisiert die Konfiguration sie, statt eine Python-Prüfung mitzuführen.

| Kante | Liest | Schwärzen | Blockieren |
| --- | --- | --- | --- |
| Eingabe | den Prompt des Nutzers | `redact_secrets_in`, `redact_pii_in` | `blocked_keywords_in` |
| Ausgabe | die Antwort des Agents und den Text, den seine Entwürfe, Zeichnungen, Diagramme, Seiten und Fragen zeigen | `redact_secrets_out`, `redact_pii_out` | `blocked_keywords_out` |
| Tool-Ergebnis | was ein Tool zurückgab, bevor das Modell es liest | `redact_secrets_tool`, `redact_pii_tool` | `blocked_keywords_tool` |
| Tool-Argumente | was der Agent einem Tool übergibt, bevor das Tool läuft | `redact_secrets_args`, `redact_pii_args` | `blocked_keywords_args` |

| Konfiguration | Standard |  |
| --- | --- | --- |
| `redact_secrets_*` | `false` | API-Schlüssel, Tokens, JWTs, PEM-Blöcke, Passwörter in Adressen, Schlüssel in Query-Strings und Formularen sowie Basic- und Bearer-Authorization-Header entfernen |
| `redact_pii_*` | `false` | E-Mail, Telefonnummer (gültig in ihrem Nummerierungsplan), IBAN (mod-97), Karte (Luhn) und US-SSN entfernen |
| `blocked_keywords_*` | `""` | durch Komma oder Zeilenumbruch getrennte Begriffe; ein Treffer beendet den Run |
| `phone_regions` | `"US, GB, DE, PL"` | durch Komma oder Zeilenumbruch getrennte ISO-3166-Codes, deren nationale Telefonformate das PII-Schwärzen liest, höchstens 16 |

Jedes Kantenfeld ist standardmäßig aus, und eine Capability, die ohne konfigurierte
Kante aktiviert wird, hängt nichts an — ein Agent, der sie nicht nutzt, zahlt nichts.

**Eine Telefonnummer wird nur geschwärzt, wenn sie eine echte Nummer ist.** Der
Detektor stammt aus libphonenumber und läuft mit der Stufe `STRICT_GROUPING`: Ein
Kandidat wird nur angenommen, wenn er zum Nummerierungsplan seines Landes passt und
seine Trennzeichen dort stehen, wo dieses Land Ziffern gruppiert, sodass ein Datum,
ein Betrag oder eine Bestellnummer, die eine Regel nach Ziffernzahl treffen würde,
durchkommt. Eine mit `+` geschriebene Nummer nennt ihr Land selbst
und wird geschwärzt, gleich was `phone_regions` aufführt. Eine nationale Nummer wie
`415-555-0132` wird gegen jedes aufgeführte Land gelesen, und jedes weitere Land
erweitert, was eine bloße Ziffernfolge sein kann: `123456789` ist eine gültige
polnische Festnetznummer, also wird mit `PL` in der Liste auch eine neunstellige
Bestellnummer geschwärzt. Die Gruppierung wirkt in beide Richtungen: eine
US-Postleitzahl im Format ZIP+4, die mit `0` beginnt, etwa `02134-1234`, ist wie
eine deutsche Vorwahl mit Rufnummer gruppiert und wird mit `DE` in der Liste
geschwärzt. Führen Sie die Länder auf, die der Agent bedient. Ein
unbekannter Code (meist `UK` statt `GB`) oder eine Liste mit mehr als 16 Codes
wird beim Veröffentlichen abgelehnt. Bei bis zu vier Ländern wird ein Text mit mehr
als 200.000 Zeichen oder mehr als 10.000 Ziffern gar nicht gelesen. Jedes Land über
vier ist ein weiterer Durchlauf über den Text, daher sinken beide Grenzen im selben
Verhältnis, bei sechzehn auf 50.000 Zeichen und 2.500 Ziffern. Ein Text über der
Grenze beendet den Run mit `guardrail_blocked`, denn ihn ungelesen weiterzugeben,
gäbe jede Nummer darin weiter.

**Das Schwärzen schreibt um; eine Blockade ist ein Run-Ergebnis.** Ein Schwärzer
entfernt den Treffer, und der Run läuft zu Ende — eine Antwort, die einen Schlüssel
zurückzitiert hat, hat die Arbeit trotzdem getan. Eine Schlagwort-Blockade beendet
den Run stattdessen mit dem Status `guardrail_blocked`, einem eigenen Ergebnis
neben `budget_exceeded`, denn eine Ablehnung ist die Plattform bei der Arbeit, und
ein Betreiber, der nach Problemen filtert, sollte sie finden können, statt dass
sie sich wie jede abgeschlossene Antwort liest. Siehe
[Governance](../governance.md).

**Die Nachricht eines blockierten Zugs wird nicht erneut gelesen.** Jede Prüfung
liest nur, was in ihrem eigenen Zug neu ist, daher spielt der Verlauf eines späteren
Zugs die Nachricht eines `guardrail_blocked`-Runs nicht erneut ab, gleich welche
Prüfung ihn gestoppt hat. An ihrer Stelle liest das Modell einen kurzen Hinweis,
dass ein Guardrail diesen Zug gestoppt hat, ohne den Text der Nachricht und ohne
das, was die mit ihr gesendeten Dateien hinzugefügt haben. Die Unterhaltung zeigt
der Person weiterhin, was sie eingegeben hat. Die Ablehnung eines Agent-Schritts
im Workflow markiert auch die genaue Quellnachricht im Chat. Die Suche in früheren
Unterhaltungen (`conversation_search`) lässt abgelehnte Nachrichten bei Treffern,
Ausschnitten und beim Lesen des Transkripts aus. Diese Tools erhalten keinen Titel
einer Unterhaltung mit einem abgelehnten Zug, auch bei bereits gespeicherten Titeln.

Wiederholungen und aufgerufene Workflows behalten diese Herkunft der Ablehnung.
Sie erben weder ein Antwortziel noch Zugriff auf den Workspace des Quellchats.
War ein neu abgelehnter Zug bereits komprimiert, wird die gespeicherte
Zusammenfassung, die ihn enthält, verworfen. Der spätere Verlauf wird mit dem
Ablehnungshinweis neu aufgebaut. Gesprächserwähnungen verwenden dieselbe
gefilterte Liste, damit ihre Bezeichnungen keinem Modell abgelehnten Text wiedergeben.

Eine bereits laufende Komprimierung kann einen später abgelehnten Zug nicht
wieder im Cache speichern. Beim Upgrade werden vorhandene Zusammenfassungen
einmal neu aufgebaut; die ursprünglichen Nachrichten bleiben erhalten.

Jeder Run prüft seinen Verlaufsstand vor jeder Modellanfrage, auch nach Tool-Aufrufen. Agenten-, Modell- und Entscheidungsschritte eines Workflows prüfen außerdem ihre gemeinsame Chatquelle vor dem Start; wartende Schritte dürfen eine abgelehnte oder gelöschte Quelle nicht wiederverwenden. Voice-Zusammenfassungen und neue Realtime-Sitzungen verwenden dieselbe Revisionsprüfung.

Coding-Harnesses prüfen denselben Kontext vor dem Start und vor jedem ACP-Prompt, auch nach einer Korrektur der Aufgabe.

Wird ein früherer Zug abgelehnt, während ein Run auf Freigabe oder eine Antwort
wartet, stoppt der Run vor der Wiederholung von Tools oder einem Modellaufruf.
Beginnen Sie einen neuen Zug mit dem aktuellen, gefilterten Verlauf.

**Eine Ausgabeprüfung greift, bevor jemand die Antwort sieht.** Jede Oberfläche
streamt: Der Web-Chat und das eingebettete Widget senden die Antwort, während sie
geschrieben wird, und ein Channel-Bot bearbeitet seine Antwort, während der Text
ankommt. Ist irgendeine Ausgabeprüfung konfiguriert, wird jedes Stück Text und
Reasoning zurückgehalten, bis es vollständig ist, mit denselben Detektoren geprüft und
erst dann gesendet. Ein Schlüssel, der auf zwei Chunks verteilt ist, wird trotzdem
erkannt. Einer, der auf zwei Teile verteilt ist, etwa Text vor einem Tool-Aufruf
und Text danach oder Reasoning und dann die Antwort, beendet den Run, bevor seine
zweite Hälfte gesendet wird, weil die erste schon angezeigt wird. Ebenso Text, den das Modell schreibt, bevor es ein Tool aufruft — er gehört
nicht zur endgültigen Antwort, wird aber trotzdem angezeigt und gespeichert. Der Preis
ist, dass die Antwort eines solchen Agents Schritt für Schritt statt Wort für Wort
ankommt. Ein Agent ohne Ausgabeprüfung streamt wie bisher. Eine Schlagwort-Blockade
in der Antwort beendet den Run, bevor irgendetwas vom blockierten Text angezeigt oder
gespeichert wird. Reasoning ist nicht die Antwort, daher beendet ein blockiertes
Schlagwort dort den Run nicht: Dieser Reasoning-Schritt zeigt stattdessen
`[reasoning withheld by the output guardrail]`.

**Tool-Argumente sind eine eigene Kante.** Jeder Text, den der Agent einem Tool
übergibt, wird geprüft, sobald die Antwort des Modells eintrifft, bevor das Tool
läuft. Den geschwärzten Wert erhält das Tool, speichert das Transkript und zeigt der
Stream, und ein gesperrtes Stichwort beendet den Run, bevor ein Tool aufgerufen
wird. Getrennt von der Ausgabeprüfung, weil das Schwärzen eines Arguments ändert,
was das Tool tut: Eine E-Mail geht mit einem Platzhalter statt des Schlüssels
hinaus. Solange sie aktiv ist, werden die Argumente eines Aufrufs zurückgehalten,
bis der Aufruf vollständig ist, wie die Antwort. Die Ausnahme ist, was ein Aufruf der Person zeigt - ein
[Entwurf](#drafts), eine Zeichnung, ein Diagramm, eine Seite oder eine Frage: Die
Ausgabe-Kante prüft seinen Text wie die Antwort, ob diese Kante aktiv ist oder nicht. In
einer Zeichnung oder Seite sind das der Text, die lesbaren Attribute (`alt`, `title`,
`aria-label`, `aria-description`, `label`,
`placeholder`, `value`, `href`, `src`, außer einem eingebetteten Bild oder einer Base64-`data:`-URI) und die Strings in einem Skript; Tags,
Kommentare, Stile und Code bleiben unverändert. Eine Zeichnung oder Seite erscheint,
wenn der Aufruf vollständig ist, nicht beim Schreiben.

**Ein Delegat streamt unter der Ausgabeprüfung des delegierenden Runs.** Text und
Reasoning, die ein Delegat im Delegationspanel schreibt, durchlaufen dieselbe
Prüfung wie die Antwort des Runs, auf jeder Delegationsebene. Ein gesperrtes
Stichwort beendet diese Delegation, bevor etwas davon gezeigt wird, und der
delegierende Agent erfährt, dass sie fehlgeschlagen ist.

Der Stream-Filter erbt die Größengrenzen des Telefonnummern-Detektors, sodass ein
Antwortteil, der dafür zu lang ist, den Run so beendet, wie es die endgültige Antwort
täte. Weil sich der Filter in den Event-Stream des Runs einhängt, streamen die
Modellanfragen eines Agents mit Guardrail auch über die HTTP-API, sein Modell muss
also Streaming unterstützen.

**Bei personenbezogenen Daten ändert die Eingabekante, was das Modell liest, nicht
das Transkript.** Ein geschwärzter Prompt erreicht das Modell bereinigt, aber die
Unterhaltung speichert die Nachricht so, wie die Person sie eingegeben hat,
einschließlich personenbezogener Daten. Wer die Unterhaltung lesen kann, kann auch
diese Nachricht lesen.

**`redact_secrets_in` bereinigt auch, was gespeichert wird.** Ist es eingeschaltet,
wird ein Zugangsdatum, das die Person eingibt oder einfügt, zu einem Platzhalter wie
`[redacted:anthropic_key]`, bevor es gespeichert, den anderen Teilnehmern der
Unterhaltung gezeigt oder an das Modell gesendet wird. Das gilt für die Nachricht,
die Beschreibung einer angehängten Datei, eine Antwort auf eine Frage des Agents und
die Notiz beim Ablehnen eines Tool-Aufrufs. Ohne diese Option wird ein eingefügter
Schlüssel so gespeichert und gesendet, wie er eingegeben wurde. Ein Freigabeschritt
in einem Workflow hat keine eigene Schutzregel: Seine Notiz und die freigegebene
Fassung bleiben, wie sie geschrieben wurden, und ein Agent-Schritt danach liest sie
über seine eigene Eingabekante. Zugangsdaten, die ein Agent braucht, gehören in den
[Vault](../secrets.md) oder eine Verbindung.

Das für Menschen sichtbare Transkript bleibt das ursprüngliche Auditprotokoll, ohne
seine Zugangsdaten, wenn `redact_secrets_in` eingeschaltet ist. Eine separate bereinigte Kopie einschließlich Anhangsbeschreibung wird für Modellhistorie und Zitate gespeichert. Spätere Züge behalten diese Kopie auch nach Deaktivierung der Eingabeschwärzung. Ältere Historie wird vor der Kontextverwaltung geprüft; blockierte Züge verwenden weiterhin den Ablehnungsmarker.

**Die Eingabekante prüft einen Anhang, bevor er geschrieben wird.** Eine angehängte
Datei erreicht den Prompt als ihr Name, ihr Pfad und ihre ersten 20 Zeilen
(höchstens 2.000 Zeichen), und die Eingabekante liest sie zusammen mit der Nachricht
der Person. Bei einem Agent mit Workspace wird dieser Text geprüft, bevor die Datei
nach `uploads/` kopiert wird. Ein Zug, den die Kante blockiert, schreibt also
nichts, und ein späterer Zug in einem Workspace mit Scope `conversation`, `user`
oder `agent` hat keine abgelehnte Datei zum Öffnen. Die Kante liest nur diese ersten
Zeilen, ein blockierter Begriff weiter unten in der Datei wird hier also nicht
erkannt; dafür gibt es die Prüfung der Tool-Ergebnisse. Ein direkt mitgesendetes
Bild ist kein Text, also liest die Kante es nicht: Bei einem Prompt mit Bild prüft
die Kante nur die Wörter, nie die Bytes des Bildes, und eine Schwärzung ändert diese
Wörter und behält das Bild. Ein im Code gebauter Prompt
kann auch eine Textdatei mitführen, die als der UTF-8-Text geprüft wird, den
ein Modell erhält; eine Datei, die einen anderen Zeichensatz angibt oder in dem
angegebenen nicht gültig ist, blockiert den Zug. Ein solcher Prompt kann auch einen
Link mitführen, der ebenfalls geprüft wird: Eine Schwärzung lässt sich nicht in einen Link
schreiben, ohne ihn zu zerstören, also blockiert ein Treffer dort. Weil
die Bytes nicht mehr entscheiden, sagt die Prüfung vor dem Schreiben einen Zug mit
Bild so voraus wie jeden anderen.

**Die Prüfung von Tool-Ergebnissen schwärzt und blockiert; sie erkennt keine
Anweisungen.** Sie entfernt Geheimnisse und personenbezogene Daten aus dem, was ein
Tool zurückgegeben hat, und blockiert bei aufgeführten Wörtern. Eine Anweisung, die in
einer abgerufenen Seite, einer Datei oder der Antwort eines MCP-Servers versteckt ist,
erkennt sie nicht. Was eine solche Anweisung am Wirken hindert, ist die
[Freigabeschranke](../governance.md) für Tools, die etwas verändern. Was von außen
zum Modell gelangt - ein Dokumentabschnitt, ein Websuchergebnis, die Antwort eines
externen MCP-Servers, eine angehängte Datei -, ist eingezäunt und als Daten, nicht als
Anweisungen gekennzeichnet.

Eine Sache steht bewusst außerhalb des Umfangs: Das
`approve`-Urteil des Harness für ein Tool ist nicht portiert:
[Genehmigungen](../governance.md) parken einen Run bereits pro Tool für eine
menschliche Entscheidung, und ein zweiter, regelgetriebener Pfad zu demselben
Mechanismus ist das, was eine einzige Tür vermeidet.

## Infos zum Chat-Kanal { #chat-channel-lookup }

`get_channel_info` — _Beschreibt den Kanal, in dem diese Unterhaltung stattfindet._
`list_channel_members` — _Listet die Personen in diesem Kanal auf._
`search_channels` — _Findet andere Kanäle nach Namen oder Zweck, ohne sie zu lesen._
`read_channel_history` — _Liest die jüngsten Nachrichten in diesem Kanal, die neuesten zuletzt._
`send_channel_file` — _Angeforderte Workspace-Datei senden._

Verbinden Sie das Konto mit einer direkten Nachricht an den Bot: nur `link` ohne Schrägstrich. Öffnen Sie den privaten Verbindungslink nach der Anmeldung bei AgenticOS und kehren Sie zum Channel zurück. Benötigen frühere Thread-Dateien eine Kontoverbindung, erklärt der Bot dies ohne Download und versucht es nach der Verbindung erneut. Channel-Bilder verwenden die doppelte CSS-Auflösung; sehr breite horizontale Mermaid-Flussdiagramme erhalten nur für das PNG eine vertikale Anordnung.

Die eine Capability, die der Spec eines Agents nicht binden darf. Sie wird **pro
Bindung** gewährt, im Builder unter _Where this agent is available_, denn eine
Organisation kann einen Agent an zwei Mattermost-Server und drei Slack-Workspaces
binden — und „darf er lesen, was in diesem Kanal gesagt wurde“ hat beim internen
eine andere Antwort als beim Kundenkanal. Ein Feld im Spec hätte eine Antwort für
alle fünf, deshalb lehnt die Veröffentlichungsprüfung `channel_tools` in einem Spec
ab, und der Run baut die Bindung aus der Zeile zusammen, die die Nachricht
zugelassen hat — genau so, wie er den Prompt dieser Zeile an die Instruktionen
anhängt.

Sie ist trotzdem eine gewöhnliche Registry-Capability, und das ist der Sinn dieses
Vorgehens statt des Einschleusens eines Toolsets: Ihre Tools können durch
`tool_approval` gegatet und durch `tool_overrides` umbenannt werden, und beides
liest den Spec.

| Konfiguration | Standard | Bereich |
| --- | --- | --- |
| `tools` | `[]` | beliebige der vier ids |
| `default_limit` | 20 | 1–200 |

Standardmäßig wird nichts gewährt, und was eine Plattform nicht beantworten kann,
wird nicht angeboten: Telegram gibt einem Bot kein Verzeichnis von Chats zum Suchen
und keine Möglichkeit, Nachrichten zu lesen, die ihm nicht gesendet wurden.
`docs/channels.md` hat die Tabelle pro Plattform und die Begründung.

Drei Eigenschaften gelten auf jeder Plattform:

- **Die Mitgliedschaft des Bots ist die gesamte Berechtigungsgrenze.** Jeder Aufruf
  verwendet das Token des Bots, der Agent sieht also genau das, was der Bot sieht.
- **Das Modell benennt nie einen Kanal.** Die Tools sind serverseitig an den Kanal
  gebunden, in dem die Nachricht eingegangen ist — in einem Thread an den Kanal, der
  ihn enthält.
- **Außerhalb eines Kanals steuert sie nichts bei.** Ein Run vom Dashboard, aus der
  API oder aus einem Zeitplan hat kein Verzeichnis, deshalb wird die Capability gar
  nicht erst angehängt — aus demselben Grund, aus dem `knowledge` ohne Collections
  nicht angehängt wird.

## Rückfragen { #ask-the-user }

Braucht ein Agent eine Entscheidung, die nur der Mensch treffen kann, fragt er,
statt zu raten: `ask_user_question` nimmt eine bis zehn Multiple-Choice-Fragen,
jede mit einer kurzen Überschrift, zwei bis sechs Optionen samt Bedeutung und der
Angabe, ob mehrere gewählt werden dürfen. Die Konsole zeigt sie als Karte, eine
Frage nach der anderen, mit Platz für eine eigene Antwort und einer Übersicht vor
dem Senden; der Agent erhält die Auswahl nach Überschrift oder erfährt, dass die
Person abgelehnt hat, und macht weiter.

Das Tool und sein Schema stammen aus `AskUser` in pydantic-ai-harness. Es ist in
jedem neuen Agent und jeder Vorlage standardmäßig aktiv und lässt sich abschalten.
Ein eigenständiger Agent-Run ohne Fragekanal — aus einem Zeitplan, Webhook oder
der API — erfährt, dass die Person abgelehnt hat.

Im Konsolenchat speichert der Run seine Fragen und pausiert, bevor die Karte
erscheint — im Run-Verlauf als **Wartet auf eine Antwort**. Ein Chatwechsel,
Neuladen oder das Öffnen der Unterhaltung auf einem anderen Gerät stellt die
unbeantwortete Karte wieder her. Die Konsole sendet Antworten über ihre aktive
Chatverbindung, damit ein delegierter Agent während der Fortsetzung weitere
Fragen stellen kann. Ohne Verbindung wartet die Karte auf die Wiederverbindung.

Antworten werden gespeichert, sobald sie angenommen sind, und spätere Runden der
Unterhaltung tragen sie mit - auch in einer Projekt-, einer geteilten oder einer
Kanalunterhaltung -, sodass der Agent liest, was schon beantwortet ist, statt erneut zu
fragen, auch wenn die Fortsetzung fehlschlug oder ihr Schrittlimit erreichte.

Antworten kann nur die gefragte Person. API-Clients können
`POST /runs/{run_id}/answers` verwenden; `GET /runs/{run_id}/questions` liest die
Karte zurück. Nach einem Tag (`QUESTION_EXPIRY_HOURS`, 24) endet der Run als
abgebrochen, und der Schritt hält fest, dass die Person nicht rechtzeitig
geantwortet hat.

In einem Workflow-Agent-Schritt speichert dasselbe Tool die Unterhaltung und pausiert den Workflow mit **Wartet auf Benutzer**. Antworte in der Workflow-Run-Ansicht oder im ursprünglichen Chat. Die Antwort wird gespeichert, und der Workflow-Worker setzt denselben Agent-Run mit seinem Budget und den bisherigen Tool-Ergebnissen fort. Workflow-Clients lesen `GET /workflow-runs/{run_id}/questions` und senden `POST /workflow-runs/{run_id}/nodes/{node_run_id}/answers` mit dem üblichen Objekt `responses`. Jeder Eintrag nennt die zugehörige `workflow_run_id`; verwende diese beim Beantworten einer Frage aus einem synchron aufgerufenen Workflow.

Fragekarten erscheinen nur, solange du den zugehörigen Workflow ausführen darfst. Eine **use**-Freigabe für diesen Workflow erlaubt ebenfalls das Antworten; andere Personen mit Lesezugriff können nicht für dich antworten.

## Entwürfe { #drafts }

`write_draft` — _Show a draft the person will send or paste somewhere else, as a card
they copy from._

Bittet jemand um eine E-Mail, eine Antwort auf Slack, einen Beitrag oder eine
Ticket-Beschreibung, legt der Agent den Text in eine eigene Karte, statt ihn in die
Antwort zu mischen. So muss nichts von Hand markiert oder am Ziel aufgeräumt
werden.

Die Karte hat einen Titel und eine Art (Email, Slack message, Post). Ein
Text mit Teilen, die an verschiedenen Stellen eingefügt werden - Betreff und Inhalt
einer E-Mail - hat ein Segment pro Teil, und jedes Segment hat ein eigenes
Kopiersymbol in der Ecke. Ein Segment zeigt seinen Namen nur dort, wo er die Teile
unterscheidbar macht, und einen kleinen Typhinweis in der unteren Ecke: standardmäßig
`text`, `markdown`, wenn die Person es wollte, oder eine Sprache für ein Snippet,
das der Text mitbringt.

Kopieren legt **reinen Text** in die Zwischenablage: genau den Text des Segments,
ohne dessen Namen und ohne Leerzeilen am Anfang und Ende. Nie HTML oder
formatierten Text, er wird also in der Schrift und den Farben des Ziels eingefügt.
Ein Feld wird so gezeigt, wie es getippt wurde, und `<b>` wird nie interpretiert.
Ein `markdown`-Teil hat eine Schaltfläche Vorschau, die ihn gerendert zeigt: Links
funktionieren, Bilder erscheinen als Links und werden nicht geladen; Quelle führt
zum Text zurück. Kopieren liefert immer die Quelle.

Muss die Person eine Angabe selbst ergänzen, die der Agent nicht kennt, schreibt er
statt einer Erfindung einen kurzen Platzhalter in eckigen Klammern, etwa `[Ihr Name]`
oder `[Datum]`. Die Karte zeigt jeden Text in eckigen Klammern, der einen Buchstaben
enthält, rot an, außer Links, Fußnoten, zitierte Zeilen und Code, damit nichts
unausgefüllt verschickt wird, außer in der Vorschau eines Markdown-Teils. Kopieren
behält die Klammern.

Zwei bis fünf Varianten desselben Entwurfs („gib mir zwei Versionen") kommen in einem
Aufruf als **Varianten** und erscheinen als Tabs mit ein bis zwei Wörtern als Name
(„Kurz", „Mit Details"). Die Grenzen: ein Titel bis 120 Zeichen, bis zu 10 Felder je
Variante, bis zu 20.000 Zeichen je Feld und kein leeres Feld, keinen leeren Titel und keine leere Art. Ein Aufruf, der eine
Grenze verletzt, wird mit einer Meldung abgelehnt, die nennt, was zu korrigieren
ist; das Modell versucht es erneut, und eine leere Karte erscheint nie.

Die [Ausgabe-Kante](#guardrails) eines Agents prüft einen Entwurf wie seine Antwort:
Ein Geheimnis oder personenbezogene Daten, die sie schwärzt, sind auch in der Karte
geschwärzt, und ein gesperrtes Stichwort stoppt den Run. Entwürfe, die gespeichert
wurden, bevor der Agent diese Schutzmaßnahme hatte, werden nicht umgeschrieben.

Die Karte wird aus den Argumenten des gespeicherten Aufrufs neu aufgebaut; wer die
Unterhaltung wieder öffnet, sieht dieselbe Karte. Eine per Link geteilte
Unterhaltung trägt ihre Entwürfe ebenfalls (die neuesten 50, zusammen höchstens 500.000
Zeichen, da jeder mit dem Link sie laden kann). Ein abgelehnter Aufruf oder einer,
dessen Argumente sich nicht mehr lesen lassen, zeigt keine Karte.

Angeboten wird sie **nur im Web-Chat**, weil nur diese Oberfläche die Karte
zeichnet. Die Desktop- und die Telefon-App laden dieselbe Konsole und bekommen sie
daher auch, einschließlich Quick Ask. Auf jeder anderen Oberfläche - gehostete
Seiten und das eingebettete Widget, Chat-Kanäle, die API, Zeitpläne, Workflows, Hintergrund-Topics, Sprache - und
für einen Subagent, dessen Ausgabe zum übergeordneten Modell geht und nicht zur
Person, sieht der Agent das Tool nicht und schreibt den Text wie bisher in seine
Antwort.

Sie ist in jedem neuen Agent, jeder Vorlage und den vom Architect erstellten Agents
standardmäßig an, und ein Autor kann sie abschalten. Bestehende Agents bleiben
unverändert, bis ihr Autor sie einschaltet und eine neue Version veröffentlicht.

Im eigenen Gespräch der Person hat jeder Text- oder Markdown-Teil eine
Schaltfläche **Bearbeiten**. Ihre Version ersetzt die des Agenten in der Karte
und in dem, was Kopieren liefert, solange die Seite offen ist; der gespeicherte
Entwurf ändert sich nicht. Hat der Agent ein [persönliches Gedächtnis](#memory-claims)
und ist die Gedächtnispflege an, wird die Änderung außerdem einmal darauf
gelesen, wie die Person solche Entwürfe mag, und der Agent
[merkt es sich](#memory-claims). Geteilte Transkripte und Code-Teile haben kein
Bearbeiten.

!!! note "Grenze: ein umbenanntes Tool"
Die Konsole findet die Karte am Namen des Tools, wie bei `draw` und
`create_chart`. Eine Bindung, die `write_draft` umbenennt, verliert die Karte:
der Aufruf erscheint als gewöhnlicher Schritt. Verfolgt in
[#2740](https://github.com/vstorm-co/agenticos/issues/2740).

## Nächste Schritte { #follow-ups }

In Teams, Slack, WhatsApp, Telegram und Feishu / Lark bietet **Nächste Schritte** dem Hauptagenten auch `offer_buttons` für gezielte Aktionen nach einer Antwort. Dafür ist kein Vorschlagsmodell erforderlich. Bis zu drei Schaltflächen sind möglich. Ein Link öffnet eine HTTPS-Adresse. Eine Antwort sendet ihre Beschriftung als nächste Nachricht. Automatische Vorschläge entfallen für diese Runde. Eine Antwort erteilt keine Genehmigung.

Schaltflächen werden im Konsolenchat und den genannten Nachrichtenkanälen
unterstützt. Öffentliche Widgets, gehostete Seiten und reine Embed-Sockets
verarbeiten keine Vorschlagskarten und starten daher keinen kostenpflichtigen
Follow-up-Lauf. Vor Generierung und Zustellung prüfen Kanalaufgaben die
aufgezeichnete Absenderidentität, Bot-Bindung, aktuelle Zugriffsrichtlinie und
Raummitgliedschaft erneut. Zugelassene Raumteilnehmer ohne verknüpftes Konto
bleiben vom Herausgeber getrennt, dem die Kosten zugerechnet werden.

Die Schaltflächen für nächste Schritte erstellt ausschließlich ein separates
Modell, ausgewählt unter **Modell für nächste Schritte** (`model_profile_id`).
Ohne Auswahl sind Vorschläge deaktiviert. Wählen Sie nach dem Upgrade ein Profil
in Follow-ups aus, um die Schaltflächen weiter zu nutzen. Das Hauptmodell erhält
`suggest_next_steps` nicht und wartet weder beim Abschluss seiner Antwort noch
bei der Annahme der nächsten Nachricht auf Vorschläge.

Nachdem die Antwort gespeichert und die Transaktion bestätigt wurde, liest eine
optionale Hintergrundaufgabe die Frage dieses Runs und die gespeicherte Antwort.
Sie liefert bis zu drei kurze Schritte in der Sprache der Person oder keine.
Die Konsole erhält später ein Ereignis mit der genauen Unterhaltung und Antwort;
ein neuerer Turn bleibt unberührt. Gespeicherte Schaltflächen bleiben nach dem
Wiederöffnen erhalten. Slack, Teams, Telegram und Mattermost beginnen diese Arbeit
nach dem Senden der Hauptantwort und senden die Schaltflächen separat.

Das Hilfsmodell hat keine Tools und keine Anweisungen des Hauptagenten. Sein
eigener Run prüft Agenten-, Abteilungs- und Organisationsbudgets, übernimmt den
Datenschutz beim Tracing und erfasst seine Kosten separat, auch bei Fehlern.
Die Kosten der Hauptantwort bleiben unverändert. Jeder Prozess erlaubt vier
solche Aufgaben gleichzeitig; weitere werden übersprungen. Die Modellarbeit ist
auf 15 Sekunden, höchstens zwei Anfragen und 512 Ausgabetokens begrenzt. Es gibt
keine automatische Wiederholung. Beim Herunterfahren oder Verbindungsverlust
können Vorschläge verloren gehen; die Antwort wird niemals durch einen Fehler ersetzt.

Activity kennzeichnet den Hilfs-Run als **Nächste Schritte**. Er behält die
Leseberechtigungen der ursprünglichen Unterhaltung und zählt zu deren Gesamtkosten,
ohne sie als beschäftigt zu markieren oder ihren letzten Haupt-Run zu ersetzen.

`suggest_next_steps` bleibt für Verlauf und bestehende Spec-Einstellungen die
gespeicherte Identität der Schaltflächen; das Hauptmodell kann es nicht aufrufen.

`propose_setup` schlägt bis zu drei Dinge zum Einrichten vor, als Karten unter
der Antwort: einen eigenen Agent der Person, eine Routine oder einen Dienst zum
Verbinden. Eine Karte wirkt mit einem Klick - eine Routine öffnet den
Routinendialog ausgefüllt, auf dem Agent, der sie vorgeschlagen hat; ein Agent
ist eine Frage an den Architect.

Eine Verbindung, die ihren Server mit dem Katalogschlüssel nennt, ist die Karte dieses Dienstes - mit seinem Logo und
seinem Verbinden, das direkt zur Anmeldung beim Anbieter und zurück ins Gespräch
führt -, und eine ohne Schlüssel öffnet die Seite der MCP-Server an ihrem
Hinzufügen-Button. Der AgenticOS-Agent beendet sein Kennenlerngespräch damit und
bietet eine Verbindungskarte an, wann immer eine Anfrage einen Dienst braucht,
den die Person noch nicht verbunden hat. Die Karten gibt es nur in der Konsole; eine Chat-App zeichnet sie nicht.

Sie ist im Starter-Agent und im Architect eingeschaltet, und ein Autor kann sie
abschalten. Ein Sprachanruf lässt sie weg.

Ein Einrichtungsvorschlag vom Typ `watch` öffnet das persönliche Beobachtungsformular mit Titel und Aufgabe. Die Person wählt ein tatsächlich verbundenes Konto und prüft Intervall sowie genehmigte Agentenquellen. Ein Vorschlag erstellt oder aktiviert keine Beobachtung.

## Was eine Bindung ändern darf { #what-a-binding-may-change }

Der Katalog ist die Antwort des Deployments auf „was existiert“. Ein
`capabilities[]`-Eintrag in einem Spec ist die Antwort eines Agents auf „wie
benutze ich es“, und er darf vier Dinge ändern:

| Feld | Wirkung |
| --- | --- |
| `config` | Gegen das Schema dieser Capability validiert, **beim Veröffentlichen**, nicht zur Laufzeit |
| `approval` | `default` \ | `required` \ | `never` für jedes Tool, das die Capability beisteuert |
| `tool_approval` | Dasselbe, pro Tool, überschreibt `approval` |
| `tool_overrides` | Pro Tool: der `name` und die `description`, die das Modell sieht, und `ui_visibility`, wer seine Aufrufe sieht |
| `secret_id` | Welches Secret der Organisation eine deklarierte Schlüsselanforderung erfüllt |
| `enabled` | Aus, ohne die Konfiguration zu verlieren |

Die Genehmigung ist der Grund, warum eine Capability ihre Tools überhaupt
deklariert. „Darf dieser Agent Dateien schreiben“ und „darf er sie lesen“ sind zwei
Entscheidungen, obwohl eine Capability beide beantwortet — deshalb bleibt das
Aktivieren pro Capability, während das Genehmigen pro Tool geschieht. `default`
fragt niemanden; `side_effecting` sagt dem Builder nur, welche Tools auf die Welt
einwirken.

!!! tip "Die Beschreibung eines Tools ist der Prompt mit der größten Hebelwirkung im Produkt"

    Sie ist das, was das Modell liest, bevor es sich zum Aufruf entscheidet, und
    sein Name steuert genauso stark: `search_refund_policy` ist nicht
    `search_documents`. Ein Agent, der von demselben Tool ein anderes Verhalten
    braucht, braucht meist eine andere Formulierung dieser beiden und keine zweite
    geschriebene Capability.

!!! danger "Am stabilen id des Tools verschlüsselt, nie am Namen, den das Modell sieht"

    Das ist es, was ein Genehmigungs-Gate an einem umbenannten Tool hängen lässt.
    Es am sichtbaren Namen zu verschlüsseln, hieße, dass eine Umbenennung das Gate
    still entfernt und ein Aufruf mit Seiteneffekten dann unbeaufsichtigt läuft,
    ohne dass etwas es meldet. Eine id, die keine solche Capability bereitstellt,

wird beim Veröffentlichen abgelehnt, und ebenso ein Name, den kein Modell aufrufen könnte, oder einer, den schon ein anderes Tool des Agenten trägt - das einer anderen Capability oder eines, das die Plattform selbst hinzufügt, etwa `request_capability`. Auch darf ein neuer Name nicht mit `agenticos_` beginnen, dem Präfix der eigenen Tools der Plattform. Wer einen Aufruf freigeben darf, hängt nie von seinem Namen ab: Das Binding der Plattform markiert ihre eigenen Tools, und ein Aufruf hält diese Markierung fest, wenn er auf eine Freigabe wartet.

`ui_visibility` entscheidet, was Menschen von den Aufrufen eines Tools sehen; das Modell liest immer das ganze Ergebnis. `public`, die Voreinstellung, zeigt alles. `redacted` zeigt Name und Argumente des Aufrufs und ersetzt sein Ergebnis durch `[REDACTED]`. `private` lässt den Aufruf weg. Wer die Konfiguration des Agents sehen darf, sieht weiterhin jeden Aufruf, mit einem Hinweis markiert. [Verborgene Tool-Aufrufe](../governance.md#hidden-tool-calls) nennt jede Oberfläche, die die Einstellung erreicht.

## Scopes { #scopes }

Eine Capability darf Scopes deklarieren, die die Organisation gewährt haben muss;
geprüft wird, wenn der Agent zusammengebaut wird:

| Scope | Deklariert von |
| --- | --- |
| `knowledge:read` | `knowledge`, `skills` |
| `conversations:read` | `conversation_search` |
| `web:read` | `web_research` |
| `web:fetch` | `web_fetch` |
| `web:browse` | `browser_use` |
| `code:execute` | `code_execution` |
| `sandbox:execute` | `sandbox` |
| `agents:delegate` | `subagents` |
| `tables:read` | `virtual_tables` und jeder [Workflow-Knoten für Tabellen](workflow-nodes.md#virtual-tables) |
| `tables:write` | die Workflow-Knoten für Tabellen, die schreiben |
| `workflows:run` | `workflows` |
| `computer:use` | `computer_use` |

!!! note "Alle zwölf werden heute standardmäßig gewährt"

    `DEFAULT_GRANTED_SCOPES` in `app/services/agent_registry.py`. Die Verwaltung
    von Scopes pro Organisation ist [Roadmap](https://github.com/vstorm-co/agenticos/blob/main/docs/ROADMAP.md)-Arbeit;
    die Prüfung ist in der Zwischenzeit aktiv und ehrlich statt abgeschaltet und
    vergessen.

!!! warning "`agents:delegate` ist nicht das Tor dafür, an _wen_ delegiert werden darf"

    Das ist `agents:run`, geprüft an der veröffentlichenden Person gegen die Zeile
    jeder Delegierten. Dieser Scope beantwortet eine Frage, die keine Berechtigung
    beantworten kann: ob dieses **Deployment** Agents überhaupt erlaubt, Agents
    aufzurufen. Nehmen Sie ihn aus dieser Menge heraus, und die Delegation ist mit
    einer Änderung überall aus.

Ein Betreiber, der keine verschachtelten Runs oder Fan-out-Abrechnung will,
entfernt ihn, und jeder Spec, der delegiert, sagt das dann beim Veröffentlichen
statt um drei Uhr nachts. `conversations:read` ist derselbe Hebel für die
Unterhaltungssuche: Eine Änderung hält jeden Agent davon ab, vergangene
Unterhaltungen zu lesen, für ein Deployment, das ein Transkript für zu sensibel
hält, um durchsuchbar zu sein, wie eng der Korpus auch gefasst ist.

## Was ein Tool dem Modell sagt { #what-a-tool-tells-the-model }

Eine Tool-Definition ist ein Prompt. Das Modell wählt ein Tool aus und füllt seine
Argumente aus, und zwar aus nichts als dem Text, der daran hängt — deshalb trägt
jedes Tool hier vier Dinge, und das vierte ist das, was üblicherweise weggelassen
wird:

1. **Was es tut**, in einem Satz. Das ist auch das, was der Builder neben dem
   Genehmigungs-Häkchen zeigt, es wird also einmal geschrieben und von beiden
   gelesen.
2. **Wann man es benutzt und wann etwas anderes.** `create_chart` sagt, dass es für
   Zahlen ist, die man bereits hat, und `generate_image` für etwas, das gezeichnet
   werden soll; `glob` sagt, dass es rekursiv sucht, wo `ls` das nicht tut.
3. **Was jedes Argument bedeutet**, einschließlich seines Standards und seiner
   Obergrenze.
4. **Was zurückkommt** — die Form der Antwort, wie ein Fehlschlag aussieht und wo
   das Ergebnis ein abgeschnittener Ausschnitt statt der ganzen Menge ist. Ein
   Modell, das nicht weiß, dass `grep` je nach `output_mode` in drei verschiedenen
   Formen antwortet oder dass `glob` bei 100 Pfaden aufhört, schließt aus einem
   Ausschnitt, als wäre er alles.

Alle vier erreichen das Modell in einer Form, und es ist die von pydantic-ai
selbst: die Prosa in `<summary>`, die Beschreibung der Rückgabe in `<returns>`.

Ein hier geschriebenes Tool bekommt das umsonst — das Framework baut es aus dem
`Returns:`-Abschnitt des Docstrings.

Ein Tool, das aus einer Bibliothek kommt, wird mit einer ausdrücklichen
Beschreibung registriert, was diesen Weg abschneidet. Sein Text läuft deshalb durch
`ToolText` in `app/agents/capabilities/_tool_text.py`, das rendert, was das
Framework gerendert hätte.

Zwei Konventionen in einer Tool-Liste sind eine Sache mehr, die das Modell
zusammenbringen muss, und `tests/test_tool_text_shape.py` ist das, was dafür sorgt,
dass es eine bleibt: Es pinnt `ToolText` gegen ein Tool, das pydantic-ai selbst
baut, und prüft, dass die Tools jeder Capability eine Rückgabeform mitführen.

Das deckt auch die Tools ab, die dieses Deployment nicht geschrieben hat:
`planning` und die Delegations-Tools bekommen den Text dieses Repositories,
`web_fetch` und `search_tools` werden dort neu beschrieben, wo sie gebaut werden,
und `read_tool_result` sowie `read_skill_resource` werden direkt auf dem Toolset
der Bibliothek neu beschrieben. Eines davon war den Aufwand über die Konsistenz
hinaus wert — der Satz der Bibliothek für `read_tool_result` sagte nichts darüber,
womit ein Handle antwortet, und das ist das Einzige, was ein Modell mit einem
Handle braucht.

Ein Tool aus einer Bibliothek, für das dieses Repository keinen Text hat, behält
den der Bibliothek, und das ist der richtige Standard: `run_skill_script` wird
ausgeschlossen statt beschrieben, und falls es je ankommt, kommt es mit dem an, was
sein Autor geschrieben hat.

### Ein Fehler, ein Ergebnis und eine Ablehnung { #a-mistake-a-result-and-a-refusal }

Wie ein Tool über Probleme berichtet, entscheidet, was das Modell als Nächstes tut,
und die drei sind nicht austauschbar.

| Der Fehlschlag | Was das Tool tut | Warum |
| --- | --- | --- |
| Die eigenen Argumente des Modells — eine Diagrammreihe mit der falschen Anzahl Werte, eine Kontextdatei, die es nicht gibt, ein `NameError` in selbst geschriebenem Python | Wiederholungsaufforderung | Ein anderer Aufruf ist eine plausible Behebung, und die Meldung sagt, wie ein korrekter Aufruf aussieht |
| Ein vorübergehender Fehlschlag dessen, was hinter dem Tool steht — ein Suchanbieter ist ausgefallen, eine Wissensdatenbank läuft in einen Timeout | Wiederholungsaufforderung | Ein Fehler in der Form eines Ergebnisses liest sich als „nichts gefunden“, und das Modell antwortet dann selbstbewusst aus dem Gedächtnis, ohne zu sagen, dass es das musste |
| Ein Ergebnis, das schlicht eine schlechte Nachricht ist — ein Befehl mit Exit-Code ungleich null, eine Suche ohne Treffer, ein Kanal, den dieser Bot nicht sehen kann | Als Text zurückgegeben | Es ist die Antwort. Das Modell denkt darüber nach und macht weiter |
| Eine Ablehnung — eine Berechtigungsregel, eine Capability, die das Deployment nicht anbietet | Als Text zurückgegeben | Eine Wiederholungsaufforderung lädt das Modell ein, nach einem Weg daran vorbei zu suchen |

Wiederholungen sind budgetiert: Ein Tool-Aufruf bekommt einen Versuch, sich selbst
zu korrigieren, und eine _jenseits_ dieses Budgets ausgelöste Wiederholung beendet
den ganzen Run statt des Aufrufs. Der letzte Versuch gibt daher seine Meldung
zurück, statt zu werfen — gesteuert, solange Budget dafür da ist, und nie
schlechter als die Antwort, die er ohnehin gegeben hätte. Der eine Helfer, der das
entscheidet, ist `app/agents/capabilities/_failures.py`; `pydantic-ai-backend` hält
dieselbe Regel für die Workspace-Tools.

## Diese Liste erweitern { #adding-to-this-list }

Capabilities sind Code — nichts, was ein Betreiber tippt, bringt eine neue
hervor, und genau das macht die Menge dessen, was ein Agent tun kann, prüfbar.
Siehe [Eine Capability hinzufügen](../howto/add-capability.md) für eine neue, oder
[Einer Capability ein Tool hinzufügen](../howto/add-capability.md#adding-a-tool-to-an-existing-capability),
wenn die Capability bereits existiert.

Für Tools, die hier niemand schreiben muss, siehe [MCP](../mcp.md).

### Entscheidungsepisoden und Improve { #decision-episodes-and-improve }

Eine Entscheidung kann strukturierte Belege enthalten: Situation, Wahl, Alternativen, erwartetes Ergebnis, beobachtetes Ergebnis und Korrektur. Der Agent verwendet `remember` mit `kind: decision` und `episode`; die Gedächtnispflege kann dieselben Angaben aus einer zugelassenen Unterhaltung erfassen. Unbekannte Ergebnisse bleiben leer. Eine Episode bleibt im Bereich der Person-Agent-Beziehung oder des Quellraums. Teilen verlangt weiterhin die ausdrückliche Genehmigung der Zielgruppe.

Unter **Einstellungen → Gedächtnis** liest du Belege und erfasst mit der Korrektur ein beobachtetes Ergebnis. Eine Korrektur fügt einen neuen Eintrag hinzu; die bisherige Episode und ihre Herkunft bleiben im Verlauf. Die deterministische Konsolidierung macht aus Episoden keine allgemeinen Regeln. Löschung entfernt ihre Inhalte zusammen mit den Einträgen; der persönliche Datenexport enthält sie.

**Als Improve-Fall hinzufügen** öffnet eine bearbeitbare Eingabe und erwartete Antwort und fragt, zu welchem Dataset sie hinzugefügt werden; angeboten wird es einem Mitglied, das Datasets bearbeiten darf. Prüfe den Text, entferne, was privat bleiben muss, und stimme dem Hinzufügen ausdrücklich zu. Der Fall erhält das Tag `decision-episode`, hält dich als die Person fest, die gefragt hat, und verknüpft Run und Conversation, aus denen die Episode stammt, solange sie existieren. Wenn du gelöscht wirst, wird er deshalb anonymisiert wie jeder Fall aus deinen Conversations. Bewerte ihn und nimm Änderungen in Improve an oder veröffentliche sie dort. Das Hinzufügen startet keinen Optimierer und veröffentlicht keine Anweisungen automatisch.

Die Auswahl des lokalen Zugriffs gehört zum gewählten Agenten, nicht zu einer globalen Vorgabe für andere Agenten. Das Widerrufen eines Ordners entfernt auch gespeicherte Auswahlen und Coding-Zustimmungen für seine Unterordner. Ältere Desktop-Apps behalten den Zugriff auf den ganzen Computer nur für ein Gespräch; ein Update ermöglicht die Wiederverwendung für weitere Gespräche desselben Agenten.

Die Korrektur `[session:api] Verwende die EU-Zahlen` erreicht die Sitzung `api`. Bei einer aktiven Sitzung erreichen sie auch Korrekturen ohne Adresse; bei mehreren bleiben diese beim übergeordneten Agenten, damit keine andere Aufgabe geändert wird. Der übergeordnete Agent protokolliert die Korrektur einmal, wenn er fortfährt.

Sandbox-Coding-Aufgaben desselben Toolsets laufen nacheinander, damit sich ihre Dateischnappschüsse nicht überschneiden; unabhängige lokale Sitzungen laufen weiterhin parallel.


Integrierte Google-, Microsoft-, Slack- und IMAP-Verbindungen funktionieren auch hier. [Integrierte Integrationen](../integrations.md) beschreibt Einrichtung, Kontowahl, Capabilities, Workflow-Operationen, Wissenssynchronisierung und dauerhafte Änderungscursor.

### Odoo-Geschäftsbereiche { #odoo-business-areas }

`odoo_contacts`, `odoo_crm`, `odoo_sales`, `odoo_accounting`, `odoo_inventory` und `odoo_projects` verwenden die gemeinsamen Kontoeinstellungen der Integrationen. Suche, Lesen und Feldmetadaten sind schreibgeschützt; Erstellen/Ändern erfordert immer eine Genehmigung. Lagerbestände sind schreibgeschützt. JSON-2, benötigte Module, Änderungsgrenzen und ausgewählte Wissensfelder beschreibt [Odoo](../integrations.md#odoo). Ein Organisationskonto darf nur mit Zugriff auf die Verbindung gebunden werden; die Ausführung prüft erneut die aktuellen Rechte des Autors der veröffentlichten Version.

## Verbundene Chat-Apps (`channel_actions`) { #connected-chat-apps-channel_actions }

Ausdrückliche Bot-Freigaben zum Finden von Kanälen, Durchsuchen von Nachrichten und Senden angeforderter Berichte aus jedem Lauf.

| Werkzeug | Aktion |
| --- | --- |
| `list_chat_connections` | Bot-IDs, Freigaben und aktuelles Ziel |
| `find_chat_channels` | Metadaten beigetretener Kanäle mit Seiten |
| `read_chat_messages` | Begrenzter, gefilterter Nachrichtenverlauf |
| `send_chat_message` | Angeforderte Nachricht oder Bericht als Beitrag oder Thread-Antwort |

Jede Operation prüft erneut Organisationsmitgliedschaft, Agentenzugriff, aktive Bindung und Bot sowie anschließend Kanalmitgliedschaft und Thread-Zugehörigkeit. Sie tritt keinen Kanälen bei und verwendet keine Bots anderer Agenten. Suche und Verlauf liefern begrenzte Seiten mit Cursorn; eine leere Trefferseite ist nicht das Ende, solange ein Cursor besteht. Anbieterfehler sind Ablehnungen, keine leeren Ergebnisse. Senden folgt den Freigaberegeln; unbestätigte Sendungen müssen vor einem erneuten Versuch am Ziel geprüft werden. Andere Plattformen behalten ihre Gesprächswerkzeuge; kanalübergreifende Aktionen werden nur bei überprüfbarer Mitgliedschaft angeboten.

## Externer ACP-Agent { #external-acp }

`external_acp` bietet `run_acp_agent`, um vollständige Aufgaben an ein installiertes
ACP-v1-Programm auf dem Computer der auftraggebenden Person zu übergeben. Es nutzt
den vorhandenen Desktop-Aufgabenzyklus und erstellt weder einen A2A-Endpunkt noch
einen Hintergrundauftrag oder eine primäre Gesprächslaufzeit.

Registriere unter **Einstellungen → Desktop-App → Externe ACP-Agenten** (auch bei
den Programmierkonten im Profil) eine feste ID, einen Namen, den absoluten
Programmpfad und ein JSON-Array mit Argumenten, etwa `["acp"]`. Melde dich zuerst
über den Befehl des Programms an. Keine Zugangsdaten in Argumente eintragen. Die
native Bestätigung zeigt den Befehl. Aktiviere im Builder **Externer ACP-Agent**
mit derselben ID. Die Spezifikation speichert die ID, ein Zeitlimit von 1–60 Minuten (Standard 15), optionale Anmelde-/Modellwahl, einen optionalen Pi-Anbieter-/Schlüsselverweis und die Weitergabeflagge. Programm, Befehlsargumente und rohe Zugangsdaten bleiben außerhalb der Spezifikation.

Wähle im Chat diesen Computer und einen Ordner mit genehmigtem Vollzugriff.
Der Start benötigt eine native Zustimmung für Verbindung, Ordner und Registrierung.
Das Programm läuft mit deinem lokalen Konto ohne Betriebssystem-Sandbox und
verwaltet Werkzeuge, Modell und Anmeldung selbst. Nur-Lese-Isolierung wird nicht
zugesichert. Menschliche Genehmigung kann jede Aufgabe separat bestätigen lassen.
Plattformwerkzeuge sind standardmäßig ausgeschaltet. Aktivieren Sie die [durchlaufbezogene Brücke](../desktop.md#runtime-platform-tools) ausdrücklich.

Schritte und Antwort erscheinen im vorhandenen Delegationsbereich. Benannte
Sitzungen werden nur bei angekündigtem `loadSession` fortgesetzt; andernfalls
starte ausdrücklich eine neue Sitzung. Stopp, Zeitlimit und Ordnerentzug beenden
den Prozess. Entfernen oder erneutes Registrieren der ID stoppt ihre Aufgaben und
löscht gespeicherte Zustimmungen und Sitzungs-IDs. Registriere das Programm nach
einem Kontowechsel erneut. Ein Wechsel der Desktop-Verbindung löscht Registrierungen.

Die Nutzung wird ohne Preis erfasst. Abonnementberechtigung, Kontingente und
API-Kosten hängen vom Programmkonto ab. Fehlende Programme, erforderliche Anmeldung,
nicht unterstützte Protokolle und fehlende Fortsetzungsunterstützung ergeben klare
Fehler. Die Registrierung bestätigt keine Abonnementberechtigung beim Anbieter.

`inspect_acp_agent` liest Modell- und Denkoptionen des Kontos beziehungsweise der Sitzung ohne Inferenz-Prompt. `auth_method` ist standardmäßig `configured`; `oauth-personal` fordert die persönliche Google-Anmeldung von Antigravity an. Eine Desktop-Antigravity-Registrierung erzwingt diesen Modus. Optionales `model_id` wählt eine genaue Laufzeit-ID. [Antigravity einrichten](../desktop.md#antigravity-acp) beschreibt Abrechnung und ausstehende Kontoprüfung.

OpenCode-Registrierungen lesen verzögerte Katalogaktualisierungen. Die separate Go-Vorlage filtert den Katalog und beschränkt das primäre Modell auf `opencode-go/`; Hilfsmodelle und Extra Usage bleiben CLI- und Kontoeinstellungen. Siehe [OpenCode und Go einrichten](../desktop.md#opencode-acp).

Die Cursor-Vorlage nutzt das CLI-Konto mit `cursor_login`, entfernt geerbte API-Zugangsdaten und bricht unbeantwortete menschliche Anfragen ab. Die API-Schlüsselregistrierung wartet auf eine bestätigte Isolierung. Siehe [Cursor einrichten](../desktop.md#cursor-acp).

Cline hat getrennte Vorlagen für Konto und geerbten API-Schlüssel, beide auf den Provider Cline und direktes `--acp` beschränkt. [Cline einrichten](../desktop.md#cline-acp) beschreibt Zugangsdaten, Guthaben und Abnahme.

Mistral Vibe nutzt eigene Browser- und Schlüsseleinrichtung; Katalog und Aufgabenbericht nennen bereinigte Quellenangaben. [Vibe einrichten](../desktop.md#mistral-vibe-acp) beschreibt Kosten und Kontoprüfung.

Mistral Vibe meldet `configuration_policy=cli`: Lassen Sie Externe Modell-ID leer und wählen Sie das Modell in Vibe selbst. AgenticOS lehnt Änderungen vor dem Protokollaufbau ab, da die Laufzeit sie als Benutzervorgabe speichern kann.
