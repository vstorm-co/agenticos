---
source_sha: "ae87f992dbea"
---

# Die HTTP-API { #the-http-api }

Alles, was die Konsole tut, tut sie über diese API. Es gibt keine private
Oberfläche: dieselben Endpunkte stehen Ihnen offen.

Die interaktive Referenz wird aus dem Code erzeugt und vom Deployment selbst
unter **`/docs`** ausgeliefert, das Schema unter `/api/v1/openapi.json`. Beides
ist in der Entwicklung an und in der Produktion aus — `ENVIRONMENT` entscheidet
darüber, damit ein Produktions-Deployment nicht seine eigene Routenliste
veröffentlicht.

## Authentifizierung { #authenticating }

Drei Wege hinein, für drei verschiedene Aufrufer.

|  | Header | Für |
| --- | --- | --- |
| **API-Schlüssel der Organisation** | `Authorization: Bearer aos_…` | Ein Skript, einen HTTP-Client wie Postman oder einen MCP-Client. Handelt als das Mitglied, das ihn ausgestellt hat, beschränkt auf die Berechtigungen, mit denen er ausgestellt wurde |
| **JWT** | `Authorization: Bearer <access token>` | Eine Person oder etwas, das für sie handelt. Kurzlebig, erneuert mit einem Refresh-Token |
| **Sitzungs-Cookie** | von der Konsole oder FastAPI gesetzt | Browser-Authentifizierung mit HttpOnly-Cookies |

Organisationsschlüssel verwenden `Authorization: Bearer aos_…`. `X-API-Key` ist ein separates
Dienstzugangsmittel der Bereitstellung; ein `aos_…`-Schlüssel dort authentifiziert keine
Organisationsanfrage. Tresorrouten wie `GET /api/v1/secrets` und die Nachrichtenroute der Konsole
benötigen eine angemeldete Sitzung. API-Clients lesen Unterhaltungen über `GET
/api/v1/conversations/{id}/transcript`.

### Browsersitzungen { #browser-sessions }

Eine eigenständige Webkonsole kann statische Dateien ausliefern und
`/api/v1` einschließlich der WebSocket-Verbindungen über denselben
HTTPS-Ursprung weiterleiten. Setzen Sie `PUBLIC_BASE_URL` auf dem
FastAPI-Server auf diesen öffentlichen Ursprung.

Senden Sie bei `POST /api/v1/auth/login` den Header
`X-AgenticOS-Browser-Session: 1` und die üblichen Formularfelder
`username` und `password`. Wenn MFA erforderlich ist, senden Sie die
Challenge und den Code mit demselben Header an
`POST /api/v1/auth/mfa/verify`. Bei erfolgreicher Anmeldung setzt der
Server HttpOnly-Cookies und antwortet mit `204`. Rufen Sie das Profil
mit `GET /api/v1/auth/me` ab. Der Browser sendet das Zugriffscookie an
die API und an `/api/v1/ws/agent`. Wählen Sie den Arbeitsbereich über
`X-Organization-Id` in HTTP-Anfragen und `organization_id` in der WebSocket-URL.

Rufen Sie `POST /api/v1/auth/refresh` und `POST /api/v1/auth/logout` mit
demselben Header und leerem Request-Body auf. Die Aktualisierung ersetzt
die Cookies, die Abmeldung löscht sie. Verwenden Sie den konfigurierten
HTTPS-Ursprung. FastAPI prüft den Origin-Header bei cookie-authentifizierten
Schreibzugriffen und beim WebSocket-Verbindungsaufbau.

Bei einer per Cookie authentifizierten Änderung des Passworts oder der
TOTP-Einstellungen ersetzt FastAPI beide Cookies. Eine Passwortänderung oder
das Deaktivieren von TOTP liefert `204`. Die Bestätigung der TOTP-Einrichtung
liefert `200` mit den einmaligen Wiederherstellungscodes im Feld `recovery_codes`.

### API-Schlüssel der Organisation { #organization-api-keys }

