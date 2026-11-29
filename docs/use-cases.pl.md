---
source_sha: "95b2415c6fcd"
title: "Wybierz pierwsze zadanie"
description: "30 tutoriali: dokumenty, wsparcie, research, automatyzacja, produktywność i treści, każdy ze sprawdzeniem, które możesz wykonać."
---

# Wybierz pierwsze zadanie { #choose-a-first-task }

Zacznij od pracy, której wynik ktoś w zespole potrafi ocenić. Każdy z 30 tutoriali poniżej daje syntetyczne dane wejściowe, konfigurację, dokładny prompt, kryteria sprawdzenia, typowe błędy i to, co warto zapisać. To punkty startowe z przebiegami referencyjnymi, nie historie klientów ani deklaracje skuteczności.

Ostatnia kolumna mówi, kiedy maintainerzy ostatnio uruchomili tutorial na produkcie. Zapisany przebieg obejmuje dokładnie to, co opisuje blok przykładu na stronie: jedną konfigurację, jeden dzień i jeden model. Nie dowodzi, że Twoja konfiguracja przejdzie te same sprawdzenia. Tutorial, który wymaga konta w usłudze zewnętrznej, której maintainerzy nie podłączyli, ma wpis *Jeszcze nie zapisano*.

## Trzy zadania do wypróbowania { #three-things-to-try }

<div class="grid cards" markdown>

