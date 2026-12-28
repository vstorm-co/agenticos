---
source_sha: "b43a4f85e300"
---

# MCP — die Tools, die hier niemand schreiben muss { #mcp-the-tools-nobody-here-has-to-write }

[Model-Context-Protocol](https://modelcontextprotocol.io)-Server sind die Antwort
dieser Plattform auf „Sie können nicht für alles einen Connector schreiben“.

Eine Organisation zeigt auf einen Server, dessen Tools erscheinen im Builder, und
auf unserer Seite ändert sich kein Code.

Alles im [Capability-Katalog](reference/capabilities.md) ist Code, den wir
geschrieben haben und auf 100 % Abdeckung halten. Alles hier ist eine URL, die
jemand eingefügt hat.

!!! info "Die beiden sind keine Alternativen"

    Eine **Capability** ist die richtige Form für etwas, das die Plattform
    garantieren muss — ein Budget-Guard, eine Sandbox, Retrieval, das seine Quellen
    zitiert.

    **MCP** ist die richtige Form für die Dutzenden SaaS-Produkte, die ein
    Unternehmen zufällig nutzt, und wo die einzige Garantie, auf die es ankommt,
    lautet: „die Tools sind die, die der Anbieter veröffentlicht hat“.

## Eine Connection { #a-connection }

Eine Zeile, die auf einen entfernten Server zeigt. Der Transport — streamable HTTP
oder Server-Sent Events — wird aus der URL abgeleitet, sodass ein reiner
SSE-Server wie Atlassian neben einem mit streamable HTTP läuft, ohne dass etwas zu
konfigurieren wäre.

|  |  |
| --- | --- |
| `name` | Zugleich das Tool-Präfix. Siehe [Namenskollisionen](#name-collisions) |
| `url` | Gegen SSRF geprüft, bevor wir sie überhaupt anfragen |
| `auth_token` | Im [Vault](secrets.md) versiegelt, von keinem Endpunkt je zurückgegeben |
| `allowed_tools` | Eine Allowlist, oder null für „alles, was der Server anbietet“. Ein Binding grenzt darin weiter ein — siehe unten |
| `is_enabled` | Aus, ohne die Zugangsdaten zu verlieren |
| `archived_at` | Wann sie [archiviert](#archiving-a-connection) wurde, sonst null |
| `include_instructions` | Sendet die eigenen `initialize`-Anweisungen des Servers an das Modell. Sie gehen als Information, auf der Stufe `none`, nie als Anweisungen ([Autorität von Anweisungen](security.md#instruction-authority)). Ein [Sprachanruf](voice.md#what-a-call-can-use) lässt sie weg. Standardmäßig aus - es ist der Text des Serverbetreibers - und im Edit-Dialog der Verbindung eingeschaltet |
| `mcp_apps` | Zeigt die Seite, die ein Tool mitbringt ([MCP Apps](#pages-a-tool-comes-with)), im Web-Chat unter der Antwort an und lässt sie die Tools dieses Servers aufrufen. Standardmäßig aus - die Seite ist Code des Serverbetreibers - und im Edit-Dialog der Verbindung eingeschaltet |
| `last_status` | Was die letzte Prüfung ergeben hat, und wann |

!!! warning "Eine Adresse, die dieses Deployment nicht erreichen darf, wird abgelehnt, und die Ablehnung sagt es"

    Eine URL, die auf eine Loopback-, private, Link-Local- oder geteilte
    CGNAT-Adresse auflöst, eine, die sich gar nicht auflösen lässt, eine, die
    Zugangsdaten in ihrem Userinfo-Teil trägt, eine mit einem anderen Schema als
    `http`/`https`, oder eine schlicht fehlerhafte, kommt als **400** zurück, die
    `url` als das fehlerhafte Feld benennt — beim Anlegen, beim Bearbeiten und beim
    Starten eines OAuth-Flows, persönlich wie organisationsweit.

    Was sie darüber hinaus benennt, ist der **Host**, niemals die URL: Eine URL
    trägt einen Schlüssel in ihrem Query-String, und der Satz, der die Ablehnung
    erklärt, ist einer, der in diesem Repository geschrieben wurde, und nicht das,
    was der URL-Parser zu dem von Ihnen gesendeten Text zu sagen hatte.

    Früher war es eine 500 ohne Details und mit einem Traceback im Log, was sich
    liest, als sei die Plattform kaputt, statt als eine zu korrigierende Adresse
    ([#861](https://github.com/vstorm-co/agenticos/issues/861)) — selbst zu hosten
    und eine `localhost`-URL einzufügen ist der gewöhnliche Fall, nicht der
    exotische.

    Ein Betreiber kann einer Connection erlauben, einen Server im eigenen Netz
    des Deployments zu erreichen, etwa einen Compose-Dienst oder einen Server
    in einem VPN oder Tailnet. Dazu listet er dessen Host in
    [`OUTBOUND_PRIVATE_ALLOWLIST`](configuration.md#project-settings): ein
    exakter Host, ein Suffix mit führendem Punkt wie `.corp.example` (das
    `corp.example` selbst nicht trifft), eine IP-Adresse oder ein CIDR-Bereich
    wie `10.1.2.0/24`. Die Einstellung gilt auch für Workflow-HTTP-Schritte,
    Konnektoren und A2A. `MCP_ALLOWED_HOSTS` nimmt dieselben Formen an, gilt aber
    nur für MCP; nutzen Sie sie, wenn nichts anderes den Host erreichen soll. Ein
    gelisteter Host darf auf eine private Adresse auflösen, Loopback-, Link-Local-
    und Metadaten-Antworten werden aber abgelehnt, und ein gelisteter Name, der
    noch nicht aufgelöst wird, kann trotzdem gespeichert werden. Die URL braucht
    weiterhin `http` oder `https`.

    Bei einem gelisteten Server kann man sich auch per OAuth anmelden. Ein
    solcher Server führt die Anmeldung oft selbst, also dürfen seine Discovery,
    die Client-Registrierung und die Token-Anfragen die gelisteten Hosts
    erreichen, und keine andere private Adresse. Jede Anfrage bleibt an die
    geprüfte Adresse gepinnt, und ein gelisteter Name, der mit einer Loopback-,
    Link-Local- oder Cloud-Metadaten-Adresse antwortet, wird abgelehnt. Die
    Liste gilt nur für eine Kette, die bei einem gelisteten Host beginnt: Die
    Anmeldung bei einem öffentlichen Server erreicht nie einen gelisteten Host,
    auch wenn seine Metadaten ihn nennen.

    Jedes Konto des Deployments erreicht dann jeden Port dieses Hosts. Listen
    Sie also nur einen Server, der ein Token prüft, und niemals `localhost` oder
    einen Dienst dieses Stacks wie `app`, `db` oder `redis`. Die Liste wird beim
    Speichern einer Connection und bei jeder Anmeldung und Token-Erneuerung
    gelesen. Einen Host zu entfernen, trennt keine gespeicherte Connection, aber
    eine OAuth-Connection zu ihm erneuert ihr Token nicht mehr.

    Ein Server, der nur stdio spricht, lässt sich nicht verbinden, weil eine
    Connection eine URL ist. Betreiben Sie im privaten Netz eine Brücke von
    stdio zu Streamable HTTP, listen Sie deren Host und verbinden Sie sich mit
    ihr. Die Brücke muss selbst ein Token prüfen, da jedes Konto sie erreicht.

### Persönlich oder organisationsweit { #personal-or-organization-wide }

Zwei Arten, und der Unterschied ist der Punkt. Der Verbindungsdialog fragt das als
eine Wahl in einfachen Worten: **Ein gemeinsames Konto** - einmal eingerichtet,
meist von einem Admin mit einem Dienstkonto, und von jedem Agent genutzt - oder
**Mein eigenes Konto**, genutzt von Ihnen und von Agents, die im Namen jeder
Person handeln. Ein Katalogserver mit Anmeldung (Notion, Linear, Gmail) empfiehlt
das Konto jeder Person; einer mit Schlüssel empfiehlt das gemeinsame.

**Persönlich** (MCP servers → You) gilt für ein einzelnes Mitglied und wird von
dessen eigenem Assistenten erreicht, und von einem Agent, der an das jeweils
eigene Konto gebunden ist, wenn diese Person gerade mit ihm spricht.

Die Zugangsdaten sind auf das _Mitglied_ versiegelt, nicht auf eine Organisation —
eine persönliche Connection hat keine, und ihr Besitzer kann mehreren angehören;
sie an diejenige zu binden, die beim Anlegen aktiv war, würde das Token
unlesbar machen, sobald er wechselt.

**Organization** gilt für die Organisation, ist auf `mcp:manage` beschränkt und
ist die einzige Art, die der Spec eines veröffentlichten Agents _per id_ benennen
darf.

Ein Server der Organisation kann einer Abteilung gehören. Unter **Wer es nutzen
darf** bietet der Verbindungsdialog **Alle** - der Standard - oder **Bestimmte
Personen**, die man durch Eintippen findet; der Server wird dann
privat und mit jeder davon auf `use` geteilt. Sie und wer ihn verbunden hat sehen
ihn und binden ihn; Owner und Admins sehen jeden Server. Der Button **Wer ihn
nutzen darf** am Server ändert das später. Ein Agent, der ihn bereits nutzt,
funktioniert weiter für alle, die ihn ausführen dürfen: Die Auswahl entscheidet,
wer den Server wählen darf, nicht, wer über ihn Antworten bekommt, deshalb markiert
der Builder ihn unter
[woher das Wissen eines Agents kommt](departments.md#where-an-agents-knowledge-comes-from).

Ein veröffentlichter Agent, der je nach Session seines Erbauers unterschiedliche
Tools erreicht, ließe sich weder prüfen noch nachvollziehen, und genau darum gibt
es diese Einschränkung. Eine persönliche Connection erreicht einen Agent dennoch,
auf einem Weg: Ein Binding an [das jeweils eigene Konto](#whose-account-a-binding-speaks-through)
benennt den Dienst, und wer mit dem Agent spricht, bringt seine eigene Connection
dazu mit.

```
GET  /api/v1/me/mcp-connections     personal
GET  /api/v1/mcp-connections        organization, requires mcp:manage; each server
                                    narrowed to groups only for them
GET  /api/v1/workflows/{id}/mcp-connections   the servers a step of this workflow may
                                    bind - for whoever may edit it (role or grant); name,
                                    tools, no URL or credential
POST /api/v1/mcp-connections/{id}/test   probe it, list its tools, store the status
GET  /api/v1/mcp-connections/{id}/sharing   who it is narrowed to, and the same
                                            grant routes as an agent's
```

### Zwei Namen, und sie beantworten verschiedene Fragen { #two-names-and-they-answer-different-questions }

Eine Connection trägt einen **Namen** und ein **Tool-Präfix**, und nur das zweite
ist eingeschränkt. Das Präfix besteht aus Kleinbuchstaben, Ziffern und
Bindestrichen und ist unter den Servern der Organisation eindeutig, denn das ist,
was ein Tool-Name tragen kann und was das Modell liest, bevor es eines aufruft.
Der Name ist freier Text, optional, und ist das, was eine Person sieht.

Der Unterschied verdient seinen Platz in dem Moment, in dem eine Organisation
einen Dienst zweimal verbindet. Zwei Notion-Konten müssen `notion` und `notion-2`
heißen, und keines von beiden sagt, welchen Workspace es erreicht; `Marketing
workspace` und `Engineering handbook` tun es.

!!! info "Das Präfix verschwindet nie"

    Wo immer ein Name gezeigt wird, steht das Präfix daneben. Die Tool-Aufrufe
    eines Runs werden unter dem Präfix festgehalten, sodass ein Name, der es
    ersetzt, die Frage „warum hat das `notion-2_search` aufgerufen“ auf genau der
    Seite unbeantwortbar ließe, die das Konto benennt. Löschen Sie den Namen, und
    die Connection liest sich wieder als ihr Präfix — so wie vor dem Setzen eines
    Namens.

Ein Spec benennt Organisations-Connections in `mcp_servers`, ein Eintrag je
Binding. Löschen Sie eine Connection, die ein Agent noch benennt, verliert der
Agent diesen Server, nicht der Run.

### Welche Tools, und wer entscheidet { #which-tools-and-who-decides }

Zwei Allowlists, und keine hebt die andere auf.

**Auf der Connection** ist `allowed_tools` die Entscheidung eines Administrators
für alle, die daran gebunden sind — die Tools, die diese Organisation auf jenem
Server überhaupt erreichen will. **Auf dem Binding** grenzt sie darin weiter ein,
pro Agent. So kann ein Server einen lesenden und einen schreibenden Agent
bedienen, ohne zweimal verbunden zu werden.

Sie schneiden sich zur Laufzeit. Ein Agent kann kein Tool erreichen, das die
Connection ausschließt, auch keines, das nach der Veröffentlichung des Agents
ausgeschlossen wurde — das Binding verliert dieses Tool, statt dass der Agent den
Server verliert. Null auf einer der beiden Seiten heißt: von dort keine
Eingrenzung; ein Binding, das nichts benennt, bekommt also, was die Connection
erlaubt — genau das, was jedes Binding tat, bevor es dies gab.

Null auf dem Binding nimmt also auch jedes Tool, das der Server später bekommt.
Im Builder sagt **Tools hinzufügen, die der Server später bekommt**, welches von
beiden ein Binding ist: an ist es null; aus listet es die Tools von heute, und ein
später hinzugefügtes Tool bleibt draußen. Nach dem Eingrenzen wieder alle Tools
anzuhaken ergibt die Liste von heute, nie null, und der Schalter lässt sich nur
mit allen angehakten Tools einschalten - ein Binding kann nicht sagen „diese, und
was noch kommt“.

Der Builder listet die Tools eines Servers aus dessen **letzter erfolgreicher
Prüfung**, die auf der Connection festgehalten ist. Eine Prüfung wählt nach außen
zu einem Dritten und ist auf `connections:manage` beschränkt; der Autor eines
Agents hält `agents:edit` und braucht die Liste zur Auswahl, also wird die Liste
gelesen statt geholt.

Eine Connection, die noch niemand geprüft hat, hat keinen Katalog anzubieten, und
die Auswahl sagt das und verweist auf die Server-Seite, wo eine Connection geprüft
wird. Ein Binding, das bereits Tools benennt, zeigt diese, sodass sichtbar bleibt,
woran es gebunden ist, und weiter eingegrenzt werden kann.

Mit [Tool-Suche](reference/capabilities.md#tool-search) bleiben geeignete MCP-Tools
verborgen, bis der Agent danach sucht. In den Einstellungen können Sie MCP-Tools,
Capability-Tools oder beide zurückstellen und ausgewählte Server-Namensräume oder
einzelne Tools ab der ersten Anfrage sichtbar halten. Diese Ausnahmen ändern,
wann ein Tool-Schema angezeigt wird; die Allowlists von Connection und Binding
entscheiden weiterhin, ob das Tool verfügbar ist.

Neue Vorlagen für AgenticOS und Architect stellen auch Capability-Tools zurück,
lassen Fragen und Sandbox-Tools sofort sichtbar und nutzen die lokale BM25-Suche
mit bis zu fünf Ergebnissen. Bestehende veröffentlichte Agents behalten ihre
Konfiguration; die neuen Standardwerte lassen sich in den Einstellungen der
Tool-Suche übernehmen. Die Suche entfernt weder Anweisungen noch den Chatverlauf;
die Summe der Eingabetokens umfasst sämtliche Modellanfragen.

Die Verfügbarkeit der Browser-Tools folgt zusätzlich dem Zustand der Tabs:
Öffnen, Lesen und Auflisten bleiben zum Starten oder Wiederherstellen einer Sitzung
verfügbar. Schließen und Wechseln erfordern einen offenen Tab, Seitenaktionen einen
aktiven Tab. Die Suche zeigt keine im aktuellen Zustand nicht verfügbare Aktion.
Änderungen der Verfügbarkeit können das Prompt-Caching des Anbieters beeinflussen;
weniger Tool-Schemas allein belegen daher keine niedrigeren Kosten.

### Welche Aufrufe auf eine Person warten { #which-calls-wait-for-a-person }

Für externe Server lässt `approval: none` Aufrufe durch. `writes` fragt bei Tools
ohne `readOnlyHint: true`, `all` zusätzlich bei Lesezugriffen. Der Server liefert
den Hinweis selbst; wählen Sie `all`, wenn Sie seiner Einstufung nicht vertrauen.
Ein externer MCP-Client wie Claude Code verwendet eigene Bestätigungseinstellungen.
Der eigene Server von AgenticOS markiert jeden Aufruf, der in AgenticOS immer eine
Person fragt, jeden Schreibvorgang an Aufgaben oder Tabellendatensätzen, der Agentenarbeit
starten kann, und jedes delete, discard, end und publish mit `destructiveHint: true`,
und seine Anweisungen sagen dem Client, diese zuerst mit seiner Person zu bestätigen.

Ein Binding, das kein `approval` angibt, fragt vor Schreibzugriffen. Der Builder
schreibt `writes` für einen Server, den er bindet, und ein Spec der Version 16, der
den Schlüssel weglässt, liest ihn als `writes`. Ein Spec, der in Version 15 oder
früher gespeichert wurde, behält `none` für ein Binding, das nichts angab, sodass
ein gespeicherter Agent weiterläuft wie bisher. Im Builder zeigt eine Server-Karte
**Änderungen ohne Rückfrage**, solange ihr Binding `none` ist und ein erlaubtes
Tool ohne Rückfrage etwas ändert. Prüfen Sie diese Bindings und wählen Sie
**Erst fragen**, wo eine Änderung auf eine Person warten soll, oder stellen Sie alle
mit [`agenticos cmd mcp-approvals`](commands.md#moving-mcp-bindings-to-ask-before-writes) um.

Die Versionen, die er veröffentlicht, gelten als vom ersten Owner der Organisation
veröffentlicht, mit einer Notiz, dass der Befehl des Betreibers sie erstellt hat.

Das Plattform-Binding erzwingt mindestens `writes`. Vertrauenswürdige Vorgaben
lassen autorisierte Lesezugriffe, Entwurfsvorbereitung, gewöhnliche Aufgaben- und
Tabellendatensatzänderungen sowie leere Wissensdatenbanken, Projekte, Unterhaltungen,
Skills, Context-Dateien und Dataset-Fälle ohne Bestätigung zu. Schreibzugriffe
melden weiterhin `readOnlyHint: false`: Die Freigabe ändert sich, nicht Berechtigungen
oder Nebenwirkungen. `prepare_solution` erstellt einen Plan; `install_solution`
verlangt weiterhin eine Bestätigung.

Aufgabenänderungen fragen weiterhin, wenn sie Agentenarbeit starten oder neu planen
können: eine aktive Aufgabe mit zugewiesenem Agent und nächstem Schritt Agent.
Menschliche, abgeschlossene, abgebrochene, blockierte und wartende Aufgaben erhalten
diese Pflicht nicht. Allgemeine Datensatzänderungen einer Aufgabentabelle verwenden
dieselbe Prüfung; die Mutation verlangt weiterhin die gelesene Revision. Ein Upsert
fragt, sofern seine Werte nicht ausdrücklich Person oder einen End-/Wartestatus
setzen, da er einen gleichzeitig gelöschten Datensatz neu anlegen kann. Gewöhnliche
Tabellenschreibzugriffe fragen nicht erneut wegen bereits genehmigter Automationen.

Jede Schemaänderung, Löschung, Veröffentlichung, Wiederherstellung eines archivierten
Agenten, einer App oder eines Workflows, Änderung aktiver Versionen,
Promotion, öffentlicher App-Link, Inbox-Abschluss, Ausführung oder kostenpflichtige
Operation verlangt eine neue Antwort. Dazu gehören Tests, Evaluationen und
Verbesserungsschritte, Ingestion/Sync, Verbindungstests, Automationsdefinitionen,
sofortige Routinen, Agent-Umgebungen, Profil-/Modell-/Embedding-Änderungen,
Einladungen sowie Verwaltungs- und Proaktivitätseinstellungen. Im Webchat genehmigt **Alles freigeben** jeden Aufruf, den Sie freigeben dürfen, einschließlich des Imports von Projektdateien. Gespeicherte Einzelentscheidungen und Routinen können das nicht. Eigene Sprache und Oberflächenpräferenzen bleiben ohne Freigabe.

Verwenden Sie im Builder das Schild eines Tools oder die Gruppensteuerung, um
auch für standardmäßig freie Aktionen Bestätigung zu verlangen. `tool_approval`
speichert dies unter dem ursprünglichen Servernamen: `required` fragt, `never`
umgeht das gewöhnliche Binding-Gate. `all` fragt bei jeder sonst standardmäßigen
Operation einschließlich Lesezugriffen. Verbindliche und bedingte Ausführungsgrenzen
gehen `never` vor. Gemischte Gruppen zeigen **Pro Tool** (Per tool). Neue Tools folgen dem
Binding; unbekannte Plattform-Schreibzugriffe fragen bis zur expliziten Einstufung.

Diese Regeln gelten auch für Kanäle und Routinenaktionen. Sie gewähren weder eine
verknüpfte Identität noch eine Verbindung, Ressourcenzugriff oder weitere OAuth-Scopes.
Nur der vertrauenswürdige Plattformkatalog im selben Prozess liefert Ausnahmen;
ein externer Server erhält sie nicht durch gleichlautende Metadaten.

### Wer die Aufrufe eines Tools sieht { #who-sees-a-tools-calls }

Ein Tool eines Servers kann zurückgeben, was der Agent braucht und die Menschen,
die ihn nutzen, nicht lesen sollen. Sein Binding verbirgt solche Aufrufe so, wie
[**Im Chat sichtbar**](governance.md#hidden-tool-calls) es bei einem Tool einer
Capability tut. Im Builder wählt das Auge neben dem Schild des Tools **Alles**,
**Name und Argumente, kein Ergebnis** oder **Nichts**. Die Spec hält die Wahl in
`tool_ui_visibility` des Bindings, unter dem Namen, den der Server dem Tool gibt,
und speichert nur die verborgenen Tools:

```yaml
mcp_servers:
  - account: organization
    connection_id: 7b1e…
    tool_ui_visibility:
      get_balance: redacted
      lookup_customer: private
```

Ein Tool, das die Zuordnung nicht nennt, ist öffentlich. Wer die Konfiguration des
Agents sehen darf, sieht weiterhin jeden Aufruf. Die Einstellung gehört dem
Binding, nicht dem Server: Was ein Server in seine eigene Tool-Definition
schreibt, wird ersetzt, sodass ein Server weder seine eigenen Aufrufe verbergen
noch die von einem Autor verborgenen zeigen kann. Nur ein
Binding der Organisation trägt sie. Ein persönliches Binding und der eigene
Server der Plattform nicht, weil ihre Aufrufe mit dem Konto der fragenden Person
handeln, die sehen sollte, was in ihrem Namen getan wurde. Ein
Verbesserungsvorschlag ändert sie nie.

### Durch wessen Konto ein Binding spricht { #whose-account-a-binding-speaks-through }

Ein Binding ist von einer von zwei Arten, und der Builder fragt in den
Einstellungen des Servers, welcher; dort stehen auch Ihre eigenen Konten bei
dem Dienst.

**Das Konto der Organisation** (`account: organization`) benennt eine der
Connections der Organisation und antwortet für alle, auf jeder Oberfläche. Das ist
die Voreinstellung und die Antwort, gegen die ein Agent geprüft wird.

**Das jeweils eigene Konto** (`account: personal`) benennt stattdessen den
Katalogdienst — `catalog_key: notion` — und überhaupt keine Connection. Wer mit
dem Agent spricht, verbindet sein eigenes Notion unter MCP servers → You, und der
Agent spricht als diese Person mit Notion: im Dashboard, in einer Direktnachricht
und in einem Channel gleichermaßen. Der Audit-Trail bei Notion sagt dann, wer was
getan hat — was ein geteiltes Dienstkonto nie kann.

Das Konto ist das des Autors _dieser Nachricht_, nie das des Threads. Ania fragt
in `#ops` und bekommt eine Antwort aus ihrem Notion; Bartek stellt dieselbe Frage
im selben Thread und bekommt seine, oder wird gebeten, eines zu verbinden. Ein
Thread ist keine Grenze, die jemandes Zugangsdaten überschreiten sollten — würde
die erste Person, die verbindet, für alle nach ihr antworten, hieße ein Notion in
einem Channel zu verknüpfen, es dem Channel zu übergeben.

!!! info "Wo niemand spricht, fehlen die Tools — und der Agent sagt es"

    Ein API-Key ohne [ausdrückliche MCP-Delegierung](api.md#explicit-personal-mcp-delegation), das eingebettete Widget, ein Zeitplan, ein Trigger und ein
    Channel-Absender, der sein Chat-Konto nicht verknüpft hat, haben kein Konto,
    durch das sie sprechen könnten. Der Run läuft ohne diesen Server weiter, jedes
    andere Binding intakt, und seinen Instruktionen wird eine Zeile hinzugefügt,
    die sagt, welcher Dienst fehlt und warum — sodass der Agent, wenn jemand nach
    Notion fragt, mit dem Link antwortet, der es verbindet
    (`/mcp-servers?connect=notion`), oder mit „senden Sie zuerst `/link` an diesen
    Bot“, wo das Chat-Konto das fehlende Stück ist.


    Der Dashboard-Chat fragt, wenn der Agent den Dienst braucht, nicht vorher.
    Ein Dienst, den die Person nicht verbunden hat oder erneut autorisieren
    muss, wird dem Modell stattdessen als `connect_account` angeboten: Braucht eine Frage Notion, hält
    der Run an einer Karte mit der Schaltfläche zum Verbinden an, und sobald das
    Konto verbunden ist, arbeitet derselbe Run mit den Notion-Tools weiter.
    Übersprungen, arbeitet er ohne sie weiter. Die Bedienelemente des Chats listen
    außerdem die persönlichen Dienste des Agents mit ihrem Status, sodass ein
    neues Mitglied sieht, was zu verbinden ist, bevor es fragt. Siehe
    [die Konsolen-Seite](console.md#chat).

Das Tool-Präfix eines persönlichen Bindings ist der Katalogschlüssel, egal wie
jede Person ihre Connection genannt hat, sodass der Agent allen `notion_search`
präsentiert. `allowed_tools` auf dem Binding ist die Obergrenze des
Administrators; die eigene Connection der Person darf weiter eingrenzen, und die
beiden schneiden sich.

!!! warning "Drei Dinge lehnt das Veröffentlichen ab"

    Ein persönliches Binding auf einen Schlüssel, den der Katalog nicht führt —
    nichts könnte je die Connection eines Mitglieds dazu zuordnen. Zwei
    persönliche Bindings auf einen Dienst — dieselben Tools zweimal unter einem
    Namen. Und ein persönliches Binding, dessen Schlüssel zugleich der Name einer
    Organisations-Connection ist, die an denselben Agent gebunden ist, was zwei
    Server unter ein Präfix stellen würde; Pydantic AI lehnt die doppelten
    Tool-Namen ab, und der Zug bricht ab.

!!! note "Eine Kollision, die einen Run erreicht, wird eingegrenzt, nicht verloren"

    Veröffentlichen ist ein Zeitpunkt, und der Name einer Connection ist danach
    änderbar; ein Agent, der vor dieser Prüfung veröffentlicht wurde, oder einer,
    dessen Connection auf einen kollidierenden Namen umbenannt wurde, kann also
    weiterhin mit zwei Servern unter einem Präfix in einen Run gelangen. Dieser Run
    behält den ersten von ihnen, der auf seine Prüfung antwortet, verwirft die
    übrigen und sagt dem Modell, welcher Server in diesem Zug nicht verfügbar ist —
    und, wenn beide einen Namen tragen, durch welches Binding er spricht — statt
    ihn an eine Logzeile zu verlieren, die niemand liest. Eine der beiden
    Connections umzubenennen ist die Korrektur des Autors.

Ein Agent darf einen Dienst auf beide Weisen binden — das Handbuch-Notion der
Organisation _und_ das jeweils eigene —, solange die Organisations-Connection
nicht nach dem Katalogschlüssel benannt ist, denn diesen Präfix erhält das
eigene Konto jeder Person.

### Mehrere Konten eines Servers { #several-accounts-of-one-server }

Ein Agent kann das Firmenpostfach und `info@` zugleich lesen. Wer mehrere eigene
Konten bei einem Dienst hält, wird über **jedes davon** erreicht: Das Konto, das
die Person unter MCP servers → You als Hauptkonto markiert (sonst das zuerst
verbundene), behält den schlichten Präfix, `outlook_send`, und jedes weitere
Konto fügt sein Label hinzu, `outlook_info_send` (zwei Labels, die als
Werkzeugname gleich lauten, `Sales US` und `Sales-US`, unterscheidet die kurze
Konto-ID beim zweiten). Welche Konten das sind,
entscheidet die Person durch das, was sie verbindet - das Binding grenzt es
nicht ein.

Die Konten der Organisation binden auf dieselbe Weise nebeneinander: Jede ihrer
Connections zu einem Server ist ein eigenes Binding unter eigenem Namen, mit
eigenen Tools. Im Builder listen die Einstellungen eines Servers seine
gebundenen Konten mit **Weiteres Konto hinzufügen** (Add another account). Wähle unter **Tools** das Konto,
dessen Tools und Freigaben du bearbeiten möchtest. Die anderen Konten bleiben
unverändert. Wo ein Run einen Dienst über mehr
als ein Konto erreicht, nennt eine Zeile seiner Anweisungen jedes Konto neben
seinem Präfix und weist das Modell an nachzufragen, wenn unklar ist, welches die
Person meint.

Ein zweites Konto bei einem Dienst braucht einen Namen: Sein Label unterscheidet
die beiden in jeder Auswahl und jeder Freigabe, deshalb fragt das Formular vor dem
Verbinden danach, und die API lehnt ein unbenanntes zweites Konto bei `label` ab.

Die Freigabe sagt dann, welches Konto handelt. Ein Aufruf über eine Verbindung
mit Label oder über eines von mehreren Konten bei einem Dienst trägt den Namen
dieses Kontos: Chat, Activity und Dashboard zeigen ihn neben der Aktion, eine
Slack- oder Telegram-Nachricht fragt „to _send in Gmail_ as _Work_“, und die
Freigabe-E-Mail nennt ihn nach dem Tool. Ein einzelnes Konto ohne Label hat
nichts zu unterscheiden, also kommt nichts hinzu.

Der Werkzeugdialog zeigt **nur lesen** bei ausdrücklichem `readOnlyHint: true`, **kann Daten ändern** bei ausdrücklichem false und **nicht angegeben**, wenn die Deklaration fehlt oder ein älterer Test sie nicht gespeichert hat. Die Richtlinie `writes` behandelt fehlende Metadaten vorsichtig; sie beweisen keinen Schreibzugriff. Teste ältere Verbindungen erneut, um die Angaben zu aktualisieren. Diese Klassifizierung ist unabhängig vom Vertrauen in Serverangaben bei isolierten Evals.

## Authentifizierung { #authentication }

Drei Modi, und das ist das Einzige, was sich zwischen Servern wirklich
unterscheidet.

=== "Keine"

    Meist öffentliche Dokumentationsserver — Cloudflares Docs-Server braucht
    überhaupt keine Zugangsdaten.

=== "Token"

    Ein Bearer-Token, einmal eingefügt und versiegelt.

    Jeder Katalogeintrag trägt seinen eigenen Hinweis, wo man eines bekommt, denn
    allgemeine Anleitungen sind der Hauptgrund, warum die Token-Einrichtung
    scheitert.

    `PATCH` mit `auth_token: ""` löscht es.

    Wenn Sie MCP für die Organisation verwalten, wählen Sie **Persönliche Server**
    in der Serverliste. Geben Sie Name, Werkzeugpräfix und HTTPS-Adresse ein.
    Fügen Sie jede Variable mit Header und Bezeichnung hinzu und wählen Sie
    **Veröffentlichen**. Mitglieder verbinden sich über die Galerie. Geben Sie
    hier nur Felddefinitionen ein. Eine Änderung oder Löschung widerruft auch
    bei erneuter Veröffentlichung derselben Definition alle bisherigen Freigaben.

    Für Server mit mehreren Headern kann der Administrator der Installation
    `personal_fields` zu einem Token-Eintrag in
    `backend/app/core/catalog/mcp_servers.json` hinzufügen. Geben Sie eine feste
    HTTPS-URL für Streamable HTTP an. Jedes Feld definiert eine Variable und
    einen Header.
    Optional sind `description`, `type` (`text` oder `password`), `required` und
    `sensitive`. Standardmäßig sind die Felder maskierte Passwortpflichtfelder.
    Definieren Sie bis zu zwölf eindeutige Felder mit mindestens einem Pflichtfeld.

    Ordnen Sie für Atlassian `JIRA_PAT` dem Header `X-Atlassian-Jira-Personal-Token`
    und `CONFLUENCE_PAT` dem Header `X-Atlassian-Confluence-Personal-Token` zu.
    Verwenden Sie Headernamen im Format `X-<Namensraum>-<Name>` mit ASCII-Buchstaben
    oder Ziffern pro Segment und einzelnen Bindestrichen zwischen den Segmenten.
    Ein Name darf höchstens 80 Zeichen lang sein. Beim Vergleich spielt die Groß-
    und Kleinschreibung keine Rolle. Reserviert sind `X-Forwarded-*`, `X-Real-IP`,
    `X-Original-*`, `X-Rewrite-*`, `X-HTTP-Method*`, `X-Method-Override`,
    `X-Accel-*`, `X-Envoy-*` und `X-AgenticOS-*`. Standardheader wie `Authorization`, `Host` und `Cookie` sind
    ebenfalls ausgeschlossen.

    Jedes Mitglied gibt eigene Werte ein. Die Konsole sendet `auth_fields` und
    `field_revision` aus dem Katalog. Der Tresor verschlüsselt alle Felder,
    auch Textfelder. Bei einer Änderung sind alle Pflichtfelder neu einzugeben.
    Eine neue URL oder Zuordnung macht die alte Freigabe ungültig.
    Weiterleitungen können die Header nicht an andere Pfade oder Hosts senden.

=== "OAuth 2.1"

    Die meisten Business-Server — Notion, Linear, Atlassian, Asana — antworten mit
    `401` und einem `WWW-Authenticate`-Header, der auf Protected-Resource-Metadaten
    nach RFC 9728 zeigt, und von dort läuft der Flow.

    1. **Discover** — den Server prüfen, seinen Authorization Server auflösen,
       RFC-8414-Metadaten holen.
    2. **Register** — dynamische Client-Registrierung nach RFC 7591. AgenticOS
       registriert einen öffentlichen PKCE-Client, wenn der Authorization Server
       `none` angibt und `client_secret_post` nicht unterstützt. Ein Server ohne
       Registrierungs-Endpunkt — etwa HubSpot —
       lehnt hier ab, und der einzige Weg weiter ist ein Client, den Sie beim
       Anbieter von Hand registriert haben: Der Verbindungsdialog nimmt dessen
       Client-ID und, falls erforderlich, das Secret unter *Eigener Client*
       entgegen. Registrieren Sie die angezeigte Redirect-URL genau wie angezeigt.
    3. **Consent** — eine PKCE-Autorisierungs-URL mit `state` und einem
       Resource-Indicator nach RFC 8707; der Browser geht dorthin.
    4. **Exchange** — der Callback tauscht den Code gegen Tokens und leitet den
       Browser dann zurück auf die MCP-Server-Seite, die sagt, ob es geklappt hat.
       Das ist die einzige Stelle, an der sich das Ergebnis mitteilen lässt: Die
       Person schaut auf eine Seite, zu der sie nicht selbst navigiert ist.
    5. **Refresh** — wenn das Access-Token abläuft.

```mermaid
sequenceDiagram
    participant O as An operator
    participant P as AgenticOS
    participant S as The MCP server
    participant A as Its authorization server
    P->>S: connect
    S-->>P: 401 + WWW-Authenticate (RFC 9728)
    P->>S: fetch protected-resource metadata
    P->>A: fetch RFC 8414 metadata, then register (RFC 7591)
    P-->>O: a PKCE consent URL
    O->>A: consents in a browser
    A-->>P: callback with the code
    P->>A: exchange for tokens, refresh later
    P-->>O: back to the MCP servers page, with the outcome
```

### Jede URL in diesem Flow wird geprüft, nicht nur die, die Sie getippt haben { #every-url-in-that-flow-is-checked-not-just-the-one-you-typed }

!!! danger "Discovery heißt, dass der entfernte Server die meisten Adressen wählt, die wir aufrufen"

    Einen einzigen feindseligen Server zu verbinden hat früher genügt: Ein Name
    konnte der Prüfung eine öffentliche Adresse und der darauffolgenden Anfrage
    eine private antworten
    ([#860](https://github.com/vstorm-co/agenticos/issues/860)).

    Die Adresse, die die Prüfung bestanden hat, ist jetzt die Adresse, zu der
    verbunden wird.

Die Anfrage geht an die aufgelöste IP, mit dem ursprünglichen Host im
`Host`-Header und in der TLS-SNI, sodass das Zertifikat weiterhin gegen den Namen
geprüft wird und nichts ihn ein zweites Mal auflöst.

Diese zweite Hälfte zählt hier mehr als irgendwo sonst im Produkt. Die Adresse,
die ein Betreiber tippt, ist nur der erste Hop — der Authorization Server, der
Token-Endpunkt, der Registrierungs-Endpunkt und jede Weiterleitung danach werden
von den Discovery-Dokumenten des entfernten Servers benannt. Niemand in Ihrer
Organisation musste der Angreifer sein.

Weiterleitungen werden Hop für Hop verfolgt, auf fünf begrenzt, jede mit ihrer
eigenen Prüfung. Eine `302` auf einen neuen Host wird neu aufgelöst, nicht
vertraut.

Wo ein Name mit mehreren Adressen antwortet, wird jede einzelne geprüft und
behalten, und auf eine Adresse, die die Verbindung verweigert, folgt die nächste —
was ein gewöhnlicher Client vom Resolver bekommt, ohne DNS ein zweites Mal zu
fragen. Ein Name, der mit einer öffentlichen und einer privaten Adresse antwortet,
wird **ganz** abgelehnt statt auf seine öffentliche Hälfte eingegrenzt.

Zwei Ränder bleiben, beide schmal und beide gewollt:

- Die **Consent-URL** wird geprüft und dann einem Browser übergeben, der sie
  selbst auflöst. Es gibt nichts zu pinnen.
- Die **eigene URL der Connection** wird beim Speichern geprüft und erneut
  aufgelöst, wenn ein Agent läuft — vom Betreiber getippt, sie neu zu binden
  heißt also, der Betreiber zu sein. Ein gelisteter
  Host (`OUTBOUND_PRIVATE_ALLOWLIST` oder `MCP_ALLOWED_HOSTS`) wird ebenfalls
  aufgelöst und jede Antwort geprüft: Eine private Antwort geht nur für einen Host
  durch, den die Liste zulässt, eine Loopback- oder Metadaten-Antwort nie, und ein
  per Namen gelisteter Host, der noch nicht aufgelöst wird, kann trotzdem
  gespeichert werden. Die OAuth-Anfragen einer Connection, deren eigener Host gelistet ist, dürfen die
  gelisteten Hosts erreichen, gepinnt wie jeder andere Schritt.

Nichts, was ein _Modell_ wählt, erreicht diese Prüfung überhaupt, und das soll auch
so sein: Eine URL, die ein Agent ausgewählt hat, gehört zu Pydantic AIs
`safe_download`.

!!! info "Hinter einem Egress-Proxy verbindet der Proxy"

    `HTTP_PROXY` und `HTTPS_PROXY` werden beachtet, denn ein Deployment, das einen
    Egress-Proxy vorschreibt, würde MCP-OAuth sonst vollständig verlieren — und
    dieser Proxy ist selbst eine Egress-Kontrolle.

    Auf diesem Weg ist die gepinnte Adresse das, worum der Proxy *gebeten* wird
    (`CONNECT 93.184.216.34:443`, oder eine Request-Line in absoluter Form bei
    einfachem HTTP), und nicht das, womit sich dieser Prozess verbindet; die
    Garantie endet also beim Proxy. TLS bleibt Ende zu Ende, das Zertifikat wird
    also weiterhin gegen den ursprünglichen Namen geprüft.

    Ein Policy-Proxy, der eine nackte Adresse ablehnt, wird diese Anfragen
    ablehnen; die Logzeile, die beim Konfigurieren eines Proxys geschrieben wird,
    ist dafür da, dass dieser Fehlschlag lesbar ist.

### Wenn ein Schritt fehlschlägt { #when-a-step-fails }

Ein Schritt, der fehlschlägt, sagt, **welcher Schritt aufgegeben hat und welche
Klasse von Fehler ausgelöst wurde**, nie, was der Upstream-Client geschrieben hat.

`httpx2` schreibt die fehlgeschlagene Anfrage in seine Meldung, und die beiden
Anfragen hier sind eine Client-Registrierung und eine Token-Ausgabe — sie zu
zitieren würde also einen Token-Endpunkt, mit Zugangsdaten aufgerufen, in den
Browser tragen. Ein Pydantic-Fehler über eine unlesbare Token-Antwort gibt die
abgelehnte Payload wieder, und das sind die Tokens. Beides bleibt im Server-Log,
und dort schaut ein Betreiber ohnehin hin.

**Ein Discovery-Dokument, das eine URL benennt, die sich überhaupt nicht anfragen
lässt, ist dieselbe Art von Antwort**: eine **400**, die sagt, welcher Endpunkt
unbrauchbar war und dass er fehlerhaft ist.

Das ist eine andere Ablehnung als „dieser Server hat den Flow auf eine gesperrte
Adresse gerichtet“. Die eine sagt, der Server habe uns irgendwohin gelenkt, wohin
dieses Deployment nicht geht, die andere, er habe eine Adresse geschrieben, die
nichts anwählen kann — und die eine als die andere zu melden wäre eine feste
Behauptung darüber, wessen Schuld ein Fehlschlag war.

Ein unbrauchbarer `WWW-Authenticate`-Hinweis beendet diesen
Discovery-_Kandidaten_, nicht den Flow, denn die darauf folgenden
Well-known-URIs leiten sich von der URL ab, die ein Betreiber getippt hat, und
antworten womöglich sehr wohl.

Das war eine 500 mit leerem Body bis
[#889](https://github.com/vstorm-co/agenticos/issues/889): `httpx2.InvalidURL`
leitet sich nicht von `httpx2.HTTPError` ab, also sah keiner der Catches des Flows
den Fehler — und keine Prüfung hier hätte es gekonnt, denn die URL wird abgelehnt,
während die Anfrage gebaut wird, oberhalb sowohl der SSRF-Prüfung als auch des
gepinnten Clients. Was der Parser nicht lesen konnte (`Invalid port:
'client_secret=…'`), ist der Text des entfernten Servers und bleibt mit allem
anderen im Log.

!!! warning "Die OAuth-Connection einer Organisation ist immer noch jemandes Einwilligung"

    `POST /mcp-connections/oauth/start` erzeugt eine Connection, die der
    Organisation gehört, und genau dafür ist ein geteiltes Dienstkonto da. Doch die
    Einwilligung bleibt beim Provider die der *einwilligenden Person*: Wird ihr
    Zugang dort entzogen, hört der Server der Organisation auf zu funktionieren,
    bis er erneut autorisiert wird.

    Willigen Sie mit einem Konto ein, das die Organisation kontrolliert.

### Drei Regeln über Tokens { #three-rules-about-tokens }

**Ein Token folgt nie einer verschobenen URL.** Die URL einer Connection zu
bearbeiten verwirft ihre OAuth-Payload, den laufenden Flow und die gespiegelten
Scopes — bei persönlichen wie bei Organisations-Connections — sodass die Connection
„braucht erneute Autorisierung“ meldet, statt ein für einen Host ausgestelltes
Token an einen anderen zu senden.

Auf einer Organisationszeile ist das zugleich eine Grenze zwischen
Administratoren: Wenn ein Halter von `mcp:manage` eine Connection umlenkt, die
ein anderer autorisiert hat, darf die Plattform dieses Token nicht an den neuen
Host ausliefern.

Ein statisches Integrations-Token bleibt ebenso bei seinem Host. Eine Connection
auf einen anderen Host zu verschieben, braucht ihr Token erneut im selben
Speichern, oder ein leeres, um es zu löschen; ein neuer Pfad auf demselben Host
behält es.

**Eine deaktivierte Connection gibt nirgends Tokens heraus.** Der Tool-Pfad des
Agents überspringt sie, und die Trigger-Portale tun es auch — wer die
`connection_id` eines Triggers behalten hat, kann nicht weiter Repositories
aufzählen oder Hooks registrieren, mit Zugangsdaten, die ein Administrator
abgeschaltet hat. Ein bereits laufender Run liest die Connection vor jedem
Tool-Aufruf erneut: Ist sie deaktiviert oder archiviert, scheitert der nächste
Aufruf als Tool-Fehler, und nichts wird an den Server gesendet.

**Eine Connection zu löschen gibt frei, was über sie registriert wurde.** Jeder
[Event-Trigger](triggers.md), dessen Provider-Webhook mit dem Token dieses Kontos
automatisch registriert wurde, bekommt diesen Hook abgemeldet — nach bestem
Bemühen, solange das Token noch existiert — und fällt auf manuelle Zustellung
zurück. Die URL und das Secret des Triggers bestehen weiter, sodass es
funktioniert, einen Provider von Hand wieder darauf zu richten.

Der Connect-Flow des GitHub-Portals kennt auch die andere Richtung: Eine
Organisation, die den GitHub-Katalogeintrag vor der Existenz des OAuth-Flows als
einfache Bearer-Connection verbunden hat, bekommt genau diese Zeile an Ort und
Stelle neu autorisiert — gefunden über ihren Katalogschlüssel, wie auch immer sie
benannt war — statt abgelehnt oder dupliziert, und das Bearer-Token funktioniert
weiter, bis die neue Einwilligung eintrifft.

### Mitgliedsidentität prüfen { #verify-member-identity }

Aktivieren Sie **Dem Server mitteilen, wer fragt** in den Einstellungen der
Organisationsverbindung, um den optionalen Header `X-AgenticOS-Identity` zu
senden. Die Einstellung ist standardmäßig aus und gilt für die genaue
konfigurierte HTTPS-URL mit
Streamable HTTP oder SSE. Eine neue URL erfordert eine
erneute Zustimmung. Der Header ergänzt die Authentifizierung der Verbindung
und enthält für jede Anfrage ein neues ES256-JWT.

Die Bestätigung enthält die stabile Mitglieds-ID (`sub`), die bestätigte
E-Mail-Adresse (`email`), den optionalen Anzeigenamen (`name`), die
Organisations-ID (`org`), ID und Name des Agenten (`agent`), die ID des
ursprünglichen Runs (`run`) und `surface` (`dashboard`, `channel`, `api` oder
`page`). Bei verknüpften Kanälen gilt der Nachrichtenautor. API-Runs verwenden
das angemeldete Mitglied oder den Aussteller eines API-Schlüssels mit
`mcp:personal:use`-Delegation. Bei MCP Apps gilt der aktuelle Betrachter.
Aufrufe eines Agenten in einem [Raum](console.md#rooms) nennen niemanden, weil
die Antwort an alle darin geht. Ohne berechtigte Mitgliedsidentität enthält die
Anfrage nur die übliche Verbindungsauthentifizierung.

Prüfen Sie bei jeder Anfrage den Zugangsnachweis der Verbindung. Prüfen Sie
das JWT anhand des öffentlichen JWKS unter
`<PUBLIC_BASE_URL>/.well-known/agenticos/identity-jwks.json`. Konfigurieren Sie
den vertrauenswürdigen Aussteller (`PUBLIC_BASE_URL`), die genaue Endpunkt-URL
als Zielgruppe und die Organisation der authentifizierten Verbindung.
Erlauben Sie nur ES256, verlangen Sie `typ=agenticos-identity+jwt`, wählen
Sie den Schlüssel anhand von `kid` und prüfen Sie `iat`, `nbf` und `exp`.


Erlauben Sie bis zu 30 Sekunden Uhrabweichung und lehnen Sie Laufzeiten über
fünf Minuten ab. Reservieren Sie nach der Prüfung `(iss, jti)` atomar in
einem gemeinsamen Speicher bis zum Ablauf zuzüglich der Uhrabweichung.
Lehnen Sie Wiederholungen und Fehler bei der Prüfung oder im Speicher ab.
Ordnen Sie lokale Konten anhand von `(iss, org, sub)` zu und wenden Sie die
Berechtigungen des Servers an. Werkzeuge, die eine Mitgliedsidentität
voraussetzen, weisen Anfragen ohne Bestätigung ab.

Die Beispiele verwenden PyJWT mit der Erweiterung für Kryptografie oder
jose sowie eine gemeinsame Redis-Instanz. Implementieren Sie
`authenticate_connection` / `authenticateConnection` mit der Bearer- oder
OAuth-Prüfung des Servers und binden Sie Aussteller und Organisation an
diesen Zugangsnachweis.

```python
import time
import jwt
ISSUER = "https://agenticos.example.com"
AUDIENCE = "https://mcp.example.com/mcp"
ORG = "27d291dd-b5ab-489d-be27-f72eba90aac0"
SKEW = 30
jwks = jwt.PyJWKClient(
    f"{ISSUER}/.well-known/agenticos/identity-jwks.json", lifespan=3600, timeout=5
)
def verify_identity(headers, redis):
    authenticate_connection(headers)  # Application code. Raises on failure.
    token = headers["X-AgenticOS-Identity"]
    header = jwt.get_unverified_header(token)
    if header.get("typ") != "agenticos-identity+jwt" or header.get("alg") != "ES256":
        raise ValueError("Unexpected assertion type or algorithm")
    if not isinstance(header.get("kid"), str) or not header["kid"]:
        raise ValueError("Missing key ID")
    claims = jwt.decode(
        token,
        jwks.get_signing_key(header["kid"]),
        algorithms=["ES256"],
        issuer=ISSUER,
        audience=AUDIENCE,
        leeway=SKEW,
        options={
            "strict_aud": True,
            "require": ["iss", "aud", "sub", "org", "iat", "nbf", "exp", "jti"],
        },
    )
    if (
        claims["org"] != ORG
        or not claims["sub"]
        or not claims["jti"]
        or not all(type(claims[k]) is int for k in ("iat", "nbf", "exp"))
        or not claims["iat"] <= claims["nbf"] < claims["exp"] <= claims["iat"] + 300
    ):
        raise ValueError("Invalid member assertion")
    ttl = max(1, claims["exp"] + SKEW - int(time.time()) + 1)
    if not redis.set(f"mcp:identity:{ISSUER}:{claims['jti']}", "1", nx=True, ex=ttl):
        raise ValueError("Replayed member assertion")
    return claims
```

```typescript
import { createRemoteJWKSet, jwtVerify } from "jose";
import type { RedisClientType } from "redis";
const issuer = "https://agenticos.example.com";
const audience = "https://mcp.example.com/mcp";
const org = "27d291dd-b5ab-489d-be27-f72eba90aac0";
const skew = 30;
const jwks = createRemoteJWKSet(
  new URL(`${issuer.replace(/\/+$/, "")}/.well-known/agenticos/identity-jwks.json`),
  { cacheMaxAge: 3_600_000, timeoutDuration: 5_000 },
);
async function verifyIdentity(headers: Headers, redis: RedisClientType) {
  await authenticateConnection(headers); // Application code. Throws on failure.
  const token = headers.get("X-AgenticOS-Identity");
  if (!token) throw new Error("Missing member assertion");
  const { payload, protectedHeader } = await jwtVerify(token, jwks, {
    algorithms: ["ES256"],
    typ: "agenticos-identity+jwt",
    issuer,
    audience,
    clockTolerance: skew,
    maxTokenAge: 300,
    requiredClaims: ["sub", "org", "iat", "nbf", "exp", "jti"],
  });
  const { aud, sub, iat, nbf, exp, jti } = payload;
  if (
    !protectedHeader.kid || aud !== audience || payload.org !== org ||
    typeof sub !== "string" || !sub || typeof jti !== "string" || !jti ||
    typeof iat !== "number" || typeof nbf !== "number" || typeof exp !== "number" ||
    ![iat, nbf, exp].every(Number.isInteger) || iat > nbf || nbf >= exp || exp - iat > 300
  ) {
    throw new Error("Invalid member assertion");
  }
  const ttl = Math.max(1, exp + skew - Math.floor(Date.now() / 1000) + 1);
  if (!(await redis.set(`mcp:identity:${issuer}:${jti}`, "1", { NX: true, EX: ttl }))) {
    throw new Error("Replayed member assertion");
  }
  return payload;
}
```

Rotieren Sie den Signaturschlüssel in der Installation mit
`agenticos keys rotate-identity`. Der erste Schlüssel wird sofort aktiv,
weitere werden eine Stunde vor Aktivierung veröffentlicht. Halten Sie den
JWKS-Cache höchstens eine Stunde. Der bisherige Schlüssel bleibt während der
Übergangszeit veröffentlicht.

## Was bei einem Zug passiert { #what-happens-on-a-turn }

Jeder Server wird vor Beginn des Zuges mit einem kurzen `tools/list`-Handshake
geprüft, und die Prüfungen laufen nebenläufig. Ein Server hat 3 Sekunden, um die
Verbindung anzunehmen, und 10 Sekunden für den ganzen Handshake, denn einer, der
das Token jeder Anfrage bei seinem Identitätsanbieter prüft, ist langsam, ohne
ausgefallen zu sein. Ein Server, der in den
letzten zwei Minuten mit derselben Anmeldung auf seine Prüfung geantwortet hat, wird
nicht erneut geprüft: Der nächste Zug einer Unterhaltung bindet ihn sofort ein. Ist
er inzwischen ausgefallen, läuft dieser Zug ohne seine Tools weiter, und der nächste
prüft ihn wieder.

Der Name eines Tools erreicht das Modell als Präfix plus dem eigenen Namen des
Servers - und Anbieter lehnen einen Namen über 64 Zeichen oder mit anderem als
Buchstaben, Ziffern, `_` und `-` ab, indem sie die ganze Anfrage ablehnen. Ein
solcher Name wird angepasst: abgelehnte Zeichen ersetzt, das Ende gekürzt und acht
Hex-Ziffern eines Hashs angehängt, sodass zwei lange Namen zwei Tools bleiben. Der
Server wird weiterhin unter seinem echten Namen aufgerufen.

!!! warning "Ein nicht erreichbarer Server wird mit einer Warnung übersprungen, nicht ausgelöst"

    Die Initialisierung wird einmal wiederholt, bevor ein Tool ausgeführt wird. Dieser Schutz gilt für frisch geprüfte Server, zwischengespeicherte Connections und das integrierte Plattform-MCP. Bei einem Fehler der Tool-Erkennung bleiben die übrigen Tools verfügbar. Ein Transportfehler während eines Tool-Aufrufs wird dem Modell als fehlgeschlagene Anfrage mit unbekanntem Ergebnis gemeldet; Schreibzugriffe werden nie automatisch wiederholt. Die lokale Plattforminitialisierung hat für Authentifizierung und Kaltstart ein Zeitlimit von 15 Sekunden; entfernte Verbindungen behalten ihr Limit von 3 Sekunden.

    Pydantic AI betritt beim Start eines Runs jedes Toolset, ein toter Server würde
    sonst also den ganzen Zug abbrechen: Ein abgelaufenes Token auf einer
    Connection legte jeden Agent lahm, der sie benennt, auch die, die sie nie
    gebraucht haben.

    Das Modell antwortet dann **ohne** diese Tools und erfährt das: Ein Hinweis
    der Plattform neben der Nachricht der Person nennt den Server, sagt, dass er
    nicht geantwortet oder die Verbindung abgelehnt hat, und bittet das Modell zu
    sagen, dass er gerade nicht erreichbar war, statt ein leeres Ergebnis zu
    melden. Das gilt auch für einen Server, der eben noch geantwortet hat und beim
    Verbinden des Zugs scheitert. Richtig für einen Chat-Zug, falsch, wenn Sie
    angenommen haben, ein Tool sei immer da.

    Der Hinweis steht weder im System-Prompt noch in der gespeicherten
    Unterhaltung, eine verpasste Prüfung lässt den System-Prompt also unverändert.
    Die Tools des Servers fehlen in diesem Zug jedoch in der Anfrage, sodass der
    Prompt-Cache des Anbieters trotzdem verfehlt werden kann. Ein Anruf erhält den
    Hinweis in seinen Anweisungen.

Das ist ein bewusster Kompromiss. Der `/test`-Endpunkt und `last_status` sind der
Weg, es herauszufinden, und der [Audit-Trail](governance.md#audit) hält fest, was
tatsächlich gelaufen ist.

### In einer Testumgebung und in einem Eval { #in-a-test-environment-and-in-an-eval }

Eine benannte [Umgebung](environments.md#test-connections) kann ein
organisationsweites Binding mit einer Testverbindung beantworten — einem
Sandbox-CRM in `staging`. Der Turn erreicht dann den Testserver unter dem Namen
der Produktionsverbindung, sodass das Modell dieselben Tools sieht; ist die
Testverbindung weg oder deaktiviert, ist das Binding für diesen Turn aus, und
die Produktion wird nie stattdessen erreicht.

In einem Eval wird jeder Aufruf einer Produktionsverbindung angehalten und mit
seinen Argumenten aufgezeichnet statt ausgeführt. Die einzige Ausnahme ist ein
Tool, das der Server sowohl mit `readOnlyHint: true` als auch mit
`openWorldHint: false` markiert - es liest nur und erreicht nichts jenseits
dieses Servers -, auf einer Verbindung, die diesen Markierungen vertraut. Ein
Tool, das nur liest, aber `openWorldHint` weglässt oder auf true setzt, wird mit
dem Grund `external` angehalten: Ein Open-World-Tool wie eine Websuche gibt
seine Argumente an alles weiter, was es erreicht, und ein Eval führt Text aus,
den noch niemand geprüft hat.

Beide Markierungen sind die eigene Angabe des Servers, und **ihnen zu vertrauen
ist die Entscheidung des Betreibers**: Das Vertrauen ist auf jeder Verbindung
aus, und nichts auf dieser Seite prüft, was ein Server über sich selbst sagt.
Schalten Sie es nur für einen Server ein, von dem Sie wissen, dass er sein
eigenes System erreicht und sonst nichts. Eingeschaltet wird es im Dialog
**Tools** der Verbindung. Der Dialog nennt, wie viele Tools angeben, nur zu
lesen, und die Änderung wird mit dieser Zahl im Audit erfasst.

### Seiten, die ein Tool mitbringt { #pages-a-tool-comes-with }

Manche Server beantworten einen Tool-Aufruf mit einer Seite und mit Daten:
[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview), die offizielle
Erweiterung `io.modelcontextprotocol/ui`. Ein Tool nennt in `_meta.ui.resourceUri`
eine `ui://`-Seite, und ein Host, der Seiten zeigt, stellt sie mit dem Ergebnis dar -
ein Diagramm, ein Dashboard, eine Grafik, mit der jemand arbeiten kann.

Auf einer Verbindung mit eingeschaltetem `mcp_apps`:

- Die Verbindung sagt dem Server, dass sie Seiten zeigt, und ein Aufruf eines
  solchen Tools wird mit dem gespeichert, was die Seite braucht: ihrer Adresse,
  der Eingabe des Aufrufs und dem ganzen Ergebnis des Servers (ohne Bilder und
  Blobs). Ein Ergebnis über 1 MiB wird nur als Text gezeigt.

- Der **Web-Chat** zeigt die Seite unter der Antwort, sobald der Turn gespeichert
  ist, und wieder, wenn die Unterhaltung erneut geöffnet wird. Channels, die API,
  das Embed und Voice zeigen wie bisher das Text-Ergebnis.

- Die Seite wird bei jeder Anzeige vom Server gelesen, über eine signierte Adresse,
  die fünf Minuten gilt, mit dem Credential der Verbindung. Von der Seite selbst
  wird hier nichts gespeichert.

- Eine Seite ist das Ergebnis ihres Aufrufs. Verbirgt der Autor des Agents den
  Aufruf, als `redacted` oder `private`, erhält nur eine Person, die die
  Konfiguration des Agents sehen darf, die Seite, ihre Tool-Aufrufe und ihre
  Ressourcen; allen anderen wird gesagt, dass sie nicht mehr da ist. Siehe
  [Wer die Aufrufe eines Tools sieht](#who-sees-a-tools-calls).

- Eine Seite gehört zur genauen gespeicherten Nachricht und zum Tool-Aufruf.
  Verwendet ein Provider dieselbe Aufruf-ID in einem späteren Turn erneut,
  ersetzt dies keine ältere Seite. Jeder Abruf der signierten Adresse prüft den
  aktuellen Zugriff der lesenden Person. Eine neue Verbindungsadresse oder die
  Autorisierung eines anderen Kontos macht ältere Seiten ungültig. Der
  Kommunikationskanal gehört zu diesem Dokument: Navigiert der Frame weiter,
  erhält das nächste Dokument weder den Relay-Zugriff noch eine laufende Antwort.

Mit ausgeschaltetem `mcp_apps` ändert sich nichts: Den Seiten-Eintrag, den Pydantic AI
an ein solches Ergebnis hängt, verwirft schon das Toolset, sodass ihn keine
Oberfläche sieht.

!!! warning "Eine Seite ist Code des Serverbetreibers und läuft im Browser der lesenden Person"

    Die Seite hat eine opake Origin und kann weder Cookies, Storage oder DOM
    der Konsole lesen noch native Dialoge (`alert`, `confirm`, `prompt`) öffnen.
    Externe Ressourcen und Netzwerkanfragen sind standardmäßig gesperrt. Im
    Edit-Dialog der Verbindung lassen sich bis zu 32 exakte HTTPS-Origins unter `mcp_app_domains` freigeben. Gewährt werden ausschließlich
    Origins, die die Ressource in `_meta.ui.csp` anfordert **und** die Verbindung
    freigibt: `resourceDomains` für Skripte, Styles, Schriftarten, Bilder und
    Medien sowie `connectDomains` für Fetch-Anfragen. Wildcards, private
    IP-Adressen, Origins der Installation, verschachtelte Frames und eigene
    Basis-URLs bleiben gesperrt. Eine freigegebene Origin kann Daten erhalten,
    die die Seite dorthin sendet; prüfen Sie sie vor der Freigabe. Ein Link wird
    zuerst der Person zur Entscheidung vorgelegt.

    Ein eigenständiges draw.io-Diagramm kann ohne externe Origins dargestellt
    werden. Braucht seine Seite zusätzliche Schriftarten oder externe Ressourcen,
    geben Sie nur die exakten Origins frei, die die aktuelle Ressource anfordert,
    etwa `https://viewer.diagrams.net`. Metadaten des Inhalts haben Vorrang vor
    der Ressourcenliste; eine explizit leere Deklaration gewährt nichts. Entfernte
    Origins werden beim nächsten Laden der Seite gesperrt.

Die Konsole leitet die MCP-Anfragen der Seite an ihren Server weiter: `tools/call` und `resources/read` (nur `ui://`-Ressourcen). Ein
weitergeleiteter Aufruf darf nur, was der Run durfte, der den ursprünglichen
Aufruf gemacht hat, und was das Binding des Agenten jetzt erlaubt:

- Er geht an die Verbindung des Aufrufs selbst, und die eigene Verbindung einer
  Person nur für diese Person. Die lesende Person muss an der Unterhaltung
  teilnehmen können; ein geteiltes Transkript zu lesen lässt eine Seite nicht
  handeln.

- Das Tool muss Seiten angeboten werden (`_meta.ui.visibility`). Für das Modell
  sichtbare Tools werden anhand ihres eigenen Namens gegen die gespeicherte und
  aktuelle Binding-Liste sowie die aktuelle Verbindungsliste geprüft.

- Ein App-only-Hilfstool mit derselben `resourceUri` wie diese Seite benötigt
  das ursprüngliche Seiten-Tool auf jeder Liste. Eine ausdrücklich andere oder
  ungültige URI wird abgelehnt. Ein serverweit geteiltes App-only-Tool ohne
  `resourceUri` benötigt **sowohl das ursprüngliche Seiten-Tool als auch seinen
  eigenen Namen** auf jeder einschränkenden Liste; `null` bedeutet uneingeschränkt.
  Die Erlaubnis, eine Seite anzuzeigen, gewährt kein unaufgeführtes geteiltes Tool.
  Aufrufe bleiben auf der eigenen Serververbindung dieser Seite.

- Er hält sich auch an das Binding des Agenten, wie es jetzt ist, aus seiner
  veröffentlichten Version: Ein Tool von der Liste des Bindings zu nehmen oder dort
  Freigaben zu verlangen, gilt sofort für die Seiten, die schon in Unterhaltungen
  stehen. Ein archivierter Agent oder einer ohne dieses Binding lässt seine Seiten
  nichts mehr aufrufen. Ein seither gelockertes Binding lockert das des Runs nicht.

- Ein Aufruf mit Freigabepflicht **wartet in der vorhandenen Freigabewarteschlange**.
  Unter `writes` betrifft das Tools ohne ausdrückliches `readOnlyHint`. Prüfen
  Sie das genaue Tool, seine Argumente und die MCP-Verbindung bzw. das Konto.
  Nur ein Mitglied mit aktuellem `approvals:decide` darf zustimmen; andere
  Mitglieder können die Seite warten lassen, bis eine berechtigte Person in
  der Warteschlange entscheidet.

- Die Entscheidung gilt für den gespeicherten Quellaufruf, das anfragende
  Mitglied, das Tool und die exakten Argumente. Sie erlaubt einen Versand und
  keine dauerhafte Zustimmung. Vor der Ausführung werden Unterhaltungszugriff,
  Verbindungsidentität, Tool-Listen und Freigabeberechtigung erneut geprüft.
  Der ursprüngliche Agenten-Run dient nur als Herkunftsnachweis: Eine Seitenaktion
  freizugeben setzt ihn nicht fort und startet keinen Modellaufruf.

- Eine wartende Aktion verfällt nach `APPROVAL_EXPIRY_HOURS`, wie andere
  Tool-Freigaben. Abgelehnte, abgelaufene, unpassende oder bereits verwendete
  Entscheidungen erlauben keinen Aufruf. Das Schließen der Seite genehmigt
  nichts; öffnen Sie sie bei Bedarf erneut und fordern Sie eine neue Aktion an.

- Der Versand wird vor dem Serverkontakt dauerhaft gespeichert, das Ergebnis
  separat als abgeschlossen, Serverfehler oder unbekannt. Bei Timeout oder
  verlorener Antwort kann die entfernte Wirkung unbekannt bleiben: Prüfen Sie
  das Zielsystem vor einer neuen Aktion. Die Konsole wiederholt diesen Versand
  nie automatisch.

- Der [Audit-Trail](governance.md#audit) enthält Freigabeanfragen, Entscheidungen,
  Verwendung sowie Aufrufversuche und Ergebnisse, ohne Tool-Argumente oder
  Tool-Ergebnisse in diesen Einträgen. Die Freigabe selbst bewahrt die exakten
  Argumente zur Prüfung auf. Alle Seiten einer Person teilen 300 Anfragen pro
  Minute, einschließlich Freigabestatus. Jeder Frame lässt höchstens vier
  gleichzeitige Anfragen zu und prüft offene Freigaben alle fünf Sekunden.
  Jeder Ladevorgang reserviert vorab 8 MiB: 64 MiB je gespeichertem Aufruf und
  Person pro Minute sowie 128 MiB je Person pro Minute. Neue signierte Adressen
  teilen diese Budgets. Gleichzeitig läuft höchstens ein Ladevorgang je Person
  und Aufruf sowie 16 je API-Prozess; lokale Grenzen gelten auch bei einem
  Redis-Ausfall. Dekodiertes HTML, JSON-Antworten und einzelne SSE-Ereignisse
  sind auf 8 MiB begrenzt. Der Client fordert unkomprimierte Antworten an und
  verweigert unerwartete Kompression vor dem Dekodieren.

Was der Host einer Seite nicht anbietet, beantwortet er als nicht gefunden: eine
Nachricht als die Person senden, ändern, was dem Modell gesagt wird, und
Anzeigemodi außer inline. Server, die über SSE erreicht werden, bekommen keine
Seiten.

!!! warning "Beide MCP-Apps-Migrationen vor dem Aktivieren anwenden"

    Stoppen Sie alte API-Prozesse und Worker, bevor Sie nach
    `0390_event_delivery_history_idx.py` zuerst `0391_mcp_apps.py` und dann
    `0392_mcp_app_approvals.py` anwenden. Die erste ergänzt Schalter und
    Origin-Liste der Verbindung sowie gespeicherte Seitendatensätze. Bestehende
    Verbindungen bleiben ausgeschaltet, ohne freigegebene Origins. Die zweite
    bindet Freigaben an Quellaufruf und anfragende Person und hält den einmaligen
    Versand fest.

    Sichern Sie die Datenbank vor dem Upgrade. Ein Downgrade wird verweigert,
    solange Freigabehistorie für Seitenaktionen besteht: Älterer Code würde sie
    als gewöhnliche Run-Freigaben lesen. Stellen Sie zum Zurückrollen ein Backup
    vor MCP Apps wieder her; ein reiner Code-Rollback über diese Grenze wird
    nicht unterstützt. Tool-Namen mit mehr als 64 Zeichen verhindern ebenfalls
    den Downgrade der Freigabemigration, statt abgeschnitten zu werden.

#### Beispiele mit Excalidraw und Figma { #design-mcp-apps }

**Excalidraw:** Wähle den vorhandenen Katalogeintrag und verbinde ihn ohne
Zugangsdaten. Aktiviere **Die eigenen Seiten des Servers im Chat zeigen** (Show the server's own pages in the chat). Der öffentliche
Endpunkt ist `https://mcp.excalidraw.com/mcp`. Genehmige `https://esm.sh` unter
**Erlaubte Seiten-Ursprünge** (Allowed page origins) nur, wenn die Ressource es weiterhin deklariert: Die aktuelle
Seite lädt dort Abhängigkeiten. Kein Ursprung wird automatisch genehmigt.

Binde die Verbindung an deinen Agenten, veröffentliche ihn und bitte im Webchat
um ein kleines Architekturdiagramm. Die Inline-Vorschau bietet Ansichtssteuerungen
und öffnet sich aus dem gespeicherten Chat erneut. Checkpoint- und Export-Tools
unterliegen weiterhin der Tool-Liste und Freigaberichtlinie; ohne `readOnlyHint`
erfordert `writes` eine Freigabe.

Unterstützt wird die **Inline-Vorschau**, nicht der Vollbildeditor. Der Host bietet
weder Vollbild noch `ui/update-model-context`, mit dem der Editor Änderungen an
das Modell übermittelt. Die externe Anwendung wird über das Export-Tool und die
Linkbestätigung der Konsole geöffnet. Siehe die [offizielle Excalidraw-Serverdokumentation](https://github.com/excalidraw/excalidraw-mcp).

Wenn du `allowed_tools` an der Verbindung oder im Agenten-Binding einschränkst,
füge `create_view` und jedes benötigte geteilte Hilfstool hinzu:
`export_to_excalidraw`, `save_checkpoint` oder `read_checkpoint`. Füge `read_me`
hinzu, wenn das Modell die Zeichenanweisungen des Servers benötigt. App-only-Tools
bleiben vor dem Modell verborgen; die Erlaubnis des Seiten-Tools erweitert keine
einschränkende Liste.

**Figma:** Der vorhandene Katalogeintrag nutzt `https://mcp.figma.com/mcp` mit OAuth.
Folge der [Einrichtung des Figma-Remoteservers](https://developers.figma.com/docs/figma-mcp-server/remote-server-installation/):
Figma verlangt einen genehmigten MCP-Client und ein Figma-Konto. Der Katalogeintrag
registriert oder genehmigt AgenticOS nicht bei Figma. Verwende für vom Anbieter
vergebene Client-Zugangsdaten die OAuth-Clientfelder des Verbindungsdialogs und
registriere die dort gezeigte exakte Callback-URL.

Figma ist dokumentiert, ohne authentifizierte Kompatibilität zu behaupten: Eine
anonyme Anfrage liefert `401` und prüft weder Tools noch Apps-Seiten. Aktiviere
Seiten nur für Tools, die MCP Apps ankündigen; gewöhnlicher Designkontext oder
ein Link ist keine interaktive Seite.

### Einen aus dem Builder heraus verbinden { #connecting-one-from-the-builder }

Der Tab **MCP-Server** (MCP servers) eines Agents listet den gesamten Katalog, nicht nur das,
wofür es Zugangsdaten gibt. Ein Server ohne welche ist kein Kontrollkästchen — es
gibt keine Connection-Id, die der Spec halten könnte — also öffnet die Karte den
Verbindungsdialog **an Ort und Stelle**.

Ein Server mit Token oder ganz ohne Zugangsdaten wird verbunden, ohne die Seite zu
verlassen, und die neue Connection ist für den Agent angehakt, sobald sie
existiert. Das Verbinden prüft den Server, und seine Tools erscheinen sofort aus
dieser Prüfung - Server wählen, verbinden und festlegen, was der Agent aufrufen
darf, ist ein Weg. Eine fehlgeschlagene Prüfung sagt im Hinweis, warum, und die
Verbindung bleibt zum Korrigieren erhalten.

!!! info "OAuth öffnet einen Tab"

    Der Einwilligungsbildschirm gehört dem Provider, es gibt also nichts, wo man
    bleiben könnte — aber es gibt einen Weg, den gerade bearbeiteten Agent nicht zu
    verlieren. Schließen Sie im geöffneten Tab ab und kommen Sie zurück; der Server
    erscheint in der Liste, sobald er autorisiert ist.

### Ein Server, mehrfach verbunden { #one-server-connected-several-times }

Eine Organisation darf denselben Server mehr als einmal verbinden — ein Notion mit
Nur-Lese-Zugriff auf einen Workspace, ein weiteres auf eine einzelne Datenbank
beschränkt, ein drittes mit Admin-Zugangsdaten. Das ist eine unterstützte Form,
keine Notlösung: Namen sind pro Organisation eindeutig statt pro Katalogeintrag,
und der Name ist das Tool-Präfix, sodass das Modell `notion_readonly_search` und
`notion_admin_search` als verschiedene Tools sieht.

Binden Sie das, was der Agent haben soll, oder mehrere nebeneinander — siehe
[mehrere Konten eines Servers](#several-accounts-of-one-server). Der Builder
zeigt eine Karte je Server und listet dessen Konten in den Einstellungen des
Servers, jedes unter seinem Label und seinem Namen.

!!! tip "Der Name ist der ganze Unterschied"

    `notion` und `notion-2` sagen niemandem etwas. Benennen Sie eine Connection
    danach, was sie erreichen darf — `notion-handbook`, `notion-admin` —, denn
    genau diese Zeichenkette liest das Modell, wenn es entscheidet, welches Tool es
    aufruft.

### Namenskollisionen { #name-collisions }

!!! note "Tools werden mit dem Namen der Connection präfigiert"

    `github-work` wird zu `github_work_*`, denn zwei Server, die denselben
    Tool-Namen anbieten, lassen Pydantic AI bei Duplikaten auslösen, was den Zug
    abbricht.

    Eine Allowlist filtert *vor* dem Präfigieren, sie vergleicht also gegen die
    unpräfigierten Namen, die in der UI gewählt wurden.

Zwei Connections, deren Namen auf dasselbe Präfix hinauslaufen, werden
dedupliziert — die erste gewinnt, mit einer Warnung, die die unterlegene benennt.
Vom Deployment verwaltete Server kommen zuerst, gewinnen also gegen eine
Nutzer-Connection, die zufällig denselben Namen wählt.

Ein Präfix hält die Tools eines Servers von denen eines anderen getrennt, aber nicht
von den übrigen Tools des Agenten. Eine Connection namens `request`, deren Server
`capability` anbietet, präsentiert `request_capability`, das fast jeder Agent schon
hat, und `create` mit `chart` landet auf `create_chart` der Capability charts.

Das Veröffentlichen lehnt eine solche Bindung ab und vergleicht dafür die Tools aus der
letzten Prüfung der Connection mit den Capability-Tools des Agenten und den eigenen
der Plattform. Erreicht eine Kollision trotzdem einen Run - ein Server hat das Tool
hinzugefügt, eine Connection wurde umbenannt -, bleibt in diesem Zug der ganze
Server außen vor, und das Modell erfährt, warum, wie bei einer Präfix-Kollision.
Benennen Sie die Connection um, oder schränken Sie ihre Tools ein.

### Zustand, Nutzer und Aufrufe { #health-users-and-calls }

Die Karte eines Servers auf der Seite MCP servers zeigt seinen Zustand als Ring
um sein Logo: grün, wenn seine Konten antworten, bernsteinfarben, wenn eines bei
der letzten Prüfung nicht geantwortet hat oder eine Autorisierung braucht,
gestrichelt, wenn alle ausgeschaltet sind, und keinen für einen Server, den
niemand verbunden hat. Ein Screenreader liest den Zustand in Worten vor.
**Verwalten** auf der Karte öffnet die Liste seiner Konten, die sagt, welches
und was es meldete; wer MCP-Server verwaltet, kann ihn dort erneut prüfen.
Ein OAuth-Konto, dessen Anmeldung nicht erneuert werden konnte, wird als
autorisierungsbedürftig statt als unerreichbar gezeigt, mit **Autorisieren**, um
sich erneut anzumelden.

Alle fünfzehn Minuten prüft die Installation jeden Server der Organisation, und
jeder Run prüft vor der Runde die Server, an die sein Agent gebunden ist. Hört
ein Server auf zu antworten, bekommen die Administratoren und die Eigentümer der
daran gebundenen Agents eine Benachrichtigung **MCP-Server antwortet nicht** für
diesen Ausfall, egal wie viele Prüfungen oder Runs ihn finden, und **MCP-Server
antwortet wieder**, sobald er zurück ist. Der nächste Ausfall meldet sich
erneut. Beide kommen in der App und per E-Mail, und jede Person kann jede davon
unter **Einstellungen → Benachrichtigungen** abschalten. Die eigene Verbindung
eines Mitglieds sendet keine, und eine Anmeldung, die erneuert werden muss,
zählt nicht als Ausfall.

Auf der MCP-Seite nennt jedes Konto der Organisation die Agents, die daran
gebunden sind, und **Was Agents gefragt haben** listet die letzten Aufrufe ihrer
Tools: welches Tool, welcher Agent, wie es lief und in welchem Run. Was gefragt
und geantwortet wurde, wird nicht gezeigt - es bleibt im Gespräch. Jeder Aufruf speichert die Verbindung, die ihn bedient hat; die eigene
Verbindung eines Mitglieds mit demselben Namen erscheint daher nicht, und
Aufrufe aus der Zeit davor erscheinen gar nicht. API: `used_by` an
`GET /api/v1/mcp-connections` und `GET /api/v1/mcp-connections/{id}/calls`.

**Zu einem Agent hinzufügen** bindet ein Konto in den Entwurf eines gewählten
Agents, und das Verbinden eines Kontos per Schlüssel oder das Abschließen seiner
Anmeldung bietet dasselbe an.

### Eine Verbindung archivieren { #archiving-a-connection }

Ein Konto, das niemand nutzt, lässt sich archivieren statt löschen:
**Archivieren** im Menü des Kontos auf der Seite der MCP-Server. Die Konten der
Organisation brauchen `mcp:manage`; ein Mitglied archiviert nur seine eigenen.
Nichts wird gelöscht: die Zugangsdaten, die Tool-Allowlist und jede Bindung an das
Konto bleiben. Solange es archiviert ist:

- Agents, die es binden, behalten die Bindung und lassen seine Tools weg, wie bei
  einem ausgeschalteten Konto. Ihre Specs ändern sich nicht, und Veröffentlichen
  mit der Bindung ist erlaubt. Die Seite des Agents und der
  Veröffentlichungsdialog sagen jedem, der die Konfiguration des Agents lesen
  darf, dass das Konto archiviert ist, mit **Wiederherstellen** für Inhaber von
  `mcp:manage` und **Lösen** für alle, die den Agent bearbeiten dürfen.
  `GET /agents/{id}/archived-connections` nennt die archivierten Konten, die
  dieser Agent bindet, und keine anderen;
- hat eine Person mehrere Konten eines Servers, überspringt eine Bindung an *das
  eigene Konto jeder Person* das archivierte und nimmt das nächste;
- es ist schreibgeschützt. Bearbeiten, Prüfen, erneutes Anmelden und das
  Verbinden eines Kontos mit demselben Namen werden mit „Restore it first“
  abgelehnt. Löschen bleibt möglich, und der Name bleibt belegt;
- die Standardlisten, die Auswahl im Builder, der Workflow-Schritt **MCP call**
  und die regelmäßige Statusprüfung lassen es weg. Archivieren schließt einen
  offenen Ausfall, sodass kein **MCP-Server antwortet wieder** folgt. Watches, die
  es lesen, halten als **Verbindung archiviert** an und laufen nach dem
  Wiederherstellen weiter. Eine aktive Routine, die ihre Ereignisse darüber
  empfängt oder es als Quelle liest, läuft nicht, solange es archiviert ist, und
  läuft nach dem Wiederherstellen wieder. Darüber lässt sich nichts Neues
  einrichten.

`GET /mcp-connections/{id}/archive-impact` (und dasselbe unter
`/me/mcp-connections`) nennt die aktiven Agents, die das Konto binden oder es als
Testsystem einer Umgebung nutzen, unter denen, die du ansehen darfst, zählt die
übrigen und zählt die aktiven Routinen und Watches, die es erreicht, sowie die
veröffentlichten Workflows, deren Schritt **MCP call** es nutzt; die Bestätigung
zeigt das.

`POST …/archive` legt es weg, mit dem Audit-Eintrag `mcp_connection.archived`.
`POST …/unarchive` stellt es an oder aus wieder her, wie es war, schreibt
`mcp_connection.unarchived` und prüft ein eingeschaltetes Konto einmal:
`needs_reconnect` in der Antwort und eine Warnung in der Konsole sagen, dass die
Prüfung fehlschlug. `GET /mcp-connections?include_archived=true` listet archivierte
Konten neben den übrigen; der Zustand **Archiviert** im Filter der Seite der
MCP-Server listet sie zum Wiederherstellen oder Löschen.

Aufräumen schlägt vor, einen Server der Organisation zu archivieren, den lange
kein Agent aufgerufen hat, und einen lange archivierten zu löschen. Dasselbe
schlägt es einem Mitglied für seine eigenen Verbindungen vor, nur ihm; siehe
[Aufräumen](governance.md#housekeeping). Der Zustand **Zu prüfen** im Filter
listet die Server der Organisation für Mitglieder mit `mcp:manage` und die
eigenen Verbindungen eines Mitglieds, jeweils auf der Karte ihres Servers, für dieses
Mitglied. Die Seite hält den Zustandsfilter in ihrer Adresse, als
`?show=review` oder `?show=archived`.

Im Verbindungsdialog des Servers sagt ein Konto der Organisation, wann ein Agent
es zuletzt aufgerufen hat, wie oft die Prüfung es erreicht und wie viele
Ausfallalarme es in 30 Tagen auslöste. Das eigene Konto des Lesers sagt, wann
er es zuletzt aufgerufen hat, und zeigt seinen Vorschlag. Ein Aufruf einer
eigenen Verbindung eines Mitglieds erfasst diese Verbindung, in der
Organisation, in der der Aufruf erfolgte; Aufrufe von vor dieser Erfassung
zählen als keine, sodass eine eigene Verbindung, die seitdem niemand aufgerufen
hat, ab dem Upgrade zählt, das mit der Erfassung begann.

## Der Katalog { #the-catalog }

Eine Auswahl, die leer beginnt und nach einer URL fragt, ist eine Auswahl, die
niemand nutzt; also kommen die gängigen Server mit den Metadaten, die zum Verbinden
nötig sind: die URL, wie sie sich authentifiziert, was man demjenigen sagt, der
Zugangsdaten einfügt.

Dies ist eine von Hand gepflegte Liste, **kein** Spiegel der öffentlichen
Registry. Jeder Eintrag ist ein kleines Versprechen — dass jemand den Server
angesehen hat, dass der Auth-Flow funktioniert, dass die Beschreibung ehrlich ist
— und eine gespiegelte Registry kann dieses Versprechen nicht geben.

!!! info "Was Spiegeln tatsächlich hinzufügen würde"

    Die offizielle Registry wurde im August 2026 vollständig gelesen: 20.100
    Datensätze, 7.127 davon die aktuelle Version eines aktiven Servers, 5.824 mit
    einem gehosteten HTTPS-Endpunkt, über 5.141 verschiedene Hosts hinweg. Die
    „tausenden Server“, mit denen eine Registry wirbt, sind also real.

    Gegen diesen Katalog abgeglichen gehörten **vier** dieser Hosts zu einem
    Unternehmen, das die meisten Leser wiedererkennen würden, und fehlten hier —
    CircleCI, New Relic, Statsig und Lusha, alle vier jetzt gelistet. Der Rest der
    nicht abgedeckten Hosts sind Einzelprojekt-Server, Proxys auf
    `workers.dev`, SEO-Werkzeuge und Spiele: alphabetisch sind die ersten paar eine
    Grundstückspreis-Abfrage, ein Werkzeug für Handwerkerangebote und ein
    ungarischer Fensterkalkulationsdienst.

    Beide Tatsachen lohnt es, zugleich im Kopf zu behalten. Der Katalog ist nicht
    knapp an Einträgen, weil niemand nachgesehen hätte; er ist so lang, wie er ist,
    weil eine von Hand geprüfte Liste dessen, was ein Unternehmen tatsächlich
    nutzt, bei etwa hundert konvergiert.

### Die Registry steht in derselben Liste, und in der Datenbank { #the-registry-is-in-the-same-list-and-in-the-database }

Der Spiegel wird also mitgeliefert, und **/mcp ist eine Liste über alle** — die
kuratierte Katalog zuerst, dann die eigenen Server der Organisation, dann das
gespiegelte Register, seitenweise: über 4.700
Server, die Zahl, die die Galerie zeigt. Kein
kuratiertes Raster mit einer Suche, die weiter reicht: eine Liste, ein Pager, eine
Zählung.

Das brauchte eine Tabelle. `mcp_registry_servers` gilt deploymentweit und hat
keine `organization_id`, und genau darum ist es eine Tabelle und nicht fünftausend
Zeilen pro Tenant — die Skill-Galerie hat die benachbarte Frage andersherum
entschieden, und der Unterschied ist, dass ein Katalog keine Tenant-Daten sind. Sie
wird von `agenticos cmd mcp-registry-sync` gefüllt, aus dem mitgelieferten Snapshot
oder, mit `--fetch`, aus der Live-Registry.

In der Datenbank gehalten, weil sich eine Datei nicht seitenweise ausgeben lässt.
Tausende Einträge im Speicher könnten „Server, die auf 'linear' passen“ beantworten
und nicht „die vierte Seite von allen“, ohne alles zu laden und zu schneiden. Die
Rangfolge ist aus demselben Grund mit in SQL gewandert: Eine Seite zu ranken heißt,
zu ranken, was auf dieser Seite zufällig stand. Drei Bänder — der Server, der
Linear _heißt_, dann Namen, die es bloß enthalten, dann Beschreibungen, die es
erwähnen — innerhalb eines Bandes der kürzere Name zuerst, sodass `Stripe` vor
`Sweden Payments (Stripe)` liegt.

Es ist eine Liste mit einer Tatsache auf manchen Zeilen, nicht zwei Listen. Eine
Registry-Zeile trägt ein **Registry**-Abzeichen, wo eine kuratierte ihre Auth-Art
trägt, denn der Unterschied ist es wert, bekannt zu sein, bevor jemand
Zugangsdaten einfügt: Niemand hier hat sie geprüft, die Beschreibung ist die des
Herausgebers, und es gibt keinen Token-Hinweis — die Registry hat kein solches
Feld zu spiegeln.

Drei Dinge folgen aus der Größe, und jedes ist ein Grund, warum es eine Suche ist
und keine Auflistung:

- **Seitenweise vom Server, nicht vom Browser gefiltert.** Fünfzig je Seite, und
  die Anfrage, die Kategorie und die Seite sind allesamt Requests. Eine
  Seitengrenze fällt mitten in den Join — 99 kuratierte Zeilen gegen eine
  Seitengröße von 50 — also lebt die Arithmetik in `mcp_listing.page`, mit einem
  Test auf der Grenze, denn ein Off-by-one dort überspringt einen Server oder zeigt
  ihn zweimal, in einer Liste, in der niemand merken würde, welches von beidem.

  **Verbunden (Connected)** umfasst jeden zugänglichen Dienst mit einem
  gespeicherten Organisationskonto oder persönlichen Konto, auch eigene Server
  und Katalog- oder Registry-Einträge auf anderen Seiten. Mehrere Konten teilen
  sich eine Serverkarte. Deaktivierte Konten und Konten mit Handlungsbedarf
  bleiben zur Verwaltung sichtbar. Die Filter für Suche, Kategorie, Anmeldung
  und Verbindungszustand greifen, bevor die Ergebnisse gezählt und seitenweise
  ausgegeben werden.

  Gespeicherte Serverlinks öffnen den Kontodialog auch dann wieder, wenn eine
  fehlgeschlagene Registry-Prüfung oder ein Duplikat den Server unter **Alle (All)**
  ausblendet. Beim URL-Abgleich bleibt die Groß- und Kleinschreibung von Pfaden und
  Abfragewerten erhalten, sodass verschiedene Endpunkte getrennt bleiben. Eine
  erneute Autorisierung verwendet die gespeicherte URL des jeweiligen Kontos.

  In Connected und im Register haben exakte Serverschlüssel Vorrang vor verwandten
  Suchtreffern. Gespeicherte Links werden dadurch auch dann aufgelöst, wenn andere
  Beschreibungen denselben Schlüssel nennen. Registereinträge mit identischen Namen behalten
  eine stabile Reihenfolge über Seiten hinweg.

  Wird ein Registereintrag bei der Synchronisierung entfernt, öffnet sein gespeicherter
  Katalogschlüssel weiterhin die bestehenden Konten. Die Rückkehr von der Anmeldung im Popup
  aktualisiert sowohl Serverseiten als auch gespeicherte Kontolinks.

- **Eine Kategorie erreicht auch den Spiegel.** Die Registry hat keine
  Kategorien, also bekommt jeder Eintrag beim Sync eine aus seinem eigenen Namen
  und seiner Beschreibung, gezählt an den Wörtern, an denen man jede Kategorie
  erkennt; ein Eintrag, der keines davon nennt, landet unter _other_, statt in
  eine Überschrift geraten zu werden. Der Filter **Anmeldung** (Sign-in) fragt danach, was ein
  Server verlangt - OAuth, ein Token, nichts -, und für einen gespiegelten Eintrag
  ist das, was die Katalogprüfung herausgefunden hat.
- **Lokale Symbole.** Kuratierte Dienste verwenden mitgelieferte Markenlogos. Registereinträge ohne bekanntes Logo erhalten Dienst- oder Kategoriesymbole, statt für jeden Server ein Favicon abzurufen. Private, nicht klassifizierte Verbindungen behalten ein Monogramm. Der Katalog funktioniert offline und gibt die betrachteten Serverdomains nicht an einen externen Favicon-Dienst weiter.
- **Ein Snapshot, kein Proxy.** Eine Installation darf nicht aufhören zu
  funktionieren, weil die Registry von jemand anderem ausgefallen ist, und ein
  Name, der gestern aufgelöst hat und heute ins Leere führt, ist schlimmer als
  einer, der nie da war.

  `make platform-bootstrap` lädt sie, ein neues Deployment hat sie also, ohne
  dass jemand das hier liest. `agenticos cmd mcp-registry-sync` frischt sie auf,
  und `--fetch` liest die Live-Registry statt des mitgelieferten Snapshots. Auf
  einem Deployment, das älter ist als die Tabelle, ist die Liste die kuratierten
  hundert, bis der Sync läuft — was sie vor all dem war, es geht also nichts
  verloren, während jemand dazu kommt.

Ein Server in keiner der beiden Listen ist trotzdem erreichbar: **Eigener Server** (Custom server)
nimmt jede URL und braucht überhaupt keinen Katalogeintrag.

!!! info "Vier davon sind Gateways, und sie sind ein anderes Versprechen"

    Composio, Pipedream, Activepieces und Smithery sind nicht die API eines
    Produkts - jedes ist ein Endpunkt auf hunderte oder tausende andere, mit den
    Zugangsdaten auf deren Seite. Der Katalogeintrag bürgt also für das *Gateway*,
    und was der Agent tatsächlich erreichen kann, wird in der Konsole dieses
    Gateways entschieden, von wem auch immer es dort konfiguriert hat.

    Gut zu wissen, bevor man Katalogumfänge mit einem Anbieter vergleicht, der mit
    tausenden Integrationen wirbt: Diese Zahl ist fast immer ein Endpunkt dieser
    Art, nicht tausende Server, die jemand geprüft hat. Beide Formen sind
    nützlich, und sie sind nicht dieselbe Behauptung.

### Serverzugriff durchsetzen { #enforce-server-access }

Die Galerieeinstellungen steuern die Sichtbarkeit. Um die Nutzung einzuschränken, setzen Sie `MCP_SERVER_POLICY_FILE` in jedem API- und Worker-Prozess. Binden Sie dasselbe Verzeichnis schreibgeschützt ein und ersetzen Sie die JSON-Datei darin atomar. Die nächste Prüfung liest die neuen Regeln auch in offenen Chats. Eine fehlende oder ungültige Datei oder eine Größe über 1 MiB sperrt den Zugriff. Ohne Einstellung bleibt das Verhalten unverändert.

```json
{
  "deployment": {"mode": "allow-list", "keys": ["notion", "linear"]},
  "personal": {"mode": "allow-list", "keys": []},
  "organizations": {
    "5faca47a-18d2-4856-a476-07359600fa43": {"mode": "allow-list", "keys": ["notion"]}
  }
}
```

Jede Verbindung muss `deployment` erfüllen. Die Regel für die UUID der Organisation kann dies weiter einschränken. Persönliche Arbeitsbereiche ohne eigene Regel und Anfragen ohne Organisation nutzen gegebenenfalls `personal`. Hier darf die genannte Organisation nur Notion nutzen. Andere gemeinsame Organisationen dürfen auch Linear nutzen, persönliche Arbeitsbereiche keines von beiden.

Für `mode` gilt `all` (Standard) oder `allow-list` mit Katalogschlüsseln in `keys`. Eigene Adressen benötigen einen exakten Eintrag in `custom_urls` oder `allow_custom: true`. Letzteres erlaubt mit `all` alle Server. Bei Einschränkungen muss die URL genau dem Katalog entsprechen. Ordnen Sie variablen oder privaten Einträgen unter `endpoints` auf oberster Ebene die genaue URL je Katalogschlüssel zu. Speichern Sie hier keine Zugangsdaten.

Die Prüfung gilt für Erstellung, Anmeldung, Tests, Veröffentlichung von Agenten, Workflow-Aufrufe, MCP Apps und Agentenwerkzeuge in Chat und API. Gesperrte Verbindungen behalten ihre Zugangsdaten und können gelöscht werden. Berechtigungen und Netzwerkprüfungen bleiben gültig. Der integrierte Plattformserver und native verbundene Konten bleiben unabhängig.

### Wie der Katalog gepflegt wird { #how-the-catalog-is-kept }

Das Versprechen verfällt. Der offizielle Postgres-Referenzserver wurde 2025 aus
`modelcontextprotocol/servers` archiviert, und dieser Katalog hat weiter darauf
verlinkt, sodass das Einzige, was der Eintrag einem Leser bot, eine 404 war. Im
Oktober 2026 war Linear von `/sse` weggezogen, Pipedrive auf einen neuen Host, und
zwölf kuratierte Einträge hatten einen gehosteten Server, den niemand notiert
hatte. Deshalb wird jetzt jeder gelistete Server so aufgerufen, wie eine erste
Verbindung ihn aufruft, mit einem Befehl:

```bash
uv run agenticos cmd mcp-catalog-check --report catalog-check.md
```

Er schickt jedem Server den MCP-Handshake ohne Zugangsdaten und hält fest, was
passiert ist: Er hat geantwortet und seine Tools gelistet (**open**, mit der Zahl
derer, die nur lesen), er hat abgelehnt und veröffentlicht OAuth-Metadaten
(**sign in**), er hat ohne diese Metadaten abgelehnt (**token**), oder er hat gar
nicht wie ein MCP-Server geantwortet (**unreachable**, **broken** oder **refused**
für eine Adresse innerhalb eines Netzes). Zwei Registry-Einträge unter einer
Adresse sind ein Server, und der kürzere Name bleibt. Nirgends wird sich
angemeldet: Ob die Tools nach dem Verbinden funktionieren, ist der eigene Test der
Verbindung.

Was gefunden wurde, steht auf den Karten. Ein Server, der geantwortet hat, zeigt
**Checked** mit dem Datum und seinen Tool-Zahlen, wo er sie gelistet hat. Ein
kuratierter Server, der nicht geantwortet hat, sagt das in Rot und bleibt
gelistet, weil jemand ihn gewählt hat; ein gespiegelter Eintrag, der nicht
geantwortet hat oder einen anderen wiederholt, wird nicht mehr angeboten. Ein
kuratierter Eintrag, der OAuth verspricht und die Metadaten dafür nicht
veröffentlicht hat, gilt nicht als geprüft, denn sein **Verbinden** (Connect) ist der Knopf,
der scheitern würde.

Die Prüfung läuft vor jedem Release mit `--snapshot`, das
`app/core/catalog/mcp_checks.json` schreibt; `make platform-bootstrap` lädt sie,
sodass ein neues Deployment mit dem startet, wogegen das Release geprüft wurde.
Führen Sie den Befehl auf einem Deployment aus, um erneut zu prüfen; seine eigenen
Ergebnisse haben Vorrang vor den mitgelieferten. `--source catalog` prüft nur die
kuratierte Liste in etwa zehn Sekunden; die ganze Registry braucht einige Minuten.
Der Bericht führt jeden kuratierten Eintrag mit dem auf, was er angibt, was
gefunden wurde und warum einer nicht bestanden hat.

`(self-hosted)` unten heißt, der Eintrag beschreibt den Server, aber Sie liefern
die URL: entweder weil er auf Ihrer eigenen Infrastruktur läuft, oder weil der
Anbieter einen Endpunkt je Konto ausgibt.

### Entwicklung { #development }

| Server | Auth | URL |
| --- | --- | --- |
| GitHub | token | `https://api.githubcopilot.com/mcp/` |
| Cloudflare docs | none | `https://docs.mcp.cloudflare.com/mcp` |
| battle.training | none | `https://api.battle.training/mcp` |
| GitLab | token | self-hosted |
| Postman | token | `https://mcp.postman.com/mcp` |
| Vercel | oauth | `https://mcp.vercel.com/` |
| Netlify | oauth | `https://mcp.netlify.com/mcp` |
| Railway | token | `https://mcp.railway.app/mcp` |
| Floo | token | `https://api.getfloo.com/mcp` |
| Replit | oauth | `https://mcp.replit.com/server/mcp` |
| Hugging Face | token | `https://huggingface.co/mcp` |
| Buildkite | oauth | `https://mcp.buildkite.com/mcp` |
| Semgrep | token | `https://mcp.semgrep.ai/mcp` |
| Clerk | oauth | `https://mcp.clerk.com/mcp` |
| WorkOS | oauth | `https://mcp.workos.com/mcp` |
| Render | token | `https://mcp.render.com/mcp` |
| CircleCI | oauth | `https://mcp.circleci.com/v1/mcp` |

### Projektmanagement { #project-management }

| Server | Auth | URL |
| --- | --- | --- |
| Linear | oauth | `https://mcp.linear.app/mcp` |
| Jira & Confluence | oauth | `https://mcp.atlassian.com/v1/sse` |
| Asana | oauth | `https://mcp.asana.com/sse` |
| ClickUp | oauth | `https://mcp.clickup.com/mcp` |
| Trello | oauth | `https://mcp.trello.com/v1` |
| Todoist | oauth | `https://ai.todoist.net/mcp` |
| monday.com | oauth | `https://mcp.monday.com/mcp` |

### Daten und Analytics { #data-and-analytics }

| Server | Auth | URL |
| --- | --- | --- |
| PostgreSQL | token | self-hosted |
| Supabase | token | `https://mcp.supabase.com/mcp` |
| Elasticsearch | token | self-hosted |
| Airtable | token | `https://mcp.airtable.com/mcp` |
| Snowflake | token | self-hosted |
| Databricks | token | self-hosted |
| Google BigQuery | oauth | `https://bigquery.googleapis.com/mcp` |
| PostHog | token | `https://mcp.posthog.com/mcp` |
| Mixpanel | token | `https://mcp.mixpanel.com/mcp` |
| Google Analytics 4 | token | self-hosted |
| Neon | oauth | `https://mcp.neon.tech/mcp` |
| Amplitude | token | `https://mcp.amplitude.com/mcp` |
| Firecrawl | token | `https://mcp.firecrawl.dev/mcp` |
| Exa | token | `https://mcp.exa.ai/mcp` |
| Tavily | token | `https://mcp.tavily.com/mcp` |
| Bright Data | token | `https://mcp.brightdata.com/mcp` |
| Qdrant | none | `https://mcp.qdrant.tech/mcp` |
| Statsig | token | `https://api.statsig.com/v1/mcp` |

### Kommunikation, Support, Wissen { #communication-support-knowledge }

| Server | Auth | URL |
| --- | --- | --- |
| Slack | oauth | `https://mcp.slack.com/mcp` |
| Microsoft Work IQ | oauth | `https://workiq.svc.cloud.microsoft/mcp` |
| Google Workspace (self-hosted) | oauth | self-hosted |
| Microsoft 365 (self-hosted) | oauth | self-hosted |
| Zoom | oauth | self-hosted |
| Intercom | oauth | `https://mcp.intercom.com/sse` |
| Notion | oauth | `https://mcp.notion.com/mcp` |
| GitBook | token | `https://mcp.gitbook.com/mcp` |
| Sanity | token | `https://mcp.sanity.io/mcp` |
| DeepWiki | none | `https://mcp.deepwiki.com/mcp` |
| Health Vietnam | none | `https://healthvietnam.com/mcp` |
| Supermemory | token | `https://mcp.supermemory.ai/mcp` |
| Contentful | token | `https://mcp.contentful.com/mcp` |
| Storyblok | token | `https://mcp.storyblok.com/mcp` |
| Vapi | token | `https://mcp.vapi.ai/mcp` |

### Finanzen, Vertrieb, Handel { #finance-sales-commerce }

| Server | Auth | URL |
| --- | --- | --- |
| Stripe | token | `https://mcp.stripe.com` |
| PayPal | oauth | `https://mcp.paypal.com/sse` |
| Xero | oauth | `https://mcp.xero.com/mcp` |
| HubSpot | oauth | `https://mcp.hubspot.com/` |
| Shopify | oauth | self-hosted |
| Attio | oauth | `https://mcp.attio.com/mcp` |
| Pipedrive | oauth | `https://mcp.pipedrive.ai/mcp` |
| Lusha | oauth | `https://mcp.lusha.com` |

### Observability { #observability }

| Server | Auth | URL |
| --- | --- | --- |
| Sentry | oauth | `https://mcp.sentry.dev/mcp` |
| [LogBrew](https://docs.logbrew.co/guides/mcp) | oauth | `https://logbrew.co/mcp` |
| Grafana | token | `https://mcp.grafana.com/mcp` |
| PagerDuty | oauth | `https://mcp.pagerduty.com/mcp` |
| Datadog | token | `https://mcp.datadoghq.com/api/unstable/mcp-server/mcp` |
| Pydantic Logfire | token | `https://logfire-us.pydantic.dev/mcp` |
| LangSmith | token | `https://api.smith.langchain.com/mcp` |
| Honeycomb | token | `https://mcp.honeycomb.io/mcp` |
| New Relic | token | `https://mcp.newrelic.com/mcp` |

### Marketing und Design { #marketing-and-design }

| Server | Auth | URL |
| --- | --- | --- |
| Mailchimp | oauth | `https://ai-inc.mailchimp.com/claude/mcp/v2` |
| Resend | token | `https://mcp.resend.com/mcp` |
| Webflow | oauth | `https://mcp.webflow.com/mcp` |
| Wix | oauth | `https://mcp.wix.com/mcp` |
| WordPress.com | oauth | `https://public-api.wordpress.com/wpcom/v2/mcp/v1` |
| Semrush | oauth | `https://mcp.semrush.com/v1/mcp` |
| Meta Ads | oauth | `https://mcp.facebook.com/ads` |
| Google Ads | token | self-hosted |
| Similarweb | token | `https://mcp.similarweb.com/mcp` |
| Figma | oauth | `https://mcp.figma.com/mcp` |
| Miro | oauth | `https://mcp.miro.com/mcp` |
| Lucid | oauth | `https://mcp.lucid.app/mcp` |
| Excalidraw | none | `https://mcp.excalidraw.com/mcp` |
| Canva | oauth | `https://mcp.canva.com/mcp` |
| Mint | oauth | `https://mcp.mint.gg/mcp` |
| Klaviyo | oauth | `https://mcp.klaviyo.com/mcp` |

### Automatisierung, Speicher, Produktivität, Medien { #automation-storage-productivity-media }

| Server | Auth | URL |
| --- | --- | --- |
| Zapier | oauth | `https://mcp.zapier.com/api/mcp/mcp` |
| Make | token | self-hosted |
| n8n | token | self-hosted |
| Box | oauth | `https://mcp.box.com/mcp` |
| Dropbox | oauth | `https://mcp.dropbox.com/mcp` |
| Calendly | oauth | `https://mcp.calendly.com/` |
| Typeform | oauth | `https://api.typeform.com/mcp` |
| SurveyMonkey | oauth | `https://mcp.surveymonkey.com/mcp` |
| QuestionPunk | oauth | `https://app.questionpunk.com/api/v1` |
| DeepL | oauth | `https://mcp.deepl.com/v1/mcp` |
| ElevenLabs | oauth | `https://api.elevenlabs.io/v1/mcp` |
| Magic Hour | token | `https://mcp.magichour.ai/?profile=core` |
| Fireflies | token | `https://mcp.fireflies.ai/mcp` |
| Egnyte | oauth | `https://mcp-server.egnyte.com/mcp` |
| Apify | token | `https://mcp.apify.com` |
| Tally | token | `https://api.tally.so/mcp` |
| Pipedream | oauth | `https://mcp.pipedream.net/v2` |
| Composio | token | self-hosted |
| Activepieces | token | `https://mcp.activepieces.com/mcp` |
| Cal.com | token | `https://mcp.cal.com/mcp` |

### Alles Übrige { #anything-else }

**Smithery** — token — `https://mcp.smithery.ai/mcp`. Ein Registry-Gateway: Die
darüber erreichten Server sind das, was dieses Konto bei Smithery installiert hat,
was der Agent also tun kann, wird dort entschieden und nicht hier.

**Eigener Server** — jeder per URL erreichbare MCP-Server. Seine Tools werden beim
Verbinden introspiziert, und nichts an ihm muss vorher im Katalog stehen. Der
Katalog erspart jemandem das Nachschlagen einer URL; er ist kein Tor.

Die Adresse eines eigenen Servers einzutippen, fragt ihn, ob man sich anmelden
kann: dieselbe Erkennung, die ein OAuth-Ablauf ausführt (RFC 9728, dann RFC 8414),
ohne etwas zu registrieren, über `POST /api/v1/me/mcp-connections/probe`. Wenn ja,
wird **OAuth** für Sie gewählt und Verbinden öffnet die Anmeldung; registriert der
Server Apps nicht selbst, fragt der Dialog nach Client-ID und Secret vom Anbieter;
veröffentlicht er keine OAuth-Metadaten, bleibt ein Token oder keine Zugangsdaten.

Um einen Eintrag zur Liste hinzuzufügen, siehe
[Einen Server zum MCP-Katalog hinzufügen](howto/add-mcp-server.md).

<a id="outlook-setup"></a>

### Microsoft 365 und Outlook { #microsoft-365-and-outlook }

Zwei Katalogeinträge führen zu Microsoft 365, und sie haben verschiedene Aufgaben.

**Microsoft 365 (self-hosted)** ist
[`softeria/ms-365-mcp-server`](https://github.com/softeria/ms-365-mcp-server), ein
Server, den Sie mit `--http` und einer in Microsoft Entra registrierten App
betreiben. Er durchsucht und liest Outlook-Mail, legt Antwortentwürfe in einem
Thread an, sendet sie und verwaltet Kalenderereignisse. Mit `--org-mode` erreicht er
gemeinsame Postfächer und Teams. Geben Sie seine Adresse mit der Endung `/mcp` ein;
jede Connection meldet sich als ein Microsoft-Konto an. Ein Host im eigenen Netzwerk
braucht `OUTBOUND_PRIVATE_ALLOWLIST` oder `MCP_ALLOWED_HOSTS`, wie oben. Mit diesem
Eintrag beantwortet ein Workflow Mails: siehe [E-Mails mit einem freigegebenen
Entwurf beantworten](howto/answer-mail-with-approved-draft.md).

**Microsoft Work IQ** ist Microsofts eigener gehosteter Server, um in einem Aufruf
über Mail, Besprechungen, Chats und Dateien zu fragen. Er unterscheidet sich darin,
was er erlaubt:

- Er blockiert Änderungen - Anlegen, Aktualisieren, Senden -, bis ein
  Tenant-Administrator sie per Richtlinie erlaubt.
- Er wird in Copilot Credits abgerechnet und liefert standardmäßig 25 Ergebnisse.
- Er meldet nur über Microsoft Entra an, als die Person, die verbindet: Registrieren
  Sie eine App mit der Work-IQ-Berechtigung und der
  Redirect-URL dieser Konsole, die der Verbindungsdialog zeigt, und geben Sie beim
  Verbinden deren Client-ID ein. Entra registriert keinen Client vor Ort, die
  Client-ID ist also nicht optional.

Die Work-IQ-Server je Anwendung - Mail, Calendar, Teams, SharePoint, OneDrive und
Word - stehen nicht mehr im Katalog, weil Microsoft sie nur für die Kompatibilität
erhält. Eine bereits angelegte Connection zu einem von ihnen funktioniert weiter,
über ihre Adresse. Ein Agent, der einen als persönlichen Dienst jeder Person
bindet, wird bei der nächsten Veröffentlichung abgelehnt: Binden Sie stattdessen
**Microsoft 365 (self-hosted)** oder **Microsoft Work IQ**.

### Gmail und Google Workspace { #gmail-and-google-workspace }

### MCP oder integrierte Google-Capabilities wählen { #choose-mcp-or-built-in-google-capabilities }

Für bereits unterstützte Vorgänge in Gmail, Kalender, Drive, Docs, Sheets und Slides beginnen Sie mit den [integrierten Capabilities](integrations.md). Sie verwenden normale Google-APIs und erfordern weder die Developer Preview des gehosteten MCP-Dienstes noch einen OAuth-Client für KI-Agenten. Ein Administrator richtet Google einmal unter **Vault → Integrationen** ein. Nutzer verbinden Konten unter **Chat-Steuerung → Einstellungen → Ihre Konten** oder **Integrationen** (`/mcp-servers`), wo integrierte Dienste zuerst erscheinen. Alternativ nutzt ein Agent ausdrücklich ausgewählte Organisationskonten. Mehrere Konten sind möglich.

Googles gehostete Workspace-MCP-Server haben zusätzliche Voraussetzungen: Developer-Preview-Mitgliedschaft, Produkt- und MCP-APIs, einen für KI-Agenten markierten OAuth-Client und den richtigen Callback. Preview-Zulassung und Administratorfreigaben können die Einrichtung verzögern; versprechen Sie weder sofortigen Zugang noch eine feste Wartezeit. Selbst gehostete oder externe Workspace-MCP-Server haben eigene Voraussetzungen und sind nicht derselbe Preview-Dienst. Siehe [Googles MCP-Einrichtung](https://developers.google.com/workspace/guides/configure-mcp-servers).

OAuth-Verifizierung und MCP-Zulassung sind getrennt. Externe Apps mit sensiblen oder eingeschränkten Berechtigungen benötigen gegebenenfalls eine Google-Prüfung; Ausnahmen gelten etwa für zulässige interne, persönliche und Testnutzung. Eingeschränkte Berechtigungen können außerdem eine Sicherheitsbewertung erfordern. Dies kann auch native Capabilities betreffen: Sie umgehen die Verifizierung nicht. Siehe [sensible Berechtigungen](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification) und [eingeschränkte Berechtigungen](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification). Prüfen Sie den tatsächlichen App-Status, statt jede Verbindung als prüfungspflichtig darzustellen.

Klären Sie bei Google-Fragen den Vorgang und den Kontoinhaber. Bevorzugen Sie eine vorhandene native Capability, wenn sie den Vorgang abdeckt; bieten Sie MCP für zusätzliche Werkzeuge, vorhandene Server oder auf Wunsch an. Prüfen Sie Agent-Bindungen und Kontozugriff vor einer Zusage. Fehlt Zugriff, verweisen Sie den Administrator zur Anbietereinrichtung oder den Nutzer zum Verbinden seines Kontos. Eine mitgelieferte Capability ist nicht automatisch für diesen Agenten aktiviert und verbunden.

### Offizielle Remote-Server von Google { #official-google-remote-servers }

Der Katalog enthält Googles gehostete Workspace-Server: Gmail, Calendar, Drive,
Docs, Sheets, Slides, Chat, People, Classroom und Universal Search. Diese
Developer-Preview-Dienste sind von der selbst gehosteten Workspace-Integration
getrennt. Treten Sie Googles Vorschauprogramm bei, aktivieren Sie die Produkt-API
und den MCP-Dienst und erstellen Sie einen Web-OAuth-Client für einen KI-Agenten.
Registrieren Sie die genaue Callback-Adresse aus dem Verbindungsdialog und geben
Sie dort Client-ID und Geheimnis ein. Chat benötigt zusätzlich eine konfigurierte
Chat-App, Classroom eine Testklasse und einen Testschüler.
Siehe [Googles Anleitung](https://developers.google.com/workspace/guides/configure-mcp-servers).

Verbindungen zu Googles gehosteten MCP-Servern öffnen vor der Anmeldung die erforderliche Client-Einrichtung mit Weiterleitungs-URL und einem Link zu Googles Anleitung. Client-ID und Secret sind erforderlich; AgenticOS versucht keine automatische Client-Registrierung bei Google. Lehnen andere Anbieter die Registrierung ab, erscheinen Hinweise zur Behebung statt einer allgemeinen Ablehnung.

Die Cloud-Einträge umfassen BigQuery, Cloud Storage, Cloud Run, Compute Engine,
GKE, Firestore, Cloud SQL, Spanner, Logging, Monitoring und weitere Dienste.
Aktivieren Sie deren APIs und gewähren Sie MCP Tool User sowie die erforderlichen
produktspezifischen IAM-Rollen. Verfügbarkeit, Kosten und regionale Einschränkungen
stehen in der verlinkten Anleitung. Secure Source Manager verwendet standardmäßig
Code-Review in US Central, Gemini Enterprise Agent Platform das generate-Toolset.
Für andere dokumentierte Regionen oder Toolsets ändern Sie den Endpunkt.
[Googles Verzeichnis](https://docs.cloud.google.com/mcp/supported-products) enthält
auch Dienste, deren Endpunkte oder Authentifizierung hier noch nicht angeboten werden.

Google OAuth fordert Offline-Zugriff und erneute Zustimmung an, um ein
Refresh-Token zu erhalten. Verbinden Sie bestehende Google-Konten ohne solches
Token erneut. Öffentlicher Handshake und Werkzeuglisten bedeuten keinen anonymen
Zugriff auf Kontodaten: Der Katalog-Audit prüft auch OAuth-Metadaten. Die Einträge
erscheinen auf bestehenden Installationen nach Aktualisierung und Neustart.
Konten werden ausdrücklich verbunden; gespeicherte Verbindungsadressen und
Zugangsdaten bleiben erhalten.

| Server | Offizieller Endpunkt |
| --- | --- |
| Gmail | `https://gmailmcp.googleapis.com/mcp/v1` |
| Google Calendar | `https://calendarmcp.googleapis.com/mcp/v1` |
| Google Chat | `https://chatmcp.googleapis.com/mcp/v1` |
| Google Classroom | `https://classroommcp.googleapis.com/mcp/v1` |
| Google Docs | `https://docsmcp.googleapis.com/mcp/v1` |
| Google Drive | `https://drivemcp.googleapis.com/mcp/v1` |
| Google People API | `https://people.googleapis.com/mcp/v1` |
| Google Sheets | `https://sheetsmcp.googleapis.com/mcp/v1` |
| Google Slides | `https://slidesmcp.googleapis.com/mcp/v1` |
| Google Workspace Universal Search | `https://workspacemcp.googleapis.com/mcp/v1` |
| Google API keys | `https://apikeys.googleapis.com/mcp` |
| Google Agent Registry | `https://agentregistry.googleapis.com/mcp` |
| Google Agent Search | `https://discoveryengine.googleapis.com/mcp` |
| Google AlloyDB for PostgreSQL | `https://alloydb.googleapis.com/mcp` |
| Google Android Management API | `https://androidmanagement.googleapis.com/mcp` |
| Google Apigee API hub | `https://apihub.googleapis.com/mcp` |
| Google App Lifecycle Manager | `https://saasservicemgmt.googleapis.com/mcp` |
| Google App Topology | `https://apptopology.googleapis.com/mcp` |
| Google Audit Manager | `https://auditmanager.googleapis.com/mcp` |
| Google Backup and DR Service | `https://backupdr.googleapis.com/mcp` |
| Google BigQuery Data Transfer Service | `https://bigquerydatatransfer.googleapis.com/mcp` |
| Google BigQuery Migration Service | `https://bigquerymigration.googleapis.com/mcp` |
| Google Bigtable | `https://bigtableadmin.googleapis.com/mcp` |
| Google Capacity Planner | `https://capacityplanner.googleapis.com/mcp` |
| Google Cloud Asset Inventory | `https://cloudasset.googleapis.com/mcp` |
| Google Cloud CLI | `https://cloudcli.googleapis.com/mcp` |
| Google Cloud Location Finder | `https://cloudlocationfinder.googleapis.com/mcp` |
| Google Cloud Logging | `https://logging.googleapis.com/mcp` |
| Google Cloud Monitoring | `https://monitoring.googleapis.com/mcp` |
| Google Cloud NetApp Volumes | `https://netapp.googleapis.com/mcp` |
| Google Cloud Quotas | `https://cloudquotas.googleapis.com/mcp` |
| Google Cloud Run | `https://run.googleapis.com/mcp` |
| Google Cloud SQL | `https://sqladmin.googleapis.com/mcp` |
| Google Cloud Storage | `https://storage.googleapis.com/storage/mcp` |
| Google Cloud Support API | `https://cloudsupport.googleapis.com/mcp` |
| Google Cloud Trace | `https://cloudtrace.googleapis.com/mcp` |
| Google Compute Engine | `https://compute.googleapis.com/mcp` |
| Google Database Center | `https://databasecenter.googleapis.com/mcp` |
| Google Database Migration Service | `https://datamigration.googleapis.com/mcp` |
| Google Dataform | `https://dataform.googleapis.com/mcp` |
| Google Datastream | `https://datastream.googleapis.com/mcp` |
| Google Developer Connect | `https://developerconnect.googleapis.com/mcp` |
| Google Developer Knowledge API | `https://developerknowledge.googleapis.com/mcp` |
| Google Error Reporting | `https://clouderrorreporting.googleapis.com/mcp` |
| Google Filestore | `https://file.googleapis.com/mcp` |
| Google Firebase SQL Connect | `https://firebasedataconnect.googleapis.com/mcp` |
| Google Firestore | `https://firestore.googleapis.com/mcp` |
| Google GKE | `https://container.googleapis.com/mcp` |
| Google Gemini Cloud Assist | `https://geminicloudassist.googleapis.com/mcp` |
| Google Gemini Enterprise Agent Platform | `https://aiplatform.googleapis.com/mcp/generate` |
| Google Home Developer | `https://homedevelopers.googleapis.com/mcp` |
| Google Identity and Access Management | `https://iam.googleapis.com/mcp` |
| Google Knowledge Catalog | `https://dataplex.googleapis.com/mcp` |
| Google Managed Service for Apache Kafka | `https://managedkafka.googleapis.com/mcp` |
| Google Managed Service for Apache Spark | `https://dataproc.googleapis.com/mcp` |
| Google Maps Grounding Lite | `https://mapstools.googleapis.com/mcp` |
| Google Memorystore | `https://redis.googleapis.com/mcp` |
| Google Network Intelligence Center | `https://networkmanagement.googleapis.com/mcp` |
| Google Oracle Database@Google Cloud | `https://oracledatabase.googleapis.com/mcp` |
| Google Organization Policy Service | `https://orgpolicy.googleapis.com/mcp` |
| Google Pay and Wallet | `https://paydeveloper.googleapis.com/mcp` |
| Google Personalized Service Health | `https://servicehealth.googleapis.com/mcp` |
| Google Policy Assist | `https://policyassist.googleapis.com/mcp` |
| Google Policy Troubleshooter | `https://policytroubleshooter.googleapis.com/mcp` |
| Google Pub/Sub | `https://pubsub.googleapis.com/mcp` |
| Google Recommender | `https://recommender.googleapis.com/mcp` |
| Google Resource Manager | `https://cloudresourcemanager.googleapis.com/mcp` |
| Google Secure Source Manager | `https://securesourcemanager.us-central1.rep.googleapis.com/mcp/code_review` |
| Google Security Command Center Management | `https://securitycentermanagement.googleapis.com/mcp/manage-services` |
| Google Service Metadata API | `https://cloud.googleapis.com/mcp` |
| Google Spanner | `https://spanner.googleapis.com/mcp` |
| Google Stitch | `https://stitch.googleapis.com/mcp` |
| Google Unified Maintenance | `https://maintenance.googleapis.com/mcp` |

Katalogdienste verwenden mitgelieferte Markenlogos, einschließlich eigener Workspace-App-Symbole. Registereinträge ohne Logo erhalten ein Dienst- oder Kategoriesymbol, etwa einen Kalender für CalendarMCP. Private, nicht klassifizierte Verbindungen behalten ein Monogramm. Die Darstellung ruft keine Favicons von Drittanbietern ab.

**Google Workspace (self-hosted)** ist
[`taylorwilsdon/google_workspace_mcp`](https://github.com/taylorwilsdon/google_workspace_mcp),
betrieben mit `--transport streamable-http` und `MCP_ENABLE_OAUTH21=true` und Ihrem
eigenen Google-OAuth-Client. Er durchsucht und liest Gmail, legt Entwürfe an und
sendet Mail in einem Thread und arbeitet mit Calendar, Drive und Sheets. Geben Sie
seine Adresse mit der Endung `/mcp` ein; jede Connection meldet sich als ein
Google-Konto an. [E-Mails mit einem freigegebenen Entwurf
beantworten](howto/answer-mail-with-approved-draft.md) zeigt, wie er aus einem
Workflow Mails beantwortet.

Outlook ist auch über MCP-Dienste von Drittanbietern verfügbar. Die mitgelieferte
Registry enthält Mintive-Einträge (formerly MintMCP) für E-Mail und Kalender:

| Registry-Eintrag | Server-URL |
| --- | --- |
| `com.mintmcp/outlook-email` | `https://outlook-email.mintmcp.com/mcp` |
| `com.mintmcp/outlook-calendar` | `https://outlook-calendar.mintmcp.com/mcp` |

Suchen Sie den Eintrag im MCP-Katalog oder fügen Sie seine URL als eigenen Server
hinzu. Folgen Sie der [Anleitung des Anbieters](https://mintive.com/servers),
richten Sie Konto und Autorisierung ein, testen Sie die Verbindung und wählen Sie
die Werkzeuge des Agenten. Verfügbarkeit, Berechtigungen und etwaige Gebühren
hängen vom Anbieter ab. Ein Registry-Eintrag ist kein durchgängiger Integrationstest
mit AgenticOS. Prüfen Sie vor dem Aktivieren schreibender Werkzeuge die unten
beschriebenen Freigabemodi.

## AgenticOS als MCP-Server { #agenticos-as-an-mcp-server }

Alles oben ist die Plattform, die andere Server aufruft. Sie ist aber auch selbst
einer: **`/mcp`** auf dem Host der API spricht MCP über streamable HTTP, sodass
Claude Code, Claude Desktop oder jeder MCP-Client die Organisation bedienen kann —
Agents auflisten und anlegen, ausführen, Runs und ihre Kosten lesen, Wissensbasen
befüllen und durchsuchen, Mitglieder einladen.

Der Server baut auf [FastMCP](https://gofastmcp.com) auf: Es bedient das Protokoll
und die OAuth-2.1-Endpunkte, und AgenticOS liefert die Tools und jede
Entscheidung hinter einer Anmeldung.

Der Client meldet sich über den Browser an: Er registriert sich, öffnet die
Zustimmungsseite der Konsole, auf der Sie die Organisation und seine Befugnisse
wählen, und erhält ein Token, das eine Stunde gilt und sich selbst erneuert. Es
wird nirgends ein Schlüssel eingefügt.

Die Registrierung braucht keine Anmeldedaten, daher ist sie wie die Anmeldung pro
Adresse begrenzt, und ein Client, mit dem niemand die Anmeldung abgeschlossen hat,
wird nach einem Tag vergessen.

In der Konsole zeigt **Einstellungen → MCP-Clients** die URL dieses Servers und den genauen Befehl oder die Konfiguration für Claude Code, Codex, Claude Desktop, Cursor und VS Code, für beide Arten der Anmeldung.

```bash
claude mcp add --transport http agenticos https://<your-deployment>/mcp
```

Oder verbinden Sie sich mit einem
[API-Schlüssel der Organisation](api.md#organization-api-keys), für einen Client,
der keinen Browser öffnen kann:

```bash
claude mcp add --transport http agenticos https://<your-deployment>/mcp \
  --header "Authorization: Bearer $AGENTICOS_KEY"
```

Die Verbindung handelt als das Mitglied, das den Schlüssel ausgestellt hat,
innerhalb der Berechtigungen des Schlüssels. Jedes Tool ist ein Aufruf der
[öffentlichen API](api.md) mit diesem Schlüssel und wird daher genau so abgelehnt,
begrenzt und auditiert wie dieselbe Anfrage über HTTP; eine Ablehnung kommt als
Tool-Fehler zurück, der die fehlende Berechtigung nennt.

Für das Genehmigen persönlicher Routinen und Watches ist der ausdrückliche Scope `personal:consent` nötig, ausgewählt unter **Benutzerdefiniert** (Custom) beim Ausstellen eines Schlüssels oder Autorisieren eines MCP-Clients. Er ist in keiner Voreinstellung enthalten, auch nicht in **Full access**. Die Bestätigung erlaubt dem Zugang, dauerhafte Routinen und Watches mit Ihren persönlichen Verbindungen und Daten zu genehmigen; die üblichen Scopes `agents:run` und `runs:view` erlauben das nicht. Bestehende Schlüssel und MCP-Autorisierungen erhalten diese persönliche Zustimmung nicht automatisch.

Verbindungsprüfungen aktualisieren erkannte Tools und den Status. Deshalb wartet `test_my_connection` bei jedem Aufruf auf eine neue Bestätigung.

| Tool | Braucht |
| --- | --- |
| `whoami` | — |
| `list_agents`, `get_agent`, `list_capabilities`, `get_capability`, `list_models`, `search_mcp_servers` | `agents:view` |
| `create_agent_draft` | `agents:create` |
| `update_agent_draft`, `test_agent_draft` | `agents:edit` |
| `list_sandbox_connections`, `list_sandbox_runtimes`, `get_sandbox_policy` | `connections:view` |
| `list_org_connections` | `mcp:manage` |
| `list_mcp_connection_tools`, `get_mcp_connection_tool` | `mcp:manage` (Organisation); eigene persönliche Verbindungen (Schlüssel: `agents:run` und `personal:consent` oder Ihr eigener privater Chat) |
| `publish_agent` | `agents:publish` auf diesem Agent |
| `discard_agent_draft` | `agents:edit`, für Ihren eigenen, nie veröffentlichten Entwurf |
| `run_agent` | `agents:run` |
| `list_routines` | `agents:view` |
| `create_routine`, `run_routine_now` | `agents:run` auf dem Agent; im eigenen Lauf eines Agents darf `create_routine` `agent_id` weglassen und meint dann diesen Agent |
| `update_routine`, `delete_routine` | wer die Routine angelegt hat, oder `agents:edit` auf ihrem Agent |
| `list_runs`, `get_run`, `read_run_transcript`, `read_run_tool_call`, `read_conversation`, `read_conversation_tool_call`, `list_conversations`, `get_spend` | `runs:view` |
| `report_run_outcome` | `runs:view`, `agents:run`; läuft nur in einem Gespräch mit der Person, für die der Agent läuft, ohne Rückfrage und fragt überall sonst bei jedem Aufruf nach, auch in einem Projekt- oder geteilten Chat, da eine Bewertung zum Beleg für Evaluierungen wird |
| `create_conversation` | `agents:run` |
| `update_proactivity_settings` | `org:settings`, `budgets:manage` |
| `list_knowledge_bases`, `search_knowledge` | `collections:view` |
| `list_embedding_models` | — |
| `create_knowledge_base` | `collections:create` Für eine private Wissensbasis oder einen privaten Agenten übergib `visibility="private"` an `create_knowledge_base` oder `create_agent_draft`. Standardmäßig sind beide für die Organisation sichtbar. |
| `import_project_files_into_knowledge_base` | Lesezugriff auf das Projekt und Schreibzugriff auf die Wissensdatenbank. Bis zu 25 Pfade pro Aufruf. Prüfe `get_knowledge_ingestion` und den Status jedes Dokuments auf Fehler. |
| `inspect_project_csv`, `import_project_csv_batch` | Verwende im privaten Chat `inspect_project_csv` und im Projektchat das Projects-Tool `inspect_current_project_csv`. Prüfe Kopfzeile und Prüfsumme, ordne Spalten zu und erstelle mit Schreibzugriff bis zu 200 Datensätze pro Aufruf. Das Modell erhält Anzahlen und abgelehnte Zeilennummern. Wiederhole, bis `next_offset` null ist. Die Prüfung erkennt das Semikolon als Trennzeichen. Soll eine Pflichtspalte auch als Datensatzschlüssel dienen, ordnen Sie ihre ID zu und setzen Sie `external_id_from` auf dieselbe ID. |
| `add_document` | `collections:edit` |
| `list_skills` | `skills:view` |
| `create_skill` | `skills:create` |
| `get_skill`, `list_skill_versions`, `get_skill_version` | `skills:view`; Agents, die der Aufrufer nicht sieht, werden nur gezählt |
| `update_skill`, `add_skill_resource` | `skills:edit` |
| `list_skill_improvements`, `get_skill_improvement` | `skills:view` und `runs:view` |
| `estimate_skill_improvement`, `start_skill_improvement`, `estimate_next_skill_improvement_step`, `run_next_skill_improvement_step`, `retry_skill_improvement_step`, `accept_skill_improvement`, `end_skill_improvement` | Bearbeitungszugriff auf den Skill und `runs:view`; das Festsetzen der schlechteren Agents zusätzlich `agents:publish` auf jedem |
| `change_skill_version` | Bearbeitungszugriff auf den Agent; live gehen zusätzlich `agents:publish` |
| `list_skills_behind_main` | `skills:view` |
| `estimate_skill_update_check`, `start_skill_update_check`, `estimate_skill_catch_up`, `start_skill_catch_up` | Bearbeitungszugriff auf den Skill und `runs:view`; eine Aktualisierungsprüfung zusätzlich Zugriff auf den Agent |
| `return_skill_fork_to_main` | Bearbeitungszugriff auf jeden Agent; live gehen zusätzlich `agents:publish` |
| `list_context_files`, `get_context_file` | `context:view` |
| `create_context_file` | `context:create` |
| `update_context_file` | `context:edit` |
| `list_projects` | `projects:view` |
| `get_project` | Zugriff auf das Projekt |
| `create_project` | `projects:create` |
| `list_members` | `members:view` |
| `invite_member` | `members:manage` und `roles:manage` |
| `list_pending_approvals` | — (die eigenen Plattformaufrufe); die Warteschlange der Organisation mit `approvals:decide`. Nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `propose_plan` | — (zeigt einen Plan und ändert nichts; fragt immer, und seine Freigabe deckt die im Plan genannten Aufrufe ab, siehe [Governance](governance.md#plan-approval)) |
| `decide_approval` | `approvals:decide`, über eine Verbindung, die als Person angemeldet ist; nie im eigenen Lauf eines Agenten |
| `create_virtual_table_view`, `update_virtual_table_view`, `delete_virtual_table_view` | `tables:edit` auf der Tabelle; für die Ansicht eines anderen Mitglieds zusätzlich `tables:edit` für alle Tabellen |
| `set_default_virtual_table_view`, `archive_virtual_table`, `restore_virtual_table`, `import_virtual_table_records` | `tables:edit` auf der Tabelle |
| `estimate_column_fill`, `get_column_fill`, `list_cells_to_review` | `tables:view` auf der Tabelle; eine Schätzung braucht Bearbeitungsrechte an der Tabelle der Spalte. `get_column_fill` nennt, wer das Füllen gestartet hat, was es gekostet hat und warum es angehalten wurde, und wird daher nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `start_column_fill` | Bearbeitungsrechte an der Tabelle und `agents:run` auf dem Agenten der Spalte; fragt immer, und kein freigegebener Plan deckt es ab, da jede Zelle ein bezahlter Agentenlauf ist |
| `stop_column_fill`, `keep_filled_cell` | Bearbeitungsrechte an der Tabelle |
| `list_record_revisions` | `tables:view` auf der Tabelle. Nennt, wer einen Datensatz worauf geändert hat, und wird daher nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `restore_record_revision` | Bearbeitungsrechte an der Tabelle und die gelesene Revision; fragt immer |
| `preview_column_type_change` | Bearbeitungsrechte an den Spalten der Tabelle; ändert nichts, und sein `losses` geht mit `update_virtual_table_schema` zurück, um zu leeren, was sich nicht umwandeln lässt |
| `import_project_file_into_table`, `get_table_import`, `stop_table_import` | Zugriff auf die Projektdatei und `tables:edit` auf der Tabelle; der Import fragt immer und läuft im Hintergrund. `get_table_import` zitiert die Zeilen, die die Datei abgelehnt hat, und wird daher nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `get_sprint`, `read_calendar_view`, `read_timeline_view` | `tables:view` auf der Tabelle; jede Ebene und jede Verknüpfung mit den eigenen Rechten des Aufrufers gelesen. Die Ebenen eines Kalenders enthalten die eigenen Aufgaben und Agentenläufe des Aufrufers, daher wird `read_calendar_view` nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `complete_sprint` | Bearbeitungsrechte an der Tabelle; fragt immer, und jeder Datensatz wird gegen die gelesene Revision verschoben |
| `list_record_comments`, `comment_on_record` | `tables:view` auf der Tabelle; Erwähnungen in einem Kommentar benachrichtigen nur Personen, die sie öffnen können. `list_record_comments` wird nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `delete_task` | Bearbeitungsrecht am Board der Aufgabe |
| `repeat_task` | Zugriff auf die Aufgabe und `agents:run` auf dem Agenten, dessen Routine jede Kopie anlegt; fragt immer. Die Routine nennt die Aufgabe nur über ihre ID und ruft `copy_task` auf, sodass der Text der Aufgabe nie ihr Prompt wird. Jedes Vorkommen legt eine Kopie an, auch ein stündliches, und ein wiederholtes Vorkommen findet die Kopie, die es angelegt hat |
| `copy_task` | Bearbeitungszugriff auf das Board der Aufgabe; der Server kopiert die Aufgabe und gibt nur die ID der Kopie zurück; fragt, wenn die Kopie einem Agenten Arbeit übergibt |
| `list_project_files`, `read_project_file` | Zugriff auf das Projekt. Nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `list_project_resources` | Zugriff auf das Projekt. Nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread, da nicht alle Leser dieselben verknüpften Ressourcen sehen. |
| `update_project`, `write_project_file`, `link_project_resources`, `unlink_project_resource` | Bearbeitungsrecht am Projekt |
| `get_sharing`, `share_resource`, `unshare_resource`, `set_resource_visibility` | das Recht, die Ressource zu teilen; nie ein Secret, eine MCP-Verbindung oder eine Ereignisquelle. `get_sharing` nennt, wer Zugriff hat, und wird daher nicht in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread angeboten. |
| `list_apps`, `get_app`, `list_app_versions` | Zugriff auf die App. `list_apps` und `get_app` antworten mit dem öffentlichen Link einer App und `list_app_versions` mit ihren Ausführungen und Einwilligungen; keines davon wird daher angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `archive_app`, `restore_app` | Bearbeitungsrecht an der App. Die Antwort lässt den öffentlichen Link weg. |
| `archive_agent`, `restore_agent`, `set_agent_budget` | `agents:edit` auf dem Agenten |
| `archive_workflow`, `restore_workflow` | `workflows:edit` auf dem Workflow |
| `remove_knowledge_document`, `remove_knowledge_source` | Bearbeitungsrecht an der Wissensdatenbank |
| `list_groups` | `members:view` |
| `create_group` | `members:manage` |
| `add_group_member`, `remove_group_member` | `members:manage` oder die Leitung dieser Gruppe |
| `change_member_role` | `roles:manage`; nie zum Owner |
| `start_mcp_connection` | `agents:view`; die Anmeldung geschieht in der eigenen Konsolensitzung der Person |
| `list_chat_apps` | `channels:manage`. Nicht angeboten in einem Gruppenchat, einem Projektchat, einem geteilten Chat oder einem Datensatz-Thread. |
| `list_my_chat_accounts`, `get_my_agenda` | — (die eigenen Daten des Aufrufers; nicht angeboten in einem Gruppenchat, einem Projektchat oder einem geteilten Chat, auch nicht einem mit einem API-Schlüssel gestarteten Lauf oder für den Besucher eines veröffentlichten Chats, wo keine Person zuhört) |
| `list_my_connections`, `test_my_connection`, `set_my_language`, `set_my_profile` | — (die eigenen des Aufrufers; ein Schlüssel braucht `agents:run` für `test_my_connection`) |
| `list_improvements`, `get_improvement` | `runs:view` und Lesezugriff auf den Agenten |
| `estimate_improvement`, `start_improvement`, `use_attempt`, `accept_improvement`, `estimate_next_improvement_step`, `run_next_improvement_step`, `estimate_improve_again`, `improve_again`, `end_improvement` | Bearbeitungszugriff auf den Agenten und `runs:view`; Starten zusätzlich `datasets:run`, Veröffentlichen `agents:publish` |
| `list_datasets` | `datasets:view` |
| `get_eval_run` | `runs:view` |
| `estimate_knowledge_draft`, `draft_knowledge_topic` | `runs:view` und Bearbeitungszugriff auf die Wissensdatenbank des Themas |
| `list_watches`, `delete_watch` | eigene Beobachtungen des Aufrufers |
| `create_watch`, `update_watch`, `archive_watch` | die Person selbst - angemeldet, über einen von ihr ausgestellten Schlüssel oder ein MCP-Token oder in ihrem privaten Chat; `agents:run` bei der Agentenwahl |
| `list_housekeeping_suggestions` | — (listet nur, womit der Aufrufer etwas tun darf; Beträge brauchen `runs:view` oder `budgets:manage`) |
| `archive_agent` | `agents:edit` auf diesem Agent |
| `archive_routine` | wer die Routine angelegt hat, oder `agents:edit` auf ihrem Agent |
| `archive_knowledge_base`, `update_knowledge_source` | Schreibzugriff auf diese Wissensdatenbank |
| `archive_skill` | `skills:edit` auf diesem Skill |
| `archive_skill_fork` | `skills:edit` auf dem Skill des Forks |
| `deactivate_channel_bot` | `channels:manage` |
| `archive_workflow` | `workflows:edit` auf diesem Workflow |
| `archive_mcp_connection` | `mcp:manage` (Organisation); eigene persönliche Verbindungen (Schlüssel: `agents:run` und `personal:consent` oder Ihr eigener privater Chat) |
| `keep_resource` | der Zugriff, der den Vorschlag zur Ressource zeigt |

Das Plattform-Tool `read_conversation` lässt durch Guardrails abgelehnte Züge
und zitierte Antwortauszüge aus. `list_conversations` lässt Unterhaltungen mit
abgelehnten Zügen aus, damit ein erzeugter Titel deren Text keinem Modell
wiedergibt. Die Konsole behält das vollständige Transkript für berechtigte Leser.

Die Verbessern- und Eval-Werkzeuge rufen Routen auf, die noch nicht zur
öffentlichen API gehören: Sie antworten dem Architekten in der App und einem per
OAuth angemeldeten MCP-Client und lehnen einen API-Schlüssel der Organisation ab
wie eine Konsolenroute. Es sind die eigenen Aktionen des
[Verbessern-Assistenten](authoring.md#the-improve-wizard), daher gelten seine
Prüfungen, und der Architekt nutzt die ändernden nur auf Bitte. Auch ein
MCP-Client kann Sitzungen starten, übernehmen, veröffentlichen und beenden; dort
tritt die eigene Freigabeabfrage des Clients an die Stelle der Karte des Architekten.

Die Aufräum-Tools arbeiten mit den Vorschlägen des
[Aufräumens](governance.md#housekeeping). `list_housekeeping_suggestions` liest
sie; die Archiv-Tools, `deactivate_channel_bot`, `update_knowledge_source` und
`keep_resource` fragen bei
jedem Aufruf nach Freigabe, auch mit stehender Zustimmung, ebenso
`update_routine`, `update_watch` und `update_eval_suite`, die eine Routine, eine
Beobachtung oder eine Eval-Suite pausieren. Kein Aufräum-Tool löscht: ein
Vorschlag zum Löschen wird in der Konsole umgesetzt. Wie die Verbessern-Tools
antworten die Routen für Vorschläge, Behalten, das Ausschalten von Kanal-Bots
und das Archivieren von MCP-Servern dem Architekten in der App und einem per OAuth angemeldeten
MCP-Client, nicht einem API-Schlüssel der Organisation.

Die Suche mit `list_projects` liefert nur Projekt-IDs und Namen.
`get_project` liest die Anweisungen und Konfiguration eines ausgewählten Projekts.
Dieser Lesezugriff läuft unter `writes` ohne Freigabe; die bestehenden
Zugriffsrechte des Aufrufers auf das Projekt gelten weiterhin.

Ein Agent lässt sich hier von Anfang bis Ende bauen: entwerfen, bearbeiten, mit
`test_agent_draft` als unveröffentlichter Entwurf ausprobieren - ein Test-Run,
budgetiert und aufgezeichnet, mit Begründung abgelehnt, wenn der Entwurf nicht
veröffentlicht werden könnte - und mit `publish_agent` veröffentlichen, das
dieselben Prüfungen ausführt wie der Button **Veröffentlichen** (Publish) der Konsole. Der
`cron_expression` einer Routine gilt in UTC. `set_my_language` stellt die Sprache
der Konsole für den Aufrufer um (`en`, `pl` oder `de`), auf jedem Gerät, auf dem
er sich anmeldet, und `set_my_profile` speichert seine Rolle und woran er
arbeitet, was von da an jeder Agent erfährt. `create_skill` speichert ein
Vorgehen, das funktioniert hat, als [Skill](skills.md) - für „mach daraus einen
Skill“.

Bewusst fehlt: Zugangsdaten anfassen und einen Agenten, eine Tabelle oder ein
Projekt löschen. Löschen lassen sich ein Agent-Entwurf, den der Aufrufer selbst
angelegt und nie veröffentlicht hat - das Rückgängigmachen eines versehentlichen
Entwurfs -, eine Routine, eine gespeicherte Ansicht, eine Aufgabe sowie ein
Dokument oder eine Quelle einer Wissensdatenbank; Agenten, Workflows, Tabellen und
Apps werden stattdessen archiviert und wiederhergestellt.
Verbundene Anwendungen stehen unter **Einstellungen → MCP-Clients**, wo das
Trennen ihren Zugriff samt jedem Token beendet. Aufrufe, die etwas ändern,
warten auf eine Freigabe, wie [oben](#which-calls-wait-for-a-person) beschrieben.

Die Entwurfswerkzeuge akzeptieren konfigurierte Fähigkeitenbindungen und reine IDs.
Zum Beispiel gibt `capabilities: [{id: sandbox, config: {backend: service,
include_execute: true}}]` einem Programmieragenten eine Shell auf dem Standardhost
der Organisation. `list_capabilities` liefert das jeweilige `config_schema`;
`list_sandbox_connections`, `list_sandbox_runtimes` und `get_sandbox_policy`
zeigen verfügbare Hosts, Laufzeitaliasse und Hostlimits vor der Konfiguration.
Eine reine Datei-Sandbox (`state`) führt keine Befehle aus.

`update_agent_draft.add_capabilities` ergänzt oder aktualisiert Bindungen:
ausgelassene Felder behalten ihren Wert, ein angegebenes `config` ersetzt die
gesamte Konfiguration. Lesen Sie zuerst den Entwurf, um benötigte Einstellungen
zu erhalten. Beide Werkzeuge akzeptieren `mcp_servers`: Organisationsverbindungs-IDs
aus `list_org_connections` oder persönliche Katalogschlüssel aus
`search_mcp_servers`. Persönliche Verbindungs-IDs gehören nie in eine gemeinsame
Spezifikation. Die MCP-Bindungsliste wird vollständig ersetzt; `[]` trennt alle.
Beim Erstellen sind auch `skill_ids` und `collection_ids` möglich. Tests und
Veröffentlichung behalten dieselben Validierungs- und Freigaberegeln.

### Ihn einem Agent geben { #giving-it-to-an-agent }

Derselbe Server ist auch eine MCP-Bindung, die jeder Agent haben kann, sodass ein
Agent „was ist gestern fehlgeschlagen“ oder „welche Agents nutzen diese
Wissensbasis“ aus den eigenen Daten der Plattform beantwortet. Im Builder ist er
die erste Karte unter **MCP-Server**, benannt nach dieser Installation; sie
einzuschalten bindet ihn als `mcp_servers: [{account: platform, approval: writes}]`.

- **Er handelt als die Person, für die der Agent läuft.** Ein Run erzeugt einen
  kurzlebigen Schlüssel mit den Berechtigungen dieser Person, sodass der Agent
  eines Viewers liest, was der Viewer lesen darf, und nichts anlegt. Nichts Neues
  wird gewährt, und wo niemand hinter dem Run steht - ein öffentliches Widget, ein
  Zeitplan im Namen von niemandem - fehlt die Bindung.
- **Änderungen verwenden vertrauenswürdige Plattformvorgaben.** Entwürfe und normale
  Datensätze benötigen keine Bestätigung; folgenreiche Aktionen und mögliche neue
  Agentenarbeit an Aufgaben fragen nach. `set_my_language` und `set_my_preferences`
  bleiben ohne Freigabe. Autoren können für standardmäßig freie Operationen eine
  Bestätigung verlangen. Siehe [die Freigaberegeln](#which-calls-wait-for-a-person).

- **Die Werkzeuge lassen sich einschränken** in den Einstellungen der Karte, die
  sie danach gruppieren, woran sie arbeiten - Tabellen, Aufgaben, Workflows,
  Agenten, Wissensdatenbanken, Skills, Projekte, Automatisierungen, Apps, Runs,
  Verbindungen und das Konto - und jedes ändernde Werkzeug mit einem Symbol
  markieren, das es beim Überfahren sagt.
- **Jedes Werkzeug läuft ohne Rückfrage oder fragt erst.** Die Einstellung einer
  Gruppe setzt alle ihre Werkzeuge, das Schild neben einem Werkzeug nur dieses.
  Die Spec speichert die eigene Einstellung eines Werkzeugs im `tool_approval` des
  Bindings, unter dem Namen des Werkzeugs; das Veröffentlichen lehnt einen Namen
  ab, den die Plattform nicht anbietet. Eine Änderung ohne Rückfrage zuzulassen
  betrifft nur dieses Werkzeug: Die Voreinstellung des Bindings bleibt `writes`,
  oder `all`, sobald jeder Lesezugriff fragt, sodass auch ein später von der
  Plattform hinzugefügter Lesezugriff fragt.
- **Manche Werkzeuge fragen immer.** `invite_member` und
  `update_proactivity_settings` ändern, wer in der Organisation Befugnisse hat,
  und laufen mit den Rechten der Person, für die der Agent läuft, nicht seines
  Autors - ein von einem Builder veröffentlichter Agent kann also im Run eines
  Owners keinen Admin ohne Rückfrage einladen. Ihr Schild lässt sich nicht
  ausschalten, und das Veröffentlichen lehnt `never` für beide ab. Jeder Aufruf
  akzeptiert **Alles freigeben** im Webchat. Eine gemerkte Einzelentscheidung reicht nicht aus.
- **Manche davon dürfen im Gespräch frei laufen.** Ein Werkzeug, das die Person
  sieht und rückgängig machen kann - ihre eigenen Routinen und Watches, Tests,
  Projektdateien, Importe, Synchronisierungen, eine Änderung an einem Skill oder
  einer Context-Datei, das Ausführen eines Agents oder Workflows - lässt sich auf
  frei laufen stellen, und das Veröffentlichen akzeptiert `never` dafür. Es läuft
  dann nur in einem Gespräch mit der Person, für die der Agent läuft, ohne
  Rückfrage: in ihrem eigenen Chat oder einer Direktnachricht. Eine Routine, ein
  Trigger, ein Workflow-Schritt, ein Gruppenchat, ein Projektchat, ein zum
  Bearbeiten geteilter Chat, ein API-Key und ein Delegierter fragen weiterhin
  jedes Mal. Das Löschen einer Routine läuft nur für die eigene
  Routine der Person ohne Rückfrage; die eines anderen fragt. Veröffentlichen,
  Teilen, Sichtbarkeit, Rollen, die Organisation, Evaluierungen und Verbesserung
  gehören nie dazu.

Die Vorlage **AgenticOS** bindet ihn genau so, mit diesen Werkzeugen auf frei
laufen gestellt, ebenso jeder von Grund auf
angelegte Agent, sodass ein Agent die Plattform sofort nachschlagen kann - und eine
Routine einrichtet oder die Sprache der Konsole umstellt, wenn man ihn darum bittet.

Im eigenen Lauf eines Agents liefert `whoami` zusätzlich `run_agent_id`, den Agent, zu
dem der Lauf gehört, und `create_routine` ohne `agent_id` plant genau diesen Agent.
Ein API-Schlüssel oder ein MCP-Client hat keinen solchen Agent und nennt ihn
ausdrücklich. Ein Delegat, der ihn weglässt, plant den Agent, für den seine
Zugangsdaten ausgestellt wurden, also den, der den Lauf gestartet hat.

### Desktop, Mobile und lokale Umgebungen { #desktop-mobile-and-local-environments }

Der MCP-Server erklärt dieselben Unterschiede wie Agentenläufe: Desktop kann einen genehmigten lokalen Ordner, Browser, ein Modell oder einen HTTP-MCP-Dienst für die Unterhaltung nutzen. Mobile bietet keine Desktop-Ausführung. Eine native Freigabe bleibt erforderlich; MCP wählt keinen Ordner und erteilt keinen Zugriff im Namen der Person.

`create_project` akzeptiert `backend` (`auto`, `state`, `service`) und optional `sandbox_connection_id` für die gemeinsame Serverumgebung. Der zurückgegebene Backend-Wert beschreibt keine persönliche Computerauswahl. Lokale Ordner bleiben von gemeinsamen Uploads getrennt; gemeinsame Chatantworten können dennoch lokale Inhalte offenlegen. Der Architect-Leitfaden enthält Desktop-, Mobile- und Sandbox-Seiten; jeder Lauf erhält nach der Validierung Informationen über die tatsächlich ausgewählten lokalen Ressourcen.

## Was MCP Ihnen nicht bringt { #what-mcp-does-not-get-you }

- **Eine Abdeckungsgarantie.** Katalogeinträge sind Metadaten. Die Tools gehören
  dem Anbieter, und sie können sich unter Ihnen von einem Zug zum nächsten ändern.
- **Freigaben, die wissen, was ein Tool tut.** Die Richtlinie `writes` vertraut
  darauf, dass der Server seine nur lesenden Tools markiert; ein so markiertes
  Tool, das etwas ändert, läuft ungefragt. Nutzen Sie `all` für einen Server, den
  Sie nicht kontrollieren, und schränken Sie `allowed_tools` ein. Siehe
  [welche Aufrufe warten](#which-calls-wait-for-a-person).
- **Kostenzuordnung.** Was ein Server auf seiner eigenen Seite tut, steht nicht im
  [Budget](governance.md#budgets) dieser Plattform. Nur die Modell-Token stehen
  darin.

## Zusammenfassung { #recap }

- Ein MCP-Server ist **eine URL, die jemand eingefügt hat**, und seine Tools
  erscheinen ohne ein Deploy.
- **Persönliche** Connections erreichen den Assistenten eines Mitglieds; nur
  **Organisations-Connections** dürfen von einem veröffentlichten Spec benannt
  werden.
- Jede Adresse in einem OAuth-Flow wird **geprüft und gepinnt**, auch die, die der
  entfernte Server gewählt hat.
- Ein Token folgt nie einer verschobenen URL, eine deaktivierte Connection gibt
  keines heraus, und eine zu löschen meldet ab, was sie angemeldet hat.
- Ein nicht erreichbarer Server wird **übersprungen**, nicht ausgelöst — der Zug
  antwortet ohne diese Tools.

Jede geplante Prüfung umfasst höchstens 64 aktive Organisationsserver, beginnend mit der ältesten Prüfung, und führt höchstens acht Verbindungsprüfungen gleichzeitig aus. Auch unbrauchbare Zugangsdaten aktualisieren den Prüfzeitpunkt, ohne einen Ausfall zu melden. Größere Installationen prüfen dadurch alle Server über mehrere Durchläufe.

Die OAuth-Erneuerung besitzt eine eigene kurze Transaktion: Sie sperrt und prüft das Konto erneut, rotiert die Zugangsdaten und bestätigt den Commit vor der Token-Rückgabe. Ein Abbruch wartet auf diesen Abschluss; ein späteres Run-Rollback macht ihn nicht rückgängig. Scheitert die Speicherung nach der Rotation beim Anbieter, schlägt die Anfrage ausdrücklich fehl und eine erneute Autorisierung kann nötig sein. Mailbox-Polling verwendet eine separate Advisory-Sperre pro Konto; Cursor und eingereihte Jobs werden gemeinsam bestätigt, und eine fehlerhafte Antwort rollt nur die Arbeit dieser Mailbox zurück.

Die Warteschlange der Zustandsprüfung verwendet einen eigenen indizierten Zeitstempel. Weder die OAuth-Erneuerung noch das Mailbox-Polling verschieben die nächste Serverprüfung. Bestehende Server werden nach der Migration als noch nicht geprüft eingereiht.

## Workflows und Tabellen erstellen { #workflow-and-table-tools }

Der Plattform-MCP-Server bietet auch Werkzeuge für Workflows und Virtual Tables. Beginnen Sie mit `list_workflow_definitions`, `get_workflow_definition`, `list_workflow_nodes` und `get_workflow_node`. Erstellen und speichern Sie private Graphen mit `create_workflow_draft` und `update_workflow_draft` unter Beibehaltung von `expected_revision`. `test_workflow_draft` akzeptiert optional `entry_node_id`; prüfen Sie `get_workflow_execution` und `get_workflow_execution_steps`, bevor Sie Erfolg melden. Tests können echte APIs aufrufen und Daten schreiben. `publish_workflow` aktiviert konfigurierte Eingänge, erfordert die bestehenden Veröffentlichungsrechte und hält einmalige Signaturgeheimnisse vom Modell fern. Unbeaufsichtigte Veröffentlichung erfordert weiterhin eine menschliche Sitzung; ein API-Schlüssel darf deren Rechte nicht dauerhaft übernehmen.

Verwende vor `run_workflow` das Werkzeug `get_workflow_input_schema`, um den
veröffentlichten Eingabevertrag ohne Ausführung zu prüfen. Es nimmt `workflow_id`
und optional `version_id` an und liefert dieselben `input_schema`-Verträge pro
Eingang wie der [HTTP-Endpunkt zur Abfrage](api.md#running-a-workflow). Wähle die
gewünschte `entry_node_id` und sende passende `fields`. Verträge nach JSON Schema
Draft 2020-12, bisherige einfache Felder und untypisierte Eingaben verwenden dieses
gemeinsame Abfrageformat; beim Annehmen eines Runs wird gegen den Vertrag der
für den Run angenommenen Version geprüft.

Das MCP-Werkzeug liefert nur Manual/API-Eingänge, die sein `run_workflow`
starten kann. Verträge für Form und Called by a workflow bleiben über HTTP
für ihre jeweiligen Startwege verfügbar.

`get_workflow_input_schema` lehnt Antworten über 32 KiB kodiertem JSON ab,
einschließlich aller zurückgegebenen Eingänge. Es liefert nie einen Teilvertrag.
Prüfe größere Verträge über den HTTP-Endpunkt außerhalb des Modellkontexts.

Für operative Datensätze dienen `list_virtual_tables`, `get_virtual_table`, `create_virtual_table`, `update_virtual_table_schema`, `query_virtual_table`, `add_virtual_table_record` und `update_virtual_table_record`. Schema- und Datensatzänderungen behalten Revisionsprüfungen bei. Alle Werkzeuge nutzen Organisation, Rechte und Ressourcenzugriffe des Aufrufenden; normale Entwurfs- und Datensatzänderungen folgen den vertrauenswürdigen Vorgaben; Schemaänderungen, Ausführung und Veröffentlichung fragen immer. Die Architect-Skills workflow-builder und virtual-tables erklären Triggerauswahl, das Kapseln einer dokumentierten HTTP-API ohne passenden MCP-Katalogeintrag und das Anbinden veröffentlichter aufrufbarer Workflows als Agentenwerkzeuge. Zugangsdaten werden im Tresor eingerichtet, niemals in Graphen oder Modellausgaben.

Workflows und Tables nutzen den AgenticOS-MCP-Server als gemeinsame Werkzeugschnittstelle. Erlaube einem Agenten nur die benötigten Werkzeuge.

`run_workflow` startet einen veröffentlichten Workflow und gibt den angenommenen Lauf zurück; frage das Ergebnis über `get_workflow_execution` ab oder lass es: Standardmäßig erfährt der Aufrufer in seinen Benachrichtigungen, wenn er endet. Tabellen bieten `get_virtual_table_record`, `virtual_table_record_exists`, `upsert_virtual_table_record`, `delete_virtual_table_record` und `list_virtual_table_views`. Änderungen und Löschungen verwenden die gelesene Revision, normale Datensatzänderungen laufen standardmäßig frei; Löschungen fragen immer und Agentenarbeit behält ihre bedingte Freigabe. Gespeicherte Ansichten nutzen dieselbe authentifizierte öffentliche API und Tabellenzugriffsprüfung. Bestehende Workflows-Bindungen bleiben bearbeitbar. Die Tables-Capability entfällt: App-Freigaben wechseln zu `table_bindings`, und Tabellenoperationen benötigen eine ausdrücklich eingerichtete Plattform-MCP-Verbindung.

Erwartete API-Ablehnungen liefern ein explizites `error`-Objekt mit HTTP-Status, Code, Meldung und sicheren Felddetails. Dies bedeutet eine abgelehnte Operation, keinen erfolgreichen Schreibvorgang. Das Objekt bleibt im Chatverlauf sichtbar; unerwartete Serverfehler bleiben maskiert. `prepare_workflow_draft` bündelt Tabelle und Graph in einer Transaktion; `check_workflow_draft` prüft ohne Aktionen. Beim Aktualisieren eines unveränderten Architect werden auch workflow-builder und virtual-tables installiert und eingebunden. Bestehende Bindungen bleiben erhalten; offene Entwurfsänderungen werden nicht überschrieben.

Für bestehende angepasste Architects verwende `uv run agenticos cmd refresh-assistant --org <organization-id> --workflow-support`.

## Context und Skills erstellen { #context-and-skill-authoring }

Vor `update_skill` lesen Sie `get_skill`; ausgelassene Felder bleiben erhalten.
`add_skill_resource` speichert eine Textvorlage oder Referenz und führt kein Skript
aus. Entdecken Sie Context mit `list_context_files`, lesen Sie Inhalt und Modus
mit `get_context_file` und speichern Sie über `create_context_file` oder
`update_context_file`. `inject` liefert ständigen Prompt-Kontext, `link` Inhalt
bei Bedarf. Beide Agentenentwurfs-Tools akzeptieren `context_ids`; die Liste
ersetzt alle Context-Bindungen. Änderungen gebundener Dateien gelten beim
nächsten Lauf; neue Entwurfsbindungen müssen veröffentlicht werden. Berechtigungen
und Schreibfreigaben bleiben bestehen.

`update_skill`, `add_skill_resource` und
`update_context_file` ändern, was laufende Agenten beim nächsten Lauf lesen, also
braucht jeder Aufruf Ihre Freigabe, außer Sie wählen **Alles freigeben**. Ein neuer Skill oder eine neue Context-Datei wird standardmäßig angelegt.

### Herkunft und Berechtigung verbundener Konten { #connected-account-source-authority }

Ein über den OAuth-Client einer Organisation verbundenes Google-Konto funktioniert nur dort. Persönliche Nutzung setzt aktuelle Mitgliedschaft voraus. Rotation oder Entfernung des Clients macht die kopierte Freigabe bis zur erneuten Verbindung ungültig. Verbindungen, erneute Verbindungen und Trennungen von Organisationskonten werden protokolliert. Persönliche Exporte enthalten Kontometadaten, niemals Token oder Client-Geheimnisse.

Die Migration `0293_connected_account_sources.py` verlangt erneute Zustimmung für ältere persönliche Konten ohne überprüfbare Herkunft. Ein Downgrade entfernt persönliche Kontofreigaben, da ältere Versionen deren Herkunftsorganisation nicht durchsetzen können; gewöhnliche MCP-Verbindungen bleiben erhalten.

Mirage-Freigabepausen binden Kontoidentitäten und Geheimnisgenerationen. Änderungen während der Pause erfordern einen neuen Lauf mit Freigabe. Zugriffsprüfungen von Routinen binden dieselben Generationen, und Terminalschreibvorgänge und Befehle zählen für eine Routine als Änderungen: Sie fragen, außer ihre Prüfung lässt sie ohne Rückfrage laufen, auch wenn Schreibfreigaben des Mounts deaktiviert sind.

Das Entfernen eines Mitglieds widerruft dessen persönliche Freigaben über diese Organisation dauerhaft; eine erneute Einladung erfordert eine neue Zustimmung.


Integrierte Google-, Microsoft-, Slack- und IMAP-Verbindungen funktionieren auch hier. [Integrierte Integrationen](integrations.md) beschreibt Einrichtung, Kontowahl, Capabilities, Workflow-Operationen, Wissenssynchronisierung und dauerhafte Änderungscursor.

## Begrenzte Suche und Run-Analyse { #bounded-discovery }

Das Plattform-MCP liefert zunächst Zusammenfassungen statt aller Verträge. `list_org_connections` und `list_my_connections` unterstützen `q`, `limit` (1–50, Standard 20) und `skip`; folgen Sie `next_skip` bis null. Gespeicherte Tool-Schemas und Agentenlisten werden ausgelassen. `tool_count: null` bedeutet, dass kein Katalog gespeichert wurde; null Tools als Zahl bedeutet einen gespeicherten leeren Katalog. `allowed_tool_count: null` bedeutet keine Tool-Zulassungsliste. `list_my_connections(include_tools=true)` bleibt für kleine Antworten verfügbar, lehnt aber Antworten über 64 KiB ab.

`list_mcp_connection_tools(connection_id, account, q, limit, skip)` sucht Tools einer zugänglichen Verbindung. Es liefert Namen, begrenzte Beschreibungsauszüge, Zulassungsstatus und den expliziten `read_only_hint` des Servers. Null bedeutet keine Erklärung, keinen nachgewiesenen Schreibzugriff. `get_mcp_connection_tool` liefert einen vollständigen gespeicherten Vertrag einschließlich Eingabeschema. Ein null-Schema wurde nicht gespeichert und bedeutet nicht, dass keine Argumente existieren. Beide lesen den zuletzt gespeicherten Katalog ohne Tool-Ausführung oder Servertest; beachten Sie `last_checked_at` und `tools_cached`. Organisationszugriff erfordert `mcp:manage`, persönlicher Zugriff bleibt auf eigene Verbindungen beschränkt.

`list_capabilities(q, limit, skip)` liefert Zusammenfassungen. Lesen Sie vor der Konfiguration mit `get_capability(capability_id)` Schema, Standardwerte und Tool-Verträge. `list_skills` liefert standardmäßig 20 Einträge, reicht `q` an die API weiter und lässt Inhaltsauszüge aus. `get_skill` liest den Inhalt; `include_usage=true` ergänzt nutzende Agenten. Diese Suchantworten haben ein Budget von 64 KiB und lehnen Überschreitungen mit einem Hinweis auf engere Anfragen ab. Erforderliche Schemafelder werden nicht still abgeschnitten. Bestehende MCP-Clients müssen Konfiguration über die Detail-Tools lesen und Seitenfortsetzungen beachten. Die REST-Antworten der Konsole bleiben unverändert.

`list_runs` filtert nach Status, Kanal, eingefrorener Version und Datumswerten mit Zeitzone. Historische Fehler beweisen keinen Fehler der aktuellen Version. `read_conversation` bleibt auf eigene Chats beschränkt. `read_run_transcript` liest autorisierte Runs, auch von Kollegen oder Kanälen, nach der bestehenden `runs:view`-Regel. Durch Guardrails abgewiesene Nachrichten werden vor der Seitenauswahl entfernt, zitierte Antworten ausgelassen.

Nachrichtenindizes beziehen sich auf dieses gefilterte Transkript. Zurückgegeben werden begrenzte Textfenster und Tool-Metadaten statt aller Argumente und Ergebnisse. Folgen Sie `next_skip`, `next_offset` und `next_tool_skip`; setzen Sie für weitere Teile einer langen Nachricht `limit=1`. `read_run_tool_call` liest ein Fenster von `args` oder `result` eines Aufrufs und prüft die Nachrichten-ID gegen die Seite; es führt nichts aus. Nicht verfügbare Ergebnisse sind null. Privater Gesprächszugriff wird nicht erweitert.

Die Namenssuche für Improve prüft alle Agentenseiten, bevor sie einen Treffer auswählt oder Mehrdeutigkeit meldet; die ersten 100 Agenten gelten nicht als vollständiger Katalog.

`read_conversation` verwendet dieselben begrenzten Nachrichten- und Tool-Metadatenfenster wie die Run-Analyse, standardmäßig mit 10 Nachrichten. `read_conversation_tool_call` liest eine ausgewählte gespeicherte Nutzlast, auch bei älteren Nachrichten ohne Run-ID, über die unverändert eigentümergebundene Gesprächs-API. MCP-Clients müssen den Fensterfortsetzungen folgen, statt vollständige Tool-Ergebnisse im Transkript zu erwarten.

## KI-Client-Plugin und Lebenszyklus { #ai-client-plugin-and-lifecycle-tools }

Der [KI-Client-Leitfaden](howto/operate-with-ai.md) beschreibt Plugin-Installation,
Abhängigkeiten, Agentenfreigaben über Evals und Umgebungen sowie geprüfte Pakete.
Vertrag 1 trennt Serverfunktionen von gewährten Scopes. Vault-Referenzen liefern
IDs und Metadaten, keine Werte oder Hinweise; Geheimnisse werden in der Konsole
eingegeben. Neue Assistentenoperationen benötigen OAuth.

## Begrenzte Ergebnisse und persönliche Einstellungen { #bounded-results-and-personal-preferences }

MCP-Vertrag 2 hält den Kontext klein: zuerst suchen, standardmäßig Seiten mit 10
Einträgen und `next_skip` verwenden. Listen liefern Metadaten; eigene Detailtools
lesen einzelne Dataset-Fälle, Context-Inhalte, Skill-Dateien, Modelle, Anbieter,
Umgebungen, Workflow-Knoten und Ausführungsschritte. `get_authoring_schema` liefert
große Eingabeverträge bei Bedarf; die API validiert weiterhin vollständige Daten.
Vor dem Ersetzen eines Graphen diesen vollständig lesen und Bindings erhalten.

Erfolgreiche Ergebnisse sind auf 16 KiB begrenzt. Große Leseergebnisse liefern eine
fünf Minuten gültige `continuation` für `read_platform_details`, gebunden an das
Zugangstoken und den bereits autorisierten Aufruf mit unveränderten Argumenten.
Jeder Teil prüft den API-Zugriff erneut. JSON-Pointer inspizieren, Inhalte in
Fenstern lesen und `value_hash` als `expected_hash` übernehmen. JSON-Fragmente vor
dem Parsen zusammensetzen. Bei Änderungen oder Ablauf ist ein neuer autorisierter
Leseaufruf nötig. Große Schreibaufrufe liefern Identität und Status: die Ressource
mit ihrer Leseberechtigung lesen, statt den Schreibaufruf zu wiederholen. Eine
Quittung bestätigt nicht den Abschluss eines Hintergrundjobs.

`prepare_solution` speichert eine Prüfung für die Person und Organisation für 24
Stunden. `install_solution` akzeptiert `plan_id`, Installationsschlüssel und den
geprüften Manifest-Hash. Dauerhafte Installationsquittungen bleiben danach erhalten.

`get_my_console_experience` liest die Darstellung von Chat-Startseite und
Einrichtungserinnerungen für die aktive Organisationsmitgliedschaft: Verfügbarkeit,
Organisationsvorgaben, persönliche Überschreibungen und effektive Werte.
`set_my_console_experience(update)` ändert nur diese persönlichen Überschreibungen.
Chat-Optionen sind `inbox`, `starters`, `greeting` und `feature_hints`;
Erinnerungen verwenden `enabled` und `snooze_days` (1, 3 oder 7).

Ausgelassene Felder bleiben unverändert. Ein verschachteltes `null` stellt die
Vererbung dieser Option wieder her; `preferences: null` oder `reminders: null`
setzt die ganze Gruppe zurück. Wie andere reversible Konsolenpräferenzen verlangt
dies keine Freigabe. Es ändert weder Installationsgrenzen, Organisationsvorgaben,
Agenteninitiative, Rechte noch Genehmigungen; Kontomodus, Stil und Sprache bleiben
erhalten. Beide Tools verlangen eine aktive persönliche Mitgliedschaft und
akzeptieren keine Benutzer- oder Organisationsauswahl.

`get_my_preferences` liest Modus, Stil und Sprache des Aufrufers.
`set_my_preferences` ändert nur übergebene Werte: Modus `light`, `dark`, `system`;
Stil `standard`, `glass`, `graphite`, `midnight`, `paper`; Sprache aus dem Tool-Enum.
Im Chat gilt die Änderung sofort, andere sichtbare Konsolen synchronisieren die
Einstellungen ungefähr alle zehn Sekunden. Einstellungen schreiben dieselben Kontowerte.
Migration `0344_user_appearance.py` ergänzt nullable Spalten; bestehende Konten
behalten die Gerätevorgaben, bis eine Auswahl gespeichert wird.

Eine ausdrückliche Auswahl wird auch gespeichert, wenn der Bildschirm diesen Wert bereits verwendet; wähle ihn erneut, um einen fehlgeschlagenen Speichervorgang zu wiederholen.

Große Laufantworten behalten `parked` samt IDs ausstehender Genehmigungen.
Passen die Aufrufe nicht in das Limit, enthält die Antwort bis zu zehn
Genehmigungsidentitäten, `parked_total` und eine `approval_review_url` zur Konsole.
`approval_details_omitted` kennzeichnet unvollständige Argumente: Prüfe dort die
vollständigen Aufrufe vor einer Entscheidung; genehmige niemals anhand der
gekürzten Antwort.

## Administration über MCP {#administration-through-mcp}

Suche Aufgaben oder Felder mit `list_administration_actions` und lade den Vertrag
für Pfad und Eingabedaten mit `get_administration_schema`. Der Katalog umfasst
Installationseinstellungen, Updates, Diagnose und Push-Bereitschaft sowie
Organisationseinstellungen, Aufbewahrung, AI Architect, Systemagenten, Mitglieder,
Gruppen und Einladungen. Listen enthalten Metadaten; `read_administration` liest
die gewählte Konfiguration in begrenzten Detailfenstern.

Organisationsaktionen benötigen die bisherigen Organisationsberechtigungen und
bleiben auf die verbundene Organisation beschränkt. `change_organization` verleiht
keine Installationsrechte. Das Lesen der Konfiguration von AI Architect und
Systemagenten erzeugt keine Ressourcen. Installation oder Aktualisierung der
mitgelieferten Assistenten ist ein ausdrücklicher Schreibvorgang und kann fertige
Standardkonfigurationen veröffentlichen.

Installationsaktionen benötigen das aktuelle Anwendungsadministrator-Flag und eine
ausdrückliche OAuth-Freigabe für `deployment:admin`. Nur Anwendungsadministratoren
sehen dafür ein separates, zunächst nicht ausgewähltes Kontrollkästchen. Bestehende
Verbindungen müssen erneut autorisiert werden. Der Bereich gehört nicht zu den
Organisationsberechtigungen oder deren Vorgaben. Interne Agenten, Routinen und
normale API-Schlüssel erben ihn niemals; `change_deployment` fehlt in internen
Agenten-Toolsets.

Schreibe Installationseinstellungen mit `change_deployment` und lies das Ergebnis
zurück. Vorbereitung, Anwendung und Abbruch eines Updates sind getrennte Aktionen;
eine Annahme bedeutet keinen Abschluss. MCP-Authentifizierung bleibt im
Wartungsmodus verfügbar, damit ein autorisierter Client ihn beenden kann; normale
API-Operationen bleiben gesperrt. Nach Entzug des Administrator-Flags wird die
nächste Installationsanfrage abgelehnt, auch wenn das Token den ursprünglich
gewährten Bereich weiterhin aufführt.

Private APNs-Schlüssel und binäre Logos oder Favicons werden über sichere
Konsolenformulare eingegeben. Geheimwerte und Bilddaten gelangen nicht in den
Modellkontext. Umgebungsverwaltete Einstellungen bleiben schreibgeschützt. Wegen
des Frontend-Caches kann eine direkte MCP-Änderung am Branding bis zu fünf Minuten
später sichtbar werden.


## Gemeinsame MCP-OAuth-Clients { #shared-mcp-oauth-clients }

Für einen OAuth-MCP-Server ohne dynamische Clientregistrierung kann ein Administrator einen organisationsweit sichtbaren **MCP-OAuth-Client** im Vault anlegen (`mcp_oauth_client`, Zweck `custom`). Speichere die genaue MCP-Server-URL, die Client-ID und optional das Client-Secret. Pro Server ist nur ein organisationsweit sichtbarer Client erlaubt. Die URL-Identität behält den Endpunktpfad und normalisiert Host, Standardport und abschließenden Schrägstrich; Zugangsdaten, Query-Parameter und Fragmente werden nicht akzeptiert.

Wählt ein Mitglied OAuth ohne Client-ID, verwendet die Verbindung diesen Client nur, wenn der Server keinen Registrierungsendpunkt anbietet. Eine ausdrücklich eingegebene Client-ID hat Vorrang; die dynamische Registrierung bleibt unverändert. Die Verfügbarkeitsprüfung liefert nur einen booleschen Wert, niemals Zugangsdaten. Fehlt die Konfiguration, erklärt die Verbindung, dass ein Administrator den Client im Vault anlegen muss.

Jede persönliche Autorisierung bleibt benutzergebunden verschlüsselt und an die ausstellende Organisation, aktuelle Mitgliedschaft und genaue Secret-Generation gebunden. Rotation, Löschung oder private Sichtbarkeit des gemeinsamen Clients erfordern eine neue Verbindung, selbst bei noch gültigem Zugriffstoken. Eine über den Client einer Organisation erteilte Autorisierung kann nicht in einer anderen Organisation verwendet werden.
