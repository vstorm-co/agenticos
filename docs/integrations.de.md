---
source_sha: "7f444189ef5f"
---

# Integrierte Integrationen { #built-in-integrations }

Persönliche Konten verbinden Sie unter **Chat-Steuerung → Einstellungen → Ihre Konten** in `/chat` oder **Integrationen** (`/mcp-servers`), wo integrierte Dienste zuerst erscheinen. Organisationskonten werden unter **Vault → Konto verbinden** verbunden. Mehrere Konten desselben Anbieters sind möglich. Jedes Google-, Microsoft- oder Slack-Produkt ist eine eigene Capability in der **Toolbox**. Die Integrationen verwenden Anbieter-APIs direkt; Anbieter-MCP-Server, Google Workspace MCP Preview und eine Microsoft-Copilot-Lizenz sind nicht erforderlich.

Sie können Ihr Konto auch direkt in den Produkteinstellungen in der **Toolbox** eines Agenten verbinden.


## Mit AgenticOS fortfahren { #continue-with-agenticos }

Die gemeinsame Option **Mit AgenticOS fortfahren** zeigt beim Verbinden eines Kontos, wie Sie Zugriff erhalten. Die Anbieterzustimmung erfordert einen Bridge-Zugangscode für Ihre Installation. Fordern Sie einen Zugangscode unter **kacper.wlodarczyk@vstorm.co** an und nennen Sie Ihre Organisation, die genaue öffentliche AgenticOS-URL, die gewünschten Anbieter und einen Kontakt für Sicherheitsvorfälle. Vstorm prüft jeden Antrag einzeln; Zugang wird nicht automatisch erteilt. Konfigurieren Sie nach Freigabe im Backend `OAUTH_BRIDGE_URL=https://bridge-agenticos.testapp.ovh` und den erhaltenen `OAUTH_BRIDGE_ACCESS_KEY`. Der Schlüssel gehört ausschließlich in die geheime Serverkonfiguration, niemals in Frontend-Variablen, Agentenspezifikationen oder die Versionsverwaltung. Die Zustimmung ist erst möglich, wenn Schlüssel, Ziel und Anbieter zugelassen sind. **Eigene Zugangsdaten verwenden** bleibt ohne Vstorm-Freigabe oder Bridge-Schlüssel verfügbar.

Nur OAuth-Codeaustausch und Erneuerung laufen über die Bridge. Tokens liegen verschlüsselt im eigentümergebundenen Vault dieser Instanz; Arbeitsdaten gehen direkt an Google, Microsoft oder Slack. Die Bridge speichert App-Zugangsdaten und einen Verschlüsselungsschlüssel in der Serverkonfiguration, ohne Benutzertoken-Datenbank. Verschlüsselte, befristete Übergabetickets verlangen PKCE; Erneuerungen benötigen eine an Token und OAuth-App gebundene Bestätigung. Der Betreiber bleibt vertrauenswürdig, da Tokens vorübergehend im Prozessspeicher existieren. Anbieterprüfung, Vertriebsregeln und Mandantenzustimmung gelten weiterhin.

**Google:** Für die externe Nutzung sensibler oder eingeschränkter Berechtigungen ist eine Prüfung durch Google erforderlich, sofern keine Ausnahme gilt. Gmail und Drive können eingeschränkte Berechtigungen anfordern. Greift Ihre Anwendung von einem Drittanbieterserver aus oder über diesen auf eingeschränkte Daten zu, verlangt Google eine jährliche Sicherheitsbewertung (CASA). Siehe [Googles Prüfanforderungen](https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification).

