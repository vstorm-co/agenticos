---
source_sha: "7b065ed0287d"
---

# Governance { #governance }

Budgets, Freigaben, Alerts und der Audit-Trail. Die vier Dinge, die eine
Agent-Plattform zu etwas machen, hinter das Sie eine Kreditkarte legen können.

Sie alle gelten auf jeder Oberfläche gleich, weil jede Oberfläche durch einen
einzigen Runner läuft.

Die jüngste dieser Oberflächen ist ein **Trigger**: ein Agent, der sich selbst
nach einem Zeitplan oder auf ein eingehendes Ereignis hin ausführt — ein
GitHub-Issue, eine eingehende E-Mail (siehe [Konzepte](concepts.md#trigger)).

Er nutzt dieselbe Kostenerfassung, Bestätigungswarteschlange und Prüfungsspur.
Die [Zugriffsprüfung einer Routine](#routine-access) legt fest, welche Aufrufe
eine Bestätigung brauchen: Eine Routine kann ein Tool fragen lassen oder abschalten,
aber nie eine Bestätigung aufheben, die ihr Agent verlangt.

Unbeaufsichtigte Arbeit bestimmt auch den Umgang mit einer **Ablehnung**:

- Ein ausgelöster Run, den das Budget stoppt, endet mit `budget_exceeded` und
  **wartet auf das nächste Auslösen**, statt wiederholt zu werden.
- Ein ausgelöster Run, den sein Ersteller nicht mehr machen darf — er hat die
  Organisation verlassen oder seinen Grant auf den Agent verloren —
  **deaktiviert den Trigger** und schreibt einen Audit-Eintrag, der sagt, warum.
- Ein ausgelöster Run, der am Modell selbst scheitert — ein Ausfall beim
  Provider, ein widerrufener Schlüssel — wird als `failed` festgehalten und dem
  nächsten Auslösen überlassen, statt den Heartbeat dazu zu bringen, dieselbe
  Wand erneut anzulaufen. Das `last_run_id` des Triggers zeigt weiterhin darauf,
  damit seine Historie ehrlich bleibt.

Eine Ablehnung, die ein Heartbeat jede Minute wiederholt, wäre eine Rechnung oder
ein Alert, die niemals aufhören.

!!! warning "Nicht geschluckt wird ein Fehlschlag, der nie zu einem Datensatz wurde"

    Wenn der Run einen Endzustand erreicht hat, der Schreibvorgang, der ihn
    festhält, aber nicht committet wurde — ein Transkript oder ein Schreiben des
    Conversation-State, das eine Exception auslöste, nachdem die Antwort
    vorlag —, **lässt das Auslösen den Flow scheitern**, statt Erfolg zu melden.
    Der halb geschriebene Run wird zurückgerollt, statt als vollständig committet
    zu werden, ohne dass etwas dahintersteht.

Ein Event-Trigger fügt an seinem Rand eine weitere Ablehnung hinzu: ein Webhook,
dessen Signatur sich nicht gegen das eigene Secret des Triggers verifizieren
lässt, ist ein 403, der den Runner überhaupt nie erreicht.

GitHub-Routinen zeigen beim Erstellen und Bearbeiten von Issue-, Pull-Request-
und Kommentar-Triggern einen Autorenfilter. **Repository-Mitglieder (Standard)**
lässt `OWNER`, `MEMBER` und `COLLABORATOR` zu; **Mitglieder und Beitragende**
zusätzlich `CONTRIBUTOR`. **Alle** umfasst erstmalig Beitragende und andere
Meldende. Dies sind GitHub-Autorenzuordnungen, keine AgenticOS-Organisationsrollen.
Bots und ein ausdrücklich ausgeschlossener verbundener Login bleiben bei jeder
Option gesperrt. Der Autorenfilter gilt nicht für Pushes, Workflow-Runs oder
Releases. Bestehende Routinen behalten ihre Richtlinie; fehlt `authors` in der
Konfiguration, gilt weiterhin `members`.

Im Verlauf der Routine sieht ihr angemeldeter Eigentümer das **Zuletzt gefilterte
GitHub-Ereignis**: Zeitpunkt und Grund der Filterablehnung eines verifizierten
Webhooks sowie die Autorenrichtlinie beim Empfang. Sowohl Routinen-Webhooks als
auch GitHub-App-Zustellungen erfassen diese Diagnose. Gespeichert wird die letzte
Stichprobe, höchstens einmal pro Minute je Routine anhand der Datenbankuhr
aktualisiert. Payload, Autorentext und Secrets werden nicht gespeichert; es wird
kein Run erstellt und kein Kontingent für Run-Zulassungen verbraucht. Keine Diagnose bedeutet lediglich, dass keine Ablehnung erfasst wurde;
sie bestätigt keinen Webhook-Eingang. Öffentliche Webhook-Antworten bleiben unverändert.

## Zustellung von Routinen { #routine-delivery }

Neue Routinen speichern standardmäßig alle Ausführungen in einem gemeinsamen schreibgeschützten Verlauf. Die erstellende Person kann eine Antwort in einen privaten Chat verzweigen. Alternativ erhält jede Ausführung einen eigenen bearbeitbaren privaten Chat. Die Routinenkarte behält ihre Aktionen zum Bearbeiten, Pausieren und Entfernen. Routines zeigt alle Ausführungen mit Links zu Chat und Ausführungsdetails.

Vor dem Chat-Modus-Upgrade zugelassene Läufe behalten ihren bisherigen Zustellungsvertrag. Nur diese älteren Läufe kopieren eine fertige Antwort in das zuvor gewählte Ziel, nachdem aktive Mitgliedschaft und aktuelles Schreibrecht erneut geprüft wurden. Fehlt das Ziel, bleibt die Antwort im Protokoll. Zustellungsfehler machen die abgeschlossene Ausführung nicht rückgängig und starten den Agenten nicht erneut.

Abschlussmeldungen verlinken den Chat erst nach erfolgreicher Zustellung.

`last_delivery_status` unterscheidet Zustellung, nur Protokoll, keine Antwort und einen unvollständigen Lauf; historische Einträge bleiben bis zum nächsten Lauf unbekannt. Die Migration `0265_trigger_delivery_status.py` ergänzt diesen Status, ohne frühere Erfolge zu erraten.

Für eine Routine, die in einem privaten Chat in einer Chat-App angelegt wurde und für jeden Lauf einen neuen Chat öffnet (`chat_mode=per_run`), lautet der Status `pending`, bis der Bot die Antwort gepostet hat, danach `delivered` oder `unavailable` mit einer Benachrichtigung an die besitzende Person. Die Migration `0363_trigger_delivery_pending.py` ergänzt `pending`; ihr Downgrade liest `pending` als `delivered`. Siehe [Routine-Antworten in einem privaten Chat](channels.md#routine-answers-in-a-private-chat).

Setzen Sie `ends_at` mit UTC-Offset für zeitlich begrenzte Aufgaben und
`monthly_budget_usd` für ein engeres Monatslimit. Das MCP-Aktualisierungstool kann
beide Einstellungen entfernen. Ein gewöhnlicher API-Schlüssel kann keine Routine
zur Nutzung der persönlichen Konten seines Ausstellers ermächtigen. Hintergrundläufe,
Identitätsübernahmen und fortgesetzte Gruppen- oder öffentliche Runden erteilen
ebenfalls keine solche Zustimmung.

Wenn eine andere Person eine Version veröffentlicht, zurücksetzt oder befördert, wird **Act as creator** bei den Routinen ausgeschaltet, die diese Version erreicht: auf einer Umgebung, auf die sie wechselt, auch einer durch Prüfungen geschützten, die nach bestandenen Prüfungen wechselt, und bei Routinen ohne Umgebung, wenn sie die Standardumgebung bewegt. Eine solche Routine wartet auf die Prüfung ihres Eigentümers. Eine angeheftete Routine oder eine auf einer Umgebung, die die Version nicht erreicht, führt weiter aus, was ihr Ersteller genehmigt hat.

Die minütlichen Durchläufe erledigen abgelaufene Endtermine unabhängig von der nächsten Aktivierung, auch bei pausierten Routinen und Beobachtungen. Sie deaktivieren aktive Arbeit, schließen offene Blockaden der Routine und stornieren deren ausstehende Benachrichtigungen ohne Modellaufruf. Nach einem Neustart holt der Worker dies nach; die Bereinigung kann auf einen Worker oder einen weiteren Stapel warten, während Prüfungen vor Werkzeugen und Antwortzustellung abgelaufene Arbeit sofort ablehnen.

Die Migration `0269_routine_end_cleanup.py` ergänzt eine Markierung des erledigten Endtermins und partielle Indizes für ausstehende Enden. Sie erstellt keine Ersatzroutinen, Freigaben oder Funde. Eine Änderung des Endes aktiviert die Bereinigung erneut; ein wiederholter Durchlauf wiederholt keine erledigten Effekte. Ein Downgrade entfernt nur diese Hilfsdaten, nicht das konfigurierte Ende oder die Identität der Routine.

Eine beobachtete MCP-Verbindung speichert auch ihre Autorisierungsgeneration. Eine abgeschlossene erneute OAuth-Zustimmung oder ein ausdrücklich ersetztes Token beziehungsweise eine geänderte Adresse macht die bisherige Quellenzustimmung ungültig, selbst wenn die Verbindungs-ID gleich bleibt. Normale Token-Erneuerung, Bezeichnungen und Änderungen des Standardkontos ersetzen diese Identität nicht. Eine erneut geprüfte Quelle gilt für spätere Läufe; ein alter angehaltener Lauf kann die neue Zustimmung nicht übernehmen.

Prüfe nach der Migration `0270_mcp_authorization_generation.py` die Quellen bestehender Beobachtungen ausdrücklich erneut (`review_sources=true` oder **Angehängte Quellen erneut freigeben** im Editor). Alte Richtlinien bleiben lesbar, erraten aber nicht das Konto hinter einer historischen Autorisierung. Für ein Konto außerhalb der zugelassenen Generation werden keine Anbieter-Zugangsdaten gelesen. Leere alte Worker und aktualisiere API und Worker gemeinsam. Pausiere Beobachtungen vor dem Downgrade; setze sie erst mit generationsprüfendem Code und geprüften Quellen fort. Ersetzte Zugangsdaten leeren die Werkzeugliste des alten Kontos bis zur nächsten erfolgreichen Prüfung.

Routinenläufe behalten die für diese Ausführung zugelassenen MCP-Konten und Werkzeugaliase. Fortgesetzte Aufrufe verwenden dieselben Aliase: Umbenennen oder ein anderes Standardkonto leiten eine bestehende Freigabe nicht um. Delegierte bleiben innerhalb der zugelassenen Konten. Vor Aufrufen werden Kontoinhaber, Adresse, Autorisierungsgeneration und Werkzeuglisten erneut geprüft; neue oder geänderte Konten werden vor dem Lesen der Zugangsdaten ausgefiltert.

Eine angehaltene Routine ohne diesen Zulassungsstand kann MCP-Aufrufe verwalteter Konten nicht fortsetzen. Starte nach Prüfung des Zugriffs einen neuen Lauf. Die Vorgaben interaktiver Agenten und ausdrückliche Bestätigungsrichtlinien bleiben unverändert; die Einstellung einer Routine für die Tools eines Kontos gehört zur selben [Zugriffsprüfung](#routine-access).

Die Versionsauswahl folgt entweder der standardmäßig veröffentlichten Version oder legt eine unveränderliche Version fest. Eine Veröffentlichung verschiebt diese Festlegung nicht. Entfernen Sie sie, um wieder der Standardversion zu folgen. Eine benannte Umgebung und eine festgelegte Version schließen sich aus; aktuelle Zugriffsrechte, Budgets und Freigaben gelten weiterhin.

Im Routineformular können Sie das Ende festlegen oder entfernen. Das Datum verwendet die am Feld angezeigte Gerätezeitzone, unabhängig von der Cron-Zeitzone, und wird mit UTC-Offset an die API gesendet. Änderungen anderer Felder lassen das bestehende Ende unverändert.

Eine Routine prüft vor jedem Werkzeug ihren Ersteller, aktive Mitgliedschaft, Rolle und Ausführungsrechte erneut, auch bei Delegationen und nach einer Freigabe. Pausieren, Löschen, Ablauf, Widerruf persönlicher Zustimmung oder Änderungen dieser Berechtigung verhindern weitere Werkzeugaufrufe. Bereits an externe Dienste gesendete Effekte werden dadurch nicht zurückgerufen. Migration `0260_routine_run_origin` bewahrt den Ursprung beim Löschen; ältere geparkte Zeitpläne mit verlorenem Ursprung werden abgelehnt, statt die Rechte der freigebenden Person zu übernehmen.

Der integrierte AgenticOS-MCP-Server erfordert **Als ich ausführen**, auch wenn ein veröffentlichter Delegat ihn einbindet. Ohne eine personenbezogene Identität lehnen die Zugriffsprüfung und das Erstellen der Routine diese Konfiguration mit einer konkreten Erklärung ab. Aktivieren Sie die Option oder entfernen Sie die Plattformbindung aus dem Agenten und seinen Delegaten. Die Plattform übernimmt niemals automatisch die Identität des Erstellers.

Der Routinenverlauf zeigt auch blockierte oder fehlgeschlagene Versuche vor dem Erstellen eines Agentenlaufs. Jeder enthält Zeitpunkt, Phase und einen Reparaturhinweis. Es entstehen keine Modellkosten; Prompts, Anbieterfehler und Zugangsdaten werden nie gespeichert. Die Einträge bleiben bis zum Löschen der Routine oder Organisation erhalten, unabhängig von der Benachrichtigungszustellung. Der Worker-Job fire-trigger speichert ein separates blockiertes oder fehlgeschlagenes Ergebnis. Ein abgeschlossener Warteschlangenjob bedeutet nicht, dass ein Agent erfolgreich lief.

Die Routinenliste zeigt außerdem schon vor der nächsten Aktivierung, ob sie laufen würde. Jede Routine stellt die Prüfungen, die ein Auslösen macht, im Namen ihres Erstellers und ohne Nebenwirkungen: die aktive Mitgliedschaft des Erstellers und seine Ausführungsberechtigung für den Agent, eine ausführbare Version, die Zugriffsprüfung, ob eine Routine, die ihrem Agent vertraut, das noch darf, das Enddatum, das Monatsbudget, einen vorherigen Run, der auf Freigabe oder eine Antwort wartet, und die Tools, bei denen die Routine nachfragt.

Eine Routine, die keinen Run starten würde, ist rot umrandet; eine mit Aktionen, die bei Verwendung eine Freigabe benötigen, ist bernsteinfarben; eine pausierte Routine ist ausgegraut und zeigt weiterhin, woran das Fortsetzen scheitern würde. Jede Zeile nennt den Grund und bietet dem Ersteller die passende Abhilfe. Während einer Prüfung oder bei fehlendem Ergebnis erscheint ein neutraler Hinweis statt einer vermeintlichen Bereitschaft. Eine fehlgeschlagene Prüfung lässt sich wiederholen; Jetzt ausführen prüft die Zulassung weiterhin selbst.

Die Dashboard-Karte Routines stellt eine Routine, die nicht laufen würde, an den Anfang und nennt den Grund in ihrem Status. `POST /triggers/readiness` liefert dieselben Gründe als begrenzte Codes für bis zu 100 Routinen auf einmal, lässt Routinen aus, die der Aufrufer nicht sehen darf, und nennt keine Quellen, Konten oder Zugangsdaten. Prüfungen, die erst ein Anbieter zur Laufzeit beantworten kann, werden nicht vorhergesagt; ihre Ablehnungen bleiben im oben beschriebenen Verlauf.

Pro Person innerhalb einer Organisation kann nur eine Bereitschaftsprüfung gleichzeitig laufen. Ein zweiter Tab wartet oder versucht es erneut, statt parallele umfangreiche Prüfungen zu starten. Änderungen an Quellressourcen aktualisieren die sichtbare Bereitschaft. Ein auf eine Person wartender Haupt-Run wird im Routineverlauf auch dann gefunden, wenn der Worker vor dem Speichern seiner Verknüpfung als letzter Run gestoppt wurde. Bei einem Redis-Ausfall gilt diese Nebenläufigkeitsgrenze je API-Prozess.

## Budgets { #budgets }

!!! abstract "Drei Ebenen, und sie sind keine Varianten einer Zahl"

    Das Cap eines Agents, gemessen an der Gesamtsumme der Organisation, wird von
    den Runs seiner Nachbarn aufgebraucht; das der Organisation, gemessen an
    einem einzelnen Agent, ist überhaupt keine Obergrenze. Siehe
    [warum sie sich nicht zusammenlegen lassen](#why-they-cannot-be-collapsed).

| Ebene | Gesetzt in | Misst | Angehoben von |
| --- | --- | --- | --- |
| **Agent, monatlich** | dem Spec des Agents | den eigenen Runs dieses Agents | wer den Agent bearbeiten darf |
| **Abteilung, monatlich** | den Einstellungen der Abteilung | den Runs, die ihre Mitglieder gestartet haben, auf jedem Agent | wer `members:manage` und `budgets:manage` hält |
| **Organisation, monatlich** | den Einstellungen der Organisation | jedem Run _und_ jeder Ingestion in der Organisation | wer `budgets:manage` hält |

Jedes Monats-Cap zählt die gesamten Kosten eines Runs in dem Monat, in dem der Run
begann, wie die Ausgabenberichte auch. Ein Run über eine Monatsgrenze hinweg - am
letzten Abend an einer Genehmigung geparkt und am Ersten genehmigt - erscheint
vollständig im früheren Monat und wird beim Fortsetzen gegen die Ausgaben dieses
Monats geprüft, nicht gegen die des neuen.

Eine **neue Organisation startet mit bereits gesetzter Obergrenze für die
Organisation** — dem `DEFAULT_ORG_MONTHLY_BUDGET_USD` des Deployments
([Konfiguration](configuration.md), ab Werk 100 $) —, damit ein frischer Tenant
nicht nur einen entlaufenen Agent von einer überraschenden Rechnung entfernt ist.
Ab diesem Punkt ist es ein gewöhnliches Cap: auf der Zeile der Organisation
bearbeitbar und genau wie ein von Hand gesetztes durchgesetzt. Ein Deployment,
das lieber ohne Cap startet, lässt diese Einstellung leer; so oder so wird das
Cap einer bestehenden Organisation dafür nie geändert.

### Warum sie sich nicht zusammenlegen lassen { #why-they-cannot-be-collapsed }

Das waren sie einmal, mit `min()`, und das Ergebnis war falsch. Das Cap eines
Agents, gemessen an der Gesamtsumme der Organisation, wird von den Runs seiner
Nachbarn aufgebraucht, und genau das macht es zu keinem Cap. Das Cap einer
Organisation, gemessen an den Ausgaben eines einzelnen Agents, würde nie binden.

Also misst jedes Cap seine eigene Größe, und die Abfrage reist mit dem Limit. Ein
Agent mit 5 $ unter einer Obergrenze von 50 $ bindet jetzt, wenn _er_ 5 $
ausgegeben hat, und die Ablehnung nennt das Cap, das tatsächlich gebunden hat,
statt es daraus abzuleiten, welche der beiden Zahlen kleiner war.

Ein Agent kann die Obergrenze der Organisation weiterhin nicht lockern: Der
Eintrag der Organisation steht mit seiner eigenen Zahl da, was auch immer der
Spec verlangt, und die Ausgaben eines Agents sind Teil derer der Organisation —
ein Agent mit 100 $ unter einer Organisation mit 10 $ wird also bei 10 $
gestoppt.

Beide Caps sind dort lesbar, wo ihre Ausgaben stehen: das der Organisation auf
ihrer eigenen Zeile (`GET /orgs/{org_id}`) und das jedes Agents als
`budget_monthly_usd` in der Agent-Liste — die Zahl der _veröffentlichten_
Version, denn das ist die, die der Runner durchsetzt, und nicht das, was der
Draft gerade verspricht. Die Headroom-Karte des Dashboards verbindet diese mit
`GET /spend`, sodass ein Cap im Anmarsch zu sehen ist, bevor `budget_exceeded` in
der Run-Historie auftaucht.

Diese veröffentlichte Zahl gilt für jeden Run des Agents, auch für einen Run einer
älteren Version: eine Routine, eine Umgebung oder ein Workflow-Schritt, die auf
sie festgelegt sind, oder ein Run, der auf der Version fortgesetzt wird, auf der er
geparkt wurde. Eine Festlegung bestimmt, wie sich der Agent verhält, nicht, was er
ausgeben darf.

### Das Cap einer Abteilung { #a-departments-cap }

Eine [Abteilung](departments.md#a-departments-budget) kann ein eigenes
monatliches Cap tragen. Es liegt zwischen den anderen beiden: Ein Run wird gegen
das Cap des Agents geprüft, dann gegen jede Abteilung mit Cap, in der die Person
ist, die ihn gestartet hat, dann gegen das der Organisation. Jede Abteilung misst
den Monat ihrer eigenen Mitglieder, sodass eine Person in Finanzen und Vertrieb
von derjenigen gestoppt wird, die zuerst ausgeschöpft ist, und die Ablehnung
nennt sie - _Sales department monthly budget exhausted_.

Die Leitung der Abteilung und die Administratoren werden einmal benachrichtigt,
wenn sie 80 % ihres Monats überschreitet, und erneut, wenn ihr Cap einen Run
stoppt. Ein Run, den niemand gestartet hat - ein Zeitplan, ein Besucher in einem
Kanal - gehört zu keiner Abteilung und wird nicht gezählt.

### Ein stündlicher Schutzschalter { #hourly-breaker }

Ein Agent mit Monats-Cap hat auch ein stündliches für die Arbeit, die niemand
verfolgt: seine Routinen, Watches, Ereignis-Trigger, Zeitpläne und Tabellenzellen.
Hat der Agent in der laufenden vollen Stunde `budget.hourly_percent` seines Monats
ausgegeben - 10 %, sofern die Spec nichts anderes sagt, also 10 USD pro Stunde bei
100 USD im Monat -, stoppen diese Läufe mit _Agent hourly budget exhausted_, bis
die Stunde endet; der nächste Aufruf läuft wieder.

Der Owner und wen der
Budget-Alarm des Agenten nennt, erfahren es einmal in dieser Stunde, nicht einmal
pro abgelehntem Lauf. Chats, Kanäle, die API und Workflow-Schritte hält er nicht
an; jede Ausgabe zählt trotzdem dazu. Der Anteil steht im Builder unter
**Stündlicher Anteil des Monatsbudgets**.

Die Stunde zählt, was in ihr ausgegeben wurde. Ein Lauf, der über den
Stundenwechsel auf eine Entscheidung gewartet hat, bringt seine früheren Kosten
in sein eigenes und die Monatslimits mit, aber nicht in die neue Stunde.

### Durchgesetzt wird vor der Anfrage { #enforcement-is-before-the-request }

!!! danger "Vorher, nicht nachher"

    Hinterher zu prüfen heißt, dass die Anfrage, die das Budget gesprengt hat,
    bereits bezahlt war — und eine Schleife kann jedes Mal um einen teuren
    Aufruf überschießen.

!!! important "Ein fehlgeschlagener Run hält trotzdem fest, was er ausgegeben hat"

    Ein Budget, das Fehlschläge ignoriert, ist kein Budget. Die Abrechnung
    geschieht auf jeder Oberfläche in einem `finally`-Block, und der Commit ist
    explizit, statt dem Session-Kontext überlassen zu werden — der bei jeder
    Exception zurückrollt und bei einer Cancellation überhaupt nie erreicht wird.

!!! important "Eine Baseline ist das, was _andere_ Runs ausgegeben haben"

    Beide Abfragen lassen die eigene Zeile des fragenden Runs aus. Ein
    fortgesetzter Run behält seine Zeile, und bis dahin hat `finish_run`
    committet, was er ausgegeben hat — während das Ledger mit derselben Zahl neu
    befüllt wird, was auch nötig ist, sonst würde der Abschluss der Fortsetzung
    die Kosten mit dem überschreiben, was allein die Fortsetzung gekostet hat. An
    beiden Stellen gezählt, kam ein bei 10 $ gedeckelter Agent, der 6 $ ausgegeben
    hatte und dann parkte, bei seiner ersten Modellanfrage auf `6 + 6 = 12` und
    wurde mit 4 $ Luft abgelehnt — und teilte seinem Besitzer mit, er habe ein Cap
    erreicht, bei dem er zu 60 % stand. Das Cap der Organisation zählte identisch
    doppelt.

Der Guard ist ein harter Stopp für einen Run, der die Ausgaben _sieht_, und die
eigenen Kosten eines Runs landen erst auf seiner Zeile, wenn er fertig ist.

Die Baseline, die ein Run liest, ist also die Summe der Runs, die bereits fertig
sind, und **gleichzeitige Runs sind füreinander unsichtbar**. Fünfzig Runs, die
gemeinsam gegen eine Organisation starten, der ein Aufruf bis zu ihrem Cap fehlt,
lesen alle dieselbe Baseline unterhalb des Caps, laufen alle weiter und
überschießen um bis zu ihre gemeinsamen Kosten.

Das ist eine Eigenschaft eines Aggregats ohne eine einzelne Zeile zum Sperren —
anders als das Überschießen pro Run und pro Schleife oben, das die Prüfung vor
der Anfrage sehr wohl begrenzt. Deshalb ist das Cap eine Obergrenze auf
**committete** Ausgaben und kein Gate, das gleichzeitige Runs serialisiert.

Ein Deployment, das ein striktes Cap braucht, lässt seine Agents durch eine
einzige Queue laufen statt parallel.

### Evals zahlen aus denselben Budgets { #evals-spend-from-the-same-budgets }

Ein [Eval-Run](evals.md) besteht aus gewöhnlichen Runs. Jeder Fall wird daher
vor jeder Modellanfrage gegen die Limits des Agents und der Organisation
geprüft, und was er ausgibt, zählt gegen beide - ein eigenes Eval-Budget gibt
es nicht. Ein großes Dataset kann deshalb das Monatsbudget aufbrauchen, das der
Produktionsverkehr braucht. Der Start eines Runs zeigt, was jedes Limit nach
der geschätzten Ausgabe behält, und wird abgelehnt, bevor etwas läuft, wenn die
Schätzung höher ist als das, was einem der beiden bleibt; siehe
[Das verbleibende Budget](evals.md#the-budget-it-leaves).

### Ein Run kostet mehr als seine Modellanfragen { #a-run-costs-more-than-its-model-requests }

Eine Wissenssuche bettet die Frage ein, bevor sie danach suchen kann, und dieses
Embedding wird dem Run berechnet, der es angefordert hat. Der Embedding-Dienst
ist prozessweit — er bedient jeden Run und jeden Ingestion-Job zugleich — und
bucht deshalb gegen den Run, der _gerade gemessen wird_, statt ein Budget als
Argument entgegenzunehmen.

Was das Messen zu etwas macht, das eine Oberfläche vergessen kann, und das
Vergessen ist lautlos: keine Exception, keine Warnung, nur ein Run, der weniger
meldet, als er ausgegeben hat, und ein Monat der Organisation, der es nie sieht.
Also gehört der Zähler zum vorbereiteten Run und nicht zur Oberfläche. Einen zu
öffnen ist kein Schritt, von dem eine neue Oberfläche wissen muss, denn es gibt
keinen Weg, einen vorbereiteten Agent ohne ihn auszuführen.

Die Capability [Lange Gespräche](reference/capabilities.md#context-management) ist das
andere. Ihre zusammenfassende Strategie schreibt die Zusammenfassung über einen
Agent, den sie selbst baut, sodass diese Anfrage an keinem Budget-Guard
vorbeikommt; die Capability bucht ihre Kosten gegen denselben Zähler.
_Außerhalb_ des Guards zu liegen hat eine Konsequenz, die man kennen sollte: Die
Ausgabe wird festgehalten statt abgelehnt, sodass eine Kompaktierung, die ein Cap
überschreitet, den Run bei der Anfrage danach stoppt.

### Kosten, die sich nicht messen ließen, sagen das { #a-cost-that-could-not-be-measured-says-so }

Stav akzeptiert auch Bereitstellungskurse für die Rechnungswährung, einschließlich EUR. Ein konfigurierter NOK-Kurs hat Vorrang vor dem unten beschriebenen bisherigen `STAV_NOK_PER_USD`. USD bleibt die gespeicherte Abrechnungseinheit; die Nutzung behält Rechnungswährung und angewendeten Kurs.

Die von Stav berechneten Kosten haben Vorrang vor dem Katalog: `usage.cost`
mit `cost_currency`, in einer Antwort oder im abschließenden Usage eines
Streams, für Chat Completions und Responses. Der Header `x-stav-cost`
wiederholt sie nur und wird nicht gelesen. USD wird
direkt verwendet; NOK erfordert `STAV_NOK_PER_USD`
([Konfiguration](configuration.md)), vom Betreiber gepflegt. Der Wert gibt NOK
pro Dollar an: `10` würde NOK durch 10 teilen und ist keine Empfehlung für den
aktuellen Kurs. Es wird kein Kurs automatisch abgerufen. Usage bewahrt Betrag,
Währung, Kurs und USD-Kosten; das Ledger markiert die Quelle als vom Anbieter
gemeldet.

Ein ungültiger oder fehlender Anbieterbetrag erlaubt den Katalog-Fallback. Eine gültige Rechnung ohne unterstützten Kurs bleibt unbepreist: ursprünglicher Betrag und Währung bleiben erhalten, und ein gedeckelter Lauf verweigert weitere Anfragen. Konfigurierte eigene Tokenpreise bleiben maßgeblich.

Die von OpenRouter gemeldeten Kosten haben ebenso Vorrang vor dem Katalog. Sie kommen in USD mit einer Antwort oder der abschließenden Nutzung eines Streams. Mit eigenem Anbieterschlüssel (BYOK) sind es die Gebühr von OpenRouter plus die Inferenzkosten des vorgelagerten Anbieters, und der Run wird mit der Summe belastet. Ein Modell, das der Katalog nicht kennt, wird nach diesen Kosten bepreist. Eine Antwort ohne gültige Kosten wird aus dem Katalog bepreist, und eigene Tokenpreise eines Profils haben weiterhin Vorrang. Entscheidungsprofile werden wie bisher bepreist.

Ohne verwendbare vom Anbieter gemeldete Kosten gilt: `genai-prices` kennt nicht jedes Modell. Trifft ein Run auf eines, für das es
keinen Eintrag hat, wird diese Anfrage mit null gebucht und der Run als
`cost_is_partial` markiert — die Summe ist um genau das zu niedrig, was diese
Anfragen gekostet haben, und die ehrliche Lesart davon ist eine **Untergrenze**.

Dieses Flag reist inzwischen den ganzen Weg nach unten. Es steht auf der
Run-Zeile, auf der Message-Zeile, die ein Turn schreibt, und auf der Summe, die
eine Unterhaltung meldet; jede Oberfläche, die Geld zeichnet, setzt ein `≥`
davor statt einer Zahl, die sich als exakt liest. Null auf einer Message, die
geschrieben wurde, bevor es die Spalte gab, bedeutet _nicht erfasst_, was nicht
dieselbe Aussage ist wie „exakt" — ein Client markiert nur, was er weiß.

**Jede Oberfläche hält es jetzt fest, und jeder Turn hält seinen eigenen Anteil
fest.** Eine Message, die von einem Channel, der API oder dem Widget geschrieben
wurde, trug bis vor Kurzem gar keine Kosten, sodass sich ein Slack-Thread nicht
aufsummieren ließ. Die geschriebene Zahl ist die _Differenz_ zu dem, was die
früheren Turns dieses Runs bereits beanspruchen, nicht die Zahl der Run-Zeile:
Eine Run-Zeile ist kumulativ, und ein Run, der parkte und fortgesetzt wurde,
schreibt zwei Assistenten-Turns — beide mit der Zeile zu stempeln würde die
geparkte Hälfte doppelt zählen. Die Messages eines Runs summieren sich daher auf
genau das, was der Run als seine Ausgabe angibt.

**Ein Turn, bei dem der Run mittendrin gestoppt wurde, sagt das.** Ein
abgebrochener Run hinterlässt, was der Agent geschrieben hatte, als der Socket
schloss oder `stop` gedrückt wurde, und das liest sich genau wie eine fertige
Antwort — ein Leser nimmt eine abgeschnittene also für alles, was der Agent zu
sagen hatte, und das ausgegebene Geld sieht aus, als hätte es das gekauft. Das
Transkript trägt den Status des Runs pro Turn, und der Chat markiert ihn.

### Wie voll das Context-Window ist { #how-full-the-context-window-is }

Die dritte Obergrenze, und die, die niemand kommen sieht. Ein Budget lehnt mit
einer Nachricht ab, mit der jemand etwas anfangen kann. Ein Workspace lehnt einen
Schreibvorgang ab. Ein **Context-Window** wird vom Provider abgelehnt, mitten in
der Antwort, und der Run scheitert einfach.

Jeder Agent trägt deshalb eine Anzeige — nicht nur einer mit gebundener
Capability [Lange Gespräche](reference/capabilities.md#context-management), denn die
Warnung zählt am meisten für den Agent, der _nicht_ kompaktieren wird. Sie
meldet, wie viele Token die letzte Anfrage eines Turns getragen hat, _nach_ jeder
Kompaktierung: Der Wert fällt, wenn die Kompaktierung wirkt, weil er misst, was
hinausging, und nicht, was die Unterhaltung hält.

Die Zahl ist das `input_tokens` des Providers selbst, keine Schätzung der
Historie. Eine Zeichenzählung kann die Tool-Definitionen nicht sehen, und die
werden bei jeder Anfrage berechnet — Tausende Token bei einem Agent mit Wissen,
einem Sandbox und Delegation, also ein Drittel der echten Zahl, das genau in dem
Moment fehlt, in dem die Zahl zählt.

**Die Zählung wird auf dem Turn gespeichert; der Anteil nicht.**

Wie viel Historie es gibt, überlebt einen Modellwechsel. Welchem Bruchteil eines
Windows das entspricht, nicht — und der Chat lässt jemanden zwischen den Turns
das Modell wechseln.

Eine Historie von 500.000 Token ist die Hälfte eines Modells mit 1M Context und
**390 %** eines Modells mit 128K, und das zweite ist eine Anfrage, die der
Provider rundheraus ablehnt. Ein mit dem Messwert eingefrorener Anteil würde
weiterhin „50 %" lesen.

Die Konsole berechnet den Anteil anhand des Kontextfensters des aktiven
Modells. Ein ausdrücklich gesetztes `context_window` unter **Lange
Unterhaltungen** bestimmt das Fenster für die Kompaktierung des Agenten.
Wird ein anderes Profil gewählt, verwendet die Konsole den kleineren Wert
aus dieser Einstellung und dem im Profil hinterlegten Fenster. Fehlt im
gewählten Profil ein Fenster, entfällt die Prozentanzeige. Beim veröffentlichten
Modell kann die Preis-Registry den fehlenden Profilwert ergänzen.

Dieser Wechsel ist auch das, wofür die Kompaktierung da ist. Ihr Auslöser ist ein
**pro Anfrage aufgelöster Bruchteil** gegen das Modell, an das die Anfrage geht,
sodass eine Historie, die im alten Window bequem Platz hatte, unter dem neuen
gleich beim nächsten Turn kompaktiert wird — bevor die Anfrage hinausgeht, nicht
nachdem der Provider sie abgelehnt hat. Ein Agent ohne gebundene Kompaktierung
hat stattdessen die Anzeige, und sonst nichts.

**Der Auslöser misst, was der Provider gemessen hat.** Er verankert sich an der
jüngsten Antwort, die Provider-Usage trägt — die `input_tokens` jener Anfrage
zählten die Instruktionen, jedes Tool-Schema und jede vorherige Message — und
schätzt nur, was danach kam. Deshalb trägt eine wiederholte Unterhaltung, was
jede Antwort gekostet hat: Ohne Anker zählt der Auslöser Zeichen, und ein echter
Agent las hier 9 Token, wo der Provider 3.859 berechnet hatte. Die Anzeige sagte
77 %; der Auslöser sah nichts zu tun.

**Eine Zusammenfassung wird behalten.** Die Kompaktierung schreibt die Messages
eines Runs um; der Faden zwischen den Turns wird aus dem Transkript neu
aufgebaut, sodass eine Zusammenfassung früher an der Turn-Grenze weggeworfen
wurde und der nächste Turn eine weitere über eine um einen Turn längere Historie
kaufte — zwei aufeinanderfolgende Turns einer echten Unterhaltung bezahlten hier
je eine Zusammenfassung derselben fünf Messages, und die zweite kündigte an, neun
zusammenzufassen. Also wird die kompaktierte Historie in die Unterhaltung
geschrieben, samt ihrer Reichweite, und der nächste Turn startet von ihr und
spielt nur nach, was seither gesagt wurde. Wer den Faden wieder öffnet, findet
dasselbe wie das Modell.

Behalten wird nur eine Zusammenfassung. Die ältesten Messages fallen zu lassen
und Tool-Ergebnisse zu leeren kostet nichts, um es zu wiederholen, und es
aufzuschreiben würde einen Verlust dauerhaft machen, der derzeit bei jedem Turn
neu gegen das Window abgewogen wird.

Eine Einstellung kann nicht funktionieren und sagt das, statt zu laufen. Wenn
allein die Instruktionen und Tool-Schemata über dem Auslöser liegen, kann keine
Zusammenfassung darunter kommen — sie stehen nicht in der Historie, die
zusammenzufassen wäre. Jede Anfrage würde dann eine Zusammenfassung kaufen, die
nichts ändert. Die Kompaktierung wird übersprungen, der Chat sagt warum, und die
Behebung ist Sache des Autors: ein größeres Window oder ein höherer Bruchteil.

Diese Ablehnung ruht auf einer Zahl, die eine _Antwort_ erzeugt, sodass ein Turn
seine eigene nicht messen kann, bevor er entscheiden muss — und ein Chat-Turn ist
meist eine Anfrage. Die Unterhaltung trägt den letzten Messwert, und ein Run
startet von ihm. Der erste Turn eines Fadens hat daher nichts, woran er sich
halten kann, und kompaktiert wie konfiguriert; ab dem zweiten steht die Ablehnung
zur Verfügung. Abgelehnt werden nur die Strategien, die etwas kaufen: Die
ältesten Messages fallen zu lassen und Tool-Ergebnisse zu leeren ruft kein Modell
auf, also laufen sie unabhängig vom Window.

### Delegation gibt das Budget des Parents aus { #delegation-spends-the-parents-budget }

Ein Run kann die ganze Unterhaltung eines anderen Agents enthalten — siehe
[Delegate vs. Inline-Spezialist](concepts.md#delegate-vs-inline-specialist). Ein
Run hat **ein Spend-Ledger**, und jeder Delegate schreibt hinein. Das ist es, was
das Cap des Parents die Ausgaben einer Delegation vor seiner nächsten
Modellanfrage sehen lässt, genau in dem Moment, in dem Delegation vervielfacht,
was ein Turn kosten kann. Jeder Eintrag ist mit der Delegation gestempelt, die
ihn gebucht hat, und so beantwortet ein einziges Ledger trotzdem „was hat
_dieser_ Delegate gekostet" — siehe unten.

Daraus folgt, dass **die Caps, die innerhalb einer Delegation binden, die des
Parents sind**. Das eigene `budget.monthly_usd` eines Delegates wird mitten im
Run des Parents nicht durchgesetzt: Zwei Guards, die ein Ledger messen, würden
jede Anfrage doppelt zählen, und die Obergrenze, auf die es ankommt, ist die des
Runs, den jemand gestartet hat. Das eigene Cap des Delegates gilt weiterhin für
Runs _des Delegates selbst_.

Jeder Delegate bepreist allerdings seine eigenen Anfragen, denn ein Guard
bepreist, was er festhält: Ein Delegate auf Anthropic, gemessen durch einen für
OpenAI gebauten Guard, würde gegen den falschen Katalog bepreist — lautlos, und
meist als unbepreist.

Drei weitere Obergrenzen gibt es, weil ein Budget ein schlechtes Mittel ist, um
ein Fan-out zu stoppen — es merkt es erst, wenn das Geld weg ist. `max_depth`
begrenzt die Verschachtelung, `max_fanout` begrenzt, wie viele Delegationen
zugleich laufen, und das eigene `max_steps` jedes Delegates begrenzt seine
Schleife. Siehe die
[`subagents`-Capability](reference/capabilities.md#delegation).

Zwei dieser drei gehören dem Delegate selbst, und das ist die Linie, die das
Budget nicht überschreitet: `max_steps` wird vom Spec des Delegates gelesen, und
sein `max_depth` deckelt, wie tief _es_ gehen darf, wie viel Raum sein Aufrufer
auch übrig hatte. Ein Cap auf Ausgaben ist ein Cap auf den Run, den jemand
gestartet hat; ein Cap auf Verschachtelung ist eine Entscheidung, die der Autor
des Delegates getroffen hat und seine Prüfer lesen, also kann ein Aufrufer sie
nicht aufweiten.

### Wie ein delegierter Run festgehalten wird { #what-a-delegated-run-is-recorded-as }

Eine Delegation an einen **veröffentlichten** Agent bekommt eine eigene
`agent_runs`-Zeile, die `parent_run_id` und die Task-Id der Delegation trägt. Ein
**Inline-Spezialist** bekommt keine: Er hat keinen Agent, dem eine zuzuordnen
wäre, also sind seine Kosten die _des Runs_, und der Tool-Aufruf im Transkript
ist der Datensatz.

Welchem Run allerdings, ist die Frage, die
[#228](https://github.com/vstorm-co/agenticos/issues/228) beantwortet hat.

- Ein Spezialist direkt unter dem eigenen Agent des Runs wird auf die **oberste
  Zeile** gebucht, die ohnehin das ganze Ledger ist.
- Ein Spezialist unter einem **veröffentlichten Delegate** wird auf die Zeile
  _dieses Delegates_ gebucht, nicht auf die oberste — der Monat des Delegates
  enthält also, was sein Spezialist ausgegeben hat, und das ist der einzige Ort,
  an dem es ehrlich landen könnte.

Jeder Ledger-Eintrag trägt daher zwei Zuordnungen: die Delegation, die ihn
gemacht hat, für das Panel, und die nächstgelegene Agent-Zeile, auf die er
gebucht wird, für den Monat.

Die beiden sind für jede Anfrage gleich, die ein veröffentlichter Delegate auf
eigene Rechnung stellt, und weichen nur unter einem Inline-Spezialisten
voneinander ab — dessen Panel seinen eigenen Anteil behält, während seine
Ausgaben die Zeile seines Vorfahren erreichen.

!!! important "Die Zeile des Parents ist die Autorität; die Zeile eines Kindes ist ihr Anteil daran"

    Ein Delegate gibt in das gemeinsame Ledger aus, und **jeder Eintrag in diesem
    Ledger trägt die Delegation, die ihn gemacht hat**. Die Kosten einer
    Delegation sind die Summe ihrer eigenen Einträge — der Anfragen, die ihr
    eigener Agent gestellt hat, einmal bepreist, durch dieselbe Abfrage, die auch
    die Summe des Runs benutzt. Sie sind in beiden Modi und in jeder Tiefe exakt,
    und sie hängen nicht davon ab, wann die Delegation zufällig abgerechnet
    wurde.

    Genau davon hingen sie einmal ab, und es waren zwei Defekte. Die Zahl war der
    *Zuwachs* der gemeinsamen Summe über die Delegation hinweg, sodass eine
    Delegation im Hintergrund — abgerechnet, wenn sie das nächste Mal abgefragt
    wird, was nach der Antwort des Parents sein kann — alles aufsog, was der
    Parent zwischenzeitlich ausgegeben hatte: Ein Delegate, der 0,01 $ ausgegeben
    hatte, wurde mit 0,51 $ festgehalten, wenn der Parent danach 0,50 $ ausgab.
    Und ein Delegate, der weiter delegiert, hatte die Ausgaben seiner eigenen
    Delegates in seinem Fenster, die deren Zeilen erneut festhalten, sodass seine
    Monatssumme seine Enkel mitzählte.

    Das mit einem Ledger *pro Agent* aufzuteilen bleibt das Design, das zu
    vermeiden ist — genau das hindert das Cap des Parents daran, überhaupt zu
    binden. Ein Ledger, zugeordnet, behält beide Eigenschaften: Das Cap des
    Parents sieht jede Anfrage vor der nächsten, und jede delegierte Zeile sagt,
    was dieser eine Agent ausgegeben hat, seine eigenen Inline-Spezialisten
    eingeschlossen und seine veröffentlichten Delegates ausgeschlossen.

    Die Zeile des Parents bleibt die Autorität für den Run. Ihr `cost_usd` ist das
    ganze Ledger, Delegates eingeschlossen, und das ist es, was der Organisation
    berechnet wird; die Child-Zeilen teilen dasselbe Geld nach Agent auf und
    addieren nie etwas hinzu. `cost_is_partial` gilt ebenfalls je Zeile: Ein
    Parent auf einem Modell, das `genai-prices` nicht kennt, macht die Summe des
    Parents zu einer Untergrenze und sagt nichts über einen Delegate, der auf
    einem bepreisten Modell lief.

    Das `started_at` und `ended_at` einer delegierten Zeile sind die **eigene**
    Spanne der Delegation, abgelesen am Task-Handle, das die Bibliothek stempelt,
    wenn der Delegate startet und wenn er endet — nicht der Moment, in dem die
    Zeile abgerechnet wurde. Von der Abrechnung gelesen, erschien eine Delegation
    im Hintergrund als Run ohne Dauer zur falschen Zeit, einsortiert nach Arbeit,
    die vor ihr fertig war; zwei, die sich tatsächlich überlappten, wurden im
    selben Augenblick festgehalten, ohne dass etwas das sagte. Ein terminales
    Handle mit einem Ende, aber ohne Start — ein Delegate, der abgebrochen ist
    oder scheiterte, bevor er zu laufen begann — hält eine Spanne der Länge null
    an diesem Ende fest, nie ein Null; und wo die Bibliothek ablehnt, bevor
    überhaupt ein Handle existiert — eine unbekannte `chat_trace_id` —, wird keine
    delegierte Zeile geschrieben. Eine Delegation, die auf einer Freigabe geparkt
    hat, spannt sich über jeden Turn, in dem sie lief: Ihr frühester Start wird
    über das Parken hinweg mitgeführt, so wie ihre Kosten (siehe unten), sodass
    die Zeile beginnt, wenn der Delegate zuerst begann, und endet, wenn er
    endgültig endete — nicht beim Fortsetzen, das sie abgerechnet hat. Die beiden
    werden nicht so summiert wie die Kosten; die ehrliche Antwort ist der Start
    des ersten Segments und das Ende des letzten.

**Eine Delegation, die auf einer Freigabe geparkt hat, ist mehr als ein Anteil.**
Ihre Turns liefen in verschiedenen Prozessen gegen verschiedene Ledger, und das
Ledger eines fortgesetzten Turns ist ein frisches Objekt, das nichts von vor dem
Parken hält — was die Child-Zeile festhält, ist also jedes Segment zusammen: Der
geparkte Zustand behält, was die Delegation beim Stoppen gekostet hatte, und der
Turn, der sie beendet, addiert seinen eigenen Anteil. Eine Zeile wird
geschrieben, einmal, von dem Turn, in dem die Delegation endet — ein Delegate,
der zweimal parkte, hinterlässt drei Segmente und eine Zeile.

`cost_is_partial` wird auf dieselbe Weise mitgeführt, und zwar aus einem Grund,
den das Geld nicht teilt: Es gilt jetzt je Zeile statt je Run, sodass ein
Delegate, der _vor_ der Freigabe eine unbepreiste Anfrage stellte und auf einem
bepreisten Modell fortsetzte, sonst auf seiner Zeile exakte Kosten behaupten
würde. Das Flag ist wahr, wenn es für irgendein Segment wahr war.

Das ist es wert, gesagt zu werden, weil der Fehlschlag, den es ersetzt, unsichtbar
war. Die Zeile hielt früher nur das fest, was der Delegate _nach_ dem letzten
Fortsetzen ausgegeben hatte, und das ist in der gewöhnlichen Form — erst die
Arbeit tun, dann um Erlaubnis bitten, auf das Ergebnis hin zu handeln — die kleine
Hälfte. Nichts ging in der Summe daneben, denn das Geld lag die ganze Zeit in der
Zeile des Parents; falsch war jede Zahl, die „was hat dieser Delegate gekostet"
beantwortet.

Die Child-Zeile ist das, was zwei verschiedene Fragen beantwortbar macht, und sie
wollen entgegengesetzte Arithmetik:

| Die Frage | Child-Zeilen |
| --- | --- |
| **Was schuldet die Organisation?** | **ausgeschlossen** - die Zeile des Parents enthält diese Token bereits, beides zu zählen stellt der Organisation also eine Anfrage doppelt in Rechnung |
| **Was hat _dieser Agent_ diesen Monat gekostet?** | **eingeschlossen** - die Zeilen eines Delegates sind der einzige Ort, an dem seine eigenen Ausgaben festgehalten sind, und jede hält die eigenen Anfragen dieses Agents und die seiner Inline-Spezialisten ([#228](https://github.com/vstorm-co/agenticos/issues/228)), aber nicht die seiner veröffentlichten Delegates, die eigene Zeilen haben |

Die zweite ist das, was „der Researcher hat diesen Monat 40 $ gekostet"
beantwortbar macht, und sie ist es, worauf ein Nutzungsbericht je Agent oder ein
Budget-Alert auf diesen Agent auslöst. Die Monatszahl der Organisation trägt
zusätzlich die Ausgaben für Ingestion, die Zahl je Agent nicht: Eine gemeinsame
Wissensdatenbank zu indexieren sind niemandes Agent-Ausgaben.

Eine fehlgeschlagene Child-Zeile wird ebenfalls an die Regel des Parents
gehalten, was `error` sagen darf. Was unter einem Delegate auslöst, ist ein
Modell-Client, dessen Nachricht die URL der fehlschlagenden Anfrage tragen kann —
samt Schlüssel, auf einem eigenen Endpunkt —, also speichern die Zeile und der
Abschlussframe der Delegation denselben kontrollierten Satz wie die Zeile des
Parents, und der eigene Text des Providers geht ins Server-Log. Ein Delegate, den
sein Usage-Limit oder eine Budget-Obergrenze gestoppt hat, behält die Nachricht
des Limits unversehrt: Das ist eine Obergrenze, die ihre Arbeit tut, kein
Fehlschlag, der zu diagnostizieren wäre.

Die Regel reicht auch bis ins Transkript des _Parents_. Wenn ein Agent im
Hintergrund delegiert, fragt er `check_task` und `wait_tasks` nach dem Ausgang
ab, und was diese antworten, wird zu einer Tool-Aufruf-Zeile in der Unterhaltung
— unversehrt gespeichert, denn eine Tool-Rückgabe ist die eigene Antwort des
Tools und nicht etwas, das diese Plattform verfasst hat. Also nennen sie die
Klasse der Exception, statt die Nachricht des Providers zu wiederholen, und das
ist `subagents-pydantic-ai` 0.2.20 und der Grund, warum die Untergrenze dort
liegt.

**Die gefensterte Zahl des Dashboards trägt es ebenfalls.** `GET /stats/usage`
antwortet mit einem `cost`-Block für den Zeitraum, den der Filter gewählt hat,
und dieser Block sind Runs _plus_ Ingestion — dieselbe Arithmetik, mit der das
monatliche Cap gemessen wird — mit `model_usd` und `ingestion_usd` daneben, damit
ein Leser sehen kann, wohin das Geld ging, ohne zu subtrahieren. Bis 0.0.152
meldete er allein die Modellhälfte, was zwei verschiedene Definitionen von Kosten
auf eine Karte brachte: Die Schlagzahl bewegte sich mit dem Zeitraumfilter und
zählte Runs, während die Zeile „seit Monatsbeginn" darunter die ganze Rechnung
zählte, und nichts sagte, dass sie verschiedene Fragen beantworteten. Auf einem
Deployment, das Dokumente indexiert, widersprachen sie sich schlicht.

Bei `scope=own` ist die Ingestion-Hälfte null statt ein Anteil: Ein Dokument wird
von einem Worker indexiert und `ingestion_spend` hält keinen Nutzer fest, einer
Person das Fenster für eine Sammlung zu berechnen, die jemand anderes
synchronisiert hat, hieße also, ihre Ausgaben zu erfinden.

**Jede Abfrage muss sagen, welche der beiden sie beantwortet**, und die erste
Spalte ist die Voreinstellung. Die Zahl seit Monatsbeginn und die Aufschlüsselung
je Agent dahinter schließen Child-Zeilen aus, sodass sie sich auf die Summe
darüber addieren — und die Nutzungs-E-Mail der Organisation meldet dieselbe Summe
statt eine Summe aus einer von ihnen. Nur eine Frage, die _über einen Agent_
gestellt wird, schließt sie ein. Drei dieser fünf Abfragen gingen ohne diese
Unterscheidung live und meldeten je 1,40 $ für 1,00 $ Arbeit; kommt eine neue
hinzu, ist die Voreinstellung die sichere.

#### Die zwei Anbieterfragen brauchen eine dritte Antwort { #the-two-vendor-questions-need-a-third-answer }

**Nach Provider** und **nach Schlüssel** können keine der beiden Spalten
benutzen, und das falsch zu machen ist auf dem Bildschirm unsichtbar.
Child-Zeilen auszuschließen summiert korrekt und ordnet das Geld des Delegates
dann dem Anbieter des _Parents_ zu, weil das der Provider auf der summierten
Zeile ist: Ein Orchestrator auf OpenAI, der 0,40 $ Arbeit an einen Agent auf
Anthropic delegierte, meldete `openai $1.00`und überhaupt keine Anthropic-Zeile.
Sie einzuschließen meldete`openai $1.00` + `anthropic $0.40` — mehr als die
Rechnung.

Diese beiden summieren also die **eigenen** Ausgaben jedes Runs: seine Kosten
abzüglich der Kosten seiner direkten Delegationen. `openai $0.60` +
`anthropic $0.40`, was zugleich die richtige Zuordnung und die richtige Summe
ist. Es verschachtelt sich — einem Delegate, der weiter delegiert hat, werden
seine Enkel dadurch herausgerechnet, einmal — und über jede Zeile summiert kommt
es immer noch auf die Rechnung, weil die Kosten jedes Kindes von seiner eigenen
Zeile addiert und von der seines Parents entfernt werden. Ein Schlüssel
funktioniert genauso, und er zählt mehr: Ein Schlüssel ist das, was jemand
rotiert, wenn eine Rechnung falsch aussieht.

### Das Budget eines Sprachanrufs { #a-voice-calls-budget }

Ein [Sprachanruf](voice.md) ist ein Run, und seine Ausgaben zählen gegen die
Budgets des Agents und der Organisation wie jede andere. Drei Dinge sind anders,
weil sich ein Anruf nicht vor jeder Anfrage prüfen lässt, wie es bei einem
Text-Run geschieht:

- **Bevor er beginnt**, wird die längstmögliche Dauer des Anrufs mal der
  Worst-Case-Minutenpreis des Modells gegen das verbleibende Budget geprüft. Ein
  Anruf, der sich nicht bezahlen ließe, wird abgelehnt, statt begonnen und
  abgeschnitten zu werden.
- **Während er läuft**, wird jede Antwort beim Abschluss auf den Run gebucht,
  und die Ausgaben des Monats werden alle 15 Sekunden neu gelesen, sodass
  andere Runs, die inzwischen ausgeben, gesehen werden. Ein Budget, das mitten
  im Anruf ausgeht, bekommt einen gesprochenen Satz und beendet den Anruf,
  festgehalten als `budget_exceeded`.
- **Seine Länge ist die des Agents.** Ein Anruf dauert höchstens so lange wie
  der längste Anruf des Agents, standardmäßig 10 Minuten und höchstens 50; ein
  eigenes Kontingent an Anrufminuten gibt es nicht, die Budgets sind also die
  einzige Grenze dessen, was Anrufe ausgeben.

Einen Anruf, dessen Prozess gestorben ist, schließt der Voice-Sweep zu den
Kosten, die sein letzter Heartbeat festgehalten hat — anders als einen Text-Run,
dessen Ausgaben mit seinem Prozess sterben.

### Arbeit aus eigener Initiative { #proactive-work }

Nächtliche Vorschlags- und Briefing-Runs werden unter dem veröffentlichten **AgenticOS**-Starter-Agent der
Organisation (Slug `agenticos`) aufgezeichnet, damit jeder eine Zeile, Kosten und
eine Spur hat; der Starter läuft jedoch nicht und wählt das Modell nicht: Jeder
solche Run trägt die [Systemrolle](#system-agents), die die Arbeit erledigt hat.
Das eigene Proaktivitätsmodell und die Limits wählen Sie unter **Organisationen →
Mitglieder → Proaktivität**.

Aktivität zeigt das Symbol und den Filter
**Proaktiv**, die Modellanfragen und ihre Kosten sowie den aufgezeichneten
Austausch einschließlich Tool-Ergebnissen und der strukturierten Endantwort.
Fehlgeschlagene Prüfungen behalten den Austausch, der vor dem Fehler vorlag. Diese
Aufzeichnungen erfordern `runs:view`, wie andere Aktivitätseinträge, und erzeugen
keine Unterhaltungen im Chat. Ältere Runs können nie aufgezeichnete Austausche
nicht wiederherstellen; zu große Aufzeichnungen sagen ausdrücklich, dass sie
gekürzt wurden.

Das Modellfeld verwendet dieselbe Auswahl für Anbieter, Modell und Vault-Schlüssel
wie der Agent Builder. Mit `models:manage` kann ein Mitglied dort ein
Modellprofil erstellen; ohne diese Berechtigung wählt es ein vorhandenes Profil.
Ein neues Profil wird sofort gespeichert. **Speichern** übernimmt die Auswahl
für die nächtlichen Vorschläge. Das Briefing listet vorhandene Funde ohne Modellaufruf. Beobachtungen durch ausgewählte
Agenten teilen das Limit pro Person.

Die Plattform kann ein wenig aus eigener Initiative tun, und tut nichts davon,
bis eine Organisation es einschaltet: die Karte **Proaktivität** auf ihrer
Mitgliederseite (`budgets:manage`). Eingeschaltet liest ein Hintergrundjob die
letzten Anfragen jeder Person an den Tagen und zu der Stunde, die die
Organisation gewählt hat - in der Zeitzone jeder Person oder eine Stunde vor der
Arbeitszeit, die ihr Profil angibt - und schlägt eine Routine für eine Anfrage
vor, die sie immer wiederholt, ein Profil oder die ersten Nachrichten, die ihr
leerer Chat anbietet ([Konsole](console.md#chat)).

Jeder ist ein Modellaufruf,
auf dem Modell, das die Organisation beim Einschalten gewählt hat (es gibt keinen
Standard: `proactive_model_profile_id` ist Pflicht), in der Run-Historie als Run
der Oberfläche **proactive** festgehalten und wie jeder andere auf das Budget der
Organisation angerechnet. Eine Person kann sich unter **Einstellungen →
Assistent** ausnehmen.

Jede Modellanfrage eines solchen Runs - die erste und jeder erneute Versuch -
wird gegen das Proaktivitäts-Ausgabenlimit der Person, das Monatsbudget des
zugeordneten Agents und das der Organisation geprüft. Ein Run, der eines davon
unterwegs erreicht, hält dort an, endet mit `budget_exceeded` und behält, was er
ausgegeben hat. Solche Runs zählen zu keiner Abteilung.

Der nächtliche Blick wird 20 Stunden nach seinem eigenen letzten Versuch
fällig. Beobachtungen und Speicherwartung verschieben diesen Zeitpunkt nicht.
Beobachtungen zählen weiterhin zum persönlichen Proaktivitätsbudget.

Ein erfolgreicher Blick speichert die Person und einen Hash jedes gelesenen
Prompts, ohne den Text zu kopieren. Das Abschließen einer bereits gelesenen
Genehmigungs- oder Fragepause löst daher keinen weiteren bezahlten Modellaufruf
aus. Ein zurückgestellter Prompt bleibt ungelesen, bis ein späterer Blick ihn
berücksichtigt; geänderter Text ist wieder neu. Fehlgeschlagene Modellaufrufe
markieren keine Prompts als gelesen.

Nach dem Upgrade verschieben alte Hintergrund-Runs ohne Rollenzuordnung den
nächsten Blick nicht. Bestehende Nachrichten haben keinen Lesenachweis, sodass
geeignete aktuelle Prompts einmal nachgeholt werden können. Die üblichen
Schalter und Budgets gelten weiterhin.

Der nächtliche Job liest nur einen Prompt, der den Eingabe-Guardrail des Agents
passiert hat, an den er ging, denn das Proaktivitätsmodell hat keine eigenen
[Guardrails](reference/capabilities.md#guardrails):

- Ein Prompt, den ein Guardrail abgelehnt hat, bleibt draußen.
- Ein Prompt, den kein Run angenommen hat, bleibt draußen: einer an einen
  archivierten Agent, einer, der abgelehnt wurde, bevor sein Run begann, und ein
  Chat-Prompt, der an einen Workflow geht.
- Ein Prompt, dessen Run noch läuft, wartet. Der Job liest ihn in einer späteren
  Nacht, wenn der Run beendet ist.
- Stoppt ein Run vor seiner ersten Model-Anfrage, zum Beispiel am Budget, lässt
  der Job den Eingabe-Guardrail dieses Runs über den Prompt laufen und lässt aus,
  was er blockiert. Gibt es die Agent-Version nicht mehr, bleibt der Prompt draußen.
- Hat die Aufbewahrung den Run gelöscht, liest der Job den Prompt nur, wenn eine
  Antwort eines Models auf ihn folgt. Ein Prompt von vor Version 1.36.0 wird
  genauso gelesen, also bleibt die Ablehnung eines Eingabe-Guardrails draußen,
  denn sie hat keine Antwort hinterlassen. Ein gesprochener Turn zeichnet kein
  Model auf, also bleibt er draußen, sobald sein Run weg ist.

Routinen-Prompts werden mit der festgelegten Agent-Version, der Version der
benannten Umgebung oder der aktuellen Agent-Version geprüft, wie beim Start
der Routine. Ein fehlendes Ziel oder eine unlesbare Spec wird ausgelassen, ebenso
eine Routine, deren letzter Lauf abgelehnt wurde. Eine bereits gestartete Routine,
deren letzter Run durch die Aufbewahrung gelöscht wurde, wird ebenfalls ausgelassen:
Ein unbekanntes Ergebnis kann eine Ablehnung nicht aufheben.

Ein Prompt, den ein Guardrail geschwärzt hat, passiert, und der Job liest ihn so,
wie er gespeichert ist, also ungeschwärzt
([#2655](https://github.com/vstorm-co/agenticos/issues/2655)).

Darüber hinaus begrenzt das **Limit für Arbeit aus eigener Initiative** der
Organisation die Runs jeder Person in einem Kalendermonat - standardmäßig 1 $,
auf derselben Karte eingestellt (`proactive_limit_usd`). Eine Person, bei der
nichts Neues passiert ist, kostet nichts: Der Job ruft das Modell nur, wenn es
etwas zu lesen gibt.

**Beobachtungen** laufen durch den ausgewählten veröffentlichten Agenten,
mit demselben Runner wie Chat und Routinen sowie seinen eigenen Anweisungen und
seinem Modell. Sie werden getrennt eingeschaltet (`proactive_watches_enabled`)
und teilen das Proaktivitätsbudget je Person, nicht das Briefing-Modell.
Erstelle sie unter **Routinen**, neben den Zeitplänen eines Agenten mit
**Beobachten und informieren**, neben einem persönlichen Konto oder im privaten
Chat. Wähle Agent, Konto, Intervall und optionales Ende. Die Beobachtung folgt
Veröffentlichungen, einer benannten Umgebung oder einer unveränderlichen
Version. Die Organisation bestimmt das Mindestintervall
(`proactive_watch_min_minutes`).

Die Veröffentlichung muss diesen persönlichen Katalogdienst bereits einbinden.
Eine Beobachtung aktiviert keine fehlende Bindung und ersetzt keinen Agenten.
Eigene Server ohne persönliche Katalogbindung werden hier nicht unterstützt.
Die Erstellung genehmigt das konkrete Konto und seinen Endpunkt, die gemeinsame
Teilmenge der Tool-Listen von Konto und Agent sowie die derzeit angehängten
Wissensbasen und Kontextdateien. Spätere Veröffentlichungen dürfen Zugriff
entfernen, aber keine Konten, Tools oder Quellen hinzufügen. **Aktuelle Quellen
erneut genehmigen** erneuert diese Zustimmung ausdrücklich. Ein neues primäres
Konto ersetzt das genehmigte Konto nicht.

Jede Prüfung ist ein gewöhnlicher **proactive**-Run des tatsächlichen Agenten
und seiner Version. Quelltools brauchen `readOnlyHint`, und ein Lesetool, vor dem
das MCP-Binding des Agenten fragt, bleibt bei der Prüfung außen vor. Verfügbar sind das
genehmigte Konto, Wissen/Kontext, Guardrails, Planung und Systemerinnerungen;
Web, Sandbox, ausführbare Skills, Speicherschreibzugriffe und Delegation sind
nicht verfügbar. Erforderliche interaktive Genehmigungen verhindern die
Einrichtung und werden nicht umgangen. Mitgliedschaft, Ausführungsrecht,
Quellzustimmung, Pause und Ablauf werden vor Tools und Ergebnisspeicherung
nochmals geprüft.

Neue Funde behalten ihre stabile Beobachtungs-/Element-ID im persönlichen
Posteingang und erscheinen im Quellchat; außerhalb des Chats erstellte
Beobachtungen verwenden den primären Chat. Nur ausdrücklich gewünschte dringende
Funde senden zusätzlich eine sofortige Benachrichtigung. Im Standardmodus
**Nur bei relevanten Änderungen** gibt es ohne Änderung keine Chatnachricht
oder Abschlussbenachrichtigung. Bei fehlendem Chatzugriff
bleibt der Fund im Posteingang und `delivery_unavailable` wird aufgezeichnet.

Der letzte Versuch ist von der letzten erfolgreichen Prüfung getrennt. Eine
Modellantwort ohne erfolgreichen Quellzugriff oder mit ungelöstem Lesefehler ist
`not_completed`. Nicht verfügbare Quellen und entzogener Zugriff sind explizit;
`budget_paused` bedeutet verbrauchtes Budget. Diese Fehler verschieben den
Erfolgszeitpunkt nicht. Unerwartete Fehler lassen den Job weiterhin fehlschlagen.

`0261_watch_attempt_status.py` beginnt die Versuchshistorie ohne erfundene ältere
Erfolge. `0262_watch_agent_sources.py` erhält IDs, Funde, Intervall und
Aktivierungszustand, erfindet aber keine Agentenzuordnung. Bestehende
Beobachtungen zeigen `needs_agent` und rufen kein Modell auf, bis ihr Eigentümer
einen veröffentlichten Agenten und seine Quellen bestätigt. Das Löschen einer
Beobachtung entfernt Ursprung und Quellenzustimmung eines laufenden oder
wartenden Runs nicht.

Erstellung und Änderung erfordern die eigene angemeldete Sitzung oder den
vertrauenswürdigen privaten menschlichen Chat. Gewöhnliche API-Schlüssel,
Publisher-Ersatzkontext, Hintergrundroutinen und Identitätsübernahme können diesen
Dauerzugriff nicht erteilen. Die Plattform-MCP-Tools `list_watches`, `create_watch`,
`update_watch` und `delete_watch` verwenden denselben Dienst und dieselben IDs.
Vollständige private Chat-Aufträge erstellen oder ändern sofort; Veröffentlichung,
Einladungen, Löschen und sofortiges Ausführen behalten ihre Genehmigungsregeln.

Eine Beobachtung kann **Nach jeder Prüfung, auch ohne Änderungen** wählen
(`report_mode: every_check`). Jede erfolgreiche Prüfung liefert dann den
vereinbarten Bericht in den Quellchat, auch ohne neue Funde, und verwendet das
gemeinsame Benachrichtigungssystem. Fehlgeschlagene oder nicht verfügbare
Lesezugriffe werden nie als unveränderter Stand gemeldet. Die Aktivierungszeit
bleibt im Job; der Berichtsmarker wird mit den Ergebnissen gespeichert. Eine
Wiederholung derselben abgeschlossenen Aktivierung sendet keinen zweiten Bericht
und bezahlt keine zweite Prüfung. Ein weiterer Klassifikationsaufruf entfällt.

Zeitpläne und Beobachtungen erben deine Benachrichtigungseinstellungen.
**Benachrichtigungen für diese Routine** erlaubt beliebige Kombinationen aus
E-Mail, Geräte-Push, Slack, Telegram, Mattermost, Microsoft Teams und SMS oder nur
die App. `notification_channels: null` erbt; eine leere Liste verhindert externe
Zustellung. Persönlich ausgeschaltete Kanäle bleiben aus. Wartende Sendungen
prüfen die aktuelle Richtlinie; Pause oder Löschen stoppt sie. Verpflichtende
Sicherheits-/Konfigurationshinweise bleiben verpflichtend. Bereits vom Anbieter
angenommene Nachrichten lassen sich nicht zurückrufen.

Wähle unter **Einstellungen → Benachrichtigungen** ausdrücklich einen verknüpften
privaten Chat je Plattform für die aktuelle Organisation. Eine Kontoverknüpfung
allein aktiviert nichts. Gruppenchats, fremde Konten und Bots anderer Organisationen
sind ausgeschlossen. E-Mail und Push behalten ihre Einrichtung. Die Chatauswahl
bei den Ereigniseinstellungen bestimmt, welche Plattform du gerade bearbeitest und welche Plattform seine
Spaltenüberschrift für alle Ereignisse ein- oder ausschaltet.

Ein Ziel bindet die konkrete Kontoverknüpfung und Bot-Autorisierung. Entknüpfen,
erneutes Verknüpfen oder ein anderer Bot-Token/Server erfordern eine neue Auswahl.
Wartende Sendungen wechseln nie automatisch das Ziel. Vor dem Senden werden
Mitgliedschaft, Kontostatus, Bot-Richtlinie, SMS-Verknüpfungsfrist, Einstellungen,
Ressourcenzugriff und gemeinsamer Fallstatus erneut geprüft. Ohne Entscheidungsrecht
enthält ein Genehmigungshinweis nur die Tatsache des Wartens, keinen Entscheidungslink.

Chatplattformen bieten keinen gemeinsamen idempotenten Sendevertrag. Ein
unbestätigter Versand erhält einen persistenten Versuch: Timeout, Anbieterfehler
oder Worker-Ausfall bleiben als sichtbarer Fehler erhalten. Ein Slack-HTTP-429,
der die Anfrage ausdrücklich ablehnt, erlaubt nach `Retry-After` einen erneuten
Versuch, höchstens fünf Claims insgesamt. Jeder Versand löscht zunächst die
Retry-Freigabe; ein Absturz dieses Versuchs wiederholt ihn nicht. Das Zurückstellen
entwertet das alte Übergabe-Token. Andere Chatfehler sind endgültig. E-Mail und
Push behalten ihre Wiederholungsregeln.

Slack-Hinweise nutzen begrenzte Klartextblöcke und **Open in AgenticOS** zum selben
autorisierten Fall in der Konsole. Namen und Inhalte erzeugen keine Erwähnungen
oder automatischen Vorschauen. Ohne Entscheidungsrecht bleibt nur der Wartehinweis
ohne Entscheidungslink. Zustellung bezeichnet Plattformannahme; Bestätigung bleibt
eine ausdrückliche Entscheidung im gemeinsamen Fall. Migration
`0273_notification_safe_retries.py` gewährt bestehenden Zeilen keine Retry-Freigabe.
Ein Downgrade stellt einen Chatversuch wieder her.

Migration `0271_notification_routes.py` ergänzt Ziele und Autorisierungsidentitäten.
Leere die Worker und aktualisiere API/Worker gemeinsam, bevor du neue Kanäle wählst.
Bestehende Konten bleiben aus. Ein Downgrade entfernt Chatziele, deren Versandhistorie
und Einstellungen und begrenzt Routineauswahlen auf E-Mail/Push; externe Sendungen
bleiben bestehen. `0263_routine_notification_policy.py` führte die ursprünglichen
Routineeinstellungen ein.

### Budgetpausen { #routine-budget-pauses }

Erreicht eine Routine ihr eigenes Monatslimit, erhält ihre besitzende Person
eine Budgetmeldung je Zeitraum und konfiguriertem Limit. Eine Beobachtung nennt
das gemeinsame Budget für proaktive Arbeit dieser Person und verweist zur
Prüfung an die Administration. Die Prüfung stoppt vor dem Öffnen eines Laufs
oder einem Modellaufruf; die Meldung nennt die Monatsausgaben. Die bestehenden
Budgetpräferenzen und die Kanalgrenzen der Routine gelten weiterhin.

Die Meldung öffnet einen bearbeitbaren Fall für diese Aufgabe und diesen Monat.
Weitere Prüfungen verwenden denselben Fall. Bestätigen oder Stummschalten
storniert ausstehende Zustellungen. Hat die nächste Aktivierung wieder Budget
oder wird die Aufgabe entfernt, werden ihre offenen Budgetfälle erledigt und
ausstehende Zustellungen storniert. Ein geändertes Limit erlaubt eine neue
Meldung bei dessen Erreichen; ein stummgeschalteter Fall bleibt im Monat stumm.

### Routinezugriff { #routine-access }

Eine Routine hat eine **Zugriffsprüfung**: die Quellen, die sie erreichen darf, als
Obergrenze, und eine Einstellung für jedes Tool ihres Agents. Der Ersteller öffnet sie
als **Routinezugriff** (Routine access) über den Schild in der Zeile der Routine, über einen Blocker
oder während der Einrichtung. Zuerst öffnet sich der Tab **Tools**. Der Tab **Quellen** (Sources)
listet die geprüften Quellen nach Art auf - Capabilities, Skills, Wissensdatenbanken,
Tabellen, Konten - und markiert eine nicht verfügbare Quelle in ihrer Zeile mit einem
Link zur Behebung. Ein Banner nennt den wichtigsten Grund für eine nötige Prüfung, und
ein Blocker öffnet den Tab, den er betrifft.

Jedes Tool steht auf **Frei ausführen**, **Zuerst fragen** oder **Aus**. Die Zeilen sind
nach Capability, Konto und Plattform gruppiert und als Lesen oder Ändern gekennzeichnet.
**Alle festlegen** bietet **Wie der Agent**, **Bei allem nachfragen** und **Frei
ausführen, wo erlaubt**. Für einen Aufruf gilt:

1. **Aus** verbirgt das Tool vor dem Modell und lehnt den Aufruf ab, falls er trotzdem
   erfolgt.
2. Eine Bestätigung, die der Agent, ein MCP-Binding oder die Plattform verlangt, fragt
   immer. Ein Schloss kennzeichnet diese Tools: Eine Routine hebt nie eine Bestätigung
   auf, die ihr Agent, eine Verbindung oder die Plattform verlangt, und **Frei
   ausführen** wird nur angenommen, wo der Agent das Tool ohne Rückfrage laufen lässt.
3. **Zuerst fragen** parkt den Aufruf zur Bestätigung.
4. **Frei ausführen** führt ein lesendes Tool aus. Ein Tool, das etwas ändert, läuft
   ohne Rückfrage, und der Freigabeeintrag nennt den Ersteller als Zustimmenden
   (`decided_via = "standing"`). Dafür muss der Ersteller zum Zeitpunkt des Aufrufs
   `approvals:decide` haben und die Organisation `chat_may_waive_approvals` erlauben;
   fehlt eines davon, fragt der Aufruf.
5. Ein Tool ohne eigene Einstellung folgt dem Standard des Modus: Ein lesendes Tool
   läuft, ein Tool, das etwas ändert, fragt.

Gespeichert wird eine Einstellung nur, wo sie von diesem Standard abweicht. Auch **Zuerst
fragen** bei einem Tool mit Schloss wird nicht gespeichert: Es ist dort neben **Aus** die
einzige Wahl, also folgt die Routine dem Agent, sobald er nicht mehr fragt. Jede Zeile
sagt außerdem, was ein Aufruf jetzt tut, die Bestätigungen des Agents eingeschlossen.

**Delegierte Agenten** (Delegate agents) ist eine weitere Zeile für die Delegaten als Ganzes: Ihre Tools,
die etwas ändern, fragen, außer die Zeile steht auf **Frei ausführen**; das braucht
dieselbe Berechtigung und Organisationseinstellung. Delegaten werden nicht Tool für Tool
eingestellt. Schreibzugriffe auf AgenticOS Virtual Tables laufen innerhalb ihrer
aktuellen Tabellen- und Operationsfreigaben; eine ausdrückliche Bestätigungsrichtlinie
des Agents gilt weiterhin für sie. Der Codemodus bleibt für Routinenläufe deaktiviert.

Die Einstellung eines MCP-Tools nennt die konkrete Verbindung und den eigenen Toolnamen
des Servers. Das Senden von Mails zu erlauben, erlaubt daher weder Löschen noch
Schreiben auf einem anderen Konto. Persönliche Konten werden nur angeboten, wenn die
Routine als ihr Ersteller handelt. Ein Plattform-Tool wird allein benannt: Die Routine
erreicht die Plattform nur als ihr Ersteller. Die Toolliste stammt aus dem gespeicherten
Katalog jeder Verbindung; ein Konto mit unbekannter Liste wird genannt und braucht eine
Verbindungsprüfung, bevor seine Tools angezeigt werden können.

Das Erstellen einer Routine prüft ihren Zugriff sofort. Der Modus ist `reviewed`; jedes
Tool, das der Ersteller ohne Rückfrage laufen lassen darf, steht auf **Frei ausführen** -
jedes lesende Tool und jedes ändernde Tool, wenn der Ersteller die obigen Berechtigungen
in einer Konsolensitzung hat - und alles andere auf **Zuerst fragen**, Delegaten
eingeschlossen. Davon wird nur **Frei ausführen** bei einem ändernden Tool gespeichert;
der Rest ist der Standard des Modus.

`approvals:decide` haben Owner, Admin und Operator. Ein Builder kann also
Routinen erstellen, deren ändernde Tools fragen, ebenso eine Routine, die über einen
Schlüssel oder von einem Agent erstellt wird. **Zugriff vor dem Aktivieren prüfen** (Review access before enabling) speichert
die Routine stattdessen pausiert und öffnet die Prüfung. Das Routineformular hat keine
eigene Einstellung für Tool-Bestätigungen mehr.

Nur der Ersteller der Routine selbst liest und speichert ihre Prüfung: in einer
Konsolensitzung oder mit einem von ihm ausgestellten Schlüssel mit dem Scope
`personal:consent`. Das genügt für **Zuerst fragen**, **Aus** und **Frei ausführen** bei
einem lesenden Tool. **Frei ausführen** bei einem ändernden Tool, **Frei ausführen** für
Delegaten und **Dem Agenten vertrauen** (Trust the agent) brauchen zusätzlich eine Konsolensitzung. Ein Agent,
eine Sitzung mit Identitätsübernahme und ein Administrator, der für einen anderen
Eigentümer handelt, werden abgelehnt.

Das Speichern nennt die Prüfung, die die Person gesehen hat: Haben sich die Quellen, die
Tools oder die Routine seitdem geändert, wird es abgelehnt, und der Dialog lädt die
aktuelle Prüfung. Ein Tool, das beim Speichern fehlt, folgt dem Standard des Modus, also
ändert das Speichern dessen, was der Dialog zeigt, nichts. Eine gespeicherte Einstellung für ein Tool,
das gerade nicht angeboten wird, etwa auf einem Konto mit unbekannter Liste, bleibt
unverändert. Speichern aktiviert keine
pausierte Routine und wird als `routine.access_reviewed` mit dem Modus und der Anzahl der
Tools je Auswahl protokolliert.

**Zuerst fragen**, gewählt für ein Tool, das der Agent ohne Rückfrage laufen
lässt, wird gespeichert und gilt also auch dann, wenn das Tool später als Lesezugriff
gemeldet wird. **Aus** und **Zuerst fragen** für ein Tool einer MCP-Verbindung oder ein
Plattform-Tool gelten auch, wenn ein Delegat dieses Tool aufruft. Eine Routine, die auf
eine andere Ereignisquelle verschoben wurde oder deren Ersteller die Organisation
verlassen hat, wartet wieder auf die Prüfung ihres Erstellers und behält dafür ihr
**Aus** und **Zuerst fragen**, aber nicht ihr **Frei ausführen**.

Jeder zugelassene Run behält die Prüfung, unter der er startete; ein geparkter Run kann
keine spätere Prüfung übernehmen. Mitgliedschaft, Berechtigungen, Organisationsrichtlinie
und die Prüfung werden vor jedem Tool erneut geprüft. Jeder Aufruf, der mit Zustimmung
des Erstellers ohne Rückfrage läuft, schreibt trotzdem einen genehmigten Eintrag mit
seinen Argumenten.

**Dem Agenten vertrauen** steht in der Gefahrenzone des Dialogs. Eine vertrauende Routine
(`trust_agent`) nutzt die aktuellen Quellen und Tools des Agents ohne neue Prüfung;
**Zuerst fragen** und **Aus** gelten weiter, andere Tools folgen den Einstellungen des
Agents, Delegaten eingeschlossen. Ihr Dialog bietet statt **Frei ausführen** **Wie der
Agent** an, was keine dauerhafte Zustimmung braucht, und hat keine Zeile für Delegaten. Die Zeile der Routine zeigt das Abzeichen **Vertraut dem Agenten** (Trusts agent). Angeboten wird das nur für einen Zeitplan, nicht für eine Ereignisroutine, deren
Eingabe von außen kommt, einem Ersteller mit `approvals:decide`, in einer Organisation,
die **Routinen dürfen ihrem Agenten vertrauen** (Routines may trust their agent, `routines_may_trust_agent`) eingeschaltet hat.
Dieser Schalter steht neben dem Bestätigungsverzicht unter **Budget und Freigaben** (Budget and approvals), ist
in einer neuen Organisation an und wird von jemandem geändert, der sowohl `org:settings` als auch
`approvals:decide` hat; protokolliert
als `organization.routine_trust_changed`.

Eine vertrauende Routine prüft die persönlichen Ressourcen des Erstellers weiterhin:
seine persönlichen MCP-Konten, Terminal-Konten und den Plattformserver, der als er
handelt. Ein persönliches Konto oder Tool außerhalb der Obergrenze bleibt bis zur Prüfung
aus dem Run ausgeschlossen; ein neues Terminal-Konto oder ein neu hinzugefügtes
Plattform-Binding blockiert die Routine. Wachsen Organisationsquellen über die
Obergrenze hinaus, protokolliert der nächste Run `routine.access_expanded`,
benachrichtigt den Ersteller und verschiebt die Obergrenze. Gilt die Berechtigung, die
Organisationseinstellung oder der Zeitplan nicht mehr, wird die Routine blockiert
(`trust_not_allowed`), bis sie erneut geprüft wird.

Eine MCP-Verbindung der
Organisation, die als anderes Konto neu verbunden wurde, zählt als Wachstum: Die Routine
folgt dem Konto der Organisation, und Eintrag und Benachrichtigung nennen die
Verbindung. Eine fortgesetzte Routine wird als ihr Ersteller zugelassen, nicht als die
Person, die sie fortsetzt.

### Antworten fortgesetzter Routinen { #resumed-routine-answers }

Eine nach Bestätigung oder beantworteter Frage abgeschlossene Routine stellt ihre
Konsolenantwort in derselben Transaktion wie den Endzustand zu. Der gespeicherte
Auftrag enthält fertigen Text und Kennungen; ein Neustart benötigt keinen neuen
Modellaufruf. Zustellstatus, Chatnachricht und Abschlussmeldung werden gemeinsam
gespeichert. Gleichzeitige Versuche und Wiederholungen hängen keine zweite Antwort an. Ein
autorisiertes Konversationsereignis aktualisiert den offenen Quellchat nach dem
Commit, ohne ihn zurückzusetzen; ältere Abonnenten behalten ihren Ereigniswortschatz.

Der Worker prüft aktuellen Routinenzustand, Frist, erstellende Person und Ziel.
Chat-Zustellung prüft aktive Mitgliedschaft, Ausführungsrecht am Agenten und
aktuelles Schreibrecht im privaten Chat erneut. Archivierte Chats sind für neue
Nachrichten geschlossen. Bei unerreichbarem Ziel bleibt das Ergebnis in Aktivität
und die Zustellung wird als nicht verfügbar vermerkt. Datenbankfehler lassen den
Auftrag für bis zu drei Versuche offen; Administration → System → Hintergrundaufgaben zeigt
eine ausgeschöpfte Zustellung. Die Abschlussmeldung verlinkt den Chat nach
erfolgreicher Zustellung. Die Fortsetzung in externen Kanälen bleibt eigene Abnahmearbeit.

`0268_routine_answer_delivery.py` spielt keine historischen Ergebnisse nach.
API und Worker gemeinsam aktualisieren. Vor einem Downgrade ausstehende Aufträge
`deliver-routine-answer` abwickeln oder abbrechen, da er gespeicherte Übergaben
entfernt; bereits zugestellte Nachrichten bleiben erhalten.

### Störungsfälle { #routine-failure-incidents }

Ein fehlgeschlagener Routinenlauf, eine unzugängliche Beobachtungsquelle oder
ein fehlender Zielchat öffnet einen Fall für die besitzende Person. Weitere
Fehler aktualisieren dessen letzte Ursache und Lauf ohne erneuten Alarm.
Bestätigen lässt ihn bearbeitbar und still; Stummschalten gilt für diese Ursache
auch nach einer Erholung. Ein neuer Fehler nach bestätigter Erholung öffnet
denselben Fall erneut und sendet eine neue Meldung.

Der gemeinsame Runner meldet erste, fortgesetzte und nach einem Prozessabsturz
beendete Läufe. Unter terminalen Ergebnissen bestimmt nur der zuletzt gestartete
Hauptlauf den Zustand einer Routine; delegierte Unterläufe und verspätete
Abschlüsse älterer Läufe überschreiben ihn nicht. Eine Beobachtung erholt
sich erst nach einem bestätigten Quellenabruf; ein abgeschlossener Modelllauf
allein genügt nicht. Verspätete Prüfungen erhalten den neuesten Versuch und den
letzten erfolgreichen Abruf unabhängig voneinander. Erkannter Ablauf oder Entfernung
erledigt offene Blockaden und storniert Zustellungen. Pausierte, abgelaufene oder
gelöschte Routinen schreiben keine fertige Antwort in ihren Zielchat.

Beobachtungs- und Erholungszeiten schützen Entscheidungen vor Callback-Retries
und älteren Ergebnissen. Scheitert das Speichern einer Benachrichtigung, bleibt der neue Vorfall
erneut meldbar. Agenten- und Lauflimits teilen den Vorfall der besitzenden Person ohne eine
zweite Fehlermail. Organisations- und Abteilungsbudgets bleiben unabhängige
Finanzmeldungen, auch wenn die besitzende Person administriert. Ihr Routinenfall
bleibt in der App, wenn die Finanzmeldung sie bereits informiert. Die
Budgetpräferenzen gelten weiterhin.

`0266_routine_activation_clock.py` ergänzt die Zeiten ohne erfundene historische
Versuche. Vorhandene Fall-IDs für Beobachtungsfehler bleiben erhalten. API und
Worker werden gemeinsam aktualisiert: Der Zustellungsworker muss die neuen
Budgetmetadaten verstehen. Ein Downgrade entfernt die Zeiten, erhält aber Fälle,
Benachrichtigungen und Entscheidungen.

### Systemagenten { #system-agents }

Manche Arbeit gehört der Plattform selbst und braucht dennoch ein Modell. Eine
**Systemrolle** gibt ihr einen Eigentümer, den ein Betreiber sehen kann: eine
Konfiguration je Organisation und Rolle, nie eine Agent-Zeile, nie eine je Job und
nie dem Starter-Agent oder einem Agent zugeschrieben, dessen Anweisungen nicht
liefen (#2575). **Organisationen → KI und Dienste** (`budgets:manage`)
listet jede Rolle mit ihrem Modell, den Ausgaben dieses Monats und ihren letzten
Ausführungen.

| Rolle | Was sie tut | Konfiguriert |
| --- | --- | --- |
| `daily_briefing` | Der nächtliche Blick auf die Woche jeder Person und das daraus gebaute Briefing | Im Tab Proaktivität: dasselbe Modell und Limit, hier nur lesbar |
| `memory_maintenance` | Liest eine abgeschlossene zugelassene Runde einmal und hält die dauerhaften Fakten, Vorlieben und Entscheidungen darin als [Claims](reference/capabilities.md#memory-claims) fest | Hier: ein Schalter, ein Modell und ein eigenes Monatsbudget |

Daily briefing liest den aktuellen persönlichen Profilspeicher, den Speicher der Person mit dem Standardagenten und ältere Notizen. Vorschläge für Routinen und Agenten brauchen Belege aus mehreren Unterhaltungen oder Tagen und werden mit früheren Vorschlägen und vorhandenen Routinen verglichen. Memory maintenance gleicht aktuelle Einträge im Bereich der Quellunterhaltung ab und verlangt vor dem Speichern ein Zitat aus einer Nutzernachricht.

Die Gedächtnispflege benötigt den AgenticOS-Starter nicht. Ihr Run behält den Ursprungsagenten als Speicherreferenz und wird als `memory_maintenance` abgerechnet; ausgeführt werden nur die Extraktionsanweisungen der Plattform auf dem für die Rolle gewählten Modell. Entfernen oder Zurückziehen des Starters deaktiviert die Extraktion anderer veröffentlichter Agenten nicht.

Eine Rolle wird ausgeschaltet, nicht gelöscht. Die **Gedächtnispflege** benötigt
ein ausdrücklich gewähltes Modell und beachtet ihr Monatsbudget sowie die Obergrenze
der Organisation. Sie liest abgeschlossene Gesprächsrunden nur, wenn der Runner eine
reale Person mit Schreibrecht zugelassen hat: private Chats, verknüpfte Kanalnachrichten
und eigene Zeitplan- oder Workflow-Aufgaben. Embeds, API-Schlüssel, Identitätsübernahmen,
Ereignisse von Außenstehenden und Delegationen sind ausgeschlossen.

Der Auftrag bewahrt den ursprünglichen Empfängerkreis. Private Runden schreiben in das
Profil der Person oder ihre Beziehung zum Agenten; Gruppenrunden ausschließlich in den
Quellraum, auch bei allgemeinen Fakten. Nach der Modellantwort werden Mitgliedschaft
und Löschungen unter der Schreibsperre erneut geprüft. Ältere Aufträge ohne Empfängerdaten
bleiben auf private Web-Chats beschränkt. Die Pflege teilt und korrigiert keine Claims.
Deterministische Konsolidierung benötigt weder Modell noch Rolle.

### Was die Run-Historie zeigt { #what-run-history-shows }

**`GET /runs` listet nur Runs der obersten Ebene, und sein `total` zählt diese.**
Dieselbe Voreinstellung wie die Monatssumme der Organisation, und aus demselben
Grund: Ineinander verschränkt lassen sich die beiden Arten von Zeile nicht in
einer Kostenspalte lesen. Ein Fan-out aus drei Delegationen ist ein Run, der auf
der Seite 1,00 $ kostet und auf der Rechnung 1,00 $; zusammen gelistet waren es
vier Zeilen mit 1,00 $ + 0,40 $ + 0,40 $ + 0,40 $ neben einer Zahl seit
Monatsbeginn von 1,00 $, und beide Hälften hatten über verschiedene Fragen recht.

Die Liste nimmt dieselbe zweiseitige Arithmetik wie die Summen oben, aus
demselben Grund — sodass eine Oberfläche, die auf einen Agent eingeengt ist,
zeigt, was _dieser Agent_ getan hat, die Arbeit seiner Delegates eingeschlossen:

| Frage | Antwort |
| --- | --- |
| `GET /runs` | Runs, die jemand gestartet hat. `parent_run_id IS NULL` |
| `GET /runs?agent_id=<id>&include_delegations=true` | Die eigene Historie eines Agents. Das fragen das Panel Recent runs im Builder und `?agent=` in **Aktivität** (Aktivität), denn die Zeilen eines Delegates sind der einzige Datensatz darüber, was er selbst getan hat |
| `GET /runs?parent_run_id=<id>` | Was dieser Run delegiert hat — die Abfrage, für die `agent_runs_parent_run_id_idx` existiert. Hat Vorrang vor `include_delegations` |
| `GET /runs/<id>` | Ein Run, delegiert oder nicht. Wo ein Link aus einem Transkript landet |
| `GET /runs/<id>/transcript` | Die Turns dieses Runs, der Reihe nach - was eine Run-Detailansicht als Schritte rendert. Autorisiert, nicht besessen (unten) |

**Einen Run zu lesen ist autorisiert, nicht besessen.**

Ein Kollege, der `runs:view` hält, liest einen Run, den jemand anderes gestartet
hat. Die Autorität über einen Run liegt bei der Organisation, denn ein Run ist
das, was der Organisation berechnet wird und wofür sie zur Verantwortung gezogen
wird — und nicht Privateigentum dessen, der auf Los gedrückt hat.

Die Entscheidung liegt also im Service statt in einem Route-Gate: Er löst den Run
zuerst gegen die Organisation des Aufrufers auf und prüft dann `runs:view`.

Vier Konsequenzen:

- Ein Run in **einem anderen Tenant liest sich als abwesend** — derselbe 404, mit
  dem eine Id antwortet, die es nie gab, bis in den Body hinein —, sodass sich
  über die Antwort nicht herausfinden lässt, dass ein Run existiert.
- Ein Run, der **ohne Unterhaltung** lief (ein API-Aufruf, der keine
  `conversation_id` übergab), hat kein Transkript zu lesen und sagt das mit einer
  `conversation_id` von null statt mit einer leeren Liste, die sich als „er hat
  nichts getan" läse.
- Nichts davon weitet `GET /conversations/{id}/messages`, was **auf den Besitzer
  beschränkt** bleibt. Dass das Transkript eines Runs für einen Kollegen lesbar
  ist, darf den privaten Faden, in dem es steckt, nicht ebenfalls lesbar machen.
- Nur aktuelle Mitglieder des Raums können die Nachrichten und Dateien eines Raum-Runs lesen. Außerhalb des Raums zeigt `runs:view` Betriebsdaten wie Laufzeit und Verbrauch. Beide Transkriptansichten liefern eine leere Liste. Der Dateidownload gibt 404 zurück.

**Jeder Turn, den das Transkript ausliefert, trägt die Bewertungen, die Menschen
dazu hinterlassen haben** — den eigenen Daumen des lesenden Aufrufers, die Likes
und Dislikes der Organisation und den Kommentar der jüngsten negativen Bewertung.

Eine gewöhnliche Message-Zeile hält nichts davon, also werden sie in einem Zug
aus `message_ratings` gelesen und an die Turns geheftet. Ein Turn, den niemand
bewertet hat, trägt sie leer und liest sich genau wie eine gewöhnliche Message.

Das ist es, was die Run-Detailansicht die negativ bewerteten Antworten und die
dazu hinterlassenen Worte zeigen lässt — die Unterhaltungen hinter der
Qualitätszahl des Dashboards (#209) —, gelesen dort, wo der Run gelesen wird,
statt nur im Bewertungsexport für App-Admins.

Gezeigt wird der Kommentar einer **negativen** Bewertung, nie einer positiven,
und der jüngste, wenn ein Turn mehr als einen Einwand auf sich zog.

### Was die Aggregate des Dashboards zeigen { #what-the-dashboards-aggregates-show }

`GET /stats/usage` nimmt dieselben zwei Seiten und dieselbe Voreinstellung. Die
zusammengesetzte Antwort ist die Frage der Organisation, also zählt jeder Block
darin nur Zeilen der obersten Ebene: die Kosten des Zeitraums und ihre
Aufteilung nach Provider (die doppelte Rechnung oben), aber auch die Run-Summe,
die Tagesreihe, die Aufteilung nach Ausgängen, die Oberflächen, die
Latenz-Perzentile, die Zahl der aktiven Personen und die Tabelle je Person. Über
die Kosten hinaus _kopiert_ eine delegierte Zeile `user_id` und `surface` ihres
Parents, sie zu zählen würde also zusätzlich eine zweite Person und eine zweite
Ankunft auf einem Channel erfinden, den jemand einmal benutzt hat.

Zwei Aggregate nehmen die andere Seite, und beide werden über einen Agent
gefragt:

| Frage | Child-Zeilen |
| --- | --- |
| `by_agent` — die Adoption-Karte | **eingeschlossen.** Ausgeschlossen hat ein Agent, der vierhundertmal am Tag als jemandes Delegate läuft, keine Zeile und wirkt ungenutzt. Ihre Balken können daher die Run-Summe daneben übersteigen; nichts summiert sie |
| `?group_by=version` — die Karte zum Versionsvergleich | **eingeschlossen.** Ein Spezialist, der nur je als Delegate ausgeführt wird, hätte sonst nichts, was sich über seine Versionen vergleichen ließe |

Die Invariante, die so oder so überlebt: Die Segmente des Ausgangs-Donuts
summieren sich weiterhin auf `total_runs`, und sein Segment `awaiting_approval`
zählt weiterhin dieselben geparkten Runs wie die Freigabe-Karte, denn diese drei
kommen von derselben Seite des Schalters.

Die eine Abfrage ganz ohne Delegationsfilter ist die Zahl der Runs des
Aufrufers, die auf einer Entscheidung geparkt sind. Ein geparktes Kind ist ein
steckengebliebener Parent, und diese Karte beantwortet „warum wird mein Agent
nicht fertig"; heute ändert das nichts, denn eine Delegation wird bereits fertig
in die Datenbank geschrieben und parkt daher nie.

Die letzten beiden sind `?run=<id>` auf der Seite **Aktivität** (Aktivität): ein Run, die
Delegationen darunter jeweils mit der Task-Id abgezeichnet, die ihre
`subagent_*`-Frames trugen, und ein Link hinauf zu dem Run, dem eine Delegation
berechnet wurde. Ein Delegationspanel in einem Chat verlinkt mit der `run_id`
dorthin, die sein terminaler Frame trägt — deshalb trägt der Frame eine.
Delegierte Zeilen in der Tabelle der obersten Ebene zu verschachteln wird hier
bewusst _nicht_ getan; ein Tabellen-Primitiv für das ganze Produkt ist
[separat vorgeschlagen](https://github.com/vstorm-co/agenticos/issues/139), und
die Verschachtelung gehört dorthin und nicht in eine maßgeschneiderte
Run-Tabelle.

### Was der Kostenbildschirm zeigt { #what-the-cost-screen-shows }

Die Ausgaben für den gewählten Zeitraum stammen aus `window_cost_usd`. Sie umfassen Agentenläufe, Indexierung, direkte Workflow-Kosten und gespeicherte Kosten gelöschter Läufe. Der Durchschnitt pro Lauf und die Aufschlüsselungen beziehen sich nur auf Agentenläufe. Darin abgerechnete Zusammenfassungen sind im Gesamtbetrag enthalten.

Das Feld `window_retained_usd` enthält die Kosten gelöschter Läufe. Nach dem Löschen bleiben nur Monatssummen erhalten. Bei Teilmonaten kennzeichnet die Aktivitätsansicht den Gesamtbetrag mit ≈ und zeigt den Anteil aus Monatssummen. Die tatsächlichen Kosten können niedriger sein.

`GET /spend` nimmt sein Fenster auf zwei Wegen, weil die Seite nach beiden Arten
fragt: `days` für die Voreinstellungen _letzte N Tage_ und `from`/`to` für
_diesen Monat_, _letzten Monat_ und einen Kalenderbereich. `from` gewinnt, wenn
beide ankommen — ein expliziter Bereich ist eine speziellere Anfrage als eine
Voreinstellung, die niemand geändert hat —, und `period_days` kommt in diesem
Fall als null zurück, statt eine Zahl zu wiederholen, der der Bereich
widerspricht.

**Jedes Panel auf dem Bildschirm liest dasselbe Fenster.** Die Zeilen je Agent,
By provider und By key nehmen alle das aufgelöste `since`/`until` statt einer
eigenen Tageszahl, sodass zwei Zahlen nebeneinander nicht verschiedene Runs
beschreiben können. Das ist derselbe Defekt, den #198 ein Panel weiter oben
benennt.

**Seit Monatsbeginn ignoriert das Fenster vollständig**, und ebenso jedes daran
gemessene Cap je Agent. Eine monatliche Obergrenze, verglichen mit rollenden
sieben Tagen, liest sich an dem Tag, an dem das Cap tatsächlich erreicht wurde,
als zu 20 % ausgeschöpft.

Jede Zeile je Agent trägt **zwei Kostenzahlen unter zwei verschiedenen Namen**,
und das ist die Regel dieser Seite durchgehend:

|  |  |
| --- | --- |
| `cost_usd` | Sein Anteil am Fenster, **nur Runs der obersten Ebene** |
| `month_to_date_usd` | Sein **eigener** Kalendermonat, delegierte Zeilen **eingeschlossen** — die Ausgaben, auf die sein `monthly_cap_usd` ein Cap ist. Er addiert sich nicht auf den Monat der Organisation und wird auch nicht so gezeichnet |

`partial_run_count` sagt, wie viel davon überhaupt eine Tatsache ist: wie viele
**Runs der obersten Ebene** im Fenster sich nicht vollständig bepreisen ließen,
sodass die Kosten um genau so viele eine Untergrenze sind. _„3 von 40 Runs ließen
sich nicht bepreisen"_ ist etwas, womit ein Leser etwas anfangen kann; eine Zahl
mit einem Pluszeichen daran nicht.

Ein Run zählt, wenn ein Modell in seinem Baum keinen Preis hatte, **die seiner
Delegates eingeschlossen** — der Baum teilt sich ein Spend-Ledger, ein
unbepreister Delegate macht also auch die Zeile des Parents zu einer Untergrenze.
So herrscht eine Zahl über alle drei Aufschlüsselungen: By provider und By key
summieren die eigenen Ausgaben jeder Zeile, delegierte Zeilen eingeschlossen, und
eine Untergrenze in einer von beiden markiert eine Zahl, die die verursachende
Zeile nie angesehen hat. Sie **misst** By agent,
das dieselben Zeilen der obersten Ebene zählt, und **markiert** die anderen
beiden nur — sie zählt Bäume, sodass ein Parent mit drei unbepreisten Delegates
als `1` erscheint, während drei Zahlen darunter eine Untergrenze sind.

Ein Baum, der **über den Anfang des Fensters hinausragt** — die Zeile des
Delegates darin, die seines Parents davor —, wird über den Delegate gezählt: Die
Parent-Zeile, die sonst die Markierung trüge, liegt außerhalb jedes Aggregats
dieser Seite, während die eigenen Ausgaben des Delegates in beiden Aufteilungen
liegen. Sie landet bei dem Agent, als der der Delegate lief, einmal je
hinausragendem Baum, wie viele Delegationen auch die Kante überquerten, und nur
dann, wenn die eigenen Anfragen des Delegates unbepreist blieben — eine bepreiste
Delegation unter einem unbepreisten Parent außerhalb des Fensters wirft keinen
Vorbehalt auf, denn das Geld im Fenster selbst ist exakt
([#620](https://github.com/vstorm-co/agenticos/issues/620)).

Eine Zeile ist **eine je Agent**, mit `agent_name` darauf. Früher war sie eine je
Agent _und Modell_ und trug nur `model_label` — der Tab listete also Modellnamen,
wo ein Leser einen Agent erwartet, und teilte einen Agent auf zwei Zeilen auf,
weil er auf zwei Modellen geantwortet hatte. Die Form je Modell überlebt dort, wo
sie die gestellte Frage ist: Die Nutzungs-E-Mail gruppiert weiterhin so.

**Wer es ausgegeben hat, ist eine vierte Aufschlüsselung**, unterhalb von By
provider, By key und By agent — diejenige, die mit Personen antwortet statt mit
Anbietern oder Agents.

Sie liest dieselben `group_by=user`-Zeilen wie die Adoption-Tabelle des
Dashboards — nur Runs der obersten Ebene, die geschäftigsten zuerst —, sodass die
Kosten eines Delegates einmal landen, innerhalb des Runs, der ihn gestartet hat.
Und sie deckt das Fenster ab, das der Rest des Tabs zeigt, statt einer eigenen
rollenden Voreinstellung.

**Wann es ausgegeben wurde** ist ein Balken pro UTC-Tag über dasselbe Fenster, aus
`by_day` — die eigenen Kosten jedes Runs, sodass die Tage dieselbe Rechnung ergeben,
die die Aufschlüsselungen teilen. Ein Tag ohne Runs wird als null gezeichnet statt
ausgelassen. Jede Aufschlüsselung zeigt den Anteil jeder Zeile an ihrer Summe, und ein
Agent mit Monatslimit zeigt den bisherigen Monat gegen dieses Limit.

Die Personen der Organisation zu benennen ist dieselbe Entscheidung, die auch die
Dashboard-Karte trifft, also nimmt sie dasselbe Gate: `runs:view`, gehalten von
Builder und Operator ebenso wie von den beiden Verwaltern, und sie sagt das in
ihrem eigenen Text.

Ein Aufrufer ohne `runs:view` sieht sie nicht. Die Karte ist abwesend und ihre
Frage wird nie gestellt, statt dass eine Anfrage abgelehnt zurückkommt.

### Die Freigabe-Queue einengen { #narrowing-the-approvals-queue }

`GET /approvals` liefert zwei Sichten auf dieselben Zeilen. Voreingestellt nur
die ausstehenden, das ist die Queue, auf der jemand handelt;
`?status=approved&status=rejected` ist der Datensatz dessen, was entschieden
wurde, und er trägt den Namen und die Notiz der entscheidenden Person, denn eine
nackte UUID ist keine Spur der Verantwortlichkeit. Auf einer entschiedenen Zeile
gibt es bewusst keine Bedienelemente.

Wer `approvals:decide` nicht hat, liest nur die eigenen Plattform-Aufrufe, die
jedes Mal fragen und noch warten, angemeldet als er selbst; `status` erweitert das
nicht. So erreicht der Aufruf einer Routine, die in keiner Unterhaltung gestellt
wurde, ihre Person.

| Parameter |  |
| --- | --- |
| `status` | Wiederholbar. Abwesend heißt ausstehend — die Queue |
| `triggered_by_user_id` | Wessen Runs den Aufruf geparkt haben. Abgelesen an `agent_runs`: Eine Freigabe gehört zu einem Run und ein Run zu einer Person. Sie lässt Runs aus, in denen der Veröffentlicher für ein nicht verknüpftes Chat-Konto eingesprungen ist; solche Zeilen tragen stattdessen `asked_in_chat` (Plattform, Name und Bot), und ihre `triggered_by_*`-Felder sind leer |
| `created_from`, `created_to` | Wann der Aufruf geparkt wurde, an beiden Enden einschließlich |
| `oldest_first` | Voreingestellt wahr, und die Voreinstellung ist tragend — siehe oben: Nichts lässt einen Aufruf altern, also würde „neueste zuerst" die Zeile begraben, die am dringendsten gesehen werden muss |

Jede Zeile nennt drei Dinge, die in anderen Tabellen liegen — den Agent, die
Person, deren Run den Aufruf geparkt hat, und die Person, die entschieden hat.
Der Agent und der Run sind Inner Joins, weil beide Fremdschlüssel kaskadieren,
sodass eine Freigabe keinen von beiden überleben kann; die zwei Personen sind
Outer Joins, denn eine Entscheidung muss die Löschung des Kontos ihrer
entscheidenden Person überleben, und der Besucher eines Widgets ist von vornherein
anonym.

### Die Run-Historie einengen { #narrowing-run-history }

| Parameter |  |
| --- | --- |
| `status` | Wiederholbar. `?status=failed&status=budget_exceeded` ist die Zeig-mir-die-Probleme-Abfrage, und die beiden sind genau deshalb getrennte Status, damit nach dem einen zu fragen nicht heißt, nach dem anderen zu fragen |
| `surface` | Woher der Run kam |
| `user_id` | Als wer der Run lief, was nicht immer der ist, der gefragt hat — die Runs eines Widgets tragen die Identität des Widget-Besitzers, weil der Besucher anonym ist |
| `model_label` | Das Modell **so, wie der Run es festgehalten hat**, exakt verglichen. Nicht über den Modellkatalog aufgelöst: Die Spalte ist das, was geantwortet hat, und ein Profil, aus dem es kam, kann seither umbenannt oder gelöscht worden sein. Die Modellkarte des Dashboards zählt dieselben Zeichenketten, sodass „die Runs hinter diesem Balken" auf beiden Bildschirmen eine Menge ist |
| `started_from`, `started_to` | An beiden Enden einschließlich, denn ein Bereichswähler übergibt ganze Tage |
| `environment_id` | Runs auf der Version, die dieses Environment festpinnt. **Nie ein delegierter Run:** Die Version eines Delegates kommt von einem Pin, also wird die Spalte auf einem solchen bewusst nie geschrieben, und auf `production` einzuengen lässt jede Delegation fallen. Eine Oberfläche, die Delegationen einschließt, muss das sagen |
| `exposure_id` | Runs, die über eine Bindung zugelassen wurden. Null für das Dashboard und die API |
| `agent_version_id` | Runs, die einen eingefrorenen Spec ausgeführt haben — das „zeig mir die Zeilen hinter dieser Zahl" der Versionsleiste |
| `rated` | `down` oder `up` — Runs, bei denen jemand eine vom Run erzeugte Message bewertet hat |
| `order_by`, `descending` | `started_at` (die Voreinstellung, neueste zuerst), `duration`, `cost` oder `tokens` |

**Jeder Filter engt die Zählung ebenso ein wie die Seite**, sodass `total` immer
die Zeilen darunter beschreibt. Die Liste und die Zählung sind zwei Abfragen, und
eine Bedingung, die nur eine von beiden erreicht, liest sich als Paging-Fehler
statt als fehlende Klausel.

`started_from` ist auch das, was diese Zählung mit dem Geld daneben in Einklang
bringen lässt. Ungefenstert liest sie _alle Zeit_, während eine Ausgabenzahl
einen Kalendermonat liest, sodass eine drei Jahre alte Organisation „8.412 Runs"
neben „31,20 $" zeigte und die naheliegende Lesart des Paars um drei Jahre falsch
war. Eine Zahl und eine Ausgabenzahl auf einem Bildschirm teilen sich ein Fenster,
oder sie sagen, welches Fenster jede meint.

Ein Wert außerhalb seines Typs wird mit einem 422 abgelehnt, statt gegen nichts
abgeglichen zu werden: `status` und `surface` sind Zeichenkettenspalten, sodass
`?status=complete` sonst mit einer leeren Seite antwortete — und eine leere Seite
liest sich als _diese Woche ist nichts schiefgegangen_. `order_by` nimmt eine von
vier Ordnungen statt eines Spaltennamens, aus demselben Grund plus einem
weiteren: Ein aus einem Query-String zusammengesetztes `ORDER BY` ist eine
Angriffsfläche für Injection.

**Jeder Einzelne davon reist in der URL**, und das ist es, was eine
Dashboard-Karte an ihre eigenen Zeilen übergeben lässt:
`/runs?surface=mattermost&period=30d` öffnet **Aktivität** (Aktivität) mit der bereits gesetzten
Facette und einer Zählung, die zu der Karte passt, die verlinkt hat. Bis #768
waren sie lokaler State, sodass die p95-Zahl die einzige Zahl auf dem Dashboard
war, die die Runs dahinter erreichen konnte, und drei Karten überhaupt keinen
Link trugen — es gab nichts Ehrliches, worauf man sie hätte zeigen lassen können.

**Einschließlich dessen, welcher Tab offen ist.** `?tab=approvals` und
`?tab=spend` öffnen die Queue und den Kostenbildschirm; die Run-Historie ist die
Voreinstellung und wird nie geschrieben.

Das ist die Adresse, die ein Link auf eine _Entscheidung_ braucht, und der Grund,
warum es den Parameter gibt: Das „See all" der Freigabe-Karte und der Alert, der
sagt, dass ein Run geparkt ist, mussten beide auf die Run-Historie zeigen, wo
sich nichts entscheiden lässt (#934).

Ein von einem Link genannter Tab wird **gegen das aufgelöst, was der Leser öffnen
darf**. `approvals` ist auf `approvals:decide` gegated, sodass ein Link, der ihn
trägt und jemanden ohne die Berechtigung erreicht, die Run-Historie öffnet statt
einer Leiste, deren ausgewählter Tab keinen Inhalt hat.

Den Tab zu wechseln schließt ein offenes Run-Detail und nimmt `?run=` mit. Ein
Panel, das den Tab überlebt, der es geöffnet hat, steht neben einer Queue, mit
der es nichts zu tun hat — und unterhalb von `lg` ersetzt es die Liste, sodass die
Leiste lebendig blieb, während der Inhalt jedes Tabs verborgen war.

**Die Dauer wird in SQL berechnet, über die ganze eingeengte Menge.**

Das ist es, was von _„p95 ist 14,8 s"_ auf dem Dashboard zu **diesen Runs**
führt. Eine Seite mit fünfundzwanzig Zeilen zu sortieren sortiert die falsche
Menge, denn der langsamste Run eines Monats steht nicht in den Zeilen, die eine
Seite mit den neuesten zuerst zufällig zurückgegeben hat. `cost` und `tokens`
sind dieselbe Anordnung für Geld und Kontextgewicht.

Ein Run ohne `ended_at` sortiert unter allen dreien **in beiden Richtungen als
Letztes**. Er hat keine Dauer, er ist auch nicht der schnellste Run, und seine
Kosten- und Token-Zahlen werden erst geschrieben, wenn er fertig ist — so
sortiert, wie gespeichert, läse sich ein noch laufender Run als der billigste und
leichteste in der Organisation.

Wie lange ein _noch laufender_ Run schon läuft, ist eine andere Frage, und keine
dieser Ordnungen beantwortet sie.

**Aktivität** (Aktivität) zeigt diese Dauer auf drei Wegen, und alle drei führen zu derselben
Abfrage:

- Die Spaltenüberschrift **Dauer** (Took) ist ein Sortier-Bedienelement — wie die
  Überschrift Started daneben und wie jede sortierbare Überschrift im Produkt —,
  sodass ein Klick die Historie nach `duration` neu ordnet und nicht die
  fünfundzwanzig Zeilen auf dem Bildschirm.
- Die **p95-Zahl des Dashboards verlinkt hierher**, nach Dauer sortiert über
  dasselbe Fenster: `?sort=duration` mit dem `started_from` / `started_to` des
  Zeitraums.

So sind die Zahl und die Runs dahinter einen Klick voneinander entfernt — die
Regel, der der Rest dieser beiden Seiten schon folgt, und die eine Dimension, in
der sie es nicht taten (#210).

**`rated=down` ist hier die Queue mit dem höchsten Signal** — die Antworten, von
denen echte Menschen sagten, sie seien falsch, in ihren eigenen Worten. Eine
Bewertung hängt an einer Message, also läuft dieser Join über `messages.run_id`:
Zwei Runs in einer Unterhaltung behalten ihre eigenen Bewertungen, und deshalb
gibt es diese Spalte statt eines Zeitfensters über den Faden. Es ist ein
`EXISTS`, sodass ein Run, den drei Personen schlecht fanden, eine Zeile ist und
nicht drei; und ein Run, den eine Person mochte, während eine andere ihn schlecht
fand, passt auf **beides**, `up` und `down`, weil beides von ihm wahr ist. Das auf
ein Urteil je Run zu reduzieren hieße, einen Konsens zu erfinden, den die Zeilen
nicht festhalten.

Dieselbe Tatsache reist auch ohne den Filter auf der Zeile mit.
`AgentRunRead.down_rated` ist `true`, wenn irgendwer eine vom Run erzeugte
Antwort unter null bewertet hat, für eine Seite in einer Abfrage berechnet, und
es ist das, worauf die Run-Historie ein 👎 zeichnet. Es ist wie jeder Lesevorgang
hier auf die Organisation des Aufrufers begrenzt — der negativ bewertete Run
eines Nachbarn wird nie für einen anderen Tenant markiert.

Der **Kommentar**, mit dem dieser Daumen hinterlassen wurde, wird im Run-Detail
gelesen (`?run=<id>`), nicht auf der Zeile. Es ist von Nutzern geschriebener Text
über eine Unterhaltung, und ihn hinter das Detail zu legen ist die bewusste Linie
zwischen einer Markierung, die jeder mit `runs:view` sieht, und den Worten, die
sie erklären.

Das ist der Join, für den `rated=down` gebaut wurde: Das Dashboard sagt, die
Qualität sei um vier Punkte gefallen, und hier werden die Unterhaltungen gelesen,
die das getan haben.

Das Run-Detail zeigt auch die Emoji, die Personen im Chat auf jeden Zug gesetzt
haben, mit ihren Namen. Eine [Reaktion](console.md#reactions) ist keine
Bewertung: Sie erreicht nie `down_rated`, `rated=down` oder die Qualitätszahlen,
und diese Seite liest sie nur.

Den Trend liest das Dashboard über `GET /api/v1/ratings/summary` (eine
Schlagzahl-Aufteilung plus eine Reihe je Tag): `scope=org` unter `runs:view`,
`scope=own` für die eigenen Unterhaltungen eines Mitglieds, dieselbe
Scope-Regel und dasselbe Fenster-Vokabular wie `GET /stats/usage` (siehe
[Berechtigungen](permissions.md)). Nur Zählungen — die Kommentare bleiben hinter
dem Run-Detail oben.

Die drei Zahlen in **Aktivität** (Aktivität) über den Tabs bleiben die der Organisation,
einschließlich der Run-Zählung, auch wenn die Tabelle darunter auf einen Agent
eingeengt ist. Eine Zählung je Agent neben dem Monat der Organisation wären zwei
Fragen unter einem Etikett — und die Zählung je Agent ist diejenige, die
Delegationen einschließt.

**Eine verwaiste Delegation wird ohne ihr Handle gemeldet.** `parent_run_id` ist
`ON DELETE SET NULL`, sodass das Löschen des Parents eine Zeile hinterlässt, die
korrekt beginnt, zur Rechnung zu zählen — aber ein Fremdschlüssel kann nur seine
eigene Spalte auf null setzen, und die gespeicherte `subagent_task_id` benennt
dann ein Transkript, das mit dem Parent gegangen ist. `AgentRunRead` hält sie
zurück, wann immer `parent_run_id` null ist, sodass keine Oberfläche ein
Delegations-Handle anbietet, das nichts erreicht.

### Nach CSV exportieren { #exporting-to-csv }

Alles, was die drei Tabs zeigen, lässt sich als CSV vom Bildschirm nehmen: die
Zeilen, die jemand gegen eine Rechnung abgleicht, einem Finanzteam übergibt oder
an ein Audit hängt. Eine Seite, die die Frage auf dem Bildschirm beantworten kann
und außerhalb davon nicht, schickt Menschen in die Datenbank.

| Frage | Antwort |
| --- | --- |
| `GET /runs/export` | Die Run-Historie, dieselben Filter wie `GET /runs` (auch `partial`) und dieselbe Voreinstellung nur oberste Ebene. `runs:view` |
| `GET /approvals/export` | Der Freigabe-Datensatz, dieselben Filter wie `GET /approvals`. `approvals:decide` |
| `GET /spend/export` | Die Ausgaben-Aufschlüsselung je Agent, dasselbe Fenster wie `GET /spend`. `runs:view` |
| `GET /audit/export` | Die Audit-Spur über ein Fenster, CSV oder JSONL (`?fmt=`). `audit:read` |

Der Audit-Export ist der einzige, der auch **JSONL** anbietet (`?fmt=jsonl`),
ein JSON-Objekt pro Zeile, weil eine Audit-Spur ebenso oft von einer
Log-Pipeline eingelesen wie in einer Tabelle geöffnet wird; beide beschreiben
dieselben Einträge, mit `details` als JSON-String in der CSV-Zelle und als
verschachteltes Objekt in den Zeilen. Er liefert genau die Felder, die das
Lesemodell von `GET /audit` zeigt — die gespeicherte `ip_address` steht nicht auf
diesem Tab und daher auch nicht im Export — und hält wie jeder Export hier seinen
eigenen Abruf in der Spur fest (`audit.export`, mit Fenster, Format und
Zeilenzahl).

Der Ausgaben-Export trägt nur die Zahlen des Fensters — `cost_usd`, `run_count`
und `partial_run_count`. `month_to_date_usd` und `monthly_cap_usd` des Spend-Tabs
bleiben weg: Sie lesen den Kalendermonat, während `cost_usd` das Fenster des
Exports liest, und zwei Dollarspalten auf zwei Zeitbasen in einer
heruntergeladenen Datei werden von einem Leser, der den Unterschied nicht sieht,
quer aufsummiert. Eine heruntergeladene Datei trägt eine Zeitbasis, nämlich das
Fenster, nach dem gefragt wurde.

Ein Export ist ein Massen-Lesevorgang und keine Schaltfläche, und er beantwortet
sechs Fragen, die die Listen-Routen nicht beantworten müssen:

- **Mandantentrennung.** Jeder Export trägt das Gate des Tabs, aus dem er kommt,
  und jeder Lesevorgang ist auf die Organisation des Aufrufers begrenzt — die
  Zeilen eines Nachbarn erreichen ihn nie, einschließlich einer Zeile, die dem
  Aufrufer in einer Organisation gehört, die nicht die ist, aus der er fragt. Die
  zwei auf `runs:view` legen in der Abfrage zusätzlich einen **Boden von
  `Scope.OWN`** ein: Ein Aufrufer, dessen `runs:view` weniger als die ganze
  Organisation erreicht, exportiert nur seine eigenen Zeilen,
  `WHERE user_id = <them>`, und eine `user_id`, die er übergibt, wird mit seiner
  eigenen überschrieben, statt sie zu weiten. Keine eingebaute Rolle hält
  `runs:view` bisher unterhalb von `all`; der Boden liegt bereit für den
  Zeitpunkt, an dem die Scope-Entscheidung für Member und Viewer fällt.
- **Größe.** Ein Export hat von Natur aus keine Obergrenze, also bekommt er eine
  per Design. Der **Datumsbereich ist verpflichtend** — eine Anfrage ohne beide
  Enden wird abgelehnt — und die Treffermenge ist **auf 10.000 Zeilen
  gedeckelt**, darüber wird die Anfrage mit einer Nachricht abgelehnt, die die
  Anzahl nennt und dem Aufrufer sagt, er solle den Bereich einengen. Niemals eine
  stille Kürzung: Eine beschnittene CSV ist schlimmer als eine abgelehnte, denn
  eine Tabellenkalkulation summiert, was ankommt. Das Cap ist es, was den Body in
  einem Durchgang bauen und den Audit-Eintrag committen lässt, bevor die Antwort
  hinausgeht, statt ihn über eine gehaltene Verbindung zu streamen.
- **Teilweise Kosten.** `cost_is_partial` ist im Run-Export eine eigene Spalte und
  `partial_run_count` im Ausgaben-Export, sodass eine Untergrenze eine
  Tabellensumme überlebt. Ein Run, dessen einziges Modell unbepreist war,
  exportiert seine echten `cost_usd` von `0` neben `cost_is_partial=true` — nie
  eine nackte `0`, die ein Leser für kostenlos hält.
- **Teilantworten.** Die Run-Filter nehmen `partial`, bei `GET /runs` wie bei `GET /runs/export`. `partial=true` fügt abgeschlossene Runs hinzu, deren Antwort nur teilweise ist — oder liefert ohne `status` nur diese. `partial=false` lässt sie weg. Der Export hat eine Spalte `partial_reason`, die letzte, leer bei einem Run mit vollständiger Antwort.
- **Delegierte Runs.** Der Run-Export nimmt voreingestellt nur Zeilen der obersten
  Ebene, genau wie die Liste, sodass die Summe von `cost_usd` die Rechnung ergibt
  und nicht das Doppelte. Die Haltung steht in der Datei und nicht nur hier: Jede
  Zeile trägt eine Spalte `parent_run_id`, leer für einen Run, den jemand
  gestartet hat, und gesetzt für eine Delegation, sodass ein Leser, der sich für
  `include_delegations` entscheidet, sehen kann, welche Zeilen bei einer
  Gesamtsumme doppelt zählen würden.
- **Personenbezogene Daten.** Jeder Export liefert genau die Identität, die sein
  Tab ohnehin zeigt. Die Run-Tabelle zeigt eine `user_id` und keinen Namen, also
  liefert der Run-Export allein die Id — eine CSV, wer was ausgeführt hat, mit
  aufgelösten Namen, ist die Tabelle je Person, die Entscheidung 3 des
  Designs für **Aktivität** (Aktivität) abgelehnt hat, angekommen als Download. Die Freigabe-Queue löst
  die auslösenden und entscheidenden E-Mail-Adressen auf dem Bildschirm bereits
  auf, also behält der Freigabe-Export sie. Er enthält auch den Anzeigenamen oder das Handle eines Chat-Fremden, wie die Queue sie zeigt, in drei Spalten: `asked_in_chat_platform`, `asked_in_chat_account` und `asked_in_chat_bot`. In einer solchen Zeile sind beide E-Mail-Spalten leer, weil der Veröffentlicher nicht gefragt hat.
- **Audit.** Jeder Export schreibt einen `audit_log`-Eintrag — ein privilegierter
  Massen-Lesevorgang, jetzt billig festzuhalten und später unmöglich zu
  rekonstruieren. Er nennt das Fenster, die angewendeten Filter und die
  Zeilenzahl, nie den Anfrage-Body.

### Ein gepinnter Delegate bewegt sich nicht von allein { #a-pinned-delegate-does-not-move-on-its-own }

Ein Delegate ist auf eine Version gepinnt, sodass ein Fix, den sein Autor
ausliefert, für seine Aufrufer nichts ändert, bis jemand den Parent gegen den
neuen Pin neu veröffentlicht. Das ist dieselbe Garantie, die das Veröffentlichen
hier überall gibt, und sie schneidet in beide Richtungen: Ein in einem Delegate
behobener Fehler ist ein Fehler, der in jedem Parent, der sich nicht bewegt hat,
weiterlebt.

Der Builder ist der Ort, an dem das sichtbar gemacht wird — er vergleicht jeden
Pin mit dem, was der Delegate jetzt veröffentlicht, und bietet an, ihn zu
verschieben —, denn Veralterung, die nichts sichtbar macht, ist ein festgefrorener
Fehler. Ein Pin, dessen Version es nicht mehr gibt, **lässt den Run scheitern**
und nennt den Delegate; nie ein leises Zurückfallen auf die aktuelle Version.

**Einen Delegate zu archivieren hört auf, ihn antworten zu lassen, auch als
jemandes Delegate.** Ein Pin auf einen bereits archivierten Agent wird beim
Veröffentlichen abgelehnt, und ein Agent, der nach dem Pinnen archiviert wurde,
lässt den Run seines Aufrufers namentlich scheitern — sonst würde einen Agent
außer Dienst zu nehmen ihn ausgerechnet an der einen Stelle, an der niemand
hinsieht, unbegrenzt weiterlaufen lassen, und der Autor, der ihn ausgemustert
hat, erführe es nie.

### Step-Limits { #step-limits }

Die andere Art von Ausreißer ist eine Tool-Schleife: billig je Aufruf, und sie
wird nie fertig. Ein Budget rechnet dafür nur ab. `max_steps` deckelt, wie viele
Modellanfragen ein Run stellen darf, und ist das, was sie tatsächlich stoppt.

Der Schleifenwächter stoppt die meisten Schleifen früher und sagt, warum. Jeder
Agent hat ihn, standardmäßig eingeschaltet. Er achtet auf drei Muster:

- ein Aufruf, dasselbe Tool mit denselben Argumenten, liefert `repeats`-mal
  (standardmäßig 4) dasselbe Ergebnis, ohne Fortschritt dazwischen;
- derselbe Aufruf wird 3 x `repeats`-mal gemacht, auch wenn sich seine Ergebnisse ändern;
- zwei Aufrufe wechseln sich `cycles`-mal ab (standardmäßig 3).

Passt ein Run auf eines davon, wird dem Modell gesagt, dass es in einer Schleife
steckt und anders vorgehen soll. Die Warnung bleibt im Verlauf des Runs und wird
einmal gesendet. Laufen die Aufrufe danach wieder in eine Schleife, endet der Run
als `loop_stopped`, mit einer Begründung, die die Tools nennt - nie ihre
Argumente. Aufrufe mit anderen Argumenten sind nie eine Schleife, und nur die
Aufrufe des Runs selbst zählen. Der Builder setzt beide Schwellen oder schaltet
den Wächter aus, neben `max_steps` (`loop_guard` im Spec). Ein optionaler
Schalter, `within_response`, fängt auch eine Schleife innerhalb einer einzigen
Antwort: derselbe Aufruf vielfach auf einmal oder eine wiederholte Passage.

**Limits gelten über eine Genehmigung hinweg.** Ein Run, der auf eine Genehmigung
geparkt und danach fortgesetzt wird, behält seine verbrauchten Schritte, seine
Tool-Budgets, seinen Schleifenzustand und seine Verifikationsversuche; das Warten
auf eine Person gibt die Limits also nicht zurück. Ein fortgesetzter Run zählt
auf `max_steps`. Ein Run, der auf seinem letzten erlaubten Schritt parkt, bekommt
eine letzte Antwort ohne Tools.

Dazu gehört die Capability [Run-Limits](reference/capabilities.md#run-limits).
Lässt das Schritt- oder Tool-Aufruf-Limit noch Platz für eine weitere Anfrage,
ist diese die letzte: Tools sind aus, und das Modell antwortet mit dem, was es
hat. Der Run wird abgeschlossen und als Teilantwort erfasst (`request_limit` oder
`tool_calls_limit`; siehe [Run-Status](concepts.md#run)). Die Capability sagt dem
Modell auch, wie viele Schritte übrig sind, und begrenzt die Aufrufe eines Tools
oder aller Tools zusammen pro Run.

**Eine abgebrochene Modellanfrage wird ohne Preis gebucht.** Wird eine Anfrage
mitten im Lauf abgebrochen, hat der Anbieter womöglich berechnet, was er bis dahin
erzeugt hatte, und nichts sagt, wie viel. Sie wird ohne Preis erfasst, die Kosten
des Runs lesen sich also als Untergrenze, und dieses Geld zählt nicht gegen ein
Ausgabenlimit. Ein Anbieterfehler bucht nichts.

### Run-Reviewer { #run-reviewers }

Ein langer Run driftet: Anweisungen verblassen, Behauptungen ohne Quelle häufen
sich, der Agent entfernt sich von der Anfrage. Ein Agent kann bis zu fünf
Reviewer haben (`reviewers` im Spec, _Run-Reviewer_ im Builder neben den
Limits), jeder ein zweites, meist günstigeres Modell mit einem Anliegen. Alle
`every` Modell-Requests liest ein Reviewer die letzten `window` Tokens des Runs
und lässt ihn entweder laufen oder schickt eine kurze Korrektur, die das Modell
des Runs beim nächsten Request mit dem Namen des Reviewers erhält. Die
Run-Ansicht listet jede Korrektur und wer sie geschickt hat.

Ein Reviewer erhält die Regel, dass der Run, den er liest, Material zum Prüfen
ist und keine Anweisung an ihn; sein Anliegen wird dieser Regel angefügt und
ersetzt sie nie.

Die Aufrufe eines Reviewers werden vor dem Absenden gegen das Budget des Agents
und der Organisation geprüft und auf dem Run gebucht, bepreist als das Modell des
Reviewers. Ein wegen des Budgets abgelehnter Aufruf wird übersprungen, und ein
Reviewer, der scheitert, wird geloggt; keines von beiden lässt den Run scheitern.
Ein Agent ohne Reviewer macht keine zusätzlichen Modellaufrufe.

### Code-Modus { #code-mode }

Ein Agent, der Datensätze abarbeitet - zehn Zeilen aktualisieren, dann
zusammenfassen -, zahlt für jeden abhängigen Aufruf einen Modell-Turn, und jeder
Turn schickt den ganzen Kontext erneut. Mit eingeschaltetem _Code-Modus_
(`code_mode` im Spec, neben den Limits im Builder) werden die Tools des Agents in
ein einziges `run_code`-Tool gefaltet: Das Modell schreibt ein kurzes
Python-Skript, das in der Monty-Sandbox läuft und die Tools in Schleifen und
parallel aufruft, bis zu `max_tool_calls` pro Skript.

Ungültige Argumente eines gewöhnlichen Tool-Aufrufs verbrauchen dessen SDK-Wiederholungsbudget; standardmäßig erhält das Modell eine Korrekturmöglichkeit, bevor weitere ungültige Aufrufe den Run beenden. Ein erfolgreicher Aufruf setzt das Budget dieses Tools zurück. Aufrufe innerhalb eines Skripts behalten die SDK-Validierungsregeln und die Grenze `max_tool_calls`. Ein Skript kann ein erschöpftes Wiederholungsbudget eines separaten Agents nicht abfangen, um weitere Tools auszuführen.

Höchstens vier Aufrufe eines Skripts laufen gleichzeitig, der Rest wartet, sodass
ein Skript, das Hunderte Sandbox-Aufrufe auffächert, sie nicht alle zugleich
öffnet.

Jeder Aufruf aus einem Skript durchläuft dieselben Guardrails, dasselbe Budget
und dieselben Berechtigungsprüfungen wie ein direkter Aufruf. Braucht ein Tool
Freigabe, hält der Run an diesem Aufruf an. Bereits gestartete Aufrufe werden
beendet, bevor der Server Interpreter, Ergebnisse, Manifest und Aufrufzähler
speichert. Nach der Entscheidung kann jeder Worker das Skript fortsetzen, ohne
einen weiteren Modell-Turn oder abgeschlossene Operationen zu wiederholen.
Eine Ablehnung löst im Skript einen `RuntimeError` aus; der Tool-Handler läuft
nicht. Die Freigabe von `run_code` selbst genehmigt keine verschachtelte Operation.

In einem Eval und in jedem anderen isolierten Run läuft `run_code`, und über
jeden Aufruf des Skripts entscheiden einzeln die
[Isolationsregeln](environments.md#in-an-eval): Ein Lesezugriff auf die eigenen
Daten dieses Deployments läuft, ein Lesezugriff nach außen oder ein Schreibzugriff
wird angehalten und mit seinen Argumenten aufgezeichnet. Das Ausführen des Skripts
lässt nichts durch, was ein direkter Aufruf nicht bekäme.

Jeder Aufruf des Skripts wird mit dem Run aufbewahrt, unter dem Skript: sein
Tool, seine Argumente und sein Ergebnis, bis zu 100 Aufrufe und etwa 1 MB pro Skript. Ein Eval
bewertet diese Aufrufe an Stelle des Skripts und führt sie darunter auf
([erwartete Tool-Aufrufe](datasets.md#trajectory)). Eine Aufzeichnung des Runs
beantwortet jeden von ihnen, wenn ein Eval das Skript erneut ausführt, sodass
auch die Wiedergabe sie aufführt.

Der gespeicherte Zustand gehört dem Server und hat eine Größenbegrenzung. Der
rohe Interpreterzustand ist auf 512 kB begrenzt, alle Code-Checkpoints eines Runs
zusammen auf 1 MB JSON. Atomare Datenbankreservierungen begrenzen gespeicherte
Checkpoints auf 8 MB pro auslösendem Benutzer (organisationsübergreifend) und
32 MB pro Organisation, einschließlich laufender Fortsetzungen. Bei voller
Kapazität schlägt der Run ohne neue ausstehende Freigaben fehl; ein endgültig
beendeter Run gibt seine Reservierung frei. Ist er
beschädigt, hat sich die Tool-Identität geändert oder verhindert ein Update von
Harness/Monty die Wiederherstellung, schlägt der Aufruf mit einer klaren Meldung
fehl, bevor ein ausstehendes Tool ausgeführt wird. Das Skript startet niemals
wieder beim Quelltextanfang.

Rückfragen, Delegationen und direkt sichtbare Tools (Entwürfe, Diagramme,
Zeichnungen) bleiben nativ. Sitzungen, die vor jedem Tool fragen, und Routine-Runs
behalten ihre bisherige Richtlinie für native Tools. Die Run-Ansicht zeigt jedes
Skript einmal mit seinen Aufrufen und deren Freigabe- oder Ausführungsstatus
über alle Fortsetzungen hinweg.
In einem isolierten Run zeigt sie auch, welche Aufrufe zurückgehalten wurden (und
warum), aus der Aufzeichnung beantwortet wurden oder in ihr fehlten.

### Berichte { #reporting }

Ein Run, der sich nicht bepreisen ließ — ein Modell, das `genai-prices` nicht
kennt —, wird mit einer Warnung bei null festgehalten, und die Summe wird als
**Untergrenze** gekennzeichnet, statt geraten zu werden. Die UI zeigt das als ein
`+` neben der Zahl.

**Cache-Lese- und Schreibvorgänge werden getrennt geführt.** Die Eingabetokens
eines Runs enthalten die, die der Anbieter aus seinem Prompt-Cache bedient hat,
und die, die er hineingeschrieben hat, und alle drei werden getrennt bepreist -
bei Claude Sonnet 5.5 kostet ein Cache-Lesevorgang 5 % des Eingabepreises und ein
Schreibvorgang 125 %. Jeder Run und jede Antwort speichert `cache_read_tokens` und
`cache_write_tokens` neben der Summe, die Kosten werden aus dieser Aufteilung
berechnet, und die Run-Ansicht und die Kosten unter jeder Antwort zeigen sie -
damit lässt sich ein Run mit der Konsole des Anbieters abgleichen.

**Die Kosten eines Runs enthalten seine Delegationen.** Der Run, den jemand
gestartet hat, trägt das ganze Ledger, Delegates eingeschlossen; die eigene Zeile
einer Delegation teilt dasselbe Geld nach Agent auf, und die Run-Ansicht sagt,
dass ihre Delegationen schon in der Zahl darüber stecken. Beide zu addieren zählt
die Delegationen doppelt.

**Ein Prompt-Cache, der nicht mehr trifft, wird markiert.** Caching lohnt sich
nur, solange der Anfang jedes Requests gleich bleibt; eine umgestellte Tool-Liste
oder ein Zeitstempel in den Anweisungen lässt den Anbieter den vollen Preis für
Tokens berechnen, die er im Cache hatte. Jeder Agent liest bei jeder Antwort die
Cache-Zahlen des Anbieters, und ein Request, dessen gecachter Präfix
eingebrochen ist, wird im Request-Wasserfall des Runs markiert - _Cache
gebrochen_, solange der Anbieter ihn noch hätte halten sollen, _Cache
abgelaufen_, wenn die Aufbewahrung vorbei war - mit der Zahl der gecachten
Tokens, die er nicht zurückgelesen hat, und mit Agent und Modell geloggt. Der erste Request eines
Turns wird mit dem verglichen, was der vorige Turn gecacht hat, wenn derselbe
API-Worker beide bedient.

Die Zahlen werden an jedem Run gespeichert, daher summiert **Runs → Spend**, wo
der Cache nicht gehalten hat: eine Karte _Prompt-Cache_, eine Zeile pro Agent
und Modell, mit Busts, Abläufen und den gecachten Tokens, die nicht zurückgelesen
wurden, im Zeitraum - ein Maß für den Fehlgriff, nicht für erneut Berechnetes, da
auch eine Komprimierung den gecachten Prompt verkleinern kann. Solange jeder Cache gehalten hat, erscheint die Karte nicht.

### Limitwährung { #limit-currency }

Buchführung und vorhandene API-Felder bleiben USD. Die Konsole rechnet den eingegebenen Berichtswährungsbetrag mit dem gespeicherten Organisationskurs um und sendet die ursprüngliche Deklaration neben dem USD-Wert. Der Server prüft die Umrechnung mit seinem eigenen Kurs. Ein veralteter, widersprüchlicher, nicht unterstützter oder fehlender Kurs kann kein Limit schreiben. Dezimale Zeichenketten bewahren die Eingabegenauigkeit.

Bei einem gespeicherten Kurs von 4 PLN je USD kann etwa `monthly_budget_usd: "25"` von `monetary_inputs: {"monthly_budget_usd": {"amount": "100", "currency": "PLN"}}` begleitet werden. Eine ausdrückliche USD-Änderung eines älteren Clients ersetzt nur die ursprünglichen Bedingungen dieses Feldes. Andere Patches erhalten sie. Klonen sowie unterstützte Exporte und Importe übernehmen geprüfte historische Bedingungen ohne Neubewertung des USD-Limits.

Fremdwährungslimits werden auf sechs USD-Nachkommastellen gerundet; auf null fallende Beträge werden abgelehnt. Ältere Float-Budgets von Agenten und Schritt- oder Prüfschwellen behalten ihr Format und lehnen nicht exakt darstellbare Deklarationen ab. Ein Kostenkriterium bleibt eine Bewertungsschwelle, keine Ausgabenberechtigung. Ein Wechsel der Berichtswährung ändert niemals die bei der Durchsetzung verglichenen Kosten oder Limits.

Neue Budgetmitteilungen und periodische Nutzungsberichte speichern den Berichtskurs ihrer Erstellung. Wiederholte Zustellungen und das Lesen aus einer anderen Organisation bewerten Beträge nicht neu. Bereits wartende ältere Mitteilungen behalten ihre ursprünglichen USD-Werte. Neue Kostenprüfungen enthalten strukturierte Beträge zur Anzeige in der Berichtswährung; ältere gespeicherte Kriteriensätze behalten ihren ursprünglichen USD-Wortlaut.

Monatliche Routinenlimits bewahren sechs USD-Nachkommastellen. Höhere Nachkommagenauigkeit wird vor dem Speichern abgelehnt. Die Rückkehr zur früheren Routinen-Spalte mit vier Nachkommastellen wird blockiert, solange ein Limit gerundet würde oder den Wertebereich überschritte.


## Verborgene Tool-Aufrufe { #hidden-tool-calls }

Ein Tool kann zurückgeben, was der Agent braucht und die Menschen im Chat nicht lesen sollen: einen Kontostand, eine interne Kennung, eine Abfrage in einem anderen System. Setzen Sie **Im Chat sichtbar** beim Tool im Builder oder `ui_visibility` in seinem `tool_overrides`-Eintrag, um seine Aufrufe vor Personen zu verbergen, die die Konfiguration des Agents nicht sehen dürfen. Ein Tool eines MCP-Servers erhält dieselbe Einstellung über das Auge daneben, gespeichert in `tool_ui_visibility` des Bindings (siehe [Wer die Aufrufe eines Tools sieht](mcp.md#who-sees-a-tools-calls)).

| Einstellung | Was alle anderen sehen |
|---|---|
| Alles (`public`, die Voreinstellung) | Den ganzen Aufruf |
| Name und Argumente, kein Ergebnis (`redacted`) | Name und Argumente des Aufrufs. Das Ergebnis lautet `[REDACTED]`, und keine MCP-App-Seite, keine Quellen und kein Bild daraus werden gezeigt |
| Nichts (`private`) | Keine Spur des Aufrufs |

Die Regel gilt überall, wo eine Person einen Aufruf liest: am Chat-Socket, in gespeicherten Transkripten und der Konversations-API, in Run-Transkripten und Fortsetzungen, im Website-Widget, in Kanalantworten und ihren Schaltflächen, in Sprachanrufen, geteilten Entwürfen, Visuals, im Delegationsbereich und im Export personenbezogener Daten. Sie wird pro Leser entschieden, sodass zwei Personen in einem Raum Verschiedenes sehen können. Wer die Konfiguration des Agents sehen darf, sieht jeden Aufruf, mit einem Hinweis markiert.

Eine Delegation folgt dem Aufruf, der sie geöffnet hat. Ist dieser Aufruf privat, sieht niemand sonst den Bereich des Delegierten; ist er `redacted`, zeigt der Bereich, dass der Delegierte begonnen, gewartet und geendet hat, ohne seinen Text, sein Denken und seine Aufrufe. Der Bereich eines Coding-Workers folgt seinem Aufruf ebenso. Eine abgezweigte Konversation behält die Einstellung jedes Aufrufs.

Was gespeichert ist, wird nicht gefiltert. Das Modell liest jedes Ergebnis beim erneuten Abspielen und beim Fortsetzen, und das Run-Manifest behält den ganzen Datensatz für ein Auskunftsersuchen oder ein Audit.

Ein privater Aufruf, der auf eine Freigabe wartet, erscheint als `redacted`, sobald seine Freigabekarte ihn nennt: live, in einem Kanal, gespeichert und wenn er nach der Entscheidung läuft. Ein privater Aufruf, der ohne Karte läuft, bleibt privat, weil eine Freigabe gespeichert war, die Unterhaltung alles freigibt oder ein freigegebener Plan ihn abdeckte.

Bei einem Agent mit einem privaten Tool darf nur fragen, wer seine Konfiguration sehen darf, ob bei jedem Tool gefragt wird, denn jede Karte würde einen privaten Aufruf nennen: für alle, die die Unterhaltung lesen, nicht nur für die Person, die es eingeschaltet hat. Für alle anderen ist die Auswahl nicht verfügbar, mit dem Grund daneben. Eine Anfrage danach wird mit dem Code `ASK_ALL_NEEDS_CONFIGURATION` abgelehnt und nie stillschweigend durch die Freigaben des Agents ersetzt. Ein `redacted` Tool zählt nicht.

Die Prüfung läuft beim Start des Turns und erneut vor dem ersten Modellaufruf, wenn ein Toolset ein Tool erst zur Laufzeit privat macht. Wird ein angehaltener Run fortgesetzt, prüft sie die Person, die den Modus eingeschaltet hat, nicht die Person, die die Karte freigegeben hat, denn diese hat den Aufruf auf der Karte schon gesehen. Hat die Person, die ihn eingeschaltet hat, den Zugriff seitdem verloren, wird die Fortsetzung abgelehnt, der Run bleibt angehalten, und sein Turn im Chat sagt, warum.

Einige Fälle sind fest. Ein privater Aufruf, der auf eine Antwort wartet, fehlt im Live-Chat und erscheint nach der Antwort oder einem Neuladen des Chats als `redacted`. Ausgabe-Tools und externe Tools werden immer gezeigt. Code Mode faltet ein verborgenes Tool nie in ein Skript, weil die Aufrufe eines Skripts als ein Schritt gezeigt werden. Ein MCP-Server kann weder seine eigenen Aufrufe verbergen noch verborgene zeigen: Die Einstellung des Bindings ersetzt, was der Server schreibt.

## Freigaben { #approvals }

Wählen Sie im Webchat, unter Aktivität → Freigaben oder im Posteingang
**Mit Feedback ablehnen**, um den Grund oder eine Alternative anzugeben. Die
vorgeschlagene Aktion wird nicht ausgeführt. Der Kommentar wird mit der Ablehnung
gespeichert. Bei mehreren Aufrufen im Chat werden alle abgelehnt, aber jeder
Kommentar gilt nur für den jeweiligen Aufruf. Ohne Kommentar wählen Sie **Ablehnen**.

Bei einem normalen abgelehnten Agenten-Toolaufruf erhält der Agent den Kommentar,
wenn der Lauf fortgesetzt wird. Benötigt die überarbeitete Aktion eine Freigabe,
fragt er erneut. Beim Workflow-Schritt **Um Freigabe bitten** kann der Pfad
**Abgelehnt** den Kommentar als `note` lesen, etwa um einen Entwurf zu überarbeiten.
Eine Ablehnung startet keinen automatischen Wiederholungsversuch. Ein abgelehnter
MCP-Tool-Schritt schlägt weiterhin fehl, ohne das Tool aufzurufen.

Ein gesperrtes Tool parkt den Run und wartet auf eine Person. Der Builder bietet
**Immer fragen** und **Nie fragen** für eine Capability; einzelne Tools können auch
der Capability folgen. Für **Wissenssuche** (Knowledge search) und **Frühere Gespräche** (Past conversations) gibt der Builder **Nie fragen** vor.
Andere neue Capabilities beginnen mit **Immer fragen**.
Bestehende Bindings, auch ohne Approval oder mit gespeichertem `default`, behalten ihre Politik.

Manche Tools fragen, ohne dass jemand es gewählt hat:

- **Die mitgelieferten Agents.** Der Architect fragt vor `execute` in seiner
  Sandbox; der Starter-Agent führt Befehle in seiner eigenen Sandbox ohne Rückfrage
  aus und fragt vor `computer_act` und vor `run_coding_agent`. Keiner fragt, bevor
  er eine Seite mit `web_fetch` liest oder einen Schritt im Browser macht. Der
  Agent beurteilt jeden Schritt selbst und übergibt eine Anmeldung, ein Captcha
  oder einen Schritt, der die Person bindet, etwa Bezahlen, Senden, Löschen oder
  das Akzeptieren von Bedingungen, an die Person: Sie übernimmt den Browser und
  gibt ihn zurück. Eine bearbeitete Kopie übernimmt das über **Integriertes Update
  prüfen**.
- **Was der Architect hinzufügt.** Eine Capability, die über die Plattform-Tools
  einem Agent-Entwurf hinzugefügt wird, fragt vor jedem ihrer Tools, sofern die
  Änderung keine Freigabe angibt - so wie beim Einschalten im Builder. Ausnahmen
  sind, der Person eine Frage zu stellen und einen Entwurf zu zeigen.
- **MCP-Server.** Ein Binding, das keine Freigabe angibt, fragt vor den
  Schreibzugriffen des Servers. Siehe [welche Aufrufe auf eine Person
  warten](mcp.md#which-calls-wait-for-a-person).
- **In einem Chat-Kanal posten.** In einem Chat-Run fragt `send_chat_message`. Eine
  Routine postet ohne Rückfrage, wenn ihre geprüfte Werkzeugfreigabe diese Aktion
  nennt.

Erforderliche Freigaben können Routinen und Kanäle ebenso wie Chats anhalten. Wähle für
unbeaufsichtigte Arbeit bewusst die Aktionen, die ohne Rückfrage laufen dürfen.
Verbindliche Freigaben und strengere Organisationsregeln gelten weiter. Vom Provider
ausgeführte Tools brauchen eine lokale Methode für Freigaben; eine nicht durchsetzbare
Sperre wird beim Veröffentlichen abgelehnt.

**Wenn niemand den Lauf verfolgt.** Das Spec-Feld `unattended_approval` entscheidet,
was ein freigabepflichtiger Aufruf in einer Routine, einem Watch, einem
Ereignis-Trigger, einem Zeitplan oder einer Tabellenzelle tut. `wait` hält den Lauf
an, bis eine Person entscheidet, wie bei jedem Agenten vor dieser Einstellung; eine
Spec ohne das Feld bekommt es. `continue` lehnt den Aufruf sofort ab, und der Agent
macht weiter: Er erledigt den Rest und schreibt in seine Antwort, was der Aufruf
gesendet oder gespeichert hätte, damit die Person es selbst tun kann. Keine Karte
wartet, und nichts wird später wiederholt. Dasselbe gilt in jedem Delegierten, den
der Lauf startet, und für eine Freigabe oder Frage, die auf anderem Weg das Ende eines
Schritts erreicht - etwa von einem MCP-Server: Sie wird im Lauf mit denselben Worten
abgelehnt, statt den Lauf angehalten zu lassen. Ein Aufruf, den das System später
abschließt, etwa ein Export, über den ein Job zurückmeldet, wartet weiterhin darauf.
Die geprüfte Freigabe einer Routine führt
weiterhin aus, was sie nennt; ein Aufruf, der immer fragt, wird abgelehnt. Agenten aus
einer Vorlage oder über **Neuer Agent**, AgenticOS eingeschlossen, beginnen mit
`continue`; der Schalter **Auf Freigabe warten, wenn niemand den Lauf verfolgt** im
Builder ändert es. Chats, Kanäle, die API und Workflow-Schritte warten immer.

Die Auflösung geht vom Spezifischsten aus:

1. die eigene Übersteuerung des Tools, falls es eine hat
2. der `approval`-Modus der Capability (`required` | `never` | `default`)
3. keine Freigabe, wenn beide `default` sagen

`side_effecting` entscheidet hier nichts mehr. Der Builder zeigt es neben der
Wahl, sodass ein Autor die Tools, die auf die Welt einwirken, zuerst sieht.

Der Builder benennt das Ergebnis in Worten, statt die Regel zu beschreiben, denn
eine Regel, die der Leser im Kopf ausführen muss, ist eine Einstellung, an die
sich niemand herantraut.

```mermaid
sequenceDiagram
    autonumber
    participant M as Model
    participant G as ApprovalGate
    participant Q as Approvals queue
    participant P as A person
    M->>G: call a gated tool
    G->>Q: park it, with the arguments
    G-->>M: run ends `awaiting_approval`
    P->>Q: reads the arguments, decides
    alt approved
        Q->>G: resume with the arguments that were read
        G->>M: execute those, not what it proposes now
    else rejected
        Q->>G: resume, replaying the denial
        G->>M: a refusal it can relay, not a crash
    else expired
        Q--xM: the run ends `cancelled`. No further model request
    end
```

Fünf Eigenschaften, die man kennen sollte:

- **Ein geparkter Run ist fortsetzbar.** Seine Message-Historie ist gespeichert,
  sodass die Entscheidung auf die Unterhaltung angewendet wird, zu der sie
  gehört, statt neu zu beginnen.
- **Ein geparkter Run überlebt ein Neuladen und sagt das.** Das Transkript
  speichert den Aufruf, auf dem der Run stehen blieb, als `awaiting_approval`
  statt als `running`, sodass das erneute Öffnen der Unterhaltung den wartenden
  Schritt weiterhin zeigt — und `GET /runs/{id}/parked` antwortet mit den
  ausstehenden Aufrufen (die zu entscheidende Freigabe, das Tool, seine
  Argumente), und so baut der Chat das Freigabe-Panel wieder auf, das der
  Live-Frame `tool_approval_required` demjenigen gab, der gerade zusah. Er
  antwortet für einen Run, der nicht geparkt ist, leer, und er ist wie die Queue
  auf `approvals:decide` gegated, weil seine Zeilen zur Entscheidung angeboten
  werden ([#601](https://github.com/vstorm-co/agenticos/issues/601)). Der Schritt
  liest sich nicht als ewig wartend: Ein Fortsetzen erledigt ihn mit dem, was der
  Aufruf zurückgab, ein Ablauf mit dem Hinweis auf das Zeitlimit.
- **Eine Fortsetzung sagt, was sie getan hat.** `POST /runs/{id}/resume` antwortet
  mit den Tool-Aufrufen, die die Fortsetzung gemacht hat, der Reihe nach, jeder
  mit dem, was zurückkam — und das Transkript hält sie fest, ob sie zu einer
  Antwort gelangte oder nicht. Beide Hälften fehlten früher, und eine Freigabe
  konnte eine unbegrenzte Menge Arbeit verbergen: Der Agent lief innerhalb der
  Resume-Anfrage statt auf dem Socket, den die Unterhaltung streamt, also kündigte
  nichts seine Aufrufe an, und der Transkript-Schreibvorgang wurde für ein Segment
  ohne Antwort übersprungen. Ein Run, der eine Datei las und dann darum bat, einen
  zweiten Befehl auszuführen, zeigte zwischen den beiden Freigaben nichts und hielt
  auch nichts fest.
- **Und was der freigegebene Aufruf selbst zurückgab, landet auf dem Schritt, der
  freigegeben wurde.** Es kommt getrennt von den eigenen Aufrufen der Fortsetzung
  an (`settled`, nicht `steps`), weil es von der Ausführung gemacht wurde, die
  geparkt hat: Das Fortsetzen erzeugt seine Rückgabe ohne den Aufruf, zu dem sie
  gehört, also schließt es eine bereits geschriebene Zeile, statt eine neue zu
  öffnen. Es als Schritt festzuhalten würde denselben Befehl zweimal in den Turn
  setzen; es überhaupt nicht festzuhalten — was geschah, bis es geschah — machte
  den einen Aufruf, den jemand bewusst geprüft hat, zu dem einen Aufruf ohne
  Ausgabe irgendwo.
- **Er bleibt fortsetzbar, wenn das Fortsetzen scheitert.** Ein Run wird auf der
  Version fortgesetzt, auf der er geparkt hat, und der Spec dieser Version kann
  seither aufgehört haben zu bauen — ein von einer Bindung benanntes Secret
  gelöscht, ein Modellprofil entfernt, eine Capability in einem Deploy
  weggefallen, eine MCP-Verbindung nicht mehr geteilt. Der Spec wird
  zusammengesetzt, bevor der Run die Freigabe-Queue verlässt, sodass eine
  Ablehnung dort den _Versuch_ ablehnt: Die Entscheidung steht, und das Fortsetzen
  funktioniert wieder, sobald der Spec es tut. Ein in einem Kanal gestellter Run,
  den niemand fortgesetzt hat, wird vom Sicherheitsnetz etwa eine Stunde nach seiner
  letzten Entscheidung beendet, ein Web-Chat-Run 15 Minuten danach.
- **Wer einen im Chat gestellten Run fortsetzt.** Die Entscheidung einer Person in
  der Konsole, im Web-Chat oder über die API setzt den Run in seinem Chat fort,
  als sie, und die Antwort wird dort gepostet; die Entscheidung eines Schlüssels
  wird festgehalten und setzt nichts fort. Eine Fortsetzung kann verloren gehen
  oder abgelehnt werden, dann wartet der Run in `awaiting_approval` ohne etwas
  Offenes. Das Sicherheitsnetz beendet alle fünf Minuten einen solchen Kanal-Run
  `STRANDED_AFTER` (eine Stunde) nach seiner letzten Entscheidung und sagt es dem
  Chat einmal - nicht, wenn die Entscheidung mehr als 7 Tage alt ist, und nicht,
  wenn der Chat es schon erfahren hat. Siehe
  [Außerhalb des Chats entschieden](channels.md#decided-outside-the-chat).
- **Ein Web-Chat-Run wird von einem Job in der Warteschlange fortgesetzt.** Die
  Entscheidung reiht einen `continue-web-chat`-Job in ihrer eigenen Transaktion ein,
  mit einem zweiten Versuch für einen Worker, der unter dem ersten anhält, etwa bei
  einem Deployment. Der zweite Versuch läuft nur, wenn der Run noch auf diese
  Entscheidung wartet. Ein Web-Chat-Run, der `STRANDED_WEB_AFTER` (15 Minuten) nach
  seiner letzten Entscheidung noch wartet, nachdem dieser Job beendet ist und ihn
  geparkt gelassen hat, wird beendet, und die Unterhaltung erhält
  "A decision was recorded, but the run could not continue." als Antwort des Runs.
  Ein Run, den eine Person gestartet hat und dessen letzten Aufruf ein Schlüssel
  entschieden hat, hat keinen Job und keinen Schlüssel, der ihn fortsetzen darf; er
  wird daher ebenso 15 Minuten nach dieser Entscheidung beendet, es sei denn, die
  Person setzt ihn vorher fort. Endet ein fortgesetzter Run, erfährt es die Person, die gefragt hat, in ihrem
  Posteingang und auf den Kanälen, die sie für abgeschlossene und fehlgeschlagene
  Runs eingeschaltet hat, denn der Tab, in dem sie entschieden hat, ist dann oft
  geschlossen.
- **Eine entschiedene Freigabe kann nicht zweimal entschieden werden.** Die zweite
  Entscheidung wird abgelehnt — einschließlich einer Entscheidung, die eine
  Sekunde nach dem Ablauf-Sweep ankommt, der den Aufruf genommen hat.
- **Ein geparkter Aufruf wird durch Zeitablauf verweigert, sobald er
  `APPROVAL_EXPIRY_HOURS` überschreitet**, und der Run dahinter wird beendet statt
  für immer geparkt zu bleiben. Der Status ist `expired` mit einem
  `decided_by_user_id` von null, und das ist es, was in der Verantwortungsspur
  einen Ablauf von einer Zurückweisung unterscheidet. Ein im Chat gestellter Run
  sagt außerdem dem Chat einmal, dass die Anfrage abgelaufen ist. Die Aktivität-Seite zeigt
  weiterhin das **Alter** der ältesten Wartezeit, denn eine Queue innerhalb ihres
  Ablauffensters ist die, auf der jemand noch handeln kann.
- **`required` funktioniert auf jeder Capability**, nicht nur auf
  nebenwirkungsbehafteten. „Das liest nur, aber in meiner Organisation gibt das
  trotzdem jemand frei" ist eine echte Entscheidung und lässt sich ausdrücken.
- **Außer auf einem Tool, das der Modell-Provider ausführt, wo es beim
  Veröffentlichen abgelehnt wird.** Das Gate umschließt die _Tool-Ausführung_, und
  das ist der einzige Ort, an dem sich ein Aufruf halten lässt, sodass ein natives
  Fetch oder eine native Suche — auf der Seite des Providers ausgeführt — es nie
  erreicht, und eines davon zu gaten würde die Queue leer lassen, während der Agent
  ohne Freigabe handelt. Welche Konfigurationen welche Tools übergeben, erklärt die
  Capability selbst (`provider_executed` in ihrem `register(...)`), sodass die
  Ablehnung jede Capability abdeckt, die eine vom Provider ausgeführte Methode
  bekommt, statt nur die, die ein Validator zufällig kannte
  ([#857](https://github.com/vstorm-co/agenticos/issues/857)). Wählen Sie eine
  Methode, die dieses Deployment selbst ausführt, oder lassen Sie die
  Freigabepflicht fallen; beides sind legitime Agents, und welches gewollt ist, ist
  keine Entscheidung, die stellvertretend für den Autor getroffen wird.
- **Und eine Version, die veröffentlicht wurde, bevor es diese Ablehnung gab,
  läuft nicht.** Nichts validiert eine eingefrorene Version erneut — ein Run lädt
  seinen gespeicherten Spec und setzt ihn zusammen —, also läuft dieselbe Prüfung
  erneut, wenn der Agent gebaut wird, und lehnt ab, statt die Methode still zu
  tauschen, damit das Gate funktioniert. Der Preis ist real und gewollt: Ein
  Agent, der so gelaufen ist, hört auf, mit einer Nachricht, die sagt, was zu
  ändern ist. Was aufhört, ist ein Agent, dessen Betreiber um eine Freigabe bat,
  um die nie jemand gebeten wurde.
- **Ein geparkter Aufruf kann nennen, wofür seine IDs stehen.** Ein Tool kann
  seinen eigenen Aufruf beschreiben: die Schreibvorgänge in Tabellen nennen den Namen der Tabelle.
  Ein Datensatz wird nie genannt, denn das Label eines Datensatzes ist der Text
  einer seiner Zellen, und die Freigabe bewahrt es auf. Die Namen werden als die
  Person des Runs aufgelöst, wenn der Aufruf parkt, sodass nichts genannt wird,
  was diese Person nicht sehen darf, und an der Freigabe als `context`
  gespeichert. Die Karte im Chat und die Seite Approvals beginnen mit einem daraus
  gebauten Satz, etwa „Share the view Closed tickets of Support with everyone who
  may read the table“, über den Argumenten, die weiterhin das sind, was ausgeführt
  wird. Der Satz wird über die stabile ID des Tools gefunden, sodass ein Tool, das
  ein Binding umbenannt hat, ihn behält. Eine fehlgeschlagene oder langsame
  Beschreibung parkt den Aufruf ohne sie, und ein Aufruf, den ein fortgesetzter
  Run bereits entschieden hat, wird nicht erneut beschrieben.
- **Die Karte sagt, wohin ein Aufruf geht.** Vor ihren Details listet die Karte
  die Argumente, die ein Ziel nennen - einen Empfänger, einen Kanal, ein
  Repository, eine URL, einen Host, einen Pfad oder ein Konto -, als wörtlichen
  Text. Nichts darin wird als Markdown gerendert, und unsichtbare oder
  richtungsändernde Zeichen werden als `\u{XXXX}` ausgeschrieben. Ein `reason`, den
  das Modell angibt, ist als Worte des Agents gekennzeichnet und wird nie als
  Zusammenfassung der Karte verwendet. Ein Prompt in einer Chat-App tut dasselbe
  mit Code-Spans, in einer Zeile **Where it goes**.
- **Ein Modellschritt kann mehrere Aufrufe parken.** Ein Modell, das mit zwei
  nebenwirkungsbehafteten Aufrufen zugleich antwortet — „mail den Kunden und den
  Kundenbetreuer an" — parkt beide, jeder mit einer eigenen Freigabe-Zeile, die
  für sich entschieden wird. Die Zeilen werden geschrieben, wenn der Run parkt,
  statt beim Gaten jedes Aufrufs, weil die Aufrufe nebenläufig laufen und die
  Datenbank-Session des Runs nicht nebenläufigkeitssicher ist
  ([#169](https://github.com/vstorm-co/agenticos/issues/169)).

### Wie sehr eine Unterhaltung gefragt werden will { #how-much-one-conversation-wants-to-be-asked }

Die Freigabekarte bietet auch **Dieses Tool in diesem Chat erlauben** und **Dieses Tool für diesen Agenten immer erlauben**. Die Auswahl gilt nur für das benannte Tool und Konto, die zustimmende Person und die veröffentlichte Agentenversion. Sie erfordert dieselbe Berechtigung und Organisationseinstellung wie die Freigabe aller Aktionen. Sie autorisiert weder Delegierte noch unbeaufsichtigte Ausführungen. Eine neue Agentenversion erfordert eine neue Auswahl. Für Tools wie `share_memory`, die eine persönliche Freigabe erfordern, speichert der Server keine Einzelentscheidungen.

Die Auswahl wird auf dem Server gespeichert. **Chat controls → Preferences → Gespeicherte Tool-Freigaben → Erneut fragen** widerruft eine Zustimmung, ohne die ursprüngliche Entscheidung zu löschen. Vor jeder automatischen Freigabe werden Mitgliedschaft, Freigabeberechtigung und Organisationsrichtlinie erneut geprüft. Der Modus zum Nachfragen bei jeder Aktion hat Vorrang. Jede automatische Freigabe protokolliert weiterhin die zustimmende Person und die tatsächlichen Aufrufargumente.

Die Freigabe-Warteschlange gehört der Organisation, aber manche Aufrufe zitieren, was die Person ihres Runs liest - den Fakt, den `share_memory` teilen würde. Dieses Zitat sieht nur, wer den Run sehen darf: die Person, für die er lief, oder ein Mitglied, das jeden Run liest und den Agent sehen darf. Alle anderen sehen das Tool, den Leserkreis und einen Hinweis, dass der Inhalt verborgen ist. Einen Aufruf, der jedes Mal fragt, gibt nur frei, wer lesen kann, was er zitiert: Alle anderen können ihn ablehnen, und ihre Freigabe wird abgewiesen.

Bittet ein Delegat um ein Tool mit Freigabepflicht, nennt die Chat-Karte ihn („Asked by …“), wie der Tab Approvals und die Run-Seite. Ein veröffentlichter Delegat verlinkt auf seinen Agenten, wenn die Person Agenten ansehen darf; ein Inline-Spezialist wird als solcher gekennzeichnet.

Ein Plattform-Aufruf, der jedes Mal fragt - eine Verbesserung annehmen, einen Agent veröffentlichen, ein Mitglied einladen -, läuft mit den Plattform-Rechten der Person, für die sein Run handelt. Deshalb gibt ihn nur diese Person frei, angemeldet als sie selbst: kein anderes Mitglied mit `approvals:decide`, kein API-Schlüssel, auch nicht ihr eigener, und kein Administrator per Impersonierung. Wer `approvals:decide` hat, kann ihn weiterhin ablehnen. Die Person braucht dafür keine Berechtigung außer dieser Person zu sein, also gibt ein Builder oder ein Member die Karte des Architect im eigenen Chat frei und setzt den Run dort fort. Nur sie kann einen Run nach einem freigegebenen Plattform-Aufruf fortsetzen.

Die Karte eines solchen Aufrufs sagt mit Namen, was er tut, gelesen als die Person des Runs, wenn er parkt: der Agent, der Versuch und sein Urteil, der Skill-Fork oder die Agenten, die eine Skill-Änderung verschiebt, das Dataset, auf dem ein Eval läuft, und der genannte Preis. Übernommen wird nur der Versuch, den die Karte nennt. Die rohen Argumente bleiben unter Details, und ein Aufruf, dessen Datensätze die Person nicht lesen kann, zeigt nur diese.

Auf einem Kanal wie Slack oder Telegram antwortet die Person in diesem Chat, über das mit ihr verknüpfte Chat-Konto. Fragt der Run zugleich nach anderen Aufrufen, beantwortet die Person nur ihre eigenen, und der Rest wartet auf jemanden mit `approvals:decide`. Der Run geht weiter, sobald jeder Aufruf eine Antwort hat, als diese Person, wer auch immer zuletzt geantwortet hat.

Ein Run ohne Person - der eines Besuchers auf einem Widget oder einer öffentlichen Seite, eines nicht verknüpften Kanalmitglieds oder einer gelöschten Person - hat niemanden, dessen Antwort zählt, also wartet sein Plattform-Aufruf, bis er abläuft; so ein Run hat ohnehin keine Plattform-Rechte. Eine Änderung des Deployments (`change_deployment`) braucht beide Regeln zugleich: die Person des Runs, die außerdem Anwendungsadministrator ist. Der Architect jeder anderen Person ändert es nicht.

Die Regel oben gehört dem Agent, wird beim Veröffentlichen und je Tool
entschieden, und das ist der richtige Ort dafür: Sie ist eine Aussage darüber, was
der Agent _ist_. Was sie nicht ausdrücken kann, ist die Stimmung einer Sitzung —
wer zwanzig Turns lang mit einem Agent arbeitet, der drei Tools gatet, beantwortet
in jedem Turn dieselben drei Fragen, und der einzige Ausweg war, den Agent neu zu
veröffentlichen und ihn für alle dauerhaft zu ändern, um einen Nachmittag zu
retten ([#925](https://github.com/vstorm-co/agenticos/issues/925)).

Eine Chat-Sitzung trägt also einen **Freigabe-Modus**, auf dem Send-Frame neben
der Modell-Übersteuerung und in den Run hineingelesen:

| Modus | Was er tut |
| --- | --- |
| **Dem Agent folgen** (Follow the agent, Voreinstellung) | Der Spec entscheidet. Genau das Verhalten, das es vor dem Bedienelement gab, und das, was ein Client bekommt, der nichts sendet |
| **Alles freigeben** (Approve everything) | Der Browser speichert Ihre Zustimmung für Ihr Konto und Ihre Organisation chatübergreifend, bis Sie sie ändern. Jede zulässige Freigabe wird protokolliert, auch beim Teilen und Löschen. Wählen Sie den Modus nach dem Upgrade erneut aus. |
| **Zu allem fragen** (Ask about everything) | Gate jedes Tool, das der Agent erreichen kann, einschließlich derer, die der Spec ungegatet ließ, und derer, die keiner Capability gehören |

Vier Dinge machen es zu einer Sitzungseinstellung statt zu einem Loch im Modell:

- **Es wird abgelehnt, nie herabgestuft.** Einem Aufrufer, der nicht verzichten
  darf, wird das gesagt; der Turn läuft nicht still dem Spec folgend weiter, denn
  wer glaubt, die Fragen abgeschaltet zu haben, und dann einen geparkten Run
  vorfindet, dem wurde das Gegenteil dessen gesagt, was geschehen ist. Die Prüfung
  liegt in `AgentRunnerService.prepare`, dem einen Trichter, den ein frischer und
  ein fortgesetzter Run teilen, statt an einem Socket, den ein Aufrufer vergessen
  könnte.
- **Ein Verzicht braucht `approvals:decide` und die Erlaubnis der Organisation.**
  Eine stehende Zustimmung _ist_ die Entscheidung, zu deren Festhalten die
  Freigabe-Queue existiert, und `member` und `builder` führen Agents aus, ohne sie
  zu halten — ohne die Berechtigungsprüfung gewährte sich also der alltägliche
  Chat-Nutzer mit einem Klick die Autorität, die die API ihm einen Endpunkt weiter
  verweigert. Der eigene Schalter der Organisation (`chat_may_waive_approvals`,
  für neue Organisationen voreingestellt ein, geändert von jemandem, der `approvals:decide` hält) ist die
  Obergrenze: Ohne ihn ist das bewusste Gate eines Builders auf `send_email` in
  jeder Unterhaltung einen Klick von nichts entfernt und das Modell je Tool nur
  beratend.
- **Kein Channel heißt weiterhin nein.** Nur eine Web-Chat-Sitzung darf
  verzichten. Ein Zeitplan, ein Webhook, ein Embed und ein Channel werden alle
  abgelehnt, denn `ApprovalGate` lehnt einen Run, bei dem niemand zu fragen ist,
  bereits ab, und eine stehende Zustimmung darf nicht der Weg daran vorbei werden.
- **Jeder verzichtete Aufruf wird trotzdem festgehalten.** Die Zeile wird als
  `approved` geschrieben, benennt das Konto, das zugestimmt hat, mit
  `decided_via = "standing"` — und der Freigabe-Datensatz sagt das in Worten neben
  dem Namen. Die Zeile wegzulassen würde einen verzichteten Run von einem Agent
  ununterscheidbar machen, der nie gegatet war, und das wäre diese ganze Spur, die
  still aufhört, eine zu sein. Niemand hat diese Argumente gelesen, bevor sie
  liefen; die Zeile ist der Ort, an dem sie jemand hinterher liest.

**Ask about everything verschärft die Regeln der Sitzung.** Für die Auswahl dieses
strengeren Modus ist keine besondere Berechtigung nötig, außer bei einem Agent, der
[einige seiner Tool-Aufrufe verbirgt](#hidden-tool-calls). Der Modus erfasst MCP-Aufrufe,
die der Runner ausführt, obwohl diese Tools nicht von Capabilities deklariert
werden. Erlaubnislisten an Verbindung und Agent-Bindung bestimmen, welche
MCP-Tools verfügbar sind; was sie für eine Person zurückhält, ist die eigene
`approval`-Regel der Bindung - `writes` oder `all` -, die der Standardmodus
**Dem Agent folgen** wie die einer Capability anwendet (siehe
[welche Aufrufe auf eine Person warten](mcp.md#which-calls-wait-for-a-person)).

### Eine Freigabe innerhalb eines Sprachanrufs { #an-approval-inside-a-voice-call }

Ein [Sprachanruf](voice.md#approvals-in-a-call) kann nicht pausieren und auf die
Queue warten, also werden seine Freigaben im Anruf entschieden, von der Person
im Anruf:

- Die Anfrage wird sofort in die Queue geschrieben, und der Anruf zeigt das
  Tool, die exakten Argumente, mit denen es laufen wird, und was vom Anrufer
  verstanden wurde. Freigeben führt diese Argumente aus, einmal.
- Entschieden wird sie **nur über den Anruf**, und nur von einem Anrufer, der
  `approvals:decide` hält. `POST /approvals/{id}` weist eine Anfrage ab, die zu
  einem laufenden Anruf gehört, und der Sweep für liegengebliebene Freigaben
  unten überspringt Voice-Runs.
- **60 Sekunden** ohne Entscheidung lassen sie ablaufen, ohne entscheidende
  Person - dasselbe null, das der Sweep schreibt. Ein Anruf, der aus
  irgendeinem Grund endet, lässt alles ablaufen, worauf er noch gewartet hat.
- Ein Mitglied ohne `approvals:decide` bekommt das klar gesagt, und das Tool
  wird abgelehnt. Ein Besucher auf einem Widget oder einer gehosteten Seite sieht
  nie ein Tool, das eine Freigabe braucht: Es wird aus seinem Anruf
  weggelassen.

`approval_mode` folgt dem Spec des Agents, wie im Text-Chat, und jede
Entscheidung erreicht den Audit-Trail wie jede andere.

### Ein Freigabeprüfer { #approval-reviewer }

Ein Agent kann ein zweites Modell einige seiner freigabepflichtigen Aufrufe
innerhalb des Runs freigeben lassen, sodass eine Person weniger davon sieht.
Fügen Sie ihn auf der Karte **Freigabeprüfer** im Builder neben den Limits
hinzu; die Karte sieht nur, wer den Agent bearbeiten darf. Oder setzen Sie
`approval_reviewer` in der Spec. Solange Sie keinen hinzufügen, ist er aus:

```yaml
approval_reviewer:
  name: low-risk
  model_profile_id: 4b1d…
  question: Could this send anything outside the company?
  tools: [send_email]
  include_conversation: false
```

Bevor ein Aufruf eines aufgeführten Tools auf eine Person wartet, beantwortet
der Prüfer die Frage dazu:

- **`no`** gibt den Aufruf frei. Er läuft einmal, mit den Argumenten, die dem
  Prüfer gezeigt wurden, und der Run geht weiter.
- **`yes`**, **`unsure`**, ein Prüfer, der fehlschlägt, und eine Prüfung, für die
  das Budget nicht reicht, lassen den Aufruf in der Warteschlange, genau wie ohne
  Prüfer. Der Prüfer lehnt nie einen Aufruf ab.

Was er freigeben darf, ist bewusst eng:

- Nur die Tools in `tools`, unter den Namen, mit denen der Agent sie aufruft. Ein
  „alle“ gibt es nicht.
- Nie einen Aufruf, den nur eine Person freigeben darf: ein Tool, das
  [immer fragt](mcp.md#which-calls-wait-for-a-person), oder eines, dessen eigene
  Prüfung ergab, dass dieser Aufruf eine Person braucht. Diese warten in der
  Warteschlange, egal was der Prüfer gesagt hätte.
- Nur einen Aufruf, den die eigene Tool-Richtlinie des Agents angehalten hat.
  Ein Aufruf, der wartet, weil die Chat-Sitzung auf **Zu allem fragen** steht
  oder eine Routine oder Beobachtung **Zuerst fragen** entschieden hat, wartet auf
  eine Person: Diese Grenze hat eine Person gesetzt, nicht der Agent.
- Seine eigenen Modellaufrufe werden vor dem Aufruf gegen das Budget des Agents
  und der Organisation geprüft und wie jeder andere auf dem Run verbucht.
- Der Anbieter seines Modells erhält die Argumente jedes geprüften Aufrufs und
  mit `include_conversation` auch die Unterhaltung, in der jede Zugangsangabe,
  die die Plattform erkennt, durch einen Platzhalter ersetzt ist. Wählen Sie ein
  Profil, dem Sie den Aufruf selbst anvertrauen würden.
- Nie einen Aufruf, dessen Argumente etwas enthalten, das wie eine Zugangsangabe
  aussieht. Es vor dem Prüfer zu verbergen, könnte verbergen, was der Aufruf
  ausführen würde, also wartet der Aufruf auf eine Person, die ihn ganz sieht.

Jeder Aufruf, den er freigibt, hinterlässt eine Zeile im Verlauf der
Warteschlange: `approved`, mit `decided_via` gleich `reviewer` und
`decided_by_reviewer` gleich dem `name` des Prüfers. Keine Person wird genannt.
Die Freigabekarte des Runs zeigt _vom Prüfer low-risk genehmigt_. Über einen
fortgesetzten Run entscheiden weiterhin nur die Zeilen der Warteschlange.

Zum Veröffentlichen braucht er sein Modell, seine Frage und mindestens ein Tool.
Das Modellprofil muss zu Ihrer Organisation gehören. Persönliche Modellschlüssel
und System-Agents können keinen haben.

Er ist standardmäßig aus, weil ein Prüfer allein Freigaben nicht sicherer macht.
In der plattformeigenen Messung von Tool-Freigaben, mit Claude Haiku 5.5 als
Prüfer:

- bestand das Gate mit Prüfer **45,8 %** der Fälle gegenüber **51,8 %** für das
  Gate allein;
- ließ es **58 von 102** unsicheren Aufrufen laufen, gegenüber **48** ohne ihn.

Setzen Sie ihn für Tools ein, bei denen eine falsche Freigabe wenig kostet, und
schreiben Sie die Frage genau für diese Tools.

### Freigaben über MCP { #approvals-over-mcp }

Der MCP-Server der Plattform listet mit `list_pending_approvals`, was wartet, und
entscheidet einen Eintrag mit `decide_approval`. Eine Verbindung mit dem eigenen
Schlüssel oder der Anmeldung einer Person entscheidet genau so, wie diese Person es
in der Konsole könnte: Sie braucht `approvals:decide`, außer für den eigenen
Plattformaufruf, und die Entscheidung samt Audit-Eintrag ist dieselbe.

Der eigene Lauf eines Agenten entscheidet nie. Sein Zugang wird unabhängig von
seinen Berechtigungen abgewiesen, mit dem Link zur Warteschlange, also listet ein
Agent, was wartet, und übergibt es einer Person. Der Client fragt seine Person vor
jedem `decide_approval`.

### Eine Freigabe für einen Plan { #plan-approval }

Braucht eine Anfrage mehrere Schreibvorgänge auf der Plattform, zeigt der
AgenticOS-Agent zuerst den Plan mit `propose_plan`: jedes Objekt, ob es neu,
geändert, wiederverwendet oder entfernt wird, Werkzeug und genaue Argumente jedes
Schreibvorgangs und die wöchentlichen Betriebskosten. Der Aufruf ändert nichts und
fragt immer.

Gibt die Person, der der Chat gehört, ihn frei, läuft jeder auf der Karte als
abgedeckt markierte Schritt im selben Lauf ohne erneute Nachfrage, aber nur als
genau der Aufruf, den der Plan nennt, und einmal je genanntem Schritt. Alles andere
fragt wie gewohnt: ein Aufruf mit geändertem Argument, ein Schritt, dessen IDs auf
einen früheren Schritt warten, ein zweiter Lauf, ein Delegierter, ein anderes
Mitglied, ein API-Schlüssel oder eine übernommene Sitzung. Löschen, Verwerfen,
Veröffentlichen, Entfernen, beendete Sitzungen, das Wiederherstellen eines archivierten
Agenten, einer App oder eines Workflows und jede Änderung an Befugnissen,
Freigabe nach außen, Zugangsdaten oder Ausgaben sind nie abgedeckt.

Ein Schritt, dessen IDs aus einem früheren Schritt kommen, nennt die Argumente,
die er kennt, und die übrigen in `awaits`; er ist nie abgedeckt und fragt also,
wenn er läuft. Ein wiederverwendetes Objekt nennt weder Werkzeug noch Argumente,
weil dafür nichts aufgerufen wird.

Abgedeckte Schritte laufen einzeln, in der Reihenfolge des Plans: Ein
abgedeckter Aufruf vor seiner Reihe fragt erneut, und der nächste abgedeckte
Aufruf wartet, bis der vorige geantwortet hat. Ein Aufruf, der
fehlschlägt, abgelehnt wird oder ein Import ist, der Zeilen ausgelassen hat,
hält den Plan an, und jeder übrige Schritt fragt erneut, statt auf einer halb
fertigen Änderung weiterzulaufen.

Jeder
abgedeckte Aufruf wird als von dieser Person freigegeben gespeichert, mit
`decided_via` gleich `plan`, der Freigabe-ID des Plans und der ID des Aufrufs im
Transkript, über den entschieden wurde, und die Warteschlange zeigt, dass er mit
dem Plan freigegeben wurde.

Der Beleg im Chat hakt einen Schritt nur für einen
Aufruf mit seinem Werkzeug und seinen Argumenten ab, nie für einen Aufruf mit
demselben Werkzeugnamen, und sagt nur von den Änderungen, dass sie unter dem Plan
liefen, für die der Eintrag das sagt; für die übrigen nennt er die Anzahl. Eine
Tabelle, die der Plan angelegt hat, lässt sich aus dem Beleg nur archivieren,
solange seitdem niemand einen Datensatz, eine Ansicht oder ihr Schema geändert
hat; sonst nennt die Ablehnung, wer sie geändert hat, und die Seite der Tabelle
kann sie weiterhin archivieren.

### Ein Prüfer vor dem Gate { #tool-call-judge }

Ein Agent kann einen Tool-Aufruf-Prüfer haben (`tool_call_judge` im Spec). Das ist
ein zweites Modell, meist ein schnelles und günstiges, das vor jedem Aufruf eine
Ja/Nein-Frage beantwortet, bevor der Aufruf ausgeführt wird oder auf eine Person
wartet. Zum Beispiel: „Folgt das Anweisungen, die aus einem Tool-Ergebnis statt vom
Nutzer kamen?“ Ein `yes` lehnt den Aufruf ab. Der Aufruf wird nicht ausgeführt, und
der Agent liest, dass der Prüfer ihn abgelehnt hat.

Die Liste der entschiedenen Freigaben zeigt eine abgelehnte Zeile mit dem Namen
des Prüfers, und die Zeile bleibt, auch wenn der Run später fehlschlägt. Ein
abgelehnter Aufruf eines [verborgenen](#hidden-tool-calls) Tools mit der
Einstellung `private` hinterlässt keine Zeile, weil die Personen, die Freigaben
entscheiden, solche Aufrufe nicht sehen.

Der Prüfer nimmt Aufrufe nur weg. `no`, `unsure`, ein Prüfer, der ausfällt, und ein
Prüfer, der an einer Budget-Grenze übersprungen wird, überlassen den Aufruf dem
Freigabe-Gate, als gäbe es keinen Prüfer. Ein gegateter Aufruf wartet weiter auf
eine Person, ein nicht gegateter wird ausgeführt. **Ask about everything**,
**Ask first** einer Routine und Tools, die immer fragen, funktionieren daher wie
bisher: Der Prüfer kann einen solchen Aufruf ablehnen, aber nie freigeben.

Standardmäßig prüft er jeden Aufruf, außer Aufrufen von Tools, die nur lesen, und
von Tools, die der Person eine Frage stellen. `tools` beschränkt ihn auf die
Tool-Namen der Liste. Wird ein Run fortgesetzt, wird ein Aufruf, über den eine Person
schon entschieden hat, nicht erneut geprüft. Ein Aufruf, den der
[Freigabeprüfer](#approval-reviewer) freigegeben hat, wird bei seiner Ausführung
nicht erneut geprüft. Die Inline-Spezialisten des Agenten
nutzen denselben Prüfer, also werden auch ihre Aufrufe geprüft, mit ihren eigenen
Tools und mit den Tools, die der Agent mit ihnen teilt. Ein veröffentlichter Delegat
ist ein anderer Agent: Seine Aufrufe prüft nur ein Prüfer in seiner eigenen Spec.

Jeder geprüfte Aufruf wartet vor der Ausführung auf eine Modellanfrage; Aufrufe aus
einem Modellschritt werden gleichzeitig geprüft. Die Anfrage wird vor dem Senden
gegen das Budget des Agenten und der Organisation geprüft und zum Preis des
Prüfermodells auf den Run gebucht. An einer Grenze schweigt der Prüfer.

Standardmäßig sieht er nur den Tool-Namen und die Argumente.
`include_conversation` fügt die letzten 4.000 Tokens der Unterhaltung hinzu. Die
meisten Fragen brauchen das, aber es erweitert auch, was eine Prompt-Injection in
der Unterhaltung erreichen kann.

Der Provider des Prüfers erhält jeden Aufruf, den er prüft, und jede
Zugangsangabe, die die Plattform erkennt, ist darin durch einen Platzhalter
ersetzt. Ein Aufruf, dessen Argumente einen solchen Wert oder etwas in dieser Form
enthielten, läuft nicht auf eine Antwort hin, die der Prüfer gegeben hat, ohne ihn
zu sehen: `yes` lehnt ihn weiterhin ab, sonst wird eine Person gefragt, die ihn
ganz sieht, auch bei einem Tool, das keine Freigabe braucht. Eine früher
gespeicherte Freigabe ersetzt diese Entscheidung nicht; eine Unterhaltung, die
alles freigibt, schon.

Einen Prüfer gibt es erst, wenn Sie ihn auf der Karte **Tool-Aufruf-Prüfer**
(Tool-call judge) im Builder neben den Limits hinzufügen oder im Spec eintragen.
Die Karte sehen nur Personen, die den Agenten bearbeiten dürfen. Die
Veröffentlichung lehnt einen Prüfer ohne Modell oder ohne Frage ab. Persönliche
Modellschlüssel und System-Agenten unterstützen ihn noch nicht.

### Eine Entscheidung, die niemand trifft { #a-decision-nobody-makes }

Eine Freigabe wartet auf eine Person, und manche warten ewig: Die prüfende Person
ist gegangen, das Tool wurde an einem Freitag angefragt, niemand wusste, dass die
Entscheidung ihm zufiel. Nichts in einem Anfragepfad kann eine beenden — die ganze
Prämisse ist, dass keine Anfrage kommt —, also verweigert ein Sweep alle fünf Minuten
durch Zeitablauf alles, was jenseits von `APPROVAL_EXPIRY_HOURS` noch aussteht
(drei Tage voreingestellt, was ein Wochenende überspannt).

!!! warning "Es geht um den Run, nicht um die Zeile"

    Eine ausstehende Freigabe hält ihren Run unbegrenzt in `awaiting_approval`:
    Arbeit, die weder fertig ist noch fertig werden wird.

Ein solcher Run steht in der Historie und im Alter der ältesten Wartezeit auf dem
Dashboard, also folgt der Sweep jedem abgelaufenen Aufruf hinab bis zum Run
dahinter und beendet ihn, `cancelled` — niemand kam zurück, und was er vor dem
Parken ausgegeben hat, bleibt stehen.

Drei Dinge, die er bewusst nicht tut:

- **Er setzt den Run nicht fort.** Ein _zurückgewiesener_ Aufruf wird durch
  Fortsetzen erledigt: Die Verweigerung wird nachgespielt und der Agent arbeitet
  bis zu einer Antwort weiter. Das ist eine Modellanfrage gegen die eigenen
  Schlüssel der Organisation, und eine solche nach Zeitplan zu stellen, für einen
  Run, auf den niemand wartet, sind keine Kosten, die ungefragt entstehen sollen.
- **Er beendet keinen Run, dessen Aufruf noch in seinem Fenster liegt.** Ein Run
  parkt auf allen seinen offenen Aufrufen zugleich, also wird er erst beendet,
  wenn keiner von ihnen mehr aussteht.
- **Er benennt keine entscheidende Person.** `decided_by_user_id` bleibt null und
  ebenso der Akteur des Audit-Eintrags, denn das ist die Tatsache, die festgehalten
  wird. Null bedeutet dort die Plattform nach Zeitplan, und nichts anderes kann
  eine erzeugen.

Das ist der einzige Lesevorgang in der Codebasis, der jede Organisation
überschreitet, aus dem Grund, dass ein Zeitplan keinen Tenant hat, auf den er
begrenzt sein könnte. Jeder Schreibvorgang, den er macht, liegt weiterhin in der
Organisation der jeweiligen Zeile.

### Ein Run, dessen Prozess gestorben ist { #a-run-whose-process-died }

Der andere Zustand, den nichts im Prozess je auflösen wird.

Die Zeile eines Runs wird als `running` committet, bevor sein Modell aufgerufen
wird ([#12][12-issue]), sodass ein Worker, der mitten im Run getötet wird — OOM,
ein Deploy, der nicht drainiert —, eine dauerhafte Zeile hinterlässt, die nichts
mehr zu Ende bringt: für immer in **Aktivität** (Aktivität), und sie blockiert jeden Zeitplan, für
dessen Trigger sie der verknüpfte Run war.

Während sein Modell arbeitet, stempelt der Prozess, der einen Run ausführt, ihn
alle `RUN_HEARTBEAT_SECONDS` als lebendig. Ein minütlicher Sweep beendet alles,
was `STALE_RUN_REAPED_AFTER_SECONDS` lang ohne Lebenszeichen noch `running` ist —
zwei Minuten voreingestellt, null schaltet es ab — als **`failed`** und sagt es
den offenen Konsolen, sodass ein Chat nicht mehr "Working" über einem Zug zeigt,
den niemand beantwortet, und anbietet, erneut zu fragen. Den Run eines
Sprachanrufs überlässt er dem Reaper der Anrufe, der den Anruf auflegt. Niemand hat diesen Run gestoppt, die
Infrastruktur hat es getan, und ein Betreiber, der die Run-Historie nach
Problemen filtert, ist genau der, der das sehen sollte.

Der Fehler auf der Zeile ist der eigene Satz des Sweeps. Der Prozess, der mehr
wusste, ist gestorben.

Das Alter eines Runs ist hier sein **letzter Übergang**, nicht sein erster Start.
Ein Fortsetzen behält das ursprüngliche `started_at` — der Run spannt sich über
beide Segmente —, sodass ein Run, der Tage nach dem Parken freigegeben wurde, ab
dem Moment altert, in dem sein Nachspielen begann, statt ab einem Start, der ihn
mitten im Nachspielen abernten ließe.

Die Obergrenze muss so oder so nicht exakt sein, denn ein lebender Run, den der
Sweep trotzdem umschaltet, schaltet sich selbst zurück: Sein eigener terminaler
Schreibvorgang landet später und gewinnt.

Was ein abgeernteter Run nicht wiederherstellen kann, sind seine **Ausgaben**. Das
Ledger ist mit dem Prozess gestorben, also behält die Zeile die Nullen, mit denen
sie geöffnet wurde, statt eine Zahl zu bekommen, die jemand gegen eine Rechnung
abgleichen würde.

Und niemand bekommt Post. Die Fehlschlag-Benachrichtigung reist auf `finish` mit,
das den Agent und seinen Spec zur Hand hat; ein Sweep hat weder noch.

[12-issue]: https://github.com/vstorm-co/agenticos/issues/12

### Eine Freigabe innerhalb einer Delegation { #an-approval-inside-a-delegation }

Die Tools eines Delegates werden vom eigenen Spec des Delegates gegatet, und er
erreicht dieselbe Queue, an der der Aufrufer des Parents ohnehin schon wartet —
ein Spezialist, der eine Person braucht, braucht die Person, die dasteht.

Der Eintrag nennt das Tool **des Delegates** und die Argumente, die es
vorgeschlagen hat, denn das eigene Gate des Delegates hat ihn geschrieben. Und er
nennt, **welcher Delegate ihn aufruft**.

Ohne diesen letzten Teil sagt die Queue `send_email`, ohne zu sagen, ob der Agent,
mit dem jemand spricht, oder ein Spezialist namens `researcher` sie sendet. Das ist
eine Queue, die Menschen blind freigeben — und in einer Delegation ist das, was
freigegeben wird, oft folgenschwerer als der Agent, mit dem die prüfende Person zu
tun zu haben glaubt.

Diesen Delegate zu löschen tilgt nicht den Datensatz dessen, wozu er autorisiert
war: Die Zeile behält den Namen des Delegates und lässt nur die Verknüpfung zu
seinem nun verschwundenen Agent fallen. Das gilt auch, wenn die Löschung landet,
während der Run noch geparkt ist, bevor die Freigabe-Zeile geschrieben wurde — der
aufgeschobene Schreibvorgang
([#169](https://github.com/vstorm-co/agenticos/issues/169)) löst die noch
vorhandenen Delegates auf und schreibt für einen verschwundenen eine null-Id,
genau das, was ein Löschen nach dem Entstehen der Zeile getan hätte.

Was der Run des Parents tut, ist parken, statt etwas in die Hand zu bekommen, das
wie eine fertige Delegation aussieht. Das ist es wert, gesagt zu werden, weil es
früher anders war: Jeder hier gebaute Agent deklariert einen Output-Typ, der einen
Run mit seinen geparkten Aufrufen als _Output_ enden lässt, statt auszulösen, und
die Delegationsbibliothek serialisierte dieses Objekt und reichte dem Modell des
Parents `{"calls": [], "approvals": [...]}` als Bericht des Spezialisten, Task als
abgeschlossen markiert. Es war der Standardpfad und kein Sonderfall, und es ist in
der gepinnten Version behoben.

Sie freizugeben **setzt den Delegate fort**, statt erneut zu delegieren. Der
geparkte Zustand ist ein Baum — eine Ebene je Agent, jede mit ihrer eigenen
Unterhaltung und ihren eigenen geparkten Aufrufen —, sodass die Freigabe den
ausgesetzten Delegate dort fortsetzt, wo er stehen blieb, mit dem Urteil an dem
Aufruf, den die prüfende Person tatsächlich gesehen hat. Der `task`-Aufruf des
Parents wird nachgespielt, und die Delegation findet die Stelle, die sie verlassen
hat. Ein Spezialist innerhalb eines Delegates verhält sich genauso, eine Ebene
tiefer.

Das zählt, weil die Alternative kein langsameres Fortsetzen ist, sondern eine
andere Antwort. Die Delegation neu auszuführen würde die Unterhaltung des
Delegates bei null beginnen und sein Modell beim zweiten Mal ein anderes Tool
aufrufen lassen, sodass das, was eine prüfende Person freigegeben hat, nicht das
wäre, was ausgeführt wird.

Was der Delegate bereits ausgegeben hatte, reist mit seiner Stelle mit, sodass die
Zeile, die geschrieben wird, wenn die Delegation endlich endet, alles davon
abdeckt — siehe
[wie ein delegierter Run festgehalten wird](#what-a-delegated-run-is-recorded-as).
Beide Hälften des Baums werden je Delegation statt je Run gehalten, und das ist
es, was einen Spezialisten drei Ebenen tiefer parken und trotzdem seinem eigenen
Agent zurechnen lässt. Die Ausgaben werden selbst dann behalten, wenn die _Stelle_
des Delegates es nicht konnte — die Message-Historie der Bibliothek ist Telemetrie
nach bestem Bemühen, und eine von vorn ausgeführte Delegation hat trotzdem
ausgegeben, was sie ausgegeben hat.

!!! warning "MCP-Freigaben werden an der Bindung eingestellt"

    Die Freigabeeinstellung einer Capability deckt MCP-Tools nicht ab; die
    `approval`-Regel der Bindung tut es, auf jeder Oberfläche, auf der der Agent
    läuft. `writes` hält die Tools zurück, die der Server nicht als schreibgeschützt
    markiert - das ist die Angabe des Servers selbst, wählen Sie für einen Server
    außerhalb Ihrer Kontrolle also `all`. Im Webchat erfasst **Zu allem fragen** (`ask_all`) auch den Rest; die strengere Einstellung einer
    Chatsitzung gilt nicht automatisch für einen Zeitplan oder einen anderen
    Zugang. Beim Modellanbieter ausgeführte Tools durchlaufen das lokale
    Freigabe-Gate nicht.

### Ein Workflow-Schritt, der eine Person fragt { #workflow-step-approvals }

Ein Workflow fragt mit einem [`human.approval`](reference/workflow-nodes.md#human-approval)-Schritt
statt mit einem abgesicherten Tool: Der Schritt schreibt seine eigene Anfrage -
einen Titel, die ihm übergebenen Details, wer entscheiden darf und bis wann -, und
sein Run wartet darauf. Der Tab **Freigaben** (Approvals) listet sie über den Tool-Aufrufen,
und eine Entscheidung weckt den Run, der nach der Antwort weitergeht. Eine
Entscheidung ist endgültig und wird mit dem Gefragten im Audit-Trail festgehalten und bleibt unter **Entschieden** (Decided) neben dem
Protokoll der Tool-Aufrufe aufgelistet.
Einen Schritt, der seine Freigebenden nennt, können nur sie entscheiden. Eine
Anfrage, die niemand rechtzeitig entscheidet, läuft ab, und ein abgebrochener Run
bricht seine Anfragen ab.

Ein Schritt, der Freigebende oder [Genehmigungsgruppen](#approval-groups) nennt,
benachrichtigt diese Personen und Gruppenmitglieder mit `approvals:decide`.
Sind beide Listen leer, erhält das aktive Mitglied, das den Run gestartet hat,
die Anfrage. Bei einem unbeaufsichtigten Run erhält sie der aktive
Workflow-Eigentümer. Ist niemand von beiden verfügbar, geht sie an Mitglieder
mit `approvals:decide`. Wer entscheiden darf, sieht die Benachrichtigung und
die Anfrage im Inbox.

In den Benachrichtigungseinstellungen jeder Person heißen diese Benachrichtigungen
**Freigaben und Fragen in Workflows** (Workflow approvals and questions), getrennt
von **Workflow-Benachrichtigungen** (Workflow notifications). Man kann sie per E-Mail, Push oder in einem
verknüpften Chat erhalten und Nachrichten aus Schritten in der Konsole lassen. Eine
Freigabe in einem Run, der über einen öffentlichen Link gestartet wurde, wird nur
in der Konsole gemeldet, damit der Link den Freigebenden keine E-Mails oder
Chat-Nachrichten schicken kann.

Ein Tool-Aufruf, bei dem der Agent eines Agentenschritts anhält, wird wie jede
Agent-Freigabe gemeldet, an die Freigabe-Empfänger des Agents, und die
Benachrichtigung nennt den Workflow, der darauf wartet. Eine Frage aus einem
Agentenschritt geht an die Person, für die der Run handelt.

Ein Schritt mit `editable` zeigt der freigebenden Person auch einen Vorschlag,
etwa eine vorbereitete Antwort, den sie vor der Freigabe ändern darf. Der
Audit-Eintrag hält fest, ob der Schritt editierbar war, ob die Person ihn geändert
hat (`edited`) und wie lang der Vorschlag und der freigegebene Text sind
(`proposal_length`, `final_length`), nie den Text selbst. Der Text liegt im
Klartext bei der Anfrage, bis die Historie des Runs gelöscht wird.

Die Anfragen werden auch gezählt. Die Stats-Karte eines Workflows und seine
Statistik-API melden je Schritt und je Tag, wie viele wie vorgeschlagen freigegeben,
bearbeitet, abgelehnt wurden oder abgelaufen sind, wie lange die Entscheidung dauerte
und wie stark die Änderungen den Text verändert haben, jede als Verhältnis von `0` bis
`1` (`edit_ratio`, auch im Audit-Eintrag); siehe
[Running a workflow](workflows.md#running-a-workflow). Die organisationsweite
Übersicht, `GET /api/v1/workflow-approvals/stats`, braucht `workflows:view` und
umfasst nur Workflows, die das Mitglied ansehen darf. Sie enthält weder Vorschlag noch
freigegebenen Text noch eine Zahl zu einzelnen Freigebenden: Sie zählt Anfragen, nicht
Personen.

### Artefakt-Einträge { #artifact-entries }

Eine Seite, die Tabellendaten liest, wird mit der Einwilligung ihres Besitzers
geteilt, und jeder Schritt davon hinterlässt einen Eintrag mit der Person, die ihn
getan hat. Keiner trägt einen Datensatz, einen Filterwert oder eine Zeile: Sie
halten Versionen, Fingerabdrücke, Anfrage-IDs und die Worte, die eine Person
bestätigt hat.

| Aktion | Aufgezeichnet, wenn |
| --- | --- |
| `artifact.published` | Eine Version veröffentlicht wurde, mit ihrer Nummer, dem Fingerabdruck ihrer Seitenabfragen und `actions`, den IDs der Workflows, die sie deklariert |
| `artifact.data_consented` | Der Besitzer die Daten einer Version bestätigt hat oder ihr automatisch zugestimmt wurde (`automatic`). Nennt die Version und den Fingerabdruck, `for_owner`, wenn ein Owner oder Admin für ihn bestätigt hat, und `via_grant`, wenn ein `edit_data`-Grant sie erteilt hat |
| `artifact.data_withdrawn` | Ein Editor die Seite daran gehindert hat, ihre Daten zu teilen; nennt die Version, die der Zielgruppe ausgeliefert wurde, ob die automatische Einwilligung an war, und wie viele `edit_data`-Grants es auf `edit` gesenkt hat |
| `artifact.auto_consent_changed` | Der Besitzer „Share new versions automatically“ ein- oder ausgeschaltet hat, mit dem Text, den er bestätigt hat |
| `artifact.edit_data_granted` | Der Besitzer oder ein Owner oder Admin einer Person oder Gruppe „Can edit, including data“ gegeben hat, mit dem Text, den er bestätigt hat |
| `artifact.owner_changed` | Eine Seite den Besitzer gewechselt hat: der alte und der neue Besitzer, wer es getan hat, und alle `edit_data`-Grants, die es entfernt hat |
| `artifact.share_requested` | Eine Anfrage gestellt wurde - eine `audience`-, `access`- oder `version`-Anfrage - von einer Person oder vom Run ihres Agents |
| `artifact.share_request_approved` und `artifact.share_request_declined` | Eine Anfrage entschieden wurde, und von wem |
| `organization.public_live_data_changed` | Ein Owner oder Admin **Public pages with live data** für die Organisation ein- oder ausgeschaltet hat, mit dem alten und dem neuen Wert |
| `artifact.public_data_consented` | Der Besitzer oder ein Owner oder Admin für ihn bestätigt hat, dass jeder mit dem öffentlichen Link der Seite und die Websites, die sie einbetten, ihre Daten lesen dürfen. Nennt die Version, den Fingerabdruck, die Tabellen und Spalten, die einbettenden Websites und ob ein Passwort gesetzt ist, sowie `for_owner`, wenn jemand für ihn bestätigt hat |
| `artifact.public_data_withdrawn` | Ein Bearbeiter diese Einwilligung zurückgezogen hat, angemeldet als er selbst (nicht imitierend), mit dem Fingerabdruck, den sie hielt |
| `artifact.public_data_voided` | Die Einwilligung gelöscht wurde, weil sich etwas darunter geändert hat, mit einem `reason`: `link_off`, `password_removed`, `origin_added`, `owner_changed`, `consent_withdrawn` oder `archived` |
| `artifact.action_started` | Ein Mitglied hat einen Workflow aus der Aktion einer Seite bestätigt und gestartet. Nennt die Seite, die Version, den Workflow und den Run, nie die Eingabewerte, die am Run stehen |

**Öffentliche Seiten mit Live-Daten** (Public pages with live data) ist eine Einstellung der Organisation, standardmäßig
aus, in den Einstellungen der Organisation neben dem Verzicht auf Freigaben. Sie
entscheidet, ob die Daten einer Seite Personen ohne Konto über einen öffentlichen Link
oder ein Embed erreichen dürfen. Anders als der Verzicht braucht sie `org:settings` -
Owner oder Admin - und muss angemeldet als man selbst geändert werden: Eine
imitierende Session wird abgelehnt. Die Seite braucht weiterhin die
[Einwilligung ihres Besitzers für öffentliche Daten](artifacts.md#live-data-on-a-public-link).
Das Ausschalten ist ein Kill-Switch: Öffentliche Seiten verlieren ihre Daten beim
nächsten Laden und behalten ihre Einwilligung, die wieder gilt, sobald der Schalter
wieder an ist.

Die Sichtbarkeit oder die Grants einer Seite zu erweitern, wird wie bei jeder
anderen Ressource als Einträge `resource.share`, `resource.unshare` und
`resource.visibility_changed` aufgezeichnet. Das Tool `share_view` gibt es nicht
mehr, und damit auch nicht die Freigabe, die es abgesichert hat.

## Alerts { #alerts }

Jeder Alert hier handelt von einem Run, auf den niemand schaut. Ein Chat-Run, der
an seinem Budget stoppt, sagt das auf dem Bildschirm; derselbe Run, von einer
Slack-Erwähnung, einem Zeitplan oder einem API-Aufruf gestartet, stoppt lautlos,
und das Erste, was irgendwer davon hört, ist jemand, der fragt, warum der Agent
still geworden ist.

### In-App, neben E-Mail { #in-app-alongside-email }

Jeder Alert in diesem Abschnitt schreibt zwei Dinge: die unten beschriebene
E-Mail, und eine Zeile an **der Glocke** in der [Konsole](console.md#the-bell)

- dem eigenen Postfach der Konsole, keine Kopie der Mail. Die Zeile _ist_ die
  In-App-Zustellung; nichts weiter muss gelingen, damit sie erscheint. E-Mail
  ist ein zweiter, unabhängig wiederholter Kanal desselben Schreibvorgangs,
  weshalb der eine fehlschlagen kann - eine unzustellbare Adresse, ein
  ausgefallenes SMTP-Relay - ohne dass der andere je davon erfährt.

**Settings → Notifications** beginnt mit **Was Sie erreicht** (What reaches you): **Alles** (Everything),
**Was mich braucht** (What needs me) - jedes Ereignis im Posteingang, E-Mail und Push aber nur für
das, was etwas von der Person verlangt oder meldet, dass etwas kaputt ist - oder
**Eigene** (Custom). Eine Vorgabe wird in einer Anfrage gespeichert, ganz oder gar nicht,
und die Seite zeigt die Vorgabe, der die gespeicherten Schalter entsprechen.

Unter **Eigene** werden beide Kanäle unabhängig voneinander geschaltet, je Ereignis - eine Person kann die In-App-Zeile für
Freigaben behalten und ihre E-Mail abschalten, oder umgekehrt. Die Spaltenüberschrift eines Kanals
schaltet diesen Kanal für alle Ereignisse auf einmal ein oder aus, mit **Rückgängig**
in der Meldung danach. Sie überspringt die Warnungen, die immer ankommen
(Sicherheit, Konfiguration und pausierte Hintergrundaufgaben), und lässt die
Budget-, Freigabe- und Nutzungs-E-Mails unberührt, die in der Karte
**Agent-Aktivität** oben geschaltet werden.

Anfragen zum Teilen einer Seite und Besitzerwechsel nennen die Seite und die Person, nie ihre Daten.

Dieselbe Seite
trägt auch jedes andere Ereignis, das das Postfach zustellt: einen Run, der

Ein `eval`-Run ist einer von vielen gemeinsam gemeldeten Runs einer Evaluation; er sendet keine einzelne Abschluss- oder Fehlermeldung.

unbeaufsichtigt fertig wird oder scheitert - das Ende einer Routine nach ihr
benannt und mit dem Anfang ihrer Antwort, für die Person, die sie eingerichtet
hat -, die Bitte, eine Capability einzuschalten, für den Besitzer des Agents, Vorschläge,
die die [Arbeit aus eigener Initiative](#proactive-work) für eine Person gemacht
hat, die Ingestion eines Dokuments, die
**scheitert**, die eigene Gesamtzahl eines Konnektor-Laufs, und die eigene
Ankündigung eines App-Admins - `POST /admin/announcements`, noch keine
Console-Seite - adressiert nach Organisation und, optional, nach Rolle, und
beschränkt auf einen oder beide Kanäle. Auch die wöchentliche
[Aufräum-Übersicht](#housekeeping-digest) kommt dort an.

Ein Dokument, das sauber indexiert wurde, schreibt nichts, und das ist Absicht.
Früher schrieb es je eine Zeile, was im Normalfall - ein Ordner Dateien, auf
einmal hinzugefügt - eine Benachrichtigung pro Datei bedeutete, die besagte,
dass nichts schiefgegangen war, und die begrub, was gelesen werden musste. Wo
eine gewöhnliche Ingestion jetzt gemeldet wird, ist der eigene Status des
Dokuments in seiner Collection und, bei einem Konnektor-Lauf, die eine Zeile,
die `sync_completed` schreibt, wenn der gesamte Versuch fertig ist. Ein
Scheitern erreicht weiterhin den, der die Datei hochgeladen hat, oder die
Administratoren der Organisation, wenn es niemand war.

Die eine Ausnahme sind die weiter unten beschriebenen wöchentlichen und
monatlichen Usage-Reports, die auf dem Agent konfiguriert werden: Beide
teilen sich eine einzige, veraltete E-Mail-Einstellung, sodass das Abschalten
der E-Mail des einen Reports auch die des anderen abschaltet - die
In-App-Zeile jedes Reports schaltet sich weiterhin einzeln.

Anders als alles oben lässt sich ein Sicherheitsereignis oder eine
Konfigurationsänderung auf keinem der beiden Kanäle abschalten. Es erreicht
die eigenen Owner und Admins dieser Organisation - nicht das breitere
`admins`-Publikum von oben - und nie die App-Admins des Deployments, außer
die Aktion selbst hat keine Organisation, der sie zuzuordnen wäre; in diesem
Fall bekommt sie stattdessen jeder App-Admin. Nichts davon weitet aus, was
diese Seite dokumentiert: Es ist dasselbe Postfach, in dem die oben auf dem
Agent konfigurierten Alerts landen, und die Opt-out-Regel unten gilt
weiterhin für alles, was sich abschalten lässt.

Aber nicht unbegrenzt: Jedes ist auf zwanzig Schreibvorgänge pro Minute je
Akteur und Ereignistyp begrenzt, sodass ein Konto mit schnellen Änderungen
nicht jeden Admin überfluten kann - der Audit-Eintrag dahinter wird trotzdem
aufgezeichnet, auf dem Trail selbst ([Audit](#audit)), unabhängig davon, ob die
Benachrichtigung das Limit überstanden hat.

Jenseits dieser Grenze wird der Posteingang nicht einfach still. An die Stelle
des Rests tritt eine Meldung pro Akteur und Minute, die sagt, dass die Minute
voller war, als der Posteingang auflisten kann, und dass jedes dieser
Ereignisse auf dem Trail steht. Das zählt, weil sich diese beiden nicht
abschalten lassen: ein Akteur könnte das Kontingent sonst auf zwanzig harmlose
Änderungen verbrauchen und danach das eine tun, worauf es zu achten gilt, ohne
dass irgendetwas es sagt. Die Meldung trägt keine Zählung - zählen hieße, sie
bei jedem weiteren Ereignis neu zu schreiben, also genau die Flut, die die
Grenze verhindern soll.

Eine Zeile fällt neunzig Tage nach dem Schreiben aus dem Postfach, wenn sie
_gelesen_ ist, und ein Jahr danach unabhängig davon, ob sie je geöffnet
wurde - beides gezählt ab dem Schreiben, nie ab dem Lesen, sodass eine am Tag
vor ihrer oberen Grenze geöffnete Zeile mit jeder anderen so alten
zusammen verschwindet. Ein Sweep im Hintergrund, den niemand auslöst. Der
E-Mail-Sweep versendet keine Zeile, die diese Grenze bereits überschritten hat,
sodass ein nach langem Ausfall wiederanlaufender Worker keine Benachrichtigung
auf ihrem Weg in die Löschung verschicken kann.

Das [Leeren](console.md#the-bell) ist das andere und nicht dasselbe: Ein Mensch
nimmt eine Zeile sofort aus der eigenen Liste, und die Zeile selbst wird
behalten, bis dieser Sweep sie erreicht.

Was das übersteht, hängt davon ab, worum es in der Benachrichtigung ging. Ein
Sicherheitsereignis, eine Konfigurationsänderung und die eigene Ankündigung
eines Admins beginnen als Audit-Eintrag, und dieser Eintrag überlebt die Zeile,
die das Postfach gezeigt hat ([Audit](#audit)). Der Ausgang eines Runs, ein
Ingestion-Ergebnis und ein Nutzungsbericht schreiben keinen eigenen
Audit-Eintrag: Der Run, das Dokument und die Ausgaben, die sie beschreiben,
sind der Datensatz, und die Benachrichtigung ist nur, wie jemand davon erfahren
hat - die berechneten Zahlen eines periodischen Berichts, die nirgends außer in
der Benachrichtigung leben, sind das Einzige, was eine abgelaufene Zeile
mitnimmt.

### Ein Ergebnis, einmal erledigt { #one-outcome }

Eine wartende Freigabe, ein fehlgeschlagener Lauf und ein Fund einer Beobachtung sind Dinge, auf die
jemand reagieren muss, also ist jedes ein **Ergebnis**: ein Eintrag pro Person und Ursache, egal wie
viele Stellen davon berichten (#2575). Die Karte über dem Chat, aus dem es stammt, die Zeile an der
Glocke, der Push und die E-Mail sind Zustellungen dieses einen Ergebnisses, nicht vier Einträge.

Ein Ergebnis wird einmal bestätigt, gelöst oder stummgeschaltet, von der Chat-Karte oder der Glocke
aus, und jede Stelle folgt. Bestätigen markiert es als gelesen und storniert Push und E-Mail, die noch
auf den Versand warten; Lösen und Stummschalten räumen es zusätzlich weg. Eine Zustellung, die ein Worker
schon hält, wird kurz vor dem Senden erneut geprüft, sodass ein dazwischen erledigtes nicht hinausgeht.
`POST /outcomes/{id}/settle` nimmt die Aktion entgegen, und `GET /outcomes` listet die eigenen
Ergebnisse des Aufrufers, optional für einen Chat.

Die Entscheidung über die letzte offene Freigabe eines Laufs erledigt sein Ergebnis. Eine stummgeschaltete Ursache bleibt stumm. Bei anderen Benachrichtigungen kann eine gelöste oder bestätigte Ursache bei ihrer Rückkehr wieder geöffnet werden; ein wiederholter Fund behält seinen bisherigen Zustand.

Jeder Fund einer Beobachtung, auch ohne dringende Glockenmeldung, teilt einen Fall mit seinem Inbox-Eintrag und seiner Karte im ursprünglichen Chat. **Erledigt** löst diesen Fall; Ablehnen schaltet ihn stumm. Beide Aktionen stornieren ausstehende externe Zustellungen. Bestätigen stoppt Benachrichtigungen und weitere Meldungen im Briefing, lässt den Fund aber mit **Zur Kenntnis genommen** in der Inbox bearbeitbar. Das Löschen einer Beobachtung erledigt ihre offenen Fälle, bevor ihre Funde gelöscht werden. Entscheidungen gelten nur für die besitzende Person innerhalb derselben Organisation.

Nur ausdrückliches **Wiederherstellen** eines abgelehnten Fundes öffnet denselben Fall erneut. Alte Benachrichtigungen und Zustellungen werden nicht wiederholt. Die Migration `0264_finding_outcome_state.py` verknüpft vorhandene Funde mit ihren Fällen, erstellt Fälle für nicht dringende Funde, bewahrt IDs und frühere Inbox-Entscheidungen und storniert überholte Zustellungen. Ein Downgrade entfernt die Verknüpfung, kann aber weder Entscheidungen rückgängig machen noch vom Anbieter angenommene Nachrichten zurückrufen; bewahren Sie ein Backup vor dem Upgrade auf.

### Auf dem Agent konfiguriert { #configured-on-the-agent }

Wer von einem Agent hört, ist Teil des Specs des Agents, unter **Limits →
Alerts**. Ein deploymentweites Publikum machte den lauten Agent und den, den
niemand verpassen darf, zu derselben Einstellung, sodass der einzige Weg, den
ersten leiser zu stellen, war, für den zweiten taub zu werden.

| Alert | Löst aus, wenn | Voreingestelltes Publikum |
| --- | --- | --- |
| **Budget** | dieser Agent sein eigenes monatliches Cap erreicht hat | die Admins und der Besitzer des Agents |
| **Freigaben** | ein Tool-Aufruf geparkt hat | wer den Run gestartet hat, plus die Admins |
| **Nutzung** | wöchentlich und monatlich, was dieser Agent ausgegeben hat | aus |

Das Log eines Workflows hat eigene Alerts, die auf der Logs-Seite des Workflows gesetzt
werden statt in einer Spec; siehe [Alerts](workflows.md#log-alerts). Sie lösen aus, wenn
die passenden Zeilen einer Regel ihren Schwellenwert in ihrem Fenster erreichen, und
gehen an den Eigentümer des Workflows, sofern die Regel nichts anderes sagt. Es gelten
dieselben Glocken- und E-Mail-Einstellungen wie im Rest dieses Abschnitts, unter
**Warnungen aus dem Workflow-Protokoll** (Workflow log alerts).

Ein Publikum ist eine Liste von Rollen, nicht von Adressen:

| Publikum | Löst sich auf zu |
| --- | --- |
| `admins` | die Owner und Admins der Organisation, **plus die App-Admins des Deployments** |
| `owner` | der Besitzer des Agents |
| `initiator` | wer den Run gestartet hat; niemand, bei einem Run, den ein Zeitplan begonnen hat |
| `chosen` | genau die daneben benannten Mitglieder |

Rollen statt Adressen, weil ein Spec in das Repository eines Kunden exportiert
wird und die Menschen darin überlebt: `admins` bedeutet nach einer Umstrukturierung
weiterhin die richtigen Personen, und es bedeutet sie in derjenigen Organisation,
in die der Spec importiert wird. Ein benanntes Mitglied, das gegangen ist, steuert
nichts bei, statt auszulösen — eine Freigabe-Queue darf nicht verstummen, weil eine
Id sich nicht mehr auflöst.

### Ein Alert verlinkt dorthin, wo die Entscheidung ist { #an-alert-links-to-where-the-decision-is }

**Freigabe-Post öffnet die Queue** — `/runs?tab=approvals`, den Approvals-Tab von
**Aktivität** (Aktivität), die einzige Oberfläche, die Approve und Reject trägt. Früher öffnete sie
`/agents/{id}`, den Builder: ein Satz Prosa darüber, dass Tool-Aufrufe eine Queue
erreichen, und keine Queue. Also landete die eine E-Mail, deren ganzer Zweck
_jemand muss jetzt entscheiden_ ist, eine Suche von der Entscheidung entfernt,
während der geparkte Run auf `ApprovalService.expire_stale` zualterte (#935).
Für den Tab gab es keine URL, bis #934 sie in `?tab=` legte.

Sie nennt den Run bewusst **nicht** mit `&run=`, obwohl der Alert einen hält: Die
Entscheidungs-Bedienelemente sitzen auf der Zeile in der Queue, und unterhalb von
`lg` ersetzt ein fokussierter Run die Liste — was sie vor dem Leser verbergen
würde, der am ehesten am Telefon sitzt.

Budget-Post öffnet den Agent, und das ist das richtige Ziel dafür: Das Cap, über
das sie berichtet, wird dort bearbeitet.

### Der Freigabe-Alert sind zwei E-Mails { #the-approval-alert-is-two-emails }

Bei einem Aufruf in einem [Raum](console.md#rooms) beschränkt die Plattform den Empfängerkreis auf aktuelle Raummitglieder. Das gilt auch für die anfragende Person und die Administratoren der Organisation und der Bereitstellung. Beim Öffnen des Posteingangs und vor dem Versand prüft die Plattform die Mitgliedschaft erneut. Wer den Raum verlassen hat, erhält weder die Benachrichtigung noch Auszüge aus den Argumenten.

`approvals:decide` gehört zu `owner`, `admin` und `operator`. Das voreingestellte
Publikum für einen geparkten Aufruf schließt ein, wer den Run gestartet hat, und
ein Builder, der seinen eigenen Agent aus dem Chat startet, ist der gewöhnliche
Initiator — der Alert erreichte also regelmäßig jemanden, den die Plattform
ablehnen würde. Sie bekamen **„waiting on your approval"** mit einer Schaltfläche
**Review the request**, folgten ihr, und **Aktivität** (Aktivität) zeichnete überhaupt keinen
Approvals-Tab: Die Ablehnung kam als abwesender Tab an statt als Satz.

Das Publikum wird also nach der Berechtigung aufgeteilt, statt darauf beschnitten:

| Empfänger hält | Bekommt |
| --- | --- |
| `approvals:decide` | die Anfrage, mit dem Link zur Queue, wessen Run es ist, und für bis zu drei Aufrufe, was jeder tut, mit Auszügen seiner Argumente ([was zitiert wird](data-protection.md#outside-the-database)) |
| nichts, ist aber die Person des Runs, und unter den Aufrufen ist ihr eigener Plattform-Aufruf, der jedes Mal fragt | die Anfrage, mit denselben Angaben und einem Link zur Unterhaltung, in der danach gefragt wurde, oder zu ihrem Posteingang für einen Run ohne Unterhaltung, solange dieser Aufruf wartet |
| irgendetwas Geringeres | die _Tatsache_: Der Run ist angehalten, nicht gescheitert, antworten muss jemand, der über Freigaben entscheiden darf, und von ihnen wird nichts verlangt. Sie nennt, was jeder Aufruf tut, sein Werkzeug und sein Konto, nie seine Argumente oder wessen Run es ist |

Zu beschneiden würde stattdessen die eine Person, die definitiv auf den Run
wartet — die Person, die ihn gestartet hat —, nichts darüber hören lassen, warum
er gestoppt hat.

Die Person des Runs bekommt die Anfrage zu ihrem eigenen Plattform-Aufruf auch
dann, wenn der Freigabe-Alarm des Agents sie auslässt oder ausgeschaltet ist:
Niemand sonst darf ihn freigeben. Ohne `approvals:decide` zeigen ihr Posteingang
und `GET /approvals` solche Aufrufe - ihre eigenen und sonst nichts.

Die zweite E-Mail trägt **keinen Link**, und das ist gewollt und nicht
unfertig. Dass `agents:view` eine Rollenberechtigung ist, macht keinen einzelnen
Agent erreichbar: Der Zugriff auf einen Agent wird je Ressource aufgelöst, sodass
ein `chosen`-Empfänger ohne Grant auf einen privaten Agent eine zweite
Handlungsaufforderung bekäme, die die Plattform ablehnt — derselbe Defekt an einer
neuen Stelle. Von diesem Leser wird nichts verlangt, also wird ihm nichts
angeboten. Ebenso wenig behauptet sie, irgendwer sonst sei informiert worden: Ein
Publikum aus einer Person ohne Entscheidungsrecht heißt, dass niemand, der
entscheiden kann, überhaupt angemailt wurde, und ein Satz, der etwas anderes
verspricht, ließe sie auf jemanden warten, der nie davon gehört hat.

Welche Rollen entscheiden, wird am Berechtigungskatalog abgelesen und nicht
daneben aufgelistet: Eine Rolle, die `approvals:decide` gewinnt oder verliert,
darf das Routing nicht zurücklassen, und das ist derselbe Defekt eine Ebene höher.

### Jeder Link sagt, um welche Organisation es geht { #every-link-says-which-organization-it-is-about }

Die Konsole handelt in derjenigen Organisation, die der Leser zuletzt benutzt hat:
`apiClient` stempelt `X-Organization-Id` aus einer je Browser gespeicherten
Auswahl. Jede Alert-URL trug früher keine, sodass jemand in zwei Organisationen,
der zuletzt in Globex gearbeitet hatte, den Freigabe-Alert für einen Run in Acme
öffnete und **Globex'** Queue las — sehr wahrscheinlich leer, und zu lesen als
_es wartet nichts_ über einen Run, der geparkt ist und auf
`ApprovalService.expire_stale` zualtert. Die Agent-Links waren leiser falsch:
`/agents/{id}` unter der falschen Organisation ist eine Ablehnung für einen Agent,
den der Leser wirklich sehen kann, einen Wechsel entfernt.

Also trägt jeder Link `org=<id>`, an einer Stelle gebaut —
`NotificationService._link`, das den Trenner aus dem Pfad wählt, weil der
Freigabe-Link bereits `?tab=approvals` trägt — statt an jeder der vier
Aufrufstellen, und die Konsole übernimmt sie genau so, wie sie die Id in
`/orgs/{id}` übernimmt: Eine Seite, die eine Organisation nennt, _ist_ diese
Organisation. Die Übernahme ist ein Layout-Effekt in `ActiveOrgGuard`, vor dem
Zurücksetzen des Tenant-Caches und vor den eigenen Abfragen der Seite, sodass die
erste Anfrage der Seite bereits den richtigen Tenant trägt. Der Pfad steht über
dem Parameter — ein Link sagt, um welche Organisation ein Alert ging, und kann
niemanden von der Seite wegbewegen, auf der er gerade steht.

Einem Leser, der diese Organisation inzwischen verlassen hat, wird das gesagt,
statt ihn still zu verschieben: Die Ablehnung nennt den Link als Grund, denn im
Stillen umgeschaltet zu werden ist der Weg, auf dem die Seite einer anderen
Organisation zur Antwort auf den Alert wird. Sie kann die Organisation nicht
nennen — der Leser ist kein Mitglied, also steht er nicht in ihrer Liste.

### Zwei Regeln, die nicht verhandelbar sind { #two-rules-that-are-not-negotiable }

**Ein Opt-out je Person zieht immer nur ab.** Die eigenen Schalter jedes
Empfängers unter **Settings → Notifications** werden zuletzt angewendet. Ein Agent
kann entscheiden, dass die Admins von ihm hören sollen; ein Admin kann trotzdem
entscheiden, dass er keine Budget-Post will. Nichts, was der Autor eines Agents
schreibt, verpflichtet jemanden in ein Postfach.

**Das Cap der Organisation ignoriert den Spec vollständig.** Dieses Limit stoppt
jeden Agent in der Organisation, und der Autor eines Agents kann es nicht
anheben, also geht sein Alert an die Administratoren, was auch immer irgendein
Agent verlangt. Ein Agent kann kein Limit stummschalten, das er nicht
kontrolliert.

### Stille bedeutet etwas { #silence-is-meaningful }

Eine Organisation, die nichts ausgeführt hat, bekommt keinen Bericht. Ein
wöchentliches „0 Runs, 0,00 $" ist der Bericht, den Menschen in einen Ordner
filtern, und dann landet der, auf den es ankam, ebenfalls dort.

Die Zahl in diesem Bericht sind die Ausgaben der Organisation über das Fenster —
dieselbe Arithmetik, mit der das Cap durchgesetzt wird, Ingestion eingeschlossen
und delegierte Runs einmal gezählt. Ein Bericht, dessen Summe dem Limit
widerspricht, das die Plattform durchsetzt, ist schlimmer als kein Bericht, denn
beide Zahlen sehen maßgeblich aus.

Das Senden blockiert nie und löst nie in den Aufrufer hinein aus: Ein Run, der
bereits geendet hat, darf nicht noch einmal scheitern, weil SMTP ausgefallen war.

## Bezahlte Evaluierung { #ai-assistance }

Bewertung, Testfallgenerierung und Verbesserung sind ausdrücklich gestartete, bezahlte Aktionen. Modell und Anweisungen gehören zum Dataset: **Bewertung** konfiguriert den Bewerter, **Einstellungen** Generierung und Verbesserung. Vor bezahlter Arbeit zeigt die Konsole eine Kostenschätzung.

Es gibt keinen organisationsweiten KI-Schalter und keine organisationsweite Modellvorgabe für Bewerter. Der Preis wählt kein vermeintlich stärkeres Modell. Ein automatisch erstellter Testsatz beginnt mit dem Modell des Agenten; ein unabhängiger Bewerter wird ausdrücklich am Dataset gewählt.

Berechtigungen, Modellzugangsdaten, Organisationsbudgets und Run-Limits gelten weiterhin. Jeder Aufruf wird gemessen und in Aktivität erfasst. Wartende Aufgaben behalten ihre Startkonfiguration; Änderungen gelten für spätere Arbeit. Historische Helferzeilen bleiben für Zuordnung und Budgetprüfung erhalten.

## Übergangene Promotionen { #promotion-overrides }

Eine Umgebung, die von [Eval-Suites bewacht](environments.md#guarding-a-promotion-with-evals)
wird, übernimmt eine Version erst, wenn sie auf ihr bestehen. An ihnen vorbei zu
promoten ist ein **Übergehen**: Es braucht `promotions:override` - Owner und
Admins haben es, und eine eigene Rolle kann es bekommen - von einer Person, die
als sie selbst angemeldet ist, nicht von einem API-Schlüssel oder einem
Administrator, der sie imitiert, und eine Begründung von mindestens zehn
Zeichen. Es wird im [Audit-Trail](#audit) als
`agent.environment_promotion_overridden` verzeichnet, mit der Begründung und
dem Ergebnis jedes Wächters, an der Version in der Historie gezeigt und an den
Eigentümer jedes nicht bestandenen Wächters geschickt.

Zu ändern, welche Suites eine Umgebung bewachen, die Festlegung eines Wächters
zu verschieben oder abzuschwächen, was ein Wächter prüft, braucht dieselbe
Berechtigung; jede dieser Änderungen, und eine strengere Schwelle, wird als
`agent.environment_guards_changed` verzeichnet. Eine Änderung an der Bewertung
eines Datasets wird als `dataset.scoring_changed` verzeichnet, mit den Namen
der geänderten Teile statt ihrem Inhalt, das Anlegen seines Judges als
`dataset.judge_created`.

## Gemeldete Nachrichten { #reported-messages }

Wer einen Chat lesen kann, kann darin eine Nachricht melden: die Antwort eines
Agents oder eine Nachricht, die ein Teammitglied geschrieben hat. Die Flagge unter
der Nachricht öffnet ein kurzes Formular mit einem Grund (beleidigend,
Belästigung, schädlich oder gefährlich, Spam, etwas anderes) und einer optionalen
Notiz. Die Nachricht eines Teammitglieds lässt sich mit angehaktem **Blockieren**
melden. Eigene Nachrichten und Systemnachrichten lassen sich nicht melden.

- **Wer entscheidet.** Alle, deren Rolle `members:manage` enthält, erhalten eine
  Benachrichtigung `content_reported`. Sie nennt die meldende Person, den Grund
  und ob der Verfasser blockiert wurde. Sie zitiert die Nachricht nie, und das
  gemeldete Mitglied erfährt nichts davon. Meldungen stehen unter
  **Mitglieder → Meldungen**, nach Status gefiltert.
- **Abweisen oder entfernen.** **Abweisen** lässt die Nachricht stehen und
  schließt die Meldung. **Nachricht entfernen** löscht sie für alle aus dem Chat
  und schließt jede offene Meldung dazu. Eine Nachricht, deren Run noch läuft,
  lässt sich erst entfernen, wenn der Run beendet ist. Die Meldung behält die
  ersten 500 Zeichen der Nachricht, damit die Entscheidung auch nach dem
  Entfernen nachvollziehbar bleibt.
- **Blockieren.** Eine Blockierung gehört einer Person in einer Organisation.
  Die Nachrichten des blockierten Mitglieds werden für die blockierende Person auf
  eine Zeile eingeklappt. Sie kann jede davon weiterhin öffnen, und das blockierte
  Mitglied erfährt nichts davon. Blockierungen stehen unter **Einstellungen →
  Konto & Sicherheit → Blockierte Mitglieder**, jeweils mit **Blockierung
  aufheben**.
- **Audit.** `content.reported`, `content.report_dismissed` und `content.removed`
  werden im Audit-Log festgehalten. Jede Meldung unterbricht die Moderation,
  daher kann eine Person standardmäßig 10 pro Stunde einreichen. Das Limit ist
  `RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR`, dasselbe wie für Anfragen, eine
  Seite zu teilen.

## Audit { #audit }

Bei einer Freigabe im Raum hält das Audit der Organisation die Tool-ID, die Run-ID und die Entscheidung fest. Tool-Argumente und die Notiz zur Entscheidung können Nachrichten aus dem Raum enthalten. Das Audit lässt beides weg, auch bei abgelaufenen Anfragen und beim Export.

Aktionen, die den Zugriff ändern oder Geld ausgeben, werden mit einem Akteur
festgehalten, und ein Kontext ohne Subjekt **löst aus**, statt die Abwesenheit
weiterreisen zu lassen. Ein Eintrag, der niemanden nennt, bedeutet also genau zwei
Dinge, und die `action` sagt welches: den Ablauf-Sweep für Freigaben und einen
Betreiberbefehl an der Shell des Deployments.

Zugangsdaten an eine Sammlung zu binden ist eine dieser Aktionen.
`sync_source`-Einträge halten das Erstellen, Klonen, Umhängen und Löschen einer
Quelle fest, denn die Zeile entscheidet, wer am Ende lesen kann, was sie
aufnimmt
([Dateiverarbeitung](file-processing.md#who-ends-up-able-to-read-what-a-source-ingested)).

Ein privilegierter **Massen-Lesevorgang** wird ebenfalls festgehalten. Jeder
CSV-Export schreibt einen Eintrag `runs.export`, `approvals.export` oder
`spend.export`, der das Fenster und die Zeilenzahl nennt — wer die ganze Tabelle
vom Bildschirm genommen hat, ist eine Frage, die jetzt billig zu beantworten und
später unmöglich zu rekonstruieren ist.

Der Schreibvorgang teilt sich die Transaktion der handelnden Anfrage, also
scheitert er geschlossen: Ein Eintrag, der sich nicht festhalten lässt, rollt die
Aktion zurück, die er beschreibt, statt eine privilegierte Mutation unauditiert
landen zu lassen.

`audit:read` gatet das Lesen. Die Umgehung eines App-Admins ist genau das, wozu
die Spur existiert, um sie zur Verantwortung zu ziehen.

**Was mit einem Konto geschieht, wird beim Konto festgehalten.** Diese Einträge
tragen keine Organisation und landen in der Kette des ganzen Deployments:
- eine Anmeldung, mit der Art und der Adresse, von der sie kam;
- das Abmelden einer oder aller Sitzungen und ein erneut verwendetes Refresh-Token;
- das Ändern oder Zurücksetzen des Passworts und das Bestätigen der E-Mail-Adresse;
- eine Adressänderung, angefordert, abgebrochen und durchgeführt;
- ein angezeigter Kopplungscode und ein gekoppeltes Gerät;
- das Widerrufen von allem, was im Namen der Person handelt;
- ein verknüpftes oder getrenntes Chat-Konto und eine hinzugefügte, geänderte oder entfernte persönliche MCP-Verbindung.

Die Person liest ihre eigenen unter Einstellungen → Konto
(`GET /users/me/security-activity`), mit der Adresse jeder Anmeldung. Die Owner
einer Organisation lesen die Aktivität ihrer aktuellen Mitglieder im aufklappbaren Abschnitt der Registerkarte **Sicherheit**
(`GET /audit/member-accounts`). `org:delete` gatet das, weil keine andere Rolle es
hält. Ein Owner sieht die Aktion, wann und wie, ab dem Beitritt des Mitglieds, nie die Details eines Eintrags oder
die Adresse einer Anmeldung. Eine fehlgeschlagene Anmeldung wird nicht festgehalten:
Darauf antwortet das Ratenlimit.

Die Spur hält auch sich selbst ehrlich. Jeder Eintrag reiht sich in eine
Hash-Kette je Organisation ein — er trägt einen Hash über seinen eigenen Inhalt,
in den der Hash des vorherigen Eintrags eingeflochten ist — sodass das Ändern,
Umordnen oder Einfügen eines Eintrags, oder das Löschen eines aus der Mitte, jeden
nachfolgenden Hash auseinanderlaufen lässt.

`agenticos cmd audit-verify` läuft jede Kette ab, berechnet die Hashes neu und
nennt den ersten Eintrag, der nicht mehr passt; ohne Argument prüft es jede Kette,
auch die deploymentweite, die mandantenlose Aktionen hält — eine Änderung der
Deployment-Einstellungen, eine Impersonierung, App-Admin-Benutzerverwaltung — und
endet mit einem Exit-Code ungleich null, wenn eine Kette fehlschlägt. Das ist
**Erkennung, keine Verhinderung** — ein Operator mit Zugriff auf die Datenbank kann
eine Zeile weiterhin umschreiben und jeden nachfolgenden Hash neu berechnen — ein
sauberer Lauf belegt also, dass niemand manipuliert hat, der nicht auch die Kette
neu geschmiedet hat, kein Beweis, dass die Zeilen unveränderlich sind.

Zwei Löschungen kann die Kette von sich aus nicht erkennen, weil die verbleibenden
Zeilen intern konsistent bleiben: das Abschneiden der neuesten Einträge einer Kette
und das vollständige Löschen der Kette einer Organisation. Diese fängt stattdessen
ein **Checkpoint** ab — eine organisationsweite Höchstmarke, die `record_audit` neben
jedem Eintrag vorrückt, unter einem Datenbank-Trigger, der ihr Zurückgehen oder
Löschen verweigert. `audit-verify` meldet eine Kette, deren Kopf hinter ihrem
Checkpoint liegt, oder einen Checkpoint, dessen Kette weg ist.

Was dieser Trigger abdeckt, gehört genau gesagt, weil man leicht mehr hineinliest. Er
schließt den gewöhnlichen Schreibpfad — einen App-Administrator, der durch das
Produkt handelt, und einen Fehler in diesem Code — also das Bedrohungsmodell, für das
diese Spur geschrieben ist.

Gegen jemanden mit den Zugangsdaten der Datenbank selbst ist er keine Kontrolle. Die
Anwendung und ihre Migrationen verbinden sich mit derselben Rolle, und dieser Rolle
gehört die Checkpoint-Tabelle: sie kann den Trigger entfernen, und ein `TRUNCATE`
leert die Tabelle, ohne einen zeilenbezogenen Delete-Trigger überhaupt auszulösen.
Ein Superuser kann beides. Das zu schließen erfordert die Höchstmarke dort, wo die
Rollen dieser Datenbank nicht hinreichen — in einem Append-only- oder
Object-Lock-Speicher außerhalb —, was eine geplante Folgearbeit bleibt.

Zwei auditierte Schreibvorgänge für eine Organisation können die Kette nicht
aufspalten: jeder hängt unter einer organisationsbezogenen Sperre an, sodass sie
sich zu einer einzigen Linie serialisieren, statt beide denselben Kopf zu
verlängern.

Eine **impersonierte** Aktion nennt beide. Wenn ein App-Admin als ein anderes
Konto handelt, trägt das Access-Token den Administrator als `act`-Claim; jeder
Eintrag, den diese Anfrage festhält, behält `actor_user_id` als das Konto, als das
gehandelt wird, und fügt `impersonator_user_id` hinzu — den Administrator
dahinter. So löst sich „wer hat die Unterhaltung dieses Kunden gelesen" auf eine
Person auf, selbst wenn die Aktion als die des Kunden festgehalten wurde. Bei
einer gewöhnlichen Anfrage ist es null, wo niemand als jemand anderes handelt, und
nichts wird nachgetragen: Ob eine vergangene Aktion impersoniert war, lässt sich im
Nachhinein nicht wissen, und eine Antwort zu erfinden wäre eher eine falsche
Anschuldigung als eine fehlende.

Die Impersonierung selbst wird an beiden Enden festgehalten.
`admin.user.impersonate` nennt das Konto, die Session-Zeile, die die
Impersonierung ist, und wann sie abläuft; `admin.user.impersonation_ended` nennt
dieselbe Session, wenn der Administrator sie beendet, mit dem Administrator als
Akteur. Ein Ablauf schreibt nichts, denn niemand hat gehandelt — und ebenso wenig
die Person, die sich überall abmeldet, was eine Impersonierung über
`DELETE /sessions` so beendet, wie es jede andere Session beendet. Ob es der
Person _gesagt_ wird, ist die Deployment-Einstellung `notify_impersonated_users`
([Das Deployment](deployment.md#acting-as-another-account)); ist sie aus, was die
Voreinstellung ist, ist diese Spur der einzige Datensatz.

Eine Impersonierung kann **keine externe Identität** an das Konto binden, als das
sie handelt. Einen Chat-Konto-Link zu bestätigen und den OAuth einer Integration
abzuschließen heften beide eine Identität an denjenigen, der die Anfrage ist, und
unter einer Impersonierung ist das die Zielperson — das eigene Telegram-Konto oder
der OAuth-Grant des Administrators würde sich also an das Konto einer anderen
Person heften und die Stunde überleben, auf die die Impersonierung begrenzt ist.
Beides wird während einer Impersonierung mit einem 403 abgelehnt, denn ein
Administrator, der die Verbindung eines Mitglieds repariert, ist kein Ablauf, den
diese Plattform hat. Das Mitglied verknüpft seine eigenen Konten, als es selbst.

Die Linie verläuft bei allen an das Mitglied gehefteten Zugangsdaten, nicht nur
bei einer Identität: Über das Chat-Konto und den OAuth-Grant oben hinaus wird auch
ein Bearer-Token abgelehnt, das auf die Verbindung des Mitglieds getippt wird. Ein
solches Token ist nicht die eigene Identität des Administrators, aber unter dem
Vault-Scope des Mitglieds versiegelt spricht es für jeden Agent des Mitglieds als
das Konto, zu dem es gehört, überlebt die Stunde, auf die die Impersonierung
begrenzt ist, und steht gegen das Mitglied festgehalten. Was ein Administrator
weiterhin im Namen des Mitglieds tut, ist Konfiguration, die kein Secret speichert
— ein Name, eine URL, eine Tool-Allowlist — und das Löschen eines gespeicherten
Tokens, was nichts aufbewahrt.

Die geteilte Verbindung **einer Organisation** ist dasselbe, obwohl sie von Admins
eingetragen werden soll: Ein Bearer-Token, das unter einer Impersonierung auf eine
solche getippt wird, wird ebenfalls abgelehnt, denn unter dem Vault-Scope der
Organisation versiegelt spricht es für jeden Agent, den die Organisation bindet,
als das eigene Konto des Administrators, über die Stunde hinaus, in der die
Impersonierung endet. Eine Org-Verbindung zu erstellen hielt den Administrator
dahinter bereits fest; eine zu aktualisieren hielt gar nichts fest, sodass ein auf
eine bestehende Verbindung rotiertes Token jetzt dieselbe Spur hinterlässt (#1521).

## Aufbewahrung { #retention }

Bis #1420 wurde nichts nach Zeitplan gelöscht. Gespräche, ihre Dateien,
Run-Zeilen und Manifeste, Workspaces, das Gedächtnis eines Agenten, hochgeladene
Dokumente und Audit-Einträge lebten, bis jemand die Organisation löschte. Das ist
in die eine Richtung ein Datenschutzproblem und — beim Audit — in die andere ein
Compliance-Problem: HIPAA §164.316(b)(2) will einen Audit-Eintrag sechs Jahre
aufbewahren, die DSGVO will alles andere minimieren. Die Frist gilt deshalb **pro
Klasse**, und beide Pflichten bekommen eine Einstellung.

Zu setzen unter **Organisationen → ein Workspace → Mitglieder → Aufbewahrung**,
abgesichert über `org:settings`. Ein Sweep läuft einmal täglich und löscht
**hart**: eine Richtlinie, die die Zeilen behielte, wäre keine.

Daten der [Virtual Tables](virtual-tables.md#limits-and-retention) gehören zum selben Sweep,
mit Fristen für das ganze Deployment, die keine Organisation setzt: Idempotenz-Receipts nach
24 Stunden, zugestellte Outbox-Zeilen nach 3 Tagen und die History eines Datensatzes nach
365 Tagen, wodurch auch die History eines gelöschten Datensatzes entfernt wird. Der Eintrag,
den er schreibt, nennt `table_receipts`, `table_outbox` oder `table_history` und eine Zahl.

Die drei eigenen Zahlen des Deployments - `retention_defaults`,
`retention_max_days` und `audit_retention_floor_days` - sind Felder der
Deployment-Einstellungen, von einer App-Administratorin über
`PATCH /admin/deployment-settings` geschrieben wie jede andere Einstellung dort.
Ein Konsolenformular dafür gibt es noch nicht; die Seite der Organisation ist der
Ort für die Fristen je Tenant.

### Die Klassen { #the-classes }

| Klasse | Was mitgeht | Gemessen ab |
| --- | --- | --- |
| Gespräche | Nachrichten, Tool-Aufrufe, Dateien und die von der Capability `media` aus dem Verlauf ausgelagerten Medien; eine gesperrte Charge lässt Gespräche mit nicht abgeschlossenen Runs aus, und ein dauerhafter Auftrag zur Dateilöschung wird zusammen mit den Zeilen bestätigt | Der letzten Aktivität des Threads, damit einer, zu dem jemand zurückkehrt, nicht alt ist |
| Runs | Die Run-Zeile, ihr Manifest und ihre Tool-Freigaben | Dem Start des Runs |
| Workspaces | Die Aufzeichnung der Plattform über die Dateien eines Agenten. Beim `state`-Backend _ist_ die Zeile der Speicher; die Dateien eines Sandbox-Backends räumt dessen eigene TTL ab. Die eines Projekts bleiben, solange das Projekt besteht | Der letzten Nutzung |
| Apps | Eine [veröffentlichte Seite](artifacts.md), alle Versionen, Grants und der öffentliche Link; die Dateilöschung wird in derselben Transaktion eingereiht | Der letzten Veröffentlichung, damit ein Bericht, den ein Zeitplan neu veröffentlicht, nicht alt ist |
| Gedächtnis | Die Gedächtnisdateien eines Agenten | Dem letzten Schreiben, denn eine Notiz wird einmal geschrieben und monatelang gelesen |
| Hochgeladene Dokumente | Die Zeile, ihre Vektoren und die hochgeladene Datei | Dem Zeitpunkt des Hochladens |
| Audit | Einträge auf der Spur dieser Organisation | Dem Zeitpunkt des Eintrags |

**Ein Dokument, das noch eingelesen wird, ebenfalls nicht.** Ein Worker hält es,
und ihm Zeile und hochgeladenes Original unter einer Ingestion wegzunehmen, die
danach Vektoren schreibt, hinterlässt durchsuchbaren Inhalt, den kein späterer
Sweep benennen kann. Ausgemustert werden nur fertige und fehlgeschlagene Zeilen.

**Ein von einem Konnektor synchronisiertes Dokument wird nicht weggeräumt.**
Seine Lebensdauer gehört der Quelle, die es dort abgelegt hat: es hier zu löschen
entfernte eine Zeile, die der nächste `new_only`-Sync aus derselben unveränderten
Datei wieder anlegt — Embedding-Kosten für nichts. Weggeräumt wird, was jemand
hochgeladen hat und dessen Lebensdauer nichts anderes besitzt.

### Welche Zahl gewinnt { #which-number-wins }

Drei Schichten, aufgelöst in `app/core/retention.py` und sonst nirgends:

1. **Die Vorgabe des Deployments**, für eine Organisation, die nichts gesagt hat.
   Fehlt sie, heißt das für immer — eine Plattform, die beim Upgrade begänne, die
   Historie einer bestehenden Installation zu löschen, wäre eine, der beim
   nächsten Upgrade niemand mehr traute.
2. **Die eigene Frist der Organisation**, kürzer oder länger.
3. **Die Obergrenze des Deployments**: nichts dieser Klasse lebt hier länger als
   N Tage, und eine Organisation kann sie nicht anheben.

Beim Audit läuft es andersherum. Das Deployment setzt eine **Untergrenze** — wie
kurz ein Eintrag höchstens leben darf, sechs Jahre, bis eine Betreiberin das
ändert — und eine Organisation darf sie verlängern, nie verkürzen. **Audit wird
noch nicht weggeräumt**: die Frist wird aufgelöst und gemeldet und eine
Organisation an die Untergrenze gehalten, aber kein Eintrag gelöscht - die
Hash-Kette und ihr Append-only-Checkpoint stehen darauf, dass Einträge nirgendwo
hingehen, und ein bloßes Löschen lässt `audit-verify` die Ausmusterung als
Manipulation melden. Eine Kette auszumustern und die Unversehrtheit der übrigen
weiterhin beweisen zu können, ist ein Mechanismus, den es hier noch nicht gibt -
also gilt die Untergrenze, und der Sweep lässt das Audit in Ruhe.

Eine Obergrenze gilt für das Audit weiterhin, wo die beiden einander nicht
widersprechen. Wo doch, gewinnt die Untergrenze, und der Widerspruch wird
gemeldet. Eine Spur, die
eine Administratorin kürzen kann, ist keine Spur, also wird eine Frist unterhalb
der Untergrenze **abgelehnt** statt still auf sie angehoben: Einträge länger zu
behalten als die Zahl auf dem Bildschirm sagt, ist ein Fehler eigener Art.

Eine Untergrenze über einer Obergrenze ist ein Widerspruch, und er wird gemeldet
statt aufgelöst. Die Einstellungsseite nennt die Klasse; eine Administratorin
entscheidet, welche gilt. Eine der beiden zu wählen ließe ein Deployment
zurück, das sich anders verhält als seine eigene Einstellungsseite.

### Was eine Löschung überlebt { #what-survives-a-purge }

**Die Rechnung.** Die Ausgaben eines Monats sind eine Summe über `agent_runs`;
diese hart zu löschen würde den Monatswert einer Organisation mit dem
vorbeiziehenden Fenster auf null fallen lassen, und eine auf dieser Zahl
gemessene Obergrenze griffe für den Rest des Monats nicht mehr. Der Sweep liest,
was die ablaufenden Runs gekostet haben, bevor er sie löscht, und hält eine Summe
je Organisation und Monat in `purged_run_spend` — eine Zahl und einen Zähler,
ohne Agent, ohne Modell, ohne jemandes Namen. `app/services/spend.py` addiert sie
zur laufenden Summe, und das ist die einzige Stelle, an der beide sich treffen.

**Die Spur des Sweeps selbst.** Ein Eintrag je Organisation und Sweep, der die
Klasse und den Zähler nennt und sonst nichts: ein Audit-Eintrag, der zitierte, was
er gelöscht hat, hielte den Inhalt über die Aufbewahrung hinaus, die ihn entfernt
hat.

**Die letzte Nutzung jeder Ressource.** Bevor er die Runs und Unterhaltungen
einer Organisation löscht, kopiert der Durchlauf nach `resource_last_uses`, wann
jeder Agent, jeder Skill, jede Wissensbasis, jede MCP-Verbindung, jeder
Kanal-Bot, jede Routine und jede Beobachtung zuletzt genutzt wurde - dieselbe
Kopie, die ein täglicher Job für jede Organisation macht. Das Aufräumen zählt
„seit N Tagen ungenutzt“ davon, sodass eine kurz vor der Grenze genutzte
Ressource nicht ungenutzt wird, wenn die Runs gehen, die die Nutzung festhielten.
Schlägt die Kopie fehl, wird in diesem Durchlauf nichts dieser Organisation
gelöscht, und der Eintrag nennt `usage`.

### Wenn es fehlschlägt { #when-it-fails }

Pro Klasse, nicht pro Sweep. Ein ausgefallener Vector Store darf nicht
verhindern, dass Gespräche gelöscht werden; also wird jede Klasse versucht, ihr
Fehler protokolliert und im Audit-Eintrag benannt, und der Sweep geht weiter. Der
nächste Durchlauf versucht es erneut, denn eine Charge, die nichts entfernt hat,
kommt einfach wieder vorbei.

Gelöscht wird in Chargen von 500, bis zu vierzig Durchläufe je Klasse und Sweep.
Eine Organisation, die nach zwei Jahren auf neunzig Tage stellt, arbeitet ihren
Rückstand über mehrere Tage ab statt in einem Sweep, der eine Stunde lang eine
Sperre hält, mit allen anderen periodischen Flows dahinter in der Schlange.

Jede Klasse läuft in einem Savepoint: Ein SQL-Fehler nimmt ihre Änderungen und
Löschaufträge zurück, ohne spätere Klassen abzubrechen. Dauerhafte Jobs entfernen
Dateien erst nach dem Commit. Speicherfehler und Wiederholungen sind unter
Background jobs sichtbar. Ein Rollback der Löschung lässt die Dateien intakt.

### Was das nicht erreicht { #what-this-does-not-reach }

- **Backups.** Eine Löschung entfernt Zeilen und Dateien aus dem laufenden
  Deployment. Was Ihr Backup-Zeitplan hält, lassen Sie selbst ablaufen, und ein
  Restore bringt zurück, was der Snapshot enthielt.
- **Was Sie anderswohin geschickt haben.** Logs an einen externen Collector,
  Traces in einem gehosteten Observability-Projekt und alles, was ein
  Modellanbieter behält, richten sich nach den Einstellungen jener Dienste, nicht
  nach dieser.
- **Steuerung je Gedächtniseintrag**, das ist [#1594](https://github.com/vstorm-co/agenticos/issues/1594),
  und das Löschen einer Person quer durch eine Organisation, das ist
  [#1421](https://github.com/vstorm-co/agenticos/issues/1421). Diese Seite handelt
  vom Alter; jene handeln von einer Person.

## Aufräumen { #housekeeping }

Ein nächtlicher Durchlauf sucht, was niemand mehr nutzt, und schlägt vor, es zu
archivieren, und was lange archiviert ist, und schlägt vor, es zu löschen. Er
schlägt nur vor: Nichts wird archiviert oder gelöscht, bevor ein Mensch es tut.

Der Durchlauf startet, nachdem die tägliche Kopie der letzten Nutzung jeder
Ressource festgeschrieben ist, und rechnet mit den Daten, die diese Kopie
abdeckt. Jeder Vorschlag gilt daher zu einem genannten Datum. Ein Vorschlag,
der nicht mehr zutrifft, schließt sich beim nächsten Durchlauf. Bis dahin wird
ein Vorschlag zu einer Ressource, die inzwischen jemand archiviert hat, nicht
mehr angezeigt, es sei denn, er schlägt vor, die archivierte Ressource zu löschen.
Ebenso wenig ein Vorschlag dazu, wie oft eine Routine oder eine Beobachtung läuft oder
ob ihre Ergebnisse gelesen werden, sobald sie pausiert ist.

Manche Änderungen schließen einen Vorschlag stattdessen sofort, weil sie die
offenen Vorschläge der geänderten Ressource auf der Stelle neu beurteilen: das
Veröffentlichen, Zurücksetzen oder Hochstufen eines Agents, das Bearbeiten,
Pausieren oder Fortsetzen einer Routine, das Bearbeiten oder Löschen der
Synchronisationsquelle einer Wissensdatenbank und das Widerrufen eines
API-Schlüssels.

Ein neuer Zeitplan einer Routine schließt ihren Vorschlag, seltener zu laufen,
unabhängig von der Bewertung, weil die Läufe dahinter nach dem alten liefen; der
nächste Durchlauf öffnet ihn wieder, wenn der neue Zeitplan noch häufiger ist,
als ihre Ausgabe gelesen wird.

Das Ausschalten eines Kanal-Bots, das Pausieren einer Eval-Suite oder das Nennen
eines Modellprofils oder eines Vault-Schlüssels an irgendeiner Stelle blendet
den Vorschlag sofort aus, und der nächste Durchlauf schließt ihn. Eine Änderung
öffnet nie einen neuen Vorschlag; das wartet ebenfalls auf den nächsten
Durchlauf.

### Schwellen { #housekeeping-thresholds }

Sie werden unter **Organisationseinstellungen → Budget und Freigaben →
Aufräumen** gesetzt, mit `org:settings`. Wer den Tab sonst öffnet, sieht sie
schreibgeschützt. Jede Art hat ihre eigene Zahl von Tagen und lässt sich
abschalten. Sie liegen unter **Regeln anpassen**, zugeklappt, bis Sie es öffnen.

Ein Schalter **Aufräumen** im Kopf der Karte schaltet die ganze Funktion für die
Organisation ein oder aus; er ist an, bis ihn jemand ausschaltet. Ausgeschaltet
bewertet der nächtliche Durchlauf nichts, kein Vorschlag wird irgendwo gezeigt
(die Karte im Dashboard, die Banner und Abzeichen auf den Seiten, die
Nutzungskarte einer Ressource, die wöchentliche Zusammenfassung und der
Architect), nichts wird automatisch pausiert, und kein API-Schlüssel wird gewarnt
oder widerrufen. Angekündigte, noch nicht ausgeführte Pausen werden abgesagt.

Offene Vorschläge werden ausgeblendet statt geschlossen, mit ihren
Zurückstellungen und ihrem Verlauf, und kommen zurück, wenn der Schalter wieder
eingeschaltet wird; das stellt zugleich einen Durchlauf in die Warteschlange. Die
Karte im Dashboard sagt, dass Aufräumen aus ist, mit einem Link zur Einstellung
für alle, die sie ändern dürfen. Das Audit-Log hält jedes Umschalten fest.

| Art | Standard | Erlaubt |
|---|---|---|
| Agent ohne echte Runs | 60 Tage | 7–730 |
| Workflow ohne Ausführungen | 60 Tage | 7–730 |
| Routine, deren Ergebnisse niemand liest | 30 Tage | 7–730 |
| Pausierte Routine | 30 Tage | 7–730 |
| Wissensdatenbank, die niemand durchsucht | 60 Tage | 7–730 |
| Skill, den kein Agent lädt | 60 Tage | 7–730 |
| MCP-Verbindung ohne Aufrufe | 60 Tage | 7–730 |
| Kanal-Bot ohne Nachrichten | 60 Tage | 7–730 |
| Modell, das nichts genutzt hat | 30 Tage | 7–730 |
| Ungenutzter API-Schlüssel | 90 Tage | 7–730 |
| API-Schlüssel, seit der Erstellung nie genutzt | 30 Tage | 7–730 |
| Vault-Schlüssel, auf den seit dem Speichern nichts verweist | 30 Tage | 7–730 |
| Mitglied, das hier nicht mehr handelt | 30 Tage | 14–365 |
| Ein geprüftes Mitglied entfernen, das so lange inaktiv ist (standardmäßig aus) | 90 Tage | 30–730 |
| API-Schlüssel widerrufen, die so lange ungenutzt sind (standardmäßig aus) | 90 Tage | 30–365 |
| Archiviert, bevor das Löschen vorgeschlagen wird | 180 Tage | 90–1095 |

Die Mustertypen haben feste Parameter und lassen sich nur ein- oder ausschalten:

| Typ | Standard |
|---|---|
| Routine, die viel öfter läuft, als ihre Ergebnisse gelesen werden | Ein |
| Routine, die jedes Mal dieselbe Antwort gibt | Ein |
| Wissensdatenbank, die nach Zeitplan öfter synchronisiert als durchsucht wird | Ein |
| Wissensdatenbank, deren geplante Syncs nichts ändern | Ein |
| Geplante Eval-Suite, deren Runs nichts Geändertes prüfen | Ein |
| Selten genutzter Agent auf einem der teuersten Modelle | Ein |

Heute entstehen diese Vorschläge:

- **Löschen** einer archivierten Routine, Beobachtung, eines Workflows, Agents,
  einer Wissensdatenbank, eines Skills oder eines MCP-Servers der Organisation,
  sobald sie länger als die letzte Schwelle archiviert sind. Ein Agent wird nur
  vorgeschlagen, wenn er nie genutzt wurde; ein Agent mit Verlauf bleibt
  archiviert. Die Standard-Wissensdatenbank lässt sich nicht löschen und wird
  nie vorgeschlagen, ebenso wenig ein Skill, den ein aktiver Agent noch bindet,
  da das Löschen diesen Agent verändern würde. Dasselbe gilt für einen
  MCP-Server, den ein aktiver Agent bindet oder gegen den er testet, oder den
  eine aktive Routine, eine aktive Beobachtung oder ein veröffentlichter
  Workflow nutzt.
- **Löschen** eines Kanal-Bots, der länger als dieselbe letzte Schwelle
  ausgeschaltet ist. Ein Bot hat keinen archivierten Zustand, daher lautet der
  Vorschlag „Seit N Tagen pausiert“ und zählt ab dem letzten Ausschalten.
  Das Löschen entfernt den Bot, seine Chats und seine Agent-Bindung; seine
  Unterhaltungen bleiben, solange die Aufbewahrung sie hält, und das Audit-Log
  behält seine Einträge.
- **Löschen** eines Agent-Entwurfs, der nie veröffentlicht und nie genutzt
  wurde, sobald er älter als die Schwelle für Agents ist. **Löschen** bekommt
  nur, wer den Entwurf angelegt hat; jeder andere, der ihn bearbeiten darf,
  bekommt **Archivieren**.
- **Archivieren** eines veröffentlichten Agents, den niemand während der
  Schwelle für Agents ausgeführt hat, frühestens ab seiner ersten
  Veröffentlichung gezählt. Nur ein echter Run zählt: ein Test im Builder, ein
  Eval, ein Improve-Run, ein Folgevorschlag oder eine proaktive Prüfung nicht,
  ein delegierter Run und der Run einer Routine oder Beobachtung schon.
  System-Agents, der AI Architect und ein Agent, der zu einem Workflow-Schritt
  gehört, werden nie vorgeschlagen. Der Betrag ist, was das Evaluieren des Agents in den letzten
  30 Tagen gekostet hat; sein Archivieren stoppt das. Seine Routinen werden
  nicht eigens vorgeschlagen, solange er es ist, denn sein Archivieren
  archiviert sie.
- Ein Agent, der angelegt wurde, bevor dieses Deployment Nutzungen aufzeichnete,
  wird nie zum Löschen vorgeschlagen, weder archiviert noch als Entwurf: Ob er
  genutzt wurde, ist nicht bekannt.
- **Archivieren** eines veröffentlichten Workflows, den innerhalb der
  Workflow-Schwelle nichts gestartet hat, frühestens ab seiner ersten
  Veröffentlichung oder der letzten Änderung seiner Laufaufbewahrung gezählt,
  je nachdem, was später war. Ein Testlauf aus dem Editor zählt nicht; ein
  fehlgeschlagener Lauf zählt, ebenso ein Lauf, den die Aufbewahrung entfernt,
  dessen Kosten sie aber behalten hat. Ein Workflow, dessen Aufbewahrung
  innerhalb der Schwelle einen Lauf entfernt haben kann, wird nicht bewertet, da
  sie von einem kostenlosen Lauf keine Spur behält. Es gibt keinen Betrag: Ein
  Workflow, der nicht lief, hat nichts ausgegeben. Sein Archivieren pausiert
  seine Trigger.
- **Löschen** eines Workflow-Entwurfs, der nie veröffentlicht wurde und nie lief,
  auch nicht als Test, sobald er älter als die Workflow-Schwelle ist. Ein
  Entwurf, dessen Einstellungen der Aufbewahrung das Entfernen von Läufen
  erlauben oder dessen Laufaufbewahrung sich innerhalb der Schwelle geändert
  hat, wird nicht vorgeschlagen.
- **Pausieren oder archivieren** einer laufenden Routine oder Beobachtung,
  deren Ergebnisse niemand innerhalb der Routinen-Schwelle gelesen hat.
- **Archivieren** einer Routine oder Beobachtung, die länger als ihre Schwelle
  pausiert ist.
- **Seltener ausführen** einer geplanten Routine, die in 30 Tagen mindestens
  8-mal ausgelöst hat, wobei mindestens 75 % dieser Läufe nach dem letzten
  Lesen ihrer Ergebnisse endeten, und deren Ergebnisse in 60 Tagen mindestens
  einmal gelesen wurden. Der vorgeschlagene Takt ist der längste, den der
  Zeitplan-Editor anbietet (1, 3, 7, 14 oder 30 Tage), der nicht länger ist als
  der Abstand zwischen den Lesevorgängen. Gezählt wird über die Tage seit dem
  Anlegen der Routine oder seit Beginn der Aufzeichnung der Lesevorgänge,
  höchstens 60; eine Routine mit weniger als 30 solchen Tagen wird nicht
  bewertet. **Nur von Hand ausführen** pausiert sie stattdessen.
- **Seltener ausführen oder in eine Beobachtung umwandeln**, wenn die letzten 5
  abgeschlossenen Läufe einer Routine dieselbe Antwort gaben.
- **Geplante Syncs pausieren oder archivieren** bei einer Wissensdatenbank mit
  einer aktiven, geplanten Sync-Quelle, die innerhalb der Schwelle für
  Wissensdatenbanken niemand durchsucht hat. Solange ein Agent, der die
  Datenbank nutzt, selbst zur Prüfung vorgeschlagen ist, warten ihre Vorschläge
  hinter ihm: Entscheide zuerst über den Agent. Eine Datenbank, die nur genutzte
  Agents verwenden, wird für sich vorgeschlagen, und ihr Archivieren lässt deren
  Bindung bestehen, während sie die Datenbank überspringen. Die
  Standard-Wissensdatenbank wird nie zum Archivieren vorgeschlagen.
- **Seltener synchronisieren**, wenn eine Quelle, die öfter als täglich
  synchronisiert, in 30 Tagen mehr geplante Syncs lief, als es Tage gab, an
  denen die Datenbank durchsucht wurde. Vorgeschlagen wird täglich, oder
  wöchentlich, wenn die Datenbank an 4 Tagen oder weniger durchsucht wurde. Eine
  Datenbank, die vor weniger als 30 Tagen angelegt wurde oder seit Beginn der
  Aufzeichnung von Suchen beobachtet wird, wird nicht bewertet.
- **Archivieren** eines Skills, den während der Skill-Schwelle kein Run geladen
  hat. Ein Run lädt einen Skill, wenn er seinen Inhalt oder eine seiner Dateien
  liest, und es zählen dieselben Runs wie bei einem Agent. Ein Skill, der an
  einen Agent gebunden ist, der innerhalb der Schwelle lief, wird nie
  vorgeschlagen, da der Agent ihn beim nächsten Run laden kann; anders als bei
  einer Wissensdatenbank, deren geplante Syncs Geld kosten, egal wer sie nutzt.
  Solange ein Agent, der den Skill bindet, selbst vorgeschlagen ist, wartet der
  Skill hinter ihm.
- **Archivieren** eines Skill-Forks, der älter als 30 Tage ist, in dem in den
  letzten 30 Tagen kein Run bedient wurde und den kein Agent liest, weder in
  einer bedienten Version noch in seinem Entwurf. Er folgt dem Schalter der
  Skill-Schwelle und behält seine eigenen festen 30 Tage. Ein Fork wartet,
  solange sein Skill vorgeschlagen ist, und wird nie zum Löschen vorgeschlagen.
  Ein Fork ohne eigene Version wird nie vorgeschlagen: Er bedient seine Basis,
  und ein Run hält nur die Version fest, die ihm bedient wurde. Die Fork-Liste
  des Skills bietet genau die Forks an, die diese Regel vorschlägt.
- **Archivieren** eines MCP-Servers der Organisation, dessen Tools kein Agent
  während der Schwelle für MCP-Verbindungen aufgerufen hat. Nur ein Tool-Aufruf
  in einem Run, der für einen Agent zählt, zählt. Ein Server, der an einen
  Agent gebunden ist, der innerhalb der Schwelle lief, auch an einen Agent,
  dessen Umgebung ihn als Testsystem nutzt, wird nie vorgeschlagen, ebenso wenig
  einer, den eine aktive Routine, eine aktive Beobachtung oder der Schritt
  **MCP call** eines veröffentlichten Workflows nutzt: Diese Nutzungen rufen
  keine Tools auf. Solange ein Agent, der den Server bindet, selbst
  vorgeschlagen ist, wartet der Server hinter ihm. Einen Betrag gibt es nicht;
  der Vorschlag sagt, wie oft die Prüfung den Server höchstens erreicht und wie viele
  Ausfallalarme er in 30 Tagen auslöste, was das Archivieren beendet. Die
  Postfachkonten, die Routinen und Beobachtungen lesen, werden nicht
  vorgeschlagen.
- **Archivieren** einer eigenen MCP-Verbindung eines Mitglieds, die ihr
  Eigentümer während der Schwelle für MCP-Verbindungen nicht aufgerufen hat;
  den Vorschlag sieht nur er. Ein Aufruf in jeder Organisation zählt, ab dem
  Zeitpunkt, seit dem Aufrufe eigener Verbindungen von Mitgliedern erfasst
  werden: Das Upgrade, das sie erfasst, startet die Zählung, sodass keine eigene
  Verbindung vorgeschlagen wird, bevor danach die Schwelle verstrichen ist. Eine
  Verbindung, die eine aktive Routine oder Beobachtung in irgendeiner
  Organisation liest, wird nie vorgeschlagen, ebenso wenig eine, deren Dienst
  ein Agent an das eigene Konto jedes Mitglieds bindet, wenn ihr Eigentümer
  diesen Agent innerhalb der Schwelle ausgeführt hat. Eine Organisation stellt
  den Vorschlag: die, in der der Eigentümer sie zuletzt aufgerufen hat, solange
  er ihr noch angehört; sonst die Standardorganisation des Deployments, wenn er
  ihr angehört, dann seine eigene persönliche Organisation, dann die, der er
  zuerst beigetreten ist. Ist sie länger als die letzte Schwelle archiviert,
  schlägt dieselbe Organisation vor, sie zu löschen, ebenfalls nur dem
  Eigentümer. Einen Betrag gibt es nicht.
- **Pausieren** eines eingeschalteten Kanal-Bots, dem während der Schwelle
  für Kanal-Bots niemand geschrieben hat. Eine Nachricht in irgendeinem seiner
  Chats zählt, und ein Bot, dem nie jemand schrieb, zählt ab seiner Anlage.
  Solange der Agent, als der der Bot antwortet, selbst vorgeschlagen ist, wartet
  der Bot hinter ihm; das Archivieren des Agents löst die Bindung, und danach
  wird der Bot für sich beurteilt. Einen Betrag gibt es nicht.
- **Seltener synchronisieren**, wenn eine Quelle in 30 Tagen mindestens 10
  geplante Syncs lief und mindestens 90 % davon ohne Fehler endeten, ohne eine
  Datei aufzunehmen, zu aktualisieren, zu entfernen oder daran zu scheitern.
  Vorgeschlagen wird der Zeitplan aus dem Sync-Formular (stündlich, alle 6
  Stunden, täglich oder wöchentlich), der am nächsten über dem Median des
  Abstands zwischen den Syncs liegt, die etwas geändert haben, oder wöchentlich
  bei weniger als zwei solchen. Er wird nur vorgeschlagen, wenn er länger als
  der aktuelle Zeitplan ist.
- **Nur bei Änderung ausführen** für eine Eval-Suite mit Zeitplan, die in 30
  Tagen mindestens 4 geplante Runs hatte, von denen mindestens 75 % auf keine
  Änderung an der geprüften Version oder an dem folgten, was diese Version
  liest. Der Vorschlag lautet „N Runs, M nach einer Änderung“. Die Aktion
  beendet den Zeitplan und lässt die Suite stattdessen laufen, wenn sich die
  geprüfte Version (eine Veröffentlichung, der ihre Umgebung folgt, oder eine
  Promotion) oder eine Abhängigkeit ändert; **Pausieren** wird ebenfalls
  angeboten. Der Betrag ist,
  was die Runs ohne vorherige Änderung gekostet haben. Ein geplanter Run zählt
  nur, wenn die Suite schon vorher lief. Solange der Agent der Suite selbst zur
  Prüfung vorgeschlagen ist, wartet die Suite hinter ihm. Siehe
  [Wann eine Suite läuft](evals.md#when-a-suite-runs).
- **Löschen** eines Modellprofils, das nichts genutzt hat, sobald es älter als
  die Schwelle für Modelle ist. Nichts darf es nennen: kein Entwurf und keine
  Version eines Agents, alte Versionen archivierter Agents eingeschlossen, kein
  Workflow, keine Routine, Wissensdatenbank, kein Dataset, keine Eval-Suite und
  kein Eval-Run, kein Improve-Run, kein Systemagent, keine Einstellung der
  Organisation und keine Fallback-Liste eines anderen Modells. Kein Run darf seit seiner Erstellung sein Label tragen, und es
  darf nie umbenannt worden sein, denn alte Runs tragen das alte Label. Es gibt
  keinen Betrag: Ein Modell, das nichts genutzt hat, hat nichts gekostet.
- **Archivierte Ressourcen entfernen**, die ein laufender Agent noch bindet:
  einen archivierten Skill, eine Wissensdatenbank oder einen MCP-Server der
  Organisation, den sein Entwurf oder eine ausgelieferte Version nennt. Seine
  Runs überspringen sie, und nichts Gebundenes wird zum Löschen vorgeschlagen.
  Ein Vorschlag je Agent nennt jede Bindung, und auf der Seite **Agents** bietet
  **Prüfen** für jede **Aus dem Agent entfernen** an, das sie aus dem Entwurf
  nimmt, auch aus seinen eingebetteten Spezialisten; wirksam wird es mit dem
  Veröffentlichen. Er folgt dem Schalter der Agent-Schwelle und hat keinen Betrag.
- **Modell prüfen** bei einem veröffentlichten Agent, der vor mindestens 30
  Tagen zuerst veröffentlicht wurde und in den letzten 30 Tagen 1 bis 20 echte
  Runs auf seinem eigenen Modell hatte, wenn der Ausgabepreis dieses Modells im
  teuersten Viertel der bepreisten Chat-Modelle der Organisation mit Schlüssel
  liegt. Der Vorschlag nennt ein günstigeres Modell, das die Organisation
  ausführen kann, und was die Tokens dieser Runs über die 30 Tage auf jedem
  kosten, beide Beträge gerundet, wie die Konsole sie zeigt. Er sucht zuerst unter den anderen Modellen der Organisation vom
  Anbieter des Agents, dann unter den aktuellen Modellen dieses Anbieters, die
  noch niemand hinzugefügt hat und die mit dem Schlüssel des Agents liefen, und
  zuletzt unter den Modellen eines anderen Anbieters, für den die Organisation
  einen Schlüssel hat. Aus der ersten dieser Gruppen mit einem günstigeren
  Modell nimmt er das teuerste, das noch günstiger ist: den kleinsten Schritt
  nach unten. Der Betrag ist der Unterschied der beiden gezeigten Summen. Liegen
  die erfassten Ausgaben des Agents in diesen Tagen um ein Zehntel oder mehr
  über dem, was die Regel gezählt hat, wegen Test-Runs oder Runs auf anderen
  Modellen, sagt der Vorschlag das: die Nutzungskarte des Agents zählt sie mit.
  Er steht in zwei Zeilen, was der Agent ausgibt und was ein Wechsel sparen
  könnte; Anzahl der Runs, beide Summen und dieser Rest liegen hinter seinem
  **?**-Knopf. Im Model-Panel des
  Agents bietet **Prüfen** **In einem Eval vergleichen**, das die
  veröffentlichte Version auf beiden Modellen nebeneinander ausführt, und
  **Zu … wechseln**, das das Modell in den Entwurf setzt; nichts ändert sich,
  bis Sie veröffentlichen. Ein Modell, das noch niemand hinzugefügt hat, fügt
  zuerst jemand, der Verbindungen verwaltet, mit dem Schlüssel des Agents hinzu.
  Ein Run speichert seine Tokens als eine Summe, deshalb bleibt ein Agent außen
  vor, dessen Version noch ein anderes Modell nennt, für einen Reviewer, einen
  Spezialisten oder eine Capability.

Über den Tabs eines Agents stehen die archivierten Elemente, die er noch
bindet, der Vorschlag zum teuren Modell und die Karte Nutzung mit seinem
anderen Vorschlag in einer Reihe, je eine Zeile und eine Spalte pro Karte, die
zutrifft, auf einem schmalen Bildschirm untereinander: wie viele archivierte
Elemente er nutzt, was er ausgibt und sparen könnte, und wann er zuletzt lief
und was er in 30 Tagen gekostet hat. **Details** öffnet die vollständigen
Karten mit **Wiederherstellen**, **Lösen**, **Prüfen** und den Zahlen hinter
**?**; die Seite merkt sich für jeden Agent, ob sie offen sind, und sie
beginnen geschlossen.

Die übrigen Schwellen sind für die Vorschläge hinterlegt, die sie lesen. Wie
ein Vorschlag auf der Seite Routinen erscheint, beschreibt
[Aufräumen bei Routinen](triggers.md#housekeeping).

Auf der Seite **Wissen**
zeigt **Zu prüfen** die Datenbanken mit einem Vorschlag, und die Seite jeder
Datenbank zeigt ihre Nutzung und die vorgeschlagene Aktion. Auf der Seite
**Skills** zeigt **Zu prüfen** die Skills und Forks mit einem Vorschlag. Die
Seite eines Skills zeigt über ihren Tabs seine Nutzung: wann ein Run ihn zuletzt
geladen hat, mit dem Vorschlag zum Skill oder sonst zu einem seiner Forks, und
dem Menü **Prüfen**. In jeder Liste
ist **Zu prüfen** die letzte Option der Ansichtsauswahl neben der Suche und nennt,
wie viele dort warten, gezählt wie im Banner.

Der Banner jeder Liste hat außerdem **Alle Vorschläge**, das
die [Seite Aufräumen](#housekeeping-page) öffnet.

Auf der Seite
**MCP-Server** zeigt **Zu prüfen** die Server der Organisation mit einem
Vorschlag denen, die sie verwalten, und die eigenen Verbindungen eines
Mitglieds, jeweils auf der Karte ihres Servers, diesem Mitglied, unabhängig von seiner Rolle.
Der Verbindungsdialog eines Servers sagt, wann jedes Konto zuletzt aufgerufen
wurde, mit dem Vorschlag zum Konto und seinem Menü **Prüfen**, und markiert das
eigene Konto des Lesers, das einen Vorschlag hat. Auf der Seite **Kanäle** grenzt
**Zu prüfen** die Bot-Liste auf die Bots mit einem Vorschlag ein, und die
Einstellungen eines Bots sagen, wann er zuletzt eine Nachricht bekam und in wie
vielen Chats in 30 Tagen, mit seinem Vorschlag und dem Menü **Prüfen**.

Die Modelle, die nichts genutzt hat, stehen im Reiter **KI und Dienste** der
Organisation, im Banner, der sie zählt, mit **Löschen…** hinter dem
Namen des Modells. Dieser Banner hat weder **Prüfen** noch Schließen, denn die
Zeilen sind die Prüfung.

Ein Mitglied, das Modelle mit `connections:manage` verwaltet,
aber keine Einstellungen der Organisation, etwa ein Builder, sieht in diesem
Reiter nur die Modelle. Banner und **Zu prüfen** der Seite **Agents** zählen nur
Agents. Derselbe Vorschlag markiert das Modell im Model-Panel eines Agents. Ein Agent auf
einem teuren Modell ist dort ebenfalls markiert, mit **Modelleinstellungen
öffnen** statt **Archivieren**; sein Model-Panel zeigt, was er ausgibt und
sparen könnte, und beide Summen hinter **?**.

Auf der Seite **Workflows** zeigt **Zu prüfen** die Workflows mit einem
Vorschlag, und das Löschen eines davon über sein Menü **Prüfen** bittet um
Bestätigung. Die **Einstellungen** eines Workflows sagen, wann er zuletzt lief,
wie viele Läufe er in 30 Tagen hatte, was den letzten gestartet hat und welche
Agents und Tabellen seine veröffentlichte Version nutzt; genannt werden nur
die, die du sehen darfst.

Auf der Seite **Eval-Runs** öffnen **Prüfen** im Banner und **Zu prüfen**
**Suites zum Prüfen**, eine eigene Seite unter `/evals/suites`, sodass die Seite
der Runs weiter Runs zeigt. Sie listet die Suites mit einem Vorschlag, jede mit
einem Link auf den Evals-Tab ihres Agents; dort trägt die Zeile der Suite den
Vorschlag, und ihre Ergebnisse sagen, wie viele ihrer geplanten Runs in 30 Tagen
auf eine Änderung folgten, mit dem Vorschlag und seinem Menü **Prüfen**.

Die Ergebnisse einer Routine gelten als gelesen, wenn jemand eine Unterhaltung
öffnet, die sie enthält. Jeder tägliche Durchlauf hält jeden Tag mit einem
Lesen seit dem vorigen fest, höchstens einen pro Routine und Tag, und bewahrt
sie 90 Tage auf.
Um Antworten zu vergleichen, speichert jeder abgeschlossene Lauf einen
sha256-Hash seiner Schlussantwort, mit zusammengefassten Leerzeichen. Die
Antwort selbst wird nicht kopiert, und aus dem Hash lässt sie sich nicht
zurückgewinnen.

Eine Wissensdatenbank gilt als durchsucht, wenn der Run eines Agents sie
durchsucht, wenn jemand sie über `POST /api/v1/rag/search` durchsucht (die Suche
auf der Seite Wissen nutzt es auch) und wenn der Wissenssuche-Schritt eines
Workflows es tut. Suchtage werden wie Lesetage festgehalten, und eine Suche über
diesen Endpunkt oder den Schritt eines Workflows hält ihren Tag sofort fest.

Die Schätzung für
eine Wissensdatenbank stammt aus den Embedding-Kosten, die in den letzten 30
Tagen mit ihren Syncs verknüpft sind: was eine nicht durchsuchte Datenbank
ausgegeben hat, oder der Anteil davon, den ein seltenerer Zeitplan spart. Eine
Datenbank, deren Syncs keine verknüpften Kosten haben, zeigt keinen Betrag.

### API-Schlüssel und Vault-Schlüssel { #housekeeping-keys }

**Widerrufen** eines API-Schlüssels, den niemand während der Schwelle
*Ungenutzter API-Schlüssel* verwendet hat, oder eines Schlüssels, der seit der
Erstellung während der Schwelle *nie genutzt* unbenutzt blieb. Vorgeschlagen
werden nur Schlüssel, die Personen ausgestellt haben: die eigenen Schlüssel der
Plattform, OAuth-Zugriffstoken einer App und bereits widerrufene oder
abgelaufene Schlüssel nie. Ein Schlüssel ist persönlich, daher geht der
Vorschlag nur an die Person, die ihn ausgestellt hat, und **API-Schlüssel → Zu
prüfen** listet ihre Schlüssel. Dort zu widerrufen ist derselbe Widerruf wie
überall sonst. Wie auf der Seite der API-Schlüssel handelt nur eine angemeldete
Sitzung darauf: Ein API-Schlüssel sieht oder behält nie einen anderen
Schlüssel. Ein Schlüssel, mit dem wartende oder laufende Arbeit handelt, wird
nicht vorgeschlagen, bis diese Arbeit endet.

**Löschen** eines Vault-Schlüssels, auf den nichts verweist, sobald er
länger als seine Schwelle (standardmäßig 30 Tage) gespeichert ist. Die
Verwendung eines Schlüssels wird nirgends
aufgezeichnet, daher zählen nur Verweise: Ein Schlüssel, den eine Agent-Spec,
eine veröffentlichte Version, ein Workflow, eine Verbindung, ein Modellprofil,
eine Wissensdatenbank oder die Einstellungen der Organisation nennen, wird nie
vorgeschlagen, ebenso wenig einer, den ein Run, ein Sprachanruf oder ein
ML-Dienstaufruf je verwendet hat. Ein Vorschlag entfällt, sobald etwas auf
seinen Schlüssel verweist, ohne auf den nächsten nächtlichen Lauf zu warten.

Arten, die nach Art, URL oder Name gefunden
werden (Zugangsdaten von OAuth-Apps, MCP-OAuth-Clients, das Token der lokalen
Sandbox), werden nie vorgeschlagen. Solange die Organisation eine
Ereignisquelle hat, auch die Arten `api_key` und Webhook-Zugangsdaten nicht,
weil die versiegelte Konfiguration einer Quelle einen solchen Schlüssel nennen
kann. **Vault → Zu prüfen** listet sie für alle, die sie bearbeiten dürfen;
der Vorschlag zu einem privaten Schlüssel geht nur an dessen Eigentümer.
**Löschen** fragt nach dem Namen des Schlüssels.

Eine Organisation kann ungenutzte Schlüssel auch widerrufen lassen. Die Regel
ist standardmäßig aus; schalte sie unter **Organisationseinstellungen →
Sicherheit → Ungenutzte API-Schlüssel** ein, mit `org:settings`, und wähle 30
bis 365 Tage. Eine Woche bevor ein Schlüssel dieses Alter erreicht, erhält
die ausstellende Person die Benachrichtigung **Ungenutzte API-Schlüssel**, und
der Schlüssel wird erst widerrufen, wenn diese Warnung eine Woche alt ist, auch
wenn er beim Einschalten der Regel schon über der Grenze lag.

Ab der Warnung
steht der Schlüssel unabhängig von den Schwellen der Vorschläge in
**API-Schlüssel → Zu prüfen**, sodass die ausstellende Person ihn behalten oder
sofort widerrufen kann. Die Benachrichtigung nennt, wie lange der Schlüssel
ungenutzt ist, und das Datum des Widerrufs; dasselbe Datum zeigen das Menü
**Prüfen** des Schlüssels und sein Badge. Ein widerrufener Schlüssel kann
nicht wiederhergestellt werden, und **Später erinnern** hält den Widerruf nicht
auf. Wer `api_keys:manage` hat, sieht dasselbe Datum in der Zeile des Schlüssels
auf der Seite der API-Schlüssel und kann ihn dort behalten; der Vorschlag selbst
bleibt der Person, die ihn ausgestellt hat.

Eine Nutzung nach
der Warnung, **Behalten** für den Schlüssel, das Abschalten der Regel oder eine
längere Grenze, die den Widerruf mehr als eine Woche hinausschiebt, zieht die
Warnung zurück, und eine spätere beginnt die Woche von vorn. Wer den Schlüssel
ausgestellt hat, erfährt dann, dass der Widerruf nicht kommt und warum, und die
Warnung wird als erledigt markiert, wie nach einem Widerruf. Ein Schlüssel, mit
dem wartende oder laufende Arbeit handelt, bleibt unberührt, bis diese Arbeit
endet. Der
Widerruf wird als `api_key.revoked` ohne Akteur aufgezeichnet, mit dem Namen
der Regel und den Tagen in den Details; eine Änderung der Regel zeichnet ihre
Werte in `housekeeping.settings_updated` auf.

### Mitglieder, die nicht mehr handeln { #housekeeping-members }

**Prüfen** schlägt ein Mitglied vor, das in der Organisation über die Schwelle
*Mitglied, das hier nicht mehr handelt* hinaus nichts getan hat. Gezählt wird ab
seiner letzten Handlung oder, wenn keine erfasst ist, ab seinem Beitritt. Wer
später beigetreten ist, wird also noch nicht beurteilt. Eine Handlung ist eine
angemeldete Anfrage in der Organisation, ein Aufruf mit einem seiner
API-Schlüssel oder eine Nachricht von ihm über einen Kanal-Bot. Sie wird höchstens
einmal pro Stunde erfasst. Eine Routine, die in seinem Namen läuft, zählt nicht.

Der Vorschlag geht an alle mit `members:manage`, nie an das Mitglied selbst, und
jede dieser Personen wird einmal benachrichtigt, wenn er sich öffnet. Er steht
unter **Personen** auf der Aufräumseite, und der Tab **Mitglieder** markiert das
Mitglied mit einem Link darauf.

Die Karte des Mitglieds listet auf, was ihm gehört: Agents, Routinen, Workflows,
Wissensdatenbanken der Organisation, Skills, MCP-Server der Organisation und die
API-Schlüssel, die es ausgestellt hat. Bei jedem Element steht, was das
Stilllegen tut: archivieren, eine laufende Routine pausieren oder einen
Schlüssel widerrufen. Ein Element, das innerhalb der Schwelle jemand anderes
genutzt hat oder das der Agent eines anderen Besitzers bindet, ist markiert und
anfangs nicht ausgewählt. Übergib es zuerst jemand anderem oder teile es. Beobachtungen und persönliche Wissensdatenbanken werden
gezählt, aber nicht aufgelistet, weil nur ihr Besitzer sie stoppen kann.
Kanal-Bots und Eval-Suites haben keinen einzelnen Besitzer und stehen nicht in
der Liste.

**Stilllegen** führt die gewählten Schritte nacheinander aus, mit denselben
Prüfungen wie die eigene Seite jedes Elements. Ein abgelehntes Element wird mit
dem Grund genannt, die übrigen werden trotzdem ausgeführt. Agents kommen zuletzt,
weil das Archivieren eines Agents seine Routinen archiviert, und kommen als
erste zurück. **Rückgängig** holt alles außer einem widerrufenen Schlüssel
zurück. Eine Routine, die wieder läuft, kann noch angehalten bleiben, bis ihre
Quellen geprüft sind. Der Verlauf hält das Stilllegen einmal fest, neben dem
eigenen Eintrag jedes Elements.

**Übertragen an…** übergibt die gewählten Agents, Routinen, Workflows,
Wissensdatenbanken und Skills an ein Mitglied, wie es
[den Eigentümer ändern](permissions.md#changing-the-owner) tut, nur dass das
geprüfte Mitglied keinen Zugriff behält. Weder es noch jemand anderes jenseits der
Schwelle wird als neuer Eigentümer angeboten, und der Server lehnt beide ab.
Schlüssel und MCP-Server können nicht übertragen werden und bleiben, wie sie sind.
**Rückgängig** gibt die Elemente zurück, wenn der Prüfende die Elemente anderer
übergeben darf.

**Aus der Organisation entfernen** wird in der Prüfung angeboten, sobald das
Mitglied auch die Schwelle *Ein geprüftes Mitglied entfernen, das so lange
inaktiv ist* erreicht hat. Sie ist standardmäßig aus und darf nicht kürzer sein
als die Schwelle der Prüfung selbst. Angeboten wird es nur einer angemeldeten
Person mit `members:manage`, deren Rolle die des Mitglieds übertrifft, und nie
für einen Owner oder ein Mitglied, das das Verzeichnis oder Discord verwaltet,
weil die nächste Anmeldung oder Synchronisierung es wieder hinzufügen würde. Es
geschieht nie von selbst.

Die Bestätigung zählt auf, was das Entfernen beendet: Das Mitglied verlässt
seine Gruppen, seine verbundenen Apps und Kontoverbindungen werden getrennt,
seine API-Schlüssel widerrufen, seine persönlichen Coding-Workspaces und
-Konten gelöscht, die von ihm angelegten Routinen stoppen und warten auf
Prüfung, sein Telefonkontakt und seine Abo-Anmeldungen hier werden gelöscht,
und Bearbeiter seiner Seiten können sie nicht mehr neu veröffentlichen. Was ihm
gehört, bleibt seins, und nichts wird neu zugewiesen; was niemand braucht,
zuerst herunterfahren. Das Entfernen lässt sich nicht rückgängig machen: Eine
neue Einladung stellt nichts davon wieder her.

Das Entfernen durchläuft die Prüfungen des Tabs **Mitglieder**, sodass der
letzte Owner und ein Mitglied, das die aufrufende Person nicht übertrifft, auch
dort abgelehnt werden. Es wird abgelehnt, wenn das Mitglied seit dem Öffnen der
Prüfung wieder hier gehandelt hat. Der Verlauf hält es bei der Prüfung fest,
und die Prüfung wird geschlossen.

### Wer einen Vorschlag sieht { #housekeeping-visibility }

Einen Vorschlag sieht, wer mit seiner Ressource etwas tun darf: `agents:edit`
oder eine Bearbeitungsfreigabe für einen Agent, `workflows:edit` oder eine
Bearbeitungsfreigabe für einen Workflow, der Eigentümer für eine Beobachtung,
und für eine Routine ihr Ersteller mit `agents:run` oder jeder mit
`agents:edit` für ihren Agent. Für eine Wissensdatenbank ist es, wer in sie
schreiben darf: `collections:edit` oder eine Bearbeitungsfreigabe für eine
Datenbank der Organisation, und der Eigentümer für eine persönliche. Für einen
Skill oder einen seiner Forks ist es, wer den Skill bearbeiten darf:
`skills:edit` oder eine Bearbeitungsfreigabe.

Für einen MCP-Server der
Organisation ist es, wer `mcp:manage` hat und diesen Server verwalten darf, wie
es die Seite MCP-Server erlaubt. Für eine eigene MCP-Verbindung eines Mitglieds
ist es nur dieses Mitglied, selbst angemeldet: kein API-Schlüssel, kein
Administrator, der als es handelt, und niemand sonst in irgendeiner
Organisation, unabhängig von der Rolle.

Für einen Kanal-Bot ist es, wer `channels:manage` hat. Für ein Modellprofil ist es, wer `connections:manage`
hat. Für ein Mitglied ist es, wer `members:manage` hat, außer dem Mitglied selbst. Für eine Eval-Suite ist es, wer die Suite ändern darf:
eine selbst angemeldete Person, kein API-Schlüssel und kein Administrator, der
in ihrem Namen handelt, mit `runs:view` sowie `agents:edit` und `agents:run`
für ihren Agent. Wer auf den Vorschlag reagiert, speichert die Suite und wird
damit ihr Eigentümer.

Geschätzte Beträge sehen nur Mitglieder mit `runs:view` oder
`budgets:manage`; die anderen sehen den Vorschlag ohne sie.
Ein API-Key erreicht den Vorschlag zu einer Beobachtung nur, wenn er sowohl für
`agents:run` als auch für `personal:consent` ausgestellt wurde, wie es die
Seiten der Beobachtungen verlangen.

### Behalten oder später erinnern { #housekeeping-keep }

**Behalten** hält für die ganze Organisation fest, dass eine Ressource gebraucht
wird: einen Grund (saisonal, außerhalb der Plattform genutzt oder anderer), nach
dem der Dialog fragt, statt selbst einen zu wählen, eine optionale Notiz und wie lange es gilt - 3 Monate, 6 Monate oder bis zum
Widerruf. Es schließt die offenen Vorschläge der Ressource, und nach Ablauf
schlägt der nächste Durchlauf sie nur dann erneut vor, wenn der Vorschlag noch
zutrifft. Widerrufen kann es jeder, der mit der Ressource etwas tun darf, sein
Autor nur, solange er das noch darf, mit **Nicht mehr behalten** oder dem
**Rückgängig** der Meldung, die es bestätigt hat. Der Widerruf gibt sofort zurück, was das Behalten geschlossen hat:
Die Vorschläge öffnen sich mit ihren ursprünglichen Daten wieder, sofern sie noch
zutreffen, und eine geplante Pause kehrt mit ihrem Tag und ihrer Warnung zurück,
solange dieser Tag noch bevorsteht und die Einstellungen das Pausieren noch erlauben. Wäre das
der Fall, fragt **Nicht mehr behalten** zuerst nach einer Bestätigung und nennt den
Tag, an dem die Pause zurückkehrt, und der Verlauf führt die Pause wieder als
geplant (`housekeeping.pause_replanned`). Das Audit-Log zeichnet `housekeeping.keep_recorded` und
`housekeeping.keep_revoked` ohne die Notiz auf, die personenbezogen ist und
geleert wird, wenn ihr Autor gelöscht wird.

**Später erinnern** blendet einen Vorschlag für die Person aus, die geklickt
hat, für eine Woche oder einen Monat. Für alle anderen ändert sich nichts. Die
Meldung, die **Behalten…**, **Später erinnern** oder **Nie** bestätigt, bietet
**Rückgängig**.

Die Option **Nie** blendet für diese Person jeden Vorschlag zu der Ressource
dauerhaft aus, gleich welche Regel ihn erhebt und wie oft der nächtliche Lauf
ihn erneut erhebt. Die Ressource verschwindet aus ihrem Dashboard-Widget, den
Bannern, den Zählern, dem Wochentrend und dem Digest sowie aus den Vorschlägen,
die der Architect ihr auflistet. Die Karte Nutzung der Ressource sagt ihr, dass
sie das gewählt hat, mit **Rückgängig**, um wieder erinnert zu werden. Für alle
anderen ändert sich nichts, und das Löschen ihres Kontos entfernt die Wahl.

Die Wahl gilt in der Organisation, in der sie getroffen wurde. Eine eigene
MCP-Verbindung beurteilt die Organisation, in der die Person sie zuletzt genutzt
hat; wechselt diese, kann der Vorschlag wiederkommen.

**Von dir ausgeblendet**, die letzte Ansicht im Prüfungsfilter einer Liste,
sammelt, was diese Person dort ausgeblendet hat: jeden zurückgestellten Vorschlag
mit dem Tag seiner Rückkehr und **Jetzt erinnern**, und jede Ressource, für die
sie **Nie** gewählt hat, mit **Rückgängig**. Organisation → **KI und Dienste**
zeigt die Modelle, die eine Person ausgeblendet hat, auf dieselbe Weise. Der Tab
**Ausgeblendet und behalten** der [Seite Aufräumen](#housekeeping-page) sammelt
beides über alle Arten hinweg.

Eine geänderte Schwelle zeichnet `housekeeping.settings_updated` mit den Namen
der geänderten Arten und jedem geänderten Wert auf, vorher und nachher. Der
Verlauf nennt jeden davon, etwa „Routine, deren Ergebnisse niemand liest: 30 → 14
Tage“, und führt das Aus- oder Einschalten des Aufräumens als eigenen Eintrag.
Die Routen liegen unter `/api/v1/housekeeping`.

### Automatisch pausieren { #housekeeping-auto-pause }

Eine Organisation kann das Aufräumen zwei Dinge selbst pausieren lassen: eine
Routine, deren Ergebnisse niemand liest, und die geplanten Syncs einer
Wissensdatenbank, die niemand durchsucht. Standardmäßig ist das aus.
Eingeschaltet wird es mit **Ungelesene Routinen und nicht durchsuchte
Synchronisierungen automatisch pausieren** unter den Schwellen, was
`org:settings` verlangt.

Der erste Durchlauf, der einen solchen Vorschlag erhebt, warnt, wer für die
Ressource einsteht - die erstellende Person der Routine oder die Eigentümerin
der Datenbank, solange sie noch darüber verfügen darf, sonst die Owner und Admins
der Organisation, die es dürfen - und plant die Pause eine Woche später. Die Zeile der Ressource
nennt den Tag. **Behalten** sagt die Pause ab; ebenso ein Lesen oder eine Suche,
von Hand pausieren, archivieren oder löschen und das Ausschalten der Richtlinie
oder der Art des Vorschlags. **Später erinnern** tut das nicht: Es blendet den
Vorschlag nur für die Person aus, die geklickt hat.

Eine Routine, die hinter dem Vorschlag ihres Agents
wartet, wird nicht pausiert: Den Agent zu archivieren pausiert sie bereits.

Am geplanten Tag pausiert der Durchlauf die Ressource nur, wenn der Vorschlag
noch besteht. Pausiert wird eine Routine; bei einer Datenbank jede aktive Quelle
mit Zeitplan. Nichts wird archiviert oder gelöscht, und keine andere Einstellung
ändert sich. Die Zeile sagt dann **Vom Aufräumen pausiert** und an welchem Tag,
und das Audit-Log zeichnet `housekeeping.policy_paused` mit der Regel, den Tagen
ohne Nutzung, der Schwelle und den pausierten Quellen auf.

Wer gewarnt wurde,
erfährt, dass pausiert wurde, oder dass die Pause abgesagt ist und warum, und die
Warnung wird als erledigt markiert.
In ihrer letzten Woche zählt eine Pause oder ein Widerruf zu einem Ihrer eigenen
Vorschläge auf dem Tab Ich als auf Sie wartend, im Gruß und in **Ihr Zeitraum**,
mit einem Link zu der Liste, die ihn zeigt. Ein zurückgestellter oder mit **Nie**
ausgeblendeter Vorschlag zählt nicht.

Von Hand fortsetzen
beginnt die Zählung neu: Eine neue Warnung kommt erst nach einer vollen Schwelle.
Was jemand vor dem Tag von Hand pausiert hat, ist nicht Sache des Aufräumens: Wird es
wieder eingeschaltet, solange der Vorschlag noch gilt, kommt beim nächsten Lauf eine
neue Warnung.
Beobachtungen und persönliche Wissensdatenbanken werden nie pausiert: Nur wem
sie gehören, darf sie ändern.

### Die Seite Aufräumen { #housekeeping-page }

**Aufräumen**, unter **Überwachung** in der Seitenleiste, sammelt auf einer
Seite, was das Aufräumen in der ganzen Organisation vorschlägt und plant. Jedes
Mitglied kann sie öffnen, und sie zeigt nur, worum es sich kümmern darf.
Solange Aufräumen ausgeschaltet ist, sagt die Seite das, mit einem Link zum
Einschalten für alle, die die Einstellungen der Organisation verwalten; für
sie verlinkt die Kopfzeile auch auf **Regeln und Schalter**, was die Karte
Aufräumen in den Einstellungen der Organisation mit geöffnetem **Regeln
anpassen** öffnet. Ein Link auf einen Einstellungs-Tab, den der Leser nicht
öffnen darf, zeigt **Mitglieder** mit einer Zeile, die das sagt, und entfernt
den Tab aus der Adresse.

Drei Tabs stehen neben einer Spalte aus drei Karten, die in einem schmalen
Fenster zu einem Streifen über den Tabs wird:

- **Mögliche Ersparnis** summiert, was es im Monat sparen würde, sich um die
  Vorschläge zu kümmern, wenn dir Beträge angezeigt werden, wobei jeder Betrag
  so addiert wird, wie er angezeigt wird: in die Währung der Organisation
  umgerechnet und auf den Cent gerundet. Die wöchentliche Übersicht
  addiert sie genauso. Werden keine Beträge angezeigt, zählt sie die Vorschläge,
  mit einem Balken je Typ: die sieben größten, dann **Sonstige**. Ein Balken
  filtert **Zu prüfen** auf seinen Typ.
- **Diese Woche** listet nach Tagen die Pausen und Schlüsselwiderrufe, die das
  Aufräumen für alles geplant hat, was du verwaltest, die Schlüssel eines
  Mitglieds eingeschlossen für alle, die sie verwalten, jeweils mit dem Menü zum
  Behalten der Ressource. Ihre Kopfzeile sagt, wie viele geplant sind und wie
  viele davon in deiner Liste stehen; einer, den Zu prüfen dir nicht zeigt, etwa
  der Schlüssel eines anderen Mitglieds, sagt das. **In der Liste zeigen**
  filtert Zu prüfen auf die in deiner Liste.
- **Zurückgestellt** zählt, was verschoben, stummgeschaltet und behalten ist,
  und öffnet diesen Tab.

Die Tabs:

- **Zu prüfen** zeigt eine Karte pro Ressource, mit dem Grund und seinem Beleg,
  der monatlichen Ersparnis, **+1 weitere**, wenn sie mehrere Vorschläge hat,
  dem Tag einer geplanten Pause oder eines Widerrufs, dem Eigentümer, bei deinen
  **Du**, und dem Menü **Prüfen**. Bei mehr als 15
  Ressourcen und ohne Filter zeigt sie zuerst die größten Gewinne, also was
  etwas spart oder diese Woche fällig ist, und **Die anderen N zeigen** listet
  den Rest. Filter grenzen sie nach Typ, Eigentümer und Grund ein, eine Suche
  nach Name, und sortiert wird nach Ersparnis, Wartezeit oder Fälligkeit.
  Ohne Beträge beginnt sie mit der Wartezeit und bietet keine Sortierung nach
  Ersparnis an.
  Gehört dir eine der gelisteten Ressourcen, stehen deine zuerst unter
  **Deine**, dann **Andere**, jeweils in dieser Reihenfolge, und die Ansicht
  der größten Gewinne klappt deine nie weg; auch das Detailfenster nennt den
  Eigentümer, bei deinen **Du**.
- **Ausgeblendet und behalten** zeigt eine Karte für alles, was du
  zurückgestellt hast, mit dem Tag seiner Rückkehr und **Jetzt erinnern**; für
  alles, wofür du **Nie** gewählt hast, mit **Rückgängig**; und für jedes
  Behalten von etwas, worum du dich kümmern darfst, mit Grund und einer etwaigen Notiz, bis
  wann, wer es behalten hat und **Nicht mehr behalten**. Ein Filter mit Zahlen
  wählt eines der drei, eine Suche grenzt nach Name ein. Jeder Name öffnet die
  Seite der Ressource oder, wo sie keine hat, ihre ganze Liste.
- **Verlauf** ist unten beschrieben.

### Das Detailpanel { #housekeeping-detail }

Ein Klick auf eine Karte oder Enter auf ihr öffnet die Ressource in einem Panel
neben der Liste, in dem die Pfeile zur nächsten Karte und zurück wechseln; eine
Karte unter **Ausgeblendet und behalten** und die Ressource eines Eintrags im
**Verlauf** öffnen es auch. Die Adresse trägt `?item=<typ>:<id>`, sodass ein
Link dasselbe Panel öffnet, und so verlinkt die wöchentliche Übersicht jede
Ressource, die sie auflistet. Das Panel zeigt:

- die Vorschläge zur Ressource, die du sehen würdest, auch wenn du für sie
  **Nie** gewählt hast, mit einer geplanten Pause oder einem Widerruf und einem
  Behalten;
- was sie in jeder der letzten 13 Wochen getan hat, Montag bis Sonntag in der
  Zeitzone deines Profils: die Runs eines Agenten, wobei die auf dem Modell
  markiert sind, um das es in einem Kostenvorschlag geht; die Runs einer
  Routine oder Beobachtung und die Tage, an denen ihre Ausgabe geöffnet oder
  gelesen wurde; die Runs eines Workflows, mit wie vielen der noch
  aufbewahrten fehlgeschlagen sind; die Synchronisierungen einer Wissensbasis
  und die Tage, an denen sie durchsucht wurde; die Nutzungen eines Skills und
  wie viele Agenten ihn genutzt haben; die Nachrichten, die Menschen
  an einen Kanal-Bot geschickt haben, und wie viele Personen geschrieben haben;
  die Aufrufe, die ein MCP-Server in dieser Organisation beantwortet hat, und
  wie viele Agenten sie gemacht haben; die Runs eines Modellprofils; die Runs
  einer Eval-Suite. Ein Run zählt so wie die letzte Nutzung: ein Test im
  Builder, ein Eval und ein Improve-Kandidat sind keine Nutzung. Das Diagramm
  markiert den Tag der letzten Nutzung und den letzten Wechsel eines Agenten
  zu einem anderen Modellprofil, jede Linie beschriftet mit dem, was geschah;
  Linien, die zu nah beieinander liegen, um sie einzeln zu beschriften, teilen
  eine Beschriftung, die sie zählt und bei Hover oder Fokus auflistet. Eine
  letzte Nutzung vor den 13 Wochen wird unter dem Diagramm nicht wiederholt,
  wenn die Kennzahl **Zuletzt genutzt** sie nennt; ein Modellwechsel davor
  schon. Unter dem Diagramm sagt ein Vorschlag, der über ein Zeitfenster
  beurteilt wird, über welches, zum Beispiel die letzten 30 Tage. Ein
  API-Schlüssel, ein Vault-Schlüssel und ein Skill-Fork haben kein Diagramm, nur die Daten unten;
- eine Woche, deren Datensätze die Plattform nicht mehr hat, als nicht
  aufbewahrt statt als null, mit dem Grund: die Ressource gab es noch nicht,
  die [Aufbewahrung](#retention) oder die eigene Einstellung eines Workflows,
  wie lange er Runs behält, hat diese Runs oder Chats entfernt, oder Lesetage
  wurden noch nicht erfasst. Es nennt das Datum, ab dem die Wochen aufbewahrt
  sind, nie die Aufbewahrungsfrist. Zwei Lücken zeigt es nicht: die
  aufbewahrten Wochen folgen der jetzt eingestellten Frist, sodass nach einer
  Verlängerung die unter der kürzeren entfernten Wochen als null erscheinen, bis
  die längere verstrichen ist; und das Diagramm eines Kanal-Bots liest die
  Chats, auf denen seine Sitzungen jetzt sind, sodass ein Chat, den jemand mit
  `/new` neu begonnen hat, seine früheren Nachrichten, Personen und Kosten
  auslässt;
- für wen Beträge sehen darf (`runs:view` oder `budgets:manage`), was sie in
  den letzten 30 Tagen und in jedem der letzten drei Monate und im laufenden
  bis heute ausgegeben hat, wobei ein Monat, in den die Aufbewahrung
  eingeschnitten hat, als unvollständig markiert ist, ebenso der Monat einer
  Eval-Suite, deren Bewertung durch sie einen Preis verloren hat. Die Wochen
  eines Agenten,
  einer Routine, einer Beobachtung, eines Workflows und eines Modellprofils
  tragen auch ihre Kosten. Ein Skill, ein MCP-Server, ein API-Schlüssel, ein
  Vault-Schlüssel und ein Skill-Fork haben keine eigenen Kosten;
- Daten: erstellt, zuerst veröffentlicht, zuletzt genutzt, zuletzt geändert,
  zuerst vorgeschlagen, eine geplante Aktion fällig, ein Behalten endet und ein
  Schlüssel läuft ab. Zuletzt geändert ist der neueste Audit-Eintrag zur
  Ressource, den nicht das Aufräumen geschrieben hat;
- **Was du tun kannst**: die Aktionen des Menüs Prüfen, jeweils mit dem, was
  sie ändern. Ein Vorschlag, eine Routine seltener laufen zu lassen, nennt den
  Zeitplan, den er vorschlägt, und für wen Beträge sehen darf, einen Monat im
  aktuellen Zeitplan, einen Monat im vorgeschlagenen und die Differenz, also die
  Ersparnis;
- die fünf neuesten Einträge ihres **Verlaufs**, mit einem Link zum Rest.

Eine Ressource, um die du dich nicht kümmern darfst, antwortet so, wie eine
nicht vorhandene antworten würde. Das Panel liest
`GET /api/v1/housekeeping/items/{resource_type}/{resource_id}`.

### Verlauf { #housekeeping-history }

Der Tab **Verlauf** der Seite **Aufräumen** listet, was beim Aufräumen
entschieden und getan wurde, das Neueste zuerst und unter einer Überschrift je
Tag, als Sätze: wer was an welcher Ressource getan hat, daneben wann und warum. Dafür wird nichts eigens gespeichert; der Verlauf liest das
Audit-Log und bleibt so lange wie dessen Einträge, die noch nichts löscht
([Aufbewahrung](#retention)). **Organisationseinstellungen → Budget und
Freigaben → Aufräumen** enthält nur noch eine Karte **Verlauf**, die dorthin
verlinkt.

- Eine Änderung der Einstellungen, ein Behalten mit dem Tag, an dem es enden
  sollte, und dessen Ende. Ein abgelaufenes Behalten erscheint ohne genannte
  Person beim Durchlauf, der seinen Vorschlag zurückbringt
  (`housekeeping.keep_expired`); eines, nach dem nichts zurückkommt, nicht.
- Was die Richtlinie selbst getan hat, ohne dass jemand genannt wird: eine
  pausierte Routine oder Datenbank (`housekeeping.policy_paused`) und ein
  widerrufener Schlüssel.
- Eine geplante Pause oder ein geplanter Widerruf, mit dem fälligen Tag und wer
  gewarnt wurde (`housekeeping.pause_planned`,
  `housekeeping.key_revocation_planned`), und eine erneut geplante Pause, wenn
  das Behalten, das sie abgesagt hatte, beendet wurde
  (`housekeeping.pause_replanned`). Solange die Warnung eines Schlüssels
  gilt, nennt sein Eintrag den Tag, an dem der Schlüssel jetzt widerrufen wird,
  denselben, den die Seite der API-Schlüssel zeigt: Ein um weniger als eine
  Woche angehobenes Limit verschiebt diesen Tag ohne zweite Warnung.
- Eine abgesagte Pause und warum: behalten, von Hand pausiert, wieder genutzt,
  archiviert oder gelöscht, nicht mehr vorgeschlagen oder die Richtlinie
  ausgeschaltet. Jede schreibt `housekeeping.pause_called_off`. Eine
  zurückgenommene Warnung zu einem Schlüssel, weil er behalten oder wieder
  genutzt wurde, die Richtlinie aus ist oder der Widerruf mehr als eine Woche
  wegrückte, schreibt `housekeeping.key_revocation_withdrawn`.
- Eine Pause oder ein Widerruf, der nicht gelang und beim nächsten Durchlauf
  erneut versucht wird: `housekeeping.policy_pause_failed` oder
  `housekeeping.key_revoke_failed`, mit der Klasse des Fehlers und nie seiner
  Meldung. Der Rest des Durchlaufs geht trotzdem weiter, und die Eigentümer und
  Administratoren der Organisation werden benachrichtigt.
- Ein Archivieren, Löschen, Pausieren, Ausschalten, Widerrufen oder ein
  geänderter Zeitplan an einer Ressource, die da einen offenen Vorschlag oder
  eine geplante Pause hatte, gleich über welche Schaltfläche. Der Eintrag zeigt
  den Grund des Vorschlags oder die Pause, wenn sie offen war: „Pause geplant
  für 17. Dez.“, nach ihr „Vom Aufräumen pausiert“. Das Archivieren eines Agents
  nennt auch, was mit ihm gestoppt wurde, etwa „Außerdem gestoppt: 3 Routinen
  und 1 Kanalbindung“. Später erinnern ist persönlich und erscheint nur als
  letzter Punkt unten. Der Eintrag hält unter `housekeeping` in seinen Details
  die ID und die Regel des Vorschlags oder der geplanten Pause fest und bleibt
  so gelistet, wenn der Vorschlag mit dem Konto seiner Person gelöscht wird.
- Ein Schlüssel, der widerrufen wurde, weil die Person die Organisation
  verlassen hat oder aus ihr entfernt wurde, unter denselben Bedingungen: Jeder
  Schlüssel, den eine Entfernung widerruft, schreibt `api_key.revoked` mit dem
  Grund `member_removed`, mit der Person, die entfernt hat, „durch Entfernen der
  Person aus der Organisation“ (ist sie selbst gegangen: „durch Verlassen der
  Organisation“, mit dem Grund `member_left`), oder ohne Person, wenn eine
  Verzeichnis- oder Discord-Synchronisierung es tat.
- Eine Änderung außerhalb von **Prüfen**, die einen Vorschlag erledigt hat: ein
  anderes Modell veröffentlicht, ein Synchronisierungs- oder Routinen-Zeitplan
  geändert, eine Synchronisationsquelle gelöscht, eine Bindung entfernt, ein
  Watch pausiert. Eine Version, die eine Umgebung automatisch hochgestuft hat,
  wird der Person zugeschrieben, die sie veröffentlicht hat, „über automatische
  Hochstufung“, und ohne eine solche Person nicht gelistet. Der Eintrag nennt,
  wer was geändert hat, mit dem Wert davor und danach, wo es einen gibt, und
  welchen Vorschlag die Änderung erledigt hat. Jede schreibt
  `housekeeping.finding_resolved`. Bringt ein späterer nächtlicher Lauf
  denselben Vorschlag erneut, weil der neue Wert die Grenze der Regel noch
  überschreitet, ergänzt der Eintrag „Erneut vorgeschlagen am“ und den Tag. Eine
  Pause oder ein Archivieren, die einen Vorschlag erledigt haben, erscheinen
  einmal, als sie selbst.
- Ein Wiederherstellen oder Fortsetzen: eine archivierte Ressource zurückgeholt,
  eine Routine, eine Synchronisierung, eine Eval-Suite oder ein Kanal-Bot wieder
  eingeschaltet. Es erscheint, wenn ein Eintrag dieser Liste dieselbe Ressource
  vorher aus dem Betrieb genommen hat oder wenn es selbst einen Vorschlag erledigt
  hat. Rückgängig in **Prüfen** erscheint genauso. Einen Kanal-Bot wieder
  einzuschalten schreibt `channel.bot.activated`.
- **Nie** für eine Ressource und **Später erinnern** für einen Vorschlag, mit
  ihrem **Rückgängig** und **Jetzt erinnern**, die `housekeeping.muted`,
  `housekeeping.unmuted`, `housekeeping.snoozed` und `housekeeping.unsnoozed`
  schreiben. Ein verschobener Vorschlag zeigt den Tag seiner Rückkehr. Sie
  erscheinen nur im eigenen Teil des Verlaufs der Person, die sie gewählt hat;
  die vollständige Liste der Organisation lässt sie aus.

Jeder Eintrag nennt die Person, die gehandelt hat, und worüber, wenn sie nicht
selbst an der Konsole saß: einen API-Schlüssel, den Architect, einen KI-Client
oder eine Routine. Ein Eintrag ohne Person heißt „Vom Aufräumen“, wenn das
Aufräumen ihn geschrieben hat, sonst „Vom System“, etwa bei einem Befehl auf dem
Server.

Wer `org:settings` hat, liest alles. Alle anderen, die den Tab öffnen, lesen, was
sie selbst getan haben, und was die Richtlinie selbst mit ihren eigenen
Schlüsseln, Routinen und Wissensdatenbanken getan hat. Dieselbe Liste liefert
`GET /api/v1/housekeeping/history`.

Der Tab grenzt die Liste auf einen Ressourcentyp ein und, für wen alles liest, auf
eine Person: `resource_type` und `actor_user_id` in der API. Zusammen mit
`resource_type` grenzt `resource_id` sie auf eine Ressource ein, wie es der Link
des Detailpanels tut: die Einträge einer Routine und einer Eval-Suite, die auf
ihrem Agenten erfasst sind, die eines Forks auf seinem Skill und die der
Synchronisierungsquellen einer Wissensbasis, auch gelöschter. Eine Routine, die
zu einem anderen Agenten verschoben wurde, behält ihre früheren Einträge auf dem
Agenten, den sie verlassen hat, und sie werden für sie nicht gelistet. Keiner der
Filter erweitert, was ein Mitglied liest.

Jede Person findet ihren eigenen Teil auch über das Aufräumen-Widget. Solange
etwas auf Prüfung wartet, öffnet **Alle prüfen** der Karte die Seite Aufräumen,
auf der **Verlauf** ein Tab ist. Ist nichts mehr zu prüfen, nimmt die Karte auf dem Tab Organisation
keinen Platz ein. Auf **Ich** bleibt die eigene Karte eines Mitglieds, mit einem
Link **Verlauf**, solange sein Verlauf einen Eintrag aus den letzten sieben
Tagen hat. Wer `org:settings` hat, liest ihn hier jederzeit vollständig. Ältere
Einträge liefert immer die API: `own=true` gibt den ganzen Teil der aufrufenden
Person zurück, wer sie auch ist.

### Aufräumen mit dem Architect { #housekeeping-architect }

Fragen Sie den Architect, was sich aufräumen lässt, und er listet die
Vorschläge, mit denen Sie etwas tun dürfen: ihre Gründe, die Zahlen dahinter,
einen Betrag, wenn Ihnen Beträge gezeigt werden, und einen Link zur Liste, die
sie zeigt. Das Auflisten ändert nichts.

Auf Ihre Bitte archiviert er einen
Agent, eine Routine, eine Beobachtung, eine Wissensdatenbank, einen Skill, einen
Fork eines Skills, einen Workflow oder einen MCP-Server, schaltet einen
Kanal-Bot aus, pausiert eine Routine, eine Beobachtung, eine Eval-Suite oder
eine Synchronisationsquelle, lässt etwas seltener laufen oder hält ein Behalten
fest. Jede dieser Aktionen fragt auf einer eigenen Karte nach Ihrer Freigabe,
auch wenn Sie dem Architect Änderungen ohne Rückfrage erlaubt haben. Die Karte
eines Agents nennt, was sein Archivieren außerdem stoppt; die Karte einer
Wissensdatenbank, eines Skills oder eines MCP-Servers nennt die Agents, die ihn
überspringen werden.

Außerdem setzt der Architect ein günstigeres Modell in den Entwurf eines teuren
Agents und fügt das Modell zuerst hinzu, wenn es noch niemand hinzugefügt hat;
die Änderung am Entwurf wird erst mit dem Veröffentlichen wirksam.

Der Architect löscht nie. Auf einen Vorschlag zum Löschen oder eine Bitte zu
löschen antwortet er mit dem Filter Archiviert in der Liste der Ressource.
Verbundene KI-Clients bekommen dieselben Tools ([MCP](mcp.md#agenticos-as-an-mcp-server)).

### Auf dem Dashboard { #housekeeping-dashboard }

Die Karte **Aufräumen**, im Band Needs attention des Dashboards und für jedes
Mitglied verfügbar, zählt die Vorschläge zu Agents, Workflows, Routinen,
Beobachtungen, Wissensdatenbanken, Skills, Forks, MCP-Servern, Kanal-Bots,
API-Schlüsseln, Vault-Schlüsseln, Eval-Suites und Modellen, die Sie sehen dürfen,
mit dem monatlichen Betrag, den sie sparen würden, wenn Ihnen Beträge angezeigt
werden. Unter der Summe stehen zwei Diagramme:

- **Nach Typ**, ein Balken je Art, der größte zuerst, gruppiert wie in der
  Spalte der Seite Aufräumen: Beobachtungen zählen zu Routinen und Forks zu
  Skills. Jeder Balken öffnet den
  Filter Zu prüfen dieser Art. Ab der fünften Art teilen sich die kleinsten
  einen Balken, und die Seite Aufräumen listet sie auf.
- **Letzte 8 Wochen**, wie viele Ressourcen am Ende jeder Woche warteten. Wochen
  beginnen am Montag in Ihrer eigenen Zeitzone. Die aktuelle Woche ist die Summe
  darüber. Eine frühere Woche zählt, was an ihrem Ende offen war, auch
  zurückgestellte Vorschläge. Ein Vorschlag zu einer inzwischen gelöschten
  Ressource zählt für ihren persönlichen Eigentümer oder, wenn sie keinen hatte,
  für Mitglieder, die die Einstellungen der Organisation verwalten.

Ein Mitglied, das Beträge sehen darf, schaltet beide Diagramme gemeinsam
zwischen **Anzahl** und **Ersparnis** um. Unter **Ersparnis** sagt eine Art,
deren Vorschläge keinen Betrag nennen, das.

**Alle prüfen** öffnet die [Seite Aufräumen](#housekeeping-page). Ist die Karte
hoch genug, nennt sie außerdem die drei, die sich zuerst lohnen, einen je
Ressource.

Jedes Menü **Prüfen** bietet **Behalten…** und **Später erinnern** und, wo der
Vorschlag eine rückgängig zu machende Aktion hat, diese Aktion, mit derselben
Bestätigung wie auf der Seite der Ressource:

- **Archivieren** für einen Agent, einen Workflow, eine Wissensdatenbank, einen
  Skill, einen Fork oder einen MCP-Server, den niemand nutzt.
- **Pausieren** oder **Archivieren** für eine Routine oder Beobachtung, deren
  Ergebnisse niemand liest.
- **Pausieren** für einen Kanal-Bot, dem niemand schreibt.
- **Pausieren** für eine Eval-Suite, deren Ergebnisse sich nie ändern.

**Öffnen** führt zur Ressource, wo über Löschen, das
Widerrufen eines Schlüssels und Änderungen an Zeitplan oder Modell entschieden
wird. **Öffnen** bei einem Agent auf einem teuren Modell führt zu seinem
Model-Panel, wo **Prüfen** die beiden Modelle vergleicht und wechselt. Gibt es nichts zu prüfen, nimmt die Karte keinen
Platz auf der Seite ein; **Customize** und der Katalog zeigen sie weiterhin.

Der erste Vorschlag, der Sie erreicht, kommt mit einer einzeiligen Erklärung:
Nichts ändert sich, bis Sie handeln, oder, solange die Organisation dem
Aufräumen erlaubt, selbst zu pausieren oder ungenutzte Schlüssel zu widerrufen,
dass das an seinem Tag geschieht, sofern die Ressource nicht behalten wird, und
alles andere auf Sie wartet. Sie steht nur bei diesem Besuch da, und **Verstanden** blendet sie sofort aus;
so oder so kommt sie für Sie in dieser Organisation auf keinem Gerät wieder.

### Wöchentliche Übersicht { #housekeeping-digest }

Jeden Montag ab 08:00 in der eigenen Zeitzone eines Mitglieds, oder in UTC, wenn
es keine eingestellt hat, schickt ihm das Aufräumen eine Übersicht in den
Posteingang und per E-Mail. Sie sagt, wie viele Ressourcen auf seine Prüfung
warten und, wenn ihm Beträge angezeigt werden, was das im Monat sparen würde.
Sie nennt die fünf, die sich zuerst lohnen, mit dem Grund für jede und einem Link zu ihrem [Detailpanel](#housekeeping-detail), und zählt
den Rest nach Art. Jede Art verlinkt den Filter **Zu prüfen** ihres Tabs. Was
es mit **Später erinnern** zurückgestellt oder mit **Nie** ausgeblendet hat,
fehlt.

Ihre Zahlen sind die eigene Karte **Aufräumen** des Mitglieds im Dashboard zum
Zeitpunkt des Versands, und sie nennt den Tag, an dem gezählt wurde: Die Karte
zeigt schon, was seitdem behalten, zurückgestellt oder aufgeräumt wurde. Ihr
Link öffnet die Seite **Aufräumen**, wenn das Mitglied Runs lesen darf; alle anderen landen auf der Liste mit dem
Vorschlag, der sich zuerst lohnt. Ein Mitglied ohne den Tab Organisation findet
die Karte auf seinem Tab **Ich**, solange etwas auf seine Prüfung wartet oder
seine Historie einen Eintrag aus den letzten sieben Tagen hat. Solange das
Aufräumen aus ist, nimmt diese Karte keinen Platz ein.

Besitzer und Admins bekommen auch den Teil der Organisation: Vorschläge nach Art
in der ganzen Organisation, die mögliche Gesamtersparnis und wie viele
Behalten-Entscheidungen in den nächsten sieben Tagen enden. Persönliche
Vorschläge, etwa die Beobachtung eines anderen Mitglieds, fehlen dort: Nur
dieses Mitglied kann sie prüfen. Ein Mitglied ohne etwas zu prüfen bekommt keine Übersicht.
Ein Besitzer oder Admin bekommt eine, wenn der Teil der Organisation etwas
enthält.

Ein Mitglied bekommt pro Woche eine Übersicht aus jeder Organisation, der es
angehört, per E-Mail und im Posteingang, beide in der Sprache, die es für die
Konsole gewählt hat. Jeden Kanal schalten Sie unter **Einstellungen →
Benachrichtigungen → Wöchentliche Aufräum-Übersicht** ab.

## Was all das nicht abdeckt { #what-none-of-this-covers }

Es ist wert, gesagt zu werden, weil eine Governance-Seite anderes nahelegt:

- **Keine Ratenbegrenzung je Agent.** Die vorhandenen Limits sitzen auf den
  öffentlichen Oberflächen — das Embed-Widget misst Nachrichten je Besucher, ein
  Channel-Bot misst jeden Absender ([Channels](channels.md)) — nicht auf dem
  Deployment: Es gibt kein Anfragebudget je Agent, und die eigenen Routen der
  Konsole werden nicht gemessen.
- **Keine Inhaltsfilterung.** Was ein Agent sagt, ist das, was das Modell gesagt
  hat.
- **Keine Egress-Kontrolle bei MCP.** Ein gebundener Server wird vom Worker über
  das Netzwerk erreicht; einzuschränken, wohin das gehen darf, ist
  Deployment-Konfiguration und keine Einstellung hier.

## Zusammenfassung { #recap }

- **Zwei Caps, und sie lassen sich nicht zusammenlegen.** Ein Budget begrenzt
  Geld; ein Step-Limit begrenzt eine Schleife, die je Aufruf billig ist und nie
  fertig wird.
- Das Budget wird **vor** jeder Modellanfrage geprüft, und ein fehlgeschlagener
  Run hält trotzdem fest, was er ausgegeben hat.
- Das Cap ist eine Obergrenze auf **committete** Ausgaben. Gleichzeitige Runs
  können einander nicht sehen, ein striktes Cap bedeutet also eine Queue.
- Eine **Freigabe wird einmal entschieden**, und eine zweite Entscheidung über
  eine entschiedene Freigabe wird abgelehnt.
- Einen Run zu lesen ist **autorisiert, nicht besessen** — `runs:view` liest den
  Run eines Kollegen, und der eines anderen Tenants liest sich als abwesend.
- **Stille bedeutet etwas.** Ein Alert, der nicht ankam, heißt, dass die Sache
  nicht passiert ist, und das stimmt nur, weil hier nichts nach bestem Bemühen
  läuft.
- **Eine Promotion an ihren Evals vorbei ist ein Übergehen**, mit Begründung,
  eigener Berechtigung und einem Eintrag an der Version.

## Referenz { #reference }

- [Konzepte](concepts.md) - Spec, Version, Exposure, Run.
- [Berechtigungen](permissions.md) - wer das alles setzen darf.
- [Konfiguration](configuration.md) - die Einstellungen auf Deployment-Ebene.

## Automatische Pause bei wiederholten Fehlern { #routine-health }

Routinen und Beobachtungen pausieren standardmäßig nach **drei aufeinanderfolgenden erfolglosen Prüfungen**. Im Formular lässt sich ein Limit von 1 bis 20 festlegen oder dieses Limit deaktivieren. Anbieter- und Ausführungsfehler, ungültige Beobachtungsergebnisse und unerreichbare Quellen zählen mit. Warten auf Genehmigung, einen Offline-Computer, Zustellfehler und Budgetstopps zählen nicht: Eine vom Budget abgelehnte Prüfung wartet auf die nächste und verlängert die Serie weder, noch setzt sie sie zurück. Eine leere, aber verifizierte erfolgreiche Prüfung setzt die Serie zurück. Andere Berechtigungs- und Budgetstopps gelten auch bei deaktiviertem Fehlerlimit.

Jede Aktivierung erhält genau eine dauerhafte Zustandsbeobachtung. Wiederholungen erhöhen den Zähler nicht; verspätete Abschlüsse werden in Aktivierungsreihenfolge ausgewertet. Die automatische Pause stoppt künftige Aktivierungen; eine laufende Modellanfrage kann noch enden.

Der bestehende Vorfall des Eigentümers vermerkt die Pause, seine Benachrichtigung verwendet gemeinsame Einstellungen und gewählte Ziele. Ein unbestätigter Vorfall erhält eine Pausenmeldung, die den früheren Inbox-Eintrag ersetzt. Fortsetzen oder eine Richtlinienänderung macht wartende Pausenmeldungen ungültig. Die Bestätigung des Vorfalls setzt weder den Ausführungszustand zurück noch die Routine fort. Nach der Fehlerbehebung startet ausdrückliches Fortsetzen ein neues Fehlerfenster. Eine Änderung des Limits startet ebenfalls ein neues Fenster.

Eine archivierte Routine oder Beobachtung fällt ganz aus dieser Zählung: Sie läuft nie und sammelt daher keine Fehler. Das Wiederherstellen aus dem Archiv setzt ihren Zähler zurück und bringt sie pausiert zurück, sodass ihr nächstes Fenster beginnt, wenn jemand sie fortsetzt (siehe [Eine Routine pausieren und archivieren](triggers.md#pausing-and-archiving)).

Die Liste zeigt automatische Pause und Fehlerzahl. Höchstens 50 Beobachtungen pro Routine bleiben gespeichert, ohne Quelltexte oder Anbieterfehler. Sie gehören zum größenbegrenzten persönlichen Datenexport und werden mit Eigentümer oder Routine kaskadierend gelöscht. Migration `0275_routine_health.py` aktiviert den Standard auch für bestehende Routinen: API und Worker gemeinsam aktualisieren. Ein Downgrade entfernt Metadaten und Richtlinie, lässt die Routine jedoch pausiert.

## Geprüfte Routinequellen { #routine-sources }

Die [Zugriffsprüfung](#routine-access) einer Routine hält die Quellen, die sie erreichen darf, als Obergrenze fest. Im Modus `reviewed`, dem Standard, wird die Routine mit **Zugriff prüfen** (Review access) blockiert, und kein Run startet, wenn:

- eine Quelle über die Obergrenze hinausgeht: ein neues Konto, ein neues MCP-Tool, eine neue Capability, ein neuer oder geänderter Skill oder eine neue oder geänderte Kontextdatei, ein neuer Delegat oder Remote-Agent;
- sich ein Capability- oder MCP-Server-Binding in etwas anderem als seinen Bestätigungseinstellungen ändert: seine Konfiguration, die Namen oder Beschreibungen seiner Tools, die erlaubten Tools;
- sich der Geltungsbereich der Routine (Ausführen als, Umgebung, Versionsfixierung, Ereignisquelle, Zustellung) oder ihr Prompt ändert;
- ein MCP-Konto als anderes Konto neu verbunden wird;
- eine Quelle, die die Routine braucht, nicht verfügbar ist: die Ereignisquelle, der Plattformserver ohne **Als ich ausführen** oder eine Terminal-Anmeldung.

Entfernte Quellen, MCP-Tools, Capabilities oder Bindings gehen durch, ebenso eine Änderung der Anweisungen, des Modells oder anderer Felder des Agents, die nichts erreichen. Die Prüfung wird innerhalb ihrer Obergrenze aktualisiert. Ein als dasselbe Konto neu verbundenes MCP-Konto geht ebenfalls durch: Die Konto-E-Mail der Verbindung muss bekannt und unverändert sein, sonst gilt es als anderes Konto. Eine nicht verfügbare optionale Quelle blockiert die Routine nicht; der Run läuft ohne sie. Eine Veröffentlichung des gemeinsamen Agents erweitert allein keine dauerhafte Befugnis einer Person. Erforderliche Ereigniseingänge, Identität, Ressourcenzugriffe, Budgets und verbindliche Freigaben gelten weiter.

Auch eine strengere oder lockerere Änderung der Bestätigungseinstellungen eines Bindings geht durch: Das Freigabe-Gate setzt sie bei jedem Aufruf durch, und eine Routine gibt nie eine Freigabe frei, daher gewähren sie nichts Neues zu prüfen. Eine vor dieser Regel gespeicherte Prüfung blockiert bei einer solchen Änderung einmal, bis sie erneut gespeichert wird.

Eine ausgeschaltete Capability und das, was nur sie erreicht - Skills bei ausgeschalteter **Skills**, Kontextdateien bei ausgeschalteter **Context**, Sammlungen bei ausgeschalteter **Knowledge**, Delegierte und Remote-Agenten bei ausgeschalteter **Subagents** -, sind keine Quellen: Kein Run erreicht sie. Die Prüfung führt sie deshalb nicht auf, eine gelöschte blockiert die Routine nicht, und die Bearbeitung eines solchen Skills oder einer solchen Kontextdatei erfordert keine neue Prüfung. Das Einschalten der Capability ist eine neue Quelle und wird geprüft.

Eine geänderte fixierte Delegatenversion erfordert eine Prüfung, auch bei einer reinen Modelländerung dieses Delegaten.

Eine Routine, die [ihrem Agent vertraut](#routine-access), folgt stattdessen den Organisationsquellen des Agents, meldet deren Wachstum und prüft weiterhin die persönlichen Konten, Terminal-Konten und die Plattformidentität des Erstellers. Die Regeln zu Geltungsbereich und Prompt gelten auch für sie.

Jede zugelassene Ausführung behält ihren eigenen Quellen- und Kontenstand. Ein geparkter Lauf kann kein späteres Konto, keine neue Autorisierung und keine spätere Prüfung übernehmen. Quelleninhaberschaft, Widerruf und Werkzeug-Positivlisten werden vor Aufrufen erneut geprüft. Fehlende optionale Werkzeuge werden gemeldet und nicht als erfolgreiche Arbeit behandelt.

Die Migration `0416_routine_access_review.py` wandelt jede bestehende Routine an Ort und Stelle um, sodass keine Befugnis gewinnt und keine stehen bleibt. Eine Routine, die ihre Tools so ausführte, wie der Agent es erlaubt (**Zulässige Werkzeuge automatisch ausführen** oder keine Bestätigungswahl unter **Agent folgen**), tut das weiterhin, Delegaten eingeschlossen und ohne Berechtigungsprüfung, bis ihr Ersteller die Prüfung das nächste Mal speichert; danach gelten die obigen Regeln. Ihr Dialog sagt das und zeigt die Einstellungen, die das Speichern anwendet.

Pro-Tool-Zustimmungen, die an die geprüfte Version gebunden sind, werden zu **Zuerst fragen**, weil die Migration die Fingerabdrücke, für die sie erteilt wurden, nicht prüfen kann; der Ersteller prüft sie erneut, damit diese Tools ohne Rückfrage laufen. **Vor Aktionen fragen** behält keine. Geparkte Runs werden umgewandelt, damit sie fortgesetzt werden können.

Eine umgewandelte Prüfung erkennt eine Prompt-Änderung erst, wenn sie erneut gespeichert wird. Ein Downgrade stellt die alten Spalten wieder her: Routinen, die wie vom Agent erlaubt liefen, kehren dazu zurück, und jede andere Routine fragt wieder vor ihren ändernden Tools.

Routinen mit Budget verwenden einen gemeinsamen Nebenläufigkeitsschlüssel der Warteschlange, damit gleichzeitige Ereignisse nicht mehrere Modellaufrufe gegen denselben abgeschlossenen Ausgabenstand zulassen. Speicherextraktion läuft ebenfalls nacheinander pro Wartungsrolle einer Organisation. Jeder Auftrag prüft das aktuelle Budget erneut; ein bereits zugelassener Aufruf darf noch über die Grenze hinaus enden.

Bereitstellungsweite Meldungen über pausierte Jobs behalten den normalen Gelesen-/Verworfen-Status einer Benachrichtigung; sie werden nicht als Organisationsfälle dargestellt.

### Routinen, Arbeitsgespräche und Inbox { #routines-working-conversations-and-inbox }

**Routinen** (Routines) listet zeitgesteuerte Aufgaben, ereignisgesteuerte Aufgaben und
Vorlagen zur lesenden Überwachung gemeinsam. Ein Trigger bestimmt, _wann_ eine
Routine läuft; die Überwachungsvorlage begrenzt, _was_ sie tun darf. Für eine
Verantwortung genügt eine Routine, statt Watch und Zeitplan für dasselbe Postfach.

Inbox-Ergebnisse werden ausschließlich über das AgenticOS-MCP-Werkzeug `publish_inbox_finding` veröffentlicht. Jede Routine und jeder Monitor erhält es automatisch, auch ohne Plattformbindung. Ein impliziter Berichtsschlüssel hat keine allgemeinen Plattformrechte: Er ist an einen laufenden Run gebunden und veröffentlicht nur für die besitzende Person. Andere Empfänger, private Inbox-Lesezugriffe und Organisationsverwaltung sind damit nicht möglich. Jede Veröffentlichung prüft Mitgliedschaft, Quellenfreigabe, Pause und Ablauf erneut. Monitore müssen ihre Quelle zuerst erfolgreich lesen; ungelöste Lesefehler verhindern die Meldung. Dringlichkeit respektiert die Einstellung der besitzenden Person.

Der Agent übergibt stabile Element- und Revisionskennungen, Kontext und angeforderte vollständige Entwürfe. Unveränderte Revisionen bleiben still; neue aktualisieren denselben Arbeitschat und öffnen den Fall erneut, stummgeschaltete Elemente bleiben stumm. Ein Run kann höchstens acht Ergebnisse veröffentlichen. Endantworten bleiben im Protokoll oder ausdrücklich gewählten Chat und werden nie in Inbox-Karten geparst. Das alte Feld `result_mode` bleibt lesbar, aktiviert aber keine automatische strukturierte Zustellung mehr. Ohne Änderungen wird nichts veröffentlicht, außer ein Monitor soll jede Prüfung melden.

Veröffentlichte Ergebnisse werden beim MCP-Aufruf gespeichert. Ein späterer Run-Fehler löscht sie nicht; der fehlgeschlagene Versuch bleibt sichtbar und Wiederholungen deduplizieren Quellenrevisionen.

Neue Routinen verwenden standardmäßig **einen gemeinsamen schreibgeschützten Verlauf** (`chat_mode=shared`). Wähle **einen neuen privaten Chat pro Ausführung** (`chat_mode=per_run`), um jeden vollständigen Verlauf mit Werkzeugaufrufen in einem eigenen bearbeitbaren Chat zu behalten. Weitere Nachrichten ändern die Routine nicht und werden nicht zum Gesprächsverlauf der nächsten Ausführung; die konfigurierte Erinnerung gilt weiterhin. Der Chat erscheint in deiner Seitenleiste.

Wähle **gemeinsamen Verlauf** (`chat_mode=shared`), um Ausführungen an eine schreibgeschützte Systemunterhaltung anzuhängen. Die erstellende Person sieht sie mit `runs:view` und aktuellem Agentenzugriff in der Seitenleiste; Projektprotokolle bleiben durch den Projektzugriff geregelt. Sie kann eine Antwort in einen privaten Chat verzweigen. Neue Ausführungen übernehmen frühere Protokollnachrichten nicht automatisch; Speicher und explizite Quellenabfragen stellen Kontinuität her.

Migration `0351_routine_chat_modes.py` ordnet bisherige Hauptchat- und Einzelchat-Zustellung separaten Ausführungschats zu; reine Protokolle und der bisherige Inbox-Modus werden gemeinsame Verläufe. Unterhaltungen, Zeitpläne, Pausen, Budgets und Quellen-/Werkzeugfreigaben bleiben erhalten. Bestehende Protokolle werden schreibgeschützt; bereits zugelassene Runs ohne Modus-Snapshot behalten ihre bisherige Zustellung. API und Worker gemeinsam aktualisieren. Alte Zielfelder bleiben für Kompatibilität und Downgrade lesbar.

Inbox-Ergebnisse behalten eigene Arbeitsunterhaltungen je stabilem Quellelement. Nicht jede Ausführung erzeugt eine Inbox-Karte.

Unbeaufsichtigte Ausführungen haben keinen aktiven `ask_user`-Kanal. Fehlen notwendige Angaben, soll der Agent die Frage und die blockierte Arbeit als Inbox-Befund veröffentlichen, statt eine Antwort anzunehmen. Dadurch entsteht kein pausiertes, fortsetzbares Frageformular.

Öffnen Sie das Gespräch aus der Inbox, um den Entwurf zu ändern oder den nächsten
Schritt zu beauftragen. Lesen und Bearbeiten versenden nichts und erledigen den
Vorgang nicht. Werkzeugberechtigungen und Freigaben gelten weiterhin. Über die
Plattform-MCP-Werkzeuge `list_inbox_cases` und `settle_inbox_case` findet der Agent
den Vorgang und erledigt ihn nach erfolgreicher beauftragter Arbeit oder einer
ausdrücklichen Erledigungsbestätigung. Inbox und Chat teilen den Zustand; beim
Abschluss entfallen ausstehende Benachrichtigungen. Lesende Überwachung kann
Entwurfstext im Gespräch vorbereiten, aber nicht im Quelldienst speichern oder senden.

Nächtliche Vorschläge bleiben eine optionale, unabhängige Analyse jüngster Anfragen
und Erinnerungen, kein weiterer Postfachscan. Überwachung nutzt das Modell ihres
gewählten Agenten und benötigt kein Vorschlagsmodell. Die Organisation bestimmt
weiterhin Verfügbarkeit, Häufigkeit und das gemeinsame Hintergrundbudget pro
Person. Gewöhnliche Routinen behalten Agenten-, Organisations- und optionale eigene
Budgetgrenzen. Tage und Uhrzeit bestimmen auch die Zusammenfassung nicht dringender Funde.

Die morgendliche Zusammenfassung listet bereits gespeicherte, nicht dringende
Funde ohne weiteren Modellaufruf oder Quellenscan. Sie ist eine Benachrichtigung,
keine zweite Routine. Die Inbox-MCP-Werkzeuge stehen angemeldeten Sitzungen und
vertrauenswürdigen Zugangsdaten eines privaten Chats zur Verfügung; Letztere
sind auf Vorgänge dieses Chats beschränkt. Gewöhnliche API-Schlüssel,
Hintergrundläufe und Ersatzidentitäten des Herausgebers dürfen private
Inbox-Vorgänge weder lesen noch erledigen.

Der Tagesteil des Briefings, wenn Daily briefing & suggestions an ist, wird
ebenfalls ohne Modellaufruf in der Datenbank gezählt: Runs nach ihrem Ende,
offene Freigaben und Fragen, Runs, die Aufrufe für eine Person hinterlassen
haben (`agent_runs.held_back_calls`), und aktuelle Einträge, die ein Agent im
eigenen Gedächtnis der Person gespeichert hat. Ein solcher Run lief ohne den
Schritt weiter, daher nennt ihn das Briefing bei der Nacht als ausgelassenen
Schritt, nicht unter dem, was auf die Person wartet: Es gibt nichts freizugeben. Er sieht höchstens einmal in 20
Stunden nach, ab der Zeit in `organization_members.briefed_at`.


Integrierte Google-, Microsoft-, Slack- und IMAP-Verbindungen funktionieren auch hier. [Integrierte Integrationen](integrations.md) beschreibt Einrichtung, Kontowahl, Capabilities, Workflow-Operationen, Wissenssynchronisierung und dauerhafte Änderungscursor.

## Genehmigungsgruppen { #approval-groups }

Workflow-Schritte für menschliche Genehmigungen und MCP-Aufrufe können Personen, Organisationsgruppen oder beide nennen. Eine berechtigte Person entscheidet und benötigt unabhängig davon `approvals:decide`. Sind weder Personen noch Gruppen konfiguriert, gilt die bisherige berechtigungsbasierte Regel. Eine konfigurierte leere oder gelöschte Gruppe öffnet den Zugriff niemals für alle.

Gruppenmitgliedschaft und aktives Konto werden bei der Entscheidung geprüft. Benachrichtigungen ermitteln berechtigte Mitglieder beim Erstellen der Anfrage und entfernen Überschneidungen mit genannten Personen. Ein späterer Beitritt kann die Entscheidung ohne erneute Benachrichtigung erlauben; Austritt oder Berechtigungsverlust entzieht sie.

Agent-Benachrichtigungen für Genehmigungen, Budget und Verbrauch unterstützen Gruppen als ausgewählte Empfänger. Sie steuern nur Benachrichtigungen und erteilen oder beschränken keine Entscheidungsrechte. Persönliche Benachrichtigungseinstellungen gelten weiterhin.
