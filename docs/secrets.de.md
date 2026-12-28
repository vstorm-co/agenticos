---
source_sha: "691864d0f4d3"
---

# Secrets und der Vault { #secrets-and-the-vault }

!!! abstract "Ein Modul, und bewusst kein zweiter Mechanismus"

    Jeder Provider-Key, jedes Bot-Token eines Channels, alle MCP-Zugangsdaten und
    jeder API-Key eines Drittanbieters in dieser Plattform läuft durch
    `app/core/vault.py`. Einen zweiten Weg hinzuzufügen, Zugangsdaten im
    Ruhezustand zu halten, ist genau der Defekt, den zwei Migrationen entfernt
    haben.

    Die ausdrückliche Ausnahme ist der unten beschriebene native CLIProxyAPI-Abonnementspeicher.

## Nativer Abonnementspeicher { #native-subscription-store }

CLIProxyAPI-Abonnementkonten sind eine vom Maintainer genehmigte Ausnahme von der Vault-Regel. Der native Speicher auf `subscription_accounts` enthält Provider-Token, Kontostatus, Refresh-Journale, `keys.json` und `config.yaml`. Die Binärdatei verwaltet Anmeldung, Refresh und Wiederherstellung; ein Vault-Schreibvorgang erst beim Herunterfahren könnte nach einem Absturz rotierte Token oder Refresh-Belege verlieren. Ein vollständiger Vault-Adapter muss alle dauerhaften Änderungen und das Journal abdecken, bevor er diesen Speicher ersetzt.

Verzeichnisse verwenden `0700`, Konfigurations- und Schlüsseldateien `0600`; Prozesse sind nach Organisation, Person und Mitgliedschaftsgeneration isoliert und binden an Loopback. Dies verschlüsselt weder Volume noch Backups, bindet Dateien nicht kryptografisch an Eigentümer und nimmt nicht an der Vault-Schlüsselrotation teil. Schützen Sie das gesamte Volume wie Zugangsdaten und verschlüsseln Sie Storage und Backups nach Ihren Anforderungen. Andere Modellschlüssel und Konnektor-Zugangsdaten verwenden weiterhin Vault.

## In der Konsole { #in-the-console }

Vault zeigt Schlüssel, deine verbundenen Konten und Organisationskonten in einer Tabelle. **Schlüssel hinzufügen** speichert Zugangsdaten; **Konto verbinden** lässt dich dein eigenes Konto oder mit entsprechender Berechtigung ein Organisationskonto auswählen. Jede Zeile behält ihre eigenen Zugriffsrechte und Aktionen: Schlüssel teilen oder rotieren beziehungsweise Konten erneut verbinden oder trennen. OAuth-Tokens bleiben verborgen; das Trennen eines Kontos erfordert eine Bestätigung.

## Envelope-Verschlüsselung { #envelope-encryption }

Jedes Secret wird mit einem eigenen zufälligen Datenschlüssel versiegelt. Dieser
Datenschlüssel wird mit einem Schlüssel versiegelt, der aus dem Masterschlüssel
**und dem Scope, dem das Secret gehört**, abgeleitet ist — einer Organisation
oder dem Mitglied, zu dem eine persönliche Verbindung gehört.

```mermaid
flowchart LR
    M["VAULT_MASTER_KEY<br/><i>version n</i>"] --> K
    S["the owning scope<br/><i>org id, or member id</i>"] --> K
    K["derived key"] -->|wraps| D["a random data key<br/><i>one per secret</i>"]
    D -->|seals| C["the ciphertext<br/><i>+ key_version</i>"]
```

Daraus folgen zwei Eigenschaften, und beide sind der Grund für diese Form:

!!! success "Ein Chiffrat kann nicht zwischen Eigentümern verschoben werden"

    Selbst mit vollem Datenbankzugriff lässt sich eine Zeile, die von
    Organisation A nach Organisation B kopiert wurde, nicht entpacken. Die
    Mandantentrennung ist hier kryptografisch und keine `WHERE`-Klausel, die
    jemand vergessen könnte.

**Der Masterschlüssel ist rotierbar.** Er verschlüsselt nie direkt eine Nutzlast,
nur Datenschlüssel, sodass eine Rotation pro Secret einen kleinen Blob neu
umhüllt, statt jeden Wert neu zu verschlüsseln. Jeder Envelope verzeichnet die
`key_version`, die ihn versiegelt hat, und genau das macht eine gestufte Rotation
überhaupt erst möglich.

Der Vault entscheidet nichts darüber, *wer* ein Secret lesen darf — das ist die
[Berechtigungsebene](permissions.md). Er garantiert nur, dass ein Secret im
Ruhezustand ohne den Masterschlüssel unlesbar und außerhalb des Scopes, für den
es versiegelt wurde, unbrauchbar ist.

## Wie daraus ein einziger Mechanismus wurde { #how-it-became-one-mechanism }

Der Satz ganz oben brauchte zwei Runden, um wahr zu werden, und die Geschichte
ist eine Minute wert, weil sie die Form des Fehlers zeigt.

**Früher hielten drei Mechanismen Secrets im Ruhezustand, und nur einer band ein
Chiffrat an seinen Eigentümer.** Provider-Keys liefen durch den Vault, Bot-Token
von Channels durch einen einzigen deploymentweiten Fernet-Key, MCP-Token durch
einen weiteren. Ein Slack-Token ließ sich aus der Zeile einer Organisation in die
einer anderen kopieren, und es entschlüsselte. Eine Migration entfernte diese
beiden, bevor die Kette zu `0001_baseline` zusammengequetscht wurde.

**Ein vierter überlebte das und überdauerte den Satz darüber um einige Monate.**
`app/core/crypto.py` hielt einen deploymentweiten Fernet-Key über den
Zugangsdatenfeldern von `sync_sources.config` — das JSON des Google-Service-Accounts
und das AWS-Schlüsselpaar, mit dem sich ein RAG-Sync-Connector authentifiziert.