**Slack:** Die gemeinsame App steht für genehmigte interne Tests zur Verfügung. Der kommerzielle Vertrieb erfordert eine Freigabe durch Slack. Bei neuen betroffenen Installationen außerhalb des Slack Marketplace begrenzt Slack den Abruf von Verläufen und Threads auf eine Anfrage pro Minute und 15 Einträge pro Anfrage. Slack beschränkt auch Massenexporte durch Drittanbieter. Prüfen Sie vor der Aktivierung von Wissenssynchronisierung oder Polling in externen Workspaces die [Slack-API-Bedingungen](https://slack.com/terms/api) und [Abruflimits](https://docs.slack.dev/changelog/2025/05/29/rate-limit-changes-for-non-marketplace-apps/).

Die Bridge unterstützt native Produkt-Capabilities sowie persönliche und Organisationskonten, auch mehrere gleichzeitig. Mirage-Mounts mit benötigtem OAuth-App-Secret verwenden weiterhin eigene Zugangsdaten. Eine erneute Verbindung behält die ursprüngliche Quelle. Ein geänderter Broker-Origin erfordert erneutes Verbinden; Tokens gehen niemals an einen anderen Broker.

Der Betreiber verwaltet Zugänge ausschließlich über die CLI. Schlüssel sind an einen exakten Instanz-Origin, genehmigte Anbieter und ein Ablaufdatum gebunden; gespeichert werden Schlüsselhashes und Zugangs-/Kontaktmetadaten, keine Benutzertokens.

Ein Widerruf sperrt folgende Starts, Rückrufe, Codeaustausche und Erneuerungen, zieht aber bereits ausgestellte Anbietertokens nicht zurück und stoppt keine laufende Anbieteroperation. Widerrufen Sie bei einem Verdacht auch die Anbieterfreigabe. Ein Ersatzschlüssel erfordert eine erneute Kontoverbindung. Betreiber eigener Bridges stellen eigene Schlüssel aus. Lesen Sie vor der Verbindung die Datenschutz- und Nutzungsbedingungen der Bridge sowie die Regeln Ihrer Instanz; die Bridge bleibt vertrauenswürdig zu behandeln, da sie Tokens im Arbeitsspeicher verarbeitet.

Beim Export eines Agent-Bundles werden die gebundenen Organisationskonten als Referenzen erfasst. Wählen Sie beim Import ein vorhandenes Organisationskonto desselben Anbieters. Das Bundle enthält keine OAuth-Zugangsdaten.

## Ein Konto einrichten { #set-up-an-account }

Bei eigenen Zugangsdaten öffnet zuerst ein Administrator **Vault → Integrationen**, registriert die Anbieter-App und speichert einen organisationsweit sichtbaren OAuth-Client. Hier stehen Callback-URL, Konsole und Berechtigungen. „OAuth-Client gespeichert“ bestätigt nur die gespeicherte Konfiguration; Zustimmung oder App-Freigabe durch den Anbieter kann weiterhin nötig sein. Fehlende oder mehrere Clients blockieren die Kontoanmeldung mit einem Hinweis an den Administrator. Mitglieder wählen danach Apps und melden sich im Chat oder Profil an, ohne die Anbieter-Konsole einzurichten. Lesezugriff ist Standard; Schreibrechte sind optional.

Wählen Sie unter **Konto verbinden** einen bestimmten Dienst, etwa Gmail, Google Calendar, Outlook mail oder Excel. Google- und Microsoft-Dienste haben jeweils einen eigenen Eintrag mit Logo. Das Zustimmungsformular wählt nur diesen Dienst vor; vor der Anmeldung können Sie weitere hinzufügen. Die Auswahl gewährt noch keinen Zugriff: Dazu müssen Sie dem Anbieter zustimmen.

Google: Cloud-Projekt anlegen, die aufgeführten APIs aktivieren (`gcloud services enable` steht im Assistenten), Zustimmungsbildschirm konfigurieren und einen OAuth-Client **Web application** erstellen. Callback exakt kopieren und `google_oauth_app` speichern. Internal gilt für die Workspace-Organisation des Projekts. Bei External/Testing können Refresh-Tokens nach sieben Tagen ablaufen. Der normale API-Zugriff braucht weder einen AI-powered-agent-Client noch gehostete MCP-APIs.

Microsoft: Registrieren Sie eine Entra-App, wählen Sie Kontotypen und Mandant aus und fügen Sie die im Assistenten angezeigte Web-Umleitungs-URI und die delegierten Graph-Berechtigungen hinzu. Speichern Sie `microsoft_oauth_app`. Für private Konten und Geschäfts-, Schul- oder Unikonten stehen die jeweils von Graph unterstützten Vorgänge zur Verfügung. Teams und die Verfügbarkeitsabfrage im Outlook-Kalender benötigen ein Geschäfts-, Schul- oder Unikonto.

Wenn Sie Teams auswählen, fordert AgenticOS `ChannelMessage.Read.All` zum Lesen von Kanälen an. Ein Mandantenadministrator muss diese Berechtigung auch für die gemeinsame Bridge-App erteilen. Die Mandantenrichtlinie kann für weitere delegierte Berechtigungen eine Zustimmung verlangen. Siehe die [Microsoft Graph-Berechtigungen](https://learn.microsoft.com/en-us/graph/permissions-reference#channelmessagereadall).

Der Assistent fordert für Dateien und Word Zugriff auf die eigenen Dateien des angemeldeten Benutzers an. Freigegebene Bibliotheken können weitergehende delegierte Berechtigungen erfordern, die der Assistent nicht anfordert. Für die Synchronisierung einer einzelnen SharePoint-Website verwenden Sie eine Entra-App mit `Sites.Selected` und einer expliziten Freigabe für diese Website. Mit dieser Berechtigung können Sie Ordner auflisten oder bekannte Element-IDs verwenden. Die Laufwerksuche in Graph erfordert weitergehende Berechtigungen. [OneDrive-Berechtigungen](https://learn.microsoft.com/en-us/onedrive/developer/rest-api/concepts/permissions_reference) · [Laufwerksuche in Graph](https://learn.microsoft.com/en-us/graph/api/driveitem-search?view=graph-rest-1.0#permissions)

Für das Lesen von Excel-Arbeitsblättern verlangt Microsoft Graph die delegierte Berechtigung `Files.ReadWrite`. Mit einem schreibgeschützt verbundenen Konto können Sie Arbeitsblätter auflisten. AgenticOS blockiert das Anhängen von Zeilen. [Berechtigungen für Excel-Arbeitsblätter](https://learn.microsoft.com/en-us/graph/api/worksheet-list?view=graph-rest-1.0#permissions)

Slack: Die Anbieter-Konsole öffnet ein Manifest mit Callback und unterstützten Benutzerrechten. Prüfen Sie die Rechte vor der Registrierung; jede Kontoanmeldung fordert weiterhin nur den gewählten Lese-/Schreibzugriff an. Speichern Sie `slack_oauth_app`. Eine Channel-Bot-App kann durch Benutzerrechte und Callback ergänzt werden. Workspace-App-Limits und Administratorfreigaben bleiben bestehen. **Agents → MCP Server** wird nur für den gehosteten Slack-MCP-Server benötigt.

## Alternativen zu OAuth { #alternatives-to-oauth }

Die Wahl der Anwendungsidentität erfordert Bearbeitungszugriff auf ihren Vault-Zugang, auch bei persönlichen Konten. Lesezugriff auf einen geteilten Zugang erlaubt keine Identitätsübernahme. Persönliche Konten prüfen diesen Bearbeitungszugriff vor jedem Tokenaustausch erneut.

Google unterstützt `gcp_service_account` aus dem Vault und ein Subject für die domänenweite Workspace-Delegierung. Der Workspace-Administrator muss die angezeigten Scopes freigeben. Ein normales Dienstkonto erreicht nur freigegebene Ressourcen und wird nicht zu einem persönlichen Gmail-Konto.

Microsoft unterstützt ein `entra_app`-Client-Geheimnis und Anwendungsrechte mit Administratorzustimmung. Für Mail/Kalender das Postfach angeben, für Teams die Verzeichnisobjekt-ID des Benutzers, damit Erwähnungen ohne umfassenden Verzeichniszugriff erkannt werden. Excel-Arbeitsmappen erfordern delegiertes OAuth. Normale Teams-Nachrichten können nicht mit Anwendungsrechten gesendet werden; dafür delegiertes OAuth verwenden. Der Assistent zeigt die passenden delegierten oder Anwendungsrechte.

Microsoft-Anwendungskonten speichern nur die vom Tenant zurückgegebenen Graph-Rollen für die ausgewählten Produkte. Der schreibgeschützte Modus blockiert Schreibvorgänge zusätzlich lokal, auch wenn Entra eine umfassendere Rolle erteilt hat. Jede Erneuerung prüft die gespeicherten Rollen erneut; nach geänderter Zustimmung das Konto neu verbinden.

Diese Einrichtung benötigt einen lesbaren Graph-Rollen-Claim im Token des festen Microsoft-Token-Endpunkts. Opake oder verschlüsselte Anwendungstoken werden mit einem Hinweis auf delegiertes OAuth abgelehnt; AgenticOS fordert keine verzeichnisweiten Rechte zur Prüfung der Zustimmung an. Der Claim ist Konfigurationsmetadatum und authentifiziert keinen Plattformbenutzer; Microsoft Graph validiert das Bearer-Token.

Slack akzeptiert vorhandene Benutzertokens `xoxp-` und Bottokens `xoxb-`. Ein Bot schreibt als App, kann aber keine benutzerexklusive Suche verwenden. Tatsächliche Scopes werden vor jeder Operation geprüft. Tokens und Schlüssel bleiben verschlüsselt im Vault, niemals in der Agentenspezifikation.

Vor dem Speichern eines Slack-Triggers, Watches oder einer Wissensquelle prüft AgenticOS den Verlaufzugriff jeder ausgewählten Unterhaltung. So werden die passenden Rechte für öffentliche/private Kanäle und Direkt-/Gruppennachrichten sowie die Mitgliedschaft ohne zusätzliche Verzeichnisrechte geprüft. Unlesbare Unterhaltungen werden bei der Einrichtung abgelehnt.

**IMAP** ist eine getrennte, nur lesende Mailverbindung: Host, Port mit geprüftem TLS, Benutzername, App-Passwort und fester Ordner. Der Betreiber muss den exakten Host in `MIRAGE_ALLOWED_HOSTS` zulassen. Der installierte Mirage-Mailclient wird wiederverwendet. Microsoft-365-IMAP mit Basic Auth wird hier nicht als OAuth-Alternative angeboten.

## Was ein Agent tun darf { #choose-what-an-agent-can-do }

Google: Gmail (Suche, Lesen, Labels, Entwurf/Versand), Calendar (Termine und Verfügbarkeit), Drive (Suche, Metadaten, Lesen, Upload und Kopien), Docs, Sheets und Slides (Lesen/Erstellen/Ändern). Sheets bietet Bereiche, angehängte Zeilen und Zelländerungen.

Rufe bei langen Threads `gmail_read_thread` mit `format=metadata`, `metadataHeaders=From,Subject` und `fields=messages(id,payload/headers)` in `query` auf. Lies dann mit `gmail_read_message` eine einzelne ID. Beide Aufrufe unterstützen `minimal`, `metadata` und `full` (Standard). Gib durch Kommas getrennte Headernamen nur bei `metadata` an.

Microsoft: Outlook-Mail, Calendar, OneDrive/SharePoint-Dateien, Excel, Word-Dokumente sowie Teams-Chats und -Kanäle. Slack bietet Suche, eigene Erwähnungen, Verlauf/Threads, Kanäle/Benutzer, Nachschlagen, Beiträge/Antworten, DMs und Reaktionen. IMAP liest und sucht, ohne Nachrichten als gelesen zu markieren.

Ein verbundener Google- oder Outlook-Kalender kann Sie als **In einer Besprechung** anzeigen ([Wer erreichbar ist](console.md#presence)). Nach Ihrer Zustimmung prüft AgenticOS etwa alle fünf Minuten die Belegtzeiten der nächsten acht Stunden und speichert nur die Endzeit der laufenden Besprechung. Outlook erfordert ein Geschäfts- oder Schulkonto. Die Freigabe ist standardmäßig aus. Aktivieren Sie unter **Status** die Option **Besprechungen aus meinem Kalender zeigen**. Die Einstellung gilt für alle Ihre Organisationen. Belegtzeiten sieht jeweils nur die Organisation, in der Sie den Kalender verbunden haben.

Verbundene Drive-, SharePoint- und Slack-Leser beziehen vor jeder Provideranfrage das Token des autorisierten Kontos erneut. Lange Synchronisierungen können OAuth dadurch erneuern, ohne Refresh-Secrets in der Connector-Konfiguration zu speichern. Der Entzug der Eingabekontofreigabe stoppt auch natives Trigger-Polling vor dem Tokenzugriff. Microsoft-Dateitrigger erkennen eigene Änderungen von Anwendungskonten anhand des konfigurierten Benutzers und der Anwendungs-ID; der standardmäßige Eigenänderungsfilter unterdrückt sie.

Wählen Sie **personal**, um die Konten der Person zu verwenden, die mit dem Agenten spricht. Die Capability fragt den Autor nicht nach Kontonamen der Nutzer. Vorhandene Namensfilter in gespeicherten Specs bleiben sichtbar und können ausdrücklich entfernt werden. Persönliche Werkzeuge erfordern eine private Unterhaltung, die niemand sonst liest, und aktuelle Organisationsmitgliedschaft: ein Raum, ein Projekt-Chat, ein zum Bearbeiten geteilter Chat, eine Antwort auf einen Datensatzkommentar und ein Agent, der eine Tabellenspalte füllt, erreichen sie nie; der Agent verwendet keine Konten anderer Mitglieder oder seines Herausgebers.

Wählen Sie **organization** und die für den Agenten zugelassenen Konten. Bestehende Spezifikationen mit einer `connection_id` bleiben gültig; `connection_ids` erlaubt mehrere Konten. Die Veröffentlichung prüft jedes Konto und seine aktivierten Operationen. Jede Operation prüft den aktuellen Zugriff des Bindungsautors erneut.

Das Modell erhält vor der Antwort Kontonamen und Labels, als Information und nicht als Anweisungen, weil Mitglieder sie wählen ([Autorität von Anweisungen](security.md#instruction-authority)). Es wählt ein Konto mit dem Werkzeugargument `account_name` und kann mehrere Konten in einer Anfrage verwenden. Ist die Kontowahl unklar, fragt es vor dem Datenzugriff nach. Fehlenden Zugriff erklärt es mit Hinweisen zu Chat-Einstellungen oder Vault. Workflow-Operationen akzeptieren ebenfalls `account_name` als Eingabe, wenn mehrere Konten konfiguriert sind. Neue oder erneut autorisierte Konten erfordern eine Quellenprüfung, bevor eine Routine sie verwenden darf.

Jeder Schreibzugriff in Agentenläufen benötigt menschliche Freigabe, auch bei einer schwächeren Werkzeugüberschreibung. Deaktivierte Werkzeuge werden nicht angeboten. Workflows nutzen dieselben Operationen als `integration.<product>.<operation>` mit denselben Konto- und Transportprüfungen. Schreibzugriffe werden nicht automatisch wiederholt; für menschliche Prüfung im Workflow davor einen Approval-Knoten setzen.

Dateiknoten nehmen Base64-Inhalt an, niemals einen lokalen Serverpfad. Word erstellt `.docx` aus Titel und Absätzen. Upload/Download sind auf 20 MB begrenzt, JSON auf 2 MB und extrahierter Text auf 100.000 Zeichen. Ein fehlgeschlagener Schreibzugriff kann bereits angekommen sein: vor erneutem Senden den Anbieter prüfen.

Die Auswahl „schreibgeschützt“ begrenzt OAuth-, Anwendungs- und eingefügte Slack-Token-Konten lokal. Bereits erteilte Schreibrechte beim Anbieter umgehen diese Grenze nicht, auch nicht bei inkrementeller Google-Zustimmung. Um die Auswahl zu ändern, das Konto erneut verbinden und Schreibzugriff ausdrücklich aktivieren.

Die Veröffentlichung einer Organisationskontobindung prüft die Bereiche jedes aktivierten Werkzeugs. Bei einem reinen Lesekonto Schreibwerkzeuge vor der Veröffentlichung deaktivieren oder das Konto mit Schreibrechten neu verbinden.

## Wissen, Trigger und Watches { #knowledge-triggers-and-watches }

Drive- und SharePoint-Quellen können dieselbe Organisationsverbindung statt separater Zugangsdaten verwenden. OneDrive nutzt den SharePoint-Connector mit gewähltem Laufwerk/Ordner. Slack indexiert nur gewählte Kanäle und Threads. Jede Synchronisierung prüft die Autorisierung erneut; gemeinsame Wissensquellen verwenden keine privaten Mitgliederkonten.

Routine-Trigger verwenden die bestehende transaktionale Warteschlange, Deduplizierung und genehmigte Quellenrichtlinie. Gmail-/Outlook-Filter, Terminvorlauf und Dateiänderungen funktionieren mit nativen Konten. Slack ergänzt Nachrichten, Erwähnungen und DMs; Teams Nachrichten/Erwähnungen; IMAP neue Mail. Sheets verfolgt **angehängte Zeilen** einer gewählten Tabelle und eines Blatts. Die Basis ist die letzte belegte Zeile im Spaltenbereich A:ZZ; Einfügen/Löschen und Änderungen bestehender Zeilen sind keine Anhänge.

Eine Watch wählt eine persönliche Verbindung und ein Produkt. Von diesem Konto erhält sie nur ein festes, lesendes Änderungswerkzeug, und was sie findet, kommt in Ihren Posteingang. Das Produkt zuerst am Agenten aktivieren. Slack-Unterhaltungen und delegierte Teams-Chats werden in der Capability gewählt. Teams-Kanäle heißen `channel/team-id/channel-id`; eine Teams-App-Watch ohne Unterhaltungen liest alle Chats des konfigurierten Benutzers.

Jede Watch hat einen eigenen dauerhaften Cursor, der erst nach erfolgreicher Verarbeitung fortschreitet. Neue/zurückgesetzte Cursor starten still. Gmail nutzt History-IDs, Outlook/Kalender Anbieter-Cursor, Slack Zeitstempel pro Unterhaltung und IMAP UIDVALIDITY/UID. Delegierte Teams-Chats nutzen `lastModifiedDateTime`, Kanal- und Anwendungsfeeds Graph Delta. Bei einem zu großen Rückstand die Quelle eingrenzen.

Über die betroffene Kontozeile werden Zugangsdaten im bestehenden Datensatz ersetzt. Konto-ID und stabiler Name bleiben für Agenten-, Quellen- und Trigger-Verweise erhalten; die Autorisierungsgeneration ändert sich und bestehende Routinen benötigen eine Quellenprüfung. Dieselbe Anmeldemethode verwenden. Polling-Fehler erscheinen am Konto und verschwinden nach erfolgreichem Lesen. Ein unzugängliches Tabellenblatt behält seinen Cursor, während gesunde Tabellenblätter weiterlaufen. Slack-Änderungsfeeds schließen Nachrichten des verbundenen Benutzers oder Bots aus, um Antwortschleifen zu verhindern.

Siehe [Capabilities](reference/capabilities.md), [Trigger](triggers.md), [Governance und Watches](governance.md#proactive-work) und [MCP](mcp.md).

Vergeben Sie beim Verbinden ein Label wie Arbeit; verwenden Sie es für das entsprechende Konto jeder Person.

Native Trigger benötigen beim Erstellen über die API `connection_id`. Filteränderungen prüfen Konto, Rechte und Gesprächsauswahl erneut. Jede eigene Slack-/Teams-Gesprächsauswahl hat einen eigenen Cursor und versorgt nur die zugehörigen Trigger; eine Auswahl kann bis zu 20 Gespräche umfassen.

Bei delegierten Teams-Konten überspringt das Polling Nachrichten des verbundenen Benutzers. Die Antwort eines Agents löst die Routine dadurch nicht erneut aus.

## Verbindung ohne Browser { #connect-without-a-browser }

IMAP und Odoo lassen sich über die HTTP-API verbinden. Kopieren Sie die [IMAP-Vorlage](assets/setup/imap-account.example.json) oder [Odoo-Vorlage](assets/setup/odoo-account.example.json) und die [curl-Authentifizierungsvorlage](assets/setup/agenticos-auth.example.conf) außerhalb des Repositorys. Ersetzen Sie alle Beispielwerte durch das genehmigte Testkonto und ein [AgenticOS-Zugriffstoken](api.md). Beschränken Sie den Zugriff auf beide Dateien auf den Betreiber (`chmod 600 account.json auth.conf`); committen Sie keine ausgefüllten Zugangsdaten. Die Vorlagen enthalten keine gültigen Zugangsdaten.

Ergänzen Sie den genauen IMAP-Host in `MIRAGE_ALLOWED_HOSTS` oder den Odoo-Host in `ODOO_ALLOWED_HOSTS` im Backend, ohne vorhandene Einträge zu entfernen. IMAP nutzt geprüftes TLS; Odoo benötigt HTTPS und JSON-2 ab Version 19. Senden Sie die Anfrage an Ihre AgenticOS-Instanz:

```bash
curl --fail-with-body --config auth.conf --json @account.json \
  https://agenticos.example.com/api/v1/me/connected-accounts/imap
```

Für Odoo endet der Pfad auf `/odoo`; Schreibzugriff bleibt in der Vorlage ausgeschaltet. Organisationskonten verwenden `/api/v1/connected-accounts/imap` oder `/odoo`; der Aufrufer benötigt `mcp:manage`. Eine erfolgreiche Antwort enthält die Verbindungs-ID, keine Zugangsdaten. Für eine erneute Verbindung ergänzen Sie `connection_id`. Abgelehnte Hosts oder ungültige Zugangsdaten müssen vor der Nutzung korrigiert werden. Vorlagen und lokale Tests belegen keine Verbindung zu einem echten Dienst.

### Routinen im Terminal konfigurieren { #configure-polled-routines-from-the-terminal }

Für ein bereits verbundenes Konto zeigt `integration-trigger-setup --list` die nativen Polling-Vorlagen aus dem Plattformkatalog ohne Netzwerkzugriff. `--accounts` liest verfügbare Konto-IDs, Eigentümer sowie Wiederverbindungs- und Polling-Status von der eigenen Instanz. Google, Microsoft und andere Anbieter werden dabei nicht kontaktiert. Es ist keine vollständige Kontoliste: nicht verfügbare Konten oder Konten ohne erforderliche Berechtigungen können fehlen. Das persönliche AgenticOS-Zugriffstoken wird verdeckt eingegeben oder mit `--access-token-file` gelesen. Die Kontoliste erfordert `agents:view`; beim Erstellen prüft die bestehende API den Zugriff auf Agent und Konto.

```bash
uv run agenticos cmd integration-trigger-setup --list
uv run agenticos cmd integration-trigger-setup --accounts --portal google \
  --base-url https://agenticos.example.com --org ORGANIZATION_UUID
uv run agenticos cmd integration-trigger-setup \
  --portal google --preset inbox_only --agent AGENT_UUID \
  --connection CONNECTION_UUID --prompt-file prompt.txt
```

Der letzte Befehl gibt nur lokal eine JSON-Anfrage einschließlich Anweisungen aus; er erstellt oder startet keine Routine. Ersetzen Sie die UUID-Platzhalter und geben Sie eine UTF-8-Anweisungsdatei an. Optional übergibt `--filter-file filters.json` ein JSON-Objekt mit Filterüberschreibungen. Offline wird die Anfragestruktur geprüft, jedoch weder die Kontoverfügbarkeit noch die quellenspezifische Filtersemantik. Sheets benötigt einen Tabellenfilter; Slack und Teams benötigen gegebenenfalls eine Gesprächsauswahl. Der Server prüft diese Felder beim Erstellen.

Mit `--apply --base-url https://agenticos.example.com --org ORGANIZATION_UUID` wird die Routine **pausiert** erstellt; vor der Aktivierung ist eine Quellenprüfung erforderlich. Eine einzelne authentifizierte Anfrage erstellt sie ohne automatische Wiederholung oder Agentenlauf. Bei unklarem Ergebnis zuerst vorhandene Routinen prüfen. Polling verwendet bestehende Worker und dauerhafte Cursor. Der Befehl erstellt weder Pub/Sub-Themen noch Anbieter-Webhooks oder ablaufende Push-Abonnements und ändert kein Abfrageintervall. Eine fehlende OAuth-Verbindung erfordert weiterhin die Zustimmung des Kontoinhabers.

## Odoo { #odoo }

Verbinde Odoo 19+ über JSON-2 mit HTTPS-Ursprung, Datenbankname und API-Schlüssel eines Geschäftsbenutzers. Der Betreiber muss den genauen Host in `ODOO_ALLOWED_HOSTS` freigeben; Pfade, Weiterleitungen und eigene Ports werden abgelehnt. Odoo Online benötigt einen Custom-Tarif für externe APIs. Installiere die benötigten Module und beschränke die Odoo-Zugriffsrechte und Datensatzregeln des Benutzers. Schlüssel laufen ab: nach Rotation erneut verbinden. Schreibzugriff ist optional; jeder Agent-Schreibzugriff braucht eine Genehmigung.

Capabilities decken Kontakte, CRM, Verkauf, Rechnungen, Lager und Projekte ab. Sie bieten Feldmetadaten, begrenzte Suche/Lesezugriffe und getrennte Werkzeuge zum Erstellen/Ändern, soweit unterstützt. Lagerbestände sind schreibgeschützt; Lageroperationen nutzen Transfers und Bewegungen. Werkzeuge und Workflow-Knoten verwenden dasselbe Konto und denselben JSON-2-Adapter. Beliebige Modelle, Methoden und benutzerdefinierter Kontext sind nicht erlaubt.

Watches und Routine-Trigger lesen neue/geänderte Datensätze ihres Geschäftsbereichs. Jedes Modell hat einen eigenen `(write_date, id)`-Cursor; der erste Abruf setzt eine stille Basis. Weitere Abrufe lesen bis zu 100 Datensätze je Modell und behalten den Rückstand. Löschungen sind keine Ereignisse. Odoo-Zeitstempel haben Sekundenauflösung; mehrere Änderungen eines Datensatzes innerhalb einer Sekunde können zusammenfallen. Wissenssynchronisation indexiert nur ausgewählte Felder über ein Organisationskonto; begrenzte Listen löschen keine ungesehenen Dokumente.

Verkaufsbestätigung, Rechnungsbuchung sowie Bestätigung/Reservierung/Validierung von Transfers haben eigene genehmigungspflichtige Werkzeuge. Nutze diese Geschäftsaktionen statt Statusfelder zu schreiben. Aktionen können einen in Odoo abzuschließenden Assistenten zurückgeben; lies den Datensatz vor einer Erfolgsmeldung erneut. Rechnungen erfordern einen expliziten `move_type` (Kunde, Lieferant, Gutschrift oder Beleg). Skalare Felder und Verknüpfen/Ersetzen/Leeren von Beziehungs-IDs werden unterstützt. Erstelle oder ändere zugehörige Datensätze mit deren eigenen Werkzeugen; verschachtelte ORM-Mutationen und JSON-Objektwerte werden abgelehnt.

Der Odoo-Cursor behält außerdem einen deduplizierten Snapshot seiner Zeitstempelgrenze, damit eine spätere Änderung an einem Datensatz mit kleinerer ID erneut gelesen wird. Fingerabdrücke enthalten die zurückgegebene ID, den Anzeigenamen und das Schreibdatum. Snapshots sind auf 2000 Datensätze je Modell/Zeitstempel begrenzt; bei Überschreitung Massenänderungen aufteilen.

## Exchange Online { #exchange-online }

Outlook mail und Outlook Calendar verbinden Microsoft Exchange Online über Microsoft Graph. Nutze den Microsoft-Assistenten mit delegiertem OAuth oder ein Entra-Anwendungskonto mit Administratorzustimmung und Zielpostfach. Ein separates IMAP-Passwort oder eine Work-IQ-Lizenz ist nicht erforderlich. Dieser Weg unterstützt Exchange Online, nicht lokales Exchange oder EWS.
