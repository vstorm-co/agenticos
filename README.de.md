<!-- source_sha: 28cd94b02918 -->

<div align="center">

<img src="docs/assets/readme-banner.webp" alt="AgenticOS | AI agents for your whole company. Das A-förmige Maskottchen dreht sich zwischen vier Agenten auf sich kreuzenden Umlaufbahnen." width="100%">

<p>
  <b>Open-Source-Plattform für KI-Agenten im ganzen Unternehmen.</b><br>
  Betreibe KI-Agenten auf deinen eigenen Servern. Verbinde Werkzeuge und Dateien, automatisiere Abläufe und entscheide, welche Aktionen eine Freigabe brauchen.<br>
  <sub>Apache-2.0 &middot; gebaut auf Pydantic AI</sub>
</p>

<p>
  🏆 <b>Entwickelt von Vstorm — ausgezeichnet mit dem Open Agentic AI Innovation Award 2026.</b><br>Die Agentic AI Foundation würdigt Vstorms Einsatz von AGENTS.md und die MCP-Integration im eigenen Open-Source-Framework.<br><a href="https://aaif.io/blog/winners-of-the-first-aaif-annual-technical-excellence-awards">Mitteilung der AAIF</a> &middot; <a href="https://vstorm.co/agentic-ai/open-agentic-ai-standards-aaif-award/">Die Arbeit hinter der Auszeichnung</a>
</p>

<p>
  <a href="#-agenticos-in-aktion">Ansehen</a> &middot;
  <a href="#-highlights">Highlights</a> &middot;
  <a href="#-was-ist-agenticos">Was ist das?</a> &middot;
  <a href="#-schnellstart">Schnellstart</a> &middot;
  <a href="#auf-deinem-server-auf-jedem-gerät">Server · Desktop · Mobile</a> &middot;
  <a href="#-verbinde-die-apps-die-dein-team-bereits-nutzt">Integrationen</a> &middot;
  <a href="#-erstellen-teilen-und-betreiben">Produkttour</a> &middot;
  <a href="#-finde-deinen-weg">Dein Weg</a> &middot;
  <a href="#-was-heute-enthalten-ist">Was enthalten ist</a> &middot;
  <a href="#-häufige-fragen">FAQ</a> &middot;
  <a href="https://agenticos.co/">Website</a> &middot;
  <a href="https://vstorm-co.github.io/agenticos/presentation/">Einführungsfolien</a> &middot;
  <a href="https://vstorm-co.github.io/agenticos/de/">Dokumentation</a>
</p>

<p>
  <b>App herunterladen</b><br>
  <a href="https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_aarch64.dmg"><img src="https://img.shields.io/badge/macOS-Apple%20silicon-111111?style=for-the-badge&logo=apple&logoColor=white" alt="Download für macOS, Apple silicon"></a>
  <a href="https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_x64.dmg"><img src="https://img.shields.io/badge/macOS-Intel-111111?style=for-the-badge&logo=apple&logoColor=white" alt="Download für macOS, Intel"></a>
  <a href="https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_x64-setup.exe"><img src="https://img.shields.io/badge/Windows-x64-0078D4?style=for-the-badge" alt="Download für Windows"></a>
  <a href="#die-desktop-app-installieren"><img src="https://img.shields.io/badge/Linux-DEB%20%C2%B7%20RPM%20%C2%B7%20AppImage-333333?style=for-the-badge&logo=linux&logoColor=white" alt="Linux-Pakete"></a>
  <a href="https://apps.apple.com/app/agenticos-by-vstorm/id6841941462"><img src="https://img.shields.io/badge/App%20Store-iPhone-0D96F6?style=for-the-badge&logo=appstore&logoColor=white" alt="Im App Store laden"></a><br>
  <sub>Installieren, öffnen und die Workspace-Adresse deines Teams eingeben. <a href="#die-desktop-app-installieren">Welche Datei brauche ich?</a></sub>
</p>

<p>
  <a href="https://github.com/vstorm-co/agenticos/actions/workflows/ci.yml"><img src="https://github.com/vstorm-co/agenticos/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="https://github.com/vstorm-co/agenticos/releases"><img src="https://img.shields.io/github/v/release/vstorm-co/agenticos?label=release&color=blue" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licence-Apache--2.0-blue" alt="Apache-2.0"></a>
  <a href="https://ai.pydantic.dev"><img src="https://img.shields.io/badge/Powered%20by-Pydantic%20AI-E92063?logo=pydantic&logoColor=white" alt="Gebaut mit Pydantic AI"></a>
</p>

<p>
  <a href="https://trendshift.io/repositories/220030?utm_source=repository-badge&amp;utm_medium=badge&amp;utm_campaign=badge-repository-220030" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/repositories/220030" alt="vstorm-co/agenticos | Trendshift" width="250" height="55"></a>
  <a href="https://trendshift.io/repositories/220030?utm_source=trendshift-badge&amp;utm_medium=badge&amp;utm_campaign=badge-trendshift-220030" target="_blank" rel="noopener noreferrer"><img src="https://trendshift.io/api/badge/trendshift/repositories/220030/daily?language=Python" alt="vstorm-co%2Fagenticos | Trendshift" width="250" height="55"/></a>
</p>

<p>
  <a href="README.md">English</a> &middot;
  <a href="README.pl.md">Polski</a> &middot;
  <b>Deutsch</b> &middot;
  <a href="README.es.md">Español</a> &middot;
  <a href="README.tr.md">Türkçe</a>
</p>

</div>

<a href="docs/assets/readme/highlight-hero.webp"><img src="docs/assets/readme/highlight-hero.webp" alt="Gemeinsamer Projektchat mit einem Angebot, einer Rückfrage, einer Margenprüfung und einer interaktiven App." width="100%"></a>

<p align="center"><em>Im gemeinsamen AgenticOS-Chat können mehrere KI-Agenten dieselbe Anfrage prüfen und ihre Ergebnisse in einem Verlauf festhalten.</em></p>

AgenticOS ist eine Open-Source-Plattform für KI-Agenten, die auf deinen eigenen Servern läuft. Binde Unternehmenswissen über RAG und Anwendungen über MCP ein. Wähle für jeden Agenten ein Modell, plane Workflows, lege Budgets fest und prüfe das Audit-Protokoll. Programmieraufgaben kannst du mit deinem bestehenden Abo an Claude Code oder Codex übergeben.

