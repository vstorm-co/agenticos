---
source_sha: "1aabbf1da9f3"
---

# Berechtigungen { #permissions }

Eine Regel, der der gesamte Codebestand folgt:

!!! quote "Berechtigungen sind im Code definiert. Rollen werden aus ihnen zusammengesetzt."

    Aufrufstellen prüfen **Berechtigungen**, nie Rollennamen — eine Rolle
    hinzuzufügen oder umzuformen heißt also nie, einen Endpunkt zu bearbeiten.

Der Katalog ist [`app/core/permissions.py`](reference/permissions.md). Er ist die
einzige Quelle der Wahrheit, und diese Seite erklärt ihn.

!!! warning "Es gibt drei Schichten, und sie sind voneinander unabhängig"

    Sie bilden keine Hierarchie, und keine impliziert eine andere. Die meiste
    Verwirrung über Zugriff auf dieser Plattform rührt von der gegenteiligen
    Annahme her.

    Es gab einmal eine vierte - eine Spalte `users.role` mit `admin` | `user`,
    aus dem Projekt-Template geerbt, mit `User.has_role()`, `RoleChecker` und
    einem Alias `CurrentAdmin` dahinter. Sie wurde entfernt, bevor die
    Migrationskette gestaucht wurde. Sie war eine dritte Antwort auf eine Frage,
    die die beiden unten stehenden bereits beantworteten, und sie stimmte mit
    keiner von beiden überein: Ein Konto namens `admin@example.com` saß auf
    `role = 'user'`, was sich wie eine kaputte Installation liest und Menschen
    dazu brachte, die falsche Schicht zu reparieren.

    Sie war nicht ganz wirkungslos, weshalb ihr Entfernen eine Verhaltensänderung
    war: `GET /conversations/{id}` und sein Geschwister `/messages` ließen den
    Eigentümerfilter für jeden fallen, dessen `role` `admin` sagte. Es gibt
    heute nirgends mehr ein nutzerübergreifendes *Lesen* von Unterhaltungen: Der
    deploymentweite Browser wurde zugunsten von Activity entfernt, und
    `/admin/conversations?user_id=` listet die Stränge eines Kontos auf, ohne
    einen davon zu öffnen.

```mermaid
flowchart TD
    subgraph L1["Layer 1 · the deployment"]
        A["<code>users.is_app_admin</code><br/>a boolean outside every organization"]
    end
    subgraph L2["Layer 2 · the organization"]
        B["a row in <code>organization_members</code><br/>carrying a name from <code>OrgRoleName</code>"]
    end
    subgraph L3["Layer 3 · one row"]
        C["<code>resource_grants</code><br/>and a resource's own visibility"]
    end
    A -.->|"bypasses, and the audit log is what holds it"| B
    B -->|"role scope"| E{{"effective access<br/><code>max(role scope, grant)</code>"}}
    C -->|"grant on that row"| E
```

## Schicht 1: `users.is_app_admin` - der Deployment-Superadmin { #layer-1-usersis_app_admin-the-deployment-superadmin }

Ein Boolean am Nutzer, gänzlich außerhalb von Organisationen. Zwei Wirkungen:

