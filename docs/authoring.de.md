---
source_sha: "a9fd1720f330"
title: "Authoring-Assistent"
description: "Der Authoring-Assistent liest, was Leute negativ bewertet haben und wie Runs endeten, und schlägt Änderungen an Anweisungen, Tools, Konfiguration, Skills und Context-Dateien eines Agents vor. Über jede entscheidet ein Mensch."
---

# Authoring-Assistent { #authoring-assistant }

Der **Authoring-Assistent** verbessert Agents anhand von Belegen. Er liest, was
Leute negativ bewertet haben und wie Runs endeten, und schlägt Änderungen an den
Anweisungen eines Agents vor, an den Namen und Beschreibungen seiner Tools, an
seiner [Konfiguration](#configuration) und an den Skills und Context-Dateien, die
er nutzt. Er ändert nie etwas von sich aus: Jeder Vorschlag
wartet auf einen Menschen, ein angenommener landet im [Entwurf](concepts.md), und
nichts erreicht irgendwen, bevor der Entwurf veröffentlicht ist.

Er tut drei Dinge:

- Einen Agent **verbessern**: Änderungen aus seinen negativ bewerteten und
  fehlgeschlagenen Runs vorschlagen. In der Konsole öffnet jedes **Verbessern** den
  [Verbessern-Assistenten](#the-improve-wizard); eine einmalige Anfrage bleibt über die API möglich.
- Ihre eigenen Änderungen **prüfen**: den Entwurf mit der Version, auf der er
  beruht - der zuletzt veröffentlichten -, anhand derselben Belege vergleichen und
  sagen, was die Änderungen verbessern, riskieren und entfernt haben.
- **Eine Context-Datei verbessern**: einen neuen Inhalt aus den Runs vorschlagen,
  die sie gelesen haben. Ein Skill wird Schritt für Schritt auf seiner eigenen
  Seite verbessert - siehe [Einen Skill verbessern](skills.md#improving-a-skill).

Im Agent Builder enthält **Bauen** die Konfiguration und **Test** öffnet das interaktive Testpanel für den Entwurf. Öffnen Sie **Evals**, um einen Entwurf mit einer veröffentlichten Version auf einem Dataset zu vergleichen oder **Verbessern** zu starten. Vor der Ausführung erscheint die Kostenschätzung. Der ältere evidenzbasierte Verify-Endpunkt bleibt für API-Kompatibilität verfügbar.

**Improve** öffnet eine Verbesserungssitzung. Modell und eventuelle Dataset-Hinweise stehen in den **Einstellungen** des gewählten Datasets; die Hinweise kommen unter die Plattformregeln des Helfers und ersetzen sie nie; Helfer haben Code-Vorgaben und keine bearbeitbare Katalogseite. Der Dialog zum Verbessern einer Context-Datei wählt ein Modell direkt. Budgetprüfungen und Aktivität-Aufzeichnungen bleiben bestehen.

## Was er liest { #what-it-reads }

Der Assistent kann für eine Anfrage mehrere [Räume](console.md#rooms) nutzen. Um einen gespeicherten Bericht zu lesen oder über einen Vorschlag zu entscheiden, musst du weiterhin allen verwendeten Räumen angehören, auch denen, aus denen der Vorschlag nichts zitiert. Das gilt auch für Skills und Kontextdateien. Wenn du einen Raum verlässt, verlierst du den Zugriff auf diese Ergebnisse.

Wenn eine Suche Trainingsbeispiele aus einem Raum verwendet, gilt dieselbe Regel für die erzeugten Varianten, ihre Begründungen und die ausgewählten Änderungen. Personen außerhalb des Raums sehen weiterhin die Bewertungen und den Fortschritt.

Wenn du eine vorgeschlagene Änderung testest, bleiben ihre Anweisungen auch bei öffentlichen Fragen privat. Um die Evaluierung zu öffnen, musst du allen Räumen angehören, aus denen die Änderung stammt. Für die Antwort und ihre Bewertung brauchst du zusätzlich Zugriff auf die Räume, aus denen die Frage stammt.

Was der Assistent liest, wird für ihn zusammengestellt, aus
den Runs des Agents der letzten 30 Tage:

- negativ bewertete Antworten, die mit Kommentar zuerst;
- Runs, die fehlgeschlagen sind, an ein Budget stießen oder von einem Guardrail
  blockiert wurden;
- positiv bewertete Antworten, als Kontrast.

Ein [späteres Ergebnis](#outcomes) zählt wie eine Bewertung: ein `bad` mit den
negativ bewerteten Antworten, Label und Notiz als deren Kommentar gelesen, ein
`good` als Kontrast. Ein unbewerteter, erfolgreicher Run sagt nichts aus und wird
nicht gelesen.
Ebenso wenig ein Test aus dem Testpanel des Builders, der Run eines Delegierten
oder die [Arbeit der Plattform](governance.md#what-the-dashboards-aggregates-show).

Der eingebaute Assistent hat keine Tools. Ein an seiner Stelle gewählter
Hilfsagent darf `thinking`, `knowledge`, `context` oder `skills` binden und nichts, das
weiter reicht; einer, der sucht, bekommt die Wissensdatenbanken des Agents, den
er verbessert. Beim Verbessern eines Agents sind seine Anweisungen die
Verbesserungsanweisungen aus den Einstellungen des Datasets oder die
eingebauten - nie die seiner eigenen veröffentlichten Version. Eine
Verbessern-Sitzung eines Skills führt ihn so aus, wie er veröffentlicht ist, mit
seinen eigenen Anweisungen.

**Er lernt nur aus Trainingsfällen.** Neben bewerteten Chats liest der Assistent fehlgeschlagene Trainingsantworten, bestätigte Regressionen, Bewerterbegründungen und Prüfungsnotizen aus zugänglichen [Datasets](datasets.md). Er erhält Trainingsquoten nach Tag und Bewerterkriterium sowie die Anzahl behobener und neuer Fehler. Kontrollfragen, Antworten und Bewertungen gelangen nie in seinen Prompt. Runs des Bewerters und des Assistenten bleiben ausgeschlossen.

Gibt es mehr zu lesen, als in eine Anfrage passt, werden die Runs zuerst in
Gruppen gelesen, und die Vorschläge entstehen aus dem, was jede Gruppe zeigte.

Wird das Konto einer Person, deren Daten als Beleg dienen, während der Modellverarbeitung gelöscht, wird das gesamte erzeugte Ergebnis verworfen: Zusammenfassungen, vorgeschlagene Inhalte und die aufgezeichneten Modelleingaben und -ausgaben des Helfers. Der Auftrag endet mit einer Erklärung und kann mit aktuellen Belegen neu gestartet werden. Bereits entstandene Kosten bleiben erfasst.

### Später gemeldete Ergebnisse { #outcomes }

Ob eine Antwort funktioniert hat, zeigt sich oft erst nach dem Run: Der Kunde hat
geantwortet, der Deal ist abgeschlossen, die E-Mail kam zurück. Melden Sie es mit
`POST /runs/{run_id}/outcomes` - ein `label` wie `deal_won`, ein `verdict` aus
`good`, `bad` oder `neutral` und optional `value`, `note` und wann es geschah -
oder lassen Sie einen Agenten es mit dem Plattform-Tool `report_run_outcome`
melden. Beides braucht `runs:view` und `agents:run`, sodass ein schreibgeschützter
Schlüssel keine Belege schreiben kann, und ein noch laufender Run wird abgelehnt.
Dasselbe Label erneut zu melden ersetzt es, ein wiederholendes System zählt also
nicht doppelt; ein Run hält höchstens 20 Labels.

Ein `bad`-Ergebnis wird dann hier gelesen, und ein mit **Zum Dataset hinzufügen**
aus dieser Antwort behaltener Fall übernimmt es als Notiz, wenn niemand die
Antwort kommentiert hat; Evals dieses Datasets messen daran. Die Run-Details in
Aktivität listen seine Ergebnisse. Eine Notiz sind die Worte der meldenden Person:
ihr Datenexport enthält sie, und ihre Löschung entfernt sie überall, wohin sie
kopiert wurde.

### Jedes Zitat wird geprüft { #every-quote-is-checked }

Jeder Vorschlag hat eine Begründung und die Belege dahinter: die Runs, auf die er
sich stützt, und Zitate daraus. Bevor jemand einen Vorschlag sieht, wird jedes
Zitat Wort für Wort mit dem Run abgeglichen, den es nennt. Ein Zitat, das dort
nicht steht, ein Run, der nicht zu den gelesenen gehört, und alles über zwölf
Einträge oder sechshundert Zeichen hinaus wird verworfen, und der Vorschlag sagt,
wie viele es waren. Das Lesen von Assistentenaufträgen, Ergebnissen und
vorgeschlagenem Text erfordert `runs:view`: erzeugte Zusammenfassungen und
Änderungen können auch ohne ausdrückliche Zitate Gesprächsinhalte enthalten.

Die Prüfung belegt, dass ein Zitat in seinem Run steht, nicht, dass es zu dem
passt, was es stützt: Ein echtes Zitat über etwas anderes besteht sie. Deshalb
nennt ein Befund von Prüfen die Zeile der Änderung, um die es geht, und diese
Zeile muss Teil der Änderung sein. Die Leiste zeigt sie über den Zitaten des
Befunds, damit der Leser beurteilen kann, ob sie sie stützen. Ein Befund, die
Änderung sei belegt, dem kein prüfbares Zitat bleibt, wird nicht gezeigt.

Endet eine Anfrage an den Assistenten - Prüfen oder Verbessern über die API - bei geöffnetem Evals-Tab, zeigt ein Ergebnisdialog die Anzahl geprüfter Antworten, vorgeschlagene und gespeicherte Änderungen sowie abgelehnte Vorschläge mit Gründen. **Ergebnis ansehen** öffnet ihn erneut. Ein leeres Ergebnis erklärt, dass nichts anwendbar war, ohne erwartete Wirkung. Wirkungstext mit rohen Run-Kennungen wird durch eine Beschreibung mit der Anzahl verlinkter Quellantworten ersetzt.

Jeder geänderte Text - Anweisungen, eine Tool-Beschreibung, eine Context-Datei - erscheint als Diff: entfernte und hinzugefügte Zeilen mit markierten geänderten Wörtern, einige unveränderte Zeilen um jede Änderung und der Rest eingeklappt, einheitlich oder auf einem breiten Bildschirm nebeneinander. Jede Änderung behält Begründung und verlinkte Belege; jeder Beleg ist nach dem benannt, was er ist - eine Testfrage aus dem Dataset (**Testfrage 2**) oder ein echtes Gespräch (**Gespräch 1**) - mit der gestellten Frage, und der Helfer wird angewiesen, ihn genau unter dieser Bezeichnung zu zitieren. Run-Kennungen in einer Begründung erscheinen unter derselben Bezeichnung.

Nach einer abgeschlossenen Prüfung können Leser mit `runs:view` Antworten beider Seiten im Dialog vergleichen und die vollständige Prüfung öffnen. Vorher fordert der Dialog zum Prüfen auf. Ohne Vorschläge wird keine Vorschlagskarte angezeigt.

## Vorschläge { #suggestions }

Vorschläge aus einer Verbesserungssitzung, aus Prüfen oder aus der API warten in der
Sektion **Vorschläge** auf dem Tab **Evals** des Agents. Jeder Vorschlag zeigt die Passage, die er ändert, in ihrem Umfeld, die
Begründung und die Belege, und über jeden wird einzeln entschieden:

| Aktion | Was passiert |
|---|---|
| **Annehmen** | Die Änderung wird in den Entwurf geschrieben. Nichts wird veröffentlicht. |
| **Bearbeiten** | Ihre eigene Formulierung wird statt des Vorschlags angenommen. Bei Anweisungen öffnet sich der ganze Text: die aktuelle Version neben der vorgeschlagenen, die Sie bearbeiten, mit beim Tippen neu gezeichnetem Diff. Gespeichert wird nur die vorgeschlagene Passage; Text außerhalb ändern Sie im Anweisungseditor. |
| **Verwerfen** | Festgehalten; bis zur nächsten Veröffentlichung des Agents schlägt keine spätere Anfrage, keine Prüfung der eigenen Änderungen und keine Verbesserungssitzung es wieder vor. |
| **Rückgängig** | Kehrt die Entscheidung um, solange sie noch zum Entwurf passt. |

Ein Vorschlag, dessen Text Zeichen enthält, die ein Mensch nicht sehen kann - ein
Steuerzeichen außer Zeilenumbruch oder Tabulator, ein Steuerzeichen für die
Schreibrichtung, ein Unicode-Tag-Zeichen -, wird nicht erfasst, und ein früher
gespeicherter wird von einer Prüfung und bei **Annehmen** abgelehnt; ebenso ein
solcher Vorschlag für einen Skill oder eine Context-Datei, eine Suchvariante, ein
aus einer Idee erstellter Skill und die eigene Formulierung einer Person. Zeichen ohne Breite werden durchgelassen, und jeder
Diff schreibt sie mit ihrem Code aus und sagt das. Ein Windows-Zeilenende oder ein
einzelner Wagenrücklauf gilt als Zeilenumbruch und wird so gespeichert.

Ein im Schritt **Änderungen** einer Improve-Sitzung umformulierter Vorschlag
zeigt diese Formulierung, markiert mit **Im Schritt Änderungen umformuliert**:
Sie schreibt **Annehmen**, und **Bearbeiten** beginnt mit ihr.

Ein Vorschlag verankert sich daran, wo seine Passage stand und was sie umgab,
nicht am Text allein, sodass eine Zeile, die zweimal vorkommt, dort geändert
wird, wo es gemeint war. Hat sich der Entwurf weiterbewegt - die Passage wurde
entfernt oder eine Tool-Beschreibung von Hand geändert -, sagt der Vorschlag, dass
er **nicht mehr zum Entwurf passt**, und lässt sich nur verwerfen. Rückgängig
verweigert sich ebenso, wenn der angenommene Text danach von Hand bearbeitet
wurde: Es würde diese Änderung verwerfen.

Eine von Hand verschobene Passage, oder eine neben einer zuvor angenommenen
Änderung, wird weiter gefunden, solange sie nur einmal vorkommt und eine ganze
Zeile ist, mindestens 40 Zeichen lang ist oder eine Seite ihrer Umgebung behalten
hat. Einer kürzeren Wendung, etwa einem Betrag, folgt der Vorschlag nicht in einen
anderen Satz: Er passt dann nicht mehr zum Entwurf.

Die Leiste hat zwei Tabs, jeder mit einer Anzahl. **Zu prüfen** zeigt jeden noch
wartenden Vorschlag vollständig. **Entschieden** klappt jeden angenommenen,
bearbeiteten oder verworfenen auf eine Zeile zusammen, die die Art der Änderung -
Anweisungen, eine Tool-Beschreibung, eine Einstellung, ein neuer Skill -, die
Entscheidung und den Zweck nennt; das Öffnen der Zeile zeigt die Änderung und
Rückgängig. Beide Tabs gruppieren Änderungen nach Art. Die Leiste öffnet auf Zu
prüfen oder auf Entschieden, sobald nichts mehr zu prüfen ist.

Ein neueres Verbessern ersetzt die wartenden Vorschläge; Prüfen fügt seine
stattdessen hinzu. Das Veröffentlichen des Entwurfs schließt sie: Ihre
Entscheidungen sind endgültig, und die Leiste zeigt sie und den Rest dessen, was
der Assistent vor der Veröffentlichung gemeldet hat, nicht mehr an, denn all das
betraf einen Entwurf, der jetzt eine Version ist. Sie bleiben mit ihren
Entscheidungen gespeichert. Eine Anfrage, die bei der Veröffentlichung noch läuft,
zeigt ihre Ergebnisse, sobald sie fertig ist.

Eine Änderung, die der Assistent vorschlägt und die sich nicht speichern lässt,
verschwindet nicht stillschweigend. Die Leiste führt sie unter **weitere Ideen,
die der Assistent nicht hinzugefügt hat** auf, mit dem Grund: Die Stelle, die sie
ändert, steht nicht in den Anweisungen oder kommt mehr als einmal vor, der Agent
hat kein solches Tool, die Einstellung darf der Assistent nicht ändern. Der
Worker protokolliert dieselben Gründe. Eine Stelle, die mit begradigten
Anführungszeichen, ohne Backticks oder mit zusammengezogenen Zeilen kopiert
wurde, findet trotzdem den Text des Entwurfs.

### Mit Evals prüfen { #check-with-evals }

**Mit Evals prüfen** führt ein [Dataset](datasets.md) gegen die Basis des
Entwurfs aus - die zuletzt veröffentlichte Version - mit allen wartenden
Vorschlägen angewendet, neben dieser Version im selben
[Eval Run](evals.md#a-baseline-in-the-same-run). Ein Wächter kann die Produktion
auf einer älteren Version halten; die Prüfung misst nie gegen sie, sodass das,
was die neueste Version geändert hat, auf beiden Seiten steht und nie einem
Vorschlag angelastet wird. Hat sich der Entwurf von seiner Basis entfernt - durch
eigene Änderungen oder früher angenommene Vorschläge -, ist der Entwurf selbst die
Baseline, frisch ausgeführt statt aus einem früheren Run übernommen, sodass die
Vorschläge der einzige Unterschied sind; die Schätzung berechnet auch diese Seite
mit ein. Die Seiten heißen, was sie sind, im Dialog und am Run: „v2 + 1
Vorschlag“ gegen „v2“ oder „Entwurf + 2 Vorschläge“ gegen „Entwurf“. Durch die
Prüfung wird nichts angenommen, und der Entwurf ändert sich nicht. Solange ein
wartender Vorschlag nicht mehr zum Entwurf passt oder mit einem anderen
kollidiert, wird die Prüfung abgelehnt, bis er angenommen oder verworfen ist:
Der Run misst genau das, was wartet.

Statt eines Datasets kann die Prüfung eine der [Suites](evals.md#suites) des
Agents ausführen: ihr Dataset, in ihrer Umgebung. Der Run vergleicht die beiden
Seiten wie jede Prüfung und sagt, sobald er abgeschlossen ist, auch, wie die
Suite geurteilt hätte: bestanden, nicht bestanden oder ohne Ergebnis, und warum,
nach dem Schwellenwert, den die Suite beim Start der Prüfung hatte. Das steht am
Run und neben der Prüfung in der Leiste, so formuliert wie die eigenen Ergebnisse
der Suite.

Die Leiste fasst jede abgeschlossene Prüfung in einem Satz zusammen, der auf
ihren Run verlinkt - „audit-smoke würde nicht bestehen: verschlechtert »Do you
ship to Canada?«“ oder was sie auf dem Dataset verschlechtert und behoben hat.

Die Prüfung ist keiner der Runs der Suite: Sie steht in keinem Verlauf,
benachrichtigt niemanden, und Annehmen richtet sich nach dem Urteil des Runs
selbst. Eine Skill- oder Kontextänderung, die auf einer Suite des Agents geprüft
wird, auf dem sie läuft, bekommt dasselbe.

Jeder Fall wird fest dem Training oder der Kontrolle zugeordnet, auch über Dataset-Versionen hinweg. Die Dataset-Einstellungen bestimmen den Kontrollanteil nur für künftige Fälle (standardmäßig 50%); die eigenen Testfragen eines Skills sind alle Kontrollfragen, und ihr Anteil lässt sich nicht senken. Vorschlagsprüfungen messen ausschließlich Kontrollfälle; eine Verbesserungssitzung teilt die Fragen für jeden ihrer Versuche mit dem Anteil neu auf, den das Dataset beim Start der Sitzung hatte, und misst jeden Versuch auf seinem eigenen Kontrollteil. Beide benötigen mindestens fünf bewertbare Kontrollfragen.

Kopien von Trainingsfragen oder Quellbelegen werden anhand normalisierter Eingaben und der Quell-Run-ID ausgeschlossen, auch bei manueller Eingabe oder Generierung. Unter dem Minimum stoppt eine Sitzung mit `no_data` oder lehnt den Schritt ab, der zu wenige testen würde, und nennt die fehlende Anzahl. Der Run kennzeichnet beide Teile und ausgeschlossene Kopien. Normale Suites und Beförderungsschranken zählen weiterhin alle Fälle.

Eine Verbesserungssitzung fixiert Dataset-Version, Kontrollanteil und Chat-Belegidentitäten. Ein späterer Versuch lernt aus den Trainingsergebnissen seiner eigenen Aufteilung, sodass eine Frage, die ein Versuch zurückgelegt hat, beim Schreiben des nächsten helfen kann; neue Chats, neue Fälle und ein geänderter Kontrollanteil ändern nicht, was die Sitzung misst. Auf verschiedenen Fragen gemessene Versuche werden danach verglichen, was jeder gegenüber seiner eigenen Ausgangsfassung geändert hat, nicht nach ihren Bestehensquoten.

Ein späterer Versuch lernt aus den Antworten, die der Agent selbst gegeben hat - denen seines Entwurfs, aus der Ausgangsfassung der letzten Prüfung -, nie aus einer nur vorgeschlagenen Fassung, die der Entwurf nicht enthält: der eines früheren Versuchs, der von einer Wissensprüfung gemessenen oder einer, die eine Skill- oder Kontextdatei-Änderung liefert. Von jedem früheren Versuch liest er das Urteil und nur, wie viele zurückgelegte Fragen er behoben und beschädigt hat, nie, was der Versuch geändert hat: Jeder Versuch legt seine eigenen Fragen zurück, neu gezogen, sodass eine frühere Änderung aus Fragen entstanden sein kann, an denen dieser Versuch gemessen wird.

Die Kriterien, die ein früherer Versuch bewegt hat, zählen nur auf den Lernfragen dieses Versuchs; hat seine Prüfung keine davon bewertet, erfährt der Helfer das, statt Nullen zu sehen. Gelesen werden höchstens sechs zuletzt gemessene Versuche.

Eine Prüfung zählt als Test des Entwurfs, sobald der Entwurf genau das ist, was
sie geprüft hat - jeder geprüfte Vorschlag angenommen und sonst nichts geändert -,
sodass der Veröffentlichungsdialog ihr Urteil meldet; nach einer weiteren
Änderung sagt er, dass dieser Test veraltet ist. Eine Prüfung, die am Entwurf
selbst gemessen wurde, zählt nie: Sie sagt nichts über den Entwurf gegenüber der
veröffentlichten Version, die er ersetzen würde. Eine Prüfung schickt von sich aus
nichts zur [Prüfung](datasets.md#review) eines Datasets, da nichts angenommen
wurde; ihre Run-Seite sagt das neben **Nicht bestandene Fälle zur Prüfung
senden** (Send failed cases to review).

Jeder Vorschlag nennt die Wirkung, die er erwartet. Die Leiste zeigt sie neben
den Eval Runs, die die Vorschläge geprüft haben, sodass Sie die Vorhersage mit
dem vergleichen können, was die Runs ergaben.

## Konfiguration { #configuration }

Abgeschlossene Improve-Sitzungen zeigen Ergebnis, gespeicherte Änderungen und geänderte Antworten gemeinsam. Die erste Antwort ist zum Vergleich geöffnet; Verschlechterungen stehen zuerst. Eine wiederverwendete Ausgangsantwort wird aus ihrem ursprünglichen Run gelesen. Skill-Ergebnisse zeigen die Auswirkungen je Agent neben den Änderungen; Anwendung bedeutet keine Verbesserung für alle. Registerkarten über dem Ergebnis bieten **Ergebnis**, **Änderungen**, **Testfragen** und **Versuche**. **Analyse** und **Entscheidung** bleiben unter **Sitzungsdetails**; bestehende Links funktionieren weiter. Entscheidungsaktionen erscheinen nur bei einer verfügbaren Entscheidung.

**Versuche** öffnet standardmäßig die erste Karte, **Testfragen** den Abschnitt **Fragen prüfen**. Historische **Änderungen** nutzen die volle Breite und lassen einen leeren Wissensabschnitt weg.

Neben dem Text kann der Assistent eine Änderung an einigen Teilen der
Konfiguration eines Agents vorschlagen. Jede ist ein Vorschlag wie jeder andere,
einzeln in der Leiste entschieden und mit Namen gezeigt: das Modell, die
Wissensbasis, die Context-Datei, die Capability oder der MCP-Server, auf die sie
sich bezieht, nie eine Kennung.

| Teil | Was ein Vorschlag tun kann |
|---|---|
| Beschreibung | Sie setzen |
| Modell | Das Modellprofil wechseln |
| Modelleinstellungen | Temperatur, Top-p, maximale Tokens, Timeout oder parallele Tool-Aufrufe setzen |
| Schrittlimit | `max_steps` setzen |
| Capabilities | Eine hinzufügen oder entfernen oder ihre Einstellungen ändern - nur dort, wo die Einstellungen allein die Qualität betreffen, etwa wie viel Wissen abgerufen oder wann kompaktiert wird; Einstellungen, die eine URL, eine Domain, eine Verbindung, einen Anbieter oder personenbezogene Daten erreichen, ändern sich nie, und Subagents werden nie hinzugefügt oder umkonfiguriert. Eine Capability, deren Tools über das Deployment hinausreichen - ins Web, in einen Browser oder auf einen Desktop, in einen Messaging-Kanal oder ans Telefon, zu einem eingebundenen Dienst, zu einem nativen Konto wie Gmail oder Teams, in eine Sandbox, in einen Workflow oder zu einem anderen Agent -, wird nie hinzugefügt. Eine Schutzmaßnahme - Guardrails - lässt sich nur hinzufügen: nie entfernen oder umkonfigurieren, gleich, wie der Vorschlag sie nennt |
| Freigabe | Eine Capability oder eines ihrer Tools zuerst fragen lassen |
| Spezialisten | Die Beschreibung eines eingebetteten [Spezialisten](reference/capabilities.md#delegation) umschreiben |
| Wissensbasen | Eine binden oder lösen |
| Context-Dateien | Eine binden oder lösen |
| MCP-Tools | Ändern, welche Tools eines gebundenen Servers der Agent aufrufen darf |

Alles andere ist überhaupt kein Vorschlag: Eval-Suites und ihre Schwellen,
Datasets, Budgets, Observability und ein festgelegter Delegat werden vom
Assistenten nie geändert. **Bearbeiten** funktioniert bei einem einzelnen Wert
oder einem Text - einer Einstellung, dem Schrittlimit, einer Beschreibung; alles
andere wird so angenommen oder verworfen, wie es vorgeschlagen wurde.

### Zugriff erweitern { #widening-access }

Der Assistent kann vorschlagen, dem Agent mehr zugänglich zu machen: eine
Capability, eine Wissensbasis, eine Context-Datei, weitere MCP-Tools. Ein solcher
Vorschlag ist mit **Erweitert den Zugriff** markiert und nennt alles, was er
hinzufügt. Er erweitert nie, was ohne einen Menschen läuft:

- Eine Capability, die er hinzufügt, kommt mit jedem ihrer Tools, das etwas
  ändert, auf Freigabe gesetzt, ganz gleich, worauf der Vorschlag selbst sie
  gesetzt hat.
- Mehr Tools eines MCP-Servers zuzulassen, lässt eine Bindung, die nach nichts
  fragte, für die schreibenden Tools um Freigabe bitten. **Rückgängig** stellt
  die Tools wieder her und lässt sie weiter fragen: Die Freigabe wieder zu
  lockern, ist die Entscheidung eines Menschen. Bei einem Server, den jede
  Person über ihr eigenes Konto erreicht, zählt ein Tool, dessen Beschreibung der
  Assistent nicht sehen kann, als schreibendes.
- Freigaben werden nur strenger: Ein Vorschlag kann eine Capability oder ein
  Tool zuerst fragen lassen, nie aufhören lassen zu fragen.
- Eine Capability, die er hinzufügt, setzt nur ihre Einstellungen und Freigaben,
  die ihre Tools zuerst fragen lassen: nie einen anderen Namen oder eine andere
  Beschreibung für ein Tool, die das Modell des Agent lesen würde, keinen
  Schlüssel und keine ausgeschaltete Bindung. Ein Vorschlag, der etwas davon
  enthält, wird nicht erfasst, und ein früher gespeicherter wird bei
  **Annehmen** abgelehnt. Die Karte zeigt die ganze Bindung, die er schreibt,
  und schreibt jedes Zeichen aus, das nichts zeichnet oder den Text darum
  umordnet, etwa `\u{202E}`.
- Eine Capability, deren Tools über das Deployment hinausreichen, wird nie
  hinzugefügt: Sie steht unter **weitere Ideen, die der Assistent nicht
  hinzugefügt hat**, zum Hinzufügen im Builder, wo ihre Grenzen festgelegt
  werden.
- Eine Capability wieder hinzuzufügen, die die veröffentlichte Version bindet
  und der Entwurf nicht mehr, gilt als Änderung gegenüber der veröffentlichten
  Bindung: Eine ausgeschaltete Bindung wird nicht wieder eingeschaltet, ihre
  Einstellungen ändern sich nur dort, wo sie allein die Qualität
  betreffen, die einer Schutzmaßnahme nie, und keines ihrer Tools fragt seltener
  um Freigabe als zuvor.

Einen Vorschlag, der eine Wissensbasis, eine Context-Datei, ein Modellprofil
oder einen MCP-Server bindet oder den Agent mehr MCP-Tools aufrufen lässt, nimmt
nur an, wer diese Änderung auch von Hand vornehmen dürfte: Jeder andere wird
abgelehnt, wie der Builder ihn ablehnen würde.

### Ein Modellwechsel { #a-change-of-model }

Ein Vorschlag, das Modell zu wechseln, sagt, was ein Run mit jedem der beiden
Modelle kosten würde, berechnet aus den letzten Runs des Agents ohne die Arbeit
der Plattform. Beruht die Berechnung auf weniger als fünf, nennt er sie eine grobe
Schätzung und sagt, aus wie vielen Runs.

Ein Modellwechsel wird erst angenommen, wenn er sich bewährt hat. **Annehmen**
bleibt deaktiviert und sagt warum, bis eine [Prüfung mit Evals](#check-with-evals)
von genau dem, was das Annehmen hinterlässt - dem Entwurf mit allen noch wartenden
Vorschlägen umgesetzt -, auf diesem Modell gelaufen ist und keine bestätigte
Regression gefunden hat. Einen anderen Vorschlag zu verwerfen oder den Entwurf zu
bearbeiten, macht die letzte Prüfung veraltet, und eine neue ist nötig.

Eine Prüfung, die einen Fall unentschieden ließ -
nichts hat ihn bewertet, oder der Provider oder ein Bewerter ist daran
gescheitert - oder zu keinem Urteil kam, hält ihn ebenfalls zurück: Bewerten Sie
die Antworten oder starten Sie die Prüfung erneut. Ebenso eine Prüfung, in der
der Agent abgestürzt ist: Beheben Sie, was gescheitert ist, und starten Sie sie
erneut.

## Skills { #skills }

Ein Skill wird auf seiner eigenen Seite unter Skills verbessert. **Verbessern**
öffnet dort eine Sitzung für die angezeigte Linie, in denselben fünf Schritten
wie bei einem Agent, und prüft die Änderung an jedem Agent dieser Linie, bevor
etwas angewendet wird - siehe [Einen Skill verbessern](skills.md#improving-a-skill).

Das Anwenden einer Skill-Änderung wirkt sofort: Jeder Agent, der der Linie des
Skills folgt, liest den neuen Inhalt beim nächsten Run. Deshalb geht eine
Skill-Änderung nur über eine
[Prüfung auf jedem Agent ihrer Linie](skills.md#checking-a-change-on-every-agent)
live: Die veröffentlichte Version jedes Agents antwortet mit dem Skill, wie er
ist, und mit der Änderung, und die Änderung wird aus dem Ergebnis dieser Prüfung
angewendet. Eine Änderung, die für eine ältere Version des Skills geschrieben
wurde, wird abgelehnt, sobald jemand den Skill seitdem geändert hat.

## Context-Dateien { #context-files }

Eine [Context-Datei](context.md) wird aus ihrem Editor auf der Context-Seite
verbessert, aus den Runs der Agents, die sie lesen. Was der Assistent
vorschlägt, ist ein neuer Inhalt, und er wartet über der Liste auf dieser Seite,
mit Begründung und Belegen und mit den Agents, an die die Datei gebunden ist - soweit Sie
sie sehen dürfen. Pro Datei wartet jeweils eine Änderung.

Sie anzuwenden wirkt sofort, wie bei einem Skill: Jeder an die Datei gebundene
Agent liest den neuen Inhalt bei seinem nächsten Run. Deshalb ist die erste
Aktion **Mit Evals prüfen**, an einem Agent, der die Datei nutzt, wobei sich nur
der Inhalt der Datei unterscheidet, und **Anwenden** sagt, bevor Sie es drücken,
für welche Agents und Umgebungen die Änderung wirksam wird, welche Eval-Suites
sie einreiht und welche Wächter sie erst bei der nächsten Promotion prüfen. Das
Anwenden benachrichtigt die Besitzer dieser Agents. Auf eine Datei, die nach dem
Vorschlag bearbeitet wurde, lässt sich die Änderung nicht anwenden: Vergleichen
Sie beide und bearbeiten Sie die Datei von Hand, oder fragen Sie den Assistenten
erneut.

Der Assistent schlägt nie den Inhalt so vor, wie er schon dasteht, und eine neue
Anfrage schreibt die bereits wartende Änderung um. Anwenden und Verwerfen nennen
die Version der Änderung, die Sie gelesen haben, und werden abgelehnt, sobald sie
sich seitdem geändert hat - bei einer Skill-Änderung wie bei einer Datei.

## Einen neuen Agent beschreiben { #describing-a-new-agent }

Die Aktion **Mit AgenticOS erstellen** im Dialog öffnet einen neuen Chat mit AgenticOS, in dessen Eingabefeld die Bitte steht, einen Agent zu bauen; gesendet wird nichts. Beschreiben Sie dort Ihren Bedarf; AgenticOS fragt, bevor er einen gewöhnlichen Entwurf anlegt. **Einen Agent daraus machen** und **Einen Skill daraus machen** unter einem Chat-Beitrag sowie die Agent-Karten von Vorschlägen und Einrichtungsvorschlägen öffnen denselben Chat mit eingetragener Bitte.

## Kosten und Budget { #cost-and-budget }

Verbessern und Prüfen sagen, was sie lesen und kosten würden, bevor etwas
ausgegeben wird, und starten mit einem zweiten Klick. Der Assistent hat ein
eigenes Monatsbudget, beim Anlegen fünf Dollar, das ein Bearbeiter des Agents
ändern kann. Eine Anfrage, die mehr kosten würde, als dem Assistenten oder der
Organisation bleibt, wird abgelehnt, bevor etwas gespeichert wird.

Auf dem Dashboard nennt die Ausgabenzeile, was der Assistent **für
Verbesserungen** gekostet hat, getrennt von den Kosten der Evals.

Die Aufbewahrung der Aktivität erhält die Gesamtkosten gelöschter bezahlter Runs einer Sitzung, ohne Fragen oder Antworten aufzubewahren. Das Entfernen alter Aktivität stellt kein Ausgabenlimit wieder her. Neue Prüfungen und Wiederholungen zählen zu diesem Betrag; auch nach einem Abbruch bleiben entstandene Kosten sichtbar.

## Zugriff { #access }

| Um | Brauchen Sie |
|---|---|
| Verbessern oder Prüfen an einem Agent zu starten | `runs:view`, Bearbeitungsrechte am Agent und die Nutzung des Assistenten |
| Einen Skill zu verbessern | `runs:view`, Bearbeitungsrechte am Skill und die Nutzung des Assistenten |
| Einen Vorschlag anzunehmen, zu verwerfen oder rückgängig zu machen | `runs:view` und Bearbeitungsrechte am Agent |
| Eine Context-Datei zu verbessern | `runs:view`, `context:edit` an der Datei und die Nutzung des Assistenten |
| Einen Vorschlag anzunehmen, der etwas bindet oder erreicht | Zusätzlich den Zugriff, es von Hand zu binden |
| Eine Skill-Änderung anzuwenden oder zu verwerfen | `skills:edit` am Skill und `runs:view` |
| Eine Änderung an einer Context-Datei anzuwenden oder zu verwerfen | `context:edit` an der Datei und `runs:view` |
| Mit Evals zu prüfen | Was ein [Eval Run](evals.md#access) braucht, und Bearbeitungsrechte am Agent; bei einer Änderung an einem Skill oder einer Kontextdatei Bearbeitungsrechte am Skill oder an der Datei und Ausführungsrechte am Agent, auf dem sie geprüft wird |

Grants zählen: Ein Mitglied mit einem Bearbeitungs-Grant an einem Agent darf
diesen Agent verbessern, wenn seine Rolle auch `runs:view` hat - Owner, Admin,
Builder oder Operator. Member und Viewer haben kein `runs:view`, also lässt ein
Grant allein sie keine Sitzung starten oder lesen.

Wenn eine API-Anfrage einen Hilfsagent auswählt, brauchen Sie sowohl Lese- als
auch Ausführungsrechte für ihn. Ein fehlender oder nicht zugänglicher Hilfsagent
liefert `404`, bevor seine Einstellungen gelesen werden oder ein Modell aufgerufen
wird, wie beim Verbessern eines Skills.

## Verfügbarkeit und Kosten { #when-ai-assistance-is-off }

Verfügbarkeit hängt von Ressourcenzugriff, Modellbereitschaft und Budgets ab. Es gibt keinen organisationsweiten KI-Schalter. Bezahlte Arbeit benötigt einen ausdrücklichen Start; das Annehmen oder Verwerfen vorhandener Vorschläge ruft kein Modell auf.

## Verbesserungssitzungen im Hintergrund { #background-improvement-sessions }

Eine Verbesserungssitzung geht Schritt für Schritt vor und wartet zwischen den
Schritten auf einen Menschen; sie übernimmt, veröffentlicht oder befördert nie
etwas. Senden Sie Dataset oder Suite an
`/agents/{agent_id}/improvements/estimate`, danach dasselbe Ziel mit
`budget_usd` an `/agents/{agent_id}/improvements`. Das Budget begrenzt die ganze
Sitzung. Der Start bezahlt nur das Lesen dessen, was schiefging: Die Sitzung
ordnet die schlechten Antworten ein, gruppiert ihre Lücken zu
Wissens-[Themen](knowledge-gaps.md#topics) und hält nach **Verstehen** mit dem
Status `waiting` an.

An einem Halt senden Sie `budget_usd` an `/{run_id}/continue/estimate`, um den
Preis des Schritts zu erfahren, der starten würde, und dann diese Schätzung mit
`confirmed: true` an `/{run_id}/continue`. Nach **Verstehen** schreibt der
nächste Schritt die Änderungen und hält nach **Änderungen** erneut an. Dort wählt
`PUT /{run_id}/selection` mit `hunk_ids` die zu testenden Änderungen, und
`PUT /{run_id}/changes/{hunk_id}` mit `edited_text` testet Ihre eigene
Formulierung statt der des Helfers; beides ist kostenlos. Der nächste Schritt
testet dann die gewählten Änderungen.

Ein Preis, der sich seit der Schätzung
bewegt hat, wird mit dem neuen abgelehnt, zur erneuten Bestätigung. Ein Schritt,
der nicht in das verbleibende Budget passt, wird abgelehnt, und die Sitzung
wartet weiter: Erhöhen Sie `budget_usd` und schätzen Sie erneut. Ein begonnener
Schritt darf enden; tatsächliche Kosten bleiben auch nach einem Abbruch sichtbar.

Der Test läuft von selbst: Die heutige und die geänderte Fassung des Agents
beantworten dieselben Fragen, und ein unentschiedener Vergleich wird im Preis des
Tests einmal wiederholt. Eine Antwort, bei der der Modellanbieter in eine
Zeitüberschreitung lief oder scheiterte, wird zuerst einzeln noch einmal gestellt,
einmal, im selben Test, wenn das restliche Budget sie deckt, damit wenige verlorene
Antworten nicht den ganzen Test wiederholen. Er endet beim Ergebnis: `ready`, wenn der Versuch den
Agent verbessert hat - seine Änderungen werden dann zum wartenden
Vorschlagspaket -, sonst `stopped`, mit dem Urteil als Grund.

Ersatzantworten werden je Modell anhand der gespeicherten Schätzung pro Frage einschließlich Bewerter berechnet; Bestätigungswiederholungen bleiben reserviert. Kosten, Tokens und Latenz enthalten den fehlgeschlagenen Versuch. Ältere Prüfungen ohne gespeicherte Preise je Modell lassen verlorene Antworten unvollständig, statt ein Wiederholungsbudget zu schätzen.

Kein Versuch
startet von selbst. **Erneut versuchen** ist dasselbe `/continue` vom Ergebnis
aus, mit einer optionalen `note`, die der Helfer neben den Belegen liest; der
Versuch schreibt neue Änderungen und hält nach **Änderungen** an, denn
**Verstehen** wird einmal pro Sitzung gelesen. Eine Sitzung macht höchstens drei
Versuche innerhalb ihres Budgets. Zwei Ergebnisse ohne Änderung nacheinander
oder ein unentschiedenes samt Wiederholung erscheinen im Ergebnis als Hinweis,
dass ein weiterer Versuch kaum hilft, nicht als Halt.

Eine Notiz, die eine Frage zitiert, an der der neue Versuch gemessen wird, wird
auf `note` abgelehnt, ebenso eine in der Sitzung eines Skills, die eine Frage
zitiert, die seine nächste Prüfung bewerten kann: Der Helfer läse, was die
Prüfung danach misst. Der Vergleich ignoriert Groß- und Kleinschreibung sowie
Leerraum und erkennt eine Kopie, keine Umschreibung; deshalb bekommt der
Architekt den Text zurückgelegter Fragen gar nicht erst. Verglichen werden nur
Fragen, die der Aufrufer lesen darf: Eine Ablehnung wegen einer Frage, die er
nicht sehen kann, würde seine Vermutung bestätigen.

Wer eine Sitzung für den Agent starten darf - Bearbeitungsrechte, `runs:view` und
 -, darf auch ihren nächsten Schritt ausführen,
es erneut versuchen oder eine ihrer kostenpflichtigen Prüfungen bestätigen: der gewählten Änderungen, eines Wissensentwurfs oder dessen, was jede Änderung bewirkt hat. Die Sitzung hält fest, wer das tat, und die folgenden
Schritte laufen mit den aktuellen Rechten und Zugangsdaten dieser Person und werden unter ihr protokolliert; eine
vom Architekten gestartete Sitzung lässt sich daher in der Konsole weiterführen.

Der Worker prüft vor jedem Übergang Entwurf, letzte Veröffentlichung, Bewertung
und Suite-Pin: Geänderte Eingaben machen die Sitzung sofort veraltet, verlorene
Rechte stoppen sie.

Eine an einem Halt wartende, angehaltene oder fehlgeschlagene Sitzung wird außerdem sofort veraltet, sobald sich ihr Agent oder ihr Fragensatz ändert; eine fertige, deren Entwurf sich ändert, während im Tab Bauen über ihren Kandidaten entschieden wird, schließt erst nach ihrer Woche. Eine Sitzung, die sieben Tage an einem Halt oder bei ihrem
Ergebnis liegen bleibt, schließt als veraltet, mit dem Grund `expired`. Ein Agent
hat jeweils eine offene Sitzung - in der Warteschlange, laufend, wartend, fertig,
angehalten oder fehlgeschlagen -, daher beantwortet der Start einer weiteren
`409`, bis die offene endet. Ersteller oder Organisationsadministratoren können
`/{run_id}/cancel` aufrufen.

Das Stoppen erfordert kein `runs:view`. Ohne diese Berechtigung enthält die Antwort nur `id` und `status`, ohne Budget, Dataset, Fortschritt oder Fehler-Metadaten.

Wer den letzten Schritt ausgeführt hat, wird an jedem Halt und bei jedem Ende
benachrichtigt: Analyse gelesen, Änderungen zur Prüfung bereit, geprüftes
Ergebnis, angehalten, fehlgeschlagen oder veraltet, außerhalb des Assistenten
entschieden, und eine abgeschlossene Wissens- oder Zuordnungsprüfung. Die
Sammlung oder einzelne Sitzung zeigt gespeicherte Schritte, Aufgaben-IDs, Urteile
und Kosten; eine offene Sitzungsseite folgt jedem Schritt über
Live-Änderungsereignisse.

Jeder Versuch legt eigene Fragen zurück. Die Testfragen werden für jeden Versuch
neu aufgeteilt - derselbe Anteil wie in den Dataset-Einstellungen, gezogen aus
Sitzung und Versuch, sodass ein Versuch immer dieselben zieht -, und die
Aufteilung wird eingefroren, wenn sein Test startet: Die Wiederholung eines
unentschiedenen Vergleichs, ein Test gewählter Änderungen, Einzelprüfungen und
die Prüfung eines Wissensentwurfs messen darauf.

Zuerst werden die Fragen
zurückgelegt, die der Test eines Versuchs messen kann - bewertbar, im Set nur einmal gestellt
und keine Kopie des Materials der Sitzung -, sodass eine Kopie des Materials nur
dann einen Platz bekommt, wenn zu wenige übrig sind.

Jeder Versuch braucht mindestens fünf bewertbare zurückgelegte Fragen. **Erneut versuchen** (Try again) prüft das, bevor etwas ausgegeben wird: Können die Fragen der Sitzung
einem neuen Versuch keine fünf geben, wird es abgelehnt - die Fragen stehen mit
dem Start der Sitzung fest, also geht es weiter, indem man sie beendet und eine
neue mit mehr Fragen startet. Ein Schritt, der trotzdem weniger testen würde,
wird mit der Zahl der fehlenden Fragen abgelehnt, und sein Halt sagt es in
`next_step_blocked` - in der Sitzung, der Liste wartender Sitzungen und der
Benachrichtigung.

`held_out` jedes Versuchs sagt,
auf wie vielen Fragen er gemessen wird: gezählt von seinem Test, davor von der
Analyse oder seiner Ziehung. Die Schätzung beim Start nennt den `held_out` des
ersten Versuchs, bevor die Sitzung besteht, so gezählt, wie seine Analyse ihn
zählen wird.

Eine Sitzung, deren **Erneut versuchen** abgelehnt würde, sagt den Grund, bevor jemand es
drückt, in `try_again_blocked`: `nothing_to_learn`, wenn keine Antwort, die der
nächste Versuch lesen würde, noch fehlschlägt, oder `missing_holdout` mit der
Zahl der Fragen, die einem weiteren Versuch fehlen. Dafür wird nichts bepreist.

Der Helfer liest die Antworten
auf die übrigen Fragen eines Versuchs, nie auf die zurückgelegten. Da Versuche
auf verschiedenen Fragen gemessen werden, vergleicht das Ergebnis sie danach,
was jeder gegenüber seiner eigenen Ausgangsfassung geändert hat - neu behoben
minus neu verschlechtert, im Verhältnis zur Zahl der zurückgelegten Fragen -,
und die Bestehensquote eines Versuchs bleibt in seinen Details. Der beste
Versuch hat das beste Urteil, dann die größte solche Änderung.

Nach dem Ergebnis macht `/{run_id}/rounds/{number}/select` einen gemessenen
Versuch zum wartenden Kandidaten, nach erneuter Prüfung von Basis und Zugriff.
Die optionale Zuordnung von Wirkungen zu Änderungen nutzt
`.../attribution/estimate` und `.../attribution`. Der Start verlangt
`confirmed: true` und die geprüfte Summe `estimate_usd`; eine höhere neue
Schätzung wird abgelehnt. Jede wartende Änderung wird einzeln gegen dieselbe
Basis und die Fragen des Versuchs getestet. Die Kosten belasten das
Sitzungsbudget. Die Zuordnung akzeptiert oder veröffentlicht nichts und ersetzt
nicht das gemeinsame Urteil des Versuchs.

### Der Verbessern-Assistent { #the-improve-wizard }

Öffnen Sie **Verbessern** in der Werkzeugleiste des Agententabs **Evals**, über das Abzeichen **Braucht Aufmerksamkeit** in der Agentenliste, über die Dashboard-Karte oder über **Wissenslücken**. Hatte die aktuelle veröffentlichte Version in den letzten 30 Tagen negativ bewertete Antworten oder fehlgeschlagene Runs, trägt Verbessern einen Hinweispunkt. Die Dashboard-Karte **Verbesserungen, die auf Sie warten** zeigt Sitzungen, die auf eine Entscheidung warten.

Derselbe Punkt markiert die Tabs des Agenten, in denen etwas auf Sie wartet. **Evals** trägt ihn aus diesen Gründen, bei einer durchgefallenen Suite oder einer Verbessern-Sitzung, die auf Sie wartet, und **Wissenslücken** bei offenen Lücken; den Grund nennen der Hinweis beim Überfahren des Tabs und der Screenreader. Ein Agent mit **Braucht Aufmerksamkeit** in der Agentenliste oder auf der Dashboard-Karte öffnet sich im Tab **Evals**.

Jedes **Verbessern** öffnet die offene Sitzung des Agents - laufend, auf Sie wartend, beim Ergebnis oder angehalten oder fehlgeschlagen - und startet eine neue, sobald diese Sitzung als Entwurf behalten, veröffentlicht, verworfen, abgebrochen oder geschlossen wurde; sie bleibt dann im [Verbesserungsverlauf](#improvement-history) des Agents. **Beenden und eine neue starten** neben einer offenen Sitzung beendet sie zuerst.

Eine Sitzung liegt unter `/agents/<agent>/improve/<session>`; die Seite lässt sich schließen und wieder öffnen, während die Arbeit weiterläuft. Jeder Bildschirm verlangt höchstens eine Entscheidung, nennt, wer dort was entschieden hat, und legt erweiterte Optionen unter **Details anzeigen**. Jeder Bildschirm beginnt mit Zahlen und kleinen Diagrammen, jeder Zustand ist mit einem Symbol und nicht nur einer Farbe markiert; vollständige Antworten, Zitate und Gründe warten in aufklappbaren Karten. Eine Zeile über den Schritten nennt den Zustand der Sitzung - **In Bearbeitung**, solange ein Schritt läuft, und an einem Halt, worauf sie wartet: **Wartet auf Sie: sehen Sie sich an, was schiefging** oder **Wartet auf Sie: prüfen Sie die Änderungen** - und was sie von ihrem Limit ausgegeben hat.

Ein Schritt öffnet sich, sobald er Arbeit zu zeigen oder eine Entscheidung zu erfragen hat. Die Seite folgt dem Schritt, auf dem die Sitzung steht; nachdem Sie einen anderen geöffnet haben, führt **Zum aktuellen Schritt** dorthin zurück. An einem Halt trägt die Fußzeile den nächsten Schritt mit seinem Preis, zum Beispiel **Nächster Schritt: Änderungen schreiben · ca. $0.04**; nichts wird ausgegeben, bevor Sie ihn drücken. Hat sich der Preis seit der Anzeige bewegt, sagt die Fußzeile das - **Der Preis hat sich auf ca. $0.05 geändert. Drücken Sie erneut, um fortzufahren.** -, und kostet der Schritt mehr, als der Sitzung bleibt, lässt sich ihr Limit gleich dort erhöhen.

**Start.** Improve öffnet einen Dialog über dem Agent Builder. Wählen Sie das Dataset im Hauptformular; der eigene Testsatz des Agents ist ausgewählt, wenn er vorhanden ist. Feedback-Zähler fassen die Belege zusammen. Fehlt ein geeigneter Satz, schätzt **Testfragen für mich schreiben** zunächst die Kosten für Fragen aus bewerteten Antworten und Themen ohne Beispiele, bevor etwas geschrieben wird. Hat das Dataset Hinweise für den Verbesserungshelfer, zeigt der Dialog sie mit der Person, die sie zuletzt geändert hat: ein Mitglied mit Namen, wer gegangen ist, als ehemaliges Mitglied.

Analysekosten und Ausgabenlimit der gesamten Sitzung erscheinen vor **Verbesserung starten**. Jeder weitere Schritt hat eine eigene Schätzung und wartet auf Ihre Entscheidung. **Details anzeigen** enthält das Ausgabenlimit, die Fragenaufteilung, den heutigen Test und einen Link zu den Helfereinstellungen des Datasets. Nach dem Start öffnet die laufende Sitzung ihre eigene Seite. Das Schließen des Einrichtungsdialogs führt zum Agent zurück; bestehende `/improve/new`-Links öffnen denselben Dialog.

1. **Verstehen.** Ein Satz und ein Balken zählen die Probleme, die im Agent oder seinen Skills zu beheben sind, und die Informationen, die in der Wissensdatenbank fehlen; sobald ein Versuch geprüft ist, nennt eine Zeile die noch fehlschlagenden Kriterien, die der Helfer einem Skill zugeordnet hat - sie werden im Skill behoben, nicht in den Anweisungen des Agents. Beispiele, deren Lücken in ein Wissenslücken-Thema fielen, bilden eine Karte, ebenso eine Frage, die sowohl als Testfrage als auch in einem Gespräch gestellt wurde. Eine Karte zeigt die Frage und lässt sich zur Antwort, zu den Kommentaren, zur Bewertung einer Testantwort - der Note, die der Bewerter jedem Kriterium gab, und ob jede Regel erfüllt ist - und zum Grund aufklappen, warum sie zählt: die Bewertungen, bei denen sie durchfiel, wie eine Person sie bewertete und warum der Klassifikator sie dort einordnete. Positiv bewertete Antworten und solche, an denen der Klassifikator nichts auszusetzen fand, landen automatisch unter **Kein zu behebendes Problem**; in diesem Schritt wird nichts von Hand eingestellt. Eine Antwort, deren Thema inzwischen ein Dokument abdeckt, zählt unter **Schon in der Wissensdatenbank**, mit diesem Dokument und dem Tag, an dem es hinzugefügt wurde: Für sie gibt es nichts mehr zu entwerfen. Die Sitzung hält hier immer an; **Nächster Schritt: Änderungen schreiben** bittet den Helfer um Änderungen.
2. **Änderungen.** Wie viele Änderungen vorgeschlagen und wie viele enthalten sind, dann jede Änderung als Diff mit Soll beheben, darunter eingeklappt Warum und Grundlage. Am Halt hat jede Änderung **Änderung N im Test berücksichtigen**, wovon mindestens eine angehakt bleibt, und **Formulierung ändern**, das Ihre Formulierung statt der des Helfers testet: Die Änderung ist dann mit **Von Ihnen umformuliert** markiert, und **Zurück zur vorgeschlagenen Formulierung** macht das rückgängig. **Nächster Schritt: ausgewählte Änderungen testen** startet den Test, bepreist mit dem Höchstbetrag, darunter, was er wahrscheinlich kostet - ein Test, der etwa die Hälfte der zurückgelegten Antworten erneut fragt, die er erneut fragen darf, ohne die Wiederholung, die ein unentschiedenes Ergebnis bekommt; solange er läuft, lässt sich die Liste lesen, aber nicht ändern. Wissensentwürfe bilden eine eigene Spalte mit den Entwürfen, die jemand angefordert hat. Wurde keine Änderung gefunden, listet der Bildschirm auf, was jeder Versuch probiert hat.
3. **Prüfung.** Die heutige und die geänderte Fassung des Agents beantworten dieselben Fragen in einem Test, jede mit einem Balken, wie weit sie ist; Antworten aus einem Test vor Beginn der Sitzung füllen den Balken der heutigen Fassung sofort. Dann die Phasen, jede als erledigt, laufend oder nicht begonnen markiert: fragen, bewerten und die Antworten mit geändertem Ergebnis erneut stellen. Der Test läuft von selbst, und das Ergebnis öffnet sich, wenn er fertig ist. **Vollständige Prüfung öffnen** führt zum Eval-Run.
4. **Ergebnis.** Zuerst, was die Sitzung ergeben hat, in Sätzen aus den Urteilen - welcher Versuch den Agent verbessert hat, oder dass keiner es tat und welcher ihn verschlechtert hat - mit den Themen, die in der Wissensdatenbank fehlen, und dem Grund, warum die Sitzung angehalten hat. Eine Frage besteht erst, wenn jedes Kriterium besteht, nach dem sie bewertet wird; ein Versuch, der ein Kriterium behoben hat, während andere weiter nicht erfüllt sind, lässt deshalb keine Frage kippen: Sein Urteil ist **Besser bei Kriterien**, und der Satz nennt jedes Kriterium mit der Zahl der zurückgelegten Fragen, die es vorher und nachher bestanden haben - *Versuch 1 hat Quote Builder bei 1 Kriterium verbessert: price break 9/40 → 40/40* -, dann die Kriterien, die weiter nicht erfüllt sind, mit dem Skill, dem der Helfer jedes zugeordnet hat - *Noch besteht keine weitere Frage, weil andere Kriterien weiter nicht erfüllt sind: validity (Skill „Quote rules“)*. Ein solcher Versuch ist ein geprüfter Kandidat wie ein besserer. Einer, der ein Kriterium verschlechtert hat, ohne eine Frage zu verschlechtern, ist **Schlechter bei Kriterien** und wird genauso benannt, und ein besserer Versuch, der nebenbei ein Kriterium verschlechtert hat, sagt das neben seinen Behebungen; die Warnung beim Behalten eines solchen Versuchs nennt die verschlechterten Kriterien. Kriterien werden nach [Familie](evals.md#a-flip-is-confirmed-before-it-counts) gezählt, sodass sich die Checks einer Sache in allen Fällen gemeinsam bewegen. Eine Familie, die der Helfer einem Skill zugeordnet hat und die schlechter wurde, macht einen Versuch nicht schlechter: Der Satz sagt, dass der Agent dem Skill jetzt genauer folgt und dass der Skill das ist, was korrigiert werden muss. Ein Versuch, der Fragen verschlechtert hat, nennt trotzdem die Familien, die er verbessert hat, sodass sich der hilfreiche Teil behalten lässt, indem man es mit einem Hinweis erneut versucht. Die Zahlen ergänzen **Erfüllte Kriterien**, wie oft die Kriterien vorher und nachher auf den zurückgelegten Fragen bestanden haben, und **Noch von einem Skill blockiert**, wie viele wegen eines Skills weiter nicht erfüllt sind und welcher Skill es ist. Beide zählen die Änderung eines Kriteriums erst, wenn das erneute Fragen sie bestätigt hat, wie bei ganzen Fragen. Die Zeile eines Versuchs nennt, wie viele Kriterien besser oder schlechter wurden, und öffnet sich zu einer Tabelle aller Kriterien mit ihren Treffern vorher und nachher und ihrer bestätigten Änderung; nach der Entscheidung sagt es, welcher Versuch als welche Version veröffentlicht oder als Entwurf behalten wurde. Unter **Was Sie tun können** steht eine Hauptaktion: **Änderungen prüfen und übernehmen**, wenn ein geprüfter Kandidat wartet, **Erneut versuchen**, solange Versuche oder Budget übrig sind, **Die benötigten Dokumente entwerfen**, wenn nur Wissen fehlt, und sonst **Ohne Änderungen beenden**, neben **Neue Sitzung starten** und dem Hinweis, Testfragen dort zu ergänzen, wo der Agent schlecht antwortet. Ein fehlgeschlagener Schritt bietet zuerst an, ihn innerhalb des Ausgabenlimits zu wiederholen. Wurden zwei oder mehr Versuche gemessen, listet **Welcher Versuch bleiben soll** sie mit dem behaltenen markiert; ein anderer wird mit **Versuch N behalten** gewählt, und ein Versuch, der nicht besser war, sagt vorher, was seine Übernahme kostet - die Fragen, die er verschlechtert hat, oder dass er keinen gemessenen Gewinn bringt. Eine entschiedene Sitzung listet sie ohne Auswahl. **Erneut versuchen** nimmt einen optionalen **Hinweis für den Helfer** - was zu ändern oder zu behalten ist - und zeigt seinen Preis, bevor es startet; der neue Versuch hält bei **Änderungen** an. Ein Schritt, der anhielt, weil die Person, die ihn ausführte, den nötigen Zugriff verlor, bietet **Diesen Schritt mit meinem Zugriff fortsetzen** jedem an, der eine Sitzung starten darf. Dann die Zahlen: neu behoben und neu verschlechtert zählen nur durch erneutes Fragen bestätigte Änderungen, die noch nicht bestätigten - einmal geändert, beim erneuten Fragen aber nicht auf dieselbe Weise - stehen klein darunter, und die Zahl fehlender Wissensthemen führt zu ihrer Liste. Jeder Versuch ist eine geschlossene Zeile - sein Urteil, was er gegenüber seiner eigenen Ausgangsversion auf den von ihm zurückgelegten Fragen behoben und verschlechtert hat, was Schreiben und Testen gekostet haben - die Gesamtkosten der Sitzung samt Analyse stehen über der Liste - der beste Versuch markiert - oder, wenn jemand einen Versuch gewählt hat, der nicht besser war, als gewählt markiert. Jeder Versuch legt eigene Fragen zurück, daher werden Versuche nach ihrer Änderung verglichen und nicht nach ihren Bestehensquoten, die nur in den Details einer Zeile stehen. Eine Zeile öffnet sich zu den Balken der vorher und nachher gut beantworteten Fragen, den Kosten pro Antwort, wenn sie sich geändert haben, und jeder geänderten Frage mit ihren Antworten vorher und nachher; eine von den wiederholten Antworten nicht bestätigte Änderung wartet unter **Noch nicht bestätigt** und ist nur als möglicherweise behoben oder möglicherweise verschlechtert markiert. Ein Balken ist nur bei einer durch erneutes Fragen bestätigten Änderung grün oder rot; sonst bleibt er grau, und ein Unterschied von einer Frage oder Balken in entgegengesetzte Richtungen gilt als Rauschen. Unter **Details anzeigen** in der Zeile: **Wie wir es gemessen haben**, ein Satz dazu, wie viele Fragen der Helfer sah und wie viele zurückgelegt wurden, um das Ergebnis zu entscheiden; **Welche Änderung hat geholfen?**, wenn der Versuch zwei oder mehr Änderungen gemacht hat, mit dem Preis, jede einzeln zu testen; und nur wenn die Sitzung einen Entwurf zum Testen hat, **Prüfen, ob der Entwurf helfen würde** - als ob die Suche ihn fände oder über die echte Suche. Waren die Prüfungen Rauschen - Antworten wurden innerhalb eines Versuchs beim erneuten Stellen verschieden bewertet, oder die heutige Version erreichte zwischen Versuchen auf ihren gemeinsamen zurückgelegten Fragen unterschiedliche Werte - und war kein Versuch besser, sagt die Karte zuerst, dass der Test eine bessere Version nicht von einer schlechteren unterscheiden kann, nennt, was ihn verlässlich macht - Bewertungskriterien als Ja/Nein statt einer Skala, eine Regel für Länge und Format statt des Bewerters, mehr Fragen bis etwa 30 zurückgelegte, ein stärkeres Bewerter-Modell - und listet die verschieden bewerteten Fragen mit den Bewertungen jedes Versuchs. Neben einem besseren Versuch vermerkt sie das Rauschen nur. Versuche mit weniger als fünf gemeinsamen zurückgelegten Fragen werden nicht auf Rauschen verglichen, und die Karte sagt das. Zwei Versuche hintereinander, die nichts geändert haben oder sich nicht verlässlich bewerten ließen, bringen den Hinweis, dass ein weiterer wahrscheinlich nicht hilft; die Sitzung hält vor ihrem Versuchslimit nie von selbst an, und die Karte nennt dieses Limit erst, wenn es erreicht ist. Siehe [wenn sich die Bewertung selbst bewegt](evals.md#a-flip-is-confirmed-before-it-counts) und [wie beständig die Antworten sind](evals.md#how-steady-the-answers-are).
5. **Annehmen.** Zahlen dazu, was die neue Version behebt, verschlechtert und pro Antwort kostet und mit wie vielen Fragen sie getestet wurde, mit den Kosten pro Antwort gegenüber der heutigen Version auf den zurückgelegten Fragen. Darunter die Änderung, die übernommen wird, so wie sie gemessen wurde - eine Formulierung der Person ist als **Von Ihnen umformuliert** markiert. Ein Versuch, der nicht besser war, wiederholt die Warnung aus dem Ergebnis, lässt die automatische Prüfung abgewählt und macht **Als Entwurf behalten** zur ersten Wahl; ein Versuch, der bei Kriterien besser war, heißt nicht so und wiederholt stattdessen, was er behoben hat und was weiter nicht besteht. Die Themen, die laut dieser Sitzung noch in der Wissensdatenbank fehlen, werden gezählt - mit der Zahl derer, deren Entwurf bereit zum Hinzufügen ist, und derer mit veraltetem Entwurf - und stehen mit ihren Fragen da. Die Sitzung entwirft keines davon: Jedes bietet **Entwerfen** mit dem, was ein Entwurf höchstens kostet, zeigt **Wird entworfen…**, während der Entwurf geschrieben wird, und bietet danach **Prüfen und hinzufügen** oder **Nicht jetzt**, das ihn für die Sitzung beiseitelegt (`PUT /{run_id}/topics/{topic_id}/later`). Jeder Ort, an dem Leute den Agent nutzen, sagt, ob er sofort wechselt, nach bestandener automatischer Prüfung oder bei seiner Version bleibt. Dann **Version N veröffentlichen** oder **Als Entwurf behalten**. Enthielt der Entwurf vor dem Start der Sitzung Änderungen, sagt der Schritt, dass das Veröffentlichen auch sie freigibt, ungemessen, und **Veröffentlichen** wartet, bis auch sie bestätigt sind. Eine Bestätigung gilt für den Versuch auf dem Bildschirm, so wie er gemessen wurde: Wird ein anderer Versuch gewählt oder ändert eine neue Bewertung eines Falls sein Ergebnis, wird sie zurückgesetzt. Beides beendet die Sitzung, und dieser Schritt sagt dann, was entschieden wurde, von wem und wann, mit einem Link zur Version und der Änderung im übernommenen Wortlaut; **Änderungen** listet dann jeden Versuch. Gibt es nichts zu übernehmen, wird der Schritt übersprungen.

Ein Link auf einen Schritt, den es nicht mehr gibt - `?step=testSet` oder `?step=today` -, öffnet den Schritt, der an seine Stelle trat, **Verstehen** oder **Prüfung**, ohne einen Verlaufseintrag hinzuzufügen.

Ein fehlgeschlagener Vorschlags- oder Eval-Schritt lässt sich ausdrücklich mit `/{run_id}/retry` wiederholen; mehrfache Klicks erzeugen kein weiteres Kind. Automatische Job-Wiederholungen wiederholen keinen bezahlten Aufruf. Menschliche Entscheidungen setzen den Sitzungsstatus auf angenommen, veröffentlicht oder verworfen. Die bestätigte Aktion `/{run_id}/finish` übernimmt die geprüften Änderungen, wo Sie eine eigene Formulierung gaben in dieser, und veröffentlicht sie optional in derselben Transaktion.

Der Abschluss nennt den Versuch, den die Person angesehen hat - `attempt` sowie `candidate_spec_hash` und `result_hash` dieses Versuchs aus `iterations` der Sitzung - und wird mit `409` abgelehnt, wenn die Sitzung einen anderen Versuch hat, ihn erneut gemessen hat oder eine neue Bewertung eines Falls sein Ergebnis geändert hat: Lesen Sie die Sitzung erneut und sehen Sie ihn an. Eine Sitzung, deren Entwurf vor ihrem Start Änderungen enthielt, meldet `unmeasured_draft_edits`; diese Änderungen stehen auf beiden Seiten jeder Prüfung, also hat keine sie gemessen, und Veröffentlichen braucht zusätzlich `publish_unmeasured_edits`.

Eine als Entwurf behaltene Sitzung ist abgeschlossen: Den Entwurf veröffentlicht das übliche **Veröffentlichen** des Agents, und wenn diese Version die von der Sitzung gemessene ist, wird sie in der Sitzung eingetragen. Ersetzt eine neuere Anfrage oder Sitzung ihre Vorschläge, bleibt sie als Entwurf behalten, denn ihre Änderungen stehen weiter im Entwurf; das Verwerfen des Entwurfs beendet sie als abgelehnt. Der Abschluss kann eine Suite bei Veröffentlichung mit null erlaubten Regressionen anlegen. Übliche Berechtigungen und Veröffentlichungsprüfungen gelten weiter, und geschützte Umgebungen warten auf ihre Prüfungen. Nach ihrem Test bearbeitete Änderungen müssen erneut getestet werden.

Die Sitzungsschätzung umfasst die Einordnung schlechter Chatantworten und fehlgeschlagener Trainingsantworten anhand bearbeitbarer Wissensbasen des Agenten und die Gruppierung ihrer Lücken zu [Themen](knowledge-gaps.md#topics). Entwürfe enthält sie nicht: Ein Entwurf entsteht nur, wenn ein Mensch ihn anfordert, und wird als eigener Run bezahlt. Jeder Schritt prüft vor dem Start erneut seine vollständige Schätzung. Nur festgelegte, nicht gelöschte Quellchats und die Trainingsantworten, aus denen die Sitzung lernt, erreichen Klassifizierung oder Gruppierung; eine Trainingsantwort mit fehlendem Wissen bleibt auch Agentenbeleg, Kontrolltexte erreichen diese Helfer nie.

Eine fehlgeschlagene Trainingsantwort, der nur Schlüssel fehlen, die laut dem Bericht zur [Schlüsselabdeckung](datasets.md#key-coverage) des Agenten für dieses Dataset keine seiner Quellen enthält, zählt als fehlendes Wissen statt als Fehler des Agenten. Der Helfer liest, welche Schlüssel das sind, nach Bezeichnung, und dass der Nutzer sie liefern muss: Keine Änderung der Anweisungen kann es.

Ein Klassifizierungsfehler wird angezeigt, Quellgespräche bleiben verfügbar, und die Sitzung hält trotzdem bei **Verstehen** an. Eine reine Wissenssitzung hält an und listet die Themen auf, die in der Wissensdatenbank fehlen, damit Sie die gewünschten entwerfen, ohne leere Agentenversion. Ein Entwurf veraltet, sobald nach ihm ein Dokument zur Wissensdatenbank hinzugefügt wird, und **Neu entwerfen** schreibt ihn erneut (siehe [Den fehlenden Inhalt entwerfen](knowledge-gaps.md#drafting-the-missing-content)). Eine Entwurfsprüfung erfordert weiterhin eine eigene Schätzung und Bestätigung; das Hinzufügen bleibt eine gesonderte menschliche Entscheidung.

Eine menschliche Bewertung und ihr Widerruf berechnen den aktuell gemessenen Versuch in derselben Transaktion wie Test- und Prüfergebnisse neu. Der ausgewählte Versuch und seine Kosten bleiben bestehen. Frühere Messungen und Einzelprüfungen ersetzen nicht das aktuelle Gesamturteil. Eine Prüfung startet keinen neuen Modellaufruf, keine Veröffentlichung und keinen Umgebungswechsel. Darf der ursprüngliche Anfragende den Vergleich nicht mehr lesen, wird der Versuch unentschieden, statt ein grünes Urteil zu behalten. Live-Dataset-Ereignisse aktualisieren Test-, Prüfungs-, Sitzungs- und Umgebungsansichten.

Die Schrittleiste unterscheidet erledigte, laufende, entscheidungsbedürftige, übersprungene und noch nicht begonnene Arbeit. Wählen Sie einen Schritt zur Ansicht; dies startet keine kostenpflichtige Aktion. Beim erneuten Öffnen erscheint die aktuelle Arbeit, während jeder Schritt seinen Zustand behält. Auf dem Telefon stehen der aktuelle Schritt und sein Status unter den Markierungen.

**Limit erhöhen und fortfahren** erscheint, wo ein geschätzter Schritt nicht ins Budget passte. Vor weiteren Ausgaben stehen eine neue vollständige Schätzung und Bestätigung; Quellen, festgelegte Fragen und Versuchslimit bleiben gleich. Ein fehlgeschlagener Schritt wird im selben Versuch wiederholt. Eine fortgesetzte Prüfung reserviert nur verbleibende Messungen samt noch möglicher Wiederholung.

**Ohne Änderungen beenden** im Ergebnis, in anderen Schritten **Verwerfen**, bestätigt nur ausstehende Vorschläge dieser Sitzung. Andere Vorschläge bleiben bestehen; angewendete Änderungen werden nicht rückgängig gemacht. Schätzungen melden keine Änderung; bestätigte Entscheidungen aktualisieren offene Agentenansichten.

#### Verbesserungsverlauf { #improvement-history }

Der Tab **Historie** des Agents listet seine Verbesserungssitzungen, die neueste zuerst: wann jede begann und wer sie gestartet hat, wie ihr gewählter Versuch abschnitt, was entschieden wurde und was sie gekostet hat.

Eine abgeschlossene Sitzung - als Entwurf behalten, veröffentlicht, verworfen, abgebrochen oder geschlossen, weil sich ihr Ausgangspunkt geändert hat oder sie sieben Tage lang niemand weitergeführt hat - öffnet ihren Assistenten nur zum Lesen: Jeder Schritt und seine Details lassen sich öffnen, nichts lässt sich ändern oder bezahlen. Ihr letzter Schritt sagt, was entschieden wurde, von wem und wann, listet die gemessenen Änderungen mit ihrer Entscheidung, sagt, was aus jedem entworfenen Wissensdokument wurde und ob eine automatische Prüfung den Agent überwacht.

Eine Sitzung, die auf Sie wartet, beim Ergebnis steht, angehalten oder fehlgeschlagen ist, bleibt offen: **Verbessern** und ihr Eintrag im Verlauf führen zu ihr zurück, um ihren nächsten Schritt auszuführen, ihr Limit zu erhöhen und fortzufahren, einen Versuch zu wählen, den fehlgeschlagenen Schritt zu wiederholen oder sie zu verwerfen.

Die API beantwortet jede Änderung an einer abgeschlossenen Sitzung mit `409`, außer der Wiederholung des Abbruchs oder Verwerfens, das sie beendet hat. `GET /{run_id}/changes` liest die Änderungen, die ihr gewählter Versuch gemessen hat. Eine Sitzung zu lesen braucht Lesezugriff auf den Agent und `runs:view`; sie zu ändern oder zu starten braucht zusätzlich Bearbeitungsrechte für den Agent. Ihre Änderungen und die Vorschläge, die sie im Builder hinterlässt, entstehen aus den Fragen des Datasets, daher braucht ihr Lesen auch Lesezugriff auf das Dataset.

#### Den Architekten fragen { #asking-the-architect }

Der [Architekt](console.md#the-assistant) liest die Sitzungen, Testläufe und
Testfragen eines Agenten und erklärt ein Ergebnis in einfachen Worten: was ein
Versuch behoben und was er verschlechtert hat, ob eine Änderung durch erneutes
Fragen bestätigt wurde und wie sich die zurückgehaltenen Fragen verändert haben.
Er verlinkt den Assistenten, statt ihn nachzuerzählen.

An jedem Halt sagt er, was die Sitzung gefunden hat, was der nächste Schritt tut
und was er kostet. Eine Sitzung startet, führt ihren nächsten Schritt aus,
wiederholt, wählt einen Versuch, übernimmt, veröffentlicht oder beendet er nur,
wenn Sie darum bitten; eine Sitzung, die er gestartet hat, lässt sich im
Assistenten fortsetzen, und umgekehrt.

Gefragt, was zu tun ist, empfiehlt er einen Schritt und fragt zuerst. Jede
Änderung wartet auf Ihre Freigabe auf einer Karte, nach einem Satz dazu, was und
warum; Starten zeigt, was die Analyse kostet, und das Ausgabenlimit der ganzen
Sitzung, jeder weitere Schritt seinen eigenen Preis. Er ruft als Sie dieselben
Aktionen wie der Assistent auf, daher gelten dieselben Prüfungen: Ein geänderter
Agent lehnt die Übernahme ab, eine geschützte Umgebung wartet auf ihren Check,
und das Audit-Log verzeichnet Sie, mit der Kennung des Architekten daneben.

### Viele Varianten suchen { #searching-many-variants }

Eine Sitzung kann viele Fassungen der Anweisungen des Agenten durchsuchen, statt
pro Versuch um einen Vorschlag zu bitten. Wählen Sie beim Start von Verbessern
**Varianten suchen**, oder senden Sie `mode: "search"` mit `search`-Einstellungen
an die Schätzung und den Start. Die Suche braucht mindestens zehn
Trainingsfragen im Dataset. Mit weniger ist die Option aus, und die API
antwortet mit `422`.

Nach **Verstehen** führt der nächste Schritt die Suche aus. Der Helfer schreibt
jeweils einige vollständige Fassungen der Anweisungen. Jede Fassung beantwortet
dieselbe Ziehung der Trainingsfragen des Versuchs, und ihre Antworten werden
bewertet. Die nächsten Fassungen schreibt der Helfer aus den besten und den
Fragen, an denen sie noch scheitern. Die Suche liest nie die Fragen, die für die
Prüfung zurückgehalten werden.

Die Suche endet an ihrem eigenen Budget, an ihrer Variantengrenze
(`max_variants`, standardmäßig 40) oder nach Runden ohne bessere Variante
(`patience`, standardmäßig 3). Die beste Variante, die besser abschneidet als die
aktuellen Anweisungen, kommt als gewöhnliche Änderungen zu **Änderungen**, und
ihre Prüfung, ihr Ergebnis und ihre Annahme laufen wie bei jedem Versuch. Ein
Wert aus der Suche ist der Anteil erfüllter Pflichtkriterien an Trainingsfragen,
kein Urteil. Bei **Änderungen**, vor der Prüfung, bringt
`PUT /{run_id}/search/choice` mit `variant_id` stattdessen eine andere der drei
besten Varianten. Schneidet keine Variante besser ab, hält die Sitzung mit
`no_variant` an.

Die Suche hat ein eigenes Budget, `search.budget_usd`, innerhalb des Limits der
Sitzung, und die Schätzung beim Start rechnet es und die Prüfung der gefundenen
Variante zur Summe. Eine Variante startet nur, solange ihre Schätzung, samt dem, was ihre längeren
Anweisungen zu lesen kosten, in den Rest passt. Jede Antwort ist auf das Doppelte ihres Anteils an dieser Schätzung
begrenzt, daher kann die Suche ihr Budget höchstens um die eine gerade bewertete
Variante überschreiten. Die Sitzung zeigt die Ausgaben der Suche getrennt vom
Rest.

Das Limit einer Antwort deckt auch ab, was die längeren Anweisungen der Variante
zu lesen kosten, und ein Agent, dessen bisherige Antworten nichts kosteten, wird
auf den Preis eines nicht bepreisten Falls begrenzt. Eine Antwort, die an ihrem
eigenen Limit anhält, gilt für diese Variante als unbeantwortet; nur ein
erschöpftes Budget der Suche, der Sitzung oder des Monats beendet die Suche.

Eine Bewertungseinheit beginnt keine Antworten mehr, bevor die Zeit ihres Jobs
abläuft, bricht eine Antwort ab, die kurz vor dem Ende des Jobs noch läuft, und
behält, was sie beantwortet hat; die nächste fragt den Rest, sodass jede Frage
einmal bezahlt wird. Eine behaltene Antwort auf eine inzwischen gelöschte Frage
fällt mit ihr weg. Vor jeder Einheit prüft die Suche, ob die
handelnde Person noch Bearbeitungsrecht am Agenten, `runs:view` und das Recht hat,
das Dataset auszuführen; sonst hält die Sitzung an wie bei ihrem nächsten
Schritt. Eine Notiz zu **Erneut versuchen** erreicht auch den Helfer, der die Varianten
schreibt.

Den Text der Varianten, geschrieben aus den Fragen des Datasets, liest nur, wer
die Sitzung starten könnte - mit Bearbeitungsrecht am Agenten, `runs:view` und
dem Recht, das Dataset auszuführen; alle anderen sehen die Zahlen. Eine Frage,
die eine Variante nicht beantworten oder nicht bewerten lassen konnte, gilt als
nicht bestanden.

Eine Vorschlagsrunde, die das Modell nicht beantwortet - der Anbieter lehnte ab,
überschritt die Zeit oder war nicht erreichbar -, wird bis zu dreimal erneut
gestellt; danach endet die Suche, weil der Helfer keine weiteren Varianten
schreiben konnte, und die Kosten der fehlgeschlagenen Runden zählen zu ihren
Ausgaben. Eine Suche ohne Fortschritt über eine Stunde schlägt als
`stalled` fehl und kann erneut versucht werden.

Standardmäßig bewertet der Bewerter des Datasets die Varianten auf seinem eigenen
Modell; `grading_model_profile_id` bewertet sie stattdessen auf einem günstigeren
oder lokalen Modell. Die Prüfung nach **Änderungen** bewertet immer der Bewerter des
Datasets. Die Antworten einer Variante sind keine Eval-Runs: Sie erscheinen weder
auf dem Tab **Evals** noch in Vergleichen, und die Sitzung zeigt, was sie gekostet
haben.

Die Jobs der Suche laufen einer nach dem anderen pro Organisation und belegen keine
Plätze von Eval-Runs, und die Suche eines Skills teilt sich diesen einen Platz. Der
Inhalt eines Skills wird genauso durchsucht, wobei ein Agent seiner Linie antwortet:
siehe [Varianten eines Skills suchen](skills.md#searching-variants-of-a-skill).

### Einen neuen Skill vorschlagen { #proposing-a-new-skill }

Der Assistent kann **Ein Skill wäre sinnvoll** vorschlagen, wenn ein wiederverwendbarer Ablauf in mindestens drei verschiedenen Quellantworten vorkommt. Jede Textstelle muss in der Antwort selbst stehen; Kommentare allein belegen keinen wiederholten Ablauf. Die Karte zeigt Name, Beschreibung, vollständigen Inhalt, Begründung und geprüfte Belege. Eine Evaluation bindet einen temporären Skill nur an den Kandidaten: Sie erstellt weder einen Skill-Datensatz noch eine veröffentlichte Version.

**Annehmen** (Accept) erstellt den privaten Skill und bindet ihn in derselben Transaktion an den Entwurf des Agenten. Dafür sind `skills:create` und Bearbeitungszugriff auf den Agenten nötig. Ohne Erstellungsrecht bleibt der Vorschlag lesbar und prüfbar; die deaktivierte Annahme erklärt den Grund. **Verwerfen** (Dismiss) erstellt nichts. **Rückgängig** (Undo) entfernt die Bindung und behält den unabhängigen Skill. Erneutes Annehmen verwendet ihn nur bei unverändertem Namen und Inhalt. Skills enthalten Anweisungen und gewähren keine Tools. Zusätzlicher Tool-Zugriff benötigt eigene Richtlinienprüfungen; schreibende Tools erfordern eine Freigabe.

Ein Ablauf aus weniger als drei verschiedenen Antworten wird nicht als Vorschlag aufgenommen. Er wartet unter **Zu prüfen** in der Gruppe Neue Skills mit vollständigem Text. **Verwerfen** verschiebt ihn nach **Entschieden**, und Rückgängig holt ihn zurück. **Skill erstellen** (Create skill) öffnet eine Vorschau: Name, Beschreibung und Inhalt lassen sich bearbeiten, und ein Hinweis nennt, auf wie vielen Antworten er beruht. **Skill erstellen** in der Vorschau legt den Skill in der Bibliothek an und bindet ihn an den Entwurf des Agenten, nie an eine veröffentlichte Version. Dafür gelten dieselben Berechtigungen wie für Accept, und es gibt keinen Modellaufruf. Ein zweiter Klick liefert den bereits erstellten Skill.

Die Kostenschätzung berücksichtigt den vollständigen vorgeschlagenen Inhalt für jede Kandidatenantwort und bestätigende Wiederholungen zusätzlich zum historischen Antwortpreis.

### Einen Skill verbessern { #improving-a-skill }

Einen Skill, den mehrere Agents lesen, verbessern Sie auf seiner eigenen Seite,
eine Linie auf einmal, wie [Einen Skill verbessern](skills.md#improving-a-skill)
beschreibt.

### Wenn der Fehler im Skill liegt { #when-the-fault-is-in-a-skill }

Andere Agents können denselben Skill lesen, deshalb ändert Agent-Improve nie einen Skill. Der Helfer liest die Skills des Agents: Name, Beschreibung und Version jedes Skills sowie den vollen Text der Skills, die die Belege genutzt haben. Zeigen die Runs, dass ein Skill falsch ist, meldet der Helfer das Problem für diesen Skill. Er schreibt den Text des Skills nicht in die Anweisungen des Agents. Die Schätzung zählt den Skill-Text mit, den der Helfer liest.

Eine Änderung, die eine Passage von 200 Zeichen eines gebundenen Skills wiederholt, wird abgelehnt, ebenso ein neuer Skill mit dem Namen oder Text eines gebundenen Skills. Ein gemeldetes Problem bleibt nur, wenn es einen Skill des Agents nennt und einen Run zitiert, der die Version genutzt hat, die der Agent jetzt liest; Zitate aus anderen Runs werden daraus entfernt. Ein Run, der eine ältere Version oder einen anderen Fork bekam, ist kein Beleg gegen den Text, den der Helfer liest.

Ein Kriterium gehört nur dann dem Skill, wenn eine Zeile des Skills den falschen Wert oder die falsche Regel nennt, sodass der Agent es nicht beheben könnte, ohne dem Skill zu widersprechen - *Angebote gelten 30 Tage* gegen ein Kriterium, das 14 verlangt. Der Helfer kopiert diese Zeile mit dem Problem, und das Problem behält das Kriterium nur, wenn der Text des Skills die Zeile enthält, Leerraum, Listenzeichen und Groß- und Kleinschreibung beiseite.

Schweigt der Skill nur oder verbietet er nur weitere Abschnitte, und stehen die Fakten, die das Kriterium braucht, in den Anweisungen, dem Kontext oder dem Wissen des Agents, bleibt das Kriterium beim Agent: Der Helfer schlägt die Änderung am Agent vor und kann das Problem des Skills weiter als Rat melden. Nur die eigenen Kriterien des Skills legt das Urteil beiseite und zählt sie unter **Noch von einem Skill blockiert**.

Der Schritt Changes listet diese Probleme unter **Gehört zu einem Skill**. Jede Karte zeigt die Probleme mit ihren Zitaten und wie viele Agents dieselbe Linie des Skills lesen. **X verbessern** öffnet das Improve des Skills selbst, mit den Problemen dieser Session als Startbelegen. Folgt der Agent einem Fork, arbeitet dieses Improve am Fork; die Probleme eines gepinnten Agents gehen an Main. Ohne Bearbeitungsrecht für den Skill sagt die Karte, wen man fragen kann.

Ein Problem wird nur übergeben, wenn die Prüfung des Skills keine der Antworten bewertet, die es zitiert: Ein Problem, das eine Antwort auf eine Frage aus dem zurückgelegten Teil ihres Datasets oder auf eine der eigenen Testfragen eines Skills zitiert, wird gar nicht übergeben, denn sein Wortlaut entstand auch aus dieser Antwort. So liest der Helfer des Skills nie, was seine Prüfung danach misst, und die Session des Skills sagt, wie viele Probleme ausgelassen wurden (`seed_withheld`).

Die fehlgeschlagenen Trainingsantworten, die diese Session gelesen hat und die den Skill verwendet haben, zählen ebenfalls als Belege des Skills: Testfragen aus dem gespeicherten Trainingsteil des eigenen Datasets der Session, auf dem eine Skill-Prüfung nie misst. Ein so gestartetes Improve des Skills braucht zum Beginnen keine negativ bewerteten Chat-Antworten mehr; wer dieses Dataset nicht ausführen darf, liest keine dieser Antworten.

Liegt der Agent hinter Main, öffnet eine Karte **Auf vN aktualisieren** oder **Fork auf Main bringen** die Seite des Skills. Lassen sich die Skills nicht lesen, sagt der Abschnitt das, statt zu verschwinden.

### Einen Wissensentwurf prüfen { #checking-a-knowledge-draft }

Wähle in einer abgeschlossenen Sitzung einen Entwurf und unabhängige Fragen zu seinem Thema. Schätzung und Bestätigung erfolgen getrennt von der Übernahme der Agentenänderungen. Die Prüfung vergleicht **A**, die ausgewählten Änderungen, mit **B**, denselben Änderungen plus Entwurf. Das eigene Ergebnis sagt **unter der Annahme, dass die Suche diese Passage findet**: Diese Stufe fügt den Text als Kontext ein und prüft die Suche nicht.

Trainingsfälle, Quellgespräche, Quellbeiträge und normalisierte Kopien der Quellfragen sind ausgeschlossen. Mindestens fünf unabhängige, bewertbare Kontrollfragen sind nötig; andernfalls ist der Entwurf **nicht messbar** und keine kostenpflichtige Prüfung startet. Die vollständige Schätzung umfasst beide Varianten und Wiederholungen, zählt zum Sitzungslimit und gilt für den aktuellen Entwurf und die ausgewählten Fragen.

**Unbelegt — Fakten prüfen** bedeutet, dass kein Quelldokument des Entwurfs in der Wissensbasis mehr existiert. Ein bestandener Antworttest beweist keine Fakten. Prüfe die Passage im vorhandenen Themendialog und entscheide selbst über das Hinzufügen. Die Prüfung erzeugt weder Kontextdateien noch Dokumente und veröffentlicht nichts. Abhängige Testsuiten laufen weiterhin, nachdem ein Mensch ein Dokument hinzufügt.

Temporäre Inhalte werden nach Prüfungsende oder einer Entwurfsänderung entfernt. Änderungen machen das alte Ergebnis ungültig. Das Löschen von Daten einer Quellperson entfernt außerdem abgeleitete Testantworten, Bewertungsbegründungen und Modellmanifeste. Ein Sitzungsabbruch beendet auch ihre Wissensprüfungen. Bereits entstandene Kosten bleiben nach Abbruch oder Löschung erhalten.

Der Entwurf speichert Fingerabdrücke aller Eingabefragen, auch der nicht zitierten. Ältere Entwürfe ohne vollständige Herkunft sind nicht messbar; erstelle zuerst einen neuen Entwurf. Fingerabdrücke und Quellrun-Identitäten werden bei der Datenlöschung mit dem Entwurf entfernt.

#### Die tatsächliche Suche prüfen { #checking-real-retrieval }

Wähle **Prüfen, ob die Suche sie findet**, um A mit B über ein reines Such-Overlay zu vergleichen. Der Entwurf wird mit dem ausgewählten Embedding-Modell der Wissensbasis eingebettet und nur während dieses Runs zu den Suchkandidaten hinzugefügt. Mandantengrenzen, Dokumentfreigaben, fachliche Filter, Ranking und endgültige Ergebnislimits gelten weiterhin. Es entstehen weder Vektortabellen noch Dokumente oder Kontextdateien. Temporäre Inhalte werden auch nach Fehlern oder Abbruch entfernt.

Eine neue Korrektur gilt nur als nachgewiesen, wenn der Entwurf jede bestätigende Kandidatenantwort über das endgültige Suchergebnis erreicht hat. Andernfalls ist das Ergebnis nicht schlüssig, auch wenn die Antwort gut bewertet wurde; tatsächliche Antworten und Bewertungen bleiben sichtbar. Ein ignorierter Toolfehler macht einen Suchfehler nicht zum Erfolg.

Die Schätzung umfasst zusätzliche Embedding-Suchen und Bestätigungswiederholungen, und der eingefrorene Preis jeder Kandidatenantwort enthält ihren Anteil daran, sodass eine laufende oder ersetzte Antwort auch ihre Suchen reserviert. Nicht verfügbare oder nicht bepreiste Modelle verhindern die Prüfung vor kostenpflichtiger Arbeit. Ein Mensch muss weiterhin Fakten prüfen und das Dokument ausdrücklich hinzufügen.

Manuelle Tests und die Erstellung von Testfragen benachrichtigen die anfordernde Person nach Abschluss, auch bei Fehlern. Erneute Jobzustellungen erzeugen keine doppelten Meldungen. Untergeordnete Tests einer Testsuite oder Verbesserungssitzung verwenden deren übergeordnete Benachrichtigung. Die Einstellungen stehen unter **Einstellungen → Benachrichtigungen**. Offene Test- und Datensatzseiten werden nach dem Speichern des Ergebnisses über den Änderungsstrom aktualisiert.

Der Schritt Verstehen zeigt eine begrenzte Quellenstichprobe, die gespeicherte Ursache, Antwort, Bewertungskommentare und einen Gesprächslink. Unbekannte Ursachen bleiben ausdrücklich unklassifiziert. Der Schritt Testfragen liest die angeheftete Fragenversion der Sitzung und kennzeichnet Trainingsfragen sowie zurückgehaltene Fragen. Heute zeigt die Ausgangsmessung erst nach einem erfolgreich abgeschlossenen Test; teilweise oder fehlgeschlagene Tests gelten nicht als gemessener Ausgangswert. Quellenansichten erfordern `runs:view`, prüfen den aktuellen Zugriff auf Wissensbasen und entfernen Zugangsdaten aus jedem Textfeld.

Die Belege, die das Modell des Helfers erhält - Fragen, Antworten, Bewertungskommentare, Argumente von Tool-Aufrufen und Fehler -, werden ebenso geschwärzt, bevor sie hinausgehen, sodass auch die Zitate geschwärzt sind, die eine Änderung behält. Früher gespeicherte Zitate und Zusammenfassungen werden bei jedem Lesen geschwärzt.

Alles, was ein Vorschlag schreiben würde und Zugangsdaten zitiert - Anweisungs- oder Skill-Text, Name oder Beschreibung eines Tools, der Wert eines Felds, ein neuer Skill, eine vorgeschlagene Kontextdatei oder ein Skill-Text -, wird geschwärzt angezeigt und mit `contains_credential` markiert; Annehmen, Anwenden oder eine Prüfung wird abgelehnt. Eine vorgeschlagene Passage lässt sich ohne die Zugangsdaten bearbeiten und annehmen; eine vorgeschlagene Datei oder ein Skill-Text wird verworfen und die Änderung von Hand gemacht. Die Konsole sagt das neben der Änderung und hält diese Aktionen zurück - Annehmen, Anwenden, die Prüfung und die Auswahl der Änderung im Schritt Änderungen von Improve -, bevor etwas gesendet wird.


Der Annahmeschritt nennt die nächste Versionsnummer und wiederholt das gemessene Ergebnis der ausgewählten Runde. Die automatische Prüfung wird nur für Agenten ohne Prüfungssuite angeboten. Eine Veröffentlichung speichert Versionsidentität und Nummer in der Sitzung: Nach erneutem Öffnen führt der Abschluss weiterhin zu dieser Veröffentlichung. Alte Sitzungen ohne diese Verknüpfung zeigen ihren Zustand, ohne eine Version zu erraten. Ein Lesefehler bei Vorschlägen bietet einen erneuten Versuch; ersetzte Vorschläge bleiben nicht endlos im Ladezustand. Geschützte folgende Umgebungen warten auf ihre Prüfungen, fixierte behalten ihre aktuelle Version.
