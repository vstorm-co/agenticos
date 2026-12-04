---
source_sha: "d0fdf3bf5646"
---

# Der Code der Konsole { #the-consoles-code }

[Architektur](architecture.md) ist das Backend. Dies ist die andere Hälfte: die
Next.js-Anwendung in `frontend/`, für alle, die gleich etwas daran ändern.

**Stack.** Next.js 15 (App Router) · React 19 · TypeScript strict · Tailwind ·
`next-intl` · TanStack Query · Zustand · vitest und Testing Library ·
Playwright. Paketmanager und Runner: **bun**.

## Wo was liegt { #where-things-live }

| Pfad                             |                                                                           |
| -------------------------------- | ------------------------------------------------------------------------- |
| `src/app/[locale]/(dashboard)/…` | Das Produkt. Routen tragen ein **Locale-Präfix**                          |
| `src/app/api/…`                  | Route Handler, die zum Backend weiterleiten                               |
| `src/lib/`                       | Typisierte API-Clients, `query-keys.ts` und die Registries weiter unten   |
| `src/hooks/`                     | Einer pro Ressource — `use-agents`, `use-permissions`, …                  |
| `src/stores/`                    | Zustand, einer pro Anliegen                                               |
| `src/components/<domain>/`       | UI nach Domäne; Primitive in `ui/`, Leer- und Fehlerzustände in `states/` |

Server Components sind der Default. `"use client"` ist für State, Effects und
Handler da, nicht für die Gewohnheit.

## Darstellung der Konsole { #console-presentation }

Verwende `PageHeader` für kompakte Titel und Aktionen. Kartenkataloge verwenden
`ListCard layout="grid"` ohne zusätzlichen Rahmen; Tabellen behalten ihr Panel.
Aktionsschaltflächen nutzen neutrale `action`-Tokens, unabhängig von den
`primary`-Tokens für aktivierte Steuerelemente und Badges. Fokus und
Eingabefeldränder bleiben sichtbar. Der Tastaturfokus ist eine 2px-Umrandung in
`--color-ring`, der Textfarbe zu 65 %, gleich an jedem Steuerelement und Link; nie ein
eigener Farbton. Das dunkle Design setzt eigene `--shadow-card`, `--shadow-float` und
`--shadow-dialog`, weil die Schatten des hellen auf einer fast schwarzen Seite kaum zu
sehen sind.

Formularfelder stammen aus `components/ui`: `Input`, `Textarea`, `SelectTrigger`, `NativeSelect`, `Button`, `Checkbox` und `Switch`. Eigene Combobox-Auslöser verwenden `control-styles.ts`. Gefüllte Flächen, weiche 2px-Ränder, Tastaturfokus sowie Fehler- und deaktivierte Zustände folgen dem aktiven Stil; Seiten-Stylesheets dürfen nicht alle untergeordneten Eingabefelder überschreiben. Standardfelder und Aktionen sind auf dem Desktop 40px hoch, mit ausdrücklich kompakten/großen Varianten und 44px-Touch-Zielen.

Anmeldung und Registrierung beachten das gewählte Theme und den Stil; ihre Felder nehmen `AUTH_FIELD` aus `components/auth/auth-field.ts`, die Fläche der Seite mit heller Kante, denn diese Seiten sind eine Fläche, und ein gefülltes Feld wirkte schwerer als das Formular. Die Komponentengalerie im Entwicklungsmodus zeigt alle fünf Stile in Hell und Dunkel.

Personen und Organisationen verwenden `EntityAvatar` mit `kind`: hochgeladene
Fotos werden kreisförmig zugeschnitten; ohne Foto ist eine Person ihr generiertes
Gesicht in der gewählten Farbe und eine Organisation ihre Initialen. Agenten
verwenden `AgentAvatar`; `alive` lässt ein Gesicht dem Zeiger mit den Augen folgen
und beim Klicken hüpfen, nur für ein einzelnes, prominentes Gesicht. Ein `Button`
nur mit Symbol zeigt `tooltip`, `title` oder `aria-label` als Tooltip, außer ein
`TooltipTrigger` beschriftet ihn bereits; `IconTooltip` leistet dasselbe für
andere Symbol-Steuerelemente. Katalogbeschreibungen belegen zwei Zeilen;
beim Öffnen eines Eintrags erscheint die vollständige Beschreibung.

