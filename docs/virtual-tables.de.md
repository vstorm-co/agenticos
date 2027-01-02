---
source_sha: "5cf8dfe3047d"
---

# Virtual Tables { #virtual-tables }

Das Tabellensymbol wählen Sie neben dem Namen in der Detailansicht. Ihre Zeile auf der [Tabellen-Startseite](#tables-home) sowie die Dashboard-Zeile verwenden dasselbe Zeichen. **Standardsymbol verwenden** setzt es zurück; Spalten, Datensätze und Schemaversionen bleiben unverändert. Die Steuerung folgt dem Verwaltungsrecht der Tabelle, einschließlich der Einschränkungen von Aufgabenboards.

Eine **Virtual Table** ist eine typisierte Tabelle mit Datensätzen, die eine
Organisation für ihre Agents, [Workflows](workflows.md) und Integrationen führt: abzugleichende
Bestellungen, zu verarbeitende Dateien, nachzufassende Leads.

Tabellen sind Metadaten plus JSONB. Nichts legt eine physische SQL-Tabelle an: Eine
Tabelle zu erstellen kostet eine Zeile, das Umbenennen einer Spalte ändert keinen
Datensatz, und kein Tenant kann den Datenbankkatalog wachsen lassen. Jeder Lese- und
Schreibzugriff läuft über einen einzigen Service, `VirtualTableService`, sodass die
Konsole, Agent-Tools, Workflow-Knoten und die öffentliche API dieselben Regeln teilen.
Diese Seite beschreibt den Service und seine HTTP-Routen unter `/api/v1/tables`; das
OpenAPI-Dokument ist ihr Vertrag.


Der Tabellenbereich füllt den verfügbaren Platz automatisch, ohne Vergrößerungsknopf. Auf dem Smartphone öffnen sich die Details eines Datensatzes von unten, auf größeren Bildschirmen am Rand. Zeilen liegen direkt unter der Leiste, ohne zweiten Rahmen oder leeres gepolstertes Panel. Der Katalog füllt den verfügbaren Seitenbereich und zeigt Seitennavigation nur bei mehreren Seiten.

Auf dem Smartphone zeigt die **Tabelle** standardmäßig Karten. Eine gespeicherte Standardansicht oder ein im Link gewähltes Format hat Vorrang. Tippe auf eine Karte, um die Details zu öffnen, oder wähle den Datensatz über das Kontrollkästchen aus. Wechsle über das Rastersymbol zur Zellenbearbeitung. Für kompakte Zeilen wähle unter **Format** die **Liste**. Unten kannst du Datensätze suchen und hinzufügen.

Jede Tabelle zeigt die gesperrten Datensatzfelder `created_at`, `updated_at`, `created_by` und `updated_by`. Es sind dieselben Eigenschaften wie über Markdown, keine bearbeitbaren Kopien in Zellen. Vor der ersten Aktualisierung zeigt `updated_at` das Erstellungsdatum. Die Felder bleiben sichtbar, wenn eigene Spalten ausgeblendet werden. Ihre Namen sind beim Hinzufügen und Umbenennen von Spalten reserviert; bestehende ältere Namen bleiben lesbar.

Lege einen typisierten **Standardwert** in den Spalteneinstellungen oder beim Hinzufügen einer Spalte fest. Neue Datensätze verwenden ihn nur, wenn das Feld fehlt; ein expliziter Wert oder null hat Vorrang. Auswahl-Standardwerte dürfen beim Einreichen eines Schemas IDs oder Bezeichnungen nennen; der Server speichert IDs. Wähle die Farbe jeder Option in ihrer Liste; **Automatisch** behält die bisherige Palette. Farbänderungen erhalten Options-IDs und die Bedeutungsrevision der Spalte.

Die Schnelleingabe steht direkt hinter den geladenen Zeilen in deren Scrollbereich. Der CSV-Export der Konsole enthält die vier Datensatzeigenschaften. API-Exporte behalten ihr bisheriges Format, sofern nicht `include_metadata: true` angefordert wird. Beim Erstellen einer Tabelle aus einem exportierten CSV werden Systemeigenschaften übersprungen; importierte Datensätze erhalten neue Systemmetadaten.

Geben Sie in einem Markdown-Dokument `/` am Zeilenanfang ein, um einen Block zu suchen: Aufgabe, Überschrift, Liste, Zitat, Code, Trennlinie, Tabelle, Bild, Video oder Link. Pfeiltasten und Eingabe wählen einen Block; Escape schließt das Menü. Kopierte Bilder lassen sich direkt einfügen. PNG-, JPEG-, GIF- und WebP-Bilder bis 100 MiB werden mit der Tabelle gespeichert, zählen zu ihrem Speicherlimit und unterliegen ihren aktuellen Zugriffsrechten. Sie bleiben nach der Archivierung verfügbar, auch über Verweise im Datensatzverlauf.

Ein Bild aus einer Wissensdatenbank, das ein Agent oder ein Workflow als `![Bildunterschrift](picture:<id>)` schreibt, wird beim Speichern mit dem Zugriff des Schreibenden auf die Wissensdatenbank in die Tabelle kopiert und den Lesern der Tabelle dann wie ein eingefügtes Bild gezeigt; ein Bild, das der Schreibende nicht lesen kann, lehnt den Datensatz als `INVALID_RECORD` ab. Ein Schreibvorgang kopiert höchstens 20 Bilder und liest jedes einmal, wie viele Datensätze und Zellen es auch nennen. Der Workflow-Schritt `convert.markdown_to_email` macht aus einer solchen Zelle einen E-Mail-Text mit inline angehängten Bildern, für einen Versand über Outlook.

Die Spaltentypen `user` und `agent` verweisen auf ein Organisationsmitglied oder einen zugänglichen KI-Agenten; `multi_user` und `multi_agent` auf bis zu 100 verschiedene Identitäten. Wählen Sie nach Namen aus Vorschlägen mit Avataren. Gespeichert werden stabile UUIDs; Mitgliedschaft und Agentenzugriff werden beim Schreiben und bei Standardwerten geprüft. Einzelne Referenzen unterstützen `eq`, `ne`, `in` und `is_null`, mehrere Referenzen `contains` und `is_null`. Identitätsspalten sind nicht sortierbar.

**Dokumentvorlagen** im Markdown-Feld öffnen die Bibliothek dieser Spalte. Speichern Sie das aktuelle Dokument, passen Sie eine Startvorlage an, bearbeiten oder löschen Sie benannte Vorlagen und wählen Sie einen Standard. Dieser füllt neue Datensätze automatisch; Änderungen überschreiben keine vorhandenen Dokumente. Pro Spalte sind bis zu 10 Vorlagen mit insgesamt 100.000 Zeichen möglich. Normale Datensatzeigenschaften stehen im Datensatzpanel über den Dokumentinhalten.

Die Datensatzauswahl zeigt unten im Raster eine schwebende Leiste, ohne es zu verschieben: wie viele Datensätze ausgewählt sind, ein Steuerelement, das die Auswahl aufhebt, und **Löschen**. Auch Escape hebt die Auswahl auf, sofern nicht zuerst ein Menü, ein Dialog oder ein Feld, in das du tippst, die Taste übernimmt.

Die erste Spalte nummeriert die Zeilen; in einer Tabelle, die du bearbeiten kannst, wird die Nummer einer Zeile zu ihrem Auswahlkästchen, sobald du auf die Zeile zeigst, und sobald eine Zeile angehakt ist, zeigt jede Zeile ihr Kästchen. Der Öffnen-Button bleibt daneben angeheftet, auch beim horizontalen Scrollen, und erscheint auf dem Desktop beim Darüberfahren.

Das Seitenpanel eines Datensatzes zeigt Erstellungs- und Änderungszeiten sowie Autoren mit Avataren. Die eigene Seite eines Datensatzes führt sie unter **Aktivität** (Activity): Der Titel wird an Ort und Stelle geändert, beim Öffnen leere Felder warten hinter **Leere Felder anzeigen** (Show empty fields), und die Werkzeuge eines Dokuments erscheinen beim Schreiben. Ein Dokument mit Text öffnet in Preview, ein leeres in Write. Jede Spaltenüberschrift trägt das Symbol ihres Typs, auch die Systemspalten, und die Ansichtsauswahl zeigt, wie viele Datensätze die Ansicht enthält.

Die Zeile unter den Datensätzen zeigt in jeder Spalte **Berechnen**. Wähle in ihrem Menü, was sie ausrechnet: **Anzahl**, **Leer** und **Gefüllt** für jede Spalte, **Angehakt** und **Nicht angehakt** für eine Ja/Nein-Spalte sowie **Summe**, **Durchschnitt**, **Min** und **Max** für eine Zahl, eine Ganzzahl oder ein Rollup, geschrieben wie die Zellen der Spalte.

Das Raster lädt Datensätze beim Scrollen seitenweise, daher deckt ein Wert die bisher geladenen Datensätze ab: Bis alle passenden Datensätze geladen sind, ist der Wert gepunktet unterstrichen, und sein Tooltip und sein Menü nennen, wie viele Datensätze er abdeckt. Die Auswahl wird pro Tabelle und Ansicht in diesem Browser gespeichert; sie wird nicht mit der Ansicht gespeichert, und andere, die die Ansicht teilen, wählen ihre eigene.

## Externe Clients { #external-clients }

Die Herkunft eines Schreibvorgangs wird getrennt vom autorisierenden Mitglied gespeichert. Neue Schreibvorgänge setzen `created_source` und `updated_source` mit Art, ID und Name: Person, Agent, API-Schlüssel, Workflow oder System. Die Konsole zeigt den Avatar einer Person, das Porträt eines Agenten oder ein API-/Workflow-Symbol neben dem Namen in Systemspalten und Dokumenteigenschaften. Beim Erstellen werden beide Quellen gesetzt; spätere Änderungen erhalten den Ersteller. Alte Datensätze behalten ihr gespeichertes Mitglied, ohne eine historische Herkunft zu erfinden. Diese Felder lassen sich weder durch Eingabewerte noch Markdown setzen.

Organisations-API-Keys werden auf `/api/v1/tables` akzeptiert. Senden Sie
`Authorization: Bearer aos_…`; die Organisation kommt vom Key. Lesen erfordert
`tables:view`, Datensatz- und Schemaänderungen `tables:edit`, das Anlegen einer Tabelle
`tables:create`. Sowohl der aktuelle Zugriff des Ausstellers als auch die Scopes des
Keys gelten. Historie und Quittungen nennen den Aussteller; der Key erweitert dessen
Zugriff nicht. Eine unzugängliche Tabelle antwortet `404`, eine fehlende
Sammlungsberechtigung `403`, eine veraltete Revision `409`, eine ungültige Abfrage
oder ein ungültiger Datensatz `422`. Eine Wiederholung mit demselben
`Idempotency-Key` und Inhalt liefert das ursprüngliche Ergebnis ohne weiteres Created-Ereignis.

`POST /api/v1/tables/{id}/records/query` akzeptiert `columns` (bis zu 100 IDs aktiver
Spalten) neben Filtern, Sortierung, skip und limit. Nur diese Zellen und Link-Labels
erreichen die Antwort. `null` behält den ganzen Datensatz; `[]` liefert nur Metadaten.
Berechnete Spalten werden vor der Projektion ausgewertet; ihre Abhängigkeiten müssen
nicht ausgewählt sein. Dieselben Datensätze erscheinen sofort in der Konsole; die
asynchrone Ausführung des Tabellen-Triggers verzögert die CRUD-Antwort nicht.

## Die Tabellen-Startseite { #tables-home }

**Tabellen** zeigt alle Tabellen, die Sie öffnen können, in einer Liste, neueste
Änderung zuerst; **Gehört zu** sagt, wem jede gehört. **Filter** grenzt sie auf
**Meine** (Tabellen, die Ihnen gehören, und Ihr eigenes Aufgabenboard),
**Organisation** (Tabellen, die jeder darin öffnen kann), **Agents** (Aufgabenboards
von Agents und Tabellen mit einem Datensatz, den ein Agent angelegt oder zuletzt
geändert hat; ein danach von einer Person geänderter Datensatz zählt nicht mehr), **Projekte**
(Aufgabenboards von Projekten und mit einem Projekt verknüpfte Tabellen) oder **Mit
mir geteilt** ein, jeweils mit Anzahl. Eine Tabelle kann in mehreren zählen. Der
Filter steht in der Adresse (`?scope=`), sodass ein Link ihn öffnet.

**Neue Tabelle** fragt zuerst, womit Sie beginnen: **Leere Tabelle**, **Aufgabenboard**
oder eine Vorlage. Eine Vorlage legt eine Tabelle in einem Schritt an und öffnet sie. **Notiz**,
**Kalender**, **Roadmap**, **CRM** und **Besprechungsnotizen** bringen ihre Spalten
und geteilten Ansichten mit, die erste als Standard; ein bereits vergebener Name
bekommt die nächste Nummer. Der Status **At risk** einer Roadmap ist gelb, was eine
Zeitachse markiert. **Aufgabenboard** öffnet Ihr eigenes Board, statt ein weiteres
anzulegen, und **Leere Tabelle** öffnet den Spaltendialog.

**Sprints** legt zwei Tabellen an: ein Backlog, dessen Datensätze einen nummerierten
**Key** erhalten und Punkte, ein Epic, eine Person, einen Agenten, Daten und einen
Rang tragen, und eine Tabelle der Sprints mit Beginn und Ende, auf die die Spalte
**Sprint** des Backlogs verweist. Die zweite erhält den Namen, den die Konsole in
Ihrer Sprache vergibt, nummeriert, wenn er vergeben ist. Das Backlog öffnet sein
**Sprint board**, das in Sprints läuft, neben **Backlog** (Datensätze ohne Sprint),
**By person**, **Timeline** und **All work**.

Unter **Tabellen** steht Ihr privates Aufgabenboard an erster Stelle, wenn es
zur Suche und den Filtern passt. Die übrigen Tabellen folgen nach dem Zeitpunkt
der letzten Änderung, einschließlich Änderungen an Datensätzen. Jede Karte zeigt
Eigentümer, Ansichten, Größe und wer die Tabelle zuletzt geändert hat. War es ein
Agent, sehen Sie seinen Namen. Auf breiten Bildschirmen beginnt
die Karte mit den ersten drei Spalten und den neuesten Datensätzen. Mit **Filter** (Filters) filtern Sie nach Eigentümer.

Über den passenden Tabellen zeigt **Seiten** Datensätze mit passenden Titeln an,
die zuletzt geänderten zuerst. Jeder Treffer öffnet sich als [Seite](#record-page).
Nur Tabellen mit einer Dokumentspalte liefern Treffer.

Die Routen dahinter: `GET /tables?scope=` mit `sort=home`, den Zählern
`scopes` und `previews=true` für die ersten Zeilen der Karten, `GET /tables/templates`, `POST /tables` mit `template` sowie `GET /tables/pages?search=` für Seiten nach Titel. Der
Titel einer Seite ist die erste Textspalte ihrer Tabelle; die Suche liest die 200
zuletzt geänderten Tabellen.

## Wie eine Tabelle aufgebaut ist { #how-a-table-is-built }

| Teil | Was es ist | Identität |
|---|---|---|
| **Table** | Ein Name, ein Besitzer, eine Sichtbarkeit und Grants, wie bei einer [Context-Datei](context.md) | `id`, stabil |
| **Schema version** | Ein unveränderlicher Schnappschuss der Spalten. Eine Änderung hängt Version N+1 an | `version` |
| **Column** | Eine Bezeichnung, ein Typ, ob sie leer sein darf, ein optionaler Standardwert | `id`, stabil |
| **Option** | Eine Auswahl einer Select-Spalte | `id`, stabil |
| **Record** | Zellwerte, nach Spalten-id geordnet, eine Revision und eine optionale `external_id` | `id`, stabil |

Werte werden über die **id** der Spalte adressiert, nie über ihre Bezeichnung. Ein
Umbenennen schreibt daher eine Schema-Version um und keinen Datensatz. Ein Datensatz
merkt sich die Schema-Version, unter der er zuletzt geschrieben wurde.

Ein Datensatz speichert nur die Zellen, die einen Wert enthalten. Eine Zelle, die als
`null` gesendet wird, wird geleert, und ein Lesezugriff zeigt für sie nichts an. Bei einem
Create füllt der Standardwert einer Spalte nur die Zellen, die Sie weglassen; eine Zelle,
die Sie als `null` senden, bleibt leer.

## Spaltentypen { #column-types }

| Typ | Gespeichert als | Filter |
|---|---|---|
| `text` | Text bis 1.000 Zeichen | `eq` `ne` `contains` `starts_with` `in` `is_null` |
| `long_text` | Text bis 100.000 Zeichen | wie `text` |
| `rich_text` | Markdown-Quelltext mit bis zu 100.000 Zeichen | wie `text` |
| `email` | Eine Adresse mit einem `@` und einem Punkt in der Domain, bis 254 Zeichen | wie `text` |
| `url` | Eine `http`- oder `https`-Adresse mit Host, bis 2.048 Zeichen | wie `text` |
| `phone` | Ziffern, Leerzeichen und `+ ( ) - . /`, mindestens fünf Ziffern, und am Ende eine Durchwahl wie `x12` oder `ext. 12`. Ein eingefügtes geschütztes Leerzeichen, ein typografischer Strich oder ein `tel:`-Präfix wird als Leerzeichen, Bindestrich bzw. gar nicht gespeichert | wie `text` |
| `number` | Eine endliche Zahl | `eq` `ne` `lt` `lte` `gt` `gte` `in` `is_null` |
| `integer` | Eine ganze Zahl, höchstens 2^53 - 1 | wie `number` |
| `rating` | Eine ganze Zahl von 1 bis 5 | wie `number` |
| `boolean` | `true` oder `false` | `eq` `ne` `is_null` |
| `date` | `YYYY-MM-DD` | wie `number` |
| `datetime` | ISO 8601 mit Zeitzone, als UTC gespeichert | wie `number` |
| `single_select` | Die id einer Option | `eq` `ne` `in` `is_null` |
| `multi_select` | Eine Liste von Options-ids | `contains` `is_null` |
| `link` | Eine Liste von bis zu 100 Datensatz-ids der verknüpften Tabelle | `contains` (eine Datensatz-id) `is_null` |
| `lookup`, `rollup` | Nichts: beim Lesen eines Datensatzes ermittelt | keine |
| `formula` | Nichts: beim Lesen aus den übrigen Spalten des Datensatzes ermittelt | keine |
| `autonumber` | Eine ganze Zahl, die die Tabelle jedem Datensatz bei seiner Erstellung vergibt | wie `number`, ohne `in` und `is_null` |

Text wird genau so gespeichert, wie er gesendet wurde. Führende und nachgestellte
Leerzeichen, Zeilenumbrüche und Werte, die nur aus Leerzeichen bestehen, sind Daten des
Benutzers und werden deshalb nicht beschnitten. Es gilt nur eine Längenbegrenzung, und
das NUL-Zeichen wird abgelehnt, in Zellen ebenso wie in Namen, Bezeichnungen,
Beschreibungen und external ids, weil PostgreSQL es nicht speichern kann.

Ein abgelehnter Wert nennt seine Spalte in der Meldung der Ablehnung mit ihrer
Bezeichnung, und `details.fields` behält den Pfad `values.<column id>`. In der
Konsole bleibt ein abgelehnter Wert in seiner Zelle oder seinem Feld im
Datensatzbereich, mit dem Grund darunter.

Vergleiche treffen nur Zellen, die einen Wert enthalten. Mit `is_null` finden Sie die
leeren. `contains` und `starts_with` nehmen ein Stück eines Werts, sodass
`@example.com` in einer `email`-Spalte die Adressen einer Domain findet.

Die Tabellen-Tools eines Agenten und die Tabellenschritte eines Workflows benennen eine
Auswahl stattdessen über das Label ihrer Option, ohne Beachtung der Groß- und
Kleinschreibung: Sie schreiben und filtern per Label und lesen die Auswahl eines
Datensatzes als Labels zurück, auch die einer archivierten Option. Ein Wert, der keine
aktive Option nennt, wird mit den Optionen der Spalte abgelehnt.

### Automatische Nummern { #automatic-numbers }

Eine Spalte **Automatische Nummer** (`autonumber`) gibt jedem neuen Datensatz die
nächste Nummer seiner Tabelle, beginnend mit 1, sodass ein Eintrag `AOS-431`
heißen kann. Das optionale `prefix`, ein Buchstabe und bis zu neun weitere
Buchstaben oder Ziffern, ändert nur die Anzeige: Konsole und Export zeigen
`AOS-431`, Zelle, Filter und Sortierung arbeiten mit `431`. Niemand schreibt die
Nummer, weder in der Konsole noch über die API oder durch einen Agenten, und eine
Wiederherstellung lässt sie unverändert. Eine Nummer wird nie zweimal vergeben,
auch nicht nach dem Löschen ihres Datensatzes.

Wird die Spalte hinzugefügt oder
aus dem Archiv geholt, erhalten Datensätze ohne Nummer eine, die ältesten zuerst,
jeweils als neue Revision. Sie kann zu Text, Zahl oder ganzer Zahl werden; kein
Typ wird zu ihr.

### Formatierter Text und Markdown { #rich-text }

Wähle **Formatierter Text (Markdown)** (Rich text (Markdown)) für Notizen mit Überschriften, Listen, Aufgaben, Tabellen, Links und Code. Ein Zellklick öffnet den Datensatz. **Schreiben** (Write) bietet ein Dokumentfeld mit Werkzeugen für Fett, Kursiv, Links, Bilder und Video. **Vorschau** (Preview) nutzt den Chat-Renderer für Links und Bilder; direkte HTTP(S)-Links auf MP4, WebM oder Ogg werden als Video mit Steuerelementen ohne Autoplay angezeigt. Rohes HTML wird nicht ausgeführt. Auf breiteren Bildschirmen öffnet **Expand editor** mehr Platz. Gespeicherte Dokumente starten in der Vorschau; **Schreiben** wechselt zur Bearbeitung.

Kanban zeigt eine Karte unter dem Zeiger und markiert die Zielspalte; beim Speichern steht die Karte bereits dort. Bei abgelehntem Schreiben kehrt sie zurück und die Konfliktaktionen bleiben erhalten. Das Menü Move to ist per Tastatur erreichbar.

Dokumenteigenschaften stehen über dem Markdown-Editor. **Erstellt**, **Zuletzt geändert** und **Erstellt von** stammen aus dem Datensatz und lassen sich nicht über Markdown ändern. Das Änderungsdatum folgt Schreibvorgängen am gesamten Datensatz, auch an anderen Zellen; vor der ersten Änderung gilt das Erstellungsdatum.

Dokumenteigenschaften gehören in typisierte Tabellenspalten. Der Markdown-Editor erstellt oder bearbeitet keine YAML-Eigenschaften mehr. Neue Notizbuchvorlagen enthalten nur Markdown. Bereits importierte Header bleiben bei Inhaltsänderungen unverändert erhalten, damit historische Daten nicht verloren gehen. Automatische Datumsangaben und Schreibquellen stammen weiterhin aus dem Datensatz.

Wähle die Standardvorlage beim Erstellen einer Rich-Text-Spalte oder unter **Spalten** (Columns). Leeres Dokument, Notiz, Besprechungsnotizen und Projektbeschreibung sind anpassbare Startpunkte. Die Vorlage nutzt den vorhandenen Spaltenwert `default`: Konsole, API und Workflow übernehmen ihn beim Erstellen, wenn die Zelle fehlt. Ein ausdrücklich angegebener Wert, auch eine leere Zeichenfolge, hat Vorrang. Eine Vorlagenänderung betrifft nur neue Datensätze. **Spaltenvorlage verwenden** ersetzt nach Bestätigung den Inhalt eines bestehenden Dokuments und behält seine Eigenschaften. Textabfragen und Konvertierungen behalten ihre bisherigen Verträge.

## Verknüpfungen, Nachschlagen und Zusammenfassungen { #links-lookups-and-rollups }

Eine `link`-Spalte hält Datensätze einer anderen Tabelle oder derselben,
benannt durch `link_table_id`. Beim Schreiben wird geprüft, dass jeder Datensatz
in dieser Tabelle existiert und der Schreibende sie sehen kann, sodass eine
Verknüpfung nicht verrät, welche ids eine private Tabelle hat. Ein Datensatz
liefert seine Verknüpfungen benannt zurück, in `links`, nach dem ersten
Textwert jedes verknüpften Datensatzes, sonst nach seiner externen id. Ein
inzwischen gelöschter verknüpfter Datensatz fällt einfach weg.

Ein `lookup` liest eine Spalte der verknüpften Datensätze über eine
Verknüpfungsspalte derselben Tabelle (`link_column_id`, `target_column_id`): die
Werte, eine Auswahl nach ihrem Label. Ein `rollup` ermittelt daraus etwas:
`count` der Verknüpfungen oder `sum`, `avg`, `min` oder `max` einer Zahlenspalte -
`min` und `max` auch von Datumswerten. Beide werden beim Lesen ermittelt und nie
gespeichert, geschrieben, gefiltert oder sortiert.

Was ein Nachschlagen zeigt, reicht nicht weiter als der Leser darf: Eine
verknüpfte Tabelle, die der Leser nicht sieht, lässt die Verknüpfungen
unbenannt und jedes Nachschlagen und jede Zusammenfassung darüber leer. Eine
Verknüpfung behält ihre Tabelle für immer. Ein Nachschlagen liest eine Spalte
mit Werten, keine andere Verknüpfung und kein Nachschlagen, und das Archivieren
einer Verknüpfungsspalte wird abgelehnt, solange etwas über sie liest. Ein
Export schreibt eine Verknüpfung mit den Namen ihrer Datensätze und ein
Nachschlagen mit dem Gelesenen.

## Formeln { #formulas }

Eine `formula`-Spalte ermittelt einen Wert aus den übrigen Spalten des
Datensatzes: `{Price} * {Quantity}`, `IF({Total} > 100, "large", "small")`,
`ROUND({Total} / {Count}, 2)`, `DAYS({Due}, TODAY())`. Eine Spalte wird mit ihrem
Label in geschweiften Klammern genannt, und eine Umbenennung schreibt jede Formel
um, die sie nennt. Eine Formel rechnet mit `+ - * / %`, vergleicht mit
`= <> < <= > >=`, verbindet Bedingungen mit `and`, `or` und `not` und ruft `IF`,
`ROUND`, `ABS`, `MIN`, `MAX`, `CONCAT`, `LEN`, `UPPER`, `LOWER`, `DAYS` und `TODAY`
auf. Eine Auswahl liest sich als ihr Label.

Sie darf jede lebende Spalte mit Werten lesen, auch das Ergebnis eines
Nachschlagens oder einer Zusammenfassung, aber keine Verknüpfung und keine andere
Formel, und eine Spalte, die eine Formel liest, kann nicht archiviert werden.
Beim Speichern des Schemas wird die Formel geprüft und gesagt, was nicht stimmt.
Ein Wert, der sich nicht ermitteln lässt - eine Division durch null, Text in einer
Summe, eine leere Zelle - lässt die Zelle dieses Datensatzes leer. Eine Formel
wird beim Lesen ermittelt und nie gespeichert, geschrieben, gefiltert oder
sortiert.

Dezimalzahlen werden in jeder Sprache mit Punkt geschrieben, `{Price} * 1.23`: Ein
Komma trennt die Argumente einer Funktion, deshalb wird `{Price} * 1,23` mit diesem
Hinweis abgelehnt, statt als Zahl gelesen zu werden; ebenso ein Aufruf, dem das Komma einen Wert zu viel
gibt, etwa `IF({Price} > 0,5, "yes", "no")`.

Die Zahl der Werte eines Aufrufs wird geprüft, wenn
seine Formel gespeichert wird: Eine früher gespeicherte funktioniert weiter, und die übrigen
Spalten der Tabelle lassen sich ändern, bis jemand diese Formel bearbeitet. Eine Ablehnung nennt einen
festen Grund in `details.formula.reason`, etwa `decimal_comma` oder `not_a_column`,
mit dem die Konsole ihn in der Sprache der lesenden Person sagt. Die Konsole zeigt
Zahlen, auch das Ergebnis einer Formel, mit dem Dezimaltrennzeichen der lesenden
Person - `12,177` auf Deutsch - und gruppiert eine vierstellige Zahl nicht.

## Ein Schema ändern { #changing-a-schema }

`PUT /tables/{id}/schema` nimmt die vollständige Liste der Spalten entgegen, die die
Tabelle haben soll, und die `expected_version`, die der Aufrufer zuletzt gelesen hat.
Der Service gleicht sie mit den aktuellen Spalten ab:

- Eine Spalte mit `id` ist diese Spalte. Eine Spalte ohne `id` ist neu.
- Der **Typ einer Spalte ändert sich nur in einen, als den sich ihre Werte lesen
  lassen**, und die Änderung schreibt den Wert jedes Datensatzes neu. Jeder Wert wird
  zu Text; Text wird zu einer Zahl, einem Ja/Nein, einem Datum oder einer
  Einfachauswahl, wenn er eines sagt - eine Auswahl erhält je unterschiedlichem Wert
  eine Option; eine ganze Zahl wird zur Zahl und zurück, wenn sie ganz ist; ein Datum
  wird zu Datum und Uhrzeit, und Datum und Uhrzeit werden zu dem Tag, auf den sie in
  `time_zone` fallen, einer IANA-Zeitzone mit `UTC` als Vorgabe; eine Auswahl wird zu
  mehreren und zurück, wenn es eine ist. Jede andere Änderung wird abgelehnt.
- Eine Änderung, die ein Wert nicht übersteht, wird mit Anzahl und Beispiel abgelehnt,
  und nichts wird geschrieben - es sei denn, die `id` der Spalte steht in
  `clear_unconvertible`. Dann werden diese Zellen geleert, und der Verlauf jedes
  Datensatzes behält den Wert, den er hatte. Eine Pflichtspalte wird nie geleert:
  Machen Sie sie zuerst optional. `POST /tables/{id}/schema/preview` nimmt denselben
  Inhalt entgegen und schreibt nichts. Für jede Spalte, deren Typ sich ändert, nennt es,
  wie viele Werte bleiben, neu geschrieben werden und sich nicht umwandeln lassen, mit
  bis zu drei Beispielen je Art und `can_clear`.
- Was die Spalte verwendet, lehnt eine Typänderung ab wie eine Archivierung. Ein
  Datensatz, dessen Wert sich im neuen Typ anders liest, erhält eine neue Revision,
  sodass eine Bearbeitung gegen den alten Wert ein Konflikt ist, und sein Verlauf hält
  die Änderung unter der Person fest, die sie vorgenommen hat; ein Wert, den die
  Änderung nicht berührt, lässt die Revision seines Datensatzes unverändert. Eine
  Typänderung löst keinen [Trigger](#triggers) aus: Eine Schemaänderung startet nicht
  für jeden Datensatz einen Workflow.
- Text wird zu einer `email`-, `url`-, `phone`- oder `rating`-Spalte, wenn jeder Wert
  sich so liest, und eine Zahl wird zu einer Bewertung, wenn sie eine ganze Zahl von 1
  bis 5 ist. Jede davon wird wieder zu Text, eine Bewertung auch zu einer Zahl.
- Nichts wird gelöscht. Eine weggelassene Spalte oder Option wird **archiviert**: Ihre
  Werte bleiben les- und filterbar, und ein Schreibzugriff darauf wird mit
  `ARCHIVED_COLUMN` abgelehnt.
- Archivierte zählen zu den Grenzen. Eine Tabelle hat höchstens 100 Spalten und eine
  Select-Spalte höchstens 100 Optionen, Archivierte eingeschlossen. Eine Änderung, die eine
  davon überschreiten würde, wird mit `INVALID_SCHEMA` abgelehnt und hängt keine Version an;
  eine volle Liste von Optionen lässt sich also nicht ersetzen. Fügen Sie stattdessen eine
  neue Spalte hinzu.
- Eine neue Pflichtspalte braucht einen Standardwert, weil bestehende Datensätze
  nichts für sie enthalten. Eine bestehende Spalte kann nicht zur Pflichtspalte werden,
  solange ein Datensatz keinen Wert für sie hat, und eine Pflichtspalte kann ohne
  Standardwert nicht aus dem Archiv zurückkehren, weil Datensätze, die während der
  Archivierung geschrieben wurden, keinen halten konnten.
- Eine veraltete `expected_version` ergibt `SCHEMA_VERSION_CONFLICT`.
- Eine Übermittlung, die den aktuellen Spalten entspricht, mit denselben ids, derselben
  Reihenfolge, denselben Bezeichnungen und Optionen, ändert nichts: Es wird keine Version
  angehängt, und die aktuelle Tabelle wird zurückgegeben. Eine neue Reihenfolge oder eine
  geänderte Bezeichnung ist eine Änderung.

Außer bei einer Typänderung werden Datensätze nicht umgeschrieben. Ein unter Version 1 geschriebener Datensatz
bleibt unter Version 4 lesbar und bearbeitbar; eine Pflichtspalte, die er nie hatte,
erhält beim nächsten Bearbeiten des Datensatzes ihren Standardwert.

Jede Spalte trägt eine schreibgeschützte **`revision`**, die für eine neue Spalte und
für jede Spalte, die vor ihrem Hinzufügen existierte, `0` ist. Sie zählt die
Änderungen daran, was die Werte der Spalte *bedeuten*, sodass eine veröffentlichte
[Seite](artifacts.md#live-data) erkennen kann, dass die Spalte, gegen die sie
veröffentlicht wurde, nicht mehr dieselbe ist. Sie steigt um eins bei:

- einer Typkonvertierung;
- einer Änderung an einer Formel, verglichen, nachdem eine Umbenennung durch sie
  hindurchgeschrieben wurde; eine Spalte umzubenennen, die eine Formel liest, zählt
  also nicht, wohl aber, wenn eine andere Spalte das Label übernimmt;
- einem anderen Link-, Lookup- oder Rollup-Ziel oder einem anderen Aggregat;
- dem Archivieren oder Wiederherstellen der Spalte oder dem Archivieren oder
  Wiederherstellen einer ihrer Select-Optionen.

Ein neues Label, ein neuer Standardwert oder eine neue Pflichtigkeit, eine
umbenannte Select-Option und eine neue Option lassen sie, wie sie war. Ein Filter
hält Options-IDs, daher ändert nichts davon, was ein Filter trifft. Eine
`TableRead`-Spalte kann in einer Schemaänderung so zurückgeschickt werden, wie sie
kam: Das Feld wird akzeptiert und ignoriert, und nur die Änderung selbst setzt es.

Ein Schreibzugriff auf einen Datensatz und eine Schemaänderung oder Archivierung derselben
Tabelle kommen nacheinander dran: Der Schreibzugriff wartet auf eine laufende und wird
dann an dem gemessen, was sie committet hat, sodass ein Datensatz nie in einer Tabelle
landet, die einen Moment zuvor archiviert wurde.

Beim Archivieren einer Spalte oder der ganzen Tabelle wird zuerst jeder registrierte
Dependency-Checker gefragt, ob etwas, das der Aufrufer sowohl sehen als auch ändern
kann, sie noch verwendet. Gespeicherte Ansichten (siehe
[Gespeicherte Ansichten](#saved-views)) und die Workflows, die die Tabelle lesen oder
schreiben, registrieren ihre in `app/services/virtual_tables/dependencies.py`, ebenso
Tabellen-Trigger, die jeden blockieren, der archiviert: Ein Trigger, der nach einer
nicht mehr vorhandenen Spalte filtert, käme kaputt zurück.

Eine Ablehnung führt jeden
Abhängigen in `SCHEMA_DEPENDENCY` mit `kind`, `id` und `name` auf, und `name` ist null
für einen Trigger in einem Workflow, den der Aufrufer nicht öffnen kann. Die Konsole
zeigt sie im Dialog, der gefragt hat, einen Workflow als Link darauf. Jeder andere
Abhängige wird nie genannt und blockiert den Aufrufer nie: sein Feature kommt
stattdessen selbst mit der Änderung zurecht.

## Eine Tabelle archivieren und wiederherstellen { #archiving-a-table }

Eine Tabelle wird nie gelöscht, sondern archiviert. Eine archivierte Tabelle behält
ihre Datensätze, Spalten, Ansichten und ihren Verlauf, und jedes Lesen antwortet
weiterhin. Jeder Schreibzugriff wird mit `TABLE_ARCHIVED` abgelehnt, egal wer fragt:
Kein Datensatz wird angelegt, geändert oder gelöscht, und weder ihr Name noch ihre
Spalten ändern sich. Ihr Name ist für eine neue Tabelle frei, und sie zählt weiterhin
zum [Tabellenlimit](#limits-and-retention) der Organisation.

In der Konsole findet ein Mitglied, das die Tabelle bearbeiten darf, **Tabelle archivieren** (Archive table)
im Menü **Weitere Aktionen** (More actions) auf ihrer Seite. Der Dialog sagt, was das Archivieren
bewirkt, bevor sich etwas ändert. Ein veröffentlichter Workflow, der die Tabelle noch
liest oder schreibt und den der Aufrufer bearbeiten darf, lehnt die Archivierung mit
`SCHEMA_DEPENDENCY` ab, und der Dialog führt ihn als Link auf. Gespeicherte Ansichten
und Trigger blockieren nur das Archivieren einer Spalte.

Die Seite einer archivierten Tabelle sagt, wann sie archiviert wurde. Für ein
Mitglied, das die Tabelle bearbeiten darf, trägt der Hinweis **Wiederherstellen** (Restore), das sie
unter ihrem Namen zurückholt; alle anderen lesen ihre Datensätze und erfahren, wer
sie wiederherstellen kann. **Zuletzt** auf der Tabellen-Startseite
listet aktive Tabellen, bis darüber **Auch archivierte** (Archived included) gewählt wird, und markiert
eine archivierte als **Archiviert** (Archived).

| Aktion | Route | Abgelehnt mit |
|---|---|---|
| Archivieren | `POST /tables/{id}/archive` | `SCHEMA_DEPENDENCY` (409), solange etwas die Tabelle verwendet. Zweimal archivieren ist kein Fehler. Mit `?unchanged_since=` `CONFLICT` (409), wenn sich danach ein Datensatz, eine Ansicht oder das Schema geändert hat, mit dem Namen der Person |
| Wiederherstellen | `POST /tables/{id}/unarchive` | `BAD_REQUEST` (400), wenn die Tabelle nicht archiviert ist; `ALREADY_EXISTS` (409), wenn eine aktive Tabelle inzwischen ihren Namen übernommen hat |

Beide brauchen das Recht, diese Tabelle zu bearbeiten, per Rolle oder per Grant auf
ihr, und alle anderen erhalten ein 404. `can_edit` ist auf einer archivierten Tabelle
false, daher sagt `TableRead.can_restore`, ob dieser Aufrufer sie wiederherstellen
darf. Beides wird auditiert, als `table.archived` und `table.unarchived`, und zählt
zum Schreib-Rate-Limit für Tabellen. Ein inzwischen vergebener Name wird zuerst an der
aktiven Tabelle geändert, weil eine archivierte nicht umbenannt werden kann.

## Datensätze und Revisions { #records-and-revisions }

Jeder Datensatz hat eine `revision`, die bei 1 beginnt und mit jeder Änderung steigt.

| Operation | Route | Braucht `expected_revision` |
|---|---|---|
| Erstellen | `POST /tables/{id}/records` | Nein |
| Genannte Zellen ändern | `PATCH /tables/{id}/records/{record_id}` | Ja |
| Löschen | `DELETE /tables/{id}/records/{record_id}?expected_revision=` | Ja |
| Upsert | `PUT /tables/{id}/records/by-external-id/{external_id}` | Nur wenn der Datensatz existiert |
| Lesen, exists | `GET .../records/{record_id}`, `.../by-external-id/{external_id}`, `.../exists` | Nein |

Ein Update oder Delete mit einer alten Revision wird mit `REVISION_CONFLICT` (409) und
`details.current_revision` abgelehnt; nichts wird überschrieben. Lesen Sie den Datensatz
erneut und versuchen Sie es noch einmal. Ein Upsert, der einen bestehenden Datensatz findet
und kein `expected_revision` erhält, bekommt `REVISION_REQUIRED` (428), wieder mit der
zu sendenden Revision.

Eine external id hat 1 bis 255 Zeichen und darf `/` enthalten, wie in `2026/ORD-1`. Sie darf weder NUL noch einen Zeilenumbruch enthalten. Der Service
prüft das ebenso wie die Routen. Über HTTP lehnt die Route es zuerst ab, mit
`VALIDATION_ERROR`; ein Aufrufer, der den Service direkt nutzt, erhält `INVALID_RECORD`.

Gleichzeitige Upserts derselben external id erzeugen einen Datensatz. Der Verlierer
findet ihn und wird wie ein Update beantwortet: Er braucht die Revision oder erfährt,
welche er senden muss.

Ein Update, das jede Zelle unverändert ließe, ändert nichts. Die Revision bleibt, es wird
keine Historienzeile und kein Receipt geschrieben, und der aktuelle Datensatz wird
zurückgegeben. Eine veraltete `expected_revision` ist weiterhin ein Konflikt, weil sie
zuerst geprüft wird. Ein Upsert, der den Datensatz findet, folgt derselben Regel.

Ein Delete ist ein hartes Löschen. Die Historie des Datensatzes bleibt, bis ihre Aufbewahrung sie entfernt.

### Historie und Wiederherstellen einer Revision { #record-history }

`GET .../records/{record_id}/revisions` listet die Änderungen eines Datensatzes, die
neueste zuerst. Jede nennt ihre Revision, ob sie den Datensatz angelegt oder geändert
hat, wann, und wer oder was sie vorgenommen hat: eine Person, ein Agent, ein Schlüssel
oder ein Workflow. Eine Aktualisierung listet nur die geänderten Zellen, vorher und
nachher. Ältere Zeilen, aus der Zeit bevor die Historie ihre Quelle speicherte, nennen
nur das Mitglied, in dessen Namen der Schreibvorgang lief.

`POST .../revisions/{revision}/restore` mit `expected_revision` setzt die Zellen auf
den Stand dieser Revision zurück. Das ist eine gewöhnliche Aktualisierung im Namen des
Aufrufers: Sie braucht Bearbeitungsrecht und schreibt eine neue Revision. Berechnete und
archivierte Spalten behalten ihre aktuellen Werte. Hat die Aufbewahrung diese Revision
oder eine Änderung seit ihr schon entfernt, oder hat eine Spalte, die zurückgeschrieben
würde, seitdem den Typ gewechselt, auch während die Zelle leer war, wird das
Wiederherstellen mit `BAD_REQUEST` abgelehnt.

### Kommentare { #comments }

Wer eine Tabelle sehen darf, kann Kommentare zu ihren Datensätzen unter
`.../records/{record_id}/comments` lesen und schreiben. Ein Kommentar ist Markdown mit
bis zu 10.000 Zeichen. Eine Antwort nennt den ersten Kommentar ihres Threads in
`parent_id`; Threads sind eine Ebene tief. Nur die Person, die einen Kommentar
geschrieben hat, darf ihn ändern. Ein Kommentar, den ein Agent oder ein Schlüssel
geschrieben hat, behält seinen Wortlaut. Löschen dürfen ihn sein Mitglied und alle, die
die Tabelle bearbeiten dürfen. Wer den ersten Kommentar eines Threads löscht, löscht
seine Antworten, und wer den Datensatz löscht, löscht seine Kommentare.

`mentions` nennt Mitglieder. Jedes, das die Tabelle öffnen kann, wird mit einem Link
zum Kommentar benachrichtigt. Die übrigen listet die Antwort in `unreached`. Ein
Kommentar gewährt nie Zugriff. Eine Benachrichtigung verschwindet aus dem Posteingang,
sobald ihr Empfänger den Zugriff auf die Tabelle verliert. Ein Mitglied darf neben dem
Schreiblimit für Tabellen höchstens 20 Kommentare pro Minute schreiben oder ändern, da
jeder alle benachrichtigen kann, die er nennt.

### Was auf einen Datensatz verweist { #linked-from }

`GET .../records/{record_id}/linked-from` listet bis zu 50 Datensätze anderer Tabellen,
deren Link-Spalte diesen Datensatz nennt, jeweils mit Tabelle, Spalte und Titel, sowie
die Projekte, die die Tabelle des Datensatzes enthalten. Gelistet werden nur Tabellen,
die der Aufrufer sehen darf, und Projekte, die er öffnen darf. `has_more` sagt, dass die
Liste an ihrer Grenze angehalten hat.

## Datensätze in der Konsole bearbeiten { #editing-in-the-console }

Katalog und die Ansichten Table, Kanban und List verwenden ein gemeinsames Panel mit Suche und gespeicherten Ansichten. **Datensatz hinzufügen** (Add record) nutzt zwei Spalten auf großen Bildschirmen und eine auf dem Telefon; Langtext und Verknüpfungen behalten die volle Breite. Das Datensatz-Panel nutzt die gemeinsame Tastatur- und Fokussteuerung der Konsole. **Spalten** klappt vorhandene Auswahloptionen hinter ihrer Anzahl ein. Ladefehler bei Datensätzen bieten **Erneut versuchen** (Retry).

Die Karten des Katalogs sagen, wie viele Datensätze und aktive Spalten jede Tabelle hat,
wer sie erreichen darf und wann sie sich zuletzt geändert hat. Auf der Seite einer
Tabelle zeigt jede Kopfzeile den Typ ihrer Spalte als Symbol, Zahlen stehen
rechtsbündig, und Daten lesen sich so, wie Ihre Sprache sie schreibt. Das
Datensatz-Panel trägt die erste Spalte des Datensatzes als Titel und sagt, wann er
hinzugefügt und zuletzt geändert wurde.

Ein Klick auf den Namen einer Tabelle oben auf ihrer Seite benennt sie um, ebenso
**Umbenennen** (Rename) unter **Weitere Aktionen**: Enter oder ein Klick daneben speichert, Escape lässt
den Namen, wie er war, und ein Name, den schon eine andere aktive Tabelle trägt, wird
unter dem Feld abgelehnt, mit dem Versuch darin. Beides sieht nur, wem `can_manage` der
Tabelle es erlaubt; auf einem Aufgabenboard sind das ein Owner oder Admin oder die
Leitung des Bereichs, zu dem das Board gehört.

Ein Mitglied, das die Tabelle bearbeiten darf, fügt Datensätze auf ihrer Seite hinzu,
ändert und löscht sie. **Datensatz hinzufügen** fragt nach einem Wert je aktiver Spalte, im Typ
der Spalte. Eine Pflichtspalte ohne Standardwert ist mit `*` markiert und muss
ausgefüllt sein, bevor der Datensatz geschrieben wird; jede andere leere Spalte
übernimmt ihren Standardwert. Ein Klick auf eine Zelle bearbeitet sie direkt: Enter
oder ein Klick daneben speichert, Escape lässt sie unverändert, und ein Ja/Nein, das
nicht leer sein darf, wechselt mit einem Klick. Die Pfeiltasten wechseln zwischen Zellen, und die Schaltfläche zum Aufklappen am
Zeilenanfang, neben der Zeilennummer, öffnet den ganzen Datensatz.

Die Zeile unter dem Raster fügt Datensätze beim Tippen hinzu: Was du tippst, landet
in der ersten Textspalte, und Enter legt den Datensatz an und lässt die Zeile für den
nächsten bereit. Eine Tabelle mit einer weiteren Pflichtspalte öffnet stattdessen
**Datensatz hinzufügen** mit dem getippten Wert, sodass nichts geschrieben wird, bevor alle
Pflichtwerte da sind.

Jede Bearbeitung ist ein `PATCH` gegen die angezeigte Revision, daher wird eine
Bearbeitung, die gegen eine neuere Änderung verliert, abgelehnt statt darüber
geschrieben. Der Datensatz öffnet sich dann mit dem abgelehnten Wert neben **Neu laden und erneut anwenden** (Reload and
reapply) und wird neu gelesen: Das Feld sagt, was es jetzt enthält, wer den Datensatz
zuletzt geändert hat und wann, und der Titel des Panels zieht nach. Markierte Zeilen bieten **Löschen** (Delete) für alle an, jede gegen ihre eigene
Revision: Ein zwischenzeitlich geänderter Datensatz bleibt erhalten, und die Konsole
sagt, wie viele es waren. Das Datensatz-Panel löscht einen einzelnen Datensatz auf
dieselbe Weise.

Ein Löschen wartet ein paar Sekunden mit **Rückgängig** (Undo) in seiner
Meldung, bevor es gesendet wird; die Datensätze verschwinden sofort aus jeder Ansicht,
und Undo bringt sie unverändert zurück. Wer die Tabelle nur ansehen darf, sieht dasselbe Raster schreibgeschützt,
und ein Klick auf eine Zeile öffnet den Datensatz.

Für ein Mitglied, das die Tabelle bearbeiten darf, öffnet der Kopf einer Spalte ein Menü.
**Aufsteigend sortieren** (Sort ascending) und **Absteigend sortieren** (Sort descending) sortieren das Raster nach ihr, und **In dieser Ansicht ausblenden** (Hide in
this view) nimmt sie vom Bildschirm, bis die Schaltfläche für ausgeblendete Spalten sie
wieder zeigt; **Ansicht speichern** (Save view) speichert beides. **Umbenennen** und **Spalte archivieren** (Archive column) ändern die
Tabelle für alle, jeweils als dieselbe neue Schemaversion, die der Dialog Columns
schreiben würde, und eine Archivierung von etwas, das noch verwendet wird,
wird abgelehnt, mit den Workflows, Ansichten und Triggern im Dialog. Das **+** nach der letzten Spalte fügt eine hinzu,
anfangs optional.

**Typ ändern** (Change type) bietet nur die Typen an, in die sich die Werte der
Spalte umwandeln lassen, und zeigt die Folgen, bevor etwas gespeichert wird: wie viele
Werte neu geschrieben werden und unverändert bleiben, einige Beispiele und wie viele
sich nicht umwandeln lassen. Diese werden erst geleert, wenn das Kästchen darunter
angehakt ist, und eine Pflichtspalte, die solche Werte enthält, behält ihren Typ, bis
sie optional ist. **Spalten** zeigt dieselbe Vorschau unter jeder Spalte, deren Typ
sich ändert.

In **Spalten** macht **Erforderlich** (Required) eine Spalte zur Pflicht, und eine archivierte Spalte
wandert unter **Archived columns**, wo **Wiederherstellen** sie samt ihren Werten
zurückbringt.

Das Lesen des Vergleichs erhält ungespeicherte Änderungen anderer Felder und deren ursprüngliche Revision. Ein weiterer Konflikt liest einen neuen Vergleich; eine Antwort für einen geschlossenen Datensatz schließt keinen anderen. Lange Werte erscheinen als gekürzte Vorschau.

### Ein Datensatz als Seite { #record-page }

**Als Seite öffnen** oben im Datensatzbereich öffnet den Datensatz unter
`/tables/{table_id}/records/{record_id}`, einer Seite mit eigener Adresse, die Sie als
Lesezeichen speichern oder versenden können. Sie liest sich wie ein Dokument: Der
Name des Datensatzes ist ihr Titel (bei einem nummerierten Datensatz sein erster Text,
der Schlüssel in der Brotkrumenleiste), die Felder sind ein Streifen von Eigenschaften, die
ein Feld erst zeigen, wenn Sie darauf zeigen, und eine Rich-Text-Spalte steht zuletzt
als Dokument des Datensatzes. Jedes Feld speichert einzeln
gegen die Revision des Datensatzes, wie im Bereich, sodass eine zwischenzeitliche
Änderung neben Ihrer Bearbeitung erscheint, statt überschrieben zu werden. **Als Zeile
öffnen** führt mit geöffnetem Bereich zurück zur Tabelle. Auf einem Aufgabenboard, das
Sie bearbeiten dürfen, schließt **Als erledigt markieren** die Aufgabe auf ihrer Seite ab.

Unter dem Dokument enthält **Kommentare** das Gespräch über den Datensatz: **Antworten**
hält einen Thread zusammen, und `@` im Kommentarfeld oben im Thread nennt ein Mitglied
aus demselben Menü wie im Chat, das benachrichtigt wird, wenn es die Tabelle öffnen kann. Eine Benachrichtigung verlinkt ihren Kommentar, zu dem
die Seite scrollt und den sie markiert.

**Aktivität** listet jede Änderung mit dem, wer
oder was sie vorgenommen hat, und den geänderten Zellen, die Werte einer Auswahl in den
Farben ihrer Optionen, und **Wiederherstellen** setzt
nach Rückfrage eine frühere Revision zurück, außer eine Spalte, die es zurücksetzen
würde, hat seitdem ihren Typ geändert: Die Werte von vor der Änderung sind im alten Typ
gespeichert. **Verlinkt von** listet die Datensätze
anderer Tabellen, die hierher verlinken, und die Projekte, die die Tabelle enthalten,
und fehlt, wenn es keine gibt.

Das `@`-Menü bietet auch **Agenten** an: Ein Kommentar, der einen Agenten mit `@` nennt,
fragt ihn. Der Agent läuft in Ihrem Namen, mit Ihrem Budget und Ihrem Zugriff, und liest
den Datensatz und den bisherigen Thread als Daten. Während er läuft, zeigt die Seite, dass
er antwortet; scheitert der Lauf, sagt sie, warum. Seine Antwort wird nicht von selbst
veröffentlicht: Nur Sie sehen sie im Thread, bis Sie **Antwort veröffentlichen** wählen,
was sie dort als den Agenten veröffentlicht, oder **Verwerfen**.

Der Agent hat gelesen,
was jeder schrieb, der kommentieren darf, und mit Ihrer Berechtigung gehandelt, deshalb
lesen Sie seine Antwort, bevor der Thread sie liest. Aus demselben Grund wartet jede
Änderung, die er mit den eigenen Werkzeugen der Plattform oder über einen gebundenen
MCP-Server vornähme, auch ein Kommentar, auf Ihre Freigabe, und Ihre Agenda, Ihre
Chat-Konten, die auf Sie wartenden Freigaben und die Dateien eines Projekts kann er nicht
lesen. Agenten, an die er delegiert, gelten dieselben Grenzen.

Über die API ist das das Feld `ask_agent_id` eines neuen Kommentars, und `asked` ist die
abzufragende Laufanfrage. `GET .../comments/answers` listet die Antworten, die auf Sie
warten, `POST .../comments/answers/{request_id}` veröffentlicht eine als den Agenten, und
`DELETE` auf demselben Pfad verwirft sie. Über jede Antwort wird einmal entschieden. Ein
API-Schlüssel erreicht diese drei nur, wenn er für `agents:run` ausgestellt wurde, wie beim
Lesen einer Laufanfrage, und eine Antwort wartet auf die Zugangsdaten, mit denen gefragt
wurde: Eine in der Konsole erbetene sehen Ihre Schlüssel nicht, eine mit einem Schlüssel
erbetene weder die Konsole noch ein anderer Schlüssel.

### Lebende Blöcke in einem Dokument { #document-blocks }

Ein `/` am Zeilenanfang eines Dokuments bietet neben Überschriften, Listen und dem Rest
drei lebende Blöcke an. **Verknüpfte Tabellenansicht** zeigt die Zeilen einer anderen
Tabelle als Tabelle, Liste, Board oder Kalender, wahlweise über eine ihrer gespeicherten
Ansichten und nur für die Datensätze, deren Verknüpfungsspalte auf diesen Datensatz
zeigt. **Diagramm aus einer Tabelle** zählt die Datensätze dieser Tabelle oder summiert
eine ihrer Zahlenspalten je Wert einer anderen Spalte. **Datensatz erwähnen** setzt
einen Link auf die Seite eines Datensatzes in den Satz.

````text
```table-view
table: <table id>
view: <saved view id>
layout: board
links-here: <link column id>
limit: 10
```
````

Das Dokument bleibt Markdown. Eine Ansicht oder ein Diagramm ist ein Codeblock in der
Sprache `table-view` oder `table-chart`, ein `key: value` pro Zeile, sodass auch ein
Agent oder die API einen schreiben kann. Ein Diagramm nimmt `table`, `group`, eine
optionale Zahlenspalte `value` (ohne sie wird gezählt), `type` (`bar`, `line` oder
`pie`) und `title`.

Jeder Block wird mit dem Zugriff der lesenden Person gelesen und aktualisiert, solange
die Seite offen ist. Wer die Tabelle nicht öffnen darf, sieht, dass dort eine Tabelle
steht, aber weder ihren Namen noch ihre Zeilen. Ein Block, den die Konsole nicht kennt,
oder einer mit einem unbekannten Schlüssel erscheint als der Code, als der er
geschrieben wurde. Ein Diagramm liest höchstens 500 Datensätze und zeichnet zwölf
Gruppen; den Rest fasst es zu einer zusammen.

### Einen Agenten schreiben lassen { #agent-drafts }

**Einen Agenten hier schreiben lassen** im selben `/`-Menü bittet einen der veröffentlichten
Agenten, die Sie ausführen dürfen, in das Dokument zu schreiben. Sie sagen, was Sie
möchten; der Agent liest den Datensatz - Titel, Eigenschaften, Dokument und die
verknüpften Datensätze - als Daten, nicht als Anweisungen, und läuft in Ihrem Namen, mit
Ihrem Budget und Ihrem Zugriff, wie jeder Lauf, den Sie starten. Seine Antwort erscheint
neben dem Dokument als Vorschlag. **Einfügen** setzt sie dort ein, wo Sie `/` getippt
haben, und speichert das Dokument in Ihrem Namen; die Aktivität des Datensatzes nennt den
Agenten, der den Entwurf schrieb. **Verwerfen** lässt das Dokument, wie es war. Solange Sie
nicht gewählt haben, wird nichts geschrieben. Da jeder den Datensatz schreibt, der die
Tabelle bearbeiten darf, zitiert der Lauf andere: Er erreicht weder Ihre eigenen Lesezugriffe
noch Ihre persönlichen Konten, und jeder Schreibvorgang auf der Plattform wartet auf Ihre
Freigabe.

Über die API stellt `POST /api/v1/tables/{table_id}/records/{record_id}/drafts` mit
`agent_id` und `instruction` den Lauf in die Warteschlange und antwortet mit `202` und der
abzufragenden Laufanfrage. Dafür sind Bearbeitungsrechte an der Tabelle und das Recht,
den Agenten auszuführen, nötig. Die Antwort zu übernehmen ist eine gewöhnliche
Aktualisierung des Datensatzes mit der Lauf-ID in `drafted_by_run_id`; nur wer gefragt
hat, kann den eigenen Lauf angeben.

### Spalten, die ein Agent füllt { #agent-columns }

**Mit einem Agenten füllen** (Fill with an agent) im Menü einer Spaltenüberschrift beauftragt einen der
veröffentlichten Agenten, die Sie ausführen dürfen, die Zellen dieser Spalte zu schreiben.
Sie geben eine Anweisung und die Spalten, die er liest, höchstens 20; der Agent erhält
deren Werte als Daten, nie als Anweisungen, und beantwortet eine Zelle nach der anderen mit
einem Wert vom Typ der Spalte, wie sicher er ist, und den Webseiten, die er genutzt hat.
Ein Agent füllt Text, langen Text, Zahlen, ganze Zahlen, Bewertungen, eine Einfachauswahl,
Datumsangaben und Links. Eine Einfachauswahl braucht zuerst ihre Optionen: Der Agent
wählt eine davon.

Jede Zelle läuft als die Person, die sie wollte: wer **Start** gedrückt hat oder wessen
Änderung den Datensatz eingereiht hat, mit deren Budget und Zugriff, wie jeder Lauf, den
sie startet. Sie läuft nie als das Mitglied, das die Spalte eingerichtet hat, sodass das
Bearbeiten einer gelesenen Zelle weder dessen Budget ausgibt noch erreicht, worauf es
Zugriff hat. Jede Antwort ist ein Lauf mit der Oberfläche `table` und erscheint wie jeder
andere unter **Runs** und in Kostenberichten.

Die Änderung von jemandem, der den Agenten nicht ausführen darf, oder von einem Agenten,
einer Routine oder einem API-Lauf reiht nichts ein: Der Datensatz wartet, bis jemand, der
es darf, **Start** drückt. Verlässt die Person, für die eine Zelle eingereiht wurde, die
Organisation, verliert sie die Tabelle oder darf sie den Agenten nicht mehr ausführen,
wird diese Zelle übersprungen, und die übrigen laufen weiter.

Der Dialog schätzt ein Füllen vor dem Start: wie viele Zellen und was sie kosten würden,
nach den bisherigen Kosten dieser Spalte oder, falls sie nie gefüllt wurde, nach den
letzten Läufen des Agenten ohne die
[Arbeit der Plattform](governance.md#what-the-dashboards-aggregates-show). **Start** füllt die leeren Zellen; **Fill every cell again**
überschreibt auch Zellen, die Personen bearbeitet haben. Das Füllen kann auch von selbst
laufen, wenn ein Datensatz hinzukommt, wenn sich eine gelesene Spalte ändert, oder in
beiden Fällen. Ein Streifen über der Tabelle zeigt den Fortschritt, die Kosten und
**Stoppen** (Stop). Der Cursor des Agenten steht mit Gesicht und Namen auf der Zelle, die er
gerade füllt; die API nennt diesen Datensatz als `asking_record_id`.

Eine Füllung arbeitet ihre Zellen in Stapeln von höchstens zwanzig ab und beginnt
Zellen nicht länger als die Hälfte des Zeitlimits des Workers; scheitert jeder Versuch eines
Stapels, stoppt die Füllung als fehlgeschlagen, behält die geschriebenen Zellen, und der Rest
wartet auf den nächsten **Start**. Die Füllungen einer Organisation laufen untereinander
Stapel für Stapel, sodass Füllungen vieler Tabellen warten, statt alle gemeinsam genutzten
Worker zu belegen.

Jede gefüllte Zelle trägt eine Markierung: gefüllt, **Zu prüfen** (Needs review), wenn der Agent
unsicher war und die Spalte eine Prüfung verlangt, oder fehlgeschlagen. Geöffnet zeigt sie
die Notiz des Agenten, seine Quellen und einen Link zum Lauf. Die Bearbeitung einer Person
gewinnt immer: Sie entfernt die Markierung, und nur ein erneutes Füllen überschreibt sie.

Endet ein Füllen mit Zellen, die zu prüfen sind oder die der Agent nicht füllen konnte,
erhält das Mitglied, dessen Änderung oder **Start** es begonnen hat, pro Spalte und Tag
eine Benachrichtigung **Zu prüfende Zellen** (Cells to review). Ebenso meldet sie ein Füllen,
das vorzeitig anhält: am Tageslimit, bei aufgebrauchtem Budget, nach einem fehlgeschlagenen
Stapel oder durch **Stoppen**; Zellen, die es nicht erreicht hat, zählen nicht. Eine einzelne Zelle
verschickt keine eigene Benachrichtigung, weder wenn sie gefüllt wird noch wenn sie
fehlschlägt.

Die Benachrichtigung öffnet die Prüfung der Spalte, die auch **Prüfen** in der Leiste
öffnet: jede unsichere Antwort mit Notiz und Quellen, danach jede Zelle, die der Agent nicht füllen konnte. **Behalten**
übernimmt eine Antwort unverändert und ändert nur ihre Markierung; **Zum Korrigieren
öffnen** öffnet den Datensatz; **Leere Zellen erneut füllen** startet ein Füllen der
fehlgeschlagenen. Ein Füllen, das mit fehlgeschlagenen Zellen endet, behält seine Leiste
samt Kosten einen Tag lang.

Eine Antwort wird nicht geschrieben, wenn sich das Gelesene geändert hat, während der Agent antwortete: eine Zelle, aus der sie ermittelt wurde, ein Wert, den ein `lookup` oder `rollup` aus einem verknüpften Datensatz übernommen hat, die Definition einer Formel oder der Name einer gelesenen Spalte oder Auswahloption. Der Datensatz wird mit seinem jetzigen Inhalt erneut gefragt. Eine Änderung am Füllen der Spalte stoppt das laufende Füllen, sodass nichts nach der alten Anweisung geschrieben wird.

Ein Füllen schreibt höchstens 500 Zellen, die in den letzten 24 Stunden gestarteten
Füllvorgänge einer Tabelle zusammen höchstens 2.000; der Rest wartet auf ein späteres
Füllen. Jedes Füllen prüft diese Zahl, bevor es nach einer Zelle fragt; gleichzeitig
laufende Füllvorgänge einer Tabelle können daher jeweils die begonnene Zelle über die
Grenze hinaus beenden. Ist das Budget aufgebraucht, stoppt
das Füllen, und seine Zellen bleiben für das nächste in der Warteschlange.

Ein Agent, der
für einen Werkzeugaufruf die Freigabe einer Person braucht, kann keine Zelle füllen: Seine
Zellen schlagen fehl. Die übrigen Werkzeuge des Agenten, darunter die Websuche, sind die,
die seine eigene Spezifikation ihm gibt, aber ein Füllen läuft wie ein Lauf, der andere
Personen zitiert, denn wer die Tabelle bearbeiten darf, schreibt ihre Zeilen und liest ihre
Zellen: Die eigenen Lesewerkzeuge der Person, etwa ihr Kalender und ihre offenen
Freigaben, werden nicht angeboten, und ein Schreibvorgang auf der Plattform wartet auf
sie, sodass die Zelle fehlschlägt.

Über die API liefert `POST /api/v1/tables/{table_id}/columns/{column_id}/fill` mit
`dry_run: true` die Schätzung; ohne startet es auch das Füllen. `POST .../fill/stop`
stoppt es, und `GET .../fill` liest das letzte. `GET .../fill/review` blättert durch die
Datensätze, deren Zelle auf eine Person wartet, und `POST
.../fill/review/{record_id}/accept` behält eine unsichere Antwort, mit der `revision` des
Datensatzes, bei der sie gelesen wurde, und der `run_id` der Antwort aus `cell_meta`: Hat eine Füllung seitdem erneut geantwortet, auch mit demselben Wert, kommt 409. Das Feld `fill` einer Spalte im Schema
enthält ihre Einstellungen, und `cell_meta` an einem Datensatz sagt, welche seiner Zellen
ein Agent gefüllt hat.

### Import und Export { #import-and-export }

Ordne beim CSV-Import jede Tabellenspalte, einschließlich **Externe ID** (External id), nur einmal zu. Doppelte Ziele werden markiert und blockieren den Import, bis du ein anderes Ziel wählst oder eine Dateispalte überspringst.

Exporte lesen höchstens 4 MiB des entpackten Datensatz-JSON pro Seite (oder
einen Datensatz), mit maximal 500 Datensätzen pro Seite. Eine Organisation kann
einen Export gleichzeitig übertragen und zehn pro Minute starten. Weitere
Anfragen erhalten `429` mit `Retry-After`; danach erneut versuchen. Die Startbegrenzung
bleibt bei ausgefallenem Redis pro Prozess erhalten; die Datenbank erzwingt
weiterhin einen gleichzeitigen Export pro Organisation.
Ein Servercursor hält den Datensatz-Snapshot des Exports stabil und lädt höchstens
vier Datensätze vorab. Er schließt nach Abschluss oder Abbruch; spätere Seiten
durchlaufen frühere Datensätze nicht erneut.

**Exportieren** (Export), unter **…** neben **Teilen** (Share), speichert, was die Seite zeigt, als CSV-Datei: die Datensätze, die Filter und
Suche treffen, in der Reihenfolge des Rasters, unter seinen sichtbaren Spalten. `POST
/tables/{id}/records/export` tut dasselbe für einen Aufrufer, mit denselben Filtern,
Suche, Sortierung und einer Liste `columns`. Eine Option wird als ihre Bezeichnung
geschrieben, mehrere als `a; b`, und eine Textzelle, die eine Tabellenkalkulation als
Formel lesen würde, beginnt mit `'`. Mehr als 100.000 passende Datensätze werden mit
`EXPORT_TOO_LARGE` (413) abgelehnt.

**Importieren** (Import), im selben Menü, liest eine komma- oder semikolongetrennte CSV-Datei, deren erste Zeile die
Spalten benennt. Jede Spalte der Datei wird der gleichnamigen Tabellenspalte oder
**Externe ID** zugeordnet und kann umgelenkt oder übersprungen werden. Ein Wert, der
sich nicht als Typ seiner Spalte lesen lässt, lässt seine Zeile scheitern, bevor etwas
gesendet wird. Der Rest geht zu je 200 an `POST /tables/{id}/records/batch`, das jeden
Datensatz einzeln schreibt und die abgelehnten mit ihren Codes auflistet, und die Konsole
listet jede gescheiterte Zeile mit ihrer Zeilennummer. Jeder hinzugefügte Datensatz
startet die Trigger der Tabelle wie jeder andere.

Mit zugeordneter **Externe ID** importiert **Datensätze aktualisieren, die schon hier sind** (Update records already here) eine Datei
erneut, um die Tabelle zu aktualisieren: Eine Zeile, deren externe ID die Tabelle schon
hat, ändert die genannten Zellen dieses Datensatzes, statt als vergeben abgelehnt zu
werden (`update_existing` im Batch), und der Import zählt, was er hinzugefügt und was er
aktualisiert hat.

Einen Datensatz, den jemand nach Beginn des Imports geändert hat, lässt er unverändert
und führt ihn als `REVISION_CONFLICT` auf: Der erste Batch antwortet mit `as_of`, dem
Beginn nach der Serveruhr, und die übrigen senden es zurück. Eine Zeile, die eine
externe ID wiederholt, die die Datei schon genannt hat, wird aufgeführt statt gesendet,
und der Batch lehnt eine Zeile, die eine ID wiederholt, die er schon enthält, mit
`INVALID_RECORD` ab.

#### Eine große Datei { #import-a-large-file }

Eine Datei über 10 MB wird im Browser nur bis zu ihren ersten Zeilen gelesen. Der Import
zeigt ihre Größe und wie viele Datensätze die Tabelle noch aufnimmt
(`TABLES_MAX_RECORDS_PER_TABLE`), sendet sie dann in Teilen zu 8 MB an den Server, und
ein Worker importiert sie dort Batch für Batch nach denselben Regeln wie oben: Jede Zeile
wird gegen ihre Spalte geprüft, eine externe ID zugeordnet oder abgelehnt, und jeder
Datensatz ist ein eigener Schreibvorgang des Mitglieds, der die Trigger der Tabelle
startet.

Zeilen über dem Limit der Tabelle werden nicht importiert; der Import hält dort
an und sagt es. Ein fehlgeschlagener Teil wird erneut gesendet, bis zu viermal, und wer
dieselbe Datei im selben Browser erneut wählt, setzt ein unvollständiges Hochladen fort.
Eine Datei, die der Browser nicht als dieselbe erkennen kann, etwa eine bearbeitete Kopie
mit gleichem Namen und gleicher Größe, hält das alte Hochladen an und beginnt neu. Das
Hochladen braucht den offenen Tab, der Import danach nicht.

Die Tabelle zeigt den Import über ihren Datensätzen, solange er hochlädt oder läuft, mit
**Anhalten**, und einen Tag nach seinem Ende, was er hinzugefügt, aktualisiert und
abgelehnt hat, mit den ersten 100 abgelehnten Zeilen und ihren Nummern. Eine Tabelle
führt einen Import zur Zeit. Ein Hochladen, das einen Tag unvollständig bleibt, wird
abgebrochen, und die Teile eines beendeten Imports werden gelöscht. Ein Import hält von
selbst an, wenn das Mitglied, das ihn gestartet hat, die Tabelle nicht mehr bearbeiten
kann, die Tabelle archiviert wird oder eine Zeile nicht als CSV lesbar ist.

`POST /tables/{id}/imports` startet einen mit Dateiname, Größe, Trennzeichen (`,`, `;`
oder Tabulator) und dem Ziel jeder Dateispalte (eine Spalten-ID, `external_id` oder
`null`); für den Schlüssel eines Agenten und über `TABLES_MAX_IMPORT_BYTES` (100 MiB)
wird er abgelehnt, mit `QUOTA_EXCEEDED` auch dann, wenn die Importe der Organisation
gleichzeitig mehr Dateien als `TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` (10 GiB) halten würden. Jeder Teil sind die rohen Bytes von
`PUT /tables/{id}/imports/{import_id}/parts/{index}`, der Reihe nach, vom Mitglied und
mit dem Schlüssel, die den Import gestartet haben (oder ohne Schlüssel, wenn so gestartet);
`GET /tables/{id}/imports` und `GET /tables/{id}/imports/{import_id}` lesen den
Fortschritt, und `POST /tables/{id}/imports/{import_id}/stop` hält ihn an.

`time_zone` beim Start nennt die IANA-Zone, in der ein Zeitstempel ohne Offset gelesen
wird; ohne sie ist es UTC. Die Konsole sendet die des Browsers, sodass eine Datei im
Hintergrund ihre Zeiten liest wie ein Import im Browser; ein reines Datum ist in beiden
Mitternacht UTC.

**Neue Tabelle** (New table) beginnt mit einer Spalte **Name**. Geben Sie den Tabellennamen an, wählen Sie, wer sie sehen kann, und fügen Sie die Spalten hinzu; die Beschreibung steht unter **Weitere Optionen** (More options). Eine Tabelle beginnt als **Nur ich** (Only me); **Alle** (Everyone) öffnet sie für die Organisation, und **Bestimmte Personen** (Some people) teilt sie mit den gewählten Gruppen und Mitgliedern, jeweils auf `read`, in derselben Anfrage (`group_ids` und `user_ids` bei `POST /tables`). Stattdessen kann sie mit einer Datei
beginnen: **Mit einer CSV-Datei beginnen** (Start from a CSV file) macht aus der Kopfzeile Spalten und gibt jeder den engsten Typ, als den
sich alle ihre Werte lesen lassen - Ganzzahl, Zahl, Ja/Nein, Datum, Datum und
Uhrzeit in ISO, eine E-Mail-Adresse oder ein Link - und sonst Text, oder langen Text, sobald ein Wert einen Zeilenumbruch
hat oder länger als 1.000 Zeichen ist. Der Name kommt aus der Datei, und beides lässt
sich vor dem Erstellen ändern, was weniger kostet als eine spätere Typänderung. Sobald die
Tabelle existiert, öffnet sich der Import mit jeder Spalte schon zugeordnet, danach die
Tabelle.

## Sichere Wiederholungen { #safe-retries }

Jeder Schreibzugriff auf Datensätze akzeptiert einen `Idempotency-Key`-Header (höchstens
128 Zeichen). Eine Wiederholung mit demselben Schlüssel und demselben Body liefert die
erste Antwort mit `Idempotent-Replayed: true` und schreibt nichts, selbst wenn sich der
Datensatz inzwischen geändert hat. Derselbe Schlüssel mit einem anderen Body wird mit
`IDEMPOTENCY_KEY_REUSED` abgelehnt.

Der Header kennzeichnet ein wiederholtes Create, Update, Upsert oder einen wiederholten Batch. Ein wiederholtes
Delete antwortet wie beim ersten Mal mit 204 und wird nicht gekennzeichnet.

Ein Schlüssel gehört dem Aufrufer und der Art des Schreibzugriffs, sodass zwei Aufrufer
dieselbe Zeichenfolge verwenden können und ein Aufrufer sie für ein Create und ein
Upsert nutzen kann. Nur Erfolge werden gespeichert: Ein abgelehnter Schreibzugriff
hinterlässt keine Quittung; Sie korrigieren ihn also und wiederholen ihn mit demselben
Schlüssel.

Eine Wiederholung wird nur einem Aufrufer beantwortet, der die Tabelle noch bearbeiten
darf. Nach dem Entzug des Zugriffs ist dieselbe Wiederholung ein 404.

Ein Receipt hält 24 Stunden. Danach ist der Schlüssel vergessen, und derselbe Schlüssel mit
demselben Body ist ein neuer Schreibzugriff: Er wird erneut ausgeführt, statt die erste
Antwort zurückzugeben. Wiederholen Sie innerhalb des Fensters und behandeln Sie eine
längere Pause als neue Anfrage. Die Lebensdauer wird beim Verwenden des Schlüssels
durchgesetzt und gilt daher auf die Stunde genau; der tägliche Sweep gibt nur den Platz
von Receipts frei, die niemand wiederholt hat.

Beim Entfernen einer Gruppe, eines Projekts oder eines Kontos werden die der
Task-Board-Tabelle zugeordneten Receipts gelöscht, einschließlich der Batch-Ergebnisse.
Beim Upgrade werden ältere Batch-Ergebnisse ohne Tabellen-id gelöscht, da sich ihre
Tabellenzuordnung nicht rekonstruieren lässt. Ihre Schlüssel bleiben bis zum Ablauf
erhalten: Dieselbe Anfrage liefert `IDEMPOTENCY_RESULT_PURGED` (409) und schreibt nichts.
Prüfen Sie die Tabelle, bevor Sie einen neuen Schreibzugriff starten. Andere Receipt-Arten
bleiben unverändert.

## Auflisten und Filtern { #listing-and-filtering }

`GET /tables/{id}/records` blättert durch eine Tabelle; `POST /tables/{id}/records/query`
fügt typisierte Filter hinzu, die alle zutreffen müssen. Beide sind begrenzt: `limit`
liegt zwischen 1 und 100, `skip` bei höchstens 10.000, und eine Abfrage hat höchstens 20
Filter.

`search` ist Text, den ein Datensatz enthalten muss, ohne Beachtung der Groß- und
Kleinschreibung, in einer aktiven Text- oder Langtextspalte oder in der Bezeichnung
einer Auswahloption, die er hält. Die Suche wird mit den Filtern kombiniert, und eine
leere Suche sucht nichts. Eine gespeicherte Ansicht bewahrt sie neben ihren Filtern auf.
In der Konsole sendet das Suchfeld sie, und **Filter** schreibt die Bedingungen: eine
Spalte, einen Operator, den ihr Typ unterstützt, und einen Wert. Jede vollständige
Bedingung grenzt die Datensätze sofort ein, und **Ansicht speichern** speichert Bedingungen,
Suche und Sortierung in der angezeigten Ansicht.

Die Reihenfolge ist total. Auf die gewünschte Sortierung (`created_at`, `updated_at`
oder eine sortierbare Spalte) folgt die Datensatz-id, sodass eine Seite in einer
unveränderten Tabelle nie einen Datensatz wiederholt oder überspringt. Datensätze ohne
Wert in der sortierten Spalte kommen in beiden Richtungen zuletzt. Eine
`multi_select`-Spalte lässt sich nicht sortieren. `updated_at` wird beim Erstellen eines
Datensatzes gesetzt und rückt mit jeder Bearbeitung vor, sodass Datensätze, die niemand
bearbeitet hat, nach ihrer Erstellungszeit sortieren.

Eine Auflistung hat kein `total`, weil das Zählen einer gefilterten Tabelle nicht billig
ist: `has_more` sagt, ob eine weitere Seite folgt. `POST /tables/{id}/records/count`
beantwortet diese Frage getrennt, für die Filter und die Suche einer Abfrage, und zählt
höchstens bis 100.000; `capped` sagt, dass mehr passen. Die Konsole zeigt diese Zahl neben
den Ansichts-Tabs, und ihr Raster lädt beim Scrollen jeweils hundert Datensätze und
zeichnet nur die sichtbaren Zeilen. Jenseits der 10.000 Datensätze, die eine Abfrage
überspringen darf, bittet es um einen Filter oder eine Suche.

## Gespeicherte Ansichten { #saved-views }

**Sortieren** neben **Filter** wählt eine sortierbare Spalte und aufsteigende oder absteigende Reihenfolge für Tabelle, Liste oder Karten innerhalb jeder Kanban-Spalte. Ausgeblendete sortierbare Spalten und Systemdaten bleiben verfügbar. Die Schaltfläche zeigt Spalte und Richtung. Der Server sortiert vor der Seiteneinteilung, auch noch nicht geladene Datensätze. **Ansicht speichern** behält die Reihenfolge zusammen mit Filtern und Darstellung; **Als neue Ansicht speichern** (Save as a new view) im Menü **⋯** neben der Ansichtsauswahl erstellt eine neue Ansicht. **Standardreihenfolge: älteste zuerst** stellt die Sortierung nach Erstellungsdatum wieder her.

**Ansichtseinstellungen** steuert Reihenfolge und Sichtbarkeit aller Spalten einschließlich Systemfelder. Ziehe Spalten oder nutze die Pfeile; in Table ziehe einen Spaltenkopf auf einen anderen oder wähle **Nach links** (Move left) bzw. **Nach rechts** (Move right) in seinem Menü; ausgeblendete Systemfelder behalten ihre automatischen Werte. **Text umbrechen** zeigt vollständigen Text mit Zeilenumbrüchen, ausgeschaltet bleiben Zeilen kompakt. Wähle automatische, ISO-, Tag-zuerst-, Monat-zuerst- oder lange Datumsangaben und automatische, 24-Stunden-, 12-Stunden- oder ausgeblendete Uhrzeiten. Reine Datumswerte behalten ihren Tag; Zeitstempel verwenden die Zeitzone der betrachtenden Person. **Ansicht speichern** speichert die Auswahl für diese Ansicht; **Als neue Ansicht speichern** im Menü **⋯** neben der Ansichtsauswahl erstellt eine neue. Formatierung ändert weder Werte noch Filter.

Ein Kanban-Board ohne gespeicherte Gruppierung nutzt die einzige aktive Einfachauswahl-Spalte automatisch. Bei mehreren wählen Sie die Spalte für die Bahnen. Eine gespeicherte Ansicht behält diese Gruppierung. Listenzeilen benennen zusätzliche Felder und zeigen **Unbenannter Datensatz** (Unnamed record) bei leerem Titel. **Trigger** (Triggers) bietet **Workflows öffnen** (Open workflows), wenn noch kein Workflow von der Tabelle startet.

### Kalenderansichten { #calendar-views }

**Kalender** (Calendar) ordnet die Datensätze auf einem Monat, einer Woche oder einem Tag nach
einer Datums- oder Datum-und-Uhrzeit-Spalte an. Beim ersten Mal fragt er, welche
Datumsspalte jeden Datensatz platziert, und speichert eine private Ansicht, die nach
ihr benannt ist. Eine zweite Spalte desselben Typs kann das Ende eines Datensatzes
markieren, der dann mehrere Tage überspannt; eine weitere Spalte kann ihn betiteln,
und eine Einzelauswahl-Spalte kann ihn nach ihrer Option einfärben: Ein neuer
Kalender nimmt die erste solche Spalte der Tabelle, und eine Option ohne eigene Farbe
bekommt eine nach ihrer Stelle in der Spalte. **Heute** (Today) und die Pfeile bewegen den
Kalender, und das Umschalten zwischen Monat, Woche und Tag dort speichert nichts. Im
Monat ist ein Datensatz über mehrere Tage ein Balken über diese Tage, eine Woche
stapelt drei Balken, und **N more** an einem Tag öffnet den Rest. Ein einzelner Tag listet seine Datensätze als Zeilen mit
Uhrzeit und sagt, wenn nichts ansteht.

Ein `date`-Wert benennt einen Tag und erscheint an diesem Tag, wo auch immer der
Betrachter ist. Ein `datetime`-Wert ist ein Zeitpunkt und landet mit seiner Uhrzeit
auf dem eigenen Tag des Betrachters. Datensätze ohne Startdatum werden nicht
gezeichnet; eine Zeile über dem Kalender zählt sie.

Das Ziehen eines Datensatzes auf einen anderen Tag schreibt den neuen Start und das
um dieselbe Zahl von Tagen verschobene Ende über die normale Datensatzänderung mit
der Revision, die der Kalender gelesen hat. Ein zwischenzeitlich von jemand anderem
geänderter Datensatz wird abgelehnt; der Kalender zeigt dann den jetzt gespeicherten
Wert und bietet **Erneut verschieben** (Move it again) oder **Deren Änderung behalten** (Keep their change) an. Ein Klick öffnet den
Datensatz; **+** an einem Tag legt einen Datensatz an, der an diesem Tag beginnt (um
09:00 bei einer Datum-und-Uhrzeit-Spalte). Wer die Tabelle nicht bearbeiten darf,
sieht den Kalender, kann aber weder ziehen noch hinzufügen.

**Ansichtseinstellungen** (View settings) wählt Start-, End-, Titel- und Farbspalte, den Modus, in dem der
Kalender öffnet, und was zusätzlich schreibgeschützt unter den Datensätzen
erscheint: die Kalenderansicht einer anderen Tabelle, **Meine Aufgaben** (My tasks; offene Aufgaben
mit Fälligkeit im Zeitraum auf den eigenen Boards des Betrachters und ihm
zugewiesene Aufgaben auf geteilten Boards) und **Agentenläufe** (Agent runs; anstehende geplante
Läufe von Routinen, die der Betrachter sieht, und Arbeit, die ein Agent an einer
sichtbaren Aufgabe geplant hat). Jede Ebene lässt sich in der Kalenderleiste
ausblenden. Eine Ebene, deren Kalender der Betrachter nicht lesen darf, bleibt in
der Ansicht, erscheint als **Nicht verfügbar** (Not available) und zeichnet nichts. Ein Klick auf einen
Agentenlauf zeigt den Agent, den Zeitpunkt und ungefähr die Dauer der letzten Läufe;
**Jetzt ausführen** (Run now) erscheint für jemanden, der die Routine verwaltet, **Verschieben** (Move) für
Aufgabenarbeit, die der Betrachter bearbeiten darf, und **Aufgabe öffnen** (Open the task) öffnet den
Datensatz der Aufgabe.

`GET /tables/{id}/views/{view_id}/calendar?from=&to=` liest eine Kalenderansicht über
einen Zeitraum von höchstens 62 Tagen. `from` und `to` sind Zeitpunkte mit Zeitzone;
der Zeitraum ist halboffen, und eine `date`-Spalte trifft jeden Tag, den der Zeitraum
berührt. Die Antwort enthält bis zu 500 Datensätze mit `capped`, wenn mehr passen,
die Zahl `undated` und jede Ebene mit `available`, `capped` und ihren Einträgen
(höchstens 300 je Ebene). Eine Ansicht anderer Art, ein Zeitraum ohne Zeitzone, ein
umgekehrter oder ein längerer wird mit `INVALID_QUERY` (422) und dem Feldnamen
abgelehnt.

### Zeitleistenansichten { #timeline-views }

**Zeitleiste** (Timeline) zeichnet jeden Datensatz als Balken von einer Startspalte zu einer
Endspalte desselben Typs, über Wochen, Monate oder Quartale. Beim ersten Mal fragt sie
nach den beiden Spalten und speichert eine private Ansicht, die nach dem Start benannt
ist. Ein Datensatz mit Ende und ohne Start ist eine Raute; ist eine Ja/Nein-Spalte
**Release-Linie** (Release line) gesetzt, zeichnet die Raute eine gestrichelte Linie quer durch die
Ansicht. Ein Datensatz ohne Ende hat keinen Balken: Er steht unter den Zeilen mit
dem Hinweis, sein Ende zu setzen. Eine Linie markiert heute, und **Heute** holt sie
zurück in den Blick.

Zeilen lassen sich nach einer Einzelauswahl- oder Verknüpfungsspalte gruppieren; eine
Gruppe klappt zu und zeigt ihre Anzahl. Jede Zeile zeigt ihren Titel und, falls
gewählt, Verantwortliche und Status. Eine Fortschrittsspalte (eine Zahl von 0 bis 100
oder ein Rollup) dunkelt diesen Anteil des Balkens ab und zeigt den Prozentwert
daneben.

Ein Balken trägt die Farbe seiner Statusoption, dieselbe wie ihr Chip, und ist ohne
Status neutral. Ein Titel, der zu lang für seinen Balken ist, steht hinter
ihm. Die Kopfzeile nennt die Wochen, Monate oder Quartale und darunter die Tage
(Wochenenden schattiert), die Wochen oder die Monate.

Das Ziehen eines Balkens verschiebt beide Daten um ganze Tage, das Ziehen einer Kante
verschiebt dieses eine Datum, und ein fokussierter Balken bewegt sich mit den
Pfeiltasten um eine Einheit der Skala (einen Tag, eine Woche oder 30 Tage), mit Shift
sein Ende. Jedes Ablegen ist die normale Datensatzänderung mit der Revision, die die
Zeitleiste gelesen hat, sodass eine zwischenzeitliche Änderung durch jemand anderen
dieselbe Konfliktmeldung wie im Kalender zeigt. Ein Ende rückt nie vor seinen Start.
Wer die Tabelle nicht bearbeiten darf, sieht die Zeitleiste, kann aber nichts
verschieben.

**Blockiert durch** (Blocked by) ist eine Verknüpfungsspalte zur selben Tabelle. Ein Pfeil läuft vom Ende
jedes Blockierers zu dem Datensatz, den er blockiert; ein Datensatz, der beginnt,
bevor ein Blockierer endet, wird markiert. Das Verschieben eines Balkens verschiebt
nie einen anderen.

`GET /tables/{id}/views/{view_id}/timeline?from=&to=` liest eine Zeitleistenansicht
über höchstens 400 Tage: Balken, deren Spanne den Zeitraum berührt, und Rauten, deren
Ende darin liegt, zusammen bis zu 500 mit `capped`, wenn mehr passen, jeweils mit
dem über seine Verknüpfungen gelesenen Datensatz. Datensätze ohne Ende kommen getrennt
in `unscheduled` zurück, bis zu 100, und `unscheduled_total` zählt sie alle.

Eine **Ansicht** ist ein gespeicherter Filter, eine Sortierung und eine Gruppierung
über die Datensätze einer Tabelle - was die Tabellen-/Kanban-/Listen-/Kalender-/Zeitleistenansichten der
Konsole speichern, damit niemand bei jedem Besuch dasselbe Board neu aufbaut. Sie
ist eine Unterressource der Tabelle, keine eigene teilbare Ressource: Eine Ansicht
hat keinen eigenen Besitzer und keine eigenen Grants ihrer Art, und `shared`
bedeutet nur "sichtbar für jeden, der bereits `tables:view` auf der übergeordneten
Tabelle hält" - sie erweitert den Zugriff nie über das hinaus, was die Tabelle
selbst erlaubt.

In der Konsole heißt der Bildschirm ohne gewählte Ansicht **Alle Datensätze** (All records), und **+**
daneben speichert, was er zeigt, als neue Ansicht. Ein Kanban-Board ohne gespeicherte Gruppierung nutzt die einzige aktive Einfachauswahl-Spalte automatisch. Bei mehreren wählen Sie die Spalte für die Bahnen. Eine gespeicherte Ansicht behält diese Gruppierung. Eine Karte zeigt unter ihrem Titel bis zu
vier Spalten des Bildschirms und lässt leere weg. Eine Tabelle ohne Einfachauswahl-Spalte bietet
stattdessen **Spalte hinzufügen** (Add a column) an.

Der Eigentümer einer Ansicht schaltet sie mit der Schaltfläche neben **Umbenennen**
zwischen **Privat** (Private) und **Geteilt** (Shared) um. Wer die Ansicht eines anderen Mitglieds
verwaltet, etwa ein Admin, bekommt diesen Schalter nicht: Ob jemandes eigene Filter
geteilt werden, entscheidet diese Person selbst.

Auf dem Telefon enthält das Menü **Ansichten** (Views) einer gespeicherten Ansicht das Speichern einer weiteren Ansicht, Umbenennen, Teilen und Löschen mit denselben Berechtigungen wie die Desktop-Steuerelemente.

`GET/POST /tables/{id}/views` und `GET/PATCH/DELETE /tables/{id}/views/{view_id}`
listen, erstellen, lesen, aktualisieren und löschen sie. Die Liste ist mit `skip`
und `limit` (höchstens 100) seitenweise: zuerst die eigenen Ansichten des Aufrufers,
dann die geteilten, jeweils nach Name; `total` zählt alle. `config` ist `{filters,
search, sort, visible_columns, group_by, display, calendar, timeline, kanban}` - eine `RecordQuery` plus Darstellungsfelder, die
nur die Darstellung der Konsole braucht: `visible_columns` (`null` bedeutet jede
lebende Spalte) und `group_by` (eine lebende `single_select`-Spalte, für die
Spalten eines Kanban-Boards).

`kanban` ist in einer Kanban-Ansicht optional: `swimlane_by` (eine lebende
`single_select`-, `user`- oder `agent`-Spalte außer `group_by`) teilt das Board in
Zeilen, `column_limits` ordnet der Options-ID einer Spalte die Höchstzahl ihrer
Karten zu, von 1 bis 999, und `card_sum_field` (eine lebende `number`-, `integer`-
oder `rating`-Spalte) wird pro Spalte und Zeile summiert. Eine unpassende Spalte
wird beim Speichern abgelehnt; eine seither archivierte oder umgetypte Spalte oder
ein Limit für eine nicht mehr vorhandene Spalte entfällt beim Lesen der Ansicht.

`kanban.sprint` lässt ein Board in Sprints laufen: `link_field` (eine lebende
`link`-Spalte dieser Tabelle, zur Tabelle mit den Sprints), `start_field` und
`end_field` (lebende `date`-Spalten jener Tabelle, beim Speichern der Ansicht als
Aufrufer gegen sie geprüft), `done_lanes` (eine bis zwanzig `group_by`-Optionen,
deren Datensätze als erledigt zählen) und optional `assignee_field` (eine lebende
`user`-Spalte). Die Punkte sind `card_sum_field`; ohne sie zählt jeder Datensatz
als eins. Beim Lesen entfällt der Block, sobald seine Verweisspalte oder jede
Erledigt-Spalte fehlt.

`GET /tables/{id}/views/{view_id}/sprint?on=&time_zone=` liest den am Tag `on`
laufenden Sprint, bei Überschneidung den zuletzt begonnenen, mit dem Tag des
Sprints, erledigten und allen Punkten, dem Anteil jeder Person, den offenen
Datensätzen mit ihren Revisionen und einem Burndown mit einem Punkt pro Tag bis
`on`, wobei jeder Tag um Mitternacht in `time_zone` endet. Der Burndown stammt aus
dem Statusverlauf der Datensätze, mit Umfang und Punkten des Sprints, wie sie jetzt
sind. `sprint` ist `null`, wenn keiner läuft; `next_sprint` ist der erste, der
danach beginnt. Gelesen werden bis zu 500 Datensätze.

`POST /tables/{id}/views/{view_id}/sprint/complete` mit `sprint_id`, `move_to` (ein
Sprint oder `null` für das Backlog) und `records` (je `record_id` und
`expected_revision`) erfordert `tables:edit`. Jeder Datensatz wird einzeln
geschrieben: einer, der seither geändert wurde, bleibt, kommt in `failed` mit
`revision_conflict` (oder `not_in_sprint`, `not_found`, `refused`) zurück, und die
übrigen werden trotzdem verschoben.

`calendar` ist Pflicht für eine Kalenderansicht: `date_field` (eine lebende `date`- oder `datetime`-Spalte), optional `end_field`
desselben Typs, `title_field` und `color_by` (eine `single_select`-Spalte), `mode`
(`month`, `week` oder `day`) und bis zu acht `layers` (`{"kind": "view", "view_id": ...}`,
`{"kind": "my_tasks"}`, `{"kind": "agent_runs"}`).

`timeline` ist Pflicht für eine Zeitleistenansicht: `start_field` (eine lebende
`date`- oder `datetime`-Spalte) und `end_field` desselben Typs; optional
`title_field`, `group_by` (eine `single_select`- oder `link`-Spalte), `status_field`
(eine `single_select`-Spalte), `owner_field` (eine Personen- oder Agentenspalte),
`progress_field` (eine `number`-, `integer`- oder `rollup`-Spalte), `dependency_field`
(eine `link`-Spalte zur selben Tabelle), `line_field` (eine `boolean`-Spalte); und
`scale` (`week`, `month` oder `quarter`).

Das Objekt `display` enthält `column_order`, `hidden_system_columns`, `wrap_text`, `date_format` und `time_format`. Ältere Ansichten behalten kompakte Zeilen und sprachabhängige Formate. Ein ausdrückliches `visible_columns: []` blendet alle benutzerdefinierten Spalten aus.

| Feld | Bedeutung |
|---|---|
| `kind` | `table`, `kanban`, `list`, `calendar` oder `timeline` - eine Ansicht wird *für* eine Art gespeichert |
| `visibility` | `private` (nur ihr Besitzer) oder `shared` (jeder, der die Tabelle sehen kann) |
| `can_manage` | Ob dieser Aufrufer sie umbenennen oder umkonfigurieren darf; teilen darf nur ihr Besitzer |
| `can_delete` | Ob dieser Aufrufer sie löschen darf |

Auflisten, Lesen und Löschen lösen sich gegen die Tabelle auf (`tables:view`); eine
Ansicht zu erstellen oder zu ändern braucht `tables:edit` auf der Tabelle, sodass ein
Besitzer, dem das Bearbeitungsrecht entzogen wurde, seine Ansichten noch löschen,
aber nicht mehr umbauen oder teilen kann.

Eine Ansicht zu ändern oder zu löschen ist
enger: nur ihr Besitzer, oder ein Aufrufer, dessen
[Scope](permissions.md) für `tables:edit` `ALL` ist - nicht "jeder, der die Tabelle
bearbeiten darf" - sodass ein geteilter Bearbeiter nicht stillschweigend den
gespeicherten Filter eines anderen Mitglieds umbiegen kann. Die Ablehnung
funktioniert wie bei jedem anderen Schreibzugriff auf eine einzelne Ressource
hier: `NOT_FOUND` (404), nie ein 403, der einem abgelehnten Aufrufer verraten
würde, dass die Ansicht existiert. `can_manage` und `can_delete` sagen, welches von
beidem dieser Aufrufer darf.

Die private Ansicht eines anderen Mitglieds ist noch enger: Selbst ein Aufrufer
mit Scope `ALL` darf sie nur löschen, nie ändern oder zurücklesen, daher
beantwortet ein `PATCH` sie mit `NOT_FOUND` wie eine Ansicht, die es nicht gibt.
Und nur der Besitzer einer Ansicht ändert ihre `visibility`: Jeder andere, der
einen anderen Wert schickt, wird mit `AUTHORIZATION_ERROR` (403) abgelehnt, da
er die Ansicht ohnehin schon vor sich hat.

Das Archivieren einer Spalte wird mit `SCHEMA_DEPENDENCY` abgelehnt und nennt die
Ansicht, wenn eine Ansicht, die der Aufrufer sowohl sehen als auch ändern kann, sie
noch zum Filtern, Sortieren oder Gruppieren nutzt: eine seiner eigenen oder - für
einen Aufrufer, dessen Scope für `tables:edit` `ALL` ist - eine geteilte. Jede andere
Ansicht blockiert das Archivieren nicht und wird nicht genannt, weil der Aufrufer sie
nicht aus dem Weg räumen könnte; das gilt für jede private Ansicht eines anderen
Mitglieds, die selbst einem Aufrufer mit Scope `ALL` nicht offengelegt wird. Eine
Spalte nur in `visible_columns` anzuzeigen blockiert ebenfalls nicht.

Was eine Ansicht noch von einer Spalte nennt, die nicht mehr lebt, wird beim Lesen
der Ansicht weggelassen: ein Filter darauf entfällt, eine Sortierung danach fällt auf
`created_at` zurück, eine Gruppierung danach wird geleert, und sie verlässt
`visible_columns` - eine Ansicht, die keine ihrer gewählten Spalten mehr zeigt, zeigt
alle lebenden. Ein Kalender, dessen Startspalte fehlt, hat keinen Kalender, bis
wieder eine gewählt wird; eine fehlende End-, Titel- oder Farbspalte wird ignoriert.
Eine Zeitleiste ohne ihre Start- oder Endspalte fragt erneut danach; jede andere
fehlende Spalte wird ignoriert.
Die gespeicherte Konfiguration wird nicht umgeschrieben.

### Seiten und Ansichten { #views-for-pages }

Ein veröffentlichtes [Artefakt](artifacts.md#live-data) liest nicht über eine
Ansicht. Seine Bindings sind **Seitenabfragen**: eine Tabelle, Filter, eine
Sortierung, ein Limit und die Felder, die die Seite liest, die die Plattform beim
Veröffentlichen auf der Version der Seite speichert. Ein Binding kann von einer
gespeicherten Ansicht ausgehen - ein Agent findet eine mit `list_views`, das für
die Tabellen, die er lesen darf, die ID jeder Ansicht, ihre Spalten und ob sie
geteilt ist liefert -, aber die Filter und die Sortierung der Ansicht werden dann
in die Seite **kopiert**.

Die Ansicht danach zu bearbeiten, zu teilen, umzubenennen
oder zu löschen, ändert nichts an der Seite, und `visible_columns` und `group_by`
einer Ansicht werden ignoriert: Die `fields` des Bindings bestimmen die Spalten.

Eine Ansicht mit Freitextsuche lässt sich nicht binden, weil eine Suche jede
aktive Textspalte trifft und mit jeder hinzugefügten Spalte breiter würde; das
Veröffentlichen wird abgelehnt und nennt die Ansicht. Ebenso eine Ansicht, deren
Filter eine nicht mehr vorhandene Spalte nennt.

Wer die Datensätze der Seite lesen darf, entscheidet nicht die Ansicht. Sie werden
mit dem Zugriff des Besitzers der Seite gelesen, sobald der Besitzer eingewilligt
hat, und der Zugriff auf eine Tabelle gilt ganz oder gar nicht: `read` gibt jede
Zeile und jede aktive Spalte. Eine Seitenabfrage ist der Weg, auf dem die Zeilen
einer Tabelle Personen erreichen, die sie nicht öffnen könnten, und der Besitzer
wird zuvor gefragt. Siehe
[Artefakte](artifacts.md#consent-the-owner-decides-who-reads-the-data).

Eine Seitenabfrage hält die `revision` jeder Spalte fest, die sie erreicht: ihre
Felder, ihre Filter- und Sortierspalten, die Eingaben einer Formel, den Link und das
Ziel eines Lookups oder Rollups und die Spalte, nach der jede verknüpfte Tabelle
ihre Datensätze beschriftet. Ein Binding wird `unavailable` (`source_changed`),
wenn eine davon sich weiterentwickelt hat oder archiviert wurde oder wenn eine
Tabelle, die es erreicht, archiviert wurde; die anderen Bindings arbeiten weiter.
Nichts hindert dafür eine Tabellenänderung: Eine Seite ist keine Abhängigkeit, die
ein Archivieren blockiert. `share_view` gibt es nicht mehr; es gibt keine private
Ansicht, die für eine Seite zu teilen wäre.

## Trigger { #triggers }

**Ansichtseinstellungen** eines gespeicherten Boards legen seine **Zeilen**,
seine **Summe** und die Höchstzahl der Karten pro Spalte fest. Mit Zeilen nimmt
jede Spalte jeder Zeile eine abgelegte Karte an, und ein Wechsel der Zeile schreibt
beide Spalten in einer Aktualisierung gegen die Revision des Datensatzes, mit
demselben Konflikthinweis wie ein Wechsel der Spalte. Ein Board mit Zeilen liest
bis zu 500 Datensätze auf einmal, sodass Zähler und Summen das ganze Board abdecken;
eine Spalte über ihrem Limit wird markiert, ohne das Verschieben zu verhindern. Eine
Karte zeigt einen zugewiesenen Agenten, der für Sie arbeitet oder auf Sie wartet,
mit seinem Schritt.

Ein Board in Sprints zeigt über seinen Spalten den laufenden Sprint mit Tag,
erledigten Punkten, Burndown und dem Anteil jeder Person und listet nur dessen
Datensätze; läuft keiner, nennt es den Beginn des nächsten und listet alle
Datensätze. **Sprint abschließen** verschiebt Unerledigtes in den nächsten Sprint
oder ins Backlog und nennt, wie viele Datensätze jemand geändert hat, seit Sie das
Board geöffnet haben; diese bleiben, wo sie sind. **Ansichtseinstellungen** wählen
die Sprint-Spalte, die Datumsspalten der Sprints, die Erledigt-Spalten und die
Personenspalte; ein Board hat keine Sprints, bis die ersten drei gewählt sind.

Kanban-Spalten laden jeweils 25 Karten. **Weitere laden** behält vorhandene Karten; nach einem Seitenfehler ist ein erneuter Versuch möglich. Eine geänderte Gruppierung kann in der aktiven Ansicht gespeichert werden. Werden Spaltentypen durch ein anderes Mitglied geändert, entfernt das Lesen einer privaten Ansicht inkompatible Filter, Sortierung und Gruppierung aus der Antwort, ohne die gespeicherte Ansicht ihres Eigentümers zu überschreiben. Eine Seitenabfrage, die einen Filter verliert, erfordert erneute Zustimmung.

Tabellenereignisse verwenden beim Einfügen nach der Änderungssperre die Echtzeituhr, passend zur Trigger-Aktivierung. Eine vor der Aktivierung begonnene Transaktion kann daher ein späteres berechtigtes Ereignis erzeugen. Die Migration `0229_table_event_wall_clock.py` ändert künftige Zeitstempel; sie spielt zuvor übersprungene Ereignisse nicht erneut ab, um doppelte Auswirkungen zu vermeiden.


Ein [Workflow](workflows.md#when-a-table-record-is-added), dessen Trigger-Knoten
**Tabellendatensatz** (Table record) ist, läuft nach der Veröffentlichung für das, was mit den Datensätzen
seiner Tabelle geschieht - hinzufügen, ändern oder löschen, je nachdem, was `events`
nennt; standardmäßig nur hinzufügen -, egal auf welchem Weg: in der Konsole, über die
API, durch das Tabellen-Tool eines Agents oder den Tabellenschritt eines anderen
Workflows. Ein Upsert, der einen Datensatz anlegt, ist ein Hinzufügen, einer, der ihn
aktualisiert, eine Änderung. Das Veröffentlichen braucht Lesezugriff auf die Tabelle und
das Recht, den Workflow auszuführen, denn er läuft als das Mitglied, das ihn
veröffentlicht hat. Dessen Zugriff wird bei jedem Ereignis erneut geprüft.

Der Trigger führt die Version aus, die ihn eingeschaltet hat, und die nächste
Veröffentlichung verschiebt ihn auf die neue Version. Seine Filter nutzen die
Operatoren aus [Auflisten und Filtern](#listing-and-filtering) und werden am Datensatz
geprüft, wie er hinzugefügt oder geändert wurde, oder wie er vor dem Löschen war. Eine
Änderung startet ihn nur, wenn sich eine der für die Tabelle gewählten Spalten
geändert hat, sofern Spalten gewählt sind.

Er gibt dem Run den Datensatz: `record_id`, `event`, `values` nach Spalten-ID,
dieselben Werte als `fields` nach Beschriftung und `author_id`, bei einer Änderung
oder Löschung auch `before` und die `changed` Spalten nach Beschriftung. **Trigger**
auf der Seite der Tabelle listet die Workflows, pausiert und setzt jeden fort und
öffnet seinen Verlauf.

Ihn dort zu pausieren braucht `tables:edit` auf der Tabelle. Ihn fortzusetzen
startet den Workflow wieder als die Person, die ihn veröffentlicht hat, und braucht
deshalb auch `workflows:edit` und `workflows:run` auf diesem Workflow, wie der
eigene Schalter **Aktiv** (Active) des Workflows; ein Mitglied, das die Tabelle bearbeiten
darf, den Workflow aber nicht, erfährt, dass der Workflow nicht gefunden wurde.

Ein Trigger startet nur für Datensätze, die hinzukommen, während er eingeschaltet ist.
Das Einschalten - eine Veröffentlichung oder das Fortsetzen - nimmt die Schema-Sperre der Tabelle, auf die jeder
Schreibzugriff wartet, sodass kein vorher committeter Datensatz ihn je startet und nichts
nachgeholt wird, was hinzukam, während er aus war. Der Job `workflow-table-triggers`, der alle zehn Sekunden läuft, liest das
Outbox-Ereignis jedes neuen Datensatzes, sodass ein Trigger nach etwa zehn Sekunden startet. Er entscheidet
einmal pro Trigger und hält die Entscheidung fest; ein zweiter Durchlauf oder ein zweiter
Worker findet sie und startet nichts.

**Verlauf** listet jede Entscheidung, die neueste zuerst, ohne die Werte des Datensatzes:

| Angezeigt als | Warum |
|---|---|
| Lauf gestartet | Jeder Filter galt; der Run ist verlinkt |
| Übersprungen | Der Datensatz passte nicht oder kam hinzu, bevor der Trigger eingeschaltet war |
| Blockiert | Er hätte sich erneut gestartet, die Kette ging mehr als fünf Trigger tief oder über 50 Runs, oder die Zulassungsquote lehnte den Run ab |
| Konnte nicht starten | Das Mitglied, als das er läuft, darf die Tabelle nicht mehr lesen oder den Workflow nicht mehr ausführen, oder das Anlegen des Datensatzes war nicht lesbar |

Ein Workflow, der in eine Tabelle schreibt, kann deren Trigger starten, und so weiter
über weitere Tabellen. Jeder Run trägt die Kette, zu der er gehört, und ein Trigger, den
die Kette schon durchlaufen hat, wird blockiert statt erneut gestartet - so laufen zwei
Workflows, die Datensätze in die Tabellen des jeweils anderen schreiben, nicht im Kreis.
Eine Spalte, auf die ein Trigger filtert, kann nicht archiviert werden, bis der Trigger
seines Workflows nicht mehr auf sie filtert und veröffentlicht ist, auch wenn er pausiert
ist, und eine Tabelle, mit der ein veröffentlichter Workflow startet, kann nicht archiviert
werden, bis dieser Workflow anders startet.

## Was gemeinsam committet { #what-commits-together }

Ein Schreibzugriff auf einen Datensatz, seine Historienzeile, seine
Idempotenz-Quittung und bei einem Create eine Outbox-Zeile `table.record.created`
werden in einer Transaktion geschrieben und gemeinsam committet oder zurückgerollt. Ein
Fehler in irgendeinem Schritt hinterlässt keines davon. Änderungen an Tabelle und
Schema werden im [Audit-Log](governance.md) festgehalten; Änderungen an Datensätzen in
der Historie pro Datensatz, die die von jeder Änderung berührten Zellen aufbewahrt.

Zwei dieser Speicher halten Kopien dessen, was geschrieben wurde. Ein Receipt enthält den
ganzen Datensatz, wie ihn der Schreibzugriff zurückgab, und die Historie enthält, was sich
geändert hat. Ein Löschen des Datensatzes entfernt also die aktuelle Zeile und lässt beide
zurück, bis ihre Aufbewahrung sie entfernt. Outbox-Zeilen enthalten ids. Behandeln Sie alle
drei als personenbezogene Daten, wenn es die Zellen sind; siehe
[Datenschutz](data-protection.md#the-database) und
[Limits und Aufbewahrung](#limits-and-retention).

Die Outbox-Zeile ist die Übergabe an alles, was auf einen neuen Datensatz reagiert:
heute die [Trigger](#triggers). Ihr Heartbeat holt sich nicht zugestellte Zeilen in einer
eigenen Session, prüft jede gegen die Trigger der Tabelle und markiert sie in derselben
Transaktion als versendet. Eine nicht zugestellte Zeile wird nur durch ihr eigenes, viel
längeres Aufbewahrungsfenster entfernt (unten) - eine Dead-Letter-Frist für einen Worker,
der so lange ausgefallen ist, keine Behauptung, das Ereignis sei je abgeholt worden.

## Limits und Aufbewahrung { #limits-and-retention }

Ein Tenant kann die gemeinsame Datenbank nur so weit wachsen lassen, wie das Deployment es
zulässt. Jedes Limit ist eine Einstellung des Deployments, gilt **je Organisation**, sodass
die Nutzung eines Tenants nie auf einen anderen angerechnet wird, und wird mit
`QUOTA_EXCEEDED` (402) abgelehnt, wenn ein Schreibzugriff es überschreiten würde.

| Einstellung | Standard | Begrenzt |
|---|---|---|
| `TABLES_MAX_PER_ORGANIZATION` | 200 | Tabellen einer Organisation. Archivierte zählen mit, weil eine Tabelle nie gelöscht wird |
| `TABLES_MAX_RECORDS_PER_TABLE` | 100.000 | Datensätze in einer Tabelle. Ein Update eines Datensatzes in einer vollen Tabelle ist erlaubt |
| `TABLES_MAX_IMPORT_BYTES` | 100 MiB | Eine im Hintergrund importierte CSV-Datei |
| `TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` | 10 GiB | Dateien, die die Hintergrundimporte einer Organisation gleichzeitig halten |
| `TABLES_MAX_RECORD_BYTES` | 1.000.000 | Die serialisierten Werte eines Datensatzes in Bytes |
| `TABLES_MAX_STORAGE_BYTES_PER_ORGANIZATION` | 1,073,741,824 | Gespeicherte PostgreSQL-JSONB-Nutzdaten je Organisation über Datensätze (ihre Werte und was eine Agentenfüllung zu jeder Zelle festhielt), Historie, Quittungen, Outbox und Datensatzkommentare; Tabellen- und Index-Overhead zählt separat |

Die Gesamtgrenze wird im Savepoint der Änderung unter einer Organisationssperre vor dem Commit geprüft. Eine Überschreitung rollt den Datensatz und alle Kopien zurück, auch eine Importzeile; übrige Zeilen werden als abgelehnt gemeldet. Quittungswiederholungen, unveränderte Schreibvorgänge, Lesen und Löschen bleiben nach einer Absenkung möglich. Die Aufbewahrungsbereinigung gibt entfernte Bytes frei.

Die Ablehnung nennt das Limit und seine Obergrenze in `details` (`{"quota": "records",
"limit": 100000}`), nie den Inhalt, und schreibt einen Eintrag `table.quota_refused` in das
[Audit-Log](governance.md) mit denselben zwei Feldern. Die abgelehnte Anfrage schreibt
nichts. Schreibzugriffe sind außerdem auf `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` (300) je
Mitglied und Organisation begrenzt, in der Konsole ebenso wie über die API; ein Mitglied
darüber erhält ein 429 mit `Retry-After`. Siehe [Konfiguration](configuration.md#rate-limiting).

**Was die Historie aufbewahrt.** Ein Create hält den ganzen Datensatz in `after`, ein Delete
den ganzen Datensatz in `before`; das Datensatzlimit begrenzt beides. Ein Datensatz, der
älter als das Limit ist oder geschrieben wurde, bevor `TABLES_MAX_RECORD_BYTES` gesenkt
wurde, kann immer noch darüber liegen - sein Delete hält `before` dann als
`{"omitted": {"bytes": <seine Größe>, "limit": <das Limit>}}` statt der Werte, und gelingt
trotzdem. Ein Update hält nur die Zellen, die sich geändert haben: `before` enthält ihre
früheren Werte und `after` die neuen, und eine Spalte, die auf einer Seite fehlt, war dort
leer. Das Bearbeiten einer Zelle eines großen Datensatzes kostet daher eine Zelle, wie oft
es auch wiederholt wird.

**Aufbewahrung.** Der tägliche [Aufbewahrungs-Sweep](governance.md#retention) entfernt auch
Tabellendaten, hart und in Batches, für jede Organisation:

| Was | Entfernt, wenn | Einstellung |
|---|---|---|
| Receipts | Älter als 24 Stunden | `TABLES_RECEIPT_TTL_HOURS` |
| Outbox-Zeilen | Vor mehr als 3 Tagen zugestellt | `TABLES_OUTBOX_RETENTION_DAYS` |
| Nicht zugestellte Outbox-Zeilen | Nie zugestellt und 30 Tage alt: Der Trigger-Heartbeat lief so lange nicht, und für diese Datensätze startet kein Trigger mehr | `TABLES_OUTBOX_UNDISPATCHED_RETENTION_DAYS` |
| Historie | Älter als 365 Tage, für einen gelöschten Datensatz ebenso wie für einen lebenden | `TABLES_HISTORY_RETENTION_DAYS` |

Der Sweep schreibt einen Audit-Eintrag je Organisation, der die Klasse (`table_receipts`,
`table_outbox`, `table_history`) und die Anzahl nennt. Es sind Einstellungen des Deployments,
keine je Organisation. Die Datensätze selbst und die Tabellen entfernt er nie.

`RATE_LIMIT_TABLE_WRITES_PER_MINUTE` ist ein Kontingent je *Mitglied*, daher skaliert das
Budget eines Durchlaufs für jede der drei Klassen sowohl damit als auch mit der Anzahl der
aktiven Mitglieder der Organisation, mit Spielraum, damit ein bestehender Rückstand schrumpft
statt nur gehalten zu werden - jedes Mitglied, das gleichzeitig ununterbrochen schreibt, läuft
dem Sweep nie davon, bis zu einer großzügigen Grenze, für wie viele Mitglieder sich der
Durchlauf einer Organisation bemisst. Die Zahlen stehen in der
[Konfiguration](configuration.md#virtual-tables-limits-and-retention). Ein Rückstand darüber
hinaus wird wie bei jeder anderen Klasse über mehrere Durchläufe abgearbeitet.

## Wer was darf { #who-can-do-what }

| Permission | Wer sie hält |
|---|---|
| `tables:view` | Owner, Admin, Builder und Operator sehen alle Tabellen; ein Member oder Viewer sieht die eigenen, die organisationsweit sichtbaren und die geteilten |
| `tables:edit` | Owner und Admin bearbeiten alle; ein Builder bearbeitet die eigenen und geteilten; ein Member die eigenen |
| `tables:create` | Owner, Admin, Builder, Member |

`tables:view` und `tables:edit` sind Ressourcen-Permissions, daher erweitert ein
[Grant](permissions.md) auf eine Tabelle eine Rolle nur für diese Tabelle: Ein Viewer
mit `edit` auf einer Tabelle bearbeitet diese Tabelle und sonst nichts. Das Teilen
nutzt dieselben `/tables/{id}/sharing`-Routen wie die anderen geteilten Ressourcen.
Datensätze erben den Zugriff ihrer Tabelle, und das Schema erzwingt es: Eine Zeile in
Records, History oder Outbox verweist auch über die Organisation auf ihre Tabelle und kann
keine Tabelle eines anderen Tenants nennen.

Die Tabelle einer anderen Organisation und eine, die der Aufrufer nicht erreichen darf,
sind beide ein 404. Ein Kontext ohne angemeldetes Subjekt erreicht nichts.

Ob ein bestimmter Aufrufer eine bestimmte Tabelle bearbeiten darf, steht auch
direkt auf dem Wire: `TableSummary.can_edit` und `TableRead.can_edit` werden
serverseitig aufgelöst (Rollen-Scope oder ein expliziter Grant) und bei jedem
Lesen mitgeschickt, genau wie `Agent.can_run` - sodass eine Katalogzeile oder eine
Detailseite nie raten muss, ob ihre Bearbeitungskontrollen abgelehnt würden. Das
eigene `can_manage` und `can_delete` einer gespeicherten Ansicht sind dieselbe Idee,
eine Ebene tiefer (siehe [Gespeicherte Ansichten](#saved-views)).

## Fehler { #errors }

Jede Ablehnung antwortet mit `{"error": {"code", "message", "details"}}`, und der
`code` ist das, wonach ein Client verzweigt.

| Code | Status | Bedeutung |
|---|---|---|
| `REVISION_CONFLICT` | 409 | Der Datensatz hat sich seit dem Lesen geändert |
| `REVISION_REQUIRED` | 428 | Ein Upsert eines bestehenden Datensatzes braucht `expected_revision` |
| `SCHEMA_VERSION_CONFLICT` | 409 | Das Schema hat sich seit dem Lesen geändert |
| `SCHEMA_DEPENDENCY` | 409 | Etwas hängt von dem ab, was die Änderung entfernt |
| `TABLE_ARCHIVED` | 409 | Die Tabelle lehnt Schreibzugriffe ab |
| `BAD_REQUEST` | 400 | Eine Wiederherstellung nannte eine Tabelle, die nicht archiviert ist |
| `ALREADY_EXISTS` | 409 | Der Tabellenname, ein Ansichtsname oder die external id ist vergeben |
| `INVALID_RECORD` | 422 | Ein Wert passt nicht zu seiner Spalte; `details.fields` nennt jeden |
| `ARCHIVED_COLUMN` | 422 | Ein Wert nennt eine archivierte Spalte |
| `INVALID_QUERY` | 422 | Ein Filter oder eine Sortierung, die die Tabelle nicht beantworten kann |
| `INVALID_SCHEMA` | 422 | Eine widersprüchliche Schemaänderung |
| `IDEMPOTENCY_KEY_REUSED` | 422 | Der Schlüssel wurde für eine andere Anfrage verwendet |
| `IDEMPOTENCY_RESULT_PURGED` | 409 | Ein älteres Batch-Ergebnis wurde beim Upgrade gelöscht; sein Schlüssel verhindert bis zum Ablauf einen erneuten Schreibzugriff |
| `QUOTA_EXCEEDED` | 402 | Der Schreibzugriff würde ein Speicherlimit überschreiten; `details` nennt das Limit (`tables`, `records`, `record_bytes`, `storage_bytes`) und seine Obergrenze |
| `RATE_LIMIT_EXCEEDED` | 429 | Zu viele Tabellenschreibzugriffe in der letzten Minute; siehe `Retry-After` |
| `VALIDATION_ERROR` | 422 | Die Anfrage selbst ist fehlerhaft: ein falscher Typ, ein unbekanntes Feld, eine Grenze oder NUL, ein Zeilenumbruch oder ein einzelnes Surrogat in einer id, einem Schlüssel oder Namen. Die Route lehnt sie ab, bevor der Service läuft |
| `AUTHORIZATION_ERROR` | 403 | Dem Aufrufer fehlt die Permission, die eine Collection-Route verlangt (`tables:view`, `tables:create`) |
| `CONCURRENT_CHANGE` | 409 | Ein Upsert hat ein Rennen mit dem Löschen desselben Datensatzes verloren. Wiederholen Sie ihn |
| `NOT_FOUND` | 404 | Keine solche Tabelle oder kein solcher Datensatz, oder nicht erreichbar für den Aufrufer |

## Den Service aus Python aufrufen { #calling-the-service-from-python }

```python
service = VirtualTableService(db)
table = await service.create_table(
    ctx,
    TableCreate(
        name="Orders",
        columns=[
            ColumnInput(label="Customer", type="text"),
        ],
    ),
)
customer = str(table.columns[0].id)

written = await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme"}),
    operation_key="import-2026-09-21-row-17",
)

# Send the revision back to change it; a stale one raises RevisionConflictError.
await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme Ltd"}, expected_revision=written.record.revision),
)
```

Die Organisation kommt immer aus `ctx`, nie aus einem Argument. Der Service committet
nie: Das tut die Session der Anfrage, und ein Worker besitzt seinen eigenen
Session-Scope.

## Einen Spaltentyp hinzufügen { #adding-a-column-type }

Ein Spaltentyp ist ein Eintrag in `COLUMN_TYPES` in
`backend/app/services/virtual_tables/types.py`, mit seinem Namen in `ColumnTypeName` in
`backend/app/schemas/virtual_table.py`. Der Eintrag legt fest, wie die Zelle zum
Vergleichen und Sortieren aus dem Datensatz gelesen wird (ein `SqlKind`), welche
Filteroperatoren sie nimmt, ob sie sortierbar ist, und welchen Validator jeder
Schreibzugriff und jeder Filteroperand durchläuft. Der Validator gibt den Wert so
zurück, wie er gespeichert wird, oder wirft `CellProblem` mit einer Meldung für den, der
ihn geschrieben hat. Jede Oberfläche ruft denselben Service, also nehmen Konsole, API,
Agents und Workflows den neuen Typ sofort an, und ein [Trigger](#triggers) filtert mit
denselben Regeln darauf.

Die Konsole braucht den Typ in `ColumnTypeName` in `frontend/src/types/tables.ts`,
einen Editor in `record-cell-editor.tsx`, eine Auswahl in den Dialogen für Schema und
neue Tabelle und seine Beschriftung in den drei Meldungskatalogen. Tests gehören für den
Validator in `backend/tests/test_virtual_table_types.py` und in einen
Integrationstest, der einen Datensatz des neuen Typs schreibt, filtert und sortiert.

Beim Erstellen einer leeren Tabelle benötigen Pflichtspalten keine Vorgaben: Jeder neue Datensatz muss ihre Werte liefern. Neue Pflichtspalten in einem bestehenden Schema benötigen weiterhin einen Standardwert zum Schutz vorhandener Datensätze.

## Dauerhafte Aufgaben {#durable-tasks}

Ein **Agent** kann ebenfalls eine gemeinsame Aufgabentabelle besitzen. Der Zugriff folgt den aktuellen Agent-Berechtigungen; das Bearbeiten von Aufgaben erfordert zusätzlich Tabellenbearbeitung und die Berechtigung, den Agent auszuführen. Eigentümer oder Bearbeiter des Agents können die Tabelle verwalten. Die Zuweisung eines Agents gibt eine private Aufgabe nicht frei. AgenticOS MCP verwendet mit `create_task` und `ensure_task_board` die vorhandene Bereichstabelle oder erstellt sie bei der ersten Nutzung. Persönliche Aufgaben gehören in den privaten Bereich, Projektergebnisse zum Projekt und eine ausdrücklich gewünschte Agent-Warteschlange zum Agent. Bei unklarem Bereich nachfragen; persönliche Inhalte niemals stillschweigend teilen.

Sie können Projektaufgaben aus privaten Unterhaltungen außerhalb des Projekts erstellen. Lassen Sie die Arbeitsunterhaltung offen: Die Aufgabe öffnet ihre eigene Unterhaltung im Projekt, ohne Ihr privates Transkript zu verknüpfen. Eine ausdrücklich verknüpfte Unterhaltung aus einem anderen Projekt wird abgelehnt.

Aufgaben werden in **Tabellen** (Tables, `/tables`) verwaltet. **Hintergrundarbeit** (`/work`) zeigt laufende Hintergrundchats und ihren Verlauf. Eine Aufgabe ist ein Virtual-Table-Datensatz mit Arbeitschat und einem Inbox-Fall, wenn Aufmerksamkeit nötig ist. Tabelle, Kanban und Aufgaben-API verwenden dieselbe Revision, ohne eine zweite synchronisierte TODO-Liste.

Eine Aufgabentabelle entsteht bei der ersten Nutzung für eine **Person**, ein **Projekt**, eine **Gruppe** oder eine **Organisation** und wird wiederverwendet. Projects und Groups bieten **Aufgaben**; Tables öffnet die private Tabelle. Installation und neue Mitgliedschaften erzeugen keine leeren Tabellen. Die erste Erstellung erfordert `tables:create`. Aktuelle Projektberechtigungen und Gruppenmitgliedschaften gelten auch für Tabellen-API, Verknüpfungen und gespeicherte Ansichten. Private Aufgaben bleiben selbst vor einem anderen Organisationseigentümer verborgen. Eigene bestehende Aufgabentabellen und Projektverfolgungs-Presets werden nicht automatisch umgewandelt.

Der Tab **Aufgaben** eines Projekts zeigt seine Tabelle nur als Kanban. **Neue Aufgabe** steht im Kopf des Projekts an der Stelle von **Neuer Chat**, und **Trigger** sowie die Aktionen der Tabelle selbst sind Einträge im Menü **…** neben der gespeicherten Ansicht.

Eine Aufgabe hat Titel, Rich-Text-Notizen, Status, getrennte Verknüpfungen für **Person** und **Agent**, **Nächster Schritt**, **Startzeit** und **Frist**. Die Frist startet keine Arbeit. Ein Personen-Start plant eine Inbox-Erinnerung ohne Modellaufruf. Ein Agenten-Start plant genau eine Ausführung einer festgelegten Version über den bestehenden Routine-Runner; ohne Startzeit beginnt sie sofort. Geprüfte Quellen, aktuelle Rechte, Budgets und Freigaben gelten weiterhin. Eine Zuweisung gewährt keinen Zugriff auf fremde Konten. Ergebnisse warten im verknüpften Arbeitschat oder einem neuen privaten Chat auf Prüfung; Fehler blockieren die Aufgabe.

Routine-Ergebnisse in der Inbox behalten eine private Aufgabe je Quellfall. Neue Quellrevisionen verwenden dieselbe Aufgabe und denselben Chat. Das Erledigen schließt den Inbox-Fall und umgekehrt; Bestätigen bedeutet nur gelesen. Abbrechen oder Löschen zieht wartende Erinnerungen zurück und stoppt weitere Agentenwerkzeuge, macht aber bereits an externe Anbieter gesendete Aktionen nicht rückgängig. Ein E-Mail-Entwurf ist nicht versendet: den Versand im Chat autorisieren und erst nach Erfolg abschließen.

AgenticOS MCP bietet `list_task_boards`, `ensure_task_board`, `list_tasks`, `get_task`, `create_task` und `update_task`. Eine stabile `external_id` verhindert Quellduplikate. Änderungen benötigen `expected_revision`; veraltete Änderungen liefern 409. HTTP verwendet `/tasks/boards`, `/tasks` und `/tasks/{id}` unter `/api/v1`. Kernfelder und Zustände behalten ihre Identität; eigene Spalten sind möglich, aber Kerntypen und Archivierung bleiben geschützt. Die Ansichten Board, Planned, Agent tasks und Waiting for review werden angelegt. `write_plan` bleibt die interne Checkliste einer Ausführung und plant keine dauerhaften Verpflichtungen.


Gruppenmitglieder dürfen das Aufgabenboard ihrer Gruppe lesen; Schreibzugriff erfordert zusätzlich Tabellen-Bearbeitungsrechte oder eine ausdrückliche Bearbeitungsfreigabe. Verliert die zugewiesene prüfende Person den Zugriff, wird die Erinnerung blockiert und ihr Ersteller erhält einen Inbox-Fall zur Übergabe. Neue Arbeitsunterhaltungen für Projektaufgaben gehören zum Projekt. Eine Tabellenquote kann die optionale Aufgabe eines Routine-Ergebnisses verhindern; Arbeitschat, Inbox-Fall und Benachrichtigung werden dennoch zugestellt.

Schreiben auf Projekt-Aufgabentafeln erfordert Projektzugriff und Tabellenbearbeitungsrechte oder eine ausdrückliche Edit-Freigabe für die Tabelle. Das Entfernen eines Projekts, einer Gruppe oder eines privaten Eigentümers storniert wartende Aufgaben, schließt ihre Fälle und löscht die verwaltete Tabelle dieses Bereichs samt Datensätzen, Verlauf und Medien in derselben Transaktion. Andere Bereiche bleiben erhalten.

Ein Aufgabenboard selbst zu ändern ist enger gefasst, als darauf zu arbeiten. Das Board
umzubenennen, seine Spalten oder Standardansicht zu ändern und es zu archivieren oder
wiederherzustellen braucht `tables:edit` im Scope `ALL` (Owner oder Admin) oder die
Leitung des Scopes des Boards: die Leitung der Gruppe, den Besitzer des Projekts, die
Person, der ein privates Board gehört. Alle anderen im Publikum des Boards legen weiterhin
Aufgaben an und bearbeiten sie; `can_manage` der Tabelle sagt, welches von beidem ein
Aufrufer darf, und die Konsole zeigt die Steuerelemente des Boards nur, wenn es wahr ist.
Ein Versuch ohne es wird mit `AUTHORIZATION_ERROR` (403) abgelehnt.

## Standardansicht {#default-view}

Tabelleneditoren können **Als Standard festlegen** unter **Ansichtseinstellungen** wählen. Layout, Filter und Gruppierung werden als geteilte Ansicht gespeichert und bei Besuchen ohne ausdrückliche URL-Parameter `view` oder `viewId` geöffnet. Neue Aufgabentabellen starten mit Kanban. Die Standardansicht muss geteilt sein und zur Tabelle gehören. Vor dem Privatmachen muss ein anderer Standard gewählt werden. Löschen stellt das einfache Tabellenlayout wieder her. Die API verwendet `PATCH /tables/{id}` mit `default_view_id`; null entfernt den Standard.

Aufgabennotizen sind Markdown-Dokumente mit demselben Rich-Text-Editor und derselben Vorschau wie andere Dokumentzellen. Separate Beziehungen **Person** und **Agent** behalten die verantwortliche Person und den ausführenden Agenten. **Nächster Schritt** wählt Person oder Agent und kehrt nach einem Ergebnis zur Person zurück. Die verantwortliche Person startet Agentenarbeit mit ihrem eigenen Konto. Für eine Übergabe zuerst die Person als nächsten Schritt wählen und den Empfänger selbst starten lassen.


**Gruppieren nach** (Group by) unter **Ansichtseinstellungen** wird automatisch gespeichert, wenn ein Bearbeiter eine Spalte auswählt. Ein verwaltbarer gespeicherter Kanban wird aktualisiert; andernfalls wird eine private Ansicht erstellt und ausgewählt. Bei abgelehntem Speichern bleibt die bisherige Gruppierung erhalten. Leser können die Gruppierung vorübergehend ändern. **Als Standard festlegen** (Set as default) unter **Ansichtseinstellungen** speichert das aktuelle Format für alle; normale Tabellen öffnen sich als Table, bis ein Bearbeiter eine andere Standardansicht auswählt.

Ein Agent kann nicht gelöscht werden, solange eine verwaltete Aufgabe von seiner geplanten Ausführung abhängt. Weise diese Aufgaben zuerst neu zu, schließe sie ab oder brich sie ab; das Löschen darf ihre Ausführung nicht stillschweigend verwerfen.

Beim Wiederherstellen einer archivierten verwalteten Aufgabentafel werden geplante Erinnerungen für Personen erneut eingereiht, auch wenn ihr Termin während der Archivierung verstrichen ist. Die Zustellung prüft weiterhin den aktuellen Zugriff des ursprünglichen Erstellers und Empfängers; die Wiederherstellung autorisiert keine neue Agentenarbeit. Auch die eigenen Aufgaben schreiben nicht in eine archivierte Tafel: Ein Fall, der in der Zwischenzeit in der Inbox erledigt wird, lässt seine Aufgabe unverändert, und erst die Wiederherstellung der Tafel setzt sie auf erledigt oder abgebrochen. Einen Fall wieder zu öffnen, dessen Aufgabe auf einer archivierten Tafel liegt, wird mit `TABLE_ARCHIVED` abgelehnt.


Mitglieder mit Berechtigung zum Erstellen von Tabellen erhalten ihre fehlende private Aufgabentabelle beim ersten Besuch von **Tabellen**. Bestehende Tabellen werden wiederverwendet; dabei entstehen keine Organisations- oder Agent-Backlogs. Projekte bieten **Aufgabentabelle** (Task table) zum Erstellen oder Öffnen ihrer Tabelle. Ohne Erstellungsrecht bleiben zugängliche Tabellen verfügbar, ohne einen verbotenen Schreibversuch.

Inbox zeigt eine Aufgabe, wenn eine Person handeln oder ein Ergebnis prüfen muss; sie ist kein zweiter Aufgabenspeicher. Watches, Mail-Trigger und Routinen können Inbox-Fälle ohne Aufgabenrekord erzeugen. Aufgaben stehen für konkrete Verpflichtungen, nicht jedes Ereignis. Eine vereinbarte Tabellenkonvention darf mit geprüfter Tabellen-ID gespeichert werden; der aktuelle Aufgabenstatus bleibt in der Tabelle.
