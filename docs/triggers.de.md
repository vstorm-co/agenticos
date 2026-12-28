---
source_sha: "d663caf7b0c5"
---

# Einen Event-Trigger einrichten { #setting-up-an-event-trigger }

Ein **Event-Trigger** löst einen Agent aus, wenn woanders etwas passiert.

Es gibt zwei Wege, auf denen das bei uns ankommt, und welchen eine Quelle nutzt,
ist die Sache der Quelle und nicht Ihre:

- **Geschoben.** Ein Provider schickt per POST eine authentifizierte Payload: **GitHub**,
  **HubSpot**, **Zendesk**, **Linear** oder alles, was authentifiziertes JSON senden kann (die
  Quelle **API**).
- **Abgefragt.** Die Plattform liest ein verbundenes Konto nach einem Zeitplan: die
  Postfächer (**Gmail**, **Outlook**), die Dateien (**Google Drive**, **OneDrive &
  SharePoint**) und die Kalender (**Google Calendar**, **Outlook Calendar**). Es
  wird nichts an uns gepostet, es gibt also keine URL zu konfigurieren und kein
  Secret zu verwahren. Sie verbinden das Konto, und das ist die gesamte
  Einrichtung.

[Konzepte](concepts.md#trigger) behandelt, was ein Trigger _ist_ und wie sich ein
ausgelöster Run verhält; [Governance](governance.md) behandelt, was er ausgibt
und wie eine Ablehnung behandelt wird.

Diese Seite ist das, was Sie als Nächstes tun: wie Sie einen echten Provider auf
den Webhook zeigen lassen, was die Zustellung enthalten muss und wie Sie das
Ganze von einem Laptop aus testen.

!!! tip "Wenn Sie nur die Uhr brauchen, wollen Sie einen Schedule"

    Kein Webhook, kein Secret, kein zu konfigurierender Provider.

    Beide Arten können von einem vorbereiteten **Template** ausgehen
    (`GET /trigger-templates`). Ein Schedule-Template — "fasse jeden Werktagmorgen
    meine offenen Pull Requests zusammen" — füllt den Prompt und einen vernünftigen
    Takt vor. Ein Event-Template — "triagiere das neue Issue", "entwirf eine Antwort
    auf die E-Mail" — füllt den Prompt am Nachrichtenschritt seiner eigenen Quelle
    vor. Keines beginnt bei einem leeren Feld.

## Die Zeitzone eines Zeitplans { #a-schedules-time-zone }

Ein Zeitplan auf eine Uhrzeit - täglich um 09:00, werktags um 08:30 - wird in
einer **Zeitzone** gelesen, einem IANA-Namen wie `Europe/Warsaw`. Ein neuer
übernimmt Ihre, aus der Zeitzone Ihres Kontos, sofern das Formular oder die API
keine andere nennt (`time_zone`). Er behält seine Stunde über die Zeitumstellung:
"täglich um 09:00" in Warschau ist im Winter 08:00 UTC und im Sommer 07:00 UTC,
und der Run wandert mit. Ein Zeitplan, der gespeichert wurde, bevor Zeitpläne
Zeitzonen hatten, wird wie immer in UTC gelesen, bis jemand ihm eine Zone wählt.
Ein Intervall-Zeitplan hat keine Uhrzeit und keine Zone.

## Rohe Cron-Ausdrücke { #raw-cron-expressions }

Neue und ausdrücklich bearbeitete Zeitpläne verwenden fünf Felder nach croniter 7.
Ein Schritt ab dem Feldmaximum wählt nur diesen Wert: `59/15 * * * *` bedeutet
Minute 59, während `*/15 * * * *` alle 15 Minuten bedeutet. Verwenden Sie die zweite Form für Wiederholungen.

Die Migration `0376_croniter7_schedules.py` schreibt bestehende Schritte ab dem
Maximum so um, dass ihr bisheriger Rhythmus erhalten bleibt. Das umfasst Routinen,
Workflow-Exposures, gespeicherte Workflow-Graphen und Eval-Suites. Zeitzonen und
anstehende nächste Ausführungen bleiben erhalten. Stoppen Sie vorher alte API und
Worker. Ein nicht darstellbarer ausführbarer Zeitplan bricht die Transaktion mit
Angabe seiner Zeile ab; korrigieren Sie ihn vor dem nächsten Versuch. Unfertige
Entwürfe bleiben bearbeitbar. Beim Downgrade werden neue Maximum-Schritte als
Einzelwerte gespeichert. Nicht existierende Uhrzeiten bei Zeitumstellungen werden übersprungen.

## Ein Zeitplan, dessen letzter Run noch läuft { #a-schedule-whose-last-run-is-still-going }

Ein Zeitplan kann fällig werden, während der Run, den er beim letzten Mal
ausgelöst hat, noch läuft - ein nächtlicher Sync, der länger dauert als eine
Nacht, oder einer, der an einer Freigabe hängt, über die niemand entschieden
hat. **Wenn der vorige Lauf noch läuft** (If the previous run is still going) im Formular des Zeitplans,
`overlap` in der API, entscheidet, was geschieht:

| Option               | `overlap`         | Was es tut                                                                                                                       |
| -------------------- | ----------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| Skip this run        | `skip` (Standard) | Das Vorkommen verfällt, und der Zeitplan wartet auf seinen nächsten Termin. Ein langsamer Agent läuft so oft, wie er fertig wird |
| Run when it finishes | `queue`           | Er löst einmal aus, sobald der vorige Run endet, egal wie viele Vorkommen vergangen sind                                         |
| Run anyway           | `allow`           | Er löst pünktlich aus, in dasselbe Run-Log, zwei Runs überlappen sich also, und beide werden bezahlt                             |

Ein Event-Trigger hat keine solche Einstellung: Jede Zustellung ist ein eigenes
Auslösen.

Alles Weitere unten gilt dem Event-Fall.

## Wohin die Antwort geht und wann eine Routine endet { #answers-and-ends }

Jeder Lauf wird im Ausführungsprotokoll des Triggers festgehalten. `answer_to` sagt, wohin die Antwort
zusätzlich an die Person geht, die ihn angelegt hat (#2575): `primary`, der Standard, ist ihre eigene
Unterhaltung mit dem Agenten, sodass alles, was er ihr sagt, an einem Ort steht; `conversation` ist einer
ihrer anderen Chats (`delivery_conversation_id`), für eine in diesem Chat angelegte Routine, oder ein [Raum](console.md#room-work), in dem sie ist; `run_log`
postet sonst nirgends.

Öffnet eine Routine, die in einem privaten Chat in einer Chat-App angelegt wurde, für jeden
Lauf einen neuen Chat (`chat_mode=per_run`), postet der Bot jede Antwort auch in diesen Chat (siehe
[Routine-Antworten in einem privaten Chat](channels.md#routine-answers-in-a-private-chat)); der Status
lautet `pending`, bis sie gesendet ist.

Nur ein abgeschlossener Lauf mit Antwort wird zugestellt, und eine Zustellung, die
nicht ankommen kann - der Chat wurde gelöscht - lässt den Lauf im Protokoll, statt ihn scheitern zu lassen.
Ein Chat, der nicht dem Aufrufer gehört, ist ein 404, und wenn jemand anderes als der Ersteller ändert,
wohin die Antwort geht, endet das Handeln des Triggers als Ersteller, weil es entscheidet, wer liest, was
die Verbindungen des Erstellers geliefert haben.

`ends_at` stoppt eine Routine von selbst, für „behalte das bis Freitag im Auge". Der erste danach fällige
Lauf pausiert den Trigger, statt ihn auszuführen, und hält `ended` im Audit-Trail fest; ein bereits
vergangenes Ende wird abgelehnt. Zum Fortsetzen braucht es ein späteres `ends_at` oder keines.

`monthly_budget_usd` gibt einer Routine ein eigenes Limit: was die von ihr gestarteten Läufe in einem
Kalendermonat kosten dürfen. Ist es aufgebraucht, werden ihre Läufe übersprungen, bevor ein Run geöffnet
wird, die Routine wird als wegen ihres Budgets pausiert angezeigt und startet am Ersten neu, ohne dass man
etwas fortsetzen muss. Es verengt nur die Limits des Agenten und der Organisation. Ein Lauf, der beim
Überschreiten schon läuft, wird beendet, denn das Limit gilt dem Ausgegebenen, nicht einer Prognose.

Eine an einer Genehmigung geparkte Auslösung hat ihre Fortsetzung noch nicht begonnen: Wird sie
genehmigt, nachdem der Monat der Routine aufgebraucht ist, endet sie mit `budget_exceeded`, ohne das
Modell aufzurufen.

## Wo sie im Produkt liegen, und wie man sie nennt { #where-they-live-in-the-product-and-what-to-call-them }

**Routinen** (Routines) ist der Oberbegriff - die Navigation, die Seite, das eigene Panel des
Agents, die Chat-Seitenleiste und die Dashboard-Karte verwenden alle dieses eine
Wort, eine Person trifft also überall auf dasselbe Substantiv, wo immer sie
ankommt. Die beiden Familien darunter bleiben unterschieden, weil sie sich
unterschiedlich verhalten: ein **Schedule** löst nach der Uhr aus, ein **Trigger**
löst bei einer Ankunft aus. Was sich nicht unterscheiden durfte, war der
Oberbegriff, und so kam es, dass die Navigation "Routines" über einem Panel mit
der Überschrift "Schedules & triggers" sagte (#594).

Vier Oberflächen, eine Liste:

| Wo                                                  | Wofür es da ist                                                                                                                                    |
| --------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Routinen** (`/routines`)                          | Jede Routine der Organisation, und die beiden Wege, eine zu beginnen                                                                               |
| Der Tab **Verfügbarkeit** (Availability) eines Agents               | Nur die dieses Agents, neben der Stelle, an der seine Exposure konfiguriert wird                                                                   |
| Der Abschnitt Routines in der **Chat**-Seitenleiste | Was der Agent, mit dem Sie sprechen, von sich aus tut                                                                                              |
| Die Dashboard-Karte **Routinen**                    | Die nächsten zuerst, mit dem Ausgang der letzten Auslösung - eine Routine, die stündlich fehlschlägt, ist sonst nirgends auf dieser Seite sichtbar |

Die Dashboard-Karte lässt sich über `Customize` hinzufügen und liegt in der
Standardanordnung unter **Braucht Aufmerksamkeit** (Needs attention). Sie liest dieselbe organisationsweite
Liste, wer also die Agents sehen darf, sieht ihre Routinen; Ausgang und Kosten in
jeder Zeile brauchen `runs:view` und fehlen ohne es schlicht.

## Eine Routine pausieren und archivieren { #pausing-and-archiving }

Eine Routine, die nicht läuft, ist in einem von zwei Zuständen, und beide bedeuten etwas anderes.

**Pausiert** ist vorübergehend. Die Routine bleibt mit dem Badge **Pausiert** in der Liste, und eine
Ereignisroutine behält ihren Webhook beim Anbieter, sodass Fortsetzen ein Klick ist. Eine Person
pausiert eine Routine, und die Plattform pausiert sie selbst nach wiederholten Fehlern, an ihrem
Enddatum oder wenn ihr Ersteller den Agent nicht mehr ausführen darf.

**Archiviert** heißt, sie wird nicht mehr gebraucht. Die Routine hält an, verschwindet aus der
Standardliste (der Filter **Archiviert** auf der Seite Routinen und **Archivierte anzeigen** im Panel
des Agents zeigen sie wieder an), und ein automatisch registrierter Webhook wird beim Anbieter
entfernt. Nichts wird gelöscht: ihre Runs, ihr Run-Log, ihr Secret und ihre Konfiguration bleiben.
Eine archivierte Routine lässt sich weder bearbeiten noch sofort ausführen; zuerst wiederherstellen.
Beobachtungen (Watches) werden genauso archiviert.

**Wiederherstellen** bringt sie pausiert zurück, nie laufend, damit jemand sie bewusst einschaltet.
Das Wiederherstellen setzt den Fehlerzähler zurück und startet ihr Monatsbudget neu: Ausgaben vor der
Archivierung zählen nicht mehr für den Monat, in dem sie zurückkommt. Ein Webhook, den die
Archivierung entfernt hat, wird erneut registriert; lehnt der Anbieter ab, fällt die Routine auf
manuelle Zustellung zurück und zeigt die URL zum Einfügen.

Archivieren oder wiederherstellen darf, wer die Routine pausieren oder fortsetzen darf: ihr Ersteller
oder jeder mit `agents:edit` auf dem Agent. Eine Beobachtung archiviert die Person, der sie gehört.
Die API ist `POST /agents/{agent_id}/triggers/{trigger_id}/archive` und `/unarchive` sowie
`POST /me/watches/{watch_id}/archive` und `/unarchive`; die Listen lassen archivierte Zeilen weg,
außer sie werden mit `include_archived=true` angefragt.

Die Datenbank hält fest, wann jede Routine und jede Beobachtung zuletzt angehalten wurde
(`paused_at`), gleich was sie angehalten hat.

Das Archivieren eines Agents archiviert auch seine Routinen und Beobachtungen, und sein Wiederherstellen
bringt sie pausiert zurück; siehe [Einen Agent archivieren](concepts.md#archiving-an-agent).

Eine Routine lässt sich über das Übertragen-Symbol in ihrer Zeile an ein anderes Mitglied übergeben,
das ihren Agent ausführen darf. Eine, die als ihr Ersteller handelte, tut das nicht mehr: **Als ich
ausführen** wird ausgeschaltet, was sie auf dem Computer oder im Chat des Erstellers erreichte, fällt
weg, und sie wird pausiert, bis der neue Eigentümer prüft, worauf sie zugreifen darf. Ebenso jede andere Routine, denn ihre Prüfung war die Zustimmung des bisherigen Erstellers. Sie zurückzugeben schaltet **Als ich ausführen**
nicht wieder ein; siehe [Den Eigentümer ändern](permissions.md#changing-the-owner).

## Aufräumen bei Routinen { #housekeeping }

[Aufräumen](governance.md#housekeeping) schlägt vor, was mit einer Routine geschehen soll, die
offenbar niemand braucht: eine pausieren oder archivieren, deren Ergebnisse niemand liest, eine lange
pausierte archivieren, eine lange archivierte löschen, und eine seltener ausführen, die viel öfter
läuft, als ihre Ergebnisse gelesen werden, oder die immer dieselbe Antwort gibt.

Ein Vorschlag erscheint in der Zeile der Routine als Badge mit dem Grund. Sein Menü **Prüfen**
enthält die eigenen Aktionen der Zeile für diesen Grund - **Häufigkeit ändern** öffnet den
Zeitplan-Editor mit dem vorgeschlagenen Takt, **Nur von Hand ausführen** pausiert die Routine, **In
eine Beobachtung umwandeln** öffnet eine neue Beobachtung mit der Aufgabe der Routine und einem
passenden Intervall und pausiert die Routine, sobald die Beobachtung angelegt ist, und **Löschen**
fragt nach einer Bestätigung - sowie zwei, die jeder Vorschlag hat: **Behalten** und **Später
erinnern**.

Das Menü sieht nur, wer auf die Routine einwirken darf, und die geschätzte Ersparnis nur, wer
Ausgaben sehen darf. **In eine Beobachtung umwandeln** erscheint nur, wenn die Organisation
Beobachtungen eingeschaltet hat und Sie eine eigene Verbindung zum Beobachten haben.

Ein Banner über der Liste zählt die Routinen, die auf Prüfung warten, und seit wann, und zeigt jemandem,
der Ausgaben sehen darf, ungefähr, was es im Monat wert ist, sich um sie zu kümmern. **Prüfen** öffnet
den Filter **Zu prüfen**, der nur sie auflistet. Wer das Banner schließt, blendet es in diesem Browser
aus, bis der nächtliche Durchlauf einen neuen Vorschlag erzeugt.

Das Lauf-Panel jeder Routine hat eine
Karte **Nutzung**: wann und von wem ihre Ergebnisse zuletzt gelesen wurden, an wie vielen von 60 Tagen
sie gelesen wurden, wie oft sie lief und was das in 30 Tagen kostete, das Behalten, das ihre
Vorschläge zurückhält, und den Vorschlag zur Routine mit seinem Menü **Prüfen**. Der
Einstellungsdialog einer Beobachtung hat dieselbe Karte für die Beobachtung. Die Liste der Runs im Panel braucht `runs:view`: ohne diese Berechtigung behält das Panel die Karte und
sagt, dass die Runs der Routine nicht für Sie sichtbar sind, wie auch, wenn der Server das Lesen verweigert.

Hat die Organisation [das automatische Pausieren](governance.md#housekeeping-auto-pause)
eingeschaltet, zeigt eine Routine, deren Ergebnisse niemand liest, den Tag, an dem das Aufräumen sie
pausiert, mit **Behalten** und **Jetzt pausieren**. Nach der Pause sagt ihre Zeile, dass das
Aufräumen sie pausiert hat, bis jemand sie fortsetzt.

**Run now** funktioniert bei einer pausierten Routine: Sie läuft einmal und bleibt pausiert, sodass
eine Routine, die Sie nur von Hand ausführen, einen Klick entfernt bleibt. Es gelten die Regeln fürs
Fortsetzen: Eine pausierte Routine, die als ihre erstellende Person handelt, führt nur diese Person
von Hand aus, und eine, die sich nach wiederholten Fehlschlägen selbst gestoppt hat oder auf die
Prüfung ihrer Quellen wartet, läuft erst nach dem Fortsetzen wieder. Ebenso eine, die eingerichtet
wurde, bevor ihre erstellende Person ihre Adresse bestätigt hat, bis diese sie in dieser Prüfung
wieder einschaltet. Eine archivierte Routine lässt sich erst ausführen, wenn sie wiederhergestellt
ist.

## Wiederverwendbare Ereignisquellen { #reusable-event-sources }

Öffnen Sie **Ereignisquellen (Event sources)** unter **Erstellen und verwalten (Build & manage)** in der Seitenleiste. Die Verwaltung unter `/event-sources` ist auch in der Quellenauswahl von Routinen und Workflows verlinkt.

Fügen Sie Ihrem Dashboard das Widget **Ereignisquellen** hinzu. Es zeigt, wie viele der für Sie sichtbaren Quellen aktiv oder pausiert sind.

Öffnen Sie **Ereignisquellen**, oder wählen Sie **Vorhandene auswählen / Neu erstellen** im Webhook-Editor einer Routine oder eines Workflows. Jede Quelle hat eigene Zugangsdaten, eine Provider-Konfiguration und genau eine Zustellungs-URL: `{PUBLIC_BASE_URL}{API_V1_STR}/webhooks/{source_id}`. Dabei ist `source_id` die UUID der Quelle. Kopieren Sie diese URL aus der Konsole. Sie ist unabhängig vom Provider und davon, welche Workflows die Quelle abonnieren.

`API_V1_STR` ist standardmäßig `/api/v1`. Bei der Einstellung `/custom/v2` empfängt die Quelle Ereignisse unter `/custom/v2/webhooks/{source_id}`. Ein abschließender Schrägstrich in `PUBLIC_BASE_URL` wird vor dem Anhängen des Präfixes entfernt.

Absender senden POST-Anfragen an die Quelle, nicht an einzelne Workflows oder direkte Routinen-Trigger. Mehrere Routinen und veröffentlichte Workflow-Einstiege können die Quelle abonnieren. Filter, Ausführungsidentität, Berechtigungen, Einwilligungen und Budgets bleiben pro Ziel erhalten.

Verwenden Sie die separate Verwaltungs-API unter `{API_V1_STR}/event-sources`, um Quellen zu konfigurieren, nicht um Ereignisse zuzustellen. Die Verwaltungs-API erfordert eine Authentifizierung.

!!! warning "Vorhandene Absender-URLs aktualisieren"

    Die bisherige URL `{API_V1_STR}/webhooks/sources/{source_id}` entfällt ohne Alias oder Weiterleitung. Stellen Sie die Absender beim Umstieg auf `{API_V1_STR}/webhooks/{source_id}` um und passen Sie pfadbasierte Ingress-Regeln gleichzeitig an. Bestehende Quellen-IDs und Abonnements bleiben unverändert. Senden Sie ein neues signiertes Ereignis über den öffentlichen Ingress und prüfen Sie `202 Accepted` (`200 OK` bei Linear) sowie den Start eines abonnierten Workflows.

Quellen sind standardmäßig **Privat**. **Organisation** gibt eine Quelle gemäß den Organisationsberechtigungen frei. Mit dem Leserecht sehen Sie die Konfiguration. Mit dem Nutzungsrecht können Sie eingehende Ereignisdaten vor der Filterung durch die Abonnenten einsehen, auch ohne Routine oder Workflow. Nur wer den Empfang gestartet hat und die Quelle weiterhin nutzen darf, kann das Beispiel abrufen. Zum Verknüpfen müssen Sie das Ziel auch bearbeiten und ausführen dürfen. Worker prüfen die Rechte vor der Ausführung erneut.

Wählen Sie GitHub, Linear, HubSpot oder Zendesk für die jeweilige Provider-Prüfung, oder **Benutzerdefinierter Webhook** für eine der folgenden Methoden. Die Registrierung bleibt manuell: Kopieren Sie die Quellen-URL in die Provider-Konfiguration.

| Benutzerdefinierte Authentifizierung | Konfiguration |
| --- | --- |
| Benutzerdefinierter HMAC | SHA-256, Headername, optionales Signaturpräfix und Hex-, Base64- oder Base64url-Kodierung; die bisherige Zeitstempelsignatur ist ebenfalls verfügbar |
| Basic Auth | Benutzername und Passwort |
| API-Schlüssel | Headername, geheimer Schlüssel und optionales Präfix |
| Standard Webhooks | Symmetrische `v1`-Signaturen über ID, Zeitstempel und Body; Signaturlisten, fünf Minuten Zeitstempeltoleranz und Base64-kodierte Schlüssel mit 24–64 Byte |

Wählen Sie im Quellenformular einen organisationsweit sichtbaren Vault-Schlüssel oder erstellen Sie ihn direkt dort. Die Quelle speichert `credentials.vault_secret_id`, keine Kopie des Werts. HMAC-, API-Schlüssel- und Provider-Authentifizierung verwenden `api_key`; eingehende Basic Auth verwendet `webhook_credentials` mit Benutzername und Passwort. Kombinieren Sie `vault_secret_id` nicht mit direkt übergebenen Feldern `secret`, `username` oder `password`. Die Bindung erfordert `secrets:view`; persönliche, organisationsfremde und inkompatible Geheimnisse werden abgelehnt.

Jeder eingehende Webhook liest den aktuellen Vault-Wert erneut. Rotieren Sie den Schlüssel im Vault, ohne jede darauf verweisende Quelle erneut zu speichern. Ein gelöschter Schlüssel oder entzogene Organisationssichtbarkeit verhindert die Authentifizierung; die Quelle greift nicht auf eine ältere Zugangsdatenkopie zurück. Bestehende direkt per API übergebene und automatisch erzeugte Quellenzugangsdaten bleiben kompatibel.

Senden Sie per POST ein JSON-Objekt; die bisherige Anpassung für HubSpot-Stapel bleibt erhalten. Die Quelle prüft Signaturen anhand des unveränderten Request-Body, bevor sie das JSON parst. Zugangsdaten werden nur geschrieben und im Organisations-Vault gespeichert. Bewahren Sie sie im Vault oder an der Quelle auf, niemals in einer Workflow-Definition oder einem Beispiel. Provider-Zustellungs-IDs oder ein konfigurierter Zustellungs-ID-Header erkennen Wiederholungen. Basic-Auth- und API-Schlüssel-Zugangsdaten sind keine Ereignis-IDs. Ohne Ereignis-ID können Wiederholungen zusätzliche Läufe starten.

Eine authentifizierte Zustellung und ihre Versandaufträge werden gemeinsam gespeichert, bevor die Quelle den Empfang bestätigt. Fehler eines Abonnenten beeinflussen andere nicht. Bei vorübergehenden Raten- oder Kapazitätsgrenzen eines Abonnenten versucht der Worker die Zustellung erneut. Für ein eingereihtes Ereignis gilt nur die beim Empfang erteilte Quellenfreigabe der Routine. Ein Quellenwechsel pausiert die Routine. Vor dem Fortsetzen muss die Person, der die Routine gehört, die neue Quelle prüfen.

Eine gemeinsame URL bestätigt den dauerhaften Empfang asynchron mit `202 Accepted` (bei Linear mit `200 OK`) und liefert keine benutzerdefinierte Workflow-Antwort. Ein Workflow mit gemeinsamer Quelle darf **Auf Webhook antworten** nicht erreichen. Dedizierte Workflow-Endpunkte behalten synchrone Antworten.

**Quelle pausieren** verhindert den Start von Abonnenten für neue Zustellungen. Eine pausierte Quelle prüft und speichert weiterhin jede Zustellung. Eine laufende Erfassung empfängt sie ebenfalls. Das Pausieren einer Routine oder eines Workflows betrifft nur dieses Ziel. Die Nutzdaten abgeschlossener Zustellungen folgen der Aufbewahrungsregel für Hintergrundjobs.

Wählen Sie bei einer Quelle **Abonnenten**, um zu sehen, welche Routinen und Workflows sie verwenden. Wählen Sie einen Eintrag mit Namen, um die Routine oder den Workflow direkt zu öffnen. Abonnenten, für die Sie kein Leserecht haben, erscheinen als privat, ohne Namen oder Link. Trennen Sie alle Abonnenten, bevor Sie die Quelle löschen.

Wählen Sie in der Zeile einer Quelle **Letzte Zustellungen (Recent deliveries)**, um bis zu 20 angenommene Zustellungen zu sehen, die neueste zuerst. Jeder Eintrag zeigt die Empfangszeit, eine interne Empfangs-ID und die Anzahl der Weiterleitungen je Status: ausstehend, weitergeleitet, übersprungen oder fehlgeschlagen. **Weitergeleitet (Handed off)** bedeutet, dass ein Abonnent das Ereignis angenommen hat, nicht dass sein Run erfolgreich war. Abgelehnte Anfragen werden nicht aufgezeichnet. Doppelte Anfragen erzeugen keinen zusätzlichen Empfangsbeleg.

Wenn Sie die Quelle nutzen dürfen, wählen Sie neben einem Empfangsbeleg **Prüfen (Inspect)**. Unter **Anfrage (Request)** sehen Sie die Methode `POST` und bei GitHub-Zustellungen den Header `X-GitHub-Event`, solange er noch gespeichert ist. Der Inhalt liegt als normalisiertes JSON vor, nicht in Form der ursprünglichen Anfragebytes. Authentifizierungs-Header und vom Absender gelieferte Deduplizierungs-IDs werden nicht angezeigt. Nach der Bereinigung bleibt der Empfangsbeleg erhalten, aber Inhalt und Ereignis-Header sind nicht mehr abrufbar.

Unter **Antwort (Response)** sehen Sie die Empfangsbestätigung des Endpunkts: `202 Accepted` (bei Linear `200 OK`) mit `content-length: 0` und leerem Inhalt. Die Ansicht zeigt weder Proxy-Header noch das Ergebnis der Routine oder des Workflows. Der **Weiterleitungsstatus (Dispatch outcomes)** zeigt pro Weiterleitung den Status sowie gegebenenfalls Fehlercode und Abschlusszeitpunkt, ohne den Abonnenten zu nennen. Sie können in dieser Ansicht kein Ereignis erneut zustellen.

### Auf der Live-URL auf ein Ereignis warten { #listen-on-the-live-url }

Wählen Sie an der Quelle oder im Webhook-Editor **Auf Ereignis warten** und senden Sie innerhalb von zwei Minuten ein authentifiziertes Ereignis an die angezeigte Live-URL. Das nächste Ereignis wird als Beispiel erfasst, ohne den Versand zu unterbrechen: **aktive Abonnenten werden weiter ausgeführt**. Die Erfassung startet keinen zusätzlichen Lauf. Das Beispiel bleibt zehn Minuten erhalten und unterliegt dem bisherigen 64-KB-Pin-Limit. Fehler, Übergröße oder Ablauf beeinflussen die Live-Verarbeitung nicht.

Im Workflow-Editor können Sie alternativ Beispiel-JSON einfügen. Beispiele sind weder zum Speichern einer Routine noch zum Veröffentlichen eines Workflows erforderlich. Workflow-Beispiele verwenden weiterhin `{body, delivery_id}`, Pins, Bindings und Schritttests. Wählen Sie bei mehreren Triggern den gewünschten Webhook-Einstieg; es gibt keine zusätzliche Payload-Transformation. Siehe [Workflows](workflows.md#reusable-webhook-sources).

## Die Mechanik, einmal { #the-mechanism-once }

Ein dedizierter Event-Trigger verwendet zwei Dinge: eine **Webhook-URL** und ein
**Signatur-Secret**. Ein Provider schickt seine Payload per POST an die URL und
signiert die Anfrage; die Plattform berechnet die Signatur neu und löst den Agent
nur aus, wenn beide übereinstimmen.

```mermaid
flowchart TD
    P[A provider, or your own script] -->|POST + signature header| W["/api/v1/webhooks/triggers/{source}/{id}"]
    W --> V{signature verifies?}
    V -->|no| R403["403 - refused before the runner"]
    V -->|yes| J{a JSON object?}
    J -->|no| R400["400"]
    J -->|yes| F{trigger active,<br/>filter matches?}
    F -->|no| R202["202, or 200 for Linear - nothing to do"]
    F -->|yes| SUB["queue a fire-trigger job"]
    SUB --> R202b["202, or 200 for Linear - accepted, not finished"]
    SUB -.->|later, in the worker| RUN[the agent runs, spending the org's budget]
```

- **Die URL** wird auf der einen öffentlichen Adresse des Deployments
  (`PUBLIC_BASE_URL`) gebaut, nicht auf dem Origin des Dashboards - der Webhook
  wird vom API-Host ausgeliefert, der meist ein anderer Origin als die UI ist. Ihre
  Form ist:

  ```
  {PUBLIC_BASE_URL}/api/v1/webhooks/triggers/{source}/{trigger_id}
  ```

  `source` ist `github`, `hubspot`, `zendesk`, `linear` oder `webhook` (der Leitungsname der
  Quelle API); `trigger_id` ist eine nicht erratbare UUID. Der Dialog füllt das für
  Sie aus - kopieren Sie sie, bauen Sie sie nicht von Hand. **Eine abgefragte
  Quelle hat keine URL**: sie hat keine Eingangstür, und ein POST, der sie nennt,
  wird wie jede Zustellung beantwortet, bei der nichts zu tun ist.

- **Die Signatur** ist ein `HMAC-SHA256` mit dem Signatur-Secret als Schlüssel,
  im Schema des jeweiligen Providers:

  | Quelle    | Header                        | Was signiert wird                                                                               |
  | --------- | ----------------------------- | ----------------------------------------------------------------------------------------------- |
  | `github`  | `X-Hub-Signature-256`         | Der rohe Body, `sha256=<hex>`                                                                   |
  | `webhook` | `X-Signature-256`             | Der rohe Body, `sha256=<hex>` - oder Zeit und Body, siehe [unten](#signing-a-delivery-yourself) |
  | `hubspot` | `X-HubSpot-Signature-v3`      | Methode, URL, Body und `X-HubSpot-Request-Timestamp`, base64                                    |
  | `linear` | `Linear-Signature` | Der rohe Body, hex HMAC-SHA256 |
  | `zendesk` | `X-Zendesk-Webhook-Signature` | `X-Zendesk-Webhook-Signature-Timestamp` und der Body, base64                                    |

  GitHub, HubSpot, Zendesk und Linear signieren ihre Zustellungen selbst, Sie geben dem
  Provider also das Secret oder verwenden das von ihm ausgestellte, und er signiert.
  Die Quelle API verwendet standardmäßig das Schema von
  GitHub unter `X-Signature-256`, das setzen muss, was immer Sie auf die URL
  richten. Eine **abgefragte** Quelle signiert nichts und hält kein Secret: sie
  wurde nicht adressiert, sondern gelesen, und die eigene OAuth-Zustimmung des
  Kontos hat das Lesen autorisiert.

Der generische `webhook` verwendet standardmäßig die obige Signatur. Wählen Sie in der Konsole beim Erstellen oder Bearbeiten eines API-Triggers das Signaturverfahren und den Header. Über die API setzt `event_config` mit `{"signature_scheme":"hmac-sha256-base64","signature_header":"X-Shopify-Hmac-Sha256"}` das Shopify-Verfahren; für Hookdecks Standardsignatur dient `X-Hookdeck-Signature`. `hmac-sha256-hex` erwartet einen Hex-Digest ohne Präfix. Beide signieren den unveränderten Body und benötigen das Secret des Providers als `event_secret`; Headernamen unterscheiden keine Groß- und Kleinschreibung.

Diese Verfahren authentifizieren keinen Zeitstempel; abgefangene Anfragen sind erneut abspielbar. Der generische Delivery-ID-Header ist nicht signiert und lässt sich ändern. Filtern Sie beim Provider und verwenden Sie eine eigene Integration, wenn dessen Vertrag Zeitstempelprüfungen, einen anderen Erfolgsstatus oder ein anderes Signaturverfahren verlangt. Insbesondere implementieren diese Optionen nicht den Linear-Webhook-Vertrag.

Shopify und Hookdeck senden normalerweise kein `X-Delivery-ID`; Wiederholungen können daher erneut auslösen. Ihre eigenen Delivery-IDs prüft dieser Trigger nicht. Body-Signaturen binden weder Ziel-URL noch Provider-Header: Verwenden Sie für jede Vertrauensgrenze ein eigenes Secret und verlassen Sie sich zur Autorisierung nicht auf unsignierte Shop- oder Topic-Header. Shopifys App-Secret kann für mehrere Shops gelten; verwenden Sie diesen Modus nicht, wenn die Signatur den Shop oder das Abonnement nachweisen muss.

Rotate erzeugt ein neues AgenticOS-Secret; ein vom Provider ausgestellter Ersatz lässt sich nicht einsetzen. Erstellen Sie bei einem Provider-Secret einen neuen Trigger und ändern Sie nach dem Secret-Wechsel die URL beim Provider. Hookdecks zweite Signatur bei verzögerter Rotation wird nicht geprüft.

!!! danger "Die Signatur ist keine Zierde"

    Ohne sie ist die URL das Einzige zwischen einer fremden Person und dem
    Modellbudget Ihrer Organisation - und URLs sickern durch: in Logs, in die
    Zustellhistorie eines Providers, in einen Screenshot in einem Support-Ticket.
    Wer die URL hat, könnte den Agent nach Belieben auslösen und gegen Ihre
    Obergrenzen ausgeben. Das Secret ist das, was eine Zustellung *authentisch*
    macht statt bloß *korrekt adressiert*.

Eine Anfrage, deren Signatur sich nicht verifizieren lässt, wird mit einer `403`
abgelehnt, bevor der Runner überhaupt erreicht wird; das Secret ist im
[Vault](secrets.md) versiegelt und taucht in keinem Read, keiner Auflistung und
nicht in der URL auf.

Für Linear ist der Erfolgsstatus `200`, auch wenn der Filter nichts trifft.

!!! info "Die `202` bedeutet angenommen, nicht fertig"

    Eine passende Zustellung wird in der eigenen Transaktion der Anfrage als
    `fire-trigger`-Job eingereiht, und der Agent läuft im Worker, der Provider
    bekommt seine Antwort also nach einem Insert, statt ein Modell abzuwarten. Lesen Sie
    eine `202` nicht als "der Agent hat geantwortet" - lesen Sie dafür den Run in
    **Aktivität** (Activity).

Eine verifizierte Zustellung, für die es nichts zu tun gibt - ein inaktiver
Trigger, oder eine Payload, auf die der Filter nicht passt - antwortet mit demselben
Erfolgsstatus wie eine auslösende, das Secret zu halten sagt Ihnen also nichts darüber,
welche Trigger es gibt. Ein Body, der kein JSON-Objekt ist, ergibt `400`
(HubSpot akzeptiert ein Array); Linear lehnt ungültige Bodys mit `403` ab.

**Ein Trigger löst höchstens 60 Mal pro Minute aus.** Eine verifizierte
Zustellung darüber wird mit `429` und `Retry-After` abgelehnt. Der Provider kann
sie nach der Minute erneut versuchen, sofern die Signatur noch aktuell ist. Gezählt wird
erst, wenn die Signatur stimmt, niemand ohne das Secret kann das Kontingent also
aufbrauchen - und es ist das, was ein geleaktes Secret oder ein Relay in einer
Schleife davon abhält, das Budget an einem Nachmittag auszugeben.

**Ereigniswerte werden als Daten behandelt.** Standardmäßig enthält die
Nachricht des Runs Ihren Prompt und anschließend das Ereignis in einem
`<event_content>`-Block. Ein Issue, eine E-Mail oder einen Dateinamen schreibt
der Absender. Ein Satz darin, der wie ein Befehl klingt, bleibt Teil des
Ereignisses.

Öffnen Sie beim Erstellen oder Bearbeiten einer Ereignisroutine unter
**Nachricht** den Abschnitt **Ereignisfelder**. Wählen Sie **Oder JSON-Beispiel
einfügen** oder bei einer wiederverwendbaren Webhook-Quelle **Auf Ereignis
warten**. Verwenden Sie bei abgefragten Ereignissen ein Beispiel für die Daten,
die der Connector an die Routine liefert. Setzen Sie den Cursor in die
Nachricht oder markieren Sie Text, den Sie ersetzen möchten. Wählen Sie dann
ein Feld. Der Editor fügt eine Referenz wie `{{ issue.title }}` ein und
aktiviert **Ereignisfelder in der Nachricht verwenden**.

Aktivieren Sie **Ereignisfelder in der Nachricht verwenden**, um Referenzen
direkt einzugeben. Verwenden Sie einen Index für Arrays, etwa
`{{ items[0].name }}`, und Anführungszeichen für wörtliche Schlüssel, etwa
`{{ issue["short title"] }}`. Eine Nachricht kann bis zu 20 Referenzen
enthalten. Sie können dasselbe Feld mehrmals verwenden. Deaktivieren Sie
**Ereignisfelder in der Nachricht verwenden**, um doppelte geschweifte
Klammern wie geschrieben zu übernehmen.

**Vorschau mit Beispieldaten** setzt den Prompt nur aus den gelieferten
Beispieldaten und Ihrer Nachricht zusammen. Bei einer echten Zustellung
werden Text, Zahlen, boolesche Werte und Nullwerte in die Nachricht eingefügt
und als Ereignisdaten gekennzeichnet. Fehlende Felder, Objekte, Arrays und
Werte über dem Größenlimit erscheinen als nicht verfügbar. Die Routine
speichert die Nachricht und ihre Einstellung. Fügen Sie nach einem
Quellenwechsel ein neues Beispiel hinzu, um Ihre Referenzen zu prüfen.
**Jetzt ausführen** verwendet die Nachricht wie geschrieben.

In der Trigger-API aktiviert `event_prompt_template: true` die Referenzen.
Routinen mit deaktivierter Einstellung verwenden die Nachricht wie geschrieben.

## Das Secret rotieren und den Filter bearbeiten { #rotating-the-secret-and-editing-the-filter }

Die URL ist die **Identität** des Triggers und ändert sich nie. Das Secret ist
eine **Zugangsinformation**, und wie jeder andere Key in diesem Produkt kann es
rotiert werden — ein erneutes Versiegeln und ein frischer Klartext, der genau
einmal gezeigt wird.

```
POST /agents/{agent_id}/triggers/{trigger_id}/rotate-secret
```

Es erzeugt ein neues Secret, versiegelt es und gibt den Trigger mit einmal
gesetztem `reveal_secret` zurück — dasselbe Feld, das auch das Anlegen verwendet.
Rotieren Sie in dem Moment, in dem ein Secret durchgesickert sein könnte; das alte
verifiziert sofort nicht mehr.

Bei einem Hook, den die Plattform selbst registriert hat (`auto_webhook`),
registriert die Rotation ihn mit dem neuen Secret neu, seine Zustellungen
verifizieren also weiterhin und es gibt nichts zu enthüllen. Es sei denn, das
Konto kann ihn nicht mehr registrieren, dann fällt der Trigger auf `manual` zurück
und das enthüllte Secret ist das, was Sie neu einfügen.

Ein Schedule hat kein Secret, einen zu rotieren wird also abgelehnt. Linear-Secrets
lassen sich hier nicht rotieren: Erstellen Sie einen Trigger mit dem neuen Secret
und ändern Sie die Webhook-URL.

**Welche Issue-Aktionen auslösen, ist ein Filter und kein anderer Trigger**, es ist
also an Ort und Stelle bearbeitbar. Schicken Sie dem Trigger ein `PATCH` mit einer
neuen `event_config`, und sie wird gegen die Regeln der Quelle genauso neu
validiert, wie das Anlegen sie validiert — ein unbekannter Schlüssel wird
abgelehnt, statt gespeichert zu werden und auf nichts zu passen.

Die Quelle und das Secret sind auf diesem Weg nicht bearbeitbar. Einen
Event-Trigger auf eine andere Quelle umzuhängen ist ein neuer Trigger: löschen Sie
diesen, legen Sie jenen an.

## Gmail (~1 Minute, und nirgends ein Secret) { #gmail-1-minute-and-no-secret-anywhere }

Stelle das **Zeichenlimit für den Nachrichtentext** (`event_config.body_limit`) auf 1 bis 20.000 ein. Der Standardprompt enthält 2.000 Zeichen der auslösenden Nachricht. Mehr Text verbraucht mehr Budget. Für Inline-Felder gelten eigene Grenzen. Da die Nachricht von Dritten stammt, können Ereignisse auch bei Ausführung als Ersteller keine persönlichen Integrationskonten verwenden.

Gmail wird abgefragt, die Einrichtung ist also ein Zustimmungsbildschirm und sonst
nichts.

1. **Verbinden Sie das Konto.** _Routines → New event trigger → Gmail → Connect
   account_. Das braucht `mcp:manage`, dieselbe Berechtigung, die jedes andere
   verbundene Konto braucht.
2. **Wählen Sie, was auslöst**: jede neue Nachricht, nur der Posteingang, oder als
   wichtig markiert. Grenzen Sie weiter ein mit einem Teilstring in Absender oder
   Betreff, oder mit einem Gmail-Label. Ein Absenderfilter löst nur bei E-Mails
   aus, die die Domain des Absenders signiert hat - siehe
   [Wer sie geschickt hat](#who-sent-it-a-sender-filter-is-a-trust-decision).
3. **Schreiben Sie den Prompt**, oder gehen Sie vom Template "draft a reply" aus.

Es gibt keine URL zum Einfügen und kein Secret zum Speichern, weil nichts an uns
postet. Was Sie darüber wissen sollten, wie es liest:

- **Jede Minute oder so oft, wie Sie es festlegen.** Der Heartbeat fragt Gmail, was seit dem letzten Blick angekommen ist, die schlimmstenfalls auftretende Latenz ist also das Intervall - eine Minute, solange Sie es nicht ändern. **Auf neue Mails prüfen** (Check for new mail every, 1, 5, 15, 30 oder 60 Minuten) ist eine Einstellung des Postfachs, auf seiner Portalkarte und in einem Gmail-Trigger-Schritt, und gilt für jeden Trigger auf diesem Postfach; sie zu ändern braucht `mcp:manage`. Das Abfragen ist Absicht: die Alternative - `users.watch` in ein Google-Cloud-Pub/Sub-Topic -
  ist echtzeitfähig und kostet ein Topic und ein Abonnement als _Deployment_-
  Voraussetzungen, dazu eine Registrierung, die alle sieben Tage abläuft und etwas
  braucht, das sie erneuert.
- **Das Verbinden löst nichts aus - und verliert nichts.** Die Position des
  Postfachs wird in dem Moment genommen, in dem die Zustimmung abgeschlossen ist,
  das Verbinden löst den Agent also nicht einmal pro bereits dort liegender
  Nachricht aus, und Post, die zwischen der Zustimmung und dem ersten Heartbeat
  eintrifft, landet trotzdem nach dieser Position und löst aus.
- **Ein Schwall wird eingereiht.** Ein Tick liest höchstens 25 Nachrichten
  vollständig. Ungelesene Nachrichten-IDs bleiben im Cursor und werden in späteren
  Ticks von der ältesten an verarbeitet, auch ohne neue Verlaufseinträge.
  Gesendete Nachrichten und Spam verdrängen eingehende Nachrichten nicht dauerhaft.
- **Eine Nachricht kann mehrere Trigger auslösen.** Anders als bei einem Webhook,
  dessen URL genau einen benennt - "jede Nachricht" und "als wichtig markiert" auf
  demselben Postfach lösen beide aus.
- **Nur, was ankam.** Die Historie von Gmail meldet auch die eigenen gesendeten
  Nachrichten des Kontos, Entwürfe, Spam und Papierkorb als hinzugefügt. Keine
  davon löst einen Trigger aus - ein Agent, der per E-Mail antwortet, würde sich
  sonst selbst auslösen, und Spam gäbe jedem mit einer Adresse einen Run - es sei
  denn, das `label` des Triggers nennt eine davon (`SENT`, `DRAFT`, `SPAM` oder
  `TRASH`).
- **Eine verpasste Woche repariert sich selbst.** Google hält etwa eine Woche
  Historie vor. Ein Cursor, der älter ist als das, synchronisiert sich auf jetzt,
  statt das Postfach für immer stillzulegen.
- **Der Prompt nennt die Nachricht und ihren Thread.** Neben Absender, Betreff und
  Text bekommt der Agent eine Zeile `Message-ID:` und eine Zeile `Thread:`, jeweils
  nur, wenn die Post eine trug. Ein Wert über 998 Zeichen wird weggelassen, nie
  abgeschnitten, und HTML-Inhalt, Referenzen und Anhänge stehen nicht im Prompt.
- **Eine zurückgezogene Zustimmung stoppt die Trigger.** Verweigert Google den
  Grant endgültig - das Refresh-Token wurde widerrufen oder das Konto hat die App
  entfernt -, werden die Trigger des Postfachs ausgeschaltet, die Karte bittet um
  eine neue Verbindung, und das Audit-Log hält den Grund fest
  (`mailbox_access_revoked`). Verbinden Sie neu und schalten Sie sie dann wieder
  ein. Ein Ausfall bei Google ist etwas anderes: die Abfrage wird bei der nächsten Prüfung wiederholt.

Die Organisation braucht einen eigenen Google-OAuth-Client, in Vault als Secret
**Google OAuth client** (`google_oauth_app`) gespeichert, mit aktivierter
Gmail-API in ihrem Google-Projekt. Ohne einen sagt die Karte das, statt eine
Connect-Schaltfläche anzubieten, die nur scheitern könnte. Es ist nicht die
`GOOGLE_CLIENT_ID` des Deployments, die der Anmeldung dient.

## Outlook (~1 Minute, und nirgends ein Secret) { #outlook-1-minute-and-no-secret-anywhere }

Ein Outlook-Postfach - Microsoft 365 oder Exchange Online - wird abgefragt wie
Gmail, die Einrichtung ist also wieder ein Zustimmungsbildschirm.

1. **Registrieren Sie eine App** im Microsoft Entra Admin Center: eine
   Web-Redirect-URI `{FRONTEND_URL}/api/me/mcp-connections/oauth/callback`, ein
   Client-Secret und die delegierten Microsoft-Graph-Berechtigungen `Mail.Read`,
   `Mail.Read.Shared`, `Mail.ReadWrite`, `Mail.ReadWrite.Shared` und
   `offline_access`. Keine davon braucht die Zustimmung eines Administrators. Die
   beiden `ReadWrite`-Berechtigungen sind für den Workflow-Schritt [Nachricht
   markieren](reference/workflow-nodes.md#outlook-message-mark). Eine Verbindung,
   die vor ihnen hergestellt wurde, liest weiter und wird neu verbunden, um
   Schreiben zu erlauben.
2. **Speichern Sie sie in Vault** als Secret **Microsoft OAuth app**
   (`microsoft_oauth_app`): die Tenant-ID oder -Domain, die Client-ID und den Wert
   des Secrets. `organizations` als Tenant nur für eine als mehrinstanzenfähig
   registrierte App. Es muss für die Organisation sichtbar sein, und es darf genau
   eines geben.
3. **Verbinden Sie das Konto.** _Routines → New event trigger → Outlook →
   Connect account_, mit `mcp:manage`. Microsoft fragt, welches Konto verwendet
   werden soll, damit ein bei einem privaten Konto angemeldeter Browser nicht das
   falsche Postfach verbindet.
4. **Wählen Sie, was ihn auslöst**: jede neue Nachricht, nur eine mit Anhängen
   oder nur eine mit hoher Wichtigkeit. Grenzen Sie mit einem Absender- oder
   Betreff-Teilstring ein.

Was anders ist als bei Gmail:

- **Dasselbe Prüfintervall.** **Auf neue Mails prüfen** gilt für ein
  Outlook-Postfach wie für Gmail: eine Einstellung für das verbundene Postfach,
  geteilt von jedem Trigger darauf.
- **Er liest Ordner, nicht ein Postfach.** Microsoft Graph meldet neue Mail
  ordnerweise, also benennt ein Trigger den Ordner, den er beobachtet - den
  Posteingang, sofern er nichts anderes sagt -, und der Poller liest genau die
  Ordner, die die Outlook-Trigger der Organisation benennen. `folder` ist ein
  bekannter Name (`inbox`, `archive`, `junkemail`) oder ein Pfad aus Ordnernamen,
  etwa `Inbox/Invoices` für den Ordner, in den eine Mailregel Rechnungen ablegt.
  `mailbox` liest statt des eigenen ein freigegebenes Postfach, das das verbundene
  Konto öffnen kann; es zu benennen erfordert `mcp:manage`, die Berechtigung, mit
  der das Konto verbunden wurde, weil es dessen Reichweite nutzt.
- **Der Filter hat Outlooks eigene Felder**: `has_attachments`, `importance`
  (`low`, `normal`, `high`) und `category`, neben `subject_contains` und
  `sender_contains`, die Gmail hat. Sie werden in der `event_config` des Triggers
  gesetzt; der Dialog bietet die Presets und die beiden Teilstrings an.
- **Ein neuer Trigger sieht, was seit seiner Erstellung ankam.** Ein Ordner wird
  zum ersten Mal ab dem Zeitpunkt gelesen, an dem sein ältester Trigger erstellt
  wurde, nie von vor der Verbindung des Postfachs - weder das Verbinden noch ein
  neuer Trigger löst also bei Mail aus, die schon da war.
- **Eine Änderung ist kein Eingang.** Graph meldet eine Nachricht, die jemand als
  gelesen markiert hat, genauso bereitwillig wie eine, die gerade ankam; nur Mail,
  die seit dem letzten Lesen des Ordners empfangen wurde, löst aus.
- **Der Run liest Text.** Der Inhalt kommt als reiner Text - Exchange wandelt eine
  HTML-Nachricht selbst um -, und der Prompt nennt die Anhänge in einer Zeile
  `Attachments:`, nur die Namen. Aufgeführt werden nur Datei-Anhänge: eine angehängte
  E-Mail oder ein Cloud-Link nicht. Die Dateien selbst werden nicht heruntergeladen.
  Wie bei Gmail hat der Prompt außerdem eine Zeile `Message-ID:` und `Thread:`,
  jeweils nur, wenn die Nachricht eine trug.
- **Ein Ordner, der nicht gelesen werden kann, stoppt seine Trigger.** Ein
  Ordner, der gelöscht und unter demselben Pfad neu angelegt wurde, wird erneut
  gesucht und weitergelesen. Ein endgültig verschwundener Ordner oder ein
  freigegebenes Postfach, das nicht mehr freigegeben ist, schaltet die Trigger aus,
  die ihn beobachten, mit `mailbox_folder_unreadable` im Audit-Log, während der
  Rest des Postfachs wie gewohnt gelesen wird. Eine zurückgezogene Zustimmung
  stoppt sie alle, wie bei Gmail.
- **Ein verlorener Synchronisationsstand beginnt beim letzten Lesen neu.** Graph
  hält die Änderungsverfolgung eines Ordners ohne feste Frist und beantwortet eine
  verworfene mit `syncStateNotFound`; der Ordner wird dann ab kurz vor dem letzten
  Lesen erneut gelesen, sodass nichts doppelt auslöst und nichts verloren geht.
- **Ein Schub wird eingereiht.** Ein Tick liest höchstens 25 Nachrichten vollständig,
  die älteste zuerst. Der Rest bleibt im Cursor und wird in späteren Ticks gelesen,
  sodass ein im Block verschobener Ordner oder der Rückstau nach einem Ausfall nichts
  verliert.

Zustellungs-IDs sind Outlooks unveränderliche Nachrichten-IDs, eine zweimal
gelesene Nachricht - ein wiederholter Tick, eine langsame Abfrage, die sich mit
der nächsten überschneidet - löst also jeden Trigger einmal aus.

## Wer sie geschickt hat: ein Absenderfilter ist eine Vertrauensentscheidung { #who-sent-it-a-sender-filter-is-a-trust-decision }

`sender_contains` liest den Header `From`, den der Absender schreibt: eine
Nachricht, die angeblich von `ceo@acme.com` kommt, kostet nichts. Ein Gmail- oder
Outlook-Trigger, der nach dem Absender filtert, löst deshalb nur bei E-Mails aus,
für die die Domain des Absenders **gebürgt** hat: DMARC hat bestanden, oder eine
DKIM-Signatur hat für diese Domain oder eine übergeordnete bestanden.

Das Urteil
ist das, das Ihr Mail-Provider beim Eintreffen geschrieben hat - der oberste
Header `Authentication-Results` -, eine Kopie, die der Absender in die Nachricht
eingefügt hat, zählt also nichts. SPF allein genügt nicht: es prüft den
Umschlag-Absender, den niemand sieht. In Outlook gilt E-Mail zwischen zwei
Postfächern Ihres eigenen Tenants als verbürgt, weil Exchange sie als intern
kennzeichnet.

| `authenticated_only`     | Was auslöst                                                                          |
| ------------------------ | ------------------------------------------------------------------------------------ |
| nicht gesetzt (Standard) | Nur verbürgte E-Mails, wenn der Trigger nach dem Absender filtert; alles, wenn nicht |
| `true`                   | Nur verbürgte E-Mails, mit oder ohne Absenderfilter                                  |
| `false`                  | Alles, was die anderen Filter durchlassen                                            |

Ein eigenes Relay, das nichts signiert - ein interner Scanner, ein altes
Mail-Gateway - wird von einem Absenderfilter abgelehnt. Die Ablehnung wird
protokolliert (`trigger_mail_unauthenticated`, mit der Domain des Absenders), und
`authenticated_only` auf `false` in der `event_config` des Triggers lässt diesen
Absender durch.

Ein Absenderfilter prüft die geparste Adresse, niemals den Anzeigenamen.
Eine vollständige Adresse oder ein `@domain`-Filter muss exakt passen; anderer
Text wird als Teil der Adresse gesucht. DMARC authentifiziert keinen Anzeigenamen.

## Linear { #linear }

1. Erzeugen Sie ein starkes Signatur-Secret und halten Sie es geheim. Erstellen Sie
   in AgenticOS einen Event-Trigger mit Quelle **Linear** und geben Sie das Secret ein.
   Kopieren Sie dessen Webhook-URL.
2. Verwenden Sie die Mutation `webhookCreate` der GraphQL-API von Linear mit dieser URL
   und demselben `secret`. Geben Sie mindestens einen Eintrag in `resourceTypes` und
   entweder eine `teamId` oder `allPublicTeams: true` an. Die Felder stehen im
   [Webhook-Schema von Linear](https://github.com/linear/linear/blob/master/packages/sdk/src/schema.graphql).

Alternativ erstellen Sie einen deaktivierten Linear-Webhook mit einer vorläufigen
öffentlichen HTTPS-URL und kopieren dessen erzeugtes Secret in einen neuen Linear-Trigger
in AgenticOS. Setzen Sie dann mit `webhookUpdate` in Linear die Trigger-URL und aktivieren
Sie die Zustellung. Verwenden Sie keinen vorläufigen Endpunkt, den Sie nicht kontrollieren.
Diese Einrichtungswege wurden nicht mit echten Linear-Zustellungen getestet.

Die API unterstützt zusätzlich optionale Filter `event_types` und `actions` in `event_config`.

AgenticOS prüft `Linear-Signature` über den exakten Body und kontrolliert, ob der
im Body signierte `webhookTimestamp` höchstens 60 Sekunden abweicht. `200` heißt
angenommen oder nichts zu tun, nicht dass der Agent fertig ist. Identische Bodys
werden bei verfügbarem Redis 15 Minuten lang dedupliziert.

Linear wiederholt fehlgeschlagene Zustellungen nach einer Minute, einer Stunde
und sechs Stunden. Behält ein Versuch den ursprünglichen Zeitstempel im Body,
lehnt die Aktualitätsprüfung ihn ab; Linear dokumentiert nicht, ob der Zeitstempel
erneuert wird. Prüfen Sie bei fehlender Wiederholung die Zustellungshistorie.
Für ein neues Linear-Secret erstellen Sie einen neuen Trigger und ändern die Webhook-URL.

## HubSpot { #hubspot }

HubSpot verschickt Webhooks aus einer App - eine Private App in Ihrem
HubSpot-Konto genügt - und signiert sie mit dem **Client Secret** dieser App.

1. **Legen Sie den Trigger an** mit der Quelle **Ein HubSpot-Webhook** und fügen
   Sie das Client Secret der App ein (_Settings → Integrations → Private Apps →
   Ihre App → Auth_). Es gibt keinen Generate-Button: HubSpot signiert mit seinem
   eigenen Secret, nicht mit einem, das wir erzeugen könnten.
2. **Abonnieren Sie die Webhooks der App** für die gewünschten Ereignisse -
   `contact.creation`, `deal.propertyChange`, `ticket.creation` - mit der URL des
   Triggers als Ziel.

HubSpot schickt bis zu hundert Ereignisse in einer Zustellung, und der Trigger
löst dafür einmal aus, wenn irgendein Ereignis den Filter passiert:
`subscription_types` behält die genannten Ereignistypen, `property_names` eine
Eigenschaftsänderung an den genannten Eigenschaften. Der Run erfährt jedes
Ereignis des Stapels, bis zu zwanzig.

Eine Zustellung wird mit der v3-Signatur von HubSpot verifiziert, über die
Methode, die von HubSpot aufgerufene URL, den Body und einen Zeitstempel, der
innerhalb von fünf Minuten liegen muss. Abonnements von CRM-Objekten signiert
HubSpot noch mit dem älteren v1-Schema, ohne Zeit, und auch diese werden
angenommen: ein Stapel wird an seinen Ereignissen erkannt, eine später
wiedergegebene v1-Zustellung löst also nichts aus. Die URL in der Signatur ist die,
die Ihnen der Dialog gegeben hat, ein Deployment hinter einem Proxy verifiziert
also trotzdem.

## Zendesk { #zendesk }

Zendesk stellt jedem Webhook sein eigenes **Signatur-Secret** aus.

1. **Legen Sie in Zendesk einen Webhook an** (_Admin Center → Apps and
   integrations → Webhooks_), der auf die URL eines Triggers zeigt - legen Sie
   zuerst den Trigger mit der Quelle **Ein Zendesk-Webhook** an, setzen Sie ein
   vorläufiges Secret ein und kommen Sie zurück.
2. **Zeigen Sie das Secret des Webhooks an** auf seiner Seite und fügen Sie es als
   Signatur-Secret in den Trigger ein.
3. **Entscheiden Sie, wann er aufgerufen wird.** Ein Webhook, der Zendesk-Ereignisse
   abonniert - `zen:event-type:ticket.created` und ähnliche -, trägt den Typ
   seines Ereignisses, und `event_types` des Triggers behält die genannten. Ein
   Webhook, den ein Zendesk-Trigger oder eine Automation aufruft, trägt das JSON,
   das sein Admin geschrieben hat, und keinen Typ, er löst also einen Trigger aus,
   der keinen nennt: wann, hat die Zendesk-Regel schon entschieden.

Eine Zustellung wird über ihren Zeitstempel und ihren Body verifiziert und muss
innerhalb von fünf Minuten unserer Uhr liegen; die Aufruf-ID von Zendesk erkennt
eine wiederholte.

## Dateien: Google Drive, OneDrive und SharePoint { #files-google-drive-onedrive-and-sharepoint }

Zwei abgefragte Portale, jedes eine eigene Zustimmung, damit keines um mehr bittet
als Dateien:

|                 | Google Drive                                                     | OneDrive & SharePoint                                                                              |
| --------------- | ---------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Secret im Vault | Der Google-OAuth-Client von Gmail, mit aktivierter Drive API     | Die Microsoft-OAuth-App von Outlook                                                                |
| Berechtigung    | `drive.metadata.readonly`                                        | `Files.Read.All`, `Sites.Read.All`, `User.Read`, `offline_access` (ohne Administratorzustimmung)   |
| Wo es schaut    | Jede Datei, die das Konto sieht, geteilte Ablagen eingeschlossen | Das eigene OneDrive des Kontos, oder die Dokumentbibliothek einer SharePoint-Website je `site_url` |
| Grenzt ein nach | `folder_id` (Link oder ID des Ordners), `name_contains`          | `folder_path` (ein Ordner und alles darunter), `name_contains`                                     |

Beide lösen bei `change` aus: `created`, `modified` oder `any` (Standard); die
Presets bieten **New files** und **New or changed files**.

- **Eine Datei in Bearbeitung ist ein Run, nicht einer pro Minute.** Google Docs
  speichert beim Tippen, und OneDrive meldet jedes Speichern, eine Änderung an
  einer Datei, die schon ausgelöst hat, wird also eine halbe Stunde zurückgehalten.
- **Die eigenen Bearbeitungen des Kontos lösen nichts aus**, sofern
  `include_own_changes` nicht gesetzt ist: ein Agent, der über dieselbe Zustimmung
  schreibt, würde sich sonst selbst auslösen.
- **Verbinden löst nichts aus.** Beide lesen ab jetzt - eine neue
  SharePoint-Bibliothek ab dem Moment ihres ersten Triggers -, nie aus der
  Historie des Laufwerks. Ein Schwall - ein in einem Rutsch synchronisierter
  Ordner - ist auf die 25 zuletzt geänderten Dateien pro Tick begrenzt.
- **Der Run erfährt, welche Datei, nicht was darin steht.** Gelesen werden nur
  Metadaten: Name, Typ, Link, wer sie geändert hat und wo sie liegt. Ein Agent,
  der die Datei lesen soll, tut das mit seinen eigenen Werkzeugen.
- **Eine Website, die nicht gelesen werden kann, stoppt ihre Trigger**, mit dem
  Grund im Audit-Log, während die anderen Orte des Kontos weiter gelesen werden.

Die Auswahl oder Änderung einer SharePoint-`site_url` erfordert `mcp:manage`,
auch über die API. Der Zugriff des verbundenen Kontos berechtigt den Ersteller
nicht zur Auswahl einer neuen Website. Dasselbe gilt für freigegebene Postfächer.
Die Identitätsabfrage verwendet `User.Read`; SharePoint benötigt kein persönliches
OneDrive. Verbinden Sie bestehende Microsoft-Files- und Google-Calendar-Konten
erneut, um die zusätzlichen Leseberechtigungen zu erteilen.

Im Trigger-Editor können Sie Datei- und Kalenderfilter ändern, eigene Änderungen
einschließen und den Vorlauf auf 5 bis 120 Minuten setzen. GitHub-Vorlagen lassen
Erwähnungstext und kommagetrennte Branches ändern. Abgefragte Trigger haben keine
Signatur-Secret-Rotation. Die Wiederholungssperre gilt je passendem Trigger:
Eine ignorierte eigene Änderung blockiert keine spätere fremde Änderung.
Beide Kalender folgen Folgeseiten bis zu einem festen Limit; dessen Überschreitung
meldet einen Providerfehler statt unvollständige Ergebnisse zu akzeptieren.

## Termine: Google Calendar und Outlook Calendar { #meetings-google-calendar-and-outlook-calendar }

Ein Kalender-Trigger löst **vor** einem Termin aus statt dann, wenn sich etwas
geändert hat: standardmäßig 15 Minuten vorher, irgendwo zwischen 5 und 120
(`minutes_before`). Die Presets sind **Before each meeting**, **Before meetings
with outsiders** und **An hour before**; der Run erhält Betreff, Zeit, Organisator,
wer kommt, wer davon von außerhalb Ihrer Domain ist, den Teilnahmelink und die
Beschreibung - genug, um ein Briefing vorzubereiten.

|                    | Google Calendar                                           | Outlook Calendar                   |
| ------------------ | --------------------------------------------------------- | ---------------------------------- |
| Secret im Vault    | Der Google-OAuth-Client, mit aktivierter Calendar API     | Die Microsoft-OAuth-App            |
| Berechtigung       | `calendar.events.readonly`, `calendar.calendars.readonly` | `Calendars.Read`, `offline_access` |
| Gelesener Kalender | Der Hauptkalender des Kontos                              | Der Standardkalender des Kontos    |

- **Nur ein Termin.** Einer ohne sonst jemanden, einer, den Sie abgelehnt haben,
  ein abgesagter und ein ganztägiger lösen nie aus. Räume zählen nicht als
  Menschen.
- **Einmal pro Termin.** Jeder Termin wird für jede Vorlaufzeit, die ein Trigger
  beobachtet, einmal angekündigt, und die Ankündigung wird mit der Position des
  Kontos gespeichert, ein langsamer Tick oder ein Neustart löst ihn also nicht
  doppelt aus. Ein Termin, der innerhalb der Vorlaufzeit gebucht wird - um 10:50
  für 11:00, bei einem 15-Minuten-Trigger -, löst sofort aus; einer, der auf eine
  andere Zeit verschoben wird, löst für die neue Zeit erneut aus.
- **`external_only`** behält die Termine mit jemandem von außerhalb der eigenen
  Domain des Kontos; `subject_contains` und `attendee_contains` grenzen nach Betreff
  und nach der Adresse eines Teilnehmers ein (`@client.com`).

## Zwei Wege, GitHub anzubinden, und woran Sie erkennen, welcher läuft { #two-ways-to-connect-github-and-how-to-tell-which-you-are-running }

Es gibt zwei, und ein Deployment kann einen oder beide anbieten. Die Auswahl
zeigt **GitHub** und **GitHub (App)** als eigene Quellen, und welchen ein Trigger
nutzt, entscheidet sich beim Anlegen (#1072).

|                      | GitHub (OAuth App)                                                                                                                  | GitHub (App)                                                                                   |
| -------------------- | ----------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------- |
| Was es hält          | Ein Zugriffstoken der **Person**, die zugestimmt hat                                                                                | Eine Installations-ID plus den privaten Schlüssel der App im Vault                             |
| Worauf es reicht     | Jedes Repository, das dieses Konto verwalten kann - `repo` plus `admin:repo_hook`, lesend und schreibend                            | Die Repositories, auf denen die App installiert wurde, mit den Rechten, die die App deklariert |
| Wie lange es gilt    | Für immer. Ein klassisches OAuth-App-Token hat weder Refresh noch Ablauf, ein geleaktes gilt also, bis es jemand von Hand widerruft | Eine Stunde. Auf Anforderung aus dem Schlüssel erzeugt, der den Vault nie verlässt             |
| Hooks                | Einer je Repository, angelegt mit dem Trigger und mit ihm entfernt                                                                  | Keine. Die App liefert bereits                                                                 |
| Rate Limit           | Die 5000/Stunde der Person, geteilt mit allem anderen, was dieses Konto autorisiert hat                                             | Das eigene der App                                                                             |
| Wohin geliefert wird | `/api/v1/webhooks/triggers/github/<Trigger-ID>` - eine URL je Trigger                                                               | `/api/v1/webhooks/github-app` - eine URL für alle Installationen                               |

**Woran Sie erkennen, worauf ein Trigger läuft:** an seiner Quelle. Ein unter
**GitHub (App)** angelegter Trigger hat in den Repository-Einstellungen keinen
Webhook zu finden, weil es keinen gibt; einer unter **GitHub** hat genau einen,
von der Plattform beim Anlegen hinzugefügt.

### Die App einrichten (einmal je Organisation) { #setting-up-the-app-once-per-organization }

**Manifest-Assistent (empfohlen).** Führen Sie in `backend/` aus:

```bash
uv run agenticos cmd github-app-setup --base-url https://agents.example.com \
  --org ORGANIZATION_UUID --name "AgenticOS triggers" --github-org YOUR_GITHUB_ORG
```

Der Befehl fragt nach einem kurzlebigen AgenticOS-Zugriffstoken mit `secrets:view` und `secrets:edit`
(verdeckte Eingabe oder `--access-token-file`) und erstellt ein temporäres
Registrierungsformular. Öffnen Sie es im Browser und bestätigen Sie die private
App auf GitHub. Der zustandsgebundene Callback lauscht nur auf localhost; PEM und
Webhook-Geheimnis gelangen direkt in den Vault der gewählten Organisation, nie
in eine Datei. Begrenzen Sie Ereignisse mit wiederholtem `--event`; alle Rechte
sind nur lesend. Installieren Sie die App auf ausgewählten Repositories und
verbinden Sie ihre Installations-ID wie in Schritt 4–5. Ohne Ihre GitHub-Freigabe
wird keine App registriert.

Starten Sie den Assistenten auf dem Rechner mit dem Browser. Für SSH verwenden
Sie `--callback-port 8765`, leiten den Port an localhost des Servers weiter und
kopieren die temporäre HTML-Datei auf Ihren Rechner. Die Wartezeit beträgt
standardmäßig 15 Minuten. Bei unbestätigter Registrierung oder Speicherung prüfen
Sie GitHub App und Vault vor einem Neustart; ein unklarer Schreibvorgang wird nicht
automatisch wiederholt.

**Manuelle Alternative:**

1. **App registrieren** unter [github.com/settings/apps](https://github.com/settings/apps)
   (oder dem Pendant Ihrer Organisation).
   - **Webhook-URL**: `https://<Ihr Deployment>/api/v1/webhooks/github-app`. Eine
     URL für alle Installationen - weshalb die öffentliche Adresse des Deployments
     hier eine Voraussetzung der Einrichtung ist und kein Laufzeitwert.
   - **Webhook-Secret**: erzeugen. Es signiert jede Lieferung jeder Installation
     dieser App.
   - **Berechtigungen**: `Metadata: Read-only`, dazu Lesezugriff auf das, worauf
     Ihre Trigger auslösen - `Issues` für Issues und ihre Kommentare,
     `Pull requests`, `Actions` für Workflow-Runs, `Contents` für Releases und
     Pushes. Mehr wird nicht gelesen.
   - **Events abonnieren**: die, die Ihre Trigger verwenden - `Issues`,
     `Issue comment`, `Pull request`, `Workflow run`, `Release`, `Push`.
2. **Privaten Schlüssel erzeugen** auf derselben Seite und das PEM herunterladen.
3. **Alle drei im Vault ablegen** als **GitHub App**-Secret - App-ID, privater
   Schlüssel und Webhook-Secret. Eines je Organisation, organisationsweit
   sichtbar: der Lieferpfad liest es je Organisation und weigert sich, zwischen
   zweien zu raten.
4. **App installieren** auf den gewünschten Repositories, über den Reiter
   _Install App_. Das, und nur das, ist was das Deployment erreichen kann.
5. **Verbinden** — über die Schaltfläche _Connect_ des Portals, die nach der
   **Installations-ID** fragt. GitHub setzt sie ans Ende der URL der
   Einstellungsseite der Installation selbst
   (`…/settings/installations/<Installations-ID>`). Sie ist kein Geheimnis: sie
   reist in jeder Lieferung mit und ist es, was der Plattform sagt, zu welchem
   Grant eine Lieferung gehört.

Schritt 5 hat auf dem OAuth-Pfad keine Entsprechung, weil eine App keinen
Zustimmungsfluss zu starten hat. Das Verbinden prägt sofort ein Installationstoken
— nicht um es zu behalten, sondern um zu beweisen, dass App-ID, privater Schlüssel
und Installations-ID zusammenpassen. Eine vertippte ID oder ein PEM, das auf dem
Weg ins Formular seine Zeilenumbrüche verloren hat, wird dort abgelehnt statt
später als Lieferungen entdeckt, die still zu nichts passen. Es ist außerdem der
einzige Moment, in dem der Schlüssel überhaupt geprüft werden kann: der Vault
zeigt ein gespeichertes Geheimnis nie wieder.

Einen Trigger anzulegen wählt dann ein Repository aus der Installation und
registriert nichts.

!!! tip "Abschalten"

    Die Verbindung zu deaktivieren sorgt dafür, dass Lieferungen gar nicht mehr
    zugeordnet werden — abgeschaltete Grants sind keine Kandidaten. Das ist der
    Notschalter für die ganze Installation, ohne GitHub anzufassen.

### Wenn eine Lieferung eintrifft { #when-a-delivery-arrives }

Eine URL, der Pfad benennt also nichts. Die Installations-ID im Payload wählt die
Grants aus, zu denen sie gehören könnte, das Webhook-Secret der App für diese
Organisation prüft die Signatur, und Repository und Event wählen die Trigger -
**alle**, nicht einen. Zwei Trigger auf demselben Repository feuern beide, was die
Presets nahelegen und was eine URL je Trigger bauartbedingt nicht kann.

Eine Lieferung, die auf nichts passt, antwortet mit `202`, genau wie eine, die
alles gefeuert hat. Eine Signatur, die zu keinem Kandidaten passt, ist ein `403`,
sodass GitHubs **Recent Deliveries** demjenigen, der die App falsch konfiguriert
hat, zeigt, was nicht stimmt.

### Welchen wählen { #which-to-choose }

Die App, sofern Sie eine registrieren können. Der OAuth-App-Weg ist der Rückfall
für ein Deployment, dessen GitHub-Organisation niemandem erlaubt, eine App
anzulegen, und er bleibt - aber ein Token, das in jedes Repository schreiben kann,
das eine Administratorin erreicht, und nie abläuft, ist ein großes Credential
dafür, Issues zu lesen.

## Ein GitHub-Rezept (~5 Minuten) { #a-github-recipe-5-minutes }

GitHub signiert seine Zustellungen selbst, das ist also die Quelle, die sich am
schnellsten verdrahten lässt. Legen Sie zuerst den Trigger mit der Quelle
**GitHub** an, kopieren Sie seine Webhook-URL und sein Signatur-Secret, dann:

1. Gehen Sie im Repository, das Sie beobachten wollen, zu
   **Settings → Webhooks → Add webhook**.
2. **Payload URL** - fügen Sie die Webhook-URL aus dem Trigger-Dialog ein.
3. **Content type** - wählen Sie `application/json`. Nicht
   `application/x-www-form-urlencoded`: die Signatur deckt genau die Bytes ab, die
   GitHub sendet, und die Formularkodierung ändert sie, eine formularkodierte
   Zustellung verifiziert also gegen nichts und kommt mit `403` zurück.
4. **Secret** - fügen Sie das Signatur-Secret ein.
5. **Which events?** - wählen Sie _Let me select individual events_ und kreuzen Sie
   das an, das `event` des Triggers nennt; eine Zustellung jedes anderen Events
   (aus dem Header `X-GitHub-Event` gelesen) wird verworfen. Grenzen Sie mit dem
   Filter des Triggers ein, _welche_ Aktionen auslösen.
6. **Add webhook.** GitHub sendet ein `ping`, was das Event keines Triggers ist, es
   wird den Agent also nicht auslösen - das ist erwartet.

**Worauf ein GitHub-Trigger auslösen kann**, sein `event`, mit dem, was standardmäßig auslöst:

| `event`             | Löst aus bei, sofern `actions` nichts anderes sagt | Grenzt außerdem ein nach                                     |
| ------------------- | -------------------------------------------------- | ------------------------------------------------------------ |
| `issues` (Standard) | Ein neues Issue (`opened`)                         |                                                              |
| `pull_request`      | `opened`, `ready_for_review`, `review_requested`   | `branches` (die Basis)                                       |
| `issue_comment`     | Ein neuer Kommentar (`created`)                    | `mention`, eine Phrase, die er enthalten muss, etwa `@agent` |
| `workflow_run`      | Ein beendeter Run (`completed`), der fehlschlug    | `conclusions`, `branches`                                    |
| `release`           | Ein veröffentlichtes Release                       |                                                              |
| `push`              | Ein Push auf einen Branch                          | `branches`                                                   |

**Wessen Issues auslösen.** In einem öffentlichen Repository kann jeder ein Issue
eröffnen, und jedes wäre ein Run und eine Seite fremden Texts im Prompt. Ein Issue,
ein Pull Request oder ein Kommentar löst deshalb nur aus, wenn GitHub seinen Autor
als `OWNER`, `MEMBER` oder `COLLABORATOR` des Repositorys führt - setzen Sie
`authors` auf `anyone`, um alle durchzulassen. Ein Bot löst nie aus, ebenso wenig
das Konto, über das der Trigger verbunden wurde, ein Agent, der darüber
kommentiert, kann sich also nicht selbst auslösen.

Wird eine Zustellung abgelehnt, diagnostizieren Sie das im Tab **Recent
Deliveries** des Webhooks bei GitHub: er zeigt die genaue Anfrage und die Antwort.
Eine `403` dort ist eine nicht passende Signatur - fast immer ist das Secret
falsch oder der Content Type ist nicht `application/json`.

## Der Payload-Vertrag für über ein Relay zugestellte Quellen { #the-payload-contract-for-relay-delivered-sources }

GitHub besitzt die Form seiner Payload, und die einer abgefragten Quelle wird von
dem Adapter gelesen, der sie liest - die Filter eines Gmail- oder Outlook-Triggers
werden gegen die Nachricht selbst abgeglichen, es gibt also keinen Vertrag, den Sie erfüllen
müssten.

Der, der Ihnen gehört, ist die Auffangquelle `webhook` - **API** in den Dialogen.
Sie hat **keinen Filter**: eine verifizierte Zustellung löst aus, und der gesamte
JSON-Body wird an den Prompt angehängt. Nutzen Sie sie für alles, was kein Portal
abdeckt - das Beobachten eines Feeds, für den kein Provider eine API anbietet
(eine LinkedIn-Seite, ein Marktplatz-Inserat), oder irgendein Werkzeug, das POSTen
kann - wobei das von Ihnen geschriebene Relay das Beobachten übernimmt.

Früher gab es hier eine Quelle `email`, und sie war genau diese unter einem
anderen Namen: sie benannte zwei Filterfelder um und verlangte von Ihnen, ein
Relay zu betreiben - einen Code-Schritt in Zapier oder Make, ein kleines Skript -,
das JSON signierte und an uns postete, weil nichts in diesem Produkt Post
empfangen konnte. Sie wurde aus demselben Grund entfernt wie `linkedin`: ein
Dropdown-Eintrag, dessen Name eine Integration verspricht, die es nicht gibt.
Gmail hat sie als echtes verbundenes Konto ersetzt (oben), und ein per Relay
gespeistes Postfach ist die Quelle API mit einem dokumentierten Beispiel.

**Eine per Relay gespeiste E-Mail, als Quelle API:**

```json
{ "from": "billing@acme.com", "subject": "Invoice #4021", "body": "…" }
```

Auf diese Namen filtert nichts mehr, der gesamte Body erreicht also den Prompt und
der Agent liest ihn. Wenn Sie das _Filtern_ wollen, verbinden Sie stattdessen das
Postfach.

## Eine Zustellung selbst signieren { #signing-a-delivery-yourself }

Für die generische Quelle `webhook` (und um die GitHub-Quelle von Hand zu testen)
signieren Sie die Anfrage selbst. Zwei Fußangeln entscheiden darüber, ob die
Signatur verifiziert, denn beide verändern die Bytes:

- **Signieren Sie die Bytes, die Sie senden, und nur diese.** `echo` hängt einen
  abschließenden Zeilenumbruch an, der mitsigniert, aber vielleicht nicht
  mitgesendet wird, oder gesendet, aber nicht signiert; nutzen Sie `printf '%s'`
  und übergeben Sie den Body mit `curl --data-raw`, damit nichts hinzugefügt oder
  interpretiert wird.
- **Serialisieren Sie nicht neu.** Ein Dict zu signieren und es dann von Ihrem
  HTTP-Client neu kodieren zu lassen erzeugt andere Bytes (umsortierte Schlüssel,
  andere Abstände). Signieren Sie eine Zeichenkette und senden Sie _dieselbe_
  Zeichenkette.

=== "curl"

    ```bash
    SECRET='your-signing-secret'
    URL='https://api.example.com/api/v1/webhooks/triggers/webhook/<trigger_id>'
    BODY='{"hello":"world"}'

    SIG="sha256=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"

    curl -sS -X POST "$URL" \
      -H 'Content-Type: application/json' \
      -H "X-Signature-256: $SIG" \
      --data-raw "$BODY"
    ```

=== "Python (httpx)"

    ```python
    import hashlib
    import hmac

    import httpx

    secret = b"your-signing-secret"
    url = "https://api.example.com/api/v1/webhooks/triggers/webhook/<trigger_id>"
    body = b'{"hello":"world"}'

    signature = "sha256=" + hmac.new(secret, body, hashlib.sha256).hexdigest()

    # content=body sends these exact bytes. json=... would re-serialize and sign nothing.
    httpx.post(
        url,
        content=body,
        headers={"Content-Type": "application/json", "X-Signature-256": signature},
    )
    ```

Für die Quelle `github` ist der Algorithmus identisch; nur der Headername wechselt
zu `X-Hub-Signature-256`.

**Signieren Sie auch die Zeit, gegen Wiederholungen.** Eine Signatur nur über den
Body trägt keine Zeit, eine abgefangene Zustellung könnte also für immer erneut
geschickt werden. Senden Sie `X-Signature-Timestamp` (Unix-Sekunden) und signieren
Sie stattdessen `{timestamp}.{body}`: eine Zustellung, die mehr als fünf Minuten
von unserer Uhr abweicht, wird abgelehnt, und den Header wegzulassen, um sie
wiederzugeben, scheitert ebenfalls, weil die Signatur den bloßen Body nicht mehr
abdeckt. Ein Absender, der keinen Zeitstempel schickt, wird wie bisher verifiziert.

```bash
TS="$(date +%s)"
SIG="sha256=$(printf '%s.%s' "$TS" "$BODY" | openssl dgst -sha256 -hmac "$SECRET" | sed 's/^.* //')"
curl -sS -X POST "$URL" -H 'Content-Type: application/json' \
  -H "X-Signature-Timestamp: $TS" -H "X-Signature-256: $SIG" --data-raw "$BODY"
```

## Zapier und Make können das ohne einen Code-Schritt nicht { #zapier-and-make-cannot-do-this-without-a-code-step }

!!! warning "Keines von beiden hat eine HMAC-Aktion"

    Ihre üblichen "POST an einen Webhook"-Schritte senden den Body, können ihn aber
    nicht signieren, jede Zustellung kommt also unsigniert an und wird mit `403`
    abgelehnt. Planen Sie eine Stunde mit einem Code-Schritt ein, nicht fünf Minuten
    Klicken.

Es ist verlockend, in Zapier oder Make nach einer No-Code-Webhook-Aktion zu
greifen. Sie müssen deren **Code-Schritt** hinzufügen (Zapiers _Code by Zapier_,
Makes Modul _Custom JS / functions_), den HMAC als `sha256=<hex>` über genau den
Body berechnen, den Sie senden werden, und daraus den Header `X-Signature-256`
setzen.

Das funktioniert, aber seien Sie ehrlich über den Aufwand: es ist grob eine Stunde
mit einem Code-Schritt, nicht fünf Minuten Klicken. Wenn Sie nur den Trigger von
Anfang bis Ende nachweisen wollen, signieren Sie zuerst eine Anfrage von Hand mit
dem Schnipsel oben.

## Lokal testen { #testing-locally }

!!! tip "Probieren Sie _Run now_, bevor Sie einen Provider einrichten"

    Es löst jede Art von Trigger einmal auf Anforderung aus, ohne Signatur und ohne
    beteiligten Webhook - der schnellste Weg, sich zu vergewissern, dass der Agent,
    sein Prompt und sein Budget sich wie erwartet verhalten.

Auf einem Laptop ist `PUBLIC_BASE_URL` standardmäßig `http://localhost:8000`, die
URL, die der Dialog Ihnen gibt, ist von GitHub oder einem gehosteten Relay aus
also nicht erreichbar - sie können Ihre Maschine nicht sehen. Zwei Wege
hindurch:

- **Nutzen Sie einfach Run now.** _Run now_ löst jede Art von Trigger einmal auf
  Anforderung aus - ein Schedule löst ein zusätzliches Mal aus, ohne dass sein Takt
  berührt wird, und ein **Event-Trigger löst ebenfalls aus**, als manuelle
  Testauslösung: der Agent läuft mit seinem Basis-Prompt, **ohne Zustellkontext,
  ohne Signatur und ohne beteiligten Webhook**. Es ist der schnellste Weg, sich zu
  vergewissern, dass der Agent, sein Prompt und sein Budget sich wie erwartet
  verhalten, ganz ohne eingerichteten Provider. Ein pausierter Trigger läuft einmal
  und bleibt pausiert, nach den Regeln fürs Fortsetzen; ein archivierter wird abgelehnt, bis er wiederhergestellt ist.
  Seine eine Lücke ist, dass
  es weder den Signaturpfad noch eine echte Payload ausübt, es wird also weder ein
  falsches Secret noch ein falsch benanntes Feld aufdecken.

- **Legen Sie den Port über einen Tunnel frei**, wenn Sie doch den echten
  Webhook-Pfad testen wollen. Richten Sie einen Tunnel auf die API, setzen Sie
  `PUBLIC_BASE_URL` auf die öffentliche Adresse des Tunnels und **legen Sie den
  Trigger danach an** - die URL wird zum Lesezeitpunkt aus `PUBLIC_BASE_URL`
  gebaut, ein vor der Änderung angelegter Trigger würde also weiterhin eine
  `localhost`-URL herausgeben.

  ```bash
  cloudflared tunnel --url http://localhost:8000
  # then set PUBLIC_BASE_URL to the printed https URL, restart the API,
  # and create the trigger
  ```

  Richten Sie den Provider (oder Ihr Signierskript) auf die Tunnel-URL, und die
  Zustellung erreicht Ihre Maschine wie jede gehostete.

## Zusammenfassung { #recap }

- Ein Trigger verwendet eine **URL** und ein **Signatur-Secret**. Die URL ist
  seine Identität; das Secret ist eine Zugangsinformation. Ein neues Linear-Secret
  erfordert einen neuen Trigger.
- Die Signatur ist ein `HMAC-SHA256` über die **exakten rohen Bytes**, im Schema
  des jeweiligen Providers, und sie ist das, was eine Zustellung authentisch macht
  statt bloß korrekt adressiert. Verwenden Sie dasselbe Signatur-Secret beim Provider und
  in AgenticOS.
- Eine Erfolgsantwort (`202`, bei Linear `200`) bedeutet **angenommen**, nicht fertig. Lesen Sie den Run in Aktivität.
- **Postfächer, Dateien und Kalender werden abgefragt**, sie haben also überhaupt
  keine URL und kein Secret - verbinden Sie das Konto, und das ist die Einrichtung.
- Ein Absenderfilter löst nur bei E-Mails aus, die die Domain des Absenders
  signiert hat.
- Die Uhrzeit eines Zeitplans wird in seiner Zeitzone gelesen, standardmäßig Ihrer.

- Die Signatur ist `HMAC-SHA256` über die **exakten rohen Bytes**, und sie ist das,
  was eine Zustellung authentisch macht statt bloß korrekt adressiert.
- Eine Erfolgsantwort (`202`, bei Linear `200`) bedeutet **angenommen**, nicht fertig. Lesen Sie den Run in **Aktivität** (Activity).
- **Gmail wird abgefragt**, es hat also überhaupt keine URL und kein Secret —
  verbinden Sie das Postfach, und das ist die Einrichtung.
- Greifen Sie auf einem Laptop nach **Jetzt ausführen** (Run now), bevor Sie nach einem Tunnel
  greifen.


Integrierte Google-, Microsoft-, Slack- und IMAP-Verbindungen funktionieren auch hier. [Integrierte Integrationen](integrations.md) beschreibt Einrichtung, Kontowahl, Capabilities, Workflow-Operationen, Wissenssynchronisierung und dauerhafte Änderungscursor.
