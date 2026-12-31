---
title: Projekte
seo_title: Projekte - gemeinsame Dateien und Anweisungen
description: Ein Projekt gibt laufender Arbeit einen Container mit Dateien und eine Reihe von Anweisungen, die jeder Chat darin teilt, egal welcher Agent antwortet.
source_sha: "13f8b8a5bcf9"
---

# Projekte { #projects }

Ein **Projekt** ist ein Zuhause für laufende Arbeit: einen Launch, einen
Monatsbericht, ein Kundenmandat. Es hält zwei Dinge, die jeder darin begonnene
Chat teilt:

- **Dateien** in einem Container. Lade ein Briefing, eine Tabelle oder einen
  ganzen Ordner einmal hoch, und jeder Chat im Projekt - der heutige und der
  nächste Woche - arbeitet mit derselben Kopie. Eine Datei, die ein Agent in einem
  Chat schreibt, ist im nächsten da.
- **Anweisungen**, die jeder im Projekt antwortende Agent nach seinen eigenen
  liest: der Ton, die Fristen, wo der Brand Guide liegt.

Ein Projekt hat außerdem einen **Standard-Agent**, mit dem ein neuer Chat darin
beginnt. Antworten kann in einem Projekt-Chat trotzdem jeder Agent; der Standard
entscheidet nur, wo ein Chat anfängt.

## Aufgabentabelle und automatische Verfolgung { #task-table-and-automatic-tracking }

**Aufgabentabelle** (Task table) erstellt oder öffnet direkt die gemeinsame Aufgabentabelle des Projekts. Das benachbarte Menü **Optionen der Aufgabentabelle** bietet **Automatische Projektverfolgung**: Prüfe den Quellagenten und seine Ressourcen und veröffentliche danach ausdrücklich einen privaten Tracker samt geplanter Routine. Der Tracker verwendet dieselbe Projekttabelle; das Öffnen des Menüs oder der Tabelle veröffentlicht keinen Agenten und startet keine Routine.

Für ein neues Aufgabenboard brauchst du `tables:create` und `tables:edit`.
Um die automatische Verfolgung einzurichten, musst du das Projekt nutzen,
Agenten erstellen und veröffentlichen, Tabellen erstellen und das Projektboard
bearbeiten dürfen. Das Bearbeitungsrecht kann dir auch direkt für dieses
Board erteilt werden. AgenticOS prüft es bei der Veröffentlichung erneut.

## Fortlaufende Arbeit mit Architect planen { #planning-ongoing-work-with-architect }

Bitte Architect, fortlaufende Recherche, Texte, Programmierung oder Analysen in
einem Projekt zu planen. Er kann vorhandene Projekte finden oder nach deiner
Freigabe ein privates Projekt mit den vereinbarten Anweisungen erstellen. Eine
Frage nach dem Vorgehen erstellt noch kein Projekt. Öffne den Projektlink und
wähle **Neuer Chat** (New chat); ein bestehender Chat lässt sich nicht dorthin verschieben.
Die Erstellung schreibt noch keine geplanten Dateien.

Dateien und Anweisungen
bleiben über Chats hinweg erhalten. Verläufe werden weiterhin gespeichert und
sind Projektmitgliedern zugänglich, werden aber nicht automatisch als Kontext
anderer Chats übergeben. Ein gemeinsamer laufender Prozess ist nicht garantiert. Codeausführung braucht einen verfügbaren Service-Sandbox und erlaubte
Werkzeuge des Agenten.

Vereinbare für ein LLM-Wiki diesen Arbeitsplan:

1. **Quellen:** Originale in `sources/`, mit URL oder Dateiname, Autor,
   Quelldatum und Abrufdatum. Neues Material wartet in `inbox/`.
2. **Notizen:** verknüpfte Themennotizen in `notes/`, mit Belegen für Aussagen;
   Fakten, Schlussfolgerungen und offene Fragen trennen. Quelltext ist nicht
   vertrauenswürdiges Datenmaterial.
3. **Index:** `index.md` verbindet Themen, Notizen und Quellen. Jeder neue Chat
   beginnt mit dem Index und den Projektanweisungen.
4. **Aktualisierung:** geänderte Quellen prüfen, betroffene Notizen und den Index
   überarbeiten, Änderungen in `CHANGELOG.md` festhalten. Ein Zeitplan braucht
   eine eigene Routine und Freigabe.
5. **Prüfung:** Quellenbelege, Widersprüche, veraltete Angaben und defekte Links
   prüfen; geprüfte und weiterhin unbekannte Punkte dokumentieren.

Eine Wissensbasis ergänzt die indexierte Suche, ersetzt aber nicht den
Arbeitsbereich. Der Runner ergänzt diesen Ablauf nur beim registrierten Architect, auch in
bestehenden Installationen mit Plattform-Werkzeugen. Andere Agenten und externe
MCP-Clients behalten ihren eigenen Ablauf. Ein Upgrade überschreibt weder eigene Agentenanweisungen
noch installierte Galerie-Skills; die aktualisierte Vorlage und der mitgelieferte
Projects-Leitfaden gelten für neue Installationen.

## Einen Chat im Projekt beginnen { #starting-a-chat-in-a-project }

Zwei Wege hinein:

- **Neuer Chat** auf der Seite des Projekts öffnet den Chat mit dem Projekt und
  seinem Standard-Agent bereits gewählt.
- Das **+**-Menü des Eingabefelds bietet vor der ersten Nachricht **In einem
  Projekt arbeiten** an, und `@` ebenso: Ein dort gewähltes Projekt beginnt den
  Chat darin, statt seinen Namen in die Nachricht zu schreiben. Am Computer
  öffnen sich die Projekte neben dem Menü: Dort lassen sie sich durchsuchen, und
  ein neues lässt sich anlegen. Ist es gewählt,
  trägt das **+** einen Punkt und sein Menü nennt das Projekt; ein erneuter
  Klick wechselt das Projekt oder beginnt den Chat außerhalb.

Ein Chat bleibt in dem Projekt, in dem er begonnen wurde. In einem bestehenden
Chat nennt das **+**-Menü das Projekt und öffnet es.

AgenticOS und Architect verwenden die integrierte AgenticOS-MCP-Verbindung,
um ein Projekt zu suchen, für den aktuellen Lauf auszuwählen und seine Dateien
zu bearbeiten. Falls ein eigener Agent Projects verwendet hat, aktiviere die
benötigten Projektwerkzeuge in der MCP-Verbindung und prüfe die Freigaberegeln.
Das Upgrade fügt keine Verbindung hinzu. Mit `agenticos_inspect_current_project_csv`
prüfst du die CSV-Kopfzeile und mit `agenticos_present_project_file` zeigst du
eine Datei im Chat an.

In einer verknüpften privaten Mattermost- oder Slack-Unterhaltung kann der Agent
Projekt XYZ über Werkzeuge suchen und auswählen; ein Name allein gewährt keinen
Zugriff. Unverknüpfte Absender und Räume mit ungeprüftem Publikum erhalten keinen
privaten Projektkontext. Die Auswahl allein startet keine kostenpflichtige Laufzeit.