Asynchrone Aktionen verwenden `Button loading`, damit Beschriftung und Abmessungen erhalten bleiben und wiederholtes Absenden verhindert wird. Dieser Zustand endet erst nach allen Schritten, einschließlich Uploads. Linkbasierte Schaltflächen behalten ein einzelnes Kind und blockieren die Aktivierung, solange sie nicht verfügbar sind. Steuerelemente teilen einen einheitlichen Tastaturfokus und kompakte Desktop-Größen; bei ausreichend Platz sind Touch-Ziele 44px groß. Overlays animieren von ihrem Anker aus; Tooltips umbrechen innerhalb des Fensters. Kalenderüberschriften folgen der Konsolensprache, und Fortschrittsanzeigen melden tatsächlichen Wert und Höchstwert an assistive Technologien. Animationen beachten die Motion-Einstellung der Person.

## Der Browser ruft nie das Backend auf { #the-browser-never-calls-the-backend }

Jede Anfrage geht an `/api/*` dieser App, die sie mit dem Access Token aus einem
**HttpOnly-Cookie** an FastAPI weiterleitet. Genau das hält das Token aus dem
JavaScript und die URL des Backends aus dem Client-Bundle heraus.

Das erledigt ein einziger Weiterleiter — `src/lib/platform-proxy.ts` — statt einer
handgeschriebenen Route-Datei pro Endpunkt, die dieselben zwölf Zeilen
wiederholt.

!!! warning "Eine Antwort ohne `Cache-Control` ist keine Antwort, die niemand cacht"

    Der Proxy stempelt `no-store` auf alles, was das Backend unmarkiert gelassen
    hat. Jede Antwort hier hängt von einem Cookie, einer Permission-Menge und dem
    Organisations-Header ab, und eine Liste, die nach einem Schreibvorgang neu
    geholt wird, muss den Server erreichen.

    Eine handgeschriebene Route-Datei schuldet denselben Header — der Proxy ist
    der einzige Ort, der ihn für Sie setzt.

## Daten, und wo State wohnt { #data-and-where-state-lives }

**Jeder API-Zugriff geht über einen Client in `src/lib/` und wird über einen Hook
konsumiert.** Kein `fetch` in einer Komponente.

Serverdaten wohnen in der Query-Schicht; **Stores halten nur UI- und flüchtigen
State**. Registrieren Sie jeden Query Key in `query-keys.ts`, damit die
Invalidierung nach einem Schreibvorgang konsistent bleibt.

## Wiederholungen innerhalb einer Sitzung { #session-bound-retries }

Der API-Client bindet eine Wiederholung nach 401 an das beobachtete Konto und eine
lokale Sitzungsgeneration. Abmelden, ein Identitätswechsel oder der Austausch einer
bekannten Sitzungs-ID im Zugriffstoken macht ältere Vorgänge ungültig; eine
Profiländerung oder Token-Erneuerung mit derselben Sitzungs-ID tut dies nicht.
Die Token-Felder `sid` und `sub` sind ungeprüfte Hinweise zum Ablehnen veralteter
Vorgänge, niemals ein Berechtigungsnachweis. Ein erster Sitzungsabruf kann weiterhin
ein Token erneuern, bevor Benutzer oder Sitzungs-ID geladen sind.

Erneuerungen werden nur innerhalb dieses Kontexts gemeinsam genutzt. Ein
Kontextwechsel bricht den lokalen Erneuerungsversuch ab. Prüfungen nach der
Authentifizierungssperre und dem Lesen der Antwort verhindern, dass ein spätes
Ergebnis ein Token installiert, ein neueres Konto abmeldet oder einen älteren
Schreibvorgang wiederholt. Bereits vom Server oder Browser angenommene Anfragen
oder Cookies werden dadurch nicht rückgängig gemacht. Eine Cookie-Änderung in
einem anderen Tab wird erst erkannt, wenn dieser Tab sie beobachtet.

Alle BFF-Aufrufe, die Sitzungscookies ändern, und alle Wiederholungen verwenden dieselbe HTTP-Authentifizierungssperre. Anfragen zum Ersetzen oder Löschen einer Sitzung machen ältere Vorgänge beim Eintritt in diese Sperre ungültig, bevor ihre Antwort-Cookies eintreffen; Sitzungsabrufe und Erneuerungen behalten die aktuelle Generation. Auch fehlgeschlagene Ersetzungsversuche können daher frühere Vorgänge abbrechen. Ohne Web Locks erhält eine Warteschlange die Reihenfolge im selben Tab; zwischen Tabs sind Web Locks in einem sicheren Kontext erforderlich. Ein Abbruch wegen Sitzungswechsels schützt beim Abmelden das neuere Konto; gewöhnliche Netzwerkfehler und Transportabbrüche löschen die aktuelle Sitzung weiterhin lokal.

