---
source_sha: "4fbc611987a6"
---

# Der Sandbox { #the-sandbox }

Ein Container, in dem ein Agent Dateien schreiben und Befehle ausführen kann.

So liest ein Run die Tabelle, die jemand angehängt hat, zeichnet etwas, klont ein
Repository oder führt Notizen zwischen Nachrichten.

!!! info "Veröffentlichte verwaltete Umgebungen"

    AgenticOS verwendet den veröffentlichten Client `pydantic-ai-backend` und das Image `ghcr.io/vstorm-co/sandboxd` in Version `0.3.0`. Compose lädt das veröffentlichte Image; ein Build aus Git-Quellen ist nicht erforderlich. Betreiben Sie auf externen Hosts die passende Daemon-Version, bevor Sie verwaltete Browser- oder Computer-Sessions aktivieren. Halten Sie bei Updates die eingefrorene Python-Lockdatei und die Version des Dienst-Images zusammen.

!!! danger "Dies ist der eine Teil der Plattform, der Code ausführt, den niemand hier geschrieben hat"

    Deshalb verwendet diese Seite ebenso viel Zeit darauf, was einen Sandbox
    *einschließt*, wie darauf, was in einem ist.

Diese Seite ist das ganze Bild: was wo läuft, was eine Session ist, welche
Umgebungen ein Agent anfordern darf und wie man sie ändert, was eine Organisation
von einer anderen isoliert, und wie lange davon etwas überlebt.

