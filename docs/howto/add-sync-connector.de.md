---
source_sha: "1accf3382ed5"
---

# Einen Sync-Connector hinzufügen { #add-a-sync-connector }

## Architektur { #architecture }

Sync-Connectors sind einsteckbare Adapter, die Dateien aus externen Systemen
(Cloud-Speicher, SaaS-APIs und so weiter) für die Aufnahme in die RAG-Pipeline
holen.

### Die wichtigsten Klassen { #key-classes }

| Klasse | Ort | Zweck |
|-------|----------|---------|
| `BaseSyncConnector` | `app/services/rag/connectors/__init__.py` | Abstrakte Basisklasse für alle Connectors |
| `remote_names` | `app/services/rag/remote_names.py` | Wohin ein entfernter Name geschrieben werden darf und was eine Abfrage erreichen darf |
| `RemoteFile` | `app/services/rag/connectors/__init__.py` | Pydantic-Modell, das eine entfernte Datei beschreibt |
| `RemoteListing` | `app/services/rag/connectors/__init__.py` | Was `list_files()` antwortet: die Dateien, und ob das alle sind |
| `ConfigRefusal` | `app/services/rag/connectors/__init__.py` | Warum eine Konfiguration nicht annehmbar ist, und welches ihrer Felder |
| `CONFIG_MODEL` | das eigene Modul des Connectors | Ein Pydantic-Modell seiner Konfigurationsfelder; die Auflistung veröffentlicht dessen JSON Schema, und der Assistent zeichnet es |
| `EmptyConfig` | `app/services/rag/connectors/__init__.py` | Das Standard-`CONFIG_MODEL` der Basisklasse, für einen Connector ohne zu konfigurierende Felder |
| `ConnectorConfig` | `app/services/rag/connectors/__init__.py` | Das eigene Konfigurationsdokument der Source, so wie der Assistent es gesendet hat |
| `CONNECTOR_REGISTRY` | `app/services/rag/connectors/__init__.py` | Dict, das Connector-Typ-Strings auf Klassen abbildet |
| `SyncSource` | `app/db/models/sync_source.py` | Datenbankmodell, das die Konfiguration einer Source speichert |
| `SyncLog` | `app/db/models/sync_log.py` | Datenbankmodell, das Sync-Vorgänge verfolgt |

### Ablauf { #flow }

```mermaid
flowchart TD
    A[a SyncSource: connector type, config, collection, secret id] --> B[a sync is triggered - API, CLI or schedule]
    B --> C["the caller unseals the vault secret and hands it in"]
    C --> D["list_files() -> RemoteListing"]
    D --> E["download_file() resolves the name and confirms containment"]
    E --> F["_fetch(dest_path) writes the bytes"]
    F --> G[the ingestion pipeline parses, chunks, embeds, stores]
    G --> R["a complete listing: remove what it no longer names"]
    R --> H[a SyncLog row records the result]
```

1. Ein Nutzer legt eine **SyncSource** an (Connector-Typ + Konfiguration +
   Collection-Name + die ID des Secrets im Vault, das sie authentifiziert)
2. Ein Nutzer löst einen **Sync** aus (über die API, die CLI oder eine geplante
   Aufgabe)
3. Wer den Sync ausführt, entsiegelt dieses Secret und reicht es hinein; das
   `list_files()` des Connectors gibt ein `RemoteListing` zurück
4. Für jede Datei entscheidet `BaseSyncConnector.download_file()`, wo sie landen
   darf, und ruft das `_fetch()` des Connectors auf, um sie dort zu schreiben
5. Die Ingestion-Pipeline parst, zerteilt, bettet ein und speichert jede Datei
6. War die Auflistung vollständig, werden die Dokumente, die diese Source früher
   eingebracht hat und die die Auflistung nicht mehr nennt, aus der Collection
   entfernt
7. Ein Eintrag im **SyncLog** verzeichnet das Ergebnis

### Ein Connector wählt das Ziel nicht { #a-connector-does-not-choose-the-destination }

