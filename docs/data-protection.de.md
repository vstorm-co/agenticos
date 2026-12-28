---
source_sha: "a7479d5a0710"
---

# Datenschutz { #data-protection }

Wo personenbezogene Daten in einem Deployment liegen, was es verlässt und unter
welcher Konfiguration, welche Kontrollen im Code existieren und einen Test
hinter sich haben und welche noch offene Issues sind. Geschrieben für den, der
eine Datenschutzprüfung eines Deployments beantwortet — einen
Datenschutzbeauftragten, einen Sicherheitsverantwortlichen, einen Betreiber —
und ehrlich gehalten über den Unterschied zwischen dem, was die Software kann,
und dem, was ein Deployment tatsächlich entschieden hat.

!!! warning "Eine Seite ist keine Compliance"

    Nichts hier ist ein Nachweis, dass ein Deployment die DSGVO einhält. Die
    Codebasis lässt sich innerhalb einer konformen Umgebung betreiben; ob eine
    solche es *ist*, hängt von den konfigurierten Providern ab, von der
    entschiedenen Aufbewahrung, den unterzeichneten Verträgen und dem Betreiber,
    der sie führt. Jede dieser Bedingungen ist unten als etwas benannt, das zu
    beschaffen und zu prüfen ist, nie als etwas Angenommenes.

Das Capability-Inventar enthält auch den pro Konversation auswählbaren lokalen Coding-Agent, selbst wenn der veröffentlichte Spec keinen solchen Binding enthält oder eine Sandbox nutzt. Diese Zeile beschreibt einen möglichen Weg, keinen Nachweis seiner Nutzung.

Der Export Ihrer personenbezogenen Daten enthält Ihre Nachrichten aus Räumen. Nachrichten anderer Personen und Agenten in diesen Räumen bleiben außen vor. Wenn die Aufbewahrungsfrist endet und das System den Raum entfernt, sehen Prüfer weiterhin Zeiten und Konfiguration des Runs. Die aufgezeichnete Unterhaltung bleibt verborgen.

Personendatenexporte enthalten Dateinamen und Patches der Coding-Aufgaben aus den exportierten Unterhaltungen; deren JSON zählt zur vorab geprüften Größenbegrenzung. Das Ende einer Organisationsmitgliedschaft entfernt die persönlichen Coding-Verbindungen in derselben Transaktion. Ein erneuter Beitritt erfordert eine neue Verbindung und Zustimmung; die bisherige Freigabe lebt nicht wieder auf.

Personendatenexporte enthalten auch private Aufgabentafeln, Datensatzwerte, erhaltene Änderungshistorien und Spaltenschemata sowie die Zugriffsprüfungen ihrer Routinen mit der Einstellung jedes Tools. Diese JSON-Daten zählen zum Größenlimit der Exportvorprüfung. Gemeinsame Projekt-, Gruppen- und Organisationstabellen werden nicht allein deshalb exportiert, weil die Person darin eine Aufgabe erstellt hat.

