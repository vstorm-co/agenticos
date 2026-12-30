---
title: "Tool-Regeln"
description: "Verlangen Sie für einzelne Tools in allen Agents und Workflows der Organisation die Freigabe einer Person, oder verbieten Sie sie ganz."
source_sha: "856e6e472e19"
---

# Tool-Regeln { #tool-rules }

Der Autor eines Agents entscheidet, welche seiner Tools [auf eine Person
warten](governance.md#approvals). Eine Tool-Regel entscheidet das für die ganze
Organisation: „E-Mails nach außen brauchen immer eine Person“ oder „kein Agent löscht ein
Repository“. Sie gilt für jeden Agent und jeden Workflow, wer auch immer ihn gebaut hat,
und keine seiner Einstellungen hebt sie auf.

Eine Regel kann nur strenger machen. Sie sagt über ein Tool eines von zwei Dingen:

- **`ask`** - eine Person gibt jeden Aufruf frei.
- **`deny`** - der Aufruf wird abgelehnt. Niemand kann ihn freigeben, und nichts wird
  gesendet.

Treffen mehrere Regeln auf einen Aufruf zu, gewinnt `deny`.

## Eine Regel schreiben { #writing-a-rule }

Regeln werden über die API unter `/api/v1/tool-rules` verwaltet, von einem Mitglied mit
`tool_rules:manage`. Owner und Admins haben diese Berechtigung, und eine eigene Rolle kann
sie haben. Keine Voreinstellung eines API-Schlüssels enthält sie, auch nicht
**Vollzugriff** (Full access): Wählen Sie sie unter **Benutzerdefiniert** (Custom). Kein
Plattform-Tool schreibt Regeln, ein Agent kann seine eigenen Grenzen also nicht lockern.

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

Diese Regel fragt bei `send_email`, wenn eine Adresse in `to`, `cc` oder `bcc` außerhalb
von `acme.com` liegt. Eine Nachricht an einen Kollegen geht wie bisher hinaus.

`tool` nennt, worum es in der Regel geht:

| `source` | Was es nennt |
|---|---|
| `capability` | Ein Tool, das AgenticOS mitliefert, über `capability_id` und die Id des Tools. Ein Agent, der das Tool umbenennt, bleibt erfasst |
| `mcp` | Ein Tool eines MCP-Servers, über die `connection_id` der Organisation oder über den `catalog_key` eines Dienstes |
| `platform` | Ein Tool des [AgenticOS-MCP-Servers](mcp.md) |

Lassen Sie darin das Feld `tool` weg, um jedes Tool dieser Capability, dieses Servers oder
der Plattform zu erfassen. Eine solche Regel nimmt keine Bedingungen an. Eine
Organisation kann 200 Regeln haben.

`GET /api/v1/tool-rules/tools` listet, was eine Regel nennen kann: die Capabilities, die
gemeinsamen Verbindungen, die Sie nutzen dürfen, die Dienste aus dem Katalog und die
Plattform. Zu jedem Tool stehen die Argumente dabei, die eine Bedingung vergleichen kann.
Kein Server wird dabei nach seinen Tools gefragt, deshalb zeigt eine Verbindung, die
niemand getestet hat, keine. Eigene Verbindungen der Mitglieder stehen nicht in der Liste.

Bei `arguments_incomplete` kann ein Tool Argumente annehmen, die nicht in der Liste stehen:
Nichts beschreibt sie, oder das Schema des Tools ist zu lang, um es ganz aufzulisten, oder
enthält sich selbst. Eine Bedingung kann auch ein solches Argument nennen.

### Bedingungen { #conditions }

Die Regel greift, wenn jeder Eintrag in `when` zutrifft. Innerhalb eines Eintrags genügt
ein passendes Argument. Ein Punkt führt in ein Objekt hinein, und Listen werden ganz
durchlaufen: `message.recipients.address` liest die Adresse jedes Empfängers.

| `test` | Trifft zu, wenn |
|---|---|
| `emails_outside` | Eine Adresse zu keiner der genannten Domains gehört. `*.example.com` ist jede Subdomain. Eine Adresse in Anführungszeichen neben dem Namen eines Absenders zählt auch |
| `matches` | Ein Wert zu einem der Muster passt, Groß- und Kleinschreibung zählt nicht |
| `not_matches` | Ein Wert zu keinem der Muster passt, bei genauem Vergleich |

In einem Muster ist nur `*` besonders und steht für beliebigen Text.

Kann AgenticOS nicht feststellen, ob eine Bedingung zutrifft, greift die Regel. Das gilt
auch für eine Nachricht ohne Empfänger bei `emails_outside`: Eine Antwort kann ihre
Empfänger aus dem Thread übernehmen. Es gilt ebenso für einen Aufruf, bei dem zu viel zu
vergleichen ist, etwa ein sehr langer Text oder eine sehr lange Liste.

!!! warning "Um Adressen zu begrenzen, nennen Sie die erlaubten"

    `matches` auf einer URL ist eine Liste des Verbotenen, und eine Adresse lässt sich auf
    viele Arten schreiben. Nutzen Sie `not_matches` mit den Adressen, die Sie erlauben,
    beginnen Sie jede mit `https://` und schließen Sie den Host mit einem Schrägstrich ab:
    `https://acme.com/*`. Ohne diesen Schrägstrich erlaubt `https://acme.com*` auch
    `acme.com.other.com`.

- Im Host eines `not_matches`-Musters ist `*` nur ein Teil des Hosts, deshalb erlaubt
  `https://*.acme.com/*` nicht `https://other.com/a.acme.com/`.
- Ein Muster ohne `https://` wird mit einer URL ab ihrem Host verglichen. Ein Muster mit
  `https://` erfasst `http://` nicht.
- Nimmt ein Tool Adressen ohne `https://` an, sehen sie wie gewöhnlicher Text aus, und ein
  Muster vergleicht sie als Text.

### Welche Server eine Regel erreicht { #which-server-a-rule-reaches }

Eine Regel über einen MCP-Server folgt dem Server, nicht dem Namen der Verbindung. Sie
erfasst auch andere Verbindungen zu diesem Server, die eigenen Konten der Mitglieder
eingeschlossen.

- **Ein Tool** ist in jeder Verbindung zum selben Host und Port erfasst.
- **Ein ganzer Server** erfasst jedes Tool unter derselben Adresse. Die Endungen `/mcp`
  und `/sse` sind eine Adresse. Unter einem anderen Pfad des Hosts erfasst die Regel die
  Tools, die der Server beim Schreiben der Regel hatte oder jetzt hat, denn ein
  Firmen-Gateway kann unter verschiedenen Pfaden verschiedene Systeme anbieten. Sie
  erfasst alle, wenn diese Liste nicht bekannt ist oder wenn der Host zu einem Dienst des
  eingebauten Katalogs gehört.
- **Ein Dienst aus dem Katalog** (`catalog_key`) erfasst jedes Konto bei diesem Dienst und
  einen von Hand hinzugefügten Server unter dessen Host.

Eine Regel merkt sich, wo ihr Server war. Richtet jemand die Verbindung woandershin, sind
beide Adressen erfasst. Die Regel behält die letzten 50 und die erste immer: die Adresse,
für die sie geschrieben wurde, oder, bei einem Dienst ohne Adresse im Katalog, die erste,
die eine gemeinsame Verbindung verlassen hat. War eine Adresse ein Versehen, löschen Sie
die Regel und schreiben Sie sie neu.

Manche Dienste haben keine feste Adresse, etwa GitLab oder Snowflake. Dort nimmt die Regel
die Adressen der gemeinsamen Verbindungen der Organisation zu diesem Dienst. Ohne
gemeinsame Verbindung und ohne eigenen veröffentlichten Server ist ein Server, den jemand
von Hand hinzufügt, **nicht** erfasst.

Ein eigener Server, den Sie als Dienst veröffentlicht haben, zählt für eine Regel über
eine einzelne Verbindung nicht als Katalog-Host, denn er kann hinter einem Gateway stehen.
Eine Regel über seinen `catalog_key` erfasst den ganzen Host.

!!! note "Zwei Dinge, die eine Regel nicht sieht"

    Derselbe Server unter einer anderen Domain ist für eine Regel ein anderer Server. Und
    benennt ein Server sein Tool um, findet die Regel es nicht mehr: Die Liste
    kennzeichnet sie dann mit `tool_unknown`.

### Warnungen in der Liste { #warnings-in-the-list }

Eine Regel wird auch gespeichert, wenn etwas an ihr nicht geprüft werden konnte, und die
Liste sagt, was:

| Warnung | Bedeutung |
|---|---|
| `server_removed` | Die Verbindung wurde gelöscht. Die Regel erfasst weiterhin andere Verbindungen zu diesem Server |
| `tool_unknown` | Der Server hat dieses Tool nicht gelistet. Die Regel bleibt, denn ein anderes Konto auf demselben Server kann es haben |
| `tool_unchecked` | Die Tools des Servers sind nicht bekannt. Testen Sie die Verbindung, um den Namen zu prüfen. Eine Regel über einen ganzen Server, die vor dem ersten Test geschrieben wurde, erfasst den ganzen Host, auch später |
| `argument_unknown` | Das Tool hat ein Argument nicht mehr, das die Regel nennt, also engt diese Bedingung die Regel nicht ein |
| `arguments_unchecked` | Das Tool beschreibt seine Argumente nicht, oder sein Schema ist zu lang zum Lesen, also wurden ihre Namen nicht geprüft. Bei einem zu langen Schema engt die Bedingung die Regel nicht ein |
| `runs_locally` | Der Provider des Modells kann dieses Tool selbst ausführen. Die Regel lässt es AgenticOS ausführen, siehe [unten](#what-the-model-provider-runs) |

### Sehen, was eine Regel anhält, bevor Sie sie speichern { #before-you-save }

Eine Routine oder ein Workflow, der ein Tool ohne Rückfrage benutzt hat, hält an der Regel
an, sobald Sie sie speichern. Sehen Sie vorher nach, welche das sind:

- `POST /api/v1/tool-rules/preview` für eine neue Regel,
- `POST /api/v1/tool-rules/{id}/preview` für eine Änderung an einer Regel.

Senden Sie, was Sie speichern würden. Es wird nichts geschrieben. Die Antwort listet in
`items` jede aktive Routine und jeden veröffentlichten Workflow, der das Tool heute ohne
Rückfrage benutzt. Was schon fragt, fehlt, weil die Regel dort nichts ändert. Die
Bedingungen werden mit keinem Aufruf verglichen, deshalb steht in der Liste auch, wessen
Aufrufe sie vielleicht nie erfüllen.

Damit ein Teil davon weiterläuft, nennen Sie diese Einträge beim Speichern in `keep`:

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

Jeder wird zu einer [Zustimmung](#standing-consent) von Ihnen, für die Sie dasselbe
brauchen wie für jede andere. `can_consent` sagt, ob Sie es haben. Ist ein Eintrag nicht
mehr so, wie Sie ihn gesehen haben, wird das Speichern mit 409 abgelehnt, nichts wird
geschrieben, und die Antwort nennt den Eintrag.

| In der Antwort | Bedeutung |
|---|---|
| `suggested` | `false`, wenn eine Zustimmung mehr laufen ließe als heute, weil manche Aufrufe jetzt fragen oder abgelehnt werden |
| `follows_published_agent` | Es läuft die veröffentlichte Version des Agents, eine Zustimmung gilt also auch für später geschriebene Anweisungen |
| `not_listed` | Wie viele es noch gibt. Eine Vorschau listet 500, und die Regel gilt auch für den Rest |
| `hidden` | Wie viele es noch gibt, die Sie nicht öffnen dürfen. Die Regel gilt für sie |
| `unlisted_accounts` | Bei wie vielen Konten auf dem Server die Tools nicht bekannt sind. Testen Sie deren Verbindungen und sehen Sie noch einmal nach, denn was sie benutzt, steht nicht in der Liste |

Eine Änderung an einer Regel beendet jede Zustimmung zu ihr. Die Vorschau einer Änderung
listet deshalb auch, was auf einer solchen Zustimmung läuft, und `keep` gibt ihm eine neue.

**Wer es erfährt.** Der Ersteller jeder Routine und die Person, die den jeweiligen Workflow
veröffentlicht hat, bekommen eine Benachrichtigung über das, was die Regel anhält, mit
höchstens fünf Namen. Hat die veröffentlichende Person die Organisation verlassen, bekommt
sie der Eigentümer des Workflows. Die Bedingungen der Regel zeigt sie nicht.

Liste und Benachrichtigungen umfassen nur Routinen und Workflows. Die Regel erfasst auch
Chats, Kanäle, Beobachtungen und Evals.

## Was eine Regel erfasst { #what-a-rule-holds }

- **Jeden Agent**, wo auch immer er läuft: Chat, Kanäle, Sprache, die API, Embeds,
  Routinen, Beobachtungen, Evals und [Code-Modus](governance.md#code-mode). Seine
  Delegaten auch.
- **Workflow-Schritte, die ein Tool aufrufen**:
  [**MCP-Tool aufrufen**](reference/workflow-nodes.md#mcp-call) (Call an MCP tool), auch
  mit der Freigabe auf **Nie** (Never), und die Schritte
  [verbundener Produkte](integrations.md) wie Gmail, Outlook, Slack, Teams oder Google
  Drive. Ein Tool, das ein [Python-Schritt](reference/workflow-nodes.md#python) aufruft,
  ist ebenso erfasst, und ebenso der Agent eines Agent-Schritts.
- **[Seiten von MCP Apps](mcp.md#pages-a-tool-comes-with)** in einer Unterhaltung, wenn sie
  Tools ihres Servers aufrufen. Die Seite selbst öffnet sich weiterhin.

Eine neue oder geänderte Regel erreicht einen laufenden Run innerhalb von etwa 10
Sekunden. Ein Workflow-Schritt liest die Regeln vor jedem Versuch.

### Was eine Regel nicht erfasst { #what-a-rule-does-not-hold }

Manche Workflow-Schritte handeln, ohne ein Tool aufzurufen, also kann keine Regel sie
nennen:

- **E-Mail, Chat und Benachrichtigungen** - `email.send`, `flow.await_reply`, `notification.send`,
  `outlook.message.mark` und die Schritte, die über einen
  [Kanal-Bot](reference/workflow-nodes.md#channels) in Slack, Teams, Telegram, Mattermost
  oder WhatsApp senden oder dessen Kanäle und Mitglieder lesen (`slack.message.send`,
  `teams.message.update` und die übrigen).
- **Das Web** - `http.request`, `http.download`, `http.upload` und `webhook.respond`.
- **Tabellen, Wissen und Gedächtnis** - jeder `table.*`-Schritt, `knowledge.add`,
  `knowledge.search` und `memory.observe`.
- **Dateien und Code** - die Schritte `file.*`, `convert.*`, `text.*` und `image.*`, die
  Code-Schritte selbst und was ein Skript in einer Sandbox tut.
- **Modelle** - die Schritte `ai.*` und `decide.*`.

Auch `workflow.run` ist nicht erfasst, der Workflow, den es startet, aber schon, von
denselben Regeln. Um die Schritte oben zu kontrollieren, setzen Sie einen Schritt
[**Freigabe anfordern**](reference/workflow-nodes.md#human-approval) (Ask for approval)
davor, oder begrenzen Sie, wer [Workflows bearbeiten](permissions.md) darf.

### Was der Provider des Modells ausführt { #what-the-model-provider-runs }

Manche Modelle durchsuchen das Web oder lesen eine Seite auf der Seite des Providers, wo
niemand gefragt werden könnte. Eine Regel über ein solches Tool lässt es stattdessen
AgenticOS ausführen. Sie müssen dafür nichts einrichten.

Eine Regel, die hinzukommt, während eine Antwort geschrieben wird, stoppt keine Suche, die
der Provider für diese Antwort ausführt. Sie wirkt ab der nächsten. Stoppen Sie den Run,
wenn Sie nicht warten können.

## Wer freigibt { #who-approves }

Nur ein Mitglied, das `approvals:decide` **im Moment der Entscheidung** hat. In einem
Workflow geht die Anfrage an die Freigebenden, die der Schritt nennt, oder an alle mit
dieser Berechtigung, wenn er niemanden nennt. Ein genannter Freigebender, der die
Berechtigung verloren hat, kann nicht mehr entscheiden.

Wird eine Regel geschrieben, während ein Schritt schon auf eine Antwort wartet, zählt die
Antwort für die Regel nur, wenn sie von jemandem mit der Berechtigung kommt. Sonst fragt der
Schritt noch einmal: die genannten Freigebenden, die die Berechtigung haben, oder, wenn
keiner von ihnen sie hat, alle, die sie haben.

Die Anfrage sagt, dass die Organisation sie verlangt. Die Antwort zählt einmal:

- Sie lässt sich nicht für den Chat merken, und ein Chat, der alles freigibt, hält hier
  trotzdem an.
- Ein [Freigabeprüfer](governance.md#approval-reviewer) oder ein anderer Agent kann sie
  nicht geben.
- In einem Sprachanruf entscheidet der Anrufer per Stimme, wenn er angemeldet ist und die
  Berechtigung hat. Sonst sagt der Agent, dass es dort nicht geht.
- Wo niemand gefragt werden kann, etwa wenn ein Delegat im Hintergrund arbeitet, wird der
  Aufruf abgelehnt.

Eine Anfrage in einem Workflow zeigt die ersten 4.000 Zeichen der Argumente und sagt es,
wenn es mehr sind. Ein `deny`, das nach der Freigabe geschrieben wurde, stoppt den Aufruf
trotzdem.

Ein abgelehnter Aufruf bricht keinen Run ab: Der Agent erfährt es und antwortet ohne ihn.
Ein Workflow-Schritt schlägt mit `TOOL_DENIED_BY_ORGANIZATION` fehl, was ein
[Fehlerzweig](reference/workflow-nodes.md#error-handling) behandeln kann.

## Eine Routine oder einen Workflow ohne Rückfrage laufen lassen { #standing-consent }

Eine Routine um 6 Uhr morgens hat niemanden, den sie fragen kann. Wer freigeben darf, kann
deshalb **einmal** zustimmen: einem Tool, in einer Routine oder in einer veröffentlichten
Version eines Workflows. Chats fragen immer.

| | Routine | Workflow |
|---|---|---|
| Die Zustimmung gilt für | Die Routine, wie sie jetzt ist | Eine veröffentlichte Version |
| Sie endet, wenn | Sich ändert, was die Routine tut | Eine neue Version veröffentlicht wird, die ihre eigene braucht |
| Wer die Liste sieht | Ihr Ersteller und ein Mitglied, das ihren Agent sehen darf und `approvals:decide` oder `tool_rules:manage` hat | Ein Mitglied, das den Workflow bearbeiten darf, oder ihn sehen darf und eine der beiden Berechtigungen hat |
| API | `/agents/{id}/triggers/{id}/rule-consents` | `/workflows/{id}/versions/{id}/rule-consents` |

Dafür braucht man `approvals:decide`, eine angemeldete Sitzung in der Konsole und die
Einstellung der Organisation, die [Freigaben im Voraus
erlaubt](governance.md#how-much-one-conversation-wants-to-be-asked). Ein API-Schlüssel oder
ein Agent kann nicht zustimmen. Jeder, der die Liste sieht, kann eine Zustimmung
zurücknehmen. Eine einmalige Erinnerung gehört allein ihrem Ersteller.

Eine Zustimmung beantwortet nur die Regel. Fragen auch der Autor des Agents, die Verbindung
oder der Workflow-Schritt, wartet der Aufruf weiterhin, und die Liste sagt, welche Schritte
das tun.

### In einem Workflow { #consent-in-a-workflow }

`GET /workflows/{id}/rule-consents` listet die Tools des Entwurfs, die eine Regel erfasst.
Senden Sie die, denen Sie zustimmen, beim Veröffentlichen als `rule_consents`, oder stimmen
Sie später bei der Version zu. Die Veröffentlichung gelingt ganz oder gar nicht: Kann eine
Zustimmung nicht gegeben werden, entsteht keine Version, und die Antwort nennt das Feld.
Ein Test-Run eines Entwurfs fragt immer.

- Ein Agent in einem Schritt läuft mit seinen eigenen Tools und denen seiner Delegaten.
  Folgt der Schritt der veröffentlichten Version seines Agents, gilt die Zustimmung auch
  für später geschriebene Anweisungen. Heften Sie die Version an, um beides zusammenzuhalten.
  Dasselbe gilt für eine Routine.
- Ein Python-Schritt kann ein MCP-Tool oder einen Agent erst wählen, wenn er läuft. Die
  Liste nennt solche Schritte unter `open_steps`, denn eine Zustimmung gilt auch für sie.
- Ein Workflow, den ein anderer startet, nutzt die Zustimmungen seiner eigenen Version.

!!! warning "Ein öffentlicher Workflow sendet, was Fremde schreiben"

    Ein Workflow hinter einem öffentlichen Link, einem Formular oder einem Webhook läuft
    ebenfalls mit seinen Zustimmungen. Er sendet dann ohne Rückfrage, was ein Fremder
    eingetippt hat. Setzen Sie bei wichtigen Tools `every_time` in der Regel.

`"every_time": true` lässt die Regel bei jedem Aufruf fragen, auch in Routinen und
Workflows. Keine Zustimmung wirkt dagegen, auch keine früher gegebene.

### Um eine Zustimmung bitten { #asking-for-a-consent }

Der Ersteller einer Routine oder wer einen Workflow bearbeitet, darf oft nicht zustimmen.
Er kann die bitten, die es dürfen: `POST` an die Adresse der Liste mit `/request` am Ende,
aus einer angemeldeten Sitzung in der Konsole. Alle, die `approvals:decide` haben und den
Agent oder den Workflow öffnen können, bekommen eine Benachrichtigung, die nennt, wer
bittet, um welche Tools es geht und um welche Routine oder welchen Workflow. Die
Bedingungen der Regel zeigt sie nicht. Wer eines der beiden Rechte verliert, sieht sie
nicht mehr.

Um dieselbe Liste wird einmal am Tag gebeten, und ein Mitglied kann 10-mal pro Stunde
bitten. Gibt es nichts, dem man zustimmen könnte, oder niemanden, den man bitten könnte,
wird die Bitte abgelehnt, und `reason` sagt, warum.

### Was eine Zustimmung beendet { #what-ends-a-consent }

- **Die Regel ändert sich**, egal wie, oder wird gelöscht.
- **Die Verbindung führt zu einem anderen Server.** Kehrt sie zum ersten zurück, zählt die
  Zustimmung wieder, außer jemand hat eine neue gegeben oder sie zurückgenommen. Ein neues
  Token oder ein anderes Konto auf demselben Server beendet eine Zustimmung **nicht**. Der
  [Audit-Trail](governance.md#audit) hält eine solche Änderung als
  `mcp_connection.updated` fest.
- **Die Organisation schaltet** Freigaben im Voraus **ab**. Werden sie wieder
  eingeschaltet, zählen die Zustimmungen wieder.

Sie endet nicht, wenn die Person geht, die sie gegeben hat. In einer
[Umgebung](environments.md) mit einer Testverbindung gilt eine Zustimmung für diese
Verbindung.

Die Liste zeigt den Host des Servers auch beim persönlichen Konto eines Erstellers, damit
die entscheidende Person weiß, wohin die Daten gehen. Den Namen des Kontos zeigt sie nicht.

Die [Zugriffsprüfung](governance.md#routine-access) der Routine sagt, welche persönlichen
Konten des Erstellers und welche ihrer Tools die Routine benutzen darf. Die anderen stehen
weder in der Liste noch in einer Vorschau, weil kein Lauf sie aufruft.

## Was festgehalten wird { #what-is-recorded }

Jede geschriebene, geänderte oder gelöschte Regel steht im
[Audit-Trail](governance.md#audit) (`tool_rule.created`, `tool_rule.updated`,
`tool_rule.deleted`), mit der ganzen Regel und bei einer Änderung auch mit der vorherigen.
Ebenso jede gegebene oder zurückgenommene Zustimmung (`tool_rule.consent_given`,
`tool_rule.consent_revoked`), mit dem Tool, dem Host des Servers und der Routine oder
Workflow-Version. Auch die Bitte um eine Zustimmung steht dort
(`tool_rule.consent_requested`), mit den Tools und der Zahl der gebetenen Personen.

Ein Aufruf, der auf einer Zustimmung beruht, erscheint bei den Freigaben, mit seinen
Argumenten und der Person, die zugestimmt hat. Dort steht auch der Aufruf eines Agents,
den eine Regel abgelehnt hat. Ebenso ein Aufruf, der zurückgehalten wurde, weil sich kurz
vor der Ausführung die Regeln geändert haben oder die Zustimmung zurückgenommen wurde.
Beide wurden nicht ausgeführt und nennen keine Person. Ein abgelehnter Workflow-Schritt
zeigt seinen Fehler im Run. Ein abgelehnter Aufruf aus der Seite einer MCP App wird der
Seite beantwortet und nicht festgehalten.