1. **Ein Tor vor den Deployment-Routen.** `CurrentAppAdmin` sichert
   `/admin/users`, `/admin/stats`, `/admin/conversations` (eine Auflistung, nie
   ein Transkript), `/admin/ratings`, `/admin/announcements`,
   `/admin/notifications/deliveries` und die Massen-Endpunkte unter `/rag`.
   Announcements sitzen hier statt hinter einer
   `Perm`, weil jeder Eintrag im Berechtigungskatalog sich gegen eine
   Organisation auflöst und keiner von ihnen "jede Organisation" ausdrücken
   kann ([Governance](governance.md#alerts)).
2. **Administrativer Zugriff in einer aktiven Sitzung.** `PrincipalService`
   prüft den Ausführungskontext und den Anmeldenachweis. Administratoren können
   in einer Sitzung oder über eine aktive WebSocket-Verbindung dort auf die
   gesamte Installation zugreifen, wo die Route dies zulässt. Ein API-Schlüssel
   benötigt zusätzlich `deployment:admin` und bleibt auf seine Bereiche
   beschränkt. Zugang zur Organisation und Eigentum werden weiterhin geprüft.

Aufträge in der Warteschlange, Workflows, wiederkehrende Läufe und Nachrichten
aus verknüpften Kanälen verwenden die aktuelle Mitgliedsrolle. Sie übernehmen
keine Administratorrechte aus einer früheren Sitzung. Das Kontomerkmal steht für
das Audit zur Verfügung. `app.services.authz.policies.app_admin_bypass` entscheidet.

```bash
# Grant, or revoke with --revoke.
agenticos cmd create-app-admin someone@example.com
```

`agenticos cmd bootstrap` vergibt es außerdem an den Owner, den es anlegt, und
zwar idempotent.

!!! note "Ein frischer Klon, eine alte Datenbank"

    Wird `/admin` für das von bootstrap angelegte Konto abgelehnt, wurde die
    Datenbank mit ziemlicher Sicherheit gebootstrappt, bevor es diese Vergabe
    gab. Die Spalte hat den Vorgabewert `false`, und nichts füllt sie nach.
    Führen Sie `create-app-admin` von oben aus.

## Schicht 2: die Organisationsrolle { #layer-2-the-organization-role }

Eine Zeile in `organization_members` - eine je Organisation und Nutzer - mit
einem Wert aus `OrgRoleName`. Hier fällt die große Mehrheit der Entscheidungen.

Zwei Arten von Berechtigung, und sie verhalten sich unterschiedlich.

**Globale** Berechtigungen sind binär und organisationsweit: `members:view`, `members:manage`,
`roles:manage`, `org:settings`, `org:delete`, `budgets:manage`,
`approvals:decide`, `promotions:override`, `connections:view`, `connections:manage`, `models:manage`,
`channels:manage`, `runs:view`, `audit:read`, `ml:invoke`, `api_keys:create`, `api_keys:view`, `api_keys:revoke`, `personal:consent`, `mcp:personal:use`, `rooms:create`.

**Anlegen** ist für jeden Ressourcentyp eine eigene globale Berechtigung:
`agents:create`, `collections:create`, `skills:create`, `context:create`, `tables:create`,
`workflows:create`, `secrets:create`, `artifacts:create`, `datasets:create`,
`event_sources:create` und `projects:create`. Sie hat keinen Scope, weil es noch keine
Zeile gibt, die ein Scope erreichen könnte. Sie ist von `edit` getrennt, weil ein
Grant `edit` auf einer Zeile erweitert und eine Freigabe nie zum Recht werden darf,
neue Zeilen anzulegen. Jede eingebaute Rolle hält `<resource>:create` genau dort,
wo sie `<resource>:edit` in irgendeinem Scope hält; ein Operator hält deshalb nur
`projects:create`. Die Ausnahme sind MCP-Verbindungen: `mcp:manage` deckt das
Hinzufügen ab.

Um den installierten AgenticOS-Startagenten vorzubereiten, benötigen Sie die Berechtigung, diesen Agenten zu bearbeiten und zu veröffentlichen. Hat die Organisation noch keinen Startagenten, erfordert die Installation zusätzlich `agents:create`.

Beim Erstellen einer Ressource können Sie festlegen, wer Zugriff erhält, und einzelne Personen und Gruppen auswählen. Für spätere Änderungen am Empfängerkreis benötigen Sie Bearbeitungsrechte für die Ressource.

Um neue Zugangsdaten für eine Integration zu speichern, benötigen Sie `secrets:create`. Sie können das Formular ohne `secrets:view` öffnen. Diese Berechtigung regelt den Zugriff auf die Liste gespeicherter Zugangsdaten. Wenn Sie eine Anwendung verbinden, die im Namen eines Benutzers handeln kann, müssen Sie die ausgewählten Zugangsdaten auch bearbeiten dürfen.

Wer eine Chat-Visualisierung als neue App speichert, braucht `artifacts:create`. Zum Aktualisieren einer gespeicherten App ist `artifacts:edit` für diese App erforderlich.
Wenn ein Agent mit aktivierten Apps eine neue Seite für ein Mitglied veröffentlicht,
prüft der Dienst dessen aktuelle Mitgliedschaft. Eine benutzerdefinierte Rolle
braucht dafür `artifacts:create`. Integrierte Rollen wie Operator können wie bisher
über einen autorisierten Run veröffentlichen. Bestehende Seiten dürfen weiterhin
nur ihre Eigentümer und Personen mit Bearbeitungsrecht ändern.

Wer einen Agenten bearbeiten, Runs einsehen und den unveränderten Skill lesen darf, kann ihn nach dem Rückgängigmachen erneut anbinden, ohne eine Kopie zu erstellen. Ein neuer Skill-Testsatz erfordert `datasets:create` und `datasets:edit`. Der Dienst richtet die Bewertung auch für einen leeren Satz ein.

Der Organisationsspeicher erfordert `context:view` mit mindestens dem Scope `SHARED`. Gruppenfreigaben erfordern zusätzlich eine aktuelle Mitgliedschaft in der jeweiligen Gruppe. Das gilt auch beim Abruf durch Agenten und für Benachrichtigungen im Posteingang. Der persönliche Speicher bleibt separat verfügbar.

API-Schlüssel und OAuth-Grants, die vor der Trennung ausgestellt
wurden, haben zu jedem `edit` die passende create-Berechtigung erhalten
(`0494_create_permissions.py`).

Der ausdrückliche Scope `mcp:personal:use` erlaubt externen API- oder OAuth-Runs, persönliche MCP-Verbindungen des Zugangsausstellers zu verwenden. Wählen Sie ihn unter **Benutzerdefiniert** (Custom) und bestätigen Sie die Delegation; keine Voreinstellung, auch **Full access** nicht, enthält ihn. Bestehende Zugänge behalten ausschließlich Organisationszugriff. Er gewährt weder persönlichen Speicher noch Gesprächssuche oder Zustimmung zu Routinen. Fortsetzungen nach einer Genehmigung behalten den ursprünglichen Eigentümer und Zugang bei; vor persönlichen Tool-Aufrufen werden verbundene Konten, aktuelle Schlüssel-Scopes sowie der Zugriff auf den Hauptagent und automatisch ausgewählte Subagents erneut geprüft.

Für das Genehmigen persönlicher Routinen und Watches ist der ausdrückliche Scope `personal:consent` nötig, ausgewählt unter **Benutzerdefiniert** beim Ausstellen eines Schlüssels oder Autorisieren eines MCP-Clients. Er ist in keiner Voreinstellung enthalten, auch nicht in **Full access**. Die Bestätigung erlaubt dem Zugang, dauerhafte Routinen und Watches mit Ihren persönlichen Verbindungen und Daten zu genehmigen; die üblichen Scopes `agents:run` und `runs:view` erlauben das nicht. Bestehende Schlüssel und MCP-Autorisierungen erhalten diese persönliche Zustimmung nicht automatisch.

`approvals:decide` beantwortet die Freigabe-Warteschlange der Organisation. Die
Ausnahme ist ein Plattform-Aufruf, der jedes Mal fragt - der Architect nimmt eine
Verbesserung an oder veröffentlicht einen Agent: Er läuft mit den Plattform-Rechten
der Person, für die sein Run handelt, also gibt ihn nur diese Person frei,
angemeldet als sie selbst, und sie braucht dafür keine Berechtigung. Alle anderen
mit `approvals:decide` können ihn ablehnen, und ein API-Schlüssel oder eine Sitzung
per Impersonierung kann ihn nicht freigeben. Die Warteschlange zeigt bei so einem
Aufruf, wer ihn freigeben kann.

Ohne `approvals:decide` listet die Warteschlange nur die eigenen solchen Aufrufe der Person, die auch ihr Posteingang zeigt, sodass der Aufruf einer
Routine sie erreicht, obwohl er in keiner Unterhaltung gestellt wurde.

`promotions:override` promotet eine Version auf eine
[Umgebung, die ihre Eval-Suites bewachen](environments.md#guarding-a-promotion-with-evals),
obwohl sie auf ihr nicht bestanden haben, und ändert, welche Suites eine
bewachen. Owner und Admins haben es; überhaupt zu promoten bleibt
`agents:publish` auf dem Agent.

`rooms:create` eröffnet einen [Raum](console.md#rooms), ein Gespräch, das Personen
über ihre Mitgliedschaft teilen. Jede integrierte Rolle außer `viewer` hat sie. Auch eine eigene Rolle kann diese Berechtigung erhalten. Wer einen Raum
liest, entscheidet die Mitgliedschaft, nicht die Rolle: Ein Owner oder Admin, der
nicht in einem privaten Raum ist, sieht ihn nicht, und ein offener Raum wird
gefunden und betreten, nie von außen gelesen.

`api_keys:create` erlaubt einem Mitglied,
[API-Schlüssel](api.md#organization-api-keys) für sich auszustellen, und jeder
sieht und widerruft die eigenen. `api_keys:view` listet die aller und
`api_keys:revoke` widerruft die aller - zwei Berechtigungen, damit eine Rolle jeden
Schlüssel prüfen kann, ohne jemandes Integration abschalten zu können. Ein
Schlüssel hält eine Teilmenge dieser Berechtigungen, nie mehr, als sein Aussteller
jetzt hat.

!!! example "Warum `ml:invoke` nicht `agents:run` ist"

    Die [ML-Dienste](ml-services.md) ruft eine andere Komponente mit einem
    Schlüssel auf, ohne Unterhaltung und ohne Agent. Sie in `agents:run` zu
    falten, gäbe jeder solchen Integration auch die Möglichkeit, das
    Modellbudget der Organisation auszugeben - nur weil beides "die Plattform um
    Arbeit bitten" heißt.

    Jede Rolle außer `viewer` hält es, denn die Struktur eines Dokuments zu
    lesen ist keine privilegierte Handlung; Geld für ein Modell auszugeben schon.

!!! example "Warum `connections:view` und `connections:manage` zwei sind"

    Einen Sandbox-Host zu beobachten — seine Sitzungsliste, sein
    Aktivitätsprotokoll, die Speicher- und CPU-Obergrenzen, die sein Dienst
    durchsetzt — ist das, was "warum hat dieser Agent gerade ein 429 bekommen"
    beantwortet, eine Frage, für die ein Betreiber geweckt wird.

    Einen Host zu registrieren, ihn auf eine Adresse zu richten und das
    Vault-Secret anzuhängen, das dort Container starten kann, ist eine andere
    Befugnis.

    In eine zusammengefaltet, käme ein Betreiber nur an das Lesen heran, indem
    ihm auch Anlegen, Ändern und Löschen gewährt würde. Nichts hier impliziert
    eine Berechtigung aus einer anderen, also hält eine Rolle, die Connections
    verwaltet, beide.

    Model-Profile gehören nicht dazu. Ein Profil anzulegen, zu ändern und zu
    löschen ist `models:manage`, das Owner, Admin und Builder haben. Eine Bearbeitung
    stellt jeden Agent auf dem Profil um, auch Agents, die der Bearbeitende nicht
    bearbeiten darf, und ein Profil ohne Schlüssel lässt sich auf jeden Host
    richten. Einem Profil einen Schlüssel zu geben oder den Endpunkt eines Profils
    mit Schlüssel zu verschieben, braucht zusätzlich `secrets:view` auf diesem
    Schlüssel ([Modelle](models.md#changing-a-profiles-key-or-endpoint)).

    `connections:manage` listet auch die Sync-Integrationen der Organisation
    auf: die Quellen jeder Base, mit ihrer Konfiguration, dem Vault-Secret, das
    jede nutzt, und ihrem letzten Fehler, sowie die nicht zugeordneten Quellen.
    `/org/integrations` und `GET /rag/sync/sources` liefern diese Liste, und das
    Angebot des Knowledge-Base-Assistenten, eine davon wiederzuverwenden
    (`GET /kb/{kb_id}/sync-sources/org-integrations`), liefert sie ohne die Base,
    auf der es geöffnet ist. Eine Base zu lesen oder einen Grant auf sie zu halten,
    öffnet diese Liste nicht. Ohne die
    Berechtigung listet `GET /rag/sync/sources` nur die Quellen, die eine Base
    speisen, die der Aufrufer liest, und der Assistent lässt das Angebot weg.

**Ressourcen**-Berechtigungen tragen einen `Scope`, denn sie beantworten die
zweite Frage, die eine Rolle nicht kann: nicht "darf diese Rolle Agents
anfassen?", sondern _welche_ Agents.

`mcp:manage` ist eine davon: Ein MCP-Server der Organisation lässt sich auf
Gruppen oder Personen einschränken, wie ein Skill
([Abteilungen](departments.md#a-departments-mcp-servers)). Eine Rolle, die sie auf
`SHARED` hält, sieht die Server der Organisation, ihre eigenen und die mit ihr
geteilten; `ALL` sieht jeden.

Mit `OWN` verwaltet ein Mitglied selbst erstellte Verbindungen und solche,
für die es eine ausdrückliche Freigabe hat. Dieser Scope gilt für die Liste,
die Einstellungen und den Export der Verbindungen. Ein Workflow oder Trigger
kann weiterhin einen organisationsweit verfügbaren Server einbinden. Daraus
entsteht kein Recht, den Server neu zu konfigurieren.

Mit `connections:view` sehen Mitglieder die Konten der Organisation im Vault. Um ein Konto erneut zu verbinden oder zu trennen, benötigen sie `mcp:manage` für dieses Konto. Das gilt auch, wenn eine neue Einwilligung die Verbindung für dieselbe Adresse ersetzen würde.

Bei der erneuten Autorisierung eines Organisationsservers prüft der Dienst den Zugriff auf die über Namen oder Katalogeintrag ermittelte Verbindung. Bei neuen OAuth-Vorgängen der Organisation prüft der Callback vor Abschluss erneut die aktuellen Rechte der Person, die den Vorgang gestartet hat.

Wer eine Vorlage für persönliche Server erstellt, ändert oder zurückzieht, ändert die Galerie der gesamten Organisation. Dazu ist `mcp:manage` mit mindestens dem Scope `SHARED` erforderlich. Eine Freigabe für eine einzelne Verbindung gilt nicht für deren Vorlage.

Derselbe Umfang ist erforderlich, um ein Organisationsportal zu verbinden oder zu ersetzen, das Abrufintervall zu ändern, ein freigegebenes Outlook-Postfach oder eine SharePoint-Website auszuwählen oder E-Mails in einem Workflow zu bearbeiten. Routinen und Workflows prüfen den Zugriff vor der Ausführung erneut. Das eigene Postfach und OneDrive des verbundenen Kontos bleiben ohne diese Berechtigung lesbar.

### Scope { #scope }

Geordnet als `NONE < OWN < SHARED < TEAM < ALL`.

| Scope | Erreicht |
| --- | --- |
| `NONE` | nichts |
| `OWN` | Zeilen, die dieser Person gehören |
| `SHARED` | ihre eigenen, plus alles organisationsweit Sichtbare |
| `TEAM` | ihre eigenen, plus team- und organisationsweit Sichtbares |
| `ALL` | jede Zeile in der Organisation |

!!! info "Warum die Vergleichsoperatoren überladen sind"

    `Scope` erbt von `str`, sodass Python die Werte ohne sie alphabetisch
    vergleichen würde - `all < none < own`, das Gegenteil dessen, was sie
    bedeuten. Gemischte Vergleiche werfen `TypeError`, statt eine still falsche
    Antwort zu geben, denn eine falsche Antwort in einer Autorisierungsprüfung
    ist schlimmer als eine laute.

`TEAM` wird heute von keiner eingebauten Rolle genutzt; es existiert für
benutzerdefinierte Rollen.

### Die eingebauten Rollen { #the-built-in-roles }

| Rolle | Gedanke | Agents | Secrets | Global |
| --- | --- | --- | --- | --- |
| `owner` | besitzt die Organisation | alles `ALL` | `ALL` | alles, einschließlich `org:delete` |
| `admin` | führt sie im Tagesgeschäft | alles `ALL` | `ALL` | alles **außer** `org:delete` |
| `builder` | baut, und lernt von der ganzen Organisation | `view`/`run` `ALL`, `edit`/`publish` `SHARED` | `view` `SHARED`, `edit` `OWN` | `mcp:manage` `SHARED`, `connections:view`+`connections:manage`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `operator` | hält das laufende System gesund | `view`/`run` `ALL`, kein edit | `view` `SHARED` | `approvals:decide`, `connections:view`, `runs:view`, `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `member` | der alltägliche Nutzer | `view`/`run` `SHARED`, `edit` `OWN` | `view` `SHARED`, `edit` `OWN` | `ml:invoke`, `api_keys:create`, `members:view`, `rooms:create` |
| `viewer` | liest | `view` `SHARED` | keines | `members:view` |

Der Unterschied zwischen `builder` und `admin` ist der interessante: Ein Builder
sieht die ganze Organisation, um von ihr zu lernen, bearbeitet aber nur, was ihm
gehört oder mit ihm geteilt wurde - ein Builder kann also den Agent eines anderen
nicht umschreiben.

Die sechs eingebauten Rollen sind nicht durch Nutzer bearbeitbar, und nichts
befüllt sie. Eine eingebaute Rolle ist ein String auf der Mitgliedschaftszeile,
und was er bedeutet, ist `ROLE_PERMS` im Code - eine Rolle zu ändern ist also eine
Änderung dort statt einer Migration, was der Sinn daran ist, Rollen aus
Berechtigungen zusammenzusetzen. Eine Organisation fügt eigene als
[benutzerdefinierte Rollen](#custom-roles) hinzu.

Was einen erfundenen Rollennamen draußen hält, ist ein Validator auf den Member-
und Invitation-Schemas, und käme je einer durch, löst eine unbekannte Rolle zu
keinen Berechtigungen auf statt zu denen von jemand anderem.

### Wer welche Rolle vergeben darf { #who-may-hand-out-which-role }

`roles:manage` zu halten besagt, dass ein Mitglied Rollen ändern darf; es besagt
nicht, _welche_. `assignable_roles` beantwortet das aus dem Katalog: Eine Rolle
darf eine vergeben, deren Befugnis sie strikt übertrifft - jede Berechtigung, die
die angebotene Rolle hält, mindestens ebenso weit beim Vergebenden, plus etwas,
das der Vergebende hält und sie nicht. Zwei Folgen, und beide sind gewollt:

- **Niemand vergibt `owner`**, denn keine Rolle übertrifft sie. Eigentum wandert
  über `POST /orgs/{id}/transfer-ownership`, das den abtretenden Owner im selben
  Atemzug herabstuft; ein Rollenwechsel, der nur befördert, ließe zwei Owner
  zurück und einen Audit-Eintrag, der `member.role_changed` liest (#672). Die
  Übertragung erfordert eine [kürzliche Anmeldung](api.md#confirming-its-you),
  wie das Löschen der Organisation und das Einladen von Personen, und wird als
  `organization.ownership_transferred` auditiert.
- **Niemand vergibt seine eigene Stufe.** Ein Admin darf einen Builder oder einen
  Viewer machen, nie einen zweiten Admin - einen Gleichrangigen auf die eigene
  Stufe zu heben ist eine Eigentumsentscheidung.

Abgeleitet aus dem Katalog statt aus einem Rollennamen, sodass eine
benutzerdefinierte Rolle durch das begrenzt ist, was sie tatsächlich hält. Die Obergrenze, die das ersetzt hat, verglich gegen das Literal `"admin"`
und konnte eine solche überhaupt nicht sehen - auf den Einladungspfaden ebenso
wie auf `change_role`, was #696 geschlossen hat.

!!! warning "Die Organisation einer Seite ist die in ihrer URL"

    `X-Organization-Id` reist auf jeder Anfrage mit, aus der *aktiven* Auswahl,
    sodass eine Seite, die auf der Organisation in ihrem Pfad handelt, während
    sie Berechtigungen für die aktive liest, über Acmes Mitglieder anhand der
    Rolle des Aufrufers in Globex entscheidet.

Die Organisationsliste öffnet `/orgs/{id}/members` ohne zu wechseln, sodass diese
Seite früher zwei Vorstellungen von "welcher Mandant" hielt.

Heute sind es eine. Der `ActiveOrgGuard` des Dashboards übernimmt die
Organisation, die ein Pfad benennt, bevor die Seite irgendetwas fragt, sodass
das, was ein Aufrufer dort darf, das ist, was er _dort_ darf (#1032).

**Eine Einladung ist ein Link, und der Absender bekommt immer eine Kopie davon.**

Der Einladungsdialog zeigt den Link einmal, nach dem Senden, mit einer
Kopierschaltfläche — und sagt, ob die E-Mail, die ihn trägt, tatsächlich hinaus
ist. Das sind zwei Tatsachen statt einer: Ein Deployment ohne konfiguriertes
`SMTP_*` mailt niemandem, was jedes Deployment an seinem ersten Tag ist, und der
Dialog sagte trotzdem "invitation sent".

Der Link wird einmal gezeigt, weil er ein Inhaber-Credential ist: Nichts cacht
ihn, keine Auflistung trägt ihn, und keine spätere Anfrage gibt ihn zurück. Den
Dialog zu schließen ist daher der Moment, in dem er weg ist — die Einladung
bleibt ausstehend und kann widerrufen werden, aber ein frischer Link bedeutet
eine frische Einladung.

**Die Konsole rechnet dieselbe Beziehung aus, statt sie gesagt zu bekommen.**

Jede Rollenauswahl — die beiden Einladungsdialoge und die Mitgliederdetails —
bietet das an, was `assignableRoles` in
`frontend/src/lib/assignable-roles.ts` antwortet, über den Rollenkatalog, den
`GET /roles/catalog` ohnehin samt den Berechtigungen jeder Rolle zurückgibt.

Es ist Arithmetik auf dem Client, aus demselben Grund wie auf dem Server: Eine
Auswahl, die eine _Liste_ hielt, bot jede Rolle außer `owner` an, wer auch immer
fragte, sodass einem Admin Admin angeboten und er nach dem Tippen der
E-Mail-Adresse abgelehnt wurde (#1028).

Die Mitgliederdetails bieten eine Rollenänderung an, wenn der Server die Änderung für dieses Mitglied erlaubt und eine zuweisbare Rolle im Katalog steht. Wer eine durch Verzeichnis oder Discord vergebene Rolle ändert, bestätigt den Wechsel zur manuellen Verwaltung.

Öffne unter **Mitglieder** die Details eines anderen Mitglieds und wähle
**Kontoaktionen** → **Eigentum übertragen**. Prüfe vor dem Bestätigen den Namen
und die E-Mail-Adresse. Du wirst Admin. Nur der neue Owner kann dir das Eigentum zurückgeben.

Nur der Owner selbst kann eine nicht persönliche Organisation übertragen.
`POST /orgs/{id}/transfer-ownership` erfordert eine kürzlich erfolgte Anmeldung.
Ist das Zielkonto deaktiviert oder hat es das Organisationslimit der Installation
erreicht, siehst du den Grund. Beide Rollen bleiben unverändert.

### Benutzerdefinierte Rollen { #custom-roles }

Eine Organisation kann auf der Seite **Rollen** eigene Rollen definieren: einen
Namen, eine Beschreibung und beliebige der obigen Berechtigungen in beliebigem
Umfang. Eine Mitgliedschaft mit einer solchen Rolle trägt die Rolle `custom` und
die ID der Rolle, und was die Rolle bedeutet, wird bei jeder Anfrage mit der
Mitgliedschaft gelesen.

Der Editor sendet nur geänderte Felder und die beim Öffnen gelesene Version. Hat ein anderer Administrator die Rolle geändert, antwortet der Server mit HTTP 409 und der Entwurf bleibt geöffnet. Prüfen Sie die aktuelle Rolle, bevor Sie die Änderungen erneut anwenden. API-Clients können `version` aus dem Katalog im Feld `expected_version` der PATCH-Anfrage senden. Geöffnete Konsolen aktualisieren die Berechtigungen und die Anzahl der Personen nach Änderungen an Rollen oder Mitgliedschaften.

In der Matrix und im Editor kannst du nach Namen oder Berechtigungs-ID suchen.
Wähle im Editor **Nur erteilte**, um die Berechtigungen der Rolle und ihren
jeweiligen Geltungsbereich zu sehen.

- **Nur Owner und Admin definieren und vergeben sie.** Eine benutzerdefinierte
  Rolle anzulegen, zu ändern, zu löschen und zu vergeben braucht `roles:manage`,
  und eine benutzerdefinierte Rolle kann nie `roles:manage`, `members:manage` oder
  `org:delete` halten, sodass die Verwaltung von Rollen und Personen bei Owner und
  Admin bleibt.
- **Nie mehr als die Person, die sie definiert.** Die Rolle muss vor und nach einer
  Änderung eine sein, die der Bearbeitende
  [strikt übertrifft](#who-may-hand-out-which-role). Ein Admin definiert Rollen
  unter Admin; niemand definiert die eigene Stufe.
- **Persönlich.** Rollen werden von einer angemeldeten Person in eigenem Namen
  definiert und benutzerdefinierte Rollen von ihr vergeben - nicht über einen
  API-Schlüssel, einen MCP-Client oder unter Impersonation.
- **Eine Änderung erreicht alle, die sie halten.** Eine Rolle zu bearbeiten ändert
  den Zugriff jedes Halters ab seiner nächsten Anfrage, auch den seiner
  API-Schlüssel, innerhalb der Berechtigungen, die jeder Schlüssel auflistet. Vor
  dem Speichern zeigt die Konsole, wie viele Personen die Rolle halten und was sie
  gewinnen oder verlieren. Jede Änderung wird mit den Berechtigungen der Rolle
  vorher und nachher protokolliert.
- **Nur unbenutzt gelöscht.** Eine Rolle, die jemand hält, die eine offene
  Einladung anbietet, die eine Verzeichnis- oder Discord-Zuordnung vergibt oder
  die neue Konten erhalten, lässt sich nicht löschen; die Datenbank verweigert es
  ebenfalls.

Die Befugnis, Rollen zu verwalten, wird aus der eigenen Mitgliedschaft der
anfragenden Person gelesen. Der deploymentweite Bypass eines
Anwendungsadministrators erreicht die Rollenverwaltung in einer Organisation nicht,
in der seine Rolle es nicht tut.

Kunden können keine Berechtigungen erfinden; eine benutzerdefinierte Rolle
kombiniert nur den Katalog neu.

## Schicht 3: Sichtbarkeit und Grants { #layer-3-visibility-and-grants }

Jede teilbare Ressource trägt eine `owner_user_id` und eine `visibility`
(`private` | `team` | `org`). Darüber hinaus hält `resource_grants` eine Zeile je
Teilung: eine Ressource, eine Person oder eine [Gruppe](directory.md#groups), eine
Stufe.

**Ein neuer Agent ist `org`, sofern seine Autorin nichts anderes sagt** — und der
Dialog, der ihn anlegt, fragt danach. Ein Agent ist etwas, das ein Unternehmen
baut, also soll das Unternehmen ihn finden; `private` ist die Ausnahme, für den
einen, an dem noch jemand herumdenkt. Früher war es die Regel, weshalb jeder
Agent unsichtbar entstand und danach von Hand geteilt wurde — und die zweite
Person, die ihn suchte, bekam zu hören, es gebe ihn nicht. Ein Entwurf kann
ohnehin nicht laufen und keine Exposure erreicht ihn, also entscheidet das, wer
ihn sieht, nicht was er tut.

Die folgenden geordneten Stufen gelten für Ressourcen außer Agents; siehe [Agent-Profile und Konfiguration](#agent-profiles-and-configuration).

| Stufe | Erlaubt |
| --- | --- |
| `read` | die Konfiguration zu sehen |
| `use` | sie außerdem auszuführen oder anzuhängen |
| `edit` | sie außerdem zu ändern |
| `edit_data` | außerdem zu ändern, welche Daten die Seite zeigt - [nur bei Seiten](#a-page-that-reads-data) |

In der Konsole ist das ein Dialog, so wie man ein Dokument teilt: Der Button
**Freigeben** (Share) eines Agents, eines Skills, einer Wissensdatenbank oder einer
Kontextdatei - jederzeit nach dem Anlegen, nicht nur dabei - fügt eine Person
oder Gruppe auf einer Stufe hinzu, listet
auf, wer Zugriff hat, den Besitzer zuerst, und setzt den **Allgemeinen Zugriff** -
_Nur Personen mit Zugriff_ ist `private`, _Alle in der Organisation_ ist `org`.

Ein Grant an eine Gruppe erreicht, wer in dem Moment in der Gruppe ist, in dem der
Zugriff geprüft wird: Der Gruppe beizutreten heißt also, den Zugriff zu gewinnen,
und sie zu verlassen, ihn zu verlieren. Für Ressourcen außer Agents gilt: Eine Person, die mehrere Grants auf einer
Zeile hält - ihren eigenen und die ihrer Gruppen -, bekommt den höchsten davon.
Die Datenbank hält einen Grant an genau ein Subjekt, eine Person oder eine
Gruppe, und eine Gruppe aus einer anderen Organisation erreicht hier niemanden,
selbst wenn eine Zeile eine benennen würde.

Die Tabelle ist bewusst generisch - `resource_type` + `resource_id`, ohne
Fremdschlüssel auf das Ziel -, weil Agents, Collections, Skills, Context-Dateien,
[Tabellen](virtual-tables.md), Workflows und gespeicherte Schlüssel alle denselben Regeln folgen. Der Preis dafür ist,
dass die Datenbank einen Grant nicht per Cascade löschen kann, wenn sein Ziel
verschwindet, sodass Services Grants zusammen mit der Ressource löschen.

### Den Eigentümer ändern { #changing-the-owner }

Einen Agent, einen Workflow, eine Wissensdatenbank der Organisation, einen Skill
oder ein Dataset übergibt man mit **Übertragen** in der Zeile des Eigentümers im
Freigabedialog an ein anderes Mitglied. Eine Routine und eine Eval-Suite werden
aus ihrer eigenen Zeile übergeben. Die Änderung gilt sofort; niemand muss sie
annehmen.

| | |
| --- | --- |
| Wer darf | der Eigentümer oder wer die Bearbeitungsberechtigung der Art im Umfang `ALL` hat (ein Owner oder Admin). Nie über einen Grant und nie beim Impersonieren |
| Wer kann es erhalten | ein aktives Mitglied derselben Organisation, dessen Rolle diese Art bearbeiten darf. Eine Routine braucht außerdem jemanden, der ihren Agent ausführen darf; eine Eval-Suite jemanden, der den Agent bearbeiten und ausführen, ihr Dataset ausführen und Läufe sehen darf |
| Was der bisherige Eigentümer behält | einen `edit`-Grant, außer wer die Änderung vornahm, hat ihn abgewählt. Routinen und Eval-Suites haben keine Grants: Der bisherige Eigentümer behält nur den Zugriff auf den Agent, den er schon hat |
| Was nie mitgeht | Zugangsdaten. Verbindungen, die das Element nutzt, bleiben bei dem, der sie gespeichert hat |

Eine Routine, die als ihr Ersteller handelte (**Als ich ausführen**), tut das nicht
mehr, verliert den Computer und Chat des Erstellers und wird pausiert, bis der neue
Eigentümer prüft, worauf sie zugreifen darf. Ebenso jede andere Routine: Ihre Prüfung war die Zustimmung des bisherigen Erstellers, und der neue Eigentümer gibt seine eigene. Eine Eval-Suite behält ihren Zeitplan und läuft als
der neue Eigentümer.

Beide Eigentümer werden benachrichtigt, außer wer die Änderung vornahm. Das
Audit-Log hält `resource.owner_changed` fest. Die API ist `PUT /{kind}/{id}/owner`
für die fünf freigebbaren Arten sowie `PUT /agents/{agent_id}/triggers/{id}/owner`
und `PUT /agents/{agent_id}/eval-suites/{id}/owner` in der Konsole. Persönliche
Wissensdatenbanken, Schlüssel, MCP-Server und API-Schlüssel wechseln nie den
Eigentümer, und eine Seite hat ihren eigenen
[Eigentümerwechsel](#a-page-that-reads-data).

## Wie die Schichten zusammenwirken { #how-the-layers-combine }

Eine Formel, in `app/services/access.py`:

```
effective access to one row = max(role scope, grant on that row)
```

„Grant on that row“ ist der beste aus dem eigenen Grant der Person und den Grants
an die Gruppen, in denen sie ist.

!!! danger "Ein Grant erweitert, was eine Rolle erlaubt; er verengt es nie"

    Einen Agent mit einem Viewer zu teilen funktioniert, ohne ihn zu befördern,
    und die organisationsweite Sicht eines Builders wird ihm nicht durch das
    Fehlen eines Grants genommen.

`resolve_access`, der Reihe nach:

```mermaid
flowchart TD
    S{"a subject in the context?"} -->|no| R1([refused])
    S -->|yes| T{"same organization<br/>as the row?"}
    T -->|no| R2([refused])
    T -->|yes| Sc{"does the role's scope<br/>reach this row?"}
    Sc -->|yes| Y([allowed — no query])
    Sc -->|no| G{"a grant on the row,<br/>at or above the level<br/>the permission needs?"}
    G -->|yes| Y2([allowed])
    G -->|no| R3([refused])
```

Die Mandantenzugehörigkeit wird vor allem anderen geprüft, und ein Kontext ohne
Subjekt wird abgelehnt, was seine Rolle auch sagt.

### Arbeit, die nach der Anfrage läuft { #work-that-runs-after-the-request }

Eine Knowledge-Gap-Prüfung wird als angemeldete Sitzung zugelassen und danach
als Job für dasselbe Mitglied ausgeführt. `AuthorizationService` entscheidet
beide Fragen anhand von Fakten, die `PrincipalService` baut (`request_facts` /
`direct_job_facts`). Das App-Admin-Flag des Kontos wird in beiden Fällen
erfasst; nur ein lebendiges Anfrage-Credential kann daraus einen Bypass machen.
Die Anfrage prüft daher die Job-Befugnis vor dem Einreihen, und jeder
Worker-Batch fragt erneut mit der aktuellen Mitgliedschaft.

### Eine Oberfläche, vor der niemand steht { #a-surface-with-nobody-in-front-of-it }

`PrincipalService.for_public_surface` (`app/services/authz/`) beantwortet eine andere Frage: **Welche Rolle
nimmt ein Zug an, wenn die Person nicht benannt werden kann?** Ein Widget auf der
Website von jemandem, eine gehostete Seite hinter einem Link, ein an einen
Slack-Kanal gebundener Agent — der Besucher ist anonym oder ein Chat-Konto ohne
Plattformnutzer dahinter, und ein Run braucht trotzdem ein Subjekt, denn die
Rolle ist das, was auflöst, was der Agent erreichen darf.

Die Antwort ist **wer die Oberfläche veröffentlicht hat**, und der Rückfall ist
der Teil, den man kennen sollte: `viewer`, wenn diese Person kein Mitglied mehr
ist, `viewer`, wenn ihr Konto deaktiviert wurde, und `viewer`, wenn überhaupt
kein Veröffentlichender erfasst wurde. Ein Weggang darf nicht still _erweitern_,
was eine öffentliche Oberfläche erreicht, und ein Widget auf der Seite eines
Kunden überlebt die Person, die es eingefügt hat.

Deaktivierung zählt, weil die Mitgliedschaftszeile sie überlebt. Deaktiviert zu
sein wird auf jedem Pfad abgelehnt, über den sich eine Person anmeldet, sodass
eine allein von der Mitgliedschaft abgelesene Rolle Widget, gehostete Seite und
Channel-Binding eines deaktivierten Owners mit voller Befugnis antworten ließ —
ein Konto, das sich nicht anmelden kann und trotzdem das Budget der Organisation
ausgibt. Es ist ein verbundener Lesezugriff (`member_repo.get_active`) statt
zweier, denn er wird bei jedem Zug einer öffentlichen Oberfläche beantwortet.

Ein WhatsApp-Bot mit eingeschalteter [öffentlicher Leitung](channels.md#whatsapp-public-line)
ist die Ausnahme von „ein Run braucht die Rolle eines Mitglieds“. Ein Fremder läuft
dort **als der Agent**: Der Run hat gar keine Rolle, und was er erreicht, sind die
Berechtigungen, die die veröffentlichte Spezifikation des Agenten trägt, nichts von
dem, was ein Mitglied hat. Der Publisher-Fallback wird weiterhin am Run erfasst, und
der Run ist als „läuft als Agent“ markiert, bleibt also später unterscheidbar.

Wer **gefragt** hat, wird getrennt mitgeführt — `channel_identity_id`, das
Chat-Konto, das gesprochen hat. Die beiden zu verschmelzen würde einen
Channel-Run die Befugnis des Absenders beanspruchen lassen, und genau die hat ein
unverknüpfter Absender nicht.

Eine Funktion statt einer je Oberfläche, seit #640: Sie war zweimal geschrieben,
gegen `agent_embeds.owner_user_id` und `agent_exposures.created_by_user_id`, und
zwei Kopien einer Autorisierungsentscheidung sind eine, die einmal repariert
wird.

### Auflistungen { #listings }

`visible_resource_ids` beantwortet dieselbe Frage für eine Liste und hat eine
Falle, die man kennen sollte: Sie gibt `None` zurück, wenn die Rolle ohnehin
alles erreicht ("kein Filtern nötig"), und eine **leere Liste** für einen Kontext
ohne Subjekt. Das ist das Gegenteil voneinander, sodass sie zu verwechseln eine
Auflistung genau in dem Moment auf die ganze Organisation weiten würde, in dem
sie auf nichts verengt werden sollte.

`accessible_ids` ist das Stapel-Gegenstück zu `resolve_access`: Zu einer Seite
bereits geladener Zeilen gibt es die Teilmenge zurück, auf der der Aufrufer eine
Berechtigung ausüben darf, wendet dieselbe Regel `max(role scope, grant)` je
Zeile an, liest aber jeden Grant in einem Nachschlagen statt einem je Zeile (und
gar keinen, wenn die Rolle alles erreicht).

`accessible_ids` ist das, was die
Capability-Kennzeichen je Zeile einer Auflistung füllt - `AgentRead.can_run`,
die Untergrenze dafür, auf einer Karte "new trigger" anzubieten,
`AgentRead.can_edit`, aus dem die Konsole liest, ob sie die Bearbeitung auf der
Agent-Seite, das Testen eines Drafts und das Stoppen eines Eval-Runs anbietet,
und `AgentRead.can_publish` für das Veröffentlichen - sodass ein Viewer, dem run
auf einem Agent gewährt wurde, die Bedienung dort und sonst nirgends sieht.

Ein Kontext ohne Subjekt und eine leere Eingabe lösen beide vor jeder Abfrage
zur leeren Menge auf.

Listen von Kontexten, Skills und Tresorschlüsseln liefern `can_edit` pro Ressource.
Die Konsole verwendet diesen effektiven Zugriff zum Bearbeiten, Löschen, Teilen
und Rotieren von Schlüsseln. Ein Viewer mit Edit-Grant erhält die Steuerelemente;
ein Builder mit reinem Lesezugriff auf fremde private Ressourcen nicht. Erstellen
folgt weiterhin der Rollenberechtigung. Der Server prüft jeden Schreibzugriff erneut.

Auch ohne `members:view` zeigt der Tresor die zugänglichen Schlüssel an.
Die IDs und E-Mail-Adressen von Eigentümer und Ersteller sowie der Avatar
des Erstellers haben dann den Wert `null`. Das gilt auch für API-Schlüssel
mit eingeschränkten Berechtigungen.

Versionsverlauf, Ausnahmen bei der Freigabe, Evaluationssuiten,
Arbeitsbereiche und Freigabelisten zeigen E-Mail-Adressen von Mitgliedern
nur mit `members:view` an. Ohne diese Berechtigung bleiben die Gründe
für die Freigabe im Verlauf sichtbar. Die Freigabebestätigung nennt die
Konto-IDs der Empfänger. Freigabeanfragen enthalten weder die Namen der
Antragsteller noch die Adressen der Empfänger.

Die Auflistungen für Agents, Skills und die kb nehmen außerdem
`?shared_with_me=true` entgegen: nur Zeilen, die bewusst mit dem Aufrufer geteilt
wurden - organisationsweit sichtbar oder ausdrücklich gewährt - und nie seine
eigenen. Die Verengung gilt unabhängig vom Scope der Rolle, was eine Sorgfalt
verlangt: Eine Rolle, die alles erreicht, schlägt ihre Grants für eine schlichte
Auflistung nie nach, also holt der Filter sie trotzdem - ohne das würde "shared
with me" eines Builders zu "die ganze Organisation minus meins" verkommen. Für
die kb schließt er außerdem persönliche Zeilen aus (die des Aufrufers von
Hause aus) und Zeilen mit App-Scope (die des Deployments - nie _mit_ jemandem
geteilt).

### Workflow-Runs { #workflow-runs }

Ein Run hat keine eigene Sichtbarkeit: Er erbt die seines Workflows. Einen zu
starten verlangt `workflows:run` auf dem Workflow, ein `test`-Run des
unveröffentlichten Entwurfs zusätzlich `workflows:edit`. Einen Run und seine
Ereignisse zu lesen verlangt `workflows:view`, und die ungefilterte Liste zeigt
Runs der Workflows, die der Aufrufer sieht - seine eigenen, die für die
Organisation sichtbaren und die mit ihm geteilten. Ein Run, den der Aufrufer
nicht sieht, antwortet genau wie ein Run, den es nicht gibt.

**Abbrechen ist enger gefasst als Starten.** Wer einen Run gestartet hat, darf
ihn abbrechen, solange er den Workflow noch ausführen darf, und wer den Workflow
bearbeiten darf, darf jeden seiner Runs abbrechen. Ein Member, der einen für die
Organisation sichtbaren Workflow ausführen darf, stoppt seine eigenen Runs,
nicht die eines Kollegen; wer den Run sieht, aber keines der beiden Rechte hat,
wird mit `403` abgewiesen. Einen abgebrochenen Run zu wiederholen braucht dasselbe
Recht, sodass ein von jemandem gestoppter Run nicht von einem Mitglied neu
gestartet wird, das ihn nicht hätte stoppen können.

**Ein Run handelt im Namen der Person, die ihn gestartet hat, und die wird bei
jedem Knoten erneut geprüft.** Ein Knoten kann Tage nach dem Start des Runs
ausgeführt werden, deshalb verlangt jede Ausführung, dass das Konto noch aktiv
ist, noch Mitglied der Organisation ist - auch ein App-Admin, wie bei jeder
Anfrage - und noch `workflows:run` auf dem Workflow hat, bei einem `test`-Run
zusätzlich `workflows:edit`. Hat sich daran etwas geändert, schlägt der Run mit
`PRINCIPAL_REVOKED` fehl, bevor der Handler des Knotens läuft. Ein Run braucht
eine Person, in deren Namen er handelt, also kann ein Kontext ohne Subjekt keinen
starten.

## Eine Seite, die Daten liest { #a-page-that-reads-data }

Eine veröffentlichte [Seite, die an Tabellendaten gebunden ist](artifacts.md#live-data),
ist der eine Ort, an dem eine Person eine Tabelle **mit der Befugnis eines anderen**
liest. Jedem Betrachter werden die Datensätze der Seite über ihre Seitenabfragen
ausgeliefert, gelesen mit dem Zugriff des **Besitzers** der Seite, gleich welche
Rolle oder Grants er selbst auf der Tabelle hat. Die Schichten oben entscheiden
also, wer die Seite öffnen darf, und ein weiterer Satz Regeln entscheidet, wer das
erweitern darf.

**Der Zugriff des Besitzers deckt jedes Laden.** Der Besitzer der Seite muss ein
aktives Mitglied sein und bei jeder Auslieferung `read` auf jeder Tabelle haben,
die die Abfragen erreichen; andernfalls sind die Daten `unavailable`
(`creator_gone`, `creator_lost_access`). Wer veröffentlicht, muss beim
Veröffentlichen ebenfalls jede Tabelle lesen können, damit niemand bindet, was er
nicht lesen darf.

**Die Einwilligung teilt sie.** Das Einverständnis des Besitzers, die Daten einer
Version zu teilen, gilt pro Version, wird als er selbst erteilt (nicht unter
Impersonation, nicht über einen API-Key, nie durch ein Agent-Tool) und mit der
Mitgliedschaft des Besitzers gespeichert. Ein Owner oder Admin - `artifacts:edit`
im Scope `ALL` - darf für den Besitzer bestätigen, entsprechend auditiert. Ein
Grant zum Bearbeiten der Seite genügt nicht. Jeder Editor darf sie zurückziehen,
da das Zurückziehen nur einschränkt; dabei fällt auch jeder `edit_data`-Grant auf
der Seite auf `edit`.

**`edit_data`** ist ein eigener Grant für Apps. Die Freigabe bietet Ansehen,
Kommentieren und Bearbeiten. Bestehende Daten-Grants erlauben bei erneuter
Veröffentlichung weiterhin Änderungen an Abfragen. Die API verlangt die Bestätigung
durch den Besitzer, einen Owner oder einen Admin. Jeder mit Bearbeitungsrecht kann
den Grant herabsetzen. Prüfen Sie `grant_level`. Die Rolle allein gewährt dieses
Recht nicht.

**Der Besitzer wird gewechselt, nie beansprucht.** Der Besitzer oder für jede Seite
ein Owner oder Admin übergibt sie als er selbst an ein aktives Mitglied; ein Grant
zum Bearbeiten erlaubt das nicht. Der Wechsel macht jede Einwilligung ungültig,
senkt `edit_data`-Grants auf `edit` und schaltet die automatische Einwilligung aus.
Eine Seite ohne Besitzer zu übernehmen, indem man sie privat macht, ist derselbe
Vorgang und dieselbe Regel.

**Erweitern ist abgesichert.** Vor den generischen Freigabe-Routen sitzt ein Wächter
für Seiten, die Daten lesen: Eine weitere Sichtbarkeit, ein neuer Grant oder eine
höhere Stufe ist die Entscheidung des Besitzers oder die eines Owners oder Admins
für ihn, sobald die Daten bestätigt sind. Jeder andere mit `edit` bekommt statt
einer Ablehnung eine [Anfrage](artifacts.md#share-requests). Einschränken steht
jedem Editor offen, und eine Seite, die keine Daten liest, behält die generischen
Regeln. Admins handeln direkt, statt eine Anfrage zu stellen. Die drei Berechtigungen,
die eine Seite nutzt, sind `artifacts:view`, `artifacts:edit` und, für Tabellen,
`tables:view`; Owner, Admin, Builder und Operator halten die erste und die letzte
im Scope `ALL`, weshalb sie zur Zielgruppe jeder Seite gehören.

## Wo die Tore sitzen { #where-the-gates-go }

!!! danger "`require(...)` gehört an Collection-Routen, nicht an Routen je Ressource"

    Das Auflisten, Anlegen und Lesen eines Katalogs trägt ein Rollentor. Alles,
    was auf *einem* Agent, Skill oder einer Collection handelt, darf keines
    tragen.

    Ein Rollentor kann die Grants auf einer Zeile nicht sehen, also würde es
    einen Viewer mit einem ausdrücklichen `edit`-Grant ablehnen, bevor
    `resolve_access` dessen Zugriff je erweitert hätte - was "ein Grant
    erweitert, was eine Rolle erlaubt" widerspricht. Routen je Ressource
    übergeben die Entscheidung einem Service, der `resolve_access` aufruft.

    `tests/api/test_platform_routes.py` setzt beide Hälften durch.

Es gibt eine dritte Platzierung, für eine Route, deren **Parameter** die Frage
entscheidet.

`GET /stats/usage` und `GET /ratings/summary` bedienen zwei Fragende hinter einem
Pfad. `scope=org` liest die Zeilen aller und verlangt `runs:view`; `scope=own`
liest nur die eigenen des Aufrufers und verlangt nichts über eine angemeldete
Mitgliedschaft hinaus.

Ein `require(runs:view)` auf Routenebene würde das `scope=own` eines Mitglieds
ablehnen, bevor der Parameter je gelesen wurde. Also trägt die Route kein Tor,
und `StatsService` trifft die Entscheidung — dasselbe Prinzip wie bei Routen je
Ressource, dass die Schicht entscheidet, die die entscheidende Tatsache sehen
kann, wobei die Tatsache hier der Scope-Parameter ist statt eines Grants auf
einer Zeile.

Der Routen-Durchlauf erkennt einen solchen Service genauso, wie er die
grant-bewussten erkennt, und
`tests/api/test_platform_routes.py::TestStatsScopeIsDecidedInTheService` belegt
die Ablehnungen.

!!! warning "`?group_by=user` antwortet mit Namen, E-Mail-Adressen und den Kosten der Runs jeder Person"

    Es ist dieselbe Scope-Regel und keine zusätzliche Berechtigung: `runs:view`
    ist das, was es offenlegt, was bedeutet, dass **builder und operator es
    sehen** ebenso wie owner und admin.

    Das ist eine bewusste Entscheidung und kein Versehen. Die Dashboard-Karte,
    die diese Zeilen trägt, sagt das in ihrem eigenen Text, denn eine
    Berechtigung, die weiter reicht, als ihre Subjekte erwarten, ist nur dann
    vertretbar, wenn sie das herausfinden können. Eine engere Antwort wäre eine
    eigene Berechtigung, keine leisere Route.

### Ein System-Agent ist eine Einstellung der Organisation { #system-agents }

Ein [System-Agent](concepts.md#system-agents) - ein Bewerter, ein
Fallgenerator, ein Lücken-Entwerfer oder -Klassifizierer, der
Verbesserungsassistent - bewertet, entwirft oder schlägt vor für alle, die
nutzen, was er bedient. Ihn zu ändern braucht darum `org:settings` zusätzlich zu
`agents:edit` oder `agents:publish` auf der Zeile: sein Draft, ein YAML-Import,
eine Veröffentlichung, eine Wiederherstellung, Archivieren oder Löschen, seine
Umgebungen. Sonst erreichte ein Builder die mitgelieferten über ihre
organisationsweite Sichtbarkeit. Lesen, Ausführen und Anlegen behalten ihre
üblichen Berechtigungen; ein Bewerter, den ein Builder für ein Dataset anlegt,
wird sofort veröffentlicht, und spätere Änderungen brauchen einen
Administrator.

Die Prüfung steckt in `AgentRegistryService.get`, also hält sie jeder
Schreibweg ein, und `can_edit`/`can_publish` sind für einen Aufrufer ohne sie
falsch.

## Delegation ist keine Privilegiengrenze { #delegation-is-not-a-privilege-boundary }

Ein Agent kann [an einen anderen Agent
delegieren](concepts.md#delegate-vs-inline-specialist), und das
Autorisierungsmodell dafür ist das, dem Collections und MCP-Connections bereits
folgen: **Der Verweis wird einmal geprüft, wenn das Elternteil veröffentlicht
wird, und der Delegate läuft danach für jeden, der das Elternteil ausführen
kann.**

Konkret verlangt das Veröffentlichen eines Agents, der einen Delegate benennt,
dass der Veröffentlichende `AGENTS_RUN` auf der Zeile dieses Delegates hält -
über `resolve_access`, sodass ein ausdrücklicher Grant zählt und ein Viewer, mit
dem ein Agent geteilt wurde, ihn pinnen kann. Zur Laufzeit wird nichts erneut
geprüft: Die Delegation handelt als derselbe Nutzer, in derselben Organisation,
auf den eigenen veröffentlichten Capabilities des Delegates.

Das ist Absicht, und die Alternative ist schlechter. Ein erneutes Prüfen je
Aufrufer würde einen veröffentlichten Agent für eine Kollegin funktionieren
lassen und für eine andere nicht, auf derselben Version, wobei der Unterschied
nirgends sichtbar wäre - und es hieße, dass die Antwort eines Support-Agents
davon abhinge, welche seiner Delegates dem _Fragenden_ gewährt worden waren.
Einen Delegate zu verleihen heißt zu verleihen, was man hält, genau wie das
Binden einer Collection.

!!! note "Eine Ablehnung liest sich als 'Agent not found'"

    Eine fehlende Zeile, die Zeile einer anderen Organisation und eine Zeile, die
    dieser Veröffentlichende nicht ausführen darf, werden identisch gemeldet, und
    zwar mit Absicht. Eine Ablehnung, die sie unterschiede, würde die privaten
    Agents der Organisation eine Vermutung nach der anderen kartieren.

    Die gepinnte *Version* wird darauf geprüft, zu dem benannten Agent zu
    gehören, und nicht bloß zu existieren: Eine Versions-id von einem anderen
    Agent ist ein mandantenübergreifender Lesezugriff in einer gültig aussehenden
    UUID.

Ein Inline-Spezialist bekommt dieselben Prüfungen wie die eigenen Bindings des
Elternteils - Capability-Scopes, Eigentum am Secret, Zugriff auf Collections,
[Zugriff auf Skills](skills.md#access) und sein Model-Profil, falls er eines
benennt - jede mit dem Namen des Spezialisten gemeldet, sodass ein
Builder-Formular auf das richtige Eingabefeld zeigen kann. Ein Spezialist ist der
verlockende Ort, um eine Collection einzuschmuggeln, die niemand geteilt hat,
gerade weil niemand ihn für einen Agent hält.

Der deploymentweite Schalter ist davon getrennt, und er ist ein Capability-Scope
statt einer Berechtigung: `agents:delegate`. Er beantwortet "dürfen Agents in
diesem Deployment überhaupt Agents aufrufen", was keine Prüfung je Zeile kann.
Siehe [Scopes](reference/capabilities.md#scopes).

## Kontexte ohne Subjekt { #contexts-with-no-subject }

`AuthContext.user_id` ist optional, und das ist eine Aussage und keine
Bequemlichkeit. Jeder Run auf dieser Plattform hat ein Subjekt: Budgets, Grants,
das Audit-Protokoll und das Approval-Tor schlüsseln alle auf eines.

- `AuthContext.anonymous()` ist der einzige Konstruktor für einen solchen
  Kontext, sodass "woher kann ein subjektloser Kontext kommen" ein `grep` ist
  statt eines Audits.
- Seine Rolle ist der String `"anonymous"`, bewusst kein Mitglied von
  `OrgRoleName` und kein Schlüssel von `ROLE_PERMS`, sodass er nie
  Berechtigungen aus einer späteren Änderung an einem von beiden aufschnappen
  kann.
- `.permissions` gibt `{}` zurück, wenn es kein Subjekt gibt - geprüft am Subjekt
  statt am Rollenstring, denn ein subjektloser Kontext, der mit `"owner"` gebaut
  wurde, würde sonst jede Zeile in der Organisation erreichen.
- `.subject_id` wirft `AuthorizationError`, statt `None` zurückzugeben: Ein
  authentifizierter Pfad, der so weit gekommen ist, hat eine Person, und die
  Abwesenheit weiterreisen zu lassen schreibt einen Eintrag, der niemanden
  benennt - ununterscheidbar von den beiden Schreibern, die das rechtmäßig tun,
  und bis dahin ist die Anfrage halb geschehen. Ein Aufrufer ganz ohne Sitzung
  liest `.user_id` und sagt das.

Die Oberflächen, die Menschen offenstehen, die dieses Deployment nicht benennen
kann, nutzen diesen Konstruktor nicht. Eine gehostete Seite, ein Widget und ein
Channel führen den Zug jeweils unter dem aus, der ihn _veröffentlicht_ hat - der
Eigentümer des Embeds oder das Binding, das den Agent auf den Bot gesetzt hat -,
mit Rückfall auf `viewer`, wenn diese Person die Organisation verlassen hat oder
ihr Konto deaktiviert wurde, sodass keines von beidem still erweitern kann, was
eine öffentliche Oberfläche erreicht. Das Subjekt ist daher ein echtes, und es
ist nicht die Person, die die Nachricht getippt hat.

Ein Channel-Absender, der ein Mitgliedskonto verknüpft _hat_, läuft als dieses
Mitglied — und derselbe verbundene Lesezugriff entscheidet, ob er noch eines ist.
Deaktivierung lässt sowohl die Mitgliedschaftszeile als auch die Verknüpfung des
Chat-Kontos bestehen, sodass eine allein von der Mitgliedschaft abgelesene Rolle
einen offboardeten Owner weiterhin Züge aus Slack als Owner fahren ließ. Ein
deaktivierter oder ausgeschiedener Absender wird stattdessen als unverknüpft
behandelt: in einer Direktnachricht abgelehnt, in einem Raum unter dem Binding
ausgeführt.

`AuthContext.channel_identity_id` ist, wer es getippt hat, wenn das ein
Chat-Konto statt eines Mitglieds ist. Es trägt keine Befugnis - keine
Berechtigung liest es - und existiert, damit ein Channel-Zug zurechenbar ist: Es
wird auf `agent_runs` gestempelt, und dieses Chat-Konto später zu verknüpfen
rechnet jene Runs einer Person zu, ohne umzuschreiben, als was sie liefen. Siehe
[Channels](channels.md#what-every-channel-shares).

Was ein solcher Run tun darf, kommt von der **Exposure**, die ihn eingelassen
hat, angelegt von jemandem, der sehr wohl eine Rolle hatte.

Ein Run, der als sein Agent läuft, ist der einzige Fall, in dem keine Mitgliedsrolle
gelesen wird:

- Er besitzt nur veröffentlichte Agentenberechtigungen und ausdrücklich gebundene Organisationsverbindungen. Persönliche Konten und der Plattform-MCP-Server einschließlich Tabellenoperationen sind nicht verfügbar. Wer eine Genehmigung entscheidet, muss weiterhin aktives Mitglied sein.
- Das Binden eines Agenten an einen Bot mit öffentlicher Leitung braucht
  `channels:manage` oder eine Anfrage, die ein Berechtigter genehmigt. Ein Builder,
  der eine breitere Version eines bereits an eine öffentliche Leitung gebundenen
  Agenten veröffentlicht, braucht kein `channels:manage`; die Veröffentlichung wird
  trotzdem abgelehnt, wenn sie die Leitung ohne Ausgabenlimit ließe.

## Was das Frontend liest { #what-the-frontend-reads }

| Endpunkt | Antwortet |
| --- | --- |
| `GET /me/permissions` | die Rolle des Aufrufers, `is_app_admin`, jede Berechtigung samt ihrem Scope und, für die Zugangsdaten eines Agent-Laufs, `run_agent_id` |
| `GET /roles/catalog` | den ganzen Katalog und was jede Rolle bündelt |

Beide sind **eine Bequemlichkeit für die Oberfläche und nichts weiter**. Der
Server prüft jede Berechtigung auf dem Endpunkt erneut, der die Handlung
ausführt, sodass ein Client, der diese APIs ignoriert, nichts gewinnt.

## Zusammenfassung { #recap }

- **Drei Schichten, voneinander unabhängig.** Ein Flag für den
  Deployment-Superadmin, eine Organisationsrolle und ein Grant auf einer Zeile.
  Keine impliziert eine andere.
- Eine eingebaute Rolle ist ein **String auf einer Mitgliedschaftszeile**, und was
  er bedeutet, ist `ROLE_PERMS` im Code. Eine **benutzerdefinierte Rolle** ist eine
  Zeile, die die Organisation definiert, und wird bei jeder Anfrage mit der
  Mitgliedschaft gelesen.
- Der effektive Zugriff auf eine Zeile ist `max(role scope, grant)`. **Ein Grant
  erweitert; er verengt nie.**
- `require(...)` gehört an **Collection**-Routen. Alles, was auf einer Zeile
  handelt, übergibt die Entscheidung einem Service, der `resolve_access` aufruft.
- Eine Seite, die Tabellendaten liest, wird mit dem Zugriff ihres **Besitzers**
  gelesen und nur mit dessen Einwilligung geteilt; sie zu erweitern ist Sache des
  Besitzers, und jeder andere stellt eine Anfrage.
- Eine Oberfläche, vor der niemand steht, läuft als **wer sie veröffentlicht
  hat**, mit Rückfall auf `viewer`, wenn diese Person gegangen ist oder
  deaktiviert wurde.

## Referenz { #reference }

[Berechtigungskatalog (`Perm`, `Scope`, `AuthContext`)](reference/permissions.md)

Installationsadministration über MCP erfordert das aktuelle Anwendungsadministrator-Flag und den separat genehmigten OAuth-Bereich `deployment:admin`. Dieser ist weder `Perm` noch Rollenberechtigung oder Vorgabe. Organisationsadministration kann ihn nicht verleihen. Nur ausdrücklich autorisierte externe Clients erhalten ihn; interne Agenten, Routinen und normale API-Schlüssel erben ihn nicht. Bestehende Verbindungen benötigen eine erneute Autorisierung. Siehe [MCP-Administration](mcp.de.md#administration-through-mcp).

## Agent-Profile und Konfiguration { #agent-profiles-and-configuration }

`agents:view` erlaubt die Suche nach einem Agent und seinen öffentlichen Chat-Metadaten. Anweisungen, Spec-Entwürfe, Tool-Bindungen, Exporte und Versionsverlauf sind nicht enthalten. `GET /agents/{id}/card` liefert Namen, Beschreibung, Avatar, veröffentlichte Einstiegsnachrichten und aufruferspezifische Zugriffsflags. Die Konsole lädt den Builder erst nach erlaubtem Konfigurationszugriff; andere Leser sehen das öffentliche Profil und bei entsprechender Berechtigung die Aktion zum Öffnen des Chats.

Die Listen der Kanäle und Widgets (`GET /agents/{id}/exposures` und `GET /agents/{id}/embeds`) zeigen Personen mit reinem Lesezugriff auf das öffentliche Profil nur die Kanalplattform oder den Widget-Typ und den Aktivitätsstatus der jeweiligen Veröffentlichung. Bot-Identitäten, Prompts, Werkzeuge, Beobachtungseinstellungen, Widget-Schlüssel und Kontext erfordern Zugriff auf die Konfiguration. Nur mit diesem Zugriff lassen sich die Veröffentlichungen archivierter Agenten auflisten.

`agents:configuration` liest gespeicherte Konfiguration. Owner, Admins und Builder haben `ALL`; andere eingebaute Rollen haben `OWN`. Der nur für Agents verfügbare Grant `use_only` erlaubt Suche und Chat ohne Konfiguration. Bestehende Grants `read` lesen Konfiguration, `use` erlaubt zusätzlich Chat und `edit` auch Änderungen. Direkte und Gruppen-Grants werden kombiniert: `read` mit `use_only` behält beide Aktionen. Neue Agent-Freigaben verwenden standardmäßig Can use (`use_only`); Can view configuration verwendet `use`. Bestehende reine Lesefreigaben behalten eine eigene Bezeichnung.

Die Services prüfen Konfigurationszugriff auch bei Exporten, Versionen, Wissensreichweite, Bindungsinspektion und Freigabedetails erneut. Archivierte Agents fehlen in öffentlichen Profilen, Suchergebnissen und Filtern, sofern der Aufrufer ihre Konfiguration nicht lesen darf. Die Erwähnungsauswahl zeigt einem reinen Chat-Nutzer nur unabhängig zugängliche öffentliche Agent-Identitäten und Unterhaltungen. Die Auflistung behält öffentliche Funktionskennungen für Browser- und Desktop-Vorschau, Zustimmung zur lokalen Arbeit und Chat-Steuerelemente bei, ohne Bindungsparameter offenzulegen.

Bestehende Grants behalten ihre Bedeutung. Ändere `use` in `use_only`, wenn der Empfänger nur chatten soll. API-Schlüssel erhalten `agents:configuration` nicht automatisch; Konfigurationsclients benötigen diesen Scope innerhalb der aktuellen Befugnisse des Ausstellers, Suchclients verwenden den Karten-Endpunkt. Migration `0393_agent_use_only_grants.py` ergänzt die Stufe ohne bestehende Zeilen umzuschreiben. Ein Downgrade wird verweigert, solange `use_only`-Grants bestehen: Ein Operator muss sie ausdrücklich ersetzen oder widerrufen, da ältere Stufen reine Chat-Berechtigung nicht erhalten können.

Ausführungsmanifeste behalten Anfragezeiten, Verbrauch und die Namen aufgerufener Tools bei. Leser ohne Konfigurationszugriff erhalten keine Prompts, Tool-Schemata oder rohen Modellkontext.