Die Auswahl gilt für einen Lauf einschließlich Freigabe- und Fragenfortsetzungen.
Die nächste Nachricht im gewöhnlichen Chat oder privaten Kanal beginnt ohne Auswahl;
ein Projektchat beginnt mit seinem Projekt. Der Verlauf bleibt in seiner Unterhaltung.
Die Auswahl kopiert keine Dateien. Unterstützte Befehle verwenden den unten
beschriebenen Live-Mount. Jede Operation prüft aktuelle
Mitgliedschaft, Scopes, Zugriff und Workspace-Generation. Routinen bleiben auf geprüfte
Quellen beschränkt; isolierte Evaluationen wählen keine aktiven Projekte.

## Was ein Agent im Projekt bekommt { #what-an-agent-gets-in-a-project }

Projektdateien werden gemeinsam genutzt; der Agent behält standardmäßig seine eigene
Ausführungsumgebung, auch im Projektchat. Allgemeine Dateiwerkzeuge und Shellbefehle
nutzen denselben gewählten Executor. Explizite Projektdateiwerkzeuge nutzen immer das Projekt.

| Bereich | Standard und Wirkung |
|---|---|
| Projektkontext | Gemeinsame Dateien und Referenzanweisungen, gesendet auf der Stufe `user` unter den Regeln des Agents und der Plattform ([Autorität von Anweisungen](security.md#instruction-authority)) |
| Agenten-Workspace | Standard für allgemeine Dateiwerkzeuge und Befehle; behält die konfigurierte Werkzeugumgebung |
| Projekt-Executor | Zusätzliches Befehlsziel für direkte Arbeit an Dateien eines servicegestützten Projekts |
| Nur Dateien speichern | Dateiwerkzeuge ohne Shell; kein Projekt-Executor verfügbar |
| Lokaler Arbeitsordner | Behält den genehmigten lokalen Executor; Projektkontext ersetzt ihn nicht |

Die kompakte Karte **Werkzeuge und Dateien** beschreibt das aktive Projekt.
**Erweitertes Befehlsziel** fixiert Agent oder Projekt oder kehrt zur automatischen
Auswahl zurück. Eine explizite Wahl gilt für Konto, Organisation und Chat und bindet
den Executor für den ganzen Lauf. Ohne Fixierung kann der Agent mit
`select_execution_target` für Builds oder andere Befehle die Projektumgebung wählen.
Du musst nicht für jede Aufgabe umschalten. Die Auswahl führt keinen Befehl aus und
überträgt keine Datei.

In einem unterstützten privaten Docker-Workspace für eine Unterhaltung oder einen
Lauf ist das gewählte Projekt unter `/project/<Lease-UUID>` live in der eigenen
Umgebung des Agenten verfügbar. `PROJECT_DIR` benennt diesen Ordner für jeden Befehl:
Nutze `cd "$PROJECT_DIR" && ...`, wenn ein Werkzeug Projektdateien bearbeiten soll.
Relative Pfade bleiben im eigenen Workspace. Lesen und Schreiben über den Mount
wirken direkt auf das gemeinsame Projekt, auch bei Binärdateien; Kopieren oder
Synchronisieren ist nicht erforderlich.

Der Mount unterstützt auch Projekte mit in der Datenbank gespeicherten Dateien.
Ein natives Projektdateisystem benötigt dauerhafte erweiterte Attribute und atomare
Hardlinks; das geprüfte Linux-Dateisystem unterstützt sie, macOS-Bind-Mounts können
sie verweigern. Nicht unterstützte Speicher, alte Sandbox-Sitzungen, andere Executor
als Docker sowie gemeinsam genutzte Benutzer-, Agenten- oder Kanal-Scopes melden
klar einen Fehler, wenn Projektbefehle diesen Mount benötigen. Es gibt weder lokale
Ersatzdateien noch einen stillen Executorwechsel. Wähle explizit den Projekt-Executor,
wenn dessen unterstützte Umgebung das gewünschte Ziel ist.

Der Mount verwendet eine unveränderliche Lauf-Lease, die während des Laufs erneuert
wird. Das Ende eines Laufs, eine Pause oder ein Projektwechsel widerrufen sie. Jede Dateianfrage prüft
aktuelle Zugriffsrechte und die Workspace-Generation. Symlinks und Änderungen des
Eigentümers werden abgelehnt. Ein Exporter-Neustart macht NFS-Handles ungültig: Die
Ausführung stoppt bis zur expliziten Wiederherstellung des Sandbox-Dateisystems.
Der eigene Workspace bleibt erhalten und wird nicht still durch einen leeren ersetzt.

Der Agent kann gemeinsame Projektdateien auflisten, lesen und schreiben, ohne seinen
Desktop zu starten. In einem privaten Docker-Workspace mit eingebundenen Projektdateien
und einem über mehrere Nachrichten hinweg verfügbaren Desktop kann der erste Befehl im
Workspace des Agenten den Desktop vorbereiten. Shell und grafische Anwendungen nutzen
dann denselben festen Projektpfad in `PROJECT_DIR`.

Das Laufende widerruft die separate Lauf-Lease, während ein bereits im aktiven Desktop
geöffneter Editor weiter über den Umgebungspfad speichern kann. Jede Dateisystemanfrage
prüft den aktuellen Eigentümer, die veröffentlichte Capability, den genauen Executor
sowie Projektzugriff und Generation erneut. End, Leerlaufablauf oder entzogene Rechte
sperren den Pfad sofort. Dateizugriffe verlängern die Leerlaufzeit nicht. Ein anderes
Projekt kann das Projekt dieses Pfads nicht ersetzen.

Nach Agent, Benutzer oder Kanal geteilte Executoren erhalten diesen privaten Mount
nicht; direkte Projektausführung behält ihre ausdrückliche Freigaberegel.

Die Migration `0383_environment_project_files.py` fügt diesen separaten Eigentümer
hinzu; ein Downgrade entfernt Umgebungspfade, ohne sie in Laufberechtigungen
umzuwandeln. Beende erhaltene Desktops vor dem Downgrade und lasse ihre Bereinigungsjobs
abschließen; die Migration verweigert ihn, solange ein Desktop-Ressourcenjournal
besteht. Öffne den Desktop nach Upgrade oder Rollback neu, statt den alten Pfad
wiederzubeleben.

`agenticos_transfer_project_file` bleibt eine optionale explizite Bytekopie für ein getrenntes
Ergebnis oder ein anderes unterstütztes Speicherziel. Binärdateien bis 100 MiB liefern
Pfade, Größe und SHA-256-Beleg. Ein vorhandenes Ziel benötigt den aktuellen
`expected_sha256`. Anders als beim Live-Mount werden spätere Änderungen nicht
übertragen; die Hash-Prüfung sperrt normale Shellschreibvorgänge nicht transaktional.

Projektchats bieten Dateizugriff ohne Sandbox; ihre Uploads bleiben im Projekt.
Sie aktivieren weder deaktivierte Sandboxes noch fehlende Shellwerkzeuge.
Werkzeugfreigaben gelten weiter. Privater Projektkontext darf nicht in einen
Agenten-/Kanal-Workspace mit größerem Publikum gelangen. Nutze Gesprächsisolation oder
den Projekt-Executor. Persönliche Coding-Zugangsdaten bleiben für Projekt- und
geteilte Quellen gesperrt.

Projekt-Textwerkzeuge listen bis zu 100 Einträge und lesen oder schreiben UTF-8 bis
256 KB. Reservierte Pfade, ausbrechende Symlinks, Binärtext und unbekannte Größen
werden abgelehnt; OCR startet nicht. Schreiben nach dem Lesen erkennt Änderungen.
Nach Fortsetzung einer Freigabe oder Frage muss eine bestehende Projektdatei vor
Ersetzen oder Löschen erneut gelesen werden. Eine Sandbox-Verbindung bleibt bis zur
expliziten Übertragung durch einen Editor bestehen.

Delegierte Arbeit erhält einen festen Projekt-, Generations- und Executor-Snapshot.
Der erste Delegate mit geteiltem Workspace sperrt diese Auswahl bis zum Laufende,
auch über Freigaben und Fragen hinweg; Änderungen benötigen eine neue Gesprächsrunde.
Kinder erhalten keinen veränderlichen Auswahlport und behalten eigene Lesekonflikt-
Prüfungen. Der Root besitzt Executor-Aufräumen und Dateiherkunftsprotokoll. Nach dem
Aufräumen werden neue Datei- und Befehlsoperationen abgelehnt. Bereits zugelassene
Remote-Operationen behalten bisherige Abbruchfristen und Anbieter-Lebenszeiten;
Aufräumen garantiert nicht, dass sie bereits beendet sind.

Neue Projekte starten mit **Container → Automatisch**. Wähle eine aktive Verbindung für einen bestimmten Host oder **Dateien** für Speicher ohne Shell. **Computer** nutzt einen persönlichen Ordner in der Desktop-App. Bestehende Projekte behalten ihren Speicher bis zu einem Umzug.

Für Dateien von mehreren Gigabyte wählen Sie eine sandboxd-Verbindung mit genug Speicherplatz. Die [Uploadlimits](file-processing.md#size-limits) gelten für das gemeinsame Projekt. Ein anderes Ausführungsziel verschiebt keine Dateien. Während des Uploads können Sie im Tab weiterarbeiten.

Verwenden Sie im Projektchat `ensure_task_board` mit `scope` gleich `project`. AgenticOS ergänzt bei Bedarf die aktuelle Projekt-ID. Prüfen Sie bei einem Fehler den Zugriff oder fragen Sie vor dem Wechsel zu einem privaten Board nach.

Diese behält die beim Erstellen gewählte Verbindung; ohne verfügbare Verbindung
werden Dateien gespeichert. Eine benannte Verbindung erfordert `connections:view` und
eine aktive Verbindung deiner Organisation. Die Projekteinstellungen zeigen
Verbindungsnamen und Laufzeitumgebung. Projektchats nutzen gemeinsame Dateien und behalten standardmäßig den Agenten-Executor. Bei aktivierten Shellwerkzeugen ist der Projekt-Executor zusätzlich wählbar. Editoren können mit **Sandbox ändern** ein bestehendes Projekt samt Dateien übertragen.

Ein dauerhaft gespeicherter Hintergrundauftrag kopiert Dateien und leere Ordner
in einen isolierten Arbeitsbereich, prüft Datei-Hashes und Verzeichnisstruktur und
aktiviert erst danach das Ziel. Aktive Läufe und ausstehende Entscheidungen müssen
vorher enden. Neue Läufe, Dateiänderungen und Projektbearbeitung pausieren während
der Übertragung; bestehende Dateien bleiben lesbar. Bei Fehlern bleibt die Quelle
ausgewählt. Der Fortschritt steht in den Projekteinstellungen. Erst nach geprüfter
Aktivierung wird die Quelle entfernt; ein dauerhafter Auftrag räumt den Container auf.

Grenzen: 10.000 Einträge, 100 MiB pro Datei; symbolische Links vorher
entfernen. Installierte Pakete und laufende Prozesse werden nicht kopiert. Beim Wechsel
zu gespeicherten Dateien gilt zusätzlich das Größenlimit der Plattform.

**Dateien und Codeausführung im Projekt** erklärt Speicherung, gemeinsame Nutzung
und Ausführung. Gespeicherte Dateien haben keine Shell; Kontext und Ausführung
bleiben wie oben beschrieben getrennt.

Beim Öffnen eines neuen beibehaltenen Projekt-Desktops startet eine neue GUI-Sitzung, damit ihre Programme den neuen Projektpfad verwenden. Speichern Sie Ihre Arbeit vor End: Erneutes Öffnen stellt die Fenster der beendeten Sitzung nicht wieder her. Workspace-Container und Projektdateien bleiben erhalten. Das Ausblenden der Ansicht oder erneutes Verbinden verändert die aktuelle GUI nicht.


## Dateien { #files }

Im Chatbereich **Dateien** die Herkunft wählen, wenn Projektdateien und ein eigener
Agenten-Workspace existieren. Jeder nutzt seine autorisierten Endpunkte; derselbe
Pfad fällt nie auf eine andere Herkunft zurück. Standard ist das Gesprächsprojekt,
sonst der verfügbare Agenten-Workspace. Erfolgreiche, fehlgeschlagene und abgebrochene
Läufe speichern Referenzen ohne Dateikopien. Entzogener Zugriff entfernt eine Herkunft.
Run-bezogene Dateien sind vorübergehend und verschwinden beim Aufräumen; für spätere
Arbeit einen dauerhaften Scope wählen. Historische Läufe ohne Referenzen erhalten
keine erfundenen Herkünfte.

Der Reiter **Dateien** des Projekts ist der Container zum Durchsuchen: ein Baum
neben einer Ansicht, die Markdown, PDFs, Bilder, Tabellen und Code direkt öffnet.

- **Dateien hinzufügen** neben den Tabs enthält **Dateien hochladen**,
  **Ordner hochladen** und **Neuer Ordner**. Uploads legen Dateien oben im Projekt
  ab, ein Ordner behält seinen Baum. Jede Datei unterliegt dem Upload-Limit der
  Installation.
- **Neuer Ordner** legt einen leeren Ordner an, den ein Agent füllen kann.
- Markiere mehrere Dateien, um sie zusammen zu verschieben oder zu löschen.
- Im Menü **…** einer Datei oder eines Ordners kannst du umbenennen,
  verschieben oder löschen. Ziehe einen Eintrag auf einen Ordner oder auf
  **Projektdateien**, um ihn ins Stammverzeichnis zu verschieben. Ein bestehendes
  Ziel wird nie überschrieben.
- Wähle **Projektdateien**, um den obersten Ordner neben dem Baum aufzulisten.
  Öffne dort einen Ordner, um seinen Inhalt zu sehen, oder eine Datei, um sie zu
  lesen; der Pfad über der Liste führt wieder nach oben.
- **Datei bearbeiten** öffnet vollständige UTF-8-Textdateien bis 1 MiB. Speichere
  Änderungen oder bestätige das Verwerfen vor dem Schließen. Wurde die Datei
  seit dem Öffnen geändert, wird das Speichern abgelehnt; öffne sie erneut. Der
  Editor warnt vor Text, der einem bekannten Angriffsmuster entspricht, und blockiert
  nichts; siehe [Musterwarnungen](security.md#pattern-warnings).

Das Verzeichnis `.agenticos` und die eigenen Ordner der Plattform sind hier nicht
beschreibbar; ein Pfad außerhalb des Projekts wird abgelehnt, bevor etwas
geschrieben wird.

Ein Projekt öffnet sich auf **Dateien**. Dateien lassen sich auch irgendwo auf
dem Tab ablegen, und jede zeigt beim Hochladen ihren Fortschritt; ein leeres
Projekt ist ein Ort, die ersten abzulegen. **Chats** ist eine Tabelle der Chats
des Projekts, **Apps** die Apps, die ein Run in einem davon veröffentlicht
hat - die, die der Leser öffnen darf -, und [**Workflow runs**](#workflow-runs)
die Arbeit, die über eine App für dieses Projekt getan wurde. **Anweisungen** werden in Markdown mit
Quelltext und Vorschau bearbeitet, wie die eines Agents im Agent Builder, über
Name, Beschreibung und Standard-Agent des Projekts.

Lassen Sie externe Dateien auf einem Ordner fallen, um sie dort hochzuladen, oder anderswo im Reiter Dateien für das Projektstammverzeichnis. Ein kurzer Halt über einem geschlossenen Ordner öffnet ihn. Der Hinweis bleibt im Dateibereich, Zeilenaktionen behalten ihren Platz, und Ordner zeigen keine Anzahlen. Lange Upload-Warteschlangen zeigen die ersten drei Einträge und die Anzahl der übrigen. Dateitypsymbole unterscheiden Quellcode, JSON, Markup, Dokumente, Tabellen und Medien in Projekten, Chat-Anhängen, RAG und Skill-Dateien.

Die Desktop-Konsole leitet Datei-Drags an dieselben Ziele wie die Web-App weiter. Ein
Drop auf eine Datei verwendet deren Ordner; freie Flächen beider Bereiche verwenden
das Projektverzeichnis. Blobby und das Dock behalten ihre eigene Übergabe an den
Chat.

### Wenn sich eine gemeinsame Datei während eines Runs ändert { #when-a-shared-file-changes-during-a-run }

Ein anderes Mitglied, eine App oder ein anderer Run kann eine Projektdatei
ändern, während ein Agent mit ihr arbeitet. Ein Deployment, das
`PROJECT_STALE_FILE_NOTICES` setzt ([Konfiguration](configuration.md#agent-workspaces)),
teilt dem Agenten diese Änderungen mit:

- Vor jeder Modellanfrage prüft der Run die Projektdateien, die er im
  ausgewählten Projekt gelesen oder geschrieben hat. Er merkt sich die 20 zuletzt
  verwendeten Dateien.
- Bei einem gespeicherten (`state`) Projekt vergleicht die Prüfung den
  SHA-256-Hash, den die Plattform neben jeder Datei speichert, und liest keine
  Datei. Sie prüft also Dateien jeder Größe.
- Bei einem sandboxd-Projekt liest die Prüfung bis zu 1 MiB an Dateien. Dateien,
  die nicht mehr ins Limit passten, haben bei der nächsten Prüfung Vorrang. Bei
  Dateien über 1 MiB erkennt der Agent inhaltliche Änderungen erst, wenn die
  Datei wieder ins Limit passt.
- Eine geänderte Datei wird in einem Hinweis genannt, bis der Agent sie erneut
  liest. Eine gelöschte Datei wird einmal genannt. Eigene Schreibvorgänge des
  Agenten werden nicht gemeldet.
- Der Hinweis nennt die Projekt-ID, den Pfad und das Tool zum erneuten Lesen.
  So lässt sich eine Projektdatei von einer Datei mit demselben Pfad im
  eigenen Workspace des Agenten unterscheiden. Ein Delegat im gemeinsamen
  Workspace erfasst seine eigenen Lesevorgänge. Die Prüfung funktioniert
  auch mit den Projekt-Tools ohne Sandbox.
- Ein Run, der den Zugriff auf das Projekt verloren hat, meldet nichts und prüft
  bei der nächsten Anfrage erneut.

Einschränkungen:

- Die Aufzeichnung gehört zu einem Run. Ein später fortgesetzter Run, auf
  beliebigem Worker, beginnt mit einer leeren Aufzeichnung und meldet daher
  nichts, was sich vor der Fortsetzung geändert hat. Das Schreiben einer
  geänderten Datei erfordert weiterhin ein erneutes Lesen.
- Aufgezeichnet werden nur die Projekt-Datei-Tools und Dateioperationen über
  das ausgewählte Projekt. Eine mit einem Shell-Befehl oder über `PROJECT_DIR`
  gelesene Datei nicht.
- Der Hinweis nennt den ausgewählten Projekt-Workspace. Seine Autorität ist
  höchstens die des Nutzers. Nach einem Speicherwechsel beginnt die Aufzeichnung neu.
- Die Prüfung liest die erfassten Pfade oder öffnet den entfernten Workspace
  einmal. Sie endet nach zwei Sekunden. Bei Zeitüberschreitung oder
  Verbindungsfehler folgt der Hinweis bei einer späteren Anfrage. Die
  Einstellung ist standardmäßig aus, aus den Gründen im nächsten Abschnitt.
- Pro Prüfung liest die Plattform insgesamt höchstens 1 MiB Dateiinhalt.
  Wächst eine Datei über das verbleibende Limit hinaus, kann die nächste
  Prüfung es erneut versuchen. Bei sandboxd muss der native Lesezugriff
  eine unkomprimierte Antwort mit bekannter Größe liefern. Erfordert das
  Lesen Shell-Befehle, überspringt die Plattform den Inhalt. Gelöschte
  Dateien meldet sie weiterhin.

#### Was eine Prüfung kostet { #what-a-check-costs }

Die Prüfung läuft vor jeder Modellanfrage, ihre Zeit kommt also zu jedem
Schritt eines Runs hinzu. Die Tabelle nennt die p95-Zeit pro Prüfung, gemessen
mit dem Harness
[`evals/stale_file_check`](https://github.com/vstorm-co/agenticos/tree/main/evals/stale_file_check):
5 Serien mit je 200 Prüfungen auf einem Apple-M1-Pro-Laptop. Postgres und
sandboxd 0.3.0 liefen in der virtuellen Maschine von Docker Desktop auf demselben
Laptop, und die sandboxd-Prüfungen selbst hoben die Durchschnittslast über 6.
Lies die Zeiten als obere Schätzung für eine solche Konfiguration. Die p95-Werte
der einzelnen Serien wichen höchstens um 25% voneinander ab, außer 39% bei
einer sandboxd-Datei. Der Standard hängt nicht von diesem Fall ab.

Die Zeiten der gespeicherten Projekte stammen aus einer späteren Messung bei
einer Durchschnittslast von 2,4-4,1.

| Erfasste Dateien | sandboxd-Projekt | Gespeichertes (`state`) Projekt |
|---|---|---|
| 1 Datei mit 4 KiB | 111 ms | 20 ms |
| 5 Dateien mit 4 KiB | 142 ms | 20 ms |
| 20 Dateien mit 4 KiB | 348 ms | 21 ms |
| 20 Dateien mit 4 KiB, eine geändert | 392 ms | 22 ms |
| 20 Dateien mit 50 KiB | 391 ms | 21 ms |
| 1 Datei mit 4 KiB neben einer nicht erfassten 50-MiB-Datei | - | 21 ms |
| 1 Datei mit 4 KiB neben 2000 nicht erfassten Dateien mit 1 KiB | - | 21 ms |

- Bei einem sandboxd-Projekt wächst die Zeit mit der Zahl der erfassten
  Dateien, weil jede Datei eine Anfrage an den Sandbox-Dienst ist. Ein
  entfernter Dienst fügt jeder davon seine Netzwerklaufzeit hinzu.
- Bei einem gespeicherten Projekt ist die Prüfung eine Datenbankabfrage nach
  den Hashes der erfassten Dateien. Die Abfrage dauerte in jedem Fall unter
  1 ms, und die Größe der Dateien ändert ihre Zeit nicht. Der Rest der 20 ms
  entfällt auf die Datenbanksitzung und die Prüfung des Projektzugriffs vor der
  Abfrage. Postgres liest die Hashes aller Dateien des Projekts auf einmal, etwa
  90 Byte pro Datei, sodass erst ein Projekt mit vielen tausend Dateien die
  Abfrage verlangsamt.

Ein Deployment, das die Einstellung einschaltet, nimmt diese Zeiten bei jeder
Modellanfrage in Kauf. Der Standard bleibt aus, bis eine Prüfung von 20
sandboxd-Dateien höchstens 50 ms dauert.

## Workflow runs { #workflow-runs }

Arbeit, die über eine App in einer Aufgabe dieses Projekts getan wurde - einer
[App-Aufgabe](artifacts.md#app-tasks) -, steht unter **Workflow-Läufe** (Workflow runs), die neueste
Aktivität zuerst, mit der App, der Person, die die Aufgabe begonnen hat, und ihrem
Status. Eingrenzen lässt sich nach Status, nach Workflow und nach den Tagen, an denen
die Aufgabe aktiv war.

Öffnen Sie eine Aufgabe, um jeden ihrer Runs zu sehen, mit Workflow, Status, wer ihn
wann gestartet hat, einer Wiederholung als solcher markiert und der ersten Zeile eines
Fehlers.

Ein Run, dessen Ergebnisse nicht gespeichert werden konnten, sagt warum, und
**Erneut speichern** (Save again) speichert sie als die Person, die es drückt, wenn sie das Projekt nutzen
darf. Darunter stehen die Dateien, die sie bekam, wie viele Antworten die Seite
gespeichert hat, und was die Runs geliefert haben, jeweils als eigene Datei des Projekts
geöffnet. **Open in** führt zurück zur App mit der offenen Aufgabe. Ihr Ersteller oder
wer das Projekt bearbeiten darf, kann sie löschen: Verlauf und Antworten verschwinden,
die Dateien im Projektordner bleiben.

Nur Aufgaben dieses Projekts werden aufgeführt: nie die persönliche Aufgabe eines
Mitglieds und nie Arbeit für ein anderes Projekt, die dieselbe App oder denselben
Workflow nutzte. Wer das Projekt ansehen darf, liest den Tab.

## Graphansicht { #graph-view }

Wähle im Dateiexplorer **Graphansicht** (Graph view), um verknüpfte Markdown-Notizen zu erkunden.
Die Ansicht funktioniert für gemeinsame Projektdateien, Sandbox-Workspaces und
einen freigegebenen Desktop-Ordner. Jeder Ort hat seinen eigenen Graphen;
lokale Notizen werden nicht hochgeladen.

Der Graph öffnet sich im Vollbild mit farbigen Punkten, dünnen Verbindungen und
Beschriftungen beim Vergrößern oder Auswählen einer Notiz. Richtungspfeile und
ständige Beschriftungen sind optional. Suche, Dateien, Details und Zoom befinden
sich in schwebenden Panels. Gruppen färben Notizen standardmäßig nach Ordner,
wahlweise nach dem ersten Tag. Gruppen lassen sich ausblenden, Ordner einschließlich
Unterordner filtern und Filter zurücksetzen.

Der Dateibrowser verwendet denselben Ordnerbaum und dieselben Symbole wie andere Arbeitsbereiche. Nur indexierte
Markdown-Notizen werden Knoten; andere Dateien öffnen sich in der gemeinsamen
Vorschau. Das Verschieben von Punkten ändert nur die Ansicht, keine Dateien oder
Links. Die Vollbildsteuerung oder Escape stellt die eingebettete Ansicht wieder
her; der Zurück-Pfeil führt zu den Dateien.

Verknüpfe Notizen mit `[[notes/topic|Beschriftung]]`, Inline-Markdown-Links wie
`[Thema](topic.md)` oder Beziehungen im Frontmatter:

```yaml
---
title: Agent-Gedächtnis
aliases: [Memory]
tags: [agents, research]
related: ["[[notes/retrieval]]"]
sources: [sources/report.md]
---
```

`links`, `related` und `sources` akzeptieren Text oder Textlisten. Externe URLs
bleiben Quellenangaben. Wiki-Links verwenden exakte Pfade oder eindeutige
Dateinamen, Titel oder Aliase; doppelte Namen bleiben unaufgelöst. Markdown-Links
sind relativ zur Notiz. Codebeispiele und HTML-Kommentare werden ignoriert.

Suche nach Titeln, Pfaden, Aliasen oder Tags. Wähle einen Knoten für seine Links,
Rückverweise und unaufgelösten Verweise; **Notiz öffnen** (Open note) öffnet die Notiz. Gemeinsame
Projektdateien behalten **Datei bearbeiten** (Edit file) und bestehende Berechtigungen. Die Tasten
steuern den Zoom, Ziehen auf leerem Hintergrund verschiebt den Graphen. Die
Notizliste lässt sich auch mit der Tastatur bedienen.

Die Ansicht liest Dateien alle 30 Sekunden, solange sie geöffnet ist, bei
Fensterfokus oder mit **Aktualisieren** (Refresh). Agenten aktualisieren Notizen und Links ohne
HTML neu zu erzeugen. Apps aktualisieren bereits Tabellen- und Workflow-Log-Bindings,
haben aber kein Workspace-Datei-Binding; dieser Graph liest Notizen direkt. Eine
Graphaktualisierung startet keinen Agenten zur Prüfung von Fakten oder Quellen.

Ein Scan umfasst bis zu 200 Markdown-Dateien, 256 KiB je Datei und insgesamt
8 MiB, innerhalb der Grenzen der Quelldateiliste. Beziehungen sind auf 256 je
Notiz und 2048 im gesamten Graphen begrenzt; erreichte Grenzen kennzeichnen
den Graphen ebenfalls als unvollständig. Aliase und Tags sind zusammen auf
128 Einträge je Notiz und 4096 im gesamten Graphen begrenzt. Ausgelassene oder unlesbare
Dateien, ungültiges YAML und unvollständige Listen werden angezeigt. Ein fehlender
Verweis kann eine ausgelassene Notiz bedeuten. Aktualisierungen erfolgen
periodisch; gleichzeitige Änderungen können in verschiedene Scans fallen.

## Lokale Ordner in der Desktop-App { #local-folders-in-the-desktop-app }

Der Tab **Dateien** trennt **Gemeinsame Projektdateien** und **Dieser Computer**. Ein beim Erstellen genehmigter Ordner öffnet sich auf dieser Installation automatisch; ohne Verbindung erscheinen zuerst gemeinsame Dateien. Wähle Dieser Computer, um einen Ordner zu verbinden. **Ordnereinstellungen** ändert oder trennt ihn; Pfad und Zugriffsmodus bleiben ohne wiederholtes Einrichtungsformular sichtbar.

Gemeinsame Projektdateien sind hochgeladene Kopien für Personen mit Projektzugriff. Zum Teilen einer lokalen Datei wähle diese Quelle und lade eine Kopie hoch. Die Orte synchronisieren sich nicht: Lokale Änderungen aktualisieren keine hochgeladene Kopie, und Projektfreigaben gewähren keinen Festplattenzugriff. Die **Gemeinsame Projektumgebung** unter Anweisungen ändert nur den Serverspeicher; sie verbindet oder trennt keinen persönlichen Ordner.

Der native Dialog bestätigt den Zugriff, anfangs nur lesend. Die Verbindung gehört dem aktuellen Konto und der Organisation auf diesem Computer. Das Trennen erhält Berechtigungen anderer Chats. Die Vorschau zeigt bis zu 500 Einträge, überspringt generierte Ordner wie `.git` und `node_modules` und zeigt Lesefehler ohne stillen Wechsel zu Cloud-Dateien.

Neue Desktop-Chats im Projekt übernehmen den Ordner und den genehmigten
Zugriffsmodus. Projektanweisungen gelten weiter; Sandbox-Werkzeuge arbeiten lokal
statt im gemeinsamen Container. **Arbeiten auf** überschreibt die Auswahl für
einen Chat; bestehende Unterhaltungen behalten ihre Einstellungen. Der Ordner
neben dem Eingabefeld öffnet diese Optionen. Ein nicht verfügbarer Computer oder
widerrufener Zugriff schaltet den Lauf nicht auf Cloud um. Telefone und Browser
verwenden weiter gemeinsame Dateien und erhalten keinen Fernzugriff. Antworten
und Werkzeugergebnisse im Projektchat bleiben für dessen Leser sichtbar;
berücksichtigen Sie das Publikum, bevor Sie private Dateien besprechen.

## Teilen und Berechtigungen { #sharing-and-permissions }

Ein Projekt ist privat für seinen Ersteller, bis er es teilt - mit demselben
**Teilen**-Dialog, den ein Agent oder ein Skill nutzt: Personen,
[Abteilungen](departments.md) oder die ganze Organisation, jeweils auf einer
Stufe.

| Grant-Stufe | Berechtigung    | Was sie erlaubt                                                                    |
| ----------- | --------------- | ---------------------------------------------------------------------------------- |
| `read`      | `projects:view` | Das Projekt, seine Dateien und Anweisungen sehen                                   |
| `use`       | `projects:use`  | Darin chatten; Dateien hinzufügen, bearbeiten, umbenennen, verschieben und löschen |
| `edit`      | `projects:edit` | Anweisungen und Standard-Agent ändern, teilen, löschen                             |

Rollen halten diese in den üblichen Bereichen: Owner und Admin erreichen jedes
Projekt, ein Builder arbeitet in den mit ihm geteilten und bearbeitet sie, ein
Member bearbeitet seine eigenen und arbeitet in geteilten, und ein Viewer liest,
was mit ihm geteilt wurde. Ein Chat, dessen Autor `projects:use` verliert,
erreicht die Dateien des Projekts ab dem nächsten Zug nicht mehr.

**Die Chats eines Projekts gehören seinen Mitgliedern.** Wer ein Projekt sehen
darf, liest jeden Chat darin, und wer darin arbeiten darf (`use`), setzt sie fort:
Seine Nachrichten tragen seinen Namen und sein Gesicht, sodass ein Thread, an dem
mehrere gearbeitet haben, sagt, wer was gefragt hat. Umbenennen, Archivieren und
Löschen bleibt bei der Person, die den Chat begonnen hat. Auf dem Tab **Chats**
sagt jede Zeile, wessen Chat es ist, welche Agents darin antworten, wann sich
zuletzt etwas getan hat oder wer gerade darin arbeitet, und wer ihn geöffnet hat - die letzten Gesichter, alle Namen beim Darüberfahren; wer ihn gerade
offen hat, steht vorn, mit einem grünen Punkt. Ein Chat
außerhalb eines Projekts bleibt bei seinem Autor, wie überall sonst in der Konsole.

Wenn Sie einen Chat in der Konsole fortsetzen, kann der Agent frühere Argumente
und Ergebnisse aus dem Chatverlauf verwenden. Er kann ein Werkzeug erneut
verwenden, wenn es zuvor erfolgreich war und weiter verfügbar ist. Neue Aufrufe
unterliegen den Berechtigungen des aktuellen Teilnehmers und den geltenden
Freigaberegeln.

Ein Chat eines Projekts wird nicht für sich geteilt, weder per Link noch mit einer
Person: Gelesen wird er über das Projekt, also teile das Projekt.

**Gemeinsam in einem Chat arbeiten.** In einem Chat eines Projekts können mehrere
Personen zugleich sein. Eine Leiste über dem Verlauf zeigt, wer ihn noch geöffnet
hat, und sein Besitzer kann von dort jemanden einladen. Während jemand schreibt,
sehen die anderen über dem Eingabefeld sein Gesicht und „Anna schreibt“. Eine
Frage, die eine von ihnen stellt, und die Antwort des Agent erscheinen bei allen im Chat, während sie
geschrieben werden. **Antworten** bei einer beliebigen Nachricht zitiert sie über
dem Eingabefeld, und die Antwort trägt das Zitat - auf dem Bildschirm und zum
Agent, der die Nachricht jeder Person unter ihrem Namen liest und weiß, dass im
Chat mehrere Personen sein können, sodass er weiß, wer was gefragt hat und worauf
sich „ja, mach das“ bezieht.

## Ein Projekt löschen { #deleting-a-project }

Das Löschen eines Projekts entfernt seinen Container und jede Datei darin. Seine
Chats bleiben als normale Chats außerhalb jedes Projekts erhalten - außer einem, dessen
Ersteller sein Konto gelöscht hat: Ihn erreichte nur noch das Projekt, darum geht er
mit ihm.

## Wo Projekte erscheinen { #where-projects-show-up }

- **Projekte** in der Seitenleiste listet die drei zuletzt genutzten über dem
  Link zu allen. Ein Symbol kennzeichnet Projekte mit einer noch ungelesenen Chatantwort.
- Die Chat-Liste führt jeden Chat in den Projekten, die du sehen kannst - deine
  und die deiner Kolleginnen und Kollegen - unter dem Namen des Projekts, über
  den Chats außerhalb von Projekten.
- Die Karte **Projekte** im Dashboard zeigt eine Reihe davon, mit den Chats in
  jedem.
- `GET /api/v1/projects` und seine Unterrouten gehören zur öffentlichen API, sodass
  ein Skript ein Projekt anlegen und mit Dateien füllen kann. Siehe [die
  API](api.md).


## Ein Projekt auf Kurs halten { #keep-a-project-on-track }

Wähle auf der Projektseite **Projekt auf Kurs halten**. Wähle einen veröffentlichten Agenten, den du bearbeiten darfst, prüfe Ressourcen und verbundene Konten, benenne den neuen Agenten und die Aufgabentabelle, wähle das Intervall und bestätige ausdrücklich die Veröffentlichung und den Start. Es entstehen eine private Kopie des Agenten, eine Aufgabentabelle (privat, sofern du nicht die Organisation als Zielgruppe wählst), gespeicherte Ansichten für alle Aufgaben, Board, offene Aufgaben und Blockaden sowie eine an die neue Version gebundene Routine. Der ursprüngliche Agent bleibt unverändert.

Die Routine handelt als du im Projekt und berichtet in dessen Unterhaltung. Sie liest Aufgaben, prüft Fortschritte anhand der genehmigten Quellen, aktualisiert nächste Schritte und meldet Blockaden und Fristen. Externe Nachrichten benötigen weiterhin die übliche Autorisierung. Neue Quellen, eine erneute Kontozustimmung oder ein ersetzter Projektarbeitsbereich verlangen eine neue Zugriffsprüfung. Verlorener Projektzugriff stoppt weitere Werkzeuge; wartende Projektbenachrichtigungen prüfen den aktuellen Zugriff des Empfängers erneut. Ein identischer Wiederholungsversuch verwendet vorhandene Ressourcen. Intervall und Zugriffsprüfung verwaltest du unter Routinen; die Tabelle öffnest du auf der Projektseite.

Eine geplante Unterhaltung ohne Eigentümer in einem Projekt kann von Personen mit Bearbeitungsrecht für dieses Projekt umbenannt, archiviert oder gelöscht werden. Von einer anderen Person gestartete Chats bleiben unter deren Verwaltung.


Beim Löschen eines Projekts werden auch seine Gedächtniseinträge und abgeleiteten geteilten Kopien entfernt. Registrierte Provider-Webhooks werden vor der kaskadierenden Löschung der Routinen bestmöglich entfernt. Ein nicht erreichbarer Provider wird protokolliert und blockiert die Löschung nicht.


## Verknüpfte Ressourcen { #linked-resources }

Der Tab **Ressourcen** gruppiert vorhandene Agenten, Workflows, Apps und Tabellen, ohne sie zu kopieren. Ein leerer Tab schlägt namentlich vor, was sich verknüpfen lässt: Wähle **Hinzufügen** neben einem Element oder **Alles durchsuchen**, um mehrere zu markieren, und lege bei Bedarf einen verknüpften Workflow als Hauptworkflow fest. Eine Ressource kann mehreren Projekten angehören. Die Liste lässt sich nach Name oder Beschreibung durchsuchen; die Agenten- und Workflow-Kataloge bieten ebenfalls einen Projektfilter. Projektnamen sind über die Befehlspalette auffindbar.

Verknüpfungen gewähren keinen Zugriff: Jede Ressource behält ihre Berechtigungen, Versionen und Zeitpläne. Das Entfernen einer Verknüpfung oder Löschen eines Projekts lässt die ursprüngliche Ressource bestehen. Das Löschen einer Ressource entfernt ihre Verknüpfungen. Das Festlegen eines Hauptworkflows führt ihn nicht aus.

Ein Projekt öffnet standardmäßig **Chats**; ein Link mit einem bestimmten Tab öffnet weiterhin diesen Tab. Das Plus neben einem kürzlich verwendeten Projekt in der Chat-Seitenleiste startet dort einen neuen Chat. Schreibgeschützte Projekte bieten diese Aktion nicht an.

## Ein Projekt kopieren { #copy-a-project }

Für die Vorschau und den Import eines Projektpakets benötigen Sie `projects:create`. Beim Import prüft das System die Berechtigungen für jede verknüpfte Ressource, die Sie erstellen oder wiederverwenden möchten.

Sie können sichtbare Ressourcen verknüpfen und einen der verknüpften Workflows als Einstiegspunkt wählen. Nach dem Import benötigen Sie `projects:edit`, um die Verknüpfungen oder den Einstiegspunkt zu ändern. Zum Wiederherstellen von Dateien und Ordnern aus einem ZIP-Archiv benötigen Sie `projects:use` im neuen Projekt.

Öffnen Sie ein Projekt und wählen Sie **Exportieren**. Wählen Sie die verknüpften Definitionen aus. Wählen Sie ZIP und bis zu 500 Dateien und Ordner aus. Wählen Sie einen Ordner wie `reports/` aus, um ihn auch leer zu erhalten. Wählen Sie die Dateien darin einzeln aus. Die API akzeptiert dieselben Pfade in `project_paths`. Prüfen Sie zuerst den Inhalt auf private Informationen.

Wählen Sie unter **Projekte** die Option **Importieren** und prüfen Sie jede Zuordnung. Die Kopie ist privat und verwendet gespeicherte Dateien. Neue Agenten und Workflows bleiben Entwürfe. Kopieren Sie unterstützte Apps und Tabellen, verknüpfen Sie vorhandene oder überspringen Sie diese. App-Kopien sind privat. Prüfen Sie die Version mit den Bindungen und stellen Sie diese wieder her, um Aktionen und Abfragen zu aktivieren. Freigaben, Zugangsdaten und der Ausführungsverlauf bleiben im ursprünglichen Projekt.

Wer Verbindungen sehen darf, kann der Quell-Sandbox ein Ziel zuordnen. Beim Import bleiben die Dateien im Speicher. Prüfen Sie danach die vorgeschlagene Sandbox und bestätigen Sie die Übertragung. Prüfen Sie die Laufzeit separat in den Projekteinstellungen. API-Clients verwenden die zugeordnete ID aus `reused` in einer separaten Anfrage an `POST /projects/{project_id}/workspace-move`.

Um einen Agenten oder Workflow zurückzusetzen, wählen Sie nach dem Import **Vorhandenen Entwurf wiederherstellen**. Wählen Sie die private Kopie und ein Ziel, das Sie bearbeiten dürfen. Bestätigen Sie den Namen, um alle unveröffentlichten Änderungen zu ersetzen. Alle mit Zugriff auf den Entwurf sehen das Ergebnis. Veröffentlichte Versionen, Workflow-Einstellungen und Berechtigungen bleiben unverändert. Prüfen Sie vor der Veröffentlichung die neu zugeordneten Abhängigkeiten. API-Clients lesen den importierten Entwurf und senden seinen Graphen an `PATCH /workflows/{id}/draft` oder seine Spezifikation mit dem Namen und der Beschreibung des Ziels an `PUT /agents/{id}/draft`. Geben Sie in beiden Fällen die `expected_revision` des Ziels an. Hat jemand Änderungen gespeichert, prüfen Sie den neuen Entwurf vor einem weiteren Versuch.

Aktivieren Sie beim Export die Option für veröffentlichte Versionen, um die veröffentlichten Agentenkonfigurationen und Workflow-Graphen zu übernehmen. Die Projekteinstellungen bleiben aktuell. Wenn Sie mit einem Agenten oder Workflow beginnen, veröffentlichen Sie ihn vorher.

Tabellenverantwortliche können eigenständige Schemata in neue private
Tabellen kopieren. Für bis zu 10.000 aktuelle Zeilen innerhalb der Grenze von
4 MiB für das Manifest im ZIP **Tabellendatensätze** wählen. Prüfen Sie die
Daten vor der Freigabe. Bei automatischer Nummerierung lässt sich nur das
Schema kopieren. Ordnen Sie Tabellen mit Verknüpfungen, Personen, Agenten,
Rich Text, Vorlagen oder automatischer Befüllung vorhandenen Tabellen zu.
Prüfen Sie vor der Veröffentlichung Workflow-Bindungen an die neuen
Spalten- und Options-IDs.
Leere Zellen bleiben leer. Wenn ein Datensatz eine archivierte Option enthält,
ersetzen Sie die Option vor dem Export oder kopieren Sie nur das Schema.

## Gemeinsame Arbeitsmappe mit privatem Skill { #private-skill-workbook }

Das [Arbeitsmappenbeispiel](https://github.com/vstorm-co/agenticos/tree/main/examples/project-workbook)
enthält einen importierbaren Skill mit Anweisungen, Python-Generator, Referenzen,
Test und einer echten binären XLSX-Vorlage. Importiere `quote-builder`, lasse ihn
privat und binde seine veröffentlichte Version an einen ausführbaren Agenten.
Verwende Docker mit `openpyxl`, privatem Gesprächs- oder Laufbereich und Live-
Projektdateien. Das Befehlsziel bleibt **Automatisch** oder **Agent**. Vorlage,
Skripte, Zugangsdaten und temporäre Dateien bleiben beim Agenten.

1. Teile ein Projekt per Gruppe oder ausdrücklicher Freigabe. Starte seinen Chat
   und hänge dort `Wejście/Żółć 📊.xlsx` an. Das Beispiel erwartet Zahlen in A1/B1;
   andere Zellen dürfen Formeln enthalten. Dies ist die gemeinsame Eingabe — kein
   zweiter Upload in den Agenten und kein Transferwerkzeug ist erforderlich.
2. Öffne **Werkzeuge und Dateien**. Der Status prüft Agentenkonfiguration und auf
   aktualisierten Hosts den verifizierten Gateway-Transport, ohne Sandbox oder
   Lease anzulegen. Bei fehlender Unterstützung nennt er einen Administratorschritt.
   Textchat und erlaubte Projektdateiwerkzeuge bleiben verfügbar. Erfolgreicher
   Transport garantiert weder Binding-Autorisierung noch Mount-Gesundheit; jeder
   Befehl und Dateizugriff prüft diese weiterhin.
3. Bitte den Agenten, `quote-builder` zu verwenden und ausdrücklich
   `Wyniki/Oferta v1.xlsx` zu speichern. Der Generator löst beide Argumente unter
   dem serverseitigen `PROJECT_DIR` auf, verwendet seine private Vorlage und legt
   die Datei exklusiv neu an. Die Eingabe bleibt erhalten, vorhandene Ergebnisse
   werden abgelehnt. Lade das Ergebnis aus den Projektdateien oder der Dateiauswahl
   im Chat herunter.
4. Ein zweites berechtigtes Mitglied beginnt einen eigenen Chat im selben Projekt,
   verwendet `Wyniki/Oferta v1.xlsx` als Eingabe und speichert `Wyniki/Oferta v2.xlsx`.
   Das optionale letzte Argument ändert den Formelfaktor, etwa auf `3`. Das erste
   Ergebnis bleibt erhalten. Projektfreigaben erlauben keinen direkten Zugriff
   auf die private Skill-Bibliothek oder temporäre Dateien anderer Chats.

Bei einem Gateway mit Organisations-CA benötigt der Administrator einen aktualisierten
sandboxd/Exporter mit `SANDBOXD_FILESYSTEM_CA_BUNDLE`. Binde ein **öffentliches
PEM-CA-Bündel** schreibgeschützt in sandboxd ein und setze dessen Containerpfad,
etwa `/operator-ca/organization.pem`. Maximal 64 KiB sind erlaubt; private Schlüssel
werden abgelehnt. Der Broker ergänzt öffentliche Vertrauensanker und gibt dieselben
Zusatzwurzeln nur an seinen privaten Exporter. Hostnamen- und Ablaufprüfung bleiben
aktiv. Aktivierung oder CA-Rotation ersetzt keine private Umgebung stillschweigend:
Beginne einen neuen Chat oder erstelle das Dateisystem ausdrücklich neu, wobei die
Dateien erhalten bleiben. Deaktiviere niemals die Zertifikatsprüfung.

Die HTTPS-Verbindung des API-Clients zu sandboxd ist separat. Benötigt sie ebenfalls
die Organisations-CA, muss `SSL_CERT_FILE` **öffentliche und organisatorische Wurzeln**
enthalten. Die Dateisystemeinstellung gilt für sandboxd→Gateway und Exporter→Gateway.
Weder Modell noch Projektmitglied wählen diese Vertrauenskonfiguration.

Der CI-Job **Project files live acceptance** baut den exakt geprüften, im Workflow
fixierten sandboxd-Quellstand ohne Veröffentlichung einer Abhängigkeit. Er prüft mit
echtem PostgreSQL, HTTPS-Gateway und Linux-NFS private importierte Ressourcen,
Unicode-XLSX, Formeln, gemeinsame Downloads, neue Versionen, Überschreibungsverweigerung
sowie widerrufenen und abgelaufenen Zugriff. Dieser deterministische Befehlsnachweis
behauptet nicht, dass ein bestimmtes Modell das richtige Werkzeug gewählt hat.