!!! danger "Ein entfernter Name wird vom Angreifer kontrolliert"

    Jeder, der eine Datei in einen synchronisierten Ordner teilen kann, wählt ihn,
    und `../../../etc/…` ist auf Google Drive ein zulässiger Name. **Schreiben Sie
    in den `dest_path`, den Sie bekommen, und sonst nirgendwohin** - ein Connector,
    der seinen eigenen Pfad wählte, wäre eine Ablehnung pro Connector, an die man
    denken müsste.

`download_file()` ist konkret und wird nicht überschrieben. Es löst
`RemoteFile.name` gegen das Sync-Verzeichnis auf und bestätigt die Enthaltenheit,
bevor ein einziges Byte geschrieben wird, und reicht `_fetch()` dann einen
`dest_path` zum Schreiben.

Dasselbe gilt für jeden vom Aufrufer gelieferten Wert, den ein Connector in eine
**Abfrage** einsetzt: prüfen Sie ihn dort, wo die Abfrage gebaut wird, gegen das,
was das entfernte System tatsächlich ausstellen kann.
`app/services/rag/remote_names.py` hält beide Antworten.

### Ein Connector hält auch nicht seine eigenen Zugangsdaten { #a-connector-does-not-hold-its-own-credential-either }

`CONFIG_MODEL` sagt, wie die Dokumente zu **finden** sind, und sonst nichts. Die
Zugangsdaten sind ein Secret im Vault, das die Source über ihre ID referenziert,
entsiegelt von dem, der den Sync ausführt, und als `credential` hineingereicht —
ein Connector erklärt also, welche Art von Secret er braucht (`SECRET_KIND`), und
liest zum Authentifizieren nichts aus `config`.