Die Anmeldefrist umfasst auch das Warten auf die Authentifizierungssperre. Wird eine wartende Anfrage abgebrochen, wird ihr Abbruch-Listener entfernt; ihr späterer Aufruf darf kein HTTP senden. Nach einem abgebrochenen Sitzungsabruf führt die Zugriffssperre genau eine maßgebliche erneute Prüfung durch, bevor sie einen weiteren Versuch anbietet. Geschützte Inhalte bleiben während dieser Prüfung unabhängig vom gespeicherten Anmeldestatus verborgen.

Liefert eine Erneuerung Sitzungshinweise, die der weiterhin aktuellen Ansicht widersprechen, verwirft der Client nur diese lokale Ansicht und das Token. Er übernimmt weder den im Token behaupteten Kontoinhaber noch sendet er eine Abmeldung oder löscht gemeinsam genutzte native Zugangsdaten. Die Zugriffssperre verbirgt geschützte Inhalte, bis ein maßgeblicher Abruf von `/auth/me` den aktuellen Kontoinhaber feststellt.

Ein gewöhnlicher negativer Sitzungscheck bei vollständig leerer anonymer Ansicht ist idempotent und macht eine wartende erste Anmeldung nicht ungültig. Eine ausdrückliche Abmeldung sowie der Verlust eines zuvor beobachteten Benutzers, Kontoinhabers, Tokens oder Anmeldestatus machen ausstehende Vorgänge weiterhin ungültig.

## Chatverlauf und Stream-Aktualisierungen { #chat-history-and-streamed-updates }

Die Konsole öffnet die neueste Transcript-Seite und lädt frühere Nachrichten auf
Anforderung. Projekt-Chips lesen `/conversations/{id}/metadata` mit denselben
Leser- und Organisationsprüfungen, ohne Nachrichten zu laden. Repository-Lesezugriffe
lassen die gespeicherte Modellzusammenfassung aus, sofern die Rekonstruktion des
Modellverlaufs sie nicht ausdrücklich anfordert.

Chat-Sockets liefern Nachrichtenserien einmal pro Animationsframe, mit einem
50-ms-Fallback für verborgene Tabs und einer Warteschlangengrenze von 256 Frames.
Benachbarte Text- oder Denk-Deltas werden zusammengefasst; Steuerungs-, Tool- und
Teilgrenzen behalten ihre Reihenfolge. Ein Wechsel von Unterhaltung, Konto oder
Organisation verwirft gepufferte Frames.

Unverändertes Markdown und Tool-Ausgaben werden wiederverwendet. Das Scrollen folgt
dem gemessenen Inhaltswachstum. Fertige Zeichnungen werden nahe dem Viewport
eingebunden und außerhalb entfernt, behalten aber ihren gemessenen Platz; bei der
Rückkehr starten ihre Skripte neu. Gestreamte Zeichnungen bleiben aktiv. Wird eine
Zeichnung im Arbeitsbereich geöffnet, wandert dasselbe aktive Dokument dorthin, und
im Verlauf bleibt seine Höhe reserviert.

## Permissions sind eine Rendering-Entscheidung { #permissions-are-a-rendering-decision }

`use-permissions.ts` liefert die effektive Permission-Menge für die aktive
Organisation. **Ein Bedienelement, das die aufrufende Person nicht nutzen darf,
wird nicht gerendert** — nicht gerendert und dann 403.

Zwei Fallen, die hier beide schon ausgeliefert wurden:

- **Welche Rollen ein Picker anbietet, ist Rechnerei, keine Liste.**
  `assignableRoles` spiegelt die Regel des Servers über dem Permission-Katalog:
  Eine Rolle wird nur angeboten, wenn die eigene der aufrufenden Person sie
  strikt überragt. Ein fest verdrahtetes "jede Rolle außer owner" ist das, was
  einem Admin die Option Admin anbot und nach dem Eintippen der E-Mail-Adresse
  mit 403 antwortete.
- **Eine Seite, die eine Organisation in ihrer URL nennt, _ist_ diese
  Organisation.** Der API-Client stempelt `X-Organization-Id` aus der _aktiven_
  Organisation, also entscheidet eine Seite, die auf der Organisation in ihrem
  Pfad handelt und dabei die Permissions der aktiven liest, über die Mitglieder
  von Acme nach Ihrer Rolle in Globex. Die Übernahme wohnt in `ActiveOrgGuard`,
  einmal.

