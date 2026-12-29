---
source_sha: "f84c7a02189c"
---

# Der Agent-Spec { #the-agent-spec }

Der tragendste Typ der Plattform: der Builder bearbeitet ihn, die Datenbank
versioniert ihn, die Factory instanziiert ihn, und Kunden exportieren ihn als
YAML in ihre eigenen Git-Repositories.

Aus der Quelle generiert, weil die Begründung in den Docstrings steht — und
deshalb bleibt die generierte Felddokumentation unten englisch.

::: app.agents.spec.AgentSpec

## Variablen { #variables }

`{{name}}` in `instructions` wird zu Beginn jedes Runs ausgefüllt: mit einer
Systemvariable, die die Plattform kennt (Datum und Uhrzeit, die angemeldete
Person und ihre [Gruppen](../departments.md), die Organisation, der Agent, der
Kanal), oder mit einer der eigenen
`variables` des Agents. `time_zone` bestimmt, welche Uhr `{{current_time}}` liest.
Die Veröffentlichung lehnt einen Namen ab, der keines von beiden ist.

`{{platform_name}}` ist der unter Admin → Settings → Identity gesetzte Name oder
`AgenticOS`, wenn keiner gesetzt ist, und `{{channel}}` nennt die Web-Konsole damit
(„the AgenticOS console“). Siehe [was der Name des Deployments erreicht](../deployment.md#identity). Ein Agent, der
eine eigene Variable `platform_name` definiert, behält ihren Wert: Der Name wurde
erst zur Systemvariable, nachdem Agents ihn definieren konnten.

`{{language}}` ist die gespeicherte Kontosprache der Person, für die der Run ausgeführt wird, als Sprachname (English, Polish, German, Turkish, French, Dutch, Brazilian Portuguese, Ukrainian oder Bulgarian). Ohne Person oder unterstützte Präferenz gilt English; unbeaufsichtigte Runs übernehmen nicht die Sprache der veröffentlichenden Person.

Das Personenbriefing behandelt den Wert als Rückfall: Ausdrückliche Sprachvorgaben des Agenten und Benutzerwünsche behalten ihre Anweisungspriorität. Ansonsten folgt die Antwort der aktuellen Nachricht, bei Mehrdeutigkeit der bisherigen Gesprächssprache und erst danach der Kontopräferenz. Zitierte Quellen und Werkzeugausgaben legen die Antwortsprache nicht fest. Veröffentlichte Anweisungen bleiben unverändert: Prüfen und veröffentlichen Sie eine ältere AgenticOS-Kopie neu, die die Kontosprache ausdrücklich vorschreibt, wenn Sie diese gesprächsbezogene Vorgabe wünschen. Bewusste feste Sprachvorgaben anderer Agenten bleiben erhalten.

Vier Systemvariablen lesen den Zustand der Plattform statt der Anfrage, und ein Run liest
jede nur, wenn die Instruktionen seines eigenen Agents sie nennen:

| Variable | Inhalt |
|---|---|
| `{{automations}}` | Die Routinen und Watches dieses Agents, die die Person eingerichtet hat: Zeitplan, nächster Lauf, ob sie an, pausiert oder gestoppt sind, und der Fehler eines letzten Runs |
| `{{waiting_for_user}}` | Freigaben, die auf die Person warten, ihre ungelesenen Inbox-Karten und ihre heute fälligen oder überfälligen Aufgaben, in ihrer eigenen Zeitzone |
| `{{user_connections}}` | Die eigenen verbundenen Konten und MCP-Server der Person und die der Organisation, und ob jeder verbunden ist, eine Anmeldung braucht oder ausgeschaltet ist |
| `{{user_role}}` | Die Rolle der Person in der Organisation und die Berechtigungen, die sie ihr gibt, eingeengt durch die Scopes eines API-Keys |

Sie werden als die Person gelesen, mit ihren Berechtigungen, und nur dort eingesetzt, wo
allein die Person die Antwort liest: in ihrem eigenen Chat, einer Direktnachricht oder
ihrer eigenen geplanten Routine. Ein Gruppenchat, ein mit irgendwem oder per Link geteilter Chat, ein
Projektchat, ein Besucher, ein API-Key, ein Ereignis-Trigger und ein Lauf, der zitiert, was
andere geschrieben haben, etwa ein Agent, der eine Tabellenspalte füllt, bekommen eine Zeile,
dass der Zustand dort nicht gezeigt wird.

Eine Routine kann die Inbox nicht lesen, also sagt
ihr `{{waiting_for_user}}` das und nennt nur Aufgaben. Delegierte lesen dieselben Werte;
eine Zustandsvariable, die der eigene Agent des Runs nicht nennt, bleibt leer. Listen
enden nach zehn Einträgen und sagen, wie viele noch folgen. Ein Agent mit einer eigenen
Variable eines dieser Namen behält deren Wert.

::: app.agents.spec.PromptVariableSpec

## Delegation { #delegation }

Zwei Formen, und [Konzepte](../concepts.md#delegate-vs-inline-specialist)
erklärt, zu welcher man greift. `subagents` hält die erste; die zweite steht in
der Konfiguration der [Capability `subagents`](capabilities.md#delegation)
selbst.

::: app.agents.spec.SubagentRef

`external_agents` nennt in der Organisation registrierte Remote Agents über A2A, die die
[Delegation](capabilities.md#remote-agents) neben diesen aufruft.

::: app.agents.spec.ExternalAgentRef

::: app.agents.spec.SpecialistSpec

## Budgets { #budgets }

::: app.agents.spec.BudgetSpec

## Benachrichtigungen { #alerts }

::: app.agents.spec.NotificationSpec

::: app.agents.spec.AlertSpec

::: app.agents.spec.AlertAudience

## Modelleinstellungen { #model-settings }

::: app.agents.spec.ModelSettingsSpec

## Observability { #observability }

::: app.agents.spec.ObservabilitySpec

## Spracherkennung { #speech-to-text }

Der Anbieter, das Modell, der Schlüssel und die Sprache, mit denen das Diktieren
an einen Agent und die von ihm geerbten Sprachnachrichten aus Kanälen
transkribiert werden, wo sie von denen der Organisation abweichen. Der Schlüssel
ist die ID eines Vault-Secrets, nie der Schlüssel selbst.
[ML-Dienste](../ml-services.md#which-engine-a-recording-reaches) nennt die
Reihenfolge, in der sie sich auflösen. Ein Spec, der diesen Block trägt, lässt
sich nicht in ein Deployment importieren, das älter ist als der Block: dessen
Spec lehnt Felder ab, die er nicht kennt.

::: app.agents.spec.SpeechToTextSpec

## Stimme { #voice }

Wie der Agent einen [Sprachanruf](../voice.md) führt: das Realtime-Modell, der
Vault-Schlüssel, die Stimme und die eigenen Limits des Anrufs. Optional, und ein
vollständig leerer Block gilt als kein Block, also laden Specs, die vor ihm
geschrieben wurden, unverändert, und `SPEC_VERSION` hat sich nicht bewegt. Wie
beim Block zur Spracherkennung lässt sich ein Spec, der ihn trägt, nicht in ein
Deployment importieren, das älter ist als der Block.

| Feld | Was es hält |
|---|---|
| `provider` | Ein Provider aus dem Realtime-Katalog: `openai`, `azure`, `google` oder `xai` |
| `model` | Ein Realtime-Modell dieses Providers. Für Azure leer lassen und die beiden folgenden Felder verwenden |
| `deployment` | Nur Azure: der Name des Deployments, an das Anrufe gehen |
| `base_model` | Nur Azure: das Katalogmodell, das dieses Deployment ausführt und das seine Stimmen und seinen Preis bestimmt |
| `secret_id` | Der Vault-Schlüssel, mit dem Anrufe gehalten werden - eine ID, nie der Schlüssel |
| `voice` | Eine der Stimmen des Modells; leer verwendet die Standardstimme des Modells |
| `language` | Ein ISO-639-1-Code der Sprache, die der Agent spricht; leer folgt dem Anrufer |
| `max_call_seconds` | Der längste Anruf, 60 bis 3000; leer sind 600 (10 Minuten) |
| `voice_note` | Bis zu 1000 Zeichen, die nur in Anrufen an die Anweisungen des Agents angehängt werden |

Jede Regel, die mehrere Felder umfasst, wird beim Veröffentlichen der Version
geprüft, nicht beim Speichern des Entwurfs, denn der Builder speichert
automatisch zwischen der Wahl eines Providers und der Wahl seines Modells. Das
Veröffentlichen wird abgelehnt, unter Nennung des Abschnitts Stimme (Voice), wenn:

- ein Provider fehlt oder der Katalog dieses Deployments keinen solchen Provider
  hat;
- das Modell fehlt oder kein Realtime-Modell ist, das der Katalog für diesen
  Provider anbietet (bei Azure das Basismodell), oder ein Azure-Abschnitt kein
  Deployment benennt;
- die Stimme keine der Stimmen des Modells ist;
- kein Schlüssel gewählt ist oder der Schlüssel die gemeinsame Prüfung nicht
  besteht: Sein Zweck ist nicht der Provider, seine Art ist nicht die des
  Providers (`api_key`, oder `azure_openai` für Azure), er gehört einer anderen
  Organisation, oder der Veröffentlichende kann ihn nicht sehen;
- die Sprache kein Code ist, den Anrufe annehmen.

Capabilities, die ein Anruf nicht ausführen kann, blockieren das Veröffentlichen
nicht; sie werden aus Anrufen weggelassen, und der Builder listet sie auf.

::: app.agents.spec.VoiceSpec

## System-Agents { #system-agents }

Ein [System-Agent](../concepts.md#system-agent-spec) - ein Bewerter, ein
Fallgenerator, ein Lücken-Entwerfer oder -Klassifizierer, der
Verbesserungsassistent - unterliegt mehr Regeln. Seinen Draft zu speichern lehnt
ab, was er nie verwenden darf; ihn zu veröffentlichen lehnt außerdem leere
Instruktionen und ein `max_tokens` unter der Untergrenze seiner Art ab.
Er läuft nur mit dem, was seine Version enthalten darf, und durchsucht die
Wissensbasen, um die es in seinem Run geht.

::: app.agents.system_agents.unusable_parts

::: app.agents.system_agents.incomplete_parts

::: app.agents.system_agents.for_the_platform