!!! danger "Ein Feld für ein Token in `CONFIG_MODEL` sind Zugangsdaten in einer JSONB-Spalte"

    Genau das haben `0042_sync_source_secret_id` und
    [#937](https://github.com/vstorm-co/agenticos/issues/937) entfernt. Es gibt
    auch keinen deploymentweiten Rückfallweg, nach dem man greifen könnte: eine
    Source läuft auf den Zugangsdaten, die sie benennt, oder sie läuft nicht, denn
    ein Rückfall bedeutet, dass die `folder_id` eines Mandanten auswählt, was unter
    der Identität des *Betreibers* gelesen wird.

### Eine Auflistung sagt, ob sie die ganze Quelle ist { #a-listing-says-whether-it-is-the-whole-source }

Ein Sync entfernt, was die Source früher eingebracht hat und nicht mehr auflistet,
also ist eine Auflistung auch die Behauptung, dass alles, was darin fehlt,
verschwunden ist. `RemoteListing.complete` ist diese Behauptung. Ein Connector,
dessen Auflistung entweder zu Ende läuft oder eine Exception wirft - Drive, S3 -,
lässt sie auf ihrem Default, `True`. Ein Connector, der mittendrin anhalten kann
und trotzdem etwas Aufnehmenswertes hat - ein Crawl, der sein Seitenlimit
erreicht hat oder eine Seite nicht lesen konnte -, gibt zurück, was er gefunden
hat, mit `complete=False`. Dieser Lauf entfernt dann nichts, statt alles zu
entfernen, was er nicht erreicht hat.

`RemoteListing.problems` trägt einen Satz für jede Sache, die die Auflistung
nicht lesen konnte. Der Sync zählt jeden als fehlgeschlagene Datei und zeigt ihn
im Sync-Protokoll, also formulieren Sie ihn in Ihren eigenen Worten: ein Host und
ein Statuscode, nie der Text der Gegenseite.

### Zwei optionale Hooks: Änderung und Aufräumen { #two-optional-hooks-change-and-cleanup }

`list_files()` und `_fetch()` sind alles, was ein Connector schreiben muss. Zwei
weitere Methoden haben Vorgaben, mit denen ein Connector so arbeitet wie Drive
und S3, und ein Connector überschreibt eine davon, wenn seine Quelle die Frage
beantworten kann, die sie stellt. `GitConnector` in
`app/services/rag/connectors/git.py` überschreibt beide, ebenso
`SharePointConnector` in `app/services/rag/connectors/sharepoint.py`, der
`previous` nutzt.

| Hook | Vorgabe | Überschreiben, wenn |
|------|---------|---------------------|
| `remote_version(config, credential, previous)` | `None`: jeder Lauf listet auf | Die Quelle kann günstig sagen, auf welchem Stand ihr gesamter Inhalt ist, etwa ein Commit oder ein Change-Token. Nach einem Lauf ohne fehlgeschlagene Datei speichert der Sync den Wert zusammen mit einem Fingerabdruck der Konfiguration. Der nächste Lauf, der dasselbe Paar vorfindet, hält vor `list_files()` an. Der Wert muss sich ändern, sobald sich eine aufgelistete Datei oder die Auflistung selbst geändert haben könnte. `previous` ist der Wert, den der letzte saubere Lauf unter derselben Konfiguration gespeichert hat, oder `None`. Eine Quelle, die nur melden kann, was sich *seit* einem Punkt geändert hat, etwa ein Graph-Delta-Link, antwortet mit `previous`, wenn sich nichts geändert hat. |
| `aclose()` | nichts | Der Connector hält zwischen `list_files()` und den Downloads etwas vor, etwa einen Klon oder eine Session. Es wird aufgerufen, sobald der Sync vorbei ist, ob er erfolgreich war oder nicht. |

### Was ein Connector sonst noch melden kann { #what-else-a-connector-can-report }

`DropboxConnector` in `app/services/rag/connectors/dropbox.py` nutzt jedes davon:

- **`RemoteFile.revision`**: ein Wert, der sich ändert, wenn sich der Inhalt der
  Datei ändert, und nicht, wenn sie umbenannt oder verschoben wird. Eine Datei,
  deren Revision der gespeicherten gleicht, wird vor dem Download übersprungen.
  `None` heißt unbekannt, und die Datei wird heruntergeladen und gehasht.
- **`check(config, credential)`**: die Quelle so erreichen, wie ein Sync es täte,
  und ein `ConnectionCheck` zurückgeben, dessen `findings` Ihre eigenen Sätze
  sind. Der Assistent bietet **Verbindung testen** (Test connection) nur für einen Connector an, der
  es überschreibt.
- **`SourceCredentialRefused`**: auslösen, wenn der Dienst die Zugangsdaten
  ablehnt. Der Sync hält an, entfernt nichts und markiert die Quelle, bis sich ein
  Sync wieder anmeldet.
- **`SourceChangedDuringSync`**: auslösen, wenn sich die Quelle selbst während des
  Laufs geändert hat, sodass jede weitere Datei auf dieselbe Weise scheitern würde.

Eine `remote_version` muss alles nennen, wovon ein gespeicherter Cursor abhängt.
Dropbox stellt einen Cursor pro Ordner aus, und ein Cursor, der unter einer
Path-Root ausgestellt wurde (`Dropbox-API-Path-Root`, das der Team space sendet),
gilt unter keiner anderen. Deshalb nennt die Version den Bereich und die Root
zusammen mit den Cursorn, und eine Version aus einem anderen Bereich oder einer
anderen Root zählt als kein vorheriger Lauf.

## Schritt für Schritt: ein Notion-Connector { #step-by-step-a-notion-connector }

Dieses Beispiel implementiert einen Notion-Connector, der Seiten aus einem
Notion-Workspace holt.

### 1. Die Connector-Datei anlegen { #1-create-the-connector-file }

```python
# app/services/rag/connectors/notion.py
import asyncio
import logging
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field

from app.core.exceptions import BadRequestError
from app.core.secret_kinds import ApiKeySecret, SecretKind, StorableSecret
from app.services.rag.connectors import (
    BaseSyncConnector,
    ConfigRefusal,
    ConnectorConfig,
    RemoteFile,
    RemoteListing,
)

logger = logging.getLogger(__name__)


class NotionConfig(BaseModel):
    """What a Notion source needs to *find* its pages.

    The credential is not here - it is an `ApiKeySecret` the source names in
    `secret_id`. Both fields have a default, so neither is required.
    """

    database_id: str | None = Field(
        default=None,
        title="Database ID",
        description="Limit sync to a specific Notion database (optional)",
    )
    include_subpages: bool = Field(default=True, title="Include sub-pages")


class NotionConnector(BaseSyncConnector):
    """Sync connector for Notion pages."""

    CONNECTOR_TYPE: ClassVar[str] = "notion"
    DISPLAY_NAME: ClassVar[str] = "Notion"
    # Which vault secret authenticates this connector. The wizard offers the
    # organization's matching secrets and nothing else.
    SECRET_KIND: ClassVar[SecretKind] = SecretKind.API_KEY

    # The listing publishes this model's JSON Schema and the wizard draws it;
    # validate_config derives its required-field check from it. It holds no
    # credential - see "A connector does not hold its own credential either".
    CONFIG_MODEL: ClassVar[type[BaseModel]] = NotionConfig

    def _client(self, credential: StorableSecret | None):
        """The Notion client this source's own credential opens.

        Raises:
            BadRequestError: the source names no credential, its secret has been
                deleted, or the secret is not an API key.
        """
        from notion_client import Client

        if credential is None:
            raise BadRequestError(
                message=(
                    "This Notion source has no credential. Pick an API key in "
                    "the Vault and point the source at it."
                )
            )
        if not isinstance(credential, ApiKeySecret):
            raise BadRequestError(
                message="A Notion source needs an API key, and the one it names is not one."
            )
        return Client(auth=credential.api_key.get_secret_value())

    async def list_files(
        self, config: ConnectorConfig, credential: StorableSecret | None
    ) -> RemoteListing:
        """List Notion pages available for sync."""
        database_id = config.get("database_id", "")

        def _list() -> list[RemoteFile]:
            notion = self._client(credential)
            files: list[RemoteFile] = []

            if database_id:
                # Query a specific database
                response = notion.databases.query(database_id=database_id)
                pages = response.get("results", [])
            else:
                # Search all accessible pages
                response = notion.search(filter={"property": "object", "value": "page"})
                pages = response.get("results", [])

            for page in pages:
                page_id = page["id"]
                title = "Untitled"
                # Extract title from properties
                for prop in page.get("properties", {}).values():
                    if prop.get("type") == "title" and prop.get("title"):
                        title = prop["title"][0].get("plain_text", "Untitled")
                        break

                files.append(
                    RemoteFile(
                        id=page_id,
                        name=f"{title}.md",
                        mime_type="text/markdown",
                        size=None,
                        modified_at=page.get("last_edited_time"),
                        source_path=f"notion://{page_id}",
                    )
                )

            return files

        # Complete by default: the listing either returned every page or raised.
        return RemoteListing(files=await asyncio.to_thread(_list))

    async def _fetch(
        self,
        file: RemoteFile,
        dest_path: Path,
        config: ConnectorConfig,
        credential: StorableSecret | None,
    ) -> None:
        """Export a Notion page as Markdown to the path the base class chose."""
        def _download() -> None:
            notion = self._client(credential)

            # `dest_path` is already confirmed to be inside the sync directory.
            # Do not build a path from `file.name` — see "A connector does not
            # choose the destination" above.

            # Fetch page blocks and convert to markdown
            # (simplified — use a library like notion2md in practice)
            content = f"# {file.name.replace('.md', '')}\n\nPage content here..."
            dest_path.write_text(content)

            logger.info(f"Exported Notion page {file.id} -> {dest_path}")

        await asyncio.to_thread(_download)

    async def validate_config(self, config: ConnectorConfig) -> ConfigRefusal | None:
        """Refuse a config the wizard can still fix.

        Connectivity is not checked here: `validate_config` sees the config and
        not the credential, so "can this key reach Notion" is a question for the
        first sync. What it can answer is the shape of what was typed.
        """
        refusal = await super().validate_config(config)
        if refusal is not None:
            return refusal

        database_id = config.get("database_id", "")
        if database_id and not database_id.replace("-", "").isalnum():
            # `field=` names one input, and the sync-source wizard marks it.
            # Name it as `CONFIG_MODEL` does; where it sits in the request body
            # is not a connector's to know.
            return ConfigRefusal(
                message="A Notion database id is letters, digits and dashes",
                field="database_id",
            )
        return None
```

`validate_config` antwortet auf *warum nicht*, oder mit `None`, wenn die
Konfiguration annehmbar ist. `ConfigRefusal(message="…", field="database_id")`
benennt eines: `SyncSourceService` verankert es gegen die Nutzlast
(`config.database_id`), löst es mit `refused_field` aus, und der Assistent
markiert dieses Eingabefeld. Benennen Sie das Feld so, wie `CONFIG_MODEL` es tut
— wo es im Request-Body sitzt, geht einen Connector nichts an.

Falls ein Connector doch irgendwo die Erreichbarkeit prüft, setzen Sie nie den
Ausnahmetext des Clients in die Meldung — ein SDK schreibt dort die Anfrage
hinein, die es gerade stellte, und die trägt regelmäßig eine URL mit einem Key
darin. Loggen Sie ihn und lehnen Sie mit eigenen Worten ab.

### 2. In CONNECTOR_REGISTRY registrieren { #2-register-in-connector_registry }

Bearbeiten Sie `app/services/rag/connectors/__init__.py` und ergänzen Sie:

```python
from app.services.rag.connectors.notion import NotionConnector

CONNECTOR_REGISTRY["notion"] = NotionConnector
```

### 3. Abhängigkeit hinzufügen (falls nötig) { #3-add-dependency-if-needed }

Wenn der Connector ein Paket eines Drittanbieters braucht, fügen Sie es in
`pyproject.toml` hinzu:

```bash
uv add notion-client
```

### 4. Über die CLI testen { #4-test-via-cli }

```bash
# Store the credential once, then point a source at it
uv run agenticos cmd rag-source-add \
    --name "Engineering Wiki" \
    --type notion \
    --org <organization-id> \
    --secret-id <vault-secret-id> \
    --config '{"database_id": "abc123"}' \
    --collection knowledge-base
```

`--secret-id` benennt einen Eintrag im Vault dieser Organisation; das Token
erscheint weder auf der Kommandozeile noch in der Konfiguration der Source.

### 5. Über die API testen { #5-test-via-api }

```bash
# Create sync source
curl -X POST http://localhost:8000/api/v1/rag/sync/sources \
    -H "Authorization: Bearer $TOKEN" \
    -H "Content-Type: application/json" \
    -d '{
        "name": "Engineering Wiki",
        "connector_type": "notion",
        "collection_name": "knowledge-base",
        "secret_id": "<vault-secret-id>",
        "config": {
            "database_id": "abc123",
            "include_subpages": true
        }
    }'

# Trigger sync
curl -X POST http://localhost:8000/api/v1/rag/sync/sources/{source_id}/trigger \
    -H "Authorization: Bearer $TOKEN"

# Check sync status
curl http://localhost:8000/api/v1/rag/sync/logs \
    -H "Authorization: Bearer $TOKEN"
```

## Referenz zu CONFIG_MODEL { #config_model-reference }

Die Klassenvariable `CONFIG_MODEL` ist ein Pydantic-Modell davon, wie die
Dokumente einer Source zu **finden** sind.
`GET /api/v1/rag/sync/connectors` veröffentlicht ihr `model_json_schema()` als
`config_schema` — dieselbe Form, die das `config_schema` einer Capability trägt —
und der Assistent reicht das unverändert an `SchemaForm`. Auch
`validate_config` liest das Modell: ein Feld ohne Default ist erforderlich, und
die Ablehnung nennt den `title` des Feldes.

Ein erforderliches Feld ist eines ohne Default, es gibt also kein Flag, bei dem
man sich verschreiben könnte. Die Abbildung, die das ersetzt hat, war eine
Zeitlang `dict[str, dict[str, Any]]`, und eine Deklaration mit `"require": True`
schaltete die Prüfung dieses Feldes stillschweigend ab — der Assistent zeichnete
ein erforderliches Feld als optional (#562).

### Feldarten, die der Assistent zeichnet { #field-kinds-the-wizard-draws }

`SchemaForm` zeichnet bewusst nur eine kleine Teilmenge von JSON Schema — Strings,
Zahlen, Boolesche Werte, Enums und eine Liste von Strings. Ein Connector, der
einen reicheren Editor braucht, liefert seine eigene Komponente, statt das
Formular in Richtung eines allgemeinen Renderers zu drängen.

| Python-Typ | UI-Element |
|-------------|-----------|
| `str` | Texteingabe |
| `str` mit `json_schema_extra={"x-textarea": True}` | Mehrzeiliger Text |
| `bool` | Schalter |
| `int` / `float` | Zahleneingabe |
| `Literal["a", "b"]` | Auswahlliste |
| `list[str]` | Kommagetrennte Liste |

Ein optionales Feld ist `T | None = None`. Pydantic gibt das als
`anyOf: [{type: "x"}, {type: "null"}]` aus, und das Formular schaut über den
Null-Zweig hinweg, statt auf ein Textfeld durchzufallen.

### Feldeigenschaften { #field-properties }

| Argument von `Field(...)` | Was es tut |
|-----------------------|--------------|
| `title` | Die Beschriftung über dem Eingabefeld, und das, was eine Ablehnung wegen eines fehlenden Pflichtfeldes benennt |
| `description` | Hilfetext unter dem Eingabefeld |
| `default` | Der Wert, den der Connector anwendet, wenn der Schlüssel fehlt. Es wird nichts gespeichert, bis das Feld bearbeitet wird |
| `json_schema_extra={"x-placeholder": "…"}` | Ein grauer Hinweis, der angezeigt wird, solange das Feld leer ist, und nie gespeichert wird — für einen serverseitig aufgelösten Standardwert, etwa eine S3-`region`, die auf `S3_RAG_*` zurückfällt |

Es gibt keine Eigenschaft für ein Secret, und es gibt auch keinen Ort, eine
hinzuzufügen: Zugangsdaten sind ein Secret im Vault, das die Source über ihre
ID referenziert, also ist `SECRET_KIND` der Weg, auf dem ein Connector sagt, was
er braucht.

### Beispiel { #example }

```python
from pydantic import BaseModel, Field


class WorkspaceConfig(BaseModel):
    workspace: str = Field(title="Workspace", description="Which workspace to read")
    max_files: int = Field(default=100, title="Max files to sync")
    recursive: bool = Field(default=True, title="Include nested items")


class WorkspaceConnector(BaseSyncConnector):
    CONFIG_MODEL: ClassVar[type[BaseModel]] = WorkspaceConfig
```

`workspace` hat keinen Default und ist damit das eine erforderliche Feld; die
mitgelieferten Connectors (`GoogleDriveConfig`, `S3Config`, `WebConfig`) sind die
Modelle zum Abschauen.

## Hinweise { #tips }

- Setzen Sie `RemoteFile.source_path` auf einen eindeutigen URI (zum Beispiel `notion://page_id`) — er dient der Deduplizierung über Syncs hinweg, und er ist das, was das Entfernen vergleicht: Ein Dokument, dessen `source_path` eine vollständige Auflistung nicht mehr nennt, wird entfernt
- Geben Sie `complete=False` aus einer Auflistung zurück, die vorzeitig angehalten hat, und werfen Sie nie eine Exception für eine, die Sie noch teilweise nutzen können
- Umschließen Sie blockierende SDK-Aufrufe mit `asyncio.to_thread()`, damit sie den Event Loop nicht blockieren
- Implementieren Sie `validate_config()`, um eine Konfiguration abzulehnen, die der Assistent noch beheben kann — eine `ConfigRefusal`, die ein `field` benennt, ist das, was ihn dieses Eingabefeld markieren lässt, statt einen Satz über vier davon zu zeigen. Sie sieht die Konfiguration und nicht die Zugangsdaten, also ist "kann dieser Key den Dienst erreichen" eine Frage für den ersten Sync und nicht für diese Methode
- Deklarieren Sie `SECRET_KIND` und lesen Sie die Zugangsdaten aus dem Argument `credential`. Zugangsdaten gehören nie in `CONFIG_MODEL`, und es gibt keinen deploymentweiten Rückfallweg, auf den zurückgefallen werden könnte
- Einstellungen in `app/core/config.py` und `.env` sind für Werte, die kein Prinzipal benennen — wo ein Speicher liegt, nicht wer fragt (`S3_RAG_ENDPOINT` ist die Form)
- `_fetch()` schreibt in den `dest_path`, den es bekommt, und gibt nichts zurück — die Basisklasse beantwortet, wo der liegt, und die Ingestion-Pipeline übernimmt alles Weitere