## Jeder für Menschen sichtbare String geht durch `next-intl` { #every-user-facing-string-goes-through-next-intl }

`make lint` erzwingt das in beide Richtungen: Ein lesbarer String, der in einer
Komponente sitzt, schlägt fehl, und ein Key, den der Katalog hält und den keine
Komponente liest, ebenso.

Drei Regeln, über die man stolpert:

- **Eine Anzahl ist ein ICU-`plural`, nie ein Ternär.**
  `{n} file{n === 1 ? "" : "s"}` ist ein Satz, den nur Englisch so baut.
- **Ein Substantiv, mit dem der Satz kongruiert, ist kein Parameter.**
  `{matched} of {total} {noun}` rendert auf Polnisch `3 of 40 skills`. Das
  Substantiv gehört in das `plural` oder `select`.
- **Der Katalog hält Copy, und nur Copy.** Ein falsch-positiver Treffer bekommt
  ein `i18n-exempt` mit Begründung; er bekommt nie einen Key. Einen solchen
  Treffer zu beantworten, indem man eine Tailwind-Klassenliste nach `en.json`
  verschiebt, ist der Weg, auf dem das einmalige Übersetzen eines Strings einer
  Komponente ihr Styling nahm.

Englisch ist die Ausgangssprache und wird unter jedes Locale gemischt, also
rendert eine fehlende Übersetzung Englisch statt des Keys.

!!! info "Die eigenen Nomen des Produkts bleiben in jedem Locale englisch"

    agent, spec, capability, skill, embed, budget, run, prompt, provider, token,
    vault, workspace, sandbox, MCP. Sie benennen Dinge, die ein Kunde auch in
    den Docs, in der API und im exportierten YAML antrifft — sie in der UI und
    sonst nirgends zu übersetzen, macht zwei Vokabulare für ein Produkt. Flektieren
    Sie sie, ersetzen Sie sie nicht.

## Vier Registries, und keine zweite Quelle { #four-registries-and-no-second-source }

Jede davon ist eine Tabelle, die mehrere Teile der UI lesen. Der Tabelle etwas
hinzuzufügen ist die ganze Änderung; eine zweite Quelle hinzuzufügen ist der Bug.

|                                 | Hält                                                                                                 | Hinzufügen über                                                                                                 |
| ------------------------------- | ---------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| `lib/tool-catalog.ts`           | Icon, laufende Beschriftung, fertigen Namen und Renderer für jedes Tool, das das Backend registriert | Eine Zeile, die auf der Tool-id der Capability sitzt. Ein Backend-Test vergleicht beide in beide Richtungen     |
| `lib/brand-glyphs.generated.ts` | Jedes Dienst-, Connector- und Provider-Zeichen, als rohe Pfaddaten                                   | Eine Zeile in `scripts/gen-brand-icons.ts`, dann `bun run gen:brand-icons`. Nie ein Import aus einem Icon-Paket |
| `lib/dashboard/registry.ts`     | Die Dashboard-Widgets und die Permission, an der jedes gemessen wird                                 | Fünf Änderungen, unten auf der Seite aufgeführt                                                                 |
| `lib/dialog-sizes.ts`           | Ein Breiten-Token und ein Form-Token pro Dialog                                                      | Ein Token wählen, nie eine maßgeschneiderte Höhe                                                                |

## Zwei Dinge, die eine neue Oberfläche schuldet { #two-things-a-new-surface-owes }

Beide sind Registries mit demselben Fehlerbild: Eine Seite, die woanders
hinzugefügt wird, fehlt darin schlicht, nichts schlägt fehl, und das Feature geht
unsichtbar in den Betrieb.

**Eine Station im Rundgang.** `lib/onboarding/tour.ts` ist der passive Rundgang,
den das "?" einer Seite abspielt, und `flows.ts` ist das geführte Anlegen, das er
am Ende anbietet. Eine Seite ohne Station rendert **gar kein "?"** — eine neue
Seite, deren Kopfbereich keine Hilfeschaltfläche trägt, wurde also nicht
registriert. Messen Sie den Schritt an der Permission, die sein Bedienelement
trägt, markieren Sie ihn `optional`, wenn das Bedienelement Daten braucht, um zu
existieren, und verankern Sie ihn an etwas Begrenztem.