Es war in seinem eigenen Docstring ehrlich über sich, und es war trotzdem ein
zweiter Mechanismus, sodass ein Leser, der "es gibt keinen zweiten Mechanismus"
glaubte, sich bei einer Tabelle irrte.

Am Leben hielt es ein Reihenfolgeproblem, keine Meinungsverschiedenheit: ein
Envelope wird aus der ID seines Eigentümers abgeleitet, und
`sync_sources.organization_id` war nullable, weil die CLI Zeilen ohne eine
solche anlegte.
[#707](https://github.com/vstorm-co/agenticos/issues/707) gab `rag-source-add`
eine Organisation, `0042_sync_source_secret_id` ließ die Spalte das sagen, und
[#937](https://github.com/vstorm-co/agenticos/issues/937) löschte das Modul.

**Eine Sync-Source referenziert jetzt ein Secret im Vault über seine ID**, so wie
`ModelProfile.secret_id` und `CapabilityBindingSpec.secret_id` es tun, und ihr
`config` hält nur noch das, was ein Connector braucht, um die Dokumente zu
*finden*.

Zwei Folgen jenseits der Kryptografie, und es sind die, die ein Betreiber merkt:
Zugangsdaten werden einmal hinterlegt und von jeder Source wiederverwendet,
die sie braucht, statt pro Source eingefügt und an ebenso vielen Stellen rotiert
zu werden; und sie erscheinen wie alles andere auf der Vault-Seite, sodass "hält
diese Organisation Google-Zugangsdaten" eine Antwort hat.

## Arten { #kinds }

Ein Secret ist nicht immer eine Zeichenkette, und alle Zugangsdaten in ein
einziges Feld "API key" zu pressen ergibt ein Formular, das jemand korrekt
ausfüllt und am Ende doch Zugangsdaten hat, die beim ersten Run scheitern.
Also hat ein Secret eine **Art**, und die Art entscheidet, welche Felder
existieren.

| Art | Felder |
|---|---|
| `api_key` | Ein undurchsichtiges Token |
| `azure_openai` | Key, Endpunkt, festgelegte API-Version |
| `aws_credentials` | Access Key ID, Secret Access Key, Region, optionales Session-Token |
| `gcp_service_account` | Das JSON des Service-Accounts, beim Hineingeben validiert |
| `github_oauth_app` | Die öffentliche Client-ID einer GitHub OAuth App und deren Secret |
| `git_token` | Ein Zugriffstoken für git über HTTPS und der eine Host, an den es gesendet werden darf |
| `entra_app` | Tenant-ID, Client-ID und Client Secret einer App-Registrierung in Microsoft Entra |
| `dropbox_app` | Key und Secret einer Dropbox-App und das Refresh-Token, das ein Dropbox-Konto ihr erteilt hat |
| `http_credential` | Ein Token, das ein HTTP-Schritt eines Workflows sendet, ein optionaler Benutzername und die Origins, an die es gesendet werden darf |
| `webhook_credentials` | Nur schreibbarer Benutzername und Passwort für Basic Auth eingehender Webhooks, ohne Werthinweis; kein Zugangsmittel für ausgehende HTTP-Anfragen |
| `smtp_account` | SMTP-Server, Port, TLS, Absender und Anmeldedaten, gemeinsam für Workflow-E-Mails versiegelt |
| `microsoft_oauth_app` | Dieselben drei Felder, für eine App-Registrierung, über die sich Menschen anmelden |
| `openai_codex` | Eine ChatGPT-Anmeldung: ein Access-Token, ein Refresh-Token und die Account-ID |
| `none` | Kein Secret — die Markierung für einen Endpunkt, der keine Zugangsdaten braucht |

**Wiederverwendbare Ereignisquellen.** Die Quelle kann über `credentials.vault_secret_id` auf ein organisationsweit sichtbares Vault-Geheimnis verweisen. Provider-, HMAC- und API-Schlüssel-Authentifizierung verwenden `api_key`; eingehende Basic Auth verwendet `webhook_credentials`. Die Quelle liest den aktuellen Wert bei jeder Zustellung, sodass eine Vault-Rotation keine Kopien in Quellen oder Workflow-Definitionen erfordert. Die Auswahl erfordert `secrets:view`; persönliche, organisationsfremde und inkompatible Schlüssel werden abgelehnt. `webhook_credentials` ersetzt nicht das auf Origins beschränkte `http_credential` für ausgehende HTTP-Anfragen.

`github_oauth_app` wird von der Plattform ausgegeben und nicht von einer Person
ausgewählt — der GitHub-Verbindungsablauf liest es serverseitig, um den
Token-Austausch durchzuführen — also muss es **für die Organisation sichtbar
sein, und es darf genau eines geben**: die privaten Zugangsdaten eines Mitglieds
werden nie stillschweigend für die Verbindung der ganzen Organisation verwendet,
und bei zwei gespeicherten org-sichtbaren Apps wird die Verbindung abgelehnt
(unter Nennung beider), statt an denjenigen Namen gebunden zu werden, der zuerst
sortiert.

Dieselbe Regel - **nur organisationsweit sichtbar** - gilt für den
API-Schlüssel, mit dem die Spracherkennungs-Voreinstellung der Organisation und
das eigene Transkriptionspaar eines Kanal-Bots gesendet werden: Die Plattform
gibt ihn für das Diktat jedes Mitglieds und jede Sprachnachricht aus, die ein
Bot empfängt, daher wird der private Schlüssel eines Mitglieds beim Speichern
beider abgelehnt, und ein Schlüssel, der danach privat wird, wird nicht mehr
benutzt. Anders als `github_oauth_app` werden diese Schlüssel per ID benannt,
sodass mehrere nebeneinander gespeichert sein dürfen.

Die Schlüsselauswahl nennt sichtbare Schlüssel, die privat oder nur für
ausgewählte Personen freigegeben sind, und erklärt die nötige Freigabe für
die Organisation. Eine ChatGPT-Anmeldung wird gesondert gekennzeichnet:
Sie ermöglicht den Modellzugriff über ein ChatGPT-Abonnement und ersetzt keinen
OpenAI-API-Schlüssel für Sprachfunktionen. Die Auswahl ändert niemals automatisch den Zugriff.

`git_token` trägt seinen Host, weil eine Git-Sync-Quelle das Token an eine URL
sendet, die wählt, wer die Quelle bearbeitet. An den Host gebunden, mit dem es
abgelegt wurde, lässt sich das Token durch Bearbeiten der Quelle nicht auf einen
anderen Server richten, und kein anderer Schlüssel kann an seine Stelle treten.

`http_credential` ist die Regel von `git_token` für einen [`http.request`](reference/workflow-nodes.md#http-request)-Schritt eines Workflows: Die URL des Schritts tippt, wer den Workflow bearbeitet, und sie kann aus der Eingabe eines Runs gebunden sein, daher sind die Origins, an die das Token gehen darf, mit ihm versiegelt, etwa `https://api.example.com`. Der Schritt prüft den Origin der URL, die er gleich aufruft, und jeder Weiterleitung, der er folgt, und sendet das Token nirgendwo sonst hin. Keine andere Art von Secret kann es ersetzen.

Das Secret-Feld eines Workflow-Schritts bietet **Neues Secret** (New secret): das Formular des
Vaults selbst, auf die Art festgelegt, die das Feld nimmt, und als `custom`
gespeichert, der einzige Zweck, der jede Form annimmt. Das neue Secret wird beim
Speichern gewählt. Sein Wert geht an den Vault und nirgendwo sonst hin, und der
Graph hält nur seine ID.

`entra_app` ist das, als was sich eine SharePoint- oder OneDrive-Sync-Quelle
anmeldet. Ihre Reichweite wird in Microsoft Entra festgelegt, nicht hier: Die
Graph-Berechtigungen, denen ein Administrator zugestimmt hat, entscheiden, welche
Sites sie lesen kann, und ein Token sagt nicht, welche das sind. Gewähren Sie ihr
`Sites.Selected` auf der einen Site, die die Quelle liest — siehe [SharePoint und
OneDrive einrichten](howto/configure-sync-sources.md#sharepoint-and-onedrive-setup).
Ihr Hinweis sind die letzten vier Zeichen der Client-ID, die öffentlich ist, statt
die des Secrets.

`dropbox_app` ist das, als was sich eine Dropbox-Sync-Quelle anmeldet. Ihre
Reichweite wird in der Dropbox App Console festgelegt und durch das Konto, das sie
autorisiert hat: Eine App-folder-App liest nur ihren eigenen Ordner, eine
Full-Dropbox-App alles, was dieses Konto öffnen kann. Siehe [Dropbox
einrichten](howto/configure-sync-sources.md#dropbox-setup). Die drei Felder werden
zusammen versiegelt, weil ein Refresh-Token ohne die App, für die es ausgestellt
wurde, nutzlos ist. Ihr Hinweis sind die letzten vier Zeichen des App-Keys, der
öffentlich ist. Gespeichert wird sie durch [Autorisieren der
App](#authorizing-a-dropbox-app) oder durch Einfügen eines Refresh-Tokens. Ein
kurzlebiges Access-Token, das mit `sl.` beginnt, wird abgelehnt.

`microsoft_oauth_app` hat dieselben Felder und wird anders eingesetzt: der
Verbindungsablauf des Outlook-Triggers meldet eine Person darüber an, mit dem
delegierten `Mail.Read` und `Mail.ReadWrite` dessen, der zustimmt - das eigene Postfach und die
freigegebenen, die er schon öffnen kann -, wo eine `entra_app` mit den
Anwendungsberechtigungen handelt, die für den ganzen Tenant erteilt wurden. Wie
`github_oauth_app` muss es für die Organisation sichtbar sein, und es darf genau
eines geben. Siehe [Outlook](triggers.md#outlook-1-minute-and-no-secret-anywhere).

`openai_codex` ist die eine Art, die niemand eintippt. Sie wird durch [Anmelden mit
ChatGPT](models.md#running-on-a-chatgpt-subscription) gespeichert, und sie ändert
sich, während sie verwendet wird: Jede Erneuerung verbraucht das Refresh-Token,
deshalb wird das neue Paar unter derselben ID wieder versiegelt. Ihr Hinweis sind
die letzten vier Zeichen der Account-ID. Wenn eine Anmeldung nicht mehr
funktioniert, meldet **Neu verbinden** (Reconnect) sich an ihrer Stelle erneut an.

`aws_credentials` ist der klarste Fall dafür, dass es Arten überhaupt gibt: die
Access Key ID ist nicht geheim und der Secret Access Key ist es, und ein einzelnes
Feld kann das nicht ausdrücken. `gcp_service_account` wird beim Einfügen
validiert, weil ein fehlerhaftes JSON sonst Stunden später als
Authentifizierungsfehler auffällt, ohne dass irgendetwas auf das Einfügen
zurückweist, das ihn verursacht hat.

`none` ist das, was Sie für Ollama auf localhost hinterlegen. Es ist eine Art und
keine leere Zeichenkette, damit der Resolver über eine vollständige Menge
verzweigen kann — und weil der Vault es ablehnt, einen leeren Wert zu versiegeln.
Nur die Laufzeit kann `none` halten; niemand kann eines speichern, und das hält
"ein Secret ohne Wert" aus dem API-Schema heraus.

Jedes Feld, das authentifiziert — ein API-Schlüssel, ein Secret Access Key, ein
Client Secret — muss mindestens acht Zeichen lang sein. Die Liste zeigt als
Hinweis die letzten vier Zeichen der Zugangsdaten, ein kürzerer Wert würde also
durch seinen eigenen Hinweis vollständig veröffentlicht; die Untergrenze fängt
außerdem eine abgeschnittene Einfügung ab, solange das Formular noch offen ist.

### Eine Dropbox-App autorisieren { #authorizing-a-dropbox-app }

Ein `dropbox_app`-Credential wird angelegt, indem die App bei Dropbox autorisiert
wird, nicht durch Kopieren eines Tokens. Der Vault-Dialog fragt nach einem Namen,
dem Key der App und ihrem Secret und zeigt die Redirect-URI, die bei der App zu
registrieren ist. **Mit Dropbox autorisieren** (Authorize with Dropbox) schickt
den Browser zu Dropbox, das das Konto bittet, der App das Lesen von
Datei-Metadaten, Dateiinhalten und Kontoinformationen zu erlauben
(`files.metadata.read`, `files.content.read`, `account_info.read`). Das Anlegen
braucht `secrets:create`. Die App muss zuerst existieren: [Dropbox
einrichten](howto/configure-sync-sources.md#dropbox-setup) führt durch das
Anlegen.

Schickt Dropbox den Browser zurück, ist noch nichts gespeichert. Der Dialog zeigt
**Mit Dropbox autorisiert** (Authorized with Dropbox), und die Erteilung wartet
versiegelt 15 Minuten:

- **Speichern** (Save) speichert das Credential mit dem Namen und dem Zugriff, die
  im Dialog gewählt sind. Erst ab diesem Moment existiert das Credential.
- **Abbrechen** (Cancel) oder das Schließen des Dialogs verwirft die Erteilung und
  bittet Dropbox, sie zu widerrufen.
- Ein geschlossener Tab lässt die Erteilung ungenutzt. Nach 15 Minuten vergisst
  AgenticOS sie, und etwa 5 Minuten später widerruft es sie bei Dropbox, sodass
  eine Autorisierung, die niemand gespeichert hat, nicht gültig bleibt. Eine neu
  gestartete Autorisierung ersetzt und widerruft eine noch wartende Erteilung.

Eine Autorisierung, die scheitert oder die die Person bei Dropbox ablehnt,
speichert nichts. Der Dialog öffnet sich wieder mit Name, Notiz, Zugriff und
App-Key ausgefüllt. Das App-Secret wird nie im Browser gehalten, also geben Sie es
erneut ein.

**Erneut autorisieren** in der Zeile eines Dropbox-Credentials erneuert es an Ort
und Stelle, wenn Dropbox es nicht mehr akzeptiert oder nachdem der App eine
Berechtigung hinzugefügt wurde. Das braucht `secrets:edit` auf diesem Credential,
und dasselbe Dropbox-Konto muss zustimmen: Eine Autorisierung durch ein anderes
Konto wird abgelehnt und speichert nichts.

Das Ersetzen des Refresh-Tokens eines Credentials - durch erneutes Autorisieren
oder durch Rotieren - oder das Löschen des Credentials widerruft die frühere
Autorisierung bei Dropbox. Die Anfrage selbst ruft Dropbox nicht auf. Sie stellt
in derselben Transaktion einen Hintergrund-Job in die Warteschlange, der also nur
existiert, wenn die Änderung gespeichert wird. Der Job widerruft die frühere
Autorisierung nach dem Speichern, unabhängig davon, ob das neue Token
funktioniert, damit ein auf etwas Falsches geändertes Credential den früheren
Zugriff nicht am Leben lässt. Er versucht es bis zu 5 Mal über mehrere Minuten.

Die eine Ausnahme ist ein Token, das ein anderes Credential in dieser
Organisation ebenfalls hält: Es wird behalten, weil ein Widerruf jenes Credential
brechen würde.

Der Vault sagt, welcher der beiden Fälle eintrat: **Wird widerrufen** (revoking)
oder **behalten** (kept). Scheitert der Job im letzten Versuch, erhalten die
Admins der Organisation eine Sicherheitsbenachrichtigung und einen Audit-Eintrag,
`secret.dropbox_revocation_failed`. Die frühere Autorisierung kann dann bei
Dropbox noch gültig sein. Um sie zu beenden, trennen Sie die App in Dropbox unter
**Connected apps** und autorisieren Sie dann hier erneut.

Bis der Job endet, hält der Vault das frühere Token versiegelt im Job. Der Job
leert es, wenn er endet. Ein Master-Key-Wechsel verpackt Jobs in der
Warteschlange neu.

Speichern Sie dasselbe Dropbox-Refresh-Token nicht als Credential in zwei
Organisationen. Jede Organisation vergleicht Tokens nur innerhalb ihrer selbst;
das Ersetzen oder Löschen des Tokens in einer Organisation widerruft es daher für
beide. Verwenden Sie eine Autorisierung pro Organisation.

Die Autorisierung ist an die Person gebunden, die sie gestartet hat: einen
einmaligen State, der nach 15 Minuten abläuft, eine im Browser gehaltene Nonce und
einen PKCE-Verifier, der versiegelt mit dem App-Secret auf dem Server bleibt. Kein
State, Code, Verifier oder Token wird protokolliert, und eine Autorisierung kann
nicht gestartet oder abgeschlossen werden, während ein Mitglied impersoniert wird.

## Wohin ein Key gesendet werden darf { #where-a-key-may-be-sent }

Die eigene API eines Providers ist eine feste Adresse, und ein für diesen Provider
gespeicherter Key darf dorthin. Mehrere Formulare nehmen stattdessen eine Adresse
neben einem Key entgegen, eingegeben von dem, der sie bearbeitet: den Endpunkt
eines Model-Profils, den Embedding-Endpunkt einer Collection, eine
Dienstverbindung, einen Sandbox-Dienst,
einen Remote-Agent, das Gateway des Coding-Agents, den gehosteten Dienst oder
Proxy eines Browsers und einen `computerd`-Daemon. Einen Key zu sehen heißt nicht, ihn zu lesen, also muss eine
Adresse neben einem Key eine sein, die mit dem Wert des Keys gespeichert wurde.

Diese Adressen sind die **Endpunkte** des Keys: Basis-URLs, die mit dem Wert
eingegeben werden, wenn der Key angelegt oder sein Wert ersetzt wird, und im Vault
aufgelistet. Eine Anfrage geht mit dem Key nur unter einem davon hinaus, verglichen
nach Schema, Host, Port und ganzen Pfadsegmenten, sodass
`https://gateway.example.com/v1/acct-1` nicht `.../acct-2` abdeckt. Sie ohne den
Wert zu ändern, wird für jede Rolle abgelehnt, und der Audit-Eintrag nennt ihre
Hosts. Ein Key, der aus einem Formular neben einer Adresse angelegt wird, ist für
diese Adresse gespeichert.

## Wo sie verwendet werden { #where-they-are-used }

**Model-Provider.** Benannt von einem [Model-Profil](models.md). Ausgaben werden
dem Secret zugerechnet, auf das der Run aufgelöst hat, und so bekommt "welcher
Key kostet am meisten" eine Antwort. Ein Profil mit einem Key zu versehen, leiht
den Key allen, die darauf laufen. Ein Profil anzulegen oder zu bearbeiten - seinen
Key oder seinen Endpunkt - braucht daher `secrets:view` auf diesem Key, und ein
eigener Endpunkt muss [einer sein, für den der Key gespeichert ist](#where-a-key-may-be-sent). Ein
gelöschter Key hinterlässt seine Profile mit `missing_key`, bis sie einen anderen
bekommen, auch eines vor einem Gateway. Ohne Key läuft nur ein Profil weiter, das
absichtlich ohne Key gespeichert wurde
([Ein Profil ohne Schlüssel](models.md#a-profile-without-a-key)).

**Dienstverbindungen.** Eine Embedding-Verbindung im OpenAI-kompatiblen Stil kann einen
Vault-Schlüssel benennen, einen API-Schlüssel mit dem Zweck `openai_compatible`. Nur eine Verbindung der
Organisation kann einen halten; eine deploymentweite Verbindung ist schlüssellos. Einen Schlüssel zu
binden heißt, ihn zu verleihen, wie bei einem Modellprofil: Seine Auswahl, beim Anlegen und bei jeder
Schlüsseländerung, braucht `secrets:view` auf diesem Schlüssel. Ein gelöschter Schlüssel lässt die
Verbindung mit Namen ablehnen, statt Anfragen ohne ihn zu senden, und der Wert des Schlüssels steht nie
in der Zeile der Verbindung, in ihren API-Antworten oder in ihren Audit-Einträgen. Das Rotieren des
Werts an Ort und Stelle testet die Verbindung nicht erneut.

**Spracherkennung.** Ein API-Schlüssel, dessen Zweck der Anbieter ist, per ID
neben Anbieter und Modell benannt, wo immer Spracherkennung eingerichtet wird:
in der Voreinstellung der Organisation, in der Überschreibung eines Agents und
im eigenen Paar eines Kanal-Bots. Zur Laufzeit wird kein Schlüssel gesucht. Der
Schlüssel der Organisation und eines Bots muss organisationsweit sichtbar sein;
der eines Agents folgt der Leihregel - der Veröffentlichende muss ihn sehen
können. Der [Nutzungseintrag](ml-services.md#what-is-recorded) jeder
Transkription nennt den Schlüssel, mit dem sie gesendet wurde. Siehe
[welche Engine eine Aufnahme erreicht](ml-services.md#which-engine-a-recording-reaches).
Die Liste der Agents, die einen Schlüssel nutzen, zeigt diese Verwendung nicht.

**Sprachanrufe.** Der Schlüssel, mit dem ein [Sprachanruf](voice.md) geführt
wird, ist auf der Karte Stimme (Voice) des Agents benannt, neben Realtime-Provider
und Modell. Sein Zweck muss der Provider sein und seine Art die des Providers:
ein `api_key` oder, für Azure, ein `azure_openai`-Secret, das auch Endpunkt und
API-Version trägt. Er folgt der Leihregel - der Veröffentlichende muss ihn sehen
können -, und zur Laufzeit wird kein Schlüssel gesucht. Der Schlüssel wird
entsiegelt, um einen Anruf zu öffnen, und erreicht nie den Browser: Der Server
beantwortet das WebRTC-Angebot, und es wird kein Client-Secret ausgestellt.

Um einen Anruf aufzulegen, dessen Prozess gestorben ist, liest der Voice-Sweep
ihn über `OrganizationSecretService.voice_call_key`, einen Leser, dessen
Klartext an den Auflege-Endpunkt des Providers geht und nirgendwohin sonst. Eine
Zeile eines Anrufs behält nur die Id des Schlüssels, und ein gelöschter
Schlüssel lässt den Agent keine Anrufe annehmen, bis ein anderer gewählt ist.

**Capabilities.** Eine Capability erklärt, dass sie Zugangsdaten einer
bestimmten *Art* braucht — nie eine Instanz. Der Code sagt "ich brauche einen API
Key"; die `secret_id` eines Bindings sagt, welchen. Wo das Binding den Dienst
nennt, für den der Key ist - den gewählten Provider oder den einen Dienst der
Capability, etwa LlamaParse -, lehnt das Veröffentlichen einen Key ab, der für einen
anderen Dienst gespeichert ist, weil er bei jedem Aufruf an den falschen Provider
ginge. Ein `custom`-Key, und das ist jeder vor den Zwecken gespeicherte Key, wird
angenommen. Siehe
[den Capability-Katalog](reference/capabilities.md#what-a-binding-may-change).

**MCP-Verbindungen.** Bearer-Token und OAuth-Nutzlasten, versiegelt an die
Organisation oder an das Mitglied. Siehe [MCP](mcp.md#authentication). Eine
[archivierte](mcp.md#archiving-a-connection) Verbindung behält ihre versiegelten
Zugangsdaten und verwirft eine laufende Anmeldung; wer sie löscht, entfernt die
Zugangsdaten.

<a id="connected-accounts"></a>

**Verbundene Konten.** Ein Google-Konto, als das ein Ordner des
[virtuellen Terminals](reference/capabilities.md#mirage) liest, verbunden auf der
Vault-Seite. Eine Person verbindet ihre eigenen Konten, und ein Agent, der „die
eigenen Konten jeder Person“ einbindet, findet sie, wenn diese Person mit ihm
spricht. Die Konten der Organisation brauchen `mcp:manage` zum Verbinden oder
Trennen und `connections:view` zum Auflisten, und ein Ordner nennt eines per ID.
Die Einwilligung nutzt das `google_oauth_app`-Secret der Organisation und fragt
Drive, Gmail, Kalender, Docs, Sheets und Slides auf einmal an. Google erlaubt, jede
davon zu verweigern, und ein Ordner, der eine verweigerte braucht, sagt das. Die
Freigabe ist eine OAuth-Payload, versiegelt wie die einer MCP-Verbindung, und eine
Antwort nennt die Adresse des Kontos und die erteilten Scopes, nie ein Token.

**Channel-Bots.** Alle Zugangsdaten auf der Zeile, versiegelt an die Organisation
des Bots unter einer gemeinsamen `key_version`: das Bot-Token, das Signing Secret
und das App-Token einer Slack-App sowie das gemeinsame Secret, gegen das ein
eingehender Webhook authentifiziert wird — Telegrams
`X-Telegram-Bot-Api-Secret-Token`, das Token eines ausgehenden
Mattermost-Webhooks, das App Secret und das Verify Token eines WhatsApp-Bots sowie das App Secret eines Feishu- oder Lark-Bots und nur bei Webhooks das mitversiegelte Verification Token und den separaten Encrypt Key. Siehe [Channels](channels.md).

**Event-Trigger.** Das Secret, gegen das der eingehende Webhook eines
Event-Triggers verifiziert wird - GitHubs HMAC-Key oder das Signing Secret, das
ein Mail- oder API-Relay sendet - versiegelt an die Organisation und inline auf
der Trigger-Zeile gespeichert, mitsamt der `key_version`, die es versiegelt hat,
in derselben Form wie das Signing Secret eines Channel-Bots. Es wird nie im
Klartext zurückgegeben oder geloggt; die Verifikation entsiegelt es, vergleicht in
konstanter Zeit, und eine Zustellung, die scheitert, ist ein 403. Siehe
[Konzepte](concepts.md#trigger).

**Workflow-Webhooks.** Der HMAC-Key, mit dem die Zustellungen eines
Workflow-Webhooks signiert werden, von der Plattform erzeugt, für die Organisation
versiegelt und mit seiner `key_version` in der Zeile des Webhooks gespeichert. Er wird
einmal angezeigt, wenn er erstellt oder ersetzt wird, und nie wieder; eine Rotation
des Master-Keys verpackt ihn zusammen mit dem Rest neu. Siehe
[Workflows](workflows.md#a-webhook-or-a-schedule).

**Embeds.** Ein `jwt`-Widget verifiziert Besucher-Token gegen ein
HS256-Signing-Secret, das das Backend des Kunden hält. Es ist an die Organisation
des Agents versiegelt und verzeichnet seine `key_version` wie jede andere
versiegelte Zeile, sodass eine Rotation des Masterschlüssels es per `rewrap`
umhüllen kann und das Widget weiter verifiziert — während ein Embed, das seine
Version nicht verzeichnet hätte, nach einer Rotation nie wieder zu öffnen wäre.

Eine Zeile mit mehreren Chiffratspalten — die vier eines Channel-Bots, die eine
eines Embeds — versiegelt sie über `vault.seal_fields`, das jedes Feld unter einer
Version versiegelt und diese Version zum Speichern zurückgibt: der eine Weg, eine
solche Zeile zu schreiben, sodass "keine Versionsspalte" und "ein Feld auf v1
zurücksetzen" gar nicht erst von Hand schreibbar sind.

**Dienste von Drittanbietern.** Ein kleiner Katalog von Diensten, für die eine
Organisation ihren eigenen Key mitbringen darf:

| Dienst | Verwendet von |
|---|---|
| Tavily | [`web_research`](reference/capabilities.md#web-search) |
| Brave Search | `web_research` |
| Exa | `web_research` |
| Logfire | [Observability](reference/spec.md#observability) pro Agent — Traces in ein eigenes Projekt |
| LlamaParse | PDF-Parsing, abgerechnet auf den eigenen Key der Organisation |
| Docling Serve (Zweck `docling`) | Dokumenten-Parsing auf einem Docling Serve, den die Organisation betreibt; der Key ist optional, gehört zu einer Verbindung der Organisation und wird als `X-Api-Key` gesendet |
| ElevenLabs | [`text_to_speech`](reference/capabilities.md#text-to-speech) — Sprache in den Stimmen des ElevenLabs-Kontos der Organisation |
| BytePlus ModelArk | [`video_generation`](reference/capabilities.md#video-generation) — die Seedance-Videomodelle von ByteDance |
| Giky API | [`video_generation`](reference/capabilities.md#video-generation) — Alibabas Videomodell Wan, abgerechnet über ein Giky-API-Konto |

## Was nie passiert { #what-never-happens }

!!! success "Vier Garantien, festgehalten durch Tests statt durch Konvention"

    Kein Klartext in einer Antwort, in einer Logzeile, in einem Audit-Eintrag
    oder in einem exportierten Spec - und eine Capability erfährt nie, woher ihre
    Zugangsdaten kamen.

- **Keine API-Antwort gibt einen Klartext zurück.** Es gibt keinen Endpunkt
  dafür. Der Service, dem die Secrets einer Organisation gehören, hat zwei Leser,
  die einen liefern, und keiner von beiden reicht ihn an einen Aufrufer weiter:
  der des Runners, während er einen Agent baut, und der des Model-Katalogs, der
  ein Bearer-Token für eine einzige ausgehende Anfrage an einen Provider ausgibt
  und die zurückgekommenen Modellnamen liefert. Nichts außerhalb dieses Service
  öffnet ein Secret — die Route für die Modellauflistung tat das früher, und das
  war der Schichtungsdefekt.
- **Keine Logzeile und kein Audit-Eintrag enthält einen.** Jedes Feld, das ein
  Secret trägt, ist ein Pydantic-`SecretStr`, sodass die Dataclasses mit
  Zugangsdaten sich in einer Repr selbst maskieren — und das ist der Weg, auf dem
  ein Klartext-Key normalerweise entkommt.
- **Kein Spec trägt einen.** Ein exportiertes Agent-Spec referenziert Secrets über
  IDs. Genau das macht es sicher, es in das Git-Repository eines Kunden zu
  committen.
- **Eine Capability erfährt nie, woher ihre Zugangsdaten kamen**, und das Model
  sieht sie überhaupt nicht.

Diese vier sind durch Tests festgehalten, nicht durch Konvention.

Ein Zugangsdatum, das jemand in einen Chat eingibt oder einfügt, ist kein
Vault-Secret. Ohne Schutzregel wird es mit der Unterhaltung gespeichert und so an das
Modell gesendet, wie es eingegeben wurde. Ist bei der Capability
[Schutzregeln](reference/capabilities.md#guardrails) `redact_secrets_in`
eingeschaltet, erreicht es das Modell und die gespeicherte Unterhaltung als
Platzhalter. Zugangsdaten, die ein Agent braucht, gehören in den Vault oder eine
Verbindung.

## Zugriff { #access }

| Berechtigung | Gewährt |
|---|---|
| `secrets:view` | Sehen, dass ein Secret existiert, welche Art es hat, wie es beschriftet ist |
| `secrets:create` | Ein neues Secret ablegen |
| `secrets:edit` | Rotieren, löschen |
| `mcp:manage` | MCP-Verbindungen der Organisation und deren Zugangsdaten |
| `connections:manage` | Organisationsweite Zugangsdaten: Integrationen von Sync-Sources und Sandbox-Hosts |
| `models:manage` | Model-Profile: ihr Provider, Endpunkt und Schlüssel |

Die Reichweite unterscheidet sich nach Rolle — ein Owner bearbeitet jedes Secret
der Organisation, ein Member nur seine eigenen. Ein Secret kann außerdem über
einen Resource Grant an ein bestimmtes Mitglied oder einen bestimmten Agent
freigegeben werden, was den Zugriff auf genau diese eine Zeile erweitert, ohne
jemanden zu befördern. Siehe [Berechtigungen](permissions.md).

Die Spalte **Verwendet von** im Vault listet alles, was jetzt auf einen Schlüssel
verweist: Agents, Umgebungen, Routinen, Workflows, Wissensdatenbanken und ihre
Synchronisationsquellen, Modellprofile, Verbindungen, Kanal-Bots und die
Einstellungen der Organisation selbst. Etwas im eigenen Bereich eines Mitglieds,
etwa seine Beobachtung oder eine Aufgabe in seinem Chat, erscheint nur als
„Beobachtung eines Mitglieds“, ohne Namen und ohne Link. Alles andere, was Sie
selbst nicht öffnen dürfen, etwa der private Workflow eines anderen Mitglieds,
erscheint als „ein verborgener Workflow“. Frühere Läufe, die mit
einem Schlüssel bezahlt wurden, zählen nicht als Verwendung.

Ein Schlüssel, auf den nichts verweist, wird zum Löschen vorgeschlagen, sobald
er vor 30 Tagen gespeichert wurde. Siehe
[API-Schlüssel und Vault-Schlüssel](governance.md#housekeeping-keys).

Wer einen Tresor-Zugangsschlüssel rotiert, den ein Modellprofil mit eigenen
Preisen verwendet, braucht zusätzlich `budgets:manage`.

## Betrieb { #operations }

Der Masterschlüssel ist `VAULT_MASTER_KEY`. Er fällt auf `SECRET_KEY` zurück,
damit ein frischer Checkout ohne zusätzliche Einrichtung läuft, und die
Konfiguration lehnt einen nicht gesetzten Schlüssel überall außer in
`local`/`development` ab — Staging ist ein vollwertiges Deployment und hält
regelmäßig echte Provider-Keys, also bekommt es dieselbe Ablehnung wie
Produktion.

!!! danger "Jeden konfigurierten Schlüssel zu verlieren heißt, alle gespeicherten Zugangsdaten sind weg"

    Es gibt keinen Wiederherstellungsweg und keine Escrow-Kopie: jedes Secret muss
    von Hand neu eingegeben werden. Sichern Sie den Schlüssel an einem Ort, an dem
    das Datenbank-Backup nicht liegt.

Rotieren ist eine gestufte Operation, und `VAULT_MASTER_KEYS` ist die gestufte
Form: eine JSON-Abbildung jeder noch genutzten Version. Die höchste Version
versiegelt neue Secrets; die älteren halten bestehende Zeilen lesbar, bis sie neu
umhüllt sind. `key_version` auf jeder versiegelten Zeile verzeichnet, welche
Version sie umhüllt hat, und nach einer Version zu fragen, für die kein Schlüssel
konfiguriert ist, scheitert unter Nennung des fehlenden Eintrags statt als
allgemeiner Entschlüsselungsfehler.

```bash
# 1. Configure both keys — the old one as the version that sealed today's rows,
#    the new one above it — and unset the single VAULT_MASTER_KEY.
#    VAULT_MASTER_KEYS={"1": "<old>", "2": "<new>"}
# 2. Prove every stored envelope opens before anything moves:
uv run agenticos cmd vault-rotate --dry-run
# 3. Re-wrap every sealed row to the new version:
uv run agenticos cmd vault-rotate
# 4. Once it reports zero failures, drop version 1 from VAULT_MASTER_KEYS.
```

!!! warning "Entfernen Sie den alten Schlüssel nicht, bevor `vault-rotate` null Fehlschläge meldet"

    Eine Zeile, die scheitert, wird benannt und bleibt, wie sie war, und der
    Befehl endet mit einem Exit-Code ungleich null - Version 1 bei einer
    unvollständigen Rotation zu entfernen macht diese Zeilen unlesbar.

`vault-rotate` läuft über jede Tabelle, die Envelopes hält, und verschiebt die
Chiffrate einer Zeile gemeinsam mit deren Versionsspalte, oder gar nicht. Eine
Zeile, die keinen Envelope hält, aber eine Version nennt — eine Verbindung, deren
Zugangsdaten geleert wurden —, bekommt diese Angabe ebenfalls auf die aktuelle
Version verschoben, sodass das nächste dort hinein versiegelte Secret auf einem
Schlüssel landet, den es noch gibt. Nur der umhüllte Datenschlüssel wird neu
versiegelt — die Nutzlasten bleiben unberührt, und das macht die Rotation
günstig.

```bash
uv run agenticos cmd doctor    # says whether a dedicated key or the SECRET_KEY fallback seals the vault
```

`make platform-bootstrap BOOTSTRAP_API_KEY=sk-...` hinterlegt den ersten
Provider-Key für Sie. Siehe [Konfiguration](configuration.md) für die Umgebung
und die [Produktionscheckliste](configuration.md#production-checklist), bevor Sie
mit einem generierten Standardwert live gehen.

## Zusammenfassung { #recap }

- **Ein Modul**, `app/core/vault.py`. Es gibt keinen zweiten Mechanismus, und
  einen hinzuzufügen ist der Defekt, den zwei Migrationen entfernt haben.
- Ein Secret wird mit einem eigenen Datenschlüssel versiegelt, umhüllt von einem
  Schlüssel, der aus dem Masterschlüssel **und dem besitzenden Scope** abgeleitet
  ist — ein Chiffrat kann sich also nicht zwischen Eigentümern bewegen.
- Ein Secret hat eine **Art**, weil `aws_credentials` vier Felder sind und eines
  davon nicht geheim ist.
- Vier Garantien, durch Tests festgehalten: kein Klartext in einer Antwort, einem
  Log, einem Audit-Eintrag oder einem exportierten Spec.
- Die Rotation ist **gestuft** — beide Versionen konfigurieren,
  `vault-rotate --dry-run`, rotieren, dann den alten Schlüssel entfernen, sobald
  null Fehlschläge gemeldet werden.


Die Zustimmung zu externen A2A-Quellen bindet auch die Autorisierungsgeneration des referenzierten Tresorschlüssels. Ein neuer Wert macht die Prüfung ungültig, selbst bei gleicher Secret-ID. Umbenennen und Wartung der Tresorverschlüsselung erhalten diese Generation. Bestehende A2A-Zustimmungen müssen nach diesem Upgrade erneut geprüft werden.

## Copilot OAuth { #copilot-oauth-storage }

Persönliche Copilot-OAuth-Token liegen im bestehenden benutzerverschlüsselten Modellspeicher, ohne Organisationsschlüsselersatz. Geräteautorisierung ist an Eigentümer, Mandant und Agent gebunden und läuft in Redis ab; Token erscheinen weder in API-Antworten noch Auditdetails. Neue Anmeldung, Schlüsselwechsel und Trennen ändern eine Datenbankgeneration in derselben Transaktion. Diese Metadaten bleiben nach Schlüssellöschung zur Abwehr älterer Freigaben bestehen, erscheinen ohne Generationswert im persönlichen Datenexport und werden mit Mitgliedschaft oder Benutzer gelöscht. Trennen entfernt lokale Zugangsdaten; widerrufen Sie die OAuth-App separat in GitHub.

Vor jeder Modellanfrage werden persönliche Copilot-Zugangsdaten gegen die gespeicherte Verbindungsversion geprüft. Das Trennen oder Ersetzen der Verbindung blockiert weitere Anfragen eines laufenden Durchlaufs; eine bereits gesendete Anfrage kann nicht zurückgezogen werden.


## Speicherung von MCP-OAuth-Clients { #mcp-oauth-client-storage }

Der Typ `mcp_oauth_client` verschlüsselt Server-URL, öffentliche Client-ID und optionales Client-Secret zusammen. Wähle beim Anlegen im Vault den Zweck `custom`. Nur organisationsweit sichtbare Instanzen werden für die automatische MCP-Anmeldung verwendet. Die Datenbank hält eine normalisierte Serveridentität für die eindeutige Zuordnung; das Client-Secret wird niemals im Klartext gespeichert. Die organisationsweite Freigabe eines privaten Clients wird verweigert, wenn bereits ein anderer Client für diesen Server existiert.

Persönliche OAuth-Autorisierungen halten Quellorganisation, Secret-ID und Autorisierungsgeneration in ihrem eigenen verschlüsselten Payload fest. Rotation, Löschung oder Verlust der organisationsweiten Sichtbarkeit der Quelle machen diese Autorisierungen ungültig. Das Verbindungsverhalten beschreiben [gemeinsame MCP-OAuth-Clients](mcp.md#shared-mcp-oauth-clients).

Schlüssel privater verwalteter Browserprofile verwenden `VaultScope.user`; Organisation, Verbindung und logische Profilidentität stehen ebenfalls im verschlüsselten Umschlag. Sie sind keine Organisationsgeheimnisse und gelangen weder in Specs noch API-Antworten oder Audit-Nutzdaten. Die Vault-Rotation umfasst verwaiste Bereinigungsbelege und aktive Profile. Das verschlüsselte Archiv bleibt im sandboxd-Speicher; [Browser-Ruhezustand und Löschung](sandbox.md#state-after-browser-and-desktop-sleep) beschreiben seine Lebensdauer.

Das automatisch gespeicherte Sandbox-Zugangsdatum des Deployments besitzt einen reservierten Vault-Namen. Gewöhnliches Anlegen, Umbenennen und manuelles Rotieren können diese Identität weder übernehmen noch verändern; die Deployment-Einrichtung rotiert sie über ihren vertrauenswürdigen Pfad. Sie gilt nur für bekannte lokale sandboxd-URLs dieses Deployments, auch bei Prüfung und Laufzeitauflösung. Ein entfernter Host benötigt einen separaten, ausdrücklich gewählten Vault-Eintrag, selbst wenn ein Betreiber absichtlich gleiche Tokenwerte konfiguriert. Das Abtrennen der Zugangsdaten einer Verbindung bleibt möglich und verhindert ihre Nutzung. Früher umbenannte Einträge besitzen keine unveränderliche Herkunftsmarkierung und können rückwirkend nicht als automatisch klassifiziert werden.
