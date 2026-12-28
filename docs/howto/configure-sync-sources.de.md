---
source_sha: "ea667d967168"
---

# Sync-Quellen einrichten { #configure-sync-sources }

Sync-Quellen holen Dokumente aus externen Diensten (Google Drive, S3/MinIO, eine
öffentliche Website, ein Git-Repository, eine SharePoint-Site, ein OneDrive oder
Dropbox-Ordner)
selbsttätig in Knowledge-Collections. Jede Quelle speichert
einen Connector-Typ, eine Ziel-Collection, connector-spezifische Einstellungen,
einen Sync-Modus, einen optionalen Zeitplan und die id des
[Vault-Secrets](../secrets.md), das sie authentifiziert - eine Website braucht
keines.

Läuft ein Sync, listet der Connector die entfernten Dateien auf, lädt sie in ein
temporäres Verzeichnis herunter und schickt sie durch die übliche
Ingestion-Pipeline (parsen, chunken, einbetten, speichern). Ist die Auflistung
vollständig, werden Dokumente entfernt, die die Quelle früher eingebracht hat und
nicht mehr auflistet. Ein Eintrag in `SyncLog` hält das Ergebnis jedes einzelnen
Sync-Vorgangs fest.

### Die Architektur auf einen Blick { #architecture-at-a-glance }

| Baustein | Ort | Rolle |
|-----------|----------|------|
| `BaseSyncConnector` | `app/services/rag/connectors/__init__.py` | Abstrakte Basis aller Connectoren |
| `RemoteFile` | `app/services/rag/connectors/__init__.py` | Pydantic-Modell, das eine entfernte Datei beschreibt |
| `CONNECTOR_REGISTRY` | `app/services/rag/connectors/__init__.py` | Bildet Connector-Typ-Strings auf Klassen ab |
| `SyncSource` (DB-Modell) | `app/db/models/sync_source.py` | Speichert die Konfiguration der Quellen |
| `SyncLog` (DB-Modell) | `app/db/models/sync_log.py` | Verfolgt einzelne Sync-Vorgänge |
| `SyncSourceService` | `app/services/sync_source.py` | Fachlogik für CRUD und Auslösen |
| RAG-CLI-Befehle | `app/commands/rag.py` | CLI-Oberfläche zur Verwaltung der Quellen |
| RAG-API-Routen | `app/api/routes/v1/rag.py` | REST-API zur Verwaltung der Quellen |

## Schnelleinstieg -- CLI { #quick-start-cli }

### Verfügbare Connector-Typen auflisten { #list-available-connector-types }

```bash
# Shows all registered connectors (e.g. gdrive, s3, git, sharepoint)
uv run agenticos cmd rag-sources
```

### Eine Google-Drive-Quelle anlegen -- Sync alle 2 Stunden { #add-a-google-drive-source-sync-every-2-hours }

```bash
uv run agenticos cmd rag-source-add \
  --name "Legal docs" \
  --type gdrive \
  --org 0c8f2b1e-... \
  --collection legal \
  --config '{"folder_id": "1abc123def", "include_subfolders": true}' \
  --sync-mode new_only \
  --schedule 120
```

### Eine S3-Quelle anlegen -- nur manueller Sync { #add-an-s3-source-manual-sync-only }

```bash
uv run agenticos cmd rag-source-add \
  --name "Marketing" \
  --type s3 \
  --org 0c8f2b1e-... \
  --collection marketing \
  --config '{"bucket": "my-docs", "prefix": "marketing/"}' \
  --sync-mode full \
  --schedule 0
```

### Eine Git-Quelle anlegen -- die Doku eines Repositorys, jede Nacht { #add-a-git-source-a-repositorys-docs-nightly }

```bash
uv run agenticos cmd rag-source-add \
  --name "Handbook" \
  --type git \
  --org 0c8f2b1e-... \
  --collection handbook \
  --config '{"repository_url": "https://github.com/acme/handbook.git", "branch": "main", "path_prefix": "docs"}' \
  --sync-mode new_only \
  --schedule 1440
```

