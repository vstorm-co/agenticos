---
source_sha: "3f81c1ebd6eb"
---

# Die Telefon-App { #the-phone-app }

Native Datenschutzabdeckungen verbergen Kontoinhalte, bevor iOS und Android eine Vorschau für den App-Umschalter erfassen, auch ohne biometrische Sperre. Bei der Rückkehr gilt weiterhin die Biometrie-Einstellung. Benachrichtigungen und andere Links ohne Anmeldebezug brechen eine laufende OAuth-Anmeldung im Systembrowser nicht ab.

Die native OAuth-Anmeldung verwendet S256 PKCE. Die App behält einen privaten Verifier; der Callback enthält nur dessen öffentliche Challenge. Der Verifier wird im Inhalt der Austauschanfrage gesendet, niemals in einer URL. Abmelden entfernt native Benachrichtigungsvorschauen auf dem Telefon.

Die Konsole funktioniert im Browser eines Telefons und lässt sich als App zum
Startbildschirm hinzufügen. Die AgenticOS-App für iOS und Android ergänzt, was nur
eine App kann: den Sperrbildschirm, die Dynamic Island, Widgets, das Teilen-Menü,
Push bei geschlossener App und eine eigene Sperre. Wie die
[Desktop-App](desktop.md) ist sie eine Shell um die Konsole des Deployments selbst,
also gehören Anmeldung, Berechtigungen und Mandantenprüfungen der Konsole.

> **Screenshot ausstehend — die Telefon-App, eine Live-Aktivität und die Widgets.**