-   **Przekaż małe zadanie kodujące**

    [![Przygotowany chat z dwoma przekazaniami pracy](assets/readme/highlight-recipe-coding.webp)](assets/readme/highlight-recipe-coding.webp)

    Otwórz aplikację desktopową, wybierz agenta kodującego i udziel mu dostępu do repozytorium demo. Zleć jedną zmianę, a potem obejrzyj diff i wynik testu.

    [Skonfiguruj agenta kodującego na komputerze](desktop.md#coding-agents-on-this-computer)

-   **Sprawdź źródło decyzji**

    [![Fikcyjne wiki zespołu ze zbliżeniem jednego źródła](assets/readme/highlight-recipe-wiki.webp)](assets/readme/highlight-recipe-wiki.webp)

    Zacznij od notatki o premierze i jednej decyzji, która ją zmienia. Poproś agenta o prowadzenie powiązanego wiki. Niech druga osoba znajdzie aktualną odpowiedź i otworzy źródło.

    [Zbuduj wiki z przykładowego projektu](howto/llm-wiki.md)

-   **Prześledź opóźnienie dostawy w aplikacji**

    [![Fikcyjna mapa dostaw z trasami i wyjątkami](assets/readme/highlight-recipe-map.webp)](assets/readme/highlight-recipe-map.webp)

    Otwórz [demo Northline](assets/screens/demos/northline-operations.html) i zasymuluj opóźnienie. Mapa i lista wyjątków korzystają z tego samego fikcyjnego scenariusza. Aplikacja daje zespołowi wynik do samodzielnego sprawdzenia.

    [Przeczytaj przewodnik po aplikacjach](artifacts.md)

</div>

Ilustracje przedstawiają przygotowane przykłady w AgenticOS. Zrzuty pokazują interfejs. Podlinkowane instrukcje opisują, jak odtworzyć zadania.

## Dokumenty i wiedza { #documents-and-knowledge }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Zbuduj pierwszego agenta z dokumentem](howto/first-document-agent.md) | Jeden dokument, jeden agent, odpowiedzi do sprawdzenia ze źródłem | v0.0.504, 25 września 2026 |
| [Odpowiadaj na pytania z biblioteki dokumentów, podając źródła](howto/knowledge-base-assistant.md) | Wyszukiwanie w bibliotece dokumentów z cytowaniem źródła | v0.0.504, 25 września 2026 |
| [Zbuduj LLM wiki, które prowadzi agent](howto/llm-wiki.md) | Agent kompiluje źródła w powiązane wiki w Markdownie | v0.0.504, 25 września 2026 |
| [Sprawdź umowę według własnej listy kontrolnej](howto/contract-review.md) | Skill z listą kontrolną zastosowany do załączonej umowy | v0.0.504, 25 września 2026 |
| [Wyciągnij dane z faktur do arkusza](howto/document-extraction.md) | Faktury PDF czytane w sandboksie i zapisywane do CSV | v0.0.504, 25 września 2026 |
| [Streść transkrypcję spotkania w decyzje i zadania](howto/meeting-summary.md) | Transkrypcja zamieniona na decyzje, właścicieli i otwarte pytania | v0.0.504, 25 września 2026 |

## Obsługa klienta i wsparcie { #customer-support-and-service }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Umieść asystenta wsparcia na swojej stronie](howto/support-widget.md) | Asystent oparty na wiedzy osadzony na publicznej stronie | v0.0.504, 25 września 2026 |
| [Odpowiedz na pytanie z handbooka w Slacku](howto/slack-handbook-assistant.md) | Agent z dokumentem odpowiada w wątku na Slacku | Jeszcze nie zapisano |
| [Segreguj zgłoszenia wsparcia z własnej aplikacji](howto/support-ticket-triage.md) | Zgłoszenia z Twojej aplikacji klasyfikowane przez podpisany webhook | v0.0.504, 25 września 2026 |
| [Segreguj skrzynkę i przygotowuj szkice odpowiedzi](howto/email-triage.md) | Nowa poczta czytana przez trigger Gmaila i zamieniana w szkice odpowiedzi | Jeszcze nie zapisano |
| [Odpowiedz na pocztę zatwierdzonym szkicem](howto/answer-mail-with-approved-draft.md) | Workflow, który przygotowuje odpowiedź, prosi człowieka o zatwierdzenie i zapisuje ją w wątku | Jeszcze nie zapisano |
| [Odpowiadaj nowym pracownikom za pomocą plików kontekstu i skilli](howto/onboarding-helpdesk.md) | Stały kontekst i skille z procedurami dla nowych osób | v0.0.504, 25 września 2026 |

## Research i analiza { #research-and-analysis }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Zbadaj pytanie z subagentami i opublikuj raport](howto/deep-research-subagents.md) | Pytania cząstkowe delegowane równolegle, raport ze źródłami opublikowany | v0.0.504, 25 września 2026 |
| [Przygotuj brief o firmie przed rozmową](howto/account-research.md) | Datowany, udokumentowany jednostronicowy brief o organizacji | v0.0.504, 25 września 2026 |
| [Obserwuj strony internetowe pod kątem zmian według harmonogramu](howto/competitor-monitoring.md) | Strony pobierane według harmonogramu i porównywane z poprzednim runem | v0.0.504, 25 września 2026 |
| [Odpowiadaj na pytania z bazy danych](howto/database-questions.md) | Odpowiedzi przez połączenie PostgreSQL tylko do odczytu | Jeszcze nie zapisano |
| [Zamień CSV na wykres, który możesz sprawdzić](howto/csv-chart.md) | Sumy, wykres i skrypt, uzgodnione z wierszami | v0.0.504, 25 września 2026 |
| [Zbuduj raport w Excelu i prezentację z danych](howto/excel-report.md) | Skoroszyt Excela i prezentacja zbudowane z danych | v0.0.504, 25 września 2026 |

## Automatyzacja i zespoły agentów { #automation-and-teams-of-agents }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Zaplanuj cotygodniowy raport](howto/scheduled-report.md) | Samowystarczalny raport publikowany co tydzień jako aplikacja | v0.0.504, 25 września 2026 |
| [Automatycznie segreguj nowe issues na GitHubie](howto/github-issue-triage.md) | Nowe issues segregowane w chwili, gdy GitHub je dostarczy | v0.0.504, 25 września 2026 |
| [Zamień zadania ze spotkania na taski z zatwierdzeniem](howto/meeting-to-tasks.md) | Zadania ze spotkania proponowane jako taski w trackerze, każdy najpierw zatwierdzony | Jeszcze nie zapisano |
| [Kieruj prośby do zespołu wyspecjalizowanych agentów](howto/specialist-team.md) | Recepcja, która deleguje do agentów specjalistów | v0.0.504, 25 września 2026 |
| [Wywołaj agenta z własnej aplikacji](howto/agent-api.md) | Dowolny opublikowany agent wywoływany przez HTTP z Twojego kodu | v0.0.504, 25 września 2026 |

## Produktywność osobista { #personal-productivity }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Zbuduj osobistego asystenta, który Cię pamięta](howto/personal-assistant.md) | Preferencje zapamiętane między rozmowami i zapomniane na prośbę | v0.0.504, 25 września 2026 |
| [Przeszukuj i aktualizuj Notion z poziomu agenta](howto/notion-agent.md) | Workspace Notion przeszukiwany i aktualizowany przez MCP | Jeszcze nie zapisano |

## Treści i komunikacja { #content-and-communication }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Zamień jeden artykuł na posty w głosie marki](howto/content-repurposing.md) | Jeden artykuł zamieniony na posty na kanały w głosie marki | v0.0.504, 25 września 2026 |
| [Napisz opisy produktów z pliku katalogu](howto/product-descriptions.md) | Plik katalogu zamieniony na opisy bez zmyślonych faktów | v0.0.504, 25 września 2026 |
| [Tłumacz dokumenty z własną terminologią](howto/translation-glossary.md) | Tłumaczenie, które trzyma się skilla z terminologią | v0.0.504, 25 września 2026 |

## Inżynieria i bezpieczeństwo { #engineering-and-safety }

| Tutorial | Co robi | Ostatni przebieg maintainerów |
| --- | --- | --- |
| [Przejrzyj zmianę w repozytorium](howto/code-review.md) | Diff przejrzany w sandboksie z wbudowanym skillem code-review | v0.0.504, 25 września 2026 |
| [Trzymaj dane osobowe z dala od promptów i odpowiedzi agenta](howto/pii-guardrails.md) | Dane osobowe redagowane, zanim przeczyta je model | v0.0.504, 25 września 2026 |

## Zanim zaczniesz { #before-you-start }

Dopiero zaczynasz? Najpierw [zbuduj pierwszego agenta z dokumentem](howto/first-document-agent.md): każdy inny tutorial zakłada działającą instalację i profil modelu.

Istniejące [ekrany i nagrania](screens.md) pokazują interfejs produktu. One też nie dowodzą tych sprawdzeń. Trzymaj razem własne dane wejściowe, rzeczywisty wynik, run i błędy.

Wybierz jeden punkt wejścia przez [kanały](channels.md), a potem przypisz odpowiedzialność za [utrzymanie](rollout.md). Jeśli wciąż wybierasz platformę, skorzystaj z [porównań](about/comparison.md).