Ein Schlüssel wird von einem Mitglied in einer Organisation ausgestellt, unter
**Einstellungen → API** (oder mit `POST /api/v1/api-keys` aus einer
angemeldeten Sitzung, die zuerst [bestätigt, dass es die Person ist](#confirming-its-you)).
Er trägt die Befugnisse dieses Mitglieds, zweifach
eingeschränkt:

- **Auf die Berechtigungen, mit denen er ausgestellt wurde.** Wählen Sie eine
  Vorlage — _Nur lesen_, _Wissen einspeisen_, _Voller Zugriff_ — oder haken Sie
  Berechtigungen aus dem [Katalog](permissions.md) an. Sie können nur vergeben,
  was Sie selbst haben.
- **Auf das, was der Aussteller jetzt darf.** Jede Anfrage liest die Mitgliedschaft
  des Ausstellers neu, sodass eine Herabstufung jeden seiner Schlüssel sofort
  einschränkt. Seine Entfernung aus der Organisation, oder sein Austritt, widerruft
  jeden von ihm ausgestellten Schlüssel und jede von ihm verbundene App - endgültig,
  sodass eine erneute Einladung keinen davon wieder weckt. Eine Freigabe auf einer Ressource erweitert, was eine _Person_
  mit einer Zeile tun darf; einen Schlüssel erweitert sie nie über seine
  Berechtigungen hinaus.

Der Schlüssel wird **einmal** angezeigt, in der Antwort, die ihn erstellt.
Gespeichert wird nur sein SHA-256, und er erscheint nie in einer Logzeile, einem
Audit-Eintrag oder einem Fehlertext. Listen zeigen sein Präfix (`aos_1a2b3c4d`),
und so nennt auch ein Audit-Eintrag den Schlüssel, der gehandelt hat — jeder
Eintrag, der während einer mit einem Schlüssel authentifizierten Anfrage
geschrieben wird, trägt `via_api_key` in seinen Details. Ein Schlüssel kann ein
Ablaufdatum haben, und sein Widerruf (`DELETE /api/v1/api-keys/{id}`) wirkt ab
seiner nächsten Anfrage.

In der Konsole stehen die Schlüssel vor der Verbindungsanleitung, aktive zuerst.
Suche nach Name, Präfix oder Aussteller; auf dem Smartphone zeigen Karten auch
Ablauf und letzte Nutzung. Unter **Schlüssel erstellen** kannst du die
Berechtigungsdetails einer Vorlage öffnen oder unter **Benutzerdefiniert**
einzelne Berechtigungen suchen. Die Suche behält deine Auswahl.
Enter im Namensfeld erstellt den Schlüssel; Enter in der Berechtigungssuche sendet nichts ab.

Während der Erstellung sind Eingaben und Schließen gesperrt. Bei einer Ablehnung
bleibt der Entwurf erhalten. Kopiere den Schlüssel vor dem Schließen; bei einem
Zwischenablagefehler bleibt der Wert für einen neuen Versuch verfügbar. Schließen
leert den Erstellungszustand. Bei einem abgelehnten Widerruf bleibt die Bestätigung offen.

**Ein Schlüssel ist nicht die Person, die ihn ausgestellt hat.** Ein Run, den er
startet, gehört der ausstellenden Person, läuft über ihr Budget und ihr Audit,
erreicht aber nichts Persönliches von ihr: kein
[Gedächtnis](reference/capabilities.md#whose-notes-and-who-may-hear-them), keine
Suche in ihren früheren Unterhaltungen, keine Seiten, auf denen der Browser ihre
Anmeldungen hält, und keinen benutzerbezogenen Sandbox-Arbeitsbereich. Wer den
Schlüssel hält, ist ein Skript, nicht diese Person, also antwortet der Run wie
auf einem öffentlichen Widget.

Für das Genehmigen persönlicher Routinen und Watches ist der ausdrückliche Scope `personal:consent` nötig, ausgewählt unter **Custom** beim Ausstellen eines Schlüssels oder Autorisieren eines MCP-Clients. Er ist in keiner Voreinstellung enthalten, auch nicht in **Full access**. Die Bestätigung erlaubt dem Zugang, dauerhafte Routinen und Watches mit Ihren persönlichen Verbindungen und Daten zu genehmigen; die üblichen Scopes `agents:run` und `runs:view` erlauben das nicht. Bestehende Schlüssel und MCP-Autorisierungen erhalten diese persönliche Zustimmung nicht automatisch.

**Arbeit, die als Sie handelt, richten Sie auch mit einem selbst ausgestellten
Schlüssel ein.** Ein Schlüssel, den Sie erstellt haben, oder das Token eines
MCP-Clients, den Sie autorisiert haben, darf Ihre eigenen [Routinen](triggers.md),
die als Sie handeln (`runs_as_creator`), und Ihre [Watches](console.md) anlegen und
ändern, den Zugriff einer Routine prüfen und einen Agenten veröffentlichen, ohne
die Zustimmung Ihrer als Sie handelnden Routinen zu entziehen. Der Lauf einer
solchen Routine bleibt an ihre Zugriffsprüfung, aktuelle Berechtigungen und ihr Budget gebunden. Die
Laufberechtigung eines Agenten außerhalb Ihres privaten Chats kann das nicht,
ebenso wenig ein Administrator, der Sie imitiert.

Das Erstellen einer Routine prüft ihren Zugriff innerhalb der Befugnisse des Erstellers; spätere Quellenerweiterungen genehmigt es nicht. `GET /agents/{agent_id}/triggers/{trigger_id}/access` liefert die [Zugriffsprüfung](governance.md#routine-access) der Routine: ihre Quellen, die Einstellung jedes Tools und ein `review_token`. `PUT` auf denselben Pfad mit diesem Token speichert eine neue und wird mit 409 abgelehnt, wenn sich Quellen, Tools oder die Routine seitdem geändert haben. Ein von Ihnen mit `personal:consent` ausgestellter Schlüssel darf `ask`, `off` und `allow` für lesende Tools setzen. `allow` für ein Tool, das etwas ändert, `delegates: allow` und `mode: trust_agent` brauchen eine Konsolensitzung; eine über einen Schlüssel erstellte Routine beginnt daher mit diesen Tools auf Fragen. Die Prüfung trennt `required_unavailable_sources` von optionalen MCP-Lücken in `unavailable_sources`.

Auch Unterhaltungen sind öffentlich: `GET /api/v1/conversations` listet die Chats
des Ausstellers (`runs:view`), `POST /api/v1/conversations` mit `title` und
`PATCH /api/v1/conversations/{id}` öffnen und benennen einen Chat (`agents:run`) -
etwa einen Themen-Chat, in dem eine Routine antwortet.
`POST /api/v1/me/mcp-connections/{id}/test` prüft eine eigene Verbindung und
aktualisiert ihre Tools (`agents:run`).

Auch die Verbindungssuche ist lesend öffentlich: `GET /sandbox-connections`,
`GET /sandbox-connections/runtimes` und `GET /sandbox-connections/{id}/policy`
erfordern `connections:view`; `GET /mcp-connections` erfordert `mcp:manage`.
Organisations- und Schlüsselberechtigungen gelten weiterhin. Schreibzugriffe auf
Verbindungen und Zugangsdatenoperationen bleiben Sitzungen vorbehalten.

```bash
curl "$BASE/api/v1/me/permissions" \
  -H "Authorization: Bearer $AGENTICOS_KEY"
```

Zwei Ablehnungen sollten Sie kennen:

- **`403` "API keys are not accepted on this endpoint"** — Schlüssel werden nur in
  der öffentlichen API angenommen: Agents, Runs und Freigaben, Wissensbasen und
  RAG, Skills, Kontextdateien, Projekte, Apps, die ML-Dienste, `/me/permissions`
  sowie Mitglieder, Einladungen, Gruppen und Einstellungen einer Organisation.
  Die eigenen Routen der Konsole, Ihr Konto, das Verlassen oder Übergeben einer
  Organisation und die Schlüsselverwaltung selbst bleiben Sitzungen vorbehalten,
  damit ein geleakter Schlüssel keinen Nachfolger erzeugen kann.
- **`401` "Invalid, expired or revoked API key"** — derselbe Satz in jedem Fall,
  damit ein falscher Schlüssel nichts darüber erfährt, welche Schlüssel existieren.

Jeder Schlüssel hat außerdem sein eigenes Limit, `RATE_LIMIT_API_KEY_PER_MINUTE`
Anfragen pro Minute (standardmäßig 600), und ein Run oder ein ML-Aufruf, den er
auslöst, zählt gegen diese Limits für den Schlüssel statt für seinen Aussteller. Beide
Prüfungen laufen, bevor der Schlüssel nachgeschlagen wird, bei einer Anfrage wie beim
Öffnen eines WebSockets: Ein Schlüssel wird nach einem Digest des ganzen Tokens
gezählt - nie nach seinem Präfix, das Listen zeigen - und eine Adresse, die bereits
`RATE_LIMIT_AUTH_PER_MINUTE` nicht existierende Schlüssel geschickt hat, erhält bis
zum Ende ihrer Minute `429` ohne Nachschlagen.

### Ohne Browser { #without-a-browser }

Ein Skript kann sich seinen eigenen Schlüssel holen, ohne dass eine Konsole offen
ist. Melden Sie sich mit einem Formular-Body an (der OAuth2 Password Grant, JSON
bekommt also `422`), wählen Sie die Organisation, stellen Sie den Schlüssel mit
dem Session-Token aus und widerrufen Sie ihn genauso, wenn er fertig ist:

```bash
SESSION=$(curl -s -X POST "$BASE/api/v1/auth/login" \
  -d "username=$EMAIL" --data-urlencode "password=$PASSWORD" | jq -r .access_token)

ORG_ID=$(curl -s "$BASE/api/v1/orgs" -H "Authorization: Bearer $SESSION" \
  | jq -r '[.items[] | select(.is_personal)][0].id')

curl -s -X POST "$BASE/api/v1/api-keys" \
  -H "Authorization: Bearer $SESSION" -H "X-Organization-Id: $ORG_ID" \
  -H "Content-Type: application/json" \
  -d '{"name": "nightly import", "scopes": ["collections:view", "collections:edit"]}'
# -> {"id": "...", "key": "aos_...", "prefix": "aos_1a2b3c4d", ...}

curl -s -X DELETE "$BASE/api/v1/api-keys/$KEY_ID" \
  -H "Authorization: Bearer $SESSION" -H "X-Organization-Id: $ORG_ID"
```

`GET /api/v1/api-keys/scopes` listet, was das angemeldete Mitglied einem
Schlüssel geben darf, und die Presets darüber. Ein Deployment, das Menschen nur
über SSO anmeldet, hat kein Passwort zum Senden; dort stellt ein Mitglied den
Schlüssel in der Konsole aus.

[`examples/public-api.sh`](examples/public-api.sh) ist der ganze Weg als ein
Skript: Es stellt einen Nur-Lese-Schlüssel aus, listet damit Agents und Runs,
zeigt das `403` für eine Route außerhalb der Berechtigungen des Schlüssels, führt
einen Agent aus und liest den Run zurück, wenn `AGENT_ID` gesetzt ist, und
widerruft den Schlüssel am Ende.

```bash
BASE=http://localhost:8000 EMAIL=you@example.com PASSWORD=... bash docs/examples/public-api.sh
```

### Sessions und Widerruf { #sessions-and-revocation }

Ein JWT-Access-Token ist an die Session gebunden, die seine Anmeldung geöffnet
hat — die Id der Session reist im Token mit. Eine Abmeldung überall
(`DELETE /sessions`) deaktiviert diese Sessions, und ein gebundenes Token wird
danach bei der nächsten Verwendung abgelehnt, statt seine wenigen verbleibenden
Minuten auszuleben. Das erreicht auch ein offenes Chat-WebSocket: der nächste
Frame auf einer widerrufenen Session schließt den Socket, nicht erst die nächste
HTTP-Anfrage.

Ein Refresh startet keine neue Session — das Refresh-Token rotiert an Ort und
Stelle und das Access-Token nennt weiterhin dieselbe —, sodass eine langlebige
Verbindung von einem routinemäßigen Refresh nicht gekappt wird.

Ein Refresh-Token, das die Session bereits wegrotiert hat, beendet die Session,
wenn es erneut vorgelegt wird, gleich welche Rotation es verbraucht hat, es sei
denn, es wurde in den letzten `REFRESH_REUSE_GRACE_SECONDS` verbraucht. Eine
Abmeldung mit einem beliebigen Token aus der Kette der Session beendet sie. Eine
Session hält ab der Anmeldung `SESSION_MAX_LIFETIME_DAYS`, wie oft sie auch
erneuert wird, danach meldet sich das Gerät erneut an. Ein Anmeldelink gilt einmal,
der neueste ersetzt frühere, und eine Passwortänderung widerruft einen schon
verschickten.

Eine Abmeldung überall beendet Sessions und sonst nichts. API-Schlüssel, die eine
Person ausgestellt hat, Anwendungen, die sie verbunden hat, mit ihr verknüpfte
Chat-Konten und die Signaturgeheimnisse von Ereignis-Routinen, die als sie laufen,
funktionieren weiter. `GET /api/v1/users/me/credentials` listet sie über alle
Organisationen auf, und `POST /api/v1/users/me/credentials/revoke` beendet sie
zusammen, nur wenn Sie dies ausdrücklich anfordern. Eine Passwortänderung
(`POST /auth/password/change`) oder ein Zurücksetzen
(`POST /auth/password-reset/confirm`) beendet bestehende Sessions und erhält
diese Integrationen.

Das ersetzte Geheimnis
einer Routine wird niemandem gezeigt: Rotieren Sie es erneut, um eines zum
Einfügen beim Absender zu lesen. Workflow-Webhooks, die als die Person laufen,
erhalten auf dieselbe Weise ein neues Geheimnis, Ereignisquellen, die ihr gehören,
nehmen keine Lieferungen mehr an, und ihre Routinen und Workflows, die aus einer
Quelle einer anderen Person gespeist werden, werden pausiert.

Der ausdrücklich angeforderte Sammelwiderruf protokolliert nach Abschluss aller Änderungen
`user.credentials_revoked`-Zusammenfassungen für geänderte Organisationszugänge
und das Konto. Sie erzeugt keine einzelnen Rotations-, Trennungs- oder
Discord-Synchronisationseinträge aus diesem Vorgang. Manuelle Aktionen behalten
ihre üblichen Audit-Einträge; Zusammenfassungen enthalten Anzahlen, niemals
Zugangsdaten.

### Bestätigen, dass Sie es sind { #confirming-its-you }

Sensible Aktionen desselben Kontos warten bis zum Commit der jeweils laufenden Anfrage aufeinander. Normale Chats, Agentenausführungen und Anfragen mit API-Schlüsseln behalten ihre bisherige Parallelität.

Die E-Mail-Adresse des Kontos ändern, die Eigentümerschaft einer Organisation
übertragen, eine Organisation löschen, Personen einladen, einen API-Schlüssel
ausstellen und eine Anwendung freigeben erfordern eine Session, die sich in den
letzten zehn Minuten angemeldet hat. Ältere Sessions werden mit `403` und
`STEP_UP_REQUIRED` abgelehnt:

```json
{
  "error": {
    "code": "STEP_UP_REQUIRED",
    "message": "Confirm it's you to continue",
    "details": { "method": "password", "within_minutes": 10 }
  }
}
```

Bei `method` `password` senden Sie das Passwort an `POST /api/v1/auth/step-up`
(`{"password": "..."}`) und wiederholen die Anfrage. Bei `sign_in` hat das Konto
hier kein Passwort, also melden Sie sich erneut an. Ein Refresh zählt nicht als
Anmeldung. Ein von einer anderen Session gekoppeltes Gerät und eine
Impersonation werden abgelehnt, bis sie bestätigen. Ein API-Schlüssel kann nicht
bestätigen und wird daher ebenfalls abgelehnt, außer beim Einladen von Personen.

### Eine unbestätigte Adresse { #an-unconfirmed-address }

Wo das Deployment [bestätigte E-Mail-Adressen
verlangt](deployment.md#confirmed-email-addresses), wird ein Konto, dessen Adresse
nicht bestätigt ist, mit `403` und `EMAIL_CONFIRMATION_REQUIRED` abgelehnt — bei der
Anmeldung, bei einem Refresh, mit einem Access-Token und mit einem von ihm
ausgestellten API-Schlüssel. Das Öffnen des an die Adresse gesendeten
Anmeldelinks bestätigt sie; danach gelingen dieselben Anfragen.
App-Admins werden nie auf diese Weise abgelehnt.

### Arbeit, die nach der Anfrage läuft { #work-that-runs-after-the-request }

Ein [Eval-Run](evals.md) oder eine Anfrage an den [Authoring-Assistenten](authoring.md)
lässt sich nicht mit einem Organisationsschlüssel starten: Diese Routen sind für
angemeldete Personen, und ein Schlüssel erhält dort `403`. Arbeit, die später im
Hintergrund läuft, ist an die Befugnisse der Person gebunden, die sie gestartet hat, so
wie sie zu Beginn der Arbeit stehen - eine seither verlorene Rolle stoppt sie. Dürfte
ein Schlüssel je solche Arbeit starten, gälte dasselbe für ihn: seine Berechtigungen,
wie sie dann stehen, und ein seither widerrufener oder gelöschter Schlüssel stoppte die
Arbeit, mit einem Grund am Run oder an der Anfrage.

Der Ablauf begrenzt nur, was ein Schlüssel starten kann: Arbeit, die er gültig gestartet
hat, läuft nach seinem Ablauf weiter.

### Persönliche MCP-Verbindungen ausdrücklich delegieren { #explicit-personal-mcp-delegation }

Wähle unter **Settings → API → Create key → Custom** `agents:run` und
`mcp:personal:use`, damit externe Runs die MCP-Konten des Schlüsselausstellers
nutzen. OAuth-Clients erfordern dieselbe ausdrückliche Auswahl. Keine
Voreinstellung, auch Full access nicht, enthält diesen Scope. Bestehende
Zugangsdaten erhalten ihn nicht automatisch.

Dies betrifft nur veröffentlichte MCP-Bindungen mit `account: personal`.
Organisationsbindungen behalten ihr konfiguriertes Konto. Eine fehlende
persönliche Verbindung fällt nie auf ein Organisations- oder Herausgeberkonto
zurück. Verbinde oder repariere das Konto vor dem erneuten API-Aufruf in der
Konsole. Persönliche Erinnerungen, alte Chats, angemeldete Browsersitzungen,
persönliche Terminals und benutzerbezogene Workspaces bleiben geschlossen.
Interne Agent-Zugangsdaten dürfen die Berechtigung nicht weiterdelegieren.

Ursprüngliche Zugangsdaten, Aussteller und Agent-Zugriff werden bei Zulassung,
Fortsetzung und vor MCP-Aufrufen geprüft, auch für Delegaten. Ablauf oder Widerruf
verhindert weitere Aufrufe; eine bereits laufende Anfrage an die Quelle wird nicht
abgebrochen. Trennen, Ersetzen oder Einschränken eines MCP-Kontos sperrt auch
seine zwischengespeicherten Tools; verbinde es erneut und starte einen neuen Run.

Ein pausierter Run bleibt an die ursprünglichen Zugangsdaten gebunden,
auch an den Ablauf des OAuth-Tokens, und kann keine Konten der genehmigenden Person
nutzen. Mit neuen Zugangsdaten kann der Client einen neuen Run starten. Alte pausierte
Runs erhalten keine MCP-Delegierung. Die bestehende Zuordnung von Benutzer, Schlüssel
und Verbindungskennungen bleibt im Audit erhalten; Geheimnisse gelangen weder in
Prompts noch ins Audit.


## Der Organisations-Header { #the-organization-header }

**Ein API-Schlüssel handelt in seiner eigenen Organisation** und braucht keinen
Header. `X-Organization-Id` mit einem Schlüssel zu senden ist nur erlaubt, wenn
er dieselbe Organisation nennt; nennt er eine andere, antwortet die API mit `400`
und `details.header = "X-Organization-Id"`, statt den Tenant zu wechseln.

**Ein Sitzungs-Token nimmt den Tenant aus `X-Organization-Id`.** Ein Aufrufer,
der drei Organisationen angehört, ist in jeder ein anderer Akteur, mit einer
anderen Rolle und anderen Freigaben, also senden Sie den Header bei jeder Anfrage.
Fehlt er, fällt die Anfrage auf die **Standardorganisation** des Deployments
zurück, wenn der Aufrufer ihr angehört, dann auf seine **persönliche
Organisation**, dann auf seine einzige — ein Skript, das den Header vergisst,
handelt dort, mit den Agents, Freigaben und dem Budget dieser Organisation, und
bekommt keinen Fehler. Wer mehreren angehört und keine davon hat, erhält `400`
mit `details.header = "X-Organization-Id"` statt einer Vermutung
([wo ein neues Konto beginnt](deployment.md#where-a-new-account-starts)). Senden
Sie den falschen, erhalten Sie eine Ablehnung, die genau wie eine nicht
existierende Ressource aussieht — absichtlich, damit sich IDs nicht abtasten
lassen.

## Einen Agent ausführen { #running-an-agent }

```bash
curl -X POST "$BASE/api/v1/agents/$AGENT_ID/run" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "How do I rotate a provider key?"}'
```

**Ein Run setzt eine Unterhaltung fort.** Ein Aufruf ohne `conversation_id`
öffnet eine neue Unterhaltung für den Aussteller des Schlüssels und gibt ihre Id
Ein Agent mit einem [Antwortformat](concepts.md#spec) antwortet mit einem
Objekt: Es steht in `structured`, bereits gegen das `output_schema` des Agents
geprüft, und `output` zeigt dasselbe Objekt als JSON-Block.
Die Antwort trägt die Id des Runs, die Ausgabe, den Status, die Tokens und die
Kosten. `environment_id` im Body wählt, [welche Umgebung](environments.md)
antwortet. `"draft": true` führt stattdessen den unveröffentlichten Entwurf aus, wie
das Test-Panel des Builders: ein Test-Run, für einen Key, dessen Aussteller den
Agent bearbeiten darf, mit Begründung abgelehnt, wenn der Entwurf nicht
veröffentlicht werden könnte, und nie mit `Prefer: respond-async`.

Synchrone Läufe einschließlich Entwurfstests liefern `status: awaiting_answer` und `questions`, wenn
der Agent die Person fragt. Antworten gehen an `POST /api/v1/runs/{run_id}/answers` mit
`{"responses":{"<tool_call_id>":[{"selected":["Auswahl"]}]}}`; `answer` enthält Freitext, `skipped:
true` überspringt bewusst. Eine ausstehende Antwort gilt nicht automatisch als Ablehnung. Das
Plattform-MCP bietet denselben Ablauf mit `test_agent_draft` und `answer_agent_questions`.

Der Gesprächsverlauf behält beantwortete Fragekarten und erfolgreiche Ladevorgänge verzögerter
Capabilities. Aktuell registrierte Skills erhalten im nächsten Durchgang ihre aktuellen Anweisungen;
entfernte Skills werden nicht reaktiviert. Historische Tabellenergebnisse ersetzen keine aktuellen
Daten. Das oberste Agentenfeld `starters` beschreibt die veröffentlichte Version; Entwurfsstarter
stehen unter `draft_spec.starters`.

Ein Key erreicht auch die Routinen eines Agents - `GET /api/v1/triggers` sowie
`GET`, `POST`, `PATCH` und `DELETE` unter `/api/v1/agents/{agent_id}/triggers`,
dazu `POST .../{trigger_id}/run`, um eine sofort auszulösen - und die Modelle der
Organisation unter `GET /api/v1/providers/model-profiles`. Drei Routen wirken auf
den Aussteller selbst: `GET /api/v1/me/mcp-connections` listet die Dienste, die er
mit dem eigenen Konto verbunden hat, `PUT /api/v1/users/me/locale` setzt ihm die
Sprache der Konsole auf jedem Gerät, und `PATCH /api/v1/users/me/agent-context`
speichert seine Rolle (`job_title`) und woran er arbeitet (`about`), was jeder
Agent erfährt. Jede braucht einen Schlüssel, der für `agents:run` ausgestellt
wurde.

Ein Schlüssel kann auch die Antwort eines Agents in einem Dataset ablegen:
`POST /api/v1/datasets/{dataset_id}/cases/from-message` mit der `message_id` der
Antwort, wie **Add to dataset** in Activity - etwa ein geplanter Workflow, der die
negativ bewerteten Antworten sammelt. Er braucht `datasets:edit` auf dem Dataset
und `runs:view` oder Zugriff auf die Unterhaltung, um die Antwort zu lesen. Dieselbe
Antwort ein zweites Mal wird mit `409` abgelehnt. Die übrigen Dataset-Routen
bleiben der Sitzung vorbehalten.

`POST /api/v1/agents` legt einen Agent aus dem Spec im Body an und lässt ein
leeres Feld leer. Mit `"from_starter": true` füllt es, was der Spec auslässt -
die Instruktionen, Skills, die eigenen Tools der Plattform und das Budget - aus
dem AgenticOS-Starter-Agent, wie es **New agent** in der Konsole tut.

**Ein Run setzt eine Unterhaltung fort.** Ein Aufruf ohne `conversation_id`
öffnet eine neue Unterhaltung für den Aussteller des Schlüssels und gibt ihre Id
als `conversation_id` zurück; senden Sie sie mit dem nächsten Aufruf, und der
Agent liest, was zuvor gesagt wurde - die letzten Züge oder die Zusammenfassung
älterer und was danach kam. Ein pro Unterhaltung geteilter Workspace, der
Standard, ist der dieser Unterhaltung. Eine unbekannte Id oder die Unterhaltung
eines anderen antwortet `404`; eine eigene Unterhaltung des Ausstellers aus der
Konsole oder einem Kanal antwortet `400` - ein Schlüssel, der Agenten ausführen
darf, hat die Chats der Person nicht erhalten. Ebenso ein geparkter Durchlauf:
Ein Schlüssel setzt nur einen Durchlauf fort oder beantwortet ihn, den ein
Schlüssel gestartet hat; einer, den die Person gestartet hat, antwortet `403`,
weil die Fortsetzung in ihrem Namen handelt. Die Unterhaltung landet in der Chatliste des
Ausstellers mit dem Label **API** und bleibt ausgeblendet, bis er solche
Unterhaltungen dort per Schalter einblendet.

Ein im Chat gestellter Run ist die Ausnahme vom eigenhändigen Fortsetzen. Entscheidet
eine Person die letzte offene Freigabe oder beantwortet sie die Fragen, setzt der
Server den Run als sie fort und postet die Antwort in den Chat. Die Entscheidung eines
Schlüssels setzt nichts fort: Eine Person muss diesen Run innerhalb von etwa einer Stunde
nach der letzten Entscheidung in der Konsole fortsetzen, sonst wird er beendet.

Einen im Web-Chat der Konsole gestellten Run setzt ebenfalls der Server fort, wenn eine
Person seine letzte offene Freigabe entscheidet, und sein Fortschritt erreicht den Chat
als laufender Turn. Sobald die Freigabe gespeichert ist, läuft der Worker
bei einem Proxy-Timeout weiter. Wer den Chatlauf gestartet hat, kann ihn während der Fortsetzung stoppen. Andere Leser können ihre Live-Ansicht schließen. Einen Aufruf, den eine MCP-App angefordert hat, setzt
weiterhin die App fort.

`continues_in_chat` sagt das: Es steht auf `ApprovalRead`, auf `AgentRunRead` (Einzelabruf) und im
Ergebnis eines Fortsetzens und einer Antwort. Auf `POST /agents/{id}/run` ist es
immer false, ebenso für einen API-Schlüssel. Bei der Entscheidung einer Person über einen
Run aus dem Web-Chat ist es true, während das `AgentRunRead` dieses Runs false bleibt: Es
gibt keinen anderen Chat, in den gepostet würde. Ist es true, rufe `/resume` nicht auf.
Ein `/resume`, das als zweites ankommt, erhält das bestehende `400` mit dem `status`
des Runs. Siehe [Außerhalb des Chats entschieden](channels.md#decided-outside-the-chat).

`GET /api/v1/conversations/{id}/transcript` liest eine der Unterhaltungen des
Ausstellers Zug für Zug, mit den Tools, die jeder Zug aufgerufen hat, und den
Kosten, für einen Schlüssel mit `runs:view`.

!!! info "Ein API-Aufrufer kann die Governance nicht umgehen"

    Dieser Endpunkt geht durch denselben Runner wie die Konsole, Slack und das
    Widget. Der Run wird aufgezeichnet, das Budget wird vor der Modellanfrage
    geprüft, das Tor für Freigaben gilt, und die Kosten landen im selben
    Dashboard.

    Das ist der Sinn eines einzigen Runners, und deshalb gibt es keinen
    "schnellen Weg", der ihn überspringt.

### Ohne die Verbindung zu halten { #without-holding-the-connection }

Ein Run von Minuten - ein Browse, eine lange Tool-Kette - hält die Anfrage die
ganze Zeit offen, und das Lese-Timeout eines Proxys kann sie abschneiden,
während der Run weiterläuft. Senden Sie `Prefer: respond-async`, und der Aufruf
antwortet sofort mit `202` und einer Run-Anfrage zum Abfragen:

```bash
curl -X POST "$BASE/api/v1/agents/$AGENT_ID/run" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -H "Prefer: respond-async" \
  -H "Idempotency-Key: ticket-4711" \
  -d '{"prompt": "Summarise this quarter for the board"}'
# 202, Location: /api/v1/run-requests/{id}, Preference-Applied: respond-async

curl "$BASE/api/v1/run-requests/$REQUEST_ID" -H "Authorization: Bearer $AGENTICOS_KEY"
```

Die Anfrage steht auf `queued`, `running`, dann `completed` mit `result` -
demselben Body, mit dem der synchrone Aufruf antwortet - oder `failed` mit
`error`. Ihre `conversation_id` ist ab der ersten Antwort bekannt, eine
Folgenachricht kann also gesendet werden, bevor der Run endet. Ein Worker führt
sie aus, durch denselben Runner, dasselbe Budget und dieselben Freigaben wie
jede andere Oberfläche.

**Einen laufenden Run steuern.** Senden Sie eine Folgenachricht ohne Anhänge an
denselben Endpunkt, mit `Prefer: respond-async`, der `conversation_id` aus der
ersten Antwort und `"steer": true`. Verwenden Sie für jede Webhook-Zustellung
einen eigenen `Idempotency-Key` und bei einem erneuten Versuch denselben
Schlüssel. Sie müssen den Status des Runs nicht vorher abfragen.

```json
{
  "conversation_id": "c41652a2-3bb4-44c4-9e5c-82065e62b0d6",
  "prompt": "Use the revised forecast instead.",
  "steer": true
}
```

Vor jeder Modellanfrage kann der Agent bis zu acht Korrekturen in der
Reihenfolge ihres Eingangs übernehmen. Die übrigen bleiben in der Warteschlange.
Ein laufender Tool- oder Modellaufruf wird nicht unterbrochen.

Nur eine laufende asynchrone API-Anfrage für dieselbe Unterhaltung, denselben
Agent und dieselbe Umgebung kann eine Korrektur übernehmen. Sie muss die aktuell
ausgewählte veröffentlichte Version und denselben API-Schlüssel verwenden (oder
ohne Schlüssel von derselben angemeldeten Person stammen). Übernimmt kein
solcher Run die Nachricht, verarbeitet der Worker sie als eigenen Zug. Lassen
Sie `steer` weg, um immer einen eigenen Zug einzureihen.

Fragen Sie die Anfrage der Folgenachricht ab. Der Endstatus `steered` bedeutet,
dass der Run mit der ID `steered_into_run_id` die Korrektur für eine
Modellanfrage übernommen hat, nicht dass er abgeschlossen ist. Es gibt kein
eigenes `result`. Schlägt der Run danach fehl, wird die Korrektur nicht
erneut eingereiht. Bei einem eigenen Zug erhalten Sie wie gewohnt
Status und Ergebnis des Runs. Für Anhänge oder synchrone Anfragen verwenden Sie
einen gewöhnlichen Zug.

Was sich sofort prüfen lässt, wird sofort geprüft: Eine unbekannte Konversation
oder Anlage ist ein `404` auf den `POST`, kein Fehler, auf den man warten muss.
Die Rechte des Schlüssels werden beim Start des Runs erneut geprüft, ein
Schlüssel, der widerrufen wurde, während sein Run wartete, führt ihn also nicht
aus; einer, der in der Zeit nur abgelaufen ist, schon. Nur die Person, die angefragt hat, oder ein Schlüssel von ihr kann eine
Run-Anfrage lesen; die eines anderen antwortet `404`. Ein asynchroner Run hat
einen Versuch - ein gescheiterter Run wird mit dem festgehalten, was er
ausgegeben hat, und nicht wiederholt, um es nicht zweimal auszugeben.

Die Route trägt eine **Rate-Limitierung und kein Berechtigungs-Tor**. Über die
Berechtigung entscheidet der Service, anhand der Grants genau dieses Agents — ein
Rollen-Tor auf einer Route für eine einzelne Ressource
[kann sie nicht sehen](permissions.md).

`PATCH /api/v1/agents/{id}/metadata` setzt die **Categories** und **Tags** eines
Agents mit einem Body wie `{"categories": [...], "tags": [...]}`, wobei eine leere
Liste den jeweiligen Aspekt löscht. Die Werte werden normalisiert — getrimmt,
Leerraum zusammengefasst, in der Groß-/Kleinschreibung gefaltet und dedupliziert
— und begrenzt: höchstens 10 Categories und 20 Tags, jeweils höchstens 32
Zeichen, ein längeres Element antwortet mit `422`. Wie die Run-Route trägt sie
kein Rollen-Tor; es entscheidet die grant-bewusste Prüfung `agents:edit` im
Service, sodass ein Viewer mit einem Edit-Grant auf einem Agent diesen mit Tags
versehen darf.

`GET /api/v1/agents` filtert diesen Katalog über die wiederholbaren
Query-Parameter `category` und `tag`: Werte verknüpfen **OR innerhalb eines
Aspekts** und **AND über Aspekte hinweg**, ohne Rücksicht auf Groß-/Kleinschreibung
(ein Query-Wert wird so gefaltet wie ein gespeicherter, und ein leerer Wert wird
ignoriert). Der Filter engt nur ein, was Sie ohnehin schon sehen konnten — er
überschreitet nie eine Tenant- oder Grant-Grenze.

Die Antwort trägt außerdem
`categories` und `tags`: jedes eindeutige Label auf den Agents, die Sie auflisten
können, unabhängig von Filter und Seite — die Auswahl, die ein Filtermenü anbietet.
Ein privater Agent, den Sie nicht sehen, trägt keines bei.

## Einen Workflow ausführen { #running-a-workflow }

Organisations-API-Keys können Runs starten und Status, Graph, Schritte, Dateien und
Ereignisse über `/api/v1/workflow-runs` lesen. Ein Start verlangt `workflows:run`, das
Lesen zusätzlich `workflows:view`, ein Entwurfstest `workflows:edit`. Der Worker behält
die beim Start zugelassenen Scopes und prüft Key und Aussteller vor jedem Schritt
erneut, auch nach einer Freigabe oder Wartezeit. Widerruf oder Löschung stoppen neue
Arbeit mit `PRINCIPAL_REVOKED`; eine Fortsetzung erhält nie die volle Rolle des
Ausstellers.

Der Ablauf nicht: Ein abgelaufener Schlüssel startet nichts, aber ein Run, den er gültig
gestartet hat, läuft weiter, sodass die Stunde eines OAuth-Tokens kein langes Warten
abbricht. Key-Runs erreichen keine persönlichen Daten des Ausstellers. Das Bearbeiten
eines Workflows verlangt weiterhin eine Sitzung.

API-Schlüssel können Läufe öffentlichen Ursprungs einschließlich schlüsselgestarteter
Läufe lesen. Persönliche, von Mitgliedern gestartete Läufe antworten mit `404`, auch
bei Graph, Schritten, Ereignissen, Dateien, Wiederholung und Abbruch. Schlüssel können
keine Dateien aus diesen Läufen importieren.

```bash
curl -X POST "$BASE/api/v1/workflow-runs" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -H "Content-Type: application/json" \
  -d '{"workflow_id": "'"$WORKFLOW_ID"'", "input": {"question": "How long do refunds take?"}, "deadline_seconds": 3600}'
```

Das startet einen Run der veröffentlichten Version des Workflows und antwortet
sofort mit `201`; die Knoten laufen im Hintergrund. `input` ist das, was der Trigger [`core.input`](reference/workflow-nodes.md#core-input) des Graphen weitergibt, höchstens `WORKFLOW_RUN_MAX_INPUT_BYTES` als JSON (darüber `413`). Hier startet nur eine Version, die mit diesem Trigger oder ohne einen startet: jede andere antwortet `409
WORKFLOW_TRIGGER_MISMATCH`, weil ein Webhook, ein Zeitplan, eine Chatnachricht oder ein Tabellen-Datensatz sie startet. `"mode": "test"` führt
stattdessen den aktuellen Entwurf aus, mit jedem Trigger, und verlangt `workflows:edit`.

Lies vor dem Aufruf `GET /api/v1/workflows/{id}/input-schema` mit
`workflows:view`. Die Antwort enthält die veröffentlichte `version_id` und eine
Liste `entries` mit `entry_node_id`, `trigger` und wirksamem `input_schema` für jeden
Manual-, API-, Called-by-a-workflow- oder Form-Eingang. Übergib `version_id`, um
eine bestimmte veröffentlichte Version zu prüfen. JSON-Schema-Verträge werden
unverändert zurückgegeben; einfache Felder werden als JSON Schema dargestellt,
und untypisierte Eingänge liefern `{"type": "object"}`. Verwende den Vertrag des
gewünschten Eingangs und übergib beim Start dessen `entry_node_id`.

Bisherige einfache `integer`-Felder verlangen zusätzlich ganzzahlige JSON-Tokens:
`1` wird angenommen, `1.0` und `1e0` werden abgelehnt. Die Erkennung markiert
diese Felder mit `x-agenticos-strict-integer: true`, auch in optionalen Feldern,
die null erlauben. Gewöhnliches JSON Schema kann diese Schreibweise nicht
erzwingen; seine Validierung allein reicht für diese Felder nicht aus. Die
Serverprüfung entscheidet. Rohe JSON-Schema-Verträge nutzen die standardmäßige
Integer-Semantik.

Der optionale [JSON-Schema-Eingabevertrag](reference/workflow-nodes.md#json-schema-input-contracts)
wird vor dem Annehmen des Runs geprüft. Eine Abweichung liefert
`422 WORKFLOW_RUN_INPUT_INVALID` mit Feldpfaden und Meldungen in `error.details.fields`;
es wird kein Run angelegt. Jeder Eintrag enthält `field` und `message`;
verschachtelte Anfragepfade enthalten Array-Indizes, etwa `input.items.0.sku`.
Für bestehende Aufrufer behält `error.details.problems` außerdem `field`, `message`
und `type` mit Pfaden relativ zum Eingabeobjekt. Der Vertrag stammt aus der
aktuellen veröffentlichten Version oder bei `"mode": "test"` aus dem Draft.
Er gilt ebenso über WebSocket und MCP sowie beim Aufruf durch einen anderen
Workflow.

Die Felder **file** und **files** eines Triggers nehmen Dateien an, die mit dem Start
hochgeladen werden. `POST /api/v1/workflow-runs/with-files` ist multipart: `start` ist
der JSON-Body von oben als Zeichenfolge, und zu jedem `files`-Teil nennt ein
`fields`-Teil sein Feld, in derselben Reihenfolge.

Ein `file`-Feld nimmt eine Datei, ein
`files`-Feld bis zu 20. Jede Datei ist ein Dokument, eine Tabelle, Text oder ein Bild bis
`MAX_UPLOAD_SIZE_MB`, zusammen höchstens `WORKFLOW_RUN_MAX_FILE_BYTES`
(`413 FILE_QUOTA_EXCEEDED`), und wird eine der eigenen Dateien des Runs, die die
Run-Aufbewahrung mit ihnen entfernt. Eine Datei für ein Feld, das keine nimmt, oder eine
zu viel ergibt `422 WORKFLOW_RUN_INPUT_INVALID`; ein in `input` geschriebener Verweis für
ein Dateifeld wird mit `file_not_supplied` abgewiesen.

```bash
curl -X POST "$BASE/api/v1/workflow-runs/with-files" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -F "start={\"workflow_id\": \"$WORKFLOW_ID\", \"input\": {\"brief\": \"Quote it\"}}" \
  -F "fields=contract" -F "files=@contract.pdf"
```

`deadline_seconds` (bis zu dreißig Tage) setzt eine Deadline, die jedes Mal
geprüft wird, bevor ein Knoten ausgeführt wird: Der erste nach Ablauf fällige
Knoten lässt den Run mit `DEADLINE_EXCEEDED` fehlschlagen, während ein bereits
laufender Knoten oder ein Run, der auf eine Freigabe wartet, davon nicht
unterbrochen wird. Die
Route ist wie die Agent-Run-Route je Aufrufer begrenzt und antwortet jenseits des
Kontingents mit `429` und `Retry-After`.

`GET /api/v1/workflow-runs/{id}` liefert Status, `spent_cost`, `error` und, sobald sein Knoten [`core.output`](reference/workflow-nodes.md#core-output) gelaufen ist, `output` des
Runs, und `POST /api/v1/workflow-runs/{id}/cancel` stoppt ihn. `GET
/api/v1/workflow-runs/{id}/events?after=<cursor>` liefert den Ereignisstrom des
Runs, älteste zuerst, mit einem `next_cursor`, den Sie als `after` zurückgeben:
Er bleibt gleich, solange nichts Neueres existiert, sodass Abfragen damit einem
laufenden Run folgen. Wer was davon darf, steht unter
[Berechtigungen](permissions.md#workflow-runs).

`GET /api/v1/workflow-runs/{id}/nodes` listet jeden Schritt, den der Run gemacht
hat, Schleifeniterationen eingeschlossen, jeden mit seinem `scope_path`, Status,
seinen Versuchen, Kosten und dem typisierten Fehler, mit dem er zuletzt
fehlschlug, und `GET /api/v1/workflow-runs/{id}/graph` liefert den Graphen, den der
Run ausführt: den seiner Version oder den Draft-Snapshot eines Test-Runs.

### Das Log eines Workflows lesen { #reading-a-workflows-log }

Die Zeilen, die die [Quick Logs](workflows.md#the-logs-page) eines Workflows geschrieben
haben, lassen sich von außerhalb der Konsole lesen - mit einem Skript, einer
Tabellenkalkulation oder einem Dashboard-Werkzeug wie Grafana oder Metabase - mit einem
Organisations-API-Schlüssel, der `workflows:view` besitzt.

Ein Schlüssel liest die Zeilen der Runs öffentlichen Ursprungs, auch der von Schlüsseln
gestarteten: gestartet von einem beliebigen Organisationsschlüssel, von außen (Webhook,
Formular, Kanalnachricht, Gmail, Outlook, GitHub) und jeder Run in einer Kette, die ein
solcher begonnen hat. Zeilen von Runs, die ein Mitglied, ein Zeitplan, ein
Tabelleneintrag, ein Chat, ein Agent oder eine App gestartet hat, fehlen, daher ist das
Log eines Zeitplan-Workflows über einen Schlüssel leer und seine Zahlen weichen von der
Konsole ab. Ein Workflow einer anderen Organisation oder einer, den das Mitglied des
Schlüssels nicht ansehen darf, antwortet mit `404`; ein Schlüssel ohne `workflows:view`
wird abgewiesen.

```bash
# Die neuesten Zeilen, je 100 (so viel passt auf eine Seite); Test-Runs bleiben außen vor
curl "$BASE/api/v1/workflows/$WORKFLOW_ID/logs?outcome=error&from=2026-10-01T00:00:00Z&limit=100" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID"

# Wie viele Zeilen jeder Tag je Ergebnis hinterließ, über die letzten 30 Tage in Warschauer Tagen
curl "$BASE/api/v1/workflows/$WORKFLOW_ID/logs/summary?days=30&tz=Europe/Warsaw" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID"
```

`GET /api/v1/workflows/{id}/logs` listet die neuesten zuerst - nach `created_at`, dann
nach `seq`, der Position, die eine Zeile beim Schreiben im Log erhielt. Einschränken
lässt sich mit `node_instance_id` (ein Schritt), `outcome` (ein Port oder `error`; wiederholt, um einen von mehreren zu treffen, und eine
Zeile, die über mehrere Ports ging, passt zu jedem davon), `run`
(eine Run-ID oder ihre ersten 4 oder mehr Zeichen), `q` (Text in der Nachricht) und dem
Zeitfenster `from` (einschließlich) und `to` (ausschließlich); `include_test=true` nimmt
die Zeilen von Test-Runs hinzu. `skip` und `limit` blättern - `limit` höchstens 100 -,
und `total` zählt alle passenden Zeilen, ein Client blättert also, bis `skip` ihn erreicht.

`GET /api/v1/workflows/{id}/logs/summary` liefert, was ein Diagramm braucht: für die
letzten `days` Tage (7, 30 oder 90, heute eingeschlossen) einen Eintrag pro Tag, der
älteste zuerst, mit der Anzahl je Ergebnis; ein Tag ohne Zeilen ist trotzdem vorhanden.
`tz`, ein IANA-Name, bestimmt, wessen Tage gezählt werden, standardmäßig UTC; die übrigen
Filter sind die der Liste. Um es in ein Dashboard-Werkzeug zu holen, die Route als
JSON-Datenquelle angeben, den Schlüssel als Bearer-Header mitschicken und `by_day` lesen.

```bash
# Fehler und Timeouts pro Tag über einen Monat: eine JSON-Datenquelle für ein Dashboard-Panel
curl "$BASE/api/v1/workflows/$WORKFLOW_ID/logs/summary?days=30&outcome=error&outcome=timeout" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID"
```

`GET /api/v1/workflow-runs/{id}/logs` listet die Zeilen eines Runs, die älteste zuerst
nach `seq` (`limit` bis 500), und `GET /api/v1/workflow-logs` die neuesten Zeilen aller
Workflows, die der Schlüssel ansehen darf, jede mit dem Namen ihres Workflows, dazu wie
viele Zeilen jedes Ergebnis in den letzten 24 Stunden hinterließ. Die Alarmregeln auf
einem Log gehören nicht zur öffentlichen API.

### Einen Workflow exportieren und importieren { #exporting-and-importing-a-workflow }

`GET /api/v1/workflows/{id}/export` (`workflows:view`) gibt den Entwurf als
portable Datei zurück: `name`, `description`, `tags`, `settings`, `graph` und
`unresolved`, Schritt und Feld jeder weggelassenen Ressourcenbindung. Sie enthält
keine ID dieses Deployments und keinen Secret-Wert. `POST /api/v1/workflows/import`
(`workflows:create`) nimmt diese Datei und antwortet mit `201`, dem neuen Entwurf
`workflow` und seinen `unresolved`-Bindungen; ein Graph, der sich nicht parsen
lässt oder einen Schritt nennt, den dieses Deployment nicht hat, ist ein `400`, und
nichts entsteht.

### Einem Run über einen WebSocket folgen { #following-a-run-over-a-websocket }

`/api/v1/ws/workflow-runs?organization_id=<org>` authentifiziert sich wie der Socket
des Chats, mit dem Access Token als Subprotokoll `access_token.<token>`. Sende
`{"type": "start", "workflow_id": ..., "input": {...}}`, um einen Run zu starten,
oder `{"type": "attach", "run_id": ..., "after": <cursor>}`, um einem zu folgen. Der
Server sendet `{"type": "run", "run": {...}}`, wenn er zu folgen beginnt, und erneut,
wenn der Run endet, und `{"type": "event", "event": {...}, "cursor": ...}` für jedes
Ereignis dazwischen. Ein abgelehnter Frame bekommt `{"type": "error", "code": ...,
"message": ...}`, und eine widerrufene Sitzung schließt den Socket mit `4001`. Ein
Socket folgt einem Run; ein neuer Frame ersetzt den Run, dem er gefolgt ist.

Ein `start`-Frame verbraucht dasselbe Kontingent pro Minute wie `POST /workflow-runs` und
bekommt darüber hinaus `RATE_LIMIT_EXCEEDED`.

### Webhooks und Zeitpläne { #workflow-webhooks-and-schedules }

Webhook- und GitHub-Zustellungs-IDs überleben die Aufbewahrung von Ausführungsinhalten als minimale, zur Exposition und Organisation gehörende Tombstones. Ein Duplikat liefert weiterhin die ursprüngliche Ausführungs-UUID; Status und frühere Webhook-Antwort können bereits gelöscht sein. Das Löschen der Exposition oder Organisation beendet diese Deduplizierung. Die Migration `0230_webhook_delivery_tombstones.py` stellt bereits gelöschte Claims nicht wieder her; ein Downgrade entfernt verwaiste Tombstones vor Wiederherstellung des alten kaskadierenden Fremdschlüssels.

Die Veröffentlichung automatischer Trigger und Änderungen ihrer Ausführungsrechte erfordern eine Mitgliedssitzung (`403` für Organisations-API-Schlüssel). Schlüssel dürfen manuelle Workflows veröffentlichen, Ausführungen innerhalb ihrer Scopes starten und Expositionen pausieren, aber nicht aktivieren, Geheimnisse/Formularlinks rotieren, Zeitpläne ändern oder eine neue Fehler-Workflow-Identität wählen. Diese Vorgänge hinterlegen Benutzerrechte für spätere Ereignisse.

Öffentliche Workflow-Formulare erzwingen das Eingabebyte-Limit beim Lesen des Anforderungsstroms, vor JSON-Parsing und Tokenprüfung. Zu große deklarierte oder in Chunks gesendete Inhalte liefern `413`; fehlerhaftes JSON und ungültige Formularfelder liefern `422`. Jeder Eintrag von `details.problems` einer `422` ist `{field, message, type}`, wobei `type` der eigene Fehlertyp des Validators ist (`missing`, `int_type`, `extra_forbidden`, ...), sodass ein Formular je Antwort sagen kann, was es brauchte.

Ein Workflow, dessen Trigger-Knoten ein Webhook oder ein Zeitplan ist, erhält seine
Exposure, wenn diese Version veröffentlicht wird, und die Antwort der
Veröffentlichung trägt sie als `exposure`. Das Signatur-Secret eines Webhooks steht im
`webhook_secret` der Veröffentlichung, die ihn zum ersten Mal einschaltet, und
nirgendwo sonst. `GET /api/v1/workflows/{id}/exposure` liest sie zurück, oder `null`
für einen Workflow, der anders startet. `PATCH .../exposures/{exposure_id}` mit
`{"is_active": false}` pausiert sie, und `POST .../exposures/{exposure_id}/rotate-secret`
ersetzt das Secret eines Webhooks und gibt das neue einmal zurück. Beide verlangen
`workflows:edit` und `workflows:run` auf dem Workflow. Die `webhook_url` eines
Webhooks ist die Adresse, an die der Absender zustellt:

```bash
BODY='{"lead": 42}'
SIGNATURE="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | cut -d' ' -f2)"
curl -X POST "$WEBHOOK_URL" \
  -H "X-Signature-256: $SIGNATURE" \
  -H "X-Delivery-Id: lead-42" \
  -H "Content-Type: application/json" \
  -d "$BODY"
```

Es antwortet mit `202` und `{"run_id": ..., "duplicate": false}`, sobald der Run
zugelassen ist, und wartet nie auf den Run selbst. Eine bereits zugelassene
Zustellungs-ID antwortet mit `"duplicate": true` und der ID des ersten Runs, ebenso
dieselbe signierte Anfrage unter einer anderen ID innerhalb von 24 Stunden. Eine
Signatur, die sich nicht verifizieren lässt, ist ein `403`, eine Zustellung ohne ID
oder mit einem Body, der kein JSON-Objekt ist, ein `400`, und ein pausierter oder
unbekannter Webhook ein `404`.

Ein Graph mit einem Schritt [Respond to webhook](reference/workflow-nodes.md#webhook-respond)
antwortet stattdessen mit dessen Status, Headern und JSON-Body, und eine
Wiederholung der Zustellung bekommt dieselbe Antwort. Die Anfrage wartet höchstens
`WORKFLOW_WEBHOOK_RESPONSE_TIMEOUT_SECONDS` darauf und antwortet dann wie oben mit
`202`; ein Run, der vor der Antwort fehlschlägt, abgebrochen wird oder sein Budget
aufbraucht, ist ein `500` `WORKFLOW_WEBHOOK_UNANSWERED` mit dem Run.

Vor der Veröffentlichung öffnet `POST /api/v1/workflows/{id}/webhook-test`
(`workflows:edit`) eine Test-URL für den Entwurf, zurückgegeben als `url` mit dem
`test_token` darin und für zwei Minuten für einen Aufruf offen. Der Aufruf braucht keine
Signatur, wird mit `{"captured": true}` beantwortet und startet keinen Run.
`GET .../webhook-test/{token}` liest `state` (`listening`, `caught` oder `expired`)
und die empfangene `delivery` zurück.

Abgelaufene interne und OAuth-Schlüssel bleiben gespeichert, solange ein Workflow, eine Evaluation, ein Verbesserungslauf, eine Autorenanfrage, eine Skill-Prüfung, eine Fallgenerierung oder ein wartender oder laufender Hintergrundjob sie benötigt. Nach Abschluss darf die reguläre Bereinigung sie entfernen.

## Mit Tabellen arbeiten { #working-with-tables }

Die `values` eines Datensatzes sind nach Spalten-id geschlüsselt; `GET
/api/v1/tables/{id}` listet die Spalten. Jeder Schreibzugriff nimmt einen
`Idempotency-Key`: Eine Wiederholung mit demselben Schlüssel und Body antwortet mit dem
Ergebnis des ersten Schreibzugriffs und `Idempotent-Replayed: true`, statt erneut zu
schreiben, und derselbe Schlüssel mit anderem Body ist `422`.

```bash
curl -X POST "$BASE/api/v1/tables/$TABLE_ID/records" \
  -H "Authorization: Bearer $TOKEN" \
  -H "X-Organization-Id: $ORG_ID" \
  -H "Idempotency-Key: lead-ada-2026-09-29" \
  -H "Content-Type: application/json" \
  -d '{"external_id": "ada@example.com", "values": {"'"$EMAIL_COLUMN"'": "ada@example.com"}}'
```

`PATCH .../records/{record_id}` ändert einige Zellen und braucht die
`expected_revision`, die Sie zuletzt gelesen haben; eine veraltete ist `409
REVISION_CONFLICT`. `PUT .../records/by-external-id/{external_id}` legt den Datensatz
an oder aktualisiert ihn, mit `expected_revision`, sobald er existiert. `POST
.../records/query` filtert, durchsucht und sortiert seitenweise, und `POST
.../records/count` sagt, wie viele Datensätze dieselben Filter und dieselbe Suche
treffen, höchstens 100.000.

Ein Workflow, dessen Trigger-Knoten **Table record** ist, läuft nach der
Veröffentlichung für die Datensätze seiner Tabelle, die hinzugefügt, geändert oder
gelöscht werden - je nachdem, was sein Trigger nennt. `GET
.../triggers` listet die Workflows, die mit einer Tabelle starten, `PATCH
.../triggers/{trigger_id}` mit `{"is_active": false}` pausiert einen, und `GET
.../triggers/{trigger_id}/admissions` listet, was er über jeden Datensatz entschieden
hat. Siehe [Trigger](virtual-tables.md#triggers).

## Agents über A2A { #agents-over-a2a }

Ein Agent, den seine Organisation über A2A anbietet, beantwortet JSON-RPC unter
`POST /api/v1/a2a/{agent_id}`, mit denselben Keys wie `/run`; seine Agent Card liegt
unter `GET /api/v1/a2a/{agent_id}/.well-known/agent-card.json` und braucht keinen.
`PUT /api/v1/agents/{id}/a2a` mit `{"enabled": true}` schaltet es ein, für einen
Aufrufer mit `agents:publish` auf diesem Agent.

```bash
curl -X POST "$BASE/api/v1/a2a/$AGENT_ID" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"jsonrpc": "2.0", "id": 1, "method": "message/send",
       "params": {"message": {"role": "user", "messageId": "m1",
                              "parts": [{"kind": "text", "text": "Review clause 7"}]}}}'
```

Die Antwort ist ein `Task`, dessen ID die des Runs ist und dessen `contextId` das
Gespräch fortsetzt. `tasks/get` liest einen erneut. Den Rest beschreiben die
[Kanäle](channels.md#a2a).

Remote Agents, an die diese Organisation delegiert, werden unter
`/api/v1/external-agents` registriert: `GET` listet sie (`agents:view`); `POST` mit
einer `card_url`, optional einem `slug` und optional der `secret_id` eines API-Keys
liest die Karte und registriert ihn, und `POST /{id}/refresh` liest sie erneut;
`DELETE /{id}` entfernt einen (`agents:edit` für alle drei).

## Die ML-Dienste { #the-ml-services }

Vier Dienste der Plattform antworten für sich allein, ohne Unterhaltung und ohne
Agent dahinter: Dokumentanalyse, OCR, Spracherkennung und Erkennung
personenbezogener Daten. Sie hängen an `ml:invoke` statt an `agents:run`, und
[Die ML-Dienste](ml-services.md) ist ihre Referenz.

```bash
curl -X POST "$BASE/api/v1/ml/privacy/pii" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"text": "write to ada@example.com"}'
```

## Beispiele Schritt für Schritt { #worked-examples }

Jedes läuft mit einem Organisationsschlüssel in `$AGENTICOS_KEY` und dem Ursprung
der API in `$BASE`. Erstellen Sie den Schlüssel unter **Einstellungen → API** mit den Berechtigungen, die das Beispiel nennt; die Konsole zeigt
ihn einmal.

**Ein Dokument in eine Wissensbasis legen und sie durchsuchen** — ein Schlüssel
mit `collections:view` und `collections:edit` (die Vorlage _Wissen einspeisen_).
Das Einlesen läuft im Hintergrund, eine Suche direkt nach dem Hochladen findet das
Dokument also womöglich noch nicht; `GET /api/v1/kb/$KB_ID/documents` zeigt seinen
Status, und `GET /api/v1/kb/$KB_ID/ingestion` antwortet `complete`, sobald keines
mehr verarbeitet wird.

```bash
# Find the knowledge base, upload a file into it, and search it.
curl "$BASE/api/v1/kb" -H "Authorization: Bearer $AGENTICOS_KEY"

curl -X POST "$BASE/api/v1/kb/$KB_ID/documents" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -F "file=@policy.pdf"

curl -X POST "$BASE/api/v1/rag/search" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d "{\"collection_name\": \"$COLLECTION_NAME\", \"query\": \"refund window\"}"
```

**Einen Agent ausführen und lesen, was er gekostet hat** — `agents:run` und
`runs:view`. Das Lesen des Runs liefert Status, Tokens und Kosten.

```bash
RUN_ID=$(curl -s -X POST "$BASE/api/v1/agents/$AGENT_ID/run" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Summarise this week'"'"'s tickets"}' | jq -r .run_id)

curl "$BASE/api/v1/runs/$RUN_ID" -H "Authorization: Bearer $AGENTICOS_KEY"
```

**Ein Mitglied einladen** — `members:manage`. Die Einladung geht per E-Mail; die
Antwort trägt ihr Token einmal, für einen Einladenden, dessen Mail nicht ankommt.

```bash
curl -X POST "$BASE/api/v1/orgs/$ORG_ID/invitations" \
  -H "Authorization: Bearer $AGENTICOS_KEY" \
  -H "Content-Type: application/json" \
  -d '{"email": "new.hire@example.com", "role": "member"}'
```

**Nur wiederholen, was am Limit scheiterte.** Ein `429` trägt `Retry-After`; jede
andere Ablehnung ist für diese Anfrage endgültig, und ein `401` heißt, dass der
Schlüssel weg ist — widerrufen, abgelaufen oder sein Aussteller entfernt —, eine
Wiederholung verbraucht also nur das Limit.

```python
import time

import httpx


def call(client: httpx.Client, method: str, path: str, **kwargs) -> httpx.Response:
    for _ in range(5):
        response = client.request(method, path, **kwargs)
        if response.status_code != 429:
            response.raise_for_status()
            return response
        time.sleep(int(response.headers.get("Retry-After", "60")))
    response.raise_for_status()
    return response


client = httpx.Client(
    base_url="https://agenticos.example.com/api/v1",
    headers={"Authorization": f"Bearer {KEY}"},
)
print(call(client, "GET", "/me/permissions").json())
```

## Streaming { #streaming }

Zwei WebSocket-Endpunkte, für zwei Zielgruppen.

- **`/api/v1/ws/agent`** — der authentifizierte, den die Konsole nutzt. Ein
  Frame mit `agent_id` führt diesen veröffentlichten Agent aus; ein Frame ohne
  sie erreicht den allgemeinen Assistenten. Die `conversation_id` eines Frames
  setzt diese Unterhaltung fort; `null` beginnt eine neue, und ein Frame ohne den
  Schlüssel setzt die fort, in die dieser Socket zuletzt geschrieben hat.
  Authentifizieren Sie sich mit dem
  Subprotokoll `access_token.<token>`, wobei das Token ein Sitzungs-JWT ist. Ein
  API-Schlüssel der Organisation wird hier abgelehnt: Ein Zug auf diesem Socket ist
  eine Person an der Tastatur, mit ihren persönlichen Verbindungen. Integrationen
  führen Agents über `POST /api/v1/agents/{id}/run` aus.
- **`/api/v1/embed/{public_key}/ws`** — der öffentliche hinter einem
  [Embed](channels.md), für einen Besucher, der kein Konto hat.

Beide streamen Token, sobald sie eintreffen (ein Agent mit Ausgabe-Guardrail streamt
Schritt für Schritt, siehe [Guardrails](reference/capabilities.md#guardrails)), und
beide erzeugen einen gewöhnlichen Run, mit derselben Buchführung wie alles andere.

Ein dritter, **`/api/v1/ws/events`**, hört nur zu. Über ihn
[hält eine offene Konsole mit Änderungen von anderswo Schritt](console.md#changes-made-elsewhere):
genauso authentifiziert, mit der Organisation in `?organization_id=`, sendet er
pro erfolgreichem Schreibvorgang über die öffentliche API in dieser Organisation
einen JSON-Frame — `resource`, `id`, `action` (`created`, `updated` oder
`deleted`), `surface` (`console`, `api_key`, `mcp` oder `assistant`) und wer ihn
ausgeführt hat — und nur für Zeilen, die der Aufrufer lesen darf. Änderungen,
die niemand geschrieben hat, kommen genauso an: `run` für einen Run, der seine
Zustände durchläuft, und `system` für die eigene geplante Arbeit der Plattform,
etwa einen Gruppierungslauf der Wissenslücken.

## Sprachanrufe { #voice-calls }

Ein [Sprachanruf](voice.md) hat ein eigenes Socket, weil ein Anruf keine
Schleife aus Runden ist: **`/api/v1/ws/voice`** für ein Mitglied und
**`/api/v1/embed/{public_key}/voice/ws`** für einen Besucher auf einem Widget
oder einer gehosteten Seite ([Zulassung](channels.md#the-call-socket)). Beide
sprechen dieselben Frames, definiert in `backend/app/schemas/voice.py`.

Das Socket der Konsole authentifiziert sich wie `/ws/agent`: das Token als
Eintrag `access_token.<JWT>` in `Sec-WebSocket-Protocol` (oder das
Same-Origin-Cookie), nie im Query-String, und die Organisation als
`?organization_id=`. Es schließt mit `4001` ohne gültige Session und mit `4003`,
wenn der Aufrufer kein Mitglied ist oder sich mit einem API-Schlüssel der
Organisation authentifiziert: Ein Anruf ist ein Mensch am Mikrofon, so wie ein
Chat-Turn ein Mensch an der Tastatur ist.

Das Embed-Socket schließt mit `4029`
jenseits eines Rate-Limits und mit `4003` bei jeder Ablehnung, die das Embed
betrifft. Jeder Heartbeat prüft die Session erneut, sodass ein Anruf eine
Abmeldung nicht überdauert.

**Der Client sendet** JSON-Frames und über das Relay auch binäres Audio:

| Frame | Felder | Wann |
| --- | --- | --- |
| `start` | `agent_id`, `conversation_id`, `sdp_offer` (WebRTC), `resume_of` und `resume_token` (eine Wiederverbindung), `context` (die Variablen eines Embeds) | Zuerst, innerhalb von 10 Sekunden |
| `approval` | `id`, `decision` (`approve` oder `deny`) | Entscheidung über eine Freigabe, auf die der Anruf wartet |
| `mute` | `muted` | Das Relay: das Mikrofon stummgeschaltet |
| `played` | `bytes` | Das Relay: wie viel vom Audio des Agents abgespielt wurde |
| `end` | --- | Auflegen |
| _binär_ | 16-Bit-PCM mit der Eingangsrate des Modells | Das Relay: das Audio des Anrufers |

**Der Server sendet:**

| Frame | Felder | Bedeutet |
| --- | --- | --- |
| `answer` | `sdp` | WebRTC: die Antwort des Providers für die Peer-Verbindung des Browsers |
| `ready` | `call_id`, `run_id`, `conversation_id`, `transport`, `input_sample_rate`, `output_sample_rate`, `cap_seconds`, `resume_token` | Der Anruf ist eingerichtet. `resume_token` wird nur hier gesendet, nur an diesen Anrufer; eine Wiederverbindung schickt es zurück |
| `state` | `state`: `connecting`, `listening`, `user_speaking`, `thinking`, `agent_speaking`, `interrupted`, `tool_running`, `awaiting_approval` | Wer spricht oder was der Agent gerade tut |
| `caption` | `role`, `turn_id`, `part` und eines von `delta` (anhängen), `text` (durch den bisher geprüften Text ersetzen) oder `final` | Ein Live-Untertitel |
| `turn_saved` | `message` | Eine abgeschlossene Runde, als die Nachricht, als die sie gespeichert wurde; sie ersetzt die Untertitel mit ihrer `turn_id` |
| `tool` | `name`, `status` (`running` oder `done`) | Ein Tool, das der Agent ausführt |
| `approval_required` | `id`, `tool`, `args`, `said`, `timeout_seconds` | Eine Freigabe für die Person im Anruf: die exakten Argumente und was von ihr verstanden wurde |
| `approval_unavailable` | `tool`, `args` | Ein Tool-Aufruf, den dieser Anrufer per Stimme nicht freigeben kann |
| `approval_settled` | `id`, `outcome` (`approved`, `denied` oder `expired`) | Wie eine Freigabe ausgegangen ist |
| `notice` | `kind`, `message` (optional) | Etwas, das in Worten zu sagen ist: ein Guardrail-Treffer, ein erreichtes Limit |
| `limit` | `seconds_left` | Die Zeit des Anrufs ist fast um |
| `clear_playback` | --- | Das Relay: das eingereihte Audio des Agents verwerfen |
| `ended` | `reason`, `message` | Der Anruf ist vorbei |
| _binär_ | 16-Bit-PCM mit der Ausgangsrate des Modells | Das Relay: das Audio des Agents |

**Ein Besucher eines Widgets oder einer gehosteten Seite erfährt weniger.** Sein
`ready` enthält kein `run_id`; `cap_seconds` ist das Limit des Anrufs - der
längste Anruf des Agents oder was von einem fortgesetzten Anruf übrig ist. Die
Tool-Frames folgen den Schaltern
`show_tool_steps` und `show_tool_results` des Embeds, wie die einer getippten
Antwort. Ohne Tool-Schritte wird kein `tool`-Frame gesendet, und
`tool_running` kommt als `thinking`. Ohne Tool-Ergebnisse kommt
`approval_unavailable` mit leeren `args`. Das `turn_saved` eines Besuchers
enthält, unabhängig von den Schaltern, nur `id`, `role`, `content`,
`interrupted` und `turn_id` der Nachricht: nie die IDs von Run, Agent oder
Version, nie ihre Kosten oder Tool-Aufrufe.

**Eine Wiederverbindung muss beweisen, dass ihr der Anruf gehört.** Ein `start`
mit `resume_of` muss auch das `resume_token` aus dem `ready` jener Verbindung
mitschicken. Ohne es oder mit einem falschen wird die Wiederverbindung als
`resume_refused` abgelehnt, und der genannte Anruf bleibt unberührt. Der Server
speichert nur einen Hash des Tokens. Ein Anruf, der schon aus 20 Verbindungen
besteht, wird nicht mehr fortgesetzt: Auch seine nächste Wiederverbindung wird
als `resume_refused` abgelehnt.

Ein Socket, das innerhalb von 10 Sekunden kein `start` sendet, bekommt `ended`
mit `no_start`. Ein Anruf, der nicht startet, antwortet mit `ended` und einem
stabilen `reason`: `no_agent`, `forbidden`, `not_configured`, `bad_offer`,
`data_channel`, `resume_refused`, `call_limit`, `not_priced`, `budget`, `busy`
oder `line_busy`, mit einer `message`, die sich gefahrlos anzeigen lässt.
`busy` kommt erst, nachdem ein Anruf, den dieselbe Person gerade aufgelegt hat,
bis zu vier Sekunden hatte, um zu enden. Ein Start, der aus irgendeinem
anderen Grund scheitert, antwortet mit `ended` und `error`.

Ein Besucher, der
als `not_configured`, `not_priced` oder `budget` abgelehnt wird oder dessen
Anruf als `budget` endet, bekommt stattdessen
`unavailable` mit der Meldung "Calls are not available right now.": Code und
vollständige Meldung sind Sache des Betreibers des Agents. Ein Anruf in eine archivierte Unterhaltung wird als `forbidden`
abgelehnt, so wie eine getippte Nachricht dorthin.

Ein Anruf, der gelaufen ist, endet mit `user`, `time_limit`, `budget`,
`disconnected`, `revoked`, `guardrail`, `shutdown` oder `error`; mit
`time_limit`, wenn er den längsten Anruf des Agents erreicht hat. Der Anruf eines Besuchers
endet mit `revoked`, wenn sein Embed pausiert wird, seine Anrufe abgeschaltet
werden oder es auf einen anderen Agent zeigt. Kein Frame trägt je Zugangsdaten
eines Providers.

Fünf HTTP-Routen gehören dazu:

| Route | Gate | Antwortet |
| --- | --- | --- |
| `GET /api/v1/agents/{agent_id}/voice` | `agents:run` auf diesem Agent, ein Grant eingeschlossen; sonst `404` | Ob ein Anruf starten würde, warum nicht (`no_voice`, `not_offered` oder `no_key`), der Transport und der längste Anruf |
| `POST /api/v1/agents/{agent_id}/voice/preview` | `agents:edit` auf diesem Agent, ein Grant eingeschlossen; sonst `404` | Die Stimme aus dem Entwurf des Abschnitts „Stimme“, die einen festen Satz sagt, als `audio/wav`. Pro Stimme und Sprache im Cache; `RATE_LIMIT_VOICE_PREVIEW_PER_MINUTE` pro Person |
| `GET /api/v1/providers/realtime-models` | `agents:view` | Der Realtime-Katalog, aus dem der Abschnitt Stimme auswählt |
| `GET /api/v1/voice/usage?start=…&end=…` | `runs:view` | Anrufsekunden und Anrufe für Anrufe, die zu oder nach `start` und vor `end` begonnen haben, nach Agent (die Anrufe eines gelöschten Agents als eine Zeile ohne ID oder Namen). Ein `end`, das nicht nach `start` liegt, wird mit `422` abgelehnt |
| `GET /api/v1/runs?modality=voice` | `runs:view` | Nur Anrufe (`text` nur für getippte Runs); ein Anruf, der sich neu verbunden hat, ist eine Zeile mit `voice_chain`, alle Verbindungen summiert |

Eine Freigabe, die zu einem laufenden Anruf gehört, wird im Anruf entschieden:
`POST /api/v1/approvals/{id}` lehnt sie mit `400` ab.

## Fehler { #errors }

Überall ein Umschlag:

```json
{
  "error": {
    "code": "NOT_FOUND",
    "message": "Agent not found",
    "details": { "agent_id": "..." }
  }
}
```

`details` trägt Werte statt Zeilen, nennt also das Feld, das eine Ablehnung
erklärt, und nie einen Datenbankeintrag. Geht eine Ablehnung um etwas, das der
Aufrufer eingereicht hat, ist `details.fields` eine Liste aus
`{field, message}` — und genau das lässt ein Formular die Eingabe markieren,
statt einen Satz zu zeigen, für den jemand die Seite erneut absuchen muss.

Ein `401` trägt `WWW-Authenticate: Bearer`. Ein Lesezugriff über Tenant-Grenzen
hinweg antwortet mit `404`, nicht mit `403`, aus dem oben genannten Grund. Ein
`403` mit `STEP_UP_REQUIRED` bittet die Person, [zu bestätigen, dass sie es
ist](#confirming-its-you), und es erneut zu versuchen.

**Ein Run, der begann und dann scheiterte, nennt sich selbst.**
`POST /agents/{id}/run` antwortet `502` mit `MODEL_CALL_FAILED`, wenn der
Modellanbieter die Anfrage abgelehnt oder nicht abgeschlossen hat, und `500` mit
`RUN_FAILED` bei jedem anderen Fehler, nachdem der Run begonnen hatte - ein
Fallback, dessen Modelle alle scheiterten, zählt als Fehler des Modells. Beide
tragen `details.run_id` und `details.status`, dazu `details.conversation_id`, wenn
der Run in eine Unterhaltung schrieb, damit ein erneuter Versuch diesen Thread
fortsetzt statt einen neuen zu öffnen, und `message` sagt den Grund in
den Worten der Plattform statt in der rohen Antwort des Anbieters. Der Run ist
als fehlgeschlagen erfasst, mit dem, was er verbraucht hat, sodass
`GET /api/v1/runs/{run_id}` ihn liest; die Anfrage erneut zu senden startet einen
neuen Run.

## Wiederholungen, Idempotenz und Revisionen { #retries-idempotency-and-revisions }

v1 hat keine Revisions-Vorbedingungen: kein `ETag`, kein `If-Match`. Ein
Schreibzugriff wird angewendet, wenn er ankommt, und der letzte gewinnt.
`Idempotency-Key` wird auf einer Route beachtet, dem asynchronen Run.

- **`GET`, `PUT` und `DELETE` lassen sich gefahrlos wiederholen.** Zweimal lesen
  liest zweimal; etwas zu löschen, das schon weg ist, antwortet `404`, was eine
  Wiederholung als erledigt werten kann.
- **`PATCH` lässt sich mit demselben Body wiederholen**, und nur dann: Zwei
  Clients, die ein Feld ändern, überschreiben einander, statt zu kollidieren.
- **`POST` nicht.** Ein wiederholtes `POST /agents/{id}/run` startet einen
  zweiten Run und wird wie einer abgerechnet; ein wiederholtes Anlegen erzeugt
  eine zweite Zeile. Nach einem Timeout oder einer abgebrochenen Verbindung
  schauen Sie nach, bevor Sie wiederholen: `GET /api/v1/runs?agent_id=…&surface=api`
  listet die Runs, neueste zuerst, und ein Listenabruf findet eine Zeile, die der
  erste Versuch doch angelegt hat.
- **Ein asynchroner Run schon, mit einem `Idempotency-Key`.** Senden Sie
  `Prefer: respond-async` und einen Schlüssel Ihrer Wahl, höchstens 255 Zeichen,
  und eine Wiederholung mit demselben Schlüssel und demselben Body antwortet mit
  derselben Run-Anfrage, in welchem Zustand sie auch ist. Derselbe Schlüssel mit
  einem anderen Body ist ein `409`, nie ein zweiter Run. Schlüssel gelten pro
  Organisation. Ein synchroner Aufruf mit dem Header wird mit `400` abgelehnt,
  statt glauben zu lassen, eine Wiederholung sei sicher.
- **`429` ist die einzige Ablehnung zum Wiederholen**, nach dem `Retry-After`,
  das sie trägt. Jedes andere `4xx` ist für diese Anfrage endgültig.

## Konventionen { #conventions }

|  |  |
| --- | --- |
| Präfix | `/api/v1` |
| Anlegen | `POST`, `201` |
| Teilweises Aktualisieren | `PATCH` |
| Löschen | `DELETE`, `204`, kein Body |
| Seitenaufteilung | Query-Parameter `skip` (≥ 0) und `limit` (1–100); Listenantworten tragen `items` und `total` |
| Pfade | kebab-case |

## Stabilität, ehrlich gesagt { #stability-honestly }

**Die öffentliche API hat ein schriftliches Kompatibilitätsversprechen, der Rest
von `/api/v1` nicht.** Die Routen, die ein API-Schlüssel aufrufen darf, stehen in
einem eigenen OpenAPI-Dokument unter **`/api/v1/public/openapi.json`**, das in
jeder Umgebung ausgeliefert wird. Innerhalb von v1 ist eine Änderung an einer
davon additiv — eine neue Route, ein neues optionales Feld, ein neues Antwortfeld
oder Enum-Wert —, und ein Client muss Antwortfelder ignorieren, die er nicht
kennt. Entfernen oder Umbenennen geschieht erst, nachdem es dort mindestens 90 Tage
als `deprecated` markiert und in den [Release Notes](release-notes.md) aufgeführt
war; eine Änderung, die so nicht geht, kommt in `/api/v2`, neben v1.

Die Konsole zeigt dasselbe Dokument als Seite: **Einstellungen → API → API-Referenz** listet jeden Endpunkt mit Parametern, Body, Antworten und einem fertigen `curl`-Aufruf.

Die erste Umbenennung nach dieser Regel sind Apps (#2071): Was Artefakte waren,
wird unter `/api/v1/apps` und `/api/v1/public/apps` ausgeliefert, und die alten
Pfade `/api/v1/artifacts` und `/api/v1/public/artifacts` antworten genauso,
markiert als `deprecated`, bis die 90 Tage um sind. Die Namen der Berechtigungen
(`artifacts:view`, `artifacts:edit`), die Namen der Tools und die Adressen, von
denen eine veröffentlichte Seite ausgeliefert wird, behalten ihre Namen.

Die eigenen Routen der Konsole haben kein solches Versprechen und ändern sich mit
der Konsole; ein Schlüssel kann sie nicht aufrufen. Eine Client-Bibliothek gibt es
noch nicht.

Was die öffentliche API noch nicht kann, damit niemand einen Client darauf baut:

- **Virtual Tables** sind nicht darin; eine Tabelle mit einem Schlüssel zu lesen
  und zu schreiben ist [#1795](https://github.com/vstorm-co/agenticos/issues/1795).
- **Kein Streaming für einen Schlüssel.** Der Chat-Socket nimmt nur die Session
  einer Person.
- **Keine Idempotenz-Schlüssel und keine Revisionen**, wie oben.

Der [Spec des Agents](reference/spec.md) hat sein eigenes Versprechen: Er ist
versioniert und bewegt sich nur vorwärts.

## Zusammenfassung { #recap }

- **`/docs`** auf dem Deployment ist die erzeugte Referenz; in der Produktion
  ist sie bewusst aus.
- Drei Wege hinein: **ein API-Schlüssel der Organisation, ein JWT oder das
  Cookie der Konsole**.
- Ein Schlüssel trägt die Befugnisse seines Ausstellers, **eingeschränkt auf
  seine Berechtigungen und die aktuelle Rolle des Ausstellers**, wird einmal
  angezeigt und funktioniert nur in der öffentlichen API.
- **Ein Schlüssel handelt in seiner eigenen Organisation; eine Sitzung liest
  `X-Organization-Id`** und fällt ohne ihn auf die Standard-, die persönliche
  oder die einzige Organisation zurück. Der falsche sieht aus wie eine fehlende
  Ressource.
- Einen Agent über HTTP auszuführen ist **derselbe Runner** — Budget, Freigabe
  und Audit gelten alle.
- Ein Skript holt sich seinen eigenen Schlüssel **ohne Browser** — anmelden,
  ausstellen, widerrufen — und `examples/public-api.sh` geht diesen Weg ganz.
- **Nur `429` lohnt eine Wiederholung**; ein `POST` ist nicht idempotent, also
  schauen Sie nach, bevor Sie ihn wiederholen - außer bei einem asynchronen Run
  mit `Idempotency-Key`.
- **`Prefer: respond-async`** macht aus einem Run ein `202` und eine Run-Anfrage
  zum Abfragen, ein langer Run hält also keine Verbindung offen.
- **Die öffentliche API steht in `/api/v1/public/openapi.json`** und ändert
  sich in v1 nur additiv, mit 90 Tagen Deprecation; ein SDK gibt es noch nicht.

Skills mit genehmigungspflichtigem Laden benötigen die Genehmigung in jedem Durchgang erneut; frühere Ladevorgänge umgehen diese Prüfung nicht.
