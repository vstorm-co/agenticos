---
source_sha: "3eaf4c58f140"
---

**Modelle aktualisieren** (Refresh models) im Anbieterkatalog lädt die Liste erneut und behält Suche und Auswahl bei. Bei gespeicherten Organisationsmodellen werden stattdessen die gespeicherten Profile neu geladen. Aktualisieren speichert kein Modell und startet keinen Agenten. Endpoint, Vault-Schlüssel, API-Typ und Region erscheinen entsprechend den Fähigkeiten des Anbieters; persönliche Abonnements verwenden die Einstellungen ihres verbundenen Kontos.

Die Modellbibliothek im Chat blendet die Suche zunächst hinter der Lupe neben Models und Account oder Key aus. Escape leert und schließt zuerst die Suche, danach die Auswahl. Aktualisieren und die kompakte Modellanzahl stehen in der Tabzeile; die Katalogquelle ist bei der Anzahl verfügbar, Kontodetails unter Account. Gespeicherte Abonnementmodelle stellen den konkreten Dienst, das Konto und das Modell statt einer gemeinsamen Abonnementauswahl wieder her.

Die Abonnementtabelle zeigt die ersten beiden gemeldeten Limits in einer kompakten Vorschau. **Details** öffnet alle Zeitfenster, Rücksetztermine und den Messzeitpunkt. Die Kontoaktionen stehen in einer Zeile; Trennen ist im Aktionsmenü verfügbar.

Die Modellauswahl behält Kopfzeile, Anbietertabs und Suche an ihrer Position; Modell- und Anbieterlisten scrollen unabhängig. Dashboard-Tabs behalten ihren kurzen Übergang. Beim Öffnen des Dashboards oder Wiederherstellen des Browserverlaufs wird nicht die gesamte Fläche animiert. Das Avatar-Karussell bleibt neben einem hochgeladenen Foto verfügbar. Ein Hinweis erklärt, dass die Farbe für den Avatar gilt, der ohne verfügbares Foto erscheint.

Seitentitel, Listensteuerung und Tabellenköpfe verwenden eine kompakte Hierarchie. Tabellen in Listen haben einen äußeren Rahmen und behalten beim Laden ihre Zeilenhöhe. Agentenkarten öffnen Build auch dann, wenn Evals Aufmerksamkeit benötigt; die Markierung bleibt sichtbar. Der Laufverlauf bleibt in Activity statt über dem Builder. Die Laufansicht zeigt den gespeicherten Fehlergrund; vollständige Rohereignisse bleiben aufklappbar. Im Chat steht der Modellname über dem Anbieter oder persönlichen Konto. Projekte stehen vor Build in der Navigation; Wissen ist zunächst eingeklappt und öffnet sich für seine aktive Seite oder nach Ihrer Auswahl.

# Die Konsole { #the-console }

Neue generierte Inbox-Vorschläge enthalten eine direkt verwendbare Handlungsanfrage statt einer Frage mit einer Eintrags-ID. Bei wiederkehrender Arbeit bleiben die zugrunde liegenden Anfragen mit lokalem Datum, Wochentag und Zeitzone erhalten, damit ein vorgeschlagener Zeitplan auf Belegen beruht. Die Auswahl erstellt einen bearbeitbaren Entwurf und sendet ihn niemals automatisch. Auf dem Telefon zeigt der Chat zwei Startvorschläge, auf breiteren Bildschirmen weiterhin vier.

Betreiber können mit `agenticos cmd refresh-inbox --organization-id UUID` eine Aktualisierung planen und sie mit `--queue` einreihen. Das konfigurierte Modell und die bestehenden Budgets gelten weiterhin. Nur offene generierte Vorschläge werden nach einer gültigen Auswertung ersetzt; bei Fehlern oder Ablehnung bleiben sie erhalten. Angenommene oder verworfene Entscheidungen, Findings, verknüpfte Fälle und Freigaben bleiben unverändert. Eine während der Generierung getroffene Entscheidung bricht den Austausch für diese Person ab.

Die Standarddesigns unterscheiden Seitenfläche, Seitenleiste, Karten und schwebende Panels. Blau kennzeichnet Links und Tastaturfokus; eingeschaltete Schalter füllt die Textfarbe. Navigationsbeschriftungen sind normal gewichtet, die aktive Beschriftung mittelstark. Zusammenfassungen im Builder zeigen Modell, Variablen, Sprachstatus und erste Nachrichten vor dem Öffnen der Editoren. Anmeldung und Kontowiederherstellung verwenden denselben knappen Überschriftenstil und ein statisches Markenpanel.

Nutzungs- und Ausgabenaggregate des Dashboards verwenden dieselbe Antwort im Arbeitsspeicher für dasselbe Zeitfenster bis zu 30 Minuten lang. Sie sind keine Live-Zähler: Ausführungsereignisse aktualisieren diese Aggregate nicht nach jeder Ausführung. Ein vollständiges Neuladen des Browsers beginnt mit leerem Cache und fragt die API erneut ab.

Was die Einrichtung Ihrer Organisation noch von Ihnen braucht, wartet am Ende des **Posteingangs**; der nächste Schritt steht außerdem über dem Nachrichtenfeld eines neuen Chats. Es erscheint nur, was fehlt und was Ihre Rolle darf: ein Modell verbinden, eine erste Aufgabe, E-Mail oder Dateien und das Team einladen.

Jeder Schritt hat eine Schaltfläche, die die passende Seite öffnet oder einen Chat mit der vorbereiteten Aufgabe. Ein erledigter Schritt verschwindet von selbst; die Uhr verschiebt ihn um das wirksame Erinnerungsintervall von 1, 3 oder 7 Tagen (standardmäßig einen Tag).

Solange eine geführte Einrichtung offen ist - Ihre eigene, die der Organisation oder des Deployments -, ist die Rückkehr zu ihr der einzige Schritt; solange kein Modell verbunden ist, ist es das Verbinden eines Modells. Einrichtungsschritte zählen weder auf der Seite noch in der Navigation als wartend.

Abschluss und Aufschub werden für Ihre Mitgliedschaft auf dem Server gespeichert. Während des Ladens oder bei fehlgeschlagenen Fortschrittsabfragen wird die Einrichtung nicht als unvollständig bezeichnet.

**Einstellungen → Profil** behält immer einen manuellen Einrichtungslink, auch bei ausgeschalteten Erinnerungen. Kein Rundgang startet automatisch. Im selben Browser merkt sich der Link den letzten zulässigen Schritt für dieses Konto und diese Organisation, ohne Formularwerte zu speichern.

Die Desktop-App bietet ein einzelnes Symbol am Fuß der Seitenleiste an; die eingeklappte Seitenleiste lässt es weg. Die Konsole fragt es nach den ersten Seitendaten ab. Das Ausblenden der Einladung pausiert sie vierzehn Tage lang für dieses Konto, auf allen Geräten und in allen Organisationen.

Die geführte Einrichtung speichert den aktuellen Schritt und den Aktualisierungszeitpunkt für Ihre Organisationsmitgliedschaft. Die Mitgliedertabelle zeigt nicht begonnen, in Bearbeitung oder abgeschlossen mit einer lesbaren Schrittbezeichnung. Der Fortschritt gehört zur jeweiligen Mitgliedschaft; ein Abschluss in einer Organisation schließt die anderen nicht ab. Bereits gespeicherte Abschlüsse bleiben gültig, aber Profilinhalte gelten nie als Nachweis für Fortschritt oder Abschluss.

Ein Schritt vor der Auswahl einer Organisation oder dem Beitritt wird nicht als Mitgliedschaftsfortschritt gespeichert. Kontosprache und Darstellung werden separat gespeichert. Im Organisationstab Assistent stehen Architect und die anderen Assistentendienste vor der Chat-Startseite, jeweils unter demselben Kartenkopf wie jede andere Einstellungskarte.

Jeder Eintrag im **Posteingang** hat dieselbe Zeile, unabhängig von seiner Quelle: das Gesicht des Agenten, die Frage mit Quelle und Zeit, die entscheidende Angabe, zwei Schaltflächen und ein Menü **…**. Drücken Sie auf die Zeile, um den Rest an Ort und Stelle zu öffnen; es ist immer nur ein Eintrag offen, und die Schaltflächen bleiben stehen.

Auf dem Smartphone stehen sie unter dem Text, und eine Anfrage lässt sich auch wischen. Das Menü öffnet den Lauf oder lehnt mit einer Notiz für den Agenten ab. Ein Schritt mit mehreren Möglichkeiten zeigt sie im geöffneten Eintrag, einer mit einem Vorschlag öffnet ihn zur Prüfung. Unter den erledigten Einträgen steht jede Entscheidung; abgelehnte lassen sich zurückholen.

Auf dem Computer nimmt der Arbeitsbereich zunächst 55% der Chatbreite ein. Ziehen Sie die Trennlinie, um die Breite zwischen 35% und 65% einzustellen. Die erste Seite listet auf, was der Chat enthält, und behält eine feste Breite; eine App, eine Zeichnung, der Browser oder der Computer öffnet sich daraus in der von Ihnen gewählten Breite. Auf dem Smartphone füllt das Panel den Bildschirm aus.

Quellen bleibt ein separates kompaktes Panel. Ein Zitat scrollt nur dessen Liste und erhält die Position des Gesprächsverlaufs. Wer mehr als einen halben Bildschirm über die neueste Nachricht hinaus nach oben scrollt, bekommt über dem Eingabefeld einen runden Pfeil, der zu ihr zurückführt und dem Gespräch wieder folgt.

Seiten liegen auf einem abgerundeten Blatt neben der Seitenleiste. **Neuer Chat** ist die dunkle Schaltfläche oben in der Seitenleiste, die geöffnete Seite hat eine weiße Zeile, und der Posteingang zählt Wartendes in einem violetten Abzeichen.

Zur Symbolleiste eingeklappt, behält die Navigation die täglich genutzten Seiten - Übersicht, Posteingang, Entdecken, Chat, Räume, Projekte und Agents - und die Seite, auf der du gerade bist. Ein einziges Menü **Mehr** enthält alle anderen Seiten unter ihren Überschriften. Unten bleibt dein Avatar; die laufende Version und eine neuere, falls es sie gibt, stehen im Menü unter deinem Avatar. Suche, letzte Projekte und Seitenleisten-Einstellungen kehren zurück, wenn du die Seitenleiste öffnest, und Cmd oder Strg + K öffnet die Suche in beiden Ansichten.

Die Gesprächsliste in /chat startet aufgeklappt, oben mit Einklappsteuerung, neuem Chat und Suche. Das Einklappen auf ihre Leiste wird für Ihr Konto in diesem Browser gespeichert, bis Sie sie wieder aufklappen. Wenn das Fenster schmaler wird, klappt zuerst die Gesprächsliste ein, danach die Anwendungsnavigation. Eine automatisch eingeklappte Seitenleiste öffnet sich als Schublade, damit Chat und Workspace Platz behalten. Ein breiteres Fenster stellt das Layout wieder her, ohne gespeicherte Einstellungen zu ändern.

/chat startet auch die Anwendungsnavigation als Symbole, bei jeder Fensterbreite, und überlässt die Breite dem Gespräch. Wird sie dort aufgeklappt, gilt das nur für den Chat; andere Seiten behalten ihre eigene Einstellung.

Die Panel-Schaltfläche ist ab der ersten Nachricht verfügbar und öffnet oder schließt ein einziges Panel neben dem Chat. Oben stehen, wer antwortet, das Modell und die Kosten; darunter Browser, Computer, Visualisierungen, Apps, Quellen und Dateien des Chats, jeweils erst, wenn etwas vorhanden ist. Ein Klick auf Gesicht oder Namen eines Agents über seiner Antwort öffnet das Panel zu diesem Agent.

In einem Raum beginnt es mit Aufgaben, Entscheidungen, angehefteten und noch zu sendenden Nachrichten. Ein geöffneter Eintrag ersetzt die Liste, der Pfeil in seiner Kopfzeile führt zurück. Das Panel öffnet sich nicht, weil eine Antwort fertig ist, sondern wenn der Agent einen Browser, einen Computer oder eine App zu verwenden beginnt. Ein Klick auf einen Screenshot von Computer use öffnet den Computer.

Anheften hält das Desktop-Panel neben dem Chat offen; Größe ändern und Einklappen bleiben möglich. Der Desktop eines lokalen Computers bleibt in diesem Panel zwischen Nachrichten, solange der letzte Bildschirm verfügbar ist.

Klicken Sie im Chat auf eine App-Karte, um die Vorschau zu öffnen. Ein
zweiter Klick schließt das Panel. Die Karte erscheint, sobald der Agent
zu schreiben beginnt, und behält die Version aus dieser Antwort. Je nach
Berechtigung gelangen Sie vom Panel aus zum aktuellen Entwurf, zu den
Kommentaren oder zur Freigabe der App.

Wenn der Chat mehrere Apps enthält, klicken Sie auf den Titel über der
Vorschau, um die App zu wechseln. Ein Häkchen kennzeichnet die geöffnete
App. Die Liste enthält jede App einmal, auch wenn der Agent noch daran
arbeitet. Für die Version aus einer früheren Antwort wählen Sie die Karte
in dieser Antwort.

Wählen Sie im Chat eine Dateikarte, um die Datei unter **Dateien** neben dem
Gespräch zu öffnen. Wählen Sie die Karte erneut, um den Bereich zu schließen.
Mit **Herunterladen** speichern Sie die Datei direkt. Links zu Dateien, die der
Agent in dieser Antwort erstellt hat, und Einträge in der Liste der geänderten
Dateien öffnen sich im selben Bereich. Der Zurück-Pfeil führt zur Dateiliste.

**Dateien** listet die Apps des Gesprächs separat auf. Wählen Sie eine App,
um die vom Agenten geteilte Version zu sehen. Die Größenangabe in der Kopfzeile
umfasst nur die aufgelisteten Dateien. Bei mehreren Speicherorten klicken Sie
zum Wechseln auf den Namen unter dem Titel.

Files wählt den vom Server vorgegebenen Standardort automatisch aus, sobald er im Gespräch erstmals verfügbar ist. Verschwindet ein zuvor ausgewählter Ort, wählen Sie ausdrücklich einen anderen; das Panel leitet einen ausgewählten Dateipfad niemals auf eine andere Quelle um.

Meldet Dateien einen noch nicht erstellten oder nicht mehr aufbewahrten Arbeitsbereich, ist das von einem Verbindungsfehler getrennt und beweist nicht, dass dort nie Dateien lagen. Gesprächsanhänge bleiben verfügbar. Hängen Sie eine Datei im Eingabefeld an und senden Sie sie, oder bitten Sie den Agenten, eine Datei zu erstellen. Echte Verbindungs- und Archivfehler bleiben ausdrücklich sichtbar. Im Chat öffnet ein Dateilink mit passendem erfolgreichem Werkzeugbeleg die Arbeitsbereichsvorschau. Unbestätigte Pfade bleiben gewöhnliche Links; ein nicht verfügbarer privater Dateiursprung wird nicht verlinkt.

Beim Chatstart ist der Posteingang eine Zeile im Eingabefeld, über dem Text: zuerst offene Genehmigungen, dann bis zu drei Vorschläge, dringende zuerst. Die Zeile lässt sich seitlich zum nächsten Eintrag wischen oder scrollen; am Desktop erscheinen beim Überfahren Pfeile neben dem Zähler. Ein Vorschlag wird direkt angenommen oder abgelehnt, und ein Klick auf seinen Titel fügt die Handlungsanfrage zum Bearbeiten ins Eingabefeld ein, ohne sie zu senden. **Prüfen** (Review) bei einer Genehmigung öffnet die Ansicht mit ihren Argumenten.

Auf dem Smartphone treten Zeile und Startvorschläge zurück, solange die Tastatur offen ist, und Startvorschläge erscheinen nur bei leerem Posteingang; am Desktop bleiben sie unter dem Eingabefeld und verschwinden beim Tippen. Nach dem Senden einer Nachricht ist die Zeile in diesem Chat verschwunden.

Wer nur eigene Plattformaufrufe genehmigen kann, erreicht sie über den Posteingang. Posteingang und Genehmigungen verwenden bei der Navigation sofort zwischengespeicherte Daten. Diese gelten 30 Sekunden als aktuell; ungenutzte Einträge bleiben 30 Minuten gespeichert. Bei Aktualisierungsfehlern bleiben vorhandene Einträge in der Zeile des neuen Chats mit einem Symbol zum erneuten Laden sichtbar. Konto- und Organisationswechsel leeren weiterhin den Cache. **Workspace — projects** ist das Standardlayout der Gesprächsliste; `?sidebar=compact` und `?sidebar=comfortable` bleiben zum Vergleichen verfügbar.

Öffentlicher Chat und eingebettetes Widget unterstützen mehrzeilige Nachrichten: Enter sendet, Umschalt+Enter fügt eine Zeile ein, und eine laufende IME-Eingabe sendet nicht vorzeitig. Im Hauptchat, öffentlichen Chat und Widget pausiert das Lesen älterer Nachrichten das automatische Folgen. Streaming und Größenänderungen erhalten diese Position. Die Rückkehr zum Ende oder das bewusste Senden einer neuen Nachricht setzt das Folgen fort. Wiederverbinden und Laden des Verlaufs ziehen die Ansicht nicht nach unten.

Workflow-Ausführungen und Protokolle verwenden denselben Listenrahmen: Filter über den scrollbaren Zeilen, Navigation darunter. Workflow-Vorlagen verwenden denselben Weg von der Kategorie zur Bibliothek wie Agent-Vorlagen. Ein Test mit eingeblendetem Run-Panel bestätigt den Start dort statt zusätzlich per Erfolgsmeldung; Fehler bleiben ausdrücklich sichtbar. Workflow-Textfelder behalten beim Hover ihre Hintergrundfarbe, während Fokus und Validierung sichtbar bleiben.

Primäre Tabellen füllen den verbleibenden Arbeitsbereich; Filter, Spaltenüberschriften und Fußzeile bleiben beim Scrollen der Zeilen verfügbar. Vollständige lokale Listen werden vor der Aufteilung sortiert und zeigen 50 Einträge pro Seite. Bei **1 / 1** bleibt die Fußzeile sichtbar; nicht verfügbare Richtungen sind deaktiviert. Serverseitige Listen behalten ihre Paginierung. Virtuelle Tabellen, Projektchats und Wissensdokumente behalten das schrittweise Nachladen und echte Lade-/Gesamtzahlen statt erfundener Seitenzahlen. Eingebettete Berichte und Konfigurationsmatrizen behalten ihr eigenes Layout.

Kategorien, Symbole und Tags von Datensätzen sind neutral gestaltet; Fehler behalten ihre Warnfarbe. Einstellungen trennen Bewertung von Generierung und Verbesserung. Beim Ändern eines Hilfsmodells bleiben Speichern und Abbrechen an ihrem Platz, ohne Änderungen deaktiviert. Die Erläuterung zum Ersatzmodell bleibt stabil.

Die Freigabe verwendet dieselben kompakten Felder, Menüs und Zeilen wie die übrige Konsole. Ein fehlgeschlagener erster Abruf zeigt einen Fehler und Erneut versuchen. Ein späterer Dienst- oder Netzwerkfehler kann bereits geladene Personen erhalten. Eine verweigerte Berechtigung oder entfernte Ressource blendet zwischengespeicherte Zugriffszeilen und Bearbeitung aus. Eine fehlgeschlagene Mitgliedersuche bietet einen eigenen Wiederholungsversuch statt eine leere Personenliste zu behaupten.

Apps ermittelt vor dem ersten Rundgangschritt die tatsächlich vorhandenen Ziele; der Zähler enthält keine nicht verfügbaren Bedienelemente. Der letzte sichtbare Schritt bietet Fertig. Hilfe bleibt im festen Kopfbereich der App-Ansicht erreichbar, auch wenn andere Optionen eingeklappt sind.

Wenn ein Agent etwas auf der Plattform anlegt oder ändert, zeigt seine Antwort das Objekt als Karte: einen Agent, eine Routine, eine Tabelle, Einträge, Aufgaben, einen Workflow, eine Wissensbasis, einen Skill, ein Projekt oder wer Zugriff hat. Die Karte zeigt den aktuellen Stand und nur die Aktionen, die du ausführen darfst. Geänderte Einträge zeigen den alten und den neuen Wert, und **Rückgängig** stellt den alten wieder her; vom Agent hinzugefügte Einträge bleiben. In einem per Link geteilten Chat zeigen die Karten nur Name und Art des Objekts.

Auch was ein Agent ausführt oder liest, bekommt eine Karte. Ein Workflow-Lauf zeigt seine Schritte und den Grund eines Fehlers und lässt sich ab dem fehlgeschlagenen Schritt wiederholen. Eine Evaluierung vergleicht die beiden Erfolgsquoten und nennt die Antworten, deren Verbesserung oder Verschlechterung eine Wiederholung bestätigt hat. Kosten zeigen den laufenden Monat gegenüber dem Limit. Gibt ein Python-Skript Zeilen der Form `Name: Zahl` aus, werden daraus Balken, der Code ist einen Klick entfernt.

Eine Antwort aus einer Wissensbasis zeigt die Textstelle, auf der sie beruht, neben ihrer Seite, und **Im Dokument zeigen** öffnet die Datei auf dieser Seite. Die letzte App einer Antwort läuft im Chat oder im Seitenbereich, solange er geöffnet ist.

Auf breiten Bildschirmen beginnen Karten mit einem Bild ihres Inhalts: dem Gesicht eines Agenten, den ersten Zeilen einer Tabelle, den Dateiarten einer Wissensbasis, den ersten Schritten eines Workflows. Apps beginnen mit der Seite selbst. Projekte und Datensätze beginnen mit einer eigenen Zeichnung. Der Status oder die Anzahl der Dokumente oder Chats steht in der Ecke; auf dem Telefon sind diese Listen einfache Zeilen, und ein Ring um Avatar oder Symbol zeigt den Status.

Ein kleiner bernsteinfarbener Hinweis zeigt erforderliche Aufmerksamkeit an; sein Grund ist per Hover, Tastaturfokus oder Tippen erreichbar. Workflow-Karten konzentrieren sich auf Name, Beschreibung, Zugriff, Veröffentlichung und bestehende Aktionen. Auslöser, Knoten, Tags und Ausführungsstatistiken bleiben im Editor, in Filtern oder im Verlauf. Tags werden in einem Feld eingegeben; Tastatur- und Duplikatbehandlung bleiben erhalten.

Ressourcenkataloge verwenden zurückhaltende Abstände, neutrale Metadaten und einheitliche Aktionen. Projekte, Wissensbasen und Datensätze behalten Zugriff, Größe und wichtige Verknüpfungen ohne Zeitstempel auf den Karten. Karten für MCP-Server zeigen ihren Zustand als Ring um das Symbol statt als Statusabzeichen: grau in Gebrauch, bernsteinfarben bei einem Entwurf oder wenn etwas Aufmerksamkeit braucht, gestrichelt archiviert oder ausgeschaltet. Zeigt man auf eine Karte, steht der Zustand als ein Wort unter dem Bild, und Screenreader lesen dasselbe Wort vor. Karten bekommen beim Zeigen einen dunkleren Rand und geben beim Klicken nach.