Sie ist eine [Tauri](https://tauri.app)-App in `mobile/`, mit den nativen Hälften -
Swift für iOS, Kotlin für Android - unter `mobile/src-tauri/`.

## Verfügbarkeit und eigene Installation { #availability-and-self-installation }

!!! info "iPhone im App Store, Android für die Entwicklung"

    Die iPhone-App ist im [App Store](https://apps.apple.com/app/agenticos-by-vstorm/id6841941462). Sie verbindet sich mit einem
    eigenen oder vom Unternehmen betriebenen AgenticOS-Deployment; ein gehosteter
    AgenticOS-Server wird nicht mitgeliefert. Android gibt es weder bei Google Play
    noch als unterstützten Release-Download: selbst bauen und installieren, wie unten beschrieben.

Der Workflow **Apps** baut eine Android-Debug-APK und eine unsignierte iOS-Simulator-App.
Das sind Entwicklungsprüfungen, keine Store-Releases. Ein iOS-Simulator-Build lässt
sich nicht auf einem echten iPhone installieren. Für ein echtes Gerät werden eigene
Signaturen und Provisioning-Profile für App und Erweiterungen benötigt.

Nach dem Klonen installierst du Rust und die Plattformwerkzeuge: Xcode auf macOS
für iOS oder Android SDK, NDK und JDK für Android. Danach:

```bash
cd mobile
bun install --frozen-lockfile
bun run ios        # iOS-Entwicklung auf macOS
# oder
bun run android    # Android-Entwicklung
```

Gib beim Start die Adresse deines Deployments ein. Sie muss vom Telefon erreichbar
sein; `localhost` auf dem Telefon bezeichnet das Telefon, nicht den Entwicklungsrechner.
Die [Browser-/Startbildschirm-Version](#installing-the-console-instead) funktioniert
auch ohne eigenen nativen Build.

Der Begrüßungsbildschirm bietet **Scan a code** und **Enter the address**, darunter
**I don't have a server**. Dieser Bildschirm erklärt, dass AgenticOS auf einem
Server läuft, mit dem sich das Telefon verbindet, dass eine Firma vielleicht schon
einen betreibt und dass die Desktop-App AgenticOS auf einem Computer ausführt.
**Desktop-App herunterladen** (Get the desktop app) öffnet das
[GitHub-Release](https://github.com/vstorm-co/agenticos/releases/latest) im
Systembrowser. Der lokale Workspace der Desktop-App antwortet nur auf dem Loopback
dieses Computers; deshalb sagt der Bildschirm klar, dass das Telefon einen Server
braucht, den es erreichen kann. Mit dem lokalen Workspace kann sich das Telefon
nicht verbinden.

Im Release-Workflow lässt sich die Verteilung für jede Plattform einzeln aktivieren.
Für Android gilt `AGENTICOS_MOBILE_RELEASES_ENABLED=true`. iOS verwendet
`AGENTICOS_TESTFLIGHT_ENABLED=true` und die Signaturkonfiguration unter
[App-Releases](desktop.md#installers-and-updates). Mit
`AGENTICOS_APP_STORE_SUBMISSION_ENABLED=true` geht ein Release, das die App geändert
hat, auch zur App-Store-Prüfung. Die regulären CI-Builds bleiben aktiv.

## Anmelden { #signing-in }

Beim Scannen erscheinen zuerst Name und E-Mail-Adresse des Zielkontos. Bestätige das Konto, um dich anzumelden; Abbrechen lässt die aktuelle Sitzung unverändert. Die Vorschau verbraucht den Code nicht und verlängert seine Gültigkeit von einer Minute nicht.

**Einstellungen → Mobile App** in der Konsole zeigt einen QR-Code; scannt die App
ihn, können Sie die Anmeldung bei Ihrem Konto bestätigen. Ihn anzuzeigen fragt nach einer
Bestätigung, dass Sie es sind, wenn Ihre Anmeldung länger zurückliegt. Ein Code gilt einmal, eine
Minute lang, solange die Konsolensitzung, die ihn zeigte, angemeldet ist, und die
Sitzung des Telefons wird erst nach Bestätigung geöffnet, unter dem eigenen Namen des
Telefons. Die Adresse des Servers einzugeben und sich anzumelden geht auch. Die
Sitzung übersteht Neustarts, und die App sperrt sich nach fünf Minuten Abwesenheit
hinter Face ID, Touch ID oder dem Fingerabdruck.

**Aktive Sitzungen** unter Einstellungen → Konto und Sicherheit listet jedes angemeldete Gerät:
„AgenticOS for iOS 0.2.0“ für die App, sonst den Browser, und welche davon Push
erhalten. Wer dort eine widerruft, meldet diese App sofort ab.

Um ein reguläres Konto zu löschen, öffnen Sie **Einstellungen → Konto und Sicherheit → Konto löschen**. Bestätigen Sie Ihre Identität, wenn Ihre Anmeldung länger zurückliegt.

Wenn die erste Verbindung oder die Rückkehr von der Anmeldung nach 30 Sekunden
noch nicht geladen ist, kehrt die App zum Serverformular mit der gespeicherten
Adresse und einem Verbindungshinweis zurück. Erneut versuchen oder eine andere
Adresse eingeben. Eine erfolgreich geladene Offlinekopie bleibt geöffnet.

## Verbindungsbereitschaft und gespeicherte Server { #connection-readiness-and-saved-servers }

Tippen Sie bei der Anmeldung oder Registrierung auf **Server wechseln**, um gespeicherte Verbindungen zu öffnen.

Nach der Anmeldung prüft **Dieses Telefon fertig einrichten** das Konto, einen
verfügbaren veröffentlichten Agenten, die App-Sperre und Benachrichtigungen. Auch
bestehende Konten erhalten diese Prüfung bei fehlenden Einstellungen. Weiter
verschiebt optionale Schritte; **Einstellungen → Mobile App** öffnet sie erneut.
Ändert sich die Menge fehlender Einstellungen, erscheint die Prüfung wieder.
Kamerazugriff wird beim Scannen, Mikrofonzugriff beim Sprachstart angefragt, nie
durch diese Prüfung. Bei verweigerten iOS-Mitteilungen führt eine Schaltfläche zu
den Systemeinstellungen; bei der Rückkehr wird die Berechtigung neu geprüft.

**Einstellungen → Mobile App → Server wechseln** öffnet gespeicherte Verbindungen.
Benenne einen Server, scanne einen weiteren Code oder gib eine Adresse ein. Bis zu
20 Server sind möglich. Vorhandene Adressen werden automatisch übernommen. Die
Rückkehr öffnet den Chat mit der gespeicherten Sitzung. Cookies und
Offline-Daten werden nicht zwischen Ursprüngen kopiert; Abmelden oder Kontowechsel
löscht weiterhin den Kontocache. Server benötigen unterschiedliche Hostnamen:
Ports isolieren Cookies nicht. Das Entfernen eines Eintrags löscht keine
Browserdaten; melde dich vor der Weitergabe des Telefons zuerst ab.

Der Wechsel entfernt zuerst die Push-Registrierung des bisherigen Servers. Bei
bestehender Registrierung muss dieser erreichbar sein. Aktiviere Push auf dem
nächsten Server ausdrücklich. Gleichzeitiger Hintergrund-Push mehrerer Server wird
nicht eingerichtet. Organisationsvorgaben für Server und Sperre haben Vorrang;
das Abschalten der App-Sperre erfordert Geräteauthentifizierung.

Ein Wechsel löscht außerdem alte Live Activities, wartende Aktionen und Widget-
Pins. Native Benachrichtigungsklicks sind an die Anmeldung ihrer Push-
Registrierung gebunden; eine verspätete Mitteilung öffnet keine Unterhaltung auf
einem anderen Server.

Ein Wechsel des verknüpften Kontos entfernt bereits angezeigte Android-
Benachrichtigungen. Ein Serverwechsel entfernt außerdem angeheftete Agenten aus
den Schnellaktionen des iOS-App-Symbols.


## Datenschutz bei Benachrichtigungen { #notification-privacy }

Live-Aktivitäten für Freigaben zeigen die Aktion und den anfragenden Agenten. Öffnen Sie die Freigabe, um die Argumente einzusehen und zu entscheiden.

Telefoneinstellungen gelten für die aktuelle Anmeldung. **Einstellungen →
Benachrichtigungen** kann den Text ausblenden; Chateinstellungen können eine
Unterhaltung stummschalten. Der Server wendet beides vor dem Versand an APNs oder
Web Push an, auch bei geschlossener App. Ein sichtbarer, fokussierter Chat erneuert
alle 30 Sekunden eine 90-sekündige Unterdrückung. Verlassen oder Hintergrundbetrieb
löscht den Fokus; nach einem Prozessabbruch verfällt er spätestens nach 90 Sekunden.
Dies betrifft Push, nicht den Posteingang oder laufende Live Activities.

Ein erfolgreicher Test bestätigt die Annahme durch den Push-Dienst, nicht die
Anzeige auf diesem Telefon. Prüfe Sperrbildschirm oder Mitteilungszentrale.
Android verwendet UnifiedPush und bietet bei fehlendem Verteiler eine
ntfy-Installationsanleitung. iOS unterscheidet fehlende APNs-Konfiguration der
Organisation von verweigerter Systemberechtigung. Firebase wird nicht hinzugefügt.


## Push { #push }

| Wo | Über | Eingeschaltet in |
|---|---|---|
| iPhone | Apples Push-Dienst, mit dem eigenen APNs-Schlüssel der Organisation (Admin → Einstellungen) | Einstellungen der App → Benachrichtigungen |
| Android | ntfy (ntfy.sh oder ein eigener Server des Unternehmens), nicht Google | Einstellungen der App → Benachrichtigungen, mit installierter ntfy-App |
| Ein Browser oder die zum Startbildschirm hinzugefügte Konsole | Web Push, mit dem eigenen Schlüssel des Deployments | Einstellungen → Benachrichtigungen |

Die Benachrichtigungen jedes Ereignisses - E-Mail, Push - werden je Ereignis unter
Einstellungen → Benachrichtigungen gewählt, wo die Spaltenüberschrift eines Kanals
ihn auch für alle Ereignisse auf einmal ein- oder ausschaltet. Eine Benachrichtigung öffnet ihre Seite
durch die Sperre der App.

Eine Nachricht in einem Raum oder eine Direktnachricht erreicht die Smartphones und Browser der anderen, sofern sie sie nicht innerhalb weniger Sekunden gelesen haben. Eine Antwort in einem Thread erreicht die Personen, die darin geschrieben haben. Ein Raum zeigt immer nur eine Benachrichtigung, die neueste. Aus einem Raum, den du stummgeschaltet hast, und von Personen, die du blockiert hast, kommt nichts, und während **Fokus** kommt sie ohne Ton. Eine Nachricht, die dich nennt, wird stattdessen als Erwähnung gemeldet. Die Antwort eines Agenten in deinem eigenen Chat erreicht dich, wenn du ihn verlassen hast.

Push einer Anmeldung endet, sobald diese Sitzung widerrufen wird oder abläuft.
Ein verknüpftes Token wird nur verwendet, wenn seine Sitzung demselben Benutzer
gehört. Ältere Abonnements ohne gespeicherte Sitzung behalten ihre bestehende
Erlaubnis; entferne und registriere sie erneut, um sie dem aktuellen Gerät
zuzuordnen.

APNs-Vorschauen werden so gekürzt, dass die gesamte Nachricht in 4 KiB passt;
eine zu lange Ziel-URL öffnet das Dashboard. Ein falsches APNs-Topic oder eine
falsche Umgebung löscht die Geräteregistrierung nicht, damit die Konfiguration
korrigiert werden kann. Akzeptiert mindestens ein Gerät den Push vor Ablauf der
Frist, gilt der Versand als erfolgt und wird nicht erneut versucht.


## Außerhalb der App { #outside-the-app }

**Live-Aktivitäten** - Sperrbildschirm und Dynamic Island auf iOS, eine laufende
Benachrichtigung auf Android - zeigen, was für Sie gerade läuft:

- Ihre laufenden Runs, mit einer Uhr, aber ohne die
  [Arbeit der Plattform](governance.md#what-the-dashboards-aggregates-show);
- eine wartende Freigabe mit Freigabe prüfen;
- eine Frage, auf deren Antwort ein Agent wartet, die ihre Unterhaltung öffnet;
- ein laufender Sprachanruf, mit seiner Uhr, der sagt, wenn der Agent etwas fragt.

Nach dem Entsperren öffnet **Freigabe prüfen** die betreffende Anfrage in der
Warteschlange. Die App prüft, ob die Anfrage noch offen ist, und zeigt die
Argumente. Erteilen oder verweigern Sie die Freigabe in der App. Ist die
Anfrage nicht mehr verfügbar, schließen Sie den Hinweis, um zur Liste
zurückzukehren. Ältere Links öffnen die Warteschlange ohne Entscheidung.

**Widgets.** Das Übersichts-Widget zählt die auf Sie wartenden Freigaben und Ihre
laufenden Runs, mit dem Zeitpunkt der Zählung, und den verbleibenden Anteil des
monatlichen Budgets der Organisation, wenn sie eine Obergrenze hat. Das Widget der
angehefteten Agents öffnet einen neuen Chat mit einem Agent, den Sie auf seiner
Seite angeheftet haben; auf Android legt das Anheften auch eine Verknüpfung im
Launcher mit dem Gesicht des Agents an. Die Zahlen sind die der Konsole und werden
aktualisiert, wann immer sie sie liest.

Auf dem iPhone öffnet das Schnellstart-Widget einen neuen Chat, den Posteingang
oder die Agentenliste. Über die Sprachtasten startest du ein Diktat oder einen
Anruf. Das Widget für die letzten Chats verlinkt bis zu zwei deiner Gespräche.
Es zeigt nur den Agentennamen und die Zeit, ohne Titel oder Nachrichtentext.
Stummgeschaltete und archivierte Chats fehlen in der Liste. Wenn du die
Mitteilungsvorschau ausblendest, wird auch die Liste ausgeblendet. Öffne die
App, um sie zu aktualisieren.

**Kurzbefehle.** Das Menü bei langem Drücken des App-Symbols, Kurzbefehle und Siri,
die Aktionstaste und das Kontrollzentrum auf iOS sowie eine Kachel in den
Schnelleinstellungen auf Android starten einen Sprachanruf, ein Diktat, einen neuen
Chat oder die Freigaben.

**Mit AgenticOS teilen.** Das Teilen-Menü jeder App bietet AgenticOS an: Text,
Links, Fotos und Dateien (bis 20 MB je Stück) landen in einer neuen Nachricht.
Solange die App gesperrt ist, wird nichts angehängt.

## In der App { #in-the-app }

- **Wer antwortet.** Oben in der Mitte des Chats sehen Sie den ausgewählten Agenten. Tippen Sie auf den Namen, um für die nächste Nachricht einen Agent oder Workflow auszuwählen. Über `+` ändern Sie das Modell oder den Freigabemodus und hängen Dateien an. In langen Listen können Sie nach Namen oder Beschreibung suchen. Tippen Sie auf den Stern, um den Standardagenten für neue Chats festzulegen.
- **Bereiche und Listen.** Ziehen Sie den Griff oder den Titel eines Bereichs nach unten, um ihn zu schließen. Ziehen Sie nur kurz und langsam daran, bleibt er offen. Wenn Sie von der Detailseite direkt zur Liste zurückkehren, hebt die App die ausgewählte Zeile hervor, sofern sie noch verfügbar ist.
- **Zeitraum.** Tippen Sie unter **Überblick** oder **Aktivität** auf den Zeitraum und wählen Sie **Eigener Zeitraum**. Tippen Sie in beliebiger Reihenfolge auf zwei Daten. Dazwischen können Sie den Monat wechseln. Mit **Zurück** gelangen Sie zu den Vorgaben, ohne den Filter zu ändern.
- **Posteingang.** Entscheiden Sie eine Sache nach der anderen: Die Karte zeigt, worum es geht, die Antworten liegen unter dem Daumen, und **Später** geht weiter. **Als Liste anzeigen** zeigt wieder die Zeilen; ein Filter zeigt immer eine Liste. Öffnen Sie dort das zugehörige Gespräch oder besprechen Sie den Eintrag mit einem Agent. Weitere Aktionen finden Sie im Menü des Eintrags.
- **Chat auf dem Telefon.** Über `+` öffnen Sie Kamera, Fotos oder Dateien. Auf iPhone und Android öffnet sich die gewählte Funktion direkt. Bei einem Fehler können Sie es erneut versuchen, ohne Ihren Entwurf zu verlieren. Tippen Sie auf einen Anhang, um ihn vor dem Senden anzusehen. Das Mikrofon diktiert in den Entwurf. Wenn der Agent Anrufe unterstützt, startet die Haupttaste bei einem leeren Entwurf einen Anruf. Sobald Sie Text oder einen Anhang hinzufügen, sendet dieselbe Taste die Nachricht. Wischen Sie im Posteingang seitwärts von einem Eintrag zum nächsten. Tippen Sie auf das Eingabefeld, um den Posteingang und die Vorschläge auszublenden. Nach dem Senden der Nachricht schließt sich die Tastatur.
- **Diktieren auf dem iPhone.** Wenn der Agent serverseitig transkribiert, verarbeitet sein Anbieter die Aufnahme. Andernfalls erlauben Sie die Spracherkennung, wenn iOS Sie dazu auffordert. Sie können bis zu einer Minute am Stück diktieren, sofern Ihre Organisation keine kürzere Dauer festlegt.
- **Touchbedienung.** Auf schmalen Bildschirmen finden Sie „Aufräumen“ im Zoommenü des Workflows. Hand, Auswahl, Ansicht anpassen und die Aktionen für Datensatzfälle haben getrennte Tippflächen.
- **Gesten.** Wischen Sie eine wartende Freigabe nach rechts, um sie zu erteilen,
  oder nach links, um sie abzulehnen, und ziehen Sie eine Seite nach unten, um sie
  neu zu laden, mit einem haptischen Tippen, wenn das Loslassen etwas auslöst.
- **Seiten bewegen sich wie die des Telefons.** Eine geöffnete Seite gleitet von der
  hinteren Kante herein, eine, zu der man zurückgeht, von der vorderen. Reduzierte
  Bewegung schaltet das ab.
- **Die Bedienelemente des Telefons.** Auf dem iPhone folgen Statusleiste,
  Tastatur und die Blätter des Systems dem Design der Konsole, nicht nur dem des
  Telefons. Tippen Sie auf die Statusleiste, um nach oben zu scrollen. Die Tastatur
  öffnet sich ohne die Leiste des Browsers mit Zurück, Weiter und Fertig; ziehen
  Sie die Seite, um sie auszublenden.
- **Ein Titel, der sichtbar bleibt.** Sobald der Titel einer Seite unter die obere
  Leiste scrollt, zeigt die Leiste ihn an. Ein Schalter gibt beim Umlegen ein
  haptisches Tippen.
- **Navigationsleiste.** Eine Leiste am unteren Bildschirmrand öffnet **Chat**,
  **Posteingang**, einen neuen Chat, **Räume** und **Mehr**, das vollständige
  Menü. In einem geöffneten Gespräch, dessen Menü oben liegt, und beim Tippen
  verschwindet sie. Sie sehen nur Seiten, die Sie öffnen dürfen.
- **Mobilmenü.** Die schwebenden Schaltflächen öffnen die Navigation und die Chat-Einstellungen. Tippen Sie unter der letzten Antwort auf **Antworten** oder halten Sie den Bereich neben einer Nachricht gedrückt, um die Aktionen zu öffnen. Halten Sie den Text selbst gedrückt, um ihn auszuwählen. Halten Sie eine Unterhaltung oder einen Raum in einer Liste gedrückt, um das zugehörige Menü zu öffnen. Im Kontomenü schließt sich der Abschnitt „Darstellung“, wenn Sie „Sprache“ öffnen, und umgekehrt.
  In der App und im mobilen Browser bietet **Chat** die Suche,
  den Organisationswechsel, einen neuen Chat, den Posteingang und
  Benachrichtigungen. Im Chat listet das Menü Ihre Unterhaltungen auf.
  Unten finden Sie Ihr Konto. Unter **Entwickler** sehen Sie alle für Sie verfügbaren Seiten.
  App und Browser speichern die Auswahl getrennt. In den Einstellungen, in der Verwaltung und in Detailansichten gelangen Sie durch Wischen nach rechts zurück.
  Auf den Hauptseiten öffnet diese Geste das Menü. Wischen Sie
  zum Schließen nach links. Wischen Sie im Posteingang seitlich über eine Karte, um weitere Einträge zu sehen.
- **Dokumente bearbeiten.** Tippen Sie in der App-Vorschau auf den Stift, um den Entwurf zu bearbeiten. Die Formatierungsleiste liegt über der Tastatur. Wischen Sie seitlich über die Leiste, um weitere Werkzeuge zu sehen. Unter **⋯** finden Sie Quelltext, Verlauf, verknüpfte Daten und Freigabe.
- **Anhänge auf dem iPhone.** Fotos und Dateien öffnen sich auf halber
  Bildschirmhöhe. Ziehen Sie den Griff nach oben, um mehr zu sehen, oder
  nach unten, um abzubrechen.
- **Zustimmung vor der ersten Nachricht.** Die Telefon-App fragt einmal pro
  Konto, bevor etwas an ein Modell geht. Die Frage nennt die KI-Provider und
  Modelle, die in Ihrer Organisation eingerichtet sind. Das Eingabefeld öffnet
  sich nach der Zustimmung, und die Zustimmung wird am Konto gespeichert, sodass
  eine Neuinstallation oder ein zweites Telefon nicht erneut fragt. Siehe
  [Datenschutz](data-protection.md#what-leaves-the-deployment).
- **Melden und blockieren.** Die Flagge unter einer Nachricht
  [meldet sie](governance.md#reported-messages) und kann ein Teammitglied
  blockieren.
- **Runde Schaltflächen und Sheets.** Die Schaltflächen der oberen Leiste sind
  rund und schweben über der Seite; ihre Kante erscheint erst, wenn die Seite
  darunter läuft. Ein Sheet hat die Schließen-Schaltfläche rechts und den Titel in
  der Mitte. Tippe auf die Zeile über einer Antwort, etwa „Worked for 12s · 3
  steps“, um ihre Schritte in einem Sheet auf einer Zeitleiste zu öffnen.

Anmeldeformular und Chat passen in den sichtbaren Bereich über der Tastatur,
einschließlich Statusleiste und Gestenanzeige. Touch-Bedienelemente behalten auch
bei kleinen Symbolen eine ausreichend große Trefferfläche; Kopieren und
Ausblenden von Tipps bleiben ohne Mauszeiger sichtbar. Das native Anmeldeformular
wird nicht vom Cookie-Banner des Browsers verdeckt.

## Ohne Netz { #without-a-network }

Die Telefon-App, die Desktop-App und die zum Startbildschirm hinzugefügte Konsole
halten sieben Tage lang eine Kopie auf dem Gerät: die Liste der Unterhaltungen, die
zwanzig zuletzt geöffneten Unterhaltungen mit ihren neuesten Dateien, die Listen der Räume, Projekte und Agents, die Inbox, die
Freigabe-Warteschlange und die Ausgaben, Fehler und wieder aufzunehmenden
Unterhaltungen des Dashboards. Die Kopie ist mit einem Schlüssel versiegelt, den
kein Skript auslesen kann, und wird beim Abmelden, beim Wechsel der Organisation
oder beim Verlust des Zugriffs auf sie gelöscht; ein einfacher Browser-Tab hält
nichts.

Unterhaltungen, Räume, Inbox, Freigaben und Agents zeigen ihre Kopie sofort, auch mit Netz;
die Antwort des Servers ersetzt sie, sobald sie eintrifft.

Ohne Netz zeigt die Konsole die gespeicherte Kopie und den Zeitpunkt der
Speicherung. Nachrichten bleiben nach dem Schließen der App in der Warteschlange.
Der offene Chat sendet wartende Nachrichten, sobald das Netz wieder da ist.
In der Chatliste markiert ein Papierflieger jeden Chat mit nicht gesendeten
Nachrichten. Öffnen Sie ihn zum Senden. Einen pausierten Versand können Sie im Chat fortsetzen.
Lehnt der Server eine Nachricht ab, bleibt sie mit „Nicht gesendet“ und dem Grund
markiert, bis Sie sie erneut senden oder entfernen.

## Stattdessen die Konsole installieren { #installing-the-console-instead }

In einem Browser, der sie installieren kann, bietet ein Streifen unter dem Kopf der
Konsole das an: eigenes Fenster, Push und ein Symbol auf dem Startbildschirm, ohne
die nativen Extras oben. Auf einem iPhone sagt er, wie - Teilen, dann Zum
Home-Bildschirm. Einmal geschlossen, kommt er in diesem Browser nicht wieder.

## Geräteverwaltung { #device-management }

Eine Organisation kann den Server festlegen, mit dem sich die App verbindet, ihn
sperren, damit niemand die App woandershin richtet, und die biometrische Sperre
erzwingen oder abschalten - die Schlüssel `serverUrl`, `serverLocked` und
`biometricLock` (`person` | `on` | `off`) in den verwalteten Konfigurationen von
Android und der verwalteten App-Konfiguration von iOS (AppConfig). Eine Richtlinie,
die sich nicht lesen lässt, wird ignoriert, statt jemanden auszusperren.

## Wo es im Baum liegt { #where-it-sits-in-the-tree }

- `mobile/src-tauri/src/` - die Rust-Plugins, die die Konsole aufruft:
  Live-Aktivitäten (`live.rs`), Widgets (`widget.rs`), Anheften, Teilen, Push und
  verwaltete Konfiguration.
- `mobile/src-tauri/ios/Sources/AgenticOSNative/` - die iOS-Plugins und die Typen,
  die die Widget-Erweiterung mit der App teilt.
- `mobile/src-tauri/gen/apple/Widgets/` - die Widgets, Steuerelemente und die
  Live-Aktivität.
- `mobile/src-tauri/gen/android/` - das Android-Projekt: die Plugins, die Widgets
  und ihre Layouts.
- `frontend/src/components/mobile/` - die Hälfte der Konsole: was gerade läuft, die
  Zahlen des Widgets, die Aktionen, die die App zurückgibt.

## Zusammenfassung { #recap }

- **Die Konsole bleibt auf dem Server.** Die App öffnet sie und ergänzt die eigenen
  Flächen des Telefons.
- **Live außerhalb der App**: Runs, Freigaben, Fragen und Anrufe auf dem
  Sperrbildschirm; Zahlen, Budget und angeheftete Agents auf Widgets.
- **Push ohne Google** auf Android, mit dem eigenen Schlüssel der Organisation auf
  dem iPhone.
- **Eine Kopie auf dem Gerät**, versiegelt, für den Fall ohne Netz.
