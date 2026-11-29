---
source_sha: "95b2415c6fcd"
title: "Eine erste Aufgabe wählen"
description: "30 Tutorials: Dokumente, Support, Recherche, Automatisierung, Produktivität und Inhalt, jedes mit einer Prüfung, die Sie selbst durchführen können."
---

# Eine erste Aufgabe wählen { #choose-a-first-task }

Beginnen Sie mit einer Aufgabe, deren Ergebnis jemand im Team beurteilen kann. Jedes der 30 Tutorials unten gibt Ihnen eine synthetische Eingabe, die Konfiguration, den genauen Prompt, Referenzprüfungen, die üblichen Fehler und was Sie festhalten sollten. Sie sind Ausgangspunkte mit Referenz-Runs, keine Kundenfallstudien oder Erfolgsquoten-Behauptungen.

Die letzte Spalte nennt, wann die Maintainer ein Tutorial zuletzt am Produkt ausgeführt haben. Ein festgehaltener Run deckt genau das ab, was der Beispielblock der Seite beschreibt: eine Konfiguration, ein Datum und ein Modell. Er ist kein Beleg dafür, dass Ihre Konfiguration dieselben Prüfungen besteht. Ein Tutorial, das ein Drittanbieter-Konto braucht, das die Maintainer nicht verbunden haben, trägt *Noch nicht festgehalten*.

## Drei Aufgaben zum Ausprobieren { #three-things-to-try }

<div class="grid cards" markdown>

