---
source_sha: "ab718afc45fa"
---

# Eine Seite übersetzen { #translate-a-page }

Diese Site erscheint auf Englisch, Polnisch, Deutsch und Spanisch aus einem
einzigen `docs/`-Baum. Englisch ist die Ausgangssprache: eine Seite wird zuerst
auf Englisch geschrieben, und die anderen drei sind Übersetzungen davon, die
zurückfallen können und das dann auch sagen sollen.

## Wo eine Übersetzung liegt { #where-a-translation-lives }

Eine Übersetzung liegt neben der Seite, die sie übersetzt, mit der Locale im
Dateinamen.

```text
docs/install.md      the English source
docs/install.pl.md   Polish
docs/install.de.md   German
docs/install.es.md   Spanish
```

[mkdocs-static-i18n](https://github.com/ultrabug/mkdocs-static-i18n) baut aus
diesem Baum eine Site pro Locale. Englisch behält die URLs, die es schon immer
veröffentlicht hat - `/install/` ist weiterhin `/install/` - und jede Übersetzung
kommt daneben unter `/pl/install/`, `/de/install/` und `/es/install/` hinzu. Der
Sprachumschalter in der Kopfzeile wechselt zwischen ihnen, ohne dass der Leser
die Stelle verliert.

Sonst ändert sich nichts. Es gibt keine eigene Navigationsdatei, kein zweites
`docs_dir` und keine Kopie von `mkdocs.yml` pro Locale: die Navigation in
`mkdocs.yml` wird geteilt, und ihre Abschnittsüberschriften werden von der
Tabelle `nav_translations` unter der jeweiligen Locale dort übersetzt. Der eigene
Titel einer Seite in der Seitenleiste kommt aus der ersten Überschrift der
übersetzten Datei, also übersetzt das Übersetzen der Überschrift auch den
Navigationseintrag.

## Jede Übersetzung verzeichnet, woraus sie gemacht wurde { #every-translation-records-what-it-was-made-from }

Das Erste in einer übersetzten Datei ist ihr Front Matter, und der Fingerabdruck
darin ist der Sinn der ganzen Anordnung:

```markdown
---
source_sha: "4f2b9c1ad07e"
---

# Instalacja
```

Das sind die ersten zwölf Hexzeichen des SHA-256 von `install.md`, so wie es zum
Zeitpunkt der Übersetzung der Seite stand, genommen aus dem Text mit
normalisierten Zeilenenden, sodass ein Checkout unter Windows dasselbe antwortet
wie CI. `scripts/docs_i18n.py` berechnet ihn, und zwei Dinge lesen ihn zurück.

`python3 scripts/check_docs_i18n.py` läuft in `make lint` und lässt den Build
scheitern an einer Seite ohne Übersetzung, an einer Übersetzung, deren
Fingerabdruck nicht mehr zu ihrer englischen Quelle passt, und an einer
Übersetzung, deren englische Seite umbenannt oder gelöscht wurde.

Der Site-Build liest denselben Fingerabdruck und setzt oben auf jede Seite, die
entweder unübersetzt oder zurückgefallen ist, eine Warnung in der Sprache des
Lesers. Ohne sie sieht eine Locale fertig aus, wenn sie es nicht ist: eine Seite,
die niemand übersetzt hat, antwortet trotzdem unter `/de/...`, auf Englisch,
innerhalb einer deutschen Navigation, und nichts unterscheidet sie von einer
Seite, die tatsächlich jemand übersetzt hat.

!!! warning "`--update` ist der letzte Schritt des Übersetzens, kein Weg, still zu werden"

    `python3 scripts/check_docs_i18n.py --update docs/install.pl.md` stempelt den
    aktuellen englischen Fingerabdruck auf diese Datei. **Nennen Sie die Dateien,
    die Sie tatsächlich neu übersetzt haben**, und nichts sonst wird angefasst -
    eine Seite zu stempeln, die niemand neu übersetzt hat, versteckt eine
    veraltete Übersetzung sowohl vor dem Tor als auch vor dem Leser, und genau
    das ist das eine Versagen, das dieses Design verhindern soll.

    Deshalb nimmt es Pfade, statt alles zu aktualisieren, was es findet. Ändern
    Sie zwei englische Seiten, übersetzen Sie eine neu, und eine pauschale
    Aktualisierung würde beide als aktuell markieren: die unangetastete Seite
    behält ihren alten Text, verliert ihren Hinweis und wird nie wieder erwähnt.

## Jede Überschrift pinnt ihren englischen Anker { #every-heading-pins-its-english-anchor }

Eine übersetzte Überschrift trägt den Anker der englischen Seite ausdrücklich, in
der `attr_list`-Form:

```markdown
## Berechtigungen { #permissions }
### Wer welche Rolle vergeben darf { #who-may-hand-out-which-role }
```

Ohne das bekommt eine ins Deutsche übersetzte Überschrift einen deutschen Anker,
und jeder Link, der als `../permissions.md#who-may-hand-out-which-role`
geschrieben ist, landet am Anfang der deutschen Seite statt beim Abschnitt. Es
gibt über hundert seitenübergreifende Links auf dieser Site, und viele tragen ein
Fragment, das ist also kein Randfall - und `mkdocs build --strict` validiert den
Pfad eines Links, aber **nicht** sein Fragment, sodass es sonst niemandem
auffällt.

Das Pinnen bedeutet außerdem, dass ein Link in allen vier Sprachen funktioniert,
ohne pro Locale umgeschrieben zu werden, und dass ein Permalink, den jemand
geteilt hat, beim Sprachwechsel weiter funktioniert.

`scripts/check_docs_i18n.py` vergleicht die beiden Ankerlisten in
Dokumentreihenfolge, sodass eine Überschrift, die fehlt, hinzugekommen ist,
umgestellt wurde oder ungepinnt blieb, `make lint` scheitern lässt und sagt,
welche es ist. Um die Liste zu lesen, müssen Sie vor dem Anfangen pinnen:

```bash
python3 scripts/check_docs_i18n.py --anchors docs/permissions.md
```

Leiten Sie den Anker nicht mit dem Auge her. Die Überschrift
`Layer 1: users.is_app_admin - the deployment superadmin` antwortet auf
`layer-1-usersis_app_admin-the-deployment-superadmin`: der Punkt fällt weg,
statt zu einem Trennzeichen zu werden, und die Unterstriche bleiben erhalten.

!!! note "Zwei Überschriftenanker sind nicht Ihre zu pinnen"

    Einer wiederholten Überschrift hängt die `toc`-Erweiterung `_1` an -
    `screens.md` hat zwei mit dem Titel "MCP servers", von denen die zweite auf
    `mcp-servers_1` antwortet. Pinnen Sie auf beiden denselben Text, und das
    Suffix wird auf die Übersetzung genauso angewendet. Die generierten
    Symbolüberschriften auf den Seiten unter `docs/reference/` kommen aus den
    Docstrings und haben im Markdown keine Überschrift, die sich pinnen ließe.

## Was übersetzt wird, und was unangetastet bleibt { #what-to-translate-and-what-to-leave-alone }

Übersetzen Sie die Prosa, die Überschriften, die Tabellenköpfe und Zellentexte,
die Prosa sind, die Titel von Admonitions, den Alternativtext von Bildern und den
Linktext.

Lassen Sie das Folgende genau so, wie es auf Englisch steht:

| Nie übersetzt | Warum |
|---|---|
| Codeblöcke und alles darin | Ein Leser tippt sie wortwörtlich ab |
| Befehlsnamen, Flags, Umgebungsvariablen | `make check`, `--strict`, `DATABASE_URL` |
| API-Pfade, HTTP-Methoden, Statuscodes | `POST /api/v1/agents` |
| Feld- und Konfigurationsschlüssel | `spec_version`, `budget.monthly_cap` |
| Berechtigungsnamen | `agents:edit` ist eine Zeichenkette, die das Produkt vergleicht |
| Datei- und Verzeichnispfade | `backend/app/core/vault.py` |
| Namen von Fehler- und Ausnahmeklassen | `AuthorizationError` |
| Produktnamen | Docker Compose, PostgreSQL, Slack, Logfire |
| Mermaid-Blöcke | Ein Label mit einer Klammer oder einem Anführungszeichen bricht den Graphen, und der Build kann es Ihnen nicht sagen - Mermaid rendert im Browser |
| Eine Beschriftung der Konsole, die der Leser auf dem Bildschirm finden muss | Wo die Oberfläche sie englisch zeigt, ist `Admin → Response Ratings` ein Orientierungspunkt und keine Formulierung. Wo der Katalog der Konsole selbst sie übersetzt (`frontend/messages/pl.json`, `de.json`), schreiben Sie die Beschriftung, die die Oberfläche des Lesers zeigt, mit der englischen in Klammern - „Stimme (Voice)“ -, damit sie in beiden Sprachen auffindbar ist |
| Bildpfade | Ein Screenshot bedient alle vier Locales |

Ein Kommentar innerhalb eines Codeblocks ist Prosa, die ein Leser liest statt
tippt, er darf also übersetzt werden - aber nur dort, wo der Block eine
Veranschaulichung ist. Übersetzen Sie nie einen Kommentar in einem Block, den
jemand einfügen soll, denn das Einfügen nimmt ihn mit.

## Die eigenen Substantive des Produkts bleiben englisch { #the-products-own-nouns-stay-english }

Die Konsole macht das bereits, und aus demselben Grund: diese Wörter benennen
Dinge, denen ein Leser auch in der API begegnet, in dem YAML, das ein Spec in
sein eigenes Repository exportiert, und auf jeder englischen Seite dieser Site.
Sie hier und sonst nirgends zu übersetzen gibt einem Produkt zwei Vokabulare, und
ein polnischer Leser, der das übersetzte Wort nachschlägt, findet nichts.

**agent · spec · capability · skill · dataset · embed · budget · run · prompt ·
provider · token · vault · workspace · sandbox · MCP**

Flektieren Sie sie, statt sie zu ersetzen, und übersetzen Sie alles darum herum.

Die ukrainische Konsole ist eine Ausnahme: Verwenden Sie natürliche ukrainische
Substantive und flektieren Sie den ganzen Satz, auch jeden ICU-Pluralzweig.
Marken, Bezeichner, Code, ICU-Argumentnamen und Select-Schlüssel bleiben unverändert.
Für andere Sprachen gilt weiterhin die obige Regel.

| Begriff in der Konsole | Ukrainische Übersetzung |
|---|---|
| agent | агент |
| run | запуск für einen gespeicherten Lauf; виконання für den Vorgang oder die Aktion |
| skill | навичка |
| provider | постачальник |
| dataset | набір даних |
| budget | бюджет |
| vault | сховище секретів |
| Routines | Регулярні завдання |
| Evals | Оцінювання |

| Englisch | Polnisch | Deutsch | Spanisch |
|---|---|---|---|
| the agent's spec | spec agenta | der Spec des Agents | el spec del agent |
| publish a version | opublikuj wersję | eine Version veröffentlichen | publica una versión |
| grant a capability | przyznaj capability | eine Capability gewähren | concede una capability |
| the run failed | run zakończył się błędem | der Run ist fehlgeschlagen | el run ha fallado |
| a vault secret | sekret w vault | ein Secret im Vault | un secreto del vault |

Alles andere ist gewöhnlicher Wortschatz und soll natürlich klingen: knowledge
base, organization, member, role, permission, approval, budget cap, notification,
channel, deployment.

### Ein beibehaltenes Substantiv braucht ein Genus, und es bekommt es hier { #a-kept-noun-needs-a-gender-and-it-gets-one-here }

Ein englisches Substantiv, das in einem deutschen, polnischen oder spanischen
Satz steht, muss einen Artikel und eine Endung annehmen, und jede Seite für sich
wählt eine andere. Der erste deutsche Durchgang lieferte auf einer Seite "der
Sandbox" und auf einer anderen "ein Sandbox"; der Leser begegnet beidem. Die
Entscheidung fällt deshalb einmal, und zwar hier:

| Substantiv | Deutsch | Polnisch | Spanisch |
|---|---|---|---|
| agent | der Agent | ten agent, agenta | el agent |
| spec | der Spec | ten spec, speca | el spec |
| capability | die Capability | ta capability (nieodmienne) | la capability |
| skill | der Skill | ten skill, skilla | el skill |
| dataset | das Dataset | ten dataset, datasetu | el dataset |
| embed | das Embed | ten embed, embeda | el embed |
| budget | das Budget | ten budżet | el budget |
| run | der Run | ten run, runa | el run |
| prompt | der Prompt | ten prompt, promptu | el prompt |
| provider | der Provider | ten provider, providera | el provider |
| token | das Token | ten token, tokena | el token |
| vault | der Vault | ten vault, vaulcie | el vault |
| workspace | der Workspace | ten workspace, workspace'u | el workspace |
| sandbox | die Sandbox | ten sandbox, sandboksie | la sandbox |
| MCP server | der MCP-Server | ten serwer MCP | el servidor MCP |

Im Deutschen wird mit Bindestrich zusammengesetzt, sobald die zweite Hälfte
deutsch ist - Run-Kosten, Vault-Eintrag, Sandbox-Session - und das englische Wort
behält seine eigene Großschreibung.

### Eine Person ohne Namen ist männlich, in allen drei Sprachen { #a-generic-person-is-masculine-in-all-three-languages }

Das Englische sagt "the reader", "an operator", "whoever wrote the agent", ohne
ein Geschlecht zu wählen, und jede Sprache hier muss eines wählen. Jeder Seite
selbst überlassen, fällt die Wahl anders aus: der erste deutsche Durchgang
brachte "der Betreiber" auf der einen Seite und "die Betreiberin" auf der
nächsten hervor, für dieselbe Person, und ein Leser begegnet beidem.

Die allgemeine Form einer Rolle ist deshalb männlich - der Leser, der Betreiber,
der Autor, der Entwickler, der Administrator, der Besitzer, der Kunde;
czytelnik, operator, autor; el lector, el operador, el autor. Das gilt für eine
Person, die niemand benannt hat. Ein benanntes Beispiel behält das Geschlecht,
das das Beispiel ihm gibt, und ein Satz über eine bestimmte Person ebenso.

## Terminologie, die exakt sein muss { #terminology-that-has-to-be-exact }

Seiten zu Berechtigungen, Governance und Sicherheit beschreiben Ablehnungen, und
eine lose beschriebene Ablehnung ist schlimmer als eine gar nicht beschriebene.
Halten Sie diese Unterscheidungen in jeder Sprache ein:

| Englisch | Die Unterscheidung, die erhalten bleiben muss |
|---|---|
| permission / grant | Eine Permission kommt aus einer Rolle; ein Grant hängt an einer Ressource und erweitert sie |
| role / membership | Autorität liegt auf einer Mitgliedschaftszeile, nicht auf einem Nutzer |
| owner / admin / editor / viewer | Rollennamen, gegen den Katalog abgeglichen - behalten Sie den englischen Namen bei der ersten Nennung in Klammern |
| budget cap / spend | Die Grenze, und was dagegen ausgegeben wurde |
| approval / refusal | Eine Entscheidung, die aussteht, und eine, die endgültig ist |
| organization / deployment | Ein Mandant, und die gesamte installierte Instanz |
| published / draft | Eine Spec-Version, die Agents ausführen, und eine, die noch nichts ausführt |

Wenn ein Satz aussagt, was die Plattform ablehnt, übersetzen Sie die Ablehnung
wörtlich. Weichen Sie "is refused" nicht zu "funktioniert möglicherweise nicht"
auf, und machen Sie aus einer Aussage darüber, was nicht passieren kann, keinen
Rat darüber, was Sie nicht tun sollten.

## Die Wörter der Eval-Ansichten { #the-words-the-eval-screens-use }

Der Tab Evals eines Agents, ein Dataset und das Urteil eines Eval-Runs nennen
jeden dieser Begriffe auf eine Weise, und ein Satz, der einen Tab nennt, nennt ihn
so, wie der Tab heißt. Die Kataloge der Konsole halten sie fest, und
`frontend/messages/eval-terms.test.ts` lehnt in den Eval-Namespaces die gemischten
Formen ab, die sie ersetzt haben. Eine Seite, die eine dieser Ansichten zitiert,
verwendet dasselbe Wort, und `scripts/check_docs_glossary.py` hält die polnischen
und deutschen Seiten dazu in `make lint` daran fest, mit denselben Mustern aus
`frontend/messages/eval-terms.json`.

| English | Polish | German | Spanish |
|---|---|---|---|
| case | przypadek, przypadki, przypadków | der Fall, die Fälle | el caso |
| eval, the Evals tab | ewaluacja, zakładka Ewaluacje | das Eval, der Tab Evals | el eval, la pestaña Evals |
| judge | sędzia | der Bewerter | el juez |
| review | przegląd | die Prüfung | la revisión |
| environment | środowisko | die Umgebung | el entorno |
| draft: an agent's unpublished spec | wersja robocza | der Entwurf | el borrador |
| draft: a text waiting to be accepted - a gap's content, a generated case | szkic | der Entwurf | el borrador |
| the Build tab | zakładka Budowa | der Tab Bauen | la pestaña Build |
| breaks / fixes a case | psuje / naprawia przypadek | verschlechtert / behebt einen Fall | rompe / arregla un caso |
| AI assistance | wsparcie AI | die KI-Unterstützung | la asistencia de IA |
| the Activity page | Aktywność | die Aktivität | Activity |
| the Publish button | Opublikuj | Veröffentlichen | Publicar |

Ein Entwurf ist weiterhin nie die veröffentlichte Version: Das Paar published /
draft unter [Terminologie, die exakt sein muss](#terminology-that-has-to-be-exact)
behält seine Unterscheidung, welches Wort der Entwurf auch trägt. Die Konsole hat
keinen spanischen Katalog, die spanische Spalte ist also das Vokabular der
spanischen Seiten.

## Die vier Dateien, die GitHub rendert, nicht diese Site { #the-four-files-github-renders-not-this-site }

`README.md`, `CONTRIBUTING.md`, `SECURITY.md` und `CODE_OF_CONDUCT.md` werden
genauso übersetzt und genauso verzeichnet, und `scripts/check_docs_i18n.py` fragt
auch nach ihnen. Drei Dinge unterscheiden sich, alle deshalb, weil GitHub diese
Dateien rendert und MkDocs nicht.

**Der Fingerabdruck steht in einem Kommentar, nicht im Front Matter.** GitHub
rendert einen `---`-Block als Tabelle, also träfe ein Leser `source_sha` vor dem
Namen des Projekts. `--update` schreibt stattdessen
`<!-- source_sha: 4f2b9c1ad07e -->` in die erste Zeile und liest ihn von dort
zurück. Auf einer Seite der Site steht der Wert in Anführungszeichen, weil etwa
ein Fingerabdruck von 281 nur aus Dezimalziffern besteht und YAML das als Zahl
lesen würde.

**Überschriften können keinen Anker pinnen.** `{ #permissions }` ist `attr_list`,
eine Erweiterung von Python-Markdown; GitHub hat kein Gegenstück und druckt die
geschweiften Klammern. Eine übersetzte Überschrift antwortet deshalb auf ihren
eigenen Anker, abgeleitet nach GitHubs Regel statt nach der der `toc`-Erweiterung
- nah dran, aber nicht derselbe, weil GitHub einen Buchstaben behält, den die
Site auf ASCII faltet, und jedes Leerzeichen in einen eigenen Bindestrich
verwandelt. Also **schreiben Sie jeden Link um, den die Datei auf sich selbst
richtet**, und prüfen Sie das Ergebnis:

```bash
python3 scripts/check_docs_i18n.py --anchors README.pl.md
```

Das Tor vergleicht statt der Anker die Form der Abschnitte - gleich viele
Überschriften, gleich verschachtelt - und es scheitert an jedem seiteninternen
Link, auf den keine Überschrift antwortet. Diese zweite Hälfte ist es, die eine
halb übersetzt liegen gebliebene Datei fängt: Unübersetzte Überschriften behalten
die Form derer, aus denen sie kopiert wurden, die Form allein sieht es also
nicht, aber die Links darüber zeigen weiterhin auf Überschriften, die sich
verschoben haben. Sonst würde es nichts bemerken, denn GitHub liefert ein totes
Fragment stillschweigend als den Seitenanfang aus.

**Jeder andere Link zeigt auf die eigene Sprache des Lesers.** Eine spanische
README verlinkt auf `docs/install.es.md`, nicht auf `docs/install.md` - sonst
hält die Wahl einer Sprache genau einen Klick lang. Das Tor prüft jeden einzelnen
gegen den Link der englischen Seite an derselben Position, also scheitert es an
einem weggelassenen, umgestellten oder nicht lokalisierten Link. Eine Seite ohne
Übersetzung, etwa `docs/ROADMAP.md`, bleibt englisch, und die Sprachleiste bleibt
unangetastet: auf andere Sprachen zu zeigen ist genau ihr Zweck.

**Jede Datei trägt eine Sprachleiste** zu ihren drei Übersetzungen, und die
Übersetzungen verlinken zurück. Aktualisieren Sie alle vier, wenn eine Sprache
dazukommt.

Eine Community-Übersetzung kann sich auf die README beschränken. Registrieren
Sie sie in `ROOT_EXTRA_LOCALES` in `scripts/docs_i18n.py`; `README.tr.md` ist
das türkische Beispiel. Dieselben Prüfungen für Fingerabdruck, Abschnittsform
und Links gelten, ohne eine Website-Sprache oder übersetzte Richtlinien
zu verlangen. Dokumentationslinks bleiben ohne Übersetzung englisch;
weisen Sie in der README darauf hin. Die Website bleibt englisch, polnisch,
deutsch und spanisch.

`CHANGELOG.md` wird nicht übersetzt, aus dem Grund, aus dem `release-notes.md` es
nicht wird: Es ist die Commit-Historie.

## Zwei Dinge, die eine Locale nicht bekommt { #two-things-a-locale-does-not-get }

Die Referenzseiten unter `docs/reference/` werden von mkdocstrings aus
Python-Docstrings erzeugt. Eine dieser Dateien zu übersetzen übersetzt ihre Prosa
und ihre Überschriften; die erzeugte Symboldokumentation bleibt englisch, weil sie
beim Build aus dem Quelltext gelesen wird. Das ist so gewollt - sagen Sie es auf
der Seite, statt die Docstrings in eine zweite Kopie zu paraphrasieren, die
abdriftet.

`release-notes.md` zeigt `CHANGELOG.md`, beim Build eingesetzt. Eine übersetzte
Release-Notes-Seite übersetzt den eigenen Rahmen der Seite um die Markierung
herum; die Changelog-Einträge selbst bleiben englisch, weil sie die
Commit-Historie sind.

## Suche auf Polnisch { #searching-in-polish }

lunr.js, das die Suche der Site antreibt, hat keinen polnischen Stemmer, also
trifft die Suche unter `/pl/` ganze Wörter statt Wortstämme. Deutsch und Spanisch
werden normal gestemmt. Es gibt nichts zu konfigurieren - der Build sagt es in
seinem Log -, aber es ist gut zu wissen, bevor es jemand als Fehler meldet.

## Der Arbeitsablauf { #the-workflow }

1. Kopieren Sie die englische Seite nach `<page>.<locale>.md`.
2. Übersetzen Sie sie, halten Sie die Überschriftenstruktur identisch und pinnen
   Sie den englischen Anker jeder Überschrift.
3. Prüfen Sie, ob jeder relative Link noch auflöst. Ein Link auf `../mcp.md` von
   einer übersetzten Seite löst automatisch auf das übersetzte `mcp.md` auf; ein
   Link, der als `../mcp.pl.md` geschrieben ist, ist falsch und lässt den Build
   scheitern.
4. `python3 scripts/check_docs_i18n.py --update <page>.<locale>.md` - die Datei,
   die Sie gerade übersetzt haben, und keine andere.
5. `make docs-build` - es läuft mit `--strict`, ein toter Link lässt es also
   scheitern.
6. `python3 scripts/check_docs_paragraphs.py` - die Grenze von 115 Wörtern pro
   Absatz gilt in jeder Sprache, und eine Übersetzung, die zwei englische Absätze
   zu einem verschmilzt, stolpert meist darüber.

Eine englische Seite zu ändern ist dieselbe Schleife vom anderen Ende her: ändern
Sie sie und übersetzen Sie dann entweder die drei Übersetzungen in derselben
Änderung neu, oder lassen Sie sie und lassen Sie das Tor sie melden - was Sie
nicht tun dürfen, ist `--update` darüber zu stempeln.

## Zusammenfassung { #recap }

- Eine Übersetzung ist `<page>.<locale>.md` neben der englischen Seite; die
  englischen URLs bewegen sich nicht.
- Ihr Front Matter verzeichnet den Fingerabdruck des englischen Textes, aus dem
  sie gemacht wurde, und jede Überschrift pinnt ihren englischen Anker.
- `scripts/check_docs_i18n.py` lässt `make lint` an einer fehlenden, veralteten
  oder verwaisten Übersetzung und an nicht zusammenpassenden Überschriften
  scheitern, und die Site markiert eine unübersetzte oder veraltete Seite für den
  Leser.
- Code, Befehle, Schlüssel und Pfade bleiben unverändert. Produktbegriffe
  folgen dem obigen Glossar einschließlich der Ausnahme für die ukrainische
  Konsole; der umgebende Text wird übersetzt.
- Formulierungen zu Berechtigungen und Governance sind exakt, nicht ungefähr.