Tabellen öffnen sich auf ihrer eigenen Startseite statt in einer Galerie: eine Liste mit einem Filter danach, wem sie gehören, Vorlagen, angeheftete Tabellen mit Live-Vorschau und eine Liste der letzten Änderungen; siehe [die Tabellen-Startseite](virtual-tables.md#tables-home).

In Build haben Anweisungen eine eigene Schreibfläche; Modell und die optionalen Variablen, Sprache und ersten Nachrichten teilen ein Panel mit Trennlinien. Das Hauptmodell bleibt sichtbar. Thinking und Answer format bleiben in den Modelleinstellungen; fehlende Pflichtkonfiguration und Validierungsfehler bleiben erreichbar.

In Build zeigt First messages Karten mit Symbol, Titel und Nachricht. Öffnen Sie eine Karte, um sie zu bearbeiten. Beim Speichern eines bearbeiteten Beispiels bleiben die anderen Beispiele im Entwurf. Skills, Context und Knowledge search in Toolbox verwenden auswählbare Zeilen. Zuvor verwendete Modelle bleiben in der gemeinsamen Liste Models sichtbar. Deaktivieren Sie Vorgeschlagene Prompts anzeigen, um im neuen Chat mehr Inbox-Einträge zu sehen.

Variables, Voice, First messages, Run reviewers, Approval reviewer, Tool-call judge, Alerts und Tracing beginnen eingeklappt; ihre Zusammenfassungen zeigen die aktuelle Konfiguration. Öffnen Sie den Bereich, den Sie ändern möchten. Erforderliche Einstellungen und Validierungsfehler bleiben erreichbar. Model bleibt geöffnet; Links zur Voice-Einrichtung öffnen den passenden Tab.

Der Anweisungseditor passt seine Höhe an das Fenster an; ziehen Sie seinen unteren Rand, um ihn zu verlängern. Bei einem bestehenden Modell bleiben Anbieter und Modell sichtbar; **Verbindungseinstellungen** enthält Endpunkt, Autorisierung, API und Region. Fehlende Pflichtangaben oder ein abgelehntes Feld öffnen den Bereich.

Beim Erstellen eines Projekts geben Sie zuerst Namen, Arbeitsbereich und Zielgruppe an. **Anweisungen und Voreinstellungen** enthält die optionale Beschreibung, Anweisungen und den Start-Agenten. Ein Validierungsfehler in einem dieser Felder öffnet den Bereich. Bei Tabellen mit vielen Spalten zeigt **Datensatz hinzufügen** die ersten Felder, Pflichtwerte, Dokumentinhalte und aus dem Raster vorbelegte Werte. Öffnen Sie **Weitere Felder**, um die übrigen optionalen Eigenschaften auszufüllen.

Organisationen bietet eine Suche nach Namen und Slugs der Mitgliedschaften; die Trefferzahl steht in derselben Leiste. Leeren der Suche zeigt wieder alle Mitgliedschaften.

Die AI-Architect-Karte steuert die Verfügbarkeit für die Organisation ohne zusätzliche Agent-Builder-Aktion. Modell, Anweisungen und Wissen bleiben unter Agents bearbeitbar. Persönliche, Organisations- und Deployment-Einstellungen sind eine Spalte gerahmter Karten mit demselben Kopf: Titel, sichtbare Beschreibung und eine optionale Aktion rechts, ohne Symbolkachel. Zeilen setzen die Beschriftung links und das Steuerelement rechts. In schmalen Karten wechseln größere Auswahllisten in eine eigene rechtsbündige Zeile. Die Hauptaktion einer Listenseite - **Ins Team einladen** (Invite teammate), **Neue Gruppe** (New group), **Zuordnung hinzufügen** (Add mapping), **Neuer Befehl** (New command), **Schlüssel erstellen** (Create key) - steht rechts in ihrem Kopf.

Die Ich-Ansicht besteht aus Karten, die Sie anordnen können. Sie beginnt mit dem, was auf Ihre Entscheidung wartet, dann folgen Ihr Zeitraum, Ihr Tag - die für heute geplanten Routinen und Ihre offenen Aufgaben der Woche -, Ihre letzten Chats, Projekte und Agents, die laufende Arbeit dieser Agents und was sie zuletzt erstellt haben. Die Karten mit Wartendem und laufender Arbeit verschwinden von der Seite, solange sie leer sind.

Die Teile des persönlichen Dashboards laden unabhängig voneinander, und ein fehlgeschlagener Lesevorgang kann erneut versucht werden. Der Arbeitsbereich hat weder auf dem Smartphone noch auf dem Desktop eine Schaltfläche zum Erweitern; eine Größenänderung des Fensters behält nicht gespeicherte Felder.

Die Kontexteinstellungen zeigen kompakte Dateizeilen mit Einstellungen für die Nutzung durch den Agenten. Lange Beschreibungen strecken benachbarte Dateien nicht mehr; ausschließlich eingefügter Kontext erhält einen neutralen Hinweis. Availability zeigt das Plattformlogo neben dem Botnamen. Beim Teilen einer App stehen Seitenlink und Personen mit Zugriff zuerst. Ablaufdatum, Versionsbindung, Einbettung und Passwort sind zunächst unter Link-Einstellungen eingeklappt. Aktive Einschränkungen bleiben als Kennzeichnungen sichtbar; Einklappen erhält die Bearbeitung.

Auf Telefonen verwendet die Kanalregistrierung eine kompakte Plattformauswahl. Abbrechen eines neuen Kanals, eines neuen Tresorschlüssels oder einer Schlüsselrotation löscht die eingegebenen Zugangsdaten. Kanal- und Tresorformulare sperren Bearbeitung und Schließen während des Schreibvorgangs; eine Ablehnung erhält die Werte zur Korrektur und Wiederholung. Kanalbearbeitung und Schlüsselrotation halten ihre Aktionsleiste auch in niedrigen Fenstern sichtbar.

Auf Telefonen zeigt eine neue Kontextdatei den Quelltexteditor vor optionalen Details. Details nennt den wirksamen Zugriff auch im eingeklappten Zustand; öffne den Bereich, um Beschreibung oder Zugriff zu ändern. Eine abgelehnte Beschreibung öffnet den Bereich automatisch zur Korrektur.

Formulare für neue Projekte, Kontextdateien und Datasets fragen vor dem Verwerfen eines Entwurfs. Bleiben erhält ihn, Verwerfen setzt ihn zurück. Beim Anlegen sind Felder, Abbrechen, Schließen und Escape bis zum Ende des Schreibvorgangs gesperrt. Eine Ablehnung erhält die Werte und erlaubt wieder die Bearbeitung. Der Kontextquelltext ist währenddessen schreibgeschützt.

Bei mehreren abgelegten Kontextdateien bietet das Schließen nur Bleiben oder Verwerfen; mit Erstellen werden sie der Reihe nach verarbeitet. Dataset-Details und Fallformulare sperren beim Speichern ebenfalls Felder und Schließen, einschließlich des Formular/JSON-Wechsels. Speichern bleibt in kurzen Telefonfenstern erreichbar.

Beim Start der MCP-Anmeldung bleibt das Formular offen, bis das Zustimmungsziel bereitsteht. Ein abgelehnter Start erhält die Werte für Korrektur und Wiederholung.

Beim Bearbeiten eigener Slash-Befehle fragt die Konsole vor dem Verwerfen eines Entwurfs. Während des Speicherns sind Felder und Schließen gesperrt; eine Ablehnung erhält den Entwurf. Auf Telefonen stehen die Aktionen in einer eigenen Zeile mit Touch-Zielen. Ein laufender Umschaltvorgang sperrt konkurrierende Aktionen; Löschen verlangt Bestätigung. Auch MCP-Verbindungsformulare sperren Felder und Schließen beim Speichern.

Die Konsole ist die Webanwendung, über die alles andere auf dieser Site
konfiguriert wird. Diese Seite ist die Landkarte: wofür jeder Bereich da ist,
und welche Seite ihn ausführlich erklärt.

Wenn du Projekteinstellungen, den Organisationsnamen, das Ausgabenlimit, die Sprachvorgaben, die Aufbewahrungszeiten, einen Skill oder eine Kontextdatei bearbeitest, fragt die Konsole vor dem Verlassen, ob du speichern, verwerfen oder bleiben möchtest. Das gilt auch beim Wechsel von einer bearbeiteten Skill-Ressource zu einer anderen Datei. Ein abgelehnter Speichervorgang lässt den Entwurf offen; **Datei speichern** (Save file) verwirft ihn erst nach der Bestätigung des Servers. Während dieses Speichervorgangs ergänzter Text bleibt ungespeichert.

Auf dem Telefon zeigen Wissensbasis-Dokumente und Organisationsmitglieder beschriftete Zeilen mit sichtbaren Aktionen. Das Entfernen eines Mitglieds erfordert eine Bestätigung; bei Ablehnung bleibt sie offen. Dialoge zum Erstellen einer Wissensbasis, zur Verarbeitung und zum Embedding-Anbieter sperren während des Speicherns ihre Felder und bleiben offen; nach einer Ablehnung lassen sie sich wieder bearbeiten und schließen. Ein fehlgeschlagener Dokumentdownload zeigt einen Fehler und kann erneut versucht werden.

Wenn du die Frage oder den Suchbereich der Wissenssuche änderst, werden bisherige Ergebnisse entfernt und die laufende Anfrage abgebrochen. Eine verspätete Antwort kann die Ergebnisse einer neueren Suche nicht ersetzen.

Im öffentlichen Chat kannst du während des Verbindungsaufbaus schreiben. Send wird erst aktiviert, wenn der aktuelle WebSocket geöffnet ist. Eine neue Unterhaltung wartet auf ihre eigene Verbindung; ein früher Klick kann die erste Frage nicht unbemerkt verlieren.

Wenn Sie einen einzelnen Screen suchen, ist der schnellste Weg das **"?"** in
der Kopfzeile einer Seite — es spielt den Rundgang dieser Seite ab, und eine
Seite, deren Kopfzeile kein "?" trägt, hat keinen Rundgang abzuspielen. Der Chat
hat keine Kopfzeile: Seine Tipps stehen in den Chat-Einstellungen, den Reglern
neben dem Mikrofon.

Ressourcenlisten, darunter Inbox und Routines, füllen auch im leeren Zustand die verbleibende Seitenhöhe. Routines bietet Vorlagen im Erstellungsformular statt in einem eigenen Ideenbereich an.

Im Chat sind Agentenporträts größer und ohne Ringe. Im Hauptchat schwebt der Files-Schalter über dem Gesprächsverlauf und bleibt beim Öffnen und Schließen des Bereichs an seinem Platz. Eingebettete Chats behalten ihn im Eingabefeld. Reduzierte Bewegung wird berücksichtigt. Die Chat-Einstellungen zeigen zuerst das aktuelle Modell. Unter **Modell ändern** lassen sich vorausgefüllter Anbieter und Modell bearbeiten; erst die Bestätigung übernimmt die Änderung. Anhangskarten stehen ohne zusätzliches Schattenpanel über dem Eingabefeld.

Seiteneinführungen und Erläuterungen zu Einstellungen sind über das Informationssymbol neben der Überschrift erreichbar. Aktuelle Zusammenfassungen und Warnungen vor destruktiven Aktionen bleiben sichtbar.

Bei Agenten, Skills, Context und im Ausführungsverlauf öffnet **Filter** zusätzliche Optionen auf jeder Bildschirmgröße und zeigt die Anzahl aktiver Filter. Jeder Filter ist eine Zeile mit seinem aktuellen Wert, und die Auswahl öffnet sich neben dem Menü.

Agentenkarten zeigen Veröffentlichung und Zugriff direkt. Skills- und Context-Karten behalten Dokumentvorschau, Zusammenfassung, **Verwendet von** (Used by) mit Agentenporträts und **Zu einem Agenten hinzufügen** (Add to an agent) sichtbar. Kategorie und Zielgruppe stehen neben der Aktion. Zum Löschen eines Skills oder einer Kontextdatei öffnen Sie den Editor und das Drei-Punkte-Menü neben **Freigeben** (Share); dies erfordert eine Bestätigung und Bearbeitungsrechte.

Namen, Navigation und Formularwerte verwenden kräftigen Vordergrundtext; Metadaten
bleiben nachgeordnet. Hauptaktionen haben eine kontrastreiche neutrale Fläche. Glass
behält das native Material, gibt Inhalten, Karten und Menüs aber deckendere
Leseflächen.

Organisations-, Agenten- und Projektregister haben passende Symbole. Budgetzeilen
zeigen Agentenporträts.

Eine Schaltfläche, die nur aus einem Symbol besteht, nennt sich in einem Tooltip, wenn der Zeiger darauf liegt oder die Tastatur sie erreicht. Das ⓘ neben einem Seitentitel öffnet sich, wenn der Zeiger darauf ruht, und bleibt nach einem Klick offen; Übersicht, Einstellungen und Administration erklären dort, wofür die Seite da ist.

Generierte Porträts sind der Blob der Landingpage: ein weicher Körper mit Glanzlicht und zwei kapselförmigen Augen, für jede Person und jeden Agenten etwas anders gestaucht, gestreckt und blickend, in einem von sechs Dämmerungspastellen (oder der im Menü des Agenten gewählten Farbe), auf einer Scheibe in dieser Farbe - hell im hellen Design, dunkel im dunklen. Ruhende Gesichter blinzeln und schauen sich um, sobald der Zeiger irgendwo auf ihrer Karte oder Zeile liegt, arbeitende Agenten bewegen sich von selbst und blicken beim Nachdenken nach oben. Personen und Organisationen ohne Foto zeigen ihre Initialen, eine Person in der in ihrem Profil gewählten Farbe.

Das Gesicht im leeren Chat und auf der Seite „nicht gefunden“ folgt dem Zeiger mit den Augen und hüpft beim Klicken. Am Rand angedockt, schaut der Starter des Assistenten so weit hervor, dass ein Auge zu sehen ist. Bei reduzierter Bewegung bewegt sich nichts davon.

Eingebettete Agenten bekommen dasselbe Gesicht. Hochgeladene Bilder bleiben erhalten. Neue Starteragentenbilder gehören zur gleichen Familie; vorhandene gespeicherte Bilder werden nicht automatisch ersetzt.

Die Chat-Einstellungen zeigen Browser und Work on vor Permissions.
Gesprächsbenachrichtigungen und Kontoverbindungen bleiben unter den
Freigabeeinstellungen.

Die Chat-Einstellungen haben eine feste Überschrift und Schließen-Schaltfläche über dem scrollbaren Inhalt. Informationssymbole erklären Modell, Browser, Work on und Berechtigungsmodi bei Bedarf; die Erklärung des ausgewählten Modus bleibt sichtbar. Unter **Knowledge bases → Integrations** passen sich kompakte Panels für Integrationen und Dienstverbindungen ihrem Inhalt an; Erläuterungen stehen hinter Informationssymbolen.

Die Agenten einer Unterhaltung sind nach ihrer letzten Nachricht oder ihrem letzten übergeordneten Lauf sortiert, die neuesten zuerst. Die eingeklappte Chat-Leiste behält die volle Avatargröße bei, überlagert bis zu drei Bilder und blendet ältere Teilnehmer aus; die vollständige Liste bleibt im Tooltip verfügbar. Solange noch kein Teilnehmer der Unterhaltung bekannt ist, erscheint in der Seitenleiste ein neutraler Kreis an der Stelle des Avatars.

Ist **Alles freigeben** (Approve everything) nicht verfügbar, unterscheiden die Chat-Einstellungen zwischen fehlender Entscheidungsberechtigung und einer Organisationsrichtlinie, die pauschale Zustimmung deaktiviert. Wer Genehmigungen entscheiden darf, erhält einen Link zu **Budget und Genehmigungen**, um die Richtlinie ausdrücklich zu ändern. Der Chat ändert die Organisationsrichtlinie niemals automatisch.

Der Eingabebereich zeigt den aktiven Genehmigungsmodus bei jeder Breite neben dem Agenten, sodass Genehmigungen sichtbar bleiben statt hinter einem Menü. Darüber lässt sich der gespeicherte Modus vor dem Senden ändern. Es gelten dieselben Berechtigungen und Organisationsrichtlinien wie in Chat controls. Automatisch genehmigte Aufrufe behalten ihre genehmigten Audit-Einträge; nur tatsächlich ausstehende Aufrufe zeigen eine Aufforderung zur Entscheidung.

Auf dem Smartphone öffnen sich Dialoge als Sheets vom unteren Rand über die volle Breite, mit einem Griff oben, und fokussieren beim Öffnen kein Textfeld, sodass die Tastatur erst erscheint, wenn Sie ein Feld antippen. Kompakte Seitenköpfe zeigen Titel und Aktionen in einer Zeile, wenn genug Platz ist. Die Context-Beschreibung öffnet sich über die Editorleiste.

Kontextbezogenes Teilen öffnet sich am unteren Rand des Smartphones und bleibt innerhalb des verfügbaren Platzes oberhalb der Tastatur. Der Kopf bleibt sichtbar, während der Inhalt scrollt. In der mobilen Gesprächsliste werden Titel direkt bearbeitet; Teilen ersetzt den Listeninhalt. **Zurück** stellt die Liste wieder her. Die Suche ersetzt die Liste vorübergehend. Escape bricht zuerst die Titelbearbeitung ab, bevor es die Liste schließt. Schaltflächen behalten auf dem Smartphone ihre Desktopgröße, und ein unsichtbarer 44-px-Ring um jede nimmt die Berührung auf; Formularfelder und Auswahlfelder sind 40 px hoch, Texteingaben verwenden 16 px Schrift. Die Befehlssuche hält Suchfeld und Schließen sichtbar, während Ergebnisse scrollen.

Die Suchfelder der Kataloge bleiben sichtbar und bedienbar, während die Listen laden; eingegebene Filter bleiben erhalten. Während Posteingang und Startvorschläge auf der Seite für einen neuen Chat laden, zeigen beide Platzhalter in ihrer endgültigen Größe, und ein leerer oder ausgeblendeter Posteingang behält den Platz seiner Zeile über dem Eingabefeld, sodass Begrüßung und Eingabefeld nicht springen.

Auf dem Smartphone bleiben die Hauptaktionen sichtbar; weitere Befehle öffnet **Weitere Seitenaktionen**, die letzte Schaltfläche der Zeile. Lange Seitenbeschreibungen werden auf zwei Zeilen gekürzt, der Zeitraum des Dashboards wird zu einer Kalenderschaltfläche in der Tab-Zeile, und Tabellenzeilen verlieren die Spalte für die Mehrfachauswahl, behalten aber die Schaltfläche, die einen Datensatz öffnet. Inbox-Filter und Tabellenformat werden über Auswahllisten gewählt. Persönliche Einstellungen und Instanzverwaltung bieten auf dem Smartphone ein Menü mit kurzen Abschnittsbeschreibungen. Projekt- und Workspace-Dateien öffnen sich im Vollbildleser; der Zurück-Pfeil führt zu den Ordnern. Im Workflow-Schritteditor wählst du Einstellungen, Eingabe oder Ausgabe. Beim Wechsel bleiben Änderungen erhalten; auf dem Desktop stehen die Bereiche weiterhin nebeneinander.

Jede ausdrückliche Aktion **Neuer Chat** (New chat) fokussiert den Editor erneut, auch bei einem leeren Entwurf; die Vergabe einer Gesprächs-ID während des Schreibens fordert keinen Fokus an.

Markdown-Felder und Dateieditoren bleiben in der Seite und haben keine eigene vergrößerte Ansicht; eine lange Notiz auf dem Workflow-Canvas scrollt in ihrer Karte. Beschreibung und Kategorie eines Skills lassen sich über dem Editor aufklappen. Das Chat-Eingabefeld benötigt weniger Platz und begrenzt lange Entwürfe anhand der verfügbaren Bildschirmhöhe. Beim Öffnen der Navigation erhält das Panel den Fokus; mit Tab sind dessen Bedienelemente weiterhin erreichbar. Auf Telefonen öffnet sich der Workflow-Canvas mit dem ganzen Ablauf im Blick und startet mit ausgeblendeter Minimap.

Auf Telefonen bleiben Beschreibung, Kategorie und Dateiverwaltung in Skill- und Kontexteditoren beim Schreiben eingeklappt. Eine Schaltfläche wechselt zwischen Quelltext und Vorschau. Apps bietet schwebende Zurück- und Optionsschaltflächen; die Optionen zeigen Titel, Version, Design und Freigabe.

Seitenüberschriften verwenden die Abstände des umgebenden Layouts ohne Verdopplung. Karten, Seitenleistenzeilen, Tabs und leere Zustände haben auf dem Desktop kompaktere Abstände; Bedienelemente behalten größere Touchflächen.

Sekundäre Schaltflächen und Filter teilen eine deutlichere Füllfläche, kontrastreiche Beschriftungen und klare Zustände bei Hover, Betätigung und geöffnetem Menü. Die Modellauswahl im Chat verwendet denselben Stil.

Persönliche Einstellungen verwenden am Desktop horizontale Tabs und am Telefon ein Abschnittsmenü. Erläuterungen öffnen sich über Informationsschaltflächen; Feldanforderungen, Validierungsfehler und Warnungen vor Löschaktionen bleiben sichtbar. Konto enthält Passwortänderungen und aktive Sitzungen.

Gesprächstitel stehen in der Chatliste zuerst, Agentennamen und Aktivität darunter. Suche, Filter, das Board und Neuer Chat teilen sich die Kopfzeile. Die Aktionen einer Zeile erscheinen über ihrem Ende, solange der Zeiger darauf liegt oder sie den Fokus hat, sodass der Titel sonst die ganze Breite hat. Kopfzeilenfilter öffnen sich unter ihrer Schaltfläche. Zur Leiste eingeklappt, behält die Liste über den Gesichtern nur **Neuer Chat**; Suche, Filter und das Board kehren zurück, wenn sie geöffnet wird. Die Begrüßung im Hauptchat zeigt den aktiven Agenten.

Wenn die Gesprächsliste freien Platz hat, öffnet sie ältere Datumsgruppen, bis der Bereich gefüllt ist. Projektgruppen beachten ebenfalls die gespeicherten manuellen Entscheidungen: Eine eingeklappte Gruppe bleibt geschlossen, bis du sie wieder öffnest, auch beim Wechsel des aktiven Gesprächs.

Profilfelder stehen bei genügend Platz nebeneinander.

Einstellungsseiten speichern über eine Leiste am Fuß der Einstellungsspalte, die nur erscheint, solange etwas ungespeichert ist: **Unsaved changes**, **Discard** und **Save**. Auf einer Seite mit mehreren Formularen, etwa Profil oder KI und Dienste, speichert **Save** die geänderten nacheinander und hält beim ersten abgelehnten an, das seinen Entwurf behält. Steuerelemente, die bei Änderung sofort gelten, erreichen die Leiste nie. Der APNs-Schlüssel, **Passwort aktualisieren** (Update password), der Editor für Slash-Befehle, der Konsolenkatalog und die Rolleneditoren behalten eigene Schaltflächen.

Eine Fähigkeitskarte hat einen Bereich zum Öffnen der Einstellungen und einen separaten Schalter zum Aktivieren. Beispiele stehen im Einstellungsbereich hinter dem Informationssymbol; die Illustration der Galerie wird dort nicht wiederholt.

Dialoge für Vorlagenkategorien passen sich ihrem Inhalt an; die Auswahl einer Branche für Agenten oder Skills öffnet die größere Bibliothek. Auf dem Telefon erscheinen die Stile als kompakte Zeilen mit Miniaturen.

Anweisungen für Agenten und Projekte haben eine kompakte gemeinsame Leiste für Titel, Hilfe und Quelltext/Vorschau. Prompt-Variablen sind zunächst eingeklappt und zeigen eine Zusammenfassung der Konfiguration; Öffnen und Schließen erhält Ihren Entwurf. Text- und Dateieditoren behalten auf dem Telefon gleichmäßige Außenabstände. Texteingaben nutzen dort größere Schrift, ohne Desktop-Felder zu vergrößern.

Auf dem Telefon wechselt das Nachrichtenfeld beim Fokussieren in eine kompakte Schreibzeile mit Anhängen und Senden. Agentenauswahl und Spracheingabe bleiben unter **+** erreichbar. Begrüßung und Verbindungsvorschläge treten beim Schreiben zurück; Ergänzungsmenüs passen sich der verfügbaren Höhe an. Beim Fokuswechsel zum Senden bleibt das Layout stabil.

Beim Öffnen des Hauptchats erhält das Eingabefeld den Fokus, sobald es beschreibbar ist, auch wenn während des Verbindungsaufbaus noch die Navigationsschaltfläche fokussiert war. Ein währenddessen bewusst verwendetes Bedienelement behält den Fokus.

Tippen Sie auf dem Smartphone unter der letzten Antwort auf **Antworten** oder halten Sie den Bereich neben einer Nachricht gedrückt, um ihre Aktionen zu öffnen. Siehe [Reaktionen und Nachrichtenaktionen](#reactions). Am Desktop erscheinen die Aktionen, wenn der Zeiger auf der Nachricht ruht.

Die HTML-Vorschau lädt Bilder mit relativen Pfaden ausgehend vom Ordner der HTML-Datei mit Ihren bestehenden Zugriffsrechten. Fehlt ein Bild, bleibt der Rest der Seite sichtbar.

CSS-Importe, Bilder und Fonts werden relativ zum Stylesheet über dieselbe autorisierte Dateiquelle aufgelöst. Vorschauen erlauben vier verschachtelte Ebenen, 64 Ressourcen, 8 MiB Eingabedaten und 16 MiB expandierte Ausgabe. Dateilinks behalten ihre ursprüngliche Konversation oder ihren lokalen Ordner, gespeichert mit dem Verlauf des Turns. Eine Änderung von Work on leitet sie nicht um. Ältere Turns ohne gespeicherte Herkunft erhalten keine geratenen Links. Lokale Dateien benötigen weiterhin eine aktuelle native Ordnerfreigabe.

Dateilink-Metadaten speichern für lokale Schritte nur eine opake Herkunftskennung. Die Ordnerzuordnung bleibt auf dem initiierenden Desktop und ist auf Konto und Organisation begrenzt; andere Teilnehmer und Computer können diese Links nicht auflösen. Ältere Herkunftsangaben mit einem lokalen Pfad werden beim Lesen gespeicherter Schritte weggelassen.

Die **Visuelle Karte** (Visual map) im Agenten-Builder passt die gesamte Konfiguration beim Öffnen und bei Größenänderungen ein. **Ansicht zurücksetzen** (Reset view) passt sie nach Verschieben oder Zoomen erneut ein. Große Gruppen zeigen sechs Einträge und die verbleibende Anzahl; wählen Sie eine Gruppe für die vollständige, scrollbare Liste. Die Workflow-Minimap zeigt den gesamten Graphen und wechselt den Ausschnitt, ohne den Zoom zu ändern.

Das Testpanel im Builder lässt sich auf den ganzen Arbeitsbereich erweitern, ohne Unterhaltung oder ungesendeten Text zurückzusetzen. Der Vergleich zweier Versionen öffnet diesen Bereich automatisch; die Vollbild-Schaltfläche oder Escape führt zum Builder zurück. Die Versionsauswahl hat eine eigene Zeile, damit die Teststeuerung auch in schmalen Panels nutzbar bleibt. Auf dem Telefon wechseln die Versionsschaltflächen zwischen den verglichenen Chats; beide Gespräche laufen weiter und behalten ihre Entwürfe. Der gemeinsame Prompt erreicht weiterhin beide gleichzeitig.

Das Löschen eines einzelnen Eintrags aus einer Liste, etwa eines Dokuments, eines Chats, einer Routine oder eines Kommentars, fragt nicht nach. Seine Zeile wird vier Sekunden lang zu **Rückgängig** (Undo); erst danach wird das Löschen gesendet, oder sofort, wenn Sie die Seite schließen. Weiter reichende Löschungen, etwa einer Organisation, eines Agenten, eines Mitglieds oder eines Vault-Schlüssels, fragen weiterhin nach.

Die Navigation erhält gemeinsame Seitenlayouts ohne Überblenden oder Einblenden statischer Einstellungsabschnitte. Der obere Fortschrittsbalken erfasst auch Navigation über Aktionsschaltflächen. Die Unterstreichung der Tabs bewegt sich zwischen den tatsächlichen Beschriftungen; bei reduzierter Bewegung bleibt sie statisch. Dashboard-Karten warten auf die gespeicherte Anordnung, berechtigungsabhängige Seiten auf deren Prüfung. Verwaltungslisten beginnen mit einem Ladezustand statt einer vermeintlich leeren Liste. Gruppen- und App-Autorenfilter reservieren ihren Platz beim Laden.

Auf dem Smartphone halten gesendete Nachrichten unterhalb der schwebenden Chat-Schaltflächen an, damit das Benutzerbild sichtbar bleibt. Der Gesprächsanfang und der reservierte Platz für eine Antwort berücksichtigen denselben Abstand zur Werkzeugleiste; Desktop und eingebettete Chats behalten ihren kleineren Abstand.

Standardagenten schließen einmalige Anfragen ab, ohne die Antwort durch eine optionale Automatisierungsfrage offen zu halten. Fragen klären notwendige Entscheidungen zur aktuellen Aufgabe oder zu einer angefragten beziehungsweise akzeptierten Automatisierung. Optionale Einrichtungskarten bleiben unverbindliche Vorschläge und blockieren den Abschluss nicht.

Die kompakte Quellen-Schaltfläche unter einer Antwort schaltet Sources neben dem Gespräch um, auf dem Smartphone als vollbreites Panel. Erneutes Anklicken schließt das Panel; eine andere Antwort wechselt die Quellen. Zitate öffnen das Panel und fokussieren die zitierte Passage. Browserkarten schalten ebenfalls ihr Seitenpanel um; die Auswahl eines Tabs darin lässt es geöffnet. Files und Sources teilen sich den Seitenbereich: Das Öffnen eines Panels ersetzt das andere. Webquellen zeigen das ohne Referrer geladene Favicon oder ein bekanntes Dienstlogo; bei fehlendem Symbol bleibt der Globus. Wissensquellen behalten ihre Dateisymbole und die Originaldokumentansicht.

Weblinks in Antworten verwenden dieselbe Favicon-Regel unabhängig von MCP-Verbindungen. Symbole unbekannter Seiten werden über den Proxy unter derselben Origin wie die Konsole und den festen Symboldienst von DuckDuckGo geladen. Dieser erhält nur den Hostnamen, keine Cookies oder IP-Adresse des Lesers, URL-Pfade oder Abfrageparameter. Der Proxy verweigert Weiterleitungen, nicht-rasterbasierte Inhalte und Symbole über 64 KiB; das Zeitlimit beträgt drei Sekunden. Bei fehlenden oder nicht erreichbaren Symbolen erscheint ein Globus. Inaktive Transkriptansichten laden weder entfernte Bilder noch Symbole unbekannter Seiten.

Ein fehlgeschlagener Chat-Run zeigt seinen Fehler getrennt von der Antwort und außerhalb der eingeklappten Tool-Schritte, auch nach dem Neuladen. Inhaltsfilter des Anbieters erhalten eine ausdrückliche Erklärung; rohe Anbieterantworten und unbekannte historische Fehlermeldungen werden nicht in geteilte Transkripte kopiert. Teilergebnisse bleiben sichtbar, und fehlgeschlagene Arbeit erscheint nicht als abgeschlossen.

Anhänge bleiben innerhalb des Eingabefelds in einer horizontal scrollbaren Zeile. Sichere Bilder zeigen beim Hochladen eine lokale Vorschau; ein Spinner zeigt laufende Uploads ohne erfundene Prozentangabe. Tab-Unterstreichungen und Segmentmarkierungen gleiten zwischen Optionen; bei reduzierter Bewegung wechselt die Auswahl sofort.

Gib im Chatfeld `-`, `*` oder `1.` und ein Leerzeichen ein. **Umschalt+Enter** setzt die Liste fort. **Tab** und **Umschalt+Tab** ändern den Einzug. In einem leeren Eintrag beenden **Rücktaste** oder **Umschalt+Enter** die Liste. **Enter** sendet die Nachricht als Markdown. Für die Syntaxhervorhebung beim Schreiben beginne einen Codeblock mit drei Backticks und einem Sprachnamen wie `python`.

Ohne Empfänger bleibt die Schaltfläche zum Senden deaktiviert. Du kannst den Entwurf weiter bearbeiten. Wähle zum Senden einen Agenten oder Workflow. Bei leerem Eingabefeld stellt **Cmd+Z** oder **Strg+Z** den zuletzt gelöschten Text dieses Chats wieder her. Bereits gesendete Dateien bleiben bei der ursprünglichen Nachricht.

Falls die Agentenliste nicht lädt, öffne die Auswahl und versuche es erneut. Bei einer fehlgeschlagenen Aktualisierung bleibt deine Auswahl erhalten. Beantwortete Fragen zeigen die gewählten Bezeichnungen. Lange Antworten werden innerhalb der Karte umgebrochen.

Neue Chats zeigen bis zu vier Einstiege des aktiven Agenten unter dem Eingabefeld, auf dem Telefon zwei darüber. Ein Klick fügt den Einstieg zum bearbeitbaren Entwurf hinzu. Beim Schreiben verschwinden die Vorschläge, ohne das Eingabefeld zu verschieben; ein leerer Entwurf stellt sie wieder her. Der statische Hinweis auf `/`-Befehle und `@`-Ressourcen bleibt beim Fokussieren des leeren Feldes sichtbar. Die Bestätigung eines IME-Zeichens sendet keine Nachricht.

Die Posteingangszeile erscheint im Eingabefeld eines neuen Chats, wenn Einträge vorliegen, und zeigt sie einzeln.

Der Hauptchat bietet ein breites Eingabefeld. Die Modellbibliothek zeigt verbundene Anbieter zuerst, mit Logos und großgeschriebenen Namen, mit einer gemeinsamen Liste Models und einem separaten Tab für Konto oder Schlüssel. Ein Klick wählt das Modell direkt aus. Fehlende Zugangsdaten lassen sich über die bestehenden Vault-Formulare im Auswahlfenster hinzufügen, auch mehrteilige Anbieterzugangsdaten. Berechtigungen und Modellvalidierung bleiben wirksam. Mikrofon und Senden wechseln beim Schreiben fließend.

Die Gesprächssuche durchsucht Titel und indexierte Nachrichtentexte, einschließlich lesbarer Archive. Ergebnisse zeigen Textauszüge mit hervorgehobenen Treffern und der Anzahl passender Nachrichten. Pfeiltasten und Enter öffnen ein Ergebnis. Suchfehler bieten eine Wiederholung, statt eine leere Liste vorzutäuschen.

## Konsolenerlebnis { #console-experience }

Installationsadministratoren bestimmen die Verfügbarkeit unter **Kontomenü → Admin → Deployment → Identität**. Organisationsadministratoren legen Anfangsvorgaben in den **KI und Dienste** ihrer Organisation fest. Mitglieder können diese unter **Einstellungen → Profil** für den aktuellen Arbeitsbereich ändern. **Posteingangsvorschau**, **Nachrichtenvorschläge**, **Begrüßung** und **Funktionshinweise** sind unabhängig. Ein installationsweit deaktiviertes Element bleibt unverfügbar; Organisationsvorgaben können Mitglieder überschreiben. Theme, Stil und Sprache gelten weiterhin kontoweit.

Eine ausgeblendete Posteingangsvorschau entzieht weder den vollständigen Posteingang noch die Genehmigungswarteschlange. Funktionshinweise umfassen allgemeine Einführungstexte und den Hinweis auf `/` und `@`; wesentliche Feldbeschriftungen und Tooltips bleiben verfügbar. Diese Einstellungen ändern die Darstellung, nicht Ressourcenberechtigungen oder Agentenverhalten.

**Einrichtungserinnerungen** folgen derselben Hierarchie: Installationsverfügbarkeit, Organisationsvorgaben und persönliche Auswahl. Bestimmen Sie, ob sie erscheinen und ob das Ausblenden 1, 3 oder 7 Tage dauert. Standard ist ein Tag. Der Server berechnet die Rückkehr für diese Mitgliedschaft; es entsteht weder ein Benachrichtigungszeitplan noch eine erfolgreiche Aufgabe. Der manuelle Einrichtungslink im Profil bleibt auch bei ausgeschalteten Erinnerungen erhalten.

Installationseinstellungen bieten außerdem einen optionalen Zeitpunkt **Ankündigung läuft ab**. Danach liefert der Server die Ankündigung nicht mehr aus; offene Seiten erhalten dies über die reguläre Statusabfrage. **Geplantes Wartungsende** ist nur informativ und öffnet die Anwendung niemals automatisch. Ein Administrator beendet die Wartung ausdrücklich. Datumsfelder zeigen die Gerätezeitzone und speichern Zeitpunkte mit Zeitzone in UTC.

Die Administration befindet sich im Kontomenü. Ihre Einstellungen verwenden gemeinsame Register und bewahren Entwürfe beim Abschnittswechsel. Erinnerungen und Notizen füllen den verbleibenden Arbeitsbereich, scrollen ihre eigenen Zeilen und behalten die Fußzeile **1 / 1**. Der normale Architect nutzt dieselbe Familie generierter Porträts wie andere Agenten; eigene hochgeladene Bilder bleiben erhalten. Posteingangsansichten teilen die Zeilendarstellung, und Kanban zeigt beim Ziehen die tatsächliche Karte. Spätere Einrichtungsschritte behalten den einheitlichen Aufbau aus Überschrift, Formular und Illustration; das Fortsetzen eines unveränderten Profils meldet keinen Speichervorgang.

### Navigation und Produkthinweise { #console-presentation }

Unter **Admin → Deployment → Identität → Verfügbarkeit der Konsole** wählt der Betreiber Navigationspunkte und optionale Produkthinweise für Organisationen. Unter **KI und Dienste → Konsole pro Rolle** wählt die Organisation eine integrierte Rolle, entwirft deren Navigation, prüft die Vorschau und speichert sie. **Einfacher Assistent** wählt Chat, Inbox, Projekte und Dokumente. Dies ist eine optionale Vorlage, kein neuer Standard für bestehende Konten.

Im Rolleneditor legt **Suche → Einstellungen** fest, ob persönliche Einstellungsseiten in der Befehlssuche erscheinen. **Einfacher Assistent** lässt diese Option deaktiviert. Mitglieder können die Einstellungen weiterhin über ihr Kontomenü öffnen.

Mitglieder können diese Auswahl unter **Einstellungen → Profil → Meine Navigation** weiter einschränken. Der Editor zeigt **Nutzen**, **Bauen** und **Verwalten** als eine Auswahl über der Liste - die Rollen, nach denen der Rollenschritt des Onboardings fragt, mit derselben Navigation. **Nutzen** behält Übersicht, Chat, Posteingang, Projekte, Apps und Dokumente. **Bauen** ist der Standard der Organisation: die geerbte Auswahl, die Organisation und Deployment folgt, wenn sie sich ändern. **Verwalten**, angeboten für Personen mit den Organisationseinstellungen, speichert jede Seite, die die Organisation anbietet, als eigene Liste.

Der Editor hat keine eigene Vorschau: Das Ergebnis ist die Seitenleiste daneben. Er führt die Bereiche in einer Spalte auf, von oben nach unten wie die Seitenleiste, die er bearbeitet, behält in seiner Fußzeile nur Verwerfen und Speichern und öffnet sich auf dem Smartphone als Sheet.

**Wissen**, **Überwachung** und **Verbindungen** sind zunächst unter ihren Überschriften eingeklappt; eine Überschrift klappt ihre Seiten auf und zu, und der Abschnitt mit der aktuellen Seite ist immer offen. Eine leere Auswahl blendet bewusst alle primären Einträge aus. Seiten, die die Organisation anbietet, die Auswahl aber ausblendet, bleiben einen Klick entfernt unter **Mehr**, der letzten Zeile der Seitenleiste: Es öffnet sich neben der Seitenleiste und listet nur Seiten, die die Person öffnen darf, unter den Überschriften der vollen Seitenleiste, erscheint auf der eingeklappten Leiste als Symbol mit dem Namen im Tooltip, ebenso in der Schublade auf dem Smartphone, und fehlt, wenn nichts ausgeblendet ist.

Navigationsentwürfe erfordern **Speichern** und warnen vor dem Verlassen mit ungespeicherten Änderungen. Kontoeinstellungen, Organisationswechsel und Administratorzugriff bleiben erreichbar. Das Ausblenden einer Seite entzieht keine Berechtigung: Berechtigte Personen können ihre URL weiterhin öffnen. Die normale Berechtigungsprüfung erfolgt nach dem Darstellungsfilter.

Die Rollenvorschau filtert die Navigation nach der ausgewählten Rolle und den eigenen Rechten des Administrators. **Konsolenvorschau öffnen** zeigt außerdem erlaubte Dashboard-Karten, Katalogbeschränkungen und Produkthinweise gemeinsam. Sie nutzt den aktuellen Navigationsentwurf und gespeicherte Rollenvorgaben, vor persönlichen Einstellungen eines Mitglieds. Karten sind Platzhalter: Die Vorschau imitiert niemanden und lädt keine privaten Widget-Daten. Katalogzahlen sind Obergrenzen vor der Prüfung verbundener/installierter Einträge und Ressourcenrechte, keine aktuellen Katalogsummen.

**Produkthinweise** steuert die Desktop-Einladung sowie automatische Versions- und mobile Installationshinweise getrennt, auf Deployment-, Organisations- und Mitgliedschaftsebene. Persönliche Einstellungen können übergeordnete Einschränkungen nicht aufheben. Wartungs-, Verfügbarkeits- und Sicherheitshinweise behalten ihr Verhalten; eine installierte App wird durch Ausblenden ihrer Einladung nicht deaktiviert.

### Kataloge und Rollen-Dashboards { #console-catalogs }

**Konsole für jede Rolle** steuert auch die MCP- und Skill-Galerien. Zur Wahl stehen alle verfügbaren Einträge, eine ausdrückliche Positivliste oder nur von der Organisation verbundene Server / sichtbare installierte Skills. Organisationsgrenzen gelten für Rollen ohne Katalogverwaltung; verwaltende Personen beachten weiterhin Bereitstellungs- und persönliche Grenzen. Mitglieder können ihre Galerien unter **Einstellungen → Profil → Kataloge** weiter einschränken. Eine leere Positivliste bietet bewusst nichts an.

Kataloggrenzen ändern die Entdeckung, nicht die Werkzeugberechtigungen. Bestehende erreichbare Konten bleiben unter **Verbunden** verwaltbar; veröffentlichte Agentenbindungen behalten ihre Zugriffsprüfungen. Der Server filtert vor Zählung und Seiteneinteilung. Ein privater Skill einer anderen Person wird ohne Zugriff nie als installierte Kopie beworben. Eine aktualisierte Konsolenrichtlinie verwirft zwischengespeicherte Galerieergebnisse.

Für das **Standard-Dashboard** einer Rolle ordnest und speicherst du zuerst dein eigenes Dashboard und kopierst es anschließend in die Rolleneinstellungen. Prüfe die datenfreie Anordnungsvorschau und speichere getrennt. Personen- oder Agentenfilter müssen vor dem Teilen entfernt werden, damit private Kennungen nicht über Organisationseinstellungen verteilt werden. Unterstützte Breiten, Abschnitte und Darstellungsoptionen bleiben erhalten; Vektoren und Widget-Daten werden nicht kopiert.

Ein konfigurierter Rollenstandard wird zur Startansicht. Persönlich gespeicherte Anordnungen haben Vorrang, auch bewusst leere. Das Zurücksetzen übernimmt wieder den Rollenstandard. Ohne Rollenstandard bleibt die normale Startansicht. Widget-Berechtigungen werden zuletzt für jede Person geprüft. Ein fehlgeschlagener Abruf zeigt Fehler und Wiederholung statt vorübergehend einer anderen Anordnung.

### Kosten im Chat { #chat-cost-visibility }

**Chatkosten** folgen einer strengeren Hierarchie: Deployment-Verfügbarkeit → Organisationszielgruppe → persönliche Auswahl. Das Deployment kann Kosten im gesamten Chat ausblenden. Unter **KI und Dienste** der Organisation wählst du **Alle** (Standard), **Personen mit Zugriff auf Ausgaben** (`budgets:manage` oder `runs:view`) oder **Niemand im Chat**. Unter **Einstellungen → Profil** können Mitglieder Kosten für sich ausblenden, aber keine übergeordnete Einschränkung aufheben.

Die Regel gilt für Antwortpreise, Delegationskosten, Gesprächssummen und Budget-Prozentsätze, auch in gespeicherten Verläufen, laufenden und wiederverbundenen Streams, geteilten Chats und Q&A-Fortsetzungen. Verborgene Finanzmetadaten fehlen in der Chat-Antwort; Token- und Kontextwerte bleiben verfügbar. Agentenantworten und beliebige Tool-Inhalte werden nicht umgeschrieben. Abrechnung und Budget-Durchsetzung bleiben unverändert. Kosten in Activity und Dashboard behalten ihre bisherigen Berechtigungen.

## Das Dashboard { #the-dashboard }

Die Startseite beantwortet die Frage "was passiert gerade", ohne fünf Seiten zu öffnen.
Sie ist ein Raster aus Karten, das Sie selbst anordnen.

Es gibt sechsundsechzig Karten. Sie werden nicht alle davon sehen: **eine Karte hängt an der
Berechtigung, die ihre Daten verlangen**, also wird eine Karte, die Sie nicht lesen dürfen,
nie eingehängt und ihre Abfragen werden nie gestellt. Ihre eigenen Benachrichtigungen weiter
unten verlangen nur, dass Sie angemeldet sind.

Die Tabs oben sagen, wessen Dashboard es ist, und bieten nur die Ansichten an, die Sie öffnen
dürfen. Alle starten in der Ansicht **Ich** (Me):

| Ansicht | Zeigt |
| --- | --- |
| **Ich** | Was auf Sie wartet, mit der Antwort in der Zeile; heutige Aufgaben und Termine; Ihre neuesten Ergebnisse, Chats, Agents, Apps und Tabellen; Ihre eigenen Zahlen |
| **Organisation** | Runs, Ergebnisse und Kosten in einem Diagramm, was Aufmerksamkeit braucht, die Agents und Personen mit den meisten Runs, Kosten, wann Agents arbeiten, wo Arbeit beginnt, letzte Apps und Tabellen |
| **Gruppe** | Dasselbe für die Mitglieder einer [Gruppe](departments.md). Die Gruppe wählen Sie neben den Tabs |
| **Deployment** | Nur für einen [Deployment-Admin](permissions.md): Hintergrundjobs, Dienste, die aktivsten Organisationen und Summen über alle |

**Wartet auf dich** (Waiting for you) sammelt Werkzeugfreigaben, Fragen, Workflow-Schritte
und Vorschläge. Sie antworten in der Zeile, und **Undo** nimmt die Antwort einige Sekunden lang
zurück. Ein Aufruf mit wenigen kurzen Werten zeigt sie in einer Zeile; alles Längere zeigt die
ganze Anfrage, bevor sie freigegeben werden kann. Die Karte folgt denselben Berechtigungen wie die
[Inbox](governance.md#approvals).

**Heute** (Today) hakt Ihre Aufgaben ab und legt neue an; eine abgehakte Aufgabe bleibt an
ihrem Platz, ein zweiter Klick holt sie zurück.

### Bevor es Daten gibt { #dashboard-start }

Solange Sie nichts ausgeführt haben, beginnt **Ich** mit **Erste Schritte** (Get started):
einen Chat starten, Agents von sich erzählen, einen Dienst verbinden, eine Routine
einrichten, einen Agent bauen. Jeder Schritt wird nach dem abgehakt, was existiert, wo auch
immer er erledigt wurde, und Sie sehen nur Schritte, die Sie gehen dürfen. **Verbergen**
(Hide) räumt die Karte weg. Daneben stehen Agents zum Ausprobieren und jeweils ein Tipp; ein
geschlossener Tipp bleibt in diesem Browser ausgeblendet. Eine Organisation oder Gruppe, in
der noch niemand etwas ausgeführt hat, sagt das einmal und zeigt, was bereitsteht.

Eine Karte mit wenigen Zeilen behält ihre Größe: Sie zeigt, was da ist, den nächsten Schritt,
den Sie gehen dürfen, und einen Umriss für das, was noch kommt. Eine Karte ohne Daten im
Zeitraum bietet einen längeren an. Eine Karte, die nicht geladen werden konnte, sagt das und
bietet einen erneuten Versuch (Try again) an; ein Fehler sieht nie wie eine leere Karte aus.

### Karten im Katalog { #dashboard-catalog }

Der Rest wartet unter **Anpassen → Widget hinzufügen** (Customize → Add widget), in
durchsuchbaren Gruppen: unter anderem Integrationen, Kanäle, Routinen, Wissens-Sync,
Abteilungen, Mitglieder, Sandboxes und die Qualitätskarten.

**Runs auf diesen Karten sind die Arbeit der Agents**: Chats und API-Aufrufe, aber auch
Routinen, Beobachtungen, Tabellenspalten und Workflow-Schritte. Evals zählen nicht.
Ebenso wenig zählt die **Arbeit der Plattform** (Platform work): was die Plattform von
sich aus für Personen tut, zum Beispiel nächtliche Vorschläge vorbereiten, ihr
Gedächtnis aufräumen und Folgefragen anbieten, und die Prüfungen einer Beobachtung, die
nichts gefunden haben. Beides kostet trotzdem Geld, deshalb nennt **Ausgaben** (Spend) es
neben den anderen Teilen der Rechnung. Die Balken dieser Karte zeigen, was jeder
Modellanbieter für alles im Zeitraum außer der Indexierung berechnet hat, auch für Evals und
Arbeit der Plattform. Für die Organisation und für eine Gruppe sind es die Beträge aus
**Nach Anbieter** (By provider) unter **Aktivität → Ausgaben**.

**Was ist das?** (What is this?), auf der Karte und unter **Ausgaben** in Aktivität, erklärt
jeden Teil: was er ist, was ihn startet und wo man ihn ansieht oder begrenzt. Beträge haben
zwei Nachkommastellen, vier nur unter einem Cent.

Fehlgeschlagene Arbeit der Plattform steht nicht bei den jüngsten Fehlschlägen, und durch
sie braucht kein Agent Aufmerksamkeit: Um sie zu sehen, wählen Sie unter **Aktivität** die
Option **Einblenden**. In der Ansicht **Ich** sind die Runs die, die Sie selbst gestartet
haben, und die Kosten umfassen alles, was in Ihrem Namen geschah.

Die Zeile unter der Begrüßung in **Ich** sagt, wie oft Sie selbst Agents ausgeführt haben.
Runs, die automatisch in Ihrem Namen starteten, etwa die Ihrer Routinen und Beobachtungen,
zählt sie gesondert. Mit `runs:view` öffnet **Alle anzeigen** (See all) beide unter
**Aktivität**.

**Ein Link von einer Karte zu Aktivität öffnet die Runs, die die Karte gezählt hat**,
auch **Alle ansehen** (See all): derselbe Zeitraum, dieselbe Art von Arbeit und in der
Ansicht **Gruppe** dieselbe Gruppe. Eine auf eine Person eingegrenzte Karte öffnet, was
diese Person selbst gestartet hat. Eine auf einen Agent eingegrenzte öffnet dessen ganze
Arbeit, also auch, was er für andere Agents getan hat. **Aktive Personen** (Active
people) und **Wer es nutzt** (Who is using it) öffnen nur, was Personen selbst gestartet
haben, auch wenn sie auf einen Agent eingegrenzt sind.

**Letzte Fehlschläge** (Recent failures) zeigt auch Evals und die eigenen Agents der
Plattform, ebenso die Seite, die sich öffnet. **Ausgaben** (Spend) öffnet **Aktivität →
Ausgaben**. Dort lässt sich eine Gruppe wählen, aber kein einzelner Agent und keine
einzelne Person.

**Wer es nutzt** (Who is using it) listet die Personen, die selbst einen Agent benutzt
haben, und wann sie es zuletzt taten. Ein Name öffnet die Runs, die die Karte gezählt
hat, also die, die diese Person selbst gestartet hat. Unter den Kosten einer Person steht,
was die Arbeit der Plattform für sie gekostet hat. Eine Zeile unter der Liste sagt, wie
viele Personen keinen Agent benutzt haben, obwohl für sie gearbeitet wurde, und was diese
Arbeit gekostet hat. Sie öffnet **Aktivität → Ausgaben → Nach Person**, wo diese Personen
stehen. Die API liefert dieselben Zahlen: siehe
[was die Aggregate des Dashboards zeigen](governance.md#what-the-dashboards-aggregates-show).

**Agents: genutzt und vergessen** (Agents: adopted and forgotten) nennt die
veröffentlichten Agents, die im Zeitraum nichts getan haben. Die Karte lässt einen Agent
aus, auf dem die aktive Beobachtung einer Person läuft, und **AgenticOS**, unter dem die
nächtlichen Vorschläge erfasst werden. Auf dem Dashboard einer Gruppe nennt sie die
Agents, die für die Personen dieser Gruppe nichts getan haben.

Die Karte **Freigabe-Ergebnisse (Approval outcomes)** wartet im Katalog, für alle, die
Workflows ansehen dürfen. Sie zeigt, wie Personen die [Freigabeschritte](workflows.md#running-a-workflow)
entschieden haben, nach denen die Workflows im Zeitraum fragten. Sie zeigt den Anteil
der wie vorgeschlagen Freigegebenen, die Bearbeitungen und ihre mediane Änderung, die
Zeit bis zur Entscheidung und die fünf Workflows mit den meisten Anfragen. Sie bleibt
leer, wenn im Zeitraum des Dashboards keine Anfrage gestellt wurde.

Die Karte **Workflow-Protokolle (Workflow logs)** wartet ebenfalls im Katalog, für alle,
die Workflows ansehen dürfen. Sie zeigt die neuesten Zeilen, die die
[Quick Logs](workflows.md#the-logs-page) der Workflows, die Sie ansehen dürfen, in echten Runs
geschrieben haben, und wie viele Zeilen die letzten 24 Stunden brachten, darunter
Fehler. Eine Zeile verlinkt ihren Run, der Workflow-Name die Logs-Seite des Workflows.
Sie bleibt leer, bis ein Schritt mit Quick Log gelaufen ist, und ignoriert den Zeitraum
des Dashboards.

Diagramme im Zeitverlauf wählen ihren Schritt selbst. Die Spanne vom ersten Run
des Zeitraums bis jetzt wird in höchstens 48 Punkten gezeichnet, im feinsten
Schritt, der passt - eine Minute, fünf, fünfzehn, eine Stunde, drei oder sechs
Stunden, ein Tag, eine Woche -, sodass ein Nachmittag in Minuten und ein Quartal
in Wochen lesbar ist statt als ein Ausschlag am rechten Rand.

### Sie neu anordnen { #rearranging-it }

**Anpassen** (Customize) ordnet die Seite auf den Karten selbst. Ziehen Sie eine Karte, um sie
zu verschieben, ziehen Sie an ihrer Ecke, um die Breite zu ändern, oder öffnen Sie ihre
Einstellungen, um sie zu verschieben, zu verbreitern oder zu entfernen. Je nach Karte bieten die
Einstellungen auch einen eigenen Zeitraum, einen Agent, eine Person oder eine andere
Darstellung. Eine Karte ist ein Drittel, die Hälfte, zwei Drittel oder die ganze Breite breit;
ihre Höhe folgt dem Inhalt. **Abschnitt hinzufügen** (Add section) setzt eine Überschrift
zwischen Karten, die sich einklappen lässt. Auf dem Telefon öffnen sich dieselben Einstellungen
unter jeder Karte in einer Liste.

**Widget hinzufügen** (Add widget) zeigt jede Karte so, wie sie aussehen wird. Ein Klick fügt
sie hinzu, ein weiterer nimmt sie zurück. **Speichern** (Save) behält die Anordnung,
**Abbrechen** (Cancel) lässt die Seite, wie sie war.

Die Anordnung gehört **Ihnen**, in der Organisation, in der Sie gerade sind; eine Änderung
ändert die Seite von niemandem sonst. Jede Ansicht behält ihre eigene. Alle Gruppen teilen
sich eine, nur mit Karten, die sich auf eine Gruppe eingrenzen lassen. Das Standard-Dashboard
einer Rolle gilt für die Organisationsansicht.

**Layouts** speichert eine Anordnung unter einem Namen, damit Sie mehrere behalten und
wechseln, leer beginnen oder zum Standard zurückkehren können. Ein doppelter Name wird
abgelehnt, statt das Layout zu überschreiben, das Sie behalten wollten.

!!! info "Das Tor läuft zuletzt, über das, was ihm übergeben wird"

    Eine gespeicherte Anordnung kann umsortieren und ausblenden, aber sie kann
    nichts sichtbar machen. Die Berechtigungsprüfung läuft, nachdem das Layout
    aufgelöst wurde, ganz gleich ob es aus der Voreinstellung oder aus Ihrer
    eigenen gespeicherten Anordnung stammt.

## Ihre Agents in der Seitenleiste { #agents-sidebar }

**Entdecken** (Explore) ist die ganze Liste der Agenten, mit denen Sie chatten können, und der veröffentlichten Apps, die Sie in dieser Organisation öffnen dürfen: zuerst Angeheftetes und zuletzt Verwendetes, dann die Agenten Ihrer Abteilungen. Die Karten stehen in Abschnitten nach Art: Agenten, Apps, Projekte und Tabellen. Suchen Sie nach Namen oder beschreiben Sie eine Aufgabe: Enthält keine Karte diese Wörter nebeneinander, zeigt die Liste die Agenten, deren Name, Beschreibung, Tags oder erste Nachrichten am besten dazu passen. Passt nichts, kann die Aufgabe an AgenticOS gehen. **Filter** grenzen nach Typ, Abteilung, Kategorie oder Tag ein oder auf das, was mit der ganzen Organisation geteilt ist.

**Meine Abteilungen** nutzt Ihre aktuellen Gruppenmitgliedschaften. Heften Sie eine Karte an, um eine Verknüpfung in der Seitenleiste zu erhalten. Angeheftete und zuletzt verwendete Einträge gelten für Ihr Konto, Ihre Organisation und Ihren Browser. Die Agentenauswahl im Chat zeigt diese zuerst und durchsucht Namen, Beschreibungen und Abteilungen.

Der Bereich **Agents** in der Chat-Seitenleiste zeigt die Agents, die für Sie arbeiten: die angehefteten, die fünf zuletzt in den letzten zwei Wochen genutzten, die fünf, die Sie in dieser Zeit angelegt und bearbeitet haben (auch Entwürfe), und jeden Agent mit einem Run in Ihrem Auftrag. Wer am meisten braucht, steht oben: wartet auf Sie, dann wartet auf jemand anderen, angehalten, arbeitet, denkt, eine ungeöffnete Antwort, zuletzt untätig.

Es zählen nur Ihre eigenen Runs: Chats, die Sie begonnen haben, Routinen und Beobachtungen, die Sie angelegt haben, und Arbeit, die ein Agent für Sie delegiert hat. Durch die [Arbeit der Plattform](governance.md#what-the-dashboards-aggregates-show), etwa eine vorgeschlagene Folgefrage oder das Aufräumen Ihres Gedächtnisses, sieht kein Agent beschäftigt, angehalten oder kürzlich genutzt aus. Die Prüfung einer Beobachtung ist zu sehen, solange sie läuft. Hat sie nichts gefunden, bleibt hier danach keine Spur von ihr. Der Run einer anderen Person mit einem geteilten Agent erscheint auf der Seite des Agents, nicht hier.

Er zeigt jeden Agenten, der arbeitet, wartet, angehalten hat oder eine fertige Antwort hat, jeden angehefteten und sonst die ersten drei; der Rest wartet hinter **N weitere Agenten**. Der Bereich erscheint, solange **Chats nach Projekt gruppieren** eingeschaltet ist; eine einfache Chatliste lässt ihn weg. Unter **Filtern und sortieren → Layout** verschieben Sie ihn unter die Chats, blenden ihn aus oder zeigen ihn über einer einfachen Liste. Dort blenden Sie auch **Mit Ihnen geteilt** aus und schalten die Überschriften nach Tag ab. Seine Überschrift klappt ihn ein wie die Chatgruppen darunter, und die Wahl wird mit ihnen gespeichert.

Ein Ring um jedes Gesicht zeigt den Zustand: ein Bogen in der Farbe des Agenten dreht sich, während er denkt oder ein Werkzeug ausführt, ein bernsteinfarbener Ring atmet, während er auf Ihre Freigabe oder Antwort wartet, ein dunkler Ring bleibt, wenn er angehalten hat, und ein Haken sitzt an der Ecke, solange eine fertige Antwort ungeöffnet ist. Ein untätiger Agent hat nichts um sein Gesicht, ein unveröffentlichter Entwurf ist ausgegraut. Mit reduzierter Bewegung ist der Bogen ein stiller Ring. Der Bereich fragt neu, sobald ein Chat-Zug beginnt oder endet, sodass der Ring Ihren eigenen Chats sofort folgt.

Während er arbeitet, gleitet ein Licht über die Zeile unter seinem Namen. Zur Leiste eingeklappt, behält die Chatliste diese Gesichter mit ihren Ringen über den Chats: Beim Zeigen nennt ein Gesicht den Agenten und was er tut, und ein Klick öffnet dasselbe wie seine Zeile. Die Zeile unter dem Namen sagt, worum der Run Sie bittet oder was dabei herauskam:

| Zustand | Die Zeile sagt |
|---|---|
| Arbeitet | Den Schritt, an dem er ist, und wie lange schon |
| Wartet auf eine Freigabe | Die Aktion, zum Beispiel **Freigeben: Send email** |
| Wartet auf eine Antwort | Seine Frage |
| Antwort bereit | Die erste Zeile der Antwort |
| Angehalten | Die erste Zeile des Grundes |

Ein Run in einem Projekt-Chat nennt das Projekt. Ein Monitorsymbol neben dem Namen bedeutet, dass ein Run seinen Browser oder Desktop offen hat. Ein Agent mit mehr als einem Run gleichzeitig, etwa zwei Chats oder einem Chat und einer Routine, zeigt ihre Anzahl neben seinem Namen, zum Beispiel **×2**; seine Zeile folgt dem anspruchsvollsten Run.

Ein Klick auf eine Zeile öffnet, wo die Arbeit ist: die Unterhaltung des dringendsten Runs, den Run selbst, wenn er keine Unterhaltung hat, oder bei einem untätigen Agent Ihren letzten Chat mit ihm, einen neuen, wenn es keinen gibt, und bei einem Entwurf den Builder. Der Stift neben einem veröffentlichten Agent beginnt immer einen neuen Chat. Lassen Sie den Zeiger auf einer Zeile ruhen oder drücken Sie darauf die Pfeiltaste nach rechts, um jeden Run dahinter zu sehen. In dieser Liste können Sie:

- Den Aufruf, auf dem ein Run wartet, **Freigeben** oder **Ablehnen**, nach denselben Regeln wie in der Freigabe-Warteschlange. Ist sein letzter Aufruf entschieden, setzt der Run in seinem Chat fort.
- Die Frage eines Runs beantworten: eine der Auswahlen wählen oder eine Antwort eintippen und **Senden**. Ein Run mit mehreren Fragen oder mehreren Auswahlen bietet stattdessen **Im Chat antworten**.
- Den **Bildschirm ansehen** eines Runs mit offenem Browser oder Desktop. In der Live-Ansicht kann die Person, für die der Run handelt, übernehmen.

Jede Zeile beginnt außerdem einen **Neuen Chat** mit ihrem Agent und hat eine Stecknadel. Anheftungen gelten pro Person. Das Öffnen einer fertigen Antwort nimmt sie aus der Liste, und ein beendeter Run verschwindet nach sieben Tagen.

### Der Tab Hintergrund eines Agents { #background-tab }

Die Seite eines Agents hat einen Tab **Hintergrund** für die Arbeit, die er ohne jemanden an der Tastatur erledigt: seine Routinen und Beobachtungen und seine letzten unbeaufsichtigten Runs. Jeder Run trägt den Namen seiner Routine oder sagt, was er war: eine Routine ohne Namen, eine Beobachtungsprüfung oder eine Antwort in einem Kanal. Eine Prüfung, die nichts gefunden hat, trägt den Hinweis **Nichts Neues**. Andere [Arbeit der Plattform](governance.md#what-the-dashboards-aggregates-show) fehlt dort, außer wenn sie auf die Entscheidung eines Menschen wartet. Lief sonst nichts, sagt der Tab das, und **Arbeit der Plattform einblenden** (Show platform work) listet sie auf.

**Braucht Aufmerksamkeit** oben listet, was anzusehen ist: eine Routine, die sich selbst angehalten hat, eingerichtet werden muss, ihr Monatsbudget ausgegeben hat oder beim letzten Run gescheitert ist; eine Beobachtung, die angehalten hat oder immer wieder scheitert; und Routine-Runs, die in den letzten 7 Tagen mit einem Problem endeten. Diese letzte Zeile öffnet die Runs unter **Aktivität**.

## Routinen und Beobachtungen { #routines-and-watches }

Das Erstellen einer Routine prüft ihren Zugriff sofort: Lesende Tools laufen, ändernde Tools laufen nur ohne Rückfrage, wenn Sie das erlauben dürfen, und alles andere fragt. Der Schild in der Zeile einer Routine öffnet **Routinezugriff** (Routine access): einen Tab **Tools** mit **Frei ausführen**, **Zuerst fragen** oder **Aus** für jedes Tool und einer Zeile für Delegaten, und einen Tab **Quellen** (Sources) mit dem, was die Routine erreichen darf.

Wachstum über die geprüften Quellen hinaus, ein geändertes Binding oder ein geänderter Prompt blockiert die Routine, bis Sie sie prüfen; Entfernungen sowie Anweisungs- oder Modelländerungen nicht. Agentenfreigaben, verbindliche Plattformfreigaben und die Zustimmung zu lokalen Ordnern gelten weiterhin. Wo erlaubt, lässt **Dem Agenten vertrauen** (Trust the agent) einen Zeitplan seinem Agent folgen und zeigt das Abzeichen **Vertraut dem Agenten** (Trusts agent). Siehe [Routinezugriff](governance.md#routine-access).

Die Kalenderansicht einer Tabelle kann anstehende Routineläufe als Ebene **Agentenläufe** (Agent runs) zeichnen, mit **Jetzt ausführen** (Run now) für jemanden, der die Routine verwaltet; siehe [Kalenderansichten](virtual-tables.md#calendar-views).

Ausführungen einer neuen Routine werden in einem schreibgeschützten Chat gesammelt. Ein eigener Chat je Ausführung erlaubt direkte Fortsetzung; der gemeinsame Verlauf lässt sich forken.

Verhindert **Diesen Lauf auslassen** (Skip this run) eine überlappende Ausführung, speichert der Verlauf den Grund ohne neue Ausführung oder Kosten. Sie können eine wartende Ausführung direkt im Verlauf stoppen, wenn der Server dies erlaubt. Ihre bisherigen Kosten bleiben erhalten; der nächste geplante Termin kann wieder starten. Wiederholte Auslassungen wegen desselben unfertigen Laufs teilen sich einen Verlaufseintrag.

Routinennamen werden auf Telefonen umgebrochen. Ohne Suchtreffer erscheint **Suche löschen**; **Erneut versuchen** lädt Aufgaben und Beobachtungen nach einem Lesefehler neu. Zeitpläne und Ereignisauslöser werden zwischen festem Kopf und Aktionsleiste bearbeitet. Schreibvorgänge sperren Felder und Schließen bis zum Abschluss; eine Ablehnung erhält den Entwurf.

**Routinen** ist eine Liste dessen, was Agenten von sich aus tun. Eine Routine nach
Zeitplan oder Ereignis startet einen gewählten Agenten mit seinen Werkzeugen; ihre Läufe
erscheinen in Activity. Eine Beobachtung liest nur die persönlichen verbundenen Konten
ihres Besitzers und sendet Ergebnisse in dessen privaten Posteingang. Eine Prüfung stellt
höchstens 30 Modellanfragen, lange Ergebnisse werden gekürzt; so bleibt eine Beobachtung
eines großen Workspace günstig.

Eine Routine nennt ihren Besitzer, also die Person, die sie erstellt hat, oder sagt, dass es
ein ehemaliges Mitglied war. Ohne `members:view` sehen Sie den Besitzer nur bei Ihren eigenen
Routinen.

Mit `runs:view` sehen Sie auch die Beobachtungen anderer Personen, so wie deren Prüfungen
in Activity: Besitzer, Agent, wie oft geprüft wird, wann zuletzt eine Prüfung
abgeschlossen wurde und ob die Beobachtung aktiv ist. Titel und Anweisungen erscheinen
nur, wenn Sie die Konfiguration des Agenten öffnen dürfen; sonst heißt die Zeile
**Beobachtung**. Was eine Beobachtung gefunden hat und welches Konto sie liest, wird nie
angezeigt, und nur ihr Besitzer kann sie ändern. Die Beobachtung einer Person, die die
Organisation verlassen hat, läuft nicht mehr und wird nicht aufgeführt. Ohne `runs:view`
sehen Sie nur Ihre eigenen Beobachtungen.

Der Filter neben der Suche zeigt die ganze Liste für **Alle** oder nur **Meine**: die
Routinen, die Sie erstellt haben, und Ihre Beobachtungen.

Organisation → KI und Dienste zeigt einzelne Funktionskarten mit Schaltern und aufklappbaren Einstellungen. Tägliches Briefing und Vorschläge teilen ein Modell, Budget und einen Zustellungsplan; Monitoring und Begrüßungsnachrichten haben eigene Karten. Änderungen in jeder davon warten auf die Speicherleiste der Seite, die sie gemeinsam speichert oder verwirft.

Zeitgesteuerte, ereignisgesteuerte und überwachende Routinen verwenden denselben Dialograhmen mit festem Kopfbereich und Navigation sowie einem scrollbaren Formular. Das Erstellen einer Überwachung führt durch Konfiguration, Nachricht und Zeitplan; Zurück erhält den Entwurf. Die Agentenauswahl zeigt dieselben Avatare wie der Chat. Ausführungs- und Zustelloptionen einer Überwachung stehen gemeinsam in einem Bereich für erweiterte Optionen.

Ein neuer Chat begrüßt nach lokaler Tageszeit und zeigt ein kompaktes Eingabefeld. Files schwebt bei jeder Chatbreite über dem Gesprächsverlauf. In schmalen Chats stehen die Einstellungen neben Files; in breiteren Chats bleiben Einstellungen und Berechtigungsschild neben dem Modell. Die Kontextnutzung bleibt bis zum Öffnen ein Symbol.

Die Posteingangszeile im neuen Chat hält Laden, Fehler und leere Listen als getrennte Zustände auseinander. Diktat und Anrufe verwenden dieselbe leichte Oberfläche wie das Eingabefeld. Beim Architect-Widget stehen dieselbe Hauptaktion und dieselben Diktierfunktionen zur Verfügung.

Vor der ersten Nachricht bleiben Dateien und Kontextnutzung sichtbar, aber deaktiviert. Das Anhangsmenü zeigt verfügbare Aktionen direkt. Die Chat-Einstellungen verwenden kompakte Abschnitte für Verbindungen und gespeicherte Freigaben; die Inbox-Vorschau zeigt Quelle und Priorität.

Felder, Menüzeilen, Auswahllisten, Tabs und Einstellungsabschnitte verwenden in der gesamten Konsole dieselbe kompakte Gestaltung. Eine geöffnete Auswahlliste ohne Optionen zeigt **Nothing to choose from yet**, eine Vault-Schlüsselauswahl ohne Schlüssel **No keys yet**, statt sich als leeres Feld zu öffnen. Beim Einklappen optionaler Formulare bleiben Entwürfe erhalten; ein ungültiges Pflichtfeld kann seinen Abschnitt wieder öffnen. Native Aufklappbereiche haben einheitliche Abstände und werden bei Unterstützung intrinsischer Größen animiert; andernfalls öffnen sie sich nativ ohne Animation. Reduzierte Bewegung und größere Touchflächen bleiben erhalten.

Gespeicherte Chats zeigen sofort Verlaufsplatzhalter, ohne Begrüßungsblitz; Seitenleiste und Verlauf laden unabhängig. Manuell gesendete Nachrichten gleiten nach oben, Nachrichten aus der Warteschlange verschieben den Leser nicht. Scrollen, Berührung und Tastatur brechen die Bewegung ab. Gemeinsame Menüs und Dialoge verwenden kleine, sanfte Übergänge; die Motion-Einstellung deaktiviert Bewegung.

## Der Posteingang { #the-inbox }

Der **Posteingang**, unter dem Chat in der Seitenleiste, ist, was die Plattform
Ihnen aus eigener Initiative gebracht hat: was Ihre
[Beobachtungen](governance.md#proactive-work) in Ihren Verbindungen gefunden und
was der nächtliche Blick vorgeschlagen hat. Ein Punkt daneben sagt, dass etwas
wartet. Er liest sich wie ein Postfach: eine Zeile je Eintrag, Dringendes
zuerst, woher und wann, und die Antworten in der Zeile. Eine Zeile zeigt eine
Zeile Beschreibung, und ein Druck darauf klappt den Rest auf; eine
Freigabeanfrage klappt die Argumente des Aufrufs über die Anfrage selbst auf, mit
**Freigeben** (Approve) und **Ablehnen** (Reject) auf ihrer Höhe.

Eine Freigabeanfrage zeigt vor den Schaltflächen, wohin der Aufruf geht und welchen Text
er senden oder schreiben würde; ein langer Text ist gekürzt, und **Ganzen Text anzeigen**
(Show all text) öffnet den Rest. Darunter steht, wer den Aufruf freigeben darf und bis
wann: Entscheidet niemand rechtzeitig, wird der Aufruf nicht ausgeführt und der Run
endet. Dieselbe Karte steht unter **Aktivität → Freigaben**. In **Aktivität** nennt ein
Run, der auf eine Freigabe wartet, die Aktion, auf die er wartet, und verlinkt die
Anfrage.

Unter **Alle** hat der Posteingang zwei Teile: **Wartet auf dich** (Waiting for you), aus dem etwas erst verschwindet, wenn es erledigt ist, und [**Neu**](#the-bell) (New), aus dem es nach dem Lesen verschwindet. Jeder hat einen eigenen Tab, und **Erledigt** (Done) enthält, was Sie beantwortet oder gelesen haben. Der Punkt neben **Posteingang** in der Seitenleiste erscheint nur, solange etwas auf Sie wartet.

**Offene Fragen an Sie** erscheint unter **Alle** und **Wartet auf dich**, wenn ein Agent im Webchat auf Ihre Antwort wartet. Der Eintrag zeigt den Chat, den Agenten und den Ablaufzeitpunkt. Öffnen Sie den Eintrag, um im ursprünglichen Chat zu antworten; durch das Öffnen allein verschwindet er nicht. Die Frage zählt als offen, bis der Lauf fortgesetzt oder abgebrochen wird oder die Frage abläuft. Nur die gefragte Person sieht den Eintrag im Posteingang, unabhängig von ihren Freigaberechten.

**Workflow-Fragen, die auf Ihre Antwort warten** erscheint unter **Alle** und
**Wartet auf dich**, wenn ein Agent in einem Workflow Ihre Antwort braucht. Jeder Eintrag
nennt den Workflow und den Schritt. Wählen Sie **Antworten**, um das Formular des
Schritts auf der Seite des Runs zu öffnen. Der Eintrag bleibt im Posteingang und
in den Zählern, bis Sie antworten, die Frage abläuft oder der Run endet.

Öffnen Sie **Erledigt** für das, was Sie schon
angenommen oder abgelehnt haben, und holen Sie Abgelehntes zurück. **Was sie
gefunden haben** auf der Karte Beobachtungen unter Routinen öffnet ihn bei
**Wartet auf dich**. Die ersten davon zeigt auf dem Dashboard die Karte
**Wartet auf dich** (Waiting for you). Die Posteingangszeile im neuen Chat bietet die ersten davon einzeln an.

Was eine Beobachtung findet und nicht sofort gemeldet werden muss, wartet auf
Ihren Morgen: Zu der Stunde, die die Proaktivität der Organisation hält, sagt eine
Benachrichtigung, wie viele neue Funde es gibt, und eine Direktnachricht von jedem
ihrer Slack-, Teams- und Mattermost-Bots, der Sie kennt, nennt die Titel von bis zu
fünf davon. Jeder Fund steht nur in einem Briefing.

Ist **Tägliches Briefing und Vorschläge** (Daily briefing & suggestions) an, kommt dasselbe Briefing einmal am Tag
auch ohne Funde, wenn es seit dem letzten etwas zu sagen gibt:

- **Über Nacht** - wie viele Ihrer Routinen, Beobachtungen, Trigger und
  Zeitpläne abgeschlossen wurden, fehlschlugen oder von einem Budget gestoppt
  wurden. Die Prüfung einer Beobachtung, die nichts gefunden hat, zählt nicht mit.
- **Wartet auf Sie** - Freigaben, Fragen von Agenten und Runs, die einen
  freigabepflichtigen Schritt in ihrer Antwort für Sie zum Fertigstellen
  hinterlassen haben, weil niemand ihn freigeben konnte.
- **Neu in Ihrem Gedächtnis** - wie viele Dinge Ihre Agenten neu über Sie
  behalten haben, mit einem Link zu **Einstellungen → Gedächtnis**, wo Sie jedes
  prüfen oder rückgängig machen können.

Zu diesen drei Punkten nennt die Nachricht nur Zahlen. Was behalten wurde, bleibt in
der Konsole, denn eine Chat-App ist ein Dritter. Um sich auszunehmen, schalten Sie
**Nächtliche Vorschläge für mich** unter **Posteingang → Inbox-Einstellungen** aus. Was
Ihre Beobachtungen finden, erreicht Sie weiterhin.

Der Organisationswechsler steht unter dem Logo oben in der Seitenleiste und zeigt
den Namen und Avatar der aktiven Organisation. Öffnen Sie ihn, um die
Organisation zu wechseln, Organisationen zu verwalten oder eine neue anzulegen.
In der eingeklappten Seitenleiste bleibt der Avatar als Wechsler erhalten; das
Menü auf dem Smartphone bietet dasselbe Bedienelement. Die Kontoeinstellungen
bleiben im Kontomenü unten.

Die Suche steht oberhalb der Navigationsziele; am Computer ist ihr Tastenkürzel
sichtbar. Benachrichtigungen und Kontomenü bleiben unterhalb der scrollbaren Liste.
Auf Touchgeräten haben gemeinsame Schaltflächen, Felder, Tabs und Menüeinträge
größere Berührungsflächen. Dialoge nutzen die sichtbare Höhe oberhalb der
Bildschirmtastatur. Seitenpanels halten den Tastaturfokus im Panel und geben ihn
beim Schließen an den Auslöser zurück. Im Suchfeld einer Liste löscht Escape
zuerst die Suche; ein weiterer Druck schließt den Dialog.

## Was neu ist { #the-bell }

Was nur informiert - ein beendeter Run, eine Erwähnung, etwas mit Ihnen Geteiltes, ein Sicherheitsereignis - steht im Posteingang unter **Neu** (New), Neuestes zuerst, unterhalb von **Wartet auf dich** (Waiting for you). Eine Glocke gibt es nicht: Der Posteingang ist der eine Ort für beides.

- **Eine Zeile** beginnt mit dem, worum es geht: dem Gesicht des Agenten oder einem Symbol für die Art des Ereignisses. Ein Druck führt dorthin, wo es geschah, und liest sie zugleich. Eine Zeile ohne Ziel, etwa eine Ankündigung, wird nur gelesen.
- **Mehrere gleichartige hintereinander** stehen als ein Eintrag, „und 3 weitere“, der sich zu jedem einzelnen öffnet.
- **Alle als gelesen markieren** (Mark all read) liest alles unter **Neu** und nichts, was auf Sie wartet.
- **Erledigt** (Done) führt Gelesenes zeitlich zwischen dem, was Sie beantwortet haben.

Was Sie braucht, steht unter **Wartet auf dich** und hat zwei Schaltflächen: ein fehlgeschlagener Run, ein verbrauchtes Budget, eine Anfrage nach einer Funktion, einer App oder einem Kanal, eine gemeldete Nachricht, zu prüfende Tabellenzellen, eine geänderte Frist im Gedächtnis, eine nicht hinzugefügte Datei, ein MCP-Server ohne Antwort, eine schlechtere Eval, ein Workflow-Log-Alarm oder pausierte Hintergrundjobs. **Erledigt** legt es weg. Es verschwindet auch von selbst, sobald die Sache anderswo geklärt ist: wenn jemand die Anfrage beantwortet, der Server wieder antwortet oder die Jobs weiterlaufen.

Eine Sache ist ein Eintrag. Eine Freigabe, eine Frage, ein Vorschlag oder ein Fund steht als er selbst in der Liste, deshalb wiederholt sich seine Benachrichtigung nicht; das Öffnen des Posteingangs liest sie. Ein in Slack abgelehnter Fund ist auch hier weg.

Wechseln Sie die Organisation, gehört der Posteingang dieser: Eine Benachrichtigung der verlassenen Organisation liegt hinter dem Umschalter. Ausnahme ist der Deployment-Administrator, denn Meldungen an „Admins“ erreichen ihn ohne eine Mitgliedschaft, die sie eingrenzen könnte.

Alles als gelesen zu markieren erfasst bis zu fünftausend ungelesene Zeilen in Stapeln und fragt dann erneut, ein längerer Rückstand braucht also einen weiteren Klick. Zeilen, die Sie nicht mehr sehen dürfen, werden nie markiert: Es zählen die _aktuellen_ Rechte, wer also eine Woche herabgestuft war, findet deren Sicherheitshinweise danach ungelesen. `GET /notifications` und `POST /notifications/mark-all-read` nehmen `part` (`waiting`, `news` oder `done`) für einen einzelnen Teil; `approximate` und `remaining` sagen, wann eine Zählung oder ein Durchgang an seiner Grenze endete.

Eine weggelegte Zeile bleibt erhalten und wartet nicht mehr, deshalb schreibt die nächste Budgetprüfung oder Wiederholung dieselbe Tatsache nicht noch einmal; eine _neue_ kommt weiterhin an. Zeilen verfallen neunzig Tage nach dem Schreiben, wenn sie gelesen wurden, sonst nach einem Jahr.

Was hier landet und was sich abschalten lässt, erklärt [Governance](governance.md#alerts). Die Dashboard-Karte zeigt eine Handvoll der neuesten.

## Der Assistent { #the-assistant }

Auf dem Smartphone sitzt der **Architekt** oben neben den Benachrichtigungen,
auf dem Desktop unten rechts, sobald ein Administrator ihn einschaltet. Standardmäßig
ist er aus: Eine neue Organisation bekommt keinen Architekt-Agent, und **AgenticOS**
erledigt dieselbe Arbeit im **Chat**. **Organisation → KI und Dienste → AI Architect**
schaltet ihn ein und installiert ihn damit; eine Organisation, die ihn schon hatte,
behält ihn. Eingeschaltet ist er gemeinsam für alle, die Agents ausführen dürfen
(`agents:run`). Er ist an
[den MCP-Server dieser Plattform](mcp.md#agenticos-as-an-mcp-server) gebunden.
Fragen Sie ihn, welche Agents Erstattungsfragen beantworten, warum der Run von
letzter Nacht fehlschlug oder was in einer Wissensbasis steht.

Sagen Sie ihm, was ein Agent tun soll, und er baut ihn mit Ihnen, eine Frage nach
der anderen, jede mit vorgeschlagenen Antworten: Er wählt die Capabilities, die
Wissensbasis und das Modell, sagt in einem Satz, warum, entwirft den Agent,
probiert ihn als unveröffentlichten Entwurf an Ihren eigenen Fragen aus, korrigiert,
was falsch war, und veröffentlicht ihn, wenn Sie zustimmen. Eine Routine richtet er
genauso ein.

Bevor sich etwas ändert, zeigt er Ihnen, was Sie freigeben: einen Agent-Entwurf
als den Entwurf selbst - wo er angelegt wird, sein Name, was er tun darf und
seine Anweisungen - und alles andere als den genauen Aufruf. Er handelt mit
Ihren Berechtigungen, findet und tut also, was Sie könnten, und nicht mehr.
Seine Kosten zählen wie die jedes Agents.

Eine Sprechblase über ihm spricht an, was auf Sie wartet — Freigaben, eine
Organisation ohne Agents — oder die Seite, auf der Sie sind, und bietet ab und zu
einen Tipp an. Die Sprechblasen, die anbieten, mit Ihnen einen Agent zu bauen -
für eine Organisation ohne Agents und auf der Seite Agents -, sehen nur Personen,
die Agents bearbeiten und veröffentlichen dürfen, denn der Agent eines anderen
ließe sich ohnehin nicht veröffentlichen.

Die Sprechblase ist eine kleine Karte unter dem Namen des Assistenten: ihre
Schaltfläche fragt ihn, **Nicht jetzt** legt sie bis zum nächsten Besuch beiseite, × schaltet die Seite
stumm, und die Glocke in seinem Fenster schaltet die Sprechblasen ganz ab. Eine
unbeantwortete Sprechblase verschwindet nach ein paar Sekunden. Bleibt die
Schaltfläche knapp eine Minute unberührt, schiebt sie sich in den rechten
Bildschirmrand und lässt einen schmalen Streifen stehen, an dem man sie
herauszieht - mit einem Punkt, wenn etwas wartet - und bleibt dort von Seite zu
Seite, bis sie geöffnet wird.

Auf einem Smartphone gibt es keine Sprechblase - sie würde die Seite verdecken,
über die sie spricht -, und die Schaltfläche trägt stattdessen den Punkt.
Freigaben, die sie schon genannt hat, bleiben für den Rest des Browser-Tabs
genannt, auch wenn ein Link die Konsole neu lädt.

Sein Fenster ist der Chat der Konsole selbst, keine Seite in der Seite, und öffnet
sich mit bis zu vier Kacheln, sodass die erste Nachricht ein Klick ist; es führt
einen eigenen Verlauf. Wer Agents bearbeiten und veröffentlichen darf, bekommt einen
Agent bauen, aus Dokumenten antworten, was er gerade ansieht, und fertige Rezepte.
Alle anderen bekommen, was sie selbst zu Ende bringen können: ihre Aufgaben planen
(`tables:create`), eine Routine (`agents:run`), ein Projekt (`projects:edit`) und
was sie gerade ansehen - jede Kachel nur mit der Berechtigung, die sie nennt. Auf
dem Telefon füllt es den Bildschirm.

Nennt er eine Seite, öffnet der Link sie in der Konsole hinter dem Fenster und
zeigt auf das gemeinte Bedienelement — die Schaltfläche, die einen Agent anlegt,
den Reiter mit den Freigaben. Die Kamera in seiner Kopfzeile zeigt ihm die Seite,
auf der Sie sind: Der Browser fragt, welchen Tab Sie teilen, und ein Bild hängt
an Ihrer nächsten Nachricht. Jede Nachricht trägt außerdem den Pfad der Seite, auf
der Sie sind, etwa `/tables/…`, sodass „diese Tabelle“ die geöffnete meint: Er liest
dieses Objekt mit Ihrem Zugriff, bevor er handelt, und sonst wird nichts von der
Seite gesendet.

Längere Aufgaben plant er als Checkliste, die Sie
verfolgen können, er merkt sich Notizen über Sie zwischen Unterhaltungen, sagt
Ihnen, was Ihre Agents kosten, und löscht nur, worum Sie bitten - einen
versehentlich angelegten Agent-Entwurf, eine Routine, eine gespeicherte Ansicht,
eine Aufgabe, ein Dokument oder eine Quelle einer Wissensdatenbank -, während er
Agents, Tabellen und Apps archiviert statt löscht.

Eine Anfrage, die mehreres
ändert, zeigt zuerst eine Plankarte, jedes Objekt als neu, geändert,
wiederverwendet oder entfernt markiert; eine Freigabe deckt die markierten Schritte
ab, und die Karte hakt sie ab, während sie laufen
([eine Freigabe für einen Plan](governance.md#plan-approval)).

Neben Freigaben und einer leeren
Organisation meldet sich seine Sprechblase, wenn ein Run von Ihnen gerade
fehlgeschlagen ist und wenn ein Formular seit einer Minute unfertig offen ist.
Fehlgeschlagene Arbeit der Plattform erwähnt sie nicht.

Vor dem Verbinden eines Modells öffnet der Architect denselben Chat mit einer Einrichtungskarte. Wer ein Modell verbinden darf - `models:manage` und `agents:edit`, beim Architect zusätzlich `org:settings` -, bekommt drei Wege angeboten: das eigene Abonnement, einen Anbieterschlüssel oder ein lokales Modell. Alle anderen können einen Administrator darum bitten, wie beim ersten Chat einer neuen Organisation beschrieben, und ihre Sprechblase fordert sie nicht auf, etwas zu verbinden.

Eine Nachricht im Widget oder im Chat mit dem Architect-Entwurf erhält eine gespeicherte Einrichtungsantwort samt Karte, ohne Modellaufruf und ohne KI-Run. Die Antwort verwendet den Namen des gewählten Agents und folgt derselben Regel. Nach der Veröffentlichung bleibt das Widget für die normale Unterhaltung geöffnet.

Der Architect ist ein Agent wie jeder andere, also werden Name, Modell, Wissen
und der Rest seiner Spec im Agent Builder bearbeitet - von jemandem, der die
Einstellungen der Organisation ändern darf, weil ihn alle in der Organisation
ausführen. Auf der Seite der Organisation schaltet eine Karte ihn für alle ein oder aus und
verlinkt zum Agent Builder. Ihre eigenen Tipps stehen unter **Einstellungen → Konto und
Sicherheit**.

## Mitgelieferte Agenten { #shipped-agent-defaults }

AgenticOS, Architect und die Vorgaben für neue Agenten enthalten keine Werkzeuge für vorläufige Arbeitspläne. Agenten melden ihren Fortschritt im Chat und verwenden verwaltete Tasks über AgenticOS MCP für dauerhaft zu speichernde Arbeit.

Beide Startagenten und neue Konsolenagenten enthalten Watch a command, Background topics, Work while tools run und lokale BM25-Werkzeugsuche mit fünf Ergebnissen. Sie erhalten research-, explore- und review-Spezialisten, dynamische Spezialisten und automatische sync/async-Delegation. Monitore benötigen eine dauerhafte Shell und enden mit dem Turn; Hintergrundthemen bleiben danach bestehen. Beide mitgelieferten Agenten bieten eine begrenzte Suche in früheren Gesprächen. Für neue Konsolenagenten lässt sie sich aktivieren. Wenn sie aktiv ist, liefert sie zuerst Ausschnitte und anschließend begrenzte Transkriptfenster. Gruppen und unbeaufsichtigte Läufe können keine private Historie durchsuchen.

Nur der mitgelieferte AgenticOS enthält Computer use, Webbrowser und Coding agent. Desktop-Steuerung und Programmierung verwenden standardmäßig den genehmigten Desktop; Sandbox-Programmierung benötigt konfigurierte Zugangsdaten. Auch der mitgelieferte Browser verwendet den gekoppelten Desktop; alternativ kann ein Administrator einen Browser-Endpunkt des Deployments konfigurieren. Neue Agenten erben die gemeinsame Einrichtung ohne diese drei Werkzeuge. AgenticOS beantwortet Plattformfragen direkt mit seinem Leitfaden und AgenticOS MCP. Die Vorgaben pinnen Architect nicht mehr; die Aktualisierung entfernt den unveränderten mitgelieferten Pin und behält eigene Delegierte.

Jede Organisation erhält **AgenticOS** für allgemeine Aufgaben, mit Gedächtnis.
**Architect** für die Einrichtung der Plattform ist standardmäßig aus; eine
Organisation, die ihn einschaltet, bekommt ihn ebenfalls mit Gedächtnis. Neue
Agenten in der Konsole beginnen mit der aktuellen AgenticOS-Vorlage; anschließend
lassen sich Prompt und Werkzeuge anpassen. Wo der Architect eingeschaltet ist, kann
AgenticOS ihn über AgenticOS MCP um Hilfe bitten. Berechtigungen, Budgets und Genehmigungen
gelten weiterhin.

Eine neue Organisation wird mit beiden angelegt, installiert für ihren Eigentümer.
Sie bleiben Entwürfe, bis die Organisation ein Modell hat: Das erste gemeinsame
Modell veröffentlicht sie beim nächsten Öffnen der Konsole, und die erste Aufgabe
veröffentlicht AgenticOS auf dem dort gewählten Modell. Eine fehlgeschlagene
Installation - etwa an der Agent-Obergrenze des Deployments - wird protokolliert
und beim nächsten Blick der Konsole erneut versucht, statt die Organisation
abzulehnen. Eine früher angelegte Organisation erhält beide beim ersten Öffnen der
Konsole. Ein neuer Chat beginnt mit AgenticOS, sofern Sie keinen anderen Agent als
Standard markiert haben.

Beim Öffnen der Konsole werden mitgelieferte Einstellungen geprüft. Unveränderte
Anweisungen, Capabilities, MCP-Bindungen, Skills und Gesprächseinstiege erhalten
Updates. Ein anderes Modell oder Budget blockiert diese Updates nicht; die
gewählten Werte bleiben erhalten. Eigene Prompts und Werkzeugeinstellungen
werden geschützt. Unveröffentlichte Änderungen bleiben Entwürfe und werden beim
Update des laufenden Agenten nicht mitveröffentlicht. Archivierte Agenten bleiben
archiviert. Ältere Installationen werden anhand ihrer Herkunft oder bekannter
historischer Vorgaben erkannt, nicht allein am Namen.

Der Chat zeigt bestätigte Gedächtnisspeicherungen und Korrekturen mit einem Link
zu **Dein Gedächtnis** (Your memory). Ablehnungen und strittige Angaben gelten nicht als erfolgreiche
Speicherung. Vorschläge für Routinen und Beobachtungen erscheinen als Karten zur
Prüfung vor der Aktivierung. Ausführungs- und Zustelloptionen stehen unter
**Erweiterte Optionen**; ihre bisherigen Standardwerte bleiben erhalten.

## Änderungen von anderswo { #changes-made-elsewhere }

Eine offene Seite hält mit Änderungen Schritt, die anderswo gemacht werden: in
der Konsole eines Kollegen, durch ein Skript mit einem [API-Schlüssel](api.md),
durch Claude Code über den [MCP-Server der Plattform](mcp.md#agenticos-as-an-mcp-server)
oder durch den Architekten. Jeder erfolgreiche Schreibvorgang wird den offenen
Konsolen der Organisation gemeldet, sobald er festgeschrieben ist, auch die, die
nur die Konsole macht — Freigaben, Routinen, Kanal-Bots, Gruppenfreigaben,
Benachrichtigungseinstellungen —, und eine Liste oder Detailseite ohne
ungespeicherte Änderungen lädt an Ort und Stelle neu. Ein mit einem Schlüssel
erstellter Agent erscheint auf der Seite Agents, ohne dass Sie neu laden, und ein
in einem Tab freigegebener Agent zeigt sein neues Publikum in einem anderen.

Auch Runs werden gemeldet, wenn sie starten, bei einer Freigabe oder einer Frage
anhalten und enden: Ein Run, den ein Zeitplan auslöst, erscheint auf einer
offenen Activity-Seite und ändert dort seinen Status, ohne dass eine Anfrage von
Ihnen dahintersteht.

Ebenso Datasets: ein hinzugefügter oder entfernter Fall, eine Änderung an der
Bewertung, ein Score oder eine Review-Entscheidung und Entwürfe, die der
[Fallgenerator](datasets.md#generating-cases) im Hintergrund fertigstellt - sie
erscheinen ohne Neuladen im Tab Generated eines offenen Datasets.

Wissenslücken werden ebenso gemeldet: Ein Thema, das in einem Tab verworfen oder
entworfen wurde, und die Fragen, die ein Gruppierungslauf alle 15 Minuten
einordnet, erscheinen auf einem offenen Tab Wissenslücken ohne Neuladen.

Die Ausnahme ist der Builder, weil er Ihren Entwurf beim Tippen speichert. Ändert
sich der Agent, den Sie bearbeiten, anderswo, hört er auf zu speichern und holt
die neue Version. Ohne ungespeicherte Änderungen übernimmt er sie einfach; mit
ungespeicherten Änderungen sagt er, wer ihn worüber geändert hat, und wartet auf
Ihre Wahl: **Neu laden** (deren Version) oder **Meine Änderungen behalten** (Ihre,
über deren gespeichert).

Sie erfahren nur, was Sie lesen dürfen: Eine Änderung an einem Agent, einem
Skill, einer Wissensbasis, einer Kontextdatei, einer Seite, einem Schlüssel,
einem MCP-Server oder einem Dataset, die Sie nicht sehen, erreicht Ihre Konsole nie, und eine
Löschung erreicht nur Rollen, die jede Zeile dieser Art sehen. Runs erreichen die
Rollen, die den Run-Verlauf lesen oder über Freigaben entscheiden, Wissenslücken
die Rollen, die jeden Run lesen, Kanal-Bots die
Rollen, die sie verwalten, und Ihre Benachrichtigungen nur Sie. Bricht die Verbindung ab, arbeitet die Konsole wie
bisher und verbindet sich selbst wieder.

## Chat { #chat }

Gemeinsame Räume, Projektchats und zur Bearbeitung freigegebene Gespräche verwenden sichtbare Chatbeiträge statt verborgener Modell-Checkpoints. Ein anderer Teilnehmer übernimmt keine privaten Toolergebnisse oder Denkprozesse eines früheren Autors; bei Bedarf fragt der Agent mit den Verbindungen der aktuellen Person erneut ab. Auch ein Fork einer geteilten Quelle lässt verborgene Checkpoints zurück. Private Webchats und Direktnachrichten behalten den strukturierten Modellverlauf.

Private Checkpoints sind an den Agenten, die tatsächlich aufgelösten Modellziele einschließlich Fallback-Verbindungen, die Ziele jedes zweiten Modells, das die Unterhaltung liest (jedes [Run-Reviewers](governance.md#run-reviewers) sowie eines Tool-Aufruf-Prüfers oder [Freigabeprüfers](governance.md#approval-reviewer) mit `include_conversation`), sowie die in diesem Turn verwendeten MCP-Konten, Endpunkte und Autorisierungsgenerationen gebunden. Ein anderer Agent, Endpunkt oder Anschluss baut den Verlauf aus sichtbaren Chatnachrichten neu auf, statt frühere verborgene Werkzeugergebnisse an einen anderen Empfänger zu senden.

Ältere Checkpoints ohne diese Herkunft verwenden ebenfalls den sichtbaren Verlauf. Ein wartender Lauf kann nach einem Zielwechsel nicht fortgesetzt werden: Stellen Sie seine ursprüngliche Konfiguration wieder her oder beginnen Sie einen neuen Turn. Vor der Erfassung des Empfängers angehaltene Läufe müssen neu gestartet werden.

Hier sprechen Sie mit einem veröffentlichten Agent. Die Auswahl entscheidet,
welcher Agent antwortet, und der Run verhält sich genau so, wie er es in Slack
oder hinter der API täte — dasselbe Budget, dasselbe Tor für Freigaben, dieselbe
Audit-Spur, weil [jede Oberfläche durch einen einzigen Runner
läuft](channels.md).

**Die Liste der Unterhaltungen** zeigt, mit wem jeder Thread ist und wann er
sich zuletzt bewegt hat. Einer, dessen Run noch arbeitet, zeigt einen Spinner und
wie lange er schon läuft; einer mit einer Antwort, die Sie seit dem letzten Öffnen
nicht gesehen haben, trägt einen Punkt, den das Öffnen löscht - nur für Sie, denn
einen geteilten Thread liest jeder seiner Leser für sich.

Unterhaltungen, die andere mit Ihnen geteilt haben, stehen unter **Mit Ihnen
geteilt**, unter Ihren Favoriten. Umbenennen, Teilen, Archivieren und Löschen
liegen bei ihren Besitzern. Im Menü können Sie Favoriten setzen oder entfernen und **Aus meinen Chats entfernen** wählen,
das Ihren Zugriff beendet und die Unterhaltung für alle anderen unverändert
lässt. Eine zum Lesen mit Ihnen geteilte Unterhaltung hat kein Eingabefeld.
Teilt jemand eine Unterhaltung mit Ihnen, erhalten Sie eine Benachrichtigung,
die sie öffnet. Ungelesene und favorisierte geteilte Unterhaltungen stehen in ihren üblichen Bereichen.

Unter **Teilen** hat jede Person, mit der die Unterhaltung geteilt ist, neben
ihrem Namen eine Auswahl **Ansehen** oder **Bearbeiten**, um zu ändern, was sie
darf, ohne den Zugriff zu entziehen und neu zu teilen. Ein Freigabelink bleibt
schreibgeschützt.

Direkte Freigaben sind pro Minute auf 100 Versuche je Organisation, 20 je Absender, 20 je Empfänger und fünf je Absender–Empfänger-Paar innerhalb der Organisation begrenzt. Neue Unterhaltungen setzen diese Grenzen nicht zurück. Eine Ablehnung liefert `429` mit einer Wartezeit und erstellt weder Freigabe noch Benachrichtigung. Freigabelisten und tatsächlicher Zugriff werden bei aktiver Seite alle 15 Sekunden aktualisiert.

Drei Dinge im Eingabefeld sind wissenswert.

**Ihre eigenen Konten.** Ein Agent, der an [das eigene Konto jeder
Person](mcp.md#whose-account-a-binding-speaks-through) bei einem Dienst gebunden
ist, spricht mit diesem Dienst als Sie. Die Steuerelemente des Chats führen auf,
welche Dienste des Agents ein Konto von Ihnen brauchen und ob es jeweils bereit
ist, mit einer Schaltfläche, die die Zustimmungsseite des Providers in einem
neuen Tab öffnet. Fragen Sie, bevor Sie sich verbunden haben, erscheint nichts,
bis der Agent den Dienst tatsächlich braucht: Dann hält die Antwort an einer
Karte mit dieser Schaltfläche an, und sobald das Konto verbunden ist, geht
dieselbe Antwort damit weiter. **Überspringen** lässt sie ohne ihn weitergehen.

**Anhänge** werden geparst und nur dieser einen Unterhaltung übergeben; sie
werden keiner [Knowledge-Collection](file-processing.md) hinzugefügt. Siehe
[Dateiverarbeitung](file-processing.md#chat-file-uploads).

**Slash commands** werden zu einem Prompt expandiert, bevor die Nachricht
gesendet wird. Die eingebauten liefert das Produkt mit; eigene schreiben Sie
unter **Settings → Slash commands**, und jeden eingebauten, den Sie nie nutzen,
können Sie ausblenden. Sie gehören Ihnen, nicht der Organisation.

**`@` zeigt dem Agent, was er nutzen soll.** Tippen Sie `@`, und ein Menü bietet in
dieser Reihenfolge, was der Agent nutzen kann: seine MCP-Server, die Agents, an die
er Arbeit übergibt (wenn die Delegations-Capability an ist), seine Capabilities -
**Sandbox**, **Web research** - seine Skills, dann seine Wissensbasen und
Kontextdateien. Die Auswahl bleibt als `@Name` in Ihrem Text, mit ihrem Logo
markiert, und der Agent wird angewiesen, sie zu nutzen - die Werkzeuge eines
Servers oder einer Capability, die Suche einer Wissensbasis, einen Skill -, ohne
dass ihr Inhalt eingefügt wird. Einen Agent zu nennen, an den er
delegiert, übergibt ihm die Arbeit und ändert nicht, wer antwortet; ein Agent unter
**In diesen Chat holen** tut es - siehe [Mehrere Agents in einem Chat](#several-agents). Löschen Sie `@Name`, und die Auswahl ist weg. Ein
eingefügter Link zeigt das Symbol seiner Website über dem Feld und in der
gesendeten Nachricht. Eine Erwähnung erweitert nie, was der Agent erreicht: Der
Server prüft jede erneut als Sie, gegen das, was der Agent bereits hat. Im
Testpanel des Builders liest das Menü den Entwurf, den Sie testen. Solange ein Gespräch leer ist, zeigt das Feld nacheinander
Beispiele aus dem, was der Agent nutzen kann - seinem Server, einer Capability,
einem Delegierten, einem Skill - und `/`; sie verschwinden, sobald Sie
hineinklicken. Darüber sind die Karten die eigenen **ersten Nachrichten** des
Agents, im Builder unter seinen Instruktionen gesetzt; ein Agent ohne sie bietet
die vier des Chats an, darunter eine, die fragt, was er kann, und eine, die eine
Routine einrichtet.

Auch das Menü **+** listet auf, was der Agent hat: **Skills**, **Verbindungen** und **Wissen**.
Öffnen Sie eine Liste, suchen Sie darin, und die Auswahl steht als dasselbe `@Name` im Text.
**Verbindungen** zeigt auch Dienste, die Sie noch nicht verbunden haben, und lässt sie verbinden.
In einem Raum gehören die Listen dem Agenten, den Ihre Nachricht nennt, oder dem, der zuletzt geantwortet hat;
eine Auswahl aus dessen Liste nennt auch ihn.

Unterhaltungslisten behalten den Hauptagenten bei und nennen zusätzlich Claude Code oder Codex, wenn gespeicherte Aufgabenberichte ihre Mitarbeit belegen. Sidebar, Projektchats, Dashboard und Quick-Ask-Verlauf verwenden dieselben Symbole und Beschriftungen. Jeder Coding-Harness erscheint einmal, bleibt nach dem Aktualisieren sichtbar und ist unabhängig von aktuellen Chat-Einstellungen. Die Auswahl ohne Ausführung fügt ihn nicht zum Verlauf hinzu.

Das Files-Panel öffnet sich mit Kacheln, die in jede Datei blicken - das Bild, die ersten Zeilen oder ihre Art -, mit einem Chip pro oberstem Ordner zum Eingrenzen; **Als Liste anzeigen** wechselt zum Baum, der Dateien nach Ordnern gruppiert und gleiche Namen in verschiedenen Verzeichnissen unterscheidet. HTML-Vorschauen laden lokale Stylesheets und ihre verschachtelten Ressourcen über denselben Dateizugriff wie die Seite. Vorschau und Quelltext bleiben getrennt; Skripte sind deaktiviert. Ist ein Stylesheet nicht lesbar, nennt die Vorschau die betroffene Datei.

Unter einer Antwort stehen Links zu den in diesem Turn geänderten Dateien, außer denen, die der Turn schon zeigt: Eine Datei, die der Agent selbst geschrieben hat, hat ihre Karte im Turn, und eine als App veröffentlichte Seite erscheint nur als App. Programmieraufgaben verwenden ihren gespeicherten Änderungssatz einschließlich Shell-Änderungen; ohne Änderungssatz nutzen sie den Harness-Bericht. Das Aufgabenpanel bietet **Diese Aufgabe rückgängig machen** an, wenn du den ursprünglichen Workspace bearbeiten darfst und der Snapshot vollständig ist. Die Links öffnen aktuelle Workspace-Dateien, keine versionierte Kopie.

Die Rücknahme läuft als dauerhafter Job in einem isolierten Unterhaltungs-Workspace. Snapshots geteilter Bereiche bleiben schreibgeschützt. Das Panel zeigt den Fortschritt; ein unbekanntes Ergebnis reserviert den Workspace, bis Erneut versuchen seine Dateien prüft.

Snapshots für Rücknahmen sind auf 2 MiB pro Datei und insgesamt 16 MiB für die Daten vor und nach der Änderung begrenzt; größere Änderungen bleiben ohne Rücknahme einsehbar. Die Prüfung begrenzt auch das Lesen älterer Snapshots. Pro Minute sind sechs Anfragen pro Person und zwanzig pro Organisation zulässig, mit einer lokalen Grenze bei Redis-Ausfällen. Jede Organisation führt höchstens einen Rücknahme-Job gleichzeitig aus.

Der Chat gruppiert Fortschrittsmeldungen mit den zugehörigen Werkzeugaufrufen. Während der Arbeit bleibt die neueste Meldung sichtbar. Klappe die Arbeitszeile auf, um frühere Meldungen und Aufrufe in ihrer Reihenfolge zu sehen. Die endgültige Antwort, Fragen, Freigaben und visuelle Ergebnisse bleiben sichtbar. Nach einem Abbruch oder Fehler kennzeichnet der Chat unvollständigen Text.

Ein aufgeklappter Werkzeugschritt zeigt sein Ergebnis lesbar: Eine Web- oder Wissenssuche zeigt ihre Quellen und Passagen, jedes andere Werkzeug, auch das eines MCP-Servers, zeigt Eingabe und Ausgabe als Felder, Tabellen, Links und Text, mit gerendertem Markdown. **Rohdaten anzeigen** neben dem Schritt zeigt die genauen Argumente und die Ausgabe. Diagramme, erzeugte Medien, erstellte Dateien und Berichte über Codeänderungen erscheinen einmal im Gespräch, außerhalb der Arbeitsdetails. Vorschauen verwenden dieselbe authentifizierte oder eingebettete Zugriffsgrenze wie das Gespräch.

Fragen erscheinen innerhalb der Unterhaltung, außerhalb des Eingabebereichs. Beim Senden bleiben die Auswahlmöglichkeiten sichtbar und gesperrt, bis der Server die Antworten bestätigt. Danach wird die Frage zur kompakten Antwortübersicht; einmaliges Aufklappen zeigt alle Fragen und Antworten. Eine Schaltfläche über der Eingabe führt zur offenen Frage. Beim Lesen älterer Nachrichten bleibt die Position erhalten; neue Fragen übernehmen nicht den Fokus.

Eine Freigabe im Chat zeigt umso mehr, je schwerer der Aufruf rückgängig zu machen ist. Ein einzelner Schreibvorgang auf der Plattform, den du zurücknehmen kannst, etwa eine Zelle oder eine Aufgabe, ist eine Zeile über dem Eingabefeld und fragt in den Worten der Tabelle, zum Beispiel mit altem und neuem Wert. Wo der Chat eine Antwort merken darf, beendet ein Kontrollkästchen die Nachfragen zu diesem Tool in diesem Chat.

Eine Einladung, eine Freigabe an andere, eine geänderte Sichtbarkeit oder Rolle, eine Veröffentlichung oder ein öffentlicher Link bekommt eine ganze Karte: wer und was mit Namen, was sofort passiert, und eine Schaltfläche, die die Aktion nennt. Ein [Plan](governance.md#plan-approval) listet seine Schritte, markiert die von deiner Zustimmung erfassten und sagt, welche erneut fragen.

Jeder andere Aufruf zeigt Operation, Symbol, Thema und Ziel.

Eine Nachricht vor dem Senden zeigt ihren Text auf der Karte. Die genauen Argumente stehen unter Details, und **Anpassen** lehnt den Aufruf ab und teilt dem Agent mit, was sich ändern soll. Wer antworten darf und was gemerkt werden kann, folgt denselben Regeln wie die Freigabewarteschlange.

Abgeschlossene Aktivität erhält ein dezentes Abschlusszeichen, wartende Schritte einen eigenen Status. Laufende Schritte behalten ihr Operationssymbol statt einer animierten Kugel pro Aufruf. Bittet ein Delegat um ein Tool mit Freigabepflicht, nennt die Karte ihn („Asked by …“), wie der Tab Approvals.

Beim erneuten Öffnen eines Chats werden auch Freigaben und Fragen delegierter Werkzeuge wiederhergestellt, die in der Zeitleiste des übergeordneten Agenten fehlen. Während seiner genehmigten HTTP-Fortsetzung wird ein pausierter Subagent als arbeitend angezeigt. Ein abgeschlossener veröffentlichter Unteragent behält sein eigenes Ergebnis, wenn der übergeordnete Agent auf eine weitere Entscheidung wartet.

Eingehender Text bleibt lesbar, während das Markdown-Modul lädt. Das Eingabefeld hat eine undurchsichtige Fläche und einen dezenten Fokuszustand, ohne bewegten Rahmen oder Hintergrundunschärfe.

Aufgeklappte Arbeitsdetails haben live und im Verlauf eine begrenzte Höhe und einen eigenen Scrollbereich. Aufeinanderfolgende Segmente desselben Agentenlaufs teilen Zusammenfassung und Startzeit, einschließlich Fortschrittsmeldungen zwischen Tools und Fortsetzungen nach Freigaben. Ein anderer Agent oder eine dazwischenliegende Nutzernachricht beginnt einen eigenen Turn. Abgeschlossene und verschachtelte Agentenaustausche bleiben verfügbar, einschließlich Coding-Agent-Berichten; öffnen Sie einen Austausch für Anweisungen, Antwort und eingeklappte Begründung.

Erfolgreiche MCP-Schreibvorgänge zeigen verlinkte Karten für Projekte, Tabellen, Aufgaben, Datensätze, Agenten, Workflows, Skills und Context. Fehler erzeugen keine Erfolgskarten. Gesendete Nachrichten stehen nahe am oberen Rand mit Platz für die Antwort; manuelles Scrollen behält Ihre Position bei. Person- und Agent-Listen scrollen im Datensatzdialog. Fragen funktionieren auch nach genehmigten HTTP-Fortsetzungen.

Hinweise zu Ergebnissen stehen neben dem Eingabefeld. Wenn Sie eine Unterhaltung erneut öffnen oder aktualisieren, erscheinen ausstehende Werkzeugfreigaben für berechtigte Personen wieder als Entscheidungskarten mit Details und den Schaltflächen Genehmigen und Ablehnen. Auch der Posteingang zeigt Freigabebenachrichtigungen. Eine einzelne Anfrage erscheint in einer kompakten Leiste mit aufklappbaren Details. Im Inbox bleibt die Aktion zum Besprechen mit dem Agenten sichtbar. Weitere Aktionen finden sich im Zeilenmenü. Links zu Konsolenressourcen sind im Chat hervorgehoben. Code im Fließtext hat einen eigenen neutralen Hintergrund.

**Unter einer Antwort.** Ein Agent mit
[Nächsten Schritten](reference/capabilities.md#follow-ups) bietet unter seiner
neuesten Antwort bis zu drei nächste Schritte als Schaltflächen an, und ein Klick
sendet einen. Eine Zeile sagt, was er sich über Sie notiert oder vergessen hat,
mit **Verwalten (Manage)** zu [den Notizen selbst](reference/capabilities.md#memory-files)

- bitten Sie ihn, etwas zu vergessen, und er tut es. Braucht eine Anfrage eine
  Capability, die dem Agent fehlt, bietet eine Karte an, sie einzuschalten oder den
  Besitzer des Agents darum zu bitten ([wie](reference/capabilities.md)).

**Eine Anfrage behalten, die funktioniert hat.** Fahren Sie über Ihre eigene
Nachricht: Der Kalender macht daraus eine Routine - derselbe Prompt, standardmäßig
wöchentlich, auf dem Agent, der geantwortet hat -, und der Roboter öffnet für alle,
die Agents bearbeiten und veröffentlichen dürfen, einen neuen Chat mit AgenticOS
mit der Bitte, einen Agent zu bauen, der das erledigt. Fahren Sie über die Antwort,
und das Lesezeichen öffnet einen Chat, der AgenticOS bittet, einen [Skill](skills.md) daraus zu
machen, wie es erledigt wurde, damit jeder Agent es beim nächsten Mal genauso
macht; er bekommt Ihre Anfrage und die Antwort, und angeboten wird es, wer Skills
schreiben darf.

**Links, die zeigen.** Ein Konsolenlink, den ein Agent in seine Antwort schreibt -
„hier ist der Button, der Ihr Gmail verbindet“ - öffnet diese Seite, ohne die
Konsole neu zu laden, und ein `?highlight=` darin zeigt auf das Bedienelement, das
er nennt, wie die Links des Architect.

**AgenticOS beantwortet eine Begrüßung wie ein Kollege.** Ein bloßes Hallo
bekommt ein oder zwei Sätze zurück, mit Ihrem Namen, wenn er ihn kennt, und zwei
oder drei Dingen, die er als Nächstes tun könnte und die zu dem passen, was er
schon weiß: Ihre Rolle und Arbeit aus dem Profil, was er sich über Sie gemerkt hat,
das aktuelle Projekt und das bisherige Gespräch. Für eine Begrüßung ruft er kein
Werkzeug auf. Eine Aufgabe, eine Inbox-Karte oder eine Freigabe erwähnt er nur,
wenn ihm bereits eine vorliegt und sie gerade ansteht, und er meldet nie, dass er
etwas geprüft und nichts gefunden hat. Eine erste Nachricht, die schon um etwas
bittet, bekommt die Arbeit statt einer Begrüßung.

**Persönliche Unterstützung.** Wenn Ihre Organisation sie aktiviert, verbindet die
Plattform zugängliche Gespräche mit Ihrer bereichsgebundenen Erinnerung, Ihrem Profil,
sichtbaren Projekten, privaten oder zugewiesenen Aufgaben, aktuellen Routinen,
Metadaten sichtbarer Tabellen und früheren Inbox-Entscheidungen. Tabelleninhalte
werden nur als typisierte Aufgaben gelesen. Wichtige Änderungen lösen eine Aktualisierung im
Hintergrund aus; der morgendliche Durchlauf bleibt als zusätzliche Absicherung.
Die Historie wird abschnittsweise mit Quellenzitaten indexiert. Unveränderte Abschnitte
verwenden gespeicherte Prüfpunkte; eine unveränderte Auswertung ruft kein Modell auf.
Große Historien werden über mehrere Jobs fortgesetzt, statt sie auf sieben Tage oder
die ersten 400 Zeichen zu kürzen. Berechtigungen, Abmeldung und Ausgabenlimits gelten.

Jeder Vorschlag braucht Belege und eine unabhängige Modellprüfung. Er kann einen
Agent auf Abruf, regelmäßige Arbeit, eine vorhandene Aufgabe oder eine passende
verfügbare Funktion betreffen. Authentifizierte Antworten auf native Fragen zählen
als menschliche Aussagen, beliebige externe Werkzeugergebnisse nicht. Fehlende
Zeitplanentscheidungen bleiben Fragen. Vorschläge stehen unter **Vorschläge** (Suggestions),
Routine-Ergebnisse unter **Routinenergebnisse** (Routine results). Das Öffnen beginnt eine konkrete
Unterhaltung und aktiviert nichts. Kostenpflichtige Arbeit, Zeitpläne und Veröffentlichungen
behalten ihre Freigaben. Gelöschte Routinen gelten nicht als pausiert; verworfene
Absichten bleiben ruhig. Begrenzte Ressourcenlisten sind gegebenenfalls als unvollständig
markiert; ein fehlender Eintrag beweist dann nicht, dass die Ressource nicht existiert.

Die Speicherpflege priorisiert menschliche Aussagen im Kontextbudget und berücksichtigt
authentifizierte Antworten auf native Fragen chronologisch. Beständigkeit und
Geltungsbereich bleiben maßgeblich: Eine vorübergehende Aufgabe ist keine dauerhafte
Berufsbezeichnung. `?agent=<slug>` öffnet den betreffenden Agent.

**Arbeitszeiten** unter **Settings → Profile** sagen Agents, wann Sie arbeiten,
sodass eine Routine, die sie vorschlagen, in Ihren Tag fällt. Nichts wartet auf
sie: Sie sind Wissen für den Agent, kein Zeitplan.

Beim erneuten Öffnen eines Gesprächs sehen Sie die neuesten Nachrichten. Mit **Ältere Nachrichten laden** über dem Verlauf lesen Sie frühere Beiträge. Laufende Antworten und ungespeicherte Ergebnisse bleiben sichtbar, während der gespeicherte Verlauf aktualisiert wird.

Wenn eine Antwort des Assistenten nicht gespeichert werden kann, fordert der Chat Sie auf, benötigten Text vor dem Verlassen des Gesprächs zu kopieren. Das gilt auch für Teilantworten aus unterbrochenen Ausführungen. Der live übertragene Text bleibt sichtbar, kann aber beim erneuten Öffnen des Gesprächs fehlen.

**Während der Agent arbeitet**, wartet das, was Sie senden, auf seine Antwort, wie
in jedem Chat: Es steht in einer Warteschlange über dem Eingabefeld und geht
hinaus, wenn der Run endet. Ziehen Sie eine Nachricht in der Warteschlange oder
nutzen Sie ihre Pfeile, um die Reihenfolge zu ändern. **Jetzt senden** (Send now) gibt sie
stattdessen in die laufende Aufgabe - der Agent liest sie beim nächsten Schritt und
ändert den Kurs, ohne neu anzufangen, und sie erscheint im Gespräch dort, wo sie
ankam, unter dem Namen der Person, die sie gesendet hat. Eine Nachricht mit Dateien
wartet immer auf die Antwort. Slack, Telegram und Mattermost behalten ihr eigenes
Verhalten, beschrieben unter [Kanäle](channels.md).

**Gehen, während er antwortet.** Sie müssen nicht warten. Schließen Sie den Tab,
beenden Sie die App oder öffnen Sie eine andere Unterhaltung, und der Agent
beendet die Antwort selbst: Sie landet in der Unterhaltung, und der Posteingang - und
eine E-Mail, wenn Sie sie für fertige oder gescheiterte Runs eingeschaltet lassen

- sagt Ihnen, dass sie da ist, mit einem Link dorthin. Ein Turn, der nach einer
  Stunde ohne Zuschauer noch läuft, wird gestoppt, und Sie erfahren das
  ([`CHAT_DETACHED_TURN_MINUTES`](configuration.md#a-chat-turn-left-running)). Einer,
  der auf eine Freigabe oder auf Ihre Antwort auf eine Frage wartet, meldet sich
  über diese.
  Kommen Sie zurück, solange er noch antwortet - in die Unterhaltung, aus einem
  anderen Tab, nach dem Neuladen -, nimmt der Chat die Antwort dort auf, wo sie
  steht, mit allem, was der Agent bis dahin getan hat, und zeichnet sie weiter, wie
  sie ankommt. Eine unterbrochene Verbindung kommt von selbst zurück, und die
  Antwort holt auf.

**Erzeugen stoppen** stoppt einen von Ihnen gestarteten Turn auch nach dem
Neuladen des Chats. Das Eingabefeld zeigt an, dass die Anfrage noch läuft, bis der
Server antwortet. Der Chat meldet, wenn er die Anfrage nicht senden oder das
Ergebnis nicht bestätigen kann. Bei einem Turn einer anderen Person in einem
geteilten Chat schließt **Nicht mehr folgen** die Live-Ansicht. Der Agent
antwortet weiter.

**Auf dem Telefon** verhält sich der Chat wie eine Messenger-App: Das
Eingabefeld bleibt über der Tastatur und die Unterhaltung bei ihrer letzten
Nachricht, wenn sie aufgeht, Enter
beginnt eine neue Zeile, und Anhängen oder Diktieren liegen hinter einem **+**.
Felder sind nie so klein, dass iOS hineinzoomt.

Die Konsole berücksichtigt Höhe und vertikalen Versatz des sichtbaren Bereichs. Beim Fokussieren und Verlassen eines Eingabefelds auf einem Touchscreen misst sie den Tastaturübergang zusätzlich bis zu einer Sekunde lang. Ein verspätetes Viewport-Ereignis erfordert dadurch keinen Tastendruck, um das Nachrichtenfeld auszurichten. Beim Zoomen mit zwei Fingern bleibt die normale Seitennavigation erhalten.

**Zeichnungen.** Ein Agent mit [Visuals](reference/capabilities.md#visuals)
zeichnet unter seiner Nachricht - ein Diagramm, eine Erklärung mit Schiebereglern, eine
3D-Szene - und Sie sehen sie entstehen, während sie geschrieben wird; ihre Skripte
starten, wenn sie vollständig ist. Die Schaltfläche oben rechts öffnet den
Seitenbereich. Der Tab **Code** hebt die Syntax von SVG und HTML farbig hervor.
Im Seitenbereich können Sie die Zeichnung herunterladen, eine SVG als Bild
kopieren, die Zeichnung vergrößern oder als [App](artifacts.md#visuals)
speichern. Sie erhalten einen Link zum
Teilen. Meldet eine Zeichnung einen Fehler, weiß der Agent schon davon; **Beheben**
fragt erneut. Überarbeitet der Agent eine Zeichnung in derselben Antwort, wird nur
die Überarbeitung gezeigt. Auf einem Telefon öffnet ein Tippen sie im Arbeitsbereich.
Die Karte **Neueste Visuals** auf dem Dashboard zeigt die zuletzt für Sie
gezeichneten, jede öffnet das Gespräch, in dem sie entstand.

**Entwürfe.** Ein Agent mit [Entwürfen](reference/capabilities.md#drafts) zeigt Text,
den Sie anderswo versenden oder einfügen - eine E-Mail, eine Antwort, einen Beitrag -
als Karte in seiner Antwort. Jeder Teil hat ein eigenes Kopiersymbol, das reinen Text
kopiert; mehrere Varianten eines Entwurfs sind Tabs in derselben Karte. Das eigene
**Kopieren** einer Nachricht enthält auch ihre Entwürfe.

**Einem Durchlauf zusehen.** Der [Webbrowser](reference/capabilities.md#browser-automation)
öffnet bei ausreichend Platz ein hohes Panel neben dem Gespräch. Nutzt der Agent Browser
oder Desktop, öffnet sich die passende Vorschau, auch bei einer bereits laufenden
Umgebung. Das Laden des Verlaufs öffnet sie nicht; nach dem Schließen bleibt sie bis
zur nächsten Werkzeugaktion geschlossen. Bereitschaftsmeldungen und wiederholte
Stream-Ereignisse nach dem Wiederverbinden öffnen sie nicht erneut. Die Gesprächsliste
behält Ihre manuelle Auswahl. Auf dem Telefon füllt das Panel den Bildschirm.
Der eigene Browser passt sich an das Panel an, solange niemand anders steuert.
Während der Arbeit des Agents oder der Steuerung durch eine andere Person behält das
Bild seine Proportionen.

Browser-Tabs verwenden dieselben Seitensymbole wie die Links in der Antwort.
Jede Antwort behält einen kompakten Seitenlink pro Browser-Tab mit Symbol, Titel und
Domain. Navigation aktualisiert diesen Link statt weitere Karten anzulegen. Der Link
öffnet dasselbe Panel. Zwischenmeldungen und Werkzeugschritte teilen sich eine
aufklappbare Aktivitätszeile; die abschließende Antwort und Fragen bleiben sichtbar.

Eine [Umgebung für das Gespräch](sandbox.md#conversation-environments) behält die
Live-Seite bis **End** oder zum Leerlauflimit. Älteres Browsing mit Run-Lebensdauer
schließt die Seite nach dem Run. **Sitzung fortsetzen** kann den privaten Checkpoint
bis zu einer Stunde wiederherstellen: URLs, Cookies und Local Storage, aber keine
ungespeicherten Formulare oder JavaScript-Speicher. Der Agent liest neue Elementnummern.

**Einen Durchlauf übernehmen.** Während ein Durchlauf läuft, pausiert **Übernehmen** in
der Leiste unter der Seite, die sagt, wer steuert, den Agent nach seinem laufenden Schritt und gibt Ihnen die
Seite, im selben Fenster: klicken, tippen, scrollen, einfügen. **Zurückgeben**, und der
Agent macht dort weiter, wo Sie aufgehört haben. Kommt der Agent allein nicht über eine
Seite hinweg - eine Anmeldung, ein Captcha -, sagt der Browser _Der Agent
braucht Sie_ und wofür. Wer Runs sehen, aber den Agent nicht bearbeiten darf, kann
zusehen, nicht steuern. Dasselbe Fenster öffnet sich über den Link eines Kanals auf
einer eigenen Seite. Siehe [Webbrowser](reference/capabilities.md#browser-automation).

**Auf die Seite zeigen.** Mit der Sprechblase in der Werkzeugleiste des Browsers
klickst du auf eine Stelle der Seite und schreibst eine Notiz dazu - _dieser Knopf,
nicht der andere_. **Zur Nachricht hinzufügen** (Add to message) legt die Seite als Bild mit markierter Stelle in
deine Nachricht, mit deiner Notiz und der Adresse der Seite, zum Senden oder
Weiterschreiben. Das geht auch bei einem beendeten Browse, auf seinem letzten Bild.

**Angemeldet bleiben.** Wenn der Browse für dich handelt - dein eigener Chat, deine
Direktnachricht, dein eigener Zeitplan -, bietet **Zurückgeben** _Anmeldung bei …
behalten_ für die Seite an, auf der du bist. Hake es nach der Anmeldung an, und
spätere Browses für dich starten dort angemeldet: Cookies und Speicher der Seite
liegen versiegelt im Vault, nur für dich, werden nie angezeigt und nie für einen
Widget-Besucher, einen geteilten Raum, einen API-Schlüssel oder einen Ereignis-Trigger
genutzt. **Einstellungen → Anmeldungen** listet die behaltenen Seiten, und
**Vergessen** lässt den nächsten Browse abgemeldet starten. **Bei einer Website
anmelden** öffnet dort einen Browser auf einer beliebigen Seite, nur für dich, bevor ein
Agent ihn braucht: anmelden, mit angehaktem Feld zurückgeben, und die Anmeldung wird
genauso behalten. Dafür braucht das Deployment seinen Anmelde-Browser
([`BROWSER_SIGN_IN_CDP_URL`](configuration.md)).

**Einen wartenden Lauf stoppen.** Im Eingabefeld bleibt **Stop** verfügbar, während der
Agent auf eine Antwort, eine Genehmigung oder eine Kontoverbindung wartet. Das gilt auch
nach dem Neuladen einer ausstehenden Frage oder Genehmigung. Das Stoppen schließt
ausstehende Aufrufe, ohne das Modell fortzusetzen, und erhält die bereits erfassten
Kosten. Sie können eigene Läufe stoppen. Genehmigungsberechtigte können außerdem Läufe
stoppen, die auf eine Genehmigung warten. Um in einem Raum den Lauf einer anderen Person
zu stoppen, müssen sie weiterhin Mitglied des Raums sein. Verhindert ein vorübergehender
Fehler das Stoppen, bleibt die Karte für einen erneuten Versuch verfügbar.

### Was eine Antwort zeigen kann { #answer-rendering }

Eine Antwort ist Markdown, und einige seiner Elemente werden gezeichnet statt
ausgegeben:

- **Diagramme.** Ein Codeblock `mermaid` wird zum Diagramm. Auf einem schmalen
  Bildschirm behält er eine lesbare Größe und scrollt seitlich. Die Sandbox erlaubt nur eingebettete Bilder.
  Lehnt der Renderer ein Diagramm ab, bleibt sein Quelltext verfügbar. Ein Klick auf
  einen Block setzt eine Frage dazu ins Nachrichtenfeld.
- **Datendiagramme.** Schalte ein Diagramm an Ort und Stelle auf seine Tabelle oder eine
  einzelne Zahl um. Beim Zeigen auf einen Balken erscheint der genaue Betrag.
- **Formeln.** `$$ ... $$` wird als abgesetzte Formel gesetzt. Ein einzelnes `$` bleibt
  Text, damit Preise Preise bleiben.
- **Änderungen.** Ein Block `diff` zeigt entfernte Zeilen rot und hinzugefügte grün,
  wie ein Änderungsentwurf.
- **Tabellen** sortieren nach der angeklickten Spaltenüberschrift: aufsteigend,
  absteigend, dann wieder in der Reihenfolge, in der der Agent sie geschrieben hat.
- **Quellenangaben.** Beim Überfahren einer Quellennummer erscheint eine Vorschau der
  Quelle; ein Klick öffnet **Quellen** an dieser Stelle. Auf dem Telefon öffnet ein
  Tippen **Quellen** direkt.
- **Ergebnisse.** Was ein Zug getan hat, erscheint als Karten: neue Zeilen in ihrer
  Tabelle, der alte Wert neben dem neuen, Aufgaben zum Abhaken oder Verschieben zwischen
  Spalten, die Entscheidung einer Evaluation mit der schlechter gewordenen Antwort und ein
  Quadrat für jeden ausgeführten Test.

Tippe im Hauptchat auf ein Vorschaubild, um es zu vergrößern. Wähle bei
einem abgeschlossenen `html`-Block **Vorschau** für einfache Textelemente
wie `<details>` mit `<summary>`. Nicht unterstützte Elemente, Skripte und
Stile bleiben in der Codeansicht.

**Intelligent UI.** Beschreibe, was du entscheiden möchtest. Schreibe
zum Beispiel „Ich habe 90 Minuten für einen Spaziergang und das Mittagessen.
Beginne mit je 45 Minuten. Ich möchte andere Aufteilungen ausprobieren.“
Der Agent kann von sich aus einen Schieberegler einfügen. Bei drei bis
acht Anteilen passen sich die übrigen Regler so an, dass die Summe gleich
bleibt. Bitte um zwei bis sechs Angebote, um eine Karte auszuwählen.

Auf diesem Gerät merkt sich dein Browser für jede Nachricht die Werte der
Schieberegler, die ausgewählte Karte, die Sortierung der Tabelle und den
Tab **Code** oder **Vorschau**. Die Einstellungen gelten getrennt für jedes
Konto und jede Organisation. Wenn du die Websitedaten löschst, gehen sie
verloren. Der Agent erfährt deine Wahl erst, wenn du sie ihm mitteilst.

Mit dem Recht zum Erstellen von Apps kannst du über **… → In Apps speichern**
einen privaten Markdown-Entwurf mit den aktuellen Werten oder dem gewählten
Angebot erstellen. Wähle **Entwurf öffnen**, um ihn zu bearbeiten.
Auch Inhaber und Administratoren der Organisation können private Entwürfe
öffnen. Siehe [Apps](artifacts.de.md).

Im Textchat der Hauptansicht erhalten auch bereits veröffentlichte Agenten
diese Hinweise bei jeder Nachricht. Der Agent kann genaue Werte in einer
Tabelle vergleichen oder mit der Diagrammfunktion einen Verlauf zeigen.
Du kannst weiterhin um reinen Text bitten. Für einen Schieberegler kannst
du auch direkt um einen mit `ui` markierten Codeblock mit ganzen Zahlen
und folgender JSON-Struktur bitten.

```json
{"type":"allocation","label":"Spaziergang","remainder":"Mittagessen","value":45,"total":90,"unit":"min"}
```

Ab drei Anteilen ersetzt du `label`, `remainder` und `value` auf oberster
Ebene durch `title` und `items`. Jeder Eintrag hat ein eindeutiges `label`
und einen ganzzahligen `value`. Die Summe muss `total` ergeben. Für
Angebotskarten kannst du zum Beispiel Folgendes verwenden
`{"type":"offers","title":"Support","options":[{"label":"Basis","price":"10 €"},{"label":"Plus","detail":"Telefonischer Support"}]}`.

Scrolle auf dem Telefon nach oben, um das automatische Scrollen anzuhalten.
Der Pfeil nach unten bringt dich ans Ende. Halte auf unterstützten Geräten
eine Antwort gedrückt und wähle **Vorlesen**. Der Player über dem Eingabefeld
verwendet eine lokale Stimme. Bei erzeugten Aufnahmen mit Ausgangstext
wird das aktuelle Wort anhand der Aufnahmedauer geschätzt.

### Diktieren { #dictation }

Das Mikrofon steht bei jedem Agent neben Senden und im Menü `+`. Es macht aus
Sprache Text im Feld und sendet ihn nie: Was Sie gesagt haben, landet dort, wo
der Cursor stand, als Sie das Mikrofon gedrückt haben, bereit zum Bearbeiten, und
geht nirgendwohin, bis Sie Senden drücken. Wie transkribiert wird, entscheidet
der Agent, auf dem Reiter Diktieren [seiner Karte Stimme (Voice)](#an-agents-voice-card):

- **Mit einem Anbieter transkribieren** an — der Browser nimmt auf, und dieses
  Deployment schickt die Aufnahme an den Anbieter des Agents oder den Standard
  der Organisation. Das funktioniert in jedem Browser, der aufnehmen kann.
  Endpunkt, Limits und was festgehalten wird, stehen unter
  [Diktieren im Chat](ml-services.md#dictation-in-chat).
- Aus, oder ohne Schlüssel, mit dem gesendet werden kann — die eigene
  Spracherkennung des Browsers, sodass der Ton an den Browserhersteller geht
  (Google, Apple) und nichts kostet.
  Firefox hat keine integrierte Spracherkennung. Das Eingabefeld meldet, wenn das Mikrofon oder die Spracherkennung nicht verfügbar ist.

Mit einem Anbieter zeigt der Hauptchat Abbrechen, Pegel, Timer und Stopp direkt im Eingabefeld.
**Enter** stoppt und transkribiert, **Escape** bricht
ab, und nichts, was während einer laufenden oder transkribierten Aufnahme
getippt oder gedrückt wird, wird gesendet. Die Aufnahme stoppt von selbst beim
längsten Diktat der Organisation und wird transkribiert, und ein mittendrin
abgestecktes Mikrofon beendet sie genauso, statt sie zu verwerfen. Dauert das
Hochladen länger als eine Sekunde, zeigt die Pille, wie viel schon oben ist;
danach sagt sie **Wird transkribiert**, bis der Text da ist.

Die Browsererkennung zeigt **Hört zu** und **Diktieren beenden**. Tippen oder Senden beendet das Diktat. Sobald ein Entwurf bereit ist, erscheint die Senden-Schaltfläche.

Hinweise zum Diktieren erscheinen über dem Eingabefeld: die Berechtigungsabfrage, ein blockiertes oder
fehlendes Mikrofon, die letzten 30 Sekunden, fünf Sekunden ohne Ton, eine
Aufnahme unter einer Sekunde (nicht gesendet), eine am Limit gestoppte Aufnahme
und jeder Fehler. Wie viele Wörter eingefügt wurden, wird einem Screenreader
angesagt statt angezeigt, denn die Wörter stehen im Feld.

Eine Aufnahme, die aus einem Grund scheiterte, den erneutes Senden beheben
kann - ein Fehler oder eine Zeitüberschreitung des Providers, das Netzwerk, das
Minutenlimit -, bleibt, bis Sie **Erneut versuchen** oder **Verwerfen** drücken.
Jeder andere Fehler behält nichts. Die meisten würden auf dieselbe Weise erneut
scheitern: keine Sprache gehört, eine zu große Aufnahme, Diktieren nicht
eingerichtet oder falsch eingerichtet, etwa wenn ein Transkriptionsserver kein
JSON antwortet. Auch eine Aufnahme, die abgelehnt wurde, weil Sie abgemeldet
waren oder diesem Agenten nicht diktieren dürfen, wird nicht behalten: Nehmen
Sie erneut auf, sobald Sie angemeldet sind oder Zugriff haben.

Das Leuchten um das Feld einer Hosted Page, während Sie sprechen, folgt
**Diktieranimation (Voice glow)** unter **Einstellungen → Profil → Darstellung
(Settings → Profile → Appearance)**, neben Design und **Bewegung (Motion)**:
**Kräftig (Vivid)**, **Dezent (Subtle)** (der Standard) oder **Aus (Off)**. Es
wird pro Browser gespeichert. **Bewegung** bestimmt, wie viel Bewegung die ganze
Konsole zeigt: **System** folgt der Einstellung für reduzierte
Bewegung im Betriebssystem, **Reduziert (Reduce)** reduziert die Bewegung auch
ohne sie, und **Voll (Full)** (Standard in einem neuen Browser) behält sie, was auch immer das Betriebssystem
sagt. Solange die Bewegung
reduziert ist, gibt es gar kein Leuchten, der Streifen erscheint ohne Gleiten,
und der Pegel ist eine fünfstufige Anzeige.

**Workflow-Schritte** in derselben Karte wählt, wie die Workflow-Canvas einen Schritt
zeichnet: **Farbig (In colour)** (der Standard) zeichnet jeden Schritt in seiner
Familie, **Schlicht (Simple)** lässt die Kacheln neutral und die Minikarte grau. Die
Einstellung wird pro Browser gespeichert; denselben Schalter hat die Werkzeugleiste der
Canvas. Siehe [Wie ein Schritt gezeichnet wird](workflows.md#how-a-step-is-drawn).

### Die Karte Stimme (Voice) { #the-voice-card }

Auf der Seite **Mitglieder (Members)** der Organisation, für jemanden mit
`org:settings`. Sie hält den Speech-to-Text-**Standard**, den Agents und
Channel-Bots erben, und wie lange ein Diktat dauern darf; ob ein Agent mit einem
Anbieter diktiert oder Anrufe annimmt, wird auf seiner eigenen Karte Stimme
(Voice) eingeschaltet. **Maximale Aufnahmelänge** reicht von 10 Sekunden bis 10
Minuten. **Standardanbieter** ist Anbieter und Modell aus dem
Speech-to-Text-Katalog und eine Sprache (automatisch erkennen oder eine feste
Sprache, was genauer ist). Er ist auch das, wohin
[Channel-Bots](channels.md#what-every-channel-shares), die erben, ihre
Sprachnachrichten schicken; **Keiner (None)** löscht ihn.

**Schlüssel**, neben dem Anbieter, ist der Vault-Schlüssel, mit dem der Standard
gesendet wird. Aufgeführt sind die API-Schlüssel, deren Zweck dieser Anbieter
ist und die die ganze Organisation sehen kann - die Plattform gibt diesen
Schlüssel für das Diktat jedes Mitglieds und jeden erbenden Bot aus, also wird
der private Schlüssel eines Mitglieds nicht angeboten und abgelehnt, wenn er
gesendet wird. Mit genau einem solchen Schlüssel wird er für Sie gewählt und in
jedem Fall mit Namen gespeichert; nichts wählt zur Laufzeit einen Schlüssel. Ein
Anbieter ohne Schlüssel ist als **kein Schlüssel für diesen Anbieter**
markiert, und die Auswahl verlinkt in den Vault, um einen hinzuzufügen. Kann der
Standard nicht laufen - das Modell wurde aus dem Katalog zurückgezogen, oder der
Schlüssel wurde gelöscht oder privat gemacht -, sagt die Karte das und bittet,
**einen Schlüssel zu wählen**, wo genau das fehlt.

Für jemanden, der auch `runs:view` hält, beginnt die Karte mit einer Zeile dazu,
was die Organisation in den letzten 30 Tagen transkribiert hat — „42 Min · 118
Aufnahmen (30 ohne Länge)“ — über Diktat, Sprachnachrichten der Channels und die
API. **Aufschlüsselung anzeigen** listet es nach Agent und nach Channel-Bot. Die
Minuten zählen nur Aufnahmen, deren Länge gemeldet wurde, also sagt die Zeile,
wie viele es nicht wurden; sie ist verborgen, solange nichts transkribiert
wurde. Die Zahlen kommen aus
[`GET /ml/calls/summary`](ml-services.md#what-is-recorded).

### Die Karte Stimme (Voice) eines Agents { #an-agents-voice-card }

Der Reiter **Bauen** (Build) eines Agents hat nach den Modelleinstellungen eine Karte
**Stimme (Voice)** mit zwei Reitern: **Sprachanrufe** und **Diktieren**.

**Diktieren** hält **Mit einem Anbieter transkribieren**. An, schickt das
Mikrofon im Chat die Aufnahme an einen Anbieter: **Eigener dieses Agents** (der
Standard) wählt ein Paar aus dem Katalog und den Schlüssel, mit dem es gesendet
wird - einen API-Schlüssel für diesen Anbieter, den Sie sehen dürfen, weil das
Veröffentlichen ihn allen leiht, die den Agent ausführen dürfen -, und bis Sie
einen wählen, wird der Standard der Organisation verwendet und genannt. **Der
Organisation** behält Anbieter, Modell und Schlüssel der Organisation. Aus, oder
ohne Schlüssel, mit dem gesendet werden kann, transkribiert stattdessen der
Browser, was nichts kostet.

Die Sprache wird eigens gewählt: die der Organisation erben oder eine festlegen

- so kann ein polnischer Agent Anbieter und Schlüssel der Organisation behalten.
  Die Karte ist Teil der Spec, wird mit dem Entwurf gespeichert und ist live,
  sobald der Agent veröffentlicht ist, und sie gilt für das
  [Diktieren](#dictation) an diesen Agent und für Sprachnachrichten, die seine
  Channel-Bots erben. [Die Reihenfolge](ml-services.md#which-engine-a-recording-reaches)
  hat den Rest.

### Sprachanrufe { #voice-calls }

Ein [Sprachanruf](voice.md) ist ein gesprochenes Gespräch mit einem
veröffentlichten Agent: Sie sprechen, er antwortet laut, und Sie können ihn
unterbrechen. Anrufe werden im Agent eingeschaltet; die Organisation hat keine
Anrufeinstellungen.

- **Die Karte Stimme (Voice) des Agents**, auf ihrem Reiter **Sprachanrufe**:
  Anbieter und Modell des Anrufs (für Azure der Deployment-Name und sein
  Basismodell), der Schlüssel, die Stimme mit einer **Abspielen**-Taste, um sie
  zu hören, die gesprochene Sprache (oder **Dem Anrufer folgen**), der
  **Längste Anruf** (10 Minuten, wenn nicht gesetzt, höchstens 50) und
  **Anweisungen für Anrufe**. Die Karte listet, was der Agent in Anrufen
  [an sein Textmodell übergibt](voice.md#handing-work-off), sagt, dass
  Guardrails gesprochene Wörter nicht filtern können, bevor sie zu hören sind,
  und dass Anrufe als Text ohne gespeicherten Ton festgehalten werden. Sie gilt,
  sobald der Agent veröffentlicht ist.
- **Der Schalter Sprachanrufe eines Embeds**, in den Formularen für Widget und
  Hosted Page - siehe [Channels](channels.md#voice-calls-on-a-widget-or-a-hosted-page).

Bevor sie einen Anruf anbietet, fragt die Konsole, ob dieser Agent einen
annehmen kann (`GET /agents/{id}/voice`), damit niemand das Mikrofon freigibt,
nur um abgelehnt zu werden. Die Antwort nennt, was fehlt: keine Stimme am Agent
eingerichtet, das Modell nicht mehr angeboten, oder kein Schlüssel.

Die **Anruftaste** steht im Eingabefeld des Chats an der Stelle von Senden,
solange das Feld leer ist - ist etwas getippt, kommt Senden zurück -, bei jedem
Agent. Kann dieser Agent keinen Anruf annehmen, ist sie durchgestrichen, und
Hovern, Fokussieren oder Drücken sagt, warum. Wer den Agent bearbeiten darf,
bekommt **Im Agent Builder öffnen**, was seine Karte Stimme (Voice) auf dem
Reiter Anrufe öffnet; allen anderen wird gesagt, jemanden zu fragen, der das
darf.

Während eines Anrufs steht eine **Leiste** in der Breite des Eingabefelds darüber,
und das Eingabefeld bleibt, wie es war, Entwurf und Anhänge eingeschlossen. Die
Leiste zeigt Gesicht und Namen des Agents, was der Anruf gerade tut, seine Zeit,
eine Wellenform beider Stimmen, Push-to-Talk, **Stummschalten** und **Beenden**.
Auf dem Telefon fehlt die Wellenform, und ein Tippen auf das Gesicht öffnet eine
größere Ansicht mit den gesprochenen Worten.

Nur Anruf beenden beendet einen Anruf; eine andere Unterhaltung oder
einen neuen Chat zu öffnen, legt ihn auf. Gesprochen wird standardmäßig
freihändig; **Push-to-Talk** (die Taste oder die Leertaste halten) ist eine Wahl,
die Ihr Browser sich merkt. Bei reduzierter Bewegung ersetzt eine gestufte
Pegelanzeige die Wellenform.

Ein Anruf durchläuft Zustände, die die Leiste benennt: Verbinden, Zuhören, Sie
sprechen, Denken, der Agent spricht, unterbrochen, arbeitet an einem Tool,
wartet auf Ihre Freigabe, eine Freigabe, die Sie nicht erteilen können, fast
keine Zeit mehr und beendet - von Ihnen, durch ein Limit, eine abgebrochene
Verbindung oder einen Fehler.

Der Anruf findet in der Unterhaltung statt: Jeder Turn wird als die Nachricht
gezeichnet, die er wird, und wächst Wort für Wort, während er gesprochen wird,
ein Screenreader hört jede Zeile, sobald sie endgültig ist, und die gespeicherte
Nachricht tritt an ihre Stelle, ohne dass sich etwas bewegt, sodass der Anruf
danach in Ihrem Verlauf steht und Sie weitertippen können. Während der Agent
nachdenkt oder ein Tool ausführt, sagt die Unterhaltung das dort, wo seine
Antwort erscheinen wird.

Während Sie sprechen, steht über Ihrer Nachricht **Du sprichst gerade**, und ihre
letzten Wörter sind grau: Die Spracherkennung kann sie noch ändern. Sie werden
dunkel, während Sie weitersprechen, und die ganze Nachricht steht fest, wenn Sie
fertig sind.

**Freigaben** werden im Anruf entschieden: Eine Karte in der Unterhaltung zeigt
das Tool, seine genauen Argumente und was Sie gesagt haben sollen, mit einem
60-Sekunden-Countdown. Nur ihre Tasten entscheiden; „ja" zu sagen, gibt nichts
frei. Ohne `approvals:decide` sagt die Karte, dass das Tool eine Freigabe
braucht, die Sie per Stimme nicht erteilen können, und bietet an, den Anruf zu
beenden und im Text weiterzumachen. **Fragen**, die der Agent stellt, erscheinen
als Fragekarte des Chats und werden auch vorgelesen: Tippen Sie eine Antwort an
oder sagen Sie sie einfach. Arbeit, die der Agent
[an sein Textmodell übergibt](voice.md#handing-work-off), zeigt jeden Schritt,
während er läuft, und die Schritte bleiben danach am Turn. **Limits** werden
gesprochen: Eine Minute vor dem Ende des längsten Anrufs werden Sie gewarnt, und
wenn die Zeit oder das Budget ausgeht, sagt der Agent einen Satz, und der Anruf
endet.

Ein **Streifen über dem Eingabefeld** zeigt auf das, was Sie braucht: die
Mikrofonabfrage, eine wartende Freigabe (mit **Karte zeigen**), die letzte
Minute, ein Limit, das den Anruf beendet, eine Wiederverbindung oder wie
Push-to-Talk funktioniert. Endet der Anruf, sagt eine Karte in der Unterhaltung,
wie lange er lief und wie viele Turns gespeichert wurden, oder welches Limit ihn
beendet hat, mit **Erneut anrufen**. Ein Anruf, der nie begann, sagt über dem
Eingabefeld, warum, mit **Erneut versuchen**.

In **Aktivität (Activity)** ist ein Anruf eine Zeile mit einem Mikrofon-Abzeichen,
und der Art-Filter (**Text** oder **Sprachanrufe**) grenzt auf Anrufe ein; ein
Anruf, der sich neu verbunden hat, ist weiterhin eine Zeile, mit Zeit und Kosten
aller Verbindungen summiert. Unter **Nach Version (By version)**, über der Liste der
Runs eines Agents, zählt jede seiner Verbindungen als Run. Die Dashboard-Karte **Sprachminuten (Voice
minutes)**, im Nutzungsband für jemanden mit `runs:view`, zeigt die
Anrufminuten und Anrufe des Zeitraums und die drei häufigsten Agents.

### Reaktionen und Nachrichtenaktionen { #reactions }

Jede Nachricht ist eine Sprechblase: die eines Agenten in einem hellen Ton seiner Avatarfarbe mit einer feinen Linie darin, die eines Teammitglieds auf Weiß und Ihre eigene in sanftem Grau, auf einem einfarbigen Hintergrund. Die Uhrzeit steht über der ersten Nachricht, bei jedem neuen Tag und nach einer Stunde ohne Nachrichten, statt unter jeder Nachricht.

Zeigen Sie auf eine Nachricht, um zu reagieren: Das Gesicht öffnet sechs Emoji (**+** bietet mehr). In derselben Leiste können Sie **Antworten** wählen oder **⋯** öffnen: kopieren, neu erzeugen, einen Skill daraus machen, abzweigen, die Anfrage nach Zeitplan ausführen oder einen Agenten daraus machen, die Antwort bewerten, sie zu einem Dataset hinzufügen oder sie melden. Unten in **⋯** stehen der Zeitpunkt der Nachricht und die Kosten der Antwort.

Markieren Sie Text in einer Nachricht und wählen Sie dann **Antworten** an der Markierung, um diesen Abschnitt zu zitieren statt den Anfang der Nachricht. Das Zitat über dem Nachrichtenfeld zeigt genau, was gesendet wird. Ein Abschnitt länger als 8.000 Zeichen wird dort gekürzt, und das Feld zeigt den gekürzten Text. Ohne Markierung zitiert **Antworten** weiter den Anfang der Nachricht. Der zitierte Abschnitt bleibt bei Ihrer Nachricht, damit er lesbar bleibt, wenn die Antwort neu erzeugt wird.

Nach einer fehlgeschlagenen Übergabe richtet **Erneut versuchen** die gespeicherte Frage mit ihren Anhängen an den Agenten, dessen Antwort fehlgeschlagen ist. Wählen Sie bei einem Modellfehler (HTTP 404) zuerst ein verfügbares Modell.

Auf dem Smartphone finden Sie unter der letzten Antwort Schaltflächen zum Kopieren, Reagieren und Antworten. Weitere Aktionen stehen unter **⋯**. Auf dem Desktop erscheint die Leiste am Ende langer Antworten erneut mit Uhrzeit und Kosten.

Reaktionen sind sozial. Sie stehen mit den Gesichtern der Reagierenden an der Nachricht, und jeder, der den Chat lesen darf, kann eine hinzufügen. Eine Reaktion zählt nie als Bewertung. Der Agent, der eine Antwort geschrieben hat, liest die Reaktionen darauf zu Beginn seines nächsten Zugs, als jedes Emoji, wie viele es gesetzt haben und wer, als Daten aus der Konsole abgesetzt, damit ein Name nie wie die eigenen Worte der Person gelesen wird. Bewertungen bleiben dort, wo Dashboards, Evals und Datasets sie lesen: Der Chat fragt **War das hilfreich?** unter der neuesten Antwort, solange der Zeiger darauf ruht, und **Diese Antwort bewerten** in **⋯** fragt unter jeder anderen.

### Ein Gespräch abzweigen { #forking }

Um einen anderen Ansatz zu probieren oder eine Nebenfrage dort zu klären, wo sie den Hauptfaden nicht überfrachtet, wählen Sie im Menü **⋯** einer Antwort des Agenten **In neue Unterhaltung abzweigen**. Sie erhalten ein neues, eigenes Gespräch im selben Projekt, mit allem bis einschließlich dieser Antwort. Die nächste Nachricht macht dort mit demselben Verlauf weiter; das Original bleibt unverändert.

Abzweigen kann nur, wem das Gespräch gehört: Wer es zum Ansehen oder Bearbeiten freigegeben bekommen hat, sieht die Aktion nicht. Eine Abzweigung kopiert die Nachrichten und die Tool-Aufrufe, nicht die Dateien der Anhänge, die Dateien, die der Agent in seinen Workspace geschrieben hat, die von Agenten erzeugten Bilder, die Kosten oder die Run-Datensätze. Der Agent kennt den Text eines Anhangs weiterhin, aber die Abzweigung zeigt keine Karte dafür; ein von einem Agenten erzeugtes Bild gehört dem Original und lädt nicht mehr, sobald das Original gelöscht ist. Solange ein Run in diesem Verlauf noch schreibt oder auf eine Freigabe oder eine Frage wartet, lässt sich das Gespräch nicht abzweigen.

Oben in einer Abzweigung steht **Abgezweigt aus** mit einem Link zum Original, und in Ihrer Liste der Unterhaltungen nennt ein Abzweigungszeichen vor dem Titel das Original. Beides sehen nur Sie: Geben Sie die Abzweigung frei, sieht die andere Person ein gewöhnliches Gespräch.

Eine Abzweigung ist auf 2.000 Nachrichten, 10.000 Werkzeugaufrufe und 20 MiB kopierten Text und strukturierte Daten begrenzt. Pro Mitglied und Organisation sind höchstens zehn Anfragen pro Minute erlaubt. Eine gerade aktualisierte Unterhaltung kann die Abzweigung kurzzeitig ablehnen; versuchen Sie es nach der Aktualisierung erneut. Zu große Verläufe müssen vor dem Kopieren gekürzt werden.

Gespeicherte Abzweigungen haben ein eigenes Kontingent von 100 MiB pro Mitglied innerhalb einer Organisation und 1 GiB für die gesamte Organisation. Jede Kopie reserviert ihre Nutzdaten sowie 4 KiB für die Unterhaltung und 1 KiB je Nachricht oder Werkzeugaufruf. PostgreSQL serialisiert die Zulassung, sodass parallele Anfragen das Kontingent nicht überschreiten. Erst das Löschen der Kopie gibt die Reservierung frei; Archivierung oder Löschen des Originals tun dies nicht. Zeichnungen mit gespeicherten Bilddateien lassen sich derzeit nicht abzweigen. Wählen Sie eine frühere Antwort; die Anfrage wird vor dem Erstellen einer beschädigten Kopie abgelehnt.

Ausgelagerter Text und Medien einer übernommenen Zusammenfassung werden in die Kopie eingebettet. Das Löschen des Originals entfernt diesen Kontext daher nicht. Die wiederhergestellten Inhalte zählen zum Limit von 20 MiB. Die Wiederherstellung ist auf 100 externe Verweise und zehn Sekunden begrenzt. Fehlende Inhalte oder überschrittene Grenzen führen zur Ablehnung ohne unvollständige Kopie.

Eine Unterhaltung mit einer gespeicherten Checkliste kann nur an ihrer neuesten Nachricht abgezweigt werden, wenn diese eine Antwort des Assistenten ist. Die Kopie behält diese Checkliste einschließlich Aufgaben-IDs und Abhängigkeiten. Frühere Checklistenstände werden nicht gespeichert; eine frühere Abzweigung wird daher abgelehnt, statt spätere Aufgaben in einen älteren Verlauf zu kopieren.

### Hintergrundthemen { #background-topics }

Aktiviere **Hintergrundthemen** bei einem veröffentlichten Agenten und bitte etwa: „Untersuche den Exportfehler in einem neuen Thema, während wir den Release planen“ oder „Lass den Finanzagenten diese Zahlen prüfen, während wir das Angebot besprechen“. Der Agent verwendet seine eigene festgelegte Version oder einen im Spec festgelegten veröffentlichten Delegaten. Starte aus einem eigenen Gespräch; das neue Thema gehört zum selben Projekt und enthält den Auftrag des Agenten und einen Rücklink, ohne das ursprüngliche Protokoll zu kopieren.

Unter **Hintergrundarbeit** in der Seitenleiste sehen Sie aktive und frühere Aufgaben. Öffne das eigene Thema, um die Arbeit zu prüfen oder eine gewöhnliche Freigabe bzw. Frage zu beantworten. **Stoppen** beendet weitere Arbeit, macht aber bereits erfolgte Dateiänderungen oder externe Aktionen nicht rückgängig. Im Dashboard gibt es auch ein Widget für Hintergrundarbeit. Pro Person sind vier aktive Aufgaben möglich; Aufgaben und ihre Ergebnisantworten können keine weiteren Hintergrundthemen starten.

Nach Abschluss antwortet der ursprüngliche Agent mit der aktuellen Gesprächshistorie. Er wartet laufende Antworten ab und fasst ohne Werkzeuge zusammen: Aufgabenausgaben erteilen keine neue Handlungserlaubnis. Gewähltes Hauptmodell und Denktiefe bleiben erhalten; lokale Inferenz bleibt lokal. Lokale Coding-Arbeit bleibt auf dem konkreten gekoppelten Computer und im freigegebenen Ordner. Budgets und Freigaben des Kindes gelten weiter. Das Schließen des Chats beendet die Aufgabe nicht. Ein Worker-Abbruch wird gemeldet; externe Aktionen werden nicht automatisch wiederholt. Freigaben setzen pausierte Aufgaben fort; verlorene Mitgliedschaft oder Projektberechtigung stoppt neue Arbeit und Ergebnisübermittlung.

Das ist ausdrückliche Delegation, getrennt von Gedächtnis, Überwachungen und Routinen. Vorhandene asynchrone Subagenten und Werkzeuge bleiben an einen Lauf gebunden; für Arbeit über dessen Antwort hinaus nutze **Hintergrundthemen**.

### Auf ein anderes Gespräch verweisen { #conversation-references }

Ein Agent mit **Frühere Gespräche** bietet im `@`-Menü die dreißig jüngsten zugänglichen Gespräche an. Wähle eines und stelle eine konkrete Frage dazu. Die Erwähnung benennt das Thema, kopiert aber kein Protokoll und wechselt den antwortenden Agenten nicht. Der Agent liest passende Ausschnitte mit dem bestehenden Gesprächswerkzeug und dessen Zugriffs- und Empfängerprüfung. Einschränkungen für Gruppenchats bleiben bestehen. Für ältere Themen füge Link oder ID ein und bitte den Agenten, sie zu lesen.

### Mehrere Agents in einem Chat { #several-agents }

Jeder Chat in der Konsole kann mehr als einen Agent haben. Tippen Sie `@` und wählen Sie einen Agent unter **In diesen Chat holen**: Dieser Agent beantwortet Ihre Nachricht und nimmt von da an am Chat teil. Nennen Sie ihn erneut oder einen anderen teilnehmenden Agent, um zu wählen, wer als Nächstes antwortet. Nennt eine Nachricht mehrere, antwortet der erste, und die anderen folgen in der Reihenfolge, in der Sie sie genannt haben.

Jeder Agent antwortet als er selbst, mit seinen eigenen Anweisungen, seinem Modell, seinen Werkzeugen, seinem Wissen und seinem Gedächtnis. Er liest den ganzen Verlauf: Ihre Nachrichten und die Antworten der anderen Agents, jede mit dem Agent gekennzeichnet, der sie gegeben hat. Ihre Werkzeugaufrufe sieht er nicht, und ihre Werkzeuge nutzt er nicht.

Ein Agent, der erkennt, dass eine Anfrage oder ein Teil davon zu einem anderen Agent im Chat gehört, kann ihm den Zug übergeben. Die Übergabe ist ein Werkzeugaufruf, `pass_turn`, im Transkript als Übergabe mit der Notiz des Agents gezeigt, und die Antwort des nächsten Agents erscheint als eigene Nachricht. Agents können den Zug pro Nachricht bis zu dreimal übergeben. Die Antworten der ausdrücklich genannten Agents zählen separat. Eine Antwort, die für eine Freigabe oder eine Frage anhält, beendet die Kette.

Einen Agent in den Chat zu holen erfordert die Berechtigung, ihn auszuführen. System-Agents können nicht hinzugeholt werden, und ein Testlauf im Builder hat nur den getesteten Entwurf. Jede Antwort ist ein eigener Run ihres Agents und wird diesem Agent gemessen und budgetiert. Slack, Telegram und die anderen Kanäle behalten einen Agent pro Unterhaltung.

Die Organisation begrenzt, wie viele Agents an einem Chat teilnehmen können: **Agenten in einem Chat** im Tab **Budget und Freigaben** der Organisation, für jemanden mit `org:settings`, von 1 bis 20, standardmäßig 6. Ein Agent zählt, sobald er im Chat geantwortet hat. Ist ein Chat an der Grenze, wird ein neu genannter Agent abgelehnt, mit dem Vorschlag, einen neuen Chat zu beginnen.

### Eine Person aus dem Team erwähnen { #mention-people }

Tippen Sie `@` und wählen Sie eine Person aus Ihrer Organisation, um die Nachricht an sie zu richten. Die Erwähnung ist eine Notiz für diese Person. Der Agent erfährt nichts davon, und es antwortet derselbe Agent wie zuvor.

Jede erwähnte Person, die den Chat öffnen kann, erhält eine **Erwähnungen** (Mentions)-Benachrichtigung. Sie öffnet den Chat an Ihrer Nachricht. Unter **Settings → Notifications** schalten Sie sie aus oder ändern den Kanal.

Bevor eine Nachricht hinausgeht, prüft die Konsole, wer den Chat öffnen kann. Kann es jemand nicht, fragt sie zuerst:

- **Teilen und senden** (Share and send) teilt den Chat als **Ansehen** (View) oder **Bearbeiten** (Edit) und sendet dann die Nachricht. Die Person erhält eine Benachrichtigung, für die Erwähnung.
- **Ohne Teilen senden** (Send without sharing) sendet die Nachricht. Die Person wird darin genannt und erhält keine Benachrichtigung.
- **Weiter bearbeiten** (Keep editing) behält die Nachricht im Eingabefeld.

Nur der Eigentümer kann einen Chat teilen. Ein Projekt-Chat wird über sein Projekt geteilt, daher können Personen außerhalb des Projekts nur genannt werden. Schlägt das Teilen nach dem Senden fehl, nennt eine Warnung die Personen, die nicht benachrichtigt wurden.

### Wer erreichbar ist { #presence }

Wenn Sie Zugriff auf das Verzeichnis haben, öffnen Sie **Räume**: **Direktnachrichten** unter der Liste zeigt alle Personen der Organisation, mit einem Punkt am Gesicht derer, die erreichbar sind.

Das Gesicht einer Person trägt einen Punkt, der zeigt, ob sie gerade erreichbar ist. Grün heißt **Verfügbar**: Die Konsole ist geöffnet. Ein dunkler Punkt heißt **Fokus**, ein hohler grauer Ring **Abwesend**; beide setzt die Person selbst mit einer Endzeit, und sie bleiben bis dahin bestehen, auch wenn die Person offline ist. Kein Punkt heißt **Offline**: Seit fünf Minuten war ihre Konsole nicht zu sehen. Ein Screenreader liest den Zustand, seine Endzeit und die Textzeile der Person vor.

Der Punkt erscheint an den Gesichtern oben in einem geteilten Chat, am Gesicht des Autors einer Nachricht, im `@`-Menü, an den Chats eines Projekts, an einem Tabellendatensatz, den eine Person geschrieben hat, am Gesicht auf der Karte einer Person und an Ihrem eigenen Gesicht unten in der Seitenleiste. Im `@`-Menü stehen verfügbare Personen zuerst. Eine Ankunft oder eine Statusänderung zeigt sich sofort, das Offline-Gehen innerhalb einer Minute. Agents behalten den Punkt, der unter [Ihre Agents in der Seitenleiste](#agents-sidebar) beschrieben ist.

Das Dashboard-Widget **Wer erreichbar ist**, für Mitglieder, die die Mitglieder der Organisation sehen dürfen, zählt, wer jetzt verfügbar ist, teilt alle anderen in Besprechung, Fokus, Abwesend und offline auf und zeigt die Gesichter der Verfügbaren. Sie selbst werden nicht mitgezählt.

Ihren eigenen Status setzen Sie unter **Status** im Kontomenü unten in der Seitenleiste. **Fokus für eine Stunde** und **Abwesend bis morgen** neun Uhr früh brauchen einen Klick, nach Ihrer eigenen Uhr. **Eigener…** öffnet einen Dialog für Fokus oder Abwesend, eine Endzeit in Ihrer Zeitzone und eine Textzeile wie „Ab 15 Uhr zurück“.

Fokus dauert höchstens 24 Stunden, Abwesend höchstens 30 Tage. Solange Ihr Fokus läuft, kommt eine Push-Benachrichtigung, dass Sie jemand erwähnt hat, weiterhin an, aber ohne Ton und Vibration; andere Push-Benachrichtigungen bleiben unverändert. **Status entfernen** beendet einen Status vorzeitig. Ein Status gilt für die Organisation, die Sie geöffnet haben, und der Menüeintrag zeigt den, den andere gerade sehen.

Die Freigabe ist standardmäßig aus. Aktivieren Sie unter **Status** die Option **Besprechungen aus meinem Kalender zeigen**. Die Einstellung gilt für alle Ihre Organisationen. Belegtzeiten sieht jeweils nur die Organisation, in der Sie den Kalender verbunden haben.

Ein bernsteinfarbener Punkt heißt **In einer Besprechung**: Der Google- oder Microsoft-Kalender, den Sie als eigenes Konto unter **Integrationen** ([Integrationen](integrations.md)) verbunden haben, sagt, dass Sie beschäftigt sind, und andere sehen, bis wann. Titel, Ort und Eingeladene der Besprechung sehen sie nie. Die Konsole fragt diesen Kalender etwa alle fünf Minuten, sodass eine Besprechung spätestens fünf Minuten nach Beginn erscheint. Ein selbst gesetzter Status geht einer Besprechung vor, und eine Besprechung geht Verfügbar vor.

Ein Klick auf das Gesicht einer Person öffnet ihre Karte: Name, ob sie erreichbar ist, ihre Rolle in der Organisation, ihre Position, die Uhrzeit dort, wo sie ist, und bis zu fünf Projekte, an denen Sie beide arbeiten, mit der Zahl der übrigen. Ein Projekt steht nur dort, wenn Sie es selbst öffnen können.

Die Karte öffnet sich an den Gesichtern oben in einem geteilten Chat, am Gesicht des Autors einer Nachricht und an einem Tabellendatensatz, den eine Person geschrieben hat, für Mitglieder, die die Mitglieder der Organisation sehen dürfen. Position und Zeitzone sind die, die jede Person unter *What your agents know about you* in **Einstellungen → Profil** pflegt.

Eine Tabelle und ein geöffneter Datensatz zeigen in einer Zeile über den Datensätzen die Gesichter der Kollegen, die sie geöffnet haben; ein als eigene Seite geöffneter Datensatz zeigt sie unter seinem Titel. Wer im Raster eine Zelle bearbeitet, wird zuerst genannt, mit der Spalte, zum Beispiel *Anna bearbeitet die Zelle Due at*. Das sehen nur Mitglieder, die die Tabelle öffnen dürfen; ein API-Schlüssel erscheint weder dort noch sieht er, wer da ist. Eine Person verschwindet, wenn sie die Tabelle verlässt, oder etwa 45 Sekunden, nachdem ihre Konsole nicht mehr meldet, dass sie noch dort ist.

Pro Person oder API-Schlüssel sind bis zu acht Verbindungen für Live-Aktualisierungen möglich. Wenn ein neunter Tab keine Aktualisierungen empfängt, schließen Sie einen anderen Tab und laden Sie den neunten neu. Alle Ihre Tabs zusammen können alle zehn Sekunden acht Positionsänderungen in Tabellen melden. Nach schnellen Wechseln aktualisiert das nächste Anwesenheitssignal Ihre Position.

### Status und das Chat-Board { #chat-board }

Ein Chat kann einen Status tragen: **Zu erledigen**, **In Arbeit** oder **Erledigt**. Sie setzen ihn über **Status** im Menü des Chats in der Liste oder in den Aktionen des geöffneten Gesprächs. Der Status gehört zum Chat, nicht zu Ihnen: Alle, die ihn öffnen können, sehen denselben. Ändern können ihn der Eigentümer und Personen, mit denen der Chat zum Bearbeiten geteilt wurde; wer ihn nur ansehen darf, sieht den Status, kann ihn aber nicht ändern. **Kein Status** entfernt ihn.

Ein Statuszeichen steht vor dem Titel des Chats in der Liste. Erledigte Chats verlassen ihre Datumsgruppen und landen in einer eingeklappten Gruppe **Erledigt** am Ende der Liste, sodass abgeschlossene Arbeit auffindbar bleibt, ohne das Offene zu verdrängen. Ungelesene, favorisierte und Projekt-Chats behalten ihre eigenen Gruppen. Die flache Liste hat keine Gruppen, dort bleibt ein erledigter Chat an seinem Platz. Um nur einen Status zu sehen, wählen Sie ihn unter **Status** in **Filtern und sortieren**; **Kein Status** listet die Chats, denen niemand einen gegeben hat. Die Gruppe **Mit Ihnen geteilt** ist ausgeblendet, solange ein Statusfilter aktiv ist.

Die Board-Schaltfläche oben in der Liste öffnet das **Chat-Board** (Chat board): Ihre eigenen und die mit Ihnen geteilten Chats in einer Spalte je Status, von **Ohne Status** bis **Erledigt**. In jeder Spalte stehen die Chats zuerst, die jemanden brauchen, und ihre Karte sagt es. **Wartet auf Sie** heißt, dass ein Agent um eine Freigabe oder Antwort bittet; die Karte zeigt die Bitte und eine Schaltfläche, die sie öffnet. Es folgen **Agent arbeitet** und **Zu lesen** für fertige Antworten, die Sie noch nicht geöffnet haben.

Den Status ändern Sie, indem Sie eine Karte in eine andere Spalte ziehen, oder im Menü der Karte unter **Verschieben nach**. Auf dem Telefon ziehen Sie die Karte am Griff links. Ein nur zum Ansehen geteilter Chat lässt sich öffnen, aber nicht verschieben. Das Board liest die 100 neuesten Chats je Status und nennt die Gesamtzahl; archivierte Chats fehlen.

### Räume { #rooms }

Räume sind standardmäßig aktiviert. Eigentümer und Administratoren können **Räume** in den Governance-Einstellungen der Organisation deaktivieren. Das sperrt den Zugriff auf alle Räume einschließlich **Global** und Direktnachrichten und blendet sie in der Konsole und in der Suche aus. Nach dem erneuten Aktivieren sind dieselben Räume, der Nachrichtenverlauf und der Lesestatus wieder verfügbar. Die üblichen Aufbewahrungs- und Mitgliedschaftsregeln gelten weiterhin.

Ein Raum ist ein Gespräch, das Personen über ihre Mitgliedschaft teilen. **Räume** hat einen eigenen Platz in der Navigation, unter `/room`, getrennt von Ihren Chats mit Agents unter `/chat`. Die Liste zeigt die Räume, in denen Sie sind. Ein Schloss kennzeichnet einen privaten Raum. Ein Link, der einen Raum im Chat öffnete, funktioniert weiterhin und führt zum Raum.

Eine Suche findet einen Raum oder eine Person nach Namen. **Filtern und sortieren** neben der Überschrift zeigt nur offene oder private Räume und ordnet sie nach Name, ungelesenen Nachrichten oder Erwähnungen. Die Auswahl wird für Ihr Konto in diesem Browser gespeichert, getrennt von der Chatliste. Auf dem Smartphone füllt die Liste den Bildschirm, und der Pfeil im geöffneten Raum führt zu ihr zurück.

- **Neuer Raum**, hinter dem Plus neben der Überschrift, eröffnet einen. Geben Sie ihm einen Namen und wählen Sie, wer ihn finden kann; eine Beschreibung steht unter **Erweiterte Optionen**. **Offene** Räume werden allen in der Organisation angezeigt, die ihnen beitreten können; in **privaten** Räumen sind nur die Personen, die Sie hinzufügen. Sie sind sein Eigentümer. Alle integrierten Rollen außer Viewer können Räume eröffnen. Eigene Rollen benötigen die Berechtigung `rooms:create`.
- **Räume durchsuchen**, hinter demselben Plus, listet die offenen Räume, in denen Sie nicht sind, mit ihrem Zweck und der Zahl ihrer Mitglieder. **Beitreten** nimmt Sie in den Raum auf und öffnet ihn. Mit den Pfeilen unter der Liste sehen Sie die nächsten zehn Räume. Die Liste enthält immer alle Räume, denen Sie angehören. Der Eintrag ist deaktiviert, wenn es keinen Raum zum Beitreten gibt.
- Das Menü eines Raums in der Liste hat **Mitglieder**: alle darin, und **Raum verlassen**. Sein Eigentümer fügt dort auch Personen hinzu und entfernt sie und ändert unter **Einstellungen** Namen, Beschreibung und Sichtbarkeit oder archiviert ihn.
- **Benachrichtigungen stummschalten**, die Glocke neben dem Namen eines Raums und auf dem Telefon in seinem Menü, hält seine Nachrichten von deinem Smartphone und Browser fern. Der Raum zeigt weiter, wie viele du nicht gelesen hast, ohne sie zur Zahl neben **Räume** zu addieren, und über eine Nachricht, die dich nennt, erfährst du trotzdem. Der Raum **Global** ist anfangs für alle stummgeschaltet. Siehe [Push](mobile.md#push).

**Global** ist der Raum der ganzen Organisation, mit einem Globus gekennzeichnet und immer oben in der Liste. Es gibt ihn vom ersten Tag der Organisation an, und alle sind darin: Wer der Organisation beitritt, kommt in den Raum, und wer sie verlässt, verlässt auch ihn. Eine persönliche Organisation erhält ihn mit ihrem zweiten Mitglied. Niemand kann ihn von sich aus verlassen oder daraus entfernt werden, und er lässt sich weder privat machen noch archivieren. Seine Eigentümer, anfangs die Eigentümer der Organisation, können Namen und Beschreibung ändern. Mitgliedschaft und Eigentümerschaft in Global folgen auch bei deaktivierten Räumen der Organisation. Hinweise auf Beitritte und Austritte bleiben in dieser Zeit aus.

Ein Raum meldet in einer unauffälligen Zeile zwischen den Nachrichten, wer beigetreten ist und wer ihn verlassen hat; mehrere Personen, die zusammen kommen, teilen sich eine Zeile. Diese Zeilen zählen nicht als ungelesen, und im Raum gefragte Agenten sehen sie nicht.

Offene Räume haben innerhalb der Organisation eindeutige Namen. Private Räume können wie andere Räume heißen. Wenn Sie einen privaten Raum öffnen, wählen Sie einen Namen, den noch kein offener Raum verwendet.

Einen Raum lesen nur die Personen darin, unabhängig von ihrer Rolle; ein Administrator, der nicht in einem privaten Raum ist, sieht ihn also nicht. Verlässt der Eigentümer den Raum, wird die Person Eigentümer, die nach ihm als Erste beigetreten ist; verlässt ihn die letzte Person, wird er archiviert. Wer die Organisation verlässt oder sein Konto löscht, verlässt auch ihre Räume.

Verlässt das letzte Mitglied den Raum, wird das Archiv privat und der Name wieder frei. Außenstehende sehen im Laufprotokoll nur Betriebsdaten wie Dauer und Verbrauch. Nur aktuelle Raummitglieder können die Vorschau der Frage sehen, das Gespräch lesen und Dateien aus dem Lauf öffnen. Fehlt nach dem erneuten Verbinden die Zustellbestätigung, prüfen Sie vor dem erneuten Senden den Raum. Die Nachricht behält dabei ihre ursprüngliche ID.

Ein geöffneter Raum hat eine Kopfzeile mit seinem Namen, seinem Zweck und der Zahl der Personen und Agenten darin; Agenten sind die, die dort geantwortet haben. Die Gesichter öffnen **Mitglieder**. Um einen Agenten zu fragen, nennen Sie ihn mit `@` im Nachrichtenfeld.

In Räumen und Threads stehen alle Nachrichten links, auch Ihre eigenen. Schreibt eine Person am selben Tag mehrmals hintereinander mit höchstens fünf Minuten Abstand, erscheinen ihr Name und ihr Bild nur einmal. Sie können weiterhin auf jede Nachricht einzeln reagieren oder sie löschen. Neben dem Namen eines Agenten steht **Agent**. Ein Punkt an einem Gesicht, in der Kopfzeile und neben den Nachrichten, zeigt jemanden, der den Raum gerade geöffnet hat. Über dem Nachrichtenfeld sagt eine Zeile, wer gerade schreibt und welcher Agent antwortet.

Die Personen in einem Raum schreiben sich darin gegenseitig. Eine Nachricht erreicht alle Mitglieder sofort, und ein Agent antwortet nur, wenn jemand ihn nennt. Wer ein Mitglied mit `@` nennt, benachrichtigt es über [den Posteingang](#the-bell). Eine genannte Person außerhalb des Raums wird nur genannt: Sie wird nicht benachrichtigt, und der Raum wird nicht mit ihr geteilt. Gehört der Raum Ihnen, bietet eine Zeile über dem Eingabefeld an, sie hinzuzufügen.

Wer einen Agenten mit `@` nennt, stellt ihm eine Frage. Wählen Sie einen Agenten, den Sie mit einem Modell der Organisation ausführen dürfen. Agenten, die einen persönlichen Modellschlüssel benötigen, sind im Raum nicht verfügbar. Alle im Raum sehen die Antwort, während sie entsteht. Der Agent läuft als Sie und zählt zu Ihren Budgets. Er merkt sich den Raum statt Ihrer Person: Ihr eigenes Gedächtnis, Ihre persönlichen Konten und Ihr angemeldeter Browser werden nicht verwendet.

Jeder MCP-Aufruf erfordert eine eigene Freigabe, auch beim Lesen. Dasselbe gilt für jeden Zugriff auf ein von der Organisation verbundenes Konto (etwa Gmail oder Slack), auf einen Messenger-Bot und im Terminal mit eingebundenen Ordnern. Das gilt auch jedes Mal, wenn der Agent oder ein Unteragent eine angebundene Sammlung durchsucht oder ein Bild aus einem Dokument öffnet. Eine pauschale Freigabe reicht dafür nicht aus. Prüfen Sie vor der Freigabe, was der Agent lesen möchte, denn der ganze Raum sieht seine Antwort. Der Arbeitsbereich besteht nur für eine Antwort.

In Räumen können der Agent und seine Unteragenten zugewiesene Kontextdateien nur bei Bedarf nutzen. Auch Dateien mit der Einstellung `inject` bleiben aus der ersten Anfrage ausgeschlossen. Ein freigabeberechtigtes Raummitglied muss die Liste der Namen und Beschreibungen sowie jeden Dateizugriff einzeln genehmigen. Ist das Lesewerkzeug des Agenten deaktiviert, sind diese Dateien im Raum nicht verfügbar.

Wartet ein in einem Raum gefragter Agent auf eine [Freigabe](governance.md#approvals), erscheint der Aufruf, den er ausführen will, für alle im Raum unter seiner Nachricht. Nur die Person, die den Agenten gefragt hat, kann den Aufruf eines Plattformwerkzeugs freigeben. Für andere MCP-Aufrufe und Lesezugriffe auf Sammlungen ist ein Mitglied des Raums mit Freigaberecht erforderlich. Alle anderen sehen den Aufruf und auf wen er wartet, ohne Schaltflächen. Sobald jemand antwortet, sehen alle im Raum sofort, ob er freigegeben oder abgelehnt wurde und von wem, und der Agent antwortet dort weiter, wo er gefragt wurde: im Raum oder in seinem Thread.

Nur aktuelle Raummitglieder sehen den Aufruf und können darüber entscheiden. Das gilt auch für die Freigabeliste und ihren CSV-Export. Wer Freigaben erteilen darf, dem Raum aber nicht angehört, kann den Aufruf nicht freigeben.

Bei Aufrufen im Raum ist der Verteiler des Agenten auf aktuelle Mitglieder beschränkt. Wer den eigenen Plattformaufruf freigeben muss, erhält ebenfalls eine Nachricht, solange die Mitgliedschaft besteht. Nach dem Austritt verschwindet die Benachrichtigung und ausstehende E-Mails entfallen.

Nur aktuelle Raummitglieder können das Ergebnis eines Runs im Raum einsehen oder ändern, einschließlich Bewertung und Notizen.

Auch wer den Browser oder Desktop eines Runs im Raum ansehen oder steuern will, muss noch Mitglied sein. Das gilt auch für die Person, die den Run gestartet hat. Der Server prüft die Mitgliedschaft beim Verbinden, vor jedem Befehl und beim Zuschauen alle 30 Sekunden. API-Schlüssel der Organisation können diese Ansicht nicht öffnen. Nach dem Austritt aus einem Raum verschwinden dessen Runs aus der Agentenaktivität.

Wenn ein Agent in einem Raum arbeitet oder Inhalte daraus verwendet, enthalten die Logfire-Traces keine Nachrichten, Antworten, Werkzeugargumente oder Werkzeugergebnisse. Das gilt auch für delegierte Aufgaben, selbst wenn ein Agent sonst alle Inhalte aufzeichnet. Laufzeit und Tokenanzahl bleiben sichtbar.

In der mobilen App kannst du anderen Personen ohne Einwilligung in die KI-Verarbeitung schreiben. Die App fragt nach deiner Einwilligung, wenn du einen Agenten erwähnst oder in seinem Thread antwortest. Dein Entwurf bleibt im Eingabefeld.

Für Live-Aktualisierungen stehen jeder Person acht Verbindungen über alle Tabs und API-Schlüssel hinweg zur Verfügung. Pro Organisation sind es 256. Wenn du das Limit erreichst, schließe einen ungenutzten Tab und verbinde dich erneut.

Für den Chat gelten dieselben Verbindungslimits mit eigenem Zähler. Wenn zu viele Nachrichten gleichzeitig eintreffen, warte einige Sekunden und wähle **Erneut senden**. Wenn deine Organisation das [Speicherlimit](configuration.md#rate-limiting) erreicht, wende dich an die Administration.

Scheitert die Zustellung oder fehlt die Bestätigung, warten weitere Nachrichten, bis du die erste erneut sendest, sie aus der Warteschlange entfernst oder die Bestätigung eintrifft. Während ein Agent auf eine Antwort wartet, könnt ihr weiter miteinander schreiben.

Auf dem Telefon zeigt die obere Leiste den Raumnamen. Im Menü können Sie einen Agenten hinzufügen, die Mitglieder anzeigen und als Eigentümer die Einstellungen ändern. Bei einer Antwort auf eine ältere Nachricht sehen Sie einen Link zum Thread. Öffnen Sie ihn, um frühere Nachrichten zu laden.

**Antworten** an einer Nachricht im Raum öffnet ihren Thread neben dem Raum, und Sie können im Raum weiterschreiben, während der Thread offen ist. Die Nachricht zeigt, wie viele Antworten darunter stehen, wer sie geschrieben hat und wann die letzte kam. Eine Antwort auf eine Antwort bleibt im selben Thread. Ein Agent antwortet unter der Nachricht, die ihn gefragt hat, und der Thread öffnet sich für die fragende Person. Wartet der Agent auf eine Entscheidung, steht das im Raum unter der Frage. In einem Thread unter einer Frage an einen Agenten oder unter seiner Nachricht fragt jede Antwort diesen Agenten erneut, ohne dass Sie ihn nennen müssen. In jedem anderen Thread, den eine Person begonnen hat, schreiben die Menschen einander und nennen einen Agenten mit `@`, um ihn zu fragen. **Antworten** an einer Nachricht im Thread zitiert sie, damit klar ist, worauf Sie antworten. Ein Agent, der in einem Raum antwortet, beginnt mit dem Thread, in dem er gefragt wurde, und den Nachrichten davor. Alles Weitere kann er selbst öffnen: die ganze Unterhaltung, jeden Thread und jede Datei, Seite für Seite. Ziehen Sie am Rand eines Threads, um ihn zu verbreitern. Was der Raum festhält, öffnet sich an derselben Stelle: Der Thread wartet darunter mit der angefangenen Antwort, und die erste Schaltfläche bei den Tabs des Bereichs führt zu ihm zurück.

Über **+**, per Drag-and-drop oder durch Einfügen hängen Sie bis zu 20 Fotos, Aufnahmen oder Dokumente an. Sie können auch Dateien ohne Text senden. Ein im Raum gefragter Agent kann jede dort geteilte Datei öffnen, auch frühere, soweit sein Modell oder seine Arbeitsumgebung sie unterstützt. Der Raum sieht die Antwort. Die Anweisungen enthalten weder Ihr Profil und Ihre Arbeitszeiten noch Ihre E-Mail-Adresse und Gruppen.

Wähle ein Foto in einem Chat oder Raum aus, um es im ganzen Fenster zu sehen. Wähle es noch einmal aus, um es zu vergrößern, wechsle mit den Pfeiltasten zwischen den Fotos und schließe die Ansicht mit Escape. Dort kannst du das Foto auch herunterladen.

Das Smiley im Eingabefeld fügt Emojis ein. Sie können auch ein Gesicht wie `:)` oder `<3` tippen, das sofort zum Emoji wird; die Rücktaste direkt danach stellt das Getippte wieder her. Über die Nachrichtenaktionen können Sie reagieren oder antworten. Wer in einem Thread schreibt, ist dort zu sehen. Die Linkkarte zeigt die Adresse lokal an. Öffnen Sie die Vorschau, um Titel und Beschreibung einer öffentlichen HTTPS-Seite abzurufen. Der Server überspringt Adressen mit Anmeldedaten oder Abfrageparametern. Mit **×** blenden Sie die Karte für diesen Besuch aus.

Sie können eine Nachricht für sich auf allen Geräten ausblenden. Wenn Sie eine eigene Nachricht für alle löschen, entfernt die Anwendung Inhalt und Dateien aus dem Raum. Antworten bleiben im Thread. Rauminhaber können auch Nachrichten anderer moderieren. Bereits heruntergeladene oder an ein Modell gesendete Kopien lassen sich nicht zurückrufen.

Die Zeile eines Raums in der Liste zählt die Nachrichten, die Sie seit dem letzten Öffnen nicht gelesen haben, mit einem `@`, wenn eine davon Sie nennt; das Öffnen des Raums liest sie. Ein Telefon mit einer Zahl sagt, wie viele Personen dort gerade sprechen. Die Karte **Räume** auf dem Dashboard zeigt die Räume, in denen Sie sind, oben die, in denen Sie erwähnt werden, und die mit den meisten ungelesenen Nachrichten.

**Chat** und **Räume** in der Navigation tragen einen blinkenden Punkt, solange etwas ungelesen ist: Chats mit einer Antwort, die du nicht geöffnet hast, und Nachrichten in deinen Räumen und Direktnachrichten. Der Punkt bei den Räumen wird violett, wenn eine der Nachrichten dich nennt. Zeige auf einen Punkt, um die Anzahl zu sehen.

Ein Raum, in den Sie zurückkehren, öffnet sich dort, wo Sie aufgehört haben: Eine Linie **Neu** steht über der ersten ungelesenen Nachricht. Eine Nachricht, die Sie nennt, hebt sich im Raum durch einen farbigen Hintergrund ab. Kleine Gesichter unter einer Nachricht zeigen, wer den Raum bis dorthin gelesen hat; wählen Sie sie oder **Wer hat es gelesen** in den Nachrichtenaktionen, um zu sehen, wer sie gelesen hat und wer noch nicht. Eine Nachricht, die eintrifft, während die Konsole in einem verdeckten Tab liegt, gilt erst als gelesen, wenn Sie dorthin zurückkehren.

### Was ein Raum festhält { #room-keeps }

Zu den Aktionen einer Nachricht gehört, was der Raum nicht verlieren soll. **Im Raum anheften** hält eine Nachricht mit ihren Dateien und Links griffbereit. **Als Entscheidung festhalten** fragt nach einem Satz, was vereinbart wurde, und vermerkt, wer es wann festgehalten hat. **Aufgabe erstellen** gibt die Nachricht einer Person im Raum oder einem Agenten, und die Nachricht zeigt, wer sie hat und wie weit sie ist. Eine Aufgabe oder Entscheidung braucht vorher keine Nachricht: **Neue Aufgabe** und **Neue Entscheidung** im Bereich senden den Text als Nachricht und halten ihn fest.

All das steht im Bereich neben den Nachrichten. Dort stehen Aufgaben, Entscheidungen, Angeheftetes, Geplantes und die Dateien des Raums untereinander. Die Schaltfläche am Ende der Kopfzeile öffnet und schließt ihn und zählt, was festgehalten ist; auf dem Smartphone öffnest du ihn über das Menü des Raums oder die Zeile unter seinem Namen. Jeder Eintrag führt zu seiner Nachricht zurück, und jede Datei zeigt, wer sie wann geteilt hat.

Eine Aufgabe für einen Agenten beginnt sofort, mit deinem Zugriff und Budget. Das Ergebnis prüfst du. Der Raum sieht den Status, nicht das Ergebnis, bis du es teilst. Die Aufgaben des Raums sind auch ein Board in den [Tabellen](virtual-tables.md), das nur die Mitglieder des Raums sehen.

**Aufgaben** zeigt sie nach Status untereinander. Ziehe eine Aufgabe zu einem anderen Status oder ändere ihren Status im Menü. Sobald der Raum eine Aufgabe hat, führt **Aufgabentafel öffnen** zur Tabelle und legt sie an, falls es noch keine gibt. Dafür brauchst du die Berechtigung, Tabellen zu erstellen. Alle im Raum können anheften, Entscheidungen festhalten und den Status einer Aufgabe ändern.

- **Umfrage starten**, hinter **+** im Nachrichtenfeld, lässt den Raum abstimmen. Gib bis zu zehn Antworten an und ob mehrere gewählt werden dürfen. Alle sehen, wer was gewählt hat, und können ihre Stimme ändern, bis die Umfrage endet. Wer sie gestartet hat oder den Raum besitzt, beendet sie. Ein im Raum gefragter Agent kann eine Umfrage unter seine Antwort setzen. Eine Stimme genehmigt nie eine Aktion.
- **Später senden** erscheint dort, sobald du etwas geschrieben hast. Die Nachricht geht zur gewählten Zeit in deinem Namen hinaus. Nur du siehst, dass sie wartet, und kannst sie bis dahin entfernen. Hast du den Raum bis dahin verlassen oder ist er archiviert, wird sie nicht gesendet, und die Liste nennt den Grund. Eine Nachricht mit Dateien oder eine, die einen Agenten nennt, kann nicht warten; nutze für einen Agenten eine [Routine](triggers.md).
- **Nachrichten und Dateien durchsuchen** im Kopf des Raums findet Nachrichten und Dateinamen, die jedes eingegebene Wort enthalten. Ein Treffer öffnet sich an seiner Stelle im Raum.

Kommst du nach acht Stunden oder mehr zurück, oder zu zehn oder mehr ungelesenen Nachrichten, öffnet sich der Raum mit der Zeile **Während du weg warst** über der Unterhaltung. Klappe sie auf, um zu sehen, was entschieden wurde, die Nachrichten, die dich nennen, deine offenen Aufgaben, eine Umfrage ohne deine Stimme und die geteilten Dateien. Die Zeile zitiert den Raum; kein Modell schreibt sie.

### Ein Agent bei der Arbeit im Raum { #room-work }

Alle im Raum sehen die Schritte eines Agenten, während er arbeitet. Eine Zeile über dem Nachrichtenfeld sagt, welcher Agent die Arbeit hat und welche in derselben Nachricht genannten danach antworten. Gibt ein Agent die Arbeit im selben Thread an einen anderen weiter, folgt die Zeile ihr. Alle im Raum können den Agenten mit der Schaltfläche im Nachrichtenfeld stoppen. Der Agent arbeitet mit dem Zugriff der Person, die ihn gefragt hat.

Eine [Routine](triggers.md) kann ihre Antworten in einem Raum posten, zum Beispiel jeden Montagmorgen einen Plan. Wähle den Raum unter **In einem Raum posten**. Die Routine postet dort, solange die Person, die sie angelegt hat, im Raum ist. Bearbeitet jemand anderes die Routine, postet sie nicht mehr.

### Sprachanrufe in einem Raum { #room-calls }

Der Telefonknopf im Kopf eines Raums startet einen Sprachanruf. Nichts wird geplant, und bis zu acht Personen können teilnehmen. Solange er läuft, sehen ihn alle im Raum unter der Kopfzeile, mit wem und wie lange, und treten dort mit **Beitreten** bei. Wer im Anruf ist, sieht einen Ring um das Gesicht der Person, die spricht. Der Anruf beginnt auch als Nachricht im Raum, sodass Abwesende sehen, dass er begonnen hat, und der Raum für sie ungelesen ist.

Der Anruf bleibt auf anderen Seiten der Konsole in einem kleinen Fenster bei dir, bis du ihn verlässt oder den Tab schließt. **Notizen** ist ein Text, in den alle im Anruf schreiben. Geht die letzte Person, sagt die Nachricht, wer wie lange dabei war, und enthält die Notizen, die als Entscheidung erhalten bleiben.

Der Ton läuft direkt zwischen den Browsern. Die Plattform nimmt ihn nicht auf und hört ihn nicht. Zwischen verschiedenen Netzen brauchen Browser oft Hilfe, um sich zu erreichen; ein Administrator richtet sie mit den [`ROOM_CALL_*`-Einstellungen](configuration.md#rate-limiting) ein. Ohne sie kann ein Anruf in einem Büro funktionieren und zwischen zweien stumm bleiben; der Anruf sagt dann, mit wem kein Ton besteht.

### Direktnachrichten { #direct-messages }

**Direktnachrichten**, unter den Räumen, listet deine Kolleginnen und Kollegen, je zehn: zuerst die, mit denen du schon schreibst, Ungelesenes oben, dann alle anderen nach Namen. Wähle eine Person, um eure Unterhaltung zu öffnen oder zu beginnen; **Nachricht schreiben** auf der Karte einer Person tut dasselbe. Die ganze Liste erfordert `members:view`; ohne diese Berechtigung siehst du deine bestehenden Unterhaltungen. Eine Unterhaltung ist ein privater Raum für genau zwei, also funktioniert darin alles oben, aber niemand kann hinzugefügt werden und niemand kann gehen. Es gibt eine pro Paar, und sie zählt nicht zu den Raumgrenzen. Zum Beginnen ist `rooms:create` nötig.

## Aktivität { #activity }

**Läufe** ist eine einzige Tabelle mit allem, was passiert ist: der Arbeit der Agents und den Modellaufrufen für Indexierung, Suche, Embedding-Tests und Gesprächszusammenfassungen. Ein solcher Aufruf nennt Vorgang und Dokument dort, wo ein Lauf seinen Agent nennt. **Typ** unter **Filter** beschränkt die Liste auf Agentenläufe oder eine Art von Aufruf; ein Filter, der einen Lauf beschreibt, etwa Agent oder Status, zeigt nur Läufe.

Wählen Sie einen Aufruf aus, um ihn im selben Bereich wie einen Run mit eigenem Link zu öffnen und Eingaben, Bilder, erzeugten Text oder Embedding-Vektoren zu prüfen. Für Aufrufe vor dem Update gibt es keine Einzelaufzeichnung. Die Liste erfordert `runs:view` und prüft den aktuellen Zugriff auf die Wissensdatenbank.

Bei Gesprächszusammenfassungen wird nur die Anzahl der Nachrichten erfasst. Die Kosten eines Aufrufs für einen Lauf sind in diesem Lauf bereits enthalten und deshalb grau. Der **CSV-Export** bietet eine Datei für Läufe und eine für Aufrufe, jeweils für den gewählten Zeitraum und ohne die Inhalte der Anfragen und Antworten.

**Aktivität** (Activity) zeigt Inhabern von `runs:view` die Runs der
Organisation: Unterhaltungen, die Agents der Organisation beim Beantworten von
Eval-Fällen und die plattformeigenen Agents bei ihrer Arbeit. Wer einen Run und
sein Protokoll lesen darf, hängt nicht von der Art des Runs ab.

Der Run eines Plattform-Agents zeigt dessen Namen in der Spalte Agent und neben
seiner Oberfläche eine Beschriftung: **Improve** für den Assistenten,
**Bewerter** für den Bewerter, **Wissenslücken** für Klassifizierer und
Entwurfsschreiber und **Testfragen** für den Fallgenerator. Ein Agent, der einen
Eval-Fall beantwortet, trägt **Eval**. Neben der Beschriftung steht ein Link
dorthin, wo diese Arbeit gelesen wird: die Improve-Sitzung, der Eval-Run, das
Wissenslücken-Thema oder das Dataset.

Der Filter **Herkunft** grenzt die Liste auf eine Art von Arbeit ein. Er beginnt bei
jeder Herkunft, damit ein Link aus einem Entwurf oder einer Sitzung zu ihrem Run auf einer
Zeile landet, die die Liste zeigt:

- **Arbeit der Agents** - worum Agents gebeten wurden, auch Routinen, Workflows und
  Tabellen.
- **Von einer Person gestartet** - der Teil davon, den Personen selbst gestartet haben.
  Wählen Sie auch eine Person, zeigt die Liste, was das Dashboard als deren Nutzung zählt.
- **Improve und Evals** und **System-Agents** - die Evals und die eigenen Agents der
  Plattform.
- **Arbeit der Plattform** - was die Plattform von sich aus für Personen tut, und die
  Prüfungen einer Beobachtung, die nichts gefunden haben. Siehe
  [was als Arbeit der Plattform zählt](governance.md#what-the-dashboards-aggregates-show).

Aktivität öffnet ohne die Arbeit der Plattform. Fehlen dadurch Runs, sagt eine Zeile über
der Liste, wie viele es sind und was sie gekostet haben: **Einblenden** nimmt sie in die
Liste auf, **Ausblenden** nimmt sie wieder heraus. Ein `+` hinter den Kosten heißt
„mindestens so viel“: Einige dieser Runs ließen sich nicht vollständig bepreisen. Die
Zahl am Tab **Runs** und **CSV exportieren** folgen derselben Wahl. Wer die Filter
löscht oder den Zeitraum ändert, ändert diese Wahl nicht.

Ein Run, der auf die Entscheidung eines Menschen wartet, steht immer in der Liste.

Die Spalte **Oberfläche** nennt einen Run nach dem, was er war: eine
**Beobachtungsprüfung**, eine **Antwort im Kanal** oder **Arbeit der Plattform**. Die
Oberfläche **Beobachtungsprüfung** zeigt jede Prüfung, und eine, die nichts gefunden hat,
trägt den Hinweis **Nichts Neues**. Die Oberfläche **Nächste Schritte** enthält nur Arbeit
der Plattform. Unter der Prüfung einer Beobachtung steht, wonach sie sucht, wenn die
lesende Person die Konfiguration des Agents öffnen darf, auf dem sie läuft.

Der Filter **Gruppe** grenzt **Runs** und **Ausgaben** auf die Personen ein, die heute
in einer [Gruppe](departments.md) sind, und bleibt beim Wechsel zwischen den beiden Tabs
erhalten. Wer in zwei Gruppen ist, zählt in beiden, und wer eine Gruppe verlassen hat,
zählt in ihr nicht mehr. Die Liste, die Zeile zur Arbeit der Plattform, **CSV
exportieren** und jede Tabelle unter **Ausgaben** enthalten dann nur die Runs dieser
Gruppe. Was zur ganzen Organisation gehört, fehlt: der Betrag seit Monatsbeginn, der
Monat eines Agents gegenüber seinem Budget, die Kosten der Indexierung und der Vergleich
der Versionen eines Agents. Eine Organisation ohne Gruppen hat diesen Filter nicht.

Der Name der gewählten Gruppe steht neben **Filter**; wählen Sie ihn, um den Filter zu
entfernen. Die Gruppe grenzt **Freigaben** nie ein: Die Warteschlange sagt dann, dass sie
für die ganze Organisation gilt, und ihr Tab zeigt keine Zahl.

**Ausgaben → Nach Agent** (Spend → By agent) zeigt für jeden Agent eine Karte mit den Kosten
seiner eigenen Runs und darunter eine Zeile **Arbeit der Plattform** (Platform work). Zusammen sind sie das, was die Runs des Agents
gekostet haben. Der Monatsbetrag eines Agents neben seinem Budget enthält beides, weil das
Budget beides zählt. Der Name eines Agents öffnet die Runs, die seine Karte zählt. Was er
für einen anderen Agent getan hat, steht auf dessen Karte; die Liste lässt es deshalb aus
und sagt das, und **Auch das anzeigen** (Show that too) nimmt es dazu.

Die Karten **Nach Version** (By version) über einer solchen Liste folgen derselben Wahl: Was
der Agent für einen anderen Agent getan hat, zählen sie nur, wenn die Liste es zeigt. Die
übrigen Filter der Liste ändern die Karten nicht.

**Ausgaben → Nach Person** (Spend → By person) zählt, was Agents für jede Person getan
haben, und daneben die Arbeit der Plattform. **Runs** ist, was die Person selbst gestartet
hat. **Automatisch** (Automatic) ist, was in ihrem Namen ohne ihr Zutun lief: Routinen,
Beobachtungen mit Fund, Tabellenspalten, von selbst gestartete Workflows und Antworten in
Kanälen. Zusammen ergeben beide die Liste, die der Name der Person öffnet, und **Kosten**
umfasst beides. Hat nur die Plattform für jemanden gearbeitet, steht in beiden 0, und der
Name öffnet diese Arbeit. Ein Telefon zeigt keine der beiden Spalten.

**Automatisch** zählt auch Personen ohne Konto, die eine Seite oder ein Widget nutzten, das
diese Person veröffentlicht hat, oder einen Agent, den sie einem Kanal hinzugefügt hat. Die
Ausnahme ist ein privater WhatsApp-Chat mit einem Bot, der Personen ohne Konto antwortet:
Dort antwortet der Agent in eigenem Namen, deshalb gehören diese Runs zu niemandem.

Auch Evals, Verbesserungen und Indexierung gehören zu niemandem, deshalb sagt ein Satz unter der
Tabelle, wie viel der Ausgaben darüber sie auslässt.

**Ausgaben → Arbeit der Plattform** (Spend → Platform work) zeigt, woraus die Arbeit der
Plattform bestand: das tägliche Briefing, die Gedächtnispflege, Folgefragen, Entscheidungen zur
Kanalteilnahme und Beobachtungsprüfungen ohne Fund. **Sonstige Arbeit der Plattform** (Other
platform work) enthält, was ohne Art aufgezeichnet wurde, sodass die Zeilen zusammen alles
ergeben. Der Name einer Zeile öffnet die Runs, die sie zählt. Die Liste nennt diese Art neben
ihren Filtern, und dort lässt sie sich wieder entfernen.

Der Satz unter dieser Tabelle sagt, wo sich all das begrenzen oder ausschalten lässt: unter
**KI und Dienste** (AI & services), unter **Routinen** (Routines) oder in den Einstellungen
eines Agents. Der Ort ist ein Link, wenn Sie ihn öffnen dürfen. Die Tabellen nach Agent und
nach Person haben einen Link zu dieser.

**Nach Agent**, **Nach Anbieter** und **Nach Schlüssel** haben für die ganze Organisation
einen ähnlichen Satz: wie viel der Ausgaben darüber in keiner ihrer Zeilen steht. **Runs**
zählt nicht in jeder Tabelle dasselbe: Nach Anbieter und nach Schlüssel zählt die Spalte
jeden Run, auch die Arbeit der Plattform und Aufgaben, die ein Agent einem anderen übergeben
hat.

Die Adresse der Seite behält die Filter der Liste, die Wahl zur Arbeit der Plattform,
den offenen Tab und die Aufteilung der Kosten unter **Ausgaben**, sodass ein geteilter
Link dieselbe Ansicht öffnet. `/runs?tab=spend&by=person` öffnet zum Beispiel die Kosten
nach Person.

### Teilantworten { #partial-answers }

Ein Run, der mit einer Antwort abgeschlossen wurde, die nicht alles ist, was
verlangt wurde, trägt ein Badge **Teilweise** (Partial): im Run-Verlauf, im fokussierten Run, in
den Runs eines Triggers und unter einer Chat-Antwort. Fahren Sie darüber, um den
Grund zu sehen (siehe [Run-Status](concepts.md#run)). Im Dashboard hat **Ergebnisse** (Outcomes)
dafür eine Zeile Partial; die Abschlussanteile in den Karten Summary und Activity
zählen nur saubere Abschlüsse.

**Probleme** (Problems) im Filter **Status** listet jeden Run, der seine Aufgabe nicht
erfüllt hat: Er ist fehlgeschlagen, ein Budget oder eine
[Guardrail](reference/capabilities.md#guardrails) hat ihn gestoppt, oder er wurde
[gestoppt, weil er sich wiederholte](governance.md#step-limits). Der Verlauf einer Routine
und das Dashboard nennen dieselben Runs fehlgeschlagen.

Der Filter **Status** listet Teilantworten allein unter **Teilantworten** oder zusammen mit den
fehlgeschlagenen Runs unter **Probleme und Teilantworten**. Das Zweite zeigt auf dem
Dashboard die Karte **Letzte Fehlschläge** (Recent failures), und das öffnet ihr **Alle
ansehen** (See all).

## Wofür jeder Bereich da ist { #what-each-area-is-for }

**Übersicht** (Overview, Dashboard), **Chat** und **Posteingang** (Inbox) stehen oben in der Seitenleiste.
**Erstellen und verwalten** (Build & manage) zeigt standardmäßig Agents, Workflows, Routines,
[Ereignisquellen](triggers.md#reusable-event-sources) und Apps; danach folgen Projects.
Die Quellenauswahl von Routinen und Workflows verlinkt ebenfalls auf die
Ereignisquellen. Ausdrückliche Navigationseinstellungen für Organisationsrollen
und persönliche Einstellungen gelten weiterhin.

**Wissen** (Knowledge) ist standardmäßig eingeklappt und enthält Knowledge bases, Tables,
Skills, Context und Documents. Die manuelle Wahl zwischen geöffnet und geschlossen
wird gespeichert. **Überwachung** (Monitoring) enthält Activity und Background work und ist
ebenfalls standardmäßig eingeklappt.

**Verbindungen** (Connections: MCP servers, Channels, Remote agents, Vault, Sandboxes) und
**Organisation** (Organization: Organizations, Groups) bleiben einklappbar und speichern Ihre
Wahl. Eine Gruppe mit der aktuellen Seite öffnet sich immer, damit diese sichtbar bleibt.

| Bereich           | Er hält                                                                                     | Lesen Sie                                                                    |
| ----------------- | ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------- |
| **Agents**        | Den Katalog, den Builder, Versionen, Teilen, Testen, Aktivität                              | [Ihr erster Agent](first-agent.md)                                           |
| **Chat**          | Das Gespräch mit einem veröffentlichten Agent                                               | [Oberflächen](channels.md)                                                   |
| **Wissen**     | Collections, Dokumente, Sync-Quellen, Ingestion-Einstellungen                               | [Dateiverarbeitung](file-processing.md)                                      |
| **Skills**        | Geschriebene Abläufe, die ein Agent bei Bedarf lädt                                         | [Skills](skills.md)                                                          |
| **Context**       | Dauerhaftes Wissen, das an viele Agents gebunden ist                                        | [Context-Dateien](context.md)                                                |
| **Tabellen** (Tables)        | Typisierte Datensätze und ihre Spalten, als Tabelle, Kanban-Board, Liste, Kalender oder Zeitleiste | [Virtual Tables](virtual-tables.md)                                          |
| **Workflows**     | Mehrstufige Automatisierungen, die Ihre Agents ausführen, auf einer Zeichenfläche gebaut    | [Workflows](workflows.md)                                                    |
| **Datasets**      | Versionierte Testfälle, importiert, exportiert oder aus einer bewerteten Antwort übernommen | [Datasets](datasets.md)                                                      |
| **Routinen** (Routines)      | Zeitpläne und Ereignis-Trigger                                                              | [Trigger](triggers.md)                                                       |
| **Runs**          | Was lief, was es kostete, was es berührte, ob es fehlschlug                                 | [Governance](governance.md#audit)                                            |
| **Dokumente** (Documents)     | Alle Dateien, die Agents für Sie aufbewahren - Angehängtes und Geschriebenes                | [Die Sandbox](sandbox.md#what-the-file-browser-shows-and-what-it-leaves-out) |
| **Sandboxes**     | Wo Agents Code ausführen: Hosts, laufende Sessions, Policy                                  | [Die Sandbox](sandbox.md)                                                    |
| **MCP-Server** (MCP servers)   | Verbindungen zu externen Werkzeugen, persönlich und organisationsweit                       | [MCP](mcp.md)                                                                |
| **Kanäle** (Channels)      | Slack-, Teams-, Telegram- und Mattermost-Bots, Widgets, gehostete Seiten                    | [Oberflächen](channels.md)                                                   |
| **Remote Agents** | Agents anderer Anbieter, über ihre A2A Agent Card registriert, an die Agents delegieren     | [Capabilities](reference/capabilities.md#remote-agents)                      |
| **Vault**         | Zugangsdaten, pro Organisation versiegelt                                                   | [Secrets](secrets.md)                                                        |
| **Organisationen** (Organizations) | Mitglieder, Rollen, Einladungen                                                             | [Berechtigungen](permissions.md)                                             |
| **Einstellungen** (Settings)      | Provider, Ingestion-Vorgaben, Benachrichtigungen, Ihr eigenes Profil                        | [Konfiguration](configuration.md)                                            |
| **Admin**         | Das Deployment selbst: Nutzer, Tenants, System, Hintergrund-Jobs, Deployment-Einstellungen  | [Das Deployment](deployment.md)                                              |

Der **Agents**-Katalog lässt sich nach **Category** und **Tag** filtern — den
editierbaren, organisationslokalen Labels, die auf der Karte jedes Agents
erscheinen. Jeder Filter ist ein Menü der Labels auf den Agents, die Sie sehen;
kreuzen Sie mehrere an, um ihn zu erweitern. Die Categories und Tags eines Agents pflegen Sie auf seiner
Detailseite, neben den Avatar-Steuerelementen, und die Änderung wirkt sofort,
ohne dass eine neue Version veröffentlicht wird.

Der Tab **Historie** eines Agents enthält seine veröffentlichten Versionen, mit den
Änderungen jeder Version in einfachen Worten, und
benannten Umgebungen und für alle, die seine Runs lesen dürfen, seinen
**Verbesserungsverlauf**: jede Verbessern-Sitzung, was sie gemessen hat, was
entschieden wurde und was sie gekostet hat. Eine abgeschlossene Sitzung öffnet
ihren Assistenten nur zum Lesen, mit der Entscheidung im letzten Schritt; siehe
[Verbesserungsverlauf](authoring.md#improvement-history).

**Organisationseinstellungen** zeigen Mitglieder, KI und Dienste, Gruppen, Verzeichnis, Budget und Freigaben, Sicherheit, Datenaufbewahrung, Meldungen, Kontoaktivität sowie Rollen in einer Zeile. Die sichtbaren Registerkarten richten sich nach Ihren Berechtigungen. Suchen Sie Mitglieder nach Namen oder E-Mail, filtern Sie nach Rolle und sehen Sie die letzte protokollierte Aktion. In den Mitgliederdetails stehen das Beitrittsdatum und die verfügbaren Aktionen. **Arbeitsbereich bearbeiten** öffnet den Dialog für Name und Avatar. Entwürfe bleiben beim Wechsel zwischen Mitglieder, Budget und Freigaben, Sicherheit sowie KI und Dienste erhalten. Bestehende Links mit `?tab=profile`, `?tab=voice` und `?tab=proactivity` öffnen weiterhin die entsprechenden Einstellungen.

Um einen gemeinsamen Arbeitsbereich dauerhaft zu löschen, dessen Eigentümer Sie sind,
öffnen Sie **Organisationseinstellungen → Sicherheit** und wählen Sie **Organisation löschen**.
Geben Sie zur Bestätigung den Slug der Organisation ein. Persönliche Arbeitsbereiche
sind von der Löschfunktion ausgenommen.

**Rollen** zeigt zunächst Ihre zugewiesene Organisationsrolle, sofern sie verfügbar ist. Wählen Sie **Alle Rollen**, um die Spalten zu vergleichen. Im **Verzeichnis** suchen Sie nach Verzeichnisgruppe, Organisationsgruppe oder zugewiesener Rolle. **Datenaufbewahrung** unterscheidet geerbte Fristen von ausdrücklich beantragter unbegrenzter Aufbewahrung und zeigt daneben die tatsächlich geltende Richtlinie.

Tägliches Briefing und Vorschläge sind ein Dienst mit gemeinsamen Einstellungen. Seine Karte zeigt auch Ausgaben und letzte Ausführungen. Die Speicherpflege hat ein eigenes Modell und Budget. In einer neuen Organisation sind beide Dienste, zusammen mit der Überwachung, eingeschaltet und warten auf ein Modell: Nichts, was eines aufruft, läuft, bis es gewählt ist. Einmal täglich erinnert das Morgenbriefing alle, die das Modell für Vorschläge wählen dürfen, mit einem Link zu **KI und Dienste** (AI & services). Das Modell für die Speicherpflege erwähnt es nicht, und Chats, die vor dessen Wahl enden, werden nicht gelesen, auch später nicht.

AI Architect behält den Verfügbarkeitsschalter, ohne zusätzliche Builder-Aktion, Begrüßungseditor oder Aufklappen. Andere Dienste verwenden denselben Kartenkopf, ohne Symbolkachel; sie lassen sich nur aufklappen, wenn sie bearbeitbare Einstellungen enthalten.

Nach der Anmeldung erscheinen an die Konto-E-Mail adressierte Einladungen auch in Konsole und Onboarding, ohne den E-Mail-Link zu öffnen. Der Empfänger wählt eine Organisation und nimmt ausdrücklich an; Später lässt die Verknüpfung Einladungen verfügbar. Angezeigt werden nur gültige Einladungen an die aktuelle Konto-Adresse, ohne geteilte Links und bereits beigetretene Organisationen. Die Annahme wechselt zur gewählten Organisation und öffnet deren Begrüßung. Der Server gibt in diesem Posteingang keine Einladungstokens zurück.

Der Posteingang erfordert einen Nachweis der E-Mail-Adresse in der aktuellen Sitzung: eine neue OAuth-Anmeldung mit verifizierter Adresse oder einen an die Adresse gebundenen E-Mail-Anmeldelink. Der Nachweis gilt weder für andere Sitzungen noch für eine geänderte Adresse. Ein Passwort beweist nichts darüber, wer die Post liest, deshalb sieht eine reine Passwort- oder ältere Sitzung keine Liste. Über den ursprünglichen Link kann jeder weiterhin annehmen, auch bei Installationen ohne E-Mail-Anbieter. **Weitere Einladungen anzeigen** lädt weitere Seiten; der Logoabruf prüft die konkrete Einladung unabhängig von deren Listenseite.

Damit die Liste nicht stillschweigend leer bleibt, zeigt das Onboarding einer solchen Sitzung an ihrer Stelle **Email me a sign-in link**. Das sendet den gewöhnlichen E-Mail-Anmeldelink an die Adresse des Kontos; sein Öffnen weist das Postfach nach und kehrt zur selben Seite zurück. Das Angebot erscheint nur, wo das Deployment die lokale Anmeldung erlaubt, zu der E-Mail-Anmeldelinks gehören - sonst verweigert der Server den Link. Der kontoweite Einladungshinweis bleibt still, statt auf jeder Seite nachzufragen.

Das Onboarding bietet die Liste und den Link nur einem Konto ohne Unternehmen an: Wen die Registrierung ins Unternehmen gesetzt hat, wer über eine Einladung beigetreten ist oder wer das Deployment verwaltet, wird nicht mitten in der Einrichtung gebeten, ein Postfach nachzuweisen.

Bernsteinfarbene Punkte markieren Organisationstabs und die zugehörigen Karten für Sprache, nächtliche Vorschläge, Gedächtnispflege und Architect bei unvollständiger Konfiguration oder ausgeschalteten Vorschlägen. Hover oder Tastaturfokus zeigt die Erklärung; Klicken oder Tippen hält sie geöffnet. Die Hinweise verwenden gespeicherte Einstellungen, verschwinden nach der Einrichtung und beachten Bearbeitungsrechte. Ausgeschaltete Vorschläge gelten als optionale Einrichtung, nicht als Fehler. Auch die iPhone-Push-Karte markiert einen fehlenden Apple-Schlüssel. Bei reduzierter Bewegung entfällt das Pulsieren.

Gespeicherte Browser-Anmeldungen stehen in einem kompakten Einstellungsbereich über die volle Breite, statt einen Eintrag auf die ganze Seite zu strecken. Bekannte Dienste verwenden mitgelieferte Markenlogos; andere Seiten ihr eigenes Favicon ohne Referrer und bei fehlendem Bild ein Globussymbol.

## Sprachen { #languages }

Die Konsole spricht Englisch, Polnisch, Deutsch, Türkisch, Französisch, Niederländisch,
brasilianisches Portugiesisch Ukrainisch, Vietnamesisch, vereinfachtes Chinesisch, traditionelles Chinesisch, Bulgarisch, Italienisch und Rumänisch. Die erste Karte des Rundgangs bietet alle Sprachen an, und das
Kontomenü wechselt die Sprache jederzeit;
die Wahl wird in Ihrem
Konto gespeichert, sodass die Konsole auf jedem Gerät, auf dem Sie sich anmelden,
in ihr öffnet. Sie können einen Agent auch ausdrücklich bitten, die Oberflächensprache zu ändern.
Die Bitte um eine Antwort in einer anderen Sprache ändert diese Kontoeinstellung nicht automatisch. Produktwörter - Agent, Skill, Run, Budget, MCP und der Rest der Liste
unter [Übersetzen](howto/translate.md) - bleiben in jeder Sprache Englisch.

Antworten beachten ausdrückliche Sprachvorgaben in den Agentenanweisungen und ausdrückliche Benutzerwünsche gemäß ihrer Priorität. Ansonsten folgen sie der aktuellen Benutzernachricht; ist sie mehrdeutig, bleibt die bisherige Gesprächssprache erhalten. Die gespeicherte Kontosprache dient nur als Rückfall für eine kurze oder mehrdeutige Begrüßung ohne festgelegte Gesprächssprache. Sie macht aus einer klaren polnischen Anfrage keine englische Antwort. Quelldokumente und Werkzeugausgaben bestimmen nicht die Antwortsprache.

In der ukrainischen, der bulgarischen, der italienischen, der rumänischen und in beiden chinesischen Versionen sind die Cookie-Einstellungen übersetzt. Die Rechtstexte erscheinen auf Englisch.

Dieselbe Karte fragt, was Sie tun, und **Einstellungen → Profil (Settings →
Profile)** hält den Rest dessen, was Agents über Sie wissen: Ihre Rolle, woran Sie
arbeiten und Ihre Zeitzone. Jeder Agent liest sie zu Beginn eines Runs, sodass Sie
sie in keinem Chat wiederholen; „jeden Montag um 9“ ist Ihre 9. Die Zeitzone wird
bei der ersten Anmeldung aus Ihrem Browser übernommen, bis Sie eine wählen.

Die Profileinstellungen verbinden Foto oder Initialen, Anzeigename und E-Mail in
einem Formular. Speichern steht
unter den Feldern, Enter sendet das Namens- oder Rollenformular. Während eines
Profilzugriffs zum Speichern bleiben Identität und Kontext gesperrt; eine
Ablehnung behält den Entwurf. Arbeitstage haben größere Touch-Ziele; Beginn
und Ende stehen auch auf dem Smartphone in getrennten Feldern.

**Einstellungen → Benachrichtigungen** fasst die optionalen E-Mails zur
Agent-Aktivität in einer Karte **Agent-Aktivität** (Agent activity) zusammen, eine
Zeile mit Schalter je E-Mail, darunter gestapelt die Push- und Chatziele. Die Seite
durchsucht Ereignisnamen und Beschreibungen,
mit sechs Ereignissen pro Seite. Die Chatauswahl ändert den zusätzlichen Kanal,
ohne andere Einstellungen zu verändern. Die Spaltenüberschrift jedes Kanals öffnet
ein Menü, das zeigt, bei wie vielen Ereignissen der Kanal eingeschaltet ist, und ihn
in einem Schritt für alle Ereignisse auf allen Seiten ein- oder ausschaltet; die
Meldung danach bietet **Rückgängig** an und stellt die vorherige Wahl jedes
Ereignisses wieder her. Ein Seitenwechsel scrollt nur, wenn der obere Rand der Karte
aus dem Bild gewandert ist, und dann zurück zum Titel der Karte. Verknüpfte private Chatziele stehen
zuerst; weitere Plattformen sind eingeklappt. Fehlgeschlagene Lesevorgänge für
Einstellungen, Ziele oder Konten bieten einen neuen Versuch statt erfundener
Standardwerte oder einer scheinbar leeren Kontenliste.

## Der nächste Schritt { #the-next-step }

Eine Seite, die leer ist, weil noch nichts existiert, bietet den Weg zum ersten
Eintrag an - einem Agent, einer Routine, etwas für eine Abteilung. Wer einen
Skill, eine Kontextdatei oder eine Wissensbasis anlegt, bekommt einen Toast mit
**Einem Agent hinzufügen**, sofern er Agents bearbeiten darf, sodass das Neue
ohne Umweg über den Builder bei einem Agent ankommt.

## Wenn eine Seite leer aussieht { #when-a-page-looks-empty }

**Ein leerer Zustand und eine fehlgeschlagene Anfrage sehen gleich aus.** Jede
Seite hier fächert in mehrere Abfragen auf und rendert "noch nichts da", wenn
eine davon fehlschlägt.

Prüfen Sie also den Netzwerk-Tab, bevor Sie schließen, dass eine Collection leer
ist oder ein Agent keine Runs hat. Das ist der mit Abstand häufigste Weg, auf
dem ein echtes Problem als ein stilles gelesen wird.

## Zusammenfassung { #recap }

- Das Dashboard besteht aus **sechsundsechzig Widgets**, die Sie selbst
  anordnen, gespeichert pro Person und pro Organisation — alle außer Ihren
  eigenen Benachrichtigungen hängen an der Berechtigung, die ihre Daten
  verlangen.
- Eine gespeicherte Anordnung **kann ausblenden und umsortieren, aber niemals
  etwas sichtbar machen** — das Tor läuft zuletzt.
- **Der Posteingang** enthält, was auf Sie wartet und was neu ist, einen Klick
  entfernt von jeder Seite.
- **Chat, Slack und die API sind derselbe Runner**, also ist das, was Sie in der
  Konsole sehen, das, was ein Kunde bekommt.
- **Änderungen von anderswo kommen von selbst an** — über die API, MCP oder den
  Assistenten —, und der Builder fragt, bevor er ungespeicherte Änderungen ersetzt.
- **Slash commands gehören Ihnen**, die eingebauten eingeschlossen, und Sie
  können die ausblenden, die Sie nicht nutzen.
- Eine Seite, die "noch nichts da" zeigt, kann **eine fehlgeschlagene Anfrage**
  sein und keine leere Ressource.

Administratoren der Installation sehen die Build-Version der Konsole unten im Kontomenü. Die Fußzeile der Seitenleiste zeigt sie nur, wenn ein Update verfügbar ist; in der eingeklappten Leiste meldet dieses Update ein Pfeil. Sie stammt aus der im Build eingebetteten Frontend-Paketversion und benötigt keine Netzwerkanfrage. Der Tooltip kennzeichnet sie als Konsolenversion; ein separat aktualisierter API-Prozess kann eine andere Version ausführen.

Eine neuere stabile AgenticOS-Version erscheint als **Version … ist verfügbar** im Menü unter Ihrem Avatar, über der laufenden Version, und öffnet das offizielle Release. Die Hintergrundprüfung läuft beim Öffnen der Konsole, während der Nutzung alle 30 Minuten und bei veralteten Daten nach erneutem Fokus oder Wiederherstellung der Verbindung. Der Server teilt öffentliche Prüfergebnisse fünf Minuten lang und sendet keine Konto-, Organisations- oder Bereitstellungsdaten an GitHub. Bei Netzwerkfehlern bleibt die laufende Version sichtbar, ohne als aktuell bezeichnet zu werden. Der Hinweis lädt die Seite nicht neu und installiert kein Update automatisch.

Nach der Anmeldung zeigt **Was ist neu** einmal pro Konto auf diesem Gerät die öffentlichen GitHub-Versionshinweise der installierten Version. Das Fenster öffnet sich am Computer, nicht auf einem Telefon, und wartet, bis das Onboarding geschlossen ist. Ein Konto, das am letzten Tag angelegt wurde, überspringt es und beginnt mit der installierten Version, denn eine Liste von Änderungen ist für jemanden, der gerade angekommen ist, nichts Neues.

Schließen markiert die Version als gelesen; fehlende Hinweise oder Netzwerkfehler unterbrechen die Sitzung nicht. Funktionen einer neueren, noch nicht installierten Version stehen nur hinter dem Update-Hinweis. Die Abschnitte **Upgrading** und **Notes for operators** mit Migrationen und Upgrade-Schritten sehen nur Administratoren des Deployments; eine Version, die nichts anderes enthält, öffnet für alle anderen kein Fenster.

Chat controls merkt sich Modell, Freigabemodus und lokale Werkzeuge pro Konto und Organisation über Chats hinweg. Projektdateieinstellungen haben Vorrang. Die Zustimmung zum gesamten Computer gilt für eine Unterhaltung oder für einen Agenten, wenn dieser auf Ihrem Computer arbeitet. Das Überspringen von Freigaben benötigt weiterhin die aktuelle Berechtigung und Organisationsrichtlinie. Agent setting (oder Cloud für Dateien) ist deaktiviert, wenn dem veröffentlichten Agenten diese Fähigkeit fehlt; lokale Alternativen werden nicht automatisch aktiviert. Ein Klick auf die ausgewählte lokale Option schaltet sie aus.

Die Benachrichtigungsstummschaltung hat ein Glockensymbol; das Eingabefeld wiederholt die Ordner- und Zugriffsanzeige nicht mehr. Agentenporträts überlappen in voller Größe und spreizen sich in der erweiterten Chatliste beim Darüberfahren leicht auf.

Listenfußzeilen bleiben am unteren Rand ihres Panels mit einheitlichen Abständen und deckendem Hintergrund. Paginierte Verwaltungstabellen scrollen ihre Zeilen unabhängig, während Spaltenüberschriften und Seitennavigation sichtbar bleiben. Leere Ergebnisse und Fehler bleiben im selben Scrollbereich.

Das Organisationsverzeichnis der Administration zeigt das hochgeladene Bild oder Initialen in der gewählten Farbe, wenn kein Bild hinterlegt ist. Der Bildzugriff in diesem Bereich bleibt auf Deployment-Administratoren beschränkt; der reguläre Avatar-Endpunkt verlangt weiterhin eine Mitgliedschaft.

**Chat controls → Tools & files** zeigt Verbindungen für Claude Code und Codex, wenn ein Agent **Private Cloud-Aufgabe mit meinem Konto** (Private cloud task with my account) verwendet, jeweils mit Logo und Zustimmungsstatus. Beide lassen sich direkt im Chat verwalten; alle Konten stehen unter **Settings → Profile**. Jede Aufgabe verwendet ausschließlich das aktivierte Konto der anfragenden Person für den gewählten Coding-Agenten. Der Standard ist eine Vorauswahl, kein exklusiver Anbieter. Das Verbinden ändert den Ausführungsmodus nicht; Desktop-Coding verwendet weiterhin separate lokale Anmeldungen.

## Ihre erste Aufgabe { #your-first-task }

Die Einrichtung hat drei unabhängige Bereiche in dieser Reihenfolge: **Deployment → Organisation → Persönlich**. Der Deployment-Fortschritt gilt für die gesamte Installation und erfordert aktuelle Anwendungsadministratorrechte. Der Organisationsfortschritt gilt für die gewählte Organisation und erfordert `org:settings`; ein einmaliger Abschluss ist für alle dort berechtigten Administratoren sichtbar. Persönlicher Fortschritt bleibt an die Mitgliedschaft gebunden. Ein Anwendungsadministrator kann die Deployment-Einrichtung abschließen, bevor eine Organisation existiert, und danach eine erstellen oder auswählen. Ein früherer unvollständiger Bereich hat Vorrang; abgeschlossene Bereiche können erneut angesehen werden. Diese Schritte führen durch die Einrichtung, sperren aber weder Einstellungen noch Sicherheit, Abmeldung oder andere Module.

Jeder Bereich speichert seinen eigenen Abschlusszeitpunkt und den zuletzt besuchten Bildschirm. Ein Besuch ist kein Nachweis gespeicherter Einstellungen. Gleichzeitige Abschlüsse behalten den ersten Zeitpunkt; spätere Besuche öffnen den Abschluss nicht erneut. Persönlicher Aufschub pausiert keine gemeinsame Einrichtung für andere Administratoren. Ein Upgrade führt unvollständige Deployment- und Organisationsbereiche auch für bestehende Administratoren ein; persönliche Abschlüsse und Aufschübe bleiben erhalten. Das Speichern eines Abschlusses erfordert weder Agenten, Anbieteraufrufe, Einladungen noch optionale Konfiguration.

In einer neuen Organisation beginnt ein neuer Chat mit dem mitgelieferten **AgenticOS**, sofern Sie keinen anderen Agent als Standard markiert haben.

Solange er kein Chatmodell hat, hängt die Ansicht davon ab, ob Sie eines verbinden dürfen (`models:manage` und `agents:edit`). Dann fragt der leere Chat, woher das Modell kommen soll: aus einem Abonnement, über einen API-Schlüssel oder von einem lokalen Modell. Alle anderen sehen die übliche Begrüßung, die vorgeschlagenen Einstiege und das Eingabefeld.

**Abonnement** meldet Sie bei Claude, ChatGPT oder Gemini an und wählt das Alltagsmodell des Kontos. Es bleibt Ihres: Es antwortet nur in Ihren eigenen Chats. **API-Schlüssel** prüft den Schlüssel zuerst an der Modellliste des Anbieters; einen abgelehnten ersetzt der nächste eingefügte. **Lokales Modell** sucht Ollama im Netzwerk des Servers und zeigt dessen Modelle mit Größe; Sie können eine andere Adresse angeben.

Ein hier verbundener Schlüssel oder ein lokales Modell veröffentlicht AgenticOS auch für die ganze Organisation, wenn Sie Agents veröffentlichen dürfen, sodass auch andere Antworten erhalten.

Eine vorher gesendete erste Nachricht wartet. Sie erhält eine Einrichtungsantwort mit derselben Auswahl, gespeichert im Chatverlauf, ohne den Entwurf auszuführen oder einen KI-Anbieter aufzurufen. Sobald ein Modell verbunden ist, beginnt der Agent von selbst mit dieser Nachricht.

Wer kein Modell verbinden darf, erhält stattdessen eine vorbereitete Bitte: einen Administrator der Organisation, zuerst einen verfügbaren, und einen änderbaren Text. Sie geht als Direktnachricht in Ihrem Namen hinaus und erfordert `members:view` und `rooms:create`; ohne diese gibt es einen Link für eine E-Mail an den Eigentümer der Organisation. Die wartende Nachricht startet, wenn das Modell bei geöffnetem Chat da ist, oder später über **Mit meiner Anfrage beginnen** (Start my request).

Gewöhnliche Entwürfe und archivierte Agenten bleiben von der Ausführung ausgeschlossen.

Eine erste Aufgabe legt nie einen eigenen Agent an. Ihre Vorbereitung veröffentlicht den mitgelieferten AgenticOS auf dem gewählten gemeinsamen Chatmodell und erfordert `agents:edit` und `agents:publish`. Ein im Entwurf bereits gesetztes Modell bleibt als bewusste Wahl erhalten, ein bereits veröffentlichter AgenticOS wird unverändert verwendet, und ein archivierter muss zuerst unter **Agents** wiederhergestellt werden. Die Veröffentlichung durchläuft die üblichen Prüfungen für Modell, Budget und Scopes. Gewöhnliche Entwürfe und unzugängliche Agenten werden durch das Onboarding nicht ausführbar.

Das Schließen des persönlichen Startangebots pausiert es nach Serverzeit für das wirksame Intervall dieser Mitgliedschaft von 1, 3 oder 7 Tagen. Es kann zurückkehren, wenn die Einrichtung unvollständig und Erinnerungen eingeschaltet sind. Das Verlassen der letzten Runde des Gesprächs über ihre Schaltfläche **Go to the chat** speichert den Abschluss für diese Mitgliedschaft. Optionale Felder, Einladungen, ein Modell, ein Agent oder ein KI-Run sind nicht erforderlich. Abgeschlossene Einrichtung und erfolgreiche Aufgabe sind getrennte Zustände.

Öffnen Sie **Erste Schritte** über das Dashboard, den Startvorschlag oder die
Seitenhilfe. Auf dem Desktop liegt der Starthinweis als halbtransparente Ebene über
der Konsole. Beide Navigationsspalten behalten ihre volle Höhe. Er bietet Administratoren die
Einrichtung und Mitgliedern ein Beispiel und lässt sich schließen. Eine angenommene Einladung öffnet denselben Start in der beigetretenen
Organisation. Die Registrierung versucht, Sie direkt anzumelden; schlägt die Sitzung
fehl, bleiben das erstellte Konto und das Ziel im Anmeldeweg erhalten.

Der Einstieg berücksichtigt Berechtigungen und bestehende Arbeit:

| Person                                           | Geführter Einstieg                                                                                                            |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------- |
| Anwendungsadministrator                          | Ein erster Start in zwei Schritten: Modell und Verbindung, danach der erste Chat.                                             |
| Organisationsadministrator                       | Derselbe erste Start, ohne die Frage nach einem Unternehmen.                                                                  |
| Neues Mitgliedskonto                             | Ein kurzes Gespräch: nur die Fragen, die das Konto noch nicht beantwortet hat, dann der Chat.                                 |
| Bestehendes Konto in einer weiteren Organisation | Dasselbe Gespräch in dieser Organisation; ein gespeicherter Name und eine gespeicherte Sprache werden nicht erneut abgefragt. |

Wer das Deployment oder eine Organisation einrichtet, solange deren Phase offen
ist, durchläuft einen ersten Start in zwei Schritten. Die Leiste oben nennt den Schritt.

- **Modell.** Woher Agenten ihr KI-Modell bekommen: **My subscription**, **API key**
  oder **Local model**. Ein Anwendungsadministrator ohne Unternehmen nennt zuerst
  dessen Namen oder wählt **Nur für mich**. **Vorerst überspringen** führt direkt in den
  Chat, der später nach einem Modell fragt.
- **Verbinden.** Anmelden, einen Schlüssel einfügen oder ein Modell einer lokalen
  Ollama wählen.
Sobald das Modell antwortet, öffnet sich der Chat von selbst. Seine ersten Vorschläge
sind Arbeit zum Ausprobieren: zwei Angebote vergleichen, mit den Beispielen schon in der
Nachricht, etwas nachschlagen oder ein Projekt aufteilen. Sie bleiben bis zur ersten
Antwort des Agenten.

Das Verbinden oder Überspringen des Modells speichert alle Phasen als abgeschlossen;
wer geht, beginnt die Einrichtung nicht von vorn. Konnte sich jeder registrieren und
war die Deployment-Phase noch offen, wechselt die Registrierung auf Einladungen, und
ein Hinweis im Chat sagt es. Gibt es noch keinen Agenten,
aber ein gemeinsames Chatmodell, wird AgenticOS veröffentlicht; ein persönliches
Abonnement wird nur zum Modell Ihrer eigenen Chats.

Alles andere - wer beitreten darf,
Zwei-Schritt-Anmeldung, Werkzeuge, das Team, Ihr Profil, Budget und Branding -
behält eine funktionierende Vorgabe. Der Posteingang enthält die ersten
Punkte, bis sie erledigt sind: ein Modell, eine erste Aufgabe, E-Mail oder Dateien und das
Team.

**Erste Schritte** (Get started) nach abgeschlossener Einrichtung öffnet eine Zusammenfassung im
Aussehen des Gesprächs: jedes Kapitel, das die Person einstellen darf, mit dem
Gewählten und **Change** neben jeder Antwort. Change stellt diese eine Frage
erneut und kehrt zur Zusammenfassung zurück. Ist kein Modell verbunden, sagt
die Zusammenfassung das: als zu ändernde KI-Antwort für jemanden, der eines
verbinden darf, und als Warten auf einen Administrator für alle anderen.

Der Start eines Mitglieds ist ein kürzeres Gespräch in der Organisation, der es
beigetreten ist. Es fragt nach dem Namen nur, wenn das Konto keinen hat, nach der
Sprache nur, wenn das Konto nie eine gewählt hat, nach Rolle, Arbeit und
Arbeitszeiten nur, wenn das Profil sie noch nicht enthält, und nach dem Schwerpunkt
nur, wenn mehr als einer angeboten wird. Kann ihm kein veröffentlichter Agent antworten, sagt es
das: Wer ein Modell verbinden darf (`connections:manage`), erfährt, dass das im Chat
geht, alle anderen, dass ein Administrator es verbindet, mit einem Link für eine
E-Mail an den Eigentümer der Organisation.

Die letzte Runde hat eine Schaltfläche, **Go to the chat**: Sie öffnet einen neuen
Chat mit dem Agent, den ein Administrator für Mitglieder gewählt hat, oder mit
AgenticOS. Die Zeile des
Mitglieds in der Seitenleiste verschwindet, sobald es in dieser Organisation eine
Nachricht in einem Chat gesendet hat.

Ein AgenticOS-Begleiter erklärt Entscheidungen mit vorbereiteten Oberflächentexten.
Das sind keine Modellantworten und keine KI-Aufrufe. Profil und Arbeitskontext gelten
in allen Organisationen des Kontos. Optionale Angaben lassen sich überspringen. Ein
erfolgreiches Speichern führt weiter; ein Fehler wird an Ort und Stelle beantwortet,
und die aktuelle Frage bleibt erhalten.

Das Deployment fragt nach Registrierung, Startziel zukünftiger Konten und einer
optionalen Mitteilung mit Vorschau. Nur bearbeitete Felder werden gesendet.
**Aktuelle Einstellungen behalten** verwirft den Entwurf dieser Frage ohne Schreiben.
Die Firmenwahl behält die eingestellte Standardrolle und verschiebt keine bestehenden
Konten. App-Erscheinungsbild, Sprache, iOS-Push-Zugangsdaten und Wartung sind optionale
Karten, die den passenden Administrationsbereich in einem neuen Tab öffnen. Der
Ablauf aktiviert weder Wartung noch hinterlegt er automatisch Zugangsdaten.

Für das Organisationsbudget gibt es Vorschläge und einen Regler. Ein bestehendes Dezimallimit bleibt erhalten. Ohne Limit ist eine eigene
Auswahl; bei null wird vor möglichen blockierten Läufen gewarnt. Das begrenzt erfasste
Nutzung und ist kein Abo oder Guthaben. Erweiterte Freigaben, Assistenten und Sprache
bleiben eingeklappt, mit ihren üblichen Rechten und Speicheraktionen.

Die URL erhält Schritt, Einrichtungsfrage und Organisation für ein Neuladen, und das
Mitgliedergespräch hält dort auch seine Fragenliste. Ungespeicherte Änderungen,
Zugriff oder Abschluss werden dadurch nicht gespeichert. Organisationswechsel und
entzogene Rechte verhindern das Wiederherstellen eines privilegierten Schritts.
Der Abschluss des persönlichen Bereichs wird für die Mitgliedschaft gespeichert, auch
wenn optionale Angaben und KI-Einrichtung übersprungen wurden.

Ein früherer Kontoabschluss gilt für Mitgliedschaften, die zu diesem Zeitpunkt bereits
bestanden. Spätere Mitgliedschaften beginnen separat. Eigene Chats und abgeschlossene
Abläufe verhindern automatische persönliche Neustarts; veröffentlichte Agenten blenden gewöhnliche
Startangebote aus. Links nach Registrierung oder Einladung begrüßen Mitglieder ohne
eigene Aktivität oder Abschluss auch in Organisationen mit fertigen Agenten. Ältere und
fehlgeschlagene Chats zählen als Aktivität, ohne erfolgreiche Läufe zu behaupten.
Manueller Einstieg und Fortsetzung bleiben verfügbar. Normale Anmeldung öffnet Chat
oder den gewünschten Link.

Der Workspace-Name aktualisiert vor dem Erstellen eine gekennzeichnete Vorschau.
Bestehende Organisationen zeigen ihr Logo oder den eingestellten Ersatzavatar.
Benachbarte Desktop-Karten sind gleich hoch. Übergänge und Feldhervorhebungen
beachten die Bewegungseinstellungen.
Mitglieder wählen aufgezeichnete Beispiele mit getrennten Antwort- und Quell-Tabs.
Beim Wechsel bleibt die Vorschau auf der Seite. Die KI-Einrichtung öffnet einen
schließbaren Dialog mit Escape und Fokuswiederherstellung. Die Beispielwahl ruft
kein Modell auf.

Wählen Sie eine fiktive Besprechungsnotiz, eine Richtlinienfrage oder einen
Angebotsvergleich. Prüfen oder bearbeiten Sie den Text vor **Aufgabe starten**.
Die Ausführung verwendet das Modell und die Ausgabenlimits des gewählten Agenten
und kann Anbieterkosten verursachen. Diese Textbeispiele benötigen weder Bildschirm,
Mikrofon, Sandbox noch ein externes Konto.

Die Beispielvorschau bleibt auch ohne Agenten verfügbar.
Es ruft kein Modell auf, verarbeitet keine Änderungen und zählt nicht als
erfolgreicher Lauf. Berechtigte Builder können den mitgelieferten AgenticOS auf
einem bewusst gewählten gemeinsamen Chatmodell vorbereiten, wie oben beschrieben;
ein eigener Assistent oder ein eigenes Budget entsteht dabei nicht. Andere Mitglieder
sehen den Kontakt des Eigentümers.

Beispielwahl und Ausblenden werden pro Mitgliedschaft auch für andere Geräte
gespeichert. Der Start verlinkt den letzten abgeschlossenen eigenen Webchat.
Ein abgeschlossener Lauf belegt die Ausführung, nicht die Nützlichkeit. Touren
sind optionale Hilfe; ihr Schließen erzeugt keinen erfolgreichen Lauf.
Integrationen, Dateien, Agentenbau, Einladungen und Routinen sind optionale Folgeschritte.

Mitgliederverwalter können prüfen, ob sie und ein bestehendes Mitglied einen gemeinsamen veröffentlichten Agenten ausführen können. Die Vorschau liefert nur diese Antwort, keine privaten Agentennamen, und ruft kein Modell auf. Sie bestätigt nicht die Erreichbarkeit des Anbieters. Einladungen von einer Loopback-Adresse sind in diesem Start gesperrt; verwenden Sie eine für den Empfänger erreichbare Serveradresse.

Abgeschlossene Chat-Turns zeigen den vor einer Agentenfrage gelieferten Text neben der abschließenden Antwort, auch nach Ablehnung der Frage oder Fortsetzung des Runs. Tool-Ergebnisse und Überlegungen bleiben im aufklappbaren Arbeitsverlauf. Dies gilt für gespeicherte und geteilte Chats; die Textlänge entscheidet nicht über die Einordnung.

Der Run-Verlauf unterscheidet die anfragende Person vom Herausgeber, dessen Berechtigung eine externe Anfrage zulässt. Nicht verknüpfte Kanalabsender erscheinen auf Desktop und Mobilgeräten als ausdrücklich unbestätigte Chat-Konten; anonyme Anfragen erhalten keine erfundene Mitgliedsidentität. Die Run-API behält `user_id` als Berechtigungskontext und ergänzt `initiated_by_publisher_fallback` und `asked_in_chat` für eine korrekte Zuordnung. Die Anzeige verknüpft keine Konten und gewährt keinen Zugriff auf persönliche Verbindungen des Herausgebers.

Die Zeitraumwahl steht neben den Dashboard-Ansichten. Zuletzt erstellte Visualisierungen bevorzugen gespeicherte Vorschaubilder. Fehlt eines, wird die Zeichnung für ihren Besitzer rekonstruiert und in einem isolierten Rahmen gerendert, sobald sich die Kachel dem sichtbaren Bereich nähert. Dafür ist kein Browser auf dem Server erforderlich.

Die Suche öffnest du über die Lupe neben dem Schalter zum Einklappen der Seitenleiste; das Tastenkürzel bleibt verfügbar. Auf dem Desktop hat der Arbeitsbereich einen abgerundeten Rahmen neben der Seitenleiste. Galerien zeigen Ressourcenkarten direkt auf der Seite.

Der Agenteneditor hebt Test, Im Chat öffnen und Veröffentlichen hervor; Im Chat öffnen und das Fortsetzen des Gesprächs erscheinen, sobald der Agent veröffentlicht ist. Weitere Aktionen enthält Teilen, die Übersichtskarte, das Fortsetzen des Gesprächs und Export. Aktivität vereint Zeitraum, Filter, Spaltenauswahl und Export in einer Leiste. Spalten können Autor, Oberfläche, Modell und Tokenanzahl anzeigen; Kosten, Dauer und Startzeit bleiben in der Haupttabelle.

Am Desktop benennen Tabs die Ziele. Am Telefon beschreibt das Abschnittsmenü jedes Ziel vor dem Öffnen. Einstellungsabschnitte sind gerahmte Karten; destruktive Aktionen behalten ihren Warnrahmen. Im Chat steht der Projektkontext über dem Eingabefeld, die Nutzung findest du in den Chat-Einstellungen. Navigation erhält das gemeinsame Layout ohne Ausblenden der Inhalte.

Gruppen der Seitenleiste öffnen und schließen sich fließend, ebenso die Gruppen der Chatliste und ihr Bereich Agenten. Wird die Navigation oder die Chatliste ein- oder ausgeklappt, gleitet sie auf ihre neue Breite, und das Datei-, Browser- oder Computer-Panel eines Chats gleitet beim Öffnen herein. Verborgene Ziele erhalten keinen Fokus; beim Einklappen bleibt das aktuelle Ziel sichtbar. Animationen beachten deine Darstellungseinstellungen; bei reduzierter Bewegung bleiben diese Bedienelemente statisch.

Öffnen Sie **Einstellungen → Profil → Erscheinungsbild → Graustufen**. Im hellen und dunklen Modus ist **Sanft** voreingestellt. Sie können auch **Tief**, **Kontrast** oder **Klassisch** wählen. **Klassisch** stellt die ursprünglichen Farben wieder her. Beim Stil **Standard** ändern sich auch Hintergrund, Seitenleiste und Bereiche. Andere Stile behalten ihre eigenen Hintergrundfarben. Sie können die Graustufen auch unter **Erscheinungsbild** im Kontomenü ändern. Der Browser oder die App speichert Ihre Auswahl auf diesem Gerät.

Wählen Sie im Kontomenü unter **Erscheinungsbild** oder unter **Einstellungen → Profil → Erscheinungsbild** die **Schrift für Antworten**. Für die Antworten des Agenten, seine Schritte und Tabellen ist **Inter** voreingestellt. Wählen Sie **Serifen** oder **Mono**, um die Antworten des Agenten im offenen Chat in dieser Schrift zu lesen. Der Browser speichert Ihre Auswahl auf diesem Gerät. Codeblöcke und Berichte behalten ihre eigene Schrift.

**Lesen und Schreiben**, unter **Erscheinungsbild** in denselben Einstellungen, enthält drei weitere Optionen für dieses Gerät. **Textgröße** macht den Chat kleiner oder größer. Ist **Enter sendet die Nachricht** ausgeschaltet, beginnt Enter eine neue Zeile und Strg+Enter (⌘+Enter auf dem Mac) sendet. Ist **Der Antwort beim Schreiben folgen** ausgeschaltet, bleibt der Chat am Anfang einer langen Antwort und Sie scrollen selbst.

**API & MCP** öffnet mit den **MCP-Clients**; **API-Schlüssel** ist der zweite Tab, und `?access=api` führt direkt dorthin. Die mobile Einrichtung ist unter **Konto und Sicherheit** verlinkt. Unter **Admin → Benutzer** zeigt die **Übersicht** Organisationen, Sitzungen und letzte Unterhaltungen. Unter **Kontoaktionen** stehen das Zurücksetzen des Passworts und Zugriffsänderungen mit einer Erklärung der Folgen. Das Profil ist eine Spalte von Karten - Identität, Agentenkontext, Erscheinungsbild, Chat-Startseite, Chat- und Coding-Konten und persönliche Modellschlüssel -, deren Formulare eine Speicherleiste teilen. Das Vergessen dessen, was Agenten über Sie wissen, steht unter dem Löschen des Kontos in **Konto und Sicherheit**. Listen füllen die verfügbare Höhe. Organisationen und Gruppen öffnen über **Organisationen verwalten** im Workspace-Wechsler statt über doppelte Sidebar-Einträge. Leere Seiten, Listen und Tabellen teilen dieselbe Illustration. Directory wartet auf Berechtigungen und Daten, bevor es eine einzelne Aktion zum Erstellen einer Zuordnung zeigt.

Persönliche Einstellungen haben keinen eigenen Assistant-Tab mehr. Seitenhinweise stehen unter **Konto und Sicherheit** (Account & security); die alte URL `/settings/assistant` leitet dorthin weiter. **Inbox-Einstellungen** (Inbox preferences) enthält den persönlichen Schalter für die Zustellung nächtlicher Vorschläge. Verlauf und Wiederherstellung bleiben im Inbox. Organisationsmodelle, Budgets, Speicherpflege und Voice bleiben unter **KI und Dienste**. Formularbeschriftungen haben eine gemeinsame Mindestzeilenhöhe, auch mit Inline-Hilfe. Standard-Eingaben und Auswahllisten sind gleich hoch; bei groben Zeigegeräten sind die Berührungsflächen größer. Kompakte Tabellenfilter behalten ihre eigene Größe. Die MCP-Einrichtung besitzt einen eigenen Rahmen statt eines zweiten umschließenden Containers.

Die Modellauswahl wird direkt und ohne Erfolgsmeldung übernommen. **Zurück zum Modell des Agenten** entfernt die Auswahl für dieses Gespräch. Beim ersten Start zeigt **My subscription** jeden Dienst als Kachel mit direktem **Verbinden**; das Mitgliedergespräch hat keinen Abonnementschritt. **Settings → Subscriptions** zeigt eine Zeile je Konto mit Suche, Seitennavigation und gemeldeten Nutzungslimits; fehlende Daten werden ausdrücklich gekennzeichnet.

Die Deployment- und Organisationsphase haben drei Layouts, die sich unter `/onboarding?variant=conversation`, `?variant=studio` und `?variant=launchpad` vergleichen lassen: eine Gesprächsspalte, ein Studio mit seitlicher Navigation und ein breites Launchpad. Sie nutzen dieselben Formulare, Berechtigungen und Speichervorgänge. Der erste Start des Administrators und der Start eines Mitglieds sehen unabhängig vom Parameter gleich aus. Der Designwechsel behält den aktuellen Schritt und Entwürfe in eingebundenen Formularen. Anleitungstexte erscheinen schrittweise; Screenreader erhalten die vollständige Nachricht und bei reduzierter Bewegung bleibt der Text statisch.

Der erste Start und diese Layouts verbinden ein Modell über den normalen Anbieterkatalog, vorhandene Vault-Schlüssel und Verbindungsformulare und zeigen danach den bestehenden MCP-Katalog mit persönlichen und gemeinsamen Konten. Mitglieder ohne Berechtigung zum Verwalten von Verbindungen verwenden das mit dem Agenten veröffentlichte Modell. Ein Startagent ohne eigenes Modell kann die gespeicherte Modellauswahl der Person verwenden. Eine MCP-Verbindung bindet Werkzeuge nicht an alle Agenten.

Unter **AI & services → Einrichtung für Mitglieder** können Organisationsadmins **Modelle** und **Erste Aufgabe** für eingeladene Mitglieder ausblenden und einen veröffentlichten, freigegebenen Agenten für den Chat nach der Einrichtung auswählen. Mitglieder sehen ihn, wenn sie Zugriff haben. Im Mitgliedergespräch entfällt die Einrichtung von Werkzeugen bereits. Wenn **Modelle** ausgeblendet ist, verwendet der AgenticOS-Startagent das Standardmodell für Chats, sofern er kein Modell veröffentlicht hat.

Administratoren können Team- und Bereitstellungseinstellungen prüfen oder direkt zu AgenticOS wechseln, und zum Architect, wo die Organisation ihn eingeschaltet hat. Beim Öffnen wird keine KI-Anfrage gesendet; nicht verfügbare Agenten behalten ihre Einrichtungshinweise.

Studio ist das Standardlayout dieser Phasen - geöffnet aus dem Posteingang oder von einem Organisationsadministrator -, und die anderen Layouts bleiben über Vorschauparameter erreichbar. Studio zeigt eine Formularspalte und eine kompakte Navigation ohne wiederholte dekorative Figuren. Das Aussehen lässt sich in einem Karussell der tatsächlichen Avatarfarben des Kontos wählen: Blättern speichert nichts, erst die Auswahl nutzt den bisherigen Kontospeicher. Bewegung respektiert die Einstellungen der App und des Betriebssystems.

Studio behält Überschrift und untere Aktionen beim Schrittwechsel an ihrer Position. Die Avatar-Galerie rastet nach Ziehen oder Blättern mit den Pfeiltasten auf einer mittigen Vorschau ein; erst die Auswahl speichert sie. Reduzierte Bewegung deaktiviert Federbewegung und Schrittübergänge. An eine unvollständige Einrichtung erinnern der Posteingang und ein neuer Chat, ohne Banner über dem Arbeitsbereich.

Neue Konten öffnen `/onboarding` nach der Passwortregistrierung oder der ersten OAuth- oder Verzeichnisanmeldung, auch bei Registrierung über eine Einladung. Hier lassen sich auch Einladungen prüfen und annehmen. Der Beitritt bleibt eine ausdrückliche Entscheidung. Die Sprache wird im Konto gespeichert und über `{{language}}` sowie das Personenbriefing an Agenten übergeben. Sie ist ein Rückfall für die Antwortsprache, keine Pflicht, jede Nachricht in der Oberflächensprache zu beantworten.

**API key** zeigt zuerst einen gehosteten Anbieter, dann dessen Verbindung und Modell; **Local model** bietet Ollama oder einen LiteLLM-Proxy im eigenen Netzwerk an. Werkzeuge beginnen mit vorgeschlagenen Diensten; **Alle Dienste durchsuchen** öffnet den vollständigen MCP-Katalog.

Wenn ein Agent eine Frage stellt, bleiben seine Karte und der normale Editor gemeinsam sichtbar. Der Editor behält Entwurf und Anhänge; neue Nachrichten warten in der Warteschlange, während Sie über die Karte antworten. Das Stoppen einer Antwort pausiert wartende Nachrichten bis zum ausdrücklichen Fortsetzen. Ein regulärer Abschluss verarbeitet die Warteschlange weiter.

## Flache Liste der letzten Chats { #flat-recent-chat-list }

Der Chats-Kopf bietet **Neueste Aktivität zuerst (flache Liste)**. Projektchats und gewöhnliche Chats erscheinen nach letzter Aktivität in einer Liste, ohne Überschriften für Projekte, ungelesene Chats oder Favoriten. Favoriten behalten ihre Sterne, werden aber nicht vor neueren Aktivitäten angeheftet. Die Paginierung verwendet diese Reihenfolge auf dem Server, sodass alte Favoriten aktuelle Chats nicht von der ersten Seite verdrängen. Bestehende Agenten-, Archiv- und API-Filter bleiben wirksam. Die Auswahl wird in diesem Browser für jeden angemeldeten Benutzer separat gespeichert; **Chats nach Projekt gruppieren** stellt die standardmäßige Gruppierung wieder her.

## Live-Browser und Desktop { #live-environments }

Die Browser-Leiste verwendet ein Symbol für die Eingabesteuerung mit Tooltip und gedrücktem Zustand. Reines Zuschauen zeigt keine sichtbare Statusbeschriftung. Kompakte Links besuchter Seiten stehen gemeinsam am linken Rand und brechen bei Bedarf um; im Composer bleibt Workspace direkt neben dem Agenten.

Im eigenen privaten Chat führt das Panel Browser und Desktop über den Dateien auf. Browser und Desktop sind verfügbar, wenn der ausgewählte veröffentlichte Agent die Capability aktiviert und Sie ihn ausführen dürfen. Ein leerer Projektchat lässt sich ohne Nachricht oder Modellaufruf erstellen. Das Öffnen des Panels stellt keine Umgebung bereit; erst **Umgebung öffnen** (Open environment) startet sie ausdrücklich. Ein gekoppelter lokaler Computer nutzt dasselbe Desktop-Panel: der Live-Bildschirm bleibt neben dem Chat, mit **Übernehmen** und **Zurückgeben**, und das Panel sagt, wenn der Bildschirm startet, getrennt oder nicht verfügbar ist.

Browser zeigt zusätzlich eine Zeile tatsächlich geöffneter Seiten, getrennt von den Workspace-Ansichten. Die Auswahl bewahrt Formulare und JavaScript-Zustand der Seite. Die Liste enthält höchstens acht aktive registrierte Ziele dieses Gesprächs; historische Links und fremde Browserkontexte werden nicht zu Tabs. Metadaten werden über den bestehenden Stream innerhalb von fünf Sekunden aktualisiert. Eine ruhende Seite lässt sich ohne Take over wechseln; Agentensteuerung oder die Eingabelease einer anderen Person verhindern die Auswahl. Vor der Anzeige und Eingabe wartet der Bildschirm auf ein frisches Bild der ausgewählten Seite.

Die Symbolleiste am Rand bündelt verfügbare Ansichten neben dem Live-Bild. **Umgebungsoptionen** enthält die Laufzeitregel, **Verfügbarkeit prüfen** und **Umgebung beenden**. Das Beenden erfordert eine Bestätigung. Öffnen und Prüfen zeigen Fortschritt oder eine kontrollierte Ablehnung. Eine ausgeblendete Ansicht bleibt mit ihrem Adressentwurf gemountet. Der Wechsel zwischen Browser, Desktop und Files behält einen bereits geöffneten Stream und sein Bild bei; die Vorschau wird weder geleert noch erneut verbunden.

Beim Ansichtswechsel wird die manuelle Eingabesteuerung zurückgegeben, während die passive Ansicht erhalten bleibt. Das Schließen des gesamten Workspace trennt seine Streams. Ein Wechsel von Konto, Organisation, Gespräch, Agent, Ausführungsziel oder Umgebung trennt ebenfalls die alte Ansicht. Bei einer tatsächlichen Wiederverbindung bleibt das gespeicherte Bild bis zur aktuellen Bereitschaft verborgen. Diese Ansichtswechsel ändern die Leerlaufregel der Umgebung nicht.

Eine Umgebung mit Run-Laufzeit endet nach einem Agenten-Run, der sie tatsächlich verwendet; eine andere Nachricht beendet keine unbenutzte, manuell geöffnete Umgebung.

Im Unterhaltungsmodus übernimmt der nächste berechtigte private Webchat-Turn dasselbe Live-Browserziel oder dieselbe Desktop-Referenz des Anbieters, einschließlich ungespeicherter Formulare und JavaScript-Zustand. Es wird kein neuer Browser mit kopierten URLs oder Cookies aufgebaut. Geht die ursprüngliche Ressource oder ihr Eigentümer verloren, meldet das Panel den Ablauf. Eine physische Oberfläche hat jeweils einen steuernden Akteur; während der Agent steuert, sind manuelle Eingaben gesperrt. Das gewählte Ausführungsziel Agent/Projekt wird bei Lesen, Start, End und Streaming mitgeführt; eine geänderte Auswahl zeigt die alte Umgebung nicht als neues Ziel.

Konfiguration und Fehlerverhalten stehen unter [Sitzungslaufzeiten](sandbox.de.md#conversation-environments).

Browserkontexte sind je Eigentümer und Unterhaltung isoliert. Ein Desktop folgt dagegen dem konfigurierten Workspace- oder Projektumfang: Ein agentenweiter oder sonst gemeinsam genutzter Executor besitzt eine gemeinsame physische Oberfläche. Die Steuerungslease serialisiert Eingaben und macht den Desktop nicht privat. Das Eigentümermenü schützt die Anbindung dieser Chatansicht, nicht den Bildschirminhalt eines bewusst gemeinsam genutzten Executors.

Delegierte behalten eigene Aktivitätsansichten für Browser und Desktop. Ein Delegierter, der denselben Remote-Desktop nutzt, muss dessen physische Steuerung vor dem Start oder der Bedienung übernehmen; eine andere aktive Steuerung verhindert den Start. Ein unabhängiger Browser eines Delegierten wird niemals durch die gespeicherte Umgebung des Hauptagenten ersetzt.

## Bedienelemente in schmalen Chats und auf Telefonen { #narrow-chat-controls }

Im Hauptchat wählt der Agenten-Chip den Agenten. Die Schaltfläche **Modell** (Model) neben dem Schild nennt das Modell und öffnet die Modellbibliothek; in einem schmalen Chat zeigt sie nur das Logo des Modells. Ein Ring um Senden füllt sich mit der Kontextnutzung des Gesprächs und wird nahe einem Limit bernsteinfarben und am Limit dunkel.

**Chat-Steuerung** (Chat controls, ⋯) beginnt mit den Aktionen des offenen Gesprächs (teilen, umbenennen, Favorit, archivieren, löschen), danach lokale Werkzeuge, Benachrichtigungen und eine eingeklappte Zeile **Verbrauch** (Usage), die den Kontextanteil und die Kosten des Gesprächs zeigt und aufgeklappt alle Werte. Auf Telefonen schwebt es neben Files über dem Gespräch, sodass keine dieser Aktionen die Gesprächsliste braucht. Anhänge, Agent, Freigabemodus und Senden bleiben in einer Zeile. Auf Telefonen steht die Anbieterauswahl über der Modellliste, sodass die gesamte Breite für Modellnamen verfügbar bleibt.

Auf dem Telefon zeigt das Chatmenü direkt den Arbeitsbereich, Teilen und den Status, soweit verfügbar. Unter **Weitere Aktionen** findest du Umbenennen, Favoriten, Archivieren und Löschen. **Einstellungen** enthält Werkzeuge, Verbindungen, Benachrichtigungen und gespeicherte Freigaben. Der Nutzungsabschnitt zeigt Kontext und Kosten.

Auf Telefonen befinden sich Dashboard-Layouts und Anpassung unter **Weitere Seitenaktionen**. Die Tabellensuche teilt sich eine Zeile mit kompakten Schaltflächen für Filter, Sortierung und Ansichtseinstellungen; **Gruppieren nach** steht in den Ansichtseinstellungen. Onboarding-Aktionen verwenden kurze mobile Beschriftungen und behalten ihre vollständigen zugänglichen Namen. Projektverfolgungsdialoge lassen Platz um fokussierte Felder, damit deren Fokusrahmen sichtbar bleiben.
