---
source_sha: "f5ada597e572"
---

# Sicherheit { #security }

Diese Seite ist das, was eine Sicherheitsprüfung im Zuschnitt von HIPAA oder
SOC 2 ausgehändigt bekommt: die Vertrauensgrenzen, welche Daten das Deployment
verlassen und an wen, was wo verschlüsselt ist, und eine Kontrollmatrix, die für
jede Kontrolle den Mechanismus in diesem Code benennt, der sie erfüllt, und den
Test, der sie hält.

Sie beschreibt, was **ist**, nicht was schön wäre. Eine Zeile ohne Mechanismus
sagt das und verlinkt das Issue, das ihn bauen würde. Wie man eine Schwachstelle
meldet und wie die Härtungs-Checkliste für die Produktion aussieht, steht in
[`SECURITY.md`](https://github.com/vstorm-co/agenticos/blob/main/SECURITY.md) im
Wurzelverzeichnis des Repositorys; diese Seite ist alles andere, in einer Kopie.

Zwei benachbarte Seiten beantworten die Fragen, die eine Prüfung als Nächstes
stellt, und werden hier nicht wiederholt: [Datenschutz](data-protection.md) dazu,
wo personenbezogene Daten liegen, was eine Löschung tatsächlich erreicht und
welche Lücken noch offen sind, und [Lizenzen](licenses.md) zu jeder
Drittkomponente, die die Images ausliefern.

## Bedrohungsmodell { #threat-model }

Die Plattform ist selbst gehostet und mandantenfähig. Die Entwurfsannahme ist,
dass die Infrastruktur des Betreibers vertrauenswürdig ist und jede Anfrage in
sie hinein nicht — die Grenzen, auf die es ankommt, sind also jene, die eine
Anfrage auf ihrem Weg zu den Daten überschreitet.

| Grenze | Was sie überschreitet | Auf der anderen Seite vertrauenswürdig? |
|---|---|---|
| Browser → BFF (die Next.js-Route-Handler) | Ein Session-Cookie, der Organisations-Header, Formulareingaben | Nein — aber das BFF prüft das Cookie nicht: es liest das `httpOnly`-`agenticos_access_token` und reicht es als Bearer-Header weiter (`frontend/src/lib/platform-proxy.ts`). Es ist eine Grenze, die ein Credential weiterreicht; die Prüfung ist Aufgabe der API |
| BFF → API (FastAPI) | Ein an eine DB-Session gebundenes JWT, der Header `X-Organization-Id` | Nein — das Token wird pro Anfrage geprüft, die Session auf Widerruf kontrolliert und die Organisation aus dem Token aufgelöst |
| API → PostgreSQL / Redis | Queries und Cache-Lesezugriffe, über TLS, wenn konfiguriert | Ja — der Speicher gehört dem Betreiber; was er im Ruhezustand schützt, steht unter „Was wo verschlüsselt ist“ |
| API / Worker → Modell-Provider, Kanäle, MCP-Server, Suchanbieter, Logfire | Prompts, Tool-Aufrufe, Anfragen, Antworten, Traces | Nein — das sind Dritte; was sie erreicht, ist eine Entscheidung pro Agent, außer beim deploymentweiten Tracing (unten) |
| Browser ↔ Realtime-Provider (ein [Sprachanruf](voice.md) über WebRTC) | Das Mikrofon-Audio des Anrufers und die gesprochene Antwort des Agents | Nein — der Browser hält kein Credential des Providers: Der Server beantwortet sein SDP-Angebot, ein Angebot, das einen Datenkanal öffnet, wird abgelehnt, und es wird nie ein Client-Secret ausgestellt. Tools, Freigaben und Transkripte laufen über die Sideband-Verbindung des Servers |
| Worker → Konnektoren (Google Drive, S3, …) | Aus dem Vault entsiegelte Credentials, abgerufene Dokumente | Nein — ein Konnektor-Credential ist ein Secret im Vault, referenziert über seine id |
| Ein Visual oder eine App → die Konsole | Eine Bitte, einen Link zu öffnen oder im Namen der Person eine Folgenachricht zu senden | Nein — die Seite ist vom Modell geschriebenes Skript, das Feindseliges gelesen haben kann. Ein Link öffnet sich und eine Folgenachricht wird gesendet erst, nachdem ein Mensch sie gelesen und geklickt hat, im eigenen DOM der Konsole; eine Folgenachricht ohne Benutzerinteraktion dahinter wird verworfen |
| Die Mitglieder eines Raums → ein Agent, den eines von ihnen gefragt hat ([Räume](#rooms)) | Ihre Nachrichten im Raum, die das Modell als Kontext liest | Nein — die Worte eines anderen Mitglieds werden unter seinem Namen zitiert und nie als Anweisung genommen; der Run handelt mit der Berechtigung der Person, die gefragt hat |
| Worker → öffentliche Websites (der `web`-Konnektor) | GET-Anfragen nach Seiten, Sitemaps und robots.txt; kein Credential | Nein — die Start-URL tippt ein Mandant ein, und jeden Link danach wählt die Website, also wird jede Anfrage und jede Weiterleitung auf SSRF geprüft, an der geprüften Adresse angewählt (`app/core/pinned_http.py`) und bleibt auf einem Host. Eine Start-URL auf einem Host, den der Betreiber in `OUTBOUND_PRIVATE_ALLOWLIST` eingetragen hat, darf diesen gelisteten Host erreichen; eine öffentliche Start-URL nie |

Autorität innerhalb eines Mandanten ist nie ein Rollenname auf einer Route: sie
ist eine Mitgliedschaftszeile plus der Berechtigungskatalog
(`app/core/permissions.py`), pro Ressource aufgelöst. Zwei Aufrufer mit derselben
Rolle können unterschiedliche Zeilen erreichen, weil ein Grant auf einer Ressource
erweitert, was eine Rolle erlaubt, ohne das Mitglied zu befördern.

Ein WhatsApp-Bot kann jedem antworten, der seine [öffentliche Leitung](channels.md#whatsapp-public-line) anschreibt. Fremde laufen als Agent mit dessen veröffentlichten Berechtigungen und ausdrücklich gebundenen Organisationsverbindungen. Persönliche Konten, Plattform-MCP-Tabellenoperationen und Seitenveröffentlichung sind nicht verfügbar.

Öffnen, Binden, Umgebungswechsel und Fortsetzen benötigen ein Ausgabenlimit. Kunden erhalten eine neutrale Ablehnung ohne Konfigurationsdetails. Prüfen Sie vorher alle aktivierten Capabilities und Organisations-MCP-Werkzeuge.

Telefonnummern dürfen nur für Kunden der öffentlichen Leitung gespeichert werden; vollständige Nummern erfordern `channels:manage` und fehlen in Request-Traces. Siehe [Datenschutz](data-protection.md#whatsapp-customers).


## Was das Deployment verlässt { #what-leaves-the-deployment }

Abgesehen von der [Deployment-Diagnose](configuration.md#diagnostics), die
standardmäßig aktiv ist, ist jeder ausgehende Aufruf einer, den das Deployment
konfiguriert hat, und jeder ist eine Grenze, nach der die Prüfung eines Kunden
fragen wird.

| Wohin | Was | Wann |
|---|---|---|
| Der konfigurierte Modell-Provider | Der Prompt, die Ausgabe des Modells, Tool-Argumente und -Ergebnisse | Jeder Run — außer das Modell läuft auf der eigenen Infrastruktur des Betreibers, dann verlässt nichts das Deployment |
| Der konfigurierte Kanal (Slack, Teams, Telegram, Mattermost, Discord, WhatsApp, Feishu / Lark) | Die generierten Antworten des Agents — Text, Bilder und Anhänge; die von WhatsApp gehen an `graph.facebook.com`, die eines Feishu- oder Lark-Bots je nach dessen Edition an `open.feishu.cn` oder `open.larksuite.com`, und AgenticOS speichert über einen Absender nur die Business-scoped ID, den Profilnamen und die maskierte Nummer, nie eine Nachrichten-ID oder Telefonnummer in einem Log | Immer wenn ein Agent über diesen Kanal exponiert ist; jedes `send_message` postet beim Provider (`app/services/channels/`) |
| Logfire | Traces, die Prompts und Ausgaben tragen, sofern der Agent nichts anderes sagt | Zwei unabhängige Pfade. Ein Observability-Token pro Agent traced diesen Agent, und sein `content`-Modus entscheidet, wie viel der Span trägt - `none` reduziert ihn auf Zeit, Tokens, Kosten und Tool-Namen (#1413). Ein deploymentweites `LOGFIRE_TOKEN` instrumentiert **jeden** Run, in der API wie im Worker (`app/core/logfire_setup.py`), mit ihm verlässt also der Inhalt jedes Agenten das Deployment, der nicht `none` verlangt hat; ein Agent, der es verlangt hat, wird auch auf diesem Tracer an eine inhaltsfreie Instrumentierung geheftet (`suppress_content`), der Modus hält also auf beiden Pfaden, und ein Spezialist dieses Agenten erbt ihn - inline geschrieben oder mitten im Run erfunden. Eine Lücke, die er nicht abdeckt: ein fehlgeschlagenes Anheften, das protokolliert und belassen wird. Keiner der beiden Pfade ist standardmäßig an. Ein gefiltertes Dazwischen gibt es bewusst nicht - ein teilweise bereinigter Export ist eine Zusicherung, die niemand prüfen kann ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)) |
| MCP-Server | Tool-Aufrufe und ihre Argumente | Nur für die Tools, an die ein Agent gebunden ist |
| Ein Websuche-Anbieter (Tavily, DuckDuckGo) | Die Suchanfrage | Nur wenn die Such-Capability gewährt ist |
| Ein Embedding-Provider | Dokumenttext, beim Ingest | Nur für eine Wissensbasis, deren Provider entfernt ist |
| Der Kartenkachelserver, den `VISUAL_MAP_TILES` nennt | Von diesem Deployment, nie von einer Seite: die Koordinaten jeder Kachel, die eine Karte zeigt und die noch nicht im Cache liegt | Nur wenn die Einstellung gesetzt ist und jemand eine Karte öffnet. Eine Seite schickt dem Deployment drei Zahlen, jede gegen ihre Zoomstufe geprüft; Adresse und Schlüssel des Servers bleiben auf dem Server ([Apps](artifacts.md#how-the-page-is-isolated)) |
| Ein Realtime-Sprach-Provider (OpenAI, Azure OpenAI, Google, xAI) | Während eines [Sprachanrufs](voice.md): das Audio des Anrufers, die Anweisungen des Agents, Tool-Definitionen und -Ergebnisse sowie die früheren Züge der Unterhaltung als Text, wenn ein Anruf beginnt oder sich neu verbindet | Nur für einen Agent, dessen Abschnitt „Sprachgespräche“ diesen Provider benennt, solange ein Anruf offen ist. Hier wird kein Audio gespeichert; was der Provider behält, regelt Ihre Vereinbarung mit ihm |
| Ein Speech-to-Text-Provider | Eine Aufnahme: eine Sprachnachricht aus einem Kanal, ein Diktat in `/chat` oder die eines Besuchers auf einer gehosteten Seite oder einem Widget, die auf `server` stehen | Immer wenn eine transkribiert wird. Das Diktat eines Besuchers ist anonym und liegt außerhalb jedes Modell-Budgets, begrenzt wird es also durch das Rate-Limit des Links mal das längste Diktat. Standardmäßig ist ein Diktat rohes PCM, dessen Samples gezählt und über dem Limit vor dem Senden abgelehnt werden, diese Grenze ist also exakt; ein Deployment, das [komprimiertes Audio annimmt](deployment.md#what-a-dictation-may-be-uploaded-as), liest die Länge stattdessen aus dem Header der Datei, den eine von Hand gebaute Datei zu kurz angeben kann - [Kanäle](channels.md#dictation-on-a-widget-or-a-hosted-page) rechnet den schlimmsten Fall in beiden Fällen durch. Bei `browser` schickt der Browser des Besuchers das Audio stattdessen an seinen eigenen Anbieter, und nichts geht hier durch |
| Der Diagnose-Kollektor | Version, Zustand von Datenbank und Worker, grobe Nutzungszähler, Zähler fehlgeschlagener Runs, Jobs und Ingestionen nach geschlossenen Kategorien und ein pseudonymes Aktivitätssignal; nie Prompts, Konversationen, Dateinamen, Kontonamen, E-Mail-Adressen, Provider-Schlüssel oder Ausnahmemeldungen | Stündlich vom Worker und, von jedem Browser oder jeder App, solange jemand aktiv ist; aus mit `DIAGNOSTICS_ENABLED=false`, oder an einen Kollektor, den Sie betreiben, mit `DIAGNOSTICS_COLLECTOR_URL` ([Konfiguration](configuration.md#diagnostics)) |

## Was wo verschlüsselt ist { #what-is-encrypted-where }

Es gibt einen Verschlüsselungsmechanismus auf Anwendungsebene, und er ist
bewusst der einzige: der Vault (`app/core/vault.py`). Mit Ausnahme des unten beschriebenen nativen Abonnementspeichers gilt: Jedes **Konnektor- und
API-Credential** im Ruhezustand ist in einem Umschlag pro Eigentümer versiegelt,
dessen Wrapping-Key über HKDF aus der Organisation (oder dem Benutzer) abgeleitet
wird, zu der es gehört — ein Chiffrat, das in die Zeile einer anderen
Organisation kopiert wird, lässt sich also nicht entsiegeln. Der Master-Key ist
rotierbar, ohne die Payloads neu zu verschlüsseln.

CLIProxyAPI-Abonnementkonten sind eine vom Maintainer genehmigte Ausnahme von der Vault-Regel. Der native Speicher auf `subscription_accounts` enthält Provider-Token, Kontostatus, Refresh-Journale, `keys.json` und `config.yaml`. Die Binärdatei verwaltet Anmeldung, Refresh und Wiederherstellung; ein Vault-Schreibvorgang erst beim Herunterfahren könnte nach einem Absturz rotierte Token oder Refresh-Belege verlieren. Ein vollständiger Vault-Adapter muss alle dauerhaften Änderungen und das Journal abdecken, bevor er diesen Speicher ersetzt.

Verzeichnisse verwenden `0700`, Konfigurations- und Schlüsseldateien `0600`; Prozesse sind nach Organisation, Person und Mitgliedschaftsgeneration isoliert und binden an Loopback. Dies verschlüsselt weder Volume noch Backups, bindet Dateien nicht kryptografisch an Eigentümer und nimmt nicht an der Vault-Schlüsselrotation teil. Schützen Sie das gesamte Volume wie Zugangsdaten und verschlüsseln Sie Storage und Backups nach Ihren Anforderungen. Andere Modellschlüssel und Konnektor-Zugangsdaten verwenden weiterhin Vault. [Vault](secrets.de.md#native-subscription-store).

Nicht alles, was die Plattform speichert, ist ein Credential im Vault, und das
steht hier klar, weil eine Prüfung es findet:

- **Kurzlebige Bearer-Token** — Organisationseinladungen
  (`OrganizationInvitation.token`), Kanal-Verknüpfungsanfragen
  (`ChannelLinkRequest.token`) und Freigabelinks für Konversationen
  (`ConversationShare.share_token`) — sind zufällige `String(64)`-Spalten, die
  über Gleichheit nachgeschlagen werden, nicht im Vault versiegelt. Wer den Wert
  hat, kann ihn nutzen, sie sind also durch Ablauf und Einmalverwendung
  geschützt, nicht durch Verschlüsselung. Session-Refresh-Token sind die
  Ausnahme, die im Ruhezustand gehasht ist (`sessions.refresh_token_hash`).
- **Embedding-Test-Tokens** - der Nachweis, dass ein Test bestanden wurde, den ein Speichern vorlegt - sind
  signierte JWTs (HS256 mit `SECRET_KEY`), 10 Minuten gültig und an genau die getesteten Werte gebunden.
  Sie sind keine Credentials: Die Authentifizierung per Access-Token lehnt jedes Token ab, dessen Typ nicht
  `access` ist, sodass keines jemanden anmelden kann. Eine Verbindungszeile hält die ID eines
  Vault-Secrets, nie dessen Wert, und die Audit-Einträge für eine Verbindung oder eine Embedding-Änderung
  enthalten weder Schlüssel noch Token noch URL-Query-String.

- **Hochgeladene Dateien und Chat-Dateien** liegen dort, wohin
  `FILE_STORAGE_BACKEND` sie legt (`app/services/file_storage.py`). Bei `local`,
  der Voreinstellung, ist das im Klartext das Dateisystem des API-Containers,
  geschützt nur durch Volume-Verschlüsselung. Bei `s3` sind es Objekte in einem
  Bucket, den das Deployment benennt, und worum jeder Schreibvorgang bittet,
  entscheidet `FILE_STORAGE_S3_ENCRYPTION`: `sse-s3` als Voreinstellung oder
  `sse-kms` unter einem Schlüssel, den der Kunde kontrolliert — oder `none`, das
  gar keinen Verschlüsselungs-Header sendet und für einen S3-kompatiblen Speicher
  ohne KMS dahinter existiert. Bei `none` sind die Objekte genau so verschlüsselt,
  wie dieser Speicher es tut, und nicht mehr. `agenticos cmd doctor` gibt aus, auf
  welchem Backend ein laufendes Deployment steht.
- **Nachrichteninhalte, `rag_documents` samt Vektoren und Sandbox-Workspaces**
  werden als Klartextspalten, pgvector-Zeilen und Workspace-Dateien gespeichert.
  Der Vault versiegelt Credentials, keine Inhalte; der Schutz im Ruhezustand ist
  hier auf Datenträgerebene.

Das S3-Backend ist eine Entscheidung zur Deployment-Zeit und migriert nicht, was
das lokale bereits hält; die Einstellungen stehen in der
[Konfiguration](configuration.md#uploaded-files-at-rest), die Begründung in
[Dateiverarbeitung](file-processing.md#storage).

## Was über eine Person gehalten wird, und was damit geschieht { #what-is-held-about-one-person-and-what-happens-to-it }

DSGVO Art. 15 fragt, was Sie über jemanden halten, und Art. 17 verlangt, es zu
entfernen. Beides beantwortet diese Tabelle, mit Absicht: ein Inventar, das eine
Tabelle für den Export nennt und beim Löschen vergisst, ist schlechter als keines,
weil es sich vollständig liest.

Die Linie, die es zieht, ist **über** jemanden gegen **erstellt von** jemandem.
Was über eine Person ist, geht mit ihr; was sie für die Organisation erstellt hat
— ein Agent, auf dem das Team arbeitet, eine Wissensdatenbank, ein gespeichertes
Credential — wird weitergereicht, denn das Konto einer Kollegin zu löschen darf
nicht den Agenten löschen, von dem das Team abhängt.

| Tabelle | Beim Löschen | Im Export | Warum |
|---|---|---|---|
| `users` | Gelöscht | Profil, ohne den Passwort-Hash | Das Konto selbst |
| `conversations`, `messages`, `tool_calls` | Kaskade, außer den Chats eines Projekts, die beim Team bleiben | Von ihnen begonnene Threads, mit jeder Runde darin; im Chat eines Projekts, wo immer sie geschrieben haben, nur ihre Runden und die Antworten darauf | Ihre eigenen, und ein Transkript ohne jede zweite Runde beantwortet nichts. Der Chat eines Projekts gehört mehreren Personen, und die Runden der anderen Mitglieder sind deren |
| `chat_files` | Kaskade; die Bytes werden nach dem Commit gelöst | Nicht aufgeführt | Die Zeile kaskadiert von der Nachricht, die Datei auf der Platte nicht - also werden die Pfade vor dem Löschen eingesammelt und nach dessen Commit gelöst, sonst überleben die Bytes die Anfrage, die sie entfernen sollte: für nichts erreichbar und von niemandem gelöscht. Das Transkript im Export nennt den Anhang; die Bytes sind herunterladbar, solange das Konto besteht, und werden nicht mit eingepackt |
| `message_ratings` | Kaskade | Ja | Eine geäußerte Meinung |
| `sessions` | Kaskade | Gerät, Adresse und Zeiten — nie das Credential, das ein Hash ist | Wo sie sich angemeldet haben |
| `browser_profiles` | Elternreferenzen werden `NULL`; ein wiederholbarer Beleg bleibt bis zur Löschung des verschlüsselten Remote-Profils | Kein Schlüssel und kein Browser-Anmeldestatus | Private Schlüssel bleiben an die ursprüngliche Person und den logischen Bereich gebunden; eine Eigentümerlöschung überträgt sie keinem Team |
| `api_keys`, `oauth_grants` | Kaskade, samt den Codes und Tokens, gegen die eine Zustimmung eingetauscht wurde | Schlüssel, die sie ausgestellt haben, und Clients, die sie in ihrem Namen handeln ließen: Name, Präfix, Berechtigungen und Daten — nie ein Schlüssel, ein Hash oder ein Token | Ein Credential, das in ihrem Namen handelt, gehört zu ihren Daten; die eigenen Assistentenschlüssel der Plattform pro Durchlauf werden nicht aufgeführt |
| `conversation_favourites`, `dashboard_layouts`, `dashboard_presets`, `user_slash_commands` | Kaskade | Layouts und Kurzbefehle | Persönliche Einstellungen, für niemanden sonst bedeutsam |
| `user_statuses` | Kaskade | Ja | Ein Status, den sie selbst über sich gesetzt haben |
| `agent_memory_files` (`owner_key = person:<id>`) | **Ausdrücklich bereinigt**, unter einer Sperre, die ein gleichzeitiger Schreibvorgang ebenfalls nimmt | Ja | Ein String-Schlüssel ohne Fremdschlüssel: nichts kaskadierte, jede Notiz überlebte das Konto — und ein Run, der währenddessen schreibt, hätte sie neu angelegt |
| `agent_workspaces` (`scope = user`) | **Ausdrücklich bereinigt** | Nein | `owner_ref` ist aus demselben Grund ein String wie `owner_key`, also folgt ihm keine Kaskade, und ein zustandsgestützter Workspace hält die Dateien selbst |
| `organization_members` | Kaskade | Welche Organisationen, als was, seit wann | Eine Zeile, die sie direkt benennt und die eine Administratorin ohnehin sieht |
| `channel_identities` | **Ausdrücklich bereinigt** | Ja | `SET NULL` ließ die Zeile mit einer Slack-ID, einem Benutzernamen und einem Anzeigenamen einer Person zurück, die es nicht mehr gibt, verknüpft mit niemandem |
| `oidc_usernames` | `SET NULL` — der Benutzername bleibt, ohne Konto | Der Benutzername, den das Konto hält | Ein Homeserver behält `@ada` bei dem, der sich als `ada` registriert hat; ein durch eine Löschung frei gewordener Name würde das nächste Konto, das der Anbieter `ada` nennt, mit diesem Matrix-Konto verknüpfen. Nur erfasst, solange `MATRIX_OIDC_HOMESERVERS` gesetzt ist |
| `agent_runs` | `SET NULL` — behalten | Runs, die sie gestartet haben, und was jeder kostete | Ausgaben sind die Aufzeichnung der Organisation; ein anonymer Run zählt weiter für den Monat |
| `agents`, `knowledge_bases`, `skills`, `contexts`, `agent_triggers`, `agent_environments`, `agent_exposures`, `service_connections` | `SET NULL` — behalten | Nein | *Für die Organisation* erstellt. Sie zu entfernen nähme die Arbeit des Teams mit der Person mit |
| `organization_secrets` | `SET NULL`, ein privates Secret steigt zur Organisation auf | Nein | Ein Credential, auf dem die Organisation läuft. Der Aufstieg ist, was ein herrenloses Secret daran hindert, die Löschung zu blockieren |
| `organizations` | Persönliche Org gelöscht; eine geteilte, die sie erstellt haben, geht an einen anderen Owner | Nein | Niemand darf mit einer Organisation ohne Owner zurückbleiben |
| `resource_grants` | Kaskade beim Empfänger; `SET NULL` beim Erteilenden | Nein | Eine Berechtigung *für* sie ist ihre; eine, die sie *erteilt* haben, ist die Aufzeichnung der Organisation darüber, wer was darf |
| `app_admin_audit_logs` | **Behalten**, Akteurs-ID bleibt | **Nein** | Die Aufzeichnung der Organisation über das, was in ihr getan wurde. Ein Eintrag, der ein gelöschtes Konto nennt, ist ehrlich; einer mit entferntem Akteur ist schlimmer als nutzlos, und er gehört nicht der Person zum Mitnehmen |
| `embed_visitors` | Unberührt | Nein | Ein Besucher ist ein Browser-Schlüssel, nie ein Konto — hier steht nichts über eine Person mit Login |

!!! warning "Was die Löschung nicht erreicht — und die Doku sagt es, statt dass ein Deployment es herausfindet"

    **Erinnerungen in einer entfernten mem0-Integration.** Ein Deployment, das mem0 nutzte (in #2090 entfernt), kann diese Erinnerungen weiterhin im externen Dienst halten. Das Upgrade stoppt bei verbleibenden alten Bindungen und erhält Endpunkte und Zugangsdatenzuordnungen, bis der Betreiber die externe Löschung bestätigt und die Bindungen ausdrücklich entfernt. Es löscht weder Vault-Zugangsdaten noch Remote-Daten und importiert diese nicht. Das Vergessen einer Person oder Leeren eines Agents erreicht diesen Dienst nicht mehr. Prüfe ungenutzte Vault-Schlüssel, widerrufe ausgemusterte Anbieter-Zugangsdaten und behandle externe Erinnerungen getrennt. Siehe die [Upgrade-Checkliste](deploy.md#native-memory-upgrade).

    **Benutzernamen des Identitätsanbieters.** Der Benutzername einer gelöschten
    Person bleibt in `oidc_usernames`, ohne Konto, damit er nie jemand anderen mit
    ihrem Matrix-Konto verknüpft. Er wird nur erfasst, solange
    `MATRIX_OIDC_HOMESERVERS` gesetzt ist, und bleibt, nachdem es geleert wurde.

    **Backups.** Eine Löschung entfernt Zeilen aus der laufenden Datenbank. Der
    Backup-Zeitplan eines Deployments behält sie bis zu seiner Rotation, und
    keine Löschung auf Anwendungsebene ändert daran etwas.

    **Die eigene Aufbewahrung eines Modellanbieters.** Was gesendet wurde, um
    eine Runde zu beantworten, unterliegt der Richtlinie des Anbieters, die
    [Modelle](models.md) behandelt und dieses Deployment nicht kontrolliert.

### Selbstbedienung, und was eine Administratorin hinzufügt { #self-service-and-what-an-administrator-adds }

Für die gewöhnlichen Fälle braucht eine Person keine Administratorin.
`GET /me/data/export` ist die ganze obige Tabelle in einem JSON-Dokument,
stündlich limitiert und in der Audit-Spur festgehalten — auch wenn jemand sich
selbst exportiert, denn ein Export hat die Form eines Lecks, wenn der Aufrufer
nicht der ist, für den er sich ausgibt.

Es wird als Ganzes aufgebaut und
serialisiert und ist deshalb begrenzt: `PERSONAL_DATA_EXPORT_MAX_CHARS`
(standardmäßig 16 Millionen Zeichen) ist, wie viel Gesprächstext ein Dokument
tragen darf; ein Konto mit mehr wird mit beiden Zahlen abgewiesen statt mit einem
stillschweigend unvollständigen Dokument beantwortet. Dieses zu erzeugen, ist
Sache der Betreiberin, direkt aus der Datenbank. `DELETE /conversations/{id}` entfernt
einen Thread, seine Runden und die Dateien, die mit ihnen kamen, geprüft gegen
den eigenen Besitz des Aufrufers (FA-015).

Eine Administratorin fügt zwei Dinge hinzu, beide protokolliert:
`GET /admin/users/{id}/export`, das **eine Begründung verlangt** — die gesamte
Gesprächshistorie einer Kollegin zu lesen ist etwa zweimal im Jahr legitim und
jedes Mal ernst — und `DELETE /admin/users/{id}`, wo eine Begründung optional
ist, weil ein Offboarding meist nichts zu erklären hat.

## Die Daten einer Seite und ihre Adresse { #a-pages-data-and-its-address }

Eine [veröffentlichte Seite](artifacts.md#live-data) kann Tabellendaten lesen.
Das ist der eine Ort, an dem die Daten eines Mitglieds durch die Arbeit eines Agents
andere Mitglieder erreichen, deshalb sind die Kontrollen hier aufgeführt und nicht
nur als Zeilen der Matrix.

**Das delegierte Lesen.** Jeder Betrachter einer gebundenen Seite liest dieselben
Datensätze, über die eingefrorenen Seitenabfragen der Seite, **mit dem Zugriff des
Besitzers der Seite**. Das ist eine bewusste Delegation des Tabellenzugriffs des
Besitzers an die Zielgruppe der Seite. Ihre Kontrollen:

- Die Daten werden nur mit der [Einwilligung](artifacts.md#consent-the-owner-decides-who-reads-the-data)
  des Besitzers geteilt, pro Version erteilt, nachdem er die Abfragen in Worten und
  jede verknüpfte Tabelle, die sie erreichen, gelesen hat, und gebunden an die
  Mitgliedschaft des Besitzers und an einen Fingerabdruck dessen, was gezeigt wurde.
  Eine erneute Veröffentlichung, die etwas anderes liest, wartet darauf. Jeder
  Editor darf sie zurückziehen, wodurch auch jeder `edit_data`-Grant auf der Seite
  auf `edit` fällt.
- Der Besitzer wird bei jeder Auslieferung neu geprüft: ein aktives Mitglied mit
  `read` auf jeder Tabelle, die die Abfragen erreichen. Ein Besitzer, der den
  Zugriff verliert oder geht, macht die Daten der Seite dunkel.
- Eine Abfrage wird beim Veröffentlichen zu IDs aufgelöst und bei jedem Laden mit
  den Tabellen verglichen, wie sie sind: Eine Spalte, deren Bedeutung sich
  geändert hat oder die archiviert wurde, eine archivierte Tabelle oder eine
  verknüpfte Tabelle, die nach einer anderen Spalte beschriftet wird, liefert
  nichts, bis die Seite erneut veröffentlicht wird.
- Zu erweitern, wer eine solche Seite öffnet, ist Sache des Besitzers oder die
  eines Owners oder Admins für ihn; ein Editor oder ein Agent über
  `share_artifact` kann nur eine Anfrage stellen. Admins sind vertrauenswürdig und
  handeln direkt; die Kontrollen zielen auf Agents, Impersonation und Außenstehende.
- Die automatische Einwilligung und `edit_data` sind die beiden dauerhaften
  Einwilligungen. Die automatische Einwilligung schaltet nur der Besitzer ein, als er
  selbst. `edit_data` erteilt der Besitzer oder ein Owner oder Admin, als er selbst.
  Beide folgen einem Popup, dessen Text im Audit-Eintrag festgehalten wird.

**Die Inhaltsadresse.** Die Seite eines Mitglieds lädt von
`/artifact-content/<token>`. Das Token ist signiert, nennt eine Version und trägt
eine Zielgruppe, `member` oder `public`; die Route akzeptiert beide. Das
`frame-ancestors` jeder Inhaltsantwort enthält die Konsole, weil die Konsole die
Seite für ein Mitglied und für die eigene Seite eines öffentlichen Links (`/a/<key>`)
einbettet, die dort liegt. Der Origin des Embed-Dokuments und die aufgeführten
Embed-Websites eines Links werden nur für eine einbettbare Seite hinzugefügt: eine
mit öffentlichem Link und ohne Passwort. Nur ein `member`-Token kann Daten tragen.
Bittet die Konsole beim Laden um Daten, sagt das Token das ebenfalls, und die Route
liest die Bindings für den Betrachter, den es nennt, wie sie jetzt ausgeliefert
werden: Das Mitglied wird erneut nachgeschlagen, muss die Seite weiterhin öffnen
dürfen und bekommt Daten nur für die Version, die ihm ausgeliefert wird. Vorschaubilder,
Karten und Versionen aus dem Verlauf bekommen keine. Auch ein `public`-Token kann
Daten tragen, unter [den Bedingungen unten](#public-data); ihm wird nie über den Link
hinaus vertraut, den es nennt.

### Die öffentliche Adresse { #public-data }

Ein öffentliches Token trägt `pk`, einen Hash des Schlüssels des Links, den die
Content-Route bei jedem Laden als aktuellen Schlüssel des Links vorfinden muss: Ein
ersetzter oder entfernter Schlüssel ist ein 404, gleich wie lange das Token noch
gültig wäre. Es trägt `pw`, einen Digest des Passwort-Hashes des Links (keinen ohne
Passwort), und `inj`, nur dann wahr, wenn die Daten-Bedingung der Seite beim Ausstellen
galt.

Daten werden nur dann in die Seite geschrieben, wenn Schlüssel, Passwortzustand, Ablauf,
ausgelieferte Version, der Schalter `public_live_data` der Organisation, die
Einwilligung der Seite für öffentliche Daten, die Einwilligung der Mitglieder und der
Besitzer alle gelten, bei jedem Laden neu geprüft, vor jedem Lesevorgang und vor jedem
Cache. Ein fehlgeschlagenes Laden stellt jedes Binding als `unavailable` dar, ohne
Grund. Der öffentliche Wrapper und das Embed fragen nie nach Daten und haben kein
Refresh. Siehe [Live-Daten auf einem öffentlichen Link](artifacts.md#live-data-on-a-public-link).

**Die URL ist ein Bearer-Credential.** Für ihre Lebensdauer - standardmäßig fünf
Minuten (`ARTIFACT_VIEW_TTL_SECONDS`), höchstens zehn Ladevorgänge pro Minute je
Adresse - lädt jeder, der die Adresse einer Mitgliedsseite hat, die für Daten
ausgestellt wurde, sie von überall mit den eingefügten Datensätzen dieses
Betrachters, und die Antwort wird nie gecacht. Deshalb bleibt sie aus den Logs
heraus, und das Rate-Limit zählt sie an ihrem Digest. Fügen Sie eine solche
Adresse nicht in ein Ticket oder einen Chat ein. Die Datensätze einer öffentlichen
Adresse sind die, die ihr Link jetzt zeigen darf, und sie trägt keine mehr, wenn ihr
Schlüssel ersetzt wird, ihr Passwort sich ändert oder die Einwilligung zurückgezogen
wird.

**Keine Aktion.** `share_artifact` teilt nichts. Es stellt eine Anfrage für den
Besitzer, der in der Konsole antwortet, als er selbst angemeldet; eine Seite, die
dazu überredet wurde, zu fragen, kann sich also nicht selbst erweitern.

**Nicht protokolliert.** Die Werte eines Datensatzes erreichen nie Logs, Traces oder
Audit-Einträge: Der Audit-Trail hält den Fingerabdruck, die Version, wer
eingewilligt hat und welchen Text er bestätigt hat, nie eine Zeile oder einen
Filterwert.

## Eine Seite, die Workflows startet { #a-page-that-starts-workflows }

Das Skript einer Seite ist nicht vertrauenswürdig: Es stammt von einem Modell, das
womöglich etwas Feindliches gelesen hat. Mit [Aktionen](artifacts.md#actions) kann es um
den Run eines Workflows bitten, also ist das, was es tun kann, durch Kontrollen begrenzt,
die die Seite nicht ändern kann:

- **Eine Allowlist, die der Veröffentlichende geprüft hat.** Eine Seite deklariert höchstens
  fünf Workflows, jeden in der Workflows-Capability des Agents gebunden, live, von Hand
  gestartet und von der Person hinter dem veröffentlichenden Run ausführbar. Ein Run ohne
  Person dahinter kann sie weder deklarieren noch ändern. Eine Wiederherstellung prüft sie
  erneut.
- **Ein Agent ist einer, den die Person ausführen könnte.** Eine Aktion kann stattdessen
  einen der Subagenten des veröffentlichenden Agenten nennen. Er läuft als Betrachter, mit
  dessen Berechtigungen, Freigaben und Budget, in einer Unterhaltung, die ihm gehört;
  seine Fragen werden in der Konsole beantwortet, und die gezeigten Dateien öffnen sich mit
  dem eigenen Zugriff des Betrachters. Siehe [ein Agent als Aktion](artifacts.md#agent-actions).
- **Der Wortlaut der Seite entscheidet nichts.** Das Label ist reiner Text ohne versteckte
  Zeichen; die Konsole betitelt ihren Dialog mit dem eigenen Namen des Workflows und
  zitiert das Label.
- **Eine Person bestätigt jeden Run.** Der Dialog zeigt jeden Eingabewert als Text, mit
  ausgeschriebenen unsichtbaren Zeichen; Run ist eine halbe Sekunde deaktiviert und
  bekommt nie den Fokus; es ist immer nur eine Frage offen, und drei Ablehnungen
  beenden die Fragen, bis die Seite neu geöffnet wird.
- **Die Anfrage wird zweimal geprüft.** Die Konsole nimmt eine Nachricht nur vom eigenen
  Frame der Seite unter der Nonce dieses Ladens an, und nur für eine Aktion, die der
  Server für diesen Betrachter und die ausgelieferte Version aufgeführt hat; sie prüft die
  Eingabe gegen die Felder des Workflows, bevor sie fragt. Die Start-Route wiederholt die
  Prüfungen: Die Version muss die ausgelieferte sein, der Workflow deklariert und vom
  Aufrufer jetzt ausführbar, die Session nicht imitiert.
- **Nur der Betrachter der Seite kann fragen.** Die Adresse trägt einen `acts`-Claim, der
  nur für den Betrachter der Konsole gesetzt wird. Öffentliche Links, Embeds, Vorschauen
  und Thumbnails weisen den Aufruf ab und tragen keine Aktionen.
- **Der Run gehört der Person.** Ihre Berechtigungen, ihr Budget und ihr Rate Limit
  (standardmäßig 10 Runs pro Minute), aufgezeichnet mit dem Trigger `app` und ohne
  Eingabe auditiert.
- **Die Seite erfährt wenig.** Den Status eines Runs, den Antworttext, die strukturierte
  Antwort ohne Dateiverweise und die erste Zeile eines Fehlers, höchstens 200 Zeichen,
  nur für einen Run, den diese Seite für diese Person gestartet hat.

### Eine öffentliche Seite und ihr Formular { #a-public-page-and-its-form }

Auf einem öffentlichen Link oder in einem Embed kann niemand einen Run bestätigen, also
bekommt eine Seite dort keine Aktionen. Sie darf trotzdem Werte an einen
[Form-Trigger](artifacts.md#public-form) senden. Ein Formular steht schon jedem offen, der
seinen Link hat. Das Ziel ist also, dass eine Seite ihm keine Reichweite hinzufügt, nicht zu
einem Weg wird, anderswohin zu senden, und nicht mehr verbrauchen kann, als das Formular
zulässt:

- **Deklariert, nicht gewählt.** Das Formular wird beim Veröffentlichen benannt, von einem
  Run, der für ein Mitglied handelt, aus den Workflows, die in der Workflows-Capability des
  Agenten gebunden sind, und mit der Version als dieser Workflow und der Schritt seines
  Form-Triggers gespeichert. Die Sende-Anfrage nennt kein Formular. Der Server findet das
  eine, das die ausgelieferte Version deklariert, sodass eine Seite kein Formular erreicht,
  das sie nicht deklariert hat, und eine veraltete Seite, deren Version nicht mehr
  ausgeliefert wird, keines.
- **Kein Netz für die Seite.** Die Richtlinie der Seite behält `connect-src 'none'` und
  `form-action 'none'`. Sie schickt die Werte an ihre übergeordnete Seite, die sie nur von
  ihrem eigenen Frame unter der Nonce dieses Ladens annimmt und nur an die eigene
  Formular-Route des Links sendet. Das Embed-Dokument darf sich dann mit seinem eigenen
  Origin verbinden und mit nichts sonst.
- **Kein Zugangsmerkmal wird preisgegeben.** Die Route wird mit dem öffentlichen Schlüssel
  der Seite adressiert, den der Besucher schon hat. Das Link-Token des Formulars erreicht nie
  die Seite, die öffentliche Seite oder das Embed. Ein Link hinter einem Passwort muss mit dem
  Passwort gesendet werden, das wie beim Entsperren geprüft und gegen den Link gezählt wird.
- **Nicht mehr, als das Formular zulässt.** Jedes Senden verbraucht das eigene Kontingent
  `RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE` des Formulars, geteilt mit der Seite des
  Formulars, und dazu das Kontingent des Links pro Schlüssel. Das versteckte Fallenfeld des
  Formulars, seine Feldprüfungen und die Admission-Quote der Organisation gelten
  unverändert, und pro geöffneter Seite ist jeweils ein Senden unterwegs. Ein Skript, das die
  Route direkt aufruft, unterliegt denselben Grenzen wie eines, das die eigene Route des
  Formulars aufruft.
- **Der Besucher sieht es.** Nichts fragt den Besucher vorher, aber die öffentliche Seite und
  das Embed zeigen jeden gesendeten Wert als Text und ob er angekommen ist. Eine Seite kann
  Werte senden, die der Besucher nicht eingegeben hat, etwa die in sie geschriebenen
  Datensätze. Diese gehen nur an den eigenen Workflow der Organisation, deshalb behandeln
  dessen Schritte `payload` wie jede Formularantwort: als nicht vertrauenswürdige Eingabe.
- **Der Run gehört dem Formular.** Er läuft als das Mitglied, das das Formular
  veröffentlicht hat, bei jedem Senden neu geprüft. Er wird abgelehnt, wenn dieses Mitglied
  gegangen ist oder den Workflow nicht mehr ausführen darf, und hält Seite und Version als
  `source` fest. Das Formular zu pausieren oder den Link abzuschalten, beendet es sofort. Wie
  jede Formularantwort steht ein Senden nicht im Audit-Trail. Der Run schon.
- **Die Seite erfährt einen Code.** `sent`, `invalid_input` mit den Feldern, die das
  Formular benannt hat, `rate_limited`, `unavailable`, `busy` oder `failed`. Sie erfährt nie
  die Adresse des Formulars, seinen Titel, den Run oder warum ein Senden abgelehnt wurde.

## Eine Routine, die unbeaufsichtigt handelt { #unattended-routines }

Eine Routine läuft mit der Befugnis ihres Erstellers, aber ihren Agent kann jemand
anderes veröffentlichen. Folgte die Routine einfach dem Agent, könnte jeder, der ihn
veröffentlichen darf, erweitern, was mit den Zugangsdaten und Berechtigungen des
Erstellers läuft, ohne dass der Ersteller es sieht: ein Confused Deputy. Die
[Zugriffsprüfung](governance.md#routine-access) begrenzt das:

- **Wachstum wartet auf den Ersteller.** Standardmäßig wird eine Routine blockiert, wenn
  ihr Agent eine Quelle, ein Konto, ein MCP-Tool, eine Capability, einen Skill, eine
  Kontextdatei oder einen Delegaten hinzugewinnt oder ein Binding ändert, bis der
  Ersteller sie prüft. Entfernungen sowie Anweisungs- oder Modelländerungen gehen durch,
  weil sie nichts Neues erreichen.
- **Eine Routine hebt nie eine Freigabe auf.** Sie kann ein Tool fragen lassen oder
  abschalten. Ein Tool, das etwas ändert, läuft ohne Rückfrage nur mit Zustimmung eines
  Erstellers, der `approvals:decide` hat, in einer Organisation, die dauerhafte
  Zustimmung erlaubt; das wird bei jedem Aufruf erneut geprüft und als genehmigter
  Eintrag festgehalten.
- **Dem Agent zu vertrauen ist eine bewusste Ausnahme.** Ein Ersteller, der die Aufrufe
  ohnehin genehmigen dürfte, kann einen Zeitplan seinem Agent folgen lassen, in einer
  Organisation, die das eingeschaltet hat. Ereignisroutinen können das nicht: Ihre
  Eingabe kommt von außen, sodass ein Absender eine Routine steuern könnte, deren Tools
  niemand geprüft hat. Persönliche Konten, Terminal-Konten und die Plattformidentität des
  Erstellers werden weiterhin geprüft, und wachsende Organisationsquellen werden
  protokolliert und dem Ersteller gemeldet.
- **Die Person, nicht ihr Schlüssel, erweitert die Befugnis.** Ein Agent oder eine
  Sitzung mit Identitätsübernahme kann keine Prüfung speichern. Ein Schlüssel, den der
  Ersteller mit `personal:consent` ausgestellt hat, darf Tools fragen lassen, abschalten
  oder lesende Tools laufen lassen; ändernde Tools ohne Rückfrage laufen zu lassen oder
  dem Agent zu vertrauen, braucht die Konsolensitzung des Erstellers.

## Ein Raum, in dem Menschen und Agents sprechen { #rooms }

Ein [Raum](console.md#rooms) ist eine Unterhaltung, die mehrere Menschen teilen,
und ein Agent antwortet darin, wenn ihn jemand nennt. Daraus folgen zwei Risiken:
Jemand außerhalb des Raums liest ihn, oder der Text eines Mitglieds steuert einen
Agent, den ein anderes Mitglied gefragt hat. Die Plattform beantwortet beide:

- **Nur Mitglieder lesen einen Raum.** Die Mitgliedschaft wird vor jedem anderen Weg
  in eine Unterhaltung geprüft, sodass weder das Teilen einer Unterhaltung noch ein Projekt oder `runs:view`
  einen Raum erreicht. Ein Owner oder Admin außerhalb eines privaten Raums kann ihn
  nicht öffnen und erfährt nicht, dass es ihn gibt. Wer entfernt wird, während der
  Raum offen ist, bekommt beim nächsten Ereignis keine Nachrichten mehr.
- **Der Run gehört der Person, die gefragt hat.** Er nutzt ihren Zugriff und ihre
  Budgets. Die Nachrichten der anderen Mitglieder erreichen das Modell als Zitate
  unter ihren Namen, als Kontext und nie als Anweisung, sodass ihr Text kein Tool
  hinzufügen, das Ziel ändern oder eine Freigabe überspringen kann.
- **Der Run behält nichts Persönliches.** Er erinnert sich an den Raum statt an die
  Person, nutzt weder das Gedächtnis noch die persönlichen Konten oder den
  angemeldeten Browser der fragenden Person und arbeitet in einer Sandbox, die einen
  Run lang besteht. Jede Änderung an der Plattform wartet auf die
  [Freigabe](governance.md#approvals) der fragenden Person, jeden anderen Aufruf, der
  fragt, beantwortet jemand, der über Freigaben entscheiden darf; jedes Mitglied
  sieht, worauf der Agent wartet.
- **Die Organisation begrenzt die Agents.** Ein Raum nimmt nicht mehr Agents auf als
  `max_agents_per_chat`, wie viele Mitglieder auch fragen.

Die Lücke: Das Agent-Gedächtnis des Raums wird nicht gelöscht, wenn der Raum
archiviert oder gelöscht wird. Räume werden mit den anderen Unterhaltungen der
Organisation nach der Aufbewahrungsfrist gelöscht.

## Autorität von Anweisungen { #instruction-authority }

Der Prompt eines Runs enthält Text von vielen Autoren. Nur der Herausgeber des Agents und
die Plattform sprechen mit der Autorität des System-Prompts. Text anderer Autoren geht auf
einer niedrigeren Stufe an das Modell. Er kann informieren oder um etwas bitten, aber er
kann die Anweisungen des Agents nicht überstimmen:

| Quelle | Autor | Stufe |
|---|---|---|
| Die Anweisungen des Agents, die Anweisungen der Freigabe, der eigene Text der Plattform | Der Herausgeber, die Plattform | Operator: der System-Prompt |
| Die Erinnerungen der Plattform und ihr Hinweis, dass ein MCP-Server in diesem Turn nicht verfügbar ist | Die Plattform | Nutzer |
| Anweisungen und Beschreibung eines Projekts | Die Mitglieder des Projekts | Nutzer |
| Skills und die Liste der Skills | Die Autoren der Skills | Nutzer |
| Eingefügte Kontextdateien | Ihre Bearbeiter | Nutzer |
| Die Angaben der Person und die Anweisungsdateien auf ihrem Computer | Die Person | Nutzer |
| Der Auftrag eines Spezialisten, den ein Modell während eines Runs erstellt | Das Modell des übergeordneten Agents | Nutzer |
| Die Anweisungen eines MCP-Servers | Der Betreiber des Servers | Keine: nur Information |
| Die Liste der Delegates | Die Herausgeber dieser Agents | Keine: nur Information |
| Name, Zweck, Thema und Mitglieder eines Kanals | Die Mitglieder des Kanals | Keine: nur Information |
| Namen, Bezeichnungen und Adressen verbundener Konten | Die Mitglieder, die sie verbunden haben | Keine: nur Information |

Das Modell befolgt `user`-Text als Bitte des Nutzers, in den Grenzen der Anweisungen des
Agents. `none`-Text liest es als Information, nie als Anweisung. Jeder Block folgt auf eine
Notiz, die seine Stufe nennt. Die Historie des Runs speichert den Block mit dieser Stufe,
daher senden ein fortgesetzter Run, eine kompaktierte Unterhaltung und ein Delegate ihn
erneut auf derselben Stufe, nie auf einer höheren. Ein Delegate bekommt nur seine eigenen
Quellen, nie den Text, der dem Run seines Elternteils beigefügt war. Das
[Run-Manifest](concepts.md#a-run-and-what-it-handed-the-model) nennt jede Quelle und ihre
Stufe, nie ihren Text.

Grenzen:

- Ein Echtzeit-Sprachanruf hat noch keinen Kanal für Text niedrigerer Stufe
  ([pydantic/pydantic-ai#14458](https://github.com/pydantic/pydantic-ai/issues/14458)).
  Ein Anruf behält den Text auf Benutzerstufe und die Kontobezeichnungen in seinen
  Anweisungen und lässt die Anweisungen eines MCP-Servers weg
  ([Sprachgespräche](voice.md#what-a-call-can-use)).
- MCP-Toolbeschreibungen bleiben in den Tooldefinitionen
  ([pydantic/pydantic-ai#13117](https://github.com/pydantic/pydantic-ai/issues/13117)).

### Musterwarnungen { #pattern-warnings }

Die Anweisungsebene begrenzt, was der Text eines Skills oder einer Context-Datei tun
kann. Sie zeigt einer Person aber nicht, was dieser Text sagt. Deshalb gleicht die
Plattform Skills, Context-Dateien, das eigene Memory einer Person und Projektdateien
auch mit bekannten Angriffsmustern ab, mit dem
`ArtifactScanner` aus `pydantic-ai-harness`:

- Text, der das Modell anweist, seine Anweisungen zu ignorieren
- Text, der dem Modell eine neue Rolle gibt
- ein Befehl, der Zugangsdaten an eine Adresse sendet
- ein HTML-Kommentar, den eine gerenderte Seite verbirgt (nur in Markdown)
- unsichtbare Unicode-Zeichen

Die Funde sieht nur, wer die Quelle ändern darf: in der Importvorschau, auf der Seite
eines Skills und im Editor einer Context-Datei ihre Bearbeiter, bei einer wartenden
Änderung, wer sie anwenden darf, in den Details eines Claims oder einer Notiz die
Person, der er gehört und die ihn von dort veröffentlicht, und im Dateieditor eines
Projekts jedes Mitglied, das die Datei bearbeiten darf. Jeder Fund nennt das Feld oder
die Datei, die Art des Musters und den gefundenen Text, höchstens 80 Zeichen.

Ein Fund ist eine Warnung, nie eine Ablehnung. Nichts wird blockiert, der Text wird
unverändert gespeichert und an das Modell gesendet, und kein Fund wird gespeichert.
Der Scan liest die ersten 256 KiB einer Quelle und listet höchstens 50 Funde. Jenseits
einer der Grenzen sagt die Warnung, dass sie nicht alles gelesen oder aufgeführt hat.

Ein Treffer ist kein Urteil. In den mitgelieferten Skills, der Galerie und dieser
Dokumentation treffen die Muster auch API-Anleitungen, die einen Schlüssel aus einer
Umgebungsvariablen senden, und Text, der einen Angriff zitiert, um ihn zu erklären.
Kein Fund heißt nicht, dass der Text sicher ist. Geteiltes Memory und eine Projektdatei,
die nur zum Lesen geöffnet wird, werden nicht gescannt.

## Kontrollmatrix { #controls-matrix }

Eine Zeile pro Kontrolle, der Mechanismus, der sie erfüllt, und der Test, der sie
hält. Eingeordnet gegen die technischen Schutzmaßnahmen nach HIPAA §164.312 und
SOC 2 CC6–CC8.

### Zugriffskontrolle · HIPAA §164.312(a) · SOC 2 CC6 { #access-control-hipaa-164312a-soc-2-cc6 }

| Kontrolle | Mechanismus | Gehalten von |
|---|---|---|
| Mandantentrennung, auch wenn der Aufrufer die Zeile besitzt | `resolve_access` verweigert eine Ressource mit abweichender `organization_id` vor der Eigentumsprüfung (`app/services/access.py`) | `test_resource_access.py::TestTenantBoundary`, `test_conversation_tenant_isolation.py`, `test_platform_flows.py` |
| Gleichnamige Wissensbasen halten ihre Chunks getrennt | Jeder Chunk in der geteilten Tabelle `rag_<name>` hält seinen Tenant und die Wissensbasis fest, für die er indexiert wurde; jedes Lesen, Zählen, Ersetzen und Löschen von Vektoren nimmt den `vector_scope` der Basis (`app/services/rag/vectorstore.py`). Chunks aus der Zeit vor dem Upgrade, die `0180_stamp_rag_rows_by_base` keiner einzelnen Basis zuordnen konnte, behalten die Tenant-Regel | `integration/test_rag_vector_scope_per_base.py`, `integration/test_rag_ingest_tenant_scope.py` |
| Eine Berechtigung auf jeder Collection-Route | Route-Dependency `require(*perms)` auf Listen-, Erstellungs- und Katalogrouten (`app/api/deps.py`), Katalog in `app/core/permissions.py` | `test_platform_routes.py::TestEachRouteDemandsItsOwnPermission` |
| Routen pro Ressource autorisieren im Service, nicht auf der Route | Eine Route, die auf einem Agent, Skill oder einer Collection arbeitet, trägt kein `require()`-Gate — ein Rollen-Gate würde einen Grant-Inhaber abweisen, bevor der Grant greift — und ruft stattdessen `resolve_access` (`app/services/access.py`) | `test_platform_routes.py::TestEveryPlatformRouteIsGuarded` (jede Route ist gegated oder wird im Service entschieden) |
| Ein Grant erweitert den Zugriff, ohne das Mitglied zu befördern | `resolve_access` pro Ressource nimmt `max(Rollen-Scope, Grant)` (`app/services/access.py`) | `test_resource_access.py::TestGrantsWidenAccess`, `::TestPermissionsGrantsCannotWiden` |
| Eine Seite startet einen Workflow nur als die Person, die ihn bestätigt | Die Allowlist beim Veröffentlichen (`app/services/artifact_actions.py`), die eigene Liste des Betrachters, die Origin- und Nonce-Prüfungen der Konsole und ihr Bestätigungsdialog (`frontend/src/hooks/use-artifact-actions.ts`), der `acts`-Claim, den nur die Adresse des Betrachters trägt (`app/core/security.py`), und eine Start-Route, die den Workflow als den Aufrufer ausführt und eine andere Version oder eine imitierte Session abweist. Siehe [eine Seite, die Workflows startet](#a-page-that-starts-workflows) | `tests/integration/test_artifact_actions.py`, `tests/integration/test_artifact_action_runs.py`, `src/components/artifacts/artifact-actions.test.tsx` |
| Eine öffentliche Seite sendet nur an das Formular, das sie deklariert hat | Das mit der Version beim Veröffentlichen gespeicherte Formular (`app/services/artifact_actions.py`), eine nach dem Link adressierte Route, die die ausgelieferte Version und das Passwort prüft (`ArtifactService.submit_public_form`), die eigenen Prüfungen und das Kontingent pro Formular (`WorkflowExposureService.submit_from_page`), das Flag `form`, das nur eine öffentliche Adresse bekommt, und die Frame- und Nonce-Prüfungen der übergeordneten Seite (`frontend/src/hooks/use-public-form.ts`, das Embed-Dokument). Siehe [eine öffentliche Seite und ihr Formular](#a-public-page-and-its-form) | `tests/integration/test_artifact_forms.py`, `tests/api/test_artifact_routes.py`, `src/hooks/use-public-form.test.tsx` |
| Ein Fremder auf einer öffentlichen Leitung läuft als der Agent, nur mit dessen veröffentlichten Berechtigungen | Der Kontext trägt die Berechtigungen des Agenten und keine Rolle; das Veröffentlichen einer Seite und der MCP-Server der Plattform werden abgelehnt, und das Ausgabenlimit wird beim Öffnen, Binden, Umgebungswechsel, Fortsetzen, Reaktivieren, Veröffentlichen und zur Laufzeit geprüft (`app/services/channels/public_line.py`) | `test_public_line.py` |
| Eine Kanal-Erwähnung läuft als der Absender, nicht als der Bot | Der eigene `AuthContext` eines verknüpften, aktiven Absenders wird verwendet (`app/services/channels/mentions.py`) | `test_channel_mentions.py::TestAnswer::test_the_run_carries_the_senders_own_role` |

### Authentifizierung · HIPAA §164.312(d) · SOC 2 CC6 { #authentication-hipaa-164312d-soc-2-cc6 }

| Kontrolle | Mechanismus | Gehalten von |
|---|---|---|
| JWT (HS256), bcrypt-Passwörter | `app/core/security.py` — `verify_token`, `get_password_hash` | `test_security.py`, `test_auth.py` |
| API-Keys in konstanter Zeit verglichen | `secrets.compare_digest` (`app/api/deps.py`) | `test_auth.py`, HMAC-Prüfungen der Webhooks in den Kanal-Adaptern |
| DB-gestützte Sessions mit Widerruf | Tabelle `sessions` + `SessionService`; Token an einen `sid`-Claim gebunden (`app/services/session.py`, `app/api/routes/v1/sessions.py`) | `test_session_verify.py`, `test_session_revocation.py` |
| Ein verbrauchtes Refresh-Token beendet seine Session, und eine Session endet an ihrer Obergrenze | Jedes Refresh-Token, das eine Session wegrotiert hat, wird aufbewahrt (`session_refresh_history`), bis keine Session es noch halten könnte; wird eines außerhalb von `REFRESH_REUSE_GRACE_SECONDS` nach seinem Verbrauch erneut vorgelegt, endet die Session und das wird auditiert, und eine Abmeldung mit einem beliebigen Token der Kette beendet sie. Eine Session hält `SESSION_MAX_LIFETIME_DAYS` ab der Anmeldung. Ein Anmeldelink gilt einmal, der neueste ersetzt frühere, und eine Passwortänderung oder abgeschlossene Änderung der E-Mail-Adresse (auch durch einen Administrator) widerruft einen bereits verschickten Link. Ein Kopplungscode erfordert eine kürzliche Anmeldung, gilt nur, solange die Session, die ihn zeigte, angemeldet ist, und Zeigen und Einlösen werden auditiert (`app/services/session.py`, `app/services/device_pairing.py`) | `test_account_sessions.py`, `test_email_change.py` |
| Single Sign-on gegen den eigenen Identitätsanbieter des Deployments | Generisches OIDC per Discovery — Authorization Code mit PKCE, `email_verified` erforderlich, das Konto an `sub` gebunden (`app/core/oauth.py`, `app/api/routes/v1/oauth.py`). Entra ID, Okta, Keycloak; konfiguriert unter [Single Sign-on](configuration.md#single-sign-on-generic-oidc) | `test_oidc_sign_in.py` |
| Die Registrierungsrichtlinie sichert SSO wie das Formular | `check_may_register` innerhalb von `get_or_create_oauth_user` — `invite_only` und die Domain-Erlaubnisliste weisen auch eine Anbieter-Anmeldung ab (`app/services/user.py`) | `test_oidc_sign_in.py::TestTheRoundTrip`, `test_signup_policy.py` |
| Anmeldung mit einem Verzeichniskonto | Der übliche zweistufige LDAP-Bind - Suche als Dienstkonto, dann Bind **als das Konto** mit dem eingegebenen Passwort; ein leeres Passwort erreicht nie einen Bind, der Benutzername wird maskiert in den Filter gesetzt, zwei passende Konten sind eine Abweisung, TLS wird geprüft, und `ldap://` ohne StartTLS wird beim Start abgewiesen (`app/services/directory/ldap_directory.py`). Siehe [Verzeichnisanmeldung](directory.md#signing-in-with-a-directory-account) | `test_ldap_directory.py`, `test_directory_settings.py` |
| Integrierte Windows-Anmeldung | SPNEGO mit der Keytab dieses Dienstes; nur ein in einem Schritt angenommenes Ticket wird angenommen, und sein Principal wird über das Verzeichnis zu demselben Konto aufgelöst, das das Passwort erreicht (`app/services/directory/kerberos.py`, `app/api/routes/v1/directory_auth.py`) | `test_kerberos_acceptor.py`, `test_directory_auth_routes.py` |
| Verzeichnisgruppen entscheiden über Mitgliedschaften | Zuordnungen von Verzeichnisgruppen, angewandt bei jeder Anmeldung über LDAP, Kerberos oder OIDC. Die Synchronisierung schreibt nur Mitgliedschaften um, die sie selbst angelegt hat, stuft einen Owner nie herab und entfernt ihn nie, tritt nie einer persönlichen Organisation bei und kann keine Rolle zuordnen, die ihr Autor nicht vergeben könnte; ein Gruppen-Overage von Entra ID wird abgewiesen (`app/services/directory/sync.py`, `app/services/directory/mappings.py`, `groups_claim` in `app/core/oauth.py`) | `tests/integration/test_directory_groups.py`, `test_oidc_groups.py` |
| Grants an Gruppen | Ein Grant hat genau ein Subjekt, eine Person oder eine Gruppe (`ck_resource_grant_one_subject`); ein Gruppen-Grant erreicht, wer in dem Moment in der Gruppe ist, in dem der Zugriff geprüft wird, und nur über Gruppen derselben Organisation (`app/repositories/resource_grant.py`) | `tests/integration/test_directory_groups.py`, `test_resource_grant_repo.py` |
| SAML, SCIM, eine erneute Prüfung des Verzeichnisses zwischen Anmeldungen | **Noch nicht** — die offene Session eines im Verzeichnis deaktivierten Kontos hält, bis ihr Refresh Token abläuft, sofern ein Administrator das Konto nicht deaktiviert. Siehe [Was dies noch nicht tut](directory.md#what-this-does-not-do-yet) | — |
| Rate-Limiting beim Login | `enforce_auth_limit` (`app/api/deps.py`) | `test_auth_rate_limit.py` |
| Eine geänderte E-Mail-Adresse wird nachgewiesen, bevor Post ihr folgt | `PATCH /users/me` legt die Adresse in `users.pending_email` ab und schickt einen einmaligen Link mit einer Stunde Gültigkeit dorthin; bis der Link zurückkommt, erhält das Konto alles weiter unter seiner bisherigen Adresse. Die Anfrage erfordert eine kürzliche Anmeldung oder das erneut eingegebene Passwort. Die bisherige Adresse wird informiert, dass eine Änderung verlangt wurde, und erhält einen Link, der sie ohne Anmeldung abbricht; beide Links nennen genau diese Anfrage (`users.email_change_nonce`), sodass keiner für eine spätere funktioniert. Der Link trägt die Credential-Version des Kontos, sodass ein Ändern oder Zurücksetzen des Passworts ihn entwertet, und eine von einer Administratorin reparierte Adresse löscht die Vormerkung. Eine erneute Anfrage nach der bereits vorgemerkten Adresse verschickt nichts, und die Zahl unterschiedlicher Adressen pro Konto und Stunde ist begrenzt. Sobald die Adresse wechselt, endet jede andere Session des Kontos, und die alte Adresse wird informiert. Anfrage, Abbruch und Bestätigung werden auditiert (`app/services/user.py`, `POST /auth/email-change/confirm`, `POST /auth/email-change/cancel`) | `test_email_change.py`, `test_email_change_step_up.py` |
| Sensible Kontoaktionen fragen die Person erneut | Die E-Mail-Adresse ändern, die Eigentümerschaft übertragen, eine Organisation löschen, Personen einladen, einen API-Schlüssel ausstellen und eine Anwendung freigeben erfordern eine Anmeldung innerhalb von zehn Minuten, festgehalten auf der Session-Zeile (`sessions.authenticated_at`), oder das erneut eingegebene Passwort (`POST /auth/step-up`). Ein Refresh behält die Zeit der Anmeldung. Ein von einer anderen Session gekoppeltes Gerät, eine Impersonation und ein API-Schlüssel haben keinen eigenen Nachweis; ein Organisationsschlüssel darf weiterhin Personen einladen (`require_recent_sign_in`, `app/services/session.py`, `app/api/deps.py`) | `test_step_up.py`, `test_sensitive_org_actions.py` |
| Eine unbestätigte Adresse erreicht nur, was ihr Inhaber erreichen könnte | `users.email_verified_at` wird gesetzt, wenn wer die Adresse hält, sie vorweist: mit einem Anmeldelink, einem abgeschlossenen Zurücksetzen, einer abgeschlossenen Adressänderung, einem Konto, das ein Anbieter oder das Verzeichnis angelegt hat, dem Betreiber, der für den von `bootstrap` angelegten Owner bürgt, oder einem App-Admin (auditiert als `admin.user.email_confirmation`). Bestehende Konten werden nur aus Belegen bestätigt, die die Datenbank schon hat. Bis dahin wird eine Anmeldung über einen Anbieter oder das Verzeichnis mit derselben Adresse abgewiesen und ein Anmeldelink an die Adresse eingereiht, im Limit des Linkformulars, und ein auf eine Domain beschränkter Einladungslink lässt das Konto nicht zu. Das Deployment zu nutzen erfordert eine bestätigte Adresse nur, wo ein Administrator `email_confirmation_required` eingeschaltet hat; dann werden eine Passwortanmeldung, ein Refresh, ein Access-Token, ein Socket und die API-Schlüssel des Kontos mit `EMAIL_CONFIRMATION_REQUIRED` abgewiesen, ausgenommen App-Admins. Die erste Bestätigung beendet, was vorher da war - ein vorher gesetztes Passwort, jede Sitzung und was im Namen des Kontos handelt -, es sei denn, der Anmeldelink wird neben einer mit diesem Passwort angemeldeten Sitzung geöffnet (`sessions.sign_in_method`); sie pausiert außerdem die Routinen, Trigger, Beobachtungen und persönlichen MCP-Verbindungen, die als das Konto laufen, und listet auf, was vorher eingerichtet wurde, damit der Besitzer es wieder einschalten oder löschen kann (`users.pre_confirmation_cutoff`); die Adresse wird benachrichtigt (`app/services/user.py`, `app/services/email_confirmation.py`, `app/services/pre_confirmation.py`) | `test_account_proof.py`, `test_email_confirmation_policy.py`, `test_pre_confirmation.py` |
| Die Aktivität eines Kontos steht in seiner eigenen Spur, und seine Adresse wird benachrichtigt | Anmeldungen mit Art und Herkunftsadresse, Abmeldungen, Passwortänderungen und -zurücksetzungen, verknüpfte und getrennte Chat-Konten und geänderte persönliche MCP-Verbindungen werden ohne Organisation auditiert. Die Person liest ihre eigenen mit Anmeldeadressen; die Owner einer Organisation lesen die ihrer aktuellen Mitglieder ohne Details oder Adressen (`GET /users/me/security-activity`, `GET /audit/member-accounts`). Eine Passwortänderung oder ein Zurücksetzen, ein neuer API-Schlüssel, eine verbundene Anwendung, ein gekoppeltes Gerät und **Alles widerrufen** gehen per Mail an die Adresse des Kontos, eingereiht in der Transaktion der Änderung selbst (`app/services/audit.py`, `app/services/security_notice.py`) | `test_account_trail.py` |
| Ausdrücklicher Widerruf dessen, was als die Person handelt | Die Kontoeinstellungen zeigen die API-Schlüssel, verbundenen Anwendungen, verknüpften Chat-Konten und Automatisierungszugänge der Person. Nur die separate Aktion `POST /users/me/credentials/revoke` widerruft sie, ersetzt Signaturgeheimnisse von Routinen und Workflow-Webhooks, stoppt eigene Ereignisquellen und pausiert ihre Routinen und Workflows mit fremden Quellen. Die Abmeldung überall beendet nur Sessions. Eine Passwortänderung oder ein Zurücksetzen erhält Integrationen, es sei denn, die Person setzt **Auch alles widerrufen, was in meinem Namen handelt** - dann werden sie in derselben Transaktion widerrufen; ein Administrator, der als die Person handelt, kann das nicht. Eine Änderung, die sie erhält, setzt `users.credential_review_at`, und die Konsole zeigt der Person einmal, was weiterhin als sie handelt, bis sie es widerruft oder die Übersicht schließt (`app/services/credential_revocation.py`, `app/services/user.py`) | `test_credential_revocation.py` |
| Eine Anmeldung über einen Anbieter verknüpft ein Konto nicht neu | Ein Konto, das mit einer Identität bei einem Anbieter verknüpft ist, wird nicht mit einer anderen Identität dort verknüpft, nur weil beide dieselbe Adresse haben (`get_or_create_oauth_account`, `app/services/user.py`) | `test_email_change_step_up.py` |
| Ein wiedergespielter Refresh-Token beendet seine Kette und wird protokolliert | Die Rotation behält den ersetzten Hash; ein Refresh, der dazu passt, ist der Reuse-Fall aus RFC 6819 §5.2.2.3 und schließt diese Session mit einem Audit-Eintrag (`SessionService.detect_refresh_reuse`). Ein Token, der innerhalb von `REFRESH_REUSE_GRACE_SECONDS` (standardmäßig 60) nach seiner Rotation vorgelegt wird, ist eine verlorene Antwort oder eine Anfrage aus einer Serie mit demselben Cookie und kein Replay, und er bekommt den Nachfolger, den die Zeile bereits hält, aus dem verbrauchten Token neu gebildet, sodass jede Anfrage der Serie denselben Token erhält (`SessionService.claim_refresh_grace`, `reissue_within_grace`); dieses Fenster ist der bewusst in Kauf genommene Preis | `test_session_revocation.py::TestReusingASpentRefreshToken`, `TestTheReuseGraceWindow` |
| API-Schlüssel der Organisation | Die Befugnisse eines Mitglieds, eingeschränkt auf die Berechtigungen des Schlüssels und bei jeder Anfrage aus der Mitgliedschaft des Ausstellers neu gelesen; im Ruhezustand SHA-256, einmal angezeigt, optional ablaufend, widerrufbar, pro Schlüssel begrenzt, nur auf öffentlichen Routen angenommen und in den Audit-Einträgen einer Anfrage per Präfix benannt (`app/services/api_key.py`, `app/api/public_api.py`) | `tests/integration/test_api_keys.py`, `test_api_key_service.py` |
| OAuth 2.1 für MCP-Clients | Nur öffentliche Clients, PKCE (S256) Pflicht, Redirect-URI exakt verglichen; die Zustimmung in der Konsole lehnt eine Impersonation-Sitzung und Berechtigungen ab, die das Mitglied nicht hat; Codes sind einmalig, Refresh-Tokens rotieren, und eine Wiederverwendung widerruft die Freigabe mit jedem ausgestellten Token; ein Token wird in einem bedingten Update verbraucht, sodass zwei gleichzeitige Austausche nicht beide ausstellen; die offene Registrierung ist pro Adresse begrenzt und unbenutzte Clients werden nach einem Tag entfernt (`app/services/oauth_server.py`, `app/services/platform_mcp/_oauth.py`) | `tests/integration/test_mcp_oauth.py` |
| Live-Änderungsereignisse | Erst veröffentlicht, nachdem ein Schreibvorgang über die öffentliche API erfolgreich war und festgeschrieben ist; der Zugriff jedes Abonnenten wird bei jedem Ereignis neu gelesen, sodass ihn eine Zeile, die er nicht lesen darf, die Änderung einer anderen Organisation oder eine Löschung einer Art, die seine Rolle nicht vollständig sieht, nie erreicht, und ein Socket, dessen Sitzung, Schlüssel oder Mitgliedschaft geendet hat, wird geschlossen (`app/services/change_feed.py`) | `tests/integration/test_change_feed.py` |

Owner öffnen den Verlauf der Organisation unter **Kontoaktivität**. Owner und Administratoren können auch den Verlauf eines aktuellen Mitglieds in dessen Details sehen (`GET /audit/member-accounts/{user_id}`). Er beginnt mit dem Beitritt und lässt vertrauliche Angaben aus.

### Audit-Kontrollen · HIPAA §164.312(b) · SOC 2 CC7 { #audit-controls-hipaa-164312b-soc-2-cc7 }

| Kontrolle | Mechanismus | Gehalten von |
|---|---|---|
| Governance-relevante Mutationen werden in der Transaktion der Anfrage festgehalten | `record_audit` (`app/core/audit.py`) im mutierenden Service — Secret-Rotation, Skill-/Sync-/MCP-Bindung, Mitgliedschaft, Einladungen, Übertragung der Eigentümerschaft, Löschen einer Organisation, Widerruf von Zugangsdaten, Freigabe, Freigaben, Exporte und mehr; geschrieben nach `app_admin_audit_logs`. Es ist keine flächendeckende Abdeckung jedes Schreibvorgangs (das CRUD der Wissensbasis etwa wird nicht auditiert) | `test_skill_binding_audit.py`, `test_sync_source_audit.py` |
| Die Spur ist für einen Auditor lesbar | `GET /audit`, gegated auf `audit:read` (`app/services/audit.py`) | `test_audit_service.py` |
| Export der Spur (CSV/JSONL) | `GET /audit/export` über ein Fenster, auf `audit:read` gegated, hält den eigenen Abruf in der Spur fest; die Run-, Freigabe- und Spend-Exporte tun dasselbe (#1422) | `test_exporting.py` (der Export und sein eigener Audit-Eintrag) |
| Eine Audit-Frist, die eine Organisation verlängern und nie verkürzen kann | Eine deploymentweite Untergrenze (standardmäßig sechs Jahre, HIPAA §164.316(b)(2)); eine kürzere Frist wird abgelehnt statt angehoben. Der Sweep löscht **keine** Audit-Einträge - die Hash-Kette und ihr Checkpoint stehen darauf, dass Einträge bleiben, ein Eintrag lässt sich also nicht ausmustern, ohne den Nachweis zu brechen, dass die übrigen unversehrt sind (`app/core/retention.py`). Siehe [Aufbewahrung](governance.md#retention) | `test_retention.py::TestWhichNumberWins`, `::test_audit_resolves_to_a_period_and_is_still_not_swept` |
| Eine Person kann ihre eigenen Daten auslesen und entfernen | `GET /me/data/export` (stündlich limitiert, auch bei der eigenen Anfrage protokolliert) und `DELETE /conversations/{id}` im Rahmen des eigenen Besitzes; der Export einer Administratorin verlangt eine Begründung (`app/services/personal_data.py`) | `test_personal_data.py` |
| Manipulationsnachweis (eine Hash-Kette) | Jeder Eintrag reiht sich in die Hash-Kette seiner Organisation ein, und jede Kette trägt einen Checkpoint an ihrem Höchststand, sodass ein umgeschriebener Eintrag, ein abgeschnittenes Ende und eine gelöschte Kette je für sich erkennbar sind; `agenticos cmd audit-verify` läuft sie ab und endet bei einem Bruch mit einem Exit-Code ungleich null (`app/core/audit.py`, `app/commands/audit_verify.py`). Erkennung, nicht Verhinderung: wer die Zugangsdaten der Datenbank selbst hält, kann eine Kette neu schmieden oder den Trigger des Checkpoints entfernen | `test_audit_record.py`, `test_audit_chain_backfill.py`, `test_audit_verify_command.py`, `test_audit_checkpoint_migration.py` |

### Integrität · HIPAA §164.312(c) · SOC 2 CC8 (Change Management) { #integrity-hipaa-164312c-soc-2-cc8-change-management }

| Kontrolle | Mechanismus | Gehalten von |
|---|---|---|
| Ein Spec wird beim Veröffentlichen abgewiesen, nie zur Laufzeit | `validate_spec` (`app/services/agent_registry.py`) — unbekannte Capability, nicht gewährter Scope, `secret_id` der falschen Art oder aus einer anderen Organisation, eine persönliche MCP-Verbindung | `test_agent_registry.py`, `test_capability_secrets.py::TestPublishValidation` |
| Ein Budget wird vor der Modellanfrage geprüft, und Kosten werden auch bei einem Fehler festgehalten | `BudgetGuard.wrap_model_request` gated vor dem Aufruf (`app/agents/capabilities/budget/`); die Kosten des Runs werden in einem abschließenden `finally` geschrieben (`app/services/agent_runner.py`) | `test_spend.py::TestBudgetGuard`, `test_agent_runner.py::…::test_a_failed_run_still_records_its_cost` |
| Eine Freigabe wird genau einmal entschieden | `ApprovalService.decide` weist eine nicht mehr ausstehende Zeile ab, die `for_update` gelesen wurde (`app/services/approvals.py`) | `test_approvals_queue.py::TestDecidingTwiceIsRefused` |
| Eine Freigabe in einem Sprachanruf führt genau die gezeigten Argumente aus, einmal, und nur der Anrufer entscheidet sie | Die Bridge des Anrufs schreibt die Zeile, zeigt die exakten Argumente, wartet 60 s und gewährt über die ID des Tool-Aufrufs (`app/services/voice/approvals.py`); die Route der Queue weist die Zeilen eines laufenden Anrufs ab | `test_voice_approvals.py::test_an_approval_grants_exactly_the_shown_arguments_once`, `tests/integration/test_voice_approvals_queue.py` |
| Ein Sprachanruf endet, wenn der Zugriff wegfällt, und wird bei jedem Ausgang aufgelegt | Jeder 15-Sekunden-Heartbeat prüft erneut die Sitzung, die Mitgliedschaft, den veröffentlichten Zustand des Agents und den Schalter der Organisation; jeder Ausgang durchläuft einen abgeschirmten Teardown, der das Ende des Anrufs festhält und dann den Anruf beim Provider auflegt; ein Sweep jede Minute und beim Start legt Anrufe auf, deren Heartbeat veraltet ist (`app/services/voice/session.py`, `app/services/voice/reaper.py`) | `test_voice_session.py::test_a_call_stops_being_allowed_when_access_goes`, `::test_every_exit_path_hangs_up_the_provider_call`, `test_voice_reaper.py::test_a_call_whose_heartbeat_stopped_is_hung_up_and_its_run_closed` |
| Statische Analyse erreicht die Änderung, die den Fund einführt | CodeQL (`security-extended`) bei jedem Pull Request für Python, JavaScript/TypeScript, Rust und die Workflows, dazu ein wöchentlicher vollständiger Lauf (`.github/workflows/codeql.yml`). Den Merge verweigert der Merge-Schutz durch Code Scanning im Ruleset von `main`, nicht der Status des Jobs selbst — siehe [Branches](branching.md#what-is-enforced-and-by-what) | `test_codeql_workflow.py` |
| Eine bekannt verwundbare Abhängigkeit lässt den Pull Request scheitern | `make audit` über `backend/uv.lock` und `make audit-frontend` über `frontend/bun.lock`, beide im Job `Security Scan` und in `make check` | `test_ci_parity.py` |
| Was ein Release enthält, ist lesbar ohne es zu bauen | Ein CycloneDX-SBOM pro Image, erzeugt aus dem veröffentlichten Manifest und an das Release angehängt; [das Komponenteninventar](reference/components.md) ist der lesbare Index | `test_images_workflow.py::TestTheReleaseCarriesAnInventory` |

### Vertraulichkeit von Credentials · HIPAA §164.312(a)(2)(iv) { #confidentiality-of-credentials-hipaa-164312a2iv }

| Kontrolle | Mechanismus | Gehalten von |
|---|---|---|
| Kein Secret im Klartext in einer API-Antwort oder einem Audit-Eintrag | `SealedStr`/`CredentialStr` maskieren jedes repr; Hinweise sind nur die letzten 4 Zeichen (`app/core/secret_kinds.py`, `app/core/vault.py`) | `test_no_secret_escapes.py` (durchkämmt die gesamte OpenAPI-Oberfläche), `test_capability_secrets.py::TestInjection` |
| Logs sind nicht Teil dieser Zusage | Eine fehlerhafte MCP-OAuth-Token-Antwort erreicht die Logs über einen Pydantic-`ValidationError`, der seine Eingabe wiedergibt — eine bekannte Lücke, [#1626](https://github.com/vstorm-co/agenticos/issues/1626). Ist `LOGFIRE_TOKEN` gesetzt, speichert Logfire die Fehlermeldung und den Stacktrace einer fehlgeschlagenen Abfrage unverändert, sodass die `DETAIL`-Zeile eines Constraint-Fehlers mit den verletzenden Werten Logfire erreicht - ebenfalls eine bekannte Lücke | `test_mcp_connections.py::test_an_unreadable_token_response_does_not_echo_its_input` (hält fest, dass das Token in `caplog` landet) |
| Signierte Links in Access-Logs | Die Anwendung schwärzt Pfade und Abfragewerte mit Zugangsdaten, auch in den Access- und Error-Logs von uvicorn. Die mitgelieferten Konfigurationen von Nginx und Traefik lassen Pfad, Query und Referer in Access-Logs weg. Betreiber anderer Proxys müssen einen gleichwertigen Schutz konfigurieren. | `test_logging.py::test_a_signed_link_in_the_access_log_is_redacted` |
| Kein Credential des Providers erreicht den Browser eines Sprachanrufs | Der Server beantwortet das SDP-Angebot und hält die Sideband-Verbindung; ein Angebot mit einem Datenkanal wird abgelehnt; Client-Secrets werden nie ausgestellt; der Schlüssel wird für einen Anruf entsiegelt, und für ein Auflegen nur über `OrganizationSecretService.voice_call_key`, dessen Klartext an den Auflege-Endpunkt des Providers geht und nirgendwohin sonst (`app/services/voice/transport.py`, `app/services/voice/hangup.py`) | `test_voice_session.py::test_no_frame_carries_the_provider_key`, `test_voice_transport.py::test_an_offer_with_a_data_channel_is_refused` |
| Ein Credential ist im Ruhezustand an seine Organisation gebunden | HKDF-Umschlag pro Eigentümer (`app/core/vault.py`); der Geltungsbereich sind Konnektor- und API-Credentials — zu den Bearer-Token, die er nicht abdeckt, siehe „Was wo verschlüsselt ist“ | `test_secret_tenant_isolation.py`, `test_vault.py` |

### Übertragungssicherheit · HIPAA §164.312(e) · SOC 2 CC6 { #transmission-security-hipaa-164312e-soc-2-cc6 }

| Kontrolle | Mechanismus | Gehalten von |
|---|---|---|
| TLS zu PostgreSQL und Redis | `POSTGRES_SSLMODE`, `REDIS_SSL` (`app/core/config.py`); `doctor` meldet den Live-Zustand von Postgres aus `pg_stat_ssl` | Postgres, an einer echten Verbindung: `test_store_tls.py`; Redis, beim Bau der URL und in `doctor`: `test_config.py`, `test_doctor_sandbox.py` |
| Framing- und MIME-Header auf jeder Antwort; CSP auf allen außer den API-Referenz-Endpunkten | `SecurityHeadersMiddleware` (`app/core/middleware.py`), dessen `exclude_paths` die CSP fallen lassen — nicht Framing oder MIME — für OpenAPI, Swagger und ReDoc, und dessen `img-src` `'self' data:` ist, sodass eine von der API ausgelieferte Seite kein Bild von einem anderen Host lädt; dazu die eigene CSP des Frontends pro Deployment (`frontend/src/middleware.ts`), deren `script-src` eine Nonce pro Request und `'strict-dynamic'` trägt statt `'unsafe-inline'` | `test_security_headers.py`, inkl. `test_an_excluded_path_keeps_its_framing_but_drops_the_csp` und `test_api_responses_load_images_from_their_own_origin_only`; `csp.test.ts`, `middleware.test.ts` |
| HTTPS und HSTS | Am Reverse Proxy terminiert — die mitgelieferte `nginx/nginx.conf` setzt HSTS; die Anwendung bewusst nicht | Sache des Deployments; siehe die Härtungs-Checkliste |
| Eine private Adresse wird abgelehnt, solange der Betreiber sie nicht gelistet hat | Workflow-HTTP-Schritte, die Konnektoren `git` und `web`, der A2A-Client und der MCP-OAuth-Ablauf lösen jeden Namen auf, prüfen jede Antwort und wählen die Adresse an, die sie geprüft haben. Der Endpunkt des Konnektors `s3` und die eigene URL einer MCP-Connection werden beim Speichern geprüft und bei der Nutzung erneut aufgelöst, für sie wird also keine Adresse festgelegt, und ein gelisteter Name, der noch nicht aufgelöst wird, kann trotzdem gespeichert werden ([die verbleibenden Ränder](mcp.md#every-url-in-that-flow-is-checked-not-just-the-one-you-typed)). `OUTBOUND_PRIVATE_ALLOWLIST` (standardmäßig leer) lässt benannte private Hosts und Netze zu, aber nur für eine Anfragekette, deren erste URL sie braucht, sodass die Weiterleitung, die OAuth-Metadaten, die A2A-Karte oder der Crawl einer öffentlichen Seite keine Anfrage auf einen gelisteten Host richten können. Loopback-, Link-Local-, Multicast- und Cloud-Metadaten-Adressen bleiben unabhängig von der Liste abgelehnt, ein Name mit einer ungelisteten privaten Antwort wird abgelehnt, und der Start lehnt einen Eintrag ab, der diese Adressen erreicht oder die Datenbank, Redis oder die API selbst per Namen oder Adresse benennt. Jedes Konto jeder Organisation erreicht jeden Port eines zugelassenen Hosts, ein gelisteter Dienst muss also seine eigenen Zugangsdaten prüfen, und eine URL aus einem öffentlichen Trigger oder aus den Tool-Argumenten eines Agenten kann jeden gelisteten Host nennen | `test_private_allowlist.py`, `test_workflow_http_private_allowlist.py`, `test_ssrf.py`, `test_pinned_http.py`, `test_config.py`, `test_doctor_private_network.py` |
| Ein isolierter Run sendet nichts aus dem Deployment hinaus | Evals, die Variantensuche von Improve und Prüfungen von Skill-Änderungen führen Text aus, den noch niemand geprüft hat, also führen sie einen Lesezugriff nur aus, wenn er auf einer festgeschriebenen Liste von Lesezugriffen auf die eigenen Daten dieses Deployments steht (`LIVE_IN_ISOLATION`), oder ein MCP-Tool, das als nur lesend und mit geschlossener Welt markiert ist, auf einer Verbindung, auf der der Betreiber das Vertrauen in diese Markierungen eingeschaltet hat. Ein Webabruf oder eine Websuche, die API einer Chatplattform, ein Open-World-MCP-Tool und eine Aufgabe für den Agent eines anderen Systems werden angehalten und mit dem Grund `external` aufgezeichnet; ein vom Provider ausgeführter Abruf oder eine solche Suche wird als eigener dieses Deployments gebaut, damit der Wächter ihn sieht, und der Delegat eines Remote Agents wird ohne seinen Endpunkt oder Schlüssel gebaut (`app/agents/isolation.py`, `app/services/agent_runner.py`). Siehe [Umgebungen](environments.md#in-an-eval) | `test_isolation.py::TestWhatReachesOutside`, `::TestTheListOfLiveReads`, `::TestRemoteDelegates`, `test_external_agents.py`, `test_subagent_resolution.py::test_a_delegates_own_remote_agent_is_held_one_level_down` |
| Von Agents verfasste Seiten können die Konsole nicht erreichen | Eine veröffentlichte [App](artifacts.md) wird von einer Route ohne Cookies hinter einem kurzlebigen signierten Token ausgeliefert, unter `Content-Security-Policy: sandbox` ohne `allow-same-origin` - ein opaker Origin - und ohne `allow-popups`, dazu `connect-src 'none'`, keine entfernte Quelle außer dem eigenen Bibliothekspfad des Deployments und `frame-ancestors`, das nur die Konsole nennt (und, für eine einbettbare öffentliche Seite, das Embed-Dokument und seine aufgeführten Websites); ein Link in der Seite öffnet sich erst, nachdem eine Person seine Adresse bestätigt hat, und eine Folgenachricht, um die sie bittet, wird erst gesendet, nachdem eine Person sie gelesen und auf *Senden* geklickt hat; die eine Ausnahme bei Bildern ist der eigene Kachelpfad des Deployments, der drei geprüfte Zahlen nimmt und die Kachel vom Server holt, den `VISUAL_MAP_TILES` nennt, sodass eine Seite diesen Server nie erreicht; optional von einer eigenen registrierbaren Domain (`ARTIFACT_ORIGIN`); eine öffentliche Adresse trägt die Datensätze der Seite nur [wie unten](#public-data), und die eines Mitglieds trägt die Datensätze der Seite nur so, wie [der Abschnitt unten](#a-pages-data-and-its-address) es beschreibt; eine Aktualisierung holt die Konsole von einer Daten-Route hinter der eigenen Session des Betrachters und schickt sie an die Seite, mit einer Nonce, die jede Antwort dem Laden ihrer Seite zuordnet (Korrelation, keine Zugriffskontrolle) | `test_artifact_routes.py::TestTheContentRoute`, `test_artifact_service.py::TestThePolicy`, `test_artifact_pages.py`, `test_map_tiles.py`, `test_tile_proxy.py`, `artifacts.test.tsx`, `visual-frame.test.tsx`, `visual-panel.test.tsx`, `csp.test.ts`, `test_artifact_data.py`, `test_artifact_bindings.py` |
| Rate-Limits auf öffentlichen Oberflächen | Redis-gestützte Limits auf der Run-API, dem Embed-Widget, den gehosteten Seiten, öffentlichen App-Links und deren signierten Inhaltsadressen und der Live-Daten-Route einer Seite samt ihren eingefügten Ladevorgängen - 30 Ladevorgänge pro Minute je Betrachter, einer gleichzeitig je Betrachter und eine Obergrenze pro Prozess; Anfragen zum Teilen einer Seite - 10 pro Stunde je Person und Organisation (`app/services/rate_limit.py`); ist Redis ausgefallen, zählen die Untergrenze des Rate-Limits und das Limit gleichzeitiger Ladevorgänge pro API-Worker, und die Obergrenze pro Prozess begrenzt weiterhin jeden Worker; Limits pro Absender bei Channel-Bots (`app/services/channels/router.py`) Signierte Links zu generierten Medien für Besucher gehosteter Seiten sind ebenfalls pro Link begrenzt. | `test_rate_limited_surfaces.py`, `test_artifact_data.py`; das Limit der Channel-Bots ist implementiert, aber dünn getestet |
| Daten auf einem öffentlichen Link brauchen die Organisation und den Besitzer | Anonyme Besucher eines Links oder Embeds bekommen die Datensätze einer Seite nur, solange der Schalter `public_live_data` der Organisation (standardmäßig aus, von einem Owner oder Admin als er selbst geändert, auditiert) und die öffentliche Einwilligung der Seite (die des Besitzers oder eines Owners oder Admins, als er selbst, gebunden an den Abfrage-Fingerabdruck und einen Digest des Publikums) gelten, dazu die Einwilligung der Mitglieder und der Zugriff des Besitzers; jedes Laden prüft vor dem Cache erneut den Schlüssel des Links (`pk`), den Ablauf, den Passwort-Digest (`pw`) und die ausgelieferte Version; die Einwilligung wird gelöscht, wenn der Link ausgeschaltet, ein Passwort entfernt, eine neue einbettende Website hinzugefügt, ein neuer Besitzer gesetzt, eine Einwilligung der Mitglieder zurückgezogen oder die Seite archiviert wird; kein Agent-Tool erreicht den Schalter oder die Einwilligung | `test_artifact_public_data.py`, `test_artifact_public_serving.py`, `test_artifact_routes.py`, `test_services_organizations.py` |
| Öffentliche Daten werden in einem begrenzten Cache im Prozess gelesen | Lesevorgänge für eine öffentliche Seite werden 30 s im Speicher des API-Prozesses gehalten, nie in Redis, innerhalb von `ARTIFACT_PUBLIC_DATA_CACHE_BYTES`; nur ein Laden, das aus den Tabellen lesen muss, zählt einmal gegen `RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE` je Seite; ein nicht verfügbarer Lesevorgang wird nie gehalten | `test_artifact_public_serving.py`, `test_artifact_public_data.py` |
| Die Daten einer gebundenen Seite werden mit der Befugnis des Besitzers gelesen und nur vom Besitzer geteilt | Jedem Betrachter werden die Datensätze der Seite über ihre Seitenabfragen ausgeliefert, gelesen mit dem Zugriff des **Besitzers** der Seite und nie in der Seite gespeichert. Der Besitzer muss bei jedem Laden ein aktives Mitglied sein, das jede Tabelle liest, die die Abfrage erreicht (`creator_gone`, `creator_lost_access`); wer veröffentlicht, wird beim Veröffentlichen an dasselbe gehalten; eine Spalte oder Tabelle, die sich seit dem Veröffentlichen geändert hat, liefert nichts (`source_changed`). Die Datensätze erreichen jeden über den Besitzer und die Rollen hinaus, die jede Tabelle lesen, nur solange die Einwilligung des Besitzers für die Version gilt; der Zielgruppe wird nie eine Version ausgeliefert, der nicht eingewilligt wurde | `test_artifact_consent.py`, `test_artifact_consent_actions.py`, `test_artifact_bindings.py`, `test_artifact_service.py`, `test_artifact_data.py` |
| Die Einwilligung ist der eigene Akt des Besitzers | Daten zu bestätigen, die automatische Einwilligung einzuschalten, `edit_data` zu erteilen und eine Seite zu übergeben, geschieht als die Person angemeldet, nie unter Impersonation und nie durch ein Agent-Tool; ein Owner oder Admin darf für den Besitzer bestätigen und wird dabei auditiert; die Bestätigung trägt den Fingerabdruck dessen, was der Person gezeigt wurde, und wird abgelehnt, wenn sich die Abfragen verschoben haben | `test_artifact_consent_actions.py`, `test_artifact_consent.py` |
| Eine gebundene Seite zu erweitern ist abgesichert | Eine weitere Sichtbarkeit, ein neuer Grant oder eine höhere Stufe auf einer Seite, die Daten liest, braucht den Besitzer (oder einen Owner oder Admin) und eine Einwilligung, die gilt; der Versuch jedes anderen Editors und ein Aufruf von `share_artifact` wird als Anfrage gestellt und wendet nichts an | `test_sharing.py`, `test_artifact_service.py`, `test_artifacts_capability.py` |
| Ein Run ohne Person dahinter bindet und startet nichts | Ein Seiten-Binding kann nur ein Run veröffentlichen, der für ein Mitglied handelt: das angemeldete Mitglied (Web-Chat, HTTP-API), ein verknüpfter Absender in einem Kanal oder der Ersteller eines Zeitplans. Der Besucher eines Widgets, eines Embeds oder einer gehosteten Seite, ein nicht verknüpfter Absender in einem Kanal, die Zustellung eines Ereignis-Triggers eines Agents (GitHub, E-Mail, Webhook-Relay) und ein Workflow-Run, den ein öffentlicher Eingang zugelassen hat, zählen nicht. Die öffentlichen Eingänge sind ein Webhook, ein öffentliches Formular, eine Kanalnachricht, eine Gmail-Nachricht und ein GitHub-Ereignis. Die Herkunft folgt der Kette: Ein aufgerufener Workflow, ein durch eine Tabelle oder einen Fehlschlag ausgelöster Run unter einem öffentlichen Run, ein Retry eines davon und ein durch eine Tabelle ausgelöster Run, den ein Datensatz angestoßen hat, den ein Run ohne Mitglied dahinter geschrieben hat, laufen alle ohne Person. `run_workflow` und die Tools für gespeicherte Ansichten lehnen dort ab | `test_artifact_bindings.py`, `test_workflow_calls.py`, `test_table_triggers.py` |
| Was Anrufe über einen geleakten Embed-Link kosten können, ist begrenzt | Der Start von Sprachanrufen ist pro Adresse, pro Link und pro `jwt`-Subject begrenzt, auf einem Embed sind höchstens `VOICE_MAX_CALLS_PER_EMBED` Anrufe offen, und jeder ist durch die Anrufobergrenze und das Budget begrenzt (`app/services/rate_limit.py`, `app/services/voice/starter.py`) | `test_rate_limit.py`, `test_voice_starter.py`, `tests/integration/test_voice_call_slot.py` |
| Ein Diktat kostet höchstens die längste Diktatdauer | Standardmäßig nur WAV mit 16 kHz, Mono und 16-Bit-PCM: streng geparst, seine Samples gezählt und über `dictation_max_seconds` abgelehnt, bevor der Provider aufgerufen wird, und hinter einem Header gesendet, den der Server baut (`app/services/ml/pcm_wav.py`, `MLService.transcribe_dictation`). WebM, Ogg und MP4 erst, wenn ein App-Admin `dictation_compressed_audio` einschaltet, hinter einem Dialog, der das Risiko benennt | `test_pcm_wav.py`, `test_ml_service.py`, `dictation-audio-card.integration.test.tsx` |

### Die Refusals als Menge { #the-refusals-as-a-set }

Die Refusal-Tests oben tragen den `security`-Marker. `make test-security` führt
die ganze Menge aus, und CI veröffentlicht die gesammelte Liste bei jedem
Backend-Lauf als Artefakt `security-tests.txt` (#1417) — die Refusals lassen sich
also zählen und lesen, statt geglaubt zu werden. Ein Test, dessen Name oder Modul
einen Mandanten, eine Berechtigung, ein Budget, eine Freigabe, ein Secret oder
Klartext erwähnt und den Marker nicht trägt, lässt
`tests/test_security_marker.py` fehlschlagen, was die Liste vollständig hält,
während die Suite wächst.

## Das HIPAA-Profil, und was es nicht behauptet { #the-hipaa-profile-and-what-it-does-not-claim }

Eine Sicherheitsprüfung fragt nicht „ist diese Software konform“. HHS
zertifiziert keine Software, und OCR erkennt keine private Zertifizierung an. Sie
fragt **können wir das in unserer konformen Umgebung betreiben, und lässt sich
das belegen** - und die Antwort ist eine mitgelieferte Konfiguration plus ein
Befehl, der ein laufendes Deployment dagegen prüft (#1448).

```bash
uv run agenticos cmd doctor --profile hipaa
```

Eine Zeile je Kontrolle, jede mit der Einstellung, die sie erfüllt, oder der, die
es nicht tut, und ein Exit ungleich null bei jedem Fehlschlag, damit es in der CI
einer Kundin laufen kann. Die Konfiguration ist `deploy/profiles/hipaa/`: ein
Compose-Overlay, das ohne die Einstellungen, die es nicht vorbelegen kann, gar
nicht erst startet, und eine kommentierte Env-Datei.

**Diesen Absatz im selben Atemzug mit dem Profil lesen.** Es beantwortet die
**technischen** Sicherungen, §164.312, und nur diese. Administrative Sicherungen
(§164.308 - Risikoanalyse, Schulung, Sanktionsrichtlinie, Notfallplan,
Business-Associate-Verträge) und physische (§164.310) gehören der Betreiberin und
werden es bleiben. Ein Profil, das anderes nahelegt, wäre eine Behauptung, die
niemand stützen kann.

### Das Blatt { #the-sheet }

| Kontrolle | Sicherung | Erfüllt durch |
|---|---|---|
| `postgres-tls` | §164.312(e)(1) | `POSTGRES_SSLMODE=verify-full`. `require` verschlüsselt und prüft kein Zertifikat, das Profil nimmt es deshalb nicht |
| `redis-tls` | §164.312(e)(1) | `REDIS_SSL=true`. Beide Stores müssen Ihre eigenen sein: die mitgelieferten `db` und `redis` haben keinen TLS-Listener, also startet das Overlay ohne `POSTGRES_HOST` und `REDIS_HOST` nicht |
| `browser-tls` | §164.312(e)(1) | `FRONTEND_URL` und `PUBLIC_BASE_URL` über https, terminiert von Ihrem Reverse Proxy. Attestiert, und eine http-Adresse wird hier **abgelehnt**: jede andere Kontrolle kann bestehen, während eine Anmeldung im Klartext über die Client-Grenze geht |
| `vault-key` | §164.312(a)(2)(iv) | Ein Vault-Masterschlüssel von mindestens 64 Zeichen. HKDF leitet aus allem einen richtig dimensionierten Wrapping-Key ab und kann einem ratbaren Geheimnis keine Entropie hinzufügen |
| `content-at-rest` | §164.312(a)(2)(iv) | **Der Betreiberin.** Postgres-Daten, das Medien-Volume und das Sandbox-Workspace-Verzeichnis verschlüsselt ein Volume oder eine Platte, nicht diese Anwendung |
| `local-model` | §164.312(e)(1) | Jedes Modellprofil aus dem eigenen Netz. Geparst wird der **Hostname** - eine private Adresse, `localhost`, ein bloßes `ollama`/`litellm`/`vllm` oder ein `.internal`/`.local`/`.svc`-Name - `https://ollama.vendor.example` ist also nicht lokal, und eines ohne `base_url` ist per Definition die öffentliche API des Anbieters |
| `traces-local` | §164.312(e)(1) | Nicht gesetztes `LOGFIRE_TOKEN` **und** kein veröffentlichter Agent und keine benannte Umgebung mit eigenem Tracing-Token - jedes hängt einen eigenen Exporter an, und `observability.content` ist standardmäßig `full` |
| `private-network` | §164.312(e)(1) | `OUTBOUND_PRIVATE_ALLOWLIST` und `MCP_ALLOWED_HOSTS` leer. Erfüllt, wenn beide leer sind: Kein Workflow-HTTP-Schritt, keine git-, web- oder S3-Quelle, kein A2A-Aufruf und keine MCP-Connection erreicht eine private Adresse. Mit Einträgen in einer von beiden wird sie attestiert, und das Blatt nennt jede Liste mit ihren Einträgen und ihrer Reichweite: Jedes Mitglied jeder Organisation erreicht diese Hosts, und dass jeder von ihnen seine eigenen Zugangsdaten prüft, muss der Betreiber belegen |
| `sso` | §164.312(d) | `OIDC_ISSUER`, allein per Discovery konfiguriert - der Issuer ist die einzige URL, und die Endpunkte für Autorisierung, Token und JWKS kommen aus dessen `.well-known/openid-configuration` - oder `KERBEROS_ENABLED`, die Anmeldung mit dem eigenen Ticket der Domäne. Ist keines von beiden gesetzt, ist die Kontrolle unerfüllt, und das Blatt sagt es: Mit `LDAP_URL` allein sagt es, dass die Passwörter die des Verzeichnisses sind, aber hier ohne Single Sign-on eingegeben werden, und sonst, dass sich Menschen mit Passwörtern anmelden, die dieses Deployment speichert. Diese Prüfung erfasst Single Sign-on. Siehe [OIDC-Konfiguration](configuration.md#single-sign-on-generic-oidc) für MFA beim Identitätsanbieter und [Zwei-Schritt-Verifizierung](deployment.md#local-two-step-verification) für lokale Konten |
| `signup` | §164.312(a)(1) | `invite_only` oder `closed` |
| `audit-retention` | §164.312(b) | Eine Audit-Untergrenze von mindestens 2190 Tagen - die sechs Jahre aus §164.316(b)(2) |
| `audit-chain` | §164.312(c)(1) | Die Hash-Kette und ihr Checkpoint. Erkennung, nicht Verhinderung - siehe [Audit-Kontrollen](#audit-controls-hipaa-164312b-soc-2-cc7) |

Drei Ergebnisse, und das mittlere wiegt. `ok` und `!!` sind die Antworten dieses
Codes. `--` ist eine Kontrolle, die wirklich der Betreiberin gehört, **benannt**
statt still bestanden - ein Blatt, das überginge, was es nicht sehen kann, läse
sich als vollständig und wäre es nicht - und sie lässt den Befehl nicht
fehlschlagen, denn eine Kontrolle, die von hier niemand belegen kann, ist eine,
die nie jemand bestehen könnte.

### Wer die Business Associate ist { #who-is-the-business-associate }

Eine Kundin, die das auf eigener Infrastruktur betreibt, bekommt Software.
Niemand hier fasst ihre PHI an, und es braucht keinen Vertrag. Ein Deployment,
das jemand anders für sie betreibt, macht diesen jemand zur Business Associate -
und das ist ein Vertrag, kein Konfigurationsschalter.

### Warum das Profil auf ein lokales Modell setzt { #why-the-profile-defaults-to-a-local-model }

Ein gehostetes Modell nimmt den Inhalt jedes Laufs mit, seine Nutzung bedeutet
also einen Vertrag mit diesem Anbieter - und diese Verträge sind enger, als man
erwartet. Eine HIPAA-fähige Organisation bei einem großen Anbieter schließt
typischerweise Codeausführung und Web-Abrufe aus, also genau die Form der
Capabilities `sandbox`, `code_execution` und `web_fetch`. Wer so einen Vertrag
unterschreibt und dann einen Agenten darauf baut, erfährt es während eines
Vorfalls.

Lokale Inferenz nimmt die Frage weg, und deshalb ist sie die Vorgabe des Profils
und kein Vorschlag.

## Fazit { #recap }

- Vertraue der Infrastruktur des Betreibers; vertraue keiner Anfrage in sie
  hinein. Die Grenzen, auf die es ankommt, sind Browser → BFF → API → Speicher
  und API/Worker → Dritte. Das BFF reicht das Session-Cookie weiter; die API ist
  der Ort, an dem eine Anfrage geprüft wird.
- Die einzigen Daten, die das Deployment verlassen, sind die, deren Weggang es
  konfiguriert hat — Modell-Provider, Kanäle, MCP-Server, Such- und
  Embedding-Anbieter und Logfire — das optional ist und, sobald ein
  deploymentweites Token gesetzt ist, jeden Run traced, den der API-Prozess
  bedient, mit dem Inhalt jedes Agenten, der nicht `none` verlangt hat.
- Konnektor- und API-Credentials sind pro Organisation im einen Vault versiegelt;
  kurzlebige Bearer-Token und der übrige Inhalt im Ruhezustand (Nachrichten, RAG,
  Sandboxes) sind es nicht. Hochgeladene Dateien sind das, was sich bewegt hat:
  `FILE_STORAGE_BACKEND=s3` legt sie in einen Objektspeicher, der jeden
  Schreibvorgang verschlüsselt.
- Jede Kontrolle in der Matrix benennt einen Mechanismus und einen Test — und im
  selben Atemzug ihre Lücken: der Manipulationsnachweis verlinkt das Issue, das
  ihn bauen würde.
- Schwachstellen meldest du und die Härtungs-Checkliste führst du aus über
  [`SECURITY.md`](https://github.com/vstorm-co/agenticos/blob/main/SECURITY.md);
  lies [Datenschutz](data-protection.md) und [Lizenzen](licenses.md) neben dieser
  Seite.

## Veröffentlichte Images verifizieren { #verifying-published-images }

Der Veröffentlichungs-Workflow signiert jeden Multi-Plattform-Manifest-Digest mit schlüssellosem Cosign über GitHub Actions OIDC. Neue Builds enthalten BuildKit-Provenienz; wiederverwendete Images behalten ihre ursprüngliche Build-Provenienz. Die Signatur bestätigt die Veröffentlichung durch diesen Workflow, keinen erneuten Build. Historische unsignierte Images benötigen eine erneute Veröffentlichung durch den aktualisierten Workflow.

Prüfen Sie den vorgesehenen Digest, den GitHub-Aussteller und die genaue Workflow-Identität. Ersetzen Sie für einen Release-Lauf `refs/heads/main` durch dessen `refs/tags/vX.Y.Z`. Akzeptieren Sie keine beliebige Zertifikatsidentität und prüfen Sie nicht nur einen veränderlichen Tag.

```bash
IMAGE_DIGEST=sha256:...
cosign verify \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  --certificate-identity https://github.com/vstorm-co/agenticos/.github/workflows/images.yml@refs/heads/main \
  "ghcr.io/vstorm-co/agenticos-backend@$IMAGE_DIGEST"
```

Compose und das Deployment-Skript erzwingen die Signaturprüfung nicht automatisch. Ein Verifikationsfehler muss die vom Betreiber gesteuerte Bereitstellung stoppen. Release-SBOMs bleiben separate Inventardokumente.