Personendatenexporte zeigen Tool-Aufrufe so, wie eine Person ohne Zugriff auf die Konfiguration des Agents sie im Chat sieht: Ein Aufruf, den sein Agent verbirgt, fehlt, und ein `redacted`-Aufruf behält Name und Argumente ohne sein Ergebnis. Die Organisation erreicht den ganzen Aufruf weiterhin über das Run-Manifest, wenn sie ein Auskunftsersuchen beantwortet. Siehe [Verborgene Tool-Aufrufe](governance.md#hidden-tool-calls).

## Was standardmäßig das System verlässt { #nothing-leaves-by-default }

Ein frisches Deployment hält alles in seinem eigenen PostgreSQL und auf seiner
eigenen Platte oder dem Objektspeicher, mit dem es konfiguriert ist. Es sendet
keine Prompts, Konversationen oder Dokumente irgendwohin. Jeder Sprung nach außen
ist eine Zeile oder eine Einstellung, die jemand danach hinzufügt: ein
Model-Profil, das einen Provider benennt, eine Collection, die einen Parser oder
einen entfernten Embedding-Provider wählt (der dann die Dokument-Chunks erhält),
eine Suchmethode auf einem Spec, ein Logfire-Token, ein MCP-Server,
ein Kanal-Bot. Entfernen Sie die Zeile, und der Sprung ist weg.

Ein Bericht ist standardmäßig aktiv und enthält keine Inhalte: Die
[Deployment-Diagnose](#deployment-diagnostics) sendet Installationszustand, grobe
Nutzungszähler, Zähler fehlgeschlagener Runs, Jobs und Ingestionen nach
geschlossenen Kategorien und ein pseudonymes Aktivitätssignal an einen Kollektor.
Ein Deployment, das **gar keinen Kontakt nach außen** will, setzt
`DIAGNOSTICS_ENABLED=false`.

Ein Deployment, das **keine dritte Partei in der Kette** will, konfiguriert sich
entsprechend, und die Software macht mit:

| Thema | Die lokale Antwort |
| --- | --- |
| Das Chat-Model | Ein `ollama`- oder `litellm`-Profil — schlüssellos, auf einen Endpunkt gerichtet, den Sie selbst betreiben. Jeder der 28 Provider mit `base_url` nimmt auch ein Gateway von Ihnen |
| Dokumenten-Parsing | `pymupdf`, der Standard, läuft im Worker. LiteParse-OCR läuft ebenfalls im Worker oder an einem OCR-Server, den Sie als Dienstverbindung registrieren. LlamaParse ist eine Wahl je Collection und braucht einen Vault-Schlüssel; ohne einen wird nichts außer Haus geparst. Docling ist eine Wahl je Collection und schickt Dokumente an einen Docling Serve, den Sie als Dienstverbindung registriert haben, in Ihrem eigenen Netz |
| Embeddings | Ein Ollama, das Sie betreiben, oder ein OpenAI-kompatibles Gateway Ihrer Wahl, unter Knowledge → Integrations als Dienstverbindung registriert und je Collection als Provider `ollama` oder `openai_compatible` gewählt. Ein Ollama ist schlüssellos und der einzige Provider, den eine app-scoped Collection nutzen darf; ein Gateway kann außerhalb des Deployments liegen |
| Traces | Lassen Sie `LOGFIRE_TOKEN` ungesetzt und binden Sie kein `observability`-Token an einen Spec oder ein Environment. Runs halten die Trace-Id weiterhin lokal fest |
| Suche, Browsing, Memory, Tools | Binden Sie kein `search`-Secret, keine Capability `web_fetch` oder `browser_use`, keine MCP-Verbindung. Der Webbrowser kann bleiben, wenn jede Seite, die er öffnen darf, auf `allowed_domains` steht und seine Schritte an ein Modell gehen, das Sie selbst betreiben |
| E-Mail | Ihr eigenes SMTP-Relay |
| Sprache, Bilder und Video | Für Spracherkennung gar kein Provider: Diktat auf `off` oder `browser` lassen und Kanal-Bots ausschalten, denn ein selbst gehosteter Spracherkennungsserver lässt sich noch nicht benennen (ein geplanter Folgeschritt). Für Sprachausgabe und Video keine Capability `text_to_speech` oder `video_generation`. Für Bilder ein Profil bei einem Provider, den Sie betreiben, oder gar kein solches Profil |

Beim Diktieren mit iOS in der [iPhone-App](mobile.md) erkennt das Gerät die Sprache nach Möglichkeit lokal. Andernfalls kann iOS die Aufnahme mit Ihrer Erlaubnis an Apple senden. Der Text erreicht das Deployment, wenn Sie die Nachricht senden.

Embeddings eingeschlossen: Der Katalog nennt OpenRouter und OpenAI, die eine Collection
mit einem Vault-Schlüssel erreicht, und `ollama`, das eine Collection an einer
Dienstverbindung erreicht — einer Zeile, die einen Server benennt, den die Organisation
oder das Deployment betreibt. Eine Collection auf `ollama` schickt ihre Chunks und
Anfragen an keinen anderen Host und zahlt niemandem etwas. Ein Deployment, das Dokumente
auf eigener Hardware halten muss, legt dort jede Collection an.

Der eigene Provider `openai_compatible` erreicht ein Gateway ebenfalls über eine
Verbindung, und dieses Gateway kann außerhalb des Deployments liegen: Jeder Chunk und
jede Anfrage geht dorthin, wohin seine Adresse zeigt, mit einem Vault-Schlüssel der
Organisation, wenn die Verbindung einen hat. Der
[Datenschutzbericht](#verifying-one-deployment) führt die Verbindungen als **Service
connections** auf, mit einer Spalte **Vault key**, die sagt, ob jede einzelne ein
Credential sendet.

## Wer wofür verantwortlich ist { #who-is-responsible-for-what }

| Partei | Rolle | Was das hier bedeutet |
| --- | --- | --- |
| Die Organisation, die es betreibt (eine Stadt, ein Unternehmen) | **Verantwortlicher** | Entscheidet über Zwecke, Aufbewahrung, welche Provider ein Agent erreichen darf, und unterzeichnet die Verträge mit ihnen |
| Vstorm als Autor der Software | **Keines von beiden**, bei einem selbst gehosteten Deployment | Der Code läuft auf Ihrer Infrastruktur. Vstorm sieht Ihre Prompts, Konversationen und Dokumente nie. Solange der Standard-Kollektor verwendet wird, den Vstorm betreibt, erhält er die [Deployment-Diagnose](#deployment-diagnostics); mit `DIAGNOSTICS_ENABLED=false` oder einem eigenen Kollektor erhält er keine |
| Vstorm, wenn es das Deployment für Sie betreibt | **Auftragsverarbeiter** | Ein Auftragsverarbeitungsvertrag ist ein Vertrag zwischen uns, keine Einstellung. Er muss vor dem ersten veröffentlichten Agent existieren |
| Ein Model-, Embedding-, Parsing-, Such- oder Observability-Provider | **Unterauftragsverarbeiter**, per Konfiguration gewählt | Die Plattform hält fest, _welchen_ Provider und _welchen_ Endpunkt jeder Agent nutzt. Deren Standort, Aufbewahrung und Trainingsbedingungen sind ihre und werden je Deployment geprüft |

Die Plattform trainiert und finetunt nichts. Sie sendet Prompts, Dokumente und
Tool-Ergebnisse an die Provider, die ein Deployment konfiguriert, und speichert,
was zurückkommt. Ob ein Provider API-Verkehr zum Training verwendet, ist eine
Eigenschaft seines Kontos und seiner Bedingungen, und die Checkliste am Ende
verlangt die Erklärung, statt sie anzunehmen.

## Wo personenbezogene Daten liegen { #where-personal-data-lives }

Alles unten liegt im eigenen PostgreSQL des Deployments, auf seiner eigenen
Platte oder in einem Dienst, den das Deployment gewählt hat. Jede Tabelle, die
einer Organisation gehört, trägt eine `organization_id`; eine Kindzeile — eine
Nachricht, ein Anhang, eine Bewertung — ist über die Conversation oder den
Benutzer gescoped, an dem sie hängt, und der Lesezugriff geht über die Prüfung
des Elternteils.

### Die Datenbank { #the-database }

Die Gesamtgrenze wird im Savepoint der Änderung unter einer Organisationssperre vor dem Commit geprüft. Eine Überschreitung rollt den Datensatz und alle Kopien zurück, auch eine Importzeile; übrige Zeilen werden als abgelehnt gemeldet. Quittungswiederholungen, unveränderte Schreibvorgänge, Lesen und Löschen bleiben nach einer Absenkung möglich. Die Aufbewahrungsbereinigung gibt entfernte Bytes frei. Gespeicherte PostgreSQL-JSONB-Nutzdaten je Organisation über Datensätze, Historie, Quittungen und Outbox; Tabellen- und Index-Overhead zählt separat.

Der Onboarding-Fortschritt speichert in `organization_members` nur eine zulässige Schrittkennung und den Aktualisierungszeitpunkt neben dem erfassten Abschluss. Er enthält keine Formularentwürfe oder zusätzlichen persönlichen Felder. Personen mit bestehendem Zugriff auf die Mitgliederliste einer Organisation können dort den Fortschritt dieser Mitgliedschaften lesen. Vorhandene Profilinhalte dienen nicht zur Ableitung des Fortschritts.

`organization_members.last_active_at` hält fest, wann die Person zuletzt in dieser Organisation gehandelt hat: eine angemeldete Anfrage, ein Aufruf mit einem ihrer API-Schlüssel oder eine Nachricht über einen Kanal-Bot. Der Wert wird höchstens einmal pro Stunde aktualisiert und enthält nichts darüber, was sie getan hat. Er ist im Export personenbezogener Daten enthalten. Das Aufräumen liest ihn, um [ein Mitglied, das nicht mehr handelt, zur Prüfung](governance.md#housekeeping-members) vorzuschlagen; dieser Vorschlag und die Benachrichtigung dazu gehen nur an Personen mit `members:manage`, nie an das Mitglied. Nach einer eigenen, längeren Schwelle, die standardmäßig aus ist, können dieselben Personen [das Mitglied aus der Prüfung heraus entfernen](governance.md#housekeeping-members); niemand wird automatisch entfernt.

| Speicher | Hält | Personenbezogene Daten darin | Zweck |
| --- | --- | --- | --- |
| `users`, `sessions`, `organization_members` | Konten und Anmeldungen | E-Mail, Name, Avatar, gehashtes Passwort oder die Google-Konto-Id, Refresh-Token-Hash, IP-Adresse und User-Agent je Session; was die Person Agents über sich gesagt hat - Sprache der Konsole, Zeitzone, Rolle, woran sie arbeitet, Arbeitszeiten - und die ersten Nachrichten, die für ihren leeren Chat geschrieben wurden | Authentifizierung und Autorisierung; was jeder Agent über die Person erfährt; die Rolle und die Zeitzone, als Ortszeit der Person, auf der Karte, die andere Mitglieder ihrer Organisation öffnen (`GET /people/{user_id}`) |
| `oidc_usernames` | Die Benutzernamen des Identitätsanbieters, erfasst, solange `MATRIX_OIDC_HOMESERVERS` gesetzt ist, und behalten, nachdem es geleert wurde | Jeder `preferred_username`, den eine OIDC-Anmeldung trug, unverändert, und das Konto, das er bezeichnet. Ein Name, den zwei Konten vorlegten oder den sein Inhaber nicht mehr verwendet, behält seine Zeile ohne Konto; das Löschen des Kontos lässt den Namen ebenso zurück, damit er nie das Matrix-Konto eines anderen verknüpft. Der Export personenbezogener Daten enthält den Namen, den das Konto hält | Einen Matrix-Absender ohne `link` mit seinem Konto verknüpfen ([Matrix](channels.md#matrix)) |
| `browser_sign_ins` | Gespeicherte Anmeldungen einer Person bei Websites, für den Webbrowser | Die Website, die Organisation, wann sie zuletzt genutzt wurde, und die Sitzung selbst (Cookies und der `localStorage` der Website), über den Vault im eigenen Bereich der Person versiegelt | Ein späterer Durchlauf in ihrem Namen beginnt bereits angemeldet. Der Export personenbezogener Daten nennt die Websites, nie die Sitzung |
| `user_statuses` | Fokus oder Abwesend, das eine Person in der Konsole gesetzt hat | Pro Person und Organisation: der Status, wann er endet, und die Textzeile, die sie dazu geschrieben hat, bis zu 100 Zeichen. Kolleginnen und Kollegen in dieser Organisation sehen ihn, bis er endet. Ein beendeter Status bleibt, bis der nächste ihn ersetzt oder das Konto oder die Organisation gelöscht wird | Kolleginnen und Kollegen zeigen, wann sie nicht stören sollen |
| `coding_accounts` | Persönliche Claude-Code/Codex-Verbindungen | Organisation, Eigentümer, Kontobezeichnung, Zustimmungsrevision und im Benutzerbereich versiegelter API-Schlüssel oder ChatGPT-Tokenpaar | Metadatenexport nur für Eigentümer; eigener Container pro Aufgabe; Trennen entfernt die Plattformfreigabe, nicht die Anbieterfreigabe |
| `conversations`, `messages`, `tool_calls` | Jeder Chat auf jeder Oberfläche | Der Text, den Menschen geschrieben haben, die Antworten und das Reasoning des Models, Tool-Argumente und -Ergebnisse, welche MCP-Verbindung einen Aufruf bediente - die der Organisation oder die eigene der Person - und eine fortlaufende Zusammenfassung langer Threads | Die Kernfunktion des Produkts; die Historie, zu der ein Mensch zurückkehrt |
| `content_reports`, `member_blocks` | [Gemeldete Nachrichten](governance.md#reported-messages) und die Blockierungen, die Mitglieder setzen | Die meldende Person, der gemeldete Verfasser oder Agent, der Grund, die Notiz der meldenden Person, die ersten 500 Zeichen der Nachricht (auch nach dem Entfernen behalten), wer wann entschieden hat; bei einer Blockierung, wer wen blockiert hat. Das Löschen eines der beiden Konten löscht die Blockierung. Das Löschen der meldenden Person löscht ihre Meldungen | Moderation dessen, was Mitglieder und Agents schreiben |
| `coding_task_changes` | Eine Aufgabe des Coding-Agenten bei `edit` in einer Unterhaltung | Geänderte Dateien, Anzeige-Patch und verlustfreie Base64-Kopie des begrenzten Patches (bis 256 KiB vor der Kodierung), Datei-Fingerprints, ursprüngliche Workspace-Referenz, Snapshot-Isolation, Reservierung des Rücknahme-Jobs, Versuchsbeginn, Konfliktpfade und Erfolgszeitpunkt | Aufgaben-Diff und sichere Rücknahme; Lesen mit Unterhaltungszugriff, Rücknahme mit aktuellem Bearbeitungszugriff |
| `voice_calls` | Jede Verbindung eines [Sprachanrufs](voice.md) | Die Benutzer-ID des Anrufers (keine bei einem Besucher), der Agent, der Run, die Conversation und das Embed, zu denen er gehörte, Provider und Modell, die Anruf-ID des Providers, die ID des Vault-Schlüssels, mit dem er gehalten wurde, der Worker, der ihn hält, sein Heartbeat, die Zeiten von Beginn, Ende und Auflegen, seine Kosten, Sekunden und die Zahl der Guardrail-Treffer. **Kein Audio und kein Transkript** - die Worte des Anrufs sind gewöhnliche Zeilen in `messages`, jede mit einer `turn_id` markiert und, wenn der Anrufer dazwischengesprochen hat, mit `interrupted` | Einen Anruf auflegen, dessen Prozess gestorben ist, und die monatlichen Anrufminuten der Organisation zählen |
| `chat_files` | Anhänge an einer Nachricht | Dateiname, Typ, Größe, der extrahierte Text (`parsed_content`) und der Pfad der Bytes auf der Platte | Antworten über eine Datei |
| `generated_media` | Eine Zeile je Bild, Sprachclip oder Video, das ein Agent erzeugt hat | Die Organisation, die Conversation, in der es entstand, sofern der Run eine hatte, Dateiname, Speicherpfad und Größe - **nicht der Inhalt**, der eine Datei unter `MEDIA_DIR` ist | Die erzeugten Medien jeder Organisation gegen ihr Kontingent zählen und sie mit ihrer Conversation oder nach ihrer Aufbewahrungsfrist löschen |
| `context_files` | Dauerhaftes Wissen, das ein Builder für Agents geschrieben hat | Was der Autor dort hineingeschrieben hat — und es erreicht den Prompt wörtlich. Siehe [Kontextdateien](context.md) | Anweisungen und Fakten, die ein Agent immer kennen soll |
| `virtual_table_records`, `virtual_table_record_history`, `virtual_table_receipts`, `virtual_table_outbox` | Die Zeilen einer [Virtual Table](virtual-tables.md) und die Spur jeder Änderung daran | Was die Organisation in ihre Zellen geschrieben hat, darunter möglicherweise personenbezogene Daten. Die aktuellen Werte (Records); der ganze Datensatz bei Create und Delete, bei einem Update nur die geänderten Zellen (History); der ganze Datensatz, wie ihn ein Schreibzugriff mit Schlüssel zurückgab, oder ein Batch-Ergebnis mit Ablehnungsdetails (Receipts); die ids und die external id jedes erstellten Datensatzes (Outbox, keine Werte). Ein Löschen des Datensatzes entfernt nur die aktuelle Zeile: History und Receipts behalten die Werte, bis der tägliche Aufbewahrungs-Sweep sie entfernt: Receipts nach 24 Stunden, zugestellte Outbox-Zeilen nach 3 Tagen und die History nach 365 Tagen, alles Einstellungen des Deployments. Das Löschen eines Kontos entfernt seine Receipts und löscht es als Akteur in der History; das Entfernen einer Gruppe, eines Projekts oder eines Kontos löscht die Tabelle seines Task-Boards mit ihren Datensatz- und Batch-Receipts. Das Upgrade löscht ältere Batch-Ergebnisse ohne rekonstruierbare Tabellenzuordnung und behält die Schlüssel bis zum Ablauf, um wiederholte Schreibzugriffe zu verhindern (siehe [Sichere Wiederholungen](virtual-tables.md#safe-retries)); das Löschen der Organisation entfernt alle vier | Typisierte Datensätze für Agents und Workflows, sichere Wiederholungen eines Schreibzugriffs und die Übergabe eines erstellten Datensatzes |
| `record_comments` | Kommentare zu einem [Tabellendatensatz](virtual-tables.md#comments) und Antworten darauf | Das Markdown, das die schreibende Person eingegeben hat und das personenbezogene Daten enthalten kann; das Mitglied, in dessen Namen der Kommentar entstand, und wer oder was ihn geschrieben hat, mit Namen; die Namen der erwähnten Mitglieder. Lesbar für alle, die die Tabelle sehen dürfen. Kommentare verschwinden mit ihrem Datensatz, ihrer Tabelle und ihrer Organisation. Das Löschen eines Kontos behält, was es geschrieben hat, nennt aber ein ehemaliges Mitglied als Verfasser, wie bei Datensätzen und ihrer Historie, und entfernt es aus den Erwähnungen von Kommentaren; ein in den Text getippter Name bleibt | Einen Datensatz dort besprechen, wo seine Leser arbeiten |
| `virtual_table_triggers`, `virtual_table_trigger_revisions`, `table_trigger_admissions` | Die [Trigger](virtual-tables.md#triggers) einer Tabelle, jede Konfiguration, die sie hatten, und was jeder über einen angelegten Datensatz entschieden hat | Das Mitglied, als das ein Trigger läuft; seine Filterwerte und Zuordnungsschlüssel, die personenbezogene Daten enthalten können, wenn ein Builder welche eingetragen hat (ein Filter auf eine E-Mail-Adresse). Eine Entscheidung enthält einen Status, einen groben Grund und den gestarteten Run, nie die Werte des Datensatzes. Keine Aufbewahrungsklasse räumt sie auf: Sie gehen mit ihrer Tabelle und ihrem Trigger, und das Löschen eines Kontos entfernt es als Mitglied, danach startet der Trigger nichts mehr | Einen Workflow ausführen, wenn ein Datensatz hinzukommt |
| `artifacts`, `artifact_versions` und ihre Dateien | Seiten, die Agents veröffentlicht haben — Berichte, Dashboards | Was auch immer die Seite zeigt, die der Run aus dem gebaut hat, was er lesen konnte — oder, bei einer an Tabellendaten gebundenen Seite, ihre Seitenabfragen (Tabelle, Filter, Sortierung, Limit und Spalten, jeweils zu IDs aufgelöst), während die Datensätze selbst beim Ansehen mit dem Zugriff des Besitzers der Seite gelesen und nie in der Seite gespeichert werden; je Version, wer sie veröffentlicht hat, und die Einwilligung des Besitzers, ihre Daten zu teilen (ein Fingerabdruck der Abfragen, die Mitgliedschaft des Besitzers und wann), und die Einwilligung der Seite für öffentliche Daten (wer sie bestätigt hat, die Mitgliedschaft des Besitzers, wann); die Zeile der Organisation hält den Schalter `public_live_data`; der Besitzer, der Run, der jede Version geschrieben hat, und, wenn einer aktiv ist, der Schlüssel des öffentlichen Links, seine Einstellungen (ein Passwort als bcrypt-Hash) und wie oft er geöffnet wurde — eine Zahl und ein Zeitpunkt, nichts über die Besucher. Siehe [Apps](artifacts.md) | Ein Ergebnis unter einem stabilen Link teilen |
| `datasets`, `dataset_cases` | Testfälle für Evals | Fragen und Antworten, die aus Conversations kopiert wurden, als jemand „Zum Dataset hinzufügen“ wählte, der Kommentar zu einer negativ bewerteten Antwort als Notiz des Falls, und was eine importierte Datei enthielt. Zugangsdaten werden geschwärzt, bevor ein Fall gespeichert wird. Jeder Fall hält außerdem fest, wessen Worte er enthält - wer gefragt hat, wer jeden früheren Zug geschrieben hat, wessen Kommentar seine Notiz ist -, was nie angezeigt oder exportiert wird und die Conversation überdauert. Das Löschen der Person, die gefragt hat, anonymisiert den Fall in jeder Version, die ihn enthält; das Löschen jeder anderen Person, deren Zug oder Kommentar er behalten hat, ersetzt diesen Zug und die Antwort des Agents darauf und leert diese Notiz. Siehe [Datasets](datasets.md#personal-data) | Prüfen, ob ein Agent besser geworden ist |
| `spec_proposal_hunks`, `skill_proposals`, `context_proposals`, `authoring_requests` | Die vom Authoring-Assistenten vorgeschlagenen Änderungen und seine Berichte | Zitate, je bis zu 600 Zeichen, aus den Runs, die er gelesen hat: was Menschen gefragt haben, was der Agent geantwortet hat, und die Kommentare zu einer Bewertung. Das Löschen einer Person entfernt die Zitate ihrer Runs und die Zitate ihrer Kommentare zu Runs anderer Personen. Siehe [Authoring-Assistent](authoring.md#every-quote-is-checked) | Zeigen, warum der Assistent eine Änderung vorgeschlagen hat |
| `skill_improvement_runs` | Eine Sitzung, die einen geteilten Skill verbessert | Wenn das Improve eines Agenten den Skill übergeben hat, was es gefunden hat: die Probleme und Zitate aus den Runs, die es gelesen hat. Das Löschen einer Person entfernt alle übergebenen Zitate einer Sitzung, wenn sie auf einen Run dieser Person verweisen | Das Improve eines Skills mit dem beginnen, was das Improve eines Agenten gefunden hat |
| `improvement_search_variants` | Varianten der Anweisungen eines Agenten oder des Inhalts eines Skills, die eine Improve-Suche ausprobiert hat | Die Anweisungen jeder Variante und ihre Begründung, von einem Modell aus den Trainingsfragen und Referenzantworten des Datasets geschrieben, sodass sie wiederholen können, was ein Fall enthält, sowie ihr Score. Das Löschen einer Person, deren Worte in diesem Dataset stehen, leert den Text jeder Variante jeder Sitzung darauf und behält die Scores. Es leert außerdem die Änderungen, die der Gewinner einer Suche zu **Änderungen** gebracht hat, und den Text, den seine Prüfung ausgeführt hat, und behält die Stelle jeder Änderung sowie die Scores und das Urteil der Prüfung; eine noch offene Sitzung dieser Suche wird veraltet. Bei der Suche für einen Agenten wird generierter Text auch aus den Undo-Kopien akzeptierter Änderungen entfernt, und ein offener Änderungsstapel wird geschlossen, damit gelöschte Änderungen weder angenommen noch rückgängig gemacht werden können. Text, den jemand bereits in den Draft eines Agenten, einen Skill oder eine Version übernommen hat, gehört dorthin und bleibt | Den Text wählen, den eine Improve-Suche zu **Änderungen** bringt |
| `improvement_iterations` | Ein Versuch einer Improve-Sitzung | Was die Person, die den Versuch angefordert hat, seinem Helfer mitgegeben hat (`note`). Das Löschen einer Person leert die Notizen der Sitzungen, die sie gestartet oder zuletzt fortgesetzt hat | Dem Helfer sagen, was er als Nächstes versuchen soll |
| `rag_model_calls` | RAG-Modellanfragen und Antworten bis zu 16 MiB pro Austausch | Dokumenttext, Bilder, Suchanfragen, Prompts, Vektoren, Ergebnisse und Modellnutzung. Es gilt die Aufbewahrungsfrist für Läufe. Das Löschen eines verknüpften Laufs oder Quelldokuments entfernt die zugehörigen Aufrufe. | Modellaufrufe und Fehler prüfen. Die Liste enthält keine Nutzdaten. Beim Öffnen prüft das System die Organisation, `runs:view` und den Zugriff auf die zugehörige Wissensdatenbank. |
| `knowledge_searches`, `knowledge_gap_topics`, `knowledge_gap_members` | Jede Wissenssuche, die ein Agent in einem Run gemacht hat, und die zu Themen gruppierten Fehltreffer | Die Anfrage, die der Agent aus der Frage einer Person formuliert hat, die durchsuchten Wissensdatenbanken und wie nah die nächste Passage war. Eine Suche, Treffer oder Fehltreffer, wird so lange aufbewahrt wie ihr Run, also erreicht sie die Klasse der Runs in der [Aufbewahrung](governance.md#retention). Ein Thema kopiert keine Frage: Es hält einen Vektordurchschnitt seiner Fragen und liest alles andere aus den Suchen. Sein einziger Text ist der Entwurf, den ein Modell oder ein Mensch dafür geschrieben hat; er wird auf personenbezogene Daten und auf aus den Fragen wiederholte Nummern geprüft, bevor er der Wissensdatenbank hinzugefügt werden kann, und das Thema hält fest, wer ihn mit welchem Dokument hinzugefügt hat. Ein aus einem Thema hinzugefügtes Dokument bleibt in der Wissensdatenbank, wenn eine Person gelöscht wird, deren Frage es geprägt hat, weil ein Mensch bestätigt hat, was es sagt. Siehe [Wissenslücken](knowledge-gaps.md#personal-data) | Zeigen, welche Fragen die Wissensbasis nicht beantworten konnte |
| `knowledge_gap_classifications` | Jede Antwort, die ein Modell auf Wissenslücken gelesen hat, mit ihrem Urteil | Welche Antwort, für welche Wissensbasis, das Urteil, die Begründung des Klassifizierers in einem Satz und sein Run. Sie geht mit der Conversation der Antwort; die Begründung wird gelöscht, wenn die fragende Person gelöscht wird, es sei denn, der Run der Antwort ist nicht mehr da. Eine aus einer Antwort als Lücke gelesene Frage ist eine Zeile von `knowledge_searches` mit der Frage der Person. Siehe [Wissenslücken](knowledge-gaps.md#answers-and-comments) | Nicht zweimal dafür zahlen, dieselbe Antwort zu lesen |
| `knowledge_gap_eval_classifications` | Jede fehlgeschlagene Eval-Antwort, die eine Verbesserungssitzung ein Modell auf Wissenslücken lesen ließ, mit ihrem Urteil | Welcher Antwort-Run, für welche Wissensbasis, das Urteil, die Ein-Satz-Begründung des Klassifizierers und sein Run. Sie geht mit dem Run der Antwort und wenn die Kopien des Falls in Eval-Ergebnissen gelöscht werden. Eine aus einer solchen Antwort als Lücke gelesene Frage ist eine Zeile von `knowledge_searches` mit der Frage des Falls, die mit ihnen geht. Siehe [Wissenslücken](knowledge-gaps.md#answers-and-comments) | Nicht zweimal für das Lesen derselben Antwort zahlen |
| `resource_last_uses`, `usage_aggregations` | Wann jeder Agent, jeder Skill, jede Wissensbasis, jede MCP-Verbindung, jeder Kanal-Bot, jede Routine und jede Beobachtung zuletzt genutzt wurde, und bis wann das aktuell ist | Die Zeit der letzten Nutzung und das Mitglied, das sie ausgelöst hat (`last_used_by_user_id`), nichts von dem, was gesagt oder getan wurde. Täglich kopiert aus Runs, Wissenssuchen, Tool-Aufrufen, Chat-Sitzungen, Lesevorgängen von Unterhaltungen und entschiedenen Funden, denen Test-, Eval- und Improve-Runs nie etwas hinzufügen; es bleibt, nachdem die Aufbewahrung von Runs und Unterhaltungen diese Zeilen gelöscht hat. Eine Suche über die Such-API oder einen Wissenssuche-Schritt eines Workflows wird stattdessen sofort geschrieben; eine solche Suche in einem Workflow-Run, den ein externer Auslöser gestartet hat, nennt niemanden. Die ID des Mitglieds wird geleert, wenn sein Konto gelöscht wird, was die Löschung tut; die Nutzung eines Kanal-Bots nennt niemanden. Ein Aufruf einer eigenen MCP-Verbindung eines Mitglieds wird unter der Organisation gespeichert, in der er erfolgte, und `usage_aggregations` hält fest, seit wann solche Aufrufe erfasst werden. Eine Zeile geht mit ihrer Ressource | „Seit N Tagen ungenutzt“ beim Aufräumen |
| `housekeeping_findings`, `housekeeping_keeps`, `housekeeping_snoozes`, `housekeeping_mutes` | Vorschläge des [Aufräumens](governance.md#housekeeping), die Entscheidungen „Behalten“, die sie beantworten, und das persönliche „Später erinnern“ und „Nie“ | Ein Vorschlag nennt seine Ressource und die Zahlen dahinter sowie den Eigentümer einer persönlichen Ressource wie einer Beobachtung oder seiner eigenen MCP-Verbindung. „Behalten“ hält fest, wer entschieden und wer widerrufen hat, einen Grund und eine optionale Freitextnotiz; ein Zurückstellen oder „Nie“ hält fest, wessen Ansicht es ausblendet. Das Löschen einer Person leert die Notizen ihrer „Behalten“-Entscheidungen und behält die Entscheidung; das Löschen ihres Kontos leert sie als Entscheidende oder Widerrufende und entfernt ihre Zurückstellungen, ihre „Nie“-Entscheidungen und die Vorschläge zu ihren persönlichen Ressourcen. Der Audit-Eintrag zu „Behalten“ lässt die Notiz weg. Zeilen gehen mit ihrer Organisation | Vorschläge zum Archivieren oder Löschen und eine gemeinsame Antwort darauf |
| `housekeeping_planned_actions` | [Automatische Pausen](governance.md#housekeeping-auto-pause), vor denen das Aufräumen gewarnt hat, die es gemacht oder abgesagt hat | Die Routine oder Wissensbasis, wann die Warnung ausging, der geplante Tag, wann pausiert wurde und warum eine geplante Pause unterblieb, bei einer Wissensbasis die pausierten Quellen. Niemand wird genannt; die Warnung selbst ist eine Benachrichtigung. Die Zeilen gehen mit ihrer Organisation | Pausieren, was niemand nutzt, nach einer Woche Vorwarnung |
| `housekeeping_read_days` | Die Tage, an denen jemand die Ausgabe einer Routine oder einer Beobachtung gelesen oder eine Wissensbasis durchsucht hat | Nur die Ressource und der Tag - nicht, wer gelesen hat, und nichts vom Gelesenen. Das tägliche Kopieren der Nutzungen hält jeden Tag aus gelesenen Unterhaltungen, entschiedenen Funden und Wissenssuchen fest, eine Suche außerhalb eines Laufs hält ihren Tag sofort fest, und der nächtliche Aufräumlauf ergänzt den Tag der letzten Nutzung. Er behält 90 Tage und entfernt die Tage einer Ressource, die es nicht mehr gibt. Zeilen gehen mit ihrer Organisation | Die Aufräumvorschläge „Läuft öfter, als es gelesen wird“ und „Öfter synchronisiert als durchsucht“ |
| `run_skill_uses` | Welche Skills jeder Run verwendet hat und durch welchen Agent | Kein Text: die IDs des Runs, des Agents, des Skills und der Skill-Version und wie der Skill verwendet wurde (geöffnet, Dateien gelesen, ein Pfad in seinem Workspace-Ordner genannt). Es verschwindet mit seinem Run, daher erreicht es die Run-Klasse der [Aufbewahrung](governance.md#retention). Siehe [Skills](skills.md#which-skills-an-answer-used) | Zeigen, welche Agents einen Skill verwenden, und die Belege eines Skills lesen |
| `case_scores` | Was die Bewertung über die Antwort eines Runs auf einen Fall ergeben hat | Eine Kopie der bewerteten Antwort, bis zu 8.000 Zeichen; die Begründungen des Bewerters und die Zitate, die er in der Antwort nicht finden konnte; die Prüfentscheidung und die Notiz einer Person und wer sie abgegeben hat. Die Entscheidungen, die eine Person abgegeben hat, und die aus ihren Runs aufbewahrten Antworten sind in ihrem Export enthalten (`GET /me/data/export`); das Löschen der Person entfernt diese Antworten, mit den Begründungen und Zitaten, die sie wiederholen können. Die Antwort an einen Besucher auf einer Oberfläche, die die Person veröffentlicht hat, gehört nicht ihr und wird weder an sie exportiert noch mit ihr gelöscht. Zugangsdaten werden geschwärzt, bevor ein Score gespeichert wird, und die Antwort sieht nur, wer den Agent sehen darf, der sie gab. Siehe [Datasets](datasets.md#personal-data) | Entscheiden, ob die Antwort eines Agents bestanden hat |
| `eval_runs`, `eval_run_arms`, `eval_run_cases` | Was ein Agent auf jeden Fall eines Eval-Runs geantwortet hat | Die Antwort und die Argumente jedes Aufrufs, den er gemacht hat - also das, was der Fall gefragt hat, und bei einem aus einer Aufzeichnung beantworteten Fall das, was die Conversation zurückgegeben hat, aus der er stammt; der Spec eines Drafts, den ein Run eingefroren hat. Gelöscht mit seinem Run, und ein Run mit seinem Agent oder Dataset. Das Löschen der Person, von der ein Fall stammt oder deren Zug er enthielt, entfernt die dafür aufgezeichneten Antworten und Aufrufe, kürzt die Manifeste der Runs des Agents und des Bewerters auf das, was der Spec festgelegt hat, und entfernt die Argumente der Aufrufe, die diese Runs zurückgehalten haben; die Runs selbst bleiben. Siehe [Eval-Runs](evals.md#what-a-run-keeps) | Versionen eines Agents vergleichen |
| `case_generations`, `case_proposals` | Entwürfe des Fallgenerators, die auf eine Entscheidung warten | Umformulierungen von Fragen, die Menschen einem Agent gestellt haben, Abschnitte seiner Dokumente und die Verweise darauf. Zugangsdaten werden geschwärzt, bevor ein Entwurf gespeichert wird. Eine Entscheidung löscht den Entwurf. Siehe [Datasets](datasets.md#generating-cases) | Testfälle vorschlagen, die ein Mensch annimmt oder verwirft |
| `case_key_drafts` | Schlüssel, die der Schlüssel-Extraktor aus der Referenzantwort eines Falls aufgelistet hat und die auf eine Person warten | Bezeichnungen und Werte, aus der Referenzantwort kopiert, und der Run, der sie aufgelistet hat. Gelöscht, sobald sie verwendet oder verworfen werden, ersetzt durch den nächsten Entwurf des Falls, gelöscht mit ihrem Dataset und gelöscht, wenn ihr Fall anonymisiert wird. Einen Entwurf, um den sich niemand kümmert, löscht der tägliche Job `expire-case-key-drafts` 7 Tage nach der Anforderung. Wie auch immer der Entwurf verschwindet, der Run des Extraktors vergisst die Referenzantwort und behält nur seine Kosten. Siehe [Datasets](datasets.md#checks) | Die Schlüssel-Prüfung eines Falls füllen |
| `key_coverage_reports` | Welche Schlüssel eines Datasets keine Quelle eines Agenten enthält, ein Bericht je Agent und Dataset | Bezeichnungen der Schlüssel, ein Urteil für jeden, die Namen der Quellen, die ihn enthalten, ein Satz zur Begründung, der eine Quelle zitieren kann, und der Run, der geurteilt hat. Nie der Wert eines Schlüssels. Ersetzt durch den nächsten Bericht des Paars und gelöscht mit dem Agenten, seiner Version oder dem Dataset. Siehe [Datasets](datasets.md#key-coverage) | Zeigen, welche Fakten ein Agent nicht finden kann |
| `artifacts`, `artifact_versions` und ihre Dateien | Seiten, die Agents veröffentlicht haben — Berichte, Dashboards | Was auch immer die Seite zeigt, die der Run aus dem gebaut hat, was er lesen konnte; der Besitzer, der Run, der jede Version geschrieben hat, und, wenn einer aktiv ist, der Schlüssel des öffentlichen Links, seine Einstellungen (ein Passwort als bcrypt-Hash) und wie oft er geöffnet wurde — eine Zahl und ein Zeitpunkt, nichts über die Besucher. Siehe [Apps](artifacts.md) | Ein Ergebnis unter einem stabilen Link teilen |
| `agent_memory_files` | Notizen, die ein Agent über eine Person oder einen Gruppenchat geschrieben hat | Was der Agent für merkenswert hielt, geschlüsselt auf `person:<user_id>` oder einen Chatraum | Kontinuität zwischen Conversations |
| `memory_claims`, `memory_scope_state` | Fakten, Vorlieben und Entscheidungen, die ein Agent festgehalten hat, und die Verwaltung jedes Speicherbereichs | Die Aussage und ihr Thema, wer sie gemacht hat, der Run und die Conversation, aus denen sie stammt, und bei einer Entscheidung die Lage, die Wahl und ihre Folgen - geschlüsselt auf `person:<user_id>`, einen Chatraum, ein Projekt oder die Organisation. `memory_scope_state` hält nur die Revision eines Bereichs und wann er zuletzt konsolidiert wurde | Kontinuität zwischen Conversations |
| `memory_objects`, `memory_claim_revisions`, `memory_claim_evidence`, `shared_memory_notes` | Geschäftsobjekte, datierter Verlauf und ausdrücklich geteilte Notizen | Objektnamen und Identitäten, Änderungen von Status und Gültigkeit, bis zu 300 Zeichen einer nachgewiesenen Benutzernachricht sowie geprüfte Notizkopien. Beim Löschen der Nachricht oder des Claims wird der Beleg gelöscht. Beim Löschen der persönlichen Notiz entfallen ihre geteilten Kopien | Nachvollziehbares Gedächtnis für Personen, Gruppen und Organisationen |
| `memory_mail_sources`, `memory_mail_events` | Belege verifizierter Workflow-Zustellungen | Zustellverweis, Quellberechtigung, angenommener Auszug und Zeitpunkt. Neue Gmail-Beobachtungen setzen einen aktiven Postfachzugriff voraus. Für gespeicherte Auszüge und Fakten gelten die Berechtigungen sowie die Aufbewahrungs- und Löschregeln des Gedächtnisses. Entfernen des Workflow-Auslösers löscht abhängige Belege und bewahrt unabhängige Freigaben. | Terminverlauf und Änderungen im Posteingang |
| `personal_context_cache` | Privater, wiederherstellbarer Arbeitsindex je Mitgliedschaft | Quellenzitate, begrenzte Zusammenfassungen, Löschmarkierungen und ein Auswertungsfingerabdruck; erneute Zugriffsprüfung vor Nutzung und Export. Speicherlöschung entfernt die Zeilen, Mitgliedschaftslöschung wirkt kaskadierend. Modellmanifeste behalten ihre Lösch- und Aufbewahrungsverträge | Inkrementelle Unterstützung ohne erneutes Lesen unveränderter Historie |
| `rag_documents`, `knowledge_bases` und eine Vektortabelle je Collection | Hochgeladene und synchronisierte Dokumente, ihre Chunks und Embeddings | Der Dokumenttext und seine Vektoren, der ursprüngliche Pfad der Datei in der Quelle | Retrieval |
| `rag_image_descriptions` | Was das Bildbeschreibungsmodell über jedes Bild eines Dokuments gesagt hat, behalten, sobald die Antwort da ist | Der Beschreibungstext, der SHA-256 des Bildes, das Modell und ein Hash von Prompt und Einstellungen; keine Bildbytes. Gelöscht mit Dokument, Wissensbasis oder Organisation | Ein erneuter Versuch oder eine Neuindizierung desselben Dokuments bezahlt dieselben Bilder nicht noch einmal |
| `rag_document_pictures` und ihre Dateien | Die Bilder, deren Beschreibungen indiziert wurden, gespeichert, damit ein Agent sie öffnen kann | Die Bytes des Bildes, wie es im Dokument steht, sein SHA-256, Medientyp und Seite. Gelöscht mit Dokument, Wissensbasis oder Organisation | Das Werkzeug `view_picture` eines Agenten zeigt dem Modell und dem Chat das Bild, das ein Suchtreffer beschreibt; die gezeigte Kopie liegt bei den erzeugten Medien dieses Gesprächs und wird mit dem Gespräch gelöscht, nicht mit dem Dokument |
| `agent_runs`, `tool_approvals`, `run_manifests` | Was jeder Run gekostet und getan hat | Der System-Prompt und die letzte an das Model übergebene Anfrage, Tool-Argumente, die auf Freigabe warten, die entscheidende Person und ihre Notiz. Neben den Argumenten hält `tool_approvals.context` die Namen, für die die IDs eines geparkten Aufrufs stehen - den Namen einer Ansicht und einer Tabelle, nie den Inhalt eines Datensatzes -, aufgelöst als die Person des Runs, als der Aufruf geparkt wurde. Er bleibt bei der Freigabe-Zeile, auch nachdem die Ansicht oder Tabelle umbenannt wurde oder verschwunden ist, und wird von jedem gelesen, der über Freigaben entscheiden darf, unabhängig von seinem eigenen Zugriff auf diese Tabelle. Das Manifest eines Speicherpflege-Runs hält außerdem bis zu 8.000 Zeichen der gelesenen Conversation und die daraus gezogenen Fakten, das eines Tagesbriefings die gelesenen Notizen und Anfragen der Person; das Löschen des Gedächtnisses der Person kürzt beide auf das, was die Spec festgelegt hat Ein Routine-Run, der mit einer Antwort endet, speichert außerdem `answer_fingerprint`, einen SHA-256-Hash dieser Antwort und nie ihren Text; er geht mit dem Run, die Run-Aufbewahrung entfernt ihn also. | Budgets, Freigaben, Run-Historie |
| `routine_deliveries` | Dauerhafte [Übergaben fortgesetzter Routinen](governance.md#resumed-routine-answers) | Fertiger Antworttext, besitzende Person, Organisation, Quelllauf und Routine, Ziel und Zustellstatus. Im begrenzten persönlichen Datenexport enthalten; mit Person oder Quelllauf gelöscht und damit der Laufaufbewahrung unterworfen | Konsolenzustellung ohne erneuten Modellaufruf oder doppelte Nachricht wiederholen |
| `routine_device_waits` | Wartende lokale Routine-Aktivierungen | IDs von Person, Organisation, Routine und Gerät, Aufgaben-Fingerabdruck, unverbrauchter Ereigniskontext, Status und begrenzter Fehlerzähler. Begrenzter Export der besitzenden Person; Kontext nach Start oder Stornierung sofort gelöscht; abgeschlossene Zeilen folgen der Laufaufbewahrung; Löschung von Person, Organisation oder Routine kaskadiert | Auf genau den bestätigten Computer warten, ohne Modellaufrufe oder gestartete Arbeit zu wiederholen |
| `workflow_runs`, `node_runs`, `node_attempts`, `workflow_events`, `dispatch_outbox`, `resource_refs` | Jeder Run eines Workflows, die Versuche jedes Knotens und der Ereignisstrom des Runs | Das Konto, in dessen Namen der Run handelt, und bei einem Run, der aus der [Aktion einer Seite](artifacts.md#actions) gestartet wurde, die Seite und ihre Versionsnummer; das Ergebnis jedes Versuchs, das enthält, was der Knoten aus den ihm übergebenen Daten erzeugt hat; Code und Meldung eines Fehlers; die Datei- und Tabellenverweise, die ein Graph gebunden hat. Während ein Schritt mit Python mit Aktionen wartet, speichert sein Knotenlauf den Interpreterzustand mit den Skriptvariablen. Diese können personenbezogene Daten enthalten. Eine Zeile des [schnellen Logs](workflows.md#quick-log) eines Schritts in `workflow_log_entries` kann dessen Ausgabe und Eingabe enthalten: Ein neuer schneller Log schreibt standardmäßig die Ausgabe. Workflow-Historie, Logzeilen und Dateien folgen `run_retention_days`. Die Bereinigung behält Quellen aktiver Wiederholungen, noch benötigte aufgerufene Läufe und Dateierzeuger mit Verweisen aus behaltenen Läufen. Bei Workflows mit Python mit Aktionen behält die Bereinigung auch den ursprünglichen Lauf samt Ausgaben und Dateien, solange ein nicht erfolgreicher Wiederholungslauf aufbewahrt wird. So kann eine Wiederholung frühere Aktionsergebnisse prüfen, bevor sie erneut schreibt. Ein weiterer Versuch kann die Aufbewahrung verlängern. Explizites Löschen eines Workflows kann seine Historie weiterhin entfernen. | Einen Workflow über Neustarts hinweg zu Ende führen und seine Historie zeigen |
| `workflow_approvals` | Die Anfragen, die die [`human.approval`](reference/workflow-nodes.md#human-approval)-Schritte eines Workflows gestellt haben | Titel und Details des Schritts, der daran gebundene Vorschlag und der freigegebene Endtext (Inhalt, im Klartext), die IDs der benannten Freigebenden, die entscheidende Person und ihre Notiz sowie wie stark die Person den Vorschlag geändert hat (`edit_ratio`, eine Zahl zwischen 0 und 1, nie Text). Wird mit dem Run gelöscht | Einer Person ermöglichen, freizugeben, abzulehnen oder zu ändern, was ein Workflow gleich tun wird |
| `workflow_files` | Die Dateien, die die Schritte eines Workflow-Runs gespeichert haben - Downloads, geschriebene Dateien, gerenderte Seiten, umgewandelte Bilder, die Ausgabe eines Skripts und die Anhänge einer Gmail- oder Outlook-Nachricht, die den Run gestartet hat | Was die Datei enthält, was personenbezogene Daten sein können, und ihr Name. Die Bytes liegen unter `MEDIA_DIR` oder im Objektspeicher. Workflow-Historie und Dateien folgen `run_retention_days`. Die Bereinigung behält Quellen aktiver Wiederholungen, noch benötigte aufgerufene Läufe und Dateierzeuger mit Verweisen aus behaltenen Läufen. Explizites Löschen eines Workflows kann seine Historie weiterhin entfernen. | Dateien von einem Schritt an den nächsten weitergeben und sie aus dem Run herunterladen |
| `app_tasks`, `app_task_events` | [App-Aufgaben](artifacts.md#app-tasks): eine Arbeit über eine App und ihr Verlauf | Der Titel der Aufgabe, die Antworten, die ihre Seite gespeichert hat, wer sie angelegt hat, und jedes Ereignis: wer welche Datei hinzugefügt oder entfernt hat, welche Runs gesendet wurden, was geliefert wurde oder warum nicht. Bleibt, bis die Aufgabe gelöscht wird; das Löschen ihres Projekts oder ihrer App löscht sie. | Arbeit über eine App zwischen Besuchen fortsetzen und zeigen, wer was getan hat |
| `app_task_files` | Die eigenen Kopien der Dateien, die eine Aufgabe bekommen hat, und bei einer persönlichen Aufgabe die Dateien, die ihre Runs geliefert haben | Was immer die Datei enthält, und ihr Name. Die Bytes liegen unter `MEDIA_DIR` oder im Objektspeicher, unter `app-tasks/`. Alles bleibt, bis die Aufgabe gelöscht wird, es sei denn, ein Betreiber setzt `APP_TASK_SCRATCH_DAYS`: Dann werden die Eingabekopien einer Aufgabe entfernt, die so viele Tage niemand angefasst hat. Die Ergebnisse einer Projektaufgabe sind Dateien des Projekts. | Die Dateien einer Aufgabe an ihre Runs übergeben und öffnen, was sie geliefert haben |
| `workflow_exposures`, `workflow_webhook_deliveries` | Die Webhooks und Zeitpläne eines Workflows und jede Webhook-Zustellung, die er zugelassen hat | Das Mitglied, als das jeder läuft, die Eingabe eines Zeitplans, das im Tresor versiegelte Signing Secret eines Webhooks und die ID jeder Zustellung neben dem Run, den sie gestartet hat. Sie verschwinden mit ihrem Workflow und ihrer Organisation, und das Mitglied wird beim Löschen des Kontos entfernt | Einen Workflow von außerhalb der Konsole genau einmal pro Zustellung ausführen |
| `agent_triggers` | Geplante und ereignisgesteuerte Runs | Der Prompt sowie Konfiguration und Filter der Ereignisquelle | Einen Agent ohne Menschen laufen lassen |
| `app_admin_audit_logs` | Wer Zugriff geändert oder Geld ausgegeben hat — die Spur der Organisation und die des Deployment-Administrators teilen sich eine Tabelle | Akteur, Impersonator, IP-Adresse, die Aktion und eine `details`-Map. Die Map benennt meist Felder, aber manche Einträge halten Werte: die E-Mail des impersonierten Kontos, die E-Mail eines vom Administrator gelöschten Kontos, der volle Name eines aus dem Aufräumen entfernten Mitglieds (nie seine E-Mail), eine Veröffentlichungsnotiz. Ein Anmeldeeintrag hält die Adresse, von der die Anmeldung kam: Die Person liest die Einträge ihres eigenen Kontos, und die Owner einer Organisation lesen die ihrer Mitglieder ohne Adressen oder Details | Rechenschaft. Siehe [Governance](governance.md#audit) |
| `notifications`, `notification_deliveries` | Jede an jemanden adressierte Benachrichtigung und ihre E-Mail-Zustellung. Eine Zeile wird auch dann geschrieben, wenn der Empfänger für dieses Ereignis jeden Kanal abgeschaltet hat - sie ist es, die verhindert, dass dasselbe Vorkommnis zweimal geschrieben wird - und wird dann einfach nie gezeigt oder gesendet; nur die Zustellungszeile ist bedingt | Der Empfänger, eine vorgerenderte Zusammenfassung (nie ein roher Kommentar oder Secret-Wert) und die typisierten Variablen, aus denen eine E-Mail neu rendert; eine Zustellungszeile fügt ihren Kanal, Status, die Versuche und einen bereinigten Fehlgrund hinzu — nie den Fehlertext des Providers. Eine Freigabeanfrage behält außerdem für ihre ersten drei geparkten Aufrufe, was jeder tut, sein Tool, das Konto, als das er handelt, den Delegierten, der gefragt hat, und kurze Auszüge der Argumente, die ihre E-Mail zitiert, neben dem Namen oder der E-Mail-Adresse der Person, deren Run es ist. Eine Freigabe, die ein nicht verknüpftes Chat-Konto angefragt hat, behält diesen Anzeigenamen oder das Handle in der Zusammenfassung und den Variablen. Beides bleibt, bis der Aufbewahrungs-Sweep der Benachrichtigungen die Zeile entfernt - das Löschen der Identität erreicht sie nicht | Warnungen, die eine Person einmal liest, unbeaufsichtigt. Siehe [Governance](governance.md#alerts) |
| `notification_preferences`, `announcements` | Kanal-Umschalter je Ereignis, und die eigenen Ankündigungen eines App-Administrators | Eine Benutzer-Id je Umschalter; der Absender einer Ankündigung, ihr Text sowie die Organisationen und die Rolle, an die sie adressiert war — nie die aufgelöste Empfängerliste, die aus `notifications` nur rekonstruierbar ist, solange diese Zeile nicht durch [den Retention-Sweep für Benachrichtigungen](governance.md#alerts) verfällt — danach hält der Audit-Eintrag dahinter nur noch eine Zahl, nie die Empfänger | Opt-out, und der eigene Nachweis des Verfassers |
| `notification_routes` | Dein ausdrücklich gewählter privater Plattformchat in einer Organisation | IDs für Person, Organisation, private Sitzung und Autorisierungsgeneration; keine Zugangsdaten oder Nachrichtentexte | Chatbenachrichtigungen nach Zustimmung. Ersetzen widerruft wartende Routen. Im persönlichen Export enthalten; Löschen von Person, Sitzung oder Organisation entfernt den Eintrag |
| `embed_visitors`, `channel_identities`, `channel_sessions` | Fremde auf einer gehosteten Seite und Menschen auf Slack, Teams, Telegram, Mattermost, Discord, WhatsApp oder Feishu / Lark | Ein zufälliger Besucherschlüssel; eine Plattform-Benutzer-Id, ein Benutzername und ein Anzeigename; die Chat-Id. Bei einem WhatsApp-Absender: die Business-scoped User ID, der von ihm gewählte Profilname und, als seine Bezeichnung, der WhatsApp-Benutzername, wenn er einen hat, andernfalls seine Telefonnummer maskiert als `•••• 1234`. Bei einem Feishu- oder Lark-Absender: die app-bezogene Open ID innerhalb von Edition, App und Tenant, ohne Namen | Den richtigen Thread fortsetzen. Bei einer nicht verknüpften fragenden Person werden Anzeigename oder Handle außerdem in der Freigabe-Queue, ihrem CSV-Export und der Freigabe-E-Mail angezeigt, den Personen, die entscheiden |
| `whatsapp_customers`, `whatsapp_held_runs` | WhatsApp-Kunden, die einem Bot geschrieben haben, und die Runs, deren Antworten auf sie warten | Die Business-scoped User ID, wann sie zuletzt geschrieben haben (Metas Zeit), wann Meta zuletzt eine Nachricht als außerhalb des 24-Stunden-Fensters abgelehnt hat, wann sie zuletzt erfahren haben, dass eine Antwort unterwegs ist, und was auf sie wartet: die Ids der Runs und der gespeicherten Antworten und der Schlüssel eines festen Hinweises (Verweise und Schlüssel, nie der Text). Die Telefonnummer wird nur für einen Absender gespeichert, den der Bot auf einer [öffentlichen Leitung](channels.md#whatsapp-public-line) als Fremden zugelassen hat, als Ziffern, und gelöscht, sobald der Absender ein Konto verknüpft; ein verknüpfter Absender hat keine. Kein Nachrichtentext. Sie verschwinden mit ihrem Bot, ihrer Organisation oder ihrem Run oder wenn jemand [Diesen Kunden vergessen](#whatsapp-customers) nutzt | Wissen, ob das [24-Stunden-Fenster](channels.md#whatsapp-late-answers) von WhatsApp offen ist und was noch aussteht |
| WhatsApp-Zustelljobs in `background_jobs` | Verifizierte Webhook-Pakete und Statusmeldungen zum geschlossenen Fenster | Text, Absendermetadaten, Medienkennungen sowie Bot-, Organisations- und Kundenkennungen für den Worker; keine heruntergeladenen Mediendateien oder Provider-Zugangsdaten. Lokale Job-Aufbewahrung; Kundenlöschung entfernt nicht laufende Kopien | Neustartfeste Zustellung, getrennt von der OAuth-Bridge |
| `message_ratings` | Daumen und Kommentare zu Antworten | Der Bewertende und sein Kommentar | Qualitätsprüfung |
| `suggestions` | Was die [Arbeit aus eigener Initiative](governance.md#proactive-work) einer Person vorgeschlagen hat, und ob sie es angenommen hat | Die Person, ein Titel und eine Zeile Detail aus ihren letzten Anfragen, der Routine-Prompt oder das Profil, das er setzen würde, und ein Schlüssel, der verhindert, dass ein verworfener Vorschlag wiederkommt | Vorschläge, über die die Person entscheidet |
| `watches` | Was eine Person die [Arbeit aus eigener Initiative](governance.md#proactive-work) in ihren eigenen Verbindungen beobachten lässt | Die Person, welche ihrer Verbindungen, wonach gesucht und was ausgelassen wird in ihren eigenen Worten, wie oft und wann zuletzt nachgesehen wurde | Beobachtungen, die die Person einrichtet |
| `ml_service_calls` | Jeder Aufruf der [ML-Dienste](ml-services.md) und jede Transkription: Diktat, eine Sprachnachricht in einem Kanal, die API, das Diktat eines Besuchers auf einer gehosteten Seite oder in einem Widget | Die Organisation, wer gefragt hat, welcher Dienst, Byte- und Einheitenzahlen, die Dauer und wie es endete; bei einer Transkription außerdem Provider und Modell, die ID des Vault-Schlüssels, mit dem sie gesendet wurde, woher sie kam, der Agent und der Kanal-Bot, für die sie war, und die Länge der Aufnahme. Die Zeile einer Sprachnachricht in einem Kanal nennt die Person, mit der das Konto des Absenders verknüpft ist, und bei einem nicht verknüpften Absender niemanden. Die Zeile eines Besuchers nennt niemanden - weder den Besucher, der kein Konto hat, noch den, der die Seite veröffentlicht hat. Das Löschen der Person, des Agents, des Bots oder des Schlüssels entfernt die Verknüpfung und behält die Zeile - **nichts von dem, was eingereicht wurde, und nichts von dem, was zurückkam** | Nutzungsberichte und der Blick eines Betreibers auf eine Integration, die scheitert |
| `agent_workspaces`, `sandbox_operations` | Dateien, an denen ein Agent gearbeitet hat, und das Log dessen, was er ausgeführt hat | Beim `state`-Backend die Dateien selbst, als JSON, und ein SHA-256-Hash jeder Datei; bei einem Container die Session-Id und jedes Kommando, Ziel und Ergebnis-Resümee | Die Sandbox. Siehe [Die Sandbox](sandbox.md#what-was-done-in-one-and-where-that-record-lives) |
| `organization_secrets`, `model_profiles`, `mcp_connections`, `channel_bots` | Zugangsdaten und wohin sie zeigen | Nur versiegelter Chiffretext, mit einem Hinweis; Provider, Model und `base_url` im Klartext | Provider erreichen. Siehe [Secrets](secrets.md) |

Das Löschen einer Conversation entfernt auch ihre gespeicherten Coding-Änderungssätze (`coding_task_changes`).

`workflow_node_spend` bewahrt direkte Entscheidungs- und Embedding-Gebühren nach dem Löschen der Historie: Organisation, Versuch-UUID, Kosten, Teilkostenmarkierung und Zeitstempel. Keine Prompts, Ergebnisse, Dateien oder Mitgliedsidentität. Agentengebühren bleiben in `agent_runs` und zählen nicht doppelt. Nie aufgezeichnete historische Kosten lassen sich nicht rekonstruieren.

Den Text eines aus einer Unterhaltung kopierten Falls sehen nur Leser mit `runs:view` oder Zugriff auf die Quellunterhaltung. Andere sehen Metadaten und einen Platzhalter, sowohl in aktuellen und historischen Versionen als auch in CSV/JSONL-Exporten. Eine fehlende Quelle gibt den Text nicht frei. Verborgener Text kann nicht bearbeitet und durch Metadatenänderungen nicht offengelegt werden. Evals führen weiterhin die vollständige gespeicherte Revision aus.

Antworten, Prüfungsnotizen und Bewertungsbelege benötigen `runs:view` und Zugriff auf den antwortenden Agenten. Fehlt eines davon, bleiben Ergebnis und Status sichtbar, aber Antworttext, Begründungen, Regeln und Zitate werden entfernt. Vor dem Kopieren einer fremden privaten Unterhaltung nennt der Dialog deren Eigentümer und warnt, dass Dataset-Leser mit Leserecht für Runs den Text sehen werden.

`messages.search_vector` ist ein Volltextindex über denselben Inhalt, und
`conversations.summary_messages` ist eine vom Model geschriebene Verdichtung
davon. Beides sind Kopien des Chats und gehen mit ihm.

### Erzeugte Medien { #generated-media }

Ein Bild, ein Sprachclip oder ein Video, das ein Agent erzeugt, ist eine Datei
unter `generated_<org>/` und eine `generated_media`-Zeile, die sie benennt. Die
Zeile hält die Organisation fest, die Conversation, sofern der Run eine hatte, und
die Größe - so ist die Summe der Organisation durch `GENERATED_MEDIA_QUOTA_MB`
(5120) begrenzt, geprüft vor jedem bezahlten Erzeugungsaufruf. Jede Datei zählt,
auch eine ohne Conversation: aus einer Vorschau oder einem Testlauf, aus einem
`/btw`-Einschub in einem Kanal, aus einem API-Run, der keine Conversation nennt,
oder eine Datei, deren Conversation über einen Weg gelöscht wurde, der sie
zurückließ.

Die Datei wird mit ihrer
Conversation gelöscht, mit dem Konto, dem diese Conversation gehörte, vom
täglichen Job `sweep-generated-media`, sobald sie älter als
`GENERATED_MEDIA_RETENTION_DAYS` (90) ist, auch wenn ihre Conversation noch
existiert, und per Präfix mit ihrer Organisation. 0 schaltet jede der beiden
Grenzen ab. Eine Datei ohne Conversation kann kein Mitglied löschen, um Platz zu
schaffen, daher löscht derselbe Job sie nach 7 Tagen, unabhängig von
`GENERATED_MEDIA_RETENTION_DAYS`, auch bei 0. Ein Link darauf - in einer
Kanalantwort oder einer API-Antwort - funktioniert dann nicht mehr.

Das Löschen einer Conversation, eines Kontos oder einer Organisation entfernt die
Zeilen in seiner eigenen Transaktion und reiht das Lösen der Bytes in derselben
Transaktion als Hintergrundjob ein - die Bytes gehen also nur, wenn die Zeilen
gehen, und ein Neustart nach dem Commit verliert das Lösen nicht. Dieser Job
wiederholt ein Präfix, das der Speicher nicht ganz entfernt - das einer
Organisation -, und eine einzelne Datei einer gelöschten Conversation oder eines
gelöschten Kontos, die der Speicher verweigert, weil nichts anderes diese Bytes
je wiederfinden könnte. Eine Datei, die der Speicher auch beim letzten Versuch
des Jobs verweigert, bleibt ohne Zeile unter `generated_<org>/`, bis ihre
Organisation geht, und der Bericht unten zählt sie.

Der Sweep löscht zuerst die Datei und ihre Zeile erst, wenn die Datei weg ist; eine Datei,
die der Speicher verweigert, behält ihre Zeile, und der nächste Sweep versucht es
erneut.

Dateien, die erzeugt wurden, bevor es die Tabelle gab, haben keine Zeile. Sie
werden weiter ausgeliefert, zählen aber nicht gegen das Kontingent, und der Sweep
sieht sie nicht: Sie gehen mit ihrer Organisation oder von Hand, und der
Datenschutzbericht zählt sie zu den Dateien ohne Zeile.

### Außerhalb der Datenbank { #outside-the-database }

| Speicher | Hält | Gelöscht, wenn |
| --- | --- | --- |
| `MEDIA_DIR` auf dem API-Host (Volume `media_data`) | Chat-Anhänge unter `<user_id>/`, Avatare, Embed-Logos, die von Agenten erzeugten Bilder, Sprachclips und Videos unter `generated_<org>/` und eine temporäre Kopie jedes Dokuments unter `_rag_tmp`, solange es geparst wird | Ein Dokument über das Produkt gelöscht wird. Seine Parse-Kopie unter `_rag_tmp` geht, wenn sein Ingest-Job endet - indexiert, abgelehnt, sein Dokument gelöscht oder beim letzten Versuch fehlgeschlagen - und wenn das Dokument gelöscht wird; der stündliche Job `sweep-rag-scratch` entfernt eine Kopie, deren Dokument fehlt oder nicht mehr verarbeitet wird, und räumt so die Kopien weg, die frühere Versionen nie entfernt haben. Die Bytes eines Chat-Anhangs werden nach dem Commit gelöst, der seine Conversation oder seinen Besitzer löscht. Eine erzeugte Datei geht mit der Conversation, in der sie entstand, nach `GENERATED_MEDIA_RETENTION_DAYS` (90) unabhängig davon, was aus der Conversation wurde - nach 7 Tagen, wenn sie keine Conversation hat -, und mit ihrer Organisation; siehe [Erzeugte Medien](#generated-media). Siehe [Was das Löschen erreicht](#what-deletion-reaches) |
| `SANDBOXD_WORKSPACE_ROOT` auf dem Sandbox-Host | Die Dateien jedes containergestützten Workspace | Die Conversation gelöscht wird oder `SANDBOXD_WORKSPACE_TTL` sie wegräumt; ungesetzt bleiben sie unbegrenzt. Siehe [Wie lange etwas überlebt](sandbox.md#how-long-anything-survives) |
| Volume `subscription_accounts` des Dienstes `subscription-gateway` | Die Anmeldungen einer Person bei [Abonnement-Konten](models.md#subscription-accounts) — die Tokens des Anbieters, die E-Mail-Adresse des Kontos — und die Prozessschlüssel dieser Person, ein Verzeichnis pro Person und Organisation | Die Person trennt das Konto. Ein Hintergrundjob entfernt das Verzeichnis, wenn die Person die Organisation verlässt, wenn ihr Konto gelöscht wird und wenn die Organisation gelöscht wird |
| Redis | Rate-Limit-Buckets, geschlüsselt auf den Aufrufer — bei einer öffentlichen Oberfläche ist das die **IP-Adresse im Klartext**, im Schlüssel, für die TTL des Fensters; Dedup-Schlüssel für Trigger und Kanäle; OAuth-Austauschzustand; vorgemerkte Einladungen; die Live-Ansicht eines Browsens — sein letzter Screenshot, seine Schritte und was die Person, die den Browser hält, geklickt und getippt hat, bis das Browsen es liest; die wiederholbaren Browse-Schritte einer Person — Adressen und Beschriftungen dessen, was ihre abgeschlossenen Browses gedrückt haben, nie das Getippte; wer die Konsole in jeder Organisation geöffnet hat — die ID eines Mitglieds und die Zeit seines letzten Heartbeats, damit Kollegen es als verfügbar sehen; wer jede Tabelle geöffnet hat — die ID eines Mitglieds, eine zufällige ID für seinen Browser-Tab, der Datensatz und die Spalte, auf denen es ist, und die Zeit, zu der es das zuletzt gemeldet hat; wann die Besprechung endet, in der ein Mitglied laut seinem verbundenen Kalender ist - nur diese Zeit, nie Titel, Ort oder Teilnehmende | Beim Ablauf: eine Live-Ansicht eine Stunde nach dem letzten Frame des Browsens, wiederholbare Schritte zwei Wochen nach der letzten Erledigung der Aufgabe, eine vorgemerkte Einladung 30 Minuten nach dem letzten Lesen - die Anmeldeseiten lesen sie, solange sie offen sind, höchstens für den Tag, den ihr Cookie gilt -, die Anwesenheit in der Konsole fünf Minuten, nachdem die letzte offene Konsole der Person geschlossen wurde, die Betrachter einer Tabelle drei Minuten, nachdem der letzte von ihnen gemeldet hat, dass er dort ist, das Ende einer Besprechung mit ihrem Ende oder 15 Minuten nach dem letzten Lesen des Kalenders, je nachdem, was früher ist, alles andere binnen Minuten |
| [Wiederverwendbare Ereignisquellen](triggers.md#reusable-event-sources) | PostgreSQL speichert den vollständigen authentifizierten JSON-Inhalt, die Zustellungs-ID und Routing-Metadaten, auch ohne aktive Abonnenten. Wer die Quelle nutzen darf, kann gespeicherte Anfragedaten einsehen oder ein Beispiel in Redis erfassen. | Das Beispiel verfällt nach zehn Minuten. Nach `BACKGROUND_JOB_RETENTION_DAYS` entfernt die Bereinigung Inhalte und Routing-Header, sobald kein Versandauftrag mehr aussteht. Zustellungs-IDs und Versandprotokolle bleiben bis zur Löschung der Quelle erhalten |
| `background_jobs` in PostgreSQL | Der Payload jedes Hintergrund-Jobs, sein letzter Fehler - der Typ der Ausnahme und wo sie ausgelöst wurde, mit einer Meldung nur, wenn die Plattform sie geschrieben hat - und die Antwort eines asynchronen API-Runs | Der Aufbewahrungs-Sweep entfernt einen beendeten Job nach `BACKGROUND_JOB_RETENTION_DAYS` (14). Payloads sind Ids und Pfade, mit drei Ausnahmen: ein **Job zum Zurückziehen einer Dropbox-Erteilung** hält das ersetzte oder gelöschte Dropbox-Refresh-Token, vom Vault versiegelt, bis der Job endet, und leert es dann, der **`event_context` eines ereignisgesteuerten Auslösens** — Absender, Betreff und Text einer Gmail- oder Outlook-Nachricht samt Nachrichten- und Thread-Id, eines GitHub-Issues, eines Webhook-Payloads — sowie **Prompt und Antwort eines asynchronen API-Runs** bleiben bis dahin im Job. Die Logs des Workers laufen durch denselben Redaktionsfilter wie die der API |
| Logfire, wenn konfiguriert | Traces jedes Runs | Die Aufbewahrung des Providers. Heute trägt ein Trace den vollen Prompt, die Ausgabe und die Tool-Argumente — siehe [Traces](#traces) |
| Ihr SMTP-Relay | Einladungen, Magic Links, Freigabeanfragen, Budget-Warnungen, Nutzungsberichte, und die eigene Mail des [Benachrichtigungs-Postfachs](governance.md#alerts) - ein Run, der unbeaufsichtigt fertig wird oder scheitert, die Ingestion eines Dokuments, die abschließt oder scheitert, ein Sicherheitsereignis oder eine Konfigurationsänderung, die eigene Ankündigung eines Admins - und Betreff und Text eines [`email.send`](reference/workflow-nodes.md#email-send)-Schritts eines Workflows, an die Adressen, die er bekommt | Was das Relay aufbewahrt. Eine Freigabe-Mail nennt den Agent und für bis zu drei geparkte Aufrufe, was jeder tut, sein Tool und das Konto, als das er handelt. Wer darüber entscheiden darf - `approvals:decide` oder die Person des Runs bei ihrem eigenen Plattform-Aufruf -, bekommt dazu einen Link, wessen Run es ist, und Auszüge der Argumente: wohin der Aufruf geht und das eine, das sagt, worum es geht, jeweils nach 140 Zeichen gekürzt, vom Redactor erkannte Zugangsdaten ersetzt und nichts zitiert aus einem Argument, das wie ein Zugangsdatum heißt, einem Feld, das die Capability als privat markiert, oder einer bloßen ID. Alle anderen bekommen keine Argumente und keinen Namen. Bei einem Aufruf, den ein nicht verknüpftes Chat-Konto angefragt hat, nennt sie auch dessen Anzeigenamen oder Handle und den Bot |
| Backups | Ein `pg_dump` ist die ganze Datenbank; das Media-Volume sind die Dateien | Ihr Backup-Ablauf. Eine Löschung erreicht ein bereits gezogenes Backup nie — siehe [Backups](deploy.md#backups) |

## Was das Deployment verlässt { #what-leaves-the-deployment }

Nichts geht hinaus, solange nicht eine Zeile oder eine Einstellung ein Ziel
benennt, mit einer Ausnahme: Die [Deployment-Diagnose](#deployment-diagnostics) ist
standardmäßig aktiv. Dies ist die vollständige Liste der Ziele, mit der Konfiguration, die
über jedes entscheidet.

Die Telefon-App bittet außerdem jede Person um Zustimmung, bevor ihre Nachrichten
an das Chat-Modell gehen. Die Frage nennt die Provider und Modelle, die die
Organisation eingerichtet hat, und der Zeitpunkt der Zustimmung wird am Konto
gespeichert (`users.ai_processing_consented_at`). Die Web-Konsole und die
Desktop-App fragen nicht: Sie sind durch die eigenen Bedingungen des Deployments
mit seinen Mitgliedern abgedeckt.

| Ziel | Was gesendet wird | Entschieden durch | Standort und Bedingungen |
| --- | --- | --- | --- |
| Der Diagnose-Kollektor | Installationszustand, grobe Nutzungszähler, Zähler fehlgeschlagener Runs, Jobs und Ingestionen nach geschlossenen Kategorien und ein pseudonymes Aktivitätssignal, das jeder Browser oder jede App sendet; keine Prompts, Konversationen, Dateinamen, Kontonamen, E-Mail-Adressen oder Provider-Schlüssel | `DIAGNOSTICS_ENABLED` (Standard `true`) und `DIAGNOSTICS_COLLECTOR_URL` | Standardmäßig `https://analytics-agenticos.testapp.ovh`; [was gesendet wird](configuration.md#diagnostics) |
| Das Chat-Model | Die bisherige Conversation, eingefügte oder beschriebene Anhänge - ein Zugangsdatum, das in eines davon eingegeben oder eingefügt wird, wird so gesendet, wie es eingegeben wurde, außer die Schutzregel des Agents entfernt Geheimnisse aus der Frage ([Schutzregeln](reference/capabilities.md#guardrails)) -, abgerufene Chunks, Tool-Ergebnisse; einmal pro Nacht, für die [Arbeit aus eigener Initiative](governance.md#proactive-work), die letzten Anfragen einer Person (nur die Prompts, die den Eingabe-Guardrail des Agents passiert haben; ein von ihm geschwärzter Prompt wird ungeschwärzt gelesen, [#2655](https://github.com/vstorm-co/agenticos/issues/2655)), ihr Profil und was ihr Agent über sie notiert hat | Ein [Model-Profil](models.md#a-model-profile): `provider`, `model`, `base_url` und ein versiegelter Schlüssel. Siebenundzwanzig Provider; `ollama` und `litellm` sind schlüssellos und werden an einem Endpunkt erreicht, den Sie betreiben, und `openai`, `anthropic`, `google`, `huggingface` und andere akzeptieren eine `base_url`, ein EU-Endpunkt oder ein Gateway ist also ein Feld und keine Abzweigung. Ein `openai`- oder `azure`-Profil auf der Responses-API sendet `store: false`, der Provider behält also keine gespeicherte, abrufbare Antwort, sofern das Profil nicht `openai_store` setzt; die Aufbewahrung von OpenAI zur Missbrauchsüberwachung gilt weiterhin, sofern das Konto keine Zero Data Retention hat | Die des Providers. Je Profil prüfen |
| Das Model des Fallgenerators | Die Anweisungen, Skill-Auszüge und Tool-Beschreibungen des getesteten Agents; Abschnitte der Dokumente seiner Wissensbasis; die Fragen, die Menschen ihm gestellt haben, mit dem Kommentar zu einer negativ bewerteten Antwort. Zugangsdaten werden vor dem Senden aus Abschnitten und Fragen geschwärzt | Das im Dataset konfigurierte Generierungsmodell, nur nach einem Start durch eine Person mit `datasets:edit`. Gesprächsquellen benötigen zusätzlich `runs:view`. | Die des Providers. Je Profil prüfen |
| Das Model des Schlüssel-Extraktors | Die ganze gespeicherte Referenzantwort eines Falls, die aus dem Gespräch einer Person kopiert sein kann | Das im Dataset konfigurierte Generierungsmodell, nur wenn eine Person mit `datasets:edit`, die den Text des Falls lesen darf, seine Schlüssel anfordert | Die des Providers. Je Profil prüfen |
| Das Model des Agenten für Quellenabdeckung | Die Bezeichnungen der Schlüssel eines Datasets - nie ihre Werte - und, aus jeder Quelle des Agenten, die die fragende Person sehen darf, für jede Bezeichnung gefundene Stellen aus Wissensbasen, die Stellen aus Kontextdateien und Skills, die eine Bezeichnung nennen, sowie Namen und Beschreibungen von MCP-Tools | Das im Dataset konfigurierte Generierungsmodell, nur wenn eine Person, die den Agenten bearbeiten und ausführen darf, einen Abdeckungsbericht anfordert | Die des Providers. Je Profil prüfen |
| Das Embedding-Model | Jeder Chunk jedes Dokuments einer Collection, jede Retrieval-Anfrage und noch einmal die Anfragen, die nichts gefunden haben, wenn [Wissenslücken](knowledge-gaps.md#topics) sie gruppieren | Je Collection, und nur dort: `embedding_provider` (`openrouter`, `openai`, `ollama` oder `openai_compatible`, aus dem Katalog) und, für die ersten beiden, der Vault-Schlüssel `embedding_secret_id`, der zahlt. Einen deploymentweiten Embedding-Schlüssel gibt es nicht; eine schlüsselpflichtige Collection ohne einen verweigert Indexierung und Suche. `ollama` ist schlüssellos und wird an der Dienstverbindung erreicht, die die Collection benennt (`embedding_endpoint_id`), einem Host, den Sie betreiben; `openai_compatible` wird ebenfalls an einer Verbindung erreicht, einem Endpunkt, den Sie registrieren, mit dem optionalen Vault-Schlüssel der Verbindung | Die des Providers oder Ihr eigener Host. [Eine dauerhafte Wahl](choosing-models.md#embeddings-are-a-separate-permanent-choice) |
| LlamaCloud | Das ganze Dokument | Eine Collection, deren `pdf_parser` `llamaparse` ist; sie muss einen Vault-Schlüssel benennen (`llamaparse_secret_id`), einen Deployment-Schlüssel gibt es nicht. Auch eine `.docx` geht dorthin, weil der gewählte Parser jedes Format liest, das er beansprucht. Der Standard `pymupdf` parst im Worker | Die von LlamaCloud, falls genutzt |
| Ein Docling Serve | Das ganze Dokument | Eine Collection, deren `pdf_parser` `docling` ist; sie muss eine Dienstverbindung der Art *Dokumentparser* benennen. Ihr Schlüssel, falls vorhanden, ist ein Vault-Secret und wird als `X-Api-Key` gesendet | Der Host, den die Organisation registriert hat — meist ihr eigener; die Plattform beschränkt Verbindungen nicht auf private Adressen, prüfen Sie also jede |
| Ein OCR-Server | Gerenderte Seiten eines Dokuments | Eine Collection, deren `pdf_parser` `liteparse` ist **und** deren `ocr_endpoint_id` eine Dienstverbindung benennt; ohne eine läuft OCR im Worker | Der Host, den die Organisation registriert hat — meist ihr eigener; die Plattform beschränkt Verbindungen nicht auf private Adressen, prüfen Sie also jede |
| Ein Bildbeschreibungs-Model | Bilder in Dokumenten | Das `image_description_model` einer Collection | Die dieses Model-Providers |
| Web-Recherche | Die Suchanfrage des Agenten und bei Keenable das optionale Rechercheziel | `web_research.method` auf dem Spec: `duckduckgo` (kein Schlüssel), `tavily`, `brave`, `exa` oder `keenable` (je ein `search`-Secret), oder `native`, wobei der Provider des Chat-Models sucht | Die des Suchanbieters oder des Model-Providers |
| GitHub, für Skills, die [einem öffentlichen Repository folgen](skills.md#following-github) | Die Namen von Repository, Branch und Dateien, angefragt von der Adresse des Servers; nichts über die Organisation oder ihre Menschen | Eine Person mit `skills:create`, die einen Skill von GitHub importiert, und danach einmal am Tag, bis er getrennt wird | `api.github.com` und `raw.githubusercontent.com`, die von GitHub |
| Web-Fetch und der Webbrowser | Die URL; beim Browser, was er auf den geöffneten Seiten eintippt | Die Capability auf dem Spec; der Browser braucht zusätzlich einen CDP-Endpunkt auf `BROWSER_CDP_ALLOWED_HOSTS`, standardmäßig leer | Die abgerufene Seite; der Browser-Host und die Seiten, die er öffnet |
| Proxy oder gehosteter Browser eines Agents | Alles, was der Browser lädt und sendet, wie es sonst der Browser im Deployment täte - Seiten, Formularinhalte, Cookies, Anmeldungen - samt der eigenen Aufzeichnung des Proxys oder Dienstes | `browser_use.connection` in der Spec (#2130); standardmäßig `built_in` | Der Proxy oder der gehostete Browser-Dienst (Browserbase, Steel oder ein anderer), unter dem eigenen Vertrag der Organisation |
| Die Schritte des Webbrowsers | Jeder Schritt eines Durchlaufs geht an das eigene Modell des Agenten: die URL der Seite, ihr Titel, die Beschriftungen der sichtbaren Elemente und bis zu 4.000 Zeichen ihres sichtbaren Texts, mit `vision` auch ein Screenshot — was der Inhalt eines internen Systems sein kann. Was ein Feld enthält, wird nicht wiederholt: Die Elementtabelle sagt nur, dass ein Feld gefüllt ist | Die Capability `browser_use` auf dem Spec | Der Modellanbieter des Agenten, wie beim Gespräch |
| Computer-Bedienung | Jeder Screenshot des Desktops geht an das eigene Modell des Agenten und kann alles zeigen, was darauf geöffnet ist; keiner wird mit dem Run gespeichert. Die Aktionen, auch der Text, den das Modell tippt, gehen an den Desktop | Die Capability `computer_use` auf dem Spec, mit einer Sandbox-Verbindung für einen Desktop in der Sandbox; ein Daemon-Desktop braucht seinen Host auf `COMPUTER_DAEMON_ALLOWED_HOSTS`, standardmäßig leer, und das Token der Organisation dafür im Vault | Der Modellanbieter des Agenten; die Sandbox-Verbindung des Agenten oder der `computerd`-Host, den der Betreiber betreibt |
| Lokale Coding-Agents | Die Aufgabe und der Code, den Claude Code oder Codex auf dem Rechner der Person liest | `coding_agent.runs_on: this_computer`, vollständiger Ordnerzugriff und native Startbestätigung. Modell, Endpoint und Anmeldung bestimmt der lokale Agent; das Deployment wählt sie nicht | Direkt von diesem Rechner zum Anbieter oder Gateway des lokalen Agents. Der Datenschutzbericht unterscheidet diesen Weg von der Ausführung in der Sandbox |
| Die Sandbox, ausgehend | **Alles im Workspace, an jeden beliebigen Host** — die Runtime `workbench` hat ein Netz, eine Shell und `curl` | Die Capability `sandbox` und eine Runtime mit `needs_network`; die Kommandofreigabe steuert, was läuft, nicht wohin es sich verbindet | Wohin das Kommando ging. Egress-Kontrolle ist die Firewall des Sandbox-Hosts, keine Einstellung hier |
| Ein MCP-Server | Tool-Argumente und -Ergebnisse, eines Agents oder eines [`mcp.call`](reference/workflow-nodes.md#mcp-call)-Schritts eines Workflows | `mcp_connections.url`, je Organisation oder je Person | Die des Serverbetreibers |
| Google Workspace und Microsoft 365 über einen Server, den Sie selbst betreiben | Was der `mcp.call`-Schritt eines Agents oder Workflows anfragt: Suchbegriffe, Nachrichten- und Thread-IDs, Antworttext, Termindetails. Ihr eigener Server leitet es an die APIs von Google oder Microsoft weiter und hält auch die Tokens des angemeldeten Kontos | Eine Organisations- oder persönliche Connection, angelegt aus dem Katalogeintrag `google-workspace` oder `ms-365` | Ihr Server, dann Google oder Microsoft |
| Microsoft Work IQ | Was ein Tool-Aufruf anfragt, und die Antwort, im gehosteten Dienst von Microsoft; abgerechnet in Copilot Credits | Eine Connection aus dem Katalogeintrag `work-iq` | Microsofts |
| Ein Host im eigenen Netzwerk | Alles, was ein Workflow-HTTP-Schritt, ein Konnektor, ein A2A-Aufruf oder eine MCP-Connection dorthin sendet | `OUTBOUND_PRIVATE_ALLOWLIST`, standardmäßig leer; `MCP_ALLOWED_HOSTS` nur für MCP | Der Host, den Sie listen. Jedes Konto jeder Organisation erreicht jeden seiner Ports |
| Das Modell des Wissenslücken-Entwerfers | Die neuesten Fragen einer Wissenslücke (bis zu 20): was jede Person gefragt hat, was die Suche zurückgab, welche Antwort sie bekam und die Kommentare der Leser, wobei E-Mail-Adressen, Telefon-, Karten- und Kontonummern sowie bestellnummerähnliche Nummern vorher entfernt werden - Namen nicht; dazu die Kontextdateien der Agents des Themas, die die entwerfende Person lesen darf | Nur auf ausdrücklichen Auftrag einer Person mit Wissensbasiszugriff, einem lauffähigen Modell und Budget. | Der Anbieter dieses Modells |
| Das Modell des Wissenslücken-Klassifizierers | Die letzten Antworten einer Wissensbasis (bis zu 100 je Prüfung) oder die schlechten Antworten einer Verbesserungssitzung: was jede Person gefragt hat, welche Antwort sie bekam und die Kommentare zu negativen Bewertungen, dazu die Anweisungen und die Kontextdateien des antwortenden Agents, die die prüfende Person lesen darf | Nur auf ausdrücklichen Auftrag einer Person mit Wissensbasiszugriff, einem lauffähigen Modell und Budget. | Der Anbieter dieses Modells |
| Die Dienste eines virtuellen Terminals | Die Befehle, die der Agent auf jedem eingebundenen Ordner ausführt, und was er dort schreibt; was er liest, geht an das Modell des Agents zurück | Die Ordner der Capability `mirage` im Spec: ein Dienst, seine Optionen und ein Vault-Secret oder ein [verbundenes Konto](secrets.md#connected-accounts). Ein eingetippter Host muss in `MIRAGE_ALLOWED_HOSTS` stehen | Die jedes eingebundenen Dienstes - Google, GitHub, Notion, Ihre eigene Datenbank oder Ihr Server |
| Logfire | Spans für jede Anfrage und jeden Run | `LOGFIRE_TOKEN` deploymentweit; ein `observability`-Token auf einem Spec oder `logfire_token_secret_id` auf einem Environment lenkt diese Runs in ein anderes Projekt. `LOGFIRE_BASE_URL` wählt das US- oder EU-Deployment. Überall ungesetzt wird nichts gesendet | Die von Pydantic, US oder EU |
| Speech-to-Text, Bildgenerierung | Eine Sprachnachricht aus einem Kanal, eine in `/chat` diktierte Aufnahme oder die Aufnahme eines anonymen Besuchers auf einer gehosteten Seite oder in einem Widget; der Prompt | Der Provider, auf den sich eine Aufnahme auflöst - das eigene Paar des Bots, die Überschreibung des Agents oder die Voreinstellung der Organisation, die ein Bot erbt, sofern er nicht ausgeschaltet ist -, gesendet mit dem neben diesem Paar benannten Vault-Schlüssel - einem API-Schlüssel für `groq`, `mistral` oder `openai`, auf Organisations- und Bot-Ebene organisationsweit sichtbar; beim Diktieren in `/chat` zusätzlich die Engine der Organisation auf `server`, und bei einer Seite oder einem Widget deren eigenes `dictation: server`. Ein Profil für `google` oder `openai` für Bilder. Das Audio eines Diktats wird hier nicht gespeichert. Mit `browser` auf einer Seite oder in einem Widget schickt der Browser des Besuchers das Audio an seinen Anbieter, und nichts davon geht durch dieses Deployment | Die des Providers, oder für Bilder Ihr eigener Host; bei `browser` die des Browser-Anbieters |
| Ein Realtime-Sprach-Provider | Während eines [Sprachanrufs](voice.md): das Audio des Anrufers, die Anweisungen und Tool-Definitionen des Agents, Tool-Ergebnisse und die früheren Züge der Unterhaltung als Text, wenn ein Anruf beginnt oder sich neu verbindet | Der Abschnitt „Sprachgespräche“ (Voice conversations) auf der Karte Stimme des Agents: `provider`, `model` (oder ein Azure-Deployment) und der Vault-Schlüssel `secret_id`, veröffentlicht; ohne den Abschnitt nimmt der Agent keine Anrufe an. Über WebRTC (OpenAI) fließt das Audio direkt zwischen Browser und Provider; über das Relay (Azure, Gemini, xAI) geht es durch dieses Deployment, ohne gespeichert zu werden. Hier wird kein Audio behalten, und die Sitzung behält nur Transkripte | Die des Providers |
| Sprachausgabe | Der zu sprechende Text und eine etwaige Anweisung, wie er gesprochen wird | Der `provider` der Capability `text_to_speech`: `openai`, `elevenlabs` oder `google`, mit dem Schlüssel des Bindings | Die des Providers |
| Videoerzeugung | Der Prompt und ein etwaiges Startbild | Der `provider` der Capability `video_generation`: `google`, `byteplus`, `xai`, `alibaba` oder `giky`, mit dem Schlüssel des Bindings. `google` speichert die Interaktion (`store: true`), weil Gemini einen Clip nur aus einer gespeicherten per Adresse liefert; die anderen vier werden nicht darum gebeten. `giky` lädt ein Startbild in Gikys temporären Speicher hoch, der es standardmäßig 24 Stunden behält, weil ein Task ein Bild nur per Adresse annimmt | Die des Providers |
| Slack, Teams, Telegram, Mattermost, Discord, WhatsApp (`graph.facebook.com`; Medien werden von `lookaside.fbsbx.com` geholt), Feishu / Lark (`open.feishu.cn` oder `open.larksuite.com`, je nach Edition des Bots) | Die Antworten und Dateien des Agents; die E-Mail-Adresse eines neuen Mitglieds, um es für eine [Begrüßung](channels.md#a-welcome-for-a-new-member) in Slack, Mattermost oder Teams zu finden | Eine `channel_bots`-Zeile mit ihrem Token im Vault | Der Messaging-Anbieter hält den Chat ohnehin schon |
| Google-Anmeldung | Nichts ausgehend; Google liefert E-Mail, Name, Bild und Konto-Id zurück | `GOOGLE_CLIENT_ID` | Die von Google |
| Ihr SMTP-Relay | Die oben genannte Post und der Text eines [`email.send`](reference/workflow-nodes.md#email-send)-Schritts, an die Adressen, die sein Autor gewählt hat | `SMTP_HOST`, `SMTP_TLS` | Ihre, dann die jedes Empfängers |

Sync-Konnektoren laufen andersherum: Eine Google-Drive- oder S3-Quelle zieht
Dokumente **herein**, authentifiziert durch ein `connector`-Secret, und von da an
sind die Dokumente die Kopie des Deployments und folgen den Regeln oben. Wer
lesen kann, was eine Quelle aufgenommen hat, ist
[eine Entscheidung der Quellzeile](file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

## Tabellendaten auf einer Seite { #table-data-on-a-page }

Eine veröffentlichte [Seite](artifacts.md#live-data) kann Datensätze aus einer
Tabelle zeigen, und diese Datensätze können personenbezogene Daten sein. Das ist
**ein Fluss innerhalb des Deployments, vom Besitzer der Seite zu allen, die die
Seite öffnen können** - kein Ziel außerhalb davon -, aber er umgeht die eigene
Zugriffskontrolle der Tabelle und ist deshalb hier aufgeführt.

- **Was fließt.** Nur die Spalten, die eine Seitenabfrage nennt, und die Zeilen,
  die ihre Filter auswählen, bis zu 1.000 pro Binding. Ein Filter darf eine Spalte
  nutzen, die die Seite nicht zeigt, und der Besitzer erfährt, welche. Formeln,
  Lookups, Rollups und Link-Labels tragen auch Daten aus verknüpften Tabellen, und
  die Einwilligung nennt diese Tabellen.
- **Auf wessen Befugnis.** Der des Besitzers der Seite. Jedem Betrachter werden
  dieselben Datensätze ausgeliefert, gleich welchen eigenen Zugriff er auf die
  Tabelle hat. Die Daten verlassen die Tabelle erst, wenn der Besitzer sie
  bestätigt hat, nachdem er die Abfragen in Worten gelesen hat und wer die Seite
  jetzt und später öffnen kann (die Rollen, die jede Seite öffnen, die
  Sichtbarkeit, Personen und Gruppen). Die Daten werden bei jedem Laden erneut
  gelesen und nie in der Seite gespeichert. Lesevorgänge für Mitglieder werden nicht
  gecacht; die für eine öffentliche Seite schon, wie unten beschrieben.
- **Was darüber gespeichert wird.** Je Seitenversion: wer sie veröffentlicht hat,
  ein Fingerabdruck ihrer Abfragen, ob der Besitzer eingewilligt hat, wann und mit
  welcher Mitgliedschaft. Freigabeanfragen halten den Anfragenden, die Art, eine
  optionale Notiz, die Entscheidung und wer sie getroffen hat. Der Audit-Trail
  erfasst Einwilligung, Zurückziehen, automatische Einwilligung, `edit_data`-Grants,
  Besitzerwechsel und Anfragen, mit dem Text, den eine Person bestätigt hat.
- **Was nie protokolliert wird.** Datensatzwerte, Filterwerte und die
  Inhaltsadresse einer Seite, die mit ihren Daten ausgeliefert wird. Die
  Audit-Einträge und Benachrichtigungen nennen die Seite und die Personen, nie
  eine Zeile.
- **Was sie nicht erreicht.** Die Einwilligung eines gelöschten Mitglieds verfällt mit
  seiner Mitgliedschaft, und eine Seite, deren Besitzer gegangen ist, liefert
  keine Daten aus, bis ein anderer Besitzer sie bestätigt.

### An Personen ohne Konto { #table-data-on-a-public-page }

Das ist der eine Ablauf hier, der **den Kreis der Personen mit einem Konto verlässt**.
Der [öffentliche Link einer Seite und ihre Embeds](artifacts.md#live-data-on-a-public-link)
können dieselben Datensätze für jeden, der die Adresse öffnet, und für jede Website,
die sie einbettet, ohne Anmeldung in die Seite schreiben. Zwei Entscheidungen öffnen
ihn, und ein Deployment, das den Ablauf nicht will, lässt die erste aus.

- **Standardmäßig aus, für die ganze Organisation.** `public_live_data` ist ein
  Schalter, den nur ein Owner oder Admin ändert, als er selbst. Ist er aus, zeigt keine
  Seite Daten auf einem Link oder in einem Embed, was auch immer ihr Besitzer bestätigt
  hat.
- **Dann pro Seite.** Der Besitzer der Seite oder ein Owner oder Admin für ihn bestätigt
  sie nach einem Bildschirm, der die Tabellen und Spalten nennt und sagt, wer sie lesen
  kann - jeder mit dem Link, sein Passwort und sein Ablauf, jede einbettende Website.
  Die Einwilligung ist an die Seitenabfragen und an dieses Publikum gebunden. Eine
  Website hinzuzufügen, das Passwort zu entfernen, den Link auszuschalten, die Seite zu
  archivieren, ein neuer Besitzer und eine zurückgezogene Einwilligung der Mitglieder
  löschen sie.
- **Was gespeichert wird.** Auf der Seite: der Fingerabdruck der Abfragen, für die sie
  gegeben wurde, wer sie bestätigt hat, die Mitgliedschaft des Besitzers und wann. Die
  Zeile der Organisation hält den Schalter. Der Audit-Trail erfasst
  `organization.public_live_data_changed`, `artifact.public_data_consented`,
  `artifact.public_data_withdrawn` und `artifact.public_data_voided` mit Tabellen- und
  Spaltennamen, den einbettenden Websites, ob ein Passwort gesetzt ist, und dem Grund -
  nie eine Zeile, ein Wert oder ein Besucher.
- **Der Cache.** Die Datensätze eines Bindings werden 30 Sekunden lang im Speicher des
  API-Prozesses gehalten, damit eine stark besuchte Seite ihre Tabelle nicht einmal pro
  Besucher liest. Sie werden **nie in Redis**, die Datenbank oder eine Datei geschrieben,
  der Speicher ist in Bytes begrenzt (`ARTIFACT_PUBLIC_DATA_CACHE_BYTES`) und mit dem
  Prozess verschwunden. Jede Zugriffsbedingung läuft, bevor der Cache gelesen wird,
  sodass das Ausschalten des Schalters oder das Rotieren des Links den Ablauf beim
  nächsten Laden beendet; was ein Besucher bereits geladen hat, bleibt in seinem Browser.
- **Was nie protokolliert wird.** Datensatzwerte, Filterwerte, der Schlüssel des Links
  und die Inhaltsadresse einer Seite, die mit ihren Daten geladen wurde, bleiben aus
  Logs, Traces und Audit-Einträgen heraus. Kein Besucher wird erfasst: Der Link zählt
  Öffnungen, keine Personen. Nur der Schlüssel des Rate-Limits hält die IP des
  Besuchers, in Redis, für Minuten.
- **Niemand erfährt, warum.** Ein Besucher, dessen Laden an einer Bedingung scheitert,
  sieht die Seite ohne ihre Daten und ohne Grund, sodass die Seite nicht sagt, was eine
  Tabelle enthält oder warum es verborgen ist.
- **Was eine Website sieht, die die Seite einbettet.** Die einbettende Website rahmt die
  Seite; die Seite läuft in einem opaken Origin ohne Netzwerk, sodass die Website die
  Datensätze nicht aus dem Frame lesen kann, aber wer die Website öffnet, liest sie.

Datensätze, die jedem mit einem Link gezeigt werden, kann jeder kopieren, der sie sieht.
Binden Sie eine öffentliche Seite nur an Spalten, die öffentlich sein sollen.

Ein Deployment, das die Zeilen einer Tabelle vor einigen seiner Mitglieder
schützen muss, sollte keine Seite an sie binden, die diese Mitglieder öffnen
können; die Bestätigung nennt, wer sie sind.

## Kontrollen, und wo jede nachgewiesen ist { #controls-and-where-each-is-proved }

Jede Zeile benennt den Mechanismus im Code und den Test oder die Seite, die ihn
festnagelt, oder das Issue, das es tun wird. Eine Zeile, deren letzte Spalte ein
Issue ist, ist eine Lücke und steht als solche da.

| Kontrolle | Mechanismus | Nachgewiesen durch |
| --- | --- | --- |
| Mandantentrennung | `organization_id` auf jeder Tabelle, die einer Organisation gehört, bei jeder Anfrage aus `X-Organization-Id` auf eine Mitgliedschaft aufgelöst; Kindzeilen nur über die Prüfung ihres Elternteils erreichbar | `tests/integration/test_conversation_tenant_isolation.py` und Geschwister; [Berechtigungen](permissions.md) |
| Zugriff auf eine Zeile | Drei Schichten: Deployment-Administrator, Rolle in der Organisation, Grant je Ressource über `resolve_access`. Ein Bedienelement, das der Aufrufer nicht nutzen darf, wird nicht gerendert | Ablehnungstests in `tests/api/`; [Berechtigungen](permissions.md#how-the-layers-combine) |
| Den Chat einer anderen Person lesen | Besitzer, eine ausdrückliche Freigabe oder der App-Administrator des Deployments — nie eine Rolle in der Organisation. Der Chat eines Projekts wird nur über das Projekt gelesen: von allen, die das Projekt sehen dürfen, die Person, die ihn begonnen hat, eingeschlossen, und von niemandem mehr, der es nicht mehr darf. Einen Chat mit Nachrichten aus einem Raum, etwa eine daraus erstellte Aufgabe, lesen nur diejenigen seiner Leser, die in diesem Raum sind, und er hat keinen öffentlichen Link. Conversations haben ihre eigene Prüfung, `ConversationService._may_read`, statt der Grant-Formel | `admin_conversations.py` verlangt `is_app_admin`; `tests/integration/test_conversation_tenant_isolation.py` |
| Zugangsdaten im Ruhezustand | Envelope-Verschlüsselung je Organisation, versionierte Masterschlüssel, Rotation mit Trockenlauf | [Secrets](secrets.md#what-never-happens), vier durch Tests festgenagelte Garantien |
| Inhalte im Ruhezustand | **Von der Anwendung nicht verschlüsselt.** Die Postgres-Daten, `media_data` und das Workspace-Wurzelverzeichnis der Sandbox verlassen sich auf die Platten- oder Volume-Verschlüsselung, die Sie bereitstellen. Ausnahme sind hochgeladene und Chat-Dateien bei `FILE_STORAGE_BACKEND=s3` und `FILE_STORAGE_S3_ENCRYPTION` auf `sse-s3` (der Voreinstellung) oder `sse-kms` unter einem Schlüssel, den Sie halten: Jeder Schreibvorgang bittet den Store dann, sie zu verschlüsseln. Der dritte Modus, `none`, sendet keinen Verschlüsselungs-Header und existiert für einen S3-kompatiblen Store ohne KMS | Sache des Betreibers. [Konfiguration](configuration.md#uploaded-files-at-rest); `agenticos cmd doctor` nennt das Backend, auf dem ein laufendes Deployment steht |
| Auf dem Transportweg, eingehend | HTTPS an Ihrem Proxy; `Strict-Transport-Security`, wenn `ENVIRONMENT=production`; Session-Cookies `httpOnly`, und `secure` aus dem Schema der Anfrage bei Anmeldung und Refresh. Die Route für den Passwortwechsel setzt `secure` nur in einem Produktions-Build | [Deploy](deploy.md#choose-a-reverse-proxy); `frontend/src/app/api/auth/login/route.ts` |
| Auf dem Transportweg, zu den Speichern | `POSTGRES_SSLMODE` und `REDIS_SSL`; `agenticos cmd doctor` meldet, ob die hergestellte Verbindung verschlüsselt war | [Verschlüsselte Verbindungen](configuration.md#encrypted-connections-tls); `tests/integration/test_store_tls.py` |
| Auf dem Transportweg, zu den Providern | HTTPS zu jedem katalogisierten Endpunkt. Eine eigene `base_url` wird ohne Host oder mit Zugangsdaten darin abgelehnt, aber **`http://` wird akzeptiert**, für ein Ollama oder ein Gateway im Netz des Deployments selbst; ein Klartext-HTTP-Profil, das aus diesem Netz hinauszeigt, sendet Prompts und Schlüssel im Klartext. Punkt 4 der Checkliste listet jedes solche Profil | `refused_field("base_url", ...)` im Model-Profile-Service; das Schema ist Sache des Betreibers |
| Secrets in Antworten, Logs, Audit, Exporten | Kein Endpunkt gibt einen Klartext zurück; `SecretStr` überall; Specs referenzieren Secrets per Id | [Secrets](secrets.md#what-never-happens) |
| Personenbezogene Daten in Logs | `app/core/logging.py` redigiert E-Mail-Adressen, JWTs, API-Schlüssel, Bearer-Token, Discord-Interaktions-Token, vollständige Abfragen signierter Discord-Anhangs- und WhatsApp-Medien-URLs, die Medien-ID im Pfad einer WhatsApp-Graph-Abfrage, `password=`-Paare und das geheime Segment einer Adresse - den Link-Schlüssel oder das Inhalts-Token eines Artifacts, das Token einer geteilten Unterhaltung, eines Workflow-Formulars, eines Webhook-Tests, einer Kanalverknüpfung oder einer Einladung oder das Fortsetzungs-Token eines Workflow-Laufs - sowie den Wert eines Query-Parameters, der als Zugangsdatum dient - `visitor` und `token` am Socket des Agent-Widgets, `code`, `state` und `invitation_handle` einer Anmeldung und das `token` eines per E-Mail verschickten Links - aus jedem Log-Record, in API wie Worker, das Access-Log von uvicorn und seine WebSocket-Zeilen eingeschlossen. Eine fehlgeschlagene Datenbankanweisung wird mit ihrem SQL, aber ohne ihre Werte geloggt: Jede Engine verbirgt die Parameter einer Anweisung, und der Filter redigiert die `DETAIL:`-Zeile, die Postgres anhängt, und den Wert, den ein Fehler über einen ungültigen Wert zitiert. Die ganze `DETAIL:`-Zeile entfällt, sodass auch nicht personenbezogene Diagnosen darin verborgen sind, etwa die Prozess-IDs eines Deadlocks. Dieselben Segmente und Werte werden in Logfire-Spans und den Endpunkt-Argumenten, die sie mitführen, redigiert, bevor ein Span kopiert oder ausgegeben wird. Die mitgelieferten Konfigurationen für Traefik und Nginx lassen den Pfad, den Query-String und den `Referer` im Access-Log des Proxys weg. Ein Discord-Aufruf, der sich mit einem Interaktions-Token in seiner URL ausweist, wird nicht getraced | `tests/test_logging.py`, `tests/test_logfire_redaction.py`; der Worker installiert es in `app/worker/__main__.py`, jeder Kindprozess der Ingestion in `app/worker/child.py` (#440); [Deploy](deploy.md#choose-a-reverse-proxy) |
| Personenbezogene Daten, die das Model erreichen | Die Capability `guardrails` redigiert IBANs, Kartennummern, US-Sozialversicherungsnummern, Telefonnummern und E-Mail-Adressen aus Prompts, Antworten, Tool-Ergebnissen und Tool-Argumenten, sofern konfiguriert | [Capabilities](reference/capabilities.md); ihre Tests unter `tests/` |
| Personenbezogene Daten in einer Fehlerspalte | `rag_documents.error_message` und Verwandte halten Stufe und Klasse fest, nie den Text des Kunden | `app/services/rag/failures.py` (#423) |
| Rechenschaft | Audit-Einträge teilen die handelnde Transaktion und scheitern geschlossen; Impersonation nennt beide Personen; Massenexporte werden festgehalten | [Governance](governance.md#audit) |
| Audit-Export | `GET /audit/export`, CSV oder JSONL über ein Fenster, auf `audit:read` gegated und in der Spur selbst festgehalten | [Governance](governance.md#audit) (#1422) |
| Manipulationsnachweis der Spur | Jeder Eintrag gehört zu einer Hash-Kette je Organisation, und jede Kette trägt einen Checkpoint auf ihrem höchsten Stand, damit ein umgeschriebener Eintrag, ein gekapptes Ende und eine gelöschte Kette allesamt erkennbar sind. `agenticos cmd audit-verify` läuft sie ab und endet bei einem Bruch mit einem Exit-Code ungleich null | [Governance](governance.md#audit) (#1622, #1648). Erkennung, keine Verhinderung: wer die Zugangsdaten der Datenbank selbst hat, schmiedet eine Kette neu oder entfernt den Trigger, der den Checkpoint schützt |
| Traces | `observability.content` je Agent: `full` zeichnet alles auf, `none` nur Zeit, Tokens, Kosten und Tool-Namen, und ein Spezialist dieses Agents erbt den Modus | [Umgebungen](environments.md) (#1413); ein `redacted`-Dazwischen wurde verworfen, [#1616](https://github.com/vstorm-co/agenticos/issues/1616) |
| Aufbewahrung nach Zeitplan | Je Organisation und je Klasse — Gespräche mit ihren Dateien und den aus ihrem Verlauf ausgelagerten Medien, Runs und Manifeste, Workspaces, das Gedächtnis von Agenten, hochgeladene Dokumente und Audit — innerhalb einer deploymentweiten Vorgabe, Obergrenze und Audit-Untergrenze. Ein täglicher Sweep löscht hart und hält Zähler fest, nie Inhalte. Receipts, zugestellte Outbox-Zeilen und die History der Virtual Tables werden im selben Lauf bereinigt, mit Fristen für das ganze Deployment statt je Organisation. Backups und alles bereits an einen externen Collector Geschickte liegen außerhalb. `notifications` gehört nicht zu diesen Klassen: Es wird stattdessen nach einem eigenen festen Zeitplan geräumt — eine _gelesene_ Zeile nach 90 Tagen, jede Zeile nach einem Jahr in jedem Fall. `announcements` selbst sind ausgenommen, sodass das Gesendete über die Audit-Spur beantwortbar bleibt, nachdem seine Zustellungen gealtert sind Generierte Medien haben ebenfalls ihre eigene Frist `GENERATED_MEDIA_RETENTION_DAYS`. | [Aufbewahrung](governance.md#retention); `test_retention.py`, `tests/integration/test_retention_sweep.py`; der Notification-Sweep ist `tests/integration/test_notification_retention.py` (#1598, Decision 8); `test_generated_media.py`, `tests/integration/test_generated_media.py` |
| Löschung einer Person | Die Kontolöschung bereinigt, was sie blockieren würde, löst die Anhang-Bytes nach dem Commit und räumt weg, was keine Kaskade erreicht - die Notizen, die Agents über die Person geschrieben haben, ihre Plattform-Identitäten, ihre Workspaces. Die Löschung des Gedächtnisses ist ebenfalls ein eigener Aufruf | [Was eine Löschung erreicht](#what-deletion-reaches) für das bewusst Aufbewahrte; `test_personal_data.py` |
| Zugang zu den eigenen Daten | Eine Person liest unter Einstellungen → Gedächtnis alles, was jeder Agent hier über sie aufgeschrieben hat, und kann eine Notiz stilllegen, wiederherstellen oder löschen. Den Speicher _einer anderen Person_ zu lesen steht allein der Deployment-Administratorin zu - keiner Organisationsrolle - und wird mit Akteurin, Tenant, Person und Begründung auditiert, nie mit Inhalt | [Lesen und löschen](reference/capabilities.md#reading-it-and-erasing-it); `test_memory_self_service.py`. Alles andere, was über sie gehalten wird, kommt aus `GET /me/data/export` zurück, begrenzt und auditiert (#1421) |
| Unternehmensidentität | Google-Anmeldung, Passwörter, generisches OIDC gegen den Provider, den Sie ohnehin betreiben - allein per Discovery aus `OIDC_ISSUER` konfiguriert - und Ihr eigenes Verzeichnis über LDAP oder Kerberos. Adresse, Anzeigename und stabile Kennung aus dem Verzeichnis werden am Konto gehalten; seine Gruppen werden bei jeder Anmeldung gelesen und nicht gespeichert, nur die Mitgliedschaften, die die Zuordnungen der Organisationen daraus machen. Kein SAML, kein SCIM | [Verzeichnisanmeldung und Gruppen](directory.md); `OIDC_ISSUER`, `LDAP_URL` |
| Die Kontrollmatrix, die eine Sicherheitsprüfung liest | [Sicherheit](security.md#controls-matrix) ordnet jeder Kontrolle ihren Mechanismus und den Test zu, der ihn hält, im Rahmen von HIPAA §164.312 und SOC 2 CC6–CC8; diese Seite und [Einführen](rollout.md#what-your-security-review-will-ask) sind der Rest | [Sicherheit](security.md) (#1412) |
| Öffentliche Oberflächen | Der Besucherschlüssel einer gehosteten Seite ist zufällig, nie aus der Person abgeleitet; Einlass und Uploads sind je Adresse ratenbegrenzt, die Adresse liegt für die Dauer des Fensters in einem Redis-Schlüssel und sonst nirgends | [Kanäle](channels.md#a-hosted-page) |
| Rechtliche Hinweise | Die eigenen AGB- und Datenschutz-URLs des Deployments ersetzen die eingebauten Seiten | [Das Deployment](deployment.md#identity) |

### Traces { #traces }

Die Spans eines Agenten enthalten seinen Namen. Bei vollständigen Traces enthält `user.id` die UUID des Mitglieds, das den Lauf gestartet hat, auch bei delegierten Aufrufen. Bei anonymen Besuchern, Läufen im Namen des Agenten und bei `content: none` entfällt das Attribut. AgenticOS ignoriert eingehenden Trace-Kontext und sendet kein Baggage in ausgehenden HTTP-Headern.

`instrument_pydantic_ai()` läuft mit dem Standard der Bibliothek, ein Span hält
also die Nachricht des Benutzers, die Antwort des Models und jedes Tool-Argument
und -Ergebnis. Mit ungesetztem `LOGFIRE_TOKEN`, ohne `observability`-Token auf
irgendeinem Spec und ohne `logfire_token_secret_id` auf irgendeinem Environment
wird nichts gesendet, und die Trace-Id wird trotzdem lokal festgehalten. Ein
Deployment, das Traces ohne den Inhalt braucht, setzt `observability.content` des
Agents auf `none`: aufgezeichnet werden Zeit, Tokens, Kosten und Tool-Namen, und
kein Nachrichtentext verlässt die Maschine — und ein Spezialist dieses Agenten
erbt den Modus, ob sein Autor ihn inline geschrieben oder das Model des Runs ihn
erfunden hat.

Einen dritten Modus dazwischen gibt es nicht. Ein durch einen PII-Filter
bereinigter Export ist eine Zusicherung, die niemand prüfen kann — ein
Identifikator, den der Filter übersieht, ist bereits draußen, und der Betreiber
glaubt das Gegenteil —, die Wahl steht also bewusst zwischen dem ganzen Inhalt
und keinem ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)).

### Was das Löschen erreicht { #what-deletion-reaches }

Löschen ist das, was das Produkt heute tut, wenn jemand darum bittet; geplante
Aufbewahrung ist [#1420](https://github.com/vstorm-co/agenticos/issues/1420).

| Aktion | Entfernt | Lässt zurück |
| --- | --- | --- |
| `DELETE /conversations/{id}` (der Besitzer) | Die Conversation, ihre Nachrichten, Tool-Aufrufe, Bewertungen, Freigaben, `chat_files`-Zeilen und die darin gemachten Wissenssuchen per Kaskade - darunter das Transkript eines Sprachanrufs, da seine Züge Nachrichten sind; die Anhang-Bytes unter `MEDIA_DIR`, vor dem Löschen eingesammelt und nach dessen Commit gelöst; die aus diesem Thread ausgelagerten Medienobjekte per Präfix; ein Container-Workspace über `purge_for_conversation`; die daraus generierten Dataset-Entwürfe, die noch auf eine Entscheidung warten In diesen Gesprächen erzeugte Bilder, Sprache und Videos werden mit ihren Zeilen gelöscht; ein in derselben Transaktion eingereihter Job entfernt ihre Dateien. | Run-Zeilen und Manifeste, die die Conversation benannten, behalten ihre Prompt-Kopie; eine `voice_calls`-Zeile behält ihre Zeiten und Kosten, mit geleerter Verknüpfung zur Conversation. Daraus kopierte Dataset-Fälle behalten ihren Text, jede Verbindung zur Conversation, ihrem Run und ihren Nachrichten wird gelöscht - der Text kann weiterhin personenbezogene Daten enthalten, die jemand geschrieben hat, und verschwindet, wenn diese Person gelöscht wird. Bereits aus diesen Fällen erzeugte Eval-Ergebnisse behalten die aufgezeichneten Antworten und Aufrufe. Daraus abgezweigte Conversations behalten ihre kopierten Nachrichten und Tool-Aufrufe, mit geleerter Verknüpfung, und erzeugte Bilder laden darin nicht mehr; die Aufbewahrungsfrist einer Abzweigung läuft ab ihrer Erstellung |
| `DELETE /projects/{id}` (`projects:edit`) | Den Container des Projekts und jede Datei darin; die Chats, deren Starter sein Konto gelöscht hat und die nur noch das Projekt erreichte, mit allem, was das Löschen einer Conversation entfernt; die aus diesen Chats generierten Dataset-Entwürfe, die noch auf eine Entscheidung warten | Seine übrigen Chats, als gewöhnliche Chats außerhalb eines Projekts behalten. Dataset-Fälle, die aus einem entfernten Chat kopiert wurden, behalten ihren Text, ohne jede Verbindung zum Chat, seinem Run und seinen Nachrichten |
| `DELETE /memory/person/{user_id}` (die Person oder `members:manage`) | Jede `agent_memory_files`-Zeile, die auf die Person geschlüsselt ist, über alle Agents der Organisation hinweg, jeden festgehaltenen Claim im Bereich der Person und die daraus weitergegebenen Kopien; den Conversation-Text, die Fakten, Notizen und Anfragen in den Manifesten der Speicherpflege- und Tagesbriefing-Runs, die für die Person liefen. Ein Run, der vor dem Löschen begann oder während es noch committet wurde, auch einer, der auf eine Freigabe wartet, schreibt nichts mehr in das Gedächtnis der Person, und ein späteres Tagesbriefing liest nur die Anfragen, die danach gestellt wurden. Der Schutz der Transaktionsreihenfolge funktioniert auch ohne Zugriff auf PostgreSQL-Kontrolldaten. Nach einem Neustart oder einer Wiederherstellung der Datenbank muss vor dem Schreiben ins Gedächtnis ein neuer Run beginnen; ältere Snapshots erlauben keine Schreibzugriffe. Runs ohne aufgezeichneten Snapshot werden nach jeder relevanten Löschung blockiert. Es entfernt auch die ersten Nachrichten und die Vorschläge, die Tagesbriefings für die Person in der Organisation geschrieben haben; die Befunde einer Beobachtung (Watch) bleiben | Notizen, die auf einen Gruppenchat geschlüsselt sind, in dem die Person gesprochen hat |
| `DELETE /users/me` (eigenes Konto nach Identitätsbestätigung)<br>`DELETE /users/{id}` (Administrator) | Das Konto, seine Sessions, seine persönliche Organisation und persönliche Collections samt Vektortabellen und Dateien per ausdrücklichem Teardown; Conversations außerhalb eines Projekts und Chat-Dateien per Kaskade; deren Bytes, nach dem Commit gelöst; und was keine Kaskade erreicht - die Notizen und Claims, die Agents über die Person festgehalten haben (`owner_key` ist ein String, kein Fremdschlüssel), und der Conversation-Text, die Fakten, Notizen und Anfragen in den Manifesten der Speicherpflege- und Tagesbriefing-Runs, die für sie liefen, ihre Plattform-Identitäten, ihre nutzergebundenen Workspaces, die Wissenssuchen jedes Runs, den sie gestartet hat, auch in einem Projekt-Chat, die Kopie einer Antwort, die ein Eval-Score aus einem ihrer Runs aufbewahrt hat, die aus ihren eingegebenen Fragen, ihren Gesprächen oder Runs generierten Dataset-Entwürfe, die noch auf eine Entscheidung warten; der Text der Dataset-Fälle, deren Frage sie gestellt hat, in jeder Version, auch nachdem die Conversation gelöscht ist, mit den Antworten und Aufrufen, die Eval-Runs für diese Fälle aufgezeichnet haben, den Nachrichten in den Manifesten der Runs des Agents und des Bewerters, die sie beantwortet haben, und den Argumenten der Aufrufe, die diese Runs zurückgehalten haben; ihre Züge im früheren Verlauf der Fälle anderer Personen, mit den Antworten des Agents darauf; ihre als Notiz eines Falls aufbewahrten Kommentare; die Zitate des Authoring-Assistenten von ihr; und die Entwürfe der Wissenslücken-Themen, die ihre Suchen enthalten In diesen Gesprächen erzeugte Bilder, Sprache und Videos werden mit ihren Zeilen gelöscht; ein in derselben Transaktion eingereihter Job entfernt ihre Dateien. | Audit-Einträge, die die Actor-Id und bei manchen Aktionen die E-Mail nennen - bewusst aufbewahrt, denn ein Eintrag ohne seinen Actor ist schlimmer als einer, der ein gelöschtes Konto nennt. Der Benutzername des Identitätsanbieters, den das Konto hielt, in `oidc_usernames` ohne Konto, damit er nie das Matrix-Konto eines anderen verknüpft. Nachrichten in Conversations, die jemand anderem gehören oder in Räumen, und die Projekt-Chats, die die Person begonnen hat - für das Team behalten, ohne Urheber; ihre Nachrichten darin erscheinen als die eines ehemaligen Mitglieds. Dataset-Fälle, die aus ihren Conversations oder Runs kopiert wurden - mit der Markierung **Nach Löschung anonymisiert** und ohne jede Verbindung zu ihr behalten, damit ihr Kurator sie umschreiben oder entfernen kann; bis dahin lässt ein Eval-Run sie aus. Ein Fall, der geschrieben wurde, bevor Fälle festhielten, wer gefragt hat, und dessen Conversation schon davor gelöscht wurde, behält seinen Text. Ein Fall aus dem Run einer anderen Person, den sie nur bewertet hat, behält Frage und Antwort Erzeugte Medien ohne Gespräch sind keiner Person zugeordnet und verfallen nach sieben Tagen. |
| Ein Dokument oder eine Collection löschen | Die Zeilen, die Vektortabelle (oder nur die Chunks der Collection, solange eine andere Collection oder Chunks, die keiner Collection gehören, die Tabelle halten) und die gespeicherte Datei, über einen dauerhaften Flow nach dem Commit; die Parse-Kopie unter `_rag_tmp`, wenn das Dokument gelöscht wird oder sein Ingest-Job das nächste Mal läuft, sonst durch den stündlichen Sweep, sobald die Kopie eine Stunde alt ist - binnen etwa zwei Stunden nach dem Upload. Eine Kopie bleibt, solange ihr Dokument noch verarbeitet wird | Nichts, sobald der Flow gelaufen ist, außer Alt-Chunks ohne vermerkte Collection, die bis zum Löschen der Tabelle bleiben können, solange eine andere Collection oder Inhalt eines Operators sie hält; die Zählstände in `sync_logs` bleiben |
| Eine Organisation löschen | Alles, was auf sie gescoped ist, mit demselben aufgeschobenen Abbau - ihre erzeugten Medien per Präfix, einschließlich der Dateien, die geschrieben wurden, bevor sie erfasst wurden | Persönliche Collections, die die Id lediglich mitführten |

Ein Raum lässt sich nicht löschen; sein Eigentümer archiviert ihn. Seine Nachrichten, Lesemarken und was Agents über ihn behalten haben (Memory mit dem Schlüssel `room:web:<Raum-Id>`) bleiben, archiviert oder nicht, bis die [Aufbewahrung](governance.md#retention) der Organisation sie wegen ihres Alters löscht, wie andere Conversations und Agent-Memory, oder bis die Organisation gelöscht wird.

Das Löschen eines Kontos nimmt die Person zuerst aus jedem Raum: Ein Raum, dessen Eigentümer sie war, geht an die Person, die nach ihr als Erste beigetreten ist, oder wird archiviert, wenn niemand mehr darin ist. Was sie in einem Raum geschrieben hat, bleibt und wird als Nachricht eines ehemaligen Mitglieds gezeigt.

Kanalnachrichten speichern nur den Text des Absenders. Autorenbezeichnungen werden unmittelbar vor der Modellanfrage aus Kanalidentitäten aufgelöst, außerhalb der Systemanweisungen. Konsole, Kopieren, Anheften und Kurzbefehle erhalten den reinen Text. Gespeicherte Verläufe und pausierte Runs behalten opake Identitätsreferenzen; Manifeste lassen die eingefügten Kanalreferenzteile aus. Die Kontolöschung entfernt dessen Kanalidentitäten, sodass spätere Anfragen die Plattformbezeichnungen der Person nicht mehr auflösen können. Geteilte Nachrichtentexte bleiben erhalten.

Beim Löschen eines Kontos bleiben die Daten gemeinsamer Organisationen
erhalten. Private Zugangsdaten, die die Person in einer gemeinsamen Organisation
hinterlässt, werden nach deren Vault-Berechtigungen verfügbar. Wer Zugangsdaten
privat halten möchte, entfernt sie vor dem Löschen des Kontos aus dem Vault.

Keines davon erreicht ein Backup. Eine Wiederherstellung bringt zurück, was
gelöscht wurde, der Backup-Ablauf gehört also zur Aufbewahrungsrichtlinie und
wird mit ihr zusammen niedergeschrieben.

### WhatsApp-Kunden { #whatsapp-customers }

Eine [öffentliche Leitung](channels.md#whatsapp-public-line) beantwortet Personen,
die niemand mit einem Konto verknüpft hat, und hält deshalb personenbezogene Daten
von Menschen, die keine Mitglieder sind.

- **Die Telefonnummer** (`whatsapp_customers.phone`) wird geschrieben, wenn ein
  nicht verknüpfter Absender als Fremder zugelassen wird, und gelöscht, wenn er ein
  Konto verknüpft. Wer `channels:manage` hat, sieht sie in der Kundenansicht
  vollständig und kann danach suchen. Die Suche sendet die Nummer im Request-Body,
  und ein Request-Trace schwärzt jedes Body-Feld namens `phone`, die Nummer gelangt
  also nicht in einen Trace.
- **Es gibt keine automatische Aufbewahrungsfrist.** Eine Kundenzeile bleibt, bis
  jemand den Kunden vergisst oder der Bot, die Organisation oder der Run, zu dem sie
  gehört, gelöscht wird.
- **Dateien von Fremden** gehören dem Mitglied, das die Bindung angelegt hat, und
  folgen der Löschung seines Kontos.

**Diesen Kunden vergessen** (oder `channel-forget-customer`) löscht einen Kunden
über alle WhatsApp-Bots der Organisation. Es bricht seine geparkten Runs ab, löscht
offene Genehmigungsbenachrichtigungen und schwärzt Argumente, Kontext und Notiz
jeder Genehmigung seiner Runs. Es löscht die Manifeste dieser Runs, was die
Kontolöschung nicht tut, und Rückgabe-Jobs, die nicht laufen. Ihre Sandboxes werden
nach dem Commit entfernt. Die Genehmigungen werden ohne einzelnen Audit-Eintrag als
abgelaufen markiert; der eine Audit-Eintrag zur Löschung enthält nur Zahlen.

Was es nicht erreicht:

- **Die Audit-Kette** behält die Einträge, die beim Anfragen oder Entscheiden von
  Genehmigungen geschrieben wurden.
- **Tabellenzeilen, die ein Agent** für den Kunden schrieb: Eine Zeile hat keinen
  Verweis auf den Kunden, sie lässt sich also nicht finden.
- **Frühere Runs eines Mitglieds** aus der Zeit, in der das Chat-Konto verknüpft war.
- **Ein laufender Turn** im Moment der Löschung. Er endet oder scheitert gegen die
  gelöschte Unterhaltung, und die nächste Nachricht des Kunden beginnt neu.
- **Ein laufender Zustell-Job**, der bis zur Aufbewahrungsbereinigung der Jobs
  überlebt.
- **Redis**, wo ein Deduplizierungsschlüssel 15 Minuten lebt.
- **Logfire und Meta**, die behalten, was sie erhalten haben, nach eigener
  Aufbewahrung, sowie **Backups**.

## Was ein Deployment entscheiden und beschaffen muss { #what-a-deployment-has-to-decide-and-obtain }

Die Software kann nichts davon liefern. Jedes ist ein Nachweis, den die Prüfung
verlangen wird, und etwas anderes als die technische Fähigkeit, die ihn möglich
macht.

- **Ein Auftragsverarbeitungsvertrag mit jedem konfigurierten
  Unterauftragsverarbeiter** — jedem Provider, den eine Zeile in
  `model_profiles` oder `organization_secrets` benennt, dem Embedding-Provider,
  LlamaCloud, falls eine Collection es nutzt, dem Suchanbieter, den die `method`
  eines Agents benennt, Logfire, dem SMTP-Relay und Google, falls
  die Anmeldung aktiviert ist.
- **Eine Erklärung zum Datenstandort je Provider**, abgeglichen mit der
  `base_url`, die jedes Profil tatsächlich nutzt. Ein Provider mit EU-Endpunkt
  ist nur dann in der EU, wenn das Profil es sagt.
- **Ein Trainingsausschluss je Provider**: die Kontoeinstellung oder
  Vertragsklausel, unter der API-Daten nicht zum Training verwendet werden. Die
  eigene Position der Plattform ist ein Satz — sie trainiert nichts — und der
  Rest ist deren Sache.
- **Ein Auftragsverarbeitungsvertrag mit Vstorm**, nur wenn Vstorm das
  Deployment betreibt.
- **Ein Aufbewahrungsplan** für Conversations, Dateien, Memory, Dokumente, Runs
  und Audit, und daneben der Backup-Ablauf. Bis
  [#1420](https://github.com/vstorm-co/agenticos/issues/1420) einen erzwingt,
  ist Aufbewahrung manuelles Löschen.
- **Platten- oder Volume-Verschlüsselung** auf dem Datenbank-Host, dem
  Media-Volume und dem Sandbox-Host, da die Anwendung Inhalte nicht selbst
  verschlüsselt — und eine Egress-Regel auf dem Sandbox-Host, wenn Agents
  Kommandos ausführen dürfen.
- **Die Rechtsseiten**, auf die das Deployment verlinkt, und wer eine Auskunfts-
  oder Löschanfrage beantwortet. Die Mechanismen stehen hier - `GET
/me/data/export` und die Kontolöschung - aber wer die Anfrage entgegennimmt und
  in welcher Frist, ist Sache des Verantwortlichen.

## Ein Deployment prüfen { #verifying-one-deployment }

Wiederholbare Prüfungen, vom Host aus, gegen das laufende Deployment. Jede gibt
Fakten aus, die die Prüfung anhängen kann; keine gibt ein Zugangsdatum oder die
Daten einer Person aus. Führe die folgenden Befehle in einem Quellcode-Checkout
aus `backend/` mit der Konfiguration des Deployments aus:

```bash
# 1. Läuft es überhaupt, und sind die Verbindungen zu den Speichern
#    verschlüsselt? `postgres` meldet den TLS-Zustand der Verbindung, die der
#    Doctor selbst aufgebaut hat.
uv run agenticos cmd doctor

# 2. Jedes versiegelte Zugangsdatum öffnet sich weiterhin unter den
#    konfigurierten Master Keys.
uv run agenticos cmd vault-rotate --dry-run

# 3. Die Hash-Ketten der Audit-Spur und ihre Checkpoints, neu berechnet. Endet
#    mit einem Exit-Code ungleich null, wenn eine Kette verändert wurde.
uv run agenticos cmd audit-verify

# 4. Alles, was dieses Deployment tatsächlich konfiguriert hat: die
#    Einstellungen, die entscheiden, was hinausgeht, jeden Provider und
#    Endpunkt, den ein Agent erreichen kann, die gehaltenen Zugangsdaten nach
#    Zweck, die Collections und wer sie einbettet, die Server im eigenen Netz,
#    die MCP-Server, Trigger-Portale, Sync-Quellen und Channel-Bots, die
#    Capabilities, die eine eigene Adresse erreichen, wohin Runs getraced werden
#    und wie viel Inhalt ein Span trägt, wie viel jedes Speichers eine
#    Aufbewahrungsfrist erfassen würde, und die Dateien unter `MEDIA_DIR`, auf
#    die keine Zeile mehr zeigt.
uv run agenticos cmd data-protection-report --older-than 365
```

Rufe bei einem Compose-Deployment die installierte CLI direkt auf; das
Laufzeit-Image enthält kein `uv`. Führe die Befehle im Deployment-Verzeichnis
mit denselben Compose-Dateien, derselben Umgebungsdatei und denselben
Projektoptionen wie der laufende Stack aus:

```bash
docker compose exec app agenticos cmd doctor
docker compose exec app agenticos cmd vault-rotate --dry-run
docker compose exec app agenticos cmd audit-verify
docker compose exec app agenticos cmd data-protection-report --older-than 365
```

Punkt 4 ist der, den man anhängt. Er gibt Konfiguration und Zählungen aus und
niemals Inhalt: keinen Nachrichtentext, kein Dokument, keinen Secret-Wert und
keinen Hinweis darauf, und eine Einstellung, die ein Zugangsdatum hält, wird als
gesetzt oder ungesetzt gemeldet statt ausgegeben.

`--older-than` ist die betrachtete Aufbewahrungsfrist in Tagen, und die letzte
Spalte seiner Aufbewahrungstabelle zählt die Zeilen, die davor angelegt wurden.
Der tägliche Job `apply-retention` bereinigt bereits jede Organisation nach
ihren eigenen [Aufbewahrungsfristen](governance.md#retention), misst einige
Klassen ab der letzten Aktivität statt ab der Anlage, und `embed_visitors` und
`app_admin_audit_logs` erreicht kein Sweep. Eine dort gezählte Zeile ist also
nicht unbedingt eine, die eine Frist entfernen würde; die Notiz der Tabelle
sagt, welche Speicher der Sweep erreicht.

Sein letzter Abschnitt zählt die Bytes, die keine Zeile mehr benennt. Das Löschen
einer Konversation oder eines Kontos löst deren Anhänge jetzt nach dem Commit, so
dass dieser Weg nichts mehr hinzufügt; was er noch findet, stammt aus der Zeit vor
diesen Löschungen oder aus einem Lösen, das ein Best-Effort-Sweep nicht zu Ende
gebracht hat.

Das Parse-Arbeitsverzeichnis ist ausgenommen - es hat von
vornherein keine Zeile; der stündliche Job `sweep-rag-scratch` entfernt eine
Kopie, deren Dokument fehlt oder nicht mehr verarbeitet wird.

Erzeugte Medien werden gezählt, seit `generated_media`
jede Datei festhält, daher ist, was unter einem Verzeichnis `generated_<org>`
erscheint, meist eine Datei, die vor dieser Tabelle erzeugt wurde und nur mit
ihrer Organisation geht. Es kann auch eine Datei sein, deren Lösen nach dem
Löschen ihrer Zeile fehlschlug, oder eine, die noch gespeichert wird, bevor ihre
Zeile geschrieben ist. Alles andere, was dort gezählt wird, sind Bytes, die das
Produkt nicht mehr findet und nicht löschen kann. Er meldet ein Verzeichnis und eine Zahl statt eines Dateinamens, denn ein
gespeicherter Pfad behält den Namen, unter dem die Datei hochgeladen wurde.

Zwei Abschnitte werden aus dem gelesen, was läuft, und nicht aus einer Tabelle.
**Capability-Ziele** listet die an einen Agenten gebundenen Capabilities auf, die
eine eigene Adresse erreichen - `web_research` sucht ohne jedes Zugangsdatum über
DuckDuckGo und damit ohne Zeile irgendwo sonst im Bericht - und **Tracing** wird
aus jeder lauffähigen Version gelesen: der Standardversion und der, die jede
benannte [Umgebung](environments.md) anheftet, denn ein Run über diese Umgebung
nutzt die Observability jener Version und nicht die der Standardversion.

Was kein Befehl erzeugen kann, ist die andere Hälfte dieser Seite: die
Vereinbarungen, Standorte und Trainingsausschlüsse des vorherigen Abschnitts.
Hänge sie neben die Ausgabe.

## Offene Bedingungen für eine erste Einführung { #open-conditions-for-a-first-rollout }

Festgehalten für das Deployment, für das diese Seite geschrieben wurde, und wahr
für jedes Deployment, bis jede von ihnen geschlossen ist.

**Im Code, und bleibend:**

- Traces tragen vollen Inhalt, sofern ein Agent `observability.content` nicht auf
  `none` setzt. Ein gefiltertes Dazwischen gibt es nicht und wird es nicht geben:
  ein teilweise bereinigter Export ist eine Zusage, die niemand prüfen kann
  ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)).
- **Inhalte im Ruhezustand gehören dem Betreiber.** Nachrichtentexte, Dokumente
  und ihre Vektoren sowie Sandbox-Workspaces sind gewöhnliche Spalten und
  Dateien; der Vault versiegelt Zugangsdaten, nicht Inhalte. Hochgeladene Dateien
  können in einen S3-kompatiblen Store gehen, der sie serverseitig verschlüsselt,
  aber Datenbank und Medien-Volume schützt die Platten- oder
  Volume-Verschlüsselung - oder gar nichts.
- **Ein Raum lässt sich nicht löschen.** Archivieren blendet ihn aus, löscht
  aber nichts: Seine Nachrichten und was Agents über ihn behalten haben, bleiben,
  bis die Aufbewahrungsfrist der Organisation sie löscht oder die
  Organisation gelöscht wird ([#3902](https://github.com/vstorm-co/agenticos/issues/3902)).

**Geschlossen, und oben statt hier beantwortet:** der Manipulationsnachweis der
Audit-Spur (#1622, #1648), der Trace-Inhaltsmodus je Agent und sein Erben durch Spezialisten (#1413, #1699), das Tracing in dem Prozess, der einen
gefeuerten Agent ausführt (#1700), die
Kontrollmatrix für HIPAA und SOC 2 unter
[Sicherheit](security.md#controls-matrix) (#1412), Löschung und Export der Daten
einer Person (#1421), das S3-Backend mit serverseitiger Verschlüsselung (#1423)
und generisches OIDC-Sign-in (#1419). Traces haben kein gefiltertes
Dazwischen und bekommen keines
([#1616](https://github.com/vstorm-co/agenticos/issues/1616)); für ein
Deployment, das keinen Inhalt exportieren darf, ist `none` die Antwort.

**Im Deployment, von seinem Betreiber entschieden:** die Vereinbarungen,
Standorte, Trainingsausschlüsse, der Aufbewahrungsplan, die Backup-Frist, die
Plattenverschlüsselung, der Sandbox-Ausgangsverkehr und die Rechtsseiten des
vorherigen Abschnitts. Jedes davon ist der Nachweis, den
`data-protection-report` bewusst nicht erzeugt.

Eine Prüfung, die jede Zeile oben entweder geschlossen oder schriftlich
akzeptiert vorfindet, hat, was diese Seite ihr geben kann. Der Rest gehört dem
Deployment.

## Bereitstellungsdiagnose { #deployment-diagnostics }

Der Kollektor erhält Installationszustand, Nutzungsbereiche, gruppierte
Fehlerzähler (eine Komponente, ein geschlossener Fehlercode und eine Anzahl, nie
Ausnahmetext) und pseudonyme Vordergrundaktivität, die jeder angemeldete Browser
oder jede App direkt an ihn sendet. Berichte sind standardmäßig aktiviert, auch
nach Upgrades mit alter `.env`, und der Standard-Kollektor ist eine entfernte
Adresse, `https://analytics-agenticos.testapp.ovh`. Die
[Diagnosekonfiguration](configuration.md#diagnostics) beschreibt Felder,
Aufbewahrung, wie Sie ihn auf einen eigenen Kollektor richten und wie Sie ihn mit
`DIAGNOSTICS_ENABLED=false` abschalten.

## Daten der iMessage-Bridge { #imessage-bridge-data }

Der optionale iMessage-Kanal überträgt Nachrichtentext und ausdrücklich angehängte Dateien über den konfigurierten BlueBubbles-Mac der Organisation und Apple Nachrichten. Auf dem Mac und im Apple-Konto können weitere Kopien verbleiben. AgenticOS speichert verknüpfte Adressen, Kanalunterhaltungen, Durchläufe und Uploads gemäß den bestehenden Aufbewahrungs- und Löschregeln für Kanäle; eine Löschung hier entfernt keine Kopien auf dem Mac oder in Nachrichten. Private Benachrichtigungen benötigen ein ausdrücklich gewähltes Ziel; Gruppen übernehmen keinen privaten Profilspeicher.

Serverpasswort und separates Callback-Geheimnis liegen verschlüsselt im Tresor. Der HTTP-Client verbirgt das Passwort in sichtbaren Anfrageadressen; die Bridge erhält dennoch ihren erforderlichen Authentifizierungsparameter. Ihr Betreiber muss daher eigene Protokolle und Netzwerk schützen.

## Copilot OAuth { #copilot-oauth-storage }

Persönliche Copilot-OAuth-Token liegen im bestehenden benutzerverschlüsselten Modellspeicher, ohne Organisationsschlüsselersatz. Geräteautorisierung ist an Eigentümer, Mandant und Agent gebunden und läuft in Redis ab; Token erscheinen weder in API-Antworten noch Auditdetails. Neue Anmeldung, Schlüsselwechsel und Trennen ändern eine Datenbankgeneration in derselben Transaktion. Diese Metadaten bleiben nach Schlüssellöschung zur Abwehr älterer Freigaben bestehen, erscheinen ohne Generationswert im persönlichen Datenexport und werden mit Mitgliedschaft oder Benutzer gelöscht. Trennen entfernt lokale Zugangsdaten; widerrufen Sie die OAuth-App separat in GitHub.