[Konfiguration](configuration.md#the-services-own-settings) ist die Referenz
Variable für Variable.

Podman-Installationen verwenden den [manuellen Docker-Compose-Weg](deploy.md#podman-support)
mit zusätzlichem Override für Sandbox-Socket und Workspace-Berechtigungen. Der
Quickstart unterstützt Docker; `podman-compose` 1.6.0 wird nicht unterstützt.

## Was wo läuft { #what-runs-where }

Drei Prozesse, und die Anordnung ist das Sicherheitsmodell:

```mermaid
flowchart LR
    B["app - the API<br/><i>no docker.sock</i>"] -->|HTTP + SANDBOXD_TOKEN| S["sandboxd<br/><i>holds /var/run/docker.sock</i>"]
    S -->|start a container| D[["the host's Docker daemon"]]
    D --> C["a session's container<br/><i>a sibling of sandboxd, not a child</i>"]
```

- **Der API-Container hält keinen Docker-Socket.** Das ist der ganze Grund, weshalb
  `sandboxd` ein eigener Service ist und kein Bibliotheksaufruf: einen Container zu
  starten erfordert den Daemon, und den Daemon zu erreichen ist gleichbedeutend mit
  root auf dem Host.
- **`sandboxd` hält den Socket und bittet den Daemon _des Hosts_**, einen Container
  zu starten. Ein Sandbox ist also ein **Geschwister** von `sandboxd` und kein
  Container darin. Es gibt hier kein Docker-in-Docker, nichts ist `--privileged`,
  und es läuft kein verschachtelter Daemon.
- Deshalb wird das Workspace-Verzeichnis **auf beiden Seiten unter demselben Pfad**
  eingehängt: `sandboxd` legt es an und bittet dann den Daemon, es zu mounten, und
  der Daemon löst diesen Pfad auf dem Host auf. Ein benanntes Volume, oder ein Pfad,
  der nur innerhalb des `sandboxd`-Containers existiert, wird mit `mounts denied`
  abgelehnt.

`sandboxd` ist der Server aus [`pydantic-ai-backend`](https://github.com/vstorm-co/pydantic-ai-backend),
ausgeliefert als `ghcr.io/vstorm-co/sandboxd`; das Backend spricht über HTTP mit
ihm, mit dem Token in `SANDBOXD_TOKEN`. Die anderen Sandbox-Backends -
`daytona`-, `e2b`- und `boxd`-Verbindungen sowie `state` - sind gehostete Dienste und ein
Dokument in Postgres, und keines davon hat mit dem oben Genannten zu tun; der
eigene Computer der Person auch nicht (siehe [Jenseits von sandboxd](#beyond-sandboxd)).

`sandboxd` kann auch auf einer eigenen Maschine laufen, getrennt von API und
Datenbank, als zweite Verbindung neben der lokalen:
[Sandboxes auf einer eigenen Maschine betreiben](howto/remote-sandbox.md).

### Live-Projektdateien in der Agenten-Sandbox { #live-project-files-in-the-agent-sandbox }

Ein entsprechend konfigurierter sandboxd-0.2.40-Host stellt gewählte Projektdateien
im privaten Agentencontainer einer Unterhaltung/eines Laufs unter
`/project/<unveränderliche Lease-UUID>` bereit. Image, Pakete und eigener Workspace
bleiben erhalten. Jeder Befehl erhält `PROJECT_DIR`; relative Pfade verwenden weiter
den eigenen Workspace. Das authentifizierte Gateway liefert Daten einschließlich
datenbankgestützter Projekte live, statt sie zum Agenten zu kopieren. Ein explizit
gewählter Projekt-Executor bleibt eine separate Option.

Der Operator aktiviert `SANDBOXD_FILESYSTEM_GATEWAY_URL` und
`SANDBOXD_FILESYSTEM_EXPORT_IMAGE` gemeinsam, mit behaltenen Containern und dauerhaftem
Workspace-Stamm. Das Exporter-Image hat dieselbe fixierte sandboxd-Version wie das
SDK. Die Gateway-URL endet auf `/api/v1/project-filesystem` und muss von sandboxd und
seiner privaten Hilfsbridge erreichbar sein. Eine erreichbare HTTPS-API-Adresse ist
möglich; interne Compose-Namen wie `api` sind auf der isolierten Bridge nicht
verfügbar. `host.docker.internal:<port>` benötigt eine aus Docker erreichbare
API-Schnittstelle; ein nur an Loopback veröffentlichter Produktionsport genügt nicht.

Füge bei Compose für Live-Mounts `-f docker-compose.project-filesystem.yml` nach den Basis- und Proxydateien hinzu. `scripts/deploy.sh` erzeugt dieselbe Konfiguration außerhalb des Checkouts, wenn beide Einstellungen gesetzt sind, unterstützt damit Rollbacks auf ältere Versionen und verweigert unvollständige Konfiguration. Nur sandboxd erhält eine separate ausgehende Bridge; privates Datennetz, Agentenisolation und fehlende veröffentlichte Supervisorports bleiben unverändert.

Die Funktion bleibt bis zur Konfiguration deaktiviert. Clients wählen keine
Hostpfade, Images oder Gateway-Adressen. Der Helfer veröffentlicht keine Ports;
der Agent tritt seiner Bridge nicht bei und erhält weder FUSE-Geräte noch weitere
Mountprivilegien. Alte Sitzungen ohne Mount benötigen explizite Wiederherstellung
unter Erhalt ihrer Dateien. Nicht unterstützte Scopes und Provider verweigern
Projektbefehle statt andere Dateien zu verwenden. Ein Helferneustart macht alte
NFS-Handles ungültig und stoppt den Agenten bis zur expliziten Wiederherstellung;
es wird kein leerer Ersatz gestartet.

Nativer Projektspeicher benötigt dauerhafte erweiterte Attribute und atomare Hardlinks;
geprüfter Linux-Speicher und der datenbankgestützte State-Provider werden unterstützt.
macOS-Bind-Mounts können die nativen Anforderungen verweigern. Symlinks und
Eigentümerwechsel werden nicht unterstützt.
[Projekte](projects.md#what-an-agent-gets-in-a-project) beschreibt Lease-Zugriff und den
optionalen expliziten Projekt-Executor.

### Dienst und Backend ändern sich gemeinsam { #the-service-and-the-backend-move-together }

Der Dienst und der Client des Backends stammen aus demselben Release von
`pydantic-ai-backend`, und ein Client ruft Routen auf, die nur sein eigenes
Release bedient. Deshalb pinnt jede Compose-Datei das Image auf genau die Version
in `backend/uv.lock`, und ein Backend-Test schlägt fehl, wenn die Compose-Dateien
oder das Lizenzinventar eine andere nennen. Heben Sie Lock, Compose-Dateien und
Inventar in einer Änderung an. Ein neuer Pin ist ein Tag, den der Host noch nicht
hat, also ziehen `make dev` und `scripts/deploy.sh` ihn beim nächsten Start.

Der Pin steht im Checkout, nicht in `AGENTICOS_VERSION`. Ein Host, der das Backend
von Hand pinnt oder zurückrollt, checkt deshalb auch den Tag dieses Releases aus
([Ein Release pinnen](deploy.md#the-images)). Eine Installation ohne Checkout, wie
`scripts/quickstart.sh` sie einrichtet, lädt stattdessen die `docker-compose.yml`
dieses Releases herunter ([Installation](install.md)).

Der Host-Updater übernimmt eine neue Pinning-Version mit ihrem Release. Er
verweigert ein Image, das vom Lock des Releases abweicht, ein Release, das
Volumes, Ports oder Benutzer des Dienstes ändert, und einen Exporter für live
eingebundene Projektdateien, der auf einer anderen Version bleibt
([Betriebsanleitung](https://github.com/vstorm-co/agenticos/tree/main/deploy/updater#sandbox-service-versions)).

Aufbewahrter Zustand bleibt auf dem Host: Der
Wechsel zwischen 0.3.0 und 0.4.0 mit aufbewahrten Containern behielt die Dateien
eines benannten Workspaces, sein persistentes Home-Verzeichnis und ein
aufbewahrtes Browser-Profil in beiden Richtungen. Session-Tokens, die vor dem
Neuerstellen des Dienstes ausgegeben wurden, werden danach abgelehnt; die
Plattform speichert nur Session-IDs und verbindet sich mit dem eigenen Token der
Verbindung erneut.

Ein beweglicher Tag hat das schon einmal kaputt gemacht (#2484). Ein
zwischengespeichertes `sandboxd:0.2` bediente eine ältere API, als der Client
sprach, und jeder Befehl scheiterte mit `sandboxd session '…' is gone`, obwohl die
Sitzung lebte. Die Plattform unterscheidet die beiden Fälle jetzt. Trägt eine 404
das nackte `{"detail":"Not Found"}` von FastAPI statt des dienst-eigenen
`No such session`, liest die Plattform den Index des Dienstes unter `/`. Fehlt
im Index eine Route, die der Client braucht, schlägt der Tool-Aufruf fehl, und
der Agent erfährt:

```text
The sandbox service does not serve /sessions/{session_id}/run,
/sessions/{session_id}/runs/{run_id}/stop - its version does not match this
platform (expected <version>). Run ghcr.io/vstorm-co/sandboxd:<version> and
redeploy it
```

Dieselbe Prüfung behandelt einen `409` beim Verbinden einer vor dem Upgrade
gespeicherten Sitzungsreferenz: Ein alter Dienst kann sie trotz bestehender Sitzung
ablehnen. Nur ein bestätigter fehlender Endpunkt macht daraus einen Versionsfehler;
normale Konflikte und nicht erreichbare Indizes behalten ihren ursprünglichen Fehler.

Die Meldung lässt die Adresse des Dienstes weg, die Mitglieder und das Modell
womöglich nicht sehen dürfen; das Backend protokolliert sie als
`sandboxd_version_mismatch`. Die Sitzung wird nicht als verloren gemeldet, aber
die Unterhaltung vergisst ihre gespeicherte Referenz darauf: Ein älterer Dienst
verweigert das Anhängen an eine lebende Sitzung per Referenz. Der nächste Zug
öffnet die Sitzung über ihren Namen, also findet die Unterhaltung nach dem
Upgrade dieselbe Sitzung wieder, wenn der Dienst sie behalten hat.

`agenticos cmd doctor` macht dieselbe Prüfung für jede registrierte Verbindung und
nennt das Image, das laufen muss. Deployen Sie den Stack, der den Dienst
betreibt, neu: `scripts/deploy.sh` in Produktion (es startet das Profil `sandbox`,
wenn `SANDBOXD_TOKEN` gesetzt ist), `make dev` auf dem Laptop. `make prod` lässt
den Dienst in Ruhe, weil es dieses Profil nicht startet; auf einem so gestarteten
Stack ziehen und erstellen Sie ihn selbst neu:

```bash
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox pull sandboxd
docker compose --env-file backend/.env -f docker-compose-prod.yml --profile sandbox up -d sandboxd
```

!!! danger "Der Token ist root-äquivalent"

    Wer ihn hält, kann auf diesem Host Container starten. Behandeln Sie ihn wie
    den Docker-Socket, vor dem er sitzt.

`make sandbox-token` erzeugt einmalig einen in `backend/.env` und lässt ihn danach
in Ruhe, denn ihn neu zu erzeugen verwaist jeden Workspace, den der Service gerade
hält. Auch deshalb ist das eigene Dashboard des Services aus
(`SANDBOXD_UI_ENABLED: 0`): diese Seite bittet einen Menschen, den Token in einen
Browser einzufügen.

## Der Workspace eines neuen Agents { #a-new-agents-workspace }

Ein neuer Agent beginnt mit einem Workspace, den seine Organisation veröffentlichen
kann. Der Container-Workspace aus der Startvorlage bleibt, wenn die Organisation
eine Standard-Sandbox-Verbindung hat oder wenn dieses Deployment `sandboxd`
betreibt und die Organisation einen Owner hat, unter dem sich eine registrieren
lässt — die erste Veröffentlichung richtet diese Verbindung dann ein. Andernfalls
beginnt der Agent auf dem gespeicherten Workspace `state`: Dateien ohne Shell, die
nichts brauchen, sodass sich ein neuer Agent auch auf einem Deployment ohne
Sandbox-Dienst veröffentlichen lässt.

Der Capability-Katalog, mit dem der Builder beginnt, und eine Vorlageninstallation
fragen das pro Organisation, und die Antwort wird eine Minute lang behalten. Ein
`sandboxd`, der antworten sollte und es nicht tut, wird als
`sandbox_service_not_answering` protokolliert, und der Agent beginnt auf `state`.
Ein bereits gespeicherter Agent behält seinen Spec.

Eine Veröffentlichung, die mangels Sandbox abgelehnt wird, bietet neben dem Grund
eine Korrektur an. **Workspace auf Dateien umstellen** schreibt den Entwurf auf den
Workspace `state` um, speichert ihn und prüft ihn erneut. **Nicht mehr teilen, was
dieser Agent nicht teilen kann** tut dasselbe für eine Teilen-Liste der Delegation,
die eine Capability nennt, die der Agent nicht mehr hat, und streicht daraus auch
`subagents`, das ein Delegat nie erbt. Keine von beiden veröffentlicht: Das bleibt ein eigener Klick. Die Codes kommen in `details.fixes`
der Ablehnung (siehe [Architektur](architecture.md#a-refusal-that-names-a-field)).

## Eine Session, und was sich eine teilt { #a-session-and-what-shares-one }

!!! abstract "Ein Container pro Session, niemals einer für alle"

    Was der Schlüssel einer Session zusammenfasst — Scope, Organisation,
    Backend-Art und Host — ist genau das, was entscheidet, welche Runs sich einen
    Container und ein Verzeichnis teilen.

Eine Session wird über einen Schlüssel identifiziert, den das Backend ableitet, und
dieser Schlüssel entscheidet, was geteilt wird:

```
xc-4f2a91c8-7b3e5d10-9c1f…      backend · scope · organization · host · subject
^^                              `x` a container service, `d` a document; `c` the conversation scope
```

Der **Scope** ist ein Feld des Specs des Agents — `run`, `conversation`, `channel`,
`user` oder `agent`. `conversation`, die übliche Wahl, bedeutet also einen Container
und ein Verzeichnis pro Chat; `agent` bedeutet, dass sich jeder Run dieses Agents
einen teilt.

`user` gehört der angemeldeten Person, also hat ein Run, der für jemanden
einspringt, keinen: Der Besucher eines Widgets und das Auslösen eines Triggers
werden abgewiesen, statt den Workspace des Herausgebers oder des Erstellers zu
bekommen — es sei denn, der Trigger
[läuft als sein Ersteller](concepts.md#unless-its-creator-lets-it-run-as-them).

Der Schlüssel ist auch der **Name** der Session auf dem Host — die Session-ID bei
`sandboxd`, der Name einer Daytona-Sandbox —, also öffnet jeder Run eines Scopes
sie über diesen Namen: Der erste legt sie an, die anderen hängen sich an,
gleichzeitige eingeschlossen, und nichts muss erst die eigene ID eines Anbieters
speichern, bevor der zweite Run sie finden kann.

**Ist eine Session einmal geöffnet, hängt sich ein späterer Run nur noch an sie an.**
Die Workspace-Zeile hält sie fest, wenn der Run endet, der sie geöffnet hat, und der
nächste Run fragt den Host nach dieser Session statt nach dem Namen. Eine Session,
deren Dateien gelöscht wurden — durch `SANDBOXD_WORKSPACE_TTL` entfernt, ein Host neu
aufgesetzt —, wird dem Agenten dann als verloren gemeldet, statt stillschweigend durch
eine leere ersetzt zu werden, in der er weiterarbeiten würde. Die Zeile vergisst sie am
Ende dieses Runs, sodass der nächste Turn eine frische Session beginnt.

Ebenfalls in den Schlüssel eingefaltet: welche **Backend-Art** und welcher **Host**
den Workspace trägt. Ein `state`-Dokument und das Volume eines Containers sind nicht
dieselbe Sache unter verschiedenen Namen, und zwei `sandboxd`-Installationen sind es
ebenso wenig — einen zweiten Host zu registrieren und ihn als Voreinstellung der
Organisation zu markieren verschob früher jeden bestehenden Workspace, ohne dass
jemand ein Spec bearbeitet hätte.

Was einen Tenant vom anderen trennt:

- ein **eigener Container** und ein **eigenes Host-Verzeichnis** pro Session;
- Session-Schlüssel sind von `uuid4` abgeleitet und daher nicht erratbar — das
  lesbare Organisationspräfix dient dem Lesen eines Dashboards, es ist **nicht** die
  Grenze;
- die Organisationsprüfung auf jeder Zeile, die diese Schlüssel erzeugt, was die
  Grenze tatsächlich ist;
- `tenant` (die Id der Organisation), gesendet beim Öffnen der Session, was der
  Service gegen `SANDBOXD_MAX_SESSIONS_PER_TENANT` (10) innerhalb eines Pools von
  `SANDBOXD_MAX_SESSIONS` (20) zählt — eine Organisation kann die Installation also
  nicht einnehmen. Über der Obergrenze lehnt der Service mit `already holds 10 of 10`
  ab.

### Ihre Uhr ist die der Person { #its-clock-is-the-persons }

Ein Sandbox-Image hält UTC. Damit `date`, `datetime.now()` in einem Skript und die
Änderungszeit einer Datei die Zeit der Person zeigen, für die ein Run läuft, bekommt
jeder Befehl, den die Tools des Agents dort ausführen - die Shell, die
Code-Ausführung, der Coding-Agent, der Desktop von Computer Use - `TZ` auf eine
IANA-Zone gesetzt, die beim Start des Runs gewählt wird:

1. die eigene `time_zone` des Agents, wenn sie eine Zone nennt statt `system` oder `user`;
2. die Zone der Person: die, die ihr Browser für diesen Chat gemeldet hat, oder die
   in ihrem Konto gespeicherte;
3. die [`TIMEZONE`](configuration.md) des Deployments, `UTC`, solange ein Operator
   sie nicht setzt.

Die Zone reist mit jedem Befehl, nicht mit dem Container: `sandboxd` nimmt von einem
Client keine Container-Einstellungen an, und eine Session kann Runs für Personen in
verschiedenen Zonen bedienen. Ein Befehl, der `TZ` selbst setzt, behält seine eigene.
Verwendet wird nur ein Name, wie die tz-Datenbank ihn schreibt, denn die Zonendateien
im Container unterscheiden Groß- und Kleinschreibung, und ein unbekanntes `TZ` wird
stillschweigend als UTC gelesen. Der eigene Computer der Person bleibt unberührt; er
hält ihre Zeit ohnehin.

Der [Webbrowser](reference/capabilities.md#browser-automation)
meldet dieselbe Zone, wenn sein eigenes `timezone` leer ist. Einen Browser oder
Desktop, der mit einem privaten Chat offen bleibt, öffnet der Run nicht; er behält
seine eigene Uhr.

## Welche Umgebungen ein Agent anfordern darf { #which-environments-an-agent-may-ask-for }

**Zwei Runtimes werden ausgeliefert, und sie sind in diesem Repository definiert** —
`backend/app/core/catalog/sandbox_runtimes.json`:

|                      | `workbench` — 1,93 GB, in etwa 65 s auf einem warmen Host gebaut                                                                                                |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Gebaut auf           | `python:3.12-slim`                                                                                                                                              |
| Sprachen             | Python 3.12; Node 24.19.0 LTS mit npm 11 und `tsx` für TypeScript                                                                                               |
| Coding Agents        | Claude Code 2.1.288 und Codex 0.160.0, für den [Coding Agent](reference/capabilities.md#coding-agent)                                                           |
| Werkzeuge            | `git`, `curl`, `ripgrep`, `fd`, `jq`, `less`, `procps`, `unzip`, `zip`, `uv`, `pdftotext`/`pdfinfo`                                                             |
| Lesen                | **liteparse** (`lit`) — PDFs und Bilder zu Text oder Markdown, OCR eingeschlossen; `poppler-utils` für den schnellen Weg über die Textebene und eine Seitenzahl |
| Dokumente            | `pypdf`, `python-docx`, `openpyxl`, `python-pptx`, `reportlab`; **LibreOffice** headless für die Konvertierung und die Altformate                               |
| Daten                | `pandas`, `duckdb`, `tabulate`                                                                                                                                  |
| Diagramme und Bilder | `matplotlib` (Agg), `pillow`                                                                                                                                    |
| Web                  | `httpx`, `requests`, `beautifulsoup4`, `lxml`, `markdownify`                                                                                                    |
| Sonstiges            | `pyyaml`                                                                                                                                                        |
| Speicher             | 2 GiB                                                                                                                                                           |
| Netzwerk             | ja                                                                                                                                                              |

|            | `desktop` — für die [Computer-Bedienung](reference/capabilities.md#computer-use)                   |
| ---------- | -------------------------------------------------------------------------------------------------- |
| Gebaut auf | `python:3.12-slim`                                                                                 |
| Desktop    | Xvfb auf Display `:0`, XFCE, Firefox ESR; `xdotool` und `scrot`, die ihn steuern und fotografieren |
| Werkzeuge  | `git`, `curl`, `jq`, `procps`, `unzip`                                                             |
| Speicher   | 2 GiB                                                                                              |
| Netzwerk   | ja, damit der Browser darauf eine Seite öffnen kann                                                |

Zwei statt acht, und der Grund ist `prewarm`: der Service baut beim Start **jeden**
Eintrag seiner Allowlist, acht Aliase sind also acht `pip install`s in einem
Startvorgang, den niemand beobachtet, acht auf dem Host zwischengespeicherte Images,
und ein Agent, der ein PDF lesen soll, bekommt denjenigen Alias, den sein Spec
zufällig benannt hat. `workbench` ist darauf gebaut, die Antwort auf _schreibe und
führe etwas Code aus, lies, was der Nutzer angehängt hat, zeichne es, hole eine
Seite_ zu sein, und sie steht an erster Stelle, ist also das, was ein Agent
bekommt, der keine Runtime nennt.

`desktop` ist das Eine, was `workbench` nicht sein kann: ein Bildschirm, den ein
Agent mit `computer_use` ansehen und anklicken kann. Sein Desktop startet beim
ersten Screenshot des Runs, nicht mit dem Container.

Bis #1040 war dieser Katalog `BUILTIN_RUNTIMES` aus der Sandbox-Bibliothek: fünfzehn
Rezepte, von denen ein von diesem Projekt gestartetes `sandboxd` drei erlaubte. Es
bedeutete außerdem, dass ein Paket zu einem Image hinzuzufügen ein Release einer
Abhängigkeit, ein Versionssprung und ein Pin war.

### Was darin ist, und was absichtlich nicht { #what-is-in-it-and-what-is-deliberately-not }

Gemessen auf `python:3.12-slim` (205 MB), arm64:

- **liteparse kommt aus `pip`, und das ist die ganze Antwort.** Das Wheel ist
  13,8 MB groß, trägt die Rust-Binary und das `lit`-CLI, hat **keine
  Python-Abhängigkeiten** und bringt OCR mit — gemessen mit 1,3 s für ein
  einseitiges PDF mit OCR und 79 ms für ein PNG. `cargo install` (eine
  Rust-Toolchain), das npm-Paket (eine zweite Kopie derselben Binary) und der
  WASM-Build (für Browser) bringen hier also nichts.
- **LibreOffice, mit +683 MB, und es ist das wert.** Es bringt drei Dinge, die
  hier sonst nichts bringt: `lit` kann die Altformate `.doc`, `.xls` und `.ppt`
  lesen, was ein Geschäftsnutzer tatsächlich anhängt; `soffice --headless
--convert-to pdf deck.pptx` rendert ein Deck, das der Agent mit `python-pptx`
  gebaut hat, womit eine Präsentation zu etwas wird, das eine Person öffnen kann;
  und `--convert-to png` macht aus einer Folie ein Bild, das der Agent zurücklesen
  und _ansehen_ kann, denn `read_file` ist hier multimodal. Etwa eine Sekunde pro
  Dokument nach dem ersten. Writer und Calc sind +135 MB von diesen 683 und aus
  einem Grund dabei: eine Office-Konvertierung, die für Präsentationen
  funktionierte und für Dokumente nicht, wäre eine Ausnahme im Produkt und eine
  Ausnahme im Prompt.
- **Es funktioniert nur, weil die Runtime _gebaut_ wird.** LibreOffice legt beim
  ersten Lauf ein Benutzerprofil an, es braucht also ein echtes Konto mit einem
  beschreibbaren Home — das der Builder anlegt, wenn `SANDBOXD_SANDBOX_UID` gesetzt
  ist (`useradd --uid 10001 --create-home`). Führen Sie dasselbe Image als nackte
  uid ohne passwd-Eintrag aus, und jede Konvertierung scheitert mit
  `User installation could not be completed`. Auch deshalb kann eine fertige
  `image`-Runtime nicht einfach LibreOffice ergänzen: die beiden Entscheidungen sind
  eine Entscheidung.
- **Node von nodejs.org, nicht aus apt.** Debians `nodejs npm` ist +398 MB und
  liefert npm 9; das offizielle Tarball ist +239 MB _und_ aktuell — und Node 20, auf
  das dieses Rezept zuerst gepinnt war, ist seit April 2026 End-of-Life. Die
  Architektur wird im Befehl erkannt, denn derselbe Katalog baut auf amd64 und
  arm64.
- **`poppler-utils` (+67 MB) neben liteparse, nicht statt seiner.** `lit` ist der
  bessere Leser — Layout, Tabellen, Markdown — und `pdftotext` der schnellere bei
  einem PDF, das bereits Text hat: ein 120-seitiges Buch in unter einer Sekunde.
  `pdfinfo` ist der eigentliche Grund, weshalb es hier ist, denn eine Seitenzahl in
  Millisekunden ist das, was aus „extrahiere dieses Buch" einen Plan macht.
- **OCR ist der Kostenpunkt, auf den es ankommt, und er ist gemessen.** `lit` führt
  OCR nur auf Seiten ohne Textebene aus, 120 generierte Seiten kosten also den
  Bruchteil einer Sekunde — eine _gescannte_ Seite kostet aber **8,8 s**, ein
  300-seitiger Scan sind also etwa 44 Minuten gegen eine Befehlsobergrenze von 300
  Sekunden: abgebrochen, ohne etwas vorzuweisen. `--target-pages 1-40` begrenzt das
  (drei gescannte Seiten in 1,6 s), und `--no-ocr` auf einem Scan **gelingt und gibt
  179 Bytes zurück** — eine stille, nahezu leere Antwort, was das schlimmere der
  beiden Scheitern ist. Beides steht im Briefing unten, denn genau das ist die
  Anfrage, die ein Nutzer stellt: „fasse dieses Buch zusammen".
- **Kein `build-essential` (+94 MB) und kein `scikit-learn`/`scipy` (~200 MB).**
  Beides ist auf einer Runtime mit Netzwerk ein `uv pip install` entfernt. Sie
  wegzulassen kostet eine einmalige Installation; sie einzubacken bezahlt jeder Host
  bei jedem Start.
- **`requests` neben `httpx` und `tabulate` neben `pandas`**, mit einem halben
  Megabyte zusammen: ein Modell schreibt `import requests` und `df.to_markdown()`
  aus dem Muskelgedächtnis, und keines von beiden ist ein fehlgeschlagenes Skript
  und einen erneuten Versuch wert.
- **`tzdata` und `fonts-dejavu-core`** sind in der apt-Schicht, weil `python:slim`
  keines von beiden hat, `zoneinfo` also eine Exception wirft und
  `PIL.ImageDraw.text` keine Schrift laden kann — beides vorher und nachher
  verifiziert.
- **`env_vars` statt einer Gewohnheit.** `MPLBACKEND=Agg`, `PYTHONUTF8=1`,
  `PYTHONUNBUFFERED=1`, `PYTHONDONTWRITEBYTECODE=1` sind Eigenschaften des Images;
  ein Run, der sich an sie erinnern muss, ist ein Run, der es nicht tun wird.

### Das Modell erfährt all das { #the-model-is-told-all-of-this }

Ein Container nützt einem Agent nichts, der nicht weiß, was darin ist.

Vor #1040 hätte ein Agent, den man um ein Diagramm bat, `import plotly` geschrieben,
und einer, dem man ein PDF reichte, hätte seinen eigenen Extraktor neben das `lit`
geschrieben, das es liest — beide hätten es sonst gelernt, indem sie mitten in der
Anfrage von jemandem scheitern.

**Und es erfährt, wie zu arbeiten ist, nicht nur, was installiert ist.**

Die Anweisung, die ihren Platz verdient, ist die, die nichts anderes lehren kann:
_lesen Sie keine große Datei, um sie zu durchsehen_. Extrahieren Sie sie einmal in
eine Textdatei, `rg -n` für die Stellen, auf die es ankommt, `sed -n '400,460p'`, um
eine zu lesen.

Ein Buch hat Tausende von Zeilen, und eine Antwort braucht Dutzende davon. Ein
Modell, das das Ganze in seinen eigenen Kontext zieht, gibt das Budget des Runs für
Seiten aus, nach denen niemand gefragt hat. Derselbe Absatz trägt die beiden
OCR-Fallen von oben, denn ein gescanntes Buch ist der Ort, an dem beide zugleich
landen.

Jedem Run auf einer Runtime, die dieses Deployment ausliefert, wird deshalb ein
Absatz an seine Instruktionen angehängt: welche Runtime er bekommen hat, die
Paketliste, die `lit`-Zeile, was `soffice` konvertiert, die eine Lücke (kein
C-Compiler), und ob er ein Netzwerk hat.

Er ist **aus dem Katalog komponiert**, nicht daneben geschrieben.
`runtime_briefing` liest die Paketliste aus der Definition, ein zur Datei
hinzugefügtes Paket erreicht den Prompt also in derselben Bearbeitung, in der es das
Image erreicht. Nur was sich nicht ableiten lässt, ist Prosa, in der `briefing`-Liste
des Eintrags.

Zwei Konsequenzen, die man kennen sollte:

- Er wird **pro Run** angehängt, so wie der Prompt einer Channel-Bindung, denn
  welche Runtime ein Run bekommt, wird beim Start des Runs aus dem Spec, der
  Connection und dem Host aufgelöst. Das veröffentlichte Spec bleibt unangetastet.
- Ein Alias, den dieses Deployment **nicht** ausliefert, bekommt keinen Absatz. Ein
  Host, der mit einer eigenen Allowlist gestartet wurde, ist keiner, dessen Images
  wir ehrlich beschreiben können, und ein Prompt, der rät, ist schlimmer als ein
  Prompt, der schweigt.

### Ihn ändern { #changing-it }

```bash
$EDITOR backend/app/core/catalog/sandbox_runtimes.json
make sandbox-runtimes          # writes SANDBOXD_RUNTIMES into all three compose files
docker compose up -d sandboxd  # prewarm rebuilds what the list now names
```

Ein Eintrag hat eine von zwei Formen, nie beide:

```json
{
  "alias": "workbench",
  "description": "What it is for - shown in the connection dialog",
  "base_image": "python:3.12-slim",
  "setup_commands": [
    "apt-get update && apt-get install -y --no-install-recommends git"
  ],
  "packages": ["pillow"],
  "mem_limit": "2g",
  "needs_network": true
}
```

| Feld             |                                                                                                       |
| ---------------- | ----------------------------------------------------------------------------------------------------- |
| `alias`          | Was ein Spec benennt. Kleinschreibung, `[a-z][a-z0-9-]*`                                              |
| `description`    | Gezeigt unter `Default runtime` im Connection-Dialog. Sagen Sie, _wofür_ sie ist                      |
| `image`          | Ein fertiges Image. Startet in der Zeit, die ein Pull braucht, und installiert nichts                 |
| `base_image`     | Einmal bei der ersten Nutzung gebaut und danach zwischengespeichert — die Form, die installieren kann |
| `setup_commands` | Shell zur Build-Zeit, vor den Paketen: eine apt-Schicht, ein Installer                                |
| `packages`       | `pip`, zur Build-Zeit installiert. Braucht ein `base_image`                                           |
| `env_vars`       | In jedem Container auf dieser Runtime gesetzt — `MPLBACKEND`, `PYTHONUTF8`                            |
| `briefing`       | Sätze, die dem Modell gesagt werden und sich nicht aus den obigen Feldern ableiten lassen             |
| `mem_limit`      | Dockers eigene Syntax (`2g`). Fehlt er, gilt `SANDBOXD_MEM_LIMIT`                                     |
| `needs_network`  | Ob eine **Session** darauf ein Netzwerk bekommt. Ein Build hat immer eines                            |

Vier Dinge, die die Datei Sie nicht falsch machen lässt, oder die zubeißen, wenn Sie
diesen Abschnitt überspringen:

- **`image` und `base_image` schließen einander aus**, und eine `packages`- oder
  `setup_commands`-Liste an einem `image`-Eintrag wird beim Import abgelehnt.
  Angenommen, wäre das eine Runtime, deren Pakete im Katalog stehen, in der
  Compose-Datei stehen und nicht im Container sind.
- **Der erste Eintrag ist die Voreinstellung** für einen Agent, dessen Spec keine
  Runtime benennt, die Reihenfolge der Datei ist also tragend.
- **`network_mode` wird nicht vererbt.** `SANDBOXD_NETWORK_MODE` gilt für den
  gesamten Service und jede ausgelieferte Compose-Datei setzt es auf `none`, ein
  Eintrag, der zur Laufzeit etwas installiert, braucht also ein eigenes Netzwerk.
  `needs_network` ist diese Entscheidung, einmal dort getroffen, wo die Pakete sind,
  statt pro Compose-Datei erinnert; übersehen, ist das Scheitern ein Agent, dessen
  `uv pip install` in einen Timeout läuft.
- **Ein fehlerhafter Eintrag stoppt das Deployment**, absichtlich — der Katalog wird
  beim Import validiert und nicht bei der ersten Nutzung, denn eine Auswahl mit einem
  Loch darin wird von einem Nutzer entdeckt.

### Warum der Wert auch in den Compose-Dateien steht { #why-the-value-is-also-in-the-compose-files }

`SANDBOXD_RUNTIMES` ist der **einzige** Kanal, auf dem der Service Runtimes annimmt.
Eine Compose-Datei kann keinen Befehl aufrufen, der Wert dort ist also eine
generierte Kopie, und die einzige Frage, die zu beantworten sich lohnt, ist, ob sie
auseinanderlaufen kann: `backend/tests/test_sandbox_runtime_catalog.py` schlägt fehl,
wenn eine das getan hat, benennt die Datei und sagt Ihnen, dass Sie
`make sandbox-runtimes` ausführen sollen.

Generiert _in_ eine versionierte Datei, statt beim Start aus einer Nebendatei
gelesen zu werden, denn `docker compose up` muss funktionieren, ohne vorher etwas zu
generieren — die Alternative ist ein Deployment, das stillschweigend die eigene
Standard-Allowlist der Bibliothek übernimmt.

Und es ist kein Formular im Produkt. `PUT /policy` ändert Obergrenzen und
Lebensdauern zur Laufzeit und lehnt die _Zusammensetzung_ dieser Liste absichtlich
ab, ebenso `network_mode`, `oci_runtime`, `sandbox_uid`, `work_dir` und
`persist_containers`: ein Image zu benennen ist eine Entscheidung über Isolation, und
der Service-Token wird von einer Anwendung gehalten und nicht von demjenigen, der den
Host betreibt. Die Liste zu ändern ist ein Neustart.

### Zwei Listen im Produkt, die verschiedene Fragen beantworten { #two-lists-in-the-product-answering-different-questions }

Das `Default runtime` des **Connection-Dialogs** bietet diesen Katalog an — das, was
die Compose-Dateien dem Service gegeben haben — befüllt, bevor irgendein Host gefragt
wurde, und markiert, sobald einer geantwortet hat. Das `Runtime` des **Agent
Builders** bietet an, was der Service auf dieser Connection _tatsächlich_ erlaubt,
live von ihm gelesen, ein Alias, den er benennt, ist also einer, den der nächste
Tool-Aufruf annimmt. Wo die beiden uneins sind, hat die zweite recht: ein Host kann
mit einer anderen Allowlist gestartet worden sein, und ein Deployment, das eine
eigene generiert hat, ist genau der Fall, den man nicht fallen lassen sollte.

**Deshalb wird der Host gefragt, bevor die Connection gespeichert wird, und deshalb
kann der Service, den `make dev` startet, ganz ohne Schlüssel gefragt werden.**

Diesen einen hinzuzufügen ist der häufigste Weg durch den Dialog, und er benennt bis
zur Absendung keinen Vault-Schlüssel — es gab also nichts, womit man hätte testen
können, und ein veralteter lokaler Service konnte mit einer Default-Runtime
registriert werden, die sein erster Tool-Aufruf ablehnt.

!!! danger "Ein Probe-Aufruf ohne Schlüssel fällt nur bei zwei Adressen auf `SANDBOXD_TOKEN` zurück"

    Den beiden, die die eigene Compose-Datei dieses Projekts verwendet. Dieser Token
    startet Container auf jedem Host, der ihn annimmt, und ein Probe-Aufruf darf
    niemals ein Weg sein, ihn irgendwohin Neues zu schicken.

Jede andere Adresse wird mit einem Schlüssel aus dem Vault gefragt, und nur dann,
wenn ein Betreiber die Schaltfläche drückt.

## Wann ein Container erscheint { #when-a-container-appears }

**Bei der ersten Workspace-Operation: einem Tool, das der Agent dort aufruft, oder
einer angehängten Datei, die in den Workspace gelegt wird.** Die Skills des Agents
werden in diesem Moment in den Workspace geschrieben, kurz bevor die Operation
läuft, und nicht schon, während der Run vorbereitet wird. Ein Zug, der den Sandbox
nie benutzt, öffnet also keine Session und startet keinen Container. Ein Zug, der
ihn benutzt, findet die Skills bereits auf der Platte. In einer Session-Liste kann
trotzdem ein Sandbox stehen, dessen Aktivitätslog nur Schreibvorgänge enthält: einer,
in den eine Datei gelegt wurde und der danach unbenutzt blieb.

## Was in einem getan wurde, und wo dieser Nachweis liegt { #what-was-done-in-one-and-where-that-record-lives }

**In der eigenen Tabelle dieser Plattform, `sandbox_operations` — nicht im Service.**

Der Service führt ein eigenes Aktivitätslog, und das ist ein Ringpuffer mit 200
Einträgen im Speicher dieses Prozesses. Was er verworfen hat, konnte nicht abgefragt
werden, eine Unterhaltung, in der den ganzen Tag gearbeitet wurde, hatte ihren
Vormittag verloren, und `sandboxd` neu zu starten verlor jedes Log auf dem Host.
Nichts außerhalb dieses Prozesses hat die Einträge je gesehen (#1061).

Jeder Workspace-Aufruf geht ohnehin durch diese Anwendung — der Run ruft uns auf, wir
rufen den Service auf — der Nachweis ist also unserer.

`RecordingWorkspace` umhüllt den Workspace, in dem der Run arbeitet, weshalb ein
neuntes Tool hinzuzufügen das Aufzeichnen nicht vergessen kann. Aufgezeichnet wird,
was die Sandbox erreicht hat — `read`, `write`, `ls_info`, `mkdir`, `remove` und
`execute` —, sodass ein Tool, das aus mehreren Operationen besteht, als jede davon
erscheint: ein `edit_file` ist ein `read` und ein `write`, ein `glob` oder `grep`
das `execute` des `find` oder `grep`, das es ausgeführt hat. `exists` und `stat`
sind Fragen und keine Operationen, und ein Log voll davon würde die
Schreibvorgänge begraben, wegen derer jemand gekommen ist.

Er trägt zwei Tatsachen, die der Service nie tragen konnte, und es sind die beiden,
nach denen ein Audit tatsächlich fragt: **welcher Agent, und welcher Run**. Beide
sind beim Löschen `SET NULL`, denn der Nachweis dessen, was geschehen ist, muss den
Agent überleben, der danach gelöscht wurde.

!!! warning "Ein Pfad, nie eine Nutzlast"

    `write` zeichnet den Pfad auf und dass es gelungen ist. `execute` zeichnet den
    Befehl auf und nie dessen Ausgabe — ein Exit ungleich null wird als Fehlschlag
    mit seinem numerischen Status aufgezeichnet (`exit 2`), die eine sichere
    Tatsache über einen fehlgeschlagenen Befehl. `read` zeichnet den Pfad und eine
    Byte-Anzahl auf.

    Diese Zeilen sind für jeden lesbar, der den Sandbox sehen kann, ein Log mit
    Inhalten wäre also eine Möglichkeit, die Arbeit eines Agents zu *lesen*, statt
    ein Audit darüber — dieselbe Linie, die der Service zieht, hier erneut gezogen.

    Die eine Zeile über den Ausgang wird von uns geschrieben, nie von unten zitiert:
    die Meldung einer Shell *ist* die Ausgabe des Befehls (#423).

Zeilen landen, wenn die Transaktion des Runs committet, denn sie werden in die eigene
Session des Runs geschrieben und nicht über eine Verbindung pro Tool-Aufruf. Die
Operationen eines Zuges erscheinen also gemeinsam, etwa eine Sekunde nach dem Ende
des Zuges.

Der Live-Ticker der Dashboard-Zeile liest aus genau diesem Grund weiterhin den Puffer
des Services: er antwortet mitten im Zug, wo der Nachweis eine Woche später antwortet.

`GET /api/v1/sandbox-connections/operations` blättert darin, und seine Filter grenzen
die **Abfrage** ein: die Suche des Dialogs, sein Operationsfilter und sein Schalter
für „nur fehlgeschlagene" sind Requests, ein Pager über dreihundert Operationen hat
also etwas, wohin er blättern kann.

## Wann ein Build bezahlt wird { #when-a-build-is-paid-for }

`prewarm` ist an, die Allowlist wird also **beim Start des Services** im Hintergrund
geholt und gebaut, statt in der ersten Anfrage von jemandem — ein Build sind zehn
Sekunden und mehr. Images werden zwischengespeichert, ein Host zahlt also einmal.

Ein Deployment baut sie noch früher. `scripts/deploy.sh` führt das
`python -m pydantic_ai_backends.remote.prepare` der Bibliothek in einem einmaligen
Container des neuen sandboxd-Images aus, bevor der alte Dienst ersetzt wird. Ein
Release, das eine Runtime ändert, bezahlt den Build also, während der alte Dienst
noch bedient. Vorher wartete am 18.10.2026 der erste Chat mit Sandbox nach einem
solchen Release minutenlang, und jede Session-Anfrage bekam 409, bis der Build
fertig war. Ein fehlgeschlagener Build wird dort dreimal versucht und beim Start
zweimal. Eine Runtime, die danach noch nicht gebaut ist, wird wie bisher bei
Bedarf gebaut, und das Deploy-Log nennt sie.

Solange eine Session auf einen solchen Build wartet, sagt der Chat das über dem
Eingabefeld: „Die Sandbox wird vorbereitet“. Das Öffnen wartet bis zu zehn Minuten
darauf, nicht die 30 Sekunden einer gewöhnlichen Anfrage.

Was zu warten bleibt: eine Runtime, die das Deployment nicht vorbereiten konnte,
und ein Host, dessen Image-Cache geleert wurde.
`SANDBOXD_PERSIST_CONTAINERS: true` beseitigt dann den größten Teil des Rests — eine
geschlossene Session behält ihren Container, die nächste Session auf diesem Workspace
startet also ohne Build und mit allem, was der Agent beim letzten Mal installiert
hat, weiterhin installiert.

## Isolation, schlicht gesagt { #isolation-plainly }

Was hält:

- der Sandbox kann den Docker-Socket nicht sehen; nur `sandboxd` kann das;
- überhaupt kein Netzwerk, sofern die Runtime nicht eines anfordert, und beide
  ausgelieferten Runtimes tun das;
- 2 CPUs, 512 Prozesse und ein 64 MiB großes `tmpfs` unter `/tmp` pro Sandbox, dazu
  `SANDBOXD_EXECUTE_TIMEOUT` (300 s) auf jedem Befehl und `SANDBOXD_MAX_READ_BYTES`
  (100 MiB mit Compose) auf jedem Lesevorgang;
- `SANDBOXD_SANDBOX_UID: 10001` — ein Sandbox läuft als unprivilegierter Nutzer und
  nicht als root, und jede Datei, die ein Agent schreibt, gehört auf dem Host dieser
  uid. Sie **muss die eigene uid des Services sein**: das Öffnen einer Session führt
  ein `chown` des Workspace auf diesen Nutzer aus, und ein unprivilegiertes
  `sandboxd` kann das nur für sich selbst tun, eine andere Nummer scheitert also bei
  der ersten Session statt beim Start. Sie gilt für eine Runtime, die dieses
  Deployment _baut_ — ein fertiges Image hat kein solches Konto und kein Virtualenv,
  ein Agent darin könnte also nichts installieren.

Was bleibt, ausgesprochen statt angedeutet:

1. **Der Service-Token ist root-äquivalent.** Siehe oben.
2. **Aus dem Container auszubrechen heißt, auf den Host auszubrechen.** Gewöhnliches
   `runc`; `oci_runtime` kann ein gesandboxtes benennen (gVisors `runsc`), wo ein
   Deployment diesen Handel will.
3. **Eine Runtime mit Netzwerk kann auf dem Host veröffentlichte Ports erreichen.**
   `docker-compose.yml` veröffentlicht Postgres und Redis für die lokale Entwicklung,
   mit `postgres/postgres`; `docker-compose-prod.yml` veröffentlicht keines von
   beiden.

!!! warning "Ein Laptop-Vorbehalt, aber prüfen Sie ihn, bevor Sie die lokale Compose-Datei kopieren"

    `docker-compose.yml` veröffentlicht Postgres und Redis mit `postgres/postgres`,
    und beide ausgelieferten Runtimes haben ein Netzwerk. Auf einem geteilten
    Host ist das aus einem Sandbox heraus erreichbar; `docker-compose-prod.yml`
    veröffentlicht keines von beiden.

## Was der Dateibrowser zeigt, und was er auslässt { #what-the-file-browser-shows-and-what-it-leaves-out }

**Dokumente** (Documents, `/documents`) listet auf, was ein Agent **für eine Person** aufbewahrt, was nicht
dieselbe Menge ist wie das, was auf dem Volume liegt. Drei Präfixe fallen aus jeder
Auflistung, die eine Person liest - der Liste aller Dateien, den Dateien eines
Ordners, dem Panel einer Unterhaltung und den Dateizahlen:

- `skills/` — der Rumpf eines Skills und seine Ressourcen, geschrieben zu Beginn
  jedes Runs, der sowohl Skills als auch einen Workspace hat. Sie werden dort
  gebraucht: eine Ressource ist ein Skript, das die Shell ausführt, und
  `collect_changes` bildet aus diesen Dateien einen Vorschlag, den jemand annimmt.
  Sie wurden einmal entfernt, weil die Auflistung größtenteils aus ihnen bestand, was
  die richtige Beschwerde über die falsche Sache war (#1064).
- das Spill-Verzeichnis — wohin die überlaufende Ausgabe eines Tools geschrieben
  wurde.
- `.agenticos/` — die Ereignisse einer Coding-Aufgabe und die Sitzung, die die
  nächste fortsetzt.

Ebenso die Ordner, die eine Toolchain füllt, wo immer sie liegen: `.venv`, `venv`,
`node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`,
`.tox`, `.git`, `.next` und `.cache`. Ein Coding Agent, der eine FastAPI-App
aufsetzte, brachte tausend davon auf die Seite, zwischen das Dutzend Dateien, das
er schrieb.

Eine Zählung muss sie ebenfalls weglassen, sonst ist ein Workspace, der vier Dateien
meldet, während eine sichtbar ist, eine Zahl, die niemand prüfen kann.
**Alle Dateien** gruppiert, was übrig bleibt, nach dem Workspace, der es hält,
das neueste zuerst, unter der Unterhaltung, zu der es gehört: lose Dateien und
Anhänge als Zeilen, jeder Ordner der obersten Ebene als eine Zeile mit seinen
ersten Dateien, und ein Link zum Ordner für den Rest. Die neuesten Dateien stehen
als Vorschau über den Gruppen, und eine Suche listet ihre Treffer flach.

### Wessen Workspace es ist, und wer ihn sonst sehen kann { #whose-workspace-it-is-and-who-else-can-see-it }

Zwei Antworten, und die Tabelle trägt beide.

`access_label` ist der **Scope** in Worten — „jeder, der mit diesem Agent spricht",
„wer in dieser Unterhaltung ist". Es benennt niemanden, was genau die Frage ist, die
ein Betreiber zu einem agent-scoped Workspace hat, den sich sechs Personen teilen.

Die Zeile trägt deshalb auch `owner_name`: die E-Mail eines Kontos, oder die
Plattform-Id eines Owners, der über einen Channel kam und hier kein Konto hat. Es
wird als Wort gezeichnet und nie als Link, denn die Hälfte davon sind keine Konten,
auf die man verlinken könnte. Und es ist für jeden Scope außer `user` null, der als
einziger überhaupt einen Owner festhält — drei der vier haben ehrlicherweise keinen,
und die Spalte sagt das, statt den Scope zu wiederholen.

### Eine Datei sagt, wer sie dort abgelegt hat { #a-file-says-who-put-it-there }

`uploads/` ist der Ort, an dem ein Anhang landet, ein Pfad darunter ist also eine
Datei, **die eine Person angehängt hat**, und alles andere ist die eigene Arbeit des
Agents. Es wird als Filter angeboten und auf der Kachel gesagt.

Es ist das einzige verfügbare Signal: ein Host hält keinen Urheber fest, und das
State-Dokument tut es ebenso wenig. Seine Grenze folgt daraus — ein Agent, der selbst
in `uploads/` schreibt, ist von einer Person nicht zu unterscheiden, und nichts hält
ihn davon ab.

### Einen Container aufzulisten kostet Roundtrips, deshalb sind zwei Dinge begrenzt { #listing-a-container-costs-round-trips-so-two-things-are-bounded }

Das `ls` des Archivs liest ein Verzeichnis, die Auflistung fragt den Host deshalb
nach seinem `tree`: eine Anfrage, in die Breite zuerst auf der eigenen Platte des
Hosts durchlaufen, höchstens sechs Ebenen tief, mit Halt bei 2.000 Einträgen — denn
ein Host, der ein `node_modules` hält, darf aus einem Workspace nicht zehntausend
Zeilen machen.

**Beide Grenzen werden gemeldet.** Die Seite eines Workspace sagt klar, dass dies
nicht jede Datei ist, denn ein Baum, der ohne Ankündigung aufhört, ist einer, den
jemand als alles liest, was der Agent aufbewahrt.

Ein Verzeichnis, das nicht antwortet, wird übersprungen, und die Auflistung meldet
sich als unvollständig. Nur wenn die
_Wurzel_ sich weigert, wird der Workspace unlesbar, denn ein Ordner, den der Agent
weg-chmodet hat, ist kein Host, den niemand lesen kann.

Und das Vorschaubild eines Bildes ist ein `read_bytes` für diese Datei: die Endung
und die Größe werden am Auflistungseintrag geprüft, bevor irgendetwas geholt wird,
und ein Request zeichnet höchstens 24. Darüber hinaus behält eine Kachel das Glyph.

Ein _gespeicherter_ Workspace zahlt keines von beidem — seine Dateien und deren Bytes
sind eine Spalte der Zeile, die die Auflistung ohnehin gelesen hat.

Das **Dateien**-Panel (Files) im Chat und die eigene Liste eines Workspace zeichnen ihre
Kacheln wie **Alle Dateien** (All files): die ersten Zeilen einer gespeicherten Textdatei und
ein Bild als Vorschau innerhalb derselben Grenze.

### Einen Ordner als Zip herunterladen { #downloading-a-folder-as-a-zip }

Der Bereich **Dateien** im Chat hat **Als .zip herunterladen** für den ganzen
Workspace und an jedem Ordner eine Download-Schaltfläche. Beide rufen
`GET /api/v1/conversations/{id}/workspace/archive?path=<folder>` auf (ein leerer
`path` ist der ganze Workspace), autorisiert wie `/workspace/raw`: durch das Lesen
des Gesprächs. Eine Person, mit der der Chat geteilt wurde, kann also einen Ordner
daraus herunterladen, und sonst niemand.

Das Zip enthält, was der Bereich zeigt. Die oben genannten Präfixe und
Werkzeugordner (`.git`, `node_modules`, `.venv`, ...) bleiben draußen. Die
Auflistung für ein Zip reicht 64 Ebenen tief statt sechs, weil ein Repository
tiefer ist als eine Seite voller Kacheln, und fragt den Host nach bis zu 100.000
Einträgen, weil der Host auch die ausgeblendeten Ordner auflistet. Die Dateien
liegen unter einem obersten Ordner, der wie der heruntergeladene Ordner heißt.

Ordner sind eigene Einträge, also ist auch ein leerer Ordner im Zip, etwa einer aus
einem angehängten Archiv. Ein leerer Ordner, allein heruntergeladen, ist ein Zip mit
genau diesem Ordner, kein 404: Das Panel zeigt ihn, also liefert der Download, was
gezeigt wurde. Ein Ordner, den das Panel nicht zeigt, ist ein 404.

Ein Backslash, ein `%` oder ein Steuerzeichen im Namen einer Datei wird im Zip
prozentkodiert (`a\b` wird zu `a%5Cb`), weil ein Entpacker unter Windows einen
Backslash als Ordnertrenner liest.

Sie wird vollständig aufgelistet, bevor das erste Byte gesendet wird. Ein Ordner mit
mehr als `WORKSPACE_ARCHIVE_MAX_ENTRIES` Einträgen (Dateien und Ordner, der oberste
Ordner eingeschlossen, gezählt wie bei einem angehängten Archiv) oder mehr als
`WORKSPACE_ARCHIVE_MAX_BYTES`, oder einer, den der Host nicht vollständig auflisten
konnte, wird mit 413 abgelehnt; ein Zip, dem stillschweigend Dateien fehlen, wäre
schlimmer. Danach werden die Dateien einzeln gelesen und gestreamt.

Eine Datei, die sich nach dem Start des Downloads nicht lesen lässt, wird
ausgelassen und mit dem Grund, den der Host nennt, in einer `NOT-INCLUDED.txt` im
obersten Ordner des Zips genannt (`_NOT-INCLUDED.txt`, wenn der Ordner eine Datei
dieses Namens hat). Das ist eine Datei, die seit der Auflistung gelöscht wurde, oder
eine, die größer ist als die eigene Lesegrenze des Hosts (`SANDBOXD_MAX_READ_BYTES`,
standardmäßig 100 MiB mit Compose). Antwortet der Host nicht mehr oder wachsen die Dateien nach
der Auflistung über die Byte-Grenze, bricht der Stream ab, und der Download ist
unvollständig und lässt sich nicht öffnen.

Ein Ordner auf diesem Computer, in der Desktop-App, hat keine solche Schaltfläche:
Er ist bereits ein Ordner auf diesem Computer.

Archive gehen auch den anderen Weg: Ein an einen Chat angehängtes `.zip` oder
`.tar.gz` wird nach `uploads/` entpackt — siehe [Archive](file-processing.md#archives).

## Live-Vorschau für Apps { #live-app-previews }

Ein Agent, der eine Web-App baut, kann sie laufend zeigen, im Tab
**Vorschau (Preview)** neben dem Chat, und die Person kann sie dort benutzen,
während der Agent weiter daran arbeitet. Der Agent startet den
Entwicklungsserver mit `execute`, losgelöst im Hintergrund, und ruft dann
`open_preview` mit dem Port auf. Der Tab folgt dem Server: Eine Änderung, die
der Entwicklungsserver neu lädt, lädt auch die Vorschau neu.

Sie ist dreifach ausgeschaltet, und alle drei müssen eingeschaltet sein:

- Das Deployment setzt `SANDBOX_PREVIEW_BASE_URL`, eine Site mit einem
  Wildcard-Host; siehe [Konfiguration](configuration.md#agent-workspaces).
- `sandboxd` läuft mit `SANDBOXD_PREVIEWS_ENABLED=true`. Dort ist es
  standardmäßig aus, und `sandboxd` lehnt jede Vorschau ab, bis es gesetzt ist.
- Das Sandbox-Binding des Agenten schaltet **Live-Vorschau für Apps
  (Live app previews)** (`dev_server_preview`) ein. Die Veröffentlichung lehnt
  es auf dem `state`-Backend und auf einem Deployment ohne die Einstellung ab.

!!! warning "Auch der Sandbox-Dienst muss Vorschauen unterstützen"

    Das Vorschau-Relay ist eine Funktion von `sandboxd`, und das `sandboxd`, mit
    dem dieses Release ausgeliefert wird, hat sie noch nicht. Bis es sie hat,
    sagt `open_preview` dem Agenten, dass Vorschauen auf diesem Sandbox-Dienst
    nicht verfügbar sind, und der Agent erklärt der Person stattdessen, wie sie
    die App startet. Daytona-, E2B- und boxd-Verbindungen werden nicht
    unterstützt.

**Wo eine Vorschau funktioniert.** Nur im Webchat, in einem Gespräch mit einem
eigenen Container: ein `service`-Workspace mit Scope `conversation`, außerhalb
eines Projekts, kein isolierter Run. Überall sonst erfährt der Agent, dass
Vorschauen nur im Webchat angezeigt werden. Pro Sandbox eines Gesprächs ist eine
Vorschau offen. Eine weitere zu öffnen ersetzt die erste, sobald `sandboxd` den
neuen Port angenommen hat; ein Port, den es nicht bedient, lässt die offene
Vorschau, wie sie ist, und der Agent erfährt, welche Ports es bedient. Eine
Vorschau bleibt `SANDBOX_PREVIEW_TTL_SECONDS` lang offen, standardmäßig eine
Stunde, und endet früher, wenn die Sandbox stoppt oder in den Ruhezustand geht
oder jemand sie im Tab schließt. Ein Entwicklungsserver, der nicht mehr
lauscht, erscheint als Fehler, und der Tab zeigt die App wieder, sobald der
Server auf seinem Port antwortet.

**Wer sie sieht.** Personen, die in diesem Gespräch einen Zug machen können und
an der Konsole angemeldet sind. Der Tab hält nie die Session der Konsole: Er
bekommt einen Link, der eine Minute gilt und den der Vorschau-Host gegen ein
eigenes Cookie tauscht, gültig auf genau diesem einen Host. Jede Anfrage mit
diesem Cookie prüft erneut, dass die Person noch Mitglied mit einer aktiven
Anmeldung ist und das Gespräch noch hat und dass die Vorschau noch offen ist.
Eine positive Prüfung wird fünf Sekunden lang wiederverwendet, weil der erste
Ladevorgang eines Entwicklungsservers Hunderte Anfragen umfasst. Eine Anfrage,
die noch läuft, wird alle 30 Sekunden erneut geprüft: eine, die auf eine
langsame erste Kompilierung wartet, eine Antwort, die noch fließt, etwa ein
Event-Stream, und ein offener WebSocket. Geht der Zugang verloren, bevor die App
antwortet, erscheint eine Seite; danach wird die Antwort abgebrochen. Ein
API-Schlüssel kann keine Vorschau öffnen, und eine Impersonation-Session kann
keine öffnen, auflisten oder schließen.

**Was die App bekommt und was nicht.** Jede Vorschau hat einen eigenen Host auf
der Vorschau-Site, und diese Site liegt auf einer anderen registrierbaren
Domain als die Konsole, sodass kein Cookie der Konsole eine Vorschau erreicht.
Das eigene Anmelde-Cookie der Vorschau gilt nur auf ihrem einen Host. Die
Vorschauen teilen sich aber eine Site: Das Skript einer Seite kann ein Cookie
für die ganze Vorschau-Site setzen, das andere Vorschauen dann bekommen, also
sollte eine App keine Geheimnisse in ihren Cookies halten.

Bevor eine Anfrage den Entwicklungsserver erreicht, nimmt die API ihr eigenes
Cookie aus `Cookie`, sodass die App nur die Cookies zurückbekommt, die sie
selbst gesetzt hat. Sie entfernt `Authorization`, den API-Key-Header und alles,
was an `sandboxd` adressiert ist, und sendet `Origin` als
`http://localhost:<port>`, die Adresse, die die App als ihren Host bekommt,
sodass ein Framework, das beide vergleicht, ein abgeschicktes Formular annimmt.
Ein WebSocket bekommt dieselben Cookies und denselben `Origin`.

Die API lehnt eine
Anfrage oder einen WebSocket ab, den die Seite einer anderen Site gestartet hat.
Eine Seite, die keinen Referrer sendet, sendet mit ihren Formularen
`Origin: null`; der Header `Sec-Fetch-Site` des Browsers, den keine Seite setzen
kann, unterscheidet die Formulare der Vorschau selbst, die durchgehen, von denen
einer anderen Site.

Aus der Antwort entfernt sie Cookies, die für eine weitere Domain gesetzt sind,
lehnt eine Weiterleitung auf eine andere Site ab, markiert die Antwort als
`private` und entfernt Cache-Header, die nur für ein CDN gedacht sind, etwa
`CDN-Cache-Control` und `Surrogate-Control`, sodass ein geteilter Cache nichts
davon speichert. Die App kann nur von der Konsole eingebettet werden.

**Grenzen.** Ein Anfragekörper oder eine WebSocket-Nachricht hat höchstens
8 MiB, die Anfrage-Header 16 KiB. Ein API-Prozess leitet 16 Anfragen und
WebSockets einer Vorschau gleichzeitig weiter; weitere warten bis zu 15 Sekunden
auf ihren Platz und bekommen dann 429 mit `Retry-After` oder ein Schließen des
WebSockets mit Code 1013. Sobald der Anfragekörper gesendet ist, hat die App
120 Sekunden, um mit einer Antwort zu beginnen. Eine Antwort oder ein Upload, der abbricht, wird
abgebrochen und nicht beendet, sodass keine Seite eine halbe Datei für eine
ganze hält.

## Wie lange irgendetwas überlebt { #how-long-anything-survives }

Dateien liegen auf dem Host, unter
`{SANDBOXD_WORKSPACE_ROOT}/{session_id}/workspace` —
`/tmp/agenticos-sandbox-workspaces` lokal, `/var/lib/agenticos/sandbox-workspaces`
auf dem Dev-Server und in der Produktion. Dieser Bind Mount ist auch das, was das
Files-Panel des Produkts möglich macht: einen Workspace zu lesen startet nie einen
Container.

|                                      | Einstellung                                | Was geschieht                                                                                                                  |
| ------------------------------------ | ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------ |
| Eine untätige Session                | `SANDBOXD_IDLE_TIMEOUT` 1800 s             | Der Container wird geschlossen und abgeräumt. **Die Dateien bleiben**                                                          |
| Ein gestoppter Container             | `SANDBOXD_CONTAINER_TTL` 86400 s           | Was die Session installiert hat — der Build, die Wheels, `node_modules` — wird zurückgeholt. Der Workspace bleibt unangetastet |
| Das Workspace-Verzeichnis            | `SANDBOXD_WORKSPACE_TTL` **nicht gesetzt** | **Unbegrenzt** aufbewahrt                                                                                                      |
| Der Nachweis dessen, was getan wurde | `OPERATION_RETENTION_DAYS` 30              | Der tägliche `sandbox-log-sweep` löscht die Zeilen. Die Dateien bleiben unangetastet                                           |

Die letzte Zeile ist die Voreinstellung der Bibliothek und sie ist Absicht — die
Notizen und Skripte sind die Arbeit, und der Nutzer eines Agents erwartet sie nächste
Woche.

!!! info "Der Plattenverbrauch wächst nur"

    Nichts räumt einen Workspace ab, dessen Unterhaltung niemand mehr öffnen wird.
    Setzen Sie `SANDBOXD_WORKSPACE_TTL` auf das, was Ihre Aufbewahrungsrichtlinie
    sagt, und die Dateien, die älter sind, verschwinden.

`/tmp` wird auf einem Laptop von einem Neustart geleert; `/var/lib` nicht.

Eine Unterhaltung zu löschen räumt ihren Workspace über das Produkt ab, hier geht es
also um das, was niemand löscht, und nicht darum, was sie tun.

Dieses Aufräumen hängt nicht davon ab, ob der Anbieter gerade antwortet. Das
Löschen schreibt in derselben Transaktion einen Grabstein für jede entfernte
Sandbox, und ein Destroy entfernt ihn, sobald der Anbieter ihn bestätigt. Ist der
Sandbox-Host down, wird ein Daytona-Schlüssel abgelehnt oder startet der Worker
dazwischen neu, versucht es der Sweep `sandbox-destroy-retry` des Workers erneut.
Die Pause verdoppelt sich jedes Mal, von 2 Minuten bis 6 Stunden, bis der Destroy
gelingt. Hinter einer Daytona-Sandbox steht keine TTL, also beendet nur das sie.

Auch eine abgeschaltete Verbindung bekommt ihre Sandboxes entfernt, denn
Abschalten stoppt neue Arbeit, nicht die Rechnung. Eine Verbindung mit
verbliebenen Tombstones lässt sich nicht löschen: Die Tombstones gingen mit ihr,
und sie sind die einzige Aufzeichnung dessen, was beim Anbieter noch läuft. Kann
der Sweep nie gelingen, weil die Zugangsdaten der Verbindung gelöscht oder
widerrufen wurden, lösche die Sandboxes in der Konsole des Anbieters. Lösche dann
die Verbindung erneut und bestätige das: Ihre Tombstones werden vergessen, und
ihre Anzahl landet im Audit-Log.

## Jenseits von sandboxd { #beyond-sandboxd }

Zwei weitere Orte, an denen die Sandbox-Werkzeuge eines Runs arbeiten können - mit
denselben Werkzeugen und ohne die Abschottung von oben.

**Eine E2B-Verbindung.** Eine Sandbox-Verbindung der Art `e2b` betreibt Sandboxes
auf dem eigenen [E2B](https://e2b.dev)-Konto der Organisation: Ihr API-Schlüssel
ist das Vault-Secret der Verbindung, und die Standard-Runtime der Verbindung nennt
eine E2B-Vorlage - leer für die Standardvorlage von E2B, `desktop` für die
Vorlage, die Computer Use steuert. Jedes Anlegen, Verbinden und Zerstören geschieht
mit diesem Schlüssel, nie mit einem `E2B_API_KEY`, den der Prozess des Deployments
zufällig hat, also laufen die Sandboxes jeder Organisation auf ihrem eigenen Konto
und werden dort abgerechnet. Eine Sandbox wird am Ende ihrer Stunde pausiert statt
beendet, damit ein länger gültiger Workspace seine Dateien behält, und der
Zerstörungs-Sweep beendet sie wie eine Daytona-Sandbox.

**Eine OpenSandbox-Verbindung.** Wähle `opensandbox` unter **Einstellungen → Sandboxes → Verbindungen**, trage die vom Backend erreichbare Server-URL ein, wähle dessen API-Schlüssel im Tresor, [für diese URL gespeichert](secrets.md#where-a-key-may-be-sent), und ein Image wie `python:3.12-slim`. Das Image benötigt eine POSIX-Shell und grundlegende Dateitools. Der Server wird separat betrieben; Docker und Kubernetes werden unterstützt. Siehe die [OpenSandbox-Serverkonfiguration](https://open-sandbox.ai/getting-started/configuration). Verwende server/execd `release-1.2.0` oder spätere kompatible Versionen; execd benötigt mindestens 1.1.1 für Befehlsausgaben. AgenticOS nutzt SDK 1.2 ohne Wiederholung von Befehlen oder Erstellung.

**Server und Image testen** erstellt eine temporäre Sandbox, prüft die Shell und entfernt sie. Dieser ausdrückliche Test kann das Image herunterladen und Kapazität nutzen; das Öffnen des Formulars erstellt nichts. Veröffentliche einen Agenten mit der vorhandenen Sandbox-Fähigkeit auf dieser Verbindung. Datei- und Shell-Werkzeuge sowie Freigabebereiche bleiben verfügbar. Der Image-Standard der Verbindung erlaubt 512 Zeichen, der optionale Runtime-Override eines Agenten weiterhin 64.

Optionaler **Secure Access** benötigt das Kubernetes-Ingress-Gateway von OpenSandbox. Docker lehnt diesen Modus ab. Er gilt für neue Arbeitsbereiche; eine Änderung erstellt vorhandene Dateien nie neu. Setze den Arbeitsbereich ausdrücklich zurück oder verschiebe ihn, um seinen Modus zu ändern. AgenticOS nutzt immer den authentifizierten API-Server-Proxy. Das schützt Endpunktzugriff, nicht Laufzeitisolation oder ausgehenden Verkehr. Der API-Schlüssel verwaltet alle Sandboxes dieses Servers: getrennte AgenticOS-Verbindungen schaffen weder getrennte Serverschlüssel noch Laufzeitisolation zwischen Organisationen. Betreiber müssen Server, Docker-Socket, Workloads und Netze isolieren; verwende getrennte Server, wenn ein gemeinsamer außerhalb der Vertrauensgrenze liegt. Halte die API privat oder hinter authentifiziertem TLS; veröffentliche keine Sandbox-Endpunkte.

Ein späterer Turn verbindet den gespeicherten Arbeitsbereich erneut. Fehlende oder unerreichbare Arbeitsbereiche werden abgelehnt; ihre Referenz bleibt erhalten, statt stillschweigend leere Dateien anzulegen. Setze sie nach der Dateiwiederherstellung ausdrücklich zurück. Das Turn-Ende schließt HTTP-Clients; der Arbeitsbereich bleibt gemäß seinem Bereich erhalten. Die bestehende dauerhafte Löschwarteschlange übernimmt die Bereinigung. Behalte Verbindung und Schlüssel bis zum Erfolg ausstehender Löschungen. AgenticOS listet nicht alle Sandboxes des Servers auf; sandboxd-spezifische Sitzungs- und Limitansichten gelten nicht für diesen Anbieter.

Validiert wurden Docker-Lebenszyklus, Dateierhalt, Wiederverbindung, Ablehnung fehlender Arbeitsbereiche und Bereinigung auf server/execd 1.2.0.

Die lokale OpenShift-5.0.0-Validierung prüfte außerdem Kubernetes BatchSandbox, Secure Access, Shell-Verbindungsprüfung und Dateierhalt auf server/controller/execd/gateway 1.2.1. Die Konversationslöschung benötigt die im [Kubernetes-Leitfaden](kubernetes.md#oidc-and-sandbox-configuration) beschriebene Korrektur der Bereinigungsreihenfolge; Release 1.80.0 lässt Remote-Workspaces zurück. Agentenwerkzeuge lesen/schreiben Dateien, die Workspace-Archiv-API der Konsole unterstützt jedoch kein Browsen oder Herunterladen von OpenSandbox-Dateien.

 Das Downgrade von `0317_opensandbox_connections.py` wird verweigert, solange OpenSandbox-Verbindungen oder Runtime-Namen mit mehr als 64 Zeichen existieren.

**Eine boxd-Verbindung.** Eine Sandbox-Verbindung der Art `boxd` betreibt jeden
Arbeitsbereich in einer eigenen [boxd](https://boxd.sh/?ref=agenticos)-Maschine,
einer Linux-VM mit eigener Festplatte, auf dem eigenen boxd-Konto der
Organisation. Erstelle einen API-Schlüssel für die boxd-Organisation, lege ihn im
Tresor ab und wähle `boxd` unter **Einstellungen → Sandboxes → Verbindungen**.
Die Standardlaufzeit der Verbindung nennt einen boxd-Snapshot, von dem neue
Maschinen starten; leer startet vom Standard-Image von boxd. Jedes Erstellen,
Anhängen und Löschen geschieht mit diesem Schlüssel, nie mit einem
`BOXD_API_KEY` aus dem Prozess der Installation oder dem Zugang einer
boxd-Maschine, in der die Installation selbst läuft. So laufen die Maschinen
jeder Organisation in ihrer eigenen boxd-Organisation und werden dort
abgerechnet.

Jede Maschine wird isoliert erstellt: Sie hat keinen Weg zu den anderen
boxd-Maschinen der Organisation und enthält keinen boxd-Zugang. AgenticOS
verweigert das Anhängen an und das Löschen einer Maschine, die nicht isoliert
ist, sodass eine manipulierte Referenz einen Agenten nicht auf eine andere
Maschine lenken kann. Maschinen heißen `agenticos-` mit einem zufälligen Suffix.
Speichere einen Standard-Snapshot von einer Maschine, die in keinem benannten
boxd-Netzwerk ist: Eine Maschine aus einem Snapshot behält die Netzwerke der
Maschine, von der er gespeichert wurde, und AgenticOS lehnt eine Maschine in
einem Netzwerk ab, sodass jede Runde auf dieser Verbindung fehlschlägt.

Eine Maschine behält ihre Dateien zwischen den Runden; ist sie untätig, wird sie
nach den Einstellungen der boxd-Organisation angehalten oder in den Ruhezustand
versetzt, und der nächste Befehl weckt sie. Eine spätere Runde hängt sich an die
gespeicherte Maschine. Wie bei OpenSandbox wird eine fehlende Maschine
abgelehnt und ihre Referenz behalten, statt sie durch eine leere Maschine zu
ersetzen; eine gestoppte Maschine wird wieder gestartet. Die Maschine eines
Arbeitsbereichs mit Geltungsbereich `run` wird am Ende des Laufs gelöscht, und
das Löschen einer Unterhaltung löscht ihre Maschine über die oben beschriebene
Löschwarteschlange.

Der Sandbox-Desktop für die Computersteuerung wird auf dieser Verbindung nicht
angeboten, weil ihre Laufzeit einen Snapshot nennt und nicht die Laufzeit
`desktop`. Die Werkzeuge des Agenten lesen und schreiben die Dateien; das
Dateien-Panel der Konsole und die sandboxd-Sitzungspanels beschreiben diesen
Anbieter nicht.

**Der eigene Computer der Person.** In der [Desktop-App](desktop.md#work-on-this-computer)
kann ein Chat in einem Ordner auf dem Computer arbeiten, auf dem sie läuft. Die
Werkzeuge erreichen ihn über die Verbindung der App zum Server, und die App - nicht
dieser Server - lehnt jeden Ordner und Modus ab, den die Person nicht gewährt hat;
Schreibzugriffe laufen unter Seatbelt auf macOS oder bubblewrap auf Linux. Nur die
eigenen Chats einer Person und Trigger, die als ihr Ersteller handeln, erreichen
ihren Computer; ein Run wartet bis zu zehn Minuten, bis er sich verbindet. Nichts
davon wird hier gehalten: Es gibt keine Workspace-Zeile und keine Sitzung zum
Aufräumen.

## Zusammenfassung { #recap }

- Der API-Container **hält keinen Docker-Socket**. `sandboxd` tut es, und ein
  Sandbox ist sein Geschwister und kein Container darin.
- Ein **Session-Schlüssel** faltet Scope, Organisation, Backend-Art und Host
  zusammen — was genau das ist, was entscheidet, wer sich einen Container teilt.
- **Zwei Runtimes werden ausgeliefert**, `workbench` und `desktop`, und dem Modell
  wird gesagt, was in der ist, auf der es läuft, komponiert aus demselben Katalog,
  der sie gebaut hat.

- Ein **neuer Agent beginnt auf einem Workspace, den seine Organisation
  veröffentlichen kann**: dem Container-Workspace, wo eine Verbindung besteht oder
  sich einrichten lässt, sonst auf `state`.
- **Eine Runtime wird ausgeliefert**, `workbench`, und dem Modell wird gesagt, was
  darin ist, komponiert aus demselben Katalog, der sie gebaut hat.
- Der Nachweis dessen, was ein Agent getan hat, liegt in **der Tabelle dieser
  Plattform**, hält einen Pfad und nie eine Nutzlast, und überlebt den Agent.
- **Dateien werden unbegrenzt aufbewahrt**, sofern Sie `SANDBOXD_WORKSPACE_TTL` nicht
  setzen. Der Plattenverbrauch wächst nur.
- **E2B und der eigene Computer der Person** sind ebenfalls Sandboxes: die eine
  auf dem eigenen Schlüssel der Organisation, der andere an das gebunden, was die
  Person auf ihm gewährt hat.

Das Backend `state` zählt seine Dateien, Verzeichnisse und den SHA-256-Hash, der für jede Datei gespeichert wird, zum Speicherlimit, auch beim abschließenden Zusammenführen gleichzeitiger Änderungen. Wird das Limit unter die Größe eines bestehenden Dokuments gesenkt, darf dieses weiterhin schrumpfen.

Passen einzeln akzeptierte Dokumente nicht gemeinsam hinein, bleibt das gemeinsame Dokument unverändert und der spätere Stand wird als Wiederherstellungskopie unter **Dokumente** bestätigt. Der Run speichert einen Fehler mit der Workspace-ID der Kopie; eine Projektänderung meldet einen Konflikt statt Erfolg. Projektkopien erfordern sowohl Anzeige- als auch Nutzungszugriff. Ein Fremdschlüssel löscht die Kopie zusammen mit ihrer Quelle, auch bei gleichzeitiger Datenlöschung.

Die Workbench-Anweisungen erklären Agenten, dass Befehle unter POSIX `/bin/sh` und nicht unter Bash laufen. Zum Beispiel erstellt `mkdir -p sources inbox notes` drei Ordner; `{sources,inbox,notes}` wird von dieser Shell nicht expandiert. Der aktive Executor behält seinen Arbeitsordner. Bei Live-Projektzugriff zeigt `PROJECT_DIR` auf `/project/<Lease-UUID>`; verwende diesen Pfad für gemeinsame Projektdateien. Das Benutzerverzeichnis (`~`) liegt außerhalb. Jeder Befehl startet einen neuen Prozess: Shellvariablen und Verzeichniswechsel gelten nicht für den nächsten Aufruf. Agenten sollen Fehler prüfen und Dateien vor einer Erfolgsmeldung verifizieren.

## Unterhaltungsdauer für Browser und Desktop { #conversation-environments }

`browser_use` und `computer_use` konfigurieren `session_lifetime` (`run` oder `conversation`) und `session_idle_seconds` (60–86400). Fehlende Felder bestehender Bindungen behalten `run`; alte Specs aktivieren keine längere Abrechnung. Neue Konsolenbindungen wählen ausdrücklich `conversation` mit 900 Sekunden; Autoren können dies ändern. `CONVERSATION_ENVIRONMENT_MAX_IDLE_SECONDS` begrenzt das angezeigte wirksame Leerlauflimit. `CONVERSATION_ENVIRONMENTS_PER_USER` zählt auch bekannte Ressourcen, deren Bereinigung noch aussteht.

Die Aufbewahrung gilt für gewöhnliche authentifizierte private Webchats. API, Kanäle, Evals und gekoppelte Geräte behalten ihren bisherigen Vertrag. Ressourcen starten erst durch **Open** oder tatsächliche Werkzeugnutzung. Die Übernahme prüft aktuelle Eigentümerschaft, Mitgliedschaft, Agentenausführungsrecht und Verbindung. Schreibzugriff auf einen geteilten Chat gewährt keinen fremden privaten Browser. Reine Anweisungsänderungen können dasselbe Ziel einer unveränderten Bindung weiterverwenden; Verbindung, Schlüssel, Projektgeneration oder Ausführungsziel ändern dessen Identität. Ein Projektdesktop verwendet den gewählten autorisierten Executor mit seinem tatsächlichen Arbeitsverzeichnis, keinen künstlichen Run und keine abgelaufene Projektdateilease.

Ein dauerhaft angehängter CDP-Eigentümer erzwingt die Request-Policy auch ohne Panel- oder Agentenbeobachter. Der isolierte Kontext nutzt Chromium `disposeOnDetach`: Fällt der besitzende API-/Worker-Prozess oder Transport aus, endet der Browser, statt JavaScript ohne Egress-Schutz weiterlaufen zu lassen. Nach einem Neustart gilt das Originalziel als abgelaufen; gespeicherte URLs oder Cookies erzeugen keinen Ersatz. Desktop-Anbindung prüft ebenfalls ursprüngliche Anbieterreferenz und Verzeichnis. Ein separater E2B-Desktop bleibt ein eigener Bildschirm und wird nicht als Shell-Workspace ausgegeben.

Physische Steuerungsleases serialisieren menschliche und Agenteneingaben, auch bei privaten Ansichten desselben Executors oder Computers. Heartbeats schützen aktive Arbeit; entzogene Rechte oder verlorene Tokens sperren weitere Eingaben. End widerruft die Zulassung vor dem dauerhaften Bereinigungsjob. Sweeps und Jobs behalten versiegelte Handles nach Elternlöschung und wiederholen fehlgeschlagene Freigaben. Vor einem Downgrade von `0376_conversation_environments.py` müssen Umgebungen beendet und Bereinigungen abgearbeitet sein; die Migration verwirft kein lebendes Ressourcenjournal.

Browserkontexte sind je Eigentümer und Unterhaltung isoliert. Ein Desktop folgt dagegen dem konfigurierten Workspace- oder Projektumfang: Ein agentenweiter oder sonst gemeinsam genutzter Executor besitzt eine gemeinsame physische Oberfläche. Die Steuerungslease serialisiert Eingaben und macht den Desktop nicht privat. Das Eigentümermenü schützt die Anbindung dieser Chatansicht, nicht den Bildschirminhalt eines bewusst gemeinsam genutzten Executors.

Kontrollübernahme, tatsächliche manuelle Eingaben und Kontrollrückgabe gelten als Aktivität. Passive Frames und Heartbeats menschlicher Steuerung verlängern die Leerlauffrist nicht; ein aktiver Agententreiber schützt laufende Arbeit. Bisheriges Run-Browsing ohne manuell vorbereitetes Ziel behält den Browser pro Turn sowie URL-/Cookie-Checkpoints. Ein manuell vorbereitetes Run-Ziel bewahrt dagegen seinen exakten Live-DOM bis zum Ende eines Runs, der es verwendet.

Ein berechtigter Browser-Betrachter passt eine inaktive Seite an die tatsächliche Breite, Höhe und Pixeldichte des Panels an. Eine kurze exklusive Treiber-Lease schützt jede Anpassung, ohne Eingaberechte zu vergeben oder die Leerlauffrist zu verlängern. Während ein Agent oder ein anderer Betrachter steuert, wartet die Anpassung auf einen bestätigten Leerlaufzustand; das Bild behält seine Proportionen. Physische Desktop-Bildschirme werden nicht verändert. Die Werkzeugleiste benennt die Steuerung und zeigt beschriftete Aktionen für Übernahme und Rückgabe.

Ein beibehaltener Sandbox-Desktop benötigt einen containerbasierten Executor im Gesprächs-, Benutzer-, Agenten- oder Projektbereich. Bestehende Desktops mit Laufzeit pro Ausführung und kurzlebigen run/channel-Executoren behalten ihre bisherige Factory pro Ausführung; sie lassen sich zwischen Ausführungen nicht manuell öffnen. End und das Leerlaufende schließen die eigene Ansicht und Steuerungssitzung. Sie zerstören keinen gemeinsam genutzten Daemon oder Workspace-Container, dessen Lebenszyklus einer eigenen Konfiguration folgt. Eigene Browserkontexte und separate E2B-Desktops werden entfernt.

Ein privater Docker-Desktop kann nach einem Agentenlauf einen eigenen [Projektdateipfad](projects.de.md#what-an-agent-gets-in-a-project)
behalten. Ein Befehl im Workspace des Agenten kann den Desktop vorbereiten.
Die Werkzeuge für Projektdateien funktionieren auch bei geschlossenem Desktop.
Dateizugriffe verlängern die Leerlauffrist nicht. Mit dem Ende der Desktop-Sitzung
erlischt der Zugriff auf den Pfad.

## Zustand nach dem Ruhezustand von Browser und Desktop { #state-after-browser-and-desktop-sleep }

Compose erstellt für jedes Projekt eine eigene Bridge für verwaltete Browser: `${COMPOSE_PROJECT_NAME}_browser_sessions`. `AGENTICOS_BROWSER_NETWORK` überschreibt den Namen sowohl in der Netzwerkdefinition als auch in den sandboxd-Runtimes. Verwenden Sie für jedes Deployment eine eigene Bridge.

Vergessen Sie vor dem Downgrade von `0387_private_browser_profiles.py` alle gespeicherten Browserprofile und warten Sie, bis ihre Bereinigungsjobs die entfernten Daten gelöscht haben. Das Downgrade wird verweigert, solange noch ein Profileintrag existiert, auch wenn er auf die entfernte Löschung wartet.

Persistenz ist in sandboxd optional: Aktivieren Sie `SANDBOXD_PERSIST_BROWSER_PROFILES` mit einem dauerhaften `SANDBOXD_WORKSPACE_ROOT`. Die mitgelieferten Compose-Dateien aktivieren diese Option; AgenticOS benötigt weiterhin `BROWSER_SANDBOX_ENABLED`. Persistente Modi erfordern einen einzigen sandboxd-Prozess als Eigentümer des Arbeitsverzeichnisses.

Der verwaltete Browser bewahrt ein privates, verschlüsseltes Chromium-Profil über den GUI-Ruhezustand hinweg: Cookies, Local Storage und IndexedDB. Der Schlüssel wird im persönlichen Vault-Bereich versiegelt. Der Benutzerbereich gilt weiterhin pro Person **und Agent**, entsprechend den Executor-Dateien, nicht für einen globalen Browser aller Agenten. Die logische Identität folgt dem Gesprächs-, Benutzer- oder Agentenbereich des Executors, zusätzlich getrennt nach Person und Verbindung. Ohne Sandbox-Capability gilt der Gesprächsbereich. Run-/Channel-Bereiche sowie gemeinsame Projekte und zur Bearbeitung geteilte Gespräche verwenden flüchtige Profile ohne gespeicherte persönliche Anmeldungen.

Das Lesen eines abgelaufenen Ziels weckt den Browser nicht. Öffnen Sie die Umgebung ausdrücklich, um eine neue Generation aus dem gespeicherten Profil zu starten. Verlassen Sie sich nicht darauf, dass ungespeicherte Formulare, JavaScript-Speicher oder laufende Prozesse den GUI-Ruhezustand überleben. Das Beenden einer Gesprächsumgebung schließt nur deren Tabs; ein anderes Gespräch mit demselben privaten Profil bleibt verfügbar. Das Schließen des Panels trennt nur die Ansicht.

Bereits ausdrücklich gespeicherte Anmeldungen werden nur in das erste neue leere Privatprofil importiert. Spätere Starts erhalten den aktuellen Abmeldestatus, statt alte Anmelde-Cookies erneut einzuspielen. Scheitert die erste Vorbereitung vor dem Import, melden Sie sich beim Wiederholen manuell an. Das Vergessen einer gespeicherten Anmeldung widerruft alle Ihre verwalteten Profile in dieser Organisation, damit das alte Archiv sie nicht wiederherstellt. Bereinigungsbelege bleiben nach Eigentümerlöschung und Anbieterfehlern erhalten, bis die entfernten Daten erfolgreich gelöscht wurden.

Bei Desktop-Runtimes bewahrt `SANDBOXD_PERSIST_DESKTOP_HOME=true` HOME und Anwendungseinstellungen getrennt von `/workspace`. Der Runtime-Katalog definiert den beschreibbaren `home_path`; der mitgelieferte Desktop verwendet `/home/agent`. Diese Daten folgen dem vorhandenen Freigabebereich des Executors: Ein Agenten- oder Projekt-Desktop ist einschließlich seiner Anwendungseinstellungen gemeinsam. Projektdateien behalten ihre eigene Autorisierung und Einbindung.

Desktop-HOME bleibt außerhalb des Files-Arbeitsbereichs und seiner Downloads/Archive, damit Anwendungskonfiguration nicht unbemerkt als Agentendatei veröffentlicht wird.

Verwalteter Browser und Desktop können auf einem entfernten sandboxd-Host laufen. Registriere dessen Dienst-URL und Vault-Token unter Verbindungen → Sandboxes. Beide verwenden die ausgewählte Sandbox-Dienstverbindung des Agenten; ohne diese nutzt der Browser den Standardhost der Organisation. Die lokale Diensterkennung ist eine optionale Einrichtungshilfe.

Der Builder liest die authentifizierte Richtlinie des ausgewählten Hosts, ohne einen Container anzulegen. Er unterscheidet einen unerreichbaren Host von einer fehlenden Browser- oder Desktop-Laufzeit. Eine erlaubte Laufzeit kann bei Bedarf gestartet werden; das bedeutet keine bereits laufende GUI. Verwaltetes Built in benötigt keine DevTools-URL und keinen separaten Browserschlüssel. Ein expliziter genehmigter CDP-Endpunkt bleibt in den erweiterten Einstellungen bearbeitbar und wählt den bisherigen Browserpfad.

### Einen unveröffentlichten lokalen Build testen { #testing-an-unpublished-local-build }

Baue das SDK-Wheel im SDK-Checkout mit `uv build --wheel`. Setze `BACKEND_WHEEL` auf dessen absoluten Pfad und `SDK_CHECKOUT` auf den SDK-Checkout. Die folgenden Befehle nach der normalen Abhängigkeitssynchronisierung in AgenticOS `backend/` ausführen. Die separate sandboxd-Umgebung installiert die Extras `server` und `docker` aus der SDK-Lockdatei, einschließlich Profilverschlüsselung durch `cryptography`. Das genaue Wheel in beiden Umgebungen mit `--no-deps` darüberinstallieren: Dies darf die Pydantic-AI-Abhängigkeiten der Anwendung nicht neu auflösen oder aktualisieren. Bestehende sandboxd-Einstellungen und Zugangsdaten in dessen Umgebung beibehalten.

```bash
uv pip install --python .venv/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
UV_PROJECT_ENVIRONMENT=/tmp/agenticos-local-sandboxd \
  uv sync --project "$SDK_CHECKOUT" --locked --no-dev --extra server --extra docker
uv pip install --python /tmp/agenticos-local-sandboxd/bin/python --reinstall --no-deps "$BACKEND_WHEEL"
/tmp/agenticos-local-sandboxd/bin/python -c "import cryptography, docker; print(cryptography.__version__)"
/tmp/agenticos-local-sandboxd/bin/python -m pydantic_ai_backends.remote.server
```

API und Worker mit ihren bestehenden Befehlen über `.venv/bin/python` starten oder für `uv run` die Variable `UV_NO_SYNC=1` setzen. Eine normale Synchronisierung ersetzt den lokalen Build durch die veröffentlichte Abhängigkeit aus `uv.lock` (derzeit 0.2.40). Keine unveröffentlichte Version in die Lockdatei eintragen. sandboxd nach Installation desselben Wheels mit dem Python seiner Umgebung neu starten; keine zwei persistenten Server auf dasselbe Arbeitsverzeichnis zugreifen lassen.