Wählen Sie anschließend in der Oberfläche sein Access-Token als Credential der
Quelle aus, oder senden Sie `secret_id` mit einem `PATCH` — siehe
[Git-Repository einrichten](#git-repository-setup).

### Eine SharePoint-Quelle anlegen -- ein Bibliotheksordner, alle 6 Stunden { #add-a-sharepoint-source-one-library-folder-every-6-hours }

```bash
uv run agenticos cmd rag-source-add \
  --name "HR policies" \
  --type sharepoint \
  --org 0c8f2b1e-... \
  --collection hr \
  --secret-id <vault-secret-id> \
  --config '{"site_url": "https://contoso.sharepoint.com/sites/HR", "folder_path": "Policies"}' \
  --sync-mode new_only \
  --schedule 360
```

`--secret-id` ist die Microsoft-Entra-App im Vault der Organisation — siehe
[SharePoint und OneDrive einrichten](#sharepoint-and-onedrive-setup).

### Eine Dropbox-Quelle anlegen -- zwei Ordner, alle 2 Stunden { #add-a-dropbox-source-two-folders-every-2-hours }

```bash
uv run agenticos cmd rag-source-add \
  --name "Handbook" \
  --type dropbox \
  --org 0c8f2b1e-... \
  --collection handbook \
  --secret-id <vault-secret-id> \
  --config '{"folders": ["/Handbook", "/Policies"], "space": "personal"}' \
  --sync-mode new_only \
  --schedule 120
```

`--secret-id` ist das Dropbox-App-Credential im Vault der Organisation — siehe
[Dropbox einrichten](#dropbox-setup).

### Einen Sync von Hand auslösen { #trigger-sync-manually }

```bash
# Sync a single source by ID
uv run agenticos cmd rag-source-sync <source-id>

# Sync all active sources
uv run agenticos cmd rag-source-sync --all
```

### Eine Quelle entfernen { #remove-a-source }

```bash
uv run agenticos cmd rag-source-remove <source-id>
```

Die `<source-id>` ist eine UUID, die beim Anlegen der Quelle ausgegeben wird und
in der Auflistung von `rag-sources` steht.

## Schnelleinstieg -- Oberfläche { #quick-start-ui }

1. Öffnen Sie **Wissensdatenbank** (Knowledge Base) und dort den Tab **Sync**.
2. Klicken Sie auf **"+ Add Source"**.
3. Wählen Sie einen Connector-Typ (Google Drive, S3, Website, Git
   repository, SharePoint & OneDrive, Dropbox). Die Formularfelder
   werden aus dem JSON Schema des `CONFIG_MODEL` des Connectors erzeugt. Eine
   Website hat keinen Credential-Schritt.
4. Füllen Sie die connector-spezifischen Konfigurationsfelder aus (etwa Folder-ID,
   Bucket-Name). Ein Listenfeld, etwa die Ordner von Dropbox, nimmt einen Eintrag
   pro Zeile.
5. Wählen Sie das Credential. Bei SharePoint und Dropbox klicken Sie auf **Verbindung testen** (Test connection), um vor dem Speichern zu prüfen, ob das Credential die
   konfigurierten Ordner erreicht. Der Test speichert nichts und gibt nach 20
   Sekunden auf.
6. Wählen Sie eine Ziel-Collection, einen Sync-Modus und ein Zeitintervall.
7. Klicken Sie auf **"Create Source"**.
8. Mit **"Sync Now"** lösen Sie einen sofortigen Sync aus, oder Sie warten, bis
   der Zeitplan von selbst greift.

Um eine Source später zu ändern, klicken Sie auf den Stift in ihrer Zeile. Derselbe
Assistent öffnet sich mit den Werten der Source. Der Connector lässt sich nicht
ändern, und **"Save Changes"** sendet nur die Felder, die Sie geändert haben. Die
Source bleibt der Wissensdatenbank zugeordnet, in der sie ist.

Die Oberfläche ruft dieselbe REST-API auf, die unten dokumentiert ist: Was Sie in
der Oberfläche tun können, können Sie auch mit `curl` oder einem beliebigen
HTTP-Client tun.

## Sync-Modi { #sync-modes }

Der Assistent benennt jeden Modus nach dem, was er tut. Die API und die CLI
verwenden den Wert in der ersten Spalte.

| Wert | Im Assistenten | Verhalten |
|-------|---------------|----------|
| `full` | **Vollständig** (Full) | Bei jedem Lauf jede Datei neu indexieren, ob geändert oder nicht. Vorhandene Dokumente werden ersetzt, daher zählt nach dem ersten Lauf jede Datei als `updated`. |
| `new_only` | **Neue und geänderte** (New and changed, der Standard) | Neue Dateien hinzufügen und geänderte neu indexieren. Unveränderte Dateien werden übersprungen. |
| `update_only` | **Nur geänderte** (Changed only) | Geänderte Dateien neu indexieren, die bereits in der Wissensbasis liegen. Neue Dateien werden übersprungen, ohne Download. |

!!! tip "**Neue und geänderte** für die meisten Abläufe"

    Der Modus fügt neue Dateien hinzu und indexiert geänderte neu, während
    unveränderte übersprungen werden — das ist der schnellste inkrementelle Sync.
    **Nur geänderte** frischt vorhandene Dokumente auf, ohne neue hinzuzunehmen.
    **Vollständig** bettet bei jedem Lauf alles neu ein; nehmen Sie ihn für einen
    einzelnen Lauf, wenn Sie einen sauberen Neuimport wollen, nicht als Zeitplan.

### Was ein Sync entfernt { #what-a-sync-removes }

In jedem Modus entfernt ein Sync die Dokumente, die seine Quelle früher
eingebracht hat und nicht mehr auflistet: eine von der Website genommene Seite,
eine aus dem Drive-Ordner gelöschte Datei, ein aus dem Bucket entferntes Objekt.
Das Sync-Protokoll zählt sie unter `removed`.

Er entfernt nichts, solange die Auflistung nicht **vollständig** war. Ein Crawl,
der an seinem Seitenlimit angehalten hat oder eine der Seiten nicht lesen konnte,
hat nicht gesehen, was er nicht auflistet. Dieser Lauf behält jedes Dokument und
sagt das in der Meldung des Sync-Protokolls. Der nächste Sync mit einer
vollständigen Auflistung entfernt, was verschwunden ist. Ein Dokument, das nicht
entfernt werden konnte, zählt als fehlgeschlagene Datei, und der nächste Sync
versucht es erneut.

Pro Quelle läuft immer nur ein Sync. Ein Sync, der gestartet wird, während ein
anderer Sync derselben Quelle noch läuft, startet nicht, und sein Protokoll sagt
das.

Entfernt werden nur die eigenen Dokumente der Quelle. Ein Upload oder ein
Dokument, das eine andere Quelle in dieselbe Collection gebracht hat, wird nie
angerührt. Listen zwei Quellen einer Collection dasselbe Dokument auf, bleibt
es erhalten, bis beide es nicht mehr auflisten. Ein Dokument, das aufgenommen
wurde, bevor seine Quelle dies festhielt (September 2026), bleibt erhalten, bis
ein Sync der Quelle es wieder auflistet.

Zwei Dateien mit demselben Inhalt sind zwei Dokumente. Ein Sync ersetzt nur das
Dokument an der eigenen Adresse einer Datei, nie das Dokument einer anderen Datei
mit denselben Bytes.

### Was ein zweiter Sync tut { #what-a-second-sync-does }

Ein Sync nach dem ersten tut so wenig, wie die Quelle es zulässt:

- **Eine unveränderte Datei kostet einen Download, keine Einbettung.** Ihr
  SHA-256 stimmt mit dem des gespeicherten Dokuments überein, also wird sie als
  `skipped` gezählt und weder erneut geparst noch eingebettet. Eine Dropbox-Datei
  kostet weniger: Dropbox meldet in der Auflistung einen Content-Hash, und eine
  Datei, deren Hash dem gespeicherten entspricht, wird ohne Download übersprungen.
- **Eine umbenannte Datei zeigt ihren neuen Namen.** Eine Datei, die der Sync als
  unverändert überspringt, übernimmt den Namen, den die Quelle jetzt meldet, in der
  Wissensbasis und in Suchergebnissen, ohne erneut indexiert zu werden.
- **Eine unveränderte Quelle kostet eine Anfrage.** Ein Connector, der sagen
  kann, auf welchem Stand sein gesamter Inhalt ist — der Head-Commit eines
  Git-Branches, der Änderungsfeed einer SharePoint-Bibliothek, der Änderungscursor
  eines Dropbox-Ordners —, hält diesen Stand nach jedem Lauf fest, der ohne
  fehlgeschlagene Datei endete. Der nächste Lauf mit `new_only` oder
  `update_only`, der unter derselben Konfiguration denselben Wert vorfindet, hält
  an, bevor er irgendetwas auflistet: Sein Protokoll zeigt keine verarbeiteten
  Dateien, und er entfernt nichts. Eine Änderung der Konfiguration, der Collection oder des Modus lässt
  den nächsten Lauf wieder alles lesen, und `full` hält nie vorzeitig an.
- **Eine Datei, die ein abgebrochener Sync halb fertig hinterließ, wird in
  Ordnung gebracht.** Ein Worker, der nach dem Speichern der Vektoren einer Datei
  und vor ihrem Festhalten anhielt, lässt sie ohne verfolgende Zeile zurück. Der
  nächste Sync dieser Quelle löscht, was nichts verfolgt, und nimmt die Datei
  erneut auf; solange eine solche Datei wartet, hält er nicht vorzeitig an.

Ein Lauf mit einer fehlgeschlagenen Datei hält keinen Stand fest, sodass der
nächste Lauf die Quelle vollständig liest und die Datei erneut versucht.

### Einen Sync abbrechen { #cancelling-a-sync }

Die Konsole hat keine Schaltfläche zum Abbrechen. Brechen Sie einen laufenden Sync
über die API mit `DELETE /api/v1/rag/sync/{sync_id}` ab, wobei `sync_id` die id
des Sync-Protokolls des Laufs ist. Ein Sync, der nicht läuft, wird abgelehnt.

Der Lauf hält vor seiner nächsten Datei an, und sein Protokoll bleibt
`cancelled`. Was er vor dem Abbruch aufgenommen hat, bleibt in der Collection, und
er entfernt nichts, weil er den Rest der Quelle nicht erreicht hat. Die Quelle
behält das Ergebnis ihres letzten beendeten Laufs, und der nächste Sync liest die
Quelle wie gewohnt.

## Zeitplan { #schedule }

Das Feld `schedule_minutes` steuert, wie oft die Quelle selbsttätig
synchronisiert:

| Wert | Bedeutung |
|-------|---------|
| `0` (oder `null`) | Nur manuell -- über CLI oder Oberfläche ausgelöst |
| `30` | Alle 30 Minuten |
| `120` | Alle 2 Stunden |
| `1440` | Einmal am Tag |

Die API speichert `0` als `null` und weist einen negativen Wert zurück.

!!! warning "Ein Zeitplan braucht den Worker"

    Der Zeitplan `dispatch-due-syncs` wacht alle 60 Sekunden auf und reiht für
    jede fällige Quelle einen Sync ein, ohne den Container `worker`, den
    `make dev` startet, bewirkt `schedule_minutes` also nichts. Ohne ihn reiht
    auch ein manueller Auslöser (CLI, API oder Oberfläche) seinen Sync ein, und
    der wartet ebenso auf einen Worker. Eine Quelle hat nie zwei Syncs
    gleichzeitig.

Eine Quelle, die öfter synchronisiert, als die Datenbank braucht, gibt umsonst
Geld für Embeddings aus. [Aufräumen](../governance.md#housekeeping) schlägt einen
selteneren Zeitplan vor, wenn eine Quelle öfter synchronisiert, als die
Datenbank durchsucht wird, oder wenn fast keiner ihrer geplanten Syncs eine
Datei ändert. Es schlägt auch vor, die geplanten Syncs einer Datenbank zu
pausieren, die niemand durchsucht. Der Vorschlag erscheint auf der Seite der
Wissensdatenbank, und nichts ändert sich, bis ihn dort jemand bestätigt, es sei
denn, die Organisation hat [das automatische Pausieren](../governance.md#housekeeping-auto-pause)
eingeschaltet. Dann zeigt die Seite der Datenbank den Tag, an dem ihre geplanten
Quellen pausiert werden, und jede so pausierte Quelle ist markiert, bis jemand
sie wieder einschaltet.

## Google Drive einrichten { #google-drive-setup }

### 1. Ein Dienstkonto anlegen { #1-create-a-service-account }

1. Öffnen Sie die [Google Cloud Console](https://console.cloud.google.com/).
2. Legen Sie ein neues Projekt an (oder wählen Sie ein vorhandenes).
3. Aktivieren Sie die **Google Drive API**.
4. Gehen Sie zu **IAM & Admin > Service Accounts** und legen Sie ein neues
   Dienstkonto an.
5. Erzeugen Sie einen JSON-Schlüssel für das Dienstkonto und laden Sie ihn
   herunter.

### 2. Den Drive-Ordner freigeben { #2-share-your-drive-folder }

1. Öffnen Sie Google Drive und gehen Sie zu dem Ordner, den Sie synchronisieren
   wollen.
2. Klicken Sie auf **Share** und fügen Sie die E-Mail-Adresse des Dienstkontos
   hinzu (sie sieht aus wie `name@project.iam.gserviceaccount.com`).
3. Vergeben Sie mindestens **Viewer**-Zugriff.

### 3. Der Quelle den Schlüssel geben { #3-give-the-source-the-key }

Fügen Sie den Inhalt der JSON-Schlüsseldatei in das Feld **Service Account JSON**
der Quelle ein. Eine `gdrive`-Quelle läuft auf dem Credential, das ihre eigene
Konfiguration trägt, und auf keinem anderen — es gibt keinen deploymentweiten
Rückfall, denn der würde die `folder_id` einer Quelle darüber entscheiden lassen,
was unter dem Dienstkonto des Betreibers aufgelistet wird.

`GOOGLE_DRIVE_CREDENTIALS_FILE` in `.env` gilt allein für den CLI-Befehl
`rag-sync-gdrive`.

### 4. Die Folder-ID herausfinden { #4-get-the-folder-id }

Die Folder-ID ist das letzte Segment der URL des Google-Drive-Ordners:

```
https://drive.google.com/drive/folders/1abc123def456ghi
                                        ^^^^^^^^^^^^^^^
                                        This is the folder ID
```

### 5. Konfigurationsfelder des Google-Drive-Connectors { #5-google-drive-connector-config-fields }

| Feld | Typ | Pflicht | Vorgabe | Beschreibung |
|-------|------|----------|---------|-------------|
| `folder_id` | string | Ja | -- | Die Folder-ID aus der Google-Drive-URL |
| `include_subfolders` | boolean | Nein | `true` | Dateien aus Unterordnern rekursiv einbeziehen |

Das Dienstkonto selbst ist **kein** Konfigurationsfeld. Legen Sie es als
Credential der Art `gcp_service_account` im Vault ab und verweisen Sie die Quelle
mit `secret_id` darauf: So wird es einmal gespeichert und von jeder Quelle
referenziert, die es braucht, statt in jede einzelne eingefügt zu werden
([#937](https://github.com/vstorm-co/agenticos/issues/937)). Es unter `config` zu
senden, wird abgelehnt.

Eine `folder_id` darf nur enthalten, was Google vergibt — Buchstaben, Ziffern,
`-` und `_`. Alles andere wird beim Anlegen der Quelle abgelehnt, denn die id
wird in die Drive-Abfrage interpoliert, und ein einzelnes Anführungszeichen darin
erweitert, was die Abfrage auflistet.

Google Docs, Sheets und Slides werden beim Herunterladen selbsttätig in portable
Formate exportiert (PDF, XLSX, PPTX). Eine Datei, deren Drive-Name
Pfadtrenner enthält, wird als eine Datei innerhalb des Sync-Verzeichnisses
geschrieben, nie unter dem Pfad, den ihr Name buchstabiert.

## S3 / MinIO einrichten { #s3-minio-setup }

### 1. Die Umgebung konfigurieren { #1-configure-the-environment }

Ergänzen Sie Ihre `.env` um die folgenden Variablen:

```bash
S3_RAG_ENDPOINT=https://s3.amazonaws.com   # or your MinIO URL, e.g. http://localhost:9000
S3_RAG_ACCESS_KEY=your-access-key
S3_RAG_SECRET_KEY=your-secret-key
S3_RAG_REGION=us-east-1                    # required for AWS, optional for MinIO
```

Bei MinIO lautet der Endpunkt üblicherweise `http://minio:9000` (Docker) oder
`http://localhost:9000` (lokal).

Die `endpoint_url` einer Quelle wird wie die Start-URL einer Website-Quelle
geprüft, beim Speichern der Quelle und erneut, wenn ein Sync startet: Eine
Loopback-, Link-Local- oder Cloud-Metadata-Adresse wird immer abgelehnt, und ein
Endpunkt im privaten Netz, etwa ein MinIO-Container, braucht seinen Host in
[`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings). Das
`S3_RAG_ENDPOINT` des Betreibers wird nicht geprüft.

### 2. Konfigurationsfelder des S3-Connectors { #2-s3-connector-config-fields }

| Feld | Typ | Pflicht | Vorgabe | Beschreibung |
|-------|------|----------|---------|-------------|
| `bucket` | string | Ja | -- | Name des S3-Buckets |
| `prefix` | string | Nein | `""` | Key-Präfix, das den Sync eingrenzt (etwa `documents/legal/`). Für den ganzen Bucket leer lassen. |

## Eine Website einrichten { #website-setup }

Eine `web`-Quelle liest eine öffentliche Website, meist die Dokumentationsseite
eines Produkts. Sie braucht kein Credential und keinen Vault-Eintrag. Geben Sie
ihr eine Start-URL, und sie folgt entweder den Links von dieser Seite aus oder
liest die Seiten, die eine Sitemap auflistet.

```bash
uv run agenticos cmd rag-source-add \
  --name "Product docs" \
  --type web \
  --org 0c8f2b1e-... \
  --collection product-docs \
  --config '{"root_url": "https://docs.example.com/guide/", "max_depth": 3}' \
  --sync-mode new_only \
  --schedule 1440
```

### Konfigurationsfelder des Website-Connectors { #website-connector-config-fields }

| Feld | Typ | Pflicht | Vorgabe | Beschreibung |
|-------|------|----------|---------|-------------|
| `root_url` | string | Ja | -- | Die Seite, von der der Crawl ausgeht. Ihr Host ist der einzige Host, den die Quelle liest. |
| `max_depth` | integer | Nein | `2` | Wie viele Links weit von der Start-URL aus gefolgt wird, `0` bis `10`. `0` liest nur die Startseite. |
| `path_prefix` | string | Nein | der Ordner der Start-URL | Nur Seiten, deren Pfad damit beginnt, werden gelesen. `https://docs.example.com/guide/intro` liest vorgabemäßig `/guide/`; `/` setzen für den ganzen Host. |
| `sitemap_url` | string | Nein | -- | Die Seiten lesen, die diese Sitemap auflistet, statt Links zu folgen. Sie muss auf dem Host der Start-URL liegen und `https://` verwenden, wenn die Start-URL es tut. Einem Sitemap-Index wird bis zu seinen Sitemaps gefolgt. |
| `max_pages` | integer | Nein | `500` | Der Crawl hält an, nachdem er so viele Seiten gelesen hat, `1` bis `5000`. |

### Was einen Crawl begrenzt { #what-bounds-a-crawl }

- **Ein Host und ein Pfad.** Links auf andere Hosts und auf Pfade außerhalb von
  `path_prefix` werden nicht verfolgt. Einer Weiterleitung, die sie verlässt,
  ebenfalls nicht. Eine Start-URL auf `https://` wird nie für `http://`
  verlassen: Einem Link oder einer Weiterleitung auf eine unverschlüsselte Seite
  wird nicht gefolgt.
- **Das Netz des Deployments ist unerreichbar.** Jede Anfrage - robots.txt, die
  Sitemap, jede Seite und jede Weiterleitung - wird gegen dieselbe SSRF-Richtlinie
  geprüft wie Webhooks und MCP-Server. Sie geht an die Adresse, die die Prüfung
  bestanden hat. Eine Start-URL, die auf eine Loopback-, Link-Local- oder
  Cloud-Metadata-Adresse auflöst, wird beim Speichern der Quelle immer abgelehnt.
  Eine, die auf eine private Adresse auflöst, wird ebenfalls abgelehnt, es sei denn, der Betreiber hat ihren Host in [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) eingetragen.
- **robots.txt wird befolgt**, für Sitemaps und Seiten, einschließlich
  `Crawl-delay` bis zu zehn Sekunden. Der Crawler gibt sich als
  `AgenticOS-Crawler` zu erkennen. Er wartet zwischen Anfragen mindestens eine
  halbe Sekunde, und eine Seite, die `noindex` oder `nofollow` angibt, wird
  respektiert. Eine Seite, die eine Sitemap noch auflistet, nachdem sie `noindex`
  angibt oder verschwunden ist, wird aus der Collection entfernt.
- **Größe und Zeit.** Eine Seite über 5 MB wird nicht gelesen. Der Crawl hält bei
  `max_pages` an. Ein Sync hört nach sechs Stunden auf, die Website zu lesen, und
  ein Sync, der angehalten hat, entfernt nichts.

Jede Seite wird als Markdown-Dokument gespeichert, das ihren Text und die URL
enthält, von der sie stammt, ohne ihren Query-String. Navigation, Kopf- und Fußzeilen und Skripte bleiben
außen vor. Eine Seite wird nur neu eingebettet, wenn sich ihr Text ändert. Ein
neuer Build-Stempel oder ein Tracking-Skript im Markup zählt nicht als Änderung.

### Wer lesen kann, was sie importiert { #who-can-read-what-it-imports }

Eine Website-Quelle hat kein Credential, also reicht sie so weit, wie die Website
jedem im Internet zeigt. Über einen Login kommt sie nie hinaus. Alles, was sie
importiert, ist für jeden durchsuchbar, der die Collection durchsuchen kann, die
sie speist - wie bei jeder anderen Quelle. Siehe
[wer am Ende lesen kann, was eine Quelle aufgenommen hat](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

Importiert werden nur HTML-Seiten. Ein PDF oder eine andere Datei, die von einer
Seite verlinkt ist, wird nicht heruntergeladen.

## Git-Repository einrichten { #git-repository-setup }

Eine `git`-Quelle liest die Dokumentation eines Repositorys über HTTPS — von
GitHub, GitLab oder jedem anderen Host, der git über HTTPS ausliefert. Sie
braucht die Clone-URL und ein Access-Token, nicht die API der jeweiligen
Plattform.

### 1. Ein Token für genau ein Repository ausstellen { #1-issue-a-token-for-the-one-repository }

**Die Reichweite des Tokens ist die Reichweite der Quelle.** Alles, was die
Quelle aufnimmt, wird für jeden durchsuchbar, der die Collection lesen darf. Ein
Token, das jedes private Repository seines Besitzers lesen kann, kann also alle
davon diesem Publikum zugänglich machen. Siehe [wer am Ende lesen kann, was eine
Quelle aufgenommen
hat](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

- **GitHub:** ein fine-grained Personal Access Token, *Only select repositories*,
  mit dem einen Repository und **Contents: Read-only** als einziger Berechtigung.
- **GitLab:** ein Project Access Token auf dem einen Projekt, Rolle **Reporter**,
  nur mit dem Scope **`read_repository`**.

Geben Sie ihm ein Ablaufdatum. Läuft es ab, schlägt der nächste Sync der Quelle
mit *the repository refused the source's token* fehl, und die Abhilfe ist ein
neues Token im selben Vault-Secret.

### 2. Es im Vault ablegen { #2-add-it-to-the-vault }

Legen Sie das Token als **Git-Zugriffstoken** im Vault ab, zusammen mit dem
**Host**, zu dem es gehört: `github.com`, `gitlab.com` oder Ihr eigener Server
wie `git.example.com:8443`. Einen Host mit Nicht-ASCII-Buchstaben geben Sie in
seiner kodierten Form ein, etwa `xn--bcher-kva.example` für `bücher.example`.
Wählen Sie das Token dann im Credential-Schritt der Quelle aus. Es wird als HTTP-Header `Authorization` gesendet, nie in der URL und nie in
einer Befehlszeile, die ein anderer Prozess lesen kann.

**Der Host gehört zum Token, nicht zur Quelle.** Wer eine Quelle bearbeitet,
wählt ihre Repository-URL, und ein Token wird nur an den Host gesendet, mit dem
es abgelegt wurde. Das Bearbeiten einer Quelle kann das Token der Organisation
also nicht auf einen anderen Server richten, und keine andere Art von Schlüssel,
etwa der API key eines Modell-Providers, lässt sich für eine Git-Quelle
überhaupt auswählen.

### 3. Konfigurationsfelder des Git-Connectors { #3-git-connector-config-fields }

| Feld | Typ | Pflicht | Vorgabe | Beschreibung |
|-------|------|----------|---------|-------------|
| `repository_url` | string | Ja | -- | Die HTTPS-Clone-URL, etwa `https://github.com/acme/handbook.git`. Ohne Benutzername oder Token darin. |
| `branch` | string | Nein | `main` | Der zu lesende Branch. |
| `path_prefix` | string | Nein | -- | Ein Verzeichnis im Repository, etwa `docs`. Für das ganze Repository leer lassen. |
| `include` | list of strings | Nein | `**/*.md`, `**/*.txt` | Welche Dateien aufgenommen werden, als Muster im Stil von `.gitignore` relativ zu `path_prefix`. |

Die Vorgabe ist die Dokumentation, nicht der ganze Baum: Der Quellcode eines
Repositorys ist kein Korpus, und ihn aufzunehmen füllt eine Knowledge Base mit
Code, den niemand durchsuchen wollte. Ergänzen Sie ein Muster wie `**/*.pdf` für
ein weiteres Format, das der Parser der Collection liest. Ein Muster darf nicht
mit `!` beginnen.

Jede Datei ist ein Dokument mit der Adresse
`git://<host>/<owner>/<repo>@<branch>/<path>`, mit `:<port>` nach dem Host, wenn
der Port nicht 443 ist. Der Branch ist Teil der Adresse, sodass zwei Quellen, die zwei Branches eines Repositorys in eine Collection
lesen, getrennte Dokumente behalten.

### 4. Was ein Sync überträgt { #4-what-a-sync-transfers }

Die erste Anfrage jedes Syncs ist `git ls-remote` für den Branch — etwa ein
Kilobyte. Hat sich der Head-Commit seit dem letzten sauberen Lauf nicht bewegt,
hält der Sync dort an. Hat er sich bewegt, erstellt der Connector einen flachen,
partiellen, sparse Klon: ein Commit und nur die Dateien, auf die die
Include-Muster passen. Die Dokumentation eines Monorepos kostet daher ihre
Dokumentation, nicht seinen Quellbaum.

Bevor der Klon etwas auf die Festplatte des Workers schreibt, misst der Connector
jede Datei, die er schreiben würde. Eine Datei über der Dokumentgrenze der
Wissensbasis (`MAX_UPLOAD_SIZE_MB`, standardmäßig 100 MiB) oder insgesamt mehr als
512 MB an Dateien werden abgelehnt, und nichts wird geschrieben.

Symbolischen Links und Submodulen wird nicht gefolgt, und ein Link wird nicht als
Dokument aufgenommen.

### Netzwerkregeln { #network-rules }

Die URL muss `https://` sein. Ihr Host wird einmal aufgelöst und wie jede andere
Adresse geprüft, die ein Mandant wählt: Ein Host, der auf eine private,
Loopback- oder Link-Local-Adresse auflöst, wird beim Speichern der Quelle
abgelehnt und beim Sync erneut, und git verbindet sich nur mit den Adressen, die
diese Prüfung zugelassen hat. Der Betreiber kann einen Host im Netz des Deployments
mit [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) zulassen. Weiterleitungen wird nicht gefolgt. Ein Deployment
hinter einem Egress-Proxy (`HTTPS_PROXY`) nutzt ihn weiterhin; der Proxy löst
den Host dann selbst auf.

Das Worker-Image enthält `git`. Ein Worker aus einem anderen Image braucht `git`
2.37 oder neuer in seinem `PATH`.

## SharePoint und OneDrive einrichten { #sharepoint-and-onedrive-setup }

Eine `sharepoint`-Quelle liest eine Dokumentbibliothek über Microsoft Graph: die
Bibliothek einer SharePoint-Site oder das OneDrive einer Person, das Microsoft 365
als eigene Site führt. Sie kann die ganze Bibliothek lesen oder einen Ordner
darin. Sie meldet sich als App-Registrierung in Microsoft Entra an, die ein
Administrator Ihres Tenants einmal anlegt.

### 1. Eine App in Microsoft Entra registrieren { #1-register-an-app-in-microsoft-entra }

Öffnen Sie im [Microsoft Entra admin center](https://entra.microsoft.com)
**App registrations → New registration**. Geben Sie ihr einen Namen wie *AgenticOS
sync*, behalten Sie **Accounts in this organizational directory only** bei und
lassen Sie die Redirect-URI leer. Die Quelle meldet sich als die App selbst an,
nicht als eine Person.

Notieren Sie in der **Overview** der App die **Application (client) ID** und die
**Directory (tenant) ID**. Fügen Sie unter **Certificates & secrets** ein Client
Secret hinzu und kopieren Sie seinen **Value**. Der Wert wird nur einmal
angezeigt. Die *ID* des Secrets ist nicht das, was die Quelle braucht.

### 2. Ihr eine Site gewähren, nicht den Tenant { #2-grant-it-one-site-not-the-tenant }

**Die Reichweite der App ist die Reichweite der Quelle.** Alles, was die Quelle
aufnimmt, wird für jeden durchsuchbar, der die Collection lesen kann, die sie
speist. Siehe [wer am Ende lesen kann, was eine Quelle aufgenommen
hat](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

Fügen Sie unter **API permissions** die Microsoft-Graph-Berechtigung
**`Sites.Selected`** vom Typ **application** hinzu und erteilen Sie dafür die
Administratorzustimmung. Für sich allein liest `Sites.Selected` nichts. Ein
Administrator gewährt der App anschließend Lesezugriff auf die eine Site, die die
Quelle liest:

```http
POST https://graph.microsoft.com/v1.0/sites/{site-id}/permissions
Content-Type: application/json

{
  "roles": ["read"],
  "grantedToIdentities": [
    {"application": {"id": "<client-id>", "displayName": "AgenticOS sync"}}
  ]
}
```

Dieser Aufruf braucht `Sites.FullControl.All`, deshalb macht ihn ein
Administrator aus Graph Explorer heraus oder mit `Grant-PnPAzureADAppSitePermission`
aus PnP PowerShell, und nicht mit der App selbst.
`GET https://graph.microsoft.com/v1.0/sites/contoso.sharepoint.com:/sites/HR?$select=id`
liefert die Site-id. Ein OneDrive wird auf dieselbe Weise gewährt, über seine Site:
`contoso-my.sharepoint.com:/personal/jane_contoso_com`.

!!! danger "`Files.Read.All` oder `Sites.Read.All` macht jede Bibliothek im Tenant lesbar"

    Diese Berechtigungen werden tenantweit erteilt. Eine Quelle mit ihnen liest
    trotzdem nur die Bibliothek, die sie nennt. Aber wer die Quelle bearbeiten
    kann, kann ihre Site-URL auf jede Site und jedes OneDrive der Organisation
    richten, und der nächste Sync macht diese Bibliothek für jeden durchsuchbar,
    der die Collection lesen kann. Nichts in diesem Produkt kann erkennen, welche
    Berechtigung die App erhalten hat, denn ein Token sagt es nicht. Verwenden Sie
    `Sites.Selected` und gewähren Sie eine App pro Publikum.

### 3. Sie im Vault ablegen { #3-add-it-to-the-vault }

Legen Sie die App als **Microsoft Entra app** im Vault ab: die Tenant-id (oder die
Domain des Tenants, etwa `contoso.onmicrosoft.com`), die Client-id und den Wert
des Client Secrets. Wählen Sie sie dann im Credential-Schritt der Quelle aus. Das
Secret wird nur an `login.microsoftonline.com` gesendet, zur Anmeldung.

Ein Client Secret läuft ab, spätestens nach zwei Jahren. Ist es abgelaufen,
schlägt der nächste Sync mit *Microsoft Entra refused the app registration's
credentials (invalid_client)* fehl. Fügen Sie der App ein neues Secret hinzu und
ersetzen Sie den Wert im selben Vault-Secret. Jede Quelle, die es nutzt,
übernimmt den neuen Wert bei ihrem nächsten Sync.

### 4. Konfigurationsfelder des SharePoint-Connectors { #4-sharepoint-connector-config-fields }

| Feld | Typ | Pflicht | Vorgabe | Beschreibung |
|-------|------|----------|---------|-------------|
| `site_url` | string | Ja | -- | Die Site, etwa `https://contoso.sharepoint.com/sites/HR`, oder ein OneDrive, etwa `https://contoso-my.sharepoint.com/personal/jane_contoso_com`. Nur die Site: Eine aus dem Browser kopierte Bibliotheks- oder Seiten-URL wird abgelehnt. |
| `library` | string | Nein | die Standardbibliothek der Site | Der Name der Bibliothek, wie SharePoint ihn anzeigt, etwa `Documents`. Ein OneDrive hat nur seine Standardbibliothek. |
| `folder_path` | string | Nein | -- | Ein Ordner innerhalb der Bibliothek, etwa `Policies/HR`. Für die ganze Bibliothek leer lassen. |
| `include_subfolders` | boolean | Nein | `true` | Ob die Ordner unterhalb von `folder_path` gelesen werden. |
| `extensions` | list of strings | Nein | `.pdf`, `.docx`, `.md`, `.txt` | Welche Dateitypen aufgenommen werden. Ergänzen Sie `.pptx`, `.xlsx` oder einen anderen Typ nur, wenn der Parser der Collection ihn liest: Eine Datei, die der Parser nicht lesen kann, zählt bei jedem Sync als fehlgeschlagene Datei. |

Jede Datei ist ein Dokument mit der Adresse `sharepoint://<drive-id>/<item-id>`.
Die Adresse folgt der Datei, nicht ihrem Pfad, sodass eine Datei, die innerhalb
der Bibliothek umbenannt oder verschoben wird, ihr Dokument behält. Der nächste
Sync, der die Datei auflistet, zeigt ihren neuen Namen.

OneNote-Notizbücher und Dateien anderer Typen werden nicht aufgenommen.

### 5. Was ein Sync überträgt { #5-what-a-sync-transfers }

Jeder Sync beginnt mit dem Änderungsfeed von Microsoft Graph für die Bibliothek.
Hat sich in der Bibliothek seit dem letzten sauberen Lauf nichts geändert, hält
der Sync dort an: eine Anfrage und keine Auflistung. Der Feed umfasst die ganze
Bibliothek, weil Graph ihn nur für die Wurzel einer Bibliothek anbietet. Eine
Änderung in einem anderen Ordner derselben Bibliothek lässt den nächsten Sync
daher den Ordner der Quelle erneut auflisten.

Hat sich etwas geändert, listet der Sync den Ordner auf und lädt jede Datei der
konfigurierten Typen herunter. Eine Datei, deren Inhalt sich nicht geändert hat,
wird dann vor dem Einbetten übersprungen, sodass nur neue und geänderte Dateien
eine Einbettung kosten. Eine Datei wird von Microsoft Graph selbst
heruntergeladen (dem `contentStream` des Elements), mit dem Token der App. Die
vorab authentifizierte SharePoint-Downloadadresse wird nicht verwendet: Ein Tenant
kann sie bereits ablehnen, und Microsoft schaltet sie am 1. April 2027 ab. Eine
Datei über der Dokumentgrenze der
Wissensbasis (`MAX_UPLOAD_SIZE_MB`, standardmäßig 100 MiB) wird nicht
heruntergeladen und zählt als fehlgeschlagene Datei.

Graph bremst einen Client, der schnell liest. Eine Anfrage, die Graph drosselt
(HTTP 429) oder die mit einem 5xx oder einem Netzwerkfehler scheitert, wird
insgesamt viermal versucht, und der Sync wartet so lange, wie Graphs
`Retry-After` verlangt, bis zu einer Minute. Ein Ordner, der sich dann immer noch
nicht auflisten lässt, wird im Sync-Protokoll genannt, und dieser Sync entfernt
nichts, weil die Dateien in diesem Ordner nicht gesehen wurden. Die Dateien in
den anderen Ordnern werden trotzdem aufgenommen.

Eine Datei, die nach der Auflistung und vor ihrem Download gelöscht wurde, wird
entfernt wie eine Datei, die die Auflistung nicht genannt hat.

### Netzwerk { #network }

Der Worker braucht ausgehendes HTTPS zu `login.microsoftonline.com` und
`graph.microsoft.com`. Mit den `*.sharepoint.com`-Hosts Ihres Tenants verbindet er
sich nicht. Nichts, was
der Bearbeiter einer Quelle eintippt, wird zu einer Adresse, mit der sich der
Worker verbindet: Die Site-URL ist nur ein Name, den Graph nachschlägt. Die
nationalen Clouds von Microsoft, etwa US Government und China, nutzen andere Hosts
und werden nicht unterstützt.

## Dropbox einrichten { #dropbox-setup }

Eine `dropbox`-Quelle liest einen oder mehrere Ordner eines Dropbox-Kontos über
die Dropbox-API. Sie meldet sich als Dropbox-App an, die ein Administrator der
Organisation einmal anlegt, mit der Autorisierung, die ein Dropbox-Konto der App
erteilt hat. Sie liest die eigene Dropbox dieses Kontos (**Personal**) oder, für
ein Mitglied eines Dropbox-Teams, die geteilten Ordner des Teams (**Team space**).

### 1. Eine Dropbox-App anlegen { #1-create-a-dropbox-app }

1. Öffnen Sie die [Dropbox App Console](https://www.dropbox.com/developers/apps)
   und klicken Sie auf **Create app**.
2. Wählen Sie **Scoped access**.
3. Wählen Sie die Art des Zugriffs, den die App braucht:
    - **App folder**: Die App sieht nur ihren eigenen Ordner, `Apps/<app name>`
      im Konto. Nehmen Sie diese Art, wenn Sie die Dokumente dort ablegen können.
    - **Full Dropbox**: Die App sieht alles, was das autorisierende Konto öffnen
      kann, auch geteilte Ordner. Eine Quelle im Team space braucht diese Art.
4. Geben Sie der App einen Namen und klicken Sie auf **Create app**.

Die Art des Zugriffs lässt sich nicht mehr ändern, nachdem die App angelegt ist.

!!! danger "Die Reichweite der App ist die Reichweite der Quelle"

    Alles, was die Quelle aufnimmt, wird für jeden durchsuchbar, der die
    Collection lesen kann, die sie speist. Eine Full-Dropbox-App liest alles, was
    das autorisierende Konto öffnen kann, und wer die Quelle bearbeitet, wählt die
    Ordner. Nehmen Sie App-folder-Zugriff, wo es geht. Andernfalls autorisieren
    Sie mit einem Konto, das nur öffnen kann, was die Collection enthalten soll.
    Siehe [wer am Ende lesen kann, was eine Quelle aufgenommen
    hat](../file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

### 2. Ihr drei Berechtigungen geben { #2-give-it-three-permissions }

Haken Sie auf dem Tab **Permissions** der App diese drei Berechtigungen an und
klicken Sie dann auf **Submit**:

| Berechtigung | Wofür die Quelle sie nutzt |
|---|---|
| `files.metadata.read` | Ordner und Dateien auflisten |
| `files.content.read` | Dateien herunterladen und Paper-Dokumente exportieren |
| `account_info.read` | Den Team space finden und den Namen des eigenen Ordners des Kontos |

Der Vault fragt Dropbox beim Autorisieren nach allen dreien, also haken Sie alle
drei an, bevor Sie autorisieren. Eine später angehakte Berechtigung gehört nicht
zu einer früheren Autorisierung: Autorisieren Sie das Credential im Vault erneut.

### 3. Die Redirect-URI registrieren { #3-register-the-redirect-uri }

Klicken Sie im Vault auf **Schlüssel hinzufügen** (Add a key) und wählen Sie die
Art **Dropbox app**. Der Dialog zeigt eine **Redirect-URI**,
`<FRONTEND_URL>/api/secrets/dropbox/callback`. Tragen Sie sie auf dem Tab
**Settings** der App unter **OAuth 2 → Redirect URIs** ein, genau so, wie der
Vault sie zeigt. Dropbox schickt den Browser nur an eine dort registrierte
Adresse zurück.

Dropbox akzeptiert eine `http`-Adresse nur für `localhost`. Ein Deployment, das
auf einem anderen Host über reines `http` ausgeliefert wird, kann nicht aus dem
Vault autorisieren. Liefern Sie es über `https` aus, oder fügen Sie stattdessen
ein Refresh-Token ein, wie unter [Eine Dropbox-App
autorisieren](../secrets.md#authorizing-a-dropbox-app) beschrieben.

### 4. Weitere Konten autorisieren lassen { #4-let-more-accounts-authorize-it }

Eine neue App ist im Entwicklungsstatus, und Dropbox lässt nur wenige Konten sie
autorisieren. Danach bekommt jedes weitere Konto bei Dropbox *This app has
reached its user limit*. Klicken Sie auf dem Tab **Settings** der App neben
**Development users** auf **Enable additional users**, bevor andere Mitglieder
sie autorisieren.

### 5. Sie aus dem Vault autorisieren { #5-authorize-it-from-the-vault }

1. Geben Sie im Vault-Dialog einen Namen für das Credential ein, dazu **App-Key**
   und **App-Secret** vom Tab **Settings** der App.
2. Klicken Sie auf **Mit Dropbox autorisieren** (Authorize with Dropbox). Melden
   Sie sich bei Dropbox mit dem Konto an, das die Quelle liest, und erlauben Sie
   die App.
3. Zurück im Vault zeigt der Dialog **Mit Dropbox autorisiert** (Authorized with
   Dropbox). Prüfen Sie den Namen und klicken Sie auf **Speichern** (Save).

Das Credential existiert erst, nachdem Sie auf **Speichern** geklickt haben.
[Eine Dropbox-App autorisieren](../secrets.md#authorizing-a-dropbox-app)
beschreibt, was **Abbrechen**, ein geschlossener Tab und eine fehlgeschlagene
Autorisierung bewirken und wie Sie ein Credential erneut autorisieren.

Legen Sie dann die Quelle an und wählen Sie dieses Credential in ihrem
Credential-Schritt. Klicken Sie auf **Verbindung testen**, um die Ordner vor dem
Speichern zu prüfen.

### 6. Konfigurationsfelder des Dropbox-Connectors { #6-dropbox-connector-config-fields }

| Feld | Typ | Pflicht | Standard | Beschreibung |
|-------|------|----------|---------|-------------|
| `folders` | Liste von Strings | Ja | -- | Die zu lesenden Ordner, im Assistenten einer pro Zeile, jeder beginnt mit `/`, z. B. `/Handbook`. `/` ist der ganze Bereich. Höchstens 20. |
| `space` | `personal` oder `team` | Nein | `personal` | **Personal** liest die eigene Dropbox des Kontos. **Team space** liest die geteilten Ordner des Teams. |
| `include_subfolders` | boolean | Nein | `true` | Auch die Ordner in jedem Ordner lesen, in beliebiger Tiefe. |
| `include` | Liste von Strings | Nein | `*.pdf`, `*.docx`, `*.md`, `*.txt`, `*.paper` | Welche Dateien gelesen werden. Siehe [Einschluss- und Ausschlussmuster](#include-and-exclude-patterns). |
| `exclude` | Liste von Strings | Nein | -- | Welche Dateien ausgelassen und welche Ordner nicht betreten werden. |

### Ordner und Pfade { #folders-and-paths }

Geben Sie jeden Ordner als Pfad ein, der mit `/` beginnt. Groß- und
Kleinschreibung zählen nicht, daher wird ein Ordner abgelehnt, der zweimal in
zwei Schreibweisen aufgeführt ist. Dropbox-IDs und Namespaces (`id:`, `ns:`)
werden ebenfalls abgelehnt: Benennen Sie Ordner über ihren Pfad.

`/` ist der ganze Bereich. Bei einer App mit App-folder-Zugriff ist `/` der
eigene Ordner der App, der leer ist, bis Sie Dateien hineinlegen.

In **Personal** geben Sie Pfade so ein, wie Dropbox sie zeigt. Auf einem
Team-Konto zeigt Dropbox Ihren eigenen Ordner unter Ihrem Namen, ein Pfad kann
also damit beginnen, z. B. `/Jane Doe/Handbook`. Die Quelle versucht zuerst den
Pfad, wie Sie ihn eingegeben haben. Hat Dropbox unter diesem Pfad keinen Ordner,
schlägt die Quelle den eigenen Ordner des Kontos nach und versucht den Pfad ohne
dessen Namen, z. B. `/Handbook`. Dieses Nachschlagen braucht
`account_info.read`. Ohne diese Berechtigung wird nur der Pfad wie eingegeben
versucht.

Überschneiden sich zwei konfigurierte Ordner, z. B. `/Policies` und
`/Policies/HR`, durchläuft der Sync die gemeinsamen Ordner zweimal. Jede Datei
wird trotzdem nur einmal gelesen, und ein Pfadmuster passt relativ zu dem
konfigurierten Ordner, der sie zuerst aufgelistet hat.

### Personal und Team space { #personal-and-team-space }

**Personal** liest die eigene Dropbox des Kontos, einschließlich der Dateien auf
oberster Ebene.

**Team space** liest die geteilten Ordner des Teams und alle Dateien auf der
obersten Ebene des Team space. `/` ist die oberste Ebene des Team space, z. B.
ist `/Marketing` ein Team-Ordner. Der eigene Ordner des Kontos wird dort ebenfalls
aufgeführt, und Team space lässt ihn aus, wie auch immer er heißt. Ein
konfigurierter Ordner, der der eigene Ordner des Kontos ist oder darin liegt,
wird abgelehnt. Lesen Sie ihn mit einer Personal-Quelle und demselben Pfad.

In einem Team ohne eigenen Team space, in dem die Team-Ordner im eigenen Ordner
jedes Mitglieds liegen, liest Team space dasselbe wie Personal.

Beide Bereiche lesen mit dem Zugriff des autorisierenden Kontos:

- Eine Quelle sieht nur, was dieses Konto öffnen kann. Ein Ordner, den das Konto
  nicht öffnen kann, wird übersprungen.
- Bei Dropbox endet die Autorisierung, wenn das Mitglied das Team verlässt oder
  gesperrt wird oder wenn ein Team-Administrator die App trennt. Die Quelle liest
  dann nicht mehr.
- Inhalte, die mit dem Konto geteilt, aber nicht zu seiner Dropbox hinzugefügt
  wurden, werden nicht gelesen.

Eine Quelle im Team space braucht:

- Eine App mit **Full Dropbox**-Zugriff.
- Eine Autorisierung, die `account_info.read` enthält. Ein Credential, das ohne
  diese Berechtigung autorisiert wurde, etwa ein Refresh-Token, das aus einer App
  ohne sie eingefügt wurde, scheitert mit einer Meldung, die die Berechtigung
  nennt. Haken Sie sie auf dem Tab **Permissions** der App an, klicken Sie auf
  Submit und autorisieren Sie das Credential erneut.

Eine Datei gehört zu dem Bereich, dessen Auflistung sie liefert. Ändern Sie den
**Space** einer Quelle, liest der nächste Sync die Quelle erneut. Eine Datei, die
in beiden Bereichen aufgeführt ist, behält ihr Dokument. Ein Dokument, das der
neue Bereich nicht auflistet, wird entfernt, aber erst nach einer vollständigen
Auflistung.

!!! note "Nicht unterstützt"

    Eine team-verknüpfte App, die ein Administrator mit Team-Berechtigungen für
    das ganze Team verbindet, wird nicht unterstützt. Eine Quelle liest immer als
    ein Mitglied, nie als Administrator das ganze Team.

### Einschluss- und Ausschlussmuster { #include-and-exclude-patterns }

Jede Liste nimmt ein Muster pro Zeile. Groß- und Kleinschreibung zählen nicht.

- Ein Muster **ohne** `/` passt auf den Namen einer Datei oder eines Ordners in
  beliebiger Tiefe: `*.pdf` passt auf jedes PDF, und `Archive` auf jeden Ordner
  namens Archive.
- Ein Muster **mit** `/` passt auf den Pfad unterhalb des konfigurierten Ordners:
  `Policies/**/*.md` passt auf die Markdown-Dateien irgendwo unter `Policies`.

Eine Datei, die auf ein Ausschlussmuster passt, wird nicht gelesen. Ein Ordner,
der auf ein Ausschlussmuster passt, wird nicht betreten, also wird nichts darunter
aufgelistet:

| Ausschlussmuster | Wirkung |
|---|---|
| `Archive` | Kein Ordner namens `Archive` wird betreten, in welcher Tiefe auch immer. |
| `Archive/**` | Die Dateien im Ordner `Archive` auf der obersten Ebene des konfigurierten Ordners werden nicht gelesen und seine Unterordner nicht betreten, aber der Sync listet den Ordner `Archive` selbst noch auf. Um ihn ganz auszulassen, nehmen Sie `Archive`, das auch tiefere Ordner dieses Namens auslässt. |
| `*.tmp` | Dateien, die auf `.tmp` enden, werden nicht gelesen. |

Ein Muster darf nicht mit `!` oder `#` beginnen. Eine Liste enthält höchstens 100
Muster, jedes höchstens 200 Zeichen lang, ohne `..`-Segmente. Nehmen Sie einen
Typ nur in `include` auf, wenn der Parser der Collection ihn liest: Eine Datei,
die der Parser nicht lesen kann, scheitert bei jedem Sync.

### Was ein Sync liest und überträgt { #what-a-sync-reads-and-transfers }

Jede Datei ist ein Dokument mit der Adresse `dropbox://<file id>`. Die ID folgt
der Datei, sodass eine umbenannte oder verschobene Datei ihr Dokument behält und
ihren neuen Namen zeigt.

Jeder Sync beginnt mit dem Änderungsfeed von Dropbox, ein Cursor pro
konfiguriertem Ordner. Hat sich seit dem letzten sauberen Lauf kein Ordner
geändert, hält der Sync dort an: eine Anfrage pro Ordner und im Team space eine
weitere, um den Team space zu finden. Hat sich etwas geändert, listet der Sync die
Ordner auf. Eine Datei, deren Content-Hash unverändert ist, wird ohne Download
übersprungen.

**Dropbox Paper**-Dokumente werden als Markdown gelesen und als `<name>.md`
gespeichert. Paper speichert eine Bearbeitung erst einige Zeit, nachdem Sie
aufgehört haben zu tippen, in seine Datei, daher kann eine Bearbeitung den Sync
einen Lauf später erreichen. Ein Paper-Dokument wird nur gelesen, wenn es in
Dropbox eine `.paper`-Datei ist. In einem Team space muss das Team dafür
Paper-Dokumente als Dateien speichern.

Andere Dokumente, die sich nur im Browser öffnen, etwa Google Docs oder in Dropbox
erstellte Office-Dateien, lassen sich nicht herunterladen. Wählen Ihre
Einschlussmuster eines davon aus, scheitert es für sich allein, und das
Sync-Protokoll nennt es. Lassen Sie es mit einem Ausschlussmuster aus.

Außerdem:

- Symbolischen Links wird nicht gefolgt.
- Eine Datei über der Dokumentgrenze der Wissensbasis (`MAX_UPLOAD_SIZE_MB`,
  standardmäßig 100 MiB) wird nicht heruntergeladen und zählt als fehlgeschlagene
  Datei.
- Eine Datei, deren Name länger als 255 Bytes ist, scheitert für sich allein. Ein
  Buchstabe außerhalb von ASCII belegt zwei bis vier Bytes, daher kann ein solcher
  Name kürzer als 255 Buchstaben sein.
- Eine Anfrage, die Dropbox drosselt (HTTP 429) oder die mit einem 5xx oder einem
  Netzwerkfehler scheitert, wird insgesamt viermal versucht. Der Sync wartet so
  lange, wie Dropbox verlangt, bis zu fünf Minuten.
- Ein Ordner unterhalb eines konfigurierten Ordners, der sich nicht auflisten
  lässt, wird im Sync-Protokoll genannt, und dieser Sync entfernt nichts. Ein
  konfigurierter Ordner, der sich nicht auflisten lässt, lässt den Sync scheitern.

### Netzwerk { #network }

Der Worker braucht ausgehendes HTTPS zu `api.dropboxapi.com` und
`content.dropboxapi.com`. Der Browser der Person, die die App autorisiert, ruft
`www.dropbox.com` auf. Nichts, was der Bearbeiter einer Quelle eintippt, wird zu
einer Adresse, mit der sich der Worker verbindet, und Weiterleitungen wird nicht
gefolgt.

## API-Referenz { #api-reference }

Alle Endpunkte für Sync-Quellen liegen unter `/api/v1/rag/sync/`. Das Auflisten
verlangt `collections:view`, und alles, was eine Quelle verändert, verlangt
`collections:edit`. Eine Adminrolle kommt darin nicht vor. Die Absätze unten
sagen, welche Quellen jeweils erreicht werden. Siehe
[wer eine Collection erreichen darf](../file-processing.md#who-may-reach-a-collection).

`GET /api/v1/rag/sync/sources` listet alle Quellen einschließlich nicht zugeordneter Vorlagen nur mit `connections:manage`. Sonst erscheinen nur Quellen lesbarer Bases. Anlegen, Lösen, Bearbeiten, Löschen und Klonen einer nicht zugeordneten Vorlage erfordert **Manage connections**. Zugeordnete Quellen erfordern Bearbeitungszugriff auf ihre Base, auch über `/org/integrations`; die Organisationsberechtigung umgeht diesen Zugriff nicht. Beim Klonen werden Quelle und Ziel getrennt geprüft.

Quelländerungen prüfen entfernte Adressen vor dem Setzen von Schreibsperren. Der gesperrte Schreibvorgang prüft die validierte Revision und verweigert veraltete Änderungen. Eingereihte Synchronisierungen prüfen vor der Verarbeitung ihr ursprüngliches Ziel erneut. Konto- und Organisationslöschungen verwenden dieselben Eigentumsregeln und Sperren wie das Löschen einer Base; auch CLI-Ingestion zeichnet die Herkunft auf und beachtet diese Sperren.

Der Sync-Verlauf behält die auslösende Organisation und Ziel-Base nach dem Löschen einer Quelle. Ein Lauf ohne Quelle ist nur bei nachgewiesenem Eigentum und Zugriff auf diese Base sichtbar. Alte quellenlose Logs ohne nachweisbaren Eigentümer bleiben verborgen; ein gemeinsamer Collection-Name weist sie keiner Organisation zu.

### CRUD für Sync-Quellen { #sync-sources-crud }

| Methode | Endpunkt | Beschreibung |
|--------|----------|-------------|
| `GET` | `/api/v1/rag/sync/sources` | Sync-Quellen auflisten (alle mit `connections:manage`) |
| `POST` | `/api/v1/rag/sync/sources` | Eine neue Sync-Quelle anlegen |
| `PATCH` | `/api/v1/rag/sync/sources/{id}` | Eine vorhandene Sync-Quelle ändern |
| `DELETE` | `/api/v1/rag/sync/sources/{id}` | Eine Sync-Quelle löschen |
| `POST` | `/api/v1/rag/sync/sources/{id}/trigger` | Einen Sync von Hand auslösen |

### Connectoren und Protokolle { #connectors-logs }

| Methode | Endpunkt | Beschreibung |
|--------|----------|-------------|
| `GET` | `/api/v1/rag/sync/connectors` | Verfügbare Connector-Typen samt Konfigurationsschema auflisten |
| `GET` | `/api/v1/rag/sync/logs` | Die Sync-Historie auflisten (nach `collection_name` filterbar) |
| `DELETE` | `/api/v1/rag/sync/{sync_id}` | Einen laufenden Sync abbrechen (siehe [Einen Sync abbrechen](#cancelling-a-sync)) |
| `POST` | `/api/v1/kb/{kb_id}/sync-sources/check` | Eine Verbindung testen, bevor eine Quelle an einer Wissensbasis gespeichert wird; braucht Schreibzugriff auf die Wissensbasis. Speichert nichts |
| `POST` | `/api/v1/org/integrations/check` | Derselbe Test für eine Integration, mit `connections:manage` |

Ein Verbindungstest nimmt `connector_type`, `config` und `secret_id` und antwortet
mit `ok` und `findings`, den Sätzen, die sagen, was gescheitert ist. SharePoint und
Dropbox lassen sich testen; die Connector-Liste sagt mit `can_check`, welche.

### Beispiel: eine Quelle über die API anlegen { #example-create-a-source-via-api }

```bash
curl -X POST http://localhost:8000/api/v1/rag/sync/sources \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Legal Drive",
    "connector_type": "gdrive",
    "collection_name": "legal",
    "config": {
      "folder_id": "1abc123def",
      "include_subfolders": true
    },
    "sync_mode": "new_only",
    "schedule_minutes": 120
  }'
```

### Beispiel: einen Sync über die API auslösen { #example-trigger-a-sync-via-api }

```bash
curl -X POST http://localhost:8000/api/v1/rag/sync/sources/{source_id}/trigger \
  -H "Authorization: Bearer $TOKEN"
```

### Beispiel: die Sync-Historie ansehen { #example-check-sync-history }

```bash
curl http://localhost:8000/api/v1/rag/sync/logs?limit=10 \
  -H "Authorization: Bearer $TOKEN"
```

### Beispiel: verfügbare Connectoren ermitteln { #example-discover-available-connectors }

```bash
curl http://localhost:8000/api/v1/rag/sync/connectors \
  -H "Authorization: Bearer $TOKEN"
```

Die Antwort enthält das `config_schema` jedes Connectors, aus dem das Frontend
seine dynamischen Formulare erzeugt. Es ist auch nützlich, um Integrationen
programmatisch zu bauen.

## Eine Quelle ändern { #updating-a-source }

Mit `PATCH` ändern Sie eine beliebige Teilmenge der Felder einer vorhandenen
Quelle:

```bash
curl -X PATCH http://localhost:8000/api/v1/rag/sync/sources/{source_id} \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "sync_mode": "full",
    "schedule_minutes": 60,
    "is_active": false
  }'
```

Änderbare Felder: `name`, `config`, `sync_mode`, `schedule_minutes`,
`is_active`, `collection_name`.

Ein neuer `collection_name` verschiebt die Quelle in die Wissensbasis, zu der dieser
Name für Ihre Organisation aufgelöst wird und auf die Sie Schreibrechte haben müssen;
`null` trennt sie von jeder Basis, und eine Quelle ohne Basis synchronisiert nicht.

Setzen Sie `is_active` auf `false`, um eine Quelle anzuhalten, ohne sie zu
löschen. Eine pausierte Quelle kann weder nach Zeitplan noch über API oder CLI
synchronisiert werden. Die Konsole kennzeichnet sie als **Pausiert** mit dem Tag
der Pause, deaktiviert die Sync-Schaltfläche und bietet **Fortsetzen** an, das
`is_active` wieder auf `true` setzt; die API liefert diesen Tag als `paused_at`. Ein Job
in der Warteschlange prüft den Zustand vor dem Herunterladen erneut und endet
mit einem Fehler, wenn die Quelle während der Wartezeit pausiert wurde. Eine
bereits gestartete Synchronisierung wird nicht unterbrochen. Setzen Sie
`is_active` auf `true`, um neue Synchronisierungen zu erlauben.

Beim Auflösen eines Sammlungsnamens wird die älteste Basis in der Organisation
der Quelle gewählt, ersatzweise eine Basis mit App-Geltungsbereich. Gleiche
Erstellungszeiten werden nach Basis-ID geordnet. Die API verweigert die
Zuordnung einer Quelle über den Sammlungsnamen, wenn mehrere passende Basen
dieselbe älteste Erstellungszeit haben. Verwenden Sie eine Wissensbasis mit
eindeutigem Sammlungsnamen, um diese Mehrdeutigkeit zu beseitigen.

## Sync-Vorgänge überwachen { #monitoring-sync-operations }

Jeder Sync erzeugt einen `SyncLog`-Eintrag mit den folgenden Feldern:

| Feld | Beschreibung |
|-------|-------------|
| `source` | Connector-Typ oder `"local"` für die Aufnahme über die CLI |
| `collection_name` | Die Ziel-Collection |
| `status` | `running`, `done`, `error` oder `cancelled` |
| `mode` | `full`, `new_only` oder `update_only` |
| `total_files` | Anzahl der gefundenen Dateien |
| `ingested` | Erfolgreich aufgenommen (neu) |
| `updated` | Erfolgreich erneut aufgenommen (ersetzt) |
| `skipped` | Übersprungen (bereits vorhanden oder unverändert) |
| `failed` | Aufnahme fehlgeschlagen, einschließlich Seiten oder Dateien, die die Auflistung nicht lesen konnte, und Dokumenten, die nicht entfernt werden konnten |
| `removed` | Entfernt, weil die Quelle sie nicht mehr auflistet (siehe [was ein Sync entfernt](#what-a-sync-removes)) |
| `error_message` | Was schiefging oder warum nichts entfernt wurde. Ein Lauf kann `done` sein und trotzdem eine Meldung tragen, etwa wenn ein Crawl an seinem Seitenlimit angehalten hat |
| `started_at` | Wann der Sync begann |
| `completed_at` | Wann der Sync endete |

Die Protokolle sehen Sie in der Ausgabe der CLI oder über die API:

```bash
curl http://localhost:8000/api/v1/rag/sync/logs?collection_name=legal&limit=5 \
  -H "Authorization: Bearer $TOKEN"
```

### Die Zeile einer Quelle in der Wissensbasis { #a-sources-row-in-the-knowledge-base }

Die Zeile einer Quelle auf dem Tab **Sync** der Wissensbasis zeigt ihren neuesten
Lauf: läuft, solange ein Sync im Gange ist, dann, wie er endete. Ein Fehler zeigt
den Grund dieses Laufs. Die Sync-Historie der Zeile aktualisiert sich, während ein
Lauf im Gange ist, ohne dass Sie die Seite neu laden.

Lehnt der Dienst das Credential der Quelle ab, sagt die Zeile außerdem *The
credential was refused on <date>. Fix it in the Vault.*, mit einem Link zum
Vault. SharePoint- und Dropbox-Quellen melden das. Die Zeile bleibt, bis sich ein
Sync wieder anmeldet oder bis Sie ein anderes Credential für die Quelle wählen.

## Eigene Connectoren ergänzen { #adding-custom-connectors }

Um einen neuen Connector-Typ zu ergänzen (etwa Notion, Confluence),
siehe [Einen Sync-Connector ergänzen](./add-sync-connector.md).

Die Kurzfassung:

1. Legen Sie in `app/services/rag/connectors/` eine Klasse an, die von
   `BaseSyncConnector` erbt.
2. Implementieren Sie `list_files()`, `_fetch()` und optional
   `validate_config()`.
3. Deklarieren Sie `SECRET_KIND` — welche Art von Vault-Secret sie
   authentifiziert — und ein `CONFIG_MODEL`, ein Pydantic-Modell, das sagt, wie
   die Dokumente zu finden sind. Das Credential ist nie eines seiner Felder.
4. Tragen Sie sie in `CONNECTOR_REGISTRY` in
   `app/services/rag/connectors/__init__.py` ein.

Einmal eingetragen, erscheint der Connector selbsttätig in der CLI, in der API
und in der Oberfläche.

## Fehlersuche { #troubleshooting }

### "No sync sources configured" { #no-sync-sources-configured }

Sie haben noch keine Quellen angelegt. Legen Sie eine mit `rag-source-add` (CLI)
oder `POST /api/v1/rag/sync/sources` (API) an.

### "Unknown connector type" { #unknown-connector-type }

Der angegebene Connector-Typ steht nicht in `CONNECTOR_REGISTRY`. Prüfen Sie die
verfügbaren Typen mit `rag-sources` oder `GET /api/v1/rag/sync/connectors`.
Google Drive (`gdrive`) ist verfügbar.
S3 (`s3`) ist verfügbar.
Website (`web`) ist verfügbar.
Git (`git`) ist verfügbar.
SharePoint und OneDrive (`sharepoint`) ist verfügbar.
Dropbox (`dropbox`) ist verfügbar.

### Google Drive: "this source has no credential" { #google-drive-this-source-has-no-credential }

Die `secret_id` der Quelle ist leer, oder das benannte Vault-Secret wurde
gelöscht. Legen Sie das Dienstkonto-JSON im Vault ab und wählen Sie es im
Credential-Schritt der Quelle aus — `GOOGLE_DRIVE_CREDENTIALS_FILE` tritt nicht
an seine Stelle, und nur der CLI-Befehl `rag-sync-gdrive` liest diese
Einstellung.

### "A Google Drive source needs a service account credential" { #a-google-drive-source-needs-a-service-account-credential }

Die `secret_id` benennt ein Credential der falschen Art — etwa ein
AWS-Schlüsselpaar. Eine Drive-Quelle nimmt ein `gcp_service_account`, eine
S3-Quelle ein `aws_credentials`-Paar; der Assistent bietet nur die passenden an,
sodass dies über die API erreichbar ist.

### Google Drive: "folder ID may contain only letters, digits, '-' and '\_'" { #google-drive-folder-id-may-contain-only-letters-digits-and-_ }

Der Wert ist keine Drive-Folder-ID. Nehmen Sie sie aus der Ordner-URL: Sie ist
das letzte Segment, und nichts sonst aus dieser URL gehört in das Feld.

### Google Drive: "Cannot access folder" { #google-drive-cannot-access-folder }

Vergewissern Sie sich, dass Sie den Ordner für die E-Mail-Adresse des
Dienstkontos freigegeben haben. Das Dienstkonto braucht mindestens
Viewer-Zugriff.

### S3: "Cannot access bucket" { #s3-cannot-access-bucket }

Prüfen Sie, ob `S3_RAG_ACCESS_KEY`, `S3_RAG_SECRET_KEY` und `S3_RAG_ENDPOINT` in
der `.env` richtig gesetzt sind. Achten Sie bei MinIO darauf, dass der Endpunkt
den Port enthält (etwa `http://localhost:9000`).

### Website: "resolves to private/internal address" { #website-resolves-to-privateinternal-address }

Die Start-URL oder die Sitemap zeigt in das Netz des Deployments, oder ihr Name
löst dorthin auf. Eine Website-Quelle liest nur öffentliche Adressen, es sei denn, der Betreiber
trägt den Host der Website in [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) ein. Sonst veröffentlichen Sie ihre Seiten an
einem öffentlichen Ort oder laden Sie die Dateien direkt hoch.

### Website: "The site's robots.txt could not be read, so it was not crawled" { #website-the-sites-robotstxt-could-not-be-read-so-it-was-not-crawled }

`/robots.txt` auf dem Host der Start-URL lief dreimal hintereinander in eine
Zeitüberschreitung oder antwortete mit einem Serverfehler (5xx). Der Crawler rät
nicht, was eine unerreichbare robots.txt erlauben würde, also bricht der Lauf ab.
Eine fehlende robots.txt (404) oder eine verbotene (403) bedeutet keine Regeln,
und der Crawl läuft weiter.

### Website: "The start URL … did not lead to an HTML page" { #website-the-start-url-did-not-lead-to-an-html-page }

Die Start-URL antwortete mit 404, leitete auf einen anderen Host oder aus
`path_prefix` heraus weiter oder lieferte etwas anderes als HTML. Öffnen Sie sie
in einem Browser und nehmen Sie dann die Adresse, bei der sie landet, als
`root_url`.

### Website: "robots.txt does not allow the start URL" { #website-robotstxt-does-not-allow-the-start-url }

Die Website bittet Crawler, diesen Pfad zu meiden. Wählen Sie eine Start-URL, die
die Website erlaubt, oder bitten Sie den Besitzer der Website, `AgenticOS-Crawler`
zuzulassen.

### Website: "… answered HTTP 403" oder "… could not be reached" { #website-answered-http-403-or-could-not-be-reached }

Die Seite verlangt einen Login, oder die Website hat den Crawler abgewiesen. War
die Antwort eine Zeitüberschreitung, 429 oder 5xx, schlug sie nach drei Versuchen
fehl. Jede solche Seite zählt als fehlgeschlagene Datei. In diesem Lauf wird
nichts entfernt, weil die Seiten dahinter nicht gesehen wurden.

### "The source could not be listed completely, so documents it may no longer hold were kept" { #the-source-could-not-be-listed-completely-so-documents-it-may-no-longer-hold-were-kept }

Die Auflistung brach vorzeitig ab: Ein Crawl erreichte `max_pages`, einige
Seiten konnten nicht gelesen werden, oder ein SharePoint- oder Dropbox-Ordner ließ
sich nicht auflisten. Was gefunden wurde, ist aufgenommen, und nichts wurde entfernt. Bei
einer Website erhöhen Sie `max_pages` oder grenzen den Crawl mit `path_prefix`
ein, bis ein Lauf ohne diese Meldung endet. Bei SharePoint siehe den Eintrag für
diesen Ordner weiter unten.

### Git: "The repository refused the source's token" { #git-the-repository-refused-the-sources-token }

Das Token ist abgelaufen, wurde widerrufen oder kann dieses Repository nicht
lesen. Stellen Sie ein neues aus, wie unter
[Git-Repository einrichten](#git-repository-setup) beschrieben, und ersetzen Sie
den Wert des Vault-Secrets, das die Quelle nutzt; jede Quelle mit diesem Secret
übernimmt ihn bei ihrem nächsten Sync.

### Git: "The repository was not found, or the source's token cannot see it" { #git-the-repository-was-not-found-or-the-sources-token-cannot-see-it }

Prüfen Sie zuerst die Clone-URL. Ein privates Repository antwortet einem Token,
das es nicht lesen kann, mit *not found* statt mit *forbidden*, deshalb zeigt
sich ein fine-grained Token, das für ein anderes Repository ausgestellt wurde,
auf diese Weise.

### Git: "The repository has no branch named …" { #git-the-repository-has-no-branch-named }

Das Feld `branch` nennt einen Branch, den das Repository nicht hat. Die Vorgabe
ist `main`; der Standard-Branch eines älteren Repositorys heißt womöglich
`master`.

### Git: "… is … MB, and a synced file may be at most … MB" { #git-is-mb-and-a-synced-file-may-be-at-most-mb }

Eine Datei, auf die die Include-Muster passen, ist größer als die Dokumentgrenze
der Wissensbasis. Schränken Sie `include` oder `path_prefix` so ein, dass die
Datei wegfällt. Für diesen Sync wurde nichts geschrieben.

### Git: "… over the … MB one sync may check out" { #git-over-the-mb-one-sync-may-check-out }

Alle Dateien, auf die die Include-Muster passen, sind zusammen größer als 512 MB.
Schränken Sie `include` oder `path_prefix` ein, oder teilen Sie das Repository auf
mehrere Quellen mit je eigenem Präfix auf.

### Git: "This token was added for …, and the repository is on …" { #git-this-token-was-added-for-and-the-repository-is-on }

Das Repository der Quelle liegt auf einem anderen Host als dem, mit dem ihr Token
abgelegt wurde. Entweder ist die URL falsch, oder die Quelle braucht ein Token,
das für diesen Host abgelegt wurde. An den Host des Repositorys wurde nichts
gesendet.

### Git: "A Git source needs a Git access token" { #git-a-git-source-needs-a-git-access-token }

Die Quelle nennt ein Secret einer anderen Art, etwa einen API key. Legen Sie das
Token als **Git-Zugriffstoken** mit seinem Host ab und wählen Sie dieses aus.

### "Another sync of this source is still running" { #another-sync-of-this-source-is-still-running }

Ein Lauf wurde ausgelöst, während ein anderer Lauf derselben Quelle noch im Gang
war, also ist er nicht gestartet. Der laufende Lauf endet regulär; lösen Sie
danach erneut aus, falls sich die Quelle in der Zwischenzeit geändert hat.

### Git: "… resolves to a private address" { #git-resolves-to-a-private-address }

Der Host des Repositorys löst innerhalb des Netzwerks des Deployments auf, also
wird die Quelle abgelehnt. Ein selbst betriebener Git-Server unter einer internen
Adresse ist für eine Sync-Quelle nicht erreichbar, es sei denn, der Betreiber
trägt seinen Host in [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) ein.

### Git: "git is not installed on this worker" { #git-git-is-not-installed-on-this-worker }

Der Worker läuft aus einem Image ohne `git`. Das mitgelieferte
`backend/Dockerfile` installiert es; einem eigenen Image muss es hinzugefügt
werden.

### Git: ein Sync endete ohne verarbeitete Dateien { #git-a-sync-finished-with-no-files-processed }

Der Head-Commit des Branches ist derjenige, den der letzte saubere Lauf unter
derselben Konfiguration gelesen hat, also gab es nichts zu tun. Stellen Sie die
Quelle für einen Lauf auf `full`, um ungeachtet dessen wieder alles zu lesen.

### SharePoint: "Microsoft Entra refused the app registration's credentials (…)" { #sharepoint-microsoft-entra-refused-the-app-registrations-credentials }

Microsoft Entra hat die App nicht angemeldet. `invalid_client` bedeutet meist,
dass das Client Secret abgelaufen ist oder der Vault die ID des Secrets statt
seines Werts enthält. `unauthorized_client` oder `invalid_request` bedeutet meist,
dass die Tenant-id oder die Client-id falsch ist. Prüfen Sie die drei Werte gegen
die **Overview** und **Certificates & secrets** der App und ersetzen Sie sie im
Vault-Secret.

### SharePoint: "Microsoft Graph did not accept the app's token for …" { #sharepoint-microsoft-graph-did-not-accept-the-apps-token-for }

Die App hat sich angemeldet, aber ihr Token trägt keine Microsoft-Graph-Berechtigung.
Fügen Sie die Berechtigung `Sites.Selected` vom Typ **application** hinzu, keine
delegierte, und erteilen Sie die Administratorzustimmung, wie in
[Schritt 2](#2-grant-it-one-site-not-the-tenant) beschrieben.

### SharePoint: "Microsoft Graph denied the app access to … (accessDenied)" { #sharepoint-microsoft-graph-denied-the-app-access-to-accessdenied }

Die App hat `Sites.Selected`, aber keine Gewährung auf dieser Site. Gewähren Sie
ihr `read` auf der Site, wie in [Schritt 2](#2-grant-it-one-site-not-the-tenant)
beschrieben. Nennt die Meldung einen Ordner unterhalb des Ordners der Quelle, hat
dieser Ordner eigene Berechtigungen, die die App ausschließen. Der Rest der
Bibliothek wurde aufgenommen, und nichts wurde entfernt.

### SharePoint: "There is no SharePoint site at …, or the app cannot see it" { #sharepoint-there-is-no-sharepoint-site-at-or-the-app-cannot-see-it }

Prüfen Sie zuerst die Site-URL: Sie ist die eigene Adresse der Site, etwa
`https://contoso.sharepoint.com/sites/HR`, nicht eine Bibliothek oder Seite darin.
Mit `Sites.Selected` kann auch eine Site, auf der die App keine Gewährung hat, so
antworten.

### SharePoint: "The site has no document library named …" { #sharepoint-the-site-has-no-document-library-named }

Die Meldung listet die Bibliotheken auf, die die App sehen kann. Kopieren Sie
einen dieser Namen in `library`, oder lassen Sie `library` leer für die
Standardbibliothek der Site. Die Standardbibliothek ist in der Sprache der Site
benannt, etwa *Documents* oder *Dokumente*.

### SharePoint: "The library has no folder …" oder "… is a file, not a folder" { #sharepoint-the-library-has-no-folder-or-is-a-file-not-a-folder }

`folder_path` nennt keinen Ordner in der Bibliothek. Er ist relativ zur obersten
Ebene der Bibliothek, etwa `Policies/HR`, und wiederholt den Namen der Bibliothek
nicht.

### SharePoint: "The folder … could not be listed: …" { #sharepoint-the-folder-could-not-be-listed }

Ein Ordner unterhalb des Ordners der Quelle konnte nicht gelesen werden. Der Grund
folgt nach dem Doppelpunkt. Die anderen Ordner wurden aufgenommen, und in diesem
Lauf wurde nichts entfernt.

### SharePoint: "Microsoft 365 stayed unavailable or kept throttling … after 4 attempts" { #sharepoint-microsoft-365-stayed-unavailable-or-kept-throttling-after-4-attempts }

Graph drosselte oder scheiterte auch nach vier Versuchen noch. Der nächste Sync
beginnt von vorn. Passiert das bei jedem Sync, planen Sie die Quelle seltener ein,
oder teilen Sie eine sehr große Bibliothek auf mehrere Quellen mit je eigenem
`folder_path` auf.

### SharePoint: "A SharePoint source needs a Microsoft Entra app credential" { #sharepoint-a-sharepoint-source-needs-a-microsoft-entra-app-credential }

Die Quelle nennt ein Secret einer anderen Art, etwa einen API key. Legen Sie die
App als **Microsoft Entra app** im Vault ab und wählen Sie diese aus.

### SharePoint: ein Sync endete ohne verarbeitete Dateien { #sharepoint-a-sync-finished-with-no-files-processed }

In der Bibliothek hat sich seit dem letzten sauberen Lauf unter derselben
Konfiguration nichts geändert, also gab es nichts zu tun. Stellen Sie die Quelle
für einen Lauf auf `full`, um ungeachtet dessen wieder alles zu lesen.

### Dropbox: "This app has reached its user limit" { #dropbox-this-app-has-reached-its-user-limit }

Dropbox zeigt das beim Autorisieren. Die App ist im Entwicklungsstatus und hat so
viele Konten, wie Dropbox zulässt. Klicken Sie auf dem Tab **Settings** der App
auf **Enable additional users** und autorisieren Sie dann erneut. Siehe
[Schritt 4](#4-let-more-accounts-authorize-it).

### Dropbox: "There is no folder … in this Dropbox, or the app cannot see it" { #dropbox-there-is-no-folder-in-this-dropbox-or-the-app-cannot-see-it }

Geben Sie den Pfad so ein, wie Dropbox ihn zeigt, mit dem Namen Ihres eigenen
Ordners, falls Dropbox einen zeigt. Eine App mit App-folder-Zugriff sieht nur
ihren eigenen Ordner, als `/`, daher wird ein Pfad außerhalb davon nicht gefunden.

### Dropbox: "There is no folder … among your team's shared folders" { #dropbox-there-is-no-folder-among-your-teams-shared-folders }

Eine Quelle im Team space benennt Ordner von der obersten Ebene des Team space
aus, z. B. `/Marketing`. Dropbox antwortet auch so für einen Team-Ordner, den das
Konto nicht öffnen kann. Ihren eigenen Ordner liest eine Personal-Quelle.

### Dropbox: "… is your own Dropbox folder or inside it, which Team space leaves out" { #dropbox-is-your-own-dropbox-folder-or-inside-it-which-team-space-leaves-out }

Legen Sie für diesen Ordner eine Personal-Quelle mit demselben Pfad an.

### Dropbox: "The Dropbox app is missing the … permission" { #dropbox-the-dropbox-app-is-missing-the-permission }

Haken Sie diese Berechtigung auf dem Tab **Permissions** der App an, klicken Sie
auf **Submit** und autorisieren Sie das Credential dann im Vault erneut. Eine der
App hinzugefügte Berechtigung erreicht keine frühere Autorisierung.

### Dropbox: "Dropbox no longer accepts the refresh token … (invalid_grant)" { #dropbox-dropbox-no-longer-accepts-the-refresh-token-invalid_grant }

Die Autorisierung ist beendet, etwa weil das Konto die App getrennt hat oder das
Credential widerrufen wurde. Autorisieren Sie das Credential im Vault erneut. Jede
Quelle, die es nutzt, übernimmt die neue Autorisierung bei ihrem nächsten Sync.

### Dropbox: "Dropbox refused the app key or the app secret (invalid_client)" { #dropbox-dropbox-refused-the-app-key-or-the-app-secret-invalid_client }

Prüfen Sie beide gegen den Tab **Settings** der App in der Dropbox App Console und
ersetzen Sie sie im Vault.

### Dropbox: "… is a Dropbox cloud document that opens only in the browser" { #dropbox-is-a-dropbox-cloud-document-that-opens-only-in-the-browser }

Die Einschlussmuster haben ein Dokument ausgewählt, das Dropbox nicht
herunterladen kann, etwa ein Google Doc. Unter diesen werden nur Paper-Dokumente
gelesen. Lassen Sie es mit einem Ausschlussmuster aus, oder legen Sie eine
herunterladbare Kopie in Dropbox ab.

### Dropbox: "The Dropbox account's team space changed while this source was read" { #dropbox-the-dropbox-accounts-team-space-changed-while-this-source-was-read }

Das Konto ist während des Syncs in ein anderes Team gewechselt, oder sein Team
space wurde geändert. Nichts wurde entfernt, und der nächste Sync liest den
Bereich erneut.

### Dropbox: "A Dropbox source needs a Dropbox app credential" { #dropbox-a-dropbox-source-needs-a-dropbox-app-credential }

Die Quelle nennt ein Secret einer anderen Art. Legen Sie eine **Dropbox app** im
Vault ab und wählen Sie diese aus.

### Dropbox: ein Sync endete ohne verarbeitete Dateien { #dropbox-a-sync-finished-with-no-files-processed }

Seit dem letzten sauberen Lauf unter derselben Konfiguration hat sich kein
konfigurierter Ordner geändert, also gab es nichts zu tun. Stellen Sie die Quelle
für einen Lauf auf **Vollständig** (Full), um ungeachtet dessen wieder alles zu
lesen.

### Geplante Syncs laufen nicht { #scheduled-syncs-are-not-running }

Es muss ein System für Hintergrundaufgaben laufen. Prüfen Sie, ob Ihr
Worker-Prozess aktiv ist:

Ohne Worker funktionieren nur manuelle Auslöser über CLI oder API.