**Ein Dashboard-Widget**, wenn das Feature einen Zustand erzeugt, den jemand auf
einen Blick sehen möchte. Fünf Änderungen: die id und die Definition in
`dashboard/registry.ts`, die Komponente in `components/dashboard/widgets/`, eine
Platzierung in `layouts.ts`, die id gespiegelt in
`backend/app/schemas/dashboard_layout.py` — ein Test schlägt fehl, wenn die
beiden auseinanderlaufen — und Copy in `en.json` und in jeder Übersetzung daneben.

## Prüfen { #verify }

Aus `frontend/` heraus. Im Wurzelverzeichnis des Repositorys findet vitest keine
Konfiguration, meldet rund 164 Geisterfehler und lässt ein verirrtes
Cache-Verzeichnis zurück.

```bash
bunx vitest run src/components/chat/usage-meter.test.tsx   # while writing
```

Einmal, vor dem Push — aus dem Wurzelverzeichnis des Repositorys:

```bash
make lint-frontend && make test-frontend-cov && make build-frontend
```

!!! danger "`test:coverage`, nicht `test:run`"

    Der Job, den CI ausführt, misst Coverage und schlägt unter 100 % Zeilen,
    Statements und Funktionen oder 97,5 % Branches fehl. Eine Suite, in der jeder
    Test besteht, kann trotzdem rot sein, und war es schon.

Einen toten Zweig zu löschen ist leichter, als ihn abzudecken: ein `?? ""` hinter
einer Prüfung, die den Wert bereits bewiesen hat, ist einer, den das Gate zu
Recht bemerkt.

**Ein Spec, der in einen Timeout läuft, ist meist die Maschine.** `testTimeout`
ist 15 s und `asyncUtilTimeout` 5 s, beide gemessen statt geraten. Keines von
beidem ist ein Grund, einen Spec zu behalten, der mehr mountet, als seine
Assertions lesen.

## Fazit { #recap }

- Der Browser spricht mit **`/api/*` dieser App**, nie mit FastAPI — ein
  Weiterleiter, und der stempelt `no-store`.
- Serverdaten wohnen in der **Query-Schicht**; Stores halten nur UI-State.
- Ein Bedienelement, das die aufrufende Person nicht nutzen darf, wird **nicht
  gerendert**, und Rollen-Picker sind **berechnet, nicht aufgelistet**.
- Copy geht durch **`next-intl`**, Anzahlen sind ICU-Plurale, und der Katalog
  hält Copy und nur Copy.
- Eine neue Oberfläche schuldet eine **Station im Rundgang** und ein Widget, wenn
  sie auf einen Blick lesbaren Zustand hat — beides sind stille Registries.

[Das Backend →](architecture.md) · [Ein Feature hinzufügen →](adding_features.md) ·
[Testen →](testing.md)

## Tests in der Konsole { #evals-in-the-console }

Tests verwenden `PageHeader`, `ListCard`, Dialoggrößen, Registerkarten und `WizardSteps` der Konsole. Datenänderungen aktualisieren registrierte Abfragen über `/ws/events`; menschliche Bewertungen aktualisieren auch Prüfungssuiten, Verbesserungssitzungen und Umgebungsschutz. Ein Lesefehler bietet einen erneuten Versuch statt einer leeren Erfolgsansicht. Schmale Ansichten behalten 16-px-Formularfelder und Platz für den Architekten.

Datasets behalten ihre Freigaben und Ressourcengrants und sind über mehrere Agenten nutzbar. Bewertungsmodell und Anweisungen gehören zum Dataset; Generierung und Verbesserung haben einen Einstellungstab. Code-definierte Helfer behalten interne Run-Identitäten zur Zuordnung, erscheinen aber nicht im Benutzeragentenkatalog. Fälle und Evals verwenden gemeinsame Konsolentabellen; Fall- und Reviewdetails öffnen Seitenpanels.

Der Architekt erhält in diesem Meilenstein keine neue Capability zum Schreiben von Datasets. Fragen werden durch eine ausdrücklich geschätzte, berechtigungsgeprüfte Aktion im Verbesserungsablauf erstellt; der Eckassistent kann diese kostenpflichtige Arbeit nicht still starten. Seine Schaltfläche bleibt neben den Testansichten erreichbar.

`e2e/improvement.mobile.spec.ts` durchläuft echte API und Hintergrundworker. Geprüft werden Dataset-Fälle, Falleditor, Bewertung, Durchsicht, Testergebnis, Verbesserungsassistent und bestätigte Veröffentlichung mit Umgebungsschutz. Nur das externe Modell ist eine Testattrappe. GitHub Actions bewahrt Screenshots beider Farbschemata in Telefon- und Desktopbreite zur Sichtprüfung auf.