**Neu hier?** Klicke dich durch die [Einführung in 17 Folien](https://vstorm-co.github.io/agenticos/presentation/) (auf Englisch): das Problem, die Idee, das Produkt auf echten Bildschirmen, seine Kontrollen und Grenzen und der Einstieg. Jeden Bildschirm im Detail zeigt die [Produkttour in 47 Folien](https://vstorm-co.github.io/agenticos/presentation/tour/). Die Pfeiltasten blättern in beiden, `O` zeigt alle Folien.

## Neu in den letzten Versionen

- **Kalender und Zeitleiste für Tabellen.** Plane Liefertermine, erkenne Abhängigkeiten und verschiebe Termine per Drag-and-drop. [Tabellen erkunden](https://vstorm-co.github.io/agenticos/de/virtual-tables/).
- **Claude Code oder Codex lokal im Desktop-Chat.** Wähle den Coding-Agenten je Unterhaltung, erlaube einen lokalen Ordner, setze Sitzungen fort und korrigiere laufende Aufgaben. Die Anmeldung erfolgt im eigenen Terminal des Coding-Agenten.
- **Eigene Skills und Projektanweisungen.** Gib lokale Skills und `AGENTS.md` / `CLAUDE.md` optional für eine Unterhaltung frei. Neue Chats starten ohne diese Freigabe.
- **Discord ergänzt Slack, Teams, Telegram und Mattermost.** Antworten auf Erwähnungen, Direktnachrichten und `/ask`, mit Freigaben und Rückfragen im Kanal. [Kanal einrichten](https://vstorm-co.github.io/agenticos/de/channels/).
- **Neue Visuals und Apps.** Länder, Punkte und Routen mit `AOWorldMap`, Präsentationen als App mit mitgelieferten Skills und die Ausgabe laufender Befehle wie Tests oder Logs beobachten.

[Versionshinweise](https://github.com/vstorm-co/agenticos/releases) · [Desktop-Anleitung](https://vstorm-co.github.io/agenticos/de/desktop/)

## ⚡ Highlights

### Dein Team und deine Agents in einem Live-Raum

Ein Projekt gibt allen dieselben Dateien, Anweisungen und einen Computer für die Agents. Lade Kollegen ein und arbeitet wie ein Team: Du siehst, wer da ist, verfolgst die Antwort eines Agents live, während sie entsteht, und holst jeden Agent, jedes Werkzeug oder Dokument mit einem `@` dazu.

<a href="docs/assets/readme/highlight-projects.webp"><img src="docs/assets/readme/highlight-projects.webp" alt="Der Projektchat Aster renewal: Der Sales Desk hat die E-Mail mit Jons freigegebenem Preis geschrieben und wartet, bis eine Person den Versand über Gmail freigibt." width="100%"></a>

<p align="center"><em>Im Projekt findest du die Quelldateien, den E-Mail-Entwurf und die Freigabe für den Versand.</em></p>

### Antworte jedem, und der Agent weiß, wer was gesagt hat

Antworte auf die Nachricht einer Person oder eines Agents, und der Agent übernimmt die Änderung und sagt, von wem sie kam. Jede Nachricht trägt einen Namen, also hat jede Entscheidung eine verantwortliche Person.

<a href="docs/assets/readme/highlight-reply.webp"><img src="docs/assets/readme/highlight-reply.webp" alt="Jon Lee antwortet auf das Angebot des Sales Desk und fragt nach dem Preis mit 10 % Rabatt; der Finance Analyst nennt die Marge, Jon gibt eine Laufzeit von 12 Monaten frei und App Builder veröffentlicht die Client-quote-App." width="100%"></a>

<p align="center"><em>Antworte direkt auf eine Nachricht, damit der Agent weiß, auf welche Stelle du dich beziehst.</em></p>

### Claude Code und Codex in deinem Team

Jeder Agent kann Softwarearbeit an Claude Code oder Codex übergeben. Sie bauen auf dem eigenen Computer des Agents, mit deinem ChatGPT- oder Claude-Abo, und berichten, was sie geändert und geprüft haben und was sie von dir brauchen.

<a href="docs/assets/readme/highlight-coding.webp"><img src="docs/assets/readme/highlight-coding.webp" alt="Der Engineering-Agent übergibt Peter Collins' Fehler im CSV-Export an Codex: die Aufgabe, die zwei geänderten Dateien, der Diff und der Branch, der auf ein Review wartet. Darunter die Abonnements, mit denen sich ein Team anmelden kann: Claude, ChatGPT, Google Antigravity, Grok, Kimi Code, Devin und Meta AI." width="100%"></a>

<p align="center"><em>Prüfe direkt im Chat, was Claude Code oder Codex in den einzelnen Dateien geändert hat.</em></p>

### Frag, wie es funktioniert, und bekomm eine Zeichnung, die du nutzen kannst

Ein Agent zeichnet, während er schreibt: ein Diagramm aus deinen Dokumenten, einen Rechner mit Schiebereglern, ein Diagramm oder eine 3D-Szene, live unter seiner Nachricht. Ein Klick speichert es als App, die dein Team per Link öffnet.

<a href="docs/assets/readme/highlight-visuals.webp"><img src="docs/assets/readme/highlight-visuals.webp" alt="Ein Flussdiagramm, das der Operations-Agent im Chat gezeichnet hat: wohin die 840 Tonnen dieser Woche von Northwinds drei Höfen zu jedem Kunden gingen, mit der meistgenutzten Strecke und dem verspäteten Hof." width="100%"></a>

<p align="center"><em>Lass dir die Schritte eines Prozesses direkt im Chat als Flussdiagramm darstellen.</em></p>

### Schreib einem Agent und geh

Gib eine Recherche in Auftrag, die dauert, und schließ den Tab. Der Agent arbeitet weiter, die Antwort landet in der Unterhaltung, und die Glocke sagt dir, wann er fertig ist.

<a href="docs/assets/readme/highlight-research.webp"><img src="docs/assets/readme/highlight-research.webp" alt="Der Vergleich des Logistics-Agenten von vier Speditionen für Riversides Schüttgut: Preis pro Tonne, Mindestladung, frühester Start und ein Quellenlink in jeder Zeile." width="100%"></a>

<p align="center"><em>Vergleiche vier Anbieter und öffne die Quellen für die einzelnen Ergebnisse.</em></p>

### Dein Tag auf einem Bildschirm

Die Konsole öffnet mit dem, was deine Agents getan haben, den Entscheidungen, die auf dich warten, und den Unterhaltungen zum Weitermachen - samt einer Tour durch das, was leicht zu übersehen ist.

<a href="docs/assets/readme/highlight-dashboard.webp"><img src="docs/assets/readme/highlight-dashboard.webp" alt="Annas Me-Dashboard: ihre Läufe und Ausgaben in diesem Zeitraum, ein Briefing mit Asters Rabattanfrage und dem Kran in Riverside sowie ein Karussell mit Funktionen von AgenticOS." width="100%"></a>

<p align="center"><em>Starte mit einem Überblick über Agentenaktivitäten, Kosten und offene Entscheidungen in den Tag.</em></p>

### Agents, die als Team arbeiten

Ein führender Agent gibt Teile einer Aufgabe an Kollegen weiter und fasst zusammen, was sie gefunden haben - du siehst, wen er gefragt hat und was jeder gesagt hat.

<a href="docs/assets/readme/highlight-subagents.webp"><img src="docs/assets/readme/highlight-subagents.webp" alt="Das Montagsbriefing des Chief of Staff zur Aster-Verlängerung, geschrieben aus den Antworten von Sales Desk, Finance Analyst und Logistics: Stand des Deals, eine doppelte Rechnung, die nächste Abholung und was im Meeting anzusprechen ist." width="100%"></a>

<p align="center"><em>Ein Agent kann eine Anfrage auf spezialisierte Subagenten aufteilen und ihre Ergebnisse in einer Antwort bündeln.</em></p>

### Ein echter Browser, direkt im Chat

Sieh zu, wie er sich durch Seiten klickt, übernimm, wenn eine Anmeldung dich braucht, zeig auf eine Stelle, um sie zu kommentieren.

<a href="docs/assets/readme/highlight-browser.webp"><img src="docs/assets/readme/highlight-browser.webp" alt="Die aufgezeichneten Browser-Schritte des Logistics-Agenten: eine Websuche, die Seiten von drei Speditionen geöffnet und gelesen und eine Tabellenabfrage, vor seiner Antwort mit Quellen." width="100%"></a>

<p align="center"><em>Verfolge in der Browsersitzung, welche Seiten der KI-Agent geöffnet und was er dort getan hat.</em></p>

### Bauen, ausstatten und testen in einem Fenster

Aktiviere Werkzeuge und prüfe eine echte Aufgabe im Testpanel des Entwurfs, bevor du den Agenten für Kollegen veröffentlichst.

<a href="docs/assets/readme/highlight-builder-test.webp"><img src="docs/assets/readme/highlight-builder-test.webp" alt="Der Finance Analyst prüft Rechnung INV-0091 im Testbereich des Entwurfs: 48 Lager zu $125, $180 Lieferung, 8 % Umsatzsteuer und eine Summe von $6,674.40." width="100%"></a>

<p align="center"><em>Teste den Agentenentwurf mit einer konkreten Frage, bevor du ihn für dein Team veröffentlichst.</em></p>

### Apps, nicht nur Antworten

Ein Agent veröffentlicht ein Dashboard oder einen Bericht als Seite mit festem Link und Versionen.

<a href="docs/assets/readme/highlight-app.webp"><img src="docs/assets/readme/highlight-app.webp" alt="Yard-operations-App: Tonnage nach Monat, überfällige Aufträge, die drei Höfe, die heutigen Abholungen und was über Nacht geschah." width="100%"></a>

<p align="center"><em>Ein Agent veröffentlicht den Morgenbericht als interaktive App. Die Versanddaten im Beispiel sind fiktiv.</em></p>

<details>
<summary>Eine weitere vorbereitete App: Umsatz</summary>

Eine funktionierende lokale Demo mit fiktiven Daten: Revenue Pulse zeigt wiederkehrenden Umsatz, die Pipeline nach Phase und die Deals im Blick. Keine CRM-Anbindung.

<a href="docs/assets/readme/highlight-revenue.webp"><img src="docs/assets/readme/highlight-revenue.webp" alt="Revenue-Pulse-App: monatlich wiederkehrender Umsatz, offene Pipeline, Abschlussquote, ein Umsatzdiagramm über 12 Monate, Pipeline nach Phase und die Deals im Blick." width="100%"></a>

<p align="center"><em>Sieh dir wiederkehrende Umsätze und offene Angebote in einem mit AgenticOS erstellten Dashboard an.</em></p>

</details>

### Ein Website-Widget auf Ihrer eigenen Seite

Das echte AgenticOS-Widget führt einen veröffentlichten, schreibgeschützten Agenten auf der fiktiven Website des Hotels Haven aus. Er antwortet aus der Wissensbasis des Hotels. Buchungen und Zahlungen sind nicht angebunden.

<a href="docs/assets/readme/highlight-widget.webp"><img src="docs/assets/readme/highlight-widget.webp" alt="Die fiktive Website des Hotels Haven mit dem echten AgenticOS-Widget, das eine Frage zum späten Check-out aus der Wissensbasis des Hotels beantwortet." width="100%"></a>

<p align="center"><em>Binde einen KI-Chat auf deiner Website ein, in dem Besucher Fragen zu deiner Dokumentation stellen können.</em></p>

[Ein Website-Widget bauen und veröffentlichen](https://vstorm-co.github.io/agenticos/de/howto/support-widget/)

### Über 4.700 MCP-Server

Verbinde Notion, GitHub, Jira oder deinen eigenen Server und wähle, welche Werkzeuge jeder Agent nutzen darf.

<a href="docs/assets/readme/highlight-mcp-servers.webp"><img src="docs/assets/readme/highlight-mcp-servers.webp" alt="Die Integrationsgalerie: integrierte Google-, Microsoft-, Slack- und IMAP-Konten neben MCP-Servern wie GitHub, Linear, Notion und Sentry, jeweils mit einer Connect-Schaltfläche." width="100%"></a>

<p align="center"><em>Wähle in der Galerie der MCP-Server die Werkzeuge aus, die du mit einem Agenten verbinden möchtest.</em></p>

### In AgenticOS arbeiten, aus Claude Code, Codex oder Cursor

AgenticOS ist ein MCP-Server. Mit einem Befehl hinzufügen und im Browser anmelden: Ihr Coding-Assistent kann Agents auflisten und starten, Runs und ihre Kosten lesen sowie Wissensdatenbanken durchsuchen und befüllen, im Rahmen dessen, was Sie erlaubt haben.

<a href="docs/assets/readme/highlight-mcp-server.webp"><img src="docs/assets/readme/highlight-mcp-server.webp" alt="Die Einstellungen für MCP-Clients: die Server-URL von AgenticOS, Anmeldung über den Browser oder mit einem API-Schlüssel und der Einzeiler, der es zu Claude Code hinzufügt, mit Tabs für Codex, Claude Desktop, Cursor und VS Code" width="100%"></a>

<p align="center"><em>Über den MCP-Server von AgenticOS kannst du deine Agenten in einem kompatiblen Programmierassistenten nutzen.</em></p>

## 📸 AgenticOS in Aktion

Die [aktuelle Produktgalerie](https://vstorm-co.github.io/agenticos/de/screens/) zeigt die Konsole. Client quote ist eine vorbereitete App: ein Schieberegler für Plätze, der Monatsbetrag und eine Schaltfläche, die die Finanzabteilung um 10 % Rabatt bittet. Die Daten sind fiktiv.

<a href="docs/assets/readme/highlight-quote.webp"><img src="docs/assets/readme/highlight-quote.webp" alt="Client-quote-App: 160 Plätze auf einem Schieberegler, $7,200 pro Monat und eine Schaltfläche Request 10% off." width="100%"></a>

<p align="center"><em>Ändere den Rabatt in der Angebots-App und prüfe den neuen Preis, bevor du die Freigabe anforderst.</em></p>

## 🧩 Nützliche Abläufe mit Agents bauen

Mit [Workflows](https://vstorm-co.github.io/agenticos/de/workflows/) verbindest du typisierte Schritte, Agent-Aufrufe und MCP-Tools auf einer visuellen Arbeitsfläche. Strukturierte Ergebnisse stehen in [Virtual Tables](https://vstorm-co.github.io/agenticos/de/virtual-tables/); [Routines](https://vstorm-co.github.io/agenticos/de/triggers/) starten die Arbeit. Runs und Freigaben bleiben überprüfbar. [Sprachanrufe](https://vstorm-co.github.io/agenticos/de/voice/) und die [Desktop-App](https://vstorm-co.github.io/agenticos/de/desktop/) nutzen dieselben veröffentlichten Agents.

**Visuelle Workflows: von einem neuen Datensatz bis zur Entscheidung nach menschlicher Prüfung.**

<a href="docs/assets/readme/highlight-workflows.webp"><img src="docs/assets/readme/highlight-workflows.webp" alt="Der Workflow Invoice checks: eine neue Rechnung in der Tabelle Invoices, ihre Zahlungen aufgelistet, der Finance Analyst gleicht sie ab und eine Person gibt frei, bevor der Datensatz als Duplikat oder abgeglichen markiert wird." width="100%"></a>

<p align="center"><em>Verfolge den automatisierten Rechnungsablauf und sieh, an welcher Stelle eine Person die Rechnung prüfen muss.</em></p>

**Strukturierte Arbeit, die Agents und Team gemeinsam lesen können.**

<a href="docs/assets/readme/highlight-tables.webp"><img src="docs/assets/readme/highlight-tables.webp" alt="Northwinds Tabelle Sales pipeline als Kanban-Board: Deals nach Phase mit Plätzen, Monatswert, Verantwortlichem und dem Agenten, der daran arbeitet." width="100%"></a>

<p align="center"><em>Wechsle zwischen Tabelle und Kanban-Board, um Zuständigkeiten und nächste Schritte zu sehen. Die gezeigten Firmen sind fiktiv.</em></p>

Beginne mit einer konkreten Aufgabe: einem [LLM-Wiki in einem Project](https://vstorm-co.github.io/agenticos/de/projects/), einem [Agent-Widget auf einer Website](https://vstorm-co.github.io/agenticos/de/channels/) oder Teamarbeit mit gemeinsamen Projektdateien und Anweisungen. Das Widget stellt die Unterhaltung bereit; Empfehlungen und Warenkorb-Aktionen erfordern deinen Katalog, Tool-Integrationen und Berechtigungsprüfungen.

## 💡 Was ist AgenticOS?

**AgenticOS ist eine quelloffene (Apache-2.0), selbst gehostete Schicht, um KI-Agenten im ganzen Unternehmen zu erstellen, zu teilen und zu steuern.** Teams konfigurieren einen Agenten im Browser: Sie schreiben seine Anweisungen, wählen ein Modell und schalten Werkzeuge ein. Sie verbinden ihn mit Unternehmensdokumenten und Apps und veröffentlichen ihn im Webchat, in Slack, Mattermost, Telegram, WhatsApp, als Website-Widget oder über eine API. Administratoren steuern, wer einen Agenten nutzen darf, was er ausgeben darf und welche Aktionen die Freigabe einer Person brauchen. Jeder Run wird aufgezeichnet.

Die meisten Agent-Frameworks liefern eine Bibliothek, also wird jede Änderung am Verhalten eines Agenten zu Pull Request, Review und Release. Das passt nicht zu den kleinen Agenten, die ein Unternehmen tatsächlich will, denn wer weiß, was der Agent sagen soll, hat meist keinen Commit-Zugriff. **Code definiert, Konfiguration setzt zusammen:** Entwickler erweitern den Baukasten, und Konfiguration erreicht immer nur das, was Code registriert hat.

Es läuft mit Docker Compose auf deiner eigenen Infrastruktur und arbeitet mit 28 Modellanbietern, darunter dein ChatGPT-Abo und lokale Modelle über Ollama und vLLM. Die Agenten laufen auf [Pydantic AI](https://ai.pydantic.dev) und [pydantic-ai-harness](https://pydantic.dev/docs/ai/harness/); die Schicht drumherum nutzt FastAPI, PostgreSQL mit pgvector und Next.js. Gepflegt wird es von [Vstorm](https://vstorm.co).

**Für wen es gedacht ist:**

- Unternehmen, die **eine interne Schicht für KI-Agenten** besitzen wollen statt Assistenten pro Arbeitsplatz in der Cloud eines Anbieters.
- Teams mit **wiederkehrender Arbeit über Dokumenten und Werkzeugen**, etwa Berichten, Support-Antworten, Vertragsprüfungen und Datenanalysen.
- IT- und Sicherheitsteams, die für KI-Agenten **Datensouveränität, Unternehmensanmeldung, Budgets, Freigaben und einen Audit-Trail** brauchen.
- Entwickler, die **typisierte Erweiterungspunkte in Python** wollen und eine Konsole, die ihre nicht technischen Kollegen bedienen können.

<a href="docs/assets/readme/company-architecture-diagram.webp"><img src="docs/assets/readme/company-architecture-diagram.webp" alt="Du betreibst AgenticOS auf deiner Infrastruktur und legst für jeden Agenten die verfügbaren Teams, Systeme, Werkzeuge und Modellanbieter fest." width="100%"></a>

<p align="center"><em>Eine Nachricht, ein Projekt oder ein Ereignis kann auf deiner Infrastruktur eine Aufgabe für einen Agenten auslösen.</em></p>

**Wie sich AgenticOS in ein Unternehmen einfügt:** Abteilungen wie Finanzen, Betrieb oder Vorstand nutzen gemeinsame Agenten im Webchat, in Slack oder in einem privaten Workspace. Deine Systeme rufen Agenten über die API auf, und Ereignisse oder Zeitpläne starten sie automatisch. Jede Anfrage durchläuft dieselben Kontrollen: Rollen, Budgets, Freigaben, Guardrails und einen aufgezeichneten Run. Deine Daten, Vektoren, Code-Sandboxes, der Vault für Zugangsdaten und optionale lokale Modelle bleiben auf deiner Infrastruktur. Gehostete Modelle, SaaS-Werkzeuge und externe Dokumentquellen werden nur genutzt, wenn du sie konfigurierst.

28 Modellanbieter · über 4.700 MCP-Galerieeinträge · gemeinsamer Chat und Projects · visuelle Workflows und Virtual Tables · Web, Desktop, API und Messaging. Verfügbarkeit und Tools werden pro veröffentlichtem Agent konfiguriert.

## ✨ Was du damit machen kannst

| Für dein Team | Was AgenticOS bereitstellt |
|---|---|
| [Dateien und Code](#-mit-dateien-und-code-arbeiten) | CSVs analysieren, Diagramme und Dokumente erstellen, an Repositories arbeiten |
| [Wiederverwendbare Agenten](#-agenten-für-dein-team-erstellen) | Modelle und Werkzeuge wählen, Versionen veröffentlichen, Agenten mit Kollegen teilen |
| [Unternehmenswissen](#-agenten-die-arbeitsweise-deines-teams-vermitteln) | Skills, Kontext und durchsuchbare Dokumente in mehreren Agenten nutzen |
| [Ergebnisse teilen](#-ergebnisse-als-interaktive-seiten-veröffentlichen) | Interaktive Seiten mit festen Links und Versionshistorie veröffentlichen |
| [Betrieb und Übersicht](#-runs-kosten-und-freigaben-verfolgen) | Dashboards anpassen, Runs prüfen, Aufgaben planen und Budgets festlegen |
| [Unternehmenszugriff](#-teams-mit-rollen-und-gruppen-organisieren) | Rollen, Abteilungsgruppen und Unternehmensanmeldung kombinieren |

## 🚀 Schnellstart

### Wähle deinen Einstieg

**Ein Firmen-Workspace, mehrere Zugänge.** Der Server betreibt AgenticOS; die Desktop-App verbindet sich damit. Für einen vorhandenen Workspace brauchst du weder Docker noch Entwicklertools.

| Deine Situation | Nächster Schritt |
|---|---|
| Deine Firma nutzt bereits AgenticOS | Frage nach der Workspace-URL und melde dich im Browser an oder [installiere die Desktop-App](#die-desktop-app-installieren). |
| Deine Firma braucht einen Workspace | Lass die IT [einen Server einrichten](#einen-firmenserver-bereitstellen) oder [frage Vstorm](https://vstorm.co/contact-us/). |
| Du möchtest es ohne Terminalbefehle auf deinem Computer ausprobieren | [Installiere die Desktop-App](#die-desktop-app-installieren), wähle **Auf diesem Computer** und folge der Einrichtung. Prüfe zuerst die [Voraussetzungen](https://vstorm-co.github.io/agenticos/de/desktop/#running-it); KI benötigt ein konfiguriertes Modell, gespeicherte Beispiele nicht. |
| Du möchtest lokal entwickeln und testen | [Starte den Docker-Quickstart](#lokal-ausprobieren). |

### Lokal ausprobieren

<details id="local-quickstart">
<summary>Für Entwickler: AgenticOS lokal mit Docker ausprobieren</summary>

Du brauchst Docker Compose und Zugang zu einem Modellanbieter. Unter macOS oder Linux:

```bash
curl -fsSL https://raw.githubusercontent.com/vstorm-co/agenticos/main/scripts/quickstart.sh | bash
```

Unter Windows führst du denselben Befehl in WSL2 aus, mit eingeschalteter WSL2-Integration in Docker Desktop. Der Installer fragt nach Modellanbieter und Schlüssel, deinem Login und dem Namen der Organisation, lädt die veröffentlichten Images und startet eine Bereitstellung mit einem funktionierenden Agenten. Ein Host mit 4 vCPU und 8 GB RAM reicht dafür. Öffne dann **http://localhost:3000** und melde dich mit dem bei der Installation gewählten Login an.

**Dein erster Agent:** Folge der [Anleitung für einen Dokumentassistenten](https://vstorm-co.github.io/agenticos/de/howto/first-document-agent/), lade ein Handbuch hoch, stelle Fragen und prüfe die Antworten anhand der zitierten Quellen. Wähle danach eine nächste Aufgabe aus [30 Tutorials](https://vstorm-co.github.io/agenticos/de/use-cases/), jedes mit Beispieleingabe und einer Prüfung, die du ausführen kannst.

<details>
<summary>Installer prüfen oder eine andere Bereitstellung wählen</summary>

Lies den [Installer](scripts/quickstart.sh) vor dem Ausführen. So prüfst du die Voraussetzungen ohne Installation:

```bash
curl -fsSL https://raw.githubusercontent.com/vstorm-co/agenticos/main/scripts/quickstart.sh | bash -s -- --check
```

Manuelle Einrichtung mit Docker Compose, festgelegte Versionen und Fehlerbehebung beschreibt die [Installationsanleitung](https://vstorm-co.github.io/agenticos/de/install/). Für die Entwicklung am Quellcode siehe [Mitwirken](https://vstorm-co.github.io/agenticos/de/help/).

</details>

</details>

## ☁️ Mit einem Klick bereitstellen

<a href="https://repocloud.io/details/Agenticos/"><img src="https://d16t0pc4846x52.cloudfront.net/deploylobe.svg" alt="Auf RepoCloud bereitstellen" height="42"></a>
<a href="https://railway.com/deploy/agenticos"><img src="https://railway.com/button.svg" alt="Auf Railway bereitstellen" height="42"></a>

Prüfe vor der Bereitstellung die Anweisungen des Anbieters, die Image-Versionen und die enthaltenen Dienste. Diese Hosting-Vorlagen werden unabhängig von diesem Repository gepflegt. Die Railway-Vorlage verwendet derzeit eine ältere AgenticOS-Version und enthält keine lokale Sandbox zur Codeausführung.

## Auf deinem Server. Auf jedem Gerät.

Der Server hält den Workspace. Browser, Desktop-App und Smartphone verbinden sich mit derselben Bereitstellung, ihren Konten, Agenten und Zugriffsregeln.

<a id="server-setup"></a>

### Einen Firmenserver bereitstellen

Deine IT richtet den Workspace einmal ein und gibt dir eine HTTPS-Adresse und ein Konto. Diese Adresse nutzt du im Browser oder in der Desktop-App. Für Unterstützung beim Rollout [sprich mit Vstorm](https://vstorm.co/contact-us/).

<details>
<summary>Servereinrichtung für IT und Entwickler</summary>

Verwende einen Linux-Host mit **4 vCPU und 8 GB RAM**, Docker Engine 24+, Compose 2.24+ und `make`. Zwei DNS-Namen, etwa `app.example.com` und `api.example.com`, zeigen auf den Host; ein Reverse Proxy stellt HTTPS bereit. Unterstützt wird Docker Compose auf einem Host.

```bash
# On the server. Start from a released version so code and images stay aligned.
git clone --branch v1.38.2 --depth 1 https://github.com/vstorm-co/agenticos.git
cd agenticos
bash scripts/server-init.sh
```

Die Einrichtung fragt nach den Hostnamen und der Zertifikats-E-Mail und erzeugt `backend/.env`. Setze dort `AGENTICOS_VERSION=1.38.2`, um diese Version festzuhalten. Auf einem neuen Host mit dem mitgelieferten Traefik:

```bash
docker network create traefik_webgateway
docker compose --env-file backend/.env -f docker-compose-traefik.yml up -d
make prod PROXY=traefik
make prod-frontend PROXY=traefik
```

Danach [die erste Organisation, den Eigentümer und den Agenten anlegen](https://vstorm-co.github.io/agenticos/de/deploy/#start-it-and-create-the-first-account), die HTTPS-Adresse öffnen und Modellzugangsdaten hinzufügen. Die Anleitung behandelt vorhandene Proxys, Nginx, Updates und Backups. Sichere die Datenbank **und den Vault-Schlüssel in `backend/.env`**.

```bash
docker compose --env-file backend/.env -f docker-compose-prod.yml \
  exec -T app agenticos cmd bootstrap \
  --email you@example.com --password '<your-password>' \
  --org 'Your Company' --provider anthropic --api-key '<your-api-key>'
```

[Vollständige Serveranleitung](https://vstorm-co.github.io/agenticos/de/deploy/) · [Produktions-Checkliste](https://vstorm-co.github.io/agenticos/de/configuration/#production-checklist)

</details>

<a id="desktop-install"></a>

### Die Desktop-App installieren

Lade das Installationspaket der [aktuellen Version](https://github.com/vstorm-co/agenticos/releases/latest). Die Links unten führen immer zur neuesten Version:

| System | Download | Installation |
|---|---|---|
| <img src="docs/assets/readme/platforms/apple.svg" width="18" height="18" alt="" /> **macOS** | [Apple silicon · DMG](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_aarch64.dmg) · [Intel · DMG](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_x64.dmg) | DMG öffnen und AgenticOS nach Applications ziehen. |
| <img src="docs/assets/readme/platforms/windows.svg" width="18" height="18" alt="" /> **Windows x64** | [EXE](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_x64-setup.exe) · [MSI](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_x64_en-US.msi) | EXE öffnen und dem Installer folgen. MSI ist für verwaltete IT-Installationen. |
| <img src="docs/assets/readme/platforms/linux.svg" width="18" height="18" alt="" /> **Linux x64** | [DEB](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_amd64.deb) · [RPM](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS.x86_64.rpm) · [AppImage](https://github.com/vstorm-co/agenticos/releases/latest/download/AgenticOS_amd64.AppImage) | DEB/RPM im Software-Installer öffnen. Bei AppImage die Ausführung in den Dateieigenschaften erlauben. |

Auf dem Mac: **Apple-Menü → Über diesen Mac**. „Chip“ bedeutet Apple silicon; „Prozessor: Intel“ bedeutet Intel-Mac.

**Lieber Homebrew unter macOS?**

Der [Homebrew-Tap des Projekts](https://github.com/vstorm-co/homebrew-agenticos) wählt den passenden Mac-Installer:

```bash
brew install --cask vstorm-co/agenticos/agenticos
```

**Nach der Installation:** AgenticOS öffnen, die HTTPS-Workspace-Adresse deiner Firma eingeben und anmelden. Für einen vorhandenen Server ist lokal kein Docker nötig. Eine lokale Instanz kannst du im Assistenten erstellen; dafür wird Docker benötigt.

macOS-Builds sind mit der Developer ID von Vstorm signiert und von Apple notarisiert, daher öffnet sich ein im Browser geladenes DMG ohne Gatekeeper-Warnung. Siehe [Installationsanleitung](https://vstorm-co.github.io/agenticos/de/desktop/#installing-the-app).

Desktop ergänzt Quick Ask, lokale Dateien und Computerzugriff mit deiner Zustimmung sowie lokalen Claude Code / Codex. Unter **Settings → Desktop app** die erkannten Agenten prüfen und im jeweiligen Terminal anmelden. In **Chat controls** einen auswählen, einen Arbeitsordner vollständig freigeben und die Aufgabe im nativen Dialog bestätigen. **My skills and instructions** ist eine separate Option je Chat.

[Desktop und lokale Agenten einrichten](https://vstorm-co.github.io/agenticos/de/desktop/)

### AgenticOS auf dem Smartphone

**Jetzt ohne Build nutzbar:** die HTTPS-Adresse der Bereitstellung im mobilen Browser öffnen und anmelden. Die Installationsfunktion nutzen; auf dem iPhone **Teilen → Zum Home-Bildschirm** wählen. Chat, Dateien und Freigaben passen sich dem Smartphone an.

**iPhone:** [AgenticOS im App Store](https://apps.apple.com/app/agenticos-by-vstorm/id6841941462) laden, dann unter **Settings → Mobile app** koppeln oder die Adresse der eigenen Bereitstellung eingeben. Die App verbindet sich nur mit einem Server, den du oder dein Unternehmen betreibt.

**Android oder selbst bauen:** der Code unter `mobile/` bietet biometrische Sperre, Teilen, Widgets und native Benachrichtigungen. Android ist ein **Entwicklungs-Build**, ohne Eintrag bei Google Play und ohne unterstützten Release-Download. Rust und Xcode auf macOS (iOS) oder Android SDK/NDK und JDK (Android) installieren, dann:

```bash
cd mobile
bun install --frozen-lockfile
bun run ios        # iOS development on macOS
# or: bun run android
```

Die Installation auf Geräten benötigt gegebenenfalls eigene Signierung und Provisionierung. Eine vom Smartphone erreichbare Serveradresse eingeben oder den einmaligen QR-Code unter **Settings → Mobile app** scannen und das Konto bestätigen. `localhost` meint das Smartphone selbst. Nativer Push braucht eine Konfiguration der Bereitstellung; die [mobile Anleitung](https://vstorm-co.github.io/agenticos/de/mobile/) erklärt Build, Kopplung und Benachrichtigungen.

## 🔌 Verbinde die Apps, die dein Team bereits nutzt

AgenticOS verbindet Agenten mit den Modellen, Chatwerkzeugen, Geschäftsanwendungen und Dokumentablagen, die ein Unternehmen schon nutzt. So kann ein Agent ein Notion-Briefing lesen, SharePoint-Dokumente durchsuchen oder in Slack antworten, unter denselben Zugriffsregeln und demselben Budget.

<a href="docs/assets/readme/integrations-hub.webp"><img src="docs/assets/readme/integrations-hub.webp" alt="Agenten greifen auf Modelle, Werkzeuge, Kanäle und Dokumente zu. Du legst für jede Verbindung die Zugriffsrechte fest." width="100%"></a>

<p align="center"><em>Verbinde Unternehmensdateien, KI-Modelle und Werkzeuge mit den Kanälen deines Teams.</em></p>

| Verbinden | Wie | Mehr dazu |
|---|---|---|
| **Chatwerkzeuge** | Veröffentliche einen Agenten in Slack, Mattermost, Telegram oder WhatsApp, als Website-Widget, gehostete Seite, über die API oder einen WebSocket | [Kanäle](https://vstorm-co.github.io/agenticos/de/channels/) |
| **Geschäftswerkzeuge** | **über 4.700 MCP-Server** in der Galerie (Notion, GitHub, Jira, HubSpot, Stripe…) und eigene Server; wähle, welche Werkzeuge jeder Agent aufrufen darf | [MCP](https://vstorm-co.github.io/agenticos/de/mcp/) |
| **Dokumente** | Synchronisiere Google Drive, S3/MinIO, Git-Repositories, Websites, SharePoint, OneDrive und Dropbox in Wissensbasen | [Synchronisationsquellen](https://vstorm-co.github.io/agenticos/de/howto/configure-sync-sources/) |
| **Ereignisse** | Starte Agenten nach Zeitplan, bei einem neuen GitHub-Issue, einer Gmail-Nachricht oder einem signierten Webhook | [Routinen](https://vstorm-co.github.io/agenticos/de/triggers/) |
| **Modelle** | 28 Anbieter, dein ChatGPT-Abo, dein Cloud-Vertrag (Azure, Bedrock, Vertex) oder lokale Modelle (Ollama, vLLM) | [Modelle](https://vstorm-co.github.io/agenticos/de/models/) |

<sub>Registry-Einträge sind Metadaten der Herausgeber; jede Verbindung erfordert eigene Einrichtung und Zugriffsprüfung. Outlook-E-Mail und -Kalender werden über einen externen MCP-Dienst angebunden. Die Logos kennzeichnen Verbindungsmöglichkeiten und bedeuten keine Partnerschaft.</sub>

## 🧩 Erstellen, teilen und betreiben

### 🤖 Agenten für dein Team erstellen

Wähle Modell, Anweisungen und Werkzeuge eines Agenten im Browser. Veröffentliche eine Version für Kollegen; prüfe frühere Versionen und stelle sie bei Bedarf wieder her. Halte spezialisierte Agenten für Recherche, Berichte, Programmierung oder operative Aufgaben in einem Katalog bereit.

<img src="docs/assets/readme/builder-annotated.webp" alt="Der Agent Builder mit vier nummerierten Bereichen: Name und Status, Tabs, Anweisungen und Modell." width="100%">

<p align="center"><em>Wähle ein Modell, schreibe Anweisungen und gib jedem Agenten die Werkzeuge, die er für seine Aufgabe braucht.</em></p>

Der Agent Builder hat vier Bereiche: **(1)** Name und Veröffentlichungsstatus, wobei ein Entwurf privat bleibt, bis du eine Version veröffentlichst; **(2)** Tabs für Toolbox, MCP-Server, Limits, Verfügbarkeit und Versionshistorie; **(3)** die Anweisungen, in einfacher Sprache geschrieben wie ein Briefing für einen neuen Kollegen; und **(4)** das Modell, pro Agent aus deinen konfigurierten Anbietern gewählt.

Kollegen können einen veröffentlichten Agenten im **Webchat, in Slack, Mattermost, Telegram oder WhatsApp** nutzen, wenn diese Kanäle eingerichtet sind, als **Website-Widget** oder **gehostete Seite** oder über die **API** und den **WebSocket**. [Agent erstellen](https://vstorm-co.github.io/agenticos/de/first-agent/) · [Kanal verbinden](https://vstorm-co.github.io/agenticos/de/channels/)

### 📂 Mit Dateien und Code arbeiten

Bitte einen Agenten, eine Tabelle zu analysieren, ein Diagramm zu erstellen, ein Dokument vorzubereiten oder an einem Repository zu arbeiten. Mit einer konfigurierten Container-Sandbox und aktivierter Befehlsausführung kann er **Dateien lesen und bearbeiten, Shell-Befehle ausführen und Python- oder JavaScript-Code ausführen**. Die mitgelieferte Workbench enthält Werkzeuge für Daten, Diagramme und Dokumente, darunter LibreOffice.

Wenn du [Claude Code](https://code.claude.com/docs/en/overview) oder [Codex](https://developers.openai.com/codex/cli/) nutzt, wird dir die Arbeit mit Dateien und Befehlen vertraut vorkommen. AgenticOS bringt diese Arbeitsweise in eine gemeinsame, selbst gehostete Schicht mit Unternehmenswissen, wiederverwendbaren Agenten und Zugriffskontrollen für die Organisation. Was ein Agent leisten kann, hängt von seinem Modell, den aktivierten Werkzeugen und seinen Anweisungen ab. [Sandbox-Konfiguration](https://vstorm-co.github.io/agenticos/de/sandbox/)

### 🧠 Agenten die Arbeitsweise deines Teams vermitteln

- **Skills** enthalten wiederverwendbare Abläufe: Code prüfen, einen Bericht schreiben oder einen Markt untersuchen. Pflege sie einmal und nutze sie in mehreren Agenten.
- **Kontext** enthält dauerhaftes Wissen wie ein Glossar, Richtlinien oder die Markensprache. Füge ihn dem Prompt hinzu oder lass den Agenten bei Bedarf darauf zugreifen.
- **Wissensbasen (RAG)** machen hochgeladene Dokumente durchsuchbar. Wähle Parser-Optionen, prüfe Verarbeitungsstatus und Textabschnitte oder synchronisiere sie aus einer der unten genannten Quellen.

<img src="docs/assets/readme/rag-pipeline.webp" alt="Von der Datei zur zitierten Antwort: Quellen, lesen, aufteilen, einbetten, antworten." width="100%">

<p align="center"><em>Folge dem Quellenverweis in der KI-Antwort bis zur passenden Stelle im Originaldokument.</em></p>

**So funktioniert Retrieval-Augmented Generation (RAG) in AgenticOS:** Dokumente werden hochgeladen oder aus Google Drive, S3/MinIO, Git, Websites, SharePoint, OneDrive oder Dropbox synchronisiert. Ein Parser liest sie: PyMuPDF und LiteParse laufen lokal, mit OCR für Scans, LlamaParse ist ein Cloud-Dienst. Danach werden die Dokumente in Abschnitte aufgeteilt, mit einem Modell von OpenAI, OpenRouter oder einem lokalen Ollama-Modell eingebettet und in PostgreSQL mit pgvector gespeichert. Bei einer Frage durchsucht der Agent die Vektoren mit Filtern und antwortet mit Quellenangaben.

[Skills](https://vstorm-co.github.io/agenticos/de/skills/) · [Kontext](https://vstorm-co.github.io/agenticos/de/context/) · [Dokumentverarbeitung](https://vstorm-co.github.io/agenticos/de/file-processing/) · [Synchronisationsquellen](https://vstorm-co.github.io/agenticos/de/howto/configure-sync-sources/)

### 🎨 Ergebnisse als interaktive Seiten veröffentlichen

Agenten können Berichte, interaktive Vergleiche und kleine Dashboards als **Apps** veröffentlichen. Wähle, wer sie öffnen darf; Aktualisierungen behalten denselben Link und frühere Versionen bleiben lesbar. Öffentliche Links können ablaufen, ein Passwort verlangen oder einschränken, welche Websites sie einbetten dürfen. [App teilen](https://vstorm-co.github.io/agenticos/de/artifacts/)

### 📊 Runs, Kosten und Freigaben verfolgen

<img src="docs/assets/readme/dashboard-annotated.webp" alt="Das Dashboard mit sechs nummerierten Abschnitten: Zeitraum, auf einen Blick, Runs im Zeitverlauf, Ergebnisse, offene Entscheidungen und letzte Fehler." width="100%">

<p align="center"><em>Prüfe, wie oft die Agenten laufen, was die Ausführungen kosten und welche fehlgeschlagen sind.</em></p>

Das Dashboard beantwortet für einen gewählten Zeitraum sechs Fragen: wie viele Runs es gab, wie viele abgeschlossen wurden, was sie gekostet haben und wie viele Personen Agenten genutzt haben; wie sich die Runs im Zeitverlauf verändert haben; was fehlgeschlagen ist, auf eine Freigabe gewartet hat oder von einem Budget gestoppt wurde; woher die Runs kamen; und welche Agenten tatsächlich genutzt werden.

Passe das **Dashboard** an deine Arbeit an. In **Activity** prüfst du Runs und Werkzeugaufrufe, vergleichst Agentenversionen und exportierst Datensätze. **Budgets** pro Agent und Organisation werden vor jeder Modellanfrage geprüft. **Freigaberichtlinien** lassen sensible Werkzeuge auf eine Person warten, und **Routinen** wiederholen Arbeit nach Zeitplan oder bei Ereignissen wie einem neuen GitHub-Issue, einer Gmail-Nachricht oder einem signierten Webhook. [Run-Historie, Budgets und Freigaben](https://vstorm-co.github.io/agenticos/de/governance/) · [Routinen](https://vstorm-co.github.io/agenticos/de/triggers/)

### 👥 Teams mit Rollen und Gruppen organisieren

**Rollen bestimmen, was Personen tun dürfen. Gruppen bestimmen, mit wem du teilst.** Nutze Rollen wie Builder, Operator, Member und Viewer und erstelle Abteilungen oder Arbeitsgruppen wie Operations, Engineering, Finance und Research. Teile einen Agenten, einen Skill, eine Sammlung, eine Kontextdatei oder eine App in einem Schritt mit einer Gruppe, oder beschränke es schon beim Anlegen auf ausgewählte Abteilungen. [Abteilungen und Gruppen](https://vstorm-co.github.io/agenticos/de/departments/)

Nutze bestehende Unternehmenskonten über **OIDC Single Sign-on** (Entra ID, Okta, Keycloak und andere), **LDAP-Verzeichnisanmeldung** oder **integrierte Windows-Anmeldung mit Kerberos**. **Directory-Zuordnungen** verbinden Verzeichnisgruppen bei der Anmeldung mit einer Rolle und einer Gruppe. [Rollen und Berechtigungen](https://vstorm-co.github.io/agenticos/de/permissions/) · [Verzeichnisanmeldung](https://vstorm-co.github.io/agenticos/de/directory/)

## 🧭 Finde deinen Weg

Du baust darauf auf? Weiter zu [Für Entwickler und Betreiber](#für-entwickler-und-betreiber).

<details>
<summary><b>Du entscheidest über die Einführung</b>: welches Problem es löst, was es braucht, wie man anfängt</summary>

<br>

| Die Frage, die deine Teams heute nicht beantworten können | Wie AgenticOS sie beantwortet |
|---|---|
| Wer darf welche Daten nutzen? | Rollen, Abteilungsgruppen und Freigabe pro Ressource, mit Unternehmensanmeldung |
| Was kostet es? | Monatliche Budgets pro Agent und Organisation, vor jeder Modellanfrage geprüft |
| Wer hat diese Aktion freigegeben? | Sensible Werkzeuge warten auf eine Person; jede Entscheidung wird aufgezeichnet |
| Wohin gehen unsere Daten? | Du betreibst AgenticOS und wählst jedes Modell, jeden Parser und jedes Werkzeug, das es erreichen darf |

**Was es braucht:** einen Host (4 vCPU, 8 GB RAM), jemanden, der die Bereitstellung betreibt, und Fachleute, die Anweisungen und Dokumente pflegen. Kosten entstehen durch Modellnutzung, Infrastruktur, externe Dienste und die Zeit der Beteiligten; die Software steht unter Apache-2.0, kommerzielle Nutzung eingeschlossen.

**Wie man anfängt:** Wähle eine wiederkehrende Aufgabe und die Person, die die Antworten beurteilt, richte sie mit dem Modell und den Zugriffsregeln deiner Wahl ein und prüfe sie anhand vorher vereinbarter Kriterien. [Rollout planen](https://vstorm-co.github.io/agenticos/de/rollout/) · [Ansätze vergleichen](https://vstorm-co.github.io/agenticos/de/about/comparison/)

</details>

<details>
<summary><b>Du prüfst die Sicherheit</b>: Datenflüsse, Identität, Kontrollen, was bei deiner IT bleibt</summary>

<br>

<img src="docs/assets/readme/security-layers.webp" alt="Sechs Sicherheitsschichten: Vault, Sandboxes, Apps, Audit-Log, Sitzungen und Datenverkehr, Datenhygiene." width="100%">

<p align="center"><em>Lege Berechtigungen fest, verlange Freigaben für ausgewählte Aktionen und prüfe das Auditprotokoll.</em></p>

Sicherheit ist geschichtet. Zugangsdaten liegen in einem Vault mit Envelope-Verschlüsselung. Code läuft in isolierten Sandboxes. Veröffentlichte Seiten laufen in einer Sandbox. Jede Organisation hat ein hashverkettetes Audit-Log. Sitzungen sind kurzlebig und widerrufbar, und es gelten Rate Limits. Logs werden geschwärzt, und Daten werden nach einem Aufbewahrungsplan gelöscht.

| Ausgehendes Ziel | Genutzt, wenn | Lokale Alternative |
|---|---|---|
| Modellanbieter | Bei jedem Run eines Agenten | Ollama, vLLM oder LM Studio auf deiner Hardware |
| Embedding-Anbieter | Beim Indexieren und Durchsuchen von Dokumenten | Lokale Embedding-Modelle über Ollama |
| LlamaParse | Sammlungen, die diesen Parser nutzen | PyMuPDF oder LiteParse, beide lokal |
| Websuche | Agenten mit aktivierter Websuche | Die Capability abschalten |
| MCP-Server, Chatkanäle | Nur die, die du verbindest | Selbst gehostete Server, Webchat |
| Logfire-Tracing | Nur wenn ein Token konfiguriert ist | Integrierte Run-Historie |

- **Vault:** ein Datenschlüssel pro Secret, verpackt pro Organisation und Schlüsselversion; Master-Schlüssel rotieren; Werte werden nie wieder angezeigt.
- **Sandboxes:** Die API hält keinen Docker-Socket; Container bekommen nur bei Bedarf Netzwerk, mit Limits für CPU, Prozesse und Zeit; gVisor optional.
- **Audit-Log:** hashverkettet pro Organisation, überprüfbar und exportierbar.
- **HIPAA-Profil:** [`deploy/profiles/hipaa/`](deploy/profiles/hipaa/) und `agenticos cmd doctor --profile hipaa` prüfen eine laufende Bereitstellung gegen die technischen Schutzmaßnahmen nach §164.312. Das ist eine Konfigurationsprüfung, keine Zertifizierung. [Was es nicht behauptet](https://vstorm-co.github.io/agenticos/de/security/#the-hipaa-profile-and-what-it-does-not-claim)
- **Bleibt bei deiner IT:** Festplattenverschlüsselung im Ruhezustand, Egress-Firewall, MFA über deinen Identitätsanbieter (keine native MFA, kein SAML oder SCIM) und Backups, die den Vault-Schlüssel einschließen.

[Sicherheit und Datenflüsse](https://vstorm-co.github.io/agenticos/de/security/) · [Datenschutz](https://vstorm-co.github.io/agenticos/de/data-protection/) · [Secrets](https://vstorm-co.github.io/agenticos/de/secrets/) · [SECURITY.de.md](SECURITY.de.md)

</details>

<details>
<summary><b>Du suchst eine erste Aufgabe</b>: 30 Tutorials, jedes mit einer Prüfung, die du ausführen kannst</summary>

<br>

<img src="docs/assets/readme/first-tasks.webp" alt="30 Tutorials, gruppiert nach Dokumenten, Support, Recherche und Analyse, Automatisierung, Inhalte und Produktivität, Engineering und Sicherheit." width="100%">

<p align="center"><em>Wähle aus 30 Anleitungen eine erste Aufgabe und folge den Schritten von der Einrichtung bis zum funktionierenden Beispiel.</em></p>

[Alle Tutorials](https://vstorm-co.github.io/agenticos/de/use-cases/). Für 24 davon gibt es einen Referenz-Run der Maintainer; sie sind Ausgangspunkte, keine Kundenergebnisse.

</details>

## 📦 Was heute enthalten ist

<img src="docs/assets/readme/capabilities.webp" alt="Beispiele integrierter Capabilities in sechs Gruppen: Wissen und Gedächtnis, Web, Dateien, Code und Ausgabe, Arbeitsweise, Sicherheit und Limits, Chatkanäle." width="100%">

<p align="center"><em>Aktiviere Dateisuche, Webzugriff oder Codeausführung für jeden KI-Agenten einzeln.</em></p>

<details>
<summary>Alle 37 integrierten Capabilities als Text</summary>

- **Wissen und Gedächtnis:** Wissenssuche mit Quellenangaben, Skills, Kontext, Memory, frühere Unterhaltungen.
- **Web:** Websuche (standardmäßig DuckDuckGo; Tavily, Brave oder Exa mit Schlüssel), Webseiten lesen und ein Webbrowser, den der Agent steuert und den du übernehmen kannst, sowie Computernutzung mit deiner Zustimmung.
- **Dateien, Code und Ausgabe:** Berechnungen in Python, eine Sandbox mit Dateien und Shell, ein Coding Agent, der Arbeit an Claude Code oder Codex übergibt, Diagramme, Zeichnungen (Diagramme, Rechner, 3D-Szenen), Bilderzeugung (OpenAI oder Google), Sprache (OpenAI, ElevenLabs oder Google), Videoclips (Google, BytePlus, xAI oder Alibaba), Befehlsüberwachung, Tables, Workflows und Apps.
- **Arbeitsweise:** Subagents, Planung, Denken, Arbeiten während Werkzeuge laufen, Werkzeugsuche, Datum und Uhrzeit, Erinnerungen an Anweisungen, Rückfragen an den Nutzer, Entwürfe und Vorschläge für nächste Schritte.
- **Sicherheit und Limits:** Guardrails, die Secrets und personenbezogene Daten schwärzen, lange Unterhaltungen, Auslagerung von Medien, Limits für Werkzeugausgaben.
- **Chatkanäle:** Suche nach Chatkanälen für Bots in Slack, Telegram und Mattermost.

Dazu jedes Werkzeug eines verbundenen MCP-Servers und Capabilities, die deine Entwickler in typisiertem Python ergänzen. [Capability-Referenz](https://vstorm-co.github.io/agenticos/de/reference/capabilities/)

</details>

<details>
<summary>Wo Agenten antworten und welche Modelle sie nutzen</summary>

<img src="docs/assets/readme/eight-surfaces.webp" alt="Beispiele für Orte, an denen ein Agent antworten kann." width="100%">

<p align="center"><em>Nutze denselben Agenten im Webchat, in einem Messenger oder in einem über die API angebundenen internen Werkzeug.</em></p>
<img src="docs/assets/readme/model-providers.webp" alt="Modelle über externe Anbieter, Abos und Cloudverträge oder auf eigener Hardware." width="100%">

<p align="center"><em>Wähle ein gehostetes Modell, ein unterstütztes Abo oder ein Modell auf deiner eigenen Hardware.</em></p>

**Wo Agenten antworten:** Webchat, ein Website-Widget, eine gehostete Seite, die HTTP-API, ein streamender WebSocket, Slack, Teams, Discord, Mattermost, Telegram und WhatsApp.

**Modellanbieter:**
- **Gehostet (22):** OpenAI, Anthropic, Google Gemini, OpenRouter, Mistral, DeepSeek, xAI, Cohere, Groq, Cerebras, Together, Fireworks, Hugging Face, GitHub Models, Alibaba, Moonshot, Z.AI, Nebius, OVHcloud, SambaNova, Heroku und Vercel AI Gateway.
- **Dein Abo:** ChatGPT über Codex, nach einer Anmeldung.
- **Über deinen Cloud-Vertrag:** Azure OpenAI, AWS Bedrock und Google Vertex AI.
- **Selbst gehostet:** Ollama und LiteLLM, dazu vLLM und LM Studio über einen OpenAI-kompatiblen Endpunkt.

</details>

## 🆚 Im Vergleich

| | Wo es läuft | Quellcode | Modelle |
|---|---|---|---|
| **AgenticOS** | **Deine Infrastruktur** | **Apache-2.0** | **28 Anbieter, auch lokale und dein ChatGPT-Abo** |
| OpenAI dots | OpenAIs Cloud | Proprietär | Nur OpenAI |
| Grok Bot | xAIs Cloud | Proprietär | Nur Grok |
| Viktor | Viktors Cloud | Proprietär | OpenAI, Anthropic, Google, Kimi |
| n8n | Selbst gehostet oder n8n Cloud | Sustainable Use License | Viele, auch Ollama |

KI-Teammates kommen in die Cloud jedes Anbieters. AgenticOS ist der, den du selbst betreibst, auf jedem Modell, mit offenem Quellcode. [Alle Vergleiche im Detail](https://vstorm-co.github.io/agenticos/de/about/comparison/).

## 🎯 Passt AgenticOS zu deinem Team?

Wähle es, wenn ein Team wiederkehrende Arbeit mit Dokumenten oder Werkzeugen hat, Fachleute die Anweisungen pflegen können und jemand den Betrieb einer selbst gehosteten Bereitstellung verantwortet. Wisse, wo es heute endet:

Berechtigungen der Quellsysteme werden nicht automatisch gespiegelt; ein Agent kann sein angebundenes Wissen seinen Nutzern zugänglich machen. Selbsthosting braucht einen Betreiber. Ergebnisse hängen von Modell, Tool-Konfiguration und Aufgabe ab. Lies die aktuellen [Grenzen und Abwägungen](https://vstorm-co.github.io/agenticos/de/about/comparison/#what-agenticos-does-not-do-yet).

## 🔐 Betrieb, Modelle und Zugriff selbst kontrollieren

**Sovereign bedeutet Kontrolle über Bereitstellung, Modellanbieter, Datenflüsse und Agentenzugriff.** AgenticOS ist Apache-2.0-Software, die du prüfen, ändern und betreiben kannst.

<img src="docs/assets/readme/sovereignty.webp" alt="Zwei Bereitstellungsoptionen: AgenticOS selbst gehostet mit gehosteten Modellen unter deinem eigenen Vertrag oder vollständig lokal mit offenen Modellen über Ollama oder vLLM." width="100%">

<p align="center"><em>Betreibe AgenticOS auf deinen Servern und entscheide, ob Modellanfragen in deinem Netz bleiben oder an einen Anbieter gehen.</em></p>

Es gibt zwei übliche Varianten. **Selbst gehostet, mit gehosteten Modellen:** AgenticOS, Dokumente, Vektoren und Logs laufen auf deinen Servern, die Modelle kommen von einem Anbieter unter deinem eigenen Vertrag und mit deinen Schlüsseln. **Vollständig lokal:** dieselbe Schicht mit offenen Modellen über Ollama oder vLLM auf deiner Hardware, dazu lokale Parser und Werkzeuge. Eine selbst gehostete Konsole macht nicht jedes Modell, jeden Parser und jedes Werkzeug lokal, also prüfe jedes Ziel, das du konfigurierst. [Modelle konfigurieren](https://vstorm-co.github.io/agenticos/de/models/) · [Sicherheit und Datenflüsse](https://vstorm-co.github.io/agenticos/de/security/)

## Für Entwickler und Betreiber

AgenticOS ist gebaut mit FastAPI, Pydantic AI, PostgreSQL mit pgvector, Redis und Next.js. Entwickler ergänzen Capabilities, Sync-Konnektoren und Einträge im MCP-Katalog in typisiertem Python; Teams stellen in der Konsole Agenten aus den registrierten Capabilities zusammen.

| Schicht | Was dort läuft |
|---|---|
| Konsole | Next.js |
| API | FastAPI |
| Agent-Laufzeit | [Pydantic AI](https://ai.pydantic.dev) und [pydantic-ai-harness](https://pydantic.dev/docs/ai/harness/), ein Runner hinter jeder Oberfläche |
| Hintergrundarbeit | Eine Job-Queue in PostgreSQL, bedient von `python -m app.worker` |
| Daten | PostgreSQL mit pgvector |
| Codeausführung | Container, gestartet von `sandboxd` |

Rufe einen veröffentlichten Agenten als angemeldetes Mitglied mit `POST /api/v1/agents/{id}/run` auf oder streame Tokens über den WebSocket.

[Architektur](https://vstorm-co.github.io/agenticos/de/architecture/) · [API](https://vstorm-co.github.io/agenticos/de/api/) · [Capability hinzufügen](https://vstorm-co.github.io/agenticos/de/howto/add-capability/) · [Capability-Referenz](https://vstorm-co.github.io/agenticos/de/reference/capabilities/) · [Mitwirken](https://vstorm-co.github.io/agenticos/de/help/)

Die [Betriebssystem-Analogie](https://vstorm-co.github.io/agenticos/de/about/) erläutert die Architektur. Die optionale [Desktop-App](https://vstorm-co.github.io/agenticos/de/desktop/) ergänzt Quick Ask, freigegebene lokale Dateien und Computerzugriff sowie lokalen Claude Code oder Codex. [Mobile](https://vstorm-co.github.io/agenticos/de/mobile/): Home-Bildschirm-Konsole, iPhone-App und Android-Entwicklungs-Builds.

## ❓ Häufige Fragen

<details>
<summary><b>Ist AgenticOS für kommerzielle Nutzung kostenlos?</b></summary>

Ja. AgenticOS steht unter der Apache-2.0-Lizenz, die kommerzielle Nutzung, Änderungen und private Bereitstellung erlaubt. Du zahlst für die Infrastruktur, auf der du es betreibst, und für die Modellanbieter und externen Dienste, die du wählst. Name und Logo von AgenticOS fallen nicht unter die Lizenz.

</details>

<details>
<summary><b>Kann AgenticOS nur mit lokalen Modellen laufen?</b></summary>

Ja. Konfiguriere Ollama, LiteLLM oder einen OpenAI-kompatiblen Server wie vLLM oder LM Studio als Modellanbieter, nutze lokale Embedding-Modelle über Ollama und verarbeite Dokumente mit PyMuPDF oder LiteParse. Eine selbst gehostete Konsole allein macht nicht jedes Modell, jeden Parser und jedes Werkzeug lokal: Prüfe jedes Ziel, das du konfigurierst. [Modelle](https://vstorm-co.github.io/agenticos/de/models/) · [Datenflüsse](https://vstorm-co.github.io/agenticos/de/security/)

</details>

<details>
<summary><b>Welche Anmeldeverfahren und Rollen unterstützt es?</b></summary>

E-Mail und Passwort mit Magic Links, Google, generisches OIDC Single Sign-on (Entra ID, Okta, Keycloak, Auth0, Authentik, Google Workspace), LDAP und Kerberos. Sechs integrierte Rollen (Owner, Admin, Builder, Operator, Member, Viewer) lassen sich mit Abteilungsgruppen und Freigaben pro Ressource kombinieren. Multi-Faktor-Authentifizierung kommt von deinem Identitätsanbieter; native MFA, SAML oder SCIM gibt es noch nicht. [Berechtigungen](https://vstorm-co.github.io/agenticos/de/permissions/)

</details>

<details>
<summary><b>Wie hält AgenticOS Agenten unter Kontrolle?</b></summary>

Monatliche Budgets pro Agent und pro Organisation werden vor jeder Modellanfrage geprüft. Sensible Werkzeuge warten auf die Freigabe einer Person. Optionale Guardrails schwärzen Secrets und personenbezogene Daten, und jeder Run wird mit Agentenversion, Werkzeugen, Tokens und Kosten aufgezeichnet. [Governance](https://vstorm-co.github.io/agenticos/de/governance/)

</details>

<details>
<summary><b>Worin unterscheidet es sich von ChatGPT Enterprise, Copilot Studio oder n8n?</b></summary>

AgenticOS läuft auf deiner Infrastruktur mit jedem von 28 Modellanbietern und hat keine eigenen Gebühren pro Arbeitsplatz oder Credits. Es baut Agenten für die Organisation, veröffentlicht in Chats, auf Websites und über APIs, statt Assistenten-Lizenzen für einzelne Mitarbeitende. Anders als n8n beginnt es beim Agenten statt bei einer Workflow-Oberfläche, und viele Teams nutzen beides. Die Leitfäden behandeln auch den selbst gehosteten Builder [Dify](https://vstorm-co.github.io/agenticos/de/about/dify/) und Coding-Agenten wie Claude Code. [Vergleiche](https://vstorm-co.github.io/agenticos/de/about/comparison/)

</details>

<details>
<summary><b>Was braucht es für den Betrieb?</b></summary>

Docker Compose auf einem Host. Eine Maschine mit 4 vCPU und 8 GB RAM reicht, und zwei API-Worker passen für ein Team von zehn Personen. Jemand muss Updates, Backups (einschließlich des Vault-Schlüssels), Zugriffe und die verbundenen externen Dienste verantworten. [Bereitstellung](https://vstorm-co.github.io/agenticos/de/deploy/) · [Rollout](https://vstorm-co.github.io/agenticos/de/rollout/)

</details>

## 💬 Community

- **Fragen und Ideen:** [GitHub Discussions](https://github.com/vstorm-co/agenticos/discussions).
- **Fehler und Wünsche:** [Issues](https://github.com/vstorm-co/agenticos/issues); geplante Arbeit ist in [Milestones](https://github.com/vstorm-co/agenticos/milestones) gruppiert.
- **Mitwirken:** Lies den [Leitfaden zum Mitwirken](CONTRIBUTING.de.md) und den [Verhaltenskodex](CODE_OF_CONDUCT.de.md). Melde Sicherheitslücken vertraulich, wie [SECURITY.de.md](SECURITY.de.md) beschreibt.
- **Releases:** Lies die [Release Notes](https://vstorm-co.github.io/agenticos/de/release-notes/) oder wähle auf GitHub **Watch → Custom → Releases**, um benachrichtigt zu werden.

## 📄 Lizenz

[Apache License 2.0](LICENSE). Siehe [NOTICE](NOTICE) und die [Hinweise zu Drittkomponenten](THIRD_PARTY_NOTICES.md) für Namensnennungen und enthaltene Komponenten.

## 🤝 Brauchst du Hilfe beim produktiven Einsatz von Agenten?

Vstorm stellt AgenticOS in der Infrastruktur von Kunden bereit, schreibt die Dokumentation, definiert die Prozesse und baut eigene Capabilities. Wartung und Support werden pro Auftrag vereinbart.

Mit Sorgfalt gebaut von [**Vstorm**](https://vstorm.co) · [Vstorm on GitHub](https://github.com/vstorm-co)

## 👥 Mitwirkende

Alle, die AgenticOS mit aufgebaut haben:

<a href="https://github.com/vstorm-co/agenticos/graphs/contributors"><img src="https://contrib.rocks/image?repo=vstorm-co/agenticos" alt="Avatare aller, die zu AgenticOS beigetragen haben"></a>

## Sternverlauf

<a href="https://www.star-history.com/?repos=vstorm-co%2Fagenticos&type=date&legend=bottom-right">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=vstorm-co/agenticos&type=date&theme=dark&legend=bottom-right" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=vstorm-co/agenticos&type=date&legend=bottom-right" />
   <img alt="Diagramm des Sternverlaufs" src="https://api.star-history.com/chart?repos=vstorm-co/agenticos&type=date&legend=bottom-right" />
 </picture>
</a>