-   **Eine kleine Coding-Aufgabe übergeben**

    [![Vorbereiteter Chat mit zwei Coding-Übergaben](assets/readme/highlight-recipe-coding.webp)](assets/readme/highlight-recipe-coding.webp)

    Öffnen Sie die Desktop-App, wählen Sie einen Coding-Agenten und geben Sie ein Demo-Repository frei. Beauftragen Sie eine Änderung und prüfen Sie den Diff sowie das Testergebnis.

    [Einen Desktop-Coding-Agenten einrichten](desktop.md#coding-agents-on-this-computer)

-   **Eine Entscheidung zur Quelle zurückverfolgen**

    [![Fiktives Team-Wiki mit einer vergrößerten Quelle](assets/readme/highlight-recipe-wiki.webp)](assets/readme/highlight-recipe-wiki.webp)

    Beginnen Sie mit einer Notiz zum Start und einer Entscheidung, die den Plan ändert. Lassen Sie ein verlinktes Wiki pflegen. Ein Teammitglied sucht die aktuelle Antwort und öffnet die Quelle.

    [Ein Wiki mit einem Beispielprojekt erstellen](howto/llm-wiki.md)

-   **Eine Lieferverzögerung in einer App untersuchen**

    [![Fiktive Lieferkarte mit Routen und Ausnahmen](assets/readme/highlight-recipe-map.webp)](assets/readme/highlight-recipe-map.webp)

    Öffnen Sie die [Northline-Demo](assets/screens/demos/northline-operations.html) und simulieren Sie eine Verzögerung. Die Karte und die Ausnahmeliste verwenden dasselbe fiktive Szenario. Im Team lässt sich das Ergebnis in einer App selbst erkunden.

    [Den Leitfaden zu Apps lesen](artifacts.md)

</div>

Die Abbildungen zeigen vorbereitete Beispiele in AgenticOS. Die Screenshots zeigen die Oberfläche. Die verlinkten Anleitungen erklären, wie Sie die Aufgaben nachvollziehen können.

## Dokumente und Wissen { #documents-and-knowledge }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Den ersten Dokumenten-Agent bauen](howto/first-document-agent.md) | Ein Dokument, ein Agent, Antworten, die Sie gegen die Quelle prüfen können | v0.0.504, 25. September 2026 |
| [Fragen über eine Dokumentbibliothek mit Zitaten beantworten](howto/knowledge-base-assistant.md) | Durchsucht eine Dokumentbibliothek und nennt die Quelle | v0.0.504, 25. September 2026 |
| [Ein LLM-Wiki bauen, das der Agent pflegt](howto/llm-wiki.md) | Ein Agent, der Quellen zu einem verlinkten Markdown-Wiki zusammenstellt | v0.0.504, 25. September 2026 |
| [Einen Vertrag gegen Ihre Checkliste prüfen](howto/contract-review.md) | Ein Checklisten-Skill, angewendet auf einen angehängten Vertrag | v0.0.504, 25. September 2026 |
| [Rechnungsdaten in eine Tabelle extrahieren](howto/document-extraction.md) | Rechnungs-PDFs, in einer Sandbox gelesen und in eine CSV geschrieben | v0.0.504, 25. September 2026 |
| [Ein Meeting-Transkript in Entscheidungen und Aufgaben zusammenfassen](howto/meeting-summary.md) | Ein Transkript, verwandelt in Entscheidungen, Verantwortliche und offene Fragen | v0.0.504, 25. September 2026 |

## Kundensupport und Service { #customer-support-and-service }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Einen Support-Assistenten auf Ihrer Website platzieren](howto/support-widget.md) | Ein wissensgestützter Assistent, eingebettet auf einer öffentlichen Seite | v0.0.504, 25. September 2026 |
| [Eine Handbuchfrage in Slack beantworten](howto/slack-handbook-assistant.md) | Der Dokumenten-Agent, der in einem Slack-Thread antwortet | Noch nicht festgehalten |
| [Eingehende Support-Anfragen aus Ihrer eigenen App triagieren](howto/support-ticket-triage.md) | Tickets aus Ihrer App, klassifiziert über einen signierten Webhook | v0.0.504, 25. September 2026 |
| [Ihren Posteingang triagieren und Antworten entwerfen](howto/email-triage.md) | Neue E-Mails, gelesen von einem Gmail-Trigger und zu Antwortentwürfen verarbeitet | Noch nicht festgehalten |
| [E-Mails mit einem freigegebenen Entwurf beantworten](howto/answer-mail-with-approved-draft.md) | Ein Workflow, der eine Antwort entwirft, eine Person um Freigabe bittet und sie in den Thread schreibt | Noch nicht festgehalten |
| [Fragen neuer Mitarbeiter mit Context-Dateien und Skills beantworten](howto/onboarding-helpdesk.md) | Feststehender Kontext und Verfahrens-Skills für neue Mitarbeiter | v0.0.504, 25. September 2026 |

## Recherche und Analyse { #research-and-analysis }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Eine Frage mit Subagents recherchieren und einen Bericht veröffentlichen](howto/deep-research-subagents.md) | Teilfragen parallel delegiert, ein mit Quellen belegter Bericht veröffentlicht | v0.0.504, 25. September 2026 |
| [Sich vor einem Anruf über ein Unternehmen informieren](howto/account-research.md) | Ein datiertes, mit Quellen belegtes einseitiges Briefing über eine Organisation | v0.0.504, 25. September 2026 |
| [Webseiten nach Zeitplan auf Änderungen beobachten](howto/competitor-monitoring.md) | Seiten nach Zeitplan abgerufen und mit dem letzten Run verglichen | v0.0.504, 25. September 2026 |
| [Fragen aus Ihrer Datenbank beantworten](howto/database-questions.md) | Fragen beantwortet über eine schreibgeschützte PostgreSQL-Verbindung | Noch nicht festgehalten |
| [Eine CSV in ein prüfbares Diagramm umwandeln](howto/csv-chart.md) | Summen, ein Diagramm und das Skript, abgeglichen mit den Zeilen | v0.0.504, 25. September 2026 |
| [Einen Excel-Bericht und eine Präsentation aus Daten erstellen](howto/excel-report.md) | Eine Excel-Arbeitsmappe und eine Präsentation, erstellt aus Daten | v0.0.504, 25. September 2026 |

## Automatisierung und Teams von Agents { #automation-and-teams-of-agents }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Einen Wochenbericht planen](howto/scheduled-report.md) | Ein in sich geschlossener Bericht, jede Woche erneut als App veröffentlicht | v0.0.504, 25. September 2026 |
| [Neue GitHub-Issues automatisch triagieren](howto/github-issue-triage.md) | Neue Issues, triagiert in dem Moment, in dem GitHub sie zustellt | v0.0.504, 25. September 2026 |
| [Meeting-Aufgaben mit Genehmigung in Tasks umwandeln](howto/meeting-to-tasks.md) | Aufgaben, vorgeschlagen als Tracker-Tasks, jede zuvor genehmigt | Noch nicht festgehalten |
| [Anfragen an ein Team von Spezial-Agents weiterleiten](howto/specialist-team.md) | Ein Empfang, der an Spezial-Agents delegiert | v0.0.504, 25. September 2026 |
| [Einen Agent aus Ihrer eigenen Anwendung aufrufen](howto/agent-api.md) | Jeder veröffentlichte Agent, aus Ihrem Code über HTTP aufgerufen | v0.0.504, 25. September 2026 |

## Persönliche Produktivität { #personal-productivity }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Einen persönlichen Assistenten bauen, der sich an Sie erinnert](howto/personal-assistant.md) | Präferenzen, über Konversationen hinweg gemerkt und auf Anfrage vergessen | v0.0.504, 25. September 2026 |
| [Notion von einem Agent aus durchsuchen und aktualisieren](howto/notion-agent.md) | Ein Notion-Workspace, durchsucht und aktualisiert über MCP | Noch nicht festgehalten |

## Inhalt und Kommunikation { #content-and-communication }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Einen Artikel in Social-Media-Beiträge in Ihrer Markenstimme umwandeln](howto/content-repurposing.md) | Ein Artikel, umgewandelt in Kanal-Beiträge in einer Markenstimme | v0.0.504, 25. September 2026 |
| [Produktbeschreibungen aus einer Katalogdatei schreiben](howto/product-descriptions.md) | Eine Katalogdatei, umgewandelt in Angebote ohne erfundene Fakten | v0.0.504, 25. September 2026 |
| [Dokumente mit Ihrer Terminologie übersetzen](howto/translation-glossary.md) | Übersetzung, die einem Terminologie-Skill folgt | v0.0.504, 25. September 2026 |

## Engineering und Sicherheit { #engineering-and-safety }

| Tutorial | Was es tut | Zuletzt von den Maintainern ausgeführt |
| --- | --- | --- |
| [Eine Änderung in einem Repository überprüfen](howto/code-review.md) | Ein Diff, überprüft in einer Sandbox mit dem mitgelieferten Code-Review-Skill | v0.0.504, 25. September 2026 |
| [Personenbezogene Daten aus den Prompts und Antworten eines Agents heraushalten](howto/pii-guardrails.md) | Personenbezogene Daten, geschwärzt bevor das Modell sie liest | v0.0.504, 25. September 2026 |

## Bevor Sie beginnen { #before-you-start }

Neu beim Produkt? Bauen Sie zuerst [den ersten Dokumenten-Agent](howto/first-document-agent.md): Jedes andere Tutorial setzt eine laufende Installation und ein Modellprofil voraus.

Die vorhandenen [Screens und Aufnahmen](screens.md) zeigen Produktoberflächen. Auch sie sind kein Beleg für diese Prüfungen. Bewahren Sie Ihre eigene Eingabe, die tatsächliche Ausgabe, den Run und Fehler zusammen auf.

Wählen Sie einen Zugang über [Kanäle](channels.md) und weisen Sie dann die Verantwortung für den [Betrieb](rollout.md) zu. Wenn Sie noch eine Plattform auswählen, nutzen Sie die [Vergleiche](about/comparison.md).
